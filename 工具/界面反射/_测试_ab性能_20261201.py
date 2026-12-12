# -*- coding: utf-8 -*-
"""act/click 性能 A/B：把脊髓统.py 换成指定版本跑一遍，再换回来。
用法：python -X utf8 _测试_ab性能_20261201.py <spine.py 路径> <标签>
轮换三个按钮点，避免 6s 重复闸；每次间隔 6.6s。
"""
import json
import statistics
import subprocess
import sys
import time

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
NAMES = ["近处甲", "近处乙", "近处丙"]
PTS = {"近处甲": (919, 617), "近处乙": (1129, 617), "近处丙": (1339, 617)}


def one(spine, argv, tag):
    t0 = time.perf_counter()
    p = subprocess.run([sys.executable, "-X", "utf8", spine] + argv, capture_output=True,
                       text=True, encoding="utf-8", cwd=HERE, timeout=180)
    wall = int(round((time.perf_counter() - t0) * 1000))
    line = (p.stdout or "").strip().splitlines()
    d = {}
    try:
        d = json.loads(line[-1]) if line else {}
    except Exception:
        d = {}
    return {"tag": tag, "wall_ms": wall, "ms": d.get("ms"), "ok": d.get("ok"),
            "changed": d.get("changed"), "settle_used": d.get("settle_used_ms"),
            "skip": bool(d.get("window_diff_skipped")), "lite": d.get("lite"),
            "settle": d.get("settle_ms")}


def main():
    spine, label = sys.argv[1], sys.argv[2]
    out = {}
    i = 0
    jobs = []
    for j in range(3):
        n = NAMES[i % 3]; i += 1
        jobs.append(("act-default", ["act", "--window", "性能靶", "--name", n, "--full"]))
    for j in range(3):
        n = NAMES[i % 3]; i += 1
        jobs.append(("act-lite", ["act", "--window", "性能靶", "--name", n, "--lite", "--full"]))
    for j in range(3):
        n = NAMES[i % 3]; i += 1
        jobs.append(("act-settle120", ["act", "--window", "性能靶", "--name", n,
                                       "--settle", "120", "--full"]))
    for j in range(3):
        n = NAMES[i % 3]; i += 1
        x, y = PTS[n]
        jobs.append(("click-default", ["click", "--x", str(x), "--y", str(y),
                                       "--window", "性能靶", "--full"]))
    rows = []
    for tag, argv in jobs:
        time.sleep(6.6)
        r = one(spine, argv, tag)
        rows.append(r)
        print(label, tag, r["ms"], "wall", r["wall_ms"], "ok", r["ok"], "changed", r["changed"],
              "settle_used", r["settle_used"], "lite", r["lite"], flush=True)
    for tag in ("act-default", "act-lite", "act-settle120", "click-default"):
        ms = [r["ms"] for r in rows if r["tag"] == tag and isinstance(r.get("ms"), int)]
        out[tag] = {"median": statistics.median(ms) if ms else None, "runs": ms}
    print(label, "SUMMARY", json.dumps(out, ensure_ascii=False))
    json.dump({"label": label, "rows": rows, "summary": out}, open(
        HERE + r"\_tmp\perf_%s.json" % label, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
