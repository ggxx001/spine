# -*- coding: utf-8 -*-
"""嘎嘎大鱼的「我正在操作」提示 v3
· 只在我真的动鼠标/点/打字时出现（gaga-eyes.py 每次动作写 hud_beat.txt）
· 停手 1.5 秒自动消失，停手 12 秒自己退出（不留后台）
· 牌子右上角有 ✕，点一下就整个关掉
"""
import ctypes, ctypes.wintypes as wt, os, time
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
BEAT = os.path.join(HERE, 'hud_beat.txt')
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'
TRANSPARENT = '#010203'
VISIBLE_AFTER = 1.5   # 心跳多新算「在操作」
QUIT_AFTER = 12.0     # 多久没动就退出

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
        with open(HUD_TXT, encoding='utf-8') as f:
            return f.read().strip() or DEFAULT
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
c1.create_oval(SIZE//2-3, SIZE//2-3, SIZE//2+3, SIZE//2+3, outline='#ffffff', width=2)
ring.update_idletasks(); passthrough(c1)

badge = tk.Toplevel(root)
badge.overrideredirect(True); badge.attributes('-topmost', True)
badge.attributes('-transparentcolor', TRANSPARENT)
badge.configure(bg=TRANSPARENT)
W, H = 560, 62
c2 = tk.Canvas(badge, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0); c2.pack()
c2.create_rectangle(2, 2, W-2, H-2, fill='#0b0e14', outline='#4fc3f7', width=2)
bt = c2.create_text(20, H//2, text=DEFAULT, anchor='w', fill='#e8f4ff', font=('Microsoft YaHei UI', 15))
SW = u.GetSystemMetrics(0)
badge.geometry('%dx%d+%d+%d' % (W, H, SW//2 - W//2, 18))

def close_all(_e=None):
    try: root.destroy()
    except Exception: pass

c3 = c2.create_text(W-46, H//2, text='✕', fill='#8fb6d9', font=('Microsoft YaHei UI', 15), tags='close')
c2.create_rectangle(W-62, 8, W-14, H-8, outline='#25415a', width=1, tags='closebox')
c2.tag_bind('close', '<Button-1>', close_all)
c2.tag_bind('closebox', '<Button-1>', close_all)
badge.deiconify()

last = None
phase = 0
shown = True
last_fresh = time.time()

OFF = -6000

def hide():
    """不 withdraw（会让色键透明失效、变成黑块），改成挪出屏幕。"""
    global shown
    if shown:
        ring.geometry('%dx%d+%d+%d' % (SIZE, SIZE, OFF, OFF))
        badge.geometry('%dx%d+%d+%d' % (W, H, OFF, OFF))
        shown = False

def show():
    global shown
    if not shown:
        badge.geometry('%dx%d+%d+%d' % (W, H, SW // 2 - W // 2, 18))
        ring.geometry('%dx%d+%d+%d' % (SIZE, SIZE, OFF, OFF))
        badge.lift(); ring.lift()
        badge.attributes('-topmost', True); ring.attributes('-topmost', True)
        root.update_idletasks()
        shown = True

def tick():
    global last, phase
    age = beat_age()
    if age < VISIBLE_AFTER:
        last_fresh = time.time()
    if time.time() - last_fresh > QUIT_AFTER:
        close_all(); return
    if age > VISIBLE_AFTER:
        hide()
    else:
        show()
        x, y = cursor()
        ring.geometry('%dx%d+%d+%d' % (SIZE, SIZE, x - SIZE//2, y - SIZE//2))
        phase += 1
        r = 30 + int(6 * abs((phase % 40) - 20) / 20.0)
        c1.coords(oval, SIZE//2-r, SIZE//2-r, SIZE//2+r, SIZE//2+r)
        t = status_text()
        if t != last:
            last = t; c2.itemconfigure(bt, text=t)
    root.after(40, tick)

root.after(200, tick)
root.mainloop()