# -*- coding: utf-8 -*-
"""坐标.py —— DPI / 多屏 / 换算的唯一入口。**契约：屏幕物理像素**（physical pixels）。

## 什么时候用物理像素
- 进程内所有几何量都按物理像素处理：GetWindowRect / GetClientRect+ClientToScreen /
  UIA BoundingRectangle / BitBlt / ImageGrab / mss / PrintWindow 裁图 / 鼠标 SetCursorPos。
- 前提是**进程已 per-monitor v2 aware**（`ensure_aware("pmv2")`，入口最先调）。不设时
  GetSystemMetrics 会报逻辑尺寸（本机 1707×960 而不是 2560×1440），右下 1/3 屏被误判越界。
- 拼接、比对、落点误差都直接用物理像素，不乘任何系数。

## 什么时候在边界换算
- 只有**外部坐标系进来**时才换算，且只在这一处换：
  · 网页 CSS 坐标（CDP getBoundingClientRect）→ `css_to_screen(css_rect, vp, dpr)`；
  · `--rel 0.5 0.5` 这类窗口客户区比例 → `rel_to_screen(hwnd, fx, fy)`；
  · 回执里给人看的 scale（150% 之类）只用于解释，不参与运算。
- 逻辑坐标（CSS px、Tk 的 geometry 参数、100% 缩放下的设计稿）**不许**出现在动作参数里；
  真拿到了就先在这一层换成物理像素，再往下传。

## 网页那套参数从哪来（2026-12-13 收口）
- **比例**（每 CSS px 乘多少）和**客户区原点**（CSS 0,0 落在屏幕哪里）由 `网页帧.dpr_of` /
  `网页帧.frames` 唯一判定，本文件**不再推第二遍**：这里只做 `vp_parts` 归一 + 乘加取整。
  网页帧 给不出来的（认不到窗口 → origin=[None,None]）本文件**不许**当 0 用：
  `vp_origin_known(vp)` 判、`css_to_screen(..., strict=True)` 直接返回 None。
- 多屏/虚拟屏/每块屏的 dpi 仍是本文件的活（`monitors/virtual_screen_or_none/dpi_scale_of_window`），
  网页帧 的兜底比例就取 `dpi_scale_of_window`。

## 多屏
- 屏幕范围一律用 `virtual_screen()`（虚拟屏并集，可为负、可从负开始），**不要**用
  GetSystemMetrics(0/1) 当全屏——那只覆盖主屏，副屏/负坐标会被误拒。
- 要判「这块屏查得到吗」用 `virtual_screen_or_none()`：取不到返回 **None**（三态里的
  unknown），`virtual_screen()` 只是它的 (0,0,0,0) 数值视图。屏幕矩形只有这一份实现，
  别的模块（弹窗判据 等）一律来问，别再读一遍 GetSystemMetrics(76..79)。
- 判定某个点/窗口属于哪块屏用 `monitors()` / `monitor_at()` / `monitor_for_rect()`；
  每块屏自带 dpi/scale，别拿主屏的 scale 套所有屏。

## 提权
- `is_elevated(pid)` 返回该进程的完整性与是否管理员；`elevation_gap(pid)` 给出
  「目标比本进程高 → UIPI 会挡输入，必须她本人点」。点击/消息路径在动手前必须问一次。

自检：`python 坐标.py` 打印本机显示器清单、虚拟屏、自身完整性。
"""
import contextlib  # 2026-12-14（十七层）：thread_pmv2 用 @contextlib.contextmanager
import ctypes
import os
import sys
from ctypes import wintypes

_MDT_EFFECTIVE_DPI = 0
_MONITORINFOF_PRIMARY = 1
_IL = {0x0000: "Untrusted", 0x1000: "Low", 0x2000: "Medium", 0x3000: "High", 0x4000: "System", 0x5000: "Protected"}

_MODES = {"pmv2": -4, "pm": -3, "system": -2, "unaware": -1}


# ---------------------------------------------------------------- DPI 感知

def _awareness_name():
    u = ctypes.windll.user32
    try:
        cur = u.GetThreadDpiAwarenessContext()
    except Exception:
        return "unknown"
    try:
        for name, v in (("pmv2", -4), ("pm", -3), ("system", -2), ("unaware", -1)):
            if u.AreDpiAwarenessContextsEqual(cur, ctypes.c_void_p(v)):
                return name
    except Exception:
        pass
    return "unknown"


def ensure_aware(mode="pmv2"):
    """把本进程设成指定的 DPI 感知（默认 per-monitor v2）。幂等：重复调用只回报，不报错。

    返回 {requested, applied, effective, fallback, error}。effective 是**读回来**的实际档位，
    不是我们请求的那个——设不上时（已被别人先设过）要能看见真实状态。
    """
    want = str(mode or "pmv2").lower()
    ctx = _MODES.get(want, -4)
    applied, fallback, err = False, None, None
    u = ctypes.windll.user32
    try:
        u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if u.SetProcessDpiAwarenessContext(ctypes.c_void_p(ctx)):
            applied = True
        else:
            err = "SetProcessDpiAwarenessContext -> FALSE (err=%s)" % ctypes.get_last_error()
    except Exception as e:
        err = "SetProcessDpiAwarenessContext: %s" % e
    if not applied:
        # Win8.1 退路：shcore 的 v1 接口（只有 unaware/system/per-monitor 三档）
        try:
            if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
                applied, fallback = True, "shcore.SetProcessDpiAwareness(2)"
        except Exception as e:
            err = (err or "") + " | shcore: %s" % e
    if not applied:
        try:
            if u.SetProcessDPIAware():
                applied, fallback = True, "user32.SetProcessDPIAware"
        except Exception as e:
            err = (err or "") + " | user32: %s" % e
    return {"requested": want, "applied": bool(applied), "effective": _awareness_name(),
            "fallback": fallback, "error": err}


# ---------------------------------------------------------------- 显示器

class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32)]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_void_p)


def _monitor_dpi(hmon):
    """单块屏的有效 DPI；拿不到返回 0（调用方自己退 96）。"""
    try:
        sh = ctypes.windll.shcore
        dx, dy = wintypes.UINT(), wintypes.UINT()
        if sh.GetDpiForMonitor(ctypes.c_void_p(hmon), _MDT_EFFECTIVE_DPI,
                               ctypes.byref(dx), ctypes.byref(dy)) == 0:
            return int(dx.value or dy.value)
    except Exception:
        pass
    return 0


def monitors():
    """枚举所有已挂到桌面的显示器（EnumDisplayMonitors，不靠 GetSystemMetrics 近似）。

    每项：{device, rect:[l,t,r,b], work:[l,t,r,b], primary, dpi, scale}，坐标全为物理像素。
    """
    u = ctypes.windll.user32
    # 2026-12-06：GetDpiForMonitor 对**非 DPI 感知**的调用方一律回 96（会把 150% 报成 100%）。
    # 所以这里先把进程拉到 pmv2（幂等；设不上就按系统现值，不假装知道）。
    try:
        ensure_aware("pmv2")
    except Exception:
        pass
    out = []

    def _cb(hmon, hdc, lprc, lp):
        try:
            mi = _MONITORINFOEXW()
            mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if u.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                dpi = _monitor_dpi(hmon)
                r = mi.rcMonitor
                w = mi.rcWork
                out.append({
                    "device": str(mi.szDevice),
                    "rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)],
                    "work": [int(w.left), int(w.top), int(w.right), int(w.bottom)],
                    "primary": bool(int(mi.dwFlags) & _MONITORINFOF_PRIMARY),
                    "dpi": int(dpi or 96),
                    "scale": round(float(dpi or 96) / 96.0, 4),
                })
        except Exception:
            pass
        return True

    try:
        u.EnumDisplayMonitors(None, None, _MONITORENUMPROC(_cb), 0)
    except Exception:
        pass
    if not out:
        # 极端退路：至少给主屏，别让上层拿到空表就崩
        try:
            w0, h0 = int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
            if w0 > 0 and h0 > 0:
                dpi = int(u.GetDpiForSystem()) if hasattr(u, "GetDpiForSystem") else 96
                out.append({"device": "", "rect": [0, 0, w0, h0], "work": [0, 0, w0, h0],
                            "primary": True, "dpi": dpi, "scale": round(dpi / 96.0, 4)})
        except Exception:
            pass
    return out


def virtual_screen():
    """虚拟屏并集 (l, t, r, b)，物理像素；可含负坐标。取不到时返回 (0, 0, 0, 0)。

    这是「屏幕矩形」在整条链上的**唯一实现**（2026-12-13，
    locate-screen-rect-unknown-flip）：弹窗判据 以前自己再读一份 GetSystemMetrics(76..79)，
    两边在「取不到」时给出相反结论（弹窗判据 未知=在屏上、坐标 未知=不在屏上）。
    顺序：GetSystemMetrics(76..79)（虚拟屏）→ monitors() 并集（EnumDisplayMonitors）
    → (0, 0, 0, 0)。

    (0,0,0,0) 只是**数值视图**，不是「屏幕就是零面积」。要判「查得到吗」用
    `virtual_screen_or_none()`——它包在本函数外面，所以替换本函数（测试注入）对判据同样生效。
    """
    u = ctypes.windll.user32
    try:
        l, t = int(u.GetSystemMetrics(76)), int(u.GetSystemMetrics(77))
        w, h = int(u.GetSystemMetrics(78)), int(u.GetSystemMetrics(79))
        if w > 0 and h > 0:
            return (l, t, l + w, t + h)
    except Exception:
        pass
    try:
        ms = monitors()
    except Exception:
        ms = []
    if ms:
        try:
            l = min(m["rect"][0] for m in ms)
            t = min(m["rect"][1] for m in ms)
            r = max(m["rect"][2] for m in ms)
            b = max(m["rect"][3] for m in ms)
        except Exception:
            return (0, 0, 0, 0)
        if r > l and b > t:
            return (l, t, r, b)
    return (0, 0, 0, 0)


def virtual_screen_or_none():
    """虚拟屏并集 (l, t, r, b)；**真的取不到时返回 None**（三态里的 unknown）。

    这就是 `virtual_screen()` 之后不再假装数字的那个视图：零面积/负面积矩形一律当
    unknown —— 那不是一块屏，是「没查到」。整条链上只此一处把「没有矩形」翻成 None，
    判据层（弹窗判据 / in_screen）都从这里拿结论，不许各自再编一个 True 或 False。
    """
    try:
        vs = virtual_screen()
        l, t, r, b = int(vs[0]), int(vs[1]), int(vs[2]), int(vs[3])
    except Exception:
        return None
    return (l, t, r, b) if (r > l and b > t) else None


def monitor_at(x, y):
    """(x,y) 所在的显示器；不在任何屏内返回 None。"""
    for m in monitors():
        l, t, r, b = m["rect"]
        if l <= x < r and t <= y < b:
            return m
    return None


def monitor_for_rect(rect):
    """与 rect 重叠面积最大的显示器；完全不相交时取离 rect 中心最近的一块。"""
    try:
        l, t, r, b = [float(v) for v in rect[:4]]
    except Exception:
        return None
    cx, cy = (l + r) / 2.0, (t + b) / 2.0
    best, best_area = None, 0.0
    ms = monitors()
    for m in ms:
        ml, mt, mr, mb = m["rect"]
        iw = min(r, mr) - max(l, ml)
        ih = min(b, mb) - max(t, mt)
        if iw > 0 and ih > 0 and iw * ih > best_area:
            best, best_area = m, iw * ih
    if best:
        return best
    best_d = None
    for m in ms:
        ml, mt, mr, mb = m["rect"]
        mc = ((ml + mr) / 2.0, (mt + mb) / 2.0)
        d = (mc[0] - cx) ** 2 + (mc[1] - cy) ** 2
        if best_d is None or d < best_d:
            best, best_d = m, d
    return best


def scale_at(x, y):
    """该点的实际上屏缩放（1.0 / 1.25 / 1.5 …）；查不到退 1.0。"""
    m = monitor_at(x, y)
    return float(m["scale"]) if m else 1.0


def scale_for_rect(rect):
    m = monitor_for_rect(rect)
    return float(m["scale"]) if m else 1.0


def in_screen(x, y, margin=0):
    """是否落在虚拟屏内（含副屏与负坐标区）——不要用 0..主屏宽 判。

    三态：True / False / **None（屏幕矩形查不到 = 判不了）**。
    2026-12-13（locate-screen-rect-unknown-flip）：以前这里拿 (0,0,0,0) 走
    `if r <= l or b <= t: return False`，把「没查到」判成「不在屏上」；同一事实在
    弹窗判据 里却是「未知=在屏上」。两处相反结论正好落在「弹窗挡不挡路、点不点下去」
    这个位置上，所以现在显式报 unknown，由上层 fail-closed，不再自己编一个 False。
    """
    vs = virtual_screen_or_none()
    if vs is None:
        return None
    l, t, r, b = vs
    if r <= l or b <= t:
        return None
    return (l - margin) <= x < (r + margin) and (t - margin) <= y < (b + margin)


# ---------------------------------------------------------------- 窗口 / 客户区

def window_rect(hwnd, clamp=False):
    """窗口整幅矩形 (l, t, r, b)，物理像素。

    clamp=False（默认）**不夹 0**：副屏在左/上时窗口坐标本来就可能为负，夹 0 会把落点算错。
    clamp=True 时与虚拟屏求交（只有确实需要「可见部分」的调用方才用）。
    """
    try:
        r = wintypes.RECT()
        if not hwnd or not ctypes.windll.user32.GetWindowRect(int(hwnd), ctypes.byref(r)):
            return None
        box = (int(r.left), int(r.top), int(r.right), int(r.bottom))
        if clamp:
            sl, st, sr, sb = virtual_screen()
            if sr > sl and sb > st:
                box = (max(sl, box[0]), max(st, box[1]), min(sr, box[2]), min(sb, box[3]))
        return box
    except Exception:
        return None


def _point(x, y):
    return wintypes.POINT(int(round(x)), int(round(y)))


def client_origin(hwnd):
    """客户区左上角的屏幕坐标 (x, y)，物理像素；失败返回 None。"""
    try:
        u = ctypes.windll.user32
        pt = _point(0, 0)
        if not u.ClientToScreen(int(hwnd), ctypes.byref(pt)):
            return None
        return (int(pt.x), int(pt.y))
    except Exception:
        return None


def client_rect(hwnd):
    """客户区 (x, y, w, h)：x/y 为屏幕物理坐标，w/h 为物理尺寸；失败返回 None。"""
    try:
        u = ctypes.windll.user32
        rc = wintypes.RECT()
        if not u.GetClientRect(int(hwnd), ctypes.byref(rc)):
            return None
        w, h = int(rc.right - rc.left), int(rc.bottom - rc.top)
        org = client_origin(hwnd)
        if org is None:
            return None
        return (org[0], org[1], w, h)
    except Exception:
        return None


def client_to_screen(hwnd, x, y):
    """客户区像素 → 屏幕物理像素。"""
    try:
        u = ctypes.windll.user32
        pt = _point(x, y)
        if not u.ClientToScreen(int(hwnd), ctypes.byref(pt)):
            return None
        return (int(pt.x), int(pt.y))
    except Exception:
        return None


def screen_to_client(hwnd, x, y):
    """屏幕物理像素 → 客户区像素。"""
    try:
        u = ctypes.windll.user32
        pt = _point(x, y)
        if not u.ScreenToClient(int(hwnd), ctypes.byref(pt)):
            return None
        return (int(pt.x), int(pt.y))
    except Exception:
        return None


def frac_to_px(span, frac):
    """比例 → 像素下标：把 [0,1] 映射到可点范围 [0, span-1]（闭区间）。

    2026-12-06 fix-3（m5）：以前是 int(span*frac) —— frac=1.0 得到 span，正好落在客户区**外** 1px，
    整体还向左偏最多 1px。现在端点落在最后一像素上，中间四舍五入。
    """
    try:
        n = int(span) - 1
        if n < 0:
            n = 0
        f = float(frac)
        if f < 0.0:
            f = 0.0
        elif f > 1.0:
            f = 1.0
        return int(n * f + 0.5)
    except Exception:
        return 0


def rect_point(rect, fx, fy):
    """矩形 (left, top, right, bottom) 内的相对点 → 绝对坐标（比例映射见 frac_to_px）。

    脊髓统 click_in_control 与 --rel 共用这一份，别再在调用点内联 w*fx。
    """
    l, t, r, b = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
    return (l + frac_to_px(max(0, r - l), fx), t + frac_to_px(max(0, b - t), fy))


def rel_to_screen(hwnd, fx, fy):
    """客户区比例 (0..1, 0..1) → 屏幕物理像素；hwnd 无效返回 None。"""
    try:
        u = ctypes.windll.user32
        rc = wintypes.RECT()
        if not u.GetClientRect(int(hwnd), ctypes.byref(rc)):
            return None
        cw, ch = int(rc.right - rc.left), int(rc.bottom - rc.top)
        return client_to_screen(hwnd, frac_to_px(cw, fx), frac_to_px(ch, fy))
    except Exception:
        return None


def dpi_of_window(hwnd):
    """窗口所在屏的 DPI（GetDpiForWindow 优先，退 GetDpiForMonitor，再退 GetDpiForSystem）。"""
    u = ctypes.windll.user32
    try:
        d = int(u.GetDpiForWindow(int(hwnd)))
        if d > 0:
            return d
    except Exception:
        pass
    wr = window_rect(hwnd)
    if wr:
        m = monitor_for_rect(wr)
        if m and m.get("dpi"):
            return int(m["dpi"])
    try:
        return int(u.GetDpiForSystem()) if hasattr(u, "GetDpiForSystem") else 96
    except Exception:
        return 96


def dpi_scale_of_window(hwnd):
    return round(float(dpi_of_window(hwnd)) / 96.0, 4)


# ---------------------------------------------------------------- 网页 CSS ↔ 屏幕

class Viewport(object):
    """CSS→屏幕的换算参数：origin 是视口左上角的**屏幕物理**坐标（float 允许），
    scale 是每 CSS px 对应的物理 px（通常 = dpr）。字段名与 目标._WebVP 对齐（[0]/[1]/.scale）。"""

    __slots__ = ("origin", "scale")

    def __init__(self, origin, scale):
        self.origin = (float(origin[0]), float(origin[1]))
        self.scale = (float(scale[0]), float(scale[1]))

    def __getitem__(self, i):
        return self.origin[i]

    def __len__(self):
        return 2

    def __repr__(self):
        return "Viewport(origin=%r, scale=%r)" % (self.origin, self.scale)


def vp_origin_known(vp):
    """视口原点是否真的已知：origin/rect 里必须是两个数。

    `网页帧.frames` 认不到窗口时给的就是 `origin=[None, None]`（check.origin_known=False）；
    这种帧**不能**当 (0,0) 用 —— 那等于把屏幕左上角当网页原点，落点差一整个窗口原点，
    而且不报错。判绿的地方请用这个函数，别只看没抛异常。
    """
    if vp is None:
        return False
    if isinstance(vp, dict):
        org = vp.get("origin") or vp.get("rect")
    else:
        try:
            org = (vp[0], vp[1])
        except Exception:
            return False
    if not org:
        return False
    try:
        float(org[0])
        float(org[1])
    except Exception:
        return False
    return True


def vp_parts(vp, dpr=1.0):
    """把各种视口写法归一成 (ox, oy, sx, sy)（ox/oy 为屏幕物理）。

    接受：Viewport / 目标._WebVP（序列 + .scale）/ dict{origin|rect, scale} / None（退 dpr、原点 0）。
    注意：origin 取不出数时这里**静默归零**（老行为，兼容），要 fail-closed 先用
    `vp_origin_known(vp)` 或 `css_to_screen(..., strict=True)`。
    """
    dx = dy = float(dpr or 1.0)
    if vp is None:
        return (0.0, 0.0, dx, dy)
    if isinstance(vp, dict):
        org = vp.get("origin") or vp.get("rect") or (0.0, 0.0)
        sc = vp.get("scale") or (dx, dy)
    else:
        org = (vp[0], vp[1])
        sc = getattr(vp, "scale", None) or (dx, dy)
    try:
        ox, oy = float(org[0]), float(org[1])
    except Exception:
        ox, oy = 0.0, 0.0
    try:
        sx, sy = float(sc[0]), float(sc[1])
    except Exception:
        sx = sy = dx
    if sx <= 0:
        sx = dx
    if sy <= 0:
        sy = dy
    return (ox, oy, sx, sy)


def css_to_screen(css_rect, vp, dpr=1.0, strict=False):
    """CSS 矩形 [x, y, w, h] → 屏幕物理矩形 [x, y, w, h]（唯一出口，先乘后取整）。

    strict=True：原点未知（`vp_origin_known` 为假）时返回 None，不许拿 0 顶替。
    默认 False 保持老调用方行为不变。
    """
    if strict and not vp_origin_known(vp):
        return None
    x, y, w, h = [float(v) for v in css_rect[:4]]
    ox, oy, sx, sy = vp_parts(vp, dpr)
    return [int(round(ox + x * sx)), int(round(oy + y * sy)),
            int(round(w * sx)), int(round(h * sy))]


def screen_to_css(x, y, vp, dpr=1.0):
    """屏幕物理点 → CSS 点（css_to_screen 的逆）。"""
    ox, oy, sx, sy = vp_parts(vp, dpr)
    return ((float(x) - ox) / sx, (float(y) - oy) / sy)


# ---------------------------------------------------------------- 提权

def _open_token(pid):
    adv = ctypes.windll.advapi32
    k32 = ctypes.windll.kernel32
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    if pid in (None, 0):
        h = wintypes.HANDLE(-1)   # 伪句柄：当前进程
        proc = None
    else:
        proc = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not proc:
            return None, None, "OpenProcess(%s) 失败 (WinError %s)" % (pid, ctypes.windll.kernel32.GetLastError())
        h = wintypes.HANDLE(proc)
    tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):
        # 2026-12-06 fix-2（m6）：把 WinError 写进 error —— 没有它就没法区分
        # 「ACCESS_DENIED（更高完整性/受保护进程）」和「INVALID_HANDLE（进程正在退出）」。
        _le = ctypes.windll.kernel32.GetLastError()
        if proc:
            k32.CloseHandle(wintypes.HANDLE(proc))
        return None, proc, "OpenProcessToken 失败 (WinError %s)" % _le
    return tok, proc, None


def _close(tok, proc):
    try:
        ctypes.windll.kernel32.CloseHandle(tok)
    except Exception:
        pass
    if proc:
        try:
            ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(proc))
        except Exception:
            pass


def is_elevated(pid=None):
    """判断进程是否管理员 / 完整性级别。pid 为空 = 本进程。

    返回 {pid, elevated, integrity, level, error}；读不到 token 时 elevated/integrity 为 None
    （**不猜**成 False——读不到和不是管理员是两件事）。
    """
    adv = ctypes.windll.advapi32
    adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    adv.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    adv.GetTokenInformation.restype = wintypes.BOOL
    out = {"pid": pid if pid not in (None, 0) else os.getpid(),
           "elevated": None, "integrity": None, "level": None, "error": None, "opened": False}
    tok, proc, err = _open_token(pid)
    if not tok:
        out["error"] = err or "token 不可读"
        return out
    out["opened"] = True
    try:
        need = wintypes.DWORD()
        adv.GetTokenInformation(tok, 20, None, 0, ctypes.byref(need))  # TokenElevation
        if need.value:
            buf = ctypes.create_string_buffer(need.value)
            if adv.GetTokenInformation(tok, 20, buf, need.value, ctypes.byref(need)):
                out["elevated"] = bool(ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0])
        need = wintypes.DWORD()
        adv.GetTokenInformation(tok, 25, None, 0, ctypes.byref(need))  # TokenIntegrityLevel
        if need.value:
            buf = ctypes.create_string_buffer(need.value)
            if adv.GetTokenInformation(tok, 25, buf, need.value, ctypes.byref(need)):
                sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
                cnt = adv.GetSidSubAuthorityCount(sid)[0]
                out["integrity"] = int(adv.GetSidSubAuthority(sid, cnt - 1)[0])
        out["level"] = _IL.get(out["integrity"], str(out["integrity"]))
    except Exception as e:
        out["error"] = str(e)[:120]
    finally:
        _close(tok, proc)
    return out


def elevation_gap(pid=None):
    """目标进程比本进程权限高吗（高 → UIPI 会挡输入，只能报人）。

    判定顺序：
      1) 两边 token 都读得到 → 比完整性级别（目标更高即 blocked）；
      2) **目标 token 读不到**（OpenProcess 被拒：ERROR_ACCESS_DENIED）→ 也按 blocked 处理。
         理由：Medium 进程能打开同档/更低档进程的 token；打不开只说明它是更高完整性或受保护进程，
         而这两种都送不进输入。这不是保守猜测，是 Windows 的实际行为（实测 pid 4 三种访问权全拒）。
         回执里写清楚 evidence，别让人以为「已经确认是管理员」。
      3) 读到了句柄但取 token 失败（进程正在退出）→ 同样**不判放行**：
         返回 blocked=None（need_user=True），由调用方当「判不了」处理——
         2026-12-06 fix-4（m8）：原来是 fail-open（blocked=False = 放行），
         而修 bug 的那几次（round2 act / round3 hover / round4 type,key）漏的都是「没判」，
         所以「查不清」不能等于「放行」。明确放行只发生在两边 token 都读到且目标不更高。
    """
    t = is_elevated(pid)
    s = is_elevated(None)
    ti, si = t.get("integrity"), s.get("integrity")
    blocked, evidence = False, ""
    _err_t = str(t.get("error") or "")
    if ti is not None and si is not None:
        blocked = ti > si
        evidence = "token 可读：目标 %s(%s) vs 本进程 %s(%s)" % (t.get("level"), ti, s.get("level"), si)
    elif ti is None and not t.get("opened"):
        if _err_t.startswith("OpenProcess("):
            blocked = True
            evidence = "OpenProcess 被拒（%s）——Medium 打不开同档进程的 token，故目标是更高完整性或受保护进程" % _err_t
        elif _err_t.startswith("OpenProcessToken") and "(WinError 5)" in _err_t:
            # 2026-12-06 fix-2（m6）：进程能打开、OpenProcessToken 明确 ACCESS_DENIED ——
            # 这和「OpenProcess 就被拒」是同一件事的两种表现（更高完整性 / 受保护 PPL 进程），
            # 以前这里判 blocked=False，两处口径不一致，于是 audiodg / MSPCManagerService 漏判。
            # 只认 WinError 5：WinError 6（句柄失效）多半是进程正在退出，不能拦。
            blocked = True
            evidence = ("OpenProcess 成功但 OpenProcessToken 被拒（%s）——同级进程的 token 是能打开的，"
                        "打不开即更高完整性或受保护（PPL）进程" % _err_t)
    if ti is None and not blocked:
        # 2026-12-06 fix-4（m8）：token 读了但没读到、也不是「打不开」——查不清。
        # 生产路径上真的出现过：进程正在退出、跨会话/受保护进程、随机 pid。
        # 以前这里落到 blocked=False 直接放行；现在标 None（=判不了，不放行）。
        blocked = None
    reason = ""
    if blocked is None:
        reason = ("判不了目标进程 %s 的完整性（%s）：查不清就不放行，需要她本人确认或人工核对"
                  % (t.get("pid"), t.get("error") or "?") + "；本次未动鼠标、未发键")
    elif blocked:
        reason = ("目标进程 %s 的完整性不低于/无法低于本进程（%s）：UIPI 会挡 SendInput/PostMessage，"
                  "坐标对也点不动——需要她本人点，或用管理员身份跑脊髓" % (t.get("pid"), evidence))
    elif ti is None:
        reason = "读不到目标进程 token（%s），但也不是打不开——按未提权处理" % (t.get("error") or "?")
    return {"blocked": blocked, "need_user": bool(blocked is not False), "reason": reason,
            "evidence": evidence, "target": t, "self": s}


def elevation_gate_hwnd(hwnd=0, pid=None):
    """提权闸的**唯一判定入口**（按窗口，或直接给 pid）：拦就给一张拒绝回执，放行给 None。

    返回 None = 放行；返回 dict = 拒绝（ok:false / need_user:true / reason:"elevated_target"
    或 "unknown_elevation"），调用方必须原样透出，不许改写成「已点击」。会驱动键鼠的动作
    （click / drag / act / text / see 点 / 控件点 / type / key）在 run_motor 之前都必须先问这里——
    2026-12-06 fix-2（C2）判据是「改坏这一个函数，所有动作都拦不住」，也就是不许在别处再写一份「比权限」。

    2026-12-06 fix-4（m8）：只有 blocked **明确为 False** 才放行；blocked=True → elevated_target，
    blocked=None（查不清 / pid 读不到 / 判定抛异常）→ unknown_elevation，同样拒绝。
    """
    _hw = int(hwnd or 0)
    try:
        if pid in (None, 0):
            if not hwnd:
                return None
            _p = wintypes.DWORD()
            if not ctypes.windll.user32.GetWindowThreadProcessId(_hw, ctypes.byref(_p)) or not _p.value:
                return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                        "why": "窗口 %s 的 pid 读不到（窗口可能已关闭），判不了目标完整性；本次未动" % _hw,
                        "evidence": "GetWindowThreadProcessId 返回 0", "target": {}, "self_proc": {},
                        "hwnd": _hw, "pid": 0}
            pid = int(_p.value)
        pid = int(pid)
        g = elevation_gap(pid)
    except Exception as _e:
        return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                "why": "提权判定抛异常（%s: %s），判不了就不动；本次未动"
                       % (type(_e).__name__, str(_e)[:120]),
                "evidence": None, "target": {}, "self_proc": {}, "hwnd": _hw, "pid": int(pid or 0)}
    if g and g.get("blocked") is False:
        return None
    if not g:
        g = {"reason": "提权判定没有结果", "evidence": None, "target": {}, "self": {}}
    _b = g.get("blocked")
    return {"ok": False, "need_user": True,
            "reason": ("elevated_target" if _b is True else "unknown_elevation"),
            "why": (g.get("reason") or "目标进程权限高于本进程，UIPI 会挡输入") + "；已拒绝、未动鼠标",
            "evidence": g.get("evidence"), "target": g.get("target"), "self_proc": g.get("self"),
            "hwnd": _hw, "pid": pid}


# ---------------------------------------------------------------- 自检

def _selfcheck():
    info = {"module": os.path.abspath(__file__), "ensure_aware": ensure_aware("pmv2")}
    ms = monitors()
    info["monitor_count"] = len(ms)
    info["monitors"] = ms
    info["virtual_screen"] = list(virtual_screen())
    info["self_elevation"] = is_elevated(None)
    try:
        u = ctypes.windll.user32
        info["get_system_metrics_0_1"] = [int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))]
        info["get_system_metrics_76_79"] = [int(u.GetSystemMetrics(i)) for i in (76, 77, 78, 79)]
    except Exception:
        pass
    print(__import__("json").dumps(info, ensure_ascii=False, indent=1))
    return 0


# ==== 进程身份：pid/hwnd → exe 路径或文件名（唯一实现） ====
# 2026-12-14（债 core-exe-name-clones）：脊髓统 的 `_win_exe_full` / `_win_exe`、进程归属 的 `_pid_exe`
# 各写一遍「GetWindowThreadProcessId → OpenProcess(0x1000) → QueryFullProcessImageNameW」，
# 连 1024 缓冲、PROCESS_QUERY_LIMITED_INFORMATION 都靠复制。这里只留一份，上面那些降成转发/调用。
def pid_of_hwnd(hwnd):
    """hwnd → 属主 pid（取不到回 0）。"""
    try:
        hwnd = int(hwnd or 0)
    except Exception:
        return 0
    if not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def exe_path_of_pid(pid):
    """pid → exe 全路径；取不到（进程已退、权限不够）回空串。"""
    try:
        pid = int(pid or 0)
    except Exception:
        return ""
    if pid <= 0:
        return ""
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        if not k.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(n)):
            return ""
        return buf.value
    finally:
        k.CloseHandle(wintypes.HANDLE(h))


def exe_of_pid(pid):
    """pid → exe 文件名（小写，比对用）。"""
    return os.path.basename(exe_path_of_pid(pid)).lower()


def exe_path_of_hwnd(hwnd):
    return exe_path_of_pid(pid_of_hwnd(hwnd))


def exe_of_hwnd(hwnd):
    return os.path.basename(exe_path_of_hwnd(hwnd)).lower()


def _hwnd_at_point(x, y):
    """某个屏幕点下的顶层窗口（WindowFromPoint + GA_ROOT）。
    只做「谁会被点到」的**定位**；「比权限」仍然只在 elevation_gate_hwnd 一处，别在这儿再写一份。"""
    try:
        u = ctypes.windll.user32
        u.WindowFromPoint.argtypes = [_point(0, 0)]
        u.WindowFromPoint.restype = ctypes.c_void_p
        h = u.WindowFromPoint(_point(int(x), int(y)))
        if not h:
            return 0
        try:
            r = u.GetAncestor(ctypes.c_void_p(h), 2)  # GA_ROOT
        except Exception:
            r = 0
        return int(r or h or 0)
    except Exception:
        return 0


def _cli_gate(argv):
    """`python 坐标.py gate --fg | --hwnd N | --point X Y` —— 给非 Python 的动作入口（动作.ps1 等）
    一个「判一次提权」的 CLI。放行 → {"blocked": false} rc 0；拒绝 → 拒绝回执原样输出 rc 2。
    判据与 Python 内调用完全同一份（都走 elevation_gate_hwnd），不在这里重写比较逻辑。"""
    import json
    hwnd, pid, x, y, how = 0, None, None, None, ""
    i = 0
    while i < len(argv):
        a = argv[i]
        try:
            if a == "--hwnd" and i + 1 < len(argv):
                hwnd, how = int(str(argv[i + 1]), 0), "hwnd"; i += 2; continue
            if a == "--pid" and i + 1 < len(argv):
                pid, how = int(str(argv[i + 1]), 0), "pid"; i += 2; continue
            if a == "--point" and i + 2 < len(argv):
                x, y, how = int(argv[i + 1]), int(argv[i + 2]), "point"; i += 3; continue
            if a == "--fg":
                how = "fg"; i += 1; continue
        except Exception:
            print(json.dumps({"ok": False, "reason": "bad_args", "why": "参数不是数字：%r" % a},
                             ensure_ascii=False))
            return 2
        print(json.dumps({"ok": False, "reason": "bad_args", "why": "不认识的参数：%r" % a},
                         ensure_ascii=False))
        return 2
    ensure_aware("pmv2")
    if how == "point":
        hwnd = _hwnd_at_point(x, y)
        if not hwnd:
            print(json.dumps({"ok": False, "need_user": False, "blocked": False, "reason": "no_window",
                              "why": "点 (%d,%d) 下没有窗口，没有会被输入的进程" % (x, y)},
                             ensure_ascii=False))
            return 0
    elif how == "fg":
        hwnd = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        if not hwnd:
            print(json.dumps({"ok": False, "need_user": True, "blocked": None, "reason": "no_target_window",
                              "why": "没有前台窗口，判不了目标完整性；本次未动"}, ensure_ascii=False))
            return 2
    elif not how:
        print(json.dumps({"ok": False, "reason": "bad_args",
                          "why": "要给 --fg / --hwnd N / --pid N / --point X Y 之一"}, ensure_ascii=False))
        return 2
    d = elevation_gate_hwnd(hwnd, pid=pid)
    if d is None:
        print(json.dumps({"ok": True, "blocked": False, "how": how, "hwnd": int(hwnd or 0),
                          "pid": int(pid or 0)}, ensure_ascii=False))
        return 0
    print(json.dumps(d, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    _argv = sys.argv[1:]
    if _argv and _argv[0] == "gate":
        sys.exit(_cli_gate(_argv[1:]))
    sys.exit(_selfcheck())


@contextlib.contextmanager
def thread_pmv2():
    """临时把**当前线程**抬到 per-monitor v2，退出复位上一档。

    2026-12-14（债 core-dpi-three-sites）：`_ev_rect_of` 与 `_ev_start_target` 原来各写一遍
    `SetThreadDpiAwarenessContext(c_void_p(-4))` + 复位，抬档逻辑一模一样——收成这一处。
    -4 是 DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 的伪句柄；进程级档位归 `坐标.ensure_aware`，
      这里只动当前线程（跨线程无效），也只在「量/反查坐标」这种局部动作用。
    `old` 可能是 0 / 无效句柄，**不能**用 `if old` 判；只要调用返回过就复位。
    """
    u32 = None
    old = None
    try:
        import ctypes as _ct
        u32 = _ct.windll.user32
        old = u32.SetThreadDpiAwarenessContext(_ct.c_void_p(-4))
    except Exception:
        u32 = None
        old = None
    try:
        yield
    finally:
        if u32 is not None and old is not None:
            try:
                import ctypes as _ct2
                u32.SetThreadDpiAwarenessContext(_ct2.c_void_p(old))
            except Exception:
                pass


def root_window_at(x, y):
    """落点最上层的顶层窗口（WindowFromPoint → GetAncestor(GA_ROOT=2)）。
    2026-11-23（t5 F4）：多个弹窗重叠时按 z-order 判「谁真的挡在这儿」，不再按枚举顺序瞎猜。
    取不到（老系统 / 注入环境）返回 None，调用方退回旧口径（凡矩形含点就算挡路，宁可拒不可点错）。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        try:
            # 只设 restype（别设 argtypes：WindowFromPoint 的 argtypes 是进程级全局设置，
            # 设成 wintypes.POINT 会让 window_at 里自己那个 PT 结构体当场 TypeError）
            u.WindowFromPoint.restype = wintypes.HWND
            u.GetAncestor.restype = wintypes.HWND
        except Exception:
            pass
        h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if not h:
            return None
        return int(u.GetAncestor(h, 2) or h)
    except Exception:
        return None


def win_exe_full(hwnd):
    """窗口所属进程的 exe 全路径 + 修改时间 → 身份里的 build。
    为什么需要 build：pid/hwnd 只能证明「这个进程还活着」；exe 被换掉（重装 / 更新 /
    同名替身）时 pid 可能照样对得上，build 会变。返回 (path, pid, mtime)。

    2026-12-14（债 core-exe-name-clones）：取 pid/exe 的实现搬进 坐标（`pid_of_hwnd` /
    `exe_path_of_pid`），这里只剩「加 mtime」这一步。
    """
    import 坐标 as _C
    pid = _C.pid_of_hwnd(hwnd)
    if not pid:
        return "", 0, 0.0
    path = _C.exe_path_of_pid(pid)
    if not path:
        return "", pid, 0.0
    try:
        mt = os.path.getmtime(path)
    except Exception:
        mt = 0.0
    return path, pid, mt
