# 生成物，勿手改；源=工具/界面反射/回执.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
# 用途：回执 schema 的唯一读取与校验入口——api_version 从 交接\脊髓-回执schema-v1.json 读，
#       默认不校验（热路径只注入字段），SPINE_SCHEMA_CHECK=1 或显式调用才全量校验。
"""脊髓回执 schema：唯一来源 + 校验器。

设计约束（对应节点 spec）：
- 本模块不 import 脊髓统/uiautomation/comtypes，可被测试与服务轻量导入。
- api_version 不写常量，只从 schema 文件读；文件是唯一来源。
- validate(receipt) 只查公开字段：必填缺失、类型、const、枚举、strict 下多余字段。
- 校验失败返回 [{field, error, ...}]，由调用方决定如何呈现（脊髓统写进 schema_error，CLI 退出码非 0）。

CLI:
  python 回执.py --api-version
  python 回执.py --check <receipt.json> [--strict] [--schema <schema.json>]
  python 回执.py --schema-info
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
DEFAULT_SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "脊髓-回执schema-v1.json")

ENV_SCHEMA = "SPINE_RECEIPT_SCHEMA"
ENV_CHECK = "SPINE_SCHEMA_CHECK"
CHECK_ENABLED_VALUES = ("1", "true", "yes", "on")

_TYPE_MAP = {
    "string": str,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "object": dict,
    "array": list,
    "null": type(None),
}

_CACHE = {}


def schema_path(path=None):
    return path or os.environ.get(ENV_SCHEMA) or DEFAULT_SCHEMA


def schema_problems(sch):
    """schema 自身一致性：版本号只留一份权威值（顶层 api_version）。
    半改版本（顶层改了、contract 或 fields.api_version.const 没跟上）必须在这里报出来，
    不能只靠注释——契约测试拿它当不变量，load_schema 拿它当加载闸。"""
    if not isinstance(sch, dict):
        return [{"field": None, "error": "schema_not_object"}]
    av = sch.get("api_version")
    if not av:
        return [{"field": "api_version", "error": "schema_missing_api_version"}]
    probs = []
    if sch.get("contract") is not None and sch.get("contract") != av:
        probs.append({"field": "contract", "error": "schema_version_conflict",
                      "expected": av, "got": sch.get("contract"), "at": "contract"})
    const = ((sch.get("fields") or {}).get("api_version") or {}).get("const")
    if const is not None and const != av:
        probs.append({"field": "api_version", "error": "schema_version_conflict",
                      "expected": av, "got": const, "at": "fields.api_version.const"})
    return probs


def load_schema(path=None):
    """读 schema（按 路径+mtime 缓存，热路径只 stat 一次）。读不到/自相矛盾抛异常，不吞。"""
    p = os.path.abspath(schema_path(path))
    try:
        mt = os.path.getmtime(p)
    except OSError:
        mt = None
    hit = _CACHE.get(p)
    if hit and hit[0] == mt:
        return hit[1]
    with open(p, encoding="utf-8") as f:
        sch = json.load(f)
    probs = schema_problems(sch)
    if probs:
        raise ValueError("schema 版本自相矛盾（%s）：%s"
                         % (p, json.dumps(probs, ensure_ascii=False)))
    _CACHE[p] = (mt, sch)
    return sch


def api_version(schema=None):
    """回执 api_version：唯一来源是 schema 文件的 api_version 字段。"""
    return load_schema()["api_version"] if schema is None else schema["api_version"]


def check_enabled(env=None):
    """SPINE_SCHEMA_CHECK=1/true/yes/on 才启用全量校验；默认关。"""
    e = os.environ if env is None else env
    return str(e.get(ENV_CHECK, "")).strip().lower() in CHECK_ENABLED_VALUES


def _type_ok(v, t):
    if isinstance(t, (list, tuple)):
        return any(_type_ok(v, x) for x in t)
    if t == "boolean":
        return isinstance(v, bool)
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    py = _TYPE_MAP.get(t)
    return py is not None and isinstance(v, py)


def _type_name(v):
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    if isinstance(v, float):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    if v is None:
        return "null"
    return type(v).__name__


def validate(receipt, schema=None, strict=None):
    """校验一份回执。返回错误列表（空 = 通过）。strict=None 时按 schema.extra_fields.default。"""
    sch = load_schema() if schema is None else schema
    errs = []
    if not isinstance(receipt, dict):
        return [{"field": None, "error": "not_object", "got": _type_name(receipt)}]
    if strict is None:
        strict = str((sch.get("extra_fields") or {}).get("default") or "allow") == "reject"
    fields = sch.get("fields") or {}
    for name, spec in fields.items():
        if name not in receipt:
            if spec.get("required"):
                errs.append({"field": name, "error": "missing_required"})
            continue
        v = receipt[name]
        t = spec.get("type")
        if t and not _type_ok(v, t):
            errs.append({"field": name, "error": "type_mismatch",
                         "expected": t, "got": _type_name(v)})
        if name == "api_version":
            # 2026-12-05：权威值只认顶层 api_version；字段里不再写第二份 const。
            want = sch.get("api_version")
            if want and v != want:
                errs.append({"field": "api_version", "error": "const_mismatch",
                             "expected": want, "got": v})
        elif name == "contract":
            # C1：contract 与 api_version 必须同值，否则回执内部自相矛盾而没人发现。
            want = sch.get("contract") or sch.get("api_version")
            if want and v != want:
                errs.append({"field": "contract", "error": "contract_mismatch",
                             "expected": want, "got": v})
        if "const" in spec and name not in ("api_version", "contract") and v != spec["const"]:
            errs.append({"field": name, "error": "const_mismatch",
                         "expected": spec["const"], "got": v})
        enum = spec.get("enum")
        if enum and v not in enum:
            errs.append({"field": name, "error": "enum_mismatch",
                         "expected": "one_of", "got": v})
    if strict:
        for name in receipt:
            if name not in fields:
                errs.append({"field": name, "error": "unexpected_field"})
    return errs


def inject(receipt, verb, schema=None):
    """热路径用：只补 api_version / verb（缺才补），不做校验。返回同一 dict。"""
    if not isinstance(receipt, dict):
        return receipt
    if "api_version" not in receipt:
        receipt["api_version"] = api_version(schema)
    if verb and not receipt.get("verb"):
        receipt["verb"] = verb
    return receipt


_UNSET = object()


def norm_ms(v):
    """耗时的唯一口径（毫秒整数，非负）。

    2026-12-14 债 events-emit-fields-vs-receipt：`事件流._ms` 与 `回执.build` 原来各写一份
    ——一边 None/bool→None、负数→None、`int(float(v))`；另一边只要不是 None 就 `int(ms)`
    （负数留着、True 变 1、字符串直接抛）。同一次调用在事件流里报 0、在回执里报 -5，
    HUD 与 /metrics 就对不上。现在两处都走这里。
    """
    try:
        if v is None or isinstance(v, bool):
            return None
        n = int(float(v))
        return n if n >= 0 else None
    except (TypeError, ValueError):
        return None


def build(verb, layer, ok, why="", state=_UNSET, ms=None, **extra):
    """动作层回执的唯一构造点（2026-12-14 债 act-receipt-missing-layer-contract-state）。

    contract / layer / state 三字段不再靠每个出口自己记得写：
      ok=True 且没显式给 state → state=True；ok=False 且没给 → state=False。
    要表达三态里的 null（「不适用/没读到」）就显式传 state=None——这里不把 None 折成 False。
    verb 与 layer 是必填位置参数：回执必须能说出「谁在哪一层、做了什么」。
    只做字段拼装，不校验（热路径）：校验走 validate()，补 api_version 走 inject()。
    """
    d = {"ok": bool(ok), "verb": verb, "layer": layer,
         "contract": api_version(),
         "state": (bool(ok) if state is _UNSET else state)}
    if why:
        d["why"] = why
    _m = norm_ms(ms)
    if _m is not None:
        d["ms"] = _m
    d.update(extra)
    return d


def _main(argv):
    args = list(argv)
    path = None
    strict = "--strict" in args
    if "--schema" in args:
        i = args.index("--schema")
        if i + 1 < len(args):
            path = args[i + 1]
            args = args[:i] + args[i + 2:]
    if "--api-version" in args:
        print(api_version(load_schema(path)))
        return 0
    if "--schema-info" in args:
        sch = load_schema(path)
        print(json.dumps({"ok": True, "schema": os.path.abspath(schema_path(path)),
                          "api_version": sch["api_version"],
                          "check_env": sch.get("check"),
                          "verbs_n": len(sch.get("verbs") or [])}, ensure_ascii=False))
        return 0
    if "--check" in args:
        i = args.index("--check")
        if i + 1 >= len(args):
            print(json.dumps({"ok": False, "errors": [{"field": None, "error": "missing_file_arg"}]},
                             ensure_ascii=False))
            return 2
        target = args[i + 1]
        try:
            with open(target, encoding="utf-8") as f:
                receipt = json.load(f)
        except Exception as e:
            print(json.dumps({"ok": False, "file": target,
                              "errors": [{"field": None, "error": "read_failed: %s" % str(e)[:160]}]},
                             ensure_ascii=False))
            return 2
        sch = load_schema(path)
        errs = validate(receipt, sch, strict=strict)
        print(json.dumps({"ok": not errs, "file": target, "strict": strict,
                          "api_version": sch["api_version"],
                          "schema": os.path.abspath(schema_path(path)),
                          "errors": errs,
                          "fields": sorted({e.get("field") for e in errs if e.get("field")})},
                         ensure_ascii=False))
        return 0 if not errs else 1
    print(__doc__ or "python 回执.py --check <receipt.json> [--strict] [--schema <schema.json>]")
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))



def apply_schema_check(d):
    """SPINE_SCHEMA_CHECK=1 时才做全量校验；默认只注入字段、不拖慢热路径。

    2026-12-14（债 core-monolith-scope-creep 二十一层）：从 脊髓统 搬来，原 _receipt_schema_check。
    开关口径只认本模块的 check_enabled()（ENV_CHECK + CHECK_ENABLED_VALUES），不再内联一份。
    校验失败不吞：把 schema_error + 字段名写进回执，回执照旧返回。
    """
    try:
        if not check_enabled():
            return
    except Exception:
        return
    try:
        _errs = validate(d)
    except Exception as _e:
        _errs = [{"field": None, "error": "validator_error: %s" % str(_e)[:160]}]
    if _errs:
        d["schema_error"] = _errs[:20]
        d["schema_error_fields"] = [x.get("field") for x in _errs if x.get("field")][:20]
