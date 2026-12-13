import importlib.util, os
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
p = r"D:\嘎嘎大鱼\eye-test\now.png"
ge.shot(p)
from PIL import Image
im = Image.open(p).convert("RGB")
im.resize((1024, int(im.height*1024/im.width)), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\now_small.jpg", quality=72)
print("ok")
