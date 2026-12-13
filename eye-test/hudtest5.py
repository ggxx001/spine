import subprocess, time, importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
from PIL import ImageGrab

def count_ring(x, y):
    im = ImageGrab.grab(bbox=(x-60, y-60, x+60, y+60), all_screens=True).convert('RGB')
    return sum(1 for px in im.getdata() if px[2] > 170 and px[1] > 130 and px[0] < 150)

x, y = 1300, 760
print("idle_before", count_ring(x, y))
ge.move(x, y)
for i in range(10):
    time.sleep(0.35)
    ge.move(x + i, y)          # 持续动作，保持心跳
print("during", count_ring(x, y))
time.sleep(5.0)                # 停手
print("after_idle", count_ring(x, y))
out = subprocess.run(['powershell','-Command',"(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*hud4*' } | Measure-Object).Count"], capture_output=True, text=True)
print("hud_procs", (out.stdout or '').strip())
