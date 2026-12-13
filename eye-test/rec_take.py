# -*- coding: utf-8 -*-
"""录一段 DSH 窗口区域的操作示范（带真鼠标指针）。"""
import subprocess, time, os, sys, glob
sys.stdout.reconfigure(encoding='utf-8')

FF = r'C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe'
G  = r'D:\嘎嘎大鱼\eye-test\gaga-eyes.py'
OUTDIR = r'D:\嘎嘎大鱼\demo-mouse'
os.makedirs(OUTDIR, exist_ok=True)
out = os.path.join(OUTDIR, 'demo-%s.mp4' % time.strftime('%m%d-%H%M%S'))

args = [FF, '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'gdigrab', '-framerate', '20', '-draw_mouse', '1',
        '-offset_x', '496', '-offset_y', '0', '-video_size', '2018x1358',
        '-i', 'desktop',
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
        '-pix_fmt', 'yuv420p', out]

def g(*a):
    subprocess.run(['python', G] + [str(x) for x in a], check=False)
def w(s): time.sleep(s)

p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
w(1.2)

g('move', 1600, 900); w(0.9)
g('move', 1200, 700); w(0.8)
g('move', 640, 330); w(0.9)
g('click', 652, 315); w(1.8)
g('move', 690, 380); w(0.6)
g('click', 674, 375); w(1.8)
g('move', 660, 574); w(0.6)
g('click', 660, 574); w(1.6)
g('move', 1200, 1180); w(0.7)
g('click', 1200, 1180); w(0.8)
g('type', '眼睛和手'); w(1.2)
for _ in range(6): g('key', 'backspace')
w(0.9)
g('move', 1100, 1080); w(0.6)

try:
    p.stdin.write(b'q'); p.stdin.flush()
except Exception:
    p.terminate()
try: p.wait(timeout=20)
except Exception: p.kill()
w(1)
print('OUT', out, os.path.getsize(out) if os.path.exists(out) else 'missing')
