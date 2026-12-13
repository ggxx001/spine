# -*- coding: utf-8 -*-
"""_测试_动词属性一致性_20261213.py —— 三处判据对同一批动词的读数与冲突取证（只读，不动键鼠）

issue: flow-danger-verb-lists-divergent
  「这一步会不会改世界 / 危不危险 / 重做安不安全」原本在三处各写一套：
    任务.py  write_of()/danger_of()  + WRITE_KINDS 副本兜底
    序列.py  _before 里的元组 ("type","key","run","gate","drag")
    宏.py    ACT_VERBS（只用来算 risk=write/read）
  本脚本把三处的口径一次算出来，打印互相矛盾的动词行。

用法：
  python _测试_动词属性一致性_20261213.py            # 一致性表 + 计数（自动判 before/after）
  python _测试_动词属性一致性_20261213.py --resume   # 真实任务的续跑判定（只算结论，不执行动作）
  python _测试_动词属性一致性_20261213.py --diff     # 续跑判定 改前/改后 逐条对照

判据来源（改后自动走查表，不再复刻）：
  · 任务.py 有 verb_attrs()  → 用它；没有 → 复刻 write_of()/danger_of()
  · 序列.py 有 verb_attrs()  → 用它；没有 → 复刻 序列.py:2927 的元组
  · 宏.py   有 verb_attrs()  → 用它；没有 → ACT_VERBS 成员判定（宏没有 danger/idempotent 概念）
"""
import ast
import io
import json
import os
import re
import sys

D = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(D))
OUTD = os.path.join(REPO, ".superworker", "issues", "repair", "20261213")
sys.path.insert(0, D)

import 恢复 as R          # noqa: E402
import 任务 as T          # noqa: E402
import 宏 as M            # noqa: E402

try:
    import 序列 as S
except Exception as _e:   # pragma: no cover
    S = None
    print("!! 序列.py 导入失败：%s" % _e)

KINDS = ("write", "danger", "idempotent")
PHASE = "after" if hasattr(T, "verb_attrs") else "before"

# 真实任务（有 progress 且有步状态）：只用来算续跑判定结论，不执行
RESUME_TASKS = ("sq-001913", "v6-acc-states", "hudv6-001210")


# ── 动词全集：三处 + 脊髓统能力表 ────────────────────────────────────────────
def _spinal_verbs():
    src = io.open(os.path.join(D, "脊髓统.py"), encoding="utf-8").read()
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "_VERB_TABLE" for t in node.targets):
            return [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
    return []


def _seq_source():
    return io.open(os.path.join(D, "序列.py"), encoding="utf-8").read()


def _seq_tuple():
    m = re.search(r'norm\["verb"\]\s+in\s+\(([^)]*)\)', _seq_source())
    if not m:
        return []
    return [x.strip().strip("\"'") for x in m.group(1).split(",") if x.strip()]


def _seq_step_types():
    """_run_once 的分派分支（if _v == "click_rel": …）+ 常备 12 个步型。"""
    got = set(re.findall(r'if\s+_?(?:v|verb|kind)\s*==\s*"([a-z0-9_]+)"', _seq_source()))
    got |= {"click_kind", "click_rel", "click", "move", "scroll", "key", "type",
            "gate", "run", "wait", "stable", "expect"}
    return sorted(got)


SEQ_TUPLE = _seq_tuple()


def universe():
    parts = {
        "脊髓统": set(_spinal_verbs()),
        "任务": set(T.WRITE_KINDS) | set(R.READ_KINDS),
        "宏": set(M.ACT_VERBS) | set(M.CALL_VERBS),
        "序列": set(_seq_step_types()),
    }
    u = set()
    for v in parts.values():
        u |= v
    return sorted(u), parts


# ── 三处判定 ────────────────────────────────────────────────────────────────
def attrs_任务(v):
    if hasattr(T, "verb_attrs"):
        return dict(T.verb_attrs(v))
    st = {v: {}}
    return {"write": bool(T.write_of(st)), "danger": bool(T.danger_of(st)),
            "idempotent": None}


def attrs_序列(v):
    if S is not None and hasattr(S, "verb_attrs"):
        return dict(S.verb_attrs(v))
    st = {v: {}}
    return {"write": bool(T.write_of(st)),          # 序列的 norm 就是 任务.norm_steps 产的
            "danger": bool(T.danger_of(st)),
            "idempotent": (v not in SEQ_TUPLE) if SEQ_TUPLE else None}


def attrs_宏(v):
    if hasattr(M, "verb_attrs"):
        return dict(M.verb_attrs(v))
    return {"write": v in M.ACT_VERBS, "danger": None, "idempotent": None}


def row(v):
    a, b, c = attrs_任务(v), attrs_序列(v), attrs_宏(v)
    conflict, missing = [], []
    for k in KINDS:
        vals = [d.get(k) for d in (a, b, c)]
        present = [x for x in vals if x is not None]
        if len(present) < 3:
            missing.append(k)
        if len(set(present)) > 1:
            conflict.append(k)
    return a, b, c, conflict, missing


def _cell(x):
    return "-" if x is None else ("W" if x else "·")


def table():
    verbs, parts = universe()
    rows = []
    for v in verbs:
        a, b, c, conflict, missing = row(v)
        rows.append({"verb": v, "任务": a, "序列": b, "宏": c,
                     "冲突属性": conflict, "缺口径属性": missing})
    bad = [r for r in rows if r["冲突属性"]]
    miss = [r for r in rows if r["缺口径属性"]]

    print("动词全集 %d 个（脊髓统 %d ｜ 任务 %d ｜ 宏 %d ｜ 序列 %d）  phase=%s"
          % (len(verbs), len(parts["脊髓统"]), len(parts["任务"]),
             len(parts["宏"]), len(parts["序列"]), PHASE))
    print("列义：write / danger / idempotent   W=真 ·=假 -=该处没这个口径")
    print("%-14s %-9s %-9s %-9s %-9s  %s" % ("动词", "任务", "序列", "宏", "冲突", "缺口径"))
    for r in rows:
        if not r["冲突属性"] and not r["缺口径属性"]:
            continue
        cells = " ".join("%s/%s/%s" % (_cell(r[k]["write"]), _cell(r[k]["danger"]),
                                       _cell(r[k]["idempotent"])) for k in ("任务", "序列", "宏"))
        print("%-14s %s  %-16s %s" % (r["verb"], cells,
                                      ",".join(r["冲突属性"]) or "-",
                                      ",".join(r["缺口径属性"]) or "-"))
    print("—— 值冲突（同一属性两处给出不同布尔）：%d 行；口径缺失（有的地方没这个概念）：%d 行；合计 %d 行"
          % (len(bad), len(miss), len({r["verb"] for r in bad + miss})))
    _dump("verb-consistency-%s.json" % PHASE,
          {"phase": PHASE, "n_verbs": len(verbs), "n_conflict": len(bad),
           "n_missing": len(miss), "rows": rows,
           "seq_tuple": list(SEQ_TUPLE), "parts": {k: sorted(v) for k, v in parts.items()}})
    return len(bad), len(miss)


# ── 续跑判定（只看结论，不执行）────────────────────────────────────────────
def _redoable(v):
    if S is not None and hasattr(S, "step_redoable"):
        return bool(S.step_redoable(v))
    return v not in SEQ_TUPLE


def judge(prev, verb, write, danger, hint, confirmed=False):
    """复刻 序列.py:2876-2931 的决定顺序（改后只把 2927 那行换成 step_redoable）。"""
    if prev == "human_required" and not confirmed:
        return "交人", "human_required：无确认凭证"
    if prev == "failed" and write and not (hint is False or hint is None):
        return "交人", "上轮 failed 的写步：续跑一律交人"
    if danger and not confirmed:
        return "交人", "危险步：续跑路径不自动执行"
    if prev == "running":
        if write and hint is True:
            return "交人", "上轮已动手（真源写不进账）"
        if write and hint is None:
            return "交人", "上轮状态不明（无落盘证据）"
        if not _redoable(verb):
            return "交人", "被杀在步中间且不可重做（verb=%s）" % verb
        return "放行", "被杀在步中间但可重做（verb=%s）" % verb
    return "放行", "未执行/非 running"


def _step_of(st):
    s = st.get("step")
    if isinstance(s, dict):
        return s
    return {k: v for k, v in st.items()
            if k not in ("i", "verb", "idem_key", "danger", "write", "status",
                         "status_at", "status_why", "executed")}


def resume():
    out = {}
    for name in RESUME_TASKS:
        p = os.path.join(REPO, "运行", "任务", name, "task.json")
        if not os.path.exists(p):
            print("!! 缺 %s，跳过" % p)
            continue
        tj = json.load(io.open(p, encoding="utf-8"))
        rows = []
        print("==== 任务 %s（真源 %s）====" % (name, p))
        for idx, st in enumerate(tj.get("steps") or [], 1):
            step = _step_of(st)
            verb = st.get("verb") or (T.step_kind(step) if step else "")
            write = bool(T.write_of(step)) if step else bool(st.get("write"))
            danger = bool(T.danger_of(step)) if step else bool(st.get("danger"))
            prev = str(st.get("status") or "")
            try:
                hint = S._step_executed_evidence(name, idx) if S else None
            except Exception:
                hint = None
            verdict, why = judge(prev, verb, write, danger, hint)
            print("  步%d verb=%-10s write=%-5s danger=%-5s prev=%-14s hint=%-5s → %s（%s）"
                  % (idx, verb, write, danger, prev or "(无)", hint, verdict, why))
            rows.append({"i": idx, "verb": verb, "write": write, "danger": danger,
                         "prev": prev, "hint": hint, "verdict": verdict, "why": why})
        out[name] = rows
    _dump("resume-%s.json" % PHASE, {"phase": PHASE, "tasks": out})
    return out


def diff():
    a = json.load(io.open(os.path.join(OUTD, "resume-before.json"), encoding="utf-8"))["tasks"]
    b = json.load(io.open(os.path.join(OUTD, "resume-after.json"), encoding="utf-8"))["tasks"]
    n = same = 0
    for name in sorted(set(a) | set(b)):
        for ra, rb in zip(a.get(name) or [], b.get(name) or []):
            n += 1
            ok = ra["verdict"] == rb["verdict"]
            same += ok
            print("%s 步%d %-10s 改前=%-4s 改后=%-4s %s"
                  % (name, ra["i"], ra["verb"], ra["verdict"], rb["verdict"],
                     "一致" if ok else "★变了：%s → %s" % (ra["why"], rb["why"])))
    print("—— 续跑判定逐条对照：%d 条，一致 %d 条，变化 %d 条" % (n, same, n - same))
    return n, same


def _dump(fn, obj):
    try:
        os.makedirs(OUTD, exist_ok=True)
        with io.open(os.path.join(OUTD, fn), "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, indent=1))
        print("→ 读数落盘 %s" % os.path.join(OUTD, fn))
    except Exception as e:
        print("!! 落盘失败 %s：%s" % (fn, e))


def main(argv):
    if "--resume" in argv:
        resume()
        return 0
    if "--diff" in argv:
        n, same = diff()
        return 0 if n == same else 1
    bad, miss = table()
    return 0 if (bad == 0 and miss == 0) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
