# -*- coding: utf-8 -*-
"""真实鼠标演示 + 录屏（边做边录）：用系统光标移动/点击/拖动，产出一个 mp4。"""
import ctypes, time, os, subprocess, threading, importlib.util
from PIL import ImageGrab

OUT = r'D:\嘎嘎大鱼\demo-mouse'
os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    if f.endswith('.png'):
        os.remove(os.path.join(OUT, f))

spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
u = ctypes.windll.user32
W, H, x0, y0 = 1280, 720, 620, 330

def actions():
    time.sleep(1.2)
    ge.move(360, 880); time.sleep(0.5); ge.click()          # 桌面点一下
    time.sleep(0.4)
    ge.move(1500, 120); time.sleep(0.4)                      # 划过去
    subprocess.Popen(['explorer.exe', 'shell:MyComputerFolder'])
    time.sleep(2.6)
    ws = [w for w in ge.windows() if ('此电脑' in w['title']) or ('This PC' in w['title'])]
    if ws:
        r = ws[0]['rect']
        cx, cy = (r[0] + r[2]) // 2, r[1] + 16
        ge.move(cx, cy); time.sleep(0.3)
        u.mouse_event(0x0002, 0, 0, 0, 0)
        for k in range(1, 24):
            u.SetCursorPos(cx - k * 9, cy + k * 4); time.sleep(0.02)
        u.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.6)
        ge.move(cx - 200, cy + 300); time.sleep(0.3)
        ge.click()                                            # 在窗口里点一下

th = threading.Thread(target=actions, daemon=True); th.start()
frames = []
t_end = time.time() + 16
while time.time() < t_end:
    frames.append(ImageGrab.grab(bbox=(x0, y0, x0 + W, y0 + H), all_screens=True))
    time.sleep(0.08)
for i, im in enumerate(frames):
    im.save(os.path.join(OUT, 'f%04d.png' % i))
print("frames", len(frames))
