# -*- coding: utf-8 -*-
"""测试侧统一子进程助手：起进程一律不带控制台窗口（CREATE_NO_WINDOW = 0x08000000）。

用途：回归.py / 契约测试.py / 测试_plan批量.py / 测试_plan两档.py 起子进程只走这里，
      保证从无控制台的宿主（DSH）跑测试时，她屏幕上不会闪黑框。
机制：CREATE_NO_WINDOW 给子进程分配的是「有控制台、但没有窗口」——子进程自己再 spawn
      的孙进程会继承这个隐藏控制台，所以只要四个入口都从这里起，整棵进程树都不弹窗。
"""
import os
import subprocess

CREATE_NO_WINDOW = 0x08000000
DEFAULT_TIMEOUT = 600


def 窗口标志():
    """Windows 上返回 CREATE_NO_WINDOW；其它平台返回 0（该常量只影响 Windows）。"""
    return CREATE_NO_WINDOW if os.name == "nt" else 0


def 跑(argv, cwd=None, env=None, timeout=DEFAULT_TIMEOUT, 合并错误=False, 输入=None):
    """跑一个子进程，返回 CompletedProcess（text 模式、utf-8 解码、默认 600s 超时）。

    argv      命令列表（第一个元素是解释器或可执行文件）
    cwd       工作目录
    env       环境变量字典；None = 继承当前进程
    合并错误  True 时 stderr 并入 stdout（等价 stderr=STDOUT）
    输入      传给 stdin 的文本
    超时抛 subprocess.TimeoutExpired，由调用方决定怎么记（不在这里吞掉）。
    """
    kw = dict(cwd=cwd, env=env, timeout=timeout,
              stdout=subprocess.PIPE,
              stderr=(subprocess.STDOUT if 合并错误 else subprocess.PIPE),
              text=True, encoding="utf-8", errors="replace",
              creationflags=窗口标志())
    if 输入 is not None:
        kw["input"] = 输入
    return subprocess.run(list(argv), **kw)


# 英文别名：债条目 core-subprocess-missing-create-no-window 里写的是 run(cmd, *, timeout=…,
#   env=…, cwd=…)，两种叫法指向同一个实现，别再新造第二份助手（两份就会各自漂）。
run = 跑


if __name__ == "__main__":
    # 自检：起一个子进程，把实际传下去的 creationflags 印出来，供「不闪窗」断言核对。
    print("窗口标志=0x%08X" % 窗口标志())
