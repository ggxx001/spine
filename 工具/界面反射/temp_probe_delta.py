# -*- coding: utf-8 -*-
# 用途：列出「文件名含测试的 .py」相对老 glob 口径的新增文件，并打印每个文件前 6 行注释，供判定跳过理由
import glob, os
HERE = os.getcwd()
old = {os.path.basename(p) for p in glob.glob(os.path.join(HERE, "_测试_*2026*.py"))}
new = sorted(f for f in os.listdir(HERE) if f.endswith(".py") and "测试" in f and os.path.isfile(f))
print("old_glob_n=%d new_n=%d" % (len(old), len(new)))
delta = [f for f in new if f not in old]
print("delta_n=%d" % len(delta))
for f in delta:
    print("\n=== " + f)
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            head = [next(fh).rstrip() for _ in range(6)]
        print("\n".join(head))
    except Exception as e:
        print("HEAD_ERR", e)
