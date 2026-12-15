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
import threading
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)                     # D:\嘎嘎大鱼

# 2026-12-13（act-four-lock-and-pid-impls）：文件锁与判活的唯一实现（叶子模块）。
if HERE not in sys.path:
    sys.path.insert(0, HERE)                     # 被 spec 加载时同目录未必在 sys.path 上
import 锁 as _文件锁
import 账本 as _账本      # 追加 / 序号 / 坏行判据 / 修账的唯一实现（账本.py）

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
    """进程还活着吗。实现已收口到 `锁.pid_alive`（2026-12-13，act-four-lock-and-pid-impls）。

    为什么必须判活：`taskkill /F` 打掉的驱动进程会留下锁文件；只按「锁龄 >120s」定性的话，
    被强杀后 120 秒内的续跑全被判 busy——判定 2/4 要的「杀掉、重启、接着跑」就断了。
    这里保留薄壳只因为别处按名字调它；口径（问不出来＝不在）与原实现一致。
    """
    return _文件锁.pid_alive(pid, on_error=False)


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
        # 口径原样：死 pid 立刻清（120s 内也能续跑）、活 pid 只有锁龄 >120s 才清、
        # 判陈旧最多判 1 次、EACCES 不许咽（raise 出去）。实现走 `锁.acquire`。
        h = _文件锁.acquire(
            self.path, attempts=2, stale_s=LOCK_STALE_S, stale_live_pid_s=LOCK_STALE_S,
            stale_max_probes=1, assume_stale_without_age=False,
            check_pid=True, self_pid_stale=False, poll_s=0.0,
            retry_on_busy=False, eacces="raise", mode=0o644,
            content="pid=%d ts=%s\n" % (os.getpid(), _now()))
        if not h:
            owner = _lock_info(self.path)
            age = _lock_age(self.path)
            raise 簿错("busy",
                       "任务 %s 正被别的进程驱动：锁 %s（%s，龄 %.0fs）；等它结束，"
                       "或确认那个进程死了再删锁"
                       % (self.tid, self.path, owner or "内容读不出",
                          age if age is not None else -1.0), rc=4)
        self._token = h.token
        self.held = True
        self.stale_taken = bool(h.stale_taken)
        self.stale_why = h.stale_why or ""
        return self

    def __exit__(self, *exc):
        if self.held:
            try:
                _文件锁.release(self.path, getattr(self, "_token", ""), retries=3)
            except Exception:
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
    """一行一次 os.write：被 taskkill /F 打断时最多丢本行，绝不改到上一行。

    实现收口到 `账本.append_row`（2026-12-13，债 flow-two-append-ledgers）；分隔符仍然是
    紧凑的 `(",", ":")` —— 这是盘上字节格式，`任务.py` 那边用的是 json 默认（带空格），
    两边不能互换，所以分隔符由调用方传。
    """
    # 行尾 CRLF：老实现是 os.open（没带 O_BINARY）＋ os.write，CRT 文本模式把 "\n" 翻成
    # "\r\n"。这是盘上字节格式，不是风格。
    return _账本.append_row(path, obj, separators=(",", ":"), eol="\r\n")


def _append_raw(path, text):
    """原样追加一段（坏行搬去 .bad 用；不做二次编码）。行尾同 _append_line（CRLF）。"""
    return _账本.append_text(path, text, eol="\r\n")


def _read_text(path):
    try:
        return _账本.read_text(path)
    except OSError:
        return "", False


def _split_lines(text):
    return _账本.split_lines(text)


def _rewrite_lines(path, rows):
    """整份重写（tmp + fsync + os.replace）：读者永远看到旧账或新账，不会看到半个文件。"""
    return _账本.rewrite_rows(path, rows)


def _count_lines(path):
    return _账本.count_lines(path)


def _parse_rows(tid):
    """读 steps.jsonl → (rows, bad, meta)；只认 1..N 连续前缀，第一处坏行之后全判 after_break。

    判据与措辞都在 `账本.scan_seq`（"blank"/"json:…"/"missing:…"/"seq:%r!=%d"/"not_object"/
    "after_break"）；`STEP_FIELDS` 是任务簿自己的必填字段表，账本不知道也不该知道。
    """
    return _账本.scan_seq(steps_path(tid), required=STEP_FIELDS, seq_field="seq", start=1)


def _backfill_from_receipts(tid, rows, write=True):
    """把「回执已落、步行缺行」的那一步按回执补出来，**绝不重跑**（复审 finding 4）。

    场景：`task step` 先落回执（动作真的发生过）、后落步行；两步之间被 `taskkill /F` 打断 →
    盘上只有回执。原来的实现下次从那一步重来，`click`/`type` 就是对她屏幕的第二次动作。
    这里按回执里的 `step_seq` 补一行步行（`recovered:"receipt"`），`seq` 是尝试行号（连续 1..N），
    `step_seq` 记计划步索引、`receipt_ref` 指向那条回执本身。

    失败/未知（ok 缺失或 None、rc 非 0）的回执补成 failed/unknown 行，**不推进计划索引**，
    下一步仍是那一格，可以重试；补行不改写已有行。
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
    all_receipts = _receipt_map(rs.get("rows") or [])
    used = set()
    for r in rows:
        try:
            used.add(int(r.get("receipt_ref")))
        except (TypeError, ValueError):
            pass
    for r in rs.get("rows") or []:
        try:
            ref = int(r.get("seq"))
        except (TypeError, ValueError):
            continue
        if ref in used:
            continue
        try:
            ss = int(r.get("step_seq"))
        except (TypeError, ValueError):
            continue
        done_n = _progress(rows, all_receipts)
        if ss != done_n + 1:
            continue
        sid = str(r.get("step_id") or "")
        vb = ""
        if 0 <= ss - 1 < len(plan_steps):
            vb = str(plan_steps[ss - 1].get("verb") or "")
            sid = sid or str(plan_steps[ss - 1].get("id") or "")
        row = {"seq": len(rows) + 1, "ts": _now(), "step_id": sid, "verb": vb,
               "outcome": _outcome_from_receipt(r),
               "receipt_ref": ref, "recovered": "receipt", "step_seq": ss}
        if write:
            _append_line(steps_path(tid), row)
        rows.append(row)
        added.append(row)
        used.add(ref)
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
            _账本.isolate(steps_path(tid), bad, bad_path(tid), rows)   # 先搬坏行，再重写好前缀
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


def _receipt_map(tid_or_rows):
    """回执按 seq 建索引（传入 tid 或已读出的回执行列表）。"""
    try:
        raw = read_receipts(tid_or_rows).get("rows") if isinstance(tid_or_rows, str) else tid_or_rows
    except Exception:
        raw = []
    out = {}
    for r in raw or []:
        try:
            out[int(r.get("seq"))] = r
        except (TypeError, ValueError, AttributeError):
            pass
    return out


def _row_step_seq(row):
    """步行对应的计划步索引：新行用 step_seq；老行（无此字段）按 seq 兼容。"""
    try:
        v = row.get("step_seq")
        return int(row.get("seq") if v is None else v)
    except (TypeError, ValueError, AttributeError):
        return 0


def _outcome_from_receipt(rec):
    """回执 → 步行 outcome（三态，缺证据时不判成功也不判失败）。

    done 只认 ok is True 且 rc 是整数 0；ok is False 或 rc 是整数且非 0 → failed；
    其余（ok 缺失/None、rc 缺失/None/非整数）→ unknown。
    没有 rc 的回执（含历史回执）证明不了成功：ok 是 verb 自报的，rc 才是执行器读数；
    它也可能来自「回执已落、步行未落」的崩溃窗口，这里一律落 unknown（可重试）。
    老步行（无 step_seq）配老回执（无 rc）的兼容只放在 `_row_success` 里。
    """
    if not isinstance(rec, dict):
        return "unknown"
    ok = rec.get("ok")
    rc = rec.get("rc")
    rc_int = type(rc) is int
    if ok is True and rc_int and rc == 0:
        return "done"
    if ok is False or (rc_int and rc != 0):
        return "failed"
    return "unknown"


def _row_success(row, receipts):
    """一行是否算「这步已完成」：outcome=done + 对应回执 ok is True 且 rc==0。

    历史兼容只给老步行（无 step_seq、非回执补行）：旧 step 只有 rc==0 才把 outcome
    写成 done，那份步行自带证明；回执补行的行没有这层背书，无 rc 回执一律不认。
    """
    if not isinstance(row, dict) or row.get("outcome") != "done":
        return False
    try:
        ref = int(row.get("receipt_ref"))
    except (TypeError, ValueError):
        return False
    rec = receipts.get(ref) if isinstance(receipts, dict) else None
    if not isinstance(rec, dict):
        return False
    if rec.get("ok") is not True:
        return False
    if "rc" in rec:
        rc = rec.get("rc")
        return type(rc) is int and rc == 0
    # 老回执没有 rc：只信老步行（旧 step 写 done 时已查过 rc==0），不认回执补行
    return "step_seq" not in row and not row.get("recovered")


def _progress(rows, receipts):
    """已成功步骤数（done_n）：只数按计划前缀推进、且通过 _row_success 的步。

    失败/未知行留在 rows 里（尝试行），但停在当前索引不再前进。
    """
    done = 0
    for r in rows:
        if _row_step_seq(r) == done + 1 and _row_success(r, receipts):
            done += 1
    return done


def _pending_outcome(rows, done_n):
    """当前停在的那一格最近一次尝试的 outcome（failed/unknown/空）。"""
    last = ""
    for r in rows:
        if _row_step_seq(r) == done_n + 1:
            last = str(r.get("outcome") or "")
    return last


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


_ARGV_LOCK = threading.Lock()


def run_verb(verb, args=None, timeout_s=None):
    """默认执行器：进程内复用脊髓统的动词执行路径。返回 (rc, receipt_dict, meta)。

    **为什么让「簿记模块」反向依赖最上层 CLI**（债 act-taskbook-runverb-mutates-argv 问的就是这个）：
    一步动作要过的关——STOP 闸、`--help` 出口、参数闸、句柄/租约/归属守卫、规则检查、统一回执
    ——全在 `脊髓统.main()→_main_impl()` 那条既有路上。任务簿要是自己再实现一遍，就是第二份
    闸门；改造它们、或者只抄其中几段，都会让「task step 走的关」与「她手动敲命令走的关」分叉。
    分层的代价比不上闸门分叉的代价，所以这里刻意倒置，并且只在这一处倒置。

    **并发**：`_main_impl()` 读 `sys.argv`，所以换 argv 这一段必须独占——`_ARGV_LOCK` 把
    「换 argv → 调 main → 还原」整段框起来。以前没有这把锁，同一进程里两个 step 并发时，
    后一个的 argv 会在前一个 `_main_impl()` 跑到一半时把它换掉，于是两个 step 各自拿到对方
    的动词/参数（回执里的 verb 与 step 对不上，且不报错）。跨进程不用锁：各自一份 sys.argv。

    **argv 一定还原**：`finally` 里无条件 `sys.argv = old`（异常路径也走这条）。
    """
    verb = str(verb or "").strip()
    if not verb:
        raise 簿错("bad_step_verb", "步骤没有 verb")
    if verb in _SELF_VERBS:
        raise 簿错("bad_step_verb", "步骤 verb=%r 会让任务驱动自己" % verb)
    argv = ["脊髓统.py", verb] + _args_to_argv(args)
    import 脊髓统 as S          # 延迟导入：任务簿被别的工具 import 时不拖 600KB 进来
    t0 = time.time()
    with _ARGV_LOCK:
        old = sys.argv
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
    rows = got["rows"]
    done_n = _progress(rows, _receipt_map(tid))
    nxt = done_n + 1
    return {
        "ok": True, "verb": "task", "sub": "start", "task_id": tid,
        "goal": str(plan.get("goal") or ""), "total": total,
        "done_n": done_n, "attempts_n": len(rows),
        "done": total > 0 and done_n >= total,
        "next_step": nxt if nxt <= total else None,
        "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
        "task_state": _state(done_n, total, False, _pending_outcome(rows, done_n)),
        "warning": got["warnings"], "plan": plan_digest(tid), "dir": d,
        "owner": owner or "",
    }


def _state(done_n, total, is_closed, pending_outcome=""):
    if is_closed:
        return "closed"
    if total <= 0:
        return "empty"
    if done_n >= total:
        return "done"
    if pending_outcome == "failed":
        return "failed"
    if pending_outcome == "unknown":
        return "unknown"
    if done_n <= 0:
        return "planned"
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
    done_n = _progress(rows, _receipt_map(tid))
    is_closed = os.path.exists(closed_path(tid))
    nxt = done_n + 1
    if busy:
        got["warnings"].append("另一进程正在驱动任务 %s（%s）：本次只读，未隔离坏行、未按回执补行"
                               % (tid, busy))
    view = {
        "ok": True, "verb": "task", "sub": "status", "source": "taskbook",
        "task_id": tid, "goal": str(plan.get("goal") or ""),
        "total": total, "done_n": done_n, "attempts_n": len(rows),
        "done": done_n >= total and total > 0,
        "locked": bool(busy), "lock_owner": busy or "",
        "next_step": nxt if nxt <= total else None,
        "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
        "task_state": _state(done_n, total, is_closed, _pending_outcome(rows, done_n)),
        "closed": is_closed,
        "parsed_n": got.get("parsed_n", len(rows)),
        "recovered": [{"seq": r.get("seq"), "step_id": r.get("step_id"),
                       "receipt_ref": r.get("receipt_ref")} for r in got.get("recovered") or []],
        "warning": got["warnings"], "bad_lines": len(got["bad"]),
        "dir": tdir(tid), "plan": plan_digest(tid),
        "steps": [{"seq": r.get("seq"), "step_seq": _row_step_seq(r),
                   "step_id": r.get("step_id"),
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
        receipts = _receipt_map(tid)
        if lk.stale_taken:
            got["warnings"].append("锁 %s 残着（%s），本次已清掉接手" % (LOCK_NAME, lk.stale_why))
        results = []
        for _k in range(n):
            idx = _progress(rows, receipts) + 1
            if idx > total:
                break
            sd = plan["steps"][idx - 1]
            sid = str(sd.get("id") or "")
            vb = str(sd.get("verb") or "")
            rc, rec, meta = (run or run_verb)(vb, sd.get("args"))
            rec = dict(rec or {})
            ok_v = rec.get("ok")            # 缺失/None 保持未知，不当成功
            outcome = _outcome_from_receipt({"ok": ok_v, "rc": rc})
            payload = dict(rec)
            ref = _count_lines(receipt_path(tid)) + 1
            payload.update({"seq": ref, "task_id": tid, "step_seq": idx,
                            "step_id": sid, "from": "task.step",
                            "rc": rc, "ok": ok_v})
            _append_line(receipt_path(tid), payload)       # ① 动作证据先落盘
            row_seq = len(rows) + 1                        # 尝试行号：1..N 连续（账本.scan_seq）
            row = {"seq": row_seq, "ts": _now(), "step_id": sid, "verb": vb,
                   "outcome": outcome, "receipt_ref": ref, "step_seq": idx}
            # 2026-12-14（债 act-taskbook-test-seam-in-prod）：原来这里有三行「为测崩溃而真崩」的
            # 测试缝（SPINE_TASKBOOK_CRASH_AT/HALF_AT → _crash_mid_line 里 os._exit(137)、
            # _seam_half_write 里 sleep 6s）。它们已经把定义删掉了、调用还在，于是 task step
            # 一走到这里就是 NameError——比「缝留在生产模块」更糟。缝一律不进生产路径：
            # 要测「写盘中途被强杀」由测试自己起子进程，在 _append_line 前后人为 taskkill。
            _append_line(steps_path(tid), row)                # ② 步行后落盘
            rows.append(row)
            receipts[ref] = payload
            results.append({"seq": idx, "row_seq": row_seq, "step_id": sid, "step_verb": vb,
                            "outcome": outcome, "receipt_ref": ref, "rc": rc,
                            "ok": ok_v, "ms": meta.get("ms"),
                            "state": payload.get("state"), "why": payload.get("why")})
            if outcome != "done":
                break
        done_n = _progress(rows, receipts)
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
            "total": total, "done_n": done_n, "attempts_n": len(rows), "done": is_done,
            "next_step": nxt if nxt <= total else None,
            "next_step_id": (str(plan["steps"][nxt - 1].get("id") or "") if nxt <= total else None),
            "task_state": _state(done_n, total, False, _pending_outcome(rows, done_n)),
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
    done_n = _progress(got["rows"], _receipt_map(tid))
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
            item["done_n"] = _progress(got["rows"], _receipt_map(name))
            item["attempts_n"] = len(got["rows"])
            if got["warnings"]:
                item.setdefault("warning", []).extend(got["warnings"])
            if item.get("total") is not None:
                item["next_step"] = (item["done_n"] + 1) if item["done_n"] < item["total"] else None
                item["task_state"] = _state(item["done_n"], item["total"], is_closed,
                                            _pending_outcome(got["rows"], item["done_n"]))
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
