# -*- coding: utf-8 -*-
"""HUD 皮肤层（新形态语汇，2026-12-14 她定：「完全重新做，要好看美观信息完整」）。

一套信息、三套线语汇。信息永远长在框上，不另立状态条、不弹胶囊、不加小圆点：

  A 角牌   —— 细框 + 四角粗折 + 左上内侧一枚实心角牌（动词｜目标名），右下小字（步/耗时）
  B 取景框 —— 全周细线 + 四角粗折 + 顶部刻度尺（一格一关），文字无底块、两行贴左上
  C 环框   —— 全周 2px + 沿周长的一段进度弧，最安静，信息全在左上两行字里

信息四件套（字段缺就整段不画，绝不塞默认值）：
  verb   动词：click / key / scroll / see …
  title  目标窗口名
  step / total  第几步 / 共几步
  ms     耗时
  result ok / err —— 只决定颜色与尾符，不改版式

坐标口径：box 是窗内坐标（左/上/宽/高），与 hud_frame._frame_box 同口径。
"""
import ctypes
import math

import hud_frame as HF

gp = HF.gp
argb = HF.argb
pen = HF.pen
brush = HF.brush
measure = HF.measure
draw_text = HF.draw_text
rr_path = HF.rr_path

ACC = "#3CDCF0"      # 进行中
OKC = "#4AD492"      # 成功
ERRC = "#FF5C70"     # 失败
UNKC = "#9AA7B8"     # 不知道状态（不许看起来像过了，也不许像失败）
INK = "#FFFFFF"
DEEP = "#0A1320"     # 角牌底

SKINS = ("a", "b", "c")


# ── 基础画笔 ────────────────────────────────────────────────────────────────

def _col(state):
    if state == "ok":
        return OKC
    if state == "err":
        return ERRC
    if state == "unknown":
        return UNKC
    return ACC


def _fill_rr(g, x, y, w, h, r, argb_val):
    p = rr_path(g, x, y, w, h, r)
    gp().GdipFillPath(g, brush(argb_val), p)
    gp().GdipDeletePath(p)


def _stroke(g, x, y, w, h, argb_val, width, r=6.0):
    p = rr_path(g, x, y, w, h, r)
    gp().GdipSetCompositingMode(g, 1)          # SourceCopy：不和光晕二次混合
    gp().GdipDrawPath(g, pen(argb_val, width), p)
    gp().GdipSetCompositingMode(g, 0)
    gp().GdipDeletePath(p)


def _glow(g, x, y, w, h, col, alpha, layers=((7.0, 0.11), (16.0, 0.05))):
    for width, k in layers:
        p = rr_path(g, x, y, w, h, 6.0)
        gp().GdipDrawPath(g, pen(argb(255 * alpha * k, col), width), p)
        gp().GdipDeletePath(p)


def _corners(g, x, y, w, h, col, alpha, ln=24.0, lw=3.5, r=6.0):
    """四角 L 折（只画 8 段短线，不碰框内内容）。"""
    if alpha <= 0.02 or w < 30 or h < 30:
        return
    ln = min(ln, min(w, h) * 0.28)
    a = argb(255 * min(1.0, alpha), col)
    pn = pen(a, lw)
    L, T = x + 1.0 + r * 0.35, y + 1.0 + r * 0.35
    R, B = x + w - 1.0 - r * 0.35, y + h - 1.0 - r * 0.35
    gp().GdipSetCompositingMode(g, 1)
    for x0, y0, x1, y1 in ((L, T, L + ln, T), (L, T, L, T + ln),
                           (R - ln, T, R, T), (R, T, R, T + ln),
                           (L, B, L + ln, B), (L, B - ln, L, B),
                           (R - ln, B, R, B), (R, B - ln, R, B)):
        gp().GdipDrawLine(g, pn, ctypes.c_float(x0), ctypes.c_float(y0),
                          ctypes.c_float(x1), ctypes.c_float(y1))
    gp().GdipSetCompositingMode(g, 0)


def _text_shadow(g, text, x, y, px, hexcolor, alpha=255, bold=False):
    """无底块文字：先落一层 1px 下移的黑影，任何壁纸上都读得清。"""
    draw_text(g, text, x, y + 1.0, px, "#000000", int(0.55 * 255 * (alpha / 255.0)), bold)
    draw_text(g, text, x, y, px, hexcolor, alpha, bold)


def _ms(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return ""
    if v >= 1000.0:
        return "%.1fs" % (v / 1000.0)
    return "%dms" % int(round(v))


def _fit_text(g, text, px, bold, maxw):
    """超宽就中段省略（和 hud_frame 的胶囊同一口径：宁可省略，不许溢出）。"""
    if not text or maxw <= 8.0:
        return ""
    if measure(g, text, px, bold)[0] <= maxw:
        return text
    for i in range(len(text) - 1, 0, -1):
        cand = text[:i] + "…"
        if measure(g, cand, px, bold)[0] <= maxw:
            return cand
    return ""


def _ratio(info):
    try:
        d, t = int(info.get("step") or 0), int(info.get("total") or 0)
    except (TypeError, ValueError):
        return 0.0
    if t <= 0:
        return 0.0
    return max(0.0, min(1.0, d / float(t)))


def _meta(info):
    out = []
    try:
        d, t = int(info.get("step") or 0), int(info.get("total") or 0)
        if d > 0 and t > 0:
            out.append("%d/%d" % (d, t))
    except (TypeError, ValueError):
        pass
    s = _ms(info.get("ms"))
    if s:
        out.append(s)
    return " · ".join(out)


def _flow(g, x, y, w, h, now, alpha, col, frac=0.20, period=2.8, width=2.6):
    """沿周长流动的一段加载光带：头白、尾隐，2.0s 一圈。

    弧长取点复用 _perim_points（与 C 版同一条走法），分段 64，头部再点一颗 4px 白点。
    """
    pts, at = _perim_points(w, h, 6.0, x, y)
    total = pts[-1][2] or 1.0
    lo = frac * total
    phase = (now / period) % 1.0
    s0 = phase * total
    N = 64
    prev = at(s0, total)
    for i in range(1, N + 1):
        cur = at(s0 + lo * i / float(N), total)
        head = (i / float(N)) ** 1.8
        # ① 外晕：宽笔低 alpha，近似 blur
        gp().GdipDrawLine(g, pen(argb(255 * alpha * 0.20 * head, col), 11.0),
                          ctypes.c_float(prev[0]), ctypes.c_float(prev[1]),
                          ctypes.c_float(cur[0]), ctypes.c_float(cur[1]))
        # ② 光带本体：白核，头亮尾隐
        gp().GdipDrawLine(g, pen(argb(255 * alpha * (0.06 + 0.94 * head), INK), width),
                          ctypes.c_float(prev[0]), ctypes.c_float(prev[1]),
                          ctypes.c_float(cur[0]), ctypes.c_float(cur[1]))
        prev = cur
    hx, hy = at(s0 + lo, total)
    gp().GdipFillEllipse(g, brush(argb(120 * alpha, col)),
                         ctypes.c_float(hx - 5.0), ctypes.c_float(hy - 5.0),
                         ctypes.c_float(10.0), ctypes.c_float(10.0))
    gp().GdipFillEllipse(g, brush(argb(245 * alpha, INK)),
                         ctypes.c_float(hx - 2.2), ctypes.c_float(hy - 2.2),
                         ctypes.c_float(4.4), ctypes.c_float(4.4))


# ── A 角牌 ──────────────────────────────────────────────────────────────────

def skin_a(g, box, info, state, now, alpha=1.0):
    x, y, w, h = box
    col = _col(state)
    _glow(g, x, y, w, h, col, alpha)
    # 底框压到 0.62：光带要能从中「亮出来」，同亮度叠在一起就看不见流动
    _stroke(g, x, y, w, h, argb(255 * 0.62 * alpha, col), 2.4)
    if state in ("ok", "err"):
        _flow(g, x, y, w, h, now, alpha, col, frac=0.30, period=1.6)
    else:
        _flow(g, x, y, w, h, now, alpha, col)

    overlay(g, box, info, state, alpha)


def overlay(g, box, info, state, alpha=1.0):
    """信息层：左上实心牌（动词｜窗口名∣✓✗）+ 右下 meta（步/总 · 耗时）。

    只画信息、不画框 —— 生产 hud_frame 的 _paint 复用这一份实现，
    预览稿与上屏稿就不会各长一套字。
    """
    x, y, w, h = box
    col = _col(state)
    verb = (info.get("verb") or "").strip()
    title = (info.get("title") or "").strip()
    mark = "✓" if state == "ok" else ("✗" if state == "err" else "")
    if not verb and not title and not mark:
        return
    px_v, px_t, px_m = 12.0, 11.5, 11.5
    wv = measure(g, verb, px_v, True)[0] if verb else 0.0
    wt = measure(g, title, px_t, False)[0] if title else 0.0
    wm = measure(g, mark, px_m, True)[0] if mark else 0.0
    bar, pad_l, gap, pad_r = 3.0, 9.0, 8.0, 11.0
    room = w - 20.0
    fixed = bar + pad_l + (gap + wm if mark else 0.0) + pad_r
    verb = _fit_text(g, verb, px_v, True, max(10.0, room - fixed - (gap + wt if title else 0.0)))
    wv = measure(g, verb, px_v, True)[0] if verb else 0.0
    if title:
        title = _fit_text(g, title, px_t, False, max(10.0, room - fixed - wv - gap))
        wt = measure(g, title, px_t, False)[0] if title else 0.0
    cw = fixed + wv + (gap + wt if (verb and title) else 0.0)
    if cw > room:
        return
    ch = 22.0
    cx, cy = x + 10.0, y + 10.0
    _fill_rr(g, cx, cy, cw, ch, 5.0, argb(255 * 0.90 * alpha, DEEP))
    p = rr_path(g, cx, cy, cw, ch, 5.0)
    gp().GdipDrawPath(g, pen(argb(255 * 0.42 * alpha, col), 1.0), p)
    gp().GdipDeletePath(p)
    _fill_rr(g, cx, cy + 4.0, bar, ch - 8.0, 1.5, argb(255 * alpha, col))
    tx = cx + bar + pad_l
    if verb:
        th = measure(g, verb, px_v, True)[1]
        draw_text(g, verb, tx, cy + (ch - th) / 2.0 - 0.5, px_v, INK, int(255 * alpha), True)
        tx += wv
    if verb and title:
        dx = tx + gap / 2.0
        gp().GdipFillRectangle(g, brush(argb(255 * 0.30 * alpha, INK)),
                               ctypes.c_float(dx), ctypes.c_float(cy + 5.5),
                               ctypes.c_float(1.0), ctypes.c_float(ch - 11.0))
        tx += gap
    if title:
        th = measure(g, title, px_t, False)[1]
        draw_text(g, title, tx, cy + (ch - th) / 2.0, px_t, INK, int(0.66 * 255 * alpha), False)
        tx += wt
    if mark:
        th = measure(g, mark, px_m, True)[1]
        draw_text(g, mark, tx + gap, cy + (ch - th) / 2.0 - 0.5, px_m, col, int(255 * alpha), True)

    meta = _meta(info)
    if meta:
        mw, mh = measure(g, meta, 10.0, False)
        if mw < w - 24.0:
            draw_text(g, meta, x + w - 14.0 - mw, y + h - 12.0 - mh, 10.0, INK,
                      int(0.58 * 255 * alpha), False)



# ── B 取景框 ────────────────────────────────────────────────────────────────

def skin_b(g, box, info, state, now, alpha=1.0):
    x, y, w, h = box
    col = _col(state)
    _stroke(g, x, y, w, h, argb(255 * 0.74 * alpha, col), 1.6)
    _corners(g, x, y, w, h, col, (1.0 if state in ("ok", "err") else 0.88) * alpha, 26.0, 3.5)

    verb = (info.get("verb") or "").strip()
    title = (info.get("title") or "").strip()
    mark = "✓" if state == "ok" else ("✗" if state == "err" else "")
    if verb:
        verb = _fit_text(g, verb, 13.0, True, w - 34.0)
        head = verb + (" " + mark if mark else "")
        _text_shadow(g, head, x + 16.0, y + 11.0, 13.0, col if mark else INK, int(255 * alpha), True)
    if title:
        title = _fit_text(g, title, 10.5, False, w - 34.0)
        _text_shadow(g, title, x + 16.0, y + 30.0, 10.5, INK, int(0.62 * 255 * alpha), False)

    # 顶部刻度尺：一格一关，已过亮、未过暗
    try:
        d, t = int(info.get("step") or 0), int(info.get("total") or 0)
    except (TypeError, ValueError):
        d, t = 0, 0
    if 0 < t <= 14:
        cell, gapx = 9.0, 4.0
        span = t * cell + (t - 1) * gapx
        sx = x + w - 16.0 - span
        if sx > x + 20.0:
            for i in range(t):
                c = col if i < d else "#8FA3B8"
                a = 1.0 if i < d else 0.26
                gp().GdipFillRectangle(g, brush(argb(255 * a * alpha, c)),
                                       ctypes.c_float(sx + i * (cell + gapx)),
                                       ctypes.c_float(y + 15.0),
                                       ctypes.c_float(cell), ctypes.c_float(2.4))
            gp().GdipFillRectangle(g, brush(argb(255 * 0.16 * alpha, col)),
                                   ctypes.c_float(sx), ctypes.c_float(y + 13.4),
                                   ctypes.c_float(span), ctypes.c_float(5.6))

    meta = _meta(info)
    if meta:
        mw, mh = measure(g, meta, 10.0, False)
        if mw < w - 30.0:
            _text_shadow(g, meta, x + w - 16.0 - mw, y + h - 12.0 - mh, 10.0, INK,
                         int(0.58 * 255 * alpha), False)


# ── C 环框 ──────────────────────────────────────────────────────────────────

def _perim_points(w, h, r, cx, cy):
    pts = HF.rr_points(w, h, r, cx, cy)

    def at(s, total):
        s = s % max(total, 1e-6)
        lo, hi = 0, len(pts) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if pts[mid][2] < s:
                lo = mid + 1
            else:
                hi = mid
        i = max(1, lo)
        a0, a1 = pts[i - 1], pts[i]
        span = a1[2] - a0[2]
        t = 0.0 if span <= 0 else (s - a0[2]) / span
        return (a0[0] + (a1[0] - a0[0]) * t, a0[1] + (a1[1] - a0[1]) * t)
    return pts, at


def skin_c(g, box, info, state, now, alpha=1.0):
    x, y, w, h = box
    col = _col(state)
    _stroke(g, x, y, w, h, argb(255 * 0.34 * alpha, col), 1.8)
    ratio = _ratio(info)
    if ratio > 0.0:
        # 进度弧退到框内侧 4px 走：压在框线上两者同色同位置，读者分不出「框」和「进度」
        ai = 4.0
        pts, at = _perim_points(w - 2 * ai, h - 2 * ai, 6.0, x + ai, y + ai)
        total = pts[-1][2] or 1.0
        s0 = total * 0.0                      # 从顶边中点顺时针走（rr_points 的起点）
        ln = total * ratio
        n = max(6, int(60 * ratio) + 6)
        prev = at(s0, total)
        for i in range(1, n + 1):
            cur = at(s0 + ln * i / float(n), total)
            gp().GdipDrawLine(g, pen(argb(255 * alpha, col), 3.6),
                              ctypes.c_float(prev[0]), ctypes.c_float(prev[1]),
                              ctypes.c_float(cur[0]), ctypes.c_float(cur[1]))
            prev = cur
        hp = at(s0 + ln, total)
        gp().GdipFillEllipse(g, brush(argb(255 * alpha, INK)),
                             ctypes.c_float(hp[0] - 2.4), ctypes.c_float(hp[1] - 2.4),
                             ctypes.c_float(4.8), ctypes.c_float(4.8))

    verb = (info.get("verb") or "").strip()
    title = (info.get("title") or "").strip()
    mark = "✓" if state == "ok" else ("✗" if state == "err" else "")
    head = " · ".join([p for p in (verb, title, mark) if p])
    if head:
        head = _fit_text(g, head, 11.5, True, w - 26.0)
        _text_shadow(g, head, x + 13.0, y + 12.0, 11.5, INK, int(0.94 * 255 * alpha), True)
    try:
        d, t = int(info.get("step") or 0), int(info.get("total") or 0)
    except (TypeError, ValueError):
        d, t = 0, 0
    sub = []
    if d and t:
        sub.append("STEP %d/%d" % (d, t))
    s = _ms(info.get("ms"))
    if s:
        sub.append(s)
    if sub:
        _text_shadow(g, "  ·  ".join(sub), x + 13.0, y + 30.0, 9.5, INK,
                     int(0.46 * 255 * alpha), False)


_DRAW = {"a": skin_a, "b": skin_b, "c": skin_c}


def draw(g, skin, box, info, state, now=None, alpha=1.0):
    """统一入口：skin ∈ {a,b,c}，其余取值退回 a。"""
    fn = _DRAW.get((skin or "a").strip().lower(), skin_a)
    fn(g, box, info or {}, state, now or 0.0, alpha)
