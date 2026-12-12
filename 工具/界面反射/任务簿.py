# -*- coding: utf-8 -*-
"""任务簿（2026-12-10，节点 18c1995f）：任务三件套的读写与恢复语义。

边界（照 intention.md / spec.md 抄下来，改代码前先看这三条）：
  1. `plan.json` 由**外部**写，脊髓只读：本模块里没有任何 write 到 plan.json 的代码路径
     （`load_plan` 只 open "r"；`plan_digest` 只 stat + 读字节算 sha256）。脊髓不生成计划、
     不改计划、不替人判断某一步该不该做。
  2. `steps.jsonl` / `receipt.jsonl` **只追加**：一行一次 `os.write`（O_APPEND），旧行永不改写。
     唯一会动已有内容的地方是「坏行隔离」——坏行搬进 `steps.jsonl.bad`（追加），
     `steps.jsonl` 用「临时文件 + os.replace」留成 1..N 连续好前缀。这是 spec 第 4 条要求的恢复动作。
  3. 恢复语义以「1..N 连续前缀」为准：遇到第一处断点（坏行 / seq 不连续 / 空洞），
     它后面的行全部当坏行，**不跳过空洞继续跑**。理由：跳洞会把「第 4 步没做成」变成
     「第 5 步做了」，那是替人判断顺序，越界。实现就是 break：第一处坏行之后不再尝试
     匹配 expect，余下每行一律判 `after_break` 进坏行（`_parse_rows`）。
  4. **先落回执、后落步行；恢复时按回执补行，绝不重放**（2026-12-10 复审 finding 4，
     `click`/`type` 重放＝对她屏幕的二次动作）。回执是「动作真的发生过」的证据，步行是
     「这一步记在计划第几条」。两者之间被 `taskkill /F` 打断时：回执已有 → `_backfill_from_receipts`
     按回执里的 `step_seq` 把那一步的步行补出来（标 `"recovered":"receipt"`），**不重新执行**。
     反过来的顺序（先步行后回执）会把「动作发生过」这件事丢掉，所以不采用。
     仍未消除的窗口：动作执行中（回执还没落）被杀 → 那一步没有任何证据，下次会重跑一次
     （动作级 at-least-once，需要幂等令牌才能闭合；本模块不替人判断）。
  5. **同 task_id 串行**：`start/step/close` 先抢 `<ROOT>\<task_id>\steps.jsonl.lock`
     （`O_CREAT|O_EXCL`），抢不到直接 `reason=busy` rc=4 且一步都不执行；残锁（持有者 pid
     已不在，或锁龄 >120s）可以强取，并在这次调用的 `warning` 里写明是哪一条。`status`
     非阻塞取锁，抢不到就只读（不隔离坏行、不补行），避免看盘把正在跑的那份记录判坏。

落盘形状（`ROOT` = `工具\界面反射\任务\`，测试可整体替换成本地临时目录）：
    <ROOT>\<task_id>\plan.json      外部写
    <ROOT>\<task_id>\steps.jsonl    每行 {seq, ts, step_id, verb, outcome, receipt_ref}
                                    （按回执补齐的行另带 "recovered":"receipt"）
    <ROOT>\<task_id>\receipt.jsonl  每行一条完整回执；行里带 "seq"（== 行号），
                                    步行的 `receipt_ref` 就是它的 seq
    <ROOT>\<task_id>\steps.jsonl.bad 坏行隔离区（原始行原样追加，不做二次编码）
    <ROOT>\<task_id>\steps.jsonl.lock 同任务串行锁（pid+ts 一行；进程异常退出会留残锁，
                                     >120s 后可强取）
    <ROOT>\<task_id>\closed.json    `task close` 的标记（辅助文件，不在三件套里；
                                    删它 = `task close --undo`）

执行器：`run_verb()` 是**唯一**的动作出口，默认实现刻意不是新写的第三套执行器——它把
`sys.argv` 换成 `[脊髓统.py, verb, *args]` 再调 `脊髓统.main()`，即复用脊髓统自己的动词
执行路径（STOP 闸 / 租约预检 / 归属守卫 / 规则检查 / 统一回执全都在那条路上）。
"""
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)                     # D:\嘎嘎大鱼

# 测试把它整体替换成临时目录；函数内部一律走 _root()，不在导入期固化。
ROOT = os.path.join(HERE, "任务")

PLAN_NAME = "plan.json"
STEPS_NAME = "steps.jsonl"
RECEIPT_NAME = "receipt.jsonl"
BAD_NAME = "steps.jsonl.bad"
CLOSED_NAME = "closed.json"
LOCK_NAME = "steps.jsonl.lock"
LOCK_STALE_S = 120.0          # 锁龄超过这个秒数＝持有者已死（或卡死），可强取

STEP_FIELDS = ("seq", "step_id", "verb", "outcome", "receipt_ref")
_ID_RE = re.compile(r"^[\w.\-]{1,64}$", re.U)

# 执行器里不许出现的动词：task 会递归回本模块（自己驱动自己＝无限套娃）。
_SELF_VERBS = ("task",)


class 簿错(Exception):
    """带 reason / rc 的簿错误：task_cmd 直接把它翻成回执的 reason 与退出码。"""

    def __init__(self, reason, msg="", rc=2):
        Exception.__init__(self, msg or reason)
        self.reason = str(reason)
        self.msg = str(msg or reason)
        self.rc = int(rc)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _root():
    return ROOT


def _safe_id(tid):
    tid = str(tid or "").strip()
    if not tid:
        raise 簿错("bad_task_id", "task_id 不能为空")
    if not _ID_RE.match(tid) or ".." in tid:
        raise 簿错("bad_task_id", "task_id 只能用字母/数字/汉字/._-，1..64 字：%r" % (tid,))
    return tid


def tdir(tid, create=False):
    d = os.path.join(_root(), _safe_id(tid))
    if create:
        os.makedirs(d, exist_ok=True)
    return d


def plan_path(tid):
    return os.path.join(tdir(tid), PLAN_NAME)


def steps_path(tid):
    return os.path.join(tdir(tid), STEPS_NAME)


def receipt_path(tid):
    return os.path.join(tdir(tid), RECEIPT_NAME)


def bad_path(tid):
    return os.path.join(tdir(tid), BAD_NAME)


def closed_path(tid):
    return os.path.join(tdir(tid), CLOSED_NAME)


def lock_path(tid):
    return os.path.join(tdir(tid), LOCK_NAME)


def _lock_info(path):
    """读锁文件里的 `pid=<x> ts=<iso>`（读不动就回空串）。"""
    try:
        with open(path, "rb") as f:
            return f.read(200).decode("utf-8", "replace").strip().replace("\r", " ").replace("\n", " ")
    except OSError:
        return ""


def _lock_age(path):
    try:
        return max(0.0, time.time() - os.stat(path).st_mtime)
    except OSError:
        return None


def _lock_pid(path):
    """从锁文件内容里取 pid；取不到回 0。"""
    info = _lock_info(path)
    for tok in info.split():
        if tok.startswith("pid="):
            try:
                return int(tok[4:])
            except (TypeError, ValueError):
                return 0
    return 0


def _pid_alive(pid):
    """进程还活着吗（Windows 走 OpenProcess/GetExitCodeProcess，别的平台 os.kill(pid,0)）。

    为什么必须判活：`taskkill /F` 打掉的驱动进程会留下锁文件；只按「锁龄 >120s」定性的话，
    被强杀后 120 秒内的续跑全被判 busy——判定 2/4 要的「杀掉、重启、接着跑」就断了。
    这里 pid 已死就立刻认定残锁、清掉，pid 还活着才让调用方等或撤。
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong(0)
            if not k.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == 259               # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    except Exception:
        return False


class _Lock(object):
    """同一 task_id 的串行锁：`steps.jsonl.lock`，`O_CREAT|O_EXCL` 抢。

    抢不到就是 `reason=busy` rc=4，调用方**一步都不执行**（复审 finding 3：两个进程各自
    从第 1 步跑，后一套已执行记录会被下一次 status 当坏行挪进 `.bad`，台账里看不出
    「同一动作执行过两次」）。

    残锁认定（任一成立即强取，`stale_taken=True` + `stale_why` 写清是哪一条）：
      · 锁文件里的 pid 已经不在了（`taskkill /F` 打掉驱动的常见收尾）；
      · 锁龄 > `LOCK_STALE_S`（120s，防 pid 被复用的极端情况）。
    """

    def __init__(self, tid):
        self.tid = _safe_id(tid)
        self.path = lock_path(tid)
        self.held = False
        self.stale_taken = False
        self.stale_why = ""

    def __enter__(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        except OSError:
            pass
        for attempt in (0, 1):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                owner = _lock_info(self.path)
                age = _lock_age(self.path)
                opid = _lock_pid(self.path)
                why = ""
                if attempt == 0:
                    if opid and not _pid_alive(opid):
                        why = "持有者 pid=%d 已不在，清残锁" % opid
                    elif age is not None and age > LOCK_STALE_S:
                        why = "锁龄 %.0fs > %.0fs，按陈旧强取" % (age, LOCK_STALE_S)
                if why:
                    try:
                        os.remove(self.path)
                    except OSError:
                        pass
                    self.stale_taken = True
                    self.stale_why = why
                    continue
                raise 簿错("busy",
                          "任务 %s 正被别的进程驱动：锁 %s（%s，龄 %.0fs）；等它结束，"
                          "或确认那个进程死了再删锁"
                          % (self.tid, self.path, owner or "内容读不出",
                             age if age is not None else -1.0), rc=4)
            else:
                try:
                    os.write(fd, ("pid=%d ts=%s\n" % (os.getpid(), _now())).encode("utf-8"))
                finally:
                    os.close(fd)
                self.held = True
                return self
        raise 簿错("busy", "抢不到锁：%s" % self.path, rc=4)

    def __exit__(self, *exc):
        if self.held:
            try:
                os.remove(self.path)
            except OSError:
                pass
            self.held = False
        return False


def _try_lock(tid):
    """非阻塞取锁：拿到回 (lock, "")，拿不到回 (None, 原因)。`status` 走这条。"""
    lk = _Lock(tid)
    try:
        lk.__enter__()
    except 簿错 as e:
        return None, e.msg
    return lk, ""


# ─────────────────────────────── plan.json（只读） ───────────────────────────────

def load_plan(tid):
    """只读读入 plan.json 并做结构校验。**不写、不改、不补字段。**

    校验只管「能不能拿来驱动」：task_id 一致、steps 非空、每步有 id/verb、args 是 dict|list。
    不管「该不该做这件事」——那是人的判断。
    """
    tid = _safe_id(tid)
    p = plan_path(tid)
    if not os.path.exists(p):
        raise 簿错("task_not_found",
                  "没有 %s（计划由外部写，脊髓不生成：先写 plan.json 再 task start）" % p)
    try:
        with open(p, "r", encoding="utf-8") as f:
            plan = json.load(f)
    except Exception as e:
        raise 簿错("plan_unreadable", "plan.json 读不动：%s" % e)
    if not isinstance(plan, dict):
        raise 簿错("plan_bad", "plan.json 顶层必须是对象")
    if plan.get("task_id") and str(plan.get("task_id")) != tid:
        raise 簿错("plan_bad", "plan.json 的 task_id=%r 与目录 %r 不一致"
                             % (plan.get("task_id"), tid))
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise 簿错("plan_bad", "plan.json 的 steps 必须是非空数组")
    seen = set()
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            raise 簿错("plan_bad", "第 %d 步不是对象" % i)
        sid = str(s.get("id") or "").strip()
        if not sid:
            raise 簿错("plan_bad", "第 %d 步缺 id" % i)
        if sid in seen:
            raise 簿错("plan_bad", "step id 重复：%r" % sid)
        seen.add(sid)
        vb = str(s.get("verb") or "").strip()
        if not vb:
            raise 簿错("plan_bad", "第 %d 步(%s) 缺 verb" % (i, sid))
        if vb in _SELF_VERBS:
            raise 簿错("plan_bad", "第 %d 步(%s) 的 verb=%r 会让任务驱动自己"
                                  % (i, sid, vb))
        a = s.get("args")
        if a is not None and not isinstance(a, (dict, list, tuple)):
            raise 簿错("plan_bad", "第 %d 步(%s) 的 args 只能是对象或数组" % (i, sid))
    return plan


def plan_digest(tid):
    """plan.json 的指纹：sha256 + mtime_ns + 字节数。只读（判定 5 用的就是这三个数）。"""
    p = plan_path(tid)
    try:
        st = os.stat(p)
        with open(p, "rb") as f:
            data = f.read()
    except OSError as e:
        return {"exists": False, "error": str(e)}
    return {"exists": True, "sha256": hashlib.sha256(data).hexdigest(),
            "mtime_ns": int(st.st_mtime_ns), "bytes": len(data)}


# ─────────────────────────── 追加写与读回（steps / receipt） ───────────────────────────

def _append_line(path, obj):
    """一行一次 os.write：被 taskkill /F 打断时最多丢本行，绝不改到上一行。"""
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        mv = memoryview(data)
        while mv:
            n = os.write(fd, mv)
            if n <= 0:
                break
            mv = mv[n:]
    finally:
        os.close(fd)


def _seam_on(key):
    """测试缝总闸：必须 `SPINE_TEST_MODE=1`，且当前进程不是服务进程。

    复审 finding 8：`SPINE_TASKBOOK_CRASH_AT` 原来只要环境变量在就生效，而它是**服务链路里
    可达**的开关——任何把环境变量带进服务进程的脚本都会让 `task step` 在那一步必死，死法正是
    「回执已落、步行半条」。双闸之后：`SPINE_TEST_MODE` 不为 1、或 argv[0] 是 `反射服务.py`
    （服务进程）时都不触发；触发时先往 stderr 打一行 `TEST SEAM …`，事后能分辨这是缝不是真故障。
    """
    v = os.environ.get(key, "").strip()
    if not v:
        return ""
    if os.environ.get("SPINE_TEST_MODE", "").strip() != "1":
        return ""
    me = os.path.basename(str(sys.argv[0] or "")).lower()
    if "反射服务" in me or "reflect" in me:
        return ""
    return v


def _crash_mid_line(path, obj, seq=""):
    """测试缝：写第 N 行时只落半行就 abort，复现 `taskkill /F` 正好落在写盘中间那一刻。

    只在 `SPINE_TEST_MODE=1` 且 `SPINE_TASKBOOK_CRASH_AT=<seq>` 命中时触发（见 `_seam_on`），
    默认关闭；落盘形态与真被强杀一致（一行被截断、没有换行、JSON 不全）。
    """
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    half = data[: max(1, len(data) // 2)]
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, half)
    finally:
        os.close(fd)
    sys.stderr.write("TEST SEAM CRASH AT %s（半行已落 %d/%d 字节，非真故障）\n"
                     % (seq, len(half), len(data)))
    sys.stderr.flush()
    os._exit(137)


def _seam_half_write(path, obj, seq=""):
    """测试缝（给「真 taskkill 打进去」用）：先落半行 + fsync，sleep，再落余下。

    不是 abort：进程在 sleep 窗口里等外部 `taskkill /F`。这样截断是**真强杀**造成的，
    但窗口是固定 6 秒、可复现的（复审 §三提的最小成本补法：真杀能落进 ~150 字节 os.write
    中间的窗口几乎为 0）。只在 `SPINE_TEST_MODE=1` 下生效。
    """
    data = (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    half = data[: max(1, len(data) // 2)]
    try:
        sleep_s = float(os.environ.get("SPINE_TASKBOOK_SEAM_SLEEP", "6") or 6)
    except (TypeError, ValueError):
        sleep_s = 6.0
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, half)
        os.fsync(fd)
        sys.stderr.write("TEST SEAM HALF WRITE AT %s（半行 %d/%d 字节已 fsync，等 %.1fs 真杀）\n"
                         % (seq, len(half), len(data), sleep_s))
        sys.stderr.flush()
        time.sleep(sleep_s)
        os.write(fd, data[len(half):])
    finally:
        os.close(fd)


def _append_raw(path, text):
    data = text.encode("utf-8")
    if not data.endswith(b"\n"):
        data += b"\n"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        mv = memoryview(data)
        while mv:
            n = os.write(fd, mv)
            if n <= 0:
                break
            mv = mv[n:]
    finally:
        os.close(fd)


def _read_text(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace"), True
    except FileNotFoundError:
        return "", False


def _split_lines(text):
    lines = text.split("\n")
    tail_no_newline = bool(text) and not text.endswith("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines, tail_no_newline


def _rewrite_lines(path, rows):
    """用「临时文件 + os.replace」把 steps.jsonl 收成好前缀。只在隔离坏行时走这里。"""
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        for r in rows:
            f.write((json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _count_lines(path):
    text, _ok = _read_text(path)
    if not text:
        return 0
    lines, tail = _split_lines(text)
    return len(lines) + (1 if tail else 0)


def _parse_rows(tid):
    """把 steps.jsonl 解析成 (好行, 坏行, meta)。纯读，不写盘。

    断点语义（复审 finding 5：文档承诺「不跳洞」，实现原先只是「expect 不前移」）：
    **第一处坏行之后就不再尝试匹配**，余下每一行一律判 `after_break` 计入坏行。这样
    「半行 4 + 一条 seq=4 的合法行」不会被采信成第 4 步——坏行之后的行是不是真的，读的人
    没法判定，替它猜就是替人判断顺序。
    """
    text, exists = _read_text(steps_path(tid))
    lines, tail_no_newline = _split_lines(text)
    rows, bad = [], []
    expect = 1
    broken = ""
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if broken:
            bad.append({"line": i, "raw": s[:400], "why": "after_break"})
            continue
        why = ""
        rec = None
        if not s:
            why = "blank"
        else:
            try:
                obj = json.loads(s)
            except Exception as e:
                obj, why = None, "json:%s" % str(e)[:80]
            if isinstance(obj, dict):
                miss = [k for k in STEP_FIELDS if k not in obj]
                if miss:
                    why = "missing:" + ",".join(miss)
                elif obj.get("seq") != expect:
                    why = "seq:%r!=%d" % (obj.get("seq"), expect)
                else:
                    rec = obj
            elif obj is not None:
                why = "not_object"
        if rec is None:
            bad.append({"line": i, "raw": s[:400], "why": why})
            broken = why or "bad"
        else:
            rows.append(rec)
            expect += 1
    meta = {"exists": exists, "lines": len(lines), "tail_no_newline": tail_no_newline,
            "bytes": len(text.encode("utf-8")), "broken_at": broken}
    return rows, bad, meta


def _backfill_from_receipts(tid, rows, write=True):
    """把「回执已落、步行缺行」的那一步按回执补出来，**绝不重跑**（复审 finding 4）。

    场景：`task step` 先落回执（动作真的发生过）、后落步行；两步之间被 `taskkill /F` 打断 →
    盘上只有回执。原来的实现下次从那一步重来，`click`/`type` 就是对她屏幕的第二次动作。
    这里按回执里的 `step_seq` 补一行步行（`recovered:"receipt"`），seq 连续、`receipt_ref`
    指向那条回执本身，所以「每条已执行行的 receipt_ref 都能在 receipt.jsonl 找到同序号行」仍成立。
    """
    added = []
    try:
        rs = read_receipts(tid)
    except Exception:
        return added
    try:
        plan_steps = load_plan(tid).get("steps") or []
    except Exception:
        plan_steps = []
    want = len(rows) + 1
    for r in rs.get("rows") or []:
        try:
            ss = int(r.get("step_seq"))
        except (TypeError, ValueError):
            continue
        if ss != want:
            continue
        sid = str(r.get("step_id") or "")
        vb = ""
        if 0 <= ss - 1 < len(plan_steps):
            vb = str(plan_steps[ss - 1].get("verb") or "")
            sid = sid or str(plan_steps[ss - 1].get("id") or "")
        try:
            ref = int(r.get("seq"))
        except (TypeError, ValueError):
            ref = 0
        row = {"seq": ss, "ts": _now(), "step_id": sid, "verb": vb,
               "outcome": ("done" if r.get("ok") is not False else "failed"),
               "receipt_ref": ref, "recovered": "receipt"}
        if write:
            _append_line(steps_path(tid), row)
        rows.append(row)
        added.append(row)
        want += 1
    return added


def recover(tid, write=True):
    """读 steps.jsonl 并（默认）顺手做坏行隔离 + 按回执补行。返回 {rows, bad, warnings, meta}。

    write=False 时只读不落盘（`task list` 走这条，扫一遍几十个任务不改任何文件）。
    幂等：坏行搬走之后 steps.jsonl 只剩好前缀，再跑一次没有坏行可搬；补出来的行已经是
    正常步行，再跑一次不会再补。
    """
    tid = _safe_id(tid)
    rows, bad, meta = _parse_rows(tid)
    warnings = []
    if bad:
        warnings.append("steps.jsonl: %d 行坏/断，已隔离到 %s（第一处 line=%d why=%s）"
                        % (len(bad), BAD_NAME, bad[0]["line"], bad[0]["why"]))
        if write:
            for b in bad:
                _append_raw(bad_path(tid), b["raw"])
            _rewrite_lines(steps_path(tid), rows)
    elif meta.get("tail_no_newline"):
        warnings.append("steps.jsonl: 末行没有换行（可能被强杀截断），但内容完整、已按有效行读入")
    if write:
        added = _backfill_from_receipts(tid, rows, write=True)
        if added:
            warnings.append("steps.jsonl: 第 %s 步的回执已在盘上但步行缺失（写盘时被打断），"
                            "已按回执补齐、不重放" % ",".join(str(r["seq"]) for r in added))
    else:
        added = []
    return {"rows": rows, "bad": bad, "warnings": warnings, "meta": meta,
            "parsed_n": len(rows) - len(added), "recovered": added}


def read_steps(tid):
    return recover(tid, write=True)["rows"]


def read_receipts(tid):
    """receipt.jsonl 逐行解析；坏行不隔离（它是回执的留底，改它等于改证据），只报告。

    每行自带 `seq` 字段（`step()` 落盘时写的就是它自己的行号，复审 finding 7）；`seq` 落地
    之前写的老回执没有这个键，按物理行号补，并标 `seq_src:"line"`，别把两种来源混成一种。
    """
    text, exists = _read_text(receipt_path(tid))
    lines, _tail = _split_lines(text)
    out, bad = [], []
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception as e:
            bad.append({"line": i, "why": "json:%s" % str(e)[:80]})
            continue
        if not isinstance(obj, dict):
            bad.append({"line": i, "why": "not_object"})
            continue
        if not isinstance(obj.get("seq"), int):
            obj["seq"] = i
            obj["seq_src"] = "line"          # 老回执：没有落盘时的 seq，按行号推
        out.append(obj)
    return {"rows": out, "bad": bad, "exists": exists, "lines": len(lines)}


# ──────────────────────────────── 执行器（复用既有路径） ────────────────────────────────

def _args_to_argv(args):
    """plan 里的 args 支持两种写法：
       列表 → 原样当 CLI token；对象 → {key: value} 展开成 `--key value`（True 只留开关、
       False/None 整条丢掉）。"""
    if not args:
        return []
    if isinstance(args, (list, tuple)):
        return [str(a) for a in args]
    out = []
    for k, v in args.items():
        flag = k if str(k).startswith("-") else "--" + str(k)
        if v is True:
            out.append(flag)
        elif v is None or v is False:
            continue
        else:
            out.append(flag)
            out.append(str(v))
    return out


def run_verb(verb, args=None, timeout_s=None):
    """默认执行器：进程内复用脊髓统的动词执行路径。

    换 sys.argv 再调 `脊髓统.main()`——STOP 闸、租约预检、归属守卫、规则检查、统一回执
    全在 main→_main_impl 那条既有路上，任务簿这里一个都不重写。
    返回 (rc, receipt_dict, meta)。
    """
    verb = str(verb or "").strip()
    if not verb:
        raise 簿错("bad_step_verb", "步骤没有 verb")
    if verb in _SELF_VERBS:
        raise 簿错("bad_step_verb", "步骤 verb=%r 会让任务驱动自己" % verb)
    argv = ["脊髓统.py", verb] + _args_to_argv(args)
    import 脊髓统 as S          # 延迟导入：任务簿被别的工具 import 时不拖 600KB 进来
    old = sys.argv
    t0 = time.time()
    sys.argv = argv
    try:
        rc, blob = S.main()
    finally:
        sys.argv = old
    ms = int((time.time() - t0) * 1000)
    try:
        rec = json.loads(blob) if isinstance(blob, str) else blob
    except Exception:
        rec = None
    if not isinstance(rec, dict):
        rec = {"ok": rc == 0, "raw": (blob if isinstance(blob, str) else str(blob))[:800]}
    return int(rc), rec, {"ms": ms, "argv": argv[1:]}


# ─────────────────────────────────── 五个动作 ───────────────────────────────────

def start(tid, owner=""):
    """校验 plan.json 并把任务目录准备好（建空 steps.jsonl / receipt.jsonl）。

    不执行任何一步：`start` 只把任务「登记成可驱动」，真正动手是 `task step`。
    plan.json 一个字节都不碰（判定 5）。
    """
    tid = _safe_id(tid)
    plan = load_plan(tid)
    lk = _Lock(tid)
    lk.__enter__()
    try:
        return _start_locked(tid, owner, plan)
    finally:
        lk.__exit__(None, None, None)


def _start_locked(tid, owner, plan):
    d = tdir(tid, create=True)
    for nm in (STEPS_NAME, RECEIPT_NAME):
        p = os.path.join(d, nm)
        if not os.path.exists(p):
            with open(p, "wb"):
                pass
    if os.path.exists(closed_path(tid)):
        raise 簿错("closed", "任务 %s 已经 close 过；要续跑先 task close %s --undo" % (tid, tid))
    got = recover(tid, write=True)
    total = len(plan["steps"])
    done_n = len(got["rows"])
    nxt = done_n + 1
    return {
        "ok": True, "verb": "task", "sub": "start", "task_id": tid,
        "goal": str(plan.get("goal") or ""), "total": total,
        "done_n": done_n, "done": total > 0 and done_n >= total,
        "next_step": nxt if nxt <= total else None,
        "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
        "task_state": _state(done_n, total, False),
        "warning": got["warnings"], "plan": plan_digest(tid), "dir": d,
        "owner": owner or "",
    }


def _state(done_n, total, is_closed):
    if is_closed:
        return "closed"
    if total <= 0:
        return "empty"
    if done_n <= 0:
        return "planned"
    if done_n >= total:
        return "done"
    return "running"


def status(tid, full=False):
    """一个任务的断点视图。`next_step` / `next_step_id` 是判定 2、4 要读的那两个数。

    无锁也在**别的进程正驱动这个任务**时（`steps.jsonl.lock` 在）照常给读数，只是改成只读：
    不搬坏行、不按回执补行，并在 `locked/lock_owner/warning` 里说明——查看不该被驱动卡住，
    但查看也不许替驱动改盘。
    """
    tid = _safe_id(tid)
    plan = load_plan(tid)
    total = len(plan["steps"])
    lk, busy = _try_lock(tid)
    try:
        got = recover(tid, write=bool(lk))         # 恢复语义：坏行顺手隔离（持锁时）
    finally:
        if lk:
            lk.__exit__(None, None, None)
    rows = got["rows"]
    done_n = len(rows)
    is_closed = os.path.exists(closed_path(tid))
    nxt = done_n + 1
    if busy:
        got["warnings"].append("另一进程正在驱动任务 %s（%s）：本次只读，未隔离坏行、未按回执补行"
                               % (tid, busy))
    view = {
        "ok": True, "verb": "task", "sub": "status", "source": "taskbook",
        "task_id": tid, "goal": str(plan.get("goal") or ""),
        "total": total, "done_n": done_n, "done": done_n >= total and total > 0,
        "locked": bool(busy), "lock_owner": busy or "",
        "next_step": nxt if nxt <= total else None,
        "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
        "task_state": _state(done_n, total, is_closed),
        "closed": is_closed,
        "parsed_n": got.get("parsed_n", done_n),
        "recovered": [{"seq": r.get("seq"), "step_id": r.get("step_id"),
                       "receipt_ref": r.get("receipt_ref")} for r in got.get("recovered") or []],
        "warning": got["warnings"], "bad_lines": len(got["bad"]),
        "dir": tdir(tid), "plan": plan_digest(tid),
        "steps": [{"seq": r.get("seq"), "step_id": r.get("step_id"),
                   "step_verb": r.get("verb"), "outcome": r.get("outcome"),
                   "receipt_ref": r.get("receipt_ref"), "ts": r.get("ts")} for r in rows],
        "last": ({"seq": rows[-1].get("seq"), "step_id": rows[-1].get("step_id"),
                  "step_verb": rows[-1].get("verb"), "outcome": rows[-1].get("outcome"),
                  "receipt_ref": rows[-1].get("receipt_ref")} if rows else None),
    }
    if is_closed:
        try:
            with open(closed_path(tid), "r", encoding="utf-8") as f:
                view["closed_info"] = json.load(f)
        except Exception:
            pass
    if full:
        view["plan_snapshot"] = plan
        view["step_rows"] = list(rows)
        rs = read_receipts(tid)
        view["receipt_lines"] = rs["lines"]
        view["receipt_bad"] = rs["bad"]
    return view


def step(tid, n=1, run=None):
    """驱动一步（或 --n N 步）。每一步：执行 → 落回执 → 落步行；失败就停在那儿，不重试、不跳过。

    落盘顺序是「先回执、后步行」，恢复时靠回执里的 `step_seq` 把缺的步行补出来
    （见 `_backfill_from_receipts`），**不重放**：回执已经在盘上就说明动作真的发生过了，
    重跑一次就是对她屏幕的第二次 click/type。

    整个驱动过程持有 `steps.jsonl.lock`：同一 task_id 的第二个驱动进程拿不到锁会在**执行第一步
    之前**就以 `reason=busy` rc=4 失败，不会出现两套已执行记录、也不会把后一套当坏行挪 `.bad`。
    """
    tid = _safe_id(tid)
    plan = load_plan(tid)                      # 只读校验，放在持锁之前（plan 不接受任何写入）
    total = len(plan["steps"])
    if os.path.exists(closed_path(tid)):
        raise 簿错("closed", "任务 %s 已经 close；要续跑先 task close %s --undo" % (tid, tid))
    try:
        n = max(1, int(n or 1))
    except (TypeError, ValueError):
        n = 1
    lk = _Lock(tid)
    lk.__enter__()                             # 抢不到就是 簿错("busy", …, rc=4)：一步都不执行
    try:
        got = recover(tid, write=True)
        rows = got["rows"]
        if lk.stale_taken:
            got["warnings"].append("锁 %s 残着（%s），本次已清掉接手" % (LOCK_NAME, lk.stale_why))
        results = []
        for _k in range(n):
            idx = len(rows) + 1
            if idx > total:
                break
            sd = plan["steps"][idx - 1]
            sid = str(sd.get("id") or "")
            vb = str(sd.get("verb") or "")
            rc, rec, meta = (run or run_verb)(vb, sd.get("args"))
            rec = dict(rec or {})
            rec.setdefault("ok", rc == 0)
            outcome = "done" if (rc == 0 and rec.get("ok") is not False) else "failed"
            payload = dict(rec)
            ref = _count_lines(receipt_path(tid)) + 1
            payload.update({"seq": ref, "task_id": tid, "step_seq": idx,
                            "step_id": sid, "from": "task.step"})
            _append_line(receipt_path(tid), payload)       # ① 动作证据先落盘
            row = {"seq": idx, "ts": _now(), "step_id": sid, "verb": vb,
                   "outcome": outcome, "receipt_ref": ref}
            _crash_at = _seam_on("SPINE_TASKBOOK_CRASH_AT")
            if _crash_at and _crash_at == str(idx):
                _crash_mid_line(steps_path(tid), row, str(idx))   # 不返回：模拟写盘中途被强杀
            _half_at = _seam_on("SPINE_TASKBOOK_HALF_AT")
            if _half_at and _half_at == str(idx):
                _seam_half_write(steps_path(tid), row, str(idx))  # 半行落盘后等真 taskkill
            else:
                _append_line(steps_path(tid), row)            # ② 步行后落盘
            rows.append(row)
            results.append({"seq": idx, "step_id": sid, "step_verb": vb, "outcome": outcome,
                            "receipt_ref": ref, "rc": rc, "ms": meta.get("ms"),
                            "state": payload.get("state"), "why": payload.get("why")})
            if outcome != "done":
                break
        done_n = len(rows)
        nxt = done_n + 1
        is_done = total > 0 and done_n >= total
        if results:
            ok = all(r["outcome"] == "done" for r in results)
        else:
            ok = is_done                            # 全部步已完成时再调 step：ok=true + done=true
        if results:
            why = ""
        elif is_done:
            why = "全部 %d 步已完成，没有可执行的步" % total
        else:
            why = "没有可执行的步"
        return {
            "ok": ok,
            "verb": "task", "sub": "step", "task_id": tid,
            "total": total, "done_n": done_n, "done": is_done,
            "next_step": nxt if nxt <= total else None,
            "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
            "task_state": _state(done_n, total, False),
            "warning": got["warnings"], "results": results,
            "why": why,
            "plan": plan_digest(tid),
        }
    finally:
        lk.__exit__(None, None, None)


def close(tid, note="", owner="", undo=False):
    """给任务盖一个「收工」标记（closed.json）。--undo 只删这个标记，不动三件套。"""
    tid = _safe_id(tid)
    if undo:
        p = closed_path(tid)
        had = os.path.exists(p)
        if had:
            os.remove(p)
        return {"ok": True, "verb": "task", "sub": "close", "task_id": tid,
                "closed": False, "undo": True, "had_marker": had}
    load_plan(tid)                                  # 校验任务真的存在
    lk = _Lock(tid)
    lk.__enter__()
    try:
        return _close_locked(tid, note, owner)
    finally:
        lk.__exit__(None, None, None)


def _close_locked(tid, note, owner):
    got = recover(tid, write=True)
    plan = load_plan(tid)
    total = len(plan["steps"])
    done_n = len(got["rows"])
    info = {"task_id": tid, "closed_at": _now(), "done_n": done_n, "total": total,
            "note": str(note or ""), "by": str(owner or "")}
    tmp = closed_path(tid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, closed_path(tid))
    return {"ok": True, "verb": "task", "sub": "close", "task_id": tid, "closed": True,
            "done_n": done_n, "total": total, "pending": max(0, total - done_n),
            "task_state": _state(done_n, total, True), "info": info,
            "warning": got["warnings"]}


def list_tasks(include_closed=False, full=False):
    """扫 `任务\` 下所有子目录，给每个任务的摘要（不写盘：recover(write=False)）。"""
    root = _root()
    out = []
    try:
        names = [d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]
    except OSError:
        names = []
    for name in names:
        d = os.path.join(root, name)
        if not (os.path.exists(os.path.join(d, PLAN_NAME))
                or os.path.exists(os.path.join(d, STEPS_NAME))):
            continue
        is_closed = os.path.exists(os.path.join(d, CLOSED_NAME))
        if is_closed and not include_closed:
            continue
        item = {"task_id": name, "closed": is_closed}
        got = {"rows": [], "warnings": []}
        try:
            with open(os.path.join(d, PLAN_NAME), "r", encoding="utf-8") as f:
                plan = json.load(f)
            steps = plan.get("steps") or []
            item["goal"] = str(plan.get("goal") or "")
            item["total"] = len(steps)
        except Exception as e:
            item["total"] = None
            item["warning"] = ["plan 读不动：%s" % str(e)[:120]]
            steps = []
        try:
            got = recover(name, write=False)
            item["done_n"] = len(got["rows"])
            if got["warnings"]:
                item.setdefault("warning", []).extend(got["warnings"])
            if item.get("total") is not None:
                item["next_step"] = (item["done_n"] + 1) if item["done_n"] < item["total"] else None
                item["task_state"] = _state(item["done_n"], item["total"], is_closed)
        except Exception as e:
            item.setdefault("warning", []).append("steps 读不动：%s" % str(e)[:120])
        if full:
            item["steps"] = [{"seq": r.get("seq"), "step_id": r.get("step_id"),
                              "step_verb": r.get("verb"), "outcome": r.get("outcome"),
                              "receipt_ref": r.get("receipt_ref")} for r in got["rows"]]
        out.append(item)
    out.sort(key=lambda x: (x.get("closed", False), str(x.get("task_id"))))
    return {"ok": True, "verb": "task", "sub": "list", "count": len(out), "tasks": out,
            "root": root}


# ───────────────────────────────── 自检（手工排查用） ─────────────────────────────────

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="任务簿自检：看三件套、做恢复、跑一步")
    ap.add_argument("action", nargs="?", default="list",
                    choices=["list", "status", "start", "step", "close", "digest"])
    ap.add_argument("task_id", nargs="?", default="")
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    try:
        if a.action == "list":
            r = list_tasks(include_closed=a.all, full=a.full)
        elif a.action == "digest":
            r = {"ok": True, "task_id": a.task_id, "plan": plan_digest(a.task_id)}
        elif a.action == "start":
            r = start(a.task_id)
        elif a.action == "status":
            r = status(a.task_id, full=a.full)
        elif a.action == "step":
            r = step(a.task_id, n=a.n)
        else:
            r = close(a.task_id, note=a.note, undo=a.undo)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        sys.exit(0 if r.get("ok") else 1)
    except 簿错 as e:
        print(json.dumps({"ok": False, "reason": e.reason, "why": e.msg}, ensure_ascii=False))
        sys.exit(e.rc)
