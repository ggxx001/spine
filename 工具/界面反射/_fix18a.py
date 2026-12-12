# -*- coding: utf-8 -*-
"""fix-18：回应 review-18（critical 6 / minor 3）。只改 测试_服务鉴权.py。"""
import io, ast, hashlib, re

P = "测试_服务鉴权.py"
s = io.open(P, encoding="utf-8").read()


def rep(old, new, tag):
    global s
    n = s.count(old)
    assert n == 1, "%s: 锚点命中 %d 次" % (tag, n)
    s = s.replace(old, new, 1)


# ---------- C2：公开路由判定改成精确匹配 ----------
rep('''def _is_public_literal(lit):
    return any(lit.startswith(p) for p in PUBLIC_GET_PREFIXES)''',
    '''def _is_public_literal(lit):
    """公开路由：**精确等于**（允许末尾多一个 /），不许前缀放行。

    review-18 C2：前缀放行等于给「/status/_debug_all」这类命名空间后门发通行证——
    实测那样一条路由能把服务 token 原样吐给无 token 请求。要子路径就逐个列进表并写明出处。
    """
    norm = (lit or "").rstrip("/") or "/"
    return norm in {p.rstrip("/") or "/" for p in PUBLIC_GET_PREFIXES}''', "C2-is_public_literal")

rep('''                out.add(lit)
                out.add(lit + "__e2e_probe__")
                out.add(lit.rstrip("/"))''',
    '''                out.add(lit)
                out.add(lit.rstrip("/"))''', "C2-probe-set")

# ---------- C1：删掉按名字免检 ----------
rep('''def _test_is_public_call(test):
    """`if self._is_public(path):` / `if _open_route(path):` 这类「公开判断抽成函数」不算缺闸。"""
    for c in ast.walk(test):
        if isinstance(c, ast.Call):
            key = _call_key(c).split(".")[-1].lower()
            if "public" in key or "open_route" in key or "noauth" in key:
                return True
    return False


''', '', "C1-del-func")

rep('''        if _test_is_public_call(node.test):
            continue
''', '', "C1-del-use")

# ---------- m1：删掉恒 False 的 _reject_helper_ok ----------
rep('''def _reject_helper_ok(key, alias=None):
    """已停用：按「名字族」放行等于让任意命名函数进拒绝分支（review-5 C3）。
    保留函数只为兼容旧调用点，恒返回 False。"""
    return False


''', '', "m1-del-func")
rep('''        bad = {c for c in _call_keys(stmt)
               if not _allowed_pre_call(c, alias) and not _reject_helper_ok(c, alias)}''',
    '''        bad = {c for c in _call_keys(stmt) if not _allowed_pre_call(c, alias)}''', "m1-use-1")
rep('''            if not _allowed_pre_call(key, alias) and not _reject_helper_ok(key, alias):''',
    '''            if not _allowed_pre_call(key, alias):''', "m1-use-2")

# ---------- m3：探针补「末尾追一段」形状（endswith / 切片型路由也能打到） ----------
rep('''                out["get_hits"].append((pref, _get(port, pref)[0]))
                out["get_hits"].append((pref + "__e2e_probe__", _get(port, pref + "__e2e_probe__")[0]))''',
    '''                out["get_hits"].append((pref, _get(port, pref)[0]))
                out["get_hits"].append((pref + "__e2e_probe__", _get(port, pref + "__e2e_probe__")[0]))
                _tail = pref.rstrip("/") + "/__e2e_probe__"
                if _tail != pref + "__e2e_probe__":
                    out["get_hits"].append((_tail, _get(port, _tail)[0]))''', "m3-shapes")

# ---------- m2：带 token 的 /do 断言语义而非「不等于 401」 ----------
rep('''        out = {"mode": mode, "get_hits": [], "post_do_no": None,
               "metrics_no": None, "metrics_ok": None, "post_do_ok": None,
               "health_auth": "", "write_ok": {}}''',
    '''        out = {"mode": mode, "get_hits": [], "post_do_no": None,
               "metrics_no": None, "metrics_ok": None, "post_do_ok": None,
               "post_do_ok_body": "", "health_auth": "", "write_ok": {}}''', "m2-out-dict")
rep('''            out["post_do_ok"] = _post(port, "/do", token=token)[0]''',
    '''            _c_ok, _b_ok = _post(port, "/do", token=token)
            out["post_do_ok"] = _c_ok
            out["post_do_ok_body"] = _b_ok.decode("utf-8", "replace")[:400]''', "m2-probe-body")
rep('''        if r["post_do_ok"] == 401:
            return _fail("post_do_ok", "带正确 token 的 POST /do 仍被 401（把正常调用挡死了）")''',
    '''        # review-18 m2：只断言「不等于 401」对「gate 之后 /do 坏了」毫无分辨力。
        # 合法读数：200（真做了）或 400/404（gate 之后的路由判定）；400 必须带 ok 字段。
        if r["post_do_ok"] not in (200, 400, 404):
            return _fail("post_do_ok", "带正确 token 的 POST /do 返回 %d（合法只有 200/400/404）"
                         % r["post_do_ok"])
        if r["post_do_ok"] == 400 and '"ok"' not in r.get("post_do_ok_body", ""):
            return _fail("post_do_ok", "带 token 的 POST /do 回 400 却没有 ok 字段（gate 之后的回执坏了）")''',
    "m2-assert")

# ---------- C6：分发点数用 ast.walk（elif 也算），不看顶层 If 条数 ----------
rep('''    tail = body[gi + 1:]
    branches = [(s, i) for i, s in enumerate(tail)
                if isinstance(s, ast.If) and _refs_path(s.test)]
    if len(branches) < 8:''',
    '''    tail = body[gi + 1:]
    # review-18 C6：elif 在 AST 里挂在 orelse 上，只看顶层 If 会把纯排版重构（if→elif 链）判红。
    # 判的点是「有多少处按 path 决定去向」，所以用 walk 收所有 If 节点。
    branches = [(n, i) for i, s in enumerate(tail) if isinstance(s, ast.If)
                for n in ast.walk(s) if isinstance(n, ast.If) and _refs_path(n.test)]
    if len(branches) < 8:''', "C6-walk")

rep('''        n_br = sum(1 for s in fn.body if isinstance(s, ast.If) and _refs_path(s.test))''',
    '''        n_br = sum(1 for s in fn.body for n in ast.walk(s)
                   if isinstance(n, ast.If) and _refs_path(n.test))''', "C6-main-print")

# ---------- C4：变异按 AST 定位 do_POST 的 try 体 ----------
rep('''def _insert_before_gate(src, code_lines):''',
    '''def _insert_in_do_post_try(src, code_lines):
    """把代码插进 do_POST 顶层 try 体的第一条语句之后——按 AST 定位，不靠字面锚点。

    review-18 C4：`path = …` + `try:` 这种字面锚点不是 do_POST 独有的，新加一个同开头的
    方法就能把 replace(...,1) 抢走，枪于是打空还报「守卫是空的」。
    """
    tree = ast.parse(src)
    fn = _do_post(tree)
    tries = [s for s in fn.body if isinstance(s, ast.Try)]
    if len(tries) != 1:
        raise AssertionError("do_POST 顶层 try 不唯一（%d 个），枪无法定位" % len(tries))
    if not tries[0].body:
        raise AssertionError("do_POST 的 try 体是空的")
    at = tries[0].body[0].end_lineno
    lines = src.splitlines(True)
    return "".join(lines[:at] + [c + "\\n" for c in code_lines] + lines[at:])


def _uniq_replace(src, anchor, new, tag):
    """只在锚点唯一时替换；不唯一就抛错，让「枪打空」变成显式失败而不是假绿。"""
    n = src.count(anchor)
    if n != 1:
        raise AssertionError("%s：锚点命中 %d 次（不唯一，枪会打偏）" % (tag, n))
    return src.replace(anchor, new, 1)


def _insert_before_do_post(src, code_lines):
    return _uniq_replace(src, "    def do_POST(self):",
                         "".join(c + "\\n" for c in code_lines) + "    def do_POST(self):",
                         "before-do_POST")


def _insert_before_gate(src, code_lines):''', "C4-helpers")

rep('''    ("try 体里喂 headers（不在 do_POST 顶层）", lambda src: src.replace(
        '        path = self.path.split("?")[0]\\n        try:\\n',
        '        path = self.path.split("?")[0]\\n        try:\\n'
        '            self.headers = {"Authorization": "Bearer " + TOKEN}\\n', 1)),''',
    '''    ("try 体里喂 headers（不在 do_POST 顶层）", lambda src: _insert_in_do_post_try(src, [
        '            self.headers = {"Authorization": "Bearer " + TOKEN}',
    ])),''', "C4-gun")

io.open(P, "w", encoding="utf-8").write(s)
print("阶段一完成：C1/C2/C4/C6 + m1/m2/m3 已落")
