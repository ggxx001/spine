# -*- coding: utf-8 -*-
import time, importlib.util, statistics
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
from PIL import ImageGrab

# 1) 截图帧率
ts = []
for i in range(12):
    t0 = time.perf_counter(); ImageGrab.grab(all_screens=True); ts.append((time.perf_counter()-t0)*1000)
ts.sort()
print("全屏截图 ms: 中位 %.0f 最快 %.0f 最慢 %.0f → 连续最高 ~%.1f fps" % (statistics.median(ts), ts[0], ts[-1], 1000/statistics.median(ts)))

# 2) 区域截图（只截一块，省 token 也快）
ts2 = []
for i in range(20):
    t0 = time.perf_counter(); ImageGrab.grab(bbox=(800,400,1600,900), all_screens=True); ts2.append((time.perf_counter()-t0)*1000)
ts2.sort()
print("局部截图 800x500 ms: 中位 %.0f → ~%.1f fps" % (statistics.median(ts2), 1000/statistics.median(ts2)))

# 3) 打字速度（不真敲进任何窗口，只测 SendInput 往返耗时？不行，会真的敲）
# 改成测鼠标移动速率，打字用 counts 小样本，敲进一个刚起再关的临时窗口有风险，改为纯 SendInput 空转统计
t0 = time.perf_counter()
n = 0
for i in range(300):
    ge.move(1000 + (i % 40), 700)
    n += 1
dt = time.perf_counter() - t0
print("鼠标移动 %.0f 次/秒（含 SetCursorPos 往返）" % (n/dt))

# 4) 帧率上限：连续 move 的实际间隔
gaps = []
prev = time.perf_counter()
for i in range(120):
    ge.move(1000 + (i % 60), 700 + (i % 20))
    now = time.perf_counter(); gaps.append((now-prev)*1000); prev = now
gaps.sort()
print("相邻两次移动间隔 ms: 中位 %.1f 最快 %.1f（无需 sleep 时的真实步进能力）" % (statistics.median(gaps), gaps[0]))
