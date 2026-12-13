# -*- coding: utf-8 -*-
"""只留快捷键的守护：Ctrl+Alt+G 切换 perm.json 的 allow，不开任何窗口。
开机后由手眼脚本或手动拉起；退出用 taskkill。"""
import ctypes, json, os, time
u = ctypes.windll.user32
PERM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'perm.json')
LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hotkey.log')

def allow():
    try:
        return json.load(open(PERM, encoding='utf-8')).get('allow', True)
    except Exception:
        return True

def write(v):
    try:
        with open(PERM, 'w', encoding='utf-8') as f:
            json.dump({'allow': bool(v)}, f)
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (time.strftime('%m-%d %H:%M:%S'), 'ON' if v else 'OFF'))
    except Exception:
        pass

def beep(f, ms):
    try:
        import winsound; winsound.Beep(f, ms)
    except Exception:
        pass

prev = False
while True:
    now = bool(u.GetAsyncKeyState(0x11) & 0x8000 and u.GetAsyncKeyState(0x12) & 0x8000 and u.GetAsyncKeyState(0x47) & 0x8000)
    if now and not prev:
        v = not allow()
        write(v)
        beep(1200 if v else 600, 90)
    prev = now
    time.sleep(0.08)
