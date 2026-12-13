# -*- coding: utf-8 -*-
"""普查：源码里所有 EnumWindows(...) 调用点，连同所在函数与过滤条件。

只读源码，不枚举真窗口。产出 JSON + 人读表，供 fix-winenum 报告引用。
跑法：python _普查_窗口枚举_20261213.py [--json out.json]
"""
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

CALL = re.compile(r"\bEnumWindows\s*\(")
DEF = re.compile(r"^(\s*)(?:def|class)\s+([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)")

# 判据指纹：命中即记一列（顺序即报告列序）
FLAGS = [
    ("visible", r"IsWindowVisible"),
    ("title_len", r"GetWindowTextLengthW"),
    ("title_w", r"GetWindowTextW"),
    ("title_strip", r"\.strip\(\)"),
    ("rect", r"GetWindowRect|GetClientRect"),
    ("size", r"[wh]\s*[<>=!]+\s*0|>\s*200|min_size|w\s*\*\s*h"),
    ("own_pid", r"_SELF_PID|GetCurrentProcessId|os\.getpid"),
    ("toolwindow", r"WS_EX_TOOLWINDOW|GWL_EXSTYLE|GetWindowLong"),
    ("cloaked", r"DWMWA_CLOAKED|DwmGetWindowAttribute"),
    ("noactivate", r"WS_EX_NOACTIVATE"),
    ("owner", r"GW_OWNER|GetWindow\(.*,\s*4\)"),
    ("class_filter", r"GetClassNameW"),
    ("title_filter", r"\.lower\(\)\s*(?:not\s+)?in\b|in\s+b\.value\.lower|in\s+title"),
    ("iconic", r"IsIconic"),
    ("fg", r"GetForegroundWindow"),
    ("dpi", r"ensure_aware|SetProcessDpiAwareness|SetProcessDPIAware"),
    ("swallow", r"except\s+Exception"),
]


def enclosing(lines, idx):
    """从 idx 往上找最近的 def/class，返回 (name, start_line)。"""
    base_indent = len(lines[idx]) - len(lines[idx].lstrip())
    for i in range(idx, -1, -1):
        m = DEF.match(lines[i])
        if not m:
            continue
        ind = len(m.group(1))
        if ind < base_indent or i == idx:
            return m.group(2), i + 1
    return "<module>", 1


def scan(path):
    try:
        src = io.open(path, "r", encoding="utf-8", errors="replace").read()
    except Exception:
        return []
    lines = src.splitlines()
    hits = []
    for i, line in enumerate(lines):
        if not CALL.search(line):
            continue
        if line.lstrip().startswith("#"):
            continue
        name, start = enclosing(lines, i)
        # 函数体：从 def 行到下一个同级/更外层的 def
        end = len(lines)
        base_indent = len(lines[start - 1]) - len(lines[start - 1].lstrip())
        for j in range(start, len(lines)):
            m = DEF.match(lines[j])
            if m and len(m.group(1)) <= base_indent:
                end = j
                break
        body = "\n".join(lines[start - 1:end])
        flags = [k for k, pat in FLAGS if re.search(pat, body)]
        hits.append({"file": os.path.basename(path), "line": i + 1,
                     "func": name, "def_line": start,
                     "body_lines": end - start + 1, "flags": flags})
    return hits


def main():
    rows = []
    for fn in sorted(os.listdir(HERE)):
        if not fn.endswith(".py"):
            continue
        if ".bak" in fn:
            continue
        rows.extend(scan(os.path.join(HERE, fn)))

    # 同一函数只留一条（回调可能多处调用 EnumWindows）
    seen = {}
    for r in rows:
        key = (r["file"], r["def_line"])
        seen.setdefault(key, r)
    rows = sorted(seen.values(), key=lambda r: (r["file"], r["def_line"]))

    prod = [r for r in rows if not r["file"].startswith(("_", "测试_", "test_"))]
    print("EnumWindows 调用点：共 %d 个（生产 %d / 脚本与测试 %d）" % (len(rows), len(prod), len(rows) - len(prod)))
    print()
    hdr = ["file:line", "func", "lines", "judge"]
    print("%-28s %-30s %6s  %s" % tuple(hdr))
    print("-" * 130)
    for r in rows:
        print("%-28s %-30s %6d  %s" % ("%s:%d" % (r["file"], r["line"]), r["func"],
                                       r["body_lines"], ",".join(r["flags"])))

    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else os.path.join(HERE, "_普查_窗口枚举_20261213.json")
    with io.open(out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print("\nJSON -> %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
