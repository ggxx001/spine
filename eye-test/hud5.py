# -*- coding: utf-8 -*-
"""嘎嘎大鱼「正在操作」提示 v5（好看版）
由 gaga-eyes.py 在动手时拉起，停手 3 秒自己退出。牌子上 ✕ 可手动关。"""
import ctypes, ctypes.wintypes as wt, os, time, json
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
BEAT = os.path.join(HERE, 'hud_beat.txt')
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
QUIT_AFTER = 3.0

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

def cursor():
    p = POINT(); u.GetCursorPos(ctypes.byref(p)); return p.x, p.y

def beat_age():
    try:
        return time.time() - float(open(BEAT).read().strip())
    except Exception:
        return 999.0

def status_text():
    try:
        return open(HUD_TXT, encoding='utf-8').read().strip() or DEFAULT
    except Exception:
        return DEFAULT

FONT = r'C:\Windows\Fonts\msyhbd.ttc'

def render_badge(text):
    f = ImageFont.truetype(FONT, 24)
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    tb = tmp.textbbox((0, 0), text, font=f)
    tw, th = tb[2]-tb[0], tb[3]-tb[1]
    W = 96 + tw + 56
    H = 74
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # 外发光
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([4, 4, W-5, H-5], radius=H//2, fill=(79, 195, 247, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(8))
    img = Image.alpha_composite(img, glow)
    # 主体渐变
    body = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    for y in range(H):
        t = y / H
        c = (int(16+10*t), int(28+16*t), int(44+22*t), 255)
        bd.line([(10, y), (W-10, y)], fill=c)
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([10, 6, W-10, H-6], radius=(H-12)//2, fill=255)
    body.putalpha(mask)
    img = Image.alpha_composite(img, body)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([10, 6, W-10, H-6], radius=(H-12)//2, outline=(79, 195, 247, 220), width=2)
    img = Image.alpha_composite(img, glow.point(lambda v: v))
    d = ImageDraw.Draw(img)
    # 小鱼图标
    cx, cy = 46, H//2
    d.ellipse([cx-13, cy-9, cx+9, cy+9], fill=(79, 195, 247, 255))
    d.polygon([(cx+6, cy), (cx+18, cy-9), (cx+18, cy+9)], fill=(79, 195, 247, 255))
    d.ellipse([cx-6, cy-4, cx-3, cy-1], fill=(10, 20, 32, 255))
    # 文本
    d.text((84 - tb[0], (H - th)//2 - tb[1]), text, font=f, fill=(230, 245, 255, 255))
    # ✕
    d.rounded_rectangle([W-56, 16, W-18, H-16], radius=10, outline=(37, 65, 90, 255), width=1)
    fx = ImageFont.truetype(FONT, 20)
    xb = d.textbbox((0, 0), '✕', font=fx)
    d.text((W-37 - (xb[2]-xb[0])//2, (H - (xb[3]-xb[1]))//2 - xb[1]), '✕', font=fx, fill=(140, 180, 215, 255))
    return img, W, H

def render_ring(size=132):
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    glow = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([16, 16, size-16, size-16], outline=(79, 195, 247, 200), width=6)
    glow = glow.filter(ImageFilter.GaussianBlur(6))
    img = Image.alpha_composite(img, glow)
    d = ImageDraw.Draw(img)
    d.ellipse([16, 16, size-16, size-16], outline=(120, 220, 255, 255), width=3)
    d.ellipse([size//2-4, size//2-4, size//2+4, size//2+4], fill=(255, 255, 255, 235))
    return img

root = tk.Tk(); root.withdraw()

badge_img, BW, BH = render_badge(DEFAULT)
badge_img.save(os.path.join(HERE, '_badge.png'))
ring_img = render_ring()
ring_img.save(os.path.join(HERE, '_ring.png'))

badge = tk.Toplevel(root)
badge.overrideredirect(True); badge.attributes('-topmost', True)
badge.attributes('-transparentcolor', TRANSPARENT)
badge.configure(bg=TRANSPARENT)
BW, BH = 470, 70
cvb = tk.Canvas(badge, width=BW, height=BH, bg=TRANSPARENT, highlightthickness=0, bd=0); cvb.pack()
# 外框 + 内芯（两圈做出发光感）
cvb.create_rectangle(8, 8, BW-8, BH-8, outline='#1d3a52', width=6)
cvb.create_rectangle(8, 8, BW-8, BH-8, fill='#0e1b2b', outline='#4fc3f7', width=2)
cvb.create_line(16, BH-9, BW-16, BH-9, fill='#1b4a68', width=2)
# 小鱼图标
cvb.create_oval(28, BH//2-9, 50, BH//2+9, fill='#4fc3f7', outline='')
cvb.create_polygon(49, BH//2, 61, BH//2-9, 61, BH//2+9, fill='#4fc3f7', outline='')
cvb.create_oval(33, BH//2-4, 37, BH//2, fill='#08131f', outline='')
bt = cvb.create_text(76, BH//2, text=DEFAULT, anchor='w', fill='#e8f4ff', font=('Microsoft YaHei UI', 15, 'bold'))
# ✕
cvb.create_rectangle(BW-56, 16, BW-18, BH-16, outline='#25415a', width=1, tags='closebox')
cvb.create_text(BW-37, BH//2, text='✕', fill='#8fb6d9', font=('Microsoft YaHei UI', 13), tags='closebox')
SW = u.GetSystemMetrics(0)
badge.geometry('%dx%d+%d+%d' % (BW, BH, SW//2 - BW//2, 20))

hb = u.GetParent(cvb.winfo_id())
GWL_EXSTYLE = -20
# 顺序很重要：先加 WS_EX_LAYERED，再 SetLayeredWindowAttributes（反过来会被冲掉，窗口就不显示）
u.SetWindowLongW(hb, GWL_EXSTYLE, u.GetWindowLongW(hb, GWL_EXSTYLE) | 0x00080000)
u.SetLayeredWindowAttributes(hb, COLORKEY, 0, 1)

RS = 132
ring = tk.Toplevel(root)
ring.overrideredirect(True); ring.attributes('-topmost', True)
ring.attributes('-transparentcolor', TRANSPARENT)
ring.configure(bg=TRANSPARENT)
cvr = tk.Canvas(ring, width=RS, height=RS, bg=TRANSPARENT, highlightthickness=0, bd=0); cvr.pack()
pr = tk.PhotoImage(file=os.path.join(HERE, '_ring.png'))
cvr.create_image(0, 0, anchor='nw', image=pr); cvr.image = pr
ring.geometry('%dx%d+0+0' % (RS, RS))
hr = u.GetParent(cvr.winfo_id())
u.SetWindowLongW(hr, GWL_EXSTYLE, u.GetWindowLongW(hr, GWL_EXSTYLE) | 0x00080000 | 0x00000020 | 0x00000080)
u.SetLayeredWindowAttributes(hr, COLORKEY, 0, 1)

def close_all(_e=None):
    try: root.destroy()
    except Exception: pass

cvb.tag_bind('closebox', '<Button-1>', close_all)

last_fresh = time.time()
last_text = DEFAULT

_n = 0

def tick():
    global last_fresh, last_text, pb, _n
    _n += 1
    try:
        badge.geometry('%dx%d+%d+%d' % (BW, BH, SW // 2 - BW // 2, 20))
        ring.geometry('%dx%d+%d+%d' % (RS, RS, x - RS // 2, y - RS // 2))
    except Exception:
        pass
    if beat_age() < 2.0:
        last_fresh = time.time()
    if time.time() - last_fresh > QUIT_AFTER:
        close_all(); return
    x, y = cursor()
    ring.geometry('%dx%d+%d+%d' % (RS, RS, x - RS//2, y - RS//2))
    t = status_text()
    if t != last_text:
        last_text = t
        try:
            cvb.itemconfigure(bt, text=t)
        except Exception:
            pass
    root.after(45, tick)

root.after(150, tick)
root.mainloop()