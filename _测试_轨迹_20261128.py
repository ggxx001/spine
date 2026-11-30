# -*- coding: utf-8 -*-
"""轨迹缓存单测（2026-11-28.13）：不碰真屏幕，用假窗口画面验「命中/失效」四条。"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 轨迹
import 识屏

from PIL import Image

OUT = []
TMP = os.path.join(HERE, "_tmp_轨迹单测.png")


def _img(color=(250, 250, 250), text_box=None):
    im = Image.new("RGB", (400, 300), color)
    if text_box:
        from PIL import ImageDraw
        d = ImageDraw.Draw(im)
        d.rectangle(text_box, fill=(0, 0, 0))
    return im


WIN = {"hwnd": 1, "title": "轨迹单测", "rect": [100, 100, 400, 300]}
BOX = [160, 150, 120, 40]   # 屏幕坐标：窗口内 (60,50)-(180,90)


def _install(img):
    识屏.capture_window = lambda hwnd: (img, {"ms": 0, "via": "fake"})


def main():
    orig_cap = 识屏.capture_window
    orig_cache = 轨迹.CACHE
    轨迹.CACHE = os.path.join(HERE, "_tmp_轨迹缓存.json")
    if os.path.exists(轨迹.CACHE):
        os.remove(轨迹.CACHE)
    img1 = _img(text_box=(60, 50, 180, 90))
    _install(img1)
    # 1 记住后能回忆
    a = 轨迹.remember(WIN, "按钮甲", [220, 170], BOX, source="ocr")
    hit = 轨迹.recall(WIN, "按钮甲")
    OUT.append({"case": "记住后命中", "pass": bool(a and hit and hit["at"] == [220, 170])})
    # 2 画面变了就不认（文字被换掉）
    img2 = _img(text_box=(60, 50, 180, 90))
    img2.putpixel((100, 200), (255, 0, 0))
    img2 = Image.new("RGB", (400, 300), (250, 250, 250))
    _install(img2)
    hit2 = 轨迹.recall(WIN, "按钮甲")
    OUT.append({"case": "画面变了不认", "pass": hit2 is None})
    # 3 窗口尺寸变化超 6% 不认
    _install(img1)
    win2 = {"hwnd": 1, "title": "轨迹单测", "rect": [100, 100, 460, 300]}
    hit3 = 轨迹.recall(win2, "按钮甲")
    OUT.append({"case": "窗口变大不认", "pass": hit3 is None})
    # 4 过期不认
    d = 轨迹._load()
    for k, v in d["items"].items():
        v["made"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 40 * 86400))
    轨迹._save(d)
    hit4 = 轨迹.recall(WIN, "按钮甲")
    OUT.append({"case": "过期不认", "pass": hit4 is None})
    # 5 forget
    img3 = _img(text_box=(60, 50, 180, 90))
    _install(img3)
    轨迹.remember(WIN, "按钮乙", [230, 180], BOX)
    n = 轨迹.forget("按钮乙")
    OUT.append({"case": "forget 删得掉", "pass": n == 1 and 轨迹.recall(WIN, "按钮乙") is None})
    识屏.capture_window = orig_cap
    轨迹.CACHE = orig_cache
    for p in (轨迹.CACHE,):
        pass
    ok = sum(1 for r in OUT if r["pass"])
    print(json.dumps({"pass": ok, "total": len(OUT), "cases": OUT}, ensure_ascii=False, indent=1))
    return 0 if ok == len(OUT) else 1


if __name__ == "__main__":
    sys.exit(main())
