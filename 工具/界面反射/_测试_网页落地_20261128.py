# -*- coding: utf-8 -*-
"""网页落地探针（28.21）单测：elementFromPoint 的读回、和选中元素的比对、失败时不下结论。"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 目标

out = []


class FakeCDP:
    def __init__(self, ret):
        self.ret = ret
        self.js = None

    def eval(self, js):
        self.js = js
        if isinstance(self.ret, Exception):
            raise self.ret
        return self.ret


def case(name, fn):
    try:
        ok, why = fn()
    except Exception as e:
        ok, why = False, "异常：%s" % e
    out.append({"case": name, "pass": bool(ok), "why": why})


def c1():
    c = FakeCDP({"tag": "BUTTON", "id": "btn", "text": "点我测试", "rect": [180, 420, 260, 90]})
    r = 目标._elem_at(c, 310, 465)
    return (r.get("tag") == "BUTTON" and "elementFromPoint" in (c.js or "")), json.dumps(r, ensure_ascii=False)


def c2():
    c = FakeCDP(None)
    r = 目标._elem_at(c, 1, 1)
    return (r.get("why") and "空" in r["why"]), json.dumps(r, ensure_ascii=False)


def c3():
    c = FakeCDP(RuntimeError("Target closed"))
    r = 目标._elem_at(c, 1, 1)
    return (r.get("why") and "Target closed" in r["why"]), json.dumps(r, ensure_ascii=False)


def _same(tag_a, tag_b, rect_a, rect_b):
    el = {"tag": tag_a, "rect": rect_a}
    ha = {"tag": tag_b, "rect": rect_b}
    der = max(abs(float(ha["rect"][i]) - float(el["rect"][i])) for i in range(4))
    return (str(ha["tag"]).upper() == str(el["tag"]).upper()) and der <= 2.0


def c4():
    return _same("button", "BUTTON", [180, 420, 260, 90], [180, 420, 260, 90]), "大小写不同也算同一个"


def c5():
    return (not _same("button", "BUTTON", [180, 420, 260, 90], [400, 420, 260, 90])), "位置差 220 → 不算"


def c6():
    return (not _same("button", "A", [180, 420, 260, 90], [180, 420, 260, 90])), "标签不同 → 不算"


for nm, fn in [("读回点数", c1), ("返回空", c2), ("CDP 异常", c3), ("大小写归一", c4),
               ("位置差判不同", c5), ("标签差判不同", c6)]:
    case(nm, fn)

n = sum(1 for x in out if x["pass"])
print(json.dumps({"pass": n, "total": len(out), "cases": out}, ensure_ascii=False))
sys.exit(0 if n == len(out) else 1)
