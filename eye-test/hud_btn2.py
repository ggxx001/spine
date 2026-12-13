# -*- coding: utf-8 -*-
"""嘎嘎大鱼手眼总开关 v2：可拖动、可点击、右键菜单、Ctrl+Alt+G 快捷键。
状态写 perm.json，gaga-eyes.py 每次动手前读。"""
import ctypes, ctypes.wintypes as wt, json, os
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
PERM = os.path.join(HERE, 'perm.json')
TRANSPARENT = '#010203'
COLORKEY = 0x00030201
W, H = 268, 60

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

def render(on, hot=False):
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    glow = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([4, 4, W-5, H-5], radius=28,
                                           fill=(79, 195, 247, 70) if on else (90, 100, 120, 40))
    glow = glow.filter(ImageFilter.GaussianBlur(7))
    img = Image.alpha_composite(img, glow)
    body = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(body)
    top = (30, 74, 112) if on else (36, 40, 50)
    bot = (16, 40, 66) if on else (22, 25, 32)
    if hot:
        top = tuple(min(255, c + 18) for c in top); bot = tuple(min(255, c + 18) for c in bot)
    for y in range(H):
        t = y / H
        d.line([(12, y), (W-12, y)], fill=(int(top[0]*(1-t)+bot[0]*t), int(top[1]*(1-t)+bot[1]*t), int(top[2]*(1-t)+bot[2]*t), 255))
    mask = Image.new('L', (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([12, 8, W-12, H-8], radius=22, fill=255)
    body.putalpha(mask)
    img = Image.alpha_composite(img, body)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([12, 8, W-12, H-8], radius=22,
                        outline=(79, 195, 247, 255) if on else (96, 106, 126, 255), width=2)
    # 状态点
    d.ellipse([28, H//2-7, 42, H//2+7], fill=(88, 214, 141) if on else (120, 126, 140))
    f = ImageFont.truetype(r'C:\Windows\Fonts\msyhbd.ttc', 20)
    label = '允许操作 · Ctrl+Alt+G' if on else '已停 · 点我开'
    col = (234, 246, 255) if on else (176, 186, 200)
    d.text((54, H//2 - 13), label, font=f, fill=col)
    return img

root = tk.Tk()
root.overrideredirect(True)
root.attributes('-topmost', True)
root.attributes('-transparentcolor', TRANSPARENT)
root.configure(bg=TRANSPARENT)
SW, SH = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
root.geometry('%dx%d+%d+%d' % (W, H, SW - W - 28, SH - H - 64))
cv = tk.Canvas(root, width=W, height=H, bg=TRANSPARENT, highlightthickness=0, bd=0)
cv.pack()
img_id = cv.create_image(0, 0, anchor='nw')
hwnd = u.GetParent(cv.winfo_id())
GWL_EXSTYLE = -20
u.SetWindowLongW(hwnd, GWL_EXSTYLE, u.GetWindowLongW(hwnd, GWL_EXSTYLE) | 0x00080000)
u.SetLayeredWindowAttributes(hwnd, COLORKEY, 0, 1)

state = {"on": bool(load().get("allow", True)), "hover": False}
_drag = {"x": 0, "y": 0, "moved": False}

def redraw():
    im = render(state["on"], state["hover"])
    p = os.path.join(HERE, '_btn.png')
    im.save(p)
    ph = tk.PhotoImage(file=p)
    cv.itemconfigure(img_id, image=ph)
    cv.image = ph
    save({"allow": state["on"]})

def toggle():
    state["on"] = not state["on"]
    redraw()

def on_press(e):
    _drag["x"], _drag["y"] = e.x_root, e.y_root
    _drag["moved"] = False
    root.lift()

def on_drag(e):
    dx, dy = e.x_root - _drag["x"], e.y_root - _drag["y"]
    if abs(dx) > 3 or abs(dy) > 3:
        _drag["moved"] = True
        x, y = root.winfo_x() + dx, root.winfo_y() + dy
        root.geometry('+%d+%d' % (x, y))
        _drag["x"], _drag["y"] = e.x_root, e.y_root

def on_release(e):
    if not _drag["moved"]:
        toggle()

def on_enter(e):
    state["hover"] = True; redraw()

def on_leave(e):
    state["hover"] = False; redraw()

def quit_app():
    root.destroy()

menu = tk.Menu(root, tearoff=0)
menu.add_command(label="停止/恢复操作", command=toggle)
menu.add_command(label="退出按钮", command=quit_app)

def on_right(e):
    menu.tk_popup(e.x_root, e.y_root)

cv.bind('<ButtonPress-1>', on_press)
cv.bind('<B1-Motion>', on_drag)
cv.bind('<ButtonRelease-1>', on_release)
cv.bind('<Enter>', on_enter)
cv.bind('<Leave>', on_leave)
cv.bind('<Button-3>', on_right)

VK = {'ctrl': 0x11, 'alt': 0x12, 'g': 0x47}
def pressed(vk):
    return u.GetAsyncKeyState(vk) & 0x8000
_prev = False
def hotkey_poll():
    global _prev
    now = bool(pressed(VK['ctrl']) and pressed(VK['alt']) and pressed(VK['g']))
    if now and not _prev:
        toggle()
    _prev = now
    root.after(120, hotkey_poll)

redraw()
root.after(300, hotkey_poll)
root.mainloop()
