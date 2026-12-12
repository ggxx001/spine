# -*- coding: utf-8 -*-
"""测试_闸门自检.py —— 让位闸「自检坏了要自己修回来」的可复跑验收（离线，不碰真钩子、不碰键鼠）。

锁的是行为，不是实现：
  1) 钩子文件还新鲜、只是自检 ok=false / 自检过期 → hook_idle() 返回 None，并且**先触发一次复检**；
  2) 复检没成功 → 300 秒内不再触发（退避），退避到期后允许再试；
  3) 复检成功（自检文件被改成 ok=true、刚做过）→ source 回到 "hook"，hook_idle 有值；
  4) source 不是 "hook" 时，回执里 hook_idle 必须是 null，且**不许出现「钩子空闲」字样**
     —— 不知道就说不知道，不许把 null 包装成「她空闲」；
  5) 阈值一个都没动：4.0 / 0.3 / 300 / 600000 / 3.0；
  6) 钩子文件压根不新鲜时不触发复检（钩子进程已死，复检修不回来，不白注入 1px）；
  7) API 拿不到时空闲判据 fail-closed（rc=3），不放行；
  8) review-1 m1：退避状态**落盘失败**时退到进程内时刻，300s 内同样不再 spawn；
  9) review-1 m2：脊髓统回执的 gate_source 跟着闸门来源走，取不到时写 "unavailable"（不是 hook）；
 10) review-1 C1：guard_common 的 idle_ge_4s 拒绝回执自带判据来源（GetLastInputInfo，不是钩子）；
 11) review-2 m1：**不打桩**真起一次复检子进程（EYE_TEST_DATA 指临时目录，绝不写主树 eye-test），
     断言子进程真写出 7 键自检文件、闸门能解析它；另锁默认入口的 argv/cwd（脚本路径必须存在）；
 12) review-2 m2：spawn 抛异常 → spawned=False、计数不涨、不写 300s 退避，下一次读立刻能再试；
 13) review-2 m4：判据来源按线程存——主线程问到的 hook 不会被别的线程读到（不串台）。

用法：python 测试_闸门自检.py   → 末行一个 JSON，rc 0 = 全过
自检文件、空闲文件、perm、复检状态全部重指到临时目录；除 S15 那一次真 spawn 外，SPAWN_RECHECK 一律打桩。
"""
import json
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 闸门 as G   # noqa: E402
import 脊髓统 as S   # noqa: E402  （只 import，不动键鼠；S14 用它的 guard_common 拒绝分支）

RESULTS = []


def fact(name, ok, detail=""):
    RESULTS.append({"name": name, "ok": bool(ok), "detail": "" if ok else str(detail)[:400]})
    return bool(ok)


def fixture():
    d = tempfile.mkdtemp(prefix="gate-selftest-")
    G.IDLE_FILE = os.path.join(d, "user_idle.json")
    G.SELFTEST_FILE = os.path.join(d, "hook_selftest.json")
    G.RECHECK_STATE = os.path.join(d, "复检状态.json")
    G.PERM = os.path.join(d, "perm.json")
    G.MINE = os.path.join(d, "mine.json")
    json.dump({"allow": True}, open(G.PERM, "w", encoding="utf-8"))
    return d


def write_idle(idle=7.5, age=0.0):
    json.dump({"idleSec": idle, "any": 100, "real": 5, "up": 1},
              open(G.IDLE_FILE, "w", encoding="utf-8"))
    if age:
        t = time.time() - age
        os.utime(G.IDLE_FILE, (t, t))


def write_selftest(ok=True, age_sec=0.0, why=""):
    at = int((time.time() - age_sec) * 1000)
    json.dump({"ok": ok, "at": at, "fresh": True, "flow": bool(ok),
               "any_before": 1, "any_after": 2, "why": why},
              open(G.SELFTEST_FILE, "w", encoding="utf-8"))


def clear_backoff():
    try:
        os.remove(G.RECHECK_STATE)
    except OSError:
        pass


def rewind_backoff(sec=301.0):
    t = time.time() - sec
    os.utime(G.RECHECK_STATE, (t, t))


SPAWNS = []


def fake_spawn(repair=False):
    def _f():
        SPAWNS.append(time.time())
        if repair:
            write_selftest(ok=True)
    return _f


def reset_counters():
    SPAWNS.clear()
    G.RECHECK_COUNT = 0
    G._LAST_RECHECK_NOW = 0.0   # 进程内兜底时刻也归零，否则上一条用例会污染下一条
    clear_backoff()


def _main_tree_selftest_fingerprint():
    """主树 eye-test\hook_selftest.json 的 (sha256, mtime)。只读——用来证明测试没往主树写东西。"""
    p = r"D:\嘎嘎大鱼\eye-test\hook_selftest.json"
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest(), os.path.getmtime(p)
    except OSError:
        return None, None


def main():
    d = fixture()
    G.SPAWN_RECHECK = fake_spawn()

    # ── S0 阈值没动 ────────────────────────────────────────────────────────────
    fact("S0 阈值未动（4.0/0.3/300/600000/3.0）",
         G.MIN_USER_IDLE == 4.0 and G.MINE_TOLERANCE == 0.3
         and G.RECHECK_BACKOFF == 300.0 and G.SELFTEST_MAX_AGE_MS == 600000.0
         and G.hook_read.__defaults__[0] == 3.0,
         (G.MIN_USER_IDLE, G.MINE_TOLERANCE, G.RECHECK_BACKOFF,
          G.SELFTEST_MAX_AGE_MS, G.hook_read.__defaults__))

    # ── S1 夹具自证：好文件就该走钩子 ──────────────────────────────────────────
    reset_counters()
    write_idle(7.5)
    write_selftest(ok=True)
    info = G.hook_read()
    fact("S1 自检好 + 文件新鲜 → source=hook、hook_idle=7.5、不触发复检",
         info["source"] == "hook" and info["hook_idle"] == 7.5
         and info["recheck"] is None and G.RECHECK_COUNT == 0, info)

    # ── S2 自检 ok=false：第一次读就触发复检，hook_idle 返回 None ──────────────
    reset_counters()
    write_selftest(ok=False, why="any 没涨（100→100）")
    info = G.hook_read()            # 第一次读 → 自己修一次
    hid = G.hook_idle()             # 退避窗口内：不再触发，仍返回 None
    fact("S2 自检 ok=false → 首次读取即触发一次复检，hook_idle()=None",
         hid is None and G.RECHECK_COUNT == 1 and len(SPAWNS) == 1
         and (info["recheck"] or {}).get("spawned") is True,
         (hid, G.RECHECK_COUNT, SPAWNS, info))
    fact("S2b 降级时 source 如实写 GetLastInputInfo、hook_idle 为 null",
         info["source"] == "GetLastInputInfo" and info["hook_idle"] is None
         and "自检失败" in (info["hook_why"] or ""), info)
    reset_counters()
    write_selftest(ok=False, why="any 没涨")
    hid_only = G.hook_idle()        # 直接问 hook_idle 也得触发（不能只有 hook_read 触发）
    fact("S2c 直接调 hook_idle() 同样会触发复检",
         hid_only is None and G.RECHECK_COUNT == 1, (hid_only, G.RECHECK_COUNT))

    # ── S3 退避：300 秒内不再反复触发 ──────────────────────────────────────────
    info2 = G.hook_read()
    fact("S3 退避内不重复触发（计数仍 1、next_in>0）",
         G.RECHECK_COUNT == 1 and len(SPAWNS) == 1
         and (info2["recheck"] or {}).get("spawned") is False
         and (info2["recheck"] or {}).get("next_in", 0) > 0, info2)

    # ── S4 退避到期后允许再试一次 ──────────────────────────────────────────────
    rewind_backoff(301.0)
    info3 = G.hook_read()
    fact("S4 退避到期（301s）后再试一次（计数 2）",
         G.RECHECK_COUNT == 2 and len(SPAWNS) == 2
         and (info3["recheck"] or {}).get("spawned") is True, info3)

    # ── S5 复检成功 → 自动回到钩子路径 ─────────────────────────────────────────
    reset_counters()
    G.SPAWN_RECHECK = fake_spawn(repair=True)
    write_selftest(ok=False, why="any 没涨")
    _ = G.hook_read()                      # 这一下自己把自检修好
    info4 = G.hook_read()
    fact("S5 复检成功 → 下一次 source=hook、hook_idle=7.5、计数不再涨",
         info4["source"] == "hook" and info4["hook_idle"] == 7.5
         and G.RECHECK_COUNT == 1, (info4, G.RECHECK_COUNT))
    G.SPAWN_RECHECK = fake_spawn()

    # ── S6 自检过期（ok 但 601s 前）也算坏 ────────────────────────────────────
    reset_counters()
    write_selftest(ok=True, age_sec=601.0)
    hid6 = G.hook_idle()
    info6 = G.hook_read()
    fact("S6 自检过期 601s → hook_idle()=None、已触发复检、why 提到过期",
         hid6 is None and G.RECHECK_COUNT == 1 and "过期" in (info6["hook_why"] or ""), info6)

    # ── S7 反例：source 不是 hook 时回执不许出现「钩子空闲」/假的空闲数 ───────
    G.api_ok = lambda: True
    G.last_input = lambda: (time.time() - 9.0, 9.0)
    st = G.status_dict()
    blob = json.dumps(st, ensure_ascii=False)
    fact("S7 source≠hook 时 status 里 hook_idle=null、无「钩子空闲」字样",
         st["source"] != "hook" and st["hook_idle"] is None and "钩子空闲" not in blob, st)

    # ── S8 API 拿不到 → fail-closed ───────────────────────────────────────────
    G.api_ok = lambda: False
    rc8, why8 = G.check()
    fact("S8 拿不到 GetLastInputInfo → check()=3（fail-closed）",
         rc8 == 3 and "fail-closed" in why8, (rc8, why8))

    # ── S9 钩子文件不新鲜时不白触发复检 ──────────────────────────────────────
    reset_counters()
    write_selftest(ok=False, why="any 没涨")
    write_idle(7.5, age=10.0)
    info9 = G.hook_read()
    fact("S9 user_idle.json 已 10s 没刷新 → 不触发复检（钩子进程已死，复检修不回来）",
         G.RECHECK_COUNT == 0 and info9["hook_why"].find("没刷新") >= 0, info9)

    # ── S10 通过时判据来源能被回执读到 ───────────────────────────────────────
    reset_counters()
    write_idle(7.5)
    write_selftest(ok=True)
    rc10, _why10 = G.check()
    fact("S10 钩子路径放行 → check()=0 且 last_source()=hook",
         rc10 == 0 and G.last_source() == "hook", (rc10, G.last_source()))

    # ── S11 验收夹具契约：hook_idle 被打桩时 check() 必须照桩值判，来源如实说「不知道」 ──
    # 验收.py:205-212 / 验收清单.py:312 就是靠替换 hook_idle 注入判定分支的；
    # 这里锁的是「check() 仍从 hook_idle 取数」，不是实现细节。
    _orig_hook_idle = G.hook_idle
    try:
        G.hook_idle = lambda max_age=3.0: 0.05
        rc11a, why11a = G.check()
        src11a = G.last_source()
        G.hook_idle = lambda max_age=3.0: 99.0
        rc11b, why11b = G.check()
        src11b = G.last_source()
    finally:
        G.hook_idle = _orig_hook_idle
    fact("S11 hook_idle 被打桩时 check() 照桩值判、来源不冒充 hook",
         rc11a == 3 and "动键鼠" in why11a and rc11b == 0
         and src11a is None and src11b is None,
         (rc11a, why11a, rc11b, why11b, src11a, src11b))

    # ── S12 m1：退避状态写不进去时，退避也必须成立（退到进程内时刻） ──────────
    reset_counters()
    _orig_state12 = G.RECHECK_STATE
    G.RECHECK_STATE = os.path.join(G.PERM, "复检状态.json")   # PERM 本身是文件：makedirs 必失败
    try:
        write_idle(7.5)
        write_selftest(ok=False, why="any 没涨")
        info12a = G.hook_read()     # 第一次：要 spawn，且状态只能记在内存
        info12b = G.hook_read()     # 第二次：必须在 300s 退避内，不再 spawn
    finally:
        G.RECHECK_STATE = _orig_state12
        G._LAST_RECHECK_NOW = 0.0
    fact("S12 退避状态落盘失败 → 退到进程内时刻，300s 内不再 spawn",
         (info12a["recheck"] or {}).get("spawned") is True
         and (info12a["recheck"] or {}).get("state_stored") == "memory"
         and (info12b["recheck"] or {}).get("spawned") is False
         and (info12b["recheck"] or {}).get("next_in", 0) > 0
         and G.RECHECK_COUNT == 1 and len(SPAWNS) == 1,
         (info12a, info12b, G.RECHECK_COUNT, SPAWNS))

    # ── S13 m2：脊髓统回执的 gate_source 跟闸门来源走，不写死 hook ────────────
    reset_counters()
    write_idle(7.5)
    write_selftest(ok=True)
    _orig_last_source = G.last_source
    try:
        G.last_source = lambda: "GetLastInputInfo"
        S._yield_gate()
        src13a = S._GATE_SRC.get("source")
        G.last_source = lambda: (_ for _ in ()).throw(RuntimeError("来源取不到"))
        S._yield_gate()
        src13b = S._GATE_SRC.get("source")
    finally:
        G.last_source = _orig_last_source
    fact("S13 脊髓统 gate_source 跟闸门来源走；取不到时写 unavailable、不写 hook",
         src13a == "GetLastInputInfo" and src13b == "unavailable" and src13b != "hook",
         (src13a, src13b))

    # ── S14 C1：guard_common 的 idle_ge_4s 拒绝回执必须自带判据来源 ───────────
    # 只走「她动键鼠 → 拒绝」这一支（拒绝在置前之前），不注入键鼠、不动任何窗口。
    _orig_idle_sec, _orig_is_mine = S._idle_sec, S._idle_is_mine
    try:
        S._idle_sec = lambda: 0.3
        S._idle_is_mine = lambda idle: False
        rc14, rec14 = S.guard_common(10, 10, "__C1_TEST_NO_SUCH_WINDOW__")
    finally:
        S._idle_sec, S._idle_is_mine = _orig_idle_sec, _orig_is_mine
    _gs14 = (rec14 or {}).get("gate_source") if isinstance(rec14, dict) else None
    fact("S14 idle_ge_4s 拒绝回执带 gate_source=GetLastInputInfo(guard_common)",
         rc14 == 2 and (rec14 or {}).get("guard_step") == "idle_ge_4s"
         and _gs14 == "GetLastInputInfo(guard_common)"
         and "GetLastInputInfo" in (_gs14 or "") and _gs14 != "hook",
         (rc14, rec14))

    # ── S15 review-2 m1（指挥者升级）：不打桩，真起一次复检子进程 ──────────────
    # 生产唯一会跑的那段 = spawn_recheck_default → [sys.executable, HERE\钩子在吗.py] → 子进程写自检文件。
    # DATA 用 EYE_TEST_DATA 指到本用例的临时目录（钩子在吗.py 默认仍是主树 eye-test，不设变量就没这效果），
    # 所以子进程写的是临时目录里的 hook_selftest.json，主树 eye-test 一个字节都不碰（下面断言 sha256）。
    # user_idle.json 故意做成 10s 陈旧：子进程会判 fresh=false，**不会** SendInput 注入 ±1px（不动键鼠）。
    reset_counters()
    try:
        os.remove(G.SELFTEST_FILE)
    except OSError:
        pass
    write_idle(7.5, age=10.0)
    _main_before = _main_tree_selftest_fingerprint()
    _orig_spawn15 = G.SPAWN_RECHECK
    _orig_env15 = os.environ.get("EYE_TEST_DATA")
    rec15, child_ok15, diag15 = None, False, ""
    os.environ["EYE_TEST_DATA"] = d
    G.SPAWN_RECHECK = G.spawn_recheck_default           # 生产默认入口，真身，不打桩
    try:
        rep15 = G.maybe_recheck("自检坏了（S15 真 spawn）")
        _t0 = time.time()
        while time.time() - _t0 < 20.0:                 # 子进程 python 启动 + 写文件，正常 < 2s
            if os.path.exists(G.SELFTEST_FILE):
                try:
                    rec15 = json.load(open(G.SELFTEST_FILE, encoding="utf-8"))
                    child_ok15 = True
                    break
                except Exception:
                    pass
            time.sleep(0.05)
    finally:
        G.SPAWN_RECHECK = _orig_spawn15
        if _orig_env15 is None:
            os.environ.pop("EYE_TEST_DATA", None)
        else:
            os.environ["EYE_TEST_DATA"] = _orig_env15
    if not child_ok15:
        # 失败要说清是「路径错」还是「子进程崩」：脚本存不存在 + 同一 argv 单跑一次抓 stderr
        _script = os.path.join(HERE, "钩子在吗.py")
        diag15 = "script=%s exists=%s" % (_script, os.path.exists(_script))
        try:
            _pr = subprocess.run([sys.executable, _script], cwd=HERE, timeout=60,
                                 capture_output=True, env=dict(os.environ, EYE_TEST_DATA=d))
            diag15 += " | rc=%s stdout=%r stderr=%r" % (
                _pr.returncode, _pr.stdout.decode("utf-8", "replace")[:200],
                _pr.stderr.decode("utf-8", "replace")[:400])
        except Exception as e:
            diag15 += " | 诊断单跑也失败：%s: %s" % (type(e).__name__, e)
    # 子进程写出来的文件「可用」= 7 键齐、ok/fresh/flow 是布尔、at 是毫秒时刻，且闸门自己能解析（why 说得出原因）
    _v15ok, _v15why = G._selftest_verdict()
    fact("S15 真 spawn 一次（DATA=临时目录）→ 子进程写出 7 键自检文件，闸门能解析",
         child_ok15 and rec15 is not None
         and set(rec15) == {"ok", "at", "fresh", "flow", "any_before", "any_after", "why"}
         and rec15["ok"] is False and rec15["fresh"] is False and rec15["flow"] is False
         and isinstance(rec15["at"], int) and rec15["at"] > 0
         and _v15ok is False and (_v15why or "").startswith("自检失败")
         and "读不出来" not in (_v15why or "") and "不存在" not in (_v15why or ""),
         (rec15, _v15why, diag15))
    fact("S15b 真 spawn 走的是生产默认入口：计数 1、退避落盘、主树 eye-test 自检文件没被动过",
         (rep15 or {}).get("spawned") is True and (rep15 or {}).get("n") == 1
         and (rep15 or {}).get("state_stored") == "file" and G.RECHECK_COUNT == 1
         and _main_tree_selftest_fingerprint() == _main_before,
         (rep15, G.RECHECK_COUNT, _main_before, _main_tree_selftest_fingerprint(), diag15))

    # ── S15c review-2 m1：默认入口的 argv/cwd 契约（只记录，不真起进程） ────────
    _recorded15 = {}

    class _RecPopen(object):
        def __init__(self, args, **kw):
            _recorded15["args"] = list(args)
            _recorded15["kw"] = kw

    _orig_popen15 = subprocess.Popen
    try:
        subprocess.Popen = _RecPopen
        G.spawn_recheck_default()
    finally:
        subprocess.Popen = _orig_popen15
    _argv15 = _recorded15.get("args") or []
    _kw15 = _recorded15.get("kw") or {}
    fact("S15c 默认入口 argv=[python, HERE\钩子在吗.py]、cwd=HERE、脚本真实存在",
         len(_argv15) == 2 and _argv15[0] == sys.executable
         and os.path.basename(_argv15[1]) == "钩子在吗.py" and os.path.exists(_argv15[1])
         and os.path.abspath(_kw15.get("cwd") or "") == HERE
         and "creationflags" in _kw15 and isinstance(_kw15.get("creationflags"), int),
         (_argv15, _kw15))

    # ── S16 review-2 m2：spawn 抛异常不许虚增计数、不许吃掉 300s 退避 ──────────
    reset_counters()
    write_idle(7.5)
    write_selftest(ok=False, why="any 没涨")

    def _boom():
        raise OSError("模拟 Popen 被策略拒")

    G.SPAWN_RECHECK = _boom
    info16a = G.hook_read()
    rep16a = info16a["recheck"] or {}
    _last16 = G._last_recheck_at()
    G.SPAWN_RECHECK = fake_spawn()
    info16b = G.hook_read()
    rep16b = info16b["recheck"] or {}
    fact("S16 spawn 抛异常 → spawned=False、计数不涨、不写退避，下一次读立刻能再试",
         rep16a.get("spawned") is False and "起不来" in (rep16a.get("why") or "")
         and rep16a.get("n") == 0 and _last16 == 0.0 and G.RECHECK_COUNT == 1
         and rep16b.get("spawned") is True and len(SPAWNS) == 1,
         (rep16a, _last16, rep16b, G.RECHECK_COUNT, SPAWNS))

    # ── S17 review-2 m4：判据来源按线程存，别的线程读不到（不串台） ────────────
    reset_counters()
    write_idle(7.5)
    write_selftest(ok=True)
    rc17, _why17 = G.check()                # 主线程：走钩子
    _main_src17 = G.last_source()
    _seen17 = {}

    def _worker17():
        _seen17["src"] = G.last_source()     # 新线程没问过闸门 → 必须是 None，不能拿到主线程的 hook
        _seen17["read"] = G._last_read()["seq"]

    _th17 = threading.Thread(target=_worker17)
    _th17.start()
    _th17.join()
    fact("S17 m4 判据来源按线程存：主线程 hook，另一线程读不到（不串台）",
         rc17 == 0 and _main_src17 == "hook" and _seen17.get("src") is None
         and _seen17.get("read") == 0 and G.last_source() == "hook",
         (rc17, _main_src17, _seen17, G.last_source()))

    failed = [r for r in RESULTS if not r["ok"]]
    print(json.dumps({"pass": not failed, "total": len(RESULTS),
                      "failed": [r["name"] for r in failed],
                      "cases": RESULTS}, ensure_ascii=False))
    # m3：整棵临时目录一起清（含 user_idle.json / perm / 复检状态），别每跑一次留一个空壳
    shutil.rmtree(d, ignore_errors=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
