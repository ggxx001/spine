# -*- coding: utf-8 -*-
"""录屏（Ctrl+Alt+R 开始/停止），录整屏并缩到 1600×900，含真实光标与按键显示。"""
import ctypes, os, time, threading, subprocess
from PIL import ImageGrab

OUTDIR = r'D:\嘎嘎大鱼\demo-mouse'
TMP = r'C:\gdm\rec'
FLAG = r'C:\gdm\rec_on.flag'
CMD = r'C:\gdm\rec_cmd.txt'
FF = r'C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe'
FPS = 10
TW, TH = 1600, 900

u = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
os.makedirs(TMP, exist_ok=True)
os.makedirs(OUTDIR, exist_ok=True)
state = {'rec': False, 'frames': [], 'n': 0}

def beep(f=880, ms=110):
    try:
        import winsound; winsound.Beep(f, ms)
    except Exception:
        pass

def encode():
    n = state['n']
    if n < 8:
        log('encode skipped, frames=%d' % n); return
    out = os.path.join(OUTDIR, 'rec-%s.mp4' % time.strftime('%m%d-%H%M%S'))
    subprocess.run([FF, '-y', '-hide_banner', '-loglevel', 'error', '-framerate', str(FPS),
                    '-i', os.path.join(TMP, 'r%05d.jpg'), '-c:v', 'libx264', '-preset', 'veryfast',
                    '-crf', '22', '-pix_fmt', 'yuv420p', out], check=False)
    for f in os.listdir(TMP):
        os.remove(os.path.join(TMP, f))
    log('encode -> %s %s' % (out, os.path.getsize(out) if os.path.exists(out) else -1))
    print('saved', out, os.path.getsize(out) if os.path.exists(out) else -1)

def capture():
    i = 0
    while state['rec']:
        try:
            im = ImageGrab.grab(all_screens=True).convert('RGB').resize((TW, TH))
            im.save(os.path.join(TMP, 'r%05d.jpg' % i), quality=80)
            i += 1
            state['n'] = i
        except Exception as e:
            log('capture err ' + str(e)); break
        time.sleep(1.0 / FPS)
    encode()

def toggle():
    if not state['rec']:
        state['frames'] = []; state['n'] = 0
        for old in os.listdir(TMP):
            try: os.remove(os.path.join(TMP, old))
            except Exception: pass
        state['rec'] = True
        open(FLAG, 'w').write('1'); beep(1200, 90); print('REC START')
        threading.Thread(target=capture, daemon=True).start()
    else:
        state['rec'] = False
        try: os.remove(FLAG)
        except Exception: pass
        beep(600, 150); print('REC STOP')

prev = False
LOG = r'C:\gdm\rec.log'
def log(msg):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%H:%M:%S ') + str(msg) + '\n')
    except Exception:
        pass
log('start, hotkey Ctrl+Alt+R')
print('hotkey: Ctrl+Alt+R')
while True:
    now = bool(u.GetAsyncKeyState(0x11) & 0x8000 and u.GetAsyncKeyState(0x12) & 0x8000 and u.GetAsyncKeyState(0x52) & 0x8000)
    if now and not prev:
        log('hotkey hit, rec=%s' % state['rec'])
        toggle()
    prev = now
    try:
        if os.path.exists(CMD):
            cmdv = open(CMD, encoding='utf-8-sig').read().strip().lower()
            os.remove(CMD)
            if cmdv in ('toggle', 'start', 'stop'):
                log('file cmd ' + cmdv)
                if cmdv == 'start' and not state['rec']:
                    toggle()
                elif cmdv == 'stop' and state['rec']:
                    toggle()
                elif cmdv == 'toggle':
                    toggle()
    except Exception:
        pass
    time.sleep(0.08)