# -*- coding: utf-8 -*-
"""按键/鼠标显示：左下角一排小胶囊，显示最近按下的键（含鼠标左右键）。
只在 C:\gdm\rec_on.flag 存在时显示（录制中）。"""
import ctypes, os, time
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
FLAG = r'C:\gdm\rec_on.flag'
BEAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hud_beat.txt')

def acting():
    """录屏中，或者我正在动手（心跳新鲜），都在屏幕下方显示按键。"""
    if os.path.exists(FLAG):
        return True
    try:
        return (time.time() - float(open(BEAT).read().strip())) < 2.0
    except Exception:
        return False
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
W, H = 700, 96

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

KEYS = [
    (0x11, 'Ctrl'), (0x12, 'Alt'), (0x10, 'Shift'), (0x5B, 'Win'),
    (0x0D, 'Enter'), (0x1B, 'Esc'), (0x20, 'Space'), (0x09, 'Tab'), (0x08, 'Back'),
    (0x25, '←'), (0x26, '↑'), (0x27, '→'), (0x28, '↓'),
] + [(0x41 + i, chr(0x41 + i)) for i in range(26)] + [(0x30 + i, str(i)) for i in range(10)]
MOUSE = [(0x01, '左键'), (0x02, '右键'), (0x04, '中键')]

prev = {}
order = []          # [(name, ts)]
FONT = ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc', 17)

def chips():
    now = time.time()
    order[:] = [(n, t) for n, t in order if now - t < 3.2]
    items = [n for n, t in order][-7:]
    if not items:
        return None
    pad, gap = 12, 8
    widths = []
    tmp = ImageDraw.Draw(Image.new('RGBA', (10, 10)))
    for it in items:
        b = tmp.textbbox((0, 0), it, font=FONT)
        widths.append(b[2] - b[0] + pad * 2)
    total = sum(widths) + gap * (len(items) - 1)
    img = Image.new('RGBA', (total + 8, 46), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = 4
    for it, w in zip(items, widths):
        d.rounded_rectangle([x, 4, x + w, 42], radius=19, fill=(10, 18, 30, 235), outline=(79, 195, 247, 220), width=2)
        b = tmp.textbbox((0, 0), it, font=FONT)
        d.text((x + (w - (b[2] - b[0])) // 2, 12), it, font=FONT, fill=(232, 245, 255, 255))
        x += w + gap
    return img

root = tk.Tk(); root.withdraw()
win = tk.Toplevel(root)
win.overrideredirect(True); win.attributes('-topmost', True)
win.attributes('-transparentcolor', TRANSPARENT)
win.configure(bg=TRANSPARENT)
cv = tk.Canvas(win, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0); cv.pack()
SW, SH = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
win.geometry('%dx%d+%d+%d' % (W, H, 40, SH - H - 90))
hwnd = u.GetParent(cv.winfo_id())
GWL = -20
u.SetWindowLongW(hwnd, GWL, u.GetWindowLongW(hwnd, GWL) | 0x00080000 | 0x00000020 | 0x00000080)
u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, 1)
img_id = cv.create_image(0, 0, anchor='nw')

def poll():
    now = time.time()
    for vk, name in KEYS + MOUSE:
        down = bool(u.GetAsyncKeyState(vk) & 0x8000)
        if down and not prev.get(vk):
            order.append((name, now))
        prev[vk] = down
    if not acting():
        cv.delete('all'); cv.image = None
    else:
        im = chips()
        if im is not None:
            os.makedirs(r'C:\gdm', exist_ok=True)
            p = r'C:\gdm\_keys.png'
            im.save(p)
            ph = tk.PhotoImage(file=p)
            cv.delete('all'); cv.create_image(0, 0, anchor='nw', image=ph); cv.image = ph
        else:
            cv.delete('all'); cv.image = None
    root.after(30, poll)

poll()
root.mainloop()