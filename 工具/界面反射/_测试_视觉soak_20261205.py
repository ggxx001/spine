# -*- coding: utf-8 -*-
"""_测试_视觉soak_20261205.py —— 视觉调用长测：核心内存/线程/句柄会不会随调用次数涨。

用法：python _测试_视觉soak_20261205.py --minutes 30 --calls 200 [--gap 0] [--out 路径]
每个间隔打一次 /vision（默认命中语料 want=编辑），同时采样核心 pid 的私有提交、线程、句柄、
worker 的 up/rss/peak；末行吐 JSON 摘要（回归.py 不跑它：时长不进回归）。
"""
import argparse
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = "http://127.0.0.1:8811"
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")


def tok():
    try:
        return open(TOKEN_FILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


def get_json(url, timeout=5.0, token=None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def post_json(url, obj, timeout=180.0, token=None):
    req = urllib.request.Request(url, data=json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=30)
    ap.add_argument("--calls", type=int, default=200)
    ap.add_argument("--gap", type=float, default=0.0, help="每次调用后额外等待秒数")
    ap.add_argument("--text", default="编辑")
    ap.add_argument("--window", default="DeepSeek Harness")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    out = a.out or os.path.join(os.environ.get("TEMP", "."), "vision_soak_%s.jsonl" % time.strftime("%H%M%S"))
    t = tok()
    root = get_json(CORE + "/health")
    core_pid = root.get("pid")
    import psutil
    proc = psutil.Process(core_pid)
    t_end = time.time() + a.minutes * 60
    rows, ok_n, errs = [], 0, []
    i = 0
    with open(out, "w", encoding="utf-8") as f:
        while i < a.calls and time.time() < t_end:
            i += 1
            t0 = time.time()
            try:
                r = post_json(CORE + "/vision", {"text": a.text, "window_title": a.window,
                                                 "budget_ms": 2500, "topk": 3}, token=t)
                ms = int((time.time() - t0) * 1000)
                hit = bool(r.get("ok"))
                ok_n += 1 if hit else 0
                row = {"i": i, "ms": ms, "hit": hit, "n": len(r.get("matches") or []),
                       "via": r.get("via"), "vision": r.get("vision"),
                       "warming": bool(r.get("warming")), "phase": r.get("phase"),
                       "dev": r.get("dev"), "worker_pid": r.get("worker_pid"),
                       "core_private": int(proc.memory_info().private),
                       "core_rss": int(proc.memory_info().rss),
                       "core_threads": proc.num_threads(), "core_handles": proc.num_handles(),
                       "at": int(time.time())}
            except Exception as e:
                errs.append({"i": i, "err": repr(e)[:200]})
                row = {"i": i, "err": repr(e)[:200], "at": int(time.time())}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0 or i == 1:
                print("[%d/%d] %s" % (i, a.calls, json.dumps({k: row.get(k) for k in
                      ("ms", "hit", "core_private", "core_threads", "core_handles")}, ensure_ascii=False)))
            if a.gap:
                time.sleep(a.gap)
    good = [r for r in rows if "ms" in r]
    ms = sorted(r["ms"] for r in good)
    priv = [r["core_private"] for r in good]
    th = [r["core_threads"] for r in good]
    hd = [r["core_handles"] for r in good]
    devs = [r.get("dev") for r in good if r.get("dev")]
    wids = [r.get("worker_pid") for r in good if r.get("worker_pid")]
    summary = {"calls": len(rows), "ok": ok_n, "errs": len(errs),
               "dev_first": devs[0] if devs else None, "dev_last": devs[-1] if devs else None,
               "worker_pid_first": wids[0] if wids else None,
               "worker_pid_last": wids[-1] if wids else None,
               "warming_rows": sum(1 for r in good if r.get("warming")),
               "n_match_first_last": [good[0].get("n") if good else None,
                                      good[-1].get("n") if good else None] if good else None,
               "minutes": round((time.time() - (t_end - a.minutes * 60)) / 60.0, 1),
               "p50_ms": ms[len(ms) // 2] if ms else None,
               "p95_ms": ms[min(len(ms) - 1, int(len(ms) * 0.95))] if ms else None,
               "core_private_first": priv[0] if priv else None,
               "core_private_last": priv[-1] if priv else None,
               "core_private_max": max(priv) if priv else None,
               "threads_first": th[0] if th else None, "threads_last": th[-1] if th else None,
               "handles_first": hd[0] if hd else None, "handles_last": hd[-1] if hd else None,
               "out": out}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if (ok_n == len(good) and not errs) else 1


if __name__ == "__main__":
    sys.exit(main())
