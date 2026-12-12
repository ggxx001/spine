# -*- coding: utf-8 -*-
"""04 OCR 找字 —— 不靠无障碍树，纯看像素把字找出来。

跑法：
    python examples/04_ocr_text.py
期望输出：
    PASS OCR 读到 5 行，命中「识别目标」：at=[x, y] text='识 别 目 标 AB （ 123'
    PASS 落点 [x, y] 在夹具窗口 [l, t, r, b] 内
退出码：0 通过 / 1 没找到 / 2 缺前置（这台机器没有 OCR 引擎）

这个示例证明的是 ocr 这一层：它不看 DOM、不看 UIA，只截窗口画面交给 OCR，
所以对没有无障碍树的东西（自绘界面、图片型界面、游戏）也能用。

两个实测到的事实（写在这里免得下一个人再踩）：
  1. Windows OCR 会把中文按字切开，一行读成「识 别 目 标」；引擎按名字匹配的是
     连续子串，所以中文目标要嘛用原文片段、要嘛自己读 text 去掉空格再比。
  2. tkinter 窗口在这里**不适合**当 OCR 夹具：`spine windows` 给的矩形和
     `识屏.capture_window()` 抓到的画面尺寸不是同一套坐标（实测窗口 576x339，
     windows 报 [570,450,864,509]），引擎裁出来只剩标题栏那条，永远只读到 1 行。
     所以这里用 Edge 的本地页面当夹具——它的矩形和画面是一致的。
"""
from __future__ import annotations

import sys

from _common import EdgeFixture, die, receipt, say, spine, unique_title

TITLE = unique_title("spine 示例 04 OCR 找字")
WANT = "识别目标"


def main() -> int:
    with EdgeFixture(TITLE) as fx:
        if not fx.listed:
            die("窗口没出现", "spine windows 里没有「%s」" % TITLE)
        rc, out = spine("find", "--window", TITLE, "--by", "ocr", "--name", WANT,
                        "--no-write", timeout=120)
        d = receipt(out)
        ocr = d.get("ocr") or {}
        say("回执：rc=%s ok=%s layer=%s %s" % (rc, d.get("ok"), d.get("layer"),
                                               ("ocr=%s" % ocr) if ocr else ""))
        at = d.get("at") or d.get("center")
        if not at:
            die("OCR 没找到字", "回执：%s" % (out or "")[:500])
        say("PASS OCR 命中「%s」：at=%s box=%s" % (WANT, at, d.get("box")))

        # 判据一：负对照——同一个窗口里找一个不存在的词，必须找不到。
        # （为什么不用 text 字段：回执超过引擎的折叠阈值时会被裁短，text/ocr 明细会被丢掉，
        #  实测同一条 find 的输出长度 1084 字节时带 text、1000+ 字节带长验收时 text 就没了。
        #  所以这里用「正命中有坐标 + 负对照找不到」来证明它真的在识别，而不是瞎给一个点。）
        rc_neg, out_neg = spine("find", "--window", TITLE, "--by", "ocr", "--name", "QQQ_不存在的词",
                                "--no-write", timeout=120)
        if rc_neg == 0:
            die("负对照误命中", "找一个不存在的词也回了坐标：%s" % (out_neg or "")[:300])
        say("PASS 负对照：不存在的词没有坐标（rc=%s）" % rc_neg)

        # 判据二：落点在自己这个夹具窗口里（自己量窗口，不信回执的自证）
        rc2, out2 = spine("windows")
        rect = next((w.get("rect") for w in (receipt(out2).get("windows") or [])
                     if w.get("title") == TITLE), None)
        if not rect:
            die("量不到窗口", "spine windows 里没有「%s」" % TITLE)
        l, t, r, b = rect[0], rect[1], rect[2], rect[3]
        if not (l <= at[0] <= r and t <= at[1] <= b):
            die("落点不在夹具里", "at=%s rect=%s" % (at, rect))
        say("PASS 落点 %s 在夹具窗口 %s 内" % (at, rect))
        return 0


if __name__ == "__main__":
    sys.exit(main())

