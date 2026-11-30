# -*- coding: utf-8 -*-
r"""评测：把 labels.jsonl 里当前有活窗口的目标，分别喂给 resolve0（融合）与 resolve --by text（老链），
比 IoU>=0.5 的命中、误拒、耗时。只读，不点鼠标。
用法：python 评测_解析器.py [--limit N] [--out 结果.json]
"""
import argparse, json, os, subprocess, sys, time, ctypes
from ctypes import wintypes

def win_origin(title):
    """当前窗口左上角（屏幕物理像素）。基准标注是绝对坐标且记了当时 origin，窗口一动就得重锚。"""
    u = ctypes.windll.user32
    u.FindWindowW.restype = wintypes.HWND
    h = u.FindWindowW(None, title)
    if not h: return None
    r = wintypes.RECT()
    if not u.GetWindowRect(h, ctypes.byref(r)): return None
    return (r.left, r.top)

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = r"<WORKSPACE>\训练\ui-detect\resolve-bench\labels.jsonl"
PY = sys.executable

def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1: return 0.0
    inter = (x2 - x1) * (y2 - y1)
    return inter / float(aw * ah + bw * bh - inter)

def run(args, timeout=90):
    t0 = time.perf_counter()
    try:
        p = subprocess.run([PY] + args, cwd=HERE, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"timeout": True, "ms": int((time.perf_counter()-t0)*1000)}
    txt = p.stdout.decode("utf-8", "replace")
    obj = None
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("{") and ('"resolver"' in line or '"ok"' in line):
            try: obj = json.loads(line)
            except Exception: pass
    if obj is None:
        return {"error": (p.stderr.decode("utf-8","replace") or txt)[-300:], "ms": int((time.perf_counter()-t0)*1000)}
    obj["wall_ms"] = int((time.perf_counter()-t0)*1000)
    return obj

def pct(vals, q):
    if not vals: return None
    vals = sorted(vals); k = max(0, min(len(vals)-1, int(round(q*(len(vals)-1)))))
    return vals[k]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default=os.path.join(HERE, "_研究", "resolve_eval.json"))
    a = ap.parse_args()
    labels = [json.loads(x) for x in open(BENCH, encoding="utf-8")]
    live = set(["维修师 — DeepSeek Harness", "Program Manager", "桌面"])
    rows = []
    for lb in labels:
        if lb["window_title"] not in live: continue
        win = "桌面" if lb["window_title"] in ("Program Manager", "桌面") else lb["window_title"]
        r0 = run(["目标.py", "resolve0", "--window", win, "--name", lb["name"], "--dry"])
        old = run(["目标.py", "resolve", "--by", "text", "--window", win, "--name", lb["name"], "--dry"])
        org = win_origin(lb["window_title"])
        shift = (org[0] - lb["origin"][0], org[1] - lb["origin"][1]) if org else (0, 0)
        lb_now = [lb["rect"][0] + shift[0], lb["rect"][1] + shift[1], lb["rect"][2], lb["rect"][3]]
        _is_desk = lb["window_title"] in ("Program Manager", "桌面")
        # 桌面标注是 2026-11-26 截的 44x44 字形框；她后来挪过图标，标的坐标会整片偏。
        # 偏离超过 40px 就标 stale，从分母里剔除（只报，不算分）——不然后面所有比率都是假的。
        _stale = False
        if _is_desk:
            try:
                import 桌面项 as _D2
                _its = {x["name"]: x for x in _D2.enumerate(limit=400)[0]}
                _it = _its.get(lb["name"])
                if _it:
                    _dx = abs((_it["rect"][0] + _it["rect"][2] // 2) - (lb_now[0] + lb_now[2] // 2))
                    _dy = abs((_it["rect"][1] + _it["rect"][3] // 2) - (lb_now[1] + lb_now[3] // 2))
                    _stale = max(_dx, _dy) > 40
                else:
                    _stale = True
            except Exception:
                _stale = True

        def _hit_item(rect):
            # 桌面：格子中心点用 shell 自己的 LVM_HITTEST 判归属（2026-11-27，25.26）。
            # 为什么不比 IoU：bench 的桌面标注是 44x44 的图标字形框，而 shell 的命中区是
            # 114x85 的格子；两者语义不同，格子中心落在字形框外 2px 也会被判「没点中」。
            if not _is_desk or not rect:
                return None
            try:
                import 桌面项 as _D
                h = _D.hit_test(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
                return bool(h.get("ok") and str(h.get("name") or "").lower() == lb["name"].lower())
            except Exception:
                return None

        def pack(d):
            rect = d.get("rect"); ok = bool(d.get("ok"))
            return {"ok": ok, "gate": d.get("gate"), "reason": d.get("reason"), "rect": rect,
                    "hit_item": _hit_item(rect),
                    "iou": round(iou(rect, lb_now), 3) if rect else 0.0,
                    "center": [rect[0] + rect[2] // 2, rect[1] + rect[3] // 2] if rect else None,
                    "hit_center": (bool(rect) and
                                   lb_now[0] <= rect[0] + rect[2] // 2 <= lb_now[0] + lb_now[2] + 8 and
                                   lb_now[1] <= rect[1] + rect[3] // 2 <= lb_now[1] + lb_now[3] + 8),
                    "ms": d.get("ms"), "wall_ms": d.get("wall_ms"), "single": d.get("single_source"),
                    "source_groups": d.get("source_groups"), "err": d.get("error") or d.get("timeout")}
        rows.append({"id": lb["id"], "name": lb["name"], "difficulty": lb["difficulty"],
                     "is_desktop": _is_desk, "label_stale": _stale,
                     "label_rect": lb_now, "label_origin_shift": shift,
                     "resolver": pack(r0), "baseline": pack(old)})
        if a.limit and len(rows) >= a.limit: break
    def _hit_eff(row):
        d = row["resolver" if False else "resolver"]
        return None

    def summ(key):
        rs = [r[key] for r in rows]
        # 桌面行按「中心点命中该图标（LVM_HITTEST）」算，非桌面行按 IoU>=0.5 算
        def _ok_hit(row, d):
            if row.get("is_desktop") and d.get("hit_item") is not None:
                return bool(d.get("ok")) and bool(d.get("hit_item"))
            return bool(d.get("ok")) and (d.get("iou") or 0) >= 0.5
        got = [d for row, d in zip(rows, rs) if _ok_hit(row, d)]
        wrong = [d for row, d in zip(rows, rs) if d.get("ok") and not _ok_hit(row, d)]
        refused = [r for r in rs if not r.get("ok")]
        ms = [r.get("wall_ms") for r in rs if r.get("wall_ms")]
        hc = [r for r in rs if r.get("ok") and r.get("hit_center")]
        return {"n": len(rs), "hit": len(got), "hit_rate": round(len(got)/max(1,len(rs)),3),
                "hit_center": len(hc), "hit_center_rate": round(len(hc)/max(1,len(rs)),3),
                "wrong_click": len(wrong), "wrong_rate": round(len(wrong)/max(1,len(rs)),3),
                "refused": len(refused), "refuse_rate": round(len(refused)/max(1,len(rs)),3),
                "p50_wall_ms": pct(ms,.5), "p90_wall_ms": pct(ms,.9)}
    out = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": rows,
           "resolver": summ("resolver"), "baseline": summ("baseline")}
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"resolver": out["resolver"], "baseline": out["baseline"]}, ensure_ascii=False))
    for r in rows:
        print("%s %-6s %-3s iou=%.2f gate=%-6s" % (r["id"], r["name"][:6], r["difficulty"][:2],
              r["resolver"]["iou"], str(r["resolver"]["gate"])))

if __name__ == "__main__":
    main()
