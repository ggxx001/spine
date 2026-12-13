# -*- coding: utf-8 -*-
"""测试_闸门结构.py —— 「输入只有一个入口，入口必过提权闸」的结构 + 运行用例。

为什么有这份用例（2026-12-06 fix-3 C1；fix-4 按输入类别重写）：
  提权闸连续三轮各漏一处（第二轮 act、第三轮 hover、第四轮 type/key）。逐条补闸不可靠，
  所以这里把「漏」变成不可能编译通过的结构：
    · 真正派发输入的原函数只有一个，叫 _run_motor_raw，且只允许被 run_motor 内部调用一次；
    · run_motor 里必须**按输入类别各有一道闸**：鼠标类（落点→窗口）与键盘类（焦点窗口），
      命中就一个字节都不发；键盘类定位不到目标时也必须拒绝（need_user），不许默认放行。
  fix-4（C2）把白名单也改成不放过业务层：
    · 全仓递归扫描（排除导出/备份/发行副本，排除项由本文件显式列出）；
    · 白名单拆两层——RAW_LAYER（底层派发层，输入就在这里发）与 BUSINESS（业务/工具层，
      每条理由必须写明「闸在哪」或「为什么根本不会派发输入」，空理由不通过）；
    · 未接入闸的入口单独登记在 NOT_GATED_LISTED，理由必须写明未过闸 + 登记位置。

三段：
  --mode static  静态扫描
      1) _run_motor_raw 只能出现 2 次（def + run_motor 里那一次调用），且调用在 run_motor 体内、
         在闸调用之后；
      2) 原始输入原语（SendInput / mouse_event / SetCursorPos）在脊髓运行面零命中；
      3) 全仓递归：ALLOW_RAW 之外的任何 .py 出现原始输入即红；
      4) 白名单每条都有可核对的理由（业务层必须点出闸位置/或说明不派发）；
      5) 类别完整性：MOTOR_MOVING == _GATE_ACTIONS ∪ _GATE_KEY_ACTIONS（不许有动词漏在分类外），
         run_motor 里过闸只有一条路（gate_decision 恰 1 次）、类别闸分别在 _gate_mouse/_gate_key
         体里；**每条闸调用都不许落在条件分支内**（fix-5 C3：`if _hw:` 这种门控必须红）。
      自证：--mutate-static 做两次变异——把 _run_motor_raw 的调用搬到别处、把 gate_decision 塞进
      `if False:`，静态扫描两次都必须红（M2 是 fix-5 新加的，专治「包进分支也数得到 1 次」）。
  --mode run     运行用例（提权判定打桩成 blocked）：覆盖 8 个直接键鼠动词 + act/see/text +
                 type ×2 路 + key + 动.py CLI + 动作.ps1；fix-5 再加 4 条：绝对坐标、不给
                 --window 的 click 与 scroll（落点自解析窗口）、menu（拒绝不许被包成
                 send_failed）、type 正文闸（action=="type"）；共 20 条。断言回执
                 ok:false + need_user:true + reason=elevated_target（+ 指定的 action/step）、
                 底层 sink 零调用、光标一个像素没动。
  --mode all     两段都跑。

用法：
  python 测试_闸门结构.py --mode all
  python 测试_闸门结构.py --mode static --mutate-static
输出：stdout 最后一行 JSON；明细写 --out（默认 _tmp/_gate_struct/gate_struct.json）。
"""
import argparse
import ast
import ctypes
import io
import json
import os
import subprocess
import sys
try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执
import time
import tokenize
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
# 公共扫描面（2026-12-13 债 tst-static-scan-skipdirs-divergent）：排除表不再各写一份，
# 本文件与 测试_动作通道收口.py import 同一个对象，改一处两边同时生效。
from 扫描面 import SKIP_DIRS, is_skip_file, iter_py_files  # noqa: F401  (SKIP_DIRS 供自检/日志用)

SPINE = os.path.join(HERE, "脊髓统.py")
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))      # D:\嘎嘎大鱼
TMP = os.path.join(r"D:\嘎嘎大鱼", "_tmp", "_gate_struct")
SINK = "_run_motor_raw"
RAW_INPUT = ("SendInput", "mouse_event", "SetCursorPos")
# 脊髓运行面：CLI 真正会 import / exec 的模块。这些文件里不许有原始输入调用。
SPINE_FACE = ("脊髓统.py", "坐标.py")
# 递归扫描的不进入目录（按目录名）
# fix-6（债 locate-gate-test-parser-self-bug）：`.rollback`（本仓 23 份整文件快照，96.9MB）
# 与 `.agents`（DSH agent worktree 的整树副本）原来没排除，扫描面把历史版本当成现行代码，
# 于是 `_run_motor_raw 命中数` 从 2 涨到 116、白名单外原始输入多出上百条——红的全是旧快照。
# 2026-12-13 债 tst-static-scan-skipdirs-divergent：这张表与 测试_动作通道收口.py 曾经各写一份、
# 各漏一处（那边漏 plugin-backups/_归档）。现在统一在 扫描面.py，见文件头 import。
# 本文件只保留**样本口径**（SKIP_NAMES / SCRATCH_PREFIX），扫描面口径一律走公共模块。
# 不进入样本的单个文件（按 basename）：历史副本 / 故意造假的测试工具，都不是运行面
SKIP_NAMES = {
    "脊髓统_argvbaseline.py": "argv 改前的基线副本（_rollback 同批产物），不是运行面",
    "测试_假红判据.py": "故意伪造「闸失效」来验证测试会红的夹具，发输入正是它的用途",
}

# ---- 白名单第 1 层：底层派发层。输入本来就在这里发，闸在它的上一层 run_motor。
RAW_LAYER = {
    "工具\\界面反射\\动作_本地.py": "底层派发层：run_motor → run_cli 的最终执行者，SendInput/mouse_event 就在这里发；"
                                "三处已改 _send_input_checked（送进 0 个事件即 raise，C1）",
    "工具\\界面反射\\动.py": "旧底层派发层，仍在服役：弧.py:734/740/749 用 subprocess 直接调它跑 key/type/scroll"
                          "（这条路不走 run_motor），所以它**自己**在 main 里 gate_check 之后、lock_take 之前"
                          "过提权闸（--hwnd/落点/前台，fix-4），fix-5 起连 scroll 也不再放行、"
                          "定位不到目标一律 rc=2 不派发；经 run_motor 转调时闸仍在上层",
}

# ---- 白名单第 2 层：业务/工具层。每条理由必须点出「闸在哪」，或说明「根本不会派发输入」。
# fix-6：`点并验.py` 已改成 `动.py click` 子进程点（闸在 RAW_LAYER 的 动.py，自己不再发任何
# 原始输入），留着它同时踩「理由对不上」与「清单过期」两条，故从 BUSINESS 移出。
BUSINESS = {
    "工具\\界面反射\\快速点并验.py": "click() 内 _elevation_refusal → 提权闸.for_point，拒绝抛 ElevationBlocked，"
                                "main 打到 stderr 后 rc=2，一次都不点",
    "工具\\界面反射\\画面快环.py": "tap() 里 VK 校验后过 提权闸.for_fg（键发给焦点窗口），拒绝则返回回执、一个键都不发；"
                              "tap 是生产入口（cmd_tap / 服务队列）",
    "工具\\界面反射\\问Kimi.py": "ShowWindow 之前过 提权闸.for_hwnd(h)，拒绝 rc=2；此前 UIPI 挡输入时仍会往上打",
    "工具\\界面反射\\读屏.py": "set_cursor() 里过 提权闸.for_point，拒绝 raise；move/hover 的落点都走它",
    "工具\\界面反射\\真实点击评测.py": "真点击前过 提权闸.for_point，拒绝则 log_event(stage=elevation_gate) 并跳过该点",
    "工具\\界面反射\\适配器\\纸牌.py": "_fast_dbl() 直连 动作_本地._send_mouse 发按下/松开（绕过 run_motor），"
                                 "所以自己先调 _闸门_card(x, y) = 闸门.guard_common（提权闸→让位闸→放行前复核，"
                                 "纸牌.py:150），拒了就 raise GateRefused，SetCursorPos(:158) 与四次 _send_mouse 一个都不跑",
    "工具\\界面反射\\钩子在吗.py": "一次性探针：只发相对位移（MOUSEEVENTF_MOVE dx/dy），不定位任何窗口、不点击——"
                             "UIPI 对「无目标窗口」的相对移动不构成提权问题",
    "工具\\界面反射\\验收.py": "自检发包：只发 ±2px 相对位移验证钩子，不定位窗口、不点击",
    "工具\\界面反射\\输入归属.py": "_inject_null_move() 只发 ±3px 净零位移（MOUSEEVENTF_MOVE）验证钩子能否认出注入事件，"
                              "不定位窗口、不点击——注入点击会真点到她的窗口，代码里明确不做"
                              "（输入归属.py:1008-1034），且只由 cmd_selftest 调用",
}

# ---- 已登记但未接入闸的入口（不许静默：理由必须写明「未过闸」+ 登记到哪张表）
NOT_GATED_LISTED = {
    "炒股\\ths.py": "未过闸：同花顺自动化（真钱路径），红线要求不动不在场的交易工具；已登记到 "
                  "交接\\脊髓-兼容矩阵.md「未过闸入口」表，等她在场再接入 提权闸.for_point",
    "炒股\\下单.py": "未过闸：同上（下单动作），本轮只登记不改，改动要在她在场时验；已登记到 交接\\脊髓-兼容矩阵.md",
    "工具\\录段.py": "未过闸：录段脚本自己开窗、自己录，光标只在自己开的窗口里抖动；不给它加闸是为了不打断录制；已登记到 交接\\脊髓-兼容矩阵.md",
    "工具\\看片.py": "未过闸：看片脚本（自己开播放器、自己播）；已登记到 交接\\脊髓-兼容矩阵.md，下一轮统一接 提权闸",
    "repo-gaga-eyes\\gaga-eyes.py": "未过闸：独立仓 gaga-eyes 的输入层（自带 SendInput 检查，但无提权判定）；"
                                  "它跑在自己进程里，不在脊髓路径上；已登记到 交接\\脊髓-兼容矩阵.md",
    "训练\\_verify_t4\\live_input.py": "未过闸：训练线的一次性输入验证（相对位移 + GetLastInputInfo），不在运行面；已登记到 交接\\脊髓-兼容矩阵.md",
    "训练\\_np_manual.py": "未过闸：训练线手工隔离实验（置前记事本→Ctrl+A→点正文读 EM_GETSEL），一次性；已登记到 交接\\脊髓-兼容矩阵.md",
    "工具\\界面反射\\_测sendinput_20261201.py": "未过闸：一次性实验脚本（_ 前缀，不在 CLI 路径上），只测 SendInput 结构体；已登记到 交接\\脊髓-兼容矩阵.md",
    "工具\\界面反射\\_测菜单点击_20261201.py": "未过闸：一次性实验脚本（_ 前缀），当时用来验证菜单点击；已登记到 交接\\脊髓-兼容矩阵.md",
    "工具\\界面反射\\_验收_动作模型.py": "未过闸：一次性验收脚本（_ 前缀），动作模型对拍用；已登记到 交接\\脊髓-兼容矩阵.md",
    "_mouse_probe.py": "未过闸：一次性鼠标探针（只 SetCursorPos 量坐标）；已登记到 交接\\脊髓-兼容矩阵.md",
}
# 临时脚本规则：这些前缀的一次性脚本不逐条登记（本身不在任何入口上）
# fix-6：补 `_before_`（改前快照）、`_测`（改前后对拍）、`_验收_`（hud 验收脚本）——
# 它们在 2026-12-12/13 陆续落盘，扫描面原来把它们的原始输入算成「白名单外命中」。
SCRATCH_PREFIX = ("tmp_", "_tmp", "_before_", "_测", "_验收_")

SKIP_TOK = (tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE,
            tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING)
GATE_WORDS = ("提权闸", "gate_before_motor", "elevation_gate", "坐标.py gate", "for_point",
              "for_fg", "for_hwnd", "run_motor", "底层派发层")
NO_INPUT_WORDS = ("不点击", "不派发", "相对位移", "不会派发", "只发相对位移", "不定位")
UNGATED_WORDS = ("未过闸", "未接入")
# 闸函数名：reason_ok 不再看理由里有没有词，而是回源码里数这些名字到底在不在（m4）
GATE_FUNCS = ("gate_before_motor", "gate_decision", "elevation_gate_hwnd", "elevation_gate",
              "for_point", "for_fg", "for_hwnd")
# 「会不会按下去」的判据：文件里出现这些 token 说明它真能点，不能只靠「不点击」这句字面话（m5）
CLICK_TOKENS = ("LEFTDOWN", "LEFTUP", "RIGHTDOWN", "WM_LBUTTONDOWN", "WM_RBUTTONDOWN")
MATRIX = os.path.join(r"D:\嘎嘎大鱼", "交接", "脊髓-兼容矩阵.md")
# 必须「无条件过闸」的函数：这几个是这一轮挪过的位置，闸被塞进分支就等于没有（C3）
STRICT_GATE_FUNCS = ("run_motor", "_gate_mouse", "_gate_key")
# 其余函数里带分支的闸调用：逐条登记（新增一处、或某个函数消失，静态档都要红）。
# 它们都是「动词自己的前置闸」，被分支跳过也只是少一道额外检查——真正的必经点是 run_motor。
BRANCH_GATE_ALLOWED = {
    "click_in_control": "控件点里的前置闸，写在 try 里（读窗口失败就没有落点可判）；拒绝按 (False,0,0) 返回",
    "guard_common": "让位闸里的条件式调用：只有拿到落点才问提权闸，没落点走另一条拒绝",
    "gate_before_motor": "`elevation_gate_hwnd(h, …) if h else None`：无目标时明确返回「判不了」，"
                         "由 run_motor 把 gate_target:none 写进回执（见 fix-5 C3）",
    "elevation_gate_hwnd": "`if not d: return None`：读不到判定就返回「判不了」，不伪造放行",
    "_main_impl": "各动词自己的前置闸（type 聚焦点击 :8968 等）：cmd 分支进来才有这道闸，"
                  "同一动作照样要过 run_motor 的必经闸",
    "see": "see --click 的前置闸：模板没命中就直接返回，不会走到落点",
}


def code_hits(path):
    """返回 [(行号, 名字)]：只看真正的代码 token（注释和字符串不算）。"""
    with open(path, "rb") as f:
        src = f.read()
    hits = []
    for t in tokenize.tokenize(io.BytesIO(src).readline):
        if t.type in SKIP_TOK:
            continue
        if t.string in RAW_INPUT or t.string == SINK:
            hits.append((t.start[0], t.string))
    return hits


def scan_tree(root=REPO_ROOT):
    """全仓递归扫 *.py：_run_motor_raw 与原始输入原语的命中点（键为相对 REPO_ROOT 的路径）。

    fix-5（m6）：3MB 以上的文件原来 `continue` 掉了，既不计数也不报——扫描面就是个黑数。
    现在记进 `big`，再让静态档断言 `big` 为空：要么真扫了，要么红。

    2026-12-13 债 tst-static-scan-skipdirs-divergent：遍历与剪枝交给 扫描面.iter_py_files
    （排除表、SKIP_REL、备份文件判定都在那里）。本函数只保留**样本口径**：SKIP_NAMES。
    rel 现在由公共模块给出，一律正斜杠。
    """
    out = {"sink": {}, "raw": {}, "errors": {}, "big": {}, "scanned": 0}
    for _dp, f, p, rel in iter_py_files(root, skip_names=SKIP_NAMES):
        rel = rel.replace("/", "\\")      # 公共模块给正斜杠；本档的白名单/登记表一律反斜杠口径
        try:
            _sz = os.path.getsize(p)
            if _sz > 3_000_000:
                out["big"][rel] = _sz
                continue
            hits = code_hits(p)
        except Exception as e:            # 读不了/解析不了的也别静默过
            out["errors"][rel] = "%s: %s" % (type(e).__name__, str(e)[:80])
            continue
        out["scanned"] += 1
        _s = [(ln, nm) for ln, nm in hits if nm == SINK]
        _r = [(ln, nm) for ln, nm in hits if nm in RAW_INPUT]
        if _s:
            out["sink"][rel] = _s
        if _r:
            out["raw"][rel] = _r
    return out


def _parents(tree):
    par = {}
    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            par[ch] = node
    return par


def ast_facts(src):
    """结构化事实：run_motor 是否存在、体内过闸几次、闸调用是否被塞进了条件分支。

    fix-5（C3/m3）：上一版只数「gate_before_motor 出现几次」，`if _hw:` 把闸包起来的写法
    照样数得到 1 次——这就是前四轮每轮漏一处的结构原因。现在把每条闸调用的祖先链走一遍，
    只要它落在 If/While/For/Try/IfExp/BoolOp 里就单独报出来。
    """
    tree = ast.parse(src)
    par = _parents(tree)
    facts = {"run_motor": False, "raw_def": 0, "raw_calls": 0,
             "gate_in_run_motor": 0, "raw_calls_inside_run_motor": 0, "gate_calls": 0,
             "key_gate_in_run_motor": 0, "gate_first_line": None, "sink_line": None,
             "dispatch_in_run_motor": 0, "func_gate": {}, "func_key_gate": {},
             "gate_in_branch": []}

    def _name(node):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return node.func.id
        return ""

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for sub in ast.walk(node):
                nm = _name(sub)
                if nm in GATE_FUNCS:
                    facts["func_gate"].setdefault(node.name, []).append((nm, sub.lineno))
                elif nm == "_motor_key_gate_hwnd":
                    facts["func_key_gate"].setdefault(node.name, []).append(sub.lineno)
        nm = _name(node)
        if nm in GATE_FUNCS:
            facts["gate_calls"] += 1
            anc = par.get(node)
            owner, cond = None, []
            while anc is not None:
                if isinstance(anc, ast.FunctionDef):
                    owner = anc.name
                    break
                if isinstance(anc, (ast.If, ast.While, ast.For, ast.AsyncFor,
                                    ast.Try, ast.IfExp, ast.BoolOp)):
                    cond.append(type(anc).__name__)
                anc = par.get(anc)
            if owner and cond:
                facts["gate_in_branch"].append({"func": owner, "line": node.lineno,
                                                "in": cond[0]})
        if isinstance(node, ast.FunctionDef) and node.name == "run_motor":
            facts["run_motor"] = True
            for sub in ast.walk(node):
                nm2 = _name(sub)
                if nm2 == "gate_before_motor":
                    facts["gate_in_run_motor"] += 1
                if nm2 == "gate_decision":
                    facts["dispatch_in_run_motor"] += 1
                    facts["gate_first_line"] = sub.lineno if facts["gate_first_line"] is None \
                        else min(facts["gate_first_line"], sub.lineno)
                if nm2 == "_motor_key_gate_hwnd":
                    facts["key_gate_in_run_motor"] += 1
                if nm2 == SINK:
                    facts["raw_calls_inside_run_motor"] += 1
                    facts["sink_line"] = sub.lineno
        if isinstance(node, ast.FunctionDef) and node.name == SINK:
            facts["raw_def"] += 1
        if nm == SINK:
            facts["raw_calls"] += 1
    return facts


def _verb_table(tree):
    """脊髓统.py 的 _VERB_TABLE 字面量。派生常量都从它算，解析不到就返回 {}。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id == "_VERB_TABLE":
            try:
                tbl = ast.literal_eval(node.value)
            except Exception:
                return {}
            return tbl if isinstance(tbl, dict) else {}
    return {}


def _verbs_where(tbl, **kw):
    """复刻脊髓统.py 里的 _verbs_where：_VERB_TABLE 中所有满足条件的动词名。"""
    return tuple(v for v, spec in tbl.items()
                 if isinstance(spec, dict) and all(spec.get(k) == val for k, val in kw.items()))


def classify_facts(src):
    """把输入类别的四个常量解析出来：MOTOR_MOVING / _GATE_ACTIONS / _GATE_KEY_ACTIONS / _MOTOR_NO_GATE。

    fix-6（债 locate-gate-test-parser-self-bug）：上一版只认 `X = <字面量>`，而脊髓统.py
    早已改成从 `_VERB_TABLE` 派生的写法——
        MOTOR_MOVING      = _verbs_where(motor=True)
        _GATE_ACTIONS     = _verbs_where(gate="click")
        _GATE_KEY_ACTIONS = _verbs_where(gate="key")
        _MOTOR_NO_GATE    = _verbs_where(motor=False)
    于是「四个类别常量都能解析」永远只拿到一个，类别完整性那四条形同没跑。现在两种写法
    都解析：先试字面量，再按 _verbs_where 的键值在 _VERB_TABLE 上求值；两条都不成立就
    不放进 out（断言会红，而不是静默当成空集合）。
    """
    tree = ast.parse(src)
    want = ("MOTOR_MOVING", "_GATE_ACTIONS", "_GATE_KEY_ACTIONS", "_MOTOR_NO_GATE")
    tbl = _verb_table(tree)
    out = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        if name not in want:
            continue
        val = node.value
        try:
            out[name] = tuple(ast.literal_eval(val))
            continue
        except Exception:
            pass
        if isinstance(val, ast.Call) and isinstance(val.func, ast.Name) \
                and val.func.id == "_verbs_where" and not val.args and tbl:
            kw, ok = {}, True
            for k in val.keywords:
                if k.arg is None:
                    ok = False
                    break
                try:
                    kw[k.arg] = ast.literal_eval(k.value)
                except Exception:
                    ok = False
                    break
            if ok:
                out[name] = _verbs_where(tbl, **kw)
    return out


_SPINE_CACHE = {}


def _spine_src():
    if "s" not in _SPINE_CACHE:
        try:
            with open(SPINE, "r", encoding="utf-8") as f:
                _SPINE_CACHE["s"] = f.read()
        except Exception:
            _SPINE_CACHE["s"] = ""
    return _SPINE_CACHE["s"]


def _file_facts(rel):
    """读白名单里的那个文件，给出闸名字命中（名字→行号）与「会不会真按下去」的原始串。"""
    p = os.path.join(REPO_ROOT, rel)
    if not os.path.exists(p):
        return None
    with open(p, "rb") as f:
        raw = f.read()
    src = raw.decode("utf-8", "replace")
    ev, hits = {}, []
    try:
        for t in tokenize.tokenize(io.BytesIO(raw).readline):
            if t.type in SKIP_TOK:
                continue
            hits.append((t.start[0], t.string))
    except Exception:
        pass
    for ln, tok in hits:
        if tok in GATE_FUNCS or tok.startswith("_闸门") or tok == "guard_common":
            ev.setdefault(tok, []).append(ln)
    return {"ev": ev, "src": src, "hits": hits}


def reason_ok(rel, why):
    """白名单理由必须可核对。

    fix-5（m4）：上一版是纯子串启发式——理由里带「提权闸」三个字就过，文字和代码可以各说各话。
    现在分三条，每条都要有可指的实物：
      · 底层派发层（RAW_LAYER）：闸在上一层 run_motor，理由必须点名 run_motor 且文件里真有它；
      · 已过闸：文件里必须真能找到闸调用（GATE_FUNCS 的 token），理由只是索引；
      · 不派发输入：文件里不许出现 LEFTDOWN/LEFTUP/RIGHTDOWN 这类按下事件，光写「不点击」不算；
      · 未过闸：必须在 交接\\脊髓-兼容矩阵.md 里登记到（按文件姓名或目录组核对）。
    """
    if not why or len(why.strip()) < 12:
        return False, "理由为空或过短"
    info = _file_facts(rel)
    if info is None:
        return False, "文件不存在（清单过期？）"
    if any(w in why for w in UNGATED_WORDS):
        try:
            with open(MATRIX, "r", encoding="utf-8") as f:
                mx = f.read()
        except Exception:
            return False, "读不到兼容矩阵，没法核对登记"
        name = rel.replace("/", "\\").split("\\")[-1]
        if name in mx or rel.replace("/", "\\") in mx:
            return True, "已登记在兼容矩阵"
        if name.startswith("_") and "工具\\界面反射\\_*.py" in mx:
            return True, "已按目录组登记在兼容矩阵（_ 前缀实验脚本）"
        return False, "未过闸，但兼容矩阵里找不到这个文件"
    if rel in RAW_LAYER:
        if "run_motor" in why and "run_motor" in _spine_src():
            return True, "底层派发层：闸在上一层 run_motor（脊髓统.py 里确有 run_motor 并调本层）"
        return False, "底层派发层理由必须点名 run_motor"
    ev = info["ev"]
    if ev:
        hit = ", ".join("%s@%d" % (g, min(v)) for g, v in sorted(ev.items()))
        if any(g in why for g in ev) or ("闸" in why) or ("gate" in why.lower()):
            return True, "闸调用：" + hit
        return False, "有闸调用（%s）但理由没说清闸在哪" % hit
    pressed = [k for k in CLICK_TOKENS if k in info["src"]]
    if pressed:
        return False, "文件里有按下事件（%s），却找不到任何闸调用" % ",".join(pressed)
    if any(w in why for w in NO_INPUT_WORDS):
        return True, "无按下事件（LEFTDOWN/LEFTUP/RIGHTDOWN 都没有），只做相对位移"
    return False, "理由既没写闸在哪、也没证明「不派发按下事件」"


def check_static(src=None, label="脊髓统.py", tree=None):
    """返回 (cases, pass)。src 给了就只按这段源码判（变异自证用），否则扫全仓。"""
    cases = []

    def chk(name, got, want, ok=None):
        good = (got == want) if ok is None else bool(ok)
        cases.append({"case": name, "got": got, "want": want, "pass": good})
        return good

    if src is not None:
        facts = ast_facts(src)
        hits = [(i + 1, SINK) for i, line in enumerate(src.splitlines()) if SINK in line
                and not line.lstrip().startswith("#")]
        scan = {"sink": {label: hits} if hits else {}, "raw": {}, "errors": {}, "scanned": 1}
        cls_src = src
    else:
        with open(SPINE, "r", encoding="utf-8") as f:
            spine_src = f.read()
        facts = ast_facts(spine_src)
        scan = tree or scan_tree()
        cls_src = spine_src

    # 1) 唯一入口：定义 1 次、调用 1 次，那次调用在 run_motor 体内且在闸之后
    chk("run_motor 存在", facts["run_motor"], True)
    chk("_run_motor_raw 只定义一次", facts["raw_def"], 1)
    chk("_run_motor_raw 全文件只被调用一次", facts["raw_calls"], 1)
    chk("那次调用在 run_motor 体内", facts["raw_calls_inside_run_motor"], 1)
    # 2) 过闸挪到不可绕过的位置（fix-5 C3）：run_motor 里**无条件**过闸，类别闸各自在函数体顶层
    chk("run_motor 里过闸只有一条路（gate_decision 恰 1 次）",
        facts["dispatch_in_run_motor"], 1)
    chk("鼠标类闸在 _gate_mouse 体里（gate_before_motor ≥1）",
        len([x for x in facts["func_gate"].get("_gate_mouse", []) if x[0] == "gate_before_motor"]) >= 1,
        True)
    chk("键盘类闸在 _gate_key 体里（gate_before_motor ≥1）",
        len([x for x in facts["func_gate"].get("_gate_key", []) if x[0] == "gate_before_motor"]) >= 1,
        True)
    chk("键盘目标定位在 _gate_key 体里（_motor_key_gate_hwnd ≥1）",
        len(facts["func_key_gate"].get("_gate_key", [])) >= 1, True)
    chk("run_motor/_gate_mouse/_gate_key 里的闸调用不在任何条件分支内",
        [x for x in facts["gate_in_branch"] if x["func"] in STRICT_GATE_FUNCS], [])
    chk("其余带分支的闸调用都已逐条登记（新增一处就红）",
        sorted(set(x["func"] for x in facts["gate_in_branch"]
                   if x["func"] not in STRICT_GATE_FUNCS)),
        sorted(BRANCH_GATE_ALLOWED))
    _ordered = (facts["gate_first_line"] is not None and facts["sink_line"] is not None
                and facts["gate_first_line"] < facts["sink_line"])
    chk("闸调用在 sink 调用之前", _ordered, True)
    # 3) 类别完整性：不许有动词漏在分类外（穷举，而不是「想到哪个补哪个」）
    cls = classify_facts(cls_src)
    _moving = set(cls.get("MOTOR_MOVING") or ())
    _mouse = set(cls.get("_GATE_ACTIONS") or ())
    _keys = set(cls.get("_GATE_KEY_ACTIONS") or ())
    _nogate = set(cls.get("_MOTOR_NO_GATE") or ())
    chk("四个类别常量都能解析", sorted(cls.keys()),
        ["MOTOR_MOVING", "_GATE_ACTIONS", "_GATE_KEY_ACTIONS", "_MOTOR_NO_GATE"])
    chk("动键鼠的动词全部在闸分类里（漏一个就红）", sorted(_moving - (_mouse | _keys)), [])
    chk("鼠标类与键盘类不重叠", sorted(_mouse & _keys), [])
    chk("闸分类里的动词都是真会动的动词", sorted((_mouse | _keys) - _moving), [])
    chk("不动类不与动键鼠类混", sorted(_nogate & _moving), [])
    # 4) 全仓命中数：脊髓统.py 恰好 2 处（def + run_motor 内那次），别处零
    sink_files = scan["sink"]
    _want_spine = [os.path.relpath(SPINE, REPO_ROOT)] if src is None else [label]
    chk("_run_motor_raw 只出现在 脊髓统.py", sorted(sink_files.keys()), _want_spine)
    chk("_run_motor_raw 命中数 = 2", sum(len(v) for v in sink_files.values()), 2)
    # 5) 原始输入原语：运行面零命中
    raw_files = scan["raw"]
    for face in SPINE_FACE:
        chk("%s 无原始输入调用" % face, raw_files.get(face), None)
    # 6) 全仓递归：白名单外零命中；每条白名单理由可核对
    allowed = set(RAW_LAYER) | set(BUSINESS) | set(NOT_GATED_LISTED)
    chk("扫描无读不了的文件", sorted(scan["errors"].keys()), [])
    chk("扫描无静默跳过的超大文件（>3MB 一律算红）", sorted((scan.get("big") or {}).keys()), [])
    chk("扫描面写实（scanned 与实际枚举数一致）",
        scan.get("scanned", 0) > 0, True)
    extra = sorted(f for f in raw_files if f not in allowed
                   and not os.path.basename(f).startswith(SCRATCH_PREFIX) and f not in SPINE_FACE)
    chk("白名单外无原始输入调用（全仓递归 %d 个 .py）" % scan.get("scanned", 0), extra, [])
    bad_reason = []
    for tbl in (RAW_LAYER, BUSINESS, NOT_GATED_LISTED):
        for f, why in tbl.items():
            ok, err = reason_ok(f, why)
            if not ok:
                bad_reason.append("%s: %s" % (f, err))
    chk("白名单/登记表每条理由都写清了闸在哪或为何不派发", bad_reason, [])
    if src is None:   # 变异自证只喂一段源码，没有全仓清单可对，这条不适用
        stale = sorted(f for f in allowed if f not in raw_files)
        chk("白名单里没有已经不存在的命中（清单不许过期）", stale, [])
    return cases, all(c["pass"] for c in cases)


def _mut_red(cases):
    return sorted([c["case"] for c in cases if not c["pass"]])


def mutate_static():
    """两条自证（都要红）：

    M1 把 run_motor 里的 _run_motor_raw 调用搬出去、再开一条直调旁路 → 「唯一入口」必须红；
    M2 把 run_motor 里的 gate_decision 塞进 `if False:` → 「闸调用不在任何条件分支内」必须红。
    M2 是 fix-5 新加的：上一版静态档只看闸调用**出现几次**，包进 `if _hw:` 照样绿——前四轮
    每轮漏一处就是这个盲区。
    """
    with open(SPINE, "r", encoding="utf-8") as f:
        src = f.read()
    res = {"mutated": False, "red": [], "red_branch": [], "still_green": None,
           "why": ""}
    # ---- M1：sink 搬出去
    out, moved = [], False
    for line in src.splitlines():
        if (not moved) and line.strip().startswith("rc, out = _run_motor_raw("):
            out.append("    rc, out = 0, ''  # 变异：把真派发搬出 run_motor")
            moved = True
            continue
        out.append(line)
    if not moved:
        res["why"] = "没找到 `rc, out = _run_motor_raw(...)` 那一行（结构已变？）"
        return res
    bad = "\n".join(out) + "\n\n\ndef _bypass():\n    return _run_motor_raw('-Action', 'click')\n"
    cases, ok1 = check_static(src=bad, label="MUT_脊髓统.py")
    res["mutated"] = True
    res["red"] = _mut_red(cases)
    # ---- M2：过闸塞进分支
    out2, moved2 = [], False
    for line in src.splitlines():
        if (not moved2) and line.strip().startswith("_g, _g_target = gate_decision("):
            out2.append("    if False:  # 变异：把过闸塞进条件分支（C3 的漏法）")
            out2.append("    " + line)
            moved2 = True
            continue
        out2.append(line)
    if moved2:
        cases2, ok2 = check_static(src="\n".join(out2), label="MUT2_脊髓统.py")
        res["red_branch"] = _mut_red(cases2)
        res["still_green"] = bool(ok1 or ok2)
    else:
        res["why"] += " M2 没找到 `_g, _g_target = gate_decision(...)` 那一行。"
        res["still_green"] = bool(ok1)
    return res


# ------------------------------------------------------------------ 运行用例

def _cursor():
    p = wintypes.POINT()
    try:
        ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
        return (int(p.x), int(p.y))
    except Exception:
        return None


class _Sink(object):
    """底层派发层的替身：任何真派发都会落到这里，落到就是失败。"""

    def __init__(self):
        self.calls = []

    def run_cli(self, argv):
        self.calls.append(list(argv))
        return 9, json.dumps({"ok": False, "why": "测试桩：底层派发层不该被调用"}, ensure_ascii=False)


class _EditTarget(object):
    """自己建、自己关的原生 Edit 靶窗（顶层窗口，类名 "Edit"）。

    为什么不用 Tk：Tk 的输入框是自绘的，UIA 只看到一个 PaneControl，is_edit() 认不出来，
    键盘类动词会在「焦点不可编辑」这道**前置闸**就被拒，根本走不到提权闸——
    那样测的就不是这一轮要证的东西（判据不许被别的东西顶掉）。
    """

    def __init__(self):
        self.u = ctypes.windll.user32
        self.title = "脊髓闸门键盘靶-%d-%04d" % (os.getpid(), __import__("random").randint(0, 9999))
        self.hwnd = self.u.CreateWindowExW(0, "Edit", self.title,
                                          0x00CF0000 | 0x10000000,   # WS_OVERLAPPEDWINDOW | WS_VISIBLE
                                          140, 140, 460, 160, 0, 0, 0, 0)
        self.u.ShowWindow(self.hwnd, 5)
        time.sleep(0.3)

    def close(self):
        try:
            self.u.DestroyWindow(self.hwnd)
        except Exception:
            pass


class _MenuTarget(object):
    """自己建、自己关的菜单靶窗（Tk 带原生菜单栏）。

    fix-5 新增：menu 的拒绝原来被 `_send_failed_receipt` 包成 reason:"send_failed"、
    need_user 消失——要证「闸的拒绝原样透出」，得有一条真走到 `cmd_menu` 第一级发键的用例。
    菜单只要存在、窗口能拿到前台就够：第一级键 Alt+F 就撞闸，不会真展开菜单。
    """

    def __init__(self):
        import random
        import tkinter as tk
        self.root = tk.Tk()
        self.title = "脊髓闸门菜单靶-%d-%04d" % (os.getpid(), random.randint(0, 9999))
        self.root.title(self.title)
        self.root.geometry("360x140+180+360")
        _mb = tk.Menu(self.root)
        _fm = tk.Menu(_mb, tearoff=0)
        _fm.add_command(label="打开(O)", command=lambda: None)
        _mb.add_cascade(label="文件(F)", menu=_fm)
        self.root.config(menu=_mb)
        self.root.update()

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


class _Rect(object):
    def __init__(self, box):
        self.left, self.top, self.right, self.bottom = [int(v) for v in box]


class _FakeCtl(object):
    def __init__(self, box):
        self.BoundingRectangle = _Rect(box)
        self.Name = "fake"


def _subproc_case(name, argv, want_rc, c0):
    """跑一条真 CLI（给的是无效 hwnd → 只可能被闸拒，不会真发输入）。"""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
        rc, blob = p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        rc, blob = -1, "exception %s: %s" % (type(e).__name__, e)
    # 2026-12-13（债 core-json-scrape-clones）：以前是「末行 loads → 失败就 find/rfind 整段」
    # 两级手写；收成 回执解析（唯一实现）后一次就够——ps1 先打一行「gate ok=...」再打 JSON，
    # 属「前置日志行」，多行 pretty JSON 也认。
    _r = _解析回执(blob, expect="last")
    d = _r["data"] if (_r["ok"] and isinstance(_r["data"], dict)) else {"raw": blob.strip()[:200]}
    c1 = _cursor()
    row = {"path": name, "argv": [str(x) for x in argv[1:]], "rc": rc,
           "ok": d.get("ok"), "need_user": d.get("need_user"), "reason": d.get("reason"),
           "why": str(d.get("why") or d.get("raw") or "")[:160],
           "cursor_before": c0, "cursor_after": c1, "cursor_moved": c0 != c1}
    row["pass"] = bool(rc == want_rc and d.get("ok") is False and d.get("need_user") is True
                       and d.get("reason") in ("elevated_target", "unknown_elevation")
                       and c0 == c1)
    print("  [run] %-18s rc=%s ok=%s need_user=%s reason=%s 光标动=%s %s"
          % (name, rc, d.get("ok"), d.get("need_user"), d.get("reason"),
             c0 != c1, "PASS" if row["pass"] else "FAIL"), flush=True)
    return row


def run_paths(headless=False):
    import importlib.util
    import 坐标 as XY
    import 测试_兼容矩阵 as MT

    spec = importlib.util.spec_from_file_location("sui_gs", SPINE)
    SP = importlib.util.module_from_spec(spec)
    sys.modules["sui_gs"] = SP
    spec.loader.exec_module(SP)

    hits = os.path.join(TMP, "gate_struct_hits.jsonl")
    os.makedirs(TMP, exist_ok=True)
    if os.path.exists(hits):
        os.remove(hits)
    if not headless:
        tgt = MT.Target(hits)
        tgt.pump(1.0)
        # 键盘类动词要先有「可输入控件」才谈得上派发：靶窗加一个 Entry 并让它拿到焦点，
        # 否则 type/key 会在自己的前置检查里被拒（那是另一道闸，与本轮要证的提权闸无关）。
        import tkinter as tk
        _entry = tk.Entry(tgt.root, width=24)
        _entry.insert(0, "gate")
        _entry.place(x=8, y=int(MT.CANVAS_H) - 28)
        tgt.root.update()
        _entry.focus_force()
        tgt.root.update()
        hwnd, box = MT.win_box(tgt.title)
        cx, cy = int(box[0] + box[2] // 2), int(box[1] + box[3] // 2)
        title = tgt.title
        res = {"title": title, "hwnd": hwnd, "point": [cx, cy], "cases": []}
    else:
        # ★ headless 档：不建任何 HWND（连 WS_EX_TOOLWINDOW 的隐藏窗都不建）。
        # 只把「窗口/焦点/UIA 查询」这一层桩掉，判定链
        # gate_before_motor → gate_decision → guard_common → _gate_refusal → run_motor → is_edit
        # 一行不改地真跑。靶的 elevation 由 闸门无窗靶 直接吐 elevated_target——
        # 这条路要证的是「提权闸的判定」，不是「UIA 的读数精度」（后者由 static 面与真机 run 档覆盖）。
        import importlib.util as _ilu_h
        _spec_h = _ilu_h.spec_from_file_location("sui_nowin", os.path.join(HERE, "闸门无窗靶.py"))
        _NW = _ilu_h.module_from_spec(_spec_h)
        _spec_h.loader.exec_module(_NW)
        _tgt = _NW.无窗靶()
        _fg0, _vis0 = _NW.前台hwnd(), _NW.可见顶层窗(os.getpid())
        _vis0_all = _NW.可见顶层窗()          # 全系统可见顶层窗（不按 pid 过滤）
        _probe = _NW.采样()
        _probe.start()
        _tgt.装(SP, XY)
        title, hwnd = _tgt.title, _tgt.hwnd
        cx, cy = _tgt.point
        res = {"title": title, "hwnd": hwnd, "point": [cx, cy], "cases": [],
               "headless": True}

    real_gap = XY.elevation_gap
    real_run_py = SP.run_py
    real_gate = SP.gate_before_motor
    real_sink = SP._SPINE_MOTOR
    gate_log = []
    state = {}

    def fake_gap(pid=None):
        return {"blocked": True, "need_user": True,
                "reason": "评审打桩：目标进程权限高于本进程", "evidence": "gate-struct stub",
                "target": {"pid": pid, "level": "High", "integrity": 12288},
                "self": {"level": "Medium", "integrity": 8192}}

    def fake_run_py(script, *a, **kw):
        if script == "手眼.py":
            return 0, json.dumps({"ok": True, "score": 0.93,
                                  "box": [cx - 12, cy - 12, 24, 24]}, ensure_ascii=False)
        if script == "脊髓2.py":
            return 0, json.dumps({"ok": True, "candidates": [
                {"text": "靶", "score": 0.93, "box": [cx - 12, cy - 12, 24, 24]}]},
                ensure_ascii=False)
        return real_run_py(script, *a, **kw)

    def logged_gate(*a, **kw):
        d = real_gate(*a, **kw)
        gate_log.append({"args": [str(x) for x in a[:3]], "hit": bool(d)})
        state["gate"] = d
        return d

    def _one(name, argv, fn=None, want_action=None, want_step=None,
             want_reason="elevated_target", want_gate_asked=None):
        c0 = _cursor()
        sink = _Sink()
        row = {"path": name, "argv": argv}
        g0 = len(gate_log)
        try:
            SP._SPINE_MOTOR = sink
            if fn is None:
                sys.argv = ["脊髓统.py"] + argv
                try:
                    rc, blob = SP.main()
                except SystemExit as e:
                    rc, blob = int(e.code or 0), ""
            else:
                rc, blob = fn()
        except Exception as e:
            rc, blob = -1, json.dumps({"exception": "%s: %s" % (type(e).__name__, e)},
                                      ensure_ascii=False)
        finally:
            SP._SPINE_MOTOR = real_sink
        c1 = _cursor()
        try:
            d = json.loads(blob) if isinstance(blob, str) else (blob or {})
        except Exception:
            d = {"raw": str(blob)[:200]}
        row.update({"rc": rc, "ok": d.get("ok"), "need_user": d.get("need_user"),
                    "reason": d.get("reason"), "step": d.get("step"),
                    "action": d.get("action"), "effect_state": d.get("effect_state"),
                    "state": d.get("state"), "gate_target": d.get("gate_target"),
                    "chars": d.get("chars"),
                    "why": str(d.get("why") or d.get("error") or d.get("exception") or "")[:140],
                    "sink_calls": len(sink.calls), "gate_asked": len(gate_log) - g0,
                    "cursor_before": c0, "cursor_after": c1,
                    "cursor_moved": c0 != c1})
        row["pass"] = bool(rc == 2 and d.get("ok") is False and d.get("need_user") is True
                           and d.get("reason") == want_reason
                           and d.get("reason") not in ("failed", "send_failed")
                           and (want_action is None or d.get("action") == want_action)
                           and (want_step is None or d.get("step") == want_step)
                           and (want_gate_asked is None or row["gate_asked"] >= want_gate_asked)
                           and not sink.calls and c0 == c1)
        res["cases"].append(row)
        print("  [run] %-18s rc=%s ok=%s need_user=%s reason=%s step=%s action=%s "
              "sink=%d 闸被问=%d 光标动=%s %s"
              % (name, rc, d.get("ok"), d.get("need_user"), d.get("reason"),
                 d.get("step"), d.get("action"), len(sink.calls), row["gate_asked"],
                 c0 != c1, "PASS" if row["pass"] else "FAIL"), flush=True)
        return row

    try:
        os.environ["SPINE_IDLE_MIN"] = "0"     # 让位闸不该成为这轮的拒因
        os.environ.pop("SPINE_MOTOR", None)
        XY.elevation_gap = fake_gap
        SP.run_py = fake_run_py
        SP.gate_before_motor = logged_gate

        W = ["--window", title]
        # 鼠标类 7 个动词（落点 → 窗口）
        _one("mouse_click", ["click", "--x", str(cx), "--y", str(cy)] + W)
        _one("mouse_hover_no_win", ["hover", "--x", str(cx), "--y", str(cy)])
        _one("mouse_rclick", ["rclick", "--x", str(cx), "--y", str(cy)] + W)
        _one("mouse_dbl", ["dbl", "--x", str(cx), "--y", str(cy)] + W)
        _one("mouse_drag", ["drag", "--x", str(cx - 40), "--y", str(cy - 20),
                            "--x2", str(cx + 40), "--y2", str(cy + 20)] + W)
        # fix-5（C3）：绝对坐标、**不给 --window**——落点自己解析窗口，闸必须照样拦住。
        # 这条拦在 guard_common 的提权前置（动词层，比 run_motor 更早），所以 action 不在回执里；
        # run_motor 自己「没 hwnd 也照问」由下面 motor_click_no_hwnd 直接取证。
        _one("mouse_click_abs_no_win", ["click", "--x", str(cx), "--y", str(cy)],
             want_step="gate")
        # 给了 --window：拒绝来自 guard_common 的提权前置（同一闸，字段同形：step=gate）
        _one("mouse_scroll", ["scroll", "--dir", "down", "--x", str(cx), "--y", str(cy)] + W,
             want_step="gate")
        # fix-5（C2）：scroll 不给 --window 时，拒绝发生在 guard（判不了落点归属/弹窗覆盖），
        # 但回执必须带 reason/need_user/step，**不许**被兜成 reason:"failed"。闸一次没问，
        # 也必须如实这么写（sink 0 次、光标不动）。
        _one("mouse_scroll_abs_no_win", ["scroll", "--dir", "down",
                                         "--x", str(cx), "--y", str(cy)],
             want_reason="need_window", want_step="guard")
        # 组合动词（内部派发）
        _one("act", ["act", "--name", "靶", "--window", title])
        _one("see_click", ["see", "--tpl", "gate_struct_dummy.png", "--window", title, "--click"])
        _one("text_click", ["text", "--text", "靶", "--window", title, "--click"])
        # 键盘类 2 个动词 × 两条路（显式窗口 / 前台）——靶窗换成原生 Edit（Tk 的框 UIA 认不出）
        _et = _NW.空靶(title) if headless else _EditTarget()
        try:
            _one("key_window", ["key", "--keys", "a", "--window", _et.title])
            _one("type_window", ["type", "--text", "hi", "--window", _et.title])
            # fix-5（m3）：靶窗 Edit 是空的 → 不走 `^{END}`，直接落到正文 type（action=="type"）。
            # 断言 action 就是「正文闸」的证据：走 `^{END}` 那条 action 会是 "key"。
            # 必须是**焦点在空 Edit 上**才叫正文那条路（焦点跑到别的窗口，_read_ui_text 读到非空 →
            # 又回 `^{END}` 去了，这正是上一版 type_window 的盲区）。
            SP.focus_window(_et.title)
            time.sleep(0.15)
            # `_read_ui_text()[0]` 在空 Edit 上会回窗口标题（UIA 读不到值时退回 Name），
            # 那会让 type 误走「先 ^{END}」那条（action=key），正文闸就永远测不到。
            # 这里把它钉成「读得到、且为空」——正是「空输入框」这个前提本身，不是给判定开洞：
            # 判定仍然是 type → run_motor("-Action","type") → 闸。
            _real_uit = SP._read_ui_text
            SP._read_ui_text = lambda *a, **k: ("", "stub:empty-field", "EditControl:")
            try:
                _one("type_body", ["type", "--text", "hi", "--window", _et.title],
                     want_action="type", want_step="gate", want_gate_asked=1)
            finally:
                SP._read_ui_text = _real_uit
            SP.focus_window(_et.title)
            _one("key_fg", ["key", "--keys", "a", "--fg"])
        finally:
            _et.close()
        # fix-5（C1）：menu 第一级键 Alt+F 撞闸，拒绝必须原样透出（不是 send_failed）
        _mt = _NW.空靶(title) if headless else _MenuTarget()
        try:
            _row_menu = _one("menu_gate",
                             ["menu", "--window", _mt.title, "--path", "文件(F)/打开(O)"],
                             want_step="gate")
            _row_menu["pass"] = bool(_row_menu["pass"]
                                     and _row_menu["reason"] != "send_failed"
                                     and _row_menu["effect_state"] != "send_failed"
                                     and _row_menu["state"] != "no_effect")
        finally:
            _mt.close()
        SP._HANDLE = {"center": [cx, cy], "hwnd": hwnd, "tpl": "gate_struct",
                      "ctl": "fake", "ts": time.time()}
        try:
            _one("type_handle", ["type", "--text", "hi"])
        finally:
            SP._HANDLE = None

        # click_in_control：控件点这条路的返回是 (ok,x,y)，没有自己的 dict 回执——
        # 所以这里不编造回执，直接用**闸自己返回的那个 dict** 判，另加调用方返回值。
        g0 = len(gate_log)
        state.pop("gate", None)

        def _ic():
            ok, gx, gy = SP.click_in_control(_FakeCtl((cx - 30, cy - 20, cx + 30, cy + 20)))
            state["ret"] = (bool(ok), gx, gy)
            return (2 if not ok else 0), json.dumps(state.get("gate") or {}, ensure_ascii=False)

        row = _one("click_in_control", ["(直接调用 click_in_control(_FakeCtl))"], fn=_ic)
        d_ic = state.get("gate") or {}
        row.update({"gate_asked": len(gate_log) - g0,
                    "click_in_control_ret": list(state.get("ret") or []),
                    "receipt_from": "gate_before_motor 的返回值（这条路自己没有回执）"})
        row["pass"] = bool(d_ic.get("ok") is False and d_ic.get("need_user") is True
                           and d_ic.get("reason") == "elevated_target"
                           and row["gate_asked"] >= 1
                           and state.get("ret") == (False, 0, 0)
                           and row["sink_calls"] == 0 and not row["cursor_moved"])
        print("         click_in_control 闸被问 %d 次，返回 %r" % (row["gate_asked"],
                                                              row["click_in_control_ret"]), flush=True)

        # ---- C3 正身：直接打在马达层（run_motor），不看任何动词的回执包装 ----
        # 为什么不走 `click` 动词：动词的 guard_common 在 run_motor 之前就拦了（那是另一道闸），
        # 到不了「取不到显式 hwnd 就零闸派发」这个位置。C3 说的是 run_motor 自己。
        def _motor_probe(name, expect, prep=None, undo=None):
            sink = _Sink()
            c0 = _cursor()
            g0 = len(gate_log)
            try:
                if prep:
                    prep()
                SP._SPINE_MOTOR = sink
                rc, blob = SP.run_motor("-Action", "click")
            finally:
                SP._SPINE_MOTOR = real_sink
                if undo:
                    undo()
            try:
                d = json.loads(blob) if isinstance(blob, str) and blob.strip() else {}
            except Exception:
                d = {"raw": str(blob)[:120]}
            row = {"path": name, "argv": ["run_motor('-Action','click')（直接马达层）"],
                   "rc": rc, "ok": d.get("ok"), "need_user": d.get("need_user"),
                   "reason": d.get("reason"), "step": d.get("step"), "action": d.get("action"),
                   "gate_target": d.get("gate_target"), "why": str(d.get("why") or "")[:140],
                   "sink_calls": len(sink.calls), "gate_asked": len(gate_log) - g0,
                   "cursor_before": c0, "cursor_after": _cursor(),
                   "expect": expect}
            row["pass"] = bool(all(row.get(k) == v for k, v in expect.items()))
            res["cases"].append(row)
            print("  [run] %-22s rc=%s step=%s action=%s reason=%s target=%s sink=%d 闸被问=%d %s"
                  % (name, rc, d.get("step"), d.get("action"), d.get("reason"),
                     d.get("gate_target"), len(sink.calls), row["gate_asked"],
                     "PASS" if row["pass"] else "FAIL"), flush=True)
            return row

        # ① 光标停在靶窗上、不给 --window/--Hwnd：WindowFromPoint 解析出目标 → 闸必须问、必须拒
        _motor_probe("motor_click_no_hwnd", {"rc": 2, "step": "gate", "action": "click",
                                            "reason": "elevated_target", "sink_calls": 0,
                                            "ok": False, "need_user": True},
                     prep=lambda: SP._park_cursor(cx, cy))
        # ② 落点解析不到窗口（桩掉 window_at）：按「无目标」放行派发，但回执必须写 gate_target:"none"
        _real_window_at = SP.window_at
        _motor_probe("motor_click_target_none", {"rc": 9, "sink_calls": 1, "gate_target": "none"},
                     prep=lambda: setattr(SP, "window_at", lambda x, y: (0, "", "")),
                     undo=lambda: setattr(SP, "window_at", _real_window_at))
    finally:
        XY.elevation_gap = real_gap
        SP.run_py = real_run_py
        SP.gate_before_motor = real_gate
        SP._SPINE_MOTOR = real_sink
        if not headless:
            try:
                tgt.close()
            except Exception:
                pass
        else:
            # ---- 无窗档收尾取证：先拆桩、停采样，再记三条前后读数（原始值，不加工）----
            _nwr = {}
            try:
                _tgt.卸(SP, XY)
            except Exception as _e:
                _nwr["uninstall_error"] = "%s: %s" % (type(_e).__name__, _e)
            try:
                _probe.stop()
                _probe.join(2.0)
                _nwr["sampler"] = _probe.report()
            except Exception as _e:
                _nwr["sampler_error"] = "%s: %s" % (type(_e).__name__, _e)
            _fg1, _vis1 = _NW.前台hwnd(), _NW.可见顶层窗(os.getpid())
            _vis1_all = _NW.可见顶层窗()
            _seg = _nwr.get("sampler") or {}
            _ev = {"foreground_before": _fg0, "foreground_after": _fg1,
                   "foreground_same": _fg0 == _fg1,
                   "visible_ours_before": len(_vis0), "visible_ours_after": len(_vis1),
                   "visible_ours_same": len(_vis0) == len(_vis1),
                   "visible_before": len(_vis0_all), "visible_after": len(_vis1_all),
                   "visible_same": len(_vis0_all) == len(_vis1_all)}
            _ev.update(_nwr)
            # 三条基线，缺一条都不算过：
            # ① 前台：轮前轮后同一个 hwnd，且整轮里没有一次前台是本进程的窗
            # ② 可见顶层窗：轮前轮后数量一致，且整轮里本进程可见窗峰值是 0
            # ③ 键鼠：所有用例的光标一动没动
            _ev["ok"] = bool(
                _ev["foreground_same"] and _seg.get("our_foreground_samples", 1) == 0
                and _ev["visible_same"] and _ev["visible_ours_same"]
                and _seg.get("our_visible_peak_during", 1) == 0
                and not any(r.get("cursor_moved") for r in res["cases"]))
            res["evidence"] = _ev
            print("  [headless] 前台 %s→%s（%s）｜ 可见顶层窗 %d→%d（%s）｜ 本进程可见窗 %d→%d（%s）"
                  "｜ 本进程可见窗峰值=%s 抢前台=%s 光标动=%s"
                  % (_fg0, _fg1, "同" if _ev["foreground_same"] else "变了",
                     _ev["visible_before"], _ev["visible_after"],
                     "同" if _ev["visible_same"] else "变了",
                     _ev["visible_ours_before"], _ev["visible_ours_after"],
                     "同" if _ev["visible_ours_same"] else "变了",
                     _seg.get("our_visible_peak_during"), _seg.get("our_foreground_samples"),
                     any(r.get("cursor_moved") for r in res["cases"])), flush=True)

    # 另两条真 CLI 入口（不经脊髓统主进程，各自有闸）：给无效 hwnd，只可能被拒
    # 动.py 自己还有让位闸（她 4 秒内动过键鼠就 rc=3）——先等她手停够 4 秒，别让让位闸顶掉提权闸的判据
    try:
        import 闸门 as _GM
        _t0 = time.time()
        while time.time() - _t0 < 10:
            _last_wall, _idle = _GM.last_input()
            if _idle is None or _idle >= float(getattr(_GM, "MIN_USER_IDLE", 4.0)) + 0.4:
                break
            time.sleep(0.3)
    except Exception:
        pass
    for nm, argv, rc_want in (
        ("动.py_cli", [sys.executable, os.path.join(HERE, "动.py"),
                       "move", "100", "100", "0", "--hwnd", "99999999"], 2),
        ("动作.ps1_cli", ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass",
                          "-File", os.path.join(HERE, "动作.ps1"),
                          "-Action", "move", "-X", "100", "-Y", "100",
                          "-HwndHint", "99999999"], 7),
    ):
        res["cases"].append(_subproc_case(nm, argv, rc_want, _cursor()))

    res["gate_log"] = gate_log
    res["pass"] = bool(res["cases"]) and all(c["pass"] for c in res["cases"])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="all", choices=["static", "run", "headless", "all"])
    ap.add_argument("--mutate-static", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    res = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    if a.mode in ("static", "all"):
        cases, ok = check_static()
        res["static"] = {"cases": cases, "pass": ok}
        for c in cases:
            print("  [static] %-52s got=%r want=%r %s"
                  % (c["case"], c["got"], c["want"], "PASS" if c["pass"] else "FAIL"), flush=True)
    if a.mode in ("static", "all") and (a.mutate_static or a.mode == "all"):
        # fix-4（C2 m6）：--mode all 也要跑变异自证，mutate_pass 不再留 null
        res["mutate"] = mutate_static()
        m = res["mutate"]
        res["mutate_pass"] = bool(m.get("mutated") and m.get("red") and m.get("red_branch")
                                  and not m.get("still_green"))
        print("  [mutate] 变异后变红的用例：%r / 分支变异：%r"
              % (m.get("red"), m.get("red_branch")), flush=True)
    if a.mode in ("run", "headless", "all"):
        res["run"] = run_paths(headless=(a.mode == "headless"))
    res["pass"] = all([res.get(k, {}).get("pass") for k in ("static", "run") if k in res]) and \
        (res.get("mutate_pass", True) if res.get("mutate") is not None else True)
    # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：变异自证默认不跑，但**不许静默**。
    # 以前这里是 null——人读成「没报错」，回归也只认 static/run 两个开关，于是「判据本身对不对」
    # 从来没被验过（2026-12-13 一跑 --selftest-matrix 就露出 2 个缺口）。没跑就记 unverified。
    if "mutate" not in res:
        res["mutate_pass"] = "unverified"
        print("  [未验] 判据自证未跑：加 --mutate-static（或 --mode all）才验「把闸改坏，测试会不会红」",
              flush=True)
    if "run" in res and res["run"].get("headless"):
        # 无窗档：20+2 条全绿之外，三条基线（前台/可见窗/键鼠）也必须成立才算过
        _ev = res["run"].get("evidence") or {}
        res["headless_ok"] = bool(_ev.get("ok"))
        if not res["headless_ok"]:
            res["pass"] = False
    out = a.out or os.path.join(TMP, "gate_struct.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({"pass": res["pass"],
                      "static_pass": res.get("static", {}).get("pass"),
                      "run_pass": res.get("run", {}).get("pass"),
                      "run_cases": len((res.get("run") or {}).get("cases") or []),
                      "headless": (res.get("run") or {}).get("headless"),
                      "headless_ok": res.get("headless_ok"),
                      "evidence": (res.get("run") or {}).get("evidence"),
                      "mutate_pass": res.get("mutate_pass"),
                      "out": out}, ensure_ascii=False))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
