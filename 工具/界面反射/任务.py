# -*- coding: utf-8 -*-
"""任务.py —— 多步任务对象：task.json + progress.jsonl + artifact/（本地文件，无数据库）

契约（spine-task/1）：
  task.json     : task_id / created_at / updated_at / status / version / steps[]（每步 idem_key、danger、write、status）/ history[]
  progress.jsonl: 逐行 {i, verb, idem_key, started_at, ended_at, ms, status, ok, cls, gate, why, verified, executed, receipt, run}
                  executed=true/false：这一步到底动没动手（2026-12-07 fix5/M2——「未执行」不许混进失败行里靠猜）
  artifact/     : 该任务的证据（截图/导出），本模块只建目录不写内容

状态机只允许 6 值：pending / running / paused / failed / done / interrupted。
转移单点实现 transition()：非法转移抛 IllegalTransition（不静默改状态）。
幂等：同一任务的步键由「步内容 + 序号」哈希得出，稳定；已 done 的步永不重跑——
本模块在 append_progress(mark_done=True) 时就地拦住第二次 done 行。

纯 stdlib（不 import numpy/cv2/PIL），可被 序列.py / 反射服务.py / 脊髓统.py 安全 import，也可假函数单测。
"""
import hashlib
import json
import os
import re
import threading
import time
import zlib

TASK_CONTRACT = "spine-task/1"
BASE = r"D:\嘎嘎大鱼"
TASK_ROOT = os.path.join(BASE, "运行", "任务")

# ==== 6 值状态机（单点定义）====
# 2026-12-08（节点 4ebc9ba6）：七态——多一个 zombie（被杀/被信号收走的尸体）
PENDING, RUNNING, PAUSED, FAILED, DONE, INTERRUPTED, ZOMBIE = (
    "pending", "running", "paused", "failed", "done", "interrupted", "zombie")
STATES = (PENDING, RUNNING, PAUSED, FAILED, DONE, INTERRUPTED, ZOMBIE)
# 2026-12-08（节点 4ebc9ba6）：**只增不改**——七态里只多了 zombie（被杀/被信号收走的尸体），
# done 仍然没有任何出边。zombie 的入边来自 failed/interrupted（以及运行中被 kill 的 paused），
# 出边只有 interrupted：僵尸不许直接续跑，先清成 interrupted（清掉 kill_reason）再续。
TRANSITIONS = {
    PENDING:     {RUNNING, PAUSED, FAILED, INTERRUPTED, ZOMBIE},
    RUNNING:     {PAUSED, FAILED, DONE, INTERRUPTED, ZOMBIE},
    PAUSED:      {RUNNING, FAILED, DONE, INTERRUPTED, ZOMBIE},
    FAILED:      {RUNNING, PAUSED, ZOMBIE},
    INTERRUPTED: {RUNNING, FAILED, ZOMBIE},
    ZOMBIE:      {INTERRUPTED},   # 2026-12-08：唯一出边——先清成 interrupted 才能续跑
    DONE:        set(),          # 终态：不再转移（「无待跑步」由调用方判，不改状态）
}

# 2026-12-13（flow-danger-verb-lists-divergent）：危险词/写动词只有一个来源——动词属性.py。
# 这里**不再留副本兜底**：原来那段 try/except 让同一个判断存在两份表，一处改了另一处不知道，
# 才有了「同一步三处结论不同」。现在导入不到就是 import 失败（和 import 恢复 同一个前提：同目录）。
import 动词属性 as _词
# 2026-12-13（core-lock-blocked-receipt-clones）：锁被占回执的唯一构造器（叶子模块，只 import 标准库）。
import 锁回执 as _锁
# 2026-12-13（act-four-lock-and-pid-impls）：文件锁与判活的唯一实现。本文件不再自带 O_EXCL 循环。
import 锁 as _文件锁

DANGER_WORDS = _词.DANGER_WORDS            # 同一个 tuple 对象
WRITE_KINDS = set(_词.write_kinds())       # 派生：会改世界的动词

__all__ = [
    "TASK_CONTRACT", "TASK_ROOT", "STATES", "TRANSITIONS", "DANGER_WORDS", "WRITE_KINDS",
    "PENDING", "RUNNING", "PAUSED", "FAILED", "DONE", "INTERRUPTED", "ZOMBIE", "IllegalTransition",
    "pid", "parent", "quota", "kill_reason", "signal", "set_runtime", "read_signal", "write_signal", "clear_signal",
    "index_path", "read_index", "upsert_index", "ps_rows", "drop_progress_status",
    "task_dir", "artifact_dir", "idem_key", "step_kind", "danger_of", "write_of", "idempotent_of",
    "verb_attrs", "norm_steps",
    "create", "load", "save", "exists", "transition", "append_progress", "read_progress",
    "done_steps", "summary", "resume_plan", "recent", "now",
    "STEP_STATES", "step_status_map", "step_status", "set_step_status", "skipped_steps",
    "SCRATCH_CONTRACT", "SCRATCH_FILE", "SCRATCH_MAX_LINES", "SCRATCH_MAX_BYTES",
    "SCRATCH_PAGE_N", "SCRATCH_CAP_BYTES", "ScratchRefused",
    "scratch_path", "scratch_archive_path", "mem_write", "mem_read", "mem_stats",
]


class IllegalTransition(Exception):
    """非法状态转移（例如 done → running）。调用方必须显式处理，不许静默改状态。"""


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00")


# ==== 路径 ====
def _safe_id(tid):
    t = str(tid or "").strip()
    if not t or len(t) > 96:
        raise ValueError("task_id 不合法：%r" % (tid,))
    if any(c in t for c in '\\/:*?"<>|') or t in (".", ".."):
        raise ValueError("task_id 含路径分隔符或非法字符：%r" % (tid,))
    return t


def task_dir(tid):
    return os.path.join(TASK_ROOT, _safe_id(tid))


def artifact_dir(tid):
    return os.path.join(task_dir(tid), "artifact")


def task_path(tid):
    return os.path.join(task_dir(tid), "task.json")


def progress_path(tid):
    return os.path.join(task_dir(tid), "progress.jsonl")


def exists(tid):
    try:
        return os.path.exists(task_path(tid))
    except Exception:
        return False


# ==== 步的规约：动词 / 幂等键 / 危险 / 写 ====
# 步里的「非动作键」：判动词时必须跳过，否则 {"click_rel":…,"window":"记事本"} 会被认成 window
_STEP_META = {"window", "expect_change", "expect_kind", "idem_key", "danger", "write", "note",
              "dry", "careful", "timeout", "retries", "verify", "why", "raw"}


def step_kind(step):
    """步骤动词：显式 kind/do 优先，否则取第一个动作键（跳过 window/expect_change 这类元信息）。"""
    if not isinstance(step, dict) or not step:
        return ""
    for k in ("kind", "do"):
        v = step.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    keys = [k for k in step.keys() if k not in _STEP_META]
    for k in keys:
        # 2026-12-13：白名单也查表（原来这里还手工列了 click_rel/click_kind/move 等一串，
        # 与 恢复.READ_KINDS 是两份；表里 write/step 两个字段才是唯一口径）。
        if _词.is_write(k) or _词.is_step_read(k):
            return k
    return str(keys[0]) if keys else str(next(iter(step.keys())))


def idem_key(i, step):
    """步键 = sha256(序号 + 步内容规范化 JSON) 前 16 位。步内容不变 → 键不变（跨重启稳定）。"""
    blob = json.dumps({"i": int(i), "step": step}, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def danger_of(step):
    """危险步：显式 danger:true，或动词本身即危险动作，或步文本含 动词属性.DANGER_WORDS。

    2026-12-13（flow-danger-verb-lists-divergent）：原来只认文本里的危险词，所以
    {"submit": "…"} 这种「一个危险词都没有、但动词就是提交」的步会被判成不危险。
    现在动词层的 danger 也和词层同源（动词属性.py），两条腿任一命中都算。
    """
    if isinstance(step, dict) and step.get("danger") is True:
        return True
    if _词.is_danger_verb(step_kind(step)):
        return True
    try:
        text = json.dumps(step, ensure_ascii=False) if isinstance(step, dict) else str(step or "")
    except Exception:
        text = str(step or "")
    return _词.is_danger_text(text)


def verb_attrs(verb):
    """动词属性（write/danger/idempotent/act/step）——直接转发 动词属性.py，三处共用同一份。"""
    return _词.attrs(verb)


def idempotent_of(step):
    """这一步重做一次安不安全（False = 被杀在步中间不许自动重来，交人）。"""
    return bool(_词.is_idempotent(step_kind(step)))


def write_of(step):
    """这一步是不是「会改界面」的写动作。

    2026-12-13（flow-danger-verb-lists-divergent）：原来这里是「WRITE_KINDS ∪ 前缀补齐」，
    于是 click_rel/hover/settext 这些靠前缀才被认成写，而 宏.py 用 ACT_VERBS 判、序列.py 用
    另一个元组判，三处对同一个动词给出不同答案。现在只查 动词属性.py 的 write。
    """
    return bool(_词.is_write(step_kind(step)))


def norm_steps(steps):
    """把调用方的 steps 规约成任务步骤表（保留原步，供续跑原样执行）。"""
    out = []
    for i, st in enumerate(steps or [], 1):
        if not isinstance(st, dict):
            st = {"raw": st}
        out.append({"i": i, "verb": step_kind(st), "idem_key": idem_key(i, st),
                    "danger": bool(danger_of(st)), "write": bool(write_of(st)),
                    "status": "pending", "step": st})
    return out


# ==== 落盘 ====
def _write_json_atomic(path, obj):
    """原子写。2026-12-08（节点 4ebc9ba6）：并发 4 之后要抗两件事——
    ① 同一个 task.json 有多个写者：tmp 名带 pid+线程号，互不踩；
    ② 目标正被别的进程打开（服务侧 /ps、_job_view 在读）时 Windows 会拒 replace：
       退避重试 40 次（约 0.8s），到点才抛——「一次 WinError 5」不许变成「任务白跑」。
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident() % 100000)
    # 2026-12-13（flow-step-status-two-sources E3 / review-batchE2 C1）：open 也进退避。
    # 原来只包了 os.replace，open(tmp,"w") 被 AV/同步盘短暂占用时直接抛——那是「瞬时」写盘
    # 失败最容易发生的一步，而它恰好会把一次瞬时故障升级成「真源写不进账」。同样 40 次约 0.8s。
    last = None
    for _i in range(40):
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
            last = None
            break
        except OSError as e:
            last = e
            time.sleep(0.02)
    if last is not None:
        try:
            os.remove(tmp)
        except Exception:
            pass
        raise last
    for _i in range(40):
        try:
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            time.sleep(0.02)
    try:
        os.remove(tmp)
    except Exception:
        pass
    raise last


def save(task):
    """写回 task.json（version 自增）。status 不在这里改——只能走 transition()。"""
    if not task.get("task_id"):
        raise ValueError("task 缺 task_id")
    task["version"] = int(task.get("version") or 0) + 1
    task["updated_at"] = now()
    _write_json_atomic(task_path(task["task_id"]), task)
    return task


def create(steps, task_id=None, meta=None, created_by="", parent="", quota=None):
    """新建任务：建目录（含 artifact/）、写 task.json，状态 pending。已有同名任务则直接返回它。

    2026-12-08（节点 4ebc9ba6）：多带三个东西——
      parent：父任务 id（父没了 → 子 interrupted + parent_killed，序列.py 的看门线程判）；
      quota ：{"max_steps":N,"max_seconds":S}，到点 failed + kill_reason=quota_steps/quota_wall；
      pid    ：执行者 pid（由 runner 起来后 set_runtime 回填，提交时是 0——不许编）。
    """
    tid = _safe_id(task_id) if task_id else ("t" + time.strftime("%Y%m%d-%H%M%S") + "-" +
                                             hashlib.sha1(str(time.time()).encode()).hexdigest()[:4])
    if exists(tid):
        return load(tid)
    os.makedirs(artifact_dir(tid), exist_ok=True)
    task = {"contract": TASK_CONTRACT, "task_id": tid, "created_at": now(), "updated_at": "",
            "version": 0, "status": PENDING, "created_by": str(created_by or ""),
            # 2026-12-08（节点 4ebc9ba6）：五个新字段全在这里落地，之后只能 set_runtime 改
            "pid": 0, "parent": str(parent or ""), "quota": dict(quota or {}),
            "kill_reason": "", "signal": "", "started_at": "", "ended_at": "",
            "meta": dict(meta or {}), "steps": norm_steps(steps),
            "history": [{"at": now(), "from": None, "to": PENDING, "why": "create"}]}
    open(progress_path(tid), "a", encoding="utf-8").close()   # 先建空文件：progress 一定存在
    out = save(task)
    try:
        upsert_index(tid)      # 审计索引：新任务立刻有一行（历史 642 个目录不回溯补写）
    except Exception:
        pass
    return out


def load(tid):
    with open(task_path(tid), encoding="utf-8") as f:
        return json.load(f)


def transition(task, to, why=""):
    """唯一的状态转移入口。同态调用是幂等空操作；非法转移抛 IllegalTransition。"""
    if to not in STATES:
        raise IllegalTransition("未知状态：%r（只允许 %s）" % (to, "/".join(STATES)))
    cur = task.get("status")
    if to == cur:
        return task
    allowed = TRANSITIONS.get(cur, set())
    if to not in allowed:
        raise IllegalTransition("非法转移 %s → %s（允许：%s）" % (cur, to, sorted(allowed) or "无（终态）"))
    task["history"] = list(task.get("history") or []) + [
        {"at": now(), "from": cur, "to": to, "why": str(why or "")}]
    task["status"] = to
    # 2026-12-08（review-5 m6）：transition 的 why 同时落到 task.json 顶层。
    # 闸门/前置检查把整个任务拦下时 status=interrupted、kill_reason=""，原因原来只写在
    # progress 行里，单看 task.json 读不出「为什么没跑」。top-level why＝最后一次转移的原因。
    task["why"] = str(why or "")
    out = save(task)
    # 2026-12-08（节点 4ebc9ba6）：审计行跟着状态走——判 8 要求 index.jsonl 与 ps --all 逐条对得上。
    # 只在 create/收尾写会留下「index 说 pending、ps 说 failed」的 19 条错账（被拒单尤其会）。
    # 失败也不许挡住转移：审计是旁路，状态机才是主路。
    try:
        upsert_index(task.get("task_id") or "", {"status": to})
    except Exception:
        pass
    return out


# ==== 逐行进度 ====
def append_progress(tid, row, mark_done=False):
    """追加一行进度（审计）。mark_done=True 时先查重：该步已在 task.json 里 done 就抛 ValueError
    （已 done 的步永不重跑），并把该步 status 同步成 done（2026-12-07 m4：docstring 一直这么说，实现漏了这一步）。

    2026-12-13（flow-step-status-two-sources）：真源次序固定——task.json 的 done（5 值契约）先写、
    progress 行（审计）后写；同步失败上抛（调用方 _after 已 try/except+log），不留
    「progress=done、task.json=running」的孤儿行。"""
    if mark_done:
        got = done_steps(tid)
        if int(row.get("i") or 0) in got:
            raise ValueError("步 %s 已经 done，拒绝再记一次 done（已 done 的步永不重跑）" % row.get("i"))
    rec = {"i": int(row.get("i") or 0), "verb": str(row.get("verb") or ""),
           "idem_key": str(row.get("idem_key") or ""),
           "started_at": row.get("started_at") or "", "ended_at": row.get("ended_at") or now(),
           "ms": int(row.get("ms") or 0), "status": str(row.get("status") or ""),
           "ok": bool(row.get("ok")), "cls": str(row.get("cls") or ""),
           "gate": str(row.get("gate") or ""), "why": str(row.get("why") or ""),
           "verified": row.get("verified", None),
           # 2026-12-07 fix5（M2）：动没动手必须落盘。None＝写入方没交代（老行），True/False＝明确。
           "executed": (None if row.get("executed") is None else bool(row.get("executed"))),
           "retried": int(row.get("retried") or 0),
           "retry_modes": row.get("retry_modes") or [],
           "receipt": row.get("receipt") or {}, "run": str(row.get("run") or "")}
    if mark_done:
        # 真源先写：task.json 的 done 是「这步做完没」的唯一真源，必须在 progress 行之前落盘；
        # 失败即上抛（调用方 _after 已 try/except+log），不许静默吞——否则留「progress=done、
        # task.json=running」的孤儿行，续跑按 task.json 又重跑一遍。
        set_step_status(tid, rec["i"], "done")
    os.makedirs(task_dir(tid), exist_ok=True)
    with open(progress_path(tid), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
    return rec


def read_progress(tid):
    p = progress_path(tid)
    rows = []
    if not os.path.exists(p):
        return rows
    with open(p, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except Exception:
                continue
    return rows


def done_steps(tid):
    """已 done 的步号集合。真源是 task.json 的 steps[].status（6 值契约），
    progress 行的 status 只做审计、不再当「哪步做完」的底账——否则与 resume_plan/_exec_hint 各读一侧会打架。

    2026-12-13：skipped（人跳过）**不在**这个集合里——它没做过，不算完成；续跑不重跑它，靠
    skipped_steps() 单独读。
    """
    task = load(tid)
    return {int(s.get("i") or 0) for s in (task.get("steps") or [])
            if str(s.get("status") or "") == "done"}


def skipped_steps(tid):
    """人显式跳过的步号集合（status=="skipped"）。

    语义边界：skipped ＝「没做，但人已经明确说了不做」。它既不进 done_steps（不算完成），也不进
    resume_plan 的 pending（不重跑），看板/摘要要把它单独显示成「人跳过」。
    """
    task = load(tid)
    return {int(s.get("i") or 0) for s in (task.get("steps") or [])
            if str(s.get("status") or "") == "skipped"}


# ==== 步状态（2026-12-07 任务对象：中途被杀的步靠 task.json 的 running 表达）====
# 2026-12-07 fix5（M6）：删掉 "skipped"——当时全仓没有任何写入点，留着只会让人以为存在跳步语义。
# 2026-12-13（P1 flow-human-required-resume / 第二处）：加回来，因为现在真的有写入点（人显式
# --skip-step N / --confirm --step N 之后 序列._skip_human_steps 落盘），而且它就是「跳步语义」：
#   · skipped ＝ 人明确表态「这步不做」，**不是 done**——done_n/summary/next_step 一律不算它完成；
#   · 读 done 的三处（done_steps / summary / resume_plan）已显式处理它：既不重跑，也不当做完。
# 写这个字段的地方只有 序列.py：running（步前）/ done / failed / human_required / skipped（人跳过）。
STEP_STATES = ("pending", "running", "done", "failed", "human_required", "skipped")


def step_status_map(task_or_tid):
    """{步号: 步状态}。读 task.json 的 steps[].status（不是 progress 行）。"""
    task = load(task_or_tid) if not isinstance(task_or_tid, dict) else task_or_tid
    return {int(s["i"]): str(s.get("status") or "pending") for s in (task.get("steps") or [])}


def step_status(tid, i):
    return step_status_map(tid).get(int(i), "pending")


def set_step_status(tid, i, status, why=""):
    """把某一步的步状态落进 task.json（执行前 running / 之后 done|failed|human_required）。

    为什么需要它：progress.jsonl 只记「一步结束」，进程在一步中间被杀时它一行都没有；
    执行前先把该步标 running 落盘，重启后据此判「这步中途被杀」——写步按不安全处理（交人），
    只读步可重试。每步仍只写一行 progress，不写半行。
    """
    status = str(status or "")
    if status not in STEP_STATES:
        raise ValueError("步状态只能是 %s：%r" % ("/".join(STEP_STATES), status))
    task = load(tid)
    hit = False
    for s in task.get("steps") or []:
        if int(s.get("i")) == int(i):
            s["status"] = status
            s["status_at"] = now()
            if why:
                s["status_why"] = str(why)[:200]
            hit = True
            break
    if not hit:
        raise ValueError("任务 %s 没有第 %s 步" % (tid, i))
    save(task)
    return status


# ==== 查询 ====
def summary(task_or_tid):
    """状态 + 步摘要 + 断点位置（服务 GET /job/<id> 直接用这个）。

    2026-12-13（flow-step-status-two-sources / review-batchE F1）：步状态、done_n、next_step、
    running_steps、human_required 一律从 task.json 的 steps[].status 派生，与 done_steps /
    resume_plan / _exec_hint 同源。progress 行只提供审计字段（ms/cls/gate/verified/executed/
    receipt），不再决定「哪步做完了」——否则一行孤儿 done 行就能让 GET /job 说 next_step=2，
    而续跑从第 1 步开始，同一个双源问题换一处读的人。
    """
    task = load(task_or_tid) if not isinstance(task_or_tid, dict) else task_or_tid
    tid = task["task_id"]
    rows = read_progress(tid)
    steps = task.get("steps") or []
    last = {}
    for r in rows:
        last[int(r.get("i") or 0)] = r
    smap = step_status_map(task)          # 真源：task.json 的 steps[].status
    step_ids = {int(s["i"]) for s in steps}
    done = {i for i, v in smap.items() if v == "done" and i in step_ids}
    # 2026-12-13：人跳过的步单独成集——不算完成（不进 done_n），但也不算「还没做」（不进 next_step）。
    skipped = {i for i, v in smap.items() if v == "skipped" and i in step_ids}
    st_sum = []
    for s in steps:
        i = int(s["i"])
        r = last.get(i) or {}
        st_sum.append({"i": i, "verb": s.get("verb"), "idem_key": s.get("idem_key"),
                       "danger": bool(s.get("danger")), "write": bool(s.get("write")),
                       "status": smap.get(i) or "pending",
                       "ms": r.get("ms") or 0,
                       "cls": r.get("cls") or "", "ok": bool(r.get("ok")) if r else None,
                       "gate": r.get("gate") or "", "verified": r.get("verified", None),
                       # 2026-12-07 fix5（M2）：行里有 executed 就照实透出，让「未执行」不再靠 cls 猜。
                       "executed": r.get("executed", None),
                       "why": r.get("why") or ""})
    nxt = next((int(s["i"]) for s in steps
                if int(s["i"]) not in done and int(s["i"]) not in skipped), None)
    return {"contract": TASK_CONTRACT, "task_id": tid, "status": task.get("status"),
            "created_at": task.get("created_at"), "updated_at": task.get("updated_at"),
            "version": task.get("version"), "total": len(steps), "done_n": len(done & {int(s["i"]) for s in steps}),
            # 2026-12-13：跳过步的读数单列——done_n 里永远不含它（人没做），看板按 "skipped" 显示「人跳过」。
            "skipped_n": len(skipped & {int(s["i"]) for s in steps}),
            "skipped": sorted(skipped & {int(s["i"]) for s in steps}),
            "progress_lines": len(rows), "next_step": nxt, "steps": st_sum,
            "running_steps": [x["i"] for x in st_sum if x.get("status") == "running"],
            # 2026-12-07 fix5（M4）：原来报的是「计划里的危险步」（steps[].danger），不是「已交人的步」——
            # 25 步任务里 3 个危险步、只走到第 2 步就交人，这里也照样报三个。改成按步的实际状态过滤：
            # 只有真的停在 human_required 的步才进这个清单；「哪些步是危险步」看 steps[].danger。
            "human_required": [int(x["i"]) for x in st_sum if x.get("status") == "human_required"],
            "dir": task_dir(tid), "meta": task.get("meta") or {}}


def resume_plan(task_or_tid):
    """续跑计划：从第几步开始、跳过几步、剩余多少步、剩余里哪些是危险步。

    2026-12-13：skipped（人跳过）算「已经处置过」，既不进 pending（不重跑），也不进 skip_n
    （skip_n 的口径一直是「已 done 的步数」，别让跳过把它灌大）。
    """
    task = load(task_or_tid) if not isinstance(task_or_tid, dict) else task_or_tid
    tid = task["task_id"]
    done = done_steps(tid)
    skipped = skipped_steps(tid)
    steps = task.get("steps") or []
    pend = [s for s in steps if int(s["i"]) not in done and int(s["i"]) not in skipped]
    return {"task_id": tid, "from_step": (int(pend[0]["i"]) if pend else None),
            "skip_n": len(done), "skipped_n": len(skipped), "pending_n": len(pend),
            "danger_pending": [int(s["i"]) for s in pend if s.get("danger")],
            "no_pending": not pend}


def recent(n=20):
    """最近 n 条任务（按 task.json mtime 倒序）——服务 GET /jobs 用。"""
    out = []
    try:
        names = [d for d in os.listdir(TASK_ROOT) if os.path.isdir(os.path.join(TASK_ROOT, d))]
    except Exception:
        return out
    items = sorted(names, key=lambda d: os.path.getmtime(os.path.join(TASK_ROOT, d)), reverse=True)
    for d in items[:max(1, int(n))]:
        try:
            out.append(summary(d))
        except Exception as e:
            out.append({"task_id": d, "error": repr(e)[:120]})
    return out


# ==== 2026-12-07 fix4b（M6）：运行锁 ====
# 为什么需要：两个 runner 同时动键鼠 = 互相抢焦点，两边的 progress 都写成一片绿。
# 做法：运行/任务/.lock 一个文件，O_CREAT|O_EXCL 原子建；内容记 pid，用来判「锁主还活着吗」。
#   活 → 提交即拒（ok:false, why=another_runner）；死 → 清掉重抢一次。
#   正常/异常退出都走 release_run_lock（atexit 兜底），SIGKILL 那种就靠 pid 探活清陈旧锁。
LOCK_PATH = os.path.join(TASK_ROOT, ".lock")
_LOCK = {"pid": 0}


def _pid_alive(pid):
    """Windows：OpenProcess + GetExitCodeProcess==259(STILL_ACTIVE) 才算真活着。

    实现已收口到 `锁.pid_alive`（2026-12-13，act-four-lock-and-pid-impls）。这里只留薄壳：
    别的模块按 `<任务>._pid_alive` 这个名字调（`反射服务._task_pid_alive` 就在转调），
    签名与「问不出来＝不在」的老口径一个字不改。
    """
    return _文件锁.pid_alive(pid, on_error=False)


def lock_info():
    try:
        with open(LOCK_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return {"pid": int(d.get("pid") or 0), "at": str(d.get("at") or ""),
                "task_id": str(d.get("task_id") or "")}
    except Exception:
        return {}


def lock_owner():
    """活着的锁主 pid；没锁或锁主已死 → 0。"""
    pid = int(lock_info().get("pid") or 0)
    return pid if pid and _pid_alive(pid) else 0


def acquire_run_lock(task_id=""):
    """抢运行锁。返回 (ok, why)；拿不到 → (False, "another_runner")。

    口径（原样保留，只是换成 `锁.acquire`）：只看 pid 死活、**不看锁龄**；
    建锁最多试 2 次（第一次失败→清掉死 pid 的陈旧锁→再试一次）。
    """
    def _body():
        return json.dumps({"pid": os.getpid(), "at": now(), "task_id": str(task_id or "")})

    h = _文件锁.acquire(LOCK_PATH, attempts=2, stale_s=None, stale_live_pid_s=None,
                        check_pid=True, self_pid_stale=False,
                        assume_stale_without_age=True, poll_s=0.0,
                        retry_on_busy=False, eacces="fail", content=_body())
    if not h:
        if h.why in ("busy", "attempts", "timeout"):
            return False, "another_runner"
        return False, "lock_error: %s" % (h.why or "?")
    _LOCK["pid"] = os.getpid()
    try:
        import atexit
        atexit.register(release_run_lock)
    except Exception:
        pass
    return True, ""


def locked_receipt(why="another_runner", task_id=""):
    """「同一任务已有跑者／运行锁在别人手上」回执的唯一构造入口。

    2026-12-13（core-lock-blocked-receipt-clones）：这条拒以前没有回执，只有一个裸元组
    (False, "another_runner")，调用方（序列.py 拒行、反射服务 409）各自再拼一遍字段。
    现在口径落在这一处：
      - **acquire_run_lock 的返回契约一个字没改**（仍是 (ok, why) 元组）——这是老调用方的命；
      - 要回执的地方调这里，六字段与服务/租约/脊髓统逐字一致；
      - retry_after_ms 给 None：运行锁的持有时间＝整条任务，无法预估。给个假数字比不给更坏，
        所以宁可让 该重试() 回 False 并让调用方去 GET /job 看。
    """
    pid = int(lock_owner() or 0)
    ent = str(lock_info().get("task_id") or "")
    return _锁.锁被占(
        "runlock@%d/%s" % (os.getpid(), task_id or ""),
        准谁=("task %s(pid=%d)" % (ent or task_id or "?", pid)) if pid else "",
        被占的东西="任务运行锁",
        reason=why or "another_runner", why_word=why or "another_runner",
        task_id=str(task_id or ""), lock_pid=pid, lock_task_id=ent)


def release_run_lock():
    """只释放自己拿的锁——别人的锁不许删。"""
    try:
        _文件锁.release(LOCK_PATH, pid_only=True, retries=3)
    except Exception:
        pass
    _LOCK["pid"] = 0

# ==== 2026-12-08（节点 4ebc9ba6）：进程模型 —— pid / 父子 / 信号 / 配额 / 审计索引 ====
# 落盘口径（都在 运行\任务\ 下）：
#   运行\任务\<task_id>\signal     单行纯文本，取值 pause|kill|degrade（序列.py 每步边界读）
#   运行\任务\index.jsonl           每任务一行审计（id,pid,status,started_at,ended_at,kill_reason）
# 三件事都只走本文件：别的模块不许直接 open 这些路径。
PS_OPEN_STATES = (PENDING, RUNNING, PAUSED, ZOMBIE)
# 2026-12-08（review-2 m2）：`spine ps` 默认只列「真在跑」的；终态要 --all 才看。
PS_DEFAULT_STATES = (RUNNING, ZOMBIE)
PS_FRESH_S = 3600                      # ps 默认只看「目录一小时内有动静」的，免得扫 642 个冷目录


def signal_path(tid):
    return os.path.join(task_dir(tid), "signal")


def write_signal(tid, sig):
    """投信号：覆盖写（后一个信号算数），tmp + replace 保证读者不会读到半行。"""
    sig = str(sig or "").strip().lower()
    if sig not in ("pause", "kill", "degrade"):
        raise ValueError("signal 只认 pause/kill/degrade，收到 %r" % (sig,))
    p = signal_path(tid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(sig + "\n")
    os.replace(tmp, p)
    return sig


def read_signal(tid):
    """读信号；没有/读不到一律回空串（「没有信号」不许当成「读失败」往上冒）。"""
    try:
        with open(signal_path(tid), encoding="utf-8") as f:
            return str(f.read() or "").strip().lower()
    except Exception:
        return ""


def clear_signal(tid):
    try:
        os.remove(signal_path(tid))
    except Exception:
        pass


RUNTIME_FIELDS = ("pid", "parent", "quota", "kill_reason", "signal", "started_at", "ended_at")


def set_runtime(tid, **kw):
    """只改「运行期事实」字段，绝不碰 status（状态只能走 transition）。

    为什么不复用 save()：save() 会把整份内存对象写回，调用方手上若是旧快照就会把 status 覆盖掉。
    这里重新 load 再改，改的字段白名单写在 RUNTIME_FIELDS 里。
    """
    t = load(tid)
    for k, v in kw.items():
        if k not in RUNTIME_FIELDS:
            raise ValueError("set_runtime 不认字段 %r（只许 %s）" % (k, "/".join(RUNTIME_FIELDS)))
        t[k] = v
    out = save(t)
    try:
        upsert_index(tid)
    except Exception:
        pass
    return out


# ==== 审计索引（运行\任务\index.jsonl）====
# 口径：**每个任务恰一行**，按 id 覆盖写，不追加第二行。历史 642 个目录不回溯补写。
# 并发写用一把文件锁（.index.lock，O_CREAT|O_EXCL），陈旧锁（>10s）当残留清掉。
def index_path():
    return os.path.join(TASK_ROOT, "index.jsonl")


_INDEX_LOCK = os.path.join(TASK_ROOT, ".index.lock")


def _index_guard(timeout_s=5.0):
    """审计索引的单写者。口径原样：**只看锁龄 >10s，从不看 pid**（老行为的另一种表达）。"""
    h = _文件锁.acquire(_INDEX_LOCK, timeout_s=timeout_s, stale_s=10.0,
                        check_pid=False, poll_s=0.02)
    return bool(h)


def _index_unguard():
    try:
        _文件锁.release(_INDEX_LOCK, retries=3)
    except Exception:
        pass


def read_index():
    out = []
    try:
        with open(index_path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        return []
    return out


def _index_row(tid):
    """index.jsonl 的单行。

    2026-12-08（review-2 m3）：历史 done 行（604 条 done 里 521 条）没有 pid/started_at/ended_at，
    老口径把它们写成 pid=0 / ""  —— 读的人分不清「没这个字段」和「pid 真的是 0 / 时间真的是空」。
    现在缺什么就写 null，并在 missing/why 里点名缺哪几个字段，不编造时间。
    """
    t = load(tid)
    pid = int(t.get("pid") or 0)
    sa = str(t.get("started_at") or "").strip()
    ea = str(t.get("ended_at") or "").strip()
    miss = [k for k, v in (("pid", pid), ("started_at", sa), ("ended_at", ea)) if not v]
    row = {"id": tid, "pid": (pid or None), "status": str(t.get("status") or ""),
           "started_at": (sa or None), "ended_at": (ea or None),
           "kill_reason": str(t.get("kill_reason") or ""),
           "owner": str(t.get("created_by") or ""), "parent": str(t.get("parent") or "")}
    if miss:
        row["missing"] = miss
        row["why"] = ("字段缺失（%s）：这条任务落盘时没写这些字段（多为本次改造前的历史任务），"
                      "按空值记 null、不推时间" % "/".join(miss))
    return row


def upsert_index(tid, row=None):
    """把这条任务在 index.jsonl 里的那一行改掉；没有就加。返回行数。

    2026-12-08（节点 4ebc9ba6，review-1 C1 / m4）两条口径：
    ① 行内容以 _index_row(tid) 打底，row 只做「覆盖指定字段」——调用方
       （transition 257 / set_runtime 572）只传 {"status": ...}，以前是整行替换，
       把 id/pid/started_at/ended_at/kill_reason 全冲成空，写出没 id 的孤儿行；
    ② 拿不到索引锁就**不写**：重试到超时后抛 RuntimeError，绝不做无锁
       read-modify-write（那会把别人刚写的行整段覆盖掉）。三个调用点都套了
       try/except，抛错只丢一次索引刷新，不丢任务本身。
    顺带把同 id 的重复行、无 id 的孤儿行收敛掉（每任务恰一行）。
    """
    tid = str(tid or "").strip()
    if not tid:
        return 0
    try:
        base = _index_row(tid)
    except Exception:
        if not row:
            return 0
        base = {"id": tid, "pid": 0, "status": "", "started_at": "", "ended_at": "",
                "kill_reason": "", "owner": "", "parent": ""}
    if row:
        base.update({k: v for k, v in dict(row).items() if v is not None})
    base["id"] = tid
    os.makedirs(TASK_ROOT, exist_ok=True)
    if not _index_guard(5.0):
        raise RuntimeError("index 锁 5 秒没拿到，这次不写：%s" % _INDEX_LOCK)
    try:
        keep, hit = [], False
        for r in read_index():
            _rid = str(r.get("id") or "").strip()
            if not _rid:            # 无 id 的孤儿行：收敛掉（历史脏数据不再往后传）
                continue
            if _rid == tid:
                if not hit:
                    keep.append(base)
                    hit = True
                continue            # 同 id 的第二行起直接丢
            keep.append(r)
        if not hit:
            keep.append(base)
        tmp = index_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in keep:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, index_path())
        return len(keep)
    finally:
        _index_unguard()


def ps_rows(all_=False, fresh_s=None, keep_ids=None):
    """ps 的数据源：一张「现在有什么任务」的表。

    默认只回 status=running 且目录 fresh_s 秒内有动静的（2026-12-08 review-2 m2：
    原口径把 paused/zombie/pending 也算「在跑」，`spine ps` 里就永远挂着一堆已结束的活，
    而 /health 的 running 只数真在跑的 → 两处读数对不上）。
    all_=True 全给（642 个历史目录也在，靠 mtime 粗筛省掉逐个读 task.json 的开销）；
    paused/zombie/done/failed/interrupted 这些终态只在 all_=True 时出现。

    2026-12-08（review-3 m3）：keep_ids = 调用方（反射服务）手里**确定在飞**的 task_id。
    两个过滤条件（mtime 新鲜、状态在 PS_DEFAULT_STATES）对这些 id 一律不生效 —— 服务自己
    正在跑的那条必须出现在默认视图里，哪怕它刚开始、目录 mtime 还没刷、或者 runner 刚
    把状态改成别的。这类行带 `running_in_service: True`，读的人一眼能分清「服务在跑」与
    「目录上写着 running」。
    """
    import time as _t
    fresh_s = PS_FRESH_S if fresh_s is None else fresh_s
    now = _t.time()
    keep = set(str(x) for x in (keep_ids or ()) if str(x or "").strip())
    out = []
    try:
        names = sorted(os.listdir(TASK_ROOT))
    except FileNotFoundError:
        return []
    for name in names:
        d = os.path.join(TASK_ROOT, name)
        if not os.path.isdir(d):
            continue
        _inflight = name in keep
        try:
            mt = os.path.getmtime(d)
        except Exception:
            continue
        if (not all_) and (not _inflight) and (now - mt) > fresh_s:
            continue
        try:
            t = load(name)
        except Exception:
            continue
        st = str(t.get("status") or "")
        if (not all_) and (not _inflight) and st not in PS_DEFAULT_STATES:
            continue
        pid = int(t.get("pid") or 0)
        out.append({"task_id": name, "id": name, "status": st, "pid": pid,
                    "pid_alive": bool(pid) and _pid_alive(pid),
                    "running_in_service": bool(_inflight),
                    "owner": str(t.get("created_by") or ""),
                    "parent": str(t.get("parent") or ""),
                    "kill_reason": str(t.get("kill_reason") or ""),
                    "quota": dict(t.get("quota") or {}),
                    "signal": read_signal(name),
                    "started_at": str(t.get("started_at") or ""),
                    "ended_at": str(t.get("ended_at") or ""),
                    "steps": len(t.get("steps") or []),
                    "dir": d})
    return out


def drop_progress_status(tid, status="paused"):
    """把 progress.jsonl 里某状态的行去掉（续跑前清 paused 行用）。

    为什么必须清：续跑行数是判据的一部分（2+N），paused 行留着会让「第 3 步续跑」在账上
    变成两条记录；而「跑到哪一步」真正的底账是 task.json 的步状态，不是这行。
    """
    p = progress_path(tid)
    try:
        with open(p, encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        return 0
    keep, dropped = [], 0
    for line in lines:
        s = line.strip()
        if not s:
            continue
        try:
            r = json.loads(s)
        except Exception:
            keep.append(s)
            continue
        if str(r.get("status") or "") == status:
            dropped += 1
            continue
        keep.append(s)
    if not dropped:
        return 0
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for s in keep:
            f.write(s + "\n")
    os.replace(tmp, p)
    return dropped

# ==== 2026-12-08（节点 50989bb3）：任务工作记忆 scratch.jsonl（只追加，可换页）====
# 与 task.json 是**两套写函数**，刻意不共用（spec 已知坑第 1 条）：
#   task.json 是整份状态，必须原子重写（_write_json_atomic：tmp + os.replace，读的人永远看到完整一份）；
#   scratch 是只追加的观测流，一次只加一行（_scratch_append：'a' 模式），并发写者互不覆盖。
# 把追加写套进原子重写会丢别人的行；把整份重写套到追加流上会把并发写者的行整段覆盖掉。别合并。
SCRATCH_CONTRACT = "spine-scratch/1"
SCRATCH_FILE = "scratch.jsonl"
SCRATCH_MAX_LINES = 200            # 超 200 行就换页（换页后 scratch.jsonl ≤ 201 行）
SCRATCH_MAX_BYTES = 64 * 1024      # 或超 64KB 就换页
SCRATCH_PAGE_N = 150               # 换页时把最老的 150 行压成一行 kind:rollup
SCRATCH_CAP_BYTES = 1024 * 1024    # 单任务观测总量上限（含已归档页的原始字节）：再超 → 拒写 scratch_full
SCRATCH_KINDS = ("obs", "instr", "rollup")
SCRATCH_SRCS = ("verb", "human")   # spec 行格式只给这两个来源；服务端不许自造 service（review m1）
SCRATCH_VALUE_MAX = 64 * 1024
SCRATCH_KEY_MAX = 200
SCRATCH_REPLACE_TRIES = 40         # os.replace 重试次数（WinError 5：被杀软/索引器短暂占着目标）

# 禁止存判断（spec 边界 + 她 12-01 定的那条线）：key 或 value 命中这些词就拒写。
# ASCII 按**词段**匹配（next_step 会命中 next，explain 不会命中 plan）——整词边界用 \b 会漏
# 下划线连接（\w 含 _），所以切成 [a-z0-9]+ 的词段再比；驼峰先拆（nextStep → next + step，
# review C2：整串匹配会把 nextStep 当「不是 next」放过去）。
_JUDGE_ASCII = ("next", "plan", "plans", "decide", "decides", "decided", "decision",
                "should", "verdict", "recommend", "recommendation")
# key 侧按**词根**拦（key 是标签，出现策略/计划/判断的字样就说明这条在装判断）；
# value 侧只拦**判词形态**（review C2 + 指挥者裁定 2）：裸「成功」「失败」放行——
# 动作回执 `{"ok":true,"effect":"点击成功"}`、窗口文本「保存失败」都是观测事实，必须能存。
_JUDGE_CJK_KEY = ("策略", "计划", "判断", "判定", "结论", "下一步", "成功", "失败", "应该",
                  "建议", "要不要", "该走", "哪条路", "走哪条", "选哪")
_JUDGE_CJK_VALUE = ("策略", "判断", "判定", "结论", "下一步", "成功判定", "失败判定", "是否成功",
                    "算不算成功", "成功吗", "失败吗", "成功还是失败", "要不要", "该走", "哪条路",
                    "走哪条", "选哪", "接着")
# value 侧**整串**判词（fix-3 m2，按 spec.md:11 字面口径）：去空白后整串恰好等于这些词 → 拒。
# 只按整串相等拦：`点击成功`、`保存失败`、`{"effect":"点击成功"}` 这类动作回执/窗口文本是观测事实，
# 必须放行（review-2 C2 的取舍）；一个格子里只写「成功」「失败」才是判断，不是观测。
_JUDGE_CJK_VALUE_BARE = ("成功", "失败", "成功判定", "失败判定")


class ScratchRefused(Exception):
    """scratch 拒写。reason 是给回执读的稳定标识（judgement_not_allowed / scratch_full / …）。"""

    def __init__(self, reason, why=""):
        self.reason = str(reason or "")
        self.why = str(why or "")
        Exception.__init__(self, "%s: %s" % (self.reason, self.why))


def scratch_path(tid):
    return os.path.join(task_dir(tid), SCRATCH_FILE)


def scratch_archive_path(tid, n):
    return os.path.join(task_dir(tid), "scratch-%d.jsonl.z" % int(n))


def _judge_segs(text):
    """把一段文本切成 ASCII 词段：驼峰/下划线/连写都拆（nextStep → next+step，plan_id → plan+id）。"""
    s = str(text or "")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", s)
    return re.findall(r"[a-z0-9]+", s.lower())


_ASCII_SUFFIXES = ("ation", "ings", "ing", "edly", "ed", "es", "s")


def _stem_ascii(w):
    """去词尾（recommended/decides/plans → recommend/decid/plan）：整串比对会漏掉词形变化。"""
    s = str(w or "")
    changed = True
    while changed:
        changed = False
        for suf in _ASCII_SUFFIXES:
            if len(s) - len(suf) >= 3 and s.endswith(suf):
                s = s[: -len(suf)]
                changed = True
    if len(s) > 3 and s.endswith("e"):
        s = s[:-1]
    return s


def _ascii_hit(segs):
    """在一组词段里找判断词：**整词相等**，词形只按 -ing/-ed/-s 这类词尾归一后相等。

    review-2 C2：不许双向 startswith、不许 len>=4 前缀匹配——那会把 planet 判成 plan、
    shoulder 判成 should，URL 里带 planet、控件类名带 shoulder-button 的正常观测全被拒。
    只有两条命中规则：`st == w`，或 `_stem_ascii(st) == _stem_ascii(w)`。
    代价：`planning`（→ plann）不再命中 plan，这是裁定 2 明确接受的取舍。
    """
    for w in _JUDGE_ASCII:
        ws = _stem_ascii(w)
        for st in segs:
            if st == w or _stem_ascii(st) == ws:
                return w
    return ""


def _judge_hit(key, value):
    """返回命中的判断词（空串＝没命中）。

    key 侧按**词根**拦（标签里出现策略/计划/判断的字样，或驼峰拆出 next/plan），
    value 侧两条：① 判词形态的子串（`成功判定`/`是否成功`/`next` 词段…）；
    ② **整串相等**的裸判词（去空白后恰好是「成功」「失败」「成功判定」「失败判定」）——
    按 spec.md:11 字面口径拒写（fix-3 m2）；子串式观测（`点击成功`/`保存失败`）照样放行。
    """
    k = str(key or "")
    hit = _ascii_hit(_judge_segs(k))
    if hit:
        return hit
    for w in _JUDGE_CJK_KEY:
        if w in k:
            return w
    if isinstance(value, str):
        vtxt = value
    else:
        try:
            vtxt = json.dumps(value, ensure_ascii=False)
        except Exception:
            vtxt = str(value)
    hit = _ascii_hit(_judge_segs(vtxt))
    if hit:
        return hit
    bare = vtxt.strip()
    if bare in _JUDGE_CJK_VALUE_BARE:
        return bare
    for w in _JUDGE_CJK_VALUE:
        if w in vtxt:
            return w
    return ""


class _ScratchLock(object):
    """scratch 的写锁（一行一个文件的追加也不能裸奔：两个写者同时判换页会各写一份归档）。

    用 O_CREAT|O_EXCL 建锁文件，带 pid；超过 stale_s 的锁视为死锁（写者被杀在那 0.0x 秒里）直接清掉。
    与 _write_json_atomic 的退避是两件事：那边抗的是 Windows 拒 replace，这边抗的是并发读改写。
    """

    def __init__(self, tid, timeout_s=8.0, stale_s=15.0):
        self.path = os.path.join(task_dir(tid), ".scratch.lock")
        self.timeout_s = timeout_s
        self.stale_s = stale_s
        self.fd = None

    def __enter__(self):
        if not os.path.isdir(os.path.dirname(self.path)):
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, ("%d" % os.getpid()).encode())
                return self
            except (FileExistsError, PermissionError):
                # Windows：O_EXCL 撞上「另一进程正在建/删这把锁」时抛的是 EACCES(PermissionError)
                # 而不是 EEXIST，4 进程并发写能把这条路径打出来（review-2 m2 的并发场景）。
                # 两种都按「锁被占」处理：等、判陈旧、超时才报 lock_timeout。
                try:
                    age = time.time() - os.path.getmtime(self.path)
                except OSError:
                    age = 0.0
                if age > self.stale_s:
                    try:
                        os.remove(self.path)
                    except OSError:
                        pass
                    continue
                if time.time() - t0 > self.timeout_s:
                    raise ScratchRefused("lock_timeout", "scratch 锁等不到：%s" % self.path)
                time.sleep(0.01)

    def __exit__(self, *_a):
        try:
            if self.fd is not None:
                os.close(self.fd)
        except OSError:
            pass
        try:
            os.remove(self.path)
        except OSError:
            pass
        return False


def _scratch_append(path, line):
    """只追加一行。这一条永远不重写文件——重写是 _scratch_page 的事。"""
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)


def _scratch_lines(tid):
    """原样读回每一行（非空），坏行不丢：调用方要能看见它坏了。"""
    try:
        with open(scratch_path(tid), "r", encoding="utf-8") as f:
            return [x for x in f.read().split("\n") if x.strip()]
    except FileNotFoundError:
        return []


def _scratch_rows(tid):
    out = []
    for line in _scratch_lines(tid):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def _scratch_seq(row):
    try:
        return int(row.get("seq") or 0)
    except Exception:
        return 0


def _next_archive_no(tid):
    n = 1
    while os.path.exists(scratch_archive_path(tid, n)):
        n += 1
    return n


def _size_of(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _scratch_replace(tmp, dst, tries=SCRATCH_REPLACE_TRIES):
    """os.replace 带有限重试（review m5）：Windows 上杀软/索引器短暂占着目标会 WinError 5。"""
    last = None
    for i in range(max(1, int(tries))):
        try:
            os.replace(tmp, dst)
            return i
        except OSError as e:
            last = e
            time.sleep(0.02 + 0.01 * i)
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise ScratchRefused("replace_failed", "替换 %s 失败（已重试 %d 次）：%r" % (dst, tries, last))


_ARCHIVE_CACHE = {}


def _scratch_archives(tid):
    """按页号排好的归档文件名（scratch-1.jsonl.z, scratch-2.jsonl.z, …）。"""
    d = task_dir(tid)
    if not os.path.isdir(d):
        return []
    out = []
    for x in os.listdir(d):
        m = re.match(r"^scratch-(\d+)\.jsonl\.z$", x)
        if m:
            out.append((int(m.group(1)), x))
    out.sort()
    return [x for _n, x in out]


def _archive_rows(tid, name):
    """读一页归档。归档落盘后不再改（页号递增、不覆盖），按 size+mtime 缓存，每页只解压一次。"""
    path = os.path.join(task_dir(tid), name)
    try:
        st = os.stat(path)
        ck = (int(st.st_size), int(st.st_mtime))
    except OSError:
        return []
    hit = _ARCHIVE_CACHE.get(path)
    if hit and hit[0] == ck:
        return hit[1]
    try:
        with open(path, "rb") as f:
            blob = zlib.decompress(f.read())
    except Exception:
        return []
    rows = []
    for line in blob.decode("utf-8", "replace").split("\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            rows.append(r)
    _ARCHIVE_CACHE[path] = (ck, rows)
    if len(_ARCHIVE_CACHE) > 128:
        for k in list(_ARCHIVE_CACHE)[:64]:
            _ARCHIVE_CACHE.pop(k, None)
    return rows


def _split_scratch(rows):
    """把 live 行拆成 (最新 rollup 行, 观测/指令行)。"""
    roll, fresh = None, []
    for r in rows:
        if str(r.get("kind") or "") == "rollup":
            roll = r
        else:
            fresh.append(r)
    return roll, fresh


def _rows_bytes(rows):
    return sum(len(json.dumps(r, ensure_ascii=False).encode("utf-8")) + 1 for r in rows)


def _rollup_of(head, arch_name, page_no, prev=None):
    """把**一整页**观测压成一行 rollup。

    value 带：n=本页行数、page=页号、archive=归档文件名、keys=本页 key 最新值、
    from_ts/to_ts/seq_from/seq_to，以及**累计**的 archived_rows / archived_bytes / pages。
    旧页的 keys 不再并进来（旧写法每次把全部 key 抄一遍 = O(n²) 的根因，review m7/C1）；
    跨页的 key 视图由「归档页扫描」回答。
    """
    keys = {}
    for r in head:
        k = str(r.get("key") or "")
        if k:
            keys[k] = r.get("value")
    seqs = [_scratch_seq(r) for r in head] or [0]
    ts = [int(r.get("t") or 0) for r in head] or [0]
    pv = (prev or {}).get("value") or {}
    return {"t": max(ts), "seq": max(seqs), "kind": "rollup", "key": "",
            "value": {"n": len(head), "page": int(page_no), "archive": arch_name,
                      "keys": keys, "from_ts": min(ts), "to_ts": max(ts),
                      "seq_from": min(seqs), "seq_to": max(seqs),
                      "archived_rows": int(pv.get("archived_rows") or 0) + len(head),
                      "archived_bytes": int(pv.get("archived_bytes") or 0) + _rows_bytes(head),
                      "pages": int(pv.get("pages") or 0) + 1}}


def _scratch_page(tid, fresh, prev=None, allow_partial=False):
    """换页：一页观测 → 独立的 scratch-<n>.jsonl.z；scratch.jsonl 重写成 新 rollup + 剩余行。

    - 归档一页一个文件、页号递增、不覆盖、不累积（review m7/C1：旧写法把全量历史每次都写一遍 = O(n²)）。
    - 行数触发（默认 allow_partial=False）：只压整页 150 行，fresh 不够 150 就不换（spec 判 3 的整页口径）。
    - 字节触发（allow_partial=True）：允许碎页——实际行数 <150 也整段归档，rollup.n 记**真实行数**
      （review-2 C3：单条 30KB 的大 value 攒不到 150 行就撞 64KB，不许把余量永久卡在 live 里）。
    - 两处落盘都走 _scratch_replace（WinError 5 重试，review m5）。
    返回 {"page": 页号, "n": 本页行数}。
    """
    if not fresh:
        return {"page": 0, "n": 0}
    if len(fresh) <= SCRATCH_PAGE_N and not allow_partial:
        return {"page": 0, "n": 0}
    take = min(len(fresh), SCRATCH_PAGE_N)
    head, rest = fresh[:take], fresh[take:]
    no = _next_archive_no(tid)
    arch = scratch_archive_path(tid, no)
    blob = ("\n".join(json.dumps(r, ensure_ascii=False) for r in head) + "\n").encode("utf-8")
    tmpz = arch + ".%d.tmp" % os.getpid()
    with open(tmpz, "wb") as f:
        f.write(zlib.compress(blob, 9))
    _scratch_replace(tmpz, arch)
    roll = _rollup_of(head, os.path.basename(arch), no, prev)
    p = scratch_path(tid)
    tmp = p + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(roll, ensure_ascii=False) + "\n")
        for r in rest:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    _scratch_replace(tmp, p)
    return {"page": no, "n": len(head)}


def mem_write(tid, key, value, kind="obs", src="verb"):
    """写一条工作记忆（追加一行）。**步骤执行侧就调这个函数**（序列.py 的步边界）。

    返回 {"ok":True, "scratch_contract":"spine-scratch/1", "seq":N, "t":毫秒, "lines":累计观测条数,
          "bytes":live 文件字节, "page":换页号, "paged_n":本页行数, "cursor":N}。
    这里**不给** "contract" 字段：回执契约标识（spine-receipt/1）由脊髓统 _receipt_wrap 的 setdefault
    补，任务层塞自己的值会把回执说成 spine-scratch/1（review C4）。
    拒写抛 ScratchRefused（judgement_not_allowed / scratch_full / value_too_large / key_invalid /
    kind_invalid / src_invalid）。
    只写 scratch.jsonl：**绝不碰 task.json**（判据 7）——状态机归 transition()，这里连读都不改。
    """
    tid = _safe_id(tid)
    kind = str(kind or "obs")
    if kind not in SCRATCH_KINDS or kind == "rollup":
        raise ScratchRefused("kind_invalid", "kind 只能是 obs/instr：%r" % (kind,))
    src = str(src or "").strip().lower()
    if src not in SCRATCH_SRCS:
        raise ScratchRefused("src_invalid", "src 只能是 verb/human：%r" % (src,))
    k = str(key if key is not None else "").strip()
    if not k:
        raise ScratchRefused("key_invalid", "key 不能是空的")
    if len(k) > SCRATCH_KEY_MAX:
        raise ScratchRefused("key_invalid", "key 超过 %d 字" % SCRATCH_KEY_MAX)
    hit = _judge_hit(k, value)
    if hit:
        raise ScratchRefused("judgement_not_allowed",
                             "key/value 命中判断词 %r：scratch 只存观测与指令，不存判断" % hit)
    try:
        vbytes = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    except Exception as e:
        raise ScratchRefused("value_invalid", "value 不能序列化：%r" % (e,))
    if vbytes > SCRATCH_VALUE_MAX:
        raise ScratchRefused("value_too_large", "单条 value %d 字节，超过 %d" % (vbytes, SCRATCH_VALUE_MAX))

    os.makedirs(task_dir(tid), exist_ok=True)
    p = scratch_path(tid)
    paged = {"page": 0, "n": 0}
    with _ScratchLock(tid):
        rows = _scratch_rows(tid)
        roll, fresh = _split_scratch(rows)
        fresh_bytes = _rows_bytes(fresh)
        # 换页判据只看**观测行**（rollup 那一行不占额度，review C1）：
        #   行数：超过 200 条 → 换页，仍要求凑出整页 150（spec 判 3 的整页口径）；
        #   字节：超过 64KB → 换页，**允许碎页**（review-2 C3：单条 30KB 的大 value 攒不满 150 行，
        #         不许把余量永久卡在 live 里，否则第 34 条就 scratch_full 且一次都没换页）。
        if fresh and fresh_bytes >= SCRATCH_MAX_BYTES:
            paged = _scratch_page(tid, fresh, roll, allow_partial=True)
        elif len(fresh) + 1 > SCRATCH_MAX_LINES and len(fresh) > SCRATCH_PAGE_N:
            paged = _scratch_page(tid, fresh, roll, allow_partial=False)
        if paged.get("page"):
            rows = _scratch_rows(tid)
            roll, fresh = _split_scratch(rows)
            fresh_bytes = _rows_bytes(fresh)
        last_t = max([int(r.get("t") or 0) for r in rows] or [0])
        last_seq = max([_scratch_seq(r) for r in rows] or [0])
        rec = {"t": max(int(time.time() * 1000), last_t + 1), "seq": last_seq + 1,
               "kind": kind, "key": k, "value": value, "src": src}
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        # 上限按**磁盘字节**算（live 文件 + 已归档页 zlib 文件）：归档是压缩过的，
        # 拿未压缩 JSON 字节算账会让 1334 条 700B 观测提前撞顶（review 判3 抖动就是这么来的）。
        disk = _size_of(p) + sum(_size_of(os.path.join(task_dir(tid), n)) for n in _scratch_archives(tid))
        if disk + len(line.encode("utf-8")) > SCRATCH_CAP_BYTES:
            # why 按**真实分支**写（review-2 C3）：本次确实换过页才说「换页后仍超」，
            # 没换页（字节没到触发点 / 无可归档行）就说「未换页即达上限」——回执不许说假话。
            if paged.get("page"):
                why = "换页后仍超 %d 字节上限（单任务），拒写不丢旧数据" % SCRATCH_CAP_BYTES
            else:
                why = ("未换页即达 %d 字节上限（单任务，本次未触发换页），拒写不丢旧数据"
                       % SCRATCH_CAP_BYTES)
            raise ScratchRefused("scratch_full", why)
        _scratch_append(p, line)
        pv = (roll or {}).get("value") or {}
        total = int(pv.get("archived_rows") or 0) + len(fresh) + 1
        nbytes = _size_of(p)
    return {"ok": True, "scratch_contract": SCRATCH_CONTRACT, "task_id": tid, "seq": rec["seq"],
            "t": rec["t"], "kind": kind, "key": k, "src": src, "lines": total, "bytes": nbytes,
            "page": paged["page"], "paged_n": paged["n"], "cursor": rec["seq"]}


def _rollup_brief(pv):
    """rollup 的摘要形状：不带 keys（一页 150 个 key × 几百字节 → 默认响应会到 100KB+）。"""
    if not pv:
        return None
    d = dict(pv)
    ks = d.pop("keys", None) or {}
    d["keys_n"] = len(ks)
    return d


def mem_read(tid, since=None, limit=0, full=False, keys=False):
    """读工作记忆。since 是**序号游标**（只回 seq > since），返回里的 cursor 可直接当下次的 since。

    **默认只给摘要 + 新游标**（review m2）：items 空，带 total / bytes / keys_n / cursor / archives。
    全量必须显式 full=1（= 归档页 + live 观测，按页号再按写入顺序）；keys=1 只多给合并后的 key 视图。
    keys 的合并顺序：先铺归档页（页号小→大），再按 live 顺序覆盖 —— 旧 key 换页后仍查得到。
    """
    tid = _safe_id(tid)
    rows = _scratch_rows(tid)
    roll, live = _split_scratch(rows)
    arch_names = _scratch_archives(tid)
    arch_rows = []
    for name in arch_names:
        arch_rows.extend(_archive_rows(tid, name))
    pv = (roll or {}).get("value") or {}
    cur = max([_scratch_seq(r) for r in rows] or [0])
    total = (int(pv.get("archived_rows") or 0) + len(live)) if roll else len(live)
    kv = {}
    for r in arch_rows + live:
        k = str(r.get("key") or "")
        if k:
            kv[k] = r.get("value")
    items = arch_rows + live
    if since is not None:
        try:
            lo = int(since)
        except (TypeError, ValueError):
            lo = 0
        items = [r for r in items if _scratch_seq(r) > lo]
    if limit and int(limit) > 0:
        items = items[:int(limit)]
    out = {"ok": True, "scratch_contract": SCRATCH_CONTRACT, "task_id": tid, "cursor": cur,
           "total": total, "matched": len(items), "count": 0, "items": [],
           "keys_n": len(kv), "lines": len(live), "lines_file": len(rows),
           "archives": len(arch_names), "pages": arch_names, "rollup": _rollup_brief(pv),
           "bytes": _size_of(scratch_path(tid)),
           "arch_bytes": sum(_size_of(os.path.join(task_dir(tid), n)) for n in arch_names),
           "cap_bytes": SCRATCH_CAP_BYTES,
           "items_omitted": max(0, total),
           "full_hint": "默认只给摘要与游标；要行加 full=1/--full（全量=归档页+live 观测）"}
    if keys or full:
        out["keys"] = kv
    if full:
        out["items"] = items
        out["count"] = len(items)
        out["items_omitted"] = 0
    return out


def mem_stats(tid):
    """统计。**一条命令直接回答「多少条」「多少键」**（review m4）：
    records=累计观测条数（含已归档页）、keys_n=累计键数、lines=live 观测行数、archives=归档页数。
    """
    tid = _safe_id(tid)
    rows = _scratch_rows(tid)
    roll, live = _split_scratch(rows)
    d = task_dir(tid)
    names = _scratch_archives(tid)
    pages = [{"file": n, "bytes": _size_of(os.path.join(d, n))} for n in names]
    kv = {}
    for n in names:
        for r in _archive_rows(tid, n):
            k = str(r.get("key") or "")
            if k:
                kv[k] = r.get("value")
    for r in live:
        k = str(r.get("key") or "")
        if k:
            kv[k] = r.get("value")
    pv = (roll or {}).get("value") or {}
    archived_rows = int(pv.get("archived_rows") or 0) if roll else 0
    records = archived_rows + len(live)
    return {"ok": True, "scratch_contract": SCRATCH_CONTRACT, "task_id": tid,
            "records": records,
            "keys_n": len(kv),
            "lines": len(live),
            "lines_file": len(rows),
            "cursor": max([_scratch_seq(r) for r in rows] or [0]),
            "rollups": 1 if roll else 0,
            "archived_rows": archived_rows,
            "archived_bytes": int(pv.get("archived_bytes") or 0),
            "archives": len(pages),
            "bytes": _size_of(scratch_path(tid)),
            "arch_bytes": sum(p["bytes"] for p in pages),
            "cap_bytes": SCRATCH_CAP_BYTES,
            "pages": pages,
            "rollup": _rollup_brief(pv)}
