# -*- coding: utf-8 -*-
"""一次性补丁：靶子不 TopMost（t7 B1 取证需要「别人的浮层」能压住它）。"""
import io

p = r"D:\嘎嘎大鱼\工具\界面反射\_测试_性能靶.ps1"
s = io.open(p, encoding="utf-8").read()
s = s.replace("$f.TopMost = $true",
              "$f.TopMost = $false   # t7 B1：不 topmost，才能让别人的浮层压在它上面")
io.open(p, "w", encoding="utf-8", newline="").write(s)
print("done; TopMost lines:", [l.strip() for l in s.splitlines() if "TopMost" in l])
