import ctypes, time, json, os, importlib.util
u = ctypes.windll.user32
PERM = r"D:\嘎嘎大鱼\eye-test\perm.json"
def perm():
    try: return json.load(open(PERM, encoding='utf-8'))
    except Exception: return {}
def tap():
    for k in (0x11, 0x12, 0x47):
        u.keybd_event(k, 0, 0, 0)
    time.sleep(0.08)
    for k in (0x47, 0x12, 0x11):
        u.keybd_event(k, 0, 2, 0)
    time.sleep(0.4)
print("before", perm())
tap(); print("after1", perm())
tap(); print("after2", perm())
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
ge.shot(r"D:\嘎嘎大鱼\eye-test\btn2.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\btn2.png").convert('RGB')
im.crop((2200, 1300, 2560, 1400)).resize((720, 200), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\btn2_crop.png")
print("shot ok")
