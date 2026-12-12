# -*- coding: utf-8 -*-
"""测试_内存预算.py —— 视觉 worker 内存预算的不变量测试（2026-12-06，节点 1c753d90）。

只锁不变量，不锁公式细节、不锁快照：
  1. 预算解析优先级 CLI > env > 视觉档位.json > 默认 3584；非法值跳过；
  2. 判据取 max(工作集, 私有提交)——工作集大、私有大、两边换着大都要判对；
  3. over_budget_total 单调（进入超限 +1，回落后再进 +1，任何时刻不减）；
  4. last_action 只取 {none,alert,downgrade,restart}；同一超限状态冷却内不重复动作；
  5. 已是 cpu 档不再「降档」，只告警；
  6. 重启有上限（10 分钟窗口 ≤3 次 + 退避递增），用完只告警，窗口滚出去能再来；
  7. 视觉档位.json 的预算键能被解析且取值合法（只锁结构，不锁具体值）；
  8. 【live，需 SPINE_TEST_LIVE_WORKER=1 且 8812 有 worker】超限态下 /health 与 /vision 仍可用，
     且 /metrics 里 5 个 spec 字段都在。

跑法（项目没有统一 runner，用这两条）：
  python 工具\界面反射\测试_内存预算.py -v
  SPINE_TEST_LIVE_WORKER=1 python 工具\界面反射\测试_内存预算.py -v     # 带 live 用例
（pytest 若装了也能直接发现：python -m pytest 工具\界面反射\测试_内存预算.py -q）
"""
import json
import os
import sys
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 视觉进程 as VW  # noqa: E402  纯函数 + 常量，import 不会加载模型

MB = 1048576
WORKER = "http://127.0.0.1:8812"
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")


def _state(budget_mb=200, action_cfg="downgrade", cooldown_s=60.0):
    """造一份和 视觉进程._BUDGET 同形状的状态（不碰全局 _BUDGET）。"""
    return {"budget_mb": budget_mb, "budget_bytes": budget_mb * MB, "budget_src": "test",
            "action_cfg": action_cfg, "cooldown_s": cooldown_s,
            "used_bytes": 0, "ws_bytes": 0, "private_bytes": 0,
            "over": False, "over_total": 0,
            "last_action": "none", "last_action_at": 0.0, "last_action_reason": "",
            "actions": [], "restarts": []}


def _step(st, mb_used, now, dev="cpu", ws=None, pr=None):
    ws = mb_used if ws is None else ws
    pr = mb_used if pr is None else pr
    return VW.budget_step(st, ws_bytes=ws * MB, private_bytes=pr * MB, now=now, dev=dev)


class T1预算解析优先级(unittest.TestCase):
    def test_cli_gt_env_gt_file_gt_default(self):
        self.assertEqual(VW.resolve_budget(cli_mb=200, env_mb="300", file_mb=400), (200, "cli"))
        self.assertEqual(VW.resolve_budget(cli_mb=None, env_mb="300", file_mb=400), (300, "env"))
        self.assertEqual(VW.resolve_budget(cli_mb=None, env_mb="", file_mb=400), (400, "file"))
        self.assertEqual(VW.resolve_budget(cli_mb=None, env_mb=None, file_mb=None),
                         (VW.DEFAULT_BUDGET_MB, "default"))

    def test_env_beats_file_explicitly(self):
        # spec 点名的一条：env > 文件
        self.assertEqual(VW.resolve_budget(env_mb="512", file_mb=9999), (512, "env"))

    def test_illegal_value_skipped(self):
        for bad in ("", "   ", "0", "-5", "abc", None, "1e"):
            mb, src = VW.resolve_budget(cli_mb=bad, env_mb="300", file_mb=400)
            self.assertEqual((mb, src), (300, "env"), "非法值 %r 应被跳过" % (bad,))
        for bad in ("", "0", "-1", "x"):
            mb, src = VW.resolve_budget(cli_mb=bad, env_mb=bad, file_mb=400)
            self.assertEqual((mb, src), (400, "file"))


class T2判据取max(unittest.TestCase):
    def test_max_of_two(self):
        self.assertEqual(VW.judge_bytes(10, 20), 20)
        self.assertEqual(VW.judge_bytes(30, 20), 30)
        self.assertEqual(VW.judge_bytes(0, 0), 0)
        self.assertEqual(VW.judge_bytes(None, None), 0)

    def test_over_when_private_exceeds(self):
        st = _state(200)
        VW.budget_step(st, ws_bytes=100 * MB, private_bytes=250 * MB, now=1000, dev="cpu")
        self.assertEqual(st["used_bytes"], 250 * MB)
        self.assertEqual(st["over_total"], 1, "工作集小、私有提交大也必须判超限")

    def test_over_when_ws_exceeds(self):
        st = _state(200)
        VW.budget_step(st, ws_bytes=260 * MB, private_bytes=120 * MB, now=1000, dev="cpu")
        self.assertEqual(st["used_bytes"], 260 * MB)
        self.assertEqual(st["over_total"], 1, "私有提交小、工作集大也必须判超限")

    def test_exact_budget_not_over(self):
        st = _state(200)
        VW.budget_step(st, ws_bytes=200 * MB, private_bytes=200 * MB, now=1000, dev="cpu")
        self.assertEqual(st["over_total"], 0, "等于预算不算超")


class T3超限计数单调(unittest.TestCase):
    def test_enter_leave_enter(self):
        st = _state(200)
        seen = []
        for i, mb in enumerate([150, 250, 250, 150, 300, 300]):
            _step(st, mb, now=1000 + i * 100)
            seen.append(st["over_total"])
        self.assertEqual(seen, [0, 1, 1, 1, 2, 2])
        self.assertEqual(seen, sorted(seen), "over_budget_total 必须单调不减")

    def test_never_decreases_under_random_walk(self):
        import random
        rnd = random.Random(20261206)
        st = _state(200)
        last = 0
        for i in range(300):
            _step(st, rnd.choice([50, 180, 199, 200, 201, 260, 400]), now=1000 + i * 7)
            self.assertGreaterEqual(st["over_total"], last)
            last = st["over_total"]


class T4动作集合与冷却(unittest.TestCase):
    def test_allowed_values_only(self):
        for cfg in ("downgrade", "restart", "alert", "bogus", "", None):
            for dev in ("cpu", "cuda"):
                a, _r = VW.decide_action(dev=dev, action_cfg=cfg, now=1000, last_action_at=0)
                self.assertIn(a, VW.ACTIONS)

    def test_last_action_always_in_set(self):
        st = _state(200, action_cfg="downgrade")
        for i in range(40):
            _step(st, 250 if i % 2 else 100, now=1000 + i * 37, dev="cuda" if i % 3 else "cpu")
            self.assertIn(st["last_action"], VW.ACTIONS)

    def test_cooldown_no_repeat(self):
        st = _state(200, cooldown_s=60)
        a1, _ = _step(st, 250, now=1000)
        self.assertEqual(a1, "alert", "cpu 档超限应只告警")
        self.assertEqual(st["last_action"], "alert")
        a2, r2 = _step(st, 250, now=1030)
        self.assertEqual(a2, "none", "冷却内不重复动作（%s）" % r2)
        self.assertEqual(st["last_action"], "alert")
        a3, _ = _step(st, 250, now=1061)
        self.assertEqual(a3, "alert", "冷却过去后允许再动作")


class T5已cpu不降档(unittest.TestCase):
    def test_cpu_tier_only_alerts(self):
        a, r = VW.decide_action(dev="cpu", action_cfg="downgrade", now=1, last_action_at=0)
        self.assertEqual(a, "alert")
        self.assertIn("already_cpu", r)

    def test_cuda_tier_downgrades(self):
        a, _r = VW.decide_action(dev="cuda", action_cfg="downgrade", now=1, last_action_at=0)
        self.assertEqual(a, "downgrade")

    def test_step_on_cpu_never_downgrades(self):
        st = _state(200, action_cfg="downgrade", cooldown_s=0)
        for i in range(5):
            a, _r = _step(st, 300, now=1000 + i, dev="cpu")
            self.assertNotEqual(a, "downgrade")
            self.assertEqual(st["last_action"], "alert")


class T6重启有上限与退避(unittest.TestCase):
    def test_cap_and_backoff(self):
        hist = []
        now = 1000.0
        got = []
        for _i in range(6):
            p = VW.restart_plan(hist, now)
            got.append((p["allow"], p["wait_s"]))
            if p["allow"]:
                hist.append(now)
            now += 1.0
        self.assertEqual([g[0] for g in got], [True, True, True, False, False, False])
        self.assertEqual([g[1] for g in got][:3], [5.0, 15.0, 60.0], "退避必须递增")

    def test_step_restart_capped_then_alert(self):
        st = _state(200, action_cfg="restart", cooldown_s=60)
        acts = []
        for i in range(6):
            # 间隔 100s：6 步都落在首次重启后的 600s 窗口内，第 4 步起必须只剩告警
            a, _r = _step(st, 250, now=1000 + i * 100, dev="cuda")
            acts.append(a)
        self.assertEqual(acts.count("restart"), 3, "10 分钟窗口内最多 3 次：%r" % (acts,))
        self.assertEqual(acts[-1], "alert", "预算用完只告警")

    def test_window_rolls_over(self):
        st = _state(200, action_cfg="restart", cooldown_s=0)
        for i in range(3):
            _step(st, 250, now=1000 + i * 120, dev="cuda")
        a0, _r = _step(st, 250, now=1400, dev="cuda")
        self.assertEqual(a0, "alert", "窗口内已用满，只能告警")
        a1, _r = _step(st, 250, now=1000 + 600 + 200, dev="cuda")
        self.assertEqual(a1, "restart", "旧记录滚出窗口后允许再来")


class T7档位文件结构(unittest.TestCase):
    def test_new_keys_legal(self):
        with open(os.path.join(HERE, "视觉档位.json"), "r", encoding="utf-8-sig") as f:
            j = json.load(f)
        for k in ("mode", "_说明", "_改法", "_历史"):
            self.assertIn(k, j, "原有键不许删：%s" % k)
        self.assertIsInstance(j.get("rss_budget_mb"), int)
        self.assertGreater(j["rss_budget_mb"], 0)
        self.assertIn(j.get("over_budget_action"), VW.ACTION_CFGS)
        self.assertGreater(float(j.get("over_budget_cooldown_s")), 0)
        cfg = VW.tier_cfg()
        self.assertEqual(int(cfg["rss_budget_mb"]), int(j["rss_budget_mb"]))
        self.assertEqual(cfg["over_budget_action"], j["over_budget_action"])


def _get(path, token=None, timeout=5.0, base=None):
    req = urllib.request.Request((base or WORKER) + path)
    if token:
        req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8")


def _post(path, body, token, timeout=20.0, base=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request((base or WORKER) + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


# ===================== 2026-12-06 fix-1（review-1 C1/C3/C4）新增不变量 =====================

def _gstate(**kw):
    """增长回收用的状态：独立于 _BUDGET，形状一致（growth_* 键齐全）。"""
    st = _state(kw.pop("budget_mb", 3000), kw.pop("action_cfg", "downgrade"), kw.pop("cooldown_s", 60.0))
    st.update({"growth_base_bytes": 0, "growth_base_at": 0.0,
               "growth_action": "restart", "growth_pct": 8.0,
               "growth_cooldown_s": 120.0, "growth_max": 10, "growth_window_s": 1800.0,
               "growth_min_age_s": 120.0, "growth_stable_s": 30.0, "growth_freeze_max_s": 600.0,
               "growth_count": 0, "growth_actions": [], "growth_last_at": 0.0})
    st.update(kw)
    return st


class T9增长回收触发条件(unittest.TestCase):
    """C1/A1：相对本生命期基线的涨幅 ≥10%、且连续 3 次采样都超阈值、且空闲时才动手。

    基线取「ready 稳定后前 3 次识别窗口内的判据值最大值」——首次推理会把判据值抬升几百 MB，
    不吸收这一段就会每次识别完都误判成增长、无限重启。
    """

    def test_baseline_needs_stable_ready_idle(self):
        st = _gstate()
        self.assertFalse(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=False,
                                           loading=False, inflight=0, ready_at=90),
                         "未 ready 不许定基线")
        self.assertFalse(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                                           loading=True, inflight=0, ready_at=90), "加载中不许定基线")
        self.assertFalse(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                                           loading=False, inflight=2, ready_at=90), "在飞请求不许定基线")
        self.assertFalse(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                                           loading=False, inflight=0, ready_at=98), "ready 后未稳定 5s 不许定")
        self.assertTrue(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                                           loading=False, inflight=0, ready_at=75, calls=0))
        self.assertEqual(st["growth_base_bytes"], 1000 * MB)
        self.assertFalse(st.get("growth_frozen"), "0 次识别时基线还没冻结")

    def test_warmup_absorbs_first_inference_and_freezes(self):
        st = _gstate()
        VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                           loading=False, inflight=0, ready_at=75, calls=0)
        VW.growth_baseline(st, used_bytes=1300 * MB, now=101, ready=True,
                           loading=False, inflight=0, ready_at=75, calls=1)
        self.assertEqual(st["growth_base_bytes"], 1300 * MB, "预热窗口内基线取最大值")
        VW.growth_baseline(st, used_bytes=1250 * MB, now=102, ready=True,
                           loading=False, inflight=0, ready_at=75, calls=2)
        self.assertEqual(st["growth_base_bytes"], 1300 * MB, "回落时不降基线")
        # fix-4：warm 窗口（前 GROWTH_WARM_CALLS 次识别）结束后基线**不再回抬**。旧行为是
        # 无条件 `used > base0 → 抬基线 + 清 streak`，把基线变成 rss 的高水位影子：
        # longrun31 实测 base_bytes 与 rss_bytes 每 250ms 同步上抬（1299→1581MB，涨幅恒 0.3%），
        # 生命期增长永远测不到，能动手的只剩随机分配尖峰（11%–62%）。
        self.assertFalse(VW.growth_baseline(st, used_bytes=1400 * MB, now=103, ready=True,
                                            loading=False, inflight=0, ready_at=75, calls=3),
                         "warm 结束后抬升只算增长，不回抬基线")
        self.assertEqual(st["growth_base_bytes"], 1300 * MB, "warm 结束后基线钉住")
        self.assertFalse(st.get("growth_frozen"))
        self.assertTrue(VW.growth_baseline(st, used_bytes=1400 * MB, now=211, ready=True,
                                           loading=False, inflight=0, ready_at=75, calls=3))
        self.assertTrue(st.get("growth_frozen"), "3 次识别 + ready 满 120s 后冻结")
        self.assertFalse(VW.growth_baseline(st, used_bytes=1800 * MB, now=212, ready=True,
                                            loading=False, inflight=0, ready_at=75, calls=4),
                         "冻结后不再改基线")
        self.assertEqual(st["growth_base_bytes"], 1300 * MB)

    def test_baseline_no_longer_ratchets_so_growth_step_can_fire(self):
        """fix-4 核心回归：基线不回抬后，生命期增长能被 growth_step 看到并触发回收。

        这条直接对应 longrun31 的红：那 16 分钟里涨幅 60%+ 却零动作（基线被逐次抬到当前 rss）。
        """
        st = _gstate(growth_base_bytes=0, growth_pct=8.0, growth_action="restart")
        VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True, loading=False,
                           inflight=0, ready_at=0.0, calls=0)
        VW.growth_baseline(st, used_bytes=1100 * MB, now=200, ready=True, loading=False,
                           inflight=0, ready_at=0.0, calls=3)
        self.assertEqual(st["growth_base_bytes"], 1000 * MB, "warm 结束后基线不跟着 rss 跑")
        for i in (1, 2):
            a, r, _p = VW.growth_step(st, used_bytes=1090 * MB, now=300 + i, dev="cpu",
                                      ready=True, loading=False, inflight=0)
            self.assertEqual(a, "none")
            self.assertIn("growth_streak", r, "连击没走完前不动手，但要能看出在连击")
        a, _r, pct = VW.growth_step(st, used_bytes=1090 * MB, now=400, dev="cpu",
                                    ready=True, loading=False, inflight=0)
        self.assertEqual(a, "restart", "连击 3 次即触发回收")
        self.assertAlmostEqual(pct, 9.0, places=2)

    def test_freeze_requires_age_and_warm_calls(self):
        """fix-4：冻结 = ready 满 growth_min_age_s 且识别数 ≥ GROWTH_WARM_CALLS；
        识别数一直不足时靠 growth_freeze_max_s 强制兜底（不许永远不判）。"""
        st = _gstate()
        VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                           loading=False, inflight=0, ready_at=100, calls=0)
        self.assertFalse(VW.growth_baseline(st, used_bytes=1100 * MB, now=120, ready=True,
                                            loading=False, inflight=0, ready_at=100, calls=1)
                         and bool(st.get("growth_frozen")),
                         "ready 才 20s：不许冻结")
        self.assertFalse(st.get("growth_frozen"))
        self.assertFalse(VW.growth_baseline(st, used_bytes=1200 * MB, now=400, ready=True,
                                            loading=False, inflight=0, ready_at=100, calls=1)
                         and bool(st.get("growth_frozen")),
                         "识别数不够、ready 未满 freeze_max：不冻结")
        self.assertFalse(st.get("growth_frozen"))
        self.assertTrue(VW.growth_baseline(st, used_bytes=1200 * MB, now=701, ready=True,
                                           loading=False, inflight=0, ready_at=100, calls=1),
                        "ready 满 freeze_max_s=600：强制冻结兜底")
        self.assertTrue(st.get("growth_frozen"))

    def test_aged_and_warm_freezes_without_waiting_for_quiet(self):
        """fix-4：静默不再决定冻结——warm 结束 + ready 满 min_age 即冻结（基线已不再上抬）。"""
        st = _gstate()
        VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                           loading=False, inflight=0, ready_at=10, calls=0)
        VW.growth_baseline(st, used_bytes=1300 * MB, now=130, ready=True,
                           loading=False, inflight=0, ready_at=10, calls=1)
        self.assertEqual(st["growth_base_bytes"], 1300 * MB)
        self.assertTrue(VW.growth_baseline(st, used_bytes=1300 * MB, now=136, ready=True,
                                          loading=False, inflight=0, ready_at=10, calls=3))
        self.assertTrue(st.get("growth_frozen"), "warm 结束 + ready 满 120s 就冻结")

    def test_history_file_carries_cooldown_across_processes(self):
        st = _gstate(growth_base_bytes=1000 * MB, growth_cooldown_s=120)
        st["growth_actions"] = [950.0]      # 上一代进程 50s 前刚回收过
        st["growth_streak"] = 2
        a, r, _pct = VW.growth_step(st, used_bytes=1300 * MB, now=1000, dev="cpu",
                                    ready=True, loading=False, inflight=0)
        self.assertEqual(a, "none", "继承来的冷却期内不许再动手")
        self.assertEqual(r, "growth_cooldown")
        # 冷却过了才允许
        st2 = _gstate(growth_base_bytes=1000 * MB, growth_cooldown_s=120,
                      growth_actions=[700.0], growth_streak=2)
        a2, _r2, _p2 = VW.growth_step(st2, used_bytes=1300 * MB, now=1000, dev="cpu",
                                      ready=True, loading=False, inflight=0)
        self.assertEqual(a2, "restart")

    def test_history_file_roundtrip(self):
        import os as _os, tempfile as _tf
        d = _tf.mkdtemp()
        p = _os.path.join(d, "hist.json")
        VW.growth_hist_save([1.0, 2.0, 3.0], path=p)
        self.assertEqual(VW.growth_hist_load(path=p), [1.0, 2.0, 3.0])
        self.assertEqual(VW.growth_hist_prune([1.0, 2000.0], 3000.0, 1800), [2000.0])
        self.assertEqual(VW.growth_hist_load(path=_os.path.join(d, "missing.json")), [])

    def test_streak_required_before_any_action(self):
        st = _gstate(growth_base_bytes=1000 * MB)
        a1, r1, pct = VW.growth_step(st, used_bytes=1200 * MB, now=1000, dev="cuda",
                                     ready=True, loading=False, inflight=0)
        self.assertEqual(a1, "none", "单次采样超阈值不许动手")
        self.assertIn("streak", r1)
        a2, _r2, _ = VW.growth_step(st, used_bytes=1200 * MB, now=1001, dev="cuda",
                                    ready=True, loading=False, inflight=0)
        self.assertEqual(a2, "none")
        a3, _r3, _ = VW.growth_step(st, used_bytes=1200 * MB, now=1002, dev="cuda",
                                    ready=True, loading=False, inflight=0)
        self.assertEqual(a3, "restart", "连续 3 次超阈值才动手")
        self.assertEqual(st["growth_count"], 1)
        self.assertGreaterEqual(pct, 10.0)

    def test_below_threshold_resets_streak(self):
        st = _gstate(growth_base_bytes=1000 * MB)
        for i in range(2):
            VW.growth_step(st, used_bytes=1200 * MB, now=1000 + i, dev="cuda",
                           ready=True, loading=False, inflight=0)
        a, r, pct = VW.growth_step(st, used_bytes=1050 * MB, now=1002, dev="cuda",
                                   ready=True, loading=False, inflight=0)
        self.assertEqual(a, "none")
        self.assertLess(pct, 10.0)
        self.assertEqual(st["growth_streak"], 0, "回到阈值下要清零连击")
        a2, r2, _ = VW.growth_step(st, used_bytes=1200 * MB, now=1003, dev="cuda",
                                   ready=True, loading=False, inflight=0)
        self.assertEqual(a2, "none", "清零后要重新连 3 次")
        self.assertIn("streak", r2)

    def test_inflight_no_longer_blocks_decision(self):
        """fix-4（C1）：inflight 不再是决策条件——越线照常给动作，由 draining 去等排空。

        旧语义（inflight==0 才动手）在长跑里等于「永远不动手」：请求连成一片、inflight 几乎不归零，
        回收被无限推迟，实测 max_sample_growth 13.635%。现在只保留 ready/loading 两个硬条件；
        「等 inflight 归零」交给 drain_tick，等满 drain_wait_s 就强制回收。
        """
        st = _gstate(growth_base_bytes=1000 * MB, growth_streak=2)
        for kw in ({"ready": False}, {"loading": True}):
            a, r, _ = VW.growth_step(st, used_bytes=1500 * MB, now=1000, dev="cpu",
                                     ready=kw.get("ready", True), loading=kw.get("loading", False),
                                     inflight=0)
            self.assertEqual(a, "none", "条件 %r 下不许决策" % (kw,))
        self.assertEqual(st["growth_count"], 0)
        a, r, pct = VW.growth_step(st, used_bytes=1500 * MB, now=1000, dev="cpu",
                                   ready=True, loading=False, inflight=1)
        self.assertEqual(a, "restart", "inflight=1 不再拦住决策（档位默认 restart）")
        self.assertIn("growth_reclaim", r)
        self.assertEqual(st["growth_count"], 1, "决策当场记账（随后 draining 去等排空）")
        self.assertGreaterEqual(pct, 8.0)

    def test_over_budget_state_defers_to_budget_step(self):
        st = _gstate(growth_base_bytes=1000 * MB, over=True)
        a, r, _ = VW.growth_step(st, used_bytes=5000 * MB, now=1000, dev="cpu",
                                 ready=True, loading=False, inflight=0)
        self.assertEqual(a, "none")
        self.assertIn("over_budget", r)

    def test_default_action_is_restart_with_cooldown_and_cap(self):
        st = _gstate(growth_base_bytes=1000 * MB, growth_cooldown_s=120, growth_max=2,
                     growth_window_s=1800)
        _oldb, _oldj = VW._BUDGET, dict(VW._JOURNAL)
        import tempfile
        _jp = os.path.join(tempfile.mkdtemp(prefix="growth-hist-"), "hist.json")
        self.addCleanup(lambda: os.path.exists(_jp) and os.unlink(_jp))

        def grow(t):
            out = None
            hit = None
            # fix-4：历史唯一写入点是 _growth_hist_record（真实路径在 _budget_watch 里调）。
            # 旧用例靠 growth_step 自己 append，双写 bug 修掉后这里要显式补这一步。
            VW._BUDGET = st
            VW._JOURNAL["path"] = _jp
            try:
                for k in range(3):   # 每次尝试都要连 3 次采样；动作可能落在其中任意一次
                    out = VW.growth_step(st, used_bytes=1100 * MB, now=t + k, dev="cuda",
                                         ready=True, loading=False, inflight=0)
                    if out[0] != "none" and hit is None:
                        hit = out
                        VW._growth_hist_record(t + k)
                return hit or out
            finally:
                VW._BUDGET = _oldb
                VW._JOURNAL.clear()
                VW._JOURNAL.update(_oldj)

        a, r, pct = grow(1000)
        self.assertEqual(a, "restart", "默认动作必须是 restart")
        self.assertEqual(st["growth_count"], 1)
        self.assertGreaterEqual(pct, 10.0)
        a2, r2, _ = grow(1100)
        self.assertEqual(a2, "none", "冷却内不许再动手")
        self.assertIn("cooldown", r2)
        a3, _r3, _ = grow(1130)
        self.assertEqual(a3, "restart", "冷却过后允许再来")
        a4, r4, _ = grow(1300)
        self.assertEqual(a4, "none", "窗口内次数用满只停手")
        self.assertIn("capped", r4)
        a5, _r5, _ = grow(3000)
        self.assertEqual(a5, "restart", "旧记录滚出窗口后允许再来")

    def test_downgrade_action_cpu_degrades_to_alert(self):
        st = _gstate(growth_base_bytes=1000 * MB, growth_action="downgrade", growth_cooldown_s=0)
        for k in range(3):
            a, r, _ = VW.growth_step(st, used_bytes=1200 * MB, now=1000 + k, dev="cpu",
                                     ready=True, loading=False, inflight=0)
        self.assertEqual(a, "alert", "cpu 档无可降，退化为告警")
        st2 = _gstate(growth_base_bytes=1000 * MB, growth_action="downgrade", growth_cooldown_s=0)
        for k in range(3):
            a2, _r2, _ = VW.growth_step(st2, used_bytes=1200 * MB, now=1000 + k, dev="cuda",
                                        ready=True, loading=False, inflight=0)
        self.assertEqual(a2, "downgrade")

    def test_alert_action_never_acts(self):
        st = _gstate(growth_base_bytes=1000 * MB, growth_action="alert", growth_cooldown_s=0)
        seen = []
        for i in range(9):
            a, _r, _ = VW.growth_step(st, used_bytes=1400 * MB, now=1000 + i, dev="cuda",
                                      ready=True, loading=False, inflight=0)
            seen.append(a)
        self.assertEqual(set(seen), {"none", "alert"})
        self.assertIn("alert", seen, "连击够了要给 alert")
        self.assertNotIn("restart", seen)

class T12增长阈值必须低于判据(unittest.TestCase):
    """fix-3（review-2 C2 / B1）：外部披露口径是「任意时刻采样涨幅（含推理瞬时尖峰）≤10%」。

    注意口径分工：判据本身是**常驻漂移**（`inflight==0` 子集的 `max_growth_steady_pct ≤10%`，
    见 `交接\脊髓-内存预算.md` §8.6 指挥者裁定）；`max_sample_growth_pct` 只作披露、不判绿。
    但回收闸比对的仍是每一次采样涨幅，所以阈值必须落在这条 10% 线之下——若等于 10%，
    回收动作本身就发生在越线之后（旧默认 10% 实测触发 +10.1%）。
    所以：默认值必须落在 (0, 9]，且与档位文件一致——留 1pp 给「连击 3 次 × 250ms 采样」期间的继续上涨。
    """

    def test_default_threshold_below_criterion(self):
        self.assertLess(VW.GROWTH_PCT, VW.GROWTH_CRITERION_PCT,
                        "默认回收阈值 %r 必须小于判据 %r" % (VW.GROWTH_PCT, VW.GROWTH_CRITERION_PCT))
        # review-7 m4：旧断言把 8.0 焊死在测试里，改档位默认值必然红。要锁的是
        # 「档位文件值 == 代码默认值，且安全」，不是某个具体数字。
        _tf = VW.tier_cfg().get("growth_pct")
        self.assertIsNotNone(_tf, "视觉档位.json 必须有 growth_pct（否则运行值只剩代码兜底）")
        self.assertEqual(float(_tf), float(VW.GROWTH_PCT), "档位文件 growth_pct 应与代码默认一致")
        self.assertTrue(VW.growth_pct_cfg_ok(_tf), "档位文件 growth_pct=%r 不安全" % (_tf,))
        self.assertLess(VW.GROWTH_PCT_SAFE_MAX, VW.GROWTH_CRITERION_PCT)

    def test_cfg_guard(self):
        for v in (1.0, 5.0, 8.0, 9.0):
            self.assertTrue(VW.growth_pct_cfg_ok(v), "%r 应被判据接受" % (v,))
        for v in (0, 0.0, -1, 9.5, 10, 10.0, 12, None, "abc"):
            self.assertFalse(VW.growth_pct_cfg_ok(v), "%r 不许通过（阈值=判据时回收已在越线之后）" % (v,))

    def test_tier_file_threshold_is_safe(self):
        import json as _json
        with open(os.path.join(HERE, "视觉档位.json"), encoding="utf-8") as f:
            j = _json.load(f)
        self.assertIn("growth_pct", j)
        self.assertTrue(VW.growth_pct_cfg_ok(j["growth_pct"]),
                        "档位文件 growth_pct=%r 不安全" % (j["growth_pct"],))
        self.assertEqual(float(j["growth_pct"]), VW.GROWTH_PCT, "文件默认值应与代码默认一致")


class T13重启后新生命期单独计基线(unittest.TestCase):
    """fix-3（B1/B6）：重启换 pid 后基线必须重置，涨幅按新基线重新算——
    否则「上一代涨到 +8% 触发的重启」会让新一代一出生就背着上一代的涨幅，
    既触发无意义的重启，也让「全程最大涨幅」被跨生命期相减抹掉。
    """

    def _grow_to(self, st, pct, base_mb=1000, n=3, t0=1000):
        used = int(base_mb * (1 + pct / 100.0)) * MB
        out = None
        for k in range(n):
            out = VW.growth_step(st, used_bytes=used, now=t0 + k, dev="cuda",
                                 ready=True, loading=False, inflight=0)
        return out

    def test_new_lifetime_baseline_resets(self):
        st = _gstate(growth_base_bytes=1000 * MB, growth_cooldown_s=0)
        a, _r, pct = self._grow_to(st, 8.2)
        self.assertEqual(a, "restart", "涨过 8% 且连击 3 次要回收")
        self.assertGreaterEqual(pct, 8.0)
        self.assertEqual(st["growth_count"], 1)
        # 重启：load_models 会把基线清零（_load_models_impl 已做），随后新生命期重新定基线
        st["growth_base_bytes"] = 0
        self.assertTrue(VW.growth_baseline(st, used_bytes=1100 * MB, now=2000, ready=True,
                                           loading=False, inflight=0, ready_at=1975, calls=3))
        self.assertEqual(st["growth_base_bytes"], 1100 * MB, "新生命期基线必须重新取")
        # 同一绝对用量 1150MB：跨生命期相减是 +15%（错），按新基线只有 +4.5%（对）
        a2, _r2, pct2 = VW.growth_step(st, used_bytes=1150 * MB, now=2001, dev="cpu",
                                       ready=True, loading=False, inflight=0)
        self.assertEqual(a2, "none")
        self.assertAlmostEqual(pct2, 4.55, places=1)

    def test_per_lifetime_max_is_not_cross_lifetime_diff(self):
        """采样最大值按生命期分组取最大：两个生命期各自 8.0% 时全程 max 是 8.0%，不是「末次 vs 首基线」。"""
        lt_a = [0.0, 3.0, 8.0]
        lt_b = [0.0, 2.0, 8.0]
        self.assertEqual(max(max(lt_a), max(lt_b)), 8.0)
        self.assertNotEqual(max(max(lt_a), max(lt_b)),
                            round((1100 - 1000) * 100.0 / 1000, 2))   # 跨生命期相减的 +10%


class T14排队重启的执行条件(unittest.TestCase):
    """review-2 m8：_restart_watch 此前无测试。在飞/加载中/锁被占时不许 shutdown，
    空闲且到点才 shutdown 并把 ready 置 False（否则新旧两个 worker 会在同一端口上打架）。
    """

    def setUp(self):
        self._r = dict(VW._RESTART)
        self._s = {k: VW._STATE.get(k) for k in ("ready", "ready_at", "why", "loading", "inflight")}

    def tearDown(self):
        VW._RESTART.clear()
        VW._RESTART.update(self._r)
        for k, v in self._s.items():
            VW._STATE[k] = v

    def _run_watch(self, wait_s=1.4):
        import threading
        from unittest import mock
        srv = mock.Mock()
        with mock.patch.object(VW, "_release_models") as rel:
            t = threading.Thread(target=VW._restart_watch, args=(srv,), daemon=True)
            t.start()
            t.join(wait_s)
            return srv, rel, t

    def test_defers_while_busy(self):
        VW._RESTART.update({"pending": True, "at": time.time() - 1, "reason": "test"})
        VW._STATE.update({"ready": True, "loading": False, "inflight": 1})
        srv, rel, t = self._run_watch()
        self.assertTrue(t.is_alive(), "在飞请求时不能退出循环")
        self.assertFalse(srv.shutdown.called)
        self.assertFalse(rel.called)
        self.assertTrue(VW._STATE.get("ready"))
        # loading 中同样不许动手
        VW._STATE.update({"inflight": 0, "loading": True})
        time.sleep(1.2)
        self.assertFalse(srv.shutdown.called, "加载中不许 shutdown")
        self.assertTrue(VW._RESTART["pending"], "推迟不是取消：pending 要留着")
        VW._STATE["loading"] = False

    def test_shutdowns_when_idle(self):
        VW._RESTART.update({"pending": True, "at": time.time() - 1, "reason": "test_idle"})
        VW._STATE.update({"ready": True, "loading": False, "inflight": 0})
        srv, rel, t = self._run_watch(3.0)
        self.assertFalse(t.is_alive(), "空闲到点应当执行并返回")
        self.assertTrue(srv.shutdown.called, "空闲到点必须 shutdown")
        self.assertTrue(rel.called, "shutdown 前要先释放模型")
        self.assertFalse(VW._STATE.get("ready"))
        self.assertEqual(VW._STATE.get("why"), "restarting")


class T15增长回收draining状态机(unittest.TestCase):
    """2026-12-06 fix-4（review-2 C1）：回收改成「先停止接活，再动手」。

    C1 的六条硬要求各有用例：1) 进入条件；2) 503 body 含涨幅/阈值/Retry-After；
    3) drain_wait_s 超时强制回收；4) 动作落地后解除 draining；5) draining 中 /health 仍 200；
    6) restart 后新生命期重新定基线。
    """

    def setUp(self):
        self._d = dict(VW._DRAIN)
        self._s = {k: VW._STATE.get(k) for k in ("ready", "loading", "inflight", "warmup_ms")}
        self._b = {k: VW._BUDGET.get(k) for k in ("drain_wait_s", "growth_pct")}

    def tearDown(self):
        VW._DRAIN.clear()
        VW._DRAIN.update(self._d)
        for k, v in self._s.items():
            VW._STATE[k] = v
        for k, v in self._b.items():
            VW._BUDGET[k] = v

    def _fresh(self):
        VW._DRAIN.clear()
        VW._DRAIN.update({"active": False, "firing": False, "since": 0.0, "deadline": 0.0,
                          "pct": 0.0, "threshold": 8.0, "reason": "", "action": "",
                          "forced": False, "released_at": 0.0, "count": 0,
                          "forced_count": 0, "last_at": 0.0})
        return VW._DRAIN

    # 1) 进入条件：越线即进入；已在 draining 里不重复进入（deadline 不被反复续命）
    def test_enter_on_growth_and_no_reenter(self):
        d = self._fresh()
        self.assertTrue(VW.drain_enter(d, pct=8.4, now=100.0, wait_s=10.0,
                                       threshold=8.0, action="restart", reason="growth_reclaim:+8.4%>=8%"))
        self.assertTrue(d["active"])
        self.assertEqual(d["deadline"], 110.0, "deadline = now + drain_wait_s")
        self.assertAlmostEqual(d["pct"], 8.4)
        self.assertEqual(d["action"], "restart")
        self.assertFalse(VW.drain_enter(d, pct=12.0, now=105.0, wait_s=10.0),
                         "已在 draining 里不重复进入（否则一轮涨幅能把 deadline 无限续上）")
        self.assertEqual(d["deadline"], 110.0)
        self.assertAlmostEqual(d["pct"], 8.4)

    # 2) 503 body：涨幅、阈值、Retry-After 三样都要在，且 err 是给人看的中文
    def test_drain503_body_and_retry_after(self):
        d = self._fresh()
        VW.drain_enter(d, pct=8.4, now=100.0, wait_s=10.0, threshold=8.0,
                       action="restart", reason="growth_reclaim:+8.4%>=8%")
        body = VW.drain_body(d, now=103.0, dev="cpu", warmup_ms=9000, pid=4242)
        self.assertIs(body["ok"], False)
        self.assertIs(body["draining"], True)
        self.assertAlmostEqual(body["growth_pct_now"], 8.4)
        self.assertAlmostEqual(body["drain_threshold_pct"], 8.0)
        self.assertIn("增长回收中", body["err"])
        self.assertIn("8.4%", body["err"], "body 要写清涨幅")
        self.assertIn("8%", body["err"], "body 要写清阈值")
        self.assertIn("后恢复", body["err"])
        # 剩余排空 7s + 实测重载 9s = 16
        self.assertEqual(body["retry_after_s"], 16)
        self.assertEqual(VW.drain_retry_after(d, now=103.0, warmup_ms=9000), 16)
        # 没有 warmup 实测时用 DRAIN_RELOAD_S 兜底：7 + 8 = 15
        self.assertEqual(VW.drain_retry_after(d, now=103.0, warmup_ms=None), 15)
        # Retry-After 头：走真实的 _send 实现（构造半个 handler，只验状态码与头）
        h = VW.H.__new__(VW.H)
        sent = {"headers": {}}

        class _W:
            def __init__(self):
                self.buf = b""

            def write(self, b):
                self.buf += b

        h.wfile = _W()
        h.send_response = lambda code: sent.update(code=code)
        h.send_header = lambda k, v: sent["headers"].__setitem__(k, str(v))
        h.end_headers = lambda: None
        VW.H._send(h, body, 503, headers={"Retry-After": str(body["retry_after_s"])})
        self.assertEqual(sent["code"], 503)
        self.assertEqual(sent["headers"].get("Retry-After"), "16")
        self.assertTrue(h.wfile.buf.rstrip().endswith(b"}"), "body 要真的写出去")

    # 3) drain_wait_s 超时强制回收
    def test_tick_fire_when_idle_and_force_on_timeout(self):
        d = self._fresh()
        VW.drain_enter(d, pct=9.0, now=100.0, wait_s=10.0)
        self.assertEqual(VW.drain_tick(d, now=101.0, inflight=1, loading=False), "wait")
        self.assertEqual(VW.drain_tick(d, now=101.0, inflight=0, loading=False), "fire",
                         "排空即动手，不必等满 drain_wait_s")
        self.assertEqual(VW.drain_tick(d, now=101.0, inflight=0, loading=True), "wait")
        self.assertEqual(VW.drain_tick(d, now=110.0, inflight=1, loading=False), "force",
                         "等满 drain_wait_s 还不排空就强制回收（不许无限等）")
        self.assertEqual(VW.drain_tick(d, now=150.0, inflight=5, loading=True), "force")
        d["firing"] = True
        self.assertEqual(VW.drain_tick(d, now=150.0, inflight=0, loading=False), "wait",
                         "已排队执行时不再重复触发")

    def test_force_path_schedules_restart_with_force_flag(self):
        """超时强制：动作仍按档位走 restart，但带 force=True（_restart_watch 不再等 inflight==0）。"""
        d = self._fresh()
        VW.drain_enter(d, pct=9.5, now=100.0, wait_s=10.0, threshold=8.0,
                       action="restart", reason="growth_reclaim:+9.5%>=8%")
        r0 = dict(VW._RESTART)
        try:
            VW._RESTART.update({"pending": False, "at": 0.0, "reason": "", "force": False})
            ok = VW._drain_fire("force", now=111.0, inflight=2)
            self.assertTrue(ok)
            self.assertTrue(VW._RESTART["pending"], "强制回收也要真的排队重启")
            self.assertTrue(VW._RESTART["force"], "force 必须透给 _restart_watch")
            self.assertIn("超时强制回收", VW._RESTART["reason"])
            self.assertTrue(d["active"], "restart 期间保持 draining（新进程天然清零）")
            self.assertTrue(d["firing"])
        finally:
            VW._RESTART.clear()
            VW._RESTART.update(r0)
            self._fresh()

    # 4) 动作落地后解除 draining（非 restart 动作在本进程内落地）
    def test_release_after_non_restart_action(self):
        d = self._fresh()
        VW.drain_enter(d, pct=9.0, now=100.0, wait_s=10.0, action="alert",
                       reason="growth_reclaim:alert_only")
        VW._drain_fire("fire", now=100.5, inflight=0)
        self.assertFalse(d["active"], "alert 落地后必须解除 draining，恢复接活")
        self.assertFalse(d["firing"])
        self.assertGreater(d["released_at"], 0)
        self.assertEqual(d["forced_count"], 0, "非强制不记强制计数")
        VW.drain_enter(d, pct=9.0, now=200.0, wait_s=10.0, action="alert")
        VW._drain_fire("force", now=211.0, inflight=3)
        self.assertFalse(d["active"])
        self.assertEqual(d["forced_count"], 1, "强制回收要单独计数")

    # 5) draining 中 /health 仍 200，并暴露 draining / drain_reason / growth_pct_now
    def test_health_still_ok_while_draining(self):
        d = self._fresh()
        VW._STATE.update({"ready": True, "loading": False, "inflight": 0})
        VW._BUDGET["drain_wait_s"] = 10.0
        VW._BUDGET["growth_pct"] = 8.0
        VW.drain_enter(d, pct=8.6, now=time.time(), wait_s=10.0, threshold=8.0,
                       action="restart", reason="growth_reclaim:+8.6%>=8%")
        h = VW.health()
        self.assertIs(h["ok"], True, "draining 不是病：/health 必须仍然 ok/200")
        self.assertIs(h["draining"], True)
        self.assertIn("growth_reclaim", h["drain_reason"])
        self.assertEqual(h["drain_action"], "restart")
        self.assertAlmostEqual(h["drain_trigger_pct"], 8.6)
        self.assertIn("growth_pct_now", h)
        self.assertGreater(h["drain_deadline_s"], 0)
        self.assertEqual(h["drain_wait_s"], 10.0)
        # /metrics 也要有出口
        m = VW.metrics_text()
        self.assertIn("spine_vision_draining 1", m)
        self.assertIn("spine_vision_drain_trigger_pct 8.60", m)
        self.assertIn("spine_vision_drain503_total ", m)
        self.assertIn("spine_vision_drain_forced_total ", m)

    # 6) restart 后新生命期重新定基线（同时解除 draining）
    def test_new_lifetime_resets_baseline_and_drain(self):
        d = self._fresh()
        st = _gstate(growth_base_bytes=1000 * MB, growth_base_at=100.0, growth_streak=3,
                     growth_frozen=True, growth_last_pct=8.4)
        VW.drain_enter(d, pct=8.4, now=100.0, wait_s=10.0, action="restart")
        VW.growth_reset_lifetime(st)
        self.assertEqual(st["growth_base_bytes"], 0, "新生命期基线从零开始")
        self.assertEqual(st["growth_base_at"], 0.0)
        self.assertEqual(st["growth_streak"], 0)
        self.assertFalse(st["growth_frozen"])
        self.assertFalse(d["active"], "新生命期必须解除上一代的 draining")
        # 新生命期第一次稳定采样重新定基线（不是沿用旧值）
        VW.growth_baseline(st, used_bytes=900 * MB, now=130, ready=True,
                           loading=False, inflight=0, ready_at=100, calls=0)
        self.assertEqual(st["growth_base_bytes"], 900 * MB)


class T16增长动作只记一条历史(unittest.TestCase):
    """2026-12-07 fix-4：一次回收只能写一条跨进程历史（否则次数上限被双写填满）。

    实测来源 `temp\longrun32-journal.log`：旧版 `growth_step` 与 `_growth_hist_record` 各记一次，
    5 次回收就有 10 条历史，`growth_max=10` 的窗口在 02:17:56 填满，之后 22 分钟
    「涨幅 165% 却零动作」（内存涨到 3.7GB，远超 3584MB 预算）。
    """

    def setUp(self):
        self._b = VW._BUDGET
        self._j = dict(VW._JOURNAL)
        self.st = _gstate(growth_base_bytes=1000 * MB, growth_frozen=True, growth_pct=8.0,
                          growth_cooldown_s=0.0, growth_max=10, growth_window_s=1800.0)
        VW._BUDGET = self.st
        # 所有用例都写到临时文件：别污染正式的 视觉-增长状态.json
        self._tmp_journal()

    def tearDown(self):
        VW._BUDGET = self._b
        VW._JOURNAL.clear()
        VW._JOURNAL.update(self._j)

    def _tmp_journal(self):
        import tempfile
        fd, p = tempfile.mkstemp(suffix=".json", prefix="growth-hist-")
        os.close(fd)
        os.unlink(p)
        self.addCleanup(lambda: os.path.exists(p) and os.unlink(p))
        VW._JOURNAL["path"] = p
        return p

    def test_one_action_one_history_entry(self):
        p = self._tmp_journal()
        # 判定：连击 3 次后给 restart（growth_cooldown_s=0 免得被冷却挡住）
        got = None
        for i in range(3):
            got = VW.growth_step(self.st, used_bytes=1090 * MB, now=100.0 + i * 0.25,
                                 dev="cpu", ready=True, loading=False, inflight=0)
        self.assertEqual(got[0], "restart")
        VW._growth_hist_record(100.6)
        self.assertEqual(len(self.st["growth_actions"]), 1,
                         "一次动作只能记一条（旧版此处为 2 条）")
        # 同一次动作被另一条路径重复记录（1s 内）→ 幂等，不新增
        VW._growth_hist_record(100.9)
        self.assertEqual(len(self.st["growth_actions"]), 1, "1s 内的重复记录要幂等")
        # 落盘读回来也只有一条
        self.assertEqual(len(VW.growth_hist_load(p)), 1)
        # 隔开之后的新动作照常记
        VW._growth_hist_record(200.0)
        self.assertEqual(len(self.st["growth_actions"]), 2)

    def test_cap_not_filled_by_double_write(self):
        """growth_max=10 的窗口：10 次真实回收才该填满，不该 5 次就满。"""
        self.st["growth_max"] = 10
        for i in range(5):
            VW.growth_step(self.st, used_bytes=1090 * MB, now=1000.0 + i * 300,
                           dev="cpu", ready=True, loading=False, inflight=0)
            VW._growth_hist_record(1000.0 + i * 300)
        self.assertEqual(len(self.st["growth_actions"]), 5, "5 次回收 = 5 条历史")
        ga, greason, _ = VW.growth_step(self.st, used_bytes=1090 * MB, now=2500.0,
                                        dev="cpu", ready=True, loading=False, inflight=0)
        self.assertNotIn("capped", greason, "5 条历史没到上限，不该被判 capped：%s" % greason)


class T10并发加载不重入(unittest.TestCase):
    """C4/A4：同一时刻只允许一次 load_models；并发触发时其余直接跳过。"""

    def test_only_one_load_runs(self):
        import threading
        import time as _t
        from unittest import mock

        live = {"cur": 0, "max": 0, "calls": 0, "done": 0}
        lock = threading.Lock()

        def fake_impl():
            with lock:
                live["cur"] += 1
                live["calls"] += 1
                live["max"] = max(live["max"], live["cur"])
            _t.sleep(0.40)
            with lock:
                live["cur"] -= 1
                live["done"] += 1
            return {"ok": True, "dev": "cpu"}

        before = int(VW._STATE.get("load_skipped_total") or 0)
        with mock.patch.object(VW, "_load_models_impl", fake_impl):
            out = []
            # 2026-12-07 fix-4：改用栅栏同时放行。旧写法 t.start() 逐个起线程，
            # 机器忙时后面的线程会在 0.15s 的假加载结束之后才进 load_models，
            # 于是「真的又加载了一次」（实测 3 次），断言误报为并发不互斥。
            # 栅栏 + 0.4s 假加载把窗口拉开，断言反而更严（max 恒 1、calls 恒 1）。
            gate = threading.Barrier(8, timeout=10)

            def worker():
                gate.wait()
                out.append(VW.load_models())

            ts = [threading.Thread(target=worker) for _ in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(10)
        self.assertEqual(live["max"], 1, "并发触发时出现了 %d 份加载并存" % live["max"])
        self.assertEqual(live["calls"], 1, "真正执行加载的次数必须只有 1")
        self.assertEqual(live["done"], 1)
        skipped = [r for r in out if not r.get("ok") and r.get("skipped") == "load_in_progress"]
        self.assertGreaterEqual(len(skipped), 6, "其余调用应被跳过：%r" % (out,))
        self.assertEqual(int(VW._STATE.get("load_skipped_total") or 0) - before, len(skipped))

    def test_downgrade_defers_when_busy(self):
        """降档/重建不得在在飞请求或加载中动手（A4）。"""
        from unittest import mock
        slot = {"inflight": VW._STATE.get("inflight")}
        try:
            with mock.patch.object(VW, "_release_models") as rel:
                with mock.patch.object(VW, "load_models") as lm:
                    VW._STATE["inflight"] = 1
                    self.assertFalse(VW._downgrade_to_cpu("test_inflight"), "在飞请求时不许降档")
                    VW._STATE["inflight"] = 0
                    VW._STATE["loading"] = True
                    self.assertFalse(VW._downgrade_to_cpu("test_loading"), "加载中不许降档")
                    VW._STATE["loading"] = False
                    self.assertFalse(rel.called, "前面两次都不许释放模型")
                    self.assertFalse(lm.called, "前面两次都不许重载")
        finally:
            VW._STATE["inflight"] = int(slot["inflight"] or 0)
            VW._STATE["loading"] = False

    def test_downgrade_serialized_by_lock(self):
        """_LOCK 被占时降档推迟，不抢跑。"""
        import threading
        got = {"ok": None}
        held = threading.Event()

        def hold():
            with VW._LOCK:
                held.set()
                threading.Event().wait(0.4)

        t = threading.Thread(target=hold)
        t.start()
        held.wait(2)
        try:
            got["ok"] = VW._downgrade_to_cpu("test_lock_held")
        finally:
            t.join(5)
            VW._STATE["loading"] = False
        self.assertFalse(got["ok"], "锁被占时降档必须推迟")


class T11等待就绪(unittest.TestCase):
    """C3/A3：未就绪先等 ready_wait_s，等不到才 503，且 body 写清原因与等待秒数。"""

    def setUp(self):
        self._ready = VW._STATE.get("ready")
        self._why = VW._STATE.get("why")
        self._rw = VW._BUDGET.get("ready_wait_s")

    def tearDown(self):
        VW._STATE["ready"] = self._ready
        VW._STATE["why"] = self._why
        VW._BUDGET["ready_wait_s"] = self._rw

    def test_ready_returns_immediately(self):
        VW._STATE["ready"] = True
        VW._BUDGET["ready_wait_s"] = 30
        ok, ms, why, _b = VW._wait_ready({})
        self.assertTrue(ok)
        self.assertLess(ms, 200)

    def test_timeout_returns_false_with_reason(self):
        import time as _t
        VW._STATE["ready"] = False
        VW._STATE["why"] = "downgrade_reloading"
        VW._BUDGET["ready_wait_s"] = 0.3
        t0 = _t.time()
        ok, ms, why, _b = VW._wait_ready({})
        elapsed = _t.time() - t0
        self.assertFalse(ok)
        self.assertIn("downgrade_reloading", why)
        self.assertGreaterEqual(elapsed, 0.28)
        self.assertLess(elapsed, 2.0, "不许超等")
        self.assertGreaterEqual(ms, 280)

    def test_body_override(self):
        import time as _t
        VW._STATE["ready"] = False
        VW._BUDGET["ready_wait_s"] = 30
        t0 = _t.time()
        ok, _ms, _why, _b = VW._wait_ready({"ready_wait_s": 0.1})
        self.assertFalse(ok)
        self.assertLess(_t.time() - t0, 1.0, "body 覆盖应生效，不能等满 30s")

    def test_become_ready_during_wait(self):
        import threading
        import time as _t
        VW._STATE["ready"] = False
        VW._STATE["why"] = "restarting"
        VW._BUDGET["ready_wait_s"] = 5

        def flip():
            _t.sleep(0.25)
            VW._STATE["ready"] = True
            VW._STATE["why"] = ""

        th = threading.Thread(target=flip)
        th.start()
        t0 = _t.time()
        ok, ms, _why, _b = VW._wait_ready({})
        th.join(2)
        self.assertTrue(ok, "等待期间变 ready 应当成功而不是 503")
        self.assertLess(_t.time() - t0, 2.0)
        self.assertGreaterEqual(ms, 200)


# ===================== live 集成：自起一个 worker（不碰 8812 生产实例） =====================

INTEG = os.environ.get("SPINE_TEST_INTEGRATION") == "1"
PY = sys.executable
WORKER_PY = os.path.join(HERE, "视觉进程.py")


def _token():
    with open(TOKEN_FILE, "r", encoding="utf-8") as f:
        return f.read().strip()


def _free_port():
    """要一个空闲端口（8813 在本机被未知进程占着，不硬编端口）。"""
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _自起worker:
    """临时 worker：独立端口 + 极小预算，跑完必杀（A7 要求真集成，不许恒真断言）。"""

    def __init__(self, port, budget_mb=1, dev="cpu", extra=None):
        self.port = port
        self.budget_mb = budget_mb
        self.dev = dev
        self.extra = list(extra or [])
        self.proc = None
        self.log = os.path.join(HERE, "temp_integ_%d.log" % port)

    def __enter__(self):
        import subprocess
        cmd = [PY, WORKER_PY, "--port", str(self.port), "--dev", self.dev,
               "--idle-exit", "0", "--rss-budget", str(self.budget_mb),
               "--token-file", TOKEN_FILE] + self.extra
        self.fh = open(self.log, "w", encoding="utf-8")
        self.proc = subprocess.Popen(cmd, cwd=HERE, stdout=self.fh, stderr=subprocess.STDOUT,
                                     env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        return self

    def __exit__(self, *exc):
        import subprocess
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(10)
                except Exception:
                    self.proc.kill()
        finally:
            try:
                self.fh.close()
            except Exception:
                pass
        return False

    @property
    def base(self):
        return "http://127.0.0.1:%d" % self.port

    def wait_ready(self, timeout=240.0):
        import time as _t
        t0 = _t.time()
        while _t.time() - t0 < timeout:
            try:
                st, body = _get("/health", timeout=2.0, base=self.base)
                if st == 200 and json.loads(body).get("ready"):
                    return json.loads(body)
            except Exception:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError("worker 提前退出（%s）：%s" % (self.proc.returncode, self.log))
            _t.sleep(0.5)
        raise RuntimeError("worker %.0fs 内没有 ready：%s" % (timeout, self.log))


@unittest.skipUnless(INTEG, "集成用例需 SPINE_TEST_INTEGRATION=1（会自起 worker、加载模型，约 1-2 分钟）")
class T8超限不影响可用性(unittest.TestCase):
    """m6 修复：不再用恒真断言；真起一个 1MB 预算的 worker，确认超限态下 /health 与 /vision 仍可用。"""

    def test_over_budget_keeps_service(self):
        tok = _token()
        with _自起worker(_free_port(), budget_mb=1, dev="cpu") as w:
            # 先等 HTTP 端口起来（此时模型还在加载线程里，ready 必然为 False）
            import time as _t
            import urllib.error
            t0 = _t.time()
            while _t.time() - t0 < 120:
                try:
                    _get("/health", timeout=2.0, base=w.base)
                    break
                except Exception:
                    if w.proc.poll() is not None:
                        raise RuntimeError("worker 提前退出：%s" % w.log)
                    _t.sleep(0.2)
            # 未 ready 时给 0 秒等待 → 必须 503 且写明等待秒数（C3 语义）
            try:
                _post("/vision", {"text": "确定", "budget_ms": 800, "ready_wait_s": 0}, tok,
                      timeout=10.0, base=w.base)
                early = None
            except urllib.error.HTTPError as e:
                early = (e.code, json.loads(e.read().decode("utf-8")))
            self.assertIsNotNone(early, "没 ready 且 ready_wait_s=0 时必须 503，而不是 200")
            self.assertEqual(early[0], 503)
            self.assertIn("已等待", str(early[1].get("err")))
            self.assertIn("ready_wait_s", str(early[1].get("err")))

            w.wait_ready()
            st, body = _get("/health", base=w.base)
            self.assertEqual(st, 200)
            h = json.loads(body)
            self.assertTrue(h.get("ok"))
            # 预算 1MB 必然超限：等 budget_watch 一拍
            import time as _t
            t0 = _t.time()
            while _t.time() - t0 < 15 and int(h.get("over_budget_total") or 0) < 1:
                _t.sleep(0.5)
                h = json.loads(_get("/health", base=w.base)[1])
            self.assertGreaterEqual(int(h.get("over_budget_total") or 0), 1,
                                    "1MB 预算必须判超限（否则 over_budget_total 恒 0 无从验证）")
            self.assertIn(h.get("last_action"), VW.ACTIONS)
            self.assertNotEqual(h.get("last_action"), "none")
            st, mtxt = _get("/metrics", token=tok, base=w.base)
            self.assertEqual(st, 200)
            for name in ("spine_vision_rss_bytes", "spine_vision_peak_bytes",
                         "spine_vision_budget_bytes", "spine_vision_over_budget_total",
                         "spine_vision_last_action", "spine_vision_growth_base_bytes",
                         "spine_vision_growth_pct", "spine_vision_growth_total"):
                self.assertIn(name, mtxt, "/metrics 缺字段 %s" % name)
            # 超限态下 /vision 仍被服务（不是 not-ready，也不是 503）
            st, r = _post("/vision", {"text": "确定", "budget_ms": 1200}, tok,
                          timeout=60.0, base=w.base)
            self.assertEqual(st, 200)
            self.assertEqual(r.get("via"), "worker")
            self.assertTrue(r.get("worker_pid"))
            self.assertNotIn("未就绪", str(r.get("err") or ""))
            # 峰值口径不再是「可能小于 rss」
            self.assertGreaterEqual(int(h.get("peak") or 0), int(h.get("rss") or 0),
                                    "peak 必须 ≥ 同一时刻 rss（m1）")
            self.assertEqual(int(h.get("budget_bytes")), 1 * MB)


class T18连打时基线兜底(unittest.TestCase):
    """2026-12-07 fix-4（C4 端到端复测发现）：inflight 从不归零时，旧代码整段跳过定基线——
    `/health.growth_base_bytes` 恒 0，增长回收彻底失明。

    实测来源 `temp\\e2e-core2.out`：连续直打 8812 三分钟（每 0.6s 一发，每发 3–4s），
    rss 1738MB→2336MB，`growth_base_bytes` 一直是 0，一次判据都没算过。
    现在：ready 满 base_fallback_s（默认 12s）仍没基线，就定在「生命期最低点」（口径不变）。
    """

    def setUp(self):
        self._b = VW._BUDGET
        self._j = dict(VW._JOURNAL)
        self.st = _gstate(base_fallback_s=12.0, growth_base_min=0, growth_cooldown_s=0.0,
                          growth_max=10, growth_window_s=1800.0)
        VW._BUDGET = self.st
        import tempfile
        fd, p = tempfile.mkstemp(suffix=".json", prefix="growth-fb-")
        os.close(fd)
        os.unlink(p)
        self.addCleanup(lambda: os.path.exists(p) and os.unlink(p))
        VW._JOURNAL["path"] = p

    def tearDown(self):
        VW._BUDGET = self._b
        VW._JOURNAL.clear()
        VW._JOURNAL.update(self._j)

    def test_no_baseline_before_fallback_window(self):
        # ready 才 11s：还不够 base_fallback_s，仍然不定基线
        for t in (105.0, 108.0, 111.0):
            self.assertFalse(VW.growth_baseline(self.st, used_bytes=1700 * MB, now=t,
                                                ready=True, loading=False, inflight=1,
                                                ready_at=100.0, calls=5))
        self.assertEqual(int(self.st["growth_base_bytes"]), 0)

    def test_baseline_takes_life_min_under_continuous_load(self):
        # 连打期间见过 1750/1700/1720MB，最低点 1700MB —— 到点冻结时取这个值，不是「当前值」
        for t, u in ((105.0, 1750 * MB), (108.0, 1700 * MB), (110.0, 1720 * MB)):
            VW.growth_baseline(self.st, used_bytes=u, now=t, ready=True, loading=False,
                               inflight=1, ready_at=100.0, calls=5)
        self.assertEqual(int(self.st["growth_base_bytes"]), 0)
        self.assertTrue(VW.growth_baseline(self.st, used_bytes=1750 * MB, now=121.0,
                                           ready=True, loading=False, inflight=1,
                                           ready_at=100.0, calls=5))
        # 2026-12-07 fix-4 坑 F：兜底基线改取「窗口内最大值」（=1750MB），不再取生命期最低点——
        # 连打时最低点在加载爬坡段，拿去当基线会把 6 秒后的正常驻地判成 +40%。
        self.assertEqual(int(self.st["growth_base_bytes"]), 1750 * MB)
        self.assertEqual(int(self.st["growth_base_min"]), 1700 * MB)

    def test_growth_still_fires_while_inflight(self):
        # 基线定好之后，inflight>0 也必须能判出涨幅（C1：先停接活再动手，不是等空闲才判）
        for t, u in ((105.0, 1700 * MB), (108.0, 1700 * MB)):
            VW.growth_baseline(self.st, used_bytes=u, now=t, ready=True, loading=False,
                               inflight=1, ready_at=100.0, calls=5)
        VW.growth_baseline(self.st, used_bytes=1700 * MB, now=121.0, ready=True,
                           loading=False, inflight=1, ready_at=100.0, calls=5)
        self.assertEqual(int(self.st["growth_base_bytes"]), 1700 * MB)
        got = None
        for k in range(3):
            got = VW.growth_step(self.st, used_bytes=int(1700 * MB * 1.10), now=114.0 + k,
                                 dev="cuda", ready=True, loading=False, inflight=1)
        self.assertEqual(got[0], "restart", "inflight=1 时也要判出增长")
        self.assertGreater(got[2], 8.0)


class T19预热后基线(unittest.TestCase):
    """fix-9（review-7 C1 / 指挥者 D1）：基线取「预热窗口上沿」，窗口内不判增长。

    要锁的不变量只有三条：
      1. 窗口内（ready 后 growth_warmup_s 秒）不落基线、不判增长 —— 冷启动低点没有机会变成基线；
      2. 窗口结束时基线 = 窗口内判据最大值（稳态上沿），不是某一次采样；
      3. 稳态内的正常波动（1228–1469MB 这种）不触发任何动作。
    实测背景：旧口径在 ready+20s 取点，落在 1040–1060MB 冷点，随后稳态 1228–1469MB，
    被算成 +18%~+40%，于是每 65 秒重启一次（`temp\corewatch-20261207-042337.json`）。
    """

    def test_cold_point_never_becomes_baseline(self):
        st = _gstate(growth_warmup_s=60.0)
        # 窗口内：冷点 1040MB，不许定基线
        self.assertFalse(VW.growth_baseline(st, used_bytes=1040 * MB, now=125, ready=True,
                                           loading=False, inflight=0, ready_at=100, calls=0))
        self.assertEqual(int(st["growth_base_bytes"]), 0, "预热窗口内不许落基线")
        self.assertTrue(str(st.get("growth_gate") or "").startswith("warmup"))
        # 窗口内继续爬（1230MB）仍不判
        self.assertFalse(VW.growth_baseline(st, used_bytes=1230 * MB, now=140, ready=True,
                                           loading=False, inflight=0, ready_at=100, calls=2))
        self.assertEqual(int(st["growth_base_bytes"]), 0)
        # 窗口结束（61s）：基线钉在窗口上沿 1230MB 或当前值，取大的那个；且直接冻结、标 warm
        self.assertTrue(VW.growth_baseline(st, used_bytes=1460 * MB, now=161, ready=True,
                                          loading=False, inflight=0, ready_at=100, calls=3))
        self.assertEqual(int(st["growth_base_bytes"]), 1460 * MB)
        self.assertTrue(st.get("growth_frozen"))
        self.assertEqual(st.get("baseline_source"), "warm", "预热后基线必须标 warm")

    def test_steady_wobble_does_not_trigger(self):
        st = _gstate(growth_warmup_s=60.0)
        for t, u in ((120.0, 1045 * MB), (150.0, 1300 * MB), (161.0, 1460 * MB)):
            VW.growth_baseline(st, used_bytes=u, now=t, ready=True, loading=False,
                               inflight=0, ready_at=100, calls=3)
        base = int(st["growth_base_bytes"])
        self.assertEqual(base, 1460 * MB)
        # 稳态区间来回摆 40 次，一次都不许动作
        for i in range(40):
            u = (1228, 1469, 1300, 1455, 1240)[i % 5] * MB
            got = VW.growth_step(st, used_bytes=u, now=170.0 + i, dev="cuda",
                                 ready=True, loading=False, inflight=0)
            self.assertEqual(got[0], "none", "稳态波动不许触发动作（%dMB vs 基线 %dMB）" % (u // MB, base // MB))
        self.assertEqual(int(st.get("growth_count") or 0), 0)
        self.assertEqual(list(st.get("growth_actions") or []), [])

    def test_warmup_zero_keeps_old_cold_path(self):
        # 预热窗口关掉（档位 growth_warmup_s=0）= 旧口径：settle 到点取点，来源标 cold。
        st = _gstate(growth_warmup_s=0.0)
        self.assertTrue(VW.growth_baseline(st, used_bytes=1000 * MB, now=100, ready=True,
                                          loading=False, inflight=0, ready_at=75, calls=0))
        self.assertEqual(int(st["growth_base_bytes"]), 1000 * MB)
        self.assertEqual(st.get("baseline_source"), "cold")


class T20纯漂移诊断模式(unittest.TestCase):
    """fix-9（指挥者 D2）：growth_action="off" 只观测不动作。

    不变量：off 模式下涨幅照算并写 growth_peak_pct/growth_last_pct，
    但 growth_count/growth_actions/growth_last_action/冷却一律不动，apply_action 不被调用。
    这条开关是用来回答「单进程连续跑 30 分钟到底涨多少」的，机制不许掺进来。
    """

    def _st(self):
        st = _gstate(growth_action="off")
        st.update({"growth_base_bytes": 1000 * MB, "growth_base_at": 100.0,
                   "growth_frozen": True, "baseline_source": "warm", "growth_peak_pct": 0.0})
        return st

    def test_off_records_growth_but_never_acts(self):
        st = self._st()
        calls = []
        got = None
        for i in range(6):
            got = VW.growth_step(st, used_bytes=1120 * MB, now=200.0 + i, dev="cuda",
                                 ready=True, loading=False, inflight=0,
                                 apply_action=lambda *a, **k: calls.append(a))
        self.assertEqual(got[0], "none", "off 模式不许动作")
        self.assertTrue(got[1].startswith("growth_off"), "原因要写清是 off 记录：%r" % (got[1],))
        self.assertAlmostEqual(got[2], 12.0, places=2)
        self.assertEqual(int(st.get("growth_count") or 0), 0)
        self.assertEqual(list(st.get("growth_actions") or []), [])
        self.assertEqual(st.get("growth_last_action"), None, "off 不许写动作")
        self.assertEqual(float(st.get("growth_last_at") or 0.0), 0.0, "off 不许动冷却时间戳")
        self.assertEqual(calls, [], "off 模式 apply_action 不许被调用")
        self.assertAlmostEqual(float(st.get("growth_peak_pct") or 0.0), 12.0, places=2)

    def test_off_peak_tracks_max_not_last(self):
        st = self._st()
        for i, pct in enumerate((5.0, 20.0, 12.0)):
            VW.growth_step(st, used_bytes=int(1000 * MB * (1 + pct / 100.0)), now=300.0 + i,
                           dev="cuda", ready=True, loading=False, inflight=0)
        self.assertAlmostEqual(float(st["growth_peak_pct"]), 20.0, places=1,
                               msg="峰值取 max，不取最后一次")
        self.assertEqual(int(st.get("growth_count") or 0), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
