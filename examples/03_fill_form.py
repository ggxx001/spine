# -*- coding: utf-8 -*-
"""03 填表 —— 点中输入框、把字打进去，用回执 ok + 页面标记确认字真落进了那个框。

跑法：
    python examples/03_fill_form.py          # 默认 --dry：只解析「名称」输入框在哪，不点不打
    python examples/03_fill_form.py --live   # 真点 + 真打字（只落在夹具窗口里）

期望输出：
    DRY  输入框落点 [x, y]（没点没打）。加 --live 才真动
    ——或——
    LIVE 打字回执 rc=0 ok=True（引擎的验收关），且页面标记 = 已填：张三
    PASS 回执 ok=True，且「张三」真的落进了输入框
退出码：默认形态=0（保证项）/ --live 判红=1 / 缺前置=2

--live 是实验形态（2026-12-06 复审口径）：引擎的打字验收关要「自己回读焦点控件」，没启用时
判红回 rc=1（why 里写「追加模式没顶掉原文…缺独立证据＝不放行…这次没启用」）。
那种情况示例照样红，但会额外打一行「动作已生效（页面标记变了），失败在引擎验收关」+ why 原文。

为什么用 type 而不是 settext：Chromium 不把渲染层无障碍树交给 UIA（引擎回执里写明了），
settext 走 UIA 值设置，对网页控件没有抓手；type 是真实键盘注入，对焦点控件一律有效。
"""
from __future__ import annotations

import sys
import time

from _common import EdgeFixture, die, receipt, say, spine, unique_title

TITLE = unique_title("spine 示例 03 填表")
WANT = "张三"


def main() -> int:
    live = "--live" in sys.argv
    with EdgeFixture(TITLE) as fx:
        if not fx.listed:
            die("窗口没出现", "spine windows 里没有「%s」" % TITLE)
        say("夹具已起：%s（CDP 端口 %d）" % (TITLE, fx.cdp_port))

        if not live:
            # dry 用 find 定位那个输入框：只读不动，也不会碰「落点必须在目标窗口上」那道闸
            rc, out = spine("find", "--window", TITLE, "--by", "web", "--name", "名称",
                            "--dry", "--no-write", env=fx.env())
            d = receipt(out)
            at = d.get("center") or d.get("at") or (d.get("rect") and [d["rect"][0], d["rect"][1]])
            if not at:
                die("--dry 没给落点", "回执：%s" % out[:400])
            say("DRY  输入框落点 %s（没点没打）。加 --live 才真动" % (at,))
            return 0

        # 1) 点中输入框（焦点落到可输入控件里，引擎会自己核一遍）
        rc, out = spine("act", "--window", TITLE, "--name", "名称", env=fx.env())
        d = receipt(out)
        say("点击回执：rc=%s ok=%s at=%s" % (rc, d.get("ok"), d.get("at")))

        # 2) 打字（真实键盘注入，落在当前焦点上）。回执的 ok 就是通过条件——
        #    引擎自己会回读焦点控件（UIA 实时，不认执行器自报）；页面真值只用来复核，不能顶替回执。
        rc2, out2 = spine("type", "--text", WANT, env=fx.env())
        d2 = receipt(out2)
        say("打字回执：rc=%s ok=%s" % (rc2, d2.get("ok")))

        # 3) 页面真值（夹具把值写进 #marker）——只作复核证据，不作通过条件
        deadline = time.time() + 5
        marker = fx.page_marker()
        while time.time() < deadline and ("已填：" + WANT) not in marker:
            time.sleep(0.2)
            marker = fx.page_marker()
        say("页面标记 =", marker)
        if rc2 != 0 or not d2.get("ok"):
            if ("已填：" + WANT) in marker:
                say("动作已生效（页面标记变了 → %r），失败在引擎验收关" % marker)
                say("  引擎 why 原文：%s" % str(d2.get("why") or "")[:400])
            die("打字回执没过", "rc=%s why=%s（页面标记=%r——字到了，但引擎的验收关没绿，"
                "以回执为准）" % (rc2, str(d2.get("why") or "")[:400], marker))
        if ("已填：" + WANT) not in marker:
            die("没填进去", "回执 ok 但页面标记没出现「已填：%s」：%r" % (WANT, marker))
        say("PASS 回执 ok=True，且「%s」真的落进了输入框（rc=%s）" % (WANT, rc2))
        return 0


if __name__ == "__main__":
    sys.exit(main())
