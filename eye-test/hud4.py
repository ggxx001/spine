# -*- coding: utf-8 -*-
"""嘎嘎大鱼「正在操作」提示 v4
只在真的动手时由 gaga-eyes.py 拉起；停手 3 秒自己退出。
牌子右上角 ✕ 可手动关。"""
import ctypes, ctypes.wintypes as wt, os, time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
BEAT = os.path.join(HERE, 'hud_beat.txt')
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'
TRANSPARENT = '#010203'
QUIT_AFTER = 3.0

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x00080000, 0x00000020, 0x00000080
LWA_COLORKEY = 0x1
COLORKEY = 0x00030201

class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

def cursor():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y

def passthrough(widget):
    hwnd = u.GetParent(widget.winfo_id())
    s = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, s | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW)
    u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, LWA_COLORKEY)

def status_text():
    try:
        return open(HUD_TXT, encoding='utf-8').read().strip() or DEFAULT
    except Exception:
        return DEFAULT

def beat_age():
    try:
        return time.time() - float(open(BEAT).read().strip())
    except Exception:
        return 999.0

SIZE = 96
root = tk.Tk(); root.withdraw()

ring = tk.Toplevel(root)
ring.overrideredirect(True); ring.attributes('-topmost', True)
ring.attributes('-transparentcolor', TRANSPARENT)
ring.geometry('%dx%d+0+0' % (SIZE, SIZE)); ring.configure(bg=TRANSPARENT)
c1 = tk.Canvas(ring, width=SIZE, height=SIZE, bg=TRANSPARENT, highlightthickness=0, bd=0); c1.pack()
oval = c1.create_oval(10, 10, SIZE-10, SIZE-10, outline='#4fc3f7', width=4)
ring.update_idletasks(); passthrough(c1)

badge = tk.Toplevel(root)
badge.overrideredirect(True); badge.attributes('-topmost', True)
badge.attributes('-transparentcolor', TRANSPARENT)
badge.configure(bg=TRANSPARENT)
W, H = 560, 62
c2 = tk.Canvas(badge, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0); c2.pack()
c2.create_rectangle(2, 2, W-2, H-2, fill='#0b0e14', outline='#4fc3f7', width=2)
bt = c2.create_text(20, H//2, text=status_text(), anchor='w', fill='#e8f4ff', font=('Microsoft YaHei UI', 15))
SW = u.GetSystemMetrics(0)
badge.geometry('%dx%d+%d+%d' % (W, H, SW//2 - W//2, 18))
c2.create_rectangle(W-62, 6, W-12, H-6, outline='#25415a', width=1, tags='closebox')
c2.create_text(W-37, H//2, text='✕', fill='#8fb6d9', font=('Microsoft YaHei UI', 14), tags='closebox')

def close_all(_e=None):
    try: root.destroy()
    except Exception: pass

c2.tag_bind('closebox', '<Button-1>', close_all)
# 牌子可点（✕ 要能按到），光圈保持穿透
badge.update_idletasks()

last = None
phase = 0
last_fresh = time.time()

def tick():
    global last, phase, last_fresh
    age = beat_age()
    if age < 2.0:
        last_fresh = time.time()
    if time.time() - last_fresh > QUIT_AFTER:
        close_all(); return
    x, y = cursor()
    ring.geometry('%dx%d+%d+%d' % (SIZE, SIZE, x - SIZE//2, y - SIZE//2))
    phase += 1
    r = 30 + int(6 * abs((phase % 40) - 20) / 20.0)
    c1.coords(oval, SIZE//2-r, SIZE//2-r, SIZE//2+r, SIZE//2+r)
    t = status_text()
    if t != last:
        last = t; c2.itemconfigure(bt, text=t)
    root.after(40, tick)

root.after(150, tick)
root.mainloop()
