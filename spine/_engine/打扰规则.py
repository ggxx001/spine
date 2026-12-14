# 生成物，勿手改；源=工具/界面反射/打扰规则.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""打扰策略里那几个纯函数：判 epoch、判 tag 对不对得上、算多久没用过。

2026-12-14（act-handeye-god-module）：从 `手眼.py` 搬出来的第一刀——只搬**没有 I/O、没有全局可变状态**
的三个函数 + 两张常量表。手眼.py 因此少 60 行「策略」代码，`click_checked`/`watch`/`should_surface`
继续 import 这里的函数（手眼里保留同名转发，调用点一行不改）。

没搬的：`_epoch()`（发 HTTP 问服务要 epoch，有 I/O）、`should_surface()`（读策略文件）、
`record_watch()`/`_save_policy()`（写盘）——那些属于「打扰策略的副作用」，搬它们要先定「策略状态存哪」。
"""

import datetime as _dt

TAG_ALIAS = {
    "dsh": ["deepseek harness", "deepseek"],
    "b站": ["bilibili", "哔哩哔哩"],
    "剪映": ["capcut", "剪映专业版"],
}

STALE_DAYS = 30


def ep_verdict(e0, e1):
    """(环境有没有变, 说明)。e0=点前，e1=点后；任一是 None 说明读不到，不硬判。

    注意「读不到」返回的是 **False + 一句说明**，不是 None——调用方要按说明里的字面判断
    「是没变还是没读到」，所以那条文案不能随便改。
    """
    if e0 is None or e1 is None:
        return False, "epoch 读不到（服务没起或是旧版），这一跳不判环境变化"
    if e1 != e0:
        return True, "环境已变，重定位（epoch %d→%d：点前点后之间有人/别的活动过手）" % (e0, e1)
    return False, "epoch 没变（%d），这段时间没别人动手" % e0


def tag_matches(tag, title):
    """元素所属界面 tag 与当前前台标题是否对得上（互相包含 / 别名 / 去 auto_ 前缀后包含）。

    空 tag 一律 True（没打标签的元素不按界面拦）；有 tag 但标题空 → False。
    """
    if not tag:
        return True
    t = str(tag).lower().strip()
    w = (title or "").lower()
    if not w:
        return False
    if t in w or w in t:
        return True
    for alias in TAG_ALIAS.get(t, []):
        if alias in w:
            return True
    core = t[5:] if t.startswith("auto_") else t
    core = core.split("(")[0].strip()
    if not core:
        return False
    if core in w or w in core:
        return True
    for alias in TAG_ALIAS.get(core, []):
        if alias in w:
            return True
    return False


def item_age_days(e, now=None):
    """距「最后使用」多少天（last_used 优先，缺则 learned_at）。返回 None 表示无法判断。

    now 不给就用**记录自带时区**的当前时间；解析失败回 None，不抛。
    """
    s = (e or {}).get("last_used") or (e or {}).get("learned_at") or ""
    try:
        t = _dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=_dt.timezone.utc)
        n = now if now is not None else _dt.datetime.now(t.tzinfo)
        return (n - t).days
    except Exception:
        return None
