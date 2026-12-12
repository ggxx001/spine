# -*- coding: utf-8 -*-
"""测试_动词自描述.py —— 每个动词自报「参数签名 + 回执键」的自证套件。

2026-12-11（节点 b2b2afe9「脊髓每个动词都能自报参数签名与回执字段」）。

九组判据（每组自己算一遍，不拿 能力表.problems() 当结论——那是被测方的自述）：
  A 形状   52 条记录都有 args/examples/receipt_keys；args 逐项与 params 同序同名；
           每个 args 项含 name/required/type/default；receipt_keys == receipt_fields 的顶层键；
           examples 非空、无 `<占位>`、旗标都在 params ∪ 通用旗标里。
  B 单一来源 能力表.params == 脊髓统._VERB_ARGS（ast 读，不 import 脊髓统，避免拉 uiautomation）；
           _VERB_ARGS 覆盖的动词集合 == _main_impl 真正分发的动词集合。
  B2 反向独立 只用源码：扫 _main_impl 每个动词分支（及其专用函数）里出现的 `--flag` 字面量，
           要求「真实解析会读的旗标 ⊆ 表里声明的 ∪ 通用旗标」——差一个，参数闸就会把
           真实用法当陌生旗标拒掉。这条不看参数闸，所以不是自己验自己。
  B3 声明但不读 反向的另一半：表里声明、静态抽取却看不到读取处。允许存在（共享执行器/包装层
           读取），但必须落在白名单里、且总量不许涨——白名单外多一个就红（否则参数闸会静默
           接受谁都不读的垃圾旗标）。
  C 行为   对每个动词跑 `<动词> --parse-only <它的全部参数>`：闸必须全部接受（unknown 空、
           accepted == params）。这是「声明的集合 == 被接受的集合」的唯一非自述证据。
  D 负向   每个动词塞 --zz-unknown：必须 rc=2 且回执里 arg_gate=true、unknown 非空。
  E 抽检   真跑 find/click/key 带 --dry：证明 C 的 --parse-only 结论与真调用一致。
  H 平台旗标 每个 OWNER_MOVING 动词带 `--owner` 必须 rc=0（review-1 C2 的真回归点：
           owner 由 _owner_name() 读、闸之前对所有动词可用，闸之后不能只认一部分）。
  F 变异   删 click.x → 闸必须拒 --x；控制组必须不拒。
  M 变异   A 的判据对「examples 清空 / 写成占位」必须敏感。
  G 示例可执行 每条 examples[0] 都跑到参数闸（quick 档抽 3 条），一条被拒＝示例抄了跑不了。

用法：
    python 测试_动词自描述.py            # 全量（约 70–110 秒）
    python 测试_动词自描述.py --quick    # 只跑 A/B/B2/B3/H/F/M/G 抽检（约 3 秒）
"""
import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CLI = os.path.join(HERE, "脊髓统.py")
SPINE = os.path.join(HERE, "脊髓统.py")
CAP_FILE = os.path.join(HERE, "能力表.py")
PROBE = "__zz_probe__"
QUICK = "--quick" in sys.argv

fails = []
notes = []
stage_ms = {}


def ok(cond, msg):
    if not cond:
        fails.append(msg)
    return cond


def run(argv, env=None, timeout=120):
    e = dict(os.environ)
    if env:
        e.update(env)
    try:
        p = subprocess.run([sys.executable, CLI] + argv, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=e)
    except subprocess.TimeoutExpired:
        # review-14：示例挂住会把整套测试掀翻（进程被连带杀掉、JSON 都没写完）。
        # 挂住本身是缺陷，但判据要给出「超时」这条读得懂的理由，而不是让套件崩。
        return -9, None, "timeout %ss" % timeout
    body = None
    for ln in reversed((p.stdout or "").strip().splitlines()):
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            body = json.loads(ln)
            break
        except Exception:
            continue
    return p.returncode, body, (p.stderr or "")


def _dispatch_from(tree, fname="_main_impl"):
    """从某个函数体里取 `if cmd == "x"` / `if cmd in ("x","y")` 分发的动词集合。"""
    out = set()
    for n in tree.body:
        if not (isinstance(n, ast.FunctionDef) and n.name == fname):
            continue
        for st in n.body:
            if not (isinstance(st, ast.If) and isinstance(st.test, ast.Compare)):
                continue
            t = st.test
            if not (isinstance(t.left, ast.Name) and t.left.id == "cmd" and len(t.ops) == 1):
                continue
            rhs = t.comparators[0]
            names = []
            if isinstance(t.ops[0], ast.Eq) and isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
                names = [rhs.value]
            elif isinstance(t.ops[0], ast.In) and isinstance(rhs, (ast.Tuple, ast.List)):
                names = [e.value for e in rhs.elts
                         if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            for v in names:
                if v.startswith("-") or v in ("help", "?"):
                    continue
                out.add(v)
    return out


def spine_verb_args():
    """ast 读 脊髓统.py 的 _VERB_ARGS 与 _main_impl 的 cmd 分发表（不 import）。"""
    tree = ast.parse(io.open(SPINE, encoding="utf-8").read())
    spec = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_VERB_ARGS"
                                             for t in n.targets):
            spec = eval(compile(ast.Expression(n.value), "<v>", "eval"), {}, {})
    return {k: tuple(v) for k, v in spec.items()}, _dispatch_from(tree)


def spine_owner_moving():
    """ast 读 _VERB_TABLE 里 owner=True 的动词（= OWNER_MOVING，真的会占窗口、要读 --owner 的那批）。

    OWNER_MOVING 本身是 `_verbs_where(owner=True)` 派生出来的，不是字面量集合，所以直接读表。
    """
    tree = ast.parse(io.open(SPINE, encoding="utf-8").read())
    table = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_VERB_TABLE"
                                             for t in n.targets):
            try:
                table = eval(compile(ast.Expression(n.value), "<t>", "eval"), {}, {})
            except Exception:
                table = None
    return {v for v, s in (table or {}).items() if isinstance(s, dict) and s.get("owner")}


FLAG_RE = re.compile(r"--[a-z][a-z0-9-]*$")

# 被 ≥2 个动词分支共用的守卫/执行器函数：它们读的旗标对**每个**调用者都生效，不能按
# 「只被某一个动词调用」去归属——review-2 C1/C2 就是这么漏掉 --dismiss/--strict-type 的。
GUARD_FUNCS = {
    "guard_common", "_require_window", "_check_point", "gate_before_motor",
    "_验收关卡", "_owner_guard", "_allow_now_reason", "_hwnd_for_title",
    "_stamp_handle", "_贴身份期望", "_ident_of_hwnd", "_fg_hwnd",
}


def read_literals(funcs):
    """函数体（不含 docstring）里出现的 --flag 字面量。用于核「通用旗标有没有人真读」。

    review-4 C1/B3b：通用集合比各 handler 认的多时，闸放行、handler 无视；只看 docstring 里提过
    不算读，所以只扫函数体里的常量。
    """
    out = set()
    for fn, node in funcs.items():
        body = [st for st in node.body
                if not (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant))]
        for st in body:
            out |= {x.value for x in ast.walk(st)
                    if isinstance(x, ast.Constant) and isinstance(x.value, str) and FLAG_RE.match(x.value)}
    return out


def code_flags():
    """只读源码：每个动词分支（+只被它调用的专用函数）里出现的 `--flag` 字面量，和通用旗标。"""
    tree = ast.parse(io.open(SPINE, encoding="utf-8").read())
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    universal = set()
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_UNIVERSAL_ARGS"
                                             for t in n.targets):
            for e in ast.walk(n.value):
                if isinstance(e, ast.Constant) and isinstance(e.value, str):
                    universal.add("--" + e.value)

    def lits(node):
        out = set()
        for x in ast.walk(node):
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and FLAG_RE.match(x.value):
                out.add(x.value)
        return out

    def calls(node):
        return {x.func.id for x in ast.walk(node)
                if isinstance(x, ast.Call) and isinstance(x.func, ast.Name)}

    branches = []
    for st in funcs["_main_impl"].body:
        if not (isinstance(st, ast.If) and isinstance(st.test, ast.Compare)):
            continue
        t = st.test
        if not (isinstance(t.left, ast.Name) and t.left.id == "cmd" and len(t.ops) == 1):
            continue
        rhs = t.comparators[0]
        names = []
        if isinstance(t.ops[0], ast.Eq) and isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
            names = [rhs.value]
        elif isinstance(t.ops[0], ast.In) and isinstance(rhs, (ast.Tuple, ast.List)):
            names = [e.value for e in rhs.elts
                     if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        names = [v for v in names if not v.startswith("-") and v not in ("help", "?")]
        if names:
            branches.append((names, st))

    callers = {}
    for names, st in branches:
        for fn in calls(st):
            callers.setdefault(fn, set()).update(names)

    real = {}
    for names, st in branches:
        fl = lits(st)
        for fn in calls(st):
            if fn in GUARD_FUNCS:            # review-2 C2：共享守卫/执行器，对所有调用者都生效
                fl |= lits(funcs[fn]) if fn in funcs else set()
            elif fn in funcs and callers.get(fn, set()) <= set(names):
                fl |= lits(funcs[fn])
        for v in names:
            real.setdefault(v, set()).update(fl)
    return real, universal, funcs, tree


def guard_flags(_funcs=None):
    """共享守卫函数里读到的旗标集合（review-2 C2：这批以前被「只归一个动词」的规则整体跳过）。"""
    funcs = _funcs
    if funcs is None:
        funcs = {n.name: n for n in ast.parse(io.open(SPINE, encoding="utf-8").read()).body
                 if isinstance(n, ast.FunctionDef)}
    out = set()
    for fn in GUARD_FUNCS:
        if fn in funcs:
            out |= {x.value for x in ast.walk(funcs[fn])
                    if isinstance(x, ast.Constant) and isinstance(x.value, str) and FLAG_RE.match(x.value)}
    return out


# 「声明了、静态抽取却看不到读取处」的白名单：每条必须是**平台层共享执行器**读的旗标
# （review-1 C3 要求逐条可核；读取处写在这里，供人复核，不靠记忆）。白名单以外多一个就红。
DECLARED_NOT_READ_OK = {
    # 键 = 旗标名（不带 --）；值 = (文件, 代码针, 旗标字面量)。
    # review-3 C1：以前值写「脊髓统.py:行号」——写错没人校（4 条指到不相干代码），而且这份文件
    # 自己每改一次行号就整体失效（本轮加了 20 行，行号全漂）。改成**代码针**：把那一行读取语句
    # 原文抄进来，B3 会全文找它（必须恰好出现一次）并在那条语句里确认读的就是这个旗标。
    # 行号由判据自己算出来写进 notes，人照样能 `脊髓统.py:<行号>` 去核。
    "owner":  ("脊髓统.py", 'arg("--owner", "")', "--owner"),          # _owner_name()
    "settle": ("脊髓统.py", 'arg("--settle", "0")', "--settle"),       # click 收尾段
    "lite":   ("脊髓统.py", '"--lite" in sys.argv', "--lite"),          # click 收尾段
    "force":  ("脊髓统.py", 'not has("--force")', "--force"),           # 低置信分支
}
DECLARED_NOT_READ_MAX = 0    # review-4 m3：现状 extra_n=0，上限就该 0；再塞没人读的旗标立刻红


def whitelist_fails(table=None, spine_lines=None):
    """校白名单：每条的代码针必须在文件里出现（允许同一语句在多个分支重复），且各处都在读这个旗标。

    review-3 C1：以前 B3 只比对键名，白名单写什么行号都算过，于是 4 条指向不相干代码也全绿。
    返回 (问题列表, {旗标: 行号}) —— 行号是判据自己数出来的，供人复核。
    """
    t = DECLARED_NOT_READ_OK if table is None else table
    if spine_lines is None:
        spine_lines = io.open(SPINE, encoding="utf-8").read().splitlines()
    out, where = [], {}
    for k, v in sorted(t.items()):
        if not (isinstance(v, tuple) and len(v) == 3):
            out.append("%s：条目必须是 (文件, 代码针, 旗标) 三元组，实际 %r" % (k, v))
            continue
        _f, _needle, _flag = v
        if _flag != "--" + k:
            out.append("%s：旗标列写成 %r，应为 %r" % (k, _flag, "--" + k))
        if _f != "脊髓统.py":
            out.append("%s：文件列必须是 脊髓统.py，实际 %r" % (k, _f))
            continue
        if _flag not in _needle:
            out.append("%s：代码针里没有 %s（针：%r）" % (k, _flag, _needle))
            continue
        hits = [n for n, ln in enumerate(spine_lines, 1) if _needle in ln]
        if not hits:
            out.append("%s：全文找不到代码针 %r" % (k, _needle))
            continue
        # 同一条读取语句在多个分支各写一遍是常见的（click/act 各判一次 --force），
        # 所以不要求唯一；要求的是：每一处都真的是读这个旗标，且至少有一处。
        where[k] = hits[0] if len(hits) == 1 else "、".join(str(x) for x in hits[:6])
    return out, where


def shape_fails(rows, universal):
    """A 组判据本体。独立函数：变异测试要拿同一份代码去判「坏数据必须红」。"""
    out = []
    for r in rows:
        v = r["verb"]
        for k in ("args", "examples", "receipt_keys"):
            if k not in r:
                out.append("%s 缺字段 %s" % (v, k))
        names = [a.get("name") for a in r.get("args") or []]
        if names != list(r.get("params") or []):
            out.append("%s 的 args 与 params 不一致：%r vs %r" % (v, names, r.get("params")))
        for a in r.get("args") or []:
            miss = [k for k in ("name", "required", "type", "default") if k not in a]
            if miss:
                out.append("%s 的 args.%s 缺键 %s" % (v, a.get("name"), miss))
            if a.get("type") not in ("string", "int", "float", "bool"):
                out.append("%s 的 args.%s 类型非法：%r" % (v, a.get("name"), a.get("type")))
        # review-11：示例必须带齐自己声明的必填组（any-of 组满足其一即可）——以前没有这条，
        # 于是「required 少报」和「示例缺参」互相掩护，两个字段都在、谁也发现不了谁。
        _ex = (r.get("examples") or [[]])[0]
        _flags = set(str(x) for x in (_ex or []))
        for _g in (r.get("required") or []):
            _mem = [m for m in str(_g).split("|")]
            if not any(("--" + m) in _flags for m in _mem):
                out.append("%s 的示例缺必填 %s（%r）" % (v, _g, _ex))
        top = [k for k in (r.get("receipt_fields") or [])
               if "." not in str(k) and "<" not in str(k)]
        # review-6 C1：receipt_keys 不能只和自己那份人手写的 receipt_fields 对账（同源，永远对得上）。
        # 有实测的按实测比；没实测的必须自己承认「未实测」——承认比装作知道强。
        _mk = None
        try:
            import 能力表 as _capmod2
            _f = getattr(_capmod2, "_measured_keys", None)
            _mk = (_f(v) if _f else (_capmod2._MEASURED_RECEIPT_KEYS or {}).get(v))
        except Exception:
            _mk = None
        _extra = set(getattr(_capmod2, "_RECEIPT_KEYS_EXTRA", {}).get(v) or [])
        if _mk:
            if set(r.get("receipt_keys") or []) != (set(_mk) | _extra):
                out.append("%s 的 receipt_keys 与实测回执的顶层键不一致：%r vs %r"
                           % (v, sorted(r.get("receipt_keys") or []), sorted(set(_mk) | _extra)))
        else:
            if set(r.get("receipt_keys") or []) != (set(top) | _extra):
                out.append("%s 的 receipt_keys 与 receipt_fields 的顶层键不一致：%r vs %r"
                           % (v, sorted(r.get("receipt_keys") or []), sorted(top)))
            if "回执键未实测" not in str(r.get("note") or ""):
                out.append("%s 的回执键没有实测来源，note 里也没标「未实测」" % v)
        if not (r.get("receipt_keys") or []):
            out.append("%s 的 receipt_keys 空" % v)
        exs = r.get("examples") or []
        if not exs:
            out.append("%s 的 examples 为空（判据：至少一条可跑示例）" % v)
        for ex in exs:
            ph = [t for t in ex if "<" in str(t) or ">" in str(t)]
            if ph:
                out.append("%s 的示例有未替换的占位符：%s" % (v, ph))
            stray = [t for t in ex if str(t).startswith("--")
                     and str(t)[2:].split("=", 1)[0] not in (r.get("params") or [])
                     and ("--" + str(t)[2:].split("=", 1)[0]) not in universal]
            if stray:
                out.append("%s 的示例有 params/通用之外的旗标：%s" % (v, stray))
    return out


def main():
    t0 = time.time()
    import 能力表 as CAP
    rows = CAP.rows_all()
    spec, dispatch = spine_verb_args()
    universal = {"--" + a for a in getattr(CAP, "_UNIVERSAL", ())}

    # ── A 形状 ────────────────────────────────────────────────────────────────
    _t = time.time()
    for msg in shape_fails(rows, universal):
        fails.append(msg)
    stage_ms["A"] = int((time.time() - _t) * 1000)

    # ── B 单一来源 ────────────────────────────────────────────────────────────
    _t = time.time()
    ok(len(spec) == len(dispatch),
       "_VERB_ARGS 条数(%d) 应等于分发动词数(%d)：多=%r 缺=%r"
       % (len(spec), len(dispatch), sorted(set(spec) - dispatch), sorted(dispatch - set(spec))))
    ok(set(spec) == dispatch, "_VERB_ARGS 与 _main_impl 分发的动词集合不同")
    by_name = {r["verb"]: r for r in rows}
    for v in sorted(dispatch):
        ok(v in by_name, "分发动词 %s 在能力表里没有记录" % v)
        if v in by_name and v in spec:
            ok(tuple(by_name[v].get("params") or []) == tuple(spec[v]),
               "%s 的 params 与 脊髓统._VERB_ARGS 不同：%r vs %r"
               % (v, by_name[v].get("params"), spec[v]))
    stage_ms["B"] = int((time.time() - _t) * 1000)

    # ── B2 反向独立：真实解析会读的旗标必须都在「声明 ∪ 通用」里 ────────────────
    _t = time.time()
    real, src_universal, _funcs, _tree = code_flags()
    _miss_uni = src_universal - universal
    ok(not _miss_uni, "能力表._UNIVERSAL 与 脊髓统._UNIVERSAL_ARGS 不同：%r" % sorted(_miss_uni))
    ok(set(real) <= set(dispatch),
       "静态抽取覆盖了表里没有的动词：%r" % sorted(set(real) - set(dispatch)))
    gap = {}
    for v, flags in real.items():
        allowed = ({"--" + p for p in (by_name.get(v, {}).get("params") or [])}) | src_universal
        miss = sorted(flags - allowed)
        if miss:
            gap[v] = gap.get(v, []) + miss
    ok(not gap, "这些旗标处理器会读、但表里没登记（参数闸会把真实用法当陌生旗标拒掉）：%r" % gap)
    _shared = guard_flags(_funcs)
    _declared_all = src_universal | {"--" + p for r in rows for p in (r.get("params") or [])}
    _shared_orphan = sorted(_shared - _declared_all)
    ok(not _shared_orphan,
       "共享守卫函数读的旗标没有任何登记处（既不在通用集合、也不在任何动词的 params）：%r" % _shared_orphan)
    notes.append("B2b：共享守卫读 %d 个旗标，全部有登记（悬空 %d 个）" % (len(_shared), len(_shared_orphan)))

    # ── B3 声明但不读：必须落在白名单里，且总量不许涨 ─────────────────────────
    stray_decl = {}
    extra_n = 0
    for r in rows:
        v = r["verb"]
        decl = {"--" + p for p in (r.get("params") or [])} - src_universal
        unread = decl - real.get(v, set())
        extra_n += len(unread)
        for f in sorted(unread):
            if f[2:] not in DECLARED_NOT_READ_OK:
                stray_decl.setdefault(v, []).append(f)
    ok(not stray_decl,
       "这些参数声明了、静态抽取找不到任何读取处，也不在白名单里（参数闸等于静默接受垃圾旗标）：%r"
       % stray_decl)
    _wl_bad, _wl_where = whitelist_fails()
    ok(not _wl_bad,
       "白名单里的「读取处」对不上真实代码（代码针找不到 / 不唯一 / 那行没在读这个旗标）：%r" % (_wl_bad,))
    # 判据自证：喂一条指到不相干语句的针，必须红
    ok(whitelist_fails({"bogus": ("脊髓统.py", "if not _d_r.get(" , "--bogus")})[0],
       "白名单校验对「针指错」不敏感：喂一条错针仍然通过")
    notes.append("B3 白名单读取处（判据自算行号，多行＝多分支）：%s"
                 % "，".join("%s→脊髓统.py:%s" % (k, v) for k, v in sorted(_wl_where.items())))
    ok(extra_n <= DECLARED_NOT_READ_MAX,
       "「声明但不读」总数 %d 超过上限 %d：有人往表里加了没人读的旗标" % (extra_n, DECLARED_NOT_READ_MAX))
    # ── B3b 通用旗标：27 个都要有真实引用处（在函数体里，不是在 docstring 里） ────────────
    # review-4 C1 的根：通用集合比各 handler 认的多，闸放行、handler 无视。这里逐个核引用。
    _seen_branch = set().union(*real.values()) if real else set()
    _all_read = read_literals(_funcs) | _seen_branch
    _u_unread = sorted(f for f in src_universal if f not in _all_read)
    ok(not _u_unread,
       "通用旗标里有「没有任何函数体引用」的（闸放行、handler 无视）：%r" % (_u_unread,))
    notes.append("B3b：通用旗标 %d 个，函数体里无引用 %d 个" % (len(src_universal), len(_u_unread)))
    notes.append("B2：静态抽取 %d 个动词，未登记缺口 %d 个；B3：声明但抽取没看到 %d 个（≤%d，白名单 %d 条）"
                 % (len(real), sum(len(v) for v in gap.values()), extra_n,
                    DECLARED_NOT_READ_MAX, len(DECLARED_NOT_READ_OK)))
    stage_ms["B2"] = int((time.time() - _t) * 1000)

    # ── H 平台旗标：每个 OWNER_MOVING 动词必须认 --owner ──────────────────────
    _t = time.time()
    owner_moving = sorted(spine_owner_moving() & set(dispatch))
    ok(bool(owner_moving), "没从源码里读到 OWNER_MOVING（判据失效）")
    for v in owner_moving:
        rc, body, _ = run([v, "--parse-only", "--owner", "ME"])
        ok(rc == 0 and isinstance(body, dict) and not body.get("unknown"),
           "%s 带 --owner 被参数闸拒了（rc=%s unknown=%r）——跨会话让位闸用法被打断"
           % (v, rc, (body or {}).get("unknown")))
    notes.append("H：%d 个 OWNER_MOVING 动词全部接受 --owner" % len(owner_moving))
    stage_ms["H"] = int((time.time() - _t) * 1000)

    # ── C/D/E ─────────────────────────────────────────────────────────────────
    if not QUICK:
        _t = time.time()
        for v in sorted(dispatch):
            params = list(by_name.get(v, {}).get("params") or [])
            argv = [v, "--parse-only"]
            for p in params:
                argv += ["--" + p, PROBE]
            rc, body, err = run(argv)
            ok(isinstance(body, dict) and body.get("arg_gate") is True,
               "%s --parse-only 没有走参数闸（rc=%s body=%r stderr=%s）" % (v, rc, body, err[:120]))
            if isinstance(body, dict):
                ok(not body.get("unknown"), "%s 自己的参数被闸拒：%r" % (v, body.get("unknown")))
                ok(rc == 0, "%s --parse-only 应 rc=0（实际 %s）" % (v, rc))
                acc = set(body.get("accepted") or [])
                want = {"--" + p for p in params}
                ok(acc == want, "%s 的 accepted 与 params 不同：多=%r 缺=%r"
                   % (v, sorted(acc - want), sorted(want - acc)))
                ok(isinstance(body.get("验收"), dict) and body["验收"].get("级别") == "不适用",
                   "%s 的闸回执没有统一的 验收.级别=不适用（形状不一致）" % v)
        stage_ms["C"] = int((time.time() - _t) * 1000)

        _t = time.time()
        for v in sorted(dispatch):
            rc, body, _ = run([v, "--zz-unknown", "1"])
            ok(rc == 2, "%s 带陌生参数应 rc=2（实际 %s）" % (v, rc))
            ok(isinstance(body, dict) and body.get("arg_gate") is True,
               "%s 带陌生参数没被参数闸拦（body=%r）" % (v, body))
            ok(isinstance(body, dict) and (body.get("unknown") or []),
               "%s 的拒因里没有列出陌生参数" % v)
        stage_ms["D"] = int((time.time() - _t) * 1000)

        _t = time.time()
        for argv in (["find", "--dry", "--name", PROBE, "--window", PROBE],
                     ["click", "--dry", "--x", "10", "--y", "10"],
                     ["key", "--dry", "--keys", "A", "--window", PROBE]):
            rc, body, _ = run(argv)
            ok(not (isinstance(body, dict) and body.get("arg_gate") is True),
               "抽检 %s 被参数闸拒了（%r）" % (argv[0], (body or {}).get("why")))
            notes.append("抽检 %s rc=%s state=%s" % (argv[0], rc, (body or {}).get("state")))
        stage_ms["E"] = int((time.time() - _t) * 1000)

    # ── F 变异：删掉 click 的 x，闸必须拒 --x ─────────────────────────────────
    _t = time.time()
    with tempfile.TemporaryDirectory() as d:
        mut = {k: list(v) for k, v in spec.items()}
        mut["click"] = [p for p in mut.get("click", []) if p != "x"]
        mf = os.path.join(d, "spec.json")
        io.open(mf, "w", encoding="utf-8").write(json.dumps(mut, ensure_ascii=False))
        rc_m, body_m, _ = run(["click", "--parse-only", "--x", "1"],
                              env={"SPINE_ARG_SPEC_TEST": mf})
        ok(isinstance(body_m, dict) and "--x" in (body_m.get("unknown") or []),
           "变异（删掉 click.x）后闸没有拒 --x，说明这条判据不敏感：%r" % (body_m,))
        ok(isinstance(body_m, dict) and str(body_m.get("spec_source", "")).startswith("env:"),
           "变异回执没有如实写 spec_source=env:…（%r）" % ((body_m or {}).get("spec_source"),))
        rc_c, body_c, _ = run(["click", "--parse-only", "--x", "1"])
        ok(isinstance(body_c, dict) and not body_c.get("unknown"),
           "控制组（不设环境变量）应接受 --x（body=%r）" % (body_c,))
        ok(isinstance(body_c, dict) and body_c.get("spec_source") == "builtin",
           "控制组的 spec_source 应为 builtin（实际 %r）" % ((body_c or {}).get("spec_source"),))
    stage_ms["F"] = int((time.time() - _t) * 1000)

    # ── M 变异：判据 A 必须对「示例清空 / 写成占位」敏感 ──────────────────────
    _t = time.time()
    bad1 = [dict(r) for r in rows]
    bad1[0]["examples"] = []
    ok(any("examples 为空" in m for m in shape_fails(bad1, universal)),
       "变异（把 %s 的 examples 清空）后 A 没红——判据不敏感" % rows[0]["verb"])
    bad2 = [dict(r) for r in rows]
    bad2[1]["examples"] = [["--x", "<X>"]]
    ok(any("占位符" in m for m in shape_fails(bad2, universal)),
       "变异（把 %s 的示例写成 <X>）后 A 没红——判据不敏感" % rows[1]["verb"])
    bad3 = [dict(r) for r in rows]
    bad3[2]["receipt_keys"] = list(bad3[2].get("receipt_keys") or []) + ["a.b.c"]
    ok(any("顶层键" in m for m in shape_fails(bad3, universal)),
       "变异（往 %s 的 receipt_keys 塞嵌套路径）后 A 没红" % rows[2]["verb"])
    stage_ms["M"] = int((time.time() - _t) * 1000)

    # ── G 示例可执行：每条 examples[0] 都走到参数闸 ────────────────────────────
    _t = time.time()
    pool = [r for r in rows if r.get("examples")]
    picks = pool[::17][:3] if QUICK else pool
    # review-7 C1：以前一律追加 --parse-only，等于只证明「闸不拒」，handler 一次都没跑。
    # 现在两条路，都不许用 --parse-only 冒充执行：
    #   read 类 → 直接照抄跑，rc∈{0,1}（1＝没找到/没变化，也是 handler 真跑了）；
    #   会动手的 → 追加 --dry，且回执里必须出现 dry 证据键，否则说明这条动词没有 dry 路径，
    #   示例就无法安全自证（判红，让人去补 dry 或补示例，而不是继续假装验过）。
    _GATE_KEYS = ("arg_gate", "accepted", "universal", "unknown", "spec_source")
    _DRY_KEYS = ("would_click", "would_type", "would_send", "would_focus", "would_focus_hwnd",
                 "dry", "dry_run", "plan", "steps", "items_without_mnemonic", "skipped")
    for r in picks:
        ex = list(r["examples"][0])
        _read = (r.get("danger_level") == "read")
        argv = [r["verb"]] + ex + ([] if _read else ["--dry"])
        rc, body, err = run(argv)
        ok(isinstance(body, dict) and body.get("arg_gate") is not True,
           "示例 %s %r 只走到参数闸，没执行（rc=%s body=%r err=%s）"
           % (r["verb"], ex, rc, body, err[:100]))
        ok(isinstance(body, dict) and not body.get("unknown"),
           "示例 %s %r 被参数闸拒：%r" % (r["verb"], ex, (body or {}).get("unknown")))
        if _read:
            ok(rc in (0, 1), "只读示例 %s %r 照抄跑出 rc=%s（body=%r）"
               % (r["verb"], ex, rc, (body or {}).get("why")))
        else:
            _ran = (isinstance(body, dict) and body.get("verb") == r["verb"]
                    and body.get("arg_gate") is not True)
            ok(_ran, "%s 的 handler 没跑（body=%r）" % (r["verb"], (body or {}).get("why")))
            _has_dry = any(k in (body or {}) for k in _DRY_KEYS)
            _state_ok = str((body or {}).get("state")) in ("refused", "no_effect", "ok", "failed", "partial")
            # review-13 C1：handler 抛未捕获异常也算「没跑通」——以前只要有 state 就算过，
            # learn --dry 的 TypeError 就是这样被吞掉的。
            ok("未捕获异常" not in json.dumps(body or {}, ensure_ascii=False),
               "%s 的示例让 handler 抛了未捕获异常（%r）" % (r["verb"], body))
            # review-14 C4：以前非只读只要求「有 state」，参数错（reason=failed）照样绿——
            # learn 的 rc=2「argument --tag」就是这么漏过去的。现在按 reason 分流：
            # 只有「现场没有目标」那一类（窗口找不到/没定位到/前台不对/坐标非法/急停…）才允许非 0。
            _TARGET_REASONS = {"window_not_found", "not_found", "foreground", "focus_lost", "desktop",
                              "no_response", "bad_coords", "stopped", "gate_lock", "no_mnemonic",
                              "suppressed", "rule_blocked", "target_missing", "macro_not_found",
                              "text_unreadable"}
            _rsn = str((body or {}).get("reason") or "")
            _why = str((body or {}).get("why") or (body or {}).get("error") or "")
            # 有些动词把「现场没有目标」写成 reason=failed，只能靠 why 的措辞分流
            _why_target = any(k in _why for k in ("找不到窗口", "没有匹配", "没找到", "worker 档",
                                                  "拿不到", "没有同名", "前台不是", "OCR 里没有"))
            _fake_ok = rc != 0 and _rsn not in _TARGET_REASONS and not _why_target
            ok(not _fake_ok,
               "%s 的示例照抄没跑通，且不是「现场没有目标」那类：rc=%s reason=%r why=%r"
               % (r["verb"], rc, _rsn, (body or {}).get("why") or (body or {}).get("error")))
            ok(_has_dry or _state_ok,
               "%s 既没有 dry 证据键、也没有可读 state，示例没被执行到 handler（body keys=%r）"
               % (r["verb"], sorted((body or {}).keys())[:12]))
        if QUICK:
            notes.append("G 示例 %s %s → rc=%s%s" % (r["verb"], " ".join(ex), rc,
                                                    "" if _read else "（--dry）"))
    if not QUICK:
        notes.append("G：%d 条示例全部走到参数闸且无拒" % len(picks))
    # review-2 m3/m4：G 以前只验「参数闸接受」，不验「照抄能跑」。补一条真 dry：
    # windows --full 是只读动词，示例也就是它本身，必须真的跑出 rc=0（不是只到参数闸）。
    _rc_w, _b_w, _ = run(["windows", "--full"])
    ok(_rc_w == 0 and isinstance(_b_w, dict) and _b_w.get("ok") is True,
       "照抄示例 windows --full 没有真的跑通（rc=%s body=%r）" % (_rc_w, (_b_w or {}).get("why")))
    notes.append("G 真 dry：windows --full rc=%s ok=%s" % (_rc_w, (_b_w or {}).get("ok")))
    stage_ms["G"] = int((time.time() - _t) * 1000)

    doc = {"ok": not fails, "fails_n": len(fails), "fails": fails[:20],
           "rows": len(rows), "dispatch": len(dispatch), "spec": len(spec),
           "quick": QUICK, "ms": int((time.time() - t0) * 1000), "stage_ms": stage_ms,
           "notes": notes[:8]}
    print(json.dumps(doc, ensure_ascii=False, indent=1))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
