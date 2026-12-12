# -*- coding: utf-8 -*-
"""验「拖拽不再自己重试」（2026-12-01，t2/用户口径：脊髓不自作主张）

做法：把 _drag_once 换成假的，第一次返回 ok=False（两端都没变），
  · 不带 --retry：必须只被调用 1 次，回执里 drag_retry.by == "not_run"，且给 next_cmd 带 --retry；
  · 带 --retry：必须被调用 2 次（第二次 ms=900），回执 drag_retry.by 说明是显式重试。
不真动鼠标，所以不依赖前台窗口。
"""
import importlib.util
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load(argv):
    spec = importlib.util.spec_from_file_location("spine_drag", os.path.join(HERE, "脊髓统.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.argv = ["脊髓统.py"] + list(argv)
    spec.loader.exec_module(mod)
    return mod


class _FakeCtx:
    def __init__(self, plan):
        self.plan = list(plan)
        self.calls = []

    def __call__(self, ms):
        self.calls.append(ms)
        ok = self.plan.pop(0) if self.plan else False
        return 0, {"ok": ok, "why": "假结果 ok=%s" % ok, "start": {"px": 1, "py": 1},
                   "end": {"px": 2, "py": 2}, "ms": ms}


def run(argv, plan):
    mod = load(argv)
    fake = _FakeCtx(plan)
    gout = {"ok": False, "why": "假：两端都没变"}
    rc = mod._drag_retry_gate(gout, 10, 10, 60, 60, fake, 0)
    return fake.calls, {"rc": rc, "ok": gout.get("ok"), "gout": gout}


def main():
    res = {}
    # ① 默认：第一次没变 → 不许自己再来一次
    calls, out = run([], [False, True])
    body = out.get("gout") or {}
    res["no_retry"] = {"calls": calls, "n_calls": len(calls),
                       "retry": body.get("drag_retry"),
                       "why": str(body.get("why"))[:120],
                       "next_cmd": body.get("next_cmd"),
                       "pass": (len(calls) == 0 and (body.get("drag_retry") or {}).get("by") == "not_run"
                                and "--retry" in str(body.get("next_cmd") or ""))}
    # ② 显式 --retry：才允许第二次
    calls2, out2 = run(["--retry"], [False, True])
    body2 = out2.get("gout") or {}
    res["with_retry"] = {"calls": calls2, "n_calls": len(calls2),
                         "retry": body2.get("drag_retry"),
                         "pass": (len(calls2) == 1 and calls2[0] == 900
                                  and (body2.get("drag_retry") or {}).get("by") == "explicit --retry")}
    res["pass"] = res["no_retry"]["pass"] and res["with_retry"]["pass"]
    print(json.dumps(res, ensure_ascii=False))
    with io.open(os.path.join(HERE, "..", "..", "_tmp", "drag重试闸_结果.json"), "w",
                 encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
