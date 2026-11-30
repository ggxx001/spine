# 枚举网页.py —— 用 CDP 把当前页面所有可点元素列出来（文字/标签/坐标），B站这类网站靠它
# 用法: python 枚举网页.py [--url U] [--out 文件.json]
import os, sys, json, time, argparse
try:
    from websockets.sync.client import connect
except Exception:
    print(json.dumps({"ok": False, "error": "没有 websockets 库"}, ensure_ascii=False)); sys.exit(2)
BASE = r"<WORKSPACE>"
JS = r"""(() => {
  const seen = new Set(); const out = [];
  const sel = "a,button,[role=button],input[type=button],input[type=submit],[class*=btn],[class*=button]";
  document.querySelectorAll(sel).forEach(e => {
    const r = e.getBoundingClientRect();
    const t = (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 40);
    if (!t || r.width < 8 || r.height < 8) return;
    const key = t + "@" + Math.round(r.left) + "," + Math.round(r.top);
    if (seen.has(key)) return; seen.add(key);
    out.push({ href: (e.getAttribute ? (e.getAttribute("href") || "") : ""), text: t, tag: e.tagName, cls: (e.className || "").toString().slice(0, 40),
               x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2),
               w: Math.round(r.width), h: Math.round(r.height) });
  });
  return { url: location.href, title: document.title, count: out.length, items: out.slice(0, 200) };
})()"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    try:
        ws = connect("ws://127.0.0.1:9222/devtools/page/" + _page_id(), max_size=None, open_timeout=15)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "CDP 连不上：" + str(e)[:80]}, ensure_ascii=False)); return 2
    mid = 0
    def call(method, params=None):
        nonlocal mid
        mid += 1; myid = mid
        ws.send(json.dumps({"id": myid, "method": method, "params": params or {}}))
        t0 = time.time()
        while time.time() - t0 < 20:
            m = json.loads(ws.recv())
            if m.get("id") == myid: return m
        return {}
    call("Page.enable")
    if a.url:
        call("Page.navigate", {"url": a.url}); time.sleep(4)
    r = call("Runtime.evaluate", {"expression": JS, "returnByValue": True})
    ws.close()
    val = (r.get("result") or {}).get("result", {}).get("value")
    if not val: print(json.dumps({"ok": False, "raw": str(r)[:200]}, ensure_ascii=False)); return 1
    out = a.out or os.path.join(BASE, "训练", "ui-detect", "页面枚举-%s.json" % time.strftime("%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(val, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "url": val["url"], "count": val["count"], "file": out}, ensure_ascii=False))
    return 0

def _page_id():
    import urllib.request
    d = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=10).read().decode())
    pages = [p for p in d if p.get("type") == "page"]
    return pages[0]["id"] if pages else ""

if __name__ == "__main__": sys.exit(main())