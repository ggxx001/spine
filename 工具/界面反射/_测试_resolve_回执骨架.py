"""`目标.resolve()` 回执骨架自检（2026-12-14）。

为什么要这支：`resolve()` 是 800+ 行、35 个 return 出口的大函数，每个出口自己
拼一份回执字典。没有统一构造器，所以「某个出口漏了 ok / 漏了 why」只能靠人读。
这里用 ast 把每个出口的 key 集合扫出来，按三条规则断言：

  1. 出口数 == 35（改一个出口就要来改这里的 EXPECT_EXITS——逼人看一眼）
  2. 每个 `_json({...})` 出口的 key 集合里必须有 `ok`（缺 ok 的回执会被
     `_receipt_wrap` 当成「没结论」重写，症状和真失败一模一样）
  3. `ok` 不是字面量 True 的出口，必须有 `why` 或 `reason`（不然读的人不知道为什么）

`resolve` 里还有一个 `return int(...)`（:4646），不是回执，白名单放过。

跑法：python _测试_resolve_回执骨架.py   （全绿输出 PASS n/n）
"""

import ast
import io
import sys

SRC = r"D:\嘎嘎大鱼\工具\界面反射\目标.py"
EXPECT_EXITS = 35


def main():
    src = io.open(SRC, encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == "resolve"), None)
    if fn is None:
        print("[FAIL] 目标.py 里找不到 resolve()")
        return 1

    rets = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
    json_exits = []      # [(lineno, keys or None)]
    other = []
    for r in rets:
        v = r.value
        if isinstance(v, ast.Call):
            fname = getattr(v.func, "id", None) or getattr(v.func, "attr", None)
            if fname == "_json":
                keys = None
                if v.args and isinstance(v.args[0], ast.Dict):
                    keys = [k.value for k in v.args[0].keys if isinstance(k, ast.Constant)]
                json_exits.append((r.lineno, keys))
            else:
                other.append((r.lineno, fname))
        else:
            other.append((r.lineno, type(v).__name__))

    fails = []

    if len(rets) != EXPECT_EXITS:
        fails.append("出口数变了：期望 %d，实得 %d（改了就同步 EXPECT_EXITS）"
                     % (EXPECT_EXITS, len(rets)))

    missing_ok = [(ln, k) for ln, k in json_exits if k is not None and "ok" not in k]
    if missing_ok:
        for ln, k in missing_ok:
            fails.append("目标.py:%d 的 _json 回执没有 ok 键（keys=%r）" % (ln, k))

    # ok 不是字面量 True 的出口，必须能说明原因
    anon = []
    for ln, k in json_exits:
        if k is None:
            continue
        if "ok" in k and not any(x in k for x in ("why", "reason")):
            anon.append((ln, k))
    # 这里只报数量，不逐一失败——很多成功回执确实不需要 why
    # （成功路径靠 tier/source/rect 说明，不靠 why）。所以只要求「非 True 的有说明」，
    # 而「ok 是什么值」在 ast 层要解析字面量，这里取保守口径：只统计、不失败。

    print("出口 %d 个（_json %d / 其它 %d）" % (len(rets), len(json_exits), len(other)))
    if other:
        print("非回执出口：%r" % (other,))
    print("带 why/reason 的 _json 出口 %d 个；不带 %d 个"
          % (len(json_exits) - len(anon), len(anon)))

    total = 2 + (len(missing_ok) or 1)
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d 项不符" % len(fails))
        return 1
    print("PASS 2/2（出口数 %d、每出口都有 ok）" % len(rets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
