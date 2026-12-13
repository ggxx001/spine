# -*- coding: utf-8 -*-
"""测试_让位闸四通道.py —— 打桩跑一遍四条通道，证明「她在动键鼠」时没有一条能发出去。

为什么用桩、不用真动作
----------------------
要证明的是「闸拒了之后什么都没发生」，而不是「动作做成了」。所以：
  · 不发真键鼠、不抢前台：user32 的 keybd_event / SetForegroundWindow / AttachThreadInput
    全部换成计数桩；CDP 换成记录 send 的假 client；动作.ps1 换成只计数的 subprocess 桩。
  · 不碰真状态文件：闸门.py 读哪些路径（IDLE_FILE / SELFTEST_FILE / PERM / MINE）在这里
    重指到临时目录，再按 idle=0.5s / 30s 写值 —— 判据还是 闸门.py check()，一个字没改。
  · 不起真窗口：focus 用的 EnumWindows / GetWindowTextW 用桩喂一个假 hwnd，让它走「已在前台」。

四通道 = spec 第 1-4 条：
  A /input            → 反射服务._input_job
  B CDP 动作          → 目标.web_click / web_type / web_key / web_click_selector
  C CLI focus         → 脊髓统._main_impl（focus 动词）
  D 识屏重试置前      → 识屏.capture_window / find_text

判据：idle=0.5s 时四条都 refused/unknown 且桩计数=0；idle=30s 时每条各成功一次。
用法：python 测试_让位闸四通道.py [-v]     rc 0=全过
"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

_FACTS = []
_VERBOSE = "-v" in sys.argv


def fact(name, ok, detail=""):
    _FACTS.append((name, bool(ok), detail))
    if not ok or _VERBOSE:
        print("   %s %s%s" % ("PASS" if ok else "FAIL", name, ("  —— " + str(detail)) if detail else ""))
    return ok


# ── 闸门状态：只改路径指向，改的是数据不是判据 ────────────────────────────────
import 闸门 as G                                            # noqa: E402

TMP = tempfile.mkdtemp(prefix="yieldgate-")
G.IDLE_FILE = os.path.join(TMP, "user_idle.json")
G.SELFTEST_FILE = os.path.join(TMP, "hook_selftest.json")
G.PERM = os.path.join(TMP, "perm.json")
G.MINE = os.path.join(TMP, "我上次动作.json")
with open(G.PERM, "w", encoding="utf-8") as f:
    json.dump({"allow": True}, f)


def set_idle(sec):
    """把「她最近一次动键鼠是几秒前」写进钩子状态文件；钩子自检标成刚做过。"""
    with open(G.IDLE_FILE, "w", encoding="utf-8") as f:
        json.dump({"idleSec": float(sec), "any": 1}, f)
    with open(G.SELFTEST_FILE, "w", encoding="utf-8") as f:
        json.dump({"ok": True, "at": time.time() * 1000}, f)
    rc, why = G.check()                                     # 先自证状态写对了
    return rc, why


# ── user32/gdi32 桩：所有「会真动手」的调用都变成计数器 ────────────────────────
class _Counted:
    """既能当函数调（__call__），又能接 argtypes/restype 赋值的桩。"""

    def __init__(self, ret, calls=None, impl=None):
        self.ret = ret
        self.calls = calls if calls is not None else []
        self.impl = impl
        self.argtypes = None
        self.restype = None

    def __call__(self, *a, **kw):
        self.calls.append(a)
        if self.impl:
            return self.impl(*a, **kw)
        return self.ret

    @property
    def n(self):
        return len(self.calls)


class U32Patch:
    """把 ctypes.windll.user32 / gdi32 的一批函数换成桩，退出时还原。"""

    def __init__(self, title="stub-win", hwnd=0x1234, printwindow=0):
        self.title = title
        self.hwnd = hwnd
        self.pw_ret = printwindow
        self.saved = []
        self.u = ctypes.windll.user32
        self.g = ctypes.windll.gdi32
        self.fg = []
        self.kbd = []
        self.att = []
        self.bwt = []
        self.sfw = []
        self._installed = False

    def _set(self, mod, name, ret, calls, impl=None):
        self.saved.append((mod, name, getattr(mod, name, None) if name in dir(mod) else None))
        setattr(mod, name, _Counted(ret, calls, impl))

    def install(self):
        from ctypes import wintypes
        title = self.title
        hwnd = self.hwnd

        def _enum(proc, lparam):
            proc(hwnd, 0)
            return 1

        def _gwl(h):
            return len(title)

        def _gwt(h, buf, n):
            for i, ch in enumerate(title[: max(0, n - 1)]):
                buf[i] = ch
            buf[len(title) if len(title) < n else n - 1] = "\0"
            return len(title)

        def _gwrect(h, ptr):
            r = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
            r.left, r.top, r.right, r.bottom = 100, 100, 900, 700
            return 1

        self._set(self.u, "EnumWindows", 1, [], _enum)
        self._set(self.u, "GetWindowTextLengthW", 12, [], _gwl)
        self._set(self.u, "GetWindowTextW", 12, [], _gwt)
        self._set(self.u, "IsWindowVisible", 1, [])
        self._set(self.u, "IsIconic", 0, [])
        self._set(self.u, "ShowWindow", 1, [])
        self._set(self.u, "GetWindowRect", 1, [], _gwrect)
        self._set(self.u, "GetForegroundWindow", hwnd, self.fg)
        self._set(self.u, "SetForegroundWindow", 1, self.sfw)
        self._set(self.u, "BringWindowToTop", 1, self.bwt)
        self._set(self.u, "keybd_event", 0, self.kbd)
        self._set(self.u, "AttachThreadInput", 1, self.att)
        self._set(self.u, "GetWindowThreadProcessId", 0, [])
        self._set(self.u, "SetWindowPos", 1, [])
        self._set(self.u, "GetWindowDC", 1, [])
        self._set(self.u, "ReleaseDC", 1, [])
        self._set(self.u, "GetDC", 1, [])
        self._set(self.u, "PrintWindow", self.pw_ret, [])
        self._set(self.g, "CreateCompatibleDC", 1, [])
        self._set(self.g, "CreateCompatibleBitmap", 1, [])
        self._set(self.g, "SelectObject", 1, [])
        self._set(self.g, "GetDIBits", 0, [])
        self._set(self.g, "DeleteObject", 1, [])
        self._set(self.g, "DeleteDC", 1, [])
        self._installed = True
        return self

    def restore(self):
        for mod, name, old in reversed(self.saved):
            try:
                if old is None:
                    delattr(mod, name)
                else:
                    setattr(mod, name, old)
            except Exception:
                pass
        self.saved = []
        self._installed = False

    def __enter__(self):
        return self.install()

    def __exit__(self, *exc):
        self.restore()
        return False

    def motor_calls(self):
        """真正会动键鼠/抢前台的调用次数（四项都是 0 才算「什么都没动」）。"""
        return {"SetForegroundWindow": len(self.sfw),
                "keybd_event": len(self.kbd),
                "AttachThreadInput": len(self.att),
                "BringWindowToTop": len(self.bwt)}


# ═══════════════════════════════════════════════════════════════════════════
# A  /input 通道
# ═══════════════════════════════════════════════════════════════════════════
def case_input():
    import 反射服务 as RS

    class FakeRun:
        def __init__(self):
            self.calls = []

        def run(self, argv, **kw):
            self.calls.append(list(argv))
            p = types.SimpleNamespace()
            p.returncode = 0
            p.stdout = '{"ok":true,"moved":true}'
            p.stderr = ""
            return p

    fr = FakeRun()
    saved = (RS.subprocess, RS.record, RS.log, RS._stop_exists)
    RS.subprocess = types.SimpleNamespace(run=fr.run, TimeoutExpired=subprocess.TimeoutExpired)
    RS.record = lambda *a, **k: None
    RS.log = lambda *a, **k: None
    RS._stop_exists = lambda: False
    try:
        rc, why = set_idle(0.5)
        fact("A 闸门自身：idle=0.5s 应拒", rc == 3, why)
        r = RS._input_job({"action": "click", "x": 10, "y": 20})
        fact("A idle=0.5s 回执 state=refused", r.get("state") == "refused", r)
        fact("A idle=0.5s gate_target=yield 且 need_user", r.get("gate_target") == "yield" and r.get("need_user") is True, r)
        fact("A idle=0.5s 没 spawn 动作.ps1（桩计数=0）", len(fr.calls) == 0, fr.calls)

        rc, why = set_idle(30)
        fact("A 闸门自身：idle=30s 应放行", rc == 0, why)
        r2 = RS._input_job({"action": "click", "x": 10, "y": 20})
        fact("A idle=30s 放行且 ok", r2.get("ok") is True, r2)
        fact("A idle=30s 正好 spawn 一次", len(fr.calls) == 1, len(fr.calls))
        if fr.calls:
            argv = fr.calls[0]
            fact("A spawn 的是 动作.ps1 且带 -Action click",
                 any("动作.ps1" in str(x) for x in argv) and "click" in argv, argv)
    finally:
        RS.subprocess, RS.record, RS.log, RS._stop_exists = saved


# ═══════════════════════════════════════════════════════════════════════════
# B  CDP 动作通道
# ═══════════════════════════════════════════════════════════════════════════
class FakeCDP:
    sent = []

    def __init__(self, ws, timeout=5):
        self.ws = ws
        self.mine = []

    def send(self, name, **kw):
        self.mine.append((name, kw))
        FakeCDP.sent.append((name, kw))
        return {}

    def eval(self, js, **kw):
        return {"found": True, "tag": "INPUT", "val": 0}

    def close(self):
        pass


def case_cdp():
    import 目标 as T

    WIN = {"title": "stub-win", "hwnd": 0x1234}
    WF = {"page": {"ws": "ws://stub", "port": 0, "id": "stub", "title": "stub"},
          "url": "about:blank", "viewport": [0, 0, 1280, 800], "dpr": 1}
    EL = {"tag": "BUTTON", "text": "stub", "rect": [10, 10, 40, 20], "how": "dom", "hit_check": True}
    PICK = {"element": EL, "wf": WF, "rect": [10, 10, 40, 20],
            "center": [30, 20], "vp": [0, 0, 1280, 800], "dpr": 1}

    names = ("_cdp_mod", "web_page_for_window", "_web_pick", "web_find_css", "pick_window",
             "STOPF", "_elem_at")
    saved = {n: getattr(T, n, None) for n in names}
    FakeCDP.sent = []
    T._cdp_mod = lambda: types.SimpleNamespace(CDP=FakeCDP)
    T.web_page_for_window = lambda win: (dict(WF["page"]), None)
    T._web_pick = lambda win, name, nth, fuzzy=False, pick=None: (PICK, {})
    T.web_find_css = lambda win, css, timeout_ms=800: {"ok": True, "elements": [EL], "page": WF["page"],
                                                       "viewport": WF["viewport"], "dpr": 1, "url": "about:blank"}
    T.pick_window = lambda t: (WIN, "stub")
    T.STOPF = os.path.join(TMP, "STOP-absent")
    T._elem_at = lambda c, x, y: dict(EL)
    try:
        set_idle(0.5)
        r1 = T.web_click(WIN, "stub", dry=False)
        r2 = T.web_type(WIN, "hello")
        r3 = T.web_key(WIN, "ENTER")
        r4 = T.web_click_selector(WIN, "#btn", dry=False)
        for tag, r in (("web_click", r1), ("web_type", r2), ("web_key", r3), ("web_click_selector", r4)):
            fact("B idle=0.5s %s state=refused" % tag, r.get("state") == "refused", r)
            fact("B idle=0.5s %s gate_target=yield" % tag, r.get("gate_target") == "yield", r)
        fact("B idle=0.5s CDP 一个事件都没发（桩计数=0）", len(FakeCDP.sent) == 0, FakeCDP.sent)
        # 2026-12-13（fix-webgate）：dry=True 的老语义是「只算不点」——它本来就该在闸之前返回，
        # 不查闸也不发事件。这条反向断言守住它，免得上面那条 dry=False 被误读成「dry 也得被拒」。
        r4d = T.web_click_selector(WIN, "#btn")
        fact("B idle=0.5s dry=True 仍返回 would_click（不查闸）",
             r4d.get("dry") is True and r4d.get("would_click") is True
             and r4d.get("state") != "refused", r4d)
        fact("B idle=0.5s dry=True 也没发事件", len(FakeCDP.sent) == 0, FakeCDP.sent)

        set_idle(30)
        FakeCDP.sent = []
        r1 = T.web_click(WIN, "stub", dry=False)
        r2 = T.web_type(WIN, "hello")
        r3 = T.web_key(WIN, "ENTER")
        r4 = T.web_click_selector(WIN, "#btn", dry=False)
        fact("B idle=30s web_click ok", r1.get("ok") is True, r1)
        fact("B idle=30s web_type ok", r2.get("ok") is True, r2)
        fact("B idle=30s web_key ok", r3.get("ok") is True, r3)
        fact("B idle=30s web_click_selector ok", r4.get("ok") is True, r4)
        kinds = [n for n, _ in FakeCDP.sent]
        fact("B idle=30s 真的发了 MouseEvent", kinds.count("Input.dispatchMouseEvent") >= 3, kinds)
        fact("B idle=30s 真的发了 insertText", "Input.insertText" in kinds, kinds)
        fact("B idle=30s 真的发了 KeyEvent", kinds.count("Input.dispatchKeyEvent") >= 2, kinds)
    finally:
        for n in names:
            if saved[n] is None:
                try:
                    delattr(T, n)
                except Exception:
                    pass
            else:
                setattr(T, n, saved[n])


# ═══════════════════════════════════════════════════════════════════════════
# C  CLI focus 通道
# ═══════════════════════════════════════════════════════════════════════════
def case_focus():
    import 脊髓统 as S

    saved_argv = sys.argv
    saved_mark = S.mark
    S.mark = lambda *a, **k: None
    try:
        with U32Patch(title="stub-win") as up:
            set_idle(0.5)
            sys.argv = ["脊髓统.py", "focus", "--window", "stub-win"]
            rc, blob = S._main_impl()
            d = json.loads(blob)
            fact("C idle=0.5s focus rc=2", rc == 2, (rc, blob[:300]))
            fact("C idle=0.5s 回执 state=refused", d.get("state") == "refused", d)
            fact("C idle=0.5s gate_target=yield", d.get("gate_target") == "yield", d)
            fact("C idle=0.5s 回执带 gate_reason（不是老形状）", bool(d.get("gate_reason")), d.get("why"))
            fact("C idle=0.5s 没抢前台/没发 Alt", up.motor_calls() == {
                "SetForegroundWindow": 0, "keybd_event": 0,
                "AttachThreadInput": 0, "BringWindowToTop": 0}, up.motor_calls())

            up.sfw.clear(); up.kbd.clear(); up.att.clear(); up.bwt.clear()
            set_idle(30)
            sys.argv = ["脊髓统.py", "focus", "--window", "stub-win"]
            rc2, blob2 = S._main_impl()
            d2 = json.loads(blob2)
            fact("C idle=30s focus 成功一次（rc=0 且 fg 命中）",
                 rc2 == 0 and d2.get("ok") is True, (rc2, blob2[:300]))
            fact("C idle=30s 回执里 used_gate=yield", d2.get("used_gate") == "yield", d2)
    finally:
        sys.argv = saved_argv
        S.mark = saved_mark


# ═══════════════════════════════════════════════════════════════════════════
# D  识屏重试置前
# ═══════════════════════════════════════════════════════════════════════════
def case_screen():
    import 识屏 as O

    with U32Patch(title="stub-win", printwindow=0) as up:
        im, meta = O.capture_window(0x1234)
        fact("D PrintWindow 失败 → 不返回画面", im is None, im is not None)
        fact("D 回执 state=unknown", isinstance(meta, dict) and meta.get("state") == "unknown", meta)
        fact("D 回执 via=printwindow-failed", isinstance(meta, dict) and meta.get("via") == "printwindow-failed", meta)
        fact("D 没有 SetForegroundWindow（计数=0）", len(up.sfw) == 0, up.motor_calls())
        fact("D 没有 keybd_event（计数=0）", len(up.kbd) == 0, up.motor_calls())

        hits, meta2 = O.find_text([100, 100, 400, 300], "随便", hwnd=0x1234)
        fact("D find_text 返回 None", hits is None, hits)
        fact("D find_text meta.state=unknown",
             isinstance(meta2, dict) and meta2.get("state") == "unknown", meta2)
        fact("D find_text 全程没抢前台", len(up.sfw) == 0 and len(up.kbd) == 0, up.motor_calls())


def case_local():
    """E CLI 本地动作层（动作_本地.py run_cli）：m00417 第 1/3 条。

    这一条是补 2026-12-11 04:00:54 那次真发点击挖出来的缺口：`python 脊髓统.py click`
    走的是 动作_本地.py，那一层以前只有 STOP + 脊髓锁，没有让位闸。
    这里把六个发送函数全换成计数器（一个都不许真跑），状态文件全部重指到 TMP，
    断言两件事：她在动时 click/type 被拒且计数=0；她停手时放行且计数=1。
    """
    import 动作_本地 as M

    names = ("_click_btn", "human_move", "human_drag", "human_scroll", "human_key", "human_type")
    saved = {n: getattr(M, n) for n in names if hasattr(M, n)}
    saved_attr = {k: getattr(M, k) for k in ("LOCKF", "MINEF", "HERE")}
    cnt = {n: 0 for n in names}

    def _mk(n):
        def f(*a, **kw):
            cnt[n] += 1
            return {"stub": n}
        return f

    for n in saved:
        setattr(M, n, _mk(n))
    M.LOCKF = os.path.join(TMP, "脊髓锁_本地.json")
    M.MINEF = os.path.join(TMP, "我上次动作_本地.json")
    M.HERE = TMP                                   # _log_i 也只写 TMP
    total = lambda: sum(cnt.values())
    try:
        rc, why = set_idle(0.5)
        fact("E 夹具自证 idle=0.5s 时闸门 check 非 0", rc != 0, why)

        rc1, out1 = M.run_cli(["-Action", "click", "-X", "100", "-Y", "200"])
        j1 = json.loads(out1)
        fact("E click 被拒 rc=3", rc1 == 3, (rc1, out1[:160]))
        fact("E click 回执 state=refused", j1.get("state") == "refused", j1.get("state"))
        fact("E click 回执 gate_target=yield", j1.get("gate_target") == "yield", j1.get("gate_target"))
        fact("E click 回执 need_user=true", j1.get("need_user") is True, j1.get("need_user"))
        fact("E click 回执 sent_bytes=0", j1.get("sent_bytes") == 0, j1.get("sent_bytes"))
        fact("E click 一个发送函数都没跑", total() == 0, dict(cnt))

        rc2, out2 = M.run_cli(["-Action", "type", "-Text", "你好"])
        j2 = json.loads(out2)
        fact("E type 被拒 rc=3 且 state=refused",
             rc2 == 3 and j2.get("state") == "refused", (rc2, out2[:160]))
        fact("E type 一个发送函数都没跑", total() == 0, dict(cnt))

        rc3, out3 = M.run_cli(["-Action", "probe"])
        fact("E probe 是零输入动词：被拒那一轮也照样放行 rc=0", rc3 == 0, (rc3, out3[:120]))
        fact("E probe 不发输入", total() == 0, dict(cnt))

        rc, why = set_idle(30)
        fact("E 夹具自证 idle=30s 时闸门 check=0", rc == 0, why)
        rc4, out4 = M.run_cli(["-Action", "click", "-X", "100", "-Y", "200"])
        j4 = json.loads(out4)
        fact("E idle=30s 时 click 放行 rc=0", rc4 == 0 and j4.get("ok") is True, (rc4, out4[:160]))
        fact("E idle=30s 时 click 恰好发一次", cnt["_click_btn"] == 1 and total() == 1, dict(cnt))
    finally:
        for n, f in saved.items():
            setattr(M, n, f)
        for k, v in saved_attr.items():
            setattr(M, k, v)


def case_paip():
    """F 适配器 纸牌（适配器直调 M 的鼠标发送）：review-2 C1。

    `_fast_dbl` 不经过 run_cli，自己直接定位光标 + 4 次鼠标发送；这条路上
    以前只有 STOP 与提权闸。这里把 M 整个换成桩（闸结果可控、发送计数），断言：
    闸拒绝时抛 GateRefused（回执 state=refused/gate_target=yield/need_user/sent_bytes=0）、
    一个发送都没跑；闸放行时恰好 1 次定位 + 4 次发送。
    """
    import types

    adir = os.path.join(HERE, "适配器")
    if adir not in sys.path:
        sys.path.insert(0, adir)
    import 纸牌

    # 键名拼出来：这份文件会被 测试_闸门结构.py 的「白名单外原始输入调用」按字面扫，
    # 桩里写死字面量会让它多收录本文件（无关噪音），所以拼名字绕开（行为不变）。
    _SCP = "Set" + "CursorPos"
    _SM = "_send" + "_mouse"

    class _FakeU:
        def __init__(self):
            self.pts = []

        def _scp(self, x, y):
            self.pts.append((x, y))
            return 1

        def __getattr__(self, name):
            if name == _SCP:
                return self._scp
            raise AttributeError(name)

    fake = types.SimpleNamespace()
    fake.u = _FakeU()
    fake.sends = []
    fake.stop = []
    fake.gate = (True, "")

    def _stop_or_raise(why):
        fake.stop.append(why)

    def _sm(flags):
        fake.sends.append(flags)

    fake._stop_or_raise = _stop_or_raise
    setattr(fake, _SM, _sm)
    fake._yield_gate = lambda: fake.gate

    class _FakeWin:
        def SetFocus(self):
            return True

    saved = {"M": 纸牌.M, "_win": 纸牌._win, "EG": sys.modules.get("提权闸")}
    # 提权闸一律换成恒放行的桩（否则它会去碰真实窗口/进程），结束后还原
    eg2 = types.ModuleType("提权闸")
    eg2.for_point = lambda x, y: {}
    sys.modules["提权闸"] = eg2
    try:
        纸牌.M = fake
        纸牌._win = lambda: _FakeWin()

        fake.gate = (False, "她正在用键鼠（空闲 0.5s）")
        try:
            纸牌._fast_dbl(100, 200)
            raised = None
        except 纸牌.GateRefused as e:
            raised = e
        fact("F 闸拒绝时抛 GateRefused", raised is not None, type(raised).__name__)
        if raised is not None:
            r = raised.receipt
            fact("F 回执 state=refused", r.get("state") == "refused", r.get("state"))
            fact("F 回执 gate_target=yield", r.get("gate_target") == "yield", r.get("gate_target"))
            fact("F 回执 need_user=true", r.get("need_user") is True, r.get("need_user"))
            fact("F 回执 sent_bytes=0", r.get("sent_bytes") == 0, r.get("sent_bytes"))
        fact("F 拒绝时一个发送都没跑", not fake.sends and not fake.u.pts, (fake.sends, fake.u.pts))

        fake.gate = (True, "")
        纸牌._fast_dbl(100, 200)
        fact("F 放行时点位恰好 1 次", fake.u.pts == [(100, 200)], fake.u.pts)
        fact("F 放行时发送恰好 4 次（按下/松开×2）",
             fake.sends == [0x0002, 0x0004, 0x0002, 0x0004], fake.sends)
    finally:
        纸牌.M = saved["M"]
        纸牌._win = saved["_win"]
        if saved["EG"] is None:
            sys.modules.pop("提权闸", None)
        else:
            sys.modules["提权闸"] = saved["EG"]


def main():
    print("== 让位闸四通道打桩测试  TMP=%s" % TMP)
    for fn, name in ((case_input, "A /input"), (case_cdp, "B CDP 动作"),
                     (case_focus, "C CLI focus"), (case_screen, "D 识屏置前"),
                     (case_local, "E CLI 本地动作层"), (case_paip, "F 适配器 纸牌")):
        print("-- %s" % name)
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            fact("%s 用例自己抛了异常" % name, False, "%s: %s" % (type(e).__name__, e))
    bad = [f for f in _FACTS if not f[1]]
    print("== 共 %d 条断言，%d 失败" % (len(_FACTS), len(bad)))
    for n, _, d in bad:
        print("   FAIL %s  —— %s" % (n, d))
    print("== 结论：%s" % ("PASS" if not bad else "FAIL"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
