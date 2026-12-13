# -*- coding: utf-8 -*-
"""L0 缓存失效口的桩实测（locate-l0-cache-unfalsifiable，2026-12-13）。

只测「标题复核 / 显式失效 / 开关 / TTL」这一层，不碰真实窗口、不动键鼠：
  · 落点校验 _l0_validate 打桩成「通过」（它测的是另一件事，真跑会去点桌面坐标）；
  · 窗口实时标题用 _l0_win_title_now 打桩（改前模块没有这个函数，旧代码根本不会调它——
    这正是改前读数的意义：同样「标题已改成 B」，旧代码照样命中旧值）。

用法：
  python _测试_L0_失效_20261213.py                 # 测当前 目标.py
  python _测试_L0_失效_20261213.py <模块路径>       # 测指定副本（改前对照）
"""
import importlib.util
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
KEEP = "_spine_target_l0_v1"
WIN_A = "窗口A - 记事本"
WIN_B = "窗口B - 记事本"


def load(path, tag):
    sys.modules.pop(KEEP, None)
    spec = importlib.util.spec_from_file_location("目标_%s" % tag, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def fresh(m):
    """新的空 store + 新的隔离缓存文件（不碰工作区里真实的 目标缓存.json）。"""
    sys.modules.pop(KEEP, None)
    d = tempfile.mkdtemp(prefix="l0_stub_")
    m.L0_FILE = os.path.join(d, "目标缓存.json")
    return d


def put(m, name="保存", win_title=WIN_A):
    win = {"hwnd": 424242, "title": win_title, "pid": 999}
    k = m._l0_put(win, name, None, "Button", None, False, [10, 10, 100, 30], [60, 25], "uia",
                  ident={"name": name, "cls": "Button", "type": "Button", "pid": 999})
    return win, k


def lookup(m, win, name="保存"):
    why, degraded = [], []
    r = m.l0_lookup(win, name, None, "Button", None, False, why, degraded)
    return r, why, degraded


def brief(r):
    if not r:
        return None
    e = r["entry"]
    return {"rect": e["rect"], "name": e.get("name"), "win": e.get("win"),
            "hits": e.get("hits"), "validator": r.get("validator")}


def main(argv):
    path = os.path.abspath(argv[1]) if len(argv) > 1 else os.path.join(HERE, "目标.py")
    m = load(path, "mod")
    print("== 模块 ==", path)
    print("== 有 l0_invalidate:", hasattr(m, "l0_invalidate"),
          "| 有 l0_clear:", hasattr(m, "l0_clear"),
          "| 有 _l0_win_title_now:", hasattr(m, "_l0_win_title_now"))
    m._l0_validate = lambda e, c: (True, "桩：落点校验通过", "stub")
    out = {}

    # ① 条目指向窗口 A，真实标题已改成 B -> 必须 miss 且删条目
    fresh(m)
    win, k = put(m)
    m._l0_win_title_now = lambda h, _b=WIN_B: _b
    r1, why1, deg1 = lookup(m, win)
    out["①标题改成B"] = {"lookup": brief(r1), "why": why1, "degraded": deg1,
                          "条目还在": bool(m._l0_store().entries.get(k))}

    # ①-b 老条目没有 win 字段 -> 不可复核 -> miss
    fresh(m)
    win2, k2 = put(m)
    m._l0_store().entries[k2].pop("win", None)
    m._l0_win_title_now = lambda h: WIN_A
    r1b, why1b, _ = lookup(m, win2)
    out["①b老条目无win"] = {"lookup": brief(r1b), "why": why1b,
                             "条目还在": bool(m._l0_store().entries.get(k2))}

    # ② l0_invalidate(key) 后立即 miss
    fresh(m)
    win3, k3 = put(m)
    m._l0_win_title_now = lambda h: WIN_A
    has_inv = hasattr(m, "l0_invalidate")
    if has_inv:
        inv = m.l0_invalidate(key=k3)
    else:
        inv = "无 l0_invalidate（改前）"
    r2, why2, deg2 = lookup(m, win3)
    out["②invalidate(key)"] = {"返回": inv, "lookup": brief(r2), "why": why2}

    # ②-b 按 hwnd 全清 + 删文件
    fresh(m)
    win4, k4 = put(m)
    win5 = dict(win4)
    k5 = m._l0_put(win5, "另存为", None, "Button", None, False, [10, 60, 100, 30], [60, 75], "uia",
                   ident={"name": "另存为", "cls": "Button", "type": "Button", "pid": 999})
    if has_inv:
        inv2 = m.l0_invalidate(hwnd=424242)
    else:
        inv2 = "无 l0_invalidate（改前）"
    m._l0_win_title_now = lambda h: WIN_A
    ra, _, _ = lookup(m, win4)
    rb, _, _ = lookup(m, win5, "另存为")
    out["②b invalidate(hwnd)"] = {"返回": inv2, "剩下条目": len(m._l0_store().entries),
                                   "a": brief(ra), "b": brief(rb)}

    # ③ SPINE_L0=off：完全不读缓存（stat 都不动）
    fresh(m)
    win6, k6 = put(m)
    m._l0_win_title_now = lambda h: WIN_A
    st = m._l0_store()
    before = dict(st.stat)
    old = os.environ.get("SPINE_L0")
    os.environ["SPINE_L0"] = "off"
    try:
        r3, why3, deg3 = lookup(m, win6)
        after = dict(st.stat)
    finally:
        if old is None:
            os.environ.pop("SPINE_L0", None)
        else:
            os.environ["SPINE_L0"] = old
    out["③SPINE_L0=off"] = {"lookup": brief(r3), "why": why3, "stat_before": before,
                             "stat_after": after, "条目还在": bool(st.entries.get(k6))}

    # ④ 正常命中（标题没变）+ TTL 不因命中续期 + 过期即 miss
    fresh(m)
    win7, k7 = put(m)
    m._l0_win_title_now = lambda h: WIN_A
    r4, why4, deg4 = lookup(m, win7)
    b4 = brief(r4)
    ts1 = (r4 or {}).get("entry", {}).get("ts")
    m._l0_win_title_now = lambda h: WIN_A
    import time as _t
    _t.sleep(0.01)
    r5, why5, _ = lookup(m, win7)
    b5 = brief(r5)
    ts2 = (r5 or {}).get("entry", {}).get("ts")
    ts_kept = (ts1 == ts2)
    st4 = m._l0_store()
    st4.entries[k7]["ts"] = time.time() - m.L0_TTL_S - 5
    r6, why6, _ = lookup(m, win7)
    out["④正常命中/TTL"] = {"第一次": b4, "第二次": b5, "ts未续期": ts_kept,
                             "hits": (b5 or {}).get("hits"),
                             "过期后": brief(r6), "过期why": why6}

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
