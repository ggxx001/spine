import ctypes, ctypes.wintypes as wt
k=ctypes.windll.kernel32; adv=ctypes.windll.advapi32
def il(pid):
    h=k.OpenProcess(0x1000, False, pid)
    if not h: return "OpenProcess failed"
    tok=wt.HANDLE()
    if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)): return "OpenProcessToken failed"
    size=wt.DWORD(0)
    adv.GetTokenInformation(tok, 25, None, 0, ctypes.byref(size))
    buf=ctypes.create_string_buffer(size.value)
    if not adv.GetTokenInformation(tok, 25, buf, size, ctypes.byref(size)): return "GetTokenInformation failed"
    psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
    b = (ctypes.c_ubyte*(100)).from_address(psid)
    cnt = b[1]
    off = 8 + (cnt-1)*4
    last = int(b[off]) | (int(b[off+1])<<8) | (int(b[off+2])<<16) | (int(b[off+3])<<24)
    name={0x0000:"Untrusted",0x1000:"Low",0x2000:"Medium",0x3000:"High",0x4000:"System"}.get(last, hex(last))
    return "%s (0x%X)" % (name,last)
for pid,lab in ((30376,"8814服务"),(36600,"8826服务"),(35112,"记事本"),(ctypes.windll.kernel32.GetCurrentProcessId(),"本 shell")):
    print("%-8s pid %-6d IL = %s" % (lab, pid, il(pid)))
