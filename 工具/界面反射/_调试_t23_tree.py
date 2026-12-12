# -*- coding: utf-8 -*-
"""调试：T23靶 的窗口树到底长什么样（pid/class/rect/root），为什么采样点全判 foreign。"""
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32
HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "_测试_t23_靶.py")
TOG = os.path.join(HERE, "_tmp", "t23_toggle.txt")


def cls_of(h):
    b = ctypes.create_unicode_buffer(200)
    u.GetClassNameW(ctypes.c_void_p(int(h)), b, 200)
    return b.value


def title_of(h):
    b = ctypes.create_unicode_buffer(300)
    u.GetWindowTextW(ctypes.c_void_p(int(h)), b, 300)
    return b.value


def pid_of(h):
    p = wintypes.DWORD()
    u.GetWindowThreadProcessId(ctypes.c_void_p(int(h)), ctypes.byref(p))
    return int(p.value)


def rect_of(h):
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(int(h)), ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def walk(h, depth=0, out=None):
    out = out if out is not None else []
    out.append({"depth": depth, "hwnd": int(h), "cls": cls_of(h), "title": title_of(h)[:40],
                "pid": pid_of(h), "rect": rect_of(h), "vis": bool(u.IsWindowVisible(h)),
                "root": int(u.GetAncestor(ctypes.c_void_p(int(h)), 2) or 0),
                "parent": int(u.GetAncestor(ctypes.c_void_p(int(h)), 1) or 0)})
    if depth >= 3:
        return out
    c = u.GetWindow(ctypes.c_void_p(int(h)), 5)
    n = 0
    while c and n < 20:
        walk(c, depth + 1, out)
        c = u.GetWindow(ctypes.c_void_p(int(c)), 2)
        n += 1
    return out


def main():
    io = open(TOG, "w", encoding="utf-8")
    io.write("0")
    io.close()
    pr = subprocess.Popen([sys.executable, "-X", "utf8", TARGET],
                          creationflags=0x00000008,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2.0)
    hit = []

    def _cb(h, _l):
        if title_of(h) == "T23靶":
            hit.append(int(h))
        return True

    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows(P(_cb), 0)
    res = {"fixture_pid": pr.pid, "hits": hit,
           "trees": [walk(h) for h in hit]}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    pr.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
