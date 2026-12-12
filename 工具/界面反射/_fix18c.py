# -*- coding: utf-8 -*-
"""fix-18 第三阶段：C2 白名单按「发明出来的探针后缀」放行、显式路由一律要判；合法枪锚点唯一化。"""
import io

P = "测试_服务鉴权.py"
s = io.open(P, encoding="utf-8").read()


def rep(old, new, tag):
    global s
    n = s.count(old)
    assert n == 1, "%s: 锚点命中 %d 次" % (tag, n)
    s = s.replace(old, new, 1)


rep('''    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        for lit in _test_path_literals(node.test):
            if _is_public_literal(lit):
                out.add(lit)
                out.add(lit.rstrip("/"))
    return out''',
    '''    # 源码里所有「文件里真写着的路由字面量」：这些是**真路由**，探针打上去就必须按性质判，
    # 不许因为「它挂在公开前缀下面」被豁免（review-18 C2：/status/_debug_all 就是这么吐 token 的）。
    explicit = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \\
                and node.value.startswith("/") and len(node.value) > 1:
            explicit.add(node.value)
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        for lit in _test_path_literals(node.test):
            if not _is_public_literal(lit):
                continue
            out.add(lit)
            out.add(lit.rstrip("/"))
            # 公开前缀型路由（startswith）本来就要服务子路径，所以**我们自己发明出来的**
            # 探针尾巴（含 __e2e_probe__ 的）按公开处理；但只要这个路径是源码里显式写的
            # 路由，就不是「发明出来的」，必须去判（见上面 explicit）。
            for probe in (lit + "__e2e_probe__", lit.rstrip("/") + "/__e2e_probe__"):
                if probe not in explicit:
                    out.add(probe)
    return out''', "C2-whitelist")

rep('''    ("模块级搬一条 frozenset 白名单", lambda src: _uniq_replace(
        src, "class ", "LEASE_WRITE_ROUTES = frozenset({\\"/lease/acquire\\", \\"/lease/release\\"})\\n\\n\\nclass ",
        "data-at-module-level")),''',
    '''    ("模块级搬一条 frozenset 白名单", lambda src: _uniq_replace(
        src, "class H(BaseHTTPRequestHandler):",
        "LEASE_WRITE_ROUTES = frozenset({\\"/lease/acquire\\", \\"/lease/release\\"})\\n\\n\\n"
        "class H(BaseHTTPRequestHandler):", "data-at-module-level")),''', "legal-anchor")

io.open(P, "w", encoding="utf-8").write(s)
print("阶段三完成")
