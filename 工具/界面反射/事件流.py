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
"""
import hashlib
import json
import os
import sys
import threading
import time

BASE = r"D:\嘎嘎大鱼"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(BASE, "运行", "事件流.jsonl")

# 最近一次写入的 seq / 文件大小：只用来省一次反读；文件变短（被删/被轮转）就作废重算。
_CACHE = {"path": None, "seq": 0, "size": -1}
# 待落盘的字节（只在 flush 时 os.write 到 fd）。正常运行时一行一 flush，这块永远是空的；
# noflush 变异档下它才攒东西——那是「没 flush 就不落盘」的真机制，不是靠 stdio 的缓冲碰运气。
_BUF = {"data": b""}
_BUF_MAX = 65536
_LOCK = {"f": None, "depth": 0}


def _lock_file(path):
    """单文件可重入的文件锁（同一进程内嵌套 emit 不自杀）。拿不到锁也继续（宁可不锁，不卡死）。"""
    if _LOCK["depth"] > 0:
        _LOCK["depth"] += 1
        return
    _LOCK["depth"] = 1
    try:
        f = open(path, "a+b")
    except Exception:
        return
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        _LOCK["f"] = f
    except Exception:
        try:
            f.close()
        except Exception:
            pass


def _unlock_file():
    if _LOCK["depth"] <= 0:
        return
    _LOCK["depth"] -= 1
    if _LOCK["depth"] > 0:
        return
    f = _LOCK["f"]
    _LOCK["f"] = None
    if f is None:
        return
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except Exception:
        pass
    try:
        f.close()
    except Exception:
        pass


def _spill(path, do_fsync=True):
    """把 _BUF 里的字节真正写到盘上。do_fsync=True 时再 fsync 一次（taskkill /F 也不丢）。"""
    data = _BUF.get("data") or b""
    if not data:
        return True
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o644)
    except Exception:
        return False
    try:
        os.write(fd, data)
        if do_fsync:
            try:
                os.fsync(fd)
            except Exception:
                pass
    except Exception:
        return False
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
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
    """闸耗时：只收非负整数毫秒/秒以外的怪值一律 None（不编）。"""
    try:
        if v is None or isinstance(v, bool):
            return None
        n = int(float(v))
        return n if n >= 0 else None
    except (TypeError, ValueError):
        return None


def _num(v):
    try:
        if isinstance(v, bool):
            return None
        return int(v)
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


def _tail_last_seq(f, size):
    """从文件末尾反读，找最后一条能解析且带 int seq 的行。不假设「最后一行一定是好的」。

    变异档（--变异 seq1）故意把 seq 压成 1，那几行是本模块自己写下的「坏样本」，标了
    mut/seq_bad。续号只认真实动作的行：遇到 seq_bad 就跳过，否则一次变异会把后面的
    真实动作永久拖回 1、2、3……（2026-12-12 实测踩到过）。
    """
    if size <= 0:
        return 0
    try:
        f.seek(max(0, size - 1048576))
        tail = f.read()
    except Exception:
        return 0
    for raw in reversed(tail.split(b"\n")):
        s = raw.strip()
        if not s:
            continue
        try:
            d = json.loads(s.decode("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("seq_bad") or d.get("mut"):
            continue
        v = _num(d.get("seq"))
        if v is not None:
            return v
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
    """唯一写入口：加锁 → 续 seq → 追加一行 → flush(+fsync) → 解锁。返回写下的 seq 或 None。

    任何异常都在这里被吃掉：事件流坏了不许连累动作（调用方拿到 None 继续走自己的路）。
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
    _lock_file(lockf)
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
                last = 0
                if size0 > 0:
                    try:
                        with open(path, "rb") as rf:
                            last = _tail_last_seq(rf, size0)
                    except Exception:
                        last = 0
                # 反读到的和内存缓存取大：防别的写者刚写完、缓存还没更新
                _CACHE.update({"path": path, "seq": max(last, int(_CACHE.get("seq") or 0)), "size": size0})
            seq = int(_CACHE.get("seq") or 0) + 1
        out = dict(rec)
        out["seq"] = seq
        line = json.dumps(out, ensure_ascii=False) + "\n"
        _BUF["data"] = (_BUF.get("data") or b"") + line.encode("utf-8")
        if _mut() != "noflush":
            if not _spill(path, True):
                _CACHE.update({"path": path, "seq": seq, "size": -1})
                return None
        elif len(_BUF["data"]) >= _BUF_MAX:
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


def emit(phase, verb, target=None, at=None, gate=None, state=None, ms=None,
         why="", pid=None, trace=None, target_hwnd=None, target_rect=None):
    """所有动词共用的唯一写入口。返回写下的 seq；写不进返回 None（动作不受影响）。

    phase: start / end / error。state 只对 end 有意义（三态 true/false/"unknown"）。

    2026-12-12（节点 4fb893ef）：加 target_hwnd / target_rect —— HUD 要靠 **start 行** 就知道
    「这一笔贴谁」。原来这两个字段只藏在 end 行的回执 data.target 里，HUD 只好用「start 空就等
    end 补」的降级路径，于是看见动作的时间从「落下那一刻」推后到「动作做完」。加的是两个纯追加
    字段：老写者不传就是 null，老读者不看就当没这回事（schema 只增不改）。
    """
    try:
        ph = str(phase or "").strip().lower()
        if ph not in ("start", "end", "error"):
            ph = "end"
        rec = {"ts": _now_ts(), "phase": ph, "verb": str(verb or "")[:64],
               "target": target, "at": at, "gate": gate,
               "state": state if ph == "end" else None,
               "ms": _ms(ms), "why": str(why or "")[:300],
               "pid": int(pid if pid is not None else os.getpid()),
               "trace": (str(trace) if trace else None),
               "target_hwnd": _num(target_hwnd), "target_rect": _rect4(target_rect)}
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
