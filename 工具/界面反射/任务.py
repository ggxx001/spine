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
import threading
import time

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

# 危险词优先用 恢复.py 的唯一口径（发布/提交/支付/下单/登录/删除）；读不到时用同一份副本兜底
try:
    import 恢复 as _恢复
    DANGER_WORDS = tuple(_恢复.DANGER_WORDS)
    WRITE_KINDS = set(_恢复.WRITE_KINDS)
except Exception:                                    # 单测/无同目录环境下的兜底（与 恢复.py:33/40-44 一致）
    _恢复 = None
    DANGER_WORDS = ("发布", "提交", "支付", "下单", "登录", "删除")
    WRITE_KINDS = {"click", "click_kind", "move", "scroll", "key", "type", "drag", "rclick", "dbl",
                   "msg", "window", "launch", "close_own", "close_window", "run", "ops", "seq",
                   "arc", "call", "post", "submit", "pay", "order", "login", "delete"}

__all__ = [
    "TASK_CONTRACT", "TASK_ROOT", "STATES", "TRANSITIONS", "DANGER_WORDS", "WRITE_KINDS",
    "PENDING", "RUNNING", "PAUSED", "FAILED", "DONE", "INTERRUPTED", "ZOMBIE", "IllegalTransition",
    "pid", "parent", "quota", "kill_reason", "signal", "set_runtime", "read_signal", "write_signal", "clear_signal",
    "index_path", "read_index", "upsert_index", "ps_rows", "drop_progress_status",
    "task_dir", "artifact_dir", "idem_key", "step_kind", "danger_of", "write_of", "norm_steps",
    "create", "load", "save", "exists", "transition", "append_progress", "read_progress",
    "done_steps", "summary", "resume_plan", "recent", "now",
    "STEP_STATES", "step_status_map", "step_status", "set_step_status",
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
        if k in WRITE_KINDS or k in ("wait", "stable", "expect", "gate", "run",
                                     "click_rel", "click_kind", "move"):
            return k
    return str(keys[0]) if keys else str(next(iter(step.keys())))


def idem_key(i, step):
    """步键 = sha256(序号 + 步内容规范化 JSON) 前 16 位。步内容不变 → 键不变（跨重启稳定）。"""
    blob = json.dumps({"i": int(i), "step": step}, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def danger_of(step):
    """危险步：显式 danger:true，或步文本含 恢复.DANGER_WORDS（子串匹配，宁可误判为交人）。"""
    if isinstance(step, dict) and step.get("danger") is True:
        return True
    try:
        text = json.dumps(step, ensure_ascii=False) if isinstance(step, dict) else str(step or "")
    except Exception:
        text = str(step or "")
    return any(w in text for w in DANGER_WORDS)


def write_of(step):
    """这一步是不是「会改界面」的写动作。恢复.WRITE_KINDS 是唯一口径，click_rel/click_kind/drag
    这类等价写法 恢复.py 里没有单列，这里按前缀补齐（只是任务侧的标注，不改 恢复 的任何语义）。"""
    k = step_kind(step)
    return k in WRITE_KINDS or k.startswith(("click", "dbl", "rclick", "drag", "move", "scroll", "key", "type"))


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
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    last = None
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
    """追加一行进度。mark_done=True 时先查重：该步已有一条 done 行就抛 ValueError（已 done 的步永不重跑），
    并把 task.json 里该步的 status 同步成 done（2026-12-07 m4：docstring 一直这么说，实现漏了这一步）。"""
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
    os.makedirs(task_dir(tid), exist_ok=True)
    with open(progress_path(tid), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
    if mark_done:
        try:
            set_step_status(tid, rec["i"], "done")
        except Exception:
            pass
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
    return {int(r.get("i") or 0) for r in read_progress(tid) if r.get("status") == "done"}


# ==== 步状态（2026-12-07 任务对象：中途被杀的步靠 task.json 的 running 表达）====
# 2026-12-07 fix5（M6）：删掉 "skipped"——全仓没有任何写入点，状态机也没有「跳过」这条边，
# 留着只会让人以为存在跳步语义。写这个字段的地方只有 序列.py 的 set_step_status 四处：
# running（步前）/ done / failed / human_required（含未执行退回 pending）。
STEP_STATES = ("pending", "running", "done", "failed", "human_required")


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
    """状态 + 步摘要 + 断点位置（服务 GET /job/<id> 直接用这个）。"""
    task = load(task_or_tid) if not isinstance(task_or_tid, dict) else task_or_tid
    tid = task["task_id"]
    rows = read_progress(tid)
    done = {int(r.get("i") or 0) for r in rows if r.get("status") == "done"}
    steps = task.get("steps") or []
    last = {}
    for r in rows:
        last[int(r.get("i") or 0)] = r
    st_sum = []
    for s in steps:
        i = int(s["i"])
        r = last.get(i) or {}
        st_sum.append({"i": i, "verb": s.get("verb"), "idem_key": s.get("idem_key"),
                       "danger": bool(s.get("danger")), "write": bool(s.get("write")),
                       "status": r.get("status") or s.get("status") or "pending",
                       "ms": r.get("ms") or 0,
                       "cls": r.get("cls") or "", "ok": bool(r.get("ok")) if r else None,
                       "gate": r.get("gate") or "", "verified": r.get("verified", None),
                       # 2026-12-07 fix5（M2）：行里有 executed 就照实透出，让「未执行」不再靠 cls 猜。
                       "executed": r.get("executed", None),
                       "why": r.get("why") or ""})
    nxt = next((int(s["i"]) for s in steps if int(s["i"]) not in done), None)
    return {"contract": TASK_CONTRACT, "task_id": tid, "status": task.get("status"),
            "created_at": task.get("created_at"), "updated_at": task.get("updated_at"),
            "version": task.get("version"), "total": len(steps), "done_n": len(done & {int(s["i"]) for s in steps}),
            "progress_lines": len(rows), "next_step": nxt, "steps": st_sum,
            "running_steps": [x["i"] for x in st_sum if x.get("status") == "running"],
            # 2026-12-07 fix5（M4）：原来报的是「计划里的危险步」（steps[].danger），不是「已交人的步」——
            # 25 步任务里 3 个危险步、只走到第 2 步就交人，这里也照样报三个。改成按步的实际状态过滤：
            # 只有真的停在 human_required 的步才进这个清单；「哪些步是危险步」看 steps[].danger。
            "human_required": [int(x["i"]) for x in st_sum if x.get("status") == "human_required"],
            "dir": task_dir(tid), "meta": task.get("meta") or {}}


def resume_plan(task_or_tid):
    """续跑计划：从第几步开始、跳过几步、剩余多少步、剩余里哪些是危险步。"""
    task = load(task_or_tid) if not isinstance(task_or_tid, dict) else task_or_tid
    tid = task["task_id"]
    done = done_steps(tid)
    steps = task.get("steps") or []
    pend = [s for s in steps if int(s["i"]) not in done]
    return {"task_id": tid, "from_step": (int(pend[0]["i"]) if pend else None),
            "skip_n": len(done), "pending_n": len(pend),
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
    """Windows：OpenProcess + GetExitCodeProcess==259(STILL_ACTIVE) 才算真活着。"""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong(0)
        ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
        return bool(ok) and int(code.value) == 259
    except Exception:
        return False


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
    """抢运行锁。返回 (ok, why)；拿不到 → (False, "another_runner")。"""
    try:
        os.makedirs(TASK_ROOT, exist_ok=True)
    except Exception:
        pass
    for _ in range(2):
        try:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "at": now(), "task_id": str(task_id or "")}, f)
            _LOCK["pid"] = os.getpid()
            try:
                import atexit
                atexit.register(release_run_lock)
            except Exception:
                pass
            return True, ""
        except FileExistsError:
            if lock_owner():
                return False, "another_runner"
            try:                                    # 锁主已死：清陈旧锁，再抢一次
                os.remove(LOCK_PATH)
            except Exception:
                pass
        except Exception as e:
            return False, "lock_error: %r" % (e,)
    return False, "another_runner"


def release_run_lock():
    """只释放自己拿的锁——别人的锁不许删。"""
    try:
        if int(lock_info().get("pid") or 0) == os.getpid():
            os.remove(LOCK_PATH)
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
    import time as _t
    t0 = _t.time()
    while True:
        try:
            fd = os.open(_INDEX_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if _t.time() - os.path.getmtime(_INDEX_LOCK) > 10:
                    os.remove(_INDEX_LOCK)
                    continue
            except Exception:
                pass
            if _t.time() - t0 > timeout_s:
                return False
            _t.sleep(0.02)
        except Exception:
            return False


def _index_unguard():
    try:
        os.remove(_INDEX_LOCK)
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


