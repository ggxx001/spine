# -*- coding: utf-8 -*-
"""动作级编译单测：记录/命中/窗口漂移/无记录/命中计数。"""
import os
import sys
import json

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 编译
import 目标

STEPS = [{"wait": 0.1}, {"click_rel": [0.5, 0.5], "window": "假窗口"}, {"type": "abc"}]
KEY = 编译.key_of(STEPS)
CASES = []
_orig_pick = 目标.pick_window


def case(name, fn):
    try:
        fn()
        CASES.append({"case": name, "pass": True})
    except AssertionError as e:
        CASES.append({"case": name, "pass": False, "why": str(e)})


def _reset():
    if os.path.exists(编译.PLAN):
        os.remove(编译.PLAN)


def _fake(rect):
    def f(title):
        if title == "假窗口":
            return {"title": "假窗口", "rect": list(rect), "hwnd": 1}, "ok"
        return None, "没有这个窗口"
    return f


def c1_记录后能命中():
    _reset()
    编译.remember(KEY, [{"i": 1, "kind": "wait", "at": None, "window": None, "rect": None},
                        {"i": 2, "kind": "click_rel", "at": [10, 20], "window": "假窗口", "rect": [0, 0, 100, 100]}])
    目标.pick_window = _fake([0, 0, 100, 100])
    ok, why = 编译.can_replay(KEY)
    assert ok, why
    assert 编译.recall(KEY)["rows"][1]["at"] == [10, 20]


def c2_窗口漂移不认():
    _reset()
    编译.remember(KEY, [{"i": 2, "kind": "click_rel", "at": [10, 20], "window": "假窗口", "rect": [0, 0, 100, 100]}])
    目标.pick_window = _fake([200, 200, 100, 100])
    ok, why = 编译.can_replay(KEY)
    assert not ok and "位置/尺寸变了" in why, why


def c3_窗口没了不认():
    _reset()
    编译.remember(KEY, [{"i": 2, "kind": "click_rel", "at": [10, 20], "window": "假窗口", "rect": [0, 0, 100, 100]}])
    目标.pick_window = lambda t: (None, "没有")
    ok, why = 编译.can_replay(KEY)
    assert not ok and "不在了" in why, why


def c4_没记录():
    _reset()
    ok, why = 编译.can_replay("不存在的key")
    assert not ok and "没有编译记录" in why, why


def c5_命中计数():
    _reset()
    编译.remember(KEY, [{"i": 1, "kind": "wait", "at": None, "window": None, "rect": None}])
    编译.hit(KEY)
    编译.hit(KEY)
    assert 编译.recall(KEY)["hits"] == 2, 编译.recall(KEY)


def c6_小漂移容忍():
    _reset()
    编译.remember(KEY, [{"i": 2, "kind": "click_rel", "at": [10, 20], "window": "假窗口", "rect": [0, 0, 100, 100]}])
    目标.pick_window = _fake([2, 1, 100, 101])
    ok, why = 编译.can_replay(KEY)
    assert ok, why


try:
    for name, fn in [("记录后能命中", c1_记录后能命中), ("窗口漂移不认", c2_窗口漂移不认),
                     ("窗口没了不认", c3_窗口没了不认), ("没记录", c4_没记录),
                     ("命中计数", c5_命中计数), ("小漂移容忍", c6_小漂移容忍)]:
        case(name, fn)
finally:
    目标.pick_window = _orig_pick

_p = sum(1 for c in CASES if c["pass"])
print(json.dumps({"pass": _p, "total": len(CASES), "cases": CASES}, ensure_ascii=False))
sys.exit(0 if _p == len(CASES) else 1)
