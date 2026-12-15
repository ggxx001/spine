# -*- coding: utf-8 -*-
"""测试_任务簿三态.py

P0 taskbook-false-done-failed-unknown 常驻测试：
- 失败步骤不能被跳过（首/中/末三步各测一遍），done_n 只数成功步骤；
- ok=None / 缺失 不当成功（outcome=unknown），可重试；
- 只有 outcome=done 且回执 rc==0 且 ok is True 才算完成；回执无 rc（含历史回执）
  或 rc 为 None/非整数时补行落 unknown，不推进；老步行（无 step_seq）配老回执仍兼容；
- 回执先落、步行缺时 _backfill_from_receipts 补行且同样遵守三态；
- status/start/list_tasks 的 done_n/next_step/task_state 一致。
输出末行：{"pass":N,"total":M,"fails":[...]}
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import 任务簿 as TB  # noqa: E402

TOTAL = 0
FAILS = []


def check(cond, msg):
    global TOTAL
    TOTAL += 1
    if not cond:
        FAILS.append(msg)


def _make_task(root, tid):
    d = os.path.join(root, tid)
    os.makedirs(d, exist_ok=True)
    plan = {"task_id": tid, "goal": "t",
            "steps": [{"id": "s%d" % i, "verb": "v%d" % i, "args": []} for i in (1, 2, 3)]}
    with open(os.path.join(d, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False)
    return tid


def _stub(behaviors):
    """behaviors: {verb: (rc, rec) 或 list[(rc, rec)] 依次弹出}"""
    import copy
    state = {"left": {k: (list(v) if isinstance(v, list) else [v]) for k, v in behaviors.items()}}

    def run(verb, args):
        q = state["left"].get(verb) or [(0, {"ok": True})]
        rc, rec = q.pop(0) if len(q) > 1 else q[0]
        return rc, copy.deepcopy(rec), {"ms": 1}
    return run


def _rows(tid):
    p = TB.steps_path(tid)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                out.append(json.loads(ln))
    return out


def _fresh():
    d = tempfile.mkdtemp(prefix="taskbook3_")
    return d


def _drop(d):
    try:
        shutil.rmtree(d, ignore_errors=True)
    except Exception:
        pass


def _test_first_fail():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_first")
        s0 = TB.start(tid)
        check(s0["done_n"] == 0 and s0["attempts_n"] == 0 and s0["done"] is False
              and s0["next_step"] == 1 and s0["next_step_id"] == "s1"
              and s0["task_state"] == "planned", "start 初始读数错: %r" % s0)
        run = _stub({"v1": [(1, {"ok": False})]})
        r = TB.step(tid, n=3, run=run)
        check(r["results"] and len(r["results"]) == 1, "首步失败应只跑 1 步: %r" % (r.get("results"),))
        check(r["done_n"] == 0 and r["done"] is False, "首步失败 done_n/done 错: %r" % r)
        check(r["next_step"] == 1 and r["next_step_id"] == "s1", "首步失败应停在 s1: %r" % r)
        check(r["task_state"] == "failed", "首步失败 state 应 failed: %r" % r.get("task_state"))
        st = TB.status(tid)
        check(st["done_n"] == 0 and st["done"] is False and st["next_step"] == 1, "status 首步失败错: %r" % st)
        check(st["attempts_n"] == 1 and len(st["steps"]) == 1, "尝试行数应 1: %r" % st)
        rows = _rows(tid)
        check([x["seq"] for x in rows] == [1] and rows[0]["step_seq"] == 1
              and rows[0]["outcome"] == "failed", "首步失败行形状错: %r" % rows)
        ls = TB.list_tasks()
        t = [x for x in ls["tasks"] if x["task_id"] == tid][0]
        check(t["done_n"] == 0 and t["next_step"] == 1 and t["task_state"] == "failed", "list 首步失败错: %r" % t)
        s1 = TB.start(tid)
        check(s1["done_n"] == 0 and s1["attempts_n"] == 1 and s1["done"] is False
              and s1["next_step"] == 1 and s1["next_step_id"] == "s1"
              and s1["task_state"] == "failed", "start 首步失败读数错: %r" % s1)
        # 重试成功：同一步索引，追加新尝试行，seq 仍连续
        r2 = TB.step(tid, n=1, run=_stub({"v1": [(0, {"ok": True})]}))
        check(r2["done_n"] == 1 and r2["next_step"] == 2 and r2["next_step_id"] == "s2",
              "重试成功后应推进到第2步: %r" % r2)
        rows = _rows(tid)
        check([x["seq"] for x in rows] == [1, 2] and [x["step_seq"] for x in rows] == [1, 1],
              "重试行 seq/step_seq 错: %r" % rows)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_middle_fail():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_mid")
        TB.start(tid)
        run = _stub({"v1": (0, {"ok": True}), "v2": (1, {"ok": False}),
                     "v3": (0, {"ok": True})})
        r = TB.step(tid, n=3, run=run)
        check(len(r["results"]) == 2, "中步失败应只跑 2 步: %r" % (r.get("results"),))
        check(r["done_n"] == 1 and r["done"] is False, "中步失败 done_n/done 错: %r" % r)
        check(r["next_step"] == 2 and r["next_step_id"] == "s2", "中步失败应停在 s2: %r" % r)
        check(r["task_state"] == "failed", "中步失败 state 应 failed: %r" % r.get("task_state"))
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["done"] is False and st["next_step"] == 2, "status 中步失败错: %r" % st)
        rows = _rows(tid)
        check([x["outcome"] for x in rows] == ["done", "failed"], "中步失败行 outcome 错: %r" % rows)
        # 重试 s2 成功并继续 s3
        r2 = TB.step(tid, n=2, run=_stub({"v2": (0, {"ok": True}), "v3": (0, {"ok": True})}))
        check(r2["done_n"] == 3 and r2["done"] is True and r2["next_step"] is None,
              "中步重试后应完成: %r" % r2)
        rows = _rows(tid)
        check([x["outcome"] for x in rows] == ["done", "failed", "done", "done"],
              "中步重试行 outcome 错: %r" % rows)
        check([x["seq"] for x in rows] == [1, 2, 3, 4]
              and [x["step_seq"] for x in rows] == [1, 2, 2, 3], "中步重试行 seq 错: %r" % rows)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_last_fail():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_last")
        TB.start(tid)
        run = _stub({"v1": (0, {"ok": True}), "v2": (0, {"ok": True}),
                     "v3": (1, {"ok": False})})
        r = TB.step(tid, n=3, run=run)
        check(len(r["results"]) == 3, "末步失败应跑 3 步: %r" % (r.get("results"),))
        check(r["done_n"] == 2, "末步失败 done_n 应 2: %r" % r)
        check(r["done"] is False, "末步失败 done 必须 False: %r" % r)
        check(r["next_step"] == 3 and r["next_step_id"] == "s3", "末步失败应停在 s3: %r" % r)
        check(r["task_state"] == "failed", "末步失败 state 应 failed: %r" % r.get("task_state"))
        st = TB.status(tid)
        check(st["done_n"] == 2 and st["done"] is False and st["next_step"] == 3, "status 末步失败错: %r" % st)
        # 再次 step（失败重跑）成功才完成
        r2 = TB.step(tid, n=1, run=_stub({"v3": (0, {"ok": True})}))
        check(r2["done_n"] == 3 and r2["done"] is True, "末步重试后应完成: %r" % r2)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_unknown_ok():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_unknown")
        TB.start(tid)
        # 第2步：ok=None；再试一次：ok 缺失；两次都不能算成功
        r = TB.step(tid, n=3, run=_stub({"v1": (0, {"ok": True}), "v2": (0, {"ok": None})}))
        check(r["done_n"] == 1 and r["done"] is False, "ok=None 不应算完成: %r" % r)
        check(r["next_step"] == 2 and r["task_state"] == "unknown", "ok=None 应停第2步 unknown: %r" % r)
        check(r["results"][-1]["outcome"] == "unknown", "ok=None outcome 应 unknown: %r" % r)
        r2 = TB.step(tid, n=1, run=_stub({"v2": (0, {})}))
        check(r2["done_n"] == 1 and r2["done"] is False, "ok 缺失不应算完成: %r" % r2)
        check(r2["results"][-1]["outcome"] == "unknown", "ok 缺失 outcome 应 unknown: %r" % r2)
        # 回执里确实落了 rc
        recs = []
        with open(TB.receipt_path(tid), encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    recs.append(json.loads(ln))
        check(len(recs) == 3 and recs[1].get("rc") == 0 and recs[1].get("ok") is None,
              "unknown 回执 rc/ok 形状错: %r" % recs[1:])
        # 重试成功
        r3 = TB.step(tid, n=2, run=_stub({"v2": (0, {"ok": True}), "v3": (0, {"ok": True})}))
        check(r3["done_n"] == 3 and r3["done"] is True, "unknown 重试成功应完成: %r" % r3)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_ok_false_or_rc_nonzero():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_rc")
        TB.start(tid)
        r = TB.step(tid, n=1, run=_stub({"v1": (0, {"ok": False})}))
        check(r["done_n"] == 0 and r["done"] is False and r["results"][0]["outcome"] == "failed",
              "rc=0 ok=False 应 failed: %r" % r)
        r = TB.step(tid, n=1, run=_stub({"v1": (2, {"ok": True})}))
        check(r["done_n"] == 0 and r["done"] is False and r["results"][0]["outcome"] == "failed",
              "rc!=0 ok=True 应 failed: %r" % r)
    finally:
        TB.ROOT = old
        _drop(d)


def _write_receipt(tid, seq, step_seq, ok, rc=None, has_rc=True, has_ok=True):
    p = TB.receipt_path(tid)
    rec = {"seq": seq, "task_id": tid, "step_seq": step_seq, "step_id": "s%d" % step_seq,
           "verb": "v%d" % step_seq, "from": "task.step"}
    if has_ok:
        rec["ok"] = ok
    if has_rc:
        rec["rc"] = rc
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _test_backfill():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_back")
        TB.start(tid)
        _write_receipt(tid, 1, 1, False, 1)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 0 and st["done"] is False and st["next_step"] == 1,
              "回执补行失败不应推进: %r" % st)
        rows = _rows(tid)
        check(len(rows) == 1 and rows[0]["outcome"] == "failed" and rows[0].get("recovered") == "receipt",
              "补行失败行形状错: %r" % rows)
        # 再补一条成功回执（重试 s1）→ 推进到第2步
        _write_receipt(tid, 2, 1, True, 0)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["next_step"] == 2, "补行重试成功应推进: %r" % st)
        # ok=None 的成功回执补行→unknown，不推进
        _write_receipt(tid, 3, 2, None, 0)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["done"] is False and st["next_step"] == 2,
              "补行 ok=None 不应推进: %r" % st)
        rows = _rows(tid)
        check(rows[-1]["outcome"] == "unknown", "补行 ok=None outcome 应 unknown: %r" % rows[-1])
        # 老回执（无 rc）ok=False → failed
        _write_receipt(tid, 4, 2, False, None, has_rc=False)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["next_step"] == 2 and st["task_state"] == "failed",
              "补行老回执 ok=False 应 failed: %r" % st)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_backfill_success():
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_back_ok")
        TB.start(tid)
        _write_receipt(tid, 1, 1, True, 0)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["next_step"] == 2 and st["task_state"] == "running",
              "补行成功应推进: %r" % st)
        rows = _rows(tid)
        check(rows and rows[0]["seq"] == 1 and rows[0]["step_seq"] == 1
              and rows[0]["outcome"] == "done", "补行成功行形状错: %r" % rows)
        # 幂等：再 recover 不多补行
        TB.recover(tid, write=True)
        check(len(_rows(tid)) == 1, "recover 应幂等: %r" % _rows(tid))
    finally:
        TB.ROOT = old
        _drop(d)


def _test_backfill_receipt_edges():
    """回执补行的缺证据分支：无 rc / rc=None / rc 非整数 / ok 缺失 都落 unknown 不推进；
    只有 ok is True 且 rc 是整数 0 才 done。"""
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_back_edge")
        TB.start(tid)
        cases = [
            ("无 rc + ok=True", 1, True, None, False, True),
            ("rc=None + ok=True", 2, True, None, True, True),
            ("rc 非整数 + ok=True", 3, True, "0", True, True),
            ("ok 缺失 + rc=0", 4, None, 0, True, False),
        ]
        for msg, seq, ok, rc, has_rc, has_ok in cases:
            _write_receipt(tid, seq, 1, ok, rc, has_rc=has_rc, has_ok=has_ok)
            TB.recover(tid, write=True)
            st = TB.status(tid)
            check(st["done_n"] == 0 and st["done"] is False and st["next_step"] == 1
                  and st["task_state"] == "unknown",
                  "补行 %s 应 unknown 不推进: %r" % (msg, st))
            check(_rows(tid)[-1]["outcome"] == "unknown",
                  "补行 %s outcome 应 unknown: %r" % (msg, _rows(tid)[-1]))
            s = TB.start(tid)
            check(s["done_n"] == 0 and s["attempts_n"] == seq and s["next_step"] == 1
                  and s["task_state"] == "unknown" and s["done"] is False,
                  "补行 %s 后 start 读数错: %r" % (msg, s))
        _write_receipt(tid, 5, 1, True, 0)
        TB.recover(tid, write=True)
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["next_step"] == 2 and st["task_state"] == "running",
              "补行确定成功应推进: %r" % st)
        rows = _rows(tid)
        check([r["outcome"] for r in rows] == ["unknown"] * 4 + ["done"]
              and [r["seq"] for r in rows] == [1, 2, 3, 4, 5]
              and [r["step_seq"] for r in rows] == [1, 1, 1, 1, 1],
              "补行 unknown 行序列错: %r" % rows)
        s = TB.start(tid)
        check(s["done_n"] == 1 and s["attempts_n"] == 5 and s["next_step"] == 2
              and s["task_state"] == "running" and s["done"] is False,
              "补行成功后 start 读数错: %r" % s)
    finally:
        TB.ROOT = old
        _drop(d)


def _test_legacy_row_no_rc():
    """老步行（无 step_seq）+ 老回执（无 rc、ok=True）：旧 step 写 done 时已查 rc==0，
    这份旧数据仍算成功，读入不被 m1 的收紧改坏。"""
    d = _fresh()
    old = TB.ROOT
    try:
        TB.ROOT = d
        tid = _make_task(d, "t_legacy")
        TB.start(tid)
        row = {"seq": 1, "ts": "2026-12-13T00:00:00+08:00", "step_id": "s1",
               "verb": "v1", "outcome": "done", "receipt_ref": 1}
        with open(TB.steps_path(tid), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        rec = {"seq": 1, "task_id": tid, "step_seq": 1, "step_id": "s1",
               "verb": "v1", "ok": True}
        with open(TB.receipt_path(tid), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        st = TB.status(tid)
        check(st["done_n"] == 1 and st["next_step"] == 2 and st["task_state"] == "running",
              "老步行+老回执（无 rc, ok=True）应仍算成功: %r" % st)
        s = TB.start(tid)
        check(s["done_n"] == 1 and s["attempts_n"] == 1 and s["next_step"] == 2
              and s["task_state"] == "running" and len(_rows(tid)) == 1,
              "老数据 start 读数错（不应补行/推进错）: %r rows=%r" % (s, _rows(tid)))
    finally:
        TB.ROOT = old
        _drop(d)


def main():
    for fn in (_test_first_fail, _test_middle_fail, _test_last_fail, _test_unknown_ok,
               _test_ok_false_or_rc_nonzero, _test_backfill, _test_backfill_success,
               _test_backfill_receipt_edges, _test_legacy_row_no_rc):
        try:
            fn()
        except Exception as e:
            import traceback
            FAILS.append("%s raised: %r\n%s" % (fn.__name__, e, traceback.format_exc()[-500:]))
    print(json.dumps({"pass": TOTAL - len(FAILS), "total": TOTAL, "fails": FAILS},
                     ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
