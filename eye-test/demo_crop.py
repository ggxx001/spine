import importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
SW, SH = ge.screen()
ws = [w for w in ge.windows() if (w['rect'][2]-w['rect'][0]) > 400 and (w['rect'][3]-w['rect'][1]) > 300
      and w['rect'][0] >= 0 and w['rect'][1] >= 0]
print("窗口索引（不看像素）:")
for w in ws[:6]:
    r = w['rect']
    print("  %-40s pid=%-6d %dx%d @%d,%d" % (w['title'][:40], w['pid'], r[2]-r[0], r[3]-r[1], r[0], r[1]))
t = next(w for w in ws if 'DeepSeek Harness' in w['title'])
x0, y0, x1, y1 = t['rect']
ge.shot(r"D:\嘎嘎大鱼\eye-test\crop_demo_full.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\crop_demo_full.png")
im.crop((x0, y0, x0+820, y0+120)).save(r"D:\嘎嘎大鱼\eye-test\crop_demo.png")
print("crop from", x0, y0, "window:", t['title'][:40])
