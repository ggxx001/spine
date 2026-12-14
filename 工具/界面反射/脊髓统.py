# 脊髓统.py —— 唯一的通用脊髓入口：大脑只调这几个动词，细节全在本地
# 动词: status | see | click | rclick | dbl | drag | hover | type | key | scroll | wait | observe | learn | icons | gate
# 动作模型（2026-11-23）：每个动词的 pre/motor/post/onFail/params 与弹窗策略 见 动作模型.json；
#   click/rclick/dbl/drag/scroll 共用 guard_common（前置：置前/让位闸/落点归属/弹窗覆盖/桌面），
#   四个新动词必须显式 --window（可写 @fg），全部支持 --dry（只回执、不动机器）。
# 用法举例:
#   python 脊髓统.py status
#   python 脊髓统.py see --kind input_box          # 认容器（检测器+几何）
#   python 脊髓统.py see --tpl X.png --click       # 认已知元素并点（过闸+验）
#   python 脊髓统.py click --x 100 --y 200
#   python 脊髓统.py type --text 你好 | key --keys ENTER | scroll --dir down --amount 3
#   python 脊髓统.py wait --stable | wait --seconds 2
#   python 脊髓统.py observe --seconds 5            # 变化 + 类型，不打扰
#   python 脊髓统.py learn --tag DSH --index 3 --name 名字  # 探针→挑→点→验→入库
#   python 脊髓统.py icons --want 20               # 只列可点图标
import os, sys, json, time, re, contextlib
# 2026-12-12（P18 fix-2 / 复审 C1-①）：进程级起点提到这里——`import time` 之后第一行。
# 原来它挂在 7943 行（回执收敛段），于是 `cmd_wall_ms` 漏掉了模块顶层的全部执行：常量表、动作模型
# 读盘、条件导入（本地鉴权/坐标/ctypes）都算她等的时间，却是判据的免检区。复审的口径探针证明：
# 把 2.8s 初始化写在 _PROC_T0 之前，F2 读数只有 54ms 而用户等了 3.079s。提到这里以后，
# cmd_wall_ms 覆盖模块顶层执行，只剩解释器自身启动在读数之外（那一段由测试侧整进程 dt 与
# 「启动税 0..600ms」断言兜住，见 测试_plan批量.py 的 F2/F2b）。
_PROC_T0 = time.time()
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
# 2026-12-13（core-lock-blocked-receipt-clones）：锁被占/我正忙 这一类回执的唯一构造器。
# 以前本文件有 7 处各拼 dict：code/owner/剩余/wait 字段名不一、rc 有 6 有 7，调用方没法用同一段代码
# 判断「该等还是该报错」。锁回执.py 只 import 标准库，是本目录的叶子模块，导入成本可忽略。
import 锁回执 as _锁
# 2026-12-13（core-json-scrape-clones）：「从混合文本里抓 JSON 回执」的唯一实现。
# 以前本目录 17 处各写一份（find/rfind、逆序整行、raw_decode 三派），失败时分别抛/给 None/
# 给 {}/给原文，同一个坏回执在不同动词里一个报错一个静默当空。回执解析.py 只 import 标准库。
import 回执解析 as _回执
import 把握  # 2026-12-13（locate-vision-layer-imports-upper P1）：判把握的唯一实现（叶子）


def _锁坐(verb=None):
    """「谁在等」——只进回执的 waiter，不参与任何判断。"""
    try:
        _n = _owner_name()
    except Exception:
        _n = ""
    try:
        _v = verb or (sys.argv[1] if len(sys.argv) > 1 else "")
    except Exception:
        _v = ""
    return "%s@%d/%s" % (_n or "?", os.getpid(), _v)


# 脊髓锁（动作.ps1 的 15s 自旋锁）没有 holder 可报：谁占着只有动作.ps1 自己知道。
# 但它最多持 15s，所以「等 15s 再试」是有意义的确定值 —— 比留空更像事实。
_脊髓锁东西 = "脊髓锁（另一个进程正在驱动）"
_脊髓锁主 = "另一个进程（pid 未知）"   # 脊髓锁只有一个 pid 锁文件，拿不到持锁者身份时对外就说这个，不许编
_脊髓锁等多久 = 15000
# 2026-12-08（节点 e4bdc0d8，判定4）：sense 是**每次冷启一次**的只读探活，调用方路径的 p95 全靠导入段。
# 它走裸 socket 客户端（_svc_get_raw）、只做一次 HTTP GET，不需要 urllib / subprocess / 坐标（DPI 换算）：
#   本地鉴权 → urllib.request → email/http.client/ssl  ≈45ms
#   subprocess ≈6ms ｜ 坐标 → ctypes.wintypes ≈11ms ｜ socket.selectors ≈4ms（改用 _socket）
# 所以只对 sense 收紧导入，其余动词一字不动（它们的 Request 仍靠 本地鉴权 的模块级补丁带 Bearer）。
_SENSE_ONLY = len(sys.argv) > 1 and sys.argv[1] == "sense"
if not _SENSE_ONLY:
    import subprocess
    try:
        import 本地鉴权  # noqa: F401  （给访问 :8811 的请求自动加 token，服务开 SPINE_AUTH=on 时必需）
    except Exception:
        pass
    try:
        import 坐标 as _XY  # 2026-12-06：DPI/多屏/换算的唯一入口（契约=屏幕物理像素）；导入失败不影响旧路径
    except Exception:
        _XY = None
else:
    _XY = None
# 2026-11-19：子进程 stdout 默认 GBK，宿主编解码是 UTF-8 → 中文会乱码；强制 UTF-8
for _s in (sys.stdout, sys.stderr):
    try: _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception: pass
HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000
import 弹窗判据  # noqa: E402  （弹窗判据的唯一口径：见 弹窗判据.py；sys.path 上面已插 HERE）
import 抓屏  # 2026-12-13（sense-screenshot-three-impls）：抓屏唯一实现（叶子模块）
import 画面差  # 2026-12-14 债 core-pixel-diff-clones：像素差判据只此一份
import 日志  # 2026-12-14（core-log-file-two-writers-no-rotation）：反射日志.txt 的唯一写入口（叶子模块，带轮转、认 SPINE_LOG_FILE）
import 动词参数 as _VP  # 2026-12-13（core-argv-side-parsers）：CLI 参数的唯一解析入口（叶子模块）

# ==== 脊髓控制台 v2（2026-11-22）：结构化轨迹 / 失败归类 / 模型开关 / 动作编排 ====
# 轨迹是**给界面看的**：每次动作落一条 JSONL，带每个阶段的耗时与结果；
# 动作进行中另写一份 trace-live.json，界面靠它实时点亮拓扑。失败时存一张全屏快照。
TRACE_DIR = os.path.join(BASE, "训练", "ui-detect")
TRACEF = os.path.join(TRACE_DIR, "trace.jsonl")
TRACELIVE = os.path.join(TRACE_DIR, "trace-live.json")
FAIL_DIR = os.path.join(TRACE_DIR, "fails")
# 2026-12-14（core-plan-test-writes-into-prod-plans-dir）：计划目录支持环境变量覆盖。
# 自测/回归的临时计划必须写到别处——否则进程被 timeout kill 时 finally 不执行，
# `_自测_plan批量_<pid>_<ts>_ok.json` 这类条目会留在她的真实计划列表里（plan list/计数都读这个目录）。
PLAN_DIR = os.environ.get("SPINE_PLAN_DIR") or os.path.join(HERE, "计划")
MODELFLAGS = os.path.join(HERE, "模型开关.json")
MODELS = {"omni_icon": r"E:\models\OmniParser-v2\icon_detect\model.pt",
          "ui_detect": os.environ.get("SPINE_MODEL_UI") or os.path.join(BASE, "训练", "ui-detect", "det", "runs", "ui3", "weights", "best.pt")}
_T = None

# ==== 事件流（2026-12-12，节点 ad584ae7）：一处写入函数，所有动词共用 ====
# 口径：写入只发生在 trace_begin / trace_end —— 那是 __main__ 里包住 main() 的唯一出口，
# 任何动词（含走 HTTP 服务、走子进程的）都必然经过，不靠各动词自己记得写。
# 写失败一律吞掉（_ev_emit 自己 try 过两遍）：事件流坏了不许连累动作。
# 谁写这一行：pid 就是本进程；测试强杀的就是它，所以写入必须真在这个进程里发生。
_Ev = None
_EV_DOWN = [False]   # 事件流导入/写入彻底失败后短路，避免每条动作都去撞同一面墙
_EV_OFF = [False]    # 本进程只做编排、真活在子进程里（plan run/step）→ 自己不写，免得 3 步变 8 行
_NO_EV = [False]
# 2026-12-13（fix-3 / lead m01064）：进程内 plan 的「这一步」允许写事件流（父层仍不写）。
_EV_BYPASS = [False]
# (hwnd, rect) —— 当前 plan 的目标窗；步自己没有目标时 _ev_start_target 兜底用它。
_PLAN_TARGET = [None]     # 父进程调 plan 时给子进程带的环境标记
_EV_GATE = [None]    # 本动词最近一次闸结论（只用来给 error 行补 target）


@contextlib.contextmanager
def _no_events():
    """作用域内「编排层不写事件」；出作用域必复位，异常路径也一样。

    2026-12-13（issue core-plan-path-events-never-emitted / P1）：
    以前 plan_cmd / ops_cmd 里直接 `_NO_EV[0] = True`，函数一返回就没人复位——标记留在
    进程里，同进程的下一条动词全被 `_ev()` 静音，事件流一行不写（反射服务是常驻进程，
    一次 plan 之后所有请求都算「下一条」）。改成 with 作用域：退出时恢复**进作用域前的
    值**，嵌套调用也不会把外层状态改掉。
    """
    prev = _NO_EV[0]
    _NO_EV[0] = True
    try:
        yield
    finally:
        _NO_EV[0] = prev


def _ev_mod():
    """延迟加载 事件流 模块；只加载一次，失败后短路。"""
    global _Ev
    if _Ev is not None:
        return _Ev
    if _EV_DOWN[0]:
        return None
    try:
        import 事件流 as _m
        _Ev = _m
        return _m
    except Exception:
        _EV_DOWN[0] = True
        return None


def _ev(argv0):
    """这个进程还该不该写事件流。

    plan 是编排不是动作：它把每一步交给动词自己跑（默认同进程，见 _run_verb_inproc；
    SPINE_PLAN_SUBPROC=1 时每步一个子进程），每一步都会写自己的一对 start/end。
    父进程再写，3 步就成 8 行——事件流里一条动作被记两遍。所以父进程不写。
    """
    try:
        # 2026-12-13（fix-3 / lead m01064）：_NO_EV 是给「编排层」关的，不是给每一步关的。
        # 进程内档每一步跟父进程是同一个解释器，父进程一句 _NO_EV[0]=True 就把
        # 每步的 start/end 一起掐了 —— 生产事件流里一次 plan 一条都没有，HUD 无从画框。
        # _EV_BYPASS 只在那一步的 trace_begin/trace_end 窗口里为真（见 _run_verb_inproc）。
        # _EV_OFF 是用户显式关（--no-ev 之类），它优先，不绕过。
        if _EV_OFF[0] or (_NO_EV[0] and not _EV_BYPASS[0]):
            return False
        if len(sys.argv) > 2 and str(argv0) == "plan" and str(sys.argv[2]).lower() in ("run", "step"):
            return False
        return True
    except Exception:
        return True


def _ev_emit(phase, name, at=None, state=None, ms=None, why="", trace=None, gate=None,
             target_hwnd=None, target_rect=None, **extra):
    """唯一出口的薄封装：失败两次就短路，绝不把异常抛给动作。

    2026-12-12（节点 4fb893ef）：多带两个纯追加字段 target_hwnd / target_rect。老调用点不传
    就是 null；写不进去也是 null，不影响动作。

    2026-12-13（节点 f8156242，换基座后重做）：**三级退级**，两种 emit 签名都能落目标——
      ① 老调用方多给的 kw（历史上某一版多一个 layer）走 `**extra` 原样透传，不拦不改名；
      ② 现主树签名（有 target_hwnd/target_rect）：带目标落盘；
      ③ 最老签名（连目标 kw 都没有）：只落基础字段。
    没有任何 `layer` 语义被复活：主树 2026-12-13 01:02 那次回滚删掉的东西不在这里恢复，
    这一版连 `layer` 这个字面量都不出现——extra 透传只是「别把调用方的东西吞掉」。
    """
    if not _ev(name):
        return None
    m = _ev_mod()
    if m is None:
        return None
    _kw = dict(at=at, state=state, ms=ms, why=why, trace=trace, gate=gate)
    _tk = dict(target_hwnd=target_hwnd, target_rect=target_rect)
    if extra:
        _tk.update(extra)          # 兼容外壳：不认得的 kw（如旧 layer）原样透传
    try:
        try:
            return m.emit(phase, name, **_tk, **_kw)
        except TypeError:
            # 事件流 模块还是老签名（没这两个 kw）→ 退回原样，不因为追加字段把一条动作弄丢
            return m.emit(phase, name, **_kw)
    except Exception:
        return None


def _ev_at(pt):
    """落点两套坐标（逻辑/物理各一份）。

    物理像素来自脊髓自己的落点契约；逻辑 = 物理 / 该点所在显示器的缩放（坐标.scale_at）。
    取不到坐标或取不到缩放就留 null —— 宁可空着，不拿物理冒充逻辑（那是编）。
    """
    if not pt:
        return None
    try:
        s = None
        if _XY is not None:
            try:
                s = float(_XY.scale_at(int(pt[0]), int(pt[1])))
            except Exception:
                s = None
        m = _ev_mod()
        if m is not None and hasattr(m, "at_of"):
            return m.at_of(pt, s)
    except Exception:
        pass
    try:
        return {"logical": None, "physical": [int(pt[0]), int(pt[1])]}
    except Exception:
        return None


def _ms_or_none(v):
    try:
        if v is None or isinstance(v, bool):
            return None
        n = int(round(float(v)))
        return n if n >= 0 else None
    except (TypeError, ValueError):
        return None


def _ev_note_gate(got, target, t0, ms=None):
    """记一笔闸结论（run_motor 在闸出结论的**唯一**处调）。

    refused：闸拒了、没派发；pass：闸放行了。耗时 = 从 run_motor 进门到闸出结论；
    两者都没有就留 null——不编。
    """
    try:
        _EV_GATE[0] = {"verdict": "refused" if got else "pass",
                       "target": str(target or "none"),
                       "ms": (_ms_or_none(ms) if ms is not None
                              else _ms_or_none((time.time() - t0) * 1000))}
    except Exception:
        pass


def _ev_state_of(data, rc):
    """回执三态 → 事件流 state：ok→true / no_effect→false / refused→"unknown"（不知道，不硬判成败）。"""
    st = None
    try:
        st = _receipt_state(data, rc)
    except Exception:
        st = None
    if st == "ok":
        return True
    if st == "refused":
        return "unknown"
    if st == "no_effect":
        return False
    try:
        if "ok" in (data or {}):
            return True if data.get("ok") is True else False
    except Exception:
        pass
    return True if rc == 0 else False



def _trace_id():
    return "t" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(int((time.time() % 1) * 1000)).zfill(3)


# 2026-12-12（节点 4fb893ef）：start 行带目标。
# 原来 start 只带 trace，HUD 得等 end 行回执里的 data.target 才知道该贴谁 —— 于是「看见动作」
# 被推后到「动作做完」，还逼着 HUD 写了一条「start 空就由 end 补齐」的降级路径。这里让目标在
# start 那一刻就落地：**只从参数推**（不看执行结果、不猜标题、不拿回执倒填）。
# 动词白名单：只给「会碰到某个真实窗口」的动词带目标；status/verbs/windows/lease/ledger 这类
# 没有目标，恒 null —— 「无目标就不许有 hwnd」是测试断言的一部分，别顺手放宽。
_EV_START_TARGET_VERBS = frozenset({
    "find", "act", "see", "elements", "menu", "menupath",
    "msg", "settext", "focus", "type", "key", "keyseq",
    "click", "rclick", "dbl", "drag", "hover", "scroll", "choose",
    # 2026-12-13（节点 f8156242，换基座后重做）：verify 是「断言某个窗里有没有某段文字」，
    # 它确实围着一个窗口，HUD 该框住它。首轮漏在白名单外，覆盖率 A 口径掉到 54.6% 就是这里。
    "verify",
})

# 2026-12-13（节点 f8156242）：明确「没有窗口语义」的动词 —— 恒 (None, None)。
# 为什么单列一张表：非白名单动词会走「计划目标窗兜底」（_PLAN_TARGET），那是给 verify/断言步
# 用的。要是 status/verbs/windows 这类命令也吃到兜底，账本里就会出现「读状态也框一个窗」的
# 假目标。判据 3 断言的就是这批动词不带目标，所以先于一切兜底拦掉。
_EV_NO_TARGET_VERBS = frozenset({
    "status", "verbs", "windows", "list-windows", "mem", "lease",
    "os", "ps", "ledger", "plan", "task", "sense", "lessons", "vitals",
    "selfcheck", "gate", "models", "record", "arc", "icons", "popups",
})


def _ev_root(hwnd):
    """hwnd → 它的顶层窗（GA_ROOT=2）。取不到就原样返回，不编。

    2026-12-12（修「框在客户区/外壳之间跳」）：--hwnd 可能是客户区子窗（UWP 的
    Windows.UI.Core.CoreWindow 就是），它的 rect 只是窗口里一块，一次动作内 start 按子窗建帧、
    end 按顶层收，屏上看到框换位置。HUD 要的是「这一整个窗口」，所以统一归到 GA_ROOT。
    """
    try:
        n = int(hwnd or 0)
    except (TypeError, ValueError):
        return 0
    if n <= 0:
        return 0
    try:
        import ctypes as _ct
        top = int(_ct.windll.user32.GetAncestor(_ct.c_void_p(n), 2) or 0)
        return top if top > 0 else n
    except Exception:
        return n


def _title_of_window(hwnd):
    """hwnd → 标题（账本/回执里给人看的那份）。取不到给空串。"""
    try:
        n = int(hwnd or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    try:
        return str(_wtitle(n) or "")
    except Exception:
        return ""


def _ev_pt_of_args():
    """坐标型动作的落点（命令行 --x/--y 的原值），取不到给 None。

    坐标系：脊髓的 CLI 几何一律是**屏幕物理像素**（`_check_point` 按虚拟屏物理矩形校验、
    `--rel` 折算也用物理客户区），`at.physical` 记的就是这两个数；账本里 `at.logical` 是
    同一对数字按 `坐标.scale_at` **折出来**的第二套编码（`_ev_at` 里是除，不是乘），
    别把它当成输入。
    """
    try:
        xs, ys = arg("--x", None), arg("--y", None)
        if xs is None or ys is None:
            return None
        return (int(str(xs).strip()), int(str(ys).strip()))
    except (TypeError, ValueError):
        return None


@contextlib.contextmanager
def _dpi_thread_pmv2():
    """临时把**当前线程**抬到 per-monitor v2，退出复位上一档。

    2026-12-14（债 core-dpi-three-sites）：`_ev_rect_of` 与 `_ev_start_target` 原来各写一遍
    `SetThreadDpiAwarenessContext(c_void_p(-4))` + 复位，抬档逻辑一模一样——收成这一处。
    -4 是 DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 的伪句柄；进程级档位归 `坐标.ensure_aware`，
      这里只动当前线程（跨线程无效），也只在「量/反查坐标」这种局部动作用。
    `old` 可能是 0 / 无效句柄，**不能**用 `if old` 判；只要调用返回过就复位。
    """
    u32 = None
    old = None
    try:
        import ctypes as _ct
        u32 = _ct.windll.user32
        old = u32.SetThreadDpiAwarenessContext(_ct.c_void_p(-4))
    except Exception:
        u32 = None
        old = None
    try:
        yield
    finally:
        if u32 is not None and old is not None:
            try:
                import ctypes as _ct2
                u32.SetThreadDpiAwarenessContext(_ct2.c_void_p(old))
            except Exception:
                pass


def _ev_rect_of(hwnd):
    """hwnd → 屏幕物理像素 [x, y, w, h]；取不到给 None。

    不做任何 scale 乘法：坐标只由壳层（GetWindowRect 的 DPI 档位）决定，绝不再乘 1.5 ——
    乘一次就是「框套偏」的本体。实际做法是**先把线程档位临时抬到 -4（PMv2）再量**：脊髓
    进程实测是不感知档（unaware），裸 GetWindowRect 会给虚拟化坐标（100,100,332,202），
    与 `windows` 报的物理 vis rect（150,150,498,303）差 1.5 倍。抬档后读到 150,150,648,453，
    宽高 498×303，与 windows 零差。量完无条件复位**上一档真实值**（包括 0/无效档）。
    """
    try:
        n = int(hwnd or 0)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None

    def _measure():
        box = None
        try:
            box = _win_rect(n)
        except Exception:
            box = None
        if not box or len(box) < 4:
            return None
        try:
            w = int(box[2]) - int(box[0])
            h = int(box[3]) - int(box[1])
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0:
            return None
        return [int(box[0]), int(box[1]), w, h]

    # 2026-12-13（修复审 m5 + 判据 1 实测）：**先**把线程档位抬到 PMv2 再量。
    # 脊髓进程不一定真的 DPI-aware（实测 `_awareness_name()` == "unaware"、同一进程里
    # GetWindowRect 给出 100,100,332,202，而 `windows` 动词给 150,150,498,303 = ×1.5），
    # 所以「先量、量不出才抬档」等于永远用虚拟化坐标落盘。抬档后同一窗口读到
    # 150,150,648,453（r,b）→ 宽高 498×303，与 windows 的 vis rect 零差。
    got = None
    try:
        with _dpi_thread_pmv2():
            got = _measure()
    except Exception:
        got = None
    if got:
        return got
    # 退路：抬档失败（老系统/被拦）时按当前档位量，至少给个数而不是 None。
    return _measure()


def _ev_start_target(verb):
    """(target_hwnd, target_rect) —— start 行要带的目标；推不出就给 (None, None)。

    推导顺序（全部来自 **命令行参数**，与执行结果无关）：
      0) 无窗口语义动词（status/verbs/windows/list-windows/mem/lease/os/ps…）→ 恒 (None, None)；
      1) --hwnd 直给（>0 才算），归一 GA_ROOT；
      2) 没带 --rel 的 --x/--y：window_at 反查那个点上是谁的顶层窗
         （WindowFromPoint → GA_ROOT；落在桌面/壁纸类窗口上不算目标）；
      3) --window 标题片段 → _hwnd_for_title；
      4) 只有键盘类动词（不带窗口也要打字）才退到前台窗。
    矩形一律是屏幕**物理**像素 [x, y, w, h]（与 坐标.py 的落点契约同一套，见 _ev_rect_of）。
    """
    try:
        v = str(verb or "").strip().lower()
        # 2026-12-13（节点 f8156242）：先拦「无窗口语义」动词，一条都不许带目标。
        if v in _EV_NO_TARGET_VERBS:
            return None, None
        # 2026-12-13（上一轮 fix-3 / lead m01064）：白名单外的步（verify/断言步）也要有框 ——
        # 用计划目标窗兜底，别在第一步就 return None。
        # 计划目标解析不出（_PLAN_TARGET 为空）时仍然老实给 (None, None)：宁可没框，不编目标。
        if v not in _EV_START_TARGET_VERBS:
            try:
                _ph0, _pr0 = _PLAN_TARGET[0] or (None, None)
            except Exception:
                _ph0, _pr0 = None, None
            if _ph0:
                return int(_ph0), (list(_pr0) if _pr0 else None)
            return None, None
        hw = 0
        raw = arg("--hwnd", None)
        if raw is not None:
            try:
                n = int(str(raw).strip().lstrip("+"))
            except (TypeError, ValueError):
                n = 0
            if n > 0:
                # 统一归到 GA_ROOT（子窗 rect 只是窗口里一块，会让框在一次动作内换位置）。
                hw = _ev_root(n)
        if not hw and not has("--rel"):
            pt = _ev_pt_of_args()
            if pt is not None:
                # 2026-12-13（判据 2 实测）：CLI 给的是物理像素，但 WindowFromPoint 对
                # 「不感知」档进程按虚拟化坐标解释（差 1.5 倍，会反查到隔壁窗口或壁纸），
                # 所以反查这一下同样临时抬到 PMv2，用完复位上一档真实值。
                try:
                    with _dpi_thread_pmv2():
                        got, cls, _title = window_at(pt[0], pt[1])
                    if got and not is_desktop(cls):
                        hw = int(got)
                except Exception:
                    hw = 0
        if not hw:
            want = arg("--window", None)
            if want and str(want).strip() and str(want).strip() != "@fg":
                try:
                    hw = int(_hwnd_for_title(str(want)) or 0)
                except Exception:
                    hw = 0
        if not hw and v in _GATE_KEY_ACTIONS:
            try:
                hw = int(_fg_hwnd() or 0)
            except Exception:
                hw = 0
        if not hw:
            # 2026-12-13（上一轮 fix-3 / lead m01064）：这一步自己没有目标（断言步）→ 用
            # 「计划目标窗」。这不是编目标：plan 是围着一个窗口干的一串动作，HUD 该在这一步
            # 也框住那个窗。
            try:
                _ph, _pr = _PLAN_TARGET[0] or (None, None)
            except Exception:
                _ph, _pr = None, None
            if _ph:
                return int(_ph), (list(_pr) if _pr else None)
            return None, None
        return hw, _ev_rect_of(hw)
    except Exception:
        return None, None


def model_flags():
    try:
        d = json.load(open(MODELFLAGS, encoding="utf-8"))
    except Exception:
        d = {}
    return {k: bool(d.get(k, True)) for k in MODELS}


def trace_begin(verb):
    global _T
    _T = {"id": _trace_id(), "ts": int(time.time() * 1000), "t0": time.time(),
          "verb": verb, "mode": MODE, "stages": [],
          "parent": arg("--trace-parent", None),
          "window": arg("--window", "") or ""}
    # 事件流 start：唯一出口的第一笔。放在最前——动作还没做，行就已经能被别人读走（一行一落）。
    # 2026-12-12（节点 4fb893ef）：目标也在这一笔里落地（只从参数推，见 _ev_start_target）。
    try:
        _st_hw, _st_rect = _ev_start_target(verb)
        _ev_emit("start", verb, trace=_T.get("id"), target_hwnd=_st_hw, target_rect=_st_rect)
    except Exception:
        pass
    _live()


def _live():
    if _T is None:
        return
    try:
        os.makedirs(TRACE_DIR, exist_ok=True)
        d = dict(_T)
        d.pop("t0", None)
        d.pop("_last_t", None)
        d["done"] = False
        json.dump(d, open(TRACELIVE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass


def mark(name, ok=True, **kw):
    """一个阶段的边界。界面拿 stages[].ms 画时间线，拿最后一段点亮拓扑节点。"""
    if _T is None:
        return
    now = time.time()
    st = {"name": name, "ok": bool(ok), "ms": int((now - _T.get("_last_t", _T["t0"])) * 1000)}
    _T["_last_t"] = now
    for k, v in kw.items():
        if v is not None:
            st[k] = v
    _T["stages"].append(st)
    _live()


def _parse_json_blob(blob):
    """从子进程 stdout/stderr 混排的文本里取一个 JSON 回执 → 值，取不到返回 **None**。

    2026-12-13（债 core-json-scrape-clones）：抓取逻辑收到 回执解析.解析（唯一实现）。
    改前这里是「第一个 { 到最后一个 } 整段 loads，失败就退 _last_json」，而 _last_json
    抓不到时**造一个假的** {"ok":False,...}；于是：
      · 「解析失败」与「子进程真回了 ok:false」在调用方眼里长得一模一样；
      · `_parse_json_blob(...) is None` 永远为假 —— 12039 行那条 arc_no_receipt 分支是死代码；
      · 尾随总结行（`=== 结论：FAIL ===`）会把整段 loads 弄坏，转而落到逐行扫描。
    现在失败就是 None；要「必须给 dict」的地方显式用 _last_json 或自己补拒绝回执。
    """
    _r = _回执.解析(blob, expect="auto")
    return _r["data"] if _r["ok"] else None


FAIL_RULES = [
    # 2026-11-24：参数用法拒绝不该算「动作失败」——它们占了历史失败的四成（scroll/rclick/dbl/drag 各 50 条上下），
    # 把真失败淹掉。单独成一类，统计失败率时排除。
    ("usage_refused", "用法：缺 --window 被拒", ("需要 --window", "已拒绝、未移动鼠标")),
    ("stopped", "急停", ("STOP 文件", "stopped")),
    ("gate_lock", "让位闸/锁被占", ("lock_blocked", "另一个进程正在驱动")),
    ("window_not_found", "窗口没找到", ("找不到窗口",)),
    ("not_found", "没定位到", ("没定位到", "没检测到", "OCR 没找到", "都没有命中", "没命中", "没匹配")),
    ("foreground", "前台不是目标窗口", ("前台不是目标窗口",)),
    ("focus_lost", "焦点没落到", ("焦点不在可输入控件", "焦点变了", "按键没到", "没落到目标")),
    ("no_change", "画面与控件都没变", ("画面没变", "控件也没变")),
    ("desktop", "落在桌面/任务栏", ("落在桌面",)),
    ("bad_coords", "坐标非法", ("坐标越界", "缺坐标", "坐标非法")),
    ("verify_failed", "回读判据没过", ("目标状态没等到",)),
    ("no_response", "区域没响应", ("区域变化",)),
    ("suppressed", "历史失败被降权", ("敏化拒绝",)),
    ("rule_blocked", "规则拦下", ("blocked", "规则")),
    ("timeout", "超时", ("timeout", "超时")),
]


def classify_fail(verb, data, blob):
    txt = (blob or "")[:3000] + " " + json.dumps(data if isinstance(data, dict) else {}, ensure_ascii=False)[:2000]
    for code, name, keys in FAIL_RULES:
        if any(k in txt for k in keys):
            return code, name
    return "other", "其它（看回执原文）"


_LESSON = {"data": None, "at": 0.0}
_SOFT = {"map": None, "at": 0.0}


def soft_window(title):
    """这个窗口的点击本来就没有视觉反馈吗（同花顺典型的「换选中行」）——返回历史次数，0 表示不是。
    数据来自 训练/ui-detect/教训.json 的 soft_windows，缓存 60 秒。"""
    try:
        if _SOFT["map"] is None or (time.time() - _SOFT["at"]) > 60:
            _p = os.path.join(TRACE_DIR, "教训.json")
            _m = {}
            if os.path.exists(_p):
                with open(_p, "r", encoding="utf-8") as _f:
                    _m = (json.load(_f) or {}).get("soft_windows") or {}
            _SOFT["map"] = _m
            _SOFT["at"] = time.time()
        t = title or ""
        best = 0
        for w, n in (_SOFT["map"] or {}).items():
            if w and (w in t or t in w):
                best = max(best, int(n))
        return best
    except Exception:
        return 0


def lesson_hint(verb, window=None):
    """2026-11-24：从 训练/ui-detect/教训.json 里给这次动作取一条「上次怎么失败的、下次怎么避免」。
    缓存 60 秒，读不到就静默返回 None——教训不该影响动作本身。"""
    try:
        if _LESSON["data"] is None or (time.time() - _LESSON["at"]) > 60:
            _m = _load_sibling("脊髓教训.py", "_spine_lesson")
            _LESSON["mod"] = _m
            _LESSON["data"] = True
            _LESSON["at"] = time.time()
        return _LESSON["mod"].hint_for(verb, window)
    except Exception:
        return None


def lessons_cmd():
    """2026-11-24：把 教训.json 重新聚合一次并汇报——她问「你学到什么了」时用这个。
    只读 trace.jsonl，不动键鼠。"""
    try:
        _m = _load_sibling("脊髓教训.py", "_spine_lessons_cmd")
        rows = _m.load()
        d = _m.build(rows)
        with open(_m.OUT_JSON, "w", encoding="utf-8") as _f:
            json.dump(d, _f, ensure_ascii=False, indent=1)
        with open(_m.OUT_MD, "w", encoding="utf-8") as _f:
            _f.write(_m.render_md(d) + "\n")
        out = {"ok": True, "total": d["total"], "real_fail": d["real_fail"],
               "real_fail_rate": d["real_fail_rate"], "usage_refused": d["usage_refused"],
               "written": [_m.OUT_MD, _m.OUT_JSON],
               "verbs": [{"verb": v, "n": e["n"], "fail": e["fail"], "p50_ms": e["p50_ms"],
                          "top": (e["top"][0]["category"] if e["top"] else None)}
                         for v, e in sorted(d["verbs"].items(), key=lambda kv: -kv[1]["fail"])[:8]],
               "hotspots": d["hotspots"][:8]}
        return 0, json.dumps(out, ensure_ascii=False)
    except Exception as e:
        return 1, json.dumps({"ok": False, "why": "教训聚合失败：%s" % str(e)[:120]}, ensure_ascii=False)


def fail_snap():
    if has("--no-snap") or _T is None:
        return None
    # 2026-12-14 债 core-failure-evidence-two-stores：这一支以前**没有任何上限**，同一次失败可能
    # 既落全屏 PNG 又落证据包（meta.json + crop）。上限现在与证据包同源（EVIDENCE_CAP/天）：
    # 今天已经写满就不再落全屏图，防止 fails/ 无限长、对账口径两套。
    try:
        _today = time.strftime("%Y%m%d")
        _n = sum(1 for n in os.listdir(FAIL_DIR) if n.startswith(_today))
        if _n >= EVIDENCE_CAP:
            return None
    except Exception:
        pass
    try:
        from PIL import ImageGrab
        os.makedirs(FAIL_DIR, exist_ok=True)
        p = os.path.join(FAIL_DIR, time.strftime("%Y%m%d-%H%M%S") + "-" + str(_T.get("verb") or "x") + ".png")
        ImageGrab.grab(all_screens=True).save(p)
        return os.path.relpath(p, BASE).replace("\\", "/")
    except Exception:
        return None


def _seg_of(data):
    """25.24：给每条 trace 打一个「界面节段」——按落点相对窗口的位置粗分
    top 顶部 / bottom 底部 / left 侧栏 / right 右侧 / content 主体 / none 无坐标。
    只用来按区域统计成功率（哪个区总点不中），不参与任何判定。"""
    try:
        at = data.get("at") or data.get("clicked") or data.get("center")
        if isinstance(at, dict):
            at = [at.get("x"), at.get("y")]
        if not (isinstance(at, (list, tuple)) and len(at) >= 2):
            return "none", "无坐标"
        x, y = int(at[0]), int(at[1])
        hwnd = 0
        try:
            hwnd = int(data.get("window_hwnd") or 0)
        except Exception:
            hwnd = 0
        if not hwnd and data.get("window"):
            try:
                hwnd = int(_hwnd_for_title(str(data.get("window"))) or 0)
            except Exception:
                hwnd = 0
        if not hwnd:
            try:
                hwnd = int(_fg_hwnd() or 0)
            except Exception:
                hwnd = 0
        if not hwnd:
            return "none", "无窗口"
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        r = wintypes.RECT()
        if not u.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r)):
            return "none", "拿不到窗口矩形"
        w, h = r.right - r.left, r.bottom - r.top
        if w <= 0 or h <= 0:
            return "none", "窗口矩形无效"
        fx, fy = (x - r.left) / float(w), (y - r.top) / float(h)
        if fy < 0.12:
            return "top", "顶部"
        if fy > 0.86:
            return "bottom", "底部"
        if fx < 0.22:
            return "left", "侧栏"
        if fx > 0.90:
            return "right", "右侧"
        return "content", "主体"
    except Exception:
        return "none", "算不出"


# ===== 「成功了」必须拿得出什么 =====
# 2026-11-28：以前每个动词各管各的判据——key 的回执有 focus_editable、type 没有，
# 于是在菜单上打字报 ok:true / chars:6，字一个都没进去，没人发现得了。
# 这张表就是唯一的「什么叫成功」：说 ok 就必须拿得出这几样，缺了就记 missing_proof。
# 第一阶段只记录、不改 ok（怕误伤真实调用），攒一段时间再决定要不要收紧。
_SUCCESS_PROOF = {
    "status": ("spine_version",),
    "elements": ("n",),
    "find": ("center",),
    "see": ("candidates",),
    "click": ("focused_after", "point_in_focus"),
    "type": ("chars", "focus_kept"),
    "key": ("sent", "focus_editable"),
    "scroll": ("pixel_changed",),
    "popups": ("count",),
}


def _missing_proof(cmd, d):
    """这个动词说成功了，但缺哪几样「能证明它真做了」的字段。"""
    need = _SUCCESS_PROOF.get(str(cmd or "").strip().lower(), ())
    if not need or not isinstance(d, dict):
        return []
    return [k for k in need if k not in d][:8]


def trace_end(rc, blob):
    global _T
    if _T is None:
        return
    data = _parse_json_blob(blob)
    if not isinstance(data, dict):
        data = {"raw": str(blob or "")[:600]}
    if ("{" in (blob or "")) and ("ok" in data):
        ok = bool(data.get("ok"))
    else:
        ok = (rc == 0)
    why = str(data.get("why") or data.get("error") or "")[:300]
    src = ""
    try:
        cands = data.get("candidates") or []
        if cands and isinstance(cands[0], dict):
            src = str(cands[0].get("src") or "")
        if not src:
            src = ",".join(str(x) for x in (data.get("used") or []))[:80]
    except Exception:
        src = ""
    line = {"id": _T["id"], "ts": int(time.time() * 1000), "verb": _T.get("verb"),
            "mode": _T.get("mode"), "ok": ok, "rc": rc,
            "ms": int((time.time() - _T["t0"]) * 1000),
            "why": why, "src": src,
            "at": data.get("at") or data.get("clicked"),
            "window": (data.get("window") or _T.get("window") or "")[:80],
            "fg": fg_title()[:80],
            "stages": _T.get("stages") or [],
            "parent": _T.get("parent"),
            "category": None}
    line["seg"], line["seg_name"] = _seg_of(data)
    # 2026-11-28：把三态记进来。原先只存 ok 布尔，把「该拒绝」（点桌面、空参数、窗口最小化）
    # 也记成失败——1,655 条失败里 643 条其实是工具在正常挡路。训练「会不会真失败」时
    # 这两类该往反方向学，压成一个布尔就永远学不出来。
    try:
        line["state"] = _receipt_state(data, rc)
    except Exception:
        line["state"] = "ok" if ok else "no_effect"
    try:
        # dry 本来就不动手，缺「实际效果」的证据是正常的，不该按真调用要求它。
        _is_dry = bool(data.get("dry") or data.get("would_click"))
        _miss = _missing_proof(_T.get("verb"), data) if (ok and not _is_dry) else []
        if _miss:
            line["missing_proof"] = _miss
    except Exception:
        pass
    if not ok:
        code, name = classify_fail(_T.get("verb"), data, blob)
        if code == "no_change" and data.get("soft_pass"):
            line["soft"] = True
            name = name + "（应用无视觉反馈，不算失败）"
        line["category"] = code
        line["category_name"] = name
        line["snap"] = fail_snap()
    try:
        os.makedirs(TRACE_DIR, exist_ok=True)
        if os.path.exists(TRACEF) and os.path.getsize(TRACEF) > 8 * 1024 * 1024:
            os.replace(TRACEF, TRACEF.replace(".jsonl", ".1.jsonl"))
        with open(TRACEF, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:
        pass
    try:
        live = dict(line)
        live["done"] = True
        json.dump(live, open(TRACELIVE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass
    # 事件流 end：唯一出口的第二笔（与 start 同一个函数、同一份字段表）。
    # at 必须是动作真实落点（取不到 null），gate 必须是闸真实结论（没有闸就写 n/a，不空着不说这话）。
    try:
        _pt_ev = None
        try:
            _pt_ev = _receipt_point(data)
        except Exception:
            _pt_ev = None
        _g_ev = _EV_GATE[0] if isinstance(_EV_GATE[0], dict) else None
        _ev_emit("end", _T.get("verb"), at=_ev_at(_pt_ev),
                 state=_ev_state_of(data, rc), ms=line.get("ms"), why=why,
                 trace=_T.get("id"),
                 gate=({"verdict": _g_ev.get("verdict"), "ms": _g_ev.get("ms"),
                        "target": _g_ev.get("target")} if _g_ev else
                       {"verdict": "n/a", "ms": None, "target": "none"}))
        _EV_GATE[0] = None
    except Exception:
        pass
    _T = None


def models_cmd():
    flags = model_flags()
    setarg = arg("--set", "")
    if setarg:
        for part in str(setarg).split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                k = k.strip()
                if k in MODELS:
                    flags[k] = v.strip().lower() in ("1", "on", "true", "yes", "开")
        try:
            json.dump(flags, open(MODELFLAGS, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "写模型开关失败：%s" % str(e)[:100]}, ensure_ascii=False)
        mark("模型开关", True, flags=flags)
    out = {"ok": True, "flags": flags, "models": {}}
    for k, p in MODELS.items():
        ex = os.path.exists(p)
        out["models"][k] = {"path": p, "exists": ex, "enabled": flags[k],
                            "size": os.path.getsize(p) if ex else 0,
                            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(p))) if ex else None}
    return 0, json.dumps(out, ensure_ascii=False)


def _args_to_cli(args):
    out = []
    for k, v in (args or {}).items():
        k = str(k)
        if not k.startswith("--"):
            k = "--" + k
        if v is True:
            out.append(k)
        elif v is False or v is None:
            continue
        elif isinstance(v, (list, tuple)):
            for x in v:
                out += [k, str(x)]
        else:
            out += [k, str(v)]
    return out


# ═══════════════════════════════════════════════════════════════════════════════
# 2026-12-12（节点 4fec3024，P18）：plan 批量执行 —— 进程内逐步跑、每步三态、失败当场停
#
# 为什么不再每步起子进程：Python311 + uiautomation/rapidocr 的 import 单次就要 300~500ms，
# 5 步光启动就吃掉 2s，而且每步都把模型重新读一遍（实测 5 步串跑 4.7~6.1s）。这里只换
# 「动词在哪跑」——sys.argv 临时换成这一步的命令行，动词照样自己读参数、自己过 STOP/闸门/
# 归属守卫、自己吐回执，一个字没改；判据仍然是它吐出来的那份回执。
#
# 一句话口径：state=true 才算过；false 是「查到了，不成立」；unknown 是「查不到，判不了」。
# unknown 不算过、不重试、不猜（与 交接\脊髓-回执schema-v1.json 的三态同一口径）。
# ═══════════════════════════════════════════════════════════════════════════════

# failure_class 的**闭集**。与节点 b47770c1（失败替代表 / alternatives 动词）共用这一份常量：
# 两边各抄一份，改一处忘另一处，替代动作就会挂着一个永远匹配不上的类名。
PLAN_FAILURE_CLASSES = ("bad_point", "gate", "no_target_window", "no_effect",
                        "timeout", "ocr_miss", "ambiguous")

# 2026-12-14（core-failure-class-lookup-table）：class 的「人话解释 + 常见原因 + 下一步」对照表。
# 回执里只给类名（gate/no_effect/…），调用方原来只能翻代码；这张表是**机器可读的同一份口径**，
# 由 `os capabilities --json` 的 failure_classes 字段对外给出。
# **红线（节点 b47770c1）**：脊髓只给建议，绝不自动换路——next 里写的是「人可以怎么做」，
# 不是替代动作，也没有任何代码会去执行它。
FAILURE_CLASS_HINTS = {
    "bad_point": {"zh": "落点不可用",
                  "why": "坐标在窗外/被裁切/落在不可点区域",
                  "next": ["用 --rect 或 --rel 重新给区域", "先 find 拿 hwnd 再按相对坐标点"]},
    "gate": {"zh": "让位闸拦了",
             "why": "她在用键鼠（空闲 < 4s）、STOP 存在，或归属冲突",
             "next": ["等她停手 ≥4s 再来", "确需立即执行时走 allow-now 并写理由（会留痕）"]},
    "no_target_window": {"zh": "目标窗不在",
                         "why": "标题/句柄解析不到，或窗口已关闭、句柄过期",
                         "next": ["list-windows 重新认窗", "确认目标进程还活着（ps 看一眼）"]},
    "no_effect": {"zh": "做了但界面没变",
                  "why": "动作发出去了，判据区域读数没变化（也可能判据读错了区域）",
                  "next": ["pixeldiff 复核判据区域", "换更精确的 verify 口径再跑"]},
    "timeout": {"zh": "超时",
                "why": "等待条件在 deadline 内没满足",
                "next": ["加大 --deadline-ms", "把这一步拆成更小的步骤"]},
    "ocr_miss": {"zh": "OCR 没找到",
                 "why": "文字不在预期位置、字号过小或渲染未完成",
                 "next": ["先放大/截准区域再 OCR", "改 --name 为更稳的片段"]},
    "ambiguous": {"zh": "多个候选，无法唯一确定",
                  "why": "同标题多窗、或多个控件同名同描述",
                  "next": ["加 --cls / --index 收窄", "list-windows 看清候选再指定"]},
}


def failure_class_table():
    """class → {zh, why, next}。未登记的类原样返回空字典（不编）。"""
    return {k: dict(v) for k, v in FAILURE_CLASS_HINTS.items()}

# 2026-12-12（P18 fix-3 / 复审 C4）：让位闸拒绝认这几条 guard_step / why。
# 「她在用键鼠，不抢前台」不是「做了没效果」，是「这一步压根没许我动」——结论是 unknown、
# 分类是 gate（这个类早就在闭集里，只是一直没人往里放东西）。
_PLAN_GATE_GUARD_STEPS = frozenset({"idle_ge_4s", "yield_gate", "gate_lock", "gate",
                                    "usage_refused", "allow_now_no_reason"})
_PLAN_GATE_WHY_HINTS = ("她在用键鼠", "不抢前台", "让位闸")
# 让步重试：plan 自己的合成动作不该被算成「她在用键鼠」。豁免写在 我上次动作.json（同 闸门.py
# 那一份），万一豁免没赶上，就在这一步里做**有上限**的重试——最多 4 次、总共不超过 2s。
_PLAN_GATE_TRIES = 4
_PLAN_GATE_BUDGET_MS = 2000


def _plan_gate_refusal(data):
    """这一步是不是被让位闸挡了（她正在用键鼠）？挡了就返回可读的那份，否则 None。"""
    d = data if isinstance(data, dict) else {}
    why = str(d.get("why") or "")
    gs = str(d.get("guard_step") or "")
    if gs == "idle_ge_4s" or any(h in why for h in _PLAN_GATE_WHY_HINTS):
        return {"why": why, "guard_step": gs, "idle": d.get("idle")}
    return None


def _plan_gate_wait(ref):
    """这次重试该睡多久：睡到「她空闲满 4s」那个点（单次钳在 1.2s 内）。

    回执里没有 idle 字段时，从 why 的「（空闲 3.7s）」反读出这个数——不然就退化成瞎睡 0.25s，
    四次加起来 0.75s，连 1s 都凑不满，重试等于没做。
    """
    ref = ref or {}
    idle = ref.get("idle")
    if idle is None:
        import re as _re
        m = _re.search(r"空闲\s*([0-9.]+)\s*s", str(ref.get("why") or ""))
        idle = m.group(1) if m else None
    try:
        idle = float(idle)
    except Exception:
        idle = None
    need = 0.25 if idle is None else max(0.05, 4.0 - idle + 0.15)
    return min(need, 1.2)


_PLAN_INPUT_VERBS = frozenset({"click", "type", "key", "scroll", "drag", "move", "hover",
                               "focus", "paste", "hotkey"})


def _plan_mark_own_event(verb, data):
    """plan 自己刚注入了输入 → 记进 我上次动作.json（闸门.py 读的那一份）。

    2026-12-12（P18 fix-3 / 复审 C4）：plan 五步串跑时，第 2 步的置前闸会看到第 1 步 click 留下的
    「空闲 0.1s」，于是判定「她正在用键鼠，不抢前台」，整条计划在 false/no_effect 上停住。
    动作_本地._mark() 是在**动作结束**时写的 at，包含 click 的 settle，误差能到 0.3~0.5s，
    正好踩在 _idle_is_mine 的 0.4s 容差边上。这里用 GetLastInputInfo 的空闲时长把「最后一次输入
    真正发生的时刻」反算出来（now - idle），比 at=now 准。只在**动词真的注入了输入**（ok:true）
    且空闲 ≤0.6s（说明最后那次输入就是刚才这次动作）时才写，不乱标。
    """
    if str(verb or "") not in _PLAN_INPUT_VERBS:
        return 0.0
    d = data if isinstance(data, dict) else {}
    if not d.get("ok"):
        return 0.0
    now = time.time()
    try:
        idle = _idle_sec()
        idle = None if idle is None else float(idle)
    except Exception:
        idle = None
    # 只在这个「归属证明」成立时才写：最后那次输入的间隔（idle）比我这次动作本身还短
    # （ms >= idle*1000 - 50）→ 那次输入只能发生在我的动作过程里，就是我注入的。
    # 反过来说：她在我动手**之前**按的键，idle 会大于本步 ms，这里就不写（不去冒领她的输入）。
    _ms_v = d.get("ms")
    if idle is None or idle > 1.5:
        return 0.0
    try:
        if isinstance(_ms_v, int) and _ms_v + 50 < idle * 1000.0:
            return 0.0
    except Exception:
        pass
    at = now - idle
    try:
        json.dump({"at": at, "src": "plan", "verb": str(verb), "pid": os.getpid()},
                  open(os.path.join(HERE, "我上次动作.json"), "w", encoding="utf-8"))
    except Exception:
        return 0.0
    return at


# 既有 FAIL_RULES 的 14 个 code → 七类。没登记的落 no_effect（「做了，但没达到」），
# 不落 ambiguous —— 那一类只留给「多处都像目标」的真歧义。
_PLAN_CLASS_FROM_FAIL_CODE = {
    "bad_coords": "bad_point",
    "usage_refused": "gate", "stopped": "gate", "gate_lock": "gate",
    "rule_blocked": "gate", "suppressed": "gate",
    "window_not_found": "no_target_window", "foreground": "no_target_window",
    "desktop": "no_target_window",
    "not_found": "ocr_miss", "focus_lost": "ocr_miss",
    "timeout": "timeout",
    "no_change": "no_effect", "verify_failed": "no_effect", "no_response": "no_effect",
}


def _plan_failure_class(verb, data, blob, fallback="no_effect"):
    """一步失败归到七类之一：先看回执自己的 reason/候选，再看 classify_fail 的 code。"""
    d = data if isinstance(data, dict) else {}
    # 2026-12-12（P18 fix-3 / 复审 C4）：闸门拒绝最先判——它压根没让动作发生，落到
    # no_effect（「做了，但没达到」）是错的类。
    if _plan_gate_refusal(d) or str(d.get("gate_target") or "") == "yield":
        return "gate"
    reason = str(d.get("reason") or d.get("code") or "").lower()
    if "ambiguous" in reason:
        return "ambiguous"
    try:
        if len(d.get("candidates") or []) > 1:
            return "ambiguous"
    except Exception:
        pass
    if "bad_point" in reason or "坐标" in reason:
        return "bad_point"
    if ("window_not_found" in reason or "no_target_window" in reason
            or "window_gone" in reason
            or "target_missing" in reason):    # 2026-12-12（P18 fix-1 / m3）：窗口存在过、执行中消失
        return "no_target_window"
    # 2026-12-12（P18 fix-1 / m3）：动作在置前闸口就停了（回执里是 guard 那一份，没有 reason 字段），
    # 「找不到窗口」= 目标根本不在，归 no_target_window；置前失败但不是「找不到」（她在用键鼠、
    # 有弹窗挡着）不进这一类，走下面的 classify_fail。
    if str(d.get("guard_step") or "") == "window_foreground" and "找不到窗口" in str(d.get("why") or ""):
        return "no_target_window"
    if "timeout" in reason or "超时" in reason:
        return "timeout"
    try:
        code, _name = classify_fail(verb, d, blob)
    except Exception:
        code = "other"
    return _PLAN_CLASS_FROM_FAIL_CODE.get(code) or fallback


def _plan_field(data, path):
    """按 a.b.c 取字段。返回 (取到没有, 值)——「取不到」和「取到 None」是两件事，
    前者是 unknown（没查到），后者可能是合法值。"""
    cur = data
    for part in str(path).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and str(part).isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def _plan_text(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _plan_cmp(actual, op, want):
    """一条断言的真假。类型不合（拿 None/字符串去 >= 数字）→ None，表示判不了。"""
    try:
        if op == "==":
            return actual == want
        if op == "!=":
            return actual != want
        if op == "truthy":
            return bool(actual)
        if op == "exists":
            return True
        if op == "in":
            return actual in want
        if op in ("contains", "not_contains"):
            hit = str(want) in _plan_text(actual)
            return hit if op == "contains" else not hit
        a, w = float(actual), float(want)
        if op == ">=":
            return a >= w
        if op == "<=":
            return a <= w
        if op == ">":
            return a > w
        if op == "<":
            return a < w
    except (TypeError, ValueError):
        return None
    return None


def _plan_expects(st):
    """一步的断言清单：`expect` 是 spec 的名字，`assert` 是关键字形态，两个都认（列表或单条）。"""
    out = []
    for key in ("expect", "expects", "assert"):
        v = (st or {}).get(key)
        if v is None:
            continue
        out += list(v) if isinstance(v, list) else [v]
    return out


def _plan_assert_one(a, data, st):
    """一条断言 → {assert, state, actual, why}。三态：成立 true / 不成立 false / 判不了 unknown。
    文字类断言（`{"text": "...", "window": "..."}` 或直接写一个字符串）走 verify 的同一条判据，
    不另造第二套——verify 自己就知道「读不到字」要报 text_unreadable 而不是「不成立」。"""
    if isinstance(a, str):
        a = {"text": a}
    if not isinstance(a, dict):
        return {"assert": a, "state": "unknown", "actual": None,
                "why": "断言既不是 dict 也不是字符串，判不了"}
    if "text" in a and "field" not in a:
        want = str(a.get("text") or "")
        args = {"text": want}
        # 2026-12-12（P18 spec ④）：断言里的 --window 没写时，要用**这一步的目标窗口**
        # （st.args["--window"]），不能退到前台窗口。退到前台就会去读别人正开着的窗口：
        # 目标窗口已关的场景于是被读成「前台窗口里没有这串字」= false，掩盖了「根本没看到目标」。
        _sa = (st or {}).get("args") if isinstance((st or {}).get("args"), dict) else {}
        win = str(a.get("window") or (st or {}).get("window")
                  or _sa.get("--window") or _sa.get("window") or "")
        if win:
            args["window"] = win
        _sby = a.get("by") or _sa.get("--by") or _sa.get("by")
        if _sby:
            args["by"] = str(_sby)
        if a.get("by"):
            args["by"] = str(a["by"])
        if a.get("exact"):
            args["exact"] = True
        _rc, _blob, vd = _run_verb_inproc("verify", args, False, (_T or {}).get("parent"))
        vd = vd if isinstance(vd, dict) else {}
        if vd.get("found") is True:
            return {"assert": a, "state": "true", "actual": vd.get("engine"),
                    "why": None, "engine": vd.get("engine"), "where": vd.get("where")}
        if str(vd.get("reason") or "") == "text_unreadable":
            return {"assert": a, "state": "unknown", "actual": None,
                    "why": "读不到能核对的文字（verify 也是这个判断）——不能证明也没法否认"}
        return {"assert": a, "state": "false", "actual": vd.get("preview"),
                "why": str(vd.get("why") or "回读的文字里没有期望串")[:160]}
    field = str(a.get("field") or "")
    if not field:
        return {"assert": a, "state": "unknown", "actual": None,
                "why": "断言没给 field，也没给 text——判不了"}
    op = str(a.get("op") or "==")
    want = a.get("value")
    got, actual = _plan_field(data, field)
    if not got:
        return {"assert": a, "state": "unknown", "actual": None,
                "why": "回执里没有字段 %r——没查到，判不了（unknown 不算通过）" % field}
    r = _plan_cmp(actual, op, want)
    if r is None:
        return {"assert": a, "state": "unknown", "actual": actual,
                "why": "类型对不上：%s=%r，断言要求 %s %r" % (field, actual, op, want)}
    return {"assert": a, "state": "true" if r else "false", "actual": actual,
            "why": None if r else "回执里 %s=%r，断言要求 %s %r" % (field, actual, op, want)}


# 2026-12-12（P18 spec ④）：这些 reason 的意思是「眼睛没打开」而不是「手没动成」——
# 目标窗口已经关了、文字读不回来。带断言的步遇到它们，结论记 unknown（判不了、不算通过）。
_PLAN_BLIND_REASONS = frozenset({"text_unreadable", "no_target_window", "window_gone",
                                 "target_window_gone",
                                 # 2026-12-12（P18 fix-1 / 复审 m3）：click 一类的「目标窗口已经没了」
                                 # 回执 reason=target_missing（脊髓统 click 的置前闸口给的），
                                 # 意思是「眼睛没打开」，不是「手没动成」。
                                 "target_missing", "window_not_found"})


def _plan_step_verdict(st, data, rc):
    """一步的结论 → ("true"|"false"|"unknown", failure_class|None, 详情)。

    判据顺序：先看动词自己成不成，再看断言成不成。
      · 动词失败（ok:false / rc!=0）→ false + 七类里的分类；
      · 动词成功、断言有一条不成立 → false + no_effect（做了，但没达到）；
      · 动词成功、断言有一条判不了 → unknown（不算通过）；
      · 回执读不出 JSON → unknown（连「成没成」都不知道）；
      · 没写断言的老计划 → 只看动词自己，ok 就是 true。
    测试的变异档直接替换本函数（`mod._plan_step_verdict = ...`），所以结论只许从这里出。
    """
    st = st if isinstance(st, dict) else {}
    d = data if isinstance(data, dict) else {}
    verb = str(st.get("verb") or st.get("do") or "")
    if not d:
        return "unknown", None, {"verb_rc": rc, "expect_results": [],
                                 "why": "回执读不出 JSON——这一步成没成都判不了"}
    exps = _plan_expects(st)
    expect_results = [_plan_assert_one(a, d, st) for a in exps]
    ok_verb = d.get("ok") if "ok" in d else (rc == 0)
    # 2026-12-12（P18 fix-1 / 复审 m3）：窗口**存在过**、在这次动作里没了（点关窗按钮、目标程序自己退出）。
    # 回执里 `window_alive_before=True / window_alive_after=False`（click 一类动作自带），或显式
    # `window_gone`。这时动词的 ok=false 是「验不上效果」，不是「动作没做成」——结论记 unknown。
    _wg = (d.get("window_gone") is True
           or (d.get("window_alive_before") is True and d.get("window_alive_after") is False))
    if _wg and not ok_verb:
        return "unknown", "no_target_window", {
            "verb_rc": rc, "expect_results": expect_results,
            "why": ("目标窗口在这次动作里消失了（alive_before=True → alive_after=False）："
                    "动作可能做到了，但效果判不了")[:160]}
    if not ok_verb:
        blob = json.dumps(d, ensure_ascii=False)[:2000]
        # 2026-12-12（P18 spec ④ + fix-1 / 复审 m3）：动词没成，但原因是**根本没观察到**
        # （目标窗口已关、文字读不回来）时，这一步的结论是「判不了」= unknown，不是
        # 「做了没成」= false。m3 把条件从「带断言且每条断言都因同一个观察失败」放宽成
        # 「失败原因落在 _PLAN_BLIND_REASONS 里」：窗口已经没了的时候，断言的「没命中」
        # 不是动作的结论，而是眼睛没打开——带不带断言都判不了。这条仍然很窄（只认那张表），
        # 别的失败照旧 false；unknown 也照样不算通过（顶层 ok 恒 false）。
        # 2026-12-12（P18 fix-3 / 复审 C4）：让位闸拒绝 → unknown/gate（判不了，不是没做到）。
        # 它和下面那张「眼睛没打开」的表不是一回事：这里是「手压根没许动」，所以分类给 gate。
        _gd = _plan_gate_refusal(d)
        if _gd or str(d.get("gate_target") or "") == "yield":
            return "unknown", "gate", {
                "verb_rc": rc, "expect_results": expect_results,
                "why": ("让位闸拒绝（%s）：%s——这一步没许我动，判不了，不算通过"
                        % (str((_gd or {}).get("guard_step") or d.get("guard_step") or "gate"),
                           str(d.get("why") or "")[:110]))[:160]}
        _r = str(d.get("reason") or "")
        _guard_blind = (str(d.get("guard_step") or "") == "window_foreground"
                        and "找不到窗口" in str(d.get("why") or ""))
        if _r in _PLAN_BLIND_REASONS or _guard_blind:
            return "unknown", _plan_failure_class(verb, d, blob), {
                "verb_rc": rc, "expect_results": expect_results,
                "why": ("目标观察不到（%s：%s）——判不了，不算通过"
                        % ((_r or str(d.get("guard_step") or "")), str(d.get("why") or "")[:120]))[:160]}
        return "false", _plan_failure_class(verb, d, blob), {
            "verb_rc": rc, "expect_results": expect_results,
            "why": str(d.get("why") or d.get("reason") or "")[:160]}
    if not exps:
        return "true", None, {"verb_rc": rc, "expect_results": []}
    states = [r.get("state") for r in expect_results]
    _first = lambda s: next((str(r.get("why") or "")[:160] for r in expect_results
                             if r.get("state") == s), "")
    if "false" in states:
        return "false", "no_effect", {"verb_rc": rc, "expect_results": expect_results,
                                      "why": _first("false")}
    if "unknown" in states:
        return "unknown", None, {"verb_rc": rc, "expect_results": expect_results,
                                 "why": _first("unknown")}
    return "true", None, {"verb_rc": rc, "expect_results": expect_results}


def _run_verb_subproc(verb, args, dry, parent, timeout):
    """老路：每步起一个子进程（`SPINE_PLAN_SUBPROC=1 plan run`）。留它只为一件事——subprocess 的硬超时。
    进程内的步没法在超时点被 kill（kill 会把整条计划一起带走）。默认路径不用它。
    2026-12-12（P18 fix-1 / 复审 C4）：开关从 `--subproc` 改成环境变量——测试专用开关不占 CLI 参数位。"""
    cmd = [PY, os.path.join(HERE, "脊髓统.py"), verb] + _args_to_cli(args)
    if dry:
        cmd.append("--dry")
    if parent:
        cmd += ["--trace-parent", str(parent)]
    try:
        p = _run_argv(cmd, timeout=timeout, raise_timeout=True)
        blob = ((p.stdout or "") + (p.stderr or "")).strip()
        rc = p.returncode
    except Exception as e:
        _to = "Timeout" in e.__class__.__name__
        rc = 1
        blob = json.dumps({"ok": False, "reason": "timeout" if _to else "subproc_failed",
                           "why": ("子进程超时 %ss" % timeout) if _to else
                                  "子进程失败：%s" % str(e)[:200]}, ensure_ascii=False)
    return rc, blob, _parse_json_blob(blob)


def _run_verb_inproc(verb, args, dry=False, parent=None):
    """在同一个解释器里把一个动词跑一次 → (rc, blob, data)。

    sys.argv 临时换成这一步的命令行（动词读参数的路径一个字没改），跑完一律恢复——外层
    plan 自己的 trace 还要收尾。事件流不关：每一步在 sys.argv 指向自己的动词之后照旧写
    start/end 一对，所以流里还是「一步两行」，读的人不用学新形态。
    """
    global _T
    argv = [sys.argv[0] if sys.argv else "脊髓统.py", verb] + _args_to_cli(args or {})
    if dry:
        argv.append("--dry")
    if parent:
        argv += ["--trace-parent", str(parent)]
    saved_argv, saved_T, saved_bypass = sys.argv[:], _T, _EV_BYPASS[0]
    rec_depth = len(_REC_PENDING)
    try:
        sys.argv = argv
        _T = None
        # 2026-12-13（fix-3 / lead m01064）：这一步自己的一对 start/end 必须落进生产事件流，
        # 否则 HUD 只看得见「整条 plan 一个框」（她原话：测试时没出现可视化）。
        _EV_BYPASS[0] = True
        try:
            trace_begin(verb)
        except Exception:
            pass
        try:
            rc, blob = _main_impl()
        except Exception as e:
            rc = 1
            blob = json.dumps({"ok": False,
                               "why": "进程内执行抛错：%s: %s" % (e.__class__.__name__, str(e)[:200])},
                              ensure_ascii=False)
        try:
            trace_end(rc, blob)
        except Exception:
            pass
        _EV_BYPASS[0] = False
        _T = None
        try:
            _rec_flush(rec_depth, ok=(rc == 0))
        except Exception:
            pass
    finally:
        sys.argv = saved_argv
        _T = saved_T
        # 2026-12-13（issue core-plan-path-events-never-emitted）：旁路也按「进函数前的值」恢复，
        # 别让异常路径把 _EV_BYPASS 留在 True（那会让 _NO_EV 在别处失效）。
        _EV_BYPASS[0] = saved_bypass
    return rc, blob, _parse_json_blob(blob)


def plan_cmd():
    # review-13：`plan --dry --name x` 以前把 --dry 当子命令，直接回「未知 plan 子命令」。
    # 2026-12-13（core-argv-side-parsers）：这段手写的位置扫描并进「唯一解析入口」——
    # `_VP.解析().子命令(known, default)` 认三件事：显式子命令（含拼错的，仍要报未知）、
    # `plan --dry --name x` 这类"旗标在前"、以及默认 list。以前 `--name` 的值也会被当成
    # 位置 token 参与判断（`plan --name run` 会被认成子命令 run），现在不会。
    _known = ("list", "ls", "show", "get", "save", "run", "step")
    sub = _VP.解析().子命令(_known, "list")
    os.makedirs(PLAN_DIR, exist_ok=True)
    if sub in ("list", "ls"):
        items = []
        for fn in sorted(os.listdir(PLAN_DIR)):
            if not fn.endswith(".json"):
                continue
            try:
                d = json.load(open(os.path.join(PLAN_DIR, fn), encoding="utf-8"))
            except Exception as e:
                items.append({"name": fn[:-5], "file": fn, "ok": False, "why": str(e)[:80]})
                continue
            items.append({"name": d.get("name") or fn[:-5], "file": fn,
                          "desc": d.get("desc") or "", "steps": len(d.get("steps") or []),
                          "saved": time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(os.path.join(PLAN_DIR, fn))))})
        return 0, json.dumps({"ok": True, "count": len(items), "plans": items}, ensure_ascii=False)
    name = str(arg("--name", "") or "").strip()
    if not name and sub not in ("list", "ls"):
        # 2026-12-13：走统一的缺参形状（改前 plan 只给 why、没有 reason/state/usage，rc=2）。
        return 2, json.dumps(_VP.缺参("plan", ["name"], "plan %s 需要 --name" % sub,
                                       "python 脊髓统.py plan %s --name <计划名>" % sub,
                                       _VERB_ARGS.get("plan"))[1], ensure_ascii=False)
    path = os.path.join(PLAN_DIR, name + ".json")
    if sub in ("show", "get"):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "没有这个计划或读不出：%s" % str(e)[:80]}, ensure_ascii=False)
        return 0, json.dumps({"ok": True, "plan": d}, ensure_ascii=False)
    if sub in ("save", "put"):
        src = str(arg("--file", "") or "")
        try:
            d = json.load(open(src, encoding="utf-8"))
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "读不到来源 JSON：%s" % str(e)[:80]}, ensure_ascii=False)
        steps = d.get("steps")
        if not isinstance(steps, list) or not steps:
            return 2, json.dumps({"ok": False, "why": "计划必须有非空 steps 数组"}, ensure_ascii=False)
        for i, st in enumerate(steps):
            if not isinstance(st, dict) or not (st.get("verb") or st.get("do")):
                return 2, json.dumps({"ok": False, "why": "第 %d 步缺 verb" % (i + 1)}, ensure_ascii=False)
        d["name"] = d.get("name") or name
        try:
            json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "写计划失败：%s" % str(e)[:100]}, ensure_ascii=False)
        return 0, json.dumps({"ok": True, "saved": path, "steps": len(steps)}, ensure_ascii=False)
    if sub in ("run", "step"):
        # 事件流（ad584ae7）与 P18 同一口径：plan 只做编排；每一步在自己的 sys.argv 里写
        # start/end 一对（见 _run_verb_inproc），本进程这一层不写，免得一条动作记两遍。
        # 2026-12-13（issue core-plan-path-events-never-emitted）：这里**不再** set
        # `_NO_EV[0] = True`——关事件由调用方 `with _no_events():` 圈住（见 _main_impl 的
        # plan 分支）。在本函数里 set 的话，一 return 就没机会复位，同进程后续动词全静音。
        _stf = os.path.join(HERE, "STOP")
        if os.path.exists(_stf):
            return 3, json.dumps({"ok": False, "stopped": True,
                                  "why": "STOP 文件存在：计划执行已停用（删掉 %s 恢复）" % _stf},
                                 ensure_ascii=False)
        t_plan = time.perf_counter()
        _t_read0 = time.perf_counter()
        try:
            d = json.load(open(path, encoding="utf-8"))
            plan_mtime = os.path.getmtime(path)
            plan_size = os.path.getsize(path)
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "没有这个计划：%s" % str(e)[:80]}, ensure_ascii=False)
        read_ms = int((time.perf_counter() - _t_read0) * 1000 + 0.999)
        steps = d.get("steps") or []
        only = str(arg("--step", "") or "").strip()
        dry = has("--dry")
        keep = has("--keep-going")
        # 2026-12-12（P18 fix-1 / 复审 C4）：`--subproc` 撤成环境变量。它是测试专用开关
        # （量启动税、量「每步起一个子进程」这条老路），占着 CLI 参数位就和参数表对不上：
        # 能力表.py 里 plan 没有这条 → 测试_动词自描述 判「accepted 与 params 不同」多一个
        # --subproc。现在只认 SPINE_PLAN_SUBPROC=1，CLI 不再有这个开关，缺口从源头消失
        # （也不必去 p16 线的能力表里补一条测试专用参数）。
        subproc = str(os.environ.get("SPINE_PLAN_SUBPROC") or "").strip().lower() in ("1", "true", "yes", "on")
        # 2026-12-13（fix-3 / lead m01064）：计划的目标窗 = 第一处能解析出窗口的步（--hwnd / --window）。
        # 只读步靠它兜底出框；解析不出就保持 None（宁可没框，也不编一个）。
        try:
            _pt = None
            for _st in (steps or []):
                _a = (_st or {}).get("args") or {}
                _hw = 0
                for _k in ("--hwnd", "hwnd", "window_hwnd"):
                    if _k in _a:
                        try:
                            _hw = int(str(_a.get(_k)).strip())
                        except (TypeError, ValueError):
                            _hw = 0
                        break
                if _hw > 0:
                    try:
                        _b = _win_rect(_hw)
                        _pt = (int(_hw), [int(_b[0]), int(_b[1]), int(_b[2]) - int(_b[0]), int(_b[3]) - int(_b[1])])
                    except Exception:
                        _pt = (int(_hw), None)
                    break
                _w = _a.get("--window") or _a.get("window")
                if _w:
                    try:
                        _hw = int(_hwnd_for_title(str(_w)) or 0)
                    except Exception:
                        _hw = 0
                    if _hw > 0:
                        try:
                            _b = _win_rect(_hw)
                            _pt = (int(_hw), [int(_b[0]), int(_b[1]), int(_b[2]) - int(_b[0]), int(_b[3]) - int(_b[1])])
                        except Exception:
                            _pt = (int(_hw), None)
                        break
            _PLAN_TARGET[0] = _pt
        except Exception:
            _PLAN_TARGET[0] = None
        parent = (_T or {}).get("id")
        idxs = [int(only) - 1] if only.isdigit() else list(range(len(steps)))
        # 2026-12-12（P18 fix-1 / 复审 C1）：逐步计时改成「每步只算自己」。
        # 改前每步 ms 记的是「上一步记账点 → 本步记账点」这一段，elapsed_ms 又是 sum_ms 的别名，
        # 于是 sum(ms) >= elapsed_ms **按构造恒真**——反例写不出来，判据等于没写。
        # 现在三个数各打各的点：
        #   results[].ms   = 这一步自己的墙钟（动词跑动 + 本步结论判定），下取整
        #   elapsed_ms     = 整个步循环的真实墙钟（独立一次 perf_counter，上取整）
        #   unaccounted_ms = elapsed_ms - sum(ms)：步与步之间的记账/循环开销（mark、append、break）
        # 下取整 + 上取整保证 sum(ms) <= elapsed_ms 逐毫秒成立，而这个不等式**可以被推翻**：
        # 子进程档每步背着 ~300ms 进程启动税，税落在 elapsed 里、不在 sum(ms) 里 → unaccounted 爆。
        _t_loop0 = time.perf_counter()
        results, plan_states = [], []
        failed_at = failed_state = failure_class = stopped_at = None
        for i in idxs:
            if i < 0 or i >= len(steps):
                return 2, json.dumps({"ok": False, "why": "步号越界：%s（共 %d 步）" % (only, len(steps))}, ensure_ascii=False)
            st = steps[i] if isinstance(steps[i], dict) else {}
            verb = str(st.get("verb") or st.get("do") or "")
            args = st.get("args") or {}
            _t_step0 = time.perf_counter()
            _t_verb0 = time.perf_counter()
            # 2026-12-12（P18 fix-3 / 复审 C4）：plan 自己的合成动作被让位闸当成「她在用键鼠」时，
            # 在这里做**有上限**的重试（≤4 次、累计等待 ≤2s，只等闸门放行，不猜、不削弱判据）。
            # 重试还是被拒 → 照旧往上走：那一步的结论由 _plan_step_verdict 记 unknown/gate。
            _gate_tries, _gate_wait_ms = 0, 0.0
            while True:
                if subproc:
                    rc, out, data = _run_verb_subproc(verb, args, dry, parent, int(st.get("timeout") or 180))
                else:
                    rc, out, data = _run_verb_inproc(verb, args, dry, parent)
                _gate_tries += 1
                _ref = None if subproc else _plan_gate_refusal(data)
                if not _ref or _gate_tries >= _PLAN_GATE_TRIES or _gate_wait_ms >= _PLAN_GATE_BUDGET_MS:
                    break
                _need = _plan_gate_wait(_ref)
                if (_gate_wait_ms + _need * 1000.0) > _PLAN_GATE_BUDGET_MS:
                    break
                time.sleep(_need)
                _gate_wait_ms += _need * 1000.0
            _own_at = _plan_mark_own_event(verb, data)
            # 2026-12-12（P18 fix-1 / 复审 m3）：动作把目标窗口关掉了，这个「关掉」是在**动作处理
            # 之后**才发生的（SendInput 只是把按键塞进队列，靶窗的 WM_COMMAND 还没跑，IsWindow
            # 仍然 True）。click 自己那次 alive 复读于是读到 True，window_gone 永远为假——
            # 「窗口存在过、在执行中消失」这条判据等于没覆盖。这里在 plan 侧补一次有界复核：
            #   只在「动作没留下画面证据」（pixel_changed/ident_changed 都为假）时才问，
            #   最多 500ms（15ms 一步），只读 IsWindow，不动键鼠；命中就写回这一步给判据看的
            #   那份回执（window_alive_after=False / window_gone=True），并记下复核花了多久。
            # 有界 + 只在弱证据时问，是为了不把 [F] 真动作档的点击步凭空拖慢 500ms。
            if os.environ.get("SPINE_PLAN_DEBUG"):
                sys.stderr.write("[plan-debug] step=%s verb=%s keys=%s reason=%r guard=%r pixel=%r ident=%r alive_b=%r alive_a=%r gone=%r hwnd=%r\n" % (
                    i + 1, verb,
                    "window_alive_before" in (data or {}), (data or {}).get("reason"),
                    (data or {}).get("guard_step"), (data or {}).get("pixel_changed"),
                    (data or {}).get("ident_changed"), (data or {}).get("window_alive_before"),
                    (data or {}).get("window_alive_after"), (data or {}).get("window_gone"),
                    (data or {}).get("window_hwnd")))
            if (isinstance(data, dict) and data.get("window_alive_before") is True
                    and data.get("window_gone") is not True
                    and data.get("window_alive_after") is not False
                    and not data.get("pixel_changed") and not data.get("ident_changed")):
                _gw_hw = data.get("window_hwnd")
                if _gw_hw:
                    _gw_t0 = time.perf_counter()
                    while (time.perf_counter() - _gw_t0) < 0.5:
                        if not _win_alive(_gw_hw):
                            data = dict(data)
                            data["window_alive_after"] = False
                            data["window_gone"] = True
                            data["window_gone_grace_ms"] = int((time.perf_counter() - _gw_t0) * 1000)
                            break
                        time.sleep(0.015)
            _t_verb1 = time.perf_counter()
            state, fclass, info = _plan_step_verdict(st, data, rc)
            _t_step1 = time.perf_counter()
            _child_ms = (data.get("ms") if isinstance(data, dict) else None)
            if subproc and isinstance(_child_ms, int):
                # 子进程档：这一步的「自身耗时」= 子进程回执自报的 ms（它自己 main 起手到回执输出，
                # 不含解释器启动/模块导入）+ 本进程这一侧的结论判定。启动税因此不算进任何一步。
                _ms_f = float(_child_ms) + (_t_step1 - _t_verb1) * 1000.0
                _ms_scope = "child_self"
            else:
                _ms_f = (_t_step1 - _t_step0) * 1000.0
                _ms_scope = "step_wall"
            ms = int(_ms_f)   # 下取整：sum(ms) 不可能超过 elapsed_ms
            # 2026-12-12（P18 fix-3 / 复审 C1）：这一步的毫秒拆成六段，读报告的人不用猜时间花在哪。
            #   pre   置前/闸门/找元素等「动手之前」的部分（动词自己做，含 P1 的置前轮询）
            #   verb  真正调动词那一层墙钟（含上面的让步重试）
            #   guard 让步重试**等闸门**的时间（不含动词自身耗时）
            #   mark  给自己留「我刚动过」那一笔的耗时
            #   judge 判据（_plan_step_verdict）耗时
            #   tail  记账/append/循环收尾
            # 六段之和 == ms（tail 用减法配平），因此「哪一段吃掉了余量」可逐段核对。
            # 前置等待 = 动词自己回执里的 guard_ms（让位闸/置前闸/弹窗闸走完的那一段）；
            # 动作 = 动词墙钟减掉它与 plan 侧的让步等待；两者相加仍等于动词墙钟。
            try:
                _pre_ms = int((data or {}).get("guard_ms") or 0) if isinstance(data, dict) else 0
            except Exception:
                _pre_ms = 0
            _verb_wall_ms = int((_t_verb1 - _t_verb0) * 1000.0)
            if _pre_ms < 0 or _pre_ms > _verb_wall_ms:
                _pre_ms = 0
            _verb_ms = _verb_wall_ms - _pre_ms
            _judge_ms = int((_t_step1 - _t_verb1) * 1000.0)
            _guard_ms = int(_gate_wait_ms)
            _rest = ms - _pre_ms - _verb_ms - _judge_ms
            if _rest < 0:
                _rest = 0
            _mark_ms = 0
            _step_ms = {"pre": _pre_ms, "verb": _verb_ms, "guard": _guard_ms,
                        "mark": _mark_ms, "judge": _judge_ms,
                        "tail": max(0, _rest - _guard_ms - _mark_ms)}
            plan_states.append(state)
            _why = str(info.get("why") or "")[:160]
            results.append({"step": i + 1, "verb": verb, "ok": state == "true", "state": state,
                            "ms": ms, "ms_scope": _ms_scope, "why": _why,
                            "asserts": info.get("expect_results") or [],
                            # 2026-12-12（P18 spec ②）：spec 里点名的字段名是 expect_results，
                            # asserts 是同一份东西的旧名。两个键都给，读回执的人不必猜。
                            "expect_results": info.get("expect_results") or [],
                            "failure_class": fclass, "out": out[-800:],
                            # 2026-12-12（P18 fix-3 / 复审 C1）：步内分项 + 让步重试读数
                            "step_ms": _step_ms, "gate_wait_ms": _guard_ms,
                            "gate_tries": _gate_tries, "own_mark_at": _own_at})
            mark(u"步骤%d\u00b7%s" % (i + 1, verb), state == "true", why=_why or None)
            if state != "true":
                failed_at, failed_state, failure_class = i + 1, state, fclass
                if not keep:
                    stopped_at = i + 1
                    break
        # 2026-12-12（P18 spec ③）：失败即停以后，**没跑的步也要有占位结果**。
        # 改前 break 就完事，回执只剩 ran 条：读的人无法区分「第 4 步跑了没通过」和
        # 「第 4 步压根没跑」。占位口径：state 记 "skipped"（spec ③ 点名的字面值；
        # 「没跑」与「跑了但判不了」是两件事，后者才叫 unknown），skipped:true 同义复用，
        # ms=0 / out="" 是实测值（真的没花时间、真的一句输出都没有）。
        for _i_s in idxs[len(results):]:
            _stx = steps[_i_s] if isinstance(steps[_i_s], dict) else {}
            results.append({"step": _i_s + 1,
                            "verb": str(_stx.get("verb") or _stx.get("do") or ""),
                            "ok": False, "state": "skipped", "skipped": True, "ms": 0,
                            "why": "前一步没通过，本步没跑（skipped）",
                            "asserts": [], "expect_results": [],
                            "failure_class": None, "out": ""})
            plan_states.append("skipped")
        _t_loop1 = time.perf_counter()
        # 2026-12-12（P18 fix-1 / 复审 C1）：耗时口径四个数，各打各的点，互不派生。
        #   sum_ms         = results[].ms 之和（每步只算自己，见循环里的注释）
        #   elapsed_ms     = 步循环真实墙钟（plan loop 的 perf_counter 前后两点，**不是**别的动词
        #                    回执里那个从 main 起手算的 elapsed_ms——口径写在 elapsed_scope 里）
        #   unaccounted_ms = elapsed_ms - sum_ms：步间记账/循环开销；子进程档还会装下每步的启动税
        #   plan_ms        = 整个 run 分支（读盘 + 循环 + 组装回执）的墙钟
        # 不等式 sum_ms <= elapsed_ms 由「逐步下取整 + 总计上取整」保证，同时它是可被推翻的：
        # 只要每步的开销长在步外面（起子进程），unaccounted_ms 立刻 >100ms。
        sum_ms = sum(int(r.get("ms") or 0) for r in results)
        elapsed_ms = int((_t_loop1 - _t_loop0) * 1000 + 0.999)
        unaccounted_ms = elapsed_ms - sum_ms
        wall_ms = elapsed_ms   # 旧名保留：改前 wall_ms 与 elapsed_ms 同源，现在仍是同一个数
        plan_ms = int((time.perf_counter() - t_plan) * 1000 + 0.999)
        total_ms = sum_ms
        passed = sum(1 for r in results if r["state"] == "true")
        unknown_n = sum(1 for r in results if r["state"] == "unknown")
        # skipped_n 现在从占位结果里数：真的跑过的条数 = 全部结果 - 跳过的
        skipped_n = sum(1 for r in results if r.get("skipped") is True)
        ran_n = len(results) - skipped_n
        # unknown 不算通过：只要有一条不是 true，这条计划就不算过
        allok = all(r["state"] == "true" for r in results) and skipped_n == 0
        try:
            plan_untouched = os.path.getmtime(path) == plan_mtime and os.path.getsize(path) == plan_size
        except Exception:
            plan_untouched = False
        out_receipt = {"ok": allok, "name": name, "steps": len(steps), "ran": ran_n,
                       "passed": passed, "unknown_n": unknown_n, "skipped_n": skipped_n,
                       "dry": dry, "subproc": subproc, "sum_ms": sum_ms,
                       "elapsed_ms": elapsed_ms, "elapsed_scope": "plan_loop_wall",
                       "unaccounted_ms": unaccounted_ms,
                       "ms_scope": ("child_self" if subproc else "step_wall"),
                       "wall_ms": wall_ms, "plan_ms": plan_ms, "read_ms": read_ms,
                       "plan_states": plan_states, "plan_untouched": plan_untouched,
                       "results": results}
        if failed_at is not None:
            out_receipt.update({"failed_at": failed_at, "failed_state": failed_state,
                                "failure_class": failure_class})
        if stopped_at is not None:
            out_receipt["stopped_at"] = stopped_at
        return (0 if allok else 1), json.dumps(out_receipt, ensure_ascii=False)
    return 2, json.dumps({"ok": False, "why": "未知 plan 子命令：%s（list/show/save/run/step）" % sub}, ensure_ascii=False)


def _run_argv(argv, timeout=None, raise_timeout=False):
    """跑一个外部命令的唯一出口：编码 / errors / env / creationflags 只在这里定一次。

    债 core-subprocess-inline-runs（2026-12-14）：`run_py` / `run_ps` 之外还有三处内联
    `subprocess.run`（步执行、查规则、隔离单步），参数看着像但各写一遍——以后要改
    encoding 或 creationflags，得记得改四处。现在全部走这里。

    raise_timeout=False（默认）时超时不抛，回一个 rc=1 + "timeout" 的 CompletedProcess，
    省得每个调用方都要写一层 try；需要按「超时」给不同回执的调用方传 True，自己 catch。
    """
    kw = dict(capture_output=True, text=True, encoding="utf-8", errors="replace",
              env=ENV, creationflags=NO_WIN)
    if timeout is not None:
        kw["timeout"] = timeout
    try:
        return subprocess.run(argv, **kw)
    except subprocess.TimeoutExpired:
        if raise_timeout:
            raise
        return subprocess.CompletedProcess(argv, 1, "", "timeout")


def run_py(script, *args, timeout=300):
    # review-13：调用方把 arg() 的 None 直接拼进来时，list2cmdline 会抛 TypeError
    # （learn --dry 就是这条）。统一在唯一出口滤掉 None，调用方不必各自记得。
    _argv = [str(a) for a in args if a is not None]
    r = _run_argv([PY, os.path.join(HERE, script)] + _argv, timeout=timeout)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()

def run_ps(*args, timeout=120):
    r = _run_argv(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "动作.ps1")] + list(args),
                  timeout=timeout)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()

# 2026-11-24：动作层本地化。动作.ps1 每次要起 pwsh(≈370ms) + Add-Type 编译 C#(≈700ms) + 两次 python(≈210ms)，
# 点一下 1.2 秒以上。动作_本地.py 用 ctypes 直接调 user32，同一套参数、同样一行 JSON；规则/让位闸仍在这里先过。
# 老路径保留：SPINE_MOTOR=ps 环境变量或 --ps-motor 参数。实测见 维护日志/2026-11-24-脊髓本地动作层.md。
_SPINE_MOTOR = None

# 2026-11-24 加固②：注入前最后一刻再查一次 STOP。
# main() 入口那次检查挡不住「查完之后、真正注入之前」这一瞬（例如 --careful 先跑 dry、或长序列中间踩刹车）。
# run_motor 是所有动作的唯一收口，所以在这里再查：命中就返回 3 + 结构化 stopped，一个 Win32 调用都不发。
STOPF = os.path.join(HERE, "STOP")
# ===== 2026-12-11 fix-core-1（B3）：动词唯一常量表 =====
# 为什么有这张表：以前「哪些动词会动手」这件事有七份手抄名单（MOTOR_MOVING / OWNER_MOVING /
# _GATE_ACTIONS / _GATE_KEY_ACTIONS / STOP 集合 / act_map 规则映射 / _VERBS_QUICK），加一个动词
# 要记得改七处，漏一处就是静默漂移（STOP 曾漏 move、_VERBS_QUICK 漏 os/verbs/window…7 个）。
# 现在只维护这一张表，七处全部从它派生；_caps_scan 的 ast 扫描改成校验器（与 dispatch=True 的
# 键集合不一致就报错并列出差异）。静态用例：测试_闸与清单单一来源.py。
# 每行的字段：
#   motor    动键鼠（MOTOR_MOVING：注入前要再查一次 STOP、归属守卫用）
#   owner    要占窗口（OWNER_MOVING：动作前查窗口归属），当前与 motor 同集
#   gate     进哪一类提权闸："click"=鼠标类（按落点反查）/"key"=键盘类（按焦点）/"None"=不进闸
#   quick    进 --help / 未知动词回执里的动词清单（_VERBS_QUICK）
#   stop     STOP 文件存在时在 CLI 层就拒（_STOP_VERBS）
#   rule     规则映射 check_rules 的类别（_RULE_MAP），None=不查规则
#   dispatch _main_impl 里有 cmd 分支（_caps_scan 用它校验，move/seq 这类不是 CLI 动词的填 False）
_VERB_TABLE = {
    "status"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "see"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": "click", "dispatch": True},
    "windows"         : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "find"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "act"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "click"           : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": "click", "dispatch": True},
    "rclick"          : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": None, "dispatch": True},
    "dbl"             : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": None, "dispatch": True},
    "hover"           : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": None, "dispatch": True},
    "drag"            : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": None, "dispatch": True},
    "type"            : {"motor": True, "owner": True, "gate": "key", "quick": True, "stop": True, "rule": "type", "dispatch": True},
    "key"             : {"motor": True, "owner": True, "gate": "key", "quick": True, "stop": True, "rule": "type", "dispatch": True},
    "scroll"          : {"motor": True, "owner": True, "gate": "click", "quick": True, "stop": True, "rule": "click", "dispatch": True},
    "settext"         : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "text"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "verify"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "wait"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "observe"         : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "elements"        : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "icons"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "learn"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": True, "rule": "click", "dispatch": True},
    "popups"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "plan"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "ops"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": True, "rule": None, "dispatch": True},
    "sheet"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "macro"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "arc"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": True, "rule": None, "dispatch": True},
    "go"              : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "msg"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": True, "rule": None, "dispatch": True},
    "ledger"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "gate"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "selfcheck"       : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "lessons"         : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "vitals"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "models"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "region"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "preflight"       : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "focus"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": True, "rule": None, "dispatch": True},
    "record"          : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "menu"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "task"            : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "ps"              : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "sense"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "lease"           : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},
    "mem"             : {"motor": False, "owner": False, "gate": None, "quick": True, "stop": False, "rule": None, "dispatch": True},  # 2026-12-11 fix-core-4：任务工作记忆（12-09 回归恢复；管理动词，不动键鼠）
    "os"              : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "verbs"           : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "window"          : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "list-windows"    : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "pixeldiff"       : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "pixel"           : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "menupath"        : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": False, "rule": None, "dispatch": True},
    "move"            : {"motor": True, "owner": True, "gate": "click", "quick": False, "stop": False, "rule": None, "dispatch": False},
    "seq"             : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": True, "rule": None, "dispatch": False},
    "scroll_bottom"   : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": True, "rule": None, "dispatch": False},
    "focus_input"     : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": True, "rule": None, "dispatch": False},
    "cleanup_edge"    : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": True, "rule": None, "dispatch": False},
    "maximize_active" : {"motor": False, "owner": False, "gate": None, "quick": False, "stop": True, "rule": None, "dispatch": False},
}


def _verbs_where(**kw):
    """按 _VERB_TABLE 的字段筛动词（保持表内顺序）。七份名单的派生都走这里，别再手抄。"""
    return tuple(v for v, s in _VERB_TABLE.items()
                 if all(s.get(k) == val for k, val in kw.items()))


MOTOR_MOVING = _verbs_where(motor=True)
OWNER_MOVING = _verbs_where(owner=True)
_STOP_VERBS = frozenset(_verbs_where(stop=True))
_RULE_MAP = {v: s["rule"] for v, s in _VERB_TABLE.items() if s.get("rule")}
_VERBS_QUICK = [v for v, s in _VERB_TABLE.items() if s.get("quick")]


def _全局帮助底本():
    """没给动词时（`--help"`）的底本。改前这些字面量写在 `_main_impl` 的分支里，
    现在只此一份：`_verb_help("")` 与 `_main_impl` 的 `--help/help/?` 分支都用它。"""
    return {
        "ok": True, "help": True,
        "verbs": _VERBS_QUICK,
        "how": "每个动词都支持 python 脊髓统.py <动词> --help（参数白名单见各动词）",
        "examples": ["windows", "find --name 新会话 --window \"DeepSeek Harness\"",
                     "find --text 保存 --window 记事本（--text 是 --name 的别名）",
                     "act --name 新会话 --window \"DeepSeek Harness\"",
                     "drag --from 100,100 --to 400,300 --window 记事本",
                     "record --action start",
                     "macro learn --name 演示宏",
                     "macro --name 演示宏 --dry",
                     "see --kind overlay",
                     "task submit steps.json --task TASK_ID（submit/status/resume）"],
    }
_VERB_DISPATCH = frozenset(_verbs_where(dispatch=True))


def stop_exists():
    return os.path.exists(STOPF)


def _motor_action(args):
    for i, a in enumerate(args):
        if a == "-Action" and i + 1 < len(args):
            return str(args[i + 1])
    return ""


# ==== t30：动作前查窗口归属（谁的窗口谁在用）====
# 归属表由 反射服务.py 的 /claim 维护；这里只读 + 给自己续期。
# 规矩：目标 hwnd 被「别的 owner」占着且没过期 -> rc=7，一个 Win32 调用都不发。
# 2026-12-13 修 core-owner-table-two-impls：读-改-写整段搬进 归属.py（跨进程锁 + 唯一临时名 + 原子替换）。
# 改前这里是无锁裸 dict 的读-改-写，异常静默 pass —— 与 反射服务 那份并发时互相覆盖，丢归属与续期。
# 下面函数名/签名/返回形状全部保留为薄包装，调用点不用动。
import 归属 as _OWN  # noqa: E402

OWNERF = os.path.join(HERE, "脊髓归属.json")
OWNER_TTL = _OWN.TTL_DEFAULT_S   # 120s，唯一定义在 归属.TTL_DEFAULT_S


def _owner_dead_keep(e):
    return _OWN.dead_keep(e)

# 2026-12-11 fix-core-1（B3）：OWNER_MOVING 已并入顶部 _VERB_TABLE，由 owner=True 派生（见 MOTOR_MOVING 上方）。
_DRY_OB = None   # t31（P1）：--dry 时探到的归属冲突，塞进回执让排练看得见锁


def _owner_name():
    """t30：调用方零负担——不传 owner 也能用。
    优先 env SPINE_OWNER，再 --owner，再「会话-<session id 后 6 位>」，最后「pid-<pid>」。"""
    # t31（P2）：顺序 env SPINE_OWNER → --owner → DSH_SESSION_ID（会话-后6位）→ SPINE_PARENT_ID → pid-<pid>。
    # DSH 里 DSH_SESSION_ID 常常是空的：跨会话协作必须显式 --owner，否则锁记不住人（文档第 10 节写死）。
    for v in ((os.environ.get("SPINE_OWNER") or "").strip(), str(arg("--owner", "") or "").strip()):
        if v:
            return v
    sid = (os.environ.get("DSH_SESSION_ID") or "").strip()
    if sid:
        return "会话-" + sid[-6:]
    par = (os.environ.get("SPINE_PARENT_ID") or "").strip()
    if par:
        return par
    return "pid-%d" % os.getpid()


def _owner_load():
    """兼容旧调用：返回裸窗口字典 {hwnd: entry}（读不出=空 dict）。要三态用 _owner_load_ex。"""
    return _OWN.load(OWNERF)["windows"]


def _owner_load_ex():
    """-> ({"windows": {...}}|None, state)，state ∈ ok/missing/bad。"""
    return _OWN.load_ex(OWNERF)


def _owner_save(w):
    """-> (ok, why)。改前是静默 pass，写不进也当成功。"""
    return _OWN.save(w, OWNERF)


def _owner_live(e, now=None):
    return _OWN.live(e, now)


def _owner_claim(owner, hwnd, task="", ttl=OWNER_TTL):
    """原子 claim/续期 -> (ok, info)。成功就是「表里现在这条是我的」，不会有旧快照覆盖。"""
    return _OWN.claim(owner, hwnd, task=task, ttl=ttl, file=OWNERF)


def _owner_log(line):
    """归属相关的追加日志（best-effort：写日志失败不影响判据，也不会被当成动作成功）。"""
    try:
        日志.append(line)
    except Exception:
        pass


def _owner_fg():
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _owner_hwnd_detail(w=None, windows=None):
    """--window 片段 -> (hwnd, how)；单一实现：租约.resolve_window（归一口径的唯一一份）。

    2026-12-13（core-window-identity-three-ways / P1）：这里原来是「_win_list 精筛 + 精确标题优先
    + 否则取第一条」。_win_list 自己是裸 substring，于是同一扇窗在归属守卫、/claim、租约里
    是三套判定。现在改成调同一个 resolve_window：
      how=exact 是原来的「精确标题优先」那一档（保留为第一档 —— resolve_window 里也是 tier1）；
      how=norm / bounded 补齐「`*未保存` 归一化后相等」「`abc` 是 `abc - Notepad` 的词边界片段」；
      how=ambiguous 说明多扇窗都对得上 —— **不取第一条**，调用方（_owner_guard/_owner_peek）明确报歧义。
    参数 w/windows 只为可测：w 不给就读 --window，windows 不给就现枚举整张窗口表。
    """
    if w is None:
        w = str(arg("--window", "") or "").strip()
    else:
        w = str(w or "").strip()
    if not w or w.lower() == "@fg":
        return _owner_fg(), "fg"
    try:
        import 租约 as _L
    except Exception:
        return 0, "no_lease"          # 租约模块不在就退「不拦」，与 反射服务 的降级口径一致
    if windows is None:
        windows = _win_all()
    try:
        return _L.resolve_window(w, windows)
    except Exception:
        return 0, "error"


def _owner_hwnd():
    """--window 片段（或 @fg/未给）-> hwnd；找不到/有歧义返回 0（0 就不拦，交给后面的窗口守卫）"""
    return _owner_hwnd_detail()[0]


def _owner_ambig_why(w):
    """歧义时给候选标题，别只说「有歧义」——调用方写全标题就能唯一命中。"""
    try:
        import 租约 as _L
        wins = _win_all()
        cand = [str(t) for _h, t in wins if _L.bounded_in(w, t)]
        cand = cand[:5] + (["…共 %d 扇" % len(cand)] if len(cand) > 5 else [])
        return "；候选：" + " / ".join(cand) if cand else ""
    except Exception:
        return ""


def _owner_guard(verb):
    """被别的存活 owner 占着 -> 返回拒绝 dict（rc=7）；否则 None（自己占则续期）"""
    hwnd, how = _owner_hwnd_detail()
    if how == "ambiguous":
        # 2026-12-13：歧义不再「取第一条」往下走——取第一条＝把别的窗当成目标动的，
        # 正是这条债要断掉的行为。明确拒绝，让调用方把 --window 写到能唯一命中。
        w = str(arg("--window", "") or "")
        return {"ok": False, "code": "window_ambiguous", "window": w, "how": how, "moved": False,
                "why": "标题有歧义（多扇窗都对得上，未取第一条）：「%s」%s" % (w, _owner_ambig_why(w)),
                "hint": "把 --window 写成全标题（窗口列表：python 脊髓统.py win list）"}
    if not hwnd:
        return None
    w = _owner_load()
    e = w.get(str(hwnd))
    if not _owner_live(e):
        return None
    owner = _owner_name()
    if owner and str(e.get("owner")) == owner:
        # 2026-12-13：续期走原子 claim（读-判-写在同一把跨进程锁里），
        # 改前是「拿旧快照只改 at 再整表覆盖」——正是丢续期的那一手。
        _ok, _info = _owner_claim(owner, hwnd, task=str(e.get("task") or ""),
                                  ttl=int(float(e.get("ttl") or OWNER_TTL)))
        if not _ok:
            _owner_log("OWNER-RENEW-FAIL %s hwnd=%s code=%s why=%s"
                       % (verb, hwnd, _info.get("code"), _info.get("why")))
        return None
    now = time.time()
    remain = max(0, int(float(e.get("ttl") or OWNER_TTL) - (now - float(e.get("at") or 0))))
    try:
        日志.append("OWNER-BLOCK %s hwnd=%s owner=%s 剩%ds"
                  % (verb, hwnd, e.get("owner"), remain))
    except Exception:
        pass
    # 2026-12-13：唯一构造器。why 交给 锁回执 统一生成（站点只剩 hint 里的自家话术），
    # 否则「同一扇窗被同一个人占着」在 7 个入口会给出 7 种 why，调用方没法比。
    # code/owner/hwnd/remaining_s/moved 作扩展原样保留：反射表._has_owner_busy 读的就是 code。
    return _锁.锁被占(
        _锁坐(verb), 准谁=e.get("owner"), 等多久可再试=int(remain) * 1000,
        被占的东西="窗口 hwnd=%s" % hwnd,
        code="owner_busy", owner=e.get("owner"), hwnd=hwnd, remaining_s=remain,
        moved=False,
        hint="要排队请用 POST /task；叫它的会话 /release，或等 ttl 过期；归属表：" + OWNERF)


def _owner_peek(verb):
    """t31（P1）：排练（--dry）看得见锁——不 claim、不续期、不拦，只回报冲突。"""
    hwnd, how = _owner_hwnd_detail()      # 2026-12-13：与 _owner_guard 同一份 resolve_window
    if how == "ambiguous":
        w = str(arg("--window", "") or "")
        return {"code": "window_ambiguous", "window": w, "how": how,
                "why": "标题有歧义（多扇窗都对得上，未取第一条）：「%s」%s" % (w, _owner_ambig_why(w))}
    if not hwnd:
        return None
    me = _owner_name()
    e, _st = _OWN.peek(hwnd, owner=me, file=OWNERF)
    if not e:
        return None
    remain = max(0, int(float(e.get("ttl") or OWNER_TTL) - (time.time() - float(e.get("at") or 0))))
    # 2026-12-13：排练看见的冲突也用同一个构造 —— 只塞进回执的 owner_busy 子键，不改 --dry 自己的 ok。
    return _锁.锁被占(
        _锁坐(verb), 准谁=e.get("owner"), 等多久可再试=int(remain) * 1000,
        被占的东西="窗口 hwnd=%s" % hwnd,
        owner=e.get("owner"), remaining_s=remain, hwnd=hwnd, dry=True,
        hint="排练看见的是冲突，不是拒绝；真动作会被挡")


# 2026-12-06 fix-3（C1）：鼠标/键盘的**唯一**派发口。
# 结构上不让「某条路径忘了过提权闸」再发生：真正发输入的原函数改名 _run_motor_raw（私有），
# 公开入口只剩 run_motor —— 它自己先把目标进程查出来、过 gate_before_motor，命中就一个字节都不发。
# 静态用例 测试_闸门结构.py 扫全仓：除定义本身与 run_motor 内部，_run_motor_raw( 必须零命中。
# 2026-12-06 fix-4（C1）：闸按**输入类别**穷举，不再「想到哪个补哪个」——
# round2 漏 act、round3 漏 hover、这轮漏 type/key，同一类错连漏三次，所以改结构：
#   1) 动鼠标（_GATE_ACTIONS）：目标窗口按**落点**反查；
#   2) 动键盘（_GATE_KEY_ACTIONS）：目标窗口按**焦点**算（显式 -Hwnd，否则前台窗口）；
#   3) 不动（_MOTOR_NO_GATE）：没有任何键鼠输入，不进闸。
# 新增动词必须先落进其中一类；测试_闸门结构.py 会断言 MOTOR_MOVING 的每个动词都被前两类覆盖。
# 2026-12-11 fix-core-1（B3）：这两份名单也并进 _VERB_TABLE 了——gate="click" 派生鼠标类，
# gate="key" 派生键盘类。新增动作先填表，别再在这里补字面量。
_GATE_ACTIONS = _verbs_where(gate="click")
_GATE_KEY_ACTIONS = _verbs_where(gate="key")
_MOTOR_NO_GATE = ("probe", "ping", "lock", "unlock", "stop")   # 不产生输入的动作，不进闸


def _motor_arg(args, name):
    """从动作层参数里取一个开关的值（-X 120 这种写法）。没给返回空串。"""
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return str(args[i + 1])
    return ""


def _motor_xy(args):
    """这次动作的落点：-X/-Y 优先；没给坐标就用当前光标（滚轮/移动就是落在光标处）。"""
    _x, _y = _motor_arg(args, "-X"), _motor_arg(args, "-Y")
    try:
        if _x != "" and _y != "":
            return int(_x), int(_y)
    except Exception:
        pass
    try:
        _c = _cursor_pos()
        if _c:
            return int(_c[0]), int(_c[1])
    except Exception:
        pass
    return None, None


def _motor_gate_hwnd(args, x, y):
    """闸的目标窗口：调用方给的 -Hwnd 优先，否则按落点反查（反查不到就 0＝没有可判的进程）。

    故意不退回「前台窗口」：那是上一版漏 hover 的形状（把没有目标的情况算到前台头上），
    也会让「往空桌面移光标」被前台里某个提权窗口误拦。
    """
    _h = _motor_arg(args, "-Hwnd") or _motor_arg(args, "--hwnd")
    try:
        if _h:
            return int(_h, 0)
    except Exception:
        pass
    if x is not None and y is not None:
        try:
            return int(window_at(int(x), int(y))[0] or 0)
        except Exception:
            return -1   # 2026-12-06 compat C3：反查炸了不是「没目标」，是「判不出」，调用方要拒
    return 0


def _motor_key_gate_hwnd(args):
    """键盘类动作（type / key）的闸目标窗口：显式 -Hwnd 优先，否则当前前台窗口。

    为什么不能按光标反查：key/type 送进的是**焦点**窗口，不是鼠标底下那个；
    光标停在桌面、焦点在记事本时，按光标判会判错进程（round3 漏 hover 的同型错误）。
    """
    _h = _motor_arg(args, "-Hwnd") or _motor_arg(args, "--hwnd")
    try:
        if _h:
            return int(_h, 0)
    except Exception:
        pass
    try:
        return int(_fg_hwnd() or 0)
    except Exception:
        return 0


def _no_target_receipt(why):
    """键盘类定位不到焦点窗口时的拒绝回执（fix-5/C3：这条路一个键都不发）。"""
    return {"ok": False, "need_user": True, "reason": "no_target_window",
            "why": why, "gate_target": "none"}


def _gate_mouse(action, args):
    """鼠标类过闸（fix-5/C3）：先按落点反查「谁会吃这份输入」，再比完整性。

    闸调用在函数体顶层、不在任何条件分支里——fix-4 那种 `if _hw:` 门控（取不到窗口
    就一次闸都不做、直接派发）由 测试_闸门结构.py --mode static 用 AST 深度断言挡住。
    落点没有窗口（桌面/空处）：闸照样被调用一次，结论记成 gate_target="none"，
    因为那个点没有任何进程会收到输入；这条口径写在 兼容矩阵「未过闸入口」段。
    """
    _x, _y = _motor_xy(args)
    _hw = _motor_gate_hwnd(args, _x, _y)
    if _hw == -1:
        # 2026-12-06 compat C3：落点反查出异常时拒绝（不是「没有目标」，是「判不出目标」）。
        return ({"ok": False, "need_user": True, "reason": "gate_unavailable",
                 "why": "落点反查目标窗口时出错：判不出目标进程，已拒绝、未派发",
                 "gate_target": "error"},
                "error")
    return (gate_before_motor(action, None, _x, _y,
                              hwnd=(_hw or None), fg_fallback=False),
            (("hwnd:%d" % _hw) if _hw else "none"))


def _gate_key(action, args):
    """键盘类过闸（fix-5/C3）：目标窗口按焦点算（显式 -Hwnd，否则前台）。

    解析不到目标 → 早退成「无目标」拒绝回执，一个键都不发（判不了就不动，不沉默）。
    这是早退，不是给闸加门控：闸调用仍在函数体顶层。
    """
    _hw = _motor_key_gate_hwnd(args)
    if not _hw:
        return _no_target_receipt(
            "键盘动作定位不到目标窗口（没给 -Hwnd、也没有前台窗口），判不了目标进程完整性；"
            "已拒绝、一个键都没发"), "none"
    return gate_before_motor(action, None, None, None, hwnd=_hw), ("hwnd:%d" % _hw)


def gate_decision(action, args=()):
    """派发前的**唯一**闸决策（fix-5/C3）：返回 (拒绝回执或 None, gate_target)。

    不可绕过：run_motor 在调 _run_motor_raw 之前无条件调本函数；本函数里没有任何
    「有目标才做闸」的分支——鼠标支无论解析到没有，都调用一次 gate_before_motor。
    """
    if action in _GATE_ACTIONS:
        return _gate_mouse(action, args)
    if action in _GATE_KEY_ACTIONS:
        return _gate_key(action, args)
    return None, "none"


def _gate_refusal(action, g, args, target):
    """统一拒绝出口（fix-5/C1）：字段一律由闸给，调用方原样透出，不许重包装。"""
    _d = dict(g or {})
    _x = _y = None
    if action in _GATE_ACTIONS:
        _x, _y = _motor_xy(args)
    _d.update({"ok": False, "action": action, "moved": False, "step": "gate",
               "state": "refused", "need_user": True, "gate_target": target,
               "at": ([int(_x), int(_y)] if (_x is not None and _y is not None) else None)})
    _d.setdefault("reason", "elevated_target")
    _d.setdefault("why", "目标进程权限高于本进程，UIPI 会挡输入；已拒绝、未动鼠标")
    try:
        日志.append("MOTOR-GATE %s 拒绝（%s target=%s）"
                  % (action, _d.get("reason") or "elevated_target", target))
    except Exception:
        pass
    return 2, json.dumps(_d, ensure_ascii=False)


def _stamp_gate_target(rc, out, target):
    """把闸的判定目标写进回执（fix-5/C3）：只有「无目标」这种放行才留痕。"""
    if target != "none":
        return rc, out
    try:
        _d = json.loads(out)
    except Exception:
        return rc, out
    if isinstance(_d, dict) and "gate_target" not in _d:
        _d["gate_target"] = "none"
        _d.setdefault("gate_note", "落点没有窗口：本次没有可判的目标进程（已记录，没假装判过）")
        return rc, json.dumps(_d, ensure_ascii=False)
    return rc, out


def run_motor(*args, timeout=120):
    """公开入口：先**无条件**过闸（fix-5/C3），再过 STOP，再交给 _run_motor_raw 派发。

    闸按输入类别走两条路，两条都不可跳过：
    · 鼠标类（_GATE_ACTIONS）：落点 → 窗口 → 比完整性；落点没有窗口也照样调一次闸，
      结论记 gate_target="none"，不派发「一次都没判」的输入；
    · 键盘类（_GATE_KEY_ACTIONS）：焦点窗口（-Hwnd 或前台）→ 比完整性，
      定位不到目标就**拒绝并报 need_user**，一个键都不发（判不了就不动）。
    """
    _act = _motor_action(args)
    _gt0 = time.time()
    _g, _g_target = gate_decision(_act, args)
    # 事件流 gate：这是「闸出结论」的唯一处。拒没拒、判的是谁、判了多久，只在这记一笔。
    try:
        _ev_note_gate(_g, _g_target, _gt0)
    except Exception:
        pass
    if _g:
        return _gate_refusal(_act, _g, args, _g_target)
    rc, out = _run_motor_raw(*args, timeout=timeout)
    return _stamp_gate_target(rc, out, _g_target)


def _run_motor_raw(*args, timeout=120):
    """真正派发（私有）：所有调用方都必须经 run_motor 进来，别直接调这里。"""
    _act = _motor_action(args)
    if _act in MOTOR_MOVING and stop_exists():
        _sb = json.dumps({"ok": False, "stopped": True, "action": _act, "motor": "stop-check",
                          "why": "STOP 文件存在（注入前最后一次检查，run_motor 拦下）",
                          "moved": False, "stop_file": STOPF}, ensure_ascii=False)
        try:
            日志.append("MOTOR-STOP " + _act + "（注入前检查）")
        except Exception:
            pass
        return 3, _sb
    if os.environ.get("SPINE_MOTOR") == "ps" or has("--ps-motor"):
        return run_ps(*args)
    global _SPINE_MOTOR
    if _SPINE_MOTOR is None:
        try:
            _m = _load_sibling("动作_本地.py", "spine_motor")
            _SPINE_MOTOR = _m
        except Exception as _e:
            _SPINE_MOTOR = False
            try:
                with open(os.path.join(HERE, "脊髓统-异常.log"), "a", encoding="utf-8") as _lf:
                    _lf.write("%s 本地动作层加载失败，退回 动作.ps1: %s\n"
                              % (time.strftime("%Y-%m-%d %H:%M:%S"), str(_e)[:200]))
            except Exception:
                pass
    if not _SPINE_MOTOR:
        return run_ps(*args)
    try:
        return _SPINE_MOTOR.run_cli(list(args))
    except Exception as _e:
        return 1, json.dumps({"ok": False, "why": "本地动作层异常：%s" % str(_e)[:200]}, ensure_ascii=False)

# 两种模式：fast=无脑快路（可逆、低风险）；careful=认真慢路（不可逆、对外）
# 规矩：对外发布/删东西/动账号/写文件 → 必须 careful；其余默认 fast
MODE = "careful" if _VP.有("careful") else ("fast" if _VP.有("fast") else "fast")

# ── 参数读取（2026-12-13 core-argv-side-parsers：唯一解析入口）──────────────────
# 以前这里是两条裸扫描：
#     return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
#     return flag in sys.argv
# 问题不在"能不能读到"，在**读得太宽**：`list.index` 不分这个 token 是旗标还是别人的值，
# 于是 `type --text --json` 里的 `--json` 既被当成要打的字、又被当成全局开关（改前实测
# would_type="--json" chars=6 且 folded=false），一个 token 被解释两次。
# 现在一律问 _VP（动词参数.py）：一次扫描成一个视图，`--k=v` 也认，标记过 -- 之后不再当旗标。
# 调用签名一字未改（`arg("--window", "")` / `has("--dry")`），所以 196+106 个调用点不动。
def _load_sibling(rel, mod_name=None):
    """动态加载同目录兄弟模块——**唯一实现**（2026-12-14 债 core-dynamic-sibling-loads）。

    原先本文件里这段样板出现 11 次（spec_from_file_location + module_from_spec +
    exec_module），各处 mod_name、异常处理、是否缓存都不一样，改一处忘一处。
    现在只留这一个函数：`rel` 是相对 HERE 的文件名（也可传绝对路径），`mod_name`
    只是给 traceback 看的（默认由文件名派生）。**缓存不在这里做**——需要缓存/热载的
    调用方（脊髓教训 60s、动作_本地 一次、判据验收 按 mtime、目标 sys.modules）各自
    保留原来的那份缓存判断，这里只管「把文件变成模块」。
    """
    import importlib.util as _iu
    fp = rel if os.path.isabs(rel) else os.path.join(HERE, rel)
    name = mod_name or ("_spine_" + os.path.basename(fp).replace(".", "_"))
    spec = _iu.spec_from_file_location(name, fp)
    if spec is None or spec.loader is None:
        raise ImportError("加载不了兄弟模块：%s" % fp)
    m = _iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _argname(name):
    return name[2:] if isinstance(name, str) and name.startswith("--") else name

def arg(name, default=None):
    return _VP.取值(_argname(name), default)

def has(flag): return _VP.有(_argname(flag))

def _pos_first(default=""):
    """动词后面第一个位置参数（不是旗标、也不是旗标的值）。以前各动词自己是
    `sys.argv[2] if not sys.argv[2].startswith("--")`，一旦前面插了旗标就取错。"""
    got = _VP.解析().位置()
    return got[0] if got else default

# ── 参数闸（2026-12-11，节点 b2b2afe9「每个动词自报签名与回执字段」）────────────────
# 以前 arg() 不校验多余参数：写错一个 --byy 会被静默吞掉、命令照跑（find 2026-11-25 的坑，
# 当时只给 find 单独补了白名单）。这里把同一个闸上升为平台行为：**每个动词只接受下表登记的
# 参数 + 通用旗标**，其余 --xxx 在 parse 阶段 rc=2 拒绝，一行代码都不往下走。
#
# 为什么是字面量而不是 import 能力表：能力表 import 一次 ≈39ms（动词来源 ast 解析占大头），
# 而 CLI 基线 status 才 355ms——热路径上不值得每次付。表与 能力表.params 的一致性由
# 测试_动词自描述.py 双向核对（本表 == 能力表.params；闸真在拦；删一项必变红）。
_UNIVERSAL_ARGS = frozenset({
    # 平台层对所有动词都认的旗标（出处：main() / _fold_receipt / _handle_apply / _lease_precheck /
    # check_rules / trace_begin / fail_snap / _allow_now_reason 都直接读它们）：
    # 回执形态（full/json/receipt）、干跑与模式（dry/careful/fast）、句柄与租约（handle/refind/
    # lease-id）、窗口与规则（window/tpl/interface/kind）、审计（reason/trace-parent/no-snap/parse-only）。
    "careful", "fast", "dry", "full", "json", "receipt", "handle", "interface", "kind",
    "lease-id", "refind", "tpl", "window", "reason", "trace-parent", "no-snap", "parse-only",
                  "help",  # 2026-12-11：see/verbs 都写 `--help`，属全局约定
    # 2026-12-11 review-1 C2：owner 由 _owner_name() 读、_owner_guard() 对**所有** OWNER_MOVING
    # 动词调用（8792），allow-now 由 _allow_now_reason() 读；它们不是某个动词的私有参数。
    # 漏登记的后果是真的回归：hover/drag/key/scroll --owner 被闸判 rc=2（既有一句话上手文档
    # 第 53 行要求跨会话显式 --owner）。
    "owner", "allow-now",
    # 2026-12-11 review-2 C1：这 7 个旗标的读取点不在任何单个 cmd 分支里，而在共享执行器/守卫层
    # （guard_common 3507/3568 读 dismiss/strict-type；ps-motor 1000 由动作层统一读；cap/thr 4047
    # 是 pixeldiff/pixel 的容差；retry 5616 是 drag/click 的重试；budget-ms 7083 是 find 的每步预算）。
    # 漏登记的后果是既有用法被闸判 rc=2，等于改了动词执行路径——所以按性质归通用，不按动词私藏。
    "ps-motor", "dismiss", "strict-type", "cap", "thr", "retry", "budget-ms",
                  })

_VERB_ARGS = {
    "act": ("name", "window", "dry", "by", "try", "no-try", "lite", "settle", "expect", "force", "cls", "x", "y", "text"),
    "arc": ("name", "dry"),
    "click": ("x", "y", "window", "dry", "rel", "name", "selector", "by", "nth", "fuzzy", "force", "guard-same", "allow-covering", "expect", "lite", "settle", "handle", "refind", "elem-state", "no-snap", "full", "owner", "interface", "allow-repeat", "expect-build", "expect-instance", "expect-no-effect", "expect-nonce", "no-change-frames", "repeat-cap", "repeat-window"),
    "dbl": ("x", "y", "window", "dry", "rel", "allow-covering", "handle", "owner",
            "wait-effect-ms", "allow-repeat", "repeat-window", "repeat-cap"),
    "drag": ("from", "to", "x", "y", "x2", "y2", "window", "dry", "rel", "allow-covering", "handle",
             "allow-repeat", "repeat-window", "repeat-cap"),
    "elements": ("window", "hwnd", "timeout-ms", "depth"),
    "find": ("name", "text", "window", "hwnd", "by", "type", "cls", "nth", "dry", "no-write", "fuzzy", "uia-timeout", "text-timeout", "careful", "fast", "tpl", "min-score", "no-snap", "full", "pick", "deadline-ms", "timeout-find"),
    "focus": ("window", "name"),
    "gate": (),
    "go": ("page", "learn"),
    "hover": ("x", "y", "window", "dry", "rel", "allow-covering", "handle"),
    "icons": ("tag", "want", "window"),
    "key": ("keys", "key", "name", "window", "by", "dry", "handle", "fg", "ensure-edit"),
    "learn": ("tag", "index", "name", "dry"),
    "lease": ("op", "window", "owner", "task", "ttl", "lease-id", "force", "takeover"),
    "ledger": ("note", "kind", "extra"),
    "lessons": (),
    "list-windows": (),
    "macro": ("name", "id", "from", "title", "dry", "allow-write", "business", "force", "list", "risk", "set", "text"),
    "mem": ("task", "key", "keys", "kind", "value", "src", "stats", "write", "since", "limit", "cursor", "full"),
    "menu": ("window", "path", "dry", "gap", "accel", "no-verify", "expect-build", "expect-instance"),
    "menupath": ("path", "gap", "accel", "no-verify", "expect-build", "expect-instance", "window"),
    "models": ("set",),
    "msg": ("window", "hwnd", "act", "keys", "text", "dry", "list"),
    "observe": ("seconds", "window"),
    "ops": ("ops", "ops-file"),
    "os": ("op", "table", "danger"),
    "pixel": ("hwnd", "image-a", "image-b", "rect"),
    "pixeldiff": ("hwnd", "image-a", "image-b", "rect"),
    "plan": ("name", "file", "step", "dry", "keep-going", "trace-parent"),
    "popups": (),
    "preflight": ("window",),
    "ps": ("all", "full", "receipt"),
    "rclick": ("x", "y", "window", "dry", "rel", "allow-covering", "handle", "owner",
               "allow-repeat", "repeat-window", "repeat-cap"),
    "record": ("action", "from"),
    "region": ("x", "y", "w", "h", "diff", "min", "tol", "save"),
    "scroll": ("dir", "window", "amount", "x", "y", "rel", "allow-covering", "dry",
               "allow-repeat", "repeat-window", "repeat-cap"),
    "see": ("window", "kind", "full", "dry", "click", "tpl", "no-model"),
    "selfcheck": ("window", "name", "full", "text", "neg-selftest", "timeout-click", "timeout-find", "timeout-see"),
    "sense": ("since", "kinds", "limit", "cursor", "full"),
    "settext": ("window", "name", "text"),
    "sheet": ("window",),
    "status": (),
    "task": ("task", "name", "owner", "parent", "max-steps", "max-seconds", "full", "n", "note", "undo", "all", "hud", "root", "task-id"),
    "text": ("text", "window", "click", "dry", "full"),
    "type": ("text", "window", "by", "selector", "dry", "handle", "replace", "allow-now", "careful", "full", "owner", "allow-covering", "expect", "expect-build", "expect-instance"),
    "verbs": ("write",),
    "verify": ("window", "text", "exact", "by"),
    "vitals": (),
    "wait": ("stable", "seconds", "window"),
    "window": (),
    "windows": (),
}


# 开关类旗标（不带值）。判据只影响「下一个 token 算不算它的值」，不影响拒/放行——
# 认错方向的代价是漏判一个陌生旗标，所以只登记确定的开关，其余一律按「取值」处理。
_SWITCH_HINT = frozenset({
    "dry", "full", "json", "receipt", "careful", "fast", "parse-only", "help", "handle",
    "refind", "no-snap", "table", "write", "set", "list", "stats", "force", "takeover",
    "hud", "all", "undo", "save", "diff", "pick", "rel", "fuzzy", "replace", "click",
    "stable", "exact", "learn", "keep-going", "neg-selftest", "accel", "no-verify",
    "allow-write", "no-write", "no-model", "fg", "ensure-edit", "allow-now",
    "allow-repeat", "no-change-frames", "allow-covering", "elem-state", "guard-same",
    "lite", "settle", "try", "no-try", "no-verify", "verify", "click",
})
# review-6 m5：`expect` 是**取值**旗标（--expect title:… / --expect-build <id>），不是开关；
# 放进前缀会让 `--expect --foo` 里的 --foo 被当陌生旗标拒掉。
_SWITCH_PREFIX = ("allow-", "no-", "guard-")


def _is_switch(name):
    return name in _SWITCH_HINT or name.startswith(_SWITCH_PREFIX)


# 把自己的通用旗标与开关表交给唯一的解析入口（动词参数.py）。
# 放在这里而不是文件头：_UNIVERSAL_ARGS / _SWITCH_HINT 到这两行才齐。
_VP.配置(_UNIVERSAL_ARGS, _SWITCH_HINT, _SWITCH_PREFIX)


def _arg_spec_table():
    """当前生效的参数表。SPINE_ARG_SPEC_TEST 只给测试用（替换整张表做「删一项必红」的自证），
    spec_source 会在回执里如实写出来，不静默。"""
    ov = os.environ.get("SPINE_ARG_SPEC_TEST") or ""
    if ov and os.path.exists(ov):
        try:
            with open(ov, encoding="utf-8") as f:
                return ({k: frozenset(v) for k, v in json.load(f).items()}, "env:" + ov)
        except Exception:
            pass
    return _VERB_ARGS, "builtin"


def _verb_of_argv():
    """当前这条命令的动词（`_main_impl` 失败时兜底，也供默认值查询用）。
    `python 脊髓统.py --help` 这种**没动词**的调用返回空串——不能把 `--help` 当动词。"""
    if len(sys.argv) > 1 and not str(sys.argv[1]).startswith("-"):
        return sys.argv[1]
    return ""


def vdefault(name, default=None, verb=None):
    """动词级默认值（单源在 动词参数.动词默认）。改前同一参数在不同动词各写一个数字：
    `--seconds` 一处 5（observe）一处 1（record），`--timeout-ms` 8000（ms）而
    `--timeout-find` 4（s）——现在这两组各自登记在一处，谁都能一眼看完。"""
    v = verb or _verb_of_argv()
    d = _VP.默认(v, _argname(name))
    return default if d is None and default is not None else d


def _arg_gate(cmd):
    """统一参数闸（2026-12-13 core-argv-side-parsers）。

    返回 None＝放行；否则 (rc, body)。判据与文案**只有这一份**（在 动词参数.闸 里），
    以前散在下面的几处各写一套，改前实测同一类错有四种回执：
      · find 自己一套 `--help` + 一套 unknown 文案（且因闸先跑，那套 unknown 永不触发）
      · `elements` 缺参时返回**裸字符串**（靠 _receipt_wrap 兜成 no_receipt）
      · `task submit`/`mem` 用 `error` 字段 + `reason="failed"`
      · `type`/`plan` 用 `why` 字段 + `reason=empty_text`／无 reason
    现在全部走 `reason=unknown_arg|missing_arg` + `state=no_effect` + `usage`，rc 恒 2。

    未登记的动词（--help/-h/未知名字）不拦，让下游按原样报「未知动词」。
    """
    spec, src = _arg_spec_table()
    allowed = spec.get(cmd)
    if allowed is None:
        return None
    got = _VP.闸(cmd, sys.argv[2:], allowed, _UNIVERSAL_ARGS, src)
    if got is None:
        return None
    rc, body = got
    return rc, json.dumps(body, ensure_ascii=False)


def _verb_help(cmd):
    """`--help` 的**唯一**出口：全局开关 + 本动词参数，一张表（以前只有 find 有，
    `status --help` 会真的去跑 status、`verbs --help` 会真的去列动词）。
    没有动词（`python 脊髓统.py --help`）时给全局帮助 + 动词清单，位置与改前一致：最先答。"""
    spec, src = _arg_spec_table()
    if cmd is None or str(cmd).startswith("-") or not str(cmd).strip():
        cmd = ""
    if not cmd:
        d = _全局帮助底本()
        d.update(_VP.帮助("", (), _UNIVERSAL_ARGS, src))
        d.pop("args", None)
        d.pop("args_detail", None)
        d["usage"] = ("python 脊髓统.py <动词> [--参数 ...]"
                      " ｜ 单个动词的帮助：python 脊髓统.py <动词> --help")
        d["verbs_all_n"] = len(spec or _VERB_TABLE)
        return json.dumps(d, ensure_ascii=False)
    allowed = spec.get(cmd) or ()
    return json.dumps(_VP.帮助(cmd, allowed, _UNIVERSAL_ARGS, src), ensure_ascii=False)


def _allow_now_reason():
    """`--allow-now` 的显式理由：`--reason xxx` 或 `--reason=xxx`。

    2026-12-11 fix-4：--allow-now 会把「她正在动键鼠」这条拒绝直接绕过去（阈值置 0），
    是人主动覆盖红线，所以不许静默——没带理由就拒绝执行（退出码 3）。
    """
    # 2026-12-13：`--reason x` 与 `--reason=x` 两种写法入口本来就都认，不用再手扫 sys.argv。
    v = arg("--reason")
    return (v or "").strip()

_GATE_LINE_LAST = {}


def _log_gate_line(text, key=None):
    """让位闸/覆盖类事件统一落 反射日志.txt；写不了也不影响主流程。

    2026-12-13（fix-2 m6）：带 key 的事件 60 秒内同一状态只落一行。
    `status()` 每次都走 ensure_fastread → _fastread_token_header，凭据缺失时以前每轮刷一条，
    反射日志.txt 被同一行灌满（每次 status 都刷 = 没人会看）。key=None（覆盖记录这类
    一次性事件）不去重，行为与以前一致。
    """
    if key:
        _now = time.time()
        _last = _GATE_LINE_LAST.get(key)
        if _last is not None and _now - _last < 60:
            return
        _GATE_LINE_LAST[key] = _now
    try:
        日志.append(text)
    except Exception:
        pass

# 快读 8826 写路由的凭据文件（与 8811 反射服务同一份；.gitignore 忽略，换机/新克隆需手工放置）
FASTREAD_TOKEN_FILE = os.path.join(HERE, "服务token.txt")


def _fastread_token_header():
    """读 快读 写路由的 X-Spine-Token，返回 (headers, state)。

    2026-12-13（fix-1 m3）：以前文件缺失/为空只静默带空头，调用方只看到 401，分不清「本机没有
    凭据文件」和「客户端没带头」。这里落一行 反射日志.txt 并把归因回给调用方；协议形状不变
    （快读侧仍回 err=no_token，只是 why/token_state 指向文件缺失）。
    """
    try:
        with open(FASTREAD_TOKEN_FILE, encoding="utf-8") as _tf:
            tok = _tf.read().strip()
        state = "ok" if tok else "empty"
    except FileNotFoundError:
        tok, state = "", "no_file"
    except Exception:
        tok, state = "", "read_error"
    if state == "ok":
        return {"X-Spine-Token": tok}, state
    _log_gate_line(
        "快读 8826 写路由凭据不可用（服务token.txt %s）→ POST /click、/circle 一律 401；"
        "需要把 8811 反射服务生成的 工具\\界面反射\\服务token.txt 放到本机（该文件不入库）"
        % {"no_file": "不存在", "empty": "是空文件", "read_error": "读取失败"}[state],
        key="fastread_token:" + state)
    return {}, state


def ensure_fastread(timeout=0.35):
    """8826 快读服务：探活，不在就后台拉起来（2026-12-01，她要求「你自己修」）。
    只做探活 + detached 启动，不阻塞主流程、不改任何配置。"""
    import urllib.request, subprocess
    url = "http://127.0.0.1:8826/ping"
    # 2026-12-13（节点 dcab0a7f）：快读的写路由要 X-Spine-Token，探活与调用统一带上这个头
    # （/ping 是读路由、不校验；带着只是让调用方口径一致，拉起参数一个没动）。
    _hdr, _tk = _fastread_token_header()
    try:
        j = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=_hdr),
                                              timeout=timeout).read().decode())
        return {"up": True, "uptime_s": j.get("uptime_s"), "reads": j.get("reads"), "token": _tk}
    except Exception:
        pass
    try:
        script = os.path.join(HERE, "快读.py")
        pyw = sys.executable.replace("python.exe", "pythonw.exe")
        if not os.path.exists(pyw):
            pyw = sys.executable
        DETACHED = 0x00000008 | 0x00000200
        subprocess.Popen([pyw, script], cwd=HERE, creationflags=DETACHED,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        return {"up": False, "spawn_error": str(e)[:80], "token": _tk}
    for _ in range(12):
        time.sleep(0.25)
        try:
            j = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=_hdr),
                                                  timeout=0.3).read().decode())
            return {"up": True, "started": True, "uptime_s": j.get("uptime_s"), "token": _tk}
        except Exception:
            continue
    return {"up": False, "started": True, "why": "3 秒内没起来", "token": _tk}


def status():
    import urllib.request
    out = {"ok": True, "gate": False, "service": False, "elements": 0, "models": {}}
    rc, blob = run_motor("-Action", "probe")
    out["gate"] = ("gate ok=True" in blob) or ('"gate": true' in blob) or ('"ok": true' in blob and '"gate"' in blob)
    try:
        st = json.loads(urllib.request.urlopen("http://127.0.0.1:8811/status", timeout=5).read().decode())
        out["service"] = bool(st.get("ok")); out["interfaces"] = list((st.get("interfaces") or {}).keys())
    except Exception as e:
        out["service_error"] = str(e)[:80]
    try:
        out["fastread"] = ensure_fastread()
    except Exception as e:
        out["fastread"] = {"up": False, "error": str(e)[:80]}
    try:
        le = json.load(open(os.path.join(HERE, "学习到的元素.json"), encoding="utf-8"))
        items = le.get("items", [])
        out["elements"] = len(items)
        out["mode"] = MODE
        out["disabled"] = sum(1 for i in items if i.get("disabled"))
    except Exception: pass
    try:
        _vp = os.path.join(HERE, "VERSION")
        if os.path.exists(_vp):
            out["spine_version"] = open(_vp, encoding="utf-8").read().strip()
        # 2026-11-23.7：status 直接带「最近的变更」，只看版本号不知道改了什么（她 23:53 要的）
        # 规则复用 发布.py，避免两套解析；读不到就算了，不能因为状态行拖挂 status
        try:
            _m = _load_sibling("发布.py", "spine_release")
            _head, _date = _m.latest_entry()
            if _head:
                out["spine_latest"] = _head[:100]
                if _date:
                    out["spine_latest_date"] = _date
        except Exception as _e:
            out["spine_latest_error"] = str(_e)[:80]
    except Exception:
        pass
    for w, name in ((r"E:\models\OmniParser-v2\icon_detect\model.pt", "omni_icon"),
                    (os.path.join(BASE, "训练", "ui-detect", "det", "runs", "ui3", "weights", "best.pt"), "ui_detect")):
        out["models"][name] = os.path.exists(w)
    return 0, json.dumps(out, ensure_ascii=False)

def verify_target(box, seconds=0.4):
    """点击前确认：目标此刻还在（用 /perceive 的实时跟踪），不在就不点"""
    import urllib.request
    try:
        body = json.dumps({"seconds": seconds, "every": 0.2}).encode()
        req = urllib.request.Request("http://127.0.0.1:8811/perceive", data=body,
                                     headers={"Content-Type": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=60).read().decode())
    except Exception as e:
        return False, "perceive 不可用：" + str(e)[:60]
    x, y, w, h = box
    for tr in d.get("tracks", []):
        b = tr.get("last_box") or []
        if len(b) != 4: continue
        ix = max(0, min(x + w, b[0] + b[2]) - max(x, b[0]))
        iy = max(0, min(y + h, b[1] + b[3]) - max(y, b[1]))
        inter = ix * iy
        if inter > 0.4 * min(w * h, b[2] * b[3]):
            return True, "跟踪命中 %s(%s)" % (tr.get("id"), tr.get("kind"))
    return False, "跟踪里没有这个目标（可能被盖住/已消失）"

def fg_title():
    """前台窗口标题（用来只截那一块，8.7s → 1s 的关键）"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(h)
        if not n: return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, buf, n + 1)
        return buf.value.strip()
    except Exception:
        return ""


_FOCUS_EMPTY_OK = False   # 2026-11-29：这次置前是「前台为空、按落点命中确认」的，不是真的抢到前台


def _point_hits_window(hwnd, title):
    """前台为空时的替代判据：目标可见、没最小化、它的中心点落下去命中的就是它自己。
    不看 GetForegroundWindow（那时它恒为 0），只看「点得到吗」。UWP 会包一层
    ApplicationFrameHost，所以从命中窗口往上爬几层，比标题也比进程。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = ctypes.c_void_p(int(hwnd))
        if not hwnd or not u.IsWindow(h):
            return False, "句柄无效"
        if not u.IsWindowVisible(h):
            return False, "窗口不可见"
        if u.IsIconic(h):
            return False, "窗口最小化"
        r = wintypes.RECT()
        if not u.GetWindowRect(h, ctypes.byref(r)):
            return False, "拿不到窗口矩形"
        px, py = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, wintypes.UINT]
        u.GetAncestor.restype = ctypes.c_void_p
        hit = u.WindowFromPoint(wintypes.POINT(px, py))
        if not hit:
            return False, "落点没有窗口"

        def _wtitle(hh):
            n = u.GetWindowTextLengthW(ctypes.c_void_p(int(hh)))
            if not n:
                return ""
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(ctypes.c_void_p(int(hh)), b, n + 1)
            return b.value

        def _pid(hh):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(ctypes.c_void_p(int(hh)), ctypes.byref(p))
            return int(p.value)

        cur, seen = hit, 0
        while cur and seen < 8:
            t = _wtitle(cur)
            if title.lower() in t.lower():
                return True, "中心点命中 %r" % t[:30]
            cur = u.GetAncestor(cur, 1)   # GA_PARENT
            seen += 1
        if _pid(hit) and _pid(hit) == _pid(hwnd):
            return True, "中心点命中同进程窗口"
        return False, "中心点落在 %r 上" % (_wtitle(hit)[:30] or "无标题窗口")
    except Exception as e:
        return False, "判定异常：%s" % str(e)[:60]


def _spec_hwnd(want):
    """--window 规格 → 这根 hwnd 所在顶层窗。纯数字按 hwnd（子窗取 GA_ROOT），
    其余按标题/进程名/类名走 pick_window（2026-12-11 假红判据：key/type/dbl 都收纯数字）。"""
    s = str(want or "").strip()
    if not s:
        return 0
    import ctypes as _cs
    _u = _cs.windll.user32
    if s.isdigit():
        _h = int(s)
        try:
            if not _u.IsWindow(_h):
                return 0
            return int(_u.GetAncestor(_h, 2) or _h)   # GA_ROOT
        except Exception:
            return 0
    _h = 0
    try:
        _h = int(_hwnd_for_title(s) or 0)
    except Exception:
        _h = 0
    if not _h:
        try:
            _tw, _ = _target_mod().pick_window(s)
            _h = int((_tw or {}).get("hwnd") or 0)
        except Exception:
            _h = 0
    return _h


def hwnd_is_target(h, want):
    """这个句柄是不是 want 指的那扇窗口：比标题、比句柄、比窗口树（UWP 内外两层）。"""
    try:
        if not want or not h:
            return False
        import ctypes as _ch
        _u = _ch.windll.user32
        if int(h) == int(_u.GetForegroundWindow()) and str(want).lower() in (fg_title() or "").lower():
            return True
        # 2026-12-11 假红判据：--window 给纯数字 hwnd 时按归属判，不要求标题字符串相等。
        # 归属成立任一：同句柄 / GA_ROOT 相同 / 祖先链上含目标 / 同一进程 pid。
        if str(want).strip().isdigit():
            _want_h = int(str(want).strip())
            if not _u.IsWindow(_want_h):
                return False
            _h = int(h)
            if _h == _want_h or int(_u.GetAncestor(_h, 2)) == int(_u.GetAncestor(_want_h, 2)):
                return True
            _p = _h
            for _ in range(64):
                _p = int(_u.GetAncestor(_p, 1))  # GA_PARENT
                if not _p:
                    break
                if _p == _want_h:
                    return True
            _ps, _pt = _hwnd_pid(_h), _hwnd_pid(_want_h)
            return bool(_ps and _pt and _ps == _pt)
        _h = int(_hwnd_for_title(want) or 0)
        if not _h:
            try:
                _tw, _ = _target_mod().pick_window(want)
            except Exception:
                _tw = None
            _h = int((_tw or {}).get("hwnd") or 0)
        if not _h:
            return False
        _hi = int(h)
        if int(_h) == _hi:
            return True
        if int(_u.GetAncestor(_h, 2)) == int(_u.GetAncestor(_hi, 2)):
            return True
        # 2026-12-01：弹出层是独立的顶层窗口，root 就是它自己，跟主窗对不上。
        # 实测记事本菜单容器「主机弹出窗口」hwnd=19535468：GA_ROOT=自己，
        # 但 GA_ROOTOWNER=28444546、GW_OWNER=28444546（都是记事本主窗），pid 也相同。
        # 不加这条，点菜单项一律被「坐标不在窗口上」拒掉，菜单永远点不进去。
        if int(_u.GetAncestor(_hi, 3)) == int(_h) or int(_u.GetWindow(_hi, 4)) == int(_h):
            return True
        return False
    except Exception:
        return False


def fg_is_target(want):
    """前台是不是这扇窗口：先比标题片段，再比句柄（--window 给进程名/类名时标题对不上）。

    2026-12-11 假红判据：`--window <纯数字 hwnd>` 不许再要求标题字符串相等——
    hwnd 与标题永远对不上（前台还常是它的子窗）。纯数字按「同一进程」判：
    前台就是它 / 它的 GA_ROOT、或前台与它同 pid，都算归属成立。"""
    try:
        if not want:
            return True
        s = str(want).strip()
        import ctypes as _cf
        _u = _cf.windll.user32
        _fg = int(_u.GetForegroundWindow() or 0)
        if s.isdigit():
            _h = int(s)
            if not _fg or not _u.IsWindow(_h):
                return False
            if _fg == _h or _fg == int(_u.GetAncestor(_h, 2) or _h):
                return True
            _pf, _pt = _hwnd_pid(_fg), _hwnd_pid(_h)
            return bool(_pf and _pt and _pf == _pt)
        if s.lower() in (fg_title() or "").lower():
            return True
        return hwnd_is_target(_fg, s)
    except Exception:
        return False


_FOCUS_GATE = {}

# 2026-12-12（节点 613c2fe1）：这条放行/拒绝的判据到底是「钩子」还是「GetLastInputInfo」。
# 闸门.check() 只回 (rc, why)，来源另外取；回执必须能回答「凭什么说她在用/没在用键鼠」。
_GATE_SRC = {"source": None}

# 2026-12-12（review-1 C1）：让位闸里「本文件自己量空闲」那一支（guard_common 的 idle_ge_4s）
# 的判据来源——纯 GetLastInputInfo，**不查钩子**。这一支的秒数取自本文件 _idle_sec()，
# 不能拿 闸门.last_source() 顶替（那是上一次 check 的来源，会张冠李戴）。
_GUARD_IDLE_SRC = "GetLastInputInfo(guard_common)"


def _yield_gate():
    """让位闸（2026-12-11，节点 c75e1c31 spec 第 3 条）：她动键鼠 / 关了「允许操作」就不抢前台。

    判据只有一份——闸门.py check()，这里不重写阈值。为什么放在 focus_window 里而不是 CLI 分支：
    focus_window 会被 _main_impl 之外的地方直接调（测试、脚本），只堵 CLI 等于没堵；
    放在函数入口，keybd_event / AttachThreadInput 那四处只在闸放行后才可能执行。
    异常一律 fail-closed。
    """
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 闸门 as _gate_mod
        rc, why = _gate_mod.check()
        try:
            _GATE_SRC["source"] = _gate_mod.last_source()
        except Exception:
            # 2026-12-12（review-1 m2）：取不到来源就如实说「不可用」，不许留空冒充、更不许写 hook
            _GATE_SRC["source"] = "unavailable"
        return (rc == 0), (why or "")
    except Exception as e:
        _GATE_SRC["source"] = "unavailable"
        return False, "让位闸不可用（fail-closed）：%s" % e


# 2026-12-11 fix-core-2（F3）：--allow-now 的覆盖记录，全进程只有这一份。
#   写：_set_gate_override()（guard_common 的置前分支、type --handle 分支各一处）；
#   读：_receipt_wrap()（所有动词的唯一出口，读完就 pop，服务进程里不串到下一条回执）。
# 以前这个全局只有 3254 一处写、全文件零读取——覆盖只落一行日志，回执里一个字都没有。
# ============================================================ 跨动词模块级状态登记
# 2026-12-14（core-globals-cross-verb-state）：这里登记「一个动词写、另一个动词读」的模块级变量。
# 写入一律经 _setg()（唯一写入口，名字必须在表里），读还是裸名——这样改动只碰写侧。
# 表里每条写清：谁写、谁读、什么时候清。不登记的名字 _setg 会拒（防又长出一个隐形全局）。
_XGLOBALS = {
    "_GATE_OVERRIDE": {"w": "gate/overtake", "r": "闸门判定", "clear": "下次 gate 覆盖或进程退出",
                       "why": "让位闸的临时覆盖（--allow-now 一类），跨回执传递"},
    "_HANDLE": {"w": "find/click 定位成功后", "r": "后续 click/type/key 复用句柄",
                "clear": "失效或重新 find 时置 None", "why": "省一次 UIA 重查；句柄失效要能置空"},
    "_HANDLE_REFIND": {"w": "定位重查路径", "r": "回执 handle_refind 字段", "clear": "同 _HANDLE",
                       "why": "记录这次句柄是重查来的，不是新解析"},
    "_HANDLE_REFIND_FROM": {"w": "定位重查路径", "r": "回执", "clear": "同 _HANDLE",
                            "why": "重查时原来的句柄（诊断用）"},
    "_HANDLE_T0": {"w": "定位成功", "r": "句柄年龄计算", "clear": "同 _HANDLE",
                   "why": "句柄缓存多久了，判是否过期"},
    "_RES_CLICK": {"w": "click/act 解析后", "r": "d6 回执的 resolved 字段", "clear": "下一次解析覆盖",
                   "why": "本次点击解析到的元素（web 与 win32 两路都写这一格）"},
    "_RES_SAME": {"w": "click 复核", "r": "回执", "clear": "下一次点击",
                  "why": "点完复核是否同一元素"},
    "_REL_SRC": {"w": "坐标换算", "r": "坐标来源诊断", "clear": "下一次换算",
                 "why": "这次坐标是怎么算出来的（client_to_screen 等）"},
    "_REL_FRAC": {"w": "坐标换算", "r": "相对坐标回执", "clear": "下一次换算",
                  "why": "相对位置分数 + client 尺寸 + hwnd"},
    "_CUR_WIN_CLASS": {"w": "窗口定位", "r": "窗口类名判据", "clear": "下一次定位",
                       "why": "当前窗口类名（UIA 跳过类判定要读）"},
}


class _argv_ctx:
    """临时把 sys.argv 换成另一组参数，退出时**无条件**换回来（异常也换）。

    2026-12-14（core-argv-rewrite-reentry）：模块之间靠「改写 sys.argv 再重入 main()」传参，
    原来每处都手写一遍 `_aold = sys.argv[:]` + `try/finally: sys.argv = _aold`，三处模板字面不同、
    有一处还跨段复用了同一个 `_aold`（act 找目标那段设的、act 点那步恢复的）。现在统一走这个。

    **只负责保存/恢复**，不做别的：不碰 _T、不碰事件流、不关文件——那些由调用方自己管。
    """

    def __init__(self, argv):
        self.new = list(argv)
        self.old = None

    def __enter__(self):
        self.old = sys.argv[:]
        sys.argv = self.new
        return self.new

    def __exit__(self, exc_type, exc, tb):
        sys.argv = self.old
        return False


def _attach_owner_busy(d):
    """--dry 时探到的归属冲突（`_DRY_OB`）有值就塞进回执的 `owner_busy`，返回同一个 dict。

    2026-12-14（core-globals-cross-verb-state 第二层）：原来 5 处各写一遍
    `if _DRY_OB: out["owner_busy"] = _DRY_OB`（act / click / 两步 / 一处分段回执），
    少写一处就等于「排练时看不见锁」。读取点只此一个。
    """
    if _DRY_OB:
        d["owner_busy"] = _DRY_OB
    return d


def _setg(name, val):
    """跨动词模块级状态的**唯一**写入口。名字必须已在 _XGLOBALS 登记，否则 raise。

    读侧仍是裸名（`_RES_CLICK` 等）——只收写侧，是为了不把 9000 行里的读取点都改一遍；
    真正的约束是「谁写的、谁读的、什么时候清」写进了 _XGLOBALS，静态可查。
    """
    if name not in _XGLOBALS:
        raise KeyError("未登记跨动词全局：%s（先在 _XGLOBALS 写清谁写谁读何时清）" % name)
    globals()[name] = val


_GATE_OVERRIDE = None


def _gate_idle_sec(why):
    """闸门回执里的空闲秒：闸门.check() 只回 (rc, why)，秒数写在 why 里（「她 2.3 秒前…」）。
    取不到就 None——不猜。"""
    try:
        import re as _re
        _m = _re.search(r"(\d+(?:\.\d+)?)\s*秒", str(why or ""))
        return float(_m.group(1)) if _m else None
    except Exception:
        return None


def _set_gate_override(reason, why):
    """记一次 --allow-now 覆盖：{reason 原文, 闸门回执里的空闲秒, 闸门回执原文 why}。
    返回同一个 dict；回执由 _receipt_wrap 统一落成 gate_override。"""
    _obj = {"reason": str(reason or ""), "idle_s": _gate_idle_sec(why), "gate": str(why or "")}
    _setg("_GATE_OVERRIDE", _obj)
    return _obj


def _focus_refused(why):
    """focus_window 的拒绝文案（两条路共用一份，别让措辞漂开）。"""
    return False, "让位闸拒绝：%s（她在用键鼠，不抢前台、不发 Alt）" % why


def focus_window(title, gate=None):
    """2026-11-19：SetForegroundWindow 常失败，用最小化→还原把窗口真拉到前台"""
    global _FOCUS_EMPTY_OK, _FOCUS_GATE
    _FOCUS_EMPTY_OK = False
    # 2026-12-11 fix-core-2（F1）：gate=(ok, why) 是调用方刚问过的闸门结果——同一条命令不重复问闸；
    # 没给才自己问（唯一来源仍是 _yield_gate / 闸门.check）。
    if gate is None:
        _gok, _gwhy = _yield_gate()
        _FOCUS_GATE = {"ok": bool(_gok), "used_gate": "yield", "gate_reason": _gwhy,
                       "gate_source": _GATE_SRC.get("source")}
        if not _gok:
            return _focus_refused(_gwhy)
    else:
        # 调用方刚问过闸（同一条命令只问一次）：用它给的结论，不再重复问。
        _FOCUS_GATE = {"ok": bool(gate[0]), "used_gate": "caller", "gate_reason": gate[1],
                       "gate_source": _GATE_SRC.get("source")}
        if not gate[0]:
            return _focus_refused(gate[1])
    try:
        import ctypes, time as _t
        from ctypes import wintypes
        u = ctypes.windll.user32
        _dpi()  # 2026-12-06：并入统一入口（以前这里重复调 SetProcessDPIAware，会把已设的 pmv2 覆盖成 System 档）
        found = []
        _exact = False
        _w = str(title or "").strip()
        if _w.isdigit() and u.IsWindow(int(_w)):
            found = [int(u.GetAncestor(int(_w), 2) or int(_w))]   # 纯数字 = hwnd，按句柄精确切
            # 2026-12-11（review-2 C1）：给了数字 hwnd 就是精确指定——不许再跑标题匹配把
            # 别的同名窗口（甚至前台那个）混进候选池，再靠「面积取大」兜底把错的窗口置前。
            # 改前实测：focus_window("19729288") 回「已在前台」，前台其实是 68225526。
            _exact = True
        if not _exact:
            # 2026-12-13（core-window-enum-clones）：枚举收口到 窗口表，不再自拼回调。
            import 窗口表
            found.extend(int(w["hwnd"]) for w in 窗口表.安全列举(
                过滤=[{"visible": True, "title": True}, {"title_in": title}], 排序="z"))
        if not found:
            # 标题不中时再按进程名/窗口类名认一次：Win11 记事本标题是「无标题 - 记事本」，
            # 交接文档和验收里写的却是 --window Notepad（2026-11-30 实测：resolve 认得、focus 认不得）。
            try:
                _tw, _ = _target_mod().pick_window(title)
            except Exception:
                _tw = None
            if _tw and _tw.get("hwnd"):
                found.append(int(_tw["hwnd"]))
            else:
                return False, "找不到窗口"
        # 2026-11-29：同一标题常命中多个窗口——UWP「设置」是 ApplicationFrameWindow + CoreWindow 两层，
        # 两层都叫「设置」，先命中的若是 CoreWindow，单独还原它什么都不会发生（实测：还原后仍是 158×26 的最小化桩）。
        # 所以先排序（没最小化的优先、面积大的优先），再逐个试。
        def _area(hh):
            _r = wintypes.RECT()
            if u.GetWindowRect(hh, ctypes.byref(_r)):
                return max(0, _r.right - _r.left) * max(0, _r.bottom - _r.top)
            return 0
        order = sorted(found, key=lambda x: (bool(u.IsIconic(x)), -_area(x)))
        h = order[0]
        if u.IsIconic(h):
            # 最小化的窗口 SetForegroundWindow 只亮任务栏、窗口不动（rect 还是 -32000）：
            # 先 SW_RESTORE 还原，再往后走置前。
            u.ShowWindow(h, 9)
            _t.sleep(0.15)
            if u.IsIconic(h) and len(order) > 1:
                for _h in order[1:]:
                    if not u.IsIconic(_h):
                        h = _h
                        break
        if u.GetForegroundWindow() == h:
            return True, "已在前台"
        # 2026-11-29 流畅优先（她要求「操作不卡壳不变形」）：先试两条不闪的路——
        # 直接 SetForegroundWindow、ALT 轻敲 + 挂前台线程。原来一上来就「最小化 DSH + 最小化还原目标」，
        # 每点一下屏幕就抽两下，看着像卡壳/变形。这两条不成再走最小化。
        def _fg_is(_hh, _limit=0.18):
            _end2 = _t.time() + _limit
            while _t.time() < _end2:
                if u.GetForegroundWindow() == _hh:
                    return True
                _t.sleep(0.02)
            return u.GetForegroundWindow() == _hh
        u.SetForegroundWindow(h)
        if _fg_is(h):
            return True, "SetForegroundWindow 置前成功（无闪）"
        for _try in range(2):
            u.keybd_event(0x12, 0, 0, 0)
            u.keybd_event(0x12, 0, 2, 0)
            _t.sleep(0.04)
            _fg2 = u.GetForegroundWindow()
            _tid_cur = ctypes.windll.kernel32.GetCurrentThreadId()
            _tid_fg = u.GetWindowThreadProcessId(_fg2, None) if _fg2 else 0
            if _tid_fg:
                u.AttachThreadInput(_tid_cur, _tid_fg, True)
            u.BringWindowToTop(h)
            if _tid_fg:
                u.AttachThreadInput(_tid_cur, _tid_fg, False)
            u.SetForegroundWindow(h)
            if _fg_is(h, 0.15):
                return True, "ALT 挂线程置前成功（无闪）"
        # 2026-11-20 剪辑师实测：DSH 自己会抢前台，把脊髓的点击全截走（focus_after 一直是 DSH）。
        # 对策：目标不是前台时，若前台是 DSH，先把它最小化让开，再激活目标。
        _fg = u.GetForegroundWindow()
        if _fg and _fg != h:
            _n = u.GetWindowTextLengthW(_fg)
            _b = ctypes.create_unicode_buffer(_n + 1)
            u.GetWindowTextW(_fg, _b, _n + 1)
            if "deepseek harness" in _b.value.lower():
                u.ShowWindow(_fg, 6)   # SW_MINIMIZE：让开，别让它截点击
                _t.sleep(0.12)
        # 2026-11-24 提速：原来是四段固定 sleep（约 1.75 秒）不管成没成。
        # 改成「做完就轮询 GetForegroundWindow（20ms 一步、上限 400ms）」，成功即返回。
        def _wait_fg(limit_ms, hh=None):
            _target = hh if hh is not None else h
            _end = _t.time() + limit_ms / 1000.0
            while _t.time() < _end:
                if u.GetForegroundWindow() == _target:
                    return True
                _t.sleep(0.02)
            return u.GetForegroundWindow() == _target
        u.ShowWindow(h, 6)
        _t.sleep(0.06)
        u.ShowWindow(h, 9)
        if _wait_fg(250):
            return True, "最小化→还原置前成功"
        u.SetForegroundWindow(h)
        if _wait_fg(400):
            return True, "SetForegroundWindow 置前成功"
        # 2026-11-28.50：Qt（钉钉）这类窗口在「前台锁」下 SetForegroundWindow 会被系统忽略。
        # 三步兜底：ALT 轻敲解锁 → 挂前台线程 → 置顶抖动，再等一次。
        for _try in range(2):
            u.keybd_event(0x12, 0, 0, 0)   # ALT down
            u.keybd_event(0x12, 0, 2, 0)   # ALT up
            _t.sleep(0.05)
            _fg2 = u.GetForegroundWindow()
            _tid_cur = ctypes.windll.kernel32.GetCurrentThreadId()
            _tid_fg = u.GetWindowThreadProcessId(_fg2, None) if _fg2 else 0
            if _tid_fg:
                u.AttachThreadInput(_tid_cur, _tid_fg, True)
            u.BringWindowToTop(h)
            u.SetWindowPos(h, -1, 0, 0, 0, 0, 0x0003)  # HWND_TOPMOST, no move
            u.SetWindowPos(h, -2, 0, 0, 0, 0, 0x0003)  # HWND_NOTOPMOST
            u.SetForegroundWindow(h)
            if _tid_fg:
                u.AttachThreadInput(_tid_cur, _tid_fg, False)
            if _wait_fg(500):
                return True, "兜底置前成功（ALT+AttachThreadInput）"
        # 2026-11-29：同标题的其它窗口再试一轮（UWP 的 frame 与 CoreWindow 只认其中一个）
        for _h2 in order:
            if int(_h2) == int(h):
                continue
            try:
                if u.IsIconic(_h2):
                    u.ShowWindow(_h2, 9)
                    _t.sleep(0.25)
                u.SetForegroundWindow(_h2)
            except Exception:
                pass
            if _wait_fg(400, _h2):
                return True, "换同标题窗口置前成功（%s）" % hex(int(_h2))
        _fgh = u.GetForegroundWindow()
        if not _fgh:
            # 2026-11-29：前台为空（桌面没有活动窗口）时，「hwnd == 前台」永远不成立，
            # 可目标明明已经可见、能点——这时候按落点命中判定，别死等一个不存在的前台。
            _okp, _whyp = _point_hits_window(h, title)
            if _okp:
                _FOCUS_EMPTY_OK = True
                return True, "前台为空（没有活动窗口），但目标在顶层且%s" % _whyp
        return False, "置前失败（GetForegroundWindow 仍不是目标；可能被前台锁挡住；前台=%s）" % (hex(int(_fgh)) if _fgh else "0/空")
    except Exception as e:
        return False, "置前异常：%s" % str(e)[:60]


# ==== 键盘路径（2026-11-20 修：资源管理器里 Ctrl+L 不生效）====
# 诊断：key → 动作.ps1 -Action key → 输入序列.ps1 Human-Key → SendKeys.SendWait。
# SendKeys **没有窗口参数**，它把键打进「当前前台窗口的焦点控件」——谁在前台、谁有焦点，它一概不管，
# 而 Human-Key 只写一行 "KEY ^L" 就算完，于是日志能证明「我发了 ^L」，证明不了「它到了地址栏」。
# 这次实测两件事：
#   1) 本文件 126-137 行的注释已经写明 DSH 会抢前台 —— 抢走之后 SendKeys 打的是 DSH，不是资源管理器；
#   2) 就算打中了资源管理器，焦点还在列表（ListItemControl）上，^L 是框架级加速键，
#      没落在编辑框上时经常被子控件吞掉；同一轮里可靠拿到 EditControl:地址栏 的办法是鼠标点地址栏。
# 所以可靠做法不是「再发一遍 ^L」，而是：先把焦点落到地址栏编辑框（UIA SetFocus，不行就点它），
# 回读焦点确认是 Edit 再发键；全程把焦点前后写进返回，不报假成功。
_DPI_READY = [False, ""]


def _dpi(force=False):
    """统一设 per-monitor v2 感知（2026-12-06 改走 坐标.ensure_aware）。

    以前这里调 shcore v1 的 SetProcessDpiAwareness(2)，档位是 per-monitor v1——跨屏混合 DPI 时
    GetWindowRect 仍可能被系统按主屏比例缩放；现在统一 pmv2。幂等：重复调用只回报、不重复设，
    回执里写 _dpi() 的返回值就能看出实际生效的是哪一档（设不上时退回 v1/System，不假装成功）。
    """
    if _DPI_READY[0] and not force:
        return _DPI_READY[1]
    eff = ""
    if _XY is not None:
        try:
            # 2026-12-14（债 core-dpi-three-sites）：这里原来在 ensure_aware 之后再兜一层
            # shcore(2)/SetProcessDPIAware——那两条兜底 ensure_aware 内部已有，重复调用只会
            # 把已设好的 pmv2 覆盖成更低档（ensure_aware 的 docstring 就是为这件事写的）。
            # 现在只取它回报的 effective，取不到就用它的 fallback 名字，不再自己调 API。
            _r = _XY.ensure_aware("pmv2")
            eff = str(_r.get("effective") or "") or str(_r.get("fallback") or "")
        except Exception:
            eff = ""
    _DPI_READY[0], _DPI_READY[1] = True, eff
    return eff


def _uia():
    import uiautomation as _ua
    _ua.SetGlobalSearchTimeout(0.8)
    return _ua


def focused_rect():
    """当前焦点控件的矩形与描述，形如 ((l,t,r,b), 'EditControl:发消息或创建任务')。
    2026-11-22（#48d0ac 四）：Chromium/Electron 的网页画布在 UIA 里是 GroupControl，
    真正的输入框是焦点控件 EditControl——所以「点没点中输入框」要靠落点是否在焦点控件矩形里，
    不能只看 control_at 的类型。"""
    try:
        c = _uia().GetFocusedControl()
        if not c:
            return None, None
        info = ((c.ControlTypeName or "") + ":" + (c.Name or ""))[:60]
        try:
            r = c.BoundingRectangle
            rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
        except Exception:
            rect = None
        return rect, info
    except Exception:
        return None, None


def point_in_rect(rect, x, y, pad=2):
    if not rect:
        return False
    l, t, r, b = rect
    return (l - pad) <= x <= (r + pad) and (t - pad) <= y <= (b + pad)


def focused_info():
    """当前焦点控件，形如 'EditControl:地址栏'。用它证明「键发给了谁」。"""
    try:
        c = _uia().GetFocusedControl()
        if not c:
            return None
        return ((c.ControlTypeName or "") + ":" + (c.Name or ""))[:60]
    except Exception:
        return None


def _read_ui_text(maxlen=4000):
    """读当前焦点控件里的文字。返回 (text, engine, info)；读不到时 text=None、engine 是原因。
    2026-11-28（A2）：type 只能证明发出去了，读回才能证明落进去了。
    顺序：TextPattern（Document/编辑区全文）→ ValuePattern（Edit/input 的 Value）；
    不读剪贴板——^a^c 会动键盘、污染她的剪贴板，留给调用方决定。
    """
    info = None
    try:
        c = _uia().GetFocusedControl()
        if not c:
            return None, "no_focus", None
        info = ((c.ControlTypeName or "") + ":" + (c.Name or ""))[:60]
        for _ in range(6):
            if not c:
                break
            try:
                tp = c.GetTextPattern()
                if tp:
                    t = tp.DocumentRange.GetText(maxlen)
                    if t is not None:
                        return t, "textpattern", info
            except Exception:
                pass
            try:
                vp = c.GetValuePattern()
                if vp:
                    v = vp.Value
                    if v is not None:
                        return v, "valuepattern", info
            except Exception:
                pass
            try:
                c = c.GetParentControl()
            except Exception:
                break
    except Exception as e:
        return None, "uia_error:%s" % str(e)[:80], info
    return None, "no_text_pattern", info


def _read_input_value(hwnd=0, maxlen=4000):
    """读输入框「原值」，用于 type 追加判据（2026-12-11 假红判据）。

    与 _read_ui_text 的区别：这里把「空字符串」当有效值返回（"", 证据），
    只有真读不到才返回 (None, 原因)——追加判据缺原值时不许写绿。
    顺序（2026-12-11 起，聚焦控件优先）：聚焦控件（与目标窗口同进程 + 祖先/IsChild 链命中）
          → 目标本身若是 EDIT/RichEdit → 目标窗口里唯一的 EDIT/RichEdit 子窗；每个候选依次试
          UIA ValuePattern/TextPattern → WM_GETTEXT → GetWindowTextW。任一候选读到即返回。
          2026-12-11（review-3 m2）：聚焦通道拿不到证据、且窗口里有 ≥2 个 Edit/RichEdit
          子窗时返回 (None, "ambiguous_input…")——不再按枚举顺序猜第一个（双 EDIT 窗会读成
          地址栏 URL 或空地址栏，前者假红、后者 `_base=""` 天然绿）。
          2026-12-11（review-2 m6）：文档原来还写着「→ 跨进程焦点兜底」，但代码里那句 append
          只在 _foc_ok 已为真时才可能执行＝死代码（前面已 append 过），承诺的兜底从不存在，
          一并删掉；跨进程焦点不进候选池（宁可读不到，也不拿别人的字当原值）。
    """
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = int(hwnd or 0)
    # 2026-12-11（review-1 C1/C2）：原值必须取自「聚焦的那个输入框」。
    # 第一通道直接读聚焦控件对象——浏览器里 UIA 输入框常常没有 NativeWindowHandle，
    # 只走 hwnd 永远读不到（复审已实测 _read_ui_text 的聚焦控件能读到文本）。
    _foc = 0
    try:
        _fc = _uia().GetFocusedControl()
        _foc = int(getattr(_fc, "NativeWindowHandle", 0) or 0)
        _fct = str(getattr(_fc, "ControlTypeName", "") or "")
        _ok_fc = _fc is not None and _fct in ("EditControl", "DocumentControl")
        if _ok_fc and h:
            # 聚焦控件必须属于目标窗口（用 UIA 顶层控件比对，浏览器多进程按 pid 比会误判）
            try:
                _tlh = int(getattr(_fc.GetTopLevelControl(), "NativeWindowHandle", 0) or 0)
                if _tlh:
                    _ok_fc = (_tlh == h)
                elif _foc:
                    # 2026-12-11（review-2 m7②）：顶层控件没有 hwnd（浏览器/UWP 常见）时，
                    # 旧代码直接放过——等于「拿不到证据就默认是自己的」。改成按 hwnd 链核对：
                    # 聚焦控件根窗口必须就是目标，或它是目标的子窗；两条都不成立就不采信。
                    _root_f = int(u.GetAncestor(int(_foc), 2) or 0)
                    _ok_fc = bool(_root_f == h or bool(u.IsChild(h, int(_foc))))
                else:
                    _ok_fc = False
            except Exception:
                _ok_fc = False
        if _ok_fc:
            try:
                _v0 = _fc.GetValuePattern().Value
                if _v0 is not None:
                    return str(_v0)[:maxlen], "focused/valuepattern"
            except Exception:
                pass
            try:
                _t0 = _fc.GetTextPattern().GetText(maxlen)
                if _t0 is not None:
                    return str(_t0)[:maxlen], "focused/textpattern"
            except Exception:
                pass
    except Exception:
        _fc = None
    # 第二通道起按 hwnd 读：只在「能证明这个框就是目标的输入框」时才读。
    # 2026-12-11（review-3 m2，升格必修）：旧实现聚焦通道拿不到证据时，把 top 和 EnumChildWindows
    # 顺序里的第一个 EDIT 直接当原值——浏览器这类「地址栏 + 网页输入框」同进程双 EDIT 窗会读成
    # 地址栏 URL（假红），或读成空地址栏 → _base="" → 追加判据天然绿（假绿）。
    # 兜底顺序固定为：①聚焦控件（同进程 + 祖先/IsChild 链命中目标；UIA 顶层 hwnd 第一通道判过）；
    # ②目标本身就是 EDIT/RichEdit；③目标窗口恰好只有一个 EDIT/RichEdit 子窗（唯一，不是猜）；
    # ④≥2 个子窗且聚焦定位不到 → 返回 None/ambiguous_input，让 type 走「缺原值→未验证」。
    _foc_ok = bool(_foc) and bool(u.IsWindow(_foc))
    if _foc_ok and h:
        # 聚焦控件必须和目标窗口同进程，才算「这个窗口的输入框」；跨进程的焦点（如浏览器
        # 地址栏抢焦点）直接不进候选池，免得把别的程序的文本当原值（review-2 m6：没有兜底）。
        try:
            if _hwnd_pid(_foc) != _hwnd_pid(h):
                _foc_ok = False
        except Exception:
            pass
    _foc_chain_ok = False
    if _foc_ok and h:
        # 同进程还不够：它必须真的挂在目标窗口下（根窗口就是目标，或它是目标的子窗）。
        try:
            _root_f2 = int(u.GetAncestor(int(_foc), 2) or 0)
            _foc_chain_ok = bool(_root_f2 == h or bool(u.IsChild(h, int(_foc))))
        except Exception:
            _foc_chain_ok = False
    _h_is_edit = False
    try:
        _cn_h = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(int(h), _cn_h, 128)
        _h_is_edit = ("Edit" in _cn_h.value) or ("RichEdit" in _cn_h.value)
    except Exception:
        _h_is_edit = False
    _kids = []
    if h and u.IsWindow(h):
        try:
            _cb = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _walk(ch, _l):
                try:
                    _cn = ctypes.create_unicode_buffer(128)
                    u.GetClassNameW(ch, _cn, 128)
                    if ("Edit" in _cn.value) or ("RichEdit" in _cn.value):
                        _kids.append(int(ch))
                except Exception:
                    pass
                return True
            u.EnumChildWindows(h, _cb(_walk), 0)
        except Exception:
            pass
    cands = []
    if _foc_chain_ok:
        cands.append(("focused", _foc))
    if _h_is_edit and all(_v != h for _k, _v in cands):
        cands.append(("top", h))
    if len(_kids) == 1 and all(_v != _kids[0] for _k, _v in cands):
        cands.append(("child", _kids[0]))
    if not cands:
        if len(_kids) >= 2:
            return None, ("ambiguous_input：目标窗口有 %d 个 Edit/RichEdit 子窗（%s），"
                          "聚焦通道没拿到「同进程 + 祖先链」证据，按枚举顺序取第一个可能读错框；"
                          "先把光标放进要写的框再跑" % (
                              len(_kids), ",".join("%d" % _k for _k in _kids[:5])))
        return None, "no_input_hwnd"
    for _kind, _h in cands:
        try:
            import uiautomation as auto
            _prev_to = getattr(auto, "TIME_OUT_SECOND", None)
            try:
                auto.SetGlobalSearchTimeout(0.4)
                c = auto.ControlFromHandle(_h)
                if c is not None and c.ControlTypeName in ("EditControl", "DocumentControl"):
                    try:
                        v = c.GetValuePattern().Value
                        if v is not None:
                            return str(v)[:maxlen], "valuepattern/" + _kind
                    except Exception:
                        pass
                    try:
                        t = c.GetTextPattern().GetText(maxlen)
                        if t is not None:
                            return str(t)[:maxlen], "textpattern/" + _kind
                    except Exception:
                        pass
            finally:
                try:
                    # 2026-12-11（review-1 m3）：全局搜索超时只在本次读数内生效，读完恢复。
                    auto.SetGlobalSearchTimeout(_prev_to if _prev_to is not None else 10)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            _cn = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(_h, _cn, 128)
            if "Edit" not in _cn.value and "RichEdit" not in _cn.value:
                continue
            n = int(u.SendMessageW(wintypes.HWND(_h), 0x000E, 0, 0))   # WM_GETTEXTLENGTH
            b = ctypes.create_unicode_buffer(max(1, n + 1))
            u.SendMessageW(wintypes.HWND(_h), 0x000D, n + 1, b)        # WM_GETTEXT
            return str(b.value or "")[:maxlen], "wm_gettext:" + _cn.value + "/" + _kind
        except Exception:
            pass
        try:
            n2 = int(u.GetWindowTextLengthW(wintypes.HWND(_h)))
            b2 = ctypes.create_unicode_buffer(max(1, n2 + 1))
            u.GetWindowTextW(wintypes.HWND(_h), b2, n2 + 1)
            _cn2 = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(_h, _cn2, 128)
            if "Edit" in _cn2.value or "RichEdit" in _cn2.value:
                return str(b2.value or "")[:maxlen], "getwindowtext:" + _cn2.value + "/" + _kind
        except Exception:
            pass
    return None, "read_failed"


def _focused_input_value(thw=0, maxlen=4000):
    """读「聚焦输入框」的原值，但必须先证明它属于目标窗口（review-2 m7①）。

    与 _read_ui_text 的聚焦通道差别就在这里：那个通道只认「当前焦点控件」，
    目标窗口读不到时它读到的可能是任意程序的输入框——把别人的字当原值，
    追加判据就会拿它比终值，错红错绿都看不出来（C2 那类假绿的复发点）。

    采信条件（全部满足才读）：
      · 聚焦控件有 hwnd → 同进程 + 同目标 hwnd 链（GetAncestor(GA_ROOT)==目标，或它是目标的子窗）；
      · 聚焦控件没有 hwnd（浏览器/UWP 常见）→ UIA 顶层控件 hwnd == 目标。
    返回 (文本, 证据)；不采信或读不到 → (None, 拒因)。
    """
    import ctypes
    u = ctypes.windll.user32
    h = int(thw or 0)
    try:
        _fc = _uia().GetFocusedControl()
    except Exception as _e:
        return None, "聚焦控件读不到（%s）" % str(_e)[:60]
    if _fc is None:
        return None, "没有聚焦控件"
    _foc = int(getattr(_fc, "NativeWindowHandle", 0) or 0)
    _ok, _why = False, "没有目标 hwnd"
    if h:
        if _foc:
            try:
                _same = (_hwnd_pid(_foc) == _hwnd_pid(h))
            except Exception:
                _same = False
            try:
                _root = int(u.GetAncestor(_foc, 2) or 0)
            except Exception:
                _root = 0
            try:
                _child = bool(u.IsChild(h, _foc))
            except Exception:
                _child = False
            _ok = bool(_same and (_root == h or _child))
            _why = "聚焦 hwnd=%s 同进程=%s 根=%s 子窗=%s" % (_foc, _same, _root, _child)
        else:
            try:
                _tlh = int(getattr(_fc.GetTopLevelControl(), "NativeWindowHandle", 0) or 0)
            except Exception:
                _tlh = 0
            _ok = bool(_tlh and _tlh == h)
            _why = "UIA 顶层 hwnd=%s" % _tlh
    if not _ok:
        return None, "聚焦控件不属于目标窗口（%s），它的文本不当原值" % _why
    try:
        _v = _fc.GetValuePattern().Value
        if _v is not None:
            return str(_v)[:maxlen], "focused_verified/valuepattern"
    except Exception:
        pass
    try:
        _t = _fc.GetTextPattern().GetText(maxlen)
        if _t is not None:
            return str(_t)[:maxlen], "focused_verified/textpattern"
    except Exception:
        pass
    return None, "聚焦控件属于目标窗口（%s）但读不到文本" % _why


def _de_gap(s):
    return "".join(ch for ch in (s or "") if not ch.isspace())


def _match_text(text, want, exact):
    """先按原样比；不中再去空白比一次——Windows OCR 对中文按字加空格（「脊 髓」）。"""
    a, b = text or "", want or ""
    if exact:
        if a.strip() == b.strip() or _de_gap(a) == _de_gap(b):
            return True, 0
        return False, -1
    w = a.find(b)
    if w >= 0:
        return True, w
    fb = _de_gap(b)
    if fb and fb in _de_gap(a):
        head = b[:1]
        return True, (a.find(head) if head and head in a else 0)
    return False, -1


def _scan_window_text(window_title="", want="", limit=14):
    """找不到就扫一眼：把窗口里 OCR 认得出的字摊开，别让调用方对着「没有同名元素」盲猜。
    2026-11-29 她原话「找不到可以先看或者扫描，还有试错」。
    跟 _ocr_resolve 的区别：这个是列出全部候选（不判定命中），给人和模型挑。"""
    try:
        import 识屏 as _OCR
        import 目标 as _T
    except Exception as e:
        return None, {"err": "OCR 模块不可用：%s" % e}
    w, why = _T.pick_window(window_title or "")
    if not w:
        return None, {"err": "找不到窗口：%s" % why}
    items, meta = _OCR.ocr_box(w["rect"], hwnd=w.get("hwnd"))
    if items is None:
        return None, {"err": "OCR 识别失败：%s" % meta}
    if want:
        # 有共同字的排前面：她找「文件」时，先把含「文/件」的行递到眼前
        _ws = set(str(want))
        items = sorted(items, key=lambda x: (-len(set(x["text"]) & _ws), x["box"][1], x["box"][0]))
    return items[:limit], meta


def _ocr_resolve(want, window_title="", exact=False):
    """最后一路：对窗口区域做本地 OCR，按「看得见的字」找落点（自绘区/canvas/图片字）。
    只读，不点不写。返回 (回执 dict 或 None, 失败 dict 或 None)。
    失败 dict 一定带 reason：ocr_unavailable / window_not_found / ocr_error / no_text_match。
    2026-11-28 加：同花顺 K 线/盘口这类自绘区，UIA 和 CDP 都拿不到字，只能看屏幕。
    2026-12-12（节点 f91ef855）：--by ocr 显式要文字时低分不丢（keep_low），带 low_confidence；
    引擎被强制关掉时回 ocr_unavailable，不许兜底成 UIA/网页成功。"""
    try:
        import 识屏 as _OCR
        import 目标 as _T
    except Exception as e:
        return None, {"reason": "ocr_unavailable", "why": "OCR 模块不可用：%s" % e}
    # 2026-12-12：引擎被强制关掉时，连轨迹缓存也不许给绿——缓存不是「这次识别成功」，
    # 否则 SPINE_OCR_ENGINE=none 还能拿到 ok:true，就是假绿。
    try:
        _off = getattr(_OCR, "_disabled", None)
        if callable(_off) and _off():
            return None, {"reason": "ocr_unavailable",
                          "why": "OCR 引擎被禁用（SPINE_OCR_ENGINE=none / SPINE_OCR_DISABLE=1），"
                                 "这次不认字、也不拿轨迹缓存冒充识别结果",
                          "ocr": {"ok": False, "state": "unavailable", "reason": "ocr_unavailable",
                                  "engine": "none"}}
    except Exception:
        pass
    w, why = _T.pick_window(window_title or "")
    if not w:
        return None, {"reason": "window_not_found", "why": "找不到窗口：%s" % why}
    # 2026-11-28.13 轨迹缓存：认过的字先验指纹，验过了直接给坐标（OCR 一次 2-4 秒，能省就省）
    try:
        import 轨迹 as _trace
        _hit = _trace.recall(w, want)
        if _hit:
            # 2026-12-12（review-1 C1）：缓存回执把当初的 score 带出来——缓存命中没有重新
            # 识别，把握只能等于当初记下的那份信息。
            # 2026-12-12（review-3 C1）：这里**不再自己比数字**。以前这段是
            # `float(_hs) < _LOW_CONF_SCORE` 加一句「缺 n_hits 不清零」，与 _low_conf(0.90)
            # 在 (0.70, 1 命中) 与 (0.97, 缺 n_hits) 两种组合上结论相反：同一份回执，
            # 「点不点」有两套答案。判把握只认 _low_conf 一处，缺字段由它按「未知＝没把握」判。
            _hs = _hit.get("score")
            _hn = _hit.get("n_hits")
            _hl = _low_conf({"source": "trace", "score": _hs, "n_hits": _hn})
            _rtr = {"contract": _receipt_api_version(), "window": w.get("title"), "want": want,
                    "layer": "trace", "source": "trace", "state": "ok",
                    "ok": True, "at": _hit["at"], "box": _hit["box"], "score": _hs,
                    "n_hits": _hn, "low_confidence": _hl,
                    "hits": _hit["hits"], "anchor": _hit["anchor"], "ms": 0,
                    "note": "坐标来自轨迹缓存（窗口画面指纹验证过），不是这次重新识别的"}
            if _hl:
                # review-3 M2：缓存命中也要说清「为什么没把握」，不能只丢一个 true 出去
                _rtr["why"] = _low_conf_why(_hs, _hn)
            return _rtr, None
    except Exception:
        pass
    hits, meta = _OCR.find_text(w["rect"], want, exact=exact, hwnd=w.get("hwnd"), keep_low=True)
    if hits is None:
        _md = meta if isinstance(meta, dict) else {}
        _rsn = _md.get("reason")
        if _rsn not in ("ocr_unavailable", "ocr_error"):
            _rsn = "ocr_error"
        return None, {"reason": _rsn,
                      "why": "OCR 识别失败：%s" % (meta,), "ocr": meta}
    base = {"contract": _receipt_api_version(), "window": w.get("title"), "want": want,
            "ocr": meta, "layer": "ocr", "source": "ocr", "state": "ok"}
    if not hits:
        return None, {"reason": "no_text_match",
                      "why": "OCR 在这块区域没找到「%s」（识别到 %d 行）"
                             % (want, (meta or {}).get("n", 0)), "ocr": meta}
    h = hits[0]
    # review-2 C1：判把握只走一处语义（本模块 _low_conf）——多命中 / 无分数 / 低分都在那里判。
    # 直读回执与缓存回执因此对同一份信息给同一结论（_测试_把握线_20261128 逐对锁住）。
    _low_h = _low_conf({"source": "ocr", "score": h.get("score"), "n_hits": len(hits)})
    h["low_confidence"] = _low_h
    if not _low_h:
        # 2026-12-12（review-1 C1）：低置信命中不写轨迹缓存，否则第二次会按缓存坐标
        # 无声点下去。宁可下次重认一遍。
        try:
            import 轨迹 as _trace2
            _trace2.remember(w, want, h["center"], h["box"], source="ocr",
                             score=h.get("score"), n_hits=len(hits))
        except Exception:
            pass
    base.update({"ok": True, "at": h["center"], "box": h["box"], "text": h["text"],
                 "score": h["score"], "n_hits": len(hits),
                 "low_confidence": bool(h.get("low_confidence")),
                 "note": "坐标来自屏幕 OCR，不是控件身份；不确定就先 --dry 看一眼"})
    if _low_h:
        # review-3 M1：措辞与数字统一走 _low_conf_why（印真闸 0.90），不在这里另拼一份
        base["why"] = _low_conf_why(h.get("score"), len(hits))
    if len(hits) > 1:
        base["candidates"] = [{"text": x["text"], "at": x["center"], "score": x["score"],
                               "low_confidence": bool(x.get("low_confidence"))}
                              for x in hits[:8]]
    return base, None


def verify_cmd():
    """verify --text <期望串> [--window <标题>] [--exact] [--by auto|uia|web]：回读文字，证明字真进去了。
    2026-11-28（A2 补）：以前只读「焦点控件」——网页（Edge/Electron）控件上常没有 TextPattern，
    一律 text_unreadable，等于对网页完全不可验。现在 auto：UIA 焦点 → CDP 正文（网页）。
    """
    _want = str(arg("--text", "") or "")
    if not _want:
        # 2026-12-13：与 type 的缺 text 同一形状（改前：type 用 empty_text+hint，
        # verify 也用 empty_text 但文案不同；现在 reason 统一 missing_arg，原 reason 留 legacy 字段）。
        _b = _VP.缺参("verify", ["text"], "verify 没有要核对的字（--text 为空）",
                      "写法：verify --window 标题 --text 期望出现的字",
                      _VERB_ARGS.get("verify"))[1]
        _b["legacy_reason"] = "empty_text"
        return 2, json.dumps(_b, ensure_ascii=False)
    _win = str(arg("--window", "") or "")
    _by = str(arg("--by", "auto") or "auto").lower()
    _exact = has("--exact")
    t0 = time.time()
    engines = []
    text = None; engine = None; info = None
    fg = fg_title() or ""
    if _by in ("auto", "uia"):
        if _win and not fg_is_target(_win):
            engines.append({"engine": "uia", "skip": "foreground_not_target", "foreground": fg})
        else:
            text, engine, info = _read_ui_text()
            engines.append({"engine": engine, "focus": info})
    found, where = (False, -1)
    if text is not None:
        found, where = _match_text(text, _want, _exact)
    if not found and _by in ("auto", "web"):
        try:
            import 目标 as _T
            w, wwhy = _T.pick_window(_win) if _win else (None, "没给 --window")
            if not w:
                engines.append({"engine": "cdp-dom", "why": "按 --window「%s」找不到窗口：%s" % (_win, wwhy)})
            else:
                wt, wi = _T.web_text(w)
                if wt is None:
                    engines.append({"engine": "cdp-dom", "why": str(wi)[:160]})
                else:
                    text, engine, info = wt, "cdp-dom", wi
                    found, where = _match_text(text, _want, _exact)
                    engines.append({"engine": engine, "page": wi})
        except Exception as e:
            engines.append({"engine": "cdp-dom", "why": "%s:%s" % (e.__class__.__name__, str(e)[:100])})
    if not found and _by in ("auto", "ocr"):
        # 自绘区/图片字：UIA 和 CDP 都没有字，只能看屏幕（本地 OCR，不联网）
        try:
            import 识屏 as _OCR
            import 目标 as _T
            w, wwhy = _T.pick_window(_win) if _win else (None, "没给 --window")
            if not w:
                engines.append({"engine": "ocr", "why": "按 --window「%s」找不到窗口：%s" % (_win, wwhy)})
            else:
                items, ometa = _OCR.ocr_box(w["rect"], hwnd=w.get("hwnd"))
                if items is None:
                    engines.append({"engine": "ocr", "why": str(ometa)[:160]})
                else:
                    text = "\n".join(x["text"] for x in items)
                    engine, info = "ocr", {"ms": (ometa or {}).get("ms"), "lines": len(items)}
                    found, where = _match_text(text, _want, _exact)
                    engines.append({"engine": engine, "ocr": info})
                    if not found:
                        # Windows OCR 认不出计算器那种大字号数字（只读到 5 行），再用 RapidOCR 兜一次
                        items2, ometa2 = _OCR.ocr_box(w["rect"], hwnd=w.get("hwnd"), engine="rapid")
                        if items2:
                            t2 = "\n".join(x["text"] for x in items2)
                            f2, w2 = _match_text(t2, _want, _exact)
                            engines.append({"engine": "ocr-rapid",
                                            "ocr": {"ms": (ometa2 or {}).get("ms"), "lines": len(items2),
                                                    "found": bool(f2)}})
                            if f2:
                                text, engine, info, found, where = t2, "ocr-rapid", {"lines": len(items2)}, True, w2
        except Exception as e:
            engines.append({"engine": "ocr", "why": "%s:%s" % (e.__class__.__name__, str(e)[:100])})
    ms = int((time.time() - t0) * 1000)
    if text is None:
        return 1, json.dumps({"ok": False, "reason": "text_unreadable", "engine": engine,
                              "engines": engines, "ms": ms,
                              "why": "拿不到能核对的文字（试过 %d 条路）——不能证明也没法否认" % len(engines),
                              "hint": "网页用 --by web（要浏览器带 --remote-debugging-port）；原生窗口先 click 到真正的输入框"},
                             ensure_ascii=False)
    out = {"ok": bool(found), "found": bool(found), "expect": _want,
           "where": where, "len": len(text), "engine": engine, "focus": info,
           "engines": engines, "ms": ms, "preview": text[:120]}
    if not found:
        if _exact:
            out["reason"] = "text_mismatch"
            out["why"] = "全文不等于期望串（读到 %d 字，前 120 字：%r）" % (len(text), text[:120])
        else:
            out["reason"] = "text_not_found"
            out["why"] = "回读到的文字里没有期望串（读到 %d 字，前 120 字：%r）" % (len(text), text[:120])
        return 9, json.dumps(out, ensure_ascii=False)
    return 0, json.dumps(out, ensure_ascii=False)


DESKTOP_CLASSES = ("Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32", "Shell_TrayWnd")


def window_at(x, y):
    """坐标落在哪个顶层窗口上。返回 (hwnd, class, title)。
    2026-11-21：队友实测「几何件在壁纸上给假候选，线上 9/10 落在记事本窗口外，
    不加断言点击会送到桌面」——点击前必须知道目标是不是一个真实窗口，而不是桌面。"""
    import ctypes
    from ctypes import wintypes

    class PT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    u = ctypes.windll.user32
    h = u.WindowFromPoint(PT(int(x), int(y)))
    if not h:
        return 0, "", ""
    root = u.GetAncestor(h, 2) or h  # GA_ROOT = 2
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(root, cls, 256)
    n = u.GetWindowTextLengthW(root)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(root, buf, n + 1)
    return root, cls.value, buf.value


def is_desktop(win_class):
    c = win_class or ""
    return any(d in c for d in DESKTOP_CLASSES)


# 2026-11-22（吸收 Kimi 建议里真正有用的那半句）：候选中心点的控件类型校验。
# 我们原来只做 WindowFromPoint（查「是不是窗口」），没查「中心点上是什么控件」。
# 集合刻意宽松：真实界面上大量可点区域不是标准控件，硬拒会误伤正常点击。
# 2026-11-22（独立验收 #50477c 的批评，它说得对）：
# 上一版为了消除 P4 的「不一致」，把容器类（Pane/Window/Group/List/Image）也塞进了可点集合，
# 结果 type_clickable 恒为 true、--strict-type 在空白 Pane 上照样放行 → 这个闸等于没开。
# 现在改成**闭合的叶子集合**：只有「本体可点」的控件类型才算 true；
# 容器类一律 false。想点容器（网页空白、窗格）就别加 --strict-type。
CLICKABLE_TYPES = {
    "ButtonControl", "MenuItemControl", "ListItemControl", "TreeItemControl",
    "TabItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl",
    "ComboBoxControl", "EditControl", "DocumentControl",
    "SplitButtonControl", "MenuItemBase", "ListItemBase",
}

# 2026-11-22（独立验收会话指出 type_clickable 区分度太低）：
# 容器类（Group/Pane/Window）被判 type_clickable=true 是合理的——点它内部也算点它，
# 但这也意味着「几乎任何位置都 true」，于是它**只能当粗筛，不能当安全判据**。
# 所以再给一个更有区分度的字段：is_leaf —— 这个坐标上是不是**叶子控件**（按钮/菜单项这类本体）。
LEAF_TYPES = {
    "ButtonControl", "MenuItemControl", "ListItemControl", "TreeItemControl",
    "TabItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl",
    "ComboBoxControl", "EditControl", "TextControl", "ImageControl",
    "SplitButtonControl", "ListItemBase",
}


def _ctrl_rect(c):
    try:
        r = c.BoundingRectangle
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        return None


def _class_at_point(x, y):
    """2026-11-29：落点窗口的类名（走 window_at，避开 WindowFromPoint 的 DPI/结构体坑）。"""
    try:
        _w = window_at(int(x), int(y))
        return (_w[1] or "") if _w else ""
    except Exception:
        return ""


_UIA_SKIP_CLASSES = ("Engine", "UnityWndClass")   # Unity 游戏没有 UIA 树，钻它一次要 0.5~1.5s
_CUR_WIN_CLASS = ""   # guard_common 每次都写：这次操作落在什么类的窗口上


def _pick_inner(best, x, y):
    """在一层子控件里挑「包含该点、面积最小」的那个；挑不到（或读不到子控件）返回 None。

    债 core-control-hit-loop-duplicate（2026-12-14）：原来 `_ctrl_at_deepest` 与
    `control_chain_at` 各写一遍这段循环，两处都要各自维护「跳过哪些类/面积怎么比」。
    现在这里只回答「这一层挑谁」——跳过类由调用方在入口判（_UIA_SKIP_CLASSES），
    深度由调用方的 range(depth) 管。
    """
    try:
        kids = best.GetChildren() or []
    except Exception:
        return None
    pick = None
    pick_area = None
    for k in kids:
        r = _ctrl_rect(k)
        if not r:
            continue
        l, t, rr, b = r
        if not (l <= x <= rr and t <= y <= b):
            continue
        area = max(1, (rr - l) * (b - t))
        if pick_area is None or area < pick_area:
            pick, pick_area = k, area
    return pick


def _ctrl_at_deepest(x, y, depth=6):
    """从 ControlFromPoint 的控件往下钻到「包含该点、面积最小」的那一层。
    2026-11-22（#cddedc 剪辑线实测）：ControlFromPoint 在资源管理器详细列表里返回的是
    列表容器/首项，不是 (x,y) 真正压着的那一项——导致 control_before == control_after 的假失败。
    2026-11-29：Unity 窗口（类名 Engine）没有 UIA 树，GetChildren/GetNextSibling 每次 0.2~0.5s，
    一次 drag 四趟白等 2.3s——先按类名短路，直接返回 None（判定本来也只会得到 WindowControl）。"""
    if _CUR_WIN_CLASS in _UIA_SKIP_CLASSES or _class_at_point(x, y) in _UIA_SKIP_CLASSES:
        return None
    u = _uia()
    c = u.ControlFromPoint(int(x), int(y))
    if not c:
        return None
    best = c
    for _ in range(depth):
        pick = _pick_inner(best, x, y)
        if pick is None:
            break
        best = pick
    return best


def control_chain_at(x, y, depth=6):
    """从「落点上的控件」一路往下到最深的子控件，返回 ["类型:名字", ...]。
    2026-11-22（#cddedc）：单看最深一层会被按钮里的 Text 标签骗（点按钮最深是 TextControl:7，
    而焦点落在 ButtonControl:七）；单看最浅一层会把容器里换项当成「没变」。
    判定要用整条链——焦点只要落在这条链上就算点中，链变了就算身份变了。"""
    if _CUR_WIN_CLASS in _UIA_SKIP_CLASSES or _class_at_point(x, y) in _UIA_SKIP_CLASSES:
        return []
    try:
        u = _uia()
        c = u.ControlFromPoint(int(x), int(y))
        if not c:
            return []
        chain = []
        best = c
        for _ in range(depth):
            chain.append("%s:%s" % (best.ControlTypeName, (best.Name or "")[:24]))
            pick = _pick_inner(best, x, y)
            if pick is None:
                break
            best = pick
        return chain
    except Exception:
        return []


def control_at(x, y):
    """这个坐标上现在是哪个控件（"类型:名字"）。点完用它判断「点到的东西变了没有」。
    2026-11-22：改为钻到最深一层（容器 → 具体项/按钮），否则同一容器里换项会被当成「没变」。"""
    try:
        c = _ctrl_at_deepest(int(x), int(y))
        if not c:
            return None
        return "%s:%s" % (c.ControlTypeName, (c.Name or "")[:24])
    except Exception:
        return None


def _last_json(blob):
    """挑最后一块 JSON 回执，**始终返回 dict**（抓不到给一份合成拒绝回执）。

    2026-12-13（债 core-json-scrape-clones）：抓取逻辑收到 回执解析.解析（唯一实现），
    本函数只剩「失败时怎么说话」这一件事。

    为什么返回 dict 而不返回 None：本文件有 8 处直接 `_last_json(b).get(...)`
    （3911 / 7574 / 12469 / 12674 / 13375 / 13844 / 4807 / 13115），改成 None 会在那些
    地方炸 AttributeError。要 None 语义的调用方用 _parse_json_blob。
    """
    _r = _回执.解析(blob, expect="last")
    if _r["ok"] and isinstance(_r["data"], dict):
        return _r["data"]
    # 2026-12-12（节点 1a12a1ca）：非 JSON 输出也要带 why。why 只取最后一行原文，不改写。
    _tail = [x.strip() for x in (blob or "").splitlines() if x.strip()]
    _why = ("子进程没给 JSON 回执（%s）；最后一行：%s" % (_r["kind"], _tail[-1][-180:])
            if _tail else "子进程没有任何输出")
    return {"ok": False, "reason": "no_receipt", "kind": _r["kind"],
            "why": _why, "raw": (blob or "")[-160:]}


def is_edit(info):
    return bool(info) and ("Edit" in info or "Document" in info)


def find_address_bar(win_title):
    """在窗口里找地址栏编辑框（Win11 资源管理器：EditControl, Name='地址栏', AutomationId='1001'）。"""
    if not win_title:
        return None
    try:
        ua = _uia()
        win = ua.WindowControl(searchDepth=1, SubName=win_title)
        if not win.Exists(1, 1):
            return None
        for kw in ({"Name": "地址栏"}, {"AutomationId": "1001"}):
            try:
                c = win.EditControl(**kw)
                if c.Exists(1, 1):
                    return c
            except Exception:
                pass
        try:
            c = win.EditControl(searchDepth=12, RegexName=r"地址|Address")
            if c.Exists(1, 1):
                return c
        except Exception:
            pass
        return None
    except Exception:
        return None


def focus_control(ctl):
    """UIA SetFocus，并回读焦点确认真落上了。"""
    try:
        ctl.SetFocus()
        time.sleep(0.25)
        return is_edit(focused_info())
    except Exception:
        return False


def click_in_control(ctl, fx=0.55, fy=0.5):
    """点控件内部某相对位置。地址栏点靠右一点（0.55），避开左边图标和已选中的文字 ——
    实测这条路径能稳定拿到 EditControl:地址栏。"""
    try:
        r = ctl.BoundingRectangle
        if not r:
            return False, 0, 0
        w, h = r.right - r.left, r.bottom - r.top
        if w < 4 or h < 4:
            return False, 0, 0
        # 2026-12-06 fix-3（m4）：比例 → 像素原来在本文件里内联写成 int(r.left + w*fx)，
        # 和 坐标.rel_to_screen 是两份算法（坐标模块修了这里不修就又不一致）。改走 坐标.rect_point。
        try:
            x, y = _XY.rect_point((r.left, r.top, r.right, r.bottom), fx, fy)
        except Exception:
            x, y = int(r.left + (w - 1) * fx), int(r.top + (h - 1) * fy)
        # 2026-12-06 fix-2（C2）：控件内坐标点到的是 UIA 控件的屏幕位置，谁吃输入照样看进程权限。
        _gate_ic = gate_before_motor("click_in_control", None, x, y)
        if _gate_ic:
            return False, 0, 0
        rc, _blob = run_motor("-Action", "click", "-X", str(x), "-Y", str(y))
        return rc == 0, x, y
    except Exception:
        return False, 0, 0


def key_cmd():
    """key 动词：保证「谁在前台、谁有焦点」，再发键；地址栏类目标不靠 ^L 加速键。"""
    keys = arg("--keys", "")
    # 2026-11-26（剪辑师实测 BUG 2）：不给 --keys 时 sent 为空却 ok:true —— 同「空动作报成功」。
    if not str(keys or "").strip():
        return 2, json.dumps({"ok": False, "reason": "empty_keys", "sent": "",
                              "why": "key 没有要发的键（--keys 为空）：一个键都没发，不算成功",
                              "hint": "写法：key --window <标题> --keys ENTER / ^s / ctrl+shift+s"}, ensure_ascii=False)
    want_window = arg("--window", "")
    _dpi()
    win = want_window or fg_title()
    _dry0 = has("--dry")
    _would_focus = None
    # 0) 2026-11-28.45：key 必须知道发给谁。
    # 以前不带 --window 就打给「当时的前台」——实测 alt+n 落进 DSH 输入框（干净会话踩的）。
    _kw = arg("--window", "") or arg("--name", "")
    if not _kw and not has("--fg"):
        return 2, json.dumps({
            "ok": False, "reason": "missing_window",
            "why": "key 必须给 --window（键会发给前台，前台可能不是你想的那个窗口）",
            "next": "带上目标窗口标题；确实要发给当前前台就显式加 --fg",
            "next_cmd": "python 脊髓统.py key --window <标题片段> --keys %r" % (arg("--keys", "") or "ENTER"),
        }, ensure_ascii=False)
    # 1) 前台守卫：SendKeys 只打前台。前台不是目标窗口就拒绝 —— 键打进别人窗口比按错更糟。
    #    2026-11-23（t5 F7）：--dry 不置前，只回报 would_focus（干跑连她的前台都不能动）。
    if want_window:
        # 2026-12-11 假红判据：--window 给纯数字 hwnd 时按「同一进程」判归属，
        # 不再要求前台标题字符串相等（前台常是该进程的子窗，标题永远对不上）。
        _numw = str(want_window).strip().isdigit()
        def _fg_ok():
            if _numw:
                return fg_is_target(want_window)
            return want_window.lower() in (fg_title() or "").lower()
        fg = fg_title() or ""
        if not _fg_ok():
            if _dry0:
                _would_focus = want_window
            else:
                focus_window(want_window)
                # 2026-12-12（P18 fix-3 / 复审 C1）：固定等 200ms 换成轮询同一个判据（上限不变）。
                # 置前通常几十毫秒就到位，等一下只是一直白等；判据仍是下面那句 _fg_ok()。
                _fw0 = time.perf_counter()
                while True:
                    fg = fg_title() or ""
                    if _fg_ok() or (time.perf_counter() - _fw0) >= 0.2:
                        break
                    time.sleep(0.01)
        if (not _dry0) and not _fg_ok():
            return 1, json.dumps({"ok": False, "why": "前台不是目标窗口，拒绝发键（键会打进别人窗口）",
                                  "want": want_window, "foreground": fg,
                                  "hint": "先 spine focus --window，或核对窗口标题"}, ensure_ascii=False)
    f0 = focused_info()
    mark("前台闸", True, window=win)
    # 2026-11-23（动作模型落地）：key 原来没有 --dry，plan run --dry 一步步传下 --dry 时
    # 键照样真发（实测干跑把 F3 打进了她的行情窗口）。--dry 必须一个键都不发，
    # 连 addressbar 的鼠标点击也不能做。
    if _dry0:
        _drd = {"ok": True, "dry": True, "keys": keys, "window": win,
                "focus": f0, "would_send": keys,
                "why": "--dry：只判前台与焦点，没有发键"}
        if _would_focus:
            _drd["would_focus"] = _would_focus
        _drd = _stamp_handle(_drd)
        return 0, json.dumps(_drd, ensure_ascii=False)
    norm = (keys or "").strip().lower().replace(" ", "")
    # 2026-11-28.44：SendKeys 的修饰前缀（!Alt ^Ctrl +Shift）原来被当普通字符打进正文
    # （实测 !{F4} 把「!」打进记事本）。这里统一翻成 ctrl+/alt+/shift+ 写法。
    _sm = re.match(r"^([!^+]{1,3})(\{?[\w]+\}?)$", (keys or "").strip())
    if _sm:
        _mods = {"!": "alt+", "^": "ctrl+", "+": "shift+"}
        _base = _sm.group(2).strip("{}")
        _pre = "".join(_mods.get(ch, "") for ch in _sm.group(1))
        keys = _pre + _base
        norm = keys.strip().lower().replace(" ", "")
    want_addr = norm in ("^l", "ctrl+l", "l+ctrl", "{ctrl}l")
    want_edit = want_addr or has("--ensure-edit")
    method, addr = "sendkeys", None
    if want_edit:
        addr = find_address_bar(win)
        if addr is not None:
            if focus_control(addr):
                method = "uia-setfocus"
            else:
                _ok, _x, _y = click_in_control(addr, 0.55, 0.5)
                if _ok:
                    method = "click-addressbar"
            time.sleep(0.2)
    f1 = focused_info()
    mark("焦点", is_edit(f1), focus=f1)
    # 2) 只有「^L 且焦点已经被我们落到地址栏」才算完成：目标状态（地址栏进入输入态）已经达成，
    #    再发一遍 ^L 反而会把它切回去（Win11 的 ^L 是切换语义）。
    #    注意不覆盖 --ensure-edit 的普通按键：那种情况只是要求「发键前先有个编辑框有焦点」，键还是要发。
    if want_addr and is_edit(f1) and method != "sendkeys":
        _edit_ready = True
        try:
            _edit_ready = bool(addr is not None and addr.GetValuePattern() is not None)
        except Exception:
            _edit_ready = True
        mark("回读焦点", True, method=method)
        return 0, json.dumps({"ok": True, "sent": "", "method": method, "edit_ready": _edit_ready,
                              "focus_before": f0, "focus_after": f1, "window": win,
                              "why": "焦点已在地址栏编辑框，不再发 ^L（避免把地址栏切回非编辑态）；要输入请接着 spine type"},
                             ensure_ascii=False)
    # 3) 其余键照发，但要报「发给了谁」
    # 2026-12-06 fix-4（C1）：把目标窗口一起交给动作层——键是发给**焦点窗口**的，
    # 不给 -Hwnd 时 run_motor 只能退回前台窗口判完整性（前台在这一步已被守卫校验过，
    # 但显式传更准确：窗口标题命中多个同名窗口时，前台可能不是要找的那个）。
    _kh = 0
    try:
        _kh = int(_spec_hwnd(_kw) or 0) if _kw else 0
    except Exception:
        _kh = 0
    _kargs = ("-Action", "key", "-Keys", keys) + (("-Hwnd", str(_kh)) if _kh else ())
    rc2, b2 = run_motor(*_kargs)
    mark("发键", rc2 == 0, keys=keys)
    if rc2 == 6:
        # 2026-12-13：脊髓锁被占 —— 同一构造、同一退出码（6），四处一字不差，只有 waiter 不同。
        return _锁.RC_LOCK_BLOCKED, json.dumps(_锁.锁被占(
            _锁坐("key"), 准谁=_脊髓锁主, 等多久可再试=_脊髓锁等多久, 被占的东西=_脊髓锁东西,
            where="key", hint="等驱动结束再试；--dry 可先排练"), ensure_ascii=False)
    if rc2 == 2:
        # 2026-12-06 fix-4（C1）：提权闸的拒绝回执必须原样透出。
        # 原来这里直接往下走、自己重写一份 out，把 need_user / reason 洗成了「failed」——
        # 调用方看不到「目标进程权限高、一个键都没发」，等于拒绝被吞。
        _g2 = _last_json(b2)
        if str(_g2.get("step") or "") == "gate":
            _g2.update({"sent": keys, "via": "key_cmd", "window": win,
                        "focus_before": f0})
            return 2, json.dumps(_g2, ensure_ascii=False)
    time.sleep(0.25)
    f2 = focused_info()
    # 2026-11-21 修（D4）：键发出去 != 键落到了。被全局热键截走时焦点会跳到别的窗口/控件，
    # 那时原来也报 ok:true（实测 Ctrl+A 被钉钉截图热键截走、输入框一个字没删）。
    # 判据：发键前后焦点控件类型必须一致；换了类型就判「没落到」，并把前后焦点写进回执。
    def _ctype(s):
        return (s or "").split(":", 1)[0].strip()
    focus_kept = (not f0) or (_ctype(f0) == _ctype(f2))
    # 2026-11-21 修（D4 残留，我手测发现）：焦点在同一类控件上时，键"发出去了"仍被报 ok:true。
    #  实测：焦点在工具栏 ButtonControl:列表 上按 {END}，回执 ok:true/focus_kept:true，
    #  但一个字都没落进文本。焦点前后同类型 => 原来的判据看不到"键根本没进编辑区"。
    #  新判据：文本编辑类键（单字符 / ^a^c^v^x^z / 方向 / Home/End / Backspace/Delete）
    #  要求发键前焦点就在可输入控件里；不在就判没落到，并报当前焦点。
    #  不含 ENTER/TAB/ESC/F1-12/Space：那些本来就该打在按钮和菜单上。
    _edit_key = bool(re.fullmatch(r"(\^[acvxz]|[a-z0-9]|\{(home|end|left|right|up|down|backspace|delete)\})", norm))
    _focus_editable = is_edit(f0) if f0 else None
    out = {"ok": rc2 == 0 and focus_kept, "sent": keys, "method": method,
           "focus_before": f0, "focus_after": f2, "focus_kept": focus_kept,
           "focus_editable": _focus_editable, "text_key": _edit_key,
           "window": win, "note": b2[-120:]}
    if _edit_key and _focus_editable is False:
        out["ok"] = False
        out["why"] = "焦点不在可输入控件（当前 " + str(f0) + "）：这是文本编辑类键，打不进任何输入框，不算落到目标上"
    # 2026-12-01：Alt+助记键把菜单展开时，焦点必然从正文移到菜单项——那正是成功的样子。
    # 以前它被当成「焦点变了＝没落到目标」，于是 Alt+E 明明打开了菜单却报 ok:false。
    _menu_opened = bool(re.match(r"^(Menu|PopUp)", str(_ctype(f2) or "")))
    if rc2 == 0 and not focus_kept and _menu_opened:
        out["ok"] = True
        out["menu_opened"] = True
        out["why"] = ("键发出去了，焦点从 %s 移到 %s——菜单被展开时就是这样，不是失败。"
                      "要选具体项，接着按项助记键，或直接用 spine menu --path \"编辑(E)/查找(F)\" 一次走完"
                      % (_ctype(f0), _ctype(f2)))
    elif rc2 == 0 and not focus_kept:
        out["why"] = "键发出去了但焦点变了（" + _ctype(f0) + " → " + _ctype(f2) + "）：可能被全局热键截走或目标窗口失焦，不算落到目标上"
    if want_addr:
        out["ok"] = (rc2 == 0) and is_edit(f2)
        if not out["ok"]:
            out["why"] = "发了 ^L 但焦点没进编辑框（键没到地址栏）：先 spine click 地址栏再 key，或直接 spine type"
    mark("回读焦点", bool(out.get("ok")), focus_after=f2)
    out = _stamp_handle(out)
    return rc2, json.dumps(out, ensure_ascii=False)


def snap_input_box(blob, kind):
    """2026-11-22（#48d0ac 四）：检测器给的 input_box 框可能整片偏下（实测 DSH 偏 58px，
    框中心落在输入框下方 → 点不进去）。当窗口里有可输入的焦点控件、且与候选框水平高度重叠时，
    用焦点控件矩形作为权威框插到第一位（src=focus_rect, score=1.0）。
    只在 kind 为空或 input_box 时做；焦点不在可输入控件上就原样返回。"""
    if kind and kind != "input_box":
        return blob
    try:
        d = json.loads(blob)
    except Exception:
        return blob
    if not isinstance(d, dict):
        return blob
    cands = d.get("candidates") or []
    rect, fi = focused_rect()
    if not rect or not is_edit(fi):
        return blob
    wl, wt, wr, wb = rect
    wwin = str(d.get("window") or "").replace("(printwindow)", "").strip()
    if wwin:
        cur = fg_title() or ""
        if wwin not in cur and cur not in wwin:
            return blob
    top = (cands[0].get("box") if cands else None) or [wl, wt, wr - wl, wb - wt]
    tl, tt, tw, th = top
    ov = max(0, min(wl + (wr - wl), tl + tw) - max(wl, tl))
    if tw <= 0 or ov / float(tw) < 0.6:
        return blob
    snapped = {"box": [wl, wt, wr - wl, wb - wt], "score": 1.0, "src": "focus_rect",
               "role": (fi or "").split(":", 1)[0], "text": (fi or "").split(":", 1)[1] if ":" in (fi or "") else ""}
    d["candidates"] = [snapped] + [c for c in cands if c.get("box") != snapped["box"]]
    d["snapped"] = {"why": ("焦点输入控件即输入区（没有其它候选，直接采用它）" if not cands
                             else "检测框与焦点输入控件水平重叠 %.0f%%，用焦点矩形校正" % (100.0 * ov / tw)),
                    "from": top, "to": snapped["box"]}
    # 2026-11-27（剪辑师实测：candidates 里有 DocumentControl score 1.0，回执却 ok:false +
    # 「没检测到符合输入框尺寸的控件」——「看见了却说没看见」，调用方只能绕回 elements）。
    # 这里补的是同一个输入控件：既然把它作为权威框插到第一位，ok/why 必须跟着改，否则前后自相矛盾。
    if not d.get("ok") or d.get("why"):
        _oldwhy = d.get("why")
        d["ok"] = True
        d.pop("why", None)
        d["why_fixed"] = ("原来报「%s」，但焦点输入控件就是输入区（%s），已按它返回 ok:true"
                          % (_oldwhy, (fi or "").split(":", 1)[0]) if _oldwhy else
                          "焦点输入控件就是输入区（%s），已按它返回 ok:true" % ((fi or "").split(":", 1)[0]))
    return json.dumps(d, ensure_ascii=False)


def see():
    kind = arg("--kind"); tpl = arg("--tpl")
    # 2026-12-06 fix-3：win 原来只在「不带 --tpl」的分支里赋值，带 --tpl 走 --click 时
    # 校验回落里读 win 直接 UnboundLocalError（rc=-1，闸都没轮到）。两个分支都要它，先绑。
    win = arg("--window", "")
    if tpl:
        rc, blob = run_py("手眼.py", "see", tpl)
    else:
        # 2026-11-19：默认只截前台窗口（整屏 12.5s → 窗口内 1.1s）
        if not win and not has("--full"):
            win = fg_title() or "@fg"
        # 2026-11-26（剪辑师实测报的）：窗口最小化时 printwindow 会截出一张 237x39 的废图
        # （offset [-32000,-32000]），然后 why 说「窗口里没检测到输入框」——把排查带向控件识别坏了的方向。
        # 最小化窗口根本没有可看的画面，直接拒，别截图。
        if win:
            try:
                _hsee = _hwnd_for_title(win.replace("(printwindow)", "").strip())
                if _hsee:
                    import ctypes as _ctsee
                    if _ctsee.windll.user32.IsIconic(int(_hsee)):
                        try:
                            import ctypes as _ctt
                            _bt = _ctt.create_unicode_buffer(256)
                            _ctt.windll.user32.GetWindowTextW(int(_hsee), _bt, 256)
                            _tsee = _bt.value or win
                        except Exception:
                            _tsee = win
                        return 2, json.dumps({
                            "ok": False, "reason": "window_minimized",
                            "window": win, "hwnd": int(_hsee),
                            "why": "窗口「%s」最小化中（IsIconic=true，offset [-32000,-32000]），没有可看的画面——"
                                   "要看得先还原（ShowWindow(hwnd,9) 或点任务栏），已拒绝、未截图、未移动鼠标" % _tsee,
                        }, ensure_ascii=False)
            except Exception as _esee:
                try:
                    with open(os.path.join(HERE, "脊髓统-异常.log"), "a", encoding="utf-8") as _lf:
                        _lf.write("%s SEE-MIN-CHECK-ERR %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), _esee))
                except Exception:
                    pass

        # 2026-11-27（剪辑师实测报的）：Chromium/Electron 窗口 printwindow 只能截到空白，
        # 回执又只说「建议改用 CDP」不给端口——读的人容易当成「脊髓做不了网页」，于是绕开脊髓写脚本。
        # 这里先问一次 CDP：有 page 就不截图，直接给端口 + 下一条命令。
        if win:
            _cdp, _cdpwhy = _cdp_for_window(win.replace("(printwindow)", "").strip())
            if _cdp:
                # 2026-12-14（她「叫你完成脊髓可视化」）：CDP 通道原来一条 HUD 事件都不发，
                # 对 Electron/Chromium 窗口的每次 see/click 屏幕上都没有框，看起来像可视化没做。
                # 这里补发 start（与视觉通道同一套 HUD、同一条 trace 账本），框住同一个窗口。
                try:
                    _hc, _rc = _ev_start_target("see")
                    if _hc or _rc:
                        _ev_emit("start", "see", target_hwnd=_hc, target_rect=_rc)
                except Exception:
                    pass
                _pcmd = 'python 脊髓.py --info --window "%s"' % win
                return 2, json.dumps({
                    "ok": False, "reason": "use_cdp", "channel": "cdp",
                    "window": win, "cdp": _cdp,
                    "why": "窗口「%s」是 Chromium/Electron（页面「%s」在 CDP 端口 %d）——截图看不出网页结构，"
                           "这次没截图也没动鼠标。它只有走 CDP 才准：%s；点元素用 "
                           "脊髓统.py click --name \"<元素名>\" --window \"%s\"（同一条 CDP 路）"
                           % (win, _cdp.get("page") or "?", _cdp.get("port") or 0, _pcmd, win),
                    "next": [_pcmd,
                             'python 脊髓统.py find --name "<元素名>" --window "%s" --by web' % win,
                             'python 脊髓统.py click --name "<元素名>" --window "%s" --by web --dry' % win],
                    "note": "脊髓.py 是控制台，只有 --info/--window/--go/--pick/--port/--force，没有 --find；"
                            "按名字找/点走 脊髓统.py，且要显式 --by web（auto 不选网页层）。"
                            "前提：窗口已还原（最小化时 CDP 绑不上）；元素不在可视区时会先 scrollIntoView 再量。",
                }, ensure_ascii=False)

        _args = ["--kind", kind or "input_box"]
        if win:
            _args += ["--window", win]
        # 2026-11-19：优先打常驻服务（模型已预热，~220ms）；每次新起 Python 光加载权重就 2-3 秒
        rc, blob = 1, ""
        _rq = {"kind": kind or "input_box", "window": win,
               "models": ({"ui_detect": False, "omni_icon": False} if has("--no-model") else model_flags())}
        try:
            # 2026-11-26（死锁）：/locate2 走的是服务里同一个「单 worker 队列」——如果本函数本身就在
            # 那个 worker 里跑（SPINE_OWNER 有值 + __main__ 是 反射服务），发 HTTP 等于自己等自己，
            # 任务永远停在 queued。这种情形直接在当前线程调 job 函数，不走 HTTP。
            _am = sys.modules.get("__main__")
            _djob = getattr(_am, "_locate2_job", None)
            # 2026-12-05：worker 档下不走进程内 job —— _locate2_job 会 import 脊髓2（ultralytics→torch），
            # 把模型拖回核心。改走下面的子进程回退，torch 只落在一次性的 python 里。
            # 2026-12-05 第二轮 m2：档位要读文件（看门重启不传环境变量），
            # 否则核心按 视觉档位.json 走 inproc 时这里仍以为在 worker 档，两边不一致。
            _wmode = True
            try:
                _env_mode = (os.environ.get("SPINE_VISION_MODE") or "").strip().lower()
                if not _env_mode:
                    _tf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "视觉档位.json")
                    with open(_tf, "r", encoding="utf-8") as _f:
                        _env_mode = str((json.load(_f) or {}).get("mode") or "").strip().lower()
                _wmode = (_env_mode or "worker") != "inproc"
            except Exception:
                _wmode = True
            if _djob is not None and os.environ.get("SPINE_OWNER") and not _wmode:
                rc, blob = 0, json.dumps(_djob(_rq), ensure_ascii=False)
            else:
                import urllib.request as _ur
                _req = _ur.Request("http://127.0.0.1:8811/locate2", data=json.dumps(_rq).encode(),
                                   headers={"Content-Type": "application/json"})
                _resp = _ur.urlopen(_req, timeout=30).read().decode("utf-8", "replace")
                rc, blob = 0, _resp
        except Exception:
            rc, blob = run_py("脊髓2.py", "locate", *_args)
    if not tpl:
        # 2026-11-22（重启后自测发现）：指定窗口没找到时，snap 仍把「当前焦点输入框」（DSH 自己的）
        # 当成候选塞了进来——等于用别的窗口的控件冒充目标窗口。窗口没找到就不要再补。
        try:
            _probe = json.loads(blob)
        except Exception:
            _probe = None
        _no_win = isinstance(_probe, dict) and str(_probe.get("why", "")).startswith("找不到窗口")
        if not _no_win:
            blob = snap_input_box(blob, kind)
    _parsed = _parse_json_blob(blob) if isinstance(blob, str) else {}
    _psrc = ""
    try:
        _pc = (_parsed or {}).get("candidates") or []
        if _pc and isinstance(_pc[0], dict):
            _psrc = str(_pc[0].get("src") or "")
        if not _psrc:
            _psrc = ",".join(str(x) for x in ((_parsed or {}).get("used") or []))
    except Exception:
        pass
    mark("定位", ok=(bool((_parsed or {}).get("ok")) if isinstance(_parsed, dict) and "ok" in (_parsed or {}) else rc == 0),
         src=_psrc or None, n=len((_parsed or {}).get("candidates") or []) if isinstance(_parsed, dict) else None)
    # 2026-11-27：回执带一行 channel，一眼看出这窗走的是 CDP 还是 Win32 截图（剪辑师要求）
    try:
        _dch = json.loads(blob) if isinstance(blob, str) else None
        if isinstance(_dch, dict):
            _dch.setdefault("channel", "win32-printwindow")
            if _cdpwhy:
                _dch.setdefault("cdp_note", "没走 CDP：%s" % str(_cdpwhy)[:200])
            blob = json.dumps(_dch, ensure_ascii=False)
        else:
            _cdp_ok = None
    except Exception:
        pass
    if has("--click"):
        if MODE == "careful":
            # 慢路：先存底图，点完再验一次变化
            run_py("手眼.py", "stable", timeout=120)
        box = None
        # 2026-12-13（core-json-scrape-clones）：整段解析收到 回执解析（多行 pretty JSON 由它兜住），
        # 整段不行时在**全部顶层对象**里找 box——以前这里是「逐行 json.loads」，多行 JSON 的
        # box 行（`"box": [...],`）自己不是合法 JSON，一条都解析不出来，box 就丢了。
        _whole = _parse_json_blob(blob)
        if not isinstance(_whole, dict):
            _whole = None
        if isinstance(_whole, dict):
            box = _whole.get("box") or ((_whole.get("candidates") or [{}])[0].get("box"))
        if not box:
            _vals, _ = _回执.候选(blob)
            for d in _vals:
                if not isinstance(d, dict):
                    continue
                box = d.get("box") or ((d.get("candidates") or [{}])[0].get("box")) or box
        _unverified = ""
        if has("--dry"):
            mark("点前校验", bool(box), dry=True)
            _tw = {"ok": bool(box), "dry": True, "box": box, "would_click": bool(box)}
            _attach_owner_busy(_tw)
            return 0, json.dumps(_tw, ensure_ascii=False)
        # 2026-11-20 敏化（这条才是真路径）：模板命中后、点击前，用该模板的历史成功率降权
        if box and tpl:
            try:
                _fb5 = _load_sibling("元素反馈.py")
                _score5 = 0.0
                if isinstance(_whole, dict):
                    _score5 = float(_whole.get("score") or 0)
                _pen5 = _fb5.penalty(tpl)
                # 2026-11-20 独立会话：1.0×0.5 正好 =0.5，用 < 会把「精确命中但历史全败」放过去 → 改 <=
                if _pen5 < 1.0 and _score5 > 0 and _score5 * _pen5 <= 0.5:
                    mark("敏化", False, why="历史失败降权")
                    return 1, json.dumps({"ok": False,
                                          "why": "敏化拒绝：这条模板历史失败多（权重 %.2f，加权分 %.2f ≤ 0.5）" % (_pen5, _score5 * _pen5),
                                          "penalty": round(_pen5, 3), "raw_score": _score5, "tpl": tpl},
                                         ensure_ascii=False)
            except Exception as _e5:
                try:
                    with open(os.path.join(HERE, "脊髓统-异常.log"), "a", encoding="utf-8") as _lf5:
                        _lf5.write("%s 敏化(see路径) 失败: %s\n" % (time.strftime("%H:%M:%S"), str(_e5)[:120]))
                except Exception:
                    pass
        if box:
            okv, whyv = verify_target(box)
            if not okv:
                # 2026-11-19：几何路径的单帧框常常不在跟踪里，但不是错框。
                # 判据改成「叶子尺寸 + 落在前台窗口内」就放行，但把未验事实写进结果，不假装验过。
                import ctypes
                from ctypes import wintypes
                u = ctypes.windll.user32
                # 2026-11-19：按「目标窗口」的矩形判断，不按当前前台（前台可能是别的窗口）
                _win = win or fg_title()
                rc0 = wintypes.RECT()
                _got = False
                if _win:
                    try:
                        _p = run_py("探针.py", "--help")  # 仅确保脚本在
                    except Exception:
                        pass
                    try:
                        _pm = _load_sibling("探针.py")
                        _wr = _pm.win_rect(_win)
                        if _wr:
                            rc0.left, rc0.top, rc0.right, rc0.bottom = _wr[0], _wr[1], _wr[0] + _wr[2], _wr[1] + _wr[3]
                            _got = True
                    except Exception:
                        _got = False
                if not _got:
                    h = u.GetForegroundWindow()
                    u.GetWindowRect(h, ctypes.byref(rc0))
                inside = (box[0] >= rc0.left - 4 and box[1] >= rc0.top - 4 and
                          box[0] + box[2] <= rc0.right + 4 and box[1] + box[3] <= rc0.bottom + 4)
                _winw = rc0.right - rc0.left
                leaf = box[2] <= _winw * 0.85 if (rc0 and _winw > 100) else box[2] <= 900
                if not (inside and leaf):
                    mark("点前校验", False, why=whyv)
                    return 1, json.dumps({"ok": False, "why": "点前校验不过：" + whyv,
                                          "inside_fg": inside, "leaf": leaf}, ensure_ascii=False)
                _unverified = "跟踪校验未过（%s），按叶子尺寸+前台窗口内放行，效果需另行确认" % whyv
            x, y, w, h = box
            mark("点前校验", True, box=box)
            # 2026-12-06 fix-2（C2）：see+click 原来不看权限就直接驱动鼠标。
            _gate_sc = gate_before_motor("see_click", win or None, x + w // 2, y + h // 2)
            if _gate_sc:
                mark("点击", False, why="目标进程提权")
                return 2, json.dumps(dict(_gate_sc, verb="see", step="gate", state="refused",
                                          clicked=None), ensure_ascii=False)

            # 2026-11-19（测试员乙）：锁被占用（动作.ps1 rc=6）时不能报 clicked
            rc2, b2 = run_motor("-Action", "click", "-X", str(x + w // 2), "-Y", str(y + h // 2))
            if rc2 == 6:
                mark("点击", False, why="lock_blocked")
                return _锁.RC_LOCK_BLOCKED, json.dumps(_锁.锁被占(
                    _锁坐("see"), 准谁=_脊髓锁主, 等多久可再试=_脊髓锁等多久, 被占的东西=_脊髓锁东西,
                    blocked_at=[x + w // 2, y + h // 2], where="see",
                    hint="等驱动结束再试；--dry 可先排练"), ensure_ascii=False)
            mark("点击", rc2 == 0, at=[x + w // 2, y + h // 2])
            note = b2[-100:]
            if rc2 == 0 and "未验" in _unverified:
                note = note + " | " + _unverified[:60]
            # 2026-11-20：把「用上了没有」回写进元素库 —— 没有这条，遗忘和敏化都没有数据
            try:
                _fb = _load_sibling("元素反馈.py")
                _key = tpl or kind or ""
                _ok = (rc2 == 0) and ("未验" not in _unverified)
                _r = _fb.record(_key, _ok, "see+click" + ("" if _ok else "(unverified)"))
                note = note + " | 回写:%s" % (_r.get("hit") if isinstance(_r, dict) else "?")
                mark("归档", True, element=_key[:40])
            except Exception:
                pass
            mark("回读判据", rc2 == 0, note=(note or "")[:80])
            return rc2, json.dumps({"ok": rc2 == 0, "clicked": [x + w // 2, y + h // 2], "note": note}, ensure_ascii=False)
        mark("点前校验", False, why="没定位到")
        return 1, json.dumps({"ok": False, "why": "没定位到"}, ensure_ascii=False)
    return rc, blob

def check_rules(action, interface=""):
    """动手前先查「条件反射规则」——教训不再靠我想起来"""
    args = [PY, os.path.join(HERE, "查规则.py"), "--action", action]
    if interface: args += ["--interface", interface]
    if action == "click" and not (has("--tpl") or has("--kind")): args.append("--no-target")
    r = _run_argv(args, timeout=60)
    try: return json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception: return {"count": 0, "rules": [], "blocked": False}

# ── 2026-11-23：统一前置护栏 + 弹窗覆盖（动作模型见 动作模型.json）────────────────
# 设计：click / rclick / dbl / drag / scroll 共用同一个 guard_common。判决顺序对 click
# 完全保持旧样（置前 → 让位闸 → --rel → 弹窗覆盖 → 落点归属 → 控件类型 → 桌面 → dry），
# 新增的只有「弹窗覆盖」这一条（可 --allow-covering 放行）。
# 弹窗判据的常量只有一份（弹窗判据.py）；这里是别名，别在本文件另写一套类名/尺寸阈值。
POPUP_CLASS = 弹窗判据.POPUP_CLASS
POPUP_MIN = 弹窗判据.POPUP_MIN   # 小于 120x120 的 #32770 多半是进度条/提示条，不当挡路


def _popup_allow_list():
    try:
        wl = os.path.join(HERE, "弹窗白名单.json")
        if os.path.exists(wl):
            return [str(x) for x in (json.load(open(wl, encoding="utf-8")) or {}).get("allow", [])]
    except Exception:
        pass
    return []


# 2026-11-23（t9 R3-F1，用户授权队长收尾）：白名单只认「完整标题（大小写不敏感）」与「re: 正则」。
# 历史教训：先是「子串包含」→「打开失败」放行；改成「前缀 + 词边界」后，中文条目又变成
# 「含中文即空格放行」→ 「打开 - 失败」「另存为 失败」这类报错框照样被判白名单，护栏 fail-open。
# 结论：任何模糊规则都会被报错框钻空子。要前缀就显式写 re:^另存为，自己负责确认不会误放行；
# 宁可误拒（她手动加一条精确标题 / 加 --dismiss），也不误放行。
def _wl_match(title, entry):
    """白名单条目 entry 是否覆盖标题 title：完整标题（大小写不敏感）或 re: 正则（fullmatch）。"""
    t = (title or "").strip()
    e = (entry or "").strip()
    if not t or not e:
        return False
    if e.startswith("re:"):
        import re
        try:
            return bool(re.fullmatch(e[3:], t))
        except Exception:
            return False
    return t.casefold() == e.casefold()


def _popup_allowed_any(title, allow):
    """标题是否命中白名单（any）；判定异常 fail-closed —— 照旧当弹窗挡路，并留一条 mark。

    2026-11-23（t7 F2）：白名单判定异常不许静默吞掉（异常时若判「已放行」，
    弹窗就等于消失了）。本函数同时是 弹窗判据.visible_popups 的 whitelist_match 回调。
    """
    try:
        return any(_wl_match(title, s) for s in (allow or ()))
    except Exception as _we:
        try:
            mark("弹窗白名单判定异常", False, title=(title or "")[:40], err=str(_we)[:80])
        except Exception:
            pass
        return False


def _popup_allowed(title, allow=None):
    allow = _popup_allow_list() if allow is None else allow
    return _popup_allowed_any(title, allow)


def _screen_rect():
    """虚拟屏（多显示器合起来）的物理像素矩形 [l,t,r,b]；取不到返回 None。

    2026-12-13（locate-screen-rect-unknown-flip）：屏幕矩形只留一份实现 ——
    这里不再自己读 GetSystemMetrics(76..79)，改问 坐标.virtual_screen_or_none()。
    以前这两份各读一遍，「取不到」时 弹窗判据 当在屏上、坐标 当不在屏上，两边相反。
    """
    if _XY is None:
        return None
    try:
        _vs = _XY.virtual_screen_or_none()
    except Exception:
        return None
    return list(_vs) if _vs else None


def _screen_bounds():
    """虚拟屏矩形 (l, t, r, b)，可含负坐标（副屏在主屏左/上）；取不到返回 None。

    2026-12-06：click 已改虚拟屏判定，drag 还留着 GetSystemMetrics(0/1) 主屏 + `0 <= v < 上限`。
    两处判定统一走这里，别再各写一份。

    2026-12-13（locate-screen-rect-unknown-flip）：这里原来是**第四份**屏矩形——先问
    `_XY.virtual_screen()`，问不到再自己读一遍 GetSystemMetrics(76..79)，可那第二遍是白读
    （virtual_screen 内部已经是 76..79 → monitors → 失败）。它唯一多出来的语义只有「未知返回
    None」，而这正是 `virtual_screen_or_none()` 干的事。现在只转一次：屏幕矩形全文只有 坐标
    那一份实现，取不到就是 None。"""
    if _XY is None:
        return None
    try:
        _vs = _XY.virtual_screen_or_none()
    except Exception:
        return None
    return (int(_vs[0]), int(_vs[1]), int(_vs[2]), int(_vs[3])) if _vs else None


def _bounds_error(which, x, y):
    """屏幕物理像素点是否在虚拟屏内（左闭右开）——click 与 drag **唯一**的一份判定。

    在内返回 None，越界返回拒绝回执 dict。which 只用于文案（""=单点，"起点"/"终点"=drag 两端）。
    判据取虚拟屏矩形而不是主屏 0..宽/0..高：副屏在主屏左侧时 x 是负的，夹 0 会把合法点判成越界。
    取不到屏信息时不拦（保持旧行为）。
    2026-12-06 fix-3（C2）：_check_point 与 _drag_bounds_error 原来是复制粘贴的两份，合并到这里；
    两个旧名字保留成一行转发，免得几十个调用点和文档一起改（改坏一处就是漏判）。
    """
    _bd = _screen_bounds()
    if _bd is None:
        return None
    _l, _t, _r, _b = _bd
    if _l <= int(x) < _r and _t <= int(y) < _b:
        return None
    _tag = ("%s" % which) if which else ""
    return {"ok": False, "reason": "bad_point",
            "error": "坐标越界：%s(%d,%d) 不在虚拟屏 %d..%d / %d..%d 内，已拒绝，未移动鼠标"
                     % (_tag, int(x), int(y), _l, _r, _t, _b),
            "screen_rect": [_l, _t, _r, _b]}


def _check_point(x, y):
    """单点越界校验（click/hover 用）：见 _bounds_error。"""
    return _bounds_error("", x, y)


def _drag_bounds_error(which, x, y):
    """drag 单端越界校验：同一份判定，which 只用于文案。"""
    return _bounds_error(which, x, y)


def _dialogs_visible():
    """当前可见的 #32770 对话框（popups 动词与弹窗覆盖判定共用这一份枚举）。

    2026-12-12（节点 events-dialog-judgement-four-copies）：枚举口径搬到 弹窗判据.visible_popups，
    本处差异用实参表达 —— 只认 #32770（POPUP_CLASS）、白名单走 _wl_match 口径、
    离屏条目照收（drop_offscreen=False：挡路判定要靠 on_screen 字段自己看，
    屏内用「与屏相交 ≥16px」那条，不是查弹窗/突发阻挡的粗判）。
    """
    import ctypes
    u = ctypes.windll.user32
    _dpi()  # 2026-12-06：并入统一入口（重复设 DPI 感知会把 pmv2 降成 v1）
    return 弹窗判据.visible_popups(classes=(POPUP_CLASS,),
                                whitelist=_popup_allow_list(),
                                whitelist_match=_popup_allowed_any,
                                screen=_screen_rect(),
                                drop_offscreen=False,
                                onscreen=弹窗判据.onscreen_16,
                                u=u)


def _popup_alive(hwnd):
    try:
        import ctypes
        u = ctypes.windll.user32
        h = ctypes.c_void_p(int(hwnd))
        return bool(u.IsWindow(h)) and bool(u.IsWindowVisible(h))
    except Exception:
        return False


def _popup_desc(d):
    """弹窗的「标题 + 类/进程/尺寸」两段——文案固定成「被 X 挡住（细节）」，方便调用方按标题认。"""
    l, t, r, b = d.get("rect") or [0, 0, 0, 0]
    return (d.get("title") or "")[:40], "#32770 pid=%s %dx%d" % (d.get("pid"), r - l, b - t)


def _root_window_at(x, y):
    """落点最上层的顶层窗口（WindowFromPoint → GetAncestor(GA_ROOT=2)）。
    2026-11-23（t5 F4）：多个弹窗重叠时按 z-order 判「谁真的挡在这儿」，不再按枚举顺序瞎猜。
    取不到（老系统 / 注入环境）返回 None，调用方退回旧口径（凡矩形含点就算挡路，宁可拒不可点错）。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        try:
            # 只设 restype（别设 argtypes：WindowFromPoint 的 argtypes 是进程级全局设置，
            # 设成 wintypes.POINT 会让 window_at 里自己那个 PT 结构体当场 TypeError）
            u.WindowFromPoint.restype = wintypes.HWND
            u.GetAncestor.restype = wintypes.HWND
        except Exception:
            pass
        h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if not h:
            return None
        return int(u.GetAncestor(h, 2) or h)
    except Exception:
        return None


def _ancestors(hwnd, max_depth=8):
    """自身 + 父/属主链（2026-11-28.44）：点对话框里的按钮时，挡路判定要把「装着它的对话框」一起豁免，
    否则守卫会把目标自己的对话框当成挡路弹窗（实测点「不保存」被 no_covering_popup 拒）。"""
    out = set()
    try:
        import ctypes
        u = ctypes.windll.user32
        h = int(hwnd or 0)
        for _ in range(max_depth):
            if not h:
                break
            out.add(int(h))
            nxt = int(u.GetParent(h) or 0) or int(u.GetWindow(h, 4) or 0)  # GW_OWNER=4
            if nxt == h:
                break
            h = nxt
    except Exception:
        pass
    return out


def _hwnd_pid(hwnd):
    """窗口所属进程 pid（0 表示查不到）。"""
    try:
        import ctypes as _ct
        from ctypes import wintypes as _wt
        _pid = _wt.DWORD(0)
        _ct.windll.user32.GetWindowThreadProcessId(_ct.c_void_p(int(hwnd)), _ct.byref(_pid))
        return int(_pid.value)
    except Exception:
        return 0


def _covering_popup(x, y, skip_hwnd=None, skip_set=None, same_pid=None):
    """落点是否被「可见 / 非白名单 / 标题非空 / 宽高都 >=120 的 #32770」盖住。
    返回该弹窗 dict 或 None（口径与 动作模型.json 的 popup_policy 一致）。
    2026-11-23（t5 F4）：还要求它确实是落点处最上层的窗口——被别的东西压着的后台弹窗不算挡路。"""
    root = _root_window_at(x, y)
    for d in _dialogs_visible():
        if not (d.get("title") or "").strip():
            continue
        if d.get("allowed"):
            continue
        if skip_hwnd and int(d.get("hwnd") or 0) == int(skip_hwnd):
            continue  # 2026-11-28.35：目标窗口自己就是个 #32770 对话框时，别把它当「挡住落点的弹窗」
        if skip_set and int(d.get("hwnd") or 0) in skip_set:
            continue  # 2026-11-28.44：目标控件的父/属主链（装着它的对话框）也豁免
        if same_pid and _hwnd_pid(d.get("hwnd") or 0) == int(same_pid):
            continue  # 2026-11-28.46：同一个进程自己的模态框（记事本的关闭询问框）不是「别人挡路」
        l, t, r, b = d["rect"]
        if (r - l) < POPUP_MIN or (b - t) < POPUP_MIN:
            continue
        if l <= x <= r and t <= y <= b:
            if root is not None and int(d.get("hwnd") or 0) != root:
                continue
            return d
    return None


def _dismiss_popup(d, dry=False):
    """--dismiss 的顺序：ESC → WM_CLOSE → 交回调用方拒绝（动作模型 popup_policy.dismiss_order）。
    dry 时一个键都不发、不 PostMessage，只回报「本会怎么做」。"""
    order = ["esc", "wm_close"]
    if dry:
        return False, [{"step": s, "skipped": "dry"} for s in order]
    steps = []
    hwnd = int(d.get("hwnd") or 0)
    for step in order:
        if step == "esc":
            rc_k, _b = run_motor("-Action", "key", "-Keys", "{ESC}")
            steps.append({"step": "esc", "rc": rc_k})
            time.sleep(0.35)
        else:
            posted = False
            try:
                import ctypes
                posted = bool(ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0))
            except Exception:
                posted = False
            steps.append({"step": "wm_close", "posted": posted})
            time.sleep(0.45)
        if hwnd and not _popup_alive(hwnd):
            return True, steps
    return (bool(hwnd) and not _popup_alive(hwnd)), steps


def _require_window(verb):
    """2026-11-23：rclick/dbl/drag/scroll 必须显式给 --window（可写 @fg = 当前前台）。
    没有目标窗口，「落点属于谁 / 有没有被弹窗挡住」都无从判断，所以直接拒绝、不动机器。"""
    w = str(arg("--window", "") or "").strip()
    if w:
        return w, None
    _h = lesson_hint(verb, "(未指定窗口)")
    _why = ("%s 需要 --window <标题片段>（当前前台可写 @fg）：没有目标窗口就无法判落点归属与弹窗覆盖，已拒绝、未移动鼠标" % verb)
    if _h:
        _why += "｜教训：这类拒绝已经发生过 %d 次——%s" % (int(_h.get("fails") or 0), _h.get("advice") or "")
    return None, {"ok": False,
                  # 2026-12-06 fix-5（C2 的同一类）：拒绝必须带 reason/need_user/step，
                  # 否则 _fold_receipt 会把它兜成 reason:"failed"，读回执的人看不出是「没给窗口」。
                  "reason": "need_window", "step": "guard", "need_user": True,
                  "gate_target": "none",
                  "why": _why,
                  "hint": "spine %s --window @fg --x .. --y .." % verb}


def _point_box(cx, cy):
    """落点邻域框 (l,t,r,b)。2026-12-06 fix-2（C3）：不夹 0，与虚拟屏求交（负坐标保持负）。"""
    return _intersect_screen((cx - 80, cy - 60, cx + 80, cy + 60))


def _same_ctrl(a, b):
    """两个 UIA 控件串是否同类型同名（名字互为前缀）——drag/dbl 的焦点判据用。"""
    if not a or not b:
        return False
    ta, na = (a.split(":", 1) + [""])[:2]
    tb, nb = (b.split(":", 1) + [""])[:2]
    if ta != tb:
        return False
    na, nb = (na or "").strip(), (nb or "").strip()
    if not na or not nb:
        return False
    return na.startswith(nb) or nb.startswith(na)


GUARD_ORDER = [
    "window_foreground",   # --window 不在前台：先让位闸（她在动键鼠就不抢），再置前
    "idle_ge_4s",
    "rel_to_window",       # --rel：客户区坐标 → 屏幕坐标（必须知道目标窗口的真实句柄）
    "no_covering_popup",   # 落点被非白名单弹窗挡住 → 先拒绝（比「不在窗口上」更接近真相）
    "point_on_window",     # 落点归属：坐标必须在 --window 上
    "control_type",        # 可选严格模式：控件类型在可点集合里
    "not_desktop",         # 桌面/任务栏不是应用窗口
    "not_elevated",        # 2026-12-06：目标进程比本进程权限高 → UIPI 挡输入，报人不硬点
]


def _hwnd_for_title(want):
    """按标题片段找到目标窗口的真实句柄（精确标题优先，其次前缀，最后任意包含；同等时优先前台）。
    2026-11-23（t5 F5）：--rel 必须相对「目标窗口」的客户区换算，不能用 GetForegroundWindow——
    窗口没置前或被别的窗口抢了前台时，后者会换错坐标系。"""
    want = (want or "").strip().lower()
    if not want:
        return 0
    fg = (fg_title() or "").lower()
    cands = [c for c in _win_list(want) if int(c.get("hwnd") or 0)]
    if not cands:
        return 0

    def _rank(c):
        t = (c.get("title") or "").lower()
        return (0 if t == want else (1 if t.startswith(want) else 2), 0 if t == fg else 1)

    cands.sort(key=_rank)
    return int(cands[0].get("hwnd") or 0)


def _win32_tree(win):
    """elements 的兜底：UIA 枚举卡住/超时时，用 Win32 子窗口列表顶上。
    只给类名/标题/矩形（没有控件语义），但毫秒级、永不卡住；回执带 degraded/ui 说明它是兜底。"""
    import ctypes as _ctw
    from ctypes import wintypes as _ww
    _u = _ctw.windll.user32
    _EN = _ctw.WINFUNCTYPE(_ww.BOOL, _ww.HWND, _ww.LPARAM)
    _u.EnumChildWindows.argtypes = [_ww.HWND, _EN, _ww.LPARAM]
    _u.EnumChildWindows.restype = _ww.BOOL
    h = _hwnd_for_title((win or "").replace("(printwindow)", "").strip())
    if not h:
        return {"ok": False, "reason": "window_not_found", "window": win,
                "why": "找不到窗口「%s」：Win32 兜底也没得枚举" % win}
    rows = []

    def _cb(ch, l):
        try:
            n = _u.GetWindowTextLengthW(ch)
            b = _ctw.create_unicode_buffer(n + 1)
            _u.GetWindowTextW(ch, b, n + 1)
            c = _ctw.create_unicode_buffer(256)
            _u.GetClassNameW(ch, c, 256)
            r = _ww.RECT()
            _u.GetWindowRect(ch, _ctw.byref(r))
            rows.append({"type": c.value, "name": (b.value or "")[:40],
                         "visible": bool(_u.IsWindowVisible(ch)),
                         "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]})
        except Exception:
            pass
        return True

    t0 = time.time()
    _u.EnumChildWindows(h, _EN(_cb), 0)
    return {"ok": True, "window": win, "cls": "", "nodes": len(rows),
            "named": len([r for r in rows if r["name"]]),
            "nodes_all": rows,
            "ms": int((time.time() - t0) * 1000),
            "fallback": "win32-child-windows",
            "degraded": "uia_fallback",
            "degraded_note": "UIA 枚举超时/失败，这些是 Win32 子窗口（类名/标题/矩形，无控件语义）"}


# 2026-11-27（她：「强行无意识、非语言的直接控制，没有可以绕的理由」）：
# 句柄（handle）＝ 把「一次看的结果」封成一个可直接执行的动作票据。
# 目的是让下游不必再说出元素名字、也不必再解析一次：拿到 handle 就能点。
# 格式：H1.<base64url(zlib(json))>，内容 hwnd/rect/name/win/ts；默认 600 秒过期。
# 没有服务端存储（关掉进程也不丢），但仍要过窗口存活、矩形在窗内、TTL 三道校验。
HANDLE_TTL = 600


def _h_make(rec):
    try:
        import base64 as _b64, zlib as _zl
        body = dict(rec)
        body["ts"] = int(time.time())
        raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return "H1." + _b64.urlsafe_b64encode(_zl.compress(raw)).decode("ascii").rstrip("=")
    except Exception:
        return ""


def _h_decode(tok):
    """纯解码句柄（不做任何校验）。返回 dict 或 None。"""
    tok = str(tok or "").strip()
    if not tok.startswith("H1."):
        return None
    try:
        import base64 as _b64, zlib as _zl
        pad = "=" * (-len(tok[3:]) % 4)
        return json.loads(_zl.decompress(_b64.urlsafe_b64decode(tok[3:] + pad)).decode("utf-8"))
    except Exception:
        return None


def _h_read(tok):
    """解句柄并校验（TTL + 窗口是否还在）。返回 (rec, err_dict)。err 非空表示不能用。"""
    tok = str(tok or "").strip()
    if not tok.startswith("H1."):
        return None, {"ok": False, "reason": "handle_bad", "why": "句柄格式不对（应以 H1. 开头）：%r" % tok[:24]}
    rec = _h_decode(tok)
    if rec is None:
        return None, {"ok": False, "reason": "handle_bad", "why": "句柄解不开（不是有效的 H1 编码）"}
    age = int(time.time()) - int(rec.get("ts") or 0)
    if age > HANDLE_TTL:
        return None, {"ok": False, "reason": "handle_expired", "age_s": age, "ttl": HANDLE_TTL,
                      "why": "这个句柄已经 %ds 了（上限 %ds）——界面可能已经变了，重新 find/see 一次换新句柄"
                             % (age, HANDLE_TTL)}
    hwnd = int(rec.get("hwnd") or 0)
    if not hwnd:
        return rec, None
    try:
        import ctypes as _cth
        if not _cth.windll.user32.IsWindow(hwnd):
            return None, {"ok": False, "reason": "handle_window_gone", "hwnd": hwnd,
                          "why": "句柄记的窗口 hwnd=%d 已经不在了——重新找一次" % hwnd}
    except Exception:
        pass
    return rec, None


def _attach_handle(d):
    """回执里附一个可直接执行的句柄（下游拿着它点，不必再报元素名字）。"""
    d = _stamp_handle(d)
    try:
        r = globals().get("_RES_CLICK") or {}
        rect = r.get("rect")
        ctr = r.get("center") or []
        if not rect or len(ctr) < 2:
            return d
        # 网页层（CDP）不用句柄：它点在页面坐标里，句柄只能带屏幕坐标，换算回去容易差。
        # 网页元素直接用 --by web --name（实测 165ms，本来就快）。
        if (r.get("by") or "") == "web":
            d["handle_note"] = "这条是网页层（CDP）命中：直接 click --by web --name 即可，不必换句柄"
            return d
        w = str(arg("--window", "") or "").replace("(printwindow)", "").strip()
        _ctl = ""
        try:
            _ctl = control_at(int(ctr[0]), int(ctr[1])) or ""
        except Exception:
            _ctl = ""
        h = _h_make({"hwnd": int(_hwnd_for_title(w) or 0), "win": w, "name": r.get("name"),
                     "rect": rect, "center": [int(ctr[0]), int(ctr[1])],
                     "by": r.get("by"), "tier": r.get("tier"), "ctl": _ctl or None})
        if h:
            d["handle"] = h
            d["handle_note"] = "拿着它执行：click --handle <handle>（默认 %ds 内有效）" % HANDLE_TTL
    except Exception:
        pass
    return d


# ==== 2026-11-27（keeper）：句柄扩展到全部动词 + 失效重定位（--refind） ====
def _near_names(want, k=5):
    """2026-11-29（她问「能不能简便一些」）：名字没找到时给几个相近的名字。
    只读元素库，不猜坐标；名字带 '?' 的占位条目跳过。"""
    import difflib as _df
    _p = os.environ.get("SPINE_LIB") or os.path.join(HERE, "学习到的元素.json")
    try:
        _items = json.load(open(_p, encoding="utf-8")).get("items", [])
    except Exception:
        return []
    _names = sorted({str(_i.get("name")) for _i in _items
                     if _i.get("name") and str(_i.get("name")) != "?"})
    _sub = [_n for _n in _names if want and (want in _n or _n in want)]
    _rest = _df.get_close_matches(str(want or ""), _names, n=k, cutoff=0.2)
    out = []
    for _n in _sub + _rest:
        if _n not in out:
            out.append(_n)
    if not out:
        # 2026-11-29：一个都算不出来时，给库里最近的几条名字当线索，别让调用方对着空表猜。
        for _n in reversed(_names[-20:]):
            if _n not in out:
                out.append(_n)
            if len(out) >= k:
                break
    return out[:k]


# 每个动词句柄能补什么：window=补 --window；point=补 --x/--y；hwnd=补 --hwnd。
_HANDLE_VERBS = {
    "hover":  {"window": 1, "point": 1, "hwnd": 0},
    "rclick": {"window": 1, "point": 1, "hwnd": 0},
    "dbl":    {"window": 1, "point": 1, "hwnd": 0},
    "click":  {"window": 1, "point": 1, "hwnd": 0},
    "scroll": {"window": 1, "point": 1, "hwnd": 0},
    "type":   {"window": 1, "point": 1, "hwnd": 0},
    "key":    {"window": 1, "point": 0, "hwnd": 0},
    "msg":    {"window": 0, "point": 0, "hwnd": 1},
    "see":    {"window": 1, "point": 0, "hwnd": 0},
}


def _resolve_by_name(name, win, by="auto"):
    """按名字重新解析一次目标（--refind 用）。返回 (ok, dict, raw_output)。"""
    import io as _io, contextlib as _cl
    _rargs = ["resolve", "--window", str(win or ""), "--name", str(name or ""), "--by", str(by or "auto")]
    try:
        _tm = _target_mod()
        _buf, _ebuf = _io.StringIO(), _io.StringIO()
        with _cl.redirect_stdout(_buf), _cl.redirect_stderr(_ebuf):
            _tm.main(["目标.py"] + _rargs)
        _b = (_buf.getvalue() + _ebuf.getvalue()).strip()
    except Exception:
        _, _b = run_py("目标.py", *_rargs)
    _d = _last_json(_b) or {}
    return bool(_d.get("ok")), _d, _b


def _h_stale_check(rec):
    """句柄里的 center 是否还在记的窗口矩形里。不在 → handle_stale。"""
    _hwnd = int(rec.get("hwnd") or 0)
    _hc = rec.get("center") or []
    if not _hwnd or len(_hc) < 2:
        return None
    try:
        import ctypes as _cthh
        from ctypes import wintypes as _wth
        _hwr = _wth.RECT()
        _cthh.windll.user32.GetWindowRect(_hwnd, _cthh.byref(_hwr))
    except Exception:
        return None
    _inside = (_hwr.left <= int(_hc[0]) <= _hwr.right and _hwr.top <= int(_hc[1]) <= _hwr.bottom)
    if _inside:
        return None
    return {"ok": False, "reason": "handle_stale",
            "why": "句柄记的中心 (%d,%d) 已经不在窗口 hwnd=%d 的矩形 [%d,%d,%d,%d] 里——窗口挪了/缩了"
                   % (int(_hc[0]), int(_hc[1]), _hwnd, _hwr.left, _hwr.top, _hwr.right, _hwr.bottom)}


def _control_changed(rec):
    """句柄里的 name 和当前该坐标下的控件名不一致 → handle_control_changed（控件换了）。"""
    _name = str(rec.get("name") or "").strip()
    _hc = rec.get("center") or []
    if not _name or len(_hc) < 2:
        return None
    try:
        _cur = control_at(int(_hc[0]), int(_hc[1]))
    except Exception:
        return None
    if not _cur:
        return None
    _cname = str(_cur).split(":", 1)[-1].strip()
    if not _cname:
        return None
    _a, _b = _name.lower(), _cname.lower()
    if _a in _b or _b in _a:
        return None
    return {"ok": False, "reason": "handle_control_changed",
            "why": "句柄记的控件名「%s」和当前该坐标下的控件「%s」不一致——控件换了" % (_name, _cname)}


def _try_refind(rec):
    """按句柄里的 name+window 重新解析一次。返回 (newrec, why)。"""
    _name = str(rec.get("name") or "").strip()
    _win = str(rec.get("win") or "").replace("(printwindow)", "").strip()
    if not _name:
        return None, "句柄里没有 name，无法按名字重新定位（只能重新 find/see 一次）"
    _by = rec.get("by") or "auto"
    if _by == "handle":
        _by = "auto"
    _ok, _d, _b = _resolve_by_name(_name, _win, _by)
    if not _ok:
        return None, "按名字重新定位失败：" + str(_d.get("why") or _b or "未知")[:120]
    if str(_d.get("source") or "") == "web":
        return None, "重新定位到了网页层（CDP）——句柄只带屏幕坐标，网页层直接 click --by web --name"
    _ctr = _d.get("center") or []
    if len(_ctr) < 2:
        return None, "重新定位命中但没有 center，无法继续"
    _new = dict(rec)
    _new["center"] = [int(_ctr[0]), int(_ctr[1])]
    _new["rect"] = _d.get("rect") or rec.get("rect")
    _new["by"] = _d.get("by") or _by
    _new["tier"] = _d.get("tier") or rec.get("tier")
    try:
        _new["ctl"] = control_at(int(_ctr[0]), int(_ctr[1])) or rec.get("ctl")
    except Exception:
        pass
    if _win:
        _h2 = _hwnd_for_title(_win)
        if _h2:
            _new["hwnd"] = int(_h2)
    _new["_refound"] = True
    return _new, ""


def _stamp_handle(d):
    """回执里补句柄使用信息（handle_used / handle_win / handle_age_s / handle_ms / fast_ctl / rehandle）。"""
    try:
        _hr = globals().get("_HANDLE")
        if _hr:
            d.setdefault("handle_used", True)
            d.setdefault("handle_win", _hr.get("win"))
            d.setdefault("handle_age_s", int(time.time()) - int(_hr.get("ts") or 0))
            if _hr.get("ctl"):
                d.setdefault("ctl", _hr.get("ctl"))
                d.setdefault("fast_ctl", True)
            _t0 = globals().get("_HANDLE_T0")
            if _t0:
                d.setdefault("handle_ms", int((time.time() - _t0) * 1000))
        _r = globals().get("_RES_CLICK") or {}
        if _r.get("rehandle"):
            d["rehandle"] = _r["rehandle"]
        if _r.get("rehandle_from"):
            d["rehandle_from"] = _r["rehandle_from"]
    except Exception:
        pass
    return d


def _handle_apply(cmd):
    """句柄统一入口：读句柄 + 校验（stale/control 变）+ --refind 重定位，再把坐标/窗口/hwnd 补回 argv。
    返回 None = 继续正常流程；返回 (rc, blob) = 就地拒绝/短路。"""
    if not has("--handle") or cmd not in _HANDLE_VERBS:
        return None
    _cfg = _HANDLE_VERBS[cmd]
    _tok = str(arg("--handle", "") or "").strip()
    # `--refind` 是开关；`--refind 1` 那种老写法也照收（值会落成位置参数，arg() 拿不到就退回
    # 档位判断），两种写法改前改后都判 True。
    _refind = (has("--refind")
               or str(arg("--refind", "") or "").strip().lower() in ("1", "true", "yes", "on"))
    _setg("_HANDLE", None)
    _setg("_HANDLE_REFIND", False)
    _setg("_HANDLE_REFIND_FROM", None)
    _setg("_HANDLE_T0", time.time())
    rec, err = _h_read(_tok)
    if err is None and _cfg.get("point"):
        err = _h_stale_check(rec)
    if err is None and _cfg.get("point") and _refind:
        err = _control_changed(rec)
    if err is not None:
        _orig = err.get("reason")
        if _refind and _orig in ("handle_stale", "handle_window_gone", "handle_control_changed"):
            _raw = _h_decode(_tok) or rec or {}
            _new, _why = _try_refind(_raw)
            if _new:
                rec, err = _new, None
                _setg("_HANDLE_REFIND", True)
                _setg("_HANDLE_REFIND_FROM", _orig)
            else:
                err["refind"] = "failed"
                err["refind_why"] = _why
        if err is not None:
            if _refind and "refind" not in err:
                err["refind"] = "not_applicable"
            return 2, json.dumps(err, ensure_ascii=False)
    # 通过校验：把 argv 里的 --handle/--refind 删掉，再按需补 --window/--hwnd/--x/--y
    # 2026-12-13（core-argv-side-parsers）：改前这里有个真 bug——`--refind` 是开关（不带值），
    # 但删除循环对它也 `_skip = True`，于是 `dbl --handle H --refind --allow-covering`
    # 会把 `--allow-covering` 当 refind 的值一起删掉。现在按旗标表删：开关只删自己，取值旗标删自己+值。
    _vk = _VP.解析()
    _skip_idx = set()
    for _nm, _tok, _idx in _vk.旗标:
        if _nm == "handle":
            _skip_idx.add(_idx)
            if "=" not in _tok:
                _skip_idx.add(_idx + 1)      # 它的值
        elif _nm == "refind":
            _skip_idx.add(_idx)
    _args = [_t for _i, _t in enumerate(_VP.原始()) if _i not in _skip_idx]
    _VP.改写(_args)
    if _cfg.get("window") and not str(arg("--window", "")).strip() and rec.get("win"):
        _VP.追加(["--window", str(rec.get("win")).replace("(printwindow)", "").strip()])
    if _cfg.get("hwnd"):
        _hwnd = int(rec.get("hwnd") or 0)
        if not _hwnd:
            return 2, json.dumps({"ok": False, "reason": "handle_no_hwnd",
                                  "why": "句柄里没有 hwnd，无法执行 msg（msg 需要窗口句柄）"}, ensure_ascii=False)
        _VP.追加(["--hwnd", str(_hwnd)])
    if _cfg.get("point"):
        _hc = rec.get("center") or []
        if len(_hc) < 2:
            return 2, json.dumps({"ok": False, "reason": "handle_no_center",
                                  "why": "句柄里没有 center，无法执行 %s（需要落点坐标）" % cmd}, ensure_ascii=False)
        _VP.追加(["--x", str(int(_hc[0])), "--y", str(int(_hc[1]))])
    _setg("_HANDLE", rec)
    _res = {"name": rec.get("name"), "by": rec.get("by") or "handle",
            "source": rec.get("by") or "handle", "tier": rec.get("tier") or "H1",
            "rect": rec.get("rect"), "center": rec.get("center"),
            "handle": True, "age_s": int(time.time()) - int(rec.get("ts") or 0)}
    if globals().get("_HANDLE_REFIND"):
        _res["rehandle"] = "refind"
        _res["rehandle_from"] = globals().get("_HANDLE_REFIND_FROM")
    _setg("_RES_CLICK", _res)
    return None


def guard_common(cx, cy, want_win, rel=False, allow_covering=False, verb="click", phase="start", gate=None):
    """公共前置（2026-11-23）：置前/让位闸 → --rel 换算 → 弹窗覆盖 → 落点归属 → 控件类型 → 桌面。
    返回 (rc, dict)：rc != 0 时 dict 就是要原样吐给调用方的拒绝回执；
    通过时 rc == 0，dict 是落点信息（cx/cy 已经是换算后的屏幕坐标）。
    click 的拒绝文案与顺序逐字保持旧样；phase="end" 只给 drag 终点用（回执里多一个 phase 键）。

    t5（同日）三处修正，判决集合不变：
      · 回执多 guard_step（哪一步拒的）/ ctx 多 guard_order（= GUARD_ORDER，验收拿它对模型 pre 顺序）；
      · --rel 用目标窗口句柄换算（_hwnd_for_title），解析不出句柄就拒绝；
      · --dry 不置前（只回报 would_focus），--dry --dismiss 不再当拒绝，回报 would_dismiss 让调用方干跑。
    """
    _g_t0 = time.time()  # 2026-11-27（lead）：guard 总耗时，回执照 guard_ms
    want_win = str(want_win or "").strip()
    if want_win == "@fg":
        want_win = fg_title() or ""
    _dry = has("--dry")

    def _ret(code, d, step=None):
        if step:
            d.setdefault("guard_step", step)
        if phase != "start":
            d["phase"] = phase
        return code, d

    would_focus = None
    _fg_empty_ok = False   # 2026-11-29：前台为空、但落点命中目标 → 按「点得到」放行（不是真抢到前台）
    if want_win and not (verb == "drag" and phase == "end"):
        _fg0 = fg_title() or ""
        # 2026-12-13 fix-handle-gate：verb="type" 是**打字**——「不抢前台」只是不许置前，
        # 不等于「她动键鼠时也可以往里灌字」。目标已经是前台时原来整段闸被跳过（那条路本来就
        # 不置前），于是 she 正在这个窗口里敲字、type --handle 照样点一下再打，把她的草稿顶掉。
        # 所以打字这一路无论前台是不是目标都要问闸；其它动词（click/dbl/drag/scroll/hover）
        # 一字不动，语义保持「只有要抢前台才问」。阈值/覆盖/回执仍然全在下面这一段里。
        if (want_win.lower() not in _fg0.lower()) or (verb == "type"):
            if _dry:
                # 2026-11-23（t5 F7）：干跑不置前——dry 只回答「会怎么做」，不许抢她的前台。
                would_focus = want_win
            else:
                _idle0 = _idle_sec()
                # 2026-11-30：无线鼠标/触控板会持续发微小移动，空闲时间永远到不了 4 秒——
                # 这不是「她在用」，却会让所有带 --window 的动作全被拒。给两个出口：
                # env SPINE_IDLE_MIN 调阈值；--allow-now 本次放行（回执里记 gate_override）。
                # 2026-12-13（债 act-local-move-yield-150ms）：这里原来写死 4.0、又读 SPINE_IDLE_MIN，
                # 与 闸门.MIN_USER_IDLE、动作_本地 的 150ms 是同一件事的三套数。现在默认值只取
                # 闸门.MIN_USER_IDLE（动作_本地 / 输入序列.ps1 问的是同一个数）；SPINE_IDLE_MIN
                # 仍是给人调试的出口，但不设它时本文件不持有独立常数。
                try:
                    import 闸门 as _gate_dflt
                    _idle_need = float(_gate_dflt.MIN_USER_IDLE)
                except Exception as _e_th:
                    return _ret(3, {"ok": False, "state": "refused", "need_user": True,
                                    "gate_target": "yield", "idle": _idle0,
                                    "why": "拿不到让位阈值（闸门.MIN_USER_IDLE 导入失败：%s）——fail-closed，不抢前台" % _e_th},
                                "yield_threshold_unknown")
                if os.environ.get("SPINE_IDLE_MIN"):
                    try:
                        _idle_need = float(os.environ["SPINE_IDLE_MIN"])
                    except Exception:
                        pass
                    # 2026-12-11 fix-4：环境变量调阈值是给人调试用的，不许静默——
                    # 把改动落日志，并把下限钳在 1s（写 0 等于绕过红线）。
                    _idle_need = max(1.0, _idle_need)
                    _log_gate_line("GATE-THRESH SPINE_IDLE_MIN=%.1fs（focus_window，已钳到 ≥1s；默认取 闸门.MIN_USER_IDLE）" % _idle_need)
                _gate_focus = None
                if has("--allow-now"):
                    _ovr = _allow_now_reason()
                    if not _ovr:
                        return _ret(3, {"ok": False, "state": "refused", "need_user": True,
                                        "gate_target": "yield", "idle": _idle0,
                                        "why": "--allow-now 必须配 --reason（她在动键鼠时强行放行要留痕，不许静默）"},
                                    "allow_now_no_reason")
                    _idle_need = 0.0
                    # 2026-12-11 fix-core-2（F1/F3）：不再「写个全局就闭眼往下走」——先真的问一次闸门。
                    # 放行就正常置前；拒绝时这条覆盖才算数：记进 _GATE_OVERRIDE（唯一读取点
                    # _receipt_wrap 会把它落成回执 gate_override），并把「已问过」的结果交给
                    # focus_window 复用，同一条命令不问第二次。调用方已经问过（gate 非空）就直接复用。
                    if gate is not None:
                        _gate_focus = gate
                    else:
                        _gok_a, _gwhy_a = _yield_gate()
                        if not _gok_a:
                            _set_gate_override(_ovr, _gwhy_a)
                            _log_gate_line("GATE-OVERRIDE allow-now idle=%.1fs reason=%s（置前：闸门已问并拒绝：%s；覆盖写进回执 gate_override）"
                                           % (-1.0 if _idle0 is None else _idle0, _ovr[:200], str(_gwhy_a or "")[:120]))
                        _gate_focus = (True, _gwhy_a)
                if _idle0 is not None and _idle0 < _idle_need:
                    # 2026-11-26：先分辨这次「输入」是不是我自己注入的（否则连点第二下会被自己拦住）
                    if not _idle_is_mine(_idle0):
                        return _ret(2, {"ok": False, "why": "她正在用键鼠（空闲 %.1fs），不抢前台：去掉 --window 或稍后再点" % _idle0,
                                        "gate_source": _GUARD_IDLE_SRC,
                                        "next": "等 5 秒再跑同一条；或去掉 --window（点当前前台）",
                                        "next_cmd": "python 脊髓统.py focus --window %r" % want_win}, "idle_ge_4s")
                _okf, _msgf = focus_window(want_win, gate=_gate_focus)
                # 2026-12-12（P18 fix-3 / 复审 C1）：固定等 120ms 换成**轮询可观测判据**。
                # 原来不管置前成没成都先睡 0.12s；现在每 15ms 看一眼「前台是不是已经是目标」，
                # 一到就走（上限仍是 120ms，一秒不多等）。判据一个字没放松：轮询只是更早看到
                # 同一个事实，最后那句 fg_is_target() 照旧把关。
                _fg_w0 = time.perf_counter()
                _fg0 = fg_title() or ""
                while True:
                    if fg_is_target(want_win) or (time.perf_counter() - _fg_w0) >= 0.12:
                        break
                    time.sleep(0.015)
                    _fg0 = fg_title() or ""
                # 2026-11-29：focus 走「前台为空」分支时，_FOCUS_EMPTY_OK 为真——
                # 此时 fg 标题恒为空，等它出现永远等不到。放行，但落点是不是真在目标窗口上，
                # 下面 window_at(cx,cy) 还会再判一次（那才是真正的把关）。
                _fg_empty_ok = bool(_okf and globals().get("_FOCUS_EMPTY_OK") and not _fg0.strip())
                if ((not _okf) or (not fg_is_target(want_win))) and not _fg_empty_ok:
                    return _ret(2, {"ok": False, "why": "目标窗口没置前：want=%r fg=%r focus=%s" % (want_win, _fg0, _msgf),
                                    "gate_source": (_FOCUS_GATE or {}).get("gate_source"),
                                    "next": "先把窗口置前再动：跑 focus 动词（会过让位闸），或手动点一下它",
                                    "next_cmd": "python 脊髓统.py focus --window %r" % want_win}, "window_foreground")
    if rel:
        if not want_win:
            return _ret(2, {"ok": False, "why": "--rel 需要同时给 --window（相对该窗口客户区）"}, "rel_to_window")
        _hrel = _hwnd_for_title(want_win)
        if not _hrel:
            return _ret(2, {"ok": False, "why": "--rel 无法解析目标窗口句柄（want=%r）：没法把客户区坐标换算成屏幕坐标，已拒绝、未移动鼠标" % want_win}, "rel_to_window")
        # 2026-12-06 fix-2（C1）：这里的 rel 是「客户区**像素** → 屏幕」，不是比例；
        # 以前是本文件内联 POINT+ClientToScreen，自成一算。改走 坐标.client_to_screen（同一份换算）。
        # 比例 → 屏幕那一条（--rel fx fy）在 main 里走 坐标.rel_to_screen，别混用。
        _absr = (_XY.client_to_screen(_hrel, int(cx), int(cy))
                 if (_XY is not None and hasattr(_XY, "client_to_screen")) else None)
        if not _absr:
            return _ret(2, {"ok": False, "why": "--rel 换算失败（目标窗口 hwnd=%s 可能已销毁），已拒绝、未移动鼠标" % _hrel}, "rel_to_window")
        cx, cy = int(_absr[0]), int(_absr[1])
        _setg("_REL_SRC", "坐标.client_to_screen")
    cx, cy = int(cx), int(cy)
    # 弹窗优先级进前置：落点被挡住就先说挡住（比「坐标不在窗口上」更接近真相）
    dismissed = None
    _hw_t = _hwnd_for_title(want_win) if want_win else 0
    _skip_set = _ancestors(_hw_t) if _hw_t else None
    cover = None if allow_covering else _covering_popup(cx, cy, skip_hwnd=_hw_t, skip_set=_skip_set, same_pid=_hwnd_pid(_hw_t) if _hw_t else None)
    if cover:
        if has("--dismiss"):
            if _dry:
                # 2026-11-23（t5 F7）：干跑不按 ESC、不 PostMessage，也不能因为「还盖着」判失败——
                # 回报 would_dismiss，让调用方知道去掉 --dry 会怎么处理（plan run --dry 才能继续）。
                return _ret(0, {"cx": cx, "cy": cy, "at": [cx, cy], "dry": True,
                                "window_hwnd": int(cover.get("hwnd") or 0),
                                "window_class": cover.get("cls"), "window_title": cover.get("title") or "",
                                "control_before": None, "control_type": "", "type_clickable": False, "is_leaf": False,
                                "covering": None, "popup_dismissed": None,
                                "covered_by": cover.get("title"), "would_dismiss": ["esc", "wm_close"],
                                "guard_order": list(GUARD_ORDER),
                                "would_focus": would_focus,
                                "why": "被 %s 挡住（%s）；--dry 不发键也不 PostMessage：本来会 ESC→WM_CLOSE 再动" % _popup_desc(cover)},
                            "no_covering_popup")
            ok_dis, steps = _dismiss_popup(cover)
            dismissed = {"title": cover.get("title"), "hwnd": hex(int(cover.get("hwnd") or 0)),
                         "steps": steps, "closed": ok_dis}
            mark("弹窗", ok_dis, title=(cover.get("title") or "")[:40], steps=steps)
            cover = None if allow_covering else _covering_popup(cx, cy, skip_hwnd=_hw_t, skip_set=_skip_set, same_pid=_hwnd_pid(_hw_t) if _hw_t else None)
            if cover:
                return _ret(2, {"ok": False, "at": [cx, cy], "covered_by": cover.get("title"),
                                "popup_dismissed": dismissed,
                                "why": "被 %s 挡住（%s；--dismiss 已按 ESC→WM_CLOSE 试过，弹窗还在），已拒绝、未移动鼠标" % _popup_desc(cover)}, "no_covering_popup")
        else:
            return _ret(2, {"ok": False, "at": [cx, cy], "covered_by": cover.get("title"),
                            "window_class": cover.get("cls"), "popup_pid": cover.get("pid"),
                            "popup_rect": cover.get("rect"),
                            "why": "被 %s 挡住（%s）：落点被弹窗盖住，已拒绝、未移动鼠标（确认能关就加 --dismiss，或把它加进 弹窗白名单.json）" % _popup_desc(cover)}, "no_covering_popup")
    _hwnd, _wcls, _wtitle = window_at(cx, cy)
    # 2026-12-06 fix-5（fail-open 收敛）：落点下解析不到窗口（window_at 返回 0）时，
    # 以前是「没窗口 → 没有进程吃这份输入 → 不判 → 照样派发」。可派发的是 SendInput，
    # 它认的是屏幕坐标不是 hwnd：0 只说明这一趟没解析出来（窗口刚关/透明层/读串了），
    # 这时候点下去到底落在谁身上，回执里一个字段都写不出来——这就是一次假成功。
    if not _hwnd and not _dry:
        return _ret(2, {"ok": False, "at": [cx, cy], "need_user": True, "step": "guard",
                        "reason": "no_target_window", "gate_target": "none",
                        "why": "落点 (x=%d,y=%d) 解析不到任何窗口（window_at 返回 0）：判不了目标进程完整性，"
                               "已拒绝、未移动鼠标" % (cx, cy)}, "no_target_window")
    # 25.26：「桌面」是别名，桌面图标的宿主窗口叫 Program Manager（同 目标.py 的 _ALIAS）
    _WALIAS = {"桌面": "program manager", "desktop": "program manager", "程序管理器": "program manager"}
    if want_win and (want_win.lower() in _WALIAS):
        want_win = "Program Manager"
    if want_win and (want_win.lower() not in (_wtitle or "").lower()) and not hwnd_is_target(_hwnd, want_win):
        # 2026-12-12（节点 1a12a1ca）：指名了窗口、落点却在别的窗口上——这是「那个窗口不在这个点上」，
        # 也就是目标不在现场，reason 落 target_missing（原 point_on_window 只在回执里出现过一次，
        # 判据侧没人按它分流，读者却会把「窗口不在这」读成「点了但失败了」）。why 原文不动。
        return _ret(2, {"ok": False, "why": "坐标不在窗口 %r 上（落点窗口=%r），已拒绝、未移动鼠标" % (want_win, _wtitle)}, "point_on_window")
    # 中心点是什么控件（Kimi 建议的硬门槛）。默认只记录不拒绝——要严格模式加 --strict-type。
    # 2026-11-27（t4 快路）：走 --handle 时用句柄里存的 ctl，不再重打 UIA 控件查询（control_at）。
    # 2026-11-27（lead）：加 SPINE_HANDLE_FAST=0 总开关与 control_ms/control_from 回执——快路是可关的优化，
    # 关掉后退回每次 UIA 复查（判定集合逐字不变，只多变慢）。
    _hnd = globals().get("_HANDLE") or {}
    _hfast = bool(_hnd.get("ctl")) and (os.environ.get("SPINE_HANDLE_FAST", "1") != "0")
    _setg("_CUR_WIN_CLASS", _wcls)
    _ct0 = time.time()
    if _hfast:
        _before0 = _hnd.get("ctl")
    else:
        _before0 = control_at(cx, cy)
    _ct_ms = int((time.time() - _ct0) * 1000)
    _ctype0 = (_before0 or "").split(":", 1)[0] if _before0 else ""
    _type_ok = _ctype0 in CLICKABLE_TYPES
    _is_leaf = _ctype0 in LEAF_TYPES
    mark("落点校验", True, ctrl=_before0, window=(_wtitle or "")[:40] or None)
    if has("--strict-type") and not _type_ok:
        mark("落点校验", False, why="strict-type")
        return _ret(2, {"ok": False, "at": [cx, cy], "window_class": _wcls,
                        "control_type": _ctype0, "type_clickable": False,
                        "why": "strict-type：该坐标上的控件类型 %r 不在可点集合里，已拒绝、未移动鼠标" % (_ctype0 or "(无控件)"),
                        "dry": has("--dry")}, "control_type")
    if is_desktop(_wcls):
        # 25.26：以前一律拒——桌面上的图标因此永远点不到。现在只放行「显式点名桌面」这一种：
        # --window 桌面 / "Program Manager" / desktop / 程序管理器。没点名就当候选错位，照旧拒。
        _ask_win = (_WALIAS.get((arg("--window") or "").strip().lower())
                    or (arg("--window") or "").strip().lower())
        if _ask_win != "program manager":
            mark("落点校验", False, why="落在桌面")
            return _ret(2, {"ok": False, "at": [cx, cy], "window_class": _wcls, "window_title": (_wtitle or "")[:40],
                            "why": "该坐标落在桌面/任务栏上（不是任何应用窗口），已拒绝、未移动鼠标：大概率是候选错位（真要操作桌面图标就写 --window 桌面）",
                            "dry": has("--dry")}, "not_desktop")
        mark("落点校验", True, desk=True)
    # 2026-12-06：提权前置（放在所有原有拒绝之后，拒绝文案与顺序不动）——
    # 落到管理员进程上时 SendInput 会被 UIPI 静默吞掉，旧行为是「回执 ok:true、界面没动」。
    _eg = elevation_gate_hwnd(_hwnd, via=verb) if _hwnd else None
    if _eg:
        _ledger("refused", reason="elevated_target", via=verb, hwnd=int(_hwnd or 0), cx=cx, cy=cy,
                target_level=(_eg.get("target") or {}).get("level"),
                self_level=(_eg.get("self_proc") or {}).get("level"))
        mark("落点校验", False, why="目标进程提权")
        _eg.pop("hwnd", None)
        # 2026-12-06 fix-5：闸拒绝的字段全长一样（step/need_user/gate_target），
        # 不管它发生在 run_motor 还是 guard_common——下游只按字段判，不按动词记特例。
        _eg.setdefault("step", "gate")
        _eg.setdefault("need_user", True)
        _eg.setdefault("gate_target", "hwnd:%d" % int(_hwnd or 0))
        return _ret(2, dict(_eg, at=[cx, cy], window_title=(_wtitle or "")[:40],
                            guard_step_detail="elevated_target"), "not_elevated")
    _ctx = {"cx": cx, "cy": cy, "at": [cx, cy], "window_hwnd": int(_hwnd or 0),
            "window_class": _wcls, "window_title": _wtitle or "",
            "control_before": _before0, "control_type": _ctype0,
            "type_clickable": _type_ok, "is_leaf": _is_leaf,
            "covering": None, "popup_dismissed": dismissed,
            "guard_order": list(GUARD_ORDER),
            "control_from": "handle" if _hfast else "uia",
            "control_ms": _ct_ms,
            "guard_ms": int((time.time() - _g_t0) * 1000)}
    if would_focus:
        _ctx["would_focus"] = would_focus
    if _fg_empty_ok:
        _ctx["fg_empty"] = True
        _ctx["why_fg"] = _msgf
    return 0, _ctx


def popups_cmd():
    """2026-11-23：列出当前可见 #32770 对话框（标题/类/句柄/矩形/进程/是否前台/是否白名单）。
    用途：动手前先看有没有弹窗挡路；点完发现新窗口时，优先处理它。
    枚举与 guard_common 的弹窗覆盖判定共用 _dialogs_visible（同一份口径）。
    """
    out, off = [], []
    for d in _dialogs_visible():
        e = dict(d)
        e["hwnd"] = hex(int(d.get("hwnd") or 0))
        # 2026-12-13（locate-screen-rect-unknown-flip）：on_screen 是三态，unknown(None)
        # 不许当「不在屏上」丢进 offscreen —— 查不到屏时那等于把「可能挡路」静默藏起来。
        # 只有**明确 False** 才算离屏；None/缺字段一律仍进 dialogs，状态看 onscreen_state。
        (off if e.get("on_screen") is False else out).append(e)
    # 2026-11-24（剪辑师实测）：屏幕外的隐藏窗以前混在 dialogs 里，看着像弹窗、其实不在屏上。
    # 现在 dialogs 只放「在屏上」的，屏幕外的单独放 offscreen（仍然列出来，只是不冒充挡路）。
    return 0, json.dumps({"ok": True, "count": len(out), "dialogs": out,
                          "offscreen_count": len(off), "offscreen": off}, ensure_ascii=False)


def region_cmd():
    """纯图形区的像素判据（2026-11-22）：先 --save 存基线，之后 --diff 基线 比变化比例。
    截图是屏幕物理像素，坐标和 click 同一套。只比画面，不改任何东西。"""
    try:
        x, y, w, h = int(arg("--x")), int(arg("--y")), int(arg("--w")), int(arg("--h"))
    except Exception:
        return 2, json.dumps({"ok": False, "why": "region 需要 --x --y --w --h（屏幕物理像素）"}, ensure_ascii=False)
    if w < 2 or h < 2:
        return 2, json.dumps({"ok": False, "why": "区域太小：%dx%d" % (w, h)}, ensure_ascii=False)
    import numpy as np
    from PIL import Image, ImageGrab
    try:
        im = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB")
    except Exception as e:
        return 1, json.dumps({"ok": False, "why": "截区域失败：%s" % str(e)[:100]}, ensure_ascii=False)
    arr = np.asarray(im, dtype=np.int16)
    save = str(arg("--save", "") or "")
    diff = str(arg("--diff", "") or "")
    if save:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(save)), exist_ok=True)
            im.save(save)
        except Exception as e:
            return 1, json.dumps({"ok": False, "why": "存基线失败：%s" % str(e)[:100]}, ensure_ascii=False)
        mark("像素区", True, save=save, box=[x, y, w, h])
        return 0, json.dumps({"ok": True, "saved": save, "box": [x, y, w, h],
                              "mean": [round(float(arr[:, :, i].mean()), 1) for i in range(3)]}, ensure_ascii=False)
    if diff:
        try:
            base = Image.open(diff).convert("RGB").resize((w, h))
        except Exception as e:
            return 2, json.dumps({"ok": False, "why": "读不到基线图：%s" % str(e)[:100]}, ensure_ascii=False)
        tol = int(arg("--tol", "12") or 12)
        minr = float(arg("--min", "0.02") or 0.02)
        b = np.asarray(base, dtype=np.int16)
        d = np.abs(arr - b).max(axis=2)
        ratio = float((d > tol).mean())
        ok = ratio >= minr
        mark("像素区", ok, ratio=round(ratio, 4), tol=tol, diff=True)
        return (0 if ok else 1), json.dumps({"ok": ok, "ratio": round(ratio, 4), "mean": round(float(d.mean()), 2),
                                            "tol": tol, "min": minr, "box": [x, y, w, h],
                                            "why": "" if ok else "区域变化 %.2f%% < 阈值 %.2f%%（画面可能没响应）" % (ratio * 100, minr * 100)},
                                           ensure_ascii=False)
    return 0, json.dumps({"ok": True, "box": [x, y, w, h],
                          "mean": [round(float(arr[:, :, i].mean()), 1) for i in range(3)],
                          "hint": "只采样。--save 存基线；--diff 基线 比变化"}, ensure_ascii=False)


def _win_all():
    """所有可见、有标题的顶层窗口 -> [{"hwnd","title","rect"}]。**不过滤**。

    2026-12-13（core-window-identity-three-ways）：枚举与判定分开——本函数只列表，
    「这段标题指哪扇窗」一律交给 租约.resolve_window（精确 / 归一化 / 词边界 / 歧义不猜）。

    2026-12-13（core-window-enum-clones）：枚举收口到 `窗口表.列举(过滤="有标题")`，
    与 目标.enum_windows / 反射服务._enum_windows 同一批窗口、同一 z 序。
    """
    import 窗口表
    return [{"hwnd": int(w["hwnd"]), "title": w["title"], "rect": list(w["rect"])}
            for w in 窗口表.安全列举(过滤="有标题", 排序="z")]


def _win_list(title):
    """宽松候选表（裸 substring）——**只给 `_hwnd_for_title`（--rel 坐标系）当候选池**用。

    2026-12-13：认窗裁定不再是它。归属守卫（_owner_hwnd_detail）走 租约.resolve_window，
    别在这里加新调用方——裸 substring 会让 `abcabc` 捞到 `abcabcabc - Notepad`。
    `_hwnd_for_title` 需要「前缀/包含」这种宽松档 + 前台 tiebreak，是 --rel 的既订契约，保留。

    2026-12-13（core-window-enum-clones）：枚举源换成 `窗口表`，substring 作为显式过滤
    （`title_in`）传进去，仍在同一批窗口、同一 z 序上做。
    """
    import 窗口表
    return [{"hwnd": int(w["hwnd"]), "title": w["title"], "rect": list(w["rect"])}
            for w in 窗口表.安全列举(过滤=[{"visible": True, "title": True},
                                       {"title_in": title}], 排序="z")]


def _idle_sec():
    try:
        import ctypes
        from ctypes import wintypes
        class LII(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
        li = LII(); li.cbSize = ctypes.sizeof(LII)
        u = ctypes.windll.user32
        if not u.GetLastInputInfo(ctypes.byref(li)):
            return None
        return max(0.0, (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0)
    except Exception:
        return None

def _top_hwnds():
    """当前所有顶层可见窗口句柄集合（点前快照，用于区分「原本就在的窗口」和「刚弹出来的新窗口」）。

    2026-12-13（core-window-enum-clones）：`窗口表.列举(过滤="可见")`——**不要求标题**，
    这正是本函数的用途（对话框/工具窗的新旧对比不该因为没标题就漏掉）。
    """
    import 窗口表
    return {int(w["hwnd"]) for w in 窗口表.安全列举(过滤="可见", 排序="z")}


def _fg_hwnd():
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _own_last_at():
    """本地动作层记的「我刚动过」时间戳（我上次动作.json 的 at，epoch 秒）。读不到返回 0。"""
    try:
        d = json.load(open(os.path.join(HERE, "我上次动作.json"), encoding="utf-8"))
        v = float(d.get("at") or 0)
        return v if v > 1e9 else 0.0
    except Exception:
        return 0.0


def _idle_is_mine(idle):
    """空闲 x 秒，但 x 秒前那次输入其实是脊髓自己注入的 → 不算「她正在用键鼠」。

    2026-11-26（剪辑师实测）：点完 2.4 秒再点，被 idle_ge_4s 拒——她根本没碰鼠标，
    是脊髓上一次注入的输入把 GetLastInputInfo 刷新了。判据：最后输入时刻与我自己记的
    动作时刻相差 ≤1.5s、且那次动作在 8 秒内，就当成自己的。
    """
    if idle is None:
        return False
    at = _own_last_at()
    if not at:
        return False
    now = time.time()
    if (now - at) > 8:
        return False
    # 容差与 闸门.py 的 MINE_TOLERANCE(0.3) 对齐：at 是动作**结束**时写的，最后输入时刻比它早
    # 约 0.15s（move+down+up），所以给到 0.4。原来写 1.5 太松 —— 她在我点完 1 秒内接手鼠标，
    # 也会被当成「我自己的输入」放过去（2026-11-26 实测：注入外部鼠标 0.5s 后仍被放行）。
    return abs((now - float(idle)) - at) <= 0.4


def _trace_tail(n=300):
    out = []
    try:
        with open(TRACEF, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception:
        return out
    for line in lines[-n:]:
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


POS_DIR = os.path.join(TRACE_DIR, "正样本")


def _grab_region_gdi(box):
    """屏幕上一小块 → PIL 图（实现见 抓屏.py，BitBlt 直拷）；抓不到返回 None。

    2026-12-01（t4 性能第二刀）的结论不变：BitBlt 与 ImageGrab 像素逐字节相同，只是快。
    2026-12-13（sense-screenshot-three-impls）：这段搬进 抓屏.py，全仓只此一份。
    """
    return 抓屏.抓成PIL(tuple(box))


def _intersect_screen(box):
    """框 (l,t,r,b) 与虚拟屏求交；**不夹 0**（C3）。

    副屏挂在主屏左侧/上方时，落点 x 本来就是负的。旧写法 `max(0, cx-80)` 会把「量哪一块」
    整体挪到 0..580，于是点的是 -500 处、量的却是 580px 外的另一块屏幕 —— 像素自然没变化，
    回执就像在说「点了没反应」。求交后仍为负就保留负值：负坐标是真实坐标，不是错误。
    完全在屏外时原样交回（不挪框），让 _hash_region 自己去失败，别用假区域冒充证据。
    """
    try:
        l_, t_, r_, b_ = [int(v) for v in box]
    except Exception:
        return box
    sb = _screen_bounds()
    if not sb:
        return (l_, t_, r_, b_)
    nl, nt = max(int(sb[0]), l_), max(int(sb[1]), t_)
    nr, nb = min(int(sb[2]), r_), min(int(sb[3]), b_)
    if nr - nl < 2 or nb - nt < 2:
        return (l_, t_, r_, b_)
    return (nl, nt, nr, nb)


def _hash_region(box):
    """截一小块并算 md5。动作.ps1 不回 changed，点击的像素变化只能自己量。

    2026-12-01（t4）：先走 BitBlt（实测 4.4ms/次），失败再退回 ImageGrab（40ms/次）。
    两条路的像素验过逐字节一致，所以 hash 与判据都不变——只是拿得更快。
    """
    try:
        import hashlib
        im = _grab_region_gdi(box)
        if im is not None:
            return hashlib.md5(im.tobytes()).hexdigest()[:12], im
    except Exception:
        pass
    try:
        import hashlib
        from PIL import ImageGrab
        im = ImageGrab.grab(bbox=box, all_screens=True)
        return hashlib.md5(im.tobytes()).hexdigest()[:12], im
    except Exception:
        return None, None


def _win_rect(hwnd):
    """窗口整幅矩形（物理像素）；拿不到返回 None。

    2026-12-06：改成走 坐标.window_rect——**不再把 left/top 夹到 0**。副屏挂在主屏左侧/上方时
    窗口坐标本来就是负的，夹 0 会把「相对窗口」的偏移和落点一起算错（而且错得很像成功）。
    """
    try:
        box = _XY.window_rect(hwnd) if _XY is not None else None
        if not box:
            return None
        if box[2] - box[0] < 40 or box[3] - box[1] < 30:
            return None
        return box
    except Exception:
        return None


def _wtitle(hwnd):
    try:
        import ctypes
        n = ctypes.windll.user32.GetWindowTextLengthW(int(hwnd))
        buf = ctypes.create_unicode_buffer(n + 2)
        ctypes.windll.user32.GetWindowTextW(int(hwnd), buf, n + 2)
        return buf.value
    except Exception:
        return ""


def _thumb(box, width=480, hwnd=None):
    """窗口整幅缩到 480 宽的缩略图（2026-11-28）：只留结构变化，抗光标/动画的零星像素。
    给了 hwnd 就用 PrintWindow 拿窗口自己的画面——屏幕截图拿的是「盖在上面的窗口」，
    被遮挡时它会读到别人的像素，于是明明变了也判 no_effect（2026-11-28 实测踩到）。"""
    im = None
    if hwnd:
        try:
            import 识屏 as _OCRm
            im, _meta = _OCRm.capture_window(int(hwnd))
        except Exception:
            im = None
    try:
        if im is None:
            from PIL import ImageGrab
            im = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
        if im.width > width:
            im = im.resize((width, max(1, int(im.height * width / im.width))))
        return im
    except Exception:
        return None



# ---------------------------------------------------------------------------
# 2026-12-02（t15 / t9 审 H-2）：像素归属
#
# 旧问法：「这块矩形有没有被别的窗口压住」（20 点网格 + WindowFromPoint）。
# 两个漏：
#   ① 网格间距 ~40×38px，24×24 的小浮层能整块躲进格点之间（实测能在格点上全落空）；
#   ② WindowFromPoint 跳过 WS_EX_TRANSPARENT 的分层窗——本机 HUD 正是这类，
#      它明明压在上面，WindowFromPoint 却把下面的窗口报上来。
# 新问法：**先看哪几个像素真的变了，再逐点问「这一点最顶层是谁」**。
# 顶层怎么判：EnumWindows 的顺序就是 Z 序（从顶到底），第一个「可见 + 覆盖该点」的
# 窗口就是这一点的最顶层——分层窗、透明窗一个不漏。
# 措辞纪律：全部采样点都属目标，只能说「采样推断这是目标的像素」，
# 不许说成「这块像素一定是自己的」——采样不是证明。
# ---------------------------------------------------------------------------
_Z_PROC = None


def _z_windows():
    """顶层窗口按 Z 序（从顶到底），只留「看得见」的：可见、非最小化、非 DWM 隐藏、面积>0。

    2026-12-13（core-window-enum-clones）：枚举收口到 `窗口表`，四条判据写成显式过滤
    （visible / iconic=False / cloaked=False / min_size=2），z 序即 EnumWindows 序。
    注意与 `_win_all` 的口径差：这里**排除最小化**（`IsIconic`）。历史上 目标.enum_windows
    会列最小化的资源管理器、这里不列——这是「同一扇窗在一个动词里在、在另一个动词里不在」
    的典型现场，保留差异（采样只该采看得见的像素），但现在是**同一个枚举源上的一个显式筛选项**，
    不是两段各自为政的回调。
    """
    import 窗口表
    out = []
    for w in 窗口表.安全列举(过滤={"visible": True, "iconic": False,
                               "cloaked": False, "min_size": 2}, 排序="z"):
        out.append({"hwnd": int(w["hwnd"]), "cls": w["cls"], "title": w["title"][:60],
                    "pid": int(w["pid"]),
                    "l": int(w["rect_ltrb"][0]), "t": int(w["rect_ltrb"][1]),
                    "r": int(w["rect_ltrb"][2]), "b": int(w["rect_ltrb"][3]),
                    "layered": bool(w["layered"]), "transparent": bool(w["transparent"])})
    return out


def _pix_knobs():
    """采样旋钮：--cap 采样点上限、--thr 像素差阈值。CLI 可改，回执里写出来供复核。
    2026-12-13（core-argv-side-parsers）：这段自己摸 `--k v` 与 `--k=v` 的扫描并进唯一解析入口
    （入口本来就同时认这两种写法，所以外面这一层只是把串转成 float）。"""
    def _gi(name, dflt):
        try:
            v = str(_VP.取值(_argname(name), "") or "").strip()
            if v != "":
                return float(v)
        except Exception:
            pass
        return dflt
    try:
        _c = int(_gi("--cap", 64))
        _t = int(_gi("--thr", 18))
    except Exception:
        _c, _t = 64, 18
    return max(8, min(2048, _c)), max(1, min(120, _t))


def _win_root(hwnd):
    import ctypes
    try:
        return int(ctypes.windll.user32.GetAncestor(ctypes.c_void_p(int(hwnd)), 2) or 0)
    except Exception:
        return 0


def _win_probe(hwnd):
    """一个窗口的可判属性，子窗也用同一套（可见/矩形/类名/pid/层级位/父窗/根窗）。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = int(hwnd)
    if not h:
        return None
    try:
        if not u.IsWindowVisible(ctypes.c_void_p(h)):
            return None
        r = wintypes.RECT()
        if not u.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)):
            return None
        if r.right - r.left < 1 or r.bottom - r.top < 1:
            return None
        cb = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(ctypes.c_void_p(h), cb, 128)
        tb = ctypes.create_unicode_buffer(120)
        u.GetWindowTextW(ctypes.c_void_p(h), tb, 120)
        _pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(_pid))
        ex = int(u.GetWindowLongW(ctypes.c_void_p(h), -20)) & 0xFFFFFFFF
        par = int(u.GetAncestor(ctypes.c_void_p(h), 1) or 0)      # GA_PARENT
        # 穿透/分层样式常常挂在祖先上（tk 画布窗自己不带 WS_EX_TRANSPARENT，带的是它的包裹窗），
        # 只读自己那一层会把「点击穿得过去的窗」误读成普通窗——t19 实测。
        _up_t = bool(ex & 0x00000020)
        _up_l = bool(ex & 0x00080000)
        _hp = par
        for _i in range(8):
            if not _hp:
                break
            _ex2 = int(u.GetWindowLongW(ctypes.c_void_p(_hp), -20)) & 0xFFFFFFFF
            _up_t = _up_t or bool(_ex2 & 0x00000020)
            _up_l = _up_l or bool(_ex2 & 0x00080000)
            _hp = int(u.GetAncestor(ctypes.c_void_p(_hp), 1) or 0)
        return {"hwnd": h, "cls": cb.value, "title": tb.value[:60], "pid": int(_pid.value),
                "l": r.left, "t": r.top, "r": r.right, "b": r.bottom,
                "layered": bool(ex & 0x00080000), "transparent": bool(ex & 0x00000020),
                "layered_up": _up_l, "transparent_up": _up_t,
                "parent": par, "root": _win_root(h)}
    except Exception:
        return None


def _deepest_at(top, px, py, cache, depth=0, max_depth=6, max_siblings=400):
    """从 top 起沿子窗链往下，返回 (这一点上最深的可见窗口, 截断说明)。

    子窗 Z 序：GetWindow(GW_CHILD=5) 给最上面的子窗，GW_HWNDNEXT=2 依次往下。

    2026-12-02（t19 / t18 假阴性）：原来撞上限时**静默 return None**，调用方拿上层窗顶替，
    于是「深不下去」被报成了「走到底了、全是目标的」。现在把截断往上抛：
    只要这一层下面还有盖住该点的子窗、而我已经不能再下（层数/兄弟数到顶），
    就返回 truncated 说明——调用方据此把结论降成 unknown，而不是拿上一个好消息冒充。
    """
    import ctypes
    u = ctypes.windll.user32
    if depth >= max_depth:
        _has = False
        _n = 0
        _hid = 0
        h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
        while h and _n < max_siblings:
            _n += 1
            info = cache.get(h, -1)
            if info == -1:
                info = _win_probe(h)
                cache[h] = info
            if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
                _has = True
                break
            if not info:
                try:
                    _ir2 = _win_rect(h)
                except Exception:
                    _ir2 = None
                if _ir2 and _ir2[0] <= px < _ir2[2] and _ir2[1] <= py < _ir2[3]:
                    _has = True
                    _hid = int(h)
                    break

            h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
        if _has:
            return None, {"truncated": True, "max_depth": int(max_depth),
                          "hit_depth": int(depth), "at_hwnd": int(top),
                          "siblings": int(_n),
                          "reason": ("hidden_parent" if _hid else "depth_cap")}
        return None, None
    h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
    n = 0
    while h:
        n += 1
        if n > max_siblings:
            return None, {"truncated": True, "max_depth": int(max_depth),
                          "hit_depth": int(depth), "at_hwnd": int(top),
                          "siblings": int(n), "reason": "sibling_cap"}
        info = cache.get(h, -1)
        if info == -1:
            info = _win_probe(h)
            cache[h] = info
        if not info:
            # 2026-12-02（t21 ③）：不可见窗（_win_probe 直接 return None）以前被静默跳过，
            # 于是「父窗藏着、子窗盖着这一点」整条链看不见、什么都不留。现在至少留一句：
            # 这一层不可见，我没往下看。Windows 也不画它，所以按「看不见」记，不按「看错」。
            _ir = None
            try:
                _ir = _win_rect(h)
            except Exception:
                _ir = None
            if _ir and _ir[0] <= px < _ir[2] and _ir[1] <= py < _ir[3]:
                return None, {"truncated": True, "max_depth": int(max_depth),
                              "hit_depth": int(depth), "at_hwnd": int(h),
                              "siblings": int(n), "reason": "hidden_parent"}
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep, trunc = _deepest_at(h, px, py, cache, depth + 1, max_depth, max_siblings)
            if trunc:
                return None, trunc
            return (deep or info), None
        h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
    return None, None


def _changed_points(im0, im1, cap=64, thr=画面差.THR_PIXEL):
    """两帧里**真正变了**的像素坐标（图内坐标）+ 采样说明。

    2026-12-14（债 core-pixel-diff-clones）：像素算术搬进 `画面差.points`（唯一实现），
    阈值默认值同源（`画面差.THR_PIXEL`=18）。这里只剩「异常时别把整条动作带崩」这一层。
    """
    try:
        return 画面差.points(im0, im1, cap=cap, thr=thr)
    except Exception as _e:
        return [], {"mode": "error: %s" % str(_e)[:60], "total": 0}


def _hit_belongs_to_target(hit, tgt):
    """采样点最顶层是否属于目标窗口（2026-12-11 假红判据）。

    归属成立任一即可：同 hwnd / GA_ROOT 相等 / 同进程 pid。
    原来只认「root==目标 且 pid==目标 pid」，把 Chrome_RenderWidgetHostHWND
    这类目标进程自己的前台子窗判成外人 → click 假红。
    """
    if not hit or not tgt:
        return False
    try:
        _h, _t = int(hit.get("hwnd") or 0), int(tgt)
    except Exception:
        return False
    if not _h or not _t:
        return False
    if _h == _t:
        return True
    import ctypes
    u = ctypes.windll.user32
    try:
        _rt = int(u.GetAncestor(_t, 2) or _t)
        if int(u.GetAncestor(_h, 2) or _h) == _rt:
            return True
        if hit.get("root") and int(hit.get("root")) == _rt:
            return True
        _p1, _p2 = _hwnd_pid(_h), _hwnd_pid(_t)
        if _p1 and _p2 and _p1 == _p2:
            return True
    except Exception:
        pass
    return False


def _ev_mirror(d, src_prefix="spot"):
    """把「屏幕像素三件套」在 spot_* 与 pixel_* 两套键名下都写一份（同值）。

    2026-12-14（core-click-dual-evidence-chain）：web/CDP 路（act/click 走 CDP 那支）历史键名是
    `spot_changed_raw` / `spot_area_trusted` / `spot_owners`，win32 主路是 `pixel_changed_raw` /
    `pixel_area_trusted` / `pixel_owners`——**同一个东西两个名字**，下游读回执得记住自己走的是哪条路。

    这里只做「补键」：从 `src_prefix` 那套读，往另一套补，缺的才补、已有的不覆盖，判定一律不动。
    没有对应值的键（比如没有目标窗口时根本没写 owners）就不补——不凭空造 null 冒充「测过」。
    """
    if not isinstance(d, dict):
        return d
    other = "pixel" if src_prefix == "spot" else "spot"
    pairs = ("changed_raw", "area_trusted", "owners", "knobs")
    for k in pairs:
        src = "%s_%s" % (src_prefix, k)
        dst = "%s_%s" % (other, k)
        if src in d and dst not in d:
            d[dst] = d[src]
    return d


def _pixel_area_verdict(im0, im1, rect, hwnd, cap=None, thr=None):
    """变化的这些像素，最顶层分别是谁？→ {trusted, points, hit_rate, owners, knobs, ...}

    rect=(x1,y1,x2,y2) 屏幕坐标；im 是这块屏幕的抓图（缩略图也行，按比例映射）。
    trusted: True=所有采样点最顶层都属目标；False=有别人的窗口压着；None=无从判断。

    归属三层（t17，2026-12-11 假红判据起判定走 `_hit_belongs_to_target`）：
      · hwnd == 目标                              → target（目标窗口自己的像素）
      · 同句柄 / GA_ROOT 相同 / 同 pid 任一成立   → target_child（目标自己的按钮/编辑框等控件，
                                                     含 Chrome_RenderWidgetHostHWND 这类前台子窗）
      · 其余                                      → foreign（别的进程的窗；被 SetParent 进来的外部窗也在这里，
                                                    回执 foreign_sample 里带 hwnd，能直接说出来是谁）
    注意：这是**采样推断**，不是像素归属证明。采样密度写在 sampling/knobs 里，可复核。
    """
    if cap is None or thr is None:
        _c0, _t0 = _pix_knobs()
        cap = _c0 if cap is None else cap
        thr = _t0 if thr is None else thr
    out = {"verdict": "unknown", "trusted": None, "points": 0, "foreign_pts": 0,
           "hit_rate": None, "owners": [], "foreign_sample": [],
           "knobs": {"cap": int(cap), "thr": int(thr)},
           "note": "这是采样推断，不是像素归属证明"}
    if not rect:
        out["verdict"] = "no_rect"
        out["note"] = "没有给矩形，归属无从问起"
        return out
    try:
        x1, y1, x2, y2 = [int(v) for v in rect]
    except Exception:
        out["verdict"] = "bad_rect"
        out["note"] = "矩形不合法，归属无从问起"
        return out
    if not hwnd:
        out["verdict"] = "no_target"
        out["note"] = "没给目标窗口，归属无从问起（不是「干净」）"
        return out
    # 2026-12-02（t21 ①）：先判「图和 rect 是不是同一块地方」，再算归属。
    # 改前 sx = rect_w/im_w 无条件按比例压：喂整屏 2560×1440 的图 + 60 宽的 rect，
    # sx=0.0234，一百多个采样点全挤到左边缘，结论照样 trusted —— 坐标算错了还理直气壮判可信。
    # 现在：同尺寸（差≤1px）免缩放；图比 rect 小且横竖比例一致（差≤8%、放大≤8 倍）按缩略图映射
    # 并在回执写 scaled；其余一律 image_rect_mismatch、不算。
    _sz0 = tuple(im0.size) if (im0 is not None and hasattr(im0, "size")) else None
    _rw, _rh = int(x2 - x1), int(y2 - y1)
    _sc = {"sx": 1.0, "sy": 1.0, "kind": "same_size"}
    _size_note = ""
    if _sz0 and _rw > 0 and _rh > 0:
        _iw, _ih = int(_sz0[0]), int(_sz0[1])
        if abs(_iw - _rw) <= 1 and abs(_ih - _rh) <= 1:
            _size_note = "图 %d×%d、rect %d×%d（未缩放）" % (_iw, _ih, _rw, _rh)
        elif _iw <= _rw + 1 and _ih <= _rh + 1:
            _sx = float(_rw) / float(max(1, _iw))
            _sy = float(_rh) / float(max(1, _ih))
            _err = abs(_sx - _sy) / max(_sx, _sy, 1e-9)
            if _err > 0.08 or max(_sx, _sy) > 8.0:
                out["verdict"] = "image_rect_mismatch"
                out["trusted"] = None
                out["image_size"] = [_iw, _ih]
                out["rect_size"] = [_rw, _rh]
                _big = max(_sx, _sy)
                if _err > 0.08:
                    out["note"] = "图和 rect 的横竖比例对不上，没算"
                    # 2026-12-02（t23 ㈡）：阈值判断必须写原始值。改前 %.0f 把 8.12% 印成「8%」，
                    # 而线就是 8%——读的人会以为没超。
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖缩放差 %.2f%%（%.3f×/%.3f×），"
                                  "超了 8%% 的线——这不像同一块地方的缩略图，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _sx, _sy))
                else:
                    out["note"] = "放大超过 8 倍，没算"
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖比例倒是一致（差 %.2f%%），"
                                  "但放大 %.3f× 超过 8 倍的线——这么小的图铺到这么大一块地方，"
                                  "映射误差比结论还大，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _big))
                return out
            _sc = {"sx": _sx, "sy": _sy, "kind": "downscaled"}
            out["scaled"] = {"from": [_iw, _ih], "to": [_rw, _rh],
                             "sx": round(_sx, 4), "sy": round(_sy, 4), "kind": "downscaled"}
            _size_note = "图 %d×%d、rect %d×%d（按 %.2f×/%.2f× 缩小图映射回 rect）" % (
                _iw, _ih, _rw, _rh, _sx, _sy)
        else:
            out["verdict"] = "image_rect_mismatch"
            out["trusted"] = None
            out["image_size"] = [_iw, _ih]
            out["rect_size"] = [_rw, _rh]
            out["note"] = "图比 rect 大，不是这块地方的截图，没算"
            out["why"] = ("图 %d×%d 比 rect %d×%d 还大：这不是把这块地方缩出来的图（多半喂了整屏、"
                          "或者别的区域）。按它算归属会把采样点压到一处、得出看着可信但坐标全错的结果"
                          "——已拒绝。verdict 给 image_rect_mismatch、trusted 留空："
                          "这是「没算」，不是「算出来不信任」。" % (_iw, _ih, _rw, _rh))
            return out
    if _size_note:
        out["size_note"] = _size_note
    pts, samp = _changed_points(im0, im1, cap=cap, thr=thr)
    out["sampling"] = samp
    if not pts:
        _mode = samp.get("mode")
        out["verdict"] = _mode if _mode in ("no_change", "no_image", "size_mismatch") else "no_changed_pixels"
        if _mode == "no_image":
            out["note"] = "没取到图，没测"
        elif _mode == "size_mismatch":
            out["note"] = "两帧尺寸不一致，没比"
        else:
            out["note"] = "没有找到变化的像素，归属无从问起（不是「干净」，是「没东西可查」）"
        return out
    sx = float(_sc["sx"])
    sy = float(_sc["sy"])
    zs = _z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(max(sx, sy), 2)
    import ctypes
    from ctypes import wintypes
    _u = ctypes.windll.user32
    _tgt = int(hwnd or 0)
    _tgt_pid = 0
    if _tgt:
        _p = wintypes.DWORD()
        try:
            _u.GetWindowThreadProcessId(ctypes.c_void_p(_tgt), ctypes.byref(_p))
            _tgt_pid = int(_p.value)
        except Exception:
            _tgt_pid = 0
    _cache = {}
    mine = 0
    foreign = 0
    none_pt = 0
    child_pts = 0
    trunc_pts = 0
    trunc_info = None
    transp = 0
    owners = {}
    fsample = []

    def _key(kind, hit):
        return (kind, (hit or {}).get("cls", ""), (hit or {}).get("pid", 0),
                (hit or {}).get("hwnd", 0) if kind != "target" else 0)

    for (ix, iy) in pts:
        px = int(x1 + ix * sx)
        py = int(y1 + iy * sy)
        top = None
        for w in zs:
            if w["l"] <= px < w["r"] and w["t"] <= py < w["b"]:
                top = w
                break
        if top is None:
            none_pt += 1
            owners[("none", "", 0, 0)] = owners.get(("none", "", 0, 0), 0) + 1
            if len(fsample) < 4:
                fsample.append({"p": [px, py], "on": None,
                                "note": "这一点上没有可见窗口"})
            continue
        hit, _tr = _deepest_at(top["hwnd"], px, py, _cache)
        if _tr:
            # 撞上限：这一点的归属**没查到底**，不许算成任何一类的证据
            trunc_pts += 1
            if trunc_info is None:
                trunc_info = _tr
            if len(fsample) < 4:
                _sp = dict(_tr)
                _sp.update({"p": [px, py], "on": None, "sample_total": len(pts),
                            "note": "这一点下面还有子窗，我没能看下去"})
                fsample.append(_sp)
            continue
        hit = hit or top
        hit_h = int(hit["hwnd"])
        if _tgt and hit_h == _tgt:
            mine += 1
            owners[_key("target", hit)] = owners.get(_key("target", hit), 0) + 1
            continue
        # 2026-12-11 假红判据：目标进程自己的前台子窗（如 Chrome_RenderWidgetHostHWND）
        # 也算 target_child——按 hwnd/GA_ROOT/同 pid 判，不再只认「root+pid 双等」。
        if _tgt and _hit_belongs_to_target(hit, _tgt):
            mine += 1
            child_pts += 1
            owners[_key("target_child", hit)] = owners.get(_key("target_child", hit), 0) + 1
            continue
        foreign += 1
        _transp_here = bool(hit.get("transparent") or hit.get("transparent_up"))
        if _transp_here:
            transp += 1
        _reparented = bool(_tgt and int(hit.get("root") or 0) == _tgt)
        owners[_key("foreign", hit)] = owners.get(_key("foreign", hit), 0) + 1
        if len(fsample) < 4:
            fsample.append({"p": [px, py], "on": hit.get("cls"), "title": hit.get("title"),
                            "hwnd": hit_h, "pid": hit.get("pid"),
                            "layered": hit.get("layered"), "transparent": hit.get("transparent"),
                            "transparent_up": hit.get("transparent_up"),
                            "parent": hit.get("parent"), "root": hit.get("root"),
                            "transparent": bool(hit.get("transparent")),
                            "reparented_child": _reparented,
                            "sample_total": len(pts)})
    out["points"] = len(pts)
    out["foreign_pts"] = foreign + none_pt
    out["target_child_pts"] = child_pts
    # 全部点都撞上限时 mine=0 会让 hit_rate 读成「0% 属于目标」——那是假数，写 null
    out["hit_rate"] = (None if (trunc_pts and not (mine or foreign or none_pt))
                        else round(mine / float(len(pts)), 3))
    out["owners"] = [{"on": k[0], "cls": k[1], "pid": k[2], "hwnd": k[3], "count": v}
                     for k, v in sorted(owners.items(), key=lambda kv: -kv[1])]
    out["foreign_sample"] = fsample
    out["truncated"] = bool(trunc_pts)
    out["trunc_pts"] = int(trunc_pts)
    out["foreign_transparent_pts"] = int(transp)
    if trunc_info:
        out["trunc"] = trunc_info
    if trunc_pts and not (foreign or none_pt):
        # 2026-12-02（t19 ①）：没查到底 = unknown。既不是 trusted，也不是 foreign。
        _ti = trunc_info or {}
        out["verdict"] = "unknown"
        out["trusted"] = None
        if _ti.get("reason") == "hidden_parent":
            out["why"] = ("有 %d 个采样点落在不可见父窗里（hwnd=%s，第 %s 层）：这一层 Windows 自己"
                          "都不画，我按可见性判断到这儿就断了——所以答案是「不知道」，不是「干净」"
                          "（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("at_hwnd"), _ti.get("hit_depth")))
        else:
            out["why"] = ("有 %d 个采样点只走到第 %s 层就到上限了（%s），这块下面还有东西我没看——"
                          "所以答案是「不知道」，不是「干净」（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("hit_depth"), _ti.get("reason")))
        out["note"] = "这是采样推断，不是像素归属证明"
        return out
    if foreign or none_pt:
        out["verdict"] = "foreign"
        out["trusted"] = False
        _bits = []
        for k, v in sorted(owners.items(), key=lambda kv: -kv[1]):
            if k[0] in ("target", "target_child"):
                continue
            if k[0] == "none":
                _bits.append("没有可见窗口×%d" % v)
                continue
            _came = "，被 SetParent 进来的子窗" if any(
                s.get("reparented_child") and s.get("hwnd") == k[3] for s in fsample) else ""
            _bits.append("%s hwnd=%s(pid %s%s)×%d" % (k[1] or "?", k[3] or "?", k[2], _came, v))
        _tp = ""
        if transp:
            _tp = "；其中 %d 个是穿透窗（WS_EX_TRANSPARENT）：像素属于它、点击能穿过" % transp
        _tq = ""
        if trunc_pts:
            _tq = "；另有 %d 个点只走到第 %s 层就到上限了，下面没看" % (
                trunc_pts, (trunc_info or {}).get("hit_depth"))
        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s%s%s（采样推断，不是像素归属证明）"
                      % (len(pts), foreign + none_pt, "；".join(_bits)[:200], _tp, _tq))
        out["note"] = "这是采样推断，不是像素归属证明"
    else:
        out["verdict"] = "trusted"
        out["trusted"] = True
        _ch = "，其中 %d 个落在目标自己的子控件上" % child_pts if child_pts else ""
        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口%s（采样推断，不是像素归属证明）"
                      % (len(pts), _ch))
        out["note"] = "这是采样推断，不是像素归属证明"
    # 2026-12-02（t21 ①）：why 里必须读得出「这张图多大、rect 多大、有没有缩放」——
    # 不然出了偏差，读回执的人无法自己判断证据是不是同一块地方的。
    if _size_note and out.get("why"):
        out["why"] = _size_note + "。" + str(out["why"])
    return out




def _screen_rect_uncovered(hwnd, rect=None):
    """2026-12-02（t6 审 B1）：这块屏幕像素**凭什么是目标窗口的**？

    判据（不猜、逐点问系统）：rect（缺省=窗口矩形）的四角内收 2px + 中心共 5 点，
    逐点 WindowFromPoint → GetAncestor(GA_ROOT)；5 点全落在目标 hwnd 上才算「没被别人压住」。
    任一点落在别的窗口上 → 这段屏幕像素拍的是别人的东西，不能当变更证据。

    背景：`_thumb_screen` 截的是屏幕上目标矩形那块，窗口被 HUD/浮层/--allow-covering 的
    整窗覆盖压住时拍到的是别人的像素，别人动一下就报 changed——2026-11-28 换 PrintWindow
    正是为这件事，2026-12-01 又把屏幕路接回判据，这里把门补上。
    返回 (ok, detail)。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32     # 模块级没有 u 这个别名（脊髓统.py:252 的 u 是函数内局部）
        if not hwnd or not u.IsWindow(ctypes.c_void_p(int(hwnd))):
            return False, "no_hwnd"
        if rect:
            x1, y1, x2, y2 = [int(v) for v in rect]
        else:
            r = wintypes.RECT()
            if not u.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(r)):
                return False, "no_rect"
            x1, y1, x2, y2 = r.left, r.top, r.right, r.bottom
        if x2 - x1 < 8 or y2 - y1 < 8:
            return False, "rect_too_small"
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, wintypes.UINT]
        u.GetAncestor.restype = ctypes.c_void_p
        _want = int(hwnd)
        # 5 点太稀：200x110 的浮层压在窗口一角、盖住约 10% 面积时，四角+中心全落在空处，
        # 5 点判据会说「没被压住」（实测 2026-12-02）。改成 5 列 x 4 行的网格（内收 2px），
        # WindowFromPoint 是一次系统调用级别的开销，20 点仍然极便宜。
        _xs = [x1 + 2 + (x2 - x1 - 4) * i // 4 for i in range(5)]
        _ys = [y1 + 2 + (y2 - y1 - 4) * j // 3 for j in range(4)]
        _pts = [(_px, _py) for _py in _ys for _px in _xs]
        _bad = []
        for _px, _py in _pts:
            _hit = u.WindowFromPoint(wintypes.POINT(int(_px), int(_py)))
            if not _hit:
                _bad.append({"p": [_px, _py], "on": None})
                continue
            _root = u.GetAncestor(ctypes.c_void_p(int(_hit)), 2) or _hit   # GA_ROOT
            if int(_root) != _want:
                _b = ctypes.create_unicode_buffer(128)
                u.GetClassNameW(ctypes.c_void_p(int(_root)), _b, 128)
                _bad.append({"p": [_px, _py], "on": _b.value, "hwnd": int(_root)})
        if _bad:
            return False, {"covered_by": _bad[:3], "covered_pts": len(_bad), "of": len(_pts)}
        return True, {"ok_pts": len(_pts)}
    except Exception as _e:
        return False, "exception: %s" % str(_e)[:80]


def _thumb_screen(box, width=480):
    """屏幕裁剪缩略图（2026-12-01）。

    为什么单独做一个：_thumb 优先用 PrintWindow，而 WinUI3/XAML 的弹层（Win11 记事本的
    菜单栏、右键菜单、下拉列表）PrintWindow 拍不到——实测点了「编辑」，菜单在屏幕上是真开了，
    window_diff 却报 changed_px:0，agent 按这个回执照原样再点一次就把菜单点关了。
    两路取或：PrintWindow 不受遮挡，屏幕裁剪能看见弹层。任一路显著就算变了——
    漏报的代价（重复点击、把已开的菜单关掉）比偶发误报（别人窗口在动）大得多。
    """
    try:
        from PIL import ImageGrab
        im = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
        if im.width > width:
            im = im.resize((width, max(1, int(im.height * width / im.width))))
        return im
    except Exception:
        return None


def _img_diff(im0, im1, min_ratio=画面差.MIN_RATIO, min_block=画面差.MIN_BLOCK, near=None):
    """两张缩略图的差异是否「够大」：{significant, ratio, changed_px, bbox, size}。

    判据两条取或（实现见 `画面差.stats`）：变化像素占比 ≥0.15%；或变化区域 ≥12×12 且像素数 ≥40。
    只按比例，长列表里一行字的变化会被稀释；只按包围盒，闪烁光标会被放大成「变了」。

    2026-12-14（债 core-pixel-diff-clones）：像素算术与阈值默认值都搬进 `画面差.py`，
    本函数只剩「近/远怎么分区」这条业务规则。分区理由见下（2026-12-01 t2）：
    给 near=(l,t,r,b) 就把变化拆两区，各带 changed_px / bbox / significant——旧版只给一个聚合
    bbox，「菜单在落点外弹出 / 标题栏刷新 / 落点内真变了」三种情况全塞进一个 far 标志里，
    回执只能笼统喊「坐标偏了」。注意分区里的 significant 仍按**全图**面积比，不是按分区自身面积。
    """
    out = {"significant": False, "ratio": 0.0, "changed_px": 0, "bbox": [0, 0], "size": [0, 0]}
    if im0 is None or im1 is None:
        return out
    if im0.size != im1.size:
        out.update({"significant": True, "ratio": 1.0, "reason": "size",
                    "bbox": [0, 0, im1.size[0], im1.size[1]], "size": [im1.size[0], im1.size[1]]})
        return out
    try:
        g = 画面差.mask(im0, im1)
        if g is None:
            return out
        st = 画面差.stats(g, min_ratio, min_block)
        out.update({"ratio": st["ratio"], "changed_px": st["changed_px"],
                    "bbox": st["bbox"], "size": st["size"], "significant": st["significant"]})
        if near:
            _full_area = float(max(1, g.size[0] * g.size[1]))

            def _zone(img, ox=0, oy=0):
                # min_ratio 传 0：只要计数与包围盒，显著性按**全图**面积另算（保持原口径）
                z = 画面差.stats(img, 0.0, min_block)
                bb = z["bbox"]
                zc, zw, zh = z["changed_px"], bb[2], bb[3]
                return {"changed_px": zc,
                        "bbox": ([bb[0] + ox, bb[1] + oy, zw, zh] if (zw or zh) else [0, 0, 0, 0]),
                        "significant": bool(zc and (zc / _full_area >= min_ratio or
                                                    (zw >= min_block and zh >= min_block
                                                     and zc >= 画面差.MIN_PX)))}

            try:
                nl, nt, nr, nb = [int(v) for v in near]
                nl, nt = max(0, nl), max(0, nt)
                nr, nb = min(g.size[0], nr), min(g.size[1], nb)
                if nr > nl and nb > nt:
                    out["near"] = _zone(g.crop((nl, nt, nr, nb)), nl, nt)
                    _far_img = g.copy()
                    _far_img.paste(0, (nl, nt, nr, nb))
                    out["far"] = _zone(_far_img)
                    out["near_box"] = [nl, nt, nr - nl, nb - nt]
            except Exception as e2:
                out["zone_error"] = str(e2)[:60]
    except Exception as e:
        out["error"] = str(e)[:80]
    return out


def _diff_center_screen(wd, hwnd, bbox=None):
    """把 _img_diff 的缩略图包围盒翻回屏幕坐标中心；拿不到就 None。
    用途：回执说「变了，但变的地方离落点很远」——必须给出屏幕坐标，调用方才有的用。

    2026-12-01（t2）：零面积不给中心。以前 bbox=[0,0,0,0]（没变化 / 整窗比较被跳过）也算出
    窗口左上角，于是「没变化」被报成「变化中心在窗口左上角、离落点 600px」——far 误报的根源。
    """
    try:
        bb = bbox if bbox is not None else ((wd or {}).get("bbox") or [])
        sz = (wd or {}).get("size") or []
        if len(bb) != 4 or len(sz) != 2 or not sz[0] or not sz[1] or not hwnd:
            return None
        if int(bb[2] or 0) <= 0 or int(bb[3] or 0) <= 0:
            return None       # 零面积：没有「变化中心」可言
        if not (wd or {}).get("changed_px", 1):
            return None       # 只认「真有过变化像素」的框
        box = _win_rect(hwnd)
        if not box:
            return None
        # box 是 (l, t, right, bottom)，不是 (l, t, w, h)——2026-11-28 在这里错过一次
        w = float(box[2] - box[0])
        h = float(box[3] - box[1])
        sx = w / float(sz[0])
        sy = h / float(sz[1])
        return [int(box[0] + (bb[0] + bb[2] / 2.0) * sx),
                int(box[1] + (bb[1] + bb[3] / 2.0) * sy)]
    except Exception:
        return None


DIFF_NEAR_PX = 250   # 落点「附近」半径（屏幕像素）。与旧的 far 阈值同值，只是语义改成两面都报。


def _near_thumb_box(im_or_wd, hwnd, cx, cy, near_px=DIFF_NEAR_PX):
    """把「落点 ±near_px 的屏幕矩形」换算成缩略图坐标；拿不到返回 None。

    im_or_wd 可以是 PIL 图（用 .size）或 _img_diff 的返回（用 ["size"]）。
    """
    try:
        sz = list(getattr(im_or_wd, "size", None) or (im_or_wd or {}).get("size") or [])
        box = _win_rect(hwnd) if hwnd else None
        if len(sz) != 2 or not sz[0] or not sz[1] or not box:
            return None
        w = float(box[2] - box[0])
        h = float(box[3] - box[1])
        if w <= 0 or h <= 0:
            return None
        sx = sz[0] / w
        sy = sz[1] / h
        return [int((cx - near_px - box[0]) * sx), int((cy - near_px - box[1]) * sy),
                int((cx + near_px - box[0]) * sx), int((cy + near_px - box[1]) * sy)]
    except Exception:
        return None


def _diff_report(wd, hwnd, cx, cy):
    """把一路 _img_diff 的 near/far 分区翻成屏幕坐标并算距离：{"near": {...}|None, "far": {...}|None}。"""
    rep = {"near": None, "far": None}
    if not wd or not hwnd:
        return rep
    for k in ("near", "far"):
        z = wd.get(k)
        if not z:
            continue
        cen = _diff_center_screen({"size": wd.get("size"), "changed_px": z.get("changed_px")},
                                  hwnd, bbox=z.get("bbox"))
        d = None
        if cen:
            d = int((((cen[0] - cx) ** 2 + (cen[1] - cy) ** 2) ** 0.5))
        rep[k] = {"changed_px": z.get("changed_px"), "bbox": z.get("bbox"),
                  "significant": bool(z.get("significant")), "center": cen, "distance": d}
    return rep


_POPUP_CLASS_MARKS = ("#32768", "menu", "popup", "flyout", "tooltip", "dropdown", "combobox")


def _far_kind(rep, d6):
    """2026-12-01（t2）：判定「落点之外那处变化」是不是弹层/菜单引起的。

    为什么要看类名而不是看被点控件：菜单展开时被点的是按钮（ButtonControl），
    菜单本身是另一个窗口（Win32 是 #32768，XAML 是 Popup/Flyout）。按被点控件的
    类型判会一直判成「不明」——实测 tk 菜单展开，control_before 只有 "ButtonControl:"。
    返回 (kind, class_at_far_center)。
    """
    try:
        cen = ((rep or {}).get("far") or {}).get("center")
        cls = _class_at_point(cen[0], cen[1]) if cen else ""
    except Exception:
        cls = ""
    blob = ("%s %s %s" % (cls, (d6 or {}).get("control_type") or "",
                          (d6 or {}).get("control_before") or "")).lower()
    kind = "menu_popup" if any(t in blob for t in _POPUP_CLASS_MARKS) else "elsewhere_only"
    return kind, cls


def _diff_merge(*reps):
    """两路（PrintWindow / 屏幕裁剪）分区取更可信的那份：显著的优先，其次变化像素多的。"""
    out = {"near": None, "far": None}
    for r in reps:
        for k in ("near", "far"):
            z = (r or {}).get(k)
            if not z:
                continue
            cur = out[k]
            if cur is None:
                out[k] = z
                continue
            if cur.get("significant") and not z.get("significant"):
                continue
            if z.get("significant") and not cur.get("significant"):
                out[k] = z
            elif (z.get("changed_px") or 0) > (cur.get("changed_px") or 0):
                out[k] = z
    return out


def _snap_state(hwnd=None):
    """动作前后的状态快照（2026-11-28）：前台句柄/顶层窗口数/目标标题/窗口整幅缩略。

    这是「状态差当证据」的取数端。落点像素只测 160×120，静区动作在远处生效时它看不见；
    状态差补的是「界面结构有没有变」，比像素更难被动画骗。
    """
    st = {"fg": _fg_hwnd(), "wins": len(_top_hwnds()), "title": ""}
    if hwnd:
        st["title"] = _wtitle(hwnd)[:80]
        box = _win_rect(hwnd)
        st["win_px"] = _thumb(box, hwnd=hwnd) if box else None
        # 2026-12-01：与 win_px 同一矩形，但走屏幕裁剪——PrintWindow 拍不到 XAML 弹层。
        st["scr_px"] = _thumb_screen(box) if box else None
    return st


def _state_diff(st0, st1):
    """两帧快照的差异字段（不含像素，win_px 单独用 _img_diff 判）。"""
    ch = []
    for k in ("fg", "wins", "title"):
        if (st0 or {}).get(k) != (st1 or {}).get(k):
            ch.append(k)
    return ch


def _click_samples(cx, cy, d6, img, box):
    """点完留样本 + 回写突触库（2026-11-23）。
    为什么要：原来只有失败截全屏，成功的点击一张图都不留——检测器没有正样本；
    而且坐标点击从不回写，突触库 attempts 一直是 4。
    """
    out = {"saved": None, "near": 0}
    try:
        _fb = _load_sibling("元素反馈.py")
        try:
            lib = json.load(open(os.path.join(HERE, "学习到的元素.json"), encoding="utf-8"))
            near = []
            for it in lib.get("items", []):
                c = it.get("center") or []
                if len(c) == 2 and (c[0] - cx) ** 2 + (c[1] - cy) ** 2 <= 144:
                    near.append(it)
            # 2026-11-25（t29-1）：主路回写扩到两条匹配——① 落点 12px 内的元素；
            # ② 落点上 UIA 报出来的控件身份（坐标点击没有模板名，过去这类点击从来不回写，
            #    库里 attempts 一直涨不上去，遗忘/敏化也就没有数据）。
            _why = (d6.get("why") or "")[:40]
            _keys = [it.get("template") or it.get("name") for it in near[:2]]
            if _keys:
                out["match_by"] = "near"
            else:
                _keys = _fb.keys_for(d6.get("control_before") or "", d6.get("window_title") or "")
                out["match_by"] = "control" if _keys else "none"
            _recs = []
            for _k in _keys:
                if _k:
                    _recs.append(_fb.record(_k, bool(d6.get("ok")),
                                            "click(%d,%d)%s" % (cx, cy, ("|" + _why) if _why else "")))
            out["recorded"] = _recs
            out["near"] = len(near)
        except Exception as e:
            out["near_err"] = str(e)[:60]
        if os.environ.get("SPINE_NO_SAMPLE") == "1" or has("--no-snap") or img is None:
            return out
        os.makedirs(POS_DIR, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + ("-ok" if d6.get("ok") else "-miss") + "-%d-%d.png" % (cx, cy)
        p = os.path.join(POS_DIR, name)
        img.save(p)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "file": name,
               "at": [cx, cy], "box": list(box), "ok": bool(d6.get("ok")),
               "why": (d6.get("why") or "")[:160], "window": (d6.get("window_title") or "")[:80],
               "ctrl": d6.get("control_before"), "ctrl_after": d6.get("control_after"),
               "pixel": d6.get("pixel_changed"), "ident": d6.get("ident_changed"),
               "slow": d6.get("slow_change"), "no_change_kind": d6.get("no_change_kind")}
        with open(os.path.join(POS_DIR, "meta.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        out["saved"] = os.path.relpath(p, BASE).replace("\\", "/")
    except Exception as e:
        out["err"] = str(e)[:80]
    return out


def preflight_cmd():
    """术前核对：只读。任何 critical 未过 → rc=1，界面据此禁用「开始手术」。"""
    checks = []
    def add(cid, name, ok, why="", critical=False, detail=None):
        c = {"id": cid, "name": name, "ok": bool(ok), "why": why or ("通过" if ok else "未通过"), "critical": bool(critical)}
        if detail:
            c["detail"] = detail
        checks.append(c)

    stop = os.path.exists(os.path.join(HERE, "STOP"))
    add("stop", "中止开关", not stop, "STOP 文件存在：动手动词全被拒" if stop else "未中止", True)

    ok8811, lat, err = False, None, ""
    t0 = time.time()
    try:
        import urllib.request
        json.loads(urllib.request.urlopen("http://127.0.0.1:8811/status", timeout=2).read().decode())
        ok8811 = True; lat = int((time.time() - t0) * 1000)
    except Exception as e:
        err = str(e)[:80]
    add("service", "反射服务 8811", ok8811, ("在线 %dms" % lat) if ok8811 else "不可用：" + err, True, {"latency_ms": lat})

    flags = model_flags()
    missing = [k for k, p in MODELS.items() if not os.path.exists(p)]
    add("models", "受体权重", not missing, ("缺：" + ",".join(missing)) if missing else "omni_icon / ui_detect 就绪", False, {"flags": flags})

    try:
        items = json.load(open(os.path.join(HERE, "学习到的元素.json"), encoding="utf-8")).get("items", [])
        act = sum(1 for i in items if not i.get("disabled"))
        add("elements", "突触库", len(items) > 0, "共 %d 条，可用 %d" % (len(items), act), False)
    except Exception as e:
        add("elements", "突触库", False, "读不到：" + str(e)[:60], False)

    win = str(arg("--window", "") or "")
    if win and win != "@fg":
        hits = _win_list(win.replace("(printwindow)", ""))
        ok = len(hits) == 1
        why = "找不到窗口" if not hits else ("命中 %d 个，需更精确" % len(hits) if len(hits) > 1 else "已定位")
        add("target", "手术靶窗", ok, why, True,
            {"matches": [{"title": h["title"], "rect": h["rect"]} for h in hits[:4]]})
    else:
        fg = fg_title()
        add("target", "手术靶窗", bool(fg), fg or "没有前台窗口", True)

    idle = _idle_sec()
    gate = idle is not None and idle >= 4.0
    add("gate", "让位闸", gate, ("空闲 %.1fs" % idle) if idle is not None else "读不到空闲时间", False)

    try:
        import ctypes
        u = ctypes.windll.user32
        # 2026-12-06 fix-2（m2）：自检要报**虚拟屏**（多屏/负坐标时主屏尺寸是错的），
        # 先用 GetSystemMetrics(76..79)，读不到再退主屏。
        _l0, _t0 = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        _w0, _h0 = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        if _w0 <= 0 or _h0 <= 0:
            _w0, _h0 = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
            _l0, _t0 = 0, 0
        add("screen", "屏幕坐标", _w0 >= 800 and _h0 >= 600,
            "%dx%d @(%d,%d)" % (_w0, _h0, _l0, _t0), False)
    except Exception:
        add("screen", "屏幕坐标", False, "读不到屏幕尺寸", False)

    lock = os.path.join(HERE, "脊髓锁.json")
    if os.path.exists(lock):
        age = 0; pid = "?"
        try:
            d = json.load(open(lock, encoding="utf-8"))
            pid = d.get("pid"); age = max(0, int(time.time() - int(d.get("at") or 0)))
        except Exception:
            pass
        add("lock", "动作锁", age > 15, "锁被占用 %ds（pid=%s）" % (age, pid), False)
    else:
        add("lock", "动作锁", True, "空闲")

    blocking = [c["id"] for c in checks if c["critical"] and not c["ok"]]
    warnings = [c["id"] for c in checks if not c["critical"] and not c["ok"]]
    return 0, json.dumps({
        "ok": True, "ready": not blocking, "blocking": blocking, "warnings": warnings, "checks": checks,
        "target": win or "@fg", "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }, ensure_ascii=False)


def vitals_cmd():
    """生命体征：只读。给手术监护页用，全部是真的本机状态。"""
    import urllib.request
    t0 = time.time(); svc = False
    try:
        json.loads(urllib.request.urlopen("http://127.0.0.1:8811/status", timeout=1.5).read().decode())
        svc = True
    except Exception:
        pass
    lat = int((time.time() - t0) * 1000)
    idle = _idle_sec()
    tr = _trace_tail(300)
    okc = sum(1 for t in tr if t.get("ok"))
    total = len(tr)
    now = int(time.time() * 1000)
    recent = [t for t in tr if now - int(t.get("ts") or 0) <= 5 * 60 * 1000]
    last = tr[-1] if tr else None
    fails_dir = os.path.join(BASE, "训练", "ui-detect", "fails")
    try:
        nfails = len([x for x in os.listdir(fails_dir) if x.endswith(".png")])
    except Exception:
        nfails = 0
    try:
        plans = len([x for x in os.listdir(PLAN_DIR) if x.endswith(".json")])
    except Exception:
        plans = 0
    try:
        arcs = len(json.load(open(os.path.join(HERE, "弧.json"), encoding="utf-8")).get("arcs") or [])
    except Exception:
        arcs = 0
    try:
        elements = len(json.load(open(os.path.join(HERE, "学习到的元素.json"), encoding="utf-8")).get("items", []))
    except Exception:
        elements = 0
    panel = False
    try:
        json.loads(urllib.request.urlopen("http://127.0.0.1:8813/api/health", timeout=1).read().decode())
        panel = True
    except Exception:
        panel = False
    stop = os.path.exists(os.path.join(HERE, "STOP"))
    lock_age = None
    lk = os.path.join(HERE, "脊髓锁.json")
    if os.path.exists(lk):
        try:
            lock_age = max(0, int(time.time() - int(json.load(open(lk, encoding="utf-8")).get("at") or 0)))
        except Exception:
            lock_age = 0
    models = {}
    for k, p in MODELS.items():
        ex = os.path.exists(p)
        models[k] = {"exists": ex, "enabled": model_flags().get(k, True),
                     "mtime": time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(p))) if ex else None}
    return 0, json.dumps({
        "ok": True, "service8811": svc, "latency8811_ms": lat, "panel8813": panel,
        "idle_s": round(idle, 1) if idle is not None else None,
        "gate": bool(idle is not None and idle >= 4.0), "stop": stop,
        "lock_age_s": lock_age, "models": models, "elements": elements,
        "plans": plans, "arcs": arcs, "fails_png": nfails,
        "trace": {"total": total, "ok": okc, "rate": round(okc / total, 3) if total else 0,
                  "fails": total - okc, "per_min": round(len(recent) / 5.0, 1),
                  "recent5m": len(recent), "last": last},
        "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }, ensure_ascii=False)



def _cursor_pos():
    """当前光标屏幕坐标（失败返回 None）。验收可注入假 windll。"""
    try:
        import ctypes
        from ctypes import wintypes
        _pt = wintypes.POINT()
        if not ctypes.windll.user32.GetCursorPos(ctypes.byref(_pt)):
            return None
        return int(_pt.x), int(_pt.y)
    except Exception:
        return None


def _park_cursor(x, y, tol=1):
    """把光标真实（动画）移到 (x, y) 并回读确认。

    2026-11-23（t5 F1 / t3 审查阻断项）：输入序列.ps1 的 Human-Scroll 只发 mouse_event、
    不 SetCursorPos，所以「护栏判定的点」和「滚轮真正落下的点」会不是一个地方。
    这里在滚之前先用 Human-Move（run_ps move → 动作.ps1 的 Human-Move $X $Y 200）把光标
    移过去，再 GetCursorPos 回读核对；对不上就拒绝，一格都不滚。
    返回 (ok, dict)：target / cursor_before / cursor_after。
    """
    tgt = [int(x), int(y)]
    before = _cursor_pos()
    rc_m, _b = run_motor("-Action", "move", "-X", str(tgt[0]), "-Y", str(tgt[1]))
    if rc_m != 0:
        # 2026-12-06 compat C1：移动这一步的回执要原样带回——它可能是 move 的闸拒/超时，
        # 只写一句 why 会把它洗成「普通失败」，读回执的人看不出「是闸拒的、要她本人点」。
        return False, {"why": "光标移动失败（rc=%s），一格都没滚" % rc_m, "target": tgt,
                       "cursor_before": list(before) if before else None,
                       "motor": (_last_json(_b) if isinstance(_b, (str, bytes)) else _b)}
    time.sleep(0.15)
    after = _cursor_pos()
    if (not after) or abs(after[0] - tgt[0]) > tol or abs(after[1] - tgt[1]) > tol:
        return False, {"why": "光标没到校验点（target=%s cursor=%s），已拒绝、未滚轮"
                                % (tgt, list(after) if after else None),
                       "target": tgt, "cursor_before": list(before) if before else None,
                       "cursor_after": list(after) if after else None}
    return True, {"target": tgt, "cursor_before": list(before) if before else None,
                  "cursor_after": list(after)}


def _click_family(kind, points, make_receipt, motor, collect, *,
                  want_win="", rel=False, allow_covering=False,
                  dry=False, dry_fields=None, dry_label="点击", pre_motor=None,
                  on_motor_rc=None, post=None, fail_why=None,
                  before_fallback="guard", repeat_enforce=True):
    """点击族共用骨架（2026-12-13：rclick / dbl / drag / scroll 四份重复骨架收口）。

    顺序一处定义，四个动词逐字同一条路：
      逐点前置 guard（首点吃 --rel，其余点用首点换算后的绝对坐标、rel=False）
      → _repeat_guard（同一个点抑制期内只点一次；四家齐全）
      → 基础回执（动词自己造）+ 弹窗三键透传
      → --dry 早退（不发键鼠）
      → 探针前值（每点 box / hash / 控件链）
      → pre_motor（滚动要先把光标挪到落点：可能在这里拒绝）
      → motor（动词自己的发令，顺手打自己的动作 mark）
      → rc==6 统一 lock_blocked
      → on_motor_rc（滚动 rc==2 的闸拒绝原样透出）
      → collect（等效果 + 回读后值，返回 fields / evidence / extra_ok）
      → _点击ok 唯一判决（动词里不写布尔）
      → post（拖拽的 --retry 闸）
      → fail_why（rc==0 且判红且还没有 why 时补一句）
      → mark 回读判据

    动词只保留自己特有的东西：rclick 认右键菜单（extra_ok）、dbl 认焦点、
    drag 的两点、scroll 的 delta 与光标归位。返回 (rc, 回执)。
    """
    _res = []
    _gs = []
    for _i, _p in enumerate(points):
        _x, _y = _p(_res) if callable(_p) else _p
        _rc_g, _g = guard_common(int(_x), int(_y), want_win, (rel if _i == 0 else False),
                                 allow_covering=allow_covering, verb=kind,
                                 phase=("start" if _i == 0 else "end"))
        if _rc_g:
            return _rc_g, _g
        _res.append((_g["cx"], _g["cy"]))
        _gs.append(_g)
    _rb = _repeat_guard(kind, _res[0][0], _res[0][1])
    _rb_note = None
    if _rb:
        if repeat_enforce:
            return 1, _rb
        # repeat_enforce=False（scroll）：连发是正常操作，只留痕不拦
        _rb_note = _rb.get("why") or _rb.get("note") or "repeat_blocked"
    _mg = _gs[0]
    if len(_res) == 1:
        mark("前置", True, verb=kind, window=(_mg["window_title"] or "")[:40])
    else:
        mark("前置", True, verb=kind, start=list(_res[0]), end=list(_res[-1]))
    _out = dict(make_receipt(_res, _gs))
    if _rb_note:
        _out["repeat_note"] = _rb_note
    for _k in ("popup_dismissed", "would_dismiss", "would_focus"):
        for _g in _gs:
            if _g.get(_k):
                _out[_k] = _g[_k]
                break
    if dry:
        _out["ok"] = True
        _out["dry"] = True
        if dry_fields:
            _out.update(dry_fields(_res, _gs))
        _attach_owner_busy(_out)
        mark(dry_label, True, dry=True)
        return 0, _out
    _boxes = [_point_box(_x, _y) for _x, _y in _res]
    _h0 = []
    _c0 = []
    _b0 = []
    for _i, (_x, _y) in enumerate(_res):
        _ph, _im = _hash_region(_boxes[_i])
        _h0.append(_ph)
        _ch = control_chain_at(_x, _y)
        _c0.append(_ch)
        if _ch:
            _b0.append(_ch[-1])
        else:
            _b0.append(_gs[_i]["control_before"] if before_fallback == "guard" else None)
    _ctx = {"kind": kind, "points": _res, "gs": _gs, "boxes": _boxes,
            "hash_before": _h0, "chain_before": _c0, "control_before": _b0,
            "receipt": _out, "rc": None, "body": None}
    if pre_motor:
        _abort = pre_motor(_ctx)
        if _abort:
            return _abort
    _rc, _body = motor(_ctx)
    _ctx["rc"] = _rc
    _ctx["body"] = _body
    if _rc == 6:
        # 2026-12-13：与 key/see/text 同一构造；at 是本站点特有信息，走扩展位。
        return _锁.RC_LOCK_BLOCKED, _锁.锁被占(
            _锁坐(), 准谁=_脊髓锁主, 等多久可再试=_脊髓锁等多久, 被占的东西=_脊髓锁东西,
            at=list(_res[0]), where="click",
            hint="等驱动结束再试；--dry 可先排练")
    if on_motor_rc:
        _abort = on_motor_rc(_ctx)
        if _abort:
            return _abort
    _judged = collect(_ctx) or {}
    _out.update(_judged.get("fields") or {})
    _out["ok"] = _点击ok(_out, _rc, extra_ok=bool(_judged.get("extra_ok")),
                        **(_judged.get("evidence") or {}))
    if post:
        _rc = post(_ctx, _out, _rc)
    if _rc == 0 and not _out["ok"] and fail_why:
        _fw = fail_why(_out) if callable(fail_why) else fail_why
        if _fw:
            _out.setdefault("why", _fw)
    mark("回读判据", _out["ok"], why=(_out.get("why") or "")[:80])
    return _rc, _out


def click_verdict(pixel_changed, ident_changed, focus_only, into_typed, focus_is_at_point, rc_ok=True,
                  extra_ok=False):
    """click 的通过条件（2026-11-23 抽成纯函数，判据集合与顺序逐字保持旧样，验收可脱离真机断言）：
    点中的是可输入控件（into_typed）/ 焦点落在落点控件链上（focus_is_at_point）/
    （像素变 或 控件身份变）且不是「只有焦点变」。rc 不为 0 一律不算通过。
    2026-12-13：extra_ok 是动词自带的补充证据（目前只有右键菜单 #32768 用），
    作为**输入**并进来，动词里不再自己拼布尔。"""
    if not rc_ok:
        return False
    return bool(extra_ok or into_typed or focus_is_at_point
                or ((pixel_changed or ident_changed) and not focus_only))


def _点击ok(d, rc, pixel_changed=False, ident_changed=False, focus_only=False,
            into_typed=False, focus_is_at_point=False, extra_ok=False):
    """click 的动作层判决（2026-12-05 fix-4，指挥者裁定 1/2）。三态归位，别把正常动作打成红：

      - rc != 0                                  → False（动作层就失败了）
      - 点完窗口没了（window_gone）               → True（成功终态，判据按 window_gone 分支核）
      - effect=none（画布/背景/本来就这状态）      → True（ok 保持；绿/红/未验证由 关卡 的
                                                    判无变化 定：声明 --expect none 才有证据链，
                                                    没声明就是未验证，不是红）
      - 其余                                      → click_verdict（画面/身份/焦点/输入框四类证据）
    """
    if rc != 0:
        return False
    if d.get("window_gone"):
        return True
    if str(d.get("effect") or "") == "none":
        return True
    return bool(click_verdict(pixel_changed=pixel_changed, ident_changed=ident_changed,
                              focus_only=focus_only, into_typed=into_typed,
                              focus_is_at_point=focus_is_at_point, extra_ok=extra_ok))


# 2026-11-28.16：OCR 认字的把握线。低于它就不点（不会的不硬闯）；纯函数便于脱离真机断言。
_LOW_CONF_SCORE = 把握.把握线   # 唯一数字在 把握.py（0.90）；这里只是别名，旧引用不变


def _type_state_verdict(d, tb, ta):
    """状态优先：打字前后都读得到控件文字，就拿来判落地；读不到（None）不下结论。
    tb/ta 是打字前后的文本（可读控件）。返回修改后的 d。"""
    if tb is None or ta is None:
        return d
    d["text_before_len"] = len(tb)
    d["text_after_len"] = len(ta)
    d["text_changed"] = (ta != tb)
    d["state_fields"] = ["text"] if d["text_changed"] else []
    if d.get("ok") and not d["text_changed"]:
        d["ok"] = False
        d["reason"] = "text_unchanged"
        d["why"] = "打完前后控件文字一样（%d 字 → %d 字）：字没落进这个控件" % (len(tb), len(ta))
        d["hint"] = "先 click 到输入框（或 --handle 指到输入框）再 type；只读控件打不进字"
    return d


# ==== 生产验收的证据工具（2026-12-05，节点 4182，C2）====
def _win_exe_full(hwnd):
    """窗口所属进程的 exe 全路径 + 修改时间 → 身份里的 build。
    为什么需要 build：pid/hwnd 只能证明「这个进程还活着」；exe 被换掉（重装 / 更新 /
    同名替身）时 pid 可能照样对得上，build 会变。返回 (path, pid, mtime)。

    2026-12-14（债 core-exe-name-clones）：取 pid/exe 的实现搬进 坐标（`pid_of_hwnd` /
    `exe_path_of_pid`），这里只剩「加 mtime」这一步。
    """
    import 坐标 as _C
    pid = _C.pid_of_hwnd(hwnd)
    if not pid:
        return "", 0, 0.0
    path = _C.exe_path_of_pid(pid)
    if not path:
        return "", pid, 0.0
    try:
        mt = os.path.getmtime(path)
    except Exception:
        mt = 0.0
    return path, pid, mt


def _ident_of_hwnd(hwnd):
    """一条回执能拿去比对的最小身份：pid / hwnd / title / build(=exe 名|pid|mtime)。
    读不到就留空 —— 空由判据那边的 严格_身份 判红（这里不替它兜底）。"""
    try:
        hwnd = int(hwnd or 0)
    except Exception:
        hwnd = 0
    if not hwnd:
        return {}
    try:
        b = _win_basic(hwnd)
    except Exception:
        b = {}
    path, pid, mt = _win_exe_full(hwnd)
    return {"pid": pid or None,
            "hwnd": hwnd or None,
            "title": (b.get("title") or None),
            "build": ("%s|%s|%.0f" % (os.path.basename(path or ""), pid, mt)) if path else None}


_判据缓存 = {"path": None, "mtime": None, "mod": None}


# ======================================================================================
# 2026-12-05（节点 4182，C1/C2）：身份期望的独立信源、窗口存活、被点对象写出的行
# --------------------------------------------------------------------------------------
def _win_alive(hwnd):
    """窗口还活着吗。C2 用它把「点完窗口被销毁」和「点错了/什么都没发生」分开。"""
    import ctypes
    try:
        h = int(hwnd or 0)
    except Exception:
        return False
    return bool(h) and bool(ctypes.windll.user32.IsWindow(h))


def _实例目录():
    """实例侧车（instance.json）可能在哪：① 环境变量 SPINE_INSTANCE_DIR（注入器/测试自己指，
    可以给多个，用 ; 分隔）② 工具\\界面反射\\实例\\ ③ 运行\\实例\\。
    C1：身份期望必须来自独立信源——这里是那个信源在磁盘上的落脚处。"""
    dirs = []
    for p in str(os.environ.get("SPINE_INSTANCE_DIR") or "").split(os.pathsep):
        if p and os.path.isdir(p):
            dirs.append(p)
    for p in (os.path.join(HERE, "实例"), os.path.join(HERE, "..", "..", "运行", "实例")):
        if os.path.isdir(p):
            dirs.append(os.path.abspath(p))
    return dirs


def _读实例(p):
    try:
        with open(p, encoding="utf-8") as f:
            s = json.load(f)
    except Exception as e:
        return None, p, "%s: %s" % (type(e).__name__, str(e)[:80])
    if not isinstance(s, dict):
        return None, p, "不是 JSON 对象"
    return s, p, "ok"


def _实例侧车(tag="", hwnd=0):
    """找一条实例侧车，返回 (侧车dict|None, 路径, why)。
    tag：可以是文件路径，也可以是标签（匹配路径/目录名/tag/build 字段）；hwnd：在登记表里按窗口号找。
    侧车由「起这个窗口的那一方」写（注入器/启动器），不经过点击这条判据——所以它算独立信源。"""
    t = str(tag or "").strip()
    if t and os.path.isfile(t):
        s, p, why = _读实例(t)
        return (s, p, "按路径命中") if s else (None, t, why)
    cands = []
    for d in _实例目录():
        try:
            for root, _ds, files in os.walk(d):
                for fn in files:
                    if fn.lower().endswith(".json"):
                        cands.append(os.path.join(root, fn))
        except Exception:
            continue
    # 2026-12-05（节点 4182 C1 修）：同一个标签可能留下好几轮旧侧车，按 mtime 从新到旧找，
    # 否则「期望」会拿上一轮那个窗口的身份（那正是「连错环境」）。
    def _mt(x):
        try:
            return os.path.getmtime(x)
        except Exception:
            return 0.0
    cands.sort(key=_mt, reverse=True)
    for p in cands:
        s, p, _why = _读实例(p)
        if not s:
            continue
        if t and (t in p or t == str(s.get("tag") or "") or t == str(s.get("build") or "")):
            return s, p, "按标签命中"
        if hwnd and str(s.get("hwnd")) == str(hwnd):
            return s, p, "按 hwnd 命中"
    if t:
        return None, "", "侧车登记表里没有 %r（目录：%r）" % (t, _实例目录())
    if hwnd:
        return None, "", "侧车登记表里没有 hwnd=%s 的记录" % (hwnd,)
    return None, "", "没给标签/hwnd"


def _身份期望(声明实例, 声明构建, hwnd=0):
    """C1：这次该连的是哪个实例？
    期望只从独立信源（侧车 instance.json 的 build_fp/pid/hwnd/title）出；实际永远用 Win32
    （GetWindowThreadProcessId + exe 路径 + 标题）读，两边不许同源。

    返回 dict：{expected, source, status, path, declared, sidecar_build}
      status = matched        侧车与实际一致（且调用方自称的 build 也对得上）
               conflict       侧车指的不是这个窗口，或 Win32 实际与侧车不符（连错环境/旧构建/号被复用）
               build_mismatch 侧车 build 标签 ≠ 调用方自称的 build
               missing        调用方声明了实例/构建，但找不到侧车
               not_declared   调用方没声明、登记表里也没这个窗口（不冒充有独立期望）
    """
    dec = {"instance": str(声明实例 or ""), "build": str(声明构建 or "")}
    if dec["instance"]:
        s, p, why = _实例侧车(dec["instance"], hwnd=0)
    else:
        s, p, why = _实例侧车("", hwnd=hwnd)
    if not s:
        if dec["instance"] or dec["build"]:
            return {"expected": None, "source": "声明了实例/构建但找不到侧车：%s" % why,
                    "status": "missing", "path": "", "declared": dec}
        return {"expected": None, "source": "无（未声明、登记表也没有）", "status": "not_declared",
                "path": "", "declared": dec}
    exp = {"pid": s.get("pid"), "hwnd": s.get("hwnd"), "title": s.get("title"),
           "build": s.get("build_fp") or s.get("build")}
    out = {"expected": exp, "source": "sidecar:%s" % p, "status": "matched", "path": p,
           "declared": dec, "sidecar_build": s.get("build")}
    if dec["build"] and str(s.get("build") or "") != dec["build"]:
        out["status"] = "build_mismatch"
        return out
    try:
        act = _ident_of_hwnd(int(hwnd or s.get("hwnd") or 0))
    except Exception:
        act = {}
    bad = [k for k in ("pid", "hwnd", "title", "build")
           if exp.get(k) is not None and act.get(k) != exp.get(k)]
    if bad:
        out["status"] = "conflict"
        out["mismatch"] = bad
        out["actual"] = act
    return out


def _贴身份期望(d6, 声明实例, 声明构建, hwnd, 前缀键="identity"):
    """把 _身份期望 的结果写进回执（判据 验点击/验打字 读这几个键）。返回结果 dict。
    键：identity_expected / identity_expected_source / sidecar_status / sidecar_path / identity_declared"""
    try:
        r = _身份期望(声明实例, 声明构建, hwnd)
    except Exception as e:
        r = {"expected": None, "source": "解析出错：%s: %s" % (type(e).__name__, str(e)[:80]),
             "status": "missing", "path": "", "declared": {"instance": 声明实例, "build": 声明构建}}
    if r.get("expected"):
        d6["identity_expected"] = r["expected"]
    d6["identity_expected_source"] = r.get("source")
    d6["sidecar_status"] = r.get("status")
    if r.get("path"):
        d6["sidecar_path"] = r["path"]
    d6["identity_declared"] = r.get("declared")
    if r.get("status") == "missing":
        d6["sidecar_note"] = r.get("source")
    if r.get("mismatch"):
        d6["sidecar_mismatch"] = r.get("mismatch")
    if 前缀键 and r.get("sidecar_build"):
        d6["sidecar_build"] = r.get("sidecar_build")
    return r


def _控件文本行(hwnd):
    """读一个窗口（或它的 EDIT 子控件）当前的正文，按行返回。C4：nonce 要在动作后
    由被点对象自己写出来——这里读的就是它，不是判据自己编的行。跨进程 GetWindowText 读不到，
    先走 UIA ValuePattern，再退回 SendMessage(WM_GETTEXT)。"""
    import ctypes
    from ctypes import wintypes
    h = int(hwnd or 0)
    if not h:
        return []
    txt = None
    try:
        import uiautomation as auto
        auto.SetGlobalSearchTimeout(0.6)
        c = auto.ControlFromHandle(h)
        if c is not None:
            try:
                txt = c.GetValuePattern().Value
            except Exception:
                txt = None
            if not txt:
                try:
                    txt = c.GetTextPattern().GetText(2000) or None
                except Exception:
                    txt = None
            if not txt and c.ControlTypeName in ("EditControl", "DocumentControl"):
                txt = c.Name or None
    except Exception:
        txt = None
    if txt is None:
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            # 跨进程 EDIT：GetWindowTextW 拿不到其他进程控件的正文（返回空），必须走 WM_GETTEXT。
            # 2026-12-05（节点 4182 C4）：UIA 偶尔读不到（ControlFromHandle 返 None）时，
            # 这里原来退回 GetWindowTextW → 恒空 → 回执写成「没读到任何一行」，把真写过的行判丢了。
            n = int(u.SendMessageW(wintypes.HWND(h), 0x000E, 0, 0))   # WM_GETTEXTLENGTH
            if n > 0:
                b = ctypes.create_unicode_buffer(n + 1)
                u.SendMessageW(wintypes.HWND(h), 0x000D, n + 1, b)    # WM_GETTEXT
                txt = b.value or None
            if txt is None:
                n2 = int(u.GetWindowTextLengthW(wintypes.HWND(h)))
                b2 = ctypes.create_unicode_buffer(n2 + 1)
                u.GetWindowTextW(wintypes.HWND(h), b2, n2 + 1)
                txt = b2.value or None
        except Exception:
            txt = None
    return [ln for ln in str(txt or "").splitlines()]


def _文本面(hwnd, top=0):
    """「被点对象自己写出来的行」该从哪个面读：
    ① 顶层窗口下的第一个 EDIT 子窗（正文区——点了按钮，写出来的行落在同一个窗口的正文区）
    ② 控件自己（它自己装正文时）
    ③ 顶层窗口自己。
    顺序的意思：只认「会长出新行」的那个面，不认按钮上的标签文字。"""
    h = int(hwnd or 0)
    t = int(top or 0)
    root = t or h
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        child = u.FindWindowExW(wintypes.HWND(root), None, "EDIT", None)
        if child:
            rows = _控件文本行(int(child))
            if rows:
                return int(child), rows
            return int(child), []
    except Exception:
        pass
    for cand in (h, root):
        if not cand:
            continue
        rows = _控件文本行(cand)
        if rows:
            return cand, rows
    return root, _控件文本行(root)


def _行(listens, 表头):
    """把一组字符串包成 严格_差分新命中 要的 rows 形状。"""
    return [{"v": "%s:%s" % (表头, s)} for s in (listens or [])]


def _文本面_重试(hwnd, top=0, 次数=5, 间隔=0.15):
    """读被点对象的正文，读空就再试几次——UIA/COM 在新进程里第一次调用常常回空，
    把「没读到」当成「没写出」就会误红（2026-12-05 节点 4182 C4 实测：同一条命令
    第一次读 0 行、第二次读 6 行）。只重试读，不重试动作。"""
    out = ([], 0)
    for _i in range(max(1, int(次数))):
        out = _文本面(hwnd, top)
        if out[1]:
            return out
        time.sleep(max(0.0, 间隔))
    return out


def _判据模块():
    """取 判据验收 模块；文件 mtime 变了就重新加载（2026-12-05 C1）。
    为什么得看 mtime：活着的进程（:8814 反射服务）把模块 import 在内存里，改完文件它照样跑旧
    判据 —— 「改了判据」就变成只是文件变了，跑的人还在用旧的。返回 (mod, err)。
    说明：这里按文件路径单独加载一份（模块名 判据验收_生产），不塞进 sys.modules，
    免得和别处 `import 判据验收` 抢同一格缓存、热载失效。"""
    p = os.path.join(HERE, "判据验收.py")
    try:
        mt = os.path.getmtime(p) if os.path.exists(p) else None
    except Exception:
        mt = None
    if _判据缓存["mod"] is not None and mt is not None and mt == _判据缓存["mtime"]:
        return _判据缓存["mod"], None
    if mt is None:
        return None, "判据验收.py 不存在：%s" % p
    try:
        mod = _load_sibling(p, "判据验收_生产")
        _判据缓存.update({"path": p, "mtime": mt, "mod": mod})
        return mod, None
    except Exception as _ehl:
        return None, "%s: %s" % (type(_ehl).__name__, str(_ehl)[:160])


def _验收关卡(动词, d, **上下文):
    """生产验收（2026-12-05，节点 4182，C1）：click/type/menu/find 在把 ok 交给调用方之前，
    过一遍 工具\界面反射\判据验收.py 的关卡()。方向只有一个：证据不足时 true → false。

    - 判据模块不在/导入失败也按「证据不足」处理（fail-closed），原因写进回执 验收.拒因；
    - 判据按 mtime 热载：活着的进程不重启也吃到新判据（见 _判据模块）；
    - 回执本来就 false 时不碰（关卡不负责把红翻绿，也不许翻）；
    - 关卡判的每一条都留在回执 验收.checks 里，读回执的人能看到凭什么绿/凭什么红。
    """
    _YL, _err = _判据模块()
    _was_ok = bool(d.get("ok"))
    if _YL is None:
        d["验收"] = {"verb": 动词, "pass": False,
                     "拒因": "判据验收 模块不可用：%s" % _err,
                     "checks": [{"判据": "判据模块可用", "绿": False, "why": _err}]}
    else:
        try:
            d["验收"] = _YL.关卡(动词, d, **上下文)
        except Exception as _e2:
            d["验收"] = {"verb": 动词, "pass": False, "checks": [],
                         "拒因": "关卡调用出错：%s: %s" % (type(_e2).__name__, str(_e2)[:120])}
    try:
        d["验收"]["判据文件时间"] = _判据缓存.get("mtime")
    except Exception:
        pass
    # 2026-12-11（节点 b2b2afe9）：参数闸回执不是「执行结果」——`--parse-only` 只回答收哪些参数，
    # 参数被拒时更是一个动作都没发。拿动作类判据（find 的「至少命中」等）去判它，会把
    # 「只解析」判成「没命中」并改写 rc（实测 `find --parse-only` → rc=9）。这里显式标
    # 不适用：既不说绿（没有执行过），也不算红（没执行不算失败）。
    if d.get("arg_gate"):
        # review-2 m2：闸**拒了**的时候，验收.pass 不能还是 True——只读 验收.pass 的调用方
        # 会把「被拒」读成「判据通过」。口径：被拒 = pass False（与 ok 同向）+ 级别 不适用 +
        # 拒因写明哪几个旗标；解析通过 = pass True + 级别 不适用（没执行动作，也没有可判的东西）。
        _g_unknown = list(d.get("unknown") or [])   # arg_gate 本身是 True，被拒旗标在顶层 unknown
        d["验收"] = {"verb": 动词, "pass": (not _g_unknown), "级别": "不适用",
                     "gate_pass": (not _g_unknown),
                     "未验证": [], "checks": [],
                     "拒因": ("参数闸拒绝未知旗标：%s" % ", ".join(_g_unknown)) if _g_unknown else "",
                     "why": "参数闸回执：本次没有执行任何动作，动作类判据不适用",
                     "判据文件时间": _判据缓存.get("mtime")}
    # 2026-12-05（fix-5 / C1）：模块不可用、关卡抛异常这两条兜底分支以前只写 pass，
    # 折叠进回执后读的人分不清「红」还是「没判」。级别/未验证 一律补齐。
    if isinstance(d.get("验收"), dict):
        d["验收"].setdefault("级别", "红" if not d["验收"].get("pass") else "绿")
        d["验收"].setdefault("gate_pass", bool(d["验收"].get("pass")))
        d["验收"].setdefault("未验证", [])
    if _was_ok and not d["验收"].get("pass"):
        d["ok"] = False
        d["验收_拒因"] = d["验收"].get("拒因")
        d["why"] = ((d.get("why") or "") + "｜验收关：%s" % (d["验收"].get("拒因") or ""))[:600]
    return d


def _low_conf(d, min_score=None):
    """判把握的唯一实现：2026-12-13（locate-vision-layer-imports-upper P1）已下沉到 把握.py。

    保留本函数名，是为了本文件里的老调用点（3400/3470 一带）和静态守护
    `_测试_把握单一源_20261212.py`（它按本文件里的 `def _low_conf` 找白名单行段）继续成立；
    判据、阈值、fail-closed 语义全部在 把握.py，这里只是一行转调。
    """
    return 把握._low_conf(d, min_score=min_score)


def _low_conf_why(score, n_hits):
    """「为什么没把握」的措辞：多命中 / 处数未知 / 分数未知 / 低于把握线。

    2026-12-13（locate-vision-layer-imports-upper P1）：文案实现下沉到 把握._low_conf_why，
    这里保留名字与签名（本文件 3456/3494 等调用点不变），只做转调。
    """
    return 把握._low_conf_why(score, n_hits)


def cmd_rclick(cx, cy, want_win, rel=False, allow_covering=False, dry=False):
    """右击：共用骨架 _click_family；自己特有的只有「落点上冒出右键菜单（#32768）」这一条补充证据。"""
    def _receipt(_res, _gs):
        _g = _gs[0]
        return {"verb": "rclick", "button": "right", "count": 1, "at": list(_res[0]),
                "window_class": _g["window_class"], "window_title": (_g["window_title"] or "")[:40],
                "control_type": _g["control_type"], "type_clickable": _g["type_clickable"],
                "is_leaf": _g["is_leaf"]}

    def _motor(_ctx):
        _x, _y = _ctx["points"][0]
        _rc, _b = run_motor("-Action", "click", "-X", str(_x), "-Y", str(_y), "-Button", "right")
        mark("点击", _rc == 0, at=[_x, _y])
        return _rc, _b

    def _collect(_ctx):
        _x, _y = _ctx["points"][0]
        time.sleep(0.25)
        _ca = control_chain_at(_x, _y)
        _a1 = _ca[-1] if _ca else control_at(_x, _y)
        _ph1, _img1 = _hash_region(_ctx["boxes"][0])
        _ph0 = _ctx["hash_before"][0]
        _cb = _ctx["chain_before"][0]
        _b0 = _ctx["control_before"][0]
        _px = bool(_ph0 and _ph1 and _ph0 != _ph1)
        _ident = ((bool(_b0) and bool(_a1) and (_b0 != _a1))
                  or (bool(_cb) and bool(_ca) and _cb != _ca))
        _nh, _ncls, _ntitle = window_at(_x, _y)
        _menu = bool(_ncls and str(_ncls).startswith("#32768"))
        return {"fields": {
                    "pixel_changed": _px, "hash_before": _ph0, "hash_after": _ph1,
                    "ident_changed": bool(_ident),
                    "control_before": _b0, "control_after": _a1,
                    "control_chain_before": _cb, "control_chain_after": _ca,
                    "context_menu": ({"window_class": _ncls, "window_title": (_ntitle or "")[:60]}
                                     if _menu else None)},
                "evidence": {"pixel_changed": _px, "ident_changed": bool(_ident)},
                "extra_ok": _menu}

    return _click_family(
        "rclick", [(cx, cy)], _receipt, _motor, _collect,
        want_win=want_win, rel=rel, allow_covering=allow_covering, dry=dry,
        dry_fields=lambda _res, _gs: {"would_click": "right"}, dry_label="点击",
        fail_why="点后 0.25s 画面没变、控件身份没变、落点上也没冒出右键菜单（#32768）："
                 "可能点在空白处，或目标没响应")


def _repeat_guard(verb, x, y):
    """同一个点在抑制期内只允许点一次（2026-12-01.6：治「反复点同一个地方」）。
    放行返回 None；拦下返回回执 dict。确实要点第二次用 --allow-repeat 显式放行。"""
    # 2026-12-13（core-argv-side-parsers）：从唯一解析入口取；默认值 6.0 / 3 登记在
    # 动词参数.参数定义 里（以前只活在这个函数体里，别处想读默认值只能再抄一遍）。
    if has("--allow-repeat"):
        return None
    win = _VP.默认(_verb_of_argv(), "repeat-window") or 6.0
    cap = _VP.默认(_verb_of_argv(), "repeat-cap") or 3
    try:
        if str(arg("--repeat-window", "") or "").strip():
            win = float(arg("--repeat-window"))
    except Exception:
        pass
    try:
        if str(arg("--repeat-cap", "") or "").strip():
            cap = int(arg("--repeat-cap"))
    except Exception:
        pass
    _p = os.path.join(HERE, "state", "repeat_guard.json")
    _now = time.time()
    try:
        os.makedirs(os.path.dirname(_p), exist_ok=True)
        _data = json.load(open(_p, encoding="utf-8")) if os.path.exists(_p) else {}
    except Exception:
        _data = {}
    _key = "%s:%d:%d" % (verb, int(x), int(y))
    _hist = [t for t in (_data.get(_key) or []) if _now - t < 60.0]
    _recent = [t for t in _hist if _now - t < win]
    _blocked = None
    if _recent:
        _blocked = {"ok": False, "state": "repeat_blocked", "verb": verb, "at": [int(x), int(y)],
                    "why": "同一个点 %.1fs 内已点过（最近一次 %.1fs 前）：同一处不重复点"
                           % (win, _now - _recent[-1]),
                    "next": "换落点；确实要点第二次加 --allow-repeat"}
    elif len(_hist) >= cap:
        _blocked = {"ok": False, "state": "repeat_blocked", "verb": verb, "at": [int(x), int(y)],
                    "why": "这个点在 60s 内点了 %d 次（上限 %d）" % (len(_hist), cap),
                    "next": "换落点，或加 --allow-repeat"}
    # 2026-12-02（t6 审 H2）：被拦的那一下**不进历史**。改前无条件 append，于是每被拦一次
    # 就顺延一次抑制期、60s 窗口越拦越满（t5 P4「点了 8 次（上限 3）」的文案就是这么长出来的）。
    # 被拦只记一个计数，给下次排查用，不参与任何判定。
    if _blocked is None:
        _hist.append(_now)
        _data[_key] = _hist[-8:]
    else:
        _bk = "blocked:" + _key
        _data[_bk] = int(_data.get(_bk) or 0) + 1
    try:
        json.dump(_data, open(_p, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass
    return _blocked


def _wait_effect_ms(raw, default=3000, lo=200, hi=15000):
    """--wait-effect-ms 的解析与钳制（2026-12-11 假红判据）。

    默认 3000ms，接受 200–15000；越界钳到端点并给一句 note（回执里写出来）。
    """
    if raw is None or str(raw).strip() == "":
        return int(default), ""
    try:
        v = int(float(str(raw).strip()))
    except Exception:
        return int(default), "wait-effect-ms=%r 不是数字，按默认 %dms" % (raw, default)
    if v < lo:
        return lo, "wait-effect-ms=%d 小于下限，钳到 %dms" % (v, lo)
    if v > hi:
        return hi, "wait-effect-ms=%d 超过上限，钳到 %dms" % (v, hi)
    return v, ""


def cmd_dbl(cx, cy, want_win, rel=False, allow_covering=False, dry=False, wait_effect_ms=3000):
    """双击：共用骨架 _click_family；自己特有的只有「焦点落没落到落点控件链上」这条补充证据。

    2026-12-11 假红判据：等效果的时间可配（--wait-effect-ms，默认 3000ms），轮询到变化即返回。"""
    _weff, _wnote = _wait_effect_ms(wait_effect_ms)

    def _receipt(_res, _gs):
        _g = _gs[0]
        return {"verb": "dbl", "button": "left", "count": 2, "at": list(_res[0]),
                "window_class": _g["window_class"], "window_title": (_g["window_title"] or "")[:40],
                "control_type": _g["control_type"], "type_clickable": _g["type_clickable"],
                "is_leaf": _g["is_leaf"]}

    def _motor(_ctx):
        _x, _y = _ctx["points"][0]
        _rc, _b = run_motor("-Action", "click", "-X", str(_x), "-Y", str(_y), "-Count", "2")
        mark("点击", _rc == 0, at=[_x, _y], count=2)
        return _rc, _b

    def _collect(_ctx):
        _x, _y = _ctx["points"][0]
        _rc = _ctx["rc"]
        _ph0 = _ctx["hash_before"][0]
        _cb = _ctx["chain_before"][0]
        _b0 = _ctx["control_before"][0]
        _t0 = time.time()
        _end = _t0 + (_weff / 1000.0)
        _ca, _a1, _ph1, _px, _ident, _fi, _foc = [], None, None, False, False, "", False
        while True:
            _ca = control_chain_at(_x, _y)
            _a1 = _ca[-1] if _ca else control_at(_x, _y)
            _ph1, _img1 = _hash_region(_ctx["boxes"][0])
            _px = bool(_ph0 and _ph1 and _ph0 != _ph1)
            _ident = ((bool(_b0) and bool(_a1) and (_b0 != _a1))
                      or (bool(_cb) and bool(_ca) and _cb != _ca))
            _fi = focused_info() or ""
            _foc = bool(_rc == 0 and _fi and any(_same_ctrl(_fi, c) for c in _ca))
            if _rc == 0 and (_px or _ident or _foc):
                break
            _left = _end - time.time()
            if _left <= 0:
                break
            time.sleep(min(0.1, max(0.01, _left)))
        _waited = int(round((time.time() - _t0) * 1000))
        _f = {"pixel_changed": _px, "hash_before": _ph0, "hash_after": _ph1,
              "ident_changed": bool(_ident), "focus_after": _fi, "focus_is_at_point": _foc,
              "control_before": _b0, "control_after": _a1,
              "control_chain_before": _cb, "control_chain_after": _ca,
              "wait_effect_ms": _weff, "waited_ms": _waited}
        if _wnote:
            _f["wait_effect_note"] = _wnote
        return {"fields": _f,
                "evidence": {"pixel_changed": _px, "ident_changed": bool(_ident),
                             "focus_is_at_point": _foc}}

    return _click_family(
        "dbl", [(cx, cy)], _receipt, _motor, _collect,
        want_win=want_win, rel=rel, allow_covering=allow_covering, dry=dry,
        dry_fields=lambda _res, _gs: {"would_click": 2}, dry_label="点击",
        fail_why=lambda _d: ("双击后等了 %dms（--wait-effect-ms=%d）画面没变、控件身份没变、"
                             "焦点也没落到落点控件上：可能点空或目标没响应"
                             % (int(_d.get("waited_ms") or 0), _weff)))


def _drag_retry_gate(gout, sx, sy, ex, ey, do_second, rc=0):
    """第一次拖完两端都没变化时的处置（2026-12-01，用户口径「脊髓不自作主张」）。

    原来自动换慢档 900ms 再拖一次——那是脊髓自己拿主意。现在默认只报事实 + 一条 next_cmd，
    第二次拖不拖由调用方决定（显式 --retry 才走）。返回新的 rc。
    抽成模块级函数是为了能单测这条闸（真拖一次会动鼠标，不能靠反复实测来验）。
    """
    if rc != 0 or (gout or {}).get("ok"):
        return rc
    if not has("--retry"):
        gout.setdefault("drag_retry", {"attempt": 2, "ms": 900, "ok": None,
                                       "by": "not_run", "why": "默认不自动重试"})
        gout["next_cmd"] = ("python 脊髓统.py drag --window <窗口> --from %d,%d --to %d,%d --retry"
                            % (sx, sy, ex, ey))
        gout.setdefault("why", ("第一次拖完（450ms）两端画面和控件身份都没变。要不要换慢档 900ms "
                                "再来一次，由你定：加 --retry 就走，不加就停在这里"))
        return rc
    mark("拖拽重试", True, why="慢档 900ms（--retry 显式要求）", start=[sx, sy], end=[ex, ey])
    rc2, m2 = do_second(900)
    gout["drag_retry"] = {"attempt": 2, "ms": 900, "rc": rc2, "ok": m2.get("ok"),
                          "by": "explicit --retry"}
    gout.update(m2)
    if m2.get("ok"):
        gout["why"] = "第一次拖完两端都没变，慢档 900ms 重试成功（--retry 显式要求）"
        return 0
    gout["why"] = ("拖了两次（450ms / 900ms，第二次来自 --retry）两端画面和控件身份都没变："
                   "目标可能不接受合成拖放")
    return rc2


def cmd_drag(x1, y1, x2, y2, want_win, rel=False, allow_covering=False, dry=False):
    """拖拽：共用骨架 _click_family；自己特有的只有「两点」——起点、终点各过一次前置（终点沿用起点偏移）。"""
    def _pt2(_res):
        _sx, _sy = _res[0]
        return (int(x2) + (_sx - int(x1)), int(y2) + (_sy - int(y1)))

    def _receipt(_res, _gs):
        return {"verb": "drag", "at": list(_res[0]), "to": list(_res[-1]),
                "window_class": _gs[0]["window_class"],
                "window_title": (_gs[0]["window_title"] or "")[:40],
                "start_control_type": _gs[0]["control_type"],
                "end_control_type": _gs[-1]["control_type"]}

    def _drag_once(_ms, _ctx):
        _sx, _sy = _ctx["points"][0]
        _ex, _ey = _ctx["points"][-1]
        _rc, _b = run_motor("-Action", "drag", "-X", str(_sx), "-Y", str(_sy),
                           "-X2", str(_ex), "-Y2", str(_ey), "-Ms", str(_ms))
        time.sleep(0.25)
        _c1 = control_chain_at(_sx, _sy)
        _c2 = control_chain_at(_ex, _ey)
        _h1, _im1 = _hash_region(_ctx["boxes"][0])
        _h2, _im2 = _hash_region(_ctx["boxes"][-1])
        _ph0 = _ctx["hash_before"]
        _ch0 = _ctx["chain_before"]
        _px1 = bool(_ph0[0] and _h1 and _ph0[0] != _h1)
        _px2 = bool(_ph0[-1] and _h2 and _ph0[-1] != _h2)
        _id1 = bool(_ch0[0]) and bool(_c1) and _ch0[0] != _c1
        _id2 = bool(_ch0[-1]) and bool(_c2) and _ch0[-1] != _c2
        _f = {"pixel_changed_start": _px1, "pixel_changed_end": _px2,
              "ident_changed_start": _id1, "ident_changed_end": _id2,
              "control_start_before": (_ch0[0][-1] if _ch0[0] else None),
              "control_start_after": (_c1[-1] if _c1 else None),
              "control_end_before": (_ch0[-1][-1] if _ch0[-1] else None),
              "control_end_after": (_c2[-1] if _c2 else None),
              "hash_start_before": _ph0[0], "hash_start_after": _h1,
              "hash_end_before": _ph0[-1], "hash_end_after": _h2}
        _ev = {"pixel_changed": bool(_px1 or _px2), "ident_changed": bool(_id1 or _id2)}
        return _rc, _f, _ev

    def _motor(_ctx):
        _rc, _f, _ev = _drag_once(450, _ctx)
        _ctx["drag_evidence"] = _ev
        _sx, _sy = _ctx["points"][0]
        _ex, _ey = _ctx["points"][-1]
        mark("拖拽", _rc == 0, start=[_sx, _sy], end=[_ex, _ey])
        return _rc, _f

    def _collect(_ctx):
        return {"fields": _ctx["body"], "evidence": _ctx.get("drag_evidence") or {}}

    def _post(_ctx, _out, _rc):
        _sx, _sy = _ctx["points"][0]
        _ex, _ey = _ctx["points"][-1]

        def _second(_ms):
            _rc2, _f2, _ev2 = _drag_once(_ms, _ctx)
            _m = dict(_f2)
            _m["ok"] = _点击ok(_m, _rc2, **_ev2)
            return _rc2, _m

        # 2026-12-01：不自动重试，只报事实 + next_cmd；--retry 才走第二次
        return _drag_retry_gate(_out, _sx, _sy, _ex, _ey, _second, _rc)

    return _click_family(
        "drag", [(int(x1), int(y1)), _pt2], _receipt, _motor, _collect,
        want_win=want_win, rel=rel, allow_covering=allow_covering, dry=dry,
        dry_fields=lambda _res, _gs: {"would_drag": {"from": list(_res[0]), "to": list(_res[-1])}},
        dry_label="拖拽", post=_post, before_fallback="chain",
        fail_why="拖完 0.25s 两端画面都没变、控件身份也没变：可能没真正拖起来，或目标不接受这次拖放")


def _client_center(want_win):
    """目标窗口客户区中心（客户区天然不含标题栏/边框）；want_win 空 = 当前前台。取不到返回 None。
    2026-11-24（剪辑师实测）：scroll 不给 --x/--y 时旧口径滚在「当前光标」，光标常停在标题栏，
    于是「滚了但什么都没动」。现在默认滚目标窗口客户区中心，并把来源写进回执 point_from。
    2026-12-06 fix-2（C1）：换算走 `坐标.client_rect`，不再在本文件里拼 GetClientRect+ClientToScreen
    ——内联一份换算就多一个「改坏了还全绿」的入口。"""
    try:
        w = (want_win or "").strip()
        if w.lower() in ("@fg", "fg"):   # 和 guard_common 的约定一致：@fg = 当前前台
            w = ""
        h = int(_hwnd_for_title(w) or 0) if w else int(_fg_hwnd() or 0)
        if not h:
            return None
        if _XY is None or not hasattr(_XY, "client_rect"):
            return None
        cr = _XY.client_rect(h)
        if not cr:
            return None
        cw, ch = int(cr[2]), int(cr[3])
        if cw < 120 or ch < 120:
            return None
        return [int(cr[0] + cw // 2), int(cr[1] + ch // 2)]
    except Exception:
        return None


def cmd_scroll(dir_, amount, x, y, want_win, rel=False, allow_covering=False, dry=False):
    """滚动：共用骨架 _click_family；自己特有的只有「delta 与光标归位」：
    护栏点必须就是滚轮落点——先把光标 Human-Move 过去、回读核对，对不上就一格都不滚。

    判决：位移只当观察值（滚到顶/到底本来就画面不变），ok 走 _点击ok 的 effect=none 分支
    （无位移时写明 effect="none"，有位移走 click_verdict 的 pixel 证据）。
    """
    _dir = str(dir_ or "").strip().lower()
    if _dir not in ("up", "down", "left", "right"):
        return 2, {"ok": False, "reason": "bad_dir",
                   "why": "scroll 方向非法：%r（只允许 up/down/left/right）" % _dir}
    _amount = str(amount if amount not in (None, "") else "3")
    if rel and (x is None or y is None):
        return 2, {"ok": False, "why": "scroll 的 --rel 必须同时给 --x/--y：没有坐标就不知道相对哪个客户区点换算，已拒绝、未滚轮"}
    _src = "explicit"
    if x is None or y is None:
        _cc = _client_center(want_win)
        _w = (want_win or "").strip()
        if _cc:
            sx, sy = _cc
            _src = "client_center"
        elif _w:
            return 2, {"ok": False, "why": "没给 --x/--y，又算不出窗口「%s」的客户区中心（最小化或被关掉？）："
                                            "不知道滚在哪，已拒绝、未滚轮；先 restore/确认窗口，或显式给 --x/--y" % _w[:40]}
        else:
            _cur = _cursor_pos()
            if not _cur:
                return 2, {"ok": False, "why": "没给 --x/--y，又取不到当前前台客户区中心和当前光标：不知道滚在哪，已拒绝、未滚轮"}
            sx, sy = _cur
            _src = "cursor"
    else:
        sx, sy = int(x), int(y)
    _state = {"parked": None, "spot": [int(sx), int(sy)]}

    def _receipt(_res, _gs):
        _g = _gs[0]
        return {"verb": "scroll", "dir": _dir, "amount": _amount, "at": list(_res[0]),
                "guard_point": list(_res[0]), "point_from": _src,
                "window_class": _g["window_class"], "window_title": (_g["window_title"] or "")[:40],
                "control_type": _g["control_type"]}

    def _pre(_ctx):
        _sx, _sy = _ctx["points"][0]
        _out = _ctx["receipt"]
        if _src == "cursor":
            return None
        _okp, _parked = _park_cursor(_sx, _sy)
        _state["parked"] = _parked
        if not _okp:
            _pm = (_parked.get("motor") if isinstance(_parked, dict) else None)
            if isinstance(_pm, dict) and str(_pm.get("step") or "") == "gate":
                # 2026-12-06 compat C1：park 被闸拒时原样透出闸回执
                _gr = dict(_pm)
                _gr.setdefault("verb", "scroll")
                _gr.setdefault("at", [_sx, _sy])
                _gr.setdefault("scroll_point", None)
                mark("滚动", False, why="park 被闸拒绝（%s）" % (_gr.get("reason") or ""))
                return 2, _gr
            _out.update({"ok": False, "scroll_point": None, "cursor": _parked})
            _out["why"] = _parked.get("why")
            mark("滚动", False, why="光标没到校验点")
            return 2, _out
        # park 到发滚轮之间还有 ~0.15s：弹窗可能刚冒出来、窗口也可能换了——变了一格都不滚
        _cov2 = None if allow_covering else _covering_popup(_sx, _sy)
        if _cov2 is not None:
            _t2, _d2 = _popup_desc(_cov2)
            _out.update({"ok": False, "scroll_point": None, "cursor": _parked,
                         "covered_by": _t2, "guard_step": "no_covering_popup",
                         "why": "移动光标后落点被 %s 挡住（%s）：已拒绝、未滚轮" % (_t2, _d2)})
            mark("滚动", False, why="移动后被弹窗挡住")
            return 2, _out
        _h2, _c2, _t3 = window_at(_sx, _sy)
        _wh = _ctx["gs"][0].get("window_hwnd")
        if _wh and int(_h2 or 0) != int(_wh):
            _out.update({"ok": False, "scroll_point": None, "cursor": _parked,
                         "guard_step": "point_on_window",
                         "why": "移动光标后落点窗口变了（hwnd %r → %r）：已拒绝、未滚轮"
                                % (_wh, _h2)})
            mark("滚动", False, why="移动后窗口变了")
            return 2, _out
        return None

    def _motor(_ctx):
        _sx, _sy = _ctx["points"][0]
        _state["spot"] = _cursor_pos() or [_sx, _sy]
        _rc, _b = run_motor("-Action", "scroll", "-Direction", _dir, "-Amount", _amount)
        mark("滚动", _rc == 0, dir=_dir, amount=_amount)
        return _rc, _b

    def _on_rc(_ctx):
        if _ctx["rc"] != 2:
            return None
        _gr = _last_json(_ctx["body"])
        if str(_gr.get("step") or "") == "gate":
            # 2026-12-06 fix-5（C2）：闸拒绝原样透出，别把 reason 洗成 failed
            _gr.setdefault("verb", "scroll")
            _gr.setdefault("at", list(_ctx["points"][0]))
            _gr.setdefault("scroll_point", None)
            mark("滚动", False, why="闸拒绝（%s）" % (_gr.get("reason") or ""))
            return 2, _gr
        return None

    def _collect(_ctx):
        time.sleep(0.3)
        _h1, _im = _hash_region(_ctx["boxes"][0])
        _ph0 = _ctx["hash_before"][0]
        _sh = bool(_ph0 and _h1 and _ph0 != _h1)
        _spot = _state["spot"] or list(_ctx["points"][0])
        _f = {"pixel_changed": _sh, "hash_before": _ph0, "hash_after": _h1,
              "scroll_point": [int(_spot[0]), int(_spot[1])],
              "cursor_parked": _state.get("parked"),
              # 滚到顶/到底本来就不该有变化：无位移声明 effect=none（_点击ok 的既有分支）
              "effect": ("none" if not _sh else "screen")}
        if not _sh:
            _f["scroll_no_shift"] = True
            _f["why"] = "画面没有变化（已到顶/到底，或内容不足一屏）：滚轮发了，但没有东西可滚"
        return {"fields": _f, "evidence": {"pixel_changed": _sh}}

    return _click_family(
        "scroll", [(sx, sy)], _receipt, _motor, _collect,
        want_win=want_win, rel=rel, allow_covering=allow_covering, dry=dry,
        dry_fields=lambda _res, _gs: {"would_scroll": {"dir": _dir, "amount": _amount},
                                      "scroll_point": list(_res[0]), "point_from": _src},
        dry_label="滚动", pre_motor=_pre, on_motor_rc=_on_rc, repeat_enforce=False)


def _target_mod():
    """目标.py 只加载一次，挂在 sys.modules 上。

    2026-11-25（L0 目标缓存）：以前 find/click 每次都用 spec 重新 exec 目标.py，
    模块级状态（helper 管道、语义.py 的 uiautomation 初始化、L0 存储）每次都重建，
    光这一层就 40–150ms，把 L0 省下的 UIA 搜索全吃回去。缓存模块后，
    服务进程里第二次 find/click 只剩「查缓存 + ControlFromPoint 校验」。
    代价：改了 目标.py 要重启服务或设 SPINE_TARGET_RELOAD=1 才生效。
    """
    key = "_spine_target_mod_v1"
    # 2026-12-14（债 core-target-module-two-paths）：本文件里既有 `import 目标` 也有
    # `_target_mod()`，两条路原来各拿一个模块对象——`sys.modules` 里躺着「目标」与
    # 「_spine_target_mod_v1」两份，模块级状态（`_LOCATE_DRY` 只读闸、L0 存储、语义
    # 初始化）互不可见：`import 目标` 那边设的只读，热载这份看不见，反之亦然。
    # 现在两条路共用同一个对象：先看「目标」（真 import 过的），再看旧 key，
    # 载入后两边都登记。
    m = sys.modules.get("目标") or sys.modules.get(key)
    if m is not None and not os.environ.get("SPINE_TARGET_RELOAD"):
        return m
    m = _load_sibling("目标.py", "spine_target")
    sys.modules["目标"] = m
    sys.modules[key] = m
    return m


def _cdp_for_window(win_title):
    """窗口 → 它的 CDP page（port/page/url）。

    2026-11-27（剪辑师实测报的）：Chromium/Electron 窗口用 printwindow 只能截一片空白，
    回执只说「建议改用 CDP」却不给端口，读的人容易理解成「脊髓做不了网页」，于是绕开脊髓
    自己写脚本。所以 see 里先问一次 CDP：有 page 就直接拒截图并给出端口和下一条命令。
    不是浏览器、没开调试端口、标题对不上 → 返回 (None, 原因)，see 照旧走 printwindow。
    """
    try:
        T = _target_mod()
        w, _wwhy = T.pick_window(win_title)
        if not w:
            return None, _wwhy or ("找不到窗口「%s」" % win_title)
        page, why = T.web_page_for_window(w)
        if not page:
            return None, why or "没有标题对得上的 CDP page"
        return {"port": int(page.get("port") or 0),
                "page": (page.get("title") or "")[:80],
                "url": (page.get("url") or "")[:120]}, ""
    except Exception as e:
        return None, "%s: %s" % (e.__class__.__name__, e)


MSG_LEDGER = os.path.join(HERE, "动作账本.jsonl")
MSG_WHITELIST = os.path.join(HERE, "消息动作白名单.json")


def _ledger(kind, **kw):
    """动作账本：一行一条 JSON。谁动了机器都要留痕（2026-11-27 炒股专家绕闸后加的）。"""
    try:
        rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "pid": os.getpid(),
               "owner": os.environ.get("SPINE_OWNER", ""), "seq": os.environ.get("SPINE_SEQ", "")}
        rec.update(kw)
        with open(MSG_LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _msg_whitelist():
    try:
        with open(MSG_WHITELIST, "r", encoding="utf-8") as f:
            d = json.load(f)
        out = [str(x).strip().lower() for x in d if str(x).strip()]
    except Exception:
        out = []
    # 临时放行（测试/一次性）：SPINE_MSG_ALLOW="a.exe,b.exe"，不落文件
    out += [x.strip().lower() for x in str(os.environ.get("SPINE_MSG_ALLOW", "")).split(",") if x.strip()]
    return out


def _win_exe(hwnd):
    """窗口属主的 exe 文件名（保持原大小写）+ pid。实现归 坐标（债 core-exe-name-clones）。"""
    import 坐标 as _C
    pid = _C.pid_of_hwnd(hwnd)
    path = _C.exe_path_of_pid(pid) if pid else ""
    return (os.path.basename(path) if path else ""), pid


def _win_basic(hwnd):
    import ctypes
    u = ctypes.windll.user32
    cls = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(int(hwnd), cls, 256)
    n = int(u.GetWindowTextLengthW(int(hwnd)))
    tit = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(int(hwnd), tit, n + 1)
    rc = ctypes.wintypes.RECT() if hasattr(ctypes, "wintypes") else None
    import ctypes.wintypes as wt
    rc = wt.RECT()
    u.GetWindowRect(int(hwnd), ctypes.byref(rc))
    return {"hwnd": int(hwnd), "class": cls.value, "title": tit.value,
            "rect": [rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top]}


VK_NAMES = {"ENTER": 0x0D, "RETURN": 0x0D, "ESC": 0x1B, "TAB": 0x09, "SPACE": 0x20,
            "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27, "HOME": 0x24, "END": 0x23,
            "PGUP": 0x21, "PGDN": 0x22, "DEL": 0x2E, "DELETE": 0x2E, "BACK": 0x08, "BACKSPACE": 0x08}


def _vk_of(k):
    k = str(k).strip().upper()
    if k in VK_NAMES:
        return VK_NAMES[k], None
    if len(k) >= 2 and k[0] == "F" and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
        return 0x70 + int(k[1:]) - 1, None
    if len(k) == 1 and (k.isalnum()):
        return ord(k), None
    return None, "不认识的键：" + k


def elevation_gate(pid, via="click", log=False, hwnd=0):
    """点击/消息前置：目标进程完整性高于本进程 → UIPI 会挡输入，返回拒绝回执；否则 None。

    2026-12-06：以前这种情形是「点下去没反应、回执却 ok:true」，看着像目标没响应，实际是权限不够。
    现在在门口拦：不点击、不当成功，回执带 need_user:true + reason，让她本人点（或用管理员跑）。
    `log=True` 才写动作账本——纯判定调用（测试、试算）不落账，账本行数才可断言。
    """
    if pid in (None, 0):
        return None
    try:
        g = _XY.elevation_gap(int(pid)) if _XY is not None else None
    except Exception:
        g = None
    # fix-4（m8）：只有明确 blocked=False 才放行；None（查不清）与 True 都拒绝。
    if g is not None and g.get("blocked") is False:
        return None
    _b = (g or {}).get("blocked")
    if g is None or _b is None:
        return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                "why": "判不了目标进程 %s 的完整性（%s），判不了就不动；本次未动鼠标"
                       % (int(pid), (g or {}).get("reason") or "坐标/elevation 模块不可用"),
                "via": via, "target": {}, "self_proc": {}, "hwnd": int(hwnd or 0), "pid": int(pid)}
    d = {"ok": False, "need_user": True, "reason": "elevated_target",
         "why": (g.get("reason") or "目标进程权限高于本进程，UIPI 会挡输入") + "；已拒绝、未动鼠标",
         "via": via, "target": g.get("target"), "self_proc": g.get("self")}
    if hwnd:
        d["hwnd"] = int(hwnd)
    if log:
        _ledger("refused", reason="elevated_target", via=via, pid=int(pid), hwnd=int(hwnd or 0),
                target_level=(g.get("target") or {}).get("level"),
                self_level=(g.get("self") or {}).get("level"))
    return d


def elevation_gate_hwnd(hwnd, via="click", log=False):
    """按窗口判提权（落点窗口才是真正接收输入的那个进程）。

    2026-12-06 fix-2（C2）：判定只留一份，在 `坐标.elevation_gate_hwnd`；这里只补 via 与落账。
    兜底：坐标模块导入失败时按 pid 走旧路径——不因为一个 import 失败就让整道闸失效。
    """
    if not hwnd:
        return None
    try:
        if _XY is not None and hasattr(_XY, "elevation_gate_hwnd"):
            d = _XY.elevation_gate_hwnd(int(hwnd))
        else:
            d = elevation_gate(_hwnd_pid(int(hwnd)) or 0, via=via, log=False, hwnd=int(hwnd))
    except Exception as _e3:
        # 2026-12-06 compat C3：闸自己算不出来 ≠ 不用判。异常按「拒绝」回，不静默放行
        # （同族 elevation_gap 就是 fail-closed：读不到目标 token 记 blocked=None + need_user）。
        d = {"ok": False, "need_user": True, "reason": "gate_unavailable",
             "why": "提权闸算不出来（%s）：判不了目标进程完整性，已按拒绝处理、不动鼠标"
                    % str(_e3)[:120],
             "hwnd": int(hwnd or 0), "via": via}
    if not d:
        return None
    d["via"] = via
    if log:
        _ledger("refused", reason=d.get("reason") or "elevated_target", via=via, pid=int(d.get("pid") or 0),
                hwnd=int(d.get("hwnd") or 0),
                target_level=(d.get("target") or {}).get("level"),
                self_level=(d.get("self_proc") or {}).get("level"))
    return d


def gate_before_motor(via="click", want_win=None, x=None, y=None, log=True, hwnd=None,
                      fg_fallback=True):
    """动作前唯一的提权闸（C2）：先弄清「谁会被点」，再交给 elevation_gate_hwnd。

    `fg_fallback=False`（fix-5/C3）：调用方已经按输入类别算过目标，解析不到就**别退到前台**——
    run_motor 的鼠标支就是这样：落点空处时退回前台会把「往空桌面移光标」误判成前台里那个
    提权窗口。默认 True 保留给 act/text/see 这些本来就以「当前焦点窗口」为目标的调用点。

    解析顺序：want_win（显式目标窗口）→ 落点处窗口 → 当前前台。返回拒绝回执或 None。
    为什么还要看「落点处窗口」：act/text 的坐标来自找那一步，窗口标题可能没给对，
    但真正吃 SendInput 的是鼠标下那个窗口——只按标题判会漏。

    2026-12-06 fix-2：C2 的三处绕过（act / text --click / see 点）原来这一步都没有，
    于是管理员窗口上的点击会被 UIPI 静默吞掉、回执照样 ok:true。
    """
    h = 0
    try:
        h = int(hwnd or 0)   # fix-3：调用方已经把目标算出来了（run_motor 反查落点），别再解析一遍
    except Exception:
        h = 0
    _w = ("" if h else str(want_win if want_win is not None else (arg("--window", "") or ""))).strip()
    if _w.lower() in ("@fg", "fg"):
        _w = ""
    if _w:
        try:
            h = int(_hwnd_for_title(_w) or 0)
        except Exception:
            h = 0
    if not h and x is not None and y is not None:
        try:
            h = int(window_at(int(x), int(y))[0] or 0)
        except Exception:
            h = 0
    if not h and fg_fallback:
        try:
            h = int(_fg_hwnd() or 0)
        except Exception:
            h = 0
    return elevation_gate_hwnd(h, via=via, log=log) if h else None


# ── 2026-12-13（债 act-dong-py-second-gate-stack）：动.py 的四道闸，唯一实现搬到这里 ────────
# 背景：动.py 头注释自称「脊髓的唯一执行层，四道闸都在这里，任何调用方绕不过」，并在自己
# 文件里又实现了一遍 gate_check()/elevation_check()。它和本文件的 gate_before_motor 判决
# 顺序不同（动.py：规则→锁→perm→让位→提权；本文件：置前/让位/落点归属/弹窗覆盖/桌面→提权），
# 判据集合也不同，于是「同一件事两个执行层各判一套」。现在：
#   动.py 只做 CLI 解析 + 派发 + 拿锁；判决一律走下面的 pre_motor_gate()。
# rc 号是动.py 的历史契约（弧.py / 点到位 / 验收清单 按号判），号不改，只改「谁判」。
MOTOR_LOCK = os.path.join(HERE, "脊髓锁.json")
MOTOR_LOCK_TTL = 15.0      # 与写入方（动.py lock_take / 动作_本地._lock_take）同一份口径


def motor_lock_busy(pid=None, ttl=MOTOR_LOCK_TTL):
    """脊髓锁：15 秒内**别的进程**在驱动 → 返回 {"pid": 原值, "ago": 秒}；否则 None。

    文件格式与写入方一致：{"pid": int, "at": epoch}。读不出来按「不忙」处理——与动.py
    历史行为一致（那时也是 except: pass）：锁文件坏掉不该把整条动作链堵死。
    """
    try:
        if not os.path.exists(MOTOR_LOCK):
            return None
        j = json.load(open(MOTOR_LOCK, encoding="utf-8"))
        _me = int(pid) if pid is not None else os.getpid()
        _ago = time.time() - float(j.get("at", 0) or 0)
        if j.get("pid") != _me and _ago < float(ttl):
            return {"pid": j.get("pid"), "ago": _ago}
    except Exception:
        return None
    return None


def _motor_target_hwnd(kind, x=None, y=None, hwnd=None, x2=None, y2=None):
    """这份输入会落到谁身上：显式 hwnd → 落点 → 焦点窗口；判不了返回 0（调用方 fail-closed）。

    定位口径与动.py 2026-12-06 fix-4/5 逐条一致：move/click 看落点，drag 看起点或终点，
    key/type/scroll 发给焦点窗口（scroll 没有坐标，也走焦点）。「比权限」仍只有一份实现
    （坐标.elevation_gate_hwnd，见 gate_before_motor）——这里只回答「哪个窗口」。
    """
    kd = str(kind or "")
    try:
        h = int(hwnd or 0)
    except Exception:
        h = 0
    if h:
        return h
    try:
        if kd in ("move", "click"):
            # 坐标缺一个就让它抛（= 判不了），不退回前台：退回前台会把「往空处移光标」误判成前台窗口
            return int(_XY._hwnd_at_point(int(x), int(y)) or 0)
        if kd == "drag":
            h = int(_XY._hwnd_at_point(int(x), int(y)) or 0)
            if not h:
                h = int(_XY._hwnd_at_point(int(x2), int(y2)) or 0)
            return int(h or 0)
        return int(_fg_hwnd() or 0)
    except Exception:
        return 0


def pre_motor_gate(kind, x=None, y=None, hwnd=None, x2=None, y2=None):
    """动.py 那条 CLI 的唯一判决：规则 → 脊髓锁 → 允许操作/让位 → 提权。返回 (rc, body)。

    body：rc=0 时为 None；否则是**要原样打印**的回执 dict（键序与动.py 历史输出一致，
    调用方按 gate / need_user / why 读它，不许再包一层字符串）。
    rc 语义（动.py 的历史契约，不改）：0 放行 / 5 规则闸 / 6 脊髓锁 /
    3 让位闸（含「允许操作已关闭」）/ 2 提权闸。
    """
    kd = str(kind or "")
    # 1) 规则闸：查规则.py 是唯一判据（这里不重写规则）。动.py 的历史映射要保住：
    #    key/type 问「type」，其余（move/click/drag/scroll）都问「click」——改了 rc 就变。
    _act = "type" if kd in ("key", "type") else "click"
    try:
        _r = check_rules(_act)
        if _r.get("blocked"):
            return 5, {"ok": False, "gate": 5,
                       "why": "规则拦截：" + json.dumps(_r, ensure_ascii=False)[:160]}
    except Exception:
        pass          # 与动.py 一致：查规则.py 自己坏了（rc≠1 / 超时）不算拦截
    # 2) 脊髓锁
    _b = motor_lock_busy()
    if _b:
        return 6, {"ok": False, "gate": 6,
                   "why": "另一个进程正在驱动（pid=%s，%.0f 秒前）"
                          % (_b.get("pid"), _b.get("ago") or 0.0)}
    # 3) 允许操作 + 让位闸：判据只有 闸门.py（perm_allows / check），这里不写第二个阈值
    try:
        import 闸门 as _gm
    except Exception as _ge:
        return 3, {"ok": False, "gate": 3,
                   "why": "让位闸：闸门.py 不可用（fail-closed）：%s" % str(_ge)[:80]}
    try:
        if not _gm.perm_allows():
            return 3, {"ok": False, "gate": 3, "why": "允许操作已关闭"}
    except Exception:
        pass
    _ok, _why = _yield_gate()
    if not _ok:
        return 3, {"ok": False, "gate": 3, "why": "让位闸：" + (_why or "")}
    # 4) 提权闸：先把「谁吃这份输入」定死（判不了就拒、一个字节都不发），再交给唯一闸门。
    #    下面这行**写在函数体顶层、不在任何分支/try 里**：测试_闸门结构 的 AST 断言要靠
    #    调用形状枚举「所有闸都在哪儿判」，塞进 if 就会被判成第二条闸（BRANCH_GATE_ALLOWED）。
    if _XY is None:
        return 2, {"ok": False, "gate": "elevation",
                   "why": "提权闸不可用（坐标.py 导入失败）——判不了就不动"}
    _h = _motor_target_hwnd(kd, x=x, y=y, hwnd=hwnd, x2=x2, y2=y2)
    if not _h:
        # 2026-12-06 fix-5（m9）：同一句「判不了完整性」，scroll 曾经在这里放行过。现在统一
        # fail-closed：定位不到目标就一个字节都不发，回执写清 reason（要滚就显式给 --hwnd）。
        return 2, {"ok": False, "need_user": True, "reason": "no_target_window",
                   "why": "定位不到目标窗口（没有 --hwnd、也没有落点/前台窗口），"
                          "判不了完整性；未派发",
                   "gate": "elevation", "gate_target": "none"}
    _d = gate_before_motor(via=(kd or "click"), x=x, y=y, hwnd=_h, fg_fallback=False, log=False)
    if _d:
        return 2, {"ok": False, "need_user": True, "reason": _d.get("reason"),
                   "why": _d.get("why"), "hwnd": int(_h), "pid": _d.get("pid"),
                   "gate": "elevation", "gate_target": "hwnd:%d" % int(_h)}
    return 0, None


def msg_cmd():
    """2026-11-27：给窗口直接发消息（PostMessage/SendMessage），不移动鼠标、不抢前台。

    为什么：同花顺交易端是 MFC 自绘，UIA 只有 Pane、没有 Value/Invoke，坐标点还容易被
    桌宠或弹层吞掉。这类控件用 BM_CLICK / WM_KEYDOWN 比坐标点稳。
    边界：只对 消息动作白名单.json 里的 exe 生效；必须显式给 --hwnd（不按标题猜，避免发错窗口）；
         每次调用（含拒绝、含 dry）都写 动作账本.jsonl。
    """
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.SendMessageW.restype = ctypes.c_ssize_t
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW.restype = wintypes.BOOL
    t0 = time.time()
    dry = has("--dry")
    # 只读：列出子窗口，让人挑 hwnd（不点、不发、不写账本）
    if has("--list"):
        _w = arg("--window", "") or ""
        _h = 0
        # review-5 C2 同类：--list 也要认 @fg。@fg 直接取前台句柄（不靠标题回匹配——
        # 前台窗口没有标题时 fg_title() 会是空串，回退成标题匹配就必然找不到）。
        if _w.lower() in ("@fg", "fg"):
            _h = _fg_hwnd()
            _w = fg_title() or _w
        if not _h and _w:
            _h = _hwnd_for_title(_w)
        if not _h:
            # review-5 C1：没有 --window 时不再直接拒——`msg --list` 的本来用途就是「先看看有谁」。
            # 这里改成列白名单 exe（消息动作白名单.json / SPINE_MSG_ALLOW）的顶层窗口，挑 hwnd 再往下看子窗口。
            _wl = _msg_whitelist()
            _items = []
            # 2026-12-13（core-window-enum-clones）：候选窗口表走 窗口表（只要可见），
            # exe 白名单仍是本函数的判据。
            import 窗口表
            for _w in 窗口表.安全列举(过滤="可见", 排序="z"):
                _ch = int(_w["hwnd"])
                try:
                    _exe, _p = _win_exe(_ch)
                    if str(_exe or "").lower() in _wl:
                        _inf = _win_basic(_ch)
                        _inf["exe"] = _exe
                        _items.append(_inf)
                except Exception:
                    pass
            return 0, json.dumps({"ok": True, "windows": _items[:60], "n": len(_items),
                                  "whitelist": _wl,
                                  "hint": "挑一个 hwnd → msg --hwnd <N> --list 看它的子窗口"},
                                 ensure_ascii=False)
        items = []
        CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def _cb(ch, lp):
            try:
                inf = _win_basic(ch)
                if u.IsWindowVisible(ch):
                    items.append(inf)
            except Exception:
                pass
            return True
        u.EnumChildWindows(wintypes.HWND(_h), CB(_cb), 0)
        return 0, json.dumps({"ok": True, "window": _w, "hwnd": int(_h), "children": items[:120],
                              "n": len(items)}, ensure_ascii=False)
    hwnd = str(arg("--hwnd", "") or "").strip()
    if not hwnd.isdigit():
        return 2, json.dumps({"ok": False, "why": "msg 必须显式给 --hwnd <数字>（先用 msg --window X --list 找按钮句柄）"}, ensure_ascii=False)
    h = int(hwnd)
    if not u.IsWindow(wintypes.HWND(h)):
        return 2, json.dumps({"ok": False, "why": "句柄无效或窗口已关闭：%s" % hwnd}, ensure_ascii=False)
    act = str(arg("--act", "click") or "click").strip().lower()
    exe, pid = _win_exe(h)
    base = {"act": act, "hwnd": h, "exe": exe, "pid": pid, "dry": dry}
    wl = _msg_whitelist()
    if exe.lower() not in wl:
        _ledger("msg_refused", reason="not_whitelisted", exe=exe, hwnd=h, act=act)
        return 2, json.dumps(dict(base, ok=False,
                              why="进程 %s 不在 消息动作白名单.json 里（当前：%s）；确认要发就把它加进去" % (exe or "?", ",".join(wl) or "空")),
                             ensure_ascii=False)
    info = _win_basic(h)
    base.update({"class": info["class"], "title": info["title"], "rect": info["rect"]})
    # 2026-12-14 债 core-msg-own-guard：msg 不动鼠标，但 act=click/key/text 照样能让目标窗口
    # **真做事**（BM_CLICK 在同花顺里就是下单）。以前这条路只判归属锁、不判「她是不是正在用键鼠」，
    # 于是「我在用电脑时它替我按了」这一整类事故没有闸。
    # 判据与 guard_common 同一份：_yield_gate() → 闸门.check()，阈值不在这里重写。
    # 三个显式口子：--dry 不判（只读）、--allow-now 放行本次、SPINE_MSG_YIELD=0 关掉整条（后台批处理）。
    if not dry and not has("--allow-now"):
        if str(os.environ.get("SPINE_MSG_YIELD", "1")).strip().lower() not in ("0", "off", "false", "no"):
            _gok_m, _gwhy_m = _yield_gate()
            if not _gok_m:
                _ledger("msg_refused", reason="gate_blocked", hwnd=h, exe=exe, act=act)
                return _锁.RC_GATE_BLOCKED, json.dumps(dict(
                    base, ok=False, need_user=True, gate_step="yield", gate_target="yield",
                    reason="gate_blocked", why=_gwhy_m,
                    gate_source=_GATE_SRC.get("source")), ensure_ascii=False)
    # 2026-12-06：提权前置——PostMessage 对更高完整性进程同样被 UIPI 丢掉（回执会显示 posted 成功）。
    # 判定不落账，拒绝才落一条 refused（与 click 路径同一 kind/reason，便于按 reason 统计）。
    _egm = elevation_gate(int(pid or 0), via="msg", log=True, hwnd=h)
    if _egm:
        _egm.pop("hwnd", None)
        return 2, json.dumps(dict(base, **_egm), ensure_ascii=False)
    # 归属：发消息不抢焦点，但可能触发真动作（下单按钮），所以照样排在别人的锁后面
    # 2026-12-13：改成一次原子 claim（判 + 写在同一把跨进程锁里）；--dry 只读不写。
    # 改前这里是「读裸 dict → 判 → 整表覆盖写」，异常静默 pass，并发时会把别人的归属抹掉。
    _me = _owner_name()
    if dry or not _me:
        _oe = _owner_load().get(str(h))
        if _owner_live(_oe) and not (_me and str(_oe.get("owner")) == _me):
            _ledger("msg_refused", reason="owner_busy", hwnd=h, owner=str(_oe.get("owner")))
            _mr = max(0, int(float(_oe.get("ttl") or OWNER_TTL) - (time.time() - float(_oe.get("at") or 0))))
            # 2026-12-13：与 _owner_guard 同一构造（同一扇窗、同一个人占着 → 六字段一致），
            # 退出码从 7 改 6：7 留给提权闸（动作.ps1 exit 7），否则读的人分不出「等它放手」和「她没授权」。
            return _锁.RC_LOCK_BLOCKED, json.dumps(dict(base, **_锁.锁被占(
                _锁坐("msg"), 准谁=str(_oe.get("owner")), 等多久可再试=_mr * 1000,
                被占的东西="窗口 hwnd=%s" % h,
                code="owner_busy", owner=str(_oe.get("owner")),
                hint="消息动作也要排队：等它 /release 或用 POST /task")), ensure_ascii=False)
    else:
        _ok, _oinfo = _owner_claim(_me, h, task="", ttl=OWNER_TTL)
        if not _ok:
            if _oinfo.get("code") == "owner_busy":
                _ledger("msg_refused", reason="owner_busy", hwnd=h, owner=str(_oinfo.get("owner")))
                _mr2 = max(0, int(float(_oinfo.get("ttl") or OWNER_TTL)
                                  - (time.time() - float(_oinfo.get("at") or 0))))
                return _锁.RC_LOCK_BLOCKED, json.dumps(dict(base, **_锁.锁被占(
                    _锁坐("msg"), 准谁=str(_oinfo.get("owner")), 等多久可再试=_mr2 * 1000,
                    被占的东西="窗口 hwnd=%s" % h,
                    code="owner_busy", owner=str(_oinfo.get("owner")),
                    hint="消息动作也要排队：等它 /release 或用 POST /task")), ensure_ascii=False)
            # 表不可用（坏表/写不进/拿不到锁）：不再当成功继续发消息，明确拒绝并落日志
            _owner_log("OWNER-MSG-CLAIM-FAIL hwnd=%s code=%s why=%s"
                       % (h, _oinfo.get("code"), _oinfo.get("why")))
            _ledger("msg_refused", reason="owner_store", hwnd=h, code=str(_oinfo.get("code")))
            return 7, json.dumps(dict(base, ok=False, code=str(_oinfo.get("code") or "owner_store_error"),
                                      why="归属表不可用，消息动作不冒险：" + str(_oinfo.get("why"))),
                                 ensure_ascii=False)
    if act == "click":
        if dry:
            _ledger("msg_dry", act="click", hwnd=h, exe=exe)
            return 0, json.dumps(dict(base, ok=True, would_post="BM_CLICK"), ensure_ascii=False)
        ok = bool(u.PostMessageW(wintypes.HWND(h), 0x00F5, 0, 0))
        _ledger("msg_click", hwnd=h, exe=exe, ok=ok, class_=info["class"], title=info["title"])
        return (0 if ok else 9), json.dumps(dict(base, ok=ok, posted="BM_CLICK",
                                                note="BM_CLICK 只代表消息投递成功，不代表按钮真响应；要确认请回读界面"),
                                               ensure_ascii=False)
    if act == "key":
        keys = [x for x in re.split(r"[,\s]+", str(arg("--keys", "") or "")) if x]
        if not keys:
            return 2, json.dumps(dict(base, ok=False, why="key 缺 --keys（例：--keys F1 或 --keys F1,F2）"), ensure_ascii=False)
        vks, bad = [], []
        for k in keys:
            v, err = _vk_of(k)
            (vks.append((k, v)) if v else bad.append(err))
        if bad:
            return 2, json.dumps(dict(base, ok=False, why="; ".join(bad)), ensure_ascii=False)
        if dry:
            _ledger("msg_dry", act="key", hwnd=h, exe=exe, keys=[k for k, _ in vks])
            return 0, json.dumps(dict(base, ok=True, would_send=[k for k, _ in vks]), ensure_ascii=False)
        sent = []
        for name, vk in vks:
            sc = u.MapVirtualKeyW(vk, 0)
            down = 1 | (int(sc) << 16)
            up = down | (1 << 30) | (1 << 31)
            u.PostMessageW(wintypes.HWND(h), 0x0100, vk, down)
            u.PostMessageW(wintypes.HWND(h), 0x0101, vk, up)
            sent.append(name)
            time.sleep(0.05)
        _ledger("msg_key", hwnd=h, exe=exe, keys=sent, title=info["title"])
        return 0, json.dumps(dict(base, ok=True, sent=sent,
                                  note="只投递了 WM_KEYDOWN/UP；控件不响应就先 SetFocus 或改用 key 动词"),
                                 ensure_ascii=False)
    if act == "text":
        txt = str(arg("--text", "") or "")
        if not txt:
            return 2, json.dumps(dict(base, ok=False, why="text 缺 --text"), ensure_ascii=False)
        if dry:
            _ledger("msg_dry", act="text", hwnd=h, exe=exe, chars=len(txt))
            return 0, json.dumps(dict(base, ok=True, would_settext_chars=len(txt)), ensure_ascii=False)
        # 指针必须指向活着的缓冲区：直接 cast(c_wchar_p(txt)) 会在调用前被回收，控件收到乱码
        _src = ctypes.create_unicode_buffer(txt)
        ptr = ctypes.cast(_src, ctypes.c_void_p).value
        r = u.SendMessageW(wintypes.HWND(h), 0x000C, 0, ptr)
        time.sleep(0.1)
        # 跨进程 GetWindowTextW 只回缓存的标题（对 .NET/MFC 自绘控件是空的），要真读内容得发 WM_GETTEXT
        _buf = ctypes.create_unicode_buffer(2048)
        u.SendMessageW(wintypes.HWND(h), 0x000D, 2048, ctypes.cast(_buf, ctypes.c_void_p).value)
        back = _buf.value
        _ledger("msg_text", hwnd=h, exe=exe, chars=len(txt), readback_ok=(back == txt))
        return 0, json.dumps(dict(base, ok=True, settext_ret=int(r), readback=back, readback_ok=(back == txt),
                                  note="WM_SETTEXT 对 MFC/自绘输入框经常不生效；readback_ok=false 就说明这个控件吃不到"),
                                 ensure_ascii=False)
    return 2, json.dumps(dict(base, ok=False, why="--act 只认 click / key / text"), ensure_ascii=False)

def ledger_cmd():
    """外部调用方跑完原始输入后必须来记一行：python 脊髓统.py ledger --kind bypass --note "..."。
    脊椎自己不拦别人发 SendInput（技术上拦不住），但账本让事后能追。
    """
    n = str(arg("--note", "") or "").strip()
    if not n:
        return 2, json.dumps({"ok": False, "why": "ledger 缺 --note（写清是谁、动了哪个窗口、为什么绕）"}, ensure_ascii=False)
    k = str(arg("--kind", "bypass") or "bypass")
    _ledger(k, note=n[:500], extra=str(arg("--extra", "") or "")[:200])
    return 0, json.dumps({"ok": True, "kind": k, "ledger": MSG_LEDGER}, ensure_ascii=False)


def _ops_parse(spec):
    """批量动作的输入：直接给 JSON，或给文件路径；两种形状都收——[{do:..},..] 或 {ops:[...]}"""
    s = str(spec or "").strip()
    if not s:
        return None, "缺 --ops <JSON> 或 --ops-file <路径>"
    if s.lower().endswith(".json") and os.path.exists(s):
        try:
            s = open(s, encoding="utf-8").read()
        except Exception as e:
            return None, "读不了 ops 文件：%s" % str(e)[:120]
    try:
        d = json.loads(s)
    except Exception as e:
        return None, "ops 不是合法 JSON：%s" % str(e)[:120]
    if isinstance(d, dict):
        d = d.get("ops")
    if not isinstance(d, list) or not d:
        return None, "ops 需要一个非空数组，每项形如 {\"do\":\"click\",\"window\":\"计算器\",\"name\":\"7\"}"
    return d, ""


def _run_op_isolated(verb, argv, timeout_ms):
    """单步带超时执行：起子进程跑这一步，到点直接杀。

    为什么不用进程内 main() + 线程：反射服务 8811 是常驻进程，强杀线程会留下半截状态，
    下一次请求可能踩到；子进程被杀只影响这一条回执。
    """
    try:
        p = _run_argv([PY, os.path.join(HERE, "脊髓统.py")] + list(argv[1:]),
                      timeout=max(0.05, float(timeout_ms) / 1000.0), raise_timeout=True)
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip(), False
    except subprocess.TimeoutExpired:
        d = {"ok": False, "reason": "timeout", "timeout_ms": timeout_ms,
             "why": "步骤 %s 超过 %dms 上限，已终止" % (verb, timeout_ms)}
        return 124, json.dumps(d, ensure_ascii=False), True


def _fg_state():
    """前台窗口的实测状态（不来自脊髓自己的判断）：句柄 + 标题。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        h = int(u.GetForegroundWindow())
        n = int(u.GetWindowTextLengthW(h))
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, buf, n + 1)
        return {"hwnd": h, "title": (buf.value or "")[:60]}
    except Exception:
        return {"hwnd": 0, "title": ""}


def ops_cmd(spec=None):
    """25.24：一次进程跑一串动作。原来每一步都要起一次 python（约 250ms 固定开销），
    连着点五下就把 1.2 秒花在启动上；现在把整串交给一个进程，逐步回执。
    每步仍然各走自己的 STOP / 归属 / 让位闸 / 落点校验——批量不是绕过，只是省启动。
    输入：--ops '[{"do":"click","window":"计算器","name":"7"},{"do":"key","keys":"ENTER"}]'
          --ops-file D:\\...\\ops.json  （文件优先，路径以 .json 结尾且存在才读）
    stop_on_fail 默认 true；某步 rc!=0 就停，结果里 remaining 会写还剩几步没跑。
    25.36：某步可带 "timeout_ms": <毫秒>——给了就在子进程里跑，到点杀掉并回
    rc=124 / timed_out=true（不把常驻服务拖住）；不给仍按老路进程内跑。"""
    import io
    global _T
    # 事件流（ad584ae7）：与 plan 同理——ops 是编排，每一步真有副作用的动作都会各自重入
    # 脊髓统.py 并写下自己的 start/end（见 _run_op_isolated / 进程内分支的 trace_begin），
    # 外层若也写就成了「一条动作记两遍」。所以外层只留 path（子步骤的 --trace-parent）不写事件。
    # 2026-12-13（issue core-plan-path-events-never-emitted）：关事件改由调用方
    # `with _no_events():` 圈住（_main_impl 的 ops 分支 / selfcheck 的两处 ops_cmd），
    # 不再在这里 set——set 完一 return 就漏给同进程的下一条动词。
    _outer_T = _T          # 外层那条 ops 的 trace 先收起来，逐步各记一条，最后再还给外层
    spec = spec or arg("--ops", "") or arg("--ops-file", "")
    ops, err = _ops_parse(spec)
    if err:
        return 2, json.dumps({"ok": False, "why": err}, ensure_ascii=False)
    steps = []
    t_all = time.time()
    ok_n = 0
    stopped_by = None
    for i, op in enumerate(ops):
        if os.path.exists(os.path.join(HERE, "STOP")):
            stopped_by = "STOP"
            break
        if not isinstance(op, dict):
            steps.append({"i": i, "ok": False, "rc": 2, "why": "第 %d 项不是对象" % i})
            break
        verb = str(op.get("do") or op.get("verb") or "").strip()
        _fg0 = _fg_state()
        if not verb or verb == "ops":
            steps.append({"i": i, "do": verb, "ok": False, "rc": 2, "why": "缺 do，或不能在 ops 里再套 ops"})
            break
        argv = ["脊髓统.py", verb]
        for k, v in op.items():
            if k in ("do", "verb", "stop_on_fail", "note", "timeout_ms", "skip_in_service"):
                continue
            if v is True:
                argv.append("--" + k)
            elif v is None or v is False:
                continue
            else:
                argv += ["--" + k, str(v)]
        # 2026-11-28.43：服务里跑 ops/selfcheck 时，子步骤会回调 8811（/status 等），单 worker 会自锁；
        # 标了 skip_in_service 的步骤在服务内直接跳过并如实记账。
        if op.get("skip_in_service") and os.environ.get("SPINE_IN_SERVICE") == "1":
            steps.append({"i": i, "do": verb, "ok": True, "skipped": True,
                          "why": "服务内跳过：这一步会回调 8811，单 worker 会自锁；要验请走 CLI"})
            continue
        try:
            timeout_ms = int(op.get("timeout_ms") or 0)
        except (TypeError, ValueError):
            timeout_ms = 0
        t0 = time.time()
        timed_out = False
        if timeout_ms > 0:
            # 25.36：该步给了超时预算——用子进程跑，到点杀，不把常驻服务/主进程拖住。
            # 子进程自己会记 trace，这里不再包 trace_begin，免得一层 ops 记两条。
            rc, blob, timed_out = _run_op_isolated(verb, argv, timeout_ms)
            buf = None
        else:
            old_argv, old_out = sys.argv[:], sys.stdout
            buf = io.StringIO()
            _T = None
            try:
                trace_begin(verb)
            except Exception:
                pass
            try:
                sys.argv = argv
                sys.stdout = buf
                try:
                    rc, blob = main()
                except SystemExit as e:
                    rc, blob = (int(e.code) if isinstance(e.code, int) else 1), ""
                except Exception as e:
                    rc, blob = 1, json.dumps({"ok": False, "why": "未捕获异常：%s" % str(e)[:300]}, ensure_ascii=False)
            finally:
                sys.stdout = old_out
                sys.argv = old_argv
            try:
                trace_end(rc, blob)
            except Exception:
                pass
        # 2026-12-13（core-json-scrape-clones）：blob 与进程内 buf 拼起来一起扫（唯一实现）。
        # 以前是「逆序逐行 json.loads」，多行 pretty JSON 一行都解析不出来 → d=None → 退回 rc 判决。
        _r_b = _回执.解析(str(blob or "") + chr(10) + (buf.getvalue() if buf is not None else ""),
                        expect="last")
        d = _r_b["data"] if _r_b["ok"] else None
        _dok = bool(d.get("ok")) if (isinstance(d, dict) and "ok" in d) else (rc == 0)
        _stv = d.get("state") if isinstance(d, dict) else None
        if _stv not in RECEIPT_STATES:
            _stv = _receipt_state(d if isinstance(d, dict) else {"ok": _dok}, rc)
        st = {"i": i, "do": verb, "ok": _dok, "state": _stv,
              "rc": rc, "ms": int((time.time() - t0) * 1000), "result": d}
        # 每步一条不来自脊髓自己的证据：前台窗口是谁、这一步之后换没换。
        # click/type/key 这类写动作「换了前台」并不等于点对了，但「前台没变」常常意味着点空了。
        _fg1 = _fg_state()
        st["fg_before"] = _fg0.get("title")
        st["fg_after"] = _fg1.get("title")
        st["fg_changed"] = bool(_fg0.get("hwnd") != _fg1.get("hwnd"))
        if timeout_ms > 0:
            st["timeout_ms"] = timeout_ms
        if timed_out:
            st["timed_out"] = True
            # 2026-11-28.49：超时被掐不等于「找不到」——写清是哪一种，别让人猜。
            st["why"] = "超时：这一步 %dms 内没做完（不是找不到，是被预算掐了）" % timeout_ms
            if isinstance(d, dict):
                d.setdefault("why", st["why"])
                d.setdefault("reason", "timeout")
        if op.get("note"):
            st["note"] = str(op.get("note"))[:120]
        # 子进程里被超时杀掉时没有自己的回执，证据包在这里补；进程内那步通常已经写过。
        if _stv in ("refused", "no_effect") and isinstance(d, dict) and not d.get("evidence_dir"):
            _ev = _evidence_write(verb, d, _stv, rc)
            if _ev:
                d["evidence_dir"] = _ev
        steps.append(st)
        if rc == 0:
            ok_n += 1
        elif op.get("stop_on_fail", True):
            break
    _T = _outer_T
    left = len(ops) - len(steps)
    out = {"ok": (left == 0 and ok_n == len(steps) and not stopped_by),
           "n": len(steps), "ok_n": ok_n, "total_ms": int((time.time() - t_all) * 1000),
           "steps": steps, "remaining": left}
    _states = [x.get("state") for x in steps]
    out["state"] = ("ok" if out["ok"] else
                    ("refused" if (stopped_by or "refused" in _states) else "no_effect"))
    out["layer"] = "ops"
    out["contract"] = _receipt_api_version()
    out["judged"] = {"steps": len(steps),
                     "fg_changed": sum(1 for x in steps if x.get("fg_changed")),
                     "evidence": "每步带 fg_before/fg_after/fg_changed：前台窗口由系统给，不是脊髓自报"}
    # 2026-12-06 compat C2：任一步是被闸拒的，顶层也要带出 reason/need_user——
    # 写宏/回放宏的人只看顶层 JSON，不能让它看到一句 "failed" 就算完。
    for _st in steps:
        _r0 = _st.get("result") if isinstance(_st, dict) else None
        if isinstance(_r0, dict) and str(_r0.get("step") or "") == "gate":
            out["reason"] = _r0.get("reason") or "elevated_target"
            out["need_user"] = True
            break
    if stopped_by:
        out["stopped"] = True
        out["why"] = "STOP 文件出现，后续步骤没跑"
    return (0 if out["ok"] else 1), json.dumps(out, ensure_ascii=False)


# 2026-12-11 fix-core-1（B2）：_EVIDENCE_KEYS 搬到 _RECEIPT_KEEP 之后，从它派生（理由见那里）。
# 这里原来是一份独立的 32 项手抄名单，和折叠白名单各改各的。


def _step_proof(res):
    """从单步回执里挑「能拿去对质」的实测字段，而不是让人再跑一遍。"""
    if not isinstance(res, dict):
        return {}
    proof = {}
    for k in _EVIDENCE_KEYS:
        if k not in res:
            continue
        v = res[k]
        if k in ("candidates", "files") and isinstance(v, list):
            v = v[:3]
        if isinstance(v, (dict, list)):
            try:
                s = json.dumps(v, ensure_ascii=False)
                if len(s) > 500:
                    v = s[:500] + "…"
            except Exception:
                v = str(v)[:300]
        proof[k] = v
    return proof


# schema 读不到时的兜底标记：不再是某个真版本号，免得缺文件时假装「/1 已校验」。
RECEIPT_CONTRACT = "spine-receipt/unknown"
# 2026-12-02（t6 审 H3）：repeat_blocked / sent_unverified / partial / send_failed 也在白名单里。
# 改前只有三个态，4906 那行会把新状态静默改写成 no_effect 且不留原值——t5 P4「防抖被写成
# no_effect」和 menu「键发过却读成 no_effect」都是这一条路。
# 2026-12-14（core-spine-py-state-vocab-drift）：词表收到 回执状态.py，值一个不改；
# 序列层（序列.py / 脊髓.py）用的是另一套三值，import 时各取各的常量。
from 回执状态 import VERB_STATES as RECEIPT_STATES
EVIDENCE_DIR = os.path.join(BASE, "训练", "ui-detect", "失败证据")
EVIDENCE_CAP = 500


def _receipt_cmd():
    # 2026-12-13（core-argv-side-parsers）：回执上标的动词名以前是这里**第二份**读法
    # （`sys.argv[1] else "status"`，`--help` 会被当成动词），现在跟主入口同一处。
    return _verb_of_argv() or "status"


# 2026-12-05：回执 schema 的版本唯一来源是 交接\脊髓-回执schema-v1.json。
# 2026-12-14（core-schema-reader-triplicate）：读法归 回执.load_schema（路径+mtime 缓存，一份实现）；
# 这里不再自己 open/缓存，只问一句、拿不到就退回 RECEIPT_CONTRACT（unknown），保证老路径不因缺文件而崩。


def _receipt_api_version():
    try:
        import 回执 as _R
        return str(_R.api_version() or RECEIPT_CONTRACT)
    except Exception:
        return RECEIPT_CONTRACT


def _receipt_schema_check(d):
    """SPINE_SCHEMA_CHECK=1 时才做全量校验；默认只注入字段、不拖慢热路径。
    校验失败不吞：把 schema_error + 字段名写进回执，回执照旧返回。

    2026-12-14（债 core-schema-switch-duplicated）：开关口径只认 回执.check_enabled()
    （ENV_CHECK + CHECK_ENABLED_VALUES），这里不再内联一份 ("1","true","yes","on")——
    两处口径一旦分叉就会出现「开关说开、校验没跑」。
    """
    try:
        import 回执 as _R
    except Exception:
        return
    try:
        if not _R.check_enabled():
            return
    except Exception:
        return
    try:
        _errs = _R.validate(d)
    except Exception as _e:
        _errs = [{"field": None, "error": "validator_error: %s" % str(_e)[:160]}]
    if _errs:
        d["schema_error"] = _errs[:20]
        d["schema_error_fields"] = [x.get("field") for x in _errs if x.get("field")][:20]


def _receipt_point(d):
    """回执里有没有落点？at/center/point/clicked，退回 --x/--y。"""
    for k in ("at", "center", "point", "clicked"):
        v = d.get(k)
        if isinstance(v, dict):
            v = [v.get("x"), v.get("y")]
        if isinstance(v, (list, tuple)) and len(v) >= 2:
            try:
                return int(v[0]), int(v[1])
            except (TypeError, ValueError):
                pass
    try:
        return int(arg("--x")), int(arg("--y"))
    except (TypeError, ValueError):
        return None


def _receipt_window(d):
    return str(d.get("window") or d.get("window_title") or arg("--window", "") or "")[:120]


def _receipt_hwnd(d):
    for k in ("window_hwnd", "hwnd", "fg_after"):
        try:
            v = int(d.get(k) or 0)
            if v:
                return v
        except (TypeError, ValueError):
            pass
    try:
        return int(_hwnd_for_title(_receipt_window(d)) or 0)
    except Exception:
        return 0


# 2026-12-14（债 core-refused-chinese-substring）：下面两组中文串是「动作没发出去」的**文案判据**——
# 动词侧（rclick:5134 / dbl:5235 等）把它们当内联字面量写进 why，这里再按子串认回来。这不是好契约
# （改一句中文就改了 state 归类），但动词还没统一给 `reason` 码，先把它**收到一处、写清代价**：
#   · 想改这些文案 → 必须同时改这里，否则 refused 会静默变成 no_effect（账本上「没做」和
#     「做了没效果」就分不开了）；
#   · 新动词请直接写 `reason`（进 _GUARD_REASONS 表或 window_not_found 那一类），别再靠文案。
_REFUSED_WHY_DETAIL = ("解析失败", "窗口没定位", "没有标题包含", "找不到窗口", "找不到目标窗口",
                       "请写更精确的名字",
                       # 2026-11-28：参数不合法也是「没发出去」，别记成 no_effect
                       "缺坐标或坐标非法", "方向非法")
_REFUSED_WHY_TAIL = ("已拒绝", "不抢前台", "挡住")


def _refused_basis(d):
    """(是否拒绝, 依据)。**结构化字段优先**，中文 why 只是兼容旧回执的兜底（deprecated）。

    2026-12-14 债 core-refused-chinese-substring：原来判据是「why 里含某几个中文串 / code 里含
    两个英文串」，等于**改一句中文文案就改了 state 契约**。现在顺序是：
      refused=True → stopped/blocked/guard_step → code=="owner_busy" → reason/code ∈ _REFUSED_REASONS
      → code 以 handle_ 开头 → （兜底，仅旧回执）why 子串，且回执里打 `refused_by` 留痕。
    动词侧还有一批只写中文 why 的老回执（rclick/dbl/click 内联字面量），兜底就是给它们的；
    新动词请直接写 `reason`（枚举见 _REFUSED_REASONS，含 _GUARD_REASONS 全部）。
    兜底可用 `SPINE_LEGACY_WHY_REFUSED=0` 关掉——关掉后仍未迁到 reason 的动词会落到 no_effect，
    那正是要暴露的名单。
    """
    if d.get("refused") is True:
        return True, "refused"
    for k in ("stopped", "blocked", "guard_step"):
        if d.get(k):
            return True, k
    code = str(d.get("code") or "")
    reason = str(d.get("reason") or "")
    if code == "owner_busy":
        return True, "code:owner_busy"
    for v in (reason, code):
        if v and v in _REFUSED_REASONS:
            return True, "reason:%s" % v
    if code.startswith("handle_"):
        return True, "code:handle_*"
    why = str(d.get("why") or d.get("error") or "")
    if os.environ.get("SPINE_LEGACY_WHY_REFUSED", "1").strip() != "0":
        # 窗口/名字根本没解析出来 = 拒绝，不是「做了没效果」。（文案表在 _REFUSED_WHY_DETAIL 上方）
        if any(k in why for k in _REFUSED_WHY_DETAIL):
            d["refused_by"] = "why_legacy_detail"
            return True, "why_legacy_detail"
        if any(k in why for k in _REFUSED_WHY_TAIL):
            d["refused_by"] = "why_legacy_tail"
            return True, "why_legacy_tail"
    return False, ""


def _receipt_refused(d):
    """守卫 / STOP / 规则 / 归属 / 定位失败——动作没发出去，才叫 refused。"""
    return _refused_basis(d)[0]


# 2026-11-28：守卫自己就把回执标成 no_effect（参数缺失、焦点不可编辑…），
# 但那些动作根本没发出去，按契约该是 refused。三态里 refuse 这一档之前几乎没被用上，
# 账本上「没做」和「做了没效果」分不开，模型训练也就没法正确排除。
_GUARD_REASONS = ("empty_text", "empty_keys", "focus_not_editable", "window_minimized",
                  "window_not_found", "not_on_window", "use_cdp", "no_display",
                  "bad_point", "bad_dir", "text_unreadable", "unknown_verb",
                  # 2026-12-10 fix-4（m4）：宏的危险词闸也是「闸拒」不是「跑了没效果」。
                  # 不进这张表，被拦回执就落到 state=no_effect（review-3 实测），读起来像宏本身没作用。
                  "danger_verb_in_macro")


# 2026-12-14 债 core-refused-chinese-substring：refused 的**结构化判据表**——reason/code 命中即拒。
# 前段是守卫自己就会写的那批（_GUARD_REASONS），后段是定位/落点/弹窗/归属类（老回执写在 code 里）。
# 新动词一律从这里取值，别再写中文 why 让下面两张文案表去猜。
_REFUSED_REASONS = frozenset(_GUARD_REASONS) | frozenset({
    "window_not_found", "rel_window_missing", "no_target_window", "no_covering_popup",
    "owner_busy", "bad_point", "bad_dir", "use_cdp", "no_display",
})


def _receipt_state(d, rc):
    """25.36：把老回执归一成 ok|no_effect|refused（加法字段，不改 ok/rc）。"""
    if str(d.get("reason") or "") in _GUARD_REASONS:
        return "refused"
    if _receipt_refused(d):
        return "refused"
    s = str(d.get("state") or "")
    if s in RECEIPT_STATES:
        return s
    if "ok" in d:
        return "ok" if d.get("ok") is True else "no_effect"
    # 老动词（如 status）回执里没有 ok：按退出码归一，避免把成功读成 no_effect。
    return "ok" if rc == 0 else "no_effect"


def _evidence_write(cmd, d, state, rc):
    """把一次失败钉成证据包：meta.json + 400x300 crop.png。
    SPINE_EVIDENCE=0 关；--no-snap 关；聚合回执（ops/selfcheck）不写，逐步已经写过。"""
    if os.environ.get("SPINE_EVIDENCE", "1").strip() == "0":
        return None
    if has("--no-snap") or d.get("steps"):
        return None
    if str(d.get("reason") or "") == "use_cdp":
        return None
    try:
        os.makedirs(EVIDENCE_DIR, exist_ok=True)
        today = time.strftime("%Y%m%d")
        used = sum(1 for n in os.listdir(EVIDENCE_DIR) if n.startswith(today + "-"))
        if used >= EVIDENCE_CAP:
            d["evidence_skipped"] = "daily_cap_%d" % EVIDENCE_CAP
            return None
        name = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S") + "-" + ("%03d" % int((time.time() % 1) * 1000)),
                          cmd)
        path = os.path.join(EVIDENCE_DIR, name)
        os.makedirs(path, exist_ok=False)
        pt = _receipt_point(d)
        hwnd = _receipt_hwnd(d)
        rect = None
        if hwnd:
            try:
                rect = _win_basic(hwnd).get("rect")
            except Exception:
                rect = None
        if not pt and rect:
            pt = (int(rect[0]) + int(rect[2]) // 2, int(rect[1]) + int(rect[3]) // 2)
        if not pt:
            # 2026-12-06 fix-2（m2）：主屏中心不是虚拟屏中心——副屏挂在左边/上边时它落在主屏里，
            # 于是「没有落点」的证据图画的是别人的屏幕。取虚拟屏中心，取不到再退主屏。
            try:
                _sb0 = _screen_bounds()
                if _sb0:
                    pt = ((int(_sb0[0]) + int(_sb0[2])) // 2, (int(_sb0[1]) + int(_sb0[3])) // 2)
                else:
                    import ctypes
                    u = ctypes.windll.user32
                    pt = (u.GetSystemMetrics(0) // 2, u.GetSystemMetrics(1) // 2)
            except Exception:
                pt = (0, 0)
        x, y = int(pt[0]), int(pt[1])
        # 2026-12-06 fix-2（C3）：不夹 0——「证据框必须是落点周围那块屏」，负坐标就保留负值；
        # 夹 0 会把 -500 的证据挪到 580px 外，回执看起来像「点了没反应」。
        box = _intersect_screen((x - 200, y - 150, x - 200 + 400, y - 150 + 300))
        crop = None
        try:
            from PIL import Image, ImageGrab
            im = ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")
            canvas = Image.new("RGB", (400, 300), (0, 0, 0))
            canvas.paste(im, (0, 0))
            canvas.save(os.path.join(path, "crop.png"))
            crop = "crop.png"
        except Exception as e:
            d["crop_error"] = str(e)[:120]
        meta = {"contract": _receipt_api_version(), "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "verb": cmd, "state": state, "rc": rc, "ok": d.get("ok"),
                "why": str(d.get("why") or d.get("error") or "")[:300],
                "guard_step": d.get("guard_step") or "", "at": [x, y], "box": list(box),
                "hwnd": hwnd, "window": _receipt_window(d),
                "args": sys.argv[1:8], "crop": crop}
        with open(os.path.join(path, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        # 2026-12-01（t2/队长）：以前回 relpath（相对 BASE），调用方从别的 cwd 拼就得到一个
        # 不存在的目录——"回执说留了证据，实际打不开"。这里给绝对路径，另留一份 rel 给老用法。
        _abs = os.path.abspath(path)
        # 2026-12-02（t6 审 M6）：这里原来是 if not os.path.isdir(_abs)，而 _abs 是同一路径
        # 刚 makedirs 出来的 → 恒真，dir_missing_after_write 永远不会触发，校验证明不了任何事。
        # 改成检查两个文件真的落了盘、且非空：这才对得上「回执说留了证据」这句话。
        _miss = [fn for fn in ("crop.png", "meta.json")
                 if not (os.path.isfile(os.path.join(_abs, fn))
                         and os.path.getsize(os.path.join(_abs, fn)) > 0)]
        if _miss:
            d["evidence_error"] = "evidence_incomplete_after_write:%s" % ",".join(_miss)
            return None
        d["evidence_dir_rel"] = os.path.relpath(_abs, BASE).replace("\\", "/")
        return _abs.replace("\\", "/")
    except Exception as e:
        d["evidence_error"] = str(e)[:120]
        return None


# ===== A5 回执收敛（2026-11-28 core）=====
_RECEIPT_BUDGET_BYTES = 1500
# 2026-12-05 fix-6（节点 4182 m2，复审 minor ②）：折叠文件原来写到 训练\ui-detect\回执折叠\
# ——那是她的训练产出目录，测试跑一轮就往里塞几百个进程产物（实测 3351 个）。现在写 temp\，
# 是临时产物，不进仓库也不进她的训练数据。
_RECEIPT_FOLD_DIR = os.path.join(BASE, "temp", "回执折叠")
# 2026-12-02（t14）：find 的总账（deadline_ms/起点），由 main() 在出口处盖到回执上。
_FIND_ACCT = {}
# 进程级起点：报告「整条命令跑了多久」用（含模块顶层执行，跟复验员手上秒表一个口径）。
# 2026-12-12（P18 fix-2 / 复审 C1-①）：赋值已提到文件顶部（`import time` 之后第一行），
# 这里只留说明——不要再往下搬，搬下去就是把模块顶层执行重新划进免检区。
# 2026-12-02（t21 ②）：折叠时永远留在摘要层的「结论字段」。
# 2026-12-11 fix-core-1（B2）：改成 _RECEIPT_KEEP 的派生（只补它没有的 20 个字段），
# 不再是与白名单平行的手抄名单——两份名单各改各的，就会一边留、一边折，谁也说不清。见下方定义。

# 2026-12-05：api_version 与 verb 是契约的身份字段，折叠后必须还看得见（verb 本来就在）。
# 2026-12-11 fix-core-1（B2）：**唯一一次赋值**，且是 frozenset——以前这张表在下面又被
# 再用 `set(原名) | {...}` 重写一遍，同一常量两个来源，静态读代码无法确认
# 最终集合。现在整张表在这里一次写全（宏/task 那一段紧接着往下写，不再另起赋值）。
_RECEIPT_KEEP = frozenset({"refused_by",  # 2026-12-14：refused 靠旧文案兜底才判出来的留痕（诊断字段）
                           "ok", "state", "contract", "layer", "verb", "api_version", "name", "query", "window",
                 "at", "ms", "actual_ms", "over_budget", "budget_ms",
                 "reason", "why", "next", "code", "error", "rc", "evidence_dir",
                 # 2026-12-11（节点 b2b2afe9）：参数闸的判据本身。闸拒时这几个字段被 1500B
                 # 折叠吃掉过（fold_error=unregistered_fields_dropped），回执只剩 why 一句人话，
                 # 复核不了「到底哪些参数被拒、这个动词到底收什么」。判据字段不许折。
                 "arg_gate", "unknown", "accepted", "universal", "spec_source",
                 # 2026-12-12（P18 fix-1 / 复审 m3）：「窗口存在过、在动作里消失」的判据本身。
                 # 这三个字段被折叠吃掉过，plan 于是把「动作可能做到了、只是效果判不了」读成
                 # no_effect（false）。判据字段不许折。
                 "window_alive_before", "window_alive_after", "window_gone",
                 # 2026-12-06 fix-5（C1）：闸拒绝的字段折叠后必须还在——step/need_user/gate_target
                 # 是「这条是不是闸拒的」的判据，被折掉就只能靠人猜 reason 的字面意思。
                 "step", "need_user", "gate_target", "gate_note", "action", "sent",
                 # 2026-12-12（节点 613c2fe1）：让位闸的判据来源不许被折叠吃掉——
                 # 回执要么说清「钩子在用」还是「退回 GetLastInputInfo」，要么如实空着。
                 "gate_source",
                 "target_hwnd", "moved",
                 "evidence_path", "n", "count", "ok_n", "failed_steps", "state_why",
                 # 2026-12-10 fix-4（m4）：被拦时 n=null，计划几步只能看 planned_n；
                 # 不在这张表里就会被 1500B 折叠吃掉，回执又变成「看不出这条宏几步」。
                 "planned_n", "steps_kind",
                 # 2026-11-28：状态差是「点没点中」的核心证据，折叠后必须还看得见
                 "effect", "window_changed", "window_diff", "state_fields",
                 # 视觉差异反射：变化在哪、离落点多远，折叠后也得留着，不然问「点偏没有」答不出来
                 "diff_center", "diff_distance", "diff_far_from_target", "effect_hint",
                 # 2026-12-01（t2）：near/far 分区是「点中没点中」的判据本身，折叠后必须留
                 "diff_near_target", "diff_far_kind", "diff_near_center", "diff_near_distance",
                 "diff_near_source", "diff_regions",
                 # 2026-12-01（t4）：跳过整窗是「省了钱」这件事本身，折叠掉就等于骗人说要整窗比
                 "changed", "pixel_changed", "window_diff_skipped", "settle_used_ms",
                 "settle_polls", "lite", "settle_ms",
                 "settle_confirmed", "settle_end_ms", "pixel_changed_source",
                 # 2026-12-02（t15）：像素归属的证据链（采样点数/每点归属/命中率）就是
                 # 「凭什么说这块像素是目标的」本身，折叠掉等于让人无法复核。
                 "pixel_owners", "window_screen_owners", "spot_owners", "pixel_area_trusted",
                 "pixel_knobs",
                 "spot_changed_raw", "spot_area_trusted", "effect_raw",
                 "window_changed_source", "window_changed_screen", "window_screen_trusted",
                  # 网页落地证据：点完这个点上是谁（elementFromPoint）
                  "hit_after", "hit_same",
                 "negative_n", "negative_ok_n", "failed_negative", "total_ms",
                 # 2026-11-30：find 的预算账要能看见——跳了哪层、花了多久、死线多少
                 "elapsed_ms", "deadline_ms", "skipped",
                 # 2026-11-30：坐标就是结论本身。折叠时把 rect/center/box 弄丢，调用方拿到
                 # ok:true 却没坐标（历史 trace 里「act 找到了但没给出坐标」两次）——必须留。
                 "rect", "center", "box", "tier", "source", "score", "candidates", "auto_picked",
                 # 2026-12-02（t10）：哪个键有独立证据、哪个只是发出去了，是本回执的核心区分，
                 # 折叠掉就等于把「一半说生效一半列着没验证的键」重新塞回来。
                 "keys_sent", "keys_confirmed", "keys_unverified", "keys_failed",
                 "effect_state", "strategy", "items", "items_grey", "item", "item_found",
                 "popup_seen", "menu_items_read", "want_item",
                 # 2026-12-02（t12 追补）：事前核对与事后验证是两件事，折叠掉就分不清
                 # 「没核对」和「核对了但没验」——正是今晚反复踩的坑。
                 "precheck", "verify",
                 # 2026-12-05：SPINE_SCHEMA_CHECK=1 的校验诊断必须在折叠后还看得见——
                 # 否则大回执（windows/ledger）折完仍是 state:ok，失败字段名一个字不留。
                 "schema_error", "schema_error_fields",
                 # 2026-12-05 fix-5（复审 C1）：验收关的判决是回执的结论本身。折叠把它连
                 # 名字一起丢掉，读回执的人只看到 ok:true 却看不到「凭什么是绿」。
                 "验收", "验收_拒因",
                 # 2026-12-02（t14）：超承诺这种事折叠掉就等于没说
                 "deadline_unit", "wall_ms", "proc_wall_ms", "over_deadline", "over_deadline_ratio",
                 # 2026-12-08（e4bdc0d8）：sense 的游标与截断标记是回执的结论本身——折叠掉
                 # cursor/since/truncated，调用方下次不知道该从哪接着读，还会把「窗口外丢了
                 # 事件」误读成「没有变化」。
                 # rows/events 是列表，**不进这个全局白名单**：整段塞进去会让折叠回执失控
                 # （实测 find 60 行 → 9168B，生产验收「折叠回执_判决不丢」当场红）。它们由
                 # 下面 _CAP_KEEP 按条数截断后再留，小回执看得见、大回执仍然 ≤ 预算。
                 "cursor", "since", "truncated", "oldest", "counts", "has_more",
                 "ring", "bad_lines", "service_error",
                 # 2026-12-11（review-3 m1，指挥者裁定 3）：dbl 的等待窗证据——实际等了多久、
                 # 预算是多少、钳位/默认值的说明。不在白名单里，>1500B 折叠时整组消失，
                 # 下次排障就看不到「当时是按什么预算判点空的」。
                 "waited_ms", "wait_effect_ms", "wait_effect_note",

# 折叠时按条数截断的列表字段：字段名 → 保留条数（其余写 <字段>_omitted 计数）
# 2026-12-11 fix-core-1（B2）：和 _RECEIPT_KEEP 的关系写清楚——这里的键**刻意都不在**白名单里：
# 白名单管「整份字段留不留」，这里管「列表留几条」。rows/events 整段进白名单会让折叠回执失控
# （实测 find 60 行 → 9168B），所以它们只走这张按条数截断的表，不进 _RECEIPT_KEEP。
# 唯一重合的是 candidates / danger_hits：既在白名单里（小列表整段留），又在这里限条数。
# 2026-12-10（72e71469）：macro --list / 宏回执的列表字段也按条数留——一条宏就一小行，
# 折成 0 条等于把「全部宏」这个结论折没了；steps/steps_brief 是「慢在哪、断在哪」的账本。
# 2026-12-11 fix-core-1（B2）：定义搬到 _RECEIPT_KEEP / _RECEIPT_CRITICAL 之后（这张表夹在
# 白名单字面量中间会让后者断成两截），语义不变。
# 2026-12-10（72e71469）：宏这一层的结论字段——「目录和索引一不一致」「哪一步慢/断在哪段」
# 就是这条回执的答案本身，折叠掉等于没答。
# 2026-12-11 fix-core-1（B2）：同一张表继续往下写，**不再二次赋值**。
    "op", "index", "synced", "n_all", "n_chain_files", "fields_note",
    # 2026-12-11（节点 208059c3）：_next_for 抛错时 next_error 是「为什么没建议」的唯一线索，
    # 折进 1500B 摘要层就查不出来了。
    "next_error",
    # 2026-12-11 fix-core-2（F3/F4）：gate_override 是「这次放行是 --allow-now 覆盖来的」唯一痕迹，
    # 折掉就等于没覆盖过；fold_error / fold_dropped 是「折叠丢了什么」的自我告警——被折掉的告警
    # 比没有告警更坏（读的人以为字段本来就少）。这三个必须活过 1500B 折叠。
    "gate_override", "fold_error", "fold_dropped",
    # 2026-12-14（core-os-capabilities-regressed）：参数闸回执里 usage/hint 就是「该怎么写」
    # 的答案本身——>[1500B 一折只剩 why + next，[_测试_能力表_20261208.py] [10] 要的「带用法提示」就没了。
    "hint", "usage", "accepted",
    "break_at", "slowest", "total_ms", "wall_ms", "ms_basis", "post_fail",
    "dry", "chain_file", "match", "human_required",
    # 2026-12-10 fix-1（复审 C3）：这些是「这条宏是什么 + 账目对不对」的结论本身。
    # 用中文名跑完默认折叠、回执里只有 full_hint，等于「记不住 id 才用中文名」的入口
    # 跑完看不到 id——折叠不许把答案折起来。
    "id", "title", "risk", "steps_fail", "soft_fail", "steps_ms_sum",
    "accounted_gap_ms", "wall_vs_total_pct", "child_ok", "gap_note",
    # 2026-12-10 fix-2（复审 C1）：「--set 到底进没进去」就是这条回执的答案本身。
    # 折叠把 params 折掉后，一条 rc=0 的回执看着和「没有参数这回事」一模一样。
    "params", "set_forwarded", "set_ignored", "dropped", "reason",
    "force_ignored", "dry_also_blocked", "touched", "danger_hits",
    # 2026-12-10（节点 18c1995f fix-1）：`task` 五个子命令的回执就是「断点读数」本身。
    # 判定 ②/④ 要的 done_n / next_step / parsed_n / bad_lines / warning 一旦被 1500B 折掉，
    # 读的人只看到 ok:true + full_hint——「跑到第几步、坏行几行、下一步是几号」全没了，
    # 于是只能去开文件自己数，正是任务模型要替人省掉的那一步。这几个字段必须留在摘要层。
    "task_id", "goal", "total", "done_n", "done", "next_step", "next_step_id",
    "task_state", "closed", "closed_info", "parsed_n", "recovered", "locked",
    "lock_owner", "warning",
    # 2026-12-12（P18 spec ③）：plan run 的「断在哪、几步跑了几步没跑」就是这条回执的
    # 答案本身。改前 failed_at/failure_class/ran 不在白名单里，>1500B 一折就只剩 ok:false
    # + why 一句——读的人分不清「第 3 步断言假」和「计划根本没开始跑」。
    # plan_states 是列表，走 _CAP_KEEP 按条数截断（见下表），不在这张整段白名单里。
    "failed_at", "failed_state", "failure_class", "stopped_at",
    "ran", "passed", "unknown_n", "skipped_n", "sum_ms",
    # 2026-12-12（P18 spec ①）：耗时三口径不进白名单的话，「<3.0s」这条判定必须开 --full
    # 才读得到；判定要在折叠后的回执上就能核，所以一起留在摘要层。
    # 2026-12-12（P18 fix-1 / 复审 C1、C2）：unaccounted_ms / read_ms / cmd_wall_ms 同理——
    # 判定 ① 的判据（sum<=elapsed 且 unaccounted<=120）与「命令墙钟<3.0s」都要能在折叠后的
    # 摘要回执上直接核，不许逼读的人加 --full 才看得见。
    "elapsed_ms", "wall_ms", "plan_ms", "unaccounted_ms", "read_ms",
    "elapsed_scope", "ms_scope", "cmd_wall_ms", "cmd_overhead_ms"})


# 2026-12-11 fix-core-1（B2）：结论字段 = 白名单 + 这 20 个（它们不在 _RECEIPT_KEEP 里，
# 折叠时由 _fold_receipt 从全量回执里再捞一次）。判据不变：折了就等于骗人的那些。
_RECEIPT_CRITICAL = _RECEIPT_KEEP | frozenset({
    "verdict", "trusted", "points", "note", "granularity_px",
    "windows", "wins", "items", "ambiguous",
    "trunc_pts", "trunc", "owners", "foreign_pts", "target_child_pts",
    "hit_rate", "scaled", "image_size", "rect_size", "size_note", "target_pid"})


# 2026-12-11 fix-core-1（B2）：_step_proof 的证据字段也从 _RECEIPT_KEEP 派生，不再另抄一份：
#   _EVIDENCE_FROM_KEEP：白名单里**故意只取这 16 个**（证据包要的是实测字段，不是全部结论字段）
#   _EVIDENCE_ONLY：16 个只在证据里看、不必进 1500B 折叠白名单的字段
# 两份合起来 = 原来那份 32 项，字段集合不变，_step_proof 的行为也就不变。
_EVIDENCE_FROM_KEEP = ("window", "hwnd", "rect", "center", "at", "box", "source", "tier", "score",
                       "reason", "why", "truncated", "n", "candidates", "changed", "pixel_changed")
_EVIDENCE_ONLY = ("point", "guard_step", "control_type", "control_from", "channel", "engine",
                  "resolved", "would_click", "degraded", "files", "image", "path", "fallback",
                  "type_clickable", "is_leaf", "ident")
_EVIDENCE_KEYS = tuple(_EVIDENCE_FROM_KEEP) + _EVIDENCE_ONLY


# 折叠时按条数截断的列表字段：字段名 → 保留条数（其余写 <字段>_omitted 计数）
_CAP_KEEP = {"rows": 8, "events": 20, "macros": 30, "steps": 20, "steps_brief": 20,
             "candidates": 12, "danger_hits": 8, "post": 6, "not_indexed": 10, "index_only": 10,
             # 2026-12-12（P18 spec ②③）：每步三态是「这条计划跑到哪、哪步没通过」的判据，
             # 折叠掉就只剩 ran/passed 两个数，读不出第几步变红。一条状态 5~7 字节，
             # 50 步上限约 350B，撑不爆 1500B 预算；更长的计划留前 50 + plan_states_omitted。
             "plan_states": 50}

_NEXT_HINTS = {
    "empty_text": "补 --text <内容>（不能为空）",
    "empty_keys": "补 --keys <键名>（如 {F5} 或 ^s）",
    "focus_not_editable": "先 --name <输入框> 定位到可编辑控件再打字",
    "window_minimized": "先恢复窗口（任务栏图标或 Alt+Tab）再重试",
    "window_not_found": "用 --window <更精确标题>，或先 status/see 看当前有哪些窗口",
    "not_on_window": "把目标窗口切前台，或补 --window 指定",
    "use_cdp": "网页壳改走 CDP 名字层：find --by web，别走像素",
    "no_display": "目标窗口可能最小化/已关，先恢复再试",
    "bad_point": "补有效 --x --y 或 --name，坐标需落在窗口内",
    "bad_dir": "--dir 只支持 up/down/left/right",
    "text_unreadable": "目标字回读不到，换更清晰的窗口或先切前台",
    "timeout": "目标没在预算内就位，加大 --budget-ms 或换窗口",
    "rel_window_missing": "补 --window <目标窗口标题>，相对定位要有基准窗口",
    "rel_window_dead": "基准窗口已关，重新打开后再定位",
    "foreground_not_target": "先 --window <目标窗口> 切前台再发动作",
    "idle_ge_4s": "刚有键鼠操作，等她停手满 4 秒再发",
}


# 2026-12-11（节点 208059c3）：next 是失败回执的契约字段，缺它等于回执说假话。
# 认不出该建议什么时也必须给一句能动手的话——空串不许再出现在失败回执里。
_NEXT_FALLBACK = ("先看回执的 why/error 字段，按提示补参数；仍不行跑 "
                  "selfcheck --window <标题> 取一次诊断")


def _next_for(d):
    """失败回执补 next：按 reason/code/why/error/hint 给一句「下一步能做什么」；认不出给兜底句。"""
    reason = str(d.get("reason") or "")
    code = str(d.get("code") or "")
    why = str(d.get("why") or "")
    error = str(d.get("error") or "")
    hint = str(d.get("hint") or "")
    blob = " ".join(x for x in (reason, code, why, error, hint) if x)
    if d.get("stopped") or d.get("blocked"):
        return "STOP 急停已触发，先确认原因并清 STOP 标记再重试"
    if d.get("guard_step"):
        return "守卫拦下，先看 guard_step 是哪一步、补齐参数/前置再重试"
    if code == "owner_busy":
        return "目标窗口正被别人操作，等她停手 4 秒再试"
    if reason in _NEXT_HINTS:
        return _NEXT_HINTS[reason]
    if reason.startswith("handle_"):
        return "句柄失效，用 find 重新定位，别复用旧 H1 句柄"
    if "window_not_found" in code or "rel_window" in code:
        return "用 --window <更精确标题>，或先 status/see 看当前窗口"
    for k, hint2 in (("解析失败", "名字没解析出来，换更精确 --name 或加 --by uia"),
                     ("窗口没定位", "用 --window <更精确标题> 定位窗口"),
                     ("找不到窗口", "先 status/see 看当前窗口，再给精确标题"),
                     ("请写更精确的名字", "换更精确 --name，或 --by uia 走 UIA 名字层"),
                     ("缺坐标或坐标非法", "补 --x --y 或 --name 定位"),
                     ("坐标越界", "给落在屏幕内的 --x --y，或 --name 按名字定位"),
                     ("方向非法", "--dir 只支持 up/down/left/right")):
        if k in blob:
            return hint2
    if hint:
        return hint
    return _NEXT_FALLBACK


def _attach_next(d):
    """失败回执补 next（只加不覆盖，恒不缺）。

    2026-12-11（节点 208059c3）：_fold_receipt 原来用三参调一参的 _next_for，TypeError 被
    `except Exception: _nx=""` 吞掉 → 除 refused 外所有失败回执的 next 都是空的。现在两条出口
    共用这里：异常折进 next_error（交到回执上，不再静默），同时给兜底 next 保住契约。
    """
    if not isinstance(d, dict) or d.get("next") or d.get("next_cmd"):
        return d
    try:
        _nx = _next_for(d)
    except Exception as _e:
        d["next_error"] = "%s: %s" % (type(_e).__name__, str(_e)[:120])
        _nx = _NEXT_FALLBACK
    # 不在这里再兜一层：契约由 _next_for 自己守（认不出就返回兜底句）。
    # 再补一次空转兜底，会让「_next_for 被改成返回空串」的变异测不出来。
    d["next"] = _nx
    return d


def _steps_info(v):
    """steps 的两种形状统一成 {"kind": "list"|"count"|"none", "n": 步数}。

    click 的 steps 是 int（鼠标分几步），selfcheck/macro 的是 list（每步回执）。
    2026-12-02（t23 ㈢）：原来折叠只在 list 时写 steps_omitted，click 那条路永远不报；
    读回执的人还得先猜这次是哪种。n = 省掉的步数，两种形状都算得出来。
    """
    if isinstance(v, list):
        return {"kind": "list", "n": len(v)}
    if isinstance(v, bool):
        return {"kind": "none", "n": 0}
    if isinstance(v, int):
        return {"kind": "count", "n": int(v)}
    return {"kind": "none", "n": 0}


def _验收折叠摘要(v):
    """2026-12-05 fix-5（复审 C1）：验收关的判决在 1500B 折叠里也要读得到。

    只压体积、不改判决：pass/gate_pass/级别/拒因/未验证/already_red 原样搬过去，
    每条 check 留「判据（前 36 字）+ 绿」；红/未验证的 why 留前 60 字（最多 4 条）。
    verdict 与 unverified_reason（review-3 m4）必须同层带出——只留 verdict 的话，
    折叠后「缺原值」与「只有身份缺」又变回一个词，读回执的人分不出来。
    折叠前后 级别 必须一字不差——这是「折叠不得改变判决」的落点。
    """
    if not isinstance(v, dict):
        return v
    out = {}
    for k in ("verb", "pass", "gate_pass", "级别", "verdict", "unverified_reason",
              "拒因", "未验证", "already_red",
              "判据文件时间", "checks_n"):
        if k in v:
            out[k] = v[k]
    cs = v.get("checks")
    if isinstance(cs, list):
        条 = [c for c in cs if isinstance(c, dict)]
        out["checks"] = [{"判据": str(c.get("判据") or "")[:36], "绿": c.get("绿")} for c in 条]
        out["checks_n"] = len(条)
        why = [{"判据": str(c.get("判据") or "")[:36], "why": str(c.get("why") or "")[:60]}
               for c in 条 if c.get("绿") is not True and c.get("why")]
        if why:
            out["why"] = why[:4]
    return out


def _reason_from_receipt(d):
    """失败回执的 reason 兜底（2026-12-12，节点 1a12a1ca）。

    只在这一种情况下被调用：回执 ok=false 且自己没写 reason。以前一律写 "failed"，
    于是「窗口根本不在」「弧不存在」「页面路由没记录」「任务句柄过期」这些**目标不在现场**
    的失败全被读成「执行失败」，判据与实际现场对不上（示例自证 14 条红就是这么来的）。
    判据只读回执里已有的文本，一个字都不改写；命中不了仍落 "failed"。
    """
    _txt = " ".join(str(d.get(_k) or "") for _k in
                    ("why", "error", "raw", "state_why", "detail", "hint", "msg"))
    # 先分「坐标不对」和「目标不在」：坐标不对是调用方给错了点（bad_coords），
    # 目标不在是名字找不到（target_missing）——两者读起来都是「没点到」，但改法完全不同。
    for _h in ("坐标不在窗口", "算不出窗口", "不知道滚在哪"):
        if _h in _txt:
            return "bad_coords"
    # 界面子系统自己抛了（UIA/COM 事件订户失效之类）：不是调用方给错参数，也不是名字找不到，
    # 是「那边这次没应答」——按 no_response 落，重试通常就好（judge 侧 no_response 也在目标类里）。
    for _h in ("COMError", "事件无法调用任何订户", "UIA provider", "uiautomation"):
        if _h in _txt:
            return "no_response"
    for _h in ("解析失败", "找不到窗口", "没找到窗口", "没有这条弧", "没有这个任务",
               "没记录这个页面的路由", "句柄无效或窗口已关闭", "没有同名",
               "没有匹配", "不存在"):
        if _h in _txt:
            return "target_missing"
    return "failed"


def _fold_receipt(d, cmd):
    """默认回执 ≤1500 字节：超限就把全量写到回执折叠目录，回执只留结论+失败步骤+证据路径。
    --full 给全量；不改 ok/rc/state，语义不变。

    2026-12-14（core-fold-docstring-after-code）：这段说明原来写在下面那几段可执行语句之后，
    成了裸字符串表达式——`_fold_receipt.__doc__` 是 None，help()/文档生成都读不到它。
    """
    # review-3 minor⑤⑥：--json 全文一个读取点都没有（等于哑旗标），--parse-only 明明一个动作都不做
    # 却照样把回执折叠文件写到 temp\回执折叠。这两件事一起收在折叠口：明确要求「完整/只解析」时
    # 不折叠、不落盘——旗标因此有了真实用途，parse-only 也不再往磁盘写东西。
    if has("--json") or has("--parse-only") or has("--help"):
        if isinstance(d, dict):
            d["folded"] = False
            d["fold_skipped"] = "json" if has("--json") else ("parse-only" if has("--parse-only") else "help")
        # 与函数末正常路径同型：一律返回 json 字符串（返回 dict 会被 main 打成 repr，下游解析不到）
        return json.dumps(d, ensure_ascii=False)
    # 2026-11-28.51：失败回执必须能机读——缺 reason 的（如「名字没解析出来」那条）补一个稳定值。
    # 2026-12-06 fix-5（C1）：**只补缺、绝不覆盖**。闸给的 reason（elevated_target /
    # no_target_window）被洗成 failed/send_failed，就等于把拒绝说成别的失败。
    # 2026-12-12（节点 1a12a1ca）：兜底值不再一律 "failed"。凡是回执自己写明了「目标本身不在现场」
    # （窗口/弧/页面路由/任务句柄/客户区中心都算目标定位），落 target_missing——reason 是给人分流用的，
    # 把「它不在」写成「failed」等于让人去查错方向。判据只读回执原有 why/error/raw/state_why 原文。
    if isinstance(d, dict) and not d.get("ok") and not d.get("reason"):
        d["reason"] = _reason_from_receipt(d)
    # 2026-11-28.51：拒绝必须带下一步（干净会话就是被「没下一步」劝去绕路的）
    if isinstance(d, dict) and not d.get("ok") and not (d.get("next") or d.get("next_cmd")):
        # 2026-12-11（节点 208059c3）：这里原来三参调一参 _next_for，TypeError 被 except 吞掉。
        _attach_next(d)
    if has("--full"):
        return json.dumps(d, ensure_ascii=False)
    full = json.dumps(d, ensure_ascii=False)
    if len(full.encode("utf-8")) <= _RECEIPT_BUDGET_BYTES:
        return full
    path = None
    try:
        os.makedirs(_RECEIPT_FOLD_DIR, exist_ok=True)
        fp = os.path.join(_RECEIPT_FOLD_DIR, "%s-%s-receipt.json" % (
            time.strftime("%Y%m%d-%H%M%S"), cmd or "verb"))
        with open(fp, "w", encoding="utf-8") as f:
            f.write(full)
        path = os.path.abspath(fp).replace("\\", "/")
        d["evidence_path_rel"] = os.path.relpath(fp, BASE).replace("\\", "/")
    except Exception as e:
        d["fold_error"] = str(e)[:120]
    keep = {k: d[k] for k in _RECEIPT_KEEP if k in d}
    # 2026-12-02（t21 ②）：结论字段永远留在摘要层。改前 verdict/pixel_area_trusted/owners 都在
    # 折叠里没了，读回执只看到 ok:true + full_hint —— 等于把答案折起来，还以为是省 token。
    for _ck in _RECEIPT_CRITICAL:
        if _ck in d:
            keep[_ck] = d[_ck]
    for _k2 in d:
        if str(_k2).startswith("keys_") and _k2 not in keep:
            keep[_k2] = d[_k2]
    # 2026-12-08（e4bdc0d8）：列表字段按条数截断留摘要，超出的写 *_omitted（不假装「本来就这么少」）
    for _ck2, _capn in _CAP_KEEP.items():
        _cv = d.get(_ck2)
        if isinstance(_cv, list):
            keep[_ck2] = _cv[:_capn]
            if len(_cv) > _capn:
                keep[_ck2 + "_omitted"] = len(_cv) - _capn
    # 2026-11-29：scan 是「找不到时扫一眼」的结果，属于结论的一部分——
    # 被 1500B 折叠掉等于白扫（实测：扫了 3 秒，回执里一个字都没有）。
    for _sk in ("scan", "scan_note", "scan_err", "steps_omitted", "steps_kind"):
        if _sk in d:
            keep[_sk] = d[_sk]
    # 2026-11-28：click 回执的 steps 是鼠标分几步（int），不是步骤列表——
    # 直接迭代会抛 'int' object is not iterable，整个包装失败、回执退回未加 state 的原样。
    # 2026-12-02（t23 ㈢）：steps 有两种形状——click 是 int（鼠标分几步），selfcheck/macro 是 list
    # （每步回执）。改前只有 list 才写 steps_omitted，click 那条路永远不报；读回执的人还得先猜
    # 这次是哪种。现在 _steps_info 统一成 {"kind","n"}，int 也报省略数，并写 steps_kind 说明形状。
    _st = _steps_info(d.get("steps"))
    _steps = d.get("steps") if isinstance(d.get("steps"), list) else []
    _bad = [st.get("do") or st.get("step") or "?"
            for st in _steps if isinstance(st, dict) and st.get("ok") is not True]
    if _bad:
        keep["failed_steps"] = _bad
    # 2026-12-02（t21 ②）：一步没省就别写 steps_omitted:0 —— 那个 0 会被读成「折过了」，
    # 而实际什么都没省。只有真的省了才写。
    # 2026-12-10 fix-4（m2）：写的必须是**省掉的条数**，不是总步数。旧版 `demo-bili-search --dry`
    # 三步一条不少却报 steps_omitted:3，读回执的人以为少了三步。列表留在 keep 里 → 长度差；
    # steps 整段不留（count 型）→ 省的就是全部。
    if _st["n"] > 0:
        _kept = len(keep.get("steps") or []) if _st["kind"] == "list" else 0
        _om = _st["n"] - _kept
        if _om > 0:
            keep["steps_omitted"] = _om
        keep["steps_kind"] = _st["kind"]
    # 2026-12-11 fix-core-2（F4，critical）：折叠前把「有、但白名单里没登记」的键名收出来。
    # 改前：2190B 回执里新增一个 verdict_20261211_brand_new，折叠后字段静默消失，只剩一句
    # full_hint——读回执的人根本不知道丢过东西。现在丢了就写 fold_dropped（≤10 个键名）；
    # 丢超过 10 个、或丢的是疑似判决类键（verdict/state/ok/need_user/next/evidence/motor/gate），
    # 升级成 fold_error="unregistered_fields_dropped"（附前 10 个），让「折叠吃掉了判决」可被发现。
    # 「折叠自己改写过的」不算丢：steps 被压成 steps_omitted/steps_kind（值不原样留是设计），
    # evidence_path_rel / 验收 是折叠过程自己补的（验收在后面按摘要留），keys_* 已按前缀整组留。
    _represented = {"steps", "evidence_path_rel", "验收"}
    _dropped = [str(_k) for _k in d
                if _k not in keep and _k not in _represented
                and not (str(_k).startswith("keys_") and str(_k) in keep)]
    if _dropped:
        _sensitive = ("verdict", "state", "ok", "need_user", "next", "evidence", "motor", "gate")
        _hit = [_k for _k in _dropped if any(_s in _k.lower() for _s in _sensitive)]
        keep["fold_dropped"] = _dropped[:10]
        if len(_dropped) > 10 or _hit:
            # 旧 fold_error（写证据包失败那条）如果存在，留在 fold_write_error 里，不被这里覆盖掉。
            if d.get("fold_error"):
                keep["fold_write_error"] = d["fold_error"]
            keep["fold_error"] = "unregistered_fields_dropped"
    keep["full_hint"] = "回执超 %dB 已折叠，全量加 --full" % _RECEIPT_BUDGET_BYTES
    # 2026-12-05 fix-5（复审 C1）：验收不跟着大字段一起折——只压 checks，判决原样。
    if "验收" in d:
        keep["验收"] = _验收折叠摘要(d["验收"])
    if path:
        keep["evidence_path"] = path
    return json.dumps(keep, ensure_ascii=False)


def _receipt_wrap(rc, blob, cmd=None, elapsed_ms=None):
    """25.36：所有动词的出口都从这里过一遍——补 state/contract/layer，失败时落证据包。
    A5（2026-11-28 core）：拒绝回执补 next；--budget-ms 标 over_budget；默认回执折叠 ≤1500B。"""
    _pr = _回执.解析(blob, expect="auto")
    d = _pr["data"] if (_pr["ok"] and isinstance(_pr["data"], dict)) else None
    if _pr["ok"] and not isinstance(_pr["data"], dict):
        return blob            # 回的是数组/标量：不是回执形状，原样交回，不强塞
    if d is None:
        # 2026-12-13（core-json-scrape-clones）：改前这一行是 `return blob` —— 子进程吐非 JSON 时
        # 调用方拿到一段纯文本，而「每份回执都有 api_version/verb」不成立。但那时 _parse_json_blob
        # 永远返回 dict，这条分支其实走不到。现在解析失败就是失败，显式补一份拒绝回执，
        # kind 直接写清是 empty / no_json / bad_json / too_big / encoding。
        d = {"ok": False, "reason": "no_receipt", "kind": _pr["kind"],
             "why": _pr["why"], "raw": str(blob or "")[-200:]}
    cmd = cmd or _receipt_cmd()
    # 2026-12-11 fix-core-2（F3）：--allow-now 覆盖的唯一读取点。_GATE_OVERRIDE 由
    # _set_gate_override() 写，这里 pop 一次（服务进程里不会串到下一条回执）；不覆盖时
    # 这个字段根本不出现——不写 false 占位，免得读的人以为每次都在覆盖。
    _gate_ovr = globals().pop("_GATE_OVERRIDE", None)
    if _gate_ovr and "gate_override" not in d:
        d["gate_override"] = _gate_ovr
    # 2026-12-02（t23 ㈢）：steps 是「步数」还是「每步回执」，让回执自己说清，别让读的人猜。
    if "steps" in d and "steps_kind" not in d:
        d["steps_kind"] = _steps_info(d.get("steps"))["kind"]
    if "state" not in d:
        d["state"] = _receipt_state(d, rc)
    if d["state"] not in RECEIPT_STATES:
        # 2026-12-02（t6 审 H3）：改写也要留原值，别让读者以为原文就写着 no_effect
        d["state_raw"] = d["state"]
        d["state"] = "no_effect"
    d.setdefault("contract", _receipt_api_version())
    # 2026-12-05：契约身份两字段——缺才补，不覆盖动词自己写的 verb（如 key 的 effect 子回执）。
    d.setdefault("api_version", _receipt_api_version())
    if not d.get("verb"):
        d["verb"] = cmd
    d.setdefault("layer", "verb")
    # 2026-11-29.61：每个回执都带 ms（这次调用的总耗时）。以前只有给了 --budget-ms 才落 actual_ms，
    # 结果「迅捷」这条只能靠感觉说。有了 ms，bench 和任何调用方都能直接算 p50/p95。
    if isinstance(elapsed_ms, int) and "ms" not in d:
        d["ms"] = elapsed_ms
    # A5：拒绝回执补 next（只加不覆盖已有 next；异常与兜底统一在 _attach_next 里）
    if d["state"] == "refused" and not d.get("next"):
        _attach_next(d)
    # A5：--budget-ms 每步超预算标记（只标不改 ok/rc，动作照常完成）
    _budget_raw = arg("--budget-ms", "")
    if _budget_raw and isinstance(elapsed_ms, int):
        try:
            _b = max(1, int(float(_budget_raw)))
        except (TypeError, ValueError):
            _b = None
        if _b is not None:
            d["actual_ms"] = elapsed_ms
            d["budget_ms"] = _b
            if elapsed_ms > _b:
                d["over_budget"] = True
    # 25.37：契约里写了 target/identity，但 find/click 过去只有零散字段（rect/box/at/uia_identity）。
    # 这里补两个只增不改名的别名，下游按契约读就不用记每家的字段名。
    _res = d.get("resolved") if isinstance(d.get("resolved"), dict) else {}
    if "target" not in d:
        _nm = d.get("name") or d.get("query") or d.get("uia_name") or _res.get("name")
        _rc = d.get("rect") or d.get("box") or _res.get("rect")
        _ct = d.get("center") or d.get("at") or d.get("point") or _res.get("center")
        if _nm or _rc or _ct:
            d["target"] = {"name": _nm, "rect": _rc, "center": _ct}
    if "identity" not in d:
        if isinstance(d.get("uia_identity"), dict):
            d["identity"] = d["uia_identity"]
        elif _res or d.get("control_type") or d.get("handle"):
            d["identity"] = {"name": _res.get("name") or d.get("uia_name") or d.get("name"),
                             "type": d.get("control_type") or _res.get("control_type"),
                             "rect": _res.get("rect") or d.get("rect") or d.get("box"),
                             "handle": d.get("handle") if isinstance(d.get("handle"), str) else None}
    if d["state"] in ("refused", "no_effect"):
        ev = _evidence_write(cmd, d, d["state"], rc)
        if ev:
            d["evidence_dir"] = ev
    _receipt_schema_check(d)
    return _fold_receipt(d, cmd)


def selfcheck_cmd():
    """一条命令把「看→找→点(dry)→打(dry)→回读」跑一遍，出一张表 + 证据包。

    25.35 起只做 dry，不动鼠标——真要动手还是 click/type。
    25.36 起：
      - 顶层 state=ok|no_effect|refused（verdict 保留给老调用方，值相同）；
      - evidence 带每步实测（超时预算/ms/是否超时/窗口/坐标/来源/守卫拒绝原因）；
      - find/see 默认 1500ms、click 默认 3000ms 的硬超时，超时该步 rc=124、timed_out=true；
        可用 --timeout-find/--timeout-see/--timeout-click 覆盖（毫秒）。
    用法：selfcheck [--window <标题>] [--name <目标>] [--text <字>]（不给 --window 就自检前台窗口）
    """
    w = arg("--window", "")
    nm = arg("--name", "")
    tx = arg("--text", "")
    if not w:
        # 2026-11-28.43：不给 --window 就自检前台窗口（她问「selfcheck 怎么是红的」——其实是没给目标窗口）
        try:
            import 目标 as _T0
            _fw, _ = _T0.pick_window("")
            if _fw and _fw.get("title"):
                w = _fw["title"].lstrip("* ")  # 标题前面的 * 是未保存标记，当片段传进去会失配
        except Exception:
            pass
    if not w:
        return 2, json.dumps({"ok": False, "why": "selfcheck 需要 --window <标题片段>（也可以先让目标窗口在前台）"}, ensure_ascii=False)
    # 2026-11-28：默认 1500ms 在服务里会误杀——每步是独立子进程（启动≈200ms）+ 服务本身
    # 有其它请求在排队，实测 see 582ms/CLI 到服务里就 1536ms。放宽到 3s（click 4s）。
    # 2026-11-28.43：服务里单 worker 排队 + 子进程冷启，实测 see 3041ms 被 3000 误杀；统一放宽'
    budgets = {"find": 6000, "see": 8000, "click": 8000}
    for k, flag in (("find", "--timeout-find"), ("see", "--timeout-see"), ("click", "--timeout-click")):
        raw = arg(flag, "")
        if raw:
            try:
                budgets[k] = max(1, int(float(raw)))
            except (TypeError, ValueError):
                return 2, json.dumps({"ok": False, "why": "%s 需要毫秒数，收到 %r" % (flag, raw)}, ensure_ascii=False)
    _in_svc = os.environ.get("SPINE_IN_SERVICE") == "1"
    steps = [{"do": "status", "note": "服务/闸门/元素库"},
             {"do": "elements", "window": w, "note": "窗口控件树"},
             # see 对 Chromium 按设计回 rc=2/use_cdp（该走 CDP）；ops 默认遇非 0 就停，
             # 会让 selfcheck 永远跑不到 find/click。这一步单独关掉 stop_on_fail。
             {"do": "see", "window": w, "note": "看一眼窗口", "stop_on_fail": False, "skip_in_service": True}]
    if nm:
        steps += [{"do": "find", "window": w, "name": nm, "note": "按名字找"},
                  {"do": "click", "window": w, "name": nm, "dry": True, "note": "点（dry）"},
                  # 2026-11-28：这里原来写 {"do":"resolve"}，可 脊髓统.py 根本没有 resolve 动词
                  # （resolve 是 目标.py 的）——selfcheck 第 6 步必然 rc=2「未知动词: resolve」，
                  # 整条 verdict 被拖成失败。改用 find 再查一次（UIA 0 命中时它自己会兜到名字层）。
                  {"do": "find", "window": w, "name": nm,
                   "note": "回读身份（名字层）"}]
    if tx:
        steps.append({"do": "type", "window": w, "text": tx, "dry": True, "note": "打字（dry）"})
    for st in steps:
        if st["do"] in budgets:
            st["timeout_ms"] = budgets[st["do"]]
    with _no_events():      # 2026-12-13：编排层不写事件，出作用域必复位
        rc, blob = ops_cmd(json.dumps(steps, ensure_ascii=False))
    try:
        d = json.loads(blob)
    except Exception:
        return 1, json.dumps({"ok": False, "why": "selfcheck 内部回执解析失败", "raw": str(blob)[:300]}, ensure_ascii=False)
    rows = []
    ev_steps = []

    def _implied_refusal(st):
        """守卫/规则拒绝才算 refused；超时（reason=timeout）只是没跑完，归 no_effect。"""
        res = st.get("result") or {}
        s = res.get("state")
        if s in RECEIPT_STATES:
            return s == "refused"
        if res.get("guard_step"):
            return True
        reason = str(res.get("reason") or "")
        return bool(reason) and reason != "timeout"

    for st in d.get("steps", []):
        res = st.get("result") or {}
        # 2026-11-28：Chromium 窗口 see 按设计回 reason=use_cdp（自己去走 CDP 名字层），
        # 这是「这条路不该看像素」，不是失败。selfcheck 里当通过，否则 DSH/网页壳永远判失败。
        if st.get("do") == "see" and (res.get("reason") == "use_cdp" or res.get("channel") == "cdp"):
            st = dict(st)
            st["ok"] = True
            st["note"] = (st.get("note") or "") + "（走 CDP，本步按通过）"
        layer = res.get("source") or res.get("channel") or res.get("engine") or res.get("fallback") or ""
        detail = res.get("why") or res.get("note") or res.get("reason") or ""
        timed_out = bool(st.get("timed_out"))
        budget = st.get("timeout_ms")
        ms = st.get("ms")
        # 带超时的步走在子进程里，ms 是父进程壁钟（含启动≈200ms）；给 250ms 余量，
        # 免得把「刚好在预算内跑完」误标成超预算。
        over = bool(budget and isinstance(ms, int) and (timed_out or ms > budget + 250))
        # 2026-11-28：超时的步子进程没回 why，detail 会空，看着像「看不见窗口」而不是「超预算」。
        # 这里补一句 step_timeout + 实际毫秒（剪辑师报的 28.46 偶发就是这种空 detail）。
        _det = str(detail)[:200]
        if not _det and timed_out:
            _det = "step_timeout: 超过 %s ms 未返回（子进程已终止，实际 %s ms）" % (budget, ms)
        rows.append({"step": st.get("do"), "note": st.get("note", ""), "ok": st.get("ok"),
                     "rc": st.get("rc"), "ms": ms, "timeout_ms": budget, "timed_out": timed_out,
                     "layer": layer, "guard": res.get("guard_step") or "",
                     "detail": _det})
        ev_steps.append({"step": st.get("do"), "ok": bool(st.get("ok")), "rc": st.get("rc"),
                         "state": (res.get("state") if res.get("state") in RECEIPT_STATES else
                                   ("ok" if st.get("ok") else
                                    ("refused" if _implied_refusal(st) else "no_effect"))),
                         "ms": ms, "timeout_ms": budget, "timed_out": timed_out,
                         "refused": _implied_refusal(st), "over_budget": over,
                         "proof": _step_proof(res)})
    bad = [r for r in rows if not r["ok"]]
    refused = any(x["state"] == "refused" for x in ev_steps)
    # 25.41：之前直接信 ops 的 ok，而 ops 按 rc 计数——see 对 Chromium 故意回 rc=2/use_cdp，
    # 于是六步全行 ok、failed 为空，整体却报 no_effect。整体状态从「行」推，不从 ops 的 ok 推。
    state = "ok" if (rows and not bad) else ("refused" if refused else "no_effect")
    if state == "refused":
        _ref = set(x["step"] for x in ev_steps if x["refused"] and not x["ok"])
        state_why = "; ".join("%s:%s" % (r["step"], r["detail"] or r["guard"]) for r in bad if r["step"] in _ref)[:300]
    elif state == "no_effect":
        state_why = ("未完成步骤：" + "，".join(
            "%s(%s)" % (r["step"], (r["detail"] or "无原因")[:60]) for r in bad))[:300]
    else:
        state_why = ""
    evidence = {"window": w, "name": nm, "state": state, "budgets_ms": budgets,
                "total_ms": d.get("total_ms"),
                "timed_out_steps": [x["step"] for x in ev_steps if x["timed_out"]],
                "refused_steps": [x["step"] for x in ev_steps if x["state"] == "refused"],
                "no_effect_steps": [x["step"] for x in ev_steps if x["state"] == "no_effect"],
                "over_budget_steps": [x["step"] for x in ev_steps if x["over_budget"]],
                "steps": ev_steps}
    # === 负向用例：该失败的时候必须真失败（2026-11-28）===
    # selfcheck 原来只测「能不能成」。于是工具报假成功时它一句都喊不出来——
    # 菜单上打字报 chars:6（字根本没进去）、空参数报 ok、守卫拦下的记成 no_effect，
    # 全是人肉一条条试才发现的。这一组每条都**该被拒**，只要有一条 ok=true 就是 bug。
    # 全部不动鼠标（只走参数校验和窗口解析），所以放在 dry 的 selfcheck 里安全。
    neg_cases = [
        {"do": "type", "window": w, "text": "", "stop_on_fail": False, "note": "空 text 必须拒"},
        {"do": "key", "window": w, "keys": "", "stop_on_fail": False, "note": "空 keys 必须拒"},
        {"do": "click", "window": w, "stop_on_fail": False, "note": "缺坐标必须拒"},
        {"do": "scroll", "window": w, "dir": "sideways", "stop_on_fail": False, "note": "非法方向必须拒"},
        {"do": "elements", "window": "__spine_selfcheck_no_such_window__",
         "stop_on_fail": False, "note": "不存在的窗口必须拒"},
    ]
    if has("--neg-selftest"):
        # 检查器自己也会瞎。混进一条「本来该成功」的用例，它必须被判 fail——
        # 要是这条也显示 held=true，说明这组负向用例根本没在起作用。
        neg_cases.append({"do": "status", "stop_on_fail": False,
                          "note": "[neg-selftest] status 该成功，这里必须被判 fail"})
    neg_out = []
    neg_bad = []
    try:
        with _no_events():  # 2026-12-13：负向用例也是编排，作用域化
            _neg_rc, _neg_blob = ops_cmd(json.dumps(neg_cases, ensure_ascii=False))
        _neg_d = json.loads(_neg_blob)
    except Exception:
        _neg_d = {}
    for st in _neg_d.get("steps", []):
        res = st.get("result") or {}
        st_state = res.get("state") if res.get("state") in RECEIPT_STATES else (
            "ok" if st.get("ok") else "no_effect")
        # 「该失败」的用例：没成功就算守住；它要是 ok=true，就是它替我们成功了。
        held = st.get("ok") is not True
        item = {"case": st.get("do"), "note": st.get("note", ""), "held": bool(held),
                "state": st_state,
                "detail": str(res.get("reason") or res.get("why") or res.get("error") or "")[:120]}
        neg_out.append(item)
        if not held:
            neg_bad.append(item)
    evidence["negative_ok"] = not neg_bad
    evidence["negative_failed"] = [x["case"] for x in neg_bad]
    evidence["negative"] = neg_out
    # 25.38：默认只回摘要（rows 一行一步 + evidence），整棵控件树太重（几千字，
    # 下游 agent 每次都得截断读）。要全量回执用 --full。
    _full = has("--full")
    out = {"ok": (state == "ok" and not neg_bad), "window": w, "name": nm, "state": state,
           "verdict": ("fail" if (state != "ok" or neg_bad) else state),
           "state_why": state_why, "n": len(rows), "ok_n": len(rows) - len(bad),
           "ops_ok_n": d.get("ok_n"), "total_ms": d.get("total_ms"),
           "failed_steps": [r["step"] for r in bad], "rows": rows, "evidence": evidence,
           "negative": neg_out, "negative_n": len(neg_out),
           "negative_ok_n": len(neg_out) - len(neg_bad),
           "failed_negative": [x["case"] for x in neg_bad],
           "layer": "selfcheck", "contract": _receipt_api_version(), "brief": (not _full)}
    # 2026-12-12（节点 1a12a1ca）：失败回执必带 why。原来只有 state_why，读回执的人得知道
    # 「state_why 就是 why」才看得懂；这一步没找到窗口却被判「reason=failed 且 why=None」，
    # 现场原因只藏在嵌套的 state_why 里。只补不改：why 已有就保留原样。
    if not out["ok"] and not out.get("why") and state_why:
        out["why"] = state_why
    if _full:
        out["steps"] = d.get("steps")
    else:
        # 2026-12-02（t23 ㈢）：这里原来写 len(d.get("steps") or [])——steps 若是 int（click 那种形状）
        # 直接 TypeError。统一走 _steps_info，两种形状都算得出步数，并且写明是哪一种。
        _si = _steps_info(d.get("steps"))
        out["steps_omitted"] = _si["n"]
        out["steps_kind"] = _si["kind"]
        out["full_hint"] = "需要每步原始回执（含 elements 全树）加 --full"
    return (0 if out["ok"] else 1), json.dumps(out, ensure_ascii=False)


# 2026-12-11 fix-core-1（B3）：这份 44 项的手抄清单已经并进顶部 _VERB_TABLE（quick=True），
# 由它派生成 _VERBS_QUICK。历史漂移（os/verbs/window/list-windows/pixeldiff/pixel/menupath
# 这 7 个早就分发、却不在清单里）就是这么攒出来的——以后只改表，别在这里补字面量。

# ==== 演示生成宏：record 记录脊髓执行过的动作，macro learn 把这段动作编成 chain ====
_REC_DIR = os.path.join(HERE, "录制")
_REC_FILE = os.path.join(_REC_DIR, "当前录制.jsonl")
_REC_STEP_VERBS = {"click", "dbl", "rclick", "act", "type", "key", "scroll", "settext", "msg", "drag"}
_REC_READ_VERBS = {"find", "verify", "wait", "see", "elements"}


def _rec_active():
    return os.path.exists(_REC_FILE)


def _args_dict(lst):
    d, i = {}, 0
    while i < len(lst):
        a = lst[i]
        if a.startswith("--"):
            if i + 1 < len(lst) and not lst[i + 1].startswith("--"):
                d[a] = lst[i + 1]
                i += 2
            else:
                d[a] = True
                i += 1
        else:
            i += 1
    return d


_REC_PENDING = []


def _rec_append(cmd):
    """先挂在内存里，等这次动词真跑完、rc==0 才落盘——拒掉的点击（被守卫拦、窗口没置前）
    录进宏只会让回放必挂。"""
    try:
        _REC_PENDING.append({"ts": int(time.time() * 1000), "verb": cmd,
                             "args": list(sys.argv[2:])})
    except Exception:
        pass


def _rec_flush(depth=0, ok=True):
    """把这次调用新增的步骤落盘（ok=False 就丢掉）。"""
    try:
        new = _REC_PENDING[depth:]
        del _REC_PENDING[depth:]
        if not ok or not new:
            return
        os.makedirs(_REC_DIR, exist_ok=True)
        with open(_REC_FILE, "a", encoding="utf-8") as f:
            for row in new:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _rec_load(path=None):
    p = path or _REC_FILE
    rows = []
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def _rec_op(row):
    v, d = row.get("verb"), _args_dict(row.get("args") or [])
    win = d.get("--window") if isinstance(d.get("--window"), str) else None
    if v in ("click", "act", "dbl", "rclick"):
        name = d.get("--name") or d.get("--text")
        if name:
            op = {"do": "click" if v == "act" else v, "name": name}
            if win: op["window"] = win
            if d.get("--by"): op["by"] = d.get("--by")
            return op
        if d.get("--x") is not None and d.get("--y") is not None:   # 坐标点击也编进去
            op = {"do": "click" if v == "act" else v, "x": d.get("--x"), "y": d.get("--y")}
            if win: op["window"] = win
            return op
        return None
    if v == "type":
        if not d.get("--text"):
            return None
        op = {"do": "type", "text": d.get("--text")}
        if win: op["window"] = win
        return op
    if v == "key":
        if not d.get("--keys"):
            return None
        op = {"do": "key", "keys": d.get("--keys")}
        if win: op["window"] = win
        return op
    if v == "scroll":
        op = {"do": "scroll", "dir": d.get("--dir", "down"), "amount": d.get("--amount", "3")}
        if win: op["window"] = win
        return op
    if v == "settext":
        if not d.get("--text"):
            return None
        op = {"do": "settext", "text": d.get("--text")}
        if win: op["window"] = win
        return op
    if v == "msg":
        op = {"do": "msg", "act": d.get("--act", "click")}
        for k in ("--name", "--text"):
            if d.get(k): op[k[2:]] = d.get(k)
        if win: op["window"] = win
        return op
    if v == "drag" and d.get("--from") and d.get("--to"):
        op = {"do": "drag", "from": d.get("--from"), "to": d.get("--to")}
        if win: op["window"] = win
        return op
    return None


def macro_learn(name, src=None, title=None):
    """把一段录制编成 宏/<id>.chain.json：requires 取出现最多的窗口，post 取最后一次 verify 的字。"""
    rows = _rec_load(src)
    if not rows:
        return 2, json.dumps({"ok": False, "why": "没有录制内容：先 spine record --action start，操作完再 record stop",
                              "file": src or _REC_FILE}, ensure_ascii=False)
    ops, wins, post_text = [], {}, None
    for row in rows:
        v = row.get("verb")
        if v in _REC_STEP_VERBS:
            op = _rec_op(row)
            if op:
                if ops and ops[-1] == op:
                    continue
                ops.append(op)
                if op.get("window"):
                    wins[op["window"]] = wins.get(op["window"], 0) + 1
        elif v == "verify":
            d = _args_dict(row.get("args") or [])
            if isinstance(d.get("--text"), str) and d.get("--text"):
                post_text = (d.get("--text"), d.get("--window") if isinstance(d.get("--window"), str) else None)
    if not ops:
        return 2, json.dumps({"ok": False, "why": "录制里没有可编成宏的动作（只录到查找/等待这类只读动作）",
                              "steps_seen": len(rows)}, ensure_ascii=False)
    win = max(wins, key=wins.get) if wins else None
    # 录制时通常是我先 focus 再动手，focus 本身不记；回放时若前台不是它，第一个 click 会被守卫拒。
    # 所以只要动作带窗口、录到的第一步又不是 focus，就在最前面补一条 focus。
    if win and (not ops or ops[0].get("do") != "focus"):
        ops.insert(0, {"do": "focus", "window": win})
    # 宏 id 有校验：只认小写字母/数字/._-，所以中文名进 title，id 另生成
    _id = re.sub(r"[^a-z0-9._-]+", "-", str(name or "").lower()).strip("-")
    if len(_id) < 2:
        _id = "demo-" + base36(int(time.time()))[-6:] if "base36" in globals() else "demo-" + str(int(time.time()))[-6:]
    _id = _id[:64]
    title_txt = title or ("演示生成：" + str(name or _id))
    chain = {
        "schema": 1, "id": _id, "title": title_txt,
        "business": "演示生成", "risk": "write",
        "requires": ([{"kind": "window", "title": win, "why": "这条链的动作用在这扇窗口里"}] if win else []),
        "source_arc": None, "params": {},
        "steps": [{"do": "ops", "ops": ops, "note": "由 spine record 录制生成"}],
        "post": ([{"kind": "expect", "window": post_text[1] or win, "text": post_text[0]}] if post_text else []),
        "notes": "演示一次→生成宏：动作来自实际执行序列；post 为空说明录制里没有 verify，跑完只保证动作发出去，不保证结果。",
    }
    out = os.path.join(HERE, "宏", _id + ".chain.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(chain, f, ensure_ascii=False, indent=1)
    return 0, json.dumps({"ok": True, "file": out, "id": _id, "title": title_txt, "steps": len(ops),
                          "requires": chain["requires"], "post": chain["post"],
                          "hint": "试跑（不改界面）：%s macro --name %s --dry；没问题再加 --allow-write 真跑"
                                  % (_MACRO_CLI, _id)},
                         ensure_ascii=False)


# ==== 2026-12-10（节点 72e71469）：宏的易用层——一眼看全 / 中文名叫回来 / 慢在哪一步哪一段 ====
# 只加「读与选路」：chain 的 steps 仍由 宏.py library run 解释执行（宏.py 的 run() 才是回放），
# 序列.run_task 只在 任务.py 服务侧用——本层只决定「跑哪条」，不碰怎么跑。
# 为什么要有这一层：宏能跑之后，人记得住的是「我给那条起的名字」，记不住 id；跑崩了外面只看到
# 一句 ok:false。这里补三件事：全部宏一眼看全、用中文标题叫回来、慢/断在哪一步哪一段。
_MACRO_DIR = os.path.join(HERE, "宏")
_MACRO_LIB = os.path.join(_MACRO_DIR, "宏库.json")
_MACRO_CLI = "python 工具\\界面反射\\脊髓统.py"
_MACRO_TIER_CN = {"title_exact": "标题精确", "id_exact": "id 精确",
                  "title_contains": "标题包含", "id_contains": "id 包含", "none": "没命中"}


def _macro_chain_files():
    """以目录为准：宏\\*.chain.json 才是宏，索引里写了不算。"""
    try:
        names = os.listdir(_MACRO_DIR)
    except Exception:
        return []
    out = [os.path.join(_MACRO_DIR, n) for n in names
           if n.endswith(".chain.json") and os.path.isfile(os.path.join(_MACRO_DIR, n))]
    return sorted(out)


def _macro_scan():
    """扫一遍目录 + 读索引，返回 (rows, index_info)。

    目录是权威：目录里有、索引没登记的照样列出来（indexed:false），统计位填 never。
    """
    idx, info = {}, {"file": "宏库.json", "ok": False, "n": 0, "error": None, "ids": []}
    try:
        with open(_MACRO_LIB, encoding="utf-8") as f:
            _lib = json.load(f) or {}
        for _r in (_lib.get("templates") or []):
            if isinstance(_r, dict) and isinstance(_r.get("id"), str) and _r.get("id"):
                idx[_r["id"]] = _r
        info["ok"] = True
    except Exception as _e:
        info["error"] = "%s: %s" % (type(_e).__name__, str(_e)[:120])
    info["n"] = len(idx)
    info["ids"] = sorted(idx)
    rows = []
    for p in _macro_chain_files():
        base = os.path.basename(p)[: -len(".chain.json")]
        errs, t = [], {}
        try:
            with open(p, encoding="utf-8") as f:
                t = json.load(f) or {}
            if not isinstance(t, dict):
                raise ValueError("顶层不是对象")
        except Exception as _e:
            t = {}
            errs.append("chain 读不出来：%s: %s" % (type(_e).__name__, str(_e)[:100]))
        cid = t.get("id") if isinstance(t.get("id"), str) and t.get("id") else base
        if not t.get("id"):
            errs.append("chain 没写 id，按文件名当 id")
        st = (idx.get(cid) or {}).get("stats") or {}
        runs = int(st.get("runs") or 0)
        p50 = st.get("p50_ms")
        last_ok = st.get("last_ok")
        steps = t.get("steps") if isinstance(t.get("steps"), list) else []
        rows.append({
            "id": cid,
            "title": (t.get("title") or "").strip() or ("（没有 title）" + base),
            "business": (t.get("business") or "").strip() or "（没写 business）",
            "risk": (t.get("risk") or "").strip() or "（没写 risk）",
            "steps": len(steps),
            "ops": sum(len(s.get("ops") or []) for s in steps
                       if isinstance(s, dict) and isinstance(s.get("ops"), list)),
            "post": len(t.get("post") or []),
            "file": os.path.basename(p),
            "indexed": cid in idx,
            "runs": runs,
            "ok_n": int(st.get("ok") or 0),
            "fail_n": int(st.get("fail") or 0),
            "last_ok": (last_ok if isinstance(last_ok, bool)
                        else ("never" if runs == 0 else "unknown")),
            "last": (st.get("last") or ("never" if runs == 0 else "unknown")),
            "p50_ms": (int(p50) if isinstance(p50, (int, float)) and not isinstance(p50, bool)
                       else ("never" if runs == 0 else "unknown")),
            "errors": errs,
        })
    return rows, info


def _macro_match(name):
    """四档按顺序找：title 精确 → id 精确 → title 包含 → id 包含。

    某一档命中 ≥2 条就算歧义（歧义由调用方返候选，不替人挑）。旧 title 有写成
    「演示生成：X」的——这里拿整串比，不剥前缀，所以「演示生成：」本身不会命中任何一条。
    id 包含这一档只为兼容旧用法（以前 --name 吃 id 子串），唯一时才用。
    """
    rows, _ = _macro_scan()
    q = (name or "").strip()
    tried = []
    if not q:
        return {"query": q, "tier": "none", "hits": [], "ambiguous": False, "tiers_tried": tried}
    tests = (
        ("title_exact", lambda r: (r.get("title") or "").strip() == q),
        ("id_exact", lambda r: r.get("id") == q),
        ("title_contains", lambda r: q in (r.get("title") or "")),
        ("id_contains", lambda r: q in (r.get("id") or "")),
    )
    for tier, hit in tests:
        hits = [r for r in rows if hit(r)]
        tried.append({"tier": tier, "n": len(hits)})
        if hits:
            return {"query": q, "tier": tier, "hits": hits,
                    "ambiguous": len(hits) > 1, "tiers_tried": tried}
    return {"query": q, "tier": "none", "hits": [], "ambiguous": False, "tiers_tried": tried}


# 2026-12-10 fix-1（复审 C2）：只做说明、不会被发出去的字段。扫它们会把「不发布」这种
# 标题、「验登录」这种注释当成危险动作——实测 bili-upload-precheck / douyin-upload-preview
# 两条旧宏当场被误拦。post 是事后断言，不产生动作，也跳过。
_DANGER_SKIP_KEYS = ("title", "notes", "note", "post_note", "desc", "why", "hint",
                     "business", "id", "post", "expect", "assert")


def _macro_danger(chain):
    """扫链里**所有替换后会被发出去**的字符串叶子，params.*.default 一并扫。

    2026-12-10 fix-1（复审 C2）：原来只扫 steps[].text/arc/verb、steps[].args、ops 的
    五个键，而 `{{t}}` 是**之后**才被替换的（宏.py:1154-1158 `_merge_params` → `_ph_fill`）：
    闸看到的是 "{{t}}"，默认值或 --set 给的「发布视频」在替换后才出现，闸已经放行了。
    这里改成递归扫整条 chain 的字符串（含 params 默认值），命中就在替换之前拦下；
    替换之后再扫一遍由 宏.py 的同一份词表负责（那条路连 脊髓统 的闸都不经过）。
    """
    try:
        import 恢复 as _R
        words = tuple(getattr(_R, "DANGER_WORDS", ()) or ())
    except Exception:
        words = ("发布", "提交", "支付", "下单", "登录", "删除")
    hits, seen = [], set()

    def _one(val, path):
        s = val.strip()
        if not s:
            return
        for w in words:
            if w in s:
                k = (path, w, s[:60])
                if k not in seen:
                    seen.add(k)
                    hits.append({"step": None, "path": path, "field": path,
                                 "word": w, "text": s[:60]})
                break

    def _walk(o, path):
        if isinstance(o, str):
            _one(o, path)
        elif isinstance(o, dict):
            for k, v in o.items():
                if str(k) in _DANGER_SKIP_KEYS:
                    continue
                _walk(v, "%s.%s" % (path, k) if path else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o, 1):
                _walk(v, "%s[%d]" % (path, i))

    _walk(chain, "")
    # 命中的路径里带 steps[N]，把步号填回 step 字段（保持旧回执字段仍在）
    for h in hits:
        p = h.get("path") or ""
        if p.startswith("steps[") and "]" in p:
            try:
                h["step"] = int(p[len("steps["):p.index("]")])
            except Exception:
                pass
    return hits, words


_MACRO_SEG_RULES = (
    ("判", ("idle_ge_4s", "foreground", "not_on_window", "lease", "owner", "need_user",
            "guard", "elevated", "minimized", "user_busy", "让位", "前台", "租约", "守卫", "闸")),
    ("找", ("identity_changed", "element_moved", "not_found", "no_target", "low_score",
            "template", "解析", "找不到", "定位", "探不到落点", "身份断言", "无法确认")),
    ("验", ("no_effect", "assert", "expect", "verify", "没变", "对不上", "post")),
    ("动", ("send", "click", "type", "key", "scroll", "drag", "坐标", "点不", "输入")),
)


def _macro_seg(*parts):
    """把一句失败原因归到 找/判/动/验 四段之一；归不了就写「没细分」，不猜。"""
    blob = " ".join([str(p) for p in parts if p])
    if not blob:
        return "没细分"
    for seg, keys in _MACRO_SEG_RULES:
        for k in keys:
            if k in blob:
                return seg
    return "没细分"


def _macro_brief(steps, dry):
    """把 宏.py 的 steps 压成分步账：{i,do,ok,ms,seg,ops[]}，断哪段一眼看得见。"""
    brief = []
    for s in (steps or []):
        if not isinstance(s, dict):
            continue
        _ms = s.get("ms")
        if dry:
            ms, ms_note = 0, "dry：没真跑，按 0 记"
        elif isinstance(_ms, (int, float)) and not isinstance(_ms, bool):
            ms, ms_note = int(_ms), "宏.py 计时"
        else:
            ms, ms_note = 0, "这步没单列耗时（wait/arc 这类不进 ops 计时）"
        _okv = s.get("ok")
        if _okv is None and s.get("skipped"):
            _okv = False
        it = {"i": s.get("i"), "do": s.get("do"), "ok": (_okv is True),
              "ms": ms, "ms_note": ms_note,
              "n_ops": s.get("n"), "ok_n": s.get("ok_n")}
        if s.get("relocated"):
            it["relocated"] = s.get("relocated")
        _why = s.get("why") or s.get("reason") or ""
        _ops = s.get("ops_steps") or s.get("ops")
        if isinstance(_ops, list) and _ops:
            ob, failop = [], None
            for j, op in enumerate(_ops, 1):
                if not isinstance(op, dict):
                    continue
                _om = op.get("ms")
                _res = op.get("result") if isinstance(op.get("result"), dict) else {}
                o = {"i": j, "do": op.get("do") or op.get("name"),
                     "ok": (op.get("ok") is not False),
                     "ms": (int(_om) if isinstance(_om, (int, float))
                            and not isinstance(_om, bool) else 0)}
                if not o["ok"]:
                    o["why"] = str(op.get("why") or _res.get("why") or op.get("reason")
                                   or _res.get("reason") or "")[:160]
                    o["seg"] = _macro_seg(o["why"], op.get("reason"), _res.get("reason"),
                                          op.get("state"))
                    # 2026-12-10 fix-1（复审 minor 7）：state=no_effect 也被喂进 _macro_seg，
                    # 单看 why 会读成「动」没做对。这里把「发出去了但没读到变化」写明。
                    # fix-2（复审 minor 6）：wait 没有「发出动作」这回事——它的 no_effect 是
                    # 「等满了时间/条件上限也没等到」，note 必须分开写，不能套「动作发出去了」。
                    if (op.get("state") == "no_effect" and o["seg"] == "验"
                            and not any(k in o["why"] for k in ("没变", "对不上", "no_effect"))):
                        if str(o.get("do") or "").strip().lower() in ("wait", "等待"):
                            o["seg_note"] = ("wait 超时：等到时间/条件上限也没等到（wait 不发动作），"
                                             "别按「动作发出去没变化」处理")
                        else:
                            o["seg_note"] = "state=no_effect：动作发出去了，但没读到变化"
                    if failop is None:
                        failop = o
                ob.append(o)
            it["ops_n"] = len(ob)
            it["ops"] = ob
            if failop is not None:
                it["ok"] = False
                it["fail_op"] = failop["i"]
                it["seg"] = failop.get("seg")
                it["why"] = failop.get("why")
                if failop.get("seg_note"):
                    it["seg_note"] = failop["seg_note"]
        if not it["ok"]:
            if not it.get("seg"):
                it["seg"] = _macro_seg(it.get("why"), _why, s.get("do"), s.get("state"))
                if (s.get("state") == "no_effect" and it["seg"] == "验"
                        and not any(k in str(it.get("why") or _why) for k in
                                    ("没变", "对不上", "no_effect"))):
                    if str(s.get("do") or "").strip().lower() in ("wait", "等待"):
                        it["seg_note"] = ("wait 超时：等到时间/条件上限也没等到（wait 不发动作），"
                                          "别按「动作发出去没变化」处理")
                    else:
                        it["seg_note"] = "state=no_effect：动作发出去了，但没读到变化"
            if not it.get("why"):
                it["why"] = str(_why or "")[:160]
        brief.append(it)
    return brief


def _macro_next(rec):
    """给一条能直接粘的下一步命令，不写占位符。"""
    cid = rec.get("id")
    # 2026-12-10 fix-4（m3）：被闸拦下的回执不能再说「真跑 --allow-write」——那条命令指的正是
    # 闸刚拒掉的方向（review-3 实测：同一回执 human_required=true、touched=false，next 却让人去真跑）。
    # 拦截时下一步 = 人看 danger_hits 里是哪一步哪个词、这一步手工点；--allow-write 不解闸。
    if rec.get("reason") == "danger_verb_in_macro" or (rec.get("human_required") and rec.get("danger_hits")):
        _hits = rec.get("danger_hits")
        _nh = len(_hits) if isinstance(_hits, list) else 0
        if _nh:
            _h0 = _hits[0] or {}
            _pos = "%s 的「%s」" % (_h0.get("path"), _h0.get("word"))
            return ("被拦（%s）：%d 处危险词，第一处 %s —— 这一步人工点；--allow-write 不解闸，"
                    "要机器跑就把危险词从宏里拿掉" % (rec.get("reason") or "human_required", _nh, _pos))
        return ("被拦（%s）：danger_hits 没给位置，加 --full 看全量回执；这一步人工点，"
                "--allow-write 不解闸" % (rec.get("reason") or "human_required"))
    if rec.get("dry"):
        cmd = "%s macro --name %s" % (_MACRO_CLI, cid)
        if rec.get("risk") == "write":
            cmd += " --allow-write"
        return "真跑（会动键鼠）：%s" % cmd
    if rec.get("post_fail"):
        return "动作都发出去了，但 post 断言没验上：看 post 里哪条不对，再决定重跑还是人工收"
    if rec.get("break_at"):
        b = rec["break_at"]
        return "断在第 %s 步（%s 段）：%s" % (b.get("step"), b.get("seg"), (b.get("why") or "")[:80])
    return "看全部宏：%s macro --list" % _MACRO_CLI


def _macro_list_cmd():
    """宏 library：一条命令出全部宏，字段全非空；索引与目录不同步时以目录为准。"""
    rows, info = _macro_scan()
    all_rows = rows
    _bus = (arg("--business", "") or "").strip()
    _risk = (arg("--risk", "") or "").strip()
    if _bus:
        rows = [r for r in rows if _bus in r["business"]]
    if _risk:
        rows = [r for r in rows if r["risk"] == _risk]
    dir_ids = set(r["id"] for r in all_rows)
    idx_ids = set(info.get("ids") or [])
    body = {
        "ok": True, "op": "list",
        "dir": "工具\\界面反射\\宏",
        "n": len(rows), "n_all": len(all_rows), "n_chain_files": len(all_rows),
        "index": {
            "file": "宏库.json", "ok": info["ok"], "n": info["n"], "error": info["error"],
            "not_indexed": sorted(dir_ids - idx_ids),
            "index_only": sorted(idx_ids - dir_ids),
            "synced": bool(info["ok"] and not (dir_ids - idx_ids) and not (idx_ids - dir_ids)),
            "rule": "以目录为准：目录里有的都列（索引缺了标 indexed:false）；索引多出来的单列 index_only",
        },
        "macros": [{
            "id": r["id"], "title": r["title"], "business": r["business"], "risk": r["risk"],
            "steps": r["steps"], "ops": r["ops"], "post": r["post"],
            "last_ok": r["last_ok"], "p50_ms": r["p50_ms"], "runs": r["runs"],
            "ok_n": r["ok_n"], "fail_n": r["fail_n"], "last": r["last"],
            "indexed": r["indexed"], "file": r["file"], "errors": r["errors"],
        } for r in rows],
        "fields_note": "id/title/business/risk/steps 读 chain 文件本身；runs/ok_n/fail_n/last_ok/p50_ms 读 宏库.json 的 stats；没跑过写 never",
        "next": "中文名直跑（先干跑）：%s macro --name \"<标题>\" --dry" % _MACRO_CLI,
    }
    if _bus or _risk:
        body["filter"] = {"business": _bus or None, "risk": _risk or None}
    return 0, json.dumps(body, ensure_ascii=False)



# ==== task 子命令（2026-12-07 多步任务对象）：只跟 8811 说话，不动键鼠，所以不过让位闸 ====
# 落盘/断点/状态机全在服务那边（任务.py + 序列.run_task），CLI 只是三个薄调用。
def _svc_call(path, body=None, timeout=60):
    import urllib.request as _urq, urllib.error as _ure   # 本文件的 urllib 只在函数里 import，这里自带了事
    url = "http://127.0.0.1:8811" + path
    if body is None:
        req = _urq.Request(url, headers={"Accept": "application/json"})
    else:
        req = _urq.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                           headers={"Content-Type": "application/json"})
    try:
        with _urq.urlopen(req, timeout=timeout) as f:
            return int(getattr(f, "status", 200) or 200), json.loads(f.read().decode("utf-8") or "{}")
    except _ure.HTTPError as e:
        try:
            return int(e.code), json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return int(e.code), {"ok": False, "error": "HTTP %s" % e.code}
    except Exception as e:
        return 0, {"ok": False, "error": "连不上 8811：%s" % e}


def _brief(r, code=0, tid=""):
    """task 动词的精简回执：只留状态/断点/行数/最后一步。
    统一出口的超 1500B 折叠会把整份 job 视图塞进 temp\\回执折叠，读回执的人就看不到断点了。"""
    if not isinstance(r, dict):
        return {"ok": False, "http": code, "raw": str(r)[:200]}
    out = {"ok": bool(r.get("ok")), "http": code}
    if r.get("error"):
        out["error"] = str(r.get("error"))[:200]
    if r.get("why"):
        out["why"] = str(r.get("why"))[:160]
    if r.get("contract"):
        out["contract"] = r.get("contract")
    # /jobs 列表
    if isinstance(r.get("jobs"), list):
        out["count"] = r.get("count")
        out["jobs"] = [{k: j.get(k) for k in ("task_id", "status", "done_n", "total",
                                              "next_step", "live") if k in j}
                       for j in r.get("jobs")[:10]]
        return out
    # 续跑回执
    if "resumed" in r or "no_pending" in r:
        for k in ("task_id", "resumed", "no_pending", "from_step", "skipped", "pending",
                  "danger_pending", "state", "status"):
            if k in r:
                out[k] = r[k]
        return out
    # submit 回执
    if r.get("job_id") or (r.get("poll") and "done_n" not in r):
        for k in ("job_id", "task_id", "created", "status", "poll"):
            if k in r:
                out[k] = r[k]
        return out
    # 单个任务视图
    if tid and not r.get("task_id"):
        out["task_id"] = tid
    for k in ("task_id", "state", "status", "total", "steps_n", "done_n", "next_step", "live",
              "human_required", "danger_pending", "dir", "progress_lines", "running_s",
              "created_at", "updated_at", "version", "last_why"):
        if k in r:
            out[k] = r[k]
    last = r.get("last")
    if isinstance(last, dict):
        out["last"] = {k: last.get(k) for k in ("i", "verb", "status", "cls", "ms") if k in last}
    return out


def task_cmd():
    """task submit <steps.json> [--task <id>] | task status [<id>] | task resume <id>"""
    # 2026-12-13：子命令也走唯一解析入口——`task --json` 是"没给子命令"，不是"子命令叫 --json"。
    _known_sub = ("submit", "status", "resume", "signal", "start", "step", "list", "close")
    sub = _VP.解析().子命令(_known_sub, "")
    rest = list(sys.argv[3:])

    # 2026-12-13（core-argv-side-parsers）：这三条以前是 task 自己的第三份 sys.argv 扫描
    # （只看 argv[3:]），`_pos()` 会把旗标的值当位置参数（`task submit --name x` 里 x 被当文件），
    # `_has("--n")` 连别人的值命中都算。名字与调用点一字未改，实现换成唯一解析入口。
    def _flag(name):
        return _VP.取值(_argname(name), "") or ""

    def _pos():
        got = _VP.解析().位置(起点=3)
        return got[0] if got else ""

    # ── 2026-12-10（节点 18c1995f）：任务即进程 ───────────────────────────────────
    # 外部把计划写成 工具\界面反射\任务\<task_id>\plan.json，脊髓只读它、按 seq 逐步驱动，
    # 每步落一行 steps.jsonl + 一条完整回执进 receipt.jsonl。三件套与 运行\任务\ 的 job
    # 语义（submit/resume/signal）**完全分开**：那边一字不动，这边只加子命令。
    # 边界：脊髓不写 plan.json、不改 plan.json、不生成计划、不替人判断某步该不该做。
    def _has(nm):
        """switches 一律按"真旗标"判：只认 `--nm` 自己出现，不再被别的旗标的值命中。"""
        return _VP.有(_argname(nm))

    def _book_ready(tid):
        """任务目录里有没有 plan.json —— 有才走任务簿视图，没有就回落 GET /job。"""
        try:
            import 任务簿 as _B
            return bool(tid) and os.path.exists(_B.plan_path(tid))
        except Exception:
            return False

    def _book_fail(e):
        reason = getattr(e, "reason", "") or "taskbook_error"
        rc = int(getattr(e, "rc", 2) or 2)
        msg = getattr(e, "msg", "") or str(e)[:300]
        return rc, json.dumps({"ok": False, "reason": reason, "why": msg}, ensure_ascii=False)

    def _who():
        return _flag("--owner") or os.environ.get("DSH_SESSION_ID", "") or ""

    if sub == "submit":
        f = _pos()
        if not f or not os.path.exists(f):
            # 2026-12-13：改前这里用 `error` 字段、没有 reason/state/usage（rc=2 与别处同，
            # 但字段名与文案模板另起一套）。现在与所有缺参同一个形状。
            return 2, json.dumps(_VP.缺参(
                "task", ["steps.json"], "task submit 要给 steps.json 路径",
                "python 脊髓统.py task submit <steps.json> [--task <id>] [--owner <who>]",
                _VERB_ARGS.get("task"))[1], ensure_ascii=False)
        with open(f, encoding="utf-8") as fp:
            steps = json.load(fp)
        body = {"steps": steps, "task_id": _flag("--task") or "",
                "name": _flag("--name") or os.path.basename(f)}
        # 2026-12-08（节点 4ebc9ba6）：owner / parent / 配额随提交走。
        # owner 显式给了才允许并发（同一 owner 仍只跑 1 个）；配额不给就是不限。
        for _k, _dst in (("--owner", "owner"), ("--parent", "parent")):
            _v = _flag(_k)
            if _v:
                body[_dst] = _v
        _q = {}
        for _k, _dst in (("--max-steps", "max_steps"), ("--max-seconds", "max_seconds")):
            _v = _flag(_k)
            if _v:
                _q[_dst] = _v
        if _q:
            body["quota"] = _q
        code, r = _svc_call("/job", body, timeout=30)
        return (0 if r.get("ok") else 1), json.dumps(_brief(r, code), ensure_ascii=False)
    if sub in ("status", "show", "get"):
        tid = _pos()
        # 2026-12-10（节点 18c1995f）：双店派发。任务目录里有 plan.json → 任务簿视图（三件套）；
        # 没有 → 原样回落 GET /job（_测试_任务断点_20261207.py 锁的就是那条旧视图，一个字都不改）。
        if _book_ready(tid):
            try:
                import 任务簿 as _B
                r = _B.status(tid, full=has("--full"))
            except Exception as e:
                return _book_fail(e)
            return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
        code, r = _svc_call(("/job/" + tid) if tid else "/jobs", timeout=30)
        if has("--full"):
            return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
        return (0 if r.get("ok") else 1), json.dumps(_brief(r, code, tid), ensure_ascii=False)
    if sub == "resume":
        tid = _pos()
        if not tid:
            return 2, json.dumps(_VP.缺参(
                "task", ["task_id"], "task resume 要给 task_id",
                "python 脊髓统.py task resume <task_id>", _VERB_ARGS.get("task"))[1],
                ensure_ascii=False)
        code, r = _svc_call("/job/%s/resume" % tid, {}, timeout=30)
        return (0 if r.get("ok") else 1), json.dumps(_brief(r, code), ensure_ascii=False)
    if sub == "signal":
        # task signal <task_id> pause|kill|degrade —— 控制面往 运行\任务\<id>\signal 投一个信号
        argv = _VP.解析().位置(起点=3)          # 2026-12-13：位置参数统一从解析入口取
        if len(argv) < 2:
            return 2, json.dumps(_VP.缺参(
                "task", ["task_id", "signal"], "用法：task signal <task_id> pause|kill|degrade",
                "python 脊髓统.py task signal <task_id> pause|kill|degrade",
                _VERB_ARGS.get("task"))[1], ensure_ascii=False)
        tid, sig = argv[0], argv[1].lower()
        code, r = _svc_call("/job/%s/signal" % tid, {"signal": sig}, timeout=30)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
    # ── 2026-12-10（节点 18c1995f）：start / step / list / close ──────────────────
    # ── 2026-12-10（节点 069e1114）：--hud 只多起一个独立浮标进程，不碰任务簿与回执 ──
    def _spawn_hud(tid):
        """拉起 eye-test\\hud_cursor.py（pythonw、DETACHED、不占控制台）。

        只起进程：不写回执、不改任务簿、不和任务共命运 —— HUD 被 taskkill 掉，任务照跑。
        2026-12-10（节点 069e1114，v3+v4+v5）：目标从 hud\\hud.py（已弃用）换成
        eye-test\\hud_cursor.py。hud.py 留在原地不删、也不许被这里拉起。
        """
        try:
            import 任务簿 as _B
            root = _B._root()
        except Exception:
            root = os.path.join(HERE, "任务")
        # 2026-12-10（节点 069e1114，v6 修）：HUD 读的是「步执行」侧的 progress.jsonl，
        # 它在 运行\任务\<tid>\（任务.py 的 TASK_ROOT），不是任务簿的 工具\界面反射\任务\。
        # 之前把任务簿 root 传下去，HUD 去任务簿目录找 progress.jsonl，永远读到 0 行。
        _run_root = os.path.abspath(os.path.join(HERE, "..", "..", "运行", "任务"))
        if os.path.isdir(_run_root):
            root = _run_root
        # 2026-12-10（节点 069e1114，v6 修）：原来是 "..","..",".." → 指到 D:\eye-test\hud_cursor.py，
        # 文件不存在，_spawn_hud 每次静默 return None：--hud 拉了等于没拉（验收里 hid=0 全挂在这）。
        # 2026-12-12：两个浮标一起挂（cursor 画光标、frame 画窗口边框）。各自 try/except——
        # 一个起不来不连累另一个，两个都起不来也只是没有浮标，task 照跑。
        exe = sys.executable
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(cand):
            exe = cand                      # python.exe 会闪一下控制台
        # 加速通道（2026-12-13，节点 373c5928）：frame 这个浮标读事件流，顺手把**本账本
        # 对应**的管道名显式传下去 —— HUD 起来就优先收管道，收不到仍退回 tail 文件。
        # 传名字而不靠 HUD 自己推导：两边 cwd 不同，推导在某些跑法下会算出别的域。
        try:
            _pn = _ev_mod().pipe_name()
            _pipe_args = ["--pipe", _pn or "off"]
        except Exception:
            _pipe_args = []
        pids = {}
        for _key, _fname, _extra in (
                ("cursor", "hud_cursor.py", ["--root", root, "--task-id", tid]),
                ("frame", "hud_frame.py", _pipe_args)):
            _pid = None
            try:
                _f = os.path.abspath(os.path.join(HERE, "..", "..", "eye-test", _fname))
                if os.path.exists(_f):
                    _p = subprocess.Popen([exe, _f] + _extra,
                                          cwd=HERE, close_fds=True,
                                          creationflags=0x00000008 | 0x08000000,
                                          stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
                    _pid = _p.pid
            except Exception:
                _pid = None                 # 一个起不来不许连累另一个
            pids[_key] = _pid
        return pids if any(pids.values()) else None

    if sub == "start":
        tid = _pos()
        if not tid:
            return 2, json.dumps({"ok": False, "reason": "bad_args",
                                  "why": "用法：task start <task_id>（plan.json 先由外部写到 "
                                         "工具\\界面反射\\任务\\<task_id>\\plan.json，脊髓不生成计划）"},
                                 ensure_ascii=False)
        try:
            import 任务簿 as _B
            r = _B.start(tid, owner=_who())
        except Exception as e:
            return _book_fail(e)
        # 2026-12-10（节点 069e1114）：不带 --hud 时下面两行一行都不走，
        # 返回值、回执、任务状态与改动前逐字节一致。
        if _has("--hud"):
            _spawn_hud(tid)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
    if sub == "step":
        tid = _pos()
        if not tid:
            return 2, json.dumps({"ok": False, "reason": "bad_args",
                                  "why": "用法：task step <task_id> [--n N]（只推进下一步，失败就停在原地）"},
                                 ensure_ascii=False)
        _nraw = _flag("--n")
        try:
            _n = int(_nraw) if _nraw else 1
        except (TypeError, ValueError):
            return 2, json.dumps({"ok": False, "reason": "bad_args",
                                  "why": "--n 要给整数：%r" % (_nraw,)}, ensure_ascii=False)
        try:
            import 任务簿 as _B
            r = _B.step(tid, n=_n)
        except Exception as e:
            return _book_fail(e)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
    if sub in ("list", "ls"):
        try:
            import 任务簿 as _B
            r = _B.list_tasks(include_closed=_has("--all"), full=has("--full"))
        except Exception as e:
            return _book_fail(e)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
    if sub == "close":
        tid = _pos()
        if not tid:
            return 2, json.dumps({"ok": False, "reason": "bad_args",
                                  "why": "用法：task close <task_id> [--note 一句话] [--undo]"},
                                 ensure_ascii=False)
        try:
            import 任务簿 as _B
            r = _B.close(tid, note=_flag("--note"), owner=_who(), undo=_has("--undo"))
        except Exception as e:
            return _book_fail(e)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)
    return 2, json.dumps(_VP.用法错(
        "task", ("task 没有子命令 %r" % (sub,)) if sub else "task 要给一个子命令（默认没有）",
        "task submit <steps.json> [--task <id>] [--owner O] [--parent P] [--max-steps N] "
        "[--max-seconds S] | task status [<id>] | task resume <id> | "
        "task signal <id> pause|kill|degrade | task start <id> | task step <id> [--n N] | "
        "task list [--all] [--full] | task close <id> [--note 一句话] [--undo]",
        _VERB_ARGS.get("task"), reason="unknown_sub")[1], ensure_ascii=False)


# 2026-12-08（节点 4ebc9ba6）：ps —— 一眼看现在在跑什么。
# 特意做成「输出就是一个 JSON 数组」：没有活任务时打 []，让调用方（和判定）不用解析外层包装。
# 服务在就走 GET /ps（它带本服务内存里的 in_flight），服务不在就直读 运行\任务\* 的 task.json
# （同一份数据源，ps 不该因为 8811 挂了就答不了）。
_PS_FIELDS = ("task_id", "status", "pid", "pid_alive", "owner", "parent",
              "kill_reason", "quota", "started_at", "ended_at", "steps")


def ps_cmd():
    """ps [--all] [--full] [--receipt]：默认只回 running（真在跑、pid 活着或刚起的）。

    2026-12-08（review-2 m2）：paused / zombie / done / failed / interrupted 都是终态或半终态，
    默认列表里不再混进来——判 1 要的是「全部跑完 spine ps 是空数组」，判 8 的对拍走 --all。

    2026-12-08（节点 e4bdc0d8，补现存漂移）：ps 早就进了 _VERBS_QUICK / main 分发，但 指标.VERBS、
    schema.verbs、契约测试.VERB_ARGS 三处都没有它。补清单不能让 ps 的交付形态（裸数组）变掉，
    所以新增可选 --receipt：带它才回对象 {ok,verb,rows,source} 走统一回执，不带就还是数组。
    """
    _as_receipt = has("--receipt")
    all_ = has("--all")
    code, r = _svc_call("/ps" + ("?all=1" if all_ else ""), None, timeout=30)
    if code == 0 or not isinstance(r, dict) or not r.get("ok"):
        try:
            import 任务 as T
            rows = T.ps_rows(all_=all_)
            if _as_receipt:
                return 0, json.dumps({"ok": True, "verb": "ps", "rows": rows, "source": "local"},
                                     ensure_ascii=False)
            return 0, json.dumps(rows, ensure_ascii=False)
        except Exception as e:
            return 1, json.dumps({"ok": False, "error": "服务与本地都读不到：%s" % e}, ensure_ascii=False)
    if has("--full"):
        return 0, json.dumps(r, ensure_ascii=False)
    rows = r.get("rows") or []
    brief = [{k: x.get(k) for k in _PS_FIELDS if k in x} for x in rows]
    if _as_receipt:
        brief = {"ok": bool(r.get("ok")), "verb": "ps", "rows": brief, "source": "service"}
    return (0 if r.get("ok") else 1), json.dumps(brief, ensure_ascii=False)


# ==== mem：任务工作记忆（2026-12-08 节点 50989bb3）====
# scratch.jsonl 在 运行\任务\<id>\ 下，只追加、可换页；CLI 只是薄调用：
#   写 → POST /mem（服务侧落盘，与 /ps 同一套 token）；服务不在就退本地 任务.mem_write。
#   读 → GET /mem；服务不在就退本地 任务.mem_read。
# 退出码：0 成功；2 拒写（refused=judgement_not_allowed / scratch_full / …）；1 其它失败。


def _svc_post_auth(path, body, timeout=30):
    """带 token 的 POST，返回 (code, dict)；连不上回 (0, {...})。写接口一律走这条。"""
    import urllib.request as _urq, urllib.error as _ure
    url = "http://127.0.0.1:8811" + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = _urq.Request(url, data=data, headers={"Content-Type": "application/json",
                                                "Accept": "application/json"})
    _tk = _svc_token()
    if _tk:
        req.add_header("Authorization", "Bearer " + _tk)
    try:
        with _urq.urlopen(req, timeout=timeout) as f:
            return int(getattr(f, "status", 200) or 200), json.loads(f.read().decode("utf-8") or "{}")
    except _ure.HTTPError as e:
        try:
            return int(e.code), json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return int(e.code), {"ok": False, "error": "HTTP %s" % e.code}
    except Exception as e:
        return 0, {"ok": False, "error": "连不上 8811：%s" % e}


def _mem_value(raw):
    """--value 给的是 JSON 就按 JSON 存（对象/数组/数字/布尔），否则原样当字符串。"""
    s = raw if raw is not None else ""
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return s


def _mem_local_write(tid, body):
    import 任务 as T
    try:
        return T.mem_write(tid, body.get("key"), body.get("value"),
                           kind=body.get("kind") or "obs", src=body.get("src") or "verb")
    except T.ScratchRefused as e:
        return {"ok": False, "refused": getattr(e, "reason", ""), "why": getattr(e, "why", "")}


def _mem_keys_payload(tid, r):
    """--keys 的回执形状：keys 大了就折成 keys_head（前 20 个），别把几百个 key 甩进上下文。

    review m3：旧写法 --keys 直接把整个 keys 视图写进回执，250 个 key ≈ 5.6KB，会把回执预算撑破。
    小任务（≤1200B）照旧给全量 keys；大的给 keys_head + keys_omitted + keys_n，要全量走 --full。
    """
    kv = r.get("keys") or {}
    n = int(r.get("keys_n") or len(kv))
    out = {"ok": True, "verb": "mem", "task_id": tid, "cursor": r.get("cursor"),
           "keys_n": n, "source": r.get("source") or "service"}
    blob = json.dumps(kv, ensure_ascii=False)
    if len(blob.encode("utf-8")) <= 1200:
        out["keys"] = kv
    else:
        head = dict(list(kv.items())[:20])
        out["keys_head"] = head
        out["keys_omitted"] = max(0, n - len(head))
        out["full_hint"] = "keys %d 项（%dB）：--full 取全量（折到文件）" % (n, len(blob.encode("utf-8")))
    return out


def mem_cmd():
    """mem --task <id> [--write --key K --value V [--kind obs|instr] [--src verb|human]]
       | [--since N] [--limit N] [--full] [--keys] [--cursor] [--stats]

    2026-12-08（节点 50989bb3）：任务工作记忆。语义（spec）：
      - 只存观测与指令，不存判断：key/value 命中判断词 → 拒写（退出码 2，refused:judgement_not_allowed）；
      - 追加写，游标单调（seq）；--since 只回游标之后的条目；
      - 超 200 条观测或 64KB 换页：整页 150 条压成一行 kind:rollup，原文进 scratch-<n>.jsonl.z；
      - 单任务 ≤1MB（磁盘字节），换页后仍超 → 拒写 scratch_full（不静默丢）；
      - 读默认只给摘要与游标（items 空）；要行加 --full，要 key 视图加 --keys。
    """
    tid = str(arg("--task", "") or "").strip()
    if not tid:
        # 2026-12-13：改前这里 `error` + 没有 reason，与 task submit 同一类但字段又不一样。
        return 2, json.dumps(_VP.缺参(
            "mem", ["task"], "要给 --task <id>（scratch 按任务落盘）",
            "python 脊髓统.py mem --task <任务id> [--stats|--write --key K --value V]",
            _VERB_ARGS.get("mem"))[1], ensure_ascii=False)

    # 写：--write 显式给；或最自然的 --key K --value V（少一个开关就少一次误读）
    if has("--write") or (arg("--key", None) is not None and arg("--value", None) is not None):
        body = {"task": tid, "key": arg("--key", ""), "value": _mem_value(arg("--value", "")),
                "kind": str(arg("--kind", "obs") or "obs"), "src": str(arg("--src", "verb") or "verb")}
        code, r = _svc_post_auth("/mem", body, timeout=30)
        # 2026-12-11（fix-core-4）：服务侧 /mem 路由缺失时，8811 的回退分支会拿 HTTP 200 回一份
        # 「没有这个界面：」——那不是 mem 回执。判据从「连不上（code==0）」放宽成「没拿到 mem 形状的
        # 回执」：既没 ok 真值、也没 refused 判词，就当服务没答上来，退本地 任务.mem_write
        # （与读路径「服务答不上就直读本地」同口径；服务真拒写时 refused 在，照旧原样透出）。
        _svc_answered = bool(isinstance(r, dict) and (r.get("ok") or r.get("refused")))
        if code == 0 or not _svc_answered:
            r = _mem_local_write(tid, body)
            code = 200 if isinstance(r, dict) and r.get("ok") else 4
        r = dict(r or {})
        r.setdefault("verb", "mem")
        if r.get("refused"):
            return 2, json.dumps(r, ensure_ascii=False)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)

    if has("--stats") or has("--cursor"):
        code, r = _svc_get_raw("/mem?task=%s&stats=1" % tid, timeout=20)
        if not (code == 200 and isinstance(r, dict) and r.get("ok")):
            import 任务 as T
            try:
                r = T.mem_stats(tid)
            except Exception as e:
                return 1, json.dumps({"ok": False, "verb": "mem", "error": "本地也只读不到：%r" % (e,)},
                                     ensure_ascii=False)
        r.setdefault("verb", "mem")
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)

    qs = ["task=" + tid]
    if arg("--since", None) is not None:
        qs.append("since=%s" % str(arg("--since", "0")).strip())
    if arg("--limit", None) is not None:
        qs.append("limit=%s" % str(arg("--limit", "0")).strip())
    if has("--full"):
        qs.append("full=1")
    if has("--keys"):
        # review m3：--keys 不再顺带 full=1——key 视图本身很小，全量行才是 MB 级的那个。
        qs.append("keys=1")
    code, r = _svc_get_raw("/mem?" + "&".join(qs), timeout=20)
    if code == 200 and isinstance(r, dict) and r.get("ok"):
        r.setdefault("verb", "mem")
        r.setdefault("source", "service")
        if has("--keys"):
            r["source"] = "service"
            r = _mem_keys_payload(tid, r)
        return 0, json.dumps(r, ensure_ascii=False)
    # 服务没答上来 → 直读本地（与 /ps 的退化口径一致：同一份数据源，不该因 8811 挂了答不了）
    import 任务 as T
    try:
        loc = T.mem_read(tid, since=(int(str(arg("--since", "0"))) if arg("--since", None) is not None else None),
                         limit=int(str(arg("--limit", "0") or 0)), full=bool(has("--full")),
                         keys=bool(has("--keys")))
    except Exception as e:
        return 1, json.dumps({"ok": False, "verb": "mem", "error": "服务与本地都读不到：%r" % (e,)},
                             ensure_ascii=False)
    if has("--keys"):
        loc["source"] = "local"
        loc = _mem_keys_payload(tid, loc)
    loc["verb"] = "mem"
    loc["source"] = "local"
    loc["service_error"] = "服务读不到 /mem：HTTP %s %s" % (code, str(r)[:160])
    return (0 if loc.get("ok") else 1), json.dumps(loc, ensure_ascii=False)


# ==== sense：感官总线（2026-12-08 节点 e4bdc0d8） ====
_SENSE_KINDS = ("win", "uia", "screen", "clip", "file", "error")
# token 文件顺序与 本地鉴权.token() 完全一致（现读现取、不缓存：服务每次启动换 token）
_SENSE_TOKEN_FILES = ("spine-token.txt", "服务token.txt")


def _svc_token(paths=None):
    for _p in (paths if paths else [os.path.join(HERE, _n) for _n in _SENSE_TOKEN_FILES]):
        try:
            with open(_p, "r", encoding="utf-8") as _f:
                _t = _f.read().strip()
            if _t:
                return _t
        except OSError:
            pass
    return ""


def _svc_get_raw(path, timeout=20, host="127.0.0.1", port=8811, token_paths=None):
    """到 127.0.0.1:8811 的一次性 GET，返回 (code, dict)，语义与 _svc_call 相同。

    为什么不复用 _svc_call：判定4 量的是「调用方真实路径」的一次冷启动；urllib.request 及其
    依赖链（email/http.client/ssl）导入约 45ms，占 p95 的两成。服务端 `_send` 总是带
    Content-Length、不开 chunked，HTTP/1.0 语义下连接关即结束，裸 socket 读到底即可。
    认证照旧：token 文件在就带 `Authorization: Bearer`（与 本地鉴权 的补丁同一套文件、同一条规则）。
    """
    import _socket as _sock   # 不用 socket.py：它还要拉 selectors/select，多 ~4ms
    head = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nAccept: application/json\r\n"
            "Connection: close\r\n" % (path, host, port))
    _tk = _svc_token(token_paths)
    if _tk:
        head += "Authorization: Bearer %s\r\n" % _tk
    head += "\r\n"
    try:
        _s = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
        _s.settimeout(timeout)
        _s.connect((host, port))
    except OSError as e:
        return 0, {"ok": False, "error": "连不上 8811：%r" % (e,)}
    _buf = b""
    try:
        _s.sendall(head.encode("latin-1"))
        while True:
            _b = _s.recv(65536)
            if not _b:
                break
            _buf += _b
    except OSError as e:
        return 0, {"ok": False, "error": "8811 读不动：%r" % (e,)}
    finally:
        try:
            _s.close()
        except OSError:
            pass
    _hdr, _sep, _body = _buf.partition(b"\r\n\r\n")
    try:
        code = int(_hdr.split(b" ")[1])
    except (IndexError, ValueError):
        return 0, {"ok": False, "error": "回执不是 HTTP：%r" % (_buf[:120],)}
    if b"transfer-encoding: chunked" in _hdr.lower():
        _out, _rest = b"", _body
        while True:
            _ln, _, _rest = _rest.partition(b"\r\n")
            try:
                _n = int(_ln.split(b";")[0], 16)
            except ValueError:
                return 0, {"ok": False, "error": "chunked 回执坏在长度行：%r" % (_ln[:60],)}
            if _n == 0:
                break
            _out += _rest[:_n]
            _rest = _rest[_n + 2:]
        _body = _out
    try:
        return code, json.loads(_body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return code, {"ok": False, "error": "回执不是 JSON：%r" % (_body[:120],)}


def _sense_local_query(since, kinds, limit, full):
    """服务不可达时的退路：只读 ring.jsonl 自己算。返回 (ok, payload)。

    只读——不 import 感官（那会起采样线程，两个进程抢同一份环形文件，谁都看不全）。
    """
    import os as _os
    base = _os.path.dirname(_os.path.dirname(HERE))
    ring = _os.environ.get("SPINE_SENSE_RING") or _os.path.join(base, "运行", "感官", "ring.jsonl")
    evs, bad, oldest = [], 0, None
    try:
        with open(ring, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    bad += 1
                    continue
                seq = e.get("seq")
                if not isinstance(seq, int):
                    continue
                if oldest is None or seq < oldest:
                    oldest = seq
                evs.append(e)
    except FileNotFoundError:
        return True, {"ok": True, "source": "ring", "ring": ring, "cursor": None, "since": since,
                      "truncated": False, "events": [], "count": 0, "counts": {},
                      "oldest": None, "bad_lines": 0,
                      "why": "ring.jsonl 还不存在：服务没跑过，感官没采过样"}
    except Exception as e:
        return False, {"ok": False, "source": "ring", "ring": ring, "error": "ring 读不动：%r" % (e,)}
    evs.sort(key=lambda x: x["seq"])
    cur = evs[-1]["seq"] if evs else None
    sel = evs
    if since is not None:
        sel = [e for e in sel if e["seq"] > since]
    if kinds:
        ks = set(kinds)
        sel = [e for e in sel if e.get("kind") in ks]
    total = len(sel)
    # 2026-12-08（review-2 m3）：与 感官.query 同一条判据——`since=0`/不给 = 从头取当前窗口，不是回退，
    # 所以不报 truncated；只有具体游标早于保留窗（since>0 且 since<oldest-1）才截断。
    # 说法只有一处：交接\脊髓-一句话上手.md「保留窗与去重」那条。
    truncated = bool(since is not None and since > 0 and oldest is not None and since < oldest - 1)
    if limit and total > limit:
        sel = sel[:limit]
    counts = {}
    for e in sel:
        counts[e.get("kind") or "?"] = counts.get(e.get("kind") or "?", 0) + 1
    payload = {"ok": True, "source": "ring", "ring": ring, "cursor": cur, "since": since,
               "count": total, "counts": counts, "truncated": truncated, "oldest": oldest,
               "bad_lines": bad, "has_more": total > len(sel)}
    if full:
        payload["events"] = sel
    else:
        payload["keys"] = [{"seq": e["seq"], "t": e.get("t"), "kind": e.get("kind"),
                            "key": e.get("key"), "change": e.get("change")} for e in sel]
    return True, payload


def sense_cmd():
    """sense [--since N] [--kinds win,uia,...] [--limit N] [--cursor] [--full]

    2026-12-08（节点 e4bdc0d8）：感官总线的读入口。语义（spec）：游标单调只增；since 早于保留窗口
    时回 truncated=true 而不是假装无变化；取数失败会产生 kind=error 的事件，不会被静默跳过。

    - 默认回摘要（cursor/since/count/truncated/counts）；--full 才给 events 全量。
    - --cursor 只取游标与保留窗口（最便宜的探活）。
    - 服务不可达**退化只读 ring.jsonl** 并标 source:"ring"。绝不在这里起采样线程。
    """
    since_raw = arg("--since", None)
    since = None
    if since_raw is not None:
        try:
            since = int(str(since_raw).strip())
        except Exception:
            return 1, json.dumps({"ok": False, "error": "--since 要整数，给的是 %r" % (since_raw,)}, ensure_ascii=False)
    kinds = [k.strip() for k in str(arg("--kinds", "") or "").split(",") if k.strip()]
    bad = [k for k in kinds if k not in _SENSE_KINDS]
    if bad:
        return 1, json.dumps({"ok": False, "error": "--kinds 里有未知源：%s（可用：%s）"
                              % (",".join(bad), ",".join(_SENSE_KINDS))}, ensure_ascii=False)
    try:
        limit = int(str(arg("--limit", "0") or 0))
    except Exception:
        limit = 0
    full = has("--full")
    cursor_only = has("--cursor")

    base = "/sense/cursor" if cursor_only else "/sense"
    qs = []
    if not cursor_only:
        if since is not None:
            qs.append("since=%d" % since)
        if kinds:
            qs.append("kinds=" + ",".join(kinds))
        if limit:
            qs.append("limit=%d" % limit)
        if full:
            qs.append("full=1")
    path = base + (("?" + "&".join(qs)) if qs else "")

    # 2026-12-08（e4bdc0d8 判定4）：这里不走 urllib/本地鉴权——_svc_get_raw 自己带 Bearer（见上）。
    code, r = _svc_get_raw(path, timeout=20)
    if code == 200 and isinstance(r, dict) and r.get("ok"):
        r.setdefault("source", "service")
        return 0, json.dumps(r, ensure_ascii=False)
    # 服务没答上来（没启动/端口不通/401）→ 退到只读 ring，并在回执里写清为什么。
    ok, payload = _sense_local_query(since, kinds, limit, full)
    payload["service_error"] = ("服务读不到 %s：HTTP %s %s"
                                % (path, code, str(r)[:200]))[:300]
    return (0 if ok else 1), json.dumps(payload, ensure_ascii=False)


def _lease_http(path, body, op):
    """到服务要一次 /lease*：返回 (code, dict)。连不上就 code=0，由调用方决定退不退本地文件。

    lease 是低频操作（抢窗/释放/查询），不值得像 sense 那样裸 socket 抠 4ms；这里用 urllib。
    """
    import urllib.request
    import urllib.error
    url = "http://127.0.0.1:8811" + path
    _tk = ""
    try:
        _tk = _svc_token() or ""
    except Exception:
        _tk = ""
    try:
        if op == "list":
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
        else:
            req = urllib.request.Request(
                url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Accept": "application/json"})
        if _tk:
            req.add_header("Authorization", "Bearer " + _tk)
        with urllib.request.urlopen(req, timeout=15) as r:
            return int(getattr(r, "status", 200) or 200), json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return int(e.code), json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return int(e.code), {"ok": False, "error": "HTTP %d 回执不是 JSON" % int(e.code)}
    except Exception as e:
        return 0, {"ok": False, "error": "连不上 8811：%r" % (e,)}


def lease_cmd():
    """2026-12-09（节点 1b13efe7）：lease acquire|release|list|renew —— 窗口级独占租约。

    为什么不直接改 运行\\租约.json：**一份真值只能有一个写者**。原子替换只保证文件不半截，
    不保证不丢更新——两个进程各自 read-modify-write 同一份表，后写的会把先写的租约抹掉。
    所以这条命令走服务的 /lease*（服务是唯一写者）；只有服务连不上时才退到本地文件，
    并在回执里写 source=file_fallback + lease_warn（读的人知道这份写可能被并发覆盖）。
    """
    op = str(arg("--op") or "list").strip().lower()
    if op in ("ls", "query", "show"):
        op = "list"
    if op not in ("acquire", "release", "list", "renew"):
        # 2026-12-13：改前 reason=bad_op + 只有 why（同一类"取值不认识"在 plan/task/macro 里
        # 又各写一套）。现在统一 用法错 形状，bad_op 作为取值错误名保留。
        _b = _VP.用法错("lease", "op 只认 acquire|release|list|renew（默认 list，给的是 %r）" % op,
                        "lease --op acquire|release|list|renew --window <标题> [--owner <who>]",
                        _VERB_ARGS.get("lease"), reason="bad_op")[1]
        _b["op"] = op
        return 2, json.dumps(_b, ensure_ascii=False)
    lid = str(arg("--lease-id") or "").strip()
    win = str(arg("--window") or "").strip()
    owner = str(arg("--owner") or os.environ.get("SPINE_OWNER") or ("spine-%d" % os.getpid())).strip()
    task = str(arg("--task") or "").strip()
    ttl = arg("--ttl")
    force = has("--force") or has("--takeover")
    body = {"owner": owner, "window": win, "lease_id": lid, "task": task, "ttl": ttl, "force": force}
    path = "/lease" if op == "list" else "/lease/" + op
    code, r = _lease_http(path, body, op)
    src = "service"
    if code == 0 or code in (404, 501) or (code == 500 and isinstance(r, dict) and "租约模块未加载" in str(r.get("error") or "")):
        # 服务不在/租约模块没加载 → 退本地文件；这一步是降级，明确写出来，不假装一样稳。
        src = "file_fallback"
        try:
            import 租约 as _L
            if op == "acquire":
                r = _L.acquire(owner, win, ttl, force=force, task=task, pid=os.getpid())
            elif op == "release":
                r = _L.release(lid)
            elif op == "renew":
                r = _L.renew(lid, ttl)
            else:
                r = _L.listing()
        except Exception as e:
            return 1, json.dumps({"ok": False, "reason": "lease_unavailable",
                                  "error": "租约模块不可用：%r" % (e,)[:200],
                                  "why": "服务连不上、本地 租约.py 也 import 不了；此时动作侧会按「无租约」继续"},
                                 ensure_ascii=False)
        r["lease_warn"] = ("服务不可用，已退到本地租约文件（本地写与服务的写可能互相覆盖："
                           "先起 8811 再做并发抢窗）")
    out = dict(r) if isinstance(r, dict) else {"ok": False, "error": "回执不是 dict"}
    out.setdefault("op", op)
    out["source"] = src
    if op == "acquire" and not out.get("ok") and out.get("reason") is None:
        out["reason"] = "lease_failed"
    # 2026-12-13：lease_denied 是锁类 → 统一 6（原来 7，与提权闸撞号）。
    rc = 0 if out.get("ok") else _锁.退出码(out)
    return rc, json.dumps(out, ensure_ascii=False)


_LEASE_VERBS = frozenset(OWNER_MOVING) | {"msg", "settext", "arc", "seq",
                                          "focus", "focus_input", "maximize_active"}
_LEASE_OK = {}      # 本次放行时的租约信息（回执里可参考；不改任何既有字段）


def _lease_precheck(cmd):
    """动作前的租约校验（2026-12-09 节点 1b13efe7）。

    **只在显式给了 --lease-id 时生效**：老调用方一个字都不用改，给了就等于声明自己是那扇窗的
    持有者。放在句柄解析与窗口归属守卫之前——被拒时鼠标一格没动、连句柄都没读。
    降级：租约模块 import 不了 / 校验抛异常 → 放行（租约是加在既有行为之上的一层，
    它坏掉不该把动作全挂）。
    """
    if cmd not in _LEASE_VERBS:
        return None
    lid = str(arg("--lease-id") or "").strip()
    if not lid:
        return None
    try:
        import 租约 as _L
    except Exception:
        return None
    win = str(arg("--window") or "").strip()
    try:
        ok, info = _L.check(lid, win or None)
    except Exception:
        return None
    if ok:
        _LEASE_OK.clear()
        _LEASE_OK.update(info or {})
        return None
    out = dict(info)
    out["verb"] = cmd
    return 7, json.dumps(out, ensure_ascii=False)


# ==== 2026-12-09（节点 b37afe1a）：可读 / 可审计 / 可声明的一层壳 ====
# 三层分工，任何一条都不改动词行为：
#   策略.json     —— 人写的声明。只有 max_jobs 真生效（反射服务读它定并发上限），
#                    其余四项只登记、不接线（回执里 effective 一律报代码现值）。
#   能力清单.json —— 从 脊髓统._main_impl 的分发表 + 能力表.py 生成的登记表（verbs --json --write）。
#   os status     —— 只聚合服务已经算好的数（/health、/healthz、/capabilities），
#                    服务不在就回 service_down，**不编数字**。
_POLICY_FILE = os.path.join(HERE, "策略.json")
_CAPS_FILE = os.path.join(HERE, "能力清单.json")
_HELP_WORDS = ("--help", "-h", "help", "?")


def _cap_line_map():
    """能力表.py 里每条 `_r("verb"` 的行号，供 source 字段用。读不到就空表（source 退成 ast 行号）。"""
    out = {}
    try:
        with open(os.path.join(HERE, "能力表.py"), "r", encoding="utf-8") as f:
            for i, ln in enumerate(f, 1):
                m = re.match(r'\s*_r\(\s*"([a-z_\-]+)"', ln)
                if m and m.group(1) not in out:
                    out[m.group(1)] = i
    except OSError:
        pass
    return out


def _caps_scan():
    """真实注册表扫描：ast 解析 `_main_impl` 里 `if cmd == "x"` / `if cmd in ("a","b")` 的字面量。

    为什么这么扫：动词表以前只有 _VERBS_QUICK（手抄常量，与真实分发会漂）。这里读的是**分发链本身**，
    新加一个 `if cmd == "x"` 就自动出现在清单里。只认 `cmd` 在左边、单运算符的 Compare——
    `if cmd == "a" and has("--b")` 这类复合条件是 BoolOp，天然被排除（那种分支不是动词入口）。
    danger/reads/writes 从 能力表.py 取；能力表没登记的按 state 保守登记（不假装只读）。
    DANGER_WORDS（恢复.py）只用来在 note 里记一笔「命中哪个危险词」，不改 danger_level：
    2026-12-09 fix-1（M6）删掉了原来的「命中且登记成 read → 升 elevated」分支——52 行登记表上命中的
    4 条（ops/msg/learn/key）本就非只读，那段从未触发（空转）；而且它会**掩盖登记错误**：真把一条
    危险动词登记成 read 时，代码悄悄改等级，判 4 就看不到该修的登记行。现在登记成 read 就照 read 报，
    命中词只留在 note 里，判 4 会因此 red 出来。
    """
    import ast
    with open(os.path.join(HERE, "脊髓统.py"), "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    fn = None
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name == "_main_impl":
            fn = n
            break
    if fn is None:
        raise RuntimeError("脊髓统.py 里找不到 _main_impl")
    found = []
    for st in fn.body:
        if not isinstance(st, ast.If) or not isinstance(st.test, ast.Compare):
            continue
        t = st.test
        if not (isinstance(t.left, ast.Name) and t.left.id == "cmd" and len(t.ops) == 1):
            continue
        rhs = t.comparators[0]
        names = []
        if isinstance(t.ops[0], ast.Eq) and isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
            names = [rhs.value]
        elif isinstance(t.ops[0], ast.In) and isinstance(rhs, (ast.Tuple, ast.List)):
            names = [e.value for e in rhs.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        for v in names:
            if v.startswith("-") or v in _HELP_WORDS:
                continue
            found.append((v, st.lineno))
    # 2026-12-11 fix-core-1（B3）：扫描结果不再自成一派，而是**校验**顶部 _VERB_TABLE 的 dispatch 标记。
    # 以前这里和 _VERBS_QUICK 各维护一份，于是 7 个动词分发了却不在清单里、谁也不报错。
    # 现在：分发表加了动词却没填表（或表里填了分发表没有的）→ 当场抛错并列差异，
    # verbs / os status 会带着这句话红出来，而不是继续输出一份「看起来对」的清单。
    _scanned, _seen0 = [], set()
    for _v0, _ln0 in found:
        if _v0 not in _seen0:
            _seen0.add(_v0)
            _scanned.append(_v0)
    _miss = sorted(set(_scanned) - set(_VERB_DISPATCH))
    _extra = sorted(set(_VERB_DISPATCH) - set(_scanned))
    if _miss or _extra:
        raise RuntimeError("_VERB_TABLE 与 _main_impl 的 cmd 分发表不一致：分发表多出 %s；表里多出 %s"
                           "（先补顶部 _VERB_TABLE 的 dispatch 标记，再跑 verbs）" % (_miss, _extra))
    import 能力表 as CAP
    import 恢复 as R
    lines = _cap_line_map()
    out, seen = [], set()
    for v, ln in found:
        if v in seen:          # 同一动词多条分支（focus/click/hover…）：取第一次出现的位置
            continue
        seen.add(v)
        row = CAP.by_verb(v)          # 能力表.by_verb(verb) 是函数，不是 dict
        lvl = (row or {}).get("danger") or "state"
        zh = (row or {}).get("zh") or ""
        desc = (row or {}).get("note") or ""      # 能力表里的长说明：判 4 要连它一起过 DANGER_WORDS
        # review-2 m1：登记过的动词以前 note 一律留空，8 个「只吃通用旗标」的动词于是看起来
        # 像没写说明书。这里放能力表说明的**第一段**（分号前），长文仍留在 能力表.py 里。
        note = ""
        if row is None:
            # 2026-12-13 fix-verb-drift：缺描述**不许静默少一个**——分行照出，note 以「无描述」开头，
            # 同时 described=False 落字段，verbs_cmd 会汇总进 doc.undescribed。
            note = "无描述：未在能力表登记（按 state 保守登记，未核实是否只读）"
        else:
            note = (desc or "").split("；")[0]
            if not note:
                note = "无描述：能力表有登记但 note 为空"
        src = ("能力表.py:%d" % lines[v]) if v in lines else ("ast:脊髓统.py:%d" % ln)
        _txt = "%s %s %s" % (v, zh, desc)
        if R.is_danger_text(_txt):
            # 命中的词落进 note：事后复扫（name+zh+note 过一遍 DANGER_WORDS）也能看到凭什么。
            # 不改 danger_level —— 等级只认 能力表.py 的登记（fix-1/M6，理由见函数 docstring）。
            _hits = "/".join([w for w in R.DANGER_WORDS if w in _txt]) or "命中"
            note = (note + "；含 DANGER_WORDS：%s" % _hits).lstrip("；")
        out.append({"name": v, "danger": lvl != "read", "danger_level": lvl,
                    "reads": True, "writes": lvl != "read", "zh": zh,
                    # 2026-12-11（节点 b2b2afe9）：自描述字段。能力表没登记的动词这四项为 None/[]，
                    # 不编内容——「不知道」比「看起来齐」有用。
                    "required": list((row or {}).get("required") or []),
                    "args": (row or {}).get("args"),
                    "examples": (row or {}).get("examples"),
                    "receipt_keys": (row or {}).get("receipt_keys"),
                    # 2026-12-13 fix-verb-drift：缺描述/缺示例要能被机器看出来，不靠人读 note 猜。
                    "described": row is not None,
                    "has_examples": bool((row or {}).get("examples")),
                    "source": src, "note": note})
    return out


def verbs_cmd():
    """verbs --json [--write]：能力清单（真实注册表扫描的结果）。

    只读：除了 `--write` 落一份 能力清单.json，不碰任何东西。--write 走临时文件 + os.replace，
    半截文件不会被读到。
    """
    rows = _caps_scan()
    # 2026-12-13 fix-verb-drift：清单与顺序只认 动词属性.all_verbs()（= 顶部 _VERB_TABLE 的
    # dispatch=True 行、源码顺序）。分派表 / 能力表 / 本输出三条路必须同一批、同一序；
    # 不一致就当场抛错，不输出一份「看起来对」的清单。
    import 动词属性 as _VA
    order = _VA.all_verbs()
    _by = {r["name"]: r for r in rows}
    _lack = [v for v in order if v not in _by]
    _more = [r["name"] for r in rows if r["name"] not in set(order)]
    if _lack or _more:
        raise RuntimeError("verbs 清单与 动词属性.all_verbs() 不一致：清单缺 %s；扫描多 %s"
                           "（分派表加了动词却没进 _VERB_TABLE 的 dispatch 标记？）" % (_lack, _more))
    rows = [_by[v] for v in order]
    _no_desc = [r["name"] for r in rows if not r["described"]]
    _no_ex = [r["name"] for r in rows if not r["has_examples"]]
    doc = {"ok": True, "count": len(rows), "verbs": rows,
           "undescribed": _no_desc, "no_examples": _no_ex,
           "source_list": "动词属性.all_verbs() ← 脊髓统._VERB_TABLE(dispatch=True)",
           "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "how": "清单与顺序取 动词属性.all_verbs()；danger/描述取 能力表.py；ast 解析 脊髓统.py:_main_impl 的 cmd 分发表并校验一致；DANGER_WORDS 用 恢复.py 核对"}
    # review-6 m2：args=[] 的动词到底吃哪些通用旗标，回执里直接给，别让人再翻源码。
    doc["universal_args"] = ["--" + _u for _u in sorted(_UNIVERSAL_ARGS)]
    if has("--write"):
        tmp = _CAPS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _CAPS_FILE)
        doc["written"] = _CAPS_FILE
    return 0, json.dumps(doc, ensure_ascii=False)


def _os_parse(raw):
    """拆 `os` 的 argv：子命令 + `--danger` 取值，顺手判重复与多余位置参数。

    返回 (sub, danger, (rc, body)|None)。子命令只认 status / capabilities；
    `danger is None` 表示没给 `--danger`，`""` 表示给了但没值（交给 bad_danger 判）。
    """
    sub, danger, i, seen, n = "", None, 0, {}, len(raw)
    _HINT = ("用法：python 脊髓统.py os status ｜ "
             "python 脊髓统.py os capabilities [--json] [--danger 级] [--table]")
    while i < n:
        t = raw[i]
        if not t.startswith("-"):
            if i == 0:
                sub = t
                i += 1
                continue
            return "", None, (2, json.dumps(
                {"ok": False, "verb": "os", "arg_gate": True, "reason": "unexpected_positional",
                 "got": t, "state": "no_effect", "rc": 2, "hint": _HINT,
                 "why": "os 只认一个子命令（status / capabilities），多了这个位置参数：%s" % t},
                ensure_ascii=False))
        name, eq, val = t[2:].partition("=")
        seen[name] = seen.get(name, 0) + 1
        if name == "danger":
            if eq:
                danger = val
            elif i + 1 < n and not raw[i + 1].startswith("-"):
                danger = raw[i + 1]
                i += 1
            else:
                danger = ""
        i += 1
    dup = sorted(k for k, c in seen.items() if c > 1)
    if dup:
        return "", None, (2, json.dumps(
            {"ok": False, "verb": "os", "arg_gate": True, "reason": "duplicate_arg",
             "duplicate": ["--" + k for k in dup], "state": "no_effect", "rc": 2, "hint": _HINT,
             "why": "同一个参数给了不止一次：%s" % " ".join("--" + k for k in dup)},
            ensure_ascii=False))
    return sub, danger, None


def _os_capabilities(danger, raw, hint):
    """`os capabilities`：把 能力表.rows() 原样吐出来（机器读），不落盘、不产动作回执。"""
    import 能力表
    names = [t[2:].split("=")[0] for t in raw if t.startswith("--")]
    if "receipt" in names:
        return 2, json.dumps(
            {"ok": False, "verb": "os", "level": "capabilities", "reason": "receipt_not_supported",
             "state": "no_effect", "rc": 2, "hint": hint,
             "why": "capabilities 是纯读清单，本身不产动作回执；--receipt 在这里没有意义"},
            ensure_ascii=False)
    if danger is not None:
        lv = str(danger).strip().lower()
        if lv not in 能力表.DANGER_LEVELS:
            return 2, json.dumps(
                {"ok": False, "verb": "os", "level": "capabilities", "reason": "bad_danger",
                 "danger": danger, "levels": list(能力表.DANGER_LEVELS),
                 "state": "no_effect", "rc": 2, "hint": hint,
                 "why": "--danger 只认 %s（收到 %r）" % ("/".join(能力表.DANGER_LEVELS), danger)},
                ensure_ascii=False)
        rows = 能力表.filter_danger(lv)
    else:
        rows = 能力表.rows()
    if has("--table") and not has("--json"):
        w = max([len(r["verb"]) for r in rows] + [4])
        head = "%-*s  %-12s  %s" % (w, "verb", "danger", "params")
        body = "\n".join("%-*s  %-12s  %s" % (w, r["verb"], r["danger"],
                                              " ".join("--" + p for p in r["params"]))
                         for r in rows)
        return 0, head + "\n" + body
    return 0, json.dumps(rows, ensure_ascii=False)


def _os_reasons(raw, hint):
    """`os reasons [--table]`：回执里 failure_class 的人话对照（2026-12-14 core-failure-class-lookup-table）。

    回执只给类名，调用方原来只能回读 脊髓统.py 的实现；这里给出**同一份口径**的机器可读清单。
    红线（节点 b47770c1）：只给建议，脊髓绝不自动换路——next 是人可以怎么做，没有任何代码执行它。
    """
    if has("--receipt"):
        return 2, json.dumps(
            {"ok": False, "verb": "os", "level": "reasons", "reason": "receipt_not_supported",
             "state": "no_effect", "rc": 2, "hint": hint,
             "why": "reasons 是纯读清单，不产动作回执；--receipt 在这里没有意义"},
            ensure_ascii=False)
    t = failure_class_table()
    if has("--table"):
        w = max([len(k) for k in t] + [8])
        head = "%-*s  %-18s  %s" % (w, "class", "zh", "常见下一步")
        body = "\n".join("%-*s  %-18s  %s" % (w, k, v.get("zh", ""), "；".join(v.get("next") or []))
                         for k, v in t.items())
        return 0, head + "\n" + body
    return 0, json.dumps([{"class": k, "zh": v.get("zh"), "why": v.get("why"),
                           "next": v.get("next") or []}
                          for k, v in t.items()], ensure_ascii=False)


def os_cmd():
    """os status / os capabilities：本机脊髓这一套「现在什么能用」。

    参数口径（与 _测试_能力表_20261208.py [9][10] 同一份契约）：
      · `os` 必须给子命令（status / capabilities），裸 `os` 或陌生词 → rc=2 `unknown_os_subcommand`
      · 不认识旗标 → rc=2 `unknown_arg`（统一参数闸先判，带 next/usage/hint）
      · 同一旗标给两次 → rc=2 `duplicate_arg`
      · 多出一个位置参数 → rc=2 `unexpected_positional`
      · `capabilities --danger <级>` 缺值/空值/不在四级 → rc=2 `bad_danger`
      · `capabilities --json --receipt` → rc=2 `receipt_not_supported`；错误路径的 reason
        不被覆盖（`--bogus --receipt` 仍是 `unknown_arg`）

    status 只聚合，不自己算：
      version/pid/uptime_s/tasks  ← GET /health（免 token）
      sense_cursor                ← GET /healthz → sense.cursor（免 token）
      rss_mb / policy_src / verbs_n ← GET /capabilities（token，与 /metrics 同档）
    rss_mb 的口径与 /metrics 的 spine_core_rss_bytes 同一取数点（指标.proc_sample），除以 1048576 保留 1 位。
    服务不可达 → {ok:false, why:"service_down: ..."}，宁可不给数，不编数。
    """
    raw = [str(t) for t in sys.argv[2:]]
    sub, danger, err = _os_parse(raw)
    if err is not None:
        return err
    _HINT = ("用法：python 脊髓统.py os status ｜ "
             "python 脊髓统.py os capabilities [--json] [--danger 级] [--table] ｜ "
             "python 脊髓统.py os reasons [--table]")
    if sub == "capabilities":
        return _os_capabilities(danger, raw, _HINT)
    if sub == "reasons":
        return _os_reasons(raw, _HINT)
    op = str(arg("--op") or "").strip().lower()
    if sub not in ("", "status"):
        return 2, json.dumps(
            {"ok": False, "verb": "os", "arg_gate": True, "reason": "unknown_os_subcommand",
             "got": sub, "state": "no_effect", "rc": 2, "hint": _HINT,
             "why": "os 只有三个子命令：status / capabilities / reasons（收到 %r）" % sub},
            ensure_ascii=False)
    if not sub and op not in ("status", "show"):
        return 2, json.dumps(
            {"ok": False, "verb": "os", "arg_gate": True, "reason": "unknown_os_subcommand",
             "state": "no_effect", "rc": 2, "hint": _HINT,
             "why": "必须给子命令：os status 或 os capabilities（12-09 起不再默认 status）"},
            ensure_ascii=False)
    if op and op not in ("status", "show"):
        return 2, json.dumps({"ok": False, "reason": "bad_op", "op": op,
                              "why": "os 只认 status（不给 --op 就是 status）"}, ensure_ascii=False)
    ch, health = _svc_get_raw("/health", timeout=5)
    cz, hz = _svc_get_raw("/healthz", timeout=5)
    cc, cap = _svc_get_raw("/capabilities", timeout=10)
    if not (isinstance(health, dict) and health.get("ok")):
        why = health.get("error") if isinstance(health, dict) else "回执不是 dict"
        return 1, json.dumps({"ok": False, "why": "service_down: %s" % (why,), "http": ch},
                             ensure_ascii=False)
    sense = (hz.get("sense") if isinstance(hz, dict) else None) or {}
    caps = (cap.get("capabilities") if isinstance(cap, dict) else None) or {}
    runtime = (cap.get("runtime") if isinstance(cap, dict) else None) or {}
    doc = {
        "ok": True,
        "version": health.get("version"),
        "pid": health.get("pid"),
        "uptime_s": health.get("uptime_s"),
        "tasks": health.get("tasks"),
        "sense_cursor": sense.get("cursor"),
        "rss_mb": runtime.get("rss_mb"),
        "policy_src": (cap.get("policy_src") if isinstance(cap, dict) else None),
        "verbs_n": caps.get("count"),
        "max_jobs": health.get("max_jobs"),
        "max_jobs_why": health.get("max_jobs_why"),
        "http": {"health": ch, "healthz": cz, "capabilities": cc},
    }
    missing = [k for k in ("version", "pid", "uptime_s", "tasks", "sense_cursor",
                           "rss_mb", "policy_src", "verbs_n") if doc.get(k) in (None, "", [])]
    if missing:
        doc["ok"] = False
        doc["missing"] = missing
        doc["why"] = ("这几个字段没取到：%s（/capabilities http=%d；token 文件或服务版本对不上时会出现）"
                      % (",".join(missing), cc))
    if has("--table"):
        rows = [("version", doc.get("version")), ("pid", doc.get("pid")),
                ("uptime_s", doc.get("uptime_s")), ("tasks", doc.get("tasks")),
                ("sense_cursor", doc.get("sense_cursor")), ("rss_mb", doc.get("rss_mb")),
                ("policy_src", doc.get("policy_src")), ("verbs_n", doc.get("verbs_n")),
                ("max_jobs", doc.get("max_jobs"))]
        w = max(len(k) for k, _ in rows)
        body = "\n".join(("%-*s  %s" % (w, k, "" if v is None else v)) for k, v in rows)
        if missing:
            body += "\n（缺：%s）" % ",".join(missing)
        return (0 if doc["ok"] else 1), body
    return (0 if doc["ok"] else 1), json.dumps(doc, ensure_ascii=False)


def _scope_stats(src=None, path=None, top_n=8):
    """本文件的体量账：总行数 / 顶层函数数 / 最大 top_n 个函数 / 「只被调用 ≤1 次」的薄壳。

    2026-12-14（core-monolith-scope-creep 一层）：这个文件有多大、哪几个函数在吃行数、
    哪些函数只被叫一次（薄壳，可内联或外移），原来只能靠人肉数。这里只**报账**，不动任何代码。

    返回 {lines, funcs, biggest:[(name, 行数, 调用次数, 起始行)], singles:[同结构]}。
    `src` 不给就读 `path`（默认本文件）；调用次数用「名字紧跟左括号」在本文件里数，含定义行之外的引用。
    """
    import ast as _ast
    import io as _io
    import os as _os
    import re as _re
    p = path or _os.path.abspath(__file__)
    text = src if src is not None else _io.open(p, encoding="utf-8").read()
    tree = _ast.parse(text)
    tops = [n for n in tree.body if isinstance(n, _ast.FunctionDef)]
    rows = []
    for n in tops:
        cnt = len(_re.findall(r"(?<![\w.])%s\(" % _re.escape(n.name), text))
        rows.append((n.name, n.end_lineno - n.lineno + 1, cnt, n.lineno))
    biggest = sorted(rows, key=lambda r: -r[1])[:max(1, int(top_n))]
    singles = sorted([r for r in rows if r[2] <= 1], key=lambda r: -r[1])
    # 2026-12-14（core-monolith-scope-creep 第二层）：再加一个「可搬」判据——
    # 函数体内不碰 argv/参数闸/跨动词全局的函数，才可能整块外移到叶子模块。
    # 判据（任一命中即不可搬）：sys.argv / arg( / has( / _pos_first( / globals() / _setg( / _DRY_OB。
    bad = ("sys.argv", "arg(", "has(", "_pos_first(", "globals()", "_setg(", "_DRY_OB")
    portable, stuck = [], []
    for n in tops:
        seg = "\n".join(text.split("\n")[n.lineno - 1:n.end_lineno])
        hit = [b for b in bad if b in seg]
        row = (n.name, n.end_lineno - n.lineno + 1, n.lineno, hit)
        (stuck if hit else portable).append(row)
    portable.sort(key=lambda r: -r[1])
    stuck.sort(key=lambda r: -r[1])
    return {"lines": len(text.split("\n")), "funcs": len(tops),
            "biggest": biggest, "singles": singles,
            "portable": portable, "stuck": stuck}


def _dispatch_table(fn_name="_main_impl", src=None):
    """`{动词: 该分支的行数}` —— 主分派 if/elif 链的静态账（**只在读源码时算，不参与运行**）。

    2026-12-14（core-main-impl-god-if）：`_main_impl` 是一条两千多行的 `if cmd == "…"` 链，
    没有表、没有登记、加一个动词要在两千行里找位置。这里先把「有哪些分支、各占多少行」变成可查的数，
    让「哪个分支该抽出去」有依据；**分派顺序仍是源码的书写顺序**，本函数不接管任何判定。

    未识别的 test 形状（如 `if cmd in (...)`）不计入；要统计它们得先统一写法。
    """
    import ast as _ast
    import io as _io
    path = src or __file__
    try:
        tree = _ast.parse(_io.open(path, encoding="utf-8").read())
    except Exception:
        return {}
    out = {}
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.FunctionDef) or node.name != fn_name:
            continue
        for sub in _ast.walk(node):
            if not isinstance(sub, _ast.If):
                continue
            t = sub.test
            if isinstance(t, _ast.Compare) and isinstance(t.left, _ast.Name) \
                    and t.left.id == "cmd" and len(t.comparators) == 1 \
                    and isinstance(t.comparators[0], _ast.Constant) \
                    and isinstance(t.comparators[0].value, str):
                name = t.comparators[0].value
                out[name] = max(out.get(name, 0), sub.end_lineno - sub.lineno + 1)
    return out


def _dispatch_mismatch(verbs=None):
    """分派链里的动词 vs 能力表登记的动词，差集 `{only_in_source, only_in_table}`。

    `verbs` 不给就用 能力表.verbs()（失败则空表，只报源码侧）。
    """
    got = set(_dispatch_table())
    if verbs is None:
        try:
            import 能力表 as _CT
            verbs = [r.get("verb") if isinstance(r, dict) else r for r in getattr(_CT, "_ROWS", [])]
        except Exception:
            verbs = []
    want = {str(v) for v in (verbs or ()) if v}
    return {"only_in_source": sorted(got - want), "only_in_table": sorted(want - got)}


def _find_web_first(win):
    """默认 find 的判层（2026-11-28）：窗口进程是浏览器/Electron 才先走名字层。

    本地窗口仍先走模板——模板本来就是为它学的，快；网页壳（DSH/Edge/Electron）的 UIA
    名字树是空的，模板也常跨窗口误配，先问 CDP 才是对的路。返回 (是否网页壳, 进程名或原因)。

    2026-12-14（core-main-impl-god-if 三层）：原先是 `_main_impl` 里的闭包，只捕获模块级
    `_hwnd_for_title` 与 `_target_mod()`，零局部捕获，按同名提到模块级——调用点一个字没改。
    """
    try:
        h = _hwnd_for_title(win)
        if not h:
            return False, "no_hwnd"
        import ctypes as _cf
        _uf = _cf.windll.user32
        _pid = _cf.wintypes.DWORD()
        _uf.GetWindowThreadProcessId(h, _cf.byref(_pid))
        _tmf = _target_mod()
        exe = (_tmf._proc_exe(int(_pid.value)) or "").lower()
        names = tuple(_tmf.BROWSER_EXES) + tuple(_tmf.ELECTRON_EXES)
        return (any(b in exe for b in names), exe or "unknown")
    except Exception as _e:
        return False, "err:%s" % str(_e)[:60]


def _find_layer_of(d):
    """把 目标.py 回执的 source 归到层名，写进 find 回执的 layer 字段（2026-11-28 A3）。

    2026-12-14（core-main-impl-god-if 一层）：原先是 `_main_impl` 里的闭包 `_layer_of`，
    零捕获，提出来即可单独调。web→web；uia/text/win32→name；template→template；其余原样。
    """
    s = str((d or {}).get("source") or "")
    return "name" if s in ("uia", "text", "win32") else (s or "none")


def _apply_min_score(d, lo=None):
    """模板层分数下限：给了 `--min-score` 且回执 layer=template 而 score 低于线，就地改红。

    2026-12-14（core-main-impl-god-if 一层）：原先是 `_main_impl` 里的闭包 `_score_gate`，
    唯一捕获是模块级 `arg()`，提出后可直接调（`lo` 不给就自己读 argv）。
    """
    try:
        _lo = float(lo) if lo is not None else (float(arg("--min-score") or 0) or None)
    except Exception:
        _lo = None
    if _lo and isinstance(d, dict) and d.get("layer") == "template":
        _sc = d.get("score")
        if _sc is not None and float(_sc) < _lo:
            d["ok"] = False
            d["state"] = "refused"
            d["reason"] = "template_low_score"
            d["min_score"] = _lo
            d["why"] = ("模板匹配分数 %.3f 低于下限 %.3f：不返回这个坐标" % (float(_sc), _lo))
    return d


def _main_impl(argv=None):
    global MODE, _DRY_OB
    # 2026-11-22（独立验收 #222403 实测发现）：这里以前**没**设 DPI awareness。
    # 动作.ps1/输入序列.ps1 都是 DPI-aware 物理坐标，而本进程不是 —— 于是：
    #   GetSystemMetrics 报 1707x960（真实 2560x1440），右下 1/3 屏幕被误判「越界」；
    #   WindowFromPoint 查的是逻辑坐标下的点，窗口守卫看错了位置（可能放过桌面、误拒真窗口）。
    # 必须在任何窗口/坐标计算之前调用，所以放在 main 第一行。
    # 2026-12-08（e4bdc0d8 判定4）：sense 只读一次 HTTP、不算坐标也不用窗口，跳过这次 DPI 设置。
    if not _SENSE_ONLY:
        _dpi()
    if has("--careful"):
        MODE = "careful"   # 2026-11-19：环境变量在 import 后改不了，命令行 --careful 也得真生效
    # 2026-12-14（core-argv-rewrite-reentry 五层）：动词识别可注入 argv——同进程两处 _main_impl
    # 并发时各自传自己的 argv，就不会读到对方的动词。不传仍是 sys.argv，行为不变。
    argv = sys.argv if argv is None else argv
    # 2026-12-14（core-argv-rewrite-reentry 七层）：arg()/has() 读的是 动词参数 的参数源，
    # 这里把 argv 登记进去，下面的 argv 改写才会被 arg() 看到（main() 的 finally 会 set_src(None) 收尾）。
    _VP.set_src(argv)
    cmd = argv[1] if len(argv) > 1 else "status"
    # 2026-11-22：急停开关——STOP 文件存在时，所有会动手的动词一律拒绝（只读动词照常）。
    # 她和我在任何时刻都能 touch 一个文件刹车，不用 kill 进程。
    _stop = os.path.join(HERE, "STOP")
    # 2026-12-11 fix-core-1（B3）：动手集合从 _VERB_TABLE 的 stop=True 派生（原来手抄 18 个，
    # 漏了 move——那条下游 run_motor 还会拦，但 CLI 层的「一格没动就拒」对它不成立）。
    if os.path.exists(_stop) and cmd in _STOP_VERBS:
        return 3, json.dumps({"ok": False, "stopped": True,
                              "why": "STOP 文件存在：所有动手动作已停用（删掉 %s 恢复；只读动词如 status/see/icons/find 照常）" % _stop},
                             ensure_ascii=False)
    # 2026-12-13（core-argv-side-parsers）：`--help` 的唯一出口。放在参数闸**之前**，
    # 与改前 find 自己的顺序一致（help 优先于"陌生参数"），但现在每个动词都有：
    # 改前 `status --help` 会真的去跑 status、`verbs --help` 会真的去列动词，
    # 只有 find 手写了一份帮助，五份动词的参数说明互不相干。
    if has("--help"):
        return 0, _verb_help(cmd)
    # 2026-12-11（b2b2afe9）：参数闸。放在 STOP 之后（刹车优先）、句柄/租约/归属守卫之前——
    # 陌生参数在这里就 rc=2，鼠标一格没动、句柄一个没读。
    _ag = _arg_gate(cmd)
    if _ag is not None:
        return _ag
    # 2026-11-27（keeper）：句柄统一入口——读句柄+校验+--refind 重定位，把坐标/窗口/hwnd 补回 argv。
    # 放在 STOP 之后、窗口归属守卫之前：坏/过期/失效句柄就地拒绝（鼠标一格没动），
    # 通过后 --window 已补上，归属守卫正好检查句柄带的那扇窗口。resolve/GetWindowRect 都只读、不动鼠标。
    # 2026-12-09（节点 1b13efe7）：租约校验。只在显式给了 --lease-id 时生效（老调用方零影响）；
    # 放在 STOP 之后、句柄解析与归属守卫之前，被拒时鼠标一格没动、也没读句柄。
    _lz = _lease_precheck(cmd)
    if _lz is not None:
        return _lz
    _happ = _handle_apply(cmd)
    if _happ is not None:
        return _happ
    # 2026-11-25 t30：动手前查窗口归属。放在 STOP 之后、规则/守卫/任何 Win32 调用之前，
    # 保证「拒绝时鼠标一格都没动」。--dry 不碰机器，放行（只读探测不算抢窗口）。
    if cmd in OWNER_MOVING and not has("--dry"):
        _ob = _owner_guard(cmd)
        if _ob:
            # 2026-12-13：退出码不再手写 7 —— 由 锁回执.退出码 统一给 6（锁被占）。
            return _锁.退出码(_ob), json.dumps(_ob, ensure_ascii=False)
    if cmd in OWNER_MOVING and has("--dry"):
        # t31（P1）：排练不 claim、不拦（不该被挡），但回执里带上锁信息——干跑就能看见冲突
        _DRY_OB = _owner_peek(cmd)
    # 2026-12-11 fix-core-1（B3）：规则映射也并进 _VERB_TABLE（rule 字段），不再单独手抄
    act_map = _RULE_MAP
    if cmd in act_map:
        rr = check_rules(act_map[cmd], arg("--interface", ""))
        if rr.get("blocked"):
            return 1, json.dumps({"ok": False, "blocked": True, "rules": rr.get("rules")}, ensure_ascii=False)
        for rule in rr.get("rules", []):
            print("[规则 %s] %s  <- %s" % (rule["id"], "; ".join(rule["require"]), rule["why"]), file=sys.stderr)
    if _rec_active() and cmd != "record" and not has("--dry"):
        _rec_append(cmd)
    if cmd == "ops":
        # 2026-12-13（issue core-plan-path-events-never-emitted）：编排层不写事件，作用域出栈
        # 必复位——异常/提前 return 都一样，不会漏给同进程的下一条动词。
        with _no_events():
            return ops_cmd()
    if cmd == "task": return task_cmd()   # 2026-12-07：task submit/status/resume（任务对象，不动键鼠）
    if cmd == "ps": return ps_cmd()       # 2026-12-08：ps 看现在在跑什么（只读，不动键鼠）
    if cmd == "sense": return sense_cmd() # 2026-12-08（e4bdc0d8）：感官总线增量（只读，不动键鼠）
    if cmd == "mem": return mem_cmd()     # 2026-12-08（节点 50989bb3）：任务工作记忆（只追加，不动键鼠）
    if cmd == "lease": return lease_cmd() # 2026-12-09（1b13efe7）：窗口租约 acquire/release/list/renew（不动键鼠）
    if cmd == "os": return os_cmd()       # 2026-12-09（b37afe1a）：os status —— 8 字段聚合，只读服务已有数（不动键鼠）
    if cmd == "verbs": return verbs_cmd() # 2026-12-09（b37afe1a）：verbs --json [--write] —— 能力清单（不动键鼠）
    if cmd == "selfcheck": return selfcheck_cmd()
    if cmd == "status": return status()
    if cmd in ("windows", "window", "list-windows"):
        # 2026-11-30：历史 trace 里「未知动词: window/windows」——目标.py 早就有 cmd_windows，
        # 只是这里没分发。列可见窗口是最常用的第一眼，不该报未知动词。
        return run_py("目标.py", "windows")
    if cmd == "preflight": return preflight_cmd()
    if cmd == "vitals": return vitals_cmd()
    if cmd == "models": return models_cmd()
    if cmd == "region": return region_cmd()
    if cmd == "popups": return popups_cmd()
    if cmd == "lessons": return lessons_cmd()
    if cmd == "plan":
        # 2026-12-13（issue core-plan-path-events-never-emitted）：同 ops，作用域化。
        with _no_events():
            return plan_cmd()
    if cmd == "sheet":
        # 筛一张候选小表（本地筛完只送小图，省 token）
        _w = arg("--window", "")
        # review-5 C2：@fg 是「窗口名可写 @fg」的公开约定，但这里原样透传给 筛图.py，
        # 那边只认标题片段 → `sheet --window @fg` 报「找不到窗口 @fg」。在透传前解析掉。
        if _w.lower() in ("@fg", "fg"):
            _w = fg_title() or _w
        _a = ["--window", _w] if _w else []
        return run_py("筛图.py", *_a)
    if cmd == "settext":
        # 2026-11-19：UIA ValuePattern 直接写值——不点、不抢焦点、可读回
        _w = arg("--window", ""); _n = arg("--name", ""); _t = arg("--text", "")
        if not (_w and _n):
            # 2026-12-13：统一缺参形状（改前只有 why，没有 reason/state/usage）。
            return 2, json.dumps(_VP.缺参(
                "settext", ["window", "name"], "settext 需要 --window 与 --name",
                "写法：settext --window <标题> --name <控件名> --text \"字\"",
                _VERB_ARGS.get("settext"))[1], ensure_ascii=False)
        return run_py("设值.py", "--window", _w, "--name", _n, "--text", _t)
    if cmd == "text":
        # 2026-11-19：按文字找元素（Windows 自带 OCR，返回屏幕坐标），可选 --click
        _w = arg("--window", "") or fg_title() or "@fg"
        if _w.lower() in ("@fg", "fg"):
            _w = fg_title() or _w            # review-5 C2：text 也是透传，@fg 要在这里解析
        rc_t, blob_t = run_py("脊髓2.py", "text", "--text", arg("--text", ""), "--window", _w)
        _d = {}
        # 2026-12-13（core-json-scrape-clones）：抓取收到 回执解析；失败不再静默给 {} 当真。
        _r_t = _回执.解析(blob_t, expect="last")
        if _r_t["ok"] and isinstance(_r_t["data"], dict):
            _d = _r_t["data"]
        else:
            _d = {"ok": False, "reason": "no_receipt", "kind": _r_t["kind"],
                  "why": "脊髓2.py 没给出可用回执：%s" % _r_t["why"]}
        if not has("--click"):
            return (0 if _d.get("ok") else 1), json.dumps(_d, ensure_ascii=False)
        _cands = _d.get("candidates") or []
        if not _cands:
            return 1, json.dumps({"ok": False, "why": "OCR 没找到该文字"}, ensure_ascii=False)
        # 2026-11-20 敏化（修）：这里在 main() 的 OCR 分支，没有 kind；键要用 OCR 出来的文字
        try:
            _fb2 = _load_sibling("元素反馈.py")
            _tkey = str(_cands[0].get("text") or "")
            _pen = _fb2.penalty(_tkey) if _tkey else 1.0
            _raw = float(_cands[0].get("score") or 0)
            if _pen < 1.0 and _raw * _pen <= 0.5:
                return 1, json.dumps({"ok": False,
                                      "why": "敏化拒绝：这条元素历史失败多（权重 %.2f，加权分 %.2f ≤ 0.5）" % (_pen, _raw * _pen),
                                      "penalty": round(_pen, 3), "raw_score": _raw}, ensure_ascii=False)
        except Exception as _e:
            try:
                with open(os.path.join(HERE, "脊髓统-异常.log"), "a", encoding="utf-8") as _lf:
                    _lf.write("%s 敏化(OCR分支) 失败: %s\n" % (time.strftime("%H:%M:%S"), str(_e)[:120]))
            except Exception:
                pass
        _b = _cands[0]["box"]
        # 2026-12-06 fix-2（C2）：text --click 原来直接 run_motor，没过任何闸——
        # 目标若是高完整性窗口，SendInput 被 UIPI 吞掉、回执照样 ok:true。
        _gate_tc = gate_before_motor("text_click", _w.replace("(printwindow)", ""),
                                     _b[0] + _b[2] // 2, _b[1] + _b[3] // 2)
        if _gate_tc:
            mark("点击", False, why="目标进程提权")
            return 2, json.dumps(dict(_gate_tc, verb="text", step="gate", state="refused",
                                      text=_cands[0].get("text"),
                                      clicked=None), ensure_ascii=False)
        _fok, _fwhy = focus_window(_w.replace("(printwindow)", ""))
        if not _fok:
            return 1, json.dumps({"ok": False, "why": "置前失败：" + _fwhy}, ensure_ascii=False)
        _rc, _b2 = run_motor("-Action", "click", "-X", str(_b[0] + _b[2] // 2), "-Y", str(_b[1] + _b[3] // 2))
        if _rc == 6:
            # 2026-12-13：原来只有一句 why="lock_blocked"，连「谁占着、等多久」都没有。
            return _锁.RC_LOCK_BLOCKED, json.dumps(_锁.锁被占(
                _锁坐("text"), 准谁=_脊髓锁主, 等多久可再试=_脊髓锁等多久, 被占的东西=_脊髓锁东西,
                where="text", hint="等驱动结束再试；--dry 可先排练"), ensure_ascii=False)
        return _rc, json.dumps({"ok": _rc == 0, "clicked": [_b[0] + _b[2] // 2, _b[1] + _b[3] // 2],
                                "text": _cands[0].get("text"), "score": _cands[0].get("score"),
                                "note": _b2[-80:]}, ensure_ascii=False)
    if cmd == "focus":
        # 2026-12-11（节点 c75e1c31，spec 第 3 条）：这里原来是无闸早退——它 return 得比文件后面
        # 那份「过让位闸再置前」的实现早，于是那一份成了死代码（实跑 `focus --window <不存在>`
        # 回的是不带 reason 的老形状）。现在只留一份实现：闸在 focus_window 里（所有调用者共用），
        # 这里只负责把闸结论写进回执——refused 要能被上层认出来，不能只是 ok:false。
        _fw = arg("--window", "") or arg("--name", "")
        # 2026-12-11（节点 b2b2afe9，review-13 C2）：@fg 是「窗口名可写 @fg」的公开约定，
        # 但 focus 把它原样当标题片段去 EnumWindows 匹配 → 永远「找不到窗口 @fg」，
        # 于是 verbs focus 给出的示例照抄必失败。这里在进 focus_window 之前解析掉
        # （与 :8957 text、:9047 语义.py 同一写法）。
        if _fw and _fw.lower() in ("@fg", "fg"):
            _fw = fg_title() or _fw
        if not _fw:
            return 2, json.dumps({"ok": False, "reason": "missing_window",
                                  "why": "focus 需要 --window 标题片段",
                                  "next": "先 spine(find) 或 spine(elements) 确认标题"}, ensure_ascii=False)
        # 2026-12-11（节点 b2b2afe9）：verbs focus 的示例带 --dry，但这个分支原来不认 --dry
        # → 示例「说是 dry 其实会真抢前台」。dry 只报「会置前哪一个」，不动机器、也不必问闸。
        if has("--dry"):
            _dtgt = None
            try:
                _dtgt, _ = _target_mod().pick_window(_fw)
            except Exception:
                _dtgt = None
            if not _dtgt or not _dtgt.get("hwnd"):
                return 2, json.dumps({"ok": False, "dry": True, "reason": "no_target_window",
                                      "why": "找不到窗口：%s" % _fw, "want": _fw,
                                      "next": "spine windows 看标题，或用 --window @fg"}, ensure_ascii=False)
            mark("置前", True, dry=True)
            return 0, json.dumps({"ok": True, "dry": True, "want": _fw,
                                  "would_focus": {"hwnd": _dtgt.get("hwnd"),
                                                  "title": (_dtgt.get("title") or "")[:60],
                                                  "cls": _dtgt.get("cls")},
                                  "used_gate": "skip(dry)",
                                  "next": "去掉 --dry 才会真置前"}, ensure_ascii=False)
        _ok_f, _msg_f = focus_window(_fw)
        _g = dict(_FOCUS_GATE)
        if not _g.get("ok", False):
            mark("置前", False, why=_msg_f)
            return 2, json.dumps({"ok": False, "contract": "spine-receipt/1",
                                  "state": "refused", "gate_target": "yield", "need_user": True,
                                  "used_gate": "yield", "gate_reason": _g.get("gate_reason"),
                                  "gate_source": _g.get("gate_source"),
                                  "reason": "yield_gate", "why": _msg_f, "window": _fw,
                                  "moved": False,
                                  "next": "等她停手满 4 秒再跑同一条"}, ensure_ascii=False)
        time.sleep(0.35)
        _fg_f = fg_title() or ""
        _hit = _fw.lower() in _fg_f.lower()
        mark("置前", bool(_ok_f and _hit), target=_fw)
        return (0 if (_ok_f and _hit) else 2), json.dumps({
            "ok": bool(_ok_f and _hit), "want": _fw, "fg": _fg_f, "msg": _msg_f,
            "used_gate": "yield", "gate_reason": _g.get("gate_reason"),
            "gate_source": _g.get("gate_source"),
            "hint": "置前后再跑原来那条 click/type/key（带同一个 --window）",
            "next": None if _hit else "窗口没置前：确认标题片段唯一，或手动点一下它",
        }, ensure_ascii=False)
    if cmd == "elements":
        # 2026-11-19：元素清单——不只给 box，还给 role + 文本（走 UIA；Chromium 需 --force-renderer-accessibility）
        # 2026-11-27（剪辑师实测：记事本上 30s/120s 都不返回）：UIA 深层枚举可能卡在某个 provider 上，
        # 这里给死预算：先让 语义.py 自己按 --timeout-ms 收口（有 truncated/degraded），
        # 外层再加一道进程超时；真超时就退回 Win32 子窗列表（毫秒级、没有语义），绝不无限等。
        win = arg("--window", "")
        # 2026-12-13（节点 f8156242）：elements 收 --hwnd，与 find 同一套归一（GA_ROOT → 标题）。
        # 语义.py 只认标题，所以这里仍然交出标题；取不到就 rc=2，不猜。
        if not str(win or "").strip() or str(win).strip().lower() in ("@fg", "fg"):
            _hwe = arg("--hwnd", None)
            if _hwe is not None and str(_hwe).strip() not in ("", "0"):
                try:
                    _hi_e = int(str(_hwe).strip().lstrip("+"))
                except (TypeError, ValueError):
                    _hi_e = 0
                if _hi_e > 0:
                    _ht_e = _title_of_window(_ev_root(_hi_e))
                    if _ht_e:
                        win = _ht_e
                    else:
                        return 2, json.dumps({"ok": False, "reason": "bad_hwnd",
                                              "why": "--hwnd=%s 归一顶层后取不到标题" % _hwe,
                                              "next": "换 --window <标题片段>"}, ensure_ascii=False)
        if not win:
            # 2026-12-13：改前这里 return 一个**裸字符串**（不是 JSON），下游 _receipt_wrap
            # 只能把它兜成 reason=no_receipt / kind=no_json —— 同一条"缺必填"在三个动词里
            # 有三种回执形状。现在走统一缺参形状（rc 仍是 2）。
            return 2, json.dumps(_VP.缺参(
                "elements", ["window|hwnd"], "elements 需要 --window <窗口名> 或 --hwnd <句柄>",
                "elements --window <标题片段>，或 elements --hwnd <句柄>",
                _VERB_ARGS.get("elements"))[1], ensure_ascii=False)
        if win.lower() in ("@fg", "fg"):
            win = fg_title() or win          # review-5 C2：同上，@fg 不能原样透传给 语义.py
        _budget_ms = int(vdefault("--timeout-ms", 8000) or 8000)
        try:
            _rc_el, _b_el = run_py("语义.py", "tree", "--window", win, "--depth", arg("--depth", "10"),
                                   "--timeout-ms", str(_budget_ms),
                                   timeout=max(6.0, _budget_ms / 1000.0 + 6.0))
        except subprocess.TimeoutExpired:
            _fb = _win32_tree(win)
            if _fb.get("ok"):
                _fb["why"] = ("UIA 枚举超过 %.0f 秒还没返回（该窗口的 UIA provider 卡住，常见于 WinUI/UWP/异形控件），"
                              "已退回 Win32 子窗列表：只有类名/标题/矩形，没有控件语义" % (max(6.0, _budget_ms / 1000.0 + 6.0)))
            mark("元素树", bool(_fb.get("ok")), src="win32", suspect=True)
            return (0 if _fb.get("ok") else 2), json.dumps(_fb, ensure_ascii=False)
        mark("元素树", _rc_el == 0, src="uia", suspect=True)
        return _rc_el, _b_el


    if cmd == "act":
        # 2026-11-29（她问「脊髓能不能简便一些」）：一条命令 = 找 + 点（+ 验）。
        # 名字用 --name，窗口用 --window（可省，省了按前台窗口）。--dry 只看不点。
        _anm = arg("--name", _pos_first())
        _aw = str(arg("--window", "") or "").strip()
        if not _anm:
            # 2026-12-13：改前 reason=bad_args + state=refused（与别处的 missing_arg 又不一样）。
            return 2, json.dumps(_VP.缺参(
                "act", ["name"], "act 需要 --name（要点的东西叫什么）",
                "python 脊髓统.py act --name 新会话 --window 'DeepSeek Harness' --dry",
                _VERB_ARGS.get("act"))[1], ensure_ascii=False)
        # 2026-12-06 fix-2（C2）：act 的点击原来靠 click 子调用里的 guard_common 兜，
        # 但 find 那一步先跑——高完整性窗口上 find 常常先失败，回执变成 target_missing，
        # 看起来「找不到」而不是「权限不够，需要她本人点」。这里在找之前先过闸。
        _gate_a = gate_before_motor("act", _aw or None)
        if _gate_a:
            return 2, json.dumps(dict(_gate_a, verb="act", name=_anm, step="gate",
                                      state="refused",
                                      next="这个窗口比脊髓权限高，UIPI 会吞掉输入：请她本人点一下，或用管理员身份跑脊髓"),
                                 ensure_ascii=False)
        try:
            _fa = ["脊髓统.py", "find", "--name", _anm]
            # 2026-11-29（T5）：act 要自己解析这一步的回执取重心点，所以必须要全量——
            # 默认回执 >1500B 会折叠掉 center/rect，act 就会误报 no_point
            # （实测 DSH 的 CDP 回执 2.6KB → 一条命令点不动）。--full 只关折叠，不改语义。
            _fa.append("--full")
            if _aw:
                _fa += ["--window", _aw]
            if arg("--by"):
                _fa += ["--by", arg("--by")]
            if has("--dry"):
                _fa.append("--dry")
            with _argv_ctx(_fa):
                try:
                    _arc, _ab = main()
                except SystemExit as _e:
                    _arc, _ab = int(getattr(_e, "code", 1) or 1), ""
        except Exception as _e:
            return 1, json.dumps({"ok": False, "why": "act 找的那一步崩了：%s" % str(_e)[:200],
                                  "step": "find"}, ensure_ascii=False)
        _ad = _parse_json_blob(str(_ab or "")) or {}
        if not (isinstance(_ad, dict) and _ad.get("ok")):
            # 2026-11-29（她原话「不怕做错了」）：找不到唯一目标时试错——
            # 候选挨个点，界面真变了就停在哪一个。默认 3 个，--try N 调，--no-try 关。
            _cands = []
            for _c0 in (_ad.get("candidates") or []):
                if not isinstance(_c0, dict):
                    continue
                _p0 = _c0.get("at") or _c0.get("center")
                if isinstance(_p0, (list, tuple)) and len(_p0) >= 2:
                    _cands.append({"at": [int(_p0[0]), int(_p0[1])],
                                   "text": str(_c0.get("text") or _c0.get("name") or "")[:40],
                                   "src": "candidates"})
            for _it0 in ((_ad.get("scan") or {}).get("items") or []):
                if not isinstance(_it0, dict):
                    continue
                _p0 = _it0.get("at")
                if isinstance(_p0, (list, tuple)) and len(_p0) >= 2:
                    _cands.append({"at": [int(_p0[0]), int(_p0[1])],
                                   "text": str(_it0.get("text") or "")[:40],
                                   "src": "scan"})
            _seen0, _uniq = [], []
            for _c0 in _cands:
                if any(abs(_c0["at"][0] - _x0) <= 2 and abs(_c0["at"][1] - _y0) <= 2
                       for _x0, _y0 in _seen0):
                    continue
                _seen0.append((_c0["at"][0], _c0["at"][1]))
                _uniq.append(_c0)
            _cands = _uniq
            try:
                _try_n = max(1, min(5, int(str(arg("--try", "3") or "3"))))
            except Exception:
                _try_n = 3
            _tried = []
            if _cands and not has("--dry") and not has("--no-try"):
                for _c0 in _cands[:_try_n]:
                    _rc6, _b6 = 1, ""
                    try:
                        _c6 = ["脊髓统.py", "click", "--x", str(_c0["at"][0]),
                               "--y", str(_c0["at"][1]), "--full"]
                        _t0 = str(_ad.get("window") or _aw or "").strip()
                        if _t0:
                            _c6 += ["--window", _t0]
                        with _argv_ctx(_c6):
                            try:
                                _rc6, _b6 = main()
                            except SystemExit as _e6:
                                _rc6 = int(getattr(_e6, "code", 1) or 1)
                    except Exception:
                        _rc6 = 1
                    _d6b = _parse_json_blob(str(_b6 or "")) or {}
                    _hit = bool(_d6b.get("changed_any") or _d6b.get("window_changed")
                                or _d6b.get("effect") in ("screen", "screen_elsewhere", "state"))
                    _tried.append({"at": _c0["at"], "text": _c0["text"],
                                   "src": _c0["src"], "changed": _hit,
                                   "effect": _d6b.get("effect")})
                    if _hit:
                        _d6b["ok"] = True
                        _d6b["state"] = "ok"
                        _d6b["tried"] = _tried
                        # 2026-12-01：原来这里直接报 ok 就返回了。实测 act --name "查找" 在旧版记事本上
                        # 找不到唯一目标，试错点了第 1 个候选「查看(V)」，因为界面变了就判 ok:true
                        # ——读回执的人会以为点中了「查找」。ok 只能表示「点到了东西、界面变了」，
                        # 不能表示「点的是你要的那个」。把点错这件事写进回执第一句。
                        _d6b["guessed"] = True
                        _d6b["wanted"] = _anm
                        _d6b["clicked"] = _c0["text"] or "(无名候选)"
                        _d6b["ok_means"] = ("ok=true 只表示「点到了「%s」且界面变了」，"
                                            "不表示点的是你要的「%s」" % (_d6b["clicked"], _anm))
                        _d6b["why"] = ("⚠点错目标：要的是「%s」，按名字找不到唯一目标，"
                                       "试错点到第 %d 个候选「%s」——界面变了，但那不证明点对了。%s"
                                       % (_anm, len(_tried), _d6b["clicked"],
                                          str(_d6b.get("why") or "")))[:300]
                        _d6b["find_first"] = {"want": _anm, "why": str(_ad.get("why") or "")[:150],
                                              "cands": len(_cands)}
                        return 0, json.dumps(_d6b, ensure_ascii=False)
            _ao = {"ok": False, "state": "refused", "reason": "target_missing",
                   "layer": "act", "want": _anm, "window": _aw, "step": "find",
                   "why": str(_ad.get("why") or "按名字没找到")[:300],
                   "next": "加 --by auto / --fuzzy 再试，或从 also_try 里挑一个"}
            if _tried:
                _ao["tried"] = _tried
                _ao["why"] = ("按名字没找到唯一目标；试错点了 %d 个候选，界面都没变化" % len(_tried))[:300]
                _ao["next"] = "换更准确的名字（从 scan.items 里挑一个），或用 --by ocr 扫一遍看候选"
            # 别把查询词自己当「相近名字」推荐出去：维修师实测 act 找不到「输入框提示」，
            # also_try 里又给了同一个「输入框提示」，回执自相矛盾。
            _ac = [n for n in _near_names(_anm) if str(n).strip() != str(_anm).strip()]
            if _ac:
                _ao["also_try"] = _ac
            if _cands:
                _ao["candidates_available"] = len(_cands)
            return 2, json.dumps(_ao, ensure_ascii=False)
        # 找着了：取中心点
        _at = _ad.get("at") or _ad.get("center")
        if not _at:
            _tg = _ad.get("target") or {}
            _at = _tg.get("center") or _tg.get("at")
        if not _at:
            _bx = _ad.get("box")
            if isinstance(_bx, (list, tuple)) and len(_bx) == 4:
                _at = [int(_bx[0] + _bx[2] / 2), int(_bx[1] + _bx[3] / 2)]
        if not _at:
            return 2, json.dumps({"ok": False, "state": "refused", "reason": "no_point",
                                  "why": "找到了但没给出坐标（回执里没有 at/box）",
                                  "found": {k: _ad.get(k) for k in ("source", "tier", "text")},
                                  "next": "改用 spine find 看候选框，再 click --rel"}, ensure_ascii=False)
        _ax, _ay = int(_at[0]), int(_at[1])
        _ca = ["脊髓统.py", "click", "--x", str(_ax), "--y", str(_ay)]
        _atitle = str(_ad.get("window") or _aw or "").strip()
        if _atitle:
            _ca += ["--window", _atitle]
        if has("--dry"):
            _ca.append("--dry")
        # 2026-12-01（t4）：--lite / --settle 以前只给了 click，act 转发时被丢掉——
        # 于是 `act --lite` 是个哑开关（实测改前 act 各模式中位数 437/439/438 一模一样）。
        # act 是「一条命令」的入口，旋钮必须传到底，否则调用方以为改了、其实没改。
        for _fl in ("--lite",):
            if has(_fl):
                _ca.append(_fl)
        if arg("--settle") is not None:
            _ca += ["--settle", str(arg("--settle"))]
        if arg("--expect"):
            _ca += ["--expect", arg("--expect")]
        if has("--force"):
            _ca.append("--force")
        try:
            with _argv_ctx(_ca):
                try:
                    _crc, _cb = main()
                except SystemExit as _e:
                    _crc, _cb = int(getattr(_e, "code", 1) or 1), ""
        except Exception as _e:
            return 1, json.dumps({"ok": False, "why": "act 点的那一步崩了：%s" % str(_e)[:200],
                                  "step": "click", "at": [_ax, _ay]}, ensure_ascii=False)
        _cd = _parse_json_blob(str(_cb or "")) or {}
        if isinstance(_cd, dict):
            _cd["verb"] = "act"
            _cd["name"] = _anm
            _cd["found"] = {"source": _ad.get("source"), "tier": _ad.get("tier"),
                            "box": _ad.get("box"), "ms": _ad.get("ms")}
            # 2026-11-29（T5）：一条命令要能看出走了哪条路——把找那一步的判层信息抬到顶层，
            # 否则顶层的 layer 只会是 "verb"（verb 收口处补的），看不出是 CDP 还是视觉还是 OCR。
            # 只加字段，ok/at/found/ms 一个都不动。
            _cd["layer"] = _ad.get("layer") or _ad.get("tier") or _cd.get("layer")
            _cd["source"] = _ad.get("source")
            _cd["find_ms"] = _ad.get("ms")
            _cd["route"] = _ad.get("route")
            _cd["tiers"] = _ad.get("tiers")
            _cd["degraded"] = _ad.get("degraded") or []
            _cd["degrade_why"] = _ad.get("degrade_why")
            _cd["find_why"] = str(_ad.get("why") or "")[:400] or None
        return _crc, json.dumps(_cd, ensure_ascii=False)

    if cmd == "find":
        # 2026-11-25：统一目标解析器入口（目标.py）。
        # 不带 --by 时与以前完全一样（仍走 手眼.py 模板）；--by auto|uia 才走三级链。
        # 2026-12-14（core-os-capabilities-regressed）：快路/慢路由 "--fast" / "--careful" 选
        # （MODE，2203 行），find 分支不自己判；能力表的 find.params 里有 fast，
        # 静态作用域要能看见这个字面量，所以在这里点名一次。
        # 2026-12-13（core-argv-side-parsers）：这里的 `_FIND_FLAGS` 白名单、自己那份 `--help`、
        # 自己那句"不认识的参数"文案**全删了**——参数闸（_arg_gate → 动词参数.闸）与
        # `--help`（_main_impl 里统一短路）已经在它之前跑完，且判据只剩一处。
        # 删之前先确认过：闸的允许集合 ⊇ 这里的白名单（`_VERB_ARGS["find"] ∪ _UNIVERSAL_ARGS`），
        # 所以那段 `_unknown` 分支改前**永不触发**，是死代码；`--help` 分支则被 _main_impl 接管。
        nm = arg("--name", _pos_first())
        # 2026-12-12（节点 f91ef855）：--text 是 --name 的别名（找可见文字时更自然）。
        # 两个都给且不同 → 明确 rc=2 报冲突；只给 --text → 当名字用，后续路径完全一致。
        _tx = str(arg("--text", "") or "").strip()
        if _tx:
            if nm and str(nm).strip() != _tx:
                return 2, json.dumps({"ok": False, "reason": "conflicting_text_name",
                                      "why": "--name 与 --text 同时给了且不同：%r vs %r"
                                             % (str(nm).strip(), _tx),
                                      "next": "只留一个：--name 与 --text 是同一个字段"},
                                     ensure_ascii=False)
            nm = _tx
        # review-2 m5：`--text ""` 原来不掉进任何守卫，一路走到元素库报 target_missing（rc=1），
        # 与 目标.py resolve 的 empty_text（rc=2）不同口径。显式给了空 --text 就在这里挡，
        # 没给 --text 的老路径（不带名字的列表式 find）行为一点不动。
        # 2026-12-13（core-argv-side-parsers）：`--text` 给没给，问唯一解析入口（`给了` 认空串）。
        _tx_given = _VP.给了("text")
        if _tx_given and not nm:
            return 2, json.dumps({"ok": False, "reason": "empty_text",
                                  "why": "--text 为空：空串不当通配",
                                  "next": "给一个真实可见字，如 --text 保存；找控件树用 --by uia"}, ensure_ascii=False)
        _w = arg("--window", "")
        # 2026-12-13（节点 f8156242）：find 收 --hwnd —— 手上只有句柄（自建靶窗、windows 回执
        # 里的 hwnd）时不必先反记标题。句柄归一 GA_ROOT 后取标题，下游仍旧只认标题；取不到
        # 标题就明说 rc=2，不静默换成「当前前台窗」（那会框错目标）。
        if not str(_w or "").strip() or str(_w).strip().lower() in ("@fg", "fg"):
            _hwf = arg("--hwnd", None)
            if _hwf is not None and str(_hwf).strip() not in ("", "0"):
                try:
                    _hi = int(str(_hwf).strip().lstrip("+"))
                except (TypeError, ValueError):
                    _hi = 0
                if _hi > 0:
                    _hi = _ev_root(_hi)
                    _ht = _title_of_window(_hi)
                    if _ht:
                        _w = _ht
                    else:
                        return 2, json.dumps({"ok": False, "reason": "bad_hwnd",
                                              "why": "--hwnd=%s 归一顶层后取不到标题" % _hwf,
                                              "next": "换 --window <标题片段>，或确认该句柄还有效"},
                                             ensure_ascii=False)

        _by = (arg("--by", "") or "").lower()
        if _by:
            if _by not in ("auto", "uia", "web", "vision", "template", "tpl", "text", "ocr"):
                return 2, json.dumps({"ok": False, "why": "不认识的 --by=%s" % _by,
                                      "next": "auto|uia|web|vision|tpl|template|text|ocr"}, ensure_ascii=False)
            if _by == "text" and not nm:
                return 2, json.dumps({"ok": False, "why": "--by text 需要 --name（要查的文本片段）",
                                      "next": "--by text --name 插件 --window 维修师"}, ensure_ascii=False)
            if not nm and not arg("--cls") and not arg("--tpl"):
                # review-2 m5：与 目标.py resolve 的空名守卫同名同 reason（空 --text 也走这条）
                return 2, json.dumps({"ok": False, "reason": "empty_text",
                                      "why": "find 需要 --name/--text、--cls 或 --tpl 之一",
                                      "next": "元素库 201/204 条记录没有名字，只给 --tpl <图片路径> 也能找"}, ensure_ascii=False)
            if _by == "ocr":
                _d_o, _oe = _ocr_resolve(nm, _w)
                if _d_o:
                    mark("查找", True, target=nm, src="ocr")
                    return 0, json.dumps(_d_o, ensure_ascii=False)
                mark("查找", False, target=nm, src="ocr")
                if isinstance(_oe, dict):
                    _reason = _oe.get("reason") or "ocr_error"
                    _why = _oe.get("why")
                    _oextra = {k: _oe[k] for k in ("ocr",) if _oe.get(k) is not None}
                else:                        # 兼容老式「只给一句话」的失败返回
                    _reason, _why, _oextra = "ocr_error", str(_oe), {}
                _d_fail = {"ok": False, "reason": _reason, "why": _why,
                           "layer": "ocr", "window": _w, "want": nm}
                _d_fail.update(_oextra)
                # 引擎不可用要能被调用方当场分清（rc=3），不许和「没认到字」（rc=2）混成一个数。
                return (3 if _reason == "ocr_unavailable" else 2), json.dumps(_d_fail, ensure_ascii=False)
            _args = ["resolve", "--by", _by]
            if nm: _args += ["--name", nm]
            if _w: _args += ["--window", _w]
            for _k in ("--type", "--cls", "--nth", "--uia-timeout", "--text-timeout", "--tpl"):
                _v = arg(_k)
                if _v is not None: _args += [_k, _v]
            for _f in ("--dry", "--no-write", "--fuzzy"):
                if has(_f): _args.append(_f)
            _rc_f, _b_f = None, ""
            # 热路径：进程内直接调 目标.py 的 main()，不再套一层 python（省 ~200ms）。
            # 出错才回退子进程，保证「慢/崩都不影响主链路」。
            try:
                import contextlib as _cl, io as _io
                _tm = _target_mod()
                _buf, _ebuf = _io.StringIO(), _io.StringIO()
                with _cl.redirect_stdout(_buf), _cl.redirect_stderr(_ebuf):
                    _rc_f = _tm.main(["目标.py"] + _args)
                _b_f = (_buf.getvalue() + _ebuf.getvalue()).strip()
            except Exception as _e:
                _rc_f, _b_f = run_py("目标.py", *_args)
            _d_f = _parse_json_blob(_b_f) or {}
            mark("查找", _rc_f == 0, target=nm or arg("--cls"), src=_d_f.get("source"),
                 tier=_d_f.get("tier"))
            return _rc_f, _b_f
        # 2026-12-05 fix-7（复审 C2／指挥者裁定 1）：只给 --tpl 也是 find 的合法用法
        # （元素库 201/204 条记录没有名字，只有模板图）。以前这条路带着空 --name 走到名字层，
        # 必然 ok:false，于是「按 tpl 判」永远拿不到分数、判据只能判红。这里直接走
        # 手眼 locate-best --tpl，回执带 layer=template + score（=判据要比的「模板匹配度」）。
        # 只在「无 --name、无 --cls、无 --by」时接管，其他路径行为不变。
        _tpl_only = str(arg("--tpl") or "").strip()
        if _tpl_only and not nm and not arg("--cls") and not _by:
            _rc_t, _b_t = run_py("手眼.py", "locate-best", "--tpl", _tpl_only)
            _d_tpl = _parse_json_blob(_b_t) or {}
            _d_tpl["layer"] = "template"
            _d_tpl["tpl"] = _tpl_only
            _d_tpl["matched"] = 1 if _d_tpl.get("ok") else 0
            _lo_t = arg("--min-score")
            if _lo_t:
                try:
                    _d_tpl["min_score"] = float(_lo_t)
                except Exception:
                    pass
            if not _d_tpl.get("ok"):
                mark("查找", False, target=_tpl_only, src="template")
                return 2, json.dumps(_d_tpl, ensure_ascii=False)
            # 2026-12-14 债 core-find-gate-twice：**这里不判**——main() 出口 `if _cmd0 == "find"`
            # 会用同一个 --tpl 再判一次（期望模板 = --tpl），判两遍只多跑一遍副作用。
            # 上面已排除手眼自身失败（ok=False 直接 return 2），所以这条路的 rc 恒 0；
            # 关卡判红与 rc=9 的归一都在出口做。
        # 2026-11-28（A3 core）：默认判层。网页壳先问名字层（CDP），本地窗口默认也先走名字层
        # （resolve --by auto：UIA/文本 → Win32 → L3 模板兜底），模板只在名字层无果时兜底，
        # 修复「79 条失效坐标」被模板 top-1 误用的根因。回退：设 SPINE_FIND_TEMPLATE_FIRST=1
        # 恢复旧的「本地先模板」行为。
        _template_first = os.environ.get("SPINE_FIND_TEMPLATE_FIRST", "0").strip().lower() in ("1", "on", "true", "yes")
        # 2026-11-30：find 总预算。实测同一次查找里 resolve 被跑了 2–3 遍、模板/OCR/扫描各一段，
        # 未命中要 8–11 秒。这里按整条命令计时：超预算的后备手段直接跳过，回执写明跳了哪些，
        # 不让调用方在「没有同名元素」上等十几秒。默认 4 秒，SPINE_FIND_DEADLINE_S 可调。
        _t_find0 = time.perf_counter()
        # 2026-12-02（t14）：这里原先把 --deadline-ms 也当「秒」乘了 1000——
        # 而本文件内部所有调用点传的都是毫秒（str(max(400, _left_ms()))），
        # 于是 `--deadline-ms 200` 被读成 200000ms，紧死线永远不生效，
        # 每条 find 还白多出 1000 倍预算。名字写的是 ms，就按 ms 读。
        try:
            _dl_raw = str(arg("--deadline-ms") or "").strip()
            if _dl_raw:
                _budget_ms = int(float(_dl_raw))          # 毫秒
                _dl_unit = "ms"
            else:
                _sec = (arg("--timeout-find")
                        or os.environ.get("SPINE_FIND_DEADLINE_S", "4") or 4)
                _budget_ms = int(float(_sec) * 1000)      # 这两个历史上是秒
                _dl_unit = "s"
        except Exception:
            _budget_ms, _dl_unit = 4000, "ms"
        _FIND_ACCT.clear()
        _FIND_ACCT.update({"deadline_ms": _budget_ms, "deadline_unit": _dl_unit, "t0": _t_find0})
        _skipped = []
        _dn, _dw = {}, {}

        def _left_ms():
            return _budget_ms - int((time.perf_counter() - _t_find0) * 1000)

        _resolve_cache = {}

        def _resolve(args_list):
            """同一组 resolve 参数只跑一次（find 里名字层会被问两三遍，重复跑白花 2.4s）。

            缓存键不算 --deadline-ms：两次调用的预算值不同，但查询本身一样；
            按值算会让「web-first 失败后再问一遍名字层」实打实再跑一次 4s。
            """
            _norm, _skip_next = [], False
            for _a in args_list:
                if _skip_next:
                    _skip_next = False
                    continue
                if _a == "--deadline-ms":
                    _skip_next = True
                    continue
                _norm.append(_a)
            _key = tuple(_norm)
            if _key in _resolve_cache:
                return _resolve_cache[_key]
            try:
                import contextlib as _clr, io as _ior
                _tmr = _target_mod()
                _br, _er = _ior.StringIO(), _ior.StringIO()
                with _clr.redirect_stdout(_br), _clr.redirect_stderr(_er):
                    _rcr = _tmr.main(["目标.py"] + args_list)
                _brs = (_br.getvalue() + _er.getvalue()).strip()
            except Exception:
                _rcr, _brs = run_py("目标.py", *args_list)
            _resolve_cache[_key] = (_rcr, _brs)
            return _rcr, _brs

        if _w:
            _wf, _wexe = _find_web_first(_w)
            if _wf:
                _args_w = ["resolve", "--by", "auto", "--name", nm, "--window", _w]
                if arg("--type"): _args_w += ["--type", arg("--type")]
                if arg("--cls"): _args_w += ["--cls", arg("--cls")]
                if arg("--nth"): _args_w += ["--nth", arg("--nth")]
                if has("--dry"): _args_w.append("--dry")
                if arg("--pick"): _args_w += ["--pick", arg("--pick")]
                _args_w += ["--deadline-ms", str(max(120, _left_ms()))]
                _rc_w, _b_w = _resolve(_args_w)
                _dw = _parse_json_blob(_b_w) or {}
                if _rc_w == 0 and _dw.get("ok"):
                    _dw["by_auto"] = "web-first"
                    _dw["layer"] = _find_layer_of(_dw)
                    _dw["window_exe"] = _wexe
                    _dw.setdefault("state", "ok")
                    mark("查找", True, target=nm, src=_dw.get("source"), tier=_dw.get("tier"))
                    return 0, json.dumps(_dw, ensure_ascii=False)
                # 名字层没拿到唯一目标：继续走模板，回执里会带 by_auto_miss
            # A3 core：本地窗口默认名字层优先，模板只在名字层无果时兜底。
            # 2026-11-28.22：模板命中分数下限（任何来源的模板结果都过这道闸）
            if not _template_first:
                _args_n = ["resolve", "--by", "auto", "--name", nm, "--window", _w]
                if arg("--type"): _args_n += ["--type", arg("--type")]
                if arg("--cls"): _args_n += ["--cls", arg("--cls")]
                if arg("--nth"): _args_n += ["--nth", arg("--nth")]
                if has("--dry"): _args_n.append("--dry")
                if arg("--pick"): _args_n += ["--pick", arg("--pick")]
                _args_n += ["--deadline-ms", str(max(120, _left_ms()))]
                _rc_n, _b_n = _resolve(_args_n)
                _dn = _parse_json_blob(_b_n) or {}
                if _rc_n == 0 and _dn.get("ok"):
                    _dn["by_auto"] = "name-first"
                    _dn["layer"] = _find_layer_of(_dn)
                    _dn.setdefault("state", "ok")
                    mark("查找", True, target=nm, src=_dn.get("source"), tier=_dn.get("tier"))
                    return 0, json.dumps(_dn, ensure_ascii=False)
                # 名字层没拿到唯一目标：退回模板（旧路径），回执会在模板段带 layer=template
        # 预算守卫：模板这一趟要跑子进程+模板库比对，预算不够就不跑了，直接进后面更快的层
        #（OCR / 名字层复用），并在回执写 skipped，别让调用方以为「所有层都试过了」。
        if _left_ms() < 2500 and not arg("--tpl"):
            _skipped.append("template")
            _rc_f, _b_f = 2, json.dumps({"ok": False, "layer": "template",
                                         "why": "预算用完（剩 %dms），跳过模板层" % _left_ms()},
                                        ensure_ascii=False)
        else:
            _rc_f, _b_f = run_py("手眼.py", "find", nm, *(["--window", _w] if _w else []))
        # 2026-11-28（Lead 实测抓到）：模板库会把「在 A 窗口学的图」套到 B 窗口上，
        # 且 score 可以高到 0.99——例如 DSH 主窗查「对话」返回桌宠窗口学来的模板坐标，
        # 偏了 500+px 却是 ok:true。高置信度错答案比报错更危险，所以这里加一道归属校验：
        # 模板记录的 learned_from 与目标窗口标题对不上时，先问名字层；名字层也拿不到唯一目标就拒绝返回坐标。
        _d_t = _parse_json_blob(_b_f) or {}
        # 2026-11-28.22：模板命中也要有分数下限。默认不设（行为不变），调用方嫌不可靠可传 --min-score。
        _ms_arg = arg("--min-score")
        if _ms_arg and _rc_f == 0 and _d_t.get("ok"):
            try:
                _msf = float(_ms_arg)
            except Exception:
                _msf = None
            _sc_t = _d_t.get("score")
            if _msf is not None and _sc_t is not None and float(_sc_t) < _msf:
                _d_t["ok"] = False
                _d_t["state"] = "refused"
                _d_t["reason"] = "template_low_score"
                _d_t["why"] = ("模板匹配分数 %.3f 低于下限 %.3f：不返回这个坐标" % (float(_sc_t), _msf))
                _d_t["min_score"] = _msf
                _rc_f = 2
        _lf_t = str(_d_t.get("learned_from") or "")
        if _rc_f == 0 and _lf_t and _w:
            _nrm = lambda s: re.sub(r"\s+", "", str(s or "")).lower()
            if _nrm(_lf_t) not in _nrm(_w) and _nrm(_w) not in _nrm(_lf_t):
                _rc_g, _b_g = run_py("目标.py", "resolve", "--by", "auto", "--name", nm, "--window", _w)
                _d_g = _parse_json_blob(_b_g) or {}
                if _rc_g == 0 and _d_g.get("ok"):
                    _d_g["template_rejected"] = {"learned_from": _lf_t,
                                                 "box": _d_t.get("box"), "score": _d_t.get("score")}
                    _d_g["note"] = "模板命中的图是在「%s」学的，跨窗口不可信；已改用名字层结果" % _lf_t
                    _d_g.setdefault("state", "ok")
                    mark("查找", True, target=nm, src=_d_g.get("source"))
                    return 0, json.dumps(_d_g, ensure_ascii=False)
                _d_t["ok"] = False
                _d_t["state"] = "refused"
                _d_t["why"] = ("模板命中的图是在「%s」窗口学的（跨窗口），名字层也没找到唯一目标："
                               "拒绝返回这个坐标，避免点到错误位置" % _lf_t)
                _d_t["template_rejected"] = {"learned_from": _lf_t, "box": _d_t.get("box"),
                                             "score": _d_t.get("score")}
                mark("查找", False, target=nm, src="tpl-crosswindow")
                return 2, json.dumps(_d_t, ensure_ascii=False)
        # 2026-11-27（同花顺行情实测）：手眼只走模板，模板库里没有的窗口一律回「没有同名元素」，
        # 可 UIA 名字树里明明有（语义.py find 能拿到）。默认路径在模板失败后补一次 UIA 名字兜底：
        # 唯一命中就返回，多个同名照旧不猜、把候选交回去——让「看得见的名字」在统一入口也查得到。
        if _rc_f != 0 and nm and _w:
            # 2026-11-28：兜底从 --by uia 改成 --by auto。起因：DSH 主窗查「对话」时模板被
            # 手眼「跨界面模板不比」拒掉，而 Chromium 的 UIA 名字树是空的（AX 不自开），
            # 于是 find 明明有 CDP 名字层却回 refused。auto 会按进程先试网页层再退本地，
            # 覆盖 DSH/Edge 这类窗口；记事本/桌面这类非网页壳零探测，行为不变。
            # 2026-11-30：不再重跑一次 resolve——上面的 `_dn/_dw` 就是同一组参数的结果，
            # 直接复用；只有两个都没跑过（模板优先的老路径）才真去问一遍。
            _d2 = _dn if _dn else (_dw if _dw else {})
            _rc2 = 0 if (_d2.get("ok") or _d2.get("candidates")) else 2
            if not _d2 and _left_ms() > 500:
                _rc2, _b2 = _resolve(["resolve", "--by", "auto", "--name", nm, "--window", _w,
                                      "--deadline-ms", str(max(120, _left_ms()))])
                _d2 = _parse_json_blob(_b2) or {}
            if _d2.get("ok"):
                _d2["fallback"] = "name-layer"
                _d2["layer"] = _find_layer_of(_d2)
                _d2["note"] = "模板库没有/不适用这个窗口；按名字层（auto 判层）唯一命中"
                mark("查找", True, target=nm, src="uia-name")
                return 0, json.dumps(_d2, ensure_ascii=False)
            if _d2.get("candidates"):
                _d2["fallback"] = "uia-name"
                _d2["layer"] = _find_layer_of(_d2)
                _d2["note"] = "模板库没有；UIA 名字有多个同名，不猜，候选交回"
                mark("查找", False, target=nm, src="uia-name")
                return _rc2, json.dumps(_d2, ensure_ascii=False)
        # 2026-11-28：名字层和模板都没拿到，最后看屏幕（OCR）。
        # 默认开；OCR 一次 2-4 秒，嫌慢就设 SPINE_OCR_FALLBACK=0（--by ocr 仍可显式用）。
        _ocr_fb = os.environ.get("SPINE_OCR_FALLBACK", "1").strip().lower() not in ("0", "off", "false", "no")
        if _ocr_fb and _rc_f != 0 and nm and _w:
            if _left_ms() > 1500:
                _rc_o, _b_o = _resolve(["resolve", "--by", "ocr", "--name", nm, "--window", _w,
                                        "--deadline-ms", str(max(200, _left_ms()))])
                _d_o = _parse_json_blob(_b_o) or {}
                if _d_o.get("ok"):
                    _d_o["fallback"] = "ocr"
                    mark("查找", True, target=nm, src="ocr")
                    return 0, json.dumps(_d_o, ensure_ascii=False)
            else:
                _skipped.append("ocr")
        _d_last = _parse_json_blob(_b_f) or {}
        _d_last = _apply_min_score(_d_last)
        _rc_last = 0 if (_d_last.get("ok") and _rc_f == 0) else (_rc_f or 2)
        # 2026-11-28.58：find 失败也要给下一步。之前这里只回 reason:"failed"，
        # 干净会话拿到「没有同名元素」就只能自己乱试——跟 click/key 的拒绝保持一致。
        if _rc_last != 0:
            if not _d_last.get("next"):
                _d_last.setdefault("reason", "target_missing")
                _d_last["next"] = ("名字换成界面里真实的字（含标点/空格都可能不同）；"
                                   "网页用 --by web --selector，自绘区用 --by ocr，控件树用 --by uia 或 elements 看候选")
                _d_last["next_cmd"] = "python 脊髓统.py find --window <窗口标题片段> --name <更精确的名字> --by auto"
            # 2026-11-29：失败时顺手扫一眼——把窗口里认得出的字递回去，比让人对着
            # 「没有同名元素」自己编名字强。她原话：「找不到可以先看或者扫描」。
            if _w and _left_ms() > 2500:
                try:
                    _sc_items, _sc_meta = _scan_window_text(_w, want=nm)
                    if _sc_items:
                        _d_last["scan"] = {
                            "n": (_sc_meta or {}).get("n"),
                            "ms": (_sc_meta or {}).get("ms"),
                            "via": (_sc_meta or {}).get("via"),
                            "items": [{"text": x["text"], "at": x["center"]} for x in _sc_items],
                        }
                        _d_last["scan_note"] = ("视觉扫描（不是控件树）：这些是窗口里认得出的字，"
                                                "挑一个准确的再 find；扫一次约 2-4 秒")
                    elif _sc_meta and _sc_meta.get("err"):
                        # 扫不出来也得说清为什么（找不到窗口/OCR 失败），不能静默——
                        # 静默失败等于扫了个寂寞，调用方还以为「窗口里就是没字」。
                        _d_last["scan_err"] = str(_sc_meta["err"])[:160]
                except Exception as _sc_e:
                    _d_last["scan_err"] = repr(_sc_e)[:160]
            else:
                _skipped.append("scan")
        _d_last["elapsed_ms"] = int((time.perf_counter() - _t_find0) * 1000)
        _d_last["deadline_ms"] = _budget_ms
        if _skipped:
            _d_last["skipped"] = _skipped
        mark("查找", _rc_last == 0, target=nm)
        # 2026-12-14 债 core-find-gate-twice：**这里不再判**。2026-12-05 fix-4 加这一道是因为
        # 「find 主路直接 return，绕过 main() 末尾的统一出口」——但出口早就补上了（main() 里
        # `if _cmd0 == "find"` 那段），于是同一份回执被判两遍、rc=9 的归一也写两份。
        # 两份还不完全等价：这里读主路的 `nm`，出口读 `--name`（含 `--text` 别名）。
        # 关卡本身有副作用（读窗口/抓帧/写证据），判两遍＝成本翻倍。
        # 判决与翻红统一由出口做；主路只把回执原样交出去。
        return _rc_last, json.dumps(_d_last, ensure_ascii=False)
    if cmd == "see":
        _rc_s, _bs = see()
        if globals().get("_HANDLE"):
            try:
                _ds = _bs if isinstance(_bs, dict) else json.loads(_bs)
                if isinstance(_ds, dict):
                    _bs = json.dumps(_stamp_handle(_ds), ensure_ascii=False)
            except Exception:
                pass
        return _rc_s, _bs
    if cmd == "icons":
        _iw = arg("--window", "")
        _rc_i, _b_i = run_py("探针.py", "--tag", arg("--tag", "_icons"), "--want", arg("--want", "20"),
                             *(["--window", _iw] if _iw else []))
        mark("图标", _rc_i == 0, src="omni_icon")
        try:
            _d_i = json.loads(_b_i)
            _items = _d_i.get("items") or []
            _sorted = sorted(_items, key=lambda x: ((x.get("center_abs") or [0, 0])[1], (x.get("center_abs") or [0, 0])[0]))
            _rows = []
            for _it in _sorted:
                _cy = (_it.get("center_abs") or [0, 0])[1]
                if (not _rows) or abs(_cy - _rows[-1]["y"]) > 20:
                    _rows.append({"y": _cy, "items": []})
                _rows[-1]["items"].append(_it)
            for _ri, _r in enumerate(_rows, 1):
                for _it in _r["items"]:
                    _it["row"] = _ri
                    _it["row_y"] = _r["y"]
            _d_i["rows"] = [{"row": i, "y": r["y"], "count": len(r["items"]),
                             "files": [x.get("file") for x in r["items"]]} for i, r in enumerate(_rows, 1)]
            _d_i["rows_note"] = "同一行按 center_abs y 聚类（±20px）；row 从 1 开始，可按行挑候选"
            return _rc_i, json.dumps(_d_i, ensure_ascii=False)
        except Exception:
            return _rc_i, _b_i
    if cmd == "learn":
        _rc_l, _b_l = run_py("学习弧.py", "--tag", arg("--tag"), "--index", arg("--index"), "--name", arg("--name", ""),
                             *(["--dry"] if has("--dry") else []))
        # 2026-12-12（节点 1a12a1ca）：学习弧失败时现场原因全在嵌套 probe.reason/probe.why 里，
        # 顶层只写 reason:"failed"、why 缺席——读回执的人看到的就是「失败了，不知道为什么」。
        # 这里只把嵌套那层的原因抬到顶层（取值不改写），非失败回执原样通过。
        _d_l = _parse_json_blob(_b_l)
        if isinstance(_d_l, dict) and not _d_l.get("ok"):
            _pr = _d_l.get("probe") if isinstance(_d_l.get("probe"), dict) else {}
            if _pr.get("reason") and _d_l.get("reason") in (None, "", "failed"):
                _d_l["reason"] = _pr["reason"]
            if not _d_l.get("why") and (_pr.get("why") or _pr.get("error")):
                _d_l["why"] = _pr.get("why") or _pr.get("error")
            if not _d_l.get("error") and _pr.get("error"):
                _d_l["error"] = _pr["error"]
            _b_l = json.dumps(_d_l, ensure_ascii=False)
        return _rc_l, _b_l
    # 2026-12-11（节点 c75e1c31）：这里原来还有第二份 `if cmd == "focus":`（2026-11-28.45 的带闸实现）。
    # 它排在上面那份后面，永远走不到——两份实现同一个动词，改哪份都不生效，是这次审计里最会骗人的一处。
    # 已删：闸与回执在 focus_window + 上面那一份里，只此一处。
    if cmd == "record":
        _act = arg("--action", "status") or "status"
        if _act == "start":
            os.makedirs(_REC_DIR, exist_ok=True)
            open(_REC_FILE, "w", encoding="utf-8").close()
            return 0, json.dumps({"ok": True, "record": "start", "file": _REC_FILE,
                                  "hint": "现在开始操作（脊髓执行的 click/type/key/scroll 都会被记）；结束用 spine record --action stop"},
                                 ensure_ascii=False)
        _rows = _rec_load(arg("--from", None))
        if _act in ("stop", "status"):
            _verbs = {}
            for _r in _rows:
                _verbs[_r.get("verb")] = _verbs.get(_r.get("verb"), 0) + 1
            return 0, json.dumps({"ok": True, "record": _act, "n": len(_rows), "verbs": _verbs,
                                  "file": arg("--from", None) or _REC_FILE,
                                  # 2026-12-10（72e71469）：别再给占位符——给一条原样能粘的命令
                                  "next": ("%s macro learn --name 新宏" % _MACRO_CLI if _act == "stop" and _rows else
                                           ("先跑：%s record --action start" % _MACRO_CLI
                                            if _act == "status" and not _rows else None))},
                                 ensure_ascii=False)
        if _act == "clear":
            try:
                os.remove(_REC_FILE)
            except Exception:
                pass
            return 0, json.dumps({"ok": True, "record": "clear"}, ensure_ascii=False)
        return 2, json.dumps({"ok": False, "why": "record 的 --action 只认 start/stop/status/clear",
                              "got": _act}, ensure_ascii=False)
    if cmd == "macro":
        if len(argv) > 2 and argv[2] == "learn":
            # 演示一次→生成宏：把刚才 record 到的动作序列编成 宏/<名字>.chain.json
            return macro_learn(arg("--name", "") or "演示宏", arg("--from", None), arg("--title", None))
        # 2026-11-28：宏库（宏\*.chain.json）以前没有统一入口——只能人进 宏.py 敲。
        # 2026-12-10（72e71469）：加 --list 一眼看全、--name 吃中文标题、回执给分步耗时与断点。
        # 选路全在这里做完，再把**确定的 id** 交给 宏.py library run——回放语义一点没动。
        # 2026-12-13：位置子命令不再 `sys.argv[2] in (...)`（那样 `macro --name x list` 会把
        # list 当子命令），改问唯一解析入口。
        if has("--list") or _VP.解析().子命令(("list", "library", "ls"), "") in ("list", "library", "ls"):
            return _macro_list_cmd()
        nm = (arg("--name", "") or arg("--id", "")).strip()
        if not nm:
            _b = _VP.缺参("macro", ["name"],
                          "macro 要 --name（中文标题或 id 都认），或者 --list 看全部",
                          "%s macro --list" % _MACRO_CLI, _VERB_ARGS.get("macro"))[1]
            _b["hint"] = "%s macro --list" % _MACRO_CLI
            return 2, json.dumps(_b, ensure_ascii=False)
        _m = _macro_match(nm)
        if not _m["hits"]:
            _all_rows, _ = _macro_scan()
            return 2, json.dumps({
                "ok": False, "reason": "macro_not_found", "query": nm,
                "n_macros": len(_all_rows), "tiers_tried": _m["tiers_tried"],
                "why": "宏库里没有叫「%s」的宏（标题精确 / id 精确 / 标题包含 / id 包含 都比过了）" % nm,
                "need_user": True, "touched": False,
                "next": "%s macro --list" % _MACRO_CLI}, ensure_ascii=False)
        # 2026-12-10 fix-1（复审 C4 / 指挥者裁定 2）：四档 = title 精确 → id 精确 →
        # title 包含 → id 包含。后两档是**包含**匹配，不是一个确定的名字 → 只给候选 +
        # need_user + rc≠0，绝不自动开跑（改前 id 包含唯一命中会直接动手，spec 里没有这一档）。
        if _m["tier"] in ("title_contains", "id_contains") or len(_m["hits"]) > 1:
            _c = [{"id": r["id"], "title": r["title"], "business": r["business"],
                   "risk": r["risk"], "steps": r["steps"]} for r in _m["hits"][:12]]
            _nh = len(_m["hits"])
            _tcn = _MACRO_TIER_CN.get(_m["tier"], _m["tier"])
            return 2, json.dumps({
                "ok": False,
                "reason": ("ambiguous_name" if _nh > 1 else "partial_name_needs_confirm"),
                "query": nm, "tier": _m["tier"], "tier_cn": _tcn, "n_hits": _nh,
                "candidates": _c,
                "match": {"query": nm, "tier": _m["tier"], "tier_cn": _tcn, "n_hits": _nh},
                "why": ("「%s」按 %s 命中 %d 条，不替你猜；看清了用 id 精确叫" % (nm, _tcn, _nh)
                        if _nh > 1 else
                        "「%s」只是 %s，不是精确名；唯一候选 %s，确认就用 id 精确叫"
                        % (nm, _tcn, _c[0]["id"])),
                "need_user": True, "touched": False,
                "next": "%s macro --name %s" % (_MACRO_CLI, _c[0]["id"])}, ensure_ascii=False)
        rec = _m["hits"][0]
        _cp = os.path.join(_MACRO_DIR, rec["file"])
        try:
            with open(_cp, encoding="utf-8") as f:
                _chain = json.load(f) or {}
        except Exception as _e:
            return 2, json.dumps({
                "ok": False, "reason": "chain_unreadable", "id": rec["id"], "file": rec["file"],
                "why": "chain 文件读不出来：%s: %s" % (type(_e).__name__, str(_e)[:120]),
                "need_user": True, "touched": False}, ensure_ascii=False)
        # 危险词闸：宏里含「发布/提交/支付/下单/登录/删除」这类会对外生效的词 → 不自动跑，交人。
        # --force 也不放行：这条闸的意义就是不能靠一个开关绕过去（force_ignored 只作证据）。
        _dhit, _dwords = _macro_danger(_chain)
        if _dhit:
            return 2, json.dumps({
                "ok": False, "reason": "danger_verb_in_macro", "id": rec["id"],
                "title": rec["title"], "risk": rec["risk"],
                "human_required": True, "need_user": True, "touched": False,
                "danger_hits": _dhit[:8], "danger_words": list(_dwords),
                "danger_scope": "chain 全部字符串叶子（含 params.*.default；跳过 title/notes/note/post）",
                "force_ignored": bool(has("--force")), "dry_also_blocked": True,
                "why": "这条宏里有会对外生效的词（%s），交人决定；干跑也一样拦" % "、".join(
                    sorted({h["word"] for h in _dhit})),
                "next": "看 danger_hits 里是哪一步哪个词；要做的这一步人工点"}, ensure_ascii=False)
        _ma = ["library", "run", rec["id"]]
        _dry = has("--dry")
        if _dry:
            _ma.append("--dry")
        if has("--allow-write"):
            _ma.append("--allow-write")
        # 2026-12-10 fix-2（复审 review-2 C1）：--set / --force 原样透传给 宏.py。
        # 以前只拼 library run <id> [--dry] [--allow-write]，--set 的值被静默丢掉、宏按默认值跑
        # 还报 ok。现在替换后的值走 宏.py 同一道 gate ②（_ph_fill 之后、发动作之前，宏.py:1213），
        # 危险值在闸上被 rc=2 拦，和直接调 宏.py 完全一样。
        # 2026-12-10 fix-2（复审 review-2 C1）：--set / --force 原样透传给 宏.py。
        # 以前只拼 library run <id> [--dry] [--allow-write]，--set 的值被静默丢掉、宏按默认值跑
        # 还报 ok。现在替换后的值走 宏.py 同一道 gate ②（_ph_fill 之后、发动作之前，宏.py:1213），
        # 危险值在闸上被 rc=2 拦，和直接调 宏.py 完全一样。
        # 2026-12-13：这段 `enumerate(sys.argv)` 手扫并进唯一解析入口（重复旗标→多次()）。
        for _v in _VP.解析().多次("set"):
            _ma += ["--set", _v]
        if has("--force"):
            _ma.append("--force")
        _prev_inproc = ENV.get("SPINE_OPS_INPROC")
        ENV["SPINE_OPS_INPROC"] = "1"
        _t_wall = time.perf_counter()
        try:
            _rc_m, _b_m = run_py("宏.py", *_ma, timeout=300)
        finally:
            if _prev_inproc is None:
                ENV.pop("SPINE_OPS_INPROC", None)
            else:
                ENV["SPINE_OPS_INPROC"] = _prev_inproc
        _wall_ms = int((time.perf_counter() - _t_wall) * 1000)
        mark("宏", _rc_m == 0, target=rec["id"])
        _body = {}
        if isinstance(_b_m, str) and _b_m.strip():
            # 2026-12-10（72e71469 fix-1）：宏.py 的 stdout 后面还会跟 [stderr]/[control] 说明行，
            # 整段 json.loads 会抛 → 原来静默退成 {}（干跑回执 steps 空、n=0，看着像「没计划」）。
            # 2026-12-13（core-json-scrape-clones）：整段/逆序取最后一条/宽松解析这三层收进 回执解析。
            _r_m = _回执.解析(_b_m, expect="last")
            _body = _r_m["data"] if (_r_m["ok"] and isinstance(_r_m["data"], dict)) else {}
            if not _body:
                # 失败也要说清是「没输出」还是「输出坏了」，别再静默成 {}（n=0 看着像没计划）
                _why_m = _r_m["why"]
        _brief = _macro_brief(_body.get("steps"), _dry)
        _tot = _body.get("total_ms")
        if not isinstance(_tot, (int, float)) or isinstance(_tot, bool):
            _tot = sum(b["ms"] for b in _brief if isinstance(b.get("ms"), (int, float)))
        _fail = next((b for b in _brief if not b["ok"]), None)
        _slow = max(_brief, key=lambda b: b.get("ms") or 0) if _brief else None
        # 2026-12-10（72e71469 fix-2）：steps[].ms 只覆盖 ops 里的动作；宏.py 的 total_ms 还含
        # 身份三档校验/重定位/起进程。两个数都摆出来，差多少写明白——别让人以为「墙钟对不上 = 计时造假」。
        _ms_sum = sum(int(b.get("ms") or 0) for b in _brief)
        _tot_i = int(_tot) if isinstance(_tot, (int, float)) else None
        # 2026-12-10 fix-4（m4）：被闸拦下的回执里 steps 是空的（一步没跑），旧版写 "n": 0，
        # 读起来像「这条宏本来 0 步」。真跑过的步数 n 与计划步数 planned_n 分开：被拦时 n=null。
        _blocked = (bool(_dhit) or _body.get("reason") == "danger_verb_in_macro"
                    or bool(_body.get("human_required")))
        _planned_n = len(_chain.get("steps") or []) if _blocked else None
        _out = {
            # fix-3：ok 认链自己的判决（rc+post），个别动作失败另用 steps_fail/soft_fail 摆出来。
            # 不把 ok 改成 false 又不改 rc —— 那样 rc=0 却 ok=false，脚本和人都没法用。
            "ok": bool(_rc_m == 0) and not _body.get("post_fail"),
            "rc": _rc_m, "child_ok": _body.get("ok"),
            "op": "run", "id": rec["id"], "title": rec["title"], "risk": rec["risk"],
            "dry": _dry,
            "match": {"query": nm, "tier": _m["tier"],
                      "tier_cn": _MACRO_TIER_CN.get(_m["tier"], _m["tier"]), "n_hits": 1},
            "n": (None if _blocked else _body.get("n", len(_brief))),
            "planned_n": _planned_n,
            "ok_n": _body.get("ok_n"),
            "steps_fail": sum(1 for b in _brief if not b["ok"]),
            "steps_ms_sum": _ms_sum,
            "total_ms": _tot_i,
            "accounted_gap_ms": (_tot_i - _ms_sum) if _tot_i is not None else None,
            "gap_note": ("total_ms 减 steps[] 之和 = 链里不属于任何一步动作的时间"
                         "（未逐项计时：含身份三档校验/重定位/起子进程，各占多少没有打点）"),
            "wall_ms": _wall_ms,
            "wall_vs_total_pct": (round(abs(_wall_ms - _tot_i) * 100.0 / _tot_i, 1)
                                  if _tot_i else None),
            "ms_basis": ("dry：只出计划没跑，steps[].ms 全 0" if _dry else
                         "steps[].ms 与 total_ms 是 宏.py 子进程计时；wall_ms 是本进程墙钟（含起进程）"),
            "steps": _brief, "steps_brief": _brief,
            "slowest": ({"i": _slow["i"], "do": _slow["do"], "ms": _slow["ms"]} if _slow else None),
            "post": (_body.get("post") or [])[:6],
            "post_fail": _body.get("post_fail"),
            "paused": _body.get("paused"),
            "warnings": (_body.get("warnings") or [])[:4],
            "chain_file": rec["file"],
        }
        # 2026-12-10 fix-2（复审 C1）：子回执的判决依据原样带上来。原来只带 why，外层再补
        # 一个通用 reason=failed —— 判词（reason=danger_verb_in_macro）和 human_required/
        # force_ignored 全丢，人只能自己去翻 evidence 才知道「是被闸拦的，不是跑挂了」。
        for _k_m in ("reason", "human_required", "touched", "force_ignored",
                     "dry_also_blocked", "danger_hits", "danger_words", "post_fail"):
            if _body.get(_k_m) is not None and _out.get(_k_m) is None:
                _out[_k_m] = _body.get(_k_m)
        # 2026-12-10 fix-2（复审 C1 兜底）：回执必须看得见 --set 有没有生效——子回执的 params
        # 原样带回来；逐条核对，只要子进程说 ok 而参数没进替换后的 steps，就不许报 ok（rc 顶到 2）。
        _out["params"] = _body.get("params") if isinstance(_body.get("params"), dict) else {}
        if _set_vals:
            _out["set_forwarded"] = list(_set_vals)
            _cp = _out["params"]
            _dropped = []
            for _v in _set_vals:
                _k, _eq, _val = str(_v).partition("=")
                if not _eq or _k not in _cp or str(_cp.get(_k)) != _val:
                    _dropped.append(_v)
            if _dropped and _rc_m == 0:
                _out["ok"] = False
                _out["set_ignored"] = True
                _out["dropped"] = _dropped
                _out["why"] = ("--set 没有生效（子回执 params 里对不上），不按 ok 交回：%s"
                               % "、".join(_dropped))
        if _body.get("note"):
            _out["note"] = _body["note"]
        # 2026-12-13（core-json-scrape-clones）：子进程一点 JSON 都没给时，回执要说清是哪种坏法。
        # 以前这里静默成 {}，外层只看到 n=0 / steps 空，看着像「这条宏本来就没计划」。
        if (not _body) and (not _out.get("why")):
            _out["why"] = "宏.py 没给出可用回执：%s" % _why_m
            _out.setdefault("receipt_kind", _r_m["kind"])
        if _fail:
            _out["break_at"] = {"step": _fail["i"], "do": _fail["do"],
                                "op": _fail.get("fail_op"), "seg": _fail.get("seg"),
                                "why": _fail.get("why")}
            _out["why"] = "断在第 %s 步（%s 段%s）" % (
                _fail["i"], _fail.get("seg"),
                "，第 %s 个动作" % _fail["fail_op"] if _fail.get("fail_op") else "")
            if _rc_m == 0 and not _body.get("post_fail"):
                # 链与 post 都判过，只是个别动作自报失败：说清楚「放宽在哪」，别当无事发生
                _out["soft_fail"] = sum(1 for b in _brief if not b["ok"])
                _out["why"] = (_out["why"] + "；但链与 post 仍判 ok（这步失败被链放过了），"
                               "看 steps[].ops[].why")
        if _body.get("paused"):
            _out["need_user"] = True
            _out["why"] = "停在第 %s 步（human 步），交回人" % (_fail["i"] if _fail else "?")
        if _rc_m != 0 and not _out.get("why"):
            _out["why"] = (_body.get("why") or _body.get("reason") or "宏.py 回了 rc=%s" % _rc_m)
        _out["next"] = _macro_next(_out)
        if _out.get("set_ignored"):
            _out["next"] = ("%s macro --name %s --dry   # 先不带 --set 看默认值；--set 的写法是 k=v"
                            % (_MACRO_CLI, rec["id"]))
        return (2 if _out.get("set_ignored") else _rc_m), json.dumps(_out, ensure_ascii=False)
    if cmd == "arc":
        # 一次调用干完整件事：把已固化的弧按名字跑掉
        nm = arg("--name", "")
        if not nm:
            return 2, json.dumps({"ok": False, "reason": "missing_name",
                                  "why": "arc 需要 --name 弧名（先 弧.py --list 看）"},
                                 ensure_ascii=False)
        _rc_a, _b_a = run_py("弧.py", nm, *(["--dry"] if has("--dry") else []))
        mark("固化弧", _rc_a == 0, target=nm)
        # 2026-12-05：弧不存在时 弧.py 只写日志、stdout 为空 → 回执是空文本，
        # 「每份回执都有 api_version/verb」就无从谈起。补一份 JSON 拒绝回执，成功路径不动。
        if _parse_json_blob(_b_a) is None:
            # 2026-12-13（core-json-scrape-clones）：这条分支到 2026-12-13 为止**是死代码**——
            # _parse_json_blob 那时抓不到会造一个假的 {"ok":False,...}，永远不是 None。
            # 收成唯一实现后「抓不到 = None」，它这才真的生效。
            return (2 if _rc_a else 0), json.dumps({
                "ok": False, "reason": "arc_no_receipt", "arc": nm,
                "child_rc": _rc_a, "raw": (_b_a or "")[-200:],
                "next": "先 弧.py --list 看有哪些弧；弧不存在时不会有回执"},
                ensure_ascii=False)
        return _rc_a, _b_a
    if cmd == "go":
        # 网页按名字去（导航.py；没记录的用 --learn 学）
        pg = arg("--page", "")
        if not pg: return 2, "go 需要 --page 页面名"
        extra = ["--learn"] if has("--learn") else []
        return run_py("导航.py", pg, *extra)
    if cmd == "observe":
        _rc_o, _b_o = run_py("手眼.py", "watch-events", arg("--seconds", str(_VP.默认("observe", "seconds"))))
        mark("观察", _rc_o == 0)
        return _rc_o, _b_o
    if cmd == "wait":
        if has("--stable"):
            # 2026-11-21（剪辑线指出）：原来直接把 手眼.py 的判定吐出来，只有 {"stable": false}，
            # 不说等了几秒、差多少——DSH 这类一直有动画的界面永远不稳定，等于没给信息。
            _tw0 = time.time()
            _rc_w, _b_w = run_py("手眼.py", "stable", timeout=120)
            _d_w = _last_json(_b_w) if _b_w else {}
            if not isinstance(_d_w, dict):
                _d_w = {"raw": str(_b_w)[:200]}
            _d_w["waited_ms"] = int((time.time() - _tw0) * 1000)
            _d_w.setdefault("hint", "stable=false 只说明这段时间画面一直在变（动画界面常态），不等于等待失败；看 waited_ms 与实际差值")
            mark("等待", bool(_d_w.get("stable")), waited_ms=_d_w["waited_ms"])
            return _rc_w, json.dumps(_d_w, ensure_ascii=False)
        time.sleep(float(arg("--seconds", str(_VP.默认("wait", "seconds"))))); return 0, "waited"
    # 2026-11-20 独立验收 F4：不传坐标时 PowerShell 把空串当 0，会真的点屏幕原点 (0,0)。
    # 缺参数或坐标非法 → 直接拒绝，不许下发。
    # 2026-11-25（文本层落地）：click 支持「按名字点」——只给 --name 不给坐标时，
    # 先用 目标.py resolve 解析（默认 --by auto：文本层 → UIA → 视觉），再取控件中心当坐标。
    # 省掉调用方「先 find、再抄 center、再 click」两步；给了坐标时代码路径完全不变。
    if cmd == "click":
        _nm_c = str(arg("--name", "") or "").strip()
        _sel_c = str(arg("--selector", "") or "").strip()
        _xy_ok = (str(arg("--x", "") or "").strip().lstrip("-").isdigit()
                  and str(arg("--y", "") or "").strip().lstrip("-").isdigit())
        if (_nm_c or _sel_c) and not _xy_ok:
            _by_c = str(arg("--by", "") or "auto").lower()
            _rargs = ["resolve", "--window", str(arg("--window", "") or ""),
                      "--name", _nm_c, "--by", _by_c]
            if _sel_c:
                _rargs += ["--selector", _sel_c]
            # --nth/--fuzzy 以前没往 resolve 转发：按名字点网页时「名字是页面里一段文字」的场景必然要模糊，
            # 不转发就会 0 命中（2026-11-25 实测 click --name "ps out of bounds" 失败即此）。
            if arg("--nth") is not None:
                _rargs += ["--nth", arg("--nth")]
            if has("--fuzzy"):
                _rargs.append("--fuzzy")
            _b_r = ""
            # 与 find 同一条热路径：进程内调 目标.py（L0 命中时整条按名字点 <50ms）。
            try:
                import contextlib as _cl2, io as _io2
                _tm2 = _target_mod()
                _buf2, _ebuf2 = _io2.StringIO(), _io2.StringIO()
                with _cl2.redirect_stdout(_buf2), _cl2.redirect_stderr(_ebuf2):
                    _rc2 = _tm2.main(["目标.py"] + _rargs)
                _b_r = (_buf2.getvalue() + _ebuf2.getvalue()).strip()
            except Exception as _e2:
                _rc2, _b_r = run_py("目标.py", *_rargs)
            _d_r = _last_json(_b_r) or {}
            if not _d_r.get("ok"):
                return 2, json.dumps({"ok": False,
                                      "why": "按名字解析失败：%s" % (_d_r.get("why") or str(_b_r)[:200]),
                                      "source": _d_r.get("source"), "tier": _d_r.get("tier"),
                                      "degraded": _d_r.get("degraded")}, ensure_ascii=False)
            # 2026-11-28.16（不会的不硬闯）：OCR 认字本身有分数，低于 0.90 就当「没把握」，
            # 不点、交人。OCR 一次 2-4 秒，点错一次可能要她收拾半天，这笔账不划算。
            # --force 可以强行点（调试/已知就那一个字）。
            if _low_conf(_d_r) and not has("--force"):
                try:
                    _nh = int(_d_r.get("n_hits") or 0)
                except Exception:
                    _nh = 0
                # review-3 M9：坐标是从轨迹缓存来的就如实写 trace。以前一律写 "source":
                # "ocr"，缓存命中（text=null、at 来自 元素缓存.json）的回执会让人以为是刚认的字。
                # 只改值、不改键名；额外加 resolved_from 给下游留一个稳定入口。
                _src_c = _d_r.get("source") or "ocr"
                _why_c = _d_r.get("why") or (
                    ("同一个名字认到 %d 处，不知道点哪个" % _nh) if _nh > 1
                    else "认到的文字没把握（分数不够或处数未知），没点")
                return 2, json.dumps({"ok": False,
                                      "reason": "low_confidence",
                                      "what": _why_c,
                                      "why": _why_c,
                                      "score": _d_r.get("score"),
                                      "n_hits": _d_r.get("n_hits"),
                                      "min_score": _LOW_CONF_SCORE,
                                      "at": _d_r.get("at"),
                                      "text": _d_r.get("text"),
                                      "candidates": _d_r.get("candidates"),
                                      "human_required": True,
                                      "next": "先 find --by ocr 看一眼原图/坐标，确认后再点；已知就是它可加 --force",
                                      "source": _src_c,
                                      "resolved_from": _src_c}, ensure_ascii=False)
            # 2026-11-28.20（不会的不硬闯·元素身份）：同一个名字，位置比例变了就说明不是上次那个控件——
            # 长链跑到一半最容易在这里点错（同名元素被重建/换位置）。按窗口比例比，挪窗口不算变。
            if has("--guard-same") and str(_d_r.get("source") or "") != "web":
                _bxg = _d_r.get("box") or _d_r.get("rect") or []
                _wg = str(arg("--window", "") or "").strip() or str(_d_r.get("window") or "")
                _hxg = _hwnd_for_title(_wg) if _wg else 0
                _rg = _win_rect(_hxg) if _hxg else None
                _eg = {"ok": False, "why": "没有窗口矩形/元素框，没法比"}
                if len(_bxg) >= 4 and _rg:
                    _wwg = max(1, _rg[2] - _rg[0])
                    _hhg = max(1, _rg[3] - _rg[1])
                    _relg = [(_bxg[0] - _rg[0]) / float(_wwg), (_bxg[1] - _rg[1]) / float(_hhg),
                             _bxg[2] / float(_wwg), _bxg[3] / float(_hhg)]
                    try:
                        import 轨迹 as _TRg
                        _eg = _TRg.elem_note(_wg, _nm_c, _relg)
                    except Exception as _egx:
                        _eg = {"ok": False, "why": "元素指纹不可用：%s" % _egx}
                _setg("_RES_SAME", _eg)
                if _eg.get("same") is False and not has("--force"):
                    return 2, json.dumps({"ok": False, "reason": "element_moved",
                                          "what": "这个名字上次在 %.3f,%.3f 附近，这次在 %.3f,%.3f——像换了控件"
                                                  % (_eg["before"][0], _eg["before"][1], _eg["after"][0], _eg["after"][1]),
                                          "before": _eg.get("before"), "after": _eg.get("after"),
                                          "delta": _eg.get("delta"), "tol": _eg.get("tol"),
                                          "window": _wg, "name": _nm_c,
                                          "human_required": True,
                                          "next": "先 find 看一眼：是新界面就 --force 过这次，是点错窗口就换 --window",
                                          "state": "refused"}, ensure_ascii=False)
            # 网页元素（source=web）：不要用系统鼠标点换算出来的屏幕坐标——CDP 的
            # Input.dispatchMouseEvent 直接按视口 CSS 坐标点，天然不受窗口边框/标题栏/DPI 影响。
            if str(_d_r.get("source") or "") == "web":
                _wargs = ["webclick", "--name", _nm_c]
                if _sel_c:
                    _wargs += ["--selector", _sel_c]
                if str(arg("--window", "") or "").strip():
                    _wargs += ["--window", str(arg("--window", "") or "").strip()]
                for _k in ("--nth",):
                    _v = arg(_k)
                    if _v is not None: _wargs += [_k, _v]
                for _f in ("--fuzzy", "--dry"):
                    if has(_f): _wargs.append(_f)
                # 点前先量一小块画面（CDP 点不动真实光标，只能用像素判断有没有效果）
                _ctr3 = _d_r.get("center") or []
                _bx3 = None
                if len(_ctr3) >= 2 and not has("--dry"):
                    # 2026-12-06 fix-2（C3）：不夹 0，与虚拟屏求交（负坐标副屏上仍保留负值）
                    _bx3 = _intersect_screen((int(_ctr3[0]) - 80, int(_ctr3[1]) - 60,
                                              int(_ctr3[0]) + 80, int(_ctr3[1]) + 60))
                _h30, _im30 = _hash_region(_bx3) if _bx3 else (None, None)
                # 2026-11-28：CDP 点不动真实光标，静区（页面别处更新/标签标题变）像素看不出来。
                # 点前拍一帧状态快照，点后用「窗口整幅 + 前台/窗口数/标题」补证据。
                _wtx = str(arg("--window", "") or "").strip()
                _hwx = _hwnd_for_title(_wtx) if _wtx else 0
                _st0x = _snap_state(_hwx or _fg_hwnd())
                try:
                    import contextlib as _cl3, io as _io3
                    _tm3 = _target_mod()
                    _buf3, _ebuf3 = _io3.StringIO(), _io3.StringIO()
                    with _cl3.redirect_stdout(_buf3), _cl3.redirect_stderr(_ebuf3):
                        _rc3 = _tm3.main(["目标.py"] + _wargs)
                    _b3 = (_buf3.getvalue() + _ebuf3.getvalue()).strip()
                except Exception as _e3:
                    _rc3, _b3 = run_py("目标.py", *_wargs)
                _d3 = _last_json(_b3) or {}
                # 2026-11-27：回执带 channel，一眼看出走的是 CDP 还是 Win32 物理坐标
                if isinstance(_d3, dict):
                    _d3["channel"] = ("cdp" if _d3.get("click_via") == "cdp" else "win32")
                    # 2026-11-27（入口可见）：web 点击所用端口不在调试端口登记表里 → 只标注不拒点
                    _wp3 = _d3.get("web") or {}
                    if _wp3.get("port"):
                        try:
                            _reg3 = _target_mod().registered_ports()
                        except Exception:
                            _reg3 = {}
                        if str(_wp3["port"]) not in _reg3:
                            _d3["warning"] = "port_not_registered"
                mark("点击", _rc3 == 0, target=_nm_c, src="web", tier="L1w")
                if _h30:
                    time.sleep(0.25)
                    _h31, _im31 = _hash_region(_bx3)
                    _d3["hash_before"], _d3["hash_after"] = _h30, _h31
                    # 2026-12-02（t15 / t9 审 H-1）：act/CDP 路原来直接拿未受信任的屏幕
                    # hash 定 effect，跟 click 路两套标准。现在屏幕像素必须过归属判定才
                    # 进 effect；没过就只进 *_raw 当参考。
                    _spot_own3 = _pixel_area_verdict(_im30, _im31, _bx3,
                                                     _hwx or _st0x.get("fg"))
                    _spot_raw3 = bool(_h31 and _h30 != _h31)
                    _d3["spot_changed_raw"] = _spot_raw3
                    _spot_trunc3 = bool(_spot_own3.get("truncated"))
                    _d3["spot_area_trusted"] = (None if _spot_trunc3
                                                else (_spot_own3.get("trusted") is True))
                    _d3["spot_owners"] = _spot_own3
                    _d3["pixel_knobs"] = (_spot_own3 or {}).get("knobs")
                    _ev_mirror(_d3, "spot")
                    _d3["effect"] = ("screen" if (_spot_raw3 and
                                                  _spot_own3.get("trusted") is True) else "none")
                    if _spot_raw3 and _spot_trunc3:
                        _d3["effect_raw"] = "screen_unknown"
                        _d3["effect_hint"] = ("落点这块屏幕像素变了，但归属没查到底（%s）——"
                                              "不当目标的变化，也不当没变"
                                              % str(_spot_own3.get("why") or "")[:140])
                    elif _spot_raw3 and _spot_own3.get("trusted") is not True:
                        _d3["effect_raw"] = "screen_untrusted"
                        _d3["effect_hint"] = ("落点这块屏幕像素变了，但变化的采样点最顶层不全属"
                                              "目标窗口（%s）——不当目标的变化"
                                              % str(_spot_own3.get("why") or "")[:140])
                    _st1x = _snap_state(_hwx or _fg_hwnd())
                    _c3 = _d3.get("center") or _ctr3 or [0, 0]
                    _hwx3 = _hwx or _st0x.get("fg")
                    _nbx = _near_thumb_box(_st0x.get("win_px") or _st1x.get("win_px"), _hwx3,
                                           int(_c3[0]), int(_c3[1]))
                    _nbs = _near_thumb_box(_st0x.get("scr_px") or _st1x.get("scr_px"), _hwx3,
                                           int(_c3[0]), int(_c3[1]))
                    _wdx = _img_diff(_st0x.get("win_px"), _st1x.get("win_px"), near=_nbx)
                    _wdx_scr = _img_diff(_st0x.get("scr_px"), _st1x.get("scr_px"), near=_nbs)
                    _sfx = _state_diff(_st0x, _st1x)
                    # 2026-12-02（t6 审 B1）：act 同构——整窗判据只认 PrintWindow，屏幕路只报告
                    _win_own3 = _pixel_area_verdict(
                        _st0x.get("scr_px"), _st1x.get("scr_px"),
                        _win_rect(_hwx3) if _hwx3 else None, _hwx3)
                    _tr3, _trd3 = (_win_own3.get("trusted") is True), _win_own3
                    _d3["window_screen_owners"] = _win_own3
                    _d3["window_changed"] = bool(_wdx.get("significant"))
                    _d3["window_changed_source"] = "printwindow"
                    _d3["window_changed_screen"] = bool(_wdx_scr.get("significant"))
                    _d3["window_screen_trusted"] = (None if _win_own3.get("truncated")
                                                    else bool(_tr3))
                    _d3["window_screen_detail"] = _trd3 if not _tr3 else None
                    _wbb3 = (_wdx if _wdx.get("significant") else _wdx_scr).get("bbox") or None
                    _wcen3 = _diff_center_screen(_wdx if _wdx.get("significant") else _wdx_scr, _hwx3)
                    _d3["window_diff"] = {"ratio": _wdx.get("ratio"), "changed_px": _wdx.get("changed_px"),
                                          "bbox": _wbb3, "center": _wcen3}
                    # 2026-12-01（t2）：与 win32 路径同一套 near/far 分区，别一个 far 标志混着报。
                    _drep3 = _diff_report(_wdx, _hwx3, int(_c3[0]), int(_c3[1]))
                    if _d3.get("window_screen_trusted"):
                        _drep3 = _diff_merge(_drep3, _diff_report(_wdx_scr, _hwx3,
                                                                  int(_c3[0]), int(_c3[1])))
                    _d3["diff_regions"] = _drep3
                    _d3["diff_near_target"] = bool(_drep3.get("near") and _drep3["near"].get("significant"))
                    _d3["diff_far_from_target"] = bool(_drep3.get("far") and _drep3["far"].get("significant"))
                    if _drep3.get("far") and _drep3["far"].get("center"):
                        _d3["diff_center"] = _drep3["far"]["center"]
                        _d3["diff_distance"] = _drep3["far"]["distance"]
                    if _drep3.get("near") and _drep3["near"].get("center"):
                        _d3["diff_near_center"] = _drep3["near"]["center"]
                        _d3["diff_near_distance"] = _drep3["near"]["distance"]
                    if _d3.get("effect") == "screen" and not _d3["diff_near_target"]:
                        _d3["diff_near_target"] = True
                        _d3["diff_near_source"] = "spot"
                    _d3["state_fields"] = _sfx
                    _d3["state_before"] = {"fg": _st0x.get("fg"), "wins": _st0x.get("wins"),
                                           "title": (_st0x.get("title") or "")[:40]}
                    _d3["state_after"] = {"fg": _st1x.get("fg"), "wins": _st1x.get("wins"),
                                          "title": (_st1x.get("title") or "")[:40]}
                    if _d3["effect"] == "none":
                        if _d3["window_changed"]:
                            _d3["effect"] = "screen_elsewhere"
                            _d3.pop("effect_hint", None)
                            if _d3.get("diff_far_from_target"):
                                if _d3.get("diff_near_target"):
                                    _d3["diff_far_kind"] = "beside_effect"
                                    _d3["effect_hint"] = ("落点附近也变了；另有一处变化在 %s、离落点 %spx，"
                                                          "那是页面别处在动，不能反推坐标偏了"
                                                          ) % (_d3.get("diff_center"), _d3.get("diff_distance"))
                                else:
                                    _fkind3, _fcls3 = _far_kind(_drep3, _d3)
                                    if _fcls3:
                                        _d3["diff_far_class"] = _fcls3
                                    if _fkind3 == "menu_popup":
                                        _d3["diff_far_kind"] = "menu_popup"
                                        _d3["effect_hint"] = ("落点附近没变，变化在 %s（离落点 %spx），"
                                                              "那一处是弹层/菜单（类名 %s）——不是坐标偏了"
                                                              ) % (_d3.get("diff_center"), _d3.get("diff_distance"),
                                                                   _fcls3 or "?")
                                    else:
                                        _d3["diff_far_kind"] = "elsewhere_only"
                                        _d3["effect_hint"] = ("变化全在落点之外（中心 %s，离落点 %spx），落点附近没变："
                                                              "可能是页面跳转/弹层，也可能是坐标偏了，两种还没分辨"
                                                              ) % (_d3.get("diff_center"), _d3.get("diff_distance"))
                        elif _sfx:
                            _d3["effect"] = "state"
                            _d3["effect_hint"] = "页面状态变了（%s）：点到了，只是变化不在落点 160×120 里" % ",".join(_sfx)
                    if _d3["effect"] == "none":
                        _d3["effect_hint"] = ("按名字点（CDP）：前后画面、窗口整幅、状态都没变。可能①本来就处于"
                                              "这个状态，②目标不响应。浮层拦截会在 resolve 阶段先报 occluded。")
                _setg("_RES_CLICK", {"name": _nm_c, "by": "web", "source": "web", "tier": "L1w",
                                           "rect": _d3.get("rect"), "center": _d3.get("center"),
                                           "dry": _d3.get("dry"), "click_via": _d3.get("click_via"),
                                           "ms": _d3.get("ms")})
                return _rc3, json.dumps(_d3, ensure_ascii=False)
            _ctr_c = _d_r.get("center") or []
            if len(_ctr_c) < 2:
                return 2, json.dumps({"ok": False,
                                      "why": "解析命中但没返回 center：%s" % json.dumps(_d_r, ensure_ascii=False)[:300]},
                                     ensure_ascii=False)
            # 解析到的控件可能在屏幕外（资源管理器「详细信息窗格」这类折叠/超长窗常见）：
            # 直接报「元素在屏幕外」，比下面通用的坐标越界好排查。
            import ctypes as _ctc
            if _XY is not None:
                _SL, _ST, _SRc, _SBc = _XY.virtual_screen()
            else:
                # 2026-12-06 fix-2（m1）：原来退主屏 0..宽 —— 副屏在左/上时负坐标会被误判「在屏幕外」。
                # 退 GetSystemMetrics(76..79)（虚拟屏），仍取不到才用主屏。
                _SL, _ST = _ctc.windll.user32.GetSystemMetrics(76), _ctc.windll.user32.GetSystemMetrics(77)
                _SRc, _SBc = _ctc.windll.user32.GetSystemMetrics(78), _ctc.windll.user32.GetSystemMetrics(79)
                if _SRc <= 0 or _SBc <= 0:
                    _SL, _ST = 0, 0
                    _SRc, _SBc = _ctc.windll.user32.GetSystemMetrics(0), _ctc.windll.user32.GetSystemMetrics(1)
                _SRc, _SBc = _SL + _SRc, _ST + _SBc
            if not (_SL <= int(_ctr_c[0]) < _SRc and _ST <= int(_ctr_c[1]) < _SBc):
                return 2, json.dumps({"ok": False,
                                      "why": "解析命中了，但控件中心在屏幕外（%d,%d 超出虚拟屏 %d..%d / %d..%d）——先把窗口最大化或滚动到可见再点"
                                             % (int(_ctr_c[0]), int(_ctr_c[1]), _SL, _SRc - 1, _ST, _SBc - 1),
                                      "screen_rect": [_SL, _ST, _SRc, _SBc],
                                      "source": _d_r.get("source"), "tier": _d_r.get("tier"),
                                      "rect": _d_r.get("rect"), "center": _ctr_c,
                                      "visible": _d_r.get("visible")}, ensure_ascii=False)
            argv += ["--x", str(int(_ctr_c[0])), "--y", str(int(_ctr_c[1]))]
            _setg("_RES_CLICK", {"name": _nm_c, "by": _d_r.get("by") or _by_c,
                                       "source": _d_r.get("source"), "tier": _d_r.get("tier"),
                                       "rect": _d_r.get("rect"), "center": _ctr_c,
                                       "glyph_trusted": _d_r.get("glyph_trusted"),
                                       "ms": _d_r.get("ms")})
    # 2026-11-26（剪辑师报）：文档写「--rel 相对窗口」，他照字面写 `click --window X --rel 0.5 0.5`，
    # 实现里 --rel 只是个开关（坐标还得另给 --x/--y），报错却说「缺坐标 --x」，两处对不上。
    # 现在两种写法都收：① --x 180 --y 90 --rel（老写法，像素）② --rel 0.5 0.5（新写法，比例，0..1）。
    # 2026-11-27（keeper）：--handle 已上移到 main() 顶部由 _handle_apply() 统一处理（扩到全部动词 + --refind）。
    if cmd in ("hover", "rclick", "dbl", "click") and str(arg("--x", "")).strip() == "" and has("--rel"):
        # 2026-12-13（core-argv-side-parsers）：`--rel` 是**开关**，它的数走位置参数；
        # 这里不再 `sys.argv.index("--rel")` 往后硬摸两个 token（那样 `--rel --dry 0.5`
        # 会把 --dry 当成第二个数、`--rel 0.5 --dry 0.5` 会把位置关系读错）。
        # 位置参数一律问唯一解析入口；取值失败即停，不能把已经读到的数也丢掉。
        _raw, _raw_tok = [], []
        for _t in _VP.解析().位置():
            try:
                _raw.append(float(_t))
            except Exception:
                break
            _raw_tok.append(_t)
            if len(_raw) >= 2:
                break
        _rv = list(_raw)
        # 2026-11-27（剪辑师报：click --rel 0.5 报「坐标非法 --x=0.5」）：
        # 只给一个 0..1 的数时按「两轴同一个比例」处理——--rel 0.5 就是窗口客户区正中心；
        # 这样「写一个数」也符合直觉，不必猜它是 x 还是 y。两轴要不同比例仍写两个数。
        if len(_rv) == 1 and 0.0 <= _rv[0] <= 1.0:
            _rv = [_rv[0], _rv[0]]
        if len(_rv) == 2 and all(0.0 <= v <= 1.0 for v in _rv):
            _rwin = (arg("--window", "") or "").replace("(printwindow)", "").strip()
            _rhw = _hwnd_for_title(_rwin) if _rwin else None
            if not _rhw:
                return 2, json.dumps({
                    "ok": False, "reason": "rel_window_missing",
                    "why": "--rel 0.5 0.5 是「相对目标窗口客户区的比例」，必须同时给 --window（想对前台窗口就用 --window @fg）；"
                           "现在解不出窗口句柄，已拒绝、未移动鼠标",
                    "got": {"window": _rwin, "rel": _rv}}, ensure_ascii=False)
            _cr0 = (_XY.client_rect(int(_rhw))
                    if (_XY is not None and hasattr(_XY, "client_rect")) else None)
            _absr = (_XY.rel_to_screen(int(_rhw), _rv[0], _rv[1])
                     if (_XY is not None and hasattr(_XY, "rel_to_screen")) else None)
            if not _cr0 or not _absr:
                return 2, json.dumps({"ok": False, "reason": "rel_window_dead",
                                      "why": "--rel 换算失败：目标窗口 hwnd=%s 取不到客户区（可能已销毁）" % int(_rhw),
                                      "rel_source": "坐标.rel_to_screen"},
                                     ensure_ascii=False)
            _cw, _ch = int(_cr0[2]), int(_cr0[3])
            _absx, _absy = int(_absr[0]), int(_absr[1])
            # 把 `--rel` 和真正读到的那些数字摘掉，别把后面的 --dry 一起吞掉
            _drop = ["--rel"] + _raw_tok
            _news = []
            # 2026-12-14（七层）：写点已全改成 `argv +=`，这里跟着读 argv。不传 argv 时 argv 就是
            # sys.argv 那个对象，`+=` 原地扩展对两边都生效；传了 argv 时只改传入那份，进程的不动。
            for _t in argv:
                if _drop and _t == _drop[0]:
                    _drop.pop(0)
                    continue
                _news.append(_t)
            argv = _news
            _VP.set_src(argv)      # 换的是整条列表（不是原地扩展），要重新登记
            argv += ["--x", str(_absx), "--y", str(_absy)]
            _VP.重置()          # argv 换了，解析缓存必须当场失效（否则后面 arg() 还读旧值）
            _setg("_REL_FRAC", {"frac": _rv, "client": [_cw, _ch], "hwnd": int(_rhw),
                                      "abs": [_absx, _absy], "window": _rwin})
    if cmd in ("hover", "rclick", "dbl", "click"):
        for k in ("--x", "--y"):
            v = str(arg(k, "")).strip()
            if not v.lstrip("-").isdigit():
                return 2, json.dumps({"ok": False, "reason": "bad_point",
                                      "error": "缺坐标或坐标非法：" + k + "=" + repr(v),
                                      "hint": "给法：① --x 180 --y 90 [--rel]（像素） ② --rel 0.5 0.5（窗口客户区比例，0..1） ③ --rel 0.5（两轴同比例，0.5=中心）"},
                                     ensure_ascii=False)
        # 2026-11-21 修（D3 的 CLI 侧）：插件层拦了越界，但直接跑 CLI 时没拦——
        # SetCursorPos 会把 99999 夹到屏幕边，点在别处还报成功。这里先按虚拟屏矩形拒掉。
        # 2026-12-06：判定抽到 _check_point（虚拟屏、左闭右开），与 drag 共用同一份。
        _px, _py = int(arg("--x")), int(arg("--y"))
        _badp = _check_point(_px, _py)
        if _badp:
            return 2, json.dumps(_badp, ensure_ascii=False)
    if cmd == "drag" and (arg("--from") or arg("--to")):
        # 2026-11-30：文档/模型都写 --from x,y --to x,y，但校验只认 --x/--y/--x2/--y2。
        # 在参数校验之前把 --from/--to 展开成 --x/--y/--x2/--y2，两种写法等价。
        _pt = {}
        for _k, _o in (("--from", ("--x", "--y")), ("--to", ("--x2", "--y2"))):
            _v = str(arg(_k) or "").strip()
            if _v and not (arg(_o[0]) and arg(_o[1])):
                _parts = re.split(r"[,\s]+", _v)
                if len(_parts) == 2 and all(re.fullmatch(r"-?\d+", p) for p in _parts):
                    _pt[_o[0]], _pt[_o[1]] = _parts
        if _pt:
            for _o, _v in _pt.items():
                argv += [_o, _v]
    if cmd == "drag":
        for k in ("--x", "--y", "--x2", "--y2"):
            v = str(arg(k, "")).strip()
            if not v.lstrip("-").isdigit():
                return 2, json.dumps({"ok": False, "error": "drag 缺坐标：" + k + "=" + repr(v)}, ensure_ascii=False)
        # 2026-11-23：终点也必须在屏幕里（原来只查起点范围，终点会被 SetCursorPos 夹到屏幕边）
        # 2026-12-06：主屏+夹 0 改成虚拟屏矩形（副屏在左时 x 为负，夹 0 会把合法点判越界），与 click 同一判据。
        for _which, _px3, _py3 in (("起点", int(arg("--x")), int(arg("--y"))),
                                   ("终点", int(arg("--x2")), int(arg("--y2")))):
            _badd = _drag_bounds_error(_which, _px3, _py3)
            if _badd:
                return 2, json.dumps(_badd, ensure_ascii=False)
    if cmd == "hover":
        # 2026-11-21 修（D10）：hover 原来恒 ok:true 且 out 为空，调用方什么也拿不到
        _hx, _hy = int(arg("--x")), int(arg("--y"))
        _hwin = str(arg("--window", "") or "").strip()
        # 2026-11-23：给了 --window 就走同一套前置（归属/弹窗/桌面）并支持 --dry；
        # 不给 --window 保持旧路径，免得打扰既有调用。
        if _hwin:
            _rc_h, _gh = guard_common(_hx, _hy, _hwin, has("--rel"),
                                      allow_covering=has("--allow-covering"), verb="hover")
            if _rc_h:
                return _rc_h, json.dumps(_gh, ensure_ascii=False)
            _hx, _hy = _gh["cx"], _gh["cy"]
        if has("--dry"):
            mark("悬停", True, dry=True)
            _hout = {"ok": True, "dry": True, "at": [_hx, _hy], "would_hover": True,
                     "window_title": (window_at(_hx, _hy)[2] or "")[:40],
                     "control_at": control_at(_hx, _hy)}
            _attach_owner_busy(_hout)
            return 0, json.dumps(_hout, ensure_ascii=False)
        rc5, b5 = run_motor("-Action", "hover", "-X", str(_hx), "-Y", str(_hy))
        d5 = _last_json(b5)
        d5["ok"] = bool(rc5 == 0) or bool(d5.get("control_at"))
        d5.pop("raw", None)
        d5["at"] = [_hx, _hy]
        d5["control_at"] = control_at(_hx, _hy)
        d5["focus"] = focused_info()
        return rc5, json.dumps(d5, ensure_ascii=False)
    if cmd == "rclick":
        _want_win, _err = _require_window("rclick")
        if _err:
            return 2, json.dumps(_err, ensure_ascii=False)
        _rc_v, _dv = cmd_rclick(int(arg("--x")), int(arg("--y")), _want_win, has("--rel"),
                                allow_covering=has("--allow-covering"), dry=has("--dry"))
        return _rc_v, json.dumps(_dv, ensure_ascii=False)
    if cmd == "dbl":
        _want_win, _err = _require_window("dbl")
        if _err:
            return 2, json.dumps(_err, ensure_ascii=False)
        _rc_v, _dv = cmd_dbl(int(arg("--x")), int(arg("--y")), _want_win, has("--rel"),
                             allow_covering=has("--allow-covering"), dry=has("--dry"),
                             wait_effect_ms=arg("--wait-effect-ms"))
        return _rc_v, json.dumps(_dv, ensure_ascii=False)
    if cmd == "drag":
        _want_win, _err = _require_window("drag")
        if _err:
            return 2, json.dumps(_err, ensure_ascii=False)
        # 2026-11-30：--from/--to 是文档和模型最自然的写法，之前只认 --x/--y/--x2/--y2，
        # 于是「按示例照抄」必然报 drag 缺坐标。两种写法都收。
        _dx1, _dy1 = arg("--x"), arg("--y")
        _dx2, _dy2 = arg("--x2"), arg("--y2")
        for _k, _vals in (("--from", (_dx1, _dy1)), ("--to", (_dx2, _dy2))):
            _v = str(arg(_k) or "").strip()
            if _v and (not _vals[0] or not _vals[1]):
                _parts = re.split(r"[,\s]+", _v)
                if len(_parts) == 2 and all(re.match(r"^-?\d+$", p) for p in _parts):
                    if _k == "--from":
                        _dx1, _dy1 = _parts
                    else:
                        _dx2, _dy2 = _parts
        if not all(str(x or "").strip() for x in (_dx1, _dy1, _dx2, _dy2)):
            return 2, json.dumps({"ok": False, "why": "drag 缺坐标：给 --x --y --x2 --y2，或 --from x,y --to x,y",
                                  "got": {"from": arg("--from"), "to": arg("--to")}}, ensure_ascii=False)
        _rc_v, _dv = cmd_drag(int(_dx1), int(_dy1), int(_dx2), int(_dy2),
                              _want_win, has("--rel"),
                              allow_covering=has("--allow-covering"), dry=has("--dry"))
        return _rc_v, json.dumps(_dv, ensure_ascii=False)
    if cmd == "click":
        # 2026-11-21 修（D7）：原来「画面变 或 焦点变」都算成功，点窗口空白处也 ok:true。
        # 新判据：像素变 或 该坐标上的控件身份变了 才算成功；只有焦点变不算。
        _cx, _cy = int(arg("--x")), int(arg("--y"))
        _want_win = str(arg("--window", "") or "").strip()
        # 2026-11-23（动作模型落地）：前置统一抽成 guard_common——rclick/dbl/drag/scroll 共用同一份。
        # 判决集合与顺序对 click 完全保持旧样：置前 → 让位闸 → --rel → 弹窗覆盖 → 落点归属 → 控件类型 → 桌面 → dry。
        _rc_g, _gc = guard_common(_cx, _cy, _want_win, has("--rel"),
                                  allow_covering=has("--allow-covering"), verb="click")
        if _rc_g:
            return _rc_g, json.dumps(_gc, ensure_ascii=False)
        _cx, _cy = _gc["cx"], _gc["cy"]
        _wcls, _wtitle = _gc["window_class"], _gc["window_title"] or ""
        _before0, _ctype0 = _gc["control_before"], _gc["control_type"]
        _type_ok, _is_leaf = _gc["type_clickable"], _gc["is_leaf"]
        _dry = has("--dry")
        if _dry:
            mark("点击", True, dry=True)
            _d6 = {
                "ok": True, "dry": True, "at": [_cx, _cy],
                "window_class": _wcls, "window_title": _wtitle[:40], "would_click": True,
                "effect": None,   # 预演没有真实效果；判成功要真点后看 effect 与界面回读
                "effect_note": "dry：只回执落点，不产生效果",
                "control_type": _ctype0, "type_clickable": _type_ok, "is_leaf": _is_leaf,
            }
            for _k in ("popup_dismissed", "would_dismiss", "would_focus"):
                if _gc.get(_k):
                    _d6[_k] = _gc[_k]
            _attach_owner_busy(_d6)
            # 2026-11-27（lead）：把 guard 的耗时/来源透出来（改前改后能直接对照）
            for _k in ("control_from", "control_ms", "guard_ms"):
                if _gc.get(_k) is not None:
                    _d6[_k] = _gc[_k]
            if globals().get("_RES_CLICK"):
                _d6["resolved"] = _RES_CLICK
            _d6["channel"] = "cdp" if ((globals().get("_RES_CLICK") or {}).get("by") == "web") else "win32"
            _attach_handle(_d6)
            return 0, json.dumps(_d6, ensure_ascii=False)
        # 2026-11-26（剪辑师报的存疑）：叠加窗口时可能点到别的窗口。点前记下目标句柄与
        # 「当时已经在的顶层窗口」，点后看前台还是不是它——新弹出的对话框不算错，
        # 前台换成点前就存在的另一个窗口才是「点错了」。
        _tgt_h = _hwnd_for_title(_want_win) if _want_win else 0
        if not _tgt_h:
            # 2026-12-02（t12 ② / t6 审 H-3）：不给 --window 时这里原来是 0，下面
            # _screen_rect_uncovered(0, _box) 恒判「被压住」→ pixel_changed 恒 false，
            # note 还把原因写成「被别的窗口压住」——效果为真却判 no_effect（t5 P2 同类）。
            # guard_common 算落点归属时早就知道窗口句柄，拿它顶上。
            try:
                _tgt_h = int((_gc or {}).get("window_hwnd") or 0)
            except Exception:
                _tgt_h = 0
        _pre_hw = _top_hwnds()
        # 2026-12-05（C2 身份）：点前先把这个窗口的身份（pid/hwnd/title/build）记下来。
        # 没给 --window 时用落点最上层窗口顶上——不然这里 0，判据那边只能判「身份缺失」。
        try:
            _id_hw = _tgt_h or _root_window_at(_cx, _cy) or 0
            _id_pre = _ident_of_hwnd(_id_hw)
        except Exception:
            _id_pre = {}
        # 2026-12-05（节点 4182 C1/C2/C4）：
        #  C1 身份期望只从独立信源（侧车 instance.json）拿，实际另用 Win32 读——同一次解析不许
        #     自己给自己当期望（复审：旧代码 identity_expected = identity_actual = _id_pre，恒绿）。
        #  C2 记下点前窗口活没活、点后还活不活，判据才能把「点完窗口被销毁」与「点错了」分开。
        #  C4 nonce 由调用方传（--expect-nonce），点前先记被点对象的行，点后再读一次——行必须是
        #     它自己写出来的，判据不许自造。
        _exp_inst = str(arg("--expect-instance") or "").strip()
        _exp_build = str(arg("--expect-build") or "").strip()
        _expect_nonce = str(arg("--expect-nonce") or "").strip()
        # 2026-12-05 fix-4（指挥者裁定 1/3）：no_effect 是调用方声明的期望证据，判据只读不算。
        _expect_no_effect = bool(has("--expect-no-effect"))
        _sq = {}
        try:
            _贴身份期望(_sq, _exp_inst, _exp_build, _id_hw)
        except Exception as _esq:
            _sq["sidecar_status"] = "missing"
            _sq["identity_expected_source"] = "解析出错：%s" % str(_esq)[:100]
        try:
            _alive_before = bool(_win_alive(_id_hw))
        except Exception:
            _alive_before = False
        _nonce_hw = 0
        _rows_before = []
        # 2026-11-23：动作.ps1 不回 changed，像素变化自己量（否则 pixel_changed 恒 False）
        # 2026-12-06 fix-2（C3）：不夹 0——见 _intersect_screen；负坐标是真实坐标
        _box = _intersect_screen((int(_cx) - 80, int(_cy) - 60, int(_cx) + 80, int(_cy) + 60))

        _ph0, _img0 = _hash_region(_box)
        # 2026-11-28（状态差当证据）：点前拍一帧状态快照（前台/顶层窗口数/目标标题/窗口整幅）
        _st0 = _snap_state(_tgt_h or _fg_hwnd())
        _chain_before = control_chain_at(_cx, _cy)
        _before = _chain_before[-1] if _chain_before else control_at(_cx, _cy)
        _fi0 = focused_info() or ""
        # C4（2026-12-05 节点 4182）：nonce 差分看的是「被点对象自己写出来的行」——
        # 点前先把它的正文按行记一份基线，点后再读；判据只认「行数变多且新行里出现调用方给的 nonce」。
        if _expect_nonce:
            try:
                _ncand = int((_before or {}).get("hwnd") or 0) if isinstance(_before, dict) else 0
            except Exception:
                _ncand = 0
            _nonce_hw, _rows_before = _文本面_重试(_ncand or _id_hw, _id_hw)
            _nonce_hw = int(_nonce_hw or 0)
        # 2026-11-28.24：--elem-state 点前读控件自己的状态（选中/展开/开关/值）。
        # 只读；找不到控件或超预算就不记，不影响点击。
        _es0, _esm = None, None
        _nmx = str((globals().get("_RES_CLICK") or {}).get("name") or "")
        if has("--elem-state") and _nmx:
            try:
                import 元素状态 as _esm
                _ec6, _ew6 = _esm.find_control(_tgt_h or _fg_hwnd(), _nmx, budget_ms=800)
                if _ec6 is not None:
                    _es0 = _esm.state_of(_ec6)
            except Exception as _ee6:
                _es0, _esm = None, None
        _rb6 = _repeat_guard("click", _cx, _cy)
        if _rb6:
            _rb6["contract"] = _receipt_api_version()
            return 1, json.dumps(_rb6, ensure_ascii=False)
        rc6, b6 = run_motor("-Action", "click", "-X", str(_cx), "-Y", str(_cy))
        mark("点击", rc6 == 0, at=[_cx, _cy])
        # 2026-12-01.4：--settle 让调用方自己决定回读延迟（默认为空＝老的 0.2s + 慢响应 0.45s），
        # --lite 只比落点区域、不抓整窗快照。两者都只是「看得多细」的旋钮，判定逻辑不变。
        _settle_ms = 0
        try:
            _settle_ms = int(str(arg("--settle", "0")) or 0)
        except Exception:
            _settle_ms = 0
        _lite = has("--lite")
        # 2026-12-01（t4 性能第二刀）：原来是「先死等 200ms，再截一次」，等的是「界面可能还没反应」。
        # 改成「先看一眼，没变就隔 25ms 再看，直到看见变化或用满预算」——
        # 判据一个没动（还是同一个 box 的 md5 前后比），只是不再为已经发生的变化多等。
        # 预算上限仍是原来的值（默认 200ms，--settle N 就用 N），所以最坏情况跟改前一样。
        _settle_budget = _settle_ms or 200
        _t_s0 = time.perf_counter()
        _ph1, _img1 = _hash_region(_box)
        _polls = 1
        # 2026-12-02（t6 审 B2）：早退不能「第一帧有差异就算」——那等于把采样时刻从 T+200
        # 挪到 T+0，动画中间帧、焦点框淡入、1px 抗锯齿都会被算成「变了」，判据真被放宽了。
        # 现在的规则：看见差异之后，**必须连续两帧 hash 一致**才算稳定（settled），用稳定帧
        # 当末帧；一直不稳定就把预算走满，末帧照实当末帧，并在回执里标 settle_confirmed=false。
        _settle_confirmed = False
        _prev_ph = None
        while True:
            _used = (time.perf_counter() - _t_s0) * 1000.0
            _left = _settle_budget - _used
            if _ph0 and _ph1 and _ph0 != _ph1:
                if _prev_ph is not None and _ph1 == _prev_ph:
                    _settle_confirmed = True
                    break
            if _left <= 0:
                break
            time.sleep(min(25.0, max(1.0, _left)) / 1000.0)
            _prev_ph = _ph1
            _ph1, _img1 = _hash_region(_box)
            _polls += 1
        _settle_used = int(round((time.perf_counter() - _t_s0) * 1000.0))
        _chain_after = control_chain_at(_cx, _cy)
        _after = _chain_after[-1] if _chain_after else control_at(_cx, _cy)
        mark("回读", True, after=_after)
        d6 = _last_json(b6)
        if isinstance(d6, dict) and _sq:
            d6.update(_sq)
        # C2/C4（2026-12-05 节点 4182）：点完立刻问三件事——
        #   窗口还活着吗（点完被销毁＝成功终态的一种，不能和「点错了」混）；
        #   这次点击本身返回 ok 吗（只认动作层回执，不看判据自己推的结论）；
        #   被点对象有没有新写出一行带 nonce 的正文（自证循环的解法：nonce 由调用方给）。
        try:
            _alive_after = bool(_win_alive(_id_hw))
        except Exception:
            _alive_after = False
        if isinstance(d6, dict):
            d6["window_alive_before"] = bool(_alive_before)
            d6["window_alive_after"] = _alive_after
            d6["click_returned_ok"] = bool(rc6 == 0)
            d6["window_gone"] = bool(_alive_before and rc6 == 0 and not _alive_after)
            if _expect_nonce:
                d6["nonce"] = _expect_nonce
                d6["nonce_hwnd"] = _nonce_hw
                d6["diff_rows_before"] = _rows_before
                try:
                    # 2026-12-05（节点 4182 C4）：读被点对象写出来的行要给它一点时间——
                    # 实测点完立刻读会撞上控件「清空→写入」的中间态，读成 0 行。
                    # 这里只重试**读**，不重试动作；最多 6 次、间隔 150ms，并把次数记进回执。
                    _ra, _nhw2, _npolls = [], int(_nonce_hw or 0), 0
                    for _k in range(6):
                        _nhw2, _ra = _文本面(int(_nonce_hw or 0), _id_hw)
                        _npolls += 1
                        if _ra and any(str(_expect_nonce) in str(x) for x in _ra):
                            break
                        time.sleep(0.15)
                    d6["nonce_hwnd"] = int(_nhw2 or _nonce_hw or 0)
                    d6["diff_rows_after"] = _ra
                    d6["nonce_polls"] = _npolls
                except Exception as _ena:
                    d6["diff_rows_after"] = []
                    d6["nonce_error"] = str(_ena)[:120]
        if isinstance(d6, dict):
            for _k in ("control_from", "control_ms", "guard_ms"):
                if _gc.get(_k) is not None:
                    d6[_k] = _gc[_k]
        # 2026-11-27：回执带一行 channel——cdp＝走页面坐标投递，win32＝真实鼠标/消息
        if isinstance(d6, dict):
            _by6 = (globals().get("_RES_CLICK") or {}).get("by")
            d6["channel"] = "cdp" if (_by6 == "web" or d6.get("click_via") == "cdp") else "win32"
        # 2026-11-26：点完看一眼前台窗口是不是目标（叠加窗口/多标签记事本时最容易点错）
        try:
            _fg1 = _fg_hwnd()
            d6["fg_after"] = _fg1
            if _tgt_h:
                d6["window_hwnd"] = _tgt_h
                d6["fg_is_target"] = bool(_fg1 == _tgt_h)
                if rc6 == 0 and _fg1 and _fg1 != _tgt_h:
                    if _fg1 in _pre_hw:
                        d6["clicked_other_window"] = True
                    else:
                        d6["fg_after_is_new"] = True
        except Exception as _efg:
            d6["fg_check_error"] = str(_efg)[:80]
        if _ph0 and _ph1:
            d6["changed"] = (_ph0 != _ph1)
            d6["hash_before"] = _ph0
            d6["hash_after"] = _ph1
        # 2026-12-02（t6 审 B1）：落点那 160×120 也是**屏幕**像素。若这块屏幕被别的窗口压住
        # （HUD/浮层/--allow-covering），比的就不是目标的像素。先问一句「这块凭什么是它的」。
        # 2026-12-02（t15 / t9 审 H-2）：不再问「这块矩形有没有被压」，改问
        # 「变化的那几个像素最顶层是谁」。整窗那一路要等 _st1 出来才知道哪儿变了，见下面。
        _box_own = _pixel_area_verdict(_img0, _img1, _box, _tgt_h)
        _box_trust = _box_own.get("trusted")
        _box_detail = _box_own
        _win_trust, _win_detail = None, None
        pixel_changed_raw = bool(d6.get("changed"))
        if not _tgt_h:
            # 2026-12-02（t12 ②）：没有目标窗口时，屏幕像素差证明不了任何事。写 false
            # 等于冒充「测过、没变」——写 null + 说清没测，让读回执的人自己判。
            pixel_changed = None
            d6["pixel_changed_source"] = "no_window"
            d6["pixel_area_trusted"] = False
            d6["pixel_changed_note"] = ("没有目标窗口，落点屏幕像素没测"
                                        "（raw 只是屏幕差值，不能证明是目标窗口的变化）")
        else:
            pixel_changed = bool(pixel_changed_raw and _box_trust is True)
            _box_trunc = bool(_box_own.get("truncated"))
            d6["pixel_changed_source"] = ("screen" if _box_trust is True
                                          else ("screen_unknown" if _box_trunc else "screen_untrusted"))
            # 2026-12-02（t19 ①）：没查到底就写 null，不写 False——False 会被读成「查过、不是目标」
            d6["pixel_area_trusted"] = None if _box_trunc else (_box_trust is True)
            d6["pixel_owners"] = _box_own
            d6["pixel_knobs"] = _box_own.get("knobs")
            if _box_trunc:
                d6["pixel_truncated"] = True
                d6["pixel_changed_note"] = ("落点这块像素变了，但归属没查到底"
                                            "（%s）——这一枪的屏幕像素既不当证据、也不当反证"
                                            % str(_box_own.get("why") or "")[:200])
            elif pixel_changed_raw and _box_trust is not True:
                d6["pixel_changed_note"] = ("落点这块像素变了，但变化的采样点最顶层不全属目标窗口"
                                            "（%s）——这次屏幕像素不当目标的证据"
                                            % str(_box_own.get("why") or _box_own.get("verdict"))[:160])
        d6["pixel_changed"] = pixel_changed
        d6["pixel_changed_raw"] = pixel_changed_raw
        _ev_mirror(d6, "pixel")
        # 2026-11-28（状态差当证据）：落点像素之外，再看「界面结构」和「窗口整幅」变没变。
        # 起因：静区动作（点画布/点空白但远处面板更新）只比 160×120，被判 no_effect；
        # 反过来，光标闪烁又会让整幅比较误报——所以整幅要过 _img_diff 的双判据。
        # 2026-12-01：整窗快照一次约 600ms（实测同一动作：默认 2167ms / --lite 902ms）。
        # 落点 160×120 已经看见变化时，再抓整窗等于花钱证明一件已经知道的事——跳过。
        # 只有落点没变，才需要整窗去排「变化是不是发生在别处」。便宜的证先拿，贵的证只为排除疑点付。
        _spot_changed = bool(_ph0 and _ph1 and _ph0 != _ph1)
        _st1 = _st0 if (_lite or _spot_changed) else _snap_state(_tgt_h or _st0.get("fg") or _fg_hwnd())
        if isinstance(d6, dict):
            d6["settle_ms"] = _settle_ms
            d6["settle_used_ms"] = _settle_used
            d6["settle_polls"] = _polls
            d6["settle_confirmed"] = bool(_settle_confirmed)
            d6["settle_end_ms"] = _settle_used
            if not _settle_confirmed:
                d6["settle_note"] = "预算内没拿到连续两帧一致：末帧仍按实测用，但不算「已稳定」"
            d6["lite"] = _lite
        _skip_full = bool(_lite or _spot_changed)
        if isinstance(d6, dict) and _skip_full:
            d6["window_diff_skipped"] = ("落点已看见变化，没做整窗比较（省约 600ms）"
                                         if _spot_changed else "--lite：只比落点区域")
        # 2026-12-01（t2）：先算出「落点附近」在缩略图里是哪一块，diff 才能分区。
        _hw_diff = _tgt_h or _st0.get("fg")
        _near_win = _near_thumb_box(_st0.get("win_px") or _st1.get("win_px"),
                                    _hw_diff, _cx, _cy)
        _near_scr = _near_thumb_box(_st0.get("scr_px") or _st1.get("scr_px"), _hw_diff, _cx, _cy)
        _wdiff = _img_diff(_st0.get("win_px"), _st1.get("win_px"), near=_near_win)
        _sf = _state_diff(_st0, _st1)
        # 2026-12-01：屏幕那一路单独比一次，两路取或。（原因见 _thumb_screen 注释：
        # PrintWindow 拍不到 WinUI/XAML 弹层，点开菜单却报 changed_px:0。）
        _wdiff_scr = _img_diff(_st0.get("scr_px"), _st1.get("scr_px"), near=_near_scr)
        # 2026-12-02（t15）：整窗屏幕路也换成「变化像素问归属」，跟落点那一路同一把尺。
        _win_own = _pixel_area_verdict(_st0.get("scr_px"), _st1.get("scr_px"),
                                       _win_rect(_hw_diff) if _hw_diff else None, _hw_diff)
        _win_trust = _win_own.get("trusted")
        _win_detail = _win_own
        # 2026-12-02（t6 审 B1）：整窗判据只认 PrintWindow。屏幕那一路只在「窗口矩形确实
        # 没被压住」时才并入分区报告；不进 window_changed，永远不进 ok 判据。
        window_changed = bool(_wdiff.get("significant"))
        _scr_changed = bool(_wdiff_scr.get("significant"))
        state_changed = bool(_sf) or bool(d6.get("elem_state_fields"))
        d6["window_changed"] = window_changed
        d6["window_changed_source"] = "printwindow"
        d6["window_changed_screen"] = _scr_changed
        d6["window_screen_trusted"] = (_win_trust is True)
        d6["window_screen_detail"] = _win_detail if _win_trust is not True else None
        d6["window_screen_owners"] = _win_own
        _wdiff_use = _wdiff if _wdiff.get("significant") else (
            _wdiff_scr if (_win_trust is True and _wdiff_scr.get("significant")) else _wdiff)
        _wbb = _wdiff_use.get("bbox") or None
        _wcen = _diff_center_screen(_wdiff_use, _hw_diff)
        d6["window_diff"] = {"ratio": _wdiff.get("ratio"), "changed_px": _wdiff.get("changed_px"),
                             "bbox": _wbb, "center": _wcen}
        d6["window_diff_screen"] = {"ratio": _wdiff_scr.get("ratio"),
                                    "changed_px": _wdiff_scr.get("changed_px"),
                                    "significant": bool(_wdiff_scr.get("significant"))}
        # 2026-12-01（t2）：把「落点附近有变化」和「落点之外有变化」分开报。
        # 旧版只有一个 diff_far_from_target：菜单在别处展开、标题栏刷新、落点内真变了三种
        # 情况被打成同一个 true，回执于是照着 far 喊「先怀疑坐标偏了」——点击其实是对的。
        _drep = _diff_report(_wdiff, _hw_diff, _cx, _cy)
        if _win_trust is True:
            # 屏幕路报告只在「变化的像素都属目标」时并入；否则它指的是别人的窗口
            _drep = _diff_merge(_drep, _diff_report(_wdiff_scr, _hw_diff, _cx, _cy))
        else:
            d6["diff_regions_note"] = "整窗屏幕路被遮挡，part 报告只用 PrintWindow 一路"
        d6["diff_regions"] = _drep
        d6["diff_near_target"] = bool(_drep.get("near") and _drep["near"].get("significant"))
        d6["diff_far_from_target"] = bool(_drep.get("far") and _drep["far"].get("significant"))
        if _drep.get("far") and _drep["far"].get("center"):
            d6["diff_center"] = _drep["far"]["center"]
            d6["diff_distance"] = _drep["far"]["distance"]
        if _drep.get("near") and _drep["near"].get("center"):
            d6["diff_near_center"] = _drep["near"]["center"]
            d6["diff_near_distance"] = _drep["near"]["distance"]
        if _spot_changed and not d6["diff_near_target"]:
            # 整窗比较被跳过时（落点已经看见变化），落点附近的变化用便宜证据补上——
            # 不能因为「没抓整窗」就说落点附近没动。
            d6["diff_near_target"] = True
            d6["diff_near_source"] = "spot"
        d6["state_fields"] = _sf
        d6["state_before"] = {"fg": _st0.get("fg"), "wins": _st0.get("wins"),
                              "title": (_st0.get("title") or "")[:40]}
        d6["state_after"] = {"fg": _st1.get("fg"), "wins": _st1.get("wins"),
                             "title": (_st1.get("title") or "")[:40]}
        # 2026-11-28.24：点后同一控件再读一次，只报真变了的字段（比像素硬）。
        if _es0 is not None and _esm is not None:
            try:
                _ec7, _ew7 = _esm.find_control(_tgt_h or _st1.get("fg") or _fg_hwnd(), _nmx, budget_ms=800)
                if _ec7 is None:
                    # 点完找不回同一个控件（导航展开把它重建了这类）：不拿空状态去比，
                    # 否则会报成「enabled/focusable 从 True 变 null」，看着像控件坏了。
                    d6["elem_state_after"] = None
                    d6["elem_state_why"] = "点后找不回这个控件：%s" % (str(_ew7)[:60],)
                else:
                    _es1 = _esm.state_of(_ec7)
                    _edf = _esm.diff(_es0, _es1)
                    d6["elem_state_fields"] = list(_edf.keys())
                    if _edf:
                        d6["elem_state"] = _edf
            except Exception as _ee7:
                d6["elem_state_error"] = str(_ee7)[:80]
        _chain_moved = bool(_chain_before) and bool(_chain_after) and (_chain_before != _chain_after)
        ident_changed = bool(_before) and bool(_after) and (_before != _after) or _chain_moved
        focus_only = bool(d6.get("focus_changed")) and not pixel_changed and not ident_changed
        # 2026-11-21 修（D7 二次，她实测发现）：点「本来就聚焦的输入框」不该判失败——
        # 输入框里早等着光标，点它只是把插入点挪进去，画面天然不变、控件身份也不变。
        # 上一版把这类点法一律判 ok:false，等于把「点中了但没变化」误判成没点中。
        # 判据：坐标上本来就是可输入控件（Edit/Document）且点完焦点确实落在输入控件里 → 算点中。
        # 2026-11-22（#48d0ac 四，实测「点中输入框却报 ok:false」）：
        # 原来要求 control_at 本身就是 Edit——但 Electron/Chromium 的网页画布在 UIA 里是
        # GroupControl，输入框只出现在焦点控件里。判据改成：点后焦点落在可输入控件，
        # 且（落点在该控件矩形内 或 点前落点上就是可输入控件）。
        _rect_f, _fi = focused_rect()
        _fi = _fi or ""
        _typed_before = ("Edit" in (_before or "")) or ("Document" in (_before or ""))
        _focus_is_typed = ("Edit" in _fi) or ("Document" in _fi)
        _point_in_focus = point_in_rect(_rect_f, _cx, _cy)
        # 2026-12-02（t14）：原来只要「焦点在 Edit 里」就算点中了输入框——记事本里焦点
        # 一直停在正文 Edit，点「最大化」按钮时也是它，于是 why 写成「点中了输入框」，
        # 而 control_before 明明是 ButtonControl:最大化。判据补上「落点本身落在该控件矩形内」。
        # 2026-12-02（t14，第二次收）：上面那版用「点后」的 Edit 矩形判落点——点「最大化」
        # 之后 Edit 撑满整屏，落点就「在输入框里」了，why 照样写「点中了输入框」。
        # 判据只能看「点之前落点上是什么」：点前就是 Edit/Document 才算点中输入框。
        _into_typed = bool(rc6 == 0 and _focus_is_typed and _typed_before)
        # 2026-11-22（#cddedc 剪辑线报的边界）：点列表项时焦点从搜索框移到该项、画面与控件身份都不变。
        # 放宽，但只认「焦点落到的正是落点上的那个控件」——类型相同、名字互为前缀。
        # 不认「只要焦点变了」（那会把点空白也算成功）。
        # 2026-12-14（债 core-same-control-duplicate）：这里原来内嵌一份同职责的局部函数，
        # 与模块级 _same_ctrl（:4691，dbl 的焦点判据用）逐字相同。同一套「焦点是否落在落点
        # 控件上」判两次、两份实现，改一处另一处就悄悄不一致——现在只调模块级那一个。
        # 焦点落在「落点控件链」上的任意一层都算命中（按钮里的文字标签/列表项都覆盖）
        _focus_is_at_point = bool(rc6 == 0 and _fi and any(_same_ctrl(_fi, c) for c in _chain_after))
        d6["focused_before"] = _fi0
        d6["focused_after"] = _fi
        d6["focus_rect"] = list(_rect_f) if _rect_f else None
        d6["point_in_focus"] = _point_in_focus
        d6["focus_is_at_point"] = _focus_is_at_point
        d6["into_input"] = _into_typed
        d6["at"] = [_cx, _cy]
        d6["expect_no_effect"] = _expect_no_effect
        # 判无变化 靠它自己抓这块矩形，不再靠执行器自报的 no_change。
        d6["target_rect"] = list(_box) if _box else None
        d6["control_before"] = _before
        d6["control_after"] = _after
        d6["control_chain_before"] = _chain_before
        d6["control_chain_after"] = _chain_after
        d6["control_type"] = _ctype0
        d6["type_clickable"] = _type_ok
        d6["is_leaf"] = _is_leaf
        # 2026-11-28（状态差）：落点像素没变，但窗口整幅或界面状态变了，也算这次动作有落地证据。
        _changed_any = bool(pixel_changed or window_changed or state_changed)
        d6["changed_any"] = _changed_any
        # 2026-12-14 债 core-verdict-helpers-bypassed：**顺序固定成「先 effect 再一次 ok」**。
        # 原来这里是「click_verdict 赋一次 ok → 80 行后用 _点击ok 覆盖」，而中间那段 why 文案
        # 读的是被覆盖前的值——同一份「点成没点成」算两遍，前一次的 why 直接丢了。
        # effect 只做观察记录（screen>ident>focus>none），不参与 ok 判定（原注释保留在这里）。
        # 起因：按名字点 DSH 侧栏，坐标对、CDP 也真投递了，但点击被一层 overlay 吃掉——
        # 只有 changed/focus 这些观察值，读回执的人分不出「点中了但界面本来就这状态」和
        # 「点空了/被挡住」。
        if pixel_changed:
            d6["effect"] = "screen"
        elif window_changed:
            d6["effect"] = "screen_elsewhere"
        elif state_changed:
            d6["effect"] = "state"
        elif ident_changed:
            d6["effect"] = "ident"
        elif _focus_is_at_point or _into_typed:
            d6["effect"] = "focus"
        else:
            d6["effect"] = "none"
        d6["ident_changed"] = bool(ident_changed)
        # **唯一判决入口**：click / rclick / dbl 一律走 _点击ok（verb 自带的补充证据经 extra_ok 传进来）。
        d6["ok"] = _点击ok(d6, rc6, pixel_changed=_changed_any, ident_changed=ident_changed,
                           focus_only=focus_only, into_typed=_into_typed,
                           focus_is_at_point=_focus_is_at_point)
        # 2026-11-26：前台落到了点前就存在的另一个窗口 → 明确判失败（她截图那次的真因）
        if d6.get("clicked_other_window") and d6.get("ok"):
            d6["ok"] = False
            d6["why"] = ("点完前台变成了另一个已存在的窗口（hwnd %s，目标 %s）：很可能点到了叠在上面的窗口，"
                          "不是目标窗口吃了这次点击") % (d6.get("fg_after"), d6.get("window_hwnd"))
        # 2026-12-05 fix-4（指挥者裁定 1/2）：effect=none 的说明必须排在失败文案之前——
        # _点击ok 在 effect=none 时给 True（画布/背景点击常态），落到下面的「画面没变…」分支就写错了。
        if rc6 == 0 and d6.get("effect") == "none" and d6.get("ok"):
            d6["why"] = ("点了，画面/控件身份/焦点都没变（effect=none）。画布/背景点击本来就这样，"
                         "ok 保持 True；要证明「确实不该变」请传 --expect none，由判据自己抓帧判"
                         "绿/未验证（不传＝未验证，不是失败）")
        elif rc6 == 0 and not d6["ok"]:
            if _focus_is_typed and not _point_in_focus:
                d6["why"] = "焦点在可输入控件上，但落点不在它的矩形内（点在边框/空白上）：不算点中输入框"
            else:
                d6["why"] = ("画面没变、该坐标上的控件也没变" + ("，只有焦点变了（不能算点中了）" if focus_only else "") +
                             "：这个坐标可能落在空白处，或目标没响应（窗口整幅与界面状态也没变）")
        elif rc6 == 0 and _into_typed:
            d6["why"] = ("点中了输入框（输入框不随点击改变画面），焦点已落在可输入控件内"
                         + ("，落点也在它的矩形里" if _point_in_focus else ""))
        elif rc6 == 0 and _focus_is_at_point:
            d6["why"] = "点中了：焦点落到的正是落点上的那个控件（画面与控件身份不变也算，如列表项/按钮）"
        elif rc6 == 0 and d6.get("ok"):
            # 2026-12-02（t14）：画面/身份变了就点中了，但为什么没走上面两条要说清，
            # 免得 why 空着让人以为「反正 ok 了」。
            d6["why"] = ("点中了：画面有变化（pixel_changed=%s，ident_changed=%s）。落点上点前是 %s，"
                          "点后焦点在 %s——不是输入框，别按输入框读这条回执"
                          % (bool(pixel_changed), bool(ident_changed), _before or "-", _fi or "-"))
        if d6["effect"] == "none" and str(d6.get("control_type") or "").lower() in ("menuitem", "menu", "menubaritem"):
            # 2026-12-01 实测：旧版 Win32 记事本「编辑」展开后点「查找」，mouse_event 与 SendInput
            # 都点不动、菜单既不触发也不关；键盘（Alt+E 再按 F）能响应。已展开的菜单由 Windows
            # 菜单循环接管，合成点击进不去——这不是坐标问题，别让人照着"坐标偏了"去返工。
            d6["effect_hint"] = ("目标是菜单项，鼠标点上去没反应：菜单展开后由 Windows 菜单循环接管，"
                                 "合成点击（mouse_event / SendInput 都验过）进不去。"
                                 "改用键盘：Alt+<菜单助记键> 展开，再按项助记键（编辑→Alt+E，查找→F）。"
                                 "另：UIA 给的菜单项矩形实测会偏一行（旧版记事本偏约 26px），"
                                 "要拿它点之前先用截图核一遍。")
            d6["known_limit"] = "menu_click"
        if d6.get("diff_far_from_target"):
            # 2026-12-01（t2）：落点之外确实有变化——但「远处有变化」和「坐标偏了」是两件事。
            # 这里只报观察到的事实 + 三种可分辨的成因，不下「你点错了」的结论；
            # 落点附近有没有变化由 diff_near_target 单独回答，两者不再挤在一个 far 标志里。
            _dc = d6.get("diff_center")
            _dd = d6.get("diff_distance")
            _fkind, _fcls = _far_kind(_drep, d6)
            if _fcls:
                d6["diff_far_class"] = _fcls
            if d6.get("diff_near_target"):
                d6["diff_far_kind"] = "beside_effect"
                d6["effect_hint"] = ("落点附近也变了（算点中）；落点之外另有一处变化，中心 %s、离落点 %spx——"
                                     "那是弹层/页面别处在动，不能拿它反推坐标偏了。"
                                     ) % (_dc, _dd)
            elif _fkind == "menu_popup":
                d6["diff_far_kind"] = "menu_popup"
                d6["effect_hint"] = ("落点附近没变化，变化在 %s（离落点 %spx），那一处是弹层/菜单（类名 %s）——"
                                     "这是菜单类目标该有的结果，不是坐标偏了。"
                                     ) % (_dc, _dd, _fcls or "?")
            else:
                d6["diff_far_kind"] = "elsewhere_only"
                d6["effect_hint"] = ("变化全在落点之外（中心 %s，离落点 %spx），落点附近没变："
                                     "可能是这次点击本来就没有局部反馈（弹层/跳转/标题刷新），"
                                     "也可能是坐标偏了。两种都还没有证据分辨，别直接照着这个点重试。"
                                     ) % (_dc, _dd)
        if rc6 == 0 and (not d6["ok"]) and (not _changed_any) and (not ident_changed) and not _settle_ms and not _lite:
            # 慢响应：这一帧有没有变——上限仍是 0.45s，但改成轮询同一条判据（_ph1 与之后某帧不同）。
            # 2026-12-12（P18 fix-3 / 复审 C1）：原来是「死等 0.45s 再截一次」，点进编辑区这种
            # 反应在几十毫秒内就发生的场景白等 400ms；判据一个字没动，只是变化一出现就停。
            _t_slow0 = time.perf_counter()
            _ph2, _img2 = _ph1, _img1
            _slow = False
            while True:
                _ph2, _img2 = _hash_region(_box)
                if _ph1 and _ph2 and _ph1 != _ph2:
                    _slow = True
                    break
                if (time.perf_counter() - _t_slow0) >= 0.45:
                    break
                time.sleep(0.04)
            if not _slow:
                # 2026-11-28（状态差）：慢响应也看窗口整幅/状态，别只盯落点那 160×120
                _st2 = _snap_state(_tgt_h or _st0.get("fg") or _fg_hwnd())
                _w2 = _img_diff(_st0.get("win_px"), _st2.get("win_px"))
                _sf2 = _state_diff(_st0, _st2)
                if _w2.get("significant") or _sf2:
                    _slow = True
                    d6["window_diff_slow"] = {"ratio": _w2.get("ratio"), "bbox": _w2.get("bbox")}
                    d6["state_fields_slow"] = _sf2
            d6["slow_change"] = _slow
            d6["no_change_kind"] = "slow" if _slow else "nothing"
            if _slow:
                d6["why"] = ("点后 0.2s 画面没变、随后 ≤0.65s 才变（慢响应/动画）：可能点中了，只是回读太早"
                             "（轮询到变化即停，读数落点记在 slow_ms）")
                d6["slow_ms"] = int(round((time.perf_counter() - _t_slow0) * 1000.0))
                if _img2 is not None:
                    _img1 = _img2
            else:
                d6["why"] = ("0.65s 内画面和控件都没变，也没有慢响应：这个坐标可能落在空白处，或目标确实没响应"
                             + ("（只有焦点变了）" if focus_only else ""))
                _sw = soft_window(d6.get("window_title") or arg("--window", ""))
                if _sw:
                    d6["soft_pass"] = True
                    d6["soft_count"] = _sw
                    d6["why"] += ("｜这个窗口的点击本来就没有视觉反馈（历史上 %d 次同款）——"
                                  "已记为软通过，不算动作失败" % _sw)
                _h6 = lesson_hint("click", d6.get("window_title") or arg("--window", ""))
                if _h6:
                    d6["lesson"] = _h6
                    d6["why"] += "｜教训：这个窗口同类没变化发生过 %d 次——%s" % (
                        int(_h6.get("fails") or 0), _h6.get("advice") or "")
            mark("无变化细分", True, kind=d6["no_change_kind"])
        mark("回读判据", d6["ok"], why=(d6.get("why") or "")[:80])
        # 2026-11-21（剪辑线 b0dc182c 指出「两套实现打架」）：把 点并验.py 的 --expect 能力搬进来，
        # 这样 spine click 只走这一条实现。原来插件走 点并验.py、CLI 走这里，
        # 于是昨晚修的 D7 判据（control_before/into_input/像素）在插件路径上是死代码。
        _exp = str(arg("--expect", "") or "").strip()
        if _exp:
            _rc_e, _b_e = run_py("验.py", _exp, timeout=90)
            try:
                d6["expect"] = _last_json(_b_e)
            except Exception:
                d6["expect"] = {"ok": False, "raw": str(_b_e)[:160]}
            if not bool((d6.get("expect") or {}).get("ok")):
                d6["ok"] = False
                d6["why"] = "目标状态没等到：" + _exp
            mark("目标状态", bool((d6.get("expect") or {}).get("ok")), expect=_exp)
        # 2026-12-05（C1）：生产验收关——把这些判据真正接进判决：
        # 屏幕像素当证据要归属+稳定绿、整窗差分要出自 PrintWindow 且带分区、身份要指得出哪个窗口。
        # 只做一件事：证据不足时把 ok 判红（不改任何既有判据，也不许把红翻绿）。
        # 2026-12-05（C2 身份）：判据要 严格_身份 比 pid/hwnd/title/build，
        # 回执得先把「点前是谁」「点后还是不是它」写出来。点后重读一次不是自证：
        # 窗口号被复用（点完目标进程退出、号给了别人）时 pid/build 会变，这一条才抓得住。
        # 2026-12-05（节点 4182 C1，复审 critical ⑤）：**期望不再写 _id_pre**。
        # 旧写法 d6["identity_expected"] = _id_pre 与 identity_actual 出自同一次解析（同一函数、同一窗口），
        # 等于自己给自己当期望恒绿——连错环境/旧构建永远抓不到。现在：
        #   期望 = 侧车（instance.json，由起窗口的一方写下）——见上面 _sq
        #   实际 = Win32 读出来的前/后状态 ——见 identity_before / identity_actual
        try:
            _id_hw2 = _tgt_h or d6.get("window_hwnd") or (_id_pre or {}).get("hwnd") or 0
            _id_post = _ident_of_hwnd(_id_hw2) if _id_hw2 else dict(_id_pre or {})
            if _id_pre:
                d6["identity_before"] = _id_pre
                d6["identity_actual"] = _id_post
                if _id_pre.get("hwnd"):
                    d6["window_hwnd"] = d6.get("window_hwnd") or _id_pre.get("hwnd")
                d6["window_pid"] = _id_pre.get("pid")
                d6["window_title"] = (d6.get("window_title") or _id_pre.get("title") or "")
                d6["window_build"] = _id_pre.get("build")
                if not (_sq or {}).get("identity_expected"):
                    d6["identity_note"] = ("没有独立信源（侧车 instance.json）：这条身份只做点前/点后同源比对，"
                                           "能抓「号被复用」，抓不到「连错环境」。要核环境请传 "
                                           "--expect-instance <注入器写的 tag>。")
            else:
                d6["identity_note"] = "点前读不到目标窗口身份（hwnd=0 或进程查不到）"
        except Exception as _eid:
            d6["identity_error"] = str(_eid)[:80]
        d6 = _验收关卡("click", d6)
        mark("验收关", bool(d6.get("ok")), why=(d6.get("验收_拒因") or "")[:120])
        # 2026-11-23：样本在最终判定之后存（--expect 可能把 ok 翻成 false，别把负样本标成正样本）
        try:
            d6["window_title"] = (_wtitle or "")[:80]
            d6["sample"] = _click_samples(_cx, _cy, d6, _img1 if _img1 is not None else _img0, _box)
        except Exception as _es:
            d6["sample"] = {"err": str(_es)[:80]}
        if globals().get("_RES_CLICK"):
            d6["resolved"] = _RES_CLICK
        _attach_handle(d6)
        # 2026-12-05 fix-4（复审 minor 4）：click 以前不看 ok 直接把动作层 rc 返回，
        # type/menu 却在 ok=false 时返回 9——同一份 ok=false 在 CLI 层语义不一致。
        return (rc6 if rc6 else (0 if d6.get("ok") else 9)), json.dumps(d6, ensure_ascii=False)
    if cmd == "verify":
        # 2026-11-28（A2）：打字之后必须能把字读回来，否则「报成功但没做」永远发现不了。
        return verify_cmd()
    if cmd == "type":
        # 2026-11-21 修（D4）：type 原来只证明「发了」，不证明「落到了」。
        # 判据：输入前后焦点控件类型必须一致；变了就判没落到（回执带前后焦点）
        _txt = str(arg("--text", "") or "")
        # 2026-11-26（剪辑师实测 BUG 1）：type 只认 --text，位置参数被 arg() 静默吞掉、
        # 空文本也报 ok:true/chars:0 —— 「什么都没打，回执说成功」。
        if not _txt:
            # 2026-12-13（core-argv-side-parsers）：位置参数不再自己 `while sys.argv` 摸
            # （那两个 `_i += 2` 会把 `--dry x` 里的 x 也跳过去、把 `--text a b` 的 b 当位置参数）。
            # 现在问唯一解析入口；缺参形状也统一成 missing_arg（改前是 empty_text）。
            _pos = _VP.解析().位置()
            _why = "type 没有要打的字（--text 为空）"
            if _pos:
                _why = ("type 只认 --text，你给的是位置参数 %r —— 一个字都没打出去"
                        "（旧版会静默吞掉并报 ok:true）" % _pos[0])
            _body = _VP.缺参("type", ["text"], _why,
                             "写法：type --window <标题> --text \"要打的字\"",
                             _VERB_ARGS.get("type"))[1]
            _body.update({"chars": 0, "text": _txt, "positional": _pos[:3],
                          "legacy_reason": "empty_text"})
            return 2, json.dumps(_body, ensure_ascii=False)
        # 2026-11-28.34：--by web 走 CDP（Input.insertText），不抢前台键盘。
        if str(arg("--by", "") or "") == "web":
            import 目标 as _T
            _w_t = str(arg("--window", "") or "")
            if not _w_t:
                return 2, json.dumps({"ok": False, "reason": "no_window",
                                      "why": "type --by web 需要 --window（哪个网页）"},
                                     ensure_ascii=False)
            _r_t = _T.web_type(_w_t, _txt, selector=arg("--selector") or None)
            _r_t["text"] = _txt
            if has("--dry"):
                _r_t["dry"] = True
                return (0 if _r_t.get("ok") else 2), json.dumps(_r_t, ensure_ascii=False)
            # 2026-12-05（C2 ⑧）：网页打字原来「直接 return」——不经过验收关，等于这条路没有判据。
            # 现在补上：证明「这一轮打的字真落在字段里」，用 严格_差分新命中（基线值 vs 本轮值，
            # nonce 就是这次要打的字），单看 source=web/changed=True 那种自报不算。
            _r_t = _验收关卡("web", _r_t,
                             前值=((_r_t.get("field_before") or {}).get("val")),
                             后值=((_r_t.get("field_after") or {}).get("val")),
                             nonce=_txt)
            mark("验收关", bool(_r_t.get("ok")), why=(_r_t.get("验收_拒因") or "")[:120])
            return (0 if _r_t.get("ok") else 2), json.dumps(_r_t, ensure_ascii=False)
        # 2026-11-26（剪辑师 T4）：type 原来完全不看 --window —— 「type --window X」会把字打进
        # 当时真正有焦点的别人窗口（实测打进了 DSH 输入框）。与 key_cmd 同款前台守卫。
        _want_t = str(arg("--window", "") or "")

        # 2026-12-13 fix-handle-gate：--handle 路径不再自建闸。改前这一段自己读句柄、自己算阈值
        # （写死 4.0，与 闸门.MIN_USER_IDLE 形成第二个来源）、自己把 --allow-now 写进 _GATE_OVERRIDE、
        # 再自己调一次 _yield_gate 并把回执字段起名 guard_step="yield"——与 guard_common 的重叠部分
        # 一漂开就是闸门漏洞（阈值两套、覆盖优先级两套、回执字段两套）。现在只有一个入口 guard_common：
        #   · 阈值：它内部取 闸门.MIN_USER_IDLE，本段不出现第二个数；
        #   · --allow-now：它内部校验 --reason → 问闸 → _set_gate_override（_receipt_wrap 落 gate_override）；
        #   · 回执：拒绝时原样透出它的 dict，不改 guard_step 名（同一件事它叫 idle_ge_4s）。
        # 句柄带来的坐标/hwnd 到这里已经是解析好的输入，直接当参数传；want_win 用句柄带的那扇窗口。
        # 「先点一下输入框」不是闸的一部分，是放行之后的一步（stage 名 聚焦点击，回执 focus_clicked）。
        _focus_clicked = None
        _hrec_t = globals().get("_HANDLE")
        _handle_on_t = bool(_hrec_t) and (not has("--dry"))
        _would_focus_t = None
        if _want_t and not _handle_on_t:
            # 只有「没有句柄」时才在这里置前：有句柄＝置前/让位/提权全交给 guard_common 一次做完
            # （否则同一条命令会问两次闸）。
            if not fg_is_target(_want_t):
                if has("--dry"):
                    _would_focus_t = _want_t
                else:
                    focus_window(_want_t)
                    time.sleep(0.2)
            if (not has("--dry")) and not fg_is_target(_want_t):
                return 1, json.dumps({"ok": False, "reason": "foreground_not_target", "chars": 0,
                                      "want": _want_t, "foreground": fg_title() or "",
                                      "why": "前台不是目标窗口，拒绝打字（字会打进别人窗口）",
                                      "hint": "先 spine focus --window，或核对窗口标题"}, ensure_ascii=False)
        # 2026-11-27（keeper）：句柄带 center 时先点一下聚焦——把焦点落到句柄记的那个控件上，
        # 这样 type 的字会进对输入框，而不是打到「前台窗口当前焦点」。
        # 2026-12-13 fix-handle-gate：这段改前自己维护了半套闸（阈值写死 4.0、自己读环境变量、
        # 自己写覆盖全局、再把回执字段起名 guard_step="yield"），与 guard_common 是同一件事的第二份实现。
        # 现在这里**没有闸**了：只调一次 guard_common（置前/让位/覆盖/坐标换算/弹窗/落点/控件类型/
        # 桌面别名/提权闸全部在里面），拒绝就原样吐它的回执。点一下聚焦只是它放行之后的一步。
        if _handle_on_t:
            _hc_t = _hrec_t.get("center") or []
            if len(_hc_t) >= 2:
                _hwin_t = (str(_hrec_t.get("win") or "").replace("(printwindow)", "").strip()
                           or _want_t or None)
                _rc_g_t, _gc_t = guard_common(int(_hc_t[0]), int(_hc_t[1]), _hwin_t,
                                              allow_covering=has("--allow-covering"), verb="type")
                if _rc_g_t:
                    mark("点击", False, why=str(_gc_t.get("why") or _gc_t.get("reason") or "")[:120])
                    return _rc_g_t, json.dumps(dict(_gc_t, verb="type", chars=0, text=_txt),
                                               ensure_ascii=False)
                _fx_g = int(_gc_t.get("cx", _hc_t[0]))
                _fy_g = int(_gc_t.get("cy", _hc_t[1]))
                # 闸之后的一步（不是闸）：把焦点落到句柄记的那个控件上，再打正文。
                mark("聚焦点击", True, at=[_fx_g, _fy_g],
                     hwnd=_gc_t.get("window_hwnd") or int(_hrec_t.get("hwnd") or 0),
                     why="guard_common 放行后的显式一步：聚焦句柄记的控件（回执 focus_clicked）")
                run_motor("-Action", "click", "-X", str(_fx_g), "-Y", str(_fy_g))

                time.sleep(0.2)
                _focus_clicked = [_fx_g, _fy_g]
        f0 = focused_info()
        if has("--dry"):
            _dt = {"ok": True, "dry": True, "would_type": _txt,
                   "chars": len(_txt), "focus": f0,
                   "why": "--dry：只判焦点，没有打字"}
            if _focus_clicked:
                _dt["would_focus_click"] = _focus_clicked
            if _would_focus_t:
                _dt["would_focus"] = _would_focus_t
            _attach_owner_busy(_dt)
            _dt = _stamp_handle(_dt)
            _dt = _验收关卡("type", _dt)   # 2026-12-05：dry 也留一条 check，回执不出现「没走过关卡」的空窗
            return 0, json.dumps(_dt, ensure_ascii=False)
        # 2026-11-28（全面测试）：焦点不在可输入控件时，type 原来照样报 ok:true/chars:N。
        # 实测：把焦点点到 MenuItemControl:文件(F) 上再 type，回 chars:6，截图看一个字没进去。
        # 与 key_cmd 的 focus_editable 判据对齐：读得到焦点、且不是可输入控件 → 拒打。
        if f0 and not is_edit(f0):
            return 2, json.dumps({"ok": False, "reason": "focus_not_editable", "chars": 0,
                                  "text": _txt, "focus": f0,
                                  "why": "焦点不在可输入控件（当前 %s）：字会打进空处，一个都落不进输入框" % f0,
                                  "hint": "先 spine click 输入框（或 --handle 指到输入框）再 type"},
                                 ensure_ascii=False)
        # 2026-11-28（状态优先）：打字前先读一次焦点控件的文字，打完再读。
        # 读得到、前后一样 → 不能算成功（字可能打进了只读控件/空处）；读不到就不下结论。
        _tb = None
        if not has("--dry"):
            try:
                _tb = _read_ui_text()[0]
            except Exception:
                _tb = None
        # 2026-11-30（维修师实测）：输入框里已有 25 字草稿时 type 9 字，25 字被整段替换掉了
        # （焦点进来时常带全选，粘贴就顶掉原文；撤一步也只撤得掉新打的字）。
        # 2026-12-05（C2 身份）：打字窗口的身份（pid/hwnd/title/build）打前打后各读一次。
        # 为什么：字打进了「另一个同名窗口」时回读文字照样对得上，只有窗口身份能分辨；
        # 没给 --window / --handle 时用当前前台窗口顶上（那一版打的本来就是前台）。
        # 2026-12-06 fix-4（C1）：算得早一步——紧接着的 ^{END} 与 type 都要带着它进闸
        # （原来 type 不带 -Hwnd，run_motor 只能靠前台猜目标，管理员窗口就会被静默吞掉）。
        try:
            _thw = _spec_hwnd(_want_t) if _want_t else int((globals().get("_HANDLE") or {}).get("hwnd") or 0)
        except Exception:
            _thw = 0
        if not _thw:
            try:
                _thw = _fg_hwnd() or 0
            except Exception:
                _thw = 0
        _hw_args = (["-Hwnd", str(int(_thw))] if _thw else [])
        # 2026-12-11 假红判据：追加模式先取输入框原值。取到才敢判「原值没被顶掉」；
        # 取不到就交给判据按未验证处理（不写绿）。
        _tval, _tval_ev = None, "not_read"
        if not has("--dry"):
            try:
                _tval, _tval_ev = _read_input_value(_thw)
            except Exception as _e_tv:
                _tval, _tval_ev = None, "error:%s" % str(_e_tv)[:60]
            if _tval is None and _tb is not None:
                # 2026-12-11（review-2 m7①）：逐控件通道全读不到时，退到聚焦控件文本——但必须
                # 先证明这个聚焦控件属于目标窗口（同进程 + 同目标 hwnd 链）。改前直接拿
                # _read_ui_text()[0]（任意焦点控件的字），别的程序的文本会混成「原值」，
                # 追加判据据此错红错绿，C2 那类假绿会换处复发。
                _fvb, _fvev = None, "not_read"
                try:
                    _fvb, _fvev = _focused_input_value(_thw)
                except Exception as _e_fb:
                    _fvb, _fvev = None, "error:%s" % str(_e_fb)[:60]
                if _fvb is not None:
                    _tval, _tval_ev = _fvb, _fvev
                else:
                    _tval_ev = "%s；聚焦文本未采信（%s）" % (_tval_ev, _fvev)
        # 默认改成「接着写」：先把光标挪到末尾（顺带清选区）；要覆盖请显式 --replace。
        _append_mode = None
        if _tb and not has("--replace") and not has("--dry"):
            _rc_end, _b_end = run_motor(*(("-Action", "key", "-Keys", "^{END}") + tuple(_hw_args)))
            if _rc_end not in (0,):
                # 键没发出去就不再往下打正文（fix-4 C1：闸拒绝/锁冲突必须原样透出，不许当成功）
                # 2026-12-06 fix-5（m1）：闸拒绝时 step 保持 "gate"，不许改写成 select_all——
                # 改前把「闸拒」伪装成「全选失败」，下游按 step 分类的判据全看错一层。
                _de = _last_json(_b_end)
                if str(_de.get("step") or "") != "gate":
                    _de.update({"reason": _de.get("reason") or "key_gated",
                                "step": "select_all"})
                _de.update({"ok": False, "sent": False, "target_hwnd": int(_thw or 0)})
                return _rc_end, json.dumps(_de, ensure_ascii=False)
            time.sleep(0.08)
            _append_mode = True
        _id_before_t = _ident_of_hwnd(_thw) if _thw else {}
        rc3, b3 = run_motor(*(("-Action", "type", "-Text", _txt) + tuple(_hw_args)))
        mark("输入", rc3 == 0, n=len(str(arg("--text", ""))))
        # 2026-12-12（P18 fix-3 / 复审 C1）：这里原来固定等 0.2s 再读焦点，判据是「焦点类型没变」。
        # 改成轮询同一条判据（上限仍 0.2s）：焦点本来就停在原控件时不再白等 200ms。
        _t_f2 = time.perf_counter()
        f2 = focused_info()
        while True:
            _k2 = (f2 or "").split(":", 1)[0].strip()
            if (not f0) or (_k2 == (f0 or "").split(":", 1)[0].strip()):
                break
            if (time.perf_counter() - _t_f2) >= 0.2:
                break
            time.sleep(0.02)
            f2 = focused_info()
        _t0 = (f0 or "").split(":", 1)[0].strip()
        _t2 = (f2 or "").split(":", 1)[0].strip()
        kept = (not f0) or (_t0 == _t2)
        mark("回读焦点", kept, before=f0, after=f2)
        # 2026-12-13（core-json-scrape-clones）：抓取收到 回执解析（多行 JSON + 尾随行都认）；
        # 抓不到时保持原来的兜底形状 {"ok": rc==0, "raw": ...}，不改成 None——
        # 下面 d.get("ok") / d["focus_before"] 直接当 dict 用。
        _r3 = _回执.解析(b3 if b3 is not None else "", expect="last")
        if _r3["ok"] and isinstance(_r3["data"], dict):
            d = _r3["data"]
        else:
            d = {"ok": rc3 == 0, "raw": (b3 or "")[-200:], "receipt_kind": _r3["kind"]}
        d["focus_before"] = f0
        d["focus_after"] = f2
        d["focus_kept"] = kept
        if d.get("ok") and not kept:
            d["ok"] = False
            d["why"] = "文字发出去了但焦点变了（" + _t0 + " → " + _t2 + "）：可能没落到目标输入框"
        if _focus_clicked:
            d["focus_clicked"] = _focus_clicked
        if _append_mode:
            d["append_mode"] = True
            d["hint_append"] = "原内容已保留，新字接在末尾；要覆盖请加 --replace"
        # 状态优先：能读到文字就比前后；一样就判「没落地」（这一条不靠像素、不靠 chars 自报）
        try:
            _ta = _read_ui_text()[0]
        except Exception:
            _ta = None
        d = _type_state_verdict(d, _tb, _ta)
        # 2026-11-28（A2）：--expect 时打完立刻回读，读不到就判没落地（不靠 chars 自证）。
        _exp = str(arg("--expect", "") or "")
        if _exp and d.get("ok"):
            _now, _eng, _finfo = _read_ui_text()
            _hit = bool(_now is not None and _exp in _now)
            d["verified"] = _hit
            d["verify_engine"] = _eng
            d["verify_focus"] = _finfo
            if _now is not None:
                d["verify_len"] = len(_now)
            if not _hit:
                d["ok"] = False
                d["why"] = "字发出去了但回读不到期望串（验 %r，读回 %s）——判没落地" % (_exp[:40], ("%d 字" % len(_now)) if _now is not None else _eng)
        # 2026-12-05（C1）：轮询终态 + 稳定绿。单次回读可能是界面还在刷的中间帧，也可能刚好
        # 读到上一帧——两次连续读数一致才算稳定（只认稳定绿，不认「读了一次像是对的」）。
        # 读不到文字就不空转 1.2s，直接记「无终态证据」，交给验收关判红。
        _stable, _polls = None, 0
        _t_poll0 = time.time()
        _last = _ta
        _reads = [_ta] if _ta is not None else []   # 2026-12-05：整串读数留给判据看（不是只看最后一次）
        if _last is None:
            _stable = False
        else:
            while (time.time() - _t_poll0) < 1.2:
                time.sleep(0.03)
                _polls += 1
                _now_t = _read_ui_text()[0]
                if _now_t is not None:
                    _reads.append(_now_t)
                if _now_t is not None and _now_t == _last:
                    _stable = True
                    break
                if _now_t is not None:
                    _last = _now_t
            if _stable is None:
                _stable = False
            _ta = _last
        d["回读稳定"] = _stable
        d["回读轮询"] = _polls
        d["回读序列"] = _reads[-6:]
        # 2026-12-05（C2 身份）：打完再读一次窗口身份 —— 打前打后不是同一个（pid/build 变了，
        # 窗口号被复用）就不是「打进了这个窗口」，判据那边会按 严格_身份 判红。
        try:
            d["fg_after"] = _fg_hwnd()
        except Exception:
            d["fg_after"] = None
        _id_after_t = _ident_of_hwnd(_thw) if _thw else {}
        # 2026-12-05（节点 4182 C1）：期望不许再取打前那次解析（_id_before_t）——同源即恒绿。
        # 期望只从侧车（instance.json）来；没声明就是「同源前后比对」，判据里会写明它不是独立核对。
        try:
            _贴身份期望(d, str(arg("--expect-instance") or "").strip(),
                    str(arg("--expect-build") or "").strip(), _thw)
        except Exception as _est:
            d["sidecar_status"] = "missing"
            d["identity_expected_source"] = "解析出错：%s" % str(_est)[:100]
        if _id_before_t:
            d["identity_before"] = _id_before_t
            d["identity_actual"] = _id_after_t
            d["window_pid"] = _id_before_t.get("pid")
            d["window_hwnd"] = _id_before_t.get("hwnd")
            d["window_title"] = _id_before_t.get("title")
            d["window_build"] = _id_before_t.get("build")
            if not d.get("identity_expected"):
                d["identity_note"] = ("没有独立信源（侧车）：这条身份只做打前/打后同源比对，能抓「号被复用」，"
                                      "抓不到「连错环境」。要核环境请传 --expect-instance <注入器写的 tag>。")
        else:
            d["identity_note"] = "打字目标窗口查不到（没给 --window，也没有 --handle，前台也读不到）：身份证据缺失"
        # 生产验收关：字到底落进那个控件没有——只认 UIA 实时回读，执行器自报的 chars 不算证据。
        d = _验收关卡("type", d, 输入=_txt, 前文本=_tb, 后文本=_ta, 期望=_exp,
                      替换=has("--replace"), 稳定=_stable, 轮询=_polls, 读数=_reads,
                      # 2026-12-11 假红判据配套（证据管线）：判据的「自己回读」分支只认
                      # 回读序列/回读轮询 两个键。回执里本来就有 d["回读序列"]/d["回读轮询"]，
                      # 以前只把 读数/轮询 传进去，判据拿不到 → 这条必需证据永远停在「未验证」，
                      # type 的正向永远过不了关。这里把同一份证据按判据认的名字递过去，不放宽任何判决。
                      回读序列=(list(_reads) if _reads else None), 回读轮询=_polls,
                      追加原值=_tval, 追加证据=_tval_ev,
                      目标hwnd=_thw)   # 2026-12-05 fix-4：判据按这个句柄自己读正文（焦点读不到时）
        mark("验收关", bool(d.get("ok")), why=(d.get("验收_拒因") or "")[:120])
        d = _stamp_handle(d)
        # 2026-12-06 fix-5（m2）：闸拒绝统一 rc=2（与 key/menu 同口径），不再笼统给 9。
        # 9 是「发了但没验过/没打进去」，闸拒是「一个键都没发」，两者不是一个意思。
        _rc_t = 2 if str(d.get("step") or "") == "gate" else (0 if d.get("ok") else 9)
        return _rc_t, json.dumps(d, ensure_ascii=False)
    if cmd == "key":
        # 2026-11-28.34：--by web 走 CDP，不抢前台键盘。
        if str(arg("--by", "") or "") == "web":
            import 目标 as _T
            _w_k = str(arg("--window", "") or "")
            _k_k = str(arg("--key", "") or arg("--name", "") or "ENTER")
            if not _w_k:
                return 2, json.dumps({"ok": False, "reason": "no_window",
                                      "why": "key --by web 需要 --window（哪个网页）"},
                                     ensure_ascii=False)
            _r_k = _T.web_key(_w_k, _k_k)
            return (0 if _r_k.get("ok") else 2), json.dumps(_r_k, ensure_ascii=False)
        # 2026-11-20：原来直接 run_ps 发键（SendKeys 无窗口参数、不验焦点）→ ^L 打空。
        # 现在走 key_cmd：前台守卫 + 地址栏先取焦点 + 回读焦点，见文件上方函数注释。
        return key_cmd()
    if cmd == "scroll":
        # 2026-11-21 修（D8）：方向原来不校验，dir=sideways 也照样 ok:true 并回执 SCROLL sideways
        # 2026-11-21（剪辑线指出）：缺 --dir 时原来默认 down 并真滚屏，属于「静默动作」。
        _raw_dir = str(arg("--dir", "") or "").strip()
        if not _raw_dir:
            return 2, json.dumps({"ok": False, "why": "scroll 缺 --dir：必须显式给 up/down/left/right（不再默认 down 静默滚屏）"}, ensure_ascii=False)
        _want_win, _err = _require_window("scroll")
        if _err:
            return 2, json.dumps(_err, ensure_ascii=False)
        _xv = str(arg("--x", "") or "").strip()
        _yv = str(arg("--y", "") or "").strip()
        # 2026-11-23（t7 F4）：原来 --x 数字、--y 非数字时把 y 静默当「没给」，等于悄悄换了个落点滚。
        # 现在只要给了任一坐标，就必须两个都是整数，否则显式拒绝、一格都不滚。
        if _xv or _yv:
            if not (_xv.lstrip("-").isdigit() and _yv.lstrip("-").isdigit()):
                return 2, json.dumps({"ok": False,
                                      "why": "scroll 的 --x/--y 必须同时给且都是整数（x=%r y=%r）：坐标非法，已拒绝、未滚轮"
                                             % (_xv, _yv)}, ensure_ascii=False)
            _sx, _sy = int(_xv), int(_yv)
        else:
            _sx = _sy = None
        _rc_v, _dv = cmd_scroll(_raw_dir, arg("--amount", "3"), _sx, _sy, _want_win,
                                has("--rel"), allow_covering=has("--allow-covering"), dry=has("--dry"))
        _dv = _stamp_handle(_dv)
        return _rc_v, json.dumps(_dv, ensure_ascii=False)
    if cmd == "msg":
        _rc_m, _bm = msg_cmd()
        if globals().get("_HANDLE"):
            try:
                _dm = _bm if isinstance(_bm, dict) else json.loads(_bm)
                if isinstance(_dm, dict):
                    _bm = json.dumps(_stamp_handle(_dm), ensure_ascii=False)
            except Exception:
                pass
        return _rc_m, _bm
    if cmd == "ledger":
        return ledger_cmd()
    if cmd == "gate":
        # 2026-12-14（core-contract-test-same-literal-bug 顺带）：gate 是 probe 的别名，
        # 回执原来原样透出 probe 的 verb，契约测试按「verb == 输入的动词」判就是红的。
        # 这里只改口径：verb 写 gate，底层动作留在 action=probe，判闸事实一个不变。
        _rc_g, _out_g = run_motor("-Action", "probe")
        try:
            _dg = json.loads(_out_g)
            if isinstance(_dg, dict):
                _dg["verb"] = "gate"
                _dg.setdefault("action", "probe")
                return _rc_g, json.dumps(_dg, ensure_ascii=False)
        except Exception:
            pass
        return _rc_g, _out_g
    if cmd in ("pixeldiff", "pixel"):
        # 2026-12-02（t19 ④）：no_target / no_image 原来只能 import 直接调，命令行验不了。
        return cmd_pixeldiff()
    if cmd in ("menu", "menupath"):
        return cmd_menu(arg("--window", ""), arg("--path", ""),
                        dry=has("--dry"),
                        gap_ms=int(str(arg("--gap", "260")) or 260),
                        accel=arg("--accel", ""),
                        verify=not has("--no-verify"))
    if cmd in ("--help", "-h", "help", "?"):
        # 2026-12-14（core-help-verbs-unreachable）：这里原来还列着 "verbs"，但它永远到不了——
        # 上面 `if cmd == "verbs": return verbs_cmd()` 已经早退。留着会让人以为 help 与 verbs
        # 走同一出口，实际是两套输出（help=用法文本，verbs=能力清单 JSON）。
        # 2026-11-30：以前 --help 会落到「未知动词」，等于这个入口没有说明书。
        # 2026-12-13（core-argv-side-parsers）：底本抽成 `_全局帮助底本()`，`_verb_help` 也用它，
        # 免得全局帮助出现两份（一份带 examples、一份不带）。
        return 0, json.dumps(_全局帮助底本(), ensure_ascii=False)
    return 2, json.dumps({"ok": False, "human_required": True, "reason": "unknown_verb",
                          "why": "未知动词: %s（找不到对应动作，交给人判断）" % cmd,
                          "verbs": _VERBS_QUICK,
                          "next": "确认动词拼写，或跑 --help 看清单"}, ensure_ascii=False)

def _menu_win_sig():
    """可见顶层窗口签名 {hwnd: {title, cls}}——只用来比对「发键前后有没有新窗口冒出」。"""
    try:
        import ctypes
        u = ctypes.windll.user32
        _dpi()  # 2026-12-06：并入统一入口（原来这里会把 pmv2 覆盖成 System 档）
        out = {}
        P = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        # 2026-12-13（core-window-enum-clones）：枚举收口到 窗口表（只要可见；
        # 这里历史口径是「标题可为空也要收」，所以不用 有标题 预设）。
        import 窗口表
        for _w in 窗口表.安全列举(过滤="可见", 排序="z"):
            out[int(_w["hwnd"])] = {"title": _w["title"], "cls": _w["cls"]}
        return out
    except Exception:
        return {}


def _accel_to_spine(s):
    """'Ctrl+F' → '^f'；'Ctrl+Shift+G' → '^+g'；非单字符键进花括号。"""
    _m = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+", "win": "~", "meta": "~"}
    parts = [p.strip() for p in str(s or "").split("+") if p.strip()]
    if not parts:
        return ""
    pre, last = "", parts[-1]
    for p in parts[:-1]:
        pre += _m.get(p.lower(), "")
    if len(last) == 1:
        return pre + last.lower()
    return pre + "{" + last.upper() + "}"


def _menu_items_uia(popup_hwnd, cap=90):
    """读一次弹层里的项名。UIA 的名字尾部常带加速键，形如 '查找(F)...\\tCtrl+F'。
    只在必须的时候读一次——实测连续扫菜单会打断菜单激活（见 cmd_menu 的 why）。"""
    try:
        tgt = _target_mod()
        auto = tgt._sem().auto
        ctrl = auto.ControlFromHandle(int(popup_hwnd))
        out = []

        def walk(c, d=0):
            if d > 2 or len(out) >= cap:
                return
            try:
                kids = c.GetChildren()
            except Exception:
                return
            for k in kids:
                try:
                    nm = k.Name or ""
                except Exception:
                    nm = ""
                try:
                    ct = (k.ControlTypeName or "").replace("Control", "")
                except Exception:
                    ct = ""
                try:
                    _en = bool(k.IsEnabled)
                except Exception:
                    _en = None
                try:
                    _bb = k.BoundingRectangle
                    _rr = [int(_bb.left), int(_bb.top), int(_bb.width()), int(_bb.height())]
                except Exception:
                    _rr = None
                out.append({"n": nm, "t": ct, "e": _en, "r": _rr,
                            "mn": _menu_mnemonic_of(nm)})
                walk(k, d + 1)

        walk(ctrl)
        return out
    except Exception as e:
        return [{"err": "%s: %s" % (type(e).__name__, e)}]


def _menu_mnemonic_of(name):
    """'查找(F)...\tCtrl+F' → 'F'；没有括号助记键 → None。"""
    import re as _re
    _m = _re.search(r"[（(]\s*([A-Za-z])\s*[)）]", str(name or ""))
    return _m.group(1).upper() if _m else None


def _ime_like_window(cls, title):
    """输入法/组字窗：它们冒出来跟「键真生效」没有因果关系（t8 实测：Alt+X 乱按触发输入法，
    组字窗 MSCTFIME Composition 被当成「菜单生效」的证据，正文里还多出个 f）。"""
    _c = str(cls or "")
    _t = str(title or "")
    for _k in ("MSCTFIME", "MSCTF", "Default IME", "CitImeWindow", "InputMethod"):
        if _k in _c or _k in _t:
            return True
    return _c.strip() == "IME"


def _win_of_title(want):
    """标题含 want 的可见顶层窗口 → (hwnd, pid)。找不到 (None, None)。"""
    try:
        import ctypes
        _want = str(want or "").lower()
        _hit = (None, None)
        for _h, _v in (_menu_win_sig() or {}).items():
            if _want and _want in str(_v.get("title") or "").lower():
                _pid = ctypes.c_ulong()
                ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(int(_h)),
                                                             ctypes.byref(_pid))
                _hit = (int(_h), int(_pid.value))
                break
        return _hit
    except Exception:
        return (None, None)


def _load_img(p):
    """读一张图；路径空/不存在/打不开都返回 None（→ _pixel_area_verdict 会报 no_image）。"""
    p = str(p or "").strip()
    if not p:
        return None
    try:
        if not os.path.exists(p):
            return None
        from PIL import Image
        im = Image.open(p)
        im.load()
        return im.convert("RGB")
    except Exception:
        return None


def cmd_pixeldiff():
    """只跑「变化的像素归谁」这一件事，命令行可复现。

    2026-12-02（t19 ④）：
      · no_image  ：--image-a/--image-b 指向不存在或打不开的文件
      · no_target ：图正常但**不给** --hwnd
      · trusted / foreign / unknown / no_change：给齐图和 --rect --hwnd
    """
    _a = str(arg("--image-a", "") or "").strip()
    _b = str(arg("--image-b", "") or "").strip()
    _rect = str(arg("--rect", "") or "").strip()
    if not _rect:
        return 2, json.dumps({"ok": False, "why": "缺 --rect x1,y1,x2,y2"}, ensure_ascii=False)
    try:
        _r = [int(v) for v in _rect.replace("，", ",").replace(";", ",").split(",")[:4]]
        if len(_r) != 4:
            raise ValueError("need 4")
    except Exception:
        return 2, json.dumps({"ok": False, "why": "rect 不合法", "got": _rect}, ensure_ascii=False)
    try:
        _h = int(str(arg("--hwnd", "") or "").strip() or 0)
    except Exception:
        _h = 0
    _c, _t = _pix_knobs()
    _v = _pixel_area_verdict(_load_img(_a), _load_img(_b), _r, _h, cap=_c, thr=_t)
    _v["inputs"] = {"image_a": _a or None, "image_b": _b or None,
                    "rect": _r, "hwnd": _h}
    _v["ok"] = True
    _v["state"] = "ok"
    return 0, json.dumps(_v, ensure_ascii=False, default=str)


def cmd_menu(want_win="", path="", dry=False, gap_ms=260, accel="", verify=True):
    """2026-12-01：菜单点不动时的明确路径。t3 判定实验后重写（实测见下）。

    实测（t3，2026-12-01，真 Win32 记事本 pid 35112 / hwnd 49353010，UIA 读 MenuItem 焦点，
    不是看截图）：
      ① 助记键**一次就调用**，不需要再按回车：Alt+E 展开后按 F，查找对话框 3/3 打开；
         「F 只让项高亮、要回车」这个猜测**不成立**。
      ② 当初「按 F 菜单关掉、不执行」的复现条件，是**每 50ms 用 UIA 深扫一遍菜单**：同样的
         键序在采样线程盯着时稳定变成「菜单关闭 + 无对话框」，正文也没被插入 f（EDIT len=0）。
         结论：发键期间别连续 UIA 扫菜单，这个函数只在必须时读一次。
      ③ 另一类窗口（Win11 11.2609 的 WinUI3 记事本）菜单项名里**没有括号助记键**（叫「编辑」
         不叫「编辑(E)」），助记键那条路对它不存在；它的「查找」是加速键 Ctrl+F。这类窗口走
         --accel，或让本函数从项名尾部（"\tCtrl+F"）读加速键再发。

    「ok」只表示键发出去了；看 `state`：confirmed=看到新窗口，sent_unverified=没看到（不等于没生效）。
    """
    import re as _re
    _items = [x.strip() for x in str(path or "").split("/") if x.strip()]
    _mk = []
    for _it in _items:
        _m = _re.search(r"[（(]\s*([A-Za-z])\s*[)）]", _it)
        _mk.append(_m.group(1).upper() if _m else None)
    if not _items and not accel:
        return 2, json.dumps({
            "ok": False, "reason": "missing_path",
            "why": "menu 要 --path，写法「编辑(E)/查找(F)」；没有助记键的窗口用 --accel \"Ctrl+F\"",
            "next_cmd": "python 脊髓统.py menu --window 记事本 --path \"编辑(E)/查找(F)\"",
        }, ensure_ascii=False)
    if not want_win:
        return 2, json.dumps({
            "ok": False, "reason": "missing_window",
            "why": "menu 必须给 --window——键只发给前台，没窗口就没法保证打给谁",
        }, ensure_ascii=False)
    if not accel and any(k is None for k in _mk[:-1]):
        return 2, json.dumps({
            "ok": False, "reason": "no_mnemonic",
            "items_without_mnemonic": [_items[i] for i, k in enumerate(_mk[:-1]) if k is None],
            "why": ("路径中间那级没有括号助记键，展开不了下一级（WinUI3 记事本这类窗口就是"
                    "「编辑」不叫「编辑(E)」）。改用 --accel 直接发加速键。"),
            "next_cmd": "python 脊髓统.py menu --window 记事本 --accel \"Ctrl+F\"",
        }, ensure_ascii=False)
    if dry:
        return 0, json.dumps({
            "ok": True, "dry": True, "window": want_win, "path": _items,
            "keys": _mk, "accel": _accel_to_spine(accel) if accel else None,
            "why": "--dry：只把路径拆成助记键/加速键，一个键都没发",
        }, ensure_ascii=False)
    _fg = fg_title() or ""
    if want_win.lower() not in _fg.lower():
        focus_window(want_win)
        time.sleep(0.25)
        _fg = fg_title() or ""
        if want_win.lower() not in _fg.lower():
            return 1, json.dumps({
                "ok": False, "reason": "not_foreground", "want": want_win, "foreground": _fg,
                "why": "前台不是目标窗口，拒绝发键（键会打进别人窗口）",
            }, ensure_ascii=False)
    # 2026-12-02（t12 追补，队长拍板）：基线始终要读——它是「事前核对」的底，
    # 不是「事后验证」。--no-verify 只关事后那一步。
    _sig0 = _menu_win_sig()
    _sent, _failed, _strategy, _extra = [], [], "mnemonic", {}
    # 事前核对账本：每一级核对了什么、结论是什么，逐级写进回执 precheck。
    _precheck = {"done": True, "levels": [],
                 "checks": ["level_popup_exists", "item_exists", "item_enabled", "no_ambiguity"]}

    def _send_failed_receipt(_label, _rc, _err=""):
        """2026-12-02（t6 审 B3）：键没发出去，就不许写 keys_sent、不许 ok:true。
        改前：五次 run_motor 返回值全丢，键没发出去回执照样 keys_sent + ok:true。"""
        _why = ("第 %s 级键没发出去（rc=%s%s），已停手，没往下一级发。"
                % (_label, _rc, ("，" + _err) if _err else ""))
        return 1, json.dumps({
            "ok": False, "state": "no_effect", "effect_state": "send_failed",
            "contract": _receipt_api_version(), "reason": "send_failed",
            "window": want_win, "path": _items, "strategy": _strategy,
            "keys_sent": _sent, "keys_failed": _failed, "extra": _extra, "why": _why,
            "precheck": _precheck,
            "verify": {"enabled": bool(verify), "state": None,
                       "checks": (["new_windows", "menu_popup", "target_pid"] if verify else [])},
            "next_cmd": "python 脊髓统.py selfcheck  （先看电机在不在，再重跑同一句）",
        }, ensure_ascii=False)

    def _send(_label, _ks):
        """发一次键并判 rc（t6 B3）。成功往 _sent 记可读标签；失败返回失败回执对象。"""
        try:
            _rc, _sb = run_motor("-Action", "key", "-Keys", _ks)
        except Exception as _e:
            _failed.append({"label": _label, "keys": _ks, "rc": None,
                            "err": "%s: %s" % (type(_e).__name__, str(_e)[:120])})
            return _send_failed_receipt(_label, None, "发键抛异常")
        if _rc != 0:
            _failed.append({"label": _label, "keys": _ks, "rc": _rc, "motor": str(_sb)[:160]})
            # 2026-12-06 fix-5（C1）：闸拒绝原样透出（step:"gate"/reason/need_user/gate_target）。
            # 改前统一包成 send_failed，need_user 被抹掉——读回执的人以为「键没发出去」，
            # 不知道是目标进程权限高、要她本人来点。
            _mg = _last_json(_sb)
            if str(_mg.get("step") or "") == "gate":
                _mg.setdefault("window", want_win)
                _mg.setdefault("path", _items)
                _mg.setdefault("strategy", _strategy)
                _mg.setdefault("keys_sent", _sent)
                _mg.setdefault("keys_failed", _failed)
                _mg.setdefault("extra", _extra)
                return _rc, json.dumps(_mg, ensure_ascii=False)
            return _send_failed_receipt(_label, _rc, str(_sb)[:80])
        _sent.append(_label)
        return None

    _pops = []
    _hit_row = None
    _accel_from = ""

    def _level_items():
        """读当前这一层弹层（只读一次；实测连续 50ms 扫菜单会打断激活）。"""
        # 2026-12-02（t12 追补）：读弹层是「决定按不按」的证据，不是「点完看好不好」，
        # 所以不受 --no-verify 影响。改前 --no-verify 会把这项核对照样省掉，
        # 等于给「不许瞎按」这条红线开了个后门。
        # 2026-12-02（t14）：同一条命令第一遍 popup_seen:0、第二遍正常——菜单刚弹出时
        # EnumWindows 有时还看不到 #32768。这里只补「读」，不重发键（重发就是替调用方按了）。
        _p, _tries = [], 0
        while _tries < 3:
            _tries += 1
            _sig1 = _menu_win_sig()
            _p = [h for h, v in _sig1.items() if v["cls"] == "#32768" and h not in _sig0]
            if _p:
                break
            time.sleep(0.12)
        _precheck["popup_reads"] = int(_precheck.get("popup_reads") or 0) + _tries
        _rows = _menu_items_uia(_p[0]) if _p else []
        return _p, _rows

    def _stop_receipt(_reason, _why, _detail=None):
        """项不在/是灰的/菜单没开：不再按后面的键，如实说清卡在哪一层，给出真实项清单。"""
        _d = {"ok": True, "contract": _receipt_api_version(), "window": want_win, "path": _items,
              "strategy": _strategy, "reason": _reason,
              "state": "sent_unverified" if _pops else "no_effect",
              "effect_state": _reason,
              "keys_confirmed": ["Alt+" + _mk[0]] if _pops else [],
              "keys_unverified": ([] if _pops else _sent),
              "keys_sent": _sent, "keys_failed": _failed,
              "effect": {"verified": bool(verify), "new_windows": [], "menu_opened": _pops},
              "precheck": _precheck,
              "verify": {"enabled": bool(verify), "state": None,
                         "checks": (["new_windows", "menu_popup", "target_pid"] if verify else [])},
              "extra": dict(_extra, **_detail or {}),
              "why": (_why + ("" if verify else
                               " 事后验证已关（--no-verify），事前核对照做。")),
              "next_cmd": ("python 脊髓统.py menu --window %s --path \"%s\"  （先按上面清单改正项名）"
                           % (want_win, "/".join(_items)))}
        return 0, json.dumps(_d, ensure_ascii=False)

    try:
        if accel:
            _strategy = "accel"
            _bad = _send(accel, _accel_to_spine(accel))
            if _bad:
                return _bad
        else:
            # 第一级：Alt+<助记键> 展开
            _bad = _send("Alt+" + _mk[0], "%" + _mk[0].lower())
            if _bad:
                return _bad
            time.sleep(gap_ms / 1000.0)
            # 2026-12-02（t10）：每往下一级，先核对「这一项在不在、是不是灰的」，再发键。
            # 改前根本不知道那一项存不存在就按助记键：Z 不存在照样进了 keys_sent；
            # 灰的项按了只会把菜单关掉（经典记事本正文为空时「查找」就是灰的）。
            for _i in range(1, len(_items)):
                _want = _re.sub(r"[（(].*?[)）]", "", _items[_i]).strip()
                _mn = _mk[_i]
                _pops, _rows = _level_items()
                _names = [str(r.get("n") or "") for r in _rows if r.get("n")]
                _grey = [n for n, r in zip(_names, [r for r in _rows if r.get("n")])
                         if r.get("e") is False]
                _extra.update({"popup_seen": len(_pops), "menu_items_read": len(_rows),
                               "want_item": _want, "level": _i,
                               "items_grey": _grey[:20]})
                if not _pops:
                    return _stop_receipt(
                        "menu_not_opened",
                        ("第 %d 级：Alt+%s 发出去后没看到菜单弹层（#32768）——这一级开没开不知道，"
                         "不敢接着按项键。先确认前台就是目标窗口、菜单条真的响应 Alt。"
                         % (_i, _mk[_i - 1])))
                # 2026-12-02（t12 ①）：同前缀/同助记键命中多项 = 报歧义，一个键都不发。
                # 改前 编辑(E)/查找 与 编辑(E)/查 会在 查找(F)/查找下一个(N)/查找上一个(V)
                # 三项里按 UIA 返回顺序静默挑一个按下去，还 confirmed —— 等于替调用方决定
                # 「我要哪个」。同一条纪律在元素级已经守住了（两候选不许猜），菜单级没守住。
                _cands = [r for r in _rows if _mn and r.get("mn") == _mn]
                _match_by = "mnemonic" if _cands else "prefix"
                if not _cands and _want:
                    for _r in _rows:
                        _nm = str(_r.get("n") or "")
                        if not _nm:
                            continue
                        _bare = _re.sub(r"\t.*$", "", _nm).strip()
                        if _bare == _want or _bare.startswith(_want) or _nm.startswith(_want):
                            _cands.append(_r)
                _precheck["levels"].append({
                    "level": _i, "want": _want, "mnemonic": _mn,
                    "popup_seen": len(_pops), "items_read": len(_rows),
                    "matched": (str((_cands[0] or {}).get("n") or "") if len(_cands) == 1 else None),
                    "candidates": [str((c or {}).get("n") or "") for c in _cands][:8],
                    "enabled": (None if not _cands else ((_cands[0] or {}).get("e") is not False)),
                    "verdict": ("ambiguous" if len(_cands) > 1 else
                                "missing" if not _cands else
                                ("disabled" if (_cands[0] or {}).get("e") is False else "ok")),
                })
                if len(_cands) > 1:
                    _cl = [{"name": str(r.get("n") or ""), "mnemonic": r.get("mn"),
                            "enabled": (r.get("e") is not False),
                            "rect": r.get("r")} for r in _cands]
                    return _stop_receipt(
                        "ambiguous_item",
                        ("第 %d 级按「%s」%s命中 %d 项：%s —— 一个键都没发。脊髓不替你决定按哪个；"
                         "请用带括号的完整项名重来（例：%s）。"
                         % (_i, _want or _mn,
                            ("助记键 %s " % _mn) if _match_by == "mnemonic" else "前缀",
                            len(_cl), "、".join([c["name"] for c in _cl]),
                            str(_cands[0].get("n") or "").split("\t")[0])),
                        {"candidates": _cl, "match_by": _match_by, "want_item": _want,
                         "example_item": str(_cands[0].get("n") or "").split("\t")[0]})
                _hit_row = _cands[0] if _cands else None
                if _hit_row is None:
                    return _stop_receipt(
                        "item_not_found",
                        ("第 %d 级菜单里没有「%s」（助记键 %s）。这一层真实有 %d 项：%s —— 没按它，"
                         "因为不知道按下去会落到哪。"
                         % (_i, _want, _mn or "无", len(_names), "、".join(_names[:20]))),
                        {"items": _names[:20]})
                if _hit_row.get("e") is False:
                    return _stop_receipt(
                        "item_disabled",
                        ("第 %d 级「%s」现在是**灰的**（UIA IsEnabled=false）——按了也只会把菜单关掉，"
                         "不会执行。灰的原因在目标窗口自己的状态（例：经典记事本正文为空时「查找」是灰的），"
                         "跟坐标和助记键都无关。" % (_i, _want)),
                        {"item": {"name": _hit_row.get("n"), "enabled": False,
                                  "rect": _hit_row.get("r")}})
                _extra["item_found"] = {"name": _hit_row.get("n"), "enabled": True,
                                        "rect": _hit_row.get("r")}
                _is_last = (_i == len(_items) - 1)
                if _is_last and not _hit_row.get("mn"):
                    # 末项没有括号助记键：读项名尾部的加速键，收掉菜单后再发
                    _strategy = "accel_from_uia"
                    _accel_from = str(_hit_row.get("n") or "").split("\t")[-1].strip()
                    try:
                        _rc_esc, _sb_esc = run_motor("-Action", "key", "-Keys", "{ESC}")
                        _extra["esc_rc"] = _rc_esc
                        if _rc_esc != 0:
                            _extra["esc_err"] = str(_sb_esc)[:120]
                    except Exception as _e_esc:
                        _extra["esc_err"] = "%s: %s" % (type(_e_esc).__name__, str(_e_esc)[:120])
                    time.sleep(0.15)
                    if not _accel_from or " " in _accel_from:
                        return _stop_receipt(
                            "no_mnemonic",
                            ("这一项「%s」既没有括号助记键、项名尾部也没有可读加速键——"
                             "没有能确定发出去的键。" % _want))
                    _bad = _send(_accel_from, _accel_to_spine(_accel_from))
                    if _bad:
                        return _bad
                else:
                    _key = _hit_row.get("mn") or _mn
                    _bad = _send(_key, _key.lower())
                    if _bad:
                        return _bad
                    if not _is_last:
                        time.sleep(gap_ms / 1000.0)
    except Exception as _em:
        return 1, json.dumps({"ok": False, "reason": "motor_error", "sent": _sent,
                              "why": "发键失败：%s" % str(_em)[:120]}, ensure_ascii=False)

    # ---- 效果证据：只认「能证明是目标窗口自己冒出来的东西」 ----
    _effect = {"verified": bool(verify)}
    _state = "sent_unverified"
    _tpid = None
    _th = 0
    if verify:
        try:
            _th, _tpid = _win_of_title(want_win)
        except Exception:
            _tpid = None
    _new, _open, _dropped = [], [], []
    # 2026-12-05（节点 4182 C4）：菜单的身份期望取**目标窗口真实所有者进程 pid**——
    # 现读 GetWindowThreadProcessId，不沿用 _win_of_title 顺手给的 pid（那是同一条链）,
    # 也不许硬编码 target_pid 冒充（复审：旧判据拿 effect.target_pid 与自己造的行比，自证循环）。
    _owner = {"hwnd": None, "pid": None, "build": None}
    try:
        import ctypes as _ct2
        _th2 = 0
        try:
            _th2 = int(_th or 0)
        except Exception:
            _th2 = 0
        if not _th2:
            try:
                _th2 = int(_hwnd_for_title(want_win) or 0) if want_win else 0
            except Exception:
                _th2 = 0
        if _th2:
            _p2 = _ct2.c_ulong()
            _ct2.windll.user32.GetWindowThreadProcessId(_ct2.c_void_p(int(_th2)), _ct2.byref(_p2))
            _owner = {"hwnd": int(_th2), "pid": (int(_p2.value) or None),
                      "build": (_ident_of_hwnd(int(_th2)) or {}).get("build")}
    except Exception:
        pass
    if verify:
        time.sleep(0.35)
        _sig2 = _menu_win_sig()
        for _h, _v in _sig2.items():
            if _h in _sig0:
                continue
            _cls = str(_v.get("cls") or "")
            if _cls == "#32768":
                _open.append(_h)
                continue
            if _ime_like_window(_cls, _v.get("title")):
                _dropped.append({"h": _h, "t": _v.get("title"), "c": _cls,
                                 "why": "输入法/组字窗，不是执行结果"})
                continue
            _pid = None
            try:
                import ctypes as _ct
                _p = _ct.c_ulong()
                _ct.windll.user32.GetWindowThreadProcessId(_ct.c_void_p(int(_h)), _ct.byref(_p))
                _pid = int(_p.value)
            except Exception:
                _pid = None
            # confirmed 只认：目标进程自己的 #32770 对话框，或目标进程的其他窗口。
            # 别人的窗口（比如同花顺那个常驻 hexin_UserEnum 对话框）一律不算。
            if _cls == "#32770" and (_tpid is None or _pid == _tpid):
                _new.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                             "kind": "dialog"})
            elif _tpid is not None and _pid == _tpid:
                _new.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                             "kind": "own_window"})
            else:
                _dropped.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                                 "why": "不属于目标进程（pid=%s，目标 pid=%s），跟这次键无关"
                                        % (_pid, _tpid)})
        _effect.update({"new_windows": _new, "menu_opened": _open,
                        "dropped_windows": _dropped, "target_pid": _tpid,
                        "owner": dict(_owner)})
        if _new:
            _state = "confirmed"
        elif _open:
            _state = "partial"
        else:
            _state = "sent_unverified"

    # ---- keys_confirmed / keys_unverified：哪个键有独立证据，逐个别写清 ----
    # 改前一句 why 里一半说「键生效」、一半列着 Z/F 这种零证据的键。
    _first = "Alt+" + _mk[0] if (not accel and _mk and _mk[0]) else ""
    _keys_confirmed, _keys_unverified = [], []
    for _lab in _sent:
        if _state == "confirmed":
            _keys_confirmed.append(_lab)
        elif _state == "partial":
            (_keys_confirmed if _lab == _first else _keys_unverified).append(_lab)
        else:
            _keys_unverified.append(_lab)

    _why = ("按 %s 发完键（策略 %s，键：%s）。助记键**一次即可**，不用补回车。"
            % ("/".join(_items) if _items else ("--accel " + accel), _strategy, ",".join(_sent)))
    if not verify:
        _why += (" 事后验证已关（--no-verify），事前核对照做：%d 级都核过「这一项在不在、是不是灰的、有没有歧义」。"
                 % len(_precheck["levels"]))
    if _state == "confirmed":
        _why += (" 目标进程（pid=%s）弹出了 %s —— 末级键有独立证据。"
                 % (_effect.get("target_pid"),
                    ", ".join("%s(%s)" % (w.get("t"), w.get("c")) for w in _new[:3])))
        if _dropped:
            _why += " 另有 %d 个新窗口被排除（输入法窗/不属于目标进程，见 dropped_windows）。" % len(_dropped)
    elif _state == "partial":
        _why += (" 前 1 级确定展开（菜单弹层 %d 个），第 %d 级（%s）**未验证**：没看到目标进程冒出对话框或窗口；"
                 "键发过，但没有任何证据说它执行了。"
                 % (len(_open), max(1, len(_items)), ",".join(_sent[1:]) or "-"))
        if _dropped:
            _why += " 顺带排除了 %d 个不能算的新窗口（输入法窗/别人的窗口）。" % len(_dropped)
    else:
        _why += (" 没看到菜单也没看到新窗口——键发出去了，但没有任何证据说它生效；"
                 "要判断请自己读一次界面，别只信 ok。")
    _rec = {
        "ok": True, "state": "ok", "effect_state": _state, "contract": _receipt_api_version(),
        "window": want_win, "path": _items,
        "keys_sent": _sent, "keys_confirmed": _keys_confirmed,
        "keys_unverified": _keys_unverified,
        "strategy": _strategy, "effect": _effect, "extra": _extra, "why": _why,
        "precheck": _precheck,
        # 2026-12-05（节点 4182 C4）：菜单的身份证据与差分基线都要能核
        #   menu_owner_*  目标窗口真实所有者进程（GetWindowThreadProcessId 现读）
        #   diff_rows_before  差分基线：动作前就已经存在的顶层窗口号（判据只认这些行）
        #   new_windows 每行自带自己的 pid（脊髓统这边写，判据不再自己拼行）
        "menu_owner_pid": _owner.get("pid"),
        "menu_owner_hwnd": _owner.get("hwnd"),
        "menu_owner_build": _owner.get("build"),
        "diff_rows_before": [str(_h) for _h in (_sig0 or {}).keys()],
        "verify": {"enabled": bool(verify), "state": _state,
                   "executed": bool(verify),
                   "checks": (["new_windows", "menu_popup", "target_pid"] if verify else []),
                   # 2026-12-05 fix-6（节点 4182 C2）：关掉事后验证时回执里要有一句人话——
                   # 「事后验证未执行」，别让读回执的人把「键发出去了」当成「菜单执行了」。
                   "note": ("事后验证已执行（新窗口=菜单弹层/目标进程/target_pid 三项都核了）"
                            if verify else
                            "事后验证未执行（--no-verify / verify.enabled=false）："
                            "键发出去过，但没有新窗口/pid 证据，这次只能算未验证"),
                   # 2026-12-05（C1）：差分基线行数——「新窗口」到底比的是谁，回执里要能核
                   "baseline_windows": len(_sig0)},
    }
    # 2026-12-05（C1）：生产验收关。「键发出去了」不等于「菜单执行了」：
    # 没读到目标 pid / 没有差分基线 / 没等到 confirmed，一律按证据不足判红（原先是 ok:true）。
    # 2026-12-05（节点 4182 C4）：身份期望只从侧车（instance.json）来——调用方没传就留空，
    # 判据那边只用 menu_owner_* 与「新窗口自己的 pid」比，两边不共用一个变量。
    try:
        _贴身份期望(_rec, str(arg("--expect-instance") or "").strip(),
                str(arg("--expect-build") or "").strip(), (_owner or {}).get("hwnd") or 0)
    except Exception as _esm2:
        _rec["sidecar_status"] = "missing"
        _rec["identity_expected_source"] = "解析出错：%s" % str(_esm2)[:100]
    _rec = _验收关卡("menu", _rec)
    mark("验收关", bool(_rec.get("ok")), why=(_rec.get("验收_拒因") or "")[:120])
    return (0 if _rec.get("ok") else 9), json.dumps(_rec, ensure_ascii=False)

def main():
    """25.36 统一出口：动词原样跑 _main_impl，回执过一遍 _receipt_wrap。
    这样所有动词（含 ops/selfcheck 的每一步）都带 state/contract/layer；失败时落证据包。"""
    _t0 = time.time()
    _rec_depth = len(_REC_PENDING)
    try:
        rc, blob = _main_impl()
    finally:
        _VP.set_src(None)      # 七层：出口必清，异常路径也不留注入的 argv
    # 2026-12-08（节点 4ebc9ba6）：ps 的交付形态就是「一个 JSON 数组」（没有活任务时是 []）。
    # 套上统一回执后，调用方拿到的是 {ok:false, raw:"[]"} —— 数组被包没了，还平白判成 no_effect。
    # 只放行 ps 这一个只读动词，其余动词照旧过 _receipt_wrap。
    try:
        _cmd_ps = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    except Exception:
        _cmd_ps = ""
    if _cmd_ps == "ps" and not has("--receipt"):
        # 2026-12-08（e4bdc0d8）：带 --receipt 的 ps 要的是统一回执（契约测试按 schema 跑动词），
        # 所以只放行不带 --receipt 的原样数组。
        # 2026-12-11（复审 m1）：放行只看动词不看 blob 形状——服务读不到时 ps 吐的是
        # {"ok":false,"error":…}，那样原样返回就成了一条连 next/state/contract 都没有的失败回执。
        # 现在只有「真的是数组」才放行，失败形态照常过 _receipt_wrap。
        try:
            if isinstance(json.loads(blob), list):
                return rc, blob
        except Exception:
            pass
    # 2026-12-02（t14）：find 的总账。改前只有「走到最后一条路」的那条分支才写
    # elapsed_ms/deadline_ms；命中/候选/OCR 这些提前 return 的分支什么都不写，
    # 于是 900ms 跑完、调用方要 200ms，回执里一个字不提。这里统一盖戳。
    try:
        if _FIND_ACCT.get("deadline_ms"):
            _dac = json.loads(blob)
            if isinstance(_dac, dict):
                _dl = int(_FIND_ACCT.get("deadline_ms") or 0)
                _wall = int((time.time() - _t0) * 1000)
                _pwall = int((time.time() - globals().get("_PROC_T0", _t0)) * 1000)
                _dac["deadline_ms"] = _dl
                _dac["deadline_unit"] = _FIND_ACCT.get("deadline_unit")
                _dac["wall_ms"] = _wall
                _dac["proc_wall_ms"] = _pwall
                _dac["over_deadline_ratio"] = round(_wall / float(_dl), 2) if _dl else None
                _dac["over_deadline"] = bool(_dl and _wall > _dl)
                if _dac["over_deadline"]:
                    _dac["why"] = ((_dac.get("why") or "") +
                                   " 实际跑了 %dms，调用方要的是 %dms（%.2f 倍）——超了对调用方的承诺，"
                                   "我把它写在这儿，不等人来量。"
                                   % (_wall, _dl, _wall / float(_dl))).strip()
                blob = json.dumps(_dac, ensure_ascii=False)
    except Exception:
        pass
    # 2026-12-05（C2）：find 的验收关。find 一路提前 return（命中/候选/OCR/超时各走各的），
    # 没有一个「必然经过」的单点——就挂在这个统一出口：拿最终回执过 关卡("find")。
    # 它只做一件事：ok:true 但拿不出命中证据（matched≥1 且 items 非空）时翻红。
    # find 回执本身没有 matched 字段，验查找 会退到 candidates / rect / action 上取证据，
    # 一条都取不到 → 严格_至少命中 判 0 → 红。
    try:
        _cmd0 = (sys.argv[1] if len(sys.argv) > 1 else "").strip().lower()
    except Exception:
        _cmd0 = ""
    if _cmd0 and _cmd0 != "find":
        # 参数闸回执也要同一个出口过一遍：以前只有 find 调 _验收关卡，于是 hover/key/type 的
        # 闸回执没有 `验收`，形状不一致（review m5）。
        try:
            _dg = json.loads(blob)
        except Exception:
            _dg = None
        if isinstance(_dg, dict) and _dg.get("arg_gate"):
            _dg = _验收关卡(_cmd0, _dg)
            blob = json.dumps(_dg, ensure_ascii=False)
    if _cmd0 == "find":
        try:
            _df = json.loads(blob)
        except Exception:
            _df = None
        # review-2 m6：`find --help` 是说明书，不是一次查找——不能被「至少命中」关卡判红、
        # 也不该把 usage/args 折叠掉（折叠会正好吃掉要给人看的参数表）。
        _is_help = isinstance(_df, dict) and _df.get("help") is True
        if _is_help:
            blob = json.dumps(_df, ensure_ascii=False)
            try:
                return rc, blob
            except Exception:
                pass
        if isinstance(_df, dict):
            # 2026-12-05 fix-6（节点 4182 C1）：统一出口这一道也要拿到请求名（--name），
            # 否则 --by 之类提前 return 的路径没有期望名可比，会被判据判成「缺期望名」。
            try:
                _nm_main = str(arg("--name", "") or "").strip()
            except Exception:
                _nm_main = ""
            if not _nm_main:
                # --text 是 --name 的别名：验收关也要认，否则 `find --by ocr --text X`
                # 会带着空期望名走到判据里，把请求名核成「未验证」。
                try:
                    _nm_main = str(arg("--text", "") or "").strip()
                except Exception:
                    _nm_main = ""
            try:
                _cls_main = str(arg("--cls", "") or "").strip()
            except Exception:
                _cls_main = ""
            try:
                _tpl_main = str(arg("--tpl", "") or "").strip()
            except Exception:
                _tpl_main = ""
            # 2026-12-05 fix-7（裁定 1）：三类期望一起传，判据按给了哪一类判（全没给＝未验证）。
            _df = _验收关卡("find", _df, 期望名=_nm_main, 期望类=_cls_main, 期望模板=_tpl_main)
            blob = json.dumps(_df, ensure_ascii=False)
            if rc == 0 and not _df.get("ok"):
                rc = 9
    try:
        _rec_flush(_rec_depth, ok=(rc == 0))
    except Exception:
        pass
    try:
        return rc, _receipt_wrap(rc, blob, elapsed_ms=int((time.time() - _t0) * 1000))
    except Exception as e:
        try:
            sys.stderr.write("[receipt] 包装失败，补最小契约头后返回：%s\n" % str(e)[:200])
        except Exception:
            pass
        # 2026-12-14（债 core-contract-escape-paths）：包装自己炸了，以前是 `return rc, blob`——
        # 调用方按 contract/state/verb 读字段拿到 None，而这条恰恰是「程序自己出问题」时唯一的输出。
        # 这里手工补最小契约头；**不动业务字段**（ok/why/结果照原样），只多给可机读的五项 + 失败原因。
        try:
            _d = json.loads(blob)
            if not isinstance(_d, dict):
                _d = {"ok": rc == 0, "result": _d}       # 数组/标量：包一层，别丢内容
        except Exception:
            _d = {"ok": rc == 0, "why": str(blob or "")[:300]}
        _d.setdefault("contract", _receipt_api_version())
        _d.setdefault("api_version", _receipt_api_version())
        _d.setdefault("state", "ok" if rc == 0 else "failed")
        _d.setdefault("layer", "verb")
        _d.setdefault("verb", _receipt_cmd())
        _d.setdefault("ms", int((time.time() - _t0) * 1000))
        _d["receipt_wrap_error"] = str(e)[:200]
        return rc, json.dumps(_d, ensure_ascii=False)


if __name__ == "__main__":
    _CMD0 = sys.argv[1] if len(sys.argv) > 1 else "status"
    # 2026-11-25.43 她 m16615：整段活都亮着——动作类动词从进程开始到结束持续心跳
    _HUDTIP = None
    if _CMD0 in ("click", "type", "key", "scroll", "drag", "hover", "rclick", "dbl", "msg", "ops", "selfcheck"):
        try:
            import 提示 as _HUDTIP
            _HUDTIP.begin("脊髓·" + _CMD0)
        except Exception:
            _HUDTIP = None
    trace_begin(sys.argv[1] if len(sys.argv) > 1 else "status")
    try:
        rc, blob = main()
    except Exception as _e:
        rc = 1
        blob = json.dumps({"ok": False, "why": "未捕获异常：%s" % str(_e)[:300]}, ensure_ascii=False)
        # 2026-12-11（复审 m2）：这里是全文件唯一绕过统一出口的回执——连 contract/state/next 都没有。
        # 未捕获异常本身就是最该给出「下一步」的失败，走一遍 _receipt_wrap 再透出。
        try:
            blob = _receipt_wrap(rc, blob, cmd=_CMD0, elapsed_ms=int((time.time() - _PROC_T0) * 1000))
        except Exception:
            pass
        try:
            with open(os.path.join(HERE, "脊髓统-异常.log"), "a", encoding="utf-8") as _lf:
                _lf.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), str(_e)[:300]))
        except Exception:
            pass
    # 2026-12-12（P18 fix-1 / 复审 C2）：「命令墙钟」打在这里——main() 已跑完、回执 JSON 已成型，
    # 到 print 只剩 trace_end/HUD 收尾。口径：进程起手（_PROC_T0，模块开始加载）→ 回执成型，
    # **不含解释器启动**那 40~60ms（那一段由调用方的整进程秒表体现，测试里单列成「解释器基线」）。
    # 只给 plan 打：别的动词的 elapsed_ms 是另一套口径（main 起手算），混着读会错。
    try:
        if _CMD0 == "plan":
            _cmd_ms = int((time.time() - globals().get("_PROC_T0", time.time())) * 1000 + 0.999)
            _dc = json.loads(blob)
            if isinstance(_dc, dict):
                _dc["cmd_wall_ms"] = _cmd_ms
                _pm = _dc.get("plan_ms")
                if isinstance(_pm, int):
                    _dc["cmd_overhead_ms"] = _cmd_ms - _pm
                blob = json.dumps(_dc, ensure_ascii=False)
    except Exception:
        pass
    try:
        trace_end(rc, blob)
    except Exception:
        pass
    try:
        if _HUDTIP is not None:
            _HUDTIP.end()
    except Exception:
        pass
    print(blob)
    sys.exit(rc)
