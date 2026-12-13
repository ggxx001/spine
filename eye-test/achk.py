from PIL import Image
im = Image.open(r'D:\嘎嘎大鱼\eye-test\_badge.png').convert('RGBA')
a = im.split()[3]
nz = sum(1 for v in a.getdata() if v > 20)
print("size", im.size, "nz_alpha_px", nz, "of", im.size[0]*im.size[1])
im2 = Image.open(r'D:\嘎嘎大鱼\eye-test\_ring.png').convert('RGBA')
a2 = im2.split()[3]
print("ring nz", sum(1 for v in a2.getdata() if v > 20))
