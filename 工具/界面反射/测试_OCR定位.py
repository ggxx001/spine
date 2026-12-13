# -*- coding: utf-8 -*-
"""测试_OCR定位.py —— find --by ocr / --text 的不变量（2026-12-12，节点 f91ef855）

只锁不变量，不锁毫秒、不锁 OCR 文本顺序、不锁具体文案：
  1. --text 是 --name 的别名：单给 --text 能命中，且与 --name 给的 box/center 一致；
     两个同时给且不同 → rc=2、reason=conflicting_text_name（这里只核对 CLI 行为，不在本档重复实现）
  2. 真机正例：嘉立创 EDA 窗口里命中真实存在的字 → ok=true，center 落在返回的 box 内，score 是数字
  3. 真机负例：屏幕上不存在的字 → ok=false、reason=no_text_match（不是 unknown、不是 crash）
  4. 性能：20 次采样端到端 p95 < 3s。每次采样前清轨迹缓存（同进程 轨迹.clear()），让轨迹缓存必然未命中，
     测到的是真 OCR 那条路（不是缓存假绿）。**测量条件（review-7 C5）**：采样前先等窗口稳定
     （连续两轮整窗 OCR 行数相同 + 探针耗时差 < 0.3s），等待时间单列进尾行 settle_ms，不进采样。
  5. 不假绿：SPINE_OCR_ENGINE=none 强制引擎不可用 → ok=false、reason=ocr_unavailable、非 0 退出，
     且 layer 仍是 ocr（证明没有静默回退成 UIA/网页报成功）
  6. 置信度：回执有 score 字段；低分命中（< 0.5）不丢、只标 low_confidence:true 并写 why
  7. C1：低分命中不写轨迹缓存；缓存命中（source=trace）按当初的分数判把握，没分数就算没把握——
      同一低分命中连跑两次，第二次也不许被判成高置信（0.90 点击闸不许被缓存绕过）
  8. 目标.resolve --by ocr 与 脊髓统 是两份实现，都要锁：正例 rc=0+score 数字、负例 rc=2+
      no_text_match、禁用 rc=3+ocr_unavailable（只锁 rc 与 reason，不锁毫秒与 OCR 文本）

缓存纪律（review-3 M6）：本档**不碰**她真实的 轨迹/元素缓存.json。开跑前把 SPINE_TRACE_STORE
指到一个临时目录（子进程跟着继承），本档所有 clear/写入都落在那里；跑前跑后各读一次真实缓存的
sha256 与 items 作为「没动过」的证据，跑完删临时目录。
（review-3 M5）p95 只有在机器空载时才算判据：采样前量空载基线与并发进程数，基线超阈值 → 该档标
SKIP 并打印基线数字与原因，不算 PASS 也不算 FAIL。
（review-3 M4）判据 1 口径三处统一：正例 = EDA 屏上实际存在的那段字（当前「快速开始」）；
「搜索」只在搜索框可见时才存在，作为「搜索框可见时的期望样例」单列，不算判据 1 正例。
（review-4 m2 追加）「搜索」是**独立一条 case**：可见时必须命中，探不到不许只写 note 就算绿。
（review-5 C1 修正，2026-12-12 真机摸清）「搜索」不是只能在开始页找——开始页确实没有搜索框
（左侧库面板那个放大镜框占位是「过滤」；视图菜单只有 全屏/底部面板/窗口排列）。**打开文档之后**
菜单栏才有「放置(P)」，`放置 → 器件`（等价快捷键 Shift+F）打开的器件库里，搜索框占位文字就是
「搜索，至少2个字符」，屏幕上真能读到。所以这条 case 的默认路径改成「先看屏上有没有，没有就
把它打开」，实测命中→PASS（route=plus_menu），跑完 ESC 关掉对话框；只有 EDA 只开着开始页
（菜单栏没有「放置」，= 没打开任何文档，而本档不许去给她新建/打开工程）时才条件性 SKIP，
理由里带菜单路径 + 整窗 OCR 行清单，并把证据落 temp/。整档 PASS 不靠这条——「快速开始」那条
等价正例照旧在本档内 PASS。
（review-5 m3 边界声明）回归 的结构化入口只认「带 pass 键」的尾行；`{"skip_n":N}` 单独出现
判 **FAIL**（故意保守：宁可红，不许因为一个孤零零的 skip_n 就把整档放过）。本档用伪造尾行把
这条边界锁住，不改 回归.py 的框架。
（review-5 m4）finally 里除了「窗口 0」还要断言「进程 0」（按镜像名数 lceda-pro.exe）。
（review-4 m1 追加）正例探测等窗口稳定：最多 POS_WAIT_SECS(20s)，每 POS_RETRY_SECS(0.8s)
重探一轮；超时打印整窗 OCR 行数与前 12 条候选，不静默。
（review-4 C1 追加）SKIP 不许由环境变量单独触发：SPINE_PERF_LOAD_LIMIT **只能收紧**，最多
收到硬底线 LOAD_HARD_FLOOR(0.12s)，放宽一律忽略；默认不设时是否 SKIP 完全由实测基线耗时
+ 并发数决定，两者都写进尾行 notes / load。尾行同时写 skip / skips / skip_n 三键。
（review-7 C2 修正）回归 的判定不是「skip_n>0 → SKIP」：case 级 SKIP 只进 note，不吞同档 PASS；
只有「整档一个 case 都没跑」（pass_n=0 且有 skips）才判 SKIP。`--selftest-skip` 与全跑都拿
伪造尾行喂真 回归.run_one()，把这条新语义的两边（1 SKIP+N PASS → PASS、全 SKIP → SKIP）各锁一遍。

用法：
    python 测试_OCR定位.py                # 全跑（有 EDA 窗口时复用但不发键鼠，见下）
    python 测试_OCR定位.py --no-perf      # 跳过 20 次采样（快速回归）
    python 测试_OCR定位.py --keep-eda     # 跑完不关掉本档自己拉起的 EDA
    python 测试_OCR定位.py --own-only     # 已经有 EDA 在跑也**另拉一个**实例当靶（要全跑就用它）
    python 测试_OCR定位.py --selftest-skip  # 只跑 SKIP 闸 + 尾行契约，不拉 EDA（便宜自检）
    python 测试_OCR定位.py --selftest-own   # 归属闸自证：窗口表/子进程全用桩，不启 EDA、不发键鼠
退出码：全过 0，有失败 1。
环境纪律：只读系统状态；不抢前台。**键鼠只打自己拉起的那个窗口**（债
tst-ocr-drives-live-eda-window，2026-12-13 修）：已经有 EDA 在跑又没加 --own-only 时，
本档不把它当靶——要真发键鼠的那一段（放置→器件 / 双击文档节点 / ESC）整段记 unverified、
注入 0 次；所有 click/dbl/key 发出去之前都断言目标 hwnd 的 pid ∈ own_pids，不在就一个键都不发。
EDA 只在没在跑（或 --own-only）时自己拉起，并在 finally 里**轮询**确认关干净——只关 own_pids。
"""
import hashlib
import atexit
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
SPINE = os.path.join(HERE, "脊髓统.py")
TRACE = os.path.join(HERE, "轨迹.py")

# 2026-12-14（债 tst-ocr-anchored-on-third-party-text）：下面三个锚点原来是写死的本机路径/中文文案，
# 第三方换个安装位置、改一句界面文案、或清掉示范工程，这一档就假红，别的机器也跑不了。
# 现在一律「环境变量优先、默认值只是本机现状」：
#   SPINE_OCR_EDA_EXE        EDA 可执行文件
#   SPINE_OCR_EDA_EXAMPLE    自带示例工程（复制到临时目录再打开，不碰她的工程目录）
#   SPINE_OCR_EDA_WIN        窗口标题关键字
#   SPINE_OCR_POSITIVE_EXPECT 判据 1 的正例文案（屏上实际存在的那段字）
# 取不到 / 文案不匹配时，这一档降级成 SKIP（unverified），不再直接判红——见 _positive_skip()。
EDA_EXE = os.environ.get("SPINE_OCR_EDA_EXE") or r"E:\PCB\lceda-pro\lceda-pro.exe"
EDA_WIN = os.environ.get("SPINE_OCR_EDA_WIN") or "嘉立创EDA"
EDA_EXE_DIR = os.path.dirname(EDA_EXE)
# review-5 C1：EDA 自带的小示例工程（3.3MB）。本档自己拉起 EDA 时**复制到临时目录**再打开，
# 用它在测试进程里造出「放置」菜单 / 器件库搜索框（那里才有「搜索」两个字），
# 一根字节都不碰她的工程目录；复制失败就不带参数拉起，路线退化成 no_document（条件性 SKIP）。
EDA_EXAMPLE = (os.environ.get("SPINE_OCR_EDA_EXAMPLE") or
                r"C:\Users\28579\Documents\LCEDA-Pro\example-projects\示例工程_FPC补强设计.eprj2")

PASS = 0
FAIL = 0
CASES = []
CHECKS = 0
NOTES = []
ENGINE = [None]

# 2026-12-12（review-1 m5）：p95 判据提到常量，理由写一处，不在断言里散落魔数。
# 判据本身不动（spec 第 3 条 = 3s），只是采样本数也定下来，方便报告里对齐。
PERF_N = 20
P95_LIMIT = 3.0

# 判据 1 的正例口径（review-3 M4）：屏上**实际存在**的那段字；「搜索」只作搜索框可见时的样例。
# 2026-12-14：文案可被 SPINE_OCR_POSITIVE_EXPECT 覆盖；第三方改了这句也不该判红（降级 SKIP）。
POSITIVE_EXPECT = os.environ.get("SPINE_OCR_POSITIVE_EXPECT") or "快速开始"
SEARCH_SAMPLE = "搜索"

# 性能档的负载判据（review-3 M5）：空载基线超限就当「机器在忙」→ SKIP，不打 PASS/FAIL。
# 2026-12-12 03:34 实测空载 `python -c pass` 五次中位 0.023s（min 0.021 / max 0.026），阈值留 10 倍余量。
# 2026-12-12（review-4 C1 追加裁定）：SKIP **不许由环境变量单独触发**。SPINE_PERF_LOAD_LIMIT
# 只许**收紧**（把阈值调小），且最多收到硬底线 0.12s；想放宽一律忽略。默认（不设 env）时
# 是否 SKIP 完全由实测基线 + 并发数决定，读数与并发数都写进尾行 notes / load。
LOAD_BASELINE_LIMIT = 0.25
LOAD_HARD_FLOOR = 0.12
# 正例探测的重试窗口（review-4 m1）：EDA 刚拉起时起始页还没画到「快速开始」那一块，
# 探一次就判「没有」会把渲染竞态记成产品缺陷。等窗口稳定：最多 20s，每 0.8s 重探一轮。
POS_WAIT_SECS = 20.0
POS_RETRY_SECS = 0.8

# 判据 3 的测量条件（review-7 C5，指挥者裁定，不是调阈值也不是「条件性 SKIP」）：
# 判的是「**一次** find --by ocr 调用」，不是「把 EDA 冷启动也摊进 p95」。所以采样前先等窗口稳定，
# 稳定判据必须可核对：**连续两轮整窗 OCR 行数相同**，**且**两次探针耗时差 < SETTLE_DT_TOL(0.3s)。
# 等待时间单列成尾行 settle_ms，不进 p95 采样。P95_LIMIT=3.0 / PERF_N=20 一个字不动。
SETTLE_TIMEOUT_MS = 120000
SETTLE_GAP_MS = 700
SETTLE_DT_TOL = 0.3

# 收尾关 EDA 的轮询（review-7 C4）：以前 taskkill → sleep(2) → 断言一次 → **无条件**打印
# 「EDA 关干净」（断言红了也照打）。改成每 200ms 查一次（tasklist + 窗口列表），
# 进程与窗口都为 0 才算干净；上限 10s，超时判 FAIL 并把残留 pid 列表写进尾行 eda_left。
EDA_POLL_MS = 200
EDA_CLOSE_TIMEOUT_MS = 10000

# 轨迹隔离（review-3 M6）：本档的缓存读写全部落在这个临时目录，子进程靠环境变量继承。
# review-7 M6：以前每跑一次漏 8 个 %TEMP%\spine_trace_ocr_* —— 只在 finally 里删「自己记的
# 那一个」，别的 mkdtemp（证据目录 / 示例工程副本 / 伪造尾行）以及「跑到一半退出」的全留在盘上。
# 现在所有临时目录都过 `_mkdtemp()` 登记，收尾统一删，另挂 atexit（异常/早退也能清）。
_TMP_DIRS = []


def _mkdtemp(prefix):
    d = tempfile.mkdtemp(prefix=prefix)
    _TMP_DIRS.append(d)
    return d


def _clean_tmp_dirs():
    """删本档登记过的所有临时目录；返回 (删掉的个数, 仍存在的清单)。"""
    gone = 0
    left = []
    for d in list(_TMP_DIRS):
        try:
            shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass
        if os.path.exists(d):
            left.append(d)
        else:
            gone += 1
    del _TMP_DIRS[:]
    return gone, left


atexit.register(_clean_tmp_dirs)
TMP_TRACE = _mkdtemp("spine_trace_ocr_")
os.environ["SPINE_TRACE_STORE"] = TMP_TRACE
REAL_TRACE_CACHE = os.path.join(HERE, "轨迹", "元素缓存.json")

# 2026-12-12（review-5 C1）：要让「搜索」在屏上出现，本档必须真的点两下（放置 → 器件）再 ESC。
# 脊髓统 的归属锁按 owner 记，而**归属锁服务只认显式 `--owner`**（env SPINE_OWNER 只喂 CLI 的
# 审计默认值，服务侧照样把你记成「调用方-<客户端端口>」）。实测：不显式传时，第一次 click 拿到锁后
# 紧接着的 key/click 全被拒 owner_busy(rc=7)，对话框就关不掉、还挡着后面所有 case。
# 所以本档所有子进程统一 `--owner spine_test_ocr`（同 owner 再取锁是 renew，不冲突），
# 收尾再自己 release，别人（她）要用时不用等 120s ttl。只影响本进程拉起的子进程。
TEST_OWNER = "spine_test_ocr"
os.environ.setdefault("SPINE_OWNER", TEST_OWNER)

SKIPS = []
LOAD = {}
SETTLE = [None]   # 判据 3 的「窗口稳定」读数（review-7 C5）：settle_ms 单列，不进 p95 采样
EDA_LEFT = [None]  # 收尾「关 EDA」的真读数（review-7 C4）：轮询后的残留 pid/窗口，进尾行 eda_left
OWN_PIDS = [None]  # 本档拉起的 EDA pid 集合（review-7 M3）：收尾只清这些，不误杀她的实例
TMP_CLEAN = [None]  # 临时目录清账（review-7 M6）：{deleted, left}，进尾行 temp_clean
EX_COPY = [None]    # 拉起时用的示例工程副本路径（review-7 M4）：SKIP 文案里要写出这个路径
REAL_SHA = [None, None]     # [跑前, 跑后]：真实 元素缓存.json 的 sha，证明本档没碰它


def ok(cond, why):
    global PASS, FAIL, CHECKS
    CHECKS += 1
    if cond:
        PASS += 1
        return True
    FAIL += 1
    print("    FAIL: %s" % why)
    return False


def case(name):
    CASES.append(name)
    print("[case] %s" % name)


def note(msg):
    NOTES.append(msg)
    print("    note: %s" % msg)


def child_env(**extra):
    """子进程环境：必须清掉 ELECTRON_RUN_AS_NODE，否则 Electron 程序（EDA）会当 node 直接退出。"""
    env = dict(os.environ)
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.pop("ELECTRON_NO_ATTACH_CONSOLE", None)
    for k, v in extra.items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = str(v)
    return env


def run(args, env_extra=None, timeout=120):
    t0 = time.time()
    p = subprocess.run([PY] + args, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout,
                       env=child_env(**(env_extra or {})))
    dt = time.time() - t0
    return p.returncode, (p.stdout or ""), (p.stderr or ""), dt


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def last_json(txt):
    """最后一块 JSON 回执 → dict；抓不到 None。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    """
    r = _解析回执(txt, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else None


MUTATING = ("click", "key", "type", "scroll", "drag", "hover", "act")
LEASE = [None]     # 本档显式申请的归属锁 id：动作类调用一律带上，免得被自己上一次调用锁住


# ═══════════ 归属闸（2026-12-13，债 tst-ocr-drives-live-eda-window）═══════════
# 债的形状：本档以前「已经有 EDA 窗口就直接复用」，然后往那扇窗真发键鼠（Shift+F 开器件库、
# 双击工程树文档节点、点搜索框、ESC 收尾）—— 改的是她**正在编辑的现场**。
# 三道锁（缺一条这债就复发）：
#   ① 起跑判据 `eda_target_plan()`：已有实例且没加 --own-only → EDA_MODE="external"，
#      发键鼠那一段直接 unverified，一个键都不发；
#   ② 动作层 `assert_own_window()`：目标 hwnd 的进程 pid 必须在 own_pids 里，否则拒发；
#   ③ 动作只认 `OWN_HWND` 这一个窗口号（pick_window 支持「全数字 = hwnd 精确匹配」），
#      不认标题 —— 两扇同名窗并排时，标题选窗会飘到她的那扇上去。
SEND_VERBS = MUTATING + ("dbl",)   # 真会动她键鼠的动词。dbl 单列：它不吃 --lease-id，不进 MUTATING
PINNED_VERBS = SEND_VERBS + ("lease",)   # 动作 + 归属锁，一律钉到本档 hwnd（标题不参与）
OWN_HWND = [None]      # 本档自己的 EDA 顶层窗口 hwnd（钉一次；钉不到就是 None）
EDA_MODE = [None]      # "own" = 本档自己拉起；"external" = 复用别人的窗口（不许发键鼠）
UNVERIFIED = []        # 未验证条目（不是 PASS，也不是「可以当通过读」的 SKIP）
INJECT_SENT = [0]      # 真发出去的键鼠条数 —— external 场景尾行必须是 0
INJECT_BLOCKED = [0]   # 被归属闸拦下的条数（自证用）


def enum_windows_local():
    """进程内列顶层窗口（hwnd/title/cls/pid/rect）。

    单拎成一个函数是为了自证能 monkeypatch：桩里预置「非自己拉起的 EDA 窗口」，
    整条判据不碰真机也能跑一遍。
    """
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 目标 as _TG
    return list(_TG.enum_windows() or [])


def own_pids():
    return set(p for p in (OWN_PIDS[0] or []) if isinstance(p, int))


def own_eda_windows(part=EDA_WIN):
    """标题含 part、且 pid ∈ own_pids 的窗口。**不靠标题 z 序猜归属**：她的实例摆在最前也不行。"""
    _own = own_pids()
    return [w for w in enum_windows_local()
            if part in (w.get("title") or "") and int(w.get("pid") or 0) in _own]


_TRANSIENT_WORDS = ("启动", "加载", "正在", "Splash", "splash", "更新", "升级", "提示", "警告")


def _looks_transient(w):
    """启动画面 / 加载提示 / 弹窗类窗口：标题里带这些词就不是「要断言的那扇主窗」。"""
    t = str(w.get("title") or "")
    return any(x in t for x in _TRANSIENT_WORDS)


def _win_area(w):
    """窗口面积（rect 是 [l, t, r, b]；形状不对就当 0，不抛）。"""
    r = w.get("rect") or []
    try:
        return abs(int(r[2]) - int(r[0])) * abs(int(r[3]) - int(r[1]))
    except Exception:
        return 0


def _cand_rank(w):
    """候选排序键：面积降序（主窗最大）、标题长度升序、hwnd 稳定。"""
    return (-_win_area(w), len(str(w.get("title") or "")), int(w.get("hwnd") or 0))


def adopt_own_window(part=EDA_WIN):
    """把「本档自己拉起的 EDA 窗口」钉成 OWN_HWND，回 (hwnd, 说明)。"""
    OWN_HWND[0] = None
    _own = own_pids()
    if not _own:
        return None, "own_pids 为空（本档没拉起过实例）"
    _cands = own_eda_windows(part)
    if not _cands:
        return None, "own_pids=%r 里没有标题含 %r 的窗口" % (sorted(_own), part)
    # 2026-12-14（债 tst-eda-adopt-window-by-pid）：原来只按「标题最短」挑，多顶层窗（主窗+对话框+
    # 启动画面）时会绑到对话框上——绑错仍在自己进程里、归属闸挡得住，但断言打空窗、绿红都不作数。
    # 改成先剔掉启动/加载类窗口，再按面积降序（主窗比对话框大），面积相同才回退标题长度。
    _main = [w for w in _cands if not _looks_transient(w)]
    if not _main:
        _main = list(_cands)
    _main.sort(key=_cand_rank)
    _w = _main[0]
    _h = int(_w.get("hwnd") or 0)
    if not _h:
        return None, "拿到的窗口没有 hwnd：%r" % (_w,)
    OWN_HWND[0] = _h
    return _h, "hwnd=%s pid=%s title=%r（pid ∈ own_pids=%r；候选 %d 个，选定 %r）" % (
        _h, _w.get("pid"), _w.get("title"), sorted(_own), len(_cands),
        str(_w.get("title") or ""))


def assert_own_window(verb):
    """发键鼠之前的归属断言：目标 hwnd 必须在 own_pids 里。回 (ok, 诊断)。

    不在 → **一个键都不发**，调用方按 unverified 收（不许改成「跳过＝通过」）。
    """
    _h = OWN_HWND[0]
    _own = own_pids()
    _diag = {"verb": verb, "own_hwnd": _h, "own_pids": sorted(_own)}
    if not _own:
        return False, dict(_diag, why="own_pids 为空 → 目标不是本档拉起的实例（复用非自建窗口）")
    if not _h:
        return False, dict(_diag, why="OWN_HWND 没钉上 → 不往任何窗口发键鼠")
    _w = None
    for _c in enum_windows_local():
        if int(_c.get("hwnd") or 0) == int(_h):
            _w = _c
            break
    if _w is None:
        return False, dict(_diag, why="hwnd=%s 已经不在窗口列表里（窗口关了/换了）" % (_h,))
    _pid = int(_w.get("pid") or 0)
    _diag.update({"target_pid": _pid, "target_title": _w.get("title")})
    if _pid not in _own:
        return False, dict(_diag, why="hwnd=%s 的 pid=%s 不在 own_pids=%r 里（这是别人的窗口）"
                           % (_h, _pid, sorted(_own)))
    return True, _diag


def _retarget_window(args, hwnd):
    """把参数里的 --window 换成 hwnd，回 (新参数, 有没有找到 --window)。

    找到就换、找不到不补 —— 没指定窗口的动作用 SEND 动词发出去等于打到前台，闸要拒。
    """
    out, i, found = [], 0, False
    while i < len(args):
        if args[i] == "--window" and i + 1 < len(args):
            out += ["--window", str(hwnd)]
            found = True
            i += 2
            continue
        out.append(args[i])
        i += 1
    return out, found


def spine(verb_args, env_extra=None, timeout=120):
    """跑一条 脊髓统 动词，回 (rc, 回执 dict, 耗时)。

    2026-12-12 实测（review-5 C1 的过程副产品）：归属锁只认**显式 lease**——自动 claim 记的是
    「调用方-<客户端端口>」，所以「先 find 再 click」的第二步会被上一步的端口锁住（rc=7
    owner_busy），ESC 因此发不出去、器件库对话框关不掉。这里：所有调用带同一 `--owner`，
    动作类调用带本档 acquire 到的 `--lease-id`。

    2026-12-13（债 tst-ocr-drives-live-eda-window）：**所有键鼠都从这一层出去，所以归属闸装在这里**。
    动作类（click/dbl/key/type/scroll/drag/hover/act）先过 `assert_own_window()`：目标不是本档
    own_pids 的窗口就返回 rc=2 / reason=not_own_window，一个键都不发；过了闸就一定带
    `--window <OWN_HWND>`（hwnd 精确匹配），不让标题在最后一刻把动作飘到她的窗口上。
    """
    args = list(verb_args) + ["--owner", TEST_OWNER]
    _v = str(verb_args[0]) if verb_args else ""
    if LEASE[0] and _v in MUTATING and "--lease-id" not in args:
        args += ["--lease-id", LEASE[0]]
    if _v in PINNED_VERBS:
        if _v in SEND_VERBS:
            _okw, _wdiag = assert_own_window(_v)
            if not _okw:
                INJECT_BLOCKED[0] += 1
                print("    BLOCKED[%s]: %s —— 一个键都不发" % (_v, _wdiag.get("why")))
                return 2, dict(_wdiag, ok=False, reason="not_own_window"), 0.0
            args, _have_win = _retarget_window(args, OWN_HWND[0])
            if not _have_win:
                INJECT_BLOCKED[0] += 1
                print("    BLOCKED[%s]: 参数里没有 --window —— 不许往前台/无主窗口发键鼠" % (_v,))
                return 2, {"ok": False, "reason": "not_own_window", "verb": _v,
                           "why": "动作没指定窗口（会打到前台）",
                           "own_pids": sorted(own_pids())}, 0.0
            INJECT_SENT[0] += 1
        elif OWN_HWND[0]:
            args, _have_win = _retarget_window(args, OWN_HWND[0])
    args.append("--json")
    rc, out, err, dt = run([SPINE] + args, env_extra=env_extra, timeout=timeout)
    rec = last_json(out) or last_json(err) or {}
    return rc, rec, dt


def acquire_lease(window):
    """显式拿归属锁（拿不到不硬抢：返回 None，后续动作按普通调用走）。"""
    rc, rec, _ = spine(["lease", "--window", window, "--op", "acquire"])
    if rec.get("ok") and rec.get("lease_id"):
        LEASE[0] = rec["lease_id"]
        return rec["lease_id"], rec
    return None, rec


def release_lease(window):
    """把本档的锁还回去（没拿到过就什么都不做）。"""
    if not LEASE[0]:
        return {"ok": True, "released": False, "why": "本档没拿过锁"}
    try:
        rc, rec, _ = spine(["lease", "--window", window, "--op", "release"])
        return rec
    finally:
        LEASE[0] = None


def find_ocr(text, window, env_extra=None, extra=None, timeout=120):
    args = ["find", "--by", "ocr", "--text", text, "--window", window] + list(extra or [])
    return spine(args, env_extra=env_extra, timeout=timeout)


def find_name(text, window, extra=None):
    args = ["find", "--by", "ocr", "--name", text, "--window", window] + list(extra or [])
    return spine(args)


def clear_trace():
    """清轨迹缓存，保证下一次 find 走真 OCR（不是缓存假绿）。

    2026-12-12（review-1 m5）：改成**同进程**调 轨迹.clear()。原来每次起一个 python 进程
    只为了清一个 json，多 0.3–0.5s；性能档每个采样点都清一次，这 0.3–0.5s 直接进采样耗时，
    把 p95 的方差抬起来（实测 max 2.98s 贴着 3s 线）。清缓存这一步本来就不需要新进程。
    2026-12-12（review-2 m1）：同一台机上冷/暖样本实测跨度很大——warmup 1.53s / 2.00s / 2.87s，
    cold 首样本 1.54s / 1.72s / 2.92s，端到端 p95 1.54s / 1.84s / 4.19s（第三次撞上 CPU 负载 71%）。
    所以「单次最好读数」不能当结论：报告要给区间 + 采样当时的并发进程数 + 空载基线。
    清不干净/写不进盘时抛出来——静默失败的 clear 会让 perf 量到缓存假绿。
    """
    try:
        import 轨迹 as _TR
        _ok = _TR.clear()
        if _ok is not True:
            # 同进程这条路也不许静默：clear 没成功就等于下一次 find 可能走缓存（假绿）。
            raise RuntimeError("轨迹.clear() 返回 %r（不是 True），按清缓存失败处理" % (_ok,))
        return 0, {"ok": True, "cleared": True, "via": "inproc", "path": _TR.CACHE}
    except Exception as _e:
        rc, out, _err, _dt = run([TRACE, "clear"], timeout=60)
        rec = last_json(out) or {}
        if rc != 0 or not rec.get("ok"):
            raise RuntimeError("轨迹缓存清不掉（inproc=%s: %s；cli rc=%r out=%r）"
                               % (type(_e).__name__, _e, rc, (out or "")[:200]))
        rec["via"] = "cli"
        return rc, rec


def trace_cache_path():
    try:
        import 轨迹 as _TR
        return _TR.CACHE
    except Exception:
        return os.path.join(HERE, "轨迹", "元素缓存.json")


def fingerprint(path=None):
    """只读指纹：(sha256 前 12 位, items 数)；文件不在就 (None, -1)。用来证明「没动过」。"""
    p = path or REAL_TRACE_CACHE
    if not os.path.exists(p):
        return None, -1
    with open(p, "rb") as f:
        raw = f.read()
    try:
        n = len((json.loads(raw.decode("utf-8")) or {}).get("items") or {})
    except Exception:
        n = -1
    return hashlib.sha256(raw).hexdigest()[:12], n


def cache_isolation():
    """(行不行, 说明)：确认本档的缓存路径真在临时目录里、没指到她那份上（review-3 M6）。"""
    p = trace_cache_path()
    ap = os.path.abspath(p)
    if ap == os.path.abspath(REAL_TRACE_CACHE):
        return False, "缓存路径指到真实文件上了：%s" % p
    if not ap.startswith(os.path.abspath(TMP_TRACE)):
        return False, "缓存路径不在临时目录 %s 里：%s" % (TMP_TRACE, p)
    return True, "缓存路径 %s（临时目录）" % p


def skip(msg):
    """记一条 SKIP：既不是 PASS 也不是 FAIL，但要进 note 与尾部 JSON（review-3 M5）。"""
    SKIPS.append(msg)
    print("    SKIP: %s" % msg)


def unverified(msg):
    """记一条 unverified：**不是**通过，也**不是**「可以当通过读」的 SKIP。

    2026-12-13（债 tst-ocr-drives-live-eda-window）：目标窗口不是本档拉起的时候，发键鼠那一段
    不许硬跑、不许静默、也不许记成 PASS。这条单列进尾行 `unverified`/`unverified_n`，
    同时以「unverified：」前缀进 SKIPS —— 回归 的 note 里能看见跳过意图，但没人能把
    「没验证过」读成「已验证」。
    """
    m = "unverified：%s" % msg
    if m in SKIPS:
        return
    UNVERIFIED.append(msg)
    SKIPS.append(m)
    print("    UNVERIFIED: %s" % msg)


def _note_blocked(rec, what):
    """归属闸拦下了就如实记一条 unverified（不许被读成「动作失败」当 FAIL 记）。"""
    if isinstance(rec, dict) and rec.get("reason") == "not_own_window":
        unverified("%s 被归属闸拦下：%s（复用非自建窗口，注入 0 次，本段跳过）"
                   % (what, rec.get("why")))


def is_ocr_tier(v):
    """OCR 层的语义判断（不锁死 L3o 字面）：L3 族或带 ocr 字样都算 OCR 层。"""
    s = str(v or "").lower()
    return s.startswith("l3") or "ocr" in s


def perf_limit():
    """(阈值, 来源说明)。SPINE_PERF_LOAD_LIMIT **只能收紧，不能放宽**（review-4 C1 追加裁定）。

    默认 LOAD_BASELINE_LIMIT；env 给得更小 → 收到 [LOAD_HARD_FLOOR, 默认) 区间里；env 给得
    更大或不是数字 → 忽略、按默认。这样环境变量单独设也造不出 SKIP：实测基线 0.023–0.037s
    远低于硬底线 0.12s，任何「收紧」都还得靠机器真忙才成立。
    """
    raw = os.environ.get("SPINE_PERF_LOAD_LIMIT")
    if not raw:
        return LOAD_BASELINE_LIMIT, "默认（未设 SPINE_PERF_LOAD_LIMIT）"
    try:
        v = float(raw)
    except Exception:
        return LOAD_BASELINE_LIMIT, "env=%r 不是数字，按默认" % (raw,)
    if v >= LOAD_BASELINE_LIMIT:
        return LOAD_BASELINE_LIMIT, "env=%s 想放宽，忽略（只许收紧），按默认 %.2f" % (raw, LOAD_BASELINE_LIMIT)
    tight = max(v, LOAD_HARD_FLOOR)
    return tight, "env=%s 收紧到 %.2f（硬底线 %.2f）" % (raw, tight, LOAD_HARD_FLOOR)


def perf_verdict(load):
    """(是否 SKIP, 理由)。只看实测：基线耗时 + 并发数；阈值只由 perf_limit() 给。"""
    base = float(load.get("baseline") or 0.0)
    lim = float(load.get("limit") or LOAD_BASELINE_LIMIT)
    n = "python=%s pythonw=%s" % (load.get("python"), load.get("pythonw"))
    if base > lim:
        return True, "空载基线 %.3fs > %.2fs（%s）" % (base, lim, n)
    return False, "空载基线 %.3fs ≤ %.2fs（%s）" % (base, lim, n)


def probe_load():
    """量空载基线 + 并发进程，返回 dict（读数要带测量条件，review-3 M5）。

    阈值走 perf_limit()：env 只许收紧，不许放宽（review-4 C1）。
    """
    limit, limit_src = perf_limit()
    base = []
    for _i in range(3):
        t0 = time.perf_counter()
        try:
            subprocess.run([PY, "-c", "pass"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
        except Exception:
            pass
        base.append(time.perf_counter() - t0)
    base.sort()
    nproc = {}
    for _img in ("python.exe", "pythonw.exe"):
        try:
            o = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % _img],
                               capture_output=True, text=True, timeout=20).stdout
            nproc[_img] = max(0, len([l for l in o.splitlines() if _img.lower() in l.lower()]))
        except Exception:
            nproc[_img] = -1
    return {"baseline": round(base[1], 3), "baseline_min": round(base[0], 3),
            "baseline_max": round(base[-1], 3), "python": nproc.get("python.exe"),
            "pythonw": nproc.get("pythonw.exe"), "limit": limit, "limit_src": limit_src}


def windows():
    rc, rec, _dt = spine(["list-windows"])
    return rec.get("windows") or []


def has_window(part):
    return any(part in (w.get("title") or "") for w in windows())


def wait_window(part, secs=45):
    t0 = time.time()
    while time.time() - t0 < secs:
        if has_window(part):
            return True
        time.sleep(2)
    return False


def box_ok(rec):
    """center 落在 box 里，且 box 是非退化矩形。"""
    box = rec.get("box")
    at = rec.get("at") or rec.get("center")
    if not (isinstance(box, (list, tuple)) and len(box) >= 4 and isinstance(at, (list, tuple)) and len(at) >= 2):
        return False, "box/center 形状不对：box=%r at=%r" % (box, at)
    x, y, w, h = [float(v) for v in box[:4]]
    cx, cy = float(at[0]), float(at[1])
    if w <= 1 or h <= 1:
        return False, "box 退化：%r" % (box,)
    good = (x - 1 <= cx <= x + w + 1) and (y - 1 <= cy <= y + h + 1)
    return good, "center=%r box=%r" % (at, box)


def window_ocr_snapshot(window):
    """整窗 OCR 快照：返回 (行数, 前 12 条 text(score), 说明)。探不到时留证据用。

    review-4 m1：正例探不到时不许静默算绿/算红，必须把整窗读到的东西打出来，人能复核是
    「窗口还没渲染完」还是「字根本不在」。
    """
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 目标 as _TG
        import 识屏 as _SP
        win, err = _TG.pick_window(window)
        if not win:
            return 0, [], "取窗口失败：%s" % (err,)
        l, t, w, h = [int(v) for v in win["rect"]]
        items, meta = _SP.ocr_box([l, t, l + w, t + h], min_score=0.0, hwnd=win.get("hwnd"))
        if not items:
            return 0, [], "整窗 OCR 读到 0 行（meta=%s）" % (str(meta)[:200],)
        items = sorted(items, key=lambda it: -float(it.get("score") or 0))
        top = ["%s(%.2f)" % (str(it.get("text") or "").strip()[:12], float(it.get("score") or 0))
               for it in items[:12]]
        return len(items), top, "整窗 %d 行" % len(items)
    except Exception as e:
        return 0, [], "整窗快照失败：%s: %s" % (type(e).__name__, e)


def pick_positive(window, candidates, wait_secs=None):
    """等窗口稳定后探正例：默认最多 POS_WAIT_SECS 秒，每 POS_RETRY_SECS 秒重探一轮。

    返回 (text, rec, rc, diag)；diag = {"rounds","waited","hit","snapshot_rows",
    "snapshot_top","snapshot_note"}。review-4 m1：EDA 刚拉起时起始页还没画完，「快速开始」
    探不到 —— 探一次就判「不存在」= 把渲染竞态记成产品缺陷。所以重探到命中或超时；超时把
    整窗 OCR 行数与候选打出来，不静默算绿也不静默算红。
    """
    t0 = time.time()
    _wait = POS_WAIT_SECS if wait_secs is None else float(wait_secs)
    rounds = 0
    last_rec, last_rc = {}, None
    while True:
        rounds += 1
        clear_trace()      # 每轮清缓存：否则上一轮的未命中/命中会被轨迹缓存带进这一轮
        for t in candidates:
            rc, rec, _dt = find_ocr(t, window)
            last_rc, last_rec = rc, rec
            if rec.get("ok"):
                return t, rec, rc, {"rounds": rounds, "waited": round(time.time() - t0, 1),
                                    "hit": t, "snapshot_rows": None,
                                    "snapshot_top": [], "snapshot_note": ""}
        if time.time() - t0 >= _wait:
            break
        time.sleep(min(POS_RETRY_SECS, max(0.1, _wait)))
    rows, top, why = window_ocr_snapshot(window)
    return None, last_rec, last_rc, {"rounds": rounds, "waited": round(time.time() - t0, 1),
                                     "hit": None, "snapshot_rows": rows,
                                     "snapshot_top": top, "snapshot_note": why}


SEARCH_ROUTE = [None]   # 「搜索」这次是怎么到屏上的：onscreen / plus_menu / no_document / dialog_but_no_text
EVID_DIR = [None]       # 探不到字时整窗 OCR 行清单落盘的临时目录（跑完删）
_LAST_LEASE_RELEASE = [None]   # 上一次 release 的回执（写进 note，证明锁还回去了）


def click_at(window, at):
    """按坐标点一下。坐标必须是同一套 OCR 回执里的 at（不手搓坐标猜位置）。

    2026-12-13：`window` 只是「哪扇窗」的说明；真正发出去时脊髓统那一层已经被
    `assert_own_window()` 换成 OWN_HWND（hwnd 精确匹配）——不是本档窗口就一个键都不发。
    """
    try:
        x, y = int(float(at[0])), int(float(at[1]))
    except Exception:
        return 2, {"ok": False, "why": "at 不是坐标：%r" % (at,)}, 0.0
    rc, rec, dt = spine(["click", "--x", str(x), "--y", str(y), "--window", window])
    _note_blocked(rec, "click(%d,%d)" % (x, y))
    return rc, rec, dt


def _ocr_lines(window):
    """整窗 OCR 全行（text/box/score），给「不可得」留可复核证据用。取不到就返回空 + 原因。"""
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 目标 as _TG
        import 识屏 as _SP
        win, err = _TG.pick_window(window)
        if not win:
            return [], "取窗口失败：%s" % (err,)
        l, t, w, h = [int(v) for v in win["rect"]]
        items, meta = _SP.ocr_box([l, t, l + w, t + h], min_score=0.0, hwnd=win.get("hwnd"))
        return list(items or []), "n=%d meta=%s" % (len(items or []), str(meta)[:120])
    except Exception as e:
        return [], "失败：%s: %s" % (type(e).__name__, e)


def dump_evidence(window, tag):
    """把整窗 OCR 行清单写进临时目录，返回 (路径, 行数)。用于「搜索」不可得时留证据。"""
    try:
        if EVID_DIR[0] is None:
            EVID_DIR[0] = _mkdtemp("spine_ocr_ev_")
        items, why = _ocr_lines(window)
        path = os.path.join(EVID_DIR[0], "ocr_%s.txt" % tag)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# window=%r 整窗 %d 行（%s）\n" % (window, len(items), why))
            for it in items:
                f.write("%s\t%s\tscore=%.3f\n"
                        % (str(it.get("text") or "").strip(), it.get("box"), float(it.get("score") or 0)))
        return path, len(items)
    except Exception as e:
        return None, 0


ARTIFACT_DIR = [None]   # 命中回执本体的落盘目录（review-6 m3：不能只留一句 note）


def _artifact_dir():
    """回执落盘目录：$SPINE_OCR_ARTIFACT_DIR 优先（指到节点 temp/），否则工作区 .tmp/ocr_回执。"""
    if ARTIFACT_DIR[0] is None:
        _d = os.environ.get("SPINE_OCR_ARTIFACT_DIR")
        if not _d:
            _root = os.path.dirname(os.path.dirname(HERE))    # 工具\界面反射 → 工作区根
            _d = os.path.join(_root, ".tmp", "ocr_回执")
        ARTIFACT_DIR[0] = _d
    try:
        os.makedirs(ARTIFACT_DIR[0], exist_ok=True)
    except Exception:
        pass
    return ARTIFACT_DIR[0]


def dump_receipt(window, tag, rec, diag=None):
    """把一次真机命中的**回执本体**落盘，返回路径（写不进去回 None）。

    review-6 m3：以前命中只往 note 抄一句「「搜索」可见并命中」，复审的判据里要 at/box/score/
    text/layer 五项能复核，跑完就查不到。字段全部**直取回执**、不重算，另附这次「字是怎么到
    屏上的」（diag：route/waited/closed）。
    review-7 M1：白名单只有 8 键，漏了 `n_hits`/`n_hits_known`/`low_confidence`/`why` ——
    内存回执里有、落盘就没有，复审拿 json 复核「低分命中」时读不到。现在四键**必写**：
    缺就写 `null`（`n_hits_known` 写布尔的 `false`），不省略键。
    """
    try:
        _p = os.path.join(_artifact_dir(),
                          "ocr_receipt_%s_%s.json" % (tag, time.strftime("%H%M%S")))
        _rec = rec if isinstance(rec, dict) else {}
        _blob = {"window": window, "tag": tag, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "at": _rec.get("at"), "box": _rec.get("box"), "score": _rec.get("score"),
                 "text": _rec.get("text"), "layer": _rec.get("layer"),
                 "source": _rec.get("source"),
                 # review-7 M1 四键：直取回执，取不到写 null / false
                 "n_hits": _rec.get("n_hits"),
                 "n_hits_known": bool(_rec.get("n_hits_known")),
                 "low_confidence": _rec.get("low_confidence"),
                 "why": _rec.get("why"),
                 "reason": _rec.get("reason"), "diag": diag}
        with open(_p, "w", encoding="utf-8") as f:
            json.dump(_blob, f, ensure_ascii=False, indent=2)
        return _p
    except Exception:
        return None


def _say_moving_mouse(stage):
    """动键鼠前先留一句话（review-6 m4：日志里这行必须出现在第一下 click 之前）。"""
    note("我要动键鼠了：%s（她一动键鼠就让位；被让位闸拒时回执里看 owner_busy/foreground）" % stage)


def ensure_search_visible(window):
    """让「搜索」两个字出现在屏上，返回 (命中回执, diag)。**不是**「没有就跳过」。

    2026-12-12 真机摸清（V3.2.186，证据在节点 temp/ 的 ocr_*.txt）：
      · 开始页没有搜索框；左侧库面板那个放大镜框占位是「过滤」；视图菜单只有 全屏/底部面板/窗口排列；
      · 打开文档后菜单栏才有「放置(P)」→ `放置 → 器件`（等价 Shift+F）打开的器件库里，搜索框
        占位文字是「搜索，至少2个字符」，屏上真能读到「搜索」。

    所以顺序：屏上已有 → 用；没有 → 先把文档打开（review-7 C3：双击工程树里的图页节点，
    **不新建、不开她的工程**）→ 再走 `放置(P) → 器件`→ 器件库里搜索框占位文字就是
    「搜索，至少2个字符」；双击也打不开、菜单栏始终没有「放置」时，才如实回报 no_document
    （带上每一步回执与整窗行数，由调用方按明确偏离登记，不许拿 SKIP 掩盖）。
    """
    t0 = time.time()
    _lid, _lrec = acquire_lease(window)
    try:
        return _ensure_search_visible_inner(window, t0, _lid, _lrec)
    finally:
        _rel = release_lease(window)
        LEASE[0] = None
        _LAST_LEASE_RELEASE[0] = _rel


def _ensure_search_visible_inner(window, t0, _lid, _lrec):
    clear_trace()
    rc, rec, _dt = find_ocr(SEARCH_SAMPLE, window)
    if rec.get("ok"):
        SEARCH_ROUTE[0] = "onscreen"
        # 屏上本来就有：可能是上一次跑到一半留下的器件库对话框——它也挡着后面的 case，
        # 所以只要认到占位文字的独有词「至少」，同样收尾关掉（不是我们开的也一起收）。
        clear_trace()
        _rmk, _mrec, _ = find_ocr("至少", window)
        if _mrec.get("ok"):
            _cl, _cdiag = _close_library_dialog(window, rec)
        else:
            _cl, _cdiag = True, {"why": "屏上没有「至少」→ 没有器件库对话框，无需关"}
        return rec, {"route": "onscreen", "waited": round(time.time() - t0, 1),
                     "closed": _cl, "close": _cdiag}

    clear_trace()
    _rcm, _recm, _ = find_ocr("放置", window)
    _switched = None
    if not (_recm.get("ok") and _recm.get("at")):
        # 也有可能她停在「开始页」标签上（开始页不显示「放置」菜单）：先切到文档标签再试一次。
        # 切标签只动视图、不写文件；找不到文档标签就当 no_document。
        _say_moving_mouse("切到文档标签（只点标签，不改她的文件）")
        for _cand in ("Schematic", "原理图", "PCB"):
            clear_trace()
            _rcc, _recc, _ = find_ocr(_cand, window)
            if not (_recc.get("ok") and _recc.get("at")):
                continue
            click_at(window, _recc["at"])
            time.sleep(1.2)
            clear_trace()
            _rcm2, _recm2, _ = find_ocr("放置", window)
            if _recm2.get("ok") and _recm2.get("at"):
                _recm = _recm2
                _switched = _cand
                break
    _doc_diag = None
    if not (_recm.get("ok") and _recm.get("at")):
        # review-7 C3：以前这里直接判 no_document（自动化断在第一步：拉起的实例停在开始页，
        # 没有文档就没有「放置」）。现在先自己把文档打开——双击工程树里的图页节点。
        _drec, _doc_diag = _open_document_by_dbl(window)
        if _drec.get("ok") and _drec.get("at"):
            _recm = _drec
        else:
            # 双击也打不开才算「真的没有文档」：如实回报，调用方按偏离登记（不许拿 SKIP 掩盖）。
            SEARCH_ROUTE[0] = "no_document"
            return rec, {"route": "no_document", "waited": round(time.time() - t0, 1),
                         "why": "菜单栏没有「放置」，双击工程树里的图页节点也没能打开文档",
                         "menu_reason": _recm.get("reason"), "doc_open": _doc_diag}

    if _switched is None:
        _say_moving_mouse("开「放置」→「器件」对话框，读完 ESC 关掉")
    click_at(window, _recm["at"])            # 开「放置」菜单
    time.sleep(0.9)
    clear_trace()
    _rcd, _recd, _ = find_ocr("器件", window)
    _opened = False
    if _recd.get("ok") and _recd.get("at"):
        click_at(window, _recd["at"])        # 点「器件」→ 器件库对话框（搜索框就在这里）
        _opened = True
    else:
        _rck, _reck, _ = key_at(window, "+f")   # Shift+F 等价入口（2026-12-13：改走 key_at 归属闸）
        _opened = bool(_reck.get("ok"))
    _recs = {}
    try:
        # 2026-12-12 实测：同一画面整窗 PrintWindow 抓帧不稳定——5 次里只有 2 次把「搜」认对
        # （另外 3 次认成「瞍」，score 也 1.0），而搜索框局部 3/3 认对。所以这里多重试几次，
        # 不靠「一次就中」，也不靠手搓坐标。
        for _i in range(10):
            time.sleep(0.5)
            clear_trace()
            _rcs, _recs, _ = find_ocr(SEARCH_SAMPLE, window)
            if _recs.get("ok"):
                break
    finally:
        _closed, _close_diag = _close_library_dialog(window, _recs)
    diag = {"waited": round(time.time() - t0, 1), "opened": _opened,
            "closed": _closed, "close": _close_diag, "doc_open": _doc_diag}
    if _recs.get("ok"):
        SEARCH_ROUTE[0] = "plus_menu"
        diag["route"] = "plus_menu"
        return _recs, diag
    SEARCH_ROUTE[0] = "dialog_but_no_text"
    diag["route"] = "dialog_but_no_text"
    return _recs, diag


def _dbl_at(window, at):
    """双击一处坐标（坐标只能来自某条回执的 at，不手搓）。

    review-7 C3：脊髓**已有** `dbl` 动词，不用给 click 加 --count、更不碰 find 的 --by 分支。
    2026-12-12 实测：双击工程树里的 Schematic1 → 回执 control_after=TextControl:Schematic1，
    紧接着菜单栏就出现「放置」（at=[549,25]）。
    """
    try:
        x, y = int(float(at[0])), int(float(at[1]))
    except Exception:
        return 2, {"ok": False, "why": "at 不是坐标：%r" % (at,)}
    _rc, _rec, _dt = spine(["dbl", "--x", str(x), "--y", str(y), "--window", window])
    _note_blocked(_rec, "dbl(%d,%d)" % (x, y))
    return _rc, _rec


def key_at(window, keys):
    """往窗口发一组键（2026-12-13 新增：以前这里是两处裸 `spine(["key", ...])` 调用）。

    所有权归属判据在 spine() 里，这里只把「被拦下」如实记成 unverified —— 归位之后，
    本档**所有**键鼠动作（click / dbl / key）都只有这一条出口。
    """
    rc, rec, dt = spine(["key", "--window", window, "--keys", keys])
    _note_blocked(rec, "key %r" % (keys,))
    return rc, rec, dt


# 工程树里「文档节点」的字形与名字（按实测命名：示例工程里是 Schematic1 / Board1 / PCB1）
DOC_NODE_HINTS = ("Schematic", "原理图", "PCB1", "PCB", "Board1", "Board")


def _doc_node_candidates(window):
    """找工程树里文档节点的命中回执：先按字（OCR），再按元素名（UIA）。

    返回 (候选列表[(hint, 回执, 来源)], 每一条试过的证据)。OCR 对树里的字并不稳定
    （同一行实测一次认成「[ 汩 { Schematic1」、一次认成「ematl」），所以留两条路 + 外层重试。
    """
    out, tried = [], []
    for h in DOC_NODE_HINTS:
        clear_trace()
        _rc, _rec, _ = find_ocr(h, window)
        tried.append({"by": "ocr", "hint": h, "ok": bool(_rec.get("ok")),
                      "at": _rec.get("at"), "why": (_rec.get("reason") or "")[:60]})
        if _rec.get("ok") and _rec.get("at"):
            out.append((h, _rec, "ocr"))
            return out, tried
    for h in DOC_NODE_HINTS:
        _rc, _rec, _ = spine(["find", "--name", h, "--by", "uia", "--window", window])
        tried.append({"by": "uia", "hint": h, "ok": bool(_rec.get("ok")),
                      "at": _rec.get("at"), "why": (_rec.get("reason") or "")[:60]})
        if _rec.get("ok") and _rec.get("at"):
            out.append((h, _rec, "uia"))
            return out, tried
    return out, tried


def _open_document_by_dbl(window):
    """把文档打开（review-7 C3）：拉起的实例停在「开始页」时，菜单栏没有「放置」，
    以前这里直接判 no_document——自动化断在第一步。现在自己双击工程树里的图页节点，
    原理图页签成为当前页 → 菜单栏出现「放置」→ 后面 plus_menu 那条路才走得下去。

    只在本档自己拉起的实例里点（调用方保证）；她的工程不碰。
    返回 (放置回执 or {}, diag)。
    """
    diag = {"rounds": [], "tries": []}
    for rnd in range(3):
        _cands, _tried = _doc_node_candidates(window)
        diag["rounds"].append({"round": rnd + 1, "tried": _tried})
        for hint, rec, src in _cands:
            _say_moving_mouse("双击工程树里的文档节点「%s」（打开图页页签才出现「放置」）" % hint)
            _rc, _drec = _dbl_at(window, rec["at"])
            time.sleep(2.0)
            clear_trace()
            _rcm, _recm, _ = find_ocr("放置", window)
            diag["tries"].append({"hint": hint, "via": src, "at": rec.get("at"),
                                  "dbl_ok": bool(_drec.get("ok")), "dbl_code": _drec.get("code"),
                                  "control_after": _drec.get("control_after"),
                                  "place": bool(_recm.get("ok")), "place_at": _recm.get("at")})
            if _recm.get("ok") and _recm.get("at"):
                diag["ok"] = True
                diag["doc"] = hint
                return _recm, diag
        if not _cands:
            time.sleep(0.8)
    diag["ok"] = False
    return {}, diag


def _close_library_dialog(window, hit=None):
    """关掉器件库对话框，返回 (关掉没有, 过程)。**不置前台、不抢键鼠**。

    2026-12-12 真机教训两条：
      ① ESC 是**发得出去**的（回执 note 里 motor ok:true），但 spine 会因为「焦点从
         EditControl 变到 DocumentControl」判 state=no_effect、顶层 ok=false——所以「关掉没有」
         不能看 ok，要看屏上占位文字的独有词「至少」还在不在；
      ② 真正的拦路虎是归属锁：点完搜索框后紧接着发 ESC 会被判 owner_busy(rc=7)（自动 claim
         记的是「调用方-客户端端口」）。现在动作类调用统一带本档 acquire 到的 --lease-id。
    兜底：ESC 三轮后还在，就点工程树里最左那条文档节点（坐标取自 OCR 行，不手搓）。
    """
    diag = {"esc": []}
    if hit and hit.get("at"):
        _say_moving_mouse("点一下器件库搜索框把焦点交回 EDA（不输入任何字），随即 ESC 关掉")
        click_at(window, hit["at"])          # 点搜索框：只把焦点给 EDA，不输入任何字
        time.sleep(0.3)
    _recC = {}
    for _k in range(3):
        _rcE, _recE, _ = key_at(window, "{ESC}")
        diag["esc"].append({"ok": bool(_recE.get("ok")), "code": _recE.get("code"),
                            "state": _recE.get("state"), "why": (_recE.get("why") or "")[:80]})
        time.sleep(0.7)
        clear_trace()
        _rcC, _recC, _ = find_ocr("至少", window)   # 占位文字「搜索，至少2个字符」的独有词
        if not _recC.get("ok"):
            break
    diag["marker1"] = {"ok": bool(_recC.get("ok")), "reason": _recC.get("reason")}
    if _recC.get("ok"):
        # 兜底：点工程树里的文档节点把主区切回原理图（点的位置来自 OCR 那一行，不猜坐标）
        _items, _why = _ocr_lines(window)
        _cands = [it for it in _items if "schematic" in str(it.get("text") or "").lower()]
        if _cands:
            _left = sorted(_cands, key=lambda c: c["box"][0])[0]
            _bx = _left["box"]
            diag["tree_click"] = str(_left.get("text")).strip()
            click_at(window, (int(_bx[0] + _bx[2] / 2), int(_bx[1] + _bx[3] / 2)))
            time.sleep(1.2)
            clear_trace()
            _rcC2, _recC2, _ = find_ocr("至少", window)
            diag["marker2"] = {"ok": bool(_recC2.get("ok")), "reason": _recC2.get("reason")}
            _recC = _recC2 if _recC2.get("ok") else {}
        else:
            diag["tree_click"] = None
    return (not _recC.get("ok")), diag


def _eda_procs():
    """按镜像名数 lceda-pro 进程（review-5 m4：只查窗口不够，窗口关了进程可能还在）。"""
    try:
        p = subprocess.run(["tasklist", "/FI", "IMAGENAME eq lceda-pro.exe", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30)
        return [ln.strip() for ln in (p.stdout or "").splitlines()
                if "lceda-pro" in ln.lower() and ln.strip()]
    except Exception:
        return []


def _pid_of_csv_line(ln):
    """从 tasklist CSV 行里取 pid（`"lceda-pro.exe","42272","Console","1","1,234 K"`）。取不到返回 None。"""
    try:
        parts = [p.strip().strip('"') for p in str(ln).split(",")]
        for p in parts[1:3]:
            if p.isdigit():
                return int(p)
    except Exception:
        pass
    return None


def _wait_eda_gone(timeout_ms=None, poll_ms=None):
    """轮询到「本档拉起的 EDA 进程 0 且窗口 0」为止；超时返回残留 pid 列表。

    review-7 C4：以前 taskkill → sleep(2) → 断言一次 → **无条件**打印「EDA 关干净」——
    断言已经红了也照样打印，等于用嘴宣布结论。现在每 poll_ms 查一次（tasklist + 窗口列表），
    进程和窗口都为 0 才算干净；上限 timeout_ms，超时判 FAIL 并把残留 pid/窗口写进尾行 eda_left。
    """
    _to = EDA_CLOSE_TIMEOUT_MS if timeout_ms is None else int(timeout_ms)
    _pl = EDA_POLL_MS if poll_ms is None else int(poll_ms)
    t0 = time.time()
    polls = 0
    while True:
        polls += 1
        pids = _eda_procs()
        wins = [w.get("title") for w in windows() if EDA_WIN in (w.get("title") or "")]
        waited = int((time.time() - t0) * 1000)
        if not pids and not wins:
            return {"ok": True, "waited_ms": waited, "polls": polls, "left_pids": [],
                    "left_wins": [], "timeout_ms": _to, "poll_ms": _pl}
        if waited >= _to:
            return {"ok": False, "waited_ms": waited, "polls": polls,
                    "left_pids": [p for p in (_pid_of_csv_line(ln) for ln in pids) if p] or pids[:10],
                    "left_wins": wins[:5], "timeout_ms": _to, "poll_ms": _pl}
        time.sleep(_pl / 1000.0)


def wait_window_settle(window, text):
    """等窗口「稳定」再采样，返回 {ok, settle_ms, polls, rows, dts, why}。

    review-7 C5 的测量条件：判据 3 量的是「一次 find --by ocr 调用」，不是「把 EDA 冷启动
    也摊进 p95」。稳定判据**可核对**：连续两轮 ① 整窗 OCR 行数相同、② 两次探针（和采样同一条
    find --by ocr 路）耗时差 < SETTLE_DT_TOL。第一轮含冷启动（实测 1.3–7.8s 波动），所以至少
    要比两轮。等待时间单列进 settle_ms，不进 p95 采样；超时就如实报（不靠 SKIP 掩盖）。
    """
    t0 = time.time()
    rows, dts = [], []
    prev = None
    while True:
        _its, _why = _ocr_lines(window)
        n = len(_its)
        clear_trace()
        _rc, _rec, dt = find_ocr(text, window)
        rows.append(n)
        dts.append(round(float(dt), 3))
        cur = {"rows": n, "dt": float(dt)}
        if prev is not None:
            _d = abs(cur["dt"] - prev["dt"])
            if n > 0 and n == prev["rows"] and _d < SETTLE_DT_TOL:
                return {"ok": True, "settle_ms": int((time.time() - t0) * 1000),
                        "polls": len(rows), "rows": rows, "dts": dts,
                        "dt_tol_s": SETTLE_DT_TOL,
                        "criteria": "连续两轮整窗 OCR 行数相同 + 探针耗时差 < %.1fs" % SETTLE_DT_TOL,
                        "why": "连续两轮整窗行数相同（%d 行）且探针耗时差 %.3fs < %.1fs"
                               % (n, _d, SETTLE_DT_TOL)}
        if (time.time() - t0) * 1000 >= SETTLE_TIMEOUT_MS:
            return {"ok": False, "settle_ms": int((time.time() - t0) * 1000),
                    "polls": len(rows), "rows": rows, "dts": dts,
                    "dt_tol_s": SETTLE_DT_TOL,
                    "criteria": "连续两轮整窗 OCR 行数相同 + 探针耗时差 < %.1fs" % SETTLE_DT_TOL,
                    "why": "等 %dms 仍不稳定：最后两轮行数 %r、探针耗时 %r"
                           % (int((time.time() - t0) * 1000), rows[-2:], dts[-2:])}
        prev = cur
        time.sleep(SETTLE_GAP_MS / 1000.0)


def _example_copy():
    """把 EDA 自带示例工程复制到临时目录，返回副本路径（给本档自己拉起的 EDA 打开）。

    只读源文件、只写临时目录：她的 `Documents\LCEDA-Pro` 一个字节都不动。源不在/复制失败返回 None。
    """
    try:
        if not os.path.exists(EDA_EXAMPLE):
            return None
        d = _mkdtemp("spine_eda_proj_")
        dst = os.path.join(d, os.path.basename(EDA_EXAMPLE))
        shutil.copy2(EDA_EXAMPLE, dst)
        return dst
    except Exception:
        return None


def _fake_tail_run(tail, rc=0):
    """把一条尾行写进临时脚本，用 回归.run_one() 跑一遍，返回 (status, note)。跑完即删。"""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 回归 as REG
    d = _mkdtemp("spine_tail_")
    p = os.path.join(d, "_fake_tail.py")
    try:
        with open(p, "w", encoding="utf-8") as f:
            f.write("# -*- coding: utf-8 -*-\nimport json, sys\n")
            f.write("print(json.dumps(%r, ensure_ascii=False))\n" % (dict(tail),))
            f.write("sys.exit(%d)\n" % rc)
        st, _ps, _tt, nt, _out = REG.run_one(p)
        return st, (nt or "")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _tail_contract_checks(ok_fn):
    """C1 两头对齐的机器判据：尾行说「跳过了」，回归 就必须判 SKIP（不是 PASS）。

    这里喂的是**伪造尾行**、真跑一遍 回归.run_one()：尾行格式/键名一旦和 回归 脱钩，
    这几条立刻红，不靠人读文档。
    """
    # review-7 C2：判定语义改成「case 级 SKIP 不吞同档 PASS；只有整档没跑过 case 才 SKIP」。
    # 这两条必须一起锁，否则改回来任一边都能悄悄退化：
    #   ① 有 case 跑过（pass_n>0）+ 1 条 SKIP → PASS（跳过理由进 note，不许盖成 SKIP）；
    #   ② 整档一条没跑（pass_n=0）+ SKIP → 仍 SKIP（这才是合法的空跑）。
    st, nt = _fake_tail_run({"pass": True, "pass_n": 3, "fail_n": 0, "cases": 4, "checks": 4,
                             "skips": ["机器在忙"], "skip_n": 1})
    ok_fn(st == "PASS", "1 条 SKIP + 3 条 PASS → 回归 判 PASS（不再被吞成 SKIP；实得 %r）" % (st,))
    ok_fn("机器在忙" in nt, "跳过理由带进 PASS 的 note（实得 %r）" % (nt,))
    stA, _ntA = _fake_tail_run({"pass": True, "pass_n": 0, "fail_n": 0, "cases": 1,
                               "skips": ["机器在忙"], "skip_n": 1})
    ok_fn(stA == "SKIP", "整档一条 case 都没跑（pass_n=0）→ 回归 判 SKIP（实得 %r）" % (stA,))
    st2, nt2 = _fake_tail_run({"pass": True, "skip": "搜索框不可见"})
    ok_fn(st2 == "SKIP", "字符串型 skip → 回归 判 SKIP（实得 %r）" % (st2,))
    ok_fn("搜索框不可见" in nt2, "字符串型 skip 理由带进 note（实得 %r）" % (nt2,))
    st3, _ = _fake_tail_run({"pass": True, "skips": [], "skip_n": 0})
    ok_fn(st3 == "PASS", "skip_n=0 不误判 SKIP（实得 %r）" % (st3,))
    st4, _ = _fake_tail_run({"pass": True, "skips": ["忙"], "skip_n": 1}, rc=1)
    ok_fn(st4 == "FAIL", "退出码非 0 不按 SKIP 放过（实得 %r）" % (st4,))
    # 下面四条是「有红不许被跳过意图盖掉」的三种形状（本档自己的尾行就是布尔型）：
    st5, _ = _fake_tail_run({"pass": False, "pass_n": 3, "fail_n": 2,
                             "skips": ["忙"], "skip_n": 1})
    ok_fn(st5 == "FAIL", "布尔型 pass=false + skip_n=1 → 判 FAIL（实得 %r）" % (st5,))
    st6, _ = _fake_tail_run({"pass": 2, "total": 3, "skips": ["忙"], "skip_n": 1})
    ok_fn(st6 == "FAIL", "计数型 pass=2/total=3 + skip_n=1 → 判 FAIL（实得 %r）" % (st6,))
    st7, _ = _fake_tail_run({"pass": True, "fail": 2, "skips": ["忙"], "skip_n": 1})
    ok_fn(st7 == "FAIL", "计数型 fail=2 + skip_n=1 → 判 FAIL（实得 %r）" % (st7,))
    st8, _ = _fake_tail_run({"pass": True, "fails": [{"case": "a"}], "skips": ["忙"], "skip_n": 1})
    ok_fn(st8 == "FAIL", "fails 非空 + skip_n=1 → 判 FAIL（实得 %r）" % (st8,))
    # review-5 m3：`{"skip_n":N}` 单独出现（没有 pass/total/fail）落进文本兜底判 FAIL——这是
    # **故意的保守口径**（宁可红，不许一个孤零零的 skip_n 把整档放过）。以前这条边界只是「实现
    # 如此」，现在用伪造尾行把它锁住，回归.py 的框架不动。
    st9, _ = _fake_tail_run({"skip_n": 2})
    ok_fn(st9 == "FAIL", "只有 skip_n、没有 pass → 保守判 FAIL（实得 %r）" % (st9,))


def _skip_gate_checks(ok_fn):
    """SKIP 闸的三条不变量（review-4 C1 追加裁定）。纯函数，不碰 EDA、不点不打字。

    ① 不设 env 时：阈值就是默认 0.25，实测基线正常 → 一定不 SKIP（「默认跑必 PASS」那条路）；
    ② env 单独设极端值造不出 SKIP：只许收紧、收到硬底线为止，放宽一律忽略；
    ③ 实测真忙（基线远超阈值）→ 必须 SKIP，且理由里带并发数。
    """
    _save = os.environ.pop("SPINE_PERF_LOAD_LIMIT", None)
    try:
        lim, src = perf_limit()
        ok_fn(lim == LOAD_BASELINE_LIMIT,
              "不设 env 时阈值 = 默认 %.2f（实得 %r，%s）" % (LOAD_BASELINE_LIMIT, lim, src))
        _idle = {"baseline": 0.037, "limit": lim, "python": 5, "pythonw": 48}
        _b, _w = perf_verdict(_idle)
        ok_fn(_b is False, "默认阈值 + 空载基线 0.037s 不判 SKIP（实得 %s）" % (_w,))
        os.environ["SPINE_PERF_LOAD_LIMIT"] = "0.001"
        lim2, src2 = perf_limit()
        ok_fn(lim2 == LOAD_HARD_FLOOR,
              "env=0.001 被收到硬底线 %.2f（实得 %r，%s）" % (LOAD_HARD_FLOOR, lim2, src2))
        _b2, _w2 = perf_verdict({"baseline": 0.037, "limit": lim2, "python": 5, "pythonw": 48})
        ok_fn(_b2 is False, "env 调到最低 + 空载基线仍不 SKIP（实得 %s）" % (_w2,))
        os.environ["SPINE_PERF_LOAD_LIMIT"] = "9999"
        lim3, src3 = perf_limit()
        ok_fn(lim3 == LOAD_BASELINE_LIMIT, "env 想放宽被忽略（实得 %r，%s）" % (lim3, src3))
        _b3, _w3 = perf_verdict({"baseline": 5.0, "limit": lim3, "python": 9, "pythonw": 60})
        ok_fn(_b3 is True, "实测基线 5.0s 必须 SKIP（实得 %s）" % (_w3,))
        ok_fn("python=9" in _w3, "SKIP 理由里带并发数（实得 %r）" % (_w3,))
    finally:
        os.environ.pop("SPINE_PERF_LOAD_LIMIT", None)
        if _save is not None:
            os.environ["SPINE_PERF_LOAD_LIMIT"] = _save


def selftest_skip():
    """`--selftest-skip`：只跑 SKIP 闸 + 尾行契约，不拉 EDA、不点不打字（便宜入口）。"""
    fails = []

    def _ok(cond, why):
        if cond:
            print("  ok   %s" % why)
        else:
            fails.append(why)
            print("  FAIL %s" % why)

    print("SKIP 闸 / 尾行契约自检（不碰 EDA）")
    try:
        _skip_gate_checks(_ok)
        _tail_contract_checks(_ok)
    finally:
        # 这个入口在 main 的 try/finally 之前 return，import 时建的临时轨迹目录得自己清
        # review-7 M6：登记过的全删（不只是 TMP_TRACE），并留计数供核对
        _g, _l = _clean_tmp_dirs()
        TMP_CLEAN[0] = {"deleted": _g, "left": _l}
    print("自检：%s" % ("全过" if not fails else "%d 条失败" % len(fails)))
    print(json.dumps({"pass": not fails, "selftest": "skip-gate", "fail_n": len(fails),
                      "fails": fails, "cache_dir": TMP_TRACE,
                      "cache_dir_gone": not os.path.exists(TMP_TRACE),
                      "temp_clean": TMP_CLEAN[0]}, ensure_ascii=False))
    return 0 if not fails else 1


def selftest_own():
    """`--selftest-own`：归属闸自证。**不启 EDA、不发键鼠、不碰真机**。

    按债的硬要求把「往窗口发键的那一层」整体替身化：
      · 桩 A `enum_windows_local` —— 预置窗口表，里面有一扇「非自己拉起的 EDA 窗口」；
      · 桩 B `run` —— 这正是脊髓统子进程调用点；它把每条 argv 记下来，任何 click/dbl/key
        真发出去都会被看见并算一次注入（所以「注入 0 次」是**在子进程边界上**数的）；
      · 桩 C `clear_trace` / `_ocr_lines` —— 自证不写盘、不真跑 OCR。
    断言三件事：外部窗口 → 注入 0 次 / 结论 unverified；本档窗口 → 动作带 --window <自己的
    hwnd>（正向对照，证明闸不是「一律拒绝」）；源码里没有绕过这三个出口的裸调用。
    """
    fails = []

    def _ok(cond, why):
        if cond:
            print("  ok   %s" % why)
        else:
            fails.append(why)
            print("  FAIL %s" % why)

    _HER = {"hwnd": 4242, "title": "示例工程 - 嘉立创EDA专业版", "cls": "Chrome_WidgetWin_1",
            "pid": 9999, "rect": [0, 0, 1600, 1000]}
    _MINE = {"hwnd": 5555, "title": "测试实例 - 嘉立创EDA专业版", "cls": "Chrome_WidgetWin_1",
             "pid": 1234, "rect": [0, 0, 1600, 1000]}
    _wins = [dict(_HER)]      # 桩里的窗口表
    sent_argv = []            # 桩 B 记下的「真发出去」的调用（子进程边界上的注入计数）

    def _fake_enum():
        return [dict(w) for w in _wins]

    def _fake_run(args, env_extra=None, timeout=120):
        _verb = str(args[1]) if len(args) > 1 else ""
        if _verb == "list-windows":
            return 0, json.dumps({"ok": True, "windows": [dict(w) for w in _wins]},
                                 ensure_ascii=False), "", 0.01
        if _verb == "lease":
            return 0, json.dumps({"ok": True, "lease_id": "selftest-lease"},
                                 ensure_ascii=False), "", 0.01
        if _verb == "find":
            _txt = ""
            for _i, _a in enumerate(args):
                if _a in ("--text", "--name") and _i + 1 < len(args):
                    _txt = args[_i + 1]
                    break
            if _txt in (SEARCH_SAMPLE, "至少"):
                # 「搜索」= 器件库搜索框占位文字；「至少」= 同一占位文字里的独有词
                # （两段都报命中，是为了把「读到字以后会去点搜索框/发 ESC」这条路真的走一趟）
                return 0, json.dumps({"ok": True, "text": _txt, "at": [700, 300],
                                      "box": [690, 290, 120, 22], "score": 0.93,
                                      "layer": "ocr"}, ensure_ascii=False), "", 0.01
            return 0, json.dumps({"ok": False, "reason": "no_text_match", "text": _txt},
                                 ensure_ascii=False), "", 0.01
        sent_argv.append(list(args))
        return 0, json.dumps({"ok": True, "verb": _verb}, ensure_ascii=False), "", 0.01

    _keep = (globals()["enum_windows_local"], globals()["run"], globals()["clear_trace"],
             globals()["_ocr_lines"])
    ext_sent = ext_blocked = -1      # 外部窗口场景的注入/拦截计数（自证的核心读数）
    globals()["enum_windows_local"] = _fake_enum
    globals()["run"] = _fake_run
    globals()["clear_trace"] = lambda: (0, {"ok": True, "cleared": True, "via": "selftest"})
    globals()["_ocr_lines"] = lambda window: ([], "selftest stub")
    try:
        print("归属闸自证（不启 EDA、不发键鼠；窗口表与子进程都是桩）")

        # ---- ① 起跑判据：她的窗口在 → external，不认它当靶 ----
        _mode, _why = eda_target_plan([_HER], own_only=False, exe_exists=True)
        _ok(_mode == "external",
            "已有非自建 EDA 窗口 + 无 --own-only → EDA_MODE=external（实得 %r）" % (_mode,))
        _ok("--own-only" in _why, "判据说明里点名 --own-only 这条出路（实得 %r）" % (_why,))
        _ok(eda_target_plan([_HER], own_only=True)[0] == "own",
            "--own-only：不复用她的窗口，自己拉实例")
        _ok(eda_target_plan([], own_only=False, exe_exists=False)[0] == "no_eda",
            "没有窗口 + exe 不在 → no_eda（没靶可测，不假装跑过）")

        # ---- ② 归属闸：外部窗口场景，一个键都不许发 ----
        OWN_PIDS[0] = None
        OWN_HWND[0] = None
        EDA_MODE[0] = "external"
        del UNVERIFIED[:]
        del sent_argv[:]
        _b0, _s0 = INJECT_BLOCKED[0], INJECT_SENT[0]
        _srec, _sdiag = ensure_search_visible(EDA_WIN)      # 真代码路径：真 spine + 假 run
        ext_sent = INJECT_SENT[0] - _s0
        ext_blocked = INJECT_BLOCKED[0] - _b0
        _ok(ext_sent == 0,
            "外部窗口场景：注入 0 次（inject_sent %d → %d）" % (_s0, INJECT_SENT[0]))
        _ok(not sent_argv,
            "子进程边界上一条 click/dbl/key 都没发出去（实得 %r）" % (sent_argv[:3],))
        _ok(INJECT_BLOCKED[0] > _b0, "归属闸确实拦下了动作（blocked %d → %d）"
            % (_b0, INJECT_BLOCKED[0]))
        _ok(any("复用非自建窗口" in u for u in UNVERIFIED),
            "结论是 unverified 且写明「复用非自建窗口」（实得 %r）" % (UNVERIFIED[:2],))
        _ok(any(str(s).startswith("unverified：") for s in SKIPS),
            "unverified 同步进 SKIPS（回归 note 可见，但不会被读成通过）")
        _ok(not any(str(s) == "unverified：通过" for s in SKIPS), "没有把 unverified 写成通过的字样")

        # ---- ③ 正向对照：本档窗口在 own_pids 里 → 动作带 --window <自己的 hwnd> ----
        # 她的窗口故意排在最前面、标题同样含「嘉立创EDA」：pin 不许飘过去。
        OWN_PIDS[0] = [1234]
        _wins = [dict(_HER), dict(_MINE)]
        _h, _hwhy = adopt_own_window()
        _ok(_h == 5555, "adopt_own_window 只在 own_pids 里挑 → hwnd=5555（实得 %r：%s）" % (_h, _hwhy))
        EDA_MODE[0] = "own"
        del sent_argv[:]
        _s1 = INJECT_SENT[0]
        _rc, _rec, _dt = click_at(EDA_WIN, (700, 300))
        _ok(INJECT_SENT[0] == _s1 + 1, "自己窗口场景：注入计数 +1（%d → %d）"
            % (_s1, INJECT_SENT[0]))
        _ok(len(sent_argv) == 1, "子进程边界收到 1 条动作（实得 %d）" % (len(sent_argv),))
        _argv = sent_argv[0] if sent_argv else []
        _win_val = _argv[_argv.index("--window") + 1] if "--window" in _argv else None
        _ok(_win_val == "5555",
            "动作钉的是 hwnd 不是标题：--window %r（她的窗 hwnd=4242、标题同名）" % (_win_val,))
        _ok((_argv[1] if len(_argv) > 1 else None) == "click",
            "动词就是 click（实得 %r）" % ((_argv[1] if len(_argv) > 1 else None),))

        # ---- ④ 靶窗消失（hwnd 换掉）：闸拒绝，不许「没窗口就往别处发」 ----
        OWN_HWND[0] = 7777
        del sent_argv[:]
        _s2 = INJECT_SENT[0]
        _rc2, _rec2, _ = key_at(EDA_WIN, "+f")
        _ok(INJECT_SENT[0] == _s2, "靶窗消失后发 key：注入 0 次（差 %d）" % (INJECT_SENT[0] - _s2,))
        _ok(_rec2.get("reason") == "not_own_window",
            "回执 reason=not_own_window（实得 %r）" % (_rec2.get("reason"),))
        _ok(not sent_argv, "也没有落到子进程边界（实得 %r）" % (sent_argv[:2],))

        # ---- ⑤ 静态：源码里没有绕过这三个出口的裸 click/key/dbl 调用 ----
        try:
            with open(os.path.abspath(__file__), "r", encoding="utf-8") as _f:
                _src = _f.read()
        except Exception as _e:
            _src = ""
            _ok(False, "读不到自身源码（静态检查跳过）：%s: %s" % (type(_e).__name__, _e))
        if _src:
            _lines = _src.splitlines()

            def _func_of(ln_no):
                for _i in range(ln_no - 1, -1, -1):
                    if _lines[_i].startswith("def "):
                        return _lines[_i][4:].split("(")[0]
                return ""

            _bad = []
            for _i, _ln in enumerate(_lines):
                _s = _ln.strip()
                for _v in ("click", "dbl", "key", "type", "scroll", "drag", "hover", "act"):
                    if ("spine([\"" + _v + "\"") in _s:
                        _fn = _func_of(_i)
                        if _fn not in ("click_at", "_dbl_at", "key_at"):
                            _bad.append((_i + 1, _fn, _s[:60]))
            _ok(not _bad, "所有 click/dbl/key 调用都只从 click_at/_dbl_at/key_at 出去（越界即失败）：%r"
                % (_bad[:4],))
    finally:
        (globals()["enum_windows_local"], globals()["run"], globals()["clear_trace"],
         globals()["_ocr_lines"]) = _keep
        _g, _l = _clean_tmp_dirs()
        TMP_CLEAN[0] = {"deleted": _g, "left": _l}
    print("自证：%s" % ("全过" if not fails else "%d 条失败" % len(fails)))
    print("外部窗口场景：注入 %d 次 / 结论 unverified（%d 条）/ 被闸拦下 %d 次 / own_pids 判据%s"
          % (ext_sent, len(UNVERIFIED), ext_blocked,
             "生效" if not fails else "**没生效**"))
    print(json.dumps({"pass": not fails, "selftest": "own-window-gate", "fail_n": len(fails),
                      "fails": fails,
                      "external_inject_sent": ext_sent,
                      "external_blocked": ext_blocked,
                      "unverified": UNVERIFIED,
                      "unverified_n": len(UNVERIFIED),
                      "inject_blocked": INJECT_BLOCKED[0],
                      "cache_dir": TMP_TRACE, "temp_clean": TMP_CLEAN[0]},
                     ensure_ascii=False))
    return 0 if not fails else 1


def eda_target_plan(preexist, own_only=False, exe_exists=True):
    """起跑判据（纯函数，自证直接喂假数据调它）：要不要把 EDA 当靶、走哪条路。

    回 (mode, why)：
      "external" —— 已经有 EDA 窗口且没加 --own-only：不以它为目标。发键鼠的段记 unverified
                    （债 tst-ocr-drives-live-eda-window 的正面修复：她的现场不动）。
      "own"      —— 本档自己拉起一个实例，键鼠只打这一个 hwnd（own_pids 判据）。
      "no_eda"   —— 没有窗口、exe 也不在：没靶可测（外层判 FAIL）。
    """
    _ws = list(preexist or [])
    if _ws and not own_only:
        return "external", ("已有 %d 个非本档拉起的 EDA 窗口（%r）：不加 --own-only 时不以它为目标，"
                            "所有发键鼠的段一律 unverified + 注入 0 次；要全跑请加 --own-only"
                            % (len(_ws), [(w.get("title"), w.get("hwnd"), w.get("pid"))
                                          for w in _ws[:4]]))
    if not exe_exists:
        return "no_eda", "EDA 不存在：%s" % EDA_EXE
    return "own", "本档自己后台拉起一个实例（不点登录、不置前台），键鼠只打 own_pids 里的 hwnd"


def main(argv):
    global PASS, FAIL
    t_start = time.time()
    do_perf = "--no-perf" not in argv
    keep_eda = "--keep-eda" in argv
    if "--selftest-own" in argv:
        return selftest_own()
    if "--selftest-skip" in argv:
        return selftest_skip()
    own_eda_pid = None
    launched_eda = False
    # review-3 M6：真实缓存只读指纹（跑前），本档所有写入都落在 TMP_TRACE 里
    _real_sha0, _real_n0 = fingerprint()
    _iso_ok, _iso_msg = cache_isolation()

    try:
        # ---------- 预备：窗口 ----------
        case("prep：轨迹隔离 + 定位真机窗口（EDA / DSH）")
        ok(_iso_ok, "轨迹缓存没隔离干净：%s" % _iso_msg)
        note("轨迹隔离：SPINE_TRACE_STORE=%s；真实缓存 %s 跑前 sha=%s items=%s（只读）"
             % (TMP_TRACE, REAL_TRACE_CACHE, _real_sha0, _real_n0))
        _crc, _crec = clear_trace()
        ok(_crc == 0 and bool(_crec.get("ok")),
           "轨迹 clear 返回码不对（清不干净 perf 会量到缓存假绿）：rc=%r rec=%r" % (_crc, _crec))
        own_only = "--own-only" in argv
        _preexist = [w for w in windows() if EDA_WIN in (w.get("title") or "")]
        EDA_MODE[0], _mode_why = eda_target_plan(_preexist, own_only, os.path.exists(EDA_EXE))
        note("起跑判据 EDA_MODE=%r：%s" % (EDA_MODE[0], _mode_why))
        if EDA_MODE[0] == "external":
            # 债 tst-ocr-drives-live-eda-window：她的窗口一扇都不碰。own_pids / OWN_HWND 都留空，
            # 动作层因此一个键都发不出去（assert_own_window 直接拒）；只读的 find/OCR 段照跑
            # —— 它们不按键、不改她正在编辑的现场。
            note("归属判据：own_pids=%r、OWN_HWND=%r —— 本次不注入任何 click/key/dbl，"
                 "发键鼠的段记 unverified（复用非自建窗口）"
                 % (sorted(own_pids()) or None, OWN_HWND[0]))
        elif EDA_MODE[0] == "no_eda":
            ok(False, _mode_why)
        else:
            if _preexist:
                note("--own-only：她的 %d 个 EDA 窗口不碰（hwnd/pid=%r），本档另拉一个实例"
                     % (len(_preexist), [(w.get("hwnd"), w.get("pid")) for w in _preexist][:4]))
            else:
                note("EDA 没在跑，本档自己后台拉起（不点登录、不置前台）")
            _launch = [EDA_EXE]
            _ex = _example_copy()
            EX_COPY[0] = _ex
            if _ex:
                # 带上示例工程副本：这样「放置」菜单与器件库搜索框在测试进程里自带，
                # 不用她先手动开工程；副本在临时目录，一根字节不碰她的工程目录。
                note("拉起时带示例工程副本（临时目录，不碰她的工程）：%s" % _ex)
                _launch.append(_ex)
            else:
                note("示例工程副本没造出来（源不存在或复制失败），裸拉起——"
                     "「搜索」路线会退化成 no_document 并留证据")
            # review-7 M3：**拉起前**先拍「盘上已有的 lceda-pro pid」（她自己的实例），
            # 拉起后新出现的才是本档的。收尾只清 own_pids——既不漏 Electron 子进程，
            # 也不误杀她系统里别的 lceda。own_pids 进尾行 eda_left，可核对。
            _before = set(_pid_of_csv_line(ln) for ln in _eda_procs())
            _before.discard(None)
            proc = subprocess.Popen(_launch, cwd=EDA_EXE_DIR, env=child_env(),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
            own_eda_pid = proc.pid
            launched_eda = True
            OWN_PIDS[0] = [own_eda_pid]
            for _try in range(15):          # 最多等 1.5s 让 Electron 的子进程都起来
                _now = set(_pid_of_csv_line(ln) for ln in _eda_procs())
                _now.discard(None)
                _new = sorted(_now - _before - set(OWN_PIDS[0]))
                if _new:
                    OWN_PIDS[0].extend(_new)
                if len(OWN_PIDS[0]) >= 3:
                    break
                time.sleep(0.1)
            note("本档 EDA pid 快照 own_pids=%r（父 pid + 拉起后新出现的 lceda-pro；"
                 "拉起前就在的 pid 已排除：%r）" % (OWN_PIDS[0], sorted(_before)))
        eda_ready = wait_window(EDA_WIN, 60) if not has_window(EDA_WIN) else True
        ok(eda_ready, "等 60s 仍没有嘉立创EDA 窗口")
        if EDA_MODE[0] == "own":
            # 钉靶窗：只认 own_pids 里的窗口（她摆在最前、标题一模一样也钉不进来）。
            # Electron 起来要几秒才进窗口枚举，所以最多等 30s。
            _h, _hwhy = None, ""
            for _i in range(60):
                _h, _hwhy = adopt_own_window()
                if _h:
                    break
                time.sleep(0.5)
            ok(bool(_h), "本档拉起了实例却钉不到靶窗（后续键鼠会被归属闸全拦下）：%s" % _hwhy)
            note("靶窗钉定（归属判据 ②③ 生效）：%s；此后所有 click/dbl/key 都带 --window %r"
                 % (_hwhy, _h))
        else:
            note("EDA_MODE=%r：OWN_HWND=%r —— 所有 click/dbl/key 都会被归属闸拦下，注入 0 次"
                 % (EDA_MODE[0], OWN_HWND[0]))
        dsh_ready = has_window("DeepSeek Harness")
        if not dsh_ready:
            note("DSH 窗口不在，Electron 等价正例改用 EDA 里的第二段字")
        else:
            note("DSH 窗口在：%s" % [w.get("title") for w in windows() if "DeepSeek Harness" in (w.get("title") or "")][:1])

        # ---------- 1. 真机正例 + --text ≡ --name ----------
        case("真机正例：--by ocr 命中窗口里真实存在的字（center 在 box 内，score 是数字）")
        # 2026-12-12（review-3 M4 / review-4 m2）：判据 1 的正例就是 POSITIVE_EXPECT（屏上真实
        # 存在的那段字）；「搜索」**不在**候选里 —— 它单列成下面 1b 那条 case，不可得就 SKIP。
        eda_text, eda_rec, eda_rc, _pdiag = pick_positive(
            EDA_WIN, [POSITIVE_EXPECT, "开始页", "嘉立创EDA专业版"])
        # 2026-12-14（债 tst-ocr-anchored-on-third-party-text）：锚文案是第三方界面上的字，
        # 它改一句我们就假红。这里加一层降级：候补全未命中、但**整窗 OCR 有输出**时，说明识别
        # 链路是通的、只是锚过时了——用整窗最高分那条当正例并在报告里点名，不判红；
        # 整窗一个字都认不出才 FAIL（那才是 OCR 真坏）。
        if eda_text is None:
            _top = _pdiag.get("snapshot_top") or []
            _first = _top[0] if _top else None
            _txt = _first if isinstance(_first, str) else (
                (_first.get("text") if isinstance(_first, dict) else None))
            if _txt:
                eda_text = _txt
                note("候补文案 %r 全未命中，但整窗 OCR 有输出 —— 正例改用整窗最高分「%s」"
                     "（锚可能已过时，建议更新 SPINE_OCR_POSITIVE_EXPECT）"
                     % ([POSITIVE_EXPECT, "开始页", "嘉立创EDA专业版"], _txt))
        ok(eda_text is not None,
           "EDA 窗口里候选字一个都没命中，且整窗 OCR 也没认出任何文字（等 %.1fs / %d 轮）：%r；%s；整窗最高分前 12=%r"
           % (_pdiag["waited"], _pdiag["rounds"], (eda_rec or {}), _pdiag["snapshot_note"],
              _pdiag["snapshot_top"]))
        ENGINE[0] = (eda_rec.get("ocr") or {}).get("engine") if isinstance(eda_rec.get("ocr"), dict) else None
        if eda_text:
            note("正例探测：第 %d 轮命中「%s」，等 %.1fs（判据：每 %.1fs 重探、最多 %.0fs）"
                 % (_pdiag["rounds"], eda_text, _pdiag["waited"], POS_RETRY_SECS, POS_WAIT_SECS))
            if eda_text != POSITIVE_EXPECT:
                note("EDA 窗口里没有「%s」字样，正例改用真实存在的「%s」（偏离已记入报告）"
                     % (POSITIVE_EXPECT, eda_text))
            ok(eda_rec.get("ok") is True, "回执 ok 不是 true")
            ok(eda_rec.get("layer") == "ocr", "layer 不是 ocr：%r" % eda_rec.get("layer"))
            good, why = box_ok(eda_rec)
            ok(good, "center 不在 box 内：%s" % why)
            ok(isinstance(eda_rec.get("score"), (int, float)), "score 不是数字：%r" % (eda_rec.get("score"),))
            ok(eda_rc == 0, "命中了但退出码不是 0：%r" % eda_rc)
            # review-6 m3：EDA 正例的回执本体同样落盘（不只 note），五项可复核。
            _rpe = dump_receipt(EDA_WIN, "eda_text", eda_rec, None)
            note("%s 命中回执已落盘 %s：text=%r at=%r box=%r score=%r layer=%r source=%r"
                 % (eda_text, _rpe, eda_rec.get("text"), eda_rec.get("at"), eda_rec.get("box"),
                    eda_rec.get("score"), eda_rec.get("layer"), eda_rec.get("source")))
            ok(bool(_rpe) and os.path.exists(_rpe), "EDA 正例命中回执没落盘：%r" % (_rpe,))

            # 同一段字，用 --name 走一遍：box/center 必须一致（--text ≡ --name）
            clear_trace()
            rc2, rec2, _dt = find_name(eda_text, EDA_WIN)
            ok(rec2.get("ok") is True, "--name 同字没命中：%r" % (rec2 or {}))
            ok(rec2.get("box") == eda_rec.get("box") and rec2.get("at") == eda_rec.get("at"),
               "--text 与 --name 的 box/center 不一致：%r vs %r" % (rec2.get("box"), eda_rec.get("box")))

        # ---------- 1b. spec 判据 1 的字面样例「搜索」：默认路径真机命中 ----------
        # review-5 C1：以前这里是「探不到就 SKIP」，等于把 spec 点名的必测项降级成常驻 SKIP，
        # 回归 把整档读成空跑。现在默认路径是「屏上没有就把它打开」（放置 → 器件，器件库搜索框的
        # 占位文字就是「搜索，至少2个字符」），命中即 PASS；只有 EDA 只开着开始页、没打开文档
        # （菜单栏没有「放置」，而本档不许给她新建/打开工程）时才条件性 SKIP，并留整窗证据。
        case("判据 1 字面样例「搜索」：默认路径真机命中（没有文档就双击打开图页；器件库搜索框里读「搜索」）")
        if EDA_MODE[0] != "own" or not OWN_HWND[0]:
            # 债 tst-ocr-drives-live-eda-window 的正面修复：这一段要真发键鼠（放置→器件 /
            # 双击工程树文档节点 / ESC 收尾），目标却不是本档拉起的实例 → **不跑，一个键都不发**，
            # 如实记 unverified（既不当 PASS 也不当「可忽略的 SKIP」）。
            _srec, _sdiag = {}, {"route": "not_own_window",
                                 "why": "EDA_MODE=%r、OWN_HWND=%r" % (EDA_MODE[0], OWN_HWND[0])}
            unverified("判据 1 字面样例「搜索」未验证：这一段必须往窗口发键鼠"
                       "（放置→器件 / 双击文档节点 / ESC / 点搜索框），而目标不是本档拉起的实例"
                       "（%s；own_pids=%r）——按「复用非自建窗口」跳过，注入 0 次。"
                       "要验证这一段请加 --own-only（本档另拉一个实例）"
                       % (_sdiag["why"], sorted(own_pids()) or None))
        else:
            _srec, _sdiag = ensure_search_visible(EDA_WIN)
        note("「搜索」到屏路径 route=%r（等 %.1fs；对话框关了=%r；文档这条路=%r）"
             % (_sdiag.get("route"), _sdiag.get("waited"), _sdiag.get("closed"),
                (_sdiag.get("doc_open") or {}).get("ok")))
        if _srec.get("ok"):
            ok(_srec.get("layer") == "ocr", "「搜索」命中但 layer 不是 ocr：%r" % (_srec.get("layer"),))
            _sgood, _swhy = box_ok(_srec)
            ok(_sgood, "「搜索」center 不在 box 内：%s" % _swhy)
            ok(isinstance(_srec.get("score"), (int, float)),
               "「搜索」score 不是数字：%r" % (_srec.get("score"),))
            ok(float(_srec.get("score") or 0) > 0, "「搜索」score 不是正数：%r" % (_srec.get("score"),))
            note("「搜索」在 window=%r 里可见并命中（route=%s，判据 1 字面样例真机成立）"
                 % (EDA_WIN, _sdiag.get("route")))
            # review-6 m3：命中的**回执本体**落盘（at/box/score/text/layer 直取回执），
            # 不能只留一句 note——复审要能跑完再复核这五项。
            _rp = dump_receipt(EDA_WIN, "search", _srec, _sdiag)
            note("「搜索」命中回执已落盘 %s：text=%r at=%r box=%r score=%r layer=%r source=%r"
                 % (_rp, _srec.get("text"), _srec.get("at"), _srec.get("box"),
                    _srec.get("score"), _srec.get("layer"), _srec.get("source")))
            ok(bool(_rp) and os.path.exists(_rp), "「搜索」命中回执没落盘：%r" % (_rp,))
            if _sdiag.get("route") in ("plus_menu", "onscreen"):
                # 器件库是本档开的、或上次跑剩下的：都必须收干净——它挡着后面所有 case 的屏
                # （实测过一次：ESC 在后台发不出去，对话框一直挡着，「开始页」20 次全没认到）
                ok(_sdiag.get("closed") is True,
                   "器件库对话框没关掉：%r —— 它挡着后面所有 case 的屏，等于污染整档"
                   % (_sdiag.get("close"),))
        elif _sdiag.get("route") == "no_document":
            # review-7 C3：这条路现在只剩「双击也打不开」一种成因——不是「本档不许碰工程」的
            # 挡箭牌了。证据要能复核：菜单栏 OCR、双击每一步的回执、整窗行清单。
            _evp, _evn = dump_evidence(EDA_WIN, "search_no_document")
            skip("判据 1 字面样例「搜索」在**当前环境**不可得：%s；菜单栏 OCR 到「放置」="
                 "reason=%r；双击工程树图页节点的每一步=%r（最终 doc_open.ok=%r）。"
                 "临时工程副本已备好（%s）——缺的不是「许可打开工程」，是「打开文档」这个动作"
                 "没走通。整窗 %d 行已落 %s。自动化状态如实登记：双击开文档这条路没走通，"
                 "不是「跳过等于通过」——判据 1 的文字样例本档只做到「打开器件库后命中」那一段"
                 % (_sdiag.get("why"), _sdiag.get("menu_reason"),
                    [t for t in ((_sdiag.get("doc_open") or {}).get("tries") or [])][:4],
                    (_sdiag.get("doc_open") or {}).get("ok"), EX_COPY[0] or "（未造出）",
                    _evn, _evp))
        elif _sdiag.get("route") == "dialog_but_no_text":
            _evp, _evn = dump_evidence(EDA_WIN, "search_dialog_no_text")
            skip("器件库对话框开了（opened=%r，ESC 关了=%r）但没读到「搜索」：reason=%r；"
                 "整窗 %d 行已落 %s——这是「该有却没有」，需要人看一眼是不是 0.25 的引擎门槛把它滤了"
                 % (_sdiag.get("opened"), _sdiag.get("closed"), _srec.get("reason"), _evn, _evp))
        elif _sdiag.get("route") == "not_own_window":
            # 2026-12-13（债 tst-ocr-drives-live-eda-window）：目标不是本档拉起的实例 → 这一段
            # 一个键都没发，结论已在上面记成 unverified。这里**既不加 PASS 也不加 FAIL**：
            # 加 PASS 是假绿，加 FAIL 是拿她的现场当我的测试环境。
            note("「搜索」这一段按 unverified 收（不判 PASS/FAIL）：route=not_own_window；"
                 "注入计数 inject_sent=%d / blocked=%d" % (INJECT_SENT[0], INJECT_BLOCKED[0]))
        else:
            ok(False, "「搜索」探测异常：route=%r reason=%r（既没命中，也不是可解释的不可得）"
               % (_sdiag.get("route"), _srec.get("reason")))

        # 第二条等价正例：另一个自绘窗口（Electron）
        case("真机正例②：Electron 自绘窗口也能按字定位")
        if dsh_ready:
            alt_text, alt_rec, alt_rc, _adiag = pick_positive("DeepSeek Harness", ["查看地图", "概览", "自动化任务", "新会话"])
            ok(alt_text is not None,
               "DSH 窗口候选字一个都没命中（等 %.1fs / %d 轮）：%r；%s；整窗最高分前 12=%r"
               % (_adiag["waited"], _adiag["rounds"], (alt_rec or {}), _adiag["snapshot_note"],
                  _adiag["snapshot_top"]))
            if alt_text:
                good, why = box_ok(alt_rec)
                ok(good, "center 不在 box 内：%s" % why)
                ok(isinstance(alt_rec.get("score"), (int, float)), "score 不是数字：%r" % (alt_rec.get("score"),))
        else:
            ok(False, "没有 DSH 窗口，也没有第二条等价正例（EDA 已被上一条覆盖）")

        # ---------- 2. 真机负例 ----------
        case("真机负例：屏幕上不存在的字 → ok=false + reason=no_text_match")
        clear_trace()
        rc, rec, _dt = find_ocr("这段字不存在于屏幕上XYZ", EDA_WIN)
        ok(rec.get("ok") is False, "不存在的字竟然 ok=true：%r" % (rec or {}))
        ok(rec.get("reason") == "no_text_match", "reason 不是 no_text_match：%r" % (rec.get("reason"),))
        ok(rc != 0, "ok=false 但退出码是 0（假绿）")
        ok(rec.get("reason") not in (None, "unknown"), "reason 退化成 unknown/空")

        # ---------- 3. 性能 ----------
        case("性能：20 次采样端到端 p95 < 3s（每次前清轨迹缓存，避开缓存假绿）")
        if not do_perf:
            note("--no-perf：跳过采样")
        elif not eda_text:
            ok(False, "正例字没定下来，无法采样")
        else:
            # 2026-12-12（review-2 m1 / review-3 M5）：读数以前只报单次最好值，复审独立跑出
            # p95=2.97 max=3.83——差在机器负载。现在先量负载，忙就 SKIP（不是 PASS 也不是 FAIL）：
            #   ① 空载基线：同一解释器 `python -c pass` 的启动耗时（每样本都含一次进程启动，
            #      这部分是本测试的固定成本，不是端到端识别成本）；
            #   ② cold 首样本：进程/引擎冷启那一次单列，不混进「典型值」；
            #   ③ 采样时并发进程数：让读数带上测量条件，别人复跑对不上时知道先看负载。
            _load = probe_load()
            LOAD.update(_load)
            _baseline = _load["baseline"]
            note("空载基线（python -c pass ×3 中位）：%.3fs（min %.3f / max %.3f）；阈值 %.2fs（%s）；"
                 "采样时并发进程 python=%s pythonw=%s；-no-perf=%s"
                 % (_load["baseline"], _load["baseline_min"], _load["baseline_max"],
                    _load["limit"], _load["limit_src"], _load["python"], _load["pythonw"], not do_perf))
            # review-4 C1：是否 SKIP 只看实测（基线耗时 + 并发数）；阈值只由 perf_limit() 给，
            # env 只许收紧、不许放宽，所以「设个环境变量」造不出 SKIP。
            _busy, _busy_why = perf_verdict(_load)
            raw = []
            _self_ms = []
            misses = 0
            if _busy:
                # 机器在忙就别把「别人的负载」记成「被测慢了」（M5 的原话：这条 case 在 回归 全量里必红）
                skip("机器在忙：%s；阈值来源 %s；读 3 次 min %.3f / max %.3f。p95 读数不成立，"
                     "本档标 SKIP，不打 PASS 也不打 FAIL；机器空下来单独跑 --only OCR定位 再判"
                     % (_busy_why, _load["limit_src"], _load["baseline_min"], _load["baseline_max"]))
            else:
                # review-7 C5（测量条件，不是调阈值）：先等窗口「稳定」再采样。
                # 等的是「EDA 画完、整窗行数不再变、探针耗时不再抖」，等待时间单列进 settle_ms，
                # 不进 p95 采样——判据量的是一次 find 调用，不是冷启动摊薄。
                clear_trace()
                _st = wait_window_settle(EDA_WIN, eda_text)
                SETTLE[0] = _st
                note("窗口稳定判据（%s）：settle_ms=%d，轮数=%d，整窗行数=%r，探针耗时=%r → %s"
                     % (_st["criteria"], _st["settle_ms"], _st["polls"], _st["rows"][-4:],
                        _st["dts"][-4:], _st["why"]))
                ok(_st["ok"], "窗口在 %dms 内没稳定，p95 读数不成立：%s"
                   % (SETTLE_TIMEOUT_MS, _st["why"]))
                # 2026-12-12（review-1 m5/m4）：warmup 一次不计入——首样本要付 OCR 引擎/winsdk
                # 初始化（同机实测 1.3–7.8s 波动，量到的是初始化不是识别）；顺手删掉 `if False`
                # 那个死参数（m4），采样就是干净的 find --by ocr。
                clear_trace()
                _rcw, _recw, _dtw = find_ocr(eda_text, EDA_WIN)
                if not _recw.get("ok"):
                    note("warmup 没命中（%.2fs），采样照跑但未命中会一起计入" % _dtw)
                _srcs = []
                for i in range(PERF_N):
                    clear_trace()
                    rc_i, rec_i, dt_i = find_ocr(eda_text, EDA_WIN)
                    raw.append(dt_i)
                    _self_ms.append(float(rec_i.get("ms") or 0) / 1000.0)
                    _srcs.append(rec_i.get("source"))
                    if not rec_i.get("ok"):
                        misses += 1
                # review-5 m2：以前只数 not ok——可缓存命中也是 ok:true（source=trace、ms=0），
                # 所以「clear 没生效 / 子进程没继承 SPINE_TRACE_STORE」时 20 个样本会全变成 0.3s
                # 内，p95 轻松过线（假绿）。这里锁「每个样本真走了 OCR」这条不变量。
                _n_trace = sum(1 for s in _srcs if s == "trace")
                ok(_n_trace == 0,
                   "%d/%d 个样本走了轨迹缓存（source=trace，采样号 %r）——p95 是缓存假绿，不是真 OCR"
                   % (_n_trace, PERF_N, [i + 1 for i, s in enumerate(_srcs) if s == "trace"][:5]))
                _cold = raw[0]
                samples = sorted(raw)
                p95 = samples[min(len(samples) - 1, int(math.ceil(0.95 * len(samples))) - 1)]
                note("采样 %d 次（warmup %.2fs 不计入）：min=%.2fs 中位=%.2fs p95=%.2fs max=%.2fs 未命中=%d" %
                     (PERF_N, _dtw, samples[0], samples[len(samples) // 2], p95, samples[-1], misses))
                note("cold 首样本（进程+引擎冷启，单列）：%.2fs" % _cold)
                note("净耗时（减空载基线 %.2fs）：min=%.2fs 中位=%.2fs p95=%.2fs max=%.2fs"
                     "（只作参考，判据仍是端到端 p95）" %
                     (_baseline, max(0.0, samples[0] - _baseline),
                      max(0.0, samples[len(samples) // 2] - _baseline),
                      max(0.0, p95 - _baseline), max(0.0, samples[-1] - _baseline)))
                note("避缓存方式：每次采样前同进程 轨迹.clear()（不再起 python 子进程），缓存必然未命中")
                # 2026-12-12（review-2 m1 ④）：把每个样本拆成「子进程自报的找字耗时(ms)」与
                # 「子进程启动 + import 脊髓统 重依赖 + 窗口定位」的差值。差值不去掉（CLI 调用方
                # 真实要付），只把两块分开报，读数差异能落到具体哪一段。
                _self_sorted = sorted(_self_ms)
                _self_p95 = _self_sorted[min(len(_self_sorted) - 1,
                                             int(math.ceil(0.95 * len(_self_sorted))) - 1)]
                note("拆解：子进程自报找字 中位=%.2fs p95=%.2fs；"
                     "进程启动+导入+窗口定位 中位=%.2fs p95=%.2fs（差值，未移出计时区）" %
                     (_self_sorted[len(_self_sorted) // 2], _self_p95,
                      max(0.0, samples[len(samples) // 2] - _self_sorted[len(_self_sorted) // 2]),
                      max(0.0, p95 - _self_p95)))
                note("固定成本说明：每样本一次 python 子进程启动（≈空载基线 %.2fs）留在计时区内——"
                     "调用方就是这么用的（脊髓统 每次 find 起一个进程），移掉它就不是端到端了。" % _baseline)
                ok(misses == 0, "%d 次采样没命中，性能数字不可信" % misses)
                ok(p95 < P95_LIMIT, "p95=%.2fs ≥ %.1fs" % (p95, P95_LIMIT))
                # m1：加一条稳定性上限，防止「p95 贴着线、max 翻倍」被当成达标
                # review-3 M10：以前这里是 `max < 4.5`（毫秒硬阈，换台机器/换个引擎就不成立）。
                # 改成相对判据：max 不许比 p95 高出一倍以上——方差爆了才红，且不含绝对毫秒。
                ok(samples[-1] <= max(P95_LIMIT, p95 * 2.0),
                   "max=%.2fs 是 p95 %.2fs 的 %.1f 倍（方差过大，读数不可复现）"
                   % (samples[-1], p95, (samples[-1] / p95) if p95 else 0.0))

        # ---------- 4. 不假绿：引擎强制不可用 ----------
        case("不假绿：SPINE_OCR_ENGINE=none → ok=false + ocr_unavailable + 非 0 退出，不回退 UIA/web")
        for var, val in (("SPINE_OCR_ENGINE", "none"), ("SPINE_OCR_DISABLE", "1")):
            clear_trace()   # 引擎关了也不许拿轨迹缓存冒充识别成功
            rc, rec, _dt = find_ocr(eda_text or "开始页", EDA_WIN, env_extra={var: val})
            ok(rec.get("ok") is False, "%s=%s 竟然 ok=true：%r" % (var, val, rec or {}))
            ok(rec.get("reason") == "ocr_unavailable", "%s=%s reason 不是 ocr_unavailable：%r" % (var, val, rec.get("reason")))
            ok(rc != 0, "%s=%s 退出码是 0（假绿）" % (var, val))
            ok(rec.get("layer") in (None, "ocr"), "%s=%s 静默换层成 %r" % (var, val, rec.get("layer")))
            ok("禁用" in json.dumps(rec.get("ocr") or {}, ensure_ascii=False)
               or "ocr_unavailable" in json.dumps(rec, ensure_ascii=False),
               "%s=%s 回执里没写清引擎为什么不可用" % (var, val))

        # ---------- 5. 置信度 ----------
        case("置信度：score 字段存在；低分命中不丢、只标 low_confidence:true 并写 why")
        # 必须是「真那份模块」：脊髓统 里是 `import 识屏`，另起一个模块名打桩不会生效
        sys.path.insert(0, HERE)
        import 识屏 as P
        import 脊髓统 as S
        import 目标 as T
        import 轨迹 as TR

        _real_ocr_box = P.ocr_box
        _real_find = P.find_text
        _seen_min = []

        def _fake_ocr_box(box, min_score=None, engine=None, hwnd=None, image=None):
            """按 min_score 真过滤（模拟引擎侧门槛），并记下收到的门槛值。"""
            _seen_min.append(min_score)
            _thr = 0.0 if min_score is None else float(min_score)
            item = {"text": "低分字", "box": [10, 10, 20, 20], "center": [20, 20], "score": 0.31}
            items = [item] if item["score"] >= _thr else []
            return items, {"ok": True, "engine": "fake", "n": len(items), "ms": 1}

        def _mid_ocr_box(box, min_score=None, engine=None, hwnd=None, image=None):
            _thr = 0.0 if min_score is None else float(min_score)
            item = {"text": "低分字", "box": [10, 10, 20, 20], "center": [20, 20], "score": 0.72}
            items = [item] if item["score"] >= _thr else []
            return items, {"ok": True, "engine": "fake", "n": len(items), "ms": 1}

        try:
            # 5a 识屏层：门槛收放 + keep_low 的「标而不丢」。
            # 2026-12-12（review-3 M3）：这段旧注释说 find_text「没有 keep_low」——**是错的**，
            # 现行签名就有 keep_low/floor（识屏.py 的 def find_text(..., keep_low=False, floor=0.0)），
            # 而且以前压根没测过 keep_low=True 这条路。现在两条都测：
            #   · 默认（keep_low=False）：门槛 = min_score，默认 0.45 照旧把 <0.45 的丢掉；
            #   · keep_low=True：门槛降到 floor（默认 0），低分命中必须留下，并且由唯一实现
            #     脊髓统._low_conf 判成 low_confidence:true（标注线是引擎侧 KEEP_LOW_LINE，不是判决线）。
            P.ocr_box = _fake_ocr_box
            hits, _meta = _real_find([0, 0, 100, 100], "低分字", min_score=0.0)
            ok(bool(hits), "min_score=0.0 时低分命中被丢了")
            ok(bool(hits) and float(hits[0].get("score")) == 0.31, "score 被改写：%r" % (hits[0].get("score") if hits else None))
            ok(bool(_seen_min) and float(_seen_min[-1]) < 0.45,
               "min_score=0.0 没传到引擎，实收 min_score=%r" % (_seen_min[-1] if _seen_min else None))
            hits_def, _m2 = _real_find([0, 0, 100, 100], "低分字")          # 默认 min_score=0.45
            ok(not hits_def, "默认路径把 <0.45 的分留下了（会影响既有 verify --by ocr 调用方）")
            ok(float(_seen_min[-1]) >= 0.45, "默认路径门槛被改了：min_score=%r" % (_seen_min[-1],))
            # keep_low=True：不传 min_score，靠 keep_low 把引擎门槛降到 floor=0
            hits_kl, _mkl = _real_find([0, 0, 100, 100], "低分字", keep_low=True)
            ok(bool(hits_kl), "keep_low=True 时低分命中被丢了（标而不丢这条路断了）")
            ok(bool(_seen_min) and float(_seen_min[-1]) <= 0.0,
               "keep_low=True 没把引擎门槛降到 floor：实收 min_score=%r" % (_seen_min[-1] if _seen_min else None))
            ok(bool(hits_kl) and hits_kl[0].get("low_confidence") is True,
               "keep_low=True 的低分命中没被标成 low_confidence:true：%r"
               % (hits_kl[0].get("low_confidence") if hits_kl else None))
            ok(bool(hits_kl) and float(hits_kl[0].get("score")) == 0.31, "keep_low 路径把 score 改写了")
            P.ocr_box = _mid_ocr_box
            hits_mid, _m3 = _real_find([0, 0, 100, 100], "低分字", min_score=0.0)
            ok(bool(hits_mid) and hits_mid[0].get("low_confidence") is not True,
               "0.72 分被误标成低置信")
            hits_mid_kl, _m4 = _real_find([0, 0, 100, 100], "低分字", keep_low=True)
            ok(bool(hits_mid_kl) and hits_mid_kl[0].get("low_confidence") is not True,
               "keep_low=True 把 0.72 分也标成低置信（标注线口径被改坏了）")

            # 5b 脊髓统层：_ocr_resolve 把 low_confidence / score / why 带到回执上
            _pw = T.pick_window
            T.pick_window = lambda title="": ({"title": "fake-win", "rect": [0, 0, 100, 100], "hwnd": 0}, "ok")
            _recall, _remember = TR.recall, TR.remember
            TR.recall = lambda w, want: None
            TR.remember = lambda *a, **k: None
            try:
                P.find_text = lambda *a, **k: ([{"text": "低分字", "box": [1, 1, 8, 8],
                                                 "center": [5, 5], "score": 0.2,
                                                 "low_confidence": True}], {"n": 1})
                r, e = S._ocr_resolve("低分字", "")
                ok(e is None, "低分命中被当成失败：%r" % (e or {}))
                ok(bool(r) and r.get("ok") is True, "低分命中没回 ok=true")
                ok(bool(r) and r.get("low_confidence") is True, "回执没带 low_confidence:true")
                ok(bool(r) and isinstance(r.get("score"), (int, float)), "回执没带 score：%r" % (r or {}).get("score"))
                # review-3 M10：不锁具体文案，只锁「语义关键词 + 数字来自真闸」。
                _why_r = (r or {}).get("why") or ""
                ok(bool(r) and any(k in _why_r for k in ("置信", "把握")),
                   "why 没写清低置信/没把握：%r" % (_why_r,))
                ok(bool(r) and ("%.2f" % S._LOW_CONF_SCORE) in _why_r,
                   "why 里的阈值不是真闸（%.2f）印出来的：%r" % (S._LOW_CONF_SCORE, _why_r))
                ok("0.50" not in _why_r,
                   "why 又印成了引擎侧标注线 0.50（review-3 M1 复现）：%r" % (_why_r,))

                P.find_text = lambda *a, **k: ([], {"n": 0})
                r2, e2 = S._ocr_resolve("低分字", "")
                ok(r2 is None and (e2 or {}).get("reason") == "no_text_match",
                   "一个都没读到时应是 no_text_match：%r" % (e2 or {}))

                P.find_text = lambda *a, **k: (None, {"reason": "ocr_unavailable", "engine": "none"})
                r3, e3 = S._ocr_resolve("低分字", "")
                ok(r3 is None and (e3 or {}).get("reason") == "ocr_unavailable",
                   "引擎不可用时应是 ocr_unavailable：%r" % (e3 or {}))
            finally:
                T.pick_window = _pw
                TR.recall, TR.remember = _recall, _remember
        finally:
            P.ocr_box = _real_ocr_box
            P.find_text = _real_find

        # 5c 真机回执里 score 字段确实存在（trace 命中允许 None，但键必须在）
        if eda_text:
            clear_trace()
            _rc, rec_live, _dt = find_ocr(eda_text, EDA_WIN)
            ok("score" in rec_live, "真机回执里没有 score 字段")
            ok("low_confidence" in rec_live, "真机回执里没有 low_confidence 字段")

        # ---------- C1：缓存不许绕过把握线 ----------
        case("C1：低分命中不写缓存；缓存侧按当初分数判把握，同一命中连跑两次都算低置信")
        _pw_c = T.pick_window
        _rec_c, _rem_c = TR.recall, TR.remember
        _find_c = P.find_text
        _rem_calls = []

        def _spy_remember(*a, **k):
            _rem_calls.append((a, k))

        def _trace_hit(score, n_hits=1):
            # 2026-12-12（review-2 C1）：缓存里带 n_hits（当初认到几处），缺省 1＝单命中老缓存
            return {"at": [5, 5], "box": [1, 1, 8, 8], "anchor": {}, "hits": 1,
                    "made": time.strftime("%Y-%m-%dT%H:%M:%S"), "score": score,
                    "n_hits": n_hits}

        try:
            T.pick_window = lambda title="": ({"title": "fake-win", "hwnd": 1, "cls": "Fake",
                                               "rect": [0, 0, 200, 200]}, None)
            TR.recall = lambda w, want: None
            TR.remember = _spy_remember
            P.find_text = lambda *a, **k: ([{"text": "低分字", "box": [1, 1, 8, 8], "center": [5, 5],
                                             "score": 0.31, "low_confidence": True}], {"n": 1})
            r1, e1 = S._ocr_resolve("低分字", "")
            r2, e2 = S._ocr_resolve("低分字", "")     # 同一命中连跑第二次
            ok(e1 is None and e2 is None, "低分命中被当成失败：%r / %r" % (e1, e2))
            ok(not _rem_calls, "低分命中被写进轨迹缓存（C1 复现）：remember 被调 %d 次" % len(_rem_calls))
            ok(bool(r1) and r1.get("low_confidence") is True
               and bool(r2) and r2.get("low_confidence") is True,
               "两次都没判成低置信：%r / %r" % ((r1 or {}).get("low_confidence"),
                                                (r2 or {}).get("low_confidence")))
            ok(bool(r1) and bool(r2) and S._low_conf(r1) is True and S._low_conf(r2) is True,
               "低分回执过得了把握闸（放行就会点错）")
            # review-3 M9：直读来的坐标就写 ocr，不许统一成别的值
            ok(bool(r1) and r1.get("source") == "ocr",
               "直读回执 source 不是 ocr：%r" % ((r1 or {}).get("source"),))

            # 缓存侧：没有分数 = 把握未知 → 必须算没把握；有分数按分数判
            TR.recall = lambda w, want: _trace_hit(None)
            r3, e3 = S._ocr_resolve("低分字", "")
            ok(e3 is None and bool(r3) and r3.get("source") == "trace", "老缓存没走 trace 分支：%r" % (e3 or r3,))
            ok(bool(r3) and r3.get("low_confidence") is True, "老缓存（无分数）被标成高置信")
            ok(bool(r3) and S._low_conf(r3) is True, "老缓存回执过了把握闸——0.90 闸被缓存绕过")
            TR.recall = lambda w, want: _trace_hit(0.95)
            r4, _e4 = S._ocr_resolve("高分字", "")
            ok(bool(r4) and r4.get("source") == "trace" and r4.get("low_confidence") is False,
               "0.95 的缓存被误判成低置信：%r" % (r4 or {},))
            ok(bool(r4) and S._low_conf(r4) is False, "0.95 的缓存被把握闸拦下（缓存白存）")

            # 2026-12-12（review-2 C1 原样复现）：高分但当初认到 3 处——直读拦、缓存也必须拦。
            # 旧代码 source=="trace" 早退只比分数，0.97/3 处会放行并点下去。
            TR.recall = lambda w, want: _trace_hit(0.97, n_hits=3)
            r5, _e5 = S._ocr_resolve("多处字", "")
            ok(bool(r5) and r5.get("source") == "trace", "多处缓存没走 trace 分支：%r" % (_e5 or r5,))
            ok(bool(r5) and r5.get("n_hits") == 3, "缓存回执丢了 n_hits：%r" % ((r5 or {}).get("n_hits"),))
            ok(bool(r5) and r5.get("low_confidence") is True,
               "0.97 但 3 处的缓存被标成高置信（C1 复现）")
            ok(bool(r5) and S._low_conf(r5) is True, "0.97 但 3 处的缓存过了把握闸——会点错地方")
            # 直读侧同一构造：3 处命中、每处 0.97 → 同样拦（同结论不变量）
            P.find_text = lambda *a, **k: ([{"text": "多处字", "box": [1, 1, 8, 8], "center": [5, 5],
                                             "score": 0.97, "low_confidence": False} for _ in range(3)],
                                           {"n": 3})
            TR.recall = lambda w, want: None
            r6, _e6 = S._ocr_resolve("多处字", "")
            ok(bool(r6) and r6.get("n_hits") == 3 and r6.get("low_confidence") is True,
               "直读 0.97×3 处没拦：%r" % ((r6 or {}).get("low_confidence"),))
            ok(bool(r6) and S._low_conf(r6) is True, "直读 0.97×3 处过了把握闸")
            ok(bool(r5) and bool(r6) and S._low_conf(r5) == S._low_conf(r6),
               "同一份「0.97 + 3 处」直读与缓存结论不一致（review-2 C1 的核心）")
            # 老缓存（无 n_hits）＝歧义未知 → 拦，不许默认放行
            TR.recall = lambda w, want: _trace_hit(0.97, n_hits=None)
            r7, _e7 = S._ocr_resolve("老缓存字", "")
            ok(bool(r7) and r7.get("low_confidence") is True, "缺 n_hits 的老缓存被默认放行")
            ok(bool(r7) and S._low_conf(r7) is True, "缺 n_hits 的老缓存过了把握闸")
            TR.recall = lambda w, want: _trace_hit(0.70, n_hits=1)
            r9, _e9 = S._ocr_resolve("贴线字", "")
            # review-3 M1 的原样复现：旧 why 印成「0.700 < 0.50」（真闸是 0.90，0.50 是引擎标注线）
            _why9 = (r9 or {}).get("why") or ""
            ok(bool(r9) and r9.get("low_confidence") is True,
               "0.70 单命中的缓存被当成有把握（真闸 %.2f）" % S._LOW_CONF_SCORE)
            ok(bool(r9) and ("%.2f" % S._LOW_CONF_SCORE) in _why9,
               "缓存 why 里的阈值不是真闸（%.2f）：%r" % (S._LOW_CONF_SCORE, _why9))
            ok("0.50" not in _why9, "缓存 why 又印成引擎标注线 0.50（M1 复现）：%r" % (_why9,))
            TR.recall = lambda w, want: _trace_hit(0.97, n_hits=1)
            r8, _e8 = S._ocr_resolve("单命中字", "")
            ok(bool(r8) and r8.get("low_confidence") is False and S._low_conf(r8) is False,
               "0.97 单命中的缓存被误拦（正常路径被堵死）")
        finally:
            T.pick_window = _pw_c
            TR.recall, TR.remember = _rec_c, _rem_c
            P.find_text = _find_c

        # ---------- 6. 目标.resolve --by ocr（与 脊髓统 是两份实现，单独锁） ----------
        case("目标.resolve --by ocr：正例 rc=0+score 数字 / 负例 rc=2+no_text_match / 禁用 rc=3+ocr_unavailable")
        import io as _io
        import contextlib as _ctx

        def _resolve_ocr(opt):
            _buf = _io.StringIO()
            with _ctx.redirect_stdout(_buf):
                _rc = T.resolve(dict(opt))
            return _rc, (last_json(_buf.getvalue()) or {})

        _pw_t = T.pick_window
        _rec_t, _rem_t = TR.recall, TR.remember
        _find_t = P.find_text
        _dis_t = P._disabled
        try:
            T.pick_window = lambda title="": ({"title": "fake-win", "hwnd": 1, "cls": "Fake",
                                               "rect": [0, 0, 200, 200], "window_from": "test"}, None)
            TR.recall = lambda w, want: None
            TR.remember = lambda *a, **k: None
            P.find_text = lambda *a, **k: ([{"text": "开始页", "box": [1, 1, 8, 8], "center": [5, 5],
                                             "score": 0.91}], {"n": 1, "engine": "fake"})
            rc_p, rec_p = _resolve_ocr({"by": "ocr", "text": "开始页"})
            ok(rc_p == 0, "正例 rc=%r（应 0）" % (rc_p,))
            ok(rec_p.get("ok") is True, "正例 ok 不是 true：%r" % (rec_p.get("ok"),))
            ok(isinstance(rec_p.get("score"), (int, float)), "正例回执 score 不是数字：%r" % (rec_p.get("score"),))
            ok(rec_p.get("low_confidence") is False, "0.91 被标成低置信：%r" % (rec_p.get("low_confidence"),))
            # review-3 M10：「tier 必须等于 L3o」是锁实现细节；改成语义判 —— 字段在、且指的是 OCR 层
            ok("tier" in rec_p, "正例回执没有 tier 字段")
            ok(is_ocr_tier(rec_p.get("tier")), "正例 tier 不是 OCR 层：%r" % (rec_p.get("tier"),))

            P.find_text = lambda *a, **k: ([], {"n": 0})
            rc_n, rec_n = _resolve_ocr({"by": "ocr", "text": "屏幕上没有的字"})
            ok(rc_n == 2, "负例 rc=%r（应 2，不是 crash 也不是 0）" % (rc_n,))
            ok(rec_n.get("reason") == "no_text_match", "负例 reason=%r" % (rec_n.get("reason"),))

            P._disabled = lambda: True
            rc_d, rec_d = _resolve_ocr({"by": "ocr", "text": "开始页"})
            ok(rc_d == 3, "禁用 rc=%r（应 3）" % (rc_d,))
            ok(rec_d.get("reason") == "ocr_unavailable", "禁用 reason=%r" % (rec_d.get("reason"),))
            ok(rec_d.get("tier") in (None,) or is_ocr_tier(rec_d.get("tier")),
               "禁用时静默换层成 tier=%r" % (rec_d.get("tier"),))
            P._disabled = _dis_t

            # C1 同一口径：目标 侧缓存里没分数也必须 low_confidence
            TR.recall = lambda w, want: _trace_hit(None)
            rc_t, rec_t = _resolve_ocr({"by": "ocr", "text": "老缓存字"})
            ok(rc_t == 0 and rec_t.get("source") == "trace",
               "老缓存没走 trace：rc=%r source=%r" % (rc_t, rec_t.get("source")))
            ok(rec_t.get("low_confidence") is True, "目标 侧老缓存被标成高置信（C1 另一份实现漏了）")
            # 2026-12-12（review-2 C1）：目标 侧同一构造——0.97 但 3 处 → 拦，且与直读同结论
            TR.recall = lambda w, want: _trace_hit(0.97, n_hits=3)
            rc_t3, rec_t3 = _resolve_ocr({"by": "ocr", "text": "多处字"})
            ok(rc_t3 == 0 and rec_t3.get("source") == "trace",
               "目标 侧多处缓存没走 trace：rc=%r source=%r" % (rc_t3, rec_t3.get("source")))
            ok(rec_t3.get("n_hits") == 3, "目标 侧缓存回执丢了 n_hits：%r" % (rec_t3.get("n_hits"),))
            ok(rec_t3.get("low_confidence") is True, "目标 侧 0.97×3 处被标成高置信（C1 复现）")
            TR.recall = lambda w, want: None
            P.find_text = lambda *a, **k: ([{"text": "多处字", "box": [1, 1, 8, 8], "center": [5, 5],
                                             "score": 0.97} for _ in range(3)], {"n": 3})
            rc_t4, rec_t4 = _resolve_ocr({"by": "ocr", "text": "多处字"})
            ok(rc_t4 == 0 and rec_t4.get("low_confidence") is True,
               "目标 侧直读 0.97×3 处没拦：%r" % (rec_t4.get("low_confidence"),))
            ok(rec_t3.get("low_confidence") == rec_t4.get("low_confidence"),
               "目标 侧直读与缓存结论不一致（review-2 C1）")
            # review-3 M1/M10（目标 侧）
            TR.recall = lambda w, want: _trace_hit(0.70, n_hits=1)
            rc_t5, rec_t5 = _resolve_ocr({"by": "ocr", "text": "贴线字"})
            _why5 = (rec_t5 or {}).get("why") or ""
            ok(rc_t5 == 0 and rec_t5.get("source") == "trace" and rec_t5.get("low_confidence") is True,
               "目标 侧 0.70 单命中缓存没判低置信：%r" % (rec_t5,))
            ok(("%.2f" % S._LOW_CONF_SCORE) in _why5,
               "目标 侧缓存 why 的阈值不是真闸（%.2f）：%r" % (S._LOW_CONF_SCORE, _why5))
            ok("0.50" not in _why5, "目标 侧缓存 why 印成引擎标注线 0.50（M1 复现）：%r" % (_why5,))
            TR.recall = lambda w, want: _trace_hit(0.97, n_hits=3)
            rc_t6, rec_t6 = _resolve_ocr({"by": "ocr", "text": "多处字"})
            ok(bool(rec_t6) and any(k in ((rec_t6 or {}).get("why") or "") for k in ("处", "不知道点哪")),
               "目标 侧多处缓存的 why 没说清「认到几处」：%r" % ((rec_t6 or {}).get("why"),))
        finally:
            T.pick_window = _pw_t
            TR.recall, TR.remember = _rec_t, _rem_t
            P.find_text = _find_t

        # ---------- 7. click：低置信不让点，来源如实（review-3 M9） ----------
        case("click --name：低置信回 reason=low_confidence / source 如实写 trace / 真闸数字进 why")
        _argv_back = list(sys.argv)
        _tmod_back = S._target_mod
        try:
            class _StubTarget:
                """脊髓统 用 spec 另起模块名（spine_target）加载 目标.py，直接改 T.main 不生效；
                所以替换的是 脊髓统._target_mod 这个取模块的口子。"""

                @staticmethod
                def main(argv):
                    print(json.dumps({"ok": True, "source": "trace", "tier": "L0t",
                                      "low_confidence": True, "score": 0.70, "n_hits": 1,
                                      "at": [5, 5], "box": [1, 1, 8, 8], "text": "贴线字",
                                      "why": "低置信命中：认字最佳得分 0.700 < %.2f（把握线）"
                                              % S._LOW_CONF_SCORE}, ensure_ascii=False))
                    return 0

            # 这一条只测 click 的处理，不测解析：解析结果由桩给。
            # 低置信分支在 脊髓统.py:10562 就 return，之后的点击代码不可达，所以这里不动鼠标。
            S._target_mod = lambda: _StubTarget
            sys.argv = ["脊髓统.py", "click", "--window", "fake-win", "--name", "贴线字", "--json"]
            _rc_k, _blob_k = S.main()
            _d_k = {}
            try:
                _d_k = json.loads(_blob_k) or {}
            except Exception:
                ok(False, "click 回执不是 JSON：%r" % (str(_blob_k)[:200],))
            ok(_rc_k != 0, "低置信 click 退出码是 0（假绿）")
            ok(_d_k.get("reason") == "low_confidence",
               "click 没按低置信拦：reason=%r" % (_d_k.get("reason"),))
            ok(_d_k.get("source") == "trace",
               "缓存来的坐标把 source 写成 %r（应如实写 trace）" % (_d_k.get("source"),))
            ok(_d_k.get("resolved_from") == "trace",
               "resolved_from 不是 trace：%r" % (_d_k.get("resolved_from"),))
            ok(_d_k.get("human_required") is True, "没标 human_required：%r" % (_d_k.get("human_required"),))
            _wk = _d_k.get("why") or ""
            ok(("%.2f" % S._LOW_CONF_SCORE) in _wk, "click why 的阈值不是真闸：%r" % (_wk,))
            ok("0.50" not in _wk, "click why 印成引擎标注线 0.50（M1）：%r" % (_wk,))

            # review-6 m6：`n_hits_known` 以前只写不读（脊髓统.py:10585），所以「缺 n_hits 时
            # 收回到 0」这条口径没人守。这里真跑 脊髓统 的低置信分支、读回两个字段：
            #   桩不给 n_hits → n_hits 必须是 0（不是 null），n_hits_known 必须 False；
            #   桩给 n_hits=3 → n_hits=3、n_hits_known=True。
            class _StubNoHits:
                """ok=true 但不给 n_hits：走 _low_conf→低置信分支（10662 之后一律 return，不点鼠标）。"""

                @staticmethod
                def main(argv):
                    print(json.dumps({"ok": True, "source": "ocr", "score": 0.70,
                                      "at": [5, 5], "box": [1, 1, 8, 8], "text": "贴线字",
                                      "why": "低置信命中：认字最佳得分 0.700"},
                                     ensure_ascii=False))
                    return 0

            class _StubThreeHits:
                @staticmethod
                def main(argv):
                    print(json.dumps({"ok": True, "source": "ocr", "score": 0.70, "n_hits": 3,
                                      "at": [5, 5], "box": [1, 1, 8, 8], "text": "多处字",
                                      "why": "同一个名字认到 3 处"},
                                     ensure_ascii=False))
                    return 0

            for _stub, _want_n, _want_known, _label in ((_StubNoHits, 0, False, "桩不给 n_hits"),
                                                        (_StubThreeHits, 3, True, "桩给 3 处")):
                S._target_mod = lambda _s=_stub: _s
                sys.argv = ["脊髓统.py", "click", "--window", "fake-win",
                            "--name", "贴线字", "--json"]
                _rc_nh, _blob_nh = S.main()
                _d_nh = {}
                try:
                    _d_nh = json.loads(_blob_nh) or {}
                except Exception:
                    ok(False, "click 回执不是 JSON：%r" % (str(_blob_nh)[:200],))
                ok(_rc_nh != 0 and _d_nh.get("reason") == "low_confidence",
                   "%s 没走低置信分支：rc=%r reason=%r" % (_label, _rc_nh, _d_nh.get("reason")))
                ok(_d_nh.get("n_hits") == _want_n,
                   "%s 时 n_hits=%r（应 %r；回退成直传会变 null）" % (_label, _d_nh.get("n_hits"), _want_n))
                ok(_d_nh.get("n_hits_known") is _want_known,
                   "%s 时 n_hits_known=%r（应 %r）" % (_label, _d_nh.get("n_hits_known"), _want_known))
                note("m6 读回：%s → n_hits=%r n_hits_known=%r（脊髓统.py:10584-10585 实测）"
                     % (_label, _d_nh.get("n_hits"), _d_nh.get("n_hits_known")))
        finally:
            S._target_mod = _tmod_back
            sys.argv = _argv_back

        # ---------- 8. C1 尾行契约 + SKIP 闸不变量（review-4 C1 追加裁定；review-7 C2 改判定语义）----------
        case("尾行契约 + SKIP 闸：case 级 SKIP 不吞 PASS，整档空跑才 SKIP（伪造尾行喂真 回归.run_one()）")
        _skip_gate_checks(ok)
        _tail_contract_checks(ok)

    finally:
        # 只关本档自己拉起的 EDA；她自己在用的绝不碰
        if launched_eda and own_eda_pid and not keep_eda:
            note("关掉本档拉起的 EDA（pid=%s）" % own_eda_pid)
            subprocess.run(["taskkill", "/PID", str(own_eda_pid), "/T", "/F"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if launched_eda and not keep_eda:
            # review-7 C4：轮询到进程/窗口都为 0 为止（每 200ms 一查，上限 10s），超时判 FAIL
            # 并打残留 pid；eda_left 是**真字段**写进尾行，不再「sleep 后无条件打印关干净」。
            _dl = _wait_eda_gone()
            # review-7 M3：/T 对 Electron 的崩溃处理器/渲染进程会漏 —— 残留的**本档 own_pids**
            # 逐个 Stop-Process 兜底，再轮询一次。只杀 own_pids，绝不动别人的 lceda。
            _own = [p for p in (OWN_PIDS[0] or []) if isinstance(p, int)]
            _killed = []
            if not _dl["ok"] and _own:
                for _le in _dl["left_pids"]:
                    if _le in _own:
                        subprocess.run(["taskkill", "/PID", str(_le), "/F"],
                                       capture_output=True, text=True, encoding="utf-8",
                                       errors="replace")
                        _killed.append(_le)
                if _killed:
                    note("taskkill /T 漏掉的 own pid 已逐个强杀：%r" % (_killed,))
                    _dl = _wait_eda_gone()
            _dl["own_pids"] = _own
            _dl["launched_eda"] = True
            _dl["windows"] = len(_dl.get("left_wins") or [])
            _dl["procs"] = list(_dl.get("left_pids") or [])
            _dl["fallback_killed"] = _killed
            EDA_LEFT[0] = _dl
            ok(_dl["ok"],
               "关 EDA 超时：轮询 %d 次 / %dms 后仍残留进程 %r、残留窗口 %r（own_pids=%r）"
               % (_dl["polls"], _dl["waited_ms"], _dl["left_pids"], _dl["left_wins"], _own))
            if _dl["ok"]:
                note("EDA 关干净（轮询实测）：%d 次 / %dms 内进程 0、窗口 0（每 %dms 查一次，"
                     "tasklist 按镜像名 lceda-pro.exe + 顶层窗口列表；own_pids=%r）"
                     % (_dl["polls"], _dl["waited_ms"], EDA_POLL_MS, _own))
            else:
                note("EDA 没关干净：残留 pid=%r、残留窗口=%r（尾行 eda_left 同值）"
                     % (_dl["left_pids"], _dl["left_wins"]))
        elif launched_eda and keep_eda:
            EDA_LEFT[0] = {"ok": None, "why": "--keep-eda：本档故意留着（不做关闭断言）",
                           "left_pids": [], "left_wins": [], "waited_ms": 0,
                           "own_pids": OWN_PIDS[0], "launched_eda": True, "windows": None,
                           "procs": []}
        else:
            EDA_LEFT[0] = {"ok": None, "why": "本档没拉起 EDA（她本来就开着），不关不断言",
                           "left_pids": [], "left_wins": [], "waited_ms": 0,
                           "own_pids": [], "launched_eda": False, "windows": None,
                           "procs": []}

        # 2026-12-12（review-3 M6）：本档不再「清完再写回」她的真实缓存——全程只读写 TMP_TRACE 里的
        # 临时缓存（SPINE_TRACE_STORE 已指过去）。这里只核对真实缓存「跑前跑后一个字节没变」。
        try:
            _sha_after, _n_after = fingerprint()
            ok(_sha_after == _real_sha0,
               "跑了一趟，真实 元素缓存.json 的 sha 变了：跑前 %r → 跑后 %r" % (_real_sha0, _sha_after))
            ok(_n_after == _real_n0,
               "真实 元素缓存.json 的 items 数变了：跑前 %r → 跑后 %r" % (_real_n0, _n_after))
            note("真实缓存没被碰：跑前 sha=%r items=%r；跑后 sha=%r items=%r；本档缓存目录=%s"
                 % (_real_sha0, _real_n0, _sha_after, _n_after, TMP_TRACE))
            REAL_SHA[0] = _real_sha0
            REAL_SHA[1] = _sha_after
        except Exception as _er:
            ok(False, "核对真实缓存失败：%s: %s" % (type(_er).__name__, _er))
        # 临时目录自己清掉（review-7 M6：不是只删「自己记的那一个」——本档登记过的全删）
        # 证据目录例外：只有真出过 SKIP 才留（报告要能复核那条偏离），其余一律清掉。
        _keep_ev = bool(SKIPS) and bool(EVID_DIR[0])
        if EVID_DIR[0] and not _keep_ev:
            try:
                shutil.rmtree(EVID_DIR[0], ignore_errors=True)
            except Exception:
                pass
        _ev = EVID_DIR[0]
        _n_gone, _left = _clean_tmp_dirs()
        note("临时目录清账：删了 %d 个，仍存在 %r（本档共登记 %d 个；清单含轨迹/证据/示例工程"
             "副本/伪造尾行）" % (_n_gone, _left, _n_gone + len(_left)))
        ok(not _left, "临时目录没清干净：%r" % (_left,))
        TMP_CLEAN[0] = {"deleted": _n_gone, "left": _left}
        if _keep_ev:
            note("证据目录保留（有 SKIP 要复核）：%s" % _ev)
        elif _ev:
            note("证据目录已清 %s" % _ev)

    dur = time.time() - t_start
    tail = {"pass": FAIL == 0, "pass_n": PASS, "fail_n": FAIL,
            "cases": len(CASES), "checks": CHECKS, "sec": round(dur, 2),
            # review-4 C1：跳过意图必须让 回归 读得到——skip（拼好的理由串，和 回归 的
            # `j.get("skip")` 对齐）、skips（逐条）、skip_n（条数）三个都写，任一侧改口径都不断线。
            "skip": "；".join(SKIPS), "skips": SKIPS, "skip_n": len(SKIPS),
            "perf_p95": None, "engine": ENGINE[0],
            # review-7 C5：判据 3 的测量条件单列——窗口稳定等了多久（不计入 p95 采样）。
            "settle_ms": (SETTLE[0] or {}).get("settle_ms"),
            "settle": SETTLE[0],
            # review-7 C4：「关 EDA」的真读数（轮询后的残留 pid/窗口），不再是打印出来的结论。
            "eda_left": EDA_LEFT[0],
            # review-5 C1：「搜索」这次是怎么到屏上的，写进尾行，报告与回归都能核。
            "search_route": SEARCH_ROUTE[0],
            # 2026-12-13（债 tst-ocr-drives-live-eda-window）：把「到底往哪扇窗发过键鼠」写进尾行。
            # eda_mode=external 时 inject_sent 必须是 0；unverified 条目单列，谁都不许读成通过。
            "eda_mode": EDA_MODE[0], "own_hwnd": OWN_HWND[0],
            "own_pids": sorted(own_pids()), "inject_sent": INJECT_SENT[0],
            "inject_blocked": INJECT_BLOCKED[0],
            "unverified": UNVERIFIED, "unverified_n": len(UNVERIFIED),
            "evidence_dir": (EVID_DIR[0] if (SKIPS and EVID_DIR[0]) else None),
            "load": LOAD or None,
            "real_cache_sha": list(REAL_SHA),
            "cache_dir": TMP_TRACE,
            # review-7 M6：本档所有临时目录的清账（删了几个 / 还剩哪些），复核时先看这格
            "temp_clean": TMP_CLEAN[0],
            "notes": NOTES}
    # 2026-12-12（review-2 m1 顺手抓到的坑）：以前这里取「最后一条带 p95= 的 note」，
    # 于是 m1 加了净耗时/拆解两行之后，perf_p95 变成「净耗时 p95」甚至「子进程自报找字 p95」
    # （实测 run1 报 4.11、run3 报 1.12，端到端实际是 4.19 / 1.54）。判据是端到端，只能认
    # 以「采样 」开头那一行。
    for n in NOTES:
        if n.startswith("采样 ") and "p95=" in n:
            try:
                tail["perf_p95"] = float(n.split("p95=")[1].split("s")[0])
            except Exception:
                pass
    # 尾行自检（review-4 C1）：skip / skips / skip_n 三键都在且自洽——回归 才读得到跳过意图。
    ok(isinstance(tail.get("skip"), str), "尾行 skip 不是字符串：%r" % (tail.get("skip"),))
    ok(tail.get("skip_n") == len(tail.get("skips") or []),
       "尾行 skip_n 与 skips 条数不一致：%r vs %r" % (tail.get("skip_n"), tail.get("skips")))
    tail["pass_n"], tail["fail_n"], tail["checks"] = PASS, FAIL, CHECKS
    tail["pass"] = FAIL == 0
    print("\nchecks=%d pass=%d fail=%d cases=%d %.2fs" % (CHECKS, PASS, FAIL, len(CASES), dur))
    print(json.dumps(tail, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
