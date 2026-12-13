import subprocess, time, os, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
from PIL import ImageGrab

def blue_near(x, y, r=70):
    im = ImageGrab.grab(bbox=(x-r, y-r, x+r, y+r), all_screens=True).convert('RGB')
    n = 0
    for px in im.getdata():
        if px[2] > 180 and px[1] > 140 and px[0] < 140:
            n += 1
    return n

p = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\hud3.py"], creationflags=0x08000000)
time.sleep(2.0)
x, y = 1300, 760
print("idle_blue", blue_near(x, y))
ge.move(x, y)
time.sleep(0.6)
print("active_blue", blue_near(x, y))
time.sleep(3.0)
print("after_3s_blue", blue_near(x, y))
time.sleep(10.0)
print("proc_alive", p.poll() is None)
p.kill()
