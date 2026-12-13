# -*- coding: utf-8 -*-
r"""窗口事件.py —— 窗口事件流水：屏幕上出现过的每个窗口，都留一条事后可查的记录。

2026-12-12（节点 ad584ae7）：原名 事件流.py。它是「窗口」事件，不是「动作」事件流；
动作事件流（运行\事件流.jsonl）另立 事件流.py，两者共用名字会让测试 import 到错的东西。

为什么（节点 3303acd7，2026-12-09）：脊髓只会「看现在有什么」（采样），不会「记刚才发生过什么」。
2026-12-08 那个存活 496ms 的控制台框要靠临时脚本才抓到；同一天 12:15 弹的 WSH 报错框到 17 点才发现；
动作失败时「是不是被一个已经消失的框挡了一下」无法证伪。看不见发生过什么，就不算有感知能力。
本进程只读感知：不发键鼠、不抢焦点、不改别人的窗口。

弹窗判定（唯一判据，满足任一即 dialog=true）：
  1. 类名为 "#32770"（Win32 标准对话框）；
  2. 类名为 "ConsoleWindowClass" 且 alive_ms < 3000（黑框闪一下）；
  3. 标题匹配 错误|警告|无法|失败|确认|提示|请选择|Error|Warning|Failed。
  规则 2 需要 alive_ms，所以它只在 hide/destroy 那条记录上成立（show 那一刻还没有存活时长）。

接口（GET，只绑 127.0.0.1，全部只读）：
  /health                       {ok,hooked,hook_events,ring_size,events_total,seq_last,uptime_s,version}
                                events_total = 本进程（本轮）记录的事件数，启动即 0、随事件自增；
                                seq_last = 盘上序号高水位（跨重启续号，见下）。两者分开：速率 = events_total/uptime_s。
                              三处服务各有各的口：本文件 = 窗口事件(8815，WinEvent hook 常驻)；反射服务.py =
                              动作层(8811/8812)；指标.py = /metrics。健康回执都带 contract/api_version，
                              本文件另带 service="window-events" 与 port 字段。
                              三处事件计数同名不同义：本文件 events_total = 本进程记的窗口事件数；
                              动作事件流.py 的 jsonl = 动作层每次 execute 一行；指标.py 的 sense 计数 =
                              感官层采样次数。别拿一个对另一个的账。
                                hooked=false 时一定带非空 hook_error——钩子挂不上必须被看见，不许静默退化成空轮询。
  /events?since=<seq>&limit=<n> 原始事件（seq > since；limit 默认 200 / 上限 2000），next_since = 最后一条的 seq。
  /popups?ms=<窗口毫秒>&cls=<类名前缀[,前缀…]>
                                时间窗内的弹窗「发生次」（按窗口去重，关闭后回填 alive_ms），默认 60000。
                                时间口径（review-2 M2，2026-12-09.3 写死）：窗口在窗「前」出现、在窗「内」关闭
                                也算一条——问的是「刚才这段时间屏幕上有没有出现过框」，刚关掉的那个同样
                                算，所以 o.t 与 closed_t 任一落在窗内即返回。这是刻意的超集，不是漏判。
                                cls 过滤（review-2 M3）：逗号分隔多个前缀，类名不区分大小写做前缀匹配，
                                `#` 一律忽略（故 %2332770 与 32770 等价）；省略/空 = 不过滤；与 ms 是 AND。
                                注意 URL 里 `#` 是片段分隔符、不会发到服务端，调用方要写 ?cls=%2332770；
                                返回体 cls 字段原样回显收到的前缀，便于核对。
                                返回体除 popups 外带 total_matched / truncated / ring_size / ring_limit
                                （review-2 M5）：环（POPUP_RING=1024）挤出过记录、且被挤出记录仍落在时间
                                窗内时 truncated=true；这时 total_matched 只是「环内匹配数」，不是真实总数。
                                truncated 判定只看时间窗、不分 cls（保守：宁可多报，不静默截断）。

记录字段（/events 每条）：seq t ev hwnd pid cls title alive_ms dialog
  ev ∈ create|show|hide|destroy|foreground|rename；alive_ms 只出现在 hide/destroy（距 create/show 的毫秒数）。
  hide/destroy 上取不到的 cls/pid/title 由该窗口出现时缓存的身份回填，最后一条 destroy 也能归属到「谁弹的」。
  /popups 返回的是「发生次」而不是逐条事件：一个窗口一次弹出只算一条，alive_ms 在它关闭时回填。
  每条带 t0（这次出现的起点时刻）与 ev_seq{create,show,rename}，alive_ms ≈ closed_t - t0 可自验。

落盘：运行\事件\窗口事件.jsonl（追加写；单文件超 8MB 轮转成 .1，最多保留 2 份）。
seq 跨重启接着盘上最后一条数（不是每次从 1 重来）：调用方拿 next_since 轮询时，服务重启不会让它卡在旧 seq 上。
「本轮产生了多少事件」看 /health 的 events_total（每进程从 0 起），不要拿 seq 当计数用。
同一工作区只该跑一个实例（两个实例同时写这份 jsonl 会把 seq 搅乱）；真要并行就换 --port，并且别共用这份落盘文件。

判据归调用方：本进程只回答「什么时候、什么窗口、发生了什么」，不判断该不该关掉它。
"""
import argparse
import ctypes
import json
import os
import re
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue, Full
from urllib.parse import urlparse, parse_qs

# 2026-12-13（issue events-two-seq-jsonl-writers / P1，decision=autofix）：
# 落盘 / 续号 / 轮转 / 序列化只留一份实现（落盘.py）。本模块原来自己写了 _tail_last_seq
# （反读 8KB）、_rotate、_write（unbuffered write，不 fsync），与 事件流.py 的那三份规则不同；
# 现在这里只剩「怎么用」：不 fsync（窗口流水不是账本）、8MB 轮转保留 2 份、无文件锁（单 writer）。
try:
    import 落盘 as _落盘
except ImportError:                 # 被别的目录当脚本拉起时，按本文件位置兜底
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import 落盘 as _落盘

VERSION = "2026-12-09.3"
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))          # 工具\界面反射 -> 工作区根 D:\嘎嘎大鱼
PORT = 8815
OUT_DIR = os.path.join(BASE, "运行", "事件")
OUT_FILE = os.path.join(OUT_DIR, "窗口事件.jsonl")
MAX_BYTES = 8 * 1024 * 1024
TAIL_BYTES = 8192               # 续号时反读末尾多少字节（本文件的行短，8KB 够几十条）
RING = 4096
POPUP_RING = 1024

# 事件常量（WinUser.h）
EV_SYSTEM_FOREGROUND = 0x0003
EV_OBJECT_CREATE = 0x8000
EV_OBJECT_DESTROY = 0x8001
EV_OBJECT_SHOW = 0x8002
EV_OBJECT_HIDE = 0x8003
EV_OBJECT_NAMECHANGE = 0x800C
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
GA_ROOT = 2
WM_GETTEXT = 0x000D
SMTO_BLOCK = 0x0001
SMTO_ABORTIFHUNG = 0x0002

EV_NAME = {EV_SYSTEM_FOREGROUND: "foreground", EV_OBJECT_CREATE: "create",
           EV_OBJECT_DESTROY: "destroy", EV_OBJECT_SHOW: "show",
           EV_OBJECT_HIDE: "hide", EV_OBJECT_NAMECHANGE: "rename"}
HOOK_EVENTS = tuple(EV_NAME.keys())
DIALOG_TITLE_RE = re.compile(r"错误|警告|无法|失败|确认|提示|请选择|Error|Warning|Failed", re.I)
DIALOG_CLASSES = ("#32770", "ConsoleWindowClass")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# ---- 函数签名（64 位下不设 argtypes 会把句柄截断成 32 位）----
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                       wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_size_t
user32.SetWinEventHook.restype = ctypes.c_void_p
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                               wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int

_WinEventProc = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p,
                                   ctypes.c_long, ctypes.c_long, ctypes.c_uint, ctypes.c_uint)

# ---- 共享状态（所有可变状态都在 _LOCK 里改）----
_LOCK = threading.RLock()
RECS = deque(maxlen=RING)          # 环形缓冲：raw 事件
POPUPS = deque(maxlen=POPUP_RING)  # 弹窗「发生次」
FIRST = {}                         # hwnd -> {first,create,show,hide_at,create_seq,cls,pid,title}
OCC = {}                           # hwnd -> 当前这次弹出（occurrence）
Q = Queue(maxsize=8192)
STATE = {"total": 0, "run_events": 0, "hooked": False, "hook_error": "", "hook_handles": 0,
         "drops": 0, "werr": "", "started": time.time(), "bytes": 0, "file_err": "",
         "title_bucket": [0.0, 0],
         # POPUPS 环被挤出的证据：evicted=挤出条数，evict_t=被挤出记录里最晚的 t（/popups 判 truncated）
         "popup_evicted": 0, "popup_evict_t": 0.0}
_FH = [None]
_KEEP = []                         # 回调对象/钩子句柄必须活到最后，否则 GC 收走函数指针后进程直接崩
_DPI_CTX = [None]


def _log(msg):
    """pythonw 下 sys.stderr 是 None（agentkit\spine_mcp.py 踩过：进程会静默退出）。"""
    if sys.stderr is None:
        return
    try:
        sys.stderr.write(msg + "\n")
        sys.stderr.flush()
    except Exception:
        pass


def _dpi_capture():
    try:
        user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        _DPI_CTX[0] = user32.GetThreadDpiAwarenessContext()
    except Exception:
        _DPI_CTX[0] = None


def _dpi_pin():
    """把当前线程的 DPI 上下文对齐到主线程（感官.py:396-421 记的坑：不同上下文同一窗在
    两个坐标系间跳，会被反复判成变化）。失败就算了，不能因此不挂钩子。"""
    ctx = _DPI_CTX[0]
    if not ctx:
        return
    try:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(int(ctx)))
    except Exception:
        pass


def _cls_of(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    try:
        if user32.GetClassNameW(hwnd, buf, 256):
            return buf.value
    except Exception:
        pass
    return ""


def _title_of(hwnd):
    """标题用 SendMessageTimeoutW 带超时取：GetWindowTextW 会往目标窗口发 WM_GETTEXT，
    对方卡死时会把消息泵一起拖住（钩子线程不能冒这个险）。"""
    buf = ctypes.create_unicode_buffer(512)
    res = ctypes.c_size_t(0)
    try:
        ok = user32.SendMessageTimeoutW(hwnd, WM_GETTEXT, 512,
                                        ctypes.cast(buf, ctypes.c_void_p).value,
                                        SMTO_BLOCK | SMTO_ABORTIFHUNG, 100,
                                        ctypes.byref(res))
        if ok:
            return buf.value
    except Exception:
        pass
    return ""


def _pid_of(hwnd):
    pid = wintypes.DWORD(0)
    try:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    except Exception:
        pass
    return int(pid.value)


NO_TITLE_CLS = {"IME", "CicMarshalWndClass", "OleMainThreadWndClass",
                "SystemUserAdapterWindowClass", "MSCTFIME UI", "tooltips_class32"}
TITLE_PER_S = 24


def _visible(hwnd):
    try:
        return bool(user32.IsWindowVisible(hwnd))
    except Exception:
        return False


def _maybe_title(hwnd, cls, ev):
    """标题只有判据 3 用得上，代价却是每次最多 100ms 的 SendMessageTimeout。
    2026-12-09 自测：光标/输入法正常工作时，IME、OleMainThread 这类辅助窗口每秒创建销毁几十个，
    每个都取标题会把 /events 的 p95 从 2ms 拖到 16ms —— 所以三道闸：
    destroy/hide 之后取不到（不取）；不可见窗口和已知无标题的辅助窗口不取；其余每秒最多 TITLE_PER_S 次。
    #32770 是判据 1 的主角，永远取。
    rename 也永远取（2026-12-09.3，review-2 M4）：判据 3 的补救机会只有改名那一刻，而 rename 频率
    远低于 create/show；若与创建风暴共用每秒 24 次的桶，一次批量起窗就能把「空标题先弹、后改标题」
    的真弹窗整条吃掉（已实测复现：同一秒 30 个 Button 占满桶 → 目标 rename 的 title 为空、/popups 漏档）。"""
    if ev not in ("create", "show", "rename", "foreground"):
        return ""
    if cls == "#32770" or ev == "rename":
        return _title_of(hwnd)
    if cls in NO_TITLE_CLS or not _visible(hwnd):
        return ""
    b = STATE["title_bucket"]
    now = time.time()
    if now - b[0] >= 1.0:
        b[0] = now
        b[1] = 0
    if b[1] >= TITLE_PER_S:
        return ""
    b[1] += 1
    return _title_of(hwnd)


def _on_event(hook, event, hwnd, idobj, idchild, tid, t_ms):
    """钩子回调（OUTOFCONTEXT：跑在本进程自己的消息泵线程上）。
    只做「当场能取到的东西」——窗口一销毁就查不到了；其余交给 writer 线程。
    回调里绝不取标题：那条路最长 100ms，堵的是消息泵（取舍见 _maybe_title）。"""
    try:
        h = int(hwnd or 0)
        if not h:
            return
        ev = EV_NAME.get(event)
        if ev is None:
            return
        if ev != "foreground" and idobj != 0:
            return                      # 只要窗口对象，不要菜单/光标那堆子对象
        if ev != "foreground":
            try:
                root = user32.GetAncestor(h, GA_ROOT)
            except Exception:
                root = h
            if root and int(root) != h:
                return                  # 子控件事件不记，只记顶层窗口
        Q.put_nowait({"t": time.time(), "ev": ev, "hwnd": h, "pid": _pid_of(h),
                      "cls": _cls_of(h), "title": ""})
    except Full:
        STATE["drops"] += 1
    except Exception as e:              # 回调里抛异常会打断消息泵，一律吞掉记数
        STATE["werr"] = "%s: %s" % (type(e).__name__, e)


_CB = _WinEventProc(_on_event)


def _tail_last_seq(path):
    """从盘上找最后一条能解析的 seq。取不到就 -1（调用方用 max() 合并主文件与 .1）。

    反读规则在 落盘.next_seq。本文件的 override 只有三个实参：
      tail_bytes=TAIL_BYTES(8KB)  行短，8KB 够几十条
      skip_kinds=()               本文件没有变异档，也就没有 seq_bad/mut 这种「坏样本」行
      rotated=False               .1 由 _resume_seq 自己 max 进来（不是「主文件空才看 .1」）
    """
    try:
        n = int(_落盘.next_seq(path, TAIL_BYTES, (), rotated=False) or 0)
    except BaseException:
        return -1
    return n if n > 0 else -1


def _resume_seq():
    """seq 接着盘上最后一条数，而不是每次启动从 1 重来。
    为什么：调用方拿 next_since 轮询，服务重启后 seq 若回到 1，它会永远等不到 > next_since 的新事件，
    而且 jsonl 跨重启出现大段回退。轮转过的话当前文件可能是空的，所以 .1 也看一眼。"""
    last = max(_tail_last_seq(OUT_FILE), _tail_last_seq(OUT_FILE + ".1"))
    if last > 0:
        STATE["total"] = last
        _log("[事件流] seq 从盘上 %d 续" % last)


def _open_out():
    """打开/重开追加句柄（二进制无缓冲）。开不出来就抛——不许静默变成「只跑不记」。"""
    os.makedirs(OUT_DIR, exist_ok=True)
    f = _落盘.open_append(OUT_FILE)
    if f is None:
        raise OSError("打不开追加句柄：%s" % OUT_FILE)
    STATE["bytes"] = _落盘.size_of(OUT_FILE)
    _FH[0] = f
    return f


def _rotate(f):
    """轮转：窗口事件.jsonl → .1 → .2，最多保留 2 份（规则实现在 落盘.rotate）。"""
    f.close()
    if not _落盘.rotate(OUT_FILE, 2):
        STATE["file_err"] = "轮转失败（见 落盘.rotate）"
    return _open_out()


def _is_dialog(cls, title, alive_ms):
    if cls == "#32770":
        return True
    if alive_ms is not None and cls == "ConsoleWindowClass" and alive_ms < 3000:
        return True
    return bool(DIALOG_TITLE_RE.search(title or ""))


def _cls_prefixes(raw):
    """?cls= 的取值：逗号分隔多个类名前缀，strip + 小写化 + 去 `#` + 去重；空/缺省 = [] = 不过滤。
    `#` 在 URL 里是片段分隔符（?cls=#32770 根本到不了服务端），所以两种写法都认：%2332770 / 32770。"""
    vals = []
    for part in (raw or [""])[0].split(","):
        p = part.strip().lower().lstrip("#")
        if p and p not in vals:
            vals.append(p)
    return vals


def _cls_match(cls, prefixes):
    """不区分大小写、忽略 `#` 的前缀匹配（prefixes 为空表示不过滤）。
    前缀而不是全等：`?cls=Console` 能命中 ConsoleWindowClass，`?cls=32770` 也仍然精确。"""
    if not prefixes:
        return True
    c = (cls or "").lower().lstrip("#")
    return any(c.startswith(p) for p in prefixes)


def _record(raw):
    """writer 线程：算 seq / alive_ms / dialog，进环形缓冲、落盘、维护弹窗「发生次」。
    只有「改内存里的几个字典」在锁里；取标题（最长 100ms）和落盘 flush（等磁盘）都在锁外——
    /events 读的是内存，不该被这两件事拖成 25ms 的毛刺（自测第 3 项实测到的）。"""
    h = raw["hwnd"]
    ev = raw["ev"]
    t = raw["t"]
    if not raw["cls"]:
        raw["cls"] = _cls_of(h)
    if not raw["title"]:
        # 回调里没取标题（会堵消息泵），这里按闸补一次；真补不到就留空，不影响事件本身。
        raw["title"] = _maybe_title(h, raw["cls"], ev)
    with _LOCK:
        STATE["total"] += 1
        STATE["run_events"] += 1       # 本轮计数：/health 的 events_total 用它，不跟 seq 混用
        seq = STATE["total"]
        first = FIRST.get(h)
        if ev in ("create", "show"):
            # 先 hide 再 show 的窗口算「新的一次出现」：alive_ms 重新从这次 show 起算。
            if first is None or (ev == "show" and first.get("hide_at")):
                first = {"first": t, "create": None, "show": None, "hide_at": None,
                         "create_seq": None, "cls": "", "pid": 0, "title": ""}
                FIRST[h] = first
            if first.get(ev) is None:
                first[ev] = t
            if t < first["first"]:
                first["first"] = t
        # 身份回填：回调当场取不到的 cls/pid/title（窗口已销毁、或标题后到）在这里补齐。
        # 出现时缓存，hide/destroy 回填——最后一条 destroy 也能归属到「谁弹的」，且类名判据不丢。
        if first is not None:
            if raw["cls"]:
                first["cls"] = raw["cls"]
            if raw["pid"]:
                first["pid"] = raw["pid"]
            if raw["title"]:
                first["title"] = raw["title"]
            if ev in ("hide", "destroy"):
                if not raw["cls"]:
                    raw["cls"] = first.get("cls") or ""
                if not raw["pid"]:
                    raw["pid"] = first.get("pid") or 0
                if not raw["title"]:
                    raw["title"] = first.get("title") or ""
        if ev == "create" and first is not None:
            first["create_seq"] = seq   # /popups 的 ev_seq.create 要能指到真正那条 create
        alive = None
        if ev in ("hide", "destroy") and first is not None:
            base = first["first"]
            alive = max(0, int(round((t - base) * 1000)))
        if ev == "hide" and first is not None:
            first["hide_at"] = t
        if ev == "destroy" and first is not None:
            FIRST.pop(h, None)
        rec = {"seq": seq, "t": round(t, 3), "ev": ev, "hwnd": h, "pid": raw["pid"],
               "cls": raw["cls"], "title": raw["title"], "dialog": _is_dialog(raw["cls"], raw["title"], alive)}
        if alive is not None:
            rec["alive_ms"] = alive
        RECS.append(rec)
        _occ_update(rec)
        if len(FIRST) > 20000:          # 防泄漏窗口把字典撑爆（正常机器远到不了）
            cut = t - 600
            for k in [k for k, v in FIRST.items() if v["first"] < cut][:5000]:
                FIRST.pop(k, None)
    _write(rec)                         # 单 writer 线程，锁外写不会乱序


def _occ_update(rec):
    """弹窗「发生次」：同一次弹出只算一条；alive_ms 关闭时回填。
    只有候选类/候选标题才进列表，避免普通窗口把 1024 条挤掉。
    rename 也参与建档：先 Show 再改标题的框（WinForms/WPF 错误框）只有 rename 时标题才命中，
    不纳入的话 /popups 会对它静默漏答；但 rename 不覆盖 seq/t（那是「这次弹出」的时刻，由 show 决定）。"""
    h = rec["hwnd"]
    ev = rec["ev"]
    held = OCC.get(h)
    if ev in ("create", "show", "rename"):
        cls, title = rec["cls"], rec["title"]
        if not (cls in DIALOG_CLASSES or DIALOG_TITLE_RE.search(title or "")):
            return
        if held is None or held.get("closed"):
            first = FIRST.get(h) or {}
            held = {"seq": rec["seq"], "t": rec["t"], "hwnd": h, "pid": rec["pid"],
                    "cls": cls, "title": title, "alive_ms": None, "dialog": False,
                    "closed": False, "closed_t": None,
                    "t0": first.get("first") or rec["t"],
                    "ev_seq": {"create": first.get("create_seq"), "show": None, "rename": None}}
            OCC[h] = held
            if len(POPUPS) == POPUP_RING:
                # 满了：append 会挤掉最老一条。记住「被挤出记录里最晚的 t」，
                # /popups 据此判断「这个时间窗里有没有可能丢过东西」（M5，不静默截断）。
                old = POPUPS[0]
                STATE["popup_evicted"] += 1
                if old["t"] > STATE["popup_evict_t"]:
                    STATE["popup_evict_t"] = old["t"]
            POPUPS.append(held)
        if cls:
            held["cls"] = cls
        if title:
            held["title"] = title
        held["ev_seq"][ev] = rec["seq"]
        if ev == "show":
            held["seq"] = rec["seq"]
            held["t"] = rec["t"]
        if _is_dialog(held["cls"], held["title"], None):
            held["dialog"] = True
        rec["dialog"] = bool(_is_dialog(cls, title, None) or rec["dialog"])
        return
    if ev in ("hide", "destroy") and held is not None and not held.get("closed"):
        if held["alive_ms"] is None:
            held["alive_ms"] = rec.get("alive_ms")
        if _is_dialog(held["cls"], held["title"], rec.get("alive_ms")):
            held["dialog"] = True
            rec["dialog"] = True
        held["closed"] = True           # hide 也算「这次弹出结束了」：之后再 show 是新的一次
        held["closed_t"] = rec["t"]
    if ev == "destroy":
        OCC.pop(h, None)


def _write(rec):
    """逐行直写（二进制无缓冲）：每行一次 WriteFile，进程被强杀时盘上不会留下半行；
    比文本流 write+flush 少一层拷贝，事件洪水时（每秒几十条）省的是纯 syscall 开销。

    落盘规则在 落盘.append_jsonl；本文件的 override 只有三个实参（都在这儿写明，别去改底层）：
      fsync=False              窗口流水不是账本：8MB 轮转、丢最后几行不影响判据。
                               （动作账本 事件流.py 才每行 fsync —— 那条是要事后追责的。）
      rotate_bytes=MAX_BYTES   写这一行会超 8MB 就先轮转成 .1（保留 .1/.2 两份）
      lock=False               单 writer 线程，同一工作区只跑一个实例，没有第二个写者
    seq 由调用方（_record 里的 STATE["total"]）给，这里不续号。
    """
    f = _FH[0]
    if f is None:
        return
    try:
        # fsync=False 是显式声明：这是可轮转的窗口流水（8MB 一份、只留 2 份），丢尾巴不影响判据；
        # 动作账本走 事件流.py，那边每行 fsync。落盘.append_jsonl 的默认是 True，这里刻意关掉。
        res = _落盘.append_jsonl(OUT_FILE, rec, seq=rec.get("seq"), fsync=False,
                                 rotate_bytes=MAX_BYTES, keep=2, lock=False,
                                 handle=f, tail_bytes=TAIL_BYTES, skip_kinds=())
        if res.get("rotated"):
            _FH[0] = res.get("handle")      # 轮转：旧句柄已由落盘关掉，这里换成新的
        if res.get("seq") is None:
            STATE["file_err"] = "写入失败：%s" % (res.get("bytes"),)
            return
        STATE["bytes"] = int(res.get("bytes") or 0)
    except Exception as e:
        STATE["file_err"] = "%s: %s" % (type(e).__name__, e)


def _writer():
    while True:
        item = Q.get()
        try:
            if item is None:
                return
            _record(item)
        except Exception as e:
            STATE["werr"] = "%s: %s" % (type(e).__name__, e)


def _hook_thread(force_fail=False):
    _dpi_pin()
    if force_fail:
        with _LOCK:
            STATE["hooked"] = False
            STATE["hook_error"] = "打桩：SetWinEventHook 返回 0（--hook-fail）"
        _log("[事件流] 钩子打桩失败（自测用）")
        return
    try:
        handles = []
        for ev in HOOK_EVENTS:
            hk = user32.SetWinEventHook(ev, ev, None, _CB, 0, 0,
                                        WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
            if not hk:
                raise OSError("SetWinEventHook(%#x) 返回 0，err=%s" % (ev, ctypes.GetLastError()))
            handles.append(hk)
        _KEEP.extend(handles)
        with _LOCK:
            STATE["hooked"] = True
            STATE["hook_error"] = ""
            STATE["hook_handles"] = len(handles)
        _log("[事件流] 钩子已挂 %d 类事件" % len(handles))
    except Exception as e:
        with _LOCK:
            STATE["hooked"] = False
            STATE["hook_error"] = "%s: %s" % (type(e).__name__, e)
        _log("[事件流] 钩子挂不上：" + STATE["hook_error"])
        return                          # 不偷偷退化成空轮询：/health 会一直报 hooked:false
    msg = wintypes.MSG()
    while True:
        try:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        except Exception as e:
            with _LOCK:
                STATE["hooked"] = False
                STATE["hook_error"] = "消息泵异常 %s: %s" % (type(e).__name__, e)
            return
        if r <= 0:
            return
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def _bad(msg):
    return {"ok": False, "err": msg}


def health_body():
    """`/health` 的唯一构造点（纯函数，调用方持不持锁都能算）。

    2026-12-14（events-window-module-own-http）：本服务、反射服务(8811/8812)、指标 /metrics 是三套
    独立进程/端点，健康口径要能一眼对上——所以这里补 `contract`/`api_version`/`service`/`port`
    四个「我是谁」字段（反射服务回执里已有 spine-receipt/1），并把两套计数收进 `counts` 分组：
    `counts.run` = 本进程本轮记了多少条（启动即 0），`counts.total` = 盘上序号高水位（跨重启续号）。
    旧键 `events_total`/`seq_last` 原样保留——它们与 动作事件流(jsonl 行数)不是一回事，别混。
    """
    with _LOCK:
        run_n = STATE["run_events"]
        total = STATE["total"]
        return {
            "ok": True, "contract": "spine-receipt/1", "api_version": "spine-receipt/1",
            "service": "window-events", "port": PORT,
            "hooked": STATE["hooked"],
            "hook_events": STATE["hook_handles"],
            "hook_error": STATE["hook_error"],
            "ring_size": len(RECS),
            "counts": {"run": run_n, "total": total},
            "events_total": run_n,
            "seq_last": total,
            "uptime_s": round(time.time() - STATE["started"], 1),
            "version": VERSION, "pid": os.getpid(),
            "file": OUT_FILE, "file_err": STATE["file_err"],
            "drops": STATE["drops"], "werr": STATE["werr"],
        }


class _Srv(ThreadingHTTPServer):
    """常驻 worker 池，替掉 ThreadingMixIn 的「一连接一线程」。
    2026-12-09 实测：每请求新建线程约 2ms，尾巴上偶发 12ms —— 全落在 /events 的 p95 上；
    事件洪水（光标工作时每秒上百个 create/destroy）时更明显。池子是 8 个，队列满了直接关连接。
    长连接会占住 worker，所以 H.timeout=30s：空闲连接 30 秒后自己断。"""
    daemon_threads = True
    pool_size = 8

    def server_bind(self):
        ThreadingHTTPServer.server_bind(self)
        self._pq = Queue(maxsize=256)
        for i in range(self.pool_size):
            threading.Thread(target=self._pool_worker, name="http-%d" % i, daemon=True).start()

    def _pool_worker(self):
        while True:
            item = self._pq.get()
            if item is None:
                return
            request, client_address = item
            try:
                self.process_request_thread(request, client_address)
            except Exception:
                pass
            finally:
                try:
                    self.shutdown_request(request)
                except Exception:
                    pass

    def process_request(self, request, client_address):
        try:
            self._pq.put_nowait((request, client_address))
        except Full:
            self.shutdown_request(request)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30                       # 空闲长连接占住 worker 的上限（见 _Srv）

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            if u.path in ("/health", "/healthz"):
                self._send(health_body())
                return
            if u.path == "/events":
                try:
                    since = int(qs.get("since", ["0"])[0])
                    limit = int(qs.get("limit", ["200"])[0])
                except (TypeError, ValueError):
                    self._send(_bad("since/limit 必须是整数"), 400)
                    return
                if since < 0 or limit <= 0:
                    self._send(_bad("since 必须 >=0、limit 必须 >0"), 400)
                    return
                limit = min(limit, 2000)
                with _LOCK:
                    # 环形最多 4096 条；从尾巴往前扫到够数就停，别为 200 条把整个环深拷贝一遍
                    out = []
                    for r in reversed(RECS):
                        if r["seq"] <= since:
                            break
                        out.append(dict(r))
                        if len(out) >= limit:
                            break
                    out.reverse()
                    total = STATE["total"]
                    gap = bool(RECS) and since + 1 < RECS[0]["seq"]
                self._send({"ok": True, "events": out, "next_since": out[-1]["seq"] if out else since,
                            "events_total": STATE["run_events"], "seq_last": total, "gap": gap})
                return
            if u.path == "/popups":
                try:
                    ms = int(qs.get("ms", ["60000"])[0])
                except (TypeError, ValueError):
                    self._send(_bad("ms 必须是整数"), 400)
                    return
                if ms <= 0 or ms > 86400000:
                    self._send(_bad("ms 必须在 1..86400000 之间"), 400)
                    return
                prefixes = _cls_prefixes(qs.get("cls"))
                now = time.time()
                cut = now - ms / 1000.0
                with _LOCK:
                    ring_len = len(POPUPS)
                    evict_t = STATE["popup_evict_t"]
                    out = [dict(o) for o in POPUPS
                           if o["dialog"] and (o["t"] >= cut or (o["closed_t"] or 0) >= cut)
                           and _cls_match(o["cls"], prefixes)]
                out.sort(key=lambda o: o["seq"])
                # 环挤出过记录、且被挤出记录仍可能落在窗内 → 明说「这不是全量」，别让调用方
                # 把「环里只剩 1024 条」当成「这段时间只弹过这么多次」（review-2 M5）。
                truncated = bool(evict_t and evict_t >= cut)
                self._send({"ok": True, "ms": ms,
                            "cls": ",".join(prefixes) if prefixes else None,
                            "popups": out, "total_matched": len(out),
                            "truncated": truncated, "ring_size": ring_len,
                            "ring_limit": POPUP_RING})
                return
            self._send({"ok": False, "err": "unknown path",
                        "paths": ["/health", "/events", "/popups"]}, 404)
        except Exception as e:
            try:
                self._send(_bad("%s: %s" % (type(e).__name__, e)), 500)
            except Exception:
                pass


def main():
    ap = argparse.ArgumentParser(description="窗口事件流水（只读，127.0.0.1）")
    ap.add_argument("--port", type=int, default=int(os.environ.get("SPINE_EVENTS_PORT") or PORT))
    ap.add_argument("--hook-fail", action="store_true", help="打桩：让 SetWinEventHook 返回 0（自测用）")
    a = ap.parse_args()
    _dpi_capture()
    _open_out()
    _resume_seq()
    threading.Thread(target=_writer, name="ev-writer", daemon=True).start()
    force = a.hook_fail or os.environ.get("SPINE_EVENTS_HOOK_FAIL") == "1"
    threading.Thread(target=_hook_thread, args=(force,), name="ev-hook", daemon=True).start()
    srv = _Srv(("127.0.0.1", a.port), H)
    srv.request_queue_size = 64        # 默认 5：事件洪水时连接排队会让客户端 connect 卡到半秒
    srv.daemon_threads = True
    print(json.dumps({"ok": True, "listen": "127.0.0.1:%d" % a.port, "pid": os.getpid(),
                      "file": OUT_FILE, "version": VERSION}, ensure_ascii=False), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            srv.server_close()
        except Exception:
            pass
        try:
            if _FH[0]:
                _FH[0].close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
