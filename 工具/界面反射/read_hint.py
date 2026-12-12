# 点一次提示 -> 立刻读 UIA 里的「提示」标记 -> 打印两张牌的矩形
import json, subprocess, sys, time
from pathlib import Path
import uiautomation as auto
HERE = Path(__file__).resolve().parent
WIN = "Solitaire & Casual Games"
HINT = (859, 1267)

def spine(*a):
    p = subprocess.run([sys.executable, str(HERE / "脊髓统.py"), *a], capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try: return json.loads(line)
            except Exception: pass
    return {}

def cards():
    w = auto.WindowControl(searchDepth=1, Name=WIN)
    out = []
    def walk(c, d=0):
        if d > 12: return
        try:
            for ch in c.GetChildren():
                nm = ch.Name or ""
                if ch.ControlTypeName == "CustomControl" and nm:
                    r = ch.BoundingRectangle
                    out.append({"n": nm, "x": r.left, "y": r.top, "w": r.width(), "h": r.height()})
                walk(ch, d + 1)
        except Exception:
            pass
    walk(w)
    return out

r = spine("click", "--x", str(HINT[0]), "--y", str(HINT[1]), "--window", WIN)
time.sleep(0.5)
cs = cards()
hints = [c for c in cs if "提示" in c["n"]]
print(json.dumps({"click_ok": r.get("ok"), "n_cards": len(cs), "hints": hints}, ensure_ascii=False))
