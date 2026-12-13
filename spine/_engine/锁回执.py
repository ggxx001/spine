# 生成物，勿手改；源=工具/界面反射/锁回执.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
# 用途：**锁被占**（lock_blocked）与**闸门拒**（gate_blocked）两类回执的唯一构造器。
#       2026-12-13 修 core-lock-blocked-receipt-clones（P1）：
#       改前「拿不到独占权」这一种情况散在 18 处各自拼 dict —— 拒绝键叫 code/reason/why/
#       error/cls+gate/裸字符串；持锁者叫 owner/holder/runner_pid/lock_task_id/没有；
#       等待提示是 remaining_s（秒）/ expires_at（epoch）/ retry_after（秒）/ 一句中文/没有；
#       退出码 6/7/3/HTTP 409/没有。调用方没法用同一段代码判「该重试还是该报错」。
"""锁被占 / 闸门拒：回执的唯一构造器（叶子模块）。

设计约束：
- 只 import 标准库；不 import 脊髓统 / uiautomation / comtypes / 反射服务，可被任何层轻量导入。
- 一个类只给一个构造器：锁被占用 锁被占()，闸门拒用 闸门拒()。**两类不许合并**：
  锁被占有 holder，等它放手就能试；闸门拒没有 holder，等多久都不会自己变（要人让开/改权限）。
- 对外键名一个都不删：老调用方读 code / reason / owner / msg / error 的，靠 **扩展 原样保留。

统一字段（两类都有）：
    ok=False  state="failed"  kind=KIND_LOCK_BLOCKED|KIND_GATE_BLOCKED
    why=<一句人话>  holder=<持锁者|"">  retry_after_ms=<int|None>  retryable=<bool>
    waiter=<谁在等，也就是「坐」>  rc=RC_LOCK_BLOCKED|RC_GATE_BLOCKED

为什么 rc 只认一个数：
    动作.ps1 早就把 6 定义为「锁被占」（动作_本地.py:716 同口径），但归属表 / 租约另写 7，
    而 7 在动作层是**提权闸**（动作.ps1:41、动作_本地.py:707）。同一个 7 指两件事，
    读的人分不出「等它放手」还是「她没有授权」。所以锁被占统一 6，7 只留给提权闸。

CLI:
    python 锁回执.py --self-test     # 自证：同一构造下六字段稳定、两类互不串味
"""
import math
import time

# ================================================================ 常量（唯一来源）

KIND_LOCK_BLOCKED = "lock_blocked"
KIND_GATE_BLOCKED = "gate_blocked"

RC_LOCK_BLOCKED = 6          # 唯一退出码：CLI / 动作层看到「锁被占」只认这个数
RC_GATE_BLOCKED = 3          # 闸门拒（另一类，不许与上面合并）；3 是序列/闸门.py 一直在用的拒退出码
HTTP_LOCK_BLOCKED = 409      # 传输层：服务按 HTTP 回 409（老客户端按它重试），不是退出码

STATE_FAILED = "failed"
DEFAULT_RETRY_AFTER_MS = 5000    # 不知道该等多久时的保守值（与 反射服务._job_retry 旧口径一致）

# 老键名 → 这一类：认种类() 用它把改前的回执也认出来（迁移期兼容，不是第二套字段）
_LOCK_LEGACY = frozenset({"lock_blocked", "lock_busy", "owner_busy", "lease_denied",
                          "another_runner", "already_running", "lock_other_task",
                          "lock_error", "lock_timeout"})
_GATE_LEGACY = frozenset({"gate_blocked", "yield_gate", "gate_lock", "gate", "human_busy",
                          "permission_or_stop", "human_required"})

# 测试缝：剩余时间只走这一个时钟，自证时把它钉住就能拿到完全相同的数
_时钟 = time.time


def 剩余毫秒(截止时刻, 现在=None):
    """离「截止时刻」还有多少毫秒（向上取整成整秒再乘 1000，跨处比较不会差 1ms）。

    截止时刻为空/不可解析 → None（「不知道」不许写成 0，0 会被读成「现在就能试」）。
    """
    if 截止时刻 in (None, "", 0):
        return None
    try:
        left = float(截止时刻) - (float(_时钟()) if 现在 is None else float(现在))
    except (TypeError, ValueError):
        return None
    if left <= 0:
        return 0
    return int(math.ceil(left)) * 1000


def _默认为什么(东西, 准谁, 等多久可再试):
    """唯一的一句人话。各处的差别只许进 hint，不许进 why —— 否则调用方还是得按站点分辨。"""
    who = 准谁 or "另一个进程"
    what = ("「%s」" % 东西) if 东西 else ""
    if 等多久可再试 is None:
        return "%s正被 %s 占着；等它放手再试" % (what, who)
    return "%s正被 %s 占着（剩 %d 秒）；等它放手再试" % (what, who, int(等多久可再试) // 1000)


# ================================================================ 两个构造器

def 锁被占(坐, *, 准谁="", 等多久可再试=None, 为什么=None, 被占的东西="", rc=None, **扩展):
    """「拿不到独占权」的唯一回执。

    坐            谁在等（调用方自己的身份：owner 名 / 会话 / 任务 id）——各处唯一允许不同的字段
    准谁          现在持锁的人；不知道就留空（不许编一个）
    等多久可再试  毫秒；不知道传 None（字段保留、值为 None，不塞 0 冒充「马上能试」）
    为什么        只有站点能给出比默认句更准的话时才传
    被占的东西    窗口标题 / 租约 id 之类，只进默认句，不单独落字段
    扩展          老键名别名与站点私有字段（code / reason / owner / msg / error / hint / at …），
                  原样并进去，同名的以扩展为准（兼容优先）
    """
    ms = None if 等多久可再试 is None else max(0, int(等多久可再试))
    out = {
        "ok": False,
        "state": STATE_FAILED,
        "kind": KIND_LOCK_BLOCKED,
        "why": 为什么 or _默认为什么(被占的东西, 准谁, ms),
        "holder": str(准谁 or ""),
        "retry_after_ms": ms,
        "retryable": ms is not None,
        "waiter": str(坐 or ""),
        "rc": RC_LOCK_BLOCKED if rc is None else int(rc),
    }
    out.update(扩展)
    return out


def 闸门拒(坐, *, 为什么, 等多久可再试=None, rc=None, **扩展):
    """「闸门/规则不许我动」的唯一回执——**另一类**，不许与锁被占合并。

    没有 holder：拦住我的不是「谁占着」，是「现在不许」（她在用键鼠 / 没授权 / 规则不许）。
    默认 retryable=False：等下去不会自己变，得人让开或改权限。只有站点明确给了
    「过多久会重新判一次」（等多久可再试）才是 True。
    """
    ms = None if 等多久可再试 is None else max(0, int(等多久可再试))
    out = {
        "ok": False,
        "state": STATE_FAILED,
        "kind": KIND_GATE_BLOCKED,
        "why": 为什么,
        "holder": "",
        "retry_after_ms": ms,
        "retryable": ms is not None,
        "waiter": str(坐 or ""),
        "rc": RC_GATE_BLOCKED if rc is None else int(rc),
    }
    out.update(扩展)
    return out


# ================================================================ 读的人用这两个

def 认种类(r):
    """这份回执属于哪一类：KIND_LOCK_BLOCKED / KIND_GATE_BLOCKED / None。

    先认 kind（改后的唯一口径），再认老键名（改前的 code/reason/cls/gate/why 里那几种写法），
    于是老回执照样能分类，不必等下一个人来猜。
    """
    if not isinstance(r, dict):
        return None
    k = r.get("kind")
    if k in (KIND_LOCK_BLOCKED, KIND_GATE_BLOCKED):
        return k
    for key in ("code", "reason", "cls", "gate", "state", "error"):
        v = str(r.get(key) or "").strip()
        if v in _LOCK_LEGACY:
            return KIND_LOCK_BLOCKED
        if v in _GATE_LEGACY:
            return KIND_GATE_BLOCKED
    w = str(r.get("why") or "")
    for tag in _LOCK_LEGACY:
        if tag in w:
            return KIND_LOCK_BLOCKED
    for tag in _GATE_LEGACY:
        if tag in w:
            return KIND_GATE_BLOCKED
    return None


def 该重试(r):
    """调用方唯一要问的一句：现在该等还是该报错。

    锁被占且知道要等多久 → True（退避后原样重试）；闸门拒 / 不知道等多久 → False
    （别原地循环；要么问人，要么改参数）。
    """
    if 认种类(r) != KIND_LOCK_BLOCKED:
        return False
    ms = r.get("retry_after_ms")
    return isinstance(ms, int) and not isinstance(ms, bool) and ms >= 0


def 退出码(r):
    """这一类回执该用哪个退出码：锁被占 6，闸门拒 2，别的照抄 rc。"""
    k = 认种类(r)
    if k == KIND_LOCK_BLOCKED:
        return RC_LOCK_BLOCKED
    if k == KIND_GATE_BLOCKED:
        return RC_GATE_BLOCKED
    try:
        return int(r.get("rc"))
    except (TypeError, ValueError):
        return 1


# ================================================================ 自证

def _self_test():
    import json
    坐法 = [("会话-A", "inv-A"), ("会话-B", "inv-A"), ("任务-t9", "inv-A")]
    rows = []
    for 坐, 准 in 坐法:
        rows.append(锁被占(坐, 准谁=准, 等多久可再试=61000, 被占的东西="靶窗",
                          code="owner_busy", hint="叫它的会话 /release"))
    core = ("ok", "state", "kind", "why", "holder", "retry_after_ms")
    base = {k: rows[0][k] for k in core}
    bad = [r for r in rows[1:] if {k: r[k] for k in core} != base]
    g = 闸门拒("会话-A", 为什么="她 0.2 秒前还在动键鼠", code="gate")
    out = {
        "ok": not bad,
        "core": base,
        "only_waiter_differs": [r["waiter"] for r in rows],
        "lock_rc": RC_LOCK_BLOCKED,
        "gate_rc": RC_GATE_BLOCKED,
        "classes_disjoint": 认种类(rows[0]) != 认种类(g),
        "gate_retryable": 该重试(g),
        "lock_retryable": 该重试(rows[0]),
        "legacy_still_classified": 认种类({"ok": False, "code": "owner_busy"}) == KIND_LOCK_BLOCKED,
        "rc7_is_not_lock": 退出码({"ok": False, "kind": KIND_LOCK_BLOCKED}) == 6,
        "gate": g,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["ok"] and out["classes_disjoint"] and out["gate_retryable"] is False else 1


if __name__ == "__main__":
    import sys
    if "--self-test" in sys.argv[1:]:
        sys.exit(_self_test())
    print(__doc__ or "python 锁回执.py --self-test")
    sys.exit(2)
