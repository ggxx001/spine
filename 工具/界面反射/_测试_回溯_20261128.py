# -*- coding: utf-8 -*-
"""回溯（backtrack）单测：失败在只读步后面时，先回放那个只读步再重试；写步不回放。
跑法：python _测试_回溯_20261128.py
"""
import json
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 恢复  # noqa: E402

CASES = []


def mk_runonce(fail_at, calls):
    """fail_at：1 基步号，第一次到这里失败，之后成功（模拟「界面慢了一拍」）。"""
    state = {"failed": False}

    def run_once(slice_, base, tr):
        calls.append((base, len(slice_)))
        results = []
        for idx, st in enumerate(slice_, 1):
            i = base + idx
            if i == fail_at and not state["failed"]:
                state["failed"] = True
                r = {"step": i, "kind": 恢复._step_kind(st), "ok": False,
                     "why": "没定位到 模板", "recovery": {"evidence_path": "x.png"}}
                results.append(r)
                return results, i
            results.append({"step": i, "kind": 恢复._step_kind(st), "ok": True})
        return results, 0

    return run_once


def case1():
    calls = []
    steps = [{"wait": 0.2}, {"verify": "界面就绪"}, {"click": "确定"}]
    out, fabs, tr = 恢复.drive(mk_runonce(3, calls), steps)
    rec = out[-1].get("recovery") or {}
    bt = rec.get("backtrack")
    ok = (fabs == 0 and calls[0] == (0, 3) and calls[1][0] == 1
          and [r["step"] for r in out] == [1, 2, 3])
    return {"name": "只读步后的失败→回放上一步", "ok": ok, "calls": calls,
            "steps": [r["step"] for r in out], "backtrack": bt}


def case2():
    calls = []
    steps = [{"click": "a"}, {"click": "b"}, {"click": "c"}]
    out, fabs, tr = 恢复.drive(mk_runonce(3, calls), steps)
    rec = out[-1].get("recovery") or {}
    # 上一步是 click（写）→ 不许回放：重试应直接从第 3 步开始（base=2）
    ok = (fabs == 0 and calls[1][0] == 2)
    return {"name": "写步后的失败→不回放", "ok": ok, "calls": calls, "backtrack": rec.get("backtrack")}


def case3():
    calls = []
    steps = [{"click": "a"}, {"wait": 0.2}]
    out, fabs, tr = 恢复.drive(mk_runonce(1, calls), steps)
    rec = out[-1].get("recovery") or {}
    ok = (fabs == 0 and len(calls) == 2 and calls[1][0] == 0)
    return {"name": "第 1 步失败→没得回放（按写操作重试 1 次）", "ok": ok, "calls": calls, "fabs": fabs}


def case4():
    calls = []
    steps = [{"click": "提交表单"}, {"click": "确定"}]
    out, fabs, tr = 恢复.drive(mk_runonce(2, calls), steps)
    rec = out[-1].get("recovery") or {}
    ok = (calls[1][0] == 1 and not rec.get("backtrack"))  # 不把上一步「提交」再点一遍
    return {"name": "危险词在上一步→不回放它", "ok": ok, "calls": calls,
            "human": rec.get("human_required")}


for fn in (case1, case2, case3, case4):
    try:
        CASES.append(fn())
    except Exception as e:
        CASES.append({"name": fn.__name__, "ok": False, "error": repr(e)})

ok_n = sum(1 for c in CASES if c.get("ok"))
print(json.dumps({"pass": ok_n, "total": len(CASES), "cases": CASES}, ensure_ascii=False, indent=1))
sys.exit(0 if ok_n == len(CASES) else 1)
