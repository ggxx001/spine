# 枚举多页.py —— 把 B站创作中心几个主要页面逐页枚举，存成「创作者地图」
import os, sys, json, time
try:
    from websockets.sync.client import connect
except Exception:
    print("no websockets"); sys.exit(2)
BASE = r"<WORKSPACE>"
OUT = os.path.join(BASE, "训练", "ui-detect", "创作者地图")
PAGES = [
    ("首页", "https://member.bilibili.com/platform/home"),
    ("投稿", "https://member.bilibili.com/platform/upload/video/frame"),
    ("稿件管理", "https://member.bilibili.com/platform/upload-manager/video"),
    ("数据中心", "https://member.bilibili.com/platform/analysis/video"),
    ("评论管理", "https://member.bilibili.com/platform/comment"),
    ("粉丝管理", "https://member.bilibili.com/platform/fans"),
    ("收益中心", "https://member.bilibili.com/platform/income"),
]
JS = r"""(() => {
  const seen = new Set(); const out = [];
  const sel = "a,button,[role=button],input[type=button],[class*=btn],[class*=button],[class*=tab]";
  document.querySelectorAll(sel).forEach(e => {
    const r = e.getBoundingClientRect();
    const t = (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 40);
    if (!t || r.width < 8 || r.height < 8) return;
    const key = t + "@" + Math.round(r.left) + "," + Math.round(r.top);
    if (seen.has(key)) return; seen.add(key);
    out.push({ text: t, tag: e.tagName, cls: (e.className || "").toString().slice(0, 40),
               x: Math.round(r.left + r.width/2), y: Math.round(r.top + r.height/2),
               w: Math.round(r.width), h: Math.round(r.height) });
  });
  return { url: location.href, title: document.title, count: out.length, items: out.slice(0, 250) };
})()"""

def page_ws():
    import urllib.request
    d = json.loads(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=10).read().decode())
    pages = [p for p in d if p.get("type") == "page"]
    return pages[0]["id"] if pages else None

def main():
    os.makedirs(OUT, exist_ok=True)
    pid = page_ws()
    if not pid: print(json.dumps({"ok": False, "error": "没有可用的 page（先 Edge-启动）"}, ensure_ascii=False)); return 2
    ws = connect("ws://127.0.0.1:9222/devtools/page/" + pid, max_size=None, open_timeout=15)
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
    call("Page.enable")
    summary = []
    for name, url in PAGES:
        call("Page.navigate", {"url": url})
        time.sleep(5)
        r = call("Runtime.evaluate", {"expression": JS, "returnByValue": True})
        val = (r.get("result") or {}).get("result", {}).get("value")
        if not val:
            summary.append({"page": name, "ok": False}); continue
        p = os.path.join(OUT, name + ".json")
        json.dump(val, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        summary.append({"page": name, "ok": True, "count": val["count"], "title": val["title"][:24],
                        "final_url": val["url"][:70]})
    ws.close()
    json.dump(summary, open(os.path.join(OUT, "_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"ok": True, "pages": summary}, ensure_ascii=False)[:1200])
    return 0

if __name__ == "__main__": sys.exit(main())