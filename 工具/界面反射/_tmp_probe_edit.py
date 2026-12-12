import ctypes, importlib.util, json, os, sys, time
from ctypes import wintypes
HERE=r"D:\嘎嘎大鱼\工具\界面反射"; sys.path.insert(0,HERE)
u=ctypes.windll.user32; k=ctypes.windll.kernel32
spec=importlib.util.spec_from_file_location("sui_gs3",os.path.join(HERE,"脊髓统.py"))
SP=importlib.util.module_from_spec(spec); sys.modules["sui_gs3"]=SP; spec.loader.exec_module(SP)
title="脊髓闸门键盘靶-%d" % os.getpid()
h=u.CreateWindowExW(0,"Edit",title,0x00CF0000|0x10000000,120,120,420,120,0,0,0,0)  # WS_OVERLAPPEDWINDOW|WS_VISIBLE
print("hwnd",hex(h or 0))
u.SetForegroundWindow(h); u.SetFocus(h); time.sleep(0.4)
fi=SP.focused_info(); print("fg",hex(SP._fg_hwnd() or 0),"focused_info",fi,"is_edit",SP.is_edit(fi))
u.ShowWindow(h,0); u.DestroyWindow(h)
