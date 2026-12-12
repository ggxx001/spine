# -*- coding: utf-8 -*-
"""act 性能复测：默认 / --lite / --settle 各 N 次，打印每次 ms 与中位数。
用法：python -X utf8 _测试_act性能_20261201.py [N]
"""
import json
import statistics
import time
import subprocess
import sys

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
SPINE = HERE + r"\脊髓统.py"
MODES = [("default", []), ("lite", ["--lite"]), ("settle120", ["--settle", "120"])]


def run(n=3, window="性能靶", name="近处甲"):
    out = {}
    for label, extra in MODES:
        rows = []
        NAMES=["近处甲","近处乙","近处丙"]
        for i in range(n):
            time.sleep(6.3)
            p = subprocess.run([sys.executable, "-X", "utf8", SPINE, "act", "--window", window,
                                "--name", NAMES[i % 3]] + extra + ["--full"],
                               capture_output=True, text=True, encoding="utf-8", cwd=HERE, timeout=120)
            line = (p.stdout or "").strip().splitlines()
            try:
                d = json.loads(line[-1]) if line else {}
            except Exception:
                d = {}
            rows.append({"ms": d.get("ms"), "ok": d.get("ok"), "state": d.get("state"),
                         "changed": d.get("changed"), "pixel_changed": d.get("pixel_changed"),
                         "window_changed": d.get("window_changed"),
                         "skipped": bool(d.get("window_diff_skipped")),
                         "find_ms": d.get("find_ms")})
        ms = [r["ms"] for r in rows if isinstance(r.get("ms"), int)]
        out[label] = {"runs": rows, "median": statistics.median(ms) if ms else None,
                      "min": min(ms) if ms else None, "max": max(ms) if ms else None}
        print(label, "median", out[label]["median"], "runs", [r["ms"] for r in rows],
              "ok", [r["ok"] for r in rows])
    return out


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    r = run(n)
    print(json.dumps(r, ensure_ascii=False, indent=1))
