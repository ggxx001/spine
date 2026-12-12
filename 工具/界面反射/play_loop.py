# play_loop.py —— 一口气走 N 手：Hint 指路 -> 拖 -> 再看一眼，全在一个进程里（省掉每次起 python 的 1.7 秒）
import subprocess, sys, time, json
from pathlib import Path
import numpy as np
from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Spider Solitaire"
HINT = (1142, 283)
BOARD = (60, 520, 1900, 1010)

def spine(*a):
    p = subprocess.run([sys.executable, str(SPINE), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {"ok": False}

def grab():
    return np.array(ImageGrab.grab(all_screens=True).convert("RGB"))

def bd(a, b):
    x0, y0, x1, y1 = BOARD
    return np.abs(a[y0:y1, x0:x1].astype(int) - b[y0:y1, x0:x1].astype(int)).sum(2)

def clusters(mask, min_px=200):
    ys, xs = np.nonzero(mask)
    if len(xs) < min_px: return []
    order = np.argsort(xs); xs, ys = xs[order], ys[order]
    groups, cur = [], [0]
    for i in range(1, len(xs)):
        if xs[i] - xs[i-1] > 90:
            groups.append(cur); cur = []
        cur.append(i)
    groups.append(cur)
    out = []
    for g in groups:
        if len(g) < min_px: continue
        gx, gy = xs[g] + BOARD[0], ys[g] + BOARD[1]
        out.append((int(gx.mean()), int(gy.mean())))
    return out

def one_move():
    spine("focus", "--window", WIN)
    before = grab()
    spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
    time.sleep(0.5)
    cl = clusters(bd(before, grab()) > 90)
    if len(cl) < 2:
        return {"ok": False, "why": "no_hint_pair", "clusters": cl}
    base = grab()
    for frm, to in ((cl[0], cl[-1]), (cl[-1], cl[0])):
        spine("drag", "--x", str(frm[0]), "--y", str(frm[1]), "--x2", str(to[0]), "--y2", str(to[1]), "--window", WIN)
        time.sleep(0.45)
        if bd(base, grab()).sum() > 120000:
            return {"ok": True, "from": frm, "to": to}
    return {"ok": False, "why": "no_change_after_drag"}

n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
done = 0
t0 = time.time()
for i in range(n):
    r = one_move()
    print(json.dumps({"i": i, **r}, ensure_ascii=False))
    if not r.get("ok"):
        break
    done += 1
print(json.dumps({"moves_done": done, "sec": round(time.time() - t0, 1), "per_move_sec": round((time.time() - t0) / max(done, 1), 1)}))
