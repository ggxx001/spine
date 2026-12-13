# -*- coding: utf-8 -*-
"""input_watch.py —— 只认「真人」的键鼠活动。
用 WH_MOUSE_LL / WH_KEYBOARD_LL 低级钩子，凡是带 INJECTED 标志的（我自己 SendInput 出去的）一律忽略，
所以写出来的 idleSec 就是「她多久没动了」。每 0.25 秒刷新 user_idle.json。
"""
import ctypes, ctypes.wintypes as wt, json, os, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'user_idle.json')
LOG = os.path.join(HERE, 'input_watch.log')

u = ctypes.windll.user32
k = ctypes.windll.kernel32

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
LLMHF_INJECTED = 0x1
LLKHF_INJECTED = 0x10

class POINT(ctypes.Structure):
    _fields_ = [('x', wt.LONG), ('y', wt.LONG)]

class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', POINT), ('mouseData', wt.DWORD), ('flags', wt.DWORD),
                ('time', wt.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wt.DWORD), ('scanCode', wt.DWORD), ('flags', wt.DWORD),
                ('time', wt.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

last_phys = [time.time()]
seen_real = [0]
seen_any = [0]              # 钩子收到的所有事件（含注入），用来判断钩子本身还活着
last_any = [time.time()]
started_at = time.time()

def note(tag):
    last_phys[0] = time.time()
    seen_real[0] += 1
    if seen_real[0] <= 40:
        try:
            with open(LOG, 'a', encoding='utf-8') as f:
                f.write('%s %s\n' % (time.strftime('%H:%M:%S'), tag))
        except Exception:
            pass

HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)

@HOOKPROC
def mouse_proc(nCode, wParam, lParam):
    if nCode == 0:
        seen_any[0] += 1
        last_any[0] = time.time()
        info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if not (info.flags & LLMHF_INJECTED):
            note('mouse')
    return u.CallNextHookEx(None, nCode, wParam, lParam)

@HOOKPROC
def kb_proc(nCode, wParam, lParam):
    if nCode == 0:
        seen_any[0] += 1
        last_any[0] = time.time()
        info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if not (info.flags & LLKHF_INJECTED):
            note('key')
    return u.CallNextHookEx(None, nCode, wParam, lParam)

class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [('cbSize', wt.UINT), ('dwTime', wt.DWORD)]

def sys_idle_sec():
    """系统级「最后一次输入」距今多少秒（含我自己的 SendInput）。"""
    try:
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not u.GetLastInputInfo(ctypes.byref(li)):
            return None
        now = int(k.GetTickCount()) & 0xFFFFFFFF
        return ((now - int(li.dwTime)) & 0xFFFFFFFF) / 1000.0
    except Exception:
        return None

def hook_dead():
    """系统 2 秒内有输入、但钩子 60 秒连一个事件（含注入）都没收到 → 钩子失效。

    不能只比 last_phys：我自己 SendInput 时系统也有输入，但钩子会收到带 INJECTED
    标志的事件，seen_any 会涨，所以不会把自己误判成「钩子坏了」。
    2026-11-05 的故障：开机后钩子一条都没收到，real 一直 0、idleSec 涨到 6787 秒，
    让位闸误判主人离开。加了这段自愈，失效就退出让看门重启。
    """
    s = sys_idle_sec()
    if s is None or s >= 2.0:
        return False
    return (time.time() - last_any[0]) > 60

def writer():
    while True:
        try:
            idle = time.time() - last_phys[0]
            with open(OUT, 'w', encoding='utf-8') as f:
                json.dump({'idleSec': round(idle, 3), 'at': int(time.time() * 1000),
                           'real': seen_real[0], 'any': seen_any[0]}, f)
        except Exception:
            pass
        if time.time() - started_at > 90 and hook_dead():
            try:
                with open(LOG, 'a', encoding='utf-8') as f:
                    f.write('%s hook self-heal: sys has input but hook silent 60s+, exit for restart\n'
                            % time.strftime('%H:%M:%S'))
            except Exception:
                pass
            os._exit(9)
        time.sleep(0.25)

def main():
    t = threading.Thread(target=writer, daemon=True)
    t.start()
    h_m = u.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, None, 0)
    h_k = u.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, None, 0)
    if not h_m or not h_k:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s hook failed m=%s k=%s err=%s\n' % (time.strftime('%H:%M:%S'), h_m, h_k, k.GetLastError()))
        sys.exit(1)
    msg = wt.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))

if __name__ == '__main__':
    main()
