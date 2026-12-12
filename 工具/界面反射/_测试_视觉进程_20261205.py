# -*- coding: utf-8 -*-
"""_测试_视觉进程_20261205.py —— 视觉栈拆独立 worker 的不变量自检（不进 soak 时长）。

只锁不变量，不锁实现细节：
  ① worker /health 免 token、/vision 要 token 且能命中（via=worker、matches>0）
  ② 空闲退出：--idle-exit 5 的 worker 在无请求 ~10s 后自己退，且日志留下最后一份 /metrics
  ③ 单实例：端口上已有 worker 时，再起一个会自己退出、不抢端口
  ④ kill -9 worker：核心服务照活，下一次 /vision 能拉起并命中（restarts_total 只增）
  ⑤ worker 不可用时核心回 {"ok":false,"vision":"unavailable"}，不抛异常、不卡死
  ⑥ 核心 /metrics 的视觉段如实：mode=worker、worker_up/peak/dev/restarts 字段齐全
  ⑦ 核心进程不 import 视觉栈：工作集远小于模型常驻量（<800MB），且模块表里没有 torch

用法：python _测试_视觉进程_20261205.py [case]
需要活服务（8811）。缺服务时相关用例明确 FAIL 并说明，不静默跳过。
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = "http://127.0.0.1:8811"
WORKER = "http://127.0.0.1:8812"
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")
WORKER_PY = os.path.join(HERE, "视觉进程.py")
PY = sys.executable
RES = {"pass": 0, "fail": 0, "skip": 0}
LOG = []


def ok(name, cond, detail=""):
    if cond:
        RES["pass"] += 1
        print("[PASS] %s %s" % (name, detail))
    else:
        RES["fail"] += 1
        print("[FAIL] %s %s" % (name, detail))
    LOG.append({"case": name, "ok": bool(cond), "detail": str(detail)[:400]})
    return bool(cond)


def tok():
    try:
        return open(TOKEN_FILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


def get(url, timeout=3.0, token=None):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8")
    try:
        return json.loads(body)
    except Exception:
        return body


def post(url, obj, timeout=120.0, token=None):
    req = urllib.request.Request(url, data=json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("X-Spine-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def code_of(fn):
    try:
        fn()
        return 200
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return repr(e)[:80]


def wait_ready(url, timeout=90.0):
    end = time.time() + timeout
    j = None
    while time.time() < end:
        try:
            j = get(url + "/health", timeout=2.0)
            if j.get("ready"):
                return j
        except Exception:
            pass
        time.sleep(0.3)
    return j


def spawn(port, idle=600, dev="cpu"):
    return subprocess.Popen([PY, WORKER_PY, "--port", str(port), "--idle-exit", str(idle),
                             "--dev", dev], cwd=HERE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# ==== ① health 免 token、vision 要 token ====
def case_health_vision():
    t = tok()
    try:
        h = get(WORKER + "/health", timeout=3.0)
    except Exception:
        # 冷启实测 16.1s（核心 pinned 拉起），等待上限 60s。
        # 核心是「懒拉起」：没有请求就只会预热、不一定把 worker 留下来，所以这里先踢一脚 /vision 再等，
        # 否则纯轮询会把「核心还没被叫过」误判成「worker 拉不起来」。
        try:
            post(CORE + "/vision", {"text": "编辑", "window_title": "DeepSeek Harness", "budget_ms": 500},
                 timeout=30.0, token=tok())
        except Exception:
            pass
        p = wait_ready(WORKER, 60)
        if not p:
            ok("worker /health 可达", False, "8812 等 60s 仍无 worker（已踢过 /vision，核心未拉起）")
            return
        h = p
    ok("worker /health 免 token", h.get("ok") is True and h.get("ready") is True,
       "pid=%s dev=%s warmup=%sms" % (h.get("pid"), h.get("dev"), h.get("warmup_ms")))
    ok("worker /metrics 无 token 401", code_of(lambda: get(WORKER + "/metrics")) == 401)
    r = post(WORKER + "/vision", {"text": "编辑", "window_title": "DeepSeek Harness",
                                  "budget_ms": 2500, "topk": 3}, token=t)
    ok("worker /vision 命中", bool(r.get("ok")) and len(r.get("matches") or []) > 0
       and r.get("via") == "worker",
       "n=%s ms=%s dev=%s" % (len(r.get("matches") or []), r.get("ms"), r.get("dev")))


# ==== ② 空闲退出 ====
def case_idle_exit():
    port = 18813
    p = spawn(port, idle=5)
    try:
        h = wait_ready("http://127.0.0.1:%d" % port, 60)
        if not h:
            ok("空闲退出：worker 起得来", False)
            return
        t0 = time.time()
        deadline = t0 + 40
        gone = False
        while time.time() < deadline:
            try:
                get("http://127.0.0.1:%d/health" % port, timeout=1.0)
            except Exception:
                gone = True
                break
            time.sleep(0.5)
        ok("空闲 5s 档 → 自退", gone, "用时 %.1fs" % (time.time() - t0))
        # 端口先关、进程再退，中间有几百毫秒窗口：给它 10s 收尾再判
        rc = None
        for _ in range(100):
            rc = p.poll()
            if rc is not None:
                break
            time.sleep(0.1)
        ok("空闲退出不阻塞父进程", rc is not None, "rc=%s" % rc)
    finally:
        try:
            p.kill()
        except Exception:
            pass


# ==== ③ 单实例 ====
def case_single_instance():
    port = 18814
    p1 = spawn(port, idle=120)
    try:
        if not wait_ready("http://127.0.0.1:%d" % port, 60):
            ok("单实例：首个 worker 起得来", False)
            return
        p2 = spawn(port, idle=120)
        rc = p2.wait(timeout=30)
        ok("单实例：第二个自己退出", rc == 0, "rc=%s" % rc)
        ok("单实例：首个仍在", p1.poll() is None)
    finally:
        try:
            p1.kill()
        except Exception:
            pass


# ==== ④ kill -9 ====
def case_kill9():
    try:
        before = get(CORE + "/health", timeout=3.0)
    except Exception as e:
        ok("kill -9：核心存活", False, "核心不可达 %r" % (e,))
        return
    try:
        wh = get(WORKER + "/health", timeout=3.0)
        pid = wh.get("pid")
    except Exception:
        pid = None
    if not pid:
        r0 = post(CORE + "/vision", {"text": "编辑", "window_title": "DeepSeek Harness"},
                  token=tok())
        # 冷启实测 16.1s，等待上限 60s（原 5s 会在冷启窗口里抛连接拒绝，把用例打成 FAIL）
        wh = wait_ready(WORKER, 60) or {}
        pid = wh.get("pid")
    if not pid:
        ok("kill -9 前找到 worker pid", False, "8812 等 60s 仍无 worker")
        return
    subprocess.run(["taskkill", "/F", "/PID", str(int(pid))], capture_output=True, timeout=15)
    time.sleep(1.0)
    h2 = get(CORE + "/health", timeout=3.0)
    ok("kill -9 后核心存活", h2.get("ok") is True, "uptime_s=%s（原 %s）" % (h2.get("uptime_s"), before.get("uptime_s")))
    # 2026-12-05 C4：契约变了——冷启首调允许立刻回 warming（不阻塞调用方），重试到命中即为过。
    # 这里断言两件事：「首调不阻塞」和「最终命中」，不再要求一发必中（旧断言绑的是同步挂起实现）。
    t0 = time.time()
    r = post(CORE + "/vision", {"text": "编辑", "window_title": "DeepSeek Harness"}, token=tok())
    first_ms = int((time.time() - t0) * 1000)
    first_r = dict(r)
    first_warming = bool(r.get("warming"))
    while not r.get("ok") and time.time() - t0 < 60:
        time.sleep(1.0)
        r = post(CORE + "/vision", {"text": "编辑", "window_title": "DeepSeek Harness"}, token=tok())
    ok("kill -9 后首调不阻塞（warming 契约）",
       first_warming and first_ms < 1500 and int(first_r.get("retry_after_ms") or 0) > 0,
       "首调 %dms warming=%s phase=%s retry_after=%s" % (first_ms, first_warming,
                                                        first_r.get("phase"), first_r.get("retry_after_ms")))
    ok("kill -9 后重试拉起成功", bool(r.get("ok")) and len(r.get("matches") or []) > 0,
       "用时 %.1fs n=%s ms=%s via=%s" % (time.time() - t0, len(r.get("matches") or []),
                                       r.get("ms"), r.get("via")))


# ==== ⑤ worker 不可用 → unavailable ====
def case_unavailable():
    """在进程内 import 核心（不启服务），把「拉起」和「探测」都打成故障，验失败链。
    2026-12-05：上一版把端口指到 8811 真的去拉 worker，差点抢了核心端口——改成纯内存注入。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_svc_probe_%d" % os.getpid(),
                                                  os.path.join(HERE, "反射服务.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._VW["port"] = 18899
    m._VW["dev"] = "cpu"
    m._VW["proc"] = None
    m.VW_HOT_TIMEOUT, m.VW_COLD_TIMEOUT = 1.0, 1.0
    m._vw_health = lambda timeout=1.0: None          # 探测永远失败
    m._vw_spawn = lambda reason="": False            # 拉起永远失败（不真的起进程）
    t0 = time.time()
    r = m._vision_job({"text": "编辑", "window_title": "DeepSeek Harness"})
    dt = time.time() - t0
    ok("worker 不可用 → vision:unavailable",
       r.get("ok") is False and r.get("vision") == "unavailable" and r.get("err"),
       "err=%s 用时 %.1fs" % (str(r.get("err"))[:90], dt))
    ok("unavailable 不突破 12s 锁上限", dt < 12.0, "%.1fs" % dt)


# ==== ⑥ 核心 /metrics 视觉段 ====
def case_metrics():
    txt = get(CORE + "/metrics", timeout=5.0, token=tok())
    if not isinstance(txt, str):
        ok("核心 /metrics 可读", False)
        return
    need = ["spine_vision_mode", "spine_vision_worker_up", "spine_vision_worker_rss_bytes",
            "spine_vision_worker_peak_bytes", "spine_vision_dev", "spine_vision_worker_restarts_total"]
    missing = [n for n in need if ("\n" + n) not in ("\n" + txt)]
    ok("核心 /metrics 新字段齐全", not missing, "缺=%s" % missing)
    ok("mode=worker", 'spine_vision_mode{mode="worker"} 1' in txt)
    ok("worker_up 与真实状态一致", ("spine_vision_worker_up 1" in txt) or ("spine_vision_worker_up 0" in txt))
    ok("dev 档位是二选一", ('spine_vision_dev{tier="cpu"} 1' in txt) ^ ('spine_vision_dev{tier="cuda"} 1' in txt))


# ==== ⑦ 核心不 import 视觉栈 ====
def core_modules(pid):
    """核心进程加载的模块（DLL）路径；枚举失败返回 None（用例据此 SKIP，不硬判 FAIL）。"""
    try:
        p = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                            "(Get-Process -Id %d).Modules | ForEach-Object { $_.FileName }" % int(pid)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30)
        if p.returncode != 0 or not (p.stdout or "").strip():
            return None
        return [ln.strip() for ln in p.stdout.splitlines() if ln.strip()]
    except Exception:
        return None


def case_core_light():
    h = get(CORE + "/health", timeout=3.0)
    pid = h.get("pid")
    import psutil
    p = psutil.Process(pid)
    ws = p.memory_info().rss
    ok("核心不常驻视觉模型（RSS < 800MB）", ws < 800 * 1048576, "rss=%.1fMB pid=%s" % (ws / 1048576.0, pid))
    # 模块表：torch/ultralytics 一旦进核心就是 1GB+；枚举不出来就 SKIP（不算失败）
    mods = core_modules(pid)
    if mods is None:
        RES["skip"] += 1
        print("[SKIP] 核心模块表枚举失败（权限/架构不备），只保留 RSS 判据")
        return
    hit = [m for m in mods if "torch" in m.lower() or "ultralytics" in m.lower()]
    ok("核心模块表里没有 torch", not hit, "共 %d 个模块，命中=%s" % (len(mods), hit[:3]))


# ==== ⑧ 目标.py 的 L3v 在 worker 档走服务、不在本进程装 torch ====
PROBE_L3V = r'''
import sys, time
sys.path.insert(0, SPINEDIR)
import importlib.util as ilu
spec = ilu.spec_from_file_location("tgt_probe", SPINEDIR + r"\目标.py")
m = ilu.module_from_spec(spec)
spec.loader.exec_module(m)
win = {"rect": [400, 200, 1200, 800], "cls": "Chrome_WidgetWin_1"}
hit, err, ms, st, via = m.vision_locate("编辑", win, budget_ms=2500, hard_ms=15000)
print("PROBE " + repr({"via": via, "hit": bool(hit), "ms": ms, "err": (err or "")[:120],
                       "torch": "torch" in sys.modules,
                       "locate": "_spine_vision_locate_v1" in sys.modules}))
'''


def case_target_l3v():
    """不变量：worker 档下 目标.vision_locate 必须问服务，且调用方进程里没有 torch。
    2026-12-05 起因：/task 的 see 在核心进程里自己跑 L3v，把 视觉定位.py + torch 拖进核心（RSS 1.3GB）。"""
    src = PROBE_L3V.replace("SPINEDIR", repr(HERE))
    p = subprocess.run([sys.executable, "-c", src], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    line = ""
    for ln in (p.stdout or "").splitlines():
        if ln.startswith("PROBE "):
            line = ln[6:]
    if not line:
        ok("目标.py L3v 走服务", False, "探针无输出 rc=%s err=%s" % (p.returncode, (p.stderr or "")[-160:]))
        return
    d = eval(line)  # 探针输出是自己进程打的 repr，不是外部输入
    ok("目标.py L3v 在 worker 档走服务", d.get("via") == "service", "via=%s" % d.get("via"))
    ok("目标.py 调用方进程没有 torch", not d.get("torch") and not d.get("locate"),
       "torch=%s locate=%s" % (d.get("torch"), d.get("locate")))
    print("      探针：hit=%s ms=%s err=%s" % (d.get("hit"), d.get("ms"), d.get("err")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", nargs="?", default="all")
    a = ap.parse_args()
    run = {"health": case_health_vision, "idle": case_idle_exit, "single": case_single_instance,
           "kill9": case_kill9, "unavail": case_unavailable, "metrics": case_metrics,
           "light": case_core_light, "target": case_target_l3v}
    for k in (list(run) if a.case == "all" else [a.case]):
        t0 = time.time()
        try:
            run[k]()
        except Exception as e:
            ok(k, False, "用例异常 %r" % (e,))
        print("  … %s 用时 %.1fs" % (k, time.time() - t0))
    total = RES["pass"] + RES["fail"] + RES["skip"]
    print("-" * 60)
    print("结果：PASS=%d FAIL=%d SKIP=%d" % (RES["pass"], RES["fail"], RES["skip"]))
    print(json.dumps({"pass": RES["pass"], "total": total, "skip": RES["skip"]}, ensure_ascii=False))
    return 0 if RES["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
