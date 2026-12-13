# -*- coding: utf-8 -*-
"""_测试_归属_20261213.py —— 归属.py（归属表唯一实现）的判据。

覆盖：跨进程并发（不丢更新）、三态（ok/missing/bad）、坏表不覆盖、只读目录写不进要报原因、
死条目口径只此一份、原子写不留临时文件。

    python _测试_归属_20261213.py            # 全跑，rc=0 才算过
    python _测试_归属_20261213.py --no-conc  # 跳过跨进程并发（快）
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 归属 as G          # noqa: E402
import 脊髓统 as S        # noqa: E402
import 反射服务 as V      # noqa: E402
import 反射表 as B        # noqa: E402

OUT = []


def _ok(name, cond, detail=""):
    OUT.append({"case": name, "pass": bool(cond), "detail": detail})
    return bool(cond)


def _ent(owner, at=None, ttl=120, task=""):
    return {"owner": owner, "at": time.time() if at is None else at, "ttl": ttl, "task": task,
            "pid": os.getpid()}


def _tmpdir():
    return tempfile.mkdtemp(prefix="ownfix_test_")


# ==== T1 跨进程并发：两边都走唯一实现，一条都不能丢 ====
def t1_conc(d):
    sys.argv = [sys.argv[0], "--mode", "new"]   # 夹具自己解析参数
    import _夹具_归属并发_20261213 as F
    p = os.path.join(d, "conc.json")
    r = F.run_concurrent("new", p, 50)
    _ok("T1 跨进程并发 cli+svc 各 50×2 窗口全保留",
        r.get("kept") == r.get("expect") == 200,
        "kept=%s expect=%s lost=%s errors=%s" % (r.get("kept"), r.get("expect"), r.get("lost"), r.get("errors")))
    return r


# ==== T2 三态 ====
def t2_tristate(d):
    p = os.path.join(d, "tri.json")
    obj, st = G.load_ex(p)
    _ok("T2a 文件缺失 -> state=missing, obj 空表",
        st == G.STATE_MISSING and obj == {"windows": {}}, "state=%s obj=%r" % (st, obj))

    ok, why = G.save({"windows": {"1": _ent("a")}}, p)
    obj, st = G.load_ex(p)
    _ok("T2b 正常写入后 -> state=ok 且读得回",
        ok and st == G.STATE_OK and "1" in obj["windows"], "ok=%s why=%s state=%s" % (ok, why, st))

    # 半截 JSON：load 必须是 None/bad，不能当空表
    pbad = os.path.join(d, "bad.json")
    raw = '{"windows": {"1": {"owner": "x"'
    with open(pbad, "w", encoding="utf-8") as f:
        f.write(raw)
    obj2, st2 = G.load_ex(pbad)
    _ok("T2c 坏 JSON -> state=bad, obj=None（不是空表）",
        st2 == G.STATE_BAD and obj2 is None, "state=%s obj=%r" % (st2, obj2))

    # 结构不对（windows 不是 dict）也算 bad
    pbad2 = os.path.join(d, "bad2.json")
    with open(pbad2, "w", encoding="utf-8") as f:
        f.write('{"windows": [1, 2, 3]}')
    obj3, st3 = G.load_ex(pbad2)
    _ok("T2d windows 不是 dict -> state=bad", st3 == G.STATE_BAD and obj3 is None, "state=%s" % st3)
    return pbad, raw


# ==== T3 坏表下 claim 不许覆盖（改前会整表覆盖）====
def t3_bad_no_overwrite(pbad, raw):
    before = open(pbad, "rb").read()
    ok, info = G.claim("probe", 12345, "t3", file=pbad)
    after = open(pbad, "rb").read()
    _ok("T3a 坏表 claim -> False + owner_store_bad", (not ok) and info.get("code") == "owner_store_bad",
        "ok=%s info=%s" % (ok, info))
    _ok("T3b 坏表 claim 一个字节都不改", before == after == raw.encode("utf-8"),
        "before=%db after=%db" % (len(before), len(after)))
    # 旧包装（脊髓统/反射服务）在坏表上也必须报 False，不许静默「成功」
    S.OWNERF = pbad
    V.OWNF = pbad
    try:
        ok_s, info_s = S._owner_claim("probe", 12345)
        ok_v, info_v = V._own_claim("probe", 12345)
        _ok("T3c 脊髓统._owner_claim 坏表 -> False/owner_store_bad",
            (not ok_s) and info_s.get("code") == "owner_store_bad", "ok=%s info=%s" % (ok_s, info_s))
        _ok("T3d 反射服务._own_claim 坏表 -> False/owner_store_bad",
            (not ok_v) and info_v.get("code") == "owner_store_bad", "ok=%s info=%s" % (ok_v, info_v))
        _ok("T3e 坏表下 反射表._owner_conflict 不拦（返回 None）",
            B._owner_conflict(12345, "someone") is None, "")
    finally:
        S.OWNERF = os.path.join(HERE, "脊髓归属.json")
        V.OWNF = G.OWNER_FILE


# ==== T4 只读目录：写不进必须报原因，不许当成功 ====
def t4_readonly(d):
    ro = os.path.join(d, "ro")
    os.makedirs(ro, exist_ok=True)
    p = os.path.join(ro, "owner.json")
    user = os.environ.get("USERNAME") or ""
    locked = False
    if user:
        locked = (os.system('icacls "%s" /deny "%s:(W,D)" >nul 2>&1' % (ro, user)) == 0)
    try:
        ok, why = G.save({"windows": {}}, p)
        _ok("T4a 只读目录 save -> False + 带原因", (not ok) and bool(why), "ok=%s why=%s" % (ok, why))
        ok2, info = G.claim("probe", 777, "t4", file=p)
        _ok("T4b 只读目录 claim -> False（degraded/store_error，不是成功）",
            (not ok2) and info.get("code") in ("owner_degraded", "owner_store_error"),
            "ok=%s code=%s" % (ok2, info.get("code")))
        n, okr, whyr = G.release(hwnd=777, file=p, detail=True)
        _ok("T4c 只读目录 release -> ok=False 且 n=-1", (n == -1) and (okr is False) and bool(whyr),
            "n=%s ok=%s why=%s" % (n, okr, whyr))
    finally:
        if locked:
            os.system('icacls "%s" /remove:d "%s" >nul 2>&1' % (ro, user))


# ==== T5 死条目口径（只此一份）：max(ttl*2,300) ====
def t5_dead_keep(d):
    p = os.path.join(d, "dead.json")
    now = time.time()
    G.save({"windows": {
        "1": _ent("a", at=now - 301, ttl=120),   # 死（>300）
        "2": _ent("a", at=now - 290, ttl=120),   # 活（<300）
        "3": _ent("a", at=now - 239, ttl=120),   # 活
        "4": _ent("a", at=now - 601, ttl=300),   # 死（>max(600,300)=600）
        "5": _ent("a", at=now - 599, ttl=300),   # 活（<600）
    }}, p)
    obj, st = G.load_ex(p)
    keys = sorted(obj["windows"]) if obj else []
    _ok("T5a 死条目按 max(ttl*2,300) 清：留 2/3/5",
        keys == ["2", "3", "5"], "keys=%s state=%s" % (keys, st))
    _ok("T5b ttl=120 -> 阈值 300；ttl=300 -> 阈值 600",
        G.dead_keep({"ttl": 120}) == 300.0 and G.dead_keep({"ttl": 300}) == 600.0,
        "120->%s 300->%s" % (G.dead_keep({"ttl": 120}), G.dead_keep({"ttl": 300})))
    # 三处包装必须与唯一实现同口径
    _ok("T5c 三处包装的 dead_keep / TTL 同源",
        S._owner_dead_keep({"ttl": 300}) == V._own_dead_keep({"ttl": 300}) == 600.0
        and S.OWNER_TTL == V.OWN_TTL == B.DEFAULT_OWNER_TTL == G.TTL_DEFAULT_S == 120,
        "S=%s V=%s B=%s G=%s" % (S.OWNER_TTL, V.OWN_TTL, B.DEFAULT_OWNER_TTL, G.TTL_DEFAULT_S))
    _ok("T5d 三处指向同一张表文件",
        os.path.abspath(S.OWNERF) == os.path.abspath(V.OWNF) == os.path.abspath(B.OWNER_FILE)
        == os.path.abspath(G.OWNER_FILE),
        "%s | %s | %s" % (S.OWNERF, V.OWNF, B.OWNER_FILE))


# ==== T6 同进程多线程（服务是多线程 HTTP）：并发 claim 不丢 ====
def t6_threads(d):
    p = os.path.join(d, "thr.json")
    errs = []

    def work(tag, base):
        for i in range(25):
            ok, info = G.claim(tag, base + i, "t6", file=p)
            if not ok:
                errs.append((tag, base + i, info.get("code")))
            G.claim(tag, base + i, "t6", file=p)     # 续期

    ths = [threading.Thread(target=work, args=("cli", 1000)), threading.Thread(target=work, args=("svc", 2000)),
           threading.Thread(target=work, args=("cli", 3000)), threading.Thread(target=work, args=("svc", 4000))]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    obj, _st = G.load_ex(p)
    n = len((obj or {"windows": {}})["windows"])
    _ok("T6 4 线程 × 25 窗口并发 claim/续期 -> 100 条全在", n == 100 and not errs,
        "kept=%d errs=%s" % (n, errs[:5]))


# ==== T7 原子写：不留临时文件 ====
def t7_atomic(d):
    p = os.path.join(d, "atomic.json")
    for i in range(20):
        G.save({"windows": {str(i): _ent("a")}}, p)
    left = [f for f in os.listdir(d) if ".tmp." in f]
    _ok("T7 20 次写盘后目录里没有残留临时文件", not left, "left=%s" % left[:5])


def main():
    no_conc = "--no-conc" in sys.argv
    d = _tmpdir()

    def _prod():
        try:
            return open(G.OWNER_FILE, "rb").read()
        except Exception:
            return b"<missing>"

    prod0 = _prod()
    try:
        if not no_conc:
            t1_conc(d)
        pbad, raw = t2_tristate(d)
        t3_bad_no_overwrite(pbad, raw)
        t4_readonly(d)
        t5_dead_keep(d)
        t6_threads(d)
        t7_atomic(d)
    finally:
        try:
            shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass
    _ok("T8 生产归属表一个字节都没被本测试改过", _prod() == prod0, "prod=%s" % G.OWNER_FILE)
    fails = [x for x in OUT if not x["pass"]]
    print(json.dumps({"pass": len(OUT) - len(fails), "total": len(OUT), "fails": fails},
                     ensure_ascii=False, indent=1))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
