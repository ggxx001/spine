# 生成物，勿手改；源=工具/界面反射/动词属性.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""动词属性 —— 「会不会改世界 / 危不危险 / 重做安不安全」的唯一口径（叶子模块，纯 stdlib）

问题（issue flow-danger-verb-lists-divergent）：同一个动词的这三件事原来分三处各写一套，
互相打架——
  · 任务.py  write_of()/danger_of()，且从 恢复.py 导入失败时**自己留一份副本**；
  · 序列.py  _before 里硬编码元组 ("type","key","run","gate","drag") 判「被杀在步中间能否重来」；
  · 宏.py    ACT_VERBS 判 risk=write/read。
后果：同一步在「续跑是否交人」「算不算写步要拿运行锁」「是否算危险」上给出不同答案。

现在只有这一份表。三处全部查表，谁也不再自带名单。

三个必答布尔（每个动词都有）：
  write       改不改世界。True = 执行后桌面/文件/外部系统会变；False = 只看不动。
              → 用来决定「要不要拿运行锁」「上轮 failed 的这一步能不能自动重试2次」。
  danger      危不危险。True = 动词本身就是不可逆的对外动作（发布/提交/支付/下单/登录/删除），
              哪怕步文本里一个危险词都没有。字符串里的危险词（DANGER_WORDS）是另一条腿，
              两条腿任一命中就算危险。
              → 用来决定「续跑要不要交人」「要不要等确认凭证」。
  idempotent  重做安不安全。True = 同一动作再做一次，世界状态与做一次相同（点/移/滚/设全文/观察）；
              False = 重做会叠加或半截重复（打字/按键/拖拽/跑脚本/门禁/起进程/发消息/关窗）。
              → 用来决定「上轮被杀在步中间，这一步能不能直接重来」。
              注意它与 write 正交：click 是 write 但可重做；gate 不写但重做会重跑一遍脚本。

另外两个表内字段（不是判据，是为了把别处的派生也收回来）：
  act         True = 宏.py 能把它落成低层 op（原 ACT_VERBS）。与 write 不同：move 改世界，
              但宏不把它编译成 op。
  step        True = 它能作为「步」出现且只读（原 恢复.READ_KINDS）。_step_kind() 靠它从
              步字典里认出动词键——这是**解析白名单**，不是危险判断。

别在别处再写第二份。改口径只改这张表，改完跑
  python _测试_动词属性一致性_20261213.py
看三处读数是否一致（0 冲突 / 0 缺失）。
"""
import io
import json
import os
import sys

CONTRACT = "spine-verb-attrs/1"


def _a(write=0, danger=0, idem=1, act=0, step=0):
    return {"write": bool(write), "danger": bool(danger), "idempotent": bool(idem),
            "act": bool(act), "step": bool(step)}


# ── 表：动词 -> 属性 ────────────────────────────────────────────────────────
VERB_ATTRS = {
    # ── 只看不动：不改世界、不危险、重做等价 ────────────────────────────────
    "status":          _a(step=1),
    "see":             _a(step=1),
    "windows":         _a(),
    "find":            _a(step=1),
    "text":            _a(),
    "verify":          _a(step=1),
    "wait":            _a(step=1),
    "stable":          _a(step=1),
    "expect":          _a(step=1),
    "observe":         _a(),
    "elements":        _a(step=1),
    "icons":           _a(step=1),
    "popups":          _a(),
    "plan":            _a(),
    "sheet":           _a(),
    "ledger":          _a(),
    "selfcheck":       _a(step=1),
    "lessons":         _a(),
    "vitals":          _a(),
    "models":          _a(),
    "region":          _a(),
    "preflight":       _a(step=1),
    "task":            _a(),
    "ps":              _a(),
    "sense":           _a(),
    "lease":           _a(),
    "mem":             _a(),
    "os":              _a(),
    "verbs":           _a(),
    "window":          _a(write=1),          # 摆窗口（位置/大小）：改世界，但重做等价
    "list-windows":    _a(),
    "window_list":     _a(step=1),
    "pixeldiff":       _a(),
    "pixel":           _a(),
    "menupath":        _a(write=1),
    "snapshot":        _a(step=1),
    "wait_window":     _a(step=1),
    "wait_process":    _a(step=1),
    "human":           _a(),
    "menu":            _a(write=1),
    "go":              _a(write=1, idem=0),
    "learn":           _a(write=1, idem=0),
    "record":          _a(write=1, idem=0),
    "macro":           _a(write=1, idem=0),
    "act":             _a(write=1, idem=0),
    "focus":           _a(write=1),
    "focus_input":     _a(write=1),
    "scroll_bottom":   _a(write=1),
    "maximize_active": _a(write=1),
    "cleanup_edge":    _a(write=1),

    # ── 键鼠：改世界，重做等价（落点/滚动位置被重设成同一个值）───────────────
    "click":           _a(write=1, act=1),
    "click_rel":       _a(write=1),
    "click_kind":      _a(write=1),
    "dbl":             _a(write=1, act=1),
    "rclick":          _a(write=1, act=1),
    "hover":           _a(write=1, act=1),
    "move":            _a(write=1),
    "scroll":          _a(write=1, act=1),
    "settext":         _a(write=1),           # 设全文＝覆盖成同一个值，重做等价

    # ── 键鼠/外部：改世界，且重做会叠加半截 ────────────────────────────────
    "type":            _a(write=1, idem=0, act=1),   # 再打一遍＝重复一段字
    "key":             _a(write=1, idem=0, act=1),   # 再按一次＝多按一次
    "drag":            _a(write=1, idem=0, act=1),   # 拖第二次从落点再拖
    "msg":             _a(write=1, idem=0, act=1),   # 消息发两次就是两条

    # ── 起停/批处理：改世界，重做不明 → 不许自动重来 ────────────────────────
    "launch":          _a(write=1, idem=0),
    "close":           _a(write=1, idem=0),
    "close_own":       _a(write=1, idem=0),
    "close_window":    _a(write=1, idem=0),
    "run":             _a(write=1, idem=0),   # 跑一遍外部脚本，重跑就跑两遍
    "gate":            _a(write=0, idem=0),   # 只读，但重做＝再跑一遍发布门禁脚本
    "ops":             _a(write=1, idem=0),
    "seq":             _a(write=1, idem=0),
    "arc":             _a(write=1, idem=0),
    "call":            _a(write=1, idem=0),

    # ── 对外不可逆：动词本身就危险（不看文本写没写危险词）────────────────────
    "post":            _a(write=1, danger=1, idem=0),
    "submit":          _a(write=1, danger=1, idem=0),
    "pay":             _a(write=1, danger=1, idem=0),
    "order":           _a(write=1, danger=1, idem=0),
    "login":           _a(write=1, danger=1, idem=0),
    "delete":          _a(write=1, danger=1, idem=0),
}

# 危险词：字符串层面的第二条腿（步文本里出现就算危险，宁可误判为交人）
DANGER_WORDS = ("发布", "提交", "支付", "下单", "登录", "删除")

# 未知动词的默认口径：按「会改世界、不危险、不许重来」处理——最保守的一侧
_UNKNOWN = _a(write=1, danger=0, idem=0)


# ── 清单：CLI 动词全集（唯一读法）────────────────────────────────────────────
# 上游真值：脊髓统.py 模块级 _VERB_TABLE 里 dispatch=True 的那些行，顺序 = 源码顺序。
# 这里**不物化第二份列表**：动词来源.py 只 ast 读那段源码（带 mtime 缓存），
# 分发表新加一个动词，能力表 / verbs / 文档生成一起就有；谁再手抄一份，校验会当场抛错。
# 读不到源、清单为空、或分派表有而本表没登记 —— 一律抛异常，不返回 []：
# 空清单会让上游静默变成「谁都不认识」，比报错难查得多。

def all_verbs():
    """CLI 动词全集（list，顺序 = 分派表源码顺序）。

    这是「有哪些动词」的唯一口径：能力表.rows()/VERBS、`脊髓统.py verbs --full`、
    文档里的动词数都从这里取，别再手抄。内部动词（move/seq/post…）不在这里——
    它们不在 CLI 分发表上，属性仍走 VERB_ATTRS。
    """
    import 动词来源 as _VS
    got = list(_VS.verbs_where(dispatch=True))
    if not got:
        raise RuntimeError("动词清单为空：脊髓统._VERB_TABLE 里没有 dispatch=True 的行")
    miss = [v for v in got if v not in VERB_ATTRS]
    if miss:
        raise RuntimeError("分派表有、动词属性.py 没登记：%s（先补 VERB_ATTRS 再跑）" % (miss,))
    return got


def verbs_without_attrs():
    """分派表有、VERB_ATTRS 没登记的动词（正常应为 []；非空就是清单开了口子）。"""
    return [v for v in all_verbs() if v not in VERB_ATTRS]


# ── 名字归一：同一动作用不同写法（list_windows / List-Windows）指向同一条 ────
def _norm_key(v):
    return str(v or "").strip().lower().replace("_", "-")


_CANON = {}
for _v in VERB_ATTRS:
    _CANON.setdefault(_norm_key(_v), _v)


def canon(verb):
    """把动词名归一到表里的写法；表里没有的原样返回（交给 attrs 走保守默认）。"""
    v = str(verb or "").strip()
    if not v:
        return ""
    if v in VERB_ATTRS:
        return v
    return _CANON.get(_norm_key(v), v)


def attrs(verb):
    """某个动词的属性字典（未知动词给保守默认）。返回副本，别改它。"""
    return dict(VERB_ATTRS.get(canon(verb)) or _UNKNOWN)


def is_write(verb):
    return attrs(verb)["write"]


def is_danger_verb(verb):
    return attrs(verb)["danger"]


def is_idempotent(verb):
    return attrs(verb)["idempotent"]


def is_act(verb):
    return attrs(verb)["act"]


def is_step_read(verb):
    return attrs(verb)["step"]


def is_danger_text(text):
    """步文本里的危险词（子串匹配，宁可误判）。"""
    t = str(text or "")
    return any(w in t for w in DANGER_WORDS)


def write_kinds():
    """会改世界的动词（派生，别再手抄）。"""
    return frozenset(v for v, a in VERB_ATTRS.items() if a["write"])


def read_kinds():
    """能作为步出现的只读动词（派生，别再手抄）。"""
    return frozenset(v for v, a in VERB_ATTRS.items() if a["step"])


def act_verbs():
    """宏能落成低层 op 的动作动词（派生，别再手抄）。"""
    return tuple(v for v, a in VERB_ATTRS.items() if a["act"])


__all__ = [
    "CONTRACT", "VERB_ATTRS", "DANGER_WORDS",
    "canon", "attrs", "is_write", "is_danger_verb", "is_idempotent", "is_act",
    "is_step_read", "is_danger_text", "write_kinds", "read_kinds", "act_verbs",
    "all_verbs", "verbs_without_attrs",
]


def _selftest():
    """自检：表结构完整、口径自洽、危险词与危险动词不打架。"""
    bad = []
    for v, a in VERB_ATTRS.items():
        for k in ("write", "danger", "idempotent", "act", "step"):
            if not isinstance(a.get(k), bool):
                bad.append("%s.%s 不是布尔" % (v, k))
        if a["danger"] and not a["write"]:
            bad.append("%s 危险却不改世界" % v)
        if a["act"] and not a["write"]:
            bad.append("%s 能落 op 却不改世界" % v)
        if a["act"] and not a["idempotent"] and v in ("click", "dbl", "rclick", "hover", "scroll"):
            bad.append("%s 是点/移/滚却被标成不可重做" % v)
    for w in DANGER_WORDS:
        if not isinstance(w, str) or not w:
            bad.append("危险词非法：%r" % (w,))
    cli = []
    try:
        cli = all_verbs()          # 清单本身也是判据：分派表有而这里没登记 = 表漏了
    except Exception as e:
        bad.append("取不到 CLI 动词清单：%r" % (e,))
    out = {"contract": CONTRACT, "n_verbs": len(VERB_ATTRS), "n_cli": len(cli),
           "n_write": len(write_kinds()), "n_danger": len(danger_kinds()),
           "n_act": len(act_verbs()), "n_step": len(read_kinds()),
           "bad": bad, "ok": not bad}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not bad else 1


def danger_kinds():
    return frozenset(v for v, a in VERB_ATTRS.items() if a["danger"])


if __name__ == "__main__":
    sys.exit(_selftest())
