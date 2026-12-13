import time, importlib.util, subprocess
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
x, y = 1250, 780
for i in range(14):
    ge.move(x + i*3, y); time.sleep(0.25)
time.sleep(0.4)
ge.shot(r"D:\嘎嘎大鱼\eye-test\hud5_shot.png")
from PIL import Image
im = Image.open(r"D:\嘎嘎大鱼\eye-test\hud5_shot.png").convert('RGB')
im.crop((930, 0, 1640, 130)).save(r"D:\嘎嘎大鱼\eye-test\hud5_badge.png")
im.crop((1100, 640, 1420, 960)).save(r"D:\嘎嘎大鱼\eye-test\hud5_ring.png")
out = Image.new('RGB', (720, 430), (14, 16, 24))
out.paste(Image.open(r"D:\嘎嘎大鱼\eye-test\hud5_badge.png"), (10, 10))
out.paste(Image.open(r"D:\嘎嘎大鱼\eye-test\hud5_ring.png"), (330, 150))
out.save(r"D:\嘎嘎大鱼\eye-test\hud5_demo.jpg", quality=82)
time.sleep(4)
p = subprocess.run(['powershell','-Command',"(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*hud5*' } | Measure-Object).Count"], capture_output=True, text=True)
print("hud_procs_after_idle", (p.stdout or '').strip())
