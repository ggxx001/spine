# -*- coding: utf-8 -*-
"""_测试_重复分支_20261213.py —— sense-action-pick-dupe 等价性对照（只读，不起服务、不写状态文件）

做三张表，同一份输入喂两个模块：
  A. 改前 growth_step（.rollback\20261213-154319\视觉进程.py 里的原函数） vs 改后 growth_step（活文件）
     —— 比 (action, reason, pct) + 调用后整份 state 字典，逐字全等才算通过。
  B. 改前 decide_action vs 改后 decide_action（全部用默认参数）—— action + reason 全等。
     这条锁「加可选参数没有改动既有行为」。
  C. 「改前 decide_action 的副本」与「改后 growth_step」在同一份输入上的 action 对照
     —— 这是本次去重真正要证明的那件事：两边只剩一张分支表，cpu 档 / 冷却 / 上限上不许再分叉。

网格：cfg∈{downgrade,restart,alert,空} × dev∈{cpu,cuda} × 冷却∈{内,外} × 动作历史∈{空,有记录,窗口已满}
= 4×2×2×3 = 48 组。窗口已满那 8 组在 growth_step 里于尾段之前就返回 growth_capped，
C 表不算它们（标注原因），A 表照比。

用法：python _测试_重复分支_20261213.py
输出：三张表的 JSON；末尾一行 {"pass":N,"total":N,...}；有不等时退出码 1。
"""
import copy
import importlib.util
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
POST = os.path.join(HERE, "视觉进程.py")
PRE_CANDIDATES = [
    os.path.join(HERE, "..", "..", ".rollback", "20261213-154319", "视觉进程.py"),
    os.path.join(HERE, "视觉进程.py.bak-before-dupemerge-20261213-1554"),
]
MB = 1024 * 1024
NOW = 5000.0


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PRE_PATH = next((os.path.abspath(p) for p in PRE_CANDIDATES if os.path.exists(p)), None)
if not PRE_PATH:
    raise SystemExit("找不到改前副本（.rollback\\20261213-154319\\视觉进程.py 或 .bak-before-dupemerge）")
PRE = _load(PRE_PATH, "_vp_pre")
POST_M = _load(POST, "_vp_post")


def seed(cfg, cooldown, hist):
    """一份 growth 状态：涨幅 20%（基线 1000MB / 用到 1200MB），连击已到阈值前一步。"""
    st = {
        "growth_base_bytes": 1000 * MB,
        "growth_base_at": NOW - 600.0,
        "growth_frozen": True,
        "growth_streak": int(POST_M.GROWTH_STREAK) - 1,
        "growth_pct": 8.0,
        "growth_cooldown_s": 120.0,
        "growth_max": 10,
        "growth_window_s": 3600.0,
        "growth_last_at": (NOW - 30.0) if cooldown == "in" else 0.0,
        "growth_actions": ([NOW - 200.0] if hist == "sent" else
                           [NOW - 300.0 - i for i in range(10)] if hist == "full" else []),
        "growth_action": cfg,
        "growth_count": 0,
        "growth_peak_pct": 0.0,
        "over": False,
    }
    return st


def last_of(st):
    """growth_step 尾段收到的 last_action_at：本代时间戳与窗口内历史取最大。"""
    return max([float(st.get("growth_last_at") or 0.0)] + [float(t) for t in (st.get("growth_actions") or [])])


def run_growth(mod, st, dev):
    a, r, pct = mod.growth_step(st, used_bytes=1200 * MB, now=NOW, dev=dev,
                                ready=True, loading=False, inflight=0)
    return {"action": a, "reason": r, "pct": round(float(pct), 6)}


GROUPS = []
for cfg in ("downgrade", "restart", "alert", ""):
    for dev in ("cpu", "cuda"):
        for cooldown in ("in", "out"):
            for hist in ("empty", "sent", "full"):
                GROUPS.append({"cfg": cfg, "dev": dev, "cooldown": cooldown, "hist": hist})


def main():
    print(json.dumps({"pre": PRE_PATH, "post": POST}, ensure_ascii=False))
    table_a, table_b, table_c = [], [], []
    fa = fb = fc = 0
    c_total = 0
    b_total = 0

    for g in GROUPS:
        s0 = seed(g["cfg"], g["cooldown"], g["hist"])
        s_pre, s_post = copy.deepcopy(s0), copy.deepcopy(s0)
        oa = run_growth(PRE, s_pre, g["dev"])
        ob = run_growth(POST_M, s_post, g["dev"])
        same = (oa == ob) and (s_pre == s_post)
        if not same:
            fa += 1
        table_a.append({"input": g, "old": oa, "new": ob, "state_equal": s_pre == s_post, "same": same})

        # B：两侧 decide_action 都用默认参数（dev/cfg/now/last/cooldown 同一份输入），
        #    restart 标志三态各跑一遍：不给（默认）/ 放行 / 上限已满（restart_capped）。
        last = last_of(s0)
        plans = [None,
                 {"allow": True, "wait_s": 5.0, "nth": 2, "in_window": 1},
                 {"allow": False, "wait_s": 0.0, "nth": 4, "in_window": 3}]
        b_pairs = [(tuple(PRE.decide_action(dev=g["dev"], action_cfg=g["cfg"], now=NOW,
                                            last_action_at=last, restart=rp)),
                    tuple(POST_M.decide_action(dev=g["dev"], action_cfg=g["cfg"], now=NOW,
                                               last_action_at=last, restart=rp)))
                   for rp in plans]
        sameb = all(x == y for x, y in b_pairs)
        if not sameb:
            fb += 1
        b_total += len(b_pairs)
        table_b.append({"input": g, "pairs": [list(x) for x, _y in b_pairs],
                        "new": [list(y) for _x, y in b_pairs], "same": sameb})

        # C：改前 decide_action 副本 vs 改后 growth_step 的 action。
        #    growth_step 自己会把空/非法档位归一成 restart（旧语义，未改），所以用「归一后」的档位喂副本，
        #    这才是尾段真正收到的输入。
        norm = g["cfg"] if g["cfg"] in POST_M.ACTION_CFGS else "restart"
        rp = None
        capped = g["cooldown"] == "out" and g["hist"] == "full"
        if capped:
            # 窗口已满：growth_step 在尾段之前就返回 growth_capped，不进分支表 → C 表不计。
            table_c.append({"input": g, "decide_action": None, "growth_step": ob,
                            "same": None, "why": "尾段之前返回 growth_capped（旧行为，未改）"})
            continue
        rp = None
        ra2 = PRE.decide_action(dev=g["dev"], action_cfg=norm, now=NOW, last_action_at=last,
                                cooldown_s=120.0, restart=rp)
        c_total += 1
        samec = ra2[0] == ob["action"]
        if not samec:
            fc += 1
        table_c.append({"input": g, "norm_cfg": norm, "decide_action": list(ra2),
                        "growth_step": ob, "same": samec,
                        "reason_note": "前缀按调用点配置（over_budget/growth_reclaim），action 必须相同"})

    out = {
        "A_growth_step_改前vs改后": {"total": len(table_a), "same": len(table_a) - fa, "diff": fa,
                                    "rows": table_a},
        "B_decide_action_改前vs改后": {"total": b_total, "groups": len(table_b),
                                      "same": b_total - fb, "diff": fb, "rows": table_b},
        "C_decide_action副本vs改后growth_step": {"compared": c_total, "same": c_total - fc, "diff": fc,
                                                "skipped": len(table_c) - c_total, "rows": table_c},
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))

    fails = []
    if fa:
        fails.append("A:%d/%d 组不等" % (fa, len(table_a)))
    if fb:
        fails.append("B:%d/%d 次比较不等" % (fb, b_total))
    if fc:
        fails.append("C:%d/%d 组 action 分叉" % (fc, c_total))
    print(json.dumps({"pass": len(table_a) + b_total + c_total - fa - fb - fc,
                      "total": len(table_a) + b_total + c_total,
                      "A": "%d/%d" % (len(table_a) - fa, len(table_a)),
                      "B": "%d/%d" % (b_total - fb, b_total),
                      "C": "%d/%d" % (c_total - fc, c_total),
                      "fails": fails}, ensure_ascii=False))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
