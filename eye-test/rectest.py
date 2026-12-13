import ctypes, time, importlib.util
u = ctypes.windll.user32
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)

def tap(vk, mods=()):
    for m in mods: u.keybd_event(m, 0, 0, 0)
    u.keybd_event(vk, 0, 0, 0); time.sleep(0.05); u.keybd_event(vk, 0, 2, 0)
    for m in reversed(mods): u.keybd_event(m, 0, 2, 0)

tap(0x52, (0x11, 0x12))   # Ctrl+Alt+R 开始
time.sleep(1.2)
ge.move(500, 900); time.sleep(0.4)
ge.click()
time.sleep(0.3)
tap(0x41)                 # 敲个 A 让按键显示出来
time.sleep(0.4)
ge.move(900, 700); time.sleep(0.3); ge.click()
time.sleep(0.5)
tap(0x1B)                 # Esc
time.sleep(0.5)
tap(0x52, (0x11, 0x12))   # 停止
time.sleep(4.0)
import os, glob
files = sorted(glob.glob(r"D:\嘎嘎大鱼\demo-mouse\rec-*.mp4"))
print("videos:", [(os.path.basename(f), os.path.getsize(f)) for f in files])
