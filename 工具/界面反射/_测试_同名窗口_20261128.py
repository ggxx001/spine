# -*- coding: utf-8 -*-
"""同名窗口择优的单测：不拉起窗口，monkeypatch _win32_pick / ControlFromHandle。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 语义  # noqa: E402

cases = []


def fake_pick(title, cls="", proc=""):
    return [{"hwnd": 1001, "title": title}]


class FakeCtl(object):
    def __init__(self, name):
        self.Name = name


def fake_ctl(hwnd):
    return FakeCtl("ctl-%s" % hwnd)


语义._win32_pick = fake_pick
语义.auto.ControlFromHandle = fake_ctl


def run(name, fn):
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, "异常：%s" % e
    cases.append({"case": name, "pass": bool(ok), "detail": detail})


def c1():
    ctl, title, ch, why = 语义.resolve_ambiguous(["B - Notepad", "A - Notepad"], "A - Notepad")
    return (ctl is not None and title == "A - Notepad" and why is None), {"title": title, "why": why}


def c2():
    ctl, title, ch, why = 语义.resolve_ambiguous(["Z - x", "Y - x"], "不存在的名字")
    return (ctl is not None and title == "Z - x"), {"title": title, "pick": "topmost"}


def c3():
    ctl, title, ch, why = 语义.resolve_ambiguous([], "A")
    return (ctl is None and why == "候选为空"), {"why": why}


def c4():
    orig = 语义._win32_pick
    语义._win32_pick = lambda *a, **k: []
    try:
        ctl, title, ch, why = 语义.resolve_ambiguous(["A - Notepad"], "A - Notepad")
    finally:
        语义._win32_pick = orig
    return (ctl is None and "不在可见列表" in str(why)), {"why": why}


def c5():
    ctl, title, ch, why = 语义.resolve_ambiguous(["A", 123, None], "")
    return (title in ("A", "123")), {"title": title, "choices": ch}


for nm, f in (("精确同名优先", c1), ("没有精确就取最上层", c2), ("空候选说清", c3),
              ("挑出的窗口不在列表", c4), ("候选里混非字符串不炸", c5)):
    run(nm, f)

passed = sum(1 for c in cases if c["pass"])
print(json.dumps({"pass": passed, "total": len(cases), "cases": cases}, ensure_ascii=False))
sys.exit(0 if passed == len(cases) else 1)
