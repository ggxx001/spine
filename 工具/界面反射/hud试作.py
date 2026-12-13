
# -*- coding: utf-8 -*-
"""脊髓 HUD 试作：真按钮上真的画一层，用来判断好不好看（不是示意图）。
用法：python hud试作.py --rect 189,213,73,33 --state ok
"""
import sys, json, ctypes, argparse, tkinter as tk
from ctypes import wintypes

ap = argparse.ArgumentParser()
ap.add_argument("--rect", default="189,213,73,33")
ap.add_argument("--state", default="ok")           # ok | fail
ap.add_argument("--verb", default="click · Button「新会话」")
ap.add_argument("--step", default="4/8")
ap.add_argument("--ms", default="940ms")
ap.add_argument("--secs", type=float, default=9.0)
ap.add_argument("--foot", default="")
a = ap.parse_args()
x, y, w, h = [int(v) for v in a.rect.split(",")]

OK   = {"line": "#16A0D2", "bar": "#16A0D2", "dot": "#16A0D2", "res": "√ 已核对", "rc": "#0E9A56", "foot": "940ms"}
FAIL = {"line": "#E04856", "bar": "#E04856", "dot": "#E04856", "res": "✕ no_effect", "rc": "#D8303E", "foot": "3.0s 后自动重试"}
C = OK if a.state == "ok" else FAIL

u32 = ctypes.windll.user32
SW, SH = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)

root = tk.Tk()
root.overrideredirect(True)
root.geometry(f"{SW}x{SH}+0+0")
root.attributes("-topmost", True)
root.attributes("-alpha", 0.97)
KEY = "#FF00FE"
try: root.attributes("-transparentcolor", KEY)
except Exception: root.configure(bg=KEY)
cv = tk.Canvas(root, bg=KEY, highlightthickness=0, bd=0)
cv.pack(fill="both", expand=True)

def click_through():
    hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
    GWL_EX = -20
    ex = u32.GetWindowLongW(hwnd, GWL_EX)
    u32.SetWindowLongW(hwnd, GWL_EX, ex | 0x80000 | 0x20)   # WS_EX_LAYERED | WS_EX_TRANSPARENT

def rrect(x0, y0, x1, y1, r, **kw):
    pts = [x0+r,y0, x1-r,y0, x1,y0, x1,y0+r, x1,y1-r, x1,y1, x1-r,y1, x0+r,y1, x0,y1, x0,y1-r, x0,y0+r, x0,y0]
    return cv.create_polygon(pts, smooth=True, **kw)

F  = ("Microsoft YaHei UI", 9)
FB = ("Microsoft YaHei UI", 10, "bold")
FT = ("Microsoft YaHei UI", 8)
FM = ("Consolas", 10)

# ---- 目标框 ----
pad = 5
bx0, by0, bx1, by1 = x-pad, y-pad, x+w+pad, y+h+pad
cv.create_rectangle(bx0, by0, bx1, by1, outline=C["line"], width=2)
for hx, hy in [(bx0,by0),(bx1,by0),(bx0,by1),(bx1,by1)]:
    cv.create_rectangle(hx-3, hy-3, hx+3, hy+3, fill="#FFFFFF", outline=C["line"], width=2)
# 尺寸签
tag = f"{round(w*1.5)} × {round(h*1.5)}"
tw = len(tag)*7 + 14
cv.create_rectangle(bx0, by0-21, bx0+tw, by0-4, fill=C["line"], outline=C["line"])
cv.create_text(bx0+tw/2, by0-12.5, text=tag, fill="#FFFFFF", font=FT)

# ---- 卡片 ----
CW, CH = 300, 206
cx0 = bx1 + 22
if cx0 + CW > SW: cx0 = bx0 - 22 - CW
cy0 = by0 - 6
cx1, cy1 = cx0+CW, cy0+CH
rrect(cx0+2, cy0+3, cx1+2, cy1+5, 13, fill="#060C14", outline="")
rrect(cx0, cy0, cx1, cy1, 13, fill="#111C2B", outline="#2E4359", width=1)
cv.create_line(cx0+14, cy0+2, cx1-14, cy0+2, fill=C["bar"], width=3)

# 头部
cv.create_oval(cx0+16, cy0+19, cx0+23, cy0+26, fill=C["dot"], outline="")
cv.create_text(cx0+30, cy0+22, text=a.verb, anchor="w", fill="#EAF2FA", font=FB)
cv.create_text(cx1-14, cy0+22, text=a.step, anchor="e", fill="#7E93A8", font=FT)
cv.create_line(cx0+14, cy0+38, cx1-14, cy0+38, fill="#24374C")

rows = ([("定位","L1w → cdp"),("闸门","passed · 6.4s"),("落点","225, 229"),("倍率","1.5×")]
        if a.state=="ok" else
        [("原因","no_effect"),("闸门","passed · 6.4s"),("落点","225, 229"),("重试","1 / 3")])
yy = cy0+54
for k, v in rows:
    cv.create_text(cx0+18, yy, text=k, anchor="w", fill="#7E93A8", font=F)
    cv.create_text(cx0+76, yy, text=v, anchor="w", fill=("#FF6B74" if k in ("原因",) else "#D8E6F2"), font=FM)
    yy += 24
cv.create_line(cx0+14, yy+4, cx1-14, yy+4, fill="#24374C")
cv.create_text(cx0+18, yy+26, text=C["res"], anchor="w", fill=("#3DDC97" if a.state=="ok" else "#FF6B74"), font=("Microsoft YaHei UI", 11, "bold"))
cv.create_text(cx1-14, yy+27, text=a.foot, anchor="e", fill="#8296AA", font=FT)

root.after(60, click_through)
root.after(int(a.secs*1000), root.destroy)
root.mainloop()
