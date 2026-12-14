# -*- coding: utf-8 -*-
"""_测试_指标_20261205.py —— 反射服务 /metrics 指标端点自检。

只锁不变量，不锁实现细节：
  ① 分位算法对拍（nearest-rank，含窗口容量与浮点边界）
  ② 动词标签齐全（脊髓统.py 的 _VERBS_QUICK，与 指标.VERBS 及端点输出三方一致；个数不写死）
  ③ psutil TTL 缓存生效（TTL 内不重复采样；并发下也只采样一次）
  ④ 口径文档字段名与端点输出逐项对上（缺一失败）
  ⑤ 鉴权：无 token 401、带 token 200、无 Access-Control-Allow-Origin
  ⑥ /health 与 /metrics 的 uptime/queue 同源（uptime 差 ≤1s、queue 相等）
  ⑦ 连续 100 次 /metrics 客户端 p95 ≤ 30ms（spec ⑤；不要求 <10ms，空服务器基线只打印不判定）
  ⑧ 视觉栈：inproc 时 worker_up/rss 必须为 0；SPINE_VISION_WORKER_PID 指活进程时如实转 worker
  ⑨ 动词失败记账：不存在窗口的 see 两次 → calls/failures 各 +2、回执 failed/resolve_window

用法：
    python _测试_指标_20261205.py            # 全部
    python _测试_指标_20261205.py quantile   # 单跑某一项
需要活服务（8811）的用例在没有服务时会明确 FAIL 并说明——不静默跳过。
"""
import argparse
import http.client
import importlib.util
import json
import math
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
HOST, PORT = "127.0.0.1", 8811
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")
DOC_FILE = os.path.join(ROOT, "交接", "脊髓-指标口径.md")
VERB_SRC = os.path.join(HERE, "脊髓统.py")
METRICS_SRC = os.path.join(HERE, "指标.py")

# spec 要求至少覆盖的 12 个指标（名字冻结）
REQUIRED = [
    "spine_core_rss_bytes", "spine_core_threads", "spine_core_handles",
    "spine_uptime_seconds", "spine_queue_depth", "spine_tasks_active",
    "spine_request_duration_seconds",
    "spine_verb_calls_total", "spine_verb_failures_total",
    "spine_vision_mode", "spine_vision_worker_up", "spine_vision_worker_rss_bytes",
]

_RESULT = {"pass": 0, "fail": 0, "skip": 0, "skips": []}


def ok(name, msg=""):
    _RESULT["pass"] += 1
    print("[PASS] %s%s" % (name, (" ｜ " + msg) if msg else ""))


def bad(name, msg):
    _RESULT["fail"] += 1
    print("[FAIL] %s ｜ %s" % (name, msg))


def skip(name, msg):
    _RESULT["skip"] += 1
    _RESULT["skips"].append("%s（%s）" % (name, msg))
    print("[SKIP] %s ｜ %s" % (name, msg))


def load_metrics():
    spec = importlib.util.spec_from_file_location("spine_metrics_selftest", METRICS_SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read_token():
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            t = f.read().strip()
        return t.splitlines()[0].strip() if t else ""
    except Exception:
        return ""


def http_get(path, with_token=True, timeout=15):
    headers = {}
    if with_token:
        tk = read_token()
        if tk:
            headers["X-Spine-Token"] = tk
    c = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    t0 = time.perf_counter()
    try:
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        body = r.read()
        dt = time.perf_counter() - t0
        hd = dict((k.lower(), v) for k, v in r.getheaders())
        return r.status, hd, body, dt
    finally:
        c.close()


def http_post(path, obj, timeout=15):
    """POST JSON；与 http_get 一样每次新建连接（服务和现有调用方都是 HTTP/1.0 口径）。"""
    headers = {"Content-Type": "application/json"}
    tk = read_token()
    if tk:
        headers["X-Spine-Token"] = tk
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    c = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        c.request("POST", path, body=data, headers=headers)
        r = c.getresponse()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
    finally:
        c.close()


def health():
    try:
        st, hd, body, _ = http_get("/health")
        return json.loads(body.decode("utf-8", "replace"))
    except Exception as e:
        return {"_error": repr(e)}


def parse_metrics(text):
    """name -> [(raw_line, value)]；重名样本（histogram 的 _bucket）保留多条。"""
    fams = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = line.split("{", 1)[0].split(" ", 1)[0]
        try:
            v = float(line.rsplit(" ", 1)[-1])
        except ValueError:
            continue
        fams.setdefault(name, []).append((line, v))
    return fams


def fam_base(n):
    for suf in ("_bucket", "_sum", "_count"):
        if n.endswith(suf):
            return n[:-len(suf)]
    return n


def ref_q(vals, q):
    s = sorted(vals)
    n = len(s)
    if not n:
        return None
    k = int(math.ceil(q * n - 1e-9))
    return s[max(1, min(n, k)) - 1]


# ---------------- ① 分位算法 ----------------
def t_quantile(m):
    name = "① 分位算法对拍"
    try:
        w = m.QuantileWindow(256)
        if w.quantile(0.5) is not None or w.count() != 0:
            bad(name, "空窗口应返回 None/count=0，实际 %r/%d" % (w.quantile(0.5), w.count()))
            return
        for i in range(1, 101):
            w.add(i / 1000.0)
        got = (w.quantile(0.50), w.quantile(0.95))
        if got != (0.05, 0.095) or w.count() != 100:
            bad(name, "1..100 样本 p50/p95 期望 0.05/0.095，实际 %r" % (got,))
            return
        # 再加 200 个：窗口只留最近 256 个（45..300），nearest-rank 第 128/244 个 = 172/288
        for i in range(101, 301):
            w.add(i / 1000.0)
        got2 = (w.quantile(0.50), w.quantile(0.95))
        if w.count() != 256 or got2 != (0.172, 0.288):
            bad(name, "容量 256 窗口期望 count=256 p50=0.172 p95=0.288，实际 count=%d %r" % (w.count(), got2))
            return
        # 浮点边界：0.95*200 不能因 190.00000000000003 多进一位
        w2 = m.QuantileWindow(200)
        for i in range(1, 201):
            w2.add(float(i))
        if w2.quantile(0.95) != 190.0:
            bad(name, "0.95*200 浮点边界期望 190，实际 %r" % (w2.quantile(0.95),))
            return
        # 独立参考 + numpy 对拍（有就用）
        vals = [i / 1000.0 for i in range(45, 301)]
        if ref_q(vals, 0.95) != got2[1] or ref_q(vals, 0.50) != got2[0]:
            bad(name, "与独立 nearest-rank 参考不一致：%r vs %r" % ((ref_q(vals, .5), ref_q(vals, .95)), got2))
            return
        note = "nearest-rank 对拍一致"
        try:
            import numpy as np
            arr = np.asarray(vals, dtype=float)
            n50 = float(np.percentile(arr, 50, method="inverted_cdf"))
            n95 = float(np.percentile(arr, 95, method="inverted_cdf"))
            if abs(n50 - got2[0]) > 1e-12 or abs(n95 - got2[1]) > 1e-12:
                bad(name, "numpy inverted_cdf 不一致：%r vs %r" % ((n50, n95), got2))
                return
            note += "；numpy inverted_cdf 一致"
        except ImportError:
            note += "；numpy 缺失，跳过第三方对拍"
        # histogram 结构一致性：bucket 非降、+Inf=count、sum≈各次观察和
        h = m.Histogram((0.1, 1.0))
        for x in (0.05, 0.5, 2.0):
            h.observe(x)
        c, s, n = h.snapshot()
        if c != [1, 2] or n != 3 or abs(s - 2.55) > 1e-9:
            bad(name, "histogram 结构不一致 counts=%r sum=%r count=%r" % (c, s, n))
            return
        if list(m._BUCKETS) != sorted(m._BUCKETS) or list(m._HTTP_BUCKETS) != sorted(m._HTTP_BUCKETS):
            bad(name, "histogram 桶边界不是升序")
            return
        ok(name, note)
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ② 动词标签 ----------------
def _src_verbs():
    """quick 动词清单：唯一读取器是 动词来源.py（2026-12-14 债 ability-verb-source-orphan-reader）。

    2026-12-14 之前：本文件自己 ast 解析 `_VERB_TABLE` 字面量取 quick=True（能力表那份也各写一遍）。
    现在统一走 `动词来源.verbs_quick()`——带 mtime 缓存与形态自检，表写法改了也不用改这里。
    """
    import os as _os
    import sys as _sys
    _d = _os.path.dirname(_os.path.abspath(__file__))
    if _d not in _sys.path:
        _sys.path.insert(0, _d)
    import 动词来源 as _VS
    return list(_VS.verbs_quick())


def t_labels(m, live_fams):
    name = "② 动词标签齐全"
    try:
        src_verbs = _src_verbs()
        # 2026-12-07：动词数不再写死。原来硬编码 40，新增 `task` 子命令后这条立刻变红，
        # 而它要验的是「源清单 / 指标.VERBS / 端点输出三方一致」，不是某个具体数字。
        if not src_verbs:
            bad(name, "脊髓统.py 的 _VERBS_QUICK 解析出 0 个（解析失败或清单为空）")
            return
        if list(m.VERBS) != src_verbs:
            miss = [v for v in src_verbs if v not in m.VERBS]
            extra = [v for v in m.VERBS if v not in src_verbs]
            bad(name, "指标.VERBS 与源清单不一致 缺=%r 多=%r" % (miss, extra))
            return
        fams = live_fams
        if fams is None:
            fams = parse_metrics(m.render({"uptime_s": 0, "queue": 0}))
        for counter in ("spine_verb_calls_total", "spine_verb_failures_total"):
            rows = fams.get(counter) or []
            labels = re.findall(r'verb="([^"]*)"', " ".join(r[0] for r in rows))
            missing = [v for v in src_verbs if v not in labels]
            if missing:
                bad(name, "%s 缺标签 %r（实际 %d 个）" % (counter, missing, len(labels)))
                return
        ok(name, "源清单/指标/端点三方一致，各 %d 个标签" % len(src_verbs))
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ③ psutil TTL ----------------
def t_ttl(m):
    name = "③ psutil TTL 缓存"
    try:
        base = m.psutil_calls()
        a = m.proc_sample()
        m.proc_sample()
        m.proc_sample(0.5)
        c1 = m.psutil_calls()
        if c1 != base + 1:
            bad(name, "TTL 内 3 次调用应只采样 1 次，实际 %d 次" % (c1 - base))
            return
        if a.get("ok") != 1 or a.get("rss_bytes", 0) <= 0 or a.get("threads", 0) <= 0:
            bad(name, "采样值不合理：%r" % (a,))
            return
        time.sleep(0.6)
        m.proc_sample()
        c2 = m.psutil_calls()
        if c2 != c1 + 1:
            bad(name, "TTL 过期后应重新采样，实际未增加（%d→%d）" % (c1, c2))
            return
        # 并发：8 线程同一 TTL 内只应采样 1 次
        time.sleep(0.6)
        base3 = m.psutil_calls()
        errs = []

        def worker():
            try:
                m.proc_sample(0.5)
            except Exception as e:
                errs.append(e)

        ts = [threading.Thread(target=worker) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        c3 = m.psutil_calls()
        if errs:
            bad(name, "并发采样抛异常：%r" % (errs[:2],))
            return
        if c3 != base3 + 1:
            bad(name, "8 线程并发 TTL 内采样次数应=1，实际 %d" % (c3 - base3))
            return
        ok(name, "TTL 内 1 次、过期重采、8 线程并发仍 1 次")
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ④ 口径文档对账 ----------------
def _doc_names():
    with open(DOC_FILE, "r", encoding="utf-8") as f:
        txt = f.read()
    a = txt.find("<!-- 对账:start -->")
    b = txt.find("<!-- 对账:end -->")
    if a < 0 or b < 0:
        raise RuntimeError("口径文档缺 <!-- 对账:start/end --> 标记")
    block = txt[a:b]
    return set(re.findall(r"`(spine_[a-z0-9_]+)`", block))


def t_doc(m, live_text):
    name = "④ 口径文档字段对账"
    try:
        doc = _doc_names()
        if len(doc) < 12:
            bad(name, "对账块只解析出 %d 个字段名" % len(doc))
            return
        texts = [("本地 render", m.render({"uptime_s": 0, "queue": 0}))]
        if live_text:
            texts.append(("活端点 /metrics", live_text))
        for where, txt in texts:
            fams = parse_metrics(txt)
            base = set(fam_base(n) for n in fams)
            missing = sorted(doc - base)
            extra = sorted(base - doc)
            if missing or extra:
                bad(name, "%s 对账不一致 文档有端点无=%r 端点有文档无=%r" % (where, missing, extra))
                return
        live = parse_metrics(live_text) if live_text else None
        if live is not None:
            live_base = set(fam_base(n) for n in live)
            miss_req = [n for n in REQUIRED if n not in live_base]
            if miss_req:
                bad(name, "活端点缺 spec 必列指标 %r" % (miss_req,))
                return
        base_live = set(fam_base(n) for n in parse_metrics(texts[-1][1]))
        ok(name, "文档 %d 个字段名与端点 %d 个指标家族逐项对齐" % (len(doc), len(base_live)))
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ⑤ 鉴权与 CORS ----------------
def t_auth():
    name = "⑤ 鉴权/CORS"
    try:
        h = health()
        if h.get("_error"):
            bad(name, "服务不可达：%s" % h["_error"])
            return
        st0, hd0, _, _ = http_get("/health", with_token=False)
        if st0 != 200:
            bad(name, "/health 免 token 应 200，实际 %d" % st0)
            return
        if "access-control-allow-origin" in hd0:
            bad(name, "/health 带了 Access-Control-Allow-Origin")
            return
        if h.get("auth") != "on":
            skip(name, "服务 auth=%r，401 用例不适用" % h.get("auth"))
            return
        st1, hd1, body1, _ = http_get("/metrics", with_token=False)
        if st1 != 401:
            bad(name, "/metrics 无 token 应 401，实际 %d" % st1)
            return
        if "access-control-allow-origin" in hd1:
            bad(name, "/metrics 401 响应带了 Access-Control-Allow-Origin")
            return
        st2, hd2, body2, _ = http_get("/metrics", with_token=True)
        if st2 != 200:
            bad(name, "/metrics 带 token 应 200，实际 %d" % st2)
            return
        if "access-control-allow-origin" in hd2:
            bad(name, "/metrics 200 响应带了 Access-Control-Allow-Origin")
            return
        ct = hd2.get("content-type", "")
        if not ct.startswith("text/plain"):
            bad(name, "Content-Type 期望 text/plain，实际 %r" % ct)
            return
        if b"spine_core_rss_bytes" not in body2:
            bad(name, "/metrics 响应体缺指标")
            return
        ok(name, "无 token 401 / 带 token 200 / 无 ACAO / %s" % ct)
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ⑥ 同源 ----------------
def t_same_source():
    name = "⑥ /health 与 /metrics 同源"
    try:
        st, _, hb, _ = http_get("/health", with_token=False)
        if st != 200:
            bad(name, "/health 不可用：%d" % st)
            return
        h = json.loads(hb.decode("utf-8", "replace"))
        st2, _, mb, _ = http_get("/metrics", with_token=True)
        if st2 != 200:
            bad(name, "/metrics 不可用：%d" % st2)
            return
        f = parse_metrics(mb.decode("utf-8", "replace"))
        up_m = f["spine_uptime_seconds"][0][1]
        q_m = f["spine_queue_depth"][0][1]
        kept = f["spine_tasks_kept_total"][0][1]
        du = abs(float(h.get("uptime_s") or 0) - up_m)
        if du > 1:
            bad(name, "uptime 差 %.2fs > 1s（health=%r metrics=%r）" % (du, h.get("uptime_s"), up_m))
            return
        if int(h.get("queue") or 0) != int(q_m):
            bad(name, "queue 不等：health=%r metrics=%r" % (h.get("queue"), q_m))
            return
        # 2026-12-14（tst-metrics-doc-and-health-red）：原来拿 health.tasks（= 在飞 job 数 jobs_running）
        # 去比 metrics.spine_tasks_kept_total（= /task 旧任务表**保留**数），两个本来就不是一个口径，
        # 这条永远红。同源要同口径地比：
        #   health.tasks_legacy ↔ metrics.spine_tasks_kept_total（都是 tasks_total）
        #   health.tasks        ↔ health.jobs.list 长度（都是 jobs_running，/health 自证）
        legacy = int(h.get("tasks_legacy") if h.get("tasks_legacy") is not None else -1)
        if legacy != int(kept):
            bad(name, "tasks_legacy 不等：health=%r metrics.spine_tasks_kept_total=%r" % (h.get("tasks_legacy"), kept))
            return
        running = int(h.get("tasks") or 0)
        n_list = len((h.get("jobs") or {}).get("list") or [])
        if running != n_list:
            bad(name, "health.tasks 与 jobs.list 不一致：tasks=%r list=%d" % (running, n_list))
            return
        ok(name, "uptime 差 %.1fs、queue=%d、tasks_legacy=%d 一致；在飞 %d" % (du, int(q_m), legacy, running))
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ⑦ /metrics 自身延迟 ----------------
_BASELINE_SRV = r'''
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = b"x" * 8000
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
    def log_message(self, *a):
        pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def _baseline_p95(port=8831, n=120):
    """空 handler 的最小 ThreadingHTTPServer 基线：只用于诊断打印（每连接建线程/握手成本），
    不参与 PASS/FAIL——spec ⑤ 的判据是 /metrics 客户端 p95 ≤30ms，门槛是多少就按多少判。"""
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", _BASELINE_SRV, str(port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.8)
        xs = []
        for _ in range(n):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            t0 = time.perf_counter()
            c.request("GET", "/x")
            c.getresponse().read()
            xs.append(time.perf_counter() - t0)
            c.close()
        return ref_q(xs, 0.95)
    finally:
        p.terminate()
        try:
            p.wait(timeout=5)
        except Exception:
            p.kill()


LATENCY_P95_LIMIT_S = 0.030   # spec ⑤ 唯一判据：客户端 p95 ≤30ms（spec 明确「不要求 <10ms」）


def t_latency():
    name = "⑦ /metrics 100 次 p95"
    try:
        st0, _, _, _ = http_get("/health", with_token=False)
        if st0 != 200:
            bad(name, "服务不可达：%d" % st0)
            return
        samples = []
        body = b""
        for _ in range(100):
            st, hd, body, dt = http_get("/metrics", with_token=True)
            if st != 200:
                bad(name, "第 %d 次 /metrics 返回 %d" % (len(samples) + 1, st))
                return
            samples.append(dt)
        f = parse_metrics(body.decode("utf-8", "replace"))
        srv_p50 = f["spine_http_request_duration_seconds_p50"][0][1]
        srv_p95 = f["spine_http_request_duration_seconds_p95"][0][1]
        cli_p95 = ref_q(samples, 0.95)
        # 服务端 p50 只做粗检：同一个 256 窗口里混着压测/前几次测试的样本，会被历史流量污染，
        # 不能当端点成本判据；端点自身成本看本地 render 基准（0.05ms 级）。
        if srv_p50 >= 0.050:
            bad(name, "服务端 handler p50=%.2fms ≥50ms，端点明显异常" % (srv_p50 * 1000))
            return
        # 空服务器基线只打印给人看（区分「端点慢」和「这台 Windows 每连接开销大」），
        # 不参与判定：判据是 30ms 的实测，过了就是过了，没过就是没过。
        base = _baseline_p95()
        if cli_p95 <= LATENCY_P95_LIMIT_S:
            ok(name, "客户端 p95=%.2fms ≤ %.0fms（spec ⑤）；服务端 handler p95=%.2fms；"
                     "空服务器基线 p95=%.2fms（仅诊断，不参与判定）" % (
                         cli_p95 * 1000, LATENCY_P95_LIMIT_S * 1000,
                         srv_p95 * 1000, base * 1000))
        else:
            bad(name, "超 spec ⑤ 门限：客户端 p95=%.2fms > %.0fms；服务端 handler p95=%.2fms；"
                      "空服务器基线 p95=%.2fms（仅诊断）" % (
                          cli_p95 * 1000, LATENCY_P95_LIMIT_S * 1000,
                          srv_p95 * 1000, base * 1000))
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ⑧ 视觉栈 ----------------
def t_vision(m, live_fams):
    name = "⑧ 视觉栈不变量"
    try:
        h = health()
        if h.get("_error"):
            bad(name, "服务不可达：%s" % h["_error"])
            return
        mode_in = mode_worker = None
        if live_fams:
            for line, v in live_fams.get("spine_vision_mode", []):
                if 'mode="inproc"' in line:
                    mode_in = v
                elif 'mode="worker"' in line:
                    mode_worker = v
            up = live_fams["spine_vision_worker_up"][0][1]
            rss = live_fams["spine_vision_worker_rss_bytes"][0][1]
        else:
            txt = m.render({"uptime_s": 0, "queue": 0})
            fs = parse_metrics(txt)
            up = fs["spine_vision_worker_up"][0][1]
            rss = fs["spine_vision_worker_rss_bytes"][0][1]
            for line, v in fs["spine_vision_mode"]:
                if 'mode="inproc"' in line:
                    mode_in = v
                elif 'mode="worker"' in line:
                    mode_worker = v
        dev = str((h.get("vision_prewarm") or {}).get("dev") or "")
        if mode_in is None or mode_worker is None:
            bad(name, "spine_vision_mode 缺 inproc/worker 序列")
            return
        if mode_in + mode_worker != 1:
            bad(name, "vision_mode 必须恰好一条为 1，实际 inproc=%r worker=%r" % (mode_in, mode_worker))
            return
        if mode_in == 1:
            if up != 0 or rss != 0:
                bad(name, "inproc 形态下 worker_up/rss 应为 0/0，实际 %r/%r" % (up, rss))
                return
            if dev and dev != "cuda":
                bad(name, "health.vision_prewarm.dev=%r 与 inproc 不符" % dev)
                return
        # 本地模块：env 指活进程时如实转 worker（不碰活服务的环境）
        if not os.environ.get("SPINE_VISION_WORKER_PID"):
            os.environ["SPINE_VISION_WORKER_PID"] = str(os.getpid())
            try:
                v = m.vision_state()
            finally:
                del os.environ["SPINE_VISION_WORKER_PID"]
            if v.get("mode") != "worker" or v.get("up") != 1 or v.get("rss_bytes", 0) <= 0:
                bad(name, "SPINE_VISION_WORKER_PID 指向活进程时未如实报 worker：%r" % (v,))
                return
        ok(name, "当前 inproc=1/worker=0，worker_up=0 rss=0；env 指活进程可如实转 worker")
    except Exception as e:
        bad(name, "异常：%r" % (e,))


# ---------------- ⑨ 动词失败记账 ----------------
MISSING_WINDOW = "__selftest_no_such_window_20261205__"


def _verb_counter(fams, name):
    out = {}
    for line, v in fams.get(name) or []:
        m = re.search(r'verb="([^"]*)"', line)
        if m:
            out[m.group(1)] = v
    return out


def t_verbs():
    """用「指向不存在窗口的 see」造两次闸口失败：不点任何窗口，只让 _task_run 走 resolve_window 失败路径。"""
    name = "⑨ 动词失败记账"
    try:
        h = health()
        if h.get("_error"):
            bad(name, "服务不可达：%s" % h["_error"])
            return
        if h.get("auth") != "on":
            skip(name, "服务 auth=%r，/task 用例不适用" % h.get("auth"))
            return

        def snap():
            st, _, body, _ = http_get("/metrics", with_token=True)
            if st != 200:
                raise RuntimeError("/metrics 返回 %d" % st)
            f = parse_metrics(body.decode("utf-8", "replace"))
            return (_verb_counter(f, "spine_verb_calls_total"),
                    _verb_counter(f, "spine_verb_failures_total"))

        c0, f0 = snap()
        tids = []
        for _ in range(2):
            st, _, b = http_post("/task", {"verb": "see", "window": MISSING_WINDOW, "args": []})
            if st != 200:
                bad(name, "提交 /task 返回 %d：%r" % (st, b[:200]))
                return
            tids.append(json.loads(b.decode("utf-8", "replace"))["task_id"])
        finals = []
        for tid in tids:
            rec = None
            deadline = time.time() + 10
            while time.time() < deadline:
                st, _, b, _ = http_get("/task/" + tid)
                j = json.loads(b.decode("utf-8", "replace"))
                if j.get("status") in ("done", "failed"):
                    rec = j
                    break
                time.sleep(0.05)
            if rec is None:
                bad(name, "任务 %s 10s 内未到终态" % tid)
                return
            finals.append(rec)
        c1, f1 = snap()
        dc = int(c1.get("see", 0)) - int(c0.get("see", 0))
        df = int(f1.get("see", 0)) - int(f0.get("see", 0))
        if dc != 2 or df != 2:
            bad(name, "两次失败 see 后 calls Δ=%d failures Δ=%d（期望 2/2）" % (dc, df))
            return
        other = [k for k in f1 if k != "see" and int(f1[k]) != int(f0.get(k, 0))]
        if other:
            bad(name, "非 see 动词失败数被带动：%r" % (other,))
            return
        for rec in finals:
            res = rec.get("result") or {}
            if (rec.get("status") != "failed" or res.get("stage") != "resolve_window"
                    or res.get("rc") != 4 or res.get("ok") is not False):
                bad(name, "失败回执不符：status=%r stage=%r rc=%r ok=%r" % (
                    rec.get("status"), res.get("stage"), res.get("rc"), res.get("ok")))
                return
        ok(name, "see×2 指向不存在窗口 → calls Δ=2 failures Δ=2，回执 failed/rc=4/stage=resolve_window")
    except Exception as e:
        bad(name, "异常：%r" % (e,))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", nargs="?", default="all",
                    choices=["all", "quantile", "labels", "ttl", "doc", "auth", "same", "latency", "vision", "verbs"])
    a = ap.parse_args()

    print("指标自检 %s -> %s:%d" % (time.strftime("%Y-%m-%d %H:%M:%S"), HOST, PORT))
    m = load_metrics()

    live_text = None
    live_fams = None
    try:
        st, _, body, _ = http_get("/metrics", with_token=True)
        if st == 200:
            live_text = body.decode("utf-8", "replace")
            live_fams = parse_metrics(live_text)
        else:
            print("[WARN] /metrics 返回 %d，活端点用例将失败" % st)
    except Exception as e:
        print("[WARN] 服务不可达（%s），活端点用例将失败" % e)

    run = {
        "quantile": lambda: t_quantile(m),
        "labels": lambda: t_labels(m, live_fams),
        "ttl": lambda: t_ttl(m),
        "doc": lambda: t_doc(m, live_text),
        "auth": t_auth,
        "same": t_same_source,
        "latency": t_latency,
        "vision": lambda: t_vision(m, live_fams),
        "verbs": t_verbs,
    }
    order = list(run) if a.case == "all" else [a.case]
    for k in order:
        run[k]()

    total = _RESULT["pass"] + _RESULT["fail"]
    print("-" * 60)
    print("结果：PASS=%d FAIL=%d SKIP=%d" % (_RESULT["pass"], _RESULT["fail"], _RESULT["skip"]))
    # 末行机器可读结果：回归.py::parse_json 只认「pass/total」JSON 或「N/M PASS」，
    # 人类可读行照留，这一行必须最后打印（parse_json 从匹配行一直解析到文件尾）。
    # 2026-12-09（节点 854e874d fix-2）：以前 total 把 SKIP 也算进去、又只给 pass/skip 两个
    # 计数，回归那边按「pass != total 即红」判，于是 0 条失败的运行也常年挂在 FAIL（7/9），
    # 真正的失败被这个形状差掩盖。现在 total 只数「通过+失败」，另报 fail/skips 明细；
    # 判定不放松：fail>0 仍旧红、rc 仍按 fail 给。
    print(json.dumps({"pass": _RESULT["pass"], "fail": _RESULT["fail"], "total": total,
                      "skip": _RESULT["skip"], "skips": _RESULT.get("skips") or []},
                     ensure_ascii=False))
    return 0 if _RESULT["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
