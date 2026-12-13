# -*- coding: utf-8 -*-
"""「允许嘎嘎大鱼操作」按钮：右下角一个小胶囊，点一下允许/停止。
状态写进 perm.json（gaga-eyes.py 每次动手前读它）。右键退出。"""
import ctypes, ctypes.wintypes as wt, json, os
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
PERM = os.path.join(HERE, 'perm.json')
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
W, H = 236, 56

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

def load():
    try:
        return json.load(open(PERM, encoding='utf-8'))
    except Exception:
        return {"allow": True}

def save(d):
    with open(PERM, 'w', encoding='utf-8') as f:
        json.dump(d, f)

def render(on):
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    top = (26, 62, 96) if on else (34, 38, 48)
    bot = (18, 44, 72) if on else (22, 25, 32)
    for y in range(H):
        t = y / H
        d.line([(14, y), (W - 14, y)], fill=(int(top[0]*(1-t)+bot[0]*t), int(top[1]*(1-t)+bot[1]*t), int(top[2]*(1-t)+bot[2]*t), 255))
    d.rounded_rectangle([2, 2, W-3, H-3], radius=26, outline=(79, 195, 247, 255) if on else (90, 100, 120, 255), width=2)
    f = ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc', 20)
    label = '允许我操作' if on else '已停 · 点我开'
    col = (232, 244, 255) if on else (170, 180, 195)
    tw = d.textbbox((0, 0), label, font=f)
    d.ellipse([18, H//2-7, 32, H//2+7], fill=(88, 214, 141) if on else (120, 126, 140))
    d.text((44, (H - (tw[3]-tw[1]))//2 - tw[1]), label, font=f, fill=col)
    return img

root = tk.Tk()
root.overrideredirect(True)
root.attributes('-topmost', True)
root.attributes('-transparentcolor', TRANSPARENT)
root.configure(bg=TRANSPARENT)
SW = u.GetSystemMetrics(0); SH = u.GetSystemMetrics(1)
root.geometry('%dx%d+%d+%d' % (W, H, SW - W - 28, SH - H - 64))
cv = tk.Canvas(root, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0)
cv.pack()

state = {"on": bool(load().get("allow", True))}
img_id = cv.create_image(0, 0, anchor='nw')

hwnd = u.GetParent(cv.winfo_id())
GWL_EXSTYLE = -20
s = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
u.SetWindowLongW(hwnd, GWL_EXSTYLE, s | 0x00080000)
u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, 1)

def redraw():
    im = render(state["on"])
    im.save(os.path.join(HERE, '_btn_tmp.png'))
    ph = tk.PhotoImage(file=os.path.join(HERE, '_btn_tmp.png'))
    cv.itemconfigure(img_id, image=ph)
    cv.image = ph

def toggle(_e=None):
    state["on"] = not state["on"]
    save({"allow": state["on"]})
    redraw()

def quit_app(_e=None):
    root.destroy()

cv.bind('<Button-1>', toggle)
cv.bind('<Button-3>', quit_app)
redraw()
root.mainloop()
