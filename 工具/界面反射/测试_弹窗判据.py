# -*- coding: utf-8 -*-
r"""测试_弹窗判据.py —— A（events-dialog-judgement-four-copies）的验收用例。

验的是「四份实现收成一份之后，四处原来的差异一个都没变」：
  1) 判真/判假：#32770 短命弹窗、ConsoleWindowClass 弹窗（<3000ms）判真；普通记事本窗口判假。
  2) 四处调用点各给一条读数：窗口事件._is_dialog / 脊髓统._dialogs_visible /
     查弹窗.dialogs / 突发阻挡.enum_dialogs —— 改前改后一致（本文件里的期望值就是改前读数）。
  3) 差异确实落在参数上：脊髓统照收离屏条目（on_screen=False），查弹窗/突发阻挡用粗判把离屏滤掉，
     空标题 #32770 谁都不额外过滤（查弹窗要如实列出来）。

全程用假 user32（自己造的窗口表），不起真窗口、不发键、不点鼠标、不读她的界面。
用法：python 测试_弹窗判据.py     退出码 0 = 全过。
"""
import ctypes
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 弹窗判据 as B   # noqa: E402

FAILS = []
NOTES = []


def ck(name, got, want):
    if got == want:
        print("  ok   %s = %r" % (name, got))
    else:
        msg = "%s: got %r, want %r" % (name, got, want)
        print("  FAIL " + msg)
        FAILS.append(msg)


def note(name, value):
    print("  ..   %s = %r" % (name, value))
    NOTES.append((name, value))


# ── 假 user32：一张窗口表，够 弹窗判据.visible_popups 用 ────────────────────
class _F:
    """可赋 argtypes/restype 的假函数（真调用点会往 getattr 出来的东西上写这两个属性）。"""

    def __init__(self, fn):
        self.fn = fn
        self.argtypes = None
        self.restype = None

    def __call__(self, *a, **k):
        return self.fn(*a, **k)


class _Any:
    """兜底：任何属性都是「返回 0 的假函数」。"""

    def __getattr__(self, _n):
        return _F(lambda *a, **k: 0)


class FakeU32:
    """假 user32。wins: [{'hwnd','cls','title','rect','pid','visible'}]"""

    def __init__(self, wins, fg=0, screen=(0, 0, 1920, 1080)):
        self.wins = list(wins)
        self.fg = fg
        self.screen = screen

    def _w(self, h):
        # 2026-12-14 债 tst-dialog-offscreen-cases-red：窗口表._collect 把句柄裹成
        # ctypes.c_void_p 再传进来（`u.IsWindowVisible(ctypes.c_void_p(hh))`），
        # 直接 int(c_void_p) 会抛 TypeError 被吞掉 → 每个窗口都查不到 → 过滤后为空。
        if hasattr(h, "value"):
            h = h.value or 0
        for w in self.wins:
            if int(w["hwnd"]) == int(h or 0):
                return w
        return None

    @staticmethod
    def _obj(ref):
        """byref(obj) 传进来是 CArgObject，真正的结构在 ._obj 上。"""
        return getattr(ref, "_obj", ref)

    # —— 枚举与查询 ——
    def EnumWindows(self, cb, extra):
        for w in list(self.wins):
            if not cb(int(w["hwnd"]), 0):
                break
        return 1

    def IsWindowVisible(self, h):
        w = self._w(h)
        return bool(w and w.get("visible", True))

    def GetClassNameW(self, h, buf, n):
        w = self._w(h)
        buf.value = (w["cls"] if w else "")[: max(0, n - 1)]
        return len(buf.value)

    def GetWindowTextLengthW(self, h):
        w = self._w(h)
        return len(w["title"]) if w else 0

    def GetWindowTextW(self, h, buf, n):
        w = self._w(h)
        buf.value = ((w["title"] if w else "")[: max(0, n - 1)])
        return len(buf.value)

    def GetWindowRect(self, h, ref):
        w = self._w(h)
        l, t, r2, b = (w["rect"] if w else (0, 0, 0, 0))
        rect = self._obj(ref)
        rect.left, rect.top, rect.right, rect.bottom = int(l), int(t), int(r2), int(b)
        return 1

    def GetWindowThreadProcessId(self, h, ref):
        w = self._w(h)
        p = self._obj(ref)
        p.value = int(w.get("pid", 0)) if w else 0
        return 1

    def GetForegroundWindow(self):
        return int(self.fg)

    def GetSystemMetrics(self, i):
        x, y, r, b = self.screen
        return {76: x, 77: y, 78: r - x, 79: b - y}.get(int(i), 0)

    # —— 兜底（判据用不到，但别的调用点可能摸）——
    def __getattr__(self, _n):
        return _F(lambda *a, **k: 0)


class FakeWindll:
    def __init__(self, u32):
        self.user32 = u32
        self.shcore = _Any()
        self.kernel32 = _Any()
        self.gdi32 = _Any()

    def __getattr__(self, _n):
        return _Any()


class fake_windll:
    """临时把 ctypes.windll 换成假的；退出还原（真 windll 别的会话还在用）。

    2026-12-14 债 tst-dialog-offscreen-cases-red：只换 `ctypes.windll` 不够——`窗口表._apis()`
    把 user32 缓存进 `_u`，`查弹窗.u` / `突发阻挡.u` 在 import 时就抓了真 user32。
    于是这条 fixture 下 `窗口表.列举` 枚举的是**真桌面**，hwnd 513/514 根本不在里面，
    「查弹窗 / 突发阻挡 的离屏粗判」两条用例永远 got 0。现在进作用域时连缓存一起换掉
    （`窗口表._u/_dw/_PROC` 置 None 让它重新取，已 import 模块的 `u` 直接指向假表），
    退出时逐项还原——判据代码一行没改，只是 fixture 真的喂到了它调的那份 user32。
    """

    _CACHED = ("窗口表", "查弹窗", "突发阻挡", "弹窗判据", "脊髓统")

    def __init__(self, u32):
        self.fake = FakeWindll(u32)
        self.old = None
        self.saved = []

    def __enter__(self):
        self.old = ctypes.windll
        ctypes.windll = self.fake
        wt = sys.modules.get("窗口表")
        if wt is not None:
            for attr in ("_u", "_dw", "_PROC"):
                if hasattr(wt, attr):
                    self.saved.append((wt, attr, getattr(wt, attr)))
                    setattr(wt, attr, None)
        for name in self._CACHED:
            m = sys.modules.get(name)
            if m is not None and hasattr(m, "u"):
                self.saved.append((m, "u", m.u))
                m.u = self.fake.user32
        return self.fake

    def __exit__(self, *a):
        ctypes.windll = self.old
        for m, attr, val in reversed(self.saved):
            setattr(m, attr, val)
        return False


# 一张表同时覆盖四处的口径差异：
#  0x201 标准对话框、有标题、在屏内、是前台
#  0x202 标准对话框、**空标题**、**离屏**（右下屏外）、尺寸 100x100（<120，脊髓统不当挡路）
#  0x203 黑框（ConsoleWindowClass）——只有 窗口事件 认它
#  0x204 普通记事本窗口
HW_DLG, HW_DLG_OFF, HW_CON, HW_TXT = 0x201, 0x202, 0x203, 0x204
WINS = [
    {"hwnd": HW_DLG, "cls": "#32770", "title": "保存修改？",
     "rect": (100, 100, 500, 300), "pid": 111, "visible": True},
    {"hwnd": HW_DLG_OFF, "cls": "#32770", "title": "",
     "rect": (2000, 1500, 2100, 1600), "pid": 222, "visible": True},
    {"hwnd": HW_CON, "cls": "ConsoleWindowClass", "title": "",
     "rect": (0, 0, 800, 600), "pid": 333, "visible": True},
    {"hwnd": HW_TXT, "cls": "Notepad", "title": "无标题 - 记事本",
     "rect": (0, 0, 900, 700), "pid": 444, "visible": True},
]


def case_is_dialog():
    print("[1] 弹窗判据.is_dialog 判真/判假（默认参数 = 窗口事件口径）")
    ck("#32770 短命弹窗(300ms)", B.is_dialog("#32770", "", 300), True)
    ck("#32770 有标题长命", B.is_dialog("#32770", "保存修改？", None), True)
    ck("ConsoleWindowClass 500ms", B.is_dialog("ConsoleWindowClass", "", 500), True)
    ck("ConsoleWindowClass 5000ms（超阈值不判真）", B.is_dialog("ConsoleWindowClass", "", 5000), False)
    ck("ConsoleWindowClass 5000ms 但标题命中正则", B.is_dialog("ConsoleWindowClass", "错误", 5000), True)
    ck("记事本窗口判假", B.is_dialog("Notepad", "无标题 - 记事本", None), False)
    ck("记事本窗口标题含「失败」照判真（原正则口径）", B.is_dialog("Notepad", "打开失败", 1000), True)
    ck("白名单命中判假", B.is_dialog("#32770", "保存修改？", 300, whitelist=("保存修改？",)), False)
    ck("min_size=120 时 100x100 不算挡路",
       B.is_dialog("#32770", "x", None, rect=[0, 0, 100, 100], min_size=B.POPUP_MIN,
                   classes=(B.POPUP_CLASS,)), False)
    ck("min_size=120 时 140x140 算挡路",
       B.is_dialog("#32770", "x", None, rect=[0, 0, 140, 140], min_size=B.POPUP_MIN,
                   classes=(B.POPUP_CLASS,)), True)
    ck("常量口径单份", (B.POPUP_CLASS, B.POPUP_MIN, B.CONSOLE_ALIVE_MS), ("#32770", 120, 3000))


def case_window_event():
    print("[2] 窗口事件._is_dialog（四处之①）")
    import 窗口事件 as W
    ck("窗口事件.DIALOG_CLASSES", tuple(W.DIALOG_CLASSES), ("#32770", "ConsoleWindowClass"))
    ck("窗口事件.DIALOG_TITLE_RE 与判据同一份", W.DIALOG_TITLE_RE is B.DIALOG_TITLE_RE, True)
    ck("_is_dialog #32770", W._is_dialog("#32770", "", 200), True)
    ck("_is_dialog Console 500ms", W._is_dialog("ConsoleWindowClass", "x", 500), True)
    ck("_is_dialog Console 3000ms（不小于阈值）", W._is_dialog("ConsoleWindowClass", "x", 3000), False)
    ck("_is_dialog 记事本", W._is_dialog("Notepad", "无标题 - 记事本", None), False)


def case_spine():
    print("[3] 脊髓统._dialogs_visible（四处之②：照收离屏、≥120、白名单）")
    import 脊髓统 as S
    old_wl = S._popup_allow_list
    S._popup_allow_list = lambda: ["保存修改？"]      # 只打桩读白名单，不碰 弹窗白名单.json
    try:
        with fake_windll(FakeU32(WINS, fg=HW_DLG)):
            rows = S._dialogs_visible()
    finally:
        S._popup_allow_list = old_wl
    hw = sorted(r["hwnd"] for r in rows)
    ck("脊髓统 收几条（含离屏，不含黑框/记事本）", hw, [HW_DLG, HW_DLG_OFF])
    by = {r["hwnd"]: r for r in rows}
    ck("脊髓统 前台标记", by[HW_DLG]["foreground"], True)
    ck("脊髓统 离屏条目 on_screen", by[HW_DLG_OFF]["on_screen"], False)
    ck("脊髓统 屏内条目 on_screen", by[HW_DLG]["on_screen"], True)
    ck("脊髓统 白名单 allowed", by[HW_DLG]["allowed"], True)
    ck("脊髓统 未命中白名单 allowed", by[HW_DLG_OFF]["allowed"], False)
    # 白名单判定抛异常时不许静默放行（t7 F2 的 fail-closed）
    old_m = S._wl_match
    S._wl_match = lambda t, s: (_ for _ in ()).throw(RuntimeError("boom"))
    S._popup_allow_list = lambda: ["保存修改？"]
    try:
        with fake_windll(FakeU32([WINS[0]], fg=HW_DLG)):
            rows2 = S._dialogs_visible()
    finally:
        S._wl_match = old_m
        S._popup_allow_list = old_wl
    ck("白名单判定异常仍算弹窗（fail-closed）", [r["allowed"] for r in rows2], [False])


def case_chadanchuang():
    print("[4] 查弹窗.dialogs（四处之③：只认 #32770 + 粗判屏内，输出 4 键）")
    import 查弹窗 as C
    with fake_windll(FakeU32(WINS, fg=HW_DLG)):
        rows = C.dialogs()
    ck("查弹窗 条数（离屏被粗判滤掉）", len(rows), 1)
    ck("查弹窗 hwnd", [r["hwnd"] for r in rows], [HW_DLG])
    ck("查弹窗 键集不变", sorted(rows[0].keys()), ["cls", "hwnd", "rect", "title"])
    # 空标题不算「无标题所以滤掉」：把那张离屏的空标题框搬到屏内试试
    inside = [dict(WINS[1], rect=(10, 10, 110, 110))]
    with fake_windll(FakeU32(inside)):
        rows2 = C.dialogs()
    ck("查弹窗 空标题照列（100x100 也不滤）", [(r["hwnd"], r["title"]) for r in rows2], [(HW_DLG_OFF, "")])


def case_tufazudang():
    print("[5] 突发阻挡.enum_dialogs（四处之④：同粗判屏内 + 按钮文字）")
    import 突发阻挡 as D
    old_b = D._buttons
    D._buttons = lambda h: ["确定"]
    try:
        with fake_windll(FakeU32(WINS, fg=HW_DLG)):
            rows = D.enum_dialogs()
    finally:
        D._buttons = old_b
    ck("突发阻挡 条数（离屏被粗判滤掉）", len(rows), 1)
    ck("突发阻挡 hwnd", [r["hwnd"] for r in rows], [HW_DLG])
    ck("突发阻挡 键集不变", sorted(rows[0].keys()),
       ["buttons", "cls", "hwnd", "pid", "rect", "title"])
    ck("突发阻挡 按钮文字仍由本模块取", rows[0]["buttons"], ["确定"])


def case_visible_popups_params():
    print("[6] 差异落在参数上（同一张窗口表，三种调用口径的读数）")
    u = FakeU32(WINS, fg=HW_DLG)
    spine = B.visible_popups(classes=(B.POPUP_CLASS,), whitelist=(), drop_offscreen=False,
                             onscreen=B.onscreen_16, screen=[0, 0, 1920, 1080], u=u)
    gross = B.visible_popups(classes=(B.POPUP_CLASS,), drop_offscreen=True,
                             onscreen=B.onscreen_gross, screen=[0, 0, 1920, 1080], u=u)
    every = B.visible_popups(classes=B.DIALOG_CLASSES, drop_offscreen=False, u=u)
    note("drop_offscreen=False（脊髓统）", [r["hwnd"] for r in spine])
    note("drop_offscreen=True（查弹窗/突发阻挡）", [r["hwnd"] for r in gross])
    note("classes=DIALOG_CLASSES（窗口事件口径）", [r["hwnd"] for r in every])
    ck("脊髓统口径含离屏", [r["hwnd"] for r in spine], [HW_DLG, HW_DLG_OFF])
    ck("粗判口径滤掉离屏", [r["hwnd"] for r in gross], [HW_DLG])
    ck("窗口事件口径含黑框", [r["hwnd"] for r in every], [HW_DLG, HW_DLG_OFF, HW_CON])


def main():
    for fn in (case_is_dialog, case_window_event, case_spine, case_chadanchuang,
               case_tufazudang, case_visible_popups_params):
        try:
            fn()
        except Exception as e:  # 单条崩了也要把整轮跑完，否则看不出全貌
            import traceback
            traceback.print_exc()
            FAILS.append("%s 抛异常: %r" % (fn.__name__, e))
    print()
    if FAILS:
        print("FAIL %d 条：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        return 1
    print("PASS 全部用例通过（弹窗判据 + 四处调用点读数）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
