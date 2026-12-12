"""元素.py —— 界面上所有元素：枚举 / 查找（CDP + UIA 统一入口）
用法：
  python 元素.py list  [--window 名称] [--kind interactive|text|icon] [--json] [--source auto|cdp|uia]
  python 元素.py find  "名字" [--window 名称] [--kind ...] [--nth 2] [--source ...]
原理：
  - 网页/Electron 窗口：CDP DOM 枚举（含 role/aria/title/placeholder，视口内可见）
  - 原生 Win32/UWP 窗口：脊髓 UIA 元素树（调 脊髓统.py elements）
  auto 先查 CDP target 有没有同名页面，有走 CDP，没有走 UIA。
  find 多个同名候选时默认全部列出、不猜；--nth 选第几个。
"""
import argparse, json, subprocess, sys, urllib.request
from collections import Counter

import websocket

PORT = 9223
CDP_PORTS = (9223, 9222, 9333, 9300, 9230, 9229)
SPINE = r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py"


class CdpDown(Exception):
    """一个调试端口都不在听时的可读错误（2026-12-01：以前端口没开就抛裸 traceback）"""

JS_ENUM = r"""
(() => {
  const out = []; const seen = new Set();
  const VW = innerWidth, VH = innerHeight, DPR = window.devicePixelRatio || 1;
  const INTER = new Set(['button','a','input','textarea','select']);
  const ROLES = new Set(['button','link','tab','menuitem','menuitemcheckbox','checkbox','switch','radio','option','combobox','textbox','slider','treeitem','gridcell','listitem']);
  const TEXT_TAGS = new Set(['span','p','div','h1','h2','h3','h4','h5','h6','li','td','th','code','kbd','strong','em','label','pre','blockquote','a','button']);
  for (const el of document.querySelectorAll('*')) {
    const tag = el.tagName.toLowerCase();
    if (['path','use','rect','circle','line','polygon','polyline','g','defs','title','style','script','head','meta','link'].includes(tag)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 3 || r.height < 3) continue;
    const visW = Math.min(r.right, VW) - Math.max(r.left, 0);
    const visH = Math.min(r.bottom, VH) - Math.max(r.top, 0);
    if (visW <= 0 || visH <= 0 || visW * visH < r.width * r.height * 0.5) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || parseFloat(st.opacity || '1') === 0) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    const role = (el.getAttribute('role') || '').toLowerCase();
    const aria = el.getAttribute('aria-label') || '';
    const title = el.getAttribute('title') || '';
    const ph = el.getAttribute('placeholder') || '';
    const alt = el.getAttribute('alt') || '';
    const type = el.getAttribute('type') || '';
    let ownText = '';
    for (const n of el.childNodes) if (n.nodeType === 3) ownText += n.textContent;
    ownText = ownText.trim().replace(/\s+/g, ' ').slice(0, 80);
    const inner = (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    const kind =
      (INTER.has(tag) || ROLES.has(role)) ? 'interactive' :
      (tag === 'img' || tag === 'svg') ? 'icon' :
      (ownText && TEXT_TAGS.has(tag)) ? 'text' : null;
    if (!kind) continue;
    const name = ownText || aria || title || ph || alt || inner;
    if (!name && kind !== 'icon') continue;
    const merged = !!(inner && ownText && inner.length > ownText.length + 2);
    const sel = el.getAttribute('aria-selected');
    const key = [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height), name, kind].join('|');
    if (seen.has(key)) continue; seen.add(key);
    out.push({kind, name, tag, role, type, source: 'cdp', merged, sel,
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      screen: [Math.round(r.left * DPR), Math.round(r.top * DPR), Math.round(r.width * DPR), Math.round(r.height * DPR)]});
  }
  return JSON.stringify({vw: VW, vh: VH, dpr: DPR, items: out});
})()
"""


def cdp_targets(port=None):
    """按候选表找活着的调试端口（2026-12-01 修：写死 9223 时端口没开就抛裸 traceback）"""
    tried = []
    for p in ((port,) if port else CDP_PORTS):
        tried.append(p)
        try:
            return json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % p, timeout=2))
        except Exception:
            continue
    raise CdpDown(tried)


def eval_js(target, js, timeout=20):
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "returnByValue": True}}))
        return json.loads(ws.recv()).get("result", {}).get("result", {}).get("value")
    finally:
        ws.close()


def match_target(title):
    ts = [t for t in cdp_targets() if t.get("type") == "page"]
    if title:
        ts = [t for t in ts if title in (t.get("title") or "") or title in (t.get("url") or "")]
    return ts[0] if ts else None


def enum_cdp(target):
    d = json.loads(eval_js(target, JS_ENUM))
    return d


UIA_INTER = ("Button", "Menu", "Edit", "Tab", "CheckBox", "ComboBox", "Radio", "Slider", "Spinner", "ListItem", "Tree", "Hyperlink")


def enum_uia(title):
    p = subprocess.run([sys.executable, SPINE, "elements", "--window", title, "--full"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    lines = [l for l in p.stdout.strip().splitlines() if l.strip().startswith("{")]
    if not lines:
        raise SystemExit("UIA 枚举失败：%s" % (p.stdout.strip()[-300:] or p.stderr.strip()[-300:]))
    d = json.loads(lines[-1])
    nodes = d.get("nodes_all") or d.get("sample") or []
    best = {}
    for n in nodes:
        typ = n.get("type", "")
        name = (n.get("name") or "").strip()
        rect = n.get("rect")
        if not rect:
            continue
        kind = "interactive" if any(typ.startswith(k) for k in UIA_INTER) else ("text" if name else "other")
        if not name and kind != "interactive":
            continue
        key = (tuple(rect), name)
        item = {"kind": kind, "name": name, "tag": typ, "cls": n.get("cls", ""),
                "source": "uia", "rect": rect, "screen": rect,
                "visible": n.get("visible", True)}
        if key not in best or (kind == "interactive" and best[key]["kind"] != "interactive"):
            best[key] = item
    items = list(best.values())
    return {"vw": None, "vh": None, "dpr": None, "items": items, "window": d.get("window", title), "nodes": d.get("nodes")}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("list", "find"):
        s = sub.add_parser(name)
        s.add_argument("name", nargs="?" if name == "list" else None)
        s.add_argument("--window", default="")
        s.add_argument("--kind", default="")
        s.add_argument("--source", default="auto", choices=["auto", "cdp", "uia"])
        s.add_argument("--json", action="store_true")
        if name == "find":
            s.add_argument("--nth", type=int, default=0)
    args = ap.parse_args()

    src = args.source
    if src == "auto":
        src = "cdp" if match_target(args.window or None) else "uia"

    if src == "cdp":
        t = match_target(args.window or None)
        if not t:
            raise SystemExit("没有匹配的 CDP 页面")
        d = enum_cdp(t)
        title = t.get("title")
        d["window"] = title
        d["source"] = "cdp"
    else:
        d = enum_uia(args.window or "")
        if not d["items"]:
            raise SystemExit("UIA 没拿到元素（窗口名对吗？原生窗口试试完整标题）")
        title = d.get("window")
        d["source"] = "uia"

    items = d["items"]
    if args.kind:
        items = [i for i in items if i["kind"] == args.kind]

    if args.cmd == "list":
        if args.json:
            print(json.dumps({"window": title, "source": d.get("source"), "viewport": [d.get("vw"), d.get("vh")], "dpr": d.get("dpr"), "count": len(items), "items": items}, ensure_ascii=False, indent=1))
            return
        c = Counter(i["kind"] for i in items)
        vp = "%dx%d" % (d["vw"], d["vh"]) if d.get("vw") else "UIA"
        print("窗口: %s  通道 %s  视口 %s" % (title, d.get("source"), vp))
        print("共 %d 个可见元素: %s" % (len(items), ", ".join("%s %d" % (k, v) for k, v in c.items())))
        for i in items:
            print("  [%-11s] %-52s %s" % (i["kind"], i["name"][:50], i["screen"]))
        return

    q = args.name
    exact = [i for i in items if i["name"] == q]
    fuzzy = [i for i in items if i not in exact and q in i["name"]]
    cand = exact or fuzzy
    if not cand:
        print(json.dumps({"ok": False, "query": q, "source": d.get("source"), "reason": "清单里没有这个名字（先 list 看有没有，或滚到可见区）"}, ensure_ascii=False))
        return
    if args.nth:
        it = cand[min(args.nth - 1, len(cand) - 1)]
        x, y, w, h = it["screen"]
        print(json.dumps({"ok": True, "query": q, "nth": args.nth, "source": d.get("source"), "mode": "exact" if exact else "fuzzy", "kind": it["kind"], "name": it["name"], "screen": it["screen"], "center": [x + w // 2, y + h // 2]}, ensure_ascii=False))
        return
    if len(cand) > 1:
        print(json.dumps({"ok": True, "query": q, "source": d.get("source"), "multiple": len(cand), "note": "多个候选，不猜；加 --nth N 选第 N 个", "candidates": [{"kind": i["kind"], "name": i["name"], "screen": i["screen"]} for i in cand]}, ensure_ascii=False, indent=1))
        return
    it = cand[0]
    x, y, w, h = it["screen"]
    print(json.dumps({"ok": True, "query": q, "source": d.get("source"), "mode": "exact" if exact else "fuzzy", "kind": it["kind"], "name": it["name"], "screen": it["screen"], "center": [x + w // 2, y + h // 2]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except CdpDown as e:
        import json as _j
        print(_j.dumps({"ok": False, "reason": "no_cdp_port", "tried": list(e.args[0]),
                        "hint": "没有任何 Chromium 在听调试端口。DSH 自带的是 9223（要在启动时带 --remote-debugging-port）；Edge 可以：msedge --remote-debugging-port=9222 --user-data-dir=D:\\嘎嘎大鱼\\edgeprof"}, ensure_ascii=False))
        raise SystemExit(3)

