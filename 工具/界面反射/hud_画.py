# -*- coding: utf-8 -*-
"""HUD 绘制层（唯一一份）：overlay / click_through / rrect / 透明色 / 色板 / 字体 / 框 / 卡。

为什么要单独一份（2026-12-13 fix-hud-unify）
--------------------------------------------------------------------------
原来 `hud真流.py` 与 `hud试作.py` 各自抄了一份 `click_through()` 与 `rrect()`，
透明色 KEY、字体、胶囊几何也各写一份。改视觉/改穿透/改换算要动两处，两边会漂。
现在这两份实现只在这里存在：`click_through()` 与 `rrect()` 在本目录里**只有这一处定义**。

坐标口径（关键，别改回去）
--------------------------------------------------------------------------
* `hud_数据.box_of()` 给的是 **逻辑坐标** + 该框**自己那台显示器**的 scale。
* 本模块画的时候乘 `frame["scale"]` 换成物理像素：`坐标.py` 在第一次取 scale 时会
  `ensure_aware("pmv2")`，那之后 Tk 画布就是物理像素。scale 跟着每个框走，
  所以多屏不同缩放时各画各的，不再有一个全局 1.5。
* 字号保持「点」不变：pmv2 下 Tk 按屏 DPI 换算，物理大小与合并前一致。

样式（一个字都没改，只搬了一次家）
--------------------------------------------------------------------------
* 真流的框：外扩 6、角块半径 4（8×8 方块）、胶囊 130×22 贴在 (bx0, by0-24)、
  文字 9 号 bold、字色 #08111C、锚点 w、文字相对 (8, -13)。
* 试作的框：外扩 5、角块半径 3（6×6 方块）、尺寸签宽 len(tag)*7+14、高 17 贴 (0,-21)、
  文字 #FFFFFF、字号 FT、锚点 center、文字相对 (tw/2, -12.5)。
* 试作的卡：300×206、圆角 13、阴影 +2/+3/+2/+5、条 3px、行距 24。
以上都是合并前逐字抄下来的数字，本次只做「合并实现 + 去硬编码」，没有视觉调整。
"""
import ctypes
import tkinter as tk

# ---------------------------------------------------------------- 色板 / 字体

ACC = "#3CDCF0"          # 真流：定位中
OKC = "#4AD492"          # 真流：成功
ERRC = "#FF5C70"         # 真流：失败
UNK = "#9AA7B8"          # 真流：未知

KEY = "#FF00FE"          # 透明色（两档共用）

F = ("Microsoft YaHei UI", 9)      # 试作：行键
FB = ("Microsoft YaHei UI", 10, "bold")   # 试作：标题
FT = ("Microsoft YaHei UI", 8)     # 试作：小字 / 尺寸签
FM = ("Consolas", 10)              # 试作：值
FONT_BOX = ("Microsoft YaHei UI", 9, "bold")   # 真流：胶囊文字

# 试作的状态色卡（原样保留，连文案一起）
OK = {"line": "#16A0D2", "bar": "#16A0D2", "dot": "#16A0D2",
      "res": "√ 已核对", "rc": "#0E9A56", "foot": "940ms"}
FAIL = {"line": "#E04856", "bar": "#E04856", "dot": "#E04856",
        "res": "✕ no_effect", "rc": "#D8303E", "foot": "3.0s 后自动重试"}

# 两档的框体几何（数字即样式，别顺手改）
STYLE_真流 = {"pad": 6, "handle": 4}
STYLE_试作 = {"pad": 5, "handle": 3}


# ---------------------------------------------------------------- 唯一一份的窗口原语

def click_through(root):
    """点击穿透：WS_EX_LAYERED | WS_EX_TRANSPARENT。全目录只此一处定义。"""
    u = ctypes.windll.user32
    hwnd = u.GetParent(root.winfo_id()) or root.winfo_id()
    ex = u.GetWindowLongW(hwnd, -20)
    u.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)


def rrect(cv, x0, y0, x1, y1, r, **kw):
    """圆角矩形多边形。全目录只此一处定义（原先两份逐字重复）。"""
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return cv.create_polygon(pts, smooth=True, **kw)


class Overlay(object):
    """整块虚拟屏上的无边框透明层（不抢焦点、不进任务栏）。"""

    def __init__(self, alpha=None):
        u = ctypes.windll.user32
        # 虚拟屏（含副屏负坐标）：pmv2 下是物理像素
        self.x = u.GetSystemMetrics(76)
        self.y = u.GetSystemMetrics(77)
        self.w = u.GetSystemMetrics(78)
        self.h = u.GetSystemMetrics(79)
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.geometry("%dx%d+%d+%d" % (self.w, self.h, self.x, self.y))
        self.root.attributes("-topmost", True)
        if alpha is not None:
            self.root.attributes("-alpha", alpha)
        try:
            self.root.attributes("-transparentcolor", KEY)
        except Exception:          # 老系统没这个属性时退回配色板底色（与合并前一致）
            self.root.configure(bg=KEY)
        self.cv = tk.Canvas(self.root, bg=KEY, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)

    # 薄封装，调用方不用直接摸 root
    def after(self, ms, fn=None, *args):
        return self.root.after(ms, fn, *args)

    def schedule_click_through(self, ms=80):
        """等窗口 realize 之后再设穿透（提前设会拿到错的 hwnd）。"""
        return self.root.after(ms, lambda: click_through(self.root))

    def run(self):
        self.root.mainloop()

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


# ---------------------------------------------------------------- 帧构造（样式只在这里定）

def frame_真流(box, color, label):
    """真流样式的一帧：框 + 130×22 胶囊。box 是 hud_数据.box_of() 的返回值。"""
    return {
        "ltrb": box["ltrb"], "scale": box["scale"], "src": box.get("src", ""),
        "color": color, "label": label,
        "tag": {"text": label, "fill": color, "text_fill": "#08111C",
                "font": FONT_BOX, "anchor": "w",
                "box": (0, -24, 130, -2), "text_xy": (8, -13)},
        "card": None,
        "pad": STYLE_真流["pad"], "handle": STYLE_真流["handle"],
        "screen_w": None,
    }


def frame_试作(box, C, verb, step, rows, foot, screen_w=None):
    """试作样式的一帧：框 + 尺寸签 + 300×206 卡。"""
    return {
        "ltrb": box["ltrb"], "scale": box["scale"], "src": box.get("src", ""),
        "color": C["line"], "label": None,
        "tag": None,          # 尺寸签按框的实际宽高算，见 render 里的 tag_auto
        "tag_auto": True,
        "card": {"C": C, "verb": verb, "step": step, "rows": rows, "foot": foot},
        "pad": STYLE_试作["pad"], "handle": STYLE_试作["handle"],
        "screen_w": screen_w,


    }


# ---------------------------------------------------------------- 渲染（两档唯一入口）

def render(cv, frame):
    """把一帧画到 cv 上，返回 item id 列表。

    唯一绘制入口：`hud真流.py` 与 `hud试作.py`（--fake）都调它，不存在第二份绘制代码。
    frame 见 frame_真流 / frame_试作。
    """
    s = float(frame["scale"])
    # 几何一律先在**逻辑**单位里算（pad/handle/胶囊/卡片尺寸都是逻辑像素，与合并前同一个口径），
    # 落笔时一次性 ×s 换成物理像素；线宽同理（旧画布是逻辑像素，2 = 3 物理，别写成 2）。
    def R(*a):
        return tuple(v * s for v in a)

    def W(v):
        return v * s

    x0, y0, x1, y1 = frame["ltrb"]
    pad = frame.get("pad", STYLE_真流["pad"])
    handle = frame.get("handle", STYLE_真流["handle"])
    color = frame.get("color") or ACC
    bx0, by0, bx1, by1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    items = []

    items.append(cv.create_rectangle(*R(bx0, by0, bx1, by1), outline=color, width=W(2)))
    for hx, hy in ((bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)):
        items.append(cv.create_rectangle(*R(hx - handle, hy - handle,
                                            hx + handle, hy + handle),
                                         fill="#FFFFFF", outline=color, width=W(2)))

    tag = frame.get("tag")
    if tag is None and frame.get("tag_auto"):
        # 试作的尺寸签：显示的是这块框的**物理**尺寸（逻辑宽 × 本屏 scale）
        w = frame["ltrb"][2] - frame["ltrb"][0]
        h = frame["ltrb"][3] - frame["ltrb"][1]
        text = "%d × %d" % (round(w * s), round(h * s))
        tw = len(text) * 7 + 14
        tag = {"text": text, "fill": color, "text_fill": "#FFFFFF",
               "font": FT, "anchor": "center",
               "box": (0, -21, tw, -4), "text_xy": (tw / 2.0, -12.5)}
    if tag:
        dx0, dy0, dx1, dy1 = tag["box"]
        tx, ty = tag["text_xy"]
        items.append(cv.create_rectangle(*R(bx0 + dx0, by0 + dy0, bx0 + dx1, by0 + dy1),
                                         fill=tag["fill"], outline=tag["fill"]))
        items.append(cv.create_text(*R(bx0 + tx, by0 + ty), text=tag["text"],
                                    anchor=tag.get("anchor", "w"),
                                    fill=tag.get("text_fill", "#08111C"),
                                    font=tag.get("font", FONT_BOX)))

    card = frame.get("card")
    if card:
        sw = frame.get("screen_w")
        items.extend(_draw_card(cv, card, bx0, by0, bx1,
                                sw if sw else bx1 + 400, R, W))
    return items


def _draw_card(cv, card, bx0, by0, bx1, screen_w, R, W):
    """试作的卡。几何与合并前逐字一致（300×206、圆角 13、行距 24，全是逻辑像素）。"""
    C = card["C"]
    items = []
    CW, CH = 300, 206
    cx0 = bx1 + 22
    if cx0 + CW > screen_w:
        cx0 = bx0 - 22 - CW
    cy0 = by0 - 6
    cx1, cy1 = cx0 + CW, cy0 + CH
    items.append(rrect(cv, *R(cx0 + 2, cy0 + 3, cx1 + 2, cy1 + 5), r=W(13),
                       fill="#060C14", outline=""))
    items.append(rrect(cv, *R(cx0, cy0, cx1, cy1), r=W(13),
                       fill="#111C2B", outline="#2E4359", width=W(1)))
    items.append(cv.create_line(*R(cx0 + 14, cy0 + 2, cx1 - 14, cy0 + 2),
                                fill=C["bar"], width=W(3)))

    items.append(cv.create_oval(*R(cx0 + 16, cy0 + 19, cx0 + 23, cy0 + 26),
                                fill=C["dot"], outline=""))
    items.append(cv.create_text(*R(cx0 + 30, cy0 + 22), text=card["verb"], anchor="w",
                                fill="#EAF2FA", font=FB))
    items.append(cv.create_text(*R(cx1 - 14, cy0 + 22), text=card["step"], anchor="e",
                                fill="#7E93A8", font=FT))
    items.append(cv.create_line(*R(cx0 + 14, cy0 + 38, cx1 - 14, cy0 + 38), fill="#24374C"))

    yy = cy0 + 54
    for k, v in card["rows"]:
        items.append(cv.create_text(*R(cx0 + 18, yy), text=k, anchor="w",
                                    fill="#7E93A8", font=F))
        items.append(cv.create_text(*R(cx0 + 76, yy), text=v, anchor="w",
                                    fill=("#FF6B74" if k in ("原因",) else "#D8E6F2"), font=FM))
        yy += 24
    items.append(cv.create_line(*R(cx0 + 14, yy + 4, cx1 - 14, yy + 4), fill="#24374C"))
    items.append(cv.create_text(*R(cx0 + 18, yy + 26), text=C["res"], anchor="w",
                                fill=("#3DDC97" if C is OK else "#FF6B74"),
                                font=("Microsoft YaHei UI", 11, "bold")))
    items.append(cv.create_text(*R(cx1 - 14, yy + 27), text=card["foot"], anchor="e",
                                fill="#8296AA", font=FT))
    return items
