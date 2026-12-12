# -*- coding: utf-8 -*-
# 用途：节点 1b13efe7（会话租约与资源仲裁）fix-1 的不变量测试。只锁「会静默错」的五类：
#   ① 同窗互斥：同一扇窗第二个 acquire 必 lease_denied 且带 holder（并发下也是 1 条赢）；
#   ② 异窗并行：不同窗口同时 acquire 互不影响，id 互不相同；
#   ③ TTL 到期：过期后别人能拿到同一扇窗；
#   ④ 租约文件原子写：并发写期间任何一次 json.load 都必须解析成功（不许出现半个文件），
#      且读线程必须真读到过（reads>0——否则这条用例等于没验，review-2 m3）；
#   ⑤ 降级不发假牌：写不进文件时 acquire 返回 lease_degraded + lease_warn，且不留内存假牌；
#   ⑥ 抢不到跨进程锁时不发假牌：锁被别人持着（活 pid）→ 同样 lease_degraded，一个字节都不写。
#
# 不锁的：lease_id 的具体取值、文件缩进/字段顺序、expires_at 的绝对数字、锁的实现方式。
# 全跑在 tempfile 的临时租约文件上，不碰 运行\租约.json、不开服务、不动键鼠。
# 跑法：python _测试_租约不变量_20261209.py      末行输出 {"pass":N,"total":M,"fails":[...]}
import json
import os
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import 租约 as L  # noqa: E402

CASES = []
WIN = "租约不变量窗 - Notepad"


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


def fresh():
    """把 LEASE_FILE 指到临时目录（锁文件跟着走），并清掉模块内存兜底。"""
    d = tempfile.mkdtemp(prefix="lease_inv_")
    L.LEASE_FILE = os.path.join(d, "租约.json")
    L._MEM.update({"leases": {}, "denied_total": 0, "on": False, "warn": ""})
    return L.LEASE_FILE


@case("同窗互斥")
def same_window():
    fresh()
    a = L.acquire("inv-A", WIN, 60)
    assert a.get("ok"), "第一个 acquire 没拿到：%r" % (a,)
    b = L.acquire("inv-B", WIN, 60)
    assert b.get("ok") is False, "同窗第二个 acquire 也拿到了（互斥失效）：%r" % (b,)
    assert b.get("reason") == "lease_denied", "拒绝原因不是 lease_denied：%r" % (b,)
    assert b.get("holder") == "inv-A", "拒绝回执没带 holder（读的人没法知道谁占着）：%r" % (b,)


@case("同窗并发只一人赢")
def same_window_race():
    fresh()
    n = 8
    barrier = threading.Barrier(n)
    got = []
    lk = threading.Lock()

    def one(i):
        barrier.wait()
        r = L.acquire("inv-R%02d" % i, WIN, 60)
        with lk:
            got.append(r)

    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    oks = [r for r in got if r.get("ok")]
    assert len(got) == n, "有线程没返回（线程数 %d/%d）" % (len(got), n)
    assert len(oks) == 1, "同窗并发 acquire 赢了 %d 条（应恰好 1）：%r" % (len(oks), oks)
    dead = [r for r in got if not r.get("ok")]
    assert all(r.get("reason") == "lease_denied" and r.get("holder") for r in dead), \
        "被拒的条目里有不带 holder / 原因不对的：%r" % (dead,)


@case("异窗并行")
def other_windows():
    fresh()
    n = 5
    barrier = threading.Barrier(n)
    got = []
    lk = threading.Lock()

    def one(i):
        barrier.wait()
        r = L.acquire("inv-P%d" % i, "租约不变量窗-%d - Notepad" % i, 60)
        with lk:
            got.append(r)

    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert len(got) == n and all(r.get("ok") for r in got), \
        "异窗并行有人没拿到：%r" % (got,)
    ids = {r.get("lease_id") for r in got}
    assert len(ids) == n, "5 个窗口拿到了重复的 lease_id：%r" % (ids,)


@case("TTL 到期可被他人接手")
def ttl_expiry():
    fresh()
    a = L.acquire("inv-T1", "租约不变量TTL窗 - Notepad", 5)
    assert a.get("ok"), "ttl=5 的第一条没拿到：%r" % (a,)
    time.sleep(5.3)
    b = L.acquire("inv-T2", "租约不变量TTL窗 - Notepad", 60)
    assert b.get("ok"), "过期租约没释放，别人拿不到：%r" % (b,)


@case("租约文件原子写")
def atomic_file():
    p = fresh()
    stop = threading.Event()
    bad = []
    reads = [0]
    perm = [0]

    def reader():
        while not stop.is_set():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    json.load(f)
                reads[0] += 1
            except FileNotFoundError:
                pass                    # 第一次写之前还没有文件
            except PermissionError:
                perm[0] += 1            # os.replace 换名那一瞬（Windows sharing violation）：记数，不算坏读
            except Exception as e:
                bad.append("%s: %s" % (type(e).__name__, e))

    def writer(i):
        for k in range(12):
            L.acquire("inv-W%d" % i, "租约不变量并发窗-%d - Notepad" % i, 60)
            L.release("no-such-lease-%d-%d" % (i, k))     # 也走一遍写路径（幂等拒绝也要落盘）

    rt = threading.Thread(target=reader)
    rt.start()
    ts = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    time.sleep(0.1)
    stop.set()
    rt.join(10)
    assert not bad, "并发写期间读到坏文件 %d 次，样例：%r" % (len(bad), bad[:3])
    assert reads[0] > 0, ("整段并发写期间一次成功读都没发生（读线程没跑起来，这条用例等于没验）；"
                          "PermissionError %d 次" % perm[0])
    with open(p, "r", encoding="utf-8") as f:
        d = json.load(f)
    assert isinstance(d.get("leases"), dict), "收尾读回的租约表结构不认识：%r" % (d,)


@case("写不进时不发假牌")
def degrade():
    d = tempfile.mkdtemp(prefix="lease_inv_bad_")
    L.LEASE_FILE = os.path.join(d, "租约.json")
    os.makedirs(L.LEASE_FILE)                    # 同名目录 → 写文件必失败
    L._MEM.update({"leases": {}, "denied_total": 0, "on": False, "warn": ""})
    r = L.acquire("inv-D", "租约不变量降级窗 - Notepad", 60)
    # fix-2（review-2 C2）：写不进就**不发牌**。以前是「照样 ok」，等于让 N 个进程同时以为自己是持窗者。
    assert r.get("ok") is False, "文件写不进时 acquire 仍然发牌（假牌，C2 根因）：%r" % (r,)
    assert r.get("reason") == "lease_degraded", "降级原因不是 lease_degraded：%r" % (r,)
    assert r.get("lease_warn"), "降级了却没带 lease_warn（读的人不知道没拿到牌）：%r" % (r,)
    assert not (L._MEM.get("leases") or {}), \
        "降级却把租约记进了内存表（同进程 check 会认假牌）：%r" % (L._MEM,)
    ok, info = L.check("lease-degraded-must-not-exist")
    assert ok is False, "check 认了降级时并不存在的租约：%r" % (info,)


@case("抢不到跨进程锁时不发假牌")
def lock_busy():
    p = fresh()
    old = L.LOCK_TIMEOUT_S
    L.LOCK_TIMEOUT_S = 0.2                       # 别让用例真等 12 秒
    lk = L._lock_path()
    with open(lk, "w", encoding="utf-8") as f:
        # 活 pid 占着锁：_pid_alive 认得出它活着 → 不许当陈旧锁抢
        json.dump({"pid": os.getppid(), "token": "someone-else", "at": time.time()}, f)
    try:
        r = L.acquire("inv-L", "租约不变量抢锁窗 - Notepad", 60)
    finally:
        L.LOCK_TIMEOUT_S = old
        try:
            os.remove(lk)
        except Exception:
            pass
    assert r.get("ok") is False and r.get("reason") == "lease_degraded", \
        "锁被别人持着还在发牌（C2 根因：无互斥下读-改-写）：%r" % (r,)
    assert r.get("lease_warn"), "降级没带 lease_warn：%r" % (r,)
    assert not os.path.exists(p), "降级却写了租约文件：%s" % p


@case("释放只删自己那把锁")
def release_own_only():
    fresh()
    lk = L._lock_path()
    with open(lk, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "token": "mine", "at": time.time()}, f)
    L._file_lock_release("not-mine")             # 别人（接管者）的 token：不许删
    assert os.path.exists(lk), "释放时删掉了不属于自己的锁（m2：会把接管者的锁拆掉）"
    L._file_lock_release("mine")
    assert not os.path.exists(lk), "自己的锁没删掉"


def main():
    fails = []
    for name, fn in CASES:
        t0 = time.time()
        try:
            fn()
            print(json.dumps({"case": name, "pass": True, "s": round(time.time() - t0, 1)},
                             ensure_ascii=False))
        except Exception as e:
            fails.append({"case": name, "why": "%s: %s" % (type(e).__name__, e),
                          "tb": traceback.format_exc()[-600:]})
            print(json.dumps({"case": name, "pass": False, "why": str(e)}, ensure_ascii=False))
    out = {"pass": len(CASES) - len(fails), "total": len(CASES), "fails": fails}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
