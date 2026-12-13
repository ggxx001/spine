# -*- coding: utf-8 -*-
"""input_habits.py —— 学「真人的键鼠习惯」，不学内容。

原则（隐私红线）：
  1. 只统计**真人**输入（带 INJECTED 标志的、也就是我自己 SendInput 出去的，全部丢弃）；
  2. 键盘**只记两类**：带 Ctrl/Alt/Win 的快捷键（记 vkCode，用来学她爱用哪些键），
     和「这一秒敲了几个键」的计数（不记是哪个键）——永远不落盘普通字符，密码打不进来；
  3. 鼠标只记坐标、按键、滚轮和耗时；不截屏、不读窗口内容、不存剪贴板。

输出：D:\嘎嘎大鱼\eye-test\input-habits\YYYY-MM-DD.jsonl（每行一个事件，几 KB/分钟）
用法：
  pythonw input_habits.py          常驻采集（脱钩启动见 ensure 脚本）
  python input_habits.py report    汇总成人类可读的习惯画像
  python input_habits.py report 2026-11-01   指定日期
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(HERE, 'input-habits')
LOG = os.path.join(HERE, 'input-habits.log')

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
LLMHF_INJECTED = 0x1
LLKHF_INJECTED = 0x10

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_MOUSEWHEEL = 0x020A
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
WM_KEYUP, WM_SYSKEYUP = 0x0101, 0x0105

MODS = {0x10: 'shift', 0x11: 'ctrl', 0x12: 'alt', 0x5B: 'win', 0x5C: 'win',
        0xA0: 'shift', 0xA1: 'shift', 0xA2: 'ctrl', 0xA3: 'ctrl', 0xA4: 'alt', 0xA5: 'alt'}

u = ctypes.windll.user32
k32 = ctypes.windll.kernel32


class POINT(ctypes.Structure):
    _fields_ = [('x', wt.LONG), ('y', wt.LONG)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('pt', POINT), ('mouseData', wt.DWORD), ('flags', wt.DWORD),
                ('time', wt.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [('vkCode', wt.DWORD), ('scanCode', wt.DWORD), ('flags', wt.DWORD),
                ('time', wt.DWORD), ('dwExtraInfo', ctypes.c_size_t)]


# ---------------- 采集 ----------------
def now_ms():
    return int(time.time() * 1000)


class Collector:
    def __init__(self):
        self.q = queue.Queue(maxsize=20000)
        self.mods = set()
        self.down_at = {}          # button -> ts
        self.dwell = defaultdict(list)
        self.last_move = 0
        self.plain = 0
        self.plain_flush = time.time()
        self.alt_tab_guard = 0

    def put(self, rec):
        try:
            self.q.put_nowait(rec)
        except queue.Full:
            pass

    # --- mouse ---
    def on_mouse(self, wparam, info):
        ts = now_ms()
        if wparam == WM_MOUSEMOVE:
            if ts - self.last_move < 60:
                return
            self.last_move = ts
            self.put({'t': ts, 'k': 'move', 'x': info.pt.x, 'y': info.pt.y})
            return
        pos = {'x': info.pt.x, 'y': info.pt.y}
        if wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
            btn = {WM_LBUTTONDOWN: 'l', WM_RBUTTONDOWN: 'r', WM_MBUTTONDOWN: 'm'}[wparam]
            self.down_at[btn] = ts
            self.put(dict(t=ts, k='down', b=btn, **pos))
        elif wparam in (WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP):
            btn = {WM_LBUTTONUP: 'l', WM_RBUTTONUP: 'r', WM_MBUTTONUP: 'm'}[wparam]
            d0 = self.down_at.pop(btn, None)
            dwell = (ts - d0) if d0 else None
            if dwell:
                self.dwell[btn].append(dwell)
            self.put(dict(t=ts, k='up', b=btn, dwell=dwell, **pos))
        elif wparam == WM_MOUSEWHEEL:
            dy = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
            self.put(dict(t=ts, k='scroll', dy=dy, **pos))

    # --- keyboard ---
    def on_key(self, wparam, info):
        ts = now_ms()
        vk = info.vkCode
        down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if vk in MODS:
            if down:
                self.mods.add(MODS[vk])
            else:
                self.mods.discard(MODS[vk])
            return
        if not down:
            return
        if self.mods & {'ctrl', 'alt', 'win'}:
            # 只记「带修饰键的快捷键」，不记普通打字
            self.put({'t': ts, 'k': 'combo', 'vk': vk,
                      'mods': '+'.join(sorted(self.mods))})
        else:
            # 普通字符只计个数，绝不记是哪个键
            self.plain += 1

    def flush_plain(self):
        if self.plain and time.time() - self.plain_flush >= 5:
            self.put({'t': now_ms(), 'k': 'type', 'n': self.plain})
            self.plain = 0
            self.plain_flush = time.time()


C = Collector()
HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)


@HOOKPROC
def mouse_proc(nCode, wParam, lParam):
    if nCode == 0:
        info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
        if not (info.flags & LLMHF_INJECTED):
            C.on_mouse(wParam, info)
    return u.CallNextHookEx(None, nCode, wParam, lParam)


@HOOKPROC
def kb_proc(nCode, wParam, lParam):
    if nCode == 0:
        info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        if not (info.flags & LLKHF_INJECTED):
            C.on_key(wParam, info)
    return u.CallNextHookEx(None, nCode, wParam, lParam)


def writer():
    os.makedirs(OUTDIR, exist_ok=True)
    fh = None
    cur = None
    while True:
        rec = C.q.get()
        try:
            day = time.strftime('%Y-%m-%d', time.localtime(rec['t'] / 1000.0))
            if day != cur:
                if fh:
                    fh.close()
                fh = open(os.path.join(OUTDIR, day + '.jsonl'), 'a', encoding='utf-8')
                cur = day
            fh.write(json.dumps(rec, ensure_ascii=False, separators=(',', ':')) + '\n')
            if C.q.empty():
                fh.flush()
        except Exception as e:
            try:
                with open(LOG, 'a', encoding='utf-8') as f:
                    f.write('%s writer err %s\n' % (time.strftime('%H:%M:%S'), e))
            except Exception:
                pass


def ticker():
    while True:
        C.flush_plain()
        time.sleep(1)


def collect():
    os.makedirs(OUTDIR, exist_ok=True)
    threading.Thread(target=writer, daemon=True).start()
    threading.Thread(target=ticker, daemon=True).start()
    h_m = u.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc, None, 0)
    h_k = u.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, None, 0)
    if not h_m or not h_k:
        try:
            with open(LOG, 'a', encoding='utf-8') as f:
                f.write('%s hook failed m=%s k=%s err=%s\n'
                        % (time.strftime('%H:%M:%S'), h_m, h_k, k32.GetLastError()))
        except Exception:
            pass
        sys.exit(1)
    msg = wt.MSG()
    while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))


# ---------------- 汇报 ----------------
def load(day=None):
    day = day or time.strftime('%Y-%m-%d')
    p = os.path.join(OUTDIR, day + '.jsonl')
    if not os.path.exists(p):
        return []
    rows = []
    with open(p, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    rows.sort(key=lambda r: r['t'])
    return rows


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    i = min(len(xs) - 1, max(0, int(round((len(xs) - 1) * p))))
    return xs[i]


def report(day=None):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    rows = load(day)
    if not rows:
        print('今天还没有采集到真人输入（可能你一直没动键鼠，或采集进程没在跑）。')
        return
    clicks = [r for r in rows if r['k'] == 'up']
    downs = [r for r in rows if r['k'] == 'down']
    moves = [r for r in rows if r['k'] == 'move']
    combos = [r for r in rows if r['k'] == 'combo']
    types = [r for r in rows if r['k'] == 'type']
    scrolls = [r for r in rows if r['k'] == 'scroll']

    gaps = [(clicks[i]['t'] - clicks[i - 1]['t']) / 1000.0 for i in range(1, len(clicks))]
    gaps = [g for g in gaps if 0 < g < 30]
    dwell = [r['dwell'] / 1000.0 for r in clicks if r.get('dwell')]
    # 双击间隔：同一按钮、两次按下之间 < 0.4 秒
    dbl = []
    for i in range(1, len(downs)):
        if downs[i]['b'] == downs[i - 1]['b']:
            g = (downs[i]['t'] - downs[i - 1]['t']) / 1000.0
            if g < 0.4:
                dbl.append(g)
    # 鼠标速度
    speeds = []
    for i in range(1, len(moves)):
        dt = (moves[i]['t'] - moves[i - 1]['t']) / 1000.0
        if 0 < dt < 0.5:
            d = ((moves[i]['x'] - moves[i - 1]['x']) ** 2 + (moves[i]['y'] - moves[i - 1]['y']) ** 2) ** 0.5
            speeds.append(d / dt)
    span = max(1.0, (rows[-1]['t'] - rows[0]['t']) / 60000.0)

    print('=== 真人键鼠习惯 %s（采样 %d 分钟）===' % (day or time.strftime('%Y-%m-%d'), span))
    print('点击 %d 次／分钟（左 %d 右 %d 中 %d）' % (
        len(clicks), len([c for c in clicks if c['b'] == 'l']),
        len([c for c in clicks if c['b'] == 'r']), len([c for c in clicks if c['b'] == 'm'])))
    if gaps:
        print('两次点击间隔  中位 %.2fs  10%%位 %.2fs  90%%位 %.2fs' % (
            statistics.median(gaps), pct(gaps, 0.1), pct(gaps, 0.9)))
    if dwell:
        print('按下时长      中位 %.0fms' % (statistics.median(dwell) * 1000))
    if dbl:
        print('双击间隔      中位 %.0fms（%d 次双击）' % (statistics.median(dbl) * 1000, len(dbl)))
    if speeds:
        print('鼠标速度      中位 %.0f px/s  95%%位 %.0f px/s' % (
            statistics.median(speeds), pct(speeds, 0.95)))
    if scrolls:
        print('滚轮 %d 格／%d 次' % (sum(abs(s['dy']) for s in scrolls) // 120, len(scrolls)))
    if types:
        n = sum(t['n'] for t in types)
        print('普通打字 %d 键（只计数不记内容），约 %.0f 键/分钟' % (n, n / span))
    if combos:
        print('快捷键 %d 次，最常用：' % len(combos))
        for (vk, mods), c in Counter((r['vk'], r['mods']) for r in combos).most_common(12):
            print('   vk=0x%02X %-10s × %d' % (vk, mods, c))
    print('原始数据：%s' % os.path.join(OUTDIR, (day or time.strftime('%Y-%m-%d')) + '.jsonl'))


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'report':
        report(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        collect()
