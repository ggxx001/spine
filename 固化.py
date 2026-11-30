# 固化.py —— 从实验数据里找「重复成功但还没固化」的动作，提议升级成反射弧/元素
import os, json, collections, time
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
ARCS = os.path.join(BASE, "工具", "界面反射", "弧.json")
ELEM = os.path.join(BASE, "工具", "界面反射", "学习到的元素.json")
TRACE = os.path.join(BASE, "训练", "ui-detect", "trace.jsonl")
THRESHOLD = 3
# 2026-11-25（t29-3）：只数「重复成功」等于只证重复、不证泛化（Krakauer 2019：适应 ≠ 技能）。
# 新规则：同一个目标必须在 ≥2 个不同窗口各成功过，才算「固化」候选；windows 字段写进产物。
MIN_WINDOWS = 2

def load():
    rows = []
    if not os.path.exists(DATA): return rows
    for line in open(DATA, encoding="utf-8"):
        line = line.strip()
        if line:
            try: rows.append(json.loads(line))
            except Exception: pass
    return rows

def load_trace():
    rows = []
    if not os.path.exists(TRACE):
        return rows
    for line in open(TRACE, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows


def _win_families(titles):
    """把标题串折叠成「窗口族」（2026-11-25）。
    为什么：trace 只记窗口标题字符串，"同花顺(9.60.90) - 上证指数" / "同花顺" 是同一个窗口
    换了标题，"*无标题 - 记事本" / "记事本" 也是。只按字符串数会把它当成两个窗口，
    于是「跨窗口固化」变成假泛化。规则：两个标题互相包含（小写、去星号）就算同一族。
    注意这只到「标题族」级别；真跨窗要看 pid/窗口类，trace 现在没记，产物里标 windows_source。"""
    tops = []
    for t in titles:
        s = (t or "").strip().lstrip("*").strip().lower()
        if not s or s == "@fg":
            continue
        tops.append((t, s))
    parent = list(range(len(tops)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for i in range(len(tops)):
        for j in range(i + 1, len(tops)):
            a, b = tops[i][1], tops[j][1]
            if a and b and (a in b or b in a):
                parent[find(i)] = find(j)
    fam = {}
    for i, (orig, _) in enumerate(tops):
        fam.setdefault(find(i), []).append(orig)
    return [sorted(v, key=len)[0] for v in fam.values()]


def _trace_groups(tr, arc_names, elem_names):
    """从 trace 里按「控件身份」聚类点击（t29-3 的跨窗口证据来源）。
    trace 每行有 window（窗口名）与 stages[].ctrl（如 ButtonControl:打开右侧边栏）；
    同一个 ctrl 在 ≥2 个窗口成功过 = 泛化证据，不是同一个窗里点三次的重复证据。"""
    grp = {}
    for r in tr:
        if not r.get("ok"):
            continue
        verb = r.get("verb")
        if verb not in ("click", "rclick", "dbl"):
            continue
        ctrl = ""
        for st in (r.get("stages") or []):
            if st.get("ctrl"):
                ctrl = st["ctrl"]
                break
        if not ctrl:
            continue
        # 没有名字的控件（"GroupControl:" / "PaneControl:"）不是可固化目标——它只是容器
        _cp = ctrl.split(":", 1)
        if len(_cp) < 2 or not _cp[1].strip():
            continue
        win = (r.get("window") or r.get("fg") or "").strip()
        k = (verb, ctrl)
        g = grp.setdefault(k, {"ok": 0, "ms": [], "windows": {}})
        g["ok"] += 1
        g["ms"].append(r.get("ms") or 0)
        if win:
            g["windows"][win] = g["windows"].get(win, 0) + 1
    out = []
    for (verb, ctrl), g in grp.items():
        if str(ctrl) in arc_names or str(ctrl) in elem_names:
            continue
        wins = sorted(g["windows"].items(), key=lambda kv: -kv[1])
        fams = _win_families(list(g["windows"].keys()))
        out.append({"kind": verb, "name": ctrl, "success": g["ok"], "total": g["ok"],
                    "avg_ms": int(sum(g["ms"]) / max(1, len(g["ms"]))),
                    "windows": [w for w, _ in wins],
                    "window_families": fams,
                    "windows_source": "trace.window 标题字符串（同进程标题变化无法区分；真跨窗需 pid/窗口类，trace 未记）",
                    "window_counts": dict(wins),
                    "suggest": "固化成元素/模板（跨窗口）"})
    return out


def main():
    rows = load()
    arcs = json.load(open(ARCS, encoding="utf-8")).get("arcs", []) if os.path.exists(ARCS) else []
    elems = json.load(open(ELEM, encoding="utf-8")).get("items", []) if os.path.exists(ELEM) else []
    arc_names = {a.get("name", "") for a in arcs}
    elem_names = {e.get("name", "") for e in elems}
    grp = collections.defaultdict(list)
    # 2026-11-22：click_real 的 bug 期记录（phase=buggy）是评测脚本自己的错，
    # 统计必须分段——混在一起就是那个假的 57%。
    def _phase_stats(rs):
        d = collections.defaultdict(lambda: [0, 0])
        for r in rs:
            if r.get("kind") != "click_real":
                continue
            ph = r.get("phase") or "(none)"
            d[ph][1] += 1
            if r.get("ok"):
                d[ph][0] += 1
        return {k: {"ok": v[0], "total": v[1], "rate": (round(v[0] / float(v[1]), 3) if v[1] else 0)}
                for k, v in d.items()}

    for r in rows:
        if r.get("kind") == "click_real" and r.get("phase") == "buggy":
            continue
        k = (r.get("kind"), r.get("name"))
        grp[k].append(r)
    old_candidates = []
    for (kind, name), rs in grp.items():
        ok = [r for r in rs if r.get("ok")]
        if len(ok) < THRESHOLD: continue
        avg = sum(r.get("ms", 0) for r in ok) / len(ok)
        rates = len(ok) / float(len(rs))
        already = (str(name) in arc_names) or (str(name) in elem_names)
        if already: continue
        if kind in ("autonomy", "observe"): continue
        # 实验数据.jsonl 里没有窗口字段 → windows 只能为空；这种「同窗重复」在新规则下不算固化
        old_candidates.append({"kind": kind, "name": name, "success": len(ok), "total": len(rs),
                               "rate": round(rates, 2), "avg_ms": int(avg), "windows": [],
                               "suggest": ("固化成弧" if kind in ("sequence", "run", "train") else "固化成元素/模板")})
    trace_candidates = _trace_groups(load_trace(), arc_names, elem_names)
    allc = old_candidates + trace_candidates
    # 新口径：同一目标在 ≥2 个不同窗口各成功过（泛化证据）；旧口径只数重复成功。
    # 两层判：windows（标题串）与 window_families（折叠同一窗口的标题变化）——
    # 标题族都不到 2 的，一定不是跨窗；标题串到 2 但族只有 1 的，是假泛化，产物里单列。
    proposals = [p for p in allc if len(p.get("window_families") or p.get("windows") or []) >= MIN_WINDOWS
                 and len(p.get("windows") or []) >= MIN_WINDOWS]
    fam_only = [p for p in allc if len(p.get("windows") or []) >= MIN_WINDOWS
                and len(p.get("window_families") or []) < MIN_WINDOWS]
    old_rule = [p for p in allc if int(p.get("success") or 0) >= THRESHOLD]
    proposals.sort(key=lambda p: (-p["success"], p["avg_ms"]))
    old_rule.sort(key=lambda p: (-p["success"], p["avg_ms"]))
    out = {"at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "threshold": THRESHOLD,
           "min_windows": MIN_WINDOWS,
           "proposals": proposals[:15], "count": len(proposals),
           "count_old_rule": len(old_rule),
           "count_title_only": len(proposals) + len(fam_only),
           "same_window_title_drift": [{"name": p.get("name"), "windows": p.get("windows")} for p in fam_only[:10]],
           "old_rule_top": [{"name": p.get("name"), "success": p.get("success")} for p in old_rule[:10]],
           "trace_candidates": len(trace_candidates),
           "click_real_by_phase": _phase_stats(rows)}
    p = os.path.join(BASE, "维护日志", "固化建议-%s.json" % time.strftime("%Y%m%d-%H%M"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # 规则建议：从「失败」里长出来（不需要模型，规则是文本条件）
    rule_proposals = []
    fails = collections.Counter()
    for r in rows:
        if r.get("ok"): continue
        blob = json.dumps(r.get("extra", {}), ensure_ascii=False) + str(r.get("name"))
        for k in ("闸门", "没定位", "changed\": false", "missing", "readable"):
            if k in blob: fails[k] += 1
    RULE_MAP = {
        "闸门": {"id": "gate-retry-3s", "require": ["闸门不过就等 3 秒重试，最多 3 次后停"], "why": "她动过键鼠"},
        "没定位": {"id": "no-stale-coords", "require": ["先定位再点"], "why": "定位失败多为坐标失效"},
        "changed\": false": {"id": "verify-change-after-click", "require": ["点后比对哈希；容器类看焦点"], "why": "点了没反应"},
        "missing": {"id": "gate-needs-readable", "require": ["门禁必须读到 missing 字段"], "why": "读不到页面≠缺材料"},
        "readable": {"id": "gate-needs-readable", "require": ["门禁必须读到 missing 字段"], "why": "读不到页面≠缺材料"},
    }
    for k, n in fails.most_common():
        if k in RULE_MAP and n >= 2:
            rule_proposals.append(dict(RULE_MAP[k], evidence="近 %d 次失败含该特征" % n, count=n))
    print(json.dumps({"count": len(proposals), "count_old_rule": len(old_rule),
                      "trace_candidates": len(trace_candidates),
                      "top": proposals[:6], "old_rule_top": out["old_rule_top"][:6],
                      "rule_proposals": rule_proposals, "file": p}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    import sys; sys.exit(main())