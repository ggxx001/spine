# -*- coding: utf-8 -*-
"""断言（expect）分类与策略单测（2026-11-28.14）。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 恢复

CASES = []


def c(name, got, want):
    CASES.append({"case": name, "pass": got == want, "got": got, "want": want})


def main():
    c("expect 失败归 assertion_failed",
      恢复.classify({"kind": "expect", "why": "expect 不成立：没看到「显示为 99」"}),
      恢复.ASSERTION_FAILED)
    pol = 恢复.retry_policy(恢复.ASSERTION_FAILED, "expect", '{"expect": {"text": "99"}}')
    c("断言失败 0 次重试", pol["auto_retry"], 0)
    c("断言失败要交人", pol["human_required"], True)
    c("断言失败直接 give_up", pol["plan"], ["give_up"])
    # 回归：普通未知仍是 unknown；危险词仍交人
    c("未知仍是 unknown", 恢复.classify({"why": "说不清的情况"}), 恢复.UNKNOWN)
    c("危险词仍 0 重试", 恢复.retry_policy(恢复.NO_EFFECT, "click", "点发布按钮")["auto_retry"], 0)
    ok = sum(1 for x in CASES if x["pass"])
    print(json.dumps({"pass": ok, "total": len(CASES), "cases": CASES}, ensure_ascii=False, indent=1))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
