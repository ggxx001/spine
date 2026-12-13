# -*- coding: utf-8 -*-
"""嘎嘎大鱼的「我正在操作」提示 v2：两个小窗（光标圈 + 顶部牌子），全屏双击穿透。
关掉：结束进程。状态文字：同目录 hud.txt"""
import ctypes, ctypes.wintypes as wt, os
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'
TRANSPARENT = '#010203'

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080

class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

def cursor():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y

LWA_COLORKEY = 0x1
COLORKEY = 0x00030201  # #010203 的 COLORREF(BGR)

def clickthrough(widget):
    """鼠标穿透 + 用 SetLayeredWindowAttributes 真正打开色键透明。
    tk 的 -transparentcolor 会被后来的 SetWindowLongW 冲掉，所以这里显式再设一次。"""
    hwnd = u.GetParent(widget.winfo_id())
    s = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, s | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW)
    u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, LWA_COLORKEY)
    return hwnd

def status_text():
    try:
        with open(HUD_TXT, encoding='utf-8') as f:
            return f.read().strip() or DEFAULT
    except Exception:
        return DEFAULT

SIZE = 96
root = tk.Tk()
root.withdraw()

ring = tk.Toplevel(root)
ring.overrideredirect(True)
ring.attributes('-topmost', True)
ring.attributes('-transparentcolor', TRANSPARENT)
ring.geometry('%dx%d+0+0' % (SIZE, SIZE))
ring.configure(bg=TRANSPARENT)
c1 = tk.Canvas(ring, width=SIZE, height=SIZE, bg=TRANSPARENT, highlightthickness=0, bd=0)
c1.pack()
oval = c1.create_oval(10, 10, SIZE - 10, SIZE - 10, outline='#4fc3f7', width=4)
oval2 = c1.create_oval(SIZE//2-3, SIZE//2-3, SIZE//2+3, SIZE//2+3, outline='#ffffff', width=2)
ring.update_idletasks(); clickthrough(c1)

badge = tk.Toplevel(root)
badge.overrideredirect(True)
badge.attributes('-topmost', True)
badge.attributes('-transparentcolor', TRANSPARENT)
badge.configure(bg=TRANSPARENT)
c2 = tk.Canvas(badge, width=520, height=64, bg=TRANSPARENT, highlightthickness=0, bd=0)
c2.pack()
bx0 = c2.create_rectangle(3, 3, 517, 61, fill='#0b0e14', outline='#4fc3f7', width=2)
bt = c2.create_text(260, 32, text=DEFAULT, fill='#e8f4ff', font=('Microsoft YaHei UI', 16))
badge.update_idletasks(); clickthrough(c2)
SW = u.GetSystemMetrics(0)
badge.geometry('520x64+%d+18' % (SW // 2 - 260))

last = None
phase = 0

def tick():
    global last, phase
    x, y = cursor()
    ring.geometry('%dx%d+%d+%d' % (SIZE, SIZE, x - SIZE // 2, y - SIZE // 2))
    phase += 1
    r = 30 + int(6 * abs((phase % 40) - 20) / 20.0)
    c1.coords(oval, SIZE//2 - r, SIZE//2 - r, SIZE//2 + r, SIZE//2 + r)
    t = status_text()
    if t != last:
        last = t
        c2.itemconfigure(bt, text=t)
    root.after(33, tick)

root.after(50, tick)
root.mainloop()