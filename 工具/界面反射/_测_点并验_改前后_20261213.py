# -*- coding: utf-8 -*-
"""_测_点并验_改前后_20261213.py —— 点并验 回执取证工具（本会话不许动键鼠时用）。

为什么要它
----------
修 act-pointclick-direct-inject 之前要留「改前回执形状」和「改前注入点数」。
可 点并验.py 改前那份 main 里直接 SetCursorPos + mouse_event —— 跑一次就是真的动鼠标。
本会话红线 6「她动键鼠我就让开」：不许动。做法是把注入点本身换成**计数代理**：

  ctypes.windll.user32  →  _CountU32(真 user32, counts)
      SetCursorPos / mouse_event / SendInput / keybd_event / SetForegroundWindow
          只 +1，不转发（屏幕和鼠标一个字节都不动）
      其余属性 __getattr__ 转发给真的 user32（EnumWindows / GetSystemMetrics / ...）

于是 main() 的代码路径一条不少地走完，回执形状照旧，而鼠标没动。

用法
----
    python _测_点并验_改前后_20261213.py <目标.py> --x 100 --y 100 [--window ""] [--extra "--thresh 0.005"]
输出单行 JSON：
    {"target","rc","inject":{"SetCursorPos":n,...},"receipt":{...拆开的回执...},"stdout_raw":[...]}

注意：这个工具只给「形状 + 注入点数」，它不判对错；判据归调用它的人。
"""
import argparse
import ctypes
import importlib.util
import io
import json
import os
import sys
from contextlib import redirect_stdout

INJECT_SYMBOLS = ("SetCursorPos", "mouse_event", "SendInput", "keybd_event",
                  "SetForegroundWindow", "BringWindowToTop", "SetWindowPos",
                  "AttachThreadInput")


class _CountU32:
    """user32 的计数代理：注入类调用只计数不转发，其余全转发。"""

    def __init__(self, real, counts):
        self._real = real
        self._c = counts

    def __getattr__(self, name):
        return getattr(self._real, name)

    def SetCursorPos(self, *a):
        self._c["SetCursorPos"] += 1
        return 1

    def mouse_event(self, *a):
        self._c["mouse_event"] += 1
        return None

    def SendInput(self, *a):
        self._c["SendInput"] += 1
        return 2

    def keybd_event(self, *a):
        self._c["keybd_event"] += 1
        return None

    def SetForegroundWindow(self, *a):
        self._c["SetForegroundWindow"] += 1
        return 0

    def BringWindowToTop(self, *a):
        self._c["BringWindowToTop"] += 1
        return 1

    def SetWindowPos(self, *a):
        self._c["SetWindowPos"] += 1
        return 1

    def AttachThreadInput(self, *a):
        self._c["AttachThreadInput"] += 1
        return 1


def _load(path):
    name = "_pointclick_under_test_%d" % (abs(hash(os.path.abspath(path))) % 10 ** 8)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run(path, argv):
    counts = dict.fromkeys(INJECT_SYMBOLS, 0)
    real = ctypes.windll.user32
    mod = _load(path)
    ctypes.windll.user32 = _CountU32(real, counts)
    old_argv = sys.argv
    sys.argv = [os.path.abspath(path)] + list(argv)
    buf = io.StringIO()
    rc = 0
    try:
        with redirect_stdout(buf):
            rc = mod.main()
            if rc is None:
                rc = 0
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except Exception as e:  # noqa: BLE001 —— 取证工具，异常也要落成 JSON
        rc = "EXC:%s: %s" % (type(e).__name__, e)
    finally:
        ctypes.windll.user32 = real
        sys.argv = old_argv

    raw = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
    receipt = None
    for ln in reversed(raw):
        s = ln.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                receipt = json.loads(s)
                break
            except ValueError:
                continue
    return {"target": os.path.abspath(path), "rc": rc, "inject": counts,
            "receipt": receipt, "stdout_raw": raw}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("--x", default="100")
    ap.add_argument("--y", default="100")
    ap.add_argument("--window", default="")
    ap.add_argument("--thresh", default="0.005")
    ap.add_argument("--expect", default="")
    ap.add_argument("--wait", default="2500")
    a = ap.parse_args()
    argv = ["--x", a.x, "--y", a.y, "--thresh", a.thresh, "--wait", a.wait]
    if a.window:
        argv += ["--window", a.window]
    if a.expect:
        argv += ["--expect", a.expect]
    print(json.dumps(run(a.target, argv), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
