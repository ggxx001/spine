# -*- coding: utf-8 -*-
"""hud_rec.py —— 录屏提示条（大号）＋ 暂停/停止按钮。
读 C:\gdm\rec_state.json：idle 藏起来；recording 红点脉动＋计时；paused 琥珀色。
右侧两个按钮直接写 C:\gdm\rec_cmd.txt（pause / resume / stop），不用记快捷键。
窗口用 color-key 分层：圆角外和间隙的像素是穿透的，只有条子和按钮能点到。
"""
import ctypes, ctypes.wintypes as wt, json, os, time
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont

GD = r'C:\gdm'
STATE = os.path.join(GD, 'rec_state.json')
POS = os.path.join(GD, 'rec_hud_pos.json')
CMD = os.path.join(GD, 'rec_cmd.txt')
HERE = os.path.dirname(os.path.abspath(__file__))
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
W, H = 452, 68
BTN_PAUSE = (338, 16, 394, 52)
BTN_STOP = (402, 16, 448, 52)
FONT = r'C:\Windows\Fonts\msyhbd.ttc'

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass


def load_state():
    try:
        with open(STATE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def send(cmd):
    try:
        with open(CMD, 'w', encoding='utf-8-sig') as f:
            f.write(cmd)
    except Exception:
        pass


def elapsed(st):
    t0 = st.get('startedAt') or 0
    if not t0:
        return 0
    return max(0, time.time() - t0 - (st.get('pausedMs') or 0) / 1000.0)


def render(mode, secs, pulse):
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if mode == 'paused':
        edge, fill = (250, 200, 90, 235), (40, 33, 15, 232)
        dot = (250, 200, 90, 255)
        title = '已暂停'
    else:
        edge, fill = (255, 96, 96, 235), (42, 14, 16, 232)
        dot = (255, 70, 70, 255)
        title = '录制中'
    # 底条
    d.rounded_rectangle([1, 1, W - 2, H - 2], radius=18, fill=fill, outline=edge, width=2)
    # 圆点
    cx, cy = 32, H // 2
    r = 10 + (2 if pulse and mode != 'paused' else 0)
    d.ellipse([cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6], fill=(dot[0], dot[1], dot[2], 70 if pulse else 40))
    if mode == 'paused':
        d.rectangle([cx - 7, cy - 10, cx - 2, cy + 10], fill=dot)
        d.rectangle([cx + 2, cy - 10, cx + 7, cy + 10], fill=dot)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=dot)
    # 文字
    f1 = ImageFont.truetype(FONT, 23)
    f2 = ImageFont.truetype(FONT, 16)
    mm, ss = int(secs // 60), int(secs % 60)
    d.text((60, 8), '%s %02d:%02d' % (title, mm, ss), font=f1, fill=(245, 248, 252, 255))
    # 两个真按钮：⏸/▶ 暂停继续、⏹ 停止（2026-11-02 她要能点、要能暂停）
    d.text((60, 43), '点按钮暂停 / 停止', font=f2, fill=(226, 214, 214, 205))
    for rect, tint in ((BTN_PAUSE, (245, 245, 250)), (BTN_STOP, (255, 110, 110))):
        bx1, by1, bx2, by2 = rect
        d.rounded_rectangle([bx1, by1, bx2, by2], radius=13,
                            fill=(255, 255, 255, 30), outline=(255, 255, 255, 80), width=1)
        mx, my = (bx1 + bx2) // 2, (by1 + by2) // 2
        if rect == BTN_PAUSE:
            if mode == 'paused':
                d.polygon([(mx - 7, my - 10), (mx + 10, my), (mx - 7, my + 10)], fill=(250, 205, 110, 255))
            else:
                d.rectangle([mx - 8, my - 10, mx - 3, my + 10], fill=tint + (255,))
                d.rectangle([mx + 3, my - 10, mx + 8, my + 10], fill=tint + (255,))
        else:
            d.rounded_rectangle([mx - 8, my - 8, mx + 8, my + 8], radius=3, fill=tint + (255,))
    return img


root = tk.Tk()
root.withdraw()
win = tk.Toplevel(root)
win.overrideredirect(True)
win.attributes('-topmost', True)
win.attributes('-transparentcolor', TRANSPARENT)
win.configure(bg=TRANSPARENT)
cv = tk.Canvas(win, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0)
cv.pack()
hwnd = u.GetParent(cv.winfo_id())
GWL = -20
# 去掉 WS_EX_TRANSPARENT（否则按钮点不到），保留 LAYERED + TOOLWINDOW
u.SetWindowLongW(hwnd, GWL, u.GetWindowLongW(hwnd, GWL) | 0x00080000 | 0x00000080)
u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, 1)
SW, SH = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
try:
    with open(POS, 'r', encoding='utf-8') as f:
        p = json.load(f)
    px, py = int(p.get('x', SW - W - 16)), int(p.get('y', 40))
except Exception:
    px, py = SW - W - 16, 40
win.geometry('%dx%d+%d+%d' % (W, H, px, py))

PKG = os.path.join(HERE, '_hud_rec.png')
st = {'hidden': True, 'key': None, 'mode': 'idle'}


def reassert():
    """色键透明会被 DWM/重新显示冲掉，冲掉时整条变成近黑方块；这里补回去。"""
    try:
        u.SetWindowLongW(hwnd, GWL, u.GetWindowLongW(hwnd, GWL) | 0x00080000 | 0x00000080)
        u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, 1)
    except Exception:
        pass


def set_alpha(a):
    """整窗 alpha：idle 时置 0 让窗口彻底不可见。
    2026-11-18：只靠 withdraw() 在 overrideredirect+layered 窗口上会失效，
    idle 状态仍留一条黑块在屏上。"""
    try:
        u.SetLayeredWindowAttributes(hwnd, COLORKEY, int(a), 1 | 2)
    except Exception:
        pass


def in_rect(x, y, r):
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


STOPFLAG = r'D:\嘎嘎大鱼\工具\rec.stop'


def on_click(e):
    # 暂停按钮 = 暂停/继续；其它地方一点 = 停止（省得她瞄准）
    if in_rect(e.x, e.y, BTN_PAUSE):
        send('pause' if st['mode'] == 'recording' else 'resume')
        return
    send('stop')
    try:
        with open(STOPFLAG, 'w') as f:
            f.write('1')
    except Exception:
        pass
    try:
        with open(STATE, 'w', encoding='utf-8') as f:
            json.dump({'state': 'idle', 'startedAt': 0, 'pausedMs': 0}, f)
    except Exception:
        pass


def on_move(e):
    cv.configure(cursor='hand2')


cv.bind('<Button-1>', on_click)
cv.bind('<Motion>', on_move)


def tick():
    s = load_state()
    mode = s.get('state') or 'idle'
    st['mode'] = mode
    if mode == 'idle':
        if not st['hidden']:
            win.withdraw()
            st['hidden'] = True
            st['key'] = None
        set_alpha(0)
        root.after(300, tick)
        return
    secs = elapsed(s)
    pulse = int(time.time() * 2) % 2 == 1
    key = (mode, int(secs), pulse)
    if key != st['key']:
        render(mode, secs, pulse).save(PKG)
        ph = tk.PhotoImage(file=PKG)
        cv.delete('all')
        cv.create_image(0, 0, anchor='nw', image=ph)
        cv.image = ph
        st['key'] = key
    if st['hidden']:
        set_alpha(255)
        win.deiconify()
        st['hidden'] = False
        reassert()
    # 每约 2 秒补一次色键，防止变成黑块
    st['n'] = st.get('n', 0) + 1
    if st['n'] % 10 == 0:
        reassert()
    root.after(200, tick)


root.after(150, tick)
root.mainloop()