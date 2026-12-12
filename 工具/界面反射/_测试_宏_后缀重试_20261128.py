# -*- coding: utf-8 -*-
"""宏跨步恢复单测：假客户端，验「整条先发→失败只重发后缀」。
不连 8814、不动鼠标。2026-11-28。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 宏  # noqa: E402


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def ops(self, ops):
        self.calls.append(json.loads(json.dumps(ops)))
        rep = self.replies.pop(0) if self.replies else {"ok": True, "steps": []}
        return {"result": rep}


def fail_at(k, why="没定位到模板", total=3):
    steps = [{"i": j, "do": "click", "ok": True, "result": {"ok": True}} for j in range(k)]
    steps.append({"i": k, "do": "click", "ok": False,
                  "result": {"ok": False, "why": why, "state": "refused"}})
    return {"ok": False, "n": len(steps), "ok_n": k, "steps": steps, "remaining": total - len(steps)}


def ok_suffix(n, base=0):
    return {"ok": True, "n": n, "ok_n": n,
            "steps": [{"i": j, "do": "click", "ok": True, "result": {"ok": True}} for j in range(n)]}


def case0():
    ops = [{"do": "click", "name": "a"}, {"do": "click", "name": "b"}]
    c = FakeClient([ok_suffix(2)])
    d = 宏._ops_chain(c, ops)
    assert d["ok"] is True and len(c.calls) == 1, (d, c.calls)
    return "一次成功：只发一遍（快路没变慢、原子性不变）"


def case1():
    ops = [{"do": "click", "name": "a"}, {"do": "click", "name": "b"}, {"do": "click", "name": "c"}]
    c = FakeClient([fail_at(1), ok_suffix(2)])
    d = 宏._ops_chain(c, ops)
    assert d["ok"] is True, d
    assert d["retries"] == 1, d
    assert len(c.calls) == 2 and [o["name"] for o in c.calls[1]] == ["b", "c"], c.calls
    idx = [s["i"] for s in d["steps"]]
    assert idx == [0, 1, 2], idx
    assert d["ok_n"] == 3, d
    return "重试一次成功；只重发后缀 b,c；步号并成 0,1,2"


def case2():
    ops = [{"do": "click", "name": "发布按钮"}]
    c = FakeClient([fail_at(0, total=1)])
    d = 宏._ops_chain(c, ops)
    assert len(c.calls) == 1, c.calls
    rec = d.get("recovery") or {}
    assert rec.get("retries") == 0 and rec.get("next") == "give_up", rec
    return "含危险词：0 次重试，直接放弃并给回执"


def case3():
    ops = [{"do": "click", "name": "a"}, {"do": "click", "name": "b"}]
    c = FakeClient([fail_at(1), fail_at(0, total=1), fail_at(0, total=1)])
    d = 宏._ops_chain(c, ops)
    assert d["ok"] is False, d
    rec = d.get("recovery") or {}
    assert rec.get("next") == "give_up", rec
    assert 1 <= int(rec.get("retries") or 0) <= 2, rec
    return "同一目标连续失败 → 放弃（retries=%s, %s）" % (rec.get("retries"), rec.get("reason"))


if __name__ == "__main__":
    bad = 0
    for i, fn in enumerate((case0, case1, case2, case3), 1):
        try:
            print("case%d PASS  %s" % (i, fn()))
        except AssertionError as e:
            bad += 1
            print("case%d FAIL  %s" % (i, e))
    print("%d/%d PASS" % (4 - bad, 4))
    sys.exit(0 if bad == 0 else 1)
