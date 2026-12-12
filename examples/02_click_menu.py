# -*- coding: utf-8 -*-
"""02 点菜单 —— 真点一下夹具里的「文件(F)」，用页面标题当真值确认它真被点开了。

跑法：
    python examples/02_click_menu.py          # 默认 --dry：只解析落点，不点
    python examples/02_click_menu.py --live   # 真点（只点夹具窗口内的那个链接）

期望输出：
    DRY  落点 [x, y]（没点）。加 --live 才真点
    ——或——
    LIVE 回执 rc=0 ok=True，且页面标记 = 菜单已开
    PASS 回执 ok=True，且菜单真的开了
退出码：默认形态=0（保证项）/ --live 判红=1 / 缺前置=2

--live 是实验形态（2026-12-06 复审口径）：引擎的验收关要求「画面变化带调用方 nonce」，
网页链接只改 document.title 时它会判红并回 rc=1（why 里写「严格_差分新命中…」）。
那种情况示例照样红，但会额外打一行「动作已生效（页面标记变了），失败在引擎验收关」+ why 原文，
让人一眼看出失败在引擎证据关，而不是打包/夹具问题。
"""
from __future__ import annotations

import sys
import time

from _common import EdgeFixture, die, receipt, say, spine, unique_title

TITLE = unique_title("spine 示例 02 点菜单")


def main() -> int:
    live = "--live" in sys.argv
    with EdgeFixture(TITLE) as fx:
        if not fx.listed:
            die("窗口没出现", "spine windows 里没有「%s」" % TITLE)
        say("夹具已起：%s（CDP 端口 %d）" % (TITLE, fx.cdp_port))
        marker0 = fx.page_marker()
        say("点前标记：", marker0)

        if not live:
            # dry 用 find 拿落点：find 只读不动，也不带「落点必须在目标窗口上」那道闸
            rc, out = spine("find", "--window", TITLE, "--by", "web", "--name", "文件(F)",
                            "--dry", "--no-write", env=fx.env())
            d = receipt(out)
            at = d.get("center") or d.get("at") or (d.get("rect") and [d["rect"][0], d["rect"][1]])
            if not at:
                die("--dry 没给落点", "回执：%s" % out[:400])
            if fx.page_marker() != marker0:
                die("--dry 竟然点了", "页面标记变了：%r → %r" % (marker0, fx.page_marker()))
            say("DRY  落点 %s（没点）。加 --live 才真点" % (at,))
            return 0

        # 引擎没有 --live 开关：默认就是真点，--dry 才是不点
        rc, out = spine("act", "--window", TITLE, "--name", "文件(F)", env=fx.env())
        d = receipt(out)
        say("回执：rc=%s ok=%s layer=%s at=%s" % (rc, d.get("ok"), d.get("layer"), d.get("at")))

        deadline = time.time() + 5
        marker = fx.page_marker()
        while time.time() < deadline and "菜单已开" not in marker:
            time.sleep(0.2)
            marker = fx.page_marker()
        say("LIVE 点完页面标记 =", marker)
        # 通过条件只认回执 ok（复审 m1）；页面标记作复核——点真到了但回执红，
        # 说明引擎验收关有问题，示例就该红，不该拿页面真值替它开绿灯。
        if rc != 0 or not d.get("ok"):
            if "菜单已开" in marker:
                # 判红但点真到了：把「失败在引擎的验收关」写在第一行，别让人误以为是打包坏了
                say("动作已生效（页面标记变了 → %r），失败在引擎验收关" % marker)
                say("  引擎 why 原文：%s" % str(d.get("why") or "")[:400])
            die("点击回执没过", "rc=%s why=%s（页面标记=%r）" % (rc, str(d.get("why") or "")[:400], marker))
        if "菜单已开" not in marker:
            die("菜单没开", "回执 ok 但页面标记没变（点到了别处？）：%r" % marker)
        say("PASS 回执 ok=True，且菜单真的开了（rc=%s）" % rc)
        return 0


if __name__ == "__main__":
    sys.exit(main())
