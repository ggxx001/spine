# -*- coding: utf-8 -*-
"""测系统弹窗可见性：看输入桌面是谁、截图能不能抓到。
2026-11-24 她问「你要能看到系统弹窗才能帮我点」，用这个给判据。
"""
import ctypes, json
from ctypes import wintypes
u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

DESKTOP_READOBJECTS = 0x0001
UOI_NAME = 2
h = u32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
name = None
err = 0
if h:
    buf = ctypes.create_unicode_buffer(256)
    need = wintypes.DWORD()
    ok = u32.GetUserObjectInformationW(h, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(need))
    if ok:
        name = buf.value
    k32.CloseHandle(h)
else:
    err = k32.GetLastError()

fg = u32.GetForegroundWindow()
# 前景窗口属于哪个进程 / 什么类名
pid = wintypes.DWORD()
u32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
cls = ctypes.create_unicode_buffer(256)
u32.GetClassNameW(fg, cls, 256)
title = ctypes.create_unicode_buffer(256)
u32.GetWindowTextW(fg, title, 256)
print(json.dumps({
    "input_desktop": name,
    "open_error": err,
    "foreground_hwnd": fg,
    "foreground_pid": pid.value,
    "foreground_class": cls.value,
    "foreground_title": title.value,
}, ensure_ascii=False))
