# -*- coding: utf-8 -*-
"""_测试_交人续跑_20261213.py —— P1 flow-human-required-resume 的复现夹具（2026-12-13）

要证的债：步停在 human_required 之后再 resume 一次，会真的把该步执行一遍（夹具实测 acts=1）。
修完的口径：没有人的确认凭证 → 拒绝续跑，本步一个字都不执行，状态留在 human_required。

六组读数（全在临时任务目录里跑，不碰真键鼠、不碰 运行\\任务 生产目录）：
  A 拒一次   : resume → acts=0、步仍 human_required、回执行有拒因
  B 拒二次   : 再 resume → 同上（「再调一次 resume」永远不构成凭证，confirm.json 也不许被它生成）
  C 凭证放行 : 人在 confirm.json 写一条 → acts=1、回执带 confirm_from、凭证标成已用
  D 拒（已用）: 同一条再用一次 → 拒
  E 拒（改写）: idem_key 对不上（步内容改过、人没看过新内容）→ 拒
  F 反向自证 : 把该步 human_required 改成 done 再 resume → 正常往下走（不是把 resume 整体关掉）

用法：python _测试_交人续跑_20261213.py
输出：末尾一行 JSON {"pass":N,"total":N,"fails":[...]}；有失败时退出码 1。
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import 任务 as T
import 序列 as S

CASES = []
FAILS = []


def case(fn):
    CASES.append(fn)
    return fn


# ---------------------------------------------------------------- 夹具底座
ACTS = []          # 每次 act() 调用一行：动作名 + 参数
_ROOT = [""]


def _fresh_root():
    """把任务根目录切到临时目录，并把模块内锁状态清零（照 _测试_任务不变量_20261208.py）。"""
    d = tempfile.mkdtemp(prefix="spine-hr-")
    _ROOT[0] = d
    T.TASK_ROOT = d
    T._INDEX_LOCK = os.path.join(d, ".index.lock")
    T.LOCK_PATH = os.path.join(d, ".lock")
    try:
        T._LOCK["pid"] = 0
    except Exception:
        pass
    return d


def _stub_all():
    """把「真要动键鼠 / 截图 / 落时延表」的入口全部换成桩，只留判据逻辑真跑。"""
    S.act = lambda *a, **k: (ACTS.append(a) or (True, "stub-act"))
    S.cap = lambda *a, **k: "IMG"
    S._observe = lambda before, **k: (before, True, 0)
    S._sp_img = lambda img: img
    S._effect_value = lambda *a, **k: ("none", 0)
    S._fg_box = lambda: None
    # 让位闸桩：_step_prelude 用 _g_unpack 解三元组 (ok, why, kind)，返回 None 会被判 fail-closed
    S.wait_gate = lambda *a, **k: (True, "stub-gate", "")
    S.daemon_status = lambda: {"up": False}
    S._step_timing_log = lambda *a, **k: None
    S._ev = lambda *a, **k: ""
    S._text_snapshot = lambda *a, **k: ""
    # 写步证明桩：这组夹具验的是「闸」，不是「文本前后差」，别让证明门把它判 failed
    S._verify_write_proof = lambda *a, **k: (True, "stub-proof", {"stub": True})
    try:
        S._EFFECT_ON = False
    except Exception:
        pass


def _mk(tid, steps):
    """建任务并把第 1 步摆成「交人停下」的样子（等于 _paused_row 落过的现场）。"""
    t = T.create(steps, task_id=tid)
    T.set_step_status(tid, 1, "human_required", "夹具：上轮已交人（原交人原因=危险步）")
    T.append_progress(tid, {
        "i": 1, "verb": T.norm_steps(steps)[0]["verb"],
        "idem_key": T.norm_steps(steps)[0]["idem_key"],
        "started_at": T.now(), "ended_at": T.now(), "ms": 0,
        "status": "human_required", "ok": False, "cls": "permission_or_stop",
        "gate": "human_required", "why": "夹具：上轮已交人", "executed": False,
        "receipt": {"kind": "move", "ok": False, "gate": "human_required",
                    "why": "夹具：上轮已交人", "executed": False},
        "run": "fixture"})
    return t


def _run(tid, steps):
    """跑一次 resume，返回 (results, failed, acts 本轮的调用)。"""
    del ACTS[:]
    results, failed = S.run_task(tid, steps, resume=True)
    return results, failed, list(ACTS)


STEPS = [{"move": [10, 20]}, {"wait": 0.01}]


# ---------------------------------------------------------------- A / B：没凭证就不跑
@case
def a_resume_without_credential_refused():
    tid = "fx-hr-a"
    _mk(tid, STEPS)
    results, failed, acts = _run(tid, STEPS)
    assert acts == [], "resume 不该动键鼠，实际动作=%r" % (acts,)
    assert T.step_status(tid, 1) == "human_required", \
        "步状态应保持 human_required，实际=%r" % T.step_status(tid, 1)
    assert results and results[-1].get("step") == 1, "停在第 1 步才对：%r" % (results,)
    row = results[-1]
    assert row.get("executed") is False, "拒跑的回执必须 executed=False：%r" % (row,)
    assert "确认凭证" in str(row.get("why") or ""), "回执要有拒因（含『确认凭证』）：%r" % (row.get("why"),)
    assert "human_required" in str(row.get("why") or ""), "拒因要写清它停在 human_required：%r" % (row.get("why"),)
    assert not os.path.exists(S.confirm_path(tid)), "resume 不许自己造凭证文件：%r" % S.confirm_path(tid)
    # 审计行也要在（谁都能从 progress 读到这轮被拒了）
    rows = T.read_progress(tid)
    tail = rows[-1]
    assert tail.get("status") == "human_required" and tail.get("executed") is False, \
        "progress 末行应是 executed=False 的 human_required：%r" % (tail,)
    assert "确认凭证" in str(tail.get("why") or ""), "progress 行缺拒因：%r" % (tail.get("why"),)


@case
def b_second_resume_still_refused():
    tid = "fx-hr-a"
    results, failed, acts = _run(tid, STEPS)
    assert acts == [], "第二次 resume 同样不许动键鼠，实际=%r" % (acts,)
    assert T.step_status(tid, 1) == "human_required", \
        "第二次 resume 后步状态应仍是 human_required，实际=%r" % T.step_status(tid, 1)
    assert results and results[-1].get("executed") is False, "第二次也要 executed=False：%r" % (results,)
    assert not os.path.exists(S.confirm_path(tid)), "第二次 resume 也不许生成凭证文件"
    # 「再调一次 resume」≠ 凭证：两次回执的拒因必须一模一样（不是第二次就放宽）
    assert "确认凭证" in str(results[-1].get("why") or ""), "第二次拒因里也应有『确认凭证』"


# ---------------------------------------------------------------- C：凭证放行一次
@case
def c_credential_releases_once():
    tid = "fx-hr-a"
    norm = T.norm_steps(STEPS)[0]
    p = S.confirm_path(tid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"contract": S.CONFIRM_CONTRACT,
                   "steps": {"1": {"by": "她", "why": "看过了，继续",
                                   "at": "2026-12-13T16:00:00+08:00",
                                   "idem_key": norm["idem_key"]}}}, f, ensure_ascii=False)
    results, failed, acts = _run(tid, STEPS)
    assert len(acts) == 1, "有凭证就该真的执行一次（acts=1），实际=%r" % (acts,)
    assert results and results[-1].get("step") == 1, "第 1 步应跑完：%r" % (results,)
    row = results[-1]
    assert row.get("executed") is True, "放行的那步必须真执行过（executed=True）：%r" % (row,)
    # 放行之后它按自己的判据收口：move 步没有 window 就证明不了生效 → 自己的写步证明门判失败。
    # 关键区分：拒因里**没有**「确认凭证」四个字＝它真跑了，不是又被闸住。
    assert "确认凭证" not in str(row.get("why") or ""), \
        "放行后的失败原因不该是闸门，实际=%r" % (row.get("why"),)
    # 回执本身就是 spine-receipt（contract/state/layer 摊平在行上），progress 行里的 receipt 也在
    rec = row.get("receipt") or row
    assert str(rec.get("confirm_from") or "") == p, \
        "回执要从哪读到凭证是从哪个文件来的：%r" % (rec.get("confirm_from"),)
    assert str(rec.get("confirm_by") or "") == "她", "回执要带签字人：%r" % (rec.get("confirm_by"),)
    assert str(rec.get("confirm_at") or "") == "2026-12-13T16:00:00+08:00", \
        "回执要带签字时间：%r" % (rec.get("confirm_at"),)
    with open(p, encoding="utf-8") as f:
        cur = json.load(f)
    used = str(((cur.get("steps") or {}).get("1") or {}).get("used_at") or "")
    assert used, "用过之后凭证要留 used_at（一份只放行一次）：%r" % (cur,)


# ---------------------------------------------------------------- D/E：凭证不合规仍拒
@case
def d_used_credential_refused():
    tid = "fx-hr-b"
    _mk(tid, STEPS)
    norm = T.norm_steps(STEPS)[0]
    p = S.confirm_path(tid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"contract": S.CONFIRM_CONTRACT,
                   "steps": {"1": {"by": "她", "idem_key": norm["idem_key"],
                                   "used_at": "2026-12-13T10:00:00+08:00", "run": "older"}}},
                  f, ensure_ascii=False)
    results, failed, acts = _run(tid, STEPS)
    assert acts == [], "已用过的凭证不许再放行，实际=%r" % (acts,)
    assert T.step_status(tid, 1) == "human_required", "步状态应仍是 human_required"
    assert "已用过" in str(results[-1].get("why") or ""), "拒因要写『已用过』：%r" % (results[-1].get("why"),)


@case
def e_idem_mismatch_refused():
    tid = "fx-hr-c"
    _mk(tid, STEPS)
    p = S.confirm_path(tid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"contract": S.CONFIRM_CONTRACT,
                   "steps": {"1": {"by": "她", "idem_key": "deadbeefdeadbeef"}}},
                  f, ensure_ascii=False)
    results, failed, acts = _run(tid, STEPS)
    assert acts == [], "idem_key 对不上不许放行，实际=%r" % (acts,)
    assert T.step_status(tid, 1) == "human_required", "步状态应仍是 human_required"
    assert "idem_key" in str(results[-1].get("why") or ""), \
        "拒因要指出 idem_key 不符：%r" % (results[-1].get("why"),)


# ---------------------------------------------------------------- F：反向自证
@case
def f_done_then_resume_goes_on():
    tid = "fx-hr-d"
    _mk(tid, STEPS)
    # 先证它确实被闸住（否则下面「能往下走」不说明任何事）
    _r0, _f0, acts0 = _run(tid, STEPS)
    assert acts0 == [] and T.step_status(tid, 1) == "human_required", "前置：应先被闸住"
    # 人把该步改成 done（＝人已经处理过这一步）
    T.set_step_status(tid, 1, "done", "夹具：人认可，改成 done")
    results, failed, acts = _run(tid, STEPS)
    assert results and results[-1].get("step") == 2, "改成 done 后应往下走到第 2 步：%r" % (results,)
    assert results[-1].get("ok") is True, "第 2 步该成功：%r" % (results[-1],)
    assert T.step_status(tid, 2) == "done", "第 2 步应 done"
    assert T.load(tid).get("status") == T.DONE, "任务应 done，实际=%r" % T.load(tid).get("status")


def main():
    _stub_all()
    _fresh_root()
    for fn in CASES:
        try:
            fn()
            print("PASS %s" % fn.__name__)
        except Exception as e:
            FAILS.append("%s: %s" % (fn.__name__, e))
            print("FAIL %s: %s" % (fn.__name__, e))
    try:
        shutil.rmtree(_ROOT[0], ignore_errors=True)
    except Exception:
        pass
    out = {"pass": len(CASES) - len(FAILS), "total": len(CASES), "fails": FAILS}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
