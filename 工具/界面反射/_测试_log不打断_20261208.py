# -*- coding: utf-8 -*-
"""不变量：log() 抛异常时，submit/resume 仍然 200 且任务能跑完（review-4 m4）。

背景：复审那轮 5 条 submit 全 500（body `[Errno 22] Invalid argument`）。
根因不是任务本身，而是 `反射服务.log()` 在 do_POST 调用链上 `print(..., flush=True)`
抛了异常（stdout 被关/被重定向坏掉）→ 请求被打成 500。

本测试的「坏」要落在 log() **内部**用的 stdout 上，而不是把 `RS.log` 整个换掉：
换掉 log 等于绕过被测的防御本身，测出来的 500 是测试自己的假象。

用例：
  A 服务侧：sys.stdout 坏掉 → POST /job 仍 200 且任务能跑完
  C 调用侧：sys.stdout 坏掉时直接调 RS.log() 不外抛，且把原因落到 stderr
  D 运行器侧：sys.stdout 坏掉时 序列.run_task 里 log() 不打断任务
  E 恢复后：真 log 下 POST /job 仍 200（没有把正常路径搞坏）

跑法：主动在空闲窗口跑（她正在用键鼠时闸门会拦第 1 步，属正常行为，见下面的 skip 分支）。
产出：最后一行 JSON {"pass":N,"fail":M,"fails":[...]}；退出码 0=全过。
"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

REAL_OUT = sys.stdout
REAL_ERR = sys.stderr

PASS = []
FAIL = []


def ok(cond, why):
    (PASS if cond else FAIL).append(why)
    REAL_OUT.write("  %s %s\n" % ("ok  " if cond else "FAIL", why))
    REAL_OUT.flush()


class Broken:
    """坏掉的 stdout：write/flush 一律 OSError(22)，与复审那轮的报错一致。"""

    def write(self, *_a, **_k):
        raise OSError(22, "Invalid argument")

    def flush(self, *_a, **_k):
        raise OSError(22, "Invalid argument")

    def isatty(self):
        return False

    def close(self):
        pass


def _post(port, path, obj, timeout=20.0):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data,
                                 headers={"Content-Type": "application/json",
                                          "X-Spine-Token": "test",
                                          "X-Spine-Owner": "m4-test"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            j = json.loads(body)
        except Exception:
            j = {"raw": body}
        return e.code, j


def _wait_done(T, tid, timeout=90.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = T.load(tid).get("status")
        if st in (T.DONE, T.FAILED, T.INTERRUPTED, getattr(T, "CANCELLED", "cancelled")):
            return st
        time.sleep(0.05)
    return T.load(tid).get("status")


def _gate_open():
    try:
        import 闸门 as G
        return int(G.check()[0]) == 0
    except Exception:
        return True


def _wait_gate_open(timeout=90.0):
    """等闸门放行（她停手满 4 秒）：任务步要在空闲窗口跑，否则第 1 步就被闸门拦。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if _gate_open():
            return True
        time.sleep(0.5)
    return False


def _blocked_by_gate(T, tid):
    for r in T.read_progress(tid) or []:
        s = str(r.get("why") or "")
        if "闸门" in s or "STOP" in s:
            return s
    return ""


def main():
    os.environ["SPINE_AUTH"] = "off"
    import 任务 as T
    import 反射服务 as RS

    d = tempfile.mkdtemp(prefix="spine-m4-")
    old = (T.TASK_ROOT, getattr(T, "LOCK_PATH", None))
    T.TASK_ROOT = d
    T.LOCK_PATH = os.path.join(d, ".lock")
    try:
        T._LOCK["pid"] = 0
    except Exception:
        pass

    srv = RS.ThreadingHTTPServer(("127.0.0.1", 0), RS.H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, name="m4-srv", daemon=True).start()
    REAL_OUT.write("[服务] 127.0.0.1:%d（任务根=%s）\n" % (port, d))
    REAL_OUT.flush()

    steps = [{"wait": 0.25}, {"wait": 0.25}]
    tid_A = ""

    # ---- A 服务侧：stdout 坏掉，submit 仍要 200 ----
    REAL_OUT.write("[A] 服务侧 stdout 坏掉（log 内部 print 抛 OSError(22)）\n")
    sys.stdout = Broken()
    try:
        code, body = _post(port, "/job", {"steps": steps, "name": "m4-broken-stdout"})
    finally:
        sys.stdout = REAL_OUT
    ok(code == 200, "stdout 坏掉时 POST /job 仍 200（实测 %s，body=%s）"
       % (code, json.dumps(body, ensure_ascii=False)[:160]))
    ok(bool(body.get("ok")) is True, "回执 ok:true（%r）" % (body.get("ok"),))
    tid_A = str(body.get("task_id") or "")
    ok(bool(tid_A), "拿到 task_id（%r）" % (tid_A,))

    # ---- D 运行器侧：stdout 坏掉时 序列 里 log() 不打断任务 ----
    # 边界说明（写清楚，免得后来人以为漏测）：A 里 /job 起的**子进程**读的是默认 运行\任务，
    # 本测试把 TASK_ROOT 指到了临时目录而子进程不继承模块变量，所以那条子进程必然 rc=2
    # "没有步可跑"——这是 harness 边界，不是缺陷。真正的不变量在这里验：同一条任务、同一组
    # 步骤，在本进程里以「stdout 坏掉」把 run_task 跑一遍，必须跑完并落满 progress 行。
    REAL_OUT.write("[D] stdout 坏掉时 run_task 仍要把任务跑完\n")
    if tid_A:
        try:
            import 序列 as SQ
        except Exception as e:
            SQ = None
            REAL_OUT.write("  skip 序列 import 失败：%r\n" % (e,))
        if SQ is not None:
            real_gate = SQ.wait_gate
            SQ.wait_gate = lambda timeout=6.0: (True, "test：关掉闸门干扰")
            sys.stdout = Broken()
            err = None
            try:
                SQ.run_task(tid_A, steps, resume=False)
            except BaseException as e:        # noqa: BLE001 —— 外抛就是 bug
                err = e
            finally:
                sys.stdout = REAL_OUT
                SQ.wait_gate = real_gate
            ok(err is None, "log 抛异常时任务仍能跑完（run_task 外抛=%r）" % (err,))
            rows = T.read_progress(tid_A)
            ok(len(rows) == len(steps), "进度落盘 %d 行（实测 %d）" % (len(steps), len(rows)))
            ok(all(r.get("status") == "done" for r in rows),
               "每步都记 done（%s）" % ([r.get("status") for r in rows],))

    # ---- C 调用侧：log() 自己抗造，不外抛，落 stderr ----
    REAL_OUT.write("[C] 直接调 RS.log()，stdout 坏、stderr 收走\n")
    buf = io.StringIO()
    sys.stdout = Broken()
    sys.stderr = buf
    raised = None
    try:
        RS.log("m4 自检行")
    except BaseException as e:            # noqa: BLE001 —— 外抛就是 bug
        raised = e
    finally:
        sys.stdout = REAL_OUT
        sys.stderr = REAL_ERR
    ok(raised is None, "stdout 坏掉时 log() 不向外抛（raised=%r）" % (raised,))
    ok("[log-degraded]" in buf.getvalue(), "原因落到 stderr（%r）" % (buf.getvalue()[:80],))

    # ---- E 恢复后：真 log 下正常路径不受影响 ----
    REAL_OUT.write("[E] 真 log 下再提交一条\n")
    code2, body2 = _post(port, "/job", {"steps": steps, "name": "m4-normal"})
    ok(code2 == 200 and bool(body2.get("ok")), "恢复后仍 200 + ok（实测 %s）" % (code2,))
    srv.shutdown()
    T.TASK_ROOT, T.LOCK_PATH = old[0], old[1]
    REAL_OUT.write(json.dumps({"pass": len(PASS), "fail": len(FAIL),
                               "fails": FAIL[:8]}, ensure_ascii=False) + "\n")
    REAL_OUT.flush()
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
