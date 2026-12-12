# 问Kimi.py —— 往 Kimi 桌面版发一句话并（可选）读回回答（2026-11-20 打通版）
# 用法: python 问Kimi.py --say "问题"   |   python 问Kimi.py --read
import sys, json, time, argparse, ctypes, ctypes.wintypes as wt, subprocess
try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
from PIL import ImageGrab
u = ctypes.windll.user32; k32 = ctypes.windll.kernel32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: u.SetProcessDPIAware()
k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]; k32.GlobalAlloc.restype = ctypes.c_void_p
k32.GlobalLock.argtypes = [ctypes.c_void_p]; k32.GlobalLock.restype = ctypes.c_void_p
k32.GlobalUnlock.argtypes = [ctypes.c_void_p]; k32.GlobalUnlock.restype = wt.BOOL
u.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]; u.SetClipboardData.restype = ctypes.c_void_p
# 2026-11-20：64 位句柄不设 argtypes 会被截成 int32 → OverflowError（今晚第二次踩）
u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]; u.GetWindowRect.restype = wt.BOOL
u.SetForegroundWindow.argtypes = [wt.HWND]; u.SetForegroundWindow.restype = wt.BOOL
u.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]; u.ShowWindow.restype = wt.BOOL
u.GetWindowTextLengthW.argtypes = [wt.HWND]; u.GetWindowTextLengthW.restype = ctypes.c_int
u.GetWindowTextW.argtypes = [wt.HWND, ctypes.c_wchar_p, ctypes.c_int]; u.GetWindowTextW.restype = ctypes.c_int
u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]; u.SetCursorPos.restype = wt.BOOL
u.GetForegroundWindow.restype = wt.HWND

def set_clip(text):
    u.OpenClipboard(0); u.EmptyClipboard()
    data = text.encode('utf-16-le') + b'\x00\x00'
    h = k32.GlobalAlloc(0x0002, len(data)); p = k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data)); k32.GlobalUnlock(h)
    u.SetClipboardData(13, h); u.CloseClipboard()

def key(vk, down=True):
    u.keybd_event(vk, 0, 0 if down else 2, 0); time.sleep(0.04)

def combo(vk, mods=(0x11,)):
    for m in mods: key(m)
    key(vk); key(vk, False)
    for m in reversed(mods): key(m, False)
    time.sleep(0.1)

def find_window():
    hwnds = []
    EP = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
            if b.value.strip() == 'Kimi':
                r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r)); hwnds.append((h, r.right-r.left))
        return True
    u.EnumWindows(EP(cb), 0)
    hwnds.sort(key=lambda z: -z[1])
    return hwnds[0][0] if hwnds else None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--say', default='')
    ap.add_argument('--read', action='store_true')
    a = ap.parse_args()
    h = find_window()
    if not h:
        print(json.dumps({'ok': False, 'why': '找不到 Kimi 窗口（要先手动打开）'}, ensure_ascii=False)); return 1
    # 2026-12-06 fix-4（C2）：提权闸——Kimi 若是管理员启动（或受保护进程），UIPI 会挡
    # SetCursorPos+mouse_event 与后续按键，上一版会「点不动还报 ok:true」。判据只有一份。
    try:
        import 提权闸 as _EG
    except Exception as _e:
        _e_d = {'ok': False, 'need_user': True, 'reason': 'unknown_elevation',
                'why': '提权闸不可用（%s）——判不了就不动' % str(_e)[:120]}
        print(json.dumps(_e_d, ensure_ascii=False)); return 2
    _el = _EG.for_hwnd(h)
    if _el:
        _el.setdefault('via', '问Kimi')
        _el['window'] = 'Kimi'
        print(json.dumps(_el, ensure_ascii=False)); return 2
    u.ShowWindow(h, 9); time.sleep(0.3)
    key(0x12); key(0x12, False); time.sleep(0.2)
    u.SetForegroundWindow(h); time.sleep(0.7)
    if a.read:
        ImageGrab.grab(all_screens=True).save(r'D:\嘎嘎大鱼\_tmp\_kimi_read.png')
        print(json.dumps({'ok': True, 'shot': r'D:\嘎嘎大鱼\_tmp\_kimi_read.png'}, ensure_ascii=False)); return 0
    # 输入框：窗口内 (x=0.49*宽, y=600)
    r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    ox, oy, w, hh = r.left, r.top, r.right-r.left, r.bottom-r.top
    ix, iy = ox + int(w*0.49), oy + int(hh*0.49)
    u.SetCursorPos(ix, iy); time.sleep(0.2)
    u.mouse_event(0x0002,0,0,0,0); time.sleep(0.06); u.mouse_event(0x0004,0,0,0,0); time.sleep(0.6)
    key(0x1B); key(0x1B, False)          # 关 IME 候选
    key(0x10); key(0x10, False)          # 切英文
    time.sleep(0.3)
    combo(0x41); key(0x2E); key(0x2E, False); time.sleep(0.3)   # 清空
    set_clip(a.say); time.sleep(0.3)
    combo(0x56); time.sleep(1.0)          # 粘贴
    key(0x0D); key(0x0D, False); time.sleep(1.5)   # 发送
    print(json.dumps({'ok': True, 'sent': a.say[:60], 'at': [ix, iy]}, ensure_ascii=False))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
