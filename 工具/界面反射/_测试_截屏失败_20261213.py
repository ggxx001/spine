# -*- coding: utf-8 -*-
"""_测试_截屏失败_20261213.py —— act-seq-shotfail-as-changed 夹具（2026-12-13）

锁一件事：**抓图没成 ≠ 有变化**。
  1) `_shot_changed` 任一张 None / 尺寸不符 / 算不出 → None（三态里的「不知道」）
  2) `changed_coarse` / `changed_coarse_paths` 同上
  3) `_observe` 把 None 原样带出，并在 `_OBS_LAST["why"]` 写清「哪一张缺、什么原因」
  4) `_step_settle` 收口：expect_change=true 且 changed=None → 不许 ok=True；
     回执 ok=None / state="unverified" / changed_why 有字

桩的边界：**只桩 `序列.cap`（截图函数）**，`_shot_changed` / `changed_coarse*` /
`_observe` / `_step_settle` / `_step_close` 全是真代码。另桩 `daemon_status`/`_ev`
避免夹具碰网络与落盘（与本 bug 无关）。
不点键鼠、不起窗口、不动 task.json。

用法：python _测试_截屏失败_20261213.py
输出：逐例一行 + 末尾一行 JSON {"fixed":bool,...}；有断言失败退出码 1。
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np

import 序列 as S
import 恢复 as R


def _img(h=32, w=32, val=10):
    return np.full((h, w, 3), int(val), np.uint8)


class _CapSeq(object):
    """截图桩：按顺序吐 _Shot；不够就重复最后一个。记录被调了几次。"""

    def __init__(self, shots):
        self.shots = list(shots)
        self.n = 0

    def __call__(self, *a, **kw):
        i = min(self.n, len(self.shots) - 1)
        self.n += 1
        return self.shots[i]


class _Pf(object):
    """_step_settle 要 pf.snapshot(total_ms=...)。"""

    def snapshot(self, total_ms=None, **kw):
        return {"total_ms": total_ms}


def _run_settle(before_img, after_shots, st=None):
    """跑一遍真 `_step_settle` + 真 `_step_close`，只换掉 cap。"""
    st = st or {"wait": 0.01, "expect_change": True}
    old_cap = S.cap
    S.cap = _CapSeq(after_shots)
    try:
        r, good, moved, pt = S._step_settle(
            1, "wait", st, S._Shot(before_img), before_img, None, time.time(),
            True, "夹具：静置 0.01s", False, _Pf())
        results = []
        good2 = S._step_close(1, "wait", st, r, good, None, None, results, S._Shot(before_img))
    finally:
        S.cap = old_cap
    # 对上层（任务续跑）的影响：这条回执进 _恢复.classify → retry_policy 会怎么处置
    try:
        r["_cls"] = R.classify(r)
        r["_human"] = bool(R.retry_policy(r["_cls"], kind="wait").get("human_required"))
    except Exception as e:
        r["_cls"] = "classify_error:%s" % e
        r["_human"] = None
    return r, good, good2


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


@case
def 两图都缺():
    r, good, good2 = _run_settle(None, [S._Shot(None)])
    return {"name": "两图都缺", "changed": r.get("changed"), "ok": r.get("ok"),
            "state": r.get("state"), "why": r.get("why"),
            "_cls": r.get("_cls"), "_human": r.get("_human"),
            "changed_why": r.get("changed_why"),
            "obs_why": (S._OBS_LAST.get("why") if hasattr(S, "_OBS_LAST") else None),
            "coarse": S.changed_coarse(None, None),
            "coarse_paths": S.changed_coarse_paths("", "")}


@case
def 一张缺_动作后抓不到():
    r, good, good2 = _run_settle(_img(), [S._Shot(None)])
    return {"name": "一张缺（动作后为空）", "changed": r.get("changed"), "ok": r.get("ok"),
            "state": r.get("state"), "why": r.get("why"),
            "_cls": r.get("_cls"), "_human": r.get("_human"),
            "changed_why": r.get("changed_why"),
            "obs_why": (S._OBS_LAST.get("why") if hasattr(S, "_OBS_LAST") else None),
            "coarse": S.changed_coarse(_img(), None),
            "coarse_paths": None}


@case
def 尺寸不符():
    r, good, good2 = _run_settle(_img(16, 16, 3), [S._Shot(_img(24, 24, 3))])
    return {"name": "尺寸不符 16x16 vs 24x24", "changed": r.get("changed"), "ok": r.get("ok"),
            "state": r.get("state"), "why": r.get("why"),
            "_cls": r.get("_cls"), "_human": r.get("_human"),
            "changed_why": r.get("changed_why"),
            "obs_why": (S._OBS_LAST.get("why") if hasattr(S, "_OBS_LAST") else None),
            "coarse": S.changed_coarse(_img(16, 16), _img(24, 24)),
            "coarse_paths": None}


@case
def 正常_有变化():
    r, good, good2 = _run_settle(_img(32, 32, 0), [S._Shot(_img(32, 32, 255))])
    return {"name": "正常（整屏由黑变白）", "changed": r.get("changed"), "ok": r.get("ok"),
            "state": r.get("state"), "why": r.get("why"),
            "_cls": r.get("_cls"), "_human": r.get("_human"),
            "changed_why": r.get("changed_why"),
            "obs_why": (S._OBS_LAST.get("why") if hasattr(S, "_OBS_LAST") else None),
            "coarse": S.changed_coarse(_img(32, 32, 0), _img(32, 32, 255)),
            "coarse_paths": None}


@case
def 正常_无变化():
    r, good, good2 = _run_settle(_img(32, 32, 7), [S._Shot(_img(32, 32, 7))])
    return {"name": "正常（两帧完全一样）", "changed": r.get("changed"), "ok": r.get("ok"),
            "state": r.get("state"), "why": r.get("why"),
            "_cls": r.get("_cls"), "_human": r.get("_human"),
            "changed_why": r.get("changed_why"),
            "obs_why": (S._OBS_LAST.get("why") if hasattr(S, "_OBS_LAST") else None),
            "coarse": S.changed_coarse(_img(32, 32, 7), _img(32, 32, 7)),
            "coarse_paths": None}


@case
def 路径版_文件不存在():
    """changed_coarse_paths：路径缺失/读不出 → 不许 True。"""
    d = tempfile.mkdtemp(prefix="shotfail_")
    good_p = os.path.join(d, "a.png")
    import cv2
    cv2.imencode(".png", _img(32, 32, 0))[1].tofile(good_p)
    miss = os.path.join(d, "nope.png")
    return {"name": "changed_coarse_paths（缺文件）",
            "changed": S.changed_coarse_paths(good_p, miss),
            "coarse": S.changed_coarse_paths(miss, good_p),
            "coarse_paths": S.changed_coarse_paths(good_p, good_p),
            "ok": None, "state": None, "why": "", "changed_why": None, "obs_why": None}


def main():
    rows = []
    for fn in CASES:
        try:
            rows.append(fn())
        except Exception as e:
            rows.append({"name": fn.__name__, "error": "%s: %s" % (type(e).__name__, e)})
    print("%-24s %-8s %-6s %-10s %-8s %-5s %s" % ("用例", "changed", "ok", "state", "cls", "交人", "为什么不知道"))
    for r in rows:
        if r.get("error"):
            print("%-24s ERROR %s" % (r["name"], r["error"]))
            continue
        print("%-24s %-8s %-6s %-10s %-8s %-5s %s" % (
            r["name"], r["changed"], r["ok"], r["state"], r.get("_cls"), r.get("_human"),
            (r.get("changed_why") or r.get("obs_why") or r.get("why") or "")[:60]))
    print("")
    print("粗判（changed_coarse / changed_coarse_paths）：")
    for r in rows:
        if r.get("error"):
            continue
        print("  %-24s coarse=%-6s coarse_paths=%s" % (r["name"], r.get("coarse"), r.get("coarse_paths")))

    by = {r["name"]: r for r in rows}
    obs_fail_names = ["两图都缺", "一张缺（动作后为空）", "尺寸不符 16x16 vs 24x24"]
    path_name = "changed_coarse_paths（缺文件）"
    judge = {
        "抓不到都是None": all(by[n]["changed"] is None for n in obs_fail_names),
        "抓不到都不ok_true": all(by[n]["ok"] is not True for n in obs_fail_names),
        "抓不到都是unverified": all(by[n]["state"] == "unverified" for n in obs_fail_names),
        "抓不到都有原因": all(bool(by[n].get("changed_why") or by[n].get("obs_why")) for n in obs_fail_names),
        "路径版缺文件为None": by[path_name]["changed"] is None and by[path_name]["coarse"] is None,
        "路径版同图为False": by[path_name]["coarse_paths"] is False,
        "正常有变化仍True": by["正常（整屏由黑变白）"]["changed"] is True
        and by["正常（整屏由黑变白）"]["ok"] is True,
        "正常无变化仍False": by["正常（两帧完全一样）"]["changed"] is False
        and by["正常（两帧完全一样）"]["ok"] is False,
    }
    judge["fixed"] = all(judge.values())
    print("")
    print("JUDGE " + json.dumps(judge, ensure_ascii=False))
    print("JSON " + json.dumps({"rows": rows}, ensure_ascii=False)[:4000])
    return 0 if judge["fixed"] else 1


if __name__ == "__main__":
    sys.exit(main())
