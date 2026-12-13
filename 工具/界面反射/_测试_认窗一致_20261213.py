# -*- coding: utf-8 -*-
"""桩实测：同一段标题，租约 / 反射服务(/claim,/task) / 脊髓统(归属守卫) 必须认同一扇窗。

2026-12-13 修 core-window-identity-three-ways（P1）。三处原来是三套判定：
  租约.same_window      norm_window（去未保存 `*` / 压缩空白 / 小写）+ 词边界
  反射服务._find_hwnd   lower().strip() 之后裸 substring，取第一个命中
  脊髓统._owner_hwnd    _win_list（也是裸 substring）精确标题优先，否则取第一条
后果：`abcabc` 在 claim 命中 `abcabcabc - Notepad` 这扇别的窗、在租约里不会；
     `*未保存` 在租约里归一化能对上、在 claim 里对不上。

本脚本不点键鼠、不连服务：窗口表是假的，直接喂进三处现成的入口函数。
跑法：python _测试_认窗一致_20261213.py    → 全一致 rc=0，否则 rc=1 并打印分歧行。
"""
import sys

# 假窗口表：两扇长得很像的记事本 + 一扇未保存（带 *）+ 它归一化后的同款
WIN = [
    (101, "abcabc - Notepad"),
    (102, "abcabcabc - Notepad"),
    (103, "*未保存 - Notepad"),
    (104, "未保存 - Notepad"),
]


def old_substring_hit(want):
    """改前 /claim 的口径：lower+strip 后裸 substring，取第一个命中（用来对照，不参与断言）。"""
    want = str(want or "").lower().strip()
    for h, t in WIN:
        if want in t.lower():
            return h
    return 0


def main():
    import 租约
    import 反射服务
    import 脊髓统

    cases = [
        ("abcabc", 101, "bounded"),
        ("未保存", None, "ambiguous"),      # 103/104 归一化后同名 —— 真歧义，不许猜
        ("abcabcabc - Notepad", 102, "exact"),
        ("未保存 - Notepad", 104, "exact"),  # 精确档仍优先于归一化歧义（脊髓统原来的第一档保留）
        ("Notepad", None, "ambiguous"),     # 四扇全中 —— 片段太短，必须报歧义
        ("不存在的窗", None, "none"),
        ("", None, "nogiven"),              # 空串＝没给窗口：脊髓统按 @fg 认前台（它自己的语义，不算分歧）
    ]

    bad = 0
    print("窗口表：%s" % (WIN,))
    print()
    print("%-22s | %-26s | %-26s | %-26s | %s" % ("问", "租约.resolve_window", "反射服务._find_hwnd_ex",
                                                 "脊髓统._owner_hwnd_detail", "旧 /claim 裸 substring"))
    print("-" * 132)
    for w, exp_hwnd, exp_how in cases:
        a = 租约.resolve_window(w, WIN)
        b = 反射服务._find_hwnd_ex(w, WIN)
        c = 脊髓统._owner_hwnd_detail(w, WIN)
        old = old_substring_hit(w)
        nogiven = (exp_how == "nogiven")
        same = nogiven or (int(a[0] or 0) == int(b[0] or 0) == int(c[0] or 0)
                           and a[1] == b[1] == c[1])
        ok = same and (nogiven or (int(a[0] or 0) == int(exp_hwnd or 0) and a[1] == exp_how))
        print("%-22s | %-26s | %-26s | %-26s | %s" % (
            repr(w), "%s/%s" % (a[0], a[1]), "%s/%s" % (b[0], b[1]), "%s/%s" % (c[0], c[1]),
            "%s%s" % (old, "" if old == int(a[0] or 0) else "  ← 与三处不一致")))
        if not ok:
            bad += 1
            print("   !! 不一致/不符预期：期望 hwnd=%s how=%s；三处一致=%s" % (exp_hwnd, exp_how, same))

    # 租约侧再核一遍 same_window：`abcabc` 与 `abcabcabc - Notepad` **不是**同一扇窗
    cross = [
        ("abcabc", "abcabcabc - Notepad", False),
        ("*未保存 - Notepad", "未保存 - Notepad", True),   # 归一化后同名 → 同一扇
        ("abcabc", "abcabc - Notepad", True),
    ]
    print()
    for x, y, exp in cross:
        got = 租约.same_window(x, y)
        flag = "ok" if got == exp else "!! 期望 %s" % exp
        print("same_window(%r, %r) = %s  %s" % (x, y, got, flag))
        if got != exp:
            bad += 1

    print()
    print("结论：" + ("三处一致 ✅" if not bad else "有 %d 处不一致 ❌" % bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
