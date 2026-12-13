# -*- coding: utf-8 -*-
"""_自证_三档_同一刻_20261213.py —— core-window-enum-clones 的 A/B/C 自证（一次性脚本）。

A：读改前 18:06:41 的探针结果，出「各实现窗口数 + 前 5 标题 + 独有窗口」对照。
B：**同一进程、同一份原始快照**里算三种预设，再当场调各调用方，逐条比对 hwnd 集合。
C：改前各实现的 hwnd 并集 ⊆ 现在"全部"预设；漏的逐个解释（死了/换句柄了）。

用法：python _自证_三档_同一刻_20261213.py
"""
import io
import json
import os
import sys
import ctypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 窗口表  # noqa: E402

BASE = os.path.join(HERE, ".tmp", "窗口枚举_改前_20261213.json")
u = ctypes.windll.user32


def _alive(h):
    try:
        return bool(u.IsWindow(ctypes.c_void_p(int(h))))
    except Exception:
        return False


def _cls(h):
    try:
        b = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(ctypes.c_void_p(int(h)), b, 256)
        return b.value
    except Exception:
        return ""


def part_a():
    d = json.load(io.open(BASE, encoding="utf-8"))
    print("== A 改前不一致（采样时刻 %s）==" % d["when"])
    probes = {p["name"]: (p.get("rows") or []) for p in d["probes"]}
    order = sorted(probes, key=lambda k: -len(probes[k]))
    sets = {}
    for k in order:
        ws = probes[k]
        sets[k] = {int(w["hwnd"]) for w in ws}
        titles = [str(w.get("title") or "")[:44] for w in ws[:5]]
        print("  %-22s %2d 窗  前5: %s" % (k, len(ws), " | ".join(titles) or "(空)"))
    union = set().union(*sets.values()) if sets else set()
    inter = set.intersection(*sets.values()) if sets else set()
    print("  并集 %d / 交集 %d" % (len(union), len(inter)))
    print("  -- 只在部分实现里出现的窗口 --")
    for h in sorted(union - inter):
        who = [k for k in sets if h in sets[k]]
        t = ""
        for k in who:
            for w in probes[k]:
                if int(w["hwnd"]) == h:
                    t = str(w.get("title") or "")[:40]
                    break
            if t:
                break
        print("    hwnd=%-10d 出现在 %-2d 份: %-70s 标题=%r" % (h, len(who), ",".join(who), t))
    return sets, union


def part_b(snap):
    print("\n== B 同一份快照的三种预设 + 当场各调用方 ==")
    views = {}
    for name in ("全部", "可见", "有标题", "可交互"):
        recs = [r for r in snap if 窗口表._通过(r, 窗口表.预设(name))]
        views[name] = recs
        print("  预设 %-4s %3d 窗  前5: %s" % (
            name, len(recs), " | ".join((r.get("title") or "")[:40] for r in recs[:5])))
    want = {
        "目标.enum_windows": "有标题",
        "感官.enum_windows": "有标题",
        "探针.list_windows": "有标题",
        "反射表._visible_windows": "有标题",
        "反射服务._enum_windows": "有标题",
        "脊髓统._win_all": "有标题",
        "脊髓统._win_list": "有标题",
        "断言.enum_windows": "有标题",
        "语义._win32_windows": "有标题",
        "网页帧._client_rects": "可见",
        "脊髓统._top_hwnds": "可见",
    }
    print("  -- 调用方 vs 它对应的预设 --")
    for k, preset in want.items():
        try:
            got = _call(k)
        except Exception as e:
            print("    %-24s 取数失败: %r" % (k, e))
            continue
        pv = {int(r["hwnd"]) for r in views[preset]}
        ok = "对齐" if got == pv else "差 %d/%d" % (len(got - pv), len(pv - got))
        print("    %-24s 期望=%-4s %2d 窗  实得 %2d 窗  %s" % (k, preset, len(pv), len(got), ok))
        if got != pv:
            print("        只在调用方:", [hex(x) for x in sorted(got - pv)][:6])
            print("        只在预设  :", [hex(x) for x in sorted(pv - got)][:6])


def _hw(x):
    """把一条记录统一成 hwnd：dict / (hwnd, ...) 元组 / 裸 int。"""
    if isinstance(x, dict):
        return int(x.get("hwnd") or 0)
    if isinstance(x, (list, tuple)):
        return int(x[0])
    return int(x)


def _call(k):
    """把各调用方跑一遍，统一成 hwnd 集合。"""
    mod, fn = k.split(".")
    m = __import__(mod)
    f = getattr(m, fn)
    if k == "脊髓统._win_list":
        rows = f("")
    elif k == "断言.enum_windows":
        rows = f()[0] or []
    else:
        rows = f()
    return {_hw(w) for w in rows}


def part_c(snap_all, union_before):
    print("\n== C 没有窗口被静默丢掉 ==")
    now = {int(r["hwnd"]) for r in snap_all}
    print("  现在'全部' %d 窗；改前并集 %d 窗" % (len(now), len(union_before)))
    miss = sorted(union_before - now)
    print("  改前有、现在没有: %d 个" % len(miss))
    for h in miss:
        print("    hwnd=%-10d IsWindow=%-5s cls=%r" % (h, _alive(h), _cls(h)))
    return miss


if __name__ == "__main__":
    sets, union_before = part_a()
    snap = 窗口表.原始()
    part_b(snap)
    part_c(snap, union_before)
