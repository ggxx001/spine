# -*- coding: utf-8 -*-
"""脊髓实时操作 HUD（v6 取景器形态）+ 原「我在操作」光标气泡兜底。

节点 069e1114，spec v6 定稿（23:59，取代 v3/v4/v5 的配色与版式；v2 实时性、v3 让位、v5 单层继续有效）：
- **形态是取景器，不是面板**：靶标周围不画闭合矩形，只画四角 L 角标（臂 26 / 线宽 3，
  下层 7px 暗影、中层 4px 发光）。没有底板、卡片、标题栏、关闭按钮、四角方块、顶部进度条。
- **四状态语义色（只此四个）**：进行中青 / 通过绿 / 待你判黄 / 失败红；同一框同一时刻
  只有一个色，且颜色必配中文状态词（色盲可读）。暗影/发光/淡网格一律由 _mix() 混出来。
- **五个固定信息位**：左上 STEP、右上状态词+耗时、左中状态环、左下 `type · Edit(0)`、右下尺寸+刻度。
- **数据源**：先看 `<工作区>/运行/任务/<tid>/progress.jsonl`（真 runner 的 phase 行），
  再退 `<root>/<tid>/progress.jsonl`、`<root>/<tid>/steps.jsonl`（验收夹具 / 任务簿路径）。
  start 行在动作**派发前**落盘；没有 phase 的老数据按 end 处理，并标「非实时（缺 start 行）」。
- **让位镜像**：GetLastInputInfo 空闲 < 4s → 全隐（失败框除外）；≥4s 且任务在跑 → 300ms 内恢复。
- **不被压住**：每 1000ms SetWindowPos(HWND_TOPMOST)；每拍用 GW_HWNDPREV 看有没有被盖，
  被盖就补一次（5s 内最多 3 次）；补不动且前台是整屏窗 → 记 exclusive_fullscreen 后不再重试。
- 只用 tkinter + ctypes，不加依赖、不改 DPI/桌面设置；不改任务、不碰回执。
- 保留原语义：hud_on.txt / hud_on.<tid>.txt 每 150ms 写（存活自证）、hud_beat.txt 是
  「脊髓正在动手」信号源；没有任务时退化成原来的光标旁小气泡。

用法：
    python hud_cursor.py                       # 旧语义：光标气泡，HOLD 3600s
    python hud_cursor.py 600                   # 旧语义 + 自定存活秒数
    python hud_cursor.py --root <任务根> --task-id <id>   # 任务 HUD（脊髓统.py --hud 走这条）
    python hud_cursor.py --selftest            # 只打 12 项字段 JSON，不开窗
"""
import ctypes
import ctypes.wintypes as WT
import json
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
BEAT = os.path.join(HERE, "hud_beat.txt")
ALIVE = os.path.join(HERE, "hud_on.txt")
LISTEN = os.path.join(HERE, "hud_listen.txt")
PERM = os.path.join(HERE, "perm.json")
WATCHJSON = os.path.join(WS, "感知", "last.json")
RUNHUD = os.path.join(WS, "运行", "hud")
HUDLOG = os.path.join(RUNHUD, "hud.log")

# ── 透明键色（不是视觉色，只用来抠掉没画东西的像素）─────────────────────────
KEY = "#010203"
COLORKEY = 0x00030201

# v6 定稿：只允许四个状态色（青/绿/黄/红）+ 两档文字灰。
# 暗影、发光、淡网格一律用 _mix() 从这几个算出来，源码里不再出现别的十六进制
# ——验收 23 抓的就是源码的十六进制集合。
V_RUN = "#56E2FF"      # 进行中（仪器扫描色，不承载对错）
V_PASS = "#3FB950"     # 通过
V_WAIT = "#E3B341"     # 待你判
V_FAIL = "#F85149"     # 失败
V_MUTED = "#8B949E"    # 非实时（缺 start 行）/ 次要文字
V_TEXT = "#E6EDF3"     # 主要文字
_INK = "#000000"
_PAPER = "#FFFFFF"


def _mix(color, other, k):
    """把 color 往 other 混 k（0..1）。暗影/发光/淡网格都从这儿出，不新增色值。"""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(int(round(a[i] + (b[i] - a[i]) * k)) for i in range(3))


# v6.1（债 act-hud-null-as-green）：第三态「未验证」专用中性灰蓝。
# 由既有两色混出，源码十六进制集合不扩大（v6 那条「源码只准这几个色」的验收仍成立）。
# 既不偏绿（不是成功）也不偏红（不是失败），配虚线角标 + 虚线状态环 + 「?」标记。
V_UNK = _mix(V_MUTED, V_RUN, 0.35)


# 兼容旧名（老验收/日志还引用）：全部指向 v6 的语义色
BG = V_TEXT
LINE = V_MUTED
LINE2 = V_MUTED
TEXT1 = V_TEXT
TEXT2 = V_MUTED
TEXT3 = V_MUTED
ACCENT = V_RUN
ACCENT2 = V_PASS
OK = V_PASS
BAD = V_FAIL
CAND = V_MUTED
WHITE = _PAPER
TOKENS = {"run": V_RUN, "pass": V_PASS, "wait": V_WAIT, "fail": V_FAIL,
          "unknown": V_UNK, "muted": V_MUTED, "text": V_TEXT}
def _dpi_aware():
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per_monitor_v2"
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return "per_monitor"
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "unaware"


DPI_MODE = _dpi_aware()
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

SCALE = 1.0
try:
    _d = int(user32.GetDpiForSystem() or 0)
    if _d >= 96:
        SCALE = _d / 96.0
except Exception:
    pass

# v4 字号只准 9 / 9.5 / 10.5 / 11.5 / 13（逻辑值）。Tk 的 -size 只吃整数，落到像素时
# 乘当前 DPI 标度再四舍五入：9→14、9.5→14、10.5→16、11.5→17、13→20（150% 屏）。
SIZES = (10, 12, 15, 34)   # v6：STEP 10 / 文案 12 / 控件名 15 / 步序号 34
FAMILY = "Consolas"

STATES = [
    ("op", "我在操作", (88, 214, 141)),
    ("watch", "大鱼在看", (100, 180, 255)),
    ("listen", "声音在线", (110, 225, 215)),
    ("both", "屏幕与声音在线", (90, 205, 190)),
]
OP_LINGER = 5.0

# ── 参数（保持旧用法：位置参数一个浮点 = HOLD 秒） ────────────────────────────
ARGS = list(sys.argv[1:])


def _flag(name):
    try:
        return ARGS[ARGS.index(name) + 1]
    except Exception:
        return ""


ROOT = _flag("--root") or os.path.join(WS, "工具", "界面反射", "任务")
TID = _flag("--task-id") or ""
HOLD = 3600.0
for _k, _a in enumerate(ARGS):
    if not _a.startswith("--"):
        if _k and ARGS[_k - 1] in ("--root", "--task-id"):
            continue                         # 那是参数值，不是 HOLD
        try:
            HOLD = float(_a)
        except ValueError:
            pass

# 2026-11-29 她要求关掉光标旁那条绿提示（hud_off 开关）。任务模式不受它影响：
# 任务 HUD 是 2026-12-10 她点名要的，且这个进程点击穿透、不抢焦点。
if os.path.exists(os.path.join(HERE, "hud_off")) and not TID and "--selftest" not in ARGS:
    sys.exit(0)


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", WT.UINT), ("dwTime", WT.DWORD)]


SW = user32.GetSystemMetrics(0)
SH = user32.GetSystemMetrics(1)


def cursor():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def fresh(path, limit):
    try:
        return time.time() - os.path.getmtime(path) < limit
    except Exception:
        return False


def allow_on():
    try:
        with open(PERM, encoding="utf-8") as f:
            return bool(json.load(f).get("allow", True))
    except Exception:
        return True


def idle_sec():
    """全局最后输入时刻（与脊髓让位闸同一套 GetLastInputInfo，阈值 4s）。"""
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 99.0
    try:
        now = kernel32.GetTickCount64()
    except Exception:
        now = kernel32.GetTickCount()
    return max(0.0, (now - lii.dwTime) / 1000.0)


def esc_down():
    return bool(user32.GetAsyncKeyState(0x1B) & 0x8000)


_LOG_F = None
_LOGGED_ONCE = set()


def log_once(key, line):
    """同一件事只记一次（spec 19：未知 why 只在日志报一次，不刷屏）。"""
    if key in _LOGGED_ONCE:
        return
    _LOGGED_ONCE.add(key)
    log(line)


# spec 19：why 只能是这几个枚举；未知值渲染成 `why:? ` 并在日志报一次
# why 的合法枚举（spec 「YOLO 信息规范」+ v5 贴边样例里出现的 uia:edit）：
# 认不出的不许自己编，一律 why:? —— 枚举外的东西只写日志一次。
WHY_ENUM = ("uia:cls", "uia:name", "uia:edit", "vision:icon", "vision:ocr", "coord")


def why_text(w, tag=""):
    w = str(w or "").strip()
    for e in WHY_ENUM:
        if w == e or w.startswith(e):
            return w
    log_once("why:%s" % w[:24], "why_unknown %r at %s" % (w, tag))
    return ("why:? %s" % w[:24]) if w else "why:?"


def log(line):
    global _LOG_F
    try:
        if _LOG_F is None:
            os.makedirs(RUNHUD, exist_ok=True)
            _LOG_F = open(HUDLOG, "a", encoding="utf-8")
        _LOG_F.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), line))
        _LOG_F.flush()
    except Exception:
        pass


def _fs(sz):
    """token 字号 → Tk 像素字号（负数＝像素）。"""
    return -max(8, int(round(float(sz) * SCALE)))


def _dash(v, unit="—"):
    """缺值一律写 —（spec 17/24：不许留空、不许编数）。"""
    if v is None or v == "" or v == 0 and unit == "":
        return unit
    return str(v)


# 控件的「可读名」：spec v6 的信息位写 `type · Edit(0)`，所以要把 win32 类名折成控件名。
INST = {
    "richeditd2dpt": "Edit(0)", "richedit50w": "Edit(0)", "edit": "Edit(0)",
    "synthedit": "Edit(0)", "chrome_renderwidgethosthwnd": "Edit(0)",
    "button": "Button(0)", "static": "Text(0)", "toolbarwindow32": "Toolbar(0)",
    "syslistview32": "List(0)", "systreeview32": "Tree(0)", "listbox": "List(0)",
    "combobox": "Combo(0)", "msctls_trackbar32": "Slider(0)",
    "notepad": "Window(0)", "记事本": "Window(0)",
}


def inst_name(target):
    """类名 → 控件名；认不出就原样给类名（不编造控件类型）。"""
    t = target or {}
    cls = str(t.get("cls") or "")
    nm = str(t.get("name") or "")
    for k in (cls, nm):
        if k and k.lower() in INST:
            return INST[k.lower()]
    return cls or nm or "—"


def label_lines(verb, target, idx, ms, gate_ms, coord=None, size=None, scale=None,
                idle=None, total=None, step=None, task=None, state=None):
    """把「框上要贴的信息」拼成纯字符串（--selftest 与真渲染共用同一份）。

    v6 五个固定信息位：
      step   左上外沿：STEP 10px + 步序号 34px + /总步数 12px
      right1 右上外沿：状态词（中文，12px）
      right2 右上外沿第二行：耗时 / 失败原因（12px 等宽）
      ring   左中外沿：状态环的颜色（由调用方按状态给）
      ctl    左下外沿：`type · Edit(0)`（15px 等宽）
      size   右下外沿：`228 × 300` + 6 等分刻度基线
      twelve 12 项字段（spec 24：逐项非空，缺写 —）
    """
    t = target or {}
    verb = str(verb or "") or "—"
    name = inst_name(t)
    why = why_text(t.get("why"), "label") or "—"
    hwnd = _dash(t.get("hwnd"))
    idx_s = _dash(idx, "—")

    ms_s = ("%d ms" % int(ms)) if ms not in (None, "") else "—"
    try:
        ii = int(idx) + 1
    except (TypeError, ValueError):
        ii = 0
    try:
        nn = int(total or 0)
    except (TypeError, ValueError):
        nn = 0
    num = ("%02d" % ii) if ii else "—"
    tot = ("/%02d" % nn) if nn else "/—"

    r = t.get("rect") or []
    if len(r) >= 4:
        w, h = int(r[2]), int(r[3])
        x1, y1 = int(r[0]), int(r[1])
        x2, y2 = x1 + w, y1 + h
        size_s = "%d × %d" % (w, h)
        coord_s = "%d,%d → %d,%d" % (x1, y1, x2, y2) if coord is None else str(coord)
    else:
        size_s = "—"
        coord_s = _dash(coord)
    sc = _dash(scale, "100%")

    ctl = "%s · %s" % (verb, name)
    word = str(state or "通过")
    gate_s = ("闸门 %dms" % int(gate_ms)) if gate_ms not in (None, "") else "闸门 —"
    idle_s = ("空闲 %.1fs" % float(idle)) if idle not in (None, "") else "空闲 —"

    twelve = [("step", "STEP %s%s" % (num, tot)),
              ("task", _dash(task or TID)),
              ("verb", verb), ("target", name), ("why", why), ("hwnd", hwnd),
              ("ms", _dash(("%d" % int(ms)) if ms not in (None, "") else None)),
              ("gate", _dash(("%d" % int(gate_ms)) if gate_ms not in (None, "") else None)),
              ("idle", _dash(("%.1f" % float(idle)) if idle not in (None, "") else None)),
              ("coord", coord_s), ("size", size_s), ("scale", sc)]
    return {"step": {"i": num, "total": tot}, "state": word,
            "right1": word, "right2": ms_s, "ctl": ctl, "size": size_s,
            "side": "● %s / %s · %s" % (word, gate_s, idle_s),
            "left": "%s · %s · %s · hwnd %s" % (verb, name, why, hwnd),
            "right": ms_s, "bottom": size_s, "br": "%s · %s" % (coord_s, sc),
            "twelve": twelve, "why": why}

def receipt_tri(o):
    """回执三态：True=通过 / False=失败 / None=未验证（没查到底）。

    债 act-hud-null-as-green：老写法 `o.get("ok") is not False` 把 ok:null 当成成功，
    屏幕上就是绿框——绿框是给人看的判据，null 必须与 true 可区分。这里把「null / 缺字段 /
    明说 unknown」一律归成 None，绝不静默变成 True 或 False。

    判序固定：① 失败证据（含 ok is False）优先；② 明说未查到底 → None；
    ③ 才轮到成功证据（ok is True / state is True / 成功词）；④ 都没有 → None，不猜成功。
    """
    if not isinstance(o, dict):
        return None
    status = str(o.get("status") or "").strip().lower()
    outcome = str(o.get("outcome") or "").strip().lower()
    state = o.get("state")
    state_s = ("" if state is None else str(state).strip().lower())
    # ① 失败证据优先：失败不许被「缺 ok」冲成未验证
    if (o.get("ok") is False or state is False
            or status in ("failed", "cancelled", "blocked")
            or outcome in ("failed", "cancelled", "blocked")
            or state_s in ("failed", "refused", "error")
            or bool(o.get("failure_class"))):
        return False
    # ② 明说「没查到底」→ 未验证
    if (state_s in ("unknown", "unverified")
            or str(o.get("assertion") or "").strip().lower() == "unknown"
            or outcome in ("unknown", "unverified")):
        return None
    # ③ 成功证据
    if o.get("ok") is True or state is True:
        return True
    if "ok" in o:                    # ok 存在但不是布尔（null 等）→ 未验证
        return None
    if status in ("ok", "done", "success", "passed") or outcome in ("ok", "done", "success", "passed"):
        return True
    return None                      # 什么都没交代 → 未验证（不猜成功）


class HUD(object):
    ARM = 26          # v6 角标臂长（逻辑像素）
    CORE = 3          # v6 角标线宽
    SHADOW = 7        # v6 暗影线宽（alpha150 用混色近似）
    GLOW = 4          # v6 发光线宽
    EDGE = 4          # 旧贴边距离（v6 已不用，保留常量给老验收读）
    TICK = 18

    def __init__(self, root):
        self.root = root
        self.end = time.time() + HOLD
        self.off = 0
        self.buf = b""
        self.src = ""
        self.total = 0
        self.n_rows = 0
        self.n_phase = 0
        self.legacy_source = False
        self.cur = None
        self.done = None
        self.fail = None
        self.mute = False
        self.dump = os.environ.get("HUD_DUMP")     # 验收 30：画布图元导出路径
        self.dirty = True
        self.yielded = False
        self.last_alive = 0.0
        self.last_lift = 0.0
        self.last_allow = 0.0
        self.allowed = True
        self.hid = True
        self.esc_prev = False
        self.spans = []          # 自己动作的时间窗 [[t0, t1|None]]
        self.kept = 0
        self.reassert = []       # 最近 5s 内补 topmost 的时刻
        self.exclusive = False
        self.exclusive_at = 0.0
        self._last_style = 0.0
        self._dbg = False
        self.logged = {"cand": set(), "frame": {}, "legacy": 0}
        self.marker = os.path.join(RUNHUD, "hud.%s.pid" % TID) if TID else ""
        self.alive_tid = os.path.join(RUNHUD, "hud_on.%s.txt" % TID) if TID else ""
        self.srcs = []
        if TID:
            for p in (os.path.join(WS, "运行", "任务", TID, "progress.jsonl"),
                      os.path.join(ROOT, TID, "progress.jsonl"),
                      os.path.join(ROOT, TID, "steps.jsonl")):
                if p not in self.srcs:
                    self.srcs.append(p)
        self.task_json = os.path.join(WS, "运行", "任务", TID, "task.json") if TID else ""

        # 单层：本进程只有这一个窗（root 自己就是 HUD，不再开第二层）
        self.win = root
        self.win.overrideredirect(True)
        self.win.geometry("%dx%d+0+0" % (SW, SH))
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=SW, height=SH, bg=KEY,
                            highlightthickness=0, bd=0)
        self.cv.pack()
        self.hwnd = user32.GetParent(self.cv.winfo_id())
        ex = user32.GetWindowLongW(self.hwnd, -20)
        # LAYERED | TRANSPARENT(点击穿透) | NOACTIVATE(不抢焦点) | TOOLWINDOW(不进任务栏)
        user32.SetWindowLongW(self.hwnd, -20, ex | 0x00080000 | 0x00000020 |
                              0x08000000 | 0x00000080)
        user32.SetLayeredWindowAttributes(self.hwnd, COLORKEY, 0, 1)

        self.F10 = tkfont.Font(family=FAMILY, size=_fs(SIZES[0]))
        self.F12 = tkfont.Font(family=FAMILY, size=_fs(SIZES[1]))
        self.F15 = tkfont.Font(family=FAMILY, size=_fs(SIZES[2]))
        self.F34 = tkfont.Font(family=FAMILY, size=_fs(SIZES[3]))
        # 旧名保留成别名（bubble/candidates 等仍在用），字号仍只落这四档
        self.F9 = self.F95 = self.F105 = self.F115 = self.F12
        self.F13 = self.F15
        self.BOLD = self.F34
        log("hud start pid=%d task=%r root=%r dpi=%s scale=%.2f" %
            (os.getpid(), TID, ROOT, DPI_MODE, SCALE))
        self.win.withdraw()
        if self.marker:
            try:
                os.makedirs(RUNHUD, exist_ok=True)
                with open(self.marker, "w", encoding="utf-8") as f:
                    f.write(str(os.getpid()))
            except Exception:
                pass

    # ── 数据：只看一个最新被写的源文件，增量读 ──────────────────────────────
    def poll(self):
        if not self.srcs:
            return
        if _EV is not None:
            self._poll_via_reader()
            return
        best, best_m = "", -1.0
        for p in self.srcs:
            try:
                m = os.path.getmtime(p)
            except OSError:
                continue
            if m > best_m:
                best, best_m = p, m
        if not best:
            return
        if best != self.src:
            self.src = best
            self.off, self.buf = 0, b""
            log("source %s" % best)
        try:
            st = os.stat(self.src)
        except OSError:
            return
        if st.st_size < self.off:            # 被截断/换任务
            self.off, self.buf = 0, b""
        if st.st_size == self.off:
            return
        try:
            with open(self.src, "rb") as f:
                f.seek(self.off)
                chunk = f.read()
                self.off = f.tell()
        except OSError:
            return
        self.buf += chunk
        log("poll read %d bytes off=%d" % (len(chunk), self.off))
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            s = raw.decode("utf-8", "replace").strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            try:
                self.feed(obj)
            except Exception as e:
                log("feed_error %r" % (e,))

    def _poll_via_reader(self):
        """读那半边交给 事件读.read_new（切整行 + json + 跳坏行），这里只管选源与喂 UI。

        2026-12-14（债 observability-hud-reimplements-event-schema）：原来 open/seek/切行/解析
        全在本文件里另写一遍，事件字段一改 HUD 就静默不画且没人报警。选源（哪个文件正在被写）
        与截断后的 UI 复位仍归这里——那是 HUD 自己的状态机。
        """
        best, best_m = "", -1.0
        for p in self.srcs:
            try:
                m = os.path.getmtime(p)
            except OSError:
                continue
            if m > best_m:
                best, best_m = p, m
        if not best:
            return
        if best != self.src:
            self.src = best
            self.off, self.buf = 0, b""
            log("source %s" % best)
        objs, new_off, why = _EV.read_new(self.src, self.off)
        if why == "shrank":
            self.off, self.buf = 0, b""
            log("poll shrank %s" % os.path.basename(self.src))
            return
        if why in ("nosize", "noopen"):
            return
        if not objs and new_off == self.off:
            return
        self.off = new_off
        log("poll read %d objs off=%d" % (len(objs), self.off))
        for obj in objs:
            try:
                self.feed(obj)
            except Exception as e:
                log("feed_error %r" % (e,))

    def _step_total(self):
        """步总数：task.json 里 steps 的条数（progress.jsonl 不带 total）。"""
        if self.total:
            return self.total
        if self.task_json:
            try:
                with open(self.task_json, encoding="utf-8") as f:
                    self.total = len((json.load(f) or {}).get("steps") or []) or self.total
            except Exception:
                pass
        return self.total

    def feed(self, o):
        ph = o.get("phase")
        i = int(o.get("i") or o.get("seq") or 0)
        self.n_rows += 1
        if ph:
            self.n_phase += 1
        elif self.n_rows >= 2 and not self.n_phase and not self.legacy_source:
            # spec 12 / v3：整份没有 phase → 不许假装实时
            self.legacy_source = True
            self.dirty = True
            log("legacy_source rows=%d file=%s" % (self.n_rows, os.path.basename(self.src)))
        if not ph:
            self.logged["legacy"] += 1
            log("legacy line seq=%s i=%s" % (o.get("seq"), i))
            ph = "end"
        verb = str(o.get("verb") or "")
        tg = o.get("target") or {}
        rect = tg.get("rect") if isinstance(tg, dict) else None
        if o.get("total"):
            self.total = int(o.get("total") or 0)
        ts = o.get("ts")
        at = float(o.get("at") or 0) or (float(ts) / 1000.0 if ts else time.time())
        st = str(tg.get("state") or "") if isinstance(tg, dict) else ""
        head = {"rect": list(rect) if rect else None, "hwnd": tg.get("hwnd"),
                "cls": str(tg.get("cls") or ""), "why": str(tg.get("why") or ""),
                "name": str(tg.get("name") or ""), "state": st}
        if ph == "start":
            self.mute = False
            self.spans.append([at, None])
            del self.spans[:-6]
            if self.fail and self.fail.get("i") != i:
                self.fail = None              # 进入下一步 → 上一步红框消失
            self.cur = {"i": i, "verb": verb, "at": at,
                        "gate": str(o.get("gate") or ""),
                        "gate_ms": o.get("gate_ms"),
                        "attempt": int(o.get("attempt") or 1),
                        "retry": bool(o.get("retry")),
                        "target": head,
                        "candidates": list(o.get("candidates") or o.get("cands") or [])[:8],
                        "args": str(o.get("args") or "")}
            self.done = None
            self.dirty = True
        elif ph == "end":
            ms = o.get("ms")
            gate_ms = o.get("gate_ms") or (self.cur or {}).get("gate_ms")
            status = str(o.get("status") or "")
            tri = receipt_tri(o)             # True=通过 / False=失败 / None=未验证
            tgt = (self.cur or {}).get("target") or head
            verb2 = verb or ((self.cur or {}).get("verb") or "")
            # v6 §三：需要她判的仍是黄「待你判」；ok:null 不再借道这里，见 receipt_tri。
            need = (bool(o.get("need_user"))
                    or str(o.get("outcome") or "") in ("need_user",)
                    or str(status).lower() == "need_user")
            if tri is False:
                fc = str(o.get("failure_class") or o.get("cls") or o.get("reason")
                         or o.get("why") or "failed")
                self.fail = {"i": i, "verb": verb2, "fc": fc[:40], "t": time.time(),
                             "rect": tgt.get("rect"), "target": tgt}
            else:
                self.done = {"i": i, "verb": verb2, "ms": ms, "gate_ms": gate_ms,
                             "t": time.time(), "rect": tgt.get("rect"), "target": tgt,
                             "need": need, "tri": tri}
                if self.fail and self.fail.get("i") == i:
                    self.fail = None          # 重试成功 → 红框消失，接绿框/灰蓝框
            self.cur = None
            self.dirty = True
            for sp in reversed(self.spans):
                if sp[1] is None:
                    sp[1] = time.time()
                    break

    # ── 让位 + 存活 + 定时 ──────────────────────────────────────────────────
    def mine_input(self, input_at):
        """最后那次输入是不是脊髓自己打的？

        2026-12-14 债 act-hud-own-yield-mirror：先问全局输入归属（运行/user_input.json，
        与 闸门.py 同一份真源），不再只靠自己的时间窗——两套判据不同步时，HUD 会在闸门认为
        「她在动」的时候把她的输入算成自己的。
          归属新鲜且 source=hook：她已空闲 idle 秒；若 idle+0.05 < now-input_at，说明
          input_at 之后她动过 → 那次输入是她的，不算我的；否则仍在动作窗内才算我的。
        读不到归属（文件缺失/过期/钩子没装）才退回老时间窗（GetLastInputInfo 分不出人或程序）。
        """
        now = time.time()
        in_win = False
        for a, b in self.spans[-6:]:
            if a - 0.25 <= input_at <= (b if b else now) + 0.45:
                in_win = True
                break
        if not in_win:
            return False
        idle = self._human_idle()
        if idle is not None:
            return idle + 0.05 >= (now - input_at)
        try:
            if input_at <= os.path.getmtime(BEAT) + 0.45:
                return True
        except Exception:
            pass
        return True

    def _human_idle(self):
        """她本人已空闲秒数：读 运行/user_input.json（输入归属.py 写，闸门 同源）。

        返回 None＝读不到事实（文件缺失/过期>1.5s/source≠hook），调用方必须退回老口径，
        不许把 None 当「她很空闲」。
        """
        try:
            p = os.environ.get("SPINE_UIFILE") or r"D:\嘎嘎大鱼\运行\user_input.json"
            if time.time() - os.path.getmtime(p) > 1.5:
                return None
            j = json.load(open(p, encoding="utf-8"))
            if j.get("source") != "hook":
                return None
            v = j.get("human_idle_ms")
            return None if v is None else max(0.0, float(v) / 1000.0)
        except Exception:
            return None

    def tick(self):
        """100ms 一拍：渲染出错也只记一条日志，绝不把定时器打断（打断＝HUD 冻死）。"""
        try:
            self._tick()
        except Exception as e:
            try:
                import traceback
                log("tick_error %r %s" % (e, traceback.format_exc().replace("\n", " | ")[:700]))
            except Exception:
                pass
        try:
            self.root.after(100, self.tick)
        except Exception:
            pass

    def _fg_fullscreen(self):
        h = user32.GetForegroundWindow()
        if not h or h == self.hwnd:
            return False
        r = RECT()
        if not user32.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)):
            return False
        return (r.left <= 0 and r.top <= 0 and r.right >= SW and r.bottom >= SH)

    def _keep_top(self, now):
        """每 1000ms 补一次 HWND_TOPMOST；每拍查有没有被后设 topmost 的窗盖住。"""
        if self.hid:
            return
        if now - self.last_lift >= 1.0:
            self.last_lift = now
            try:
                user32.SetWindowPos(ctypes.c_void_p(self.hwnd), ctypes.c_void_p(-1),
                                    0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010 | 0x0004)
            except Exception:
                pass
        # GW_HWNDPREV(3)：Z 序里压在我上面的那一个
        above = user32.GetWindow(ctypes.c_void_p(self.hwnd), 3)
        covered = bool(above) and bool(user32.IsWindowVisible(ctypes.c_void_p(above)))
        if not covered:
            self.exclusive = False
            return
        recent = [t for t in self.reassert if now - t < 5.0]
        self.reassert = recent
        if len(recent) >= 3:
            if self._fg_fullscreen():
                if not self.exclusive:
                    self.exclusive = True
                    self.exclusive_at = now
                    log("exclusive_fullscreen fg=%s t=%.3f" % (above, now))
            return
        self.reassert.append(now)
        try:
            user32.SetWindowPos(ctypes.c_void_p(self.hwnd), ctypes.c_void_p(-1),
                                0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010 | 0x0004)
            log("topmost reassert above=%s n=%d t=%.3f" % (above, len(self.reassert), now))
        except Exception:
            pass

    def _style_watch(self):
        """每秒看一眼扩展样式有没有被 Tk 抹掉（原先每拍 16 次 GetWindowLongW，
        20 拍/秒 ＝ 320 次/秒，空转 CPU 就是这么烧掉的）。"""
        now = time.time()
        if now - self._last_style < 1.0:
            return
        self._last_style = now
        if self.hid:
            return
        self._clickthrough()

    def _tick(self):
        now = time.time()
        if now > self.end:
            try:
                log("hud gone pid=%d (hold 到期)" % os.getpid())
                if self.marker and os.path.exists(self.marker):
                    os.remove(self.marker)
            except Exception:
                pass
            try:
                self.win.destroy()
            except Exception:
                pass
            return
        if now - self.last_alive >= 0.15:
            try:
                if self.alive_tid:
                    with open(self.alive_tid, "w") as f:
                        f.write(str(now))
                    with open(ALIVE, "w") as f:      # 旧消费者读的是这一份
                        f.write(str(now))
                else:
                    with open(ALIVE, "w") as f:
                        f.write(str(now))
            except Exception:
                pass
            self.last_alive = now
        self._keep_top(now)
        if now - self.last_allow > 0.5:
            self.allowed = allow_on()
            self.last_allow = now
        self.poll()
        try:
            self._style_watch()
        except Exception:
            pass

        idle = idle_sec()
        mine = bool(TID) and self.mine_input(now - idle)
        blocked = (not self.allowed) or (bool(TID) and idle < 4.0 and not mine)
        if blocked != self.yielded:
            self.yielded = blocked
            self.dirty = True
            log("yield %s idle=%.2f mine=%s allowed=%s t=%.3f" % (
                "on" if blocked else "off", idle, mine, self.allowed, now))
        if self.done and now - self.done["t"] > 1.2:
            self.done = None
            self.dirty = True
        elif self.done and now - self.done["t"] > 0.9:
            self.dirty = True

        # Esc：全局读键（窗口是 NOACTIVATE + 穿透，收不到键盘事件）
        e = esc_down()
        if e and not self.esc_prev:
            if self.fail or self.cur or self.done:
                self.fail = self.cur = self.done = None
                self.mute = True
                self.dirty = True
                log("esc clear")
        self.esc_prev = e

        # 空闲早退：没有要画的东西、也没脏，就别走 render（空闲 CPU 的余量从这来）
        if not (self.dirty or self.cur or self.done or self.fail):
            if not TID:
                self.render()
            return
        self.render()

    # ── 画 ────────────────────────────────────────────────────────────────
    def show(self, want):
        if want == (not self.hid):
            return
        if want:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self.hid = False
            self._clickthrough()
            if self.dump:
                self._dump_items()
        else:
            self.win.withdraw()
            self.hid = True

    def _clickthrough(self):
        """每次显示后重贴一次扩展样式。

        Tk 在 deiconify 时会用它自己的样式表覆盖 SetWindowLongW：实测显示后的窗
        只剩 LAYERED|TOOLWINDOW|TOPMOST（0x80088），WS_EX_TRANSPARENT 掉了 —— 那
        时候 WindowFromPoint 会把整屏判成 'tk'，脊髓的守卫生效、坐标点击全被拒。
        """
        try:
            want = (0x00080000 | 0x00000020 | 0x08000000 | 0x00000080)
            chain = []
            h = user32.GetParent(self.cv.winfo_id())
            for _ in range(8):
                if not h or h in chain:
                    break
                chain.append(h)
                h = user32.GetParent(h)
            root_a = user32.GetAncestor(self.cv.winfo_id(), 2)
            if root_a and root_a not in chain:
                chain.append(root_a)
            if not self._dbg:
                self._dbg = True
                log("style dbg cv=%s chain=%s ex=%s" % (
                    self.cv.winfo_id(), [int(x) for x in chain],
                    [hex(user32.GetWindowLongW(x, -20) & 0xFFFFFFFF) for x in chain]))
            for hw in chain:
                ex = user32.GetWindowLongW(hw, -20)
                if (ex & want) != want:
                    user32.SetWindowLongW(hw, -20, ex | want)
                    user32.SetLayeredWindowAttributes(hw, COLORKEY, 0, 1)
                    user32.SetWindowPos(hw, 0, 0, 0, 0, 0,
                                        0x0002 | 0x0001 | 0x0010 | 0x0004 | 0x0020)
                    log("style fix hwnd=%s ex=%s -> %s" %
                        (hw, hex(ex & 0xFFFFFFFF),
                         hex(user32.GetWindowLongW(hw, -20) & 0xFFFFFFFF)))
        except Exception as e:
            log("style_error %s" % e)

    def render(self):
        if not self.dirty:
            return
        self.dirty = False
        cv = self.cv
        cv.delete("all")
        task = bool(TID)
        anything = bool(self.total or self.cur or self.done or self.fail)
        if not self.allowed or (task and not anything and not self.legacy_source):
            if self.allowed and not task:
                self.bubble()
            self.show(False)
            return
        if self.yielded:
            # 让位：只剩失败框（红），其余全收——她要动键鼠时屏幕上不能有东西挡着
            if self.fail and self.fail.get("rect"):
                self.draw_scene(self.fail, V_FAIL, failed=True)
                self.show(True)
            else:
                self.show(False)
            return
        if self.mute:
            self.show(False)
            return
        drew = False
        if self.cur:
            word, col = self.state_of(self.cur)
            self.draw_scene(self.cur, col)
            self.draw_candidates()
            drew = True
        else:
            if self.done:
                word, col = self.state_of(self.done)
                self.draw_scene(self.done, col)
                drew = True
            if self.fail:
                self.draw_scene(self.fail, V_FAIL, failed=True)
                drew = True
        if not task:
            self.bubble()
            drew = True
        self.show(bool(drew))
        self.log_frame()

    def _dump_items(self):
        """把画布上所有图元导成 json（验收 30 用：证明框内没有实心底板）。"""
        try:
            rows = []
            for it in self.cv.find_all():
                t = self.cv.type(it)
                row = {"t": t, "b": list(self.cv.bbox(it)),
                       "f": "" if t == "text" else self.cv.itemcget(it, "fill"),
                       "s": self.cv.itemcget(it, "stipple"),
                       "w": self.cv.itemcget(it, "width")}
                if t == "text":
                    row["txt"] = self.cv.itemcget(it, "text")
                    row["font"] = self.cv.itemcget(it, "font")     # 形如 "Cascadia Mono 12"
                    row["anchor"] = self.cv.itemcget(it, "anchor")
                rows.append(row)
            with open(self.dump, "w", encoding="utf-8") as f:
                f.write(json.dumps(rows, ensure_ascii=False))
        except Exception:
            pass

    def log_frame(self):
        i = (self.cur or self.fail or self.done or {}).get("i") or 0
        n_c = self.kept if self.cur else 0
        sig = (i, 1 if self.cur else 0, n_c, 1 if self.done else 0, 1 if self.fail else 0)
        if self.logged["frame"].get(i) == sig:
            return
        self.logged["frame"][i] = sig
        log("frame i=%s confirm=%d cand=%d done=%d fail=%d" % sig)

    def state_of(self, st, failed=False):
        """状态语义（spec v6 §三 + v6.1 三态）：同一框同一时刻只有一个颜色，且必配文字状态词。

        回执三态在 receipt_tri() 里定，这里只做「三态 → 状态词/颜色」一次映射：
        true=通过（绿）、false=失败（红）、null=未验证（中性灰蓝，样式见 style_of）。
        """
        if failed:
            return "失败", V_FAIL
        if self.legacy_source:
            return "非实时（缺 start 行）", V_MUTED
        if self.cur and (st or {}).get("i") == self.cur.get("i"):
            return "进行中", V_RUN
        if (st or {}).get("need"):
            return "待你判", V_WAIT
        # 缺 tri 的老形状一律按「未验证」算：没有证据就不许借绿灯（feed 每条 end 行都会写 tri）
        if (st or {}).get("tri") is None:
            return "未验证", V_UNK
        return "通过", V_PASS

    def style_of(self, st, failed=False):
        """(状态词, 颜色, 虚线样式, 词前缀) —— 数据到样式的唯一映射点。

        「未验证」不许与「通过」共用一个样式：虚线角标 + 虚线状态环 + 词前「?」，
        一眼能和绿框（实线）、红框（实线）分开。调用点只拿结果，不再各自打补丁。
        """
        word, col = self.state_of(st, failed=failed)
        if word == "未验证":
            return word, col, (6, 4), "? "
        return word, col, None, ""

    def _b(self, r):
        if not r or len(r) < 4:
            return None
        x, y, w, h = [int(v) for v in r[:4]]
        return x, y, x + w, y + h

    def _txt(self, x, y, s, font, color, anchor="w", angle=0):
        kw = {"text": s, "font": font, "fill": color, "anchor": anchor}
        if angle:
            kw["angle"] = angle
        return self.cv.create_text(x, y, **kw)

    def _corners(self, b, color, dash=None):
        """四角 L 角标（spec v6 §一）：臂 26、线宽 3；下层 7px 深影、中层 4px 发光、
        上层 3px 本色。三层都画在框边**外侧** 2px，框内一个像素都不碰（验收 30）。
        dash 非空时画虚线角标——「未验证」用这一层和实线的通过/失败分开。"""
        cv = self.cv
        arm = self.ARM
        o = 2
        x1, y1, x2, y2 = b[0] - o, b[1] - o, b[2] + o, b[3] + o
        segs = []
        for cx, cy, dx, dy in ((x1, y1, 1, 1), (x2, y1, -1, 1),
                               (x1, y2, 1, -1), (x2, y2, -1, -1)):
            segs.append((cx, cy, cx + dx * arm, cy))
            segs.append((cx, cy, cx, cy + dy * arm))
        layers = ((self.SHADOW, _mix(color, _INK, 0.62)),
                  (self.GLOW, _mix(color, _PAPER, 0.55)),
                  (self.CORE, color))
        kw = {"capstyle": "projecting"}
        if dash:
            kw["dash"] = dash
        for w, col in layers:
            for (ax, ay, bx, by) in segs:
                cv.create_line(ax, ay, bx, by, fill=col, width=w, **kw)

    def _net(self, b, color):
        """框内只允许这两样（spec v6 §二）：行距 6px 的极淡扫描网 + 顶部 90 行递减渐变。

        Tk 画不出 alpha（没有 ARGB 合成），stipple 又只有 12%/25%/50% 三档实心点，
        直接用本色点阵会在浅色页面上糊成一层可见的网点。所以这里把顔色往黑里压到
        「暗影」再撒稀疏点：视觉上是一层极淡的压暗，不是一层网。
        """
        cv = self.cv
        x1, y1, x2, y2 = b
        net = _mix(color, _INK, 0.86)
        y = y1 + 90 + 6
        while y < y2 - 1:
            cv.create_line(x1 + 1, y, x2 - 1, y, fill=net, width=1, stipple="gray12")
            y += 6
        top = min(y2 - 1, y1 + 90)
        grad = _mix(color, _INK, 0.80)
        for yy in range(int(y1 + 1), int(top), 3):      # 隔行撒点 = 垂直方向也降密度
            cv.create_line(x1 + 1, yy, x2 - 1, yy, fill=grad, width=1, stipple="gray12")

    def draw_scene(self, st, color, failed=False):
        """画一帧：四角角标 + 五个固定信息位（v6 §二）。框内像素除扫描网外不动。"""
        b = self._b((st or {}).get("target", {}).get("rect"))
        if not b:
            return
        x1, y1, x2, y2 = b
        cv = self.cv
        idle = idle_sec()
        ms = None
        if not failed and self.cur and self.cur.get("i") == (st or {}).get("i"):
            ms = (time.time() - float(self.cur.get("at") or time.time())) * 1000.0
        elif not failed and self.done and self.done.get("i") == (st or {}).get("i"):
            ms = self.done.get("ms")
        word, col, dash, mark = self.style_of(st, failed=failed)
        color = col if not self.legacy_source else V_MUTED   # 上色只认 style_of 的结果，
        #                                                      调用点传什么都改不了一次映射
        self._step_total()               # 总步数只从 task.json 拿，拿不到就显示 /—
        L = label_lines((st or {}).get("verb"), (st or {}).get("target") or {},
                        ((st or {}).get("i") or 0), ms,
                        (st or {}).get("gate_ms"),
                        scale=("%d%%" % int(round(100 * SCALE))),
                        idle=idle, total=self.total, task=TID, state=word)
        L["right1"] = mark + L["right1"]     # 未验证 → 「? 未验证」，和绿/红不只靠颜色分
        if failed:
            L["right1"], L["right2"] = "失败", str((st or {}).get("fc") or "—")[:28]
        elif self.legacy_source:
            L["right1"] = "非实时（缺 start 行）"

        self._corners(b, color if not self.legacy_source else V_MUTED,
                      dash=dash if not self.legacy_source else None)
        self._net(b, color if not self.legacy_source else V_MUTED)

        # ① 左上外沿 (0,−50)：STEP 10px + 序号 34px 粗等宽 + /总步数 12px
        bx, by = x1 - 1, y1 - 50
        self._txt(bx, by, "STEP", self.F10, V_MUTED, anchor="sw")
        ax = bx + self.F10.measure("STEP") + 6
        self._txt(ax, by, L["step"]["i"], self.F34, color, anchor="sw")
        ax += self.F34.measure(L["step"]["i"]) + 2
        self._txt(ax, by, L["step"]["total"], self.F12, V_MUTED, anchor="sw")

        # ② 右上外沿：状态词 / 第二行耗时或失败原因（右对齐框右沿）
        self._txt(x2 + 1, y1 - 22, L["right1"], self.F12, color, anchor="se")
        self._txt(x2 + 1, y1 - 4, L["right2"], self.F12, V_MUTED, anchor="se")

        # ③ 左中外沿：状态环（r=13/8 描边 + r=3 实心），圆心距框左沿 −32、垂直居中
        #    未验证 → 两圈虚线、中心改成「?」：没有实心圆点，就不像「已确认」。
        cx, cy = x1 - 32, (y1 + y2) / 2.0
        rkw = {"dash": dash} if dash else {}
        cv.create_oval(cx - 13, cy - 13, cx + 13, cy + 13, outline=color, width=2, **rkw)
        cv.create_oval(cx - 8, cy - 8, cx + 8, cy + 8, outline=color, width=1.5, **rkw)
        if dash:
            cv.create_text(cx, cy, text="?", font=self.F12, fill=color, anchor="center")
        else:
            cv.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=color, outline="")

        # ④ 左下外沿 (0,+12)：`type · Edit(0)` 15px 等宽
        self._txt(x1 - 1, y2 + 12, L["ctl"], self.F15, V_TEXT, anchor="nw")

        # ⑤ 右下外沿：`228 × 300` 12px + 底下一条 1px 基线做 6 等分刻度（每 3 格加长）
        rx, ry = x2 + 1, y2 + 12
        self._txt(rx, ry, L["size"], self.F12, V_MUTED, anchor="ne")
        base = ry + 18
        left = rx - 96
        cv.create_line(left, base, rx, base, fill=_mix(color, _INK, 0.25), width=1)
        for k in range(7):
            tx = left + k * 16
            ln = 6 if k % 3 == 0 else 3
            cv.create_line(tx, base, tx, base + ln, fill=_mix(color, _INK, 0.25), width=1)

        if not failed:
            log("shown i=%s verb=%s state=%s at=%.3f shown=%.3f dt_ms=%.1f boxes=%d" %
                ((st or {}).get("i"), (st or {}).get("verb"), word,
                 float((st or {}).get("at") or 0), time.time(),
                 (time.time() - float((st or {}).get("at") or time.time())) * 1000.0,
                 1 + self.kept + (1 if self.done else 0)))

    def draw_candidates(self):
        st = self.cur
        cands = (st or {}).get("candidates") or []
        keep = []
        cbox = self._b((st or {}).get("target", {}).get("rect"))
        for c in cands:
            r = (c or {}).get("rect")
            if not r:
                continue
            b = self._b(r)
            if cbox and b:
                ix = max(0, min(b[2], cbox[2]) - max(b[0], cbox[0]))
                iy = max(0, min(b[3], cbox[3]) - max(b[1], cbox[1]))
                area = max(1, (b[2] - b[0]) * (b[3] - b[1]))
                if ix * iy / float(area) > 0.6:
                    continue                     # 重叠 >60% 不画，避免糊成一片
            keep.append(c)
            if len(keep) >= 3:
                break
        if len(cands) > 3 and st.get("i") not in self.logged["cand"]:
            self.logged["cand"].add(st.get("i"))
            log("candidate_suppressed i=%s n=%d kept=%d" % (st.get("i"), len(cands), len(keep)))
        self.kept = len(keep)
        for c in keep:
            b = self._b(c.get("rect"))
            if not b:
                continue
            self._corners(b, V_MUTED)
            why = why_text((c or {}).get("why"), "cand i=%s" % st.get("i")) or "—"
            self._txt(b[0] - 1, b[1] - 6, "候选 · 未命中 %s" % why,
                      self.F12, V_MUTED, anchor="sw")

    def bubble(self):
        """旧语义：光标旁 +22,+34 的小气泡（四态 + 开关优先）。无任务时的唯一形态。"""
        cv = self.cv
        try:
            with open(WATCHJSON, encoding="utf-8") as f:
                wj = json.load(f)
        except Exception:
            wj = {}
        now = time.time()
        try:
            watch = (now - os.path.getmtime(WATCHJSON) < 12) and not wj.get("screen_error")
        except Exception:
            watch = False
        ats = float(wj.get("audio_ts") or 0)
        listen = bool(wj.get("audio_ok")) and not wj.get("audio_error") and (now - ats) < 60
        if fresh(BEAT, OP_LINGER):
            tag, text, rgb = STATES[0]
        elif watch and listen:
            tag, text, rgb = STATES[3]
        elif watch:
            tag, text, rgb = STATES[1]
        elif listen:
            tag, text, rgb = STATES[2]
        else:
            return
        w = max(120, 62 + self.F12.measure(text))
        x, y = cursor()
        x = min(SW - w - 6, x + 22)
        y = min(SH - 40, y + 34)
        col = "#%02x%02x%02x" % rgb
        cv.create_line(x + 1, y, x + w - 1, y, fill=col, width=1.5)
        cv.create_line(x + 1, y + 32, x + w - 1, y + 32, fill=col, width=1.5)
        cv.create_oval(x + 12, y + 12, x + 20, y + 20, fill=col, outline="")
        cv.create_text(x + 26, y + 16, text=text, anchor="w", font=self.F12, fill=V_TEXT)

def selftest():
    """`--selftest`：不建窗、不碰屏幕，只把要贴到框上的信息按 spec 拼出来打 JSON。

    验收 17/19/24 用它断言「12 项齐全、缺字段写 —、why 只认枚举、无编造数值」——
    它和真渲染共用 label_lines，所以断言的就是屏幕上那份字。
    """
    cases = [
        ("click", {"hwnd": 66812, "cls": "Edit", "rect": [812, 431, 406, 215],
                   "why": "uia:name"}, 3, 940, 38),
        ("type", {"hwnd": 0, "cls": "", "rect": [10, 20, 30, 40], "why": "uia:edit"}, 4, None, None),
        ("key", {"hwnd": 5, "cls": "", "rect": None, "why": ""}, 5, 12, 3),
        ("wait", {"hwnd": 7, "rect": [0, 0, 10, 10], "why": "coord"}, 6, 5, 0),
        ("act", {"hwnd": 9, "cls": "Button", "rect": [0, 0, 20, 20],
                 "why": "vision:icon:0.62"}, 7, 77, 4),
    ]
    out = []
    for verb, tgt, idx, ms, g in cases:
        L = label_lines(verb, tgt, idx, ms, g, scale="150%", idle=6.4,
                        total=8, task="t20261012-2319")
        out.append({"verb": verb, "l1": L["left"], "l2": L["right"],
                    "badge": L["bottom"], "why": L["why"],
                    "side": L["side"], "step": L["step"],
                    "twelve": L["twelve"]})
    print(json.dumps({"ok": True, "selftest": "labels", "tokens": TOKENS, "rows": out},
                     ensure_ascii=False))
    return 0


def main():
    if "--selftest" in ARGS:
        return selftest()
    root = tk.Tk()
    root.withdraw()
    hud = HUD(root)
    root.after(60, hud.tick)
    root.mainloop()


if __name__ == "__main__":
    main()
