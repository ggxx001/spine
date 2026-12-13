# 生成物，勿手改；源=工具/界面反射/动作_本地.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# 动作_本地.py —— 脊髓的本地动作层（2026-11-24）
# 为什么有这个：动作.ps1 每次调用要新起 pwsh（≈370ms）并在里面 Add-Type 编译一段 C#（≈700ms），
# 再 spawn 两次 python（查规则 / 闸门 mark，各 ≈105ms）——点一下要 1.2 秒以上，她嫌慢。
# 这里用 ctypes 直接调 user32：鼠标轨迹/按键/滚轮/粘贴，毫秒级；规则与让位闸仍在 脊髓统.py 里过（那边已经查过）。
# 口径：动作.ps1 仍是后备（SPINE_MOTOR=ps），两边输出同形：一行 JSON。
import os, sys, json, time, ctypes, functools
import 回执
import 落地
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("SPINE_HOME") or os.path.join(os.path.expanduser("~"), ".spine")
STOPF = os.path.join(BASE, "STOP")
LOCKF = os.path.join(BASE, "脊髓锁.json")
MINEF = os.path.join(BASE, "我上次动作.json")
HUD_DIR = os.path.join(BASE, "eye-test")
HUD_BEAT = os.path.join(HUD_DIR, "hud_beat.txt")
HUD_ON = os.path.join(HUD_DIR, "hud_on.txt")
HUD_PY = os.path.join(HUD_DIR, "hud_cursor.py")
_HUD = {"last_try": 0.0}

u = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


u.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
u.SendInput.restype = wintypes.UINT
u.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
u.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
# 剪贴板：必须把句柄按 64 位声明，否则默认 int 会把指针截断 → access violation（2026-11-24 实测）
HGLOBAL = ctypes.c_void_p
k32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
k32.GlobalAlloc.restype = HGLOBAL
k32.GlobalLock.argtypes = (HGLOBAL,)
k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = (HGLOBAL,)
k32.GlobalUnlock.restype = wintypes.BOOL
u.OpenClipboard.argtypes = (wintypes.HWND,)
u.OpenClipboard.restype = wintypes.BOOL
u.EmptyClipboard.restype = wintypes.BOOL
u.SetClipboardData.argtypes = (wintypes.UINT, HGLOBAL)
u.SetClipboardData.restype = HGLOBAL
u.GetClipboardData.argtypes = (wintypes.UINT,)
u.GetClipboardData.restype = HGLOBAL
u.CloseClipboard.restype = wintypes.BOOL

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
VK = {"ENTER": 0x0D, "TAB": 0x09, "ESC": 0x1B, "ESCAPE": 0x1B, "BS": 0x08, "BACKSPACE": 0x08,
      "DEL": 0x2E, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23, "PGUP": 0x21, "PAGEDOWN": 0x22,
      "PGDN": 0x22, "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27, "SPACE": 0x20,
      "CAPSLOCK": 0x14, "INSERT": 0x2D, "INS": 0x2D, "PRTSC": 0x2C, "APPS": 0x5D}
for _i in range(1, 13):
    VK["F%d" % _i] = 0x6F + _i


def _dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            u.SetProcessDPIAware()
        except Exception:
            pass


_dpi()


def _now():
    return time.time()


def _log_i(msg):
    try:
        with open(os.path.join(BASE, "反射日志.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%m-%d %H:%M:%S") + "  " + msg + "\n")
    except Exception:
        pass


def _idle_ms():
    """距她上一次真实输入多少毫秒（注入的 SetCursorPos/mouse_event 不产生输入事件）。"""
    try:
        class LII(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
        li = LII()
        li.cbSize = ctypes.sizeof(LII)
        if not u.GetLastInputInfo(ctypes.byref(li)):
            return 99999
        return (k32.GetTickCount() - li.dwTime) & 0xFFFFFFFF
    except Exception:
        return 99999


def _yield_mod():
    """拿到 闸门.py 模块（同目录）。拿不到就抛——让位判据没有第二个来源可退。"""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 闸门
    return 闸门


def _yield_threshold_s():
    """「她停手多久才允许我动」——唯一来源 闸门.MIN_USER_IDLE，本文件不写第二个数。

    2026-12-13（债 act-local-move-yield-150ms）：这里原来是 `_idle_ms() < 150`，
    比她停手满 4 秒的红线松 26 倍，而且是与 闸门.py 并存的第三个数。现在只读那一个。
    """
    return float(_yield_mod().MIN_USER_IDLE)


def gate_check():
    """问一次让位闸：她动没动键鼠。判据、阈值、钩子/邻近法取舍全在 闸门.human_busy()。

    返回 (ok, why, idle_sec, source)：ok=True 放行 / False 拒绝——与 闸门.check() 的极性一致，
    也和 测试_动作通道收口.py 认的「not ok → 终止」形状一致。本文件不持有任何阈值。
    """
    _busy, _why, _idle, _src = _yield_mod().human_busy()
    return (not _busy), _why, _idle, _src


def _yield_gate():
    """(ok, why) 两元组薄壳：给不走 run_cli、却直连 _send_mouse 的适配器（纸牌）用。

    2026-12-13（债 act-probe-fake-gate-green）：判据仍然只有 gate_check() 一处
    （闸门.human_busy + MIN_USER_IDLE），这里只把 4 元组收成适配器要的两元组，
    不新造第二套判断、不写第二个阈值。
    """
    _ok, _why, _idle, _src = gate_check()
    return _ok, _why


# ==== 2026-12-13（债 act-local-motor-entry-no-gate）：本层接 闸门 的统一闸 ====
# 以前 run_cli 只有 STOP、脊髓锁和 human_move 里的空闲检查；上一轮补的 gate_check 只到
# 「允许操作 / 让位」这一层，提权闸（置前）和「放行前复核」都不在链上。现在 run_cli 的
# 动手分支与屏幕/焦点/适配器走**同一个函数** 闸门.guard_common：
#   提权闸（确定性判据，等也没用）→ 让位闸（等她停手满 MIN_USER_IDLE）→ 放行前复核提权闸。
# 本文件只转发，不写第二份判定顺序、不写第二个秒数（timeout 由 闸门 按 step 给）。
def 闸门_guard(step=1, kind=None, point=None, keyboard=False, hwnd=0):
    """run_cli 动手分支的**唯一**过闸入口。返回 (ok, why, gate_kind)。

    gate_kind 是 "让位闸" / "提权闸" / ""（放行）。名字带「闸门」是给 测试_动作通道收口
    的静态扫描认的：它按调用行的名字文本识别闸门调用，`_GM.guard_common(...)` 那种写法
    它不认（会被判成「run_cli 里没有闸门调用」）。

    异常也在这一层收口（放行不了就返回 False）：run_cli 那边保持「裸赋值 + if not 就
    return」的直白形状——收口审计靠数据流认「闸的结论进了终止分支」，把调用包在
    run_cli 自己的 try 里会让它认不出来（2026-12-13 实测）。
    """
    try:
        return _yield_mod().guard_common(step=step, kind=kind, hwnd=hwnd,
                                         point=point, keyboard=keyboard)
    except Exception as _ge:
        return False, "闸门判定抛异常（%s: %s），判不了就不动" % (
            type(_ge).__name__, str(_ge)[:120]), ""


# ==== 2026-12-13（债 act-local-motor-entry-no-gate）闸门拒的回执 + 程序内入口闸 ====
# 这一块只做两件事，判据一条都不新造：
#   ① 回执只有一种口径 —— 构造器是 锁回执.闸门拒()（kind="gate_blocked"），本文件只补动作层
#      的字段（state/gate_target/need_user/sent_bytes…）。rc 按既有动作层契约：
#      提权闸 7（动作.ps1:41 与 锁回执 注释里都是这么分的）、其余闸 3（＝RC_GATE_BLOCKED）。
#   ② 程序内直连这几个公开函数（human_key / human_type / _click_btn / human_move / drag / scroll）
#      以前一个闸都不判——只有 run_cli 那条 CLI 路判。现在公开入口自己判一次**同一条**
#      guard_common；run_cli 已经把闸过完了，它进来时不再判第二遍（深度计数，不是第二套判据）。
class GateBlocked(RuntimeError):
    """闸门拒绝：一个输入字节都没发。`.receipt` 是结构化回执（锁回执 的 gate_blocked 口径）。"""

    def __init__(self, receipt):
        self.receipt = dict(receipt or {})
        RuntimeError.__init__(self, "闸门拒绝：" + str(self.receipt.get("why") or ""))


_GATE_DEPTH = [0]      # >0 = 已经在闸内（run_cli 或外层公开入口），内层不再判第二遍


def _rec_mod():
    """拿到 锁回执.py（叶子模块，只 import math/time，任何层都能轻量导入）。"""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 锁回执
    return 锁回执


def 闸门回执(kind, why, gate_kind="", **扩展):
    """闸门拒的唯一回执：kind=gate_blocked，rc 按闸的种类，其余键都是兼容用的扩展。

    被拒时上层只读回执就能分清「她在用键鼠（等她就让开了）」和「权限/规则不许（等她也没用）」，
    所以这两类不合并：这条路上的一律是 gate_blocked（锁被占是另一类，不走这里）。
    """
    _rc = 7 if gate_kind == "提权闸" else 3
    _ext = {"state": "refused", "gate_target": "elev" if _rc == 7 else "yield",
            "gate_kind": gate_kind, "need_user": True, "action": kind,
            "motor": "local", "sent_bytes": 0}
    _ext.update(扩展)
    return _rec_mod().闸门拒("local-motor@%d" % os.getpid(), 为什么=why, rc=_rc, **_ext)


def _entry_gate(kind, point_of=None, keyboard=False):
    """程序内公开入口的过闸装饰器：判的是同一条 闸门.guard_common。

    为什么需要：这几个函数是**对外**的（适配器 / 实验 / 手工脚本直接 import 它们），
    run_cli 那条 CLI 闸守不到。以前从这些函数进来的动作只碰得到 human_move 里的让位闸，
    提权闸与「放行前复核」完全不在链上。
    深度计数保证「一次动作只判一遍」：run_cli 判完放行后把计数抬起来，内层看到就不再判。
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            if _GATE_DEPTH[0]:
                return fn(*a, **kw)
            _pt = None
            if point_of is not None:
                try:
                    _pt = point_of(*a, **kw)
                except Exception:
                    _pt = None          # 抠不出落点就按「无落点」交给闸（它自己会退到前台判）
            _ok, _why, _gk = 闸门_guard(step=1, kind=kind, point=_pt, keyboard=keyboard)
            if not _ok:
                _r = 闸门回执(kind, _why, _gk)
                _log_i("%s %s（程序内直连）：%s" % (
                    "ELEV-ABORT" if _r.get("rc") == 7 else "YIELD-ABORT", kind, _why))
                raise GateBlocked(_r)
            _GATE_DEPTH[0] += 1
            try:
                return fn(*a, **kw)
            finally:
                _GATE_DEPTH[0] -= 1
        return wrapper
    return deco


def _gate_target(action, x=None, y=None):
    """这条 CLI 动作的输入会落到谁身上 —— 只回答「哪个窗口」，比权限仍只有 闸门 一处
    （与 脊髓统._motor_target_hwnd 的口径一致）。key/type/scroll 发给焦点窗口，不看坐标；
    click/hover/move/drag 看落点（drag 只看起点；往空处时不带 hwnd 由 闸门 退到前台判，只加严）。"""
    if action in ("key", "type", "scroll"):
        return {"point": None, "keyboard": action in ("key", "type")}
    try:
        return {"point": (int(x), int(y)), "keyboard": False}
    except Exception:
        return {"point": None, "keyboard": False}


def _idle_read():
    """回执里那两个字段（idle / gate_source）的读数来源：**只取数，不参与放行**。

    判据仍然只有 闸门.guard_common 一处；这里问同一份实现（闸门.human_busy），
    是为了让被拒回执能写清「她刚才多久前动过」——脊髓统 的让步重试按这个数睡。
    判不了就 (None, None)，不 fail-closed（拒绝与否已经由闸判完了）。
    """
    try:
        _b, _w, _idle, _src = _yield_mod().human_busy()
        return _idle, _src
    except Exception:
        return None, None


def _mark():
    """记一笔「我刚动过」——闸门.py 用它把我注入的输入和她本人的输入分开。

    2026-12-13：改成**每次真的发出输入就记一次**（_send_mouse / _key_event 里调），不是只在
    动作结束时记。原因：闸门判「这次输入是不是我的」用的是「最后输入时刻 ≈ 我上次动作时刻
    （±0.3s）」，而结束时记的 at 还裹着收尾 settle（click 0.09s、type 0.25s）——连点时差的
    那 0.3~0.5 秒会把我自己的点击判成她的，于是在 4 秒闸上把正常的连点全拒了。
    """
    try:
        json.dump({"at": _now()}, open(MINEF, "w", encoding="utf-8"))
    except Exception:
        pass


def _stop():
    return os.path.exists(STOPF)


# ==== 2026-11-24 运行期加固②：注入前最后一刻检查 STOP ====
# 以前只在 run_cli 入口查一次；长动作（移动 400ms、连续点击、拖拽）中途踩刹车查不到。
# 现在每个「真的要写屏幕」的系统调用前都查：SetCursorPos / SendInput / 粘贴。
# 命中抛 StopInterrupt → run_cli 转成结构化 rc3 {"stopped": true}，并说明鼠标到底动没动。
class StopInterrupt(Exception):
    def __init__(self, why="STOP 急停", moved=False):
        super().__init__(why)
        self.why = why
        self.moved = bool(moved)


_ACT = {"moved": False, "injected": 0}


def _beat():
    """告诉 hud_cursor「我在操作」——它读 hud_beat.txt，5 秒内新鲜就亮「我在操作」。"""
    try:
        with open(HUD_BEAT, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception:
        pass


def _ensure_hud():
    """hud_cursor 没在跑就拉起来（它每 150ms 写 hud_on.txt，2 秒内新鲜算活着）。"""
    try:
        if time.time() - os.path.getmtime(HUD_ON) < 2.0:
            return
    except Exception:
        pass
    if time.time() - _HUD["last_try"] < 10.0:
        return
    _HUD["last_try"] = time.time()
    try:
        import subprocess
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            exe = exe[:-10] + "pythonw.exe"
        subprocess.Popen([exe, HUD_PY], creationflags=0x08000000,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _stop_or_raise(what="注入"):
    if _stop():
        raise StopInterrupt("STOP 急停（%s 前最后一次检查）" % what, moved=_ACT["moved"])
    _beat()
    _ensure_hud()


def _lock_take():
    try:
        if os.path.exists(LOCKF):
            j = json.load(open(LOCKF, encoding="utf-8"))
            if j.get("pid") != os.getpid() and (_now() - float(j.get("at") or 0)) < 15:
                return False
    except Exception:
        pass
    try:
        json.dump({"pid": os.getpid(), "at": int(_now())}, open(LOCKF, "w", encoding="utf-8"))
    except Exception:
        pass
    return True


def _lock_drop():
    try:
        if os.path.exists(LOCKF):
            os.remove(LOCKF)
    except Exception:
        pass


def _cursor():
    p = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _move_path(x0, y0, x1, y1):
    """最小加加速度轨迹，时长按 Fitts 律夹在 90–420ms（与 输入序列.ps1 同一条曲线）。"""
    import math
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    dur = int(min(420, max(90, 90 + 70 * math.log(dist / 40 + 1, 2))))
    n = max(6, int(dur / 12))
    pts = []
    for i in range(1, n + 1):
        t = i / n
        s = 10 * t ** 3 - 15 * t ** 4 + 6 * t ** 5
        pts.append((int(round(x0 + dx * s)), int(round(y0 + dy * s))))
    pts[-1] = (x1, y1)
    return pts, dur, dist


def _yield_msg(why, src="?"):
    """一句能对账的拒绝理由：读数 + 阈值来源（常量名 + 值）+ 读数来源。"""
    try:
        _th = "%.1f 秒" % _yield_threshold_s()
    except Exception:
        _th = "读不到（闸门.MIN_USER_IDLE 导入失败）"
    return "她动了键鼠，让开（%s；阈值 %s = 闸门.MIN_USER_IDLE；读数来源 %s）" % (why, _th, src)


@_entry_gate("move", lambda x, y=None, *a, **k: (x, y))
def human_move(x, y, ms=0, no_idle=False):
    _stop_or_raise("移动开始")
    # 2026-12-13（债 act-local-move-yield-150ms）：起步前就问闸——她在动就一步都不走。
    # 以前只在第 3/6/9… 步查，前两步已经挪过光标了，那不算「让开」。
    if not no_idle:
        _gok, _why, _idle_s, _src = gate_check()
        if not _gok:
            _log_i("YIELD-ABORT 移动起步被拒：%s" % _why)
            raise RuntimeError(_yield_msg(_why, _src))
    x0, y0 = _cursor()
    pts, dur, dist = _move_path(x0, y0, x, y)
    n = len(pts)
    t0 = _now()
    for i, (px, py) in enumerate(pts, 1):
        if i % 3 == 0:
            _stop_or_raise("移动第 %d/%d 步" % (i, n))
            # 途中同一判据：阈值仍只来自 闸门.MIN_USER_IDLE（不再是 150ms）
            if not no_idle:
                _gok, _why, _idle_s, _src = gate_check()
                if not _gok:
                    _log_i("YIELD-ABORT 移动第 %d/%d 步被拒：%s" % (i, n, _why))
                    raise RuntimeError(_yield_msg(_why, _src))
        u.SetCursorPos(px, py)
        _ACT["moved"] = True
        time.sleep(0.012)
    _stop_or_raise("移动到点")
    u.SetCursorPos(int(x), int(y))
    return {"dist": int(dist), "moveMs": int(dur), "steps": n, "realMs": int((_now() - t0) * 1000)}


def _send_input_checked(inp, what):
    """SendInput 送进几个事件；0 个 = 这次输入**没发生**（UIPI 挡、桌面被切、输入被禁）。

    2026-12-06 fix-4（C1）：三处 SendInput 原来都丢返回值，于是「一个字节都没送进去」
    照样往下报 ok:true —— 与「管理员窗口点不动还报成功」是同一个假成功。现在直接抛。
    """
    n = u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if not n:
        try:
            _le = int(ctypes.windll.kernel32.GetLastError())
        except Exception:
            _le = -1
        raise RuntimeError("SendInput 送进 0 个事件（GetLastError=%s）：%s 没有发生" % (_le, what))
    return int(n)


def _send_mouse(flags, data=0, force=False):
    """force=True 只给「收尾必须发的松开」用（STOP 打断拖拽时要把按键放掉，不能卡住）"""
    if not force:
        _stop_or_raise("SendInput(0x%04x)" % flags)
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=0)
    _send_input_checked(inp, "鼠标事件 0x%04x" % flags)
    _ACT["injected"] += 1
    _mark()      # 2026-12-13：每发一次就记「我的最后动作时刻」，供 闸门 分辨是不是她的输入


@_entry_gate("click", lambda x, y=None, *a, **k: (x, y))
def _click_btn(x, y, button="left", count=1):
    mv = human_move(x, y, 120)
    flags = {"right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}.get(button, (0x0002, 0x0004))
    for _ in range(max(1, int(count))):
        _send_mouse(flags[0])
        time.sleep(0.06)
        try:
            _send_mouse(flags[1])
        except StopInterrupt:
            # 按下之后被 STOP 打断：先把键放掉再抛，别把系统留在「一直按着」的状态
            _send_mouse(flags[1], force=True)
            raise
        time.sleep(0.09)
    _log_i("CLICK %s x%s (%s,%s) move=%sms" % (button, count, x, y, mv["realMs"]))
    return mv


@_entry_gate("scroll")
def human_scroll(direction="down", amount=3):
    d = 120 if str(direction).lower() in ("up", "上") else -120
    du = d if d > 0 else (d + (1 << 32))
    for _ in range(max(1, int(amount))):
        _send_mouse(MOUSEEVENTF_WHEEL, du)
        time.sleep(0.08)
    _log_i("SCROLL %s x%s" % (direction, amount))
    return {"dir": direction, "amount": int(amount)}


def _move_rel(dx, dy):
    """相对位移（MOUSEEVENTF_MOVE）：只 SetCursorPos 的话，Unity/部分游戏读不到移动事件。"""
    if not dx and not dy:
        return
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx=int(dx), dy=int(dy), mouseData=0, dwFlags=0x0001, time=0, dwExtraInfo=0)
    # fix-4（C1）：相对移动被拒（UIPI/桌面切换）也不是 0 代价——抛出来，别让上层以为拖拽「喂了事件」。
    _send_input_checked(inp, "相对移动 (%d,%d)" % (int(dx), int(dy)))


def _drag_threshold():
    """系统拖拽阈值（SM_CXDRAG/SM_CYDRAG，通常 4px）：起点位移小于它，应用只当点击。"""
    try:
        return max(2, int(u.GetSystemMetrics(68))), max(2, int(u.GetSystemMetrics(69)))
    except Exception:
        return 4, 4


@_entry_gate("drag", lambda x1, y1=None, *a, **k: (x1, y1))
def human_drag(x1, y1, x2, y2, ms=450, hold=140):
    """按下→过阈值→缓出路径→落点停留→松开。

    2026-12-01：之前是固定 3px 破阈值 + 匀速直线，长距离（>600px）和拖牌类界面
    经常「拎起来了但没放下」。改成：按系统阈值取 2 倍位移过线、ease-out 缓出、
    1px 横向抖动喂连续 move 事件、落点按住 hold 毫秒再松。
    """
    import math
    human_move(x1, y1, 150)
    _send_mouse(0x0002)
    steps = 0
    try:
        time.sleep(0.08)
        thx, thy = _drag_threshold()
        kick_x = (2 * thx) if x2 >= x1 else -(2 * thx)
        kick_y = (2 * thy) if y2 >= y1 else -(2 * thy)
        u.SetCursorPos(int(x1) + kick_x, int(y1) + kick_y // 2)
        _ACT["moved"] = True
        time.sleep(0.06)
        sx, sy = _cursor()
        dx, dy = x2 - sx, y2 - sy
        dist = math.hypot(dx, dy)
        ms = max(200, int(ms or 450))
        steps = int(min(80, max(24, dist / 18)))
        per = max(0.006, ms / steps / 1000.0)
        for i in range(1, steps + 1):
            t = i / steps
            e = 1 - (1 - t) ** 3          # ease-out：先快后慢，落点前不飘
            tx = int(round(sx + dx * e))
            ty = int(round(sy + dy * e))
            # 2026-12-01：绝对位移必须用 SetCursorPos。用 MOUSEEVENTF_MOVE 相对位移时，
            # 系统会按 DPI 缩放（这台 150%）把它放大 1.5 倍，长距离最后一脚会冲过落点，
            # 表现就是「拎起来了但放错地方」——长串牌从来不落地就是它。
            u.SetCursorPos(tx, ty)
            if i % 4 == 0:
                _move_rel(1 if i % 8 == 0 else -1, 0)   # 喂一个真 move 事件，别让应用只看到瞬移
            _ACT["moved"] = True
            if i % 5 == 0:
                _stop_or_raise("拖拽第 %d/%d 步" % (i, steps))
            time.sleep(per)
        _stop_or_raise("拖拽落点")
        u.SetCursorPos(int(x2), int(y2))
        time.sleep(max(0, int(hold or 0)) / 1000.0)
    finally:
        # 拖拽中途被 STOP 打断也要松开左键（force：不再受 STOP 拦截，否则键会一直按着）
        _send_mouse(0x0004, force=True)
    _log_i("DRAG (%s,%s)->(%s,%s) ms=%s steps=%s hold=%s" % (x1, y1, x2, y2, ms, steps, hold))
    return {"from": [x1, y1], "to": [x2, y2], "ms": int(ms), "steps": int(steps), "hold": int(hold or 0)}


def _key_event(vk, up=False, scan=0, unicode_char=None, force=False):
    if not force:
        _stop_or_raise("键盘 SendInput")
    inp = INPUT(type=INPUT_KEYBOARD)
    if unicode_char is not None:
        inp.u.ki = KEYBDINPUT(wVk=0, wScan=ord(unicode_char), dwFlags=KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0),
                              time=0, dwExtraInfo=0)
    else:
        inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    u_what = ("字符 %r" % unicode_char) if unicode_char is not None else ("VK 0x%02x%s" % (int(vk), " 松开" if up else ""))
    _send_input_checked(inp, "键盘事件 " + u_what)
    _ACT["injected"] += 1
    _mark()      # 同上：连续敲键时不让 4 秒闸把自己的键判成她的


def normalize_keys(s):
    """与 输入序列.ps1 的 Normalize-Keys 同一套口径：^ % + 前缀、ctrl+shift+s、ENTER→{ENTER}。"""
    t = (s or "").strip()
    if not t:
        return t
    if "{" in t or "}" in t:
        return t
    if t[0] in "^%+~":
        return t
    if "+" in t and not t.endswith("+"):
        parts = t.split("+")
        pre, last = "", parts[-1]
        for p in parts[:-1]:
            pl = p.strip().lower()
            pre += {"ctrl": "^", "alt": "%", "shift": "+", "win": "^%"}.get(pl, "")
        if len(last) == 1:
            return pre + last
        return pre + "{" + last.upper() + "}"
    if len(t) == 1:
        return t
    if t.isalnum():
        return "{" + t.upper() + "}"
    return t


def _vk_for_char(ch):
    r = u.VkKeyScanW(ctypes.c_wchar(ch))
    vk = r & 0xFF
    shift = (r >> 8) & 0xFF
    return (vk, bool(shift & 1))


@_entry_gate("key", keyboard=True)
def human_key(keys):
    norm = normalize_keys(keys)
    if norm != keys:
        _log_i("KEY 规范化: '%s' -> '%s'" % (keys, norm))
    i = 0
    ctrl = alt = shift = win = False
    while i < len(norm):
        ch = norm[i]
        if ch == "^":
            ctrl = True; i += 1; continue
        if ch == "%":
            alt = True; i += 1; continue
        if ch == "+":
            shift = True; i += 1; continue
        if ch == "~":
            win = True; i += 1; continue
        if ch == "{":
            j = norm.find("}", i)
            if j < 0:
                raise ValueError("花括号没闭合：%r" % norm)
            name = norm[i + 1:j].upper()
            i = j + 1
            vk = VK.get(name)
            if vk is None and len(name) == 1:
                vk, need_shift = _vk_for_char(name.lower())
                shift = shift or need_shift
            if vk is None:
                raise ValueError("不认识的键名：%s" % name)
        else:
            vk, need_shift = _vk_for_char(ch)
            shift = shift or need_shift
            i += 1
        mods = []
        if ctrl: mods.append(0x11)
        if alt: mods.append(0x12)
        if shift: mods.append(0x10)
        if win: mods.append(0x5B)
        for m in mods:
            _key_event(m)
            time.sleep(0.012)
        _key_event(vk)
        time.sleep(0.02)
        _key_event(vk, up=True)
        for m in reversed(mods):
            _key_event(m, up=True)
            time.sleep(0.008)
        ctrl = alt = shift = win = False
    _log_i("KEY " + norm)
    return {"keys": norm}


def _clip_get():
    CF_UNICODETEXT = 13
    if not u.OpenClipboard(None):
        return None
    try:
        h = u.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = k32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            k32.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def _clip_set(text):
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    if not u.OpenClipboard(None):
        return False
    try:
        u.EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = k32.GlobalLock(h)
        if not p:
            return False
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        # 句柄交给系统后不要再释放
        return bool(u.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        u.CloseClipboard()


@_entry_gate("type", keyboard=True)
def human_type(text, verify_hwnd=0):
    """走剪贴板粘贴（中文/特殊字符安全），存→贴→尽力恢复，与 输入序列.ps1 一致。

    2026-12-14（债 act-type-proof-two-standards）：本函数自己只证明「剪贴板写进去了、^v 发出去了」。
    「字有没有真进窗口」的判据在 落地.py：给了 verify_hwnd 就当场读前后文本并写 landed，
    没给就 landed=None（＝**没验**，不是绿）。以前回执只有 ok:True，调用方分不清「发了」和「落了」。
    """
    before = 落地.读窗口文本(verify_hwnd) if verify_hwnd else ""
    saved, saved_ok = None, False
    try:
        saved = _clip_get()
        saved_ok = True
    except Exception:
        pass
    if not _clip_set(text):
        raise RuntimeError("写剪贴板失败")
    time.sleep(0.12)
    human_key("^v")
    time.sleep(0.25)
    restored = False
    try:
        if saved_ok and saved is not None:
            _clip_set(saved)
            restored = True
    except Exception:
        pass
    landed, after = (None, "")
    if verify_hwnd:
        landed, after = 落地.等落定(verify_hwnd, before, text, 0.6)
    _log_i("TYPE %d chars (clipboard); saved=%s restored=%s verified=%s landed=%s"
           % (len(text), saved_ok, restored, bool(verify_hwnd), landed))
    out = {"chars": len(text), "clipboard_saved": saved_ok,
           "clipboard_restored": restored, "verified": bool(verify_hwnd), "landed": landed}
    if verify_hwnd:
        out["text_before_len"] = len(before or "")
        out["text_after_len"] = len(after or "")
        out["want_n"] = 落地.WANT_N
    return out


def probe():
    """问一次**跟 run_cli 同一个闸**（闸门.guard_common），把实测值写进回执。

    2026-12-13（债 act-local-motor-entry-no-gate）：以前这里只问 gate_check()（允许操作/让位），
    却让 gate 看着像「能发输入」的自称——提权闸根本不在链上（债 act-probe-fake-gate-green 的
    同一个坑）。现在：
      - gate / ok 只来自 闸门.guard_common（提权闸置前 → 让位闸 → 放行前复核），与 run_cli 同一条；
      - why 原样转发闸给的原因（"让位闸：…" / "提权闸：…"），本函数不再自己编一句「通过」；
      - 闸自己抛异常时按 闸门.py 的极性 fail-closed（判不了就不放行）；
      - rc 随实测走：0 放行 / 3 拦下，run_cli 的 probe 分支直接用它。
    probe 仍然**不动鼠标、不发键**：只读一次闸（step=1 → 闸门 给 0 秒预算，不等）。
    """
    try:
        _gate, _gwhy, _gkind = 闸门_guard(step=1, kind="probe")
    except Exception as _e:
        # 闸自己坏了也是「判不了」——按 闸门.py 的极性 fail-closed，不借绿
        _gate, _gwhy, _gkind = False, "闸门不可用（%s）——判不了就不放行" % str(_e)[:120], ""
    _idle, _src = _idle_read()
    _st = _stop()
    ok = bool(_gate) and (not _st)
    why = "STOP 急停（本地动作层拒绝）" if _st else (_gwhy or "")
    try:
        _idle_s = round(float(_idle), 3) if _idle is not None else None
    except Exception:
        _idle_s = None
    return {"ok": ok, "gate": bool(_gate), "why": why,
            "idle": _idle_s, "idle_ms": _idle_ms(), "gate_source": _src,
            "sent_bytes": 0, "moved": False, "rc": 0 if ok else 3, "motor": "local"}


MOVING = ("click", "move", "hover", "drag", "scroll", "key", "type", "rclick", "dbl")


def run_cli(argv):
    """与 动作.ps1 同一套参数：-Action click -X 1 -Y 2 [-Button right] [-Count 2] [-Keys ^L] [-Text 你好] ..."""
    def g(name, default=""):
        if name in argv:
            i = argv.index(name)
            if i + 1 < len(argv):
                return argv[i + 1]
        return default

    action = g("-Action", "probe")
    t0 = _now()
    _ACT["moved"] = False
    _ACT["injected"] = 0
    if action in MOVING and _stop():
        # 2026-12-13（债 act-local-motor-entry-no-gate）：与闸门拒同一种回执口径（kind=gate_blocked）——
        # 急停也是「现在不许我动」，上层读一份回执就能分种类；stopped=True 这个老键原样留着。
        _sr = 闸门回执(action, "STOP 文件存在：本地动作层拒绝", "急停",
                        stopped=True, gate_target="stop")
        return 3, json.dumps(_sr, ensure_ascii=False)
    # 2026-12-13（债 act-local-motor-entry-no-gate）：以前这条路上只有 STOP、脊髓锁和
    # human_move 里的空闲检查；上一轮补的 gate_check 只到「允许操作 / 让位」，提权闸与
    # 「放行前复核」都不在链上。现在与屏幕/焦点/适配器**同一个** 闸门.guard_common：
    # 提权闸置前 → 让位闸（她 4 秒内动过键鼠就一个字节都不发）→ 放行前复核提权闸。
    # 阈值只认 闸门.MIN_USER_IDLE、秒数只认 闸门.gate_timeout，本文件不写第二个。
    if action in MOVING:
        _tgt = _gate_target(action, g("-X", "0"), g("-Y", "0"))
        _gok_b, _why, _gkind = 闸门_guard(step=1, kind=action,
                                          point=_tgt["point"], keyboard=_tgt["keyboard"])
        if not _gok_b:
            _idle, _src = _idle_read()
            # 回执走 锁回执.闸门拒 的唯一口径（kind=gate_blocked）；rc 仍按动作层老契约：
            # 提权闸 7（动作.ps1:41）、其余闸 3（＝RC_GATE_BLOCKED）。
            # 老键 state/gate_target/need_user/sent_bytes/threshold/idle/gate_source 全在，
            # 手眼 / 序列 / 脊髓统 / 测试_让位闸四通道 读它们的地方一个字都不用改。
            _r = 闸门回执(action, _why, _gkind, idle=_idle, gate_source=_src,
                        threshold=_yield_threshold_s())
            _log_i("%s run_cli %s：%s" % (
                "ELEV-ABORT" if _r.get("rc") == 7 else "YIELD-ABORT", action, _why))
            return int(_r.get("rc", 3)), json.dumps(_r, ensure_ascii=False)
    if action in MOVING and not _lock_take():
        return 6, json.dumps(回执.build(action, "action", False,
                                        why="lock_blocked：另一个进程正在驱动",
                                        motor="local"), ensure_ascii=False)
    try:
        # 2026-12-13（债 act-local-motor-entry-no-gate）：这一次动作的闸已经在上面对面过完了，
        # 把深度抬起来——内层公开函数（_click_btn / human_move / human_key / human_type）看到
        # 深度 >0 就不再判第二遍。这不是第二套闸，是同一条 guard_common 的重入保护。
        if action in MOVING:
            _GATE_DEPTH[0] += 1
        if action == "probe":
            # 2026-12-13（债 act-probe-fake-gate-green）：rc 不再恒 0，随闸的实测值走（0 放行 / 3 拦）
            _p = probe()
            # 2026-12-14 债 act-receipt-missing-layer-contract-state：probe 也过同一个构造点，
            # 回执要能说出 layer/contract/state；state 显式给 _p 的（没有就是 null＝不适用）。
            _ex = {k: v for k, v in _p.items()
                   if k not in ("ok", "state", "ms", "action", "verb", "layer", "contract")}
            _r = 回执.build(action, "action", bool(_p.get("ok")),
                            ms=int((_now() - t0) * 1000), state=_p.get("state"), **_ex)
            return int(_p.get("rc", 0)), json.dumps(_r, ensure_ascii=False)
        if action == "click":
            out = _click_btn(int(g("-X", "0")), int(g("-Y", "0")), g("-Button", "left"), int(g("-Count", "1")))
        elif action == "move":
            out = human_move(int(g("-X", "0")), int(g("-Y", "0")), 200)
        elif action == "hover":
            out = human_move(int(g("-X", "0")), int(g("-Y", "0")), 260)
            time.sleep(0.7)
        elif action == "drag":
            out = human_drag(int(g("-X", "0")), int(g("-Y", "0")), int(g("-X2", "0")), int(g("-Y2", "0")),
                             int(g("-Ms", "450")))
        elif action == "scroll":
            out = human_scroll(g("-Direction", "down"), int(g("-Amount", "3")))
        elif action == "key":
            out = human_key(g("-Keys", ""))
        elif action == "type":
            out = human_type(g("-Text", ""), int(g("-VerifyHwnd", "0") or 0))
        else:
            return 2, json.dumps(回执.build(action, "action", False,
                                            why="未知动作：%s" % action), ensure_ascii=False)
        _mark()
        out.update(回执.build(action, "action", True, ms=int((_now() - t0) * 1000),
                              motor="local", action=action))
        return 0, json.dumps(out, ensure_ascii=False)
    except StopInterrupt as e:
        # 加固②：注入前最后一刻踩了刹车 → 结构化 stopped（上层不用去猜 rc 的含义）
        _log_i("STOPPED %s（%s）moved=%s injected=%d" % (action, e.why, e.moved, _ACT["injected"]))
        return 3, json.dumps(回执.build(action, "action", False, why=e.why, stopped=True,
                                        motor="local", moved=bool(e.moved),
                                        injected=_ACT["injected"],
                                        ms=int((_now() - t0) * 1000)), ensure_ascii=False)
    except Exception as e:
        return 1, json.dumps(回执.build(action, "action", False, why=str(e)[:200],
                                        motor="local",
                                        ms=int((_now() - t0) * 1000)), ensure_ascii=False)
    finally:
        if action in MOVING:
            _GATE_DEPTH[0] -= 1
            _lock_drop()


if __name__ == "__main__":
    rc, out = run_cli(sys.argv[1:])
    print(out)
    sys.exit(rc)
