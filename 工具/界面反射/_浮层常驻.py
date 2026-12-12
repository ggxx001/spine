# -*- coding: utf-8 -*-
"""常驻浮层：压住给定矩形的一角、自己在动，用来制造「别人的像素在变」的现场。

用法：python -X utf8 _浮层常驻.py <x> <y> [w] [h]
按 Ctrl+C 或 kill 掉进程结束。
"""
import ctypes
import sys

# 必须 DPI aware：否则 tk 的 240x130@786,456 会被系统缩小成物理 360x195@1179,684，
# 浮层就跑到别的地方去了（实测 2026-12-02）。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import threading
import time
import tkinter as tk

x = int(sys.argv[1]) if len(sys.argv) > 1 else 300
y = int(sys.argv[2]) if len(sys.argv) > 2 else 300
w = int(sys.argv[3]) if len(sys.argv) > 3 else 240
h = int(sys.argv[4]) if len(sys.argv) > 4 else 130

root = tk.Tk()
root.overrideredirect(True)
root.geometry("%dx%d+%d+%d" % (w, h, x, y))
root.attributes("-topmost", True)
lab = tk.Label(root, text="0", bg="#8ad", fg="#000", font=("Consolas", 34))
lab.pack(expand=True, fill="both")
n = [0]


def tick():
    n[0] += 1
    lab.config(text=str(n[0] % 9999))
    root.after(80, tick)


def watchdog():
    """每 150ms 重新压一次 TOPMOST：目标窗自己也可能是 topmost，谁后置谁在上，
    不重压的话点一下目标窗浮层就被盖住了（实测 2026-12-02）。"""
    hwnd = root.winfo_id()
    top = ctypes.windll.user32.GetAncestor(ctypes.c_void_p(hwnd), 2)  # GA_ROOT
    while True:
        ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(top or hwnd)), -1, 0, 0, 0, 0,
                                          0x0002 | 0x0001 | 0x0010)  # NOMOVE|NOSIZE|NOACTIVATE
        time.sleep(0.15)

tick()
threading.Thread(target=watchdog, daemon=True).start()
print("overlay at %d,%d %dx%d" % (x, y, w, h), flush=True)
root.mainloop()
