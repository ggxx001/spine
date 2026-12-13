# -*- coding: utf-8 -*-
"""focus_win.py <关键词>：把标题里含关键词的窗口提到最前（必要时先最小化 DSH）。"""
import ctypes, sys, time
from ctypes import wintypes as wt
sys.stdout.reconfigure(encoding='utf-8')
u = ctypes.windll.user32
u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]

def title(h):
    b = ctypes.create_unicode_buffer(512)
    u.GetWindowTextW(h, b, 512)
    return b.value

def visible(h):
    return bool(u.IsWindowVisible(h))

def collect():
    out = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        if visible(h):
            t = title(h)
            if t.strip():
                out.append((h, t))
        return True
    u.EnumWindows(cb, 0)
    return out

key = sys.argv[1] if len(sys.argv) > 1 else ''
hits = [(h, t) for h, t in collect() if key and key in t]
if not hits:
    print('NOTFOUND')
    for h, t in collect():
        print('  ', t)
    sys.exit(1)
h, t = hits[0]
u.ShowWindow(h, 9)          # SW_RESTORE
u.AllowSetForegroundWindow(-1)
u.SetForegroundWindow(h)
time.sleep(0.4)
print('FOCUSED', t)
