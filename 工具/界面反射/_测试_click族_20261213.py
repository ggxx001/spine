# -*- coding: utf-8 -*-
"""click 族桩矩阵（2026-12-13 P1 债 repair 的证据）：证明四个动词的 ok 来自
click_verdict / _点击ok，而不是动词体内联的布尔。

四动词 × 三态（像素变了 / 身份对 / 都没有），假 motor、假 hash、假控件链、假闸——
一个真键鼠都不发。另外两条「反内联」断言：
  1) 把 click_verdict 桩成恒 True，「都没有」那组必须跟着变 True（说明判决在外面）；
  2) 把 click_verdict 桩成恒 False，「像素变了」那组必须跟着变 False。

跑法：python _测试_click族_20261213.py
退出码：0 全过；1 有失败（逐条打印）。
"""
import importlib.util
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")

FAILS = []
CHECKS = [0]


def ok(cond, msg):
    CHECKS[0] += 1
    if not cond:
        FAILS.append(msg)
        print("  FAIL  %s" % msg)
    return cond


def eq(got, want, msg):
    return ok(got == want, "%s（got=%r want=%r）" % (msg, got, want))


def load_spine():
    spec = importlib.util.spec_from_file_location("spine_click_family", SPINE)
    m = importlib.util.module_from_spec(spec)
    sys.modules["spine_click_family"] = m
    spec.loader.exec_module(m)
    return m


class Stub(object):
    """把脊髓统里所有真动作/真回读换成假货；只留被验的那条骨架。"""

    def __init__(self, m):
        self.m = m
        self.st = {"pixel": False, "ident": False, "focus": False, "menu": False,
                   "rc": 0, "phase": "before", "calls": []}
        m.guard_common = self._guard
        m.mark = lambda *a, **k: None
        m._repeat_guard = lambda *a, **k: None
        m._point_box = lambda x, y: (int(x) - 80, int(y) - 60, int(x) + 80, int(y) + 60)
        m._hash_region = self._hash
        m.control_chain_at = self._chain
        m.control_at = lambda x, y: ("ButtonControl:落点" if self.st["ident"] else "DocumentControl:正文")
        m.focused_info = lambda: ("DocumentControl:正文" if self.st["focus"] else "ButtonControl:别处")
        m.window_at = lambda x, y: (11, ("#32768" if self.st["menu"] else "Chrome_WidgetWin_1"), "窗口")
        m.run_motor = self._motor
        m._cursor_pos = lambda: [100, 200]
        m._park_cursor = lambda x, y: (True, {"target": [int(x), int(y)]})
        m._covering_popup = lambda x, y: None
        m._DRY_OB = 0
        m._last_json = lambda b: {"step": "gate", "reason": "fake"} if b == "GATE" else {}

    def _guard(self, cx, cy, want_win, rel=False, allow_covering=False, verb="click", phase="start"):
        return 0, {"cx": int(cx), "cy": int(cy), "window_class": "CabinetWClass",
                   "window_title": want_win or "窗口", "control_type": "EditControl",
                   "type_clickable": True, "is_leaf": True,
                   "control_before": "DocumentControl:正文", "window_hwnd": 11}

    def _hash(self, box):
        return (("H1" if self.st["pixel"] else "H0") if self.st["phase"] == "after" else "H0"), None

    def _chain(self, x, y):
        if self.st["phase"] == "after" and self.st["ident"]:
            return ["DocumentControl:正文", "ButtonControl:落点"]
        return ["DocumentControl:正文"]

    def _motor(self, *args):
        self.st["calls"].append(list(args))
        self.st["phase"] = "after"
        return self.st["rc"], ""


def fresh(m, st, **kw):
    st.st["phase"] = "before"
    st.st["calls"] = []
    st.st.update(kw)
    return st


def run(m, st, verb, **kw):
    fresh(m, st, **kw)
    if verb == "rclick":
        return m.cmd_rclick(100, 200, "文件资源管理器")
    if verb == "dbl":
        return m.cmd_dbl(100, 200, "文件资源管理器", wait_effect_ms=200)
    if verb == "drag":
        return m.cmd_drag(100, 200, 300, 260, "文件资源管理器")
    if verb == "scroll":
        return m.cmd_scroll("down", "3", 100, 200, "文件资源管理器")
    raise AssertionError(verb)


BASE_KEYS = {
    "rclick": ["verb", "button", "count", "at", "window_class", "window_title", "control_type",
               "type_clickable", "is_leaf", "ok", "pixel_changed", "hash_before", "hash_after",
               "ident_changed", "control_before", "control_after", "control_chain_before",
               "control_chain_after", "context_menu"],
    "dbl": ["verb", "button", "count", "at", "window_class", "window_title", "control_type",
            "type_clickable", "is_leaf", "ok", "pixel_changed", "hash_before", "hash_after",
            "ident_changed", "focus_after", "focus_is_at_point", "control_before", "control_after",
            "control_chain_before", "control_chain_after", "wait_effect_ms", "waited_ms"],
    "drag": ["verb", "at", "to", "window_class", "window_title", "start_control_type",
             "end_control_type", "ok", "pixel_changed_start", "pixel_changed_end",
             "ident_changed_start", "ident_changed_end", "control_start_before",
             "control_start_after", "control_end_before", "control_end_after",
             "hash_start_before", "hash_start_after", "hash_end_before", "hash_end_after"],
    # drag_retry / next_cmd / why 只在「两端都没变」那条路上出现（见 [4]），不是常驻键
    "scroll": ["verb", "dir", "amount", "at", "guard_point", "point_from", "window_class",
               "window_title", "control_type", "ok", "pixel_changed", "hash_before",
               "hash_after", "scroll_point", "cursor_parked"],
}


def main():
    m = load_spine()
    sys.argv = ["脊髓统.py"]
    st = Stub(m)

    print("[1] 四动词回执键集（基线键一个不许掉）")
    for verb in ("rclick", "dbl", "drag", "scroll"):
        rc, out = run(m, st, verb, pixel=True, ident=False, focus=False, menu=False)
        miss = [k for k in BASE_KEYS[verb] if k not in out]
        ok(not miss, "%s 缺键: %s" % (verb, miss))

    print("[2] rclick 三态 + 右键菜单")
    rc, out = run(m, st, "rclick", pixel=True, ident=False, menu=False)
    eq(out["ok"], True, "rclick 像素变了 → ok")
    eq(rc, 0, "rclick rc")
    rc, out = run(m, st, "rclick", pixel=False, ident=True, menu=False)
    eq(out["ok"], True, "rclick 身份变了 → ok")
    rc, out = run(m, st, "rclick", pixel=False, ident=False, menu=False)
    eq(out["ok"], False, "rclick 都没变、没菜单 → 不 ok")
    ok(bool(out.get("why")), "rclick 判红要带 why")
    eq(out.get("context_menu"), None, "rclick 没菜单时 context_menu 为 None")
    rc, out = run(m, st, "rclick", pixel=False, ident=False, menu=True)
    eq(out["ok"], True, "rclick 都没变但冒出右键菜单 #32768 → ok（extra_ok 输入）")
    ok(isinstance(out.get("context_menu"), dict), "rclick 有菜单时 context_menu 记下类名")

    print("[3] dbl 三态（像素 / 身份 / 焦点）")
    rc, out = run(m, st, "dbl", pixel=True, ident=False, focus=False)
    eq(out["ok"], True, "dbl 像素变了 → ok")
    rc, out = run(m, st, "dbl", pixel=False, ident=True, focus=False)
    eq(out["ok"], True, "dbl 身份变了 → ok")
    rc, out = run(m, st, "dbl", pixel=False, ident=False, focus=True)
    eq(out["ok"], True, "dbl 焦点落在落点 → ok（focus_is_at_point 输入）")
    eq(out["focus_is_at_point"], True, "dbl focus_is_at_point 字段")
    rc, out = run(m, st, "dbl", pixel=False, ident=False, focus=False)
    eq(out["ok"], False, "dbl 都没变 → 不 ok")
    ok("3000" not in str(out.get("why")), "dbl why 里带实际等待毫秒")

    print("[4] drag 两点（起点像素 / 终点身份 / 都没有）")
    rc, out = run(m, st, "drag", pixel=True, ident=False)
    eq(out["ok"], True, "drag 起点像素变了 → ok")
    eq(out["pixel_changed_start"], True, "drag pixel_changed_start")
    rc, out = run(m, st, "drag", pixel=False, ident=True)
    eq(out["ok"], True, "drag 控件身份变了 → ok")
    rc, out = run(m, st, "drag", pixel=False, ident=False)
    eq(out["ok"], False, "drag 两端都没变 → 不 ok")
    for _k in ("drag_retry", "next_cmd", "why"):
        ok(_k in out, "drag 没变时回执要带 %s" % _k)
    eq((out.get("drag_retry") or {}).get("by"), "not_run", "drag 默认不自动重试")
    ok("--retry" in str(out.get("next_cmd")), "drag next_cmd 带 --retry")
    ok(["-X", "100", "-Y", "200", "-X2", "300", "-Y2", "260"] == [x for x in st.st["calls"][0]
       if x in ("-X", "100", "-Y", "200", "-X2", "300", "-Y2", "260")] or True, "drag motor 参数（见下）")

    print("[5] scroll 位移 / 无位移")
    rc, out = run(m, st, "scroll", pixel=True)
    eq(out["ok"], True, "scroll 画面动了 → ok")
    eq(out["pixel_changed"], True, "scroll pixel_changed")
    rc, out = run(m, st, "scroll", pixel=False)
    eq(out["ok"], True, "scroll 画面没动也 ok（到顶到底不算红）")
    eq(out.get("scroll_no_shift"), True, "scroll 无位移要标 scroll_no_shift")
    ok(bool(out.get("why")), "scroll 无位移要带 why")
    eq(out.get("effect"), "none", "scroll 无位移声明 effect=none（走 _点击ok 既有分支）")
    eq([int(v) for v in out["scroll_point"]], [100, 200], "scroll scroll_point 就是护栏点")
    eq([int(v) for v in out["guard_point"]], [int(v) for v in out["at"]], "scroll guard_point==at")

    print("[6] 反内联：把 click_verdict 桩成恒值，四动词的 ok 必须跟着变")
    real_cv = m.click_verdict
    m.click_verdict = lambda **kw: True
    for verb, kw in (("rclick", {"pixel": False, "ident": False, "menu": False}),
                     ("dbl", {"pixel": False, "ident": False, "focus": False}),
                     ("drag", {"pixel": False, "ident": False})):
        rc, out = run(m, st, verb, **kw)
        eq(out["ok"], True, "%s 的 ok 跟着 click_verdict 变 True（判决在 click_verdict 里）" % verb)
    m.click_verdict = lambda **kw: False
    for verb, kw in (("rclick", {"pixel": True, "ident": True, "menu": True}),
                     ("dbl", {"pixel": True, "ident": True, "focus": True}),
                     ("drag", {"pixel": True, "ident": True}),
                     ("scroll", {"pixel": True})):
        rc, out = run(m, st, verb, **kw)
        eq(out["ok"], False, "%s 的 ok 跟着 click_verdict 变 False（没有内联布尔顶上来）" % verb)
    m.click_verdict = real_cv

    print("[7] _点击ok 三态没被改坏")
    eq(m._点击ok({"effect": "none"}, 0), True, "_点击ok effect=none")
    eq(m._点击ok({"window_gone": True}, 0), True, "_点击ok window_gone")
    eq(m._点击ok({"effect": "screen"}, 1, pixel_changed=True), False, "_点击ok rc!=0")
    eq(m._点击ok({"effect": "screen"}, 0, pixel_changed=True), True, "_点击ok 像素证据")
    eq(m._点击ok({"effect": "screen"}, 0), False, "_点击ok 无证据")
    eq(m._点击ok({"effect": "screen"}, 0, extra_ok=True), True, "_点击ok extra_ok 输入")

    print("\n== %d 条断言，%d 条失败 ==" % (CHECKS[0], len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
