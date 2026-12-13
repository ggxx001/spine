# -*- coding: utf-8 -*-
"""_对照_网页帧_20261213.py —— 把 _探点_网页帧_改前/改后.json 逐字段对照。

口径：
  · 两边都有的字段 → 必须**完全相等**（int/float/bool 严格，不做容差）；不等的逐条列出。
  · 改后才有的字段 → 记为「新增字段」（并集，不算差异）。
  · 只有一边有的用例 → 记为 missing/extra（附原因，如「改前没有 网页帧 模块」）。
用法：python _对照_网页帧_20261213.py [--a 改前.json] [--b 改后.json]
退出码：0 = 无值差异（新增字段不算差异），1 = 有值差异。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def key_of(c):
    return (c["mod"], c["fn"], c["id"], json.dumps(c["in"], ensure_ascii=False, sort_keys=True))


def walk(a, b, path, diffs, added):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in b:
            if k not in a:
                added.append("%s.%s = %r" % (path, k, b[k]))
            else:
                walk(a[k], b[k], "%s.%s" % (path, k), diffs, added)
        for k in a:
            if k not in b:
                diffs.append("%s.%s 改后缺失（改前 %r）" % (path, k, a[k]))
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            diffs.append("%s 长度 %d→%d（%r → %r）" % (path, len(a), len(b), a, b))
            return
        for i, (x, y) in enumerate(zip(a, b)):
            walk(x, y, "%s[%d]" % (path, i), diffs, added)
        return
    if a != b:
        diffs.append("%s %r → %r" % (path, a, b))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default=os.path.join(HERE, "_探点_网页帧_改前.json"))
    ap.add_argument("--b", default=os.path.join(HERE, "_探点_网页帧_改后.json"))
    args = ap.parse_args()
    A = json.load(open(args.a, encoding="utf-8"))
    B = json.load(open(args.b, encoding="utf-8"))

    ka = {key_of(c): c for c in A["cases"]}
    kb = {key_of(c): c for c in B["cases"]}
    diffs, added, only_a, only_b = [], [], [], []
    for k, ca in ka.items():
        cb = kb.get(k)
        if cb is None:
            only_a.append("%s %s %s" % (k[0], k[1], k[2]))
            continue
        tag = "%s.%s[%s]" % (k[0], k[1], k[2])
        if (ca.get("err") or "") != (cb.get("err") or ""):
            diffs.append("%s err %r → %r" % (tag, ca.get("err"), cb.get("err")))
        walk(ca.get("out"), cb.get("out"), tag, diffs, added)
    for k in kb:
        if k not in ka:
            only_b.append("%s %s %s" % (k[0], k[1], k[2]))

    print("改前 %s：%d 例 / 窗口 %d / 网页帧=%s" % (os.path.basename(args.a), len(A["cases"]),
                                                len(A["windows"]), A["modules"].get("网页帧")))
    print("改后 %s：%d 例 / 窗口 %d / 网页帧=%s" % (os.path.basename(args.b), len(B["cases"]),
                                                len(B["windows"]), B["modules"].get("网页帧")))
    print()
    print("== 值差异 %d 条 ==" % len(diffs))
    for d in diffs:
        print("  DIFF", d)
    print("== 新增字段 %d 条（并集，不算差异）==" % len(added))
    for a in added:
        print("  ADD ", a)
    print("== 只在改前 %d 条 ==" % len(only_a))
    for x in only_a:
        print("  A-only", x)
    print("== 只在改后 %d 条 ==" % len(only_b))
    for x in only_b:
        print("  B-only", x)

    # 窗口表本身也可能变（别的程序开/关）——单独报，不混进值差异
    wa = [(w["hwnd"], w["title"], w["cw"], w["ch"]) for w in A["windows"]]
    wb = [(w["hwnd"], w["title"], w["cw"], w["ch"]) for w in B["windows"]]
    print()
    print("窗口表：%s" % ("一致" if wa == wb else "有变化 %d → %d 条" % (len(wa), len(wb))))
    if wa != wb:
        for x in wa:
            if x not in wb:
                print("  改前有、改后无：", x)
        for x in wb:
            if x not in wa:
                print("  改后有、改前无：", x)
    print()
    print("结论：%s" % ("值差异 0 条 ✅" if not diffs else "值差异 %d 条 ❌" % len(diffs)))
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
