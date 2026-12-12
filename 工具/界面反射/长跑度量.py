# -*- coding: utf-8 -*-
"""长跑度量.py —— 「每次采样对基线的涨幅」的纯计算（fix-3 B1/B6）。

判据口径（交接\\脊髓-内存预算.md §8.6 指挥者裁定）：判据 = **常驻漂移**，即 inflight==0 子集的
max_growth_steady_pct ≤10%；max_sample_growth_pct 是**披露口径**（含单次推理的瞬时尖峰），**不判绿**。
旧口径「末次 rss vs 首个生命期基线」保留但只作对照：
重启会换基线，跨生命期相减会把 +10.1% 的真实触发读成 −3.98%（fix-2 的假绿就是这么来的）。

没有 IO、没有全局状态：probe-run.py 和 测试_长跑度量.py 用同一份算法，避免「脚本里算一套、报告里说一套」。
"""
import math


def sample_growth_pct(rss_bytes, base_bytes):
    """本次采样相对本次生命期基线的涨幅（%）。无基线/无读数返回 None（不拿 0 冒充「没涨」）。"""
    try:
        b = float(base_bytes)
        r = float(rss_bytes)
    except (TypeError, ValueError):
        return None
    if b <= 0 or r <= 0:
        return None
    return round((r - b) * 100.0 / b, 3)


def pctl(vals, p):
    """nearest-rank 分位（与 指标.py 同口径，不插值）。空集返回 None。"""
    v = sorted(float(x) for x in vals if x is not None)
    if not v:
        return None
    k = int(math.ceil(p / 100.0 * len(v))) - 1
    return round(v[max(0, min(len(v) - 1, k))], 3)


def aggregate(requests):
    """按生命期(pid)分组统计采样涨幅。

    requests: [{"pid": int, "rss_bytes": int, "base_bytes": int, "inflight": 0/1}]
    返回的 max_sample_growth_pct 是全程最大（各生命期最大值的最大），p95/p50 是全样本分位。

    2026-12-07 fix-5（review-3 m1/m2）：判据改口径后这里必须同时给 `steady`（`inflight==0` 子集）——
    判绿看 `max_growth_steady_pct`（指挥者裁定的「常驻漂移」），`max_sample_growth_pct` 只作披露。
    """
    per = {}
    allp = []
    steady = []
    for x in requests or []:
        pct = x.get("sample_growth_pct")
        if pct is None:
            pct = sample_growth_pct(x.get("rss_bytes"), x.get("base_bytes"))
        if pct is None:
            continue
        pid = x.get("pid")
        d = per.setdefault(pid, {"samples": 0, "max_sample_growth_pct": None, "pcts": []})
        d["samples"] += 1
        d["pcts"].append(pct)
        cur = d["max_sample_growth_pct"]
        d["max_sample_growth_pct"] = pct if cur is None else max(cur, pct)
        allp.append(pct)
        if x.get("inflight") == 0:
            steady.append(pct)
    lt_max = [d["max_sample_growth_pct"] for d in per.values()
              if d["max_sample_growth_pct"] is not None]
    out = {
        "sample_count": len(allp),
        "max_sample_growth_pct": max(allp) if allp else None,
        "p95_sample_growth_pct": pctl(allp, 95),
        "p50_sample_growth_pct": pctl(allp, 50),
        "steady": {
            "n": len(steady),
            "max_growth_steady_pct": max(steady) if steady else None,
            "p95_growth_steady_pct": pctl(steady, 95),
            "p50_growth_steady_pct": pctl(steady, 50),
            "over10_n": sum(1 for v in steady if v > 10.0),
            "busy_n": len(allp) - len(steady),
            "busy_over10_n": sum(1 for v in allp if v > 10.0) - sum(1 for v in steady if v > 10.0),
        },
        "max_of_lifetime_maxima": max(lt_max) if lt_max else None,
        "per_lifetime": {str(k): {"samples": v["samples"],
                                  "max_sample_growth_pct": v["max_sample_growth_pct"],
                                  "p50_sample_growth_pct": pctl(v["pcts"], 50)}
                         for k, v in per.items()},
        "lifetimes": len([k for k in per if k is not None]),
    }
    out["max_sample_le_10"] = (out["max_sample_growth_pct"] is not None
                               and out["max_sample_growth_pct"] <= 10.0)
    out["max_steady_le_10"] = (out["steady"]["max_growth_steady_pct"] is not None
                               and out["steady"]["max_growth_steady_pct"] <= 10.0)
    return out


def legacy_last_vs_first(lifetimes, last_rss_bytes):
    """旧口径（只作对照，不许单独判绿）：末次 rss vs 首个生命期基线。"""
    first_base = next((lt.get("first_base_bytes") for lt in (lifetimes or [])
                       if lt.get("first_base_bytes")), None)
    if not first_base or not last_rss_bytes:
        return None
    return round((float(last_rss_bytes) - float(first_base)) * 100.0 / float(first_base), 2)
