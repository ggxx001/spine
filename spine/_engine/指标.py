# 生成物，勿手改；源=工具/界面反射/指标.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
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
RECEIPT_SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "脊髓-回执schema-v1.json")
# 2026-12-14：路径真源在 回执.DEFAULT_SCHEMA；这里保留常量只为「有个可读的默认路径」，读取统一走 回执.load_schema。

# 2026-12-08（节点 e4bdc0d8）：感官总线的两条指标由 感官.py 自己报（它才知道事件计数与缓存字节）。
# 这里只做「问一句、把行接过来」，不复制它的状态——两份计数迟早会分叉。
# 导入失败不吞：/metrics 里留一行 # sense_metrics_error，同时给 **-1（未知）** 的六 kind 序列 +
# spine_sense_metrics_up=0（2026-12-13 债 observability-sample-failure-reports-healthy：以前给 0 值
# 序列＝「真的一个事件都没有」，看板一片绿；注释不是指标，告警抓不到）。感官.py 模块级只 import 标准库，不起线程。
try:
    import 感官 as _SENSE
    _SENSE_ERR = ""
except Exception as _e:            # pragma: no cover - 只在文件缺失/语法错时发生
    _SENSE = None
    _SENSE_ERR = repr(_e)[:300]

# 2026-12-13：感官指标渲染失败的累计次数（只增；模块整体未加载不计入——那种情况看 up=0 与注释）。
# 口径文档 交接\脊髓-指标口径.md 里已有 spine_sense_metrics_error_total 这个名，这里补上，别让文档空指。
_SENSE_ERR_STATE = {"n": 0, "last": ""}


def receipt_api_version():
    """读 schema 的 api_version；读不到返回空串（/metrics 如实报 0 并给 error 标签）。

    2026-12-14（core-schema-reader-triplicate）：读取与缓存都归 回执.load_schema（路径+mtime 一份实现），
    这里只做「问一句、把值接过来」——原来是**第二份**按 mtime 自己实现的读法。
    回执.py 只 import json/os/sys，不拉 uiautomation，符合本模块「不能被拖住」的约束。
    """
    try:
        import 回执 as _R
        return str(_R.api_version() or "")
    except Exception:
        return ""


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


def _rank(vals, q):
    """nearest-rank：升序第 ceil(q*n) 个（1 起算）。None = 空窗口。

    债 observability-lock-snapshot-skew（2026-12-14）：分位必须从**同一份快照**算——
    以前 render 先 snapshot() 拿样本，再各调一次 quantile()（quantile 内部又自己取一遍），
    两次取之间有窗口推进，count 与 p95 会不同源。现在两边都走这个纯函数。
    """
    n = len(vals)
    if not n:
        return None
    q = min(1.0, max(0.0, float(q)))
    # 0.95*200 在浮点里可能是 190.00000000000003，减 1e-9 防 ceil 多进一位
    k = int(math.ceil(q * n - 1e-9))
    k = max(1, min(n, k))
    return sorted(vals)[k - 1]


class QuantileWindow(object):
    """最近 cap 个样本的环形窗，quantile 走 `_rank`（nearest-rank）。

    2026-12-14（observability-handrolled-prometheus）：**与 Prometheus Summary 不是同一件事**——
    库的 Summary 是「按时间滑动的分位数」，这里是「最近 cap 次」的固定样本窗；样本稀疏时两者
    会给出不同的 p50/p95，别把一个的读数套到另一个的语义上。cap 默认 256 是压测实测的折中
    （再大内存涨、再小抖动大），改它等于改这条指标的口径，要连口径文档一起改。
    """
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
        return _rank(self.snapshot(), q)

    def buckets(self, les=None):
        """累计桶计数：[(le, 累计数)]，末尾永远补 (None, 总数)。

        2026-12-14（observability-handrolled-prometheus 第二层）：`_p50/_p95` 是裸命名 gauge，
        Prometheus 的 `histogram_quantile()` 读不到。这里给出标准直方图需要的累计计数，
        render 同时输出 `_bucket{le=…}` / `_sum` / `_count` 三件套，两个形状并存不互改。
        """
        vals = sorted(self.snapshot())
        n = len(vals)
        out = []
        for le in (les or _BUCKETS):
            c = 0
            for v in vals:
                if v <= le:
                    c += 1
                else:
                    break
            out.append((le, c))
        out.append((None, n))
        return out

    def total(self):
        """窗口内样本和（标准 histogram 的 `_sum` 用）。空窗回 0.0。"""
        return sum(self.snapshot())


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

    2026-12-13（本函数曾被静默回退成旧版）：从 39cebfa 恢复。WIP 快照 2b8afe5 把磁盘上
    那份被回退的旧内容提交进了历史，所以「git 里有」不等于「盘上是新的」。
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
_VISION_TIER = {"t": -1e9, "v": ""}      # 视觉档位.json 的 mtime/内容缓存（只存 "inproc"/"worker"/""）


def _vision_mode_hint():
    """inproc 的「明确依据」只有两处：环境变量 SPINE_VISION_MODE，或 视觉档位.json 的 mode。

    解析顺序与 反射服务._resolve_vision_mode 一致（env > 文件）。两处都没有明确值时返回 ""，
    那时**不许**当成 inproc——没有依据就是 unknown（探不到）。
    """
    try:
        env = str(os.environ.get("SPINE_VISION_MODE") or "").strip().lower()
    except Exception:
        env = ""
    if env in ("inproc", "worker"):
        return env
    path = os.path.join(HERE, "视觉档位.json")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return ""
    if _VISION_TIER.get("t") == mt:
        return str(_VISION_TIER.get("v") or "")
    v = ""
    try:
        with open(path, encoding="utf-8") as f:
            m = str(json.load(f).get("mode") or "").strip().lower()
        if m in ("inproc", "worker"):
            v = m
    except Exception:
        v = ""
    _VISION_TIER.update({"t": mt, "v": v})
    return v


def vision_state():
    """worker = 独立视觉进程（SPINE_VISION_WORKER_PID）；inproc = 有明确依据的进程内档；unknown = 探不到。

    2026-12-13（债 observability-sample-failure-reports-healthy）：旧实现探不到时回
    `mode="inproc" / up=0`，把「没有依据」显示成「进程内档」，看板一片绿。现在三值口径
    （与 交接\\脊髓-指标口径.md 的 -1=未知 一致）：

      · mode="worker"   up=1   rss>=0  probe_ok=1  pid 在跑且非僵尸（真活着）
      · mode="worker"   up=0   rss=0   probe_ok=1  NoSuchProcess／僵尸／已退出（**明确不在**）
      · mode="inproc"   up=0   rss=0   probe_ok=1  env 或 视觉档位.json 明确写 inproc（回滚档）
      · mode="unknown"  up=-1  rss=-1  probe_ok=0  其余全部：缺 PID、psutil 不可用、PID 参数坏、
                                                  权限不足——**探不到，不是 inproc，也不是「没 worker」**

    worker 的存活与 RSS 每次最多查一次（0.5s TTL）；缓存键含档位提示，env/文件变了立刻重探。
    """
    try:
        pid_s = str(os.environ.get("SPINE_VISION_WORKER_PID") or "").strip()
    except Exception:
        pid_s = ""
    hint = _vision_mode_hint()
    key = pid_s + "|" + hint
    now = time.monotonic()
    with _PS_LOCK:
        if _VISION_CACHE["v"] is not None and _VISION_CACHE["pid"] == key and (now - _VISION_CACHE["t"]) < PSUTIL_TTL_S:
            return dict(_VISION_CACHE["v"])
        v = {"mode": "unknown", "up": -1, "rss_bytes": -1, "probe_ok": 0, "why": "no_evidence"}
        if hint == "inproc":
            v = {"mode": "inproc", "up": 0, "rss_bytes": 0, "probe_ok": 1, "why": "mode_inproc"}
        elif pid_s:
            _ps = None
            try:
                import psutil as _ps
            except Exception:
                _ps = None
            pid = None
            if _ps is not None:
                try:
                    pid = int(pid_s)
                except Exception:
                    pid = None
            if _ps is None:
                v = {"mode": "unknown", "up": -1, "rss_bytes": -1, "probe_ok": 0, "why": "psutil_missing"}
            elif pid is None:
                v = {"mode": "unknown", "up": -1, "rss_bytes": -1, "probe_ok": 0, "why": "pid_bad"}
            else:
                try:
                    p = _ps.Process(pid)
                    if p.is_running() and p.status() != "zombie":
                        v = {"mode": "worker", "up": 1, "rss_bytes": int(p.memory_info().rss),
                             "probe_ok": 1, "why": "alive"}
                    else:
                        v = {"mode": "worker", "up": 0, "rss_bytes": 0, "probe_ok": 1, "why": "not_running"}
                except _ps.NoSuchProcess:
                    v = {"mode": "worker", "up": 0, "rss_bytes": 0, "probe_ok": 1, "why": "no_such_process"}
                except Exception as e:      # AccessDenied / ZombieProcess / 其它探不了 → 未知
                    v = {"mode": "unknown", "up": -1, "rss_bytes": -1, "probe_ok": 0,
                         "why": repr(e)[:80]}
        _VISION_CACHE.update({"t": time.monotonic(), "pid": key, "v": v})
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


PROM_TYPES = ("counter", "gauge", "histogram", "summary")
_SAMPLE_RE = r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+\S+$'


def _m(L, name, typ, help_text, value=None, labels=None):
    """一条 gauge/counter 的完整三行（HELP / TYPE / 值）。**新代码一律走它**。

    2026-12-14（observability-handrolled-prometheus）：本文件有 53 处手写
    `L.append("# HELP ...")` + `L.append("# TYPE ...")` + 值行，写错一个（少了 TYPE、HELP 名与
    metric 名不一致、值里带空格）Prometheus 侧只是**静默不收**，本地看不出。这函数只管新代码；
    旧的手写三行不动（一次改 53 处风险高于收益），由 check_prom_shape() 事后兜。
    `labels` 给 {名: 值}，与 name 一起拼成 `name{k="v"}`。
    """
    if typ not in PROM_TYPES:
        raise ValueError("未知 metric 类型：%r" % (typ,))
    labels = dict(labels or {})
    series = name
    if labels:
        series += "{" + ",".join('%s="%s"' % (k, v) for k, v in labels.items()) + "}"
    L.append("# HELP %s %s" % (name, help_text))
    L.append("# TYPE %s %s" % (name, typ))
    if value is not None:
        L.append("%s %s" % (series, _bnum(value)))
    return series


def check_prom_shape(text):
    """校验一段 Prometheus 文本的形状。返回 dict，`ok` 为真表示没毛病。

    查六件事：①每条样本名都有 # HELP；②都有 # TYPE；③TYPE 是 counter/gauge/histogram/summary；
    ④# HELP 名与 # TYPE 名一致；⑤没有「有 HELP 却一条样本都没有」的孤儿声明；
    ⑥histogram 的 `le` 桶在文本里必须单调递增、且 `+Inf` 在最后（乱序或漏 +Inf 时 Prometheus
    会把整个直方图判无效——这是「静默丢」里最贵的一种，2026-12-14 补上）。

    刻意**不**查语义（单位、量纲、单调性），只查「Prometheus 会不会静默丢掉这一行」。
    """
    import re as _re
    helps, types, samples = {}, {}, []
    for ln in text.split("\n"):
        t = ln.strip()
        if not t or t.startswith("# !") or t.startswith("# step_"):
            continue
        if t.startswith("# HELP "):
            ps = t[7:].split(" ", 1)
            helps[ps[0]] = ps[1] if len(ps) > 1 else ""
        elif t.startswith("# TYPE "):
            ps = t[7:].split(" ", 1)
            types[ps[0]] = (ps[1].strip() if len(ps) > 1 else "")
        elif t.startswith("#"):
            continue
        else:
            m = _re.match(_SAMPLE_RE, t)
            if m:
                name = m.group(1)
                # 直方图派生名（_bucket/_sum/_count）算作基名的一条样本：
                # TYPE 行在样本行之前（Prometheus 要求），所以此刻 types 里已有基名。
                cand = _re.sub(r"_(bucket|sum|count)$", "", name)
                base = cand if (cand != name and types.get(cand) == "histogram") else name
                samples.append((name, base))
    miss_help, miss_type, bad_type, orphan = [], [], [], []
    for name, base in samples:
        if name not in helps and base not in helps:
            miss_help.append(name)
        if name not in types and base not in types:
            miss_type.append(name)
    for name, typ in types.items():
        if typ not in PROM_TYPES:
            bad_type.append("%s=%s" % (name, typ))
        if name not in helps:
            orphan.append(name + "(TYPE 无 HELP)")
    for name in helps:
        if name not in types:
            orphan.append(name + "(HELP 无 TYPE)")
    # ⑥ le 单调 + 末项 +Inf（只查 TYPE 声明为 histogram 的基名）
    bad_le = []
    for base, typ in types.items():
        if typ != "histogram":
            continue
        # 同一基名可能有多组（不同 seg/verb 标签），每一组各自是一条直方图序列——
        # 必须**按「除 le 以外的标签集」分组**分别检查，否则 A 组的 +Inf 后面接 B 组的 0.001
        # 会被误判成乱序（2026-12-14 首版就是这么误报的）。
        groups = {}
        for ln in text.split("\n"):
            t = ln.strip()
            if not t or t.startswith("#"):
                continue
            mm = _re.match(_SAMPLE_RE, t)
            if not mm or mm.group(1) != base + "_bucket":
                continue
            lm = _re.search(r'\ble="([^"]+)"', t)
            if not lm:
                continue
            lb = t[mm.end(1):lm.start()]
            key = _re.sub(r'\s*,\s*$', "", lb.replace("{", "").strip())
            groups.setdefault(key, []).append(lm.group(1))
        for key, les in groups.items():
            nums = []
            for v in les:
                if v == "+Inf":
                    nums.append(float("inf"))
                else:
                    try:
                        nums.append(float(v))
                    except ValueError:
                        bad_le.append("%s{%s} 桶上界不是数：%s" % (base, key, v))
                        nums = None
                        break
            if nums is None:
                continue
            if nums[-1] != float("inf"):
                bad_le.append("%s{%s} 末桶不是 +Inf（实为 %s）" % (base, key, les[-1]))
            for i in range(1, len(nums)):
                if nums[i] <= nums[i - 1]:
                    bad_le.append("%s{%s} le 非递增：%s 之后是 %s" % (base, key, les[i - 1], les[i]))
                    break
    uniq = lambda xs: sorted(set(xs))
    res = {"ok": False, "samples": len(samples), "help": len(helps), "type": len(types),
           "no_help": uniq(miss_help), "no_type": uniq(miss_type),
           "bad_type": uniq(bad_type), "orphan": uniq(orphan), "bad_le": uniq(bad_le), "note": ""}
    res["ok"] = not (res["no_help"] or res["no_type"] or res["bad_type"] or res["orphan"]
                     or res["bad_le"])
    return res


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
_STEP_STATE = {"off": 0, "hists": {}, "lines": 0, "new": 0, "parse_err": 0,
               "unknown": 0, "unknown_seen": {}, "last_err": "", "err": "", "path": _STEP_JSONL}
_STEP_LOCK = threading.Lock()


def step_histograms():
    """增量读 steps.jsonl → {seg: Histogram}。文件被轮转/截断时从头再来，不重复计。

    2026-12-13（债 observability-steps-text-seek-drift，P1）：**偏移与读取必须在同一个坐标系里**，
    所以这里是 `open(path, "rb")` 二进制读、自己按 b"\\n" 切行，`off` 累加 `len(raw)`（真实字节数，
    含行尾 \\r\\n），与 `f.seek(off)` 完全对齐。

    改前的错法（留作对照，别再写回去）：文本模式 `open(path, "r", encoding="utf-8")` + `f.seek(off)`，
    文本层已把 \\r\\n 折成 \\n，而 `off += len(ln.encode("utf-8"))` 记的是折行后的字节数 —— 每读一行
    少记 1 字节，偏移永远落后「已读行数」个字节。第二轮 scrape 起 seek 就落进行中间，切出来的残行
    JSONDecodeError 被 `except: continue` 吞掉，第三轮在同一位点再读一遍同一段尾巴：丢行、重计、
    解析失败全静默，15 段直方图照旧 /metrics 200。所以解析失败现在单独计数（parse_err →
    spine_steps_parse_error_total），不许再只留一行注释。

    st 字段：off=已消费到的真实字节偏移；lines=本次进程累计消费的完整行数（含坏行）；
    new=本轮新增行数（仅供自测/自查，不出口径）；parse_err=累计坏行（**只增**，文件轮转不清零）。
    """
    with _STEP_LOCK:
        st = _STEP_STATE
        for seg in STEP_SEGS:
            st["hists"].setdefault(seg, Histogram(_BUCKETS))
        st["new"] = 0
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
            with open(st["path"], "rb") as f:
                f.seek(st["off"])
                for raw in f:                         # 二进制迭代只按 b"\n" 切，不做换行折叠
                    if not raw.endswith(b"\n"):       # 半行（被强杀截断）留给下一轮，off 不前进
                        break
                    st["off"] += len(raw)             # 真实字节数，含行尾 \r\n —— 与 seek 同源
                    st["lines"] += 1
                    st["new"] += 1
                    ln = raw.rstrip(b"\r\n").decode("utf-8", "replace")   # CRLF：先剥 \r 再解码
                    if not ln.strip():                # 空行：不算失败，也不是一步
                        continue
                    try:
                        rec = json.loads(ln)
                    except Exception:
                        st["parse_err"] += 1
                        if not st["last_err"]:
                            st["last_err"] = "off=%d json %s" % (st["off"], ln[:120])
                        continue
                    seg = rec.get("seg") if isinstance(rec, dict) else None
                    if not isinstance(seg, dict):     # 合法 JSON 但不是一步 → 同样不能静默
                        st["parse_err"] += 1
                        if not st["last_err"]:
                            st["last_err"] = "off=%d no-seg %s" % (st["off"], ln[:120])
                        continue
                    for k, v in seg.items():
                        # 2026-12-14（observability-metrics-endpoint-does-etl）：白名单外的段名原来
                        # **静默丢弃**（既不进 other、也不报错），序列.py 新增一段就永远少一组读数。
                        # 现在落 other 并单独计数，另存首例，供 step_segs_drift() 对账。
                        dst = k if k in st["hists"] else "other"
                        if dst != k:
                            st["unknown"] += 1
                            if len(st["unknown_seen"]) < 32:
                                st["unknown_seen"][k] = st["unknown_seen"].get(k, 0) + 1
                        try:
                            st["hists"][dst].observe(float(v) / 1000.0)      # ms → s
                        except Exception:
                            pass
        except Exception as e:
            st["err"] = repr(e)[:200]
        return st["hists"]


def step_segs_drift():
    """白名单（STEP_SEGS）与 steps.jsonl 实测段名的差集：`{实测段名: 出现次数}`。

    2026-12-14：加这个是为了让「序列.py 新增一段、指标这边不知道」不再是静默事件——
    返回非空就说明 STEP_SEGS 该补一条（补之前那些读数都落在 other 里）。
    """
    with _STEP_LOCK:
        return {k: v for k, v in _STEP_STATE["unknown_seen"].items() if k not in STEP_SEGS}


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

    # 2026-12-13（债 observability-steps-text-seek-drift）：坏行与已消费行数各自出口径。
    # 这两个数只增不减（parse_err 连文件轮转都不清零），用来区分「真的没步」和「读丢了/读重了」。
    L.append("# HELP spine_steps_parse_error_total steps.jsonl 里无法当成一步的行数（只增；"
             "非空行不是合法 JSON，或 JSON 里没有 seg 对象都记在这里。>0 说明此刻直方图少计了行，别只看 200）")
    L.append("# TYPE spine_steps_parse_error_total counter")
    L.append("spine_steps_parse_error_total %d" % int(_STEP_STATE.get("parse_err") or 0))
    L.append("# HELP spine_steps_lines_total steps.jsonl 已被消费的完整行数（含解析失败的坏行；"
             "按真实字节偏移增量读，文件被轮转/截断时归零重来）")
    L.append("# TYPE spine_steps_lines_total counter")
    L.append("spine_steps_lines_total %d" % int(_STEP_STATE.get("lines") or 0))

    # 2026-12-14（observability-metrics-endpoint-does-etl）：白名单外的段名现在落 other 并在这里报数。
    # >0 就说明 序列.py 那边多了段名、STEP_SEGS 该补一条（补之前那些秒数都并进 other 了）。
    _unk = int(_STEP_STATE.get("unknown") or 0)
    L.append("# HELP spine_steps_unknown_seg_total 段名不在 STEP_SEGS 白名单里的样本数"
             "（已并入 other；>0 表示两边段名表该对账，见 指标.step_segs_drift()）")
    L.append("# TYPE spine_steps_unknown_seg_total counter")
    L.append("spine_steps_unknown_seg_total %d" % _unk)
    if _unk:
        _seen = sorted((_STEP_STATE.get("unknown_seen") or {}).items(), key=lambda kv: -kv[1])[:8]
        L.append("# step_metrics_unknown_seg_first %s" %
                 " ".join("%s=%d" % (k, v) for k, v in _seen).replace("\n", " ")[:200])

    if _STEP_STATE.get("err"):
        L.append("# step_metrics_error %s" % _STEP_STATE["err"])
    if _STEP_STATE.get("last_err"):
        L.append("# step_metrics_parse_error_first %s" % str(_STEP_STATE["last_err"]).replace("\n", " ")[:200])



def _event_spill_lines(L):
    """emit 的落盘开销（2026-12-14 债 events-emit-fsync-unmeasured）。

    为什么单独报：emit 是点击/打字/定位热路径的必经出口，一行一 fsync；它慢下来时
    「动作慢」和「盘慢」在别的指标里长得一样。这里给三个数：写了几行、累计/最坏耗时、
    失败与 noflush(变异档) 各几次——noflush 被谁打开也就能查了。
    """
    try:
        import 事件流 as _ev
        st = _ev.spill_stats()
    except Exception as e:
        L.append("# event_spill_error %s" % repr(e)[:200])
        return
    L.append("# HELP spine_events_spill_total 事件流落盘次数（emit 一行一写；含 fsync 与 noflush 两档）")
    L.append("# TYPE spine_events_spill_total counter")
    L.append("spine_events_spill_total %d" % int(st.get("n") or 0))
    L.append("# HELP spine_events_spill_fsync_total 其中走 fsync 的次数（动作账本硬要求）")
    L.append("# TYPE spine_events_spill_fsync_total counter")
    L.append("spine_events_spill_fsync_total %d" % int(st.get("fsync_n") or 0))
    L.append("# HELP spine_events_spill_noflush_total 其中 noflush 档（SPINE_EV_MUT=noflush）的次数；"
             ">0 说明有一行没落盘，续跑会看到断号")
    L.append("# TYPE spine_events_spill_noflush_total counter")
    L.append("spine_events_spill_noflush_total %d" % int(st.get("noflush_n") or 0))
    L.append("# HELP spine_events_spill_fail_total 落盘失败次数（写不进/盘满；事件流吞异常，只在这里看得见）")
    L.append("# TYPE spine_events_spill_fail_total counter")
    L.append("spine_events_spill_fail_total %d" % int(st.get("fail_n") or 0))
    L.append("# HELP spine_events_spill_ms_sum_total 落盘累计耗时（毫秒，含 os.write+fsync+close）")
    L.append("# TYPE spine_events_spill_ms_sum_total counter")
    L.append("spine_events_spill_ms_sum_total %.3f" % float(st.get("ms_sum") or 0.0))
    L.append("# HELP spine_events_spill_ms_max 单次落盘最坏耗时（毫秒，进程内最大值）")
    L.append("# TYPE spine_events_spill_ms_max gauge")
    L.append("spine_events_spill_ms_max %.3f" % float(st.get("ms_max") or 0.0))
    L.append("# HELP spine_events_spill_bytes_total 已写进盘的事件字节数")
    L.append("# TYPE spine_events_spill_bytes_total counter")
    L.append("spine_events_spill_bytes_total %d" % int(st.get("bytes") or 0))
    if st.get("mut"):
        L.append("# event_spill_mut %s" % st["mut"])


def render(core, version="", pid=0, vision=None, spine=None, lease=None, jsonline=None):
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
        # 债 observability-lock-snapshot-skew：三份窗口快照与上面的计数一次取齐；
        # 分位**只**从这三份快照算（不再各自 quantile() 二次取数），count 与 p95 同源。
        req_win = _req_win.snapshot()
        exec_win = _exec_win.snapshot()
        http_win = _http_win.snapshot()
    # 2026-12-14（observability-handrolled-prometheus 十二层）：这九个裸命名分位**刻意保留**，
    # 不是忘删——`_测试_指标_20261205.py:502-503` 的压测对账要读
    # `spine_http_request_duration_seconds_p50/_p95` 跟 CLI 侧自算的 p95 比（cli_p95 vs srv_p95）。
    # 删了它，那条「服务端 p95 是否超 LATENCY_P95_LIMIT_S」的对账就没有服务端读数了。
    # 与 histogram 的 `_bucket{le=…}` 并存：前者是「最近 256 次」的固定样本窗，后者是累计桶计数，
    # 两者口径不同（`check_prom_shape` 抓不住这类差异），读的人自己选。
    req_p50 = _rank(req_win, 0.50) or 0.0
    req_p95 = _rank(req_win, 0.95) or 0.0
    exec_p50 = _rank(exec_win, 0.50) or 0.0
    exec_p95 = _rank(exec_win, 0.95) or 0.0
    http_p50 = _rank(http_win, 0.50) or 0.0
    http_p95 = _rank(http_win, 0.95) or 0.0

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

    L.append("# HELP spine_core_psutil_ok psutil 是否可用（1=可用；0=缺失，rss/private/handles 记 -1=未知）")
    L.append("# TYPE spine_core_psutil_ok gauge")
    L.append("spine_core_psutil_ok %d" % int(ps.get("ok") or 0))

    # 2026-12-12 batch2 C2①：「字段采到了但采失败」也要有账——-1 只是当下值，累计失败看这里。
    # 2026-12-13 从 39cebfa 恢复（曾被 WIP 快照 2b8afe5 连带回退）。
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

    # 2026-12-14：exec 耗时原来只有裸命名 `_p50/_p95`（histogram_quantile 读不到），这里补标准形状；
    # request / http 两组早有 `_req_hist` / `_http_hist` 输出 `_bucket/_sum/_count`，**不要重复输出**
    # （同名基名同标签集出两组，`check_prom_shape` 的 le 单调检查会当场红）。
    for _name, _win in (("spine_exec_duration_seconds", _exec_win),):
        _bs = _win.buckets()
        if not _bs[-1][1]:
            continue
        L.append("# HELP %s 最近 %d 次耗时（秒），histogram 形状：le 为桶上界" % (_name, _win.cap))
        L.append("# 口径：本组 _bucket 是累计桶计数，histogram_quantile() 用这个；"
                 "上面 spine_exec_duration_seconds_p50/_p95 是最近 %d 次 nearest-rank，"
                 "样本稀疏时两者会给出不同的 p95（2026-12-14 十二层加的说明）" % _win.cap)
        L.append("# TYPE %s histogram" % _name)
        for _le, _c in _bs:
            L.append('%s_bucket{le="%s"} %d' % (_name, "+Inf" if _le is None else _bnum(_le), _c))
        L.append("%s_sum %s" % (_name, _num(_win.total())))
        L.append("%s_count %d" % (_name, _bs[-1][1]))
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

    # 2026-12-13（债 observability-sample-failure-reports-healthy）：第三条 {mode="unknown"} 专表
    # 「探不到」，并配 spine_vision_probe_ok（1=已确定为 inproc/worker，0=探不到）。unknown 时
    # worker_up / rss 报 -1（未知），不再拿 0 冒充「真没占用」。
    _vm = str(vs.get("mode") or "unknown")
    L.append("# HELP spine_vision_mode 视觉栈形态：inproc=模型在服务进程内（有明确依据的回滚档），"
             "worker=独立视觉进程，unknown=探不到（不是 inproc）")
    L.append("# TYPE spine_vision_mode gauge")
    L.append('spine_vision_mode{mode="inproc"} %d' % (1 if _vm == "inproc" else 0))
    L.append('spine_vision_mode{mode="worker"} %d' % (1 if _vm == "worker" else 0))
    L.append('spine_vision_mode{mode="unknown"} %d' % (1 if _vm == "unknown" else 0))

    _probe = vs.get("probe_ok")
    if _probe is None:
        # 上游没给 probe_ok（如 反射服务._vision_metrics_state 的 dict）时按形态反推：
        # 能报出 inproc/worker 就代表探测拿到了确定结论。
        _probe = 1 if _vm in ("inproc", "worker") else 0
    L.append("# HELP spine_vision_probe_ok 视觉档位探测是否拿到确定结论（1=已确定为 inproc 或 worker；"
             "0=探不到，此时 vision_mode{mode=\"unknown\"}=1、worker_up 与 rss 报 -1）")
    L.append("# TYPE spine_vision_probe_ok gauge")
    L.append("spine_vision_probe_ok %d" % (1 if int(_probe or 0) else 0))

    L.append("# HELP spine_vision_worker_up 独立视觉 worker 是否存活（1=活着；0=明确不在；-1=探不到（未知），"
             "不等于「没 worker」）")
    L.append("# TYPE spine_vision_worker_up gauge")
    L.append("spine_vision_worker_up %d" % int(vs.get("up") if vs.get("up") is not None else 0))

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
    _event_spill_lines(L)

    # 2026-12-08（节点 e4bdc0d8）：感官总线两条（事件计数 / 缓存字节），状态在 感官.py。
    # 2026-12-13（债 observability-sample-failure-reports-healthy）：降级时六 kind 与 cache_bytes 一律
    # **-1（未知）**、并出 spine_sense_metrics_up=0；# sense_metrics_error 注释保留，但不再作为唯一信号
    # （注释进不了告警表达式，旧实现因此一直「绿」）。成功供数时 up=1。
    _sense_ok = 0
    _sense_why = ""
    if _SENSE is not None:
        try:
            L.extend(_SENSE.metrics_lines())
            _sense_ok = 1
        except Exception as e:                     # pragma: no cover
            _sense_why = "render 失败：%s" % repr(e)[:200]
            _SENSE_ERR_STATE["n"] = int(_SENSE_ERR_STATE.get("n") or 0) + 1
            _SENSE_ERR_STATE["last"] = _sense_why
    else:
        _sense_why = "感官模块未加载：%s" % _SENSE_ERR
    if not _sense_ok:
        L.append("# sense_metrics_error %s" % _sense_why)
        L.append("# HELP spine_sense_events_total 感官总线累计事件数（按 kind：win/uia/screen/clip/file/error；"
                 "与 运行/感官/ring.jsonl 的行数同源，只增；-1=未知（感官模块没供数），不是零）")
        L.append("# TYPE spine_sense_events_total counter")
        for _k in ("win", "uia", "screen", "clip", "file", "error"):
            L.append('spine_sense_events_total{kind="%s"} -1' % _k)
        L.append("# HELP spine_sense_cache_bytes 感官模块当前缓存字节数（事件历史＋当前快照的序列化字节估算；"
                 "-1=未知（感官模块没供数），不是零）")
        L.append("# TYPE spine_sense_cache_bytes gauge")
        L.append("spine_sense_cache_bytes -1")
    L.append("# HELP spine_sense_metrics_up 感官总线指标是否由 感官.py 供数（1=供数；0=降级：六 kind 与 "
             "cache_bytes 记 -1=未知，原因见 # sense_metrics_error 注释）")
    L.append("# TYPE spine_sense_metrics_up gauge")
    L.append("spine_sense_metrics_up %d" % (1 if _sense_ok else 0))
    L.append("# HELP spine_sense_metrics_error_total 感官指标渲染失败的累计次数（只增；模块整体未加载不计入，"
             "那种情况看 spine_sense_metrics_up=0 与 sense_metrics_error 注释）")
    L.append("# TYPE spine_sense_metrics_error_total counter")
    L.append("spine_sense_metrics_error_total %d" % int(_SENSE_ERR_STATE.get("n") or 0))

    # 2026-12-14（service-events-jsonline-waiter-per-conn）：长连接面三条。真值在反射服务 _JL，
    # 经 jsonline= 传进来；传 None（老调用方）就整段不输出——不凭空报 0 冒充「没有连接」。
    if jsonline is not None:
        _j = jsonline or {}
        _j_known = "conns" in _j
        L.append("# HELP spine_jsonline_conns 当前长连接（8814 JSON-lines）连接数")
        L.append("# TYPE spine_jsonline_conns gauge")
        L.append("spine_jsonline_conns %d" % (int(_j.get("conns") or 0) if _j_known else -1))
        L.append("# HELP spine_jsonline_waiting 正在阻塞等终态的请求数（每行一个，等待期间占一条线程）")
        L.append("# TYPE spine_jsonline_waiting gauge")
        L.append("spine_jsonline_waiting %d" % (int(_j.get("waiting") or 0) if _j_known else -1))
        L.append("# HELP spine_jsonline_refused_total 因连接数到上限被 503 拒掉的次数（SPINE_JSONLINE_MAX_CONN 可调）")
        L.append("# TYPE spine_jsonline_refused_total counter")
        L.append("spine_jsonline_refused_total %d" % (int(_j.get("refused") or 0) if _j_known else -1))
        L.append("# HELP spine_jsonline_abandoned_total 客户端中途断开后弃等的次数（任务仍在队列里跑完）")
        L.append("# TYPE spine_jsonline_abandoned_total counter")
        L.append("spine_jsonline_abandoned_total %d" % (int(_j.get("abandoned") or 0) if _j_known else -1))
        if _j.get("max_conn"):
            L.append("# jsonline_max_conn %d" % int(_j.get("max_conn")))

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

    # 2026-12-14（observability-handrolled-prometheus 第三层）：出口前自检一次形状。
    # 不阻断（坏形状照样输出，Prometheus 忽略注释行），但把违规项写成注释留在正文里——
    # 这样「格式坏了」不用等人去跑测试，抓一次 /metrics 就看得见。SPINE_METRICS_SHAPE_CHECK=0 关闭。
    if os.environ.get("SPINE_METRICS_SHAPE_CHECK", "1") != "0":
        try:
            _r = check_prom_shape("\n".join(L))
            if not _r.get("ok"):
                _bad = {k: _r[k] for k in ("no_help", "no_type", "bad_type", "orphan", "bad_le")
                        if _r.get(k)}
                L.append("# shape_violation %s" % json.dumps(_bad, ensure_ascii=False)[:600])
        except Exception as _e:
            L.append("# shape_check_error %s" % str(_e)[:120].replace("\n", " "))

    return "\n".join(L) + "\n"
