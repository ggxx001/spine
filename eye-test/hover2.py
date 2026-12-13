import importlib.util, time
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
w = ge.focus("创作中心")
print("focus:", w)
time.sleep(0.8)
ge.move(1699, 483)
ge.shot(r"C:\gdm\hover2.png")
from PIL import Image
im = Image.open(r"C:\gdm\hover2.png").convert("RGB")
im.crop((1450, 400, 2100, 620)).save(r"C:\gdm\hover2_crop.png")
print("ok")
