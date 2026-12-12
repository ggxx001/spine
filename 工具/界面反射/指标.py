# -*- coding: utf-8 -*-
"""指标.py —— 反射服务（8811）的可观测指标注册表：只报事实，不做健康/不健康判断。

被 `反射服务.py` 以模块方式导入，/metrics 输出 Prometheus 文本格式（version=0.0.4）。
口径文档：交接\\脊髓-指标口径.md（指标名与单位发布即冻结；改口径新增名字，旧名留一个版本周期）。

设计约束：
- 线程安全：服务是 ThreadingHTTPServer，每个请求一个线程；所有可变状态都在 _LOCK 里改。
- psutil 采样带 TTL（默认 0.5s，下限 0.25s）：高频抓 /metrics 时不会每请求都进 psutil。
  只读本进程（及可选的视觉 worker），不遍历全系统进程。
- 分位是「最近 256 次」的有界窗口（nearest-rank，不插值）；histogram 的 _sum/_count 是
  进程生命周期累计。两者口径不同，见文档，别拿 _count 去核对分位样本数。
- 任何采集异常都吞掉并给安全默认值：指标端点不能把工作线程带崩。
"""
import math
import json
import os
import threading
import time

# 2026-12-05：回执 api_version 的唯一来源是 交接\脊髓-回执schema-v1.json（与回执/契约测试同源）。
# 这里不写第二份常量；读不到就退回 SPINE_RECEIPT_FALLBACK（只用于文件缺失时报告事实，不假装版本）。
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
RECEIPT_SCHEMA = os.path.join(BASE, "交接", "脊髓-回执schema-v1.json")
_api_version_cache = {}

# 2026-12-08（节点 e4bdc0d8）：感官总线的两条指标由 感官.py 自己报（它才知道事件计数与缓存字节）。
# 这里只做「问一句、把行接过来」，不复制它的状态——两份计数迟早会分叉。
# 导入失败不吞：/metrics 里留一行 # sense_metrics_error，同时照常给出 0 值序列（口径对账仍能对上
# 字段名，但错误一行就能看见，不静默假绿）。感官.py 模块级只 import 标准库，不起线程。
try:
    import 感官 as _SENSE
    _SENSE_ERR = ""
except Exception as _e:            # pragma: no cover - 只在文件缺失/语法错时发生
    _SENSE = None
    _SENSE_ERR = repr(_e)[:300]


def receipt_api_version():
    """读 schema 的 api_version；按 mtime 缓存。读不到返回空串（/metrics 如实报 0 并给 error 标签）。"""
    try:
        mt = os.path.getmtime(RECEIPT_SCHEMA)
    except OSError:
        return ""
    hit = _api_version_cache.get("v")
    if hit and hit[0] == mt:
        return hit[1]
    try:
        import json
        with open(RECEIPT_SCHEMA, encoding="utf-8") as f:
            v = str(json.load(f).get("api_version") or "")
    except Exception:
        v = ""
    _api_version_cache["v"] = (mt, v)
    return v


# 动词权威清单：与 脊髓统.py 的 _VERBS_QUICK 逐字一致（按变量名找，别按行号——会漂）。
# 为什么不 import 脊髓统：那会拉起 uiautomation/comtypes（冷启近 1s），指标端点不能被它拖住。
# 一致性由 _测试_指标_20261205.py 与 契约测试.py 两条路各自读源文件比对，改清单漏改这边会立刻失败。
VERBS = [
    "status", "see", "windows", "find", "act", "click", "rclick", "dbl", "hover",
    "drag", "type", "key", "scroll", "settext", "text", "verify", "wait", "observe",
    "elements", "icons", "learn", "popups", "plan", "ops", "sheet", "macro", "arc",
    "go", "msg", "ledger", "gate", "selfcheck", "lessons", "vitals", "models",
    "region", "preflight", "focus", "record", "menu",
    "task",
    # 2026-12-08（节点 e4bdc0d8）：补 ps（早已在 脊髓统 分发与 _VERBS_QUICK，本清单漏了 = 现存漂移）；
    # 新增 sense（感官总线的只读游标查询）。顺序必须与 _VERBS_QUICK / schema.verbs 逐字一致，
    # 契约测试 按顺序整表比对，改一处漏一处立刻红。
    "ps", "sense",
    # 2026-12-09（节点 1b13efe7）：租约动词（acquire/release/list/renew）。同样要四处同步：
    # 这里、脊髓统._VERBS_QUICK、契约测试.VERB_ARGS、交接/脊髓-回执schema-v1.json 的 verbs。
    "lease",
    # 2026-12-12（节点 1a12a1ca）：补 mem（任务工作记忆）。依据：脊髓统._VERB_TABLE 的 mem 行
    # quick=True、main 分发里有 `if cmd == "mem"`、schema.verbs 也已有 mem —— 只有本清单漏了，
    # 属「改源码漏改指标」的现存漂移，补清单而不是把另外三处砍到 44。
    "mem",
]
_VERB_SET = frozenset(VERBS)

PSUTIL_TTL_S = 0.5          # 进程资源采样缓存；口径要求 ≥0.25s
WINDOW = 256                # 分位窗口样本数；压测 200 次后仍在窗口内
MAX_VERB_LABELS = 200       # 未知动词的动态标签上限，防标签爆炸

# 请求执行耗时（秒）：从任务提交(t0)到终态，含排队等待
_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5,
            1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0)
# HTTP 层单请求耗时（秒）：只测 handler 本身，不含动词执行
_HTTP_BUCKETS = (0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0)

_LOCK = threading.RLock()
_calls = {v: 0 for v in VERBS}
_fails = {v: 0 for v in VERBS}


class Histogram(object):
    """累计直方图：counts[i] 是 le<=bound[i] 的累计次数（Prometheus 的 bucket 语义）。无锁，调用方持 _LOCK。"""

    def __init__(self, buckets):
        self.buckets = tuple(float(b) for b in buckets)
        self.counts = [0] * len(self.buckets)
        self.sum = 0.0
        self.count = 0

    def observe(self, x):
        x = float(x)
        if x < 0:
            x = 0.0
        self.count += 1
        self.sum += x
        for i, b in enumerate(self.buckets):
            if x <= b:
                self.counts[i] += 1

    def snapshot(self):
        return list(self.counts), self.sum, self.count


class QuantileWindow(object):
    """有界滑动窗口：保留最近 cap 次观察，nearest-rank 取分位（升序第 ceil(q*n) 个，1 起算）。"""

    def __init__(self, cap=WINDOW):
        self.cap = int(cap)
        self._buf = []
        self._n = 0
        self._lock = threading.Lock()

    def add(self, x):
        x = float(x)
        if x < 0:
            x = 0.0
        with self._lock:
            if len(self._buf) < self.cap:
                self._buf.append(x)
            else:
                self._buf[self._n % self.cap] = x
            self._n += 1

    def snapshot(self):
        with self._lock:
            return list(self._buf)

    def count(self):
        with self._lock:
            return len(self._buf)

    def quantile(self, q):
        """None = 窗口为空；否则返回窗口内的样本值（不插值）。"""
        vals = sorted(self.snapshot())
        n = len(vals)
        if not n:
            return None
        q = min(1.0, max(0.0, float(q)))
        # 0.95*200 在浮点里可能是 190.00000000000003，减 1e-9 防 ceil 多进一位
        k = int(math.ceil(q * n - 1e-9))
        k = max(1, min(n, k))
        return vals[k - 1]


_req_hist = Histogram(_BUCKETS)
_req_win = QuantileWindow(WINDOW)
_exec_win = QuantileWindow(WINDOW)   # 动词执行耗时（result.ms），供压测脚本按同一口径自算 p95 对拍
_http_hist = Histogram(_HTTP_BUCKETS)
_http_win = QuantileWindow(WINDOW)


def _verb_label(v):
    s = str(v or "").strip()
    if not s:
        return "unknown"
    out = []
    for ch in s[:64]:
        out.append(ch if (ch.isalnum() or ch in "_.:-") else "_")
    return "".join(out)


def verb_done(verb, ok, seconds, exec_seconds=None):
    """一次动词任务收尾：调用数 +1；失败（rc≠0 / result.ok=false）失败数 +1；记一条耗时。

    seconds = 提交到终态的墙钟（含排队）；exec_seconds = 动词自身执行耗时（result.ms），
    单独进 _exec_win，供压测脚本按「result.ms」口径自算 p95 与服务端对拍（两者窗口都是 256）。
    """
    try:
        lab = _verb_label(verb)
        x = max(0.0, float(seconds))
        with _LOCK:
            if lab not in _calls:
                if len(_calls) >= MAX_VERB_LABELS:
                    lab = "other"
                _calls.setdefault(lab, 0)
                _fails.setdefault(lab, 0)
            _calls[lab] += 1
            if not ok:
                _fails[lab] += 1
            _req_hist.observe(x)
            _req_win.add(x)
        if exec_seconds is not None:
            _exec_win.add(max(0.0, float(exec_seconds)))
    except Exception:
        pass


def http_done(seconds):
    """一次 HTTP 请求收尾（含 /metrics、/health；只测 handler 耗时，不含动词执行）。"""
    try:
        x = max(0.0, float(seconds))
        with _LOCK:
            _http_hist.observe(x)
            _http_win.add(x)
    except Exception:
        pass


# ==== 进程资源采样（psutil，TTL 缓存）====
_PS_LOCK = threading.Lock()
_PS = {"t": -1e9, "v": None, "calls": 0}
_PROC = {"p": None, "why": ""}


def _proc():
    if _PROC["p"] is None:
        try:
            import psutil
            _PROC["p"] = psutil.Process(os.getpid())
        except Exception as e:
            _PROC["why"] = repr(e)[:120]
            return None
    return _PROC["p"]


_SAMPLE_ERR = {"n": 0, "last": ""}     # 字段采样失败人次（只增）；只在 _PS_LOCK 内被调，不另加锁


def _sample_process():
    """采样本进程资源。**采不到的字段报 -1（未知），不再报 0。**

    2026-12-12 batch2 C2①：旧实现四个字段各自 `except: pass`、初值 0，psutil 半坏时
    rss/private/handles 一起掉到 0，而告警盯的正是内存与句柄曲线——「探不到」被显示成
    「真没占用」。现在失败字段一律 -1，失败人次进 spine_core_sample_error_total；
    psutil 整体不可用时 ok=0 且 rss/private/handles 全 -1（不是 0）。
    threads 例外：psutil 采不到时退回 threading.active_count()，那是真实可见线程数，不算未知。
    """
    p = _proc()
    fails = 0
    v = {"rss_bytes": -1, "private_bytes": -1, "threads": threading.active_count(),
         "handles": -1, "ok": 0}
    if p is None:
        return v
    v["ok"] = 1
    try:
        v["rss_bytes"] = int(p.memory_info().rss)
    except Exception:
        fails += 1
    try:
        # 2026-12-05 C1：私有提交量才是「内存占了多少」的实数。Windows 会把空闲 pythonw 的
        # 工作集裁到几 MB，RSS 读数因此不可靠（照 35096：private 657MB / WS 8.5MB）。
        v["private_bytes"] = int(p.memory_info().private)
    except Exception:
        fails += 1
    try:
        v["threads"] = int(p.num_threads())
    except Exception:
        fails += 1          # 保留 threading.active_count() 兜底（真值，不是 0 也不是 -1）
    try:
        v["handles"] = int(p.num_handles())
    except Exception:
        fails += 1
    if fails:
        _SAMPLE_ERR["n"] = int(_SAMPLE_ERR.get("n") or 0) + fails
        _SAMPLE_ERR["last"] = "field_fail=%d" % fails
    return v


def proc_sample(ttl=None):
    """本进程资源快照；ttl 内的重复调用直接回同一份缓存（线程安全，持锁采样）。"""
    ttl = PSUTIL_TTL_S if ttl is None else float(ttl)
    now = time.monotonic()
    with _PS_LOCK:
        if _PS["v"] is not None and (now - _PS["t"]) < ttl:
            return dict(_PS["v"])
        _PS["calls"] += 1
        v = _sample_process()
        _PS.update({"t": time.monotonic(), "v": v})
        return dict(v)


def psutil_calls():
    """真实进入 psutil 采样的次数（自检用：证明 TTL 缓存生效）。"""
    with _PS_LOCK:
        return int(_PS["calls"])


# ==== 视觉栈状态 ====
_VISION_CACHE = {"t": -1e9, "pid": None, "v": None}


def vision_state():
    """inproc = 视觉模型就在服务进程里；worker = 独立视觉进程（SPINE_VISION_WORKER_PID）。

    2026-12-12 batch2 C2②：探不到就报 mode="unknown"、up=-1、rss=-1，不再默认 inproc。
    旧实现把「不知道 worker 在哪」（env 缺失）和「psutil 不可用」都写成 inproc/up=0，
    等于把「探不到」显示成「进程内档」，档位看板与内存曲线一起失真。
    三种确定结论：worker 活着(up=1) / worker 明确不在了(NoSuchProcess → worker, up=0) /
    inproc（模型在服务进程内）。其余一律 unknown。
    """
    try:
        pid_s = str(os.environ.get("SPINE_VISION_WORKER_PID") or "").strip()
    except Exception:
        pid_s = ""
    now = time.monotonic()
    with _PS_LOCK:
        if _VISION_CACHE["v"] is not None and _VISION_CACHE["pid"] == pid_s and (now - _VISION_CACHE["t"]) < PSUTIL_TTL_S:
            return dict(_VISION_CACHE["v"])
        v = {"mode": "unknown", "up": -1, "rss_bytes": -1}
        if pid_s:
            try:
                import psutil as _ps
            except Exception:
                _ps = None
            if _ps is None:                           # 有 pid 但没法验 → 仍是未知
                v = {"mode": "unknown", "up": -1, "rss_bytes": -1}
            else:
                try:
                    p = _ps.Process(int(pid_s))
                    if p.is_running() and p.status() != "zombie":
                        v = {"mode": "worker", "up": 1, "rss_bytes": int(p.memory_info().rss)}
                    else:
                        v = {"mode": "worker", "up": 0, "rss_bytes": 0}
                except _ps.NoSuchProcess:             # 进程确实没了 = worker 档、worker 不在
                    v = {"mode": "worker", "up": 0, "rss_bytes": 0}
                except Exception:                     # 无权/参数坏 → 不知道，不是 inproc
                    v = {"mode": "unknown", "up": -1, "rss_bytes": -1}
        _VISION_CACHE.update({"t": time.monotonic(), "pid": pid_s, "v": v})
        return dict(v)


# ==== Prometheus 文本输出 ====
def _esc(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _bnum(b):
    s = ("%.6f" % float(b)).rstrip("0").rstrip(".")
    return s or "0"


def _num(x):
    if isinstance(x, int):
        return str(x)
    f = float(x)
    if f == int(f) and abs(f) < 1e15:
        return str(int(f))
    return ("%.6f" % f).rstrip("0").rstrip(".") or "0"


def _hist_lines(L, name, help_text, buckets, counts, total_sum, count):
    L.append("# HELP %s %s" % (name, help_text))
    L.append("# TYPE %s histogram" % name)
    for b, c in zip(buckets, counts):
        L.append('%s_bucket{le="%s"} %d' % (name, _bnum(b), c))
    L.append('%s_bucket{le="+Inf"} %d' % (name, count))
    L.append("%s_sum %s" % (name, ("%.6f" % total_sum)))
    L.append("%s_count %d" % (name, count))


# ==== 2026-12-09（节点 854e874d）：脊髓单步时延三段口径 ====
# 序列.py 每步把 12 段耗时追加到 运行/时延/steps.jsonl（一行一步），这里按增量读它聚成直方图。
# 为什么不在本进程内存里记：序列.py 是**每次运行一个子进程**，进程一退内存就没了；文件是同源事实。
STEP_SEGS = ("resolve", "gate", "foreground", "act", "observe", "cap",
             "hash", "effect", "text", "verify", "retry", "evidence", "persist", "other", "total")
_STEP_JSONL = os.path.join(BASE, "运行", "时延", "steps.jsonl")
_STEP_STATE = {"off": 0, "hists": {}, "lines": 0, "err": "", "path": _STEP_JSONL,
               # 2026-12-12 batch2 C1：解析/读取失败各记一本只增的账（旧实现只在文本末尾留一行注释）。
               "parse_error": 0, "read_error": 0}
_STEP_LOCK = threading.Lock()


def step_histograms():
    """增量读 steps.jsonl → {seg: Histogram}。文件被轮转/截断时从头再来，不重复计。

    2026-12-12 batch2 C1：改成**二进制**读。旧实现用文本模式 open() 却按
    len(ln.encode("utf-8")) 累加偏移——文本层已把 \\r\\n 折成 \\n，每读一行少记 1 字节，
    偏移永远落后「已读行数」个字节；第二轮 f.seek() 就落进行中间，JSONDecodeError 被
    except: continue 吞掉（只在末尾留一行注释），第三轮从同一错位点重复读同一段尾巴，
    15 段直方图静默少计/重计而 /metrics 照样 200。现在偏移一律取 f.tell() 的真实字节位置，
    解析失败按条计数进 spine_steps_parse_error_total（counter，可告警）。
    """
    with _STEP_LOCK:
        st = _STEP_STATE
        for seg in STEP_SEGS:
            st["hists"].setdefault(seg, Histogram(_BUCKETS))
        try:
            if not os.path.exists(st["path"]):
                return st["hists"]
            size = os.path.getsize(st["path"])
            if size < st["off"]:                      # 被 .1 轮转或截断 → 重新读
                st["off"] = 0
                for seg in STEP_SEGS:
                    st["hists"][seg] = Histogram(_BUCKETS)
                st["lines"] = 0
            if size == st["off"]:
                return st["hists"]
            with open(st["path"], "rb") as f:         # 字节流：偏移就是文件真实偏移
                f.seek(st["off"])
                while True:
                    pos = f.tell()
                    ln = f.readline()                 # 按 b"\n" 切，不折 \r\n
                    if not ln:
                        break
                    if not ln.endswith(b"\n"):        # 半行（正在写）留给下一轮，不动偏移
                        st["off"] = pos
                        break
                    st["off"] = f.tell()              # 读满一行后才推进，且是真实字节数
                    st["lines"] += 1
                    try:
                        rec = json.loads(ln.decode("utf-8"))
                    except Exception:
                        st["parse_error"] = int(st.get("parse_error") or 0) + 1
                        continue
                    if not isinstance(rec, dict):
                        st["parse_error"] = int(st.get("parse_error") or 0) + 1
                        continue
                    seg = rec.get("seg") or {}
                    if not isinstance(seg, dict):
                        st["parse_error"] = int(st.get("parse_error") or 0) + 1
                        continue
                    for k, v in seg.items():
                        if k in st["hists"]:
                            try:
                                st["hists"][k].observe(float(v) / 1000.0)   # ms → s
                            except Exception:
                                pass
        except Exception as e:
            st["err"] = repr(e)[:200]
            st["read_error"] = int(st.get("read_error") or 0) + 1
        return st["hists"]


def _step_lines(L):
    """spine_step_duration_seconds{seg=...}：每段一条直方图（seg 标签是段名，共 15 个）。"""
    hs = step_histograms()
    L.append("# HELP spine_step_duration_seconds 序列单步分段耗时（秒），seg=段名；一行一步，来自 运行/时延/steps.jsonl")
    L.append("# TYPE spine_step_duration_seconds histogram")
    for seg in STEP_SEGS:
        try:
            counts, total, n = hs[seg].snapshot()
        except Exception:
            continue
        for b, c in zip(_BUCKETS, counts):
            L.append('spine_step_duration_seconds_bucket{seg="%s",le="%s"} %d' % (seg, _bnum(b), c))
        L.append('spine_step_duration_seconds_bucket{seg="%s",le="+Inf"} %d' % (seg, n))
        L.append('spine_step_duration_seconds_sum{seg="%s"} %.6f' % (seg, total))
        L.append('spine_step_duration_seconds_count{seg="%s"} %d' % (seg, n))
    # 2026-12-12 batch2 C1：「读不懂/读不到」从注释升级成 counter——注释行在告警里看不见。
    _st = _STEP_STATE
    L.append("# HELP spine_steps_parse_error_total steps.jsonl 里 json 解析失败的累计行数"
             "（只增；失败行被跳过、每条只计一次；>0 说明采样源写坏了或偏移错位）")
    L.append("# TYPE spine_steps_parse_error_total counter")
    L.append("spine_steps_parse_error_total %d" % int(_st.get("parse_error") or 0))
    L.append("# HELP spine_steps_read_error_total 读 steps.jsonl 本身失败的累计次数"
             "（只增；文件被删/被独占/IO 错，此时直方图停在旧值）")
    L.append("# TYPE spine_steps_read_error_total counter")
    L.append("spine_steps_read_error_total %d" % int(_st.get("read_error") or 0))
    if _st.get("err"):
        L.append("# step_metrics_error %s" % _st["err"])



_SENSE_ERR_STATE = {"n": 0, "last": ""}    # 感官指标渲染失败次数（只增）


def _sense_lines(L):
    """spine_sense_events_total{kind=...} + spine_sense_cache_bytes + spine_sense_metrics_up。

    2026-12-12 batch2 C2③：旧实现里「感官模块没加载 / metrics_lines() 抛异常」只补一条
    `# sense_metrics_error` 注释 + 六条 0 值序列，指标面上永远等于「没有事件」，告警抓不到
    「读不到」。现在降级时照样输出 0 值占位（名与标签不变，看板不断线），但另出
    spine_sense_metrics_up=0 与 spine_sense_metrics_error_total，注释只作细节。
    """
    up, why, txt = 0, "", None
    if _SENSE is not None:
        try:
            txt = list(_SENSE.metrics_lines())
            up = 1
        except Exception as e:                     # pragma: no cover
            why = "render 失败：%s" % repr(e)[:200]
            _SENSE_ERR_STATE["n"] = int(_SENSE_ERR_STATE.get("n") or 0) + 1
            _SENSE_ERR_STATE["last"] = why
    else:
        why = "感官模块未加载：%s" % _SENSE_ERR
    if up:
        L.extend(txt or [])
    else:
        L.append("# sense_metrics_error %s" % why)
        L.append("# HELP spine_sense_events_total 感官总线累计事件数（按 kind：win/uia/screen/clip/file/error；"
                 "与 运行/感官/ring.jsonl 的行数同源，只增）")
        L.append("# TYPE spine_sense_events_total counter")
        for _k in ("win", "uia", "screen", "clip", "file", "error"):
            L.append('spine_sense_events_total{kind="%s"} 0' % _k)
        L.append("# HELP spine_sense_cache_bytes 感官模块当前缓存字节数（事件历史＋当前快照的序列化字节估算；"
                 "上限由 SPINE_SENSE_RING_MAX 与各源节点封顶共同决定）")
        L.append("# TYPE spine_sense_cache_bytes gauge")
        L.append("spine_sense_cache_bytes 0")
    L.append("# HELP spine_sense_metrics_up 感官指标是否可用（1=metrics_lines 读成功；0=模块没加载或渲染失败，"
             "此时上面序列是 0 值占位，**不代表「没有事件」**）")
    L.append("# TYPE spine_sense_metrics_up gauge")
    L.append("spine_sense_metrics_up %d" % up)
    L.append("# HELP spine_sense_metrics_error_total 感官指标渲染失败的累计次数（只增；模块整体未加载不计入，"
             "那种情况看 spine_sense_metrics_up=0 与 sense_metrics_error 注释）")
    L.append("# TYPE spine_sense_metrics_error_total counter")
    L.append("spine_sense_metrics_error_total %d" % int(_SENSE_ERR_STATE.get("n") or 0))


def render(core, version="", pid=0, vision=None, spine=None, lease=None):
    """生成 /metrics 文本。core 由反射服务._core_snap() 提供：uptime_s/queue/tasks_total/tasks_active。

    vision: 由调用方（反射服务）自己查的真实视觉栈状态 {mode,up,rss_bytes,peak_bytes,dev,restarts}；
    不传就退回本模块的 SPINE_VISION_WORKER_PID 探测（2026-12-05 拆 worker 前的旧路子）。
    spine: 常驻 pwsh 通道状态 {up,restarts,last_src,pid,last_used}（反射服务读 运行/守护/pwsh通道.json）；
    不传就按 0（＝没在线）报，绝不猜。
    lease: 会话租约状态 {active, denied_total, warn}（反射服务读 运行/租约.json）；不传就报 -1。
    """
    core = core or {}
    ps = proc_sample()
    vs = vision or vision_state()

    with _LOCK:
        calls = dict(_calls)
        fails = dict(_fails)
        req_counts, req_sum, req_n = _req_hist.snapshot()
        http_counts, http_sum, http_n = _http_hist.snapshot()
    req_win = _req_win.snapshot()
    exec_win = _exec_win.snapshot()
    http_win = _http_win.snapshot()
    req_p50 = _req_win.quantile(0.50) or 0.0
    req_p95 = _req_win.quantile(0.95) or 0.0
    exec_p50 = _exec_win.quantile(0.50) or 0.0
    exec_p95 = _exec_win.quantile(0.95) or 0.0
    http_p50 = _http_win.quantile(0.50) or 0.0
    http_p95 = _http_win.quantile(0.95) or 0.0

    L = []
    L.append("# HELP spine_core_rss_bytes 反射服务本进程常驻内存（RSS）字节数；psutil 采样，TTL 0.5s")
    L.append("# TYPE spine_core_rss_bytes gauge")
    L.append("spine_core_rss_bytes %d" % int(ps.get("rss_bytes") or 0))

    L.append("# HELP spine_core_private_bytes 反射服务本进程私有提交字节数（PrivateUsage；RSS 会被 Windows 裁工作集，两者并列报，RSS 只作参考）")
    L.append("# TYPE spine_core_private_bytes gauge")
    L.append("spine_core_private_bytes %d" % int(ps.get("private_bytes") or 0))
    L.append("# HELP spine_core_threads 反射服务本进程线程数（含 ThreadingHTTPServer 每请求线程与队列 worker）")
    L.append("# TYPE spine_core_threads gauge")
    L.append("spine_core_threads %d" % int(ps.get("threads") or 0))

    L.append("# HELP spine_core_handles 反射服务本进程打开的句柄数（Windows num_handles）")
    L.append("# TYPE spine_core_handles gauge")
    L.append("spine_core_handles %d" % int(ps.get("handles") or 0))

    L.append("# HELP spine_core_psutil_ok psutil 是否可用（1=可用；0=不可用，此时 rss/private/handles 记 -1=未知）")
    L.append("# TYPE spine_core_psutil_ok gauge")
    L.append("spine_core_psutil_ok %d" % int(ps.get("ok") or 0))

    # 2026-12-12 batch2 C2①：「字段采到了但采失败」也要有账——-1 只是当下值，累计失败看这里。
    L.append("# HELP spine_core_sample_error_total 本进程资源采样里失败的字段人次（只增；"
             "对应字段那一刻报 -1；psutil 半坏时 >0 而 ok 仍为 1）")
    L.append("# TYPE spine_core_sample_error_total counter")
    L.append("spine_core_sample_error_total %d" % int(_SAMPLE_ERR.get("n") or 0))

    L.append("# HELP spine_uptime_seconds 服务自本次启动以来的秒数（与 /health.uptime_s 同源）")
    L.append("# TYPE spine_uptime_seconds gauge")
    L.append("spine_uptime_seconds %d" % int(core.get("uptime_s") or 0))

    L.append("# HELP spine_queue_depth 单 worker 串行队列里待执行的活数（与 /health.queue 同源）")
    L.append("# TYPE spine_queue_depth gauge")
    L.append("spine_queue_depth %d" % int(core.get("queue") or 0))

    L.append("# HELP spine_tasks_active 任务表里未到终态（queued/执行中）的任务数")
    L.append("# TYPE spine_tasks_active gauge")
    L.append("spine_tasks_active %d" % int(core.get("tasks_active") or 0))

    L.append("# HELP spine_tasks_kept_total 任务表里保留的记录数（含最近 1 小时已完成；与 /health.tasks_legacy 同值）")
    L.append("# TYPE spine_tasks_kept_total gauge")
    L.append("spine_tasks_kept_total %d" % int(core.get("tasks_total") or 0))

    _hist_lines(L, "spine_request_duration_seconds",
                "一次动词任务从提交到终态的秒数（含排队等待；成功失败都记）",
                _BUCKETS, req_counts, req_sum, req_n)
    L.append("# HELP spine_request_duration_seconds_p50 最近 256 次动词任务耗时的 p50（秒，nearest-rank，不插值）")
    L.append("# TYPE spine_request_duration_seconds_p50 gauge")
    L.append("spine_request_duration_seconds_p50 %s" % _num(req_p50))
    L.append("# HELP spine_request_duration_seconds_p95 最近 256 次动词任务耗时的 p95（秒，nearest-rank，不插值）")
    L.append("# TYPE spine_request_duration_seconds_p95 gauge")
    L.append("spine_request_duration_seconds_p95 %s" % _num(req_p95))
    L.append("# HELP spine_request_duration_seconds_window 当前分位窗口里的样本数（窗口上限 256）")
    L.append("# TYPE spine_request_duration_seconds_window gauge")
    L.append("spine_request_duration_seconds_window %d" % len(req_win))

    L.append("# HELP spine_verb_duration_seconds_p50 最近 256 次动词自身执行耗时（result.ms）的 p50（秒）")
    L.append("# TYPE spine_verb_duration_seconds_p50 gauge")
    L.append("spine_verb_duration_seconds_p50 %s" % _num(exec_p50))
    L.append("# HELP spine_verb_duration_seconds_p95 最近 256 次动词自身执行耗时（result.ms）的 p95（秒）")
    L.append("# TYPE spine_verb_duration_seconds_p95 gauge")
    L.append("spine_verb_duration_seconds_p95 %s" % _num(exec_p95))
    L.append("# HELP spine_verb_duration_seconds_window 动词执行耗时窗口里的样本数（窗口上限 256）")
    L.append("# TYPE spine_verb_duration_seconds_window gauge")
    L.append("spine_verb_duration_seconds_window %d" % len(exec_win))

    _hist_lines(L, "spine_http_request_duration_seconds",
                "HTTP 单次请求的 handler 耗时秒数（含 /metrics 自身；不含动词执行）",
                _HTTP_BUCKETS, http_counts, http_sum, http_n)
    L.append("# HELP spine_http_request_duration_seconds_p50 最近 256 次 HTTP 请求耗时的 p50（秒）")
    L.append("# TYPE spine_http_request_duration_seconds_p50 gauge")
    L.append("spine_http_request_duration_seconds_p50 %s" % _num(http_p50))
    L.append("# HELP spine_http_request_duration_seconds_p95 最近 256 次 HTTP 请求耗时的 p95（秒）")
    L.append("# TYPE spine_http_request_duration_seconds_p95 gauge")
    L.append("spine_http_request_duration_seconds_p95 %s" % _num(http_p95))
    L.append("# HELP spine_http_request_duration_seconds_window 当前 HTTP 分位窗口里的样本数（上限 256）")
    L.append("# TYPE spine_http_request_duration_seconds_window gauge")
    L.append("spine_http_request_duration_seconds_window %d" % len(http_win))

    L.append("# HELP spine_verb_calls_total 经本服务派发的动词调用次数（按 verb 标签；43 个动词预注册为 0）")
    L.append("# TYPE spine_verb_calls_total counter")
    order = list(VERBS) + sorted(k for k in calls if k not in _VERB_SET)
    for v in order:
        L.append('spine_verb_calls_total{verb="%s"} %d' % (_esc(v), int(calls.get(v, 0))))

    L.append("# HELP spine_verb_failures_total 经本服务派发的动词失败次数（rc!=0 或 result.ok=false）")
    L.append("# TYPE spine_verb_failures_total counter")
    for v in order:
        L.append('spine_verb_failures_total{verb="%s"} %d' % (_esc(v), int(fails.get(v, 0))))

    L.append("# HELP spine_vision_mode 视觉栈形态：inproc=模型在服务进程内（回滚档），worker=独立视觉进程，unknown=探不到（缺 SPINE_VISION_WORKER_PID 或无法验证）")
    L.append("# TYPE spine_vision_mode gauge")
    L.append('spine_vision_mode{mode="inproc"} %d' % (1 if vs.get("mode") == "inproc" else 0))
    L.append('spine_vision_mode{mode="worker"} %d' % (1 if vs.get("mode") == "worker" else 0))
    # 2026-12-12 batch2 C2②：第三条标签把「不知道」单独表达出来，不再借 inproc 冒充。
    L.append('spine_vision_mode{mode="unknown"} %d' % (0 if vs.get("mode") in ("inproc", "worker") else 1))

    L.append("# HELP spine_vision_probe_ok 视觉栈探测是否拿到确定结论（1=mode 已确定；0=探不到，此时 mode=unknown、worker_up/rss 报 -1）")
    L.append("# TYPE spine_vision_probe_ok gauge")
    L.append("spine_vision_probe_ok %d" % (1 if vs.get("mode") in ("inproc", "worker") else 0))

    L.append("# HELP spine_vision_worker_up 独立视觉 worker 是否存活（1/0；当前无 worker 时为 0）")
    L.append("# TYPE spine_vision_worker_up gauge")
    L.append("spine_vision_worker_up %d" % int(vs.get("up") or 0))

    # 2026-12-07 fix-5（review-3 C2）：rss 行的口径写清楚——它是 worker 自己的判据值
    # max(工作集, 私有提交)，源自 worker /metrics 的 spine_vision_rss_bytes，不是 /health.rss 工作集。
    L.append("# HELP spine_vision_worker_rss_bytes 独立视觉 worker 的判据内存字节数=max(工作集,私有提交)，取自 worker /metrics 的 spine_vision_rss_bytes（无 worker 时为 0；仅当 /metrics 取不到时按 /health.rss_bytes 兜底）")
    L.append("# TYPE spine_vision_worker_rss_bytes gauge")
    L.append("spine_vision_worker_rss_bytes %d" % int(vs.get("rss_bytes") or 0))

    # 备查行：同一时刻的「工作集」口径，仅供对照，不参与任何判定（旧实现误把它当判据值，差过 1.87 倍）。
    L.append("# HELP spine_vision_worker_ws_bytes 独立视觉 worker 的工作集（working set）字节数，取自 worker /health.rss，仅供对照不参与判据（无 worker 时为 0）")
    L.append("# TYPE spine_vision_worker_ws_bytes gauge")
    L.append("spine_vision_worker_ws_bytes %d" % int(vs.get("ws_bytes") or 0))

    # 2026-12-05（节点 069c0b31）：峰值 / 档位 / 重启次数。inproc 档下 peak 与 restarts 恒 0——不是假装有 worker。
    L.append("# HELP spine_vision_worker_peak_bytes 视觉 worker 自启动以来的内存峰值字节数=max(工作集,私有提交)的峰值，取自 worker /metrics 的 spine_vision_peak_bytes（无 worker 时为 0）")
    L.append("# TYPE spine_vision_worker_peak_bytes gauge")
    L.append("spine_vision_worker_peak_bytes %d" % int(vs.get("peak_bytes") or 0))

    L.append("# HELP spine_vision_dev 视觉栈当前推理档位（cuda=YOLO 走 GPU，cpu=全 CPU）")
    L.append("# TYPE spine_vision_dev gauge")
    _dev = str(vs.get("dev") or "cuda")
    L.append('spine_vision_dev{tier="cuda"} %d' % (1 if _dev == "cuda" else 0))
    L.append('spine_vision_dev{tier="cpu"} %d' % (1 if _dev == "cpu" else 0))

    L.append("# HELP spine_vision_worker_restarts_total 核心主动重启视觉 worker 的累计次数（只增；inproc 档恒 0）")
    L.append("# TYPE spine_vision_worker_restarts_total counter")
    L.append("spine_vision_worker_restarts_total %d" % int(vs.get("restarts") or 0))

    # 2026-12-06（节点 1c753d90）：worker 内存预算三件套——单 worker 时是透传，核心不自己算预算。
    L.append("# HELP spine_vision_worker_budget_bytes 视觉 worker 的内存预算字节数（取 worker /metrics 的 spine_vision_budget_bytes，与 worker 判据同源；无 worker 或旧 worker 为 0）")
    L.append("# TYPE spine_vision_worker_budget_bytes gauge")
    L.append("spine_vision_worker_budget_bytes %d" % int(vs.get("budget_bytes") or 0))

    L.append("# HELP spine_vision_worker_over_budget_total 视觉 worker 进入超限状态的累计次数（worker 自报、只增；worker 重启后归零，重启次数看 restarts_total）")
    L.append("# TYPE spine_vision_worker_over_budget_total counter")
    L.append("spine_vision_worker_over_budget_total %d" % int(vs.get("over_budget_total") or 0))

    L.append("# HELP spine_vision_worker_last_action 视觉 worker 最近一次超限动作（none/alert/downgrade/restart；值 1 的那个是当前动作）")
    L.append("# TYPE spine_vision_worker_last_action gauge")
    _wa = str(vs.get("last_action") or "none")
    if _wa not in ("none", "alert", "downgrade", "restart"):
        _wa = "alert"
    for _a in ("none", "alert", "downgrade", "restart"):
        L.append('spine_vision_worker_last_action{action="%s"} %d' % (_a, 1 if _a == _wa else 0))

    # 2026-12-05：回执契约版本。/metrics 与回执同源（都读 schema 文件），值在 version 标签里，
    # 值本身就是 "spine-receipt/1"；另给 0/1 便于告警表达式判断「schema 读到了」。
    _av = receipt_api_version()
    L.append("# HELP spine_api_version 回执契约 api_version（唯一来源：交接/脊髓-回执schema-v1.json）")
    L.append("# TYPE spine_api_version gauge")
    L.append('spine_api_version{version="%s"} %d' % (_esc(_av or "unknown"), 1 if _av else 0))

    # 2026-12-09（节点 854e874d）：常驻 pwsh 动作通道 + 单步分段耗时。
    # daemon 状态由 序列.py 写 运行/守护/pwsh通道.json，反射服务读出来透传（同一份事实，不另记）。
    _sp = spine or {}
    L.append("# HELP spine_pwsh_daemon_up 常驻 pwsh 动作通道是否在线（1=在线，动作/闸门直接发进常驻进程；0=不在，序列层会回退短命 pwsh 并在回执留 fallback=short-lived）")
    L.append("# TYPE spine_pwsh_daemon_up gauge")
    L.append("spine_pwsh_daemon_up %d" % (1 if _sp.get("up") else 0))
    L.append("# HELP spine_pwsh_daemon_restarts_total 常驻 pwsh 通道累计重启次数（进程被杀/卡死/空闲自退后重新拉起，只增；空闲自退不计入重启）")
    L.append("# TYPE spine_pwsh_daemon_restarts_total counter")
    L.append("spine_pwsh_daemon_restarts_total %d" % int(_sp.get("restarts") or 0))
    _step_lines(L)

    # 2026-12-08（节点 e4bdc0d8）：感官总线两条（事件计数 / 缓存字节），状态在 感官.py。
    # 2026-12-12 batch2 C2③：降级不再是「注释」，见 _sense_lines()。
    _sense_lines(L)

    # 2026-12-09（节点 1b13efe7）：会话租约两条。真值在 运行/租约.json，反射服务读好后经 lease= 传进来；
    # 不传（或读失败）就报 -1 + 注释说明，不拿 0 冒充「当前没人占窗」。
    _ls = dict(lease or {})
    _ls_known = "active" in _ls
    L.append("# HELP spine_lease_active 当前未过期的窗口租约条数（真值：运行/租约.json 里 expires_at>now 的条目数；"
             "-1=读不到租约文件）")
    L.append("# TYPE spine_lease_active gauge")
    L.append("spine_lease_active %d" % (int(_ls.get("active") or 0) if _ls_known else -1))
    L.append("# HELP spine_lease_denied_total 累计被租约拒绝的动作/抢窗次数（序列校验与 /lease 抢窗共用一本账，"
             "落盘在 运行/租约.json 的 denied_total，只增、重启不清零）")
    L.append("# TYPE spine_lease_denied_total counter")
    L.append("spine_lease_denied_total %d"
             % (int(_ls.get("denied_total") or 0) if _ls_known else -1))
    if _ls.get("warn"):
        L.append("# lease_metrics_warn %s" % str(_ls.get("warn"))[:200].replace("\n", " "))

    return "\n".join(L) + "\n"
