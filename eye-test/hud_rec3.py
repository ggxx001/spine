# -*- coding: utf-8 -*-
"""hud_rec3.py —— 录制条 v3
· 不录的时候完全不显示（窗口收起）
· 可以按住拖动，位置记在 C:\gdm\rec_hud_pos.json
· 两个按钮：暂停/继续、停止
"""
import ctypes, json, os, time, tkinter as tk
from ctypes import wintypes as wt

STATE = r'C:\gdm\rec_state.json'
CMD = r'C:\gdm\rec_cmd.txt'
POS = r'C:\gdm\rec_hud_pos.json'
W, H = 236, 44
BG, FG, SUB = '#12151f', '#eef1f8', '#8b93a8'
RED, YEL = '#e2464a', '#d9a300'

u = ctypes.windll.user32
try:
    u.SetProcessDPIAware()
except Exception:
    pass

def send(cmd):
    try:
        with open(CMD, 'w', encoding='utf-8') as fp:
            fp.write(cmd)
    except Exception:
        pass

def load_pos():
    try:
        with open(POS, encoding='utf-8') as fp:
            p = json.load(fp)
        return int(p.get('x', 2400)), int(p.get('y', 16))
    except Exception:
        return u.GetSystemMetrics(0) - W - 16, 16

def save_pos(x, y):
    try:
        with open(POS, 'w', encoding='utf-8') as fp:
            json.dump({'x': x, 'y': y}, fp)
    except Exception:
        pass

def read_state():
    try:
        with open(STATE, encoding='utf-8') as fp:
            return json.load(fp)
    except Exception:
        return None

class Hud:
    def __init__(self):
        self.root = tk.Tk()
        try:
            self.root.tk.call('tk', 'scaling', 1.0)
        except Exception:
            pass
        self.root.overrideredirect(True)
        self.root.attributes('-topmost', True)
        try:
            self.root.attributes('-alpha', 0.94)
        except Exception:
            pass
        self.x, self.y = load_pos()
        self.root.geometry('%dx%d+%d+%d' % (W, H, self.x, self.y))
        self.cv = tk.Canvas(self.root, width=W, height=H, highlightthickness=0, bg=BG)
        self.cv.pack()
        self.visible = False
        self.drag = None
        self.press = None
        self.paused = False
        self.root.withdraw()
        self.cv.bind('<Button-1>', self.on_press)
        self.cv.bind('<B1-Motion>', self.on_move)
        self.cv.bind('<ButtonRelease-1>', self.on_release)
        self.root.after(60, self.place)
        self.root.after(300, self.tick)
        self.root.mainloop()

    def hwnd(self):
        return u.GetParent(self.root.winfo_id())

    def place(self):
        h = self.hwnd()
        if not h:
            return
        u.SetWindowPos(h, -1, self.x, self.y, W, H, 0x4 | 0x10 | 0x40)

    def apply_pos(self):
        self.root.geometry('%dx%d+%d+%d' % (W, H, self.x, self.y))
        self.place()

    def btn_rects(self):
        return {
            'pause': (W - 84, 10, 34, H - 20),
            'stop': (W - 44, 10, 34, H - 20),
        }

    def hit(self, x, y):
        for k, (bx, by, bw, bh) in self.btn_rects().items():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return k
        return ''

    def draw(self, st):
        paused = st.get('state') == 'paused'
        started = st.get('startedAt') or time.time()
        paused_ms = st.get('pausedMs', 0)
        if paused and st.get('pausedAt'):
            elapsed = int(st['pausedAt'] - started - paused_ms / 1000.0)
        else:
            elapsed = int(time.time() - started - paused_ms / 1000.0)
        c = self.cv
        c.delete('all')
        c.create_rectangle(1, 1, W - 1, H - 1, outline='#2a3040')
        c.create_oval(14, 16, 26, 28, fill=(YEL if paused else RED), outline='')
        c.create_text(36, H // 2, anchor='w', fill=FG, font=('Microsoft YaHei UI', 12, 'bold'),
                      text=('%s %02d:%02d' % ('已暂停' if paused else '录制中', max(0, elapsed) // 60, max(0, elapsed) % 60)))
        bx = W - 84
        c.create_rectangle(bx, 10, bx + 34, H - 10, outline='#39405a', fill='#1a1f2b')
        c.create_text(bx + 17, H // 2, text=('继续' if paused else '暂停'),
                      fill=('#9fd0a0' if paused else FG), font=('Microsoft YaHei UI', 10))
        sx = W - 44
        c.create_rectangle(sx, 10, sx + 34, H - 10, outline='#5a3038', fill='#2a1a1f')
        c.create_text(sx + 17, H // 2, text='停止', fill='#f0a0a6', font=('Microsoft YaHei UI', 10))

    def tick(self):
        st = read_state()
        live = bool(st) and st.get('state') in ('recording', 'paused')
        if live:
            if not self.visible:
                self.visible = True
                self.root.deiconify()
                self.root.update_idletasks()
                self.root.update()
                self.apply_pos()
            self.paused = st.get('state') == 'paused'
            self.draw(st)
        else:
            if self.visible:
                self.visible = False
                self.root.withdraw()
        self.root.after(300, self.tick)

    def on_press(self, e):
        self.press = (e.x, e.y)
        self.drag = (e.x, e.y, self.x, self.y)

    def on_move(self, e):
        if not self.drag:
            return
        px, py, ox, oy = self.drag
        if abs(e.x - px) + abs(e.y - py) < 3:
            return
        self.x = ox + (e.x - px)
        self.y = oy + (e.y - py)
        self.apply_pos()

    def on_release(self, e):
        if not self.press:
            return
        px, py = self.press
        moved = abs(e.x - px) + abs(e.y - py) >= 3
        if moved:
            save_pos(self.x, self.y)
        else:
            k = self.hit(e.x, e.y)
            if k == 'pause':
                send('resume' if self.paused else 'pause')
            elif k == 'stop':
                send('stop')
        self.press = None
        self.drag = None

if __name__ == '__main__':
    Hud()
