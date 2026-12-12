# follow_hint.py —— 只做一件事：点提示 -> 比两张截图找出高亮两团 -> 在两点之间拖一次
import json, subprocess, sys, time
from pathlib import Path
import numpy as np
from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Solitaire & Casual Games"
HINT = (859, 1267)
BOARD = (150, 260, 1500, 800)

def spine(*a):
    p = subprocess.run([sys.executable, str(SPINE), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {}

def grab():
    return np.array(ImageGrab.grab(all_screens=True).convert("RGB"))

def diff(a, b):
    x0, y0, x1, y1 = BOARD
    return np.abs(a[y0:y1, x0:x1].astype(int) - b[y0:y1, x0:x1].astype(int)).sum(2)

def clusters(mask, min_px=300):
    ys, xs = np.nonzero(mask)
    if len(xs) < min_px: return []
    o = np.argsort(xs); xs, ys = xs[o], ys[o]
    groups, cur = [], [0]
    for i in range(1, len(xs)):
        if xs[i] - xs[i-1] > 80:
            groups.append(cur); cur = []
        cur.append(i)
    groups.append(cur)
    out = []
    for g in groups:
        if len(g) < min_px: continue
        out.append((int((xs[g] + BOARD[0]).mean()), int((ys[g] + BOARD[1]).mean()), len(g)))
    return out

before = grab()
r1 = spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
time.sleep(0.8)
after = grab()
cl = clusters(diff(before, after) > 80)
print(json.dumps({"hint_click": r1.get("ok"), "clusters": cl}, ensure_ascii=False))
if len(cl) >= 2:
    cl = sorted(cl, key=lambda c: c[0])[:2] if len(cl) > 2 else cl
    a, b = cl[0], cl[-1]
    r = spine("drag", "--x", str(a[0]), "--y", str(a[1]), "--x2", str(b[0]), "--y2", str(b[1]), "--window", WIN)
    print(json.dumps({"drag_ok": r.get("ok"), "start": r.get("control_start_before"), "end": r.get("control_end_before")}, ensure_ascii=False))
