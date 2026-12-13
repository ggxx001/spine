# -*- coding: utf-8 -*-
"""嘎嘎大鱼「正在操作」提示 v6（PIL 画的，圆角+渐变+柔光）
由 gaga-eyes 动手时拉起，停手 3 秒自退；牌子上 ✕ 可关。"""
import ctypes, ctypes.wintypes as wt, os, time
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
BEAT = os.path.join(HERE, 'hud_beat.txt')
HUD_TXT = os.path.join(HERE, 'hud.txt')
DEFAULT = '嘎嘎大鱼 · 正在操作屏幕'
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
QUIT_AFTER = 3.0
FONT = r'C:\Windows\Fonts\msyhbd.ttc'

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

def render_badge(text):
    f = ImageFont.truetype(FONT, 24)
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    tb = tmp.textbbox((0, 0), text, font=f)
    tw = tb[2] - tb[0]
    W, H, pad = tw + 210, 78, 10
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    # 柔光
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([pad, pad, W-pad, H-pad], radius=28, fill=(79, 195, 247, 80))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(9)))
    # 渐变主体
    body = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    for y in range(H):
        t = y / H
        bd.line([(pad+2, y), (W-pad-2, y)],
                fill=(int(18+8*t), int(32+14*t), int(50+20*t), 250))
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad+2, pad+2, W-pad-2, H-pad-2], radius=26, fill=255)
    body.putalpha(mask)
    img = Image.alpha_composite(img, body)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([pad+2, pad+2, W-pad-2, H-pad-2], radius=26, outline=(120, 220, 255, 235), width=2)
    # 小鱼
    cx, cy = pad + 44, H // 2
    d.ellipse([cx-14, cy-9, cx+10, cy+9], fill=(120, 220, 255, 255))
    d.polygon([(cx+8, cy), (cx+21, cy-9), (cx+21, cy+9)], fill=(120, 220, 255, 255))
    d.ellipse([cx-6, cy-4, cx-2, cy], fill=(8, 18, 30, 255))
    # 文字
    d.text((pad + 90, (H - (tb[3]-tb[1]))//2 - tb[1]), text, font=f, fill=(235, 247, 255, 255))
    # ✕
    bx = W - pad - 46
    d.rounded_rectangle([bx, 20, bx+32, H-20], radius=10, outline=(60, 100, 130, 220), width=1)
    fx = ImageFont.truetype(FONT, 19)
    xb = d.textbbox((0, 0), '✕', font=fx)
    d.text((bx + (32-(xb[2]-xb[0]))//2, (H-(xb[3]-xb[1]))//2 - xb[1]), '✕', font=fx, fill=(150, 195, 230, 255))
    return img, W, H

def render_ring(size=120):
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    glow = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([14, 14, size-14, size-14], outline=(120, 220, 255, 210), width=7)
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(img)
    d.ellipse([14, 14, size-14, size-14], outline=(160, 235, 255, 250), width=3)
    d.ellipse([size//2-4, size//2-4, size//2+4, size//2+4], fill=(255, 255, 255, 245))
    return img

root = tk.Tk(); root.withdraw()
badge_img, BW, BH = render_badge(status_text())
ring_img = render_ring()
bp = os.path.join(HERE, '_hud_badge.png'); rp = os.path.join(HERE, '_hud_ring.png')
badge_img.save(bp); ring_img.save(rp)

badge = tk.Toplevel(root)
badge.overrideredirect(True); badge.attributes('-topmost', True)
badge.attributes('-transparentcolor', TRANSPARENT); badge.configure(bg=TRANSPARENT)
cvb = tk.Canvas(badge, width=BW, height=BH, bg=TRANSPARENT, highlightthickness=0, bd=0); cvb.pack()
pb = tk.PhotoImage(file=bp); cvb.create_image(0, 0, anchor='nw', image=pb); cvb.image = pb
SW = u.GetSystemMetrics(0)
badge.geometry('%dx%d+%d+%d' % (BW, BH, SW//2 - BW//2, 18))
hb = u.GetParent(cvb.winfo_id())
GWL = -20
u.SetWindowLongW(hb, GWL, u.GetWindowLongW(hb, GWL) | 0x00080000 | 0x00000080)
u.SetLayeredWindowAttributes(hb, COLORKEY, 0, 1)

RS = 120
ring = tk.Toplevel(root)
ring.overrideredirect(True); ring.attributes('-topmost', True)
ring.attributes('-transparentcolor', TRANSPARENT); ring.configure(bg=TRANSPARENT)
cvr = tk.Canvas(ring, width=RS, height=RS, bg=TRANSPARENT, highlightthickness=0, bd=0); cvr.pack()
pr = tk.PhotoImage(file=rp); cvr.create_image(0, 0, anchor='nw', image=pr); cvr.image = pr
ring.geometry('%dx%d+0+0' % (RS, RS))
hr = u.GetParent(cvr.winfo_id())
u.SetWindowLongW(hr, GWL, u.GetWindowLongW(hr, GWL) | 0x00080000 | 0x00000020 | 0x00000080)
u.SetLayeredWindowAttributes(hr, COLORKEY, 0, 1)

def close(_e=None):
    try: root.destroy()
    except Exception: pass

last_fresh = time.time()
last = status_text()

def tick():
    global last_fresh, last, pb
    if beat_age() < 2.0:
        last_fresh = time.time()
    if time.time() - last_fresh > QUIT_AFTER:
        close(); return
    x, y = cursor()
    ring.geometry('%dx%d+%d+%d' % (RS, RS, x - RS//2, y - RS//2))
    t = status_text()
    if t != last:
        last = t
        try:
            im, w, h = render_badge(t)
            im.save(bp)
            pb = tk.PhotoImage(file=bp)
            cvb.delete('all'); cvb.create_image(0, 0, anchor='nw', image=pb); cvb.image = pb
        except Exception:
            pass
    root.after(40, tick)

root.after(120, tick)
root.mainloop()
