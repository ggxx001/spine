"""resolve() 回执骨架的静态守卫。

判什么（只读源码，不跑 resolve，不碰界面）：
  ① 每个 `_json(...)` 出口的键集里必须有 `ok`（骨架第一键）；
  ② 出口数、各键出现次数，与 `交接\\脊髓-resolve回执骨架.md` 记的数对得上（表变了就报）。
不判什么：
  · 不判运行时形状（那是 `_测试_判据_*.py` 与契约测试的事）；
  · 不判键的语义（`why` 是不是人读得懂，代码判不了）。

为什么要有它：30 个出口是手拼的，加一个出口很容易漏 `ok`；而漏了 `ok` 的回执在
上层会被 `_receipt_wrap` 当成「没结论」重写，症状与真失败一样。
"""
import ast
import collections
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "目标.py")

# 骨架表（与 交接\脊髓-resolve回执骨架.md 同步；改表就改这两个数）
EXPECT_EXITS = 30
EXPECT_COMMON = {"ok": 30, "why": 28, "next": 28, "source": 26, "tier": 26, "ms": 26}


def _keys_of(call):
    keys = []
    for arg in call.args:
        if isinstance(arg, ast.Dict):
            for k in arg.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.append(k.value)
        elif isinstance(arg, ast.Call) and getattr(arg.func, "id", "") == "dict":
            for a in arg.args:
                if isinstance(a, ast.Dict):
                    for k in a.keys:
                        if isinstance(k, ast.Constant) and isinstance(k.value, str):
                            keys.append(k.value)
            for kw in arg.keywords:
                if kw.arg:
                    keys.append(kw.arg)
    for kw in call.keywords:
        if kw.arg:
            keys.append(kw.arg)
    return keys


def collect():
    tree = ast.parse(io.open(TARGET, encoding="utf-8").read())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "resolve")
    rows = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call) \
                and getattr(node.value.func, "id", "") == "_json":
            rows.append((node.lineno, _keys_of(node.value)))
    return rows


def main():
    rows = collect()
    fails = []
    if len(rows) != EXPECT_EXITS:
        fails.append("出口数 %d，骨架表记的是 %d（加了出口就更新表）" % (len(rows), EXPECT_EXITS))
    for ln, ks in rows:
        if "ok" not in ks:
            fails.append(":%-5d 出口没有 ok 键：%s" % (ln, ks))
    cnt = collections.Counter(k for _, ks in rows for k in ks)
    for k, want in EXPECT_COMMON.items():
        got = cnt.get(k, 0)
        if got != want:
            fails.append("键 %-8s 出现 %d 次，骨架表记 %d 次" % (k, got, want))
    print("出口 %d 个，键 %d 种" % (len(rows), len(cnt)))
    if fails:
        print("FAIL %d 项：" % len(fails))
        for f in fails:
            print("  ·", f)
        return 1
    print("PASS：每个出口都有 ok，键频次与骨架表一致")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
