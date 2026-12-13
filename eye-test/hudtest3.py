import subprocess, time, importlib.util, ctypes
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
p = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\hud3.py"], creationflags=0x08000000)
time.sleep(2.5)
for i in range(6):
    ge.move(1200 + i*40, 700); time.sleep(0.15)
time.sleep(0.4)
ge.shot(r"D:\嘎嘎大鱼\eye-test\hud_active.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\hud_active.png").convert('RGB')
im.crop((1050, 580, 1650, 900)).save(r"D:\嘎嘎大鱼\eye-test\hud_active_crop.png")
# 统计蓝色像素
n = 0
for px in im.crop((1150, 620, 1450, 820)).getdata():
    if px[2] > 170 and px[1] > 130 and px[0] < 150: n += 1
print("blue_px", n, "alive", p.poll() is None)
p.kill()
