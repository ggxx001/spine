# -*- coding: utf-8 -*-
"""测试_动作通道收口.py —— 全仓静态检查：动键鼠/抢前台的每条通道上，是否都还在闸门后面。

为什么要它
----------
2026-12-11 的审计发现：同一件事（「她动键鼠我就让开」）在仓里有四条独立通道各自实现——
反射服务的 /input、目标.py 的 CDP 动作、脊髓统的 focus、识屏的重试置前——其中三条完全不判。
更麻烦的是「哪条通道漏了」靠人读看不出来：脊髓统.py 里甚至有两份 `focus` 实现，后面那份
带闸但永远走不到。所以这个脚本不看注释、不看文档，只看代码结构：找出所有「真的会动手」的
点，再问「从这个点往上，有没有一条闸门调用」。找得到 → 绿；找不到 → 红并打印 文件:行号。

两层结论（这是它跟普通 lint 的区别）
----------------------------------
BLOCKING（exit 1）：spec 第 1-4 条的通道面，只认正本（工具\\界面反射\\<文件>）
  ① 发 CDP Input.*（dispatchMouseEvent / insertText / dispatchKeyEvent）
  ② 调 keybd_event / mouse_event / AttachThreadInput / SendInput / SetCursorPos
  ③ 抢前台（SetForegroundWindow / BringWindowToTop / SetWindowPos）
  ④ spawn 动作.ps1 / 输入序列.ps1 的点——被调方（动作.ps1 第 18 行 Assert-Gate）自带闸
     也算收口，这正是「只改一处兜住全部入口」的设计；一旦那行被删，这里立刻全红。
WARN（只列清单 + 计数，不判红）
  · spec 第 9 条既有的、这次不修的旁路（/run、画面快环.py:220 …）
  · 正本里其它「自带动手」的工具文件（按键.py、动.py、序列.py …）——真的还能绕，
    但不在本节点范围；列出来是为了「下次谁说都收口了」有据可查。
  · 历史副本（plugin-backups / _v0快照 / _bak_dpi …）：不算正本，只计数不列明细。

用法
----
    python 测试_动作通道收口.py [--root D:\\嘎嘎大鱼] [--json] [--verbose]
    # 只要判据、不要打印时，直接调函数：
    check_blocking(root) -> {"ok": bool, "blocking": [...], ...}

--root 默认是脚本所在目录往上两级（工具\\界面反射 → 工作区根）；给到 界面反射 本身也能跑。
--json 只打印机器可读结果，供别的脚本/管线吃掉。
"""
import argparse
import ast
import hashlib
import json
import os
import re
import sys

# ── 扫什么、不扫什么（spec 点名要排的四个 + 常识目录）────────────────────────────
SKIP_DIRS = {
    ".rollback", "__pycache__", ".git", ".superworker", ".tmp", "_tmp",
    "node_modules", ".venv", "venv", "temp",
}


def _skip_file(name):
    low = name.lower()
    return low.startswith(".bak") or low.endswith((".bak", ".orig", ".pyc")) or ".bak-" in low


# ── 判据里认的「闸门调用」 ──────────────────────────────────────────────────────
# 只要标识符里出现这些片段就算「这条路上有闸」。故意宽松：宁可漏报一个改名，
# 也不要因为别人换了个包装函数名就误红。
GATE_TOKENS = ("yield_gate", "闸门", "gate_before_motor", "_GATE_ACTIONS", "gate_check")
# 「闸门调用」的判定用另一份：只认真的把闸问了一次的**调用**（不是常量名 _GATE_ACTIONS）。
# 2026-12-11 fix-2（m3）：闸在、但被架空（不 return）/ 先发后判，两种形态以前的标识符检查都判绿。
GATE_CALL_TOKENS = ("yield_gate", "闸门", "gate_before_motor", "gate_check", "Test-Gate")
# 「调用即抛」型闸门：这类函数自己 raise，函数体里看不到 if。按名字认，且要求被调函数
# 在同一文件里确实有 raise（见 scan_bytes），不靠位置蒙。
GATE_RAISING_CALLEES = ("gate_or_raise", "require", "assert_gate", "gate_require", "check_or_raise")
# 判定「闸拒绝后这条路真的断了」的语句：出现任一即认为分支终止。
TERMINATORS = (ast.Return, ast.Raise, ast.Continue, ast.Break)

SPAWN_SCRIPTS = ("动作.ps1", "输入序列.ps1")
CDP_TOKENS = ("Input.dispatchMouseEvent", "Input.insertText", "Input.dispatchKeyEvent",
              "Input.dispatchTouchEvent", "dispatchMouseEvent", "dispatchKeyEvent")
RAW_INPUT = ("keybd_event", "mouse_event", "AttachThreadInput", "SendInput", "SetCursorPos")
# 2026-12-11 fix-4（C1 的同源漏洞）：直调 动作_本地 的发送 helper 同样能真发键鼠
# （review-2 举例 `工具\_tmp_long_drag.py:15 m._send_mouse`、`_test_harden\t_midstop.py:26 m.human_move`）。
# 只认 Call 的属性名，所以不会因为注释/文档提到这些名字就误报。
MOTOR_HELPERS = ("_send_mouse", "_send_input_checked", "_click_btn",
                 "human_move", "human_drag", "human_scroll", "human_key", "human_type")
RAW_INPUT = RAW_INPUT + MOTOR_HELPERS
FG_TOKENS = ("SetForegroundWindow", "BringWindowToTop", "SetWindowPos")
ALL_TOKENS = CDP_TOKENS + RAW_INPUT + FG_TOKENS + SPAWN_SCRIPTS
# 同一份清单的字节形态（m4：按字节做子串粗筛，省掉每个文件的 decode）。
_TOKENS_B = tuple(t.encode("utf-8").lower() for t in ALL_TOKENS)

# spec 第 1-4 条的通道面：这些文件里的「动手点」必须收口（BLOCKING）
CHANNEL_FILES = ("反射服务.py", "目标.py", "脊髓统.py", "识屏.py", "动作_本地.py",
                 # 2026-12-11 fix-4（review-2 C1）：适配器直调 M._send_mouse，是真点击路径。
                 "纸牌.py")

# 但「必须自己带闸」的函数只有 spec 点名的四条通道本体——它们的判据要能自己回 state=refused。
# 其余 spawn 动作.ps1 的点由被调方 动作.ps1 第 18 行 Assert-Gate 兜住（spec 事实 2：全仓没有
# 绕过 dot-source 的点），所以拿 ps1 顶账成立，不算旁路。
CHANNEL_SELF_GATE = ("_input_job", "web_click", "web_click_selector", "web_type", "web_key",
                     "focus", "focus_window", "capture_window")

# spec 第 9 条：已知旁路。只 WARN，不判红。
# 行号是「入口」提示，不是「动手点」——真正的动手点常在它下游几层（/run 的 spawn 在 _run_job 里），
# 所以对账时按「这个行号所在函数 + 它调用的函数」的范围找命中，找不到才算清单过期。
KNOWN_BYPASS = [
    ("反射服务.py", "/run 分支", 4267, "_run_job 自己 spawn，不走 _input_job 的让位闸（只受 动作.ps1 那道闸）"),
    ("画面快环.py", "快环自己做动作", 220, "自带输入循环，不经 动作.ps1"),
    ("动.py", "CLI 直动", 194, "命令行直接发输入"),
    ("快速点并验.py", "直动", 64, "点完即验，跳过脊髓"),
    ("快读.py", "直动", 52, "读屏前的点击"),
    ("点网页.py", "直动", 83, "网页点击入口 A"),
    ("点网页.py", "直动", 94, "网页点击入口 B"),
    ("探测路由.py", "直动", 62, "探测时顺手点"),
    ("ax.py", "直动", 65, "辅助功能树里点"),
]
# 旗标/阈值型：不是「动手点」，行里本来就没有 sink，不能按行对账，只登记不校验。
KNOWN_FLAG_BYPASS = [
    ("脊髓统.py", "--allow-now", 3107, "显式跳过让位闸的旗标"),
    ("脊髓统.py", "SPINE_IDLE_MIN", 3104, "可被环境变量改小的让位阈值"),
]
# 已知死副本（2026-12-11 fix-4 第 3 步，m00592）：源码树里存在、但**没有任何东西加载它**的旧拷贝。
# 不按「历史副本」泛泛计数，而是逐条登记 + 附证据，谁把它接活了就得先把这条删掉。
# 值 = (结论, 证据)。路径用正斜杠，相对仓根。
KNOWN_DEAD_COPIES = {
    "插件/dsh-spine/python/动作_本地.py": (
        "死副本（无人加载）",
        "① profile bundles 只有 dsh-spine-cmd（junction→D:\\deepseek\\plugins\\dsh-spine-cmd，"
        "该目录只有 cordis.patch.yml/index.js/package.json，无 python/）；"
        "② 所有 profiles 的 package.json 无 \"dsh-spine\" 引用；"
        "③ 25 个 junction 无一指向 插件/dsh-spine；"
        "④ .dsh\\logs 全量搜「插件\\dsh-spine」0 命中；"
        "⑤ 活动 python 进程命令行含「插件」的 0 个；"
        "⑥ 与主树 AST 差集：only_in_main=[_drag_threshold,_gate_mod,_send_input_checked,_yield_gate]，"
        "only_in_plugin=[]，run_cli 插件版 :497 无闸、主树版 :583 有闸"),
}


# ── AST 小工具 ────────────────────────────────────────────────────────────────
def _iter_functions(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node


def _enclosing(funcs, line):
    """行号 line 落在哪个函数体内（取最内层）。没有就是 None（模块级）。"""
    best = None
    for f in funcs:
        lo = getattr(f, "lineno", 0)
        hi = getattr(f, "end_lineno", lo)
        if lo <= line <= hi and (best is None or lo > getattr(best, "lineno", 0)):
            best = f
    return best


def _const_str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _called_names(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return out


def _identifiers(node):
    """函数体里出现过的标识符（含 import 进来的模块名/别名）。"""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.Import):
            for a in n.names:
                out.add(a.name)
                if a.asname:
                    out.add(a.asname)
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                out.add(a.name)
                if a.asname:
                    out.add(a.asname)
    return out


def _func_facts(f):
    """一次 ast.walk 拿全一个函数的四件事（m4：原来 _identifiers + _called_names + _gate_shape
    要各走一遍，全仓 400 个唯一文件上就是几倍的重复遍历）。

    返回 (identifiers, callees, gate_call_lines, bad_branch_lines, call_lines, gate_branches)；
    identifiers / callees 与 _identifiers / _called_names 完全同口径（判据不变）。

    2026-12-11 fix-3（m00417 第 2 条）：call_lines 记「本函数里每个被调名字出现在哪几行」，
    gate_branches 记「闸门调用坐在哪个 if 的条件分支里」——这两样是判 动作_本地.py 的入口闸
    「有没有排在发输入之前」「有没有连零输入动词一起拦」所必需的，顺手在同一次 walk 里收掉。
    """
    ids, cals, calls, ifs, gvars, gcallees = set(), set(), [], [], set(), set()
    has_raise = False
    plain_assigns = []
    call_lines = {}
    for n in ast.walk(f):
        if isinstance(n, ast.Name):
            ids.add(n.id)
        elif isinstance(n, ast.Attribute):
            ids.add(n.attr)
        elif isinstance(n, ast.Import):
            for a in n.names:
                ids.add(a.name)
                if a.asname:
                    ids.add(a.asname)
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                ids.add(a.name)
                if a.asname:
                    ids.add(a.asname)
        if isinstance(n, ast.Call):
            fn = n.func
            cal_name = None
            if isinstance(fn, ast.Name):
                cal_name = fn.id
                cals.add(fn.id)
            elif isinstance(fn, ast.Attribute):
                cal_name = fn.attr
                cals.add(fn.attr)
            if cal_name:
                call_lines.setdefault(cal_name, []).append(n.lineno)
            if _is_gate_call(n):
                calls.append(n.lineno)
                if cal_name:
                    gcallees.add(cal_name)
        elif isinstance(n, ast.If):
            ifs.append(n)
        elif isinstance(n, ast.Raise):
            has_raise = True
        if isinstance(n, ast.Assign) and _is_gate_call(n.value):
            for t in n.targets:
                gvars.update(_assigned_names(t))
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _is_gate_call(n.value):
            gvars.update(_assigned_names(n.target))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and getattr(n, "value", None) is not None:
            tg = n.targets if isinstance(n, ast.Assign) else [n.target]
            nos = set()
            for t in tg:
                nos.update(_assigned_names(t))
            if nos:
                plain_assigns.append((nos, n.lineno))
    # fix-6（m2/C9）：闸变量在守卫之前被就地改写（`_gok = True`）→ 守卫判的已经不是闸。
    rewrites = sorted(ln for names, ln in plain_assigns if names & gvars)

    def _not_rewritten(n):
        return not any(rl < n.lineno for rl in rewrites)

    verdicts = [(n, _gate_verdict(n.test, gvars)) for n in ifs]
    bad = [n.lineno for n, v in verdicts if v == "neg" and not _terminates(n.body)]
    # 2026-12-11 fix-6（review-4 m1/m2）：守卫只认「闸为假 → 终止」这一侧，且必须直接取决于
    # 闸的返回值、闸变量没被就地改写、终止语句就在分支体里（不穿透 Try）。
    guarded_lines = [n.lineno for n, v in verdicts
                     if v == "neg" and _terminates(n.body) and _not_rewritten(n)]
    inverted_all = [n.lineno for n, v in verdicts
                    if v == "pos" and _terminates(n.body) and _not_rewritten(n)]
    # 反向守卫只有在「前面没有真守卫」时才算漏（正本里 `if not gok: return` 之后又写一个
    # `if gok: do()` 是正常写法，不该判红）。
    inverted = [ln for ln in inverted_all if not any(g < ln for g in guarded_lines)]
    guarded = bool(guarded_lines)
    gbranches = []
    for n in ifs:
        inner = [x.lineno for x in ast.walk(n) if isinstance(x, ast.Call) and _is_gate_call(x)]
        if not inner:
            continue
        try:
            test_txt = ast.unparse(n.test)[:120]
        except Exception:
            test_txt = ""
        gbranches.append({"if_line": n.lineno, "gate_line": min(inner), "test": test_txt})
    return (ids, cals, sorted(set(calls)), sorted(set(bad)), call_lines, gbranches,
            guarded, has_raise, gcallees, guarded_lines, inverted)


def _has_gate(names):
    low = " ".join(sorted(names))
    return any(tok in low for tok in GATE_TOKENS)


def _call_text(node):
    """把 call.func 拆成「名字串」：`_gate_mod.check` → "闸门 check" 类的可匹配文本。"""
    parts = []
    f = node.func
    while isinstance(f, ast.Attribute):
        parts.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        parts.append(f.id)
    return " ".join(parts)


def _is_gate_call(node):
    return isinstance(node, ast.Call) and any(t in _call_text(node) for t in GATE_CALL_TOKENS)


def _assigned_names(target):
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out = []
        for e in target.elts:
            out.extend(_assigned_names(e))
        return out
    if isinstance(target, ast.Attribute):
        return [target.attr]
    return []


def _gate_shape(func):
    """一个函数里「闸」的结构证据。

    返回 (gate_call_lines, bad_branch_lines, gate_var_names)

    · gate_call_lines：闸门调用的行号（用于「闸必须在动手点之前」的顺序判定）。
    · bad_branch_lines：`if not <闸变量>:` 这类分支里**没有** return/raise/continue/break 的行号。
      闸调用了、判了、然后什么也不做继续往下发输入 —— 这就是「闸在但不 return」，最像已收口。
    · gate_var_names：从闸调用赋出来的变量名（_gok / _gwhy / _FOCUS_GATE …）。
    """
    lines, bad, gvars = [], [], set()
    for n in ast.walk(func):
        if isinstance(n, ast.Assign) and _is_gate_call(n.value):
            for t in n.targets:
                gvars.update(_assigned_names(t))
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _is_gate_call(n.value):
            gvars.update(_assigned_names(n.target))
    for n in ast.walk(func):
        if isinstance(n, ast.Call) and _is_gate_call(n):
            lines.append(n.lineno)
    for n in ast.walk(func):
        if not isinstance(n, ast.If):
            continue
        t = n.test
        if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not) and _refs_gate(t.operand, gvars):
            if not _terminates(n.body):
                bad.append(n.lineno)
    return sorted(set(lines)), sorted(bad), gvars


def _refs_gate(node, gvars):
    """`not <X>` 里的 X 是不是闸的结论：闸调用本身、闸调用赋出来的变量、或名字里带 gate/闸。"""
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            if n.id in gvars or "gate" in n.id.lower() or "闸" in n.id:
                return True
        elif isinstance(n, ast.Call) and _is_gate_call(n):
            return True
        elif isinstance(n, ast.Attribute):
            low = n.attr.lower()
            if "gate" in low or "闸" in n.attr:
                return True
    return False


def _pure_gate_expr(node, gvars):
    """这个表达式「就是闸的结论」本身，没有夹别的运算。

    2026-12-11 fix-6（review-4 m2）：以前 `_refs_gate` 会在整棵子树里找闸变量，
    `if (not _gok) and False:` 也能算「引用闸结论」。现在只认裸名字 / 裸属性 / 闸调用。
    """
    if isinstance(node, ast.Name):
        return node.id in gvars or "gate" in node.id.lower() or "闸" in node.id
    if isinstance(node, ast.Attribute):
        low = node.attr.lower()
        return node.attr in gvars or "gate" in low or "闸" in node.attr
    if isinstance(node, ast.Call):
        return _is_gate_call(node)
    return False


def _gate_verdict(test, gvars):
    """分支条件相对闸结论的极性：'neg'=闸为假才终止（真守卫）；'pos'=闸为真就终止（反向，等于没守）。

    认的形态只有四种，且左右两边都不许夹花活：
      · `not gok`（UnaryOp Not 包裸闸表达式）
      · `gok is False` / `gok == False` / `gok is not True`  → 'neg'
      · `gok is True` / `gok == True` / `gok is not False`  → 'pos'
      · 裸 `gok` 当条件 → 'pos'
    其它（BoolOp、和别的东西比较、取反套取反）一律 None：不猜。
    """
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "neg" if _pure_gate_expr(test.operand, gvars) else None
    if isinstance(test, (ast.Name, ast.Attribute)) and _pure_gate_expr(test, gvars):
        return "pos"
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, op, right = test.left, test.ops[0], test.comparators[0]
        if not (_pure_gate_expr(left, gvars) and isinstance(right, ast.Constant)):
            return None
        v = right.value
        if v not in (True, False):
            return None
        if isinstance(op, (ast.Is, ast.Eq)):
            return "neg" if v is False else "pos"
        if isinstance(op, (ast.IsNot, ast.NotEq)):
            return "neg" if v is True else "pos"
    return None


def _terminates(body):
    """分支体里有没有**直接**的「不再往下走」：return / raise / continue / break。

    2026-12-11 fix-6（review-4 m2）：以前会递归穿透 Try/With，`try: raise X except: pass`
    也算终止（C10 就是这么漏的）。现在只认分支体的直接语句——不穿透、不猜。
    """
    return any(isinstance(st, TERMINATORS) for st in body)


class _SinkVisitor(ast.NodeVisitor):
    """只认「调用实参 / 被调属性名」里的字样——不认注释、不认文档字符串。"""

    def __init__(self):
        self.hits = []          # [(lineno, kind, symbol, col)]：col 用来区分「同一行的签名声明 / 真调用」
        self.funcs = []         # 顺手收函数结点（m4：省掉 _iter_functions 的一趟 walk）

    def visit_FunctionDef(self, node):
        self.funcs.append(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node):
        self.funcs.append(node)
        self.generic_visit(node)

    def _add(self, line, blob, col=0):
        for tok in ALL_TOKENS:
            if tok in blob:
                if tok in CDP_TOKENS:
                    kind = "cdp"
                elif tok in RAW_INPUT:
                    kind = "raw_input"
                elif tok in FG_TOKENS:
                    kind = "foreground"
                else:
                    kind = "spawn"
                self.hits.append((line, kind, tok, col))
                return

    def visit_Call(self, node):
        texts = []
        for a in list(node.args) + [k.value for k in node.keywords]:
            for sub in ast.walk(a):
                s = _const_str(sub)
                if s:
                    texts.append(s)
        fn = node.func
        if isinstance(fn, ast.Attribute):
            texts.append(fn.attr)
        elif isinstance(fn, ast.Name):
            texts.append(fn.id)
        self._add(node.lineno, " ".join(texts), node.col_offset)
        self.generic_visit(node)

    def visit_Attribute(self, node):
        # `u.SetForegroundWindow` 有时被当参数传（不当 Call 用），也要抓
        self._add(node.lineno, node.attr, node.col_offset)
        self.generic_visit(node)


def scan_file(path, rel):
    """扫一个 .py：返回 [(sink_dict, gated)] 和函数元数据。"""
    with open(path, "rb") as fh:
        data = fh.read()
    return scan_bytes(data, rel)


def _config_attr_sites(tree):
    """`u.SendInput.argtypes = …` / `u.SetCursorPos.restype = …` 这类是「声明函数签名」，不是动手点。

    2026-12-11 fix-3：动作_本地.py 一进检查面，模块顶部三行 argtypes 赋值就被当成三处裸 sink，
    把入口闸删掉的变异读数虚高成 12 处（真发输入只有 9 处）。这里按 AST 结构把它们挑出来，
    判据别的地方一个字不动——只跳过「Assign/AnnAssign 目标里 argtypes/restype 那一支里的属性名」。
    2026-12-11 fix-4（minor）：以前按 (行号, 属性名) 跳，`u.SendInput.argtypes = [x]; M._send_mouse(2)`
    这种**同行混写**会把同一行里真正的调用一起跳掉。改成按 (行号, 列) 精确定位：只跳
    「赋值目标链上那个属性结点本身」，同一行别的语句的结点列号不同，照常判。
    """
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            tgts = n.targets
        elif isinstance(n, ast.AnnAssign):
            tgts = [n.target]
        else:
            continue
        for t in tgts:
            if isinstance(t, ast.Attribute) and t.attr in ("argtypes", "restype"):
                for x in ast.walk(t):
                    if isinstance(x, ast.Attribute) and x is not t:
                        out.add((x.lineno, x.col_offset))
    return out


def _eq_verb(test):
    """`action == "drag"` → "drag"；别的比较一律 None。"""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        left, right = test.left, test.comparators[0]
        if isinstance(left, ast.Name) and isinstance(right, ast.Constant) and isinstance(right.value, str):
            return right.value
    return None


def _dispatch_verbs(fnode):
    """run_cli 的 动词→被调函数 表：`if action == "drag": human_drag(...)` 这类。

    2026-12-11 fix-4（minor）：闸门守的动词集合不再写死 `MOVING` 名字，
    而是拿「这个文件自己派发到发送函数的动词」当基准，从 AST 里解析出来对账。
    """
    pairs = {}
    for node in ast.walk(fnode):
        if not isinstance(node, ast.If):
            continue
        chain = [node]
        chain += [c for c in node.orelse if isinstance(c, ast.If)]
        for ifn in chain:
            v = _eq_verb(ifn.test)
            if not v:
                continue
            for st in ifn.body:
                for call in ast.walk(st):
                    if isinstance(call, ast.Call):
                        fn = call.func
                        nm = fn.id if isinstance(fn, ast.Name) else (
                            fn.attr if isinstance(fn, ast.Attribute) else None)
                        if nm:
                            pairs.setdefault(v, set()).add(nm)
    return {k: sorted(v) for k, v in pairs.items()}


def _source_verb_sets(tree):
    """模块里 `XXX = ("click", …)` 这类动作名集合常量（名字随便改，集合从文件里读）。"""
    consts = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            tgts = n.targets if isinstance(n, ast.Assign) else [n.target]
            names = [t.id for t in tgts if isinstance(t, ast.Name)]
            val = n.value
            if not names or not isinstance(val, (ast.Tuple, ast.List, ast.Set)):
                continue
            vs = {e.value for e in val.elts
                  if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            if vs & set(PS1_MOTOR_ACTIONS):
                for nm in names:
                    consts[nm] = vs
    return consts


def scan_bytes(data, rel):
    """同 scan_file，但吃已经读进内存的字节（m4：一趟遍历只读一次盘）。"""
    src = data.decode("utf-8", "replace")
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError:
        return [], []
    vis = _SinkVisitor()
    vis.visit(tree)
    funcs = vis.funcs            # 顺手由 visitor 收下，省一趟 ast.walk（m4）
    cfg_sites = _config_attr_sites(tree)   # argtypes/restype 赋值：声明签名，不是动手点

    meta = {}
    for f in funcs:
        (ids, cals, gcall, gbad, clines, gbr, guarded, has_raise,
         gcallees, guard_lines, inverted) = _func_facts(f)
        meta[f.name] = {
            "name": f.name, "line": f.lineno, "end": getattr(f, "end_lineno", f.lineno),
            "callees": cals, "gate": _has_gate(ids),
            "gate_lines": gcall, "bad_branches": gbad,
            "call_lines": clines, "gate_branch_tests": gbr,
            "gate_guarded": guarded, "raises": has_raise, "gate_callees": sorted(gcallees),
            "gate_guarded_lines": guard_lines, "gate_inverted": inverted,
        }
    # 「调用即抛」型闸门：闸门调用自己负责 raise（如 闸门.require / _assert_gate），
    # 因此函数里看不到 if。认它的条件很窄，按名字 + 被调函数体里确有 raise 才认。
    for nm, mv in meta.items():
        if not mv["gate_lines"] or mv["gate_guarded"]:
            continue
        if mv["gate_callees"] and all(
                (cal in GATE_RAISING_CALLEES) and meta.get(cal, {}).get("raises")
                for cal in mv["gate_callees"]):
            mv["gate_guarded"] = True
            mv["gate_guarded_note"] = "调用即抛（%s）" % ",".join(mv["gate_callees"])
    callers = {k: set() for k in meta}
    for k, v in meta.items():
        for cal in v["callees"]:
            if cal in callers and cal != k:
                callers[cal].add(k)
    if "run_cli" in meta:
        # 动作_本地.py 的入口：把「动词→发送函数」派发表和模块里的动作名集合都存进 meta，
        # 供 _local_motor_status 对账（不再依赖 MOVING 这个名字）。
        cli_node = next((f for f in funcs if f.name == "run_cli"), None)
        if cli_node is not None:
            meta["run_cli"]["dispatch"] = _dispatch_verbs(cli_node)
        meta["run_cli"]["verb_sets"] = _source_verb_sets(tree)

    def gated_upstream(name, depth=3, seen=None):
        seen = seen or set()
        if not name or name in seen or depth < 0:
            return False
        seen.add(name)
        for up in callers.get(name, ()):
            if meta[up]["gate"] or gated_upstream(up, depth - 1, seen):
                return True
        return False

    seen_hits = set()
    sinks = []
    for line, kind, sym, col in vis.hits:
        if (line, col) in cfg_sites:
            continue
        key = (line, kind, sym)
        if key in seen_hits:            # Call 与 Attribute 会重复抓同一处
            continue
        seen_hits.add(key)
        f = _enclosing(funcs, line)
        fname = f.name if f else "<module>"
        m = meta.get(fname, {})
        # 2026-12-11 fix-2（m3）：光有闸门标识符不算收口，还要看两件事——
        #   ① 闸门调用排在动手点之前（先发后判 = 闸形同不存在）；
        #   ② `if not <闸>:` 的分支真的终止了（闸在但不 return = 拦了又放行）。
        glines = m.get("gate_lines") or []
        bad = m.get("bad_branches") or []
        own_ident = bool(m.get("gate"))
        # fix-5（C1）：没有闸调用不再自动算「顺序通过」——那正是「留一行死调用」的洞。
        own_order = own_ident and bool(glines) and min(glines) < line
        # fix-6（m1）：极性反转（`if _gok: return` 后面接着发）＝ 没守。只认「闸为假才终止」那一侧。
        inv = [x for x in (m.get("gate_inverted") or []) if x < line]
        own_guard = bool(m.get("gate_guarded")) and not inv
        own = own_ident and own_order and own_guard and not bad
        note = ""
        if own_ident and inv:
            note = ("闸在第 %s 行是反向分支（闸为真才终止），拒绝时照样往下发（极性反转）"
                    % ",".join(str(x) for x in inv))
        elif own_ident and not own_guard:
            note = ("闸门调用在第 %s 行，但没有任何分支引用它的返回值并终止（守卫被删/被架空）"
                    % (",".join(str(x) for x in glines) or "?"))
        elif own_ident and bad:
            note = ("闸在第 %s 行判了但分支没有 return/raise/continue/break（拦了又放行）"
                    % ",".join(str(x) for x in bad))
        elif own_ident and not own_order:
            note = ("闸门调用在第 %s 行，排在这个动手点之后（先发后判）"
                    % ",".join(str(x) for x in glines))
        up = gated_upstream(fname) if fname in meta else False
        sinks.append({"file": rel, "line": line, "kind": kind, "symbol": sym,
                      "func": fname, "own_gate": own, "own_gate_note": note,
                      "ancestor_gate": up,
                      "gate_lines": glines, "bad_branches": bad})
    return sinks, list(meta.values())


PS1_MOTOR_ACTIONS = ("click", "rclick", "dbl", "drag", "hover", "move", "scroll", "key", "type")


def _ps1_gate_status(root):
    """动作.ps1 里有没有在动作派发之前就 Assert-Gate（被调方自带闸）。

    2026-12-11 fix-2（m2/m3）：
      · 派发点改成认 `switch ($Action …)`。原来用「含 click 字样」认，m2 之后闸门那一行
        本身就含 click，会把派发点认到闸门**之前**，于是「闸排在派发之后」永远判不出来。
      · m2 之后闸是条件式的（只守会发键鼠的动词），所以还要核它守的动作清单有没有漏：
        把闸改成 `-in @("click")`、type/key 全裸奔，这种「闸在但没守住」同样要红。
    """
    cands = [os.path.join(root, "工具", "界面反射", "动作.ps1"),
             os.path.join(root, "动作.ps1")]
    p = next((c for c in cands if os.path.exists(c)), None)
    if not p:
        return False, "动作.ps1 不存在"
    code = []
    with open(p, "r", encoding="utf-8", errors="replace") as fh:
        for i, ln in enumerate(fh, 1):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            code.append((i, s))
    assert_at = next((i for i, s in code if s.startswith("Assert-Gate")), None)
    if assert_at is None:
        return False, "动作.ps1 里没有 Assert-Gate"
    dispatch_at = None
    for i, s in code:
        if s.lower().replace(" ", "").startswith("switch($action"):
            dispatch_at = i
            break
    if dispatch_at is None:      # 兜底：老式写法（没有 switch）
        dispatch_at = next((i for i, s in code if '"click"' in s), None)
    if dispatch_at is not None and assert_at > dispatch_at:
        return False, "Assert-Gate（第 %d 行）排在动作派发（第 %d 行）之后" % (assert_at, dispatch_at)
    guard = None
    for i, s in code:
        if i >= assert_at:
            break
        low = s.lower()
        if "$action" in low and "-in @(" in low:
            guard = (i, low)
    if guard is None:
        return True, "动作.ps1 第 %d 行无条件 Assert-Gate" % assert_at
    found = set(re.findall(r'"([a-z]+)"', guard[1]))
    missing = [a for a in PS1_MOTOR_ACTIONS if a not in found]
    if missing:
        return False, ("第 %d 行的闸门动作清单漏了会发键鼠的动词：%s（闸在但没守住）"
                       % (guard[0], ",".join(missing)))
    return True, ("动作.ps1 第 %d 行条件 Assert-Gate（守住 %d 个输入动词，%s）"
                  % (assert_at, len([a for a in PS1_MOTOR_ACTIONS if a in found]),
                     "第 %d 行的 -in 清单" % guard[0]))


LOCAL_MOTOR = "动作_本地.py"


def _guarded_verbs(test, verb_sets):
    """分支条件 `action in MOVING` → MOVING 这个常量在**源文件里**对应的动词集合。

    2026-12-11 fix-4（minor）：以前判据只认字面 `MOVING`，常量改个名就假红（或换名字漏守后假绿）。
    现在常量名按 verb_sets（从 AST 解析出的 名字→动作集合）展开，条件里直接写 `"click"` 也算。
    一个都认不出 → 空集，调用方据此判红。
    """
    up = test or ""
    out = set()
    for nm, vs in (verb_sets or {}).items():
        if re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(nm), up):
            out |= vs
    out |= set(re.findall(r'"([a-z]+)"', up)) & set(PS1_MOTOR_ACTIONS)
    return out


def _local_motor_status(metas):
    """动作_本地.py 的入口闸检查（m00417 第 2 条）。

    这个文件和 动作.ps1 是同一种形状：闸判在唯一入口 `run_cli` 一次，真正发键鼠的是
    `_send_input_checked` / human_move 这些 helper。所以判据不能套「每个 sink 所在函数自带闸」
    （sink 在 helper 里，helper 本来就不该再判一次），要核这五件事：

      ① run_cli 里确有闸门调用；
      ② 它坐在「动作分类」分支里（`action in MOVING` 之类）——不许连 probe/lock 这类零输入动词
         一起拦（那会让 51 个动词的行为变化，spec 边界不允许）；
      ③ 该分支拒绝时必须 return/raise（闸在但不 return = 拦了又放行）；
      ④ 闸门调用排在 run_cli 内所有「会走到 sink 的 helper」调用之前（先发后判 = 闸形同不存在）。
      ⑤ 闸的结论确实进了那个终止分支（`gate_guarded`）——2026-12-11 fix-6（review-4 C1）：
         前四道核都不读它，于是「留一行死调用、把 `if not ok_gate:` 整段删掉」在文件层仍判绿。

    返回 (ok, note, covered)：covered 是 run_cli 调用闭包里真正被入口闸守到的函数名集合——
    逐 sink 判定只认这个集合，不再用「整个文件一个开关」顶账（review-4 C1 的另一半）。
    """
    by = {m["name"]: m for m in metas}
    cli = by.get("run_cli")
    if not cli:
        return False, "动作_本地.py 里找不到 run_cli（唯一 CLI 入口），闸在哪无法确认", set()
    glines = cli.get("gate_lines") or []
    if not glines:
        return False, "run_cli 里没有闸门调用：CLI 直连发输入（无闸）", set()
    guarded = [b for b in (cli.get("gate_branch_tests") or [])
               if _guarded_verbs(b.get("test"), cli.get("verb_sets") or {})]
    if not guarded:
        return False, ("run_cli 的闸不在动作分类分支里（可能连零输入动词一起拦）："
                       "分支条件里没有任何一个动作名集合常量"), set()
    if cli.get("bad_branches"):
        return False, ("run_cli 里闸判了但分支没有 return/raise/continue/break（拦了又放行，第 %s 行）"
                       % ",".join(str(x) for x in cli["bad_branches"])), set()
    if not cli.get("gate_guarded"):
        return False, ("run_cli 的闸结论没有进入任何终止分支（守卫被删/空转/极性反转，第 %s 行）"
                       % ",".join(str(x) for x in glines)), set()
    # 会走到 sink 的函数集合（按本函数的 call_lines 逐层往上闭包）
    sink_names = set(RAW_INPUT) | {"SetCursorPos", "mouse_event"}
    senders = {m["name"] for m in metas if set(m["callees"]) & sink_names}
    changed = True
    while changed:
        changed = False
        for m in metas:
            if m["name"] not in senders and (set(m["callees"]) & senders):
                senders.add(m["name"])
                changed = True
    # 入口闸真正守到的范围：run_cli 的调用闭包（不闭包里的函数，入口闸根本走不到）
    covered = {cli["name"]}
    stack = list(cli.get("callees") or ())
    while stack:
        nm = stack.pop()
        if nm in covered or nm not in by:
            continue
        covered.add(nm)
        stack.extend(by[nm].get("callees") or ())
    # 2026-12-11 fix-4（minor）：闸守的动词集合，必须盖住「派发到发送函数」的那些动词。
    # 动词表来自 run_cli 自己的 `if action == "drag": human_drag(...)`，不是写死的常量名。
    need = {v for v, cals in (cli.get("dispatch") or {}).items() if set(cals) & senders}
    have = set()
    for b in guarded:
        have |= _guarded_verbs(b.get("test"), cli.get("verb_sets") or {})
    if need and not (need <= have):
        return False, ("闸门分支守的动词漏了会发键鼠的：%s（分支只守 %s）"
                       % (",".join(sorted(need - have)), ",".join(sorted(have)) or "空")), set()
    first_send = None
    for name, lines in (cli.get("call_lines") or {}).items():
        if name in senders:
            cand = [ln for ln in lines if ln >= cli["line"]]
            if cand and (first_send is None or min(cand) < first_send):
                first_send = min(cand)
    gate_first = min(glines)
    if first_send is not None and gate_first > first_send:
        return False, ("闸门调用在第 %d 行，排在本层发动调用（第 %d 行）之后：先发后判"
                       % (gate_first, first_send)), set()
    return True, ("run_cli 第 %d 行条件让位闸（%s），先于第 %s 行发输入"
                  % (gate_first, guarded[0]["test"][:60],
                     first_send if first_send is not None else "无")), covered


def _may_have_sink_bytes(data):
    low = data.lower()
    return any(tok in low for tok in _TOKENS_B)


def _may_have_sink(path):
    """粗筛：整份源码里连一个动手点字样都没有，就不必 ast.parse。

    2026-12-11 fix-2（m4）：全仓 11k+ 个 .py 逐个 parse 太慢；这里先按字节做子串，
    命中了才进 scan_bytes。子串判定覆盖了 _SinkVisitor 认的全部字样（Call 实参、属性名），
    所以只会多重解析、不会漏。路径版留着给外部/自证脚本调用。
    """
    try:
        with open(path, "rb") as fh:
            return _may_have_sink_bytes(fh.read())
    except OSError:
        return False


def _canon_dir(root):
    d = os.path.join(root, "工具", "界面反射")
    return d if os.path.isdir(d) else root


def _in_canon_dir(dirpath, canon_dir):
    """正本目录**及其子目录**都算正本。

    2026-12-11 fix-4（C2）：以前是 `abspath(dirpath) == canon_dir` 严格相等，
    于是 适配器/、_研究/、_test_harden/ 这些正本子目录全被当成「历史副本」只计数，
    纸牌.py:125 那种真能发键鼠的调用永远进不了 BLOCKING（review-2 的 critical-2）。
    历史副本目录（.rollback/__pycache__/temp/_tmp…）在 os.walk 时已按 SKIP_DIRS 剪掉，
    盘点-*.json 不是 .py 也进不来；这里只负责「同一条正本树」的判定。
    """
    try:
        a = os.path.normcase(os.path.abspath(dirpath))
        b = os.path.normcase(os.path.abspath(canon_dir))
        return a == b or a.startswith(b.rstrip("\\/") + os.sep)
    except (OSError, ValueError):
        return False


def _selftest_canon():
    """fix-5（review-3 m1）：兄弟目录不许算正本——纯字符串自测，不起文件系统。

    `界面反射_bak` / `界面反射2` 这种前缀相同的邻居，一旦被 startswith 少了分隔符放进来，
    它们里面的无闸旧文件会当正本判红（假红，方向安全但噪音）；反过来也说明这半行没人守。
    """
    base = os.path.join("R", "工具", "界面反射")
    cases = [(base, True), (os.path.join(base, "适配器"), True),
             (base + "_bak", False), (os.path.join("R", "工具", "界面反射2"), False),
             (os.path.join("R", "工具"), False)]
    return [d for d, want in cases if _in_canon_dir(d, base) != want]


def _reparse_point(path):
    """Windows：junction / symlink 都是 reparse point。"""
    try:
        import ctypes
        a = ctypes.windll.kernel32.GetFileAttributesW(str(path))
        return a != -1 and bool(int(a) & 0x400)
    except Exception:
        try:
            return os.path.islink(path)
        except OSError:
            return False


_PROC_CACHE = {}


def _procs_mention(path):
    """有没有正在跑的进程，命令行里带着这个路径（死副本被重新 link 回去的第一征兆）。"""
    key = os.path.normcase(path)
    if key in _PROC_CACHE:
        return _PROC_CACHE[key]
    hit = False
    try:
        import subprocess
        cmd = ("$p='%s'; @(Get-CimInstance Win32_Process | "
               "Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine.ToLower().Contains($p.ToLower()) })"
               ".Count" % path.replace("'", "''"))
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                             capture_output=True, text=True, timeout=25)
        txt = (out.stdout or "").strip().splitlines()
        hit = bool(txt) and txt[-1].strip() not in ("", "0")
    except Exception:
        hit = False
    _PROC_CACHE[key] = hit
    return hit


def _dead_copy_alive(rel, full, root):
    """死副本活体校验（fix-5，review-3 m2）。

    白名单是「今天成立」的快照。跳过之前先问三件事，任一成立就**不再跳过**并报
    BLOCKING `dead_copy_revived`：① 路径（或任一父目录）成了 junction/symlink；
    ② mtime 比正本新；③ 有进程命令行引用它。
    """
    why = []
    p = os.path.abspath(full)
    cur = p
    stop = os.path.abspath(root)
    while True:
        if _reparse_point(cur):
            why.append("路径是 junction/symlink：%s" % cur)
            break
        if os.path.normcase(cur) == os.path.normcase(stop):
            break
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    canon = os.path.join(os.path.abspath(root), "工具", "界面反射", os.path.basename(full))
    try:
        if os.path.exists(canon) and os.path.getmtime(p) > os.path.getmtime(canon) + 1:
            why.append("mtime 比正本新（副本 %.0f > 正本 %.0f）"
                       % (os.path.getmtime(p), os.path.getmtime(canon)))
    except OSError:
        pass
    if _procs_mention(p):
        why.append("有进程命令行引用这份副本")
    return bool(why), "；".join(why)


def _span_of(metas, line):
    """行号落在哪个函数体（取最内层）。没有 → None。"""
    best = None
    for m in metas:
        if m["line"] <= line <= m["end"]:
            if best is None or m["line"] >= best["line"]:
                best = m
    return best


def _reach_lines(metas, fname, depth=2, seen=None):
    """fname 的函数体 + 它（及它调用的函数，depth 层）命中的行号范围。"""
    seen = seen or set()
    if not fname or fname in seen or depth < 0:
        return set()
    seen.add(fname)
    by_name = {m["name"]: m for m in metas}
    m = by_name.get(fname)
    if not m:
        return set()
    out = set(range(m["line"], m["end"] + 1))
    for cal in m["callees"]:
        out |= _reach_lines(metas, cal, depth - 1, seen)
    return out


def check_blocking(root):
    """BLOCKING 判据。可被外部直接 import 调用并断言。"""
    root = os.path.abspath(root)
    canon_dir = os.path.abspath(_canon_dir(root))
    st_bad = _selftest_canon()
    ps1_ok, ps1_note = _ps1_gate_status(root)
    lm_ok, lm_note, lm_done = False, "没读到正本 动作_本地.py", False
    lm_covered = set()
    blocking, warn = [], []
    agg = {}              # 正本里「非通道面」的动手点数，按文件聚合
    copies = 0            # 历史副本里的动手点数，只计数
    dead = 0              # KNOWN_DEAD_COPIES 命中的文件数（不是动手点数）
    scanned = 0
    parsed = 0
    cached_hits = 0
    cache = {}
    canon_hits = {}       # 正本文件名 -> {行: [符号]}；正本文件名 -> metas
    canon_meta = {}
    # 这几个文件必须 parse（判据要读它们的函数结构），其余先粗筛（m4）。
    force_parse = set(CHANNEL_FILES)
    force_parse |= {f for f, _w, _l, _y in KNOWN_BYPASS}
    force_parse |= {f for f, _w, _l, _y in KNOWN_FLAG_BYPASS}

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith(".py") or _skip_file(fn):
                continue
            if fn in ("测试_动作通道收口.py",) or fn.startswith("测试_让位闸"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if rel in KNOWN_DEAD_COPIES:
                # 已知死副本：登记过、有证据、无人加载 → 不进任何判据，只计数（m00592 第 3 步）。
                # fix-5（review-3 m2）：跳过前先做活体校验，白名单不许「今天成立」就一直成立。
                alive, why = _dead_copy_alive(rel, full, root)
                if alive:
                    blocking.append({
                        "file": rel, "line": 0, "kind": "dead_copy_revived", "symbol": "-",
                        "func": "<module>", "own_gate": False,
                        "own_gate_note": "死副本复活（%s）：%s" % (KNOWN_DEAD_COPIES[rel][0], why),
                        "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
                else:
                    dead += 1
                continue
            scanned += 1
            try:
                with open(full, "rb") as fh:
                    data = fh.read()          # 只读一次盘：粗筛和解析都用这份字节
            except OSError:
                continue
            if fn not in force_parse and not _may_have_sink_bytes(data):
                continue
            # 同一份字节只解析一次（plugin-backups 的日快照大量是同一份文件的副本）。
            key = hashlib.sha1(data).hexdigest()
            got = cache.get(key)
            if got is None:
                parsed += 1
                sinks, metas = scan_bytes(data, rel)
                cache[key] = (rel, sinks, metas)
            else:
                cached_hits += 1
                src_rel, sinks, metas = got
                if src_rel != rel:
                    sinks = [dict(s, file=rel) for s in sinks]
            canon = _in_canon_dir(dirpath, canon_dir)
            if canon:
                # 同名文件优先取正本目录顶层的那个（KNOWN_BYPASS 按文件名查 canon_meta）。
                if fn not in canon_meta or os.path.abspath(dirpath) == canon_dir:
                    canon_meta[fn] = metas
                if fn == LOCAL_MOTOR and not lm_done:
                    lm_ok, lm_note, lm_covered = _local_motor_status(metas)
                    lm_done = True
            for s in sinks:
                # 只认「动手点自己所在函数里的闸」：调用方有闸不等于所有进入路径都有闸
                # （变异测试 M4 就是这么漏的：focus_window 拆了闸，调用方还带着闸 → 假绿）。
                gated = s["own_gate"]
                # spawn：被调方 动作.ps1 自带 Assert-Gate，对「别的工具直接 spawn」够用；
                # 但 spec 点名的通道本体要能自己回 state=refused（不靠 ps1 throw + 退出码 1），
                # 所以只有 CHANNEL_SELF_GATE 里的函数不许拿 ps1 顶账。
                if s["kind"] == "spawn" and s["func"] not in CHANNEL_SELF_GATE:
                    gated = gated or ps1_ok
                # 动作_本地.py 是「入口判一次」的形状：sink 在 helper 里，闸在 run_cli。
                # 2026-12-11 fix-6（review-4 C1）：以前是 `if fn == LOCAL_MOTOR and lm_ok: gated = True`
                # ——整个文件一个开关，把逐 sink 结论整个顶掉；而且 lm_ok 当时不读 gate_guarded。
                # 现在两件事都收紧：入口闸必须真的守住了结论（lm_ok 第⑤道核），并且只对
                # run_cli 调用闭包里的函数顶账（不闭包里的 sink，入口闸根本走不到）。
                if fn == LOCAL_MOTOR and lm_ok and s["func"] in lm_covered:
                    gated = True
                if canon:
                    canon_hits.setdefault(fn, {}).setdefault(s["line"], []).append(s["symbol"])
                if not gated and canon and (fn in CHANNEL_FILES or s["kind"] == "spawn"):
                    _note = s.get("own_gate_note")
                    if not _note and fn == LOCAL_MOTOR:
                        _note = ("动作_本地.py 入口闸不合格：%s" % lm_note if not lm_ok
                                 else "该函数不在 run_cli 的调用闭包里，入口闸守不到这一路")
                    blocking.append(dict(s, note=(_note
                        or ("被调方也没有 Assert-Gate" if s["kind"] == "spawn" and not ps1_ok
                            else "这条路上找不到闸门调用"))))
                    continue
                if not gated:
                    if canon:
                        agg.setdefault(fn, []).append((s["line"], s["symbol"], s["kind"]))
                    else:
                        copies += 1

    # KNOWN_BYPASS 对账：入口行 → 所在函数 + 下游函数 → 里面有没有动手点
    known, stale = [], []
    for f, what, line, why in KNOWN_BYPASS:
        metas = canon_meta.get(f)
        if metas is None:
            stale.append({"file": f, "line": line, "what": what, "note": "正本文件不存在，应删这一条"})
            continue
        f0 = _span_of(metas, line)
        reach = _reach_lines(metas, f0["name"]) if f0 else {line}
        hits = sorted(ln for ln in canon_hits.get(f, {}) if ln in reach)
        if hits:
            known.append({"file": f, "line": line, "what": what, "why": why,
                          "sink_lines": hits[:6]})
        else:
            stale.append({"file": f, "line": line, "what": what,
                          "note": "该入口及其下游已无动手点：要么收口了，要么行号漂了，请更新清单"})
    for f, what, line, why in KNOWN_FLAG_BYPASS:
        if f in canon_meta:
            known.append({"file": f, "line": line, "what": what, "why": why, "sink_lines": []})

    # 未收口项的归类（m00417 第 2 条）：先把「正本 vs 历史副本」分开（上面 agg 只收正本），
    # 再按动手点种类分——正本里真发输入的会直接列清单，这决定下一节点还差多少。
    detail, by_kind = {}, {}
    for f, items in sorted(agg.items()):
        kinds, syms = {}, {}
        for ln, sym, kind in items:
            kinds[kind] = kinds.get(kind, 0) + 1
            syms[sym] = syms.get(sym, 0) + 1
            by_kind[kind] = by_kind.get(kind, 0) + 1
        detail[f] = {"count": len(items), "kinds": kinds, "symbols": syms,
                     "lines": [ln for ln, _s, _k in items[:12]]}

    return {"ok": not blocking and not st_bad, "blocking": blocking,
            "selftest_canon_bad": st_bad,
            "known_bypass": known, "known_bypass_count": len(known),
            "stale_entries": stale,
            "other_ungated": {k: {"count": len(v), "lines": v[:12]} for k, v in sorted(agg.items())},
            "other_ungated_detail": detail,
            "other_ungated_by_kind": by_kind,
            "other_ungated_count": sum(len(v) for v in agg.values()),
            "copies_skipped": copies,
            "dead_copies_skipped": dead,
            "dead_copies": {k: v[0] for k, v in KNOWN_DEAD_COPIES.items()},
            "scanned": scanned,
            "parsed": parsed,
            "cached_hits": cached_hits,
            "gate_files": {"动作.ps1": ps1_note, "动作.ps1_ok": ps1_ok,
                           LOCAL_MOTOR: lm_note, LOCAL_MOTOR + "_ok": lm_ok},
            "canon_dir": canon_dir}


def _matrix_sandbox(src_canon):
    """把判定所需的最小文件集拷进一个临时目录，返回它的仓根（<tmp>/工具/界面反射）。"""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="tchk_matrix_")
    canon = os.path.join(tmp, "工具", "界面反射")
    os.makedirs(os.path.join(canon, "适配器"))
    for rel in ("反射服务.py", "目标.py", "脊髓统.py", "识屏.py", "动作_本地.py", "动作.ps1",
                os.path.join("适配器", "纸牌.py")):
        s = os.path.join(src_canon, rel)
        if os.path.exists(s):
            shutil.copy2(s, os.path.join(canon, rel))
    return tmp, canon


def _matrix_shape(src, func):
    """在源码里定位一个收口点的四样东西：闸赋值块、守卫 if 块、sink 行、守卫体缩进。"""
    tree = ast.parse(src)
    fn = None
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func:
            fn = n
            break
    if fn is None:
        return None
    assign = None
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and _is_gate_call(n.value):
            assign = (n.lineno, getattr(n, "end_lineno", n.lineno))
            break
        if isinstance(n, ast.AnnAssign) and n.value is not None and _is_gate_call(n.value):
            assign = (n.lineno, getattr(n, "end_lineno", n.lineno))
            break
    gvars, has_guard = set(), None
    if assign:
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and _is_gate_call(n.value):
                for t in n.targets:
                    gvars.update(_assigned_names(t))
    if gvars:
        for n in ast.walk(fn):
            if isinstance(n, ast.If) and _gate_verdict(n.test, gvars) == "neg" \
                    and _terminates(n.body):
                has_guard = n
                break
    if has_guard is None:
        return None
    vis = _SinkVisitor()
    for st in fn.body:
        vis.visit(st)
    sinks = sorted({ln for ln, k, s, c in vis.hits})
    first_sym = vis.hits[0][2] if vis.hits else None
    body_indent = " " * (has_guard.body[0].col_offset if has_guard.body else
                         (has_guard.col_offset + 4))
    test_txt = ast.unparse(has_guard.test)
    truthy = test_txt
    if isinstance(has_guard.test, ast.UnaryOp) and isinstance(has_guard.test.op, ast.Not):
        truthy = ast.unparse(has_guard.test.operand)
    last_sink = max(sinks) if sinks else None
    after_line = None
    if last_sink:
        for st in fn.body:
            if st.lineno <= last_sink <= getattr(st, "end_lineno", st.lineno):
                after_line = max(after_line or 0, getattr(st, "end_lineno", st.lineno))
    return {"assign": assign, "guard": (has_guard.lineno, getattr(has_guard, "end_lineno",
                                                                  has_guard.lineno)),
            "after_line": after_line,
            "sinks": sinks, "sink_sym": first_sym, "indent": " " * has_guard.col_offset,
            "body_indent": body_indent, "neg_test": test_txt, "truthy": truthy,
            "first_term": _first_terminator_line(has_guard),
            "func_end": getattr(fn, "end_lineno", len(src.splitlines())),
            "tail": fn.body[-1].lineno, "body_ind": " " * fn.body[0].col_offset}


def _first_terminator_line(ifnode):
    for st in ifnode.body:
        if isinstance(st, TERMINATORS):
            return getattr(st, "lineno", None)
    return None


def _matrix_mutate_py(src, func, form):
    """按形态改写一份源码副本；形态不适用返回 None。"""
    sh = _matrix_shape(src, func)
    if not sh or not sh["assign"] or not sh["sinks"]:
        return None
    lines = src.splitlines(keepends=True)

    def cut(a, b):
        del lines[a - 1:b]

    def put(a, b, repl):
        lines[a - 1:b] = repl

    a, b = sh["assign"]
    gl, ge = sh["guard"]
    ind = sh["indent"]
    if form == 1:                                   # ① 删闸调用
        cut(a, b)
    elif form == 2:                                 # ② 留死调用、删守卫
        cut(gl, ge)
    elif form == 3:                                 # ③ 守卫空转 `if gok: pass`
        put(gl, ge, ["%sif %s:\n" % (ind, sh["truthy"]), "%spass\n" % sh["body_indent"]])
    elif form == 4:                                 # ④ 把发送搬进守卫（拒绝时照发）
        sym = sh["sink_sym"] or "print"
        put(gl, ge, ["%sif %s:\n" % (ind, sh["neg_test"]),
                     "%s%s()\n" % (sh["body_indent"], sym)])
    elif form == 5:                                 # ⑤ 极性反转（闸为真才终止）
        put(gl, gl, ["%sif %s:\n" % (ind, sh["truthy"])])
    elif form == 6:                                 # ⑥ 闸移到 sink 之后（挪到函数体末，重缩进保证语法）
        block = lines[a - 1:b]
        cut(a, b)
        drop = len(ind) - len(sh["body_ind"])
        re = []
        for ln in block:
            if ln.strip() and ln.startswith(ind):
                re.append(sh["body_ind"] + ln[len(ind):])
            elif ln.strip() and drop > 0 and ln.startswith(" " * drop):
                re.append(sh["body_ind"] + ln[drop:])
            else:
                re.append(ln)
        at = max((sh["after_line"] or sh["tail"]) - (b - a + 1), 0)
        lines[at:at] = re
    else:
        return None
    return "".join(lines)


def _matrix_ps1(rel, form):
    """动作.ps1 的两种适用形态（它没有 if 守卫，②③④⑤ 不适用）。"""
    return None


def selftest_matrix(root):
    """对每个已收口点造六种「闸被架空」形态，逐一必须变红 —— 矩阵自己守。

    默认不跑（快档）；`--selftest-matrix` 才跑。任一格判绿 → 记 gap，进程 exit 1。
    """
    import time as _t
    t0 = _t.time()
    canon = _canon_dir(root)
    tmp, sandbox = _matrix_sandbox(canon)
    sites = [
        ("反射服务.py", "_input_job"), ("目标.py", "web_click"),
        ("目标.py", "web_click_selector"), ("目标.py", "web_type"), ("目标.py", "web_key"),
        ("脊髓统.py", "focus_window"), ("动作_本地.py", "run_cli"),
        (os.path.join("适配器", "纸牌.py"), "_fast_dbl"),
    ]
    forms = {1: "删闸调用", 2: "留死调用删守卫", 3: "守卫空转(if gok: pass)",
             4: "发送搬进守卫", 5: "极性反转(if gok: return)", 6: "闸移到sink之后"}
    cells, gaps = [], []
    for rel, func in sites:
        sand = os.path.join(sandbox, rel)
        orig = ""
        if os.path.exists(sand):
            orig = open(sand, encoding="utf-8", errors="replace").read()
        for fid, fname in forms.items():
            if not orig:
                cells.append({"site": rel + "::" + func, "form": fname, "state": "缺文件"})
                gaps.append("%s %s（文件不在沙箱）" % (rel, fname))
                continue
            try:
                mut = _matrix_mutate_py(orig, func, fid)
            except SyntaxError:
                mut = None
            if mut is None:
                cells.append({"site": rel + "::" + func, "form": fname, "state": "不适用"})
                continue
            try:
                ast.parse(mut)
            except SyntaxError as e:
                cells.append({"site": rel + "::" + func, "form": fname,
                              "state": "变异本身语法错:%s" % e.lineno})
                gaps.append("%s %s（变异语法错）" % (rel, fname))
                open(sand, "w", encoding="utf-8").write(orig)
                continue
            open(sand, "w", encoding="utf-8", newline="").write(mut)
            try:
                r = check_blocking(tmp)
            finally:
                open(sand, "w", encoding="utf-8", newline="").write(orig)
            base = os.path.basename(rel)
            hits = [x for x in r["blocking"]
                    if os.path.normcase(os.path.basename(x["file"])) == os.path.normcase(base)]
            sub = [x for x in hits if x.get("func") == func] or hits
            red = (not r["ok"]) and bool(hits)
            cells.append({"site": rel + "::" + func, "form": fname,
                          "state": "红" if red else "绿（漏）",
                          "blocking": len(r["blocking"]),
                          "sample": "%s:%s" % (sub[0]["file"], sub[0]["line"]) if sub else ""})
            if not red:
                gaps.append("%s %s" % (rel, fname))
    # 动作.ps1：①删闸调用 ②闸移到 switch 之后（其余形态它没有 if 守卫，不适用）
    ps1 = os.path.join(sandbox, "动作.ps1")
    if os.path.exists(ps1):
        orig = open(ps1, encoding="utf-8", errors="replace").read()
        ls = orig.splitlines(keepends=True)
        gate = next((i for i, s in enumerate(ls) if s.strip() == "Assert-Gate"), None)
        if gate is not None:
            start = gate
            while start > 0 and "if (" not in ls[start - 1]:
                start -= 1
            end = gate
            while end < len(ls) - 1 and ls[end].strip() != "}":
                end += 1
            sw = next((i for i, s in enumerate(ls)
                       if s.strip().lower().startswith("switch ($action")), None)
            variants = {"删闸调用": ls[:start] + ls[end + 1:],
                        "闸移到switch之后": (ls[:start] + ls[end + 1:sw + 1]
                                             + ls[start:end + 1] + ls[sw + 1:] if sw else None)}
            for fname, mut in variants.items():
                if mut is None:
                    cells.append({"site": "动作.ps1", "form": fname, "state": "不适用"})
                    continue
                open(ps1, "w", encoding="utf-8", newline="").write("".join(mut))
                try:
                    r = check_blocking(tmp)
                finally:
                    open(ps1, "w", encoding="utf-8", newline="").write(orig)
                red = (not r["ok"]) and any(x["file"].endswith("动作.ps1") or x["kind"] == "spawn"
                                            for x in r["blocking"])
                cells.append({"site": "动作.ps1", "form": fname,
                              "state": "红" if red else "绿（漏）", "blocking": len(r["blocking"]),
                              "sample": "%s:%s" % (r["blocking"][0]["file"], r["blocking"][0]["line"])
                              if r["blocking"] else ""})
                if not red:
                    gaps.append("动作.ps1 %s" % fname)
    # 识屏.py：本节点已把重试置前删掉，正本里没有动手点 —— 矩阵不适用，写清楚而不是假装绿
    cells.append({"site": "识屏.py", "form": "全部", "state": "不适用（正本无动手点，只有注释）"})
    # 沙箱复原一次并跑正本形态，确认矩阵本身不制造红
    r = check_blocking(tmp)
    ok_base = r["ok"]
    import shutil as _sh
    _sh.rmtree(tmp, ignore_errors=True)
    return {"ok": not gaps and ok_base, "gaps": gaps, "cells": cells,
            "seconds": round(_t.time() - t0, 2),
            "matrix": "%d 个收口点 × 6 形态 + 动作.ps1 2 形态" % len(sites)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="动键鼠通道收口静态检查")
    ap.add_argument("--root", default=None, help="仓根，默认脚本所在 工具\\界面反射 往上两级")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--verbose", action="store_true", help="把「其它未收口的动手点」也逐条打出来")
    ap.add_argument("--selftest-matrix", action="store_true",
                    help="跑「闸被架空」六形态变异矩阵（每个已收口点各造一遍，任一格判绿即 exit 1）")
    a = ap.parse_args(argv)
    here = os.path.dirname(os.path.abspath(__file__))
    root = a.root or os.path.dirname(os.path.dirname(here))
    if a.selftest_matrix:
        return run_matrix_cli(root)
    r = check_blocking(root)

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1

    print("== 动作通道收口（静态）  root=%s" % root)
    print("   正本目录=%s   扫了 %d 个 .py（parse %d 个，同字节复用 %d 个）"
          % (r["canon_dir"], r["scanned"], r["parsed"], r["cached_hits"]))
    print("   被调方自带闸：%s" % r["gate_files"]["动作.ps1"])
    print("   CLI 本地动作层：%s" % r["gate_files"].get(LOCAL_MOTOR, ""))
    print("-- BLOCKING 旁路（spec 1-4 通道面）：%d" % len(r["blocking"]))
    for s in r["blocking"]:
        print("   [BLOCKING] %s:%s  %s/%s  func=%s  %s"
              % (s["file"], s["line"], s["kind"], s["symbol"], s["func"], s["note"]))
    print("-- WARN 已知旁路（spec 第 9 条，不判红）：%d" % r["known_bypass_count"])
    for s in r["known_bypass"]:
        _at = ("（动手点 @ %s）" % ",".join(str(x) for x in s["sink_lines"])) if s.get("sink_lines") else ""
        print("   [WARN] %s:%s  %s%s —— %s" % (s["file"], s["line"], s["what"], _at, s["why"]))
    for s in r["stale_entries"]:
        print("   [WARN] 清单过期 %s:%s  %s —— %s" % (s["file"], s["line"], s["what"], s["note"]))
    print("-- WARN 正本里其它未收口的动手点：%d 处 / %d 个文件（不在 1-4 条通道面）"
          % (r["other_ungated_count"], len(r["other_ungated"])))
    if r.get("other_ungated_by_kind"):
        print("   按种类：%s" % ", ".join("%s=%d" % kv for kv in sorted(r["other_ungated_by_kind"].items())))
    for f, v in r["other_ungated"].items():
        if a.verbose:
            print("   [WARN] %s  %d 处：%s" % (f, v["count"], ", ".join(
                "%s(%s)" % (row[0], row[1]) for row in v["lines"])))
        else:
            print("   [WARN] %-16s %d 处" % (f, v["count"]))
    print("-- 历史副本里未收口的动手点：%d 处（非正本，只计数）" % r["copies_skipped"])
    if r.get("dead_copies_skipped"):
        print("-- 已知死副本（登记过、无人加载，整份跳过）：%d 个文件" % r["dead_copies_skipped"])
        for f, why in sorted(r.get("dead_copies", {}).items()):
            print("   [DEAD] %s  —— %s" % (f, why))
    else:
        print("   [WARN] KNOWN_DEAD_COPIES 里登记的死副本一个都没扫到：清单过期，请核对路径")
    if r.get("selftest_canon_bad"):
        print("   [SELFTEST] canon 判定自测失败：%s（兄弟目录被当正本）"
              % ", ".join(r["selftest_canon_bad"]))
    print("== 结论：%s" % ("PASS（无 BLOCKING 旁路）" if r["ok"] else "FAIL（有通道绕过闸门）"))
    return 0 if r["ok"] else 1


def run_matrix_cli(root):
    """--selftest-matrix：跑变异矩阵并把每一格打出来。"""
    m = selftest_matrix(root)
    print("== 变异矩阵  %s" % m["matrix"])
    for c in m["cells"]:
        print("   [%-6s] %-34s %-24s %s"
              % (c["state"], c["site"], c["form"], c.get("sample", "")))
    print("-- 矩阵规模：%d 格（%d 个格判红 / %d 个不适用 / %d 个缺口）"
          % (len(m["cells"]),
             sum(1 for c in m["cells"] if c["state"] == "红"),
             sum(1 for c in m["cells"] if c["state"].startswith("不适用")),
             len(m["gaps"])))
    for g in m["gaps"]:
        print("   [缺口] 矩阵缺口：%s" % g)
    print("== 结论：%s（%.2fs）" % ("PASS（每一格都变红）" if m["ok"] else "FAIL（有格判绿）",
                                 m["seconds"]))
    return 0 if m["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
