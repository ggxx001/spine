
import os
from PIL import Image
d = r"D:\嘎嘎大鱼\eye-test"
im = Image.open(os.path.join(d, "shot.png")).convert("RGB")
im.resize((1024, int(im.height*1024/im.width)), Image.LANCZOS).save(os.path.join(d, "shot_small.jpg"), quality=72)
print("ok")
