#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把仓库里的占位符换成你的真实路径。

用法：
    python tools/setup_paths.py --home D:/spine --workspace D:/spine-workspace
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT_EXT = {".py", ".js", ".json", ".md", ".yml", ".yaml", ".txt"}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True, help="脊髓代码所在目录")
    ap.add_argument("--workspace", required=True, help="脚本使用的工作目录")
    a = ap.parse_args()
    pairs = [("<SPINE_HOME>", a.home.replace("\\", "/")), ("<WORKSPACE>", a.workspace.replace("\\", "/"))]
    n = 0
    for p in ROOT.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in TEXT_EXT:
            continue
        if p.name in {"setup_paths.py"}:
            continue
        t = p.read_text(encoding="utf-8")
        t2 = t
        for k, v in pairs:
            t2 = t2.replace(k, v)
        if t2 != t:
            p.write_text(t2, encoding="utf-8")
            n += 1
    print(f"rewrote {n} files -> {a.home}")

if __name__ == "__main__":
    main()
