# -*- coding: utf-8 -*-
"""t15 测试用浮层：一块会变色的方块，可选 WS_EX_TRANSPARENT（点得穿）。

用法：python _浮层_t15.py <x> <y> <w> <h> [transparent]
透明那种是给「WindowFromPoint 看不见的分层窗」场景用的——它视觉上压在上面，
但鼠标点得穿过去。
"""
import ctypes
import sys
import ctypes
import tkinter as tk

# t15 踩坑：不声明 DPI awareness 时 tk 的 x/y 是虚拟坐标，150% 缩放下会跑到别处，
# 于是「浮层盖住落点」这件事根本没发生（实测 trusted 一直 true）。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

ctypes.windll.shcore.SetProcessDpiAwareness(2)

x, y, w, h = [int(v) for v in sys.argv[1:5]]
transparent = len(sys.argv) > 5 and sys.argv[5] == "transparent"

root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.geometry("%dx%d+%d+%d" % (w, h, x, y))
cv = tk.Canvas(root, highlightthickness=0, bg="#ff00ff")
cv.pack(fill="both", expand=True)
COLS = ["#ff00ff", "#00ff88", "#00aaff", "#ffcc00"]
i = [0]


def step():
    i[0] += 1
    cv.configure(bg=COLS[i[0] % 4])
    root.after(60, step)


step()

if transparent:
    root.update_idletasks()
    u = ctypes.windll.user32
    hwnd = u.GetParent(root.winfo_id())
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x20, 0x80000
    cur = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, cur | WS_EX_TRANSPARENT | WS_EX_LAYERED)
    print("transparent", hwnd, hex(u.GetWindowLongW(hwnd, GWL_EXSTYLE)), flush=True)

root.mainloop()
