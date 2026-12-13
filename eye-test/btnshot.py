import importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
ge.shot(r"D:\嘎嘎大鱼\eye-test\btn_shot.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\btn_shot.png").convert('RGB')
im.crop((2200, 1290, 2560, 1420)).resize((540, 195), Image.LANCZOS).save(r"D:\嘎嘎大鱼\eye-test\btn_crop.png")
print("ok")
