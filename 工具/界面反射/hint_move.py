# hint_move.py —— 用游戏自己的 Hint 指路，再自己动手
# 步骤：截屏 -> 点 Hint -> 再截 -> 差出来的两团高亮就是「从哪到哪」-> 拖过去 -> 看牌面变没变
import subprocess, sys, time, json
from pathlib import Path
import numpy as np
from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"
WIN = "Spider Solitaire"
HINT = (1142, 283)   # Hint 按钮（屏幕物理像素，量过）

def spine(*a):
    p = subprocess.run([sys.executable, str(SPINE), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {"ok": False}

def grab():
    im = ImageGrab.grab(all_screens=True).convert("RGB")
    return np.array(im)

BOARD = (60, 520, 1900, 1010)   # 只看牌桌区域，别把状态栏/侧边动画算进去

def board_diff(a, b):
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
        out.append((int(gx.mean()), int(gy.mean()), len(g), int(gx.min()), int(gx.max())))
    return out

spine("focus", "--window", WIN); time.sleep(0.2)
before = grab()
spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
time.sleep(0.6)
after = grab()
d = board_diff(before, after)
mask = d > 90
cl = clusters(mask)
print(json.dumps({"hint_click": True, "clusters": cl}, ensure_ascii=False))
if len(cl) < 2:
    print(json.dumps({"ok": False, "why": "高亮没分出两块，可能没牌可走或 Hint 没弹出"})); sys.exit(0)
# 先按「左→右」试，再按「右→左」试
cands = [(cl[0], cl[-1]), (cl[-1], cl[0])]
for frm, to in cands:
    r = spine("drag", "--x", str(frm[0]), "--y", str(frm[1]), "--x2", str(to[0]), "--y2", str(to[1]), "--window", WIN)
    time.sleep(0.5); now = grab()
    if board_diff(before, now).sum() > 200000:
        print(json.dumps({"ok": True, "from": frm[:2], "to": to[:2], "receipt_ok": r.get("ok")}, ensure_ascii=False)); sys.exit(0)
print(json.dumps({"ok": False, "why": "两个方向都没让牌面变"}))