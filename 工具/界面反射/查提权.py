# -*- coding: utf-8 -*-
"""查提权.py —— 看当前进程/指定进程是不是管理员（方案 A：DSH 以管理员运行免 UAC 的判据）。
用法: python 查提权.py [--pid 1234]
"""
import ctypes, sys, json
from ctypes import wintypes

adv = ctypes.windll.advapi32
k32 = ctypes.windll.kernel32
TOKEN_QUERY = 0x0008

adv.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
adv.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
adv.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
adv.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
adv.OpenProcessToken.restype = wintypes.BOOL
adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
adv.GetTokenInformation.restype = wintypes.BOOL
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]

def _token(h):
    tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
        return None
    return tok

def is_admin(h):
    tok = _token(h)
    if not tok:
        return None
    try:
        need = wintypes.DWORD()
        adv.GetTokenInformation(tok, 20, None, 0, ctypes.byref(need))
        buf = ctypes.create_string_buffer(need.value)
        if not adv.GetTokenInformation(tok, 20, buf, need.value, ctypes.byref(need)):
            return None
        return bool(ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0])
    finally:
        k32.CloseHandle(tok)

def integrity(h):
    tok = _token(h)
    if not tok:
        return None
    try:
        need = wintypes.DWORD()
        adv.GetTokenInformation(tok, 25, None, 0, ctypes.byref(need))
        buf = ctypes.create_string_buffer(need.value)
        if not adv.GetTokenInformation(tok, 25, buf, need.value, ctypes.byref(need)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        cnt = adv.GetSidSubAuthorityCount(sid)[0]
        return int(adv.GetSidSubAuthority(sid, cnt - 1)[0])
    finally:
        k32.CloseHandle(tok)

IL = {0x0000: "Untrusted", 0x1000: "Low", 0x2000: "Medium(普通)", 0x3000: "High(管理员)", 0x4000: "System"}

if __name__ == "__main__":
    if "--pid" in sys.argv:
        pid = int(sys.argv[sys.argv.index("--pid") + 1])
        h = k32.OpenProcess(0x1000, False, pid)
    else:
        pid = k32.GetCurrentProcessId()
        h = wintypes.HANDLE(-1)
    lv = integrity(h)
    print(json.dumps({"pid": pid, "elevated": is_admin(h), "integrity": lv, "level": IL.get(lv, str(lv))}, ensure_ascii=False))
