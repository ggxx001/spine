import importlib.util, os
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
ge.move(1400, 700)
p = r"D:\嘎嘎大鱼\eye-test\hud_shot.png"
ge.shot(p)
from PIL import Image
im = Image.open(p).convert('RGB')
im.resize((1000, int(im.height*1000/im.width)), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\hud_shot.jpg", quality=72)
print("ok")
