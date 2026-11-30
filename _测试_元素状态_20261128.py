# -*- coding: utf-8 -*-
"""元素状态（28.24）单测：状态快照只报真变了的字段；框挪 <6px 不算。全用假控件，不碰真窗口。"""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 元素状态 as S

out = []


def case(name, fn):
    try:
        ok, why = fn()
    except Exception as e:
        ok, why = False, "异常：%s" % e
    out.append({"case": name, "pass": bool(ok), "why": why})


class R:
    def __init__(self, l, t, r, b):
        self.left, self.top, self.right, self.bottom = l, t, r, b


class Fake:
    def __init__(self, enabled=True, toggle=None, value=None, rect=(0, 0, 10, 10)):
        self.IsEnabled = enabled
        self.IsKeyboardFocusable = True
        self.BoundingRectangle = R(*rect)
        self._toggle = toggle
        self._value = value

    def GetTogglePattern(self):
        if self._toggle is None:
            raise RuntimeError("no toggle")
        class P:
            ToggleState = self._toggle
        return P()

    def GetValuePattern(self):
        if self._value is None:
            raise RuntimeError("no value")
        class P:
            Value = self._value
        return P()


def c1():
    st = S.state_of(Fake())
    return (st.get("enabled") is True and st.get("rect") == [0, 0, 10, 10] and "toggle" not in st), json.dumps(st, ensure_ascii=False)


def c2():
    st = S.state_of(Fake(toggle=1))
    return (st.get("toggle") == "1"), json.dumps(st, ensure_ascii=False)


def c3():
    d = S.diff({"enabled": True}, {"enabled": False})
    return ("enabled" in d and d["enabled"]["after"] is False), json.dumps(d, ensure_ascii=False)


def c4():
    d = S.diff({"enabled": True, "rect": [0, 0, 10, 10]}, {"enabled": True, "rect": [2, 0, 12, 10]})
    return (d == {}), json.dumps(d, ensure_ascii=False)


def c5():
    d = S.diff({"rect": [0, 0, 10, 10]}, {"rect": [0, 0, 40, 10]})
    return ("rect" in d), json.dumps(d, ensure_ascii=False)


def c6():
    d = S.diff({}, {})
    return (d == {}), "两边都没有字段"

def c7():
    seq = [{"enabled": True, "toggle": "0"}, {"enabled": True, "toggle": "1"}]
    box = {"n": 0}

    def st():
        i = box["n"]; box["n"] = min(i + 1, 1)
        return seq[i]
    r = S.observe(st, lambda: None, settle=0)
    return (r["changed"] is True and "toggle" in r["keys"]), json.dumps(r, ensure_ascii=False)


def c8():
    box = {"n": 0}

    def st():
        i = box["n"]; box["n"] = min(i + 1, 1)
        return {"enabled": True}
    r = S.observe(st, lambda: None, settle=0)
    return (r["changed"] is False), json.dumps(r, ensure_ascii=False)


def c9():
    r = S.observe(lambda: None, lambda: None, settle=0)
    return (r["changed"] is None), json.dumps(r, ensure_ascii=False)


def c10():
    ok, bad = S.match_expect({"enabled": True, "toggle": "0"}, {"enabled": "True"})
    return ok and not bad, json.dumps(bad, ensure_ascii=False)


def c11():
    ok, bad = S.match_expect({"enabled": True, "toggle": "0"}, {"toggle": "1"})
    return (not ok) and "toggle" in bad, json.dumps(bad, ensure_ascii=False)


def c12():
    ok, bad = S.match_expect({}, {"enabled": "True"})
    return (not ok), json.dumps(bad, ensure_ascii=False)


for nm, fn in [("快照基本字段", c1), ("toggle 读到", c2), ("enabled 变了", c3),
               ("框挪 2px 不算", c4), ("框宽变 30 算", c5), ("空对比", c6),
               ("点后 toggle 变", c7), ("点后没变", c8), ("读不到不下结论", c9),
               ("期望子集成立", c10), ("期望子集不成立", c11), ("空快照不成立", c12)]:
    case(nm, fn)

n = sum(1 for x in out if x["pass"])
print(json.dumps({"pass": n, "total": len(out), "cases": out}, ensure_ascii=False))
sys.exit(0 if n == len(out) else 1)
