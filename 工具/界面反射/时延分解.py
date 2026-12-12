# -*- coding: utf-8 -*-
"""时延分解.py —— 把 序列.py 写下的单步分段计时摊开：12 段各自的 p50/p95，外加总步时。

事实源只有一处：运行\\时延\\steps.jsonl（序列.py 每步追加一行，seg 字段就是分段毫秒）。
本脚本不重新测、不估算、不补零——文件里没有的段就记 n=0，绝不拿 0 冒充「很快」。

用法：
  python 时延分解.py                    # 最近 20 步
  python 时延分解.py --steps 50         # 最近 50 步
  python 时延分解.py --steps 50 --json 运行\\时延\\分解-p50.json
  python 时延分解.py --kind click_rel   # 只看某一类步骤

判据口径（与 /metrics 的 spine_step_duration_seconds 同源，别处不要另算一套）：
- p50/p95 用 nearest-rank（要第 ceil(q*n) 个，不插值），与 指标.QuantileWindow 同口径。
- total 段用「回执 ms」算，不用 seg 之和——段和与回执 ms 的差就是没被埋点的零碎时间。
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
STEP_JSONL = os.path.join(BASE, "运行", "时延", "steps.jsonl")

# 12 段（与 序列.SEG_NAMES 的埋点段一一对应；other/total 是派生值，不算在 12 段里）
SEGS = ("resolve", "gate", "foreground", "act", "observe", "cap",
        "hash", "effect", "text", "verify", "retry", "evidence")


def _pct(vals, q):
    """nearest-rank 分位（不插值）：要第 ceil(q*n) 个，1-based。"""
    if not vals:
        return 0.0
    s = sorted(vals)
    k = int(-(-len(s) * q // 1))          # ceil(q*n) 的整数写法，避免浮点误差
    k = max(1, min(len(s), k))
    return float(s[k - 1])


def _load(path, steps, kind=None):
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln.startswith("{"):
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if kind and str(rec.get("kind")) != kind:
                continue
            rows.append(rec)
    return rows[-int(steps):] if steps and steps > 0 else rows


def summarize(rows):
    out = {"rows": len(rows), "segments": {}, "total": {}}
    if not rows:
        for s in SEGS:
            out["segments"][s] = {"n": 0, "p50": 0.0, "p95": 0.0, "mean": 0.0, "max": 0.0}
        out["total"] = {"n": 0, "p50": 0.0, "p95": 0.0, "mean": 0.0, "max": 0.0}
        return out
    for s in SEGS:
        vals = []
        for r in rows:
            v = (r.get("seg") or {}).get(s)
            if v is None:
                continue
            try:
                vals.append(float(v))
            except Exception:
                pass
        out["segments"][s] = {
            "n": len(vals),
            "p50": round(_pct(vals, 0.50), 1),
            "p95": round(_pct(vals, 0.95), 1),
            "mean": round(sum(vals) / len(vals), 1) if vals else 0.0,
            "max": round(max(vals), 1) if vals else 0.0,
        }
    tot = [float(r.get("ms") or 0) for r in rows]
    residual = []
    for r in rows:
        try:
            s = sum(float((r.get("seg") or {}).get(k) or 0) for k in SEGS)
            residual.append(float(r.get("ms") or 0) - s)
        except Exception:
            pass
    out["residual"] = {"n": len(residual),
                       "p50": round(_pct(residual, 0.50), 1) if residual else 0.0,
                       "p95": round(_pct(residual, 0.95), 1) if residual else 0.0,
                       "max": round(max(residual), 1) if residual else 0.0}
    out["total"] = {"n": len(tot), "p50": round(_pct(tot, 0.50), 1), "p95": round(_pct(tot, 0.95), 1),
                    "mean": round(sum(tot) / len(tot), 1) if tot else 0.0,
                    "max": round(max(tot), 1) if tot else 0.0}
    return out


def _print_table(rep, title):
    print("== %s ==" % title)
    print("%-12s %5s %9s %9s %9s %9s" % ("seg", "n", "p50(ms)", "p95(ms)", "mean", "max"))
    for s in SEGS:
        d = rep["segments"][s]
        print("%-12s %5d %9.1f %9.1f %9.1f %9.1f" % (s, d["n"], d["p50"], d["p95"], d["mean"], d["max"]))
    t = rep["total"]
    print("%-12s %5d %9.1f %9.1f %9.1f %9.1f  ← 回执 ms（段和之外还有没埋点的时间）"
          % ("total", t["n"], t["p50"], t["p95"], t["mean"], t["max"]))
    # 注意：各段 p50 不可相加（不同次动作的 p50 不在同一行上）。要看「没埋点的零碎」，
    # 必须在同一行里先减再取分位，所以这里算的是 per-row (ms − Σseg) 的 p50。
    seg_sum = sum(rep["segments"][s]["p50"] for s in SEGS)
    res = rep.get("residual") or {}
    print("各段 p50 之和 = %.1f ms（**不可加**，不同次动作的 p50 不在同一行）｜ total p50 = %.1f ms"
          % (seg_sum, t["p50"]))
    if res:
        print("同行残差 p50 = %.1f ms ｜ p95 = %.1f ms ｜ max = %.1f ms（= 回执 ms − 该行各段之和，"
              "即未埋点零碎：等让位闸之外的开销、工具调用前后的零碎）"
              % (res.get("p50", 0.0), res.get("p95", 0.0), res.get("max", 0.0)))


def main(argv=None):
    ap = argparse.ArgumentParser(description="脊髓单步时延分解（12 段 p50/p95）")
    ap.add_argument("--steps", type=int, default=20, help="取最近 N 步（默认 20；0 = 全部）")
    ap.add_argument("--kind", default="", help="只看某一类步骤（click_rel / type / ...）")
    ap.add_argument("--file", default=STEP_JSONL, help="steps.jsonl 路径（默认 运行\\时延\\steps.jsonl）")
    ap.add_argument("--json", default="", help="把结果另存成 JSON（给报告引用）")
    ap.add_argument("--tag", default="", help="JSON 里带一个 run-tag，便于对照")
    a = ap.parse_args(argv)

    rows = _load(a.file, a.steps, a.kind or None)
    rep = summarize(rows)
    _shown = a.file
    try:
        if os.path.abspath(a.file).lower().startswith(os.path.abspath(BASE).lower() + os.sep):
            _shown = os.path.relpath(os.path.abspath(a.file), BASE).replace(os.sep, "/")
    except Exception:
        pass
    src = _shown if os.path.exists(a.file) else "（没有文件：%s）" % _shown
    title = "最近 %d 步%s ｜ 源=%s" % (len(rows), ("｜kind=" + a.kind) if a.kind else "", src)
    _print_table(rep, title)

    out = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
           "tag": a.tag or "", "source": a.file, "kind": a.kind or "",
           "steps_requested": a.steps, "segments": rep["segments"], "total": rep["total"]}
    if a.json:
        try:
            d = os.path.dirname(os.path.abspath(a.json))
            if d:
                os.makedirs(d, exist_ok=True)
            with open(a.json, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
            print("JSON → %s" % a.json)
        except Exception as e:
            print("JSON 写失败：%r" % (e,), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
