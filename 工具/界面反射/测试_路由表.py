"""路由表对账：`反射服务.ROUTES` 必须与 do_GET/do_POST 里的路径字面量一致。

债 act-http-handler-monolith：do_GET(L3592)/do_POST(L3844) 是 if/elif 长链，新增路由要在一屏之外
插 if，静态看不出哪些路由过了哪几道闸。2026-12-14 立了 `ROUTES` 清单表（只登记不接管分派），
这个文件负责「表不许漂」：

1. 源码里每个 `path.startswith("/x")` / `path == "/x"` 的字面量，必须在 ROUTES 里有一条前缀（或更长前缀覆盖）；
2. ROUTES 里每条前缀，必须在源码里真的出现（不许留死条目）。

只扫 `do_GET` / `do_POST` 两个方法体（别的函数里的路径拼接不算路由）。
"""
import ast
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 反射服务 as R

SRC = os.path.join(HERE, "反射服务.py")


def _literals_from_methods(tree):
    """{(method, 字面量)}：只从 do_GET / do_POST 里取路径字面量。

    两种写法都要认：`path.startswith("/x")`（ast.Call，常见）与 `path == "/x"`（ast.Compare）。
    2026-12-14 首版只扫 Compare，结果 startswith 那 17 条一个没认到（12/29），对账全红。
    """
    got = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name not in ("do_GET", "do_POST"):
            continue
        method = "GET" if node.name == "do_GET" else "POST"
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) \
                    and sub.func.attr == "startswith" and sub.args:
                a0 = sub.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str) \
                        and a0.value.startswith("/"):
                    got.add((method, a0.value))
            if isinstance(sub, ast.Compare):
                for side in [sub.left] + list(sub.comparators):
                    if isinstance(side, ast.Constant) and isinstance(side.value, str) \
                            and side.value.startswith("/"):
                        got.add((method, side.value))
    return got


def main():
    tree = ast.parse(io.open(SRC, encoding="utf-8").read())
    lits = _literals_from_methods(tree)
    table = {(m, p) for m, p, _g in R.ROUTES}

    def covered(method, lit):
        for m, prefix, _g in R.ROUTES:
            if m != method:
                continue
            if lit == prefix or lit.startswith(prefix) or prefix.startswith(lit):
                return True
        return False

    missing = sorted((m, v) for (m, v) in lits if not covered(m, v))
    dead = sorted((m, p) for (m, p) in table if not any(
        m2 == m and (v == p or v.startswith(p) or p.startswith(v)) for (m2, v) in lits))

    bad = 0
    if missing:
        bad += len(missing)
        print("FAIL 源码里有、ROUTES 里没有：")
        for m, v in missing:
            print("       %-4s %s" % (m, v))
    if dead:
        bad += len(dead)
        print("FAIL ROUTES 里有、源码里没有（死条目）：")
        for m, v in dead:
            print("       %-4s %s" % (m, v))

    print("ROUTES %d 条 / 源码字面量 %d 条 / 对账 %s"
          % (len(table), len(lits), "PASS" if not bad else "FAIL %d 项" % bad))

    # route_of 的匹配行为也要能红
    checks = [
        ("GET", "/healthz", "none"),
        ("GET", "/health", "auth|none"),
        ("POST", "/job/abc/signal", "auth|gate"),
        ("POST", "/job", "auth|gate"),
        ("GET", "/panel/x/y", "auth"),
    ]
    for m, pth, want in checks:
        got = R.route_of(m, pth)
        ok = got == (want,) or (got[0] is not None and got[1] == want)
        if not ok:
            bad += 1
            print("FAIL route_of(%r, %r) = %r，期望闸门 %r" % (m, pth, got, want))
    print("route_of 五支 %s" % ("PASS" if bad == 0 else "有红"))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
