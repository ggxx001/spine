import subprocess, time, importlib.util, os
# 写一次心跳，手动起 hud5
beat = r"D:\嘎嘎大鱼\eye-test\hud_beat.txt"
open(beat, 'w').write(str(time.time()))
p = subprocess.Popen(["python", r"D:\嘎嘎大鱼\eye-test\hud5.py"], creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
time.sleep(2.0)
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
ws = [w for w in ge.windows() if w['pid'] == p.pid]
print("hud_windows", [(w['title'][:20], w['rect']) for w in ws])
err = p.stderr.read(400).decode('utf-8', 'replace') if p.stderr else ''
print("stderr", err.strip()[:300])
p.kill()
