# -*- coding: utf-8 -*-
"""t21 ③ 调试：看清 B 到底是不是 A 的子窗、rect 覆盖没覆盖、_deepest_at 走到哪断的"""
import ctypes
import json
import sys
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32
WS_CHILD, WS_VISIBLE = 0x40000000, 0x10000000


def rect(h):
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(int(h)), ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def children(h, depth=0, out=None):
    out = out if out is not None else []
    ch = int(u.GetWindow(ctypes.c_void_p(int(h)), 5) or 0)
    while ch:
        buf = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(ctypes.c_void_p(ch), buf, 256)
        out.append({"depth": depth, "hwnd": ch, "cls": buf.value,
                    "visible": bool(u.IsWindowVisible(ctypes.c_void_p(ch))),
                    "rect": rect(ch), "parent": int(u.GetParent(ctypes.c_void_p(ch)) or 0)})
        children(ch, depth + 1, out)
        ch = int(u.GetWindow(ctypes.c_void_p(ch), 2) or 0)
    return out


def main():
    import tkinter as tk
    root = tk.Tk()
    root.title("T21隐藏父窗调试")
    root.geometry("420x260+300+300")
    root.attributes("-topmost", True)
    root.update()
    frame = int(str(root.wm_frame()), 16)
    r = rect(frame)
    print("frame", frame, r, "winfo_id", root.winfo_id())
    cl, ct = r[0] + 40, r[1] + 40
    hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
    u.CreateWindowExW.restype = ctypes.c_void_p
    B = int(u.CreateWindowExW(0, "STATIC", "", WS_CHILD | WS_VISIBLE,
                              0, 0, 200, 140, ctypes.c_void_p(frame), None, hinst, None) or 0)
    C = int(u.CreateWindowExW(0, "STATIC", "", WS_CHILD | WS_VISIBLE,
                              10, 10, 120, 80, ctypes.c_void_p(B), None, hinst, None) or 0)
    root.update()
    print("B", B, rect(B), "parent", int(u.GetParent(ctypes.c_void_p(B)) or 0))
    print("C", C, rect(C), "parent", int(u.GetParent(ctypes.c_void_p(C)) or 0))
    print("children(frame) 预览：")
    for c in children(frame):
        print("  " * c["depth"], c)
    u.ShowWindow(ctypes.c_void_p(B), 0)
    root.update()
    print("隐藏 B 后 children(frame)：")
    for c in children(frame):
        print("  " * c["depth"], {k: c[k] for k in ("depth", "hwnd", "cls", "visible", "rect")})
    px, py = cl + 30, ct + 30
    print("测点", px, py)
    import importlib.util
    from importlib.machinery import SourceFileLoader
    ld = SourceFileLoader("sp_h", r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py")
    sp = importlib.util.module_from_spec(importlib.util.spec_from_loader("sp_h", ld))
    ld.exec_module(sp)
    print("_win_probe(B) =", sp._win_probe(B))
    print("_deepest_at(frame, pt) =", sp._deepest_at(frame, px, py, {}))
    print("_z_windows 里含 frame?", any(w["hwnd"] == frame for w in sp._z_windows()))
    try:
        u.DestroyWindow(ctypes.c_void_p(frame))
    except Exception:
        pass


if __name__ == "__main__":
    main()
