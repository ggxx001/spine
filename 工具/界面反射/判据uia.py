"""判据uia.py —— 用 UIA 直接判「这一下点在了什么控件上」

背景：脊髓原来的 hit: 路径要 settle 350ms + verify 350ms≈700ms；UIA 的 ControlFromPoint
热态只要几毫秒，而且判据是「控件身份/矩形包含」而不是标题片段。

用法：
  python 判据uia.py --bench 100            三个自适应采样点各跑 100 次，输出 P50/P95/最慢
  python 判据uia.py --at 1280,700          单点判一次，输出 JSON
  python 判据uia.py --selftest             自检：矩形包含判定 + 无元素时的行为
"""
import argparse, json, statistics, sys, time

import uiautomation as auto


def _warmup():
    """首次 COM/UIA 调用会慢（实测首帧 65ms），基准前先热几次并丢掉。"""
    for _ in range(5):
        auto.ControlFromPoint(2, 2)


def judge(x, y):
    t0 = time.perf_counter()
    c = auto.ControlFromPoint(int(x), int(y))
    ms = (time.perf_counter() - t0) * 1000.0
    if c is None:
        return {"ok": False, "why": "no-element", "x": int(x), "y": int(y), "ms": round(ms, 3)}
    try:
        r = c.BoundingRectangle
        rect = {"l": r.left, "t": r.top, "r": r.right, "b": r.bottom}
        inside = rect["l"] <= int(x) <= rect["r"] and rect["t"] <= int(y) <= rect["b"]
    except Exception as e:
        return {"ok": False, "why": "rect-failed: " + str(e), "x": int(x), "y": int(y), "ms": round(ms, 3)}
    return {
        "ok": True, "x": int(x), "y": int(y),
        "ctype": c.ControlTypeName, "name": c.Name or "", "class": c.ClassName or "",
        "rect": rect, "contains": inside, "ms": round(ms, 3),
    }


def sample_points():
    """自适应取三个点：左上角、屏幕中心、底部中央（不同分辨率都能跑）。"""
    import ctypes
    u = ctypes.windll.user32
    w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    return [(max(2, int(w * 0.01)), max(2, int(h * 0.01))), (w // 2, h // 2), (w // 2, int(h * 0.95))]


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[k], 3)


def bench(n):
    _warmup()
    out = []
    for (x, y) in sample_points():
        hits, miss, ms = 0, 0, []
        first = None
        for i in range(n):
            r = judge(x, y)
            if r["ok"]:
                hits += 1
                if first is None:
                    first = {k: r[k] for k in ("ctype", "name", "contains")}
            else:
                miss += 1
            ms.append(r["ms"])
        out.append({
            "x": x, "y": y, "n": n, "ok": hits, "miss": miss,
            "p50": pct(ms, 50), "p95": pct(ms, 95), "max": round(max(ms), 3) if ms else None,
            "first_element": first,
        })
    return out


def selftest():
    ok = True
    r = judge(2, 2)
    if not r["ok"]:
        print("[FAIL] 左上角拿不到元素:", r); ok = False
    else:
        if not r["contains"]:
            print("[FAIL] 返回的矩形不包含采样点:", r); ok = False
        else:
            print("[PASS] 左上角 ->", r["ctype"], "|", (r["name"] or "(无名)")[:30], "|", r["ms"], "ms")
    r2 = judge(-5, -5)
    print("[INFO] 越界坐标的行为:", json.dumps(r2, ensure_ascii=False))
    if r2["ok"] and r2["contains"]:
        print("[FAIL] 越界坐标竟判为包含"); ok = False
    print("自检结果:", "全过" if ok else "有失败")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", type=int, default=0)
    ap.add_argument("--at", default="")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    auto.SetGlobalSearchTimeout(1.0)
    if a.selftest:
        return selftest()
    if a.at:
        x, y = [int(v) for v in a.at.split(",")]
        print(json.dumps(judge(x, y), ensure_ascii=False))
        return 0
    n = a.bench or 100
    res = bench(n)
    print(json.dumps({"bench": n, "points": res}, ensure_ascii=False, indent=1))
    worst = max([p["p50"] or 0 for p in res] or [0])
    return 0 if worst < 20 else 2


if __name__ == "__main__":
    sys.exit(main())
