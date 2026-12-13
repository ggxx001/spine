# 生成物，勿手改；源=工具/界面反射/落地.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""落地判据：「这段文字到底进没进窗口」只有一种问法。

2026-12-14（P2 act-type-proof-two-standards）：同一次「打字」原先有两套标准——
`动作_本地.human_type` 只证明「剪贴板写进去了、^v 发出去了」（零外部读数，ok:True 与
clipboard_restored:false 可以并存），`序列.py` 的 type 步却要窗口文本真的变了才算落地，
还会补打两次。两边都没错，错在**没人说得清哪一套是判据**。

这里只放判据与最薄的外部读数，不放输入：
  变了(before, after)              —— 文本确实不一样（None/空一律算「没读到」）
  含(did, want, n=8)               —— 想要的字出现在读回文本里（默认只认前 8 字，长文抗截断）
  落定(before, after, want=None)   —— 落地判定的唯一入口：want 给了要「出现」，没给只要求「变了」
  读窗口文本(hwnd)                 —— 窗口自述 + 子控件自述（WM_GETTEXT，跨进程可读，不改控件）

调用方分层不变：动作层负责「发」，判据归验证方；动作层能拿到目标窗口时也可以自己问一次，
但回执里必须写清 landed 是 True/False 还是 None（None＝没验，不是绿）。
"""

import ctypes

WM_GETTEXT = 0x000D
WM_GETTEXTLEN = 0x000E
GW_CHILD = 5
GW_HWNDNEXT = 2

WANT_N = 8


def 变了(before, after):
    """文本真的变了。after 为 None/"" ＝ 没读到东西，不算变（读空不能当证据）。"""
    if not after:
        return False
    return after != (before or "")


def 含(did, want, n=WANT_N):
    """想要的字出现在读回文本里。n>0 只认前 n 字（长文会被控件的读取长度截断）。"""
    w = str(want or "")
    if n and n > 0:
        w = w[:n]
    if not w:
        return False
    return w in (did or "")


def 落定(before, after, want=None):
    """落地判定唯一入口。want 给了＝要求那段字出现；没给＝只要求文本变了。"""
    if not 变了(before, after):
        return False
    return 含(after, want) if want else True


def _wm_text(hwnd):
    try:
        u = ctypes.windll.user32
        n = int(u.SendMessageW(ctypes.c_void_p(int(hwnd)), WM_GETTEXTLEN, 0, 0))
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(int(n) + 2)
        u.SendMessageW(ctypes.c_void_p(int(hwnd)), WM_GETTEXT, int(n) + 1, buf)
        return buf.value or ""
    except Exception:
        return ""


def _children(hwnd, cap=64):
    out = []
    try:
        u = ctypes.windll.user32
        h = int(u.GetWindow(ctypes.c_void_p(int(hwnd)), GW_CHILD))
        while h and len(out) < cap:
            out.append(h)
            h = int(u.GetWindow(ctypes.c_void_p(h), GW_HWNDNEXT))
    except Exception:
        pass
    return out


def 读窗口文本(hwnd):
    """窗口 + 子控件的自述文本拼起来（外部读数，不读任何回执）。hwnd=0 返回 ""。"""
    if not hwnd:
        return ""
    parts = []
    t = _wm_text(hwnd)
    if t:
        parts.append(t)
    for ch in _children(hwnd):
        t = _wm_text(ch)
        if t:
            parts.append(t)
    return "\n".join(parts)


def 等落定(hwnd, before, want=None, secs=0.6, every=0.1):
    """轮询到落地就返回 (True, 文本)；到点没落返回 (False, 最后一次读到的文本)。

    没有 hwnd 时返回 (None, "")——「验不了」和「没落地」必须分开，别让 None 冒充 False。
    """
    if not hwnd:
        return None, ""
    import time
    end = time.time() + float(secs)
    last = ""
    while time.time() < end:
        time.sleep(every)
        last = 读窗口文本(hwnd)
        if 落定(before, last, want):
            return True, last
    return False, last
