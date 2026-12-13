# -*- coding: utf-8 -*-
import ctypes, ctypes.wintypes as wt, time, subprocess, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
u = ctypes.windll.user32
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

def find_by_pid(pid):
    hits = []
    def cb(h, _):
        p = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
            hits.append((h, b.value))
        return True
    u.EnumWindows(CB(cb), 0)
    return hits

def fg():
    h = u.GetForegroundWindow()
    pid = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    n = u.GetWindowTextLengthW(h); b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
    return h, pid.value, b.value

proc = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\tk_target.py"])
time.sleep(2.5)
hits = find_by_pid(proc.pid)
print("windows", hits)
h, name = hits[0]
u.ShowWindow(h, 5)
u.AllowSetForegroundWindow(0xFFFFFFFF)
time.sleep(0.2)
u.BringWindowToTop(h)
u.SetForegroundWindow(h)
time.sleep(0.4)
print("fg after set:", fg())
if fg()[0] != h:
    # alt-key nudge then retry
    u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0); time.sleep(0.15)
    u.SetForegroundWindow(h); time.sleep(0.4)
    print("fg retry:", fg())
r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
ge.click((r.left+r.right)//2, (r.top+r.bottom)//2)
time.sleep(0.4)
print("fg after click:", fg())
ge.type_text("嘎嘎大鱼 有手了。这行字是我自己看着屏、自己点、自己敲的。")
ge.key("enter")
ge.type_text("2026-10-31 23:48  eyes+hands OK")
time.sleep(0.4)
p = r"D:\嘎嘎大鱼\eye-test\demo_after.png"
ge.shot(p)
from PIL import Image
im = Image.open(p).convert("RGB")
im.resize((1100, int(im.height*1100/im.width)), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\demo_after.jpg", quality=74)
print("done")
