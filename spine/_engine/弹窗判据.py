# 生成物，勿手改；源=工具/界面反射/弹窗判据.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
r"""弹窗判据.py —— 「这个窗口算不算弹窗 / 该不该挡路」的唯一口径。

背景（2026-12-12，节点 events-dialog-judgement-four-copies）：弹窗判据原来有四份实现，
常量各写各的 ——

  窗口事件.py `_is_dialog`        类别 {#32770, ConsoleWindowClass} + 标题正则 + Console 存活 <3000ms
  脊髓统.py   `POPUP_CLASS/MIN`   只认 #32770 + 可见 + 与屏相交 ≥16px + 尺寸 ≥120 + 白名单
  查弹窗.py   `dialogs()`         只认 #32770 + 可见 + 粗判屏内（-2000 slack）
  突发阻挡.py `enum_dialogs()`    只认 #32770 + 可见 + 同一套粗判屏内

四处的差异是**各自的业务口径**，这里一条都不合并：差别全落成参数，调用点照自己原来的样子传。
本模块只留一份常量口径（类别集合、标题正则、存活阈值 3000 / 120、屏内阈值 16 / 2000）。

约定：
- 本模块不在导入期绑死 `ctypes.windll.user32`，一律调用时现取（测试会替换 ctypes.windll）。
- **屏幕矩形只有一份实现：坐标.virtual_screen_or_none()**。本模块不再自己读
  GetSystemMetrics(76..79)——2026-12-13 之前这里和 坐标.virtual_screen() 各读一遍，
  取不到屏时两边给出**相反**结论（本模块「未知=在屏上」，坐标「未知=不在屏上」），
  正是 locate-screen-rect-unknown-flip 那条债：它落在「弹窗挡不挡路、要不要点下去」上。
- 屏内判定是**三态**：`on` / `off` / `unknown`。未知既不许当成立，也不许当不成立。
  判据层（is_dialog / visible_popups）对 unknown 一律 **fail-closed**（按「可能挡路」处理），
  回执里写 `onscreen_state: "unknown"`；不再静默压成 True，也不许压成 False。
"""
import re

DIALOG_CLASS = "#32770"
CONSOLE_CLASS = "ConsoleWindowClass"
# 窗口事件.py 的类别集合：黑框（ConsoleWindowClass）也算「弹窗」，但另有存活阈值。
DIALOG_CLASSES = (DIALOG_CLASS, CONSOLE_CLASS)
CONSOLE_ALIVE_MS = 3000
DIALOG_TITLE_RE = re.compile(r"错误|警告|无法|失败|确认|提示|请选择|Error|Warning|Failed", re.I)

# 脊髓统.py 的挡路口径：只认标准对话框本体，且有最小尺寸。
POPUP_CLASS = DIALOG_CLASS
POPUP_MIN = 120      # 小于 120x120 的 #32770 多半是进度条/提示条，不当挡路
ONSCREEN_MIN_PX = 16   # 与屏幕相交不足 16px 视同不在屏上
ONSCREEN_SLACK_PX = 2000   # 查弹窗/突发阻挡的粗判：屏幕外 2000px 以内仍算「可能回屏」


# ── 白名单匹配器（三处口径不同，各自显式指定）────────────────────────────────
def wl_exact(title, entries):
    """查弹窗.py 口径：完整标题全等（两边 strip）。"""
    t = (title or "").strip()
    return any(t == (a or "").strip() for a in (entries or ()))


def wl_substr(title, entries):
    """突发阻挡.py 口径：小写子串包含。"""
    t = (title or "").lower()
    return any(a and a.lower() in t for a in (entries or ()))


# ── 屏幕矩形 / 屏内过滤（三态：on / off / unknown）─────────────────────────
ONSCREEN_ON = "on"
ONSCREEN_OFF = "off"
ONSCREEN_UNKNOWN = "unknown"


class _UnknownScreen(object):
    """「这块屏已经问过、确知取不到」的哨兵。

    一次枚举里逐窗口再问一遍屏幕矩形，万一中途读回来不一样，同一份回执就会
    一半 on 一半 unknown。用它把 unknown 这个**结论**冻住（不是缓存读数，是记住「查不到」）。
    """

    def __repr__(self):
        return "<screen unknown>"


UNKNOWN_SCREEN = _UnknownScreen()


def screen_of(screen=None):
    """屏幕矩形 (l, t, r, b) 或 **None(unknown)** —— 本模块取屏的唯一入口。

    - screen 为 None → 问 `坐标.virtual_screen_or_none()`（屏幕矩形唯一实现在那里，
      本模块不再读一遍 GetSystemMetrics(76..79)：同一事实两个模块不许给出相反结论）。
    - screen 已给（list / tuple 都行；坐标 侧返回 tuple）→ 只做类型适配。
    - UNKNOWN_SCREEN → None（本次枚举已经确定查不到，不再重复问）。
    - 零面积 / 负面积矩形（`virtual_screen()` 的数值视图 (0,0,0,0)）一律当 unknown：
      那不是一块真屏，只是「没拿到数字」。
    """
    if screen is UNKNOWN_SCREEN:
        return None
    if screen is not None:
        try:
            l, t, r, b = int(screen[0]), int(screen[1]), int(screen[2]), int(screen[3])
        except Exception:
            return None
        return (l, t, r, b) if (r > l and b > t) else None
    try:
        import 坐标 as _XY
        vs = _XY.virtual_screen_or_none()
    except Exception:
        return None
    if not vs:
        return None
    try:
        l, t, r, b = int(vs[0]), int(vs[1]), int(vs[2]), int(vs[3])
    except Exception:
        return None
    return (l, t, r, b) if (r > l and b > t) else None


def onscreen_state(rect, screen=None, onscreen=None):
    """屏内判定的三态字符串：`on` / `off` / `unknown`（回执里就写这个）。

    判定函数自己抛异常也算 unknown —— 判不了就是判不了，不猜 True 也不猜 False。
    """
    fn = onscreen or onscreen_16
    try:
        v = fn(rect, screen)
    except Exception:
        return ONSCREEN_UNKNOWN
    if v is None:
        return ONSCREEN_UNKNOWN
    return ONSCREEN_ON if v else ONSCREEN_OFF


def onscreen_16(rect, screen=None, min_px=ONSCREEN_MIN_PX):
    """脊髓统.py 口径：与屏幕相交宽高都 ≥16px 才算在屏上。**三态 True/False/None**。

    屏幕未知（取不到屏矩形）或窗口矩形读不出 → None。
    2026-12-13 之前这里是 `return True`（注释写「screen 未知 → True」），而 坐标.in_screen
    对同一事实 `return False`——两处相反结论，所以改成显式报 unknown，由上层 fail-closed。
    """
    if not rect or len(rect) < 4:
        return None
    sc = screen_of(screen)
    if sc is None:
        return None
    l, t, r, b = rect[0], rect[1], rect[2], rect[3]
    iw = min(r, sc[2]) - max(l, sc[0])
    ih = min(b, sc[3]) - max(t, sc[1])
    return bool(iw >= min_px and ih >= min_px)


def onscreen_gross(rect, screen=None, slack=ONSCREEN_SLACK_PX):
    """查弹窗.py / 突发阻挡.py 口径：粗判屏内（零面积不算，屏外 2000px 以内仍算）。

    三态同 onscreen_16：屏幕未知 → None（旧的 `return True` 是本债的另一半）。
    零/负面积矩形仍返回 False —— 那是**事实**：这块矩形什么都不占。
    """
    if not rect or len(rect) < 4:
        return None
    l, t, r, b = rect[0], rect[1], rect[2], rect[3]
    if r <= l or b <= t:
        return False
    sc = screen_of(screen)
    if sc is None:
        return None
    vx, vy = sc[0], sc[1]
    vr, vb = sc[2], sc[3]
    return not (l > vr or t > vb or r < vx - slack or b < vy - slack)


# ── 单个窗口的判据 ─────────────────────────────────────────────────────────
def is_dialog(cls, title, alive_ms=None, rect=None, pid=None, whitelist=(),
              classes=DIALOG_CLASSES, title_re=DIALOG_TITLE_RE,
              console_alive_ms=CONSOLE_ALIVE_MS, min_size=None,
              require_title=False, require_onscreen=False, screen=None,
              onscreen=onscreen_16, whitelist_match=None, details=None):
    """这个窗口算不算弹窗。

    默认参数就是 窗口事件.py 的口径（类别集合 + 标题正则 + Console 存活 <3000ms）；
    别的调用点用参数表达自己那份差异，不要改默认值去「统一」。

    cls/title 为窗口类名与标题；alive_ms 只在 hide/destroy 上有值（show 那一刻还没有存活时长，
    所以 ConsoleWindowClass 的「黑框闪一下」只能在那两条记录上成立）。
    rect 给 [l,t,r,b] 才做尺寸/屏内判定；min_size 与 require_onscreen 各自独立开关。

    require_onscreen 是 **fail-closed**：只有屏内判定**明确 off** 才判否；
    `unknown`（屏矩形查不到）按「可能挡路」算，仍然返回 True ——
    未知不许当过路放行，也不许当它不在屏上。
    details（可选 dict）会拿到 {"onscreen_state": "on"/"off"/"unknown"}，
    要把它写进回执就别再用布尔去猜。
    """
    c = (cls or "").strip()
    t = title or ""
    if whitelist and match_whitelist(t, whitelist, whitelist_match):
        return False
    hit = False
    if c in classes:
        if c == CONSOLE_CLASS and console_alive_ms:
            hit = alive_ms is not None and int(alive_ms) < int(console_alive_ms)
        else:
            hit = True
    if not hit:
        hit = bool(title_re and title_re.search(t))
    if not hit:
        return False
    if require_title and not t.strip():
        return False
    if min_size is not None:
        if not rect or len(rect) < 4:
            return False
        if (rect[2] - rect[0]) < min_size or (rect[3] - rect[1]) < min_size:
            return False
    if require_onscreen or details is not None:
        state = onscreen_state(rect, screen, onscreen)
        if details is not None:
            details["onscreen_state"] = state
        if require_onscreen and state == ONSCREEN_OFF:
            return False
    return True


def match_whitelist(title, whitelist, matcher=None):
    """白名单命中判定；matcher 是调用点自己的口径（默认 strip 全等）。"""
    try:
        return bool((matcher or wl_exact)(title, whitelist))
    except Exception:
        return False   # 判定异常 fail-closed：宁可继续当弹窗挡路，也不许静默放行


# ── 枚举全部可见弹窗 ───────────────────────────────────────────────────────
def visible_popups(classes=(POPUP_CLASS,), whitelist=(), whitelist_match=None,
                   min_size=None, require_title=False, drop_offscreen=True,
                   onscreen=onscreen_16, screen=None, u=None):
    """当前可见的弹窗列表（每项：title/cls/hwnd/pid/rect/foreground/allowed/on_screen/onscreen_state）。

    差异全在参数里：
      脊髓统：classes=(POPUP_CLASS,)、whitelist=白名单、drop_offscreen=False（离屏条目照收，
              屏内由 on_screen / onscreen_state 字段自己说，挡路判定要用到离屏信息）、
              onscreen=onscreen_16
      查弹窗：classes=(POPUP_CLASS,)、drop_offscreen=True、onscreen=onscreen_gross、
              require_title=False（空标题也照收，CLI 要如实列出来）
      突发阻挡：同查弹窗口径（它还要按 drop_offscreen 过滤后才判断挡路）

    屏内是三态：`onscreen_state` 写 on / off / unknown，`on_screen` 是与之同源的
    True / False / None（保留旧字段，别让读 on_screen 的调用点忽然变成读不到）。
    screen 为 None 时走 坐标.virtual_screen_or_none()；取不到 → 逐条 unknown。
    **drop_offscreen 只丢明确 off 的条目**：unknown 照收（未知不许当不在屏上，
    否则「查不到屏」就等于「没有弹窗挡路」——正是本债要堵的那个口子）。
    """
    import ctypes
    from ctypes import wintypes
    u = u or ctypes.windll.user32
    sc = screen_of(screen)
    if sc is None:
        sc = UNKNOWN_SCREEN     # 冻结「查不到」这个结论，别逐窗口重问
    try:
        fg = int(u.GetForegroundWindow() or 0)
    except Exception:
        fg = 0
    out = []
    EP = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(h, l):
        try:
            if not u.IsWindowVisible(h):
                return True
            cbuf = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(h, cbuf, 128)
            cls = cbuf.value
            if cls not in classes:
                return True
            n = u.GetWindowTextLengthW(h)
            title = ""
            if n:
                tbuf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, tbuf, n + 1)
                title = tbuf.value
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            rect = [r.left, r.top, r.right, r.bottom]
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if require_title and not title.strip():
                return True
            if min_size is not None and ((rect[2] - rect[0]) < min_size
                                         or (rect[3] - rect[1]) < min_size):
                return True
            allowed = match_whitelist(title, whitelist, whitelist_match) if whitelist else False
            state = onscreen_state(rect, sc, onscreen)
            on = True if state == ONSCREEN_ON else (False if state == ONSCREEN_OFF else None)
            if drop_offscreen and on is False:
                return True
            out.append({"title": title, "cls": cls, "hwnd": int(h), "pid": pid.value,
                        "rect": rect, "foreground": int(h) == fg,
                        "allowed": allowed, "on_screen": on, "onscreen_state": state})
        except Exception:
            pass
        return True

    u.EnumWindows(EP(cb), 0)
    return out
