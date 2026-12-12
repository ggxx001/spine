# -*- coding: utf-8 -*-
"""_测试_把握单一源_20261212.py —— 静态守护：判把握只许有一处实现（节点 f91ef855, review-3 C1）

为什么要有它：review-2 说「判把握只剩一处语义」，review-3 一读代码就发现 `目标.py` 的缓存
分支自己按 0.5 又算了一遍，而且「缺 n_hits 不清零」——同一份回执能给出两个「点不点」的答案。
这种错靠人读代码抓不住第二遍，所以写成测试：谁再并出一套阈值，这里当场红。

扫描：`工具/界面反射/**/*.py` 递归（review-4 m3：以前只 glob 顶层，`_研究/`、`sub/` 里的 *.py
完全没扫）。跳过：`__pycache__` / `.git` / `.rollback` / `temp` / `_tmp*` / `tmp*` / `_回收站` /
`_edgeprofile_*` 这些确定不是运行代码的目录，以及 `_旧版*` 存档副本；跳过项全数列在输出里。
白名单：`脊髓统.py` 里 `_low_conf` 函数的行段（由 AST 现找，不写死行号）+ 它依赖的那一个
常量 `_LOW_CONF_SCORE` 的定义。该函数之外出现下面任一条就 FAIL，打印 文件:行号 + 代码片段：

  G1 闸门比较：一边像分数（score/_sc/_hs/sc/sim/置信/把握）、另一边是**命名闸门**
     （low_conf/min_sim/_line/把握线/置信线/thr/thresh*/cut/gate/阈值）的比较——这就是
     「按数值判把握」。裸小数（`score >= 0.8`）不归 G1 管：那种排序/过滤门槛在别处一堆；
     把裸常量写进判决的由 G2/G1b 抓。
  G1b 阈值比较（review-4 m3 补的三类漏检）：分数一侧和「阈值一侧」直接比的比较表达式——
     阈值一侧认三种：① 0~1 裸小数（`return float(score) < 0.5`）；② 本文件里被赋成 0~1 小数
     的名字（`_T = 0.5` 之后 `score < _T`）；③ 全大写常量名（`score < MIN_SCORE_OK`）。
     还要同时满足两条口径（否则不算「判把握」）：
       · **判决位置**：比较的值被当判决用——`return <比较>`，或 `if <比较>:` 的体里直接
         return/raise/continue/break（闸门）。列表推导/生成器里的过滤、`all(… for …)`、
         赋给非判决名的中间量不算：那是「挑候选」，不是「点不点」。
       · **朴素分数**：分数一侧是变量/属性/下标/调用；加权算式（`score * penalty <= 0.5`）
         不算——那是另一个量。
     放过：区间检查（`0.0 <= score <= 1.0`）、阈值一侧已经是命名闸门（交给 G1，不重复报）。
     2026-12-12 实测：不限定「判决位置」时全库 9 处分数过滤会被一起抓（视觉定位.py:280、
     解析器v0.py:123、脊髓统.py:2967 的降权、读屏.py:359 等），那些都不是点不点；限定后真扫 0 违规。
  G1c 相等/不等号拐个弯（review-6 C1）：G1/G1b 只认 Lt/LtE/Gt/GtE，把线夹一下再比就漏——
      一侧是 min/max/sorted/round/clamp 调用、另一侧是裸分数（return score == min(score, 0.9)），
      不看比较符是哪个，一律算「自己算」。
  G1d 先算差值再比（review-6 C1）：_d = score - 0.9 之后再 return _d < 0——差值不叫 score、
      名字也看不出是线，所以按形状抓：BinOp（一边分数、另一边 0~1 小数，+ - * /）的结果进了比较。
  G1e 线从外面传进来（review-6 C1）：阈值一侧是调用（score < _get_thr()，不是白名单常量/
      属性）或本函数形参（def f(score, limit): return score < limit），以及函数默认参数里藏的
      小数（def f(score, min_score=0.9)——以前 ast.arguments.defaults 根本没读）。分数一侧只认
      裸 Name/Attribute：float(it.get("score", 1.0)) < min_score（识屏.py:349）是档头写明的
      「引擎侧逐条标注线」，不在此列。
  G2 判决赋值：目标名像判决（low_conf / _hl / _low）或字典键是 low_confidence，而值里带
     比较或 0~1 小数常量——这就是「自己算出一个把握结论」，必须改成调用
     _low_conf/_low_conf_shared。唯一放行：脊髓统.py 里的 `_LOW_CONF_SCORE = 0.90`。
  G3 调用点还在：目标.py 必须至少调用一次 _low_conf_shared，脊髓统.py/识屏.py 必须至少
     各调用一次 _low_conf——防的是「把唯一实现删了就没人违规」这种空过。

口径（review-4 m3 要求别写得太强）：本档只抓「**静态能看见的**按数值判把握」——比较表达式与
判决赋值。动态构造的比较（`eval`、`operator.lt` 拼出来、配置里给一串阈值再循环）不在覆盖范围，
命中为 0 不等于「绝无第二套阈值」，只等于「这三类写法没了」。
同一行只报一次（G1/G1b/G1c/G1d/G1e/G2 会指向同一处违规，去重后再数命中样本）。
自检给「期望表」：每条样本写 文件:行号 / 期望抓到或不许抓 / 实际 / 片段，少抓一条或误抓反例
都打「不符」并 rc=1（review-6 C1：四类绕过形状 + 形参默认值 + 8 条阳性对照 + 1 条反例对照）。

不在本档判的：识别引擎侧那条逐条标注线（识屏.KEEP_LOW_LINE），它只当参数传给 _low_conf，
不决定点不点；它一旦自己比数字，G1/G2 立刻命中。

用法：
  python _测试_把握单一源_20261212.py             # 扫真实目录
  python _测试_把握单一源_20261212.py --verbose    # 顺带列出每条违规
  python _测试_把握单一源_20261212.py --selftest   # 自检：期望表逐条比对，不符即 rc=1
退出码：全过 0，有 FAIL 1。最后一行是 {"pass":N,"total":M,...}，回归.py 按这个读。
"""
import ast
import glob
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SELF = os.path.abspath(__file__)
JUDGE_FILE_NAME = "脊髓统.py"
JUDGE_FUNC = "_low_conf"
SHARED_FUNC = "_low_conf_shared"
SKIP_PREFIX = ("_旧版",)

RE_SCORE = re.compile(r"(score|\b_sc\b|\b_sc_\b|\bsc\b|\b_hs\b|sim|置信|把握)", re.I)
RE_LINE = re.compile(r"(low_conf|min_sim|\b_line\b|把握线|置信线|\bthr\b|\bthresh\w*|\bcut\b|\bgate\b|阈值)", re.I)
RE_VERDICT = re.compile(r"(low_conf|\b_hl\b|\b_low\b)", re.I)
RE_UPPER = re.compile(r"^[A-Z][A-Z0-9_]{1,}$")     # MIN_SCORE_OK / _T_THRESH 这类「改名常量」

# review-4 m3：递归扫描时要跳过的目录（不是运行路径 / 不是源码）。
#   只跳「确定不是运行代码」的：字节码、版本库、回滚区、本档自己的临时目录、浏览器 profile。
#   `_研究/` 以前没扫过，复审点名要覆盖——现在照扫（研究稿里的违规也算数，说明它离运行代码太近）。
SKIP_DIRS = {"__pycache__", ".git", ".rollback", "temp", "_tmp", "_tmp_macrotest", "_回收站",
             "_edgeprofile_测试", "_edgeprofile_画布"}
SKIP_DIR_PREFIX = ("tmp",)                        # tmp0vyza7y9 / tmpptnusjqx 这类残留临时目录


# ---------------------------------------------------------------- 小工具

def _read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def _src_lines(path):
    return _read(path).splitlines()


def _snippet(lines, lineno, width=110):
    try:
        return (lines[lineno - 1] or "").strip()[:width]
    except Exception:
        return ""


def _names(node):
    """子树里的标识符 / 属性名 / 字符串常量：用来判「像不像分数、像不像闸门、像不像判决」。"""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.append(n.id)
        elif isinstance(n, ast.Attribute):
            out.append(n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
    return out


def _looks(node, rx):
    return any(rx.search(x) for x in _names(node))


def _is_unit_float(node):
    return (isinstance(node, ast.Constant) and isinstance(node.value, float)
            and not isinstance(node.value, bool) and 0.0 < node.value < 1.0)


def _lineish(node):
    """「闸门」只认命名的线，不认裸小数——见文件头说明。"""
    return _looks(node, RE_LINE)


def _has_number(node):
    return any(_is_unit_float(n) for n in ast.walk(node))


def _has_compare(node):
    return any(isinstance(n, ast.Compare) for n in ast.walk(node))


def _target_names(t):
    if isinstance(t, ast.Name):
        return [t.id]
    if isinstance(t, ast.Attribute):
        return [t.attr]
    if isinstance(t, ast.Subscript):
        return [c.value for c in ast.walk(t)
                if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    return []


def _unit_names(tree):
    """本文件里被赋成 0~1 小数的名字：`_T = 0.5` 之后 `score < _T` 也算「按数值判」。

    review-4 m3 的第 2 类漏检就是这个——把阈值改个名字就够了，所以阈值一侧不能只认
    「长得像闸门」的标识符，还得认「谁被赋成了 0~1 的小数」。赋值链（`_A = _B = 0.5`）都收。
    review-6 C1（G1e 后半）：**函数默认参数**里藏的线同样算——`def f(items, min_score=0.9)`
    之后 `score < min_score` 以前完全看不见（`ast.arguments.defaults/kw_defaults` 不在
    Assign/AnnAssign 里），现在一起并进来。

    review-7 C1（本轮）：复审实测「阈值从容器/解包取」整类漏检，四类写法必须一起收：
      ① 容器字面量   `_T = {"k": 0.8}` / `_T = (0.8, 0.9)` → `score < _T["k"]`、`score < _T[0]`
      ② 解包赋值     `lo, hi = 0.8, 0.9`                  → `score < hi`
      ③ 名字引用容器 `t = _T["k"]`                        → `score < t`
    做法：先把「容器名」（字典/列表/元组/集合字面量里含 0~1 小数的赋值目标）与「解包出来的
    名字」收进 out，再按「下标/别名」做不动点迭代（≤6 轮），让 `t = _T["k"]`、`u = t` 这类
    中间变量也被认成阈值。阈值一侧的判据在 `_thresholdish()` 里补 Subscript 一支。
    """
    out = set()
    pairs = []          # (赋值目标, 右值)
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            pairs.extend([(t, n.value) for t in n.targets])
        elif isinstance(n, ast.AnnAssign) and n.value is not None:
            pairs.append((n.target, n.value))
        # 函数默认参数：`def f(score, min_score=0.9)` → min_score 也是「赋成 0~1 小数的名字」
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args
            _pos = list(getattr(a, "posonlyargs", [])) + list(a.args)
            for _arg, _dflt in zip(_pos[len(_pos) - len(a.defaults):] if a.defaults else [], a.defaults or []):
                if _is_unit_float(_dflt):
                    out.add(_arg.arg)
            for _arg, _dflt in zip(a.kwonlyargs, a.kw_defaults or []):
                if _dflt is not None and _is_unit_float(_dflt):
                    out.add(_arg.arg)
    # ① 直给小数 / ② 容器字面量（含 0~1 小数）/ ③ 解包赋值（逐元素是 0~1 小数）
    for t, v in pairs:
        if _is_unit_float(v) and isinstance(t, ast.Name):
            out.add(t.id)
            continue
        if isinstance(v, (ast.Dict, ast.List, ast.Tuple, ast.Set)) and _has_number(v):
            if isinstance(t, ast.Name):
                out.add(t.id)        # 容器名本身也收：它装的就是线，下标取值/整只透传都算
                continue
            # 目标不是单个名字（`lo, hi = 0.8, 0.9` 这类解包）→ 交给下面的逐元素规则
        if (isinstance(t, (ast.Tuple, ast.List)) and isinstance(v, (ast.Tuple, ast.List))
                and len(t.elts) == len(v.elts)):
            for _te, _ve in zip(t.elts, v.elts):
                if isinstance(_te, ast.Name) and _is_unit_float(_ve):
                    out.add(_te.id)
    # ④ 名字引用容器 / 别名链：`t = _T["k"]`、`u = t` —— 不动点迭代到不再增长
    for _ in range(6):
        _before = len(out)
        for t, v in pairs:
            _refs = False
            if isinstance(v, ast.Subscript) and isinstance(v.value, ast.Name) and v.value.id in out:
                _refs = True
            elif isinstance(v, ast.Name) and v.id in out:
                _refs = True
            if _refs:
                for _te in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]):
                    if isinstance(_te, ast.Name):
                        out.add(_te.id)
        if len(out) == _before:
            break
    return out


def _thresholdish(node, unit_names):
    """「比较的另一边像不像阈值」：命名闸门 / 0~1 裸小数 / 本文件里赋成小数的名字 / 全大写常量 /
    装着小数的容器下标（review-7 C1）。

    四类漏检各对应一支：
      · `return score < 0.5`            → 裸小数（`_is_unit_float`）
      · `_T = 0.5` 之后 `score < _T`    → 本文件里赋成小数的名字（`unit_names`）
      · `score < MIN_SCORE_OK`          → 全大写常量名（阈值常量改名挡不住）
      · `score < _T["k"]` / `_T[0]`     → 名的容器下标（容器名由 `_unit_names()` 收进 unit_names）
    """
    if _lineish(node) or _is_unit_float(node):
        return True
    if isinstance(node, ast.Name):
        if node.id in unit_names:
            return True
        if RE_UPPER.match(node.id):
            return True
    # review-7 C1：容器下标取值——`_T["k"]` / `_T[0]`，容器名在 unit_names 里就认。
    if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
            and node.value.id in unit_names):
        return True
    return False


def _score_arms(node):
    """比较表达式里的「分数侧」与「另一边」，用于 G1b；两边都像分数时返回 None（那是判分差）。"""
    arms = [node.left] + list(node.comparators)
    score = [a for a in arms if _looks(a, RE_SCORE)]
    other = [a for a in arms if a not in score]
    if not score or not other:
        return None, []
    return score, other


# 分数一侧必须是「朴素取值」：变量 / 属性 / 下标 / 调用 / 常量。
# 加权算式（`_score5 * _pen5 <= 0.5`）不算——那是另一个量（历史成功率降权），不是原始把握分。
_PLAIN_SCORE = (ast.Name, ast.Attribute, ast.Call, ast.Subscript, ast.Constant)


def _plain_score(node):
    return isinstance(node, _PLAIN_SCORE)


# 阈值型名字：`min_score` / `minscore` / `score_thr` 也匹配 RE_SCORE（都含 "score"），
# 不排掉就分不清哪边是分数、哪边是线——`if float(hit.get("score") or 0) < minscore:`
# （快读.py:247，网页快读的 0~100 相似度，不是本档的 0~1 把握线）就是这么被误报的。
RE_THR_NAME = re.compile(r"(?:min|max|low|high|best)[_ ]?score|score[_ ]?(?:thr|min|max|floor|"
                         r"limit|bar|line|cut)|(?:^|_)(?:thr|threshold)$", re.I)


def _scoreish(node):
    """「这是分数」的判定：像分数、且不是阈值型名字。G1c/G1d/G1e 用它分边（G1/G1b 口径不动）。"""
    if isinstance(node, ast.Name):
        return bool(RE_SCORE.search(node.id)) and not RE_THR_NAME.search(node.id)
    if isinstance(node, ast.Attribute):
        return bool(RE_SCORE.search(node.attr)) and not RE_THR_NAME.search(node.attr)
    return bool(_looks(node, RE_SCORE))


# ---------------------------------------------------------------- review-6 C1：三支结构判据
# 复审实测：旧口径只认「Lt/LtE/Gt/GtE + 阈值一侧长得像线/是裸小数/是改名常量」，
# 于是四类写法全部漏抓（`return score < limit`、`score == min(score, 0.9)`、
# `_d = score - 0.9; return _d < 0`、`score < _get_thr()`）。下面三支按**形状**判，
# 不按名字黑名单判——换个名字、把阈值交给 min() 夹一下、先算差值、把线做成函数调用，
# 都还是「自己按数值判把握」。

# G1c 认的「夹一下再比」函数：相等号/不等号拐个弯的常见伪装
_SCORE_CALLS = {"min", "max", "sorted", "round", "clamp"}


def _call_name(node):
    f = getattr(node, "func", None)
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _has_scoring_call(node):
    """子树里有没有 min/max/sorted/round/clamp 调用——`score == min(score, 0.9)` 的「拐个弯」。"""
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and _call_name(n) in _SCORE_CALLS:
            return True
    return False


def _is_delta_binop(node):
    """`score - 0.9` / `score * 1.1` 这种「分数与 0~1 小数算差值」——差值再进比较就是拐个弯的阈值。"""
    if not isinstance(node, ast.BinOp):
        return False
    if not isinstance(node.op, (ast.Sub, ast.Add, ast.Mult, ast.Div)):
        return False
    sides = [node.left, node.right]
    score = [s for s in sides if _scoreish(s)]
    other = [s for s in sides if s not in score]
    if not score or not other:
        return False
    return any(_is_unit_float(o) for o in other)


def _enclosing_params(node, parents):
    """所在函数的形参名集合（G1e：阈值一侧是形参＝线由调用方传进来，照样是「按数值判」）。"""
    cur, up = parents.get(id(node)), 0
    while cur is not None and up < 12:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = cur.args
            names = set()
            for grp in (getattr(a, "posonlyargs", []), a.args, a.kwonlyargs):
                names.update(x.arg for x in grp)
            if a.vararg is not None:
                names.add(a.vararg.arg)
            if a.kwarg is not None:
                names.add(a.kwarg.arg)
            return names
        cur = parents.get(id(cur))
        up += 1
    return set()


def _used_names(node):
    return set(n.id for n in ast.walk(node) if isinstance(n, ast.Name))


def _gate_body(body, depth=0):
    """这段体一旦执行就离开（return/raise/continue/break）→ 它所在的 if 是闸门，不是过滤器。"""
    if depth > 3:
        return False
    for st in body:
        if isinstance(st, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return True
        if isinstance(st, ast.If) and _gate_body(st.body, depth + 1):
            return True
    return False


def _assign_then_returned(node, parents, depth=0):
    """`_ok = score >= 0.9` 之后 `return _ok`：判决先存变量、再由 return 交出去。

    review-5 m1 的第 4 类漏检就是这个形状——`_verdict_context` 以前只认「比较直接坐在
    Return/If 里」，父节点是 Assign 就 continue，于是先存变量再返回完全抓不到。真实库里
    有一模一样的写法（`元素库回归.py:94 passed = bool(… and score >= 0.8)`）。
    口径边界（故意收窄，免得把统计用的 `passed` 也算成判把握）：
      · 只认「变量随后被 **return** 交出去」——`passed = …; if passed: hit+=1` 这种
        自己消费的统计变量不在本档判（见 selftest 里的反例对照）；
      · 变量必须真的出现在 return 的表达式里（`return _ok` / `return not _ok`）；
      · 只往上找 ≤12 层的所属函数，找不到（模块级赋值）就不认。
    """
    if depth > 3:
        return False
    p = parents.get(id(node))
    if not isinstance(p, (ast.Assign, ast.AnnAssign)):
        return False
    targets = p.targets if isinstance(p, ast.Assign) else [p.target]
    names = set()
    for t in targets:
        names.update(_target_names(t))
    if not names:
        return False
    cur, up = p, 0
    while cur is not None and up < 12:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            break
        cur = parents.get(id(cur))
        up += 1
    if cur is None:
        return False
    for st in ast.walk(cur):
        if isinstance(st, ast.Return) and st.value is not None:
            for x in ast.walk(st.value):
                if isinstance(x, ast.Name) and x.id in names:
                    return True
    return False


def _verdict_context(node, parents, depth=0):
    """比较表达式的值是不是被当成「判决」用（review-4 m3 的口径边界）。

    认四种判决位置：
      ① `return score < 0.5`（Return 值，含 return 里的 and/or）；
      ② `if score < _T: return/raise/continue/break`（闸门 if，体里直接离开）；
      ③ 比较本身作为 if/while 的全部条件（同上，需体里直接离开）；
      ④ `_ok = score < 0.55` + `return _ok`（review-5 m1：先存变量再返回）。
    不认：列表推导/生成器里的过滤（`[c for c in cs if c["score"] >= 0.5]`）、`all(… for …)`、
    赋给统计名的中间量（`passed = …; if passed: hit += 1`）——那是「挑候选/记账」，不是「点不点」。
    """
    if depth > 6:
        return False
    p = parents.get(id(node))
    if p is None:
        return False
    if isinstance(p, ast.Return):
        return True
    if isinstance(p, (ast.BoolOp, ast.UnaryOp, ast.IfExp, ast.Compare)):
        return _verdict_context(p, parents, depth + 1)
    if isinstance(p, (ast.If, ast.While)):
        return _gate_body(p.body)
    if isinstance(p, (ast.Assign, ast.AnnAssign)):
        return _assign_then_returned(node, parents)
    return False


# ---------------------------------------------------------------- 扫描

def _find_py(root):
    """递归收 *.py（review-4 m3：以前只 glob 顶层，子目录里的判决逻辑完全没扫）。"""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS and not d.startswith(SKIP_DIR_PREFIX))
        for fn in sorted(filenames):
            if fn.endswith(".py"):
                out.append(os.path.join(dirpath, fn))
    return out


def scan(root, verbose=False):
    """扫 root 下的 *.py，返回 (pass, total, fails, scanned, skipped, span)。"""
    root = os.path.abspath(root)
    judge_file = os.path.join(root, JUDGE_FILE_NAME)
    fails = []
    checks = [0]
    passed = [0]

    def ok(cond, why):
        checks[0] += 1
        if cond:
            passed[0] += 1
            return True
        fails.append(why)
        print("    FAIL: %s" % why)
        return False

    span = None
    if os.path.exists(judge_file):
        try:
            tree = ast.parse(_read(judge_file))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == JUDGE_FUNC:
                    span = (node.lineno, getattr(node, "end_lineno", node.lineno))
                    break
        except Exception as e:
            ok(False, "%s 解析不了（语法错？）：%s: %s" % (JUDGE_FILE_NAME, type(e).__name__, e))
    ok(os.path.exists(judge_file),
       "找不到 %s——判把握的唯一实现不在了，白名单无从谈起" % JUDGE_FILE_NAME)
    ok(span is not None,
       "在 %s 里找不到 %s() 函数——要么改名了，要么被删了" % (JUDGE_FILE_NAME, JUDGE_FUNC))

    files, skipped = [], []
    for p in _find_py(root):
        base = os.path.basename(p)
        rel = os.path.relpath(p, root).replace("\\", "/")
        if os.path.abspath(p) == SELF:
            skipped.append(rel + "(本档)")
            continue
        if base.startswith(SKIP_PREFIX):
            skipped.append(rel + "(存档副本)")
            continue
        files.append(p)

    calls = {}  # 相对路径 → 该文件里调用 _low_conf / _low_conf_shared 的次数
    for p in files:
        base = os.path.basename(p)
        rel = os.path.relpath(p, root).replace("\\", "/")
        in_judge = os.path.abspath(p) == os.path.abspath(judge_file)
        try:
            tree = ast.parse(_read(p))
        except Exception as e:
            ok(False, "%s 解析不了（语法错？）：%s: %s" % (base, type(e).__name__, e))
            continue
        lines = _src_lines(p)
        _units = _unit_names(tree)
        parents = {}
        for _n in ast.walk(tree):
            for _c in ast.iter_child_nodes(_n):
                parents[id(_c)] = _n
        reported = set()

        def allowed(lineno):
            return bool(in_judge and span and span[0] <= lineno <= span[1])

        def flag(kind, lineno, msg):
            """同一行只报一次：G1/G1b/G2 可能指向同一处违规，重复行会把「命中样本数」虚增。"""
            if lineno in reported:
                return
            reported.add(lineno)
            ok(False, "%s %s" % (kind, msg))

        # --- G1：闸门比较 ---
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            if not any(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops):
                continue
            rights = list(node.comparators)
            hit = (_looks(node.left, RE_SCORE) and any(_lineish(r) for r in rights)) or \
                  (any(_looks(r, RE_SCORE) for r in rights) and _lineish(node.left))
            if hit and not allowed(node.lineno):
                flag("G1 闸门比较跑到白名单外：", node.lineno,
                     "%s:%d  `%s`（按数值判把握只许在 %s() 里）"
                     % (base, node.lineno, _snippet(lines, node.lineno), JUDGE_FUNC))

        # --- G1b：分数直接和裸小数 / 改名常量 / 变量阈值比（review-4 m3 的三类漏检） ---
        # 与 G1 的分工：G1 抓「名字像闸门」，G1b 抓「名字不像但值是阈值」。
        # 不重复报同一条：阈值一侧是命名闸门的交给 G1；同在一行的交给 flag() 去重。
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            if not any(isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops):
                continue
            score, other = _score_arms(node)
            if not score:
                continue
            # 区间检查（`0.0 <= score <= 1.0` / clamp）不是判决：两端都是裸小数就放过。
            if len(node.comparators) >= 2 and all(_is_unit_float(a) for a in other):
                continue
            if any(_lineish(a) for a in other):
                continue        # 已由 G1 报
            if not any(_thresholdish(a, _units) for a in other):
                continue
            if not all(_plain_score(a) for a in score):
                continue        # 加权算式不是原始把握分（如历史成功率降权）
            if not _verdict_context(node, parents):
                continue        # 挑候选的过滤/排序不算判决（口径写在文件头）
            if allowed(node.lineno):
                continue
            flag("G1b 分数与阈值直接比较（裸小数/改名常量/变量阈值）：", node.lineno,
                 "%s:%d  `%s`（判把握只许调 %s()，别自己算）"
                 % (base, node.lineno, _snippet(lines, node.lineno), JUDGE_FUNC))

        # --- G1c：相等号/不等号「拐个弯」——一侧被 min/max/sorted/round/clamp 夹一下再比 ---
        # review-6 C1 的第 1 类漏检：`return score == min(score, 0.9)`。旧口径只认 Lt/LtE/Gt/GtE，
        # Eq/NotEq 直接跳过；这条不看比较符是哪个，只看「有一边是夹值调用、另一边像分数」。
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            arms = [node.left] + list(node.comparators)
            call_arms = [a for a in arms if _has_scoring_call(a)]
            if not call_arms:
                continue
            score_arms = [a for a in arms if a not in call_arms and _scoreish(a)]
            if not score_arms or not all(_plain_score(a) for a in score_arms):
                continue        # 没有像分数的一侧 / 那是加权算式，不是原始把握分
            if not _verdict_context(node, parents):
                continue        # 与 G1b 同一条口径：挑候选的过滤不算「点不点」
            if allowed(node.lineno):
                continue
            flag("G1c 相等/不等号拐个弯（min/max/sorted/round/clamp 夹一下再比）：", node.lineno,
                 "%s:%d  `%s`（判把握只许调 %s()，把线夹一下再比一样是自己算）"
                 % (base, node.lineno, _snippet(lines, node.lineno), JUDGE_FUNC))

        # --- G1d：先把「分数 - 阈值」算成差值，再拿差值比 ---
        # review-6 C1 的第 3 类漏检：`_d = score - 0.9` + `return _d < 0`。差值不叫 score，名字
        # 也看不出是线，所以按「形状」抓：BinOp（一边像分数、另一边 0~1 小数）的结果进了 Compare。
        _delta_lines = {}   # 变量名 → 那次算差值的行号
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                _val, _tgts = node.value, node.targets
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                _val, _tgts = node.value, [node.target]
            else:
                continue
            for _sub in ast.walk(_val):
                if not _is_delta_binop(_sub):
                    continue
                for _t in _tgts:
                    for _nm in _target_names(_t):
                        _delta_lines[_nm] = _sub.lineno
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            _hit_lines = set(_sub.lineno for _sub in ast.walk(node) if _is_delta_binop(_sub))
            _names_here = _used_names(node)
            for _nm, _ln in _delta_lines.items():
                if _nm in _names_here:
                    _hit_lines.add(_ln)
            for _ln in sorted(_hit_lines):
                if allowed(_ln):
                    continue
                flag("G1d 分数减阈值后拿差值再判：", _ln,
                     "%s:%d  `%s`（差值再比＝阈值换个写法，仍要改成 %s()）"
                     % (base, _ln, _snippet(lines, _ln), JUDGE_FUNC))

        # --- G1e：阈值一侧是「调用」或「本函数形参 / 形参默认值」——线既不是常量也不是命名闸门 ---
        # review-6 C1 的第 2/4 类漏检：`return score < _get_thr()`、`def f(score, limit): return
        # score < limit`、`def f(score, min_score=0.9): return score < min_score`。前者的线藏在函数里，
        # 后两者由调用方传进来；名字既不像闸门也不像小数，旧口径完全看不见。
        # 注意 `min_score` 本身匹配 RE_SCORE（含 "score"），不能靠「哪边像分数」分边——改按
        # 「哪边是阈值候选」（调用 / 形参 / 默认值里藏的小数）分边；裸小数常量留给 G1b。
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            arms = [node.left] + list(node.comparators)
            if len(arms) < 2:
                continue
            _params = _enclosing_params(node, parents)
            # 分数一侧只认「裸的名字/属性」：G1e 问的是「这条线从外面传进来了吗」，所以比较对象得
            # 是引擎刚给的那个数。`float(it.get("score", 1.0)) < min_score`（识屏.py:349，引擎侧
            # 逐条标注线）这类「先把字段取出来再钳」属于档头写明的「不在本档判」范围，不在此列。
            _scores = [a for a in arms if isinstance(a, (ast.Name, ast.Attribute)) and _scoreish(a)]
            if not _scores:
                continue        # 没有裸的、非阈值型的分数一侧
            _thr_arms = [a for a in arms if a not in _scores
                         and ((isinstance(a, ast.Call) and not _has_scoring_call(a))
                              or (isinstance(a, ast.Name) and (a.id in _params or a.id in _units)))]
            if not _thr_arms:
                continue        # 没有「调用/形参/默认值」形状的线（裸小数常量留给 G1b）
            if any(_lineish(a) for a in _thr_arms):
                continue        # 已由 G1 报（命名闸门）
            if any(_is_unit_float(a) for a in _thr_arms):
                continue        # 裸小数已由 G1b 报
            if not _verdict_context(node, parents):
                continue        # 同 G1b 口径：挑候选的过滤不算「点不点」
            if allowed(node.lineno):
                continue
            flag("G1e 阈值来自调用/形参（线不是常量、也不是命名闸门）：", node.lineno,
                 "%s:%d  `%s`（判把握只许调 %s()，线从外面传进来也是自己算）"
                 % (base, node.lineno, _snippet(lines, node.lineno), JUDGE_FUNC))

        # --- G2：判决赋值 / 回执里自算的 low_confidence ---
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            verdict = any(any(RE_VERDICT.search(x) for x in _target_names(t)) for t in targets)
            if verdict and not allowed(node.lineno):
                canonical = in_judge and "_LOW_CONF_SCORE" in _target_names(targets[0])
                if not canonical and (_has_compare(value) or _has_number(value)):
                    flag("G2 自己算把握结论：", node.lineno,
                         "%s:%d  `%s`（要改成 %s() 调用）"
                         % (base, node.lineno, _snippet(lines, node.lineno), JUDGE_FUNC))
            for sub in ast.walk(node):
                if not isinstance(sub, ast.Dict):
                    continue
                for k, v in zip(sub.keys, sub.values):
                    if isinstance(k, ast.Constant) and k.value == "low_confidence":
                        if not allowed(sub.lineno) and (_has_compare(v) or _has_number(v)):
                            flag("G2 回执里的 low_confidence 是自己算的：", sub.lineno,
                                 "%s:%d  `%s`" % (base, sub.lineno, _snippet(lines, sub.lineno)))

        # --- G3 用：数调用点 ---
        n = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                nm = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                if nm in (JUDGE_FUNC, SHARED_FUNC):
                    n += 1
        calls[rel] = n

    # --- G3：唯一实现的调用点必须还在（防「删了就没人违规」的空过） ---
    ok(calls.get("目标.py", 0) >= 1,
       "目标.py 里一次 %s() 都没调——唯一实现被绕开了（或整段被删了）" % SHARED_FUNC)
    ok(calls.get(JUDGE_FILE_NAME, 0) >= 2,
       "%s 里 %s() 的调用点少于 2 处（应有：直读分支 + 缓存分支）" % (JUDGE_FILE_NAME, JUDGE_FUNC))
    ok(calls.get("识屏.py", 0) >= 1,
       "识屏.py 里一次 %s() 都没调——逐条标注又变成自己比数字了" % JUDGE_FUNC)

    if verbose:
        for f in fails:
            print("  - %s" % f)
    return passed[0], checks[0], fails, len(files), skipped, span, calls


# ---------------------------------------------------------------- 自检

_FAKE_JUDGE = '''# -*- coding: utf-8 -*-
import os
_LOW_CONF_SCORE = float(os.environ.get("X", 0.90) or 0.90)


def _low_conf(d, min_score=None):
    _line = _LOW_CONF_SCORE if min_score is None else float(min_score)
    _sc = d.get("score")
    if _sc is None:
        return True
    return float(_sc) < _line
'''

_FAKE_BAD = '''# -*- coding: utf-8 -*-


def resolve(pt):
    _hs = pt.get("score")
    _hl = _hs is not None and float(_hs) < 0.5
    _rtc = {"low_confidence": (not isinstance(_hs, (int, float))) or float(_hs) < 0.5}
    return _hl, _rtc
'''


_FAKE_BAD2 = '''# -*- coding: utf-8 -*-
# review-4 m3 的三类漏检形状：return 里直接比裸小数 / 改名常量 / 变量阈值传进来
_T = 0.5


def by_return(score):
    return float(score) < 0.5


def by_rename(score):
    if score < _T:
        return True
    return False


def by_param(_hs, thr):
    return float(_hs) < thr
'''


_FAKE_BAD4 = '''# -*- coding: utf-8 -*-
# review-5 m1 的第 4 类漏检形状：判决先存变量、再 return（前两个函数必须被抓住）；
# 末尾是**反例对照**：统计用的 passed 只被 if 消费、不被 return 交出去，故意写着不许抓。
_T2 = 0.55


def by_assign(score):
    _ok = float(score) >= 0.9
    return _ok


def by_assign_rename(score):
    _hl3 = score < _T2
    return _hl3


def statistics_only(score):
    passed = float(score) >= 0.8
    if passed:
        return 1
    return 0
'''


_FAKE_BAD5 = '''# -*- coding: utf-8 -*-
# review-6 C1 的四类绕过形状 + 形参默认值：**全部必须抓到**（旧口径四类全漏）
def by_param_limit(score, limit):
    return score < limit


def by_eq_min(score):
    return score == min(score, 0.9)


def by_delta(score):
    _d = score - 0.9
    return _d < 0


def by_call(score):
    return score < _get_thr()


def by_default_arg(score, min_score=0.9):
    return score < min_score
'''


_FAKE_BAD6 = '''# -*- coding: utf-8 -*-
# review-7 C1 的四类「阈值从容器/解包取」形状：**全部必须抓到**（旧口径四类全漏）
_T6A = {"k": 0.8}
_T6B = (0.8, 0.9)
_lo6, _hi6 = 0.8, 0.9
_T6C = {"k": 0.75}
_t6 = _T6C["k"]


def by_dict_key(score):
    return score < _T6A["k"]


def by_tuple_index(score):
    return score < _T6B[0]


def by_unpack(score):
    return score < _hi6


def by_container_name(score):
    _t = _T6A["k"]
    return score < _t
'''


def selftest():
    """逐条期望表：每条样本给「文件:行号、期望（抓到/不许抓）、实际、片段」，任一不符 rc=1。

    review-6 C1 要求自检自己会复跑：不再只数「命中条数」，而是把复审给的四类绕过样本
    （以及一个形参默认值样本）直接钉成期望行——少抓一条就写「漏」并 rc≠0，
    反例对照（统计用 passed）误抓也 rc≠0。
    """
    tmp = tempfile.mkdtemp(prefix="guard_self_")
    try:
        samples = [(JUDGE_FILE_NAME, _FAKE_JUDGE), ("坏样本.py", _FAKE_BAD),
                   ("坏样本2.py", _FAKE_BAD2), ("坏样本4.py", _FAKE_BAD4),
                   ("坏样本5.py", _FAKE_BAD5), ("坏样本6.py", _FAKE_BAD6),
                   ("目标.py", "# -*- coding: utf-8 -*-\nfrom 脊髓统 import _low_conf_shared\n\n\n"
                               "def resolve(pt):\n    return _low_conf_shared(pt)\n")]
        for _fn, _src in samples:
            with open(os.path.join(tmp, _fn), "w", encoding="utf-8", newline="\n") as f:
                f.write(_src)
        # review-4 m3：子目录也要扫到——把第二份坏样本放进 sub/，证明递归真的生效。
        os.makedirs(os.path.join(tmp, "sub"), exist_ok=True)
        with open(os.path.join(tmp, "sub", "坏样本3.py"), "w", encoding="utf-8", newline="\n") as f:
            f.write("# -*- coding: utf-8 -*-\n\n\ndef sub_verdict(score):\n"
                    "    return score < 0.4\n")

        _p, _t, fails, n, _sk, span, _calls = scan(tmp)

        # 实际抓到哪些「文件:行号」 + 那行片段（片段从失败消息的反引号里取，和扫真目录时同一条路径）
        got = {}
        for f in fails:
            m = re.search(r"([^\s`]*?\.py):(\d+)", f)
            if not m:
                continue
            _key = "%s:%s" % (os.path.basename(m.group(1)), m.group(2))
            sm = re.search(r"`([^`]*)`", f)
            got.setdefault(_key, (sm.group(1) if sm else "").strip())

        lines_of = {}
        for _fn in ("坏样本.py", "坏样本2.py", "坏样本4.py", "坏样本5.py", "坏样本6.py",
                    "sub/坏样本3.py"):
            _pth = os.path.join(tmp, _fn.replace("/", os.sep))
            with open(_pth, "r", encoding="utf-8") as f:
                lines_of[os.path.basename(_fn)] = f.read().splitlines()

        # 期望表：文件、行号、True=必须抓到 / False=必须不抓、说明
        expect = [
            ("坏样本.py", 6, True, "G2：_hl 自己比 0.5"),
            ("坏样本.py", 7, True, "G2：回执里自算 low_confidence"),
            ("坏样本2.py", 7, True, "G1b：return float(score) < 0.5"),
            ("坏样本2.py", 11, True, "G1b：if score < _T（改名常量）"),
            ("坏样本2.py", 17, True, "G1：return float(_hs) < thr（变量阈值）"),
            ("坏样本3.py", 5, True, "G1b：子目录里的裸小数（证明递归）"),
            ("坏样本4.py", 8, True, "G1b：_ok = … >= 0.9; return _ok"),
            ("坏样本4.py", 13, True, "G1b：_hl3 = score < _T2; return _hl3"),
            ("坏样本4.py", 18, False, "反例对照：统计用 passed 只被 if 消费，不许抓"),
            ("坏样本5.py", 4, True, "C1-① G1e：return score < limit（形参当阈值）"),
            ("坏样本5.py", 8, True, "C1-② G1c：return score == min(score, 0.9)"),
            ("坏样本5.py", 12, True, "C1-③ G1d：_d = score - 0.9; return _d < 0"),
            ("坏样本5.py", 17, True, "C1-④ G1e：return score < _get_thr()"),
            ("坏样本5.py", 21, True, "C1-⑤ G1b：def f(score, min_score=0.9) 的默认值"),
            # review-7 C1：阈值从容器/解包取的 4 类（旧口径全漏，现在必须各自命中）
            ("坏样本6.py", 11, True, "C7-① G1b：score < _T6A[\"k\"]（字典容器下标）"),
            ("坏样本6.py", 15, True, "C7-② G1b：score < _T6B[0]（元组容器下标）"),
            ("坏样本6.py", 19, True, "C7-③ G1b：lo,hi=0.8,0.9; score < hi（解包赋值）"),
            ("坏样本6.py", 24, True, "C7-④ G1b：_t = _T6A[\"k\"]; score < _t（名字引用容器）"),
        ]

        bad = []
        print("自检：临时目录 %s" % tmp)
        print("白名单 span=%s（脊髓统.py _low_conf 行段）" % (span,))
        print("%-14s %-6s %-8s %-8s %-6s %s" % ("样本", "行号", "期望", "实际", "结果", "片段"))
        for fn, ln, want, why in expect:
            key = "%s:%d" % (fn, ln)
            hit = key in got
            seg = got.get(key, "")
            if not seg:
                try:
                    seg = lines_of[fn][ln - 1].strip()
                except Exception:
                    seg = ""
            good = (hit == want)
            if not good:
                bad.append("%s 期望%s、实际%s（%s）" % (key, "抓到" if want else "不抓",
                                                     "抓到" if hit else "漏掉", why))
            print("%-14s %-6d %-8s %-8s %-6s %s  — %s"
                  % (fn, ln, "抓到" if want else "不抓", "抓到" if hit else "漏掉",
                     "OK" if good else "不符", seg[:64], why))
        print("扫描件数=%d  checks: pass=%d/%d  白名单 span=%s" % (n, _p, _t, span))
        print("其他 FAIL（临时目录里没有 识屏.py / 调用点不足，属负样本环境的固有噪声，不算判据）：%d 条"
              % len([f for f in fails if not re.search(r"[^\s`]*?\.py:\d+", f)]))
        if bad:
            for b in bad:
                print("  · 不符：%s" % b)
        print("自检结果：%s（不符 %d 条 / 期望 %d 条；rc=%d）"
              % ("管用" if not bad else "没抓住", len(bad), len(expect), 0 if not bad else 1))
        return 0 if not bad else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- main

def main(argv):
    if "--selftest" in argv:
        return selftest()
    verbose = "--verbose" in argv
    root = HERE
    # 2026-12-12（review-4 m3）：`--root DIR` 只扫指定目录。用途是「造违规样本自证能抓到」——
    # 在 temp 里放三份真文件副本 + 三类违规件，扫那里的 0/非 0，不碰真目录、不用改源码试错。
    for _i, _a in enumerate(argv):
        if _a == "--root" and _i + 1 < len(argv):
            root = os.path.abspath(argv[_i + 1])
    passed, total, fails, n_files, skipped, span, calls = scan(root, verbose=verbose)
    print("扫描根：%s" % root)
    print("白名单：%s %s() 行段 %s + 常量 _LOW_CONF_SCORE 定义" % (JUDGE_FILE_NAME, JUDGE_FUNC, span))
    print("扫描 %d 个文件（跳过 %d：%s）；调用点 %s"
          % (n_files, len(skipped), ", ".join(skipped) or "无",
             ", ".join("%s=%d" % (k, v) for k, v in sorted(calls.items())
                       if k in ("目标.py", "识屏.py", JUDGE_FILE_NAME)) or "无"))
    print("\n静态守护：%d 项检查，%d 条违规" % (total, len(fails)))
    print(json.dumps({"pass": passed, "total": total, "fail": len(fails), "fails": fails,
                      "scanned": n_files, "skipped": skipped,
                      "whitelist": {"file": JUDGE_FILE_NAME, "func": JUDGE_FUNC, "span": span}},
                     ensure_ascii=False))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
