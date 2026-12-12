# 适而动.py —— 让「动一下」这件事变顺的薄层（v2）
# 只做三件事：
#   1) 一次动作没让画面变，就换另一种手势（拖 -> 点选+点目标），而不是原地重试同一种
#   2) 动作前后自己抓窗口区域比对，不靠人回头看整屏
#   3) 回执只给一行结论：成了没有、用的是哪种手势、差多少
import argparse, json, subprocess, sys, time
from pathlib import Path
from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
SPINE = HERE / "脊髓统.py"

def spine(*args):
    p = subprocess.run([sys.executable, str(SPINE), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except Exception:
                pass
    return {"ok": False, "why": "no-json", "stderr": (p.stderr or "")[-300:]}

def rect_of(window):
    w = spine("windows", "--full")
    for it in w.get("windows", []):
        if window.lower() in (it.get("title") or "").lower():
            return it["rect"]
    return None

def box(p, r=40):
    return (p[0] - r, p[1] - r, p[0] + r, p[1] + r)

def shot(p):
    im = ImageGrab.grab(bbox=box(p), all_screens=True)
    return im.convert("L")

def diff(a, b):
    pa, pb = list(a.getdata()), list(b.getdata())
    n = sum(1 for x, y in zip(pa, pb) if abs(x - y) > 12)
    return round(n / len(pa), 4)

def gesture(kind, frm, to, window, dry):
    x1, y1 = frm; x2, y2 = to
    if kind == "drag":
        r = spine("drag", "--x", str(x1), "--y", str(y1), "--x2", str(x2), "--y2", str(y2), "--window", window, *(["--dry"] if dry else []))
        return r.get("ok", False)
    a = spine("click", "--x", str(x1), "--y", str(y1), "--window", window, *(["--dry"] if dry else []))
    if not a.get("ok"):
        return False
    time.sleep(0.05)
    b = spine("click", "--x", str(x2), "--y", str(y2), "--window", window, *(["--dry"] if dry else []))
    return bool(b.get("ok"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="frm", required=True, help="起点 形如 1576,847")
    ap.add_argument("--to", dest="to", required=True, help="终点 形如 97,847")
    ap.add_argument("--window", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    frm = tuple(int(v) for v in a.frm.replace(" ", "").split(","))
    to = tuple(int(v) for v in a.to.replace(" ", "").split(","))
    spine("focus", "--window", a.window)          # 先把目标窗拉到前台，否则「变没变」量的是别的窗口
    time.sleep(0.15)
    tries = []
    for kind in ("drag", "select"):
        before = shot(frm), shot(to)
        ok = gesture(kind, frm, to, a.window, a.dry)
        time.sleep(0.35)
        after = shot(frm), shot(to)
        d = max(diff(before[0], after[0]), diff(before[1], after[1]))
        tries.append({"gesture": kind, "receipt_ok": ok, "changed": round(d * 100, 2)})
        if d >= 0.05 or a.dry:
            print(json.dumps({"ok": True, "gesture": kind, "attempts": tries, "note": "画面变了，按成了"}, ensure_ascii=False))
            return
    print(json.dumps({"ok": False, "attempts": tries, "next": "两种手势都没让画面变：看整屏，确认是不是被遮挡/窗口不在前台/坐标偏了"}, ensure_ascii=False))

if __name__ == "__main__":
    main()