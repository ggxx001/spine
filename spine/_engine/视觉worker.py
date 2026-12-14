# 生成物，勿手改；源=工具/界面反射/视觉worker.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""视觉 worker 的进程管理（2026-12-14 从 反射服务.py 抽出，债 act-vision-worker-lifecycle-in-service）。

管 视觉进程.py 的生命周期：spawn / 健康检查 / 端口分配 / claim 文件 / 杀掉重启 / 退避。
这一层**不碰 HTTP、不碰任务、不碰策略**——想理解 /vision 的行为不必先读 4700 行服务。

三个依赖由服务注入（`configure()`），不自带实现：
- `log`：服务日志（与 反射日志.txt 同一行格式）
- `task_pid_alive`：落盘 pid 判活——**必须**注入，因为测试按 `反射服务._task_pid_alive` 这个名字
  monkeypatch，自带实现会绕过 patch（见那个函数 docstring）
- `thread_cap`：服务侧的 `_THREAD_CAP`（inproc 档不压线程）

没注入时用下面的保守默认（stderr 打印 + 一律当成活着），只够单测用。
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

_PROD_BASE = os.environ.get("SPINE_HOME") or os.path.join(os.path.expanduser("~"), ".spine")
BASE = os.path.abspath(os.environ.get("SPINE_BASE") or _PROD_BASE)
IS_PROD_BASE = (BASE.lower() == os.path.abspath(_PROD_BASE).lower())
HERE = os.path.dirname(os.path.abspath(__file__))
SPINE_DIR = os.environ.get("SPINE_DIR") or BASE
TOKEN_FILE = os.path.join(SPINE_DIR, "token.txt")


def _default_log(msg):
    sys.stderr.write("%s\n" % (msg,))


def _default_pid_alive(pid):
    try:
        return int(pid or 0) > 0
    except Exception:
        return False


log = _default_log
_task_pid_alive = _default_pid_alive
_THREAD_CAP = {}


def configure(log=None, task_pid_alive=None, thread_cap=None):
    """服务启动时调用一次。只覆盖传了的那几个，没传的保持原值（默认或上次注入的）。"""
    global _THREAD_CAP
    if log is not None:
        globals()["log"] = log
    if task_pid_alive is not None:
        globals()["_task_pid_alive"] = task_pid_alive
    if thread_cap is not None:
        _THREAD_CAP = thread_cap
    if thread_cap is not None:
        _THREAD_CAP = thread_cap


# ==== 视觉 worker 客户端（2026-12-05 节点 069c0b31）====
# worker 归 视觉进程.py 管；核心不 import 模型、不碰 torch。拉起用 DETACHED_PROCESS +
# CREATE_NEW_PROCESS_GROUP：worker 不挂在核心的进程树里，核心重启/被杀都不带走它，
# 重启后先问 /health，已在跑就直接复用（不重复加载模型、不重复占显存）。
_VW = {
    # 2026-12-07 fix-5（D）：视觉 worker 端口也随 BASE 走。生产 BASE → 8812（行为不变）；
    # 非生产 BASE（SPINE_BASE 指向副本/沙箱）→ 0 = 不起 worker，绝不抢生产的 8812。
    # 副本真要自己跑视觉，显式给 SPINE_VISION_PORT=<自己的端口>。
    "port": int(os.environ.get("SPINE_VISION_PORT") or (8812 if IS_PROD_BASE else 0)),
    # 默认 cpu：两档实测 CPU 档 p95 1545ms / 峰值 2157MB，GPU 档 6057ms / 2968MB
    # （OCR 本就在 CPU 跑，GPU 档只用上 YOLO，却多占 800MB 显存还慢 3.9 倍）。要 GPU 设 SPINE_VISION_DEV=cuda。
    "dev": (os.environ.get("SPINE_VISION_DEV") or "cpu").strip().lower(),
    "script": os.path.join(HERE, "视觉进程.py"),
    "spawn_lock": threading.Lock(),          # 只让一个线程去拉起，避免并发拉起两个 worker
    "proc": None, "pid": None, "ready": False, "seen_dev": None,
    "restarts": 0,                            # /metrics 的 spine_vision_worker_restarts_total（只增）
    "last_err": "", "last_spawn_at": 0.0,
}
if _VW["dev"] not in ("cuda", "cpu"):
    _VW["dev"] = "cpu"
VW_COLD_TIMEOUT = float(os.environ.get("SPINE_VISION_COLD_TIMEOUT") or 90.0)   # 冷启：模型加载 + CUDA
VW_HOT_TIMEOUT = float(os.environ.get("SPINE_VISION_HOT_TIMEOUT") or 10.0)     # 热启：进程在、还在加载

# ==== 2026-12-08（review-3 m1）：worker 端口与「谁的 worker」====
# 判 7 假绿的根因：端口只认 IS_PROD_BASE，不认 --port。影子实例（--port 8831、SPINE_BASE 指到
# 副本）只要 BASE 是生产，就把自己算成 8812 —— 它 _vw_ensure 问到的、/metrics 数到的都是**生产
# 那只 worker**，于是影子实例 worker_up=1，其实本进程从没拉起过任何 worker。
# 两条口径一起改：
#   ① 端口：显式 SPINE_VISION_PORT 最高；否则只有「生产 BASE 且本服务就是 8811」才算 8812；
#      其余（副本/影子实例）= 0，不起 worker、不碰 8812。
#   ② 归属：拉起时写一份归属记录（worker pid + BASE + port + 拉它的 core pid，落在 temp），
#      之后「答话的 worker 是不是我的」只认这份记录 —— pid 对得上、BASE/port 一致、且记录的
#      core 是本进程（或那只 core 已死 = 上一轮留下的，可接管）。数端口上有人，不算 up。
_VW_CLAIM = {"worker_pid": 0, "base": "", "port": 0, "core_pid": 0, "at": 0.0, "mode": ""}


def _vw_claim_path(port=None):
    import tempfile
    _p = int(port if port is not None else (_VW.get("port") or 0))
    return os.path.join(tempfile.gettempdir(), "spine_vw_owner_%d.json" % _p)


def _vw_claim_write(worker_pid=0, core_pid=None):
    """拉起成功后落归属记录（本进程 = core）。写失败不影响拉起，只记日志。

    core_pid 只在「接管一只别人拉起、那人已死的 worker」时保留原值：
    接管要把真话留下（from=adopted:<原 core>），不能改写成自己拉起的（review-3 m1）。
    """
    _VW_CLAIM.update({"worker_pid": int(worker_pid or 0), "base": BASE,
                      "port": int(_VW.get("port") or 0),
                      "core_pid": int(core_pid) if core_pid else os.getpid(),
                      "at": time.time(), "mode": str(_VW.get("spawn_mode") or "")})
    try:
        with open(_vw_claim_path(), "w", encoding="utf-8") as f:
            json.dump(dict(_VW_CLAIM, base=BASE), f, ensure_ascii=False)
    except Exception as e:
        log("视觉 worker 归属记录写失败（判定会退化成「不认」）：%r" % (e,))


def _vw_claim_read():
    try:
        with open(_vw_claim_path(), "r", encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, dict) and int(j.get("worker_pid") or 0):
            return j
    except Exception:
        pass
    return None


def _vw_claim_reconcile(wait_s=10.0):
    """把 claim 里的 worker_pid 对齐到「真正答话的 worker」。

    2026-12-08（review-3 m1 补）：`spawn_pinned` / 起程序 这类拉起方式拿到的是**启动器**的 pid，
    worker 自己会再起一只（实测 claim=60268，8812 上答话/监听的是 56932），
    于是 `_vw_owns_worker` 判「答话 pid ≠ 归属记录」→ owned=0，视觉整块报 down。
    起后轮询 worker /health 取它自报的 pid，对不上就改 claim（判 7 的 pid 归属只能靠这个 pid）。
    """
    if not _VW.get("port"):
        return 0
    end = time.time() + float(wait_s)
    while time.time() < end:
        try:
            j = json.loads(_vw_get_text("/health", timeout=1.5, token=_vw_token()) or "{}")
        except Exception:
            j = {}
        try:
            wp = int((j or {}).get("pid") or 0)
        except Exception:
            wp = 0
        if wp > 0:
            cl = _vw_claim_read() or {}
            if int(cl.get("worker_pid") or 0) != wp:
                _keep = int(cl.get("core_pid") or 0)
                log("视觉 worker claim 对账：启动器 pid=%s → worker 自报 pid=%d（原 core=%s）"
                    % (cl.get("worker_pid"), wp, _keep))
                _vw_claim_write(wp, core_pid=(_keep if _keep and _keep != os.getpid() else None))
            _VW["pid"] = wp
            return wp
        time.sleep(0.3)
    return 0


def _vw_owns_worker(h):
    """「这是本 BASE、由本服务拉起的那个 worker」的唯一判据。返回 (owned, why)。

    owned 为假时调用方一律按 up=0 处理 —— 端口上有人答话也不认。
    """
    if not isinstance(h, dict) or not h.get("ok"):
        return False, "worker 没答 /health"
    try:
        hpid = int(h.get("pid") or 0)
    except Exception:
        hpid = 0
    if hpid <= 0:
        return False, "worker /health 没给 pid"
    cl = _vw_claim_read()
    if not cl:
        return False, "没有归属记录：端口 %s 上的 worker 不是本服务拉起的" % (_VW.get("port"),)
    if int(cl.get("port") or 0) != int(_VW.get("port") or 0):
        return False, ("归属记录 port=%s 与本服务 %s 不一致"
                       % (cl.get("port"), _VW.get("port")))
    if str(cl.get("base") or "").lower() != BASE.lower():
        return False, ("归属记录 BASE=%s 与本服务 %s 不一致"
                       % (cl.get("base"), BASE))
    if int(cl.get("worker_pid") or 0) != hpid:
        return False, ("答话的 pid=%d 不是本服务记录的 %d（端口被别的 worker 占了）"
                       % (hpid, int(cl.get("worker_pid") or 0)))
    ccore = int(cl.get("core_pid") or 0)
    if ccore and ccore != os.getpid() and _task_pid_alive(ccore):
        return False, ("归属记录的 core_pid=%d 还活着（那是另一个服务实例的 worker）" % ccore)
    _take = (ccore != os.getpid())
    # 2026-12-08（review-3 m1 补）：把「这只 worker 是本服务拉起的，还是接管上一只死掉的 core 的」摊开说。
    # 接管是有意保留的（worker 是 DETACHED 进程，不接管就每重启一次多背一份 1.7GB），但接管的那只
    # 是**旧 core 拉起的**，旧 core 一死它自己也会退 —— 判 7 取证时要认 worker_from=spawned，
    # 别把 adopted 当成「本服务拉起」。
    _VW["worker_from"] = ("adopted:%d" % ccore) if _take else "spawned"
    return True, ("pid=%d BASE=%s port=%d core=%d%s  from=%s"
                  % (hpid, cl.get("base"), int(_VW.get("port") or 0), os.getpid(),
                     ("（接管上一只 core=%d）" % ccore) if _take else "",
                     _VW["worker_from"]))


def _vw_settle_port(serve_port):
    """服务起来后调一次：按「本服务监听端口 + BASE」定 worker 端口（判 7 的前半）。"""
    _exp = 0
    try:
        _exp = int(os.environ.get("SPINE_VISION_PORT") or 0)
    except Exception:
        _exp = 0
    if _exp:
        _port, _why = _exp, "SPINE_VISION_PORT=%d（显式指定，最高优先）" % _exp
    elif IS_PROD_BASE and int(serve_port) == 8811:
        _port, _why = 8812, "生产 BASE 且本服务 --port 8811 → 8812"
    else:
        _port, _why = 0, ("非生产实例（BASE=%s，--port=%d）且未给 SPINE_VISION_PORT → worker 关闭，不碰 8812"
                          % (BASE, int(serve_port)))
    _VW["port"] = int(_port)
    _VW["port_why"] = _why
    log("视觉 worker 端口定档 port=%d（%s）" % (_VW["port"], _why))
    return _VW["port"]


def _vw_url(path):
    return "http://127.0.0.1:%d%s" % (int(_VW["port"]), path)


def _vw_get(path, timeout=1.0, token=None):
    req = urllib.request.Request(_vw_url(path))
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _vw_post(path, body, timeout=120.0, token=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(_vw_url(path), data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # 2026-12-06 fix-4（C1）：worker 的 draining 503 是「它在主动排空」，不是故障——
        # 原样把 body（draining/err/retry_after_s）带回给调用方，绝不当成 call_failed 去重启 worker。
        try:
            j = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise
        if isinstance(j, dict):
            j["_http"] = int(getattr(e, "code", 0) or 0)
            j["_retry_after"] = (e.headers or {}).get("Retry-After") if e.headers else None
        else:
            raise
        return j


def _vw_token():
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _vw_get_text(path, timeout=1.0, token=None):
    """GET 一个文本端点（/metrics 是 Prometheus 文本，不是 JSON）。"""
    req = urllib.request.Request(_vw_url(path))
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _parse_prom(text):
    """把 Prometheus 文本解析成 (plain, labels)：plain[name]=值，labels[name][标签原文]=值。

    只关心 `name value` 与 `name{action="x"} 1` 两种形状，注释行跳过。
    """
    plain, labels = {}, {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            lhs, val = line.rsplit(" ", 1)
            val = float(val)
        except ValueError:
            continue
        lhs = lhs.strip()
        if "{" in lhs:
            name, rest = lhs.split("{", 1)
            tag = rest.split("}", 1)[0]
            labels.setdefault(name.strip(), {})[tag] = val
        else:
            plain[lhs] = val
    return plain, labels


def _vw_metrics_fields(timeout=0.6):
    """取 worker `/metrics` 里那套判据字段。返回 dict，取不到返回 None。

    2026-12-07 fix-5（review-3 C2）：聚合行必须取 worker **自己判据**的那个值。
    `/health` 的 `rss` 是工作集（ws），而 worker 判据是 `max(ws, private)`，
    它只以 `spine_vision_rss_bytes` 的名字出现在 `/metrics` 上——所以这里读 /metrics，
    不再从 `/health.rss` 取（两个端点两套名字，读串就是 1.87 倍误差）。
    """
    try:
        txt = _vw_get_text("/metrics", timeout=timeout, token=_vw_token())
    except Exception as e:
        _VW["metrics_err"] = repr(e)[:120]
        return None
    plain, labels = _parse_prom(txt)
    if not plain:
        return None
    fields = {}
    for k in ("spine_vision_rss_bytes", "spine_vision_peak_bytes",
              "spine_vision_budget_bytes", "spine_vision_over_budget_total"):
        if k in plain:
            fields[k.replace("spine_vision_", "")] = int(plain[k])
    _la = "none"
    for tag, v in (labels.get("spine_vision_last_action") or {}).items():
        if v and 'action="' in tag:
            _la = tag.split('action="', 1)[1].split('"', 1)[0] or "none"
    fields["last_action"] = _la
    return fields


def _vw_health(timeout=0.8):
    """GET /health（免 token）。返回 dict 或 None；顺带刷新 _VW 里的 pid/ready/dev。"""
    try:
        j = _vw_get("/health", timeout=timeout)
        if isinstance(j, dict) and j.get("ok"):
            # 只记「看到了什么档位」，不覆盖 _VW["dev"]（那是拉起参数：worker 空闲自退后
            # 仍要按配置的档位重新拉起，不能被上一只 worker 的档位粘住）
            _VW.update({"pid": j.get("pid"), "ready": bool(j.get("ready")),
                        "seen_dev": j.get("dev") or _VW.get("seen_dev"), "last_err": ""})
            return j
    except Exception as e:
        _VW["last_err"] = "%s: %s" % (type(e).__name__, str(e)[:120])
    _VW["ready"] = False
    return None


def _vw_spawn():
    """拉起 worker：默认经 WMI（父进程=WmiPrvSE，不继承核心 job）并绑 P 核；失败回退直连 Popen。"""
    exe = sys.executable or "python"
    env = dict(os.environ)
    # 2026-12-05 C1：核心为了省 608MB 把 BLAS 压到 1 线程，worker 要真算（YOLO/OCR），
    # 所以只把「我们刚注入的那几个变量」摘掉，让她/调试时显式设的值照旧继承。
    for _k in _THREAD_CAP:
        env.pop(_k, None)
    env.update({"SPINE_VISION_DEV": _VW["dev"], "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    cmd = [exe, _VW["script"], "--port", str(int(_VW["port"])), "--dev", _VW["dev"],
           "--token-file", TOKEN_FILE]

    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    # 2026-12-05 C3：核心若由看门用 WMI `Win32_Process.Create` 拉起，自身落在一个带 CPU 限速的 job 里，
    # 子进程会继承这个 job —— 实测同一份代码、同一台机：WMI 树里的 worker 单发 7.2–8.7s、加载 15s；
    # 从普通进程 Popen 的 worker 单发 1.5–1.7s、加载 4.3–4.7s（差 4–5 倍，跟模型代码无关）。
    # CREATE_BREAKAWAY_FROM_JOB 让 worker 跳出继承的 job；job 不允许 breakaway 时 Popen 抛 OSError(5)，
    # 那就退回原 flags（不因为加速手段失败而不拉起）。跳没跳记进 _VW["broke_job"]，/health 与日志可见。
    _kw = dict(cwd=HERE, close_fds=True, stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    # 2026-12-05（第二轮 C-CPU）：先挂起建进程 → 绑 P 核 → 再 Resume。
    # 实测同一份 worker 代码：创建时就带 P 核亲和性 = 预热 4 468ms / p95 2165ms；
    # 创建后（哪怕在 import torch 之前）再绑 = 394–419ms/3M 循环；不绑 = 8035ms p95。
    # 因为降速标记在 CreateProcess 那一刻就贴上了，晚一步只救回一半。
    p = None
    # 2026-12-05（第三轮 C-CPU/冷启）：让 worker 不再是核心的子进程。
    # 核心经 工具\起程序.py（WMI Win32_Process.Create）拉起 _spawn_pinned.py，再由它「挂起→绑 P 核→Resume」
    # 建 worker。worker 的父进程变成 WmiPrvSE：不继承核心那条链的 job（job.in_job 应为 false），
    # 也不吃核心链的调度降速；亲和性仍在解释器启动前生效。
    # 开关：SPINE_VISION_SPAWN=direct 可强制回直连（回滚用）；失败一律回退直连，不影响拉起。
    if os.environ.get("SPINE_VISION_SPAWN", "direct").strip().lower() == "wmi":
        try:
            import tempfile
            _pidf = os.path.join(tempfile.gettempdir(), "spine_vw_%d.json" % int(_VW["port"]))
            try:
                os.remove(_pidf)
            except OSError:
                pass
            _inner = [exe, os.path.join(HERE, "_spawn_pinned.py"), "--pidfile", _pidf, "--cwd", HERE,
                      "--env", "PYTHONUTF8=1", "--env", "PYTHONIOENCODING=utf-8"]
            for _k in _THREAD_CAP:
                _inner += ["--unset", _k]
            _inner += ["--"] + cmd
            _qc = os.path.join(os.path.dirname(HERE), "起程序.py")
            _r = subprocess.run([exe, _qc] + _inner, cwd=HERE, capture_output=True, text=True, timeout=90)
            _pid = None
            for _ in range(80):                      # 最多等 8s 拿 pid（WMI+解释器启动 1–2s）
                try:
                    with open(_pidf, "r", encoding="utf-8") as _f:
                        _pid = int(json.load(_f).get("pid") or 0)
                    break
                except Exception:
                    time.sleep(0.1)
            if not _pid:
                raise OSError("WMI 拉起未回 pid（rc=%s out=%s err=%s）"
                              % (_r.returncode, (getattr(_r, "stdout", "") or "")[:80],
                                 (getattr(_r, "stderr", "") or "")[:80]))
            _VW["spawn_mode"] = "wmi+pinned(pid=%d)" % _pid
            _VW.update({"pid": _pid, "proc": None, "last_spawn_at": time.time(), "broke_job": None})
            _vw_claim_write(_pid)
            log("视觉 worker 拉起 pid=%d port=%d dev=%s 方式=%s（父进程=WmiPrvSE，不继承核心 job）"
                % (_pid, int(_VW["port"]), _VW["dev"], _VW["spawn_mode"]))
            return True
        except Exception as _e:
            _VW["spawn_mode"] = "wmi 失败回退: %s" % (str(_e)[:50],)
            log("视觉 worker WMI 拉起失败，回退直连：%s" % (str(_e)[:160],))
    try:
        from _spawn_pinned import spawn_pinned
        proc, _mask = spawn_pinned(cmd, cwd=HERE, env=env)
        _VW["spawn_mode"] = "pinned(0x%X)" % _mask if _mask else "pinned(no-mask)"
        log("视觉 worker 拉起 pid=%d port=%d dev=%s 方式=%s"
            % (proc.pid, int(_VW["port"]), _VW["dev"], _VW["spawn_mode"]))
        _VW.update({"pid": proc.pid, "proc": proc, "last_spawn_at": time.time()})
        _vw_claim_write(proc.pid)
        _vw_claim_reconcile()      # 拉起器 pid ≠ worker 自报 pid：改 claim（review-3 m1）
        return proc
    except Exception as _e:
        _VW["spawn_mode"] = "Popen(回退: %s)" % (str(_e)[:60],)
        log("视觉 worker 绑核拉起失败，回退普通 Popen：%s" % (str(_e)[:120],))
    try:
        p = subprocess.Popen(cmd, creationflags=flags | 0x01000000, **_kw)   # | CREATE_BREAKAWAY_FROM_JOB
        _VW["broke_job"] = True
    except OSError as _e:
        _VW["broke_job"] = False
        _VW["breakaway_err"] = "%s: %s" % (type(_e).__name__, str(_e)[:80])
        p = subprocess.Popen(cmd, creationflags=flags, **_kw)
    _VW.update({"proc": p, "pid": p.pid, "last_spawn_at": time.time()})
    _vw_claim_write(p.pid)
    log("视觉 worker 拉起 pid=%d port=%d dev=%s 跳出job=%s%s"
        % (p.pid, int(_VW["port"]), _VW["dev"], _VW.get("broke_job"),
           "" if _VW.get("broke_job") else "（%s）" % (_VW.get("breakaway_err") or "—")))
    return p


def _vw_kill():
    pid = _VW.get("pid")
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/F", "/PID", str(int(pid))],
                       capture_output=True, timeout=10)
    except Exception:
        try:
            (_VW.get("proc") or None) and _VW["proc"].kill()
        except Exception:
            pass
    _VW.update({"ready": False, "proc": None})


def _vw_restart(reason):
    """失败链用：杀掉现有 worker（若在）再拉起一次，计数 +1。"""
    _vw_kill()
    _VW["restarts"] = int(_VW.get("restarts") or 0) + 1
    log("视觉 worker 重启 #%d（%s）" % (_VW["restarts"], str(reason)[:160]))
    try:
        _vw_spawn()
        return True
    except Exception as e:
        _VW["last_err"] = "spawn: %r" % (e,)
        log("视觉 worker 拉起失败：%r" % (e,))
        return False


def _vw_ensure(cold_timeout=None, hot_timeout=None):
    """确保 worker 在且模型就绪。返回 (ok, why)。

    热启动（进程在答 /health、但 ready=false）等 hot_timeout；冷启动（根本没在跑）等 cold_timeout。
    已在跑且 ready 的直接复用——核心重启后不会重复加载模型。
    """
    # fix-5（D）：副本隔离档（端口 0）不起 worker、也不去碰生产的 8812。
    if int(_VW.get("port") or 0) <= 0:
        return False, "视觉 worker 关闭（非生产 BASE 且未给 SPINE_VISION_PORT=0 以外的端口）"
    cold_timeout = VW_COLD_TIMEOUT if cold_timeout is None else float(cold_timeout)
    hot_timeout = VW_HOT_TIMEOUT if hot_timeout is None else float(hot_timeout)
    j = _vw_health()
    _own, _ownwhy = _vw_owns_worker(j)
    if _own and j.get("ready"):
        return True, "reuse"
    with _VW["spawn_lock"]:
        j = _vw_health()                      # 双检：等锁期间别的线程可能已经拉起
        _own, _ownwhy = _vw_owns_worker(j)
        if _own and j.get("ready"):
            return True, "reuse"
        if j is not None and not _own:
            # 2026-12-08（review-3 m1 补）：先看是不是「claim 里的 pid 记错了」——拉起方式拿到的是
            # 启动器 pid，worker 自报的是另一个 pid。只有归属记录本来就是本 BASE + 本端口、
            # 且 core 是本进程或已死的上一只时，才对账（影子实例的 claim 落在别的端口，进不来）。
            _cl = _vw_claim_read() or {}
            _cc = int(_cl.get("core_pid") or 0)
            _lineage = (str(_cl.get("base") or "").lower() == BASE.lower()
                        and int(_cl.get("port") or 0) == int(_VW.get("port") or 0)
                        and (_cc == os.getpid() or (_cc > 0 and not _task_pid_alive(_cc))))
            if _lineage and _vw_claim_reconcile(2.0) > 0:
                j = _vw_health()
                _own, _ownwhy = _vw_owns_worker(j)
                if _own and j.get("ready"):
                    return True, "reuse"
        if j is not None and not _own:
            # 2026-12-08（review-3 m1）：端口上有人答话、但不是本服务拉起的那个 → 不认、也不重复拉起。
            # 旧行为是把它当自己的、直接 reuse（影子实例判 7 假绿就是这么来的）。
            _VW["last_err"] = ("端口 %s 上的 worker 不是本服务的（%s）：不认，也不重复拉起"
                               % (_VW.get("port"), _ownwhy))
            log("视觉 worker 不认：" + _VW["last_err"])
            return False, _VW["last_err"]
        p0 = _VW.get("proc")
        _alive = p0 is not None and p0.poll() is None
        if j is None and not _alive:
            try:
                _vw_spawn()
            except Exception as e:
                _VW["last_err"] = "spawn: %r" % (e,)
                return False, _VW["last_err"]
            deadline, why, budget = time.time() + cold_timeout, "cold", cold_timeout
        elif j is None:
            # 2026-12-05 C3：进程活着、只是还没开始监听。旧代码在这里会**再 spawn 一个**，
            # 于是「拉起→1s 内没监听→再拉」循环（日志里 38528 被反复替换就是这个）。
            deadline, why, budget = time.time() + cold_timeout, "cold", cold_timeout
        else:
            deadline, why, budget = time.time() + hot_timeout, "loading", hot_timeout
        while time.time() < deadline:
            time.sleep(0.25)
            j = _vw_health()
            _own, _ownwhy = _vw_owns_worker(j)
            if _own and j.get("ready"):
                # 2026-12-05 C4：warmup_ms = 本次「拉起→就绪」实际等了多久（复用已有 worker 记 0）。
                # 只用于回执/健康检查报数，不参与任何判定。
                _VW["warmup_ms"] = int((time.time() - (_VW.get("last_spawn_at") or time.time())) * 1000)
                _VW["ready_at"] = time.time()
                return True, why
            # 2026-12-05.22：worker 自己退了就别傻等满 90s——端口被占/加载崩溃时
            # 进程会立刻 exit，这一条把「不可用」从 90s 压到 1s 级，回执才来得及给 unavailable。
            p = _VW.get("proc")
            if p is not None and p.poll() is not None:
                _VW["last_err"] = "worker 进程已退出（rc=%s，%s）" % (p.returncode, why)
                _VW["proc"] = None
                return False, _VW["last_err"]
        _VW["last_err"] = "worker 未在 %.0fs 内就绪（%s）" % (budget, why)
        return False, _VW["last_err"]


def _vw_call(payload):
    """POST /vision。成功返回 worker 的 JSON；失败记 last_err 并回 None。"""
    try:
        return _vw_post("/vision", payload, timeout=120.0, token=_vw_token())
    except Exception as e:
        _VW["last_err"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        return None


def _vision_unavailable(t0, why):
    return {"ok": False, "vision": "unavailable",
            "err": ("视觉 worker 不可用：" + str(why or "未知原因"))[:300],
            "ms": int((time.time() - t0) * 1000), "via": "worker", "matches": [],
            "box": None, "box_why": "worker_unavailable", "locate_ms": None,
            "dev": _VW.get("dev"), "worker_pid": _VW.get("pid")}


def _vision_warming(t0, phase, why=""):
    """2026-12-05 C4：冷/热启动时立刻回这个（毫秒级），调用方按 retry_after_ms 重试。

    旧行为是 /vision 在 _vw_ensure 里挂到模型就绪（冷启上限 90s），调用方既不知道「在预热」
    也不知道该等多久，只能按自己的超时判失败——C3 的端到端 33.6s 有一半是这么来的。
    warming 不写 err 味道的失败：ok=false + vision="warming"，调用方重试即可。
    """
    spawned = _VW.get("last_spawn_at") or 0.0
    waited = int((time.time() - spawned) * 1000) if spawned else 0
    return {"ok": False, "warming": True, "vision": "warming", "phase": phase,
            "retry_after_ms": 1000,
            "err": "视觉 worker 正在预热（%s，已等 %dms，就绪后重试即可）" % (phase, waited),
            "ms": int((time.time() - t0) * 1000), "via": "worker", "matches": [],
            "box": None, "box_why": "warming", "locate_ms": None,
            "dev": _VW.get("dev"), "worker_pid": _VW.get("pid"),
            "warmup_ms": _VW.get("warmup_ms"), "why": why}


_VW_BOOT = {"t": 0.0, "thread": None, "why": ""}   # warming 期间后台拉起 worker（只保留一条）


def _vw_boot_async():
    """把「拉起 + 等到就绪」挪到后台，让 warming 的调用方不需要占着线程等 90s。

    返回 (是否已在启动, 说明)。进程已拉起但没就绪 → 只起等待线程；没进程 → 先 spawn 再等。
    spawn 抛异常/返回假 → 返回 (False, 原因)，由调用方回 unavailable（case_unavailable 就走这条）。
    """
    th = _VW_BOOT.get("thread")
    p = _VW.get("proc")
    if p is not None and p.poll() is None:
        if th is not None and th.is_alive():
            return True, "loading"
        _VW_BOOT.update({"t": time.time(), "why": "loading"})
        t = threading.Thread(target=_vw_boot_wait, name="spine-vision-wait", daemon=True)
        _VW_BOOT["thread"] = t
        t.start()
        return True, "loading"
    if th is not None and th.is_alive():
        return True, "starting"
    try:
        sp = _vw_spawn()
    except Exception as e:
        _VW["last_err"] = "spawn: %r" % (e,)
        return False, _VW["last_err"]
    if not sp:
        return False, (_VW.get("last_err") or "worker 拉起失败")
    _VW_BOOT.update({"t": time.time(), "why": "cold"})
    t = threading.Thread(target=_vw_boot_wait, name="spine-vision-wait", daemon=True)
    _VW_BOOT["thread"] = t
    t.start()
    return True, "cold"


def _vw_boot_wait():
    """后台等 worker 就绪（沿用 _vw_ensure 的冷启预算）；失败只记 last_err，不抛。"""
    try:
        ok, why = _vw_ensure()
    except Exception as e:
        ok, why = False, repr(e)[:200]
    if not ok:
        _VW["last_err"] = str(why)[:200]
    log("视觉 worker 后台预热 %s（%s）" % ("ok" if ok else "失败", str(why)[:160]))
