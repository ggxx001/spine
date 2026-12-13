
import os, time
from PIL import ImageGrab
d = r"D:\嘎嘎大鱼\eye-test"
os.makedirs(d, exist_ok=True)
t0 = time.time()
im = ImageGrab.grab(all_screens=True)
p = os.path.join(d, "shot.png")
im.save(p)
print("size", im.size, "ms", int((time.time()-t0)*1000), "file", os.path.getsize(p))
