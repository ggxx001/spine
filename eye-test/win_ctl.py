# -*- coding: utf-8 -*-
"""win_ctl.py minimize|restore <关键词>：把标题里含关键词的窗口最小化/还原。"""
import ctypes, sys
from ctypes import wintypes as wt
sys.stdout.reconfigure(encoding='utf-8')
u = ctypes.windll.user32
u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
mode = sys.argv[1]
key = sys.argv[2]
done = []
@ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
def cb(h, l):
    if u.IsWindowVisible(h):
        b = ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(h, b, 512)
        if key in b.value:
            u.ShowWindow(h, 6 if mode == 'minimize' else 9)
            done.append(b.value)
    return True
u.EnumWindows(cb, 0)
print(mode, done)
