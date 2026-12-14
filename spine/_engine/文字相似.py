# 生成物，勿手改；源=工具/界面反射/文字相似.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""文字规范化与相似度：**唯一**实现（零依赖叶子，只 re + difflib + stdlib）。

2026-12-14（locate-ocr-engine-singletons）：同一句「找这段文字」在三个入口各有各的归一与打分——
`识屏` 只去空白靠包含、`视觉定位._sim` 用 difflib 加包含比例（门槛 0.5）、`解析器v0._name_sim`
包含直接给 0.9 否则 SequenceMatcher。回执里的 score 因此没有跨层意义。这里只收「怎么归一、怎么打分」
这两件纯计算，门槛仍由调用方给（它们各自服务不同档位，不在这里统一）。
"""
import difflib
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))

# 归一：去空白、lower、去尾部省略号、把前后装饰符与常见分隔符压掉。
# 宁可放宽（去标点）也不收紧——放宽只会让原本命中的继续命中，收紧会静默丢命中。
_DECOR = "　 \t\r\n/\\|·•-—_—―、,，。.:：;；!！?？'\"“”‘’()（）[]【】<>《》"
_TAIL = "…."


def norm(a):
    """字符串归一：trim + lower + 去尾部省略号 + 去掉 _DECOR 里的装饰/分隔符。"""
    s = (a or "").strip().lower()
    s = s.rstrip(_TAIL)
    if s:
        s = re.sub("[" + re.escape(_DECOR) + "]", "", s)
    return s


def norm_with_index(t):
    """去空白并给「规范串下标 → 原串下标」映射（供 识屏 用词框定位，别在别处重写）。

    返回 (规范串, 映射表)。只去空白，不 lower、不去标点——下标必须对得回原串。
    """
    out = []
    idx = []
    for i, ch in enumerate(t or ""):
        if ch.strip():
            out.append(ch)
            idx.append(i)
    return ("".join(out), idx)


def score(a, b):
    """0..1：归一后相等 1.0；互相包含 0.9；否则 SequenceMatcher 比例。空任一侧 0.0。"""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.9
    return difflib.SequenceMatcher(None, na, nb).ratio()


def hit(a, b, min_sim=0.5):
    """b 是否算在 a 里命中（a=一行文字，b=要找的那句）。空 b 不算命中。"""
    if not norm(b):
        return False
    return score(a, b) >= min_sim


def brief(r, code=0, tid=""):
    """task 动词的精简回执：只留状态/断点/行数/最后一步。
    统一出口的超 1500B 折叠会把整份 job 视图塞进 temp\\回执折叠，读回执的人就看不到断点了。"""
    if not isinstance(r, dict):
        return {"ok": False, "http": code, "raw": str(r)[:200]}
    out = {"ok": bool(r.get("ok")), "http": code}
    if r.get("error"):
        out["error"] = str(r.get("error"))[:200]
    if r.get("why"):
        out["why"] = str(r.get("why"))[:160]
    if r.get("contract"):
        out["contract"] = r.get("contract")
    # /jobs 列表
    if isinstance(r.get("jobs"), list):
        out["count"] = r.get("count")
        out["jobs"] = [{k: j.get(k) for k in ("task_id", "status", "done_n", "total",
                                              "next_step", "live") if k in j}
                       for j in r.get("jobs")[:10]]
        return out
    # 续跑回执
    if "resumed" in r or "no_pending" in r:
        for k in ("task_id", "resumed", "no_pending", "from_step", "skipped", "pending",
                  "danger_pending", "state", "status"):
            if k in r:
                out[k] = r[k]
        return out
    # submit 回执
    if r.get("job_id") or (r.get("poll") and "done_n" not in r):
        for k in ("job_id", "task_id", "created", "status", "poll"):
            if k in r:
                out[k] = r[k]
        return out
    # 单个任务视图
    if tid and not r.get("task_id"):
        out["task_id"] = tid
    for k in ("task_id", "state", "status", "total", "steps_n", "done_n", "next_step", "live",
              "human_required", "danger_pending", "dir", "progress_lines", "running_s",
              "created_at", "updated_at", "version", "last_why"):
        if k in r:
            out[k] = r[k]
    last = r.get("last")
    if isinstance(last, dict):
        out["last"] = {k: last.get(k) for k in ("i", "verb", "status", "cls", "ms") if k in last}
    return out


def near_names(want, k=5):
    """2026-11-29（她问「能不能简便一些」）：名字没找到时给几个相近的名字。
    只读元素库，不猜坐标；名字带 '?' 的占位条目跳过。"""
    import difflib as _df
    _p = os.environ.get("SPINE_LIB") or os.path.join(HERE, "学习到的元素.json")
    try:
        _items = json.load(open(_p, encoding="utf-8")).get("items", [])
    except Exception as _e:
        # 2026-12-14：原来静默 return []，与「库里确实没有相近名」无法区分——
        # 本函数曾因缺 import json 一直是空表，没人发现。留一行 stderr 说明读失败。
        try:
            import sys as _sys
            _sys.stderr.write("[文字相似.near_names] 读元素库失败 %s: %s\n" % (_p, _e))
        except Exception:
            pass
        return []
    _names = sorted({str(_i.get("name")) for _i in _items
                     if _i.get("name") and str(_i.get("name")) != "?"})
    _sub = [_n for _n in _names if want and (want in _n or _n in want)]
    _rest = _df.get_close_matches(str(want or ""), _names, n=k, cutoff=0.2)
    out = []
    for _n in _sub + _rest:
        if _n not in out:
            out.append(_n)
    if not out:
        # 2026-11-29：一个都算不出来时，给库里最近的几条名字当线索，别让调用方对着空表猜。
        for _n in reversed(_names[-20:]):
            if _n not in out:
                out.append(_n)
            if len(out) >= k:
                break
    return out[:k]
