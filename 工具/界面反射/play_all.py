# play_all.py v2 —— 提示指路 -> 拖；没提示就发牌；发不了就停。
import json, subprocess, sys, time
import uiautomation as auto
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Solitaire & Casual Games"
HINT = (859, 1267)
STOCK = (1394, 1072)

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
    if not w.Exists(0.3): return []
    out = []
    def walk(n, d=0):
        if d > 10: return
        try: ch = n.GetChildren()
        except Exception: return
        for x in ch:
            try: nm = x.Name or ""; ct = x.ControlTypeName or ""
            except Exception: continue
            if ct == "CustomControl" and "牌" in nm and not nm.startswith("牌组"):
                r = x.BoundingRectangle
                out.append({"n": nm, "x": (r.left+r.right)//2, "y": (r.top+r.bottom)//2})
            walk(n=x, d=d+1)
    walk(w)
    return out

def pair(cs):
    h = [c for c in cs if "提示" in c["n"]]
    return (h[0], h[-1]) if len(h) >= 2 else None

def deals_left(cs):
    for c in cs:
        if "剩余发牌次数" in c["n"]:
            try: return int("".join(ch for ch in c["n"] if ch.isdigit()))
            except Exception: return -1
    return -1

total = int(sys.argv[1]) if len(sys.argv) > 1 else 20
acts = 0; t0 = time.time(); log = []
for i in range(total):
    cs = read()
    p = pair(cs)
    if not p:
        spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
        time.sleep(0.45)
        cs = read(); p = pair(cs)
    if p:
        a, b = p
        spine("drag", "--x", str(a["x"]), "--y", str(a["y"]), "--x2", str(b["x"]), "--y2", str(b["y"]), "--window", WIN)
        time.sleep(0.35)
        log.append({"act": "move", "from": a["n"], "to": b["n"]}); acts += 1
        continue
    d = deals_left(cs)
    if d == 0:
        log.append({"act": "stop", "why": "no_hint_and_no_deals"}); break
    spine("click", "--x", str(STOCK[0]), "--y", str(STOCK[1]), "--window", WIN)
    time.sleep(0.5)
    log.append({"act": "deal", "left_after": deals_left(read())}); acts += 1
print(json.dumps({"acts": acts, "sec": round(time.time()-t0,1), "log": log[-12:]}, ensure_ascii=False))
