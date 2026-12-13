# -*- coding: utf-8 -*-
"""操作模式：跑 N 秒，期间不断刷新 hud_beat.txt，让光标旁的小提示亮着。
用法：python operator_mode.py 60"""
import sys, os, time
HERE = os.path.dirname(os.path.abspath(__file__))
BEAT = os.path.join(HERE, 'hud_beat.txt')
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60
end = time.time() + secs
while time.time() < end:
    try:
        with open(BEAT, 'w') as f:
            f.write(str(time.time()))
    except Exception:
        pass
    time.sleep(0.4)
