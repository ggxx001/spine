# -*- coding: utf-8 -*-
r"""测试_事件流并发.py —— 事件流 emit 的**进程内多线程**并发用例。

issue: events-emit-not-thread-safe / P1
  实测现象（修 service-events-no-emit-on-service-paths 时测到）：同一进程多线程并发 emit，
  同一 trace 写出三行（start,start,end），seq 出现重复号（seq5、seq11 各三行）。
  病根：`_LOCK = {"f": None, "depth": 0}` 与 `_CACHE`、`_BUF` 都是**进程级共享**对象，
  可重入计数 depth 被别的线程看到 >0 就当成「自己嵌套」直接放行 —— 后来的线程既不进
  msvcrt 文件锁，也不排队，于是「反读最大 seq」与「追加写」落进不同的临界区，撞号 + 重行。

判据（只查流的性质，不钉实现）：
  1) 每一行都能 json 解析 —— 并发写不许出现半行/串行（_BUF 共享时的撕裂）；
  2) 行数 == threads*traces*2（一行不多、一行不少）；
  3) seq 全唯一；
  4) 每条 trace 恰好 1 行 start + 1 行 end，且 start 的 seq < end 的 seq。

用法：
  python 测试_事件流并发.py                # 100 轮（交付口径），全绿 exit 0
  python 测试_事件流并发.py --rounds 1     # 只跑 1 轮，用来看原始坏读数
  python 测试_事件流并发.py --rounds 3 --keep   # 留下临时账本便于翻原文

不碰生产流（每轮一个 tempfile 账本）、不开管道（SPINE_EV_PIPE=off）、不量窗口
（SPINE_EVT_TARGET=0）、不起 GUI、不动键鼠。
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 事件流 as EV   # noqa: E402  （测试对象就是它，不复制路径、不复制实现）

THREADS = 20
TRACES = 5           # 每线程 5 条 trace，每条 trace 一对 start/end


def _new_path(workdir, rnd):
    return os.path.join(workdir, "并发账本_%03d.jsonl" % rnd)


def run_round(path, threads=THREADS, traces=TRACES):
    """跑一轮：threads 个线程，同一起跑线，各写 traces 条 trace 的 start/end。

    同一起跑线用 Barrier —— 只把「彼此平行」压实；不加它，线程可能被 GIL/启动开销排成
    准串行，坏读数会时有时无（改前实测：不设屏障时 5 轮才红 2 轮）。
    """
    os.environ["SPINE_EV_PATH"] = path
    os.environ["SPINE_EV_PIPE"] = "off"      # 不投管道：这层要测的是文件
    os.environ["SPINE_EVT_TARGET"] = "0"     # 不量窗口：这层要测的是写盘
    barrier = threading.Barrier(threads, timeout=60)
    errs = []

    def worker(ti):
        try:
            barrier.wait()
        except Exception as e:                # 屏障超时也要把话说清楚，不许静默少写
            errs.append("t%02d barrier: %r" % (ti, e))
            return
        try:
            for k in range(traces):
                tr = "r-t%02d-%d" % (ti, k)
                EV.emit("start", "click", trace=tr)
                EV.emit("end", "click", state=True, ms=1, trace=tr)
        except Exception:
            errs.append("t%02d emit:\n%s" % (ti, traceback.format_exc()))

    ts = [threading.Thread(target=worker, args=(i,), name="ev-w%02d" % i)
          for i in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    stuck = [t.name for t in ts if t.is_alive()]
    return errs, stuck


def analyze(path, threads=THREADS, traces=TRACES):
    """把一轮的账本读成读数。返回 dict，键名直接进报告。"""
    rows, bad_json, bad_raw = 0, 0, []
    recs = []
    try:
        with open(path, "rb") as f:
            blob = f.read()
    except OSError as e:
        return {"missing": repr(e), "rows": 0, "bad_json": 0, "seq_dup": 0,
                "seq_unique": True, "pair_bad": [], "pair_ok": 0,
                "traces": 0, "expect_rows": threads * traces * 2}
    for raw in blob.split(b"\n"):
        if not raw.strip():
            continue
        rows += 1
        try:
            d = json.loads(raw.decode("utf-8"))
        except Exception:
            bad_json += 1
            if len(bad_raw) < 3:
                bad_raw.append(raw[:160].decode("utf-8", "replace"))
            continue
        if isinstance(d, dict):
            recs.append(d)
    seqs = [d.get("seq") for d in recs]
    uniq = set(s for s in seqs if isinstance(s, int))
    by_trace = {}
    for d in recs:
        by_trace.setdefault(str(d.get("trace")), []).append(d)
    pair_ok = 0
    pair_bad = []
    for tr, lst in by_trace.items():
        phases = [d.get("phase") for d in lst]
        sq = [d.get("seq") for d in lst]
        good = (len(lst) == 2 and phases.count("start") == 1 and phases.count("end") == 1
                and isinstance(sq[0], int) and isinstance(sq[1], int))
        if good:
            st = lst[0] if lst[0].get("phase") == "start" else lst[1]
            en = lst[1] if st is lst[0] else lst[0]
            good = st.get("seq") < en.get("seq")
        if good:
            pair_ok += 1
        else:
            pair_bad.append([tr, phases, sq])
    return {"missing": None, "rows": rows, "bad_json": bad_json, "bad_raw": bad_raw,
            "seq_dup": rows - len(uniq) if rows else 0,
            "seq_unique": (rows == len(uniq)),
            "pair_bad": pair_bad, "pair_ok": pair_ok, "traces": len(by_trace),
            "expect_rows": threads * traces * 2,
            "expect_traces": threads * traces}


def main():
    ap = argparse.ArgumentParser(description="事件流 emit 进程内多线程并发用例")
    ap.add_argument("--rounds", type=int, default=100)
    ap.add_argument("--threads", type=int, default=THREADS)
    ap.add_argument("--traces", type=int, default=TRACES)
    ap.add_argument("--keep", action="store_true", help="保留临时账本目录")
    a = ap.parse_args()

    workdir = tempfile.mkdtemp(prefix="evconc-")
    bad_rounds = []
    tot_rows = tot_dup = tot_pairbad = tot_badjson = 0
    t0 = time.time()
    for r in range(1, a.rounds + 1):
        path = _new_path(workdir, r)
        errs, stuck = run_round(path, a.threads, a.traces)
        res = analyze(path, a.threads, a.traces)
        ok = (not errs and not stuck and res["missing"] is None
              and res["bad_json"] == 0 and res["seq_unique"]
              and not res["pair_bad"] and res["pair_ok"] == res["expect_traces"]
              and res["rows"] == res["expect_rows"])
        tot_rows += res["rows"]
        tot_dup += res["seq_dup"]
        tot_pairbad += len(res["pair_bad"])
        tot_badjson += res["bad_json"]
        print("R%03d rows=%d/%d seq_dup=%d seq_unique=%s traces=%d pair_ok=%d/%d "
              "pair_bad=%d bad_json=%d err=%d stuck=%d  %s"
              % (r, res["rows"], res["expect_rows"], res["seq_dup"], res["seq_unique"],
                 res["traces"], res["pair_ok"], res["expect_traces"],
                 len(res["pair_bad"]), res["bad_json"], len(errs), len(stuck),
                 "OK" if ok else "FAIL"))
        if not ok:
            bad_rounds.append(r)
            if res["pair_bad"]:
                print("       pair_bad_raw=%s"
                      % json.dumps(res["pair_bad"][:3], ensure_ascii=False))
            if res.get("bad_raw"):
                print("       bad_json_raw=%s" % json.dumps(res["bad_raw"], ensure_ascii=False))
            for e in errs[:3]:
                print("       " + e.replace("\n", "\n       "))
            if stuck:
                print("       stuck_threads=%s" % stuck)
        sys.stdout.flush()
    dt = time.time() - t0
    print("SUMMARY rounds=%d threads=%d traces=%d rows_total=%d seq_dup_total=%d "
          "pair_bad_total=%d bad_json_total=%d bad_rounds=%s elapsed=%.1fs %s"
          % (a.rounds, a.threads, a.traces, tot_rows, tot_dup, tot_pairbad,
             tot_badjson, bad_rounds or "-", dt, "GREEN" if not bad_rounds else "RED"))
    print("workdir=%s%s" % (workdir, "" if a.keep else "  (--keep 可保留)"))
    return 0 if not bad_rounds else 1


if __name__ == "__main__":
    sys.exit(main())
