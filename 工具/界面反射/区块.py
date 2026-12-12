# -*- coding: utf-8 -*-
"""区块.py —— 先分大区块，再细找元素；每个元素带「干什么的」
用法：
  python 区块.py tree  [--window 名称] [--json]
  python 区块.py list  <区块名或编号> [--window 名称] [--json]
  python 区块.py find  "名字" [--window 名称]
  python 区块.py draw  [--window 名称] [--out 路径]
原理：区块从 DOM 实际结构来（CSS Modules 类名后缀 + 几何包含关系建树），
      元素功能从 role/aria/placeholder/title/contenteditable 推断，推不出就写「不确定」。
"""
import argparse, base64, io, json, sys, urllib.request
import websocket

PORT = 9223
CDP_PORTS = (9223, 9222, 9333, 9300, 9230, 9229)
FS = r"C:\Windows\Fonts\msyh.ttc"


class CdpDown(Exception):
    """一个调试端口都不在听时的可读错误（2026-12-01）"""


JS_BLOCKS = r"""
(() => {
  const SUF = /^[A-Za-z0-9]+_(.+)$/;
  const VW = innerWidth, VH = innerHeight;
  const out = [];
  for (const el of document.querySelectorAll('[class]')) {
    const r = el.getBoundingClientRect();
    if (r.width < 80 || r.height < 28) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) continue;
    if (r.right < 0 || r.bottom < 0 || r.left > VW || r.top > VH) continue;
    const cs = (el.className || '').toString().split(/\s+/);
    let suf = null;
    for (const c of cs) { const m = c.match(SUF); if (m) { suf = m[1]; break; } }
    if (!suf) continue;
    out.push({suf: suf, tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '',
      aria: el.getAttribute('aria-label') || '', rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]});
  }
  return JSON.stringify({vw: VW, vh: VH, items: out});
})()
"""

JS_ELEMS = r"""
(() => {
  const out = []; const seen = new Set();
  const VW = innerWidth, VH = innerHeight, DPR = window.devicePixelRatio || 1;
  const INTER = new Set(['button','a','input','textarea','select']);
  const ROLES = new Set(['button','link','tab','menuitem','checkbox','switch','radio','option','combobox','textbox','slider','treeitem','gridcell']);
  for (const el of document.querySelectorAll('*')) {
    const tag = el.tagName.toLowerCase();
    if (['path','use','rect','circle','line','polygon','polyline','g','defs','title','style','script','head','meta','link','html','body'].includes(tag)) continue;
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
    let ownText = '';
    for (const n of el.childNodes) if (n.nodeType === 3) ownText += n.textContent;
    ownText = ownText.trim().replace(/\s+/g, ' ').slice(0, 60);
    const editable = el.getAttribute('contenteditable');
    const kind = (INTER.has(tag) || ROLES.has(role) || editable === 'true') ? 'interactive'
      : (tag === 'img' || tag === 'svg') ? 'icon'
      : (ownText || tag === 'p' || tag === 'span') ? 'text' : null;
    if (!kind) continue;
    const name = ownText || aria || title || ph;
    if (!name && kind !== 'icon') continue;
    const key = [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height), name].join('|');
    if (seen.has(key)) continue; seen.add(key);
    out.push({kind, name, tag, role, aria, title, ph, editable,
      rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      screen: [Math.round(r.left * DPR), Math.round(r.top * DPR), Math.round(r.width * DPR), Math.round(r.height * DPR)]});
  }
  return JSON.stringify({vw: VW, vh: VH, dpr: DPR, items: out});
})()
"""

# 区块名 + 一句话用途（名字就是类名后缀的真实语义）
REGION = {
  "frame":         ("整个应用", "全部界面"),
  "sidebarCol":    ("左侧栏", "导航 + 会话列表 + 账户"),
  "logoRow":       ("品牌行", "Logo / 名称"),
  "newSessionRow": ("新会话", "开一个新对话"),
  "scrollRegion":  ("侧栏滚动区", "可滚动的导航区"),
  "panelList":     ("全局面板", "插件 / 自动化任务 / 上下文洞察 / 图片处理 / Remotion / 更多"),
  "regionArea":    ("工作区", "项目与会话列表"),
  "sectionHeader": ("分区标题", "分组标题"),
  "groupSection":  ("分组", "一个项目下的会话集合"),
  "footArea":      ("侧栏底部", "Remote / 插件市场 / 账户"),
  "footerActions": ("底部按钮组", "Remote / 插件市场"),
  "settingsArea":  ("账户设置", "左下角账户菜单"),
  "centerCol":     ("主区", "对话主界面"),
  "mainPanel":     ("主面板", "全部消息 + 顶栏 + 输入区"),
  "header":        ("顶栏", "标题 / 模式 / 后台任务 / 分享"),
  "titleRow":      ("标题行", "会话标题与状态"),
  "titleCluster":  ("标题区", "标题 + 模式 + 后台任务"),
  "scrollBody":    ("消息流", "可滚动的对话内容"),
  "composerSeat":  ("输入区", "打字 / 发送 / 切模型 / 附件"),
  "composerStack": ("输入区", "打字 / 发送 / 切模型 / 附件"),
  "dock":          ("底部状态条", "tok/s / 缓存命中 / 允许操作 / 屏幕之眼"),
}
# 同框重复时谁留下（越靠前越优先）
ORDER = ["frame", "sidebarCol", "centerCol", "scrollBody", "header", "composerSeat",
         "panelList", "regionArea", "groupSection", "footArea", "settingsArea",
         "newSessionRow", "logoRow", "scrollRegion", "sectionHeader", "titleRow",
         "titleCluster", "footerActions", "composerStack", "mainPanel", "dock"]
# 这些后缀是「列表项」不是「区块」，不进区块树
ITEM_SUF = {"root", "body", "wide", "list", "selected", "content", "title", "actions",
            "fadeBottom", "viewArea", "userRow", "userStack", "callRow", "subCalls",
            "sessionRow", "projectRow", "panelEntry", "panelEntryWide", "panelRow",
            "moreAnchor", "triggerRow", "tab", "card", "scroll", "grow", "input",
            "placeholder", "row", "trailing", "standardControls", "trigger", "scrollArea",
            "listArea", "treeBody", "panelListRow"}


def targets(port=None):
    """按候选表找活着的调试端口（2026-12-01 修）"""
    tried = []
    for p in ((port,) if port else CDP_PORTS):
        tried.append(p)
        try:
            return json.load(urllib.request.urlopen("http://127.0.0.1:%d/json" % p, timeout=2))
        except Exception:
            continue
    raise CdpDown(tried)


def ev(target, js, timeout=20):
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "returnByValue": True}}))
        return json.loads(ws.recv()).get("result", {}).get("result", {}).get("value")
    finally:
        ws.close()


def shot(target):
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": "Page.captureScreenshot", "params": {"format": "png"}}))
        while True:
            m = json.loads(ws.recv())
            if m.get("id") == 1:
                return base64.b64decode(m["result"]["data"])
    finally:
        ws.close()


def match(title):
    ts = [t for t in targets() if t.get("type") == "page"]
    if title:
        ts = [t for t in ts if title in (t.get("title") or "") or title in (t.get("url") or "")]
    return ts[0] if ts else None


def area(r):
    return r[2] * r[3]


def inside(a, b, th=0.95):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    return iw > 0 and ih > 0 and iw * ih >= aw * ah * th


def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (aw * ah + bw * bh - inter)


def build(d):
    blocks = [b for b in d["items"] if b["suf"] in REGION and b["suf"] not in ITEM_SUF]
    per = {}
    for b in blocks:
        k = b["suf"]
        if k not in per or area(b["rect"]) > area(per[k]["rect"]):
            per[k] = b
    blocks = list(per.values())
    blocks.sort(key=lambda b: (ORDER.index(b["suf"]) if b["suf"] in ORDER else 99, -area(b["rect"])))
    kept = []
    for b in blocks:
        if any(iou(b["rect"], k["rect"]) > 0.95 for k in kept):
            continue
        kept.append(b)
    for i, b in enumerate(kept):
        b["id"] = i + 1
    for b in kept:
        b["parent"] = None
        cands = [k for k in kept if k is not b and inside(b["rect"], k["rect"])]
        if cands:
            p = min(cands, key=lambda k: area(k["rect"]))
            b["parent"] = p["id"]
    # 输入区浮在消息流之上，结构上被包住，语义上归主区
    cen = next((k for k in kept if k["suf"] == "centerCol"), None)
    for b in kept:
        if b["suf"] in ("composerSeat", "composerStack") and cen:
            b["parent"] = cen["id"]
    roots = [b for b in kept if not b.get("parent")]
    roots.sort(key=lambda b: (b["rect"][1], b["rect"][0]))
    ordered = []

    def walk(b, dd):
        b["depth"] = dd
        ordered.append(b)
        kids = [k for k in kept if k.get("parent") == b["id"]]
        kids.sort(key=lambda k: (k["rect"][1], k["rect"][0]))
        for c in kids:
            walk(c, dd + 1)

    for r in roots:
        walk(r, 0)
    return ordered


def func_of(it):
    tag, role, name = it["tag"], it["role"], it["name"]
    ph, aria, title, ed = it.get("ph", ""), it.get("aria", ""), it.get("title", ""), it.get("editable", "")
    if role == "tab":
        return "切换视图：" + name
    if role == "treeitem":
        return "打开/选中：" + name
    if role in ("button", "menuitem") or tag == "button":
        return "点击：" + name
    if tag == "a":
        return "打开链接：" + name
    if tag in ("input", "textarea") or role == "textbox" or ed == "true":
        return "输入：" + (ph or aria or name or "文本")
    if role == "status":
        return "状态：" + name
    if it["kind"] == "icon":
        return "图标：" + (aria or title) if (aria or title) else "图标（无标签，不确定）"
    if it["kind"] == "text":
        return "显示：" + name
    return "不确定"


def desc_sufs(b, regions):
    out = {b["suf"]}
    kids = [k for k in regions if k.get("parent") == b["id"]]
    for k in kids:
        out |= desc_sufs(k, regions)
    return out


def total_count(b, regions, items):
    sufs = desc_sufs(b, regions)
    return sum(1 for i in items if i.get("region") in sufs)


def assign(items, regions):
    for it in items:
        cands = [b for b in regions if inside(it["rect"], b["rect"])]
        cands.sort(key=lambda b: area(b["rect"]))
        it["region"] = cands[0]["suf"] if cands else ""


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tree"); t.add_argument("--window", default=""); t.add_argument("--json", action="store_true")
    l = sub.add_parser("list"); l.add_argument("region"); l.add_argument("--window", default=""); l.add_argument("--json", action="store_true")
    f = sub.add_parser("find"); f.add_argument("name"); f.add_argument("--window", default="")
    dr = sub.add_parser("draw"); dr.add_argument("--window", default=""); dr.add_argument("--out", default=r"D:\嘎嘎大鱼\_tmp\区块图.png")
    a = ap.parse_args()

    target = match(a.window or None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面；原生窗口请用 元素.py（UIA 没有容器语义）")
    d = json.loads(ev(target, JS_BLOCKS))
    regions = build(d)
    ed = json.loads(ev(target, JS_ELEMS))
    items = ed["items"]
    assign(items, regions)

    if a.cmd == "tree":
        if a.json:
            print(json.dumps({"window": target.get("title"), "viewport": [d["vw"], d["vh"]],
                              "regions": [{"id": b["id"], "suf": b["suf"], "name": REGION[b["suf"]][0],
                                           "use": REGION[b["suf"]][1], "rect": b["rect"], "parent": b["parent"],
                                           "count": sum(1 for i in items if i.get("region") == b["suf"])} for b in regions]},
                             ensure_ascii=False, indent=1))
            return
        print("窗口: %s  视口 %dx%d  区块 %d 个" % (target.get("title"), d["vw"], d["vh"], len(regions)))
        for b in regions:
            x, y, w, h = b["rect"]
            cnt = total_count(b, regions, items)
            print("%s%2d %-12s %-14s rect=%d,%d %dx%d  元素 %d  → %s" % (
                "  " * b.get("depth", 0), b["id"], REGION[b["suf"]][0], b["suf"], x, y, w, h, cnt, REGION[b["suf"]][1]))
        return

    if a.cmd == "list":
        sel = [b for b in regions if a.region.isdigit() and b["id"] == int(a.region)]
        if not sel:
            sel = [b for b in regions if a.region in b["suf"] or a.region in REGION[b["suf"]][0]]
        if not sel:
            raise SystemExit("没找到区块：%s（先 tree 看有哪些）" % a.region)
        b = sel[0]
        sub_items = [i for i in items if i.get("region") == b["suf"]]
        if a.json:
            print(json.dumps({"region": b["suf"], "name": REGION[b["suf"]][0], "rect": b["rect"],
                              "count": len(sub_items),
                              "items": [{"kind": i["kind"], "name": i["name"], "func": func_of(i), "screen": i["screen"]} for i in sub_items]},
                             ensure_ascii=False, indent=1))
            return
        x, y, w, h = b["rect"]
        print("区块 %s（%s） rect=%d,%d %dx%d  直属 %d 个元素" % (REGION[b["suf"]][0], b["suf"], x, y, w, h, len(sub_items)))
        for k in [k for k in regions if k.get("parent") == b["id"]]:
            kk = sum(1 for i in items if i.get("region") == k["suf"])
            print("  ├─ 子区块 %s（%d 元素）→ %s" % (REGION[k["suf"]][0], kk, REGION[k["suf"]][1]))
        for i in sub_items:
            print("  [%-11s] %-30s %s" % (i["kind"], i["name"][:28], func_of(i)))
        return

    if a.cmd == "find":
        q = a.name
        cand = [i for i in items if q == i["name"]] or [i for i in items if q in i["name"]]
        cand.sort(key=lambda i: 0 if i["kind"] == "interactive" else 1)
        print(json.dumps({"ok": bool(cand), "query": q, "matches": [
            {"name": i["name"], "kind": i["kind"], "region": REGION[i["region"]][0] if i.get("region") else "",
             "func": func_of(i), "screen": i["screen"]} for i in cand[:8]]}, ensure_ascii=False, indent=1))
        return

    # draw
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(io.BytesIO(shot(target))).convert("RGB")
    sc = img.width / d["vw"]
    draw = ImageDraw.Draw(img, "RGBA")
    font = ImageFont.truetype(FS, 22)
    font_s = ImageFont.truetype(FS, 15)
    pal = [(255, 82, 82), (0, 200, 255), (120, 255, 120), (255, 196, 0), (200, 120, 255),
           (255, 120, 200), (0, 255, 200), (255, 150, 60)]
    for idx, b in enumerate(regions):
        x, y, w, h = [int(v * sc) for v in b["rect"]]
        c = pal[b["id"] % len(pal)]
        if b["suf"] == "frame":
            draw.rectangle([x, y, x + w - 1, y + h - 1], outline=c + (255,), width=2)
            continue
        draw.rectangle([x, y, x + w, y + h], outline=c + (255,), width=3)
        sub = [i for i in items if i.get("region") == b["suf"]]
        for i in sub:
            ix, iy, iw, ih = [int(v * sc) for v in i["rect"]]
            draw.rectangle([ix, iy, ix + iw, iy + ih], outline=(255, 255, 255, 200), width=1)
        tc = total_count(b, regions, items)
        label = "%s %d" % (REGION[b["suf"]][0], tc)
        tw = draw.textlength(label, font=font)
        if h >= 46 and w >= tw + 16:
            lx, ly = x + 4, y + 3
        else:
            lx, ly = x, max(y - 26, 0)
        draw.rectangle([lx, ly, lx + tw + 10, ly + 26], fill=c + (235,))
        draw.text((lx + 5, ly + 1), label, font=font, fill=(10, 10, 10))
    img.save(a.out)
    print(json.dumps({"ok": True, "out": a.out, "regions": len(regions), "elements": len(items), "size": [img.width, img.height]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except CdpDown as e:
        import json as _j
        print(_j.dumps({"ok": False, "reason": "no_cdp_port", "tried": list(e.args[0]),
                        "hint": "没有任何 Chromium 在听调试端口。DSH 自带的是 9223（要在启动时带 --remote-debugging-port）；Edge 可以：msedge --remote-debugging-port=9222 --user-data-dir=D:\\嘎嘎大鱼\\edgeprof"}, ensure_ascii=False))
        raise SystemExit(3)

