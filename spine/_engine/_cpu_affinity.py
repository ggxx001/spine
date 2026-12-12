# 生成物，勿手改；源=工具/界面反射/_cpu_affinity.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""混合架构（P 核 + E 核）上把当前进程绑到 P 核 —— 视觉 worker 专用，import torch 之前调用。

为什么需要（2026-12-05 实测，i5-13500HX，20 逻辑核 = 12 P 线程 + 8 E 线程）：
- 由核心进程拉起的 worker，线程会被系统调度到 E 核（`/bench` 采样落在 core 13–18），
  纯 Python 循环 650ms vs 普通进程 290ms（2.3×），YOLO 1261ms vs 564ms、OCR 2434ms vs 966ms；
- 更关键的是 torch/onnxruntime 的线程池按 20 个逻辑核开，实际只有 12 个 P 线程可用，
  互相抢核。**在 import torch 之前**把亲和性收到 P 核，线程池就按 12 开：
  预热 15 080ms → 4 468ms，p95 8035ms → 2165ms。

判据：EfficiencyClass 最高的那些物理核 = P 核（Intel 上 E=0、P=1）。拿不到信息就原样返回，
不抛异常、不改行为 —— 这一步是加速手段，不是正确性前提。
"""
import ctypes
import os
import sys

_RelationProcessorCore = 0


def _p_core_mask():
    """返回 P 核的位掩码；解析不出来返回 0。"""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = k32.GetLogicalProcessorInformationEx
        fn.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        fn.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(4096 * 8)
        need = ctypes.c_uint32(0)
        if not fn(_RelationProcessorCore, buf, ctypes.byref(need)):
            buf = ctypes.create_string_buffer(int(need.value) + 4096)
            if not fn(_RelationProcessorCore, buf, ctypes.byref(need)):
                return 0
        total = int(need.value)
        raw = bytes(buf.raw[:total])
        cores = []                      # [(efficiency, mask)]
        off = 0
        while off + 8 <= total:
            relationship = int.from_bytes(raw[off:off + 4], "little")
            size = int.from_bytes(raw[off + 4:off + 8], "little")
            if size <= 0 or off + size > total:
                break
            if relationship == _RelationProcessorCore:
                eff = raw[off + 9]                       # Flags(1) 之后是 EfficiencyClass
                group_count = int.from_bytes(raw[off + 30:off + 32], "little")
                p = off + 32
                for _ in range(max(1, group_count)):
                    if p + 8 > off + size:
                        break
                    mask = int.from_bytes(raw[p:p + 8], "little")   # KAFFINITY = ULONG_PTR
                    cores.append((eff, mask))
                    p += 16                                  # GROUP_AFFINITY = 8+2+6
            off += size
        if not cores:
            return 0
        best = max(c[0] for c in cores)
        if best == 0:                   # 全是 0：没有效率分层（老 CPU / 关了小核），不动
            return 0
        m = 0
        for eff, mask in cores:
            if eff == best:
                m |= mask
        return m
    except Exception:
        return 0


def prefer_pcores(tag="vision"):
    """把本进程绑到 P 核；成功返回 (mask, 说明)，失败返回 (0, 原因)。"""
    info = {"nproc": os.cpu_count()}
    try:
        mask = _p_core_mask()
        if not mask:
            return 0, "拿不到 P 核信息，保持默认亲和性"
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        k32.SetProcessAffinityMask.restype = ctypes.c_int
        if not k32.SetProcessAffinityMask(k32.GetCurrentProcess(), mask):
            return 0, "SetProcessAffinityMask 失败 err=%d" % ctypes.get_last_error()
        info["mask"] = mask
        return mask, "已绑 P 核 mask=0x%X（逻辑核 %d 枚）" % (mask, bin(mask).count("1"))
    except Exception as e:
        return 0, "绑核异常：%s" % e


if __name__ == "__main__":
    m, why = prefer_pcores()
    sys.stdout.write("%s\n" % why)
