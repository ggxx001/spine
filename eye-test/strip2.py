from PIL import Image
import os
d = r"D:\嘎嘎大鱼\eye-test\ref2"
ims = [Image.open(os.path.join(d, f"f{i}.png")).convert("RGB") for i in (1,2,3) if os.path.exists(os.path.join(d, f"f{i}.png"))]
w = 440
s = [im.resize((w, int(im.height*w/im.width)), Image.LANCZOS) for im in ims]
out = Image.new("RGB", (w, sum(i.height for i in s)), "black")
y = 0
for im in s: out.paste(im, (0, y)); y += im.height
out.save(os.path.join(d, "strip.jpg"), quality=76)
print("ok", out.size)
