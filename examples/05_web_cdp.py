# -*- coding: utf-8 -*-
"""05 网页 CDP —— 直接跟浏览器的调试端口说话，把 DOM 读出来；再让脊髓用同一份页面找控件。

跑法：
    python examples/05_web_cdp.py
期望输出：
    CDP  页面标题 = spine 示例 05 网页 CDP
    CDP  Runtime.evaluate → {"buttons":1,"links":2,"name_value":""}
    脊髓 find --by web → layer=L1w rect=[..]
    PASS CDP 与脊髓看到的是同一个页面、同一个按钮
退出码：0 通过 / 1 对不上 / 2 缺前置

它说明的是「脊髓的 web 层不是另起一套浏览器」：示例自己开的 --app 窗口和调试端口，
脊髓通过 SPINE_CDP_PORTS 找到它，于是两边读到的是同一个 DOM。
"""
from __future__ import annotations

import json
import sys
import urllib.request

from _common import EdgeFixture, die, receipt, say, spine, unique_title

TITLE = unique_title("spine 示例 05 网页 CDP")
JS = """(() => {
  const b = document.querySelectorAll('button');
  const a = document.querySelectorAll('nav a');
  const n = document.getElementById('name');
  return JSON.stringify({buttons: b.length, links: a.length, name_value: n ? n.value : null,
                         save_text: b.length ? b[0].textContent : null});
})()"""


def cdp_eval(ws_url: str, expr: str, timeout: float = 10.0) -> dict:
    """最小 CDP 客户端：连 ws，发 Runtime.evaluate，等 id 对得上的那条回。"""
    from websockets.sync.client import connect

    with connect(ws_url, open_timeout=timeout, close_timeout=2) as ws:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                            "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
        deadline = timeout
        while deadline > 0:
            msg = json.loads(ws.recv(timeout=timeout))
            if msg.get("id") == 1:
                return msg
            deadline -= 0.5
    raise TimeoutError("CDP 没回 id=1")


def main() -> int:
    with EdgeFixture(TITLE) as fx:
        if not fx.listed:
            die("窗口没出现", "spine windows 里没有「%s」" % TITLE)
        say("夹具已起：%s（CDP 端口 %d）" % (TITLE, fx.cdp_port))

        page = None
        for p in fx.pages():
            if p.get("url", "").endswith("fixture.html"):
                page = p
                break
        if not page:
            die("拿不到页面", "/json/list 里没有 fixture.html")
        say("CDP  页面标题 =", page.get("title"))

        msg = cdp_eval(page["webSocketDebuggerUrl"], JS)
        raw = msg.get("result", {}).get("result", {}).get("value")
        if not raw:
            die("evaluate 失败", json.dumps(msg, ensure_ascii=False)[:400])
        dom = json.loads(raw)
        say("CDP  Runtime.evaluate →", json.dumps(dom, ensure_ascii=False))
        if dom.get("buttons") != 1 or dom.get("links") != 2:
            die("DOM 形状不对", "期望 1 个按钮 2 个链接，实测 %s" % dom)

        rc, out = spine("find", "--window", TITLE, "--by", "web", "--name", "保存", "--no-write", env=fx.env())
        d = receipt(out)
        say("脊髓 find --by web → layer=%s rect=%s" % (d.get("layer"), d.get("rect")))
        if rc != 0 or not d.get("ok") or d.get("layer") != "L1w":
            die("脊髓没从同一份 DOM 里找到按钮", "rc=%s ok=%s layer=%s" % (rc, d.get("ok"), d.get("layer")))
        say("PASS CDP 与脊髓看到的是同一个页面、同一个按钮")
        return 0


if __name__ == "__main__":
    sys.exit(main())

