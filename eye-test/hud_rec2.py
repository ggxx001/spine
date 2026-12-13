# -*- coding: utf-8 -*-
"""hud_rec2.py —— 右上角录制条：显示状态与计时，两个按钮可直接点（暂停/继续、停止）。
读 C:\gdm\rec_state.json；点按钮就往 C:\gdm\rec_cmd.txt 写命令。
"""
import json, os, time, tkinter as tk

STATE = r'C:\gdm\rec_state.json'
CMD = r'C:\gdm\rec_cmd.txt'
W, H = 232, 46
MARGIN = 16
BG = '#12151f'
FG = '#eef1f8'
SUB = '#8b93a8'
RED = '#e2464a'
GRN = '#2e9e5b'
YEL = '#d9a300'

def send(cmd):
    try:
        with open(CMD, 'w', encoding='utf-8') as f:
            f.write(cmd)
    except Exception:
        pass


def _place_physical(root, w, h, margin):
    """把窗口放到物理像素位置，并把两个按钮的物理矩形写出去，方便脚本点击。"""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    try:
        u.SetProcessDPIAware()
    except Exception:
        pass
    sw = u.GetSystemMetrics(0)
    x = sw - w - margin
    y = margin
    root.update_idletasks()
    hwnd = u.GetParent(root.winfo_id())
    # SWP_NOZORDER=0x4 | SWP_NOACTIVATE=0x10
    u.SetWindowPos(hwnd, -1, x, y, w, h, 0x4 | 0x10)
    rects = {
        'hud': [x, y, w, h],
        'pause': [x + w - 84, y + 11, 34, h - 22],
        'stop': [x + w - 44, y + 11, 34, h - 22],
    }
    try:
        import json as _j
        with open(r'C:\gdm\rec_hud_rect.json', 'w', encoding='utf-8') as fp:
            _j.dump(rects, fp)
    except Exception:
        pass

def main():
    root = tk.Tk()
    try:
        root.tk.call('tk', 'scaling', 1.0)   # 让 1 单位 = 1 物理像素，免得 150% 缩放把按钮画到窗外
    except Exception:
        pass
    root.overrideredirect(True)
    root.attributes('-topmost', True)
    try:
        root.attributes('-alpha', 0.94)
    except Exception:
        pass
    root.geometry('%dx%d+%d+%d' % (W, H, 40, 40))
    cv = tk.Canvas(root, width=W, height=H, highlightthickness=0, bg=BG)
    cv.pack()

    def draw(st, paused, elapsed, present):
        cv.delete('all')
        cv.create_rectangle(1, 1, W - 1, H - 1, outline='#2a3040')
        if not present:
            cv.create_text(W // 2, H // 2, text='未在录制', fill=SUB, font=('Microsoft YaHei UI', 11))
            return
        color = RED if not paused else YEL
        cv.create_oval(14, 17, 26, 29, fill=color, outline='')
        label = '录制中' if not paused else '已暂停'
        cv.create_text(36, H // 2, text='%s %02d:%02d' % (label, elapsed // 60, elapsed % 60),
                       anchor='w', fill=FG, font=('Microsoft YaHei UI', 12, 'bold'))
        # 暂停/继续按钮
        bx = W - 84
        cv.create_rectangle(bx, 11, bx + 34, H - 11, outline='#39405a', fill='#1a1f2b')
        cv.create_text(bx + 17, H // 2, text=('继续' if paused else '暂停'), fill=('#9fd0a0' if paused else FG),
                       font=('Microsoft YaHei UI', 10))
        # 停止按钮
        sx = W - 44
        cv.create_rectangle(sx, 11, sx + 34, H - 11, outline='#5a3038', fill='#2a1a1f')
        cv.create_text(sx + 17, H // 2, text='停止', fill='#f0a0a6', font=('Microsoft YaHei UI', 10))


    def tick():
        try:
            with open(STATE, encoding='utf-8') as f:
                st = json.load(f)
        except Exception:
            st = None
        if not st or st.get('state') == 'idle':
            try:
                if root.state() != 'withdrawn':
                    root.withdraw()
            except Exception:
                pass
            root.after(400, tick)
            return
        try:
            if root.state() == 'withdrawn':
                root.deiconify()
                apply_pos()
        except Exception:
            pass
        paused = st.get('state') == 'paused'
        started = st.get('startedAt', 0) or time.time()
        paused_ms = st.get('pausedMs', 0)
        if paused and st.get('pausedAt'):
            elapsed = int(st['pausedAt'] - started - paused_ms / 1000.0)
        else:
            elapsed = int(time.time() - started - paused_ms / 1000.0)
        draw(st.get('state'), paused, max(0, elapsed), True)
        root.after(400, tick)

    # 用固定坐标绑定点击，省得跟 tag 较劲
    def on_click(e):
        x, y = e.x, e.y
        if 11 <= y <= H - 11:
            if W - 84 <= x <= W - 50:
                try:
                    with open(STATE, encoding='utf-8') as f:
                        s = json.load(f)
                except Exception:
                    s = {}
                send('resume' if s.get('state') == 'paused' else 'pause')
            elif W - 44 <= x <= W - 10:
                send('stop')
    drag = {'ox': 0, 'oy': 0, 'wx': 0, 'wy': 0, 'moved': False}

    def apply_pos():
        root.geometry('%dx%d+%d+%d' % (W, H, drag['wx'], drag['wy']))

    def on_press(e):
        drag['ox'], drag['oy'] = e.x, e.y
        drag['wx'], drag['wy'] = root.winfo_x(), root.winfo_y()
        drag['moved'] = False

    def on_drag(e):
        dx, dy = e.x - drag['ox'], e.y - drag['oy']
        if abs(dx) + abs(dy) >= 3:
            drag['moved'] = True
            root.geometry('%dx%d+%d+%d' % (W, H, drag['wx'] + dx, drag['wy'] + dy))

    def on_release(e):
        if not drag['moved']:
            on_click(e)

    cv.bind('<Button-1>', on_press)
    cv.bind('<B1-Motion>', on_drag)
    cv.bind('<ButtonRelease-1>', on_release)

    root.after(100, lambda: _place_physical(root, W, H, MARGIN))
    root.after(100, tick)
    root.mainloop()

if __name__ == '__main__':
    main()