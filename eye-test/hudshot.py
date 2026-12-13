import time, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
x, y = 1250, 780
for i in range(12):
    ge.move(x + i*3, y); time.sleep(0.2)
ge.shot(r"D:\嘎嘎大鱼\eye-test\hud_final.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\hud_final.png").convert('RGB')
im.crop((940, 0, 1620, 120)).save(r"D:\嘎嘎大鱼\eye-test\hud_badge.png")
im.crop((1120, 640, 1400, 920)).save(r"D:\嘎嘎大鱼\eye-test\hud_ring.png")
out = Image.new('RGB', (680, 400), (12, 14, 20))
b = Image.open(r"D:\嘎嘎大鱼\eye-test\hud_badge.png"); r2 = Image.open(r"D:\嘎嘎大鱼\eye-test\hud_ring.png")
out.paste(b, (10, 10)); out.paste(r2, (300, 140))
out.save(r"D:\嘎嘎大鱼\eye-test\hud_demo.jpg", quality=80)
print("ok")
