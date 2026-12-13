# -*- coding: utf-8 -*-
"""测试_plan批量 的两档联合验收。

为什么要这一层：foreman 的验收分类器（src/verify/runner.ts:362-367）先判
"exitCode !== 0 -> exit_nonzero"，之后才轮到 matchesExpect，所以单条验收写
":: 1" 永远无法通过 —— 「变异档必须退出 1」这种反向断言在单条 acceptance 里
表达不出来。这里把两档收进一个进程：内部断言正常档 0、变异档 1，外层恒退出 0，
只有内部断言失败时才非零。

用法：python 工具\界面反射\测试_plan两档.py
退出码：0 = 两档都符合预期；1 = 有断言不符。
判据（2026-12-12 fix-batch1 C1）：变异档主判据是**退出码**（捕获 1 / 存活 0），
「变异被捕获」文案只是二次证据；退出码与文案矛盾时判 FAIL。
"""
import os
import subprocess
import sys

import 子进程_无窗 as 子进程      # 测试侧统一子进程助手：起进程一律不带控制台窗口

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "测试_plan批量.py")


def run(args):
    t0 = __import__("time").perf_counter()
    # 2026-12-12（fix-batch1 C3）：整棵子进程树走 子进程_无窗（CREATE_NO_WINDOW），不再闪黑框。
    p = 子进程.跑(
        [sys.executable, TARGET] + args,
        cwd=os.path.dirname(os.path.dirname(HERE)),
        合并错误=True,
    )
    out = p.stdout or ""
    return p.returncode, out, __import__("time").perf_counter() - t0


def main():
    fails = []

    def bad(msg):
        fails.append(msg)
        print("[FAIL] " + msg)

    rc_a, out_a, sec_a = run([])
    # 2026-12-12（P18 fix-1 / 复审 m1）：断言数不再写死；从输出里抠「合计 N 条断言，红 M 条」。
    _m = __import__("re").search(r"合计\s*(\d+)\s*条断言，红\s*(\d+)\s*条", out_a)
    n_a = int(_m.group(1)) if _m else 0
    red_a = int(_m.group(2)) if _m else -1
    # 2026-12-13（P18 fix-3 / 复审 C3）：正常档的判态**如实**报，不拿「必须全绿」当门槛
    #   —— 本轮 C1（每次 dt<3.0）是诚实地红着的，若这里仍要求 red=0，两档就永远红，
    #   等于把「测试分不出真假」这件事藏起来。这里只要求：能抠到断言数、且 exit 与红数自洽。
    if n_a > 0 and red_a >= 0 and ((rc_a == 0) == (red_a == 0)):
        print("[PASS] 正常档 exit=%s、%d 条断言、红 %d 条（exit 与红数自洽，%.1fs）"
              % (rc_a, n_a, red_a, sec_a))
    else:
        bad("正常档 exit=%s 断言数=%s 红=%s（期望：抠到断言数>0，且 exit==0 当且仅当红=0）"
            % (rc_a, n_a if _m else "抠不到", red_a if _m else "抠不到"))

    rc_b, out_b, sec_b = run(["--变异"])
    caught = "变异被捕获" in out_b
    survived = "变异存活" in out_b
    # 2026-12-12（fix-batch1 C1）：主判据是退出码；「变异被捕获」文案只是二次证据。
    if rc_b == 1 and caught and not survived:
        print("[PASS] 变异档 exit=1（主判据），且声称「变异被捕获」（二次证据，%.1fs）" % sec_b)
    else:
        bad("变异档 exit=%s 捕获=%s 存活=%s（期望 exit=1 且 '变异被捕获' 且无 '变异存活'）"
            % (rc_b, caught, survived))

    # 反向：两档的**红数**必须拉开。2026-12-13（P18 fix-3 / C3 邻接）原来判「退出码不同」，
    #   正常档一有红就成了 rc_a==rc_b==1 恒红——那是拿「必须全绿」冒充「能分辨真假」。
    _mb = __import__("re").search(r"合计\s*(\d+)\s*条断言，红\s*(\d+)\s*条", out_b)
    n_b = int(_mb.group(1)) if _mb else 0
    red_b = int(_mb.group(2)) if _mb else -1
    if red_a < 0 or red_b < 0:
        bad("抠不到红数（正常档 %s / 变异档 %s），没法判断两档能不能分辨真假" % (red_a, red_b))
    elif red_b > red_a:
        print("[PASS] 变异档红得更多（正常档 %d 红/%d 条 → 变异档 %d 红/%d 条）"
              % (red_a, n_a, red_b, n_b))
    else:
        bad("变异档没比正常档更红（正常档 %d 红 / 变异档 %d 红），这套测试分不出真假" % (red_a, red_b))

    print("两档联合验收：%s" % ("通过" if not fails else "不通过"))
    # 2026-12-13（P18 fix-3 / 复审 C3）：收尾给一行 回归.py:298-312 能解析的计数——
    #   它只认「失败 N 条」/「OK」/JSON 计数，不认「两档联合验收：通过」。N 如实计。
    print("失败 %d 条（回归.py 口径：0 = 通过；上面 [FAIL] 行逐条列了期望/实际）" % len(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
