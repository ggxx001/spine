# -*- coding: utf-8 -*-
"""测：目标窗口的弹出层（菜单/下拉/右键菜单）是不是独立窗口。ctypes 版。

用法：python _测弹层.py "Notepad"
"""
import sys, json, ctypes
from ctypes import wintypes

u = ctypes.windll.user32
u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]

GWL_EXSTYLE = -20
WS_POPUP = 0x80000000
GW_OWNER = 4


def text(h):
    b = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(h, b, 512)
    return b.value


def cls(h):
    b = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(h, b, 256)
    return b.value


def pid_of(h):
    p = wintypes.DWORD()
    u.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def rect_of(h):
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


frag = (sys.argv[1] if len(sys.argv) > 1 else "Notepad").lower()
top = []


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def cb(h, _):
    if u.IsWindowVisible(h) and frag in text(h).lower():
        top.append(h)
    return True


u.EnumWindows(cb, 0)
if not top:
    print(json.dumps({"ok": False, "why": "no window"}, ensure_ascii=False))
    sys.exit(1)

mh = top[0]
mpid = pid_of(mh)
others = []


@ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
def cb2(h, _):
    if h == mh or not u.IsWindowVisible(h):
        return True
    if pid_of(h) != mpid:
        return True
    ex = u.GetWindowLongW(h, GWL_EXSTYLE)
    others.append({
        "hwnd": h, "cls": cls(h), "title": text(h), "rect": rect_of(h),
        "popup": bool(ex & WS_POPUP), "owner": u.GetWindow(h, GW_OWNER),
    })
    return True


u.EnumWindows(cb2, 0)
print(json.dumps({"ok": True,
                  "main": {"hwnd": mh, "title": text(mh), "class": cls(mh), "rect": rect_of(mh)},
                  "others": others, "n": len(others)}, ensure_ascii=False, indent=1))
