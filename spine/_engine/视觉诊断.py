# 生成物，勿手改；源=工具/界面反射/视觉诊断.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""视觉进程（常驻 worker）的一次性诊断代码——**不属于生产路由**。

2026-12-14（债 sense-worker-bench-inline）：这四个函数原来直接长在 视觉进程.py 里，与
/health /metrics /vision 三条真实路由同级挂在常驻 worker 上（约 200 行）。它们是
「这台机器为什么慢」的排查工具（PowerThrottling / EcoQoS、JobObject CPU 速率上限、
当前线程落在哪个逻辑 CPU、纯 Python 基准），只在 `/bench` 被手动打时才用得上。

搬出来之后：
  · 常驻进程只 `from 视觉诊断 import ...`，函数体不再参与 worker 的读代码/看栈；
  · `/bench` 路由仍由 视觉进程.py 提供（它对 token、对 idle-exit 有上下文），只调这里算；
  · 想单独跑基准：`python 视觉诊断.py 3000000`（不需要起 worker）。
"""

import ctypes
import os
import time
from ctypes import wintypes as wt


def _throttle_state(unthrottle=False):
    """读（可选：清掉）本进程与当前线程的 PowerThrottling（EcoQoS）状态，纯诊断用。

    两个坑（2026-12-05 都踩过）：结构必须是 12 字节 {Version, ControlMask, StateMask}，
    8 字节直接 err24；PROCESS_INFORMATION_CLASS 里 ProcessPowerThrottling = **4**（不是 2）。
    """
    out = {}
    try:
        class _PT(ctypes.Structure):
            _fields_ = [("Version", ctypes.c_uint32), ("ControlMask", ctypes.c_uint32),
                        ("StateMask", ctypes.c_uint32)]
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.GetCurrentThread.restype = wt.HANDLE
        k32.GetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.GetProcessInformation.restype = wt.BOOL
        k32.SetProcessInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.SetProcessInformation.restype = wt.BOOL
        k32.GetThreadInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        k32.GetThreadInformation.restype = wt.BOOL
        hp = k32.GetCurrentProcess(); ht = k32.GetCurrentThread()
        if unthrottle:
            s = _PT(); s.Version = 1; s.ControlMask = 1; s.StateMask = 0   # 1=EXECUTION_SPEED，0=不限速
            okw = k32.SetProcessInformation(hp, 4, ctypes.byref(s), ctypes.sizeof(s))
            out["set"] = {"ok": bool(okw), "err": 0 if okw else ctypes.get_last_error()}
        p = _PT(); p.Version = 1
        ok = k32.GetProcessInformation(hp, 4, ctypes.byref(p), ctypes.sizeof(p))
        out["proc"] = {"ok": bool(ok), "ctrl": int(p.ControlMask), "state": int(p.StateMask),
                       "err": 0 if ok else ctypes.get_last_error()}
        t = _PT(); t.Version = 1
        ok2 = k32.GetThreadInformation(ht, 3, ctypes.byref(t), ctypes.sizeof(t))
        out["thread"] = {"ok": bool(ok2), "ctrl": int(t.ControlMask), "state": int(t.StateMask),
                         "err": 0 if ok2 else ctypes.get_last_error()}
    except Exception as e:
        out["err"] = str(e)
    return out


def _job_state():
    """本进程是否在 job 里、job 有没有 CPU 速率上限（JobObjectCpuRateControlInformation）。"""
    out = {}
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wt.HANDLE
        k32.IsProcessInJob.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.POINTER(wt.BOOL)]
        k32.QueryInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                  ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
        k32.QueryInformationJobObject.restype = wt.BOOL
        hp = k32.GetCurrentProcess()
        in_job = wt.BOOL(0)
        if not k32.IsProcessInJob(hp, None, ctypes.byref(in_job)):
            return {"err": ctypes.get_last_error()}
        out["in_job"] = bool(in_job.value)
        if not in_job.value:
            return out
        # 拿到 job 句柄：QueryInformationJobObject(None, ...) 对「当前进程所属 job」无效，
        # 用 JobObjectBasicAccountingInformation 先查，再查 CPU 速率控制（15）。
        buf = ctypes.create_string_buffer(1024)
        need = ctypes.c_uint32(0)
        ok = k32.QueryInformationJobObject(None, 1, buf, 1024, ctypes.byref(need))   # BasicAccounting
        out["basic_ok"] = bool(ok)
        if ok:
            out["active_processes"] = int.from_bytes(buf.raw[0:4], "little")
        buf2 = ctypes.create_string_buffer(16)
        ok2 = k32.QueryInformationJobObject(None, 15, buf2, 16, ctypes.byref(need))  # CpuRateControl
        out["rate_ok"] = bool(ok2)
        if ok2:
            out["control_flags"] = int.from_bytes(buf2.raw[0:4], "little")
            out["cpu_rate"] = int.from_bytes(buf2.raw[4:8], "little")
        else:
            out["rate_err"] = ctypes.get_last_error()
    except Exception as e:
        out["err"] = str(e)
    return out


def _core_no():
    """当前线程正跑在哪个逻辑 CPU 上（混合架构下用来判断 P 核/E 核）。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcessorNumber.restype = ctypes.c_ulong
        k32.GetCurrentProcessorNumber.argtypes = []
        return int(k32.GetCurrentProcessorNumber())
    except Exception:
        return None


def bench(n=3000000, fix=False):
    """纯 Python CPU 基准：区分「进程本身被降速」和「模型/IO 慢」。"""
    n = int(n or 3000000)
    st0 = _throttle_state(unthrottle=bool(fix))
    t0 = time.time(); c0 = time.process_time()
    s = 0
    for i in range(n):
        s += (i * 2654435761) & 0xFFFF
    return {"ok": True, "n": n, "ms": int((time.time() - t0) * 1000),
            "cpu_ms": int((time.process_time() - c0) * 1000), "sum": s, "fix": bool(fix),
            "pid": os.getpid(), "core": _core_no(), "throttle": st0, "throttle_after": _throttle_state()}

if __name__ == "__main__":
    import json as _json
    import sys as _sys
    _n = int(_sys.argv[1]) if len(_sys.argv) > 1 else 3000000
    print(_json.dumps(bench(_n), ensure_ascii=False, indent=2))
