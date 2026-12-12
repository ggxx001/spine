# -*- coding: utf-8 -*-
"""UAC/提权层取证：只读真实数据，不启动任何提权程序、不碰安全桌面。

证据链：
  1) is_elevated(4)   —— System 进程，真实 High/System IL
  2) is_elevated(自身) —— Medium
  3) elevation_gate(4) —— 拿 High 判定去调点击前置守卫，断言 need_user=True
  4) 动作账本行数调用前后不变（守卫不许自己写账本，写账本的是调用方）
  5) elevation_gate(自身 pid) —— None（自己档不拦）
输出 JSON，字段名即证据名。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 坐标 as XY
import 脊髓统 as SP

LEDGER = os.path.join(HERE, "动作账本.jsonl")


def ledger_lines():
    try:
        with open(LEDGER, "r", encoding="utf-8", errors="replace") as f:
            return sum(1 for _ in f)
    except OSError:
        return -1


def main():
    out = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "ledger": LEDGER}
    me = os.getpid()
    out["ledger_before"] = ledger_lines()
    out["is_elevated_system_pid4"] = XY.is_elevated(4)
    out["is_elevated_self"] = XY.is_elevated(me)
    out["elevation_gap_pid4"] = XY.elevation_gap(4)
    out["elevation_gap_self"] = XY.elevation_gap(me)
    n0 = ledger_lines()
    out["gate_pid4"] = SP.elevation_gate(4, via="click", log=False)
    n1 = ledger_lines()
    out["gate_self"] = SP.elevation_gate(me, via="click", log=False)
    n2 = ledger_lines()
    out["ledger_after"] = n2
    out["ledger_delta_during_gate"] = n1 - n0
    out["ledger_delta_self"] = n2 - n1
    g = out["gate_pid4"] or {}
    out["assert"] = {
        "gate_need_user_true": g.get("need_user") is True,
        "gate_ok_false": g.get("ok") is False,
        "gate_reason": g.get("reason"),
        "gate_gives_why": bool(g.get("why")),
        "self_not_blocked": out["gate_self"] is None,
        "self_level_medium": (out["is_elevated_self"] or {}).get("level"),
        "system_pid4_unreadable": (out["is_elevated_system_pid4"] or {}).get("opened") is False,
        "ledger_unchanged": out["ledger_delta_during_gate"] == 0 and out["ledger_delta_self"] == 0,
    }
    out["pass"] = all(v is True for k, v in out["assert"].items()
                      if isinstance(v, bool)) and out["assert"]["self_level_medium"] == "Medium"
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
