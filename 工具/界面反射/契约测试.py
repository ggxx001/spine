# -*- coding: utf-8 -*-
# 用途：回执契约测试——对 40 个动词逐个跑 dry/只读调用，校验 JSON 回执的 api_version/verb/必填字段；
#       再跑 5+1 个负例，断言校验入口（回执.py）返回非 0 并指出字段名。真点击/打字/滚动一律不发生。
"""脊髓回执契约测试。

用法:
  python 契约测试.py                     # 40 动词 + 负例，全过退出码 0
  python 契约测试.py --only status,see   # 只跑指定动词（调试用）
  python 契约测试.py --no-run            # 跳过 40 动词，只跑不变量+负例
  python 契约测试.py --schema <path>     # 用临时 schema 校验（验证「改 schema 后指出哪些动词不匹配」）

约束：
- 本文件不 import uiautomation/comtypes/脊髓统；动词一律用 subprocess 调 脊髓统.py。
- 动作动词全部带 --dry；只读动词不带动作参数；窗口名用不存在的 __schema_probe__ 触发 refused。
- 环境固定 SPINE_EVIDENCE=0（不落失败证据包）、SPINE_OCR_FALLBACK=0（不跑 OCR 兜底）。
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
SPINE = os.path.join(HERE, "脊髓统.py")
# 只用于读源码文本做动词清单对账。SPINE_SRC 可指向临时副本（自测「改源码能不能被抓到」），
# 默认就是在跑的 脊髓统.py；绝不 import 它——会拉起 uiautomation/comtypes。
SPINE_SRC = os.environ.get("SPINE_SRC") or SPINE
CHECKER = os.path.join(HERE, "回执.py")
sys.path.insert(0, HERE)

import 子进程_无窗 as 子进程  # noqa: E402  测试侧统一子进程助手（CREATE_NO_WINDOW，不闪窗）
import 指标  # noqa: E402  轻量模块（不拉起 uiautomation）
import 回执  # noqa: E402

PROBE = "__schema_probe__"
VERB_ARGS = {
    "status": [],
    "see": ["--window", PROBE],
    "windows": [],
    "find": ["--name", PROBE, "--window", PROBE, "--deadline-ms", "300"],
    "act": ["--name", PROBE, "--window", PROBE, "--dry"],
    "click": ["--x", "100", "--y", "100", "--window", PROBE, "--dry"],
    "rclick": ["--x", "100", "--y", "100", "--window", PROBE, "--dry"],
    "dbl": ["--x", "100", "--y", "100", "--window", PROBE, "--dry"],
    "hover": ["--x", "100", "--y", "100", "--window", PROBE, "--dry"],
    "drag": ["--from", "100,100", "--to", "200,200", "--window", PROBE, "--dry"],
    "type": ["--text", "x", "--window", PROBE, "--dry"],
    "key": ["--keys", "{ESC}", "--window", PROBE, "--dry"],
    "scroll": ["--dir", "down", "--window", PROBE, "--dry"],
    "settext": ["--window", PROBE],
    "text": ["--window", PROBE],
    "verify": ["--window", PROBE, "--text", "x"],
    "wait": ["--stable"],
    "observe": ["--seconds", "0"],
    "elements": ["--window", PROBE, "--timeout-ms", "800"],
    "icons": ["--tag", PROBE, "--want", "1"],
    "learn": ["--tag", PROBE, "--index", "1", "--dry"],
    "popups": [],
    "plan": [],
    "ops": ["--steps", '[{"verb": "status"}]'],
    "sheet": ["--window", PROBE],
    "macro": ["--name", PROBE, "--dry"],
    "arc": ["--name", PROBE, "--dry"],
    "go": ["--page", PROBE],
    "msg": [],
    "ledger": [],
    "gate": [],
    "selfcheck": ["--window", PROBE],
    "lessons": [],
    "vitals": [],
    "models": [],
    "region": [],
    "preflight": [],
    "focus": [],
    "record": [],
    "menu": ["--window", PROBE, "--path", "文件/退出", "--dry"],
    "task": ["status", "--task", PROBE],
    # 2026-12-08（e4bdc0d8）：ps 早就实现了但清单漏了；--receipt 是它走统一回执的开关
    # （不带它 ps 仍回裸数组，那是它给 ps_rows 的既有形态，不能破）。
    "ps": ["--receipt"],
    # sense 默认读服务，服务不在时退只读 ring；--since 0 = 从头读保留窗口。
    "sense": ["--since", "0"],
    # 2026-12-09（1b13efe7）：lease 只读探针——list 不动键鼠、不建租约，跑十遍也不改变机器状态。
    "lease": ["--op", "list"],
    # 2026-12-12（节点 1a12a1ca）：mem 进清单（与 指标.VERBS / _VERB_TABLE quick=True / schema 对齐）。
    # 只读探针：--stats 不建任务、不落盘，任务 id 不存在也回 ok:true（records=0）。
    "mem": ["--task", "contract-mem-probe", "--stats"],
}

# 负例：每条必须被 回执.py 抓住（非 0 + 字段名）；控制组默认模式必须放行。
NEGATIVES = [
    ("删必填字段 state", {"state": None}, [], "state", True),
    ("改字段类型 ok=str", {"ok": "true"}, [], "ok", True),
    ("漏 verb", {"verb": None}, [], "verb", True),
    ("版本缺失 api_version", {"api_version": None}, [], "api_version", True),
    ("多余字段 strict 模式", {"zzz_extra": 1}, ["--strict"], "zzz_extra", True),
    ("多余字段 默认模式（控制组）", {"zzz_extra": 1}, [], None, False),
    ("版本值漂移", {"api_version": "spine-receipt/2"}, [], "api_version", True),
    # C1：契约身份两字段必须同值；只漂 contract 也要点名 contract，不能只靠人眼。
    ("contract 版本漂移", {"contract": "spine-receipt/0-drift"}, [], "contract", True),
]


def _fixture(api_version, contract=None):
    return {
        "api_version": api_version, "verb": "status", "contract": contract or api_version,
        "state": "ok", "layer": "verb", "ok": True, "why": "fixture", "ms": 1,
    }


def _apply(base, patch):
    d = dict(base)
    for k, v in patch.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    return d


def _child_env(extra=None):
    env = os.environ.copy()
    env.update({"SPINE_EVIDENCE": "0", "SPINE_OCR_FALLBACK": "0",
                "PYTHONIOENCODING": "utf-8"})
    env.pop("SPINE_SCHEMA_CHECK", None)
    if extra:
        env.update(extra)
    return env


def _last_json_obj(text):
    for line in reversed((text or "").splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return json.loads(s)
            except Exception:
                continue
    return None


def run_verb(verb, args, timeout=90):
    t0 = time.time()
    try:
        # 2026-12-12（fix-batch1 C3）：走 子进程_无窗 —— 40+ 动词逐个起进程，不能闪黑框。
        r = 子进程.跑([sys.executable, SPINE, verb] + list(args),
                     env=_child_env(), cwd=BASE, timeout=timeout)
        out, rc = (r.stdout or ""), r.returncode
        err = (r.stderr or "")
    except subprocess.TimeoutExpired:
        return {"verb": verb, "rc": None, "timeout": timeout, "parsed": None,
                "ms": int((time.time() - t0) * 1000), "stdout": "", "stderr": "", "timed_out": True}
    rec = _last_json_obj(out)
    return {"verb": verb, "rc": rc, "parsed": rec, "ms": int((time.time() - t0) * 1000),
            "stdout": out[-400:], "stderr": err[-200:], "timed_out": False}


def check_receipt(verb, run, schema):
    """用 schema 校验一份回执；返回该动词的结果行（ok/missing/extra/errors）。"""
    row = {"verb": verb, "rc": run["rc"], "ms": run["ms"], "ok": False,
           "missing": [], "extra": [], "errors": [], "api_version": None,
           "receipt_verb": None, "state": None, "timed_out": run.get("timed_out", False)}
    rec = run.get("parsed")
    if not isinstance(rec, dict):
        row["errors"].append({"field": None, "error": "no_json_receipt"})
        return row
    row["api_version"] = rec.get("api_version")
    row["receipt_verb"] = rec.get("verb")
    row["state"] = rec.get("state")
    errs = 回执.validate(rec, schema)
    # C1：显式比对契约身份——回执里 contract 必须与 schema 的 contract 同值，
    # 否则「升 schema 后回执同时写着两个版本」这类漂移只能靠人眼。
    _want_contract = schema.get("contract") or schema.get("api_version")
    if _want_contract and rec.get("contract") != _want_contract \
            and not any(e.get("field") == "contract" for e in errs):
        errs.append({"field": "contract", "error": "contract_mismatch",
                     "expected": _want_contract, "got": rec.get("contract")})
    row["errors"] = errs
    row["missing"] = sorted({e["field"] for e in errs
                             if e.get("error") == "missing_required" and e.get("field")})
    known = set((schema.get("fields") or {}).keys())
    row["extra"] = sorted(k for k in rec if k not in known)
    if rec.get("verb") != verb:
        row["errors"].append({"field": "verb", "error": "verb_mismatch",
                              "expected": verb, "got": rec.get("verb")})
    if not errs and rec.get("verb") == verb:
        row["ok"] = True
    return row


def run_negatives(schema_path, schema):
    api = schema["api_version"]
    rows = []
    tmp = tempfile.mkdtemp(prefix="spine-contract-")
    ok_all = True
    try:
        for name, patch, extra_cli, want_field, want_caught in NEGATIVES:
            rec = _apply(_fixture(api, schema.get("contract") or api), patch)
            f = os.path.join(tmp, "neg-%d.json" % len(rows))
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False)
            cmd = [sys.executable, CHECKER, "--check", f, "--schema", schema_path] + list(extra_cli)
            r = 子进程.跑(cmd, env=_child_env(), cwd=BASE, timeout=60)
            out = _last_json_obj(r.stdout or "") or {}
            fields = out.get("fields") or []
            caught = (r.returncode != 0) if want_caught else (r.returncode == 0)
            field_hit = (want_field is None) or (want_field in fields)
            good = bool(caught and field_hit)
            ok_all = ok_all and good
            rows.append({"case": name, "rc": r.returncode, "fields": fields,
                         "want_field": want_field, "caught": caught, "ok": good,
                         "errors": out.get("errors")})
    finally:
        for n in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, n))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
    return ok_all, rows


def _verbs_quick_from_source(path=None):
    """从 脊髓统.py 源码抠出 _VERBS_QUICK 的列表字面量（正则，不 import）。
    找不到返回 None，由调用方判红——不静默当成空清单。"""
    path = path or SPINE_SRC
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError:
        return None
    m = re.search(r"^_VERBS_QUICK\s*=\s*\[(.*?)\]", src, re.S | re.M)
    if m and not m.group(1).strip().startswith("v for"):
        return re.findall(r'"([a-z0-9_]+)"', m.group(1))
    # 2026-12-12（节点 1a12a1ca）：_VERBS_QUICK 已改成派生式
    #   _VERBS_QUICK = [v for v, s in _VERB_TABLE.items() if s.get("quick")]
    # 旧正则只会从方括号里刮到 "quick" 这个词（源码=1，判红是量法滞后，不是清单不一致）。
    # 认派生式：按 _VERB_TABLE 的表序数 quick=True 的条目——数的还是那份表，口径没放宽。
    tb = re.search(r"^_VERB_TABLE\s*=\s*\{(.*?)^\}", src, re.S | re.M)
    if not tb:
        return None
    body = tb.group(1)
    out = []
    for mm in re.finditer(r'^\s*"([a-z0-9_]+)"\s*:\s*\{', body, re.M):
        line_end = body.find("\n", mm.end())
        seg = body[mm.end():line_end if line_end > 0 else len(body)]
        if re.search(r'"quick"\s*:\s*True', seg):
            out.append(mm.group(1))
    return out or None


def _verbs_quick_runtime(path=None):
    """运行时取 `脊髓统._VERBS_QUICK`：模块级常量 + 顶层 def 装进隔离命名空间，再求值右侧表达式。

    2026-12-12（repair-b1 C3）：以前是「读源码正则抠列表字面量」，实现一侧换写法（推导式 /
    sorted / 常量拼接 / 从 能力表 派生）就量不到、假红。现在量的是**派生链本身**：
      · 模块级 Assign 用 literal_eval 装进 ns（`_VERB_TABLE = {...}` 这类表进得去）；
      · 顶层无装饰器 def 只 compile+exec **定义**，函数体不跑（`_verbs_where` 这类取表函数就在这儿，
        真跑要到 eval 右侧表达式时才发生）；
      · 最后 eval `_VERBS_QUICK = <expr>` 的右侧，拿到什么算什么。
    不 import 脊髓统.py —— 那会拉起 uiautomation 与服务，契约测试保持轻量。
    """
    path = path or SPINE_SRC
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            src = f.read()
        tree = ast.parse(src)
    except (OSError, SyntaxError):
        return None
    ns = {"__name__": "_contract_verbs_probe", "tuple": tuple, "list": list, "dict": dict,
          "set": set, "frozenset": frozenset, "sorted": sorted, "len": len, "str": str}
    expr = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == "_VERBS_QUICK":
                expr = node.value
                ns.pop(name, None)
                continue
            try:
                ns[name] = ast.literal_eval(node.value)
            except Exception:
                pass
        elif isinstance(node, ast.FunctionDef) and not node.decorator_list:
            try:
                mod = ast.Module(body=[node], type_ignores=[])
                ast.fix_missing_locations(mod)
                exec(compile(mod, "<脊髓统动词探针>", "exec"), ns)
            except Exception:
                pass
    if expr is None:
        return None
    try:
        e = ast.Expression(body=expr)
        ast.fix_missing_locations(e)
        return [str(v) for v in eval(compile(e, "<脊髓统动词探针>", "eval"), ns)]
    except Exception:
        return None


def _verbs_quick_is_literal(path=None):
    """结构性检查（只问形状）：`_VERBS_QUICK` 是不是又手写了一份字面量清单。

    这是源码文本唯一还负责的事——「清单不许抄第二份」这条结构约定，靠 AST 看形状就够，
    不靠抠内容。
    """
    path = path or SPINE_SRC
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id == "_VERBS_QUICK":
            v = node.value
            if isinstance(v, (ast.List, ast.Tuple)) and v.elts and \
                    all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in v.elts):
                return True
            return False
    return None


def invariants(schema):
    rows = []

    def add(name, ok, detail):
        rows.append({"name": name, "ok": bool(ok), "detail": detail})

    add("schema.api_version == schema.contract",
        schema.get("api_version") == schema.get("contract"), schema.get("api_version"))
    add("verbs 清单与 指标.VERBS 一致",
        list(schema.get("verbs") or []) == list(指标.VERBS),
        "schema=%d 指标=%d" % (len(schema.get("verbs") or []), len(指标.VERBS)))
    add("verb 枚举与 verbs 清单一致",
        list((schema.get("fields") or {}).get("verb", {}).get("enum") or []) == list(schema.get("verbs") or []),
        "enum_n=%d" % len((schema.get("fields") or {}).get("verb", {}).get("enum") or []))
    keep = (schema.get("fold") or {}).get("keep") or []
    add("折叠白名单含 api_version", "api_version" in keep, keep[:6])
    add("折叠白名单含 verb", "verb" in keep, keep[:6])
    add("指标.receipt_api_version() 与 schema 一致",
        str(指标.receipt_api_version()) == str(schema.get("api_version")),
        str(指标.receipt_api_version()))
    # m1：VERB_ARGS 是第二份动词清单，必须与 schema.verbs 对账——缺一个/多一个都红。
    _schema_verbs = set(schema.get("verbs") or [])
    add("VERB_ARGS 与 schema.verbs 一一对应",
        set(VERB_ARGS) == _schema_verbs,
        "schema有测试缺=%s 测试有多=%s"
        % (sorted(_schema_verbs - set(VERB_ARGS)), sorted(set(VERB_ARGS) - _schema_verbs)))
    # m5：脊髓统.py 的 _VERBS_QUICK 是第四份手写清单。契约测试必须自己读源码对账，
    # 不能只靠 _测试_指标 那条路——否则「改源码漏改 schema / 改 schema 漏改源码」两边都瞎。
    # 2026-12-12（repair-b1 C3）：量法改成**运行时求值**（见 _verbs_quick_runtime）。
    # 集合比对而不是同序比对：实现排序一下不该红（契约是「同一批动词」）。
    _quick = _verbs_quick_runtime()
    _schema_verbs_list = list(schema.get("verbs") or [])
    if _quick is None:
        add("脊髓统._VERBS_QUICK 与 schema.verbs 一一对应", False,
            "求值不到 _VERBS_QUICK（%s）" % SPINE_SRC)
    else:
        _miss_q = [v for v in _schema_verbs_list if v not in _quick]
        _extra_q = [v for v in _quick if v not in _schema_verbs_list]
        add("脊髓统._VERBS_QUICK 与 schema.verbs 一一对应",
            set(_quick) == set(_schema_verbs_list) and len(_quick) == len(_schema_verbs_list),
            "schema=%d 源码=%d schema有源码缺=%s 源码有schema缺=%s%s"
            % (len(_schema_verbs_list), len(_quick), _miss_q, _extra_q,
               "" if _quick == _schema_verbs_list else "（顺序不同，按集合比不红）"))
    _quick_lit = _verbs_quick_is_literal()
    add("脊髓统._VERBS_QUICK 不是手写的第二份字面量", _quick_lit is False,
        "form=%s（literal=源码里又抄了一遍清单；derived=从 _VERB_TABLE/能力表 派生）"
        % ("literal" if _quick_lit else ("derived" if _quick_lit is False else "读不到")))
    # m2：版本号只允许在顶层 api_version 写一份；字段里再写 const 就是第二份。
    _av_spec = (schema.get("fields") or {}).get("api_version") or {}
    add("fields.api_version 不再写第二份版本（无 const）",
        "const" not in _av_spec, sorted(_av_spec.keys())[:6])
    _sp = 回执.schema_problems(schema)
    add("schema 自身一致（schema_problems 为空）", not _sp, _sp)
    # m2 负例：半改版本（顶层改了、字段里留着旧 const）必须被 schema_problems 抓到。
    _half = json.loads(json.dumps(schema, ensure_ascii=False))
    _half.setdefault("fields", {}).setdefault("api_version", {})["const"] = "spine-receipt/0-half"
    _half_probs = 回执.schema_problems(_half)
    add("半改 schema（顶层与 fields.const 分叉）必须被抓",
        bool(_half_probs) and any(p.get("at") == "fields.api_version.const" for p in _half_probs),
        _half_probs)
    return rows


def main(argv):
    args = list(argv)
    schema_path = None
    if "--schema" in args:
        i = args.index("--schema")
        if i + 1 >= len(args):
            print("--schema 需要路径", file=sys.stderr)
            return 2
        schema_path = os.path.abspath(args[i + 1])
        args = args[:i] + args[i + 2:]
    schema = 回执.load_schema(schema_path)
    schema_file = schema_path or 回执.schema_path()
    only = None
    for a in args:
        if a.startswith("--only="):
            only = [x.strip() for x in a.split("=", 1)[1].split(",") if x.strip()]
    if "--only" in args:
        i = args.index("--only")
        if i + 1 < len(args):
            only = [x.strip() for x in args[i + 1].split(",") if x.strip()]
    no_run = "--no-run" in args

    started = time.time()
    rows = []
    if not no_run:
        verbs = VERB_ARGS.keys() if not only else [v for v in VERB_ARGS if v in only]
        for v in verbs:
            run = run_verb(v, VERB_ARGS[v], timeout=90 if v != "selfcheck" else 180)
            rows.append(check_receipt(v, run, schema))

    neg_ok, neg_rows = run_negatives(schema_file, schema)
    inv = invariants(schema)

    # 默认关闭 / 显式开启：status 跑两次，后者不得报 schema_error
    check_row = None
    if not no_run and (not only or "status" in only):
        run_on = run_verb("status", [])
        r2 = 子进程.跑([sys.executable, SPINE, "status"],
                     env=_child_env({"SPINE_SCHEMA_CHECK": "1"}), cwd=BASE, timeout=90)
        rec2 = _last_json_obj(r2.stdout or "") or {}
        check_row = {"ok": not rec2.get("schema_error") and bool(rec2.get("api_version")),
                     "schema_error": rec2.get("schema_error"),
                     "api_version": rec2.get("api_version"), "rc": r2.returncode}

    passed = sum(1 for r in rows if r["ok"])
    failed = [r for r in rows if not r["ok"]]
    out = {
        "ok": bool(rows and not failed and neg_ok and all(x["ok"] for x in inv)
                   and (check_row is None or check_row["ok"])),
        "schema": os.path.abspath(schema_file),
        "api_version": schema.get("api_version"),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "wall_ms": int((time.time() - started) * 1000),
        "verbs_n": len(rows),
        "passed": passed,
        "failed_n": len(failed),
        "verbs": rows,
        "negatives": {"ok": neg_ok, "cases": neg_rows},
        "invariants": inv,
        "schema_check_on": check_row,
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
