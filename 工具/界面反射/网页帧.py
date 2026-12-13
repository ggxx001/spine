# -*- coding: utf-8 -*-
"""网页帧.py —— 网页坐标系唯一入口（CSS 像素 ⇄ 物理像素，视口原点）

**边界（2026-12-13 收口，改前四处各推一遍）**
本文件负责两件事，且只在本文件负责：
  1. **比例**：CSS 像素乘多少变物理像素 —— `dpr_of(hwnd, vw, vh, dpr)`，先认 devicePixelRatio,
     再拿「客户区实测 / 视口 CSS 尺寸」校验；差异 ≤ max(24px, 2%) 视为滚动条/边框，按 dpr；
     否则以实测为准（页面缩放/自定义 DPR 的场合）。
  2. **客户区归属**：CSS 原点（0,0）落在屏幕哪里 —— 客户区左上角，`client_origin(hwnd)`。
虚拟屏、多屏枚举、DPI、纯算术（乘加取整）仍归 坐标.py：`坐标.css_to_screen(rect, fr, dpr)`
本文件全部委托，算术不在这里养第二份。

**两类坐标别混**
  · `css_to_screen()`      → **屏幕**物理坐标，给人看、给点鼠标用；
  · `css_to_viewport_px()` → **视口内**物理坐标，CDP 截图 / 元素贴图用（不含屏幕原点）。
读屏.cmd_calib 的补丁是后者，悬停是前者，混用就是「点偏几十像素还判绿」。

frames() 返回的 check 三件事：`client_size_ok`（认到窗口）、`origin_known`（原点不是 None）、
`scale_source`（dpr / client）、`match`（exact / tolerant / given / None）。**调用方要判绿就该判
origin_known**，别只看没抛异常。
"""

import ctypes
import json
from ctypes import wintypes

import 坐标 as _XY

JS_FRAME = (
    "JSON.stringify({dpr:devicePixelRatio,"
    "vw:innerWidth,vh:innerHeight,"
    "x:screenX,y:screenY,"
    "ox:outerWidth-innerWidth,oy:outerHeight-innerHeight})"
)

# 认窗容差：滚动条/边框吃掉的那点宽度不算「换了个窗口」
_TOL_SLACK_PX = 24
_TOL_SLACK_RATIO = 0.02


def _client_rects():
    """[(hwnd, x, y, w, h)] —— 所有可见窗口的客户区（屏幕物理坐标）。

    2026-12-13（core-window-enum-clones）：枚举收口到 `窗口表.列举(过滤="可见")`，
    客户区由窗口表的记录直接给（`client` 字段，ClientToScreen 后的屏幕坐标）。
    判据与历史一致：可见 + 客户区宽高>0。DPI 仍由本函数 ensure_aware() 决定。
    """
    _XY.ensure_aware()
    import 窗口表
    return [(int(w["hwnd"]), int(w["client"][0]), int(w["client"][1]),
             int(w["client"][2]), int(w["client"][3]))
            for w in 窗口表.安全列举(过滤="可见", 排序="z") if w.get("client")]


def find_hwnd_by_client(w, h, tol=2):
    """按客户区尺寸认窗口。同尺寸多个时取偏差最小的那个（枚举顺序不稳定，别赌第一个）。

    tol 放到 `max(4, dpr*24)` 可以吃下滚动条 / 窗口边框：视口 CSS 宽 × dpr 通常比客户区
    窄一条滚动条，死抠 ±2 会认不到窗口，随后 origin 变 None、静默归零，落点差一整个原点。
    """
    try:
        w, h = int(w), int(h)
    except Exception:
        return None
    best, best_d = None, None
    for hwnd, _x, _y, cw, ch in _client_rects():
        dw, dh = abs(cw - w), abs(ch - h)
        if dw <= tol and dh <= tol:
            d = dw + dh
            if best_d is None or d < best_d:
                best, best_d = hwnd, d
    return best


def client_origin(hwnd):
    """客户区 4 元组 (x, y, w, h)，物理像素（客户区归属只在这里判）。"""
    return _XY.client_rect(hwnd)


def dpr_of(hwnd, vw=None, vh=None, dpr=None):
    """CSS→物理比例的唯一判定处。返回 (sx, sy, source)。

    dpr      : devicePixelRatio（浏览器给的那个）
    vw, vh   : innerWidth / innerHeight（CSS 像素）
    hwnd     : 用来量客户区；None 时只能信 dpr / 显示器 DPI
    source   : "dpr" 信 dpr；"client" 用客户区实测覆盖；"dpi" 只有 DPI；"none" 全无
    """
    try:
        vw_f, vh_f = float(vw or 0), float(vh or 0)
    except Exception:
        vw_f = vh_f = 0.0

    d = 0.0
    try:
        d = float(dpr or 0)
    except Exception:
        d = 0.0
    if d <= 0:
        d = float(_XY.dpi_scale_of_window(hwnd)) if hwnd else 1.0
        src = "dpi" if hwnd else "none"
    else:
        src = "dpr"

    box = client_origin(hwnd) if hwnd else None
    if not box or vw_f < 50 or vh_f < 50:
        return (d, d, src)

    cw, ch = float(box[2]) if len(box) > 2 else 0.0, float(box[3]) if len(box) > 3 else 0.0
    if cw <= 0 or ch <= 0:
        return (d, d, src)
    kx, ky = cw / vw_f, ch / vh_f
    if not (0.4 <= kx <= 4.0 and 0.4 <= ky <= 4.0):
        return (d, d, src)

    sx, sy = d, d
    if sx <= 0 or abs(cw - vw_f * sx) > max(float(_TOL_SLACK_PX), _TOL_SLACK_RATIO * cw):
        sx = kx
    if sy <= 0 or abs(ch - vh_f * sy) > max(float(_TOL_SLACK_PX), _TOL_SLACK_RATIO * ch):
        sy = ky
    if abs(sx - d) > 1e-9 or abs(sy - d) > 1e-9:
        src = "client"
    return (sx, sy, src)


def frames(target, eval_js=None, hwnd=None):
    """读一帧视口参数 + 认窗口 + 定原点 + 定比例。

    返回 {dpr, vw, vh, phys, origin, hwnd, scale, check}
      phys   : vw*dpr / vh*dpr（名义物理尺寸，只作认窗线索）
      origin : 客户区左上角；认不到窗口时是 [None, None]（**别当 0 用**，见 check.origin_known）
      scale  : 真正该乘的比例（滚动条/缩放已被 dpr_of 判过）
    """
    if eval_js is None:
        import 通道_cdp as _cdp

        eval_js = _cdp.eval_js
    d = json.loads(eval_js(target, JS_FRAME))
    dpr = float(d.get("dpr") or 1.0)
    vw, vh = int(d.get("vw") or 0), int(d.get("vh") or 0)
    pw, ph = round(vw * dpr), round(vh * dpr)

    hw = int(hwnd) if hwnd else None
    matched = "given" if hw else None
    if not hw:
        hw = find_hwnd_by_client(pw, ph)
        matched = "exact" if hw else None
    if not hw:
        hw = find_hwnd_by_client(pw, ph, max(4, round(dpr * _TOL_SLACK_PX)))
        matched = "tolerant" if hw else None

    ox = oy = None
    box = client_origin(hw) if hw else None
    if box:
        ox, oy = box[0], box[1]

    sx, sy, src = dpr_of(hw, vw, vh, dpr)
    return {
        "dpr": dpr,
        "vw": vw,
        "vh": vh,
        "phys": [pw, ph],
        "origin": [ox, oy],
        "hwnd": int(hw) if hw else None,
        "scale": [round(sx, 6), round(sy, 6)],
        "check": {
            "client_size_ok": hw is not None,
            "origin_known": ox is not None,
            "match": matched,
            "scale_source": src,
        },
    }


def _vp_scale(fr):
    """该帧的比例 (sx, sy)：有 scale 用 scale，老帧回退到 dpr。"""
    sc = fr.get("scale") if isinstance(fr, dict) else None
    try:
        if sc and len(sc) >= 2:
            return float(sc[0]), float(sc[1])
    except Exception:
        pass
    try:
        d = float((fr or {}).get("dpr") or 1.0)
    except Exception:
        d = 1.0
    return d, d


def css_to_screen(rect, fr):
    """CSS 矩形 → 屏幕物理矩形 [x, y, w, h]（点鼠标 / 判绿用这个）。"""
    return _XY.css_to_screen(rect, fr, (fr or {}).get("dpr", 1.0))


def css_to_viewport_px(rect, fr):
    """CSS 矩形 → 视口内物理矩形 (px, py, pw, ph)（CDP 截图 / 元素贴图用这个，不含屏幕原点）。"""
    x, y, w, h = [float(v) for v in list(rect)[:4]]
    sx, sy = _vp_scale(fr)
    return (int(round(x * sx)), int(round(y * sy)),
            int(round(w * sx)), int(round(h * sy)))


def screen_to_css(x, y, fr):
    """屏幕物理点 → CSS 点（返回 list，保持 读屏 旧契约）。"""
    return list(_XY.screen_to_css(x, y, fr, (fr or {}).get("dpr", 1.0)))
