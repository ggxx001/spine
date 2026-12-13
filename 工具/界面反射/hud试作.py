# -*- coding: utf-8 -*-
"""脊髓 HUD 试作档：真按钮上真的画一层，用来判断好不好看（不是示意图）。

2026-12-13 fix-hud-unify：这份文件不再有自己的绘制代码 —— 它只是 `hud_画.render`
   的**假数据档**（`--fake`），与 `hud真流.py` 共用同一份绘制与同一个数据层。
   `*1.5` 常量已删：尺寸签显示的是 逻辑宽 × **实测** scale。

用法：python hud试作.py --fake --rect 189,213,73,33 --state ok
"""
import argparse
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hud_画
import hud_数据

log = logging.getLogger("hud试作")


def build(a):
    """命令行参数 → 一帧（假数据）。"""
    x, y, w, h = [int(v) for v in a.rect.split(",")]
    box = hud_数据.fake_box(x, y, w, h)
    C = hud_画.OK if a.state == "ok" else hud_画.FAIL
    return hud_画.frame_试作(box, C, a.verb, a.step,
                             hud_数据.fake_card(a.state), a.foot)


def paint(ov, frame):
    """一帧交给 hud_画.render。与 hud真流.paint 是同一个函数。"""
    return hud_画.render(ov.cv, frame)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rect", default="189,213,73,33")
    ap.add_argument("--state", default="ok")           # ok | fail
    ap.add_argument("--verb", default="click · Button「新会话」")
    ap.add_argument("--step", default="4/8")
    ap.add_argument("--ms", default="940ms")
    ap.add_argument("--secs", type=float, default=9.0)
    ap.add_argument("--foot", default="")
    ap.add_argument("--fake", action="store_true",
                    help="显式声明这是假数据档（本档本来就只跑假数据）")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if not a.fake:
        log.info("试作档只跑假数据；建议加 --fake 表明这一点")

    frame = build(a)
    ov = hud_画.Overlay(alpha=0.97)
    # 卡片左右翻转用整屏宽；frame 里的几何全是逻辑像素，这里也换成逻辑宽
    frame["screen_w"] = ov.w / float(frame["scale"])
    paint(ov, frame)
    ov.schedule_click_through(60)
    ov.after(int(a.secs * 1000), ov.close)
    ov.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
