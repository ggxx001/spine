# 路径规划.py —— 把「界面导航」当成图，用最短路找最少动作的组合
# 为什么要有它：脊髓能单步点，但「从这一页到那一页」要几步、先点哪里，
# 一直靠人记。界面本来就是一张图：页面是节点，按钮是边。最短路 = 最少动作。
# 用法:
#   py -3.11 路径规划.py seed-ths                 # 用已实测的工具栏映射建图（同花顺）
#   py -3.11 路径规划.py graph                    # 看图有多大
#   py -3.11 路径规划.py plan --to 龙虎榜         # 从当前页到目标页，出动作序列
#   py -3.11 路径规划.py emit --to 龙虎榜 --name 去龙虎榜   # 写成脊髓 plan（可 plan run）
#   py -3.11 路径规划.py probe --indices 22,23 --dry        # 真点一遍探测边（默认 dry）
import os, sys, json, time, heapq, subprocess

for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"<WORKSPACE>"
PY = r"C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe"
GRAPH = os.path.join(BASE, "训练", "ui-detect", "行动图.json")
PLAN_DIR = os.path.join(HERE, "计划")
RECTS = os.path.join(BASE, "_tmp", "ths_rects.json")
HOME_PAGE = "上证指数"
WIN = "同花顺"

# 已实测的工具栏映射（交接\同花顺-界面地图-20261123.md，2026-11-23 逐个点过）
THS_MAP = [(22, "陆港", "陆股通"), (23, "两融", "融资融券"), (24, "新股", "新股首页"),
           (25, "复盘", "涨跌停复盘"), (26, "热点", "短线擒龙"), (27, "主题", "热门主题"),
           (28, "龙虎", "龙虎榜"), (29, "数据", "融资融券（数据页）"), (30, "全球", "全球指数"),
           (31, "板块", "板块热点"), (32, "个股", "涨幅排名"), (33, "股指", "中金所"),
           (34, "指数", "重要指数"), (35, "ETF", "ETF 首页"), (36, "基金", "ETF 榜单"),
           (37, "债券", "可转债"), (38, "期货", "期货综合屏")]


def arg(n, d=""):
    a = sys.argv
    return a[a.index(n) + 1] if n in a else d


def has(f):
    return f in sys.argv


def load_graph():
    try:
        return json.load(open(GRAPH, encoding="utf-8"))
    except Exception:
        return {"version": 1, "nodes": {}, "edges": []}


def save_graph(g):
    os.makedirs(os.path.dirname(GRAPH), exist_ok=True)
    g["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    tmp = GRAPH + ".tmp"
    json.dump(g, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, GRAPH)


def add_node(g, name, **kw):
    n = g["nodes"].setdefault(name, {"kind": "page", "window": WIN})
    n.update(kw)
    return n


def add_edge(g, frm, to, action, cost_ms, src):
    for e in g["edges"]:
        if e["from"] == frm and e["to"] == to and e["action"].get("desc") == action.get("desc"):
            e.update({"cost_ms": cost_ms, "ok": int(e.get("ok", 0)) + 1, "src": src})
            return e
    e = {"from": frm, "to": to, "action": action, "cost_ms": cost_ms, "ok": 1, "src": src}
    g["edges"].append(e)
    return e


def center(rect):
    return int((rect[0] + rect[2]) / 2), int((rect[1] + rect[3]) / 2)


def seed_ths():
    """页面图（假设态）：节点=页面，边=「点某个按钮能到」。
    坐标故意不绑——旧绝对坐标已因窗口改尺寸而失效（2026-11-23 实测落点跑到桌面上）。
    绑定要等空闲时跑 probe（会真点每个按钮、记 before/after 标题），绑好才给 emit。
    注意：从空图重建——load_graph() 会把上一次绑过的旧坐标/旧窗口几何带回来。"""
    g = {"nodes": {}, "edges": []}
    add_node(g, HOME_PAGE, window=WIN)
    for idx, label, page in THS_MAP:
        add_node(g, page, window=WIN)
        act = {"verb": "click", "args": {}, "desc": "点工具栏「%s」→ %s" % (label, page),
               "needs": "coords"}
        e = add_edge(g, HOME_PAGE, page, act, 800, "hypothesis")
        e["verified"] = False
    for page in list(g["nodes"].keys()):
        if page != HOME_PAGE:
            e = add_edge(g, page, HOME_PAGE,
                         {"verb": "key", "args": {"keys": "F3"}, "desc": "按 F3 回上证指数"},
                         250, "shortcut")
            e["verified"] = False
    save_graph(g)
    ready = sum(1 for e in g["edges"] if (e["action"].get("args") or {}))
    return {"ok": True, "nodes": len(g["nodes"]), "edges": len(g["edges"]),
            "行动边": ready, "待绑坐标": len(g["edges"]) - ready, "file": GRAPH,
            "hint": "跑 py 路径规划.py probe --all --go（需她离开键鼠≥4s）把坐标绑上"}


def dijkstra(g, src, dst):
    adj = {}
    for e in g["edges"]:
        if int(e.get("ok") or 0) <= 0:
            continue
        adj.setdefault(e["from"], []).append(e)
    if src not in g["nodes"] or dst not in g["nodes"]:
        return None
    dist = {src: 0}
    prev = {}
    pq = [(0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist.get(u, 1 << 62):
            continue
        for e in adj.get(u, []):
            v = e["to"]
            nd = d + int(e.get("cost_ms") or 800)
            if nd < dist.get(v, 1 << 62):
                dist[v] = nd
                prev[v] = (u, e)
                heapq.heappush(pq, (nd, v))
    if dst not in dist:
        return None
    path, cur = [], dst
    while cur != src:
        u, e = prev[cur]
        path.append(e)
        cur = u
    path.reverse()
    return {"cost_ms": dist[dst], "edges": path,
            "pages": [src] + [e["to"] for e in path]}


def plan_to(dst, src=None):
    g = load_graph()
    src = src or HOME_PAGE
    r = dijkstra(g, src, dst)
    if not r:
        return {"ok": False, "why": "图里走不通：%s → %s（现有节点 %d 个）" % (src, dst, len(g["nodes"])),
                "hint": "先 seed-ths 建图，或用 probe 补边"}
    steps = []
    for e in r["edges"]:
        st = {"verb": e["action"]["verb"], "args": dict(e["action"].get("args") or {}),
              "why": e["action"].get("desc", "")}
        steps.append(st)
    return {"ok": True, "from": src, "to": dst, "cost_ms": r["cost_ms"],
            "path": r["pages"], "steps": steps}


def emit(dst, name, src=None, expect_title=True):
    p = plan_to(dst, src)
    if not p.get("ok"):
        return p
    # 守卫：没绑坐标的边导出成计划＝跑起来必然点空，宁可不写文件
    missing = [s for s in p["steps"] if s["verb"] == "click" and not (s.get("args") or {})]
    if missing:
        return {"ok": False, "path": p["path"],
                "why": "这条路上有 %d 步还没绑坐标，导出了也点不中" % len(missing),
                "fix": "先跑 py 路径规划.py probe --go（要她离开键鼠≥4s）把按钮相对坐标绑进图"}
    steps = []
    clicks = [i for i, s in enumerate(p["steps"]) if s["verb"] == "click"]
    last_click = clicks[-1] if clicks else -1
    for i, e in enumerate(p["steps"]):
        st = {"verb": e["verb"], "args": dict(e["args"])}
        if e["verb"] == "click" and expect_title and i == last_click:
            # 末步点完读窗口标题核对（自绘按钮回执不可信，这是已验证的判据）
            st["args"]["expect"] = "title:%s" % dst
        steps.append(st)
    d = {"name": name, "desc": "最短路：%s → %s（%d 步，约 %.1fs）" % (p["from"], p["to"], len(steps), p["cost_ms"] / 1000.0),
         "source": "路径规划.py", "created": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
         "path": p["path"], "steps": steps}
    os.makedirs(PLAN_DIR, exist_ok=True)
    fp = os.path.join(PLAN_DIR, name + ".json")
    json.dump(d, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"ok": True, "saved": fp, "plan": d}


def demo():
    """玩具图自测：验证 Dijkstra 真的挑最省动作的那条，不是按列出顺序走。
    图上四条路：A-B-D=600、A-C-D=900、A-B-C-D=700、A-B-（经 C 回 B 的环）。"""
    g = {"nodes": {}, "edges": []}
    for n in ("A", "B", "C", "D"):
        add_node(g, n)
    for a, b, w in (("A", "B", 300), ("B", "D", 300), ("A", "C", 200),
                    ("C", "D", 700), ("B", "C", 100)):
        add_edge(g, a, b, {"verb": "click", "args": {"x": 1, "y": 1}, "desc": "%s→%s" % (a, b)},
                 w, "demo")
        add_edge(g, b, a, {"verb": "click", "args": {"x": 2, "y": 2}, "desc": "%s→%s" % (b, a)},
                 w, "demo")
    r = dijkstra(g, "A", "D")
    ok = r.get("pages") == ["A", "B", "D"] and r.get("cost_ms") == 600
    return {"ok": ok, "path": r.get("pages"), "cost_ms": r.get("cost_ms"),
            "want": ["A", "B", "D"], "want_cost": 600}


def split_expect(steps, path):
    """按路径给每一步配标题判据：中间步只要求标题变了，末步要求等于目标页。"""
    out = []
    for i, st in enumerate(steps):
        st = json.loads(json.dumps(st, ensure_ascii=False))
        if st.get("verb") == "click" and len(path) > i + 1:
            st["args"] = dict(st.get("args") or {})
            st["args"]["expect"] = "title:" if i + 1 < len(path) - 1 else "title:%s" % path[-1]
        out.append(st)
    return out


def _ths_client_origin():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found = []

    def cb(hw, l):
        if u.IsWindowVisible(hw):
            n = u.GetWindowTextLengthW(hw)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hw, b, n + 1)
                if "同花顺" in b.value and " - " in b.value:
                    found.append(hw)
        return True

    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    if not found:
        return None, None
    h = found[0]
    rc = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(rc))
    pt = wintypes.POINT(0, 0)
    u.ClientToScreen(h, ctypes.byref(pt))
    return h, {"win": [rc.left, rc.top, rc.right, rc.bottom], "client": [pt.x, pt.y]}


def capture():
    """读一次窗口里所有工具栏按钮，存成「相对客户区坐标」。
    为什么不用绝对坐标：窗口被拖/换分辨率后绝对坐标全废（2026-11-23 实测，
    旧绝对坐标点出去落在 Program Manager 上）。"""
    import uiautomation as auto
    auto.SetGlobalSearchTimeout(2)
    h, geo = _ths_client_origin()
    if not h:
        return {"ok": False, "why": "没找到同花顺主窗口（标题里要有「同花顺 … - 页面名」）"}
    root = auto.GetRootControl()
    win = None
    for w in root.GetChildren():
        try:
            if w.NativeWindowHandle == h:
                win = w
                break
        except Exception:
            continue
    if win is None:
        return {"ok": False, "why": "UIA 找不到该窗口元素"}
    btns = []

    def walk(node, depth):
        if depth > 3:
            return
        try:
            kids = node.GetChildren()
        except Exception:
            return
        for c in kids:
            try:
                ct = c.ControlTypeName or ""
                if "Button" in ct:
                    r = c.BoundingRectangle
                    if r.top - geo["client"][1] <= 140:   # 只看顶部工具栏
                        btns.append([int((r.left + r.right) / 2), int((r.top + r.bottom) / 2),
                                     int(r.left), int(r.top), int(r.right), int(r.bottom)])
                walk(c, depth + 1)
            except Exception:
                continue

    walk(win, 0)
    if not btns:
        return {"ok": False, "why": "工具栏一个按钮也没读到"}
    rel = [[x - geo["client"][0], y - geo["client"][1]] for x, y, *_ in btns]
    out = {"ok": True, "captured": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
           "geo": geo, "count": len(btns),
           "buttons": [{"abs": [b[0], b[1]], "rel": r} for b, r in zip(btns, rel)]}
    fp = os.path.join(BASE, "训练", "ui-detect", "ths_按钮.json")
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    json.dump(out, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    out["file"] = fp
    return out


def _to_home(tries=2):
    """确保停在上证指数：很多按钮只在特定页才有，页不对会记出假边。"""
    for _ in range(tries):
        if page_of(title()) == HOME_PAGE:
            return True
        run_spine(["key", "--keys", "F3", "--window", WIN])
        time.sleep(0.5)
    return page_of(title()) == HOME_PAGE


def _ths_pids():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    pids = set()

    def cb(hw, l):
        if u.IsWindowVisible(hw):
            n = u.GetWindowTextLengthW(hw)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hw, b, n + 1)
                if "同花顺" in b.value:
                    pid = wintypes.DWORD()
                    u.GetWindowThreadProcessId(hw, ctypes.byref(pid))
                    pids.add(pid.value)
        return True

    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return pids


def _close_panels():
    """关掉同花顺自己弹出来的无标题浮层（自适应自选/面板都是空标题 #32770）。
    ESC 关不掉它们，只能给它发 WM_CLOSE——不移动鼠标，也不会误点到别的窗口。"""
    import ctypes
    d = run_spine(["popups"])
    pids = _ths_pids()
    n = 0
    for it in (d.get("dialogs") or []):
        if (it.get("title") or "").strip() or it.get("pid") not in pids:
            continue
        l, t, r_, b = it.get("rect") or [0, 0, 0, 0]
        if r_ - l < 120 or b - t < 120:
            continue
        try:
            hw = int(str(it.get("hwnd")).replace("0x", ""), 16)
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hw), 0x0010, 0, 0)  # WM_CLOSE
            n += 1
        except Exception:
            continue
    if n:
        time.sleep(0.4)
    return n


def _has_popup():
    """只有「真的挡在前面」的弹窗才算：要有标题、落在屏幕内、尺寸像窗口。
    脊髓 popups 会把同花顺的隐藏辅助窗（空标题、0×0、坐标 3943435）也列出来，
    那些 ESC 永远关不掉——不滤掉会让 probe 第一步就误判被挡。"""
    d = run_spine(["popups"])
    for it in (d.get("dialogs") or []):
        if it.get("allowed") or not (it.get("title") or "").strip():
            continue
        l, t, r_, b = it.get("rect") or [0, 0, 0, 0]
        w, h = r_ - l, b - t
        if abs(l) > 20000 or abs(t) > 20000 or w < 40 or h < 40:
            continue
        return True
    return False


def _clear_popups(tries=2):
    """ESC 关掉挡在前面的对话框/浮层；关不掉就记下来，别硬点。"""
    for _ in range(tries):
        if not _has_popup():
            return True
        run_spine(["key", "--keys", "ESC", "--window", WIN])
        time.sleep(0.4)
    return not _has_popup()


def probe(dry=True, force=False, limit=0):
    """真点一遍工具栏，记 before/after 标题，把页面→页面的边与相对坐标绑进图。
    默认 dry 只列将要点哪些点；--go 才真点。右侧 x>1800 的直播/委托区默认跳过。"""
    capp = os.path.join(BASE, "训练", "ui-detect", "ths_按钮.json")
    cap = json.load(open(capp, encoding="utf-8"))
    btns = sorted([tuple(b["rel"]) for b in cap["buttons"]], key=lambda t: (t[1], t[0]))
    out = []
    g = load_graph()
    # 已经绑过的点不重复点（probe 可能分几轮跑完）
    done = set()
    for e in g["edges"]:
        if e.get("verified"):
            aa = e["action"].get("args") or {}
            if aa.get("rel"):
                done.add((aa.get("x"), aa.get("y")))
    for (x, y) in btns:
        if y > 120:
            continue
        if x > 1800 and not force:
            out.append({"rel": [x, y], "skip": "右侧直播/委托区，默认不点（--force 才点）"})
            continue
        if (x, y) in done:
            out.append({"rel": [x, y], "skip": "已绑过"})
            continue
        if limit and len([o for o in out if o.get("from")]) >= limit:
            break
        if dry:
            out.append({"rel": [x, y], "would": "click"})
            continue
        # 每点一个前先回主页、扫掉可能弹出来的对话框——不然下一点会落进弹窗里
        if not _to_home():
            out.append({"rel": [x, y], "blocked": "回不到上证指数，停止"})
            break
        _close_panels()
        if not _clear_popups():
            out.append({"rel": [x, y], "blocked": "弹窗 ESC 关不掉，停止"})
            break
        t0 = page_of(title())
        r = run_spine(["click", "--x", str(x), "--y", str(y), "--window", WIN, "--rel"])
        last = t0
        for _ in range(10):
            time.sleep(0.35)
            last = page_of(title())
            if last and last != t0:
                break
        if not t0 or not last:
            out.append({"rel": [x, y], "from": t0, "to": last, "rc": r.get("rc"), "note": "标题读不全"})
            continue
        if last == t0:
            out.append({"rel": [x, y], "from": t0, "to": last, "note": "点了页面没变（自环，不建边）"})
            continue
        add_node(g, last, window=WIN)
        # 同一条「页面→页面」只留一条：绑好坐标的真边要顶掉假设态的空边，
        # 否则 Dijkstra 会在代价相同的两条边里随机挑到没坐标的那条（实测踩过）。
        g["edges"] = [e for e in g["edges"]
                      if not (e["from"] == t0 and e["to"] == last and not e.get("verified"))]
        e = add_edge(g, t0, last,
                     {"verb": "click", "args": {"x": x, "y": y, "window": WIN, "rel": True},
                      "desc": "工具栏 rel(%d,%d)" % (x, y)}, int(r.get("ms") or 800), "probe")
        e["verified"] = True
        save_graph(g)   # 每绑一条就落盘：probe 跑得久，别让超时把整轮绑好的都丢掉
        out.append({"rel": [x, y], "from": t0, "to": last, "rc": r.get("rc")})
    if not dry:
        save_graph(g)
    return {"ok": True, "dry": dry, "clicked": len([o for o in out if o.get("from")]), "results": out}


def title():
    """取同花顺主窗口标题「同花顺(9.60.90) - 页面名」。
    只认含「 - 」的：弹窗、新人必选小窗标题里没有页面名，混进来会记出假边。
    多个候选时取最宽的那个（主窗口）。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    best = ["", -1]

    def cb(hw, l):
        if u.IsWindowVisible(hw):
            n = u.GetWindowTextLengthW(hw)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hw, b, n + 1)
                if "同花顺" in b.value and " - " in b.value:
                    r = wintypes.RECT()
                    u.GetWindowRect(hw, ctypes.byref(r))
                    w = r.right - r.left
                    if w > best[1]:
                        best[0], best[1] = b.value, w
        return True

    u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return best[0]


def page_of(t):
    if not t:
        return ""
    if " - " in t:
        return t.rsplit(" - ", 1)[1].strip()
    return t.strip()


def run_spine(args):
    t0 = time.time()
    p = subprocess.run([PY, os.path.join(HERE, "脊髓统.py")] + args, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    ms = int((time.time() - t0) * 1000)
    out = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
    d = {}
    for ln in reversed(out):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                d = json.loads(ln)
                break
            except Exception:
                continue
    d["rc"] = p.returncode
    d["ms"] = ms
    return d


def main():
    a = sys.argv[1:]
    if not a:
        print(json.dumps({"ok": False, "why": "缺子命令：seed-ths | graph | plan | emit | probe"}, ensure_ascii=False))
        return 2
    sub = a[0]
    if sub == "seed-ths":
        print(json.dumps(seed_ths(), ensure_ascii=False)); return 0
    if sub == "graph":
        g = load_graph()
        print(json.dumps({"ok": True, "nodes": len(g["nodes"]), "edges": len(g["edges"]),
                          "updated": g.get("updated"), "sample_nodes": list(g["nodes"])[:8]},
                         ensure_ascii=False)); return 0
    if sub == "plan":
        print(json.dumps(plan_to(arg("--to"), arg("--from", HOME_PAGE) or HOME_PAGE), ensure_ascii=False)); return 0
    if sub == "emit":
        name = arg("--name", "最短路") or "最短路"
        print(json.dumps(emit(arg("--to"), name, arg("--from", HOME_PAGE) or HOME_PAGE), ensure_ascii=False)); return 0
    if sub == "capture":
        print(json.dumps(capture(), ensure_ascii=False)); return 0
    if sub == "probe":
        lim = arg("--limit", "") or "0"
        print(json.dumps(probe(dry=(not has("--go")), force=has("--force"),
                               limit=int(lim) if str(lim).isdigit() else 0), ensure_ascii=False)); return 0
    if sub == "demo":
        print(json.dumps(demo(), ensure_ascii=False)); return 0
    print(json.dumps({"ok": False, "why": "未知子命令：" + sub}, ensure_ascii=False)); return 2


if __name__ == "__main__":
    sys.exit(main())
