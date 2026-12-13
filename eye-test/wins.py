import ctypes, ctypes.wintypes as wt
u = ctypes.windll.user32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
out = []
def cb(h, _):
    n = u.GetWindowTextLengthW(h)
    if n and u.IsWindowVisible(h):
        b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
        r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
        pid = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        out.append((b.value, pid.value, (r.left, r.top, r.right, r.bottom)))
    return True
u.EnumWindows(CB(cb), 0)
for t, p, r in out:
    print(p, repr(t), r)
