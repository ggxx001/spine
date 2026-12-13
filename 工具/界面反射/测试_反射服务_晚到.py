# -*- coding: utf-8 -*-
"""测试_反射服务_晚到.py —— 2026-12-12 fix-batch3b 的两条针对性用例（S1 串行等待有界 / S2 采样未知不折叠）。

为什么单独一个文件：这两条都只碰 反射服务.py 内部行为，不需要起服务、不碰界面、不碰别的批次
正在改的文件（指标.py / 回归.py / 契约测试.py 等一律只读）。

用法：python 测试_反射服务_晚到.py     # 全 PASS 退出 0，否则退出 1

S1（service-events-late-thread-unbounded-wait）
  桩：把 _WORKER["t"] 换成一个「活着但永不 set 事件」的线程 —— 等价于 worker 卡死/假活。
  断言：serial() 在 maxtime 到点后返回（抛 SerialTimeout，不无限等）、_QLIVE 里该条消失、
        日志有一条 LATE-TIMEOUT 且带 job 名/已等秒数/入册时刻三个读数；
        再把正常 worker 放回来，跑一条正常 job 证明不误杀。
  age：_QLIVE 在册条目带 age（秒），/healthz.serial.oldest_age_s 与 _serial_inflight() 都带得出来。

S2（observability-unknown-folded-to-zero）
  构造 -1 / None 输入：/capabilities.runtime.rss_mb 必须是 -1 且 rss_ok=0（旧代码折成 -0.0）；
        /metrics 文本里 core 与 vision 两段该字段也是 -1、且 *_ok=0；
        正常采样时不误伤（MB 换算照旧、ok=1）。
"""
import importlib.util
import io
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []
PASSED = []       # 汇总用：真实通过的条数（ok() 里逐条累计，不写常数）


def ok(name, cond, detail=""):
    if cond:
        PASSED.append(name)
        print("PASS  " + name)
    else:
        print("FAIL  " + name + ("  <- " + str(detail) if detail else ""))
        FAILS.append(name)


def load(name, path, modname):
    spec = importlib.util.spec_from_file_location(modname, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[modname] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- S1
def test_s1_late_timeout(m):
    stop = threading.Event()
    stub = threading.Thread(target=stop.wait, kwargs={"timeout": 20},
                            name="fixture-dead-worker", daemon=True)
    stub.start()
    old_worker = m._WORKER.get("t")
    m._WORKER["t"] = stub                      # 假活 worker：永远不会 set job 事件
    logs = []
    old_log = m.log
    m.log = lambda s: logs.append(str(s))
    try:
        # 队列清干净，免得上一次用例留下的东西干扰计数
        try:
            while True:
                m._Q.get_nowait()
                m._Q.task_done()
        except Exception:
            pass
        t0 = time.time()
        raised = None
        try:
            m.serial(lambda: {"never": True}, "fixture-never", maxtime=0.4)
        except m.SerialTimeout as e:
            raised = e
        dt = time.time() - t0
        ok("S1 超时后调用返回（不是无限等）", raised is not None and 0.3 <= dt < 5.0,
           "dt=%.2fs raised=%r" % (dt, raised))
        ok("S1 超时结果明确是 no_response", isinstance(raised, m.SerialTimeout)
           and raised.receipt().get("reason") == "no_response",
           raised.receipt() if isinstance(raised, m.SerialTimeout) else None)
        left = [v for v in m._QLIVE.values() if v.get("tag") == "fixture-never"]
        ok("S1 超时后 _QLIVE 里该条已出册", not left, left)
        late = [l for l in logs if l.startswith("LATE-TIMEOUT")]
        ok("S1 日志有 LATE-TIMEOUT", len(late) == 1, logs[-5:])
        line = late[0] if late else ""
        ok("S1 LATE-TIMEOUT 三个读数齐全（job 名/已等秒数/入册时刻）",
           "fixture-never" in line and "0.4" in line
           and re.search(r"入册 \d\d:\d\d:\d\d", line) is not None, line)
    finally:
        m.log = old_log
        m._WORKER["t"] = old_worker
        stop.set()

    # 把真 worker 放回来：它在队列里捡到那条 abandon 的 job，跳过执行（不误杀后续）
    m._spawn_worker()
    r, _ep = m.serial(lambda: {"v": 42}, "fixture-ok", maxtime=10)
    ok("S1 正常 job 不被误杀（返回值照旧）", r == {"v": 42}, r)
    ok("S1 正常 job 跑完即出册", not m._QLIVE, dict(m._QLIVE))


def test_s1_age_observable(m):
    seq = 987654
    now = time.time()
    m._QLIVE[seq] = {"seq": seq, "tag": "fixture-age", "tid": None, "state": "queued",
                     "t_in": now - 2.5, "started_at": None, "age": 0.0}
    try:
        rows = m._serial_inflight()
        row = [r for r in rows if r.get("seq") == seq]
        ok("S1 _QLIVE 条目带 age（秒）", bool(row) and row[0].get("age", 0) >= 2.4,
           row[0].get("age") if row else None)
        hz = m._healthz_snap()
        ok("S1 /healthz.serial 带出在册条数与最老 age",
           hz.get("serial", {}).get("live", 0) >= 1
           and (hz.get("serial", {}).get("oldest_age_s") or 0) >= 2.4, hz.get("serial"))
    finally:
        m._QLIVE.pop(seq, None)
    ok("S1 移除后 /healthz.serial 归零", m._healthz_snap().get("serial", {}).get("live") == 0)


# ---------------------------------------------------------------- S2
class _FakeMetrics(object):
    def __init__(self, v):
        self.v = dict(v)

    def proc_sample(self, ttl=None):
        return dict(self.v)


def test_s2_capabilities(m):
    old = m._METRICS
    try:
        m._METRICS = _FakeMetrics({"rss_bytes": -1, "private_bytes": -1, "handles": -1,
                                   "threads": 3, "ok": 0})
        doc = m._capabilities_doc()
        rt = doc.get("runtime") or {}
        ok("S2 /capabilities 采样失败 → rss_mb=-1（旧代码 -0.0）",
           rt.get("rss_mb") == -1 and not isinstance(rt.get("rss_mb"), float), rt.get("rss_mb"))
        ok("S2 /capabilities 同时给 rss_ok=0", rt.get("rss_ok") == 0, rt.get("rss_ok"))

        m._METRICS = _FakeMetrics({"rss_bytes": 367001600, "private_bytes": 1,
                                   "handles": 1, "threads": 3, "ok": 1})
        rt = (m._capabilities_doc().get("runtime") or {})
        ok("S2 正常采样不被误伤（350.0MB / rss_ok=1）",
           rt.get("rss_mb") == 350.0 and rt.get("rss_ok") == 1, rt)

        m._METRICS = None
        rt = (m._capabilities_doc().get("runtime") or {})
        ok("S2 指标模块没加载 → 同样报 -1/ok=0（不是 null/0）",
           rt.get("rss_mb") == -1 and rt.get("rss_ok") == 0, rt)
    finally:
        m._METRICS = old


def test_s2_vision_state(m):
    old = (m.VISION_MODE, m._vw_health, m._vw_metrics_fields, m._vw_owns_worker,
           dict(m._VMS))
    try:
        m.VISION_MODE = "worker"
        m._vw_owns_worker = lambda j: (True, "fixture")
        m._vw_health = lambda timeout=0.8: {"ok": True, "pid": 1234, "rss": None}
        m._vw_metrics_fields = lambda timeout=0.6: {"rss_bytes": -1, "peak_bytes": None,
                                                    "last_action": "none"}
        m._VMS["at"] = 0.0
        st = m._vision_metrics_state()
        ok("S2 视觉段 rss 未知 → -1 且 rss_ok=0",
           st.get("rss_bytes") == -1 and st.get("rss_ok") == 0, st)
        ok("S2 视觉段 peak=None 未知 → -1 且 peak_ok=0（旧代码折成 0）",
           st.get("peak_bytes") == -1 and st.get("peak_ok") == 0, st)
        ok("S2 视觉段 ws=None 未知 → -1 且 ws_ok=0（旧代码折成 0）",
           st.get("ws_bytes") == -1 and st.get("ws_ok") == 0, st)

        m._vw_health = lambda timeout=0.8: {"ok": True, "pid": 1234, "rss": 4096}
        m._vw_metrics_fields = lambda timeout=0.6: {"rss_bytes": 6000, "peak_bytes": 8000,
                                                    "last_action": "none"}
        m._VMS["at"] = 0.0
        st = m._vision_metrics_state()
        ok("S2 视觉段正常值不被误伤（6000/8000/4096, ok=1）",
           st.get("rss_bytes") == 6000 and st.get("peak_bytes") == 8000
           and st.get("ws_bytes") == 4096 and st.get("rss_ok") == 1
           and st.get("peak_ok") == 1 and st.get("ws_ok") == 1, st)
    finally:
        (m.VISION_MODE, m._vw_health, m._vw_metrics_fields, m._vw_owns_worker,
         _old_vms) = old
        m._VMS.clear()
        m._VMS.update(_old_vms)


def test_s2_metrics_text(m):
    """`/metrics` 文本：-1 必须原样出现、且 ok 位为 0 —— 这两段由 指标.py 渲染，
    反射服务只负责把值原样递进去（本用例就是在钉「递进去之前没被折叠」）。"""
    met = m._METRICS
    if met is None:
        ok("S2 /metrics 文本用例（指标模块未加载，跳过）", True)
        return
    vs = {"mode": "worker", "up": 1, "rss_bytes": -1, "rss_ok": 0,
          "peak_bytes": -1, "peak_ok": 0, "ws_bytes": -1, "ws_ok": 0,
          "dev": "cuda", "src": "metrics", "restarts": 0,
          "budget_bytes": 0, "over_budget_total": 0, "last_action": "none"}
    txt = met.render({}, version="t", pid=1, vision=vs, spine={}, lease={})
    ok("S2 /metrics spine_vision_worker_rss_bytes 为 -1（不是 -0.0/0）",
       "spine_vision_worker_rss_bytes -1" in txt,
       [l for l in txt.splitlines() if "worker_rss_bytes " in l])
    ok("S2 /metrics spine_vision_worker_peak_bytes 为 -1",
       "spine_vision_worker_peak_bytes -1" in txt,
       [l for l in txt.splitlines() if l.startswith("spine_vision_worker_peak_bytes ")])
    vs2 = dict(vs, rss_bytes=123456, peak_bytes=654321)
    txt2 = met.render({}, version="t", pid=1, vision=vs2, spine={}, lease={})
    ok("S2 /metrics 正常值照旧（不误伤）",
       "spine_vision_worker_rss_bytes 123456" in txt2
       and "spine_vision_worker_peak_bytes 654321" in txt2)

    old_sample = met.proc_sample
    try:
        met.proc_sample = lambda ttl=None: {"rss_bytes": -1, "private_bytes": -1,
                                            "handles": -1, "threads": 2, "ok": 0}
        txt3 = met.render({}, version="t", pid=1, vision=vs, spine={}, lease={})
        ok("S2 /metrics spine_core_rss_bytes 为 -1 且 spine_core_psutil_ok=0",
           "spine_core_rss_bytes -1" in txt3 and "spine_core_psutil_ok 0" in txt3,
           [l for l in txt3.splitlines() if l.startswith("spine_core_rss_bytes ")
            or l.startswith("spine_core_psutil_ok ")])
        met.proc_sample = lambda ttl=None: {"rss_bytes": 367001600, "private_bytes": 1,
                                            "handles": 1, "threads": 2, "ok": 1}
        txt4 = met.render({}, version="t", pid=1, vision=vs2, spine={}, lease={})
        ok("S2 /metrics 正常采样照旧（367001600 / psutil_ok=1）",
           "spine_core_rss_bytes 367001600" in txt4 and "spine_core_psutil_ok 1" in txt4)
    finally:
        met.proc_sample = old_sample


def test_s2_helpers(m):
    ok("S2 _sample_mb(-1) → (-1,0)", m._sample_mb(-1) == (-1, 0), m._sample_mb(-1))
    ok("S2 _sample_mb(None) → (-1,0)", m._sample_mb(None) == (-1, 0), m._sample_mb(None))
    ok("S2 _sample_mb(0) → (0.0,1)（0 是真的 0，不是未知）",
       m._sample_mb(0) == (0.0, 1), m._sample_mb(0))
    ok("S2 _sample_mb(1048576) → (1.0,1)", m._sample_mb(1048576) == (1.0, 1), m._sample_mb(1048576))
    ok("S2 _sample_int('坏值') → (-1,0)", m._sample_int("坏值") == (-1, 0), m._sample_int("坏值"))
    ok("S2 _sample_int(0) → (0,1)", m._sample_int(0) == (0, 1), m._sample_int(0))


def test_s2_healthz(m):
    old = m._proc_rss_mb
    try:
        m._proc_rss_mb = lambda: None
        hz = m._healthz_snap()
        ok("S2 /healthz 取不到 rss → rss_mb=null 且 rss_ok=0（不折成 0）",
           hz.get("rss_mb") is None and hz.get("rss_ok") == 0,
           (hz.get("rss_mb"), hz.get("rss_ok")))
        m._proc_rss_mb = lambda: 12.3
        hz = m._healthz_snap()
        ok("S2 /healthz 正常时 rss_mb 原值且 rss_ok=1（不误伤）",
           hz.get("rss_mb") == 12.3 and hz.get("rss_ok") == 1,
           (hz.get("rss_mb"), hz.get("rss_ok")))
    finally:
        m._proc_rss_mb = old


def main():
    m = load("refl_svc_late", os.path.join(HERE, "反射服务.py"), "refl_svc_late")
    test_s2_helpers(m)
    test_s1_late_timeout(m)
    test_s1_age_observable(m)
    test_s2_capabilities(m)
    test_s2_healthz(m)
    test_s2_vision_state(m)
    test_s2_metrics_text(m)
    print("---")
    if FAILS:
        print("FAILED %d: %s" % (len(FAILS), ", ".join(FAILS)))
        print("%d/%d PASS（失败 %d 条）" % (len(PASSED), len(PASSED) + len(FAILS), len(FAILS)))
        return 1
    print("ALL PASS")
    print("%d/%d PASS" % (len(PASSED), len(PASSED) + len(FAILS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
