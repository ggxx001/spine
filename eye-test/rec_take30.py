# -*- coding: utf-8 -*-
"""录一段 30 秒左右的 DSH 操作示范（真鼠标 + 真键盘 + 滚轮）。"""
import subprocess, time, os, sys, ctypes
sys.stdout.reconfigure(encoding='utf-8')

FF = r'C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe'
G  = r'D:\嘎嘎大鱼\eye-test\gaga-eyes.py'
OUTDIR = r'D:\嘎嘎大鱼\demo-mouse'
out = os.path.join(OUTDIR, 'take30-%s.mp4' % time.strftime('%m%d-%H%M%S'))

args = [FF, '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'gdigrab', '-framerate', '20', '-draw_mouse', '1',
        '-offset_x', '496', '-offset_y', '0', '-video_size', '2018x1358',
        '-i', 'desktop',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
        '-pix_fmt', 'yuv420p', out]

class Aborted(Exception):
    pass

def g(*a):
    """她一动就整段放弃：让位闸返回非 0 就中止，别硬着头皮继续录。"""
    r = subprocess.run(['python', G] + [str(x) for x in a])
    if r.returncode != 0:
        raise Aborted('让位闸挡住：' + ' '.join(str(x) for x in a))
def w(s): time.sleep(s)
def wheel(n):
    u = ctypes.windll.user32
    for _ in range(abs(n)):
        u.mouse_event(0x0800, 0, 0, -(120 if n < 0 else -120), 0)
        time.sleep(0.12)

p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
w(1.2)

g('move', 1600, 900); w(0.8)
g('move', 1150, 700); w(0.7)
g('move', 760, 420); w(0.8)
g('move', 652, 315); w(0.7)
g('click', 652, 315); w(2.6)
g('move', 900, 330); w(1.2)
g('move', 1150, 500); w(1.4)
wheel(-3); w(1.6)
g('move', 674, 375); w(0.6)
g('click', 674, 375); w(2.6)
g('move', 900, 470); w(1.0)
wheel(-2); w(1.4)
g('move', 660, 574); w(0.6)
g('click', 660, 574); w(2.2)
g('move', 860, 420); w(1.0)
g('move', 1050, 560); w(1.2)
g('move', 1200, 1180); w(0.6)
g('click', 1200, 1180); w(0.9)
g('type', '眼睛和手'); w(1.4)
for _ in range(6): g('key', 'backspace')
w(1.0)
g('move', 1180, 1100); w(0.7)

try:
    p.stdin.write(b'q'); p.stdin.flush()
except Exception:
    p.terminate()
try: p.wait(timeout=20)
except Exception: p.kill()
w(1)
print('OUT', out, os.path.getsize(out) if os.path.exists(out) else 'missing')
