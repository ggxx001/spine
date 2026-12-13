# -*- coding: utf-8 -*-
from PIL import Image
import os
d = r"D:\嘎嘎大鱼\eye-test\ref"
ims = [Image.open(os.path.join(d, f"f{i}.png")).convert("RGB") for i in (1,2,3)]
w = 460
sized = [im.resize((w, int(im.height*w/im.width)), Image.LANCZOS) for im in ims]
H = sum(i.height for i in sized)
out = Image.new("RGB", (w, H), "black")
y = 0
for s in sized:
    out.paste(s, (0, y)); y += s.height
p = os.path.join(d, "strip.jpg")
out.save(p, quality=78)
print("ok", out.size, os.path.getsize(p))
