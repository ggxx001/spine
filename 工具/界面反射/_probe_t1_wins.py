import ctypes, ctypes.wintypes as wt
u = ctypes.windll.user32
rows=[]
CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
def cb(h, l):
    if u.IsWindowVisible(h):
        n = u.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n+2)
        u.GetWindowTextW(h, buf, n+2)
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, cls, 256)
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        rows.append((int(h), pid.value, cls.value, buf.value))
    return True
u.EnumWindows(CB(cb), 0)
for h,pid,cls,title in rows:
    if ("记事" in title) or ("Notepad" in cls) or ("Notepad" in title):
        print("hwnd=0x%X (%d) pid=%d class=%r title=%r" % (h,h,pid,cls,title))
print("---- 全部顶层窗（给个全景，前 40）----")
for h,pid,cls,title in rows[:40]:
    print("0x%X pid=%-6d %-28s %r" % (h,pid,cls,title[:60]))
