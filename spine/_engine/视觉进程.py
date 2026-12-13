# 生成物，勿手改；源=工具/界面反射/视觉进程.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""视觉进程.py —— 视觉 worker：YOLO(图标) + OCR(文字) 跑在独立进程里，核心服务只通过回环 HTTP 问它。

【真源】本文里出现的默认值（3584MB、各秒数等）以代码内 `_SPEC` 表为准；本文与 `_SPEC` 不一致时以 `_SPEC` 为真。

为什么要有这个进程（2026-12-05，节点 069c0b31）：
  视觉栈是重量级、会崩、会吃显存的部分（GPU 档峰值实测 2.87GB）。和调度/锁/回执常驻在同一个
  进程里，模型一崩就把服务带走、模型一常驻就吃掉服务的内存预算。搬成独立进程后：
    - 进程边界就是故障边界：worker 崩了/被杀，核心服务照活，下一次 /vision 自动把它拉起来；
    - 空闲 --idle-exit 秒（默认 600）没有请求就退出，把内存/显存还给系统；
    - 核心服务默认路径根本不 import torch/模型（私有提交量目标 <300MB）。

用法：
  python 视觉进程.py [--port 8812] [--idle-exit 600] [--dev cpu|cuda] [--token-file 路径]
                    [--rss-budget 3584]
环境变量：SPINE_VISION_PORT / SPINE_VISION_DEV / SPINE_VISION_IDLE_EXIT / SPINE_VISION_TOKEN_FILE
          / SPINE_VISION_RSS_BUDGET（MB）

内存预算（2026-12-06，节点 1c753d90）：
  默认 3584MB（3.5GiB = CUDA 档实测峰值 3.12GB + 约 12% 余量，出处见 交接\脊髓-内存预算.md）；
  解析顺序 --rss-budget > SPINE_VISION_RSS_BUDGET > 视觉档位.json 的 rss_budget_mb > 3584；
  判据 max(私有提交, 工作集)——Windows 会裁工作集，只看 RSS 会把「已超」看成「很省」（设计文档 §6）；
  超限动作由 视觉档位.json 的 over_budget_action 选：downgrade（默认，cuda→cpu + 告警）/
  restart（本进程重启，10 分钟窗口最多 3 次 + 退避）/ alert（只告警）；已是 cpu 档无可降 → 只告警；
  计数与最近动作见 /metrics 的 spine_vision_rss_bytes / peak_bytes / budget_bytes /
  over_budget_total / last_action（名字按节点 spec 定，原有 worker_* 字段保留不动）。
默认档位 cpu（实测 CPU 档 p95 1545ms/峰值 2157MB，GPU 档 6057ms/2968MB，见 /metrics 与设计文档）。

端点（只绑 127.0.0.1）：
  GET  /health   免 token：ok/ready/pid/dev/rss/peak/idle_deadline/uptime/warmup_ms/inflight
  GET  /metrics  要 token：最小 Prometheus 文本（rss、peak、ready、dev{tier}、uptime、inflight、calls）
  POST /vision   要 token：请求体与核心 /vision 同字段（text|want, window_title, box, budget_ms, topk,
                 use_yolo），返回 视觉定位.locate 的原始结果 + via/dev/box/box_why

鉴权：复用 反射服务.py 的 token.txt；接受 `X-Spine-Token: <token>` 或 `Authorization: Bearer <token>`。
      token 文件每次请求现读（2s 缓存），核心换 token 后不用重启 worker。

单实例：端口占用时先探测已有 worker 的 /health（ok 且同端口）→ 直接退出 0，不抢端口。

退出：空闲计数由「最近一次请求」推进，只在无在飞请求时退出；退出前释放模型 + torch.cuda.empty_cache()，
      并把最后的 /metrics 状态写进日志（日志：本目录 视觉进程.log，可用 SPINE_VISION_LOG 覆盖）。
"""
import argparse
import json
import math
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# 2026-12-13（locate-token-policy-divergent P1）：凭据文件名/读法/认头/比较统一在 凭据.py。
import 凭据 as _凭据
# 2026-12-13（locate-vision-three-outlets P1）：回执形状/超时/失败分类统一在 视觉契约.py。
import 视觉契约 as VC
# 2026-12-13（sense-worker-private-io P1）：DPI 只问 坐标.py，单文件读写只问 落盘.py。
# 本文件不再有第二套 DPI 入口，也不再自己 open 任何落盘点。
import 坐标 as _坐标
import 落盘 as _落盘

# ==== DPI 感知：截图坐标与屏幕物理像素同一坐标系 ====
# 2026-12-13（sense-worker-private-io P1）：旧实现在这里自己调 shcore 的 DPI 接口（参数 2）
# ——那是同一台机器上的第二套 DPI 入口，核心与 worker 各设一次、各读回一套档位。
# 现在统一问 坐标.ensure_aware("pmv2")（幂等：重复调用只回报，返回**读回来**的 effective）。
# 失败不阻断启动：记下 requested/applied/effective/error，main() 里落一行日志。
try:
    _DPI = _坐标.ensure_aware("pmv2")
except Exception as _dpi_err:
    _DPI = {"requested": "pmv2", "applied": False, "effective": "unknown",
            "fallback": None, "error": "坐标.ensure_aware 不可用：%r" % (_dpi_err,)}

import ctypes
import ctypes.wintypes as wt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("SPINE_VISION_PORT") or 8812)

# ==== 混合架构：先把自己绑到 P 核 —— 必须在 import torch / onnxruntime 之前 ====
# 2026-12-05：核心拉起的 worker 会被调度到 E 核，且 torch/onnxruntime 按 20 个逻辑核开线程池，
# 实际只有 12 个 P 线程能跑，互相抢。绑到 P 核后预热 15 080ms → 4 468ms、p95 8035ms → 2165ms。
# 拿不到 P/E 信息时 _cpu_affinity 自己返回 0，这里保持默认行为，不影响启动。
_AFFINITY = {"mask": 0, "why": "未尝试"}
try:
    from _cpu_affinity import prefer_pcores as _prefer_pcores
    _am, _awhy = _prefer_pcores()
    _AFFINITY = {"mask": int(_am), "why": _awhy}
except Exception as _ae:
    _AFFINITY = {"mask": 0, "why": "绑核模块不可用：%s" % _ae}
IDLE_EXIT = float(os.environ.get("SPINE_VISION_IDLE_EXIT") or 600)
# 默认 CPU 档：2026-12-05 两档实测（同一命中语料 20 次，window 2582×1390）
#   GPU 档 p95 6057ms、worker 峰值 2968MB；CPU 档 p95 1545ms、峰值 2157MB。
# 为什么 CPU 反而快：OCR（RapidOCR/onnxruntime）本来就在 CPU 上跑，GPU 档只用上 YOLO 那 300ms，
# 却让 OCR 线程和 CUDA 上下文抢同一台机器的 CPU 与显存带宽。要 GPU 就用 --dev cuda / SPINE_VISION_DEV=cuda。
DEV = (os.environ.get("SPINE_VISION_DEV") or "cpu").strip().lower()
TOKEN_FILE = os.environ.get("SPINE_VISION_TOKEN_FILE") or os.path.join(BASE, "token.txt")
# 2026-12-13（locate-token-policy-divergent P1）：TOKEN_FILE 只在「显式指定」时才算唯一真源
# （环境变量 SPINE_VISION_TOKEN_FILE 或 --token-file）；否则交给 凭据.py 按候选顺序找
# （token.txt → legacy-token.txt），不再只认 token.txt 一个文件名。
_TOKEN_OVERRIDE = bool((os.environ.get("SPINE_VISION_TOKEN_FILE") or "").strip())
LOG_FILE = os.environ.get("SPINE_VISION_LOG") or os.path.join(BASE, "视觉进程.log")

_C_START = time.time()
_LOCK = threading.RLock()          # 一次只跑一张（同一份 CUDA 上下文不能被两个线程同时用）
_LOAD_LOCK = threading.Lock()      # 同一时刻只允许一次 load_models（启动加载 / 降档重载共用）

# ==== 固定推理线程（2026-12-07 fix-10，spec.md:22 判据的直接修法）====
# ThreadingHTTPServer 是「一个请求一个线程」，而 torch/onnxruntime 的线程局部池/arena 跟着线程走、
# 线程死了也不立刻还：实测同一份 locate()，主线程里跑 40 次 +0.10MB/次，改成每次新线程跑 60 次
# +4.41MB/次（worker 的 /vision 是 4.58MB/次，200 次 +65.77%）。所以推理一律投到这一条常驻线程上跑，
# 线程局部分配只付一次，不再随调用次数累加。
_INFER_Q = None
_INFER_T = None
_INFER_LOCK = threading.Lock()


def _infer_thread():
    """常驻推理线程：从队列取 (fn, slot) 跑完把结果/异常放进 slot。"""
    while True:
        fn, slot = _INFER_Q.get()
        if fn is None:
            return
        try:
            slot["r"] = fn()
        except BaseException as e:          # noqa: BLE001  异常原样回给调用线程
            slot["e"] = e
        finally:
            slot["done"].set()


def run_in_infer_thread(fn):
    """把推理投到固定线程上跑并等结果（异常原样抛回）。首用时懒启动，进程退出即随主线程结束。"""
    global _INFER_Q, _INFER_T
    with _INFER_LOCK:
        if _INFER_T is None or not _INFER_T.is_alive():
            import queue
            _INFER_Q = queue.Queue()
            _INFER_T = threading.Thread(target=_infer_thread, name="vision-infer", daemon=True)
            _INFER_T.start()
        q, t = _INFER_Q, _INFER_T
    slot = {"done": threading.Event(), "r": None, "e": None}
    q.put((fn, slot))
    slot["done"].wait()
    if slot["e"] is not None:
        raise slot["e"]
    return slot["r"]

_STATE = {
    "ready": False, "warmup_ms": None, "dev": DEV, "ocr_dev": None,
    "last_req": time.time(), "inflight": 0, "calls": 0, "peak_mb": 0.0,
    "why": "", "model": None, "loading": False, "ready_at": 0.0,
    "load_skipped_total": 0,
}

# ==== 内存采样（ctypes，不依赖 psutil；口径与 .tmp\probe_vision_footprint.py 一致）====
class _PMC(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_PMC), wt.DWORD]
_psapi.GetProcessMemoryInfo.restype = wt.BOOL


def mem_mb():
    """(PrivateMB, WorkingSetMB)"""
    p = _PMC()
    p.cb = ctypes.sizeof(_PMC)
    if not _psapi.GetProcessMemoryInfo(_k32.GetCurrentProcess(), ctypes.byref(p), p.cb):
        return 0.0, 0.0
    return p.PrivateUsage / 1048576.0, p.WorkingSetSize / 1048576.0


def _sampler():
    """峰值取 private 与 working set 的较大者（与探针同口径），100ms 一次。"""
    while True:
        try:
            pr, ws = mem_mb()
            m = max(pr, ws)
            if m > _STATE["peak_mb"]:
                _STATE["peak_mb"] = m
        except Exception:
            pass
        time.sleep(0.1)


# ==== 内存预算（2026-12-06，节点 1c753d90）====
# 为什么要有：worker 是唯一会吃大块的进程，之前只有峰值观测、没有上限——超了就一路吃下去，
# 核心只能事后从 /metrics 猜「刚才多少」。这里给 worker 一个明确判据、一个确定动作、一条可查计数。
# 判据取 max(私有提交, 工作集)：设计文档 §6 实测 Windows 会把空闲工作集裁掉（657MB 读成 8.5MB），
# 只看 RSS 会把「已经超了」看成「很省」；字段名仍按节点 spec 叫 rss_bytes，值是这个 max。
#
# 2026-12-13 P0 sense-growth-config-five-sources：同一组阈值曾在**五处各写一份**（模块常量 / _BUDGET
# 默认 dict / 视觉档位.json / CLI / env），main() 里的优先级解析还有三套写法（resolve_budget 循环、
# 内联 if 块、内联 _num 闭包）。fix-9 记下的漂移就是这种结构的后果：「这两个兜底曾与档位文件/文档不一致
# （120s/10 次 vs 60s/40 次）」；档位文件里的 drain_wait_s 更是死键（tier_cfg() 不返回它，永远读不到）。
# 现在全部由下面这一张 _SPEC 派生：
#   _SPEC → 模块常量（*_ = _d(...)）→ _BUDGET 初始 dict → resolve_cfg() 唯一解析循环（CLI > env > 文件 > 默认）。
# 改默认只改 _SPEC 一处；档位文件改值不必碰代码。
ACTIONS = ("none", "alert", "downgrade", "restart")
ACTION_CFGS = ("downgrade", "restart", "alert")

# key 既是 _BUDGET 的键，也是解析结果的键；file/cli/env 是该参数在三个外部来源里的名字。
# lo/hi 为闭区间；gt0=True 表示必须 > 0（预算/冷却的旧口径：0 与负数一律当没配）；
# cast=int 时先 float 再 int（"10.0" 也认）；legal 是枚举合法集（action 这类）。
_SPEC = {
    "budget_mb": dict(default=3584, lo=1, hi=1048576, cast=int, gt0=True,
                      file="rss_budget_mb", cli="rss_budget", env="SPINE_VISION_RSS_BUDGET"),
    "action_cfg": dict(default="downgrade", legal=ACTION_CFGS, file="over_budget_action"),
    "cooldown_s": dict(default=60.0, lo=0.0, hi=1e9, gt0=True, file="over_budget_cooldown_s"),
    "growth_action": dict(default="restart", legal=ACTION_CFGS + ("off",),
                          file="growth_action", cli="growth_action", env="SPINE_VISION_GROWTH"),
    "growth_pct": dict(default=8.0, lo=1.0, hi=1000.0, file="growth_pct"),
    "growth_cooldown_s": dict(default=60.0, lo=0.0, hi=86400.0, file="growth_cooldown_s"),
    "growth_max": dict(default=40, lo=0, hi=1000, cast=int, file="growth_max"),
    "growth_window_s": dict(default=1800.0, lo=60.0, hi=86400.0, file="growth_window_s"),
    "growth_min_age_s": dict(default=120.0, lo=0.0, hi=3600.0, file="growth_min_age_s"),
    "growth_warmup_s": dict(default=60.0, lo=0.0, hi=3600.0, file="growth_warmup_s",
                            cli="growth_warmup", env="SPINE_VISION_WARMUP"),
    "growth_stable_s": dict(default=300.0, lo=0.0, hi=3600.0, file="growth_stable_s"),
    "growth_freeze_max_s": dict(default=900.0, lo=60.0, hi=86400.0, file="growth_freeze_max_s"),
    "base_fallback_s": dict(default=12.0, lo=0.0, hi=3600.0, file="base_fallback_s"),
    "ready_wait_s": dict(default=float(VC.TIMEOUT_S["worker_ready"]), lo=0.0, hi=300.0,
                         file="ready_wait_s"),
    "drain_wait_s": dict(default=10.0, lo=0.0, hi=300.0, file="drain_wait_s"),
}


def _d(key):
    """spec 里该键的默认值——模块常量与 _BUDGET 初始值都从这里取，默认值只有一份。"""
    return _SPEC[key]["default"]


def _src_line(key, default=None):
    """把「优先级：本参数 > env 名 > 档位键 > 默认值」这句 help 文本按 _SPEC 拼出来。

    env 名、档位键名、默认值三样都不手抄：改 _SPEC 一处，--help 跟着变（review-batchC2 m3）。
    default 只改默认值的显示口径（例：60.0 想显示成 60）；不给就用 _SPEC 的 default。
    """
    spec = _SPEC[key]
    chain = ["本参数"]
    if spec.get("env"):
        chain.append(spec["env"])
    if spec.get("file"):
        chain.append("视觉档位.json 的 %s" % spec["file"])
    return "优先级：%s > 默认 %s" % (" > ".join(chain), _d(key) if default is None else default)


DEFAULT_BUDGET_MB = _d("budget_mb")   # 3.5GiB = CUDA 档实测峰值 3.12GB + 约 12% 余量（交接\脊髓-内存预算.md）
TIER_FILE = os.path.join(_HERE, "视觉档位.json")
RESTART_MAX = 3                   # 10 分钟窗口内最多重启 3 次，再多只告警（任何配置都不许无限重启）
RESTART_WINDOW_S = 600
RESTART_BACKOFF_S = (5, 15, 60)   # 第 1/2/3 次重启前等几秒
OVER_COOLDOWN_S = _d("cooldown_s")   # 同一超限状态里两个动作之间的最小间隔
READY_WAIT_S = _d("ready_wait_s")    # 降档/重启窗口内 /vision 等 ready 的上限，超时才回 503
GROWTH_PCT = _d("growth_pct")        # 长跑漂移回收阈值：相对本次生命期基线涨 ≥8% 即回收。
# 2026-12-06 fix-3（review-2 C2）：外部判据是「任意时刻采样涨幅 ≤10%」，回收阈值必须落在判据之下
# （8% + 5s 结算 + 1s 采样 ≈ 最多再涨 1.5pp，实测触发点 8.1% 时采样最大 9.4%），否则回收动作本身
# 就发生在越线之后（旧阈值 10% 实测触发 +10.1%，判据已被越过）。判据值仍由档位键 growth_pct 配置，
# 这里只是默认值；改大超过 10 等于让判据失去意义（测试 T12 会拦）。
GROWTH_CRITERION_PCT = 10.0       # 外部判据：任意时刻采样涨幅 ≤10%（交接\脊髓-内存预算.md）。阈值必须 < 它。
GROWTH_PCT_SAFE_MAX = 9.0         # 阈值上限（留 1pp 给「连击窗口 + 1s 采样」期间的继续上涨）


def growth_pct_cfg_ok(v):
    """配置的回收阈值是否落在判据之下（B1：阈值 < 10%，且留出连击窗口的余量）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return 0.0 < f <= GROWTH_PCT_SAFE_MAX


GROWTH_COOLDOWN_S = _d("growth_cooldown_s")   # 两次增长回收之间至少隔 60s
GROWTH_MAX = _d("growth_max")                 # 30 分钟窗口内最多回收 40 次（有上限，不许无限重启）
# fix-9（review-7 m1）：这两个兜底曾与档位文件/文档不一致（120s / 10 次 vs 60s / 40 次）。
# 档位文件读失败时运行值会掉到兜底，两边不一致等于"文档写着 60s、实际按 120s 跑"。
# 现在兜底 = _SPEC 默认 = 档位文件值 = 文档口径；改默认只改 _SPEC 一处。
GROWTH_WINDOW_S = _d("growth_window_s")
GROWTH_SETTLE_S = 20.0            # ready 后先稳定 20s 再取基线：5s 会落在加载爬坡段（fix-4 坑 F）
# 2026-12-07 fix-9（review-7 C1）：基线改成「预热后基线」。旧口径在 ready+settle 的**那一刻**取读数，
# 实测常落在模型还没驻满的冷启动低点（1040–1060MB），随后稳态爬到 1228–1469MB，被算成 +18%~+40%
# 的"增长"，于是每 65 秒左右抖一次重启。现在：ready 后再等 growth_warmup_s（默认 60s），窗口内
# 只记录判据最大值（稳态上沿）、**不做任何增长判定**；窗口结束把基线钉在这个上沿上，
# baseline_source 写 "warm"（旧行为写 "cold"）。窗口内不判、基线取上沿，冷点永远不会被当基线。
GROWTH_WARMUP_S = _d("growth_warmup_s")   # 档位键 growth_warmup_s；0=退回旧口径（cold 基线，测试用）
BASE_FALLBACK_S = _d("base_fallback_s")   # fix-4：请求连成一片（inflight 从不归零）时，ready 满这么久就先把
                                          # 基线定在「生命期最低点」，否则增长回收永远失明（档位键 base_fallback_s）
GROWTH_WARM_CALLS = 3             # 基线取「前 3 次识别」窗口内的判据值最大值（吸收首次推理的常驻抬升）
GROWTH_STREAK = 3                 # 连续 3 次 GROWTH_SAMPLE_S 采样都超阈值才动手（单次尖峰不算增长）
GROWTH_MIN_AGE_S = _d("growth_min_age_s")   # 基线要等 ready 后满 120s 才冻结（首次识别的常驻抬升落在这段里）
GROWTH_STABLE_S = _d("growth_stable_s")     # 基线最后一次「明显抬升」（>1%）后要静默这么久才冻结：抬起停住才算稳态
GROWTH_FREEZE_MAX_S = _d("growth_freeze_max_s")   # ready 后最长等这么久强制冻结（判据值一直缓慢上涨也不能永不冻结）
GROWTH_NOISE = 0.01               # 1% 以内的抬升只抬基线、不重置静默计时（避免采样噪声拖住冻结）
GROWTH_STATE_FILE = "视觉-增长状态.json"   # 增长动作历史（跨进程）：重启后冷却/次数上限继续生效
_JOURNAL = {"path": None}         # --growth-journal 覆盖（临时 worker 隔离用；None=GROWTH_STATE_FILE）
BIND_WAIT_S = 30.0                # 重启接管的子进程等旧进程释放端口的最长时间
# ==== 2026-12-06 fix-4（review-2 C1：增长回收改成「先停止接活，再动手」）====
# 旧做法（fix-3）：涨幅越线后仍要求 inflight==0 才动手；长跑时请求连成一片，inflight 几乎从不归零，
# 回收被无限推迟 → 越线后还一直涨（实测 max_sample 13.635%，基线 ready+5s 就冻结）。
# 新做法：越线立刻进入 draining（新到的 /vision 回 503 + Retry-After），再等 inflight 归零；
# 等 drain_wait_s 还排不空就强制回收（不许无限等）。采样间隔同步从 1s 提到 250ms，
# 让「越线 → 停止接活」之间的继续上涨从 ~1.5pp 压到 ~0.02pp（0.75s 连击窗口 × 爬坡速率）。
GROWTH_SAMPLE_S = 0.25            # 预算/增长采样间隔（fix-4：1s → 250ms）
DRAIN_WAIT_S = _d("drain_wait_s")  # draining 最长等 inflight==0 的秒数；到点强制回收（档位键 drain_wait_s）
DRAIN_LOCK_WAIT_S = 3.0           # 强制回收时等识别锁（_LOCK）的上限：拿不到就退服，进程退出一样还内存
DRAIN_RELOAD_S = 8.0              # 估算「预计 Zs 后恢复」用的重载基准（有实测 warmup_ms 就用实测）
# 以上 GROWTH_CRITERION_PCT / GROWTH_PCT_SAFE_MAX / GROWTH_SETTLE_S / GROWTH_WARM_CALLS / GROWTH_STREAK /
# GROWTH_NOISE / GROWTH_SAMPLE_S 是判据/口径常量，不参与五源配置（档位文件里没有它们的键，也没有
# CLI/env），改这里即全局生效——它们不进 _SPEC 是刻意的，别为了让表更整齐把它们变成可配置项。

_BUDGET = dict((k, v["default"]) for k, v in _SPEC.items())
_BUDGET.update({
    "budget_bytes": _BUDGET["budget_mb"] * 1048576,
    "budget_src": "default",
    "used_bytes": 0, "ws_bytes": 0, "private_bytes": 0,
    "over": False, "over_total": 0,
    "last_action": "none", "last_action_at": 0.0, "last_action_reason": "",
    "actions": [], "restarts": [],
    # 增长回收（2026-12-06 C1）：基线 = 本次生命期 ready 后首次稳定采样；重启/重载清零。
    "growth_base_min": 0,
    "growth_base_bytes": 0, "growth_base_at": 0.0,
    "growth_settle_max": 0,
    # fix-9：预热后基线（D1）与纯漂移诊断（D2）
    "baseline_source": "cold",     # cold=旧口径（settle 到点取点）｜warm=预热窗口上沿
    "growth_peak_pct": 0.0,        # 本生命期观测到的最大涨幅（off 模式下唯一产出）
    "growth_last_action": "none", "growth_last_at": 0.0, "growth_last_reason": "",
    "growth_count": 0, "growth_actions": [],
})
# 每个参数本次取自哪个来源（cli/env/file/default）：main() 里由 resolve_cfg() 填，供日志与自证脚本读。
_CFG_SRC = {}
_RESTART = {"pending": False, "at": 0.0, "reason": "", "force": False}
# fix-4 C1：draining 状态机。active 期间 /vision 立刻 503（带 Retry-After）；
# 每次回收（restart/downgrade/alert）都先经过它，动作落地后在进程内 release（restart 由新进程天然清零）。
_DRAIN = {"active": False, "firing": False, "since": 0.0, "deadline": 0.0,
          "pct": 0.0, "threshold": GROWTH_PCT, "reason": "", "action": "",
          "forced": False, "released_at": 0.0, "count": 0, "forced_count": 0, "last_at": 0.0}


def _cfg_from_spec(key, spec, raw):
    """把一个来源取到的原值按 spec 校验成 typed 值；不合法返回 (None, 原因)。

    空/NULL 一律当「这个来源没配」（原因空串，不记日志）——旧口径里空环境变量就表示没给。
    """
    if raw is None:
        return None, ""
    if spec.get("legal"):
        s = str(raw).strip().lower()
        if not s:
            return None, ""
        if s in spec["legal"]:
            return s, ""
        return None, "不在 %s 内" % (list(spec["legal"]),)
    txt = str(raw).strip()
    if txt == "":
        return None, ""
    try:
        v = int(float(txt)) if spec.get("cast") is int else float(txt)
    except (TypeError, ValueError):
        return None, "不是数字"
    if spec.get("gt0") and v <= 0:
        return None, "必须 > 0"
    if not (float(spec["lo"]) <= float(v) <= float(spec["hi"])):
        return None, "不在 [%s, %s] 内" % (spec["lo"], spec["hi"])
    return v, ""


def resolve_cfg(argv=None, environ=None, tc=None, log_fn=None):
    """唯一解析循环：CLI > env > 档位文件 > 默认。返回 (values, srcs)，两个 dict 的键都是 _SPEC 的键。

    非法值按来源逐个跳过、继续往下找（旧口径：CLI 非法静默跳过、文件非法记一行日志——两种都收在这里）。
    argv 是 argparse 的 namespace（按 spec["cli"] 取属性），tc 是 tier_cfg() 的返回。
    """
    environ = os.environ if environ is None else environ
    tc = tc or {}
    values, srcs = {}, {}
    for key, spec in _SPEC.items():
        chain = []
        if spec.get("cli"):
            chain.append(("cli", getattr(argv, spec["cli"], None) if argv is not None else None))
        if spec.get("env"):
            chain.append(("env", environ.get(spec["env"])))
        if spec.get("file"):
            chain.append(("file", tc.get(spec["file"])))
        val, src = None, "default"
        for cand_src, raw in chain:
            v, why = _cfg_from_spec(key, spec, raw)
            if v is not None:
                val, src = v, cand_src
                break
            if why and log_fn:
                log_fn("配置 %s=%r（来源=%s）%s，继续往下找" % (spec.get("file") or key, raw, cand_src, why))
        if val is None:
            val = spec["default"]
        values[key], srcs[key] = val, src
    return values, srcs


def resolve_budget(cli_mb=None, env_mb=None, file_mb=None, default_mb=DEFAULT_BUDGET_MB):
    """（保留旧接口）预算 MB 的取值：CLI > SPINE_VISION_RSS_BUDGET > 视觉档位.json > 默认。

    返回 (mb, src)，src ∈ {"cli","env","file","default"}；空/0/负数/非数字一律跳过继续往下找。
    实现已收敛到 _SPEC 的 budget_mb 条目——上面 resolve_cfg() 是同一份规则的通用版。
    """
    spec = _SPEC["budget_mb"]
    for raw, src in ((cli_mb, "cli"), (env_mb, "env"), (file_mb, "file")):
        v, _why = _cfg_from_spec("budget_mb", spec, raw)
        if v is not None:
            return int(v), src
    return int(default_mb), "default"


def judge_bytes(ws_bytes, private_bytes):
    """预算判据值 = max(工作集, 私有提交)。报告字段名仍叫 rss_bytes，值取这个 max。"""
    return max(int(ws_bytes or 0), int(private_bytes or 0))


def restart_plan(history, now, max_n=RESTART_MAX, window_s=RESTART_WINDOW_S, steps=RESTART_BACKOFF_S):
    """重启预算：窗口内已重启 max_n 次就不许再重启（只告警）；否则给出第 n+1 次的退避秒数。"""
    hist = [t for t in (history or []) if (float(now) - float(t)) < float(window_s)]
    n = len(hist)
    if n >= int(max_n):
        return {"allow": False, "in_window": n, "nth": n + 1, "wait_s": 0}
    return {"allow": True, "in_window": n, "nth": n + 1,
            "wait_s": float(steps[min(n, len(steps) - 1)])}


def decide_action(*, dev, action_cfg, now, last_action_at, cooldown_s=OVER_COOLDOWN_S, restart=None,
                  reason_prefix="over_budget", cooldown_reason="cooldown", restart_reason=None):
    """超限/增长时做什么：返回 (action, reason)，action ∈ {"none","alert","downgrade","restart"}。

    - downgrade（默认）：cuda 档真降成 cpu；已是 cpu 档无可降 → 只告警。
    - restart：受 restart_plan 的上限/退避约束，预算用完就只告警。
    - alert：只告警。
    - 同一超限态里两次动作间隔 ≥ cooldown_s，冷却中返回 "none"（不重复动手）。

    **2026-12-13 去重（sense-action-pick-dupe）**：这是「超限预算」与「增长回收」共用的唯一
    分支表。growth_step 尾段不再自己写一遍 downgrade/restart/alert 与冷却判定，改为带下面三个
    **可选**参数调用本函数——默认值就是改造前超限预算那一套（reason_prefix="over_budget"、
    cooldown_reason="cooldown"、restart_reason=None），既有调用方与文案一个字都不动。

    - reason_prefix：非 restart 三种结局的前缀，超限预算用 "over_budget"，增长回收用 "growth_reclaim"。
    - cooldown_reason：冷却中返回的 reason，超限预算 "cooldown"，增长回收 "growth_cooldown"。
    - restart_reason：restart 放行时的整段 reason；给了就用它（增长回收的文案带涨幅，
      由调用点按自己的 pct 拼），不给就按默认 "…:restart(nth=…,wait=…s)"。
    """
    if last_action_at and (float(now) - float(last_action_at)) < float(cooldown_s):
        return "none", cooldown_reason
    prefix = str(reason_prefix or "over_budget")
    cfg = str(action_cfg or "downgrade").strip().lower()
    if cfg not in ACTION_CFGS:
        cfg = "downgrade"
    if cfg == "downgrade":
        if str(dev or "").lower() == "cuda":
            return "downgrade", prefix + ":cuda->cpu"
        return "alert", prefix + ":already_cpu"
    if cfg == "restart":
        rp = restart or {"allow": True, "wait_s": 0.0, "nth": 1, "in_window": 0}
        if not rp.get("allow"):
            return "alert", prefix + ":restart_capped(in_window=%s)" % (rp.get("in_window"),)
        if restart_reason:
            return "restart", str(restart_reason)
        return "restart", prefix + ":restart(nth=%s,wait=%ss)" % (rp.get("nth"), int(rp.get("wait_s") or 0))
    return "alert", prefix + ":alert_only"


def budget_step(st, *, ws_bytes, private_bytes, now, dev, apply_action=None):
    """喂一次内存采样，推进「超限态 / 计数 / 动作」。返回 (action, reason)。

    st 就是 _BUDGET 那种 dict；apply_action(action, reason, plan) 用来真正执行（降档/重启），
    测试里传 None 就只走状态机。只锁不变量：used=max(ws,private)、over_total 只增、
    last_action 只取 ACTIONS、已是 cpu 档不再降档、重启受 restart_plan 上限约束。
    """
    used = judge_bytes(ws_bytes, private_bytes)
    st["ws_bytes"] = int(ws_bytes or 0)
    st["private_bytes"] = int(private_bytes or 0)
    st["used_bytes"] = used
    budget = int(st.get("budget_bytes") or 0)
    over = budget > 0 and used > budget
    if over and not st.get("over"):
        st["over_total"] = int(st.get("over_total") or 0) + 1   # 只数「进入超限」的次数（单调）
    st["over"] = bool(over)
    if not over:
        return "none", ""
    plan = None
    if str(st.get("action_cfg") or "").lower() == "restart":
        plan = restart_plan(st.get("restarts") or [], now)
    action, reason = decide_action(dev=dev, action_cfg=st.get("action_cfg"), now=now,
                                   last_action_at=st.get("last_action_at") or 0.0,
                                   cooldown_s=float(st.get("cooldown_s") or OVER_COOLDOWN_S),
                                   restart=plan)
    if action == "none":
        return "none", reason
    st["last_action"] = action if action in ACTIONS else "alert"
    st["last_action_at"] = float(now)
    st["last_action_reason"] = reason
    acts = st.setdefault("actions", [])
    acts.append({"at": round(float(now), 3), "action": action, "reason": reason,
                 "used_bytes": used, "budget_bytes": budget})
    if len(acts) > 50:
        del acts[:-50]
    if action == "restart":
        st.setdefault("restarts", []).append(float(now))
    if callable(apply_action):
        try:
            apply_action(action, reason, plan or {})
        except Exception as e:
            log("执行超限动作 %s 失败：%r" % (action, e))
    return action, reason


def growth_baseline(st, *, used_bytes, now, ready, loading, inflight, ready_at,
                    calls=0, settle_s=GROWTH_SETTLE_S):
    """给本次生命期定基线：ready、不在加载、无在飞请求、且 ready 已稳定 settle_s 秒。

    基线取「前 GROWTH_WARM_CALLS 次识别窗口内判据值的最大值」，之后冻结——首次推理会把
    判据值抬升几百 MB（torch 缓存常驻），若拿空闲前的值当基线，每次识别后都会误判成「增长」
    并触发 restart。重载/重启会清零（load_models 里做）。
    冻结条件：ready 满 growth_min_age_s、识别 ≥ GROWTH_WARM_CALLS、且基线最后一次明显抬升后静默
    growth_stable_s（默认 300s）；或 ready 后满 growth_freeze_max_s（默认 900s）强制冻结。
    返回 True 表示「这一次基线刚定下/刚更新」。
    """
    used = int(used_bytes or 0)
    if not ready or loading:
        return False
    # ==== 2026-12-07 fix-9（review-7 C1 / 指挥者 D1）：预热窗口不做判定 ====
    # 窗口 = [ready_at, ready_at+growth_warmup_s)。窗口内只把判据最大值记进 growth_settle_max，
    # 既不落基线也不冻结——这就是「冷启动低点不能当基线」的实现点：基线取窗口上沿（稳态），
    # 不取窗口里某一次采样（旧口径恰好取到 1040–1060MB 的冷点，埋了 +18%~+40% 的伪增长）。
    warmup_s = float(st.get("growth_warmup_s") or 0.0)
    in_warmup = bool(ready_at) and warmup_s > 0.0 and \
        (float(now) - float(ready_at)) < warmup_s
    if in_warmup:
        if used > int(st.get("growth_settle_max") or 0):
            st["growth_settle_max"] = used
        lo = int(st.get("growth_base_min") or 0)
        if not lo or used < lo:
            st["growth_base_min"] = used
        st["growth_gate"] = "warmup(%.0f/%.0fs)" % (float(now) - float(ready_at), warmup_s)
        return False
    # 预热窗口刚结束：把基线钉在窗口内的判据最大值（没有样本就用当前值）并直接冻结——
    # 窗口已经覆盖了加载爬坡与首次推理的常驻抬升，再走「静默 300s 才冻结」只会把稳态等成基线上移。
    if warmup_s > 0.0 and ready_at and not int(st.get("growth_base_bytes") or 0):
        base_warm = int(st.get("growth_settle_max") or 0) or used
        st["growth_base_bytes"] = max(base_warm, used)
        st["growth_base_at"] = float(now)
        st["growth_frozen"] = True
        st["growth_streak"] = 0
        st["baseline_source"] = "warm"
        st["growth_gate"] = "warm_baseline"
        return True
    if warmup_s > 0.0 and int(st.get("growth_base_bytes") or 0):
        # warm 基线已定：不再回抬、不再重算，冻结由上面那一步直接给出。
        st["baseline_source"] = "warm"
        if st.get("growth_frozen"):
            return False
    if not int(st.get("growth_base_bytes") or 0):
        # 2026-12-06 fix-4（C4 端到端复测发现）：旧代码只要 inflight>0 就整段跳过，于是「请求连成一片」
        # 时基线永远定不下来（/health.growth_base_bytes 恒 0），增长回收彻底失明——实测连续直打 8812
        # 三分钟，rss 1738MB→2336MB，一次判据都没算过。现在：ready 期间无条件记录「生命期最低点」，
        # 没有基线且 ready 已满 base_fallback_s（默认 12s）就先把基线定在这个最低点上，
        # 口径不变（基线仍是「ready 之后的低点」），只是不再依赖「恰好有空闲」。
        lo = int(st.get("growth_base_min") or 0)
        if not lo or used < lo:
            st["growth_base_min"] = used
        # 2026-12-07 fix-4（长跑 longrun33 发现：坑 F）：只按「settle 到点那一刻」的读数定基线，会定在
        # 「加载刚完、模型还没驻满」的低点上——实测重启后基线 1041MB，两秒后 1272MB（判据 +22.2%）、
        # 六秒后 1455MB（+39.8%），涨幅全是启动爬坡的伪影（temp\longrun33-journal.log 03:01:04–03:01:16）。
        # 现在记「ready 之后 settle 窗口内的判据最大值」growth_settle_max，落基线时取它，
        # 口径不变（仍是 ready 之后的低点，只是低点改取窗口上沿），吸收整段启动抬升。
        sm = int(st.get("growth_settle_max") or 0)
        if used > sm:
            st["growth_settle_max"] = used
    # 兜底窗口不能早于 settle 窗口：否则会在启动爬坡段就落基线（坑 F 的同一个坑）。
    fb_s = max(float(st.get("base_fallback_s") or BASE_FALLBACK_S), float(settle_s))
    blind = bool(ready_at) and (float(now) - float(ready_at)) >= fb_s
    if int(inflight or 0) > 0:
        if not (blind and not int(st.get("growth_base_bytes") or 0)):
            return False
        used = int(st.get("growth_settle_max") or 0) or int(st.get("growth_base_min") or used)
    if ready_at and (float(now) - float(ready_at)) < float(settle_s):
        return False
    # 2026-12-06（fix-1 复测发现）：只按「前 3 次识别」冻结太早——首次识别后还有一段常驻抬升，
    # 一轮识别完就冻结会把 1052→1165MB 这种台阶算成「增长」，restart 完又是同一个台阶，变成
    # 每 70s 重启一次的抖动。所以冻结要同时满足：识别次数够 + ready 已满 growth_min_age_s。
    min_age = float(st.get("growth_min_age_s") or GROWTH_MIN_AGE_S)
    aged = bool(ready_at) and (float(now) - float(ready_at)) >= min_age
    if not int(st.get("growth_base_bytes") or 0):
        st["growth_base_bytes"] = used
        st["growth_base_at"] = float(now)
        # fix-9：预热窗口关掉时走的就是这条老路（基线=settle 到点取点），来源标 cold。
        st["baseline_source"] = "cold"
        # 2026-12-06（fix-2 复测发现）：首次采样就冻结会把之后 5–6 分钟的常驻抬升算成「增长」
        # （2001MB 冻结 → 2254MB → +12.6% → restart；重启后同一条曲线，2–3 分钟一刀）。
        # 所以首次只定基线值，冻结统一走下面的「静默/强制」判定。
        st["growth_frozen"] = False
        st["growth_streak"] = 0
        return True
    if st.get("growth_frozen"):
        return False
    base0 = int(st["growth_base_bytes"])
    moved = False
    # 2026-12-06 fix-4（长跑 longrun31 复盘）：**基线只许在前 GROWTH_WARM_CALLS 次识别内抬**。
    # 旧代码无条件 `if used > base0: 抬基线 + 清 streak`，于是基线变成 rss 的高水位影子——
    # 实测 base_bytes 与 rss_bytes 每 250ms 同步上抬（1299MB→1581MB，涨幅恒 0.3%），
    # 「相对基线的生命期增长」永远测不到；能动手的只有某几次分配尖峰（11%–62% 随机）。
    # 这与 docstring/交接文档写的口径（「取前 3 次识别的最大值，之后冻结」）也不符。
    # 现在按文档口径：warm 窗口内取最大值，之后只冻结、不再回抬。
    warm = int(calls or 0) < GROWTH_WARM_CALLS
    if warm and used > base0:
        st["growth_base_bytes"] = used
        st["growth_streak"] = 0
        if used > base0 * (1.0 + GROWTH_NOISE):
            st["growth_base_at"] = float(now)
        moved = True
    stable_s = float(st.get("growth_stable_s") or GROWTH_STABLE_S)
    max_s = float(st.get("growth_freeze_max_s") or GROWTH_FREEZE_MAX_S)
    quiet = (float(now) - float(st.get("growth_base_at") or 0.0)) >= stable_s  # 仅诊断用（日志口径）
    forced = bool(ready_at) and (float(now) - float(ready_at)) >= max_s
    # 冻结：warm 窗口结束 + ready 满 growth_min_age_s 即冻结（基线已不再上抬，静默/强制只是兜底
    # 兜住「warm 窗口内识别数一直不足」的极端情况）。
    if aged and (int(calls or 0) >= GROWTH_WARM_CALLS or forced):
        st["growth_frozen"] = True
        return True
    return moved


def growth_step(st, *, used_bytes, now, dev, ready, loading, inflight, apply_action=None):
    """增长回收：相对本次生命期基线涨 ≥ growth_pct% 时给出动作（返回 (action, reason, pct)）。

    触发条件（缺一不可）：
      ready、不在 loading、已有基线、当前未处于超限态（超限归 budget_step 管）、
      涨幅 ≥ growth_pct、连续 GROWTH_STREAK 次采样越线、冷却已过、窗口内动作次数未到上限。
    **2026-12-06 fix-4（C1）**：inflight 不再是决策条件——旧代码要求 inflight==0 才动手，长跑时请求
    连成一片，回收被无限推迟，越线后内存继续涨（实测 13.635%）。现在照常决策，由调用方先进
    draining（停止接新活）再等 inflight 归零（drain_tick），排不空就走强制回收。
    动作取档位文件 growth_action（downgrade/restart/alert，默认 restart）；downgrade 在 cpu 档
    退化为 alert（无可降），restart 走既有 _schedule_restart（受重启上限/退避约束）。
    growth_action="off"（fix-9/D2）：只算涨幅并写 growth_peak_pct/growth_last_pct，返回 none，
    不碰冷却/窗口/计数、不进 draining——用于「单进程连续跑 30 分钟到底涨多少」的纯漂移观测。
    """
    base = int(st.get("growth_base_bytes") or 0)
    used = int(used_bytes or 0)
    if base <= 0 or not ready or loading:
        return "none", "", 0.0
    if st.get("over"):
        return "none", "over_budget", 0.0
    pct = (used - base) * 100.0 / float(base)
    # fix-9（D2）：涨幅峰值既是纯漂移诊断的唯一产出，也是所有模式下的披露口径（含峰）。
    st["growth_peak_pct"] = round(max(float(st.get("growth_peak_pct") or 0.0), pct), 2)
    if str(st.get("growth_action") or _d("growth_action")).strip().lower() == "off":
        # 只观测不动作：记涨幅就返回，不碰冷却/窗口/动作计数，也不进 draining。
        # 用途：回答「单进程连续跑 30 分钟到底涨多少」——这条数不能有机制掺进来。
        st["growth_last_pct"] = round(pct, 2)
        st["growth_gate"] = "growth_off"
        return "none", "growth_off:+%.2f%%" % pct, pct
    if pct < float(st.get("growth_pct") or GROWTH_PCT):
        st["growth_streak"] = 0
        return "none", "", pct
    # 持续性：连续 GROWTH_STREAK 次采样都超阈值才动手，单次推理尖峰不算增长
    st["growth_streak"] = int(st.get("growth_streak") or 0) + 1
    if int(st["growth_streak"]) < GROWTH_STREAK:
        return "none", "growth_streak(%d/%d)" % (int(st["growth_streak"]), GROWTH_STREAK), pct
    win = float(st.get("growth_window_s") or GROWTH_WINDOW_S)
    hist = [t for t in (st.get("growth_actions") or []) if (float(now) - float(t)) < win]
    st["growth_actions"] = hist
    # 冷却也要认「上一代进程」做过的动作（历史文件里带过来的时间戳）
    last = max([float(st.get("growth_last_at") or 0.0)] + [float(t) for t in hist])
    if last and (float(now) - last) < float(st.get("growth_cooldown_s") or GROWTH_COOLDOWN_S):
        return "none", "growth_cooldown", pct
    if len(hist) >= int(st.get("growth_max") or GROWTH_MAX):
        return "none", "growth_capped(in_window=%d)" % len(hist), pct
    cfg = str(st.get("growth_action") or _d("growth_action")).strip().lower()
    if cfg not in ACTION_CFGS:
        cfg = "restart"
    # ==== 2026-12-13 去重（sense-action-pick-dupe / P1）====
    # 这里原来有一份与 decide_action 逐字同构的分支表（downgrade→cuda 才降档否则告警、
    # restart→重启、其余告警），改一处漏一处：预算超限与增长回收在 cpu 档上会做出不同动作。
    # 现在共用同一张表：档位/冷却/restart 放行判法都只剩 decide_action 一份。
    # 三个可选参数把「增长回收」的文案与原行为钉住（返回形状、字段名、日志文案一字未改）：
    #   非 restart 前缀 growth_reclaim（原 "growth_reclaim:cuda->cpu"/":already_cpu"/":alert_only"），
    #   冷却 reason growth_cooldown（原样），restart reason 仍由本函数按 pct 拼。
    # last 已在上面按「本代 + 历史文件」取过最大值，冷却在上面先判过一次；这里再传一遍是让
    # 冷却判定也走同一个函数（同一条件、同一结果，不会重复动手）。
    action, reason = decide_action(
        dev=dev, action_cfg=cfg, now=now, last_action_at=last,
        cooldown_s=float(st.get("growth_cooldown_s") or GROWTH_COOLDOWN_S),
        reason_prefix="growth_reclaim", cooldown_reason="growth_cooldown",
        restart_reason="growth_reclaim:+%.1f%%>=%.0f%%"
                       % (pct, float(st.get("growth_pct") or GROWTH_PCT)))
    st["growth_last_action"] = action
    st["growth_last_at"] = float(now)
    st["growth_last_reason"] = reason
    st["growth_count"] = int(st.get("growth_count") or 0) + 1
    st["growth_streak"] = 0
    st["growth_last_pct"] = round(pct, 2)
    # 2026-12-07 fix-4：这里不再往 growth_actions 追加时间戳——唯一写入点是
    # _growth_hist_record()（_budget_watch 决策后调用一次）。旧版两处都写，
    # 一次回收记两条，5 次回收就把 growth_max=10 的窗口填满，于是 02:17:56
    # 之后 22 分钟「涨幅 165% 却零动作」（temp\longrun32-journal.log）。
    if callable(apply_action):
        try:
            apply_action(action, reason, {})
        except Exception as e:
            log("执行增长回收 %s 失败：%r" % (action, e))
    return action, reason, pct


# ==== 2026-12-06 fix-4（C1）：draining 状态机（纯函数，便于单测）====
def drain_enter(st, *, pct, now, wait_s=DRAIN_WAIT_S, threshold=GROWTH_PCT,
                action="restart", reason=""):
    """进入 draining：从这一刻起新到的 /vision 一律 503，最多等 wait_s 秒 inflight 归零。

    返回 True=本次真的进入（已在 draining 里不重复进入，避免同一波涨幅把 deadline 反复续上）。
    """
    if st.get("active"):
        return False
    st.update({"active": True, "firing": False, "since": float(now),
               "deadline": float(now) + max(0.0, float(wait_s)),
               "pct": round(float(pct), 2), "threshold": float(threshold),
               "reason": str(reason), "action": str(action), "forced": False})
    return True


def drain_tick(st, *, now, inflight, loading):
    """draining 里推进一格：'idle'（没在 draining）| 'wait' | 'fire'（已排空）| 'force'（超时）。"""
    if not st.get("active"):
        return "idle"
    if st.get("firing"):
        return "wait"
    if int(inflight or 0) == 0 and not loading:
        return "fire"
    if float(now) >= float(st.get("deadline") or 0.0):
        return "force"
    return "wait"


def drain_release(st, *, now, forced=False):
    """解除 draining（动作已落地 / 新生命期重载）。forced=True 记一笔强制回收计数。"""
    if forced:
        st["forced_count"] = int(st.get("forced_count") or 0) + 1
    st.update({"active": False, "firing": False, "released_at": float(now),
               "forced": bool(forced)})
    return st


def drain_eta_s(st, *, now, warmup_ms=None):
    """预计多少秒后恢复：剩余排空时间 + 一次重载/重启的耗时（有实测 warmup 就用实测）。"""
    left = max(0.0, float(st.get("deadline") or 0.0) - float(now))
    try:
        reload_s = float(warmup_ms) / 1000.0
    except (TypeError, ValueError):
        reload_s = 0.0
    if not (2.0 <= reload_s <= 90.0):
        reload_s = DRAIN_RELOAD_S
    return max(1, int(math.ceil(left + reload_s)))


def drain_retry_after(st, *, now, warmup_ms=None):
    """HTTP Retry-After 秒数 = drain_eta_s（整数秒，至少 1）。"""
    return drain_eta_s(st, now=now, warmup_ms=warmup_ms)


def drain_body(st, *, now, dev=None, warmup_ms=None, pid=None):
    """draining 期间的 503 响应体：写清涨幅、阈值、预计恢复秒数（口径与 /health 一致）。"""
    pct = float(st.get("pct") or 0.0)
    thr = float(st.get("threshold") or GROWTH_PCT)
    ra = drain_retry_after(st, now=now, warmup_ms=warmup_ms)
    msg = ("增长回收中：内存涨幅 %.1f%%（阈值 %.0f%%），预计 %ds 后恢复" % (pct, thr, ra))
    return {"ok": False, "matches": [], "ready": True, "ms": 0, "waited_ms": 0,
            "via": "worker", "worker_pid": int(pid) if pid else os.getpid(), "dev": dev,
            "draining": True, "drain_action": str(st.get("action") or ""),
            "drain_since": round(float(st.get("since") or 0.0), 3),
            "growth_pct_now": round(pct, 2), "drain_trigger_pct": round(pct, 2),
            "drain_threshold_pct": thr, "retry_after_s": ra,
            # 2026-12-13：失败回执补 why/cls（上层按 cls 决定重试，不用解析中文）
            "why": msg, "cls": "unreachable", "err": msg}


def growth_reset_lifetime(st):
    """新生命期：清零增长基线/连击/冻结，并解除 draining（同进程重载也必须解除）。"""
    st.update({"growth_base_bytes": 0, "growth_base_at": 0.0, "growth_streak": 0,
               "growth_frozen": False, "growth_last_pct": None,
               "growth_base_min": 0, "growth_settle_max": 0})
    drain_release(_DRAIN, now=time.time(), forced=False)
    _DRAIN.update({"pct": 0.0, "reason": "", "action": "", "deadline": 0.0})
    return st


def growth_hist_prune(hist, now, window_s=GROWTH_WINDOW_S):
    """只留窗口内的动作时间戳（跨进程也用这一份口径）。"""
    return [float(t) for t in (hist or []) if (float(now) - float(t)) < float(window_s)]


def growth_hist_load(path=None):
    """读增长动作历史（跨进程）。重启会换新进程，冷却/次数上限必须跟着文件走，否则新进程
    立刻又能「首个 +10%」再重启一次，变成重启风暴（2026-12-06 复测实测 70s 一轮）。

    2026-12-13（sense-worker-private-io P1）：读法经 落盘.read_json（编码/BOM/失败原因在那里），
    这里只留「dict 取 actions、非 list 当空」这一层业务口径。
    """
    p = path or _JOURNAL.get("path") or os.path.join(_HERE, GROWTH_STATE_FILE)
    j, _why = _落盘.read_json(p, None)
    if isinstance(j, dict):
        j = j.get("actions") or []
    if not isinstance(j, list):
        return []
    try:
        return [float(x) for x in j if isinstance(x, (int, float))]
    except Exception:
        return []


def growth_hist_save(hist, path=None):
    """原子写增长动作历史（tmp → os.replace）；失败返回 False，原文件保持上一次的完整内容。

    2026-12-13（sense-worker-private-io P1）：tmp+replace 只在 落盘.write_json_atomic 里写一次，
    本函数只负责「留哪些行、写什么字段」。
    """
    p = path or _JOURNAL.get("path") or os.path.join(_HERE, GROWTH_STATE_FILE)
    try:
        payload = {"actions": [round(float(t), 3) for t in list(hist)[-50:]],
                   "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    except Exception as e:
        log("写增长状态文件失败（忽略）：%r" % (e,))
        return False
    ok, why = _落盘.write_json_atomic(p, payload)
    if not ok:
        log("写增长状态文件失败（忽略）：%s" % (why,))
    return bool(ok)


def tier_cfg():
    """读 视觉档位.json 的预算相关键（读不到就给空值，不影响 worker 起来）。"""
    # 键清单必须与 _SPEC 的 file= 一一对应：旧版手写白名单漏了 drain_wait_s / growth_stable_s /
    # growth_freeze_max_s / base_fallback_s，档位文件里写了也读不到（drain_wait_s 就是死键）。
    # 2026-12-13（sense-worker-private-io P1）：**白名单仍在原处**（保留「拼错的键读不到」这条拦截），
    # 只把「怎么读这个文件」交给 落盘.read_json（utf-8-sig 与失败原因都在那一处）。
    out = {"rss_budget_mb": None, "over_budget_action": "", "over_budget_cooldown_s": None,
           "ready_wait_s": None, "drain_wait_s": None, "growth_action": "", "growth_pct": None,
           "growth_cooldown_s": None, "growth_max": None, "growth_window_s": None,
           "growth_min_age_s": None, "growth_warmup_s": None, "growth_stable_s": None,
           "growth_freeze_max_s": None, "base_fallback_s": None}
    j, _why = _落盘.read_json(TIER_FILE, None)
    if isinstance(j, dict):
        for k in out:
            if k in j:
                out[k] = j.get(k)
    return out


def _downgrade_to_cpu(reason):
    """cuda → cpu 真降档：改 env、放掉模型、同进程重载（不重启服务、不断 /vision 端口）。

    串行化（2026-12-06 C4）：持 _LOCK 做「释放 + 重载」；拿锁前先看 inflight==0 且不在 loading，
    拿锁后再核一遍。这样启动加载与降档重载不会各跑一份 load_models（旧日志 22:00:28 的两行并存）。
    """
    global DEV
    if str(_STATE.get("dev") or DEV).lower() == "cpu":
        log("超限降档跳过：当前已是 cpu 档（%s）" % reason)
        return False
    if int(_STATE.get("inflight") or 0) > 0:
        log("超限降档推迟：inflight=%d，等在飞请求结束（%s）" % (int(_STATE.get("inflight") or 0), reason))
        return False
    if _STATE.get("loading"):
        log("超限降档推迟：模型加载中（%s）" % reason)
        return False
    if not _LOCK.acquire(blocking=False):
        log("超限降档推迟：识别锁被占用（%s）" % reason)
        return False
    try:
        # 拿到锁后再核一遍：这一小段里可能有新请求进来、或另一条路径开始加载
        if str(_STATE.get("dev") or DEV).lower() == "cpu":
            return False
        if int(_STATE.get("inflight") or 0) > 0 or _STATE.get("loading"):
            log("超限降档推迟：拿锁后状态已变（inflight=%d loading=%s）"
                % (int(_STATE.get("inflight") or 0), bool(_STATE.get("loading"))))
            return False
        log("超限降档：cuda → cpu（%s），持锁释放模型后重载" % reason)
        DEV = "cpu"
        os.environ["SPINE_VISION_DEV"] = "cpu"
        _STATE.update({"ready": False, "ready_at": 0.0, "why": "downgrade_reloading", "dev": "cpu"})
        _release_models()
        _STATE["loading"] = True
        try:
            r = load_models()
            log("降档重载完成 dev=%s ready=%s（%s）"
                % (_STATE.get("dev"), bool(_STATE.get("ready")), json.dumps(r, ensure_ascii=False)[:200]))
        except Exception as e:
            log("降档重载失败（worker 仍在，/vision 会回 unavailable）：%r" % (e,))
        finally:
            _STATE["loading"] = False
            _STATE["last_req"] = time.time()
        return True
    finally:
        _LOCK.release()


def _schedule_restart(wait_s, reason, force=False):
    """排队一次重启：等 wait_s（退避）后本进程退出并拉起同一套参数的新 worker。

    force=True（fix-4：draining 超时）表示不再等 inflight==0；_restart_watch 会带超时地抢识别锁。
    """
    if _RESTART["pending"]:
        return False
    _RESTART.update({"pending": True, "at": time.time() + max(0.0, float(wait_s)),
                     "reason": reason, "force": bool(force)})
    log("超限重启已排队：%.0fs 后退出并拉起新 worker（%s）force=%s"
        % (max(0.0, float(wait_s)), reason, bool(force)))
    return True


def _budget_apply(action, reason, plan):
    if action == "downgrade":
        # C3 配套：启动加载中/在飞请求中被推迟的降档要记一笔，ready 后由 _budget_watch 补做，
        # 否则「启动时已超限」会被 budget_step 记成已执行、实际上永远停在 cuda。
        ok = _downgrade_to_cpu(reason)
        if not ok and str(_STATE.get("dev") or DEV).lower() != "cpu":
            _STATE["_pending_downgrade"] = reason
        return ok
    elif action == "restart":
        return _schedule_restart(float((plan or {}).get("wait_s") or 0), reason)
    return False


def _growth_hist_record(now):
    """把这次回收写进跨进程历史（冷却/次数上限在 restart 后的新进程里继续生效）。"""
    win = float(_BUDGET.get("growth_window_s") or GROWTH_WINDOW_S)
    hist = growth_hist_prune(_BUDGET.get("growth_actions") or [], now, win)
    # 幂等：同一次动作被两条路径各记一次时（fix-4 前的双写 bug），只留一条。
    if hist and abs(float(hist[-1]) - float(now)) < 1.0:
        _BUDGET["growth_actions"] = hist
        return hist
    hist.append(float(now))
    _BUDGET["growth_actions"] = hist
    growth_hist_save(hist)
    return hist


def _drain_fire(phase, *, now, inflight):
    """draining 结束、执行预先决定好的动作。

    restart：保持 draining（firing=True）直到进程退出——这段时间新请求继续拿到带 Retry-After 的
    503，而不是去 _wait_ready 里白等 30s；新进程的 _DRAIN 天然是空的，draining 自然解除。
    downgrade/alert：在本进程里落地，落地后立刻 release（解除 draining，恢复接活）。
    """
    forced = (phase == "force")
    act = str(_DRAIN.get("action") or "restart")
    reason = str(_DRAIN.get("reason") or "growth_reclaim")
    used_s = max(0.0, float(now) - float(_DRAIN.get("since") or now))
    ok = False
    try:
        if act == "restart":
            _DRAIN["firing"] = True
            ok = _schedule_restart(0.0, reason + ("｜drain_wait_s 超时强制回收" if forced
                                                   else "｜已排空 inflight==0"), force=forced)
        elif act == "downgrade":
            ok = _downgrade_to_cpu(reason + ("｜drain_wait_s 超时强制回收" if forced else ""))
            if not ok and str(_STATE.get("dev") or DEV).lower() != "cpu":
                _STATE["_pending_downgrade"] = reason
        else:
            log("增长回收动作 alert（只告警，不动手）：%s" % reason)
    except Exception as e:
        log("执行增长回收 draining 动作 %s 失败：%r" % (act, e))
    log("增长回收 draining 结束：动作=%s 强制=%s 排空耗时=%.1fs inflight=%d -> %s"
        % (act, forced, used_s, int(inflight or 0),
           "已排队（保持 503 到进程退出）" if act == "restart" and ok
           else ("已落地，解除 draining" if act != "restart" else "未排队")))
    if act == "restart" and ok:
        return True
    drain_release(_DRAIN, now=time.time(), forced=forced)
    return ok


def _budget_watch():
    """250ms 一次看预算与增长（fix-4：1s → 250ms，越线余量从 ~1.5pp 压到 ~0.02pp）。

    fix-4 C1：增长回收不再等「inflight==0 才决策」，而是
      判据越线 → 立刻 draining（新 /vision 回 503）→ 等 inflight 归零（≤drain_wait_s）
      → 执行动作 → 解除 draining / 进程重启。draining 期间不做新的预算与增长决策，
      避免同一波涨幅被记两次、或两个动作同时排队。
    """
    while True:
        time.sleep(GROWTH_SAMPLE_S)
        try:
            pr, ws = mem_mb()
            now = time.time()
            used = judge_bytes(int(ws * 1048576), int(pr * 1048576))
            ready = bool(_STATE.get("ready"))
            loading = bool(_STATE.get("loading"))
            inflight = int(_STATE.get("inflight") or 0)
            # —— draining 中：只推进状态机 ——
            if _DRAIN.get("active"):
                phase = drain_tick(_DRAIN, now=now, inflight=inflight, loading=loading)
                if phase in ("fire", "force"):
                    _drain_fire(phase, now=now, inflight=inflight)
                continue
            pend = _STATE.get("_pending_downgrade")
            if pend and ready and not loading and inflight == 0 \
                    and str(_STATE.get("dev") or DEV).lower() != "cpu":
                _STATE.pop("_pending_downgrade", None)
                if _downgrade_to_cpu("补做（ready 后）：" + str(pend)):
                    log("超限降档补做成功：%s" % str(pend)[:120])
                    continue
            if growth_baseline(_BUDGET, used_bytes=used, now=now, ready=ready,
                               loading=loading, inflight=inflight,
                               ready_at=_STATE.get("ready_at") or 0.0,
                               calls=int(_STATE.get("calls") or 0)):
                # 2026-12-07 fix-10（review-8 m1）：日志必须打**冻结下来的基线值**，不是当拍读数。
                # warm 口径取窗口上沿 max(settle_max, used)，冻结那一刻的 used 常低于上沿
                # （跑 B 实测 used=1886MB 而 base=2057MB），旧写法让日志/journal/health 三处对不上，取证会误读。
                _base_mb = int(_BUDGET.get("growth_base_bytes") or 0) // 1048576
                if _BUDGET.get("baseline_source") == "warm":
                    log("增长回收基线：%dMB（pid=%d，当拍判据 %dMB；预热 %.0fs 窗口取上沿=窗口内判据最大值，此后冻结；frozen=%s）"
                        % (_base_mb, os.getpid(), used // 1048576,
                           float(_BUDGET.get("growth_warmup_s") or 0.0),
                           bool(_BUDGET.get("growth_frozen"))))
                else:
                    log("增长回收基线：%dMB（pid=%d，当拍判据 %dMB；legacy cold 口径：ready 后稳定 %.0fs，取前 %d 次识别的最大值，frozen=%s）"
                        % (_base_mb, os.getpid(), used // 1048576, GROWTH_SETTLE_S,
                           GROWTH_WARM_CALLS, bool(_BUDGET.get("growth_frozen"))))
            action, reason = budget_step(
                _BUDGET, ws_bytes=int(ws * 1048576), private_bytes=int(pr * 1048576),
                now=now, dev=_STATE.get("dev") or DEV, apply_action=_budget_apply)
            if action != "none":
                log("内存预算动作 %s（%s）：used=%.0fMB budget=%dMB over_total=%d"
                    % (action, reason, _BUDGET["used_bytes"] / 1048576.0,
                       int(_BUDGET.get("budget_mb") or 0), int(_BUDGET.get("over_total") or 0)))
                continue
            ga, greason, gpct = growth_step(
                _BUDGET, used_bytes=used, now=now, dev=_STATE.get("dev") or DEV,
                ready=ready, loading=loading, inflight=inflight)
            if ga != "none":
                log("增长回收动作 %s（%s）：used=%.0fMB 基线=%dMB 涨幅=%.1f%% count=%d"
                    % (ga, greason, used / 1048576.0,
                       int(_BUDGET.get("growth_base_bytes") or 0) // 1048576,
                       gpct, int(_BUDGET.get("growth_count") or 0)))
                _growth_hist_record(now)
                # 冷却/次数上限跨进程生效：把这次动作写进状态文件，restart 后的新进程接着算
                if drain_enter(_DRAIN, pct=gpct, now=now,
                               wait_s=float(_BUDGET.get("drain_wait_s") or DRAIN_WAIT_S),
                               threshold=float(_BUDGET.get("growth_pct") or GROWTH_PCT),
                               action=ga, reason=greason):
                    log("进入增长回收 draining（拒绝新请求）：涨幅=%.1f%% 阈值=%.1f%% "
                        "inflight=%d 等空闲最多 %.1fs，动作=%s"
                        % (gpct, float(_BUDGET.get("growth_pct") or GROWTH_PCT),
                           inflight, float(_BUDGET.get("drain_wait_s") or DRAIN_WAIT_S), ga))
                _BUDGET["growth_gate"] = ""
            else:
                # fix-4：越线但没动手时，把闸门原因写进日志（只在原因变化时写一行），
                # 这样 30 分钟长跑里每一次「涨幅 60% 却零动作」都能当场定位。
                prev = str(_BUDGET.get("growth_gate") or "")
                if greason and greason != prev:
                    _BUDGET["growth_gate"] = greason
                    if greason.startswith(("growth_cooldown", "growth_capped", "over_budget")):
                        log("增长回收未动作：%s（涨幅=%.1f%%，基线=%dMB，window=%d）"
                            % (greason, gpct, int(_BUDGET.get("growth_base_bytes") or 0) // 1048576,
                               len(_BUDGET.get("growth_actions") or [])))
        except Exception as e:
            log("内存预算检查异常（忽略）：%r" % (e,))


def _restart_watch(srv):
    """到点执行排队中的重启（先释放模型再退服，main 退出时再拉起新进程）。

    C4：inflight>0 或 loading 中一律不动手；持 _LOCK 才算「这一刀归我」，避免与降档/加载并发。
    fix-4 C1：draining 超时（_RESTART["force"]）时不再无限等——先抢识别锁，抢不到超过
    DRAIN_LOCK_WAIT_S 就直接退服（进程退出同样把内存还给系统）。
    """
    while True:
        time.sleep(GROWTH_SAMPLE_S)
        if not (_RESTART["pending"] and time.time() >= float(_RESTART["at"])):
            continue
        force = bool(_RESTART.get("force"))
        busy = bool(_STATE.get("loading")) or int(_STATE.get("inflight") or 0) > 0
        if busy and not force:
            continue
        if not _LOCK.acquire(blocking=False):
            if force:
                waited = time.time() - float(_RESTART.get("at") or 0.0)
                if waited >= DRAIN_LOCK_WAIT_S:
                    log("强制回收：识别锁被占用 %.1fs 未释放，直接退服（%s）"
                        % (waited, _RESTART["reason"]))
                    _STATE.update({"ready": False, "ready_at": 0.0, "why": "restarting(force)"})
                    try:
                        srv.shutdown()
                    except Exception:
                        pass
                    return
            continue
        try:
            force = bool(_RESTART.get("force"))
            busy = bool(_STATE.get("loading")) or int(_STATE.get("inflight") or 0) > 0
            if busy and not force:
                continue
            if force and busy:
                log("强制回收：不等 inflight==0（inflight=%d loading=%s）"
                    % (int(_STATE.get("inflight") or 0), bool(_STATE.get("loading"))))
            log("执行排队中的重启（%s）force=%s" % (_RESTART["reason"], force))
            _STATE.update({"ready": False, "ready_at": 0.0, "why": "restarting"})
            _release_models()
            try:
                srv.shutdown()
            except Exception:
                pass
            return
        finally:
            _LOCK.release()


def _relaunch_self():
    """按当前参数拉起一个新 worker（detached、不弹窗）；新进程会先探 /health，旧端口释放后接管。

    2026-12-06（fix-1，C4 附带）：新进程必须继承**同一个日志文件**（否则 restart 后的日志散到
    默认路径，事后查不到），并带 SPINE_VISION_RELAUNCH=1 标记——带标记时子进程在「端口仍被占」
    时会重试绑定最多 BIND_WAIT_S 秒，避免旧进程刚 shutdown、端口还在收尾时子进程抢不到就退出。
    """
    import subprocess
    try:
        argv = [sys.executable, os.path.abspath(__file__)] + [a for a in sys.argv[1:]]
        env = dict(os.environ)
        env["SPINE_VISION_RELAUNCH"] = "1"
        env["SPINE_VISION_LOG"] = LOG_FILE
        kw = {"cwd": _HERE, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
              "stderr": subprocess.DEVNULL, "close_fds": True, "env": env}
        if os.name == "nt":
            kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        p = subprocess.Popen(argv, **kw)
        log("已拉起新 worker pid=%d，旧进程退出（日志=%s）" % (p.pid, LOG_FILE))
        return True
    except Exception as e:
        log("拉起新 worker 失败（只能等外部/看门来拉）：%r" % (e,))
        return False


def log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), msg)
    try:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except Exception:
        pass
    # 2026-12-13（sense-worker-private-io P1）：追加写经 落盘.append_line（O_APPEND，不重写原文件；
    # 写一半崩掉最多丢这一行，前面的行照旧可读）。本文件不再自己 open 日志。
    _落盘.append_line(LOG_FILE, line)


# ==== token ====
def token():
    """当前服务凭据（读不到返回 ""）。读法/缓存都在 凭据.py（2 秒缓存 + mtime/size 失效）。

    显式指定了 --token-file / SPINE_VISION_TOKEN_FILE 时只认那一份（旧行为不变）；
    否则按 凭据.TOKEN_CANDIDATES 顺序找。同一份文件不再被三个模块各读一遍。
    """
    paths = (TOKEN_FILE,) if _TOKEN_OVERRIDE else None
    tok, _err = _凭据.read_token(paths)
    return tok


def _tok_ok(headers):
    """两种头都认（X-Spine-Token / Authorization: Bearer），常数时间比较——全部走 凭据.check。"""
    want = token()
    if not want:            # token 文件不存在：不假装通过，全部 401（核心会报 vision:unavailable）
        return False
    ok, _err = _凭据.check(headers, want=want)
    return bool(ok)


# ==== 模型 ====
def load_models():
    """串行加载入口：同一时刻只允许一次真正加载（启动加载 / 降档重载共用 _LOAD_LOCK）。

    已有一次加载在跑时直接回 {"ok": false, "skipped": "load_in_progress"}，不排队、不重入——
    旧行为里启动加载与降档重载各起一个线程，日志 22:00:28 出现两份「模型加载完成」。
    """
    if not _LOAD_LOCK.acquire(blocking=False):
        _STATE["load_skipped_total"] = int(_STATE.get("load_skipped_total") or 0) + 1
        log("模型加载跳过：已有一次加载在进行（load_skipped_total=%d）"
            % int(_STATE.get("load_skipped_total") or 0))
        return {"ok": False, "skipped": "load_in_progress"}
    try:
        return _load_models_impl()
    finally:
        _LOAD_LOCK.release()


def _load_models_impl():
    """启动即加载并跑一次极小 warmup：把 CUDA 初始化和 OCR 引擎的冷启成本挪到别处。"""
    import 视觉定位 as V
    _STATE["model"] = V
    t0 = time.time()
    r = V.warmup(do_yolo=True)
    ok = bool((r or {}).get("ok"))
    _STATE.update({"ready": ok, "warmup_ms": int((time.time() - t0) * 1000),
                   "ready_at": time.time() if ok else 0.0,
                   "dev": (r or {}).get("dev") or DEV, "ocr_dev": (r or {}).get("ocr_dev"),
                   "why": "" if ok else str((r or {}).get("ocr_err") or (r or {}).get("yolo_err") or "warmup 失败")[:200]})
    # 新生命期：增长基线从零开始（ready 后稳定 settle_s 秒再取）；draining 也在这里解除
    # （fix-4：同进程重载/降档重来同样不能带着上一代的 draining 状态）
    growth_reset_lifetime(_BUDGET)
    return r


def _release_models():
    """空闲退出前还显存：丢引用 → gc → torch.cuda.empty_cache()（torch 没导入过就跳过）。"""
    try:
        V = _STATE.get("model")
        if V is not None:
            try:
                V._C.update({"yolo": None, "ocr": None})
            except Exception:
                pass
        _STATE["model"] = None
        import gc
        gc.collect()
        if "torch" in sys.modules:
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
                    torch.cuda.ipc_collect()
            except Exception:
                pass
    except Exception as e:
        log("释放模型时异常（忽略，进程仍退出）：%r" % (e,))


def metrics_text():
    pr, ws = mem_mb()
    up = int(time.time() - _C_START)
    dev = str(_STATE.get("dev") or DEV)
    # C1/m1：峰值取 max(历史峰值, 当前值)——100ms 采样点可能错过启动瞬峰（旧读数 peak < rss 4.8MB）
    cur = max(pr, ws)
    peak = max(float(_STATE.get("peak_mb") or 0), cur)
    L = []
    L.append("# HELP spine_vision_worker_rss_bytes 视觉 worker 进程当前 RSS（字节）")
    L.append("# TYPE spine_vision_worker_rss_bytes gauge")
    L.append("spine_vision_worker_rss_bytes %d" % int(ws * 1048576))
    L.append("# HELP spine_vision_worker_private_bytes 视觉 worker 进程当前私有提交（字节）")
    L.append("# TYPE spine_vision_worker_private_bytes gauge")
    L.append("spine_vision_worker_private_bytes %d" % int(pr * 1048576))
    L.append("# HELP spine_vision_worker_peak_bytes 视觉 worker 进程启动以来峰值（private 与 WS 取大，字节）")
    L.append("# TYPE spine_vision_worker_peak_bytes gauge")
    L.append("spine_vision_worker_peak_bytes %d" % int(peak * 1048576))
    L.append("# HELP spine_vision_worker_ready 模型是否就绪（1/0）")
    L.append("# TYPE spine_vision_worker_ready gauge")
    L.append("spine_vision_worker_ready %d" % (1 if _STATE.get("ready") else 0))
    L.append("# HELP spine_vision_dev 视觉 worker 当前执行档（cuda/cpu）")
    L.append("# TYPE spine_vision_dev gauge")
    L.append('spine_vision_dev{tier="cuda"} %d' % (1 if dev == "cuda" else 0))
    L.append('spine_vision_dev{tier="cpu"} %d' % (1 if dev == "cpu" else 0))
    L.append("# HELP spine_vision_worker_uptime_seconds worker 自启动秒数")
    L.append("# TYPE spine_vision_worker_uptime_seconds gauge")
    L.append("spine_vision_worker_uptime_seconds %d" % up)
    L.append("# HELP spine_vision_worker_inflight 正在执行的视觉请求数")
    L.append("# TYPE spine_vision_worker_inflight gauge")
    L.append("spine_vision_worker_inflight %d" % int(_STATE.get("inflight") or 0))
    L.append("# HELP spine_vision_worker_calls_total 本进程累计处理的 /vision 次数")
    L.append("# TYPE spine_vision_worker_calls_total counter")
    L.append("spine_vision_worker_calls_total %d" % int(_STATE.get("calls") or 0))
    # ==== 2026-12-06（节点 1c753d90）：内存预算 5 字段。名字按 spec；上面 worker_* 保留不动 ====
    used = judge_bytes(int(ws * 1048576), int(pr * 1048576))
    L.append("# HELP spine_vision_rss_bytes 视觉 worker 的内存用量判据（字节）= max(工作集, 私有提交)；预算比的就是它")
    L.append("# TYPE spine_vision_rss_bytes gauge")
    L.append("spine_vision_rss_bytes %d" % used)
    L.append("# HELP spine_vision_peak_bytes 视觉 worker 自启动以来的内存峰值（字节；private 与工作集取大）")
    L.append("# TYPE spine_vision_peak_bytes gauge")
    L.append("spine_vision_peak_bytes %d" % int(peak * 1048576))
    L.append("# HELP spine_vision_budget_bytes 视觉 worker 的内存预算（字节）；超出即按 over_budget_action 动作")
    L.append("# TYPE spine_vision_budget_bytes gauge")
    L.append("spine_vision_budget_bytes %d" % int(_BUDGET.get("budget_bytes") or 0))
    L.append("# HELP spine_vision_over_budget_total 进入超限状态的累计次数（只增；回落到阈值以下再加下一次）")
    L.append("# TYPE spine_vision_over_budget_total counter")
    L.append("spine_vision_over_budget_total %d" % int(_BUDGET.get("over_total") or 0))
    L.append("# HELP spine_vision_last_action worker 最近一次超限动作（none/alert/downgrade/restart；值 1 的那个是当前）")
    L.append("# TYPE spine_vision_last_action gauge")
    _la = str(_BUDGET.get("last_action") or "none")
    if _la not in ACTIONS:
        _la = "alert"
    for _a in ACTIONS:
        L.append('spine_vision_last_action{action="%s"} %d' % (_a, 1 if _a == _la else 0))
    # ==== 2026-12-06（节点 1c753d90 C1）：增长回收三字段。基线=本生命期首次稳定采样 ====
    _gb = int(_BUDGET.get("growth_base_bytes") or 0)
    # 2026-12-07 fix-10（review-8 m2）：HELP 必须写现行 warm 口径——旧文案「ready 且空闲后首次采样」
    # 是 cold 口径的遗留，会让看板把基线误读成「ready 那一刻的读数」，而实际是预热窗口结束时的窗口上沿。
    L.append("# HELP spine_vision_growth_base_bytes 增长回收基线（字节）：warm 口径=ready 后 growth_warmup_s 预热窗口结束时冻结的窗口上沿 max(窗口内判据最大值, 当拍值)；growth_warmup_s=0 才回退 cold 口径（ready+20s 后前 3 次识别最大值）；重载/重启清零")
    L.append("# TYPE spine_vision_growth_base_bytes gauge")
    L.append("spine_vision_growth_base_bytes %d" % _gb)
    L.append("# HELP spine_vision_growth_pct 当前相对基线的涨幅（百分比；无基线时为 0）")
    L.append("# TYPE spine_vision_growth_pct gauge")
    L.append("spine_vision_growth_pct %.2f" % (0.0 if _gb <= 0 else round((used - _gb) * 100.0 / _gb, 2)))
    L.append("# HELP spine_vision_growth_total 增长回收累计触发次数")
    L.append("# TYPE spine_vision_growth_total counter")
    L.append("spine_vision_growth_total %d" % int(_BUDGET.get("growth_count") or 0))
    L.append("# HELP spine_vision_growth_frozen 增长基线是否已冻结（1=冻结后涨幅才参与回收判定）")
    L.append("# TYPE spine_vision_growth_frozen gauge")
    L.append("spine_vision_growth_frozen %d" % (1 if _BUDGET.get("growth_frozen") else 0))
    # fix-9（D2）：纯漂移跑只读这两条——峰值涨幅、是否 warm 基线（1=预热后基线）
    L.append("# HELP spine_vision_growth_peak_pct 本生命期观测到的最大涨幅（百分比；off 模式下唯一产出）")
    L.append("# TYPE spine_vision_growth_peak_pct gauge")
    L.append("spine_vision_growth_peak_pct %.2f" % float(_BUDGET.get("growth_peak_pct") or 0.0))
    L.append("# HELP spine_vision_baseline_warm 基线是否为预热后基线（1=warm 预热窗口上沿，0=cold 旧口径）")
    L.append("# TYPE spine_vision_baseline_warm gauge")
    L.append("spine_vision_baseline_warm %d" % (1 if str(_BUDGET.get("baseline_source") or "cold") == "warm" else 0))
    # ==== 2026-12-06 fix-4（C1）：draining 状态机 ====
    L.append("# HELP spine_vision_draining 是否在增长回收 draining 里（1=正在拒绝新 /vision）")
    L.append("# TYPE spine_vision_draining gauge")
    L.append("spine_vision_draining %d" % (1 if _DRAIN.get("active") else 0))
    L.append("# HELP spine_vision_drain_wait_s draining 最长等 inflight==0 的秒数（到点强制回收）")
    L.append("# TYPE spine_vision_drain_wait_s gauge")
    L.append("spine_vision_drain_wait_s %.1f" % float(_BUDGET.get("drain_wait_s") or DRAIN_WAIT_S))
    L.append("# HELP spine_vision_drain_trigger_pct 本次 draining 的触发涨幅（百分比；未 draining 时为 0）")
    L.append("# TYPE spine_vision_drain_trigger_pct gauge")
    L.append("spine_vision_drain_trigger_pct %.2f" % float(_DRAIN.get("pct") or 0.0))
    L.append("# HELP spine_vision_drain503_total draining 期间回 503 的累计次数（本进程）")
    L.append("# TYPE spine_vision_drain503_total counter")
    L.append("spine_vision_drain503_total %d" % int(_DRAIN.get("count") or 0))
    L.append("# HELP spine_vision_drain_forced_total drain_wait_s 超时后强制回收的累计次数")
    L.append("# TYPE spine_vision_drain_forced_total counter")
    L.append("spine_vision_drain_forced_total %d" % int(_DRAIN.get("forced_count") or 0))
    # 2026-12-06 fix-3（review-2 m7）：/vision 等待就绪超时次数——旧代码只自增，/health 与 /metrics 都读不到。
    L.append("# HELP spine_vision_ready_timeouts_total /vision 等待就绪超时（回 503）的累计次数")
    L.append("# TYPE spine_vision_ready_timeouts_total counter")
    L.append("spine_vision_ready_timeouts_total %d" % int(_STATE.get("ready_timeouts") or 0))
    return "\n".join(L) + "\n"


def health():
    pr, ws = mem_mb()
    idle_exit = float(_STATE.get("idle_exit") or IDLE_EXIT)
    used = judge_bytes(int(ws * 1048576), int(pr * 1048576))
    budget = int(_BUDGET.get("budget_bytes") or 0)
    # m1：峰值取 max(历史峰值, 当前)——100ms 采样点会漏掉瞬峰，旧口径下 peak 可能小于同一时刻 rss
    peak = max(float(_STATE.get("peak_mb") or 0.0), max(pr, ws))
    _gb = int(_BUDGET.get("growth_base_bytes") or 0)
    return {"ok": True, "ready": bool(_STATE.get("ready")), "pid": os.getpid(), "port": PORT,
            "dev": _STATE.get("dev") or DEV, "ocr_dev": _STATE.get("ocr_dev"),
            "loading": bool(_STATE.get("loading")),
            "rss": int(ws * 1048576), "private": int(pr * 1048576),
            "peak": int(peak * 1048576),
            "rss_mb": round(ws, 1), "peak_mb": round(peak, 1),
            # 2026-12-06（节点 1c753d90）：预算四件套，核心 /metrics 直接透传这几项。
            "rss_bytes": used, "budget_bytes": budget, "budget_mb": int(_BUDGET.get("budget_mb") or 0),
            "budget_src": _BUDGET.get("budget_src"),
            "over_budget": bool(_BUDGET.get("over")), "over_budget_total": int(_BUDGET.get("over_total") or 0),
            "over_budget_action": _BUDGET.get("action_cfg"),
            "last_action": _BUDGET.get("last_action") or "none",
            "last_action_at": round(float(_BUDGET.get("last_action_at") or 0.0), 3),
            "last_action_reason": _BUDGET.get("last_action_reason") or "",
            # 2026-12-06（C1）：增长回收（相对本生命期基线，空闲时才动）
            "growth_base_bytes": _gb,
            "growth_pct": 0.0 if _gb <= 0 else round((used - _gb) * 100.0 / _gb, 2),
            "growth_action": _BUDGET.get("growth_action") or _d("growth_action"),
            "growth_total": int(_BUDGET.get("growth_count") or 0),
            "growth_last_act": _BUDGET.get("growth_last_action") or "none",
            "growth_last_at": round(float(_BUDGET.get("growth_last_at") or 0.0), 3),
            "growth_last_pct": _BUDGET.get("growth_last_pct"),
            "growth_last_reason": _BUDGET.get("growth_last_reason") or "",
            # 2026-12-06 fix-3（review-2 m7）：两个此前只自增、没有出口的计数补上出口。
            "growth_frozen": bool(_BUDGET.get("growth_frozen")),
            # 2026-12-07 fix-4：把「为什么还没动手」暴露出来（streak 计数 + 最近一次闸门原因），
            # 否则长跑日志里只有「动作」没有「不动」，无法复盘。
            "growth_streak": int(_BUDGET.get("growth_streak") or 0),
            "growth_gate": str(_BUDGET.get("growth_gate") or ""),
            # fix-9（D1/D2）：基线来源与预热窗口剩余、峰值涨幅——跑 A/跑 B 的读数都从这里取。
            "baseline_source": str(_BUDGET.get("baseline_source") or "cold"),
            "growth_warmup_s": float(_BUDGET.get("growth_warmup_s") or 0.0),
            "warmup_left_s": (max(0.0, round(float(_BUDGET.get("growth_warmup_s") or 0.0)
                                             - (time.time() - float(_STATE.get("ready_at") or 0.0)), 1))
                              if _STATE.get("ready_at") else 0.0),
            "growth_peak_pct": float(_BUDGET.get("growth_peak_pct") or 0.0),
            # 2026-12-06 fix-4（C1）：draining 状态机四件套。/health 在 draining 里**仍然 200**——
            # 它是「我还活着、正在排空」的唯一出口，5xx 会被核心/看门当成 worker 挂了。
            "draining": bool(_DRAIN.get("active")),
            "drain_reason": str(_DRAIN.get("reason") or ""),
            "drain_action": str(_DRAIN.get("action") or ""),
            "drain_trigger_pct": _DRAIN.get("pct"),
            "drain_threshold_pct": _DRAIN.get("threshold"),
            "drain_since": round(float(_DRAIN.get("since") or 0.0), 3),
            "drain_deadline_s": max(0.0, round(float(_DRAIN.get("deadline") or 0.0) - time.time(), 1)),
            "drain_wait_s": float(_BUDGET.get("drain_wait_s") or DRAIN_WAIT_S),
            "drain503_total": int(_DRAIN.get("count") or 0),
            "drain_forced_total": int(_DRAIN.get("forced_count") or 0),
            "growth_pct_now": 0.0 if _gb <= 0 else round((used - _gb) * 100.0 / _gb, 2),
            "sample_interval_s": GROWTH_SAMPLE_S,
            "ready_timeouts": int(_STATE.get("ready_timeouts") or 0),
            "ready_wait_s": float(_BUDGET.get("ready_wait_s") or READY_WAIT_S),
            "load_skipped_total": int(_STATE.get("load_skipped_total") or 0),
            "warmup_ms": _STATE.get("warmup_ms"), "why": _STATE.get("why") or "",
            "uptime_s": int(time.time() - _C_START),
            "idle_exit_s": int(idle_exit),
            "idle_deadline_s": int(max(0, idle_exit - (time.time() - float(_STATE["last_req"])))),
            "inflight": int(_STATE.get("inflight") or 0), "calls": int(_STATE.get("calls") or 0),
            "cpu_affinity": _AFFINITY, "job": _job_state()}


def _throttle_state(unthrottle=False):
    """读（可选：清掉）本进程与当前线程的 PowerThrottling（EcoQoS）状态，纯诊断用。

    两个坑（2026-12-05 都踩过）：结构必须是 12 字节 {Version, ControlMask, StateMask}，
    8 字节直接 err24；PROCESS_INFORMATION_CLASS 里 ProcessPowerThrottling = **4**（不是 2）。
    """
    out = {}
    try:
        class _PT(ctypes.Structure):
            _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32),
                        ("StateMask", ctypes.c_uint32)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetCurrentThread.restype = wt.HANDLE
        k32.GetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.GetProcessInformation.restype = wt.BOOL
        k32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.SetProcessInformation.restype = wt.BOOL
        k32.GetThreadInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.GetThreadInformation.restype = wt.BOOL
        hp = k32.GetCurrentProcess(); ht = k32.GetCurrentThread()
        if unthrottle:
            s = _PT(); s.Version = 1; s.ControlMask = 1; s.StateMask = 0   # 1=EXECUTION_SPEED，0=不限速
            okw = k32.SetProcessInformation(hp, 4, ctypes.byref(s), ctypes.sizeof(s))
            out["set"] = {"ok": bool(okw), "err": 0 if okw else ctypes.get_last_error()}
        p = _PT(); p.Version = 1
        ok = k32.GetProcessInformation(hp, 4, ctypes.byref(p), ctypes.sizeof(p))
        out["proc"] = {"ok": bool(ok), "ctrl": int(p.ControlMask), "state": int(p.StateMask),
                       "err": 0 if ok else ctypes.get_last_error()}
        t = _PT(); t.Version = 1
        ok2 = k32.GetThreadInformation(ht, 3, ctypes.byref(t), ctypes.sizeof(t))
        out["thread"] = {"ok": bool(ok2), "ctrl": int(t.ControlMask), "state": int(t.StateMask),
                         "err": 0 if ok2 else ctypes.get_last_error()}
    except Exception as e:
        out["err"] = str(e)
    return out


def _job_state():
    """本进程是否在 job 里、job 有没有 CPU 速率上限（JobObjectCpuRateControlInformation）。"""
    out = {}
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.IsProcessInJob.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.BOOL)]
        k32.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                  ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
        k32.QueryInformationJobObject.restype = wt.BOOL
        hp = k32.GetCurrentProcess()
        in_job = wt.BOOL(0)
        if not k32.IsProcessInJob(hp, None, ctypes.byref(in_job)):
            return {"err": ctypes.get_last_error()}
        out["in_job"] = bool(in_job.value)
        if not in_job.value:
            return out
        # 拿到 job 句柄：QueryInformationJobObject(None, ...) 对「当前进程所属 job」无效，
        # 用 JobObjectBasicAccountingInformation 先查，再查 CPU 速率控制（15）。
        buf = ctypes.create_string_buffer(1024)
        need = ctypes.c_uint32(0)
        ok = k32.QueryInformationJobObject(None, 1, buf, 1024, ctypes.byref(need))   # BasicAccounting
        out["basic_ok"] = bool(ok)
        if ok:
            out["active_processes"] = int.from_bytes(buf.raw[0:4], "little")
        buf2 = ctypes.create_string_buffer(16)
        ok2 = k32.QueryInformationJobObject(None, 15, buf2, 16, ctypes.byref(need))  # CpuRateControl
        out["rate_ok"] = bool(ok2)
        if ok2:
            out["control_flags"] = int.from_bytes(buf2.raw[0:4], "little")
            out["cpu_rate"] = int.from_bytes(buf2.raw[4:8], "little")
        else:
            out["rate_err"] = ctypes.get_last_error()
    except Exception as e:
        out["err"] = str(e)
    return out


def _core_no():
    """当前线程正跑在哪个逻辑 CPU 上（混合架构下用来判断 P 核/E 核）。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcessorNumber.restype = ctypes.c_ulong
        k32.GetCurrentProcessorNumber.argtypes = []
        return int(k32.GetCurrentProcessorNumber())
    except Exception:
        return None


def bench(n=3000000, fix=False):
    """纯 Python CPU 基准：区分「进程本身被降速」和「模型/IO 慢」。"""
    n = int(n or 3000000)
    st0 = _throttle_state(unthrottle=bool(fix))
    t0 = time.time(); c0 = time.process_time()
    s = 0
    for i in range(n):
        s += (i * 2654435761) & 0xFFFF
    return {"ok": True, "n": n, "ms": int((time.time() - t0) * 1000),
            "cpu_ms": int((time.process_time() - c0) * 1000), "sum": s, "fix": bool(fix),
            "pid": os.getpid(), "core": _core_no(), "throttle": st0, "throttle_after": _throttle_state()}


class H(BaseHTTPRequestHandler):
    server_version = "SpineVisionWorker"
    sys_version = ""

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200, headers=None):
        b = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        for _k, _v in (headers or {}).items():
            self.send_header(str(_k), str(_v))
        self.end_headers()
        self.wfile.write(b)

    def _send_text(self, text, code=200):
        b = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _auth(self):
        if _tok_ok(self.headers):
            return True
        self._send({"ok": False, "error": "需要 X-Spine-Token 或 Authorization: Bearer <token>（token 在 " + TOKEN_FILE + "）"}, 401)
        return False

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/health"):
            self._send(health())
            return
        if path.startswith("/bench"):
            if not self._auth():
                return
            q = 3000000
            try:
                if "n=" in self.path:
                    q = int(self.path.split("n=")[1].split("&")[0])
            except Exception:
                pass
            self._send(bench(q, "fix=1" in self.path))
            return
        if path.startswith("/metrics"):
            if not self._auth():
                return
            self._send_text(metrics_text())
            return
        self._send({"ok": False, "error": "未知路由，试 /health /metrics"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        if not path.startswith("/vision"):
            self._send({"ok": False, "error": "未知路由，只有 POST /vision"}, 404)
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception as e:
            self._send({"ok": False, "err": "body 不是 JSON：" + str(e)}, 400)
            return
        if not self._auth():
            return
        _STATE["last_req"] = time.time()   # 有请求就刷新空闲计数（含 401 之后的有效请求）
        t0 = time.time()
        # fix-4 C1：draining 期间先停止接活——立刻 503 + Retry-After，body 写明涨幅/阈值/预计恢复秒数。
        # 放在 _wait_ready 之前：draining 里不去白等 30s 就绪窗口（那会让调用方以为「服务还在慢慢来」）。
        if _DRAIN.get("active"):
            now_d = time.time()
            _DRAIN["count"] = int(_DRAIN.get("count") or 0) + 1
            _DRAIN["last_at"] = now_d
            body_d = drain_body(_DRAIN, now=now_d, dev=_STATE.get("dev") or DEV,
                                warmup_ms=_STATE.get("warmup_ms"), pid=os.getpid())
            log("draining 中拒绝请求：%s（retry_after=%ds，累计 %d 次）"
                % (body_d["err"], body_d["retry_after_s"], _DRAIN["count"]))
            self._send(body_d, 503, headers={"Retry-After": str(body_d["retry_after_s"])})
            return
        # C3：先等就绪（降档重载/重启恢复窗口内最多等 ready_wait_s 秒），等不到才 503
        ok_ready, waited_ms, why, wait_budget = _wait_ready(body)
        if not ok_ready:
            _STATE["calls"] = int(_STATE.get("calls") or 0) + 1
            _STATE["ready_timeouts"] = int(_STATE.get("ready_timeouts") or 0) + 1
            _rw = float(wait_budget)
            log("等待就绪超时：等了 %.1fs（ready_wait_s=%.1fs），回 503（%s）"
                % (waited_ms / 1000.0, _rw, why[:120]))
            _msg = ("模型未就绪：已等待 %.1fs（ready_wait_s=%.1fs）仍未就绪；原因：%s"
                    % (waited_ms / 1000.0, _rw, why[:160]))
            self._send({"ok": False, "matches": [], "ready": False,
                        "ms": int((time.time() - t0) * 1000), "waited_ms": waited_ms,
                        "via": "worker", "worker_pid": os.getpid(), "dev": _STATE.get("dev") or DEV,
                        # 2026-12-13：三出口统一 —— 失败必有 why/cls（这里不是超时：是模型起不来）
                        "why": _msg, "cls": "unreachable", "err": _msg}, 503)
            return
        _STATE["inflight"] = int(_STATE.get("inflight") or 0) + 1
        try:
            with _LOCK:
                # fix-10：投到固定推理线程（见 run_in_infer_thread 上面的说明），
                # 不要在本请求线程里直接跑模型——线程局部分配会随「一请求一线程」累加。
                r = run_in_infer_thread(lambda: _vision_locate(body))
        finally:
            _STATE["inflight"] = max(0, int(_STATE.get("inflight") or 1) - 1)
            _STATE["last_req"] = time.time()
        _STATE["calls"] = int(_STATE.get("calls") or 0) + 1
        out = dict(r or {})
        code = int(out.pop("_http", 200) or 200)
        out["via"] = "worker"
        out["dev"] = _STATE.get("dev") or DEV
        out["worker_pid"] = os.getpid()
        out["locate_ms"] = out.get("ms")
        out["ms"] = int((time.time() - t0) * 1000)
        out["waited_ms"] = waited_ms   # 等就绪花了多久（0 = 来时已 ready，证据用）
        self._send(out, code)


def _wait_ready(body=None):
    """等到模型就绪，最多 ready_wait_s 秒（档位键 ready_wait_s；body.ready_wait_s 可按请求覆盖）。

    C3：降档重载/重启恢复的窗口里不立刻回「未就绪」——先等，等不到才回 503 并写清原因与等了几秒。
    返回 (ok, waited_ms, why, budget_s)。等待期间不持 _LOCK，好让降档重载线程能把模型装回来。
    """
    body = body or {}
    want = body.get("ready_wait_s", None)
    try:
        budget = float(want) if want is not None else float(_BUDGET.get("ready_wait_s") or READY_WAIT_S)
    except Exception:
        budget = READY_WAIT_S
    # 上下界都取自 _SPEC（这行曾硬写 300.0——同一个边界两份来源，review-batchC2 m2）；0.0/300.0 不变。
    _rw = _SPEC["ready_wait_s"]
    budget = max(float(_rw["lo"]), min(float(_rw["hi"]), budget))
    t0 = time.time()
    while True:
        if _STATE.get("ready"):
            return True, int((time.time() - t0) * 1000), "", budget
        waited = time.time() - t0
        if waited >= budget:
            return False, int(waited * 1000), str(_STATE.get("why") or ""), budget
        time.sleep(0.05)


def _vision_locate(body):
    """请求体沿用核心 /vision 的字段，返回 视觉定位.locate 的结构（不删字段）+ 契约字段。
    2026-12-13：补 image（现成 png）、预算默认值收口到 视觉契约、失败必有 why/cls。"""
    V = _STATE.get("model")
    if V is None:
        try:
            import 视觉定位 as V  # noqa: F811  进程内模块已在 sys.modules 里
            _STATE["model"] = V
        except Exception as e:
            return VC.fail("unreachable", "视觉模块不可用：%r" % (e,), ms=0, via="worker",
                           matches=[])
    if not _STATE.get("ready"):
        return VC.fail("unreachable", "worker 模型未就绪（等待后仍未 ready）：" + str(_STATE.get("why") or "")[:160],
                       ms=0, via="worker", matches=[], _http=503)
    text = str(body.get("text") or body.get("want") or "").strip()
    if not text:
        return VC.fail("bad_shape", "需要 text", ms=0, via="worker", matches=[])
    wt = body.get("window_title") or None
    image = body.get("image") or None
    r = V.locate(text, window_title=wt, box=body.get("box") or None,
                 topk=int(body.get("topk") or 5), use_yolo=bool(body.get("use_yolo", True)),
                 budget_ms=(int(body.get("budget_ms") or 0) or None), image=image)
    # 「到底截了哪块」由 worker 自己算（核心不需要 import 视觉模块，也就不会把模型装回核心）
    bx, bw = None, "no_window_title"
    if image:
        bx, bw = None, "image"
    elif wt or body.get("box"):
        try:
            bx, bw = V._box_of(wt, body.get("box") or None)
        except Exception:
            bx, bw = None, "box_of_failed"
    out = dict(r or {})
    out["box"] = bx
    out["box_why"] = bw
    # 成功带上 boxes（从 matches 派生），失败补齐 why/cls；原有字段一个不删
    return VC.normalize(out, via="worker", ms=out.get("ms"))


def _idle_watch(srv, idle_exit):
    """空闲到点且无在飞请求 → 释放模型、留最后一份 /metrics 到日志、退服。

    idle_exit<=0 = 常驻模式（`SPINE_VISION_IDLE_EXIT=0` / `--idle-exit 0`）：不自动退出、也不卸模型。
    """
    if idle_exit <= 0:
        log("常驻模式（idle_exit=%.0f ≤ 0）：worker 不会自动退出，模型常驻；要退出只能外部 kill/看门重启"
            % idle_exit)
        return
    while True:
        time.sleep(1.0)
        if _STATE.get("loading"):
            continue          # 加载模型期间不算空闲：否则 --idle-exit 5 会在 ready 之前自杀
        idle = time.time() - float(_STATE["last_req"])
        if idle < idle_exit or int(_STATE.get("inflight") or 0) > 0:
            continue
        log("空闲 %.0fs ≥ %.0fs，退出前留最后一份 /metrics：\n%s" % (idle, idle_exit, metrics_text()))
        _release_models()
        log("模型已释放（worker pid=%d 正常退出）" % os.getpid())
        try:
            srv.shutdown()
        except Exception:
            pass
        return


def _probe_existing(port):
    """端口被占时问一句「你是不是已经在跑」：/health ok 且端口一致就当单实例，直接退出。"""
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2.0) as r:
            j = json.loads(r.read().decode("utf-8"))
        return j if j.get("ok") else None
    except Exception:
        return None


def main():
    global PORT, IDLE_EXIT, DEV, TOKEN_FILE, _TOKEN_OVERRIDE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--idle-exit", type=float, default=IDLE_EXIT)
    ap.add_argument("--dev", default=DEV)
    ap.add_argument("--token-file", default=TOKEN_FILE)
    ap.add_argument("--rss-budget", type=int, default=None,
                    help="内存预算 MB（%s）" % _src_line("budget_mb"))
    ap.add_argument("--growth-journal", default=None,
                    help="增长动作历史文件路径（默认 视觉-增长状态.json；临时 worker 用它隔离，"
                         "别把压测的重启记录写进生产文件）")
    # fix-9（D1/D2）：增长判定的两个开关。off=只观测不动作（纯漂移诊断跑用）；
    # growth-warmup=ready 后再等多少秒取「预热后基线」（0=退回旧口径 cold 基线）。
    ap.add_argument("--growth-action", default=None,
                    help="增长回收动作（%s）；%s" % ("/".join(_SPEC["growth_action"]["legal"]),
                                                  _src_line("growth_action")))
    ap.add_argument("--growth-warmup", type=float, default=None,
                    help="预热后基线窗口秒数（%s）" % _src_line("growth_warmup_s", int(_d("growth_warmup_s"))))
    a = ap.parse_args()
    if a.growth_journal:
        _JOURNAL["path"] = os.path.abspath(a.growth_journal)
    PORT, IDLE_EXIT, TOKEN_FILE = int(a.port), float(a.idle_exit), a.token_file
    # --token-file 显式给了（且与默认不同）就只认它，否则仍按 凭据.TOKEN_CANDIDATES 找。
    _TOKEN_OVERRIDE = bool(a.token_file) and os.path.abspath(a.token_file) != os.path.join(BASE, "token.txt")
    DEV = (a.dev or "cpu").strip().lower()
    if DEV not in ("cuda", "cpu"):
        log("--dev=%r 非法，回落 cpu" % (a.dev,))
        DEV = "cpu"
    os.environ["SPINE_VISION_DEV"] = DEV
    _STATE.update({"dev": DEV, "idle_exit": IDLE_EXIT, "last_req": time.time()})

    # 预算/增长参数：一次 resolve_cfg() 循环按 CLI > env > 档位文件 > 默认 取值。
    # 规则、区间、类型、来源名都在 _SPEC（文件上部）——这里不再有第二套 if / _num 闭包。
    _tc = tier_cfg()
    _vals, _srcs = resolve_cfg(argv=a, environ=os.environ, tc=_tc, log_fn=log)
    _CFG_SRC.clear()
    _CFG_SRC.update(_srcs)
    _BUDGET.update(_vals)
    _BUDGET["budget_src"] = _srcs["budget_mb"]
    _BUDGET["budget_bytes"] = int(_BUDGET["budget_mb"]) * 1048576
    _bmb, _bsrc = int(_BUDGET["budget_mb"]), _srcs["budget_mb"]
    _acfg, _cd = str(_BUDGET["action_cfg"]), float(_BUDGET["cooldown_s"])
    _gact, _gsrc = str(_BUDGET["growth_action"]), _srcs["growth_action"]
    _warm, _wsrc = float(_BUDGET["growth_warmup_s"]), _srcs["growth_warmup_s"]
    _BUDGET["growth_actions"] = growth_hist_prune(growth_hist_load(), time.time(),
                                                  float(_BUDGET["growth_window_s"]))
    # B1（fix-3）：阈值必须落在判据 10% 之下。配置成 >=10 只告警不悄悄改（改用户的档位更糟），
    # 但要让人在日志里立刻看见——否则「回收」发生在越线之后，判据就名存实亡。
    if not growth_pct_cfg_ok(_BUDGET.get("growth_pct")):
        log("增长回收阈值 growth_pct=%r 不在 (0, %.1f] 内：外部判据是 ≤%.0f%%，"
            "阈值太高会让回收发生在越线之后（建议 8）" % (_BUDGET.get("growth_pct"),
                                                    GROWTH_PCT_SAFE_MAX, GROWTH_CRITERION_PCT))

    ex = _probe_existing(PORT)
    if ex is not None:
        log("端口 %d 上已有 worker（pid=%s dev=%s），本进程直接退出，不抢端口" % (PORT, ex.get("pid"), ex.get("dev")))
        return 0

    log("视觉 worker 启动 port=%d idle_exit=%.0fs dev=%s token=%s pid=%d"
        % (PORT, IDLE_EXIT, DEV, TOKEN_FILE, os.getpid()))
    log("内存预算：%dMB（来源=%s）超限动作=%s 冷却=%.0fs 重启上限=%d次/%ds 退避=%s"
        % (_bmb, _bsrc, _acfg, _cd, RESTART_MAX, RESTART_WINDOW_S, list(RESTART_BACKOFF_S)))
    log("增长回收：动作=%s(来源=%s) 阈值=%.1f%% 冷却=%.0fs 上限=%d次/%ds 基线=%s；等待就绪=%.0fs；采样=%.2fs；draining 最多等 %.1fs 排空（超时强制回收）"
        % (_gact, _gsrc, float(_BUDGET["growth_pct"]), float(_BUDGET["growth_cooldown_s"]),
           int(_BUDGET["growth_max"]), float(_BUDGET["growth_window_s"]),
           ("预热 %.0fs(来源=%s) 后取窗口上沿并冻结；窗口内不判" % (_warm, _wsrc)) if _warm > 0 else
           ("cold（ready 后稳定 %.0fs 且满 %d 次识别、静默 %.0fs，最长 %.0fs 强制）"
            % (GROWTH_SETTLE_S, GROWTH_WARM_CALLS, float(_BUDGET["growth_stable_s"]),
               float(_BUDGET["growth_freeze_max_s"]))),
           float(_BUDGET["ready_wait_s"]),
           GROWTH_SAMPLE_S, float(_BUDGET["drain_wait_s"])))
    if _gact == "off":
        log("增长回收处于 off：只记录/暴露涨幅，不做 restart/降档/告警（纯漂移诊断跑用）")
    log("CPU 亲和性：%s" % _AFFINITY["why"])
    # 2026-12-13（sense-worker-private-io P1）：DPI 档位只有 坐标.ensure_aware 一个来源，
    # 这里把「请求的 / 设上的 / 读回来的」一起打出来——设不上时要能看见真实档位（effective）。
    log("DPI 感知：requested=%s applied=%s effective=%s fallback=%s%s"
        % (_DPI.get("requested"), _DPI.get("applied"), _DPI.get("effective"),
           _DPI.get("fallback"), (" 错误=%s" % _DPI["error"]) if _DPI.get("error") else ""))
    # 2026-12-05 C3 排查用：把会影响 BLAS/ORT 线程数的环境变量记一行（worker 被核心拉起时才有价值）
    log("env 摘要 %s" % json.dumps({k: os.environ.get(k) for k in (
        "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
        "KMP_BLOCKTIME", "OMP_WAIT_POLICY", "TORCH_NUM_THREADS", "OMP_DYNAMIC",
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "SPINE_VISION_DEV")}, ensure_ascii=False))
    threading.Thread(target=_sampler, name="vw-mem", daemon=True).start()
    threading.Thread(target=_budget_watch, name="vw-budget", daemon=True).start()
    # 先起监听再加载模型：冷启要 8~30s，这段里 /health 必须答「我在、还没 ready」，
    # 否则核心会以为没人跑、再拉一个进程（两个进程同时抢 GPU 初始化）。
    try:
        # allow_reuse_address=False：Windows 上 SO_REUSEADDR 允许「两个进程绑同一端口」，
        # 那会让核心在端口被占时仍然以为拉起来了，且两边的请求随机落到谁手上（04:28 实测踩到）。
        # 关掉它，端口被占就 OSError → 本进程退出 → 核心侧立即拿到「拉起失败」。
        class _Srv(ThreadingHTTPServer):
            allow_reuse_address = False

        # 2026-12-06（fix-1）：只有「自己重启自己」拉起的子进程才等端口——
        # 旧进程 server_close 后仍有极短收尾窗口，子进程抢绑定会 OSError 直接退（22:30:37 实测踩到，
        # 结果重启后 10 分钟无人接管）。外部（核心/看门）启动依然失败即刻退出，保持原有语义。
        if os.environ.get("SPINE_VISION_RELAUNCH") == "1":
            _t_bind = time.time()
            while True:
                try:
                    srv = _Srv(("127.0.0.1", PORT), H)
                    break
                except OSError as e:
                    if time.time() - _t_bind >= BIND_WAIT_S:
                        raise
                    log("重启接管的子进程等端口释放：%r（已等 %.1fs / %.0fs）"
                        % (e, time.time() - _t_bind, BIND_WAIT_S))
                    time.sleep(0.5)
        else:
            srv = _Srv(("127.0.0.1", PORT), H)
    except OSError as e:
        log("监听 127.0.0.1:%d 失败：%r" % (PORT, e))
        return 1
    threading.Thread(target=_idle_watch, args=(srv, IDLE_EXIT), name="vw-idle", daemon=True).start()
    threading.Thread(target=_restart_watch, args=(srv,), name="vw-restart", daemon=True).start()
    log("视觉 worker 监听 127.0.0.1:%d（/health 免 token，/vision 与 /metrics 要 token）" % PORT)

    def _load():
        t0 = time.time()
        _STATE["loading"] = True
        try:
            r = load_models()
            log("模型加载完成 %dms dev=%s ocr_dev=%s ok=%s err=%s"
                % (int((time.time() - t0) * 1000), _STATE.get("dev"), _STATE.get("ocr_dev"),
                   bool(_STATE.get("ready")), json.dumps(r, ensure_ascii=False)[:300]))
        except Exception as e:
            log("模型加载失败（worker 仍然起监听，/vision 会如实回 unavailable）：%r" % (e,))
        finally:
            _STATE["loading"] = False
            _STATE["last_req"] = time.time()

    threading.Thread(target=_load, name="vw-load", daemon=True).start()
    _STATE["last_req"] = time.time()   # ready 之前的加载时间不算空闲
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            srv.server_close()
        except Exception:
            pass
        # 超限重启：端口已释放，再拉新进程接管（单实例探测保证不会双开）。
        if _RESTART.get("pending"):
            _relaunch_self()
    return 0


if __name__ == "__main__":
    sys.exit(main())
