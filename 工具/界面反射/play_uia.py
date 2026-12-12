# play_uia.py —— 用 uiautomation.ControlFromPoint 当眼睛（不截图），自己算合法走法并落子
import json, re, subprocess, sys, time
import uiautomation as auto
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Solitaire & Casual Games"
RANK = {"A":1,"2":2,"3":3,"4":4,"5":5,"6":6,"7":7,"8":8,"9":9,"10":10,"J":11,"Q":12,"K":13}
PAT = re.compile(r"黑桃 的 (A|2|3|4|5|6|7|8|9|10|J|Q|K)牌")

def spine(*a):
    p = subprocess.run([sys.executable, str(SPINE), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {"ok": False}

def name_at(x, y):
    try:
        c = auto.ControlFromPoint(x, y)
        return (c.Name or "") if c else ""
    except Exception:
        return ""

def win_rect():
    w = auto.WindowControl(searchDepth=2, Name=WIN)
    r = w.BoundingRectangle
    return r.left, r.top, r.right, r.bottom

def column_xs(l, t, r, b):
    """扫一条水平线，找出有牌的列中心"""
    y = t + 260
    xs, run = [], []
    for x in range(l + 40, r - 40, 8):
        if PAT.search(name_at(x, y)):
            run.append(x)
        elif run:
            xs.append(sum(run)//len(run)); run = []
    if run: xs.append(sum(run)//len(run))
    return xs

def scan_column(x, t, b):
    """沿一列往下扫，返回 [(y, rank)]，只保留名字变化处"""
    out, last = [], None
    for y in range(t + 120, min(b - 60, t + 900), 6):
        nm = name_at(x, y)
        m = PAT.search(nm)
        key = m.group(1) if m else ("H" if "面朝下" in nm else None)
        if key and key != last:
            out.append((y, key))
            last = key
    return out

def board():
    l, t, r, b = win_rect()
    cols = []
    for x in column_xs(l, t, r, b):
        seq = scan_column(x, t, b)
        if not seq: continue
        cols.append({"x": x, "cards": [{"y": y, "r": k} for y, k in seq if k != "H"]})
    return cols

def rank(c): return RANK[c["r"]]

def plan(cols):
    best = None
    for i, s in enumerate(cols):
        cs = s["cards"]
        if not cs: continue
        # 找本列最长的同花降序尾巴（露出的部分）
        start = len(cs) - 1
        while start > 0 and rank(cs[start-1]) == rank(cs[start]) + 1:
            start -= 1
        src = cs[start]; bottom = cs[-1]
        for j, t_ in enumerate(cols):
            if i == j or not t_["cards"]: continue
            top = t_["cards"][-1]
            if rank(top) != rank(bottom) + 1: continue
            score = 10 if start == 0 else 2
            if start == 0 and len(cs) == len(cs): pass
            cand = {"from": s, "to": t_, "src": src, "score": score, "i": i, "j": j}
            if best is None or cand["score"] > best["score"]: best = cand
    return best

n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
acts = 0
for k in range(n):
    cols = board()
    print(json.dumps({"cols": [[c["r"] for c in x["cards"]] for x in cols]}, ensure_ascii=False))
    mv = plan(cols)
    if not mv:
        print(json.dumps({"stop": "no_legal_move"})); break
    sx, sy = mv["from"]["x"], mv["src"]["y"] + 8
    tx, ty = mv["to"]["x"], mv["to"]["cards"][-1]["y"] + 8
    r = spine("drag", "--x", str(sx), "--y", str(sy), "--x2", str(tx), "--y2", str(ty), "--window", WIN)
    print(json.dumps({"move": [mv["src"]["r"], mv["to"]["cards"][-1]["r"]], "ok": r.get("ok"),
                      "start": r.get("control_start_before"), "start_after": r.get("control_start_after")}, ensure_ascii=False))
    acts += 1
print(json.dumps({"acts": acts}))
