# -*- coding: utf-8 -*-
"""空闲守护：每 0.5 秒把「真实键鼠空闲秒数」写进 idle.json，给屏幕之眼读。
把「我自己造的输入」排掉：如果最近 1 秒内有我自己的动作（hud_beat.txt），
且当前空闲很短，就认为那是我的手、不是你，报一个大空闲值。"""
import ctypes, ctypes.wintypes as wt, json, os, time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'idle.json')
BEAT = os.path.join(HERE, 'hud_beat.txt')
u = ctypes.windll.user32
k32 = ctypes.windll.kernel32

class LII(ctypes.Structure):
    _fields_ = [('cbSize', wt.UINT), ('dwTime', wt.DWORD)]

class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

_last_pos = None
_last_move = 0.0

def idle_sec():
    try:
        li = LII(); li.cbSize = ctypes.sizeof(LII)
        if not u.GetLastInputInfo(ctypes.byref(li)):
            return None
        now = int(k32.GetTickCount64()) if hasattr(k32, 'GetTickCount64') else int(k32.GetTickCount())
        return max(0.0, (now - int(li.dwTime)) / 1000.0)
    except Exception:
        return None

def my_beat_age():
    try:
        return time.time() - float(open(BEAT).read().strip())
    except Exception:
        return 999.0

while True:
    s = idle_sec()
    if s is not None:
        mine = my_beat_age() < 1.0
        if mine and s < 1.5:
            s = 999.0   # 那是我的手在动，不是你在用
        payload = {'idleSec': round(s, 2), 'at': int(time.time() * 1000), 'mine': mine}
        try:
            tmp = OUT + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(payload, f)
            os.replace(tmp, OUT)
        except Exception:
            pass
    time.sleep(0.5)