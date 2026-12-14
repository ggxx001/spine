"""参数的真实类型与默认值——只从 脊髓统.py 的源码里读，不再手写一张名字白名单。

来由：`sense-ability-argtype-guess`（2026-12-14）。`能力表._ARG_TYPE_NUMERIC` 是一张手写
`frozenset`，按**参数名**猜类型、`_arg_default` 把数字一律给 `0` 其余给 `""`；白名单里
`from-to`、`max`、`top`、`ms`、`port` 根本不出现在任何动词的 params 里（死键），而真实类型
与默认值就在每个动词的 `arg("--x", 0)` / `has("--flag")` 调用里。

这里用 AST 扫两件事：
- `arg("--name", <字面量>)` → 默认值；类型由字面量推（int/float/bool/string/null）；
- `has("--flag")` → 布尔开关，默认 `False`。

同一个参数在不同动词给了不同默认（`window` 有 38 处 `''`、5 处 `None`）时取**多数**，
并把分歧记进 `conflicts`，不悄悄挑一个。

只读源码，不 import 脊髓统（CLI 热路径不能被 ast 解析拖慢到每次调用；调用方缓存即可）。
"""

import ast
import io

TYPE_OF = (
    (bool, "bool"),
    (int, "int"),
    (float, "float"),
    (str, "string"),
)


def _type_default(value):
    if value is None:
        return "null", None
    for py_t, name in TYPE_OF:
        if isinstance(value, py_t):
            return name, value
    return "string", ""


def table(path):
    """返回 (表, 冲突)。

    表: {name: {"type": "int|float|bool|string|null", "default": <py 值>}}
    冲突: {name: [(默认值 repr, 出现次数), ...]}（只收出现 >1 种默认的）
    """
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    votes = {}      # name -> {repr(default): [type, default, count]}
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        fn = n.func
        nm = getattr(fn, "id", None) or getattr(fn, "attr", None)
        if nm not in ("arg", "has"):
            continue
        if not n.args or not isinstance(n.args[0], ast.Constant) or not isinstance(n.args[0].value, str):
            continue
        key = n.args[0].value.lstrip("-")
        if not key:
            continue
        if nm == "has":
            typ, val = "bool", False
        else:
            if len(n.args) < 2:
                typ, val = "null", None
            else:
                try:
                    val = ast.literal_eval(n.args[1])
                except Exception:
                    continue          # 表达式默认（arg("--x", 某变量)）不猜
                typ, val = _type_default(val)
        slot = votes.setdefault(key, {})
        rec = slot.setdefault(repr(val), [typ, val, 0])
        rec[2] += 1

    out, conflicts = {}, {}
    for key, slot in votes.items():
        ranked = sorted(slot.values(), key=lambda r: -r[2])
        typ, val, _cnt = ranked[0]
        out[key] = {"type": typ, "default": val}
        if len(ranked) > 1:
            conflicts[key] = [(r[0], r[2]) for r in ranked]
    return out, conflicts
