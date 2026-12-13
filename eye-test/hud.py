# -*- coding: utf-8 -*-
"""嘎嘎大鱼的「我正在操作」提示：全屏透明、鼠标穿透、跟随光标画一个圈。
用法: python hud.py        状态文字从 hud.txt 读（没有就用默认）。
关掉: 直接结束这个进程。"""
import ctypes, ctypes.wintypes as wt, os, time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

SW, SH = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
TRANSPARENT = '#010203'

root = tk.Tk()
root.overrideredirect(True)
root.attributes('-topmost', True)
root.attributes('-transparentcolor', TRANSPARENT)
root.geometry('%dx%d+0+0' % (SW, SH))
root.configure(bg=TRANSPARENT)

cv = tk.Canvas(root, width=SW, height=SH, bg=TRANSPARENT, highlightthickness=0, bd=0)
cv.pack()

# 鼠标穿透
hwnd = ctypes.windll.user32.GetParent(cv.winfo_id())
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
u.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW)

class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

def cursor():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y

def status_text():
    try:
        with open(HUD_TXT, encoding='utf-8') as f:
            t = f.read().strip()
        return t or DEFAULT
    except Exception:
        return DEFAULT

ring = cv.create_oval(0, 0, 0, 0, outline='#4fc3f7', width=3)
dot = cv.create_oval(0, 0, 0, 0, outline='#ffffff', width=2)
badge_bg = cv.create_rectangle(0, 0, 0, 0, fill='#0b0e14', outline='#4fc3f7', width=1)
badge_tx = cv.create_text(0, 0, text=DEFAULT, fill='#e8f4ff', font=('Microsoft YaHei UI', 15))

last_text = None
phase = 0

def tick():
    global last_text, phase
    x, y = cursor()
    r = 26 + int(4 * abs((phase % 40) - 20) / 20.0)
    cv.coords(ring, x - r, y - r, x + r, y + r)
    cv.coords(dot, x - 2, y - 2, x + 2, y + 2)
    t = status_text()
    if t != last_text:
        last_text = t
        cv.itemconfigure(badge_tx, text=t)
        b = cv.bbox(badge_tx)
        if b:
            pad = 14
            cv.coords(badge_bg, b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad)
    # 牌子固定在顶部中间
    b = cv.bbox(badge_bg)
    if b:
        w = b[2] - b[0]; h = b[3] - b[1]
        cx = SW // 2 - w // 2; cy = 18
        cv.coords(badge_bg, cx, cy, cx + w, cy + h)
        cv.coords(badge_tx, cx + w // 2, cy + h // 2)
    phase += 1
    root.after(30, tick)

root.after(50, tick)
root.mainloop()
