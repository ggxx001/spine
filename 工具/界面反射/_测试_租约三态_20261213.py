# -*- coding: utf-8 -*-
"""_测试_租约三态_20261213.py —— 租约闸三态夹具（改前/改后同一份脚本，只换断言）。

债 flow-lease-gate-inside-executor（P1）：
  改前 `序列._lease_gate` 在「租约 import 失败 / check 抛异常 / 返回结构不对」时
  一律 `return True, {...}`——把「没验证」当成 pass，回执 ok=True。
  改后三种读不到都走三态里的 unverified（ok=None），原因留在回执 why 里。

四例 + 一条多降级：
  ① import 失败      sys.modules["租约"]=None → `import 租约` 抛 ImportError
  ② check 抛异常     租约.check 抛 RuntimeError
  ③ 返回结构不对     租约.check 返回 "ok"（不是 (bool, dict)）
  ④ 正常             真 租约.acquire（LEASE_FILE 指到 temp）→ check 走真路径
  ⑤ 多条降级         两次 check 各带一条 lease_warn（A/B）→ 第二步回执里两条都要在

只跑 wait 步：不发任何 Win32 输入。让位闸用桩放行（闸门.check → (0,"")），
本夹具只证明「租约读不到时回执说什么」。

用法：
  python _测试_租约三态_20261213.py                  # 只打表（改前/改后都能跑）
  python _测试_租约三态_20261213.py --expect=before   # 断言改前的 bug 形态（ok=True）
  python _测试_租约三态_20261213.py --expect=after    # 断言改后形态（ok=None / state=unverified）
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

os.environ["SPINE_EFFECT"] = "0"          # 不做像素 effect（本夹具与画面无关）

import 序列 as S                          # noqa: E402
import 闸门 as G                          # noqa: E402

# 让位闸用桩放行：本夹具不碰键鼠，也不该被她此刻在不在动影响
G.check = lambda: (0, "")

_STOP = os.path.join(HERE, "STOP")
if os.path.exists(_STOP):
    print(json.dumps({"ok": False, "why": "STOP 文件在场（%s），夹具不跑" % _STOP},
                     ensure_ascii=False))
    sys.exit(2)

CASES = []


def _run(steps):
    """跑一条序列。执行器自己炸了也收成读数（改前 ③ 就是这样把 runner 打死）：
    异常不算「通过」，夹具里如实记成 crash。"""
    S._LEASE_WARN[:] = []
    try:
        res, failed = S._run_once(steps, base=0, tr=None, _compile_off=True)
        return res, failed
    except Exception as e:
        return [{"crash": "%s: %s" % (type(e).__name__, str(e)[:160])}], None


def _one(res, idx=0):
    """取一条回执里与本债有关的读数（ok/state/verified/why/lease_warn*）。"""
    r = (res[idx] if idx < len(res) else {}) or {}
    lw = r.get("lease_warn")
    lws = r.get("lease_warns")
    return {"ok": r.get("ok"), "ok_raw": r.get("ok_raw"), "state": r.get("state"),
            "verified": r.get("verified"), "executed": r.get("executed"),
            "why": str(r.get("why") or "")[:160],
            "reason": r.get("reason"), "lease_warn": lw, "crash": r.get("crash"),
            "lease_warns": (list(lws) if isinstance(lws, (list, tuple)) else lws)}


def _with_module_import_fail():
    """① `import 租约` 抛 ImportError：sys.modules 里放一个 None 就行。"""
    saved = sys.modules.get("租约", "<<absent>>")
    sys.modules["租约"] = None
    try:
        res, failed = _run([{"wait": 0.01, "lease_id": "FIXTURE-LEASE"}])
    finally:
        if saved == "<<absent>>":
            sys.modules.pop("租约", None)
        else:
            sys.modules["租约"] = saved
    return _one(res), failed


def _with_check(maker, label):
    """②③ 把 租约.check 换成桩（抛异常 / 返回结构不对），跑一步。"""
    import 租约 as L
    real = L.check
    L.check = maker
    try:
        res, failed = _run([{"wait": 0.01, "lease_id": "FIXTURE-LEASE"}])
    finally:
        L.check = real
    return _one(res), failed


def _boom(*_a, **_k):
    raise RuntimeError("夹具故意抛异常")


def _bad_shape(*_a, **_k):
    return "ok"          # 不是 (bool, dict)


def _normal():
    """④ 真租约：LEASE_FILE 指到 temp，acquire 一张真牌，check 走真代码。"""
    import 租约 as L
    saved_file = L.LEASE_FILE
    tmpdir = tempfile.mkdtemp(prefix="lease3_")
    L.LEASE_FILE = os.path.join(tmpdir, "租约.json")
    try:
        got = L.acquire("夹具owner", "租约三态夹具窗", ttl_s=60)
        if not got.get("ok"):
            return {"ok": None, "state": "fixture_setup_failed", "why": str(got)[:160]}, None
        lid = got["lease_id"]
        res, failed = _run([{"wait": 0.01, "lease_id": lid, "window": "租约三态夹具窗"}])
    finally:
        L.LEASE_FILE = saved_file
    return _one(res), failed


def _multi_warn():
    """⑤ 两条降级都在同一次运行里：返回 ok=True + 各带一条 lease_warn（A/B）。"""
    import 租约 as L
    real = L.check
    seq = {"n": 0}

    def _warn_check(lid, window=None):
        seq["n"] += 1
        tag = "降级A" if seq["n"] == 1 else "降级B"
        return True, {"lease_id": lid, "lease_warn": tag}

    L.check = _warn_check
    try:
        res, failed = _run([{"wait": 0.01, "lease_id": "FIXTURE-LEASE"},
                            {"wait": 0.01, "lease_id": "FIXTURE-LEASE"}])
    finally:
        L.check = real
    first = _one(res, 0)
    second = _one(res, 1)
    return {"first": first, "second": second}, failed


def main():
    mode = "report"
    for a in sys.argv[1:]:
        if a.startswith("--expect="):
            mode = a.split("=", 1)[1].strip()

    rows = []

    r1, f1 = _with_module_import_fail()
    rows.append(("① import 失败", r1, f1))
    r2, f2 = _with_check(_boom, "②")
    rows.append(("② check 抛异常", r2, f2))
    r3, f3 = _with_check(_bad_shape, "③")
    rows.append(("③ 返回结构不对", r3, f3))
    r4, f4 = _normal()
    rows.append(("④ 正常", r4, f4))
    r5, f5 = _multi_warn()

    out = {"mode": mode, "cases": {n: r for n, r, _f in rows},
           "multi_warn": r5}
    print(json.dumps(out, ensure_ascii=False, indent=2))

    # ---- 断言
    bad = []
    if mode == "before":
        # 改前的 bug 形态：三个「读不到」都没被判成未验证——①② 拿到 ok=True / state=ok，
        # ③ 更糟：执行器在 _lease_gate 里 AttributeError 直接把 runner 打死。
        for nm, r in (("① import 失败", r1), ("② check 抛异常", r2), ("③ 返回结构不对", r3)):
            if r.get("crash"):
                continue
            if r.get("ok") is not True:
                bad.append("%s 改前应当是 ok=True（bug 形态），实际 ok=%r state=%r"
                           % (nm, r.get("ok"), r.get("state")))
        if not r3.get("crash") and r3.get("ok") is not True:
            bad.append("③ 改前既没崩也没 ok=True：%r" % (r3,))
        if (r5["second"].get("lease_warn") == ["降级A", "降级B"]):
            bad.append("改前不该已经全量（说明跑的是改后代码）")
    elif mode == "after":
        for nm, r in (("① import 失败", r1), ("② check 抛异常", r2), ("③ 返回结构不对", r3)):
            if r.get("ok") is not None:
                bad.append("%s 改后 ok 必须是 None（unverified），实际 %r" % (nm, r.get("ok")))
            if r.get("state") != "unverified":
                bad.append("%s 改后 state 必须是 unverified，实际 %r" % (nm, r.get("state")))
            if "租约" not in str(r.get("why") or "") and "没校验" not in str(r.get("why") or ""):
                bad.append("%s 回执 why 里没有「为什么没验证」：%r" % (nm, r.get("why")))
        if r4.get("ok") is not True or r4.get("state") != "ok":
            bad.append("④ 正常路径退化了：ok=%r state=%r why=%r"
                       % (r4.get("ok"), r4.get("state"), r4.get("why")))
        lws = r5["second"].get("lease_warns")
        if not (isinstance(lws, list) and "降级A" in lws and "降级B" in lws):
            bad.append("⑤ 第二步回执没有两条降级全量：lease_warns=%r lease_warn=%r"
                       % (lws, r5["second"].get("lease_warn")))

    print("\n==== 表 ====")
    for nm, r, f in rows:
        print("%-18s ok=%-5r state=%-10r verified=%-5r failed=%r crash=%r why=%s"
              % (nm, r.get("ok"), r.get("state"), r.get("verified"), f,
                 r.get("crash"), r.get("why")))
    print("%-18s A.lease_warns=%r  B.lease_warns=%r  B.lease_warn=%r"
          % ("⑤ 多条降级", r5["first"].get("lease_warns"),
             r5["second"].get("lease_warns"), r5["second"].get("lease_warn")))

    if mode in ("before", "after"):
        if bad:
            print("\nFAIL（%s）:" % mode)
            for b in bad:
                print("  - " + b)
            return 1
        print("\nPASS（%s）" % mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
