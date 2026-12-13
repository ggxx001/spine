# -*- coding: utf-8 -*-
import time, subprocess, importlib.util, ctypes
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
proc = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\tk_target.py"])
time.sleep(2.5)
w = ge.focus(pid=proc.pid)
print("window", w)
if not w: raise SystemExit("no window")
r = w["rect"]
ge.click((r[0]+r[2])//2, (r[1]+r[3])//2)
time.sleep(0.3)
print("fg ok", ctypes.windll.user32.GetForegroundWindow() == w["hwnd"])
ge.type_text("嘎嘎大鱼 有手了。这行字是我看着屏、自己点、自己敲的。")
ge.key("enter")
ge.type_text("2026-10-31 23:52  eyes + hands OK")
time.sleep(0.3)
print("shot", ge.shot(r"D:\嘎嘎大鱼\eye-test\demo_after.jpg", 0.43))
