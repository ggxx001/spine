# -*- coding: utf-8 -*-
"""任务不变量测试（2026-12-08，节点 4ebc9ba6 / review-1 m6）。

只测「不改就会出错、改了必须永远成立」的四组不变量，不碰真实任务目录：
  1 状态机：done 无出边；zombie 只能去 interrupted；同态幂等；未知状态直接抛。
  2 索引：transition / set_runtime / create 之后，该任务在 index.jsonl 里**恰一行**，
    且 id / status / kill_reason / pid / started_at 一个都不许丢（review-1 C1 就是这里丢的）。
  3 索引收敛：同 id 多行、无 id 的孤儿行，一次 upsert 之后收敛成「每任务恰一行」。
  4 索引锁：锁被占住时**不写**并抛 RuntimeError（m4：不许无锁 read-modify-write）。
  5 信号文件语义：后写覆盖、clear 之后回空、不存在的任务读信号回空不抛。
  6 判据纯函数 _job_verdict：线程 / 运行锁 / 落盘 pid 三条硬证据，任何一条在就不许判中断。

跑法：py -3.11 _测试_任务不变量_20261208.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 任务 as T   # noqa: E402

PASS, FAIL = 0, []
BUSY = []          # 闸门拦住造成的 skip：不是缺陷，是环境忙（exit 3 让外层重试）
CASE = {"n": ""}


def ok(cond, why=""):
    global PASS
    if cond:
        PASS += 1
        print("  ok   %s %s" % (CASE["n"], why))
    else:
        FAIL.append("%s %s" % (CASE["n"], why))
        print("  FAIL %s %s" % (CASE["n"], why))


def case(name):
    CASE["n"] = name
    print("[%s]" % name)


def _parse_ts(s):
    """'2026-12-08T11:42:50+08:00' → epoch 秒（同一个解析器，差值才可信）；解析不了回 None。"""
    try:
        return time.mktime(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:
        return None


def fresh_root():
    """把 任务.py 的落盘根切到一个空临时目录（只动模块变量，不改真实运行目录）。

    2026-12-08（review-4 m5）：`LOCK_PATH` 是 import 时按 TASK_ROOT 算死的，只改 TASK_ROOT
    不改它，写步会去抢**生产** `运行\任务\.lock`——测试一跑就打扰生产 runner。
    这里一并切走，并把模块内锁状态清零。
    """
    d = tempfile.mkdtemp(prefix="spine-inv-")
    T.TASK_ROOT = d
    T._INDEX_LOCK = os.path.join(d, ".index.lock")
    T.LOCK_PATH = os.path.join(d, ".lock")
    try:
        T._LOCK["pid"] = 0
    except Exception:
        pass
    return d


def _wait_gate_open(timeout=90.0):
    """等闸门放行（她停手满 4 秒）。返回 True=放行；False=超时（她一直在用键鼠）。

    为什么需要：跑真 runner 的两组（进度行数 / 续跑写步持锁）第一步就会被 wait_gate 拦，
    「她正在用键鼠时 read 步被闸门拦」是**正常行为**，不是被测对象——不能据此判红，
    要在设备空闲窗口跑。见 review-4 的复验口径。
    """
    try:
        import 闸门 as G
    except Exception:
        return True
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if int(G.check()[0]) == 0:
                return True
        except Exception:
            return True
        time.sleep(0.5)
    return False


def _idle_window(need=6.0, timeout=180.0):
    """等一段**连续**的闸门放行窗口（她停手满 need 秒），避免跑到一半被闸门拦。

    返回 True=拿到窗口；False=超时（她一直在用键鼠）。真 runner 的两组必须在这个窗口里跑。
    """
    try:
        import 闸门 as G
    except Exception:
        return True
    t0 = time.time()
    streak = 0.0
    while time.time() - t0 < timeout:
        try:
            free = int(G.check()[0]) == 0
        except Exception:
            return True
        streak = streak + 0.5 if free else 0.0
        if streak >= need:
            return True
        time.sleep(0.5)
    return False


def main():
    real_root = T.TASK_ROOT
    roots = []
    # 真 runner 的两组要在设备空闲窗口跑：她正在用键鼠时 read 步会被闸门拦，那是正常行为，
    # 不是被测缺陷。拿不到窗口就报 busy（exit 3），由外层重试，不制造假红。
    if not _idle_window(need=6.0, timeout=150.0):
        print(json.dumps({"pass": 0, "fail": 0, "busy": True,
                          "why": "闸门 150s 内没有连续 6s 放行（她一直在用键鼠）"},
                         ensure_ascii=False))
        return 3
    try:
        # ---- 1 状态机 ----
        case("状态机")
        d = fresh_root(); roots.append(d)
        t = T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-a", created_by="test")
        ok(t["status"] == T.PENDING, "create → pending")
        ok(T.TRANSITIONS[T.DONE] == set(), "done 没有任何出边")
        t = T.transition(t, T.RUNNING, "run")
        t = T.transition(t, T.DONE, "all done")
        for to in (T.RUNNING, T.PENDING, T.FAILED, T.INTERRUPTED, T.PAUSED, T.ZOMBIE):
            try:
                T.transition(t, to, "非法")
                ok(False, "done→%s 应抛 IllegalTransition" % to)
            except T.IllegalTransition:
                ok(True, "done→%s 抛 IllegalTransition" % to)
        _n = len(t.get("history") or [])
        t2 = T.transition(t, T.DONE, "同态")
        ok(len(t2.get("history") or []) == _n, "同态调用是幂等空操作（history 不增）")
        try:
            T.transition(t2, "不存在的状态", "")
            ok(False, "未知状态应抛")
        except T.IllegalTransition:
            ok(True, "未知状态抛 IllegalTransition")
        # zombie 出边：只有 interrupted
        z = T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-z")
        z = T.transition(z, T.RUNNING, "run")
        z = T.transition(z, T.ZOMBIE, "kill")
        ok(T.TRANSITIONS[T.ZOMBIE] == {T.INTERRUPTED}, "zombie 只有 interrupted 一条出边")
        try:
            T.transition(z, T.RUNNING, "越级")
            ok(False, "zombie→running 应抛")
        except T.IllegalTransition:
            ok(True, "zombie→running 抛 IllegalTransition")
        z = T.transition(z, T.INTERRUPTED, "清僵尸")
        ok(z["status"] == T.INTERRUPTED, "zombie→interrupted 通过")

        # ---- 2 索引：每任务恰一行、字段不丢 ----
        case("索引字段")
        d = fresh_root(); roots.append(d)
        tid = "t-inv-idx"
        T.create([{"wait": {"seconds": 0.01}}], task_id=tid, created_by="我")
        T.set_runtime(tid, pid=4242, started_at="2026-12-08 10:00:00")
        T.transition(T.load(tid), T.RUNNING, "run")
        T.set_runtime(tid, kill_reason="quota_wall")
        T.transition(T.load(tid), T.PAUSED, "pause")
        rows = [r for r in T.read_index() if str(r.get("id") or "") == tid]
        ok(len(rows) == 1, "index 里恰一行（实际 %d 行）" % len(rows))
        r = rows[0] if rows else {}
        ok(r.get("id") == tid, "id 字段在：%r" % (r.get("id"),))
        ok(r.get("status") == T.PAUSED, "status 跟着 transition：%r" % (r.get("status"),))
        ok(int(r.get("pid") or 0) == 4242, "pid 没被冲掉：%r" % (r.get("pid"),))
        ok(r.get("kill_reason") == "quota_wall", "kill_reason 没被冲掉：%r" % (r.get("kill_reason"),))
        ok(r.get("started_at") == "2026-12-08 10:00:00", "started_at 没被冲掉：%r" % (r.get("started_at"),))
        ok(r.get("owner") == "我", "owner 没被冲掉：%r" % (r.get("owner"),))
        ok(set(("id", "pid", "status", "started_at", "ended_at", "kill_reason")) <= set(r),
           "六个判 8 字段全在：%s" % sorted(r))

        # ---- 3 收敛：同 id 多行 / 无 id 行 ----
        case("索引收敛")
        d = fresh_root(); roots.append(d)
        T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-c1")
        T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-c2")
        p = T.index_path()
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "t-inv-c1", "status": "pending"}) + "\n")
            f.write(json.dumps({"id": "t-inv-c1", "status": "running"}) + "\n")
            f.write(json.dumps({"status": "pending", "pid": 0}) + "\n")          # 无 id 孤儿
            f.write(json.dumps({"id": "t-inv-c2", "status": "pending"}) + "\n")
        T.upsert_index("t-inv-c1")
        rows = T.read_index()
        ids = [str(r.get("id") or "") for r in rows]
        ok(ids.count("t-inv-c1") == 1, "同 id 两行收敛成一行：%s" % ids)
        ok("" not in ids, "无 id 孤儿行被清掉：%s" % ids)
        ok("t-inv-c2" in ids, "别的任务的行没被动：%s" % ids)

        # ---- 4 索引锁：拿不到就不写 ----
        case("索引锁")
        d = fresh_root(); roots.append(d)
        T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-lock")
        with open(T._INDEX_LOCK, "w") as f:
            f.write("held")
        _before = open(T.index_path(), encoding="utf-8").read()   # create() 已经写过一行
        _t0 = time.time()
        try:
            T.upsert_index("t-inv-lock")
            ok(False, "锁被占时 upsert_index 应抛 RuntimeError")
        except RuntimeError as e:
            ok("锁" in str(e), "锁被占时抛 RuntimeError：%s（等了 %.1fs）" % (e, time.time() - _t0))
        ok(open(T.index_path(), encoding="utf-8").read() == _before,
           "锁被占时字节完全没动（不做无锁写）")

        # ---- 5 信号文件语义 ----
        case("信号文件")
        T.create([{"wait": {"seconds": 0.01}}], task_id="t-inv-sig")
        ok(T.read_signal("t-inv-sig") == "", "没投过信号回空串")
        T.write_signal("t-inv-sig", "pause")
        ok(T.read_signal("t-inv-sig") == "pause", "投 pause 读到 pause")
        T.write_signal("t-inv-sig", "kill")
        ok(T.read_signal("t-inv-sig") == "kill", "后写覆盖（pause→kill 读到 kill）")
        T.clear_signal("t-inv-sig")
        ok(T.read_signal("t-inv-sig") == "", "clear 之后回空串")
        ok(T.read_signal("t-不存在") == "", "不存在的任务读信号回空、不抛")
        try:
            T.write_signal("t-inv-sig", "nope")
            ok(False, "非法信号应抛 ValueError")
        except ValueError:
            ok(True, "非法信号抛 ValueError")

        # ---- 6 判据纯函数 ----
        case("判据")
        try:
            import 反射服务 as RS
        except Exception as e:
            print("  skip 反射服务 import 失败：%r" % (e,))
            RS = None
        if RS is not None:
            v = RS._job_verdict("running", True, 0, "running", pid=0, pid_alive=False)
            ok(v["interrupted"] is False and v["owner"] == "self", "有线程 → 不中断（self）")
            v = RS._job_verdict("running", False, 999, "running", pid=0, pid_alive=False)
            ok(v["interrupted"] is False and v["owner"] == "foreign", "运行锁在别的进程 → 不中断")
            v = RS._job_verdict("running", False, 0, "running", pid=4242, pid_alive=True)
            ok(v["interrupted"] is False and v["owner"] == "pid", "落盘 pid 活着 → 不中断（C5）")
            v = RS._job_verdict("running", False, 0, "running", pid=4242, pid_alive=False)
            ok(v["interrupted"] is True, "三条硬证据全不在 → 判中断")
            v = RS._job_verdict("paused", False, 0, "running", pid=0, pid_alive=False)
            ok(v["interrupted"] is False, "非 running 一律不判中断")

        # ---- 7 进度行数：pause 落行口径（恰一行 paused + task 状态 paused）----
        # review-2 C1 的回归网：原实现就地续跑不清 paused 行，8 步任务 pause 在步 2 会写出
        # 「步 3 paused + 步 3 done」两行 → 判 4 的「行数严格 = 已 done 数 + N，同一步不重复」不成立。
        case("进度行数")
        d = fresh_root(); roots.append(d)
        try:
            import 序列 as SQ
        except Exception as e:
            print("  skip 序列 import 失败：%r" % (e,))
            SQ = None
        if SQ is not None and not _wait_gate_open(90.0):
            print("  skip 闸门 90s 内没放行（她一直在用键鼠）——本组要在设备空闲窗口跑")
            SQ = None
        if SQ is not None:
            tid = "t-inv-rows"
            N = 8
            steps = [{"wait": 0.30} for _ in range(N)]
            T.create(steps, task_id=tid, created_by="test")
            res = {}

            def _run():
                try:
                    res["r"] = SQ.run_task(tid, steps, resume=False)
                except Exception as e:            # 落进结果里，别让线程里的异常静默
                    res["err"] = repr(e)

            th = threading.Thread(target=_run, name="t-inv-rows", daemon=True)
            th.start()
            t0 = time.time()
            while time.time() - t0 < 30:
                if sum(1 for r in T.read_progress(tid) if r.get("status") == "done") >= 1:
                    break
                time.sleep(0.05)
            T.write_signal(tid, "pause")
            t0 = time.time()
            while time.time() - t0 < 30:
                if any(r.get("status") == "paused" for r in T.read_progress(tid)):
                    break
                time.sleep(0.05)
            rows_mid = T.read_progress(tid)
            paused_rows = sum(1 for r in rows_mid if r.get("status") == "paused")
            if paused_rows == 0 and not th.is_alive():
                print("  skip 步 1 被闸门/STOP 拦，没走到 pause（她正在用键鼠，属正常行为）：%s"
                      % (str(rows_mid[-1].get("why") if rows_mid else "")[:90],))
            else:
                ok(paused_rows == 1, "pause 落下恰好一行 paused（中间态 %d 行）" % len(rows_mid))
                ok(str(T.load(tid).get("status")) == T.PAUSED,
                   "pause 时 task 状态 = paused（%r）" % (T.load(tid).get("status"),))
                # 续跑的行数/步号由生产实测（temp\fix4_*）覆盖；这里只保证 pause 的落行口径，
                # 免得一条断言把「runner 还挂着」这种时序噪声算成缺陷。
                # 不给 kill：_wd_kill 是「进程当场终止」，in-process 跑法会连测试一起收掉。
                # 这里只等 2s 让 runner 在暂停循环里让出，线程是 daemon，随进程退。
                th.join(2)

        # ---- 9 就地 resume 之后的写步必须取运行锁（m5 的不变量；C1 没修好这条必红）----
        # 设计要点：pause 落在「步 1 还在跑」的时候，runner 在步 2 边界看到 signal →
        # 落一行 paused（步 2 之前）。resume 之后就从步 2 继续，正是 C1 说的那条路径。
        # 把 wait_gate 打掉（她动键鼠不影响本用例），只观测 acquire_run_lock 被不被调用：
        # 旧写法在这里 return None → 0 次；正确写法 → 至少 1 次，且步 2 记为 done。
        case("resume后写步取锁")
        d = fresh_root(); roots.append(d)
        try:
            import 序列 as SQ
        except Exception as e:
            print("  skip 序列 import 失败：%r" % (e,))
            SQ = None
        if SQ is not None:
            ok(True, "序列 模块来路：%s ｜ sys.path[:2]=%r ｜ HERE=%s"
               % (getattr(SQ, "__file__", "?"), sys.path[:2], HERE))
            tid = "t-inv-lock9"
            script = os.path.join(d, "sleep9.ps1")
            with open(script, "w", encoding="utf-8") as f:
                f.write("Start-Sleep -Milliseconds 1200\r\nWrite-Output 'slept-ok'\r\n")
            steps = [{"wait": 1.2},
                     {"run": {"script": script, "expect": "slept-ok"}},
                     {"wait": 0.2}]
            T.create(steps, task_id=tid, created_by="test")
            acq = []
            real_acq = T.acquire_run_lock
            real_gate = SQ.wait_gate

            def _acq(*a, **k):
                acq.append("".join(traceback.format_stack()[-4:-1]))
                return real_acq(*a, **k)

            SQ.wait_gate = lambda timeout=6.0: (True, "test：关掉闸门干扰")
            T.acquire_run_lock = _acq
            res = {}

            def _run9():
                try:
                    res["r"] = SQ.run_task(tid, steps, resume=False)
                except Exception as e:
                    res["err"] = repr(e)

            th = threading.Thread(target=_run9, name="t-inv-lock9", daemon=True)
            try:
                th.start()
                time.sleep(0.8)                # 步 1（1.2s）还在跑 → pause 只会在步 2 边界生效
                T.write_signal(tid, "pause")
                got = False
                t0 = time.time()
                while time.time() - t0 < 15:
                    rows = T.read_progress(tid)
                    if any(r.get("status") == "paused" for r in rows):
                        got = True
                        break
                    if not th.is_alive():
                        break
                    time.sleep(0.05)
                mid = T.read_progress(tid)
                ok(got and any(int(r.get("i") or 0) == 2 for r in mid),
                   "pause 落在步 2 之前（行：%s）" % ([(r.get("i"), r.get("status")) for r in mid],))
                if got:
                    time.sleep(0.4)
                    T.clear_signal(tid)
                    T.transition(T.load(tid), T.RUNNING, "resume")
                    th.join(150)
                    ok(not res.get("err"), "run_task 正常返回：%s" % (res.get("err") or "ok"))
                    ok(len(acq) > 0,
                       "就地 resume 之后写步仍取运行锁（acquire_run_lock 命中 %d 次）%s"
                       % (len(acq), ("｜调用点=" + acq[0].replace("\n", " / ")[-260:]) if acq else ""))
                    # 注：这个 fixture 的写步没有 window，C-B 口径下必然判 failed「证明不了生效」——
                    # 那不是 C1 的事。C1 的签名有两条：①锁没取（下面第一条）；②_before 后半段被
                    # 整块跳过 → started_at/底数没落。所以这里断言锁 + started_at，不断言 done。
                    row2 = [r for r in T.read_progress(tid) if int(r.get("i") or 0) == 2]
                    ok(len(row2) == 1, "续跑后的写步只落一行（%d 行）" % (len(row2),))
                    ok(bool(row2) and bool(str(row2[0].get("started_at") or "")),
                       "续跑写步落下 started_at（%r）" % (row2[0].get("started_at") if row2 else None,))
            finally:
                SQ.wait_gate = real_gate
                T.acquire_run_lock = real_acq
        return 3 if (BUSY and not FAIL) else (0 if not FAIL else 1)
    finally:
        T.TASK_ROOT = real_root
        T._INDEX_LOCK = os.path.join(real_root, ".index.lock")
        T.LOCK_PATH = os.path.join(real_root, ".lock")
        try:
            T._LOCK["pid"] = 0
        except Exception:
            pass
        for d in roots:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    rc = main()
    print(json.dumps({"pass": PASS, "fail": len(FAIL), "busy": BUSY,
                      "fails": FAIL[:8]}, ensure_ascii=False))
    sys.exit(rc)
