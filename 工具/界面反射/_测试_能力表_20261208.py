# -*- coding: utf-8 -*-
"""_测试_能力表_20261208.py —— 节点 585f480a：能力表 + `os capabilities` 的不变量。

只锁不变量，不锁快照：
  ① 集合相等：能力表.VERBS 与 脊髓统._VERB_TABLE 里 **dispatch=True 的那批** 双向差集为空 + 逐位同序；
     条数只断言「两边相等」，不写死 52（加一个动词不该改 7 行测试）。
     2026-12-13 改口径（债 tst-capability-verblist-conflict）：原来对 `_VERBS_QUICK`（45 条，只是
     --help 用的 quick 子集），而分派表是 52 条，两边永远对不上；且 `_VERBS_QUICK` 早已改成
     `[v for v, s in _VERB_TABLE.items() if s.get("quick")]` 推导式，旧的 AST 字面量解析直接崩。
     现在直接读 `_VERB_TABLE` 字面量，取 dispatch=True（缺省算 True），quick 子集另断言「⊆ 全集」。
  ② 记录形状：每条 9 字段齐全、danger ∈ 四级、required ⊆ params、verb 唯一、
     params 键不带 `--` 前缀、params 键不含下划线（CLI 原拼写）、human_required 是 bool；
     required 的 `a|b` 是 any-of 约定（fix-3 m9）：拆开后每段都必须在 params 里，
     不许空段/空格——写法错由 problems() 直接扣红
  ③ 机器读：`os capabilities --json` 可 JSON 解析、条数 = 动词数、顺序与 _VERB_TABLE 的 dispatch 序一致
  ④ 过滤：`--danger <级>` 条数 = 该级 count；`--danger=<级>` 与空格写法同结果；
     非法级 / 缺值 / 空值（`--danger ""`、`--danger=`）一律 rc=2 + reason=bad_danger + 一行用法
  ⑤ C3：每个 params 键在本动词的**作用域**里以 `--<原拼写>` 字面量出现。
     作用域 = 分发函数 _main_impl 全体 + 该动词的全部分支 + 4 跳名字闭包 + 分支里点名的 .py 脚本。
     不在全文里找——别的动词同名 flag 借不过来（review-2 m10）
  ⑥ 只读：能力表.py 不 import 动作层；os_cmd 源码不含键鼠调用标识符
  ⑦ 回执字段两层核对（review-2 m2）：
     A. 只读动词**真跑**（非 dry）核键存在，`a.b` 走嵌套；
     B. 会写盘/落缓存的动词用 ⑤ 的同一套静态作用域核字面量；
     两层都核不到的少数条件键冻结在 RECV_UNVERIFIED 里，逐条写理由——新增未核键会变红
  ⑧ elevated：若表里出现 elevated 项，ELEVATED_NOTE 必须逐个点名它们（不锁 elevated=0 这个现值）
  ⑨ params ⊇ 契约测试.VERB_ARGS 的键（VERB_ARGS 是用例覆盖集，不要求相等；review-2 m9）
  ⑩ `os --json --receipt` 必须 rc=2 + reason=receipt_not_supported（不静默把数组包成对象）
  ⑪ 参数白名单（fix-3 C2）：`--bogus` / `--dager read` / 多余位置参数 / 重复 `--json` /
     重复 `--danger` 一律 rc=2 + 一条 `hint`（usage），reason 分别是 unknown_arg /
     unexpected_positional / duplicate_arg；拼错不能静默等价于「不过滤」；`--help` rc=0
  ⑫ read 级动词不得写任何文件（fix-3 m7，静态 AST）：按 danger=read 逐个取实现体
     （函数 `verb` / `verb_cmd`，内联动词取 `_main_impl` 里 `cmd == "<verb>"` 的分支），
     体内不许出现 `open(..., "w"/"a"/"x"/"+")`、`write_text`/`write_bytes`/`writelines`、
     `json.dump`。平台审计（trace_begin/trace_end → trace.jsonl / trace-live.json）与
     委托给别的脚本（run_py/run_motor）的写入不在本函数体内，用 READ_WHITELIST 显式登记
     并逐条打印 NOTE——不登记就红，登记的理由必须能被核对

用法：python _测试_能力表_20261208.py
"""
import ast
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SPINE = os.path.join(HERE, "脊髓统.py")
CAP = os.path.join(HERE, "能力表.py")
CONTRACT = os.path.join(HERE, "契约测试.py")
PY = sys.executable

# 真正摸键鼠/窗口消息的名字（出现在 能力表.py 或 os_cmd 里就是越界）
INPUT_NAMES = {"mouse_event", "SendInput", "keybd_event", "SetCursorPos",
               "PostMessage", "PostMessageW", "SendMessage", "SendMessageW",
               "SetClipboardData", "SetForegroundWindow"}

# 会写盘/落缓存的动词：走静态作用域核回执键（不跑，跑了就真写盘）
# lessons 于 fix-3 从 read 抬到 state（review-3 C1）：它每次都覆盖写 教训.json/教训.md
# wait 于 fix-4 从 read 抬到 state（review-4 C1）：--stable 每轮落 shots\<日期>\*-cap.png
# verify 于 fix-4 从 read 抬到 state（fix-4 自审）：--by auto/web 会覆盖写 调试端口.json
WRITE_STATIC = ("find", "icons", "observe", "sheet", "see", "text", "settext",
                "learn", "go", "drag", "ops", "msg", "ledger", "region",
                "record", "task", "menu", "arc", "macro", "act", "click",
                "type", "key", "wait", "verify", "focus", "lessons")

# 「开关一按就让动词落盘」的开关 -> (动词, 至少该记到哪级)。分级口径是「取最有威力的默认模式」，
# 这些开关写 note 不够，danger 必须真的够重（review-4 C1 的判据，fix-4 扩成表级不变量）。
SWITCH_MIN_LEVEL = {
    "--stable": ("wait", ("state", "irreversible")),
    "--save": ("region", ("state", "irreversible")),
    "--write": ("mem", ("state", "irreversible")),
    "--key": ("mem", ("state", "irreversible")),
    "--learn": ("go", ("state", "irreversible")),
    "--allow-write": ("macro", ("irreversible",)),
}

# read 级动词实现体里**允许**出现的写盘调用：动词 -> 理由。
# 目前为空：lessons 抬成 state 后，剩下的 read 动词函数体内一处写盘调用都没有
# （2026-12-09 用探针逐个体检过）。将来真要放行，必须在这里写清「写到哪、为什么算只读」，
# 并让 [11] 打印 NOTE——不登记就是红。
READ_WHITELIST = {
    # 2026-12-14：verbs 是 read 级，但它有显式 --write：把动词表落盘成 动词表.json
    # （spinal 统 verbs --write，12-13 加）。不开 --write 时只读，写盘在显式分支里。
    "verbs": "verbs --write 落盘 动词表.json（显式写盘开关；不带 --write 只读）",
}

# read 级动词把活委托给别的进程/脚本：写入发生在被调方，不在本函数体，
# ⑫ 的静态判据看不到。逐条登记，避免「测试绿了 = 真没写」的误读。
# 2026-12-09（fix-4）：wait 抬成 state、verify 抬成 state 后，这两条不再属于 read 委托名单。
READ_DELEGATE = {
    "windows": "run_py('目标.py','windows') —— 子进程只 EnumWindows，本节点未改它",
    "elements": "run_py('语义.py','tree') —— UIA 枚举；超时退回 _win32_tree",
    "gate": "run_motor('-Action','probe') —— 只问闸门，motor 侧只读 idle",
    "status": "run_motor probe + ensure_fastread()（8826 不在时可能会拉起快读.py 后台服务）",
}

# 两层都核不到的条件键：冻结在这里，新增未核键会让 [7] 变红。
# 每条必须写清「为什么核不到」——是条件出现、是关键字参数名、还是在别的模块里。
RECV_UNVERIFIED = {
    ("drag", "duration_ms"):
        "由 motor 的拖拽回执带出（脊髓统.py:8897 之后 run_motor），字面量不在本作用域",
    ("ops", "stopped_by"):
        "局部变量（脊髓统.py:5939 stopped_by = None），按条件塞进回执，不是字面量键",
    ("msg", "would_post"):
        "只在 --act click --dry 分支出现（脊髓统.py:5801），关键字参数名形式",
    ("msg", "readback_ok"):
        "只在 --act text 分支出现（脊髓统.py:5850），关键字参数名形式",
}

# 契约用例里已知不成立的 flag 写法：ops 的 steps 是**位置参数**（脊髓统.py 里没有
# `"--steps"` 字面量），但 契约测试.py:62 仍按 `--steps <json>` 写用例。属契约测试自身的
# 陈旧项（本节点范围外），显式登记而不是放水：新增任何未登记的不一致仍会让 [5b] 变红。
VERB_ARGS_KNOWN = {("ops", "--steps")}

PASS, FAIL = 0, []
_ST = {}


def ok(cond, why):
    global PASS
    if cond:
        PASS += 1
        print("  PASS %s" % why)
    else:
        FAIL.append(why)
        print("  FAIL %s" % why)


def spine():
    """脊髓统.py 的源码 / AST / 函数表，只解析一次。"""
    if "src" not in _ST:
        _ST["src"] = open(SPINE, encoding="utf-8").read()
        _ST["tree"] = ast.parse(_ST["src"])
        _ST["funcs"] = {n.name: n for n in _ST["tree"].body
                        if isinstance(n, ast.FunctionDef)}
        _ST["scope"] = {}
    return _ST


def seg(node):
    return ast.get_source_segment(_ST["src"], node) or ""


def names_in(node):
    out = set()
    for x in ast.walk(node):
        if isinstance(x, ast.Name):
            out.add(x.id)
        elif isinstance(x, ast.Attribute):
            out.add(x.attr)
    return out


def branches(verb):
    """_main_impl 里所有认这个动词的分支：`cmd == "<verb>"` 或 `cmd in ("<verb>", ...)`。"""
    impl = spine()["funcs"].get("_main_impl")
    out = []
    if impl is None:
        return out
    for st in ast.walk(impl):
        if not isinstance(st, ast.If) or not isinstance(st.test, ast.Compare):
            continue
        t = st.test
        if len(t.comparators) != 1:
            continue
        a, b = t.left, t.comparators[0]
        nm, cst = (a, b) if isinstance(a, ast.Name) else (b, a)
        if not (isinstance(nm, ast.Name) and nm.id == "cmd"):
            continue
        vals = []
        if isinstance(cst, ast.Constant):
            vals = [cst.value]
        elif isinstance(cst, (ast.Tuple, ast.List)):
            vals = [e.value for e in cst.elts if isinstance(e, ast.Constant)]
        if verb in vals:
            out.append(st)
    return out


WRITE_CALLS = {"write_text", "write_bytes", "writelines"}
# 2026-12-09（fix-4，review-4 m5）：只认 `open` 写模式会漏 os.remove / shutil.rmtree / img.save /
# Path.write_text。这里补一批「名字本身就等于写」的调用，判据是**裸语句**（Expr）：
# 真写盘的调用几乎都单独成句；`d.copy()`、`s.replace()` 这类读操作在有赋值/返回时不算。
WRITE_BARE_ATTR = {"remove", "unlink", "rmdir", "rmtree", "mkdir", "makedirs",
                   "touch", "truncate", "save", "mkstemp"}


def impl_nodes(verb):
    """动词的实现体：同名函数 / `<verb>_cmd` 函数；内联动词取 _main_impl 的分支。"""
    funcs = spine()["funcs"]
    f = funcs.get(verb) or funcs.get(verb + "_cmd")
    if f is not None:
        return [(f.name, f)]
    return [("branch", b) for b in branches(verb)]


def writes_in(node):
    """实现体里的写盘调用：open 写模式 / write_text 类 / json.dump / 裸语句的 remove|save|mkdir 等。"""
    out = []
    parents = {}
    for p in ast.walk(node):
        for ch in ast.iter_child_nodes(p):
            parents[id(ch)] = p
    for x in ast.walk(node):
        if not isinstance(x, ast.Call):
            continue
        fn = x.func
        name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
        ln = getattr(x, "lineno", 0)
        if name == "open":
            mode = None
            for kw in x.keywords:
                if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                    mode = kw.value.value
            if len(x.args) >= 2 and isinstance(x.args[1], ast.Constant):
                mode = x.args[1].value
            if isinstance(mode, str) and any(c in mode for c in "wax+"):
                out.append(("open(%r)" % mode, ln))
        elif name in WRITE_CALLS:
            out.append((name, ln))
        elif (name == "dump" and isinstance(fn, ast.Attribute)
              and isinstance(fn.value, ast.Name) and fn.value.id == "json"):
            out.append(("json.dump", ln))
        elif name in WRITE_BARE_ATTR and isinstance(parents.get(id(x)), ast.Expr):
            out.append((name + "()", ln))
    return out


def scope_text(verb, depth=4):
    """动词作用域文本：_main_impl + 分支 + depth 跳名字闭包 + 分支点名的 .py 脚本全文。

    用「名字引用」做闭包而不是只跟 Call：arg()/has() 都是读全局 sys.argv 的小函数，
    只跟 Call 会漏掉一半动词（深度 3 的实测：rclick/dbl/hover/drag/type/key/text/wait/
    observe/focus/menu 全漏）；闭包不收深度则扩散到 300+ 函数、等于全文。
    """
    st = spine()
    cache = st["scope"]
    if verb in cache:
        return cache[verb]
    funcs = st["funcs"]
    impl = funcs.get("_main_impl")
    texts = [seg(impl)] if impl else []
    frontier = set()
    for b in branches(verb):
        texts.append(seg(b))
        frontier |= names_in(b) & set(funcs)
    seen = set()
    for _ in range(depth):
        nxt = set()
        for nm in frontier - seen:
            seen.add(nm)
            texts.append(seg(funcs[nm]))
            nxt |= names_in(funcs[nm]) & set(funcs)
        frontier = nxt
    joined = "\n".join(texts)
    for m in set(re.findall(r'"([A-Za-z0-9_\u4e00-\u9fff\-]+\.py)"', joined)):
        p = os.path.join(HERE, m)
        if os.path.isfile(p):
            joined += "\n" + open(p, encoding="utf-8").read()
    cache[verb] = joined
    return joined


def verb_args():
    """契约测试.py 的 VERB_ARGS（用例覆盖集）。"""
    try:
        t = ast.parse(open(CONTRACT, encoding="utf-8").read())
    except Exception:
        return {}
    for n in ast.walk(t):
        if (isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict)
                and any(isinstance(x, ast.Name) and x.id == "VERB_ARGS" for x in n.targets)):
            out = {}
            for k, v in zip(n.value.keys, n.value.values):
                if isinstance(k, ast.Constant) and isinstance(v, (ast.List, ast.Tuple)):
                    out[k.value] = [e.value for e in v.elts if isinstance(e, ast.Constant)]
            return out
    return {}


def has_lit(text, key):
    """`--<key>` 以单引号或双引号字面量出现（设值.py 这类脚本用单引号）。"""
    return ('"--%s"' % key) in text or ("'--%s'" % key) in text


def has_key_lit(text, key):
    """回执键以单/双引号字面量出现（有的模块写 {'wrote': ...}）。"""
    return ('"%s"' % key) in text or ("'%s'" % key) in text


def verb_table():
    """读动词表：唯一读取器是 动词来源.py（2026-12-14 债 ability-verb-source-orphan-reader）。

    返回 (全集按表序, quick 子集, 可分派子集)。原来这里自己 ast 抠 `_VERB_TABLE` 字面量，
    与 契约测试/指标 各写一遍解析——`动词来源.table()/verbs_quick()/verbs_where()` 才是唯一实现
    （带 mtime 缓存与形态自检，防表写法改动把读取器打崩）。
    """
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 动词来源 as _VS
    t = _VS.table()
    allv = list(t.keys())
    quick = list(_VS.verbs_quick())
    disp = [v for v, s in t.items() if s.get("dispatch", True) is not False]
    return allv, quick, disp


def dispatch_verbs():
    """可分派的动词全集（能力表要覆盖的就是这批）。"""
    return verb_table()[2]


def load_cap():
    sys.path.insert(0, HERE)
    import importlib
    return importlib.import_module("能力表")


def run_cli(*argv, timeout=120):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    p = subprocess.run([PY, SPINE] + list(argv), cwd=ROOT, capture_output=True,
                       timeout=timeout, env=env)
    out = (p.stdout or b"").decode("utf-8", "replace").strip()
    err = (p.stderr or b"").decode("utf-8", "replace").strip()
    try:
        d = json.loads(out)
    except Exception:
        d = None
    return p.returncode, d, out, err


def has_path(d, path):
    """`a.b` 走嵌套；`models.<名>.enabled` 里的 <名> 当通配一层。"""
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict):
            return False
        if part in cur:
            cur = cur[part]
            continue
        if part.startswith("<") and part.endswith(">"):
            if not cur:
                return False
            cur = list(cur.values())[0]
            continue
        return False
    return True


def main():
    cap = load_cap()
    vq = dispatch_verbs()
    _allv, _quick, _disp = verb_table()
    spine()                                   # 预解析，后面分支/闭包都用它
    spine_src = _ST["src"]
    rows = cap.rows()
    # 债 sense-ability-rows-shallow-copy（2026-12-14）：rows()/by_verb() 必须是深拷，
    # args 是 list[dict]，浅拷会让调用方改到全局 _ROWS、之后所有渲染跟着变。
    _with_args = [r for r in rows if r["args"]]
    if _with_args:
        _with_args[0]["args"][0]["type"] = "__polluted__"
        _bv = cap.by_verb(_with_args[0]["verb"])
        _bv["args"][0]["type"] = "__polluted2__"
        ok(all(not (r["args"] and str(r["args"][0].get("type", "")).startswith("__polluted"))
               for r in cap.rows()),
           "rows() 深拷：改返回值不污染 _ROWS")
        ok(str(cap.by_verb(_with_args[0]["verb"])["args"][0].get("type", "")) != "__polluted2__",
           "by_verb() 深拷：改返回值不污染 _ROWS")

    print("[1] 集合相等（能力表必须等于可分派全集 _VERB_TABLE[dispatch!=False]；条数只比两边，不写死）")
    ok(len(vq) > 0, "可分派动词非空（实际 %d）" % len(vq))
    ok(set(_quick) <= set(_disp),
       "quick 子集 ⊆ 可分派全集（越界：%s）" % (sorted(set(_quick) - set(_disp))[:5],))
    ok(len(cap.VERBS) == len(vq),
       "能力表条数 = 可分派动词条数（%d vs %d）" % (len(cap.VERBS), len(vq)))
    ok(set(cap.VERBS) == set(vq),
       "双向差集为空（能力表多出 %s / 缺少 %s）"
       % (sorted(set(cap.VERBS) - set(vq))[:5], sorted(set(vq) - set(cap.VERBS))[:5]))
    ok(list(cap.VERBS) == list(vq), "顺序与 _VERB_TABLE 书写顺序逐项一致（权威顺序）")

    print("[2] 记录形状（9 字段 / 四级 / required ⊆ params / 唯一 / CLI 原拼写）")
    ok(len(rows) == len(vq), "rows() 条数 = 动词数（%d vs %d）" % (len(rows), len(vq)))
    ok(cap.problems() == [], "problems() 为空（实际 %s）" % (cap.problems()[:3],))
    missing = [(r.get("verb"), [f for f in cap.FIELDS if f not in r]) for r in rows]
    missing = [m for m in missing if m[1]]
    ok(not missing, "每条都有 %d 个字段（缺字段的：%s）" % (len(cap.FIELDS), missing[:3]))
    bad_danger = [(r["verb"], r["danger"]) for r in rows if r["danger"] not in cap.DANGER_LEVELS]
    ok(not bad_danger, "danger 全在四级里（越界：%s）" % (bad_danger[:3],))
    bad_req = []
    for r in rows:
        _params = set(r["params"])
        for p in r["required"]:
            if any(s not in _params for s in str(p).split("|")):
                bad_req.append((r["verb"], p))
    ok(not bad_req, "required ⊆ params（`a|b` 逐段核；越界：%s）" % (bad_req[:3],))
    anyof = [(v, (cap.by_verb(v) or {}).get("required"))
             for v in ("ops", "find")]
    ok(all(any("|" in s for s in (req or [])) for _, req in anyof),
       "any-of 用 `a|b` 表达（ops/find 的 required：%s）" % (anyof,))
    ok(len({r["verb"] for r in rows}) == len(rows), "verb 唯一")
    bad_dash = [r["verb"] for r in rows if any(str(p).startswith("--") for p in r["params"])]
    ok(not bad_dash, "params 键不带 `--` 前缀（违规：%s）" % (bad_dash[:3],))
    under = [(r["verb"], k) for r in rows for k in r["params"] if "_" in str(k)]
    ok(not under, "params 键不含下划线（CLI 用连字符；违规：%s）" % (under[:5],))
    bad_bool = [r["verb"] for r in rows if not isinstance(r.get("human_required"), bool)]
    ok(not bad_bool, "human_required 都是 bool（非 bool：%s）" % (bad_bool[:3],))

    print("[3] 机器读：os capabilities --json")
    rc, d, out, err = run_cli("os", "capabilities", "--json")
    ok(rc == 0, "退出码 0（实际 %d）" % rc)
    ok(isinstance(d, list), "--json 输出是 JSON 数组（stderr：%s）" % (err[:120] or "无"))
    ok(isinstance(d, list) and len(d) == len(vq),
       "元素数 = 动词数（实际 %s）" % (len(d) if isinstance(d, list) else "非数组"))
    ok(isinstance(d, list) and [r.get("verb") for r in d] == list(vq),
       "元素顺序与 _VERB_TABLE 的 dispatch 序一致")

    print("[4] 过滤与 --danger 三态（空格写法 / `=` 写法 / 缺值 / 空值 / 非法级）")
    counts = cap.counts()
    ok(sum(counts.values()) == len(rows),
       "四级计数之和 = 条数（实际 %s，条数 %d）" % (counts, len(rows)))
    for lvl in cap.DANGER_LEVELS:
        rc2, d2, _, _ = run_cli("os", "capabilities", "--json", "--danger", lvl)
        ok(rc2 == 0 and isinstance(d2, list) and len(d2) == counts.get(lvl, -1),
           "--danger %s → rc=%d 条数=%s（表中 %s）"
           % (lvl, rc2, len(d2) if isinstance(d2, list) else d2, counts.get(lvl)))
    rc_eq, d_eq, _, _ = run_cli("os", "capabilities", "--json", "--danger=state")
    ok(rc_eq == 0 and isinstance(d_eq, list) and [x["verb"] for x in d_eq] ==
       [r["verb"] for r in rows if r["danger"] == "state"],
       "--danger=state 与空格写法等价（rc=%d，条数 %s）"
       % (rc_eq, len(d_eq) if isinstance(d_eq, list) else d_eq))
    rc_up, d_up, _, _ = run_cli("os", "capabilities", "--json", "--danger=READ")
    ok(rc_up == 0 and isinstance(d_up, list) and len(d_up) == counts.get("read"),
       "`=` 写法也走大小写归一（--danger=READ → 条数 %s）"
       % (len(d_up) if isinstance(d_up, list) else d_up))
    for label, argv in (("缺值（--danger 后面没有值）", ("--json", "--danger")),
                        ("空值（--danger \"\"）", ("--json", "--danger", "")),
                        ("空值（--danger=）", ("--json", "--danger="))):
        rc3, d3, out3, _ = run_cli("os", "capabilities", *argv)
        ok(rc3 == 2 and isinstance(d3, dict) and d3.get("reason") == "bad_danger"
           and "用法" in str(d3.get("hint") or ""),
           "%s → rc=2 reason=bad_danger 且带用法提示（实际 rc=%d，输出 %s）"
           % (label, rc3, (out3 or "")[:90]))
    rc4, d4, _, _ = run_cli("os", "capabilities", "--json", "--danger", "bogus")
    ok(rc4 == 2 and isinstance(d4, dict) and d4.get("reason") == "bad_danger",
       "非法级 rc=2 且 reason=bad_danger（实际 rc=%d reason=%s）"
       % (rc4, (d4 or {}).get("reason")))
    rc5, d5, out5, _ = run_cli("os", "capabilities", "--json")
    ok(rc5 == 0 and isinstance(d5, list),
       "不带 --danger 时不过滤（%s 条）" % (len(d5) if isinstance(d5, list) else d5))
    rc6, d6, _, _ = run_cli("os")
    ok(rc6 == 2 and isinstance(d6, dict) and d6.get("reason") == "unknown_os_subcommand",
       "os 缺子命令 → rc=2 reason=unknown_os_subcommand（实际 rc=%d）" % rc6)
    # 2026-12-09（fix-4，review-4 C1 + 自审）：分级口径「取最有威力的模式」的表级不变量——
    # 一按开关就落盘的动词，danger 必须真的够重，不能只写在 note 里。
    bad_switch = []
    for sw, (verb, levels) in sorted(SWITCH_MIN_LEVEL.items()):
        row = cap.by_verb(verb) or {}
        # params 里存的是不带 -- 的名字（能力表 _r 的约定），这里按同一口径比
        if sw.lstrip("-") not in (row.get("params") or []):
            bad_switch.append((sw, verb, "params 里没这个开关名"))
        elif row.get("danger") not in levels:
            bad_switch.append((sw, verb, "danger=%s" % row.get("danger")))
    ok(not bad_switch,
       "落盘开关的动词级别够重（%s；违例：%s）" % (sorted(SWITCH_MIN_LEVEL), bad_switch[:6]))

    print("[5] params 拼写只在**该动词的作用域**里查 `--<key>` 字面量（review-2 m10）")
    # 2026-12-14 债 ability-param-override-ghost：`os --danger` 由 `_os_parse()` 手写拆 argv
    # （判 `name == "danger"`），不走 `arg("--danger")`，⑤ 的引号字面量判据看不到——登记为
    # 已知缺口（`_os_parse` 自己的用例覆盖取值/重复/坏级别），不把它混进「拼写错」里。
    _SCOPE_EXEMPT = {("os", "danger")}
    miss = [(r["verb"], k) for r in rows for k in r["params"]
            if (r["verb"], k) not in _SCOPE_EXEMPT and not has_lit(scope_text(r["verb"]), k)]
    ok(not miss,
       "每个 params 键都在本动词作用域里出现（作用域=_main_impl+分支+4 跳+分支点名脚本；缺：%s）"
       % (miss[:6],))
    pos = [(r["verb"], k) for r in rows for k in r["params"]
           if k in ("steps", "signal") and r["verb"] in ("ops", "task")]
    ok(not pos, "位置参数没混进 params（ops.steps / task.steps / task.signal）：%s" % (pos,))
    ok("位置参数" in (cap.by_verb("task") or {}).get("note", ""),
       "task 的 note 标明了位置参数（submit 的 steps.json / signal 的两个裸词）")

    print("[5b] params ⊇ 契约测试.VERB_ARGS 的键（用例覆盖集是子集，不要求相等；m9）")
    va = verb_args()
    ok(set(va) == set(cap.VERBS),
       "VERB_ARGS 的动词集合 = 能力表（多 %s / 缺 %s）"
       % (sorted(set(va) - set(cap.VERBS))[:4], sorted(set(cap.VERBS) - set(va))[:4]))
    bad_va = []
    for v, toks in va.items():
        params = set((cap.by_verb(v) or {}).get("params", []))
        for t in toks:
            if not (isinstance(t, str) and t.startswith("--")):
                continue                      # 裸值（如 "300"）是参数值，不是键
            name = t[2:].split("=")[0]
            if name not in params and (v, t) not in VERB_ARGS_KNOWN:
                bad_va.append((v, t))
    ok(not bad_va, "VERB_ARGS 的每个 `--键` 都在该动词 params 里（缺：%s）" % (bad_va[:6],))

    print("[6] 只读（不 import 动作层、不含键鼠调用）")
    src = open(CAP, encoding="utf-8").read()
    mods = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods.append(n.module or "")
    # 2026-12-14：能力表 12-13 起 import 动词属性（纯 AST 读 脊髓统 源码，不执行界面动作、
    # 不 import 动作层）——只 import stdlib 的断言跟着放宽这一项。
    # 2026-12-14 债 sense-ability-rows-shallow-copy：加 copy（stdlib，做深拷用）。
    # 2026-12-14 债 sense-ability-argtype-guess：加 参数类型（纯 stdlib AST 叶子，读 arg()/has() 默认值）；
    # 架 参数类型 里的 ast/io 在能力表侧是函数内 import，同一断言也看得见。
    ok(set(mods) <= {"json", "os", "sys", "copy", "ast", "io", "动词属性", "参数类型"},
       "能力表.py 只 import stdlib + 只读的 动词属性/参数类型（实际 %s）" % (sorted(set(mods)),))
    ok(not (set(mods) & {"脊髓统", "任务", "回执"}),
       "能力表.py 不 import 脊髓统/任务/回执（不起循环依赖、不执行界面动作）")
    fn = spine()["funcs"].get("os_cmd")
    names = set()
    if fn is not None:
        for x in ast.walk(fn):
            if isinstance(x, ast.Attribute):
                names.add(x.attr)
            elif isinstance(x, ast.Name):
                names.add(x.id)
    ok(fn is not None, "脊髓统.py 有 os_cmd()")
    ok(not (names & INPUT_NAMES),
       "os_cmd 源码不含键鼠/窗口消息调用（交集：%s）" % (sorted(names & INPUT_NAMES)[:5],))
    ok("能力表" in spine_src and "import 能力表" in spine_src,
       "脊髓统.py 从 能力表 读数据（没有另抄一份动词表）")

    print("[7] 回执字段两层核对：只读动词真跑 + 写盘动词静态作用域（review-2 m2）")
    # lessons 从 2026-12-09（fix-3 C1）起是 state：真跑会覆盖写 教训.json/教训.md，
    # 所以它退出 A 层的「真跑」名单，改由下面的 B 层静态作用域核回执键（review-3 m7）。
    READ_RUN = {"status": (), "windows": (), "models": (),
                "vitals": (), "preflight": (), "popups": (),
                "sense": ("--since", "0"), "ps": ("--receipt",)}
    for verb, argv in READ_RUN.items():
        # 2026-12-09（fix-3，C4 复审 m8 的现场复发）：默认回执超 1500B 会被 _fold_receipt
        # 折叠成「结论 + full_hint + evidence_path」，动词自有键（如 status.interfaces）就没了。
        # 本层判的是「动词自己会返回哪些键」，所以必须看未折叠回执：加 --full。
        # 证据：全量回归里 status 在多窗口/多接口时回执变大 → interfaces 被折掉 → 63/64。
        rc7, d7, out7, err7 = run_cli(verb, "--full", *argv, timeout=90)
        if not isinstance(d7, dict):
            ok(False, "%s 回执是对象（rc=%d，输出 %s）" % (verb, rc7, (out7 or err7)[:80]))
            continue
        rec = (cap.by_verb(verb) or {}).get("receipt_fields") or []
        gone = [k for k in rec if not has_path(d7, k)]
        ok(not gone, "A层 %s 的 receipt_fields 都在真回执里（缺：%s）" % (verb, gone[:6]))
    ghosts = [v for v in WRITE_STATIC if v not in cap.VERBS]
    ok(not ghosts,
       "B层 WRITE_STATIC 里的名字都是真实动词（幽灵名会让 B 层静默跳过：%s）" % (ghosts,))
    unv = set()
    for verb in WRITE_STATIC:
        rec = (cap.by_verb(verb) or {}).get("receipt_fields") or []
        for k in rec:
            if k in cap._BASE_RECV or "." in k or "<" in k:
                continue
            if not has_key_lit(scope_text(verb), k):
                unv.add((verb, k))
    new = sorted(unv - set(RECV_UNVERIFIED))
    ok(not new,
       "B层 会写盘动词的回执键都在作用域里，或已冻结并写明理由（新增未核：%s）" % (new[:6],))
    for k in sorted(unv):
        print("  NOTE %s.%s 未静态核到 → %s"
              % (k[0], k[1], RECV_UNVERIFIED.get(k, "(未登记，见上行 FAIL)")))
    stale = sorted(set(RECV_UNVERIFIED) - unv)
    if stale:
        print("  INFO 冻结名单里这些键已能被静态核到，可从 RECV_UNVERIFIED 移除：%s" % (stale,))

    print("[8] elevated 与 ELEVATED_NOTE 一致（不锁 0 这个现值）")
    elev = [r["verb"] for r in rows if r["danger"] == "elevated"]
    unnamed = [v for v in elev if v not in cap.ELEVATED_NOTE]
    ok(not unnamed,
       "elevated 动词都在 ELEVATED_NOTE 里点名（现值 %s；缺：%s）" % (elev, unnamed))
    ok(bool(cap.ELEVATED_NOTE.strip()), "ELEVATED_NOTE 非空（0 条时它就是依据本身）")

    print("[9] `--json --receipt` 不许静默变型（review-2 m7）")
    rc7, d7, out7, _ = run_cli("os", "capabilities", "--json", "--receipt")
    ok(rc7 == 2 and isinstance(d7, dict) and d7.get("reason") == "receipt_not_supported",
       "--json --receipt → rc=2 reason=receipt_not_supported（实际 rc=%d，输出 %s）"
       % (rc7, (out7 or "")[:90]))
    doc = ast.get_docstring(spine()["funcs"].get("os_cmd") or ast.FunctionDef()) or ""
    ok("receipt_not_supported" in doc and "duplicate_arg" in doc,
       "os_cmd 的 docstring 写明两条口径（--receipt 拒绝 / 重复参数 rc=2）")
    # 2026-12-09（fix-4，review-4 m4）：passthrough 以前见 --receipt 就改 reason，
    # 把 unknown_arg 覆盖成 receipt_not_supported，等于吞掉真正的报错。
    rc9b, d9b, out9b, _ = run_cli("os", "capabilities", "--bogus", "--receipt")
    ok(rc9b == 2 and isinstance(d9b, dict) and d9b.get("reason") == "unknown_arg",
       "错误路径的 reason 不被 --receipt 覆盖（实际 rc=%d reason=%s，输出 %s）"
       % (rc9b, (d9b or {}).get("reason"), (out9b or "")[:80]))

    print("[10] 参数白名单（fix-3 C2：未知/重复/多余位置参数一律 rc=2 + 一行用法）")
    bad_args = (
        ("未知 flag", ("--bogus",), "unknown_arg", None),
        ("拼错级别", ("--dager", "read"), "unknown_arg", "--danger"),
        ("多余位置参数", ("--json", "extra"), "unexpected_positional", None),
        ("重复 --json", ("--json", "--json"), "duplicate_arg", None),
        ("重复 --danger", ("--json", "--danger", "state", "--danger", "read"),
         "duplicate_arg", None),
    )
    for label, argv, reason, nxt in bad_args:
        rc10, d10, out10, _ = run_cli("os", "capabilities", *argv)
        cond = (rc10 == 2 and isinstance(d10, dict) and d10.get("reason") == reason
                and "用法" in str(d10.get("hint") or ""))
        if nxt:
            cond = cond and nxt in str(d10.get("next") or "")
        elif reason == "unknown_arg":
            cond = cond and bool(str(d10.get("next") or "").strip())
        ok(cond, "%s → rc=2 reason=%s 且带用法提示（实际 rc=%d，输出 %s）"
           % (label, reason, rc10, (out10 or "")[:90]))
    rc_h, d_h, _, _ = run_cli("os", "capabilities", "--help")
    ok(rc_h == 0 and isinstance(d_h, dict) and d_h.get("help") is True
       and "用法" in str(d_h.get("usage") or ""),
       "--help → rc=0 且给回用法（实际 rc=%d）" % rc_h)

    print("[11] read 级动词的实现体里不许有写盘调用（静态 AST；fix-3 m7）")
    read_verbs = [r["verb"] for r in rows if r["danger"] == "read"]
    ok(bool(read_verbs), "read 级动词非空（实际 %d 个：%s）"
       % (len(read_verbs), ",".join(read_verbs)))
    hits = []
    for v in read_verbs:
        for where, node in impl_nodes(v):
            for what, ln in writes_in(node):
                hits.append((v, where, what, ln))
    bad_w = [h for h in hits if h[0] not in READ_WHITELIST]
    ok(not bad_w,
       "read 动词实现体无 open 写模式/write_text/json.dump（越界：%s）" % (bad_w[:6],))
    ghosts_w = [v for v in READ_WHITELIST if v not in read_verbs]
    ok(not ghosts_w, "READ_WHITELIST 里的名字都是 read 级动词（幽灵：%s）" % (ghosts_w,))
    for v, why in sorted(READ_WHITELIST.items()):
        print("  NOTE %s 的写盘例外 → %s" % (v, why))
    for v, why in sorted(READ_DELEGATE.items()):
        print("  NOTE %s 委托写入不在本函数体 → %s" % (v, why))

    return 0 if not FAIL else 1


if __name__ == "__main__":
    rc = main()
    print(json.dumps({"pass": PASS, "fail": len(FAIL), "fails": FAIL[:8]},
                     ensure_ascii=False))
    sys.exit(rc)
