# -*- coding: utf-8 -*-
"""只在画面真的变了的时候才叫我看。
用法：
  python diff.py init  x y w h            # 记下基线
  python diff.py check x y w h [阈值]      # 变了就存图并打印 CHANGED，没变打印 SAME
本地算像素差，不花 token。
"""
import sys, os, json
from PIL import ImageGrab, ImageChops, Image

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, '_diff_base.png')
OUT = os.path.join(HERE, '_diff_now.png')

def grab(x, y, w, h):
    return ImageGrab.grab(bbox=(int(x), int(y), int(x) + int(w), int(y) + int(h)), all_screens=True).convert('RGB')

def ratio(a, b):
    d = ImageChops.difference(a, b).convert('L')
    hist = d.histogram()
    changed = sum(hist[24:])
    total = a.width * a.height
    return changed / float(total)

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'check'
    x, y, w, h = [int(v) for v in sys.argv[2:6]]
    im = grab(x, y, w, h)
    if mode == 'init':
        im.save(BASE)
        print('baseline saved', im.size)
        return
    th = float(sys.argv[6]) if len(sys.argv) > 6 else 0.012
    if not os.path.exists(BASE):
        im.save(BASE); print('NO_BASELINE saved'); return
    old = Image.open(BASE).convert('RGB')
    if old.size != im.size:
        im.save(BASE); print('SIZE_CHANGED'); return
    r = ratio(old, im)
    if r >= th:
        im.save(OUT); im.save(BASE)
        print('CHANGED %.3f %s' % (r, OUT))
    else:
        print('SAME %.3f' % r)

if __name__ == '__main__':
    main()
