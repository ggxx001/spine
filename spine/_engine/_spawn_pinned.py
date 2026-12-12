# 生成物，勿手改；源=工具/界面反射/_spawn_pinned.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""以「先挂起、绑 P 核、再恢复」的方式拉起视觉 worker —— 核心进程专用。

为什么不能直接在 worker 里绑核（2026-12-05 实测）：
- worker 由核心拉起后，即使进程内 import torch 之前调 SetProcessAffinityMask(0xFFF)，
  纯 Python 基准仍是 394–419ms；而**创建时**就带 0xFFF 的同一份代码只要 174–204ms（2.3×）。
  也就是说降速标记是在 CreateProcess 那一刻贴上的，之后改亲和性只救回一半。
- 做法：CREATE_SUSPENDED 建进程 → 立刻按 P 核掩码绑亲和性 → ResumeThread 才让它跑第一行 Python。
  这样 P 核亲和性在解释器启动前就生效，torch/onnxruntime 的线程池也按 P 核数量开。

拿不到 P 核信息（非混合架构）时退化成普通 CreateProcess，行为不变。
"""
import ctypes
import ctypes.wintypes as wt
import os

_HERE_OK = False
try:
    from _cpu_affinity import _p_core_mask
    _HERE_OK = True
except Exception:
    _p_core_mask = None

CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
DETACHED_PROCESS = 0x00000008
STARTF_USESHOWWINDOW = 0x00000001
SW_HIDE = 0

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR),
                ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
                ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
                ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD),
                ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
                ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", wt.HANDLE),
                ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
                ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD)]


def _quote(p):
    return '"%s"' % p if (" " in p or "\t" in p) else p


def spawn_pinned(cmd, cwd=None, env=None):
    """拉起子进程并在它跑起来之前绑到 P 核。返回 (pid, 实际用的掩码 0=没绑)。

    cmd: list[str]；env: dict（None = 继承本进程环境）。
    """
    mask = _p_core_mask() if _HERE_OK else 0
    flags = CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    if env is not None:
        flags |= CREATE_UNICODE_ENVIRONMENT   # 环境块是 Unicode；漏这个 flag 会直接 err87
    if os.environ.get("SPINE_SPAWN_BREAKAWAY", "1") != "0":
        flags |= 0x01000000                   # CREATE_BREAKAWAY_FROM_JOB：核心若在 job 里，worker 要跳出去
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.dwFlags = STARTF_USESHOWWINDOW
    si.wShowWindow = SW_HIDE
    pi = PROCESS_INFORMATION()
    cmdline = ctypes.create_unicode_buffer(" ".join(_quote(c) for c in cmd))
    envblock = None
    if env is not None:
        items = []
        for k, v in env.items():
            items.append("%s=%s" % (k, v))
        envblock = ctypes.create_unicode_buffer("\0".join(items) + "\0\0")
    _k32.CreateProcessW.restype = wt.BOOL
    ok = _k32.CreateProcessW(None, cmdline,
                             None, None, False,
                             flags,
                             ctypes.cast(envblock, ctypes.c_void_p) if envblock is not None else None,
                             cwd, ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        raise OSError(ctypes.get_last_error(), "CreateProcessW 失败（cmd=%r）" % (cmd,))
    try:
        if mask:
            _k32.SetProcessAffinityMask.argtypes = [wt.HANDLE, ctypes.c_size_t]
            if not _k32.SetProcessAffinityMask(pi.hProcess, mask):
                mask = 0
        _k32.ResumeThread(pi.hThread)
    finally:
        _k32.CloseHandle(pi.hThread)
    return PinnedProc(int(pi.dwProcessId), pi.hProcess), int(mask)


class PinnedProc(object):
    """CreateProcess 拿到的进程句柄的最小包装：核心只用 poll()/pid/kill()/returncode。"""

    def __init__(self, pid, handle):
        self.pid = pid
        self._h = handle
        self.returncode = None

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        wait = _k32.WaitForSingleObject(self._h, 0)
        if wait == 0x00000102:          # WAIT_TIMEOUT：还活着
            return None
        code = wt.DWORD(0)
        _k32.GetExitCodeProcess(self._h, ctypes.byref(code))
        self.returncode = int(code.value)
        return self.returncode

    def kill(self):
        _k32.TerminateProcess(self._h, 1)
        return True

    def close(self):
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None

def _main(argv):
    """被 WMI 调用时的入口：python _spawn_pinned.py --pidfile F [--cwd D] [--env K=V]... [--unset K]... -- exe args...

    2026-12-05（第三轮）：核心侧改用 `起程序.py`（WMI Create）拉起本脚本，本脚本再以「挂起→绑 P 核→Resume」
    建真正的 worker。这样 worker 的父进程不再是核心，既不在核心的 job 里，也不吃核心那条链的调度降速。
    拉起结果（pid/mask）写进 pidfile 供核心读取；本脚本写完就退，不留驻。
    """
    import json
    import sys
    pidfile = None
    cwd = None
    env = dict(os.environ)
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--pidfile":
            pidfile = argv[i + 1]; i += 2
        elif a == "--cwd":
            cwd = argv[i + 1]; i += 2
        elif a == "--env":
            k, _, v = argv[i + 1].partition("="); env[k] = v; i += 2
        elif a == "--unset":
            env.pop(argv[i + 1], None); i += 2
        elif a == "--":
            i += 1; break
        else:
            break
    cmd = argv[i:]
    if not cmd:
        sys.stderr.write("no command\n")
        return 2
    proc, mask = spawn_pinned(cmd, cwd=cwd, env=env)
    if pidfile:
        tmp = pidfile + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": int(proc.pid), "mask": int(mask), "at": __import__("time").time()}))
        os.replace(tmp, pidfile)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_main(sys.argv[1:]))