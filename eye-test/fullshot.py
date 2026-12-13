import time, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
for i in range(10):
    ge.move(1200 + i*4, 800); time.sleep(0.25)
time.sleep(0.3)
ge.shot(r"D:\嘎嘎大鱼\eye-test\full.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\full.png").convert('RGB')
im.resize((1100, int(im.height*1100/im.width)), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\full_small.jpg", quality=78)
print("ok")
