# -*- coding: utf-8 -*-
"""真实鼠标演示 + 录屏：全程用系统光标（不是浏览器内部事件），录成 mp4。"""
import ctypes, time, os, subprocess, importlib.util
from PIL import ImageGrab

OUT = r'D:\嘎嘎大鱼\demo-mouse'
os.makedirs(OUT, exist_ok=True)
for f in os.listdir(OUT):
    if f.endswith('.png'):
        os.remove(os.path.join(OUT, f))

spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
u = ctypes.windll.user32

W, H = 1280, 720
x0, y0 = 640, 340          # 录屏区域（中上，够看鼠标和窗口）

frames = []
t_end = time.time() + 18
while time.time() < t_end:
    frames.append(ImageGrab.grab(bbox=(x0, y0, x0+W, y0+H), all_screens=True))
    time.sleep(0.09)
print("frames", len(frames))

# 动作序列（真实光标）
# 1) 移到桌面空白处点一下
ge.move(300, 900); time.sleep(0.4); ge.click()
# 2) 打开「此电脑」
subprocess.Popen(['explorer.exe', 'shell:MyComputerFolder'])
time.sleep(2.2)
# 3) 把焦点窗口拖一下
spec2 = None
ws = [w for w in ge.windows() if '此电脑' in w['title'] or 'This PC' in w['title']]
if ws:
    r = ws[0]['rect']
    cx, cy = (r[0]+r[2])//2, r[1] + 18
    ge.move(cx, cy); time.sleep(0.25)
    u.mouse_event(0x0002, 0, 0, 0, 0)      # down
    for k in range(1, 21):
        u.SetCursorPos(cx - k*8, cy + k*3); time.sleep(0.02)
    u.mouse_event(0x0004, 0, 0, 0, 0)      # up
print("done actions")
for i, im in enumerate(frames):
    im.save(os.path.join(OUT, 'f%04d.png' % i))
print("saved", len(frames))
