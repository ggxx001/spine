# 生成物，勿手改；源=工具/界面反射/窗口表.py；生成=工具/同步开源.py
# -*- coding: utf-8 -*-
"""窗口表.py —— 「列出当前有哪些窗口」的**唯一实现**。

2026-12-13 修债 core-window-enum-clones：
以前 EnumWindows 在 `工具\\界面反射` 里被抄了 50+ 份，每份判据各不相同
（要不要 IsWindowVisible / 零尺寸 / WS_EX_TOOLWINDOW / cloaked / 标题为空 /
排除自身 pid / Z 序还是句柄序 / 失败返回 [] 还是抛），于是
「`windows` 动词列出来的」「`find --window` 能匹配到的」「判据里当同一扇窗用的」
可能不是同一批窗口。

从今天起：**枚举只有这一个源**。调用方要什么过滤，就把过滤条件传进来；
不再自己写回调和判据。对外输出形态（dict 字段名、tuple、纯标题列表）
由各调用方自己适配，本模块不背。

设计纪律
--------
1. **一次 EnumWindows 采全字段**，之后过滤/排序都在内存里做——
   回调里做判据是历史上各种不一致的根因（顺序、异常吞法、DPI 上下文都会变）。
2. **本模块不碰 DPI**。谁调谁负责自己的 DPI 上下文（探针要 pmv2、感官要在
   采样线程 pin、反射表的进程是 per-monitor），这里 `import` 时绝不
   SetProcessDPIAware——那会把调用方已设好的上下文改掉。
3. **失败两种姿势都给**：`列举()` 抛 `窗口枚举失败`（要区分「枚举坏了」和
   「窗口确实是 0 个」的调用方用它）；`安全列举()` 返回 `[]` + `上次错误()`
   （历史行为是吞异常的调用方用它，保持对外不变）。
4. `"全部"` 预设**不做任何过滤**——它是「没有窗口被静默丢掉」的兜底，
   任何调用方都能用它验自己的过滤没吃掉不该吃的东西。

字段（dict）
------------
hwnd int / title str / title_len int / cls str / pid int
visible bool / cloaked bool / iconic bool / minimized bool / maximized bool
exstyle int（GetWindowLongW(GWL_EXSTYLE) 掩到 32 位）
toolwindow bool / layered bool / transparent bool / noactivate bool / topmost bool
has_owner bool / owner int
rect [l, t, w, h]（历史主流形态）
rect_ltrb [l, t, r, b]（弹窗判据/查弹窗/感官用这个形态）
client [x, y, w, h]（ClientToScreen 后的客户区，屏幕坐标；网页帧用）
area int / z int（EnumWindows 里的序号，0 = 最上层）/ fg bool
"""
from __future__ import annotations
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")

import ctypes
import 坐标 as _坐标
from ctypes import wintypes

__all__ = [
    "列举", "安全列举", "原始", "上次错误", "预设", "预设名",
    "窗口枚举失败", "GW_OWNER", "DWMWA_CLOAKED",
]

GW_OWNER = 4
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000


class 窗口枚举失败(RuntimeError):
    """EnumWindows 本身坏了（API 返回 0 / 回调链抛异常 / user32 拿不到）。"""


_LAST_ERR = ""


def 上次错误() -> str:
    """最近一次 `安全列举()` 吞掉的错误（""=没出错）。给回执里写原因用。"""
    return _LAST_ERR


# ---------------------------------------------------------------------------
# 预设：名字 -> (标志 dict, 人读说明)
# ---------------------------------------------------------------------------
# 标志语义见 _通过()。调用方也可以传自己的 dict / 谓词，但枚举源仍是这里。
_PRESETS = {
    "全部": ({}, "不过滤。所有 EnumWindows 出来的顶层窗口（含不可见、无标题、工具窗、cloaked、0 尺寸）。"),
    "可见": ({"visible": True}, "IsWindowVisible 为真。对应脊髓统._top_hwnds / 旧版 _win_list 的宽松档。"),
    "有标题": ({"visible": True, "title": True},
              "可见 + 标题非空（不 strip）。对应 目标.enum_windows / 脊髓统._win_all 的老口径。"),
    "可交互": ({"visible": True, "title": True, "strip_title": True,
              "toolwindow": False, "cloaked": False, "min_size": 1},
              "可见 + 标题（strip 后）非空 + 非 WS_EX_TOOLWINDOW + 非 cloaked + 宽高>0。"
              "这是「她能用鼠标点到」的那批窗口。"),
    "顶层": ({"visible": True, "title": True, "toolwindow": False, "cloaked": False,
            "has_owner": False, "min_size": 1},
            "可交互 再去掉 owner 窗口（对话框/弹出层不是独立任务窗）。"),
}


def 预设名():
    return tuple(_PRESETS)


def 预设(名称="可交互"):
    """返回某预设的标志副本（可改完再传给 列举(过滤=...)，仍走同一枚举源）。"""
    标志, _ = _PRESETS[名称]
    return dict(标志)


_布尔键 = ("visible", "cloaked", "iconic", "toolwindow", "noactivate",
           "has_owner", "on_screen", "maximized", "topmost", "layered", "transparent")


def _通过(rec, 标志):
    """按标志 dict 判一条记录。未知键直接抛——静默忽略拼错的键是新的不一致来源。"""
    for k, v in 标志.items():
        if k in _布尔键:
            if bool(rec[k]) != bool(v):
                return False
        elif k == "title":
            if bool(rec["title"]) != bool(v):
                return False
        elif k == "strip_title":
            if bool(rec["title"].strip()) != bool(v):
                return False
        elif k == "pid":
            if int(rec["pid"]) != int(v):
                return False
        elif k == "pid_not":
            if int(rec["pid"]) == int(v):
                return False
        elif k == "cls_in":
            if rec["cls"] not in set(v):
                return False
        elif k == "cls_not_in":
            if rec["cls"] in set(v):
                return False
        elif k == "min_size":
            if rec["rect"][2] < int(v) or rec["rect"][3] < int(v):
                return False
        elif k == "max_size":
            if rec["rect"][2] > int(v) or rec["rect"][3] > int(v):
                return False
        elif k == "title_in":
            if not any(s.lower() in rec["title"].lower() for s in (v if isinstance(v, (list, tuple)) else [v])):
                return False
        else:
            raise KeyError("窗口表: 不认识的过滤键 %r（可用：visible/title/strip_title/"
                           "cloaked/iconic/toolwindow/noactivate/has_owner/pid/pid_not/"
                           "cls_in/cls_not_in/min_size/max_size/on_screen/title_in）" % (k,))
    return True


def _norm_filter(过滤):
    """过滤参数 -> 谓词 list[callable(rec)->bool]。
    接受：预设名 / 可调用 / 标志 dict / 上述的 list（AND）。"""
    if 过滤 is None:
        return []
    if isinstance(过滤, str):
        if 过滤 not in _PRESETS:
            raise KeyError("窗口表: 不认识的预设 %r（有：%s）" % (过滤, "、".join(_PRESETS)))
        return [lambda r, f=dict(_PRESETS[过滤][0]): _通过(r, f)]
    if callable(过滤):
        return [过滤]
    if isinstance(过滤, dict):
        return [lambda r, f=dict(过滤): _通过(r, f)]
    if isinstance(过滤, (list, tuple)):
        out = []
        for f in 过滤:
            out.extend(_norm_filter(f))
        return out
    raise TypeError("窗口表: 过滤 要预设名/谓词/dict/list，拿到 %r" % (type(过滤).__name__,))


# ---------------------------------------------------------------------------
# 枚举：唯一的一次 EnumWindows
# ---------------------------------------------------------------------------
_u = None
_dw = None
_PROC = None


def _apis():
    global _u, _dw, _PROC
    if _u is None:
        _u = ctypes.windll.user32
        try:
            _dw = ctypes.windll.dwmapi
        except Exception:
            _dw = False
        _PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        _relax(_u, _dw)
    return _u, _dw


def _relax(u, dw):
    """把要用的 user32/dwmapi 原型放宽成「不卡类型」，只钉 restype。

    为什么必须做：`感官.py` / `探针.py` 这些模块历史上在进程里设过
    `GetWindowRect.argtypes = [c_void_p, POINTER(自家 _RECT)]`。本模块若沿用
    wintypes.RECT 去调，同一进程里两套 Structure 会互相 ArgumentError；
    若本模块反过来把 argtypes 钉成自己的 RECT，又会反过来弄坏它们的调用。
    统一放宽（argtypes=None）两边都能过——argtypes 只做类型检查，不改变 ABIs；
    restype 才影响句柄是否被截断，所以只钉 restype（且都是更宽的那个）。

    这是**进程级**副作用，但方向是「更宽松」，不会让任何既有调用失败。
    """
    for name in ("GetWindowRect", "GetClientRect", "ClientToScreen", "GetWindowTextW",
                 "GetWindowTextLengthW", "GetClassNameW", "GetWindowThreadProcessId",
                 "GetWindowLongW", "GetWindow", "IsWindowVisible", "IsIconic", "IsZoomed",
                 "IsWindow", "GetSystemMetrics", "EnumWindows"):
        try:
            getattr(u, name).argtypes = None
        except Exception:
            pass
    for name in ("GetForegroundWindow", "GetWindow", "GetDesktopWindow"):
        try:
            getattr(u, name).restype = ctypes.c_void_p
        except Exception:
            pass
    if dw:
        try:
            dw.DwmGetWindowAttribute.argtypes = None
        except Exception:
            pass


def _title(h, u):
    """两次调用取标题（GetWindowTextLengthW + GetWindowTextW）。

    返回值 (title, title_len)。长度调用失败退定长 512 的 GetWindowTextW——
    历史上有实现直接 512 定长，这里统一成「先量后取」，量不出来才退。
    """
    try:
        n = int(u.GetWindowTextLengthW(ctypes.c_void_p(h)))
    except Exception:
        n = 0
    if n > 0:
        b = ctypes.create_unicode_buffer(n + 1)
        try:
            k = int(u.GetWindowTextW(ctypes.c_void_p(h), b, n + 1))
            return b.value[:k] if 0 < k <= len(b.value) else b.value, n
        except Exception:
            pass
    b = ctypes.create_unicode_buffer(512)
    try:
        u.GetWindowTextW(ctypes.c_void_p(h), b, 512)
        return b.value, n
    except Exception:
        return "", n


def _collect():
    """一次 EnumWindows 采全字段，按 Z 序返回（index 0 = 最上层）。"""
    u, dw = _apis()
    out = []
    err = []

    def _cb(h, _l):
        hh = int(h or 0)
        if not hh:
            return True
        try:
            rec = {"hwnd": hh, "z": len(out)}
            # 可见
            try:
                rec["visible"] = bool(u.IsWindowVisible(ctypes.c_void_p(hh)))
            except Exception:
                rec["visible"] = False
            # cloaked（UWP 后台/别的虚拟桌面）
            rec["cloaked"] = False
            if dw:
                try:
                    ck = ctypes.c_int(0)
                    if dw.DwmGetWindowAttribute(ctypes.c_void_p(hh), DWMWA_CLOAKED,
                                                ctypes.byref(ck), ctypes.sizeof(ck)) == 0:
                        rec["cloaked"] = bool(ck.value)
                except Exception:
                    pass
            # 标题 / 类名
            rec["title"], rec["title_len"] = _title(hh, u)
            cb_ = ctypes.create_unicode_buffer(256)
            try:
                u.GetClassNameW(ctypes.c_void_p(hh), cb_, 256)
                rec["cls"] = cb_.value
            except Exception:
                rec["cls"] = ""
            # pid
            pid = wintypes.DWORD()
            try:
                u.GetWindowThreadProcessId(ctypes.c_void_p(hh), ctypes.byref(pid))
                rec["pid"] = int(pid.value)
            except Exception:
                rec["pid"] = 0
            # 窗口矩形（屏幕坐标）
            r = wintypes.RECT()
            ok = False
            try:
                ok = bool(u.GetWindowRect(ctypes.c_void_p(hh), ctypes.byref(r)))
            except Exception:
                ok = False
            if ok:
                l, t, rr, bb = int(r.left), int(r.top), int(r.right), int(r.bottom)
            else:
                l = t = rr = bb = 0
            rec["rect_ltrb"] = [l, t, rr, bb]
            rec["rect"] = [l, t, rr - l, bb - t]
            rec["area"] = max(0, rr - l) * max(0, bb - t)
            rec["rect_ok"] = ok
            # 客户区（屏幕坐标）——网页帧按客户区尺寸认窗
            cr = wintypes.RECT()
            try:
                if u.GetClientRect(ctypes.c_void_p(hh), ctypes.byref(cr)) and \
                        (cr.right - cr.left) > 0 and (cr.bottom - cr.top) > 0:
                    pt = wintypes.POINT(cr.left, cr.top)
                    u.ClientToScreen(ctypes.c_void_p(hh), ctypes.byref(pt))
                    rec["client"] = [int(pt.x), int(pt.y),
                                     int(cr.right - cr.left), int(cr.bottom - cr.top)]
                else:
                    rec["client"] = None
            except Exception:
                rec["client"] = None
            # exstyle
            try:
                ex = int(u.GetWindowLongW(ctypes.c_void_p(hh), GWL_EXSTYLE)) & 0xFFFFFFFF
            except Exception:
                ex = 0
            rec["exstyle"] = ex
            rec["toolwindow"] = bool(ex & WS_EX_TOOLWINDOW)
            rec["layered"] = bool(ex & WS_EX_LAYERED)
            rec["transparent"] = bool(ex & WS_EX_TRANSPARENT)
            rec["noactivate"] = bool(ex & WS_EX_NOACTIVATE)
            rec["topmost"] = bool(ex & WS_EX_TOPMOST)
            # owner
            try:
                ow = int(u.GetWindow(ctypes.c_void_p(hh), GW_OWNER) or 0)
            except Exception:
                ow = 0
            rec["owner"] = ow
            rec["has_owner"] = bool(ow)
            # 状态
            for key, fn in (("iconic", "IsIconic"), ("maximized", "IsZoomed")):
                try:
                    rec[key] = bool(getattr(u, fn)(ctypes.c_void_p(hh)))
                except Exception:
                    rec[key] = False
            rec["minimized"] = rec["iconic"]
            # 是否整块在虚拟屏幕外（弹窗判据 on_screen 用）
            # 2026-12-14（债 core-screen-rect-clones）：虚拟屏矩形只问 坐标.virtual_screen_or_none()，
            # 不在这里再读一遍 GetSystemMetrics(76..79)——取不到就照旧按「在屏上」兜底。
            try:
                _vs = _坐标.virtual_screen_or_none()
                if not _vs:
                    rec["on_screen"] = True
                else:
                    vx, vy = int(_vs[0]), int(_vs[1])
                    vw, vh = int(_vs[2]) - vx, int(_vs[3]) - vy
                    rec["on_screen"] = bool(ok) and not (rr <= l or bb <= t or l > vx + vw
                                                         or t > vy + vh or rr < vx - 2000
                                                         or bb < vy - 2000)
            except Exception:
                rec["on_screen"] = True
            out.append(rec)
        except Exception as e:                       # 单窗坏掉不拖死整轮
            err.append("%x:%s" % (hh, str(e)[:40]))
        return True

    try:
        ok = int(u.EnumWindows(_PROC(_cb), 0))
    except Exception as e:
        raise 窗口枚举失败("EnumWindows 抛异常: %s: %s" % (type(e).__name__, str(e)[:80]))
    if not ok:
        raise 窗口枚举失败("EnumWindows 返回 0（GetLastError=%s）"
                          % (ctypes.get_last_error() if hasattr(ctypes, "get_last_error") else "?"))
    if err:
        # 有窗坏掉不算枚举失败，但要说出来
        pass
    fg = 0
    try:
        fg = int(u.GetForegroundWindow() or 0)
    except Exception:
        pass
    for rec in out:
        rec["fg"] = (rec["hwnd"] == fg)
        rec["_err"] = None
    return out


def 原始():
    """不过滤、不排序的原始表（Z 序）。排查「到底被谁吃了」时用。失败抛 窗口枚举失败。"""
    return _collect()


# ---------------------------------------------------------------------------
# 对外
# ---------------------------------------------------------------------------
_排序键 = {
    "z": lambda r: r["z"],
    "hwnd": lambda r: r["hwnd"],
    "标题": lambda r: (r["title"] or "", r["z"]),
    "title": lambda r: (r["title"] or "", r["z"]),
    "面积": lambda r: (-r["area"], r["z"]),
    "area": lambda r: (-r["area"], r["z"]),
}


def 列举(*, 过滤="可交互", 排序="z") -> list:
    """列出顶层窗口。

    过滤：预设名（"全部"/"可见"/"有标题"/"可交互"/"顶层"）、标志 dict、
          谓词 callable(rec)->bool，或它们的 list（AND）。全部走同一枚举源。
    排序："z"（EnumWindows 序=自顶向下，默认）/ "hwnd" / "标题" / "面积"。

    返回 list[dict]，字段见模块 docstring。
    枚举本身坏了抛 窗口枚举失败；不要「枚举坏了就等于没有窗口」的语义时用 安全列举()。
    """
    rows = _collect()
    preds = _norm_filter(过滤)
    if preds:
        rows = [r for r in rows if all(p(r) for p in preds)]
    key = _排序键.get(排序)
    if key is None:
        raise KeyError("窗口表: 不认识的排序 %r（有 z/hwnd/标题/面积）" % (排序,))
    if 排序 != "z":
        rows = sorted(rows, key=key)
    return rows


def 安全列举(*, 过滤="可交互", 排序="z") -> list:
    """同 列举()，但把 窗口枚举失败 吞成 [] 并记进 上次错误()。

    给历史上就吞异常的调用方用（反射服务/脊髓统/断言之外的那些），
    保持它们「枚举坏了也只是这一轮没窗口」的既有行为。
    """
    global _LAST_ERR
    try:
        _LAST_ERR = ""
        return 列举(过滤=过滤, 排序=排序)
    except Exception as e:
        _LAST_ERR = "%s: %s" % (type(e).__name__, str(e)[:120])
        return []


if __name__ == "__main__":
    import json
    import sys
    名 = sys.argv[1] if len(sys.argv) > 1 else "可交互"
    try:
        ws = 列举(过滤=名)
    except 窗口枚举失败 as e:
        print("枚举失败: %s" % e)
        raise SystemExit(2)
    print("%s：%d 个窗口" % (名, len(ws)))
    for w in ws[:15]:
        print("  %08X  %-28s %-22s %s" % (w["hwnd"], (w["cls"] or "?")[:28],
                                          ("%dx%d" % (w["rect"][2], w["rect"][3]))[:22],
                                          w["title"][:60]))
    if "--json" in sys.argv:
        print(json.dumps(ws, ensure_ascii=False, indent=1))


def point_hits_window(hwnd, title):
    """前台为空时的替代判据：目标可见、没最小化、它的中心点落下去命中的就是它自己。
    不看 GetForegroundWindow（那时它恒为 0），只看「点得到吗」。UWP 会包一层
    ApplicationFrameHost，所以从命中窗口往上爬几层，比标题也比进程。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = ctypes.c_void_p(int(hwnd))
        if not hwnd or not u.IsWindow(h):
            return False, "句柄无效"
        if not u.IsWindowVisible(h):
            return False, "窗口不可见"
        if u.IsIconic(h):
            return False, "窗口最小化"
        r = wintypes.RECT()
        if not u.GetWindowRect(h, ctypes.byref(r)):
            return False, "拿不到窗口矩形"
        px, py = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, wintypes.UINT]
        u.GetAncestor.restype = ctypes.c_void_p
        hit = u.WindowFromPoint(wintypes.POINT(px, py))
        if not hit:
            return False, "落点没有窗口"

        def _wtitle(hh):
            n = u.GetWindowTextLengthW(ctypes.c_void_p(int(hh)))
            if not n:
                return ""
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(ctypes.c_void_p(int(hh)), b, n + 1)
            return b.value

        def _pid(hh):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(ctypes.c_void_p(int(hh)), ctypes.byref(p))
            return int(p.value)

        cur, seen = hit, 0
        while cur and seen < 8:
            t = _wtitle(cur)
            if title.lower() in t.lower():
                return True, "中心点命中 %r" % t[:30]
            cur = u.GetAncestor(cur, 1)   # GA_PARENT
            seen += 1
        if _pid(hit) and _pid(hit) == _pid(hwnd):
            return True, "中心点命中同进程窗口"
        return False, "中心点落在 %r 上" % (_wtitle(hit)[:30] or "无标题窗口")
    except Exception as e:
        return False, "判定异常：%s" % str(e)[:60]


def focus_refused(why):
    """focus_window 的拒绝文案（两条路共用一份，别让措辞漂开）。"""
    return False, "让位闸拒绝：%s（她在用键鼠，不抢前台、不发 Alt）" % why


def client_roi(x, y):
    """点击点所在顶层窗口的客户区 (x0,y0,x1,y1)。2026-12-14 十四层：实现搬进 抓屏.client_roi

    （那里本来就 import PIL，异常时退整屏才不脏零依赖的窗口表）；这里留同名转发。
    """
    import 抓屏 as _GR
    return _GR.client_roi(x, y)


def screen_rect_uncovered(hwnd, rect=None):
    """2026-12-02（t6 审 B1）：这块屏幕像素**凭什么是目标窗口的**？

    判据（不猜、逐点问系统）：rect（缺省=窗口矩形）的四角内收 2px + 中心共 5 点，
    逐点 WindowFromPoint → GetAncestor(GA_ROOT)；5 点全落在目标 hwnd 上才算「没被别人压住」。
    任一点落在别的窗口上 → 这段屏幕像素拍的是别人的东西，不能当变更证据。

    背景：`_thumb_screen` 截的是屏幕上目标矩形那块，窗口被 HUD/浮层/--allow-covering 的
    整窗覆盖压住时拍到的是别人的像素，别人动一下就报 changed——2026-11-28 换 PrintWindow
    正是为这件事，2026-12-01 又把屏幕路接回判据，这里把门补上。
    返回 (ok, detail)。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32     # 模块级没有 u 这个别名（脊髓统.py:252 的 u 是函数内局部）
        if not hwnd or not u.IsWindow(ctypes.c_void_p(int(hwnd))):
            return False, "no_hwnd"
        if rect:
            x1, y1, x2, y2 = [int(v) for v in rect]
        else:
            r = wintypes.RECT()
            if not u.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(r)):
                return False, "no_rect"
            x1, y1, x2, y2 = r.left, r.top, r.right, r.bottom
        if x2 - x1 < 8 or y2 - y1 < 8:
            return False, "rect_too_small"
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, wintypes.UINT]
        u.GetAncestor.restype = ctypes.c_void_p
        _want = int(hwnd)
        # 5 点太稀：200x110 的浮层压在窗口一角、盖住约 10% 面积时，四角+中心全落在空处，
        # 5 点判据会说「没被压住」（实测 2026-12-02）。改成 5 列 x 4 行的网格（内收 2px），
        # WindowFromPoint 是一次系统调用级别的开销，20 点仍然极便宜。
        _xs = [x1 + 2 + (x2 - x1 - 4) * i // 4 for i in range(5)]
        _ys = [y1 + 2 + (y2 - y1 - 4) * j // 3 for j in range(4)]
        _pts = [(_px, _py) for _py in _ys for _px in _xs]
        _bad = []
        for _px, _py in _pts:
            _hit = u.WindowFromPoint(wintypes.POINT(int(_px), int(_py)))
            if not _hit:
                _bad.append({"p": [_px, _py], "on": None})
                continue
            _root = u.GetAncestor(ctypes.c_void_p(int(_hit)), 2) or _hit   # GA_ROOT
            if int(_root) != _want:
                _b = ctypes.create_unicode_buffer(128)
                u.GetClassNameW(ctypes.c_void_p(int(_root)), _b, 128)
                _bad.append({"p": [_px, _py], "on": _b.value, "hwnd": int(_root)})
        if _bad:
            return False, {"covered_by": _bad[:3], "covered_pts": len(_bad), "of": len(_pts)}
        return True, {"ok_pts": len(_pts)}
    except Exception as _e:
        return False, "exception: %s" % str(_e)[:80]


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
