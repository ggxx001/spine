# -*- coding: utf-8 -*-
import ctypes, ctypes.wintypes as wt, time, os, subprocess, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
u = ctypes.windll.user32

def find_by_pid(pid):
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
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

proc = subprocess.Popen(["notepad.exe"])
time.sleep(2.2)
hits = find_by_pid(proc.pid)
print("windows of notepad pid", proc.pid, hits)
if hits:
    h, name = hits[0]
    u.ShowWindow(h, 9); u.SetForegroundWindow(h); time.sleep(0.4)
    n = ge.type_text("嘎嘎大鱼 有手了 —— 这行字是我自己看着屏幕、自己敲进来的。")
    ge.key("enter")
    ge.type_text("2026-10-31 23:45")
    print("typed", n)
    time.sleep(0.4)
    print("shot", ge.shot(r"D:\嘎嘎大鱼\eye-test\demo_after.png"))
    from PIL import Image
    im = Image.open(r"D:\嘎嘎大鱼\eye-test\demo_after.png").convert("RGB")
    im.resize((1100, int(im.height*1100/im.width)), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\demo_after.jpg", quality=74)
    print("ok")
