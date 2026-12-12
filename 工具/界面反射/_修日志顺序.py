# -*- coding: utf-8 -*-
"""把误追加到末尾的 2026-12-01.8 那条挪回文件头（变更日志是新→旧）。"""
import io
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
P = os.path.join(ROOT, "交接", "脊髓-变更日志.md")

with io.open(P, "r", encoding="utf-8") as f:
    txt = f.read()

# 定位末尾那条（bump 追加的）
pat = re.compile(r"\n*## 2026-12-01\.8（[^）]*）[^\n]*\n\n- [^\n]*\n*\s*$")
m = pat.search(txt)
if not m:
    print("没找到末尾的 .8 条目，未改动")
    raise SystemExit(0)

block = m.group(0).strip("\n")
rest = txt[:m.start()].rstrip("\n")

# 插到第一条 ## 之前
first = rest.find("## ")
if first < 0:
    new = block + "\n\n" + rest
else:
    new = rest[:first] + block + "\n\n" + rest[first:]

with io.open(P, "w", encoding="utf-8", newline="\n") as f:
    f.write(new)

print("已移动 .8 条目到文件头")
print("首行：" + new.split("\n", 1)[0])
