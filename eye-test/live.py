# -*- coding: utf-8 -*-
import time, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
start = ge.pos()
print("起点", start)
cx, cy, r = 1280, 720, 140
# 慢慢画一个方框，她能看见光标在动
pts = [(cx-r, cy-r), (cx+r, cy-r), (cx+r, cy+r), (cx-r, cy+r), (cx-r, cy-r)]
for (x, y) in pts:
    for k in range(6):
        px = (x if k == 5 else (cx + (x-cx)*k/5.0))
        py = (y if k == 5 else (cy + (y-cy)*k/5.0))
        ge.move(px, py); time.sleep(0.05)
    time.sleep(0.12)
ge.move(*start)
print("回位", ge.pos())
print("shot", ge.shot(r"D:\嘎嘎大鱼\eye-test\live.jpg", 0.42))
