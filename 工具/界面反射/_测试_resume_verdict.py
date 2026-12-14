"""`恢复.resume_verdict` 直测（2026-12-14 flow-two-recovery-drivers 二层）。

它把 `序列.run_task` 续跑分支里散落的五条「该不该交人」判据收成一个纯函数。
五条判据的语义都是有历史裁定的（见 `序列.py` 里 3181–3223 的注释）：

  prev_failed   上轮 failed 的写步——但真源明写「没动手」不算状态不明，放行
  danger        危险步：续跑不自动执行
  acted         已动手、只是 task.json 写不进账 → 交人
  unknown       状态不明（无「动过手/没动手」证据）→ 交人
  not_redoable  被杀在步中间且不可重做 → 交人

跑法：python _测试_resume_verdict.py
"""

import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

fails = []


def ck(name, got, want):
    if got != want:
        fails.append("%s：期望 %r，实得 %r" % (name, want, got))


def main():
    import 恢复 as R
    v = R.resume_verdict

    # 1 上轮 failed：真源有「动过手」证据才交人
    ck("prev_failed + hint=True", v(prev_failed=True, hint=True), (True, "prev_failed"))
    ck("prev_failed + hint=False 放行", v(prev_failed=True, hint=False), (False, ""))
    ck("prev_failed + hint=None 也放行（一个字符都没进去）",
       v(prev_failed=True, hint=None), (False, ""))

    # 2 危险步：只有 resume 路径挡，正常跑不挡
    ck("resume + danger", v(resume=True, danger=True), (True, "danger"))
    ck("danger 但不在续跑", v(resume=False, danger=True), (False, ""))

    # 3 上轮 running：三种证据状态
    ck("running + 写步 + 已动手", v(prev_running=True, is_write=True, hint=True),
       (True, "acted"))
    ck("running + 写步 + 状态不明", v(prev_running=True, is_write=True, hint=None),
       (True, "unknown"))
    ck("running + 写步 + 明写没动手 → 落到 redoable 判",
       v(prev_running=True, is_write=True, hint=False, redoable=True), (False, ""))
    ck("running + 不可重做", v(prev_running=True, redoable=False), (True, "not_redoable"))
    ck("running + 可重做（只读步）", v(prev_running=True, redoable=True), (False, ""))

    # 4 都没有：放行
    ck("什么都没有", v(), (False, ""))

    # 5 优先级：prev_failed 先于 danger
    ck("prev_failed 与 danger 同时成立时走 prev_failed",
       v(prev_failed=True, hint=True, resume=True, danger=True), (True, "prev_failed"))

    total = 12
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d 项不符" % len(fails))
        return 1
    print("PASS %d/%d" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
