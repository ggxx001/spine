# -*- coding: utf-8 -*-
"""把变更日志里被 pwsh here-string 吃掉的字母补回来（\\t/\\x1b/\\x07/\\x0b/\\x0c 变控制字符）"""
import io
import re

P = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"
s = io.open(P, encoding="utf-8").read()
n0 = len(s)

pairs = [
    ("\x1bffect", "effect"), ("\x1bxcept", "except"), ("\x1bxtra", "extra"),
    ("\x07ccel", "accel"),
    ("\x0berdict", "verdict"),
    ("\x0coreign", "foreign"),
    ("\trusted", "trusted"), ("\trunc", "trunc"), ("\transparent", "transparent"),
    ("_tmp\t17", "_tmp\\t17"), ("\ts；", "ts；"),
]
for a, b in pairs:
    s = s.replace(a, b)

left = [(m.start(), repr(s[m.start() - 6:m.start() + 10]))
        for m in re.finditer(r"[\x00-\x08\x0b\x0c\x0e-\x1f\t]", s)]
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("长度 %d -> %d；剩余控制字符 %d 处" % (n0, len(s), len(left)))
for x in left[:10]:
    print("  ", x)
