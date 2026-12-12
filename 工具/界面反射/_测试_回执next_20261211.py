# -*- coding: utf-8 -*-
"""_测试_回执next_20261211.py —— 让 回归.py 收得到 测试_回执next.py（节点 208059c3）

回归只 glob `_测试_*2026*.py`；契约测试本体按 spec 命名为 `测试_回执next.py`，
这里只做一层透明转发：跑本体、原样透传 stdout/stderr、用本体退出码收场。
本体末行是 {"pass":N,"total":M,"fails":[...]}，回归按这个形状判绿。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "测试_回执next.py")

if __name__ == "__main__":
    r = subprocess.run([sys.executable, TARGET], cwd=HERE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    sys.stdout.write(r.stdout or "")
    sys.stderr.write(r.stderr or "")
    sys.exit(r.returncode)
