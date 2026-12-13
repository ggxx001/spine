# -*- coding: utf-8 -*-
"""录屏 v2：用 ffmpeg gdigrab（带鼠标指针），Ctrl+Alt+R 或文件 rec_cmd.txt 控制。
start -> 起一个 ffmpeg；stop -> 给它发 q 收尾并落盘。"""
import ctypes, os, subprocess, time, glob

FF = r'C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe'
OUTDIR = r'D:\嘎嘎大鱼\demo-mouse'
CMD = r'C:\gdm\rec_cmd.txt'
FLAG = r'C:\gdm\rec_on.flag'
LOG = r'C:\gdm\rec.log'
FPS = 15

u = ctypes.windll.user32
os.makedirs(OUTDIR, exist_ok=True)

def log(m):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%H:%M:%S ') + str(m) + '\n')
    except Exception:
        pass

proc = {'p': None, 'file': None}

def start():
    if proc['p'] and proc['p'].poll() is None:
        log('already recording'); return
    out = os.path.join(OUTDIR, 'rec-%s.mp4' % time.strftime('%m%d-%H%M%S'))
    args = [FF, '-y', '-hide_banner', '-loglevel', 'error',
            '-f', 'gdigrab', '-framerate', str(FPS), '-draw_mouse', '1', '-i', 'desktop',
            '-vf', 'scale=1600:-2', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
            '-pix_fmt', 'yuv420p', out]
    proc['p'] = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    proc['file'] = out
    open(FLAG, 'w').write('1')
    log('start -> ' + out)

def stop():
    p = proc['p']
    if not p or p.poll() is not None:
        log('stop but not recording'); 
        try: os.remove(FLAG)
        except Exception: pass
        return
    try:
        p.stdin.write(b'q'); p.stdin.flush()
    except Exception:
        p.terminate()
    try:
        p.wait(timeout=15)
    except Exception:
        p.kill()
    try: os.remove(FLAG)
    except Exception: pass
    f = proc['file']
    log('stop -> ' + str(f) + ' ' + str(os.path.getsize(f) if f and os.path.exists(f) else 'missing'))

def hotkey():
    return bool(u.GetAsyncKeyState(0x11) & 0x8000 and u.GetAsyncKeyState(0x12) & 0x8000 and u.GetAsyncKeyState(0x52) & 0x8000)

log('recorder2 up')
prev = False
while True:
    hk = hotkey()
    if hk and not prev:
        (stop if (proc['p'] and proc['p'].poll() is None) else start)()
    prev = hk
    if os.path.exists(CMD):
        try:
            v = open(CMD, encoding='utf-8-sig').read().strip().lower()
            os.remove(CMD)
            if v == 'start': start()
            elif v == 'stop': stop()
            elif v == 'toggle': (stop if (proc['p'] and proc['p'].poll() is None) else start)()
            log('file cmd ' + v)
        except Exception as e:
            log('cmd err ' + str(e))
    time.sleep(0.1)
