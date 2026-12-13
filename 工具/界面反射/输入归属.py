# -*- coding: utf-8 -*-
r"""输入归属.py —— 全机唯一一份「这次输入是她本人还是注入」的事实源。

病根（2026-12-13，用户原话「只要一套，那就全局检测，把问题修好」）：
现场有两套互相打架的判定 ——
  · HUD 的让位（eye-test\hud_frame.py 的 YIELD_IDLE_MS + GetLastInputInfo）只看「最后一次输入
    的时间戳」，分不清「她本人按键」和「任何会话 SendInput 注入」；于是别的会话一动，框就撤，
    屏幕上什么都看不见。
  · 脊髓 闸门.py 用低级钩子 + INJECTED 标志，分得清，但只服务自己的动作闸。
现在钩子只装一套，结论写进一份文件（运行\user_input.json），HUD 与脊髓读同一份事实。

判据是 Windows 自己给的，不靠猜（低级钩子回调结构体里的标志位）：
  MSLLHOOKSTRUCT.flags & LLMHF_INJECTED (0x01)   → 这次鼠标事件是 SendInput/mouse_event 注入的
  KBDLLHOOKSTRUCT.flags & LLKHF_INJECTED (0x10)  → 这次键盘事件是 SendInput/keybd_event 注入的
真实硬件输入不带这两个标志；SendInput 注入的必然带（含触摸/远程注入）。

产物 运行\user_input.json（每 200ms 重写一次；临时文件 + os.replace，绝不出现半截 JSON）：
  {
    "ts": 1710...,             # 这份快照的墙钟毫秒
    "human_last_ms": 1710..,   # 最近一次「她本人」键鼠事件的墙钟毫秒；没有则 null
    "injected_last_ms": ...,   # 最近一次「注入」事件的墙钟毫秒；没有则 null
    "human_idle_ms": 1234,     # ts - human_last_ms；source!="hook" 或从没收到过人类输入时是 null
    "injected_count": 0,       # 累计注入事件数（只作读数，绝不参与让位判定）
    "human_count": 0,          # 累计人类事件数（只作读数）
    "source": "hook",          # "hook" = 钩子在线；"none" = 未知（见下）
    "pid": 12345,
    "written_at": "2026-12-13T16:32:05",
    "why": ""                  # source=="none" 时写清原因（UIPI/装不上/非交互桌面）
  }

source="none" 的语义是**未知**，不是「她很空闲」：这时 human_idle_ms 恒为 null，
消费者（HUD / 闸门）必须按「不知道」处理 —— HUD 那边是「照画、别撤框」，闸门那边保持
既有的 fail-closed 语义不变。

用法：
  python 输入归属.py --start     # 后台常驻（无窗口）；等文件就绪再打印 pid
  python 输入归属.py --stop      # 停掉常驻进程（会删文件）
  python 输入归属.py --status    # 读文件 + 看进程还活着没
  python 输入归属.py --run       # 前台跑（调试/自检用，Ctrl+C 退出）
  python 输入归属.py --selftest  # 装钩子 → 自己注入一次无副作用的移动 → 验「分得清」

单实例：命名互斥 Local\SpineInputAttr_v1；停用：命名事件 Local\SpineInputAttr_v1.stop。
不装服务、不注册计划任务、不碰她的账号与环境。
"""
import sys, os, json, time, ctypes, threading, subprocess, collections

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(os.path.dirname(HERE))          # D:\嘎嘎大鱼
RUNDIR = os.path.join(WS, "运行")
OUT = os.path.join(RUNDIR, "user_input.json")
PIDF = os.path.join(RUNDIR, "user_input.pid")
LOG = os.path.join(RUNDIR, "user_input.log")

# ── 全局可视化事件流（t9）───────────────────────────────────────────────────
# 钩子回调里**只入队**（回调里做窗口查询会让系统把钩子摘掉），
# 窗口查询放在写盘循环的批处理里做，量出来的耗时也才可信。
GLOG = os.path.join(RUNDIR, "hud_global.jsonl")
GLOBAL_ON = (os.environ.get("USER_INPUT_GLOBAL") or "1").strip() != "0"
# 队列上限：钩子一秒钟能来几百个事件，而批处理 200ms 才做一次。
# 满了就丢最旧的，但**必须计数**（drop 写进 user_input.json 与日志，不许静默）。
GLOBAL_QMAX = int((os.environ.get("USER_INPUT_GLOBAL_QMAX") or "512").strip() or 512)
# 事件流文件上限：到顶就滚成 .1（一份，覆盖）。HUD 从 0 读，滚了就当新文件。
GLOBAL_FILE_MAX = int((os.environ.get("USER_INPUT_GLOBAL_FILE_MAX") or str(8 << 20)).strip() or (8 << 20))

MUTEX_NAME = "Local\\SpineInputAttr_v1"
STOP_NAME = "Local\\SpineInputAttr_v1.stop"

# 写文件周期（毫秒，可配）：HUD 每 100ms 读一次，200ms 的刷新足够，又不至于把磁盘写满。
INTERVAL_MS = int((os.environ.get("USER_INPUT_INTERVAL_MS") or "200").strip() or 200)
# 文件「还算新鲜」的判据（给 HUD / 闸门用；写进程每 200ms 一次，1.5s 已是 7 倍余量）
FRESH_MS = int((os.environ.get("USER_INPUT_FRESH_MS") or "1500").strip() or 1500)
# 看门狗：系统承认「刚有输入」而钩子却在这么久里一个事件没收到 → 钩子被摘了，重装。
# 低级钩子被系统静默摘掉是真实会发生的（回调超时/被安全软件拦），不重装就永久失聪。
REARM_GAP_MS = int((os.environ.get("USER_INPUT_REARM_GAP_MS") or "5000").strip() or 5000)
DEBUG = (os.environ.get("USER_INPUT_DEBUG") or "0").strip() == "1"

# ── Win32 ───────────────────────────────────────────────────────────────────
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
WM_QUIT = 0x0012
QS_ALLINPUT = 0x04FF
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
ERROR_ALREADY_EXISTS = 183
LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010

DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", ctypes.c_long * 2), ("mouseData", ctypes.c_ulong),
                ("flags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", ctypes.c_ulong), ("scanCode", ctypes.c_ulong),
                ("flags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_size_t)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_ulong)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ssize_t))
LRESULT = ctypes.c_ssize_t

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, ctypes.c_void_p, ctypes.c_ulong)
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ssize_t))
user32.UnhookWindowsHookEx.restype = ctypes.c_int
user32.UnhookWindowsHookEx.argtypes = (ctypes.c_void_p,)
user32.MsgWaitForMultipleObjectsEx.restype = ctypes.c_ulong
user32.MsgWaitForMultipleObjectsEx.argtypes = (ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p),
                                               ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong)
user32.PeekMessageW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetModuleHandleW.argtypes = (ctypes.c_wchar_p,)
kernel32.CreateMutexW.restype = ctypes.c_void_p
kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
kernel32.CreateEventW.restype = ctypes.c_void_p
kernel32.CreateEventW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p)
kernel32.SetEvent.restype = ctypes.c_int
kernel32.SetEvent.argtypes = (ctypes.c_void_p,)
kernel32.OpenEventW.restype = ctypes.c_void_p
kernel32.OpenEventW.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p)
kernel32.WaitForSingleObject.restype = ctypes.c_ulong
kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
kernel32.CloseHandle.restype = ctypes.c_int
kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
user32.GetLastInputInfo.restype = ctypes.c_int
user32.GetLastInputInfo.argtypes = (ctypes.POINTER(LASTINPUTINFO),)
kernel32.GetTickCount64.restype = ctypes.c_ulonglong
kernel32.GetTickCount64.argtypes = ()

# ── 全局来源要用的窗口查询（只在批处理里调，绝不在钩子回调里调）──────────────
user32.WindowFromPoint.restype = ctypes.c_void_p
user32.WindowFromPoint.argtypes = (POINT,)
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetForegroundWindow.argtypes = ()
user32.GetAncestor.restype = ctypes.c_void_p
user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
user32.GetWindowRect.restype = ctypes.c_int
user32.GetWindowRect.argtypes = (ctypes.c_void_p, ctypes.POINTER(RECT))
dwmapi = ctypes.WinDLL("dwmapi")
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
dwmapi.DwmGetWindowAttribute.argtypes = (ctypes.c_void_p, ctypes.c_ulong,
                                         ctypes.c_void_p, ctypes.c_ulong)
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int)
user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
user32.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
user32.IsWindow.restype = ctypes.c_int
user32.IsWindow.argtypes = (ctypes.c_void_p,)
user32.IsWindowVisible.restype = ctypes.c_int
user32.IsWindowVisible.argtypes = (ctypes.c_void_p,)

GA_ROOT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9


def _dpi_aware():
    """必须 DPI-aware：钩子给的是**物理**屏幕坐标，DPI-unaware 进程的 WindowFromPoint
    会把坐标按缩放虚拟化，于是点到的窗口对不上（本机 150% 缩放下差 ~1.5 倍）。
    与 hud_frame.py 同一套降级顺序，读同一份坐标口径。"""
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per_monitor_v2"
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        return "per_monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "unaware"


DPI_MODE = _dpi_aware()
# 桌面/任务栏/自己画的框：这些「窗口」上的点击不该出框（她就是点点桌面/点一下框本身）
GLOBAL_SKIP_CLASS = {
    "GagaHudFrame", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Progman", "WorkerW", "SysShadow", "TaskListThumbnailWnd",
}
# 鼠标消息 → 事件类别（只认「操作」，移动不算：鼠标划过不画框）
MOUSE_KIND = {
    0x0201: "click",   # LButtonDown
    0x0202: "click",   # LButtonUp（点击拖拽也按一次算，HUD 侧 300ms 去重合一）
    0x0204: "click",   # RButtonDown
    0x0207: "click",   # MButtonDown
    0x020B: "click",   # XButtonDown
    0x020A: "wheel",   # MouseWheel
    0x020E: "wheel",   # MouseHWheel
}


# ── 内存态（钩子线程写、写盘线程读）────────────────────────────────────────
class _State(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.human_last = None       # ms 墙钟
        self.injected_last = None
        self.human_count = 0
        self.injected_count = 0
        self.hook_ok = False
        self.why = ""
        self.hooks = []
        self.err_count = 0
        self.last_err = ""
        self.rearm_count = 0
        # ── 全局可视化队列（t9）：钩子回调 push、写盘循环 drain ────────────────
        self.gq = collections.deque()
        self.g_queued = 0        # 入过队的总数
        self.g_dropped = 0       # 队列满/异常丢掉的（会给到文件与日志，不静默）
        self.g_written = 0       # 真写进 hud_global.jsonl 的条数
        self.g_skip = 0          # 查到窗口但被排除（桌面/任务栏/自己的框）的条数
        self.g_err = 0


ST = _State()


def _note(injected, now_ms=None, kind=None, x=None, y=None):
    """记一次钩子事件。injected=True 表示 Windows 说这是注入。

    回调里能拿到的都已经拿到了（光标点、注入标志、时刻），**这里不做任何窗口查询**：
    低级钩子的回调里拖时间会被系统降级甚至摘掉（钩子静默失聪的老问题）。
    窗口归属统一交给写盘循环里的 _flush_global()。
    """
    t = int(now_ms if now_ms is not None else time.time() * 1000)
    with ST.lock:
        if injected:
            ST.injected_last = t
            ST.injected_count += 1
        else:
            ST.human_last = t
            ST.human_count += 1
        n = ST.human_count + ST.injected_count
        debug = DEBUG and (n <= 10 or n % 200 == 0)
        ic, hc = ST.injected_count, ST.human_count
    if debug:
        _log("hit#%d injected=%s ic=%d hc=%d" % (n, injected, ic, hc))
    if kind and GLOBAL_ON:
        _enqueue_global({"ts": t, "kind": kind, "x": x, "y": y, "injected": bool(injected)})


def _enqueue_global(ev):
    """只入队、只计数。队列满时丢最旧的并计数（丢的那条不会被写成「静默」。）"""
    with ST.lock:
        try:
            if len(ST.gq) >= GLOBAL_QMAX:
                ST.gq.popleft()
                ST.g_dropped += 1
            ST.gq.append(ev)
            ST.g_queued += 1
        except Exception:
            ST.g_dropped += 1


def _hook_err(where, e):
    """钩子回调里的异常不许静默 —— 静默的钩子会被系统摘掉，谁都不知道为什么。"""
    try:
        with ST.lock:
            ST.err_count += 1
            msg = "%s:%s" % (where, type(e).__name__ + ":" + str(e))
            if msg != ST.last_err:
                ST.last_err = msg
                first = True
            else:
                first = False
            n = ST.err_count
    except Exception:
        return
    if first:
        _log("hook_cb_error n=%d %s" % (n, msg))


def _log(line):
    try:
        os.makedirs(RUNDIR, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), line))
    except Exception:
        pass


def _on_mouse(nCode, wParam, lParam):
    if nCode == HC_ACTION:
        try:
            ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            msg = int(wParam) & 0xFFFFFFFF
            # 只有「操作」才进全局事件流：移动/悬停不算，鼠标划过不该到处冒框。
            _note(bool(int(ms.flags) & LLMHF_INJECTED), None,
                  MOUSE_KIND.get(msg), int(ms.pt[0]), int(ms.pt[1]))
        except Exception as e:
            _hook_err("mouse", e)
    try:
        return user32.CallNextHookEx(None, nCode, wParam, lParam)
    except Exception as e:
        _hook_err("mouse_next", e)
        return 0


def _on_key(nCode, wParam, lParam):
    if nCode == HC_ACTION:
        try:
            ks = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            # 键分按下/抬起两半：只认按下（WM_KEYDOWN/WM_SYSKEYDOWN），否则一个键两条事件。
            wm = int(wParam) & 0xFFFFFFFF
            kind = "key" if wm in (0x0100, 0x0104) else None
            _note(bool(int(ks.flags) & LLKHF_INJECTED), None, kind, None, None)
        except Exception as e:
            _hook_err("key", e)
    try:
        return user32.CallNextHookEx(None, nCode, wParam, lParam)
    except Exception as e:
        _hook_err("key_next", e)
        return 0


_MOUSE_PROC = HOOKPROC(_on_mouse)
_KEY_PROC = HOOKPROC(_on_key)


def install_hooks():
    """在**当前线程**装上两级低级钩子（调用方的线程必须泵消息）。

    返回 (ok, why)。装不上的三种现实原因都写清楚，供文件里的 source/why 用：
      · 非交互桌面/会话 0：SetWindowsHookExW 失败，通常 err=1428/5；
      · 被 UIPI（完整性级别更高的一方）拦：err=5；
      · 被安全软件拦：err=5 或 0。
    """
    try:
        hmod = kernel32.GetModuleHandleW(None)
        hm = user32.SetWindowsHookExW(WH_MOUSE_LL, _MOUSE_PROC, hmod, 0)
        err_m = ctypes.get_last_error() if not hm else 0
        hk = user32.SetWindowsHookExW(WH_KEYBOARD_LL, _KEY_PROC, hmod, 0)
        err_k = ctypes.get_last_error() if not hk else 0
        if not hm and not hk:
            why = "SetWindowsHookEx failed mouse_err=%d key_err=%d" % (err_m, err_k)
            ST.why = why
            return False, why
        # 半边装上也算「不完整」——两个都失败才算 none；这里如实记录缺哪边。
        if not hm:
            _log("hook_partial mouse=missing err=%d" % err_m)
        if not hk:
            _log("hook_partial key=missing err=%d" % err_k)
        ST.hooks = [h for h in (hm, hk) if h]
        ST.hook_ok = True
        ST.why = "" if (hm and hk) else ("partial mouse=%s key=%s" % (bool(hm), bool(hk)))
        return True, ST.why
    except Exception as e:
        ST.why = "install_hooks_error %r" % (e,)
        return False, ST.why


def uninstall_hooks():
    for h in ST.hooks:
        try:
            user32.UnhookWindowsHookEx(h)
        except Exception:
            pass
    ST.hooks = []


def _deaf_check():
    """看门狗：系统说「刚刚有输入」，我们却很久没收到任何钩子事件 → 钩子已被摘掉。

    只读 GetLastInputInfo（不注入、不动光标、不扫窗口），所以判定本身没有副作用。
    返回 True 表示该重装钩子了。
    """
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return False
    now_tick = kernel32.GetTickCount64()
    # dwTime 是 32 位 tick，与 64 位同圈相减（HUD 那边 idle_ms 用的也是这个修正）
    sys_idle = int(((now_tick & 0xFFFFFFFF) - int(li.dwTime)) & 0xFFFFFFFF)
    if sys_idle >= 2000:            # 整机真没人动 → 收不到事件是正常的
        return False
    with ST.lock:
        last = max(ST.human_last or 0, ST.injected_last or 0)
        ok = ST.hook_ok
    if not ok:
        return False
    if last == 0:                   # 装好之后一次都没收到过事件，且系统确有人在动 → 异常
        return True
    return (int(time.time() * 1000) - last) > REARM_GAP_MS


def _pump_until_stop(stop_event):
    """钩子线程的消息泵：低级钩子要求安装线程有消息循环，否则回调永远不会来。

    每 100ms 顺带做一次「失聪」检查：低级钩子被系统摘掉时不会有任何通知，
    只能靠「系统承认刚有输入 + 我们一个事件没收到」这个交叉条件发现，然后在**本线程**
    重装（SetWindowsHookEx 属于装钩线程，换线程重装等于再装一份）。
    """
    msg = ctypes.create_string_buffer(64)     # MSG 结构体够大即可（只透传，不解析）
    handles = (ctypes.c_void_p * 1)(ctypes.c_void_p(stop_event))
    last_check = 0.0
    while True:
        try:
            r = user32.MsgWaitForMultipleObjectsEx(1, handles, 100, QS_ALLINPUT, 0)
        except Exception:
            time.sleep(0.1)
            r = WAIT_TIMEOUT
        if r == WAIT_OBJECT_0:
            return
        try:
            while user32.PeekMessageW(msg, None, 0, 0, 1):     # PM_REMOVE
                # 不 Dispatch（没有窗口过程要喂），只要把队列清掉让钩子回调能进来。
                pass
        except Exception:
            time.sleep(0.05)
        now = time.time()
        if now - last_check >= 1.0:
            last_check = now
            try:
                if _deaf_check():
                    n_before = ST.injected_count + ST.human_count
                    uninstall_hooks()
                    ok, why = install_hooks()
                    with ST.lock:
                        ST.rearm_count += 1
                        n = ST.rearm_count
                        ST.hook_ok = ok
                    _log("hook_rearm n=%d ok=%s why=%s events_before=%d"
                         % (n, ok, why, n_before))
            except Exception as e:
                _log("deaf_check_error %r" % (e,))


# ── 快照 / 原子写 ───────────────────────────────────────────────────────────
def snapshot(now_ms=None):
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    with ST.lock:
        hl, il = ST.human_last, ST.injected_last
        hc, ic = ST.human_count, ST.injected_count
        ok, why = ST.hook_ok, ST.why
        gq, gw, gd = ST.g_queued, ST.g_written, ST.g_dropped
    idle = None
    if ok and hl is not None:
        idle = max(0, now - hl)
    return {
        "ts": now,
        "human_last_ms": hl if ok else None,
        "injected_last_ms": il if ok else None,
        "human_idle_ms": idle,
        "injected_count": ic if ok else 0,
        "human_count": hc if ok else 0,
        "source": "hook" if ok else "none",
        "pid": os.getpid(),
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "why": "" if ok else (why or "hooks_unavailable"),
        # ── 全局可视化流（t9）：队列计数必须外露，丢事件不许无声无息 ────────────
        "global_on": bool(GLOBAL_ON),
        "global_queued": gq,
        "global_written": gw,
        "global_dropped": gd,
        "global_file": GLOG if GLOBAL_ON else None,
        "dpi_mode": DPI_MODE,
    }


def write_snapshot(payload=None, path=None):
    """原子写：临时文件 + os.replace。任何时刻读到的都是完整 JSON。

    Windows 上一个正在被别的进程 open() 着的目标文件，os.replace 会抛 WinError 5
    （读的一方没开 FILE_SHARE_DELETE）。HUD/闸门每 100ms 就在读，所以这里必须重试，
    不许把「读者恰好开着」变成写进程的异常。
    """
    p = path or OUT
    d = os.path.dirname(p)
    os.makedirs(d, exist_ok=True)
    body = payload if payload is not None else snapshot()
    tmp = "%s.tmp.%d" % (p, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False)
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass
    last = None
    for i in range(30):
        try:
            os.replace(tmp, p)
            return body
        except OSError as e:
            last = e
            time.sleep(0.004 if i < 20 else 0.02)
    try:
        os.remove(tmp)
    except Exception:
        pass
    if DEBUG:
        _log("write_snapshot_replace_failed %r" % (last,))
    return body


def read_file(path=None, fresh_ms=None):
    """读事实文件：返回 (dict|None, why)。新鲜度/完整性都在这儿把关。

    why ∈ "ok" / "missing" / "unreadable" / "stale"
    """
    p = path or OUT
    try:
        st = os.stat(p)
    except OSError:
        return None, "missing"
    age_ms = (time.time() - st.st_mtime) * 1000.0
    lim = FRESH_MS if fresh_ms is None else float(fresh_ms)
    if age_ms > lim:
        return None, "stale"
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return None, "unreadable"
        return d, "ok"
    except Exception:
        return None, "unreadable"


# ── 全局来源：批处理（窗口查询只在这里，绝不在钩子回调里）───────────────────
def _cls_of(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    try:
        n = user32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 256)
    except Exception:
        return ""
    return buf.value if n else ""


def _skippable(hwnd):
    """这个窗口上的操作不该出框：桌面/任务栏/自己画的框/不可见/本进程自己。"""
    if not hwnd:
        return True
    try:
        if _cls_of(hwnd) in GLOBAL_SKIP_CLASS:
            return True
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        if int(pid.value) == os.getpid():
            return True
        if not user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return True
    except Exception:
        return True
    return False


def _frame_rect(hwnd):
    """看得见的框：DWM 扩展边框优先（与 hud_frame.frame_rect / t6 的 rect 同口径），
    拿不到再退 GetWindowRect。返回 [x, y, w, h] 或 None。"""
    rc = RECT()
    hr = -1
    try:
        hr = dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                          ctypes.byref(rc), ctypes.sizeof(RECT))
    except Exception:
        hr = -1
    if hr != 0:
        try:
            if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc)):
                return None
        except Exception:
            return None
    w, h = rc.right - rc.left, rc.bottom - rc.top
    if w <= 0 or h <= 0:
        return None
    return [int(rc.left), int(rc.top), int(w), int(h)]


_GBATCH = {"n": 0, "t0": time.time(), "cost": collections.deque(maxlen=4000), "warm": False}

# 每窗前，裁决与几何都留 500ms 缓存：同一次连点（HUD 侧 300ms 内本来就并成一帧）
# 只需要一次真实查询就够，后面的条目直接命中，省掉 GetAncestor/类名/pid/可见性/DWM。
GEO_TTL_S = 0.5
_GEO = {}
_SKIP = {}
_GALL = collections.deque(maxlen=20000)   # 全程逐条耗时，退出时给总量 p50/p95


def _prune_cache():
    if len(_GEO) > 256 or len(_SKIP) > 256:
        for d in (_GEO, _SKIP):
            if len(d) > 256:
                for k in sorted(d, key=lambda k2: d[k2][0])[:len(d) - 128]:
                    d.pop(k, None)


def _skippable_cached(hwnd, now):
    if not hwnd:
        return True
    hit = _SKIP.get(hwnd)
    if hit and now - hit[0] < GEO_TTL_S:
        return hit[1]
    v = _skippable(hwnd)
    _SKIP[hwnd] = (now, v)
    _prune_cache()
    return v


def _frame_rect_cached(hwnd, now):
    if not hwnd:
        return None
    hit = _GEO.get(hwnd)
    if hit and now - hit[0] < GEO_TTL_S:
        return hit[1]
    r = _frame_rect(hwnd)
    _GEO[hwnd] = (now, r)
    _prune_cache()
    return r


def _warm_global():
    """冷启动热身：ctypes FFI 与 DWM 的首次调用要加载模块（本机实测 700µs vs 稳态 14µs）。
    不做这一步，第一条事件的耗时会污染读数，看起来像超了 0.5ms 的预算。"""
    try:
        h = int(user32.WindowFromPoint(POINT(0, 0)) or 0) or int(user32.GetForegroundWindow() or 0)
        if h:
            _frame_rect(h)
        _skippable(h)
    except Exception:
        pass
    _GBATCH["warm"] = True


def _pct(vals, q):
    if not vals:
        return 0.0
    v = sorted(vals)
    i = min(len(v) - 1, int(round((len(v) - 1) * q)))
    return float(v[i])


def _append_global(rows):
    """追加到 hud_global.jsonl。文件到顶滚成 .1；写失败只记一行，绝不带走常驻进程。"""
    if not rows:
        return 0
    try:
        os.makedirs(RUNDIR, exist_ok=True)
        try:
            if os.path.exists(GLOG) and os.path.getsize(GLOG) > GLOBAL_FILE_MAX:
                try:
                    os.replace(GLOG, GLOG + ".1")
                except Exception:
                    pass
        except OSError:
            pass
        body = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
        with open(GLOG, "a", encoding="utf-8") as f:
            f.write(body)
        return len(rows)
    except Exception as e:
        _log("global_write_error %r" % (e,))
        return 0


def _flush_global():
    """把队列里的事件做成全局可视化事实：查窗口 → 量耗时 → 追加 jsonl。

    每条的窗口查询总共两次调用（WindowFromPoint + DWM/GetWindowRect），没有 EnumWindows，
    也不按标题模糊匹配。查不到窗口的照样写一行（hwnd=null），让「有操作但没框」可追。
    """
    if not GLOBAL_ON:
        return 0
    with ST.lock:
        if not ST.gq:
            return 0
        items = list(ST.gq)
        ST.gq.clear()
    rows = []
    costs = []
    for ev in items:
        t0 = time.perf_counter()
        target = 0
        raw_hit = 0
        fg = 0
        rect = None
        try:
            now = time.perf_counter()
            fg = int(user32.GetForegroundWindow() or 0)
            if _skippable_cached(fg, now):
                fg = 0
            if ev.get("kind") in ("click", "wheel") and ev.get("x") is not None:
                h = int(user32.WindowFromPoint(POINT(int(ev["x"]), int(ev["y"]))) or 0)
                if h:
                    h = int(user32.GetAncestor(ctypes.c_void_p(h), GA_ROOT) or h)
                    if not _skippable_cached(h, now):
                        raw_hit = h
            # 点到哪算哪优先；键类事件没有落点，只认前台窗。
            target = raw_hit or fg
            if target:
                rect = _frame_rect_cached(target, now)
        except Exception:
            with ST.lock:
                ST.g_err += 1
        costs.append((time.perf_counter() - t0) * 1e6)
        if not target:
            with ST.lock:
                ST.g_skip += 1
        rows.append({
            "ts": ev.get("ts"),
            "kind": ev.get("kind"),
            "x": ev.get("x"),
            "y": ev.get("y"),
            "injected": bool(ev.get("injected")),
            "hwnd_at_point": raw_hit or None,
            "fg_hwnd": fg or None,
            "hwnd": target or None,
            "rect": rect,
            "src": "global",
            "pid": os.getpid(),
        })
    n = _append_global(rows)
    with ST.lock:
        ST.g_written += n
    # 第一批（冷启动）的耗时不入账：那一次含 DLL 首次加载，另记 warm 行
    if not _GBATCH["warm"]:
        _warm_global()
        with ST.lock:
            qn, dn, wn = ST.g_queued, ST.g_dropped, ST.g_written
        _log("global_batch warm n=%d cost_p50_us=%.1f cost_p95_us=%.1f queued=%d written=%d dropped=%d"
             % (len(rows), _pct(costs, 0.5), _pct(costs, 0.95), qn, wn, dn))
        _GBATCH["t0"] = time.time()
        _GBATCH["n"] = 0
        return n
    _GBATCH["cost"].extend(costs)
    _GALL.extend(costs)
    _GBATCH["n"] += len(rows)
    if time.time() - _GBATCH["t0"] >= 2.0:
        vals = list(_GBATCH["cost"])
        with ST.lock:
            qn, dn, wn, sk, er = (ST.g_queued, ST.g_dropped, ST.g_written, ST.g_skip, ST.g_err)
        _log("global_batch n=%d cost_p50_us=%.1f cost_p95_us=%.1f cost_max_us=%.1f "
             "queued=%d written=%d dropped=%d skip=%d err=%d"
             % (_GBATCH["n"], _pct(vals, 0.50), _pct(vals, 0.95), (max(vals) if vals else 0.0),
                qn, wn, dn, sk, er))
        _GBATCH["t0"] = time.time()
        _GBATCH["n"] = 0
        _GBATCH["cost"].clear()
    return n


# ── 常驻 ────────────────────────────────────────────────────────────────────
def _write_pidf():
    try:
        os.makedirs(RUNDIR, exist_ok=True)
        with open(PIDF, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "at": time.time(),
                       "interval_ms": INTERVAL_MS}, f, ensure_ascii=False)
    except Exception:
        pass


def _cleanup(remove_file=True):
    try:
        os.remove(PIDF)
    except Exception:
        pass
    if not remove_file:
        return
    try:
        d, why = read_file(fresh_ms=10 ** 12)
        if d and int(d.get("pid") or 0) == os.getpid():
            os.remove(OUT)
    except Exception:
        pass


def _no_throttle():
    """关掉 EcoQoS 的「执行速度降级」并抬 timer 分辨率。

    实测：这个进程 99% 时间在 WaitForSingleObject 里睡觉，Windows 会把它当后台低价值进程
    降速，于是每次 syscall 唤醒要多花上百微秒——同一条链前台跑 14µs，常驻空闲后能到 400µs。
    常驻守护本来就该是「低成本但及时」，这两行不影响别人，只是不让自己的读数失真。
    """
    got = {}
    try:
        class _S(ctypes.Structure):
            _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong),
                        ("StateMask", ctypes.c_ulong)]
        st = _S(1, 0x1, 0)          # EXECUTION_SPEED: ControlMask 置位、StateMask 清零 = 关闭
        got["ecoqos_off"] = bool(kernel32.SetProcessInformation(
            ctypes.c_void_p(-1), 4, ctypes.byref(st), ctypes.sizeof(st)))
    except Exception as e:
        got["ecoqos_off"] = "err:%r" % (e,)
    try:
        got["timer_1ms"] = int(kernel32.timeBeginPeriod(1))
    except Exception as e:
        got["timer_1ms"] = "err:%r" % (e,)
    _log("perf_tune %s" % json.dumps(got, ensure_ascii=False))
    return got


def run_daemon(seconds=None):
    """前台常驻：装钩子（失败也继续跑，写 source:"none"）→ 每 INTERVAL_MS 原子写 → 等停。"""
    hmutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if hmutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        print(json.dumps({"ok": True, "already": True, "why": "another instance holds %s" % MUTEX_NAME},
                         ensure_ascii=False))
        return 0

    os.makedirs(RUNDIR, exist_ok=True)
    stop = kernel32.CreateEventW(None, True, False, STOP_NAME)
    _write_pidf()
    _no_throttle()
    _warm_global()

    # 钩子线程：低级钩子必须在「装了它并泵消息」的线程里被回调。
    th = threading.Thread(target=_hook_thread, args=(stop,), name="hooks", daemon=True)
    th.start()
    # 等钩子线程给出结论（最多 1.5s），好让第一份文件就是有意义的 source
    t0 = time.time()
    while time.time() - t0 < 1.5:
        with ST.lock:
            if ST.hook_ok or ST.why:
                break
        time.sleep(0.02)
    with ST.lock:
        ok, why = ST.hook_ok, ST.why
    _log("daemon start pid=%d hook_ok=%s why=%r interval_ms=%d out=%s dpi=%s global_on=%s"
         % (os.getpid(), ok, why, INTERVAL_MS, OUT, DPI_MODE, GLOBAL_ON))
    write_snapshot()

    t_end = None if not seconds else time.time() + float(seconds)
    try:
        while True:
            if t_end is not None and time.time() >= t_end:
                break
            r = kernel32.WaitForSingleObject(ctypes.c_void_p(stop), INTERVAL_MS)
            if r == WAIT_OBJECT_0:
                break
            try:
                # 全局来源：先做窗口归属批处理，再写事实文件（计数器同一轮对外）
                _flush_global()
            except Exception as e:          # 全局流任何异常都不许带走常驻进程
                _log("global_flush_error %r" % (e,))
            try:
                write_snapshot()
            except Exception as e:          # 写盘失败绝不许把常驻进程带走
                _log("write_error %r" % (e,))
                time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            _flush_global()             # 最后一队事件也要落地
        except Exception:
            pass
        try:
            kernel32.SetEvent(ctypes.c_void_p(stop))    # 让钩子线程退出
        except Exception:
            pass
        th.join(timeout=1.0)
        uninstall_hooks()
        with ST.lock:
            gq, gw, gd = ST.g_queued, ST.g_written, ST.g_dropped
        _log("daemon stop pid=%d human=%d injected=%d global_queued=%d global_written=%d global_dropped=%d"
             % (os.getpid(), ST.human_count, ST.injected_count, gq, gw, gd))
        allc = list(_GALL)
        if allc:
            _log("global_cost_total n=%d p50_us=%.1f p95_us=%.1f max_us=%.1f"
                 % (len(allc), _pct(allc, 0.50), _pct(allc, 0.95), max(allc)))
        _cleanup(remove_file=True)
    return 0


def _hook_thread(stop_event):
    ok, _why = install_hooks()
    with ST.lock:
        ST.hook_ok = ok
    # 装不上也要把消息泵空转着（便宜），这样 --status 能持续读到 source:none
    _pump_until_stop(stop_event)


# ── 命令 ────────────────────────────────────────────────────────────────────
def _pid_alive(pid):
    if not pid:
        return False
    h = kernel32.OpenProcess(0x1000, 0, int(pid))       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        return True
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(h))


def cmd_start():
    d, why = read_file(fresh_ms=FRESH_MS)
    if d and why == "ok" and _pid_alive(d.get("pid")):
        print(json.dumps({"ok": True, "already": True, "pid": d.get("pid"),
                          "source": d.get("source"), "file": OUT}, ensure_ascii=False))
        return 0
    logf = open(LOG, "a", encoding="utf-8") if os.path.isdir(RUNDIR) else None
    flags = DETACHED_PROCESS | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--run"],
                         creationflags=flags, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=(logf if logf else subprocess.DEVNULL), close_fds=True)
    t0 = time.time()
    saw = None
    while time.time() - t0 < 5.0:
        d, why = read_file(fresh_ms=FRESH_MS)
        if d and why == "ok" and int(d.get("pid") or 0) == p.pid:
            saw = d
            break
        time.sleep(0.05)
    if logf:
        logf.close()
    if not saw:
        print(json.dumps({"ok": False, "err": "no_file", "pid": p.pid, "file": OUT,
                          "why": why}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "pid": p.pid, "source": saw.get("source"),
                      "human_idle_ms": saw.get("human_idle_ms"),
                      "injected_count": saw.get("injected_count"), "file": OUT},
                     ensure_ascii=False))
    return 0


def cmd_stop():
    d, why = read_file(fresh_ms=10 ** 12)
    pid = int(d.get("pid") or 0) if d else 0
    if not pid:
        try:
            pid = int((json.load(open(PIDF, encoding="utf-8")) or {}).get("pid") or 0)
        except Exception:
            pid = 0
    h = kernel32.OpenEventW(0x0002, 0, STOP_NAME)     # EVENT_MODIFY_STATE
    if h:
        kernel32.SetEvent(ctypes.c_void_p(h))
        kernel32.CloseHandle(ctypes.c_void_p(h))
    t0 = time.time()
    while time.time() - t0 < 3.0:
        if not _pid_alive(pid) and not os.path.exists(OUT):
            break
        time.sleep(0.05)
    alive = _pid_alive(pid)
    if not alive and os.path.exists(OUT):
        try:
            os.remove(OUT)       # 进程已不在，文件是残骸：清掉，别让消费者读旧事实
        except Exception:
            pass
    print(json.dumps({"ok": not alive, "pid": pid, "still_alive": alive,
                      "file_exists": os.path.exists(OUT)}, ensure_ascii=False))
    return 0 if not alive else 1


def cmd_status():
    d, why = read_file(fresh_ms=10 ** 12)
    if not d:
        print(json.dumps({"ok": False, "file": OUT, "why": why,
                          "pid_alive": False, "source": "none"}, ensure_ascii=False))
        return 0
    alive = _pid_alive(d.get("pid"))
    age_ms = None
    try:
        age_ms = int((time.time() - os.path.getmtime(OUT)) * 1000)
    except Exception:
        pass
    out = dict(d)
    gsz = None
    try:
        gsz = os.path.getsize(GLOG)
    except OSError:
        gsz = None
    out.update({"file": OUT, "fresh_ms": age_ms, "pid_alive": alive,
                "read_why": read_file()[1],
                "global_file": GLOG, "global_size": gsz})
    print(json.dumps(out, ensure_ascii=False))
    return 0


def _inject_null_move():
    """注入一次「净位移为零」的鼠标移动（+3px 再 -3px，MOUSEEVENTF_MOVE）。

    这是最便宜的探针：真的走 SendInput → Windows 必然给钩子打 LLMHF_INJECTED，
    光标晃 3px 又回到原处，不点任何东西（注入点击会真点到她的窗口，不做）。
    实测：dx=dy=0 的移动不产生任何事件（系统直接吞掉），必须是非零位移。
    """
    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", ctypes.c_ulong), ("u", _U)]

    MOUSEEVENTF_MOVE = 0x0001
    user32.SendInput.restype = ctypes.c_uint
    n = 0
    for dx in (3, -3):
        inp = INPUT(type=0)
        inp.mi = MOUSEINPUT(dx, 0, 0, MOUSEEVENTF_MOVE, 0, 0)
        n += int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) or 0)
        time.sleep(0.02)
    return n


def cmd_selftest():
    """自检：起钩子 → 自己注入一次原地不动的移动 → 读数必须这样分：
    注入计数涨、人类计数不涨、human_idle_ms 不缩（不被注入「刷新」成 0）。
    """
    rc = cmd_start()
    if rc != 0:
        return rc
    d1, _ = read_file()
    if not d1:
        print(json.dumps({"ok": False, "why": "no_file"}, ensure_ascii=False))
        return 1
    idle1 = d1.get("human_idle_ms")
    inj1 = int(d1.get("injected_count") or 0)
    n = _inject_null_move()
    time.sleep(0.45)          # 等两轮写盘（200ms × 2）
    d2, why = read_file()
    if not d2:
        print(json.dumps({"ok": False, "why": why}, ensure_ascii=False))
        return 1
    idle2 = d2.get("human_idle_ms")
    inj2 = int(d2.get("injected_count") or 0)
    hc2 = int(d2.get("human_count") or 0)
    # 「分得清」的硬判据：注入事件只涨 injected_*，绝不涨 human_*；注入也不把空闲时间刷新变小。
    # human_idle_ms 为 null = 钩子装上之后还没有过一次她本人的输入（未知），此时只断言人类侧没被污染。
    not_refreshed = (idle2 is None) or (idle1 is not None and idle2 >= idle1)
    ok = (d2.get("source") == "hook" and inj2 > inj1
          and hc2 == int(d1.get("human_count") or 0) and not_refreshed)
    print(json.dumps({"ok": bool(ok), "send_input_n": n, "source": d2.get("source"),
                      "injected_count": [inj1, inj2], "human_idle_ms": [idle1, idle2],
                      "human_count": [d1.get("human_count"), hc2],
                      "why": d2.get("why", "")}, ensure_ascii=False))
    return 0 if ok else 1


def main(argv):
    if "--run" in argv:
        return run_daemon()
    if "--start" in argv:
        return cmd_start()
    if "--stop" in argv:
        return cmd_stop()
    if "--status" in argv:
        return cmd_status()
    if "--selftest" in argv:
        return cmd_selftest()
    print(json.dumps({"usage": "输入归属.py --start|--stop|--status|--run|--selftest",
                      "out": OUT, "interval_ms": INTERVAL_MS, "fresh_ms": FRESH_MS},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
