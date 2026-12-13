#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""闸门无窗靶 —— 给 `测试_闸门结构.py --mode headless` 用的「不建窗的靶」。

为什么要有它
============
`--mode run` 那 20 条运行用例必须有一个「提权目标」才能走 `elevated_target` 这条拒因，
原来的做法是开一个 tkinter 靶窗 + `focus_force()` 把它顶到前台——那正是口径禁止的形态
（不许起可见窗、不许抢她的焦点）。结果就是这 20 条在回归里永远不敢跑，静态面绿冒充全套绿
（债 `tst-gate-run-mode-never-collected`）。

它怎么做到「不起窗也能走提权那条」
==================================
判定链真正决定「这一下能不能派发」的是这几步：

    gate_before_motor → gate_decision → _gate_mouse/_gate_key → guard_common
      → _gate_refusal → run_motor → is_edit

其中唯一需要「问系统」的是**目标是谁**（窗口/焦点/UIA/提权位）以及**这个进程是不是提权**。
本模块只桩掉这一层（`_SP_桩`），把「向系统问事实」换成合成答案：

    合成目标 = hwnd 0x7ffe0001 / 标题 `脊髓闸门无窗靶-<pid>` / 落点 (640,480)
    合成提权 = 目标进程完整性 High(12288)，返回 {"ok":False,"need_user":True,"reason":"elevated_target"}

**判定层一行不桩**：闸怎么判、拒因怎么写、`run_motor` 有没有被调用、`_run_motor_raw` 有没有被摸到，
全是真跑的。所以这 20 条的读数是「闸对提权目标的反应」，不是「测试自说自话」。

写死的前提（都在这一个地方，改口径只改这里）
============================================
- 不建任何窗口：没有 Tk、没有 Toplevel、不调用 ShowWindow —— 「本进程可见窗峰值」恒为 0；
- 不碰光标：`_park_cursor` 桩成「不移动」，采样器仍逐个用例比对 `GetCursorPos` 前后值；
- 不抢焦点：没有任何 `SetForegroundWindow/focus_force`，采样器另记「本进程抢前台次数」；
- 不打 8811：`verify_target`（see 的预检，POST `http://127.0.0.1:8811/perceive`）桩成「视为在场」。

自证不住嘴：`采样` 线程 50ms 一次枚举可见顶层窗与前台 hwnd，跑完 `report()` 把
`可见窗峰值 / 抢前台次数 / 前台 hwnd 序列` 一起交出去，由用例汇总判 pass。

2026-12-13（fix-gaterun）
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import os
import threading
import time

HWND = 0x7FFE0001          # 合成 hwnd：真窗口编号不会到这儿（64 位用户指针空间的下限以下）
POINT = (640, 480)         # 合成落点：任意值都行，只要 22 条用例用同一个


def 可见顶层窗(pid=None):
    """当前可见的顶层窗口数；给 pid 就只数那个进程的。"""
    u = ctypes.windll.user32
    rows = []

    def _cb(h, _l):
        try:
            if u.IsWindowVisible(h):
                if pid is None:
                    rows.append(int(h))
                else:
                    p = w.DWORD()
                    u.GetWindowThreadProcessId(h, ctypes.byref(p))
                    if p.value == pid:
                        rows.append(int(h))
        except Exception:
            pass
        return True

    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)(_cb), 0)
    return rows


def 前台hwnd():
    try:
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


class 采样(threading.Thread):
    """50ms 一次：全局可见窗、本进程可见窗、前台 hwnd 序列。daemon，`stop()` 后 `report()`。"""

    def __init__(self, interval=0.05):
        threading.Thread.__init__(self)
        self.daemon = True
        self.interval = interval
        self.pid = os.getpid()
        self._ev = threading.Event()
        self.n = 0
        self.all_peak = 0
        self.our_visible_peak = 0
        self.fg_seq = []
        self.our_foreground_samples = 0

    def run(self):
        while not self._ev.is_set():
            try:
                a = len(可见顶层窗())
                o = len(可见顶层窗(self.pid))
                f = 前台hwnd()
                self.n += 1
                self.all_peak = max(self.all_peak, a)
                self.our_visible_peak = max(self.our_visible_peak, o)
                if not self.fg_seq or self.fg_seq[-1] != f:
                    self.fg_seq.append(f)
                # 本进程抢前台：前台 hwnd 属于本进程（本档不建窗，正常恒为 0）
                if f:
                    p = w.DWORD()
                    ctypes.windll.user32.GetWindowThreadProcessId(f, ctypes.byref(p))
                    if p.value == self.pid:
                        self.our_foreground_samples += 1
            except Exception:
                pass
            self._ev.wait(self.interval)

    def stop(self):
        self._ev.set()

    def report(self):
        return {"samples": self.n,
                "all_visible_peak_during": self.all_peak,
                "our_visible_peak_during": self.our_visible_peak,
                "our_foreground_samples": self.our_foreground_samples,
                "fg_seq_during_run": list(self.fg_seq)[-12:]}


class 空靶(object):
    """替身靶：有 .title（用例拿它填 --window），`.close()` 什么都不做。"""

    def __init__(self, title):
        self.title = title
        self.root = None

    def pump(self, *_a, **_k):
        return None

    def close(self):
        return None


class 无窗靶(object):
    def __init__(self):
        self.title = "脊髓闸门无窗靶-%d" % os.getpid()
        self.point = POINT
        self.hwnd = HWND
        self._old = {}
        self.stub_calls = 0
        self.installed = False

    # ---- 合成答案：提权目标 ----
    def elevation(self, hwnd=0, pid=None):
        self.stub_calls += 1
        h = int(hwnd or self.hwnd)
        return {"ok": False, "need_user": True, "reason": "elevated_target",
                "why": "无窗档桩：目标窗口所属进程完整性高于本进程（不真问系统）",
                "target": {"hwnd": h, "pid": int(pid or os.getpid()),
                           "level": "High", "integrity": 12288},
                "self_proc": {"pid": os.getpid(), "level": "Medium", "integrity": 8192},
                "hwnd": h}

    # ---- 装/卸 ----
    def 装(self, SP, XY):
        o = {}
        keep = self._old

        def _set(obj, name, val):
            o[(id(obj), name)] = getattr(obj, name, None)
            setattr(obj, name, val)

        keep.clear()
        keep.update({"dict": o})
        self._sp, self._xy = SP, XY

        # 坐标侧的提权判定：闸问「这个 hwnd 是不是提权目标」→ 这里答
        _set(XY, "elevation_gate_hwnd", self.elevation)

        # 窗口/焦点/UIA 查询层（一律换成合成答案；判定层不动）
        _set(SP, "fg_title", lambda *a, **k: self.title)
        _set(SP, "_fg_hwnd", lambda *a, **k: self.hwnd)
        _set(SP, "fg_is_target", lambda *a, **k: True)
        _set(SP, "_hwnd_for_title", lambda *a, **k: self.hwnd)
        _set(SP, "window_at", lambda x=0, y=0, *a, **k: (self.hwnd, "Edit", self.title))
        _set(SP, "control_at", lambda *a, **k: "EditControl:Edit")
        _set(SP, "focused_info", lambda *a, **k: "EditControl:无窗档桩")
        # 空输入框：type 才会落到「正文」那条（否则会先走 ^{END}）
        _set(SP, "_read_ui_text", lambda *a, **k: ("", "stub:empty-field", "EditControl:"))
        _set(SP, "is_desktop", lambda *a, **k: False)
        _set(SP, "_covering_popup", lambda *a, **k: None)
        _set(SP, "_ancestors", lambda *a, **k: [])
        _set(SP, "_hwnd_pid", lambda *a, **k: os.getpid())
        _set(SP, "focus_window", lambda *a, **k: (True, "无窗档桩：没有窗口可置前"))
        _set(SP, "_park_cursor", lambda *a, **k: (True, {"x": self.point[0], "y": self.point[1],
                                                         "why": "无窗档桩：不移动光标"}))
        _set(SP, "_idle_sec", lambda *a, **k: 99.0)
        # see 的预检：真身会 POST 8811 /perceive，这里视为在场
        _set(SP, "verify_target", lambda *a, **k: (True, "无窗档桩：合成目标视为在场（不查 8811 感知）"))
        self.installed = True
        return self

    def 卸(self, SP, XY):
        o = (self._old or {}).get("dict") or {}
        for (oid, name), val in list(o.items()):
            obj = SP if oid == id(SP) else (XY if oid == id(XY) else None)
            if obj is None:
                continue
            try:
                setattr(obj, name, val)
            except Exception:
                pass
        self._old = {}
        self.installed = False

    def report(self):
        return {"route": "无窗桩：不建窗口，桩『窗口/焦点/UIA 查询层』，判定链真跑",
                "hwnd": hex(self.hwnd), "title": self.title, "point": list(self.point),
                "elevation_stub_calls": self.stub_calls,
                "stubbed": ["fg_title", "_fg_hwnd", "fg_is_target", "_hwnd_for_title",
                            "window_at", "control_at", "focused_info", "_read_ui_text",
                            "is_desktop", "_covering_popup", "_ancestors", "_hwnd_pid",
                            "focus_window", "_park_cursor", "_idle_sec", "verify_target",
                            "坐标.elevation_gate_hwnd"],
                "real_chain": ["gate_before_motor", "gate_decision", "_gate_mouse",
                               "_gate_key", "guard_common", "_gate_refusal", "run_motor",
                               "is_edit"]}


if __name__ == "__main__":
    # 自检：不装任何东西，只报「现在几个可见窗、前台是谁」，用来确认本模块本身不动系统
    t = 采样()
    t.start()
    time.sleep(0.5)
    t.stop()
    t.join(2)
    print({"可见顶层窗": len(可见顶层窗()), "前台": 前台hwnd(), **t.report()})
