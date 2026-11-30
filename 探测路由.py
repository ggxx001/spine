# 探测路由.py —— SPA 侧栏没有 href，只能「点一下、读地址」把真实路由记下来
import os, sys, json, time
from websockets.sync.client import connect
BASE = r"<WORKSPACE>"
OUT = os.path.join(BASE, "训练", "ui-detect", "创作者地图", "路由.json")
HOME = "https://member.bilibili.com/platform/home"
TARGETS = ["稿件管理", "数据中心", "收益中心", "评论管理", "粉丝管理", "互动管理", "设置"]
if len(sys.argv) > 1:
    TARGETS = sys.argv[1:]   # 命令行指定要学的名字
POS_JS = r"""(() => {
  const want = %s;
  const els = [...document.querySelectorAll("div,li,span,a,button")];
  const cands = els.filter(e => (e.innerText || "").trim().includes(want) && e.getBoundingClientRect().width > 8 && e.getBoundingClientRect().height > 10);
  cands.sort((a,b) => a.getBoundingClientRect().width * a.getBoundingClientRect().height - b.getBoundingClientRect().width * b.getBoundingClientRect().height);
  const hit = cands[0];
  if (!hit) return null;
  const r = hit.getBoundingClientRect();
  return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
})()"""

CLICK_JS = r"""(() => {
  const want = %s;
  const els = [...document.querySelectorAll("div,li,span,a,button")];
  const cands = els.filter(e => (e.innerText || "").trim().includes(want) && e.getBoundingClientRect().width > 8 && e.getBoundingClientRect().height > 10);
  cands.sort((a,b) => a.getBoundingClientRect().width * a.getBoundingClientRect().height - b.getBoundingClientRect().width * b.getBoundingClientRect().height);
  const hit = cands[0];
  if (!hit) return "NOT_FOUND";
  hit.click();
  return "CLICKED";
})()"""

def main():
    import urllib.request
    d = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=10).read().decode())
    pid = [p for p in d if p.get("type") == "page"][0]["id"]
    ws = connect("ws://127.0.0.1:9222/devtools/page/" + pid, max_size=None, open_timeout=15, legacy=True)
    mid = 0
    def call(method, params=None):
        nonlocal mid
        mid += 1; myid = mid
        ws.send(json.dumps({"id": myid, "method": method, "params": params or {}}))
        t0 = time.time()
        while time.time() - t0 < 25:
            m = json.loads(ws.recv())
            if m.get("id") == myid: return m
        return {}
    def js(expr):
        r = call("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        return (r.get("result") or {}).get("result", {}).get("value")
    found = {}
    if os.path.exists(OUT):
        try: found = json.load(open(OUT, encoding="utf-8"))
        except Exception: found = {}
    for t in TARGETS:
        if found.get(t, {}).get("url"): continue
        call("Page.navigate", {"url": HOME}); time.sleep(4)
        pos = js(POS_JS % json.dumps(t))
        res = "NOT_FOUND"
        if pos:
            # 真实鼠标事件（JS click 对 SPA 路由常无效）
            for typ in ("mousePressed", "mouseReleased"):
                call("Input.dispatchMouseEvent", {"type": typ, "x": pos["x"], "y": pos["y"],
                                                 "button": "left", "clickCount": 1})
            res = "CLICKED"
        time.sleep(3)
        url = js("location.href")
        if res == "CLICKED" and url and url != HOME:
            found[t] = {"url": url, "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
            print(t, "->", url, flush=True)
        else:
            print(t, "-> 未跳转（%s）" % res, flush=True)
    ws.close()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(found, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "routes": len(found)}, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())