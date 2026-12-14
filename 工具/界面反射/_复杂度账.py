"""脊髓复杂度账（2026-12-14，core-monolith-scope-creep 第三十七层）。

为什么换指标：我一直按「行数」给函数排队（`_main_impl` 2617 行排第一），
但行数骗人——`_cmd_click` 只有 285 行，分支密度却是全场最高。
radon 给的是 McCabe 复杂度（线性独立路径数），比行数更贴近「这个函数有多难改」。

**密度 = 复杂度 / 行数**。密度高 = 行数少但岔路多，这种才最容易改错。

跑法：python _复杂度账.py [文件名] [--top N] [--json]
依赖：radon（pip install radon）
"""
from __future__ import print_function

import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = "脊髓统.py"

# radon 的等级：A≤5 B≤10 C≤20 D≤25 E≤30 F>30
GRADE_OF = [(5, "A"), (10, "B"), (20, "C"), (25, "D"), (30, "E")]


def grade(cc):
    for lim, g in GRADE_OF:
        if cc <= lim:
            return g
    return "F"


def collect(path):
    from radon.complexity import cc_visit
    from radon.visitors import Function
    src = io.open(path, encoding="utf-8").read()
    lines = src.split("\n")
    blocks = cc_visit(src)

    rows = []
    for b in blocks:
        if not isinstance(b, Function):
            continue
        n = (b.endline - b.lineno + 1) or 1
        rows.append({
            "name": b.name,
            "line": b.lineno,
            "end": b.endline,
            "lines": n,
            "cc": b.complexity,
            "grade": grade(b.complexity),
            "density": round(b.complexity / float(n), 3),
        })
    return rows, len(lines)


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    path = args[0] if args else DEFAULT
    top = 20
    for a in argv[1:]:
        if a.startswith("--top="):
            top = int(a.split("=", 1)[1])
    as_json = "--json" in argv

    if not os.path.isabs(path):
        path = os.path.join(HERE, path)
    rows, total_lines = collect(path)

    if as_json:
        print(json.dumps({"file": os.path.basename(path), "lines": total_lines,
                          "rows": rows}, ensure_ascii=False))
        return 0

    print("%s  %d 行  %d 个函数" % (os.path.basename(path), total_lines, len(rows)))
    print()

    worst = sorted(rows, key=lambda r: -r["cc"])[:top]
    print("== 按复杂度（McCabe）前 %d ==" % len(worst))
    print("%-4s %-22s %6s %7s %6s %8s" % ("等级", "函数", "行", "复杂度", "密度", "行区间"))
    for r in worst:
        print("%-4s %-22s %6d %7d %6.2f %8s" % (
            r["grade"], r["name"][:22], r["lines"], r["cc"], r["density"],
            "%d-%d" % (r["line"], r["end"])))

    print()
    dense = sorted([r for r in rows if r["lines"] >= 40], key=lambda r: -r["density"])[:top]
    print("== 按密度（复杂度/行数，只看 ≥40 行的）前 %d ==" % len(dense))
    print("%-4s %-22s %6s %7s %6s %8s" % ("等级", "函数", "行", "复杂度", "密度", "行区间"))
    for r in dense:
        print("%-4s %-22s %6d %7d %6.2f %8s" % (
            r["grade"], r["name"][:22], r["lines"], r["cc"], r["density"],
            "%d-%d" % (r["line"], r["end"])))

    f_grade = [r for r in rows if r["cc"] > 30]
    print()
    print("F 级（复杂度 >30）%d 个，合计 %d 行" % (
        len(f_grade), sum(r["lines"] for r in f_grade)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
