# -*- coding: utf-8 -*-
"""测试_锁_并发接管.py

P0 lock-stale-takeover-remove-race 常驻测试：
1) acquire() 的陈旧锁接管路径统一走 steal() 原子改名（steal_guard=False 也一样）；
2) 两个进程同时对同一把陈旧锁 steal()，恰好一个赢；
3) 两个进程同时 acquire() 同一把陈旧锁，临界区内不出现双持。
输出末行：{"pass":N,"total":M,"fails":[...]}
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import 锁 as L  # noqa: E402

CHILD = r'''
import json, os, sys, time
HERE, MODE, PATH, TOK, BARRIER, RES, LOG, HOLD = sys.argv[1:9]
sys.path.insert(0, HERE)
import 锁 as L
open(os.path.join(os.path.dirname(RES), os.path.basename(TOK) + ".ready"), "w").close()
t0 = time.time()
while not os.path.exists(BARRIER):
    if time.time() - t0 > 10:
        sys.exit(3)
    time.sleep(0.001)
ok = False
if MODE == "steal":
    ok = bool(L.steal(PATH, TOK, stale_s=0.02, check_pid=False, assume_stale_without_age=True))
else:
    # 与 任务.acquire_run_lock / 任务簿._Lock 同口径：check_pid=True，死 pid 判陈旧；
    # 赢家新建的锁 pid 活着，不会再被判陈旧（不能用 check_pid=False 的纯锁龄口径，
    # 那会在 50ms 后把赢家的新锁也当陈旧，测出的“没人赢”是测试语义错配）。
    h = L.acquire(PATH, stale_s=None, stale_live_pid_s=None, timeout_s=None,
                  attempts=2, retry_on_busy=False, poll_s=0, check_pid=True,
                  assume_stale_without_age=True)
    if h:
        ok = True
        crit = PATH + ".critical"
        try:
            fd = os.open(crit, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, TOK.encode("ascii"))
            finally:
                os.close(fd)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write("enter " + TOK + "\n")
            time.sleep(float(HOLD))
            with open(crit, "r", encoding="ascii") as f:
                got = f.read()
            if got != TOK:
                with open(LOG, "a", encoding="utf-8") as f:
                    f.write("broken " + TOK + "\n")
            with open(LOG, "a", encoding="utf-8") as f:
                f.write("exit " + TOK + "\n")
        except FileExistsError:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write("overlap " + TOK + "\n")
        finally:
            try:
                os.remove(crit)
            except OSError:
                pass
            h.release()
with open(RES, "w", encoding="utf-8") as f:
    json.dump({"ok": ok}, f)
'''


def _make_stale(path):
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"pid": 999999999, "token": "old", "at": 1.0}')
    old = time.time() - 3600
    try:
        os.utime(path, (old, old))
    except OSError:
        pass


def _race(mode, rounds, hold="0"):
    fails = []
    checks = 0
    script = os.path.join(tempfile.gettempdir(), "_lock_race_child_%d.py" % os.getpid())
    with open(script, "w", encoding="utf-8") as f:
        f.write(CHILD)
    try:
        for i in range(rounds):
            d = tempfile.mkdtemp(prefix="lockrace_")
            path = os.path.join(d, "x.lock")
            log = os.path.join(d, "crit.log")
            _make_stale(path)
            barrier = os.path.join(d, "go")
            procs = []
            toks = []
            for k in range(2):
                tok = "p%d_%s" % (k, os.urandom(6).hex())
                toks.append(tok)
                res = os.path.join(d, "res_%d.json" % k)
                procs.append((subprocess.Popen(
                    [sys.executable, script, HERE, mode, path, tok, barrier, res, log, hold],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE), res))
            deadline = time.time() + 10
            while time.time() < deadline:
                if all(os.path.exists(os.path.join(d, toks[k] + ".ready")) for k in range(2)):
                    break
                time.sleep(0.001)
            open(barrier, "w").close()
            outs = []
            for p, res in procs:
                _, err = p.communicate(timeout=20)
                if p.returncode != 0:
                    fails.append("round %d child rc=%d err=%s" % (i, p.returncode, (err or b"")[:200]))
                    outs.append(False)
                    continue
                try:
                    outs.append(bool(json.load(open(res, encoding="utf-8")).get("ok")))
                except Exception as e:
                    fails.append("round %d bad result: %r" % (i, e))
                    outs.append(False)
            checks += 1
            if mode == "steal":
                if sum(outs) != 1:
                    fails.append("round %d steal winners=%d (%s)" % (i, sum(outs), outs))
            else:
                if sum(outs) < 1:
                    fails.append("round %d acquire nobody won" % i)
                if os.path.exists(log):
                    txt = open(log, encoding="utf-8").read()
                    if "overlap" in txt or "broken" in txt:
                        fails.append("round %d critical-section violation: %s" % (i, txt.strip()))
            # 清掉本轮锁文件与残留，避免跨轮串味
            for fn in os.listdir(d):
                try:
                    os.remove(os.path.join(d, fn))
                except OSError:
                    pass
            try:
                os.rmdir(d)
            except OSError:
                pass
    finally:
        try:
            os.remove(script)
        except OSError:
            pass
    return checks, fails


def _test_acquire_uses_steal_even_with_false_flag():
    """acquire(steal_guard=False) 的陈旧锁路径也必须调用 steal()，不能回退 os.remove。"""
    fails = []
    d = tempfile.mkdtemp(prefix="lockguard_")
    path = os.path.join(d, "g.lock")
    _make_stale(path)
    called = {"n": 0}
    orig = L.steal

    def spy(p, token="", **kw):
        called["n"] += 1
        return orig(p, token, **kw)

    L.steal = spy
    try:
        h = L.acquire(path, stale_s=0.05, timeout_s=None, attempts=2,
                      retry_on_busy=False, poll_s=0, check_pid=False,
                      assume_stale_without_age=True, steal_guard=False)
        if not h.acquired or called["n"] != 1:
            fails.append("steal_guard=False: acquired=%r steal_calls=%d"
                         % (getattr(h, "acquired", None), called["n"]))
        else:
            h.release()
    except Exception as e:
        fails.append("steal_guard=False raised: %r" % (e,))
    finally:
        L.steal = orig
        for fn in os.listdir(d):
            try:
                os.remove(os.path.join(d, fn))
            except OSError:
                pass
        try:
            os.rmdir(d)
        except OSError:
            pass
    return fails


def main():
    total = 0
    fails = []
    total += 1
    fails += _test_acquire_uses_steal_even_with_false_flag()
    n1, f1 = _race("steal", 12)
    total += n1
    fails += f1
    n2, f2 = _race("acquire", 8, hold="0.12")
    total += n2
    fails += f2
    print(json.dumps({"pass": total - len(fails), "total": total, "fails": fails},
                     ensure_ascii=False))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
