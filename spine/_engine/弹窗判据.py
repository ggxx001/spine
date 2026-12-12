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
- 取不到屏幕矩形（老系统 / 注入环境 / 假 user32）时，屏内过滤按「未知=在屏上」处理：
  宁可多报一个弹窗，也不把真弹窗静默滤掉。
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


# ── 屏幕矩形 / 屏内过滤（两个口径）──────────────────────────────────────────
def screen_rect(u=None):
    """虚拟屏（多显示器合起来）物理像素矩形 [l,t,r,b]；取不到返回 None。"""
    try:
        import ctypes
        u = u or ctypes.windll.user32
        x, y = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        if w <= 0 or h <= 0:
            return None
        return [x, y, x + w, y + h]
    except Exception:
        return None


def onscreen_16(rect, screen=None, min_px=ONSCREEN_MIN_PX):
    """脊髓统.py 口径：与屏幕相交宽高都 ≥16px 才算在屏上；screen 未知 → True。"""
    if not rect or len(rect) < 4:
        return False
    if not screen:
        return True
    l, t, r, b = rect[0], rect[1], rect[2], rect[3]
    iw = min(r, screen[2]) - max(l, screen[0])
    ih = min(b, screen[3]) - max(t, screen[1])
    return iw >= min_px and ih >= min_px


def onscreen_gross(rect, screen=None, slack=ONSCREEN_SLACK_PX):
    """查弹窗.py / 突发阻挡.py 口径：粗判屏内（零面积不算，屏外 2000px 以内仍算）。"""
    if not rect or len(rect) < 4:
        return False
    l, t, r, b = rect[0], rect[1], rect[2], rect[3]
    if r <= l or b <= t:
        return False
    if not screen:
        return True
    vx, vy = screen[0], screen[1]
    vr, vb = screen[2], screen[3]
    return not (l > vr or t > vb or r < vx - slack or b < vy - slack)


# ── 单个窗口的判据 ─────────────────────────────────────────────────────────
def is_dialog(cls, title, alive_ms=None, rect=None, pid=None, whitelist=(),
              classes=DIALOG_CLASSES, title_re=DIALOG_TITLE_RE,
              console_alive_ms=CONSOLE_ALIVE_MS, min_size=None,
              require_title=False, require_onscreen=False, screen=None,
              onscreen=onscreen_16, whitelist_match=None):
    """这个窗口算不算弹窗。

    默认参数就是 窗口事件.py 的口径（类别集合 + 标题正则 + Console 存活 <3000ms）；
    别的调用点用参数表达自己那份差异，不要改默认值去「统一」。

    cls/title 为窗口类名与标题；alive_ms 只在 hide/destroy 上有值（show 那一刻还没有存活时长，
    所以 ConsoleWindowClass 的「黑框闪一下」只能在那两条记录上成立）。
    rect 给 [l,t,r,b] 才做尺寸/屏内判定；min_size 与 require_onscreen 各自独立开关。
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
    if require_onscreen and not onscreen(rect, screen):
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
    """当前可见的弹窗列表（每项：title/cls/hwnd/pid/rect/foreground/allowed/on_screen）。

    差异全在参数里：
      脊髓统：classes=(POPUP_CLASS,)、whitelist=白名单、drop_offscreen=False（离屏条目照收，
              屏内由 on_screen 字段自己说，挡路判定要用到离屏信息）、onscreen=onscreen_16
      查弹窗：classes=(POPUP_CLASS,)、drop_offscreen=True、onscreen=onscreen_gross、
              require_title=False（空标题也照收，CLI 要如实列出来）
      突发阻挡：同查弹窗口径（它还要按 drop_offscreen 过滤后才判断挡路）
    screen 为 None 时现取；取不到时屏内过滤按「未知=在屏上」处理。
    """
    import ctypes
    from ctypes import wintypes
    u = u or ctypes.windll.user32
    screen = screen if screen is not None else screen_rect(u)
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
            on = bool(onscreen(rect, screen))
            if drop_offscreen and not on:
                return True
            out.append({"title": title, "cls": cls, "hwnd": int(h), "pid": pid.value,
                        "rect": rect, "foreground": int(h) == fg,
                        "allowed": allowed, "on_screen": on})
        except Exception:
            pass
        return True

    u.EnumWindows(EP(cb), 0)
    return out
