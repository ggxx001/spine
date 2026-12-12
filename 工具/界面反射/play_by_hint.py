# play_by_hint.py —— 跟着提示走：点提示 -> 读带「提示」的两张 -> 按点数方向拖一次（用 UIA 矩形底边取点）
import json, re, subprocess, sys, time
import uiautomation as auto

WIN = "Solitaire & Casual Games"
HINT = (859, 1267)
DECK = (1394, 1072)
RANK = {r: i for i, r in enumerate(["A","2","3","4","5","6","7","8","9","10","J","Q","K"], 1)}

def spine(*a):
    p = subprocess.run([sys.executable, "脊髓统.py", *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed(((p.stdout or "") + (p.stderr or "")).splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {}

def cols():
    w = auto.WindowControl(searchDepth=1, Name=WIN)
    rows = []
    def walk(c, d=0):
        if d > 12: return
        try:
            for ch in c.GetChildren():
                nm = ch.Name or ""
                if ch.ControlTypeName == "CustomControl" and nm:
                    r = ch.BoundingRectangle
                    rows.append({"n": nm, "l": r.left, "t": r.top, "r": r.right, "b": r.bottom})
                walk(ch, d + 1)
        except Exception: pass
    walk(w)
    cards = [x for x in rows if "牌" in x["n"] and "牌组" not in x["n"] and "牌堆" not in x["n"]]
    cards.sort(key=lambda c: (c["l"], c["t"]))
    groups = []
    for c in cards:
        if groups and abs(c["l"] - groups[-1][0]["l"]) < 40: groups[-1].append(c)
        else: groups.append([c])
    out = []
    for g in groups:
        g.sort(key=lambda c: c["t"])
        last = g[-1]
        out.append({"x": (last["l"] + last["r"]) // 2, "n": len(g), "name": last["n"], "y": last["b"] - 20})
    return out

def rank(name):
    m = re.search(r"的\s*(A|10|[2-9JQK])牌", name)
    return RANK.get(m.group(1)) if m else None

log = []
moves = 0
for i in range(1, 13):
    spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
    time.sleep(0.5)
    cs = cols()
    hinted = [c for c in cs if "提示" in c["name"]]
    if len(hinted) < 2:
        r = spine("click", "--x", str(DECK[0]), "--y", str(DECK[1]), "--window", WIN)
        log.append({"i": i, "act": "deal", "ok": r.get("ok"), "why": "no hint"})
        time.sleep(0.9)
        continue
    a, b = hinted[0], hinted[1]
    ra, rb = rank(a["name"]), rank(b["name"])
    if ra and rb and ra == rb + 1: src, dst = a, b
    elif ra and rb and rb == ra + 1: src, dst = b, a
    else:
        log.append({"i": i, "act": "stop", "why": "rank-pair", "a": a["name"], "b": b["name"]})
        break
    r = None
    for attempt in range(2):
        r = spine("drag", "--x", str(src["x"]), "--y", str(src["y"]), "--x2", str(dst["x"]), "--y2", str(dst["y"]), "--window", WIN)
        if r.get("ok") or r.get("guard_step") != "idle_ge_4s": break
        time.sleep(5)
    ok = bool(r.get("ok"))
    log.append({"i": i, "move": f'{src["name"]} -> {dst["name"]}', "ok": ok,
                "start": (r.get("control_start_before") or "").replace("CustomControl:",""),
                "end": (r.get("control_end_before") or "").replace("CustomControl:","")})
    if ok: moves += 1
    time.sleep(0.4)
print(json.dumps({"moves": moves, "log": log}, ensure_ascii=False))
