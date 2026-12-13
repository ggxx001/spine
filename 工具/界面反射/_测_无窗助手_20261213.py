# -*- coding: utf-8 -*-
"""自证 B：测试侧子进程助手真的把 CREATE_NO_WINDOW / utf-8 传下去了
（core-subprocess-missing-create-no-window，2026-12-13 fix-nowin）。

不改被测文件：只在内存里把 `子进程_无窗.subprocess` 换成桩，跑一次 跑()/run()，看桩收到的 kwargs。
断言：
  · creationflags & 0x08000000 == 0x08000000（CREATE_NO_WINDOW 真的传了）
  · encoding == 'utf-8'、errors == 'replace'、text is True（中文不会变 ????）
  · timeout 存在（默认 600；调用方给的 90 原样传下去）、env/cwd 原样传下去
  · 桩不参与时真起一个子进程：打中文 → stdout 是 str 且字面对得上；timeout 到了抛 TimeoutExpired
外加一条静态账：四个入口文件里 `subprocess.run` 命中数必须是 0（注释行不算）。

用法：python 工具\界面反射\_测_无窗助手_20261213.py
退出码：0 = 全过；1 = 有断言不符。本文件不起 GUI、不动键鼠、不起窗口。
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 子进程_无窗 as 子进程  # noqa: E402

NO_WIN = 0x08000000
FAILS = []


def check(name, cond, got):
    if cond:
        print("[PASS] " + name)
    else:
        print("[FAIL] %s ｜ 实际=%r" % (name, got))
        FAILS.append(name)


class _桩子进程(object):
    """顶掉模块里的 subprocess：记录 kwargs，不真起进程。"""

    PIPE = subprocess.PIPE
    STDOUT = subprocess.STDOUT
    TimeoutExpired = subprocess.TimeoutExpired
    DEVNULL = subprocess.DEVNULL

    def __init__(self):
        self.calls = []

    def run(self, argv, **kw):
        self.calls.append((list(argv), kw))

        class _R(object):
            returncode = 0
            stdout = ""
            stderr = ""
        return _R()


def 桩跑(callable_, *a, **kw):
    stub = _桩子进程()
    _orig = 子进程.subprocess
    子进程.subprocess = stub
    try:
        callable_(*a, **kw)
    finally:
        子进程.subprocess = _orig
    return stub.calls[0][1] if stub.calls else {}


def main():
    # ---- 1) 默认调用：跑() ----
    kw = 桩跑(子进程.跑, [sys.executable, "-c", "pass"], cwd=HERE)
    check("creationflags 带 CREATE_NO_WINDOW(0x08000000)，实际=0x%08X"
          % int(kw.get("creationflags") or 0),
          int(kw.get("creationflags") or 0) & NO_WIN == NO_WIN, kw.get("creationflags"))
    check("encoding='utf-8'", kw.get("encoding") == "utf-8", kw.get("encoding"))
    check("errors='replace'", kw.get("errors") == "replace", kw.get("errors"))
    check("text=True（拿 str 不拿 bytes）", kw.get("text") is True, kw.get("text"))
    check("默认 timeout 存在（600s）", kw.get("timeout") == 子进程.DEFAULT_TIMEOUT,
          kw.get("timeout"))
    check("stdout/stderr 各自接管道", kw.get("stdout") is subprocess.PIPE
          and kw.get("stderr") is subprocess.PIPE, (kw.get("stdout"), kw.get("stderr")))

    # ---- 2) 英文别名 run() 与显式 timeout/env/cwd ----
    kw2 = 桩跑(子进程.run, [sys.executable, "-c", "pass"],
              timeout=90, cwd=HERE, env={"A": "1"})
    check("run() 别名传得下 creationflags",
          int(kw2.get("creationflags") or 0) & NO_WIN == NO_WIN, kw2.get("creationflags"))
    check("run() 别名 encoding='utf-8'", kw2.get("encoding") == "utf-8", kw2.get("encoding"))
    check("显式 timeout=90 原样传下去", kw2.get("timeout") == 90, kw2.get("timeout"))
    check("env 原样传下去", kw2.get("env") == {"A": "1"}, kw2.get("env"))
    check("cwd 原样传下去", kw2.get("cwd") == HERE, kw2.get("cwd"))

    # ---- 3) 合并错误：stderr 进 stdout ----
    kw3 = 桩跑(子进程.跑, [sys.executable, "-c", "pass"], 合并错误=True)
    check("合并错误=True 时 stderr=STDOUT", kw3.get("stderr") is subprocess.STDOUT,
          kw3.get("stderr"))

    # ---- 4) 真起一次子进程：中文能解回来、超时会抛 ----
    p = 子进程.跑([sys.executable, "-c", "import sys;sys.stdout.write('中文ok')"], timeout=60)
    check("真跑：rc=0", p.returncode == 0, p.returncode)
    check("真跑：stdout 是 str 且中文对得上", isinstance(p.stdout, str)
          and p.stdout.strip() == "中文ok", p.stdout)
    try:
        子进程.跑([sys.executable, "-c", "import time;time.sleep(3)"], timeout=0.5)
        check("超时会抛 TimeoutExpired", False, "没抛")
    except subprocess.TimeoutExpired:
        check("超时会抛 TimeoutExpired", True, "TimeoutExpired")

    # ---- 5) 静态账：四个入口里不许再有裸 subprocess.run ----
    targets = ["回归.py", "契约测试.py", "测试_plan批量.py", "测试_plan两档.py"]
    for fn in targets:
        path = os.path.join(HERE, fn)
        hits = []
        with open(path, encoding="utf-8") as fh:
            for i, line in enumerate(fh, 1):
                if "subprocess.run" in line and not line.lstrip().startswith("#"):
                    hits.append(i)
        check("%s 里裸 subprocess.run 命中数=0" % fn, not hits, hits)

    print("失败 %d 条" % len(FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
