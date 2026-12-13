# -*- coding: utf-8 -*-
"""测试_闸与清单单一来源.py（2026-12-11 fix-core-1）

锁四条「不许再有第二份实现」的静态判据：
  (a) 折叠白名单只有一个来源：_RECEIPT_KEEP 全文件只赋值一次且是 frozenset；
      _RECEIPT_CRITICAL 以 _RECEIPT_KEEP | frozenset({...}) 的形式派生（不再手抄一份 29 项）。
  (b) type --handle 段不再自己算让位阈值、不再自己写 _GATE_OVERRIDE：
      段内不得出现 "_need_t = 4.0" 与 'globals()["_GATE_OVERRIDE"] ='，
      且必须出现 _yield_gate() 与 guard_common( 两个入口（与服务层同一条路）。
  (c) _VERB_TABLE 派生出的动词集合 == ast 扫 _main_impl 得到的 cmd 集合。
  (d) 变异判红：把 _VERB_TABLE 里某个动词删掉后，(c) 必须判红。

不 import、不点键鼠、不起服务：整份源码 exec 到临时命名空间里取值（__name__ 非 __main__）。
用法：py -3.11 测试_闸与清单单一来源.py
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "脊髓统.py")

fails = []
checks = []


def ok(cond, name, note=""):
    checks.append((bool(cond), name, note))
    if not cond:
        fails.append("%s%s" % (name, ("：" + note) if note else ""))
    print(("PASS " if cond else "FAIL ") + name + (("  " + note) if note else ""))


def read_src():
    with open(SRC, "r", encoding="utf-8") as f:
        return f.read()


def load_ns(src, name="spinal_under_test"):
    """把源码 exec 进一个独立命名空间（__name__ 不是 __main__，不跑 CLI）。"""
    ns = {"__name__": name, "__file__": SRC, "__builtins__": __builtins__}
    exec(compile(src, SRC, "exec"), ns)
    return ns


def scan_cmds(src):
    """ast 扫 _main_impl 直接子节点里的 if cmd == "x" / if cmd in (...)，与 _caps_scan 同口径。"""
    tree = ast.parse(src)
    fn = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_main_impl":
            fn = node
            break
    if fn is None:
        raise RuntimeError("脊髓统.py 找不到 _main_impl")
    out = []
    for node in fn.body[0].body if isinstance(fn.body[0], ast.If) else fn.body:
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Compare):
                continue
            if not (isinstance(sub.left, ast.Name) and sub.left.id == "cmd"):
                continue
            if len(sub.ops) != 1:
                continue
            op, right = sub.ops[0], sub.comparators[0]
            vals = []
            if isinstance(op, ast.Eq) and isinstance(right, ast.Constant) and isinstance(right.value, str):
                vals = [right.value]
            elif isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)):
                vals = [e.value for e in right.elts
                        if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            for v in vals:
                if v.startswith("-") or v in ("--help", "-h", "help", "?"):
                    continue
                if v not in out:
                    out.append(v)
    return out


def count_assign(tree, name):
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    n += 1
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            t = node.target
            if isinstance(t, ast.Name) and t.id == name:
                n += 1
    return n


def assignment_value(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            t = node.targets[0]
            if isinstance(t, ast.Name) and t.id == name:
                return node.value
    return None


def check_a(src, tree):
    n = count_assign(tree, "_RECEIPT_KEEP")
    ok(n == 1, "(a1) _RECEIPT_KEEP 全文件只赋值一次", "实际 %d 次" % n)
    v = assignment_value(tree, "_RECEIPT_KEEP")
    ok(isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "frozenset",
       "(a2) _RECEIPT_KEEP 是 frozenset(...)", "实际 %s" % (type(v).__name__ if v is not None else "None"))
    v2 = assignment_value(tree, "_RECEIPT_CRITICAL")
    ok(count_assign(tree, "_RECEIPT_CRITICAL") == 1, "(a3) _RECEIPT_CRITICAL 只赋值一次")
    ok(isinstance(v2, ast.BinOp) and isinstance(v2.op, ast.BitOr)
       and isinstance(v2.left, ast.Name) and v2.left.id == "_RECEIPT_KEEP"
       and isinstance(v2.right, ast.Call) and isinstance(v2.right.func, ast.Name)
       and v2.right.func.id == "frozenset",
       "(a4) _RECEIPT_CRITICAL = _RECEIPT_KEEP | frozenset({...}) 派生")
    # 白名单本体不得再出现 set(...) | {...} 这种二次拼装
    ok(src.count("_RECEIPT_KEEP = set(_RECEIPT_KEEP)") == 0,
       "(a5) 不再出现 _RECEIPT_KEEP = set(_RECEIPT_KEEP) | {...} 的二次赋值")


def _strip_comments(text):
    """去掉整行注释再判——(b4) 问的是「代码里还在不在调提权闸」，注释里提到它不算数。

    债 core-static-gate-anchored-on-comment-text：原来写 `seg.replace("# ", "#")`，
    实际只删掉一个空格，注释里的 `gate_before_motor(` 照样被算成「还在单独调」。
    """
    import io as _io
    import tokenize as _tk
    lines = text.split("\n")
    drop = set()
    try:
        for tok in _tk.generate_tokens(_io.StringIO(text).readline):
            if tok.type == _tk.COMMENT:
                drop.add(tok.start[0] - 1)      # 整行注释：这一行判据不算
    except Exception:
        return text
    return "\n".join(l for i, l in enumerate(lines) if i not in drop)


def handle_segment(src):
    """type --handle 聚焦点击段 —— 按 AST 定位（含 guard_common(verb="type") 的最内层 if），

    债 core-static-gate-anchored-on-comment-text：原来用「一句注释原文」与「一句调用的文本」
    两个文本锚划区间，注释改一个字就判红、被别处同名片段截断就漏检。
    """
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    best = None
    for n in ast.walk(tree):
        if not isinstance(n, ast.If):
            continue
        hit = False
        for c in ast.walk(n):
            if not (isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                    and c.func.id == "guard_common"):
                continue
            for kw in (c.keywords or []):
                if kw.arg == "verb" and isinstance(kw.value, ast.Constant) and kw.value.value == "type":
                    hit = True
        if not hit:
            continue
        end = getattr(n, "end_lineno", None) or n.lineno
        span = end - n.lineno
        if best is None or span < best[0]:
            best = (span, n.lineno, end)
    if best is None:
        return None
    return "\n".join(src.split("\n")[best[1] - 1:best[2]])


def check_b(src):
    seg = handle_segment(src)
    ok(seg is not None, "(b0) 找得到 type --handle 聚焦点击段")
    if seg is None:
        return
    ok("_need_t = 4.0" not in seg, "(b1) 段内不再自算 _need_t = 4.0")
    ok('globals()["_GATE_OVERRIDE"] =' not in seg, "(b2) 段内不再直接写 _GATE_OVERRIDE")
    ok("SPINE_IDLE_MIN" not in seg, "(b3) 段内不再自己读 SPINE_IDLE_MIN")
    _code = _strip_comments(seg)
    ok("gate_before_motor(" not in _code, "(b4) 段内不再单独调提权闸（交给 guard_common）")
    # 2026-12-13 fix-handle-gate 之后让位闸已收进 guard_common（这段不再直接调 _yield_gate()），
    # 所以判据改成「两者有其一」——只认 _yield_gate() 会永远红（债 core-static-gate-anchored-on-comment-text）。
    ok(("guard_common(" in _code) or ("_yield_gate()" in _code),
       "(b5) 让位闸走唯一来源（guard_common，或旧写法 _yield_gate()）")
    ok("guard_common(" in seg, "(b6) 前置检查走唯一入口 guard_common()")


def derive(ns):
    """真·派生：用源码里那份 _VERB_TABLE 与派生代码算出的集合。"""
    return set(ns["_VERB_DISPATCH"])


def check_c(src, ns):
    scanned = set(scan_cmds(src))
    derived = derive(ns)
    diff1 = sorted(derived - scanned)
    diff2 = sorted(scanned - derived)
    ok(not diff1 and not diff2, "(c) _VERB_TABLE(dispatch) == ast 扫 _main_impl 的 cmd 集合",
       "表多出 %s；扫描多出 %s" % (diff1, diff2))
    # 派生出来的其它清单也不许再手抄：quick 必须 == 表里 quick=True 的顺序
    quick = [v for v, s in ns["_VERB_TABLE"].items() if s.get("quick")]
    ok(list(ns["_VERBS_QUICK"]) == quick, "(c2) _VERBS_QUICK 与 _VERB_TABLE.quick 逐位一致")


def check_d(src):
    """变异：删掉表里一个动词（see），一致性判据必须红。"""
    tree = ast.parse(src)
    row = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict) and node.keys:
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant)]
            if "click" in keys and "scroll_bottom" in keys:
                row = node
                break
    if row is None:
        ok(False, "(d) 变异判红", "找不到 _VERB_TABLE 字面量")
        return
    victim = None
    for k, v in zip(row.keys, row.values):
        if isinstance(k, ast.Constant) and k.value == "see":
            victim = (k.lineno, getattr(v, "end_lineno", k.lineno))
            break
    if victim is None:
        ok(False, "(d) 变异判红", "表里没有 see")
        return
    lines = src.splitlines(True)
    mut = "".join(lines[:victim[0] - 1] + lines[victim[1]:])
    ok("\"see\"" not in mut.partition("_VERB_TABLE = {")[2].partition("}")[0],
       "(d1) 变异源码里确实删掉了 see 行")
    try:
        ns_mut = load_ns(mut, "spinal_mutated")
        scanned = set(scan_cmds(mut))
        derived = derive(ns_mut)
        red = bool(derived ^ scanned)
        note = "表 %d / 扫描 %d / 差 %s" % (len(derived), len(scanned), sorted(derived ^ scanned)[:5])
    except Exception as e:
        red = True
        note = "变异后加载即报错（也算判红）：%s" % str(e)[:120]
    ok(red, "(d2) 删掉一个动词后一致性判据判红", note)


def main():
    src = read_src()
    tree = ast.parse(src)
    ns = load_ns(src)
    check_a(src, tree)
    check_b(src)
    check_c(src, ns)
    check_d(src)
    n_pass = sum(1 for c in checks if c[0])
    print("")
    print({"pass": n_pass, "total": len(checks), "fails": fails})
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
