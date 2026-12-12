# 生成物，勿手改；源=工具/界面反射/感官.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""感官.py —— 感官总线：统一时间轴 + 单调游标 + 五类只读源的变化事件。

她 2026-12-08（节点 e4bdc0d8）要的东西：以前每一步都要「全量读屏 + find --all」才知道屏幕变没变，
所以慢、还容易漏。这里把五类源各自采样、只发**变化事件**，调用方拿一个游标（cursor）来问
「自 since 以来变了什么」，不再每次全量读。

五类源（全部只读，绝不碰键鼠、不抢前台）：
  win    顶层窗口集合：hwnd / title / rect / 是否前台 / 类名 / pid
  uia    前台窗口的 UIA 树浅层摘要（深度 ≤2、节点数封顶；uiautomation 懒加载）
  screen 屏幕分块 hash：整屏抓一次，切固定网格（默认 256px，物理像素），逐块 md5
  clip   剪贴板：只存 sha1+长度+可用格式号，**不存文本**（避免把密码抄进 ring.jsonl）
  file   文件监听目录（默认空=不监听）：os.scandir 的 (mtime,size) 快照

事件形状（每条一行，追加到 运行\\感官\\ring.jsonl）：
  {"t": <ms>, "seq": <只增游标>, "kind": "win|uia|screen|clip|file|error",
   "key": "hwnd:12345" | "uia:0/1/2" | "screen:3,4" | "clip" | "file:note.txt" | "error:<源>",
   "change": "added|removed|modified|error", "data": {...}}
  · change=error 只跟 kind=error 一起出现（取数失败），不混进三种变化语义。

口径（写清，免得读的人猜）：
  · cursor = 已分配的最大 seq（0 = 一条都还没发）。seq 只增：进程重启后从 ring 尾部续上，
    绝不回退；`since` 落在保留窗之前（`since > 0` 且早于内存里最老一条）返回 truncated:true
    （不假装「没变化」）。`since=0`/不给 = 「从头取当前窗口」——首次读本来就没有「被丢掉的那一段」，
    不算回退，服务路径与 ring 回退路径给同一结论（2026-12-08 review-2 m3）。
  · 落盘是环形的：文件行数上限 SPINE_SENSE_RING_MAX（默认 5000）。**写盘后行数恒 ≤ RING_MAX**：
    满了先压实成最近 RING_MAX-_RING_SLACK 行再写（2026-12-08 review-2 m4：原来是写完到顶才压实，
    文件能瞬时到 RING_MAX+1，spec 写的是 ≤5,000 行）。
  · 采样周期是「热度窗口」：任一次查询把窗口推后 WARM_S 秒，窗口内用快周期（win 500ms /
    clip 1000ms / file 3000ms / uia 5000ms / screen 12000ms），窗口外乘 IDLE_FACTOR（默认 5）降频，
    空闲时几乎不占她的机器。
  · 一次采样里单类变化超过 TICK_CAP 条时合并成一条 `key="<kind>:*"` 的摘要事件（否则她放个
    视频就能把 5000 行冲光）；摘要事件带 capped:true 和真实条数，不吞掉「变了多少」。

对外 API（服务与 CLI 都走这几个，其余都是内部实现）：
  start() / stop() / query(since, kinds, limit, full) / cursor_info() / metrics_lines() / grid_info()

跑起来要服务重启（反射服务 import 时才登记），CLI 只读游标、自己不起采样线程。
"""
import ctypes
import hashlib
import json
import os
import threading
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.abspath(os.environ.get("SPINE_BASE") or os.path.dirname(os.path.dirname(HERE)))
RING_PATH = os.environ.get("SPINE_SENSE_RING") or os.path.join(BASE, "运行", "感官", "ring.jsonl")

KINDS = ("win", "uia", "screen", "clip", "file")
METRIC_KINDS = ("win", "uia", "screen", "clip", "file", "error")


def _env_int(name, default):
    try:
        v = os.environ.get(name)
        if v is None or str(v).strip() == "":
            return int(default)
        return int(float(v))
    except (TypeError, ValueError):
        return int(default)


RING_MAX = max(50, _env_int("SPINE_SENSE_RING_MAX", 5000))
WARM_S = max(0, _env_int("SPINE_SENSE_WARM_S", 120))
IDLE_FACTOR = max(1, _env_int("SPINE_SENSE_IDLE_FACTOR", 5))
MAX_IDLE_MS = max(1000, _env_int("SPINE_SENSE_MAX_IDLE_MS", 60000))
TICK_CAP = max(1, _env_int("SPINE_SENSE_TICK_CAP", 64))
NODE_CAP = max(1, _env_int("SPINE_SENSE_NODE_CAP", 120))
CELL = max(32, _env_int("SPINE_SENSE_CELL", 256))
UIA_DEPTH = max(0, _env_int("SPINE_SENSE_UIA_DEPTH", 2))
MAX_EVENTS = max(1, _env_int("SPINE_SENSE_MAX_EVENTS", 2000))
UIA_SLOW_MS = max(100, _env_int("SPINE_SENSE_UIA_SLOW_MS", 2000))
FILE_DIR = os.environ.get("SPINE_SENSE_FILE_DIR") or ""

PERIODS = {
    "win": max(50, _env_int("SPINE_SENSE_WIN_MS", 500)),
    "uia": max(200, _env_int("SPINE_SENSE_UIA_MS", 5000)),
    "screen": max(500, _env_int("SPINE_SENSE_SCREEN_MS", 12000)),
    "clip": max(100, _env_int("SPINE_SENSE_CLIP_MS", 1000)),
    "file": max(200, _env_int("SPINE_SENSE_FILE_MS", 3000)),
}

# ---------------- 共享状态（全部由 _LOCK 护着） ----------------
_LOCK = threading.RLock()
_EV = deque()                      # 事件（dict），最老在前；上限 RING_MAX
_SNAP = {k: {} for k in KINDS}     # 每类源的当前快照：key -> value
_MISS = {}                         # win：连续几拍没枚举到（1 拍漏见不当关闭，2 拍才算）
_LAST_SIG = {}                     # win：key -> (change, title, 最近一次记账时刻 ms)，用于同变化去重
DUP_MS = 300
_STATS = {k: 0 for k in METRIC_KINDS}   # 累计事件数（= 指标 spine_sense_events_total）
_SAMPLES = {k: 0 for k in KINDS}   # 累计采样次数（给延迟对比脚本量「全量读屏次数」）
_SEQ = 0
_EVICTED = 0
_BYTES = 0
_RING_LINES = 0
_WARM_UNTIL = 0.0
_LAST_TICK = {k: 0.0 for k in KINDS}
_HUNG_WARN = {k: 0.0 for k in KINDS}
_STOP = threading.Event()
_STARTED = False
_THREADS = []
_RING_FH = None
_RING_ERR = ""
# 压实余量：压实到 RING_MAX-SLACK 行，而不是正好 RING_MAX 行。
# 否则「写完刚好等于上限 → 下一条又触发整份重写」，每条事件都要重写 5000 行。
_RING_SLACK = max(1, min(RING_MAX // 10, 500))
_LAST_EVICTED = 0      # 最近一次压实丢掉几行（给 /healthz 的 sense 块看「上一下掉了多少」）
_RING_COMPACTS = 0     # 累计压实次数（同上，判断压实有没有在动）
_RING_RETRY_AT = 0.0   # 压实失败后的下次尝试时刻（5s 退避，免得每条事件都整份重写一遍）
_HZ_CACHE = {}         # /healthz 的 sense 块上一份（拿不到锁时回它，标 stale）
_GRID = {}
_SHOT_META = {}
_LAST_ERR = {}


def _now_ms():
    return int(time.time() * 1000)


def _ser(ev):
    return json.dumps(ev, ensure_ascii=False, separators=(",", ":"))


def _touch_warm():
    global _WARM_UNTIL
    _WARM_UNTIL = time.time() + WARM_S


def _warm():
    return time.time() < _WARM_UNTIL


def _period_ms(kind):
    base = PERIODS.get(kind, 1000)
    if _warm():
        return base
    return min(int(base * IDLE_FACTOR), MAX_IDLE_MS)


# ---------------- 事件追加 + 环形落盘 ----------------
def _ensure_ring_dir():
    d = os.path.dirname(RING_PATH)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)


def _ring_open():
    global _RING_FH, _RING_ERR
    _ensure_ring_dir()
    try:
        _RING_FH = open(RING_PATH, "a", encoding="utf-8")
        _RING_ERR = ""
    except OSError as e:
        _RING_FH = None
        _RING_ERR = "环形文件打不开：%r" % (e,)


def _ring_compact():
    """整份重写成内存里最近若干条（行数上限硬约束：文件永远 ≤ RING_MAX 行）。

    2026-12-08 修：原来先 os.replace 再关句柄，Windows 下目标文件句柄还开着 →
    PermissionError(13)，压实永远失败、文件只增不减。现在先关句柄再换名。
    """
    global _RING_LINES, _RING_FH, _RING_ERR, _LAST_EVICTED, _RING_COMPACTS, _RING_RETRY_AT
    target = max(1, RING_MAX - _RING_SLACK)
    before = _RING_LINES
    events = list(_EV)
    if len(events) > target:
        events = events[-target:]
    lines = [_ser(e) for e in events]
    tmp = RING_PATH + ".tmp"
    try:
        _ensure_ring_dir()
        with open(tmp, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln + "\n")
        if _RING_FH is not None:
            try:
                _RING_FH.close()
            except OSError:
                pass
            _RING_FH = None
        os.replace(tmp, RING_PATH)
        _RING_FH = open(RING_PATH, "a", encoding="utf-8")
        _RING_LINES = len(lines)
        _LAST_EVICTED = max(0, before - len(lines))
        _RING_COMPACTS += 1
        _RING_ERR = ""
    except OSError as e:
        _RING_ERR = "环形文件重写失败：%r" % (e,)
        _RING_RETRY_AT = time.time() + 5.0
        try:
            os.remove(tmp)
        except OSError:
            pass
        if _RING_FH is None:
            _ring_open()


def _ring_append(line):
    global _RING_LINES
    if _RING_FH is None:
        _ring_open()
    if _RING_FH is None:
        return
    # 2026-12-08（review-2 m4）：**先压实再写**，写盘后行数恒 ≤ RING_MAX。
    # 原来是「写完 → 到 RING_MAX 才压实」，所以两次压实之间文件能到 RING_MAX+1 行（spec 写的是 ≤5,000）。
    if _RING_LINES >= RING_MAX and time.time() >= _RING_RETRY_AT:
        _ring_compact()
    try:
        _RING_FH.write(line + "\n")
        _RING_FH.flush()
        _RING_LINES += 1
    except OSError as e:
        global _RING_ERR
        _RING_ERR = "环形文件写失败：%r" % (e,)
        return
    if _RING_LINES > RING_MAX and time.time() >= _RING_RETRY_AT:
        # 兜底：只有「计数器比文件小/压实刚失败」才会走到这里；压实失败有 5s 退避，不每条事件都重试。
        _ring_compact()


def _append(kind, key, change, data=None):
    """追加一条事件（持锁调用）。只在这一个地方分配 seq —— 保证单调。

    2026-12-08 加：同一个窗、同一种变化、同一个标题在 DUP_MS 内再报一次就不记账。
    实测（判定 2）钩子和「事件后观察窗」两个写者会把同一次改名报两遍（事件里 04、05 各出现两次），
    这不是新变化，是同一变化被两次读到——记两次会让「数事件条数」的人多算。
    """
    global _SEQ, _EVICTED, _BYTES
    with _LOCK:
        if kind == "win" and isinstance(data, dict):
            sig = (str(change), str(data.get("title")))
            now = _now_ms()
            prev = _LAST_SIG.get(str(key))
            if prev and prev[0] == sig[0] and prev[1] == sig[1] and now - prev[2] <= DUP_MS:
                return None
            _LAST_SIG[str(key)] = (sig[0], sig[1], now)
        _SEQ += 1
        ev = {"t": _now_ms(), "seq": _SEQ, "kind": str(kind), "key": str(key), "change": str(change)}
        if data is not None:
            ev["data"] = data
        line = _ser(ev)
        n = len(line.encode("utf-8"))
        ev["_b"] = n
        _EV.append(ev)
        _BYTES += n
        _STATS[kind] = _STATS.get(kind, 0) + 1
        while len(_EV) > RING_MAX:
            old = _EV.popleft()
            _BYTES -= int(old.get("_b") or 0)
            _EVICTED += 1
        _ring_append(line)
        return ev


def _emit_error(source, msg):
    """取数失败一律发 kind=error（绝不静默当成「没变化」）。同一源同一条消息 30s 内只发一次，防洪。"""
    now = time.time()
    sig = "%s|%s" % (source, str(msg)[:120])
    with _LOCK:
        last = _LAST_ERR.get(sig) or 0.0
        if now - last < 30:
            return None
        _LAST_ERR[sig] = now
    return _append("error", "error:%s" % source, "error",
                   {"source": str(source), "error": str(msg)[:300], "at_ms": _now_ms()})


# ---------------- 差异 → 事件 ----------------
def _diff(kind, new, emit=True):
    """把 new 快照与上一份比，发 added/removed/modified。value 变了才算 modified。"""
    with _LOCK:
        old = _SNAP.get(kind) or {}
    added = [k for k in new if k not in old]
    removed = [k for k in old if k not in new]
    modified = [k for k in new if k in old and new[k] != old[k]]
    with _LOCK:
        _SNAP[kind] = new
    if not emit:
        return {"added": len(added), "removed": len(removed), "modified": len(modified)}
    todo = [("added", k) for k in added] + [("removed", k) for k in removed] + \
           [("modified", k) for k in modified]
    if len(todo) > TICK_CAP:
        _append(kind, "%s:*" % kind, "modified",
                {"capped": True, "n": len(todo), "added": len(added),
                 "removed": len(removed), "modified": len(modified),
                 "sample": [k for _, k in todo[:8]]})
    else:
        for ch, k in todo:
            _append(kind, k, ch, new.get(k) if ch != "removed" else None)
    return {"added": len(added), "removed": len(removed), "modified": len(modified)}


# ---------------- 源① 窗口集合（纯 ctypes EnumWindows，绕开 目标.py 的 L0 缓存） ----------------
class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


_WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def enum_windows():
    """可见且有标题的顶层窗口。**不经过 目标.py**（它有 L0 缓存：删文件也清不掉内存，会报旧标题）。"""
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
    u.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    u.IsWindowVisible.argtypes = [ctypes.c_void_p]
    rows = []
    fg = u.GetForegroundWindow()

    def _cb(hwnd, _lp):
        try:
            if not u.IsWindowVisible(hwnd):
                return True
            n = int(u.GetWindowTextLengthW(hwnd) or 0)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 2)
            u.GetWindowTextW(hwnd, buf, n + 2)
            title = buf.value
            if not title:
                return True
            r = _RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(r)):
                return True
            pid = ctypes.c_ulong(0)
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            cls = ctypes.create_unicode_buffer(160)
            u.GetClassNameW(hwnd, cls, 160)
            h = int(hwnd or 0)
            rows.append({"hwnd": h, "title": title, "rect": [int(r.left), int(r.top),
                                                            int(r.right), int(r.bottom)],
                         "fg": bool(fg and h == int(fg)), "cls": cls.value,
                         "pid": int(pid.value), "iconic": bool(u.IsIconic(hwnd))})
        except Exception:
            pass
        return True

    u.EnumWindows(_WNDENUMPROC(_cb), 0)
    return rows


def sample_win(emit=True):
    with _LOCK:
        _SAMPLES["win"] += 1
        _LAST_TICK["win"] = time.time()
    try:
        rows = enum_windows()
    except Exception as e:
        _emit_error("win", "EnumWindows 失败：%r" % (e,))
        return
    new = {}
    for w in rows:
        new["hwnd:%d" % w["hwnd"]] = {"title": w["title"], "rect": w["rect"], "fg": w["fg"],
                                      "cls": w["cls"], "pid": w["pid"], "iconic": w["iconic"]}
    if not emit:
        _diff("win", new, False)
        return
    # 与钩子共用 _win_update（原子比较-写入-入队），两个写者不会各自报一遍
    for k, v in new.items():
        _win_update(k, v)
    with _LOCK:
        gone = [k for k in (_SNAP.get("win") or {}) if k not in new]
    # 单拍漏见不当「关了」：EnumWindows 偶发漏一个窗（判定 2 里新窗被反复 remove→add 重报）。
    # 但也不能拖两拍——直接问 IsWindow：系统说这个 hwnd 还活着就留着，说没了才是真关了。
    for k in gone:
        if _win_alive(k):
            continue
        _win_update(k, None, destroyed=True)


# ---------------- 窗口事件钩子（SetWinEventHook）：补「两拍之间发生的标题变化」 ----------------
# 采样器只看得到「一拍之内的净变化」：5 次改标题挤在 500ms 内，轮询只会报最后一次（实测漏 4/5，判定 2 不过）。
# 所以标题/新建/关闭再挂系统事件钩子，事件到就入队；采样器保留当兜底（钩子挂了也不漏，只是慢一拍）。
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_NAMECHANGE = 0x800C
WINEVENT_OUTOFCONTEXT = 0x0000
GA_ROOT = 2
WM_QUIT = 0x0012
HOOK_EVENTS = (EVENT_SYSTEM_FOREGROUND, EVENT_OBJECT_CREATE,
               EVENT_OBJECT_DESTROY, EVENT_OBJECT_NAMECHANGE)
_WINEVENTPROC = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                   ctypes.c_void_p, ctypes.c_long, ctypes.c_long,
                                   ctypes.c_uint, ctypes.c_uint)
_HOOK = {"installed": False, "events": 0, "err": "", "handles": 0, "tid": 0, "stop": False}
_HOOK_KEEP = []          # 回调对象必须活到最后，否则 GC 会把函数指针收走

# ---- DPI 上下文对齐（2026-12-08 实测坑）----
# 同一条窗口矩形，未感知 DPI 的线程报 101..1093、PER_MONITOR_AWARE_V2 的线程报 152..1640（150% 缩放）。
# 钩子线程 / 采样线程若和主线程用了不同上下文，同一个窗会在两个坐标系之间来回跳，
# 于是「没变化的窗口」被反复判成 modified（实测一条标题改两次）。所以 import 时记下主线程的
# DPI 上下文，每个工作线程起来先切成同一个。
_DPI_CTX = [None]


def _dpi_capture():
    try:
        u = ctypes.windll.user32
        u.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        _DPI_CTX[0] = u.GetThreadDpiAwarenessContext()
    except Exception:
        _DPI_CTX[0] = None


def _dpi_pin():
    """把当前线程的 DPI 上下文对齐到主线程（失败就算了，不能因此不采样）。"""
    ctx = _DPI_CTX[0]
    if not ctx:
        return
    try:
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(int(ctx)))
    except Exception:
        pass


_dpi_capture()


def _win_alive(key):
    """hwnd:123 还在不在？EnumWindows 漏见时用它判定「真关了」还是「这拍没枚举到」。"""
    try:
        hwnd = int(str(key).split(":", 1)[1])
    except (IndexError, ValueError):
        return False
    try:
        return bool(ctypes.windll.user32.IsWindow(ctypes.c_void_p(hwnd)))
    except Exception:      # noqa: BLE001
        return False


def _hook_row(hwnd):
    """单个窗口的当前快照行（字段与 enum_windows 一致）。只收顶层、可见、有标题的。"""
    u = ctypes.windll.user32
    h = int(hwnd or 0)
    if not h:
        return None
    try:
        if not u.IsWindowVisible(h):
            return None
        if int(u.GetAncestor(h, GA_ROOT) or 0) != h:
            return None
        n = int(u.GetWindowTextLengthW(h) or 0)
        if n <= 0:
            return None
        buf = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(h, buf, n + 2)
        title = buf.value
        if not title:
            return None
        r = _RECT()
        if not u.GetWindowRect(h, ctypes.byref(r)):
            return None
        pid = ctypes.c_ulong(0)
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        cls = ctypes.create_unicode_buffer(160)
        u.GetClassNameW(h, cls, 160)
        fg = int(u.GetForegroundWindow() or 0)
        return {"title": title, "rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)],
                "fg": bool(fg and h == fg), "cls": cls.value, "pid": int(pid.value),
                "iconic": bool(u.IsIconic(h))}
    except Exception:
        return None


def _win_update(key, row, destroyed=False):
    """窗口状态的唯一写入口：比较-写入-入队在同一把锁里做成原子操作。

    钩子和采样器是两个写者，2026-12-08 实测各写各的会重复报（同一条 modified 出现两次）。
    """
    with _LOCK:
        cur = (_SNAP.get("win") or {}).get(key)
        if destroyed:
            if cur is None:
                return None
            (_SNAP.setdefault("win", {})).pop(key, None)
            _append("win", key, "removed", None)
            return "removed"
        if cur is None:
            _SNAP.setdefault("win", {})[key] = row
            _append("win", key, "added", row)
            return "added"
        if (cur.get("title") != row.get("title") or cur.get("rect") != row.get("rect")
                or cur.get("fg") != row.get("fg")):
            _SNAP["win"][key] = row
            _append("win", key, "modified", row)
            return "modified"
        return None


def apply_window_event(hwnd, created=False, destroyed=False):
    """钩子回调的落点：把「这一下」变成一条事件，并同步状态，采样器下一拍不会重复报。"""
    if not hwnd:
        return None
    key = "hwnd:%d" % int(hwnd)
    if destroyed:
        _MISS.pop(key, None)          # 钩子报的 DESTROY 是权威的，清掉「漏见计数」
        return _win_update(key, None, destroyed=True)
    row = _hook_row(hwnd)
    if row is None:
        return None
    return _win_update(key, row)


def _on_winevent(_h, event, hwnd, idobject, idchild, _tid, _t):
    try:
        if int(idobject or 0) != 0 or int(idchild or 0) != 0:
            return          # 只要窗口本身（OBJID_WINDOW），子控件的变化交给 UIA 采样
        _touch_warm()       # 有窗口事件＝有人在动电脑：立刻进热窗，采样器从 2.5s 一拍回到 0.5s 一拍
        _HOOK["events"] = _HOOK.get("events", 0) + 1
        if event == EVENT_OBJECT_DESTROY:
            apply_window_event(hwnd, destroyed=True)
        elif event == EVENT_OBJECT_CREATE:
            apply_window_event(hwnd, created=True)
        else:
            apply_window_event(hwnd)
        # 事件到达时标题可能还没落地（实测：连改 5 次时 01→02 那一下读到的是旧名）——
        # 补一次 LATE_MS 之后的重读，把「事件到了但值还没变」的那一步补回来。
        if event in (EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_CREATE) and hwnd:
            _schedule_late(int(hwnd))
    except Exception as e:      # noqa: BLE001
        _emit_error("win", "窗口事件回调失败：%r" % (e,))


LATE_MS = 40
LATE_BURST_MS = 320        # 一次改名事件后的观察窗：窗口内反复重读，逐跳都记账
_LATE = {}
_LATE_KEEP = {}            # hwnd -> 观察窗截止时间
_LATE_CV = threading.Condition()
_LATE_STOP = [False]


def _schedule_late(hwnd):
    """事件后开一段短观察窗，而不是只读一次。

    实测（2026-12-08）：120ms 间隔连改 5 次标题，只「事件后 +60ms 重读一次」只报出 4 条、
    丢掉第一跳（钩子回调里读到的还是旧名，等 60ms 时已经跳到下一跳去了）。
    所以窗口内每 LATE_MS 重读一次，把每一跳都记下来。
    """
    now = time.time()
    with _LATE_CV:
        _LATE[hwnd] = now + LATE_MS / 1000.0
        _LATE_KEEP[hwnd] = max(_LATE_KEEP.get(hwnd, 0), now + LATE_BURST_MS / 1000.0)
        _LATE_CV.notify()


def _late_worker():
    """把「事件后重读」做成一段短观察：不轮询窗口列表，只重读被事件点到的那个窗。"""
    _dpi_pin()
    while not _LATE_STOP[0]:
        due = []
        with _LATE_CV:
            _LATE_CV.wait(0.02)
            now = time.time()
            for h in list(_LATE):
                if _LATE[h] <= now:
                    due.append(h)
                    if now < _LATE_KEEP.get(h, 0):
                        _LATE[h] = now + LATE_MS / 1000.0
                    else:
                        del _LATE[h]
                        _LATE_KEEP.pop(h, None)
        for h in due:
            try:
                apply_window_event(h)
            except Exception as e:      # noqa: BLE001
                _emit_error("win", "延时重读失败：%r" % (e,))



def _hook_thread():
    """独立线程：SetWinEventHook + 自带消息泵（OUTOFCONTEXT 回调靠这个泵派发）。"""
    _dpi_pin()
    u = ctypes.windll.user32
    proc = _WINEVENTPROC(_on_winevent)
    _HOOK_KEEP.append(proc)
    handles = []
    try:
        for ev in HOOK_EVENTS:
            h = u.SetWinEventHook(ev, ev, None, proc, 0, 0, WINEVENT_OUTOFCONTEXT)
            if h:
                handles.append(h)
    except Exception as e:      # noqa: BLE001
        _HOOK["err"] = repr(e)[:200]
        return
    if not handles:
        _HOOK["err"] = "SetWinEventHook 全部失败"
        return
    _HOOK["handles"] = len(handles)
    _HOOK["installed"] = True
    _HOOK["tid"] = int(ctypes.windll.kernel32.GetCurrentThreadId())
    msg = MSG()
    while not _HOOK.get("stop"):
        r = int(u.GetMessageW(ctypes.byref(msg), None, 0, 0))
        if r in (0, -1):
            break
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    for h in handles:
        try:
            u.UnhookWinEvent(h)
        except Exception:
            pass
    _HOOK["installed"] = False


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint),
                ("wParam", ctypes.c_void_p), ("lParam", ctypes.c_void_p),
                ("time", ctypes.c_uint), ("pt_x", ctypes.c_long), ("pt_y", ctypes.c_long)]


def hook_state():
    with _LOCK:
        return dict(_HOOK)


# ---------------- 源② UIA 树摘要（uiautomation 懒加载；只浅层摘要） ----------------
_uia_mod = [None]
_uia_import_err = [""]
_com = threading.local()          # COM 是按线程初始化的，标记也必须按线程


def _com_init():
    """在**当前线程**把 COM 立起来（STA），返回是否可用。

    实测（2026-12-08，本机）：uiautomation 在没 CoInitialize 的线程里 import 会报
    「Can not load UIAutomationCore.dll」/「尚未调用 CoInitialize」——采样线程正是这种线程，
    不先初始化就永远拿不到 UIA 树，只剩 error 事件。这里显式初始化一次，按线程记。
    """
    if getattr(_com, "ready", False):
        return True
    try:
        hr = ctypes.windll.ole32.CoInitializeEx(None, 0x2)   # 0x2 = COINIT_APARTMENTTHREADED
        hr &= 0xFFFFFFFF
        # 0=S_OK, 1=S_FALSE(本线程已初始化), 0x80010106=RPC_E_CHANGED_MODE(已是 MTA，照样能用)
        _com.ready = hr in (0, 1, 0x80010106)
        if not _com.ready:
            _emit_error("uia", "CoInitializeEx 失败 hr=0x%08X" % hr)
        return _com.ready
    except Exception as e:
        _emit_error("uia", "CoInitializeEx 异常：%r" % (e,))
        return False


def _uia():
    if _uia_mod[0] is not None:
        return _uia_mod[0]
    if _uia_import_err[0]:
        return None
    if not _com_init():
        return None
    try:
        import uiautomation as auto  # 冷启约 170ms，只在 UIA 线程里付一次
        _uia_mod[0] = auto
        return auto
    except Exception as e:
        _uia_import_err[0] = repr(e)[:200]
        _emit_error("uia", "import uiautomation 失败：%s" % _uia_import_err[0])
        return None


def sample_uia(emit=True):
    with _LOCK:
        _SAMPLES["uia"] += 1
        _LAST_TICK["uia"] = time.time()
    auto = _uia()
    if auto is None:
        return
    t0 = time.perf_counter()
    try:
        root = auto.GetForegroundControl()
    except Exception as e:
        _emit_error("uia", "GetForegroundControl 失败：%r" % (e,))
        return
    if root is None:
        _emit_error("uia", "GetForegroundControl 返回 None（当前没有前台控件）")
        return
    try:
        hwnd = int(getattr(root, "NativeWindowHandle", 0) or 0)
    except Exception:
        hwnd = 0
    new = {}
    count = [0]

    def _walk(ctrl, path, depth):
        if count[0] >= NODE_CAP:
            return
        try:
            kids = ctrl.GetChildren()
        except Exception as e:
            if depth == 0:
                _emit_error("uia", "GetChildren 失败：%r" % (e,))
            return
        for i, ch in enumerate(kids or []):
            if count[0] >= NODE_CAP:
                return
            count[0] += 1
            try:
                ct = str(getattr(ch, "ControlTypeName", "") or "")
                nm = str(getattr(ch, "Name", "") or "")[:60]
                br = ch.BoundingRectangle
                # rect 按 4px 分桶：像素级抖动不该算「UI 变了」
                rect = [int(int(br.left) / 4) * 4, int(int(br.top) / 4) * 4,
                        int(int(br.right) / 4) * 4, int(int(br.bottom) / 4) * 4]
            except Exception:
                continue
            p = "%s/%d" % (path, i)
            new["uia:%d%s" % (hwnd, p)] = {"type": ct, "name": nm, "rect": rect}
            if depth + 1 <= UIA_DEPTH:
                _walk(ch, p, depth + 1)

    try:
        _walk(root, "", 0)
    finally:
        cost = int((time.perf_counter() - t0) * 1000)
        if cost > UIA_SLOW_MS:
            _emit_error("uia", "采样耗时 %dms > %dms（树太大或 provider 慢，已封顶 %d 节点）"
                        % (cost, UIA_SLOW_MS, NODE_CAP))
    _diff("uia", new, emit)


# ---------------- 源③ 屏幕分块 hash（GDI BitBlt，物理像素） ----------------
class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


_gdi_bound = [False]
_shot_buf = [None]


def _bind_gdi():
    """64 位下必须显式给 restype/argtypes：默认 c_int 会把句柄截断成 32 位。"""
    if _gdi_bound[0]:
        return
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    u.GetDC.restype = ctypes.c_void_p
    u.GetDC.argtypes = [ctypes.c_void_p]
    u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g.CreateCompatibleDC.restype = ctypes.c_void_p
    g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    g.DeleteDC.argtypes = [ctypes.c_void_p]
    g.CreateCompatibleBitmap.restype = ctypes.c_void_p
    g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    g.SelectObject.restype = ctypes.c_void_p
    g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g.DeleteObject.argtypes = [ctypes.c_void_p]
    g.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
    g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), ctypes.c_uint32]
    _gdi_bound[0] = True


def grab_screen():
    """整屏抓一次 → (w, h, memoryview(buf))。buf 复用，避免每次 14MB 分配。"""
    _bind_gdi()
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    w = int(u.GetSystemMetrics(0))
    h = int(u.GetSystemMetrics(1))
    if w <= 0 or h <= 0:
        raise RuntimeError("GetSystemMetrics 给出 %dx%d" % (w, h))
    hdc_src = u.GetDC(None)
    if not hdc_src:
        raise RuntimeError("GetDC(0) 失败")
    hdc_mem = None
    bmp = None
    try:
        hdc_mem = g.CreateCompatibleDC(hdc_src)
        bmp = g.CreateCompatibleBitmap(hdc_src, w, h)
        if not hdc_mem or not bmp:
            raise RuntimeError("CreateCompatibleDC/Bitmap 失败")
        g.SelectObject(hdc_mem, bmp)
        if not g.BitBlt(hdc_mem, 0, 0, w, h, hdc_src, 0, 0, 0x00CC0020):
            raise RuntimeError("BitBlt 失败")
        size = w * h * 4
        if _shot_buf[0] is None or len(_shot_buf[0]) < size:
            _shot_buf[0] = ctypes.create_string_buffer(size)
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h          # 负 = 自上而下，行序与人的视觉一致
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0      # BI_RGB
        if not g.GetDIBits(hdc_mem, bmp, 0, h, _shot_buf[0], ctypes.byref(bmi), 0):
            raise RuntimeError("GetDIBits 失败")
        return w, h, memoryview(_shot_buf[0])
    finally:
        if bmp:
            g.DeleteObject(bmp)
        if hdc_mem:
            g.DeleteDC(hdc_mem)
        u.ReleaseDC(None, hdc_src)


def cell_hashes(w, h, mv, cell=CELL):
    """整屏 → 每块 md5（前 16 位十六进制）。网格固定按物理像素切，150% DPI 下也是同一套格子。"""
    stride = w * 4
    cols = (w + cell - 1) // cell
    rows = (h + cell - 1) // cell
    out = {}
    for gy in range(rows):
        y0 = gy * cell
        y1 = min(h, y0 + cell)
        for gx in range(cols):
            x0 = gx * cell
            x1 = min(w, x0 + cell)
            span = (x1 - x0) * 4
            hh = hashlib.md5()
            for y in range(y0, y1):
                off = y * stride + x0 * 4
                hh.update(mv[off:off + span])
            out["screen:%d,%d" % (gx, gy)] = hh.hexdigest()[:16]
    return out, {"w": w, "h": h, "cell": cell, "cols": cols, "rows": rows,
                 "cells": cols * rows}


def sample_screen(emit=True):
    global _GRID
    with _LOCK:
        _SAMPLES["screen"] += 1
        _LAST_TICK["screen"] = time.time()
    try:
        w, h, mv = grab_screen()
        new, grid = cell_hashes(w, h, mv)
    except Exception as e:
        _emit_error("screen", "抓屏失败：%r" % (e,))
        return
    _GRID = grid
    _diff("screen", new, emit)


# ---------------- 源④ 剪贴板（只存指纹，不存文本） ----------------
def read_clip():
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    u.OpenClipboard.argtypes = [ctypes.c_void_p]
    u.GetClipboardData.restype = ctypes.c_void_p
    u.GetClipboardData.argtypes = [ctypes.c_uint]
    u.EnumClipboardFormats.argtypes = [ctypes.c_uint]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [ctypes.c_void_p]
    k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    CF_UNICODETEXT = 13
    if not u.OpenClipboard(None):
        raise RuntimeError("OpenClipboard 失败（别的进程正占着，下一拍再试）")
    try:
        fmts = []
        f = 0
        while True:
            f = int(u.EnumClipboardFormats(f))
            if not f:
                break
            fmts.append(f)
            if len(fmts) > 40:
                break
        text = ""
        h = u.GetClipboardData(CF_UNICODETEXT)
        if h:
            p = k.GlobalLock(h)
            if p:
                try:
                    text = ctypes.wstring_at(p)
                finally:
                    k.GlobalUnlock(h)
        return {"sha1": hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16],
                "len": len(text), "formats": fmts}
    finally:
        u.CloseClipboard()


def sample_clip(emit=True):
    with _LOCK:
        _SAMPLES["clip"] += 1
        _LAST_TICK["clip"] = time.time()
    try:
        v = read_clip()
    except Exception as e:
        _emit_error("clip", "读剪贴板失败：%r" % (e,))
        return
    _diff("clip", {"clip": v}, emit)


# ---------------- 源⑤ 文件监听目录（默认空 = 不监听） ----------------
def sample_file(emit=True):
    with _LOCK:
        _SAMPLES["file"] += 1
        _LAST_TICK["file"] = time.time()
    d = FILE_DIR
    if not d:
        return
    if not os.path.isdir(d):
        _emit_error("file", "监听目录不存在：%s" % d)
        return
    new = {}
    try:
        with os.scandir(d) as it:
            for de in it:
                try:
                    if not de.is_file():
                        continue
                    st = de.stat()
                    new["file:%s" % de.name] = [int(st.st_mtime_ns // 1000000), int(st.st_size)]
                except OSError:
                    continue
    except OSError as e:
        _emit_error("file", "scandir 失败：%r" % (e,))
        return
    _diff("file", new, emit)


# ---------------- 采样线程 ----------------
_SAMPLERS = {"win": sample_win, "uia": sample_uia, "screen": sample_screen,
             "clip": sample_clip, "file": sample_file}


def _loop(kind, fn):
    _dpi_pin()                        # 采样线程与主线程同一个 DPI 上下文，否则 rect 在两个坐标系间来回跳
    while not _STOP.is_set():
        t0 = time.time()
        try:
            fn()
        except Exception as e:
            _emit_error(kind, "采样异常：%r" % (e,))
        dt = (_period_ms(kind) / 1000.0) - (time.time() - t0)
        _STOP.wait(max(0.02, dt))


def _watchdog():
    """采样线程挂死（UIA provider 永不返回那种）时，不许静默——按 kind 发 error 事件。"""
    while not _STOP.is_set():
        _STOP.wait(5.0)
        if _STOP.is_set():
            return
        now = time.time()
        with _LOCK:
            ticks = dict(_LAST_TICK)
        for kind in KINDS:
            last = ticks.get(kind) or 0.0
            if not last:
                continue
            budget = max(_period_ms(kind) / 1000.0 * 3.0, 15.0)
            if now - last > budget and now - (_HUNG_WARN.get(kind) or 0.0) > 60.0:
                _HUNG_WARN[kind] = now
                _emit_error(kind, "采样线程 %.0fs 未返回（周期 %.0fs，判挂死）"
                            % (now - last, _period_ms(kind) / 1000.0))


def _restore_ring():
    """重启后从 ring 尾部续上：seq 只增、不倒退；since 语义跨重启仍然成立。"""
    global _SEQ, _EVICTED, _BYTES, _RING_LINES
    if not os.path.exists(RING_PATH):
        _ring_open()
        return {"restored": 0}
    try:
        with open(RING_PATH, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as e:
        _ring_open()
        return {"restored": 0, "error": repr(e)[:200]}
    keep = lines[-RING_MAX * 2:]      # 先粗取一段，去重排序后再截到 RING_MAX
    n_all = len(lines)
    seen = {}
    bad = 0
    for ln in keep:
        ln = ln.strip()
        if not ln:
            continue
        try:
            ev = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if not isinstance(ev, dict) or "seq" not in ev:
            bad += 1
            continue
        try:
            k = int(ev["seq"])
        except (TypeError, ValueError):
            bad += 1
            continue
        seen[k] = (k, ln, ev)         # 同一 seq 只留文件里靠后的那条
    ordered = [seen[k] for k in sorted(seen)][-RING_MAX:]
    with _LOCK:
        _EV.clear()
        _BYTES = 0
        for k, ln, ev in ordered:
            ev = dict(ev)
            ev["_b"] = len(ln.encode("utf-8"))
            _EV.append(ev)
            _BYTES += ev["_b"]
            _SEQ = max(_SEQ, k)
            _STATS[ev.get("kind")] = _STATS.get(ev.get("kind"), 0) + 1
        _EVICTED = max(0, n_all - len(_EV))
        _RING_LINES = len(_EV)
    _ring_open()
    _ring_compact()                   # 兑现「文件 = 内存窗口」：把去重排序后的干净环形写回
    return {"restored": len(_EV), "lines": n_all, "deduped": n_all - len(_EV),
            "bad": bad, "cursor": _SEQ, "evicted": _EVICTED, "ring_lines": _RING_LINES}


def start():
    """起采样线程（服务进程调；幂等）。返回启动摘要，调用方据此报「起了没」。"""
    global _STARTED, _THREADS
    with _LOCK:
        if _STARTED:
            return {"ok": True, "already": True, "cursor": _SEQ}
        _STARTED = True
    _STOP.clear()
    info = _restore_ring()
    for kind in KINDS:
        t = threading.Thread(target=_loop, args=(kind, _SAMPLERS[kind]),
                             name="sense-%s" % kind, daemon=True)
        t.start()
        _THREADS.append(t)
    w = threading.Thread(target=_watchdog, name="sense-watchdog", daemon=True)
    w.start()
    _THREADS.append(w)
    h = threading.Thread(target=_hook_thread, name="sense-hook", daemon=True)
    h.start()
    _THREADS.append(h)
    _LATE_STOP[0] = False
    lt = threading.Thread(target=_late_worker, name="sense-hook-late", daemon=True)
    lt.start()
    _THREADS.append(lt)
    time.sleep(0.05)              # 给钩子线程一点时间装好，start() 的返回里就能报「装上了没」
    _touch_warm()
    return {"ok": True, "started": True, "cursor": _SEQ, "ring": RING_PATH,
            "kinds": list(KINDS), "periods_ms": dict(PERIODS), "restore": info,
            "warm_s": WARM_S, "file_dir": FILE_DIR, "hook": hook_state()}


def stop():
    global _STARTED, _RING_FH
    _STOP.set()
    _HOOK["stop"] = True
    _LATE_STOP[0] = True
    with _LATE_CV:
        _LATE_CV.notify_all()
    tid = int(_HOOK.get("tid") or 0)
    if tid:
        try:
            ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
        except Exception:
            pass
    with _LOCK:
        _STARTED = False
    if _RING_FH is not None:
        try:
            _RING_FH.close()
        except OSError:
            pass
        _RING_FH = None
    return {"ok": True, "stopped": True, "cursor": _SEQ}


# ---------------- 查询（只读；不碰串行动作队列） ----------------
def _parse_kinds(kinds):
    if not kinds:
        return list(KINDS)
    if isinstance(kinds, str):
        items = [x.strip().lower() for x in kinds.replace("；", ",").replace(";", ",").split(",")]
    else:
        items = [str(x).strip().lower() for x in kinds]
    bad = [k for k in items if k not in METRIC_KINDS]
    if bad:
        # 不静默丢弃、也不假装「全给你」——两种都会让读数骗人。抛给调用方（/sense 回 400）。
        raise ValueError("未知 kinds：%r（可用：%s）" % (bad, ",".join(METRIC_KINDS)))
    return items


def query(since=0, kinds=None, limit=None, full=True):
    """自 since 以来（seq > since）的事件。

    cursor 是**服务当前**的全局游标（供「我现在读到哪」参考）；next_since 才是
    「下一次该传的 since」——它等于本次返回事件的最大 seq，没返回事件就原地不动。
    2026-12-08 修：原来只给 cursor，客户端按它推进会在 has_more 或按 kind 过滤时
    跳过未返回的事件（实测：按 kinds=win 轮询 target 窗口，30 步一条都没读到）。
    """
    _touch_warm()
    try:
        since = int(since or 0)
    except (TypeError, ValueError):
        since = 0
    ks = _parse_kinds(kinds)
    lim = MAX_EVENTS if not limit else max(1, min(int(limit), MAX_EVENTS))
    with _LOCK:
        evs = list(_EV)
        cursor = _SEQ
        evicted = _EVICTED
        stats = dict(_STATS)
        samples = dict(_SAMPLES)
        cache_bytes = _BYTES
        ring_lines = _RING_LINES
    oldest = int(evs[0]["seq"]) if evs else (cursor + 1)
    picked = [e for e in evs if int(e["seq"]) > since and e["kind"] in ks]
    total = len(picked)
    picked = picked[:lim]
    # 2026-12-08（review-2 m3）：`since=0`（= 不给 since，首次读）**不是回退**——0 是「从头取当前窗口」，
    # 没有「被丢掉的那一段」可言；两条路径（这里与 脊髓统._sense_local_query）用同一条判据、同一个结论：
    # 只有 since 是一个具体的、早于保留窗的游标（since>0 且 since<oldest-1）才 truncated。
    truncated = bool(since > 0 and ((evs and since < oldest - 1) or (not evs and evicted > 0)))
    by_kind = {}
    ch = {"added": 0, "removed": 0, "modified": 0, "error": 0}
    for e in picked:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
        c = e.get("change")
        if c in ch:
            ch[c] += 1
    out_events = []
    if full:
        for e in picked:
            d = {k: v for k, v in e.items() if k != "_b"}
            out_events.append(d)
    next_since = int(picked[-1]["seq"]) if picked else since
    return {
        "ok": True, "verb": "sense", "cursor": cursor, "since": since, "kinds": ks,
        "next_since": next_since,
        "oldest": oldest, "evicted": evicted, "truncated": truncated,
        "count": total, "returned": len(picked), "has_more": total > len(picked),
        "counts": ch, "by_kind": by_kind,
        "state": "ok",
        "cache_bytes": cache_bytes, "ring_lines": ring_lines, "ring": RING_PATH,
        "samples": samples, "events_total": stats,
        "grid": dict(_GRID),
        "events": out_events,
        "full": bool(full),
    }


def cursor_info():
    _touch_warm()
    with _LOCK:
        evs = list(_EV)
        cursor = _SEQ
        evicted = _EVICTED
        stats = dict(_STATS)
        samples = dict(_SAMPLES)
        cache_bytes = _BYTES
        ring_lines = _RING_LINES
        warm = _warm()
        periods = {k: _period_ms(k) for k in KINDS}
    return {"ok": True, "verb": "sense", "state": "ok", "cursor": cursor,
            "oldest": int(evs[0]["seq"]) if evs else cursor + 1,
            "count": len(evs), "evicted": evicted, "truncated_hint": evicted > 0,
            "cache_bytes": cache_bytes, "ring_lines": ring_lines, "ring": RING_PATH,
            "events_total": stats, "samples": samples,
            "warm": warm, "warm_left_s": max(0, int(_WARM_UNTIL - time.time())),
            "periods_ms": periods, "kinds": list(KINDS), "file_dir": FILE_DIR,
            "grid": dict(_GRID), "started": _STARTED, "ring_error": _RING_ERR}


def grid_info():
    return dict(_GRID)


# ---------------- 指标（/metrics 的两条，名字发布即冻结） ----------------
def metrics_lines():
    with _LOCK:
        counts = {k: int(_STATS.get(k, 0)) for k in METRIC_KINDS}
        cache_bytes = int(_BYTES)
        err = _RING_ERR
    L = []
    L.append("# HELP spine_sense_events_total 感官总线累计事件数（按 kind：win/uia/screen/clip/file/error；"
             "与 运行/感官/ring.jsonl 的行数同源，只增）")
    L.append("# TYPE spine_sense_events_total counter")
    for k in METRIC_KINDS:
        L.append('spine_sense_events_total{kind="%s"} %d' % (k, counts.get(k, 0)))
    L.append("# HELP spine_sense_cache_bytes 感官模块当前缓存字节数（事件历史＋当前快照的序列化字节估算；"
             "上限由 SPINE_SENSE_RING_MAX 与各源节点封顶共同决定）")
    L.append("# TYPE spine_sense_cache_bytes gauge")
    L.append("spine_sense_cache_bytes %d" % cache_bytes)
    if err:
        L.append("# sense_ring_error %s" % str(err).replace("\n", " ")[:200])
    return L


def healthz_block():
    """`/healthz` 里的 `sense` 块（2026-12-08 review-2 m2：文档承诺过，这里把它兑现）。

    只读标量、**不复制事件队列**、不碰文件与子进程；拿不到锁（正有采样/压实持有）就回上一份并标
    `stale:true` —— /healthz「毫秒级、永不阻塞」的口径不因加这一块而变。
    """
    global _HZ_CACHE
    if not _LOCK.acquire(blocking=False):
        d = dict(_HZ_CACHE)
        d["stale"] = True
        return d
    try:
        cursor = _SEQ
        oldest = int(_EV[0]["seq"]) if _EV else cursor + 1
        blk = {
            "state": ("stopped" if not _STARTED else ("degraded" if _RING_ERR else "ok")),
            "cursor": cursor, "oldest": oldest, "count": len(_EV), "evicted": _EVICTED,
            "last_evicted": _LAST_EVICTED, "compacts": _RING_COMPACTS,
            "cache_bytes": _BYTES, "ring_lines": _RING_LINES, "ring_max": RING_MAX,
            "ring_error": _RING_ERR, "truncated_hint": _EVICTED > 0,
            "samples": dict(_SAMPLES), "stale": False,
        }
        _HZ_CACHE = {k: v for k, v in blk.items() if k != "stale"}
        return blk
    finally:
        _LOCK.release()


def metrics_text():
    return "\n".join(metrics_lines()) + "\n"
