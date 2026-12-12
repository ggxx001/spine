# -*- coding: utf-8 -*-
"""把一个洋红浮层 SetParent 到目标窗口上，压在指定屏幕位置（t17 子窗浮层漏判用）。

用法：python _浮层子窗_t17.py <目标hwnd> <屏幕x> <屏幕y> <宽> <高>
输出第一行 JSON：{"overlay_hwnd":..., "parent":..., "screen":[...], "rect_after":[...]}
进程会一直活着（mainloop），要它消失就按 pid 杀。
"""
import sys, json, ctypes
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
import tkinter as tk

tgt = int(sys.argv[1])
x, y, w, h = [int(v) for v in sys.argv[2:6]]

u = ctypes.windll.user32
WS_CHILD = 0x40000000
GWL_STYLE = -16

root = tk.Tk()
root.overrideredirect(True)
root.geometry("%dx%d+%d+%d" % (w, h, x, y))
root.configure(bg="#FF00FF")
tk.Frame(root, bg="#FF00FF").pack(fill="both", expand=True)
root.update_idletasks()
root.update()

top_hwnd = int(u.GetAncestor(ctypes.c_void_p(root.winfo_id()), 2))
pt = wintypes.POINT(0, 0)
u.ClientToScreen(ctypes.c_void_p(tgt), ctypes.byref(pt))          # 目标客户区原点（屏幕）
style = int(u.GetWindowLongW(ctypes.c_void_p(top_hwnd), GWL_STYLE))
u.SetWindowLongW(ctypes.c_void_p(top_hwnd), GWL_STYLE, style | WS_CHILD)
u.SetParent(ctypes.c_void_p(top_hwnd), ctypes.c_void_p(tgt))
# SetParent 之后坐标变成相对父窗客户区
u.SetWindowPos(ctypes.c_void_p(top_hwnd), None, x - pt.x, y - pt.y, w, h,
               0x0004 | 0x0020)                                    # SWP_NOZORDER | SWP_FRAMECHANGED
root.update()

r = wintypes.RECT()
u.GetWindowRect(ctypes.c_void_p(top_hwnd), ctypes.byref(r))
par = int(u.GetAncestor(ctypes.c_void_p(top_hwnd), 1) or 0)
print(json.dumps({"overlay_hwnd": top_hwnd, "parent": par, "target": tgt,
                  "screen": [x, y, w, h],
                  "rect_after": [r.left, r.top, r.right, r.bottom]},
                 ensure_ascii=False), flush=True)
root.mainloop()
