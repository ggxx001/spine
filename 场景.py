# -*- coding: utf-8 -*-
"""场景.py —— 把界面读成一份「画面语言」，再按语义定位

一、场景图（graph）：一次 CDP 调用同时取结构容器 + 元素，本地拼成 区块（自动推导）→ 元素（点/字/图 + 干什么的 + 屏幕坐标）
二、定位（q）：一句话查询 → 打分排序 → 所属区块路径 + 元素中心 + 分数；命中区块时把那一套元素一并给出
三、快环（stale / bench）：抽样屏幕签名看画面变没变；测读一次多久、一句定位多久

命令：
  graph  [--window 名] [--json] [--save] [--region 名字]
  q      "查询词" [--window 名] [--top 5] [--json]
  stale  [--window 名]
  bench  [--window 名]
"""
import argparse, hashlib, json, os, sys, time, ctypes
from ctypes import wintypes
from difflib import SequenceMatcher

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import 元素 as ELEM
import mss

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

_user32 = ctypes.windll.user32
CACHE = os.path.abspath(os.path.join(DIR, "..", "..", "_tmp", "场景缓存.json"))


def screen_sig(mon=(0, 0, 2560, 1440)):
    with mss.mss() as sct:
        img = sct.grab({"left": mon[0], "top": mon[1], "width": mon[2], "height": mon[3]})
        raw = bytes(img.raw)
    return hashlib.blake2b(raw[::97], digest_size=8).hexdigest()


def find_hwnd_by_client(w, h):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lp):
        if not _user32.IsWindowVisible(hwnd):
            return True
        r = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(r))
        if abs(r.right - w) <= 2 and abs(r.bottom - h) <= 2:
            found.append(hwnd)
        return True

    _user32.EnumWindows(cb, 0)
    return found[0] if found else None


def client_origin(hwnd):
    r = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right, r.bottom


def frames(target):
    d = json.loads(ELEM.eval_js(target, "JSON.stringify({dpr:devicePixelRatio,vw:innerWidth,vh:innerHeight})"))
    dpr = float(d["dpr"]); vw, vh = int(d["vw"]), int(d["vh"])
    pw, ph = round(vw * dpr), round(vh * dpr)
    hwnd = find_hwnd_by_client(pw, ph)
    ox, oy = (client_origin(hwnd)[:2] if hwnd else (None, None))
    return {"dpr": dpr, "vw": vw, "vh": vh, "phys": [pw, ph], "origin": [ox, oy], "hwnd": hwnd}


def css_to_screen(rect, fr):
    ox, oy = fr["origin"]; dpr = fr["dpr"]
    return [round(ox + rect[0] * dpr), round(oy + rect[1] * dpr),
            round(rect[2] * dpr), round(rect[3] * dpr)]


JS_STRUCT = """
(() => {
  const out = [];
  const INTER = 'button,a,input,textarea,select,[role=button],[role=tab],[role=menuitem],[role=treeitem],[role=checkbox],[role=switch],[role=option],[role=combobox],[role=textbox],[contenteditable=true]';
  const SEM_TAG = {header:'顶栏',nav:'导航',main:'主区',aside:'侧栏',footer:'底栏',dialog:'对话框',form:'表单'};
  const SEM_ROLE = {navigation:'导航',main:'主区',complementary:'侧栏',dialog:'对话框',alertdialog:'对话框',
    region:'区块',listbox:'列表',menu:'菜单',toolbar:'工具条',tablist:'标签栏',search:'搜索区',group:'分组'};
  const SKIP = ['script','style','link','meta','head','title','path','use','g','defs','stop'];
  const inter = Array.from(document.querySelectorAll(INTER));
  const cnt = new Map();
  for (const it of inter) {
    let p = it.parentElement;
    for (let k = 0; k < 8 && p; k++) { cnt.set(p, (cnt.get(p) || 0) + 1); p = p.parentElement; }
  }
  const walk = (el, stk) => {
    for (const c of el.children) {
      const tag = c.tagName.toLowerCase();
      if (SKIP.includes(tag)) continue;
      let mine = stk;
      const r = c.getBoundingClientRect();
      if (r.width >= 40 && r.height >= 30 && r.bottom > 0 && r.top < innerHeight) {
        const role = (c.getAttribute('role') || '').toLowerCase();
        const sem = SEM_TAG[tag] || SEM_ROLE[role] || '';
        const nInt = cnt.get(c) || 0;
        if (sem || (nInt >= 3 && r.width * r.height > 15000)) {
          out.push({tag, role, sem,
            cls: (typeof c.className === 'string' ? c.className : '').slice(0, 200),
            aria: c.getAttribute('aria-label') || '',
            txt: (c.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 36),
            rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
            nInt, pidx: stk.length ? stk[stk.length - 1] : -1});
          mine = stk.concat([out.length - 1]);
        }
      }
      walk(c, mine);
    }
  };
  walk(document.documentElement, []);
  return out;
})()
"""

JS_ALL = "(()=>{const S=%s;const E=%s;return JSON.stringify([S,E]);})()" % (JS_STRUCT, ELEM.JS_ENUM)

LABEL_HINTS = [
    ("sidebarCol", "左侧栏"), ("panelList", "面板列表"), ("regionArea", "工作区"),
    ("composerSeat", "输入区"), ("composerStack", "输入区"), ("mainPanel", "主区"),
    ("titleRow", "标题行"), ("titleCluster", "标题区"), ("scrollBody", "消息流"),
    ("sectionHeader", "分区标题"), ("groupSection", "分组"), ("footArea", "侧栏底部"),
    ("footerActions", "底部按钮组"), ("settingsArea", "账户设置"), ("brandRow", "品牌行"),
    ("newSessionRow", "新会话"), ("dock", "状态条"), ("header", "顶栏"),
    ("centerCol", "主区"), ("scrollArea", "滚动区"), ("scrollRegion", "滚动区"),
    ("callRow", "消息行"), ("_panel", "右侧面板"), ("card", "输入卡片"),
]


def label_of(b):
    if b["aria"]:
        return b["aria"][:18]
    for tok, name in LABEL_HINTS:
        if tok.lower() in b["cls"].lower():
            return name
    if b["sem"]:
        return b["sem"]
    t = b["txt"]
    if 0 < len(t) <= 12:
        return t
    hd = b.get("head") or ""
    if hd and b["rect"][3] <= 500:
        return hd[:18]
    return "区块"


def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0.0


def contains(outer, inner):
    ox, oy, ow, oh = outer; ix, iy, iw, ih = inner
    cx, cy = ix + iw / 2, iy + ih / 2
    return ox <= cx <= ox + ow and oy <= cy <= oy + oh


def area(b):
    return b["rect"][2] * b["rect"][3]
def build_blocks(raw, vw, vh):
    root = {"id": "root", "label": "整个应用", "use": "窗口内容区", "rect": [0, 0, vw, vh],
            "nInt": 0, "depth": 0, "parent": None, "count": 0}
    cand = []
    for i, b in enumerate(raw):
        x, y, w, h = b["rect"]
        if w * h > vw * vh * 0.97:
            continue
        ix = max(x, 0); iy = max(y, 0)
        ix2 = min(x + w, vw); iy2 = min(y + h, vh)
        iw = ix2 - ix; ih = iy2 - iy
        if iw <= 0 or ih <= 0:
            continue
        tall = w * h > 4 * vw * vh
        if not tall and iw * ih < w * h * 0.35:
            continue
        if tall:
            if iw * ih < 20000:
                continue
            raw[i]["rect"] = [ix, iy, iw, ih]
        cand.append(i)
    order = sorted(cand, key=lambda i: -area(raw[i]))
    kept = [root]; raw2id = {}
    for i in order:
        b = raw[i]
        dup = next((k for k in kept[1:] if iou(b["rect"], k["rect"]) > 0.9), None)
        if dup:
            raw2id[i] = dup["id"]; continue
        b2 = dict(b); b2["id"] = "b%d" % len(kept)
        b2["label"] = label_of(b2)
        b2["use"] = ("%d 个可点" % b2["nInt"]) if b2["nInt"] else "容器"
        raw2id[i] = b2["id"]; kept.append(b2)

    def parent_of(b):
        own = b["id"]
        pi = b.get("pidx", -1); hop = 0
        while pi is not None and pi >= 0 and hop < 30:
            hop += 1
            pid = raw2id.get(pi)
            if pid and pid != own:
                return pid
            pi = raw[pi].get("pidx", -1) if pi < len(raw) else -1
        return "root"

    for b in kept[1:]:
        b["parent"] = parent_of(b)
    byid = {b["id"]: b for b in kept}
    repl = {}
    for b in kept[1:]:
        p = byid.get(b["parent"])
        if p and p["id"] != "root" and b["label"] == "区块" and area(b) >= 0.75 * area(p) and b["nInt"] <= p["nInt"]:
            repl[b["id"]] = b["parent"]
    if repl:
        kept = [b for b in kept if b["id"] not in repl]
        ids = {b["id"] for b in kept}
        for b in kept[1:]:
            hop = 0
            while b["parent"] in repl and hop < 10:
                b["parent"] = repl[b["parent"]]; hop += 1
            if b["parent"] not in ids:
                b["parent"] = "root"
    byid = {b["id"]: b for b in kept}
    for b in kept[1:]:
        seen = set(); cur = b["parent"]; hop = 0
        while cur != "root" and cur in byid and hop < 10:
            if cur in seen:
                b["parent"] = "root"; break
            seen.add(cur); cur = byid[cur]["parent"]; hop += 1
    for b in kept[1:]:
        if b["label"] == "区块" and b["parent"] == "root" and b["rect"][2] >= 0.6 * vw:
            b["label"] = "主区"
    for b in kept:
        d, curb = 0, b
        while curb["parent"] and d < 8:
            curb = byid.get(curb["parent"], root); d += 1
        b["depth"] = d
    return kept
def region_of(item, blocks):
    x, y, w, h = item["rect"]
    cx, cy = x + w / 2, y + h / 2
    best, bestarea = None, None
    for b in blocks:
        bx, by, bw, bh = b["rect"]
        if bx <= cx <= bx + bw and by <= cy <= by + bh:
            a = bw * bh
            if best is None or a < bestarea:
                best, bestarea = b, a
    return best


def func_of(it):
    tag = (it.get("tag") or "").lower(); role = (it.get("role") or "").lower()
    k = it["kind"]
    if role in ("tab", "treeitem", "menuitem", "listitem", "option"):
        return {"tab": "切换视图", "treeitem": "打开/选中", "menuitem": "菜单项",
                "listitem": "打开/选中", "option": "选项"}.get(role, "点击")
    if tag in ("button",) or role in ("button", "switch", "checkbox"):
        return "点击"
    if tag in ("a",) or role == "link":
        return "打开链接"
    if tag in ("input", "textarea", "select") or role in ("textbox", "combobox"):
        return "输入"
    if k == "icon":
        return "图标"
    return "显示"


def build_scene(window=None):
    t0 = time.perf_counter()
    target = ELEM.match_target(window) if window else ELEM.match_target(None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面（--window 换个词）")
    fr = frames(target)
    t_fr = (time.perf_counter() - t0) * 1000
    arr = json.loads(ELEM.eval_js(target, JS_ALL))
    raw = arr[0] if isinstance(arr[0], list) else json.loads(arr[0])
    ed = json.loads(arr[1])
    t_eval = (time.perf_counter() - t0) * 1000
    blocks = build_blocks(raw, fr["vw"], fr["vh"])
    items = []
    for it in ed["items"]:
        b = region_of(it, blocks)
        items.append({"merged": bool(it.get("merged")), "sel": it.get("sel"), "kind": it["kind"], "name": it["name"], "tag": it.get("tag", ""),
                      "role": it.get("role", ""), "rect": it["rect"],
                      "screen": css_to_screen(it["rect"], fr),
                      "func": func_of(it), "region": b["label"], "region_id": b["id"]})
    cnt = {}
    for i in items:
        cnt[i["region_id"]] = cnt.get(i["region_id"], 0) + 1
    for b in blocks:
        b["count"] = cnt.get(b["id"], 0)
    t_done = (time.perf_counter() - t0) * 1000
    return {"ok": True, "window": target.get("title"), "frame": fr, "blocks": blocks, "items": items,
            "ms": {"probe": round(t_fr, 1), "read": round(t_done, 1), "eval": round(t_eval, 1)}}


STOP = ("的", "一下", "那个", "这个", "请", "帮我", "给我")
KIND_HINT = {"按钮": "interactive", "图标": "icon", "文字": "text"}
DIR_HINT = {"左侧": "left", "左边": "left", "右侧": "right", "右边": "right",
            "上面": "up", "上方": "up", "下面": "down", "下方": "down"}
# 常见叫法 → 界面上的真实文字（名字对不上时先走这张表）
ALIAS = {
    "输入框": ["发消息", "输入"], "输入": ["发消息", "输入"],
    "搜索框": ["搜索"], "搜索": ["搜索"], "侧边栏": ["侧栏"],
    "发送": ["发送"], "停止": ["停止"], "关闭": ["关闭"],
    "设置": ["设置"], "历史": ["历史"], "标签页": ["对话", "概览"],
}


def norm(s):
    s = (s or "").lower().strip()
    for ch in " \t\n\u3000，。、,.!?！？:：;；()（）[]【】<>《》\"'~/\\|+-_=*#@":
        s = s.replace(ch, "")
    return s


def bigrams(s):
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}


def score_one(query, it, blocks_by_id):
    q = norm(query); name = norm(it["name"]); func = norm(it["func"])
    b = blocks_by_id.get(it["region_id"], {})
    path = norm(b.get("label", "") + " " + b.get("use", ""))
    s = 0.0
    if not q:
        return 0.0
    for term in ALIAS.get(q, ()):
        if term in name:
            return 96.0 + (6 if it["kind"] == "interactive" else 0)
    if q == name:
        s += 100
    elif q in name:
        s += 55 + 20 * (len(q) / max(len(name), 1))
    elif name and name in q:
        s += 40 * (len(name) / max(len(q), 1))
    toks = [t for t in query.replace("，", " ").split() if t]
    if not toks:
        toks = [query]
    for t in toks:
        tn = norm(t)
        if not tn or tn in ("按钮", "图标", "文字", "左侧", "左边", "右侧", "右边", "上面", "下面"):
            continue
        if tn in name:
            s += 18
        if tn in func:
            s += 12
        if tn in path:
            s += 6
    hit = sum(1 for bg in bigrams(q) if bg in name)
    if hit:
        s += min(20, 5 * hit)
    r = SequenceMatcher(None, q, name).ratio()
    if r > 0.45:
        s += 30 * r - 13.5
    if it["kind"] == "interactive":
        s += 6
    elif it["kind"] == "icon":
        s += 2
    return s


def score_block(query, b):
    q = norm(query); lab = norm(b["label"])
    if not q or not lab:
        return 0.0
    s = 0.0
    if q == lab:
        s += 80
    elif q in lab or lab in q:
        s += 45
    hit = sum(1 for bg in bigrams(q) if bg in lab)
    s += min(24, 6 * hit)
    if q in norm(b.get("use", "")):
        s += 5
    return s


def do_query(query, scene, top=5):
    blocks = scene["blocks"]; items = scene["items"]
    byid = {b["id"]: b for b in blocks}
    kind_want = None
    for k, v in KIND_HINT.items():
        if k in query:
            kind_want = v
    scored = []
    for it in items:
        if kind_want and it["kind"] != kind_want:
            continue
        s = score_one(query, it, byid)
        if s > 0:
            scored.append((s, it))
    scored.sort(key=lambda p: -p[0])
    qn = norm(query)
    exact = [x for x in scored if norm(x[1]["name"]) == qn]
    if exact and len(scored) > len(exact):
        scored = exact + [x for x in scored if norm(x[1]["name"]) != qn]
    dirw = None
    for k, v in DIR_HINT.items():
        if k in query:
            dirw = v
    if dirw and len(scored) > 1:
        vw, vh = scene["frame"]["vw"], scene["frame"]["vh"]

        def ok(it):
            cx = it["rect"][0] + it["rect"][2] / 2; cy = it["rect"][1] + it["rect"][3] / 2
            return {"left": cx < vw / 2, "right": cx > vw / 2, "up": cy < vh / 2, "down": cy > vh / 2}[dirw]
        filtered = [p for p in scored if ok(p[1])]
        if filtered:
            scored = filtered
    bscored = sorted(((score_block(query, b), b) for b in blocks), key=lambda p: -p[0])
    bscored = [p for p in bscored if p[0] >= 30][:2]
    top_items = [{"score": round(s, 1), "name": it["name"], "kind": it["kind"], "func": it["func"],
                  "region": it["region"], "center": [it["screen"][0] + it["screen"][2] // 2,
                                                    it["screen"][1] + it["screen"][3] // 2],
                  "rect_screen": it["screen"]} for s, it in scored[:top]]
    sets = []
    for s, b in bscored:
        members = [it for it in items if it["region_id"] == b["id"]]
        members.sort(key=lambda i: (i["screen"][1], i["screen"][0]))
        sets.append({"score": round(s, 1), "region": b["label"], "count": len(members),
                     "rect_screen": css_to_screen(b["rect"], scene["frame"]),
                     "members": [{"kind": m["kind"], "name": m["name"], "func": m["func"],
                                  "center": [m["screen"][0] + m["screen"][2] // 2, m["screen"][1] + m["screen"][3] // 2]}
                                 for m in members[:8]]})
    return {"query": query, "top": top_items, "sets": sets}


def print_tree(scene, region_filter=None):
    fr = scene["frame"]
    print("窗口: %s  物理 %dx%d  dpr %.1f  原点 %s  读 %.0fms  区块 %d  元素 %d" % (
        scene["window"], fr["phys"][0], fr["phys"][1], fr["dpr"], fr["origin"],
        scene["ms"]["read"], len(scene["blocks"]), len(scene["items"])))
    blocks = scene["blocks"]
    kids = {}
    for b in blocks[1:]:
        kids.setdefault(b.get("parent") or "root", []).append(b)

    def show_items(b):
        if not (region_filter and region_filter in b["label"]):
            return
        for it in scene["items"]:
            if it["region_id"] == b["id"]:
                c = [it["screen"][0] + it["screen"][2] // 2, it["screen"][1] + it["screen"][3] // 2]
                print("    %s %-26s %-10s 中心 %d,%d" % (
                    "点" if it["kind"] == "interactive" else ("字" if it["kind"] == "text" else "图"),
                    it["name"][:24], it["func"], c[0], c[1]))

    def walk(b, d):
        b["depth"] = d
        rs = css_to_screen(b["rect"], fr)
        print("%s%-9s 屏 %4d,%-4d %4dx%-4d  元素 %3d  %s" % (
            "  " * min(d, 6), b["label"], rs[0], rs[1], rs[2], rs[3], b["count"], b["use"]))
        show_items(b)
        for c in sorted(kids.get(b["id"], []), key=lambda x: (x["rect"][1], x["rect"][0])):
            walk(c, d + 1)

    if blocks:
        walk(blocks[0], 0)
    seen = {blocks[0]["id"]} if blocks else set()
    def collect(b):
        for c in kids.get(b["id"], []):
            seen.add(c["id"]); collect(c)
    if blocks:
        collect(blocks[0])
    for b in blocks:
        if b["id"] not in seen:
            walk(b, 1)


def cmd_graph(args):
    scene = build_scene(window=args.window)
    if args.save:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        json.dump({"sig": screen_sig(), "scene": scene}, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    if args.json:
        print(json.dumps(scene, ensure_ascii=False, indent=1)); return
    print_tree(scene, args.region)


def cmd_q(args):
    t0 = time.perf_counter()
    scene = build_scene(window=args.window)
    t_read = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    res = do_query(args.text, scene, args.top)
    t_q = (time.perf_counter() - t1) * 1000
    if args.json:
        print(json.dumps({"scene_ms": round(t_read, 1), "query_ms": round(t_q, 2), **res},
                         ensure_ascii=False, indent=1)); return
    print("查询「%s」  场景 %.0fms  定位 %.2fms  （%d 块 %d 元素）" % (
        args.text, t_read, t_q, len(scene["blocks"]), len(scene["items"])))
    for st in res["sets"]:
        print("  区块：%-8s 屏 %4d,%-4d %4dx%-4d  %d 元素" % (
            st["region"], *st["rect_screen"], st["count"]))
        line = "、".join("%s(%s)" % (m["name"][:10],
                                    "点" if m["kind"] == "interactive" else ("字" if m["kind"] == "text" else "图"))
                        for m in st["members"])
        print("    一套：%s" % line)
    if not res["top"]:
        print("  没找到；试试给区块名或元素名的一部分")
        return
    for i, t in enumerate(res["top"], 1):
        print("  %d. %s %-24s %-10s 中心 %d,%d  分数 %.0f  属于「%s」" % (
            i, {"interactive": "点", "text": "字", "icon": "图"}.get(t["kind"], "·"),
            t["name"][:22], t["func"], t["center"][0], t["center"][1], t["score"], t["region"]))


def cmd_stale(args):
    t0 = time.perf_counter()
    sig = screen_sig(); t = (time.perf_counter() - t0) * 1000
    old = None
    if os.path.exists(CACHE):
        try:
            old = json.load(open(CACHE, encoding="utf-8")).get("sig")
        except Exception:
            old = None
    changed = (old != sig)
    print(json.dumps({"sig": sig, "changed": changed, "cached": old is not None,
                      "ms": round(t, 1)}, ensure_ascii=False))


def cmd_bench(args):
    ts = []
    for _ in range(3):
        t0 = time.perf_counter(); build_scene(window=args.window); ts.append((time.perf_counter() - t0) * 1000)
    scene = build_scene(window=args.window)
    qs = ["插件", "打开插件的按钮", "剪辑师", "左侧栏 分组", "账户设置", "发送消息", "更多", "设置"]
    qms = []
    for q in qs:
        t = time.perf_counter(); do_query(q, scene); qms.append((time.perf_counter() - t) * 1000)
    print("读场景 ms: %s  中位 %.0f" % ([round(x, 1) for x in ts], sorted(ts)[len(ts) // 2]))
    print("定位 ms:   %s  中位 %.2f  最坏 %.2f" % ([round(x, 2) for x in qms], sorted(qms)[len(qms) // 2], max(qms)))
    print("区块 %d  元素 %d" % (len(scene["blocks"]), len(scene["items"])))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    g = sub.add_parser("graph"); g.add_argument("--window"); g.add_argument("--json", action="store_true")
    g.add_argument("--save", action="store_true"); g.add_argument("--region", default=None)
    q = sub.add_parser("q"); q.add_argument("text"); q.add_argument("--window"); q.add_argument("--top", type=int, default=5)
    q.add_argument("--json", action="store_true")
    s = sub.add_parser("stale"); s.add_argument("--window")
    b = sub.add_parser("bench"); b.add_argument("--window")
    args = ap.parse_args()
    if args.cmd == "graph": cmd_graph(args)
    elif args.cmd == "q": cmd_q(args)
    elif args.cmd == "stale": cmd_stale(args)
    elif args.cmd == "bench": cmd_bench(args)
    else: ap.print_help()


if __name__ == "__main__":
    main()