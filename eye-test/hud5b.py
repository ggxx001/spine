import time, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
x, y = 1250, 780
for i in range(16):
    ge.move(x + i*3, y); time.sleep(0.22)
time.sleep(0.5)
ge.shot(r"D:\嘎嘎大鱼\eye-test\hud5b.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\hud5b.png").convert('RGB')
im.crop((940, 0, 1630, 120)).save(r"D:\嘎嘎大鱼\eye-test\hud5b_badge.png")
im.crop((1130, 670, 1380, 900)).save(r"D:\嘎嘎大鱼\eye-test\hud5b_ring.png")
out = Image.new('RGB', (710, 360), (14, 16, 24))
out.paste(Image.open(r"D:\嘎嘎大鱼\eye-test\hud5b_badge.png"), (0, 0))
out.paste(Image.open(r"D:\嘎嘎大鱼\eye-test\hud5b_ring.png"), (240, 130))
out.save(r"D:\嘎嘎大鱼\eye-test\hud5b_demo.jpg", quality=84)
print("ok")
