import ctypes, time, importlib.util, glob, os
u = ctypes.windll.user32
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
def tap(vk, mods=()):
    for m in mods: u.keybd_event(m, 0, 0, 0)
    u.keybd_event(vk, 0, 0, 0); time.sleep(0.05); u.keybd_event(vk, 0, 2, 0)
    for m in reversed(mods): u.keybd_event(m, 0, 2, 0)
before = set(glob.glob(r"D:\嘎嘎大鱼\demo-mouse\rec-*.mp4"))
tap(0x52, (0x11, 0x12))
time.sleep(1.5)
ge.move(700, 900); time.sleep(0.4); ge.click(); time.sleep(0.3)
tap(0x41); time.sleep(0.5)
ge.move(1100, 700); time.sleep(0.4); ge.click(); time.sleep(0.4)
tap(0x1B); time.sleep(0.6)
tap(0x52, (0x11, 0x12))
time.sleep(6)
after = set(glob.glob(r"D:\嘎嘎大鱼\demo-mouse\rec-*.mp4")) - before
print("new:", [(os.path.basename(p), os.path.getsize(p)) for p in after])
