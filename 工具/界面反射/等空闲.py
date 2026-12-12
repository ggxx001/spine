# -*- coding: utf-8 -*-
"""等空闲.py —— 等到她连续 N 秒没碰键鼠才返回 0（给「不打扰她的实验」用）。"""
import ctypes, sys, time
from ctypes import wintypes

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

def idle_ms():
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return -1
    return ctypes.windll.kernel32.GetTickCount() - li.dwTime

need_s = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
max_wait = float(sys.argv[2]) if len(sys.argv) > 2 else 300.0
t0 = time.time()
while time.time() - t0 < max_wait:
    ms = idle_ms()
    if ms >= need_s * 1000:
        print("idle %.1fs >= %.0fs，可以开跑（等了 %.0fs）" % (ms / 1000.0, need_s, time.time() - t0))
        sys.exit(0)
    time.sleep(0.5)
print("等满 %.0fs 仍有人在用键鼠（当前 idle %.1fs），不开跑" % (max_wait, idle_ms() / 1000.0))
sys.exit(1)
