# -*- coding: utf-8 -*-
"""输入框值与画面判据的常驻回归测试（2026-12-15，repair-batchB2 C1）。

覆盖：
  - 输入框值.read_input_value：聚焦 UIA ValuePattern / TextPattern、按 hwnd 的 UIA
    ValuePattern / TextPattern、WM_GETTEXT 三条通道；max_len=5 截断；默认 4096 截断；
    空串是有效值；全失败返回 (None, "read_failed") 而不是 undefined name。
  - 画面判据.changed_coarse_roi：min_blob=None / ratio_thresh=None 默认走 MIN_BLOB()/RATIO()；
    SHRE_MIN_BLOB / SHRE_JUDGE_RATIO 覆盖；显式 min_blob=100, ratio_thresh=0 保留 0。
全部用假对象，不依赖真实窗口；跑法：python 测试_输入框值与画面判据_20261215.py
"""
import contextlib
import ctypes
import json
import os
import shutil
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 输入框值 as IV
import 画面判据 as 判据

CASES = []


def case(name, fn):
    try:
        fn()
        CASES.append({"case": name, "pass": True})
    except AssertionError as e:
        CASES.append({"case": name, "pass": False, "why": str(e)})
    except Exception as e:  # 未定义名等异常必须显示为失败，不许冒充成 read_failed 绿灯
        CASES.append({"case": name, "pass": False, "why": "%s: %s" % (type(e).__name__, e)})


# ---------- 假 UIA 控件 ----------
class _Raising:
    def __init__(self, exc):
        self.exc = exc

    def raise_(self):
        raise self.exc


class _FakeValuePattern:
    def __init__(self, value, raises=False):
        self._value = value
        self._raises = raises

    @property
    def Value(self):
        if self._raises:
            raise RuntimeError("no value pattern")
        return self._value


class _FakeTextPattern:
    def __init__(self, text, raises=False):
        self._text = text
        self._raises = raises

    def GetText(self, max_len):
        if self._raises:
            raise RuntimeError("no text pattern")
        if max_len is None or max_len < 0:
            return self._text
        return self._text[:max_len]


class FakeControl:
    def __init__(self, hwnd=0, ctype="EditControl", value="", text="",
                 value_raises=False, text_raises=False, top_hwnd=None):
        self.NativeWindowHandle = hwnd
        self.ControlTypeName = ctype
        self._value = value
        self._text = text
        self._value_raises = value_raises
        self._text_raises = text_raises
        self._top_hwnd = hwnd if top_hwnd is None else top_hwnd

    def GetValuePattern(self):
        return _FakeValuePattern(self._value, self._value_raises)

    def GetTextPattern(self):
        return _FakeTextPattern(self._text, self._text_raises)

    def GetTopLevelControl(self):
        return types.SimpleNamespace(NativeWindowHandle=self._top_hwnd)


class FakeFocused:
    def __init__(self, control):
        self._control = control

    def GetFocusedControl(self):
        return self._control


# ---------- 假 user32（ctypes.windll.user32） ----------
class FakeUser32:
    def __init__(self, h=0, class_name="Edit", text="", edit_hwnd=True,
                 send_raises=False, gettext_raises=False, class_names=None):
        self.h = int(h or 0)
        self.class_names = dict(class_names or {})
        self.class_names.setdefault(self.h, class_name)
        self.text = text
        self.edit_hwnd = edit_hwnd
        self.send_raises = send_raises
        self.gettext_raises = gettext_raises

    def IsWindow(self, h):
        return self.edit_hwnd and int(h or 0) == self.h

    def GetAncestor(self, h, flag):
        return 0

    def IsChild(self, parent, child):
        return False

    def GetClassNameW(self, h, buf, n):
        buf.value = self.class_names.get(int(h or 0), "")
        return len(buf.value)

    def EnumChildWindows(self, h, cb, lparam):
        return True

    def SendMessageW(self, hwnd, msg, wparam, lparam):
        if self.send_raises:
            raise RuntimeError("send failed")
        if int(msg) == 0x000E:
            return len(self.text)
        if int(msg) == 0x000D:
            lparam.value = self.text[:max(0, int(wparam) - 1)]
            return len(lparam.value)
        return 0

    def GetWindowTextLengthW(self, h):
        if self.gettext_raises:
            raise RuntimeError("gettext failed")
        return len(self.text)

    def GetWindowTextW(self, h, buf, n):
        if self.gettext_raises:
            raise RuntimeError("gettext failed")
        buf.value = self.text[:max(0, int(n) - 1)]
        return len(buf.value)


def FakeAuto(controls):
    m = types.ModuleType("uiautomation")
    m.TIME_OUT_SECOND = 10
    m.SetGlobalSearchTimeout = lambda *a, **k: None
    m.ControlFromHandle = lambda h: controls.get(int(h or 0))
    return m


@contextlib.contextmanager
def fake_env(user32=None, focused=None, auto=None):
    """临时替换 ctypes.windll.user32 / 输入框值._uia / uiautomation，退出还原。"""
    old_windll = getattr(ctypes, "windll", None)
    old_uia = IV._uia
    old_auto = sys.modules.get("uiautomation", None)
    try:
        if user32 is not None:
            ctypes.windll = types.SimpleNamespace(user32=user32)
        if focused is not None:
            IV._uia = lambda: FakeFocused(focused)
        if auto is not None:
            sys.modules["uiautomation"] = auto
        yield
    finally:
        if old_windll is not None:
            ctypes.windll = old_windll
        IV._uia = old_uia
        if old_auto is None:
            sys.modules.pop("uiautomation", None)
        else:
            sys.modules["uiautomation"] = old_auto


@contextlib.contextmanager
def env_vars(**kw):
    """设置/清除环境变量，退出还原。值为 None 表示清除。"""
    saved = {}
    try:
        for k, v in kw.items():
            saved[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = str(v)
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


H = 12345


# ---------- 输入框值 用例 ----------
def c_focused_value_truncate():
    c = FakeControl(hwnd=H, value="hello world", top_hwnd=H)
    with fake_env(user32=FakeUser32(H, "Edit"), focused=c, auto=FakeAuto({})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("hello", "focused/valuepattern"), got


def c_focused_text_truncate():
    c = FakeControl(hwnd=H, value_raises=True, text="hello world", top_hwnd=H)
    with fake_env(user32=FakeUser32(H, "Edit"), focused=c, auto=FakeAuto({})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("hello", "focused/textpattern"), got


def c_focused_empty_valid():
    c = FakeControl(hwnd=H, value="", top_hwnd=H)
    with fake_env(user32=FakeUser32(H, "Edit"), focused=c, auto=FakeAuto({})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("", "focused/valuepattern"), got


def c_hwnd_uia_value_truncate():
    c = FakeControl(hwnd=H, value="hello world", top_hwnd=H)
    with fake_env(user32=FakeUser32(H, "Edit"), focused=None, auto=FakeAuto({H: c})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("hello", "valuepattern/top"), got


def c_hwnd_uia_text_truncate():
    c = FakeControl(hwnd=H, value_raises=True, text="hello world", top_hwnd=H)
    with fake_env(user32=FakeUser32(H, "Edit"), focused=None, auto=FakeAuto({H: c})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("hello", "textpattern/top"), got


def c_wm_gettext_truncate():
    u = FakeUser32(H, "Edit", text="hello world")
    with fake_env(user32=u, focused=None, auto=FakeAuto({})):
        got = IV.read_input_value(H, max_len=5)
    assert got == ("hello", "wm_gettext:Edit/top"), got


def c_wm_gettext_default_4096():
    text = "a" * 5000
    u = FakeUser32(H, "Edit", text=text)
    with fake_env(user32=u, focused=None, auto=FakeAuto({})):
        got = IV.read_input_value(H)
    assert isinstance(got[0], str) and len(got[0]) == 4096, (len(got[0]) if got[0] else got)
    assert got[0] == text[:4096], "default 4096 截断内容不一致"
    assert got[1].startswith("wm_gettext:"), got


def c_failure_returns_read_failed():
    u = FakeUser32(H, "Edit", text="hello", send_raises=True, gettext_raises=True)
    with fake_env(user32=u, focused=None, auto=FakeAuto({})):
        got = IV.read_input_value(H, max_len=5)
    assert got == (None, "read_failed"), got


def c_roi_defaults_from_env_functions():
    with env_vars(SHRE_MIN_BLOB=None, SHRE_JUDGE_RATIO=None):
        assert 判据.MIN_BLOB() == 800
        assert 判据.RATIO() == 0.0015
    with env_vars(SHRE_MIN_BLOB="120", SHRE_JUDGE_RATIO="0.0002"):
        assert 判据.MIN_BLOB() == 120
        assert 判据.RATIO() == 0.0002


def _write_pair(d):
    import cv2
    a = np.zeros((400, 400, 3), dtype=np.uint8)
    b = a.copy()
    b[10:20, 10:25] = 255          # 15x10 = 150 px 连通块；ROI 400x400 → ratio 0.0009375
    ap, bp = os.path.join(d, "a.png"), os.path.join(d, "b.png")
    np.frombuffer(cv2.imencode(".png", a)[1], np.uint8).tofile(ap)
    np.frombuffer(cv2.imencode(".png", b)[1], np.uint8).tofile(bp)
    return ap, bp


def c_roi_default_call():
    d = tempfile.mkdtemp(prefix="shre_roi_test_")
    try:
        ap, bp = _write_pair(d)
        with env_vars(SHRE_MIN_BLOB=None, SHRE_JUDGE_RATIO=None):
            changed, info = 判据.changed_coarse_roi(ap, bp, (0, 0, 400, 400))
        assert info["min_blob"] == 800, info
        assert info["ratio_thresh"] == 0.0015, info
        assert changed is False, info
    finally:
        shutil.rmtree(d, ignore_errors=True)


def c_roi_env_override():
    d = tempfile.mkdtemp(prefix="shre_roi_test_")
    try:
        ap, bp = _write_pair(d)
        with env_vars(SHRE_MIN_BLOB="120", SHRE_JUDGE_RATIO="0.0002"):
            changed, info = 判据.changed_coarse_roi(ap, bp, (0, 0, 400, 400))
        assert info["min_blob"] == 120, info
        assert info["ratio_thresh"] == 0.0002, info
        assert changed is True, info
    finally:
        shutil.rmtree(d, ignore_errors=True)


def c_roi_explicit_zero_kept():
    d = tempfile.mkdtemp(prefix="shre_roi_test_")
    try:
        ap, bp = _write_pair(d)
        with env_vars(SHRE_MIN_BLOB="2000", SHRE_JUDGE_RATIO="0.2"):
            changed, info = 判据.changed_coarse_roi(
                ap, bp, (0, 0, 400, 400), min_blob=100, ratio_thresh=0)
        assert info["min_blob"] == 100, info
        assert info["ratio_thresh"] == 0.0, info
        assert changed is True, info   # ratio 0.0009375 < 默认 0.0015，显式 0 不回落默认才判变
    finally:
        shutil.rmtree(d, ignore_errors=True)


for name, fn in [
    ("聚焦 UIA ValuePattern max_len=5 截断", c_focused_value_truncate),
    ("聚焦 UIA TextPattern max_len=5 截断", c_focused_text_truncate),
    ("聚焦通道空串是有效值", c_focused_empty_valid),
    ("按 hwnd UIA ValuePattern max_len=5 截断", c_hwnd_uia_value_truncate),
    ("按 hwnd UIA TextPattern max_len=5 截断", c_hwnd_uia_text_truncate),
    ("WM_GETTEXT max_len=5 截断", c_wm_gettext_truncate),
    ("WM_GETTEXT 默认 4096 截断", c_wm_gettext_default_4096),
    ("全通道失败返回 (None, read_failed)", c_failure_returns_read_failed),
    ("ROI 默认调用取 MIN_BLOB()/RATIO()", c_roi_default_call),
    ("ROI env 覆盖 SHRE_MIN_BLOB/SHRE_JUDGE_RATIO", c_roi_env_override),
    ("ROI 显式 min_blob=100, ratio_thresh=0 保留 0", c_roi_explicit_zero_kept),
    ("MIN_BLOB()/RATIO() 直接读数与环境覆盖", c_roi_defaults_from_env_functions),
]:
    case(name, fn)

_p = sum(1 for c in CASES if c["pass"])
print(json.dumps({"pass": _p, "total": len(CASES), "cases": CASES}, ensure_ascii=False))
sys.exit(0 if _p == len(CASES) else 1)
