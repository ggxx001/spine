import ctypes, time, glob, os
u = ctypes.windll.user32
def hold(vks, dur=0.35):
    for v in vks: u.keybd_event(v, 0, 0, 0)
    time.sleep(dur)
    for v in reversed(vks): u.keybd_event(v, 0, 2, 0)
    time.sleep(0.2)
hold([0x11, 0x12, 0x52])
time.sleep(1.2)
for v in (0x41, 0x53):
    u.keybd_event(v, 0, 0, 0); time.sleep(0.12); u.keybd_event(v, 0, 2, 0); time.sleep(0.5)
time.sleep(1.0)
hold([0x11, 0x12, 0x52])
time.sleep(8)
print(open(r"C:\gdm\rec.log", encoding="utf-8").read()[-400:])
print(sorted(os.path.basename(p) for p in glob.glob(r"D:\嘎嘎大鱼\demo-mouse\rec-*.mp4"))[-2:])
