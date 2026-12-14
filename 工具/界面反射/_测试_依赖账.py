"""脊髓统 的兄弟模块依赖账（护栏，2026-12-14 core-monolith-scope-creep 第二十八层）。

为什么要有这条：`脊髓统.py` 从 14774 行搬到 13828，但**依赖关系一点没少**——
它仍然引用 34 个兄弟模块、74 次。行数下降只说明代码挪了位置，
不说明「一个模块一件事」。这条测试把「现在是多少」钉住，
再往里加兄弟依赖就会红，逼人先想清楚该不该加。

跑法：python _测试_依赖账.py
"""
from __future__ import print_function

import ast
import collections
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "脊髓统.py")

# 2026-12-14 的实测快照。**改小是好事，改大要先说明理由**。
EXPECT_SIBLINGS = 34
EXPECT_REFS = 74
EXPECT_MAX_LINES = 14000


def scan(path=None):
    path = path or TARGET
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    cnt = collections.Counter()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                cnt[a.name] += 1
        elif isinstance(n, ast.ImportFrom):
            cnt[n.module or ""] += 1
    sib = {k: v for k, v in cnt.items()
           if k and os.path.exists(os.path.join(HERE, k + ".py"))}
    return sib, len(src.split("\n"))


def main():
    fails = []
    sib, nlines = scan()

    if len(sib) != EXPECT_SIBLINGS:
        fails.append("兄弟模块数 %d（快照 %d）" % (len(sib), EXPECT_SIBLINGS))
    refs = sum(sib.values())
    if refs != EXPECT_REFS:
        fails.append("引用次数 %d（快照 %d）" % (refs, EXPECT_REFS))
    if nlines > EXPECT_MAX_LINES:
        fails.append("脊髓统.py %d 行（上限 %d）" % (nlines, EXPECT_MAX_LINES))

    # 引用次数最多的五个：这几个是「枢纽里最枢的」，想降依赖先看它们
    top = sorted(sib.items(), key=lambda kv: -kv[1])[:5]
    print("兄弟模块 %d 个 / 引用 %d 次 / 文件 %d 行" % (len(sib), refs, nlines))
    print("前五：" + "、".join("%s(%d)" % (k, v) for k, v in top))
    if fails:
        print("[FAIL] " + "；".join(fails))
        return 1
    print("[PASS] 依赖账与快照一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
