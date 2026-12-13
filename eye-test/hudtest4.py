import subprocess, time, importlib.util, os, ctypes
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)

def count_ring(x, y):
    from PIL import ImageGrab
    im = ImageGrab.grab(bbox=(x-60, y-60, x+60, y+60), all_screens=True).convert('RGB')
    n = 0
    for px in im.getdata():
        if px[2] > 170 and px[1] > 130 and px[0] < 150: n += 1
    return n

# 先确认当前没有提示器在跑
subprocess.run(['taskkill', '/F', '/IM', 'python.exe'], capture_output=True) if False else None

x, y = 1300, 760
print("before(no action):", count_ring(x, y))
ge.move(x, y); time.sleep(0.9)
ge.move(x+5, y+5); time.sleep(0.4)
print("while_acting:", count_ring(x, y))
time.sleep(4.5)
print("after_idle:", count_ring(x, y))
procs = subprocess.run(['wmic','process','where',"name='python.exe'",'get','commandline'], capture_output=True, text=True)
print("hud_running:", 'hud4.py' in (procs.stdout or ''))
