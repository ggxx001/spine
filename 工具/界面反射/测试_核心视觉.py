# -*- coding: utf-8 -*-
# 测试_核心视觉.py —— 核心（反射服务.py）对 worker 的两件事：取数来源、窗口内等待（2026-12-07 fix-5）
#
# 为什么单开一个文件：测试_内存预算.py / 测试_长跑度量.py 都是测 worker 自己的判据（直接 import 视觉进程），
# 这里测的是**核心侧**的客户端行为（/metrics 聚合行从哪取、/vision 遇到 503 怎么等），要跑一个
# 假 worker 的 HTTP 服务，import 的东西也不一样，混在一起会把两个进程的全局状态搅乱。
#
# 每个用例自起一个假 worker（127.0.0.1 随机端口），不改任何正式文件、不碰 8811/8812。
#
#   python 测试_核心视觉.py            # 全跑
#   python 测试_核心视觉.py -k T19     # 只跑名字含 T19 的
import io
import json
import os
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# 假 worker 的属性：每个用例改这里，不需要重启假服务
_MOCK = {
    "start": time.time(),
    "pid": 4242,
    "ready": True,
    "rss": 1000,             # /health.rss —— 工作集（故意与判据值不同）
    "private": 2000,
    "rss_bytes": 2000,       # /health.rss_bytes —— 判据值的兜底来源
    "peak": 2000,
    "budget_bytes": 3758096384,
    "over_budget_total": 0,
    "last_action": "none",          # /health 报的
    "metrics_last_action": "none",  # /metrics 标签报的（可不同）
    "metrics_ok": True,      # False → /metrics 回 500
    "metrics_rss": 5000,     # /metrics 的判据值（故意与 /health 的两个值都不同）
    "metrics_peak": 6000,
    "vision_mode": "ok",     # ok / drain_then_ok / drain_always / err
    "drain_left": 0,         # drain_then_ok 剩余次数
    "retry_after": "0.4",
    "hits": 0,
    "vision_text": "正在增长回收（draining）",
}

_METRICS_TEXT = """# HELP spine_vision_rss_bytes 判据 max(ws,private)
# TYPE spine_vision_rss_bytes gauge
spine_vision_rss_bytes {rss}
# TYPE spine_vision_peak_bytes gauge
spine_vision_peak_bytes {peak}
# TYPE spine_vision_budget_bytes gauge
spine_vision_budget_bytes {budget}
# TYPE spine_vision_over_budget_total counter
spine_vision_over_budget_total {over}
spine_vision_last_action{{action="{la}"}} 1
spine_vision_last_action{{action="none"}} 0
"""


class _H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200, ctype="application/json; charset=utf-8", extra=None):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/health":
            self._send({"ok": True, "pid": _MOCK["pid"], "ready": _MOCK["ready"],
                        "rss": _MOCK["rss"], "private": _MOCK["private"],
                        "rss_bytes": _MOCK["rss_bytes"], "peak": _MOCK["peak"],
                        "budget_bytes": _MOCK["budget_bytes"],
                        "over_budget_total": _MOCK["over_budget_total"],
                        "last_action": _MOCK["last_action"], "ready_wait_s": 30,
                        "uptime_s": time.time() - _MOCK["start"], "calls": 0})
            return
        if p == "/metrics":
            if not _MOCK["metrics_ok"]:
                self._send({"ok": False, "error": "boom"}, 500)
                return
            txt = _METRICS_TEXT.format(rss=_MOCK["metrics_rss"], peak=_MOCK["metrics_peak"],
                                       budget=_MOCK["budget_bytes"],
                                       over=_MOCK["over_budget_total"],
                                       la=_MOCK.get("metrics_last_action") or "none").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(txt)))
            self.end_headers()
            self.wfile.write(txt)
            return
        self._send({"ok": False, "error": "no route " + p}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            body = {}
        p = self.path.split("?")[0]
        if p != "/vision":
            self._send({"ok": False, "error": "no route " + p}, 404)
            return
        _MOCK["hits"] += 1
        mode = _MOCK["vision_mode"]
        if mode == "drain_always" or (mode == "drain_then_ok" and _MOCK["drain_left"] > 0):
            if mode == "drain_then_ok":
                _MOCK["drain_left"] -= 1
            self._send({"ok": False, "draining": True, "err": _MOCK["vision_text"],
                        "retry_after_s": float(_MOCK["retry_after"]),
                        "drain_wait_s": 10}, 503,
                       extra={"Retry-After": _MOCK["retry_after"]})
            return
        if mode == "err":
            self._send({"ok": False, "err": "模型未就绪：已等待 0.0s"}, 503,
                       extra={"Retry-After": _MOCK["retry_after"]})
            return
        self._send({"ok": True, "matches": [{"text": body.get("text") or "x", "x": 1, "y": 2,
                                            "score": 0.99}],
                    "box": [0, 0, 100, 100], "box_why": "ok", "ms": 5, "locate_ms": 4,
                    "dev": "cpu"})


_SRV = None
_PORT = 0


def start_mock():
    global _SRV, _PORT
    _SRV = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    _SRV.daemon_threads = True
    _PORT = _SRV.server_address[1]
    threading.Thread(target=_SRV.serve_forever, name="mock-worker", daemon=True).start()
    return _PORT


_CLAIM_BACKUP = {}


def _claim_seed(port, pid):
    """按实现的格式写一份 worker 归属记录（temp/spine_vw_owner_<port>.json）。

    2026-12-13 的 fix-worker-ownership 之后，`反射服务._vw_owns_worker()` 判「这是本服务拉起的
    worker」要读这份记录：没有记录一律 not_mine、up=0。假 worker 当然没有，于是 T19/T19b/T19d
    全红（债 core-test-corevision-out-of-sync）。这里补的是**测试造场景**的部分，不是改判据：
    port<=1（T19c 故意让端口上没人）要删掉记录，别让上一轮的记录借给下一例。
    """
    q = core._vw_claim_path(port)
    if q not in _CLAIM_BACKUP:
        try:
            _CLAIM_BACKUP[q] = io.open(q, encoding="utf-8").read()
        except OSError:
            _CLAIM_BACKUP[q] = None
    if int(port or 0) <= 1:
        try:
            os.remove(q)
        except OSError:
            pass
        return
    with io.open(q, "w", encoding="utf-8") as f:
        json.dump({"worker_pid": int(pid), "base": core.BASE, "port": int(port),
                   "core_pid": os.getpid(), "at": time.time(), "mode": "spawned"},
                  f, ensure_ascii=False)


def _claim_restore():
    for q, old_txt in _CLAIM_BACKUP.items():
        try:
            if old_txt is None:
                os.remove(q)
            else:
                io.open(q, "w", encoding="utf-8").write(old_txt)
        except OSError:
            pass
    _CLAIM_BACKUP.clear()


def reset_core(port):
    """把核心的 worker 端口指到假服务，并清掉 /metrics 的 1s 快照。"""
    core._VW["port"] = port
    core._VW["proc"] = None
    core._VW["last_spawn_at"] = 0.0
    core._VW["restarts"] = 0
    core._VMS.update({"at": 0.0, "j": None, "m": None})
    core._VISION_PREWARM["done"] = True     # 免得 /vision 先等 12s 的锁
    _claim_seed(port, _MOCK["pid"])        # 归属记录：判据要它才认这只 worker


def fresh(**kw):
    _MOCK.update({"ready": True, "metrics_ok": True, "vision_mode": "ok", "drain_left": 0,
                  "retry_after": "0.4", "hits": 0, "last_action": "none",
                  "over_budget_total": 0, "metrics_rss": 5000, "metrics_peak": 6000,
                  "metrics_last_action": "none",
                  "rss": 1000, "rss_bytes": 2000, "peak": 2000})
    _MOCK.update(kw)


CASES = []


def case(fn):
    CASES.append(fn)
    return fn


# ===== D1：/metrics 聚合行的取数来源 =====

@case
def T19_metrics_rss_takes_worker_judge_value():
    """worker /metrics 与 /health 故意给不同值 → 核心必须取 /metrics 的判据值。"""
    fresh()
    reset_core(_PORT)
    st = core._vision_metrics_state()
    assert st["rss_bytes"] == 5000, st          # /metrics 的 spine_vision_rss_bytes
    assert st["peak_bytes"] == 6000, st         # /metrics 的 spine_vision_peak_bytes
    assert st["ws_bytes"] == 1000, st           # 备查行 = /health.rss 工作集
    assert st["src"] == "metrics", st
    assert st["budget_bytes"] == 3758096384 and st["last_action"] == "none", st


@case
def T19b_metrics_fallback_health_judge_not_ws():
    """/metrics 挂了 → 退 /health.rss_bytes（还是判据值），绝不退工作集 rss。"""
    fresh(metrics_ok=False)
    reset_core(_PORT)
    st = core._vision_metrics_state()
    assert st["rss_bytes"] == 2000, st
    assert st["src"] == "health.rss_bytes", st


@case
def T19c_no_worker_all_zero():
    """没有 worker（端口上没人）→ up=0 且 rss/peak/budget/over 全 0。"""
    fresh()
    reset_core(1)          # 127.0.0.1:1 没人听
    st = core._vision_metrics_state()
    assert st["up"] == 0 and st["rss_bytes"] == 0 and st["peak_bytes"] == 0, st
    assert st["budget_bytes"] == 0 and st["over_budget_total"] == 0, st
    assert st["last_action"] == "none", st


@case
def T19d_last_action_from_metrics_labels():
    """last_action 取 /metrics 的 action 标签，不取 /health（两边故意不同）。"""
    fresh(last_action="downgrade")            # /health 报 downgrade
    _MOCK["metrics_last_action"] = "restart"  # /metrics 标签报 restart
    reset_core(_PORT)
    st = core._vision_metrics_state()
    assert st["last_action"] == "restart", st   # /metrics 标签值


# ===== D2：窗口内等待重试 =====

@case
def T20_drain_window_waits_then_succeeds():
    """draining 503 两次（Retry-After 0.4）→ 核心等完继续发，第 3 次拿到结果，ok=true。"""
    fresh(vision_mode="drain_then_ok", drain_left=2, retry_after="0.4")
    reset_core(_PORT)
    t = time.time()
    out = core._vision_job_worker({"text": "打开", "core_vision_wait_s": 10})
    el = time.time() - t
    assert out.get("ok") is True, out
    assert _MOCK["hits"] == 3, _MOCK["hits"]
    assert el >= 0.8, el                        # 真的等了两个 Retry-After（0.4×2）
    assert out.get("phase") is None and not out.get("warming"), out


@case
def T20b_timeout_returns_ok_false_with_waited_seconds():
    """一直 draining → 等满 core_vision_wait_s 才回 ok:false，err 带已等待秒数 + worker 原话。"""
    fresh(vision_mode="drain_always", retry_after="0.3", vision_text="正在增长回收（draining）")
    reset_core(_PORT)
    t = time.time()
    out = core._vision_job_worker({"text": "打开", "core_vision_wait_s": 1.2})
    el = time.time() - t
    assert out.get("ok") is False, out
    assert out.get("phase") == "timeout", out
    assert out["err"].startswith("已等待 "), out["err"]
    assert "正在增长回收" in out["err"], out["err"]
    assert 1.0 <= el <= 3.0, el                 # 没提前放弃，也没超太多


@case
def T20c_model_not_ready_503_also_waits():
    """模型未就绪的 503（无 Retry-After 头，body 有原话）同样等待重试，不立刻抛 ok:false。"""
    fresh(vision_mode="err", retry_after="0.3")
    _MOCK["vision_mode"] = "drain_then_ok"
    _MOCK["drain_left"] = 1
    reset_core(_PORT)
    out = core._vision_job_worker({"text": "打开", "core_vision_wait_s": 5})
    assert out.get("ok") is True and _MOCK["hits"] == 2, (out, _MOCK["hits"])


@case
def T20d_wait_does_not_block_core_health_path():
    """等在锁里跑的时候，/health 那条快路径（_core_snap）照样毫秒级返回。"""
    fresh(vision_mode="drain_always", retry_after="0.3")
    reset_core(_PORT)
    box = {}

    def _run():
        box["out"] = core._vision_job_worker({"text": "打开", "core_vision_wait_s": 2.0})

    th = threading.Thread(target=_run, daemon=True)
    th.start()
    time.sleep(0.35)                            # 此刻 /vision 已经在锁里睡
    t = time.time()
    snap = core._core_snap()
    dt = time.time() - t
    th.join(timeout=10)
    assert dt < 0.05, dt                        # /health 快路径不碰视觉锁
    assert snap["queue"] == 0 and snap["ts"] > 0, snap
    assert box.get("out", {}).get("phase") == "timeout", box.get("out")


@case
def T20e_wait_budget_from_body_overrides():
    """body.core_vision_wait_s 覆盖默认 30s：给 0.6s 就只等 ~0.6s。"""
    fresh(vision_mode="drain_always", retry_after="0.2")
    reset_core(_PORT)
    t = time.time()
    out = core._vision_job_worker({"text": "打开", "core_vision_wait_s": 0.6})
    el = time.time() - t
    assert out.get("phase") == "timeout", out
    assert el < 1.5, el


def main(argv):
    port = start_mock()
    print("假 worker: http://127.0.0.1:%d" % port)
    print("核心: 反射服务.py（VISION_MODE=%s）" % core.VISION_MODE)
    kw = None
    for i, a in enumerate(argv):
        if a == "-k" and i + 1 < len(argv):
            kw = argv[i + 1]
    ok = fail = 0
    t0 = time.time()
    for fn in CASES:
        if kw and kw not in fn.__name__:
            continue
        try:
            fn()
            ok += 1
            print("  PASS  " + fn.__name__)
        except Exception:
            fail += 1
            print("  FAIL  " + fn.__name__)
            print("        " + (traceback.format_exc().strip().replace("\n", "\n        ")))
    _claim_restore()
    print("\n%d 用例：%d 通过，%d 失败，耗时 %.2fs" % (ok + fail, ok, fail, time.time() - t0))
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    # 必须在 import 反射服务 之前把端口/形态定下来（模块级读 env）
    os.environ["SPINE_VISION_MODE"] = "worker"
    import 反射服务 as core  # noqa: E402

    sys.exit(main(sys.argv[1:]))
else:
    pass
