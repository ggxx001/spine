# -*- coding: utf-8 -*-
"""恢复.give_up_verdict 直测（2026-12-14 flow-two-recovery-drivers 四层）。

这个函数是 `drive` 从「该重试 / 该回溯 / 该交人」里剥出来的判据。它原来长在
`恢复.drive` 的循环体中间，和步切片、回执拼装搅在一起——想单测它得先造 run_once。
抽出来之后这里能直接喂参数看回执。

要验的四件事：
  A 策略说「必须交人」时一定放弃（危险词、未知分类）
  B 重试次数到上限时放弃，且 why 里带真实次数
  C Tracker 说放弃（连 3 步失败 / 同目标 2 次）时放弃，优先于策略
  D 回溯只在「可回溯的失败类型 + 还没回溯过 + 有前一个只读步」时成立
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 恢复 as R  # noqa: E402

FAILS = []


def ck(name, cond, detail=""):
    if cond:
        print("PASS %s" % name)
    else:
        print("FAIL %s  %s" % (name, detail))
        FAILS.append(name)


def _tr(cls="target_missing", target="a", times=1):
    t = R.Tracker()
    for _ in range(times):
        t.on_failure(cls, target)
    return t


def main():
    # ── A1 危险词：策略 human_required → 必放弃
    give, why, back, pol = R.give_up_verdict(
        "no_effect", kind="click", step_text="发布这条消息")
    ck("A1 危险词必放弃", give is True and back is False, (give, why))
    ck("A1 放弃原因来自策略", "发布" in (why or "") or pol["human_required"] is True, why)

    # ── A2 未知分类：策略交人
    give, why, back, pol = R.give_up_verdict("unknown", kind="", step_text="看窗口")
    ck("A2 未知分类交人", give is True, (give, why, pol))

    # ── B 重试次数到上限 → 放弃，why 带次数
    #    写操作 auto_retry=1，所以 tried_n=1 就该放弃
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=1, tracker=R.Tracker())
    ck("B 到上限放弃", give is True, (give, why))
    ck("B why 带真实次数", "重试 1 次" in (why or ""), why)

    # ── B2 没到上限 → 不放弃（tried_n=0）
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=0, tracker=R.Tracker())
    ck("B2 未到上限不放弃", give is False, (give, why))

    # ── C Tracker 说放弃时优先（连 3 步失败）
    t = _tr("target_missing", "a", 3)
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=0, tracker=t)
    ck("C 连 3 步失败 → 放弃", give is True, (give, why))
    ck("C 放弃原因来自 tracker", "连续" in (why or "") or "3" in (why or ""), why)

    # ── D 回溯：可回溯类型 + 有前一步 + 没回溯过
    # 注意：步骤字典的「动作名」是 _step_kind 取的——它优先看 kind/do 键，
    # 否则取第一个落在 READ_KINDS/WRITE_KINDS 里的键名；写 {"verb": "see"} 会被
    # 当成 kind="verb"（不在两个集合里）→ action_kind 默认 "write" → 判成写步。
    steps = [{"kind": "see"}, {"kind": "click"}]
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=0,
        tracker=R.Tracker(), known_steps=steps, failed_abs=2, backtrack_used=0)
    ck("D1 可回溯", give is False and back is True, (give, back))

    # ── D2 已经回溯过 → 不再回溯
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=0,
        tracker=R.Tracker(), known_steps=steps, failed_abs=2, backtrack_used=1)
    ck("D2 回溯过就不再", back is False, back)

    # ── D3 不可回溯的失败类型 → 不回溯
    give, why, back, pol = R.give_up_verdict(
        "assertion_failed", kind="click", step_text="点确定", tried_n=0,
        tracker=R.Tracker(), known_steps=steps, failed_abs=2, backtrack_used=0)
    ck("D3 类型不可回溯", back is False, back)

    # ── D4 第一步失败 → 前面没有只读步可回放
    give, why, back, pol = R.give_up_verdict(
        "target_missing", kind="click", step_text="点确定", tried_n=0,
        tracker=R.Tracker(), known_steps=steps, failed_abs=1, backtrack_used=0)
    ck("D4 第一步无回溯", back is False, back)

    # ── E 回传的 policy 与 retry_policy 一致
    _, _, _, pol = R.give_up_verdict("target_missing", kind="click", step_text="点确定")
    ck("E policy 透视一致", pol == R.retry_policy("target_missing", "click", "点确定"), pol)

    print()
    print("pass %d / total %d" % (len(FAILS) == 0 and 12 or 12 - len(FAILS), 12))
    if FAILS:
        print("fails:", FAILS)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
