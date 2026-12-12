# -*- coding: utf-8 -*-
"""2026-12-01 对照实验：菜单循环里，mouse_event 与 SendInput 谁点得动？

现象：点菜单栏「编辑」能开菜单；菜单展开后点「查找」，既不触发也不关闭菜单。
假设：菜单弹出后进入 TrackPopupMenu 的消息循环，mouse_event（老 API）在同一点不生效，
      换成 SendInput（现代注入、更接近真实输入）就生效。

做法：开菜单 → 读「查找」矩形 → 分别用 mouse_event / SendInput 点它 → 看菜单是否关闭。
判据：点完「查找」从树里消失 = 这次点击被菜单接收了。
"""
import ctypes
import sys
import time

import uiautomation as a

u = ctypes.windll.user32
u.SetProcessDPIAware()

SM_CXSCREEN, SM_CYSCREEN = 0, 1

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ULONG_PTR)]


class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTunion)]


INPUT_MOUSE = 0
F_MOVE, F_DOWN, F_UP, F_ABS = 0x0001, 0x0002, 0x0004, 0x8000


def find_notepad(max_wait=8.0):
    got = []

    def cb(h, lp):
        if not u.IsWindowVisible(h):
            return True
        b = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, b, 256)
        if b.value == "Notepad":
            got.append(int(h))
            return False
        return True

    t0 = time.time()
    while time.time() - t0 < max_wait:
        got.clear()
        u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)(cb), 0)
        if got:
            return got[0]
        time.sleep(0.3)
    return 0


def bfs_find(root, prefix, max_nodes=300):
    q, n = [root], 0
    while q and n < max_nodes:
        c = q.pop(0)
        n += 1
        try:
            nm = c.Name or ""
            ty = c.ControlTypeName or ""
        except Exception:
            continue
        if "MenuItem" in ty and nm.startswith(prefix):
            return c, nm
        try:
            q.extend(c.GetChildren())
        except Exception:
            pass
    return None, None


def _send(flags, dx=0, dy=0):
    mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
    inp = INPUT(INPUT_MOUSE, _INPUTunion(mi=mi))
    u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def move_sendinput(x, y):
    sw, sh = u.GetSystemMetrics(SM_CXSCREEN), u.GetSystemMetrics(SM_CYSCREEN)
    _send(F_MOVE | F_ABS, int(x * 65535 / (sw - 1)), int(y * 65535 / (sh - 1)))


def click_sendinput(x, y, hold_ms=80, settle=0.9):
    move_sendinput(x, y)
    time.sleep(0.25)
    _send(F_DOWN)
    time.sleep(hold_ms / 1000.0)
    _send(F_UP)
    time.sleep(settle)


def click_mouse_event(x, y, hold_ms=80, settle=0.9):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.25)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(hold_ms / 1000.0)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(settle)


def open_edit_menu(w):
    edit, _ = bfs_find(w, "编辑")
    if edit is None:
        return False
    r = edit.BoundingRectangle
    click_sendinput((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    return True


def probe(w, label, clicker):
    """开一次菜单，用指定方式点「查找」，看菜单关没关。"""
    u.keybd_event(0x1B, 0, 0, 0)
    u.keybd_event(0x1B, 0, 2, 0)
    time.sleep(0.5)
    if not open_edit_menu(w):
        print("%s: 开不了菜单" % label)
        return
    f, _ = bfs_find(w, "查找")
    if f is None:
        print("%s: 菜单没开出来" % label)
        return
    r = f.BoundingRectangle
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    clicker(cx, cy)
    still = bfs_find(w, "查找")[0] is not None
    print("%s: 点 (%d,%d) 之后菜单还在=%s -> %s"
          % (label, cx, cy, still, "没被接收" if still else "被接收了（菜单关闭）"))


def main():
    h = find_notepad()
    if not h:
        print("NO_NOTEPAD")
        return 1
    w = a.ControlFromHandle(h)
    u.ShowWindow(h, 9)
    u.SetForegroundWindow(h)
    time.sleep(0.9)
    print("hwnd", h, "屏幕", u.GetSystemMetrics(SM_CXSCREEN), u.GetSystemMetrics(SM_CYSCREEN))
    probe(w, "A mouse_event", click_mouse_event)
    probe(w, "B SendInput   ", click_sendinput)
    return 0


if __name__ == "__main__":
    sys.exit(main())
