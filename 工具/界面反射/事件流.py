# -*- coding: utf-8 -*-
r"""事件流.py —— 动作事件流（运行\事件流.jsonl）：脊髓所有动词共用的**唯一写入出口**。

2026-12-12（节点 ad584ae7）落地。口径（spec）：
  · 一处写入函数，所有动词共用 —— 脊髓统在 trace_begin / trace_end 里各调一次 emit()，
    那两处就是 `if __name__ == "__main__"` 里包住 main() 的唯一出口，任何动词（含走 HTTP
    服务、走子进程的）都必然经过，不靠各动词自己记得写。
  · 一行一落 —— 每行写完 flush + fsync 才返回；进程被 taskkill /F 打断，已写的行也在盘上。
  · seq 单调续号 —— 每次写入前锁住 .lock，从文件末尾反读最后一条的真实 seq +1，跨进程不撞号。
    删除/轮转文件后自动从头算，不靠内存缓存（缓存只用来省一次反读）。
  · 写失败不许让动作失败 —— emit() 吞掉一切异常，只回 None；写不进时再尽一份力记
    phase:"error" 到同一文件。动作照旧返回自己的回执。

字段（与 spec 字段表一致）：
  seq    自增序号（从 1 起，跨进程续号）
  ts     本地时间 "YYYY-MM-DD HH:MM:SS.mmm"
  phase  start | end | error
  verb   脊髓动词名（status / click / plan ...）
  target 动作落点（逻辑坐标 {"x","y"}，取不到 null）
  at     落点两套坐标 {"logical": [x,y]|null, "physical": [x,y]|null}，取不到就 null，不编
  gate   闸结论 {"verdict": "pass|refused|n/a|error", "ms": int|null, "target": "hwnd:123|none|..."}
  state  end 行的三态：true（做成了）/ false（没做成）/ "unknown"（不知道；拒绝、未验证）
  ms     本动词耗时（end）
  why    回执里的说明（end）
  pid    写这行的进程号（强杀后据此认出是谁写的）
  trace  与 训练\ui-detect\trace.jsonl 里同一条 trace 的 id
  target_hwnd   这一笔要框住的窗口句柄（start 行；HUD 靠它决定画哪个窗）
  target_rect   同上，[x, y, w, h] 物理像素（DWM 可见框口径，见下方「目标窗补齐」）
  target_src    target_hwnd 是怎么来的：null（没补/关掉）/ "arg"（事件或命令行已带）/ "fg"（前台窗）
  target_why    为什么是这扇：pt_abs / elem / front_by_design / fg_active_window:<原原因> …

测试接口（测试_事件流.py 直接用）：
  emit(phase, verb, ...)   ← 也接受 emit('end','x', at=..., gate=...)
  EV_PATH()                ← 当前落点文件
  at_of(point, scale)      ← 逻辑/物理两套坐标
  pipe_name(path=None)     ← 本账本的命名管道名（None = 不投递）
加速通道（2026-12-13，节点 373c5928）：
  每行**写完文件之后**（文件锁已放掉），把同一份 bytes 再投给 HUD 的命名管道（见 _PipeOut）。
  文件仍是唯一真相：管道没起/断了/写失败一律静默跳过，一行日志不刷，emit 照旧返回 seq ——
  只有文件时的行为逐字节不变。管道名按账本分域（sha1(归一化路径)[:12]），测试账本与
  生产账本永不串管。SPINE_EV_PIPE=off 可整体关掉（老 HUD / 排查用）。
变异档（只给测试用，正常运行为空）：
  SPINE_EV_MUT=noflush  去掉每行 flush（写不落盘，一行一落必然红）
  SPINE_EV_MUT=seq1     seq 每次从 1 开始（续号必然红）
目标窗补齐（2026-12-13，t6 / 成员 hud-emit，团队 spine-hud-finish）：
  start 行的 target_hwnd 为空时，出口按「事件/命令行已带的线索 → 前台窗」自动补齐，并补 target_rect；
  为什么在出口补：见下方「_target_for」前的段落。SPINE_EVT_TARGET=0 关闭自动补齐
  （关掉后 rec 与加这层之前逐字一致，只是不多 target_src 那个键）。
"""
import hashlib
import json
import os
import sys
import threading
import time

# 2026-12-13（issue events-two-seq-jsonl-writers / P1，decision=autofix）：
# 落盘 / 续号 / 锁 / 序列化**只留一份实现**，在 落盘.py；本模块不再自带平行版本。
# 原来 `_spill`（自己 os.open+fsync）、`_lock_file`（自己 msvcrt.LK_LOCK）、`_tail_last_seq`
# （自己反读 1MB 跳 seq_bad）与 窗口事件.py 的那三份规则不同，改一处另一处不知道。
# 现在这里只剩「怎么用」：每行 fsync=True（动作账本）、不轮转、尾巴 1MB、跳过 seq_bad/mut、
# 锁用 LK_LOCK 且**抢不到也照写**（理由见 _lock_file）。
try:
    import 落盘 as _落盘
except ImportError:                     # 被别的目录当脚本/模块拉起时，按本文件位置兜底
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import 落盘 as _落盘

# fix-5 C1：参数解析与 脊髓统.py 的 CLI 分发**共用同一份实现**（动词参数.py），
# 不在本模块再手写第二套。与 脊髓统 同进程时拿到的是同一个已配置过开关表的模块对象；
# 独立拉起时它按默认开关表工作，仍支持 `--key=value`。
try:
    import 动词参数 as _EV_VP
except ImportError:
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        import 动词参数 as _EV_VP
    except ImportError:
        _EV_VP = None

# 测试侧可用 SPINE_EV_BASE 隔离数据目录；生产默认不变
BASE = os.environ.get("SPINE_EV_BASE") or r"D:\嘎嘎大鱼"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(BASE, "运行", "事件流.jsonl")

# 最近一次写入的 seq / 文件大小：只用来省一次反读；文件变短（被删/被轮转）就作废重算。
_CACHE = {"path": None, "seq": 0, "size": -1}
# 待落盘的字节（只在 flush 时 os.write 到 fd）。正常运行时一行一 flush，这块永远是空的；
# noflush 变异档下它才攒东西——那是「没 flush 就不落盘」的真机制，不是靠 stdio 的缓冲碰运气。
_BUF = {"data": b""}
_BUF_MAX = 65536
# 本账本的续号口径（只是实参；规则实现在 落盘.py）。改这两个数等于改账本语义：
_TAIL_BYTES = 1048576                 # 反读末尾 1MB——一行一 fsync 的账本，1MB 足够覆盖
_SKIP_KINDS = ("seq_bad", "mut")      # 变异档写下的样本行，不参与取 max
_LOCK = {"f": None, "depth": 0}     # 2026-12-13 起不再自己用：锁交给 落盘.lock_file（保留旧名防外部引用）

# 2026-12-13（issue events-emit-not-thread-safe / P1）：进程内**线程**写锁。
# 它只管一件事：同一个进程里多个线程同时 emit 时，不许两个人一起进写入段。
# 为什么原来会坏：`_LOCK`（可重入文件锁）、`_CACHE`（续号缓存）、`_BUF`（待落盘字节）都是
# 模块级共享对象，而 `_LOCK["depth"]` 数的是**全进程**的进出层数 —— A 线程进 _put 把 depth
# 置 1，B 线程看到 depth>0 就当成「自己嵌套」直接放行：既不进 msvcrt 锁、也不排队。于是
# 两个线程同时做「反读最大 seq + 追加写」→ 撞号；同时往 `_BUF` 里 += 同一段 bytes → 撕裂、
# 重行（改前实测：20 线程×5 trace 应 200 行，实际 281 行、96 个重复 seq、5 行 JSON 撕裂，
# 同一 trace 出现 6 个 seq 全等的 start）。
# 用 RLock 不用 Lock：嵌套 emit（emit 的调用链里再 emit）必须还能进得去。
# **这层只管本进程**；跨进程的互斥仍然是 落盘.py 那套 msvcrt 文件锁（_lock_file/_unlock_file），
# 这里不重做、也不替代它。
_WRITE_LOCK = threading.RLock()


def _lock_file(path):
    """跨进程文件锁（同线程可重入）—— 实现与轮询策略在 落盘.lock_file。

    **拿不到锁也继续写**（刻意如此，别"修"）：账本是「动作发生过」的唯一证据，
    丢一行是永久缺口（HUD 从文件补偿、事后追责都靠它）；而少一次互斥最多让两行挤在一起，
    seq 仍由 `_CACHE` + 反读兜（下一行会重算）。所以这里只**尽力**串行：
    宁可两行抢锁失败叠在一起，也不要因为一个卡死的持锁进程让整条动作流停摆。
    blocking=True → msvcrt.LK_LOCK：系统自己重试约 10 秒，等不到就返回 False（不是抛），
    调用方照常往下写。
    """
    try:
        return _落盘.lock_file(path, blocking=True)
    except BaseException:               # 锁这一层永远不许把 emit 打断
        return False


def _unlock_file():
    try:
        _落盘.unlock_file()
    except BaseException:
        pass


# 2026-12-14 债 events-emit-fsync-unmeasured：emit 是点击/打字/定位热路径的必经出口，一行一 fsync，
# 但「每行 fsync 到底花了多少」以前一个数都没有——动作变慢时没法判断是不是它拖的，
# SPINE_EV_MUT=noflush 被谁打开也无从查。这里只记计数与耗时（不记内容、不加锁竞争：
# 全是 +1/+累加，用 _LOCK 已有的线程锁就够）。
_SPILL = {"n": 0, "fsync_n": 0, "fail_n": 0, "noflush_n": 0,
          "ms_sum": 0.0, "ms_max": 0.0, "bytes": 0}


def spill_stats():
    """落盘计数快照（指标出口用）。noflush 档命中次数单列，便于回答「noflush 是谁打开的」。"""
    with _WRITE_LOCK:            # 已持锁时 RLock 可重入，不会自锁
        d = dict(_SPILL)
    d["mut"] = _mut() or ""
    return d


def _spill_count(ok, ms, nbytes, do_fsync):
    """落盘记账：两个档都走这里（正常档 append_jsonl、noflush 档 _spill）。

    只做 +1/累加，不碰文件、不抛（emit 早已吞异常，记账更不该让动作失败）。
    """
    with _WRITE_LOCK:
        _SPILL["n"] += 1
        if do_fsync:
            _SPILL["fsync_n"] += 1
        else:
            _SPILL["noflush_n"] += 1
        _SPILL["ms_sum"] += ms
        if ms > _SPILL["ms_max"]:
            _SPILL["ms_max"] = ms
        if ok:
            _SPILL["bytes"] += nbytes
        else:
            _SPILL["fail_n"] += 1


def _spill(path, do_fsync=True):
    """把 _BUF 里的字节真正写到盘上。do_fsync=True 时再 fsync 一次（taskkill /F 也不丢）。

    实现是 落盘.append_bytes（O_APPEND 打开、写、可选 fsync、关闭）——和 窗口事件.py 落行
    走同一条底层路径，区别只有「谁决定什么时候写、fsync 不 fsync」：
    本模块正常档一行一写一 fsync；noflush 变异档攒够 64KB 才写一次且不 fsync。
    """
    data = _BUF.get("data") or b""
    if not data:
        return True
    _t0 = time.perf_counter()
    try:
        ok = _落盘.append_bytes(path, data, bool(do_fsync))
    except BaseException:
        ok = False
    _ms = (time.perf_counter() - _t0) * 1000.0
    _spill_count(bool(ok), _ms, len(data) if ok else 0, bool(do_fsync))
    if not ok:
        return False
    _BUF["data"] = b""
    return True


def EV_PATH():
    """当前落点：SPINE_EV_PATH 优先（测试用临时文件），否则 运行\事件流.jsonl。"""
    p = (os.environ.get("SPINE_EV_PATH") or "").strip()
    return p or DEFAULT_PATH


def _mut():
    return (os.environ.get("SPINE_EV_MUT") or "").strip().lower()


def _now_ts():
    t = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)


def _ms(v):
    """闸耗时：只收非负整数毫秒/秒以外的怪值一律 None（不编）。

    2026-12-14 债 events-emit-fields-vs-receipt：规则本体搬到 `回执.norm_ms`（回执同口径），
    这里只转发。名字留着：模块内 6 处调用点与外部探针都按 `_ms` 找。
    """
    import 回执 as _R
    return _R.norm_ms(v)


def _num(v):
    try:
        if isinstance(v, bool):
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            s = str(v).strip()
            if s[:2].lower() in ("0x",):
                return int(s, 16)
            return None
    except (TypeError, ValueError):
        return None


def _rect4(v):
    """窗口矩形 [x, y, w, h]（屏幕物理像素）；形状/数字不对一律 null。

    2026-12-12（节点 4fb893ef）：start 行的 target_rect 只收这一种形状，与 hud_frame 的
    _rect_of 对齐。w/h ≤ 0 的当没有——零宽矩形贴不出框，写进流里只会让人以为有目标。
    """
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    out = []
    for x in v:
        n = _num(x)
        if n is None:
            return None
        out.append(n)
    if out[2] <= 0 or out[3] <= 0:
        return None
    return out


def at_of(point, scale=None):
    """落点两套坐标。

    point 是脊髓的落点（契约=屏幕**物理**像素，见 坐标.py）；scale 是该点所在显示器的缩放
    （坐标.scale_at，查不到就 1.0）。物理取整原样；逻辑=物理/scale，取不到 scale 就留 null
    （宁愿空着，也不拿物理冒充逻辑——那是编）。point 取不到 → 两项都 null。
    """
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        return {"logical": None, "physical": None}
    x, y = _num(point[0]), _num(point[1])
    if x is None or y is None:
        return {"logical": None, "physical": None}
    phys = [x, y]
    try:
        s = float(scale if scale is not None else 1.0)
    except (TypeError, ValueError):
        s = 1.0
    if s <= 0:
        return {"logical": None, "physical": phys}
    return {"logical": [int(round(x / s)), int(round(y / s))], "physical": phys}


from 事件读 import read_new, ts_ms       # noqa: E402  （实现见 事件读.py，零依赖叶子）


def _tail_last_seq(f, size):
    """从文件末尾反读，找最后一条能解析且带 int seq 的行。不假设「最后一行一定是好的」。

    规则（反读多大尾巴、哪些行算坏样本）只在 落盘.tail_seq；本模块的 override 是
    tail_bytes=1MB + skip_kinds=("seq_bad","mut")。

    变异档（--变异 seq1）故意把 seq 压成 1，那几行是本模块自己写下的「坏样本」，标了
    mut/seq_bad。续号只认真实动作的行：遇到 seq_bad 就跳过，否则一次变异会把后面的
    真实动作永久拖回 1、2、3……（2026-12-12 实测踩到过）。
    """
    try:
        return _落盘.tail_seq(f, size, _TAIL_BYTES, _SKIP_KINDS)
    except BaseException:
        return 0


# ── 命名管道：事件的加速通道（文件仍是唯一真相）──────────────────────────────
# 2026-12-13（节点 373c5928）：emit 写完文件后，把**同一份 bytes** 再投给 HUD 的命名
# 管道。管道没起/断了/写失败：静默跳过，一行日志不刷，emit 照旧返回 seq —— 行为与只有
# 文件时逐字节一致。管道名按**账本**分域（sha1(归一化路径)[:12]），测试账本与生产账本
# 永远不会串到同一条管道上。
PIPE_PREFIX = "spine_ev_"
_PIPE_OFF = ("off", "0", "no", "none", "false")
# 失败后多久不再重试（秒）：HUD 没起时不必每行都 CreateFile 一次；
# 0.25s 足够让「HUD 重启」在一两个动作内重新接上（完成判定 3 要求 5s 内）。
_PIPE_RETRY_S = 0.25
# 投递锁最多等多久（秒）：拿不到就丢掉这一条（丢的那行还在文件里，HUD 靠文件补偿）。
# 这是「不新增阻塞点」的落地——管道永远不许把动作线程按在锁上。
_PIPE_LOCK_WAIT = 0.02
# 单次写的硬上限（毫秒）：HUD 被挂起/冻结时管道缓冲会满，WriteFile 就会一直等对端读。
# 2026-12-13（fix-1 m1）：句柄按 FILE_FLAG_OVERLAPPED 打开，写用 OVERLAPPED + 这个超时；
# 超时就 CancelIoEx + 关句柄 + 退避——动作线程最多被按 10ms，绝不无限等。
_PIPE_WRITE_TIMEOUT_MS = 10


def _norm_ev_path(path):
    """与 eye-test\\hud_frame.py 的 _norm_ev_path 同一口径（两边各留一份，注释互指）。

    abspath → 反斜杠统一 → 小写。同一本账不管怎么写都落到同一个管道名，
    不同账本（测试/生产）绝不会串。
    """
    p = "" if path is None else str(path).strip()
    if not p:
        return p
    try:
        p = os.path.abspath(os.path.expanduser(p))
    except (OSError, ValueError):
        pass
    return p.replace("/", "\\").lower()


def pipe_name(path=None):
    """本账本对应的管道名（不含 \\\\.\\\\pipe\\\\ 前缀）；None = 本次不投递。

    SPINE_EV_PIPE 覆盖：off/0/no/none/false → 关闭；其他值 → 当作管道名（可带前缀）。
    """
    v = (os.environ.get("SPINE_EV_PIPE") or "").strip()
    if v:
        if v.lower() in _PIPE_OFF:
            return None
        return v if v.lower().startswith("\\\\.\\pipe\\") else PIPE_PREFIX + v
    norm = _norm_ev_path(path or EV_PATH())
    if not norm:
        return None
    return PIPE_PREFIX + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


_INVALID_HANDLE = None   # 首次用到时按 ctypes 的值填（-1 的指针宽度形式）
_FILE_FLAG_OVERLAPPED = 0x40000000
_ERROR_IO_PENDING = 997
_OVERLAPPED = None       # ctypes 结构类，首次用到时建（False = 不可用）


def _overlapped_type():
    """OVERLAPPED 结构（重叠写要它承载事件与偏移）；非 Windows / 建不出返回 None。"""
    global _OVERLAPPED
    if _OVERLAPPED is not None:
        return _OVERLAPPED or None
    try:
        import ctypes

        class _OV(ctypes.Structure):
            _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                        ("Offset", ctypes.c_uint32), ("OffsetHigh", ctypes.c_uint32),
                        ("hEvent", ctypes.c_void_p)]
        _OVERLAPPED = _OV
    except Exception:
        _OVERLAPPED = False
    return _OVERLAPPED or None


def _kernel32():
    """kernel32 句柄/写接口；非 Windows 或初始化失败返回 None（= 不投递）。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
    except Exception:
        return None
    try:
        k.CreateFileW.restype = ctypes.c_void_p
        k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                  ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                  ctypes.c_void_p]
        k.WriteFile.restype = ctypes.c_int
        k.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.CloseHandle.restype = ctypes.c_int
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.WaitNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        # 2026-12-13（fix-1 m1）：重叠写要的四件套 —— 事件、等、取结果、取消
        k.CreateEventW.restype = ctypes.c_void_p
        k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_wchar_p]
        k.WaitForSingleObject.restype = ctypes.c_uint32
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.GetOverlappedResult.restype = ctypes.c_int
        k.GetOverlappedResult.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_uint32), ctypes.c_int]
        k.CancelIoEx.restype = ctypes.c_int
        k.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    except Exception:
        return None
    global _INVALID_HANDLE
    try:
        _INVALID_HANDLE = ctypes.c_void_p(-1).value
    except Exception:
        _INVALID_HANDLE = None
    return k


class _PipeOut(object):
    """命名管道客户端：一行一投，失败即丢、不刷日志、不拖慢动作。

    线程安全：一把**极短**的锁只护住「取句柄 + 写一次」。拿不到锁就丢这一条
    （那行在文件里，HUD 从文件补偿）。句柄一坏就关掉；_bad_until 之前不再尝试，
    HUD 重启后自然重接 —— 不建后台线程、不留僵尸句柄。
    """

    def __init__(self):
        self._h = None
        self._name = None
        self._bad_until = 0.0
        self._lock = threading.Lock()
        self._k32 = _kernel32()
        # 重叠写：一个自动复位事件 + 一份 OVERLAPPED（每次写前清零）。建不出就整体不投递：
        # 宁可不走管道，也不留一条会无限等对端的同步写路径（fix-1 m1）。
        self._ev = None
        self._ov = None
        _ovt = _overlapped_type()
        if self._k32 is not None and _ovt is not None:
            try:
                self._ev = self._k32.CreateEventW(None, 0, 0, None)
                if self._ev:
                    self._ov = _ovt()
            except Exception:
                self._ev = None
        if not self._ev:
            self._k32 = None

    def _close_locked(self):
        h, self._h, self._name = self._h, None, None
        if h is not None and self._k32 is not None:
            try:
                self._k32.CloseHandle(h)
            except Exception:
                pass

    def _open(self, name):
        full = name if name.lower().startswith("\\\\.\\pipe\\") else "\\\\.\\pipe\\" + name
        try:
            # 只有「管道在但实例都忙」才会真等；不存在时立即失败返回。
            self._k32.WaitNamedPipeW(full, 5)
            # FILE_FLAG_OVERLAPPED：写挂在对端不读时可以用 WaitForSingleObject 超时掐断
            h = self._k32.CreateFileW(full, 0x40000000, 0, None, 3,
                                      _FILE_FLAG_OVERLAPPED, None)
        except Exception:
            return None
        if not h or (_INVALID_HANDLE is not None and h == _INVALID_HANDLE):
            return None
        return h

    def _cancel_locked(self, ov):
        """掐掉挂起中的写并丢弃句柄：半行写进去会把对端的分帧弄乱，宁可重连。"""
        import ctypes
        h = self._h
        if h is not None and self._k32 is not None:
            try:
                self._k32.CancelIoEx(h, ctypes.byref(ov))
            except Exception:
                pass
        self._close_locked()
        self._bad_until = time.monotonic() + _PIPE_RETRY_S

    def send(self, line):
        """投一行（含结尾换行）。True=写进管道，False=没投/丢了。任何异常都不外抛。"""
        if not line or self._k32 is None:
            return False
        try:
            name = pipe_name()
        except Exception:
            return False
        if not name:
            return False
        now = time.monotonic()
        if now < self._bad_until:
            return False
        if not self._lock.acquire(timeout=_PIPE_LOCK_WAIT):
            return False
        try:
            h = self._h
            if h is None or self._name != name:
                self._close_locked()
                h = self._open(name)
                if h is None:
                    self._bad_until = now + _PIPE_RETRY_S
                    return False
                self._h, self._name = h, name
            import ctypes
            n = ctypes.c_uint32(0)
            buf = ctypes.create_string_buffer(bytes(line), len(line))
            # 重叠写：WriteFile 要么立即完成，要么返回 ERROR_IO_PENDING；
            # 挂起时最多等 _PIPE_WRITE_TIMEOUT_MS，到点取消并退避（fix-1 m1）。
            ov = self._ov
            ctypes.memset(ctypes.byref(ov), 0, ctypes.sizeof(ov))
            ov.hEvent = self._ev
            ok = self._k32.WriteFile(h, buf, len(line), ctypes.byref(n), ctypes.byref(ov))
            if not ok:
                if ctypes.get_last_error() != _ERROR_IO_PENDING:
                    self._close_locked()
                    self._bad_until = time.monotonic() + _PIPE_RETRY_S
                    return False
                if self._k32.WaitForSingleObject(self._ev, _PIPE_WRITE_TIMEOUT_MS) != 0:
                    self._cancel_locked(ov)
                    return False
                n.value = 0
                if not self._k32.GetOverlappedResult(h, ctypes.byref(ov),
                                                     ctypes.byref(n), 0):
                    self._close_locked()
                    self._bad_until = time.monotonic() + _PIPE_RETRY_S
                    return False
            if n.value != len(line):
                self._close_locked()
                self._bad_until = time.monotonic() + _PIPE_RETRY_S
                return False
            return True
        except Exception:
            try:
                self._close_locked()
            except Exception:
                pass
            self._bad_until = time.monotonic() + _PIPE_RETRY_S
            return False
        finally:
            try:
                self._lock.release()
            except Exception:
                pass


_OUT = _PipeOut()

# 2026-12-13（fix-3 / C1）：「本线程是不是最外层」只能看**本线程**的进出层数。
# 原来判 `_LOCK["depth"] == 0`，而 _LOCK 是模块级共享 dict —— 它计的是「全进程有几层 emit 在飞」：
# 8 线程并发 emit 时，只要别的线程还压在 _put 里，本线程这一行就永远 depth != 0，投递被静默跳过
# （review-3 实测 8×40 只有 6 条进管道；修前基线见 temp\r3\c1_prefix_conc8.json = 12/320）。
# 这里只**加**一个线程级计数，`_lock_file` / `_unlock_file` / `_spill` 一行不动（那是写盘逻辑，
# 基线是内联版）。threading.local 随线程生灭，没有跨线程可见的脏值。
_TLS = threading.local()


def _tls_in():
    """本线程进 _put 的层数 +1（与 _tls_out 成对，进出都在 _put 里）。"""
    d = int(getattr(_TLS, "depth", 0) or 0) + 1
    _TLS.depth = d
    return d


def _tls_out():
    """本线程退出一层，返回剩余层数；0 = 本线程已在最外层（这一行可以投递）。"""
    d = int(getattr(_TLS, "depth", 1) or 1) - 1
    if d < 0:
        d = 0
    _TLS.depth = d
    return d


def _put(rec):
    """唯一写入口：线程锁 → 文件锁 → 续 seq → 追加一行 → flush(+fsync) → 解锁。返回写下的 seq 或 None。

    任何异常都在这里被吃掉：事件流坏了不许连累动作（调用方拿到 None 继续走自己的路）。

    2026-12-13（evsthread / P1）：最外层加 `_WRITE_LOCK`（进程内线程锁）。拿到它之后才去
    `_lock_file`，临界区一直到把 seq、行、缓存都落定、文件锁放掉为止 —— **读最大 seq 和写盘
    必须在同一段里**，只锁写不锁读照样撞号（改前就是这样撞的）。放锁顺序：先 _unlock_file()
    （跨进程）再 _WRITE_LOCK.release()（进程内），管道投递在两者之后。
    """
    path = EV_PATH()
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    # 2026-12-13（节点 373c5928）：本次真正落盘成功时填 (seq, line)——投递用；
    # 失败路径保持 None，finally 里就不投（管道里不许有文件里没有的行）。
    _done = None
    lockf = path + ".lock"
    _WRITE_LOCK.acquire()
    try:
        _lock_file(lockf)
    except BaseException:
        # 拿文件锁这一步真抛也得把线程锁还回去（_lock_file 现在全路径吞异常，但别赌以后）。
        try:
            _unlock_file()
        except Exception:
            pass
        _WRITE_LOCK.release()
        raise
    try:
        # 2026-12-13（fix-4 / review-4 m1）：`_tls_in()` 从 `try:` 之前挪到这里——`_lock_file` 在 try 外，
        # 它一旦真抛（现在全路径吞异常不代表以后不抛），旧位置会只加不减，本线程此后永久不投递且无声。
        # 挪进 try 后：_lock_file 抛 → 从未 +1，无需求 −1；进入 try 之后任何路径都由 finally 配平。
        _tls_in()
        size0 = 0
        try:
            size0 = os.path.getsize(path)
        except OSError:
            size0 = 0
        if _mut() == "seq1":
            seq = 1
        else:
            if _CACHE.get("path") != path or _CACHE.get("size") != size0 or size0 <= 0:
                # 反读口径（读多大尾巴、哪些行算坏样本）只在 落盘.next_seq；这里只留
                # 「文件没变就信缓存」的捷径。rotated=False：本账本不轮转，没有 .1 可兜底
                # ——轮转是窗口事件.py 的策略，不要在这里偷偷继承。
                last = _落盘.next_seq(path, _TAIL_BYTES, _SKIP_KINDS, rotated=False)
                # 反读到的和内存缓存取大：防别的写者刚写完、缓存还没更新
                _CACHE.update({"path": path, "seq": max(int(last or 0), int(_CACHE.get("seq") or 0)), "size": size0})
            seq = int(_CACHE.get("seq") or 0) + 1
        out = dict(rec)
        out["seq"] = seq
        # 序列化口径只有 落盘.jsonl_line 一份：这里要的 str 和 append_jsonl 落的 bytes 同源，
        # 所以管道投递出去的那份与盘上逐字节相同。
        line = _落盘.jsonl_line(out).decode("utf-8")
        if _mut() != "noflush":
            # 正常档：一行一次 append_jsonl。锁已经在外层持着（跨进程 .lock），所以 lock=False；
            # **fsync=True 是动作账本的硬要求**——被 taskkill /F 打断后，这一行仍必须在盘上。
            # 不轮转：账本是增量读的游标，切成 .1 会让读端漏读（谁 fsync、谁轮转是业务口径）。
            _t0 = time.perf_counter()
            res = _落盘.append_jsonl(path, out, seq=seq, fsync=True, lock=False,
                                     tail_bytes=_TAIL_BYTES, skip_kinds=_SKIP_KINDS)
            # 2026-12-14 债 events-emit-fsync-unmeasured：正常档这里是真正的热路径
            # （点击/打字/定位每次 emit 都过），计时与计数都落在一处。
            _spill_count(res.get("seq") is not None,
                         (time.perf_counter() - _t0) * 1000.0,
                         len(line.encode("utf-8")), True)
            if res.get("seq") is None:
                # 落盘失败：字节按旧行为留在 _BUF，下一次 _spill 一起冲出去（旧实现同样不丢）。
                _BUF["data"] = (_BUF.get("data") or b"") + line.encode("utf-8")
                _CACHE.update({"path": path, "seq": seq, "size": -1})
                return None
        else:
            _BUF["data"] = (_BUF.get("data") or b"") + line.encode("utf-8")
            if len(_BUF["data"]) >= _BUF_MAX:
                # 变异档也要有个上限：攒到 64KB 才落盘，保证变异档本身不会把内存吃爆
                if not _spill(path, False):
                    return None
        try:
            _CACHE.update({"path": path, "seq": seq, "size": os.path.getsize(path)})
        except OSError:
            _CACHE.update({"path": path, "seq": seq, "size": -1})
        _done = (seq, line)     # 到这儿=文件已 fsync、马上返回这个 seq
        return seq
    except Exception:
        return None
    finally:
        _unlock_file()
        # 2026-12-13（evsthread / P1）：文件锁放掉之后才放线程锁 —— 临界区到此结束（seq 已写进
        # 文件、_CACHE 已更新）。管道投递排在它后面：投递最多被按 10ms（_PIPE_WRITE_TIMEOUT_MS），
        # 不该让整个进程的 emit 陪着等。
        _WRITE_LOCK.release()
        _outer = (_tls_out() == 0)

        # 2026-12-13（节点 373c5928）：投递落在**文件锁已放掉之后**（同一 finally 里，
        # 紧接 _unlock_file()）。只在本线程最外层投 —— fix-3 C1 把判据从进程级 `_LOCK["depth"]`
        # 换成线程级 `_TLS`（原来别的线程一进 _put，本线程就整条不投）。仍然只在最外层投的理由：
        # 嵌套 emit 的内层那一行已经 fsync 进文件，而它退出时文件锁还在（别层持有），此时投递会把
        # 锁按在 IPC 上最多 10ms；内层行由 HUD 从文件补偿。noflush 变异档不投（那行还没落盘）。
        # 失败即丢，不外抛、不刷日志。
        if _done is not None and _outer and _mut() != "noflush":
            try:
                _OUT.send(_done[1].encode("utf-8"))
            except Exception:
                pass


# ── 2026-12-13（t6 / 成员 hud-emit，团队 spine-hud-finish）：start 行自动补齐目标窗 ──
# 病根（用户 2026-12-13 16:09 原话：「根本就没发生，别的会话在测脊髓时根本没可视化，使用脊髓时
# 根本没可视化」）：脊髓各动词的 start 行常常不带 target_hwnd，HUD 收到事件却没对象，屏幕上一个
# 框都不画（hud_frame.log 实证 orphan_end verb='issue' hwnd=None）。生产账本 18,899 行 start 相
# 统计：click 3245/带窗 1924、verify 294/64、status 541/7、mem 266/0、verbs 393/0、act 196/7、
# scroll 183/64 —— 一半事件落在「没对象」里。病在各动词各记得各的，所以补齐放在**唯一出口**：
# 谁传了就不动，谁没传就补 —— 任何用法（含走 HTTP 服务、子进程的）都出框。
#
# 口径（复用本机既有实现，不自己发明）：
#   · rect 以 DWM 可见框为主（DwmGetWindowAttribute, DWMWA_EXTENDED_FRAME_BOUNDS=9）——
#     eye-test\hud_frame.py:700-723 的 visible_rect 用的就是它（常量在 :657），事件 rect 与画框
#     口径同源才不会偏。
#   · DWM 拿不到才退 GetWindowRect，并**扣掉不可见缩放边框**：本机记事本实测
#     GWR=(285,285,783,735) vs DWM=(292,285,776,728) → 逐边差 (7,0,7,7)，即 hint_d=7、
#     四边 (左,上,右,下)=(7,0,7,7)。这两个数是实测的，不是猜的。
#     （hud_frame.HINT_TOL = max(2.0, 8*SCALE) 是「两套坐标算不算同一扇窗」的容差，不是扣边框
#      的量，别混用。最大化 Chromium 窗四周是 11px，扣 7 只对普通窗准 —— 所以 DWM 优先。）
#   · DPI：本进程是 unaware 档（裸 GetWindowRect 得虚拟化坐标，×1.5：notepad 100/332 vs 真实
#     150/498），量之前临时抬到 PMv2、量完复位 —— 与 脊髓统._ev_rect_of 同一手法，不永久改档
#     （永久改会让 感官/动 的裸坐标换了单位）。
#   · 来源优先级：① 事件/命令行已带的线索（target_hwnd → target 里的 hwnd → gate.target
#     "hwnd:123" → argv --hwnd → argv --window 精确全标题 FindWindowW）
#     ② GetForegroundWindow()。写 target_src 说明来源（arg / fg），拿不到就照旧写空。
#   · rect 只在空着时补（按上面同一口径）；调用方给了就不动，两个理由：
#       ① 脊髓统的 rect 是 GetWindowRect 口径（左/右/下各多 7px 不可见边框），事件改成 DWM 口径
#          会让 测试_plan批量.py 的 Fh2（tol=2px，拿回执 window_rect 对事件 rect）变红；
#       ② 用不着：hud_frame 正常路径是按 hwnd 自己 visible_rect() 重量 DWM 可见框，事件 rect 只在
#          「窗口摸不到」时兜底（eye-test\hud_frame.py:1821-1860）。所以这边不改别人的数。
#   · 「没有窗口语义」的动词（status/verbs/windows/mem/lease… 读命令）不补 —— 与
#     脊髓统._EV_NO_TARGET_VERBS 同口径（那处注释：读状态也框一个窗＝假目标）。
#   · 便宜：每事件最多一次 GetForegroundWindow + 一次量框；**不 EnumWindows 全扫、不模糊匹配
#     标题**。补不上一律返回空，绝不抛异常打断动词主流程。
_HINT_D = 7                       # 本机实测：GWR 与 DWM 可见框每边最多差 7px
_HINT_SIDES = (7, 0, 7, 7)        # (左, 上, 右, 下)
_DWMWA_EXTENDED_FRAME_BOUNDS = 9  # 与 hud_frame.py:657 同一个值
# 与 脊髓统._EV_NO_TARGET_VERBS 同口径（那份是「判据 3 断言这批动词不带目标」的权威，这份跟着它）
_START_NO_TARGET_VERBS = frozenset({
    "status", "verbs", "windows", "window", "list-windows", "mem", "lease",
    "os", "ps", "ledger", "plan", "task", "sense", "lessons", "vitals",
    "selfcheck", "gate", "models", "record", "arc", "icons", "popups",
})
_API = {"api": None}   # 只缓存只读的 Win32 API 句柄；argv/rel 每次按当前 sys.argv 现解析

# ── 2026-12-13（t13 / 成员 hud-emit）：真耦合 —— 目标必须是这次动作真正作用的窗口 ──
# 她的判词（用户 2026-12-13 17:22 原话）：「都要真耦合，要操作可视化」。t6 把「没目标就退前台窗」
# 当兜底，实盘上就是**假耦合**：框冒出来了，框的却是「当时谁在前面」，不是它动手的地方。这里按
# 动作语义把来源定死：
#   · 坐标动词带落点 → WindowFromPoint(x,y) → GetAncestor(GA_ROOT)：src="pt"。**落点优先于
#     命令行 --hwnd**——它真碰的地方才算目标。drag 看起点，起点拿不到才看终点。
#   · 元素动词（act/find/elements/settext/see/menu/menupath/choose/verify/focus）→ 元素所属
#     顶层窗（GA_ROOT）：src="elem"。元素句柄由调用方经 target.hwnd / target_hwnd 给；给不出
#     就是**没目标**，不拿别的东西冒充。
#   · 天生发给焦点窗的动词（key/keys/keyseq/type/hotkey/press，以及不带落点的 scroll）→ 前台窗，
#     src="fg" 且 why="front_by_design"：这是**真目标**，与被禁掉的兜底前台分开记。
#   · 其余推不出来 → 不写 target_hwnd，写 target_unknown:true，HUD 不画框（宁可不显示，不许假装）。
#   · 老行为（一律退前台窗）只在 HUD_TARGET_FG_FALLBACK=1 时恢复，**默认关**。
# ── 2026-12-14（节点 73fc38d0 / fix-2 C1）：三档目标语义 ──
#   a) 动作有天然目标（--window/--hwnd/落点窗口/元素所属窗）→ 记那个窗口；
#   b) 动作按自身语义会在前台窗口上真实执行（key/type 无窗、无落点 scroll、
#      省略 --window 的 act --name 等）→ 记发出瞬间的活动顶层窗口（_fg_top）；
#   c) 被任何守卫拒绝、实际没有执行 → 一律 null + target_why（脊髓统 延迟 start 时
#      以 reject 原因补写；_target_for 的 reject 入口直接返回 null+why）。
# 只有 _ACTION_VERBS 里真实存在于 CLI 分派的动作 verb 才按 b 兜底；查询类与 msg --list
# 只读路径一个字都不变（它们没有「动手的那个窗」）。
_COORD_VERBS = frozenset({"click", "rclick", "dbl", "dclick", "hover", "move", "drag", "scroll"})
_ELEM_VERBS = frozenset({"act", "find", "elements", "settext", "see", "menu", "menupath",
                         "choose", "verify", "focus", "msg"})
_KEY_VERBS = frozenset({"key", "keys", "keyseq", "type", "hotkey", "press"})
# 动作类白名单（与 CLI 分派一致，只列真实存在的 14 个动作动词）；脊髓统 用它在执行点写 start 行
_ACTION_VERBS = frozenset({
    "click", "rclick", "dbl", "drag", "scroll", "type", "key",
    "act", "hover", "focus", "menu", "menupath", "msg", "settext",
})
# 同一 verb 既有只读子路径又有动作子路径：当前 argv 带这个旗标才按动作类算。
# text/see 不带 --click 是查询；msg 的只读 --list 在 _action_verb_now 里单独排除。
_CONDITIONAL_ACTION_VERBS = {"text": "--click", "see": "--click"}
_CLI_ACTION_VERBS = frozenset(set(_ACTION_VERBS) | set(_CONDITIONAL_ACTION_VERBS))
_GA_ROOT = 2
_DESKTOP_CLASSES = frozenset({"progman", "workerw"})   # 桌面的根窗：点上去不算「有目标」


def _action_verb_now(verb):
    """fix-3 C3/m1：当前命令行下此 verb 是否算动作类（会动输入/改界面）。
    text/see 只有带 --click 才是动作类，不带 --click 是只读查询；
    msg --list 是只读查询；其余以 _ACTION_VERBS 为准。"""
    v = str(verb or "").strip().lower()
    if v in _CONDITIONAL_ACTION_VERBS:
        return _flag_on(_CONDITIONAL_ACTION_VERBS[v])
    if v == "msg" and _flag_on("--list"):
        return False
    return v in _ACTION_VERBS


def _fg_fallback_on():
    """HUD_TARGET_FG_FALLBACK=1/on/true/yes 才恢复「退前台窗」；默认关（真耦合）。"""
    try:
        v = (os.environ.get("HUD_TARGET_FG_FALLBACK") or "").strip().lower()
    except Exception:
        return False
    return v in ("1", "on", "true", "yes")


def _tgt_on():
    """SPINE_EVT_TARGET=0/off/false/no 关闭；没设或空值都算开（默认开）。"""
    try:
        v = (os.environ.get("SPINE_EVT_TARGET") or "").strip().lower()
    except Exception:
        return True
    return v not in ("0", "off", "false", "no")


def _api():
    """user32 / dwmapi 句柄：第一次真要量框才建，平时连 ctypes 都不 import。"""
    if _API["api"] is not None:
        return _API["api"]
    api = {}
    try:
        import ctypes
        import ctypes.wintypes as wt
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = ctypes.c_void_p
        u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.RECT)]
        u.GetWindowRect.restype = ctypes.c_bool
        u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        u.FindWindowW.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        # 2026-12-13（t13）：真耦合要「这个落点上是谁」——一次 WindowFromPoint + 一次 GA_ROOT。
        # 仍然不枚举窗口表（EnumWindows 全扫是明令禁止的），只问系统「这一点」。
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.GetAncestor.restype = ctypes.c_void_p
        u.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        u.GetClassNameW.restype = ctypes.c_int
        u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        u.GetCursorPos.restype = ctypes.c_bool
        u.IsWindow.argtypes = [ctypes.c_void_p]
        u.IsWindow.restype = ctypes.c_bool
        d = ctypes.WinDLL("dwmapi")
        d.DwmGetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                            ctypes.c_void_p, ctypes.c_uint]
        d.DwmGetWindowAttribute.restype = ctypes.c_long
        api = {"ctypes": ctypes, "wt": wt, "u": u, "d": d}
    except Exception:
        api = {}
    _API["api"] = api       # 失败也记住（记成空表），不每个事件重试 import
    return api


def _hxnum(v):
    """123 / "123" / "0x7b" / "hwnd:123" → int；认不出返回 None（bool 不算数）。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v or None
    if isinstance(v, str):
        s = v.strip().lower()
        if s.startswith("hwnd:"):
            s = s[5:].strip()
        if not s:
            return None
        try:
            n = int(s, 16) if s.startswith("0x") else int(s)
        except Exception:
            return None
        return n or None
    return None


def _ev_view():
    """当前这次调用的参数视图：复用 动词参数.解析()（与 脊髓统 arg()/has() 同一口径）。

    它按 `_SRC`（脊髓统 main(argv) 注入的命令行）或 sys.argv 现读现算并按 argv 缓存，
    plan 同进程每步换 argv 不会吃上一步的缓存。解析器不可用时返回 None（只可能发生在
    模块损坏/被搬走，正常同目录部署不会走到）。
    """
    if _EV_VP is None:
        return None
    try:
        return _EV_VP.解析()
    except Exception:
        return None


def _argv():
    """当前命令行的值参数表 `{"--key": value}`；`--key value` 与 `--key=value` 同口径。

    与 脊髓统.py 的 arg() 读的是同一个视图（动词参数.视图.opts），不另写第二套扫描。
    """
    d = {}
    v = _ev_view()
    if v is not None:
        try:
            for k, val in v.opts.items():
                d["--" + k] = val
        except Exception:
            pass
    return d


def _flag_on(flag):
    """本次命令行是否带了开关 flag —— 与 脊髓统 has()/动词参数.有 同口径：**出现即开**。

    fix-5 m1：CLI 分发读的是 has("--click")/has("--rel")/has("--list")，即 ``--click=0``
    依然算带了开关（会走点击/相对坐标/列表子路径）。事件判定必须与**实际分发**一致，
    所以这里不再把 =0/false/no/off 当关。
    """
    v = _ev_view()
    if v is None:
        return False
    try:
        name = str(flag or "")
        if name.startswith("--"):
            name = name[2:]
        return bool(v.有(name))
    except Exception:
        return False


def _rel_on():
    """本次命令行带了 `--rel` 吗？—— 决定 --x/--y 是客户区相对还是屏幕绝对。

    CLI 的 guard_common 用 has("--rel")（出现即算，含 `--rel=0`），事件这边同口径。
    """
    return _flag_on("--rel")


def _declared_window_why(verb):
    """fix-6：当前 argv 显式给了 --window/--hwnd（focus 的 --name 同义）但解析失败时的原因串。

    只在「显式声明了窗、却没有解析出窗」时返回非空串：给调用方在 start 行写
    target_hwnd=null / target_rect=null / target_why=<原因>，禁止再退活动顶层窗。
    没有显式窗口、或明说 @fg/fg（允许按前台）时返回 None。
    """
    try:
        av = _argv() or {}
        v = str(verb or "").strip().lower()
        has_w = _flag_on("--window")
        has_h = _flag_on("--hwnd")
        has_n = (v == "focus" and not has_w and _flag_on("--name"))
        if not (has_w or has_h or has_n):
            return None
        parts = []
        if has_w:
            raw = av.get("--window")
            s = str(raw if raw is not None else "").strip()
            if s.lower() in ("@fg", "fg"):
                return None                      # 明说前台：允许按活动顶层窗
            parts.append("--window 为空" if not s else "--window 未找到窗口：%s" % s)
        if has_h:
            raw = av.get("--hwnd")
            parts.append("--hwnd 非法或窗口不存在：%s" % ("" if raw is None else raw))
        if has_n:
            raw = av.get("--name")
            s = str(raw if raw is not None else "").strip()
            if s.lower() in ("@fg", "fg"):
                return None
            parts.append("--name 为空" if not s else "--name 未找到窗口：%s" % s)
        return ("declared_window_unresolved：" + "；".join(parts))[:200]
    except Exception:
        return None


def _clue_hwnd(target, gate):
    """① 事件/命令行已带的窗口线索。只精确命中：不枚举窗口表、不模糊匹配标题。"""
    if isinstance(target, dict):
        for k in ("hwnd", "target_hwnd", "window_hwnd"):
            h = _hxnum(target.get(k))
            if h:
                return h
    if isinstance(gate, dict):
        h = _hxnum(gate.get("target"))    # 闸判的就是这扇窗："hwnd:123" / "none"
        if h:
            return h
    av = _argv() or {}
    h = _hxnum(av.get("--hwnd"))
    if h:
        return h
    t = av.get("--window")
    if isinstance(t, str) and t.strip():
        api = _api()
        u = api.get("u")
        if u:
            try:
                h = int(u.FindWindowW(None, t.strip()) or 0)
            except Exception:
                h = 0
            if h:
                return h
    return None


def _argv_window_hwnd():
    """命令行**声明**的目标窗：`--hwnd N` / `--window N|标题`（精确命中）。不看 target/gate。

    与 `_clue_hwnd` 的分工：那个是「任何来源的线索」（含脊髓统回传给事件的 target.hwnd）；
    坐标动词要判「声明窗 vs 落点窗」是否同一扇，只认**调用方命令行里说的那扇**，
    否则脊髓统把命中的窗回填进 target.hwnd，就变成自己跟自己比、永远相等。
    """
    av = _argv() or {}
    h = _hxnum(av.get("--hwnd"))
    if h:
        return h
    t = av.get("--window")
    if t is None:
        return None
    s = str(t).strip()
    if not s:
        return None
    h = _hxnum(s)                    # --window 也吃 hwnd（十进制或 0x 前缀）
    if h:
        return h
    api = _api()
    u = api.get("u")
    if not u:
        return None
    try:
        return int(u.FindWindowW(None, s) or 0) or None
    except Exception:
        return None


def _fg_hwnd():
    """② 前台窗：一次 GetForegroundWindow（不扫列表）。"""
    api = _api()
    u = api.get("u")
    if not u:
        return None
    try:
        return int(u.GetForegroundWindow() or 0) or None
    except Exception:
        return None


def _fg_top():
    """动作发出时的**活动顶层窗口**：GetForegroundWindow → GetAncestor(GA_ROOT)，拿不到 None。

    2026-12-14（节点 73fc38d0）：这是 spec 推导顺序的第 ③ 条 —— 动作类动词没有天然目标时，
    「它此刻在哪个窗口上动手」的答案就是当前活动顶层窗（键跟着焦点走、落在哪儿就是哪儿）。
    与 `_fg_hwnd()` 的区别：这里归一 GA_ROOT（防止拿到子窗），并且**桌面/我们的 HUD 框不算目标**
    （桌面不是人干活的对象；框住自己的 HUD 是自欺）。
    """
    h = _fg_hwnd()
    if not h:
        return None
    try:
        h = _root(h) or h
        c = (_class_of(h) or "").strip().lower()
        if not c or c in _DESKTOP_CLASSES or c.startswith("gagahud"):
            return None
        return h
    except Exception:
        return None


def _pt_of(at):
    """事件里的落点 → (x, y) 物理像素。at 可能是 dict（logical/physical）、list/tuple 或 {x,y}。

    物理优先：脊髓统 的落点契约里 physical 才是 WindowFromPoint 吃得下的那套（与 _meas 同一口径）。
    """
    try:
        if isinstance(at, dict):
            p = at.get("physical") or at.get("phys")
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                return int(round(float(p[0]))), int(round(float(p[1])))
            if at.get("x") is not None and at.get("y") is not None:
                return int(round(float(at["x"]))), int(round(float(at["y"])))
            p = at.get("logical") or at.get("log")
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                return int(round(float(p[0]))), int(round(float(p[1])))
            return None
        if isinstance(at, (list, tuple)) and len(at) >= 2:
            return int(round(float(at[0]))), int(round(float(at[1])))
    except Exception:
        return None
    return None


def _cursor():
    api = _api()
    u, wt, ct = api.get("u"), api.get("wt"), api.get("ctypes")
    if not (u and wt and ct):
        return None
    try:
        p = wt.POINT()
        if not u.GetCursorPos(ct.byref(p)):
            return None
        return int(p.x), int(p.y)
    except Exception:
        return None


def _xy_of(s):
    """"300,320" / "300 320" / [300,320] → (300, 320)；读不出 None。"""
    try:
        if isinstance(s, (list, tuple)) and len(s) >= 2:
            return int(round(float(s[0]))), int(round(float(s[1])))
        t = str(s or "").replace("，", ",").strip()
        if "," in t:
            a, b = t.split(",", 1)
        else:
            p = t.split()
            if len(p) < 2:
                return None
            a, b = p[0], p[1]
        return int(round(float(a))), int(round(float(b)))
    except Exception:
        return None


def _argv_pt():
    """命令行落点：--x/--y（本机惯例，物理像素）；drag 用 --from "x,y"。带 --rel 就加当前光标。"""
    av = _argv() or {}
    xs, ys = av.get("--x"), av.get("--y")
    if xs is None or ys is None:
        f = _xy_of(av.get("--from")) or _xy_of(av.get("--pos"))
        if f:
            return f                     # drag --from "300,320"：起点就是落点
        return None
    try:
        x, y = float(xs), float(ys)
    except Exception:
        return None
    if _rel_on():
        c = _cursor()
        if not c:
            return None
        x, y = x + c[0], y + c[1]
    return int(round(x)), int(round(y))


def _root(hwnd):
    """→ 顶层窗（GetAncestor(GA_ROOT)）。拿不到就原值。"""
    api = _api()
    u, ct = api.get("u"), api.get("ctypes")
    if not (u and ct and hwnd):
        return int(hwnd or 0) or None
    try:
        r = int(u.GetAncestor(ct.c_void_p(int(hwnd)), _GA_ROOT) or 0)
        return r or (int(hwnd) or None)
    except Exception:
        return int(hwnd) or None


def _class_of(hwnd):
    api = _api()
    u, ct = api.get("u"), api.get("ctypes")
    if not (u and ct and hwnd):
        return ""
    try:
        buf = ct.create_unicode_buffer(256)
        n = u.GetClassNameW(ct.c_void_p(int(hwnd)), buf, 256)
        return (buf.value if n else "") or ""
    except Exception:
        return ""


_GWL_EXSTYLE = -20
_WS_EX_NOACTIVATE = 0x08000000      # 按设计不接焦点
_WS_EX_TRANSPARENT = 0x00000020     # 鼠标穿透


def _is_input_overlay(hwnd):
    """这一点上的窗是不是「不吃鼠标的覆盖层」（点下去会穿透到它下面那扇）。

    2026-12-13（t14 红1 第二半）：`WindowFromPoint` 回答的是「这一点上盖着谁」，不是
    「这一点上的鼠标事件最终归谁」。实测 DSH 的
    `Microsoft.UI.Content.PopupWindowSiteBridge`（ex=0x8200000，带 WS_EX_NOACTIVATE）
    在屏幕中部盖着记事本：点命中它，但真点下去焦点落在记事本控件里（同一条 end 行的
    回读「落点矩形=[1489,681,1649,801]」「同一扇窗=True（28050854→None）」），于是
    start 行框了一扇没被碰过的窗 —— 红1 的第二半就在这。判据只用两条离屏性质
    （各一次 GetWindowLongW，不枚举）：WS_EX_NOACTIVATE／WS_EX_TRANSPARENT。
    """
    api = _api()
    u, ct = api.get("u"), api.get("ctypes")
    if not (u and ct and hwnd):
        return False
    try:
        ex = int(u.GetWindowLongW(ct.c_void_p(int(hwnd)), _GWL_EXSTYLE)) & 0xFFFFFFFF
    except Exception:
        return False
    return bool(ex & (_WS_EX_NOACTIVATE | _WS_EX_TRANSPARENT))


def _hwnd_at(pt):
    """(x, y) → 这一点上真正吃到输入的顶层窗；桌面/壁纸不算目标（返回 None）。

    只做一次 WindowFromPoint + 一次 GA_ROOT（**不 EnumWindows**）。WindowFromPoint 对不感知
    档的进程按虚拟化坐标解释，所以量之前临时抬 PMv2、量完复位上一档真实值（同 _meas 手法）。
    """
    if not pt:
        return None
    api = _api()
    u, wt, ct = api.get("u"), api.get("wt"), api.get("ctypes")
    if not (u and wt and ct):
        return None
    old = None
    try:
        try:
            old = u.SetThreadDpiAwarenessContext(ct.c_void_p(-4))        # PMv2
        except Exception:
            old = None
        try:
            h = int(u.WindowFromPoint(wt.POINT(int(pt[0]), int(pt[1]))) or 0)
        except Exception:
            h = 0
        if not h:
            return None
        h = _root(h) or h
        if _class_of(h).strip().lower() in _DESKTOP_CLASSES:
            return None         # 落在桌面上：没有「这扇窗」，不拿桌面冒充目标
        return int(h) or None
    except Exception:
        return None
    finally:
        if old is not None:
            try:
                u.SetThreadDpiAwarenessContext(ct.c_void_p(old))
            except Exception:
                pass


def _meas(hwnd):
    """hwnd → [x, y, w, h]（物理像素，DWM 可见框优先，退 GWR 扣不可见边框）。量不到 None。"""
    api = _api()
    u, d, wt = api.get("u"), api.get("d"), api.get("wt")
    if not (u and d and wt):
        return None
    ctypes = api["ctypes"]
    old = None
    try:
        try:
            old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # PMv2
        except Exception:
            old = None
        r = wt.RECT()
        src = None
        try:
            if d.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), _DWMWA_EXTENDED_FRAME_BOUNDS,
                                      ctypes.byref(r), ctypes.sizeof(r)) == 0:
                src = "dwm"
        except Exception:
            src = None
        if src is None:
            if not u.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
                return None
            src = "gwr"
        l, t, rr, b = int(r.left), int(r.top), int(r.right), int(r.bottom)
        if src == "gwr":
            l += _HINT_SIDES[0]
            t += _HINT_SIDES[1]
            rr -= _HINT_SIDES[2]
            b -= _HINT_SIDES[3]
        if rr - l <= 0 or b - t <= 0:
            return None
        return [l, t, rr - l, b - t]
    except Exception:
        return None
    finally:
        if old is not None:
            try:
                u.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))   # 复位，别改别人的档位
            except Exception:
                pass


def _pt_in_rect(pt, rect):
    """落点 (x, y) 是否在这扇窗的物理矩形 [x, y, w, h] 里（含边界）。任一侧缺就 False。"""
    try:
        if not pt or not rect or len(rect) != 4:
            return False
        x, y = int(pt[0]), int(pt[1])
        l, t, w, h = (int(v) for v in rect)
        return l <= x <= l + w and t <= y <= t + h
    except Exception:
        return False


def _target_for(ph, verb, target, gate, target_hwnd, target_rect, at=None, reject=None):
    """start 行 → (hwnd, rect, src, why, unknown)。

    2026-12-13（t13）：改成**真耦合**——目标必须是这次动作真正作用的窗口，推不出来就写空
    （unknown=True），不再无条件退前台窗。关掉（SPINE_EVT_TARGET=0）时不补，返回与 _num/_rect4
    逐字一致（src/why 都是 None、unknown=False），和改前逐字相同。
    """
    hw = _num(target_hwnd)
    rc = _rect4(target_rect)
    try:
        if ph != "start" or not _tgt_on():
            return hw, rc, None, None, False
        v = str(verb or "").strip().lower()
        if reject:
            # 被守卫拒绝/实际未执行的动作：一律 null + target_why，不挂前台窗
            return None, None, None, str(reject)[:200] or "not_executed", True
        _is_web_action = (str((_argv() or {}).get("--by") or "").strip().lower() == "web"
                          and _action_verb_now(v))
        if (v in _START_NO_TARGET_VERBS or (v == "msg" and _flag_on("--list"))
                or (v in ("text", "see") and not _flag_on("--click"))):
            # 查询类、只读 msg --list、不带 --click 的 text/see：没有「它动手的那个窗」，一个都不写（HUD 不画框）
            return None, None, None, "query_no_target", bool(not hw)
        # Web 动作显式声明了窗口（--window/--hwnd），但解析不到时：不回退活动顶层窗，
        # 也不拿调用方误传的 target_hwnd 顶替；start 必须 null + 非空原因。
        if _is_web_action and (_flag_on("--window") or _flag_on("--hwnd")):
            _dwv = _argv().get("--window")
            _dhv = _argv().get("--hwnd")
            if _flag_on("--window") and (_dwv is None or not str(_dwv).strip()):
                return None, None, None, "web_window_unresolved", True
            if _flag_on("--hwnd") and (_dhv is None or not str(_dhv).strip()):
                return None, None, None, "web_window_unresolved", True
            if not hw:
                return None, None, None, "web_window_unresolved", True
        # fix-6：非 web 动作同样——显式给了 --window/--hwnd 却没解析出窗（调用方传进来
        # 的 hw 为空）→ 立刻 null + 原因，禁止任何活动顶层窗/焦点窗兜底。
        if not hw:
            _dw_why = _declared_window_why(v)
            if _dw_why:
                return None, None, None, _dw_why, True
        src = None
        why = None

        def _give_up(reason):
            """推不出天然目标/被守卫拒绝时的唯一出口（fix-1 C2）。

            不拿活动顶层窗兜底：未实际执行的动作不许留假框。原因串原样保留在 target_why，
            target_hwnd/target_rect 为空，target_unknown=true。
            """
            return None, None, None, reason, True
        # ① 天生发给焦点窗的动词（key/keys/keyseq/type/hotkey/press）：**前台窗就是真目标**——
        #    键跟着焦点走，不跟着 --window 走；所以调用方给了 hwnd 也要以前台为准，
        #    否则又是「框了打算去的窗、键其实打在别处」。写清 target_why 与 ⑤ 的兜底区分开。
        if v in ("key", "type"):
            # fix-3 C2：带显式 --window/--hwnd → 那个窗口；带 --fg 或省略窗口 →
            # 动作发出瞬间的活动顶层窗（GetForegroundWindow→GA_ROOT），不再拿计划目标/调用方
            # 传入的 target_hwnd 顶替（计划窗 A ≠ 实际前台 B 时必须记 B）。
            _av = _argv() or {}
            _dw = str(_av.get("--window") or "").strip()
            _dh = _num(_av.get("--hwnd"))
            _explicit = bool(_dh or (_dw and _dw.lower() not in ("@fg", "fg")))
            if not _explicit:
                h = _fg_top()
                if h:
                    hw, src, why = h, "fg", "front_by_design"
                else:
                    hw, why = None, "fg_unavailable"
            else:
                h = _dh or hw or _num(target_hwnd) or _clue_hwnd(target, gate)
                if h:
                    hw, src, why = _root(h) or h, "arg", "given_window"
                else:
                    hw, why = None, "declared_window_unresolved"
        elif v in _KEY_VERBS:
            h = hw or _num(target_hwnd) or _clue_hwnd(target, gate)
            if h:
                hw, src, why = _root(h) or h, "arg", "given_window"
            else:
                h = _fg_top()
                if h:
                    hw, src, why = h, "fg", "front_by_design"
                else:
                    why = "fg_unavailable"
        # ② 坐标动词：落点是它真碰的地方 —— 优先于任何 --hwnd（那只是「本来打算」）
        #    2026-12-13（t14 红1，根因）：`--rel` 时 --x/--y 是**客户区相对**坐标，
        #    guard_common 里才由 client_to_screen(句柄, x, y) 换算成屏幕点。以前不分 rel，
        #    一律把原始 (x,y) 当屏幕坐标去 WindowFromPoint：等于把 (100,100) 当成屏幕左上角，
        #    落到谁头上就框谁 —— 实测带 --rel 时框成了前台 DSH（`src pt rect [206,80,2241,1222]`），
        #    落到桌面就一个 src 都不写。rel 的唯一正确语义是「点的是调用方声明的这扇窗里的点」，
        #    所以 rel 下点命中一律不做，目标只取声明窗（--window/--hwnd/target/gate.target）；
        #    声明窗都没有时 guard_common 必然回 rc=2 rel_to_window（红2），这时必须写空 ——
        #    start 行先于守卫落盘，写个窗进去就是给一个注定被拒的动作画假框。
        if v in _COORD_VERBS:
            rel = _rel_on()
            pt = None if rel else (_pt_of(at) or _argv_pt())
            if rel:
                h = hw or _clue_hwnd(target, gate)
                if not h:
                    av = _argv() or {}
                    want = str(av.get("--window") or "").strip()
                    if _flag_on("--window") and want.lower() in ("@fg", "fg"):
                        h = _fg_top()
                        if h:
                            hw = _root(h) or h
                            src, why = "fg", "fg_active_window"
                        else:
                            return _give_up("fg_unavailable")
                    else:
                        return _give_up("rel_needs_window")
                else:
                    hw = _root(h) or h
                    src, why = "pt_client", "rel_client_in_window"
            if v == "drag" and pt:
                h = _hwnd_at(pt)
                if not h:
                    av = _argv() or {}
                    try:
                        p2 = _pt_of({"physical": [int(av.get("--x2", "0")), int(av.get("--y2", "0"))]})
                    except Exception:
                        p2 = None
                    h = _hwnd_at(p2) if p2 else None
                if h:
                    hw, src, why = h, "pt_abs", "point_hit_abs"
            elif pt:
                h = _hwnd_at(pt)
                dhint = _root(_argv_window_hwnd()) or None      # 调用方**声明**的窗（--window/--hwnd）
                if dhint and h and _root(h) != dhint:
                    # 声明的窗被别的窗盖住了：脊髓统 guard_common 的「坐标不在窗口上」会直接拒、
                    # 连鼠标都不动（实测 end 行 why=「坐标不在窗口 'note.txt - Notepad' 上
                    # （落点窗口='DeepSeek Harness'），已拒绝、未移动鼠标」）。注定被拒的动作
                    # 不许留框 —— 这就是红2 的同一类假框，坐标语义那边有守卫，这里按守卫判。
                    if _is_input_overlay(h):
                        # 例外：盖着的是不吃鼠标的覆盖层（WS_EX_NOACTIVATE/TRANSPARENT），
                        # 点会穿透到声明窗，守卫也放行 —— 按声明窗记。
                        hw, src, why = dhint, "arg", "window_hint_over_overlay"
                    else:
                        return _give_up("point_off_declared_window")
                elif dhint and h:
                    hw, src, why = dhint, "arg", "declared_window_on_top"
                elif dhint and not h:
                    return _give_up("point_hit_none")   # 落到桌面/无窗：坐标这边注定被拒
                elif h:
                    hw, src, why = h, "pt_abs", "point_hit_abs"
            if not hw and v == "scroll" and not rel:
                # 没带落点的滚轮：系统把它交给**焦点窗口**——这就是真目标，不是兜底
                h = _fg_top()
                if h:
                    hw, src, why = h, "fg", "wheel_to_focus"
                else:
                    why = "fg_unavailable"
        # ③ 元素动词：元素所属顶层窗（调用方经 target/target_hwnd 给句柄，归一 GA_ROOT）。
        #    给了 hwnd 也照走：元素句柄常是子窗，必须换成顶层窗才算「这一笔贴谁」。
        if not src and v in _ELEM_VERBS:
            h = _num(target_hwnd) or _clue_hwnd(target, gate)
            h = _root(h) if h else None
            if h:
                hw, src, why = h, "elem", "element_window"
        # ③ 已带的窗口线索（--hwnd / gate.target / --window 精确命中）
        if not hw:
            h = _clue_hwnd(target, gate)
            if h:
                hw = _root(h)
                src, why = "arg", "given_window"
        # ④ 动作类推不出天然目标（可执行）→ 发出瞬间的活动顶层窗（排除桌面/HUD）
        if not hw and _action_verb_now(v) and v not in _KEY_VERBS:
            h = _fg_top()
            if h:
                hw, src, why = h, "fg", "fg_active_window"
            else:
                why = why or "fg_unavailable"
        # 老兜底（一律退前台窗）：默认关；HUD_TARGET_FG_FALLBACK=1 才恢复
        if not hw and _fg_fallback_on():
            h = _fg_top()
            if h:
                hw, src, why = h, "fg", "fg_fallback"
        if not hw:
            # 拿不到目标：写空 + 原因（HUD 见不到 target_hwnd 就不画框）。
            return _give_up(why or "no_target")
        if not src:
            # 调用方已经解析好并通过 target_hwnd/target_rect 传入（如 web 子路径）：
            # 记来源，别让 target_src/target_why 缺省成空。
            _is_web = str((_argv() or {}).get("--by") or "").strip().lower() == "web"
            src, why = "arg", ("web_window" if _is_web else "given_window")
        if not rc or (hw and _num(target_hwnd) and hw != _num(target_hwnd)):
            rc = _meas(hw)          # 只补空的；换了窗口（key 以前台为准）就按新窗口重量，
                                    # 否则会出现「hwnd 是这扇、rect 是那扇」的错配
        return hw, rc, src, why, False
    except Exception:
        return hw, rc, None, None, False   # 补不上就照旧写空，绝不打断动词主流程


def emit(phase, verb, target=None, at=None, gate=None, state=None, ms=None,
         why="", pid=None, trace=None, target_hwnd=None, target_rect=None, reject=None):
    """所有动词共用的唯一写入口。返回写下的 seq；写不进返回 None（动作不受影响）。

    phase: start / end / error。state 只对 end 有意义（三态 true/false/"unknown"）。

    2026-12-12（节点 4fb893ef）：加 target_hwnd / target_rect —— HUD 要靠 **start 行** 就知道
    「这一笔贴谁」。原来这两个字段只藏在 end 行的回执 data.target 里，HUD 只好用「start 空就等
    end 补」的降级路径，于是看见动作的时间从「落下那一刻」推后到「动作做完」。加的是两个纯追加
    字段：老写者不传就是 null，老读者不看就当没这回事（schema 只增不改）。

    2026-12-13（t6 / hud-emit）：「老写者不传就是 null」在实盘上就是「一半事件没对象、屏幕上一个框
    都没有」。所以在出口兜底：start 行没传窗口就按 _target_for 自动补齐（线索 → 前台窗），并多写
    一个 target_src 说明来源。传了的原样不动；SPINE_EVT_TARGET=0 关掉后逐字退回改前行为。

    2026-12-13（t13 / hud-emit）：**真耦合**。t6 的「线索 → 前台窗」在实盘上是假耦合（框冒出来了，
    框的却是当时谁在前面）。现在目标只认「它真正作用的那扇窗」：坐标动词 → WindowFromPoint 落点
    （src="pt"）；元素动词 → 元素顶层窗（src="elem"）；天生发给焦点窗的 key 类 → src="fg" 且
    target_why="front_by_design"；推不出来就不写 target_hwnd、写 target_unknown:true，HUD 不画框。
    老的一律退前台只在 HUD_TARGET_FG_FALLBACK=1 时恢复（默认关）。
    """
    try:
        ph = str(phase or "").strip().lower()
        if ph not in ("start", "end", "error"):
            ph = "end"
        _hw, _rc, _src, _tw, _unk = _target_for(ph, verb, target, gate, target_hwnd,
                                                target_rect, at=at, reject=reject)
        rec = {"ts": _now_ts(), "phase": ph, "verb": str(verb or "")[:64],
               "target": target, "at": at, "gate": gate,
               "state": state if ph == "end" else None,
               "ms": _ms(ms), "why": str(why or "")[:300],
               "pid": int(pid if pid is not None else os.getpid()),
               "trace": (str(trace) if trace else None),
               "target_hwnd": _hw, "target_rect": _rc}
        if _src:
            rec["target_src"] = _src     # 关掉补齐时连这个键都不多，rec 与改前逐字一致
        if _tw:
            rec["target_why"] = _tw      # 为什么是这扇窗（pt/elem/fg 的二级说明）
        if _unk:
            # 查询类/推不出目标：HUD 读到这个键就知道「这一笔没有可框的窗」，不许猜
            rec["target_unknown"] = True
        return _put(rec)
    except Exception:
        return None


def error(verb, code="io", trace=None, why=""):
    """写失败时的尽力记录：同一条流里补一条 phase:"error"。失败也不抛。"""
    try:
        return emit("error", verb, why="%s: %s" % (code, str(why or "")[:200]) if why else code,
                    trace=trace)
    except Exception:
        return None


if __name__ == "__main__":
    # 手工查一条：python 事件流.py probe
    v = sys.argv[1] if len(sys.argv) > 1 else "__probe"
    s1 = emit("start", v)
    s2 = emit("end", v, state=True, ms=0, why="手工探针")
    print(json.dumps({"ok": s1 is not None and s2 is not None, "path": EV_PATH(),
                      "seq": [s1, s2]}, ensure_ascii=False))
