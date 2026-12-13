import importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
ge.move(1699, 483)
ge.shot(r"C:\gdm\hover.png")
from PIL import Image
im = Image.open(r"C:\gdm\hover.png").convert("RGB")
im.crop((1500, 380, 2100, 600)).save(r"C:\gdm\hover_crop.png")
print("ok")
