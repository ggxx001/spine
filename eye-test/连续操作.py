# -*- coding: utf-8 -*-
# 连续操作.py - 连续键鼠执行：每步都先看「她静了多久」，动过就放手，静满 4 秒继续
# 用法: python 连续操作.py --click X Y --repeat N --gap 1.2 [--gate 4] [--key enter]
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
IDLE = os.path.join(HERE, 'user_idle.json')
LOG = os.path.join(HERE, 'continuous.log')

import ctypes
import ctypes.wintypes as wt
u = ctypes.windll.user32
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

class POINT(ctypes.Structure):
    _fields_ = [('x', wt.LONG), ('y', wt.LONG)]

def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (time.strftime('%H:%M:%S'), msg))
    except Exception:
        pass

def idle_secs():
    try:
        j = json.load(open(IDLE, encoding='utf-8'))
        age = (time.time() * 1000 - j.get('at', 0)) / 1000.0
        if age > 3:
            return None
        return float(j.get('idleSec', 0))
    except Exception:
        return None

def wait_gate(gate, deadline=8.0):
    t0 = time.time()
    while time.time() - t0 < deadline:
        s = idle_secs()
        if s is None:
            time.sleep(0.2)
            continue
        if s >= gate:
            return True
        time.sleep(0.15)
    return False

def click(x, y):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.08)
    u.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.06)
    u.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--click', nargs=2, type=int)
    ap.add_argument('--key')
    ap.add_argument('--repeat', type=int, default=5)
    ap.add_argument('--gap', type=float, default=1.2)
    ap.add_argument('--gate', type=float, default=4.0)
    a = ap.parse_args()
    done = 0
    for i in range(a.repeat):
        if not wait_gate(a.gate):
            log('ABORT 她还在动（第 %d 步），放手' % (i + 1))
            print('ABORT: 她还在动，停在第 %d 步' % (i + 1))
            return 3
        if a.click:
            click(a.click[0], a.click[1])
            log('click %s %s' % (a.click[0], a.click[1]))
        elif a.key:
            vk = {'enter': 0x0D, 'space': 0x20, 'esc': 0x1B}.get(a.key.lower())
            if not vk:
                print('不认识的键:', a.key)
                return 2
            u.keybd_event(vk, 0, 0, 0)
            time.sleep(0.05)
            u.keybd_event(vk, 0, 2, 0)
            log('key ' + a.key)
        done += 1
        time.sleep(a.gap)
    print('DONE %d 步，全程都过了让位闸' % done)
    return 0

if __name__ == '__main__':
    sys.exit(main())