# -*- coding: utf-8 -*-
"""交错 A/B（消除「先跑的那版吃亏/占便宜」）：同一轮里先旧后新，交替点三个按钮。"""
import json
import statistics
import subprocess
import sys
import time

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
OLD = HERE + r"\_旧版_脊髓统_2355.py"
NEW = HERE + r"\脊髓统.py"
NAMES = ["近处甲", "近处乙", "近处丙"]
PTS = {"近处甲": (919, 617), "近处乙": (1129, 617), "近处丙": (1339, 617)}


def one(spine, argv):
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-X", "utf8", spine] + argv, capture_output=True,
                       text=True, encoding="utf-8", cwd=HERE, timeout=180)
    wall = int(round((time.perf_counter() - t0) * 1000))
    line = (p.stdout or "").strip().splitlines()
    try:
        d = json.loads(line[-1]) if line else {}
    except Exception:
        d = {}
    return {"wall": wall, "ms": d.get("ms"), "ok": d.get("ok"),
            "changed": d.get("changed"), "settle_used": d.get("settle_used_ms")}


def main():
    res = {"OLD": [], "NEW": []}
    i = 0
    for k in range(3):
        n = NAMES[i % 3]; x, y = PTS[n]; i += 1
        argv = ["click", "--x", str(x), "--y", str(y), "--window", "性能靶", "--full"]
        for lab, sp in (("OLD", OLD), ("NEW", NEW)):
            time.sleep(6.6)
            r = one(sp, argv)
            r["case"] = "click-" + n
            res[lab].append(r)
            print(lab, r["case"], "wall", r["wall"], "ms", r["ms"], "ok", r["ok"], flush=True)
    i = 0
    for k in range(3):
        n = NAMES[i % 3]; i += 1
        argv = ["act", "--window", "性能靶", "--name", n, "--full"]
        for lab, sp in (("OLD", OLD), ("NEW", NEW)):
            time.sleep(6.6)
            r = one(sp, argv)
            r["case"] = "act-" + n
            res[lab].append(r)
            print(lab, r["case"], "wall", r["wall"], "ms", r["ms"], "ok", r["ok"], flush=True)
    out = {}
    for lab in ("OLD", "NEW"):
        w = [r["wall"] for r in res[lab]]
        m = [r["ms"] for r in res[lab] if isinstance(r.get("ms"), int)]
        cw = [r["wall"] for r in res[lab] if r["case"].startswith("click")]
        aw = [r["wall"] for r in res[lab] if r["case"].startswith("act")]
        out[lab] = {"wall_med": statistics.median(w), "ms_med": statistics.median(m) if m else None,
                    "click_wall_med": statistics.median(cw) if cw else None,
                    "act_wall_med": statistics.median(aw) if aw else None,
                    "ok": sum(1 for r in res[lab] if r["ok"]), "n": len(res[lab])}
    print("INTERLEAVED", json.dumps(out, ensure_ascii=False))
    json.dump({"rows": res, "summary": out}, open(HERE + r"\_tmp\perf_interleaved.json", "w",
                                                  encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
