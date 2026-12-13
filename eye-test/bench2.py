# -*- coding: utf-8 -*-
import time, ctypes, subprocess, importlib.util, statistics
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
u = ctypes.windll.user32

# raw SetCursorPos rate (no sleep)
t0 = time.perf_counter()
for i in range(2000):
    u.SetCursorPos(900 + (i % 300), 700 + (i % 100))
dt = time.perf_counter() - t0
print("raw_move_per_sec %.0f" % (2000/dt))

# raw SendInput key rate (no sleep), typed into nothing? still goes to focused window -> use our tk window
proc = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\tk_target.py"])
time.sleep(2.2)
w = ge.focus(pid=proc.pid)
r = w["rect"]; ge.click((r[0]+r[2])//2, (r[1]+r[3])//2)
time.sleep(0.2)
txt = "abcdefghij" * 10                      # 100 ascii
t0 = time.perf_counter(); ge.type_text(txt); dt = time.perf_counter()-t0
print("type_ascii_cps %.0f  (%.2fs for 100 chars)" % (100/dt, dt))
cn = "嘎嘎大鱼有手有眼了这是第二行" * 4          # 56 chinese
t0 = time.perf_counter(); ge.type_text(cn); dt2 = time.perf_counter()-t0
print("type_chinese_cps %.0f  (%.2fs for %d chars)" % (len(cn)/dt2, dt2, len(cn)))

# clarity: 1:1 crop 640x220 from the test window (native pixels)
from PIL import Image
ge.shot(r"D:\嘎嘎大鱼\eye-test\full.png")
im = Image.open(r"D:\嘎嘎大鱼\eye-test\full.png")
x0, y0 = r[0]+30, r[1]+40
im.crop((x0, y0, x0+760, y0+240)).save(r"D:\嘎嘎大鱼\eye-test\crop_1to1.png")
print("crop_ok size 760x240 from native 2560x1440")
proc.kill()
