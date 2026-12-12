# solver_play.py —— 自己读牌、自己算走法（不靠游戏提示）
# 单花色蜘蛛：同花降序才能叠，空列任意放；无路可走就从牌堆发一排。
import json, re, subprocess, sys, time
import uiautomation as auto
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Solitaire & Casual Games"
STOCK = (1394, 1072)
RANK = {"A": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8, "9": 9, "10": 10, "J": 11, "Q": 12, "K": 13}

def spine(*a):
    p = subprocess.run([sys.executable, str(SPINE), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {"ok": False}

def read():
    w = auto.WindowControl(searchDepth=2, Name=WIN)
    if not w.Exists(0.3): return None
    cards, deals = [], None
    def walk(n, d=0):
        nonlocal deals
        if d > 10: return
        try: ch = n.GetChildren()
        except Exception: return
        for x in ch:
            try: nm = x.Name or ""; ct = x.ControlTypeName or ""
            except Exception: continue
            if ct == "CustomControl" and "牌" in nm and not nm.startswith("牌组") and "花色牌组" not in nm and "牌堆" not in nm:
                r = x.BoundingRectangle
                px = (r.left + r.right) // 2
                py = r.top + 12          # 叠牌只露上沿，点中心会落到上面那张上
                if "面朝下" in nm:
                    cards.append({"hidden": True, "x": px, "y": py, "top": r.top})
                else:
                    m = re.search(r"黑桃 的 (A|2|3|4|5|6|7|8|9|10|J|Q|K)牌", nm)
                    if m:
                        cards.append({"hidden": False, "rank": RANK[m.group(1)], "name": nm, "x": px, "y": py, "top": r.top})
            if "剩余发牌次数" in nm:
                dg = "".join(c for c in nm if c.isdigit())
                deals = int(dg) if dg else 0
            walk(x, d+1)
    walk(w)
    return {"cards": cards, "deals": deals if deals is not None else 0}

def sig(cards):
    return tuple(sorted((c["x"], c["y"], c.get("rank", 0), int(c.get("hidden", False))) for c in cards))

def columns(cards):
    xs = sorted(cards, key=lambda c: c["x"])
    groups = []
    for c in xs:
        if not groups or c["x"] - groups[-1][-1]["x"] > 60:
            groups.append([c])
        else:
            groups[-1].append(c)
    for g in groups: g.sort(key=lambda c: c["y"])
    return groups

def plan(state):
    cols = columns(state["cards"])
    tops = []
    for i, g in enumerate(cols):
        vis = [c for c in g if not c["hidden"]]
        tops.append({"i": i, "g": g, "vis": vis, "top": vis[-1] if vis else None,
                     "hidden": len([c for c in g if c["hidden"]]), "empty": len(vis) == 0})
    best = None
    for s in tops:
        if not s["top"]: continue
        run_start = len(s["vis"]) - 1
        while run_start > 0 and s["vis"][run_start - 1]["rank"] == s["vis"][run_start]["rank"] + 1:
            run_start -= 1
        for t in tops:
            if t["i"] == s["i"]: continue
            if t["top"]:
                if t["top"]["rank"] != s["top"]["rank"] + 1: continue
                score = 10 if s["hidden"] == 0 else 2
                if len(s["vis"]) == 1 and s["hidden"] == 0: score += 3   # 挪走就空出一列
                if len(s["vis"]) - run_start > 1: score += 1               # 搬整条
            else:
                if s["empty"]: continue
                score = -2
                if len(s["vis"]) == 1 and s["hidden"] == 0: score -= 2      # 别把单张丢进空列
            cand = {"s": s, "t": t, "score": score, "card": s["vis"][run_start]}
            if best is None or cand["score"] > best["score"]: best = cand
    return best

total = int(sys.argv[1]) if len(sys.argv) > 1 else 40
acts = 0; t0 = time.time(); log = []
for i in range(total):
    st = read()
    if not st: log.append({"act": "stop", "why": "window"}); break
    best = plan(st)
    if best:
        a = best["card"]; b = best["t"]["top"]
        sig0 = sig(st["cards"])
        spine("drag", "--x", str(a["x"]), "--y", str(a["y"]), "--x2", str(b["x"]), "--y2", str(b["y"]), "--window", WIN)
        time.sleep(0.35)
        st2 = read()
        log.append({"act": "move", "card": a["rank"], "to": b["rank"], "score": best["score"],
                    "landed": bool(st2) and sig(st2["cards"]) != sig0}); acts += 1
        if not st2 or sig(st2["cards"]) == sig0:
            log.append({"act": "stop", "why": "move_did_not_change_board"}); break
        continue
    if st["deals"] <= 0:
        log.append({"act": "stop", "why": "no_move_no_deals", "cards": len(st["cards"])}); break
    spine("click", "--x", str(STOCK[0]), "--y", str(STOCK[1]), "--window", WIN)
    time.sleep(0.45)
    log.append({"act": "deal", "deals_left": st["deals"] - 1, "cards": len(st["cards"])}); acts += 1
print(json.dumps({"acts": acts, "sec": round(time.time()-t0,1), "log": log[-15:]}, ensure_ascii=False))