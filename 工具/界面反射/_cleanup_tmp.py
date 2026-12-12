import ctypes
from ctypes import wintypes
u32 = ctypes.windll.user32
out=[]
EP = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
def cb(h, lp):
    if u32.IsWindowVisible(h):
        n = u32.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n+1); u32.GetWindowTextW(h, b, n+1)
            pid = wintypes.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if 'spinebench' in b.value:
                u32.PostMessageW(h, 0x0010, 0, 0)
                out.append((b.value, pid.value))
    return True
u32.EnumWindows(EP(cb), None)
print(out)
