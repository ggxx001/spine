# -*- coding: utf-8 -*-
"""t17 ②旋钮 ③三状态说法 的自测。

② --cap/--thr 能从命令行改，并且回执里写出当前值（knobs）。
③ trusted/foreign、no_change、no_image 三种说法各归各位。
"""
import os, sys, json, subprocess, importlib.util
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
from PIL import Image

name = "_spine_t17_probe"
loader = SourceFileLoader(name, os.path.join(HERE, "脊髓统.py"))
spec = importlib.util.spec_from_loader(name, loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

out = {}

# ③ no_image
r = m._pixel_area_verdict(None, None, (0, 0, 100, 100), 0)
out["no_image"] = {"verdict": r.get("verdict"), "note": r.get("note")}

# ③ no_change
a = Image.new("RGB", (100, 100), (10, 20, 30))
b = Image.new("RGB", (100, 100), (10, 20, 30))
r = m._pixel_area_verdict(a, b, (0, 0, 100, 100), 0)
out["no_change"] = {"verdict": r.get("verdict"), "note": r.get("note")}

# ③ trusted（造两张只差一像素块的图，目标是那块所在的顶层窗口=做不到，所以只验 note 那句）
c = Image.new("RGB", (100, 100), (10, 20, 30))
d = c.copy()
d.paste((200, 200, 200), (10, 10, 20, 20))
r = m._pixel_area_verdict(c, d, (0, 0, 100, 100), 0)
out["changed_no_target"] = {"verdict": r.get("verdict"), "note": r.get("note"),
                            "why": (r.get("why") or "")[:120], "knobs": r.get("knobs")}

# ② 旋钮：默认 vs --cap/--thr 传进来
cap, thr = m._pix_knobs()
out["knobs_default"] = {"cap": cap, "thr": thr}
sys.argv = ["脊髓统.py", "click", "--cap", "12", "--thr", "40"]
cap2, thr2 = m._pix_knobs()
out["knobs_from_argv"] = {"cap": cap2, "thr": thr2}
sys.argv = ["脊髓统.py", "click", "--cap=8", "--thr=99"]
cap3, thr3 = m._pix_knobs()
out["knobs_from_argv_eq"] = {"cap": cap3, "thr": thr3}

# ② 端到端：真点一次，用 --cap 12 --thr 40，看回执 knobs 与 sampling.picked
GUARD = os.path.join(HERE, "state", "repeat_guard.json")
if os.path.exists(GUARD):
    os.remove(GUARD)
p = subprocess.run([sys.executable, "-X", "utf8", "脊髓统.py", "click", "--window", "T15靶",
                    "--x", "671", "--y", "625", "--allow-now", "--cap", "12", "--thr", "40"],
                   capture_output=True, text=True, encoding="utf-8", timeout=120)
rec = None
for ln in reversed((p.stdout or "").strip().splitlines()):
    ln = ln.strip()
    if ln.startswith("{") and ln.endswith("}"):
        rec = json.loads(ln)
        break
ow = (rec or {}).get("pixel_owners") or {}
out["cli_cap12"] = {"ok": (rec or {}).get("ok"), "knobs": (rec or {}).get("pixel_knobs"),
                    "sampling": ow.get("sampling"), "points": ow.get("points"),
                    "verdict": ow.get("verdict")}

with open(r"D:\嘎嘎大鱼\_tmp\t17_旋钮.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False, indent=1)[:2600])
