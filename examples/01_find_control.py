# -*- coding: utf-8 -*-
"""01 找控件 —— 按「控件身份」找到一个按钮，拿到它的屏幕矩形。

跑法：
    python examples/01_find_control.py            # 只解析，不点（默认）
    python examples/01_find_control.py --verbose

期望输出（最后两行）：
    PASS 找到「保存」：layer=L1w rect=[x, y, w, h] center=[cx, cy]
    PASS 矩形落在夹具窗口 [wx, wy, ww, wh] 内
退出码：0 通过 / 1 没找到或矩形跑出窗口 / 2 缺前置（没有 Edge）

它演示的是「一个源两个形态」里最基础的一环：脊髓自己不知道「保存」是什么，
它只是把 DOM/UIA 里的名字翻成屏幕上的一个矩形，判据归你。
"""
from __future__ import annotations

import sys

from _common import EdgeFixture, die, receipt, say, spine, unique_title

TITLE = unique_title("spine 示例 01 找控件")


def main() -> int:
    verbose = "--verbose" in sys.argv
    with EdgeFixture(TITLE) as fx:
        if not fx.listed:
            die("窗口没出现", "spine windows 里没有「%s」" % TITLE)
        say("夹具已起：%s（CDP 端口 %d）" % (TITLE, fx.cdp_port))

        rc, out = spine("find", "--window", TITLE, "--by", "web", "--name", "保存", "--no-write", env=fx.env())
        d = receipt(out)
        if verbose:
            say("回执：", out[:600])

        if rc != 0 or not d.get("ok"):
            die("没找到控件", "find 退出码 %s，回执 ok=%s，layer=%s" % (rc, d.get("ok"), d.get("layer")))

        rect = d.get("rect") or []
        center = d.get("center") or []
        if len(rect) != 4 or len(center) != 2:
            die("回执缺矩形", "rect=%r center=%r" % (rect, center))
        say("PASS 找到「保存」：layer=%s rect=%s center=%s" % (d.get("layer"), rect, center))

        # 判据：矩形必须落在夹具窗口内 —— 这是「找对了」而不是「碰巧有个数」的证明
        rc_w, out_w = spine("windows", env=fx.env())
        win = None
        for w in (receipt(out_w).get("windows") or []):
            if TITLE in (w.get("title") or ""):
                win = w
                break
        if not win:
            die("拿不到窗口矩形", "windows 回执里没有目标窗口")
        wx, wy, ww, wh = win["rect"]
        x, y, w, h = rect
        inside = wx <= x and wy <= y and x + w <= wx + ww and y + h <= wy + wh
        if not inside:
            die("矩形跑出窗口", "控件 rect=%r 不在窗口 rect=%r 内" % (rect, win["rect"]))
        say("PASS 矩形落在夹具窗口 %r 内" % (win["rect"],))
        return 0


if __name__ == "__main__":
    sys.exit(main())

