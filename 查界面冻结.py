# -*- coding: utf-8 -*-
"""查界面冻结.py —— 核对脊髓控制台 client.js 是否还在她定稿的基线上。

用法：py -3.11 工具\界面反射\查界面冻结.py [--diff N]
退出码：0=一致 / 1=有改动 / 2=基线或当前文件缺失
"""
import difflib, hashlib, os, sys

BASE = r"D:\deepseek\plugins\dsh-spine-console\client.js.frozen-20261123-final"
CUR = r"D:\deepseek\plugins\dsh-spine-console\client.js"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest().upper()


if not os.path.exists(BASE):
    print("MISSING baseline:", BASE)
    sys.exit(2)
if not os.path.exists(CUR):
    print("MISSING current:", CUR)
    sys.exit(2)

hb, hc = sha(BASE), sha(CUR)
if hb == hc:
    print("OK 界面与定稿基线一致")
    print("sha256", hc)
    sys.exit(0)

print("CHANGED 界面文件与定稿基线不一致！")
print("baseline", hb)
print("current ", hc)
show = 20
for a in sys.argv[1:]:
    if a.startswith("--diff") and a[6:].isdigit():
        show = int(a[6:])
with open(BASE, encoding="utf-8", errors="replace") as f:
    old = f.readlines()
with open(CUR, encoding="utf-8", errors="replace") as f:
    new = f.readlines()
diff = list(difflib.unified_diff(old, new, "frozen", "current", n=1))
print("diff 行数：", len(diff))
for line in diff[:show]:
    print(line.rstrip()[:160])
sys.exit(1)
