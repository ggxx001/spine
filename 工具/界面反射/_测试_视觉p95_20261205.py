# -*- coding: utf-8 -*-
"""_测试_视觉p95_20261205.py —— 视觉定位 p95 基线/对照脚本（空跑自报 skip，由 回归.py 的字符串 skip 分支记 SKIP）。

为什么：视觉栈拆进程前后要比「同一档、同一窗口、同一参数」的定位延迟（spec 第 5 条：同档 p95 ≤ 基线 +20%）。
本脚本只做一件事：对同一个 window_title 连打 N 次 locate，输出每次耗时、p50、p95、总耗时与失败明细。

两种模式（同一份参数）：
  --url http://127.0.0.1:8811   打活的服务 POST /vision（拆分前 = inproc 服务，拆分后 = 核心转 worker）
  --inproc --dev cuda|cpu       本进程直接 import 视觉定位 调 locate（用于拿「服务拿不到环境变量」的 CPU 档基线）

用法：
  python _测试_视觉p95_20261205.py --url http://127.0.0.1:8811 --n 20 --window "DeepSeek Harness" --label gpu-inproc
  python _测试_视觉p95_20261205.py --inproc --dev cpu  --n 20 --window "DeepSeek Harness" --label cpu-inproc
  python _测试_视觉p95_20261205.py --url http://127.0.0.1:8812 --token-file spine-token.txt --label gpu-worker

stdout 最后一行是 JSON 汇总；每次调用的明细同时打到 stderr（重定向到文件即为原始证据）。
退出码：0 = 跑完（不论命不命中）；2 = 参数/连接错误。
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def _pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    k = int(math.ceil(q * len(s) - 1e-9))
    k = max(1, min(len(s), k))
    return s[k - 1]


def _read_token(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def get_text(url, path, token, timeout=10.0):
    req = urllib.request.Request(url.rstrip("/") + path)
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def snap(url, token, core_url=""):
    """2026-12-05 C6：把跑完这一刻的 peak / dev / pid / private 原样存进 JSON 并落到 --out。

    为什么要存原始快照：报告里的 2968.4 / 2157.4MB 找不到出处、复算不了。快照连同时间戳落盘，
    下一个人不用信叙述，直接读数字。
    """
    out = {"url": url, "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    try:
        import psutil
        out["host_cpu_pct"] = psutil.cpu_percent(interval=0.3)
        out["host_mem_pct"] = psutil.virtual_memory().percent
    except Exception:
        pass
    try:
        h = json.loads(get_text(url, "/health", token))
        out.update({"ok": h.get("ok"), "ready": h.get("ready"), "pid": h.get("pid"),
                    "dev": h.get("dev"), "private": h.get("private"), "rss": h.get("rss"),
                    "peak": h.get("peak"), "warmup_ms": h.get("warmup_ms"),
                    "idle_deadline_s": h.get("idle_deadline_s"), "calls": h.get("calls")})
    except Exception as e:
        out["health_err"] = repr(e)[:160]
    core_url = core_url or url
    try:
        txt = get_text(core_url, "/metrics", token)
        keep = {}
        for ln in txt.splitlines():
            if ln.startswith("#") or " " not in ln:
                continue
            k, v = ln.rsplit(" ", 1)
            if k in ("spine_vision_worker_peak_bytes", "spine_vision_worker_rss_bytes",
                     "spine_vision_worker_up", "spine_core_private_bytes",
                     "spine_core_rss_bytes", "spine_vision_worker_restarts_total") or \
                    k.startswith("spine_vision_dev{") or k.startswith("spine_vision_mode{"):
                keep[k] = v
        out["metrics"] = keep
        # peak 优先取「被测 worker 自己 /health 的 peak」（直连 worker 时才是这一个进程的数）；
        # 核心 /metrics 的 spine_vision_worker_peak_bytes 只反映核心当前那个 worker，测独立 worker 时会错。
        out["peak_bytes"] = out.get("peak") or int(keep.get("spine_vision_worker_peak_bytes") or 0) or None
        for k, v in keep.items():
            if k.startswith("spine_vision_dev{"):
                out["metrics_dev"] = k.split('tier="')[1].split('"')[0]
    except Exception as e:
        out["metrics_err"] = repr(e)[:160]
    return out


def call_url(url, body, token, timeout=180.0):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + "/vision", data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), int((time.time() - t0) * 1000), None
    except Exception as e:
        return None, int((time.time() - t0) * 1000), repr(e)[:200]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="")
    ap.add_argument("--core-url", default="", help="核心 /metrics 地址，用来把 core_private_bytes 一起拍进 JSON")
    ap.add_argument("--inproc", action="store_true")
    ap.add_argument("--dev", default="", help="inproc 模式下的档位 cuda/cpu")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--text", default="新会话")
    ap.add_argument("--window", default="DeepSeek Harness")
    ap.add_argument("--budget-ms", type=int, default=2500)
    ap.add_argument("--token-file", default=os.path.join(HERE, "spine-token.txt"))
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--gap-ms", type=int, default=0, help="两次调用之间歇多久")
    a = ap.parse_args()

    if not a.url and not a.inproc:
        print(json.dumps({"pass": 1, "total": 1, "skip": "基准脚本：不给 --url / --inproc 就什么都不做"},
                         ensure_ascii=False))
        return 0

    rows = []
    label = a.label or ("inproc-" + (a.dev or "auto") if a.inproc else a.url)
    sys.stderr.write("[p95] label=%s n=%d window=%r text=%r\n" % (label, a.n, a.window, a.text))

    if a.inproc:
        dev = (a.dev or "").strip().lower()
        if dev in ("cuda", "cpu"):
            os.environ["SPINE_VISION_DEV"] = dev
        if dev == "cpu":
            # 基线兜底：本次改动前 视觉定位.py 把设备写死成「有 CUDA 就用 CUDA」，
            # 这里把 torch 的可用性冻结成 False，让同一份代码走 CPU 档（不改工程文件）。
            import torch
            torch.cuda.is_available = lambda: False
        sys.path.insert(0, HERE)
        import 视觉定位 as V
        wu = V.warmup(do_yolo=True)
        sys.stderr.write("[p95] warmup=%s\n" % json.dumps(wu, ensure_ascii=False))
        for i in range(a.n):
            t0 = time.time()
            r = V.locate(a.text, window_title=a.window or None, budget_ms=a.budget_ms)
            ms = int((time.time() - t0) * 1000)
            rows.append({"i": i, "wall_ms": ms, "locate_ms": r.get("ms"), "ok": bool(r.get("ok")),
                         "n_match": len(r.get("matches") or []), "stages": r.get("stages"),
                         "err": r.get("err")})
            sys.stderr.write("[p95] #%02d wall=%d ms locate=%s ok=%s matches=%d stages=%s err=%s\n" % (
                i, ms, r.get("ms"), r.get("ok"), len(r.get("matches") or []),
                json.dumps(r.get("stages") or {}, ensure_ascii=False), r.get("err")))
            if a.gap_ms:
                time.sleep(a.gap_ms / 1000.0)
    else:
        token = _read_token(a.token_file)
        if not token:
            sys.stderr.write("[p95] 读不到 token（%s）——worker 的 /vision 要鉴权\n" % a.token_file)
        for i in range(a.n):
            body = {"text": a.text, "window_title": a.window, "budget_ms": a.budget_ms}
            r, ms, err = call_url(a.url, body, token)
            rows.append({"i": i, "wall_ms": ms, "locate_ms": (r or {}).get("locate_ms"),
                         "ok": bool((r or {}).get("ok")), "n_match": len(((r or {}).get("matches") or [])),
                         "via": (r or {}).get("via"), "vision": (r or {}).get("vision"),
                         "stages": (r or {}).get("stages"), "err": err or (r or {}).get("err")})
            sys.stderr.write("[p95] #%02d wall=%d ms ok=%s via=%s matches=%d err=%s\n" % (
                i, ms, (r or {}).get("ok"), (r or {}).get("via"), len(((r or {}).get("matches") or [])),
                err or (r or {}).get("err")))
            if a.gap_ms:
                time.sleep(a.gap_ms / 1000.0)

    walls = [x["wall_ms"] for x in rows]
    oks = sum(1 for x in rows if x["ok"])
    token = _read_token(a.token_file) if not a.inproc else ""
    sm = snap(a.url, token, a.core_url) if a.url else {"note": "inproc 模式：模型在本进程，没有 /metrics 可拍"}
    out = {
        "snap": sm,
        "peak_bytes": sm.get("peak_bytes"),
        "dev": sm.get("dev") or sm.get("metrics_dev"),
        "worker_pid": sm.get("pid"),
        "core_private_bytes": (sm.get("metrics") or {}).get("spine_core_private_bytes"),
        "label": label,
        "n": len(rows),
        "hit": oks,
        "p50_ms": _pct(walls, 0.50),
        "p95_ms": _pct(walls, 0.95),
        "min_ms": min(walls) if walls else None,
        "max_ms": max(walls) if walls else None,
        "total_ms": sum(walls),
        "errs": [x for x in rows if not x["ok"]],
        "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }
    if a.out:
        try:
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump({"summary": out, "rows": rows}, f, ensure_ascii=False, indent=2)
            sys.stderr.write("[p95] written %s\n" % a.out)
        except Exception as e:
            sys.stderr.write("[p95] 写 %s 失败：%r\n" % (a.out, e))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
