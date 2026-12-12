import ctypes,time
class L(ctypes.Structure):
    _fields_=[("cbSize",ctypes.c_uint),("dwTime",ctypes.c_uint)]
li=L(); li.cbSize=ctypes.sizeof(L); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
print("idle_s", round((ctypes.windll.kernel32.GetTickCount()-li.dwTime)/1000.0,1))
