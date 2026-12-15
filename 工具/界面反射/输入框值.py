# -*- coding: utf-8 -*-
"""输入框当前值：UIA ValuePattern 优先，退回 WM_GETTEXT / 子控件文本。

2026-12-14（core-monolith-scope-creep 十层）：从 脊髓统.py 整段搬来（_uia + _read_input_value），
逻辑一字未改。搬的理由：它只依赖 uiautomation 与 ctypes，不碰 argv、不碰跨动词全局。
脊髓统 里留同名转发，调用点未动。
"""
import ctypes
from ctypes import wintypes


def uia():
    import uiautomation as _ua
    _ua.SetGlobalSearchTimeout(0.8)
    return _ua


# 函数体里原来写的是 `_uia()`（脊髓统里的私有名），改名后留个别名，逻辑一字不改。
_uia = uia


def _hwnd_pid(hwnd):
    """句柄 → 进程 pid。搬出来时这一处依赖 脊髓统._hwnd_pid，改成直接问 坐标（同一实现的叶子）。"""
    try:
        import 坐标 as _XY
        return int(_XY.pid_of_hwnd(int(hwnd)) or 0)
    except Exception:
        return 0


def read_input_value(hwnd, max_len=4096, pid=None):
    """读输入框「原值」，用于 type 追加判据（2026-12-11 假红判据）。

    与 _read_ui_text 的区别：这里把「空字符串」当有效值返回（"", 证据），
    只有真读不到才返回 (None, 原因)——追加判据缺原值时不许写绿。
    顺序（2026-12-11 起，聚焦控件优先）：聚焦控件（与目标窗口同进程 + 祖先/IsChild 链命中）
          → 目标本身若是 EDIT/RichEdit → 目标窗口里唯一的 EDIT/RichEdit 子窗；每个候选依次试
          UIA ValuePattern/TextPattern → WM_GETTEXT → GetWindowTextW。任一候选读到即返回。
          2026-12-11（review-3 m2）：聚焦通道拿不到证据、且窗口里有 ≥2 个 Edit/RichEdit
          子窗时返回 (None, "ambiguous_input…")——不再按枚举顺序猜第一个（双 EDIT 窗会读成
          地址栏 URL 或空地址栏，前者假红、后者 `_base=""` 天然绿）。
          2026-12-11（review-2 m6）：文档原来还写着「→ 跨进程焦点兜底」，但代码里那句 append
          只在 _foc_ok 已为真时才可能执行＝死代码（前面已 append 过），承诺的兜底从不存在，
          一并删掉；跨进程焦点不进候选池（宁可读不到，也不拿别人的字当原值）。
    """
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = int(hwnd or 0)
    # 2026-12-11（review-1 C1/C2）：原值必须取自「聚焦的那个输入框」。
    # 第一通道直接读聚焦控件对象——浏览器里 UIA 输入框常常没有 NativeWindowHandle，
    # 只走 hwnd 永远读不到（复审已实测 _read_ui_text 的聚焦控件能读到文本）。
    _foc = 0
    try:
        _fc = _uia().GetFocusedControl()
        _foc = int(getattr(_fc, "NativeWindowHandle", 0) or 0)
        _fct = str(getattr(_fc, "ControlTypeName", "") or "")
        _ok_fc = _fc is not None and _fct in ("EditControl", "DocumentControl")
        if _ok_fc and h:
            # 聚焦控件必须属于目标窗口（用 UIA 顶层控件比对，浏览器多进程按 pid 比会误判）
            try:
                _tlh = int(getattr(_fc.GetTopLevelControl(), "NativeWindowHandle", 0) or 0)
                if _tlh:
                    _ok_fc = (_tlh == h)
                elif _foc:
                    # 2026-12-11（review-2 m7②）：顶层控件没有 hwnd（浏览器/UWP 常见）时，
                    # 旧代码直接放过——等于「拿不到证据就默认是自己的」。改成按 hwnd 链核对：
                    # 聚焦控件根窗口必须就是目标，或它是目标的子窗；两条都不成立就不采信。
                    _root_f = int(u.GetAncestor(int(_foc), 2) or 0)
                    _ok_fc = bool(_root_f == h or bool(u.IsChild(h, int(_foc))))
                else:
                    _ok_fc = False
            except Exception:
                _ok_fc = False
        if _ok_fc:
            try:
                _v0 = _fc.GetValuePattern().Value
                if _v0 is not None:
                    return str(_v0)[:max_len], "focused/valuepattern"
            except Exception:
                pass
            try:
                _t0 = _fc.GetTextPattern().GetText(max_len)
                if _t0 is not None:
                    return str(_t0)[:max_len], "focused/textpattern"
            except Exception:
                pass
    except Exception:
        _fc = None
    # 第二通道起按 hwnd 读：只在「能证明这个框就是目标的输入框」时才读。
    # 2026-12-11（review-3 m2，升格必修）：旧实现聚焦通道拿不到证据时，把 top 和 EnumChildWindows
    # 顺序里的第一个 EDIT 直接当原值——浏览器这类「地址栏 + 网页输入框」同进程双 EDIT 窗会读成
    # 地址栏 URL（假红），或读成空地址栏 → _base="" → 追加判据天然绿（假绿）。
    # 兜底顺序固定为：①聚焦控件（同进程 + 祖先/IsChild 链命中目标；UIA 顶层 hwnd 第一通道判过）；
    # ②目标本身就是 EDIT/RichEdit；③目标窗口恰好只有一个 EDIT/RichEdit 子窗（唯一，不是猜）；
    # ④≥2 个子窗且聚焦定位不到 → 返回 None/ambiguous_input，让 type 走「缺原值→未验证」。
    _foc_ok = bool(_foc) and bool(u.IsWindow(_foc))
    if _foc_ok and h:
        # 聚焦控件必须和目标窗口同进程，才算「这个窗口的输入框」；跨进程的焦点（如浏览器
        # 地址栏抢焦点）直接不进候选池，免得把别的程序的文本当原值（review-2 m6：没有兜底）。
        try:
            if _hwnd_pid(_foc) != _hwnd_pid(h):
                _foc_ok = False
        except Exception:
            pass
    _foc_chain_ok = False
    if _foc_ok and h:
        # 同进程还不够：它必须真的挂在目标窗口下（根窗口就是目标，或它是目标的子窗）。
        try:
            _root_f2 = int(u.GetAncestor(int(_foc), 2) or 0)
            _foc_chain_ok = bool(_root_f2 == h or bool(u.IsChild(h, int(_foc))))
        except Exception:
            _foc_chain_ok = False
    _h_is_edit = False
    try:
        _cn_h = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(int(h), _cn_h, 128)
        _h_is_edit = ("Edit" in _cn_h.value) or ("RichEdit" in _cn_h.value)
    except Exception:
        _h_is_edit = False
    _kids = []
    if h and u.IsWindow(h):
        try:
            _cb = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _walk(ch, _l):
                try:
                    _cn = ctypes.create_unicode_buffer(128)
                    u.GetClassNameW(ch, _cn, 128)
                    if ("Edit" in _cn.value) or ("RichEdit" in _cn.value):
                        _kids.append(int(ch))
                except Exception:
                    pass
                return True
            u.EnumChildWindows(h, _cb(_walk), 0)
        except Exception:
            pass
    cands = []
    if _foc_chain_ok:
        cands.append(("focused", _foc))
    if _h_is_edit and all(_v != h for _k, _v in cands):
        cands.append(("top", h))
    if len(_kids) == 1 and all(_v != _kids[0] for _k, _v in cands):
        cands.append(("child", _kids[0]))
    if not cands:
        if len(_kids) >= 2:
            return None, ("ambiguous_input：目标窗口有 %d 个 Edit/RichEdit 子窗（%s），"
                          "聚焦通道没拿到「同进程 + 祖先链」证据，按枚举顺序取第一个可能读错框；"
                          "先把光标放进要写的框再跑" % (
                              len(_kids), ",".join("%d" % _k for _k in _kids[:5])))
        return None, "no_input_hwnd"
    for _kind, _h in cands:
        try:
            import uiautomation as auto
            _prev_to = getattr(auto, "TIME_OUT_SECOND", None)
            try:
                auto.SetGlobalSearchTimeout(0.4)
                c = auto.ControlFromHandle(_h)
                if c is not None and c.ControlTypeName in ("EditControl", "DocumentControl"):
                    try:
                        v = c.GetValuePattern().Value
                        if v is not None:
                            return str(v)[:max_len], "valuepattern/" + _kind
                    except Exception:
                        pass
                    try:
                        t = c.GetTextPattern().GetText(max_len)
                        if t is not None:
                            return str(t)[:max_len], "textpattern/" + _kind
                    except Exception:
                        pass
            finally:
                try:
                    # 2026-12-11（review-1 m3）：全局搜索超时只在本次读数内生效，读完恢复。
                    auto.SetGlobalSearchTimeout(_prev_to if _prev_to is not None else 10)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            _cn = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(_h, _cn, 128)
            if "Edit" not in _cn.value and "RichEdit" not in _cn.value:
                continue
            n = int(u.SendMessageW(wintypes.HWND(_h), 0x000E, 0, 0))   # WM_GETTEXTLENGTH
            b = ctypes.create_unicode_buffer(max(1, n + 1))
            u.SendMessageW(wintypes.HWND(_h), 0x000D, n + 1, b)        # WM_GETTEXT
            return str(b.value or "")[:max_len], "wm_gettext:" + _cn.value + "/" + _kind
        except Exception:
            pass
        try:
            n2 = int(u.GetWindowTextLengthW(wintypes.HWND(_h)))
            b2 = ctypes.create_unicode_buffer(max(1, n2 + 1))
            u.GetWindowTextW(wintypes.HWND(_h), b2, n2 + 1)
            _cn2 = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(_h, _cn2, 128)
            if "Edit" in _cn2.value or "RichEdit" in _cn2.value:
                return str(b2.value or "")[:max_len], "getwindowtext:" + _cn2.value + "/" + _kind
        except Exception:
            pass
    return None, "read_failed"


# 2026-12-14 core-monolith-scope-creep 第二十五层：从 脊髓统 搬来。
def control_text_lines(hwnd):
    """读一个窗口（或它的 EDIT 子控件）当前的正文，按行返回。C4：nonce 要在动作后
    由被点对象自己写出来——这里读的就是它，不是判据自己编的行。跨进程 GetWindowText 读不到，
    先走 UIA ValuePattern，再退回 SendMessage(WM_GETTEXT)。"""
    import ctypes
    from ctypes import wintypes
    h = int(hwnd or 0)
    if not h:
        return []
    txt = None
    try:
        import uiautomation as auto
        auto.SetGlobalSearchTimeout(0.6)
        c = auto.ControlFromHandle(h)
        if c is not None:
            try:
                txt = c.GetValuePattern().Value
            except Exception:
                txt = None
            if not txt:
                try:
                    txt = c.GetTextPattern().GetText(2000) or None
                except Exception:
                    txt = None
            if not txt and c.ControlTypeName in ("EditControl", "DocumentControl"):
                txt = c.Name or None
    except Exception:
        txt = None
    if txt is None:
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            # 跨进程 EDIT：GetWindowTextW 拿不到其他进程控件的正文（返回空），必须走 WM_GETTEXT。
            # 2026-12-05（节点 4182 C4）：UIA 偶尔读不到（ControlFromHandle 返 None）时，
            # 这里原来退回 GetWindowTextW → 恒空 → 回执写成「没读到任何一行」，把真写过的行判丢了。
            n = int(u.SendMessageW(wintypes.HWND(h), 0x000E, 0, 0))   # WM_GETTEXTLENGTH
            if n > 0:
                b = ctypes.create_unicode_buffer(n + 1)
                u.SendMessageW(wintypes.HWND(h), 0x000D, n + 1, b)    # WM_GETTEXT
                txt = b.value or None
            if txt is None:
                n2 = int(u.GetWindowTextLengthW(wintypes.HWND(h)))
                b2 = ctypes.create_unicode_buffer(n2 + 1)
                u.GetWindowTextW(wintypes.HWND(h), b2, n2 + 1)
                txt = b2.value or None
        except Exception:
            txt = None
    return [ln for ln in str(txt or "").splitlines()]
