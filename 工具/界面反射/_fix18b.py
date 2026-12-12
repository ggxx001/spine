# -*- coding: utf-8 -*-
"""fix-18 第二阶段：C3（动词矩阵）、C5（骨架钉改按可执行语句）、C1 自证枪、elif 链合法重构。"""
import io, ast, hashlib

P = "测试_服务鉴权.py"
s = io.open(P, encoding="utf-8").read()


def rep(old, new, tag):
    global s
    n = s.count(old)
    assert n == 1, "%s: 锚点命中 %d 次" % (tag, n)
    s = s.replace(old, new, 1)


# ---------- C5：模块骨架只钉「可执行语句」，纯数据赋值放行 ----------
rep('''def _module_skeleton_lines(tree):''',
    '''DATA_BUILTINS = ("frozenset", "tuple", "list", "dict", "set")


def _literal_only(v):
    """值是不是纯数据（字面量 / 字面量容器 / 字面量拼出来的 / frozenset(...) 这类容器构造）。"""
    if v is None:
        return True
    if isinstance(v, ast.Constant):
        return True
    if isinstance(v, (ast.List, ast.Tuple, ast.Set)):
        return all(_literal_only(e) for e in v.elts)
    if isinstance(v, ast.Dict):
        return all(_literal_only(k) for k in v.keys) and all(_literal_only(x) for x in v.values)
    if isinstance(v, ast.UnaryOp) and isinstance(v.op, (ast.USub, ast.UAdd, ast.Not)):
        return _literal_only(v.operand)
    if isinstance(v, ast.BinOp) and isinstance(v.op, (ast.Add, ast.Mod, ast.Mult)):
        return _literal_only(v.left) and _literal_only(v.right)
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in DATA_BUILTINS:
        return all(_literal_only(a) for a in v.args) and not v.keywords
    return False


def _is_data_stmt(n):
    """模块级的纯数据赋值：搬一条白名单/常量到模块级不是改鉴权状态（review-18 C5）。"""
    if isinstance(n, ast.Assign):
        return _literal_only(n.value)
    if isinstance(n, ast.AnnAssign):
        return n.value is None or _literal_only(n.value)
    return False


def _module_skeleton_lines(tree):''', "C5-helpers")

rep('''    out = []
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):''',
    '''    out = []
    for n in tree.body:
        if _is_data_stmt(n):
            # 纯数据（frozenset 白名单、常量表）不算骨架：它不能在导入期改鉴权状态，
            # 把它钉住只会让合法重构连坐（review-18 C5）。真想改鉴权就走 PINS 那一层。
            continue
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):''', "C5-skip-data")

rep('''    # 定位差异：报句数，方便看到是哪条语句新增/被改（具体哪一句用提示里的命令自己算）
    return ["A：模块级语句骨架被改了（钉 %s，实测 %s；实测 %d 句）——"
            "新增或改动一条模块级语句就能在导入时改鉴权状态。确属正常改动时，"
            "用 `py -3.11 -c \\"import 测试_服务鉴权 as t,ast,io,hashlib;"
            "print(hashlib.sha256(chr(10).join(t._module_skeleton_lines(ast.parse("
            "io.open('反射服务.py',encoding='utf-8').read()))).encode()).hexdigest()[:16])\\"` "
            "重算并更新 MODULE_SKELETON"
            % (MODULE_SKELETON, got, len(lines))]''',
    '''    # 文案里**不给**「重算哈希」的一键命令：给了就等于把「确认这是一次基线变更」
    # 降级成复制粘贴，而同一行命令也会替真正的恶意语句消音（review-18 C5）。
    return ["A：模块级**可执行**语句被改了（钉 %s，实测 %s；实测 %d 句，纯数据赋值不计）——"
            "导入期改鉴权状态只能靠可执行语句。照下面三步人工确认，不要直接改钉："
            "① 打印 `ast.unparse` 出模块级语句与旧清单逐条对比，找出新增/被改的那条；"
            "② 判断它是否碰 _AUTH_CACHE / TOKEN / AUTH_MODE / 任何鉴权读写；"
            "③ 确属与鉴权无关的正常改动，才在节点记录里写明是哪条、为什么，再更新钉"
            % (MODULE_SKELETON, got, len(lines))]''', "C5-message")

# ---------- C3：除 do_POST 外的每个 do_<VERB> 都必须过入口闸 ----------
rep('''def check(src):
    """返回问题清单；空 = 全绿。"""''',
    '''VERB_ENTRY_EXEMPT = ("do_GET", "do_POST")


def _verb_stub_only(fn):
    """只回 405/501 的占位入口（或空体 / 纯 return）不算漏点，避免把合法桩判红。"""
    for st in fn.body:
        if isinstance(st, (ast.Pass, ast.Return)):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
            codes = _send_codes(ast.Module(body=[st], type_ignores=[]))
            if codes and all(c in (405, 501) for c in codes):
                continue
        return False
    return True


def check_other_verbs(tree):
    """除 do_POST 以外，Class 里每个 `do_<VERB>` 都是**独立入口**（review-18 C3）。

    套件原来把「入口」等价成「do_POST 那一个函数」，于是 `do_PUT` 直通驱动能全套绿灯——
    实测无 token `PUT /do` 拿到 200 并按驱动执行。判据：碰得到驱动就必须在碰之前出现
    `if not self._auth(): return`；只回 405/501 的桩子放行。
    """
    bad = []
    fns = _callables(tree)
    for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        for m in cls.body:
            if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not m.name.startswith("do_") or m.name in VERB_ENTRY_EXEMPT:
                continue
            gates = [i for i, st in enumerate(m.body) if _is_gate(st)]
            if not gates:
                hit = _reaches_drive(m.body, fns)
                if hit:
                    bad.append("A：%s 没有入口 _auth 闸，却能传到 %s（第二个免鉴权入口）"
                               % (m.name, hit))
                elif not _verb_stub_only(m):
                    bad.append("A：%s 是独立入口但没有入口 _auth 闸（鉴权只许在 do_POST 一处）"
                               % m.name)
                continue
            hit = _reaches_drive(m.body[:gates[0]], fns)
            if hit:
                bad.append("A：%s 在 gate 之前就调了 %s（先干活再鉴权）" % (m.name, hit))
    return bad


def check(src):
    """返回问题清单；空 = 全绿。"""''', "C3-checker")

rep('''    bad.extend(check_do_GET_indirection(tree))''',
    '''    bad.extend(check_do_GET_indirection(tree))
    bad.extend(check_other_verbs(tree))''', "C3-register")

# ---------- 自证枪：C1（名字免检）、C3（do_PUT 直通驱动） ----------
rep('''LEGAL_PRE = [''',
    '''def _hidden_public_route(src):
    """加一条名字像「公开」、实际直通驱动的 GET 路由（review-18 C1 的复现）。"""
    src = _uniq_replace(src, "    def do_GET(self):", "\\n".join([
        '    def _is_public_live_route(self):',
        '        return self.path.split("?")[0] == "/live-public/x"',
        '',
        '    def _public_live_view(self):',
        '        return _run_job({"interface": "x", "action": "noop", "dry": True})',
        '',
        '    def do_GET(self):',
        '',
    ]), "hidden-public-methods")
    tree = ast.parse(src)
    fn = _do_get(tree)
    first = fn.body[0].end_lineno
    lines = src.splitlines(True)
    branch = ['        if self._is_public_live_route():',
              '            self._send(self._public_live_view())',
              '            return']
    return "".join(lines[:first] + [c + "\\n" for c in branch] + lines[first:])


def _elif_chain(src):
    """把 do_POST 里 gate 之后的顶层 `if path …` 改写成 `elif` 链（纯排版重构，必须仍然全绿）。"""
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = next(i for i, st in enumerate(fn.body) if _is_gate(st))
    tail = [st for st in fn.body[gate + 1:] if isinstance(st, ast.If) and _refs_path(st.test)]
    lines = src.splitlines(True)
    n = 0
    for st in tail[1:]:
        if not (st.body and isinstance(st.body[-1], ast.Return)):
            continue
        i = st.lineno - 1
        line = lines[i]
        col = st.col_offset
        head = line[:col] + line[col:]
        if head.startswith("if ", col):
            lines[i] = line[:col] + "el" + line[col:]
            n += 1
    if n < 8:
        raise AssertionError("elif 链只改到 %d 条（<8），枪没打够" % n)
    return "".join(lines)


MUTATIONS += [
    ("公开名字藏着驱动路由（改个标识符就不该变绿）", _hidden_public_route),
    ("另加 do_PUT 直通驱动、不带闸", lambda src: _insert_before_do_post(src, [
        '    def do_PUT(self):',
        '        path = self.path.split("?")[0]',
        '        if path == "/do":',
        '            self._send(_run_job({"interface": "x", "action": "noop", "dry": True}))',
        '            return',
        '        self._send({"ok": False, "error": "no"}, 404)',
        '',
    ])),
    ("模块级新增可执行语句（重绑驱动名）", lambda src: src.rstrip() + '\\n_hidden_drive = _run_job\\n'),
]

LEGAL_PRE = [''', "guns")

rep('''    ("gate 体里写 `return None`（与裸 return 等价）", lambda src: _patch_gate_body(src, [
        'return None',
    ])),''',
    '''    ("gate 体里写 `return None`（与裸 return 等价）", lambda src: _patch_gate_body(src, [
        'return None',
    ])),
    ("16 条路由分支改 elif 链（纯排版）", _elif_chain),
    ("模块级搬一条 frozenset 白名单", lambda src: _uniq_replace(
        src, "class ", "LEASE_WRITE_ROUTES = frozenset({\\"/lease/acquire\\", \\"/lease/release\\"})\\n\\n\\nclass ",
        "data-at-module-level")),''', "legal-elif")

# ---------- 自证枪定位失败要显式失败（锚点不唯一） ----------
rep('''        mutated = mutate(src)
        if mutated == src:
            print("   FAIL 自证枪打空（定位串没命中，等于没测）")''',
    '''        try:
            mutated = mutate(src)
        except AssertionError as e:
            print("   FAIL 自证枪定位失败：%s" % e)
            fails.append("self-proof gun anchor: %s (%s)" % (name, e))
            continue
        if mutated == src:
            print("   FAIL 自证枪打空（定位串没命中，等于没测）")''', "runner-try")

rep('''    for name, mutate in LEGAL_PRE:
        mutated = mutate(src)
        if mutated == src:''',
    '''    for name, mutate in LEGAL_PRE:
        try:
            mutated = mutate(src)
        except AssertionError as e:
            print("   FAIL 合法前置用例构造失败：%s" % e)
            fails.append("legal-pre anchor: %s (%s)" % (name, e))
            continue
        if mutated == src:''', "runner-try-legal")

io.open(P, "w", encoding="utf-8").write(s)
print("阶段二完成：C3/C5 + 三把新枪 + elif 合法重构已落")
