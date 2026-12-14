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

# 公共扫描面（2026-12-13 债 tst-static-scan-skipdirs-divergent）：排除表与 测试_闸门结构.py
# 共用一份，改一处两边同时生效。之前这里排 `.rollback`/`_tmp` 却没排 `plugin-backups`/`_归档`，
# 闸门档反过来排了 `_归档` 却漏 `.rollback`——同一个仓两套口径，谁改了另一份不会跟着动。
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from 扫描面 import SKIP_DIRS, hit_skip_rel, is_skip_file  # noqa: E402  (SKIP_DIRS 供 --json 自报)

# ── 扫什么、不扫什么 ────────────────────────────────────────────────────────────
# 目录级：SKIP_DIRS（公共模块）；子树级：SKIP_REL（开源\spine、插件\dsh-spine 是导出件/发行副本）；
# 文件级：is_skip_file（.bak/.orig/.pyc）。三段都走 扫描面.py，本文件不再自己写一份。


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
                 "纸牌.py",
                 # 2026-12-13（节点 dcab0a7f）：快读.py 原先不在这张表里，收口只靠 GATED_LIST 单独
                 # 对账；挂进来之后，这文件里**将来**新长出来的未收口动手点也按 BLOCKING 判红，
                 # 而不是等谁记得去 GATED_LIST 里加一行。
                 "快读.py")

# 但「必须自己带闸」的函数只有 spec 点名的四条通道本体——它们的判据要能自己回 state=refused。
# 其余 spawn 动作.ps1 的点由被调方 动作.ps1 第 18 行 Assert-Gate 兜住（spec 事实 2：全仓没有
# 绕过 dot-source 的点），所以拿 ps1 顶账成立，不算旁路。
CHANNEL_SELF_GATE = ("_input_job", "web_click", "web_click_selector", "web_type", "web_key",
                     "focus", "focus_window", "capture_window",
                     # 2026-12-13（节点 dcab0a7f）：CDP 真派发点，判据必须能自己回 refused=gate，
                     # 不许拿「下游有人兜」顶账（它不是 spawn 型，但同一口径）。
                     "click_css")

# spec 第 9 条：已知旁路。只 WARN，不判红——但「豁免对不上实现」判红（见下）。
# 2026-12-13 修债（tst-closeout-bypass-lineno-stale-warn-only）：**不再写行号**。
# 原来的形状是「文件名 + 描述 + 写死行号」：实现一改行号，豁免就悄悄对不上，而 check_blocking
# 只把它推进 stale_entries（WARN），ok 与退出码都不动 —— 真旁路就这么被放过了。
# 现在按「锚函数名」登记，对账时用 _locate_func / _reach_lines 当场重新定位：
#   (文件, 锚函数名, 人类描述, 为什么还没收口, 可核字面量或 None)
# 判据四步，任何一步不过 → stale，而 stale 会让 ok=False、exit≠0：
#   ① 文件 / 锚函数还在不在（改名、搬家 → 定位不到）
#   ② 锚函数及其下游还有没有**未带闸**的动手点（都带闸了 = 已收口，豁免该销）
#   ③ 锚函数体内有没有长出闸门调用（闸长进来了 = 豁免该删 / 改判 GATED_LIST）
#   ④ 给了字面量的，锚函数正文里还看不看得见它（动态 spawn 扫描器看不见，只能按字面量核）
KNOWN_BYPASS = [
    ("反射服务.py", "run", "/run 分支",
     "_run_job 调 run() 自己拼界面脚本路径 spawn，不走 _input_job 的让位闸（只受 动作.ps1 那道闸）",
     't.get("script"'),
    ("画面快环.py", "send_vk", "快环自己做动作", "自带输入循环，不经 动作.ps1", None),
    ("动.py", "main", "CLI 直动", "命令行直接发输入", None),
    ("快速点并验.py", "click", "直动", "点完即验，跳过脊髓", None),
    ("点网页.py", "main", "直动", "网页点击入口（A/B 两个入口都由 main 起，合并成一条）", None),
    ("探测路由.py", "main", "直动", "探测时顺手点", None),
    ("ax.py", "click", "直动", "辅助功能树里点", None),
]
# 旗标/阈值型：不是「动手点」，行里本来就没有 sink。按「锚函数 + 字面量」登记：
# 读它的那个函数里看不到这个字面量 → stale（旗标被删/改名，登记作废）。
# 注意这两个旗标就住在闸函数 guard_common 体内，所以这一张表**不做**「闸长进来了」判定：
#   (文件, 锚函数名, 字面量, 说明)
KNOWN_FLAG_BYPASS = [
    ("脊髓统.py", "guard_common", "--allow-now", "显式跳过让位闸的旗标"),
    ("脊髓统.py", "guard_common", "SPINE_IDLE_MIN", "可被环境变量改小的让位阈值"),
]

# 2026-12-13（节点 dcab0a7f）：快读.py 的写路由收口了（X-Spine-Token + 闸门.check()，闸就在
# click_css 的派发点之前）。原来 KNOWN_BYPASS 里那条 ("快读.py", "直动", 52, …) 因此消掉，
# 换成这张「必须已有闸」的表：动手点还得在（行号漂了/实现搬了要更新），且必须 own_gate，
# 否则判红——不是 WARN。想让它变回旁路，得先把这一行删掉（等于承认收口回退了）。
GATED_LIST = [
    ("快读.py", "直动", 152, "CDP Input.dispatchMouseEvent（click_css），闸在派发点之前"),
]

# 2026-12-13（fix-1 m6）：基线旧账。动作_本地.py 的 CLI 入口闸不合格是**本节点开工前就有**的
# 既存事实（基线 1462f8f 上 28 条，逐字相同），不在本节点范围（spec 第 1-4 条只收口 快读 写路由）。
# 它不放行——有 blocking 就是 FAIL；这里只把「旧账」和「这次新增」分开印，让回归能判「有没有新增绕过」。
BASELINE_BLOCKING = {
    "count": 0,
    "files": ("动作_本地.py",),
    "note": (
        "旧账已清零（2026-12-13 fix-localgate）：CLI 入口 run_cli(:786-800) 与六个公开函数"
        "（human_key/human_type/_click_btn/human_move/human_drag/human_scroll，"
        ":408/466/484/513/611/704）都已过 闸门.guard_common，原来 28 条不再成立。"
        "留这个键是让 :1806 的对账仍有基线可对——这个文件再冒出 blocking，就是新增绕过。"
    ),
}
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


def _func_facts(f, gates=frozenset()):
    """一次 ast.walk 拿全一个函数的四件事（m4：原来 _identifiers + _called_names + _gate_shape
    要各走一遍，全仓 400 个唯一文件上就是几倍的重复遍历）。

    2026-12-13（fix-webgate）：gates 是「本文件里本身就是闸的 helper 名集合」。调用它们的地方
    与直接调 闸门.xxx 同权——闸在 helper 里也算这道函数过了闸。**判据没有变松**：调用方仍然要
    自己 `if not <闸结论>: return/raise`（own_guard），并且闸调用要排在动手点之前（own_order），
    helper 不守或调用方不守都照样判红。名字魔法（把 helper 取名带「闸门」）不再是唯一出路。

    返回 (identifiers, callees, gate_call_lines, bad_branch_lines, call_lines, gate_branches,
    gate_forward_lines)；identifiers / callees 与 _identifiers / _called_names 完全同口径（判据不变）。

    2026-12-11 fix-3（m00417 第 2 条）：call_lines 记「本函数里每个被调名字出现在哪几行」，
    gate_branches 记「闸门调用坐在哪个 if 的条件分支里」——这两样是判 动作_本地.py 的入口闸
    「有没有排在发输入之前」「有没有连零输入动词一起拦」所必需的，顺手在同一次 walk 里收掉。
    """
    ids, cals, calls, ifs, gvars, gcallees = set(), set(), [], [], set(), set()

    def _is_gc(n):
        """闸调用：名字带闸门口径，或者调的是本文件里「本身就是闸」的 helper（gates）。"""
        if _is_gate_call(n):
            return True
        cn = _callee_name(n)
        return bool(cn) and cn in gates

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
            if _is_gc(n):
                calls.append(n.lineno)
                if cal_name:
                    gcallees.add(cal_name)
        elif isinstance(n, ast.If):
            ifs.append(n)
        elif isinstance(n, ast.Raise):
            has_raise = True
        if isinstance(n, ast.Assign) and _is_gc(n.value):
            for t in n.targets:
                gvars.update(_assigned_names(t))
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _is_gc(n.value):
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
    # 2026-12-13（fix-2 m2）：极性。`rc, why = 闸门.check()` 的第 1 个名字是返回码；
    # 「由返回码导出的布尔」= `gate_ok = (rc <op> <常量>)`。守卫判的就是这个布尔，
    # 于是「布尔为真是不是放行」可以从比较方向反查——方向反了，形状再像也是守反。
    gcode = set()
    for n in ast.walk(f):
        if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
            continue
        if not _is_gc(n.value):
            continue
        tg = n.targets if isinstance(n, ast.Assign) else [n.target]
        for t in tg:
            if isinstance(t, (ast.Tuple, ast.List)) and t.elts and isinstance(t.elts[0], ast.Name):
                gcode.add(t.elts[0].id)
    derived = []
    if gcode:
        for n in ast.walk(f):
            if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                continue
            v = n.value
            if not isinstance(v, ast.Compare) or len(v.ops) != 1:
                continue
            left, op, right = v.left, v.ops[0], v.comparators[0]
            if not (isinstance(left, ast.Name) and left.id in gcode
                    and isinstance(right, ast.Constant)):
                continue
            tg = n.targets if isinstance(n, ast.Assign) else [n.target]
            names = [x.id for x in tg if isinstance(x, ast.Name)]
            if not names:
                continue
            try:
                expr = ast.unparse(v)
            except Exception:
                expr = ""
            derived.append({"line": n.lineno, "names": names, "code": left.id,
                            "op": type(op).__name__, "const": right.value, "expr": expr})
    polar_bad, polar_checked = [], []
    if derived:
        for n, v in verdicts:
            if v != "neg" or not _terminates(n.body) or not _not_rewritten(n):
                continue
            nm = _neg_operand_name(n.test)
            if not nm:
                continue
            for d in derived:
                if nm not in d["names"]:
                    continue
                p = _polar_verdict(d)
                if p == "inverted":
                    polar_bad.append({"line": n.lineno, "name": nm, "derived": d,
                                      "verdict": p,
                                      "gate": GATE_CODES.get("src") or "闸门码未读到"})
                elif p == "ok":
                    polar_checked.append(n.lineno)
    guarded = bool(guarded_lines)
    gbranches = []
    for n in ifs:
        inner = [x.lineno for x in ast.walk(n) if isinstance(x, ast.Call) and _is_gc(x)]
        if not inner:
            continue
        try:
            test_txt = ast.unparse(n.test)[:120]
        except Exception:
            test_txt = ""
        gbranches.append({"if_line": n.lineno, "gate_line": min(inner), "test": test_txt})
    # 2026-12-13（fix-webgate）：把闸的结论**原样交回去**的 helper（`return 闸门.xxx(...)` /
    # `return guard_common(...)`）本身就是闸——调用它的函数才算「过了闸」。这是认「闸在 helper 里」
    # 的种子：helper 不交回结论、或调用方拿到结论不守，两条都不算收口。
    gate_forwards = sorted({n.lineno for n in ast.walk(f)
                            if isinstance(n, ast.Return) and n.value is not None
                            and _is_gate_forward_return(n.value)})
    return (ids, cals, sorted(set(calls)), sorted(set(bad)), call_lines, gbranches,
            guarded, has_raise, gcallees, guarded_lines, inverted,
            polar_bad, polar_checked, derived, gate_forwards)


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


def _callee_name(node):
    """`Call.func` 的最内层名字：`闸门_guard(...)` → "闸门_guard"，`_GATE.guard_common(...)` → "guard_common"。

    属性链取**最后一段**（属性名），不是最内层的模块名——2026-12-13 fix-webgate 修的就是这个：
    以前 `_GATE.guard_common(...)` 会返回 "_GATE"。
    """
    f = getattr(node, "func", None)
    last = ""
    while isinstance(f, ast.Attribute):
        last = f.attr
        f = f.value
    if last:
        return last
    return f.id if isinstance(f, ast.Name) else ""


# 直接把闸的结论 return 出去的那几个名字（闸门.py / 动作_本地.py 的既有口径）。
GATE_FORWARD_NAMES = frozenset({"guard_common", "guard", "check", "require",
                                "闸门_guard", "guard_screen", "guard_click"})
# 闸门模块的名字（`闸门.xxx(...)` / `_GATE.xxx(...)`）；锁回执.闸门拒 不在此列——它是回执，不是闸。
GATE_MODULE_NAMES = frozenset({"闸门", "_GATE", "GATE", "闸门模块", "_GATE_MOD"})


def _is_gate_forward_return(node):
    """`return <闸的结论>` 里的 <闸的结论>：调的是闸门模块，或调的是闸的转发名。

    2026-12-13 fix-webgate：**不能用 _is_gate_call 判**——`return 锁回执.闸门拒(...)` 名字里也有
    「闸门」，但它是回执构造器；认错就会把「返回拒绝回执」当成「闸」，helper 白名单被污染。
    """
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    last, base = "", ""
    while isinstance(fn, ast.Attribute):
        last = fn.attr
        fn = fn.value
    if isinstance(fn, ast.Name):
        base = fn.id
    if base in GATE_MODULE_NAMES:
        return True
    return (last or base) in GATE_FORWARD_NAMES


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


# ── 闸返回码语义：放行码 / 拒绝码从 闸门.py 现读（不写死）──────────────────────
# 2026-12-13（fix-2 m2）：结构判据原来的极性盲点——`gate_ok = (rc == 0)` 与 `(rc != 0)`
# 的 AST 形状一模一样（都是「闸变量比一个常量」），形状查不出方向。只有把「闸门.check()
# 的放行值是 0」这条事实**显式核对**进来，才能分出「真⇔放行」和「真⇔拒绝」。
GATE_CODES = {"allow": set(), "deny": set(), "src": "", "file": ""}


def _load_gate_codes(root):
    """读 <root>/工具/界面反射/闸门.py 里 check() 的 return，分出放行码与拒绝码。

    口径：`return (码, "")`（不带理由）＝放行；`return (码, "有理由")`＝拒绝；
    只回一个码的先记着，一个放行码都没认出来时取最小码兜底。返回 True＝读到了。
    读不到就把 GATE_CODES["allow"] 留空——极性判定一律 'unknown'（不判红，也不假绿）。
    """
    GATE_CODES.update({"allow": set(), "deny": set(), "src": "", "file": ""})
    cands = [os.path.join(root, "工具", "界面反射", "闸门.py"),
             os.path.join(root, "闸门.py")]
    p = next((c for c in cands if os.path.exists(c)), None)
    if not p:
        return False
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            tree = ast.parse(fh.read())
    except (SyntaxError, OSError):
        return False
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "check"), None)
    if fn is None:
        return False
    allow, deny, bare = set(), set(), []
    allow_at = 0
    for n in ast.walk(fn):
        if not isinstance(n, ast.Return) or n.value is None:
            continue
        v = n.value
        code, tail = None, None
        if isinstance(v, ast.Tuple) and len(v.elts) >= 2:
            a, b = v.elts[0], v.elts[1]
            if isinstance(a, ast.Constant) and isinstance(a.value, int) and not isinstance(a.value, bool):
                code = a.value
            if isinstance(b, ast.Constant) and isinstance(b.value, str):
                tail = b.value
        elif isinstance(v, ast.Constant) and isinstance(v.value, int) and not isinstance(v.value, bool):
            code = v.value
        if code is None:
            continue
        if tail is None:
            bare.append(code)
        elif tail == "":
            allow.add(code)
            allow_at = allow_at or n.lineno
        else:
            deny.add(code)
    if not allow and bare:
        allow.add(min(bare))
    if not allow:
        return False
    GATE_CODES.update({
        "allow": allow, "deny": deny,
        "src": "放行 %s / 拒绝 %s（%s check()%s）" % (
            sorted(allow), sorted(deny) or "未标", os.path.basename(p),
            " @%d" % allow_at if allow_at else ""),
        "file": p})
    return True


def _polar_verdict(d):
    """「由闸返回码导出的布尔」是不是「真 ⇔ 放行」。

    'ok'       = 真就是放行（`rc == 放行码` / `rc != 拒绝码`）
    'inverted' = 反了（`rc != 放行码` / `rc == 拒绝码`）——守卫因此守反，拒绝时照样派发
    'unknown'  = 认不准（闸门码没读出来 / 常量两头都不沾）→ 不进判据，别拿猜的判红
    """
    allow, deny = GATE_CODES["allow"], GATE_CODES["deny"]
    if not allow:
        return "unknown"
    op, c = d["op"], d["const"]
    if op in ("Eq", "Is"):
        if c in allow:
            return "ok"
        if c in deny:
            return "inverted"
        return "unknown"
    if op in ("NotEq", "IsNot"):
        if c in allow:
            return "inverted"
        if c in deny and len(deny) == 1:
            return "ok"
        return "unknown"
    return "unknown"


def _neg_operand_name(test):
    """`if not gok:` / `if gok is False:` 里被判的那个名字（不是闸布尔就 None）。"""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        test = test.operand
    if isinstance(test, ast.Name):
        return test.id
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.left, ast.Name):
        return test.left.id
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
         gcallees, guard_lines, inverted, polar_bad, polar_checked, derived,
         gate_forwards) = _func_facts(f)
        meta[f.name] = {
            "name": f.name, "line": f.lineno, "end": getattr(f, "end_lineno", f.lineno),
            "callees": cals, "gate": _has_gate(ids),
            "gate_lines": gcall, "bad_branches": gbad,
            "call_lines": clines, "gate_branch_tests": gbr,
            "gate_guarded": guarded, "raises": has_raise, "gate_callees": sorted(gcallees),
            "gate_guarded_lines": guard_lines, "gate_inverted": inverted,
            "gate_polar_bad": polar_bad, "gate_polar_ok": polar_checked,
            "gate_polar_derived": derived, "gate_forwards": gate_forwards,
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
    # 2026-12-13（fix-webgate）：认「闸在 helper 里」——本文件里**自己就是闸**的 helper
    # （自己守：gate_guarded；或把闸的结论原样 return：gate_forwards），调用它等于调闸。
    # 收敛式：helper 可能再调另一个 helper，最多三轮；每轮只重算「确实调了 helper」的函数。
    # 放水检查：调用方仍要过 own_order（闸调用在动手点之前）+ own_guard（判为假就终止），
    # helper 不守、或调用方拿到结论不守，两条都照样判红——所以这是「认得出」，不是「免检」。
    for _round in range(3):
        _helpers = {n for n, mv in meta.items()
                    if mv.get("gate_guarded") or mv.get("gate_forwards")}
        _callers_of = [n for n, mv in meta.items()
                       if n not in _helpers and (set(mv.get("callees") or ()) & _helpers)]
        if not _helpers or not _callers_of:
            break
        for _f in funcs:
            if _f.name in _helpers or _f.name not in _callers_of:
                continue
            (ids, cals, gcall, gbad, clines, gbr, guarded, has_raise,
             gcallees, guard_lines, inverted, polar_bad, polar_checked, derived,
             gate_forwards) = _func_facts(_f, gates=_helpers)
            mv = meta[_f.name]
            mv.update({
                "gate": bool(mv.get("gate")) or bool(set(cals) & _helpers),
                "gate_lines": gcall, "bad_branches": gbad,
                "gate_guarded": guarded, "gate_guarded_lines": guard_lines,
                "gate_inverted": inverted, "gate_polar_bad": polar_bad,
                "gate_polar_ok": polar_checked, "gate_polar_derived": derived,
                "gate_callees": sorted(gcallees), "gate_forwards": gate_forwards,
            })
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
        # 2026-12-13（fix-2 m2）：极性反转（`gate_ok = (rc != 0)`）——分支照样终止、形状照样像守卫，
        # 但「布尔为真」是拒绝，于是守成了「闸说停就发」。不计入 own_guard。
        pinv = [p for p in (m.get("gate_polar_bad") or []) if p["line"] < line]
        own_guard = bool(m.get("gate_guarded")) and not inv and not pinv
        own = own_ident and own_order and own_guard and not bad
        note = ""
        if own_ident and inv:
            note = ("闸在第 %s 行是反向分支（闸为真才终止），拒绝时照样往下发（极性反转）"
                    % ",".join(str(x) for x in inv))
        elif own_ident and pinv:
            _p = pinv[0]
            note = ("守卫在第 %d 行判的是 `%s`——%s，为真即拒绝；与「真 ⇔ 放行」相反（极性反转），"
                    "闸说要停的时候照样往下发" % (_p["line"], _p["derived"]["expr"], _p["gate"]))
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


# 进程探测缓存：**带 TTL**。原来是无时间戳的永久字典，跨用例把上一次的探测结果
# 直接喂给下一次（债 tst-closeout-dead-stub-and-proc-cache，2026-12-14）。现在每条记
# (结论, 时间戳)，超过 _PROC_TTL_S 重探；每个用例开头由 _reset_proc_cache() 清干净。
_PROC_CACHE = {}
_PROC_TTL_S = 60.0


def _reset_proc_cache():
    """清进程探测缓存（用例之间不许互相喂结论）。"""
    _PROC_CACHE.clear()


def _procs_mention(path):
    """有没有正在跑的进程，命令行里带着这个路径（死副本被重新 link 回去的第一征兆）。"""
    import time as _t
    key = os.path.normcase(path)
    _hit = _PROC_CACHE.get(key)
    if _hit is not None and (_t.time() - _hit[1]) < _PROC_TTL_S:
        return _hit[0]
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
    _PROC_CACHE[key] = (hit, _t.time())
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


def _gated_structure(metas, entry_line, hits):
    """GATED_LIST 的结构级佐证（2026-12-13 fix-1 m4）：不只看「附近有闸门调用」，要看闸的结论真的管到派发点。

    文本扫描抓不到「把守卫写成 `if False:` 但派发调用还在」这种架空（关键字一个没少）。
    这里改成 AST 断言三段顺序，全部落在**入口所在函数**里：
      ① 闸门调用行 ② 基于闸结论的条件（负向 `if not ok:` 优先，正向 `if ok: pass/return` 次之）
      ③ 该分支体直接终止（return / raise / continue / break，不穿透 try）
    且 ②③ 必须排在**派发点之前**。返回 (ok, note)。
    """
    m = _span_of(metas, entry_line)
    if m is None:
        return False, "GATED_LIST 的行号不在任何函数体里"
    inside = sorted(h for h in hits if m["line"] <= h <= m["end"])
    sinks = inside or sorted(hits)
    if not sinks:
        return False, "没有派发点可对账"
    first = sinks[0]
    calls = [x for x in (m.get("gate_lines") or []) if x < first]
    if not calls:
        return False, ("闸门调用不在派发点之前（派发点 @ %d 行，函数 %s 里它前面没有闸门调用）"
                       % (first, m["name"]))
    guards = [x for x in (m.get("gate_guarded_lines") or []) if calls[0] < x < first]
    inv = [x for x in (m.get("gate_inverted") or []) if calls[0] < x < first]
    bad = [x for x in (m.get("bad_branches") or []) if calls[0] < x < first]
    # 2026-12-13（fix-2 m2）：形状对不代表方向对。守卫判的布尔必须「真 ⇔ 放行」——
    # 判据拿闸门.check() 的放行码（从 闸门.py 现读）对账，`(rc != 0)` 这种极性反转在这里判红。
    pinv = [p for p in (m.get("gate_polar_bad") or []) if calls[0] < p["line"] < first]
    if pinv:
        _p = pinv[0]
        return False, ("守卫极性反转（第 %d 行判 `%s`——%s，为真即拒绝）：闸说要停的时候照样派发"
                       % (_p["line"], (_p["derived"] or {}).get("expr", "?"),
                          _p.get("gate") or "闸门码未读到"))
    if guards:
        _pok = [x for x in (m.get("gate_polar_ok") or []) if calls[0] < x < first]
        _d = (m.get("gate_polar_derived") or [{}])[0]
        _tail = ("；极性核对：`%s` 为真即放行（%s）"
                 % (_d.get("expr", "?"), GATE_CODES.get("src") or "闸门码未读到")) if _pok else ""
        return True, "闸调用 @ %d → 守卫 @ %s → 派发点 @ %d（函数 %s）%s" % (
            calls[0], ",".join(str(x) for x in guards), first, m["name"], _tail)
    if inv:
        return False, ("守卫极性反了（%s 行把「闸结论为真」当拒绝分支）——闸说要停的时候照样派发"
                       % ",".join(str(x) for x in inv))
    if bad:
        return False, ("闸判了但分支不终止（%d 行）：闸为假时派发点仍会执行" % bad[0])
    return False, ("闸调用 @ %d 行，但派发点 @ %d 行之前没有一句「闸结论为假 → 提前返回/抛错/不派发」："
                   "守卫可能被删，或被换成 if False: 这类不引用闸结论的条件" % (calls[0], first))


def _func_body_text(text, span):
    """按 meta 的 line/end 切出函数正文（1-based、end 含最后一行）。"""
    if not text or not span:
        return ""
    ls = text.splitlines()
    a = max(0, (span.get("line") or 1) - 1)
    b = max(a, span.get("end") or a + 1)
    return "\n".join(ls[a:b])


def _locate_func(metas, anchor):
    """按函数名重新定位一个函数跨度；同名取第一个（同文件同名函数在 Python 里只有一个有效）。"""
    for x in metas or ():
        if x.get("name") == anchor:
            return x
    return None


def _reconcile_bypass(ctx, fname, anchor, pattern):
    """一条 KNOWN_BYPASS 的对账。返回 (verdict, detail)，verdict ∈ {"known", "stale"}。

    2026-12-13 修债（tst-closeout-bypass-lineno-stale-warn-only）：**这里不认行号**。
    只认「锚函数名 + 这个函数里现在有什么」——函数改名/整体上移都能重新定位，
    定位不到、动手点没了、闸长进来了、字面量不见了，都是 stale（不再静默）。
    """
    metas = ctx["meta"].get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在（不在这棵树里 / 改名了）：这一条该删" % fname}
    span = _locate_func(metas, anchor)
    if span is None:
        return "stale", {"note": "锚函数 %s 在 %s 里定位不到（改名或搬走了）：豁免对不上实现，"
                                 "请重新登记锚函数名" % (anchor, fname)}
    base = {"anchor": anchor, "anchor_lines": [span.get("line"), span.get("end")]}
    own_gates = list(span.get("gate_lines") or [])
    body = _func_body_text(ctx["text"].get(fname) or "", span)
    if pattern:
        # 动态 spawn：动作脚本路径是运行时拼的，扫描器看不见这种 sink，只能按字面量核。
        if pattern not in body:
            return "stale", dict(base, note=(
                "锚函数 %s（%s:%s-%s）正文里已看不到字面量 %r：这条动态 spawn 的凭据没了，豁免作废"
                % (anchor, fname, span.get("line"), span.get("end"), pattern)))
        if own_gates:
            return "stale", dict(base, note=(
                "闸门调用已经长进锚函数 %s（%s 行）：这条豁免该删，或改判 GATED_LIST"
                % (anchor, own_gates)))
        return "known", dict(base, sink_lines=[], gate_lines=[],
                             note="按字面量核对 %r（动态 spawn，扫描器看不见）" % pattern)
    reach = _reach_lines(metas, anchor)
    # 命中只看「正本目录顶层那一份」——同一 basename 在正本子树里的旧拷贝（_bak_dpi/…）不许顶账。
    rel0 = ctx["rel"].get(fname)
    hits_map = ctx["hits"].get(rel0, {}) if rel0 else ctx["hits_by_name"].get(fname, {})
    gated_map = ctx["gated"].get(rel0, {}) if rel0 else ctx["gated_by_name"].get(fname, {})
    hits = sorted(ln for ln in hits_map if ln in reach)
    ungated = [ln for ln in hits if not gated_map.get(ln)]
    if not hits:
        return "stale", dict(base, note=(
            "锚函数 %s（%s:%s-%s）及其下游已找不到任何动手点：要么收口了，要么实现搬走了，豁免该销"
            % (anchor, fname, span.get("line"), span.get("end"))))
    if not ungated:
        return "stale", dict(base, sink_lines=hits[:6], note=(
            "锚函数 %s 的动手点（%s）现在都带闸了：收口完成，这条豁免该销"
            % (anchor, ",".join(str(x) for x in hits[:6]))))
    if own_gates:
        return "stale", dict(base, sink_lines=ungated[:6], note=(
            "闸门调用已经长进锚函数 %s（%s 行）：这条豁免该删，或改判 GATED_LIST"
            % (anchor, own_gates)))
    return "known", dict(base, sink_lines=ungated[:6], gate_lines=[])


def _reconcile_flag(ctx, fname, anchor, literal):
    """一条 KNOWN_FLAG_BYPASS 的对账：锚函数还在，且正文里还看得见那个旗标/阈值。"""
    metas = ctx["meta"].get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在：这一条该删" % fname}
    span = _locate_func(metas, anchor)
    if span is None:
        return "stale", {"note": "锚函数 %s 在 %s 里定位不到（改名/搬走）：豁免对不上实现"
                                 % (anchor, fname)}
    base = {"anchor": anchor, "anchor_lines": [span.get("line"), span.get("end")]}
    body = _func_body_text(ctx["text"].get(fname) or "", span)
    if literal not in body:
        return "stale", dict(base, note=(
            "锚函数 %s 正文里已看不到 %r：旗标被删/改名，登记作废" % (anchor, literal)))
    return "known", dict(base, sink_lines=[], gate_lines=[],
                         note="字面量 %r 仍在 %s 体内" % (literal, anchor))


def check_blocking(root):
    """BLOCKING 判据。可被外部直接 import 调用并断言。"""
    root = os.path.abspath(root)
    canon_dir = os.path.abspath(_canon_dir(root))
    # 2026-12-13（fix-2 m2）：先读闸门.check() 的放行码——极性判定靠这条事实，不靠写死的 0。
    _load_gate_codes(root)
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
    canon_gated = {}      # 正本文件名 -> {行: 该行动手点是否 own_gate}（GATED_LIST 对账用）
    canon_meta = {}
    # 2026-12-13 修债：豁免要按「锚函数正文里还有没有那个字面量」核对，所以正本还要留一份文本。
    # 只在豁免点名的文件上 decode（≤10 个），不碰 5784 个文件的常态扫描路径。
    canon_text = {}
    # 同一个 basename 在正本子树里可能有多份（例如 _bak_dpi/ 里的旧拷贝），canon_hits 按 basename
    # 合并会把旧拷贝的动手点算到正本头上（点网页.py:83 就是这么冒出来的）。豁免对账改用**相对路径**
    # 口径的这两张表：只认「正本目录顶层那一份」。
    canon_rel = {}          # basename -> 选定那一份的 rel
    canon_hits_rel = {}     # rel -> {行: [符号]}
    canon_gated_rel = {}    # rel -> {行: 该行是否 own_gate}
    _bypass_files = {f for f, _a, _w, _y, _p in KNOWN_BYPASS}
    _bypass_files |= {f for f, _a, _l, _y in KNOWN_FLAG_BYPASS}
    # 这几个文件必须 parse（判据要读它们的函数结构），其余先粗筛（m4）。
    force_parse = set(CHANNEL_FILES)
    force_parse |= {f for f, _a, _w, _y, _p in KNOWN_BYPASS}
    force_parse |= {f for f, _w, _l, _y in KNOWN_FLAG_BYPASS}
    force_parse |= {f for f, _w, _l, _y in GATED_LIST}

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        for fn in filenames:
            if not fn.endswith(".py") or is_skip_file(fn):
                continue
            if fn in ("测试_动作通道收口.py",) or fn.startswith("测试_让位闸"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if hit_skip_rel(rel_dir):
                continue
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
                    canon_rel[fn] = rel
                if fn in _bypass_files and (fn not in canon_text
                                            or os.path.abspath(dirpath) == canon_dir):
                    canon_text[fn] = data.decode("utf-8", "replace")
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
                    canon_gated.setdefault(fn, {})[s["line"]] = bool(
                        canon_gated.get(fn, {}).get(s["line"], False) or gated)
                    canon_hits_rel.setdefault(rel, {}).setdefault(s["line"], []).append(s["symbol"])
                    canon_gated_rel.setdefault(rel, {})[s["line"]] = bool(
                        canon_gated_rel.get(rel, {}).get(s["line"], False) or gated)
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

    # 2026-12-13 债 tst-static-scan-skipdirs-divergent：死副本清单里的文件可能整棵落在扫描面之外
    # （`插件/dsh-spine` 是发行副本，已在 SKIP_REL 里）。清单存在的意义就是「逐条验证它还死着」，
    # 所以这几条绕过扫描面单独补扫：文件不在了就跳过（交给「清单过期」那条告警），在就照原样判活。
    for _dead_rel in list(KNOWN_DEAD_COPIES):
        _dead_full = os.path.join(root, _dead_rel.replace("/", os.sep))
        if not os.path.exists(_dead_full):
            continue
        _alive, _why = _dead_copy_alive(_dead_rel, _dead_full, root)
        if _alive:
            blocking.append({
                "file": _dead_rel, "line": 0, "kind": "dead_copy_revived", "symbol": "-",
                "func": "<module>", "own_gate": False,
                "own_gate_note": "死副本复活（%s）：%s" % (KNOWN_DEAD_COPIES[_dead_rel][0], _why),
                "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
        else:
            dead += 1

    # KNOWN_BYPASS 对账（2026-12-13 修债）：按「锚函数名」重新定位，**不认行号**。
    # 对不上的进 stale —— 而 stale 会进 ok（见下方 return），所以豁免过期不再静默。
    known, stale = [], []
    _bypass_ctx = {"meta": canon_meta, "text": canon_text, "rel": canon_rel,
                   "hits": canon_hits_rel, "gated": canon_gated_rel,
                   "hits_by_name": canon_hits, "gated_by_name": canon_gated}
    for f, anchor, what, why, pattern in KNOWN_BYPASS:
        verdict, d = _reconcile_bypass(_bypass_ctx, f, anchor, pattern)
        row = {"file": f, "anchor": anchor, "what": what, "why": why,
               "note": d.get("note", ""), "sink_lines": d.get("sink_lines", []),
               "anchor_lines": d.get("anchor_lines", []), "gate_lines": d.get("gate_lines", []),
               "line": (d.get("anchor_lines") or [0])[0]}
        (known if verdict == "known" else stale).append(row)
    # 旗标型：按「锚函数 + 字面量」核（这一张表没有 sink，也没有「闸长进来了」这回事）。
    for f, anchor, literal, why in KNOWN_FLAG_BYPASS:
        verdict, d = _reconcile_flag(_bypass_ctx, f, anchor, literal)
        row = {"file": f, "anchor": anchor, "what": "旗标 " + literal, "why": why,
               "note": d.get("note", ""), "sink_lines": d.get("sink_lines", []),
               "anchor_lines": d.get("anchor_lines", []), "gate_lines": d.get("gate_lines", []),
               "line": (d.get("anchor_lines") or [0])[0]}
        (known if verdict == "known" else stale).append(row)

    # GATED_LIST 对账（2026-12-13, 节点 dcab0a7f）：登记为「已收口」的点，动手点必须在、
    # 且必须 own_gate。找不到动手点 = 行号漂了或实现搬了；找到但没闸 = 收口回退。两种都判红。
    gated_ok = []
    for f, what, line, why in GATED_LIST:
        metas = canon_meta.get(f)
        if metas is None:
            blocking.append({"file": f, "line": line, "kind": "gated_no_file", "symbol": "-",
                             "func": "<module>", "own_gate": False,
                             "own_gate_note": "GATED_LIST 点名的正本文件不存在，应删这一条",
                             "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
            continue
        f0 = _span_of(metas, line)
        reach = _reach_lines(metas, f0["name"]) if f0 else {line}
        hits = sorted(ln for ln in canon_hits.get(f, {}) if ln in reach)
        ungated = [ln for ln in hits if not canon_gated.get(f, {}).get(ln)]
        ok_struct, why_struct = _gated_structure(metas, line, hits)
        if not hits:
            blocking.append({"file": f, "line": line, "kind": "gated_gone", "symbol": "-",
                             "func": (f0 or {}).get("name", "<module>"), "own_gate": False,
                             "own_gate_note": "登记为已收口，但这个入口及其下游已找不到动手点："
                                              "行号漂了或实现搬了，请更新 GATED_LIST",
                             "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
        elif not ok_struct or ungated:
            # 两种都判红：①结构佐证不足（闸被架空 / 极性反了：m4 + fix-2 m2）——这条更有信息量，优先报；
            # ②通用扫描认为派发点没闸（own_gate=False）
            blocking.append({"file": f, "line": (ungated or hits)[0],
                             "kind": "gated_structure" if not ok_struct else "gated_lost", "symbol": "-",
                             "func": (f0 or {}).get("name", "<module>"), "own_gate": False,
                             "own_gate_note": (("登记为已收口，但结构佐证不足：" + why_struct)
                                               if not ok_struct else
                                               "登记为已收口，但这个动手点所在函数里没有闸（收口回退了）"),
                             "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
        else:
            gated_ok.append({"file": f, "line": line, "what": what, "why": why,
                             "sink_lines": hits[:6], "structure": why_struct})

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

    # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：入口闸不合格原来只进 gate_files
    # 读数，**不参与 ok**——于是矩阵把「动作_本地.py 的 run_cli 入口闸」删掉/挪到发送之后时，
    # 结论照样 PASS（矩阵两格判绿）。入口闸不合格就是这条通道没闸，转成 blocking。
    if not lm_ok:
        blocking.append({"file": LOCAL_MOTOR, "line": 0, "kind": "entry_gate_bad", "symbol": "-",
                         "func": "run_cli", "own_gate": False,
                         "own_gate_note": "动作_本地.py 入口闸不合格：%s" % lm_note,
                         "ancestor_gate": False, "gate_lines": [], "bad_branches": []})
    if not ps1_ok:
        blocking.append({"file": "动作.ps1", "line": 0, "kind": "ps1_gate_bad", "symbol": "-",
                         "func": "<script>", "own_gate": False,
                         "own_gate_note": "动作.ps1 的 Assert-Gate 不合格：%s" % ps1_note,
                         "ancestor_gate": False, "gate_lines": [], "bad_branches": []})

    # fix-1 m6：把 blocking 拆成「基线旧账」和「本次新增」两摞。ok 语义不动：
    # 旧账照样让 ok=False，这里只是让读数能回答「这次有没有新增绕过」。
    _base_files = tuple(BASELINE_BLOCKING["files"])
    baseline_blocking = [b for b in blocking
                         if os.path.basename(b.get("file") or "") in _base_files]
    new_blocking = [b for b in blocking
                    if os.path.basename(b.get("file") or "") not in _base_files]
    baseline_blocking_count, new_blocking_count = len(baseline_blocking), len(new_blocking)

    return {"ok": not blocking and not st_bad and not stale, "blocking": blocking,
            "selftest_canon_bad": st_bad,
            "baseline_blocking_count": baseline_blocking_count,
            "baseline_blocking": baseline_blocking,
            "baseline_expect": BASELINE_BLOCKING["count"],
            "new_blocking_count": new_blocking_count,
            "new_blocking": new_blocking,
            "known_bypass": known, "known_bypass_count": len(known),
            "gated_ok": gated_ok,
            "gated_count": len(gated_ok),
            "fastread_ungated_count": len(agg.get("快读.py", [])),
            "stale_entries": stale,
            "stale_count": len(stale),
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
            "gate_codes": {"allow": sorted(GATE_CODES["allow"]),
                           "deny": sorted(GATE_CODES["deny"]),
                           "src": GATE_CODES.get("src") or ""},
            # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：自证默认不跑，但不许静默。
            # 这里如实写 "unverified"——以前结论里根本没有这个键，读的人以为「判据已经验过了」。
            "selftest_matrix": "unverified",
            "canon_dir": canon_dir}


def _matrix_sandbox(src_canon):
    """把判定所需的最小文件集拷进一个临时目录，返回它的仓根（<tmp>/工具/界面反射）。"""
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="tchk_matrix_")
    canon = os.path.join(tmp, "工具", "界面反射")
    os.makedirs(os.path.join(canon, "适配器"))
    # 2026-12-13 修债：豁免表按锚函数名核对后，沙箱里缺任何一个被点名的文件都会凭空多出
    # STALE（而 STALE 现在判红）——所以沙箱必须把这几个文件一起拷进去，否则矩阵基线会自己造红。
    for rel in ("反射服务.py", "目标.py", "脊髓统.py", "识屏.py", "动作_本地.py", "动作.ps1",
                "画面快环.py", "动.py", "快速点并验.py", "点网页.py", "探测路由.py", "ax.py",
                "快读.py",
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
    all_assigns = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and _is_gate_call(n.value):
            all_assigns.append((n.lineno, getattr(n, "end_lineno", n.lineno)))
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _is_gate_call(n.value):
            all_assigns.append((n.lineno, getattr(n, "end_lineno", n.lineno)))
    # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：一个点里可能有**多处**闸
    # （动作_本地.py::run_cli 就有 778/788/796 三处）。只删第一处，另外两处还在守，
    # 判绿是对的——所以变异必须按「本函数内所有闸」来造，否则矩阵永远漏这两格。
    all_assigns.sort()
    assign = all_assigns[0] if all_assigns else None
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
    return {"assign": assign, "all_assigns": all_assigns,
            "guard": (has_guard.lineno, getattr(has_guard, "end_lineno",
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
    if form == 1:                                   # ① 删闸调用（本函数内所有闸，不只第一处）
        for _s, _e in sorted(sh.get("all_assigns") or [sh["assign"]], reverse=True):
            cut(_s, _e)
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
    elif form == 6:                                 # ⑥ 闸移到 sink 之后（所有闸一起挪，重缩进保证语法）
        spans = sorted(sh.get("all_assigns") or [sh["assign"]]) + [sh["guard"]]
        merged = []
        for _s, _e in sorted(spans):
            if merged and _s <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], _e))
            else:
                merged.append((_s, _e))
        moved = []
        for _s, _e in reversed(merged):
            moved.insert(0, lines[_s - 1:_e])
            del lines[_s - 1:_e]
        drop = len(ind) - len(sh["body_ind"])
        re = []
        for blk in moved:
            for ln in blk:
                if ln.strip() and ln.startswith(ind):
                    re.append(sh["body_ind"] + ln[len(ind):])
                elif ln.strip() and drop > 0 and ln.startswith(" " * drop):
                    re.append(sh["body_ind"] + ln[drop:])
                else:
                    re.append(ln)
        removed = sum(_e - _s + 1 for _s, _e in merged)
        at = max((sh["after_line"] or sh["tail"]) - removed, 0)
        lines[at:at] = re
    else:
        return None
    return "".join(lines)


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
    ap.add_argument("--selftest-gated", action="store_true",
                    help="GATED_LIST 结构佐证的反向变异自证：守卫改 if False: 必须变红，还原必须变绿")
    a = ap.parse_args(argv)
    here = os.path.dirname(os.path.abspath(__file__))
    root = a.root or os.path.dirname(os.path.dirname(here))
    if a.selftest_gated:
        return run_gated_cli(root)
    if a.selftest_matrix:
        return run_matrix_cli(root, as_json=a.json)
    _reset_proc_cache()      # 每次跑档从干净状态开始（进程探测缓存不跨跑档/跨用例）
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
              % (s["file"], s["line"], s["kind"], s["symbol"], s["func"],
                 s.get("note") or s.get("own_gate_note") or ""))
    # fix-1 m6：旧账 vs 新增分开印——回归看的是 new_blocking_count，不是总数。
    print("-- 基线旧账（BASELINE_BLOCKING=%d，来源 %s）：实际 %d 条；本次新增/非旧账：%d 条"
          % (r["baseline_expect"], "、".join(BASELINE_BLOCKING["files"]),
             r["baseline_blocking_count"], r["new_blocking_count"]))
    if r["baseline_blocking_count"] != r["baseline_expect"]:
        print("   [WARN] 旧账条目数变了（期望 %d 实际 %d）：同文件里旧账被修 or 新增了通道，"
              "两边都得人工确认后再改 BASELINE_BLOCKING"
              % (r["baseline_expect"], r["baseline_blocking_count"]))
    for s in r["new_blocking"]:
        print("   [NEW] %s:%s  %s/%s  func=%s  %s"
              % (s["file"], s["line"], s["kind"], s["symbol"], s["func"],
                 s.get("note") or s.get("own_gate_note") or ""))
    # 2026-12-13 修债（tst-closeout-bypass-lineno-stale-warn-only）：豁免改成「按锚函数名核对」，
    # 失效的单独开一节并判红——不再混在 WARN 里（原来 stale 只 WARN，读数照旧 PASS）。
    print("-- 豁免清单核对（按锚函数名对账，不认行号）：有效 %d / 失效 %d"
          % (r["known_bypass_count"], r.get("stale_count", 0)))
    for s in r["known_bypass"]:
        _at = ("（动手点 @ %s）" % ",".join(str(x) for x in s["sink_lines"])) if s.get("sink_lines") else ""
        _anc = ("[锚 %s@%s-%s]" % (s["anchor"], s["anchor_lines"][0], s["anchor_lines"][1])
                if s.get("anchor_lines") else "")
        print("   [KNOWN] %s  %s%s%s —— %s%s"
              % (s["file"], _anc, s["what"], _at, s["why"],
                 ("；" + s["note"]) if s.get("note") else ""))
    if r.get("stale_entries"):
        print("-- STALE 失效豁免（判红：豁免已经对不上实现，它声称放行的那条路没人核了）：%d"
              % len(r["stale_entries"]))
        for s in r["stale_entries"]:
            print("   [STALE] %s  锚函数=%s  —— 它原本要豁免的是：%s（%s）"
                  % (s["file"], s.get("anchor") or "?", s["what"], s["why"]))
            print("           失效原因：%s" % s["note"])
    print("-- 已收口（GATED_LIST：动手点必须在、必须带闸，违者判红）：%d" % r.get("gated_count", 0))
    for s in r.get("gated_ok", []):
        print("   [GATED] %s:%s  %s（动手点 @ %s）—— %s"
              % (s["file"], s["line"], s["what"],
                 ",".join(str(x) for x in s["sink_lines"]), s["why"]))
        if s.get("structure"):
            print("          结构佐证：%s" % s["structure"])
    print("-- 快读.py 未收口动手点（spec 第 4 条，应为 0）：%d" % r.get("fastread_ungated_count", 0))
    # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：把「判据自己没被验」这件事印出来。
    print("-- 判据自证 [未验]：本档不跑变异矩阵；--selftest-matrix 才验「把闸架空，判定会不会红」")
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
    print("== 结论：%s%s" % (
        "PASS（无 BLOCKING 旁路、豁免清单全部对得上）" if r["ok"] else "FAIL（有通道绕过闸门，或有豁免已失效）",
        "" if r["ok"] else "  —— BLOCKING %d 条 / 豁免失效 %d 条"
        % (len(r["blocking"]), r.get("stale_count", 0))))
    return 0 if r["ok"] else 1


def run_matrix_cli(root, as_json=False):
    """--selftest-matrix：跑变异矩阵并把每一格打出来。"""
    m = selftest_matrix(root)
    if as_json:
        # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：给回归/管线一个机器可读结论，
        # 值与 check_blocking 的 "selftest_matrix" 同一套（unverified / pass / fail）。
        print(json.dumps({"selftest_matrix": "pass" if m["ok"] else "fail",
                          "ok": m["ok"], "cells": len(m["cells"]),
                          "red": sum(1 for c in m["cells"] if c["state"] == "红"),
                          "gaps": m["gaps"], "seconds": round(m["seconds"], 2)},
                         ensure_ascii=False))
        return 0 if m["ok"] else 1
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


def selftest_gated_structure(root):
    """GATED_LIST 结构佐证的反向变异自证（2026-12-13 fix-1 m4）：改坏 → 红；还原 → 绿。

    在临时沙箱里只放 GATED_LIST 点名的文件，对每个已收口点跑三形态：
      ① 原样：该点是 GATED（进 gated_ok），且它不出现在 blocking 里
      ② 把守卫条件换成 `if False:`（闸门调用与派发点都留着）：必须判红，
         且归因是 gated_* / 该文件的 blocking（不是「没察觉」）
      ③ 还原（重新拷回原文件）：回到 ①
    判绿即 ok=False（自证失败）。
    """
    import shutil
    import tempfile
    tmp = tempfile.mkdtemp(prefix="tchk_gated_")
    canon = os.path.join(tmp, "工具", "界面反射")
    os.makedirs(canon)
    # ⑤ 极性判定要把闸门.check() 的放行码读进来（fix-2 m2）：沙箱里也放一份 闸门.py，
    #    否则沙箱内 _load_gate_codes 读不到、极性一律 unknown，⑤ 就永远造不出来。
    _gate_src = os.path.join(root, "工具", "界面反射", "闸门.py")
    if os.path.exists(_gate_src):
        shutil.copy2(_gate_src, os.path.join(canon, "闸门.py"))
    cells = []
    try:
        for f, what, line, _why in GATED_LIST:
            src = os.path.join(root, "工具", "界面反射", f)
            if not os.path.exists(src):
                cells.append({"file": f, "line": line, "state": "缺口", "expect": "绿",
                              "sample": "正本不存在，无法自证"})
                continue
            dst = os.path.join(canon, f)
            shutil.copy2(src, dst)
            base = check_blocking(tmp)
            hit = [g for g in base.get("gated_ok", []) if g["file"] == f and g["line"] == line]
            base_bad = [b for b in base["blocking"] if b["file"] == f]
            cells.append({"file": f, "line": line, "expect": "绿",
                          "state": "绿" if hit and not base_bad else "缺口",
                          "sample": "① 原样 gated=%d blocking=%d struct=%s"
                                    % (len(hit), len(base_bad),
                                       (hit[0].get("structure") if hit else "无")[:60])})
            # ② 守卫条件换成常量假：闸调用还在、派发点还在，只有「闸结论 → 不派发」这条链断了。
            #    只改守卫那一行的条件文本，分支体（return/raise）原样留着——这样变异只动「判据」不动「结构」。
            with open(dst, encoding="utf-8") as fh:
                lines = fh.readlines()
            _h, metas = scan_file(dst, f)
            m = _span_of(metas, line)
            guards = [x for x in (m.get("gate_guarded_lines") or []) if x] if m else []
            if not guards:
                cells.append({"file": f, "line": line, "state": "缺口", "expect": "红",
                              "sample": "找不到守卫 if 行，无法造 ② 形态"})
                shutil.copy2(src, dst)
                continue
            gl = guards[0]
            gline = lines[gl - 1]
            if not gline.rstrip().endswith(":"):
                cells.append({"file": f, "line": line, "state": "缺口", "expect": "红",
                              "sample": "守卫条件跨行（第 %d 行不以 : 结尾），本自证不造这一形态" % gl})
                shutil.copy2(src, dst)
                continue
            ind = gline[:len(gline) - len(gline.lstrip())]
            lines[gl - 1] = "%sif False:\n" % ind
            with open(dst, "w", encoding="utf-8") as fh:
                fh.writelines(lines)
            mut = check_blocking(tmp)
            mut_bad = [b for b in mut["blocking"] if b["file"] == f]
            mut_gated = [g for g in mut.get("gated_ok", []) if g["file"] == f and g["line"] == line]
            cells.append({"file": f, "line": line, "expect": "红",
                          "state": "红" if (mut_bad or not mut_gated) else "缺口",
                          "sample": "② 守卫改 if False: blocking=%d gated=%d %s"
                                    % (len(mut_bad), len(mut_gated),
                                       (mut_bad[0].get("kind") + "：" +
                                        (mut_bad[0].get("own_gate_note") or ""))[:80]
                                       if mut_bad else "无 blocking")})
            # ③ 还原
            shutil.copy2(src, dst)
            back = check_blocking(tmp)
            back_hit = [g for g in back.get("gated_ok", []) if g["file"] == f and g["line"] == line]
            back_bad = [b for b in back["blocking"] if b["file"] == f]
            cells.append({"file": f, "line": line, "expect": "绿",
                          "state": "绿" if back_hit and not back_bad else "缺口",
                          "sample": "③ 还原 gated=%d blocking=%d" % (len(back_hit), len(back_bad))})
            # ④ 守卫整块搬到派发点之后：闸调用在、守卫也在、own_gate 照样说「有闸」，
            #    但闸的结论排不到派发点前面——这个缺口只有 GATED_LIST 的结构佐证能抓（m4 的核心）。
            _h2, metas2 = scan_file(dst, f)
            m2 = _span_of(metas2, line)
            g2 = [x for x in (m2.get("gate_guarded_lines") or []) if x] if m2 else []
            sink2 = sorted({h["line"] for h in (_h2 or []) if m2 and m2["line"] <= h["line"] <= m2["end"]})
            if not g2 or not sink2:
                cells.append({"file": f, "line": line, "state": "缺口", "expect": "红",
                              "sample": "找不到守卫块或派发点，无法造 ④ 形态"})
            else:
                with open(dst, encoding="utf-8") as fh:
                    L = fh.readlines()
                gl2 = g2[0]
                ind2 = L[gl2 - 1][:len(L[gl2 - 1]) - len(L[gl2 - 1].lstrip())]
                ge = gl2
                while ge < len(L):
                    nxt = L[ge]
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip())) <= len(ind2):
                        break
                    ge += 1
                block = L[gl2 - 1:ge]
                rest = L[:gl2 - 1] + L[ge:]
                last_sink = max(sink2)
                # 删除守卫块后，派发点的新行号（1-based）
                new_pos = last_sink - len(block)
                moved = rest[:new_pos] + block + rest[new_pos:]
                with open(dst, "w", encoding="utf-8") as fh:
                    fh.writelines(moved)
                mut2 = check_blocking(tmp)
                bad2 = [b for b in mut2["blocking"] if b["file"] == f]
                cells.append({"file": f, "line": line, "expect": "红",
                              "state": "红" if bad2 else "缺口",
                              "sample": "④ 守卫搬到派发点之后 blocking=%d %s"
                                        % (len(bad2),
                                           (bad2[0].get("kind") + "：" +
                                            (bad2[0].get("own_gate_note") or ""))[:90]
                                           if bad2 else "无 blocking（结构佐证没抓住）")})
                shutil.copy2(src, dst)
            # ⑤ 极性反转（fix-2 m2）：把 `gate_ok = (rc == 0)` 改成 `(rc != 0)`——AST 形状一字不差，
            #    只有「闸的放行值是 0」这条事实能把它分开。结构级必须自己变红，不许只靠单测兜。
            _h3, metas3 = scan_file(dst, f)
            m3 = _span_of(metas3, line)
            d3 = [d for d in (m3.get("gate_polar_derived") or []) if d] if m3 else []
            ok3 = [x for x in (m3.get("gate_polar_ok") or []) if x] if m3 else []
            if not d3 or not ok3:
                cells.append({"file": f, "line": line, "state": "缺口", "expect": "红",
                              "sample": "找不到「闸返回码 → 守卫布尔」的比较，无法造 ⑤ 极性形态"})
            else:
                with open(dst, encoding="utf-8") as fh:
                    L3 = fh.readlines()
                dl = d3[0]["line"]
                raw3 = L3[dl - 1] if 0 < dl <= len(L3) else ""
                if "==" not in raw3:
                    cells.append({"file": f, "line": line, "state": "缺口", "expect": "红",
                                  "sample": "第 %d 行没有 == 可翻（%s）" % (dl, raw3.strip()[:40])})
                else:
                    L3[dl - 1] = raw3.replace("==", "!=", 1)
                    with open(dst, "w", encoding="utf-8") as fh:
                        fh.writelines(L3)
                    mut3 = check_blocking(tmp)
                    bad3 = [b for b in mut3["blocking"] if b["file"] == f]
                    g3 = [g for g in (mut3.get("gated_ok") or [])
                          if g.get("file") == f and g.get("line") == line]
                    _n3 = ""
                    for b in bad3:
                        if "极性" in (b.get("own_gate_note") or ""):
                            _n3 = b.get("own_gate_note") or ""
                            break
                    cells.append({"file": f, "line": line, "expect": "红",
                                  "state": "红" if (bad3 and not g3) else "缺口",
                                  "sample": "⑤ 极性 %s→!= blocking=%d gated=%d %s"
                                            % (d3[0]["expr"], len(bad3), len(g3),
                                               (_n3 or (bad3[0].get("own_gate_note") or "")
                                                if bad3 else "无 blocking")[:80])})
                    shutil.copy2(src, dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [c for c in cells if c["state"] != c.get("expect")]
    return {"ok": not bad and bool(cells), "cells": cells, "bad": bad}


def run_gated_cli(root):
    """--selftest-gated：GATED_LIST 结构佐证的反向变异自证（改坏→红，还原→绿）。"""
    r = selftest_gated_structure(root)
    print("== GATED_LIST 结构佐证自证（%s）" % root)
    for c in r["cells"]:
        print("   [%-4s] %s:%s  %s" % (c["state"], c["file"], c["line"], c["sample"]))
    print("== 结论：%s（%d 格）"
          % ("PASS（改坏变红、还原变绿）" if r["ok"] else "FAIL（有格没按预期变色）", len(r["cells"])))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
