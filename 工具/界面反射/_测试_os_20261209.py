#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_测试_os_20261209.py —— 节点 b37afe1a 的不变量测试（只锁不变量，不锁公式/快照）

覆盖（对应 lead 的判 1..8；编号即 spec 里的判定号）：
  判1  os status 8 字段非空，且与 /health、/healthz.sense.cursor、/capabilities 同源一致
  判2  策略 max_jobs:2 → 重启 → /capabilities 报 2/source:file；第 3 个任务提交得 409（记录是拒还是排队）
       （fixture 按 spec 写**六字段齐全**；另有判2c：六字段缺一 → 整份退回 default + missing_keys）
  判3  删策略 → 重启 → policy_src:default、max_jobs=4、服务可用；恢复后回 file
  判4  verbs --json 条数 ≥43、每条有 danger(bool) 与 source；DANGER_WORDS 命中项 danger≠read
  判5  无 token /capabilities → 401，且响应无 Access-Control- 头（部署 auth=auto 时用 8841 影子实例验）
  判6  策略 forbid_zero_concurrency:false → 重启 → 仍 true + override_refused

用法：
  python _测试_os_20261209.py              # 全跑（会重启 8811 多次，约 2-4 分钟）
  python _测试_os_20261209.py --no-restart # 只跑不需要重启的三条（判1/判4/判5）
  python _测试_os_20261209.py --json       # 只把汇总 JSON 打到 stdout 最后一行

纪律：任何一条不成立 → 明确 FAIL 并写原因，绝不静默跳过。
副作用：会临时改写/移走 工具\界面反射\策略.json 并多次重启 8811；结束或异常一律恢复原文件并重启回来。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(os.path.dirname(HERE))          # D:\嘎嘎大鱼
TEMP = os.path.join(BASE_DIR, ".superworker", "nodes",
                    "b37afe1a-23f5-4c96-b549-6c26f01c8792", "temp")
SPINE = os.path.join(HERE, "脊髓统.py")
SERVICE = os.path.join(HERE, "反射服务.py")
POLICY = os.path.join(HERE, "策略.json")
CAPS = os.path.join(HERE, "能力清单.json")
TOKENF = os.path.join(HERE, "spine-token.txt")
PY = sys.executable or r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
BASE = "http://127.0.0.1:8811"
SHADOW_PORT = 8841
SHADOW_JL = 8844
STATE = os.path.join(BASE_DIR, "运行", "服务状态.json")
INTLOG = os.path.join(BASE_DIR, "运行", "任务中断.jsonl")
_ORIG_POLICY = None        # 判 2 开始前的 策略.json 原文（判 3 末尾按原文还原，不是按改过的还原）

os.makedirs(TEMP, exist_ok=True)

OUT = []          # 人读行
FAILS = []


def say(s):
    OUT.append(s)
    print(s, flush=True)


def ok(case, detail=""):
    say("  PASS %s %s" % (case, detail))


def fail(case, why):
    FAILS.append({"case": case, "why": why})
    say("  FAIL %s :: %s" % (case, why))


def token():
    try:
        with open(TOKENF, "r", encoding="utf-8-sig") as f:
            return f.read().strip()
    except Exception:
        return ""


def http(path, method="GET", body=None, with_token=True, timeout=15, port=None, headers=None):
    """返回 (code, hdrs小写dict, text)。网络错误 → (-1, {}, repr)。"""
    url = "http://127.0.0.1:%d%s" % (port or 8811, path)
    data = None
    hd = dict(headers or {})
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hd["Content-Type"] = "application/json"
    t = token()
    if with_token and t:
        hd["Authorization"] = "Bearer " + t
    req = urllib.request.Request(url, data=data, headers=hd, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, {k.lower(): v for k, v in r.headers.items()}, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, raw
    except Exception as e:
        return -1, {}, repr(e)


def jget(path, **kw):
    code, hd, raw = http(path, **kw)
    try:
        return code, hd, json.loads(raw)
    except Exception:
        return code, hd, {"_raw": raw[:400]}


def no_cors(hdrs):
    bad = [k for k in hdrs if k.startswith("access-control-")]
    return (not bad), bad


def py_run(args, timeout=180):
    p = subprocess.run([PY, SPINE] + args, cwd=HERE, capture_output=True, timeout=timeout)
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out, err


def py_json(args, timeout=180):
    rc, out, err = py_run(args, timeout=timeout)
    for line in reversed([x for x in out.splitlines() if x.strip()]):
        line = line.strip()
        if line.startswith("{"):
            try:
                return rc, json.loads(line), out, err
            except Exception:
                continue
    return rc, None, out, err


def service_pid():
    code, _, d = jget("/health", with_token=False)
    if code == 200 and isinstance(d, dict):
        return int(d.get("pid") or 0), d
    return 0, d if isinstance(d, dict) else {}


def cmdline_of(pid):
    ps = ("$p=Get-CimInstance Win32_Process -Filter \"ProcessId=%d\"; "
          "if($p){$p.CommandLine}" % pid)
    try:
        p = subprocess.run(["pwsh", "-NoProfile", "-Command", ps],
                           capture_output=True, timeout=30)
        return (p.stdout or b"").decode("utf-8", "replace").strip()
    except Exception as e:
        return ""


def split_cmdline(c):
    parts = re.findall(r'"[^"]*"|\S+', c or "")
    return [x[1:-1] if x.startswith('"') and x.endswith('"') else x for x in parts]


def listener_pids(port=8811):
    """netstat 找真正 LISTENING 该端口的 pid —— 端口真身才算数。
    2026-12-09 修：上一版只信自己记的 pid，18812 早不是服务了，Stop-Process 又卡 30s 超时，
    判 3 就死在「重启失败」上。这里不猜：谁在 listen 谁就是要停的。"""
    pids = []
    try:
        p = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, timeout=15)
        out = (p.stdout or b"").decode("gbk", "replace")
    except Exception:
        return pids
    pat = re.compile(r":%d\s" % port)
    for ln in out.splitlines():
        if not pat.search(ln) or "LISTENING" not in ln.upper():
            continue
        try:
            pids.append(int(ln.split()[-1]))
        except Exception:
            pass
    return sorted(set(pids))


def taskkill(pid):
    """原生 taskkill /T /F：不经 pwsh 启动，秒级返回（pwsh 冷启动是上一轮超时的直接原因之一）。"""
    try:
        p = subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                           capture_output=True, timeout=20)
        out = ((p.stdout or b"").decode("gbk", "replace")
               + (p.stderr or b"").decode("gbk", "replace")).strip()
        return p.returncode, out[:160]
    except Exception as e:
        return -1, repr(e)


def port_alive(port=8811):
    code, _, _ = http("/health", with_token=False, timeout=1.5, port=port)
    return code != -1


def stop_service(wait=15.0):
    """停 8811：① POST /shutdown（带 token，排空后自己退）② 端口真身 + /health pid 全 taskkill
    ③ 兜底 Stop-Process（超时不再炸整轮）④ 等端口释放。返回 (旧 /health pid, 说明)。"""
    old_pid, hd = service_pid()
    listeners = listener_pids()
    say("  [stop] /health pid=%s，netstat LISTENING pid=%r" % (old_pid, listeners))
    # ① 先礼：让服务自己排空退出
    code, _, raw = http("/shutdown", method="POST", body={}, timeout=10)
    say("  [stop] POST /shutdown → code=%s %s" % (code, raw[:120]))
    t0 = time.time()
    while time.time() - t0 < 12.0:
        if not port_alive():
            return old_pid, "POST /shutdown 优雅退出（%.1fs 端口释放）" % (time.time() - t0)
        time.sleep(0.3)
    # ② 后兵：端口真身与 /health 报的 pid 都 taskkill（两个都停，防止两者不一致）
    targets = sorted(set([p for p in listeners if p] + ([old_pid] if old_pid else [])))
    outs = []
    for pid in targets:
        rc, out = taskkill(pid)
        outs.append("pid %d rc=%s %s" % (pid, rc, out))
    say("  [stop] taskkill：%s" % "；".join(outs))
    t0 = time.time()
    while time.time() - t0 < wait:
        if not port_alive():
            return old_pid, "taskkill 后端口释放（%.1fs）" % (time.time() - t0)
        time.sleep(0.3)
    # ③ 兜底：Stop-Process 包在 try 里，超时只记一行，不抛到调用方
    for pid in targets:
        try:
            subprocess.run(["pwsh", "-NoProfile", "-Command",
                            "Stop-Process -Id %d -Force -ErrorAction SilentlyContinue" % pid],
                           capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            say("  [stop] 兜底 Stop-Process pid=%d 超时（忽略，继续看端口）" % pid)
        except Exception as e:
            say("  [stop] 兜底 Stop-Process pid=%d 异常：%r" % (pid, e))
    t0 = time.time()
    while time.time() - t0 < 10.0:
        if not port_alive():
            return old_pid, "兜底 Stop-Process 后端口释放（%.1fs）" % (time.time() - t0)
        time.sleep(0.3)
    return old_pid, ""


def service_cmdline(pid):
    """原始命令行 → (exe, args, 来源)。拿不到就退回本部署已知形态（pythonw 反射服务.py，cwd=反射目录）。"""
    cmd = cmdline_of(pid) if pid else ""
    if cmd:
        parts = split_cmdline(cmd)
        if parts and os.path.isfile(parts[0]):
            return parts[0], parts[1:], "cim"
    pyw = os.path.join(os.path.dirname(PY), "pythonw.exe")
    if not os.path.isfile(pyw):
        pyw = PY
    return pyw, [os.path.basename(SERVICE)], "fallback"


def wait_up(timeout=60.0, port=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        code, _, d = jget("/health", with_token=False, timeout=3, port=port)
        if code == 200 and isinstance(d, dict) and d.get("ok"):
            return True, d
        time.sleep(0.6)
    return False, {}


def restart_service(stage=""):
    """重启 8811：/health pid 与端口真身 → POST /shutdown → taskkill → 等端口释放 → 按原命令行拉起 → 验 pid 真变了。

    2026-12-09 修（判 3 卡住的根因）：
      · 旧版 kill 只发 `Stop-Process -Id <自己记的 pid>`，pid 可能早就不是服务了，pwsh 还卡 30s 超时 → TimeoutExpired；
      · 新版 pid 一律现取：/health 报的 + netstat 里 LISTENING 8811 的，都 taskkill；taskkill 是原生调用，不经 pwsh；
      · 重启前先看 jobs.running：不为 0 就等（上限 90s，判2 的占位任务本身 sleep 30s）；
        仍不为 0 就「说明后继续」而不是拒绝——POST /shutdown 自己会排空/取消，
        硬拦会让判 3 再次卡死（2026-12-09 22:54 就是这样卡在 running=2 上的）。
    """
    tag = "[restart/%s]" % stage if stage else "[restart]"
    _, hd = service_pid()
    run_n = int(((hd or {}).get("jobs") or {}).get("running") or 0)
    if run_n:
        say("%s 有 %d 个任务在跑，等它们收尾（最多 90s）" % (tag, run_n))
        t0 = time.time()
        while time.time() - t0 < 90 and run_n:
            time.sleep(1.0)
            _, hd = service_pid()
            run_n = int(((hd or {}).get("jobs") or {}).get("running") or 0)
        if run_n:
            say("%s 仍有 %d 个任务在跑（等了 %.0fs）——继续重启：POST /shutdown 会排空，"
                "这些是判定脚本自己的占位任务" % (tag, run_n, time.time() - t0))
        else:
            say("%s 任务已清空（等了 %.1fs）" % (tag, time.time() - t0))
    old_pid = int((hd or {}).get("pid") or 0)
    if not old_pid:
        raise RuntimeError("重启前拿不到 pid：/health 不通（%r）" % (hd,))
    exe, args, how = service_cmdline(old_pid)
    say("%s 旧 pid=%d，命令行（%s）=%s %s" % (tag, old_pid, how, exe, " ".join(args)))
    old, stopped = stop_service()
    if not stopped:
        raise RuntimeError("停不掉 8811（/health pid=%r，taskkill 与兜底都试过，端口仍有人答）" % (old,))
    say("%s 旧 pid=%s 已停：%s" % (tag, old_pid, stopped))
    # 起新进程：用原命令行，但确保不带 SPINE_MAX_JOBS（否则策略文件永远输给 env）
    env = dict(os.environ)
    env.pop("SPINE_MAX_JOBS", None)
    env.pop("SPINE_AUTH", None)
    pr = subprocess.Popen([exe] + args, cwd=HERE, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          close_fds=True)
    good, d = wait_up(60.0)
    if not good:
        raise RuntimeError("新进程 pid=%s 起不来：/health 60s 内没通" % pr.pid)
    new_pid = int(d.get("pid") or 0)
    if old_pid and new_pid == old_pid:
        raise RuntimeError("端口答话的 pid 没变（仍 %d），没真重启" % new_pid)
    say("%s 新 pid=%d（旧 %d；Popen pid=%d）uptime_s=%s"
        % (tag, new_pid, old_pid, pr.pid, d.get("uptime_s")))
    return new_pid


# ------------------------------------------------------------------ 判 1
def case1():
    say("[判1] os status 8 字段与非同源接口逐项一致")
    code, hd, h = jget("/health", with_token=False)
    if code != 200:
        return fail("判1", "/health 不通：code=%s %r" % (code, h))
    codez, _, hz = jget("/healthz", with_token=False)
    if codez != 200:
        return fail("判1", "/healthz 不通：code=%s %r" % (codez, hz))
    codec, hdc, caps = jget("/capabilities")
    if codec == 404:
        return fail("判1", "服务跑的还是旧代码：/capabilities 404 —— 先重启 8811")
    if codec != 200:
        return fail("判1", "/capabilities 非 200：code=%s %r" % (codec, caps))
    noc, bad = no_cors(hdc)
    if not noc:
        return fail("判1", "/capabilities 回执带了 CORS 头：%r" % bad)

    rc, cli, out, err = py_json(["os", "status"])
    if cli is None:
        return fail("判1", "os status 没吐出 JSON：rc=%s out=%r err=%r" % (rc, out[-300:], err[-200:]))
    need = ["version", "pid", "uptime_s", "tasks", "sense_cursor", "rss_mb", "policy_src", "verbs_n"]
    miss = [k for k in need if cli.get(k) in (None, "")]
    if miss:
        return fail("判1", "os status 缺字段/为空：%r" % miss)
    if not cli.get("ok"):
        return fail("判1", "os status ok!=true（%r）" % cli.get("why"))

    rt = (caps.get("runtime") or {})
    sense0 = ((hz.get("sense") or {}) if isinstance(hz, dict) else {})
    checks = []

    def eq(name, a, b, tol=None):
        good = (abs(float(a) - float(b)) <= tol) if tol is not None else (a == b)
        checks.append((name, a, b, good))

    eq("version", cli["version"], h.get("version"))
    eq("pid", int(cli["pid"]), int(h.get("pid") or 0))
    eq("tasks", int(cli["tasks"]), int(h.get("tasks") or 0))
    eq("uptime_s", cli["uptime_s"], h.get("uptime_s"), tol=5.0)
    eq("sense_cursor", cli["sense_cursor"], sense0.get("cursor"))
    rss_mb = rt.get("rss_mb")
    if rss_mb is None:
        return fail("判1", "/capabilities 没给 runtime.rss_mb")
    eq("rss_mb", round(float(cli["rss_mb"]), 1), round(float(rss_mb), 1), tol=0.1)
    eq("policy_src", cli["policy_src"], caps.get("policy_src"))
    eq("verbs_n", int(cli["verbs_n"]), int((caps.get("capabilities") or {}).get("count") or -1))
    bads = [(n, a, b) for (n, a, b, g) in checks if not g]
    if bads and all(n == "sense_cursor" for (n, _a, _b) in bads):
        # 光标是「活的」：os status 与 /healthz 是两次独立采样，中间鼠标动 19 像素属正常
        # （2026-12-09 22:55 就因此误判过一次）。重采样最多 2 次，任一对齐即算一致；
        # 仍对不上才失败——8 字段必须同源一致这条没有放宽。
        for _ in range(2):
            rc2, cli2, _o2, _e2 = py_json(["os", "status"])
            _cz, _, hz2 = jget("/healthz", with_token=False)
            s2 = ((hz2.get("sense") or {}) if isinstance(hz2, dict) else {}).get("cursor")
            if isinstance(cli2, dict) and cli2.get("sense_cursor") == s2:
                cli["sense_cursor"] = cli2.get("sense_cursor")
                sense0["cursor"] = s2
                bads = [x for x in bads if x[0] != "sense_cursor"]
                say("  判1 sense_cursor 重采样对齐：%r" % (s2,))
                break
    if bads:
        return fail("判1", "逐字段不一致（字段, os status, 源接口）：%r" % bads)
    ok("判1", "8 字段齐全且一致（version=%s pid=%s rss_mb=%s verbs_n=%s policy_src=%s）"
       % (cli["version"], cli["pid"], cli["rss_mb"], cli["verbs_n"], cli["policy_src"]))
    return {"os_status": cli, "health": {k: h.get(k) for k in ("version", "pid", "uptime_s", "tasks")},
            "sense_cursor": sense0.get("cursor"), "rss_mb": rss_mb}


# ------------------------------------------------------------------ 判 4
def danger_words():
    try:
        sys.path.insert(0, HERE)
        import 恢复 as R
        return tuple(R.DANGER_WORDS)
    except Exception:
        return ("发布", "提交", "支付", "下单", "登录", "删除")


def case4():
    say("[判4] verbs --json 条数/字段/DANGER_WORDS 一致性")
    rc, d, out, err = py_json(["verbs", "--json", "--full"])
    if d is None:
        return fail("判4", "verbs --json 没吐 JSON：rc=%s out=%r err=%r" % (rc, out[-300:], err[-200:]))
    vs = d.get("verbs") or []
    if not d.get("ok") or not vs:
        return fail("判4", "verbs 回执不可用：ok=%r count=%r" % (d.get("ok"), d.get("count")))
    if len(vs) < 43:
        return fail("判4", "条数 %d < 43" % len(vs))
    for v in vs:
        if not isinstance(v.get("danger"), bool):
            return fail("判4", "动词 %r 的 danger 不是 bool：%r" % (v.get("name"), v.get("danger")))
        if not (v.get("source") or "").strip():
            return fail("判4", "动词 %r 没有 source" % v.get("name"))
        if not v.get("name"):
            return fail("判4", "有空名字的条目：%r" % v)
    dw = danger_words()
    hit, bad = [], []
    for v in vs:
        blob = " ".join([str(v.get("name") or ""), str(v.get("zh") or ""), str(v.get("note") or "")])
        m = [w for w in dw if w in blob]
        if not m:
            continue
        hit.append((v["name"], m, v.get("danger_level")))
        if v.get("danger") is not True or v.get("danger_level") == "read":
            bad.append((v["name"], m, v.get("danger"), v.get("danger_level")))
    if bad:
        return fail("判4", "DANGER_WORDS 命中却仍是只读：%r" % bad)
    ok("判4", "count=%d（≥43），字段齐全，DANGER_WORDS 命中 %d 条：%r"
       % (len(vs), len(hit), [h[0] for h in hit]))
    return {"count": len(vs), "danger_hits": hit,
            "unregistered": [v["name"] for v in vs if str(v.get("source", "")).startswith("ast:")]}


# ------------------------------------------------------------------ 判 5
def case5():
    say("[判5] 无 token /capabilities → 401 且无 Access-Control- 头")
    code, hd, body = http("/capabilities", with_token=False)
    noc, bad = no_cors(hd)
    if code == 401 and noc:
        ok("判5", "401 且无 CORS 头")
        return {"mode": "401", "code": code}
    if code != 200:
        return fail("判5", "无 token 回 %s（既不是 401 也不是 200）：%r" % (code, body[:200]))
    if not noc:
        return fail("判5", "回执带了 CORS 头：%r" % bad)
    # auth=auto：本部署按设计不拦。用 8841 影子实例（SPINE_AUTH=on）验真 401。
    say("  部署 auth 模式=auto（无 token 也放行），改用 8841 影子实例验 401")
    env = dict(os.environ)
    env["SPINE_AUTH"] = "on"
    env["SPINE_VISION_PORT"] = "0"
    env.pop("SPINE_MAX_JOBS", None)
    st = os.path.join(TEMP, "shadow_state.json")
    il = os.path.join(TEMP, "shadow_interrupt.jsonl")
    lg = os.path.join(TEMP, "shadow_service.log")
    args = [PY, SERVICE, "--port", str(SHADOW_PORT), "--jsonline-port", str(SHADOW_JL),
            "--state-file", st, "--interrupt-log", il, "--log-file", lg]
    pr = subprocess.Popen(args, cwd=HERE, env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    try:
        good, sh = wait_up(45.0, port=SHADOW_PORT)
        if not good:
            return fail("判5", "影子实例（端口 %d, SPINE_AUTH=on）45s 内没起来，401 无法验证；日志 %s"
                        % (SHADOW_PORT, lg))
        c2, h2, b2 = http("/capabilities", with_token=False, port=SHADOW_PORT)
        noc2, bad2 = no_cors(h2)
        if c2 != 401:
            return fail("判5", "影子实例 auth=on 下无 token 仍回 %s：%r" % (c2, b2[:200]))
        if not noc2:
            return fail("判5", "影子实例 401 回执带了 CORS 头：%r" % bad2)
        c3, _, b3 = http("/capabilities", port=SHADOW_PORT)   # 带 token 应 200
        if c3 != 200:
            return fail("判5", "影子实例带 token 回 %s：%r" % (c3, b3[:200]))
        ok("判5", "auto 部署无 token 回 200（不放 CORS）；影子 auth=on 无 token 回 401、带 token 回 200、全程无 CORS 头")
        return {"mode": "auto+shadow", "live_code": code, "shadow_401": c2, "shadow_token_200": c3}
    finally:
        try:
            pr.terminate()
            pr.wait(timeout=10)
        except Exception:
            try:
                subprocess.run(["pwsh", "-NoProfile", "-Command",
                                "Stop-Process -Id %d -Force -ErrorAction SilentlyContinue" % pr.pid],
                               capture_output=True, timeout=20)
            except Exception:
                pass


# --------------------------------------------------- 判 2 + 判 6（一次重启）
def hold_jobs(n, seconds=30):
    ids = []
    for i in range(n):
        code, _, d = jget("/job", method="POST",
                          body={"steps": [{"wait": float(seconds)}],
                                "owner": "test_os_20261209",
                                "name": "hold-%d" % i})
        if code != 200 or not d.get("ok"):
            return ids, ("第 %d 个占位任务提交失败：code=%s %r" % (i + 1, code, d))
        ids.append(d.get("task_id") or d.get("job_id"))
    return ids, ""


_FX_DEFAULTS = {"danger_words": ["发布", "提交", "支付", "下单", "登录", "删除"],
                "memory_budget_mb": 300, "yield_gate_ms": 4000, "vision_mode": "worker"}


def policy_fixture(max_jobs=2, forbid=False, omit=None):
    """六字段齐的 策略.json fixture（fix-1/C1）。

    为什么必须写全：spec 落点第 7 行是「缺失**或字段缺** → 默认 + policy_src:default」，
    实现补上齐全性检查后，只写 {"max_jobs":2} 的文件会整份退回 default，判 2 就自相矛盾了。
    omit=要故意缺掉的键（判 2c 用它证「缺一个字段也算缺」）。
    """
    d = dict(_FX_DEFAULTS)
    if _ORIG_POLICY:
        try:
            o = json.loads(_ORIG_POLICY) or {}
            for k in ("danger_words", "memory_budget_mb", "yield_gate_ms", "vision_mode"):
                if isinstance(o, dict) and o.get(k) is not None:
                    d[k] = o[k]
        except Exception:
            pass
    out = {"max_jobs": max_jobs, "danger_words": d["danger_words"],
           "memory_budget_mb": d["memory_budget_mb"], "yield_gate_ms": d["yield_gate_ms"],
           "vision_mode": d["vision_mode"], "forbid_zero_concurrency": bool(forbid)}
    if omit:
        out.pop(omit, None)
    return out


def case2_6():
    global _ORIG_POLICY
    say("[判2/判6] 策略 max_jobs:2 + forbid_zero_concurrency:false → 重启")
    orig = None
    if os.path.isfile(POLICY):
        with open(POLICY, "r", encoding="utf-8") as f:
            orig = f.read()
    _ORIG_POLICY = orig
    try:
        if orig is not None:      # 留一份盘上副本，测试中途崩了也能人肉还原
            try:
                os.makedirs(TEMP, exist_ok=True)
                with open(os.path.join(TEMP, "策略.json.bak-before-os-test"), "w",
                          encoding="utf-8") as f:
                    f.write(orig)
            except Exception:
                pass
        # fix-1（C1）：先证「缺字段 → 整份退回默认」。旧实现会在这里错报 policy_src:file，
        # 所以这条既是新行为的锁，也是判 2 此后能成立的前提（否则 fixture 写全没有意义）。
        with open(POLICY, "w", encoding="utf-8") as f:
            json.dump(policy_fixture(omit="vision_mode"), f, ensure_ascii=False, indent=2)
        restart_service("policy-partial")
        cp, _, capsp = jget("/capabilities")
        if cp != 200:
            return fail("判2", "缺字段策略下 /capabilities 不通：code=%s %r" % (cp, capsp))
        missp = capsp.get("policy_missing_keys")
        mjp = ((capsp.get("policy") or {}).get("max_jobs") or {})
        if (capsp.get("policy_src") == "default" and missp == ["vision_mode"]
                and int(mjp.get("value") or -1) == 4 and mjp.get("source") == "default"):
            ok("判2c", "六字段缺 vision_mode → policy_src=default、missing_keys=['vision_mode']、"
                       "max_jobs=4(source=default)")
        else:
            fail("判2c", "缺一个字段没整份退回默认：policy_src=%r missing=%r max_jobs=%r source=%r"
                 % (capsp.get("policy_src"), missp, mjp.get("value"), mjp.get("source")))
        # 六字段齐全（只有 max_jobs 改成 2、forbid 写 false）→ 才该报 file
        with open(POLICY, "w", encoding="utf-8") as f:
            json.dump(policy_fixture(max_jobs=2, forbid=False), f, ensure_ascii=False, indent=2)
        restart_service("policy-max2")
    except Exception as e:
        return fail("判2", "重启失败：%r" % (e,))

    code, _, caps = jget("/capabilities")
    if code != 200:
        return fail("判2", "/capabilities 不通：code=%s %r" % (code, caps))
    pol = caps.get("policy") or {}
    mj = pol.get("max_jobs") or {}
    two_ok = (int(mj.get("value") or -1) == 2 and mj.get("source") == "file"
              and caps.get("policy_src") == "file"
              and not (caps.get("policy_missing_keys") or []))
    if not two_ok:
        fail("判2", "策略 max_jobs=2 没生效：value=%r source=%r policy_src=%r missing=%r"
             % (mj.get("value"), mj.get("source"), caps.get("policy_src"),
                caps.get("policy_missing_keys")))
    else:
        ok("判2a", "六字段齐全 + max_jobs:2 → policy.max_jobs value=2 source=file"
                   "（policy_src=file，missing_keys=[]）")
    fz = pol.get("forbid_zero_concurrency") or {}
    if fz.get("value") is True and fz.get("override_refused") is True:
        ok("判6", "forbid_zero_concurrency 仍 true 且 override_refused=true")
    else:
        fail("判6", "forbid_zero_concurrency 没拒绝覆盖：%r" % (fz,))

    ids, err = hold_jobs(2)
    if err:
        return fail("判2", err)
    # 等两个都真跑起来
    t0, running = time.time(), 0
    while time.time() - t0 < 25:
        _, _, h = jget("/health", with_token=False)
        running = int((h or {}).get("tasks") or 0)
        if running >= 2:
            break
        time.sleep(0.5)
    if running < 2:
        for tid in ids:
            http("/job/%s/signal" % tid, method="POST", body={"signal": "kill"})
        return fail("判2", "两个占位任务没能同时跑起来（tasks=%d），并发满的条件不成立" % running)

    code3, hd3, d3 = jget("/job", method="POST",
                          body={"steps": [{"wait": 1.0}], "owner": "test_os_20261209",
                                "name": "third"})
    verdict = "?"
    if code3 == 409:
        verdict = "拒"
        if d3.get("queued") is False and str(d3.get("why") or "") == "max_jobs":
            ok("判2b", "第 3 条 409，why=max_jobs，queued=false（落 failed，不留 pending）；Retry-After=%r"
               % hd3.get("retry-after"))
        else:
            fail("判2b", "409 但回执不合口径：%r" % d3)
    else:
        fail("判2b", "第 3 条没被拒：code=%s %r" % (code3, d3))

    # 收口占位任务
    killed = []
    for tid in ids:
        c, _, _ = http("/job/%s/signal" % tid, method="POST", body={"signal": "kill"})
        killed.append((tid, c))
    _, _, h2 = jget("/health", with_token=False)
    say("  占位任务收口：%r，此刻 tasks=%r" % (killed, (h2 or {}).get("tasks")))
    return {"verdict": verdict, "third": d3, "retry_after": hd3.get("retry-after"),
            "policy": {k: pol.get(k) for k in ("max_jobs", "forbid_zero_concurrency")}}


# ------------------------------------------------------------------ 判 3
def case3():
    say("[判3] 删策略 → 重启 → policy_src:default / max_jobs=4 / 服务可用")
    hold = POLICY + ".testhold"
    try:
        if os.path.isfile(hold):
            os.remove(hold)
        if os.path.isfile(POLICY):
            shutil.move(POLICY, hold)
        restart_service("policy-missing")
    except Exception as e:
        return fail("判3", "重启失败：%r" % (e,))
    code, _, caps = jget("/capabilities")
    if code != 200:
        return fail("判3", "删策略后 /capabilities 不通：code=%s %r" % (code, caps))
    pol = caps.get("policy") or {}
    mj = pol.get("max_jobs") or {}
    if caps.get("policy_src") != "default":
        fail("判3", "policy_src=%r，期望 default" % caps.get("policy_src"))
    elif int(mj.get("value") or -1) != 4:
        fail("判3", "默认 max_jobs=%r，期望 4" % mj.get("value"))
    else:
        ok("判3a", "无策略文件 → policy_src=default，max_jobs=4（source=%r）" % mj.get("source"))
    code2, _, d2 = jget("/health", with_token=False)
    ok3 = code2 == 200 and isinstance(d2, dict)
    if ok3:
        ok("判3b", "服务可用：/health 200，pid=%s，uptime_s=%s" % (d2.get("pid"), d2.get("uptime_s")))
    else:
        fail("判3b", "/health 不可用：code=%s" % code2)
    # fix-1（M3）：证据落盘要能自证——policy_src / note / /health 结果都进 JSON，
    # 别让事后复核只能读源码猜断言条件。
    ev = {"default_value": mj.get("value"), "default_source": mj.get("source"),
          "policy_src": caps.get("policy_src"), "policy_note": caps.get("policy_note"),
          "missing_keys": caps.get("policy_missing_keys"),
          "health_code": code2, "health_pid": (d2 or {}).get("pid") if ok3 else None,
          "health_uptime_s": (d2 or {}).get("uptime_s") if ok3 else None}
    # 还原策略文件：按「判 2 之前的那份原文」写回（不是把改过的那份搬回来），再重启回 file
    try:
        if os.path.isfile(hold):
            os.remove(hold)
        if _ORIG_POLICY is None:
            if os.path.isfile(POLICY):
                os.remove(POLICY)
        else:
            with open(POLICY, "w", encoding="utf-8") as f:
                f.write(_ORIG_POLICY)
        restart_service("policy-restored")
        c3, _, caps3 = jget("/capabilities")
        want = None
        if _ORIG_POLICY:
            try:
                want = json.loads(_ORIG_POLICY).get("max_jobs")
            except Exception:
                want = None
        got = ((caps3.get("policy") or {}).get("max_jobs") or {}).get("value") if isinstance(caps3, dict) else None
        src3 = (caps3 or {}).get("policy_src")
        if _ORIG_POLICY is None:
            # 本轮开始前就没有策略文件（例：上一轮跑到判 3 就挂了）→「还原态」就是默认态，
            # 不该拿 file 去要求它，否则判 3 会以一条无关的 3c 失败收场。
            if c3 == 200 and src3 == "default" and got == 4:
                ok("判3c", "运行前无策略文件 → 还原即默认态：policy_src=default、max_jobs=4")
            else:
                fail("判3c", "运行前无策略文件，但重启后 policy_src=%r max_jobs=%r（期望 default/4）code=%s"
                     % (src3, got, c3))
        elif c3 == 200 and src3 == "file" and (want is None or got == want):
            ok("判3c", "策略文件按原文还原后 policy_src=file，max_jobs=%r（原文写的是 %r）" % (got, want))
        else:
            fail("判3c", "还原后状态不对：policy_src=%r max_jobs=%r（期望 %r）code=%s"
                 % (src3, got, want, c3))
        ev["restored"] = {"code": c3, "policy_src": src3, "max_jobs": got, "want": want}
    except Exception as e:
        fail("判3c", "还原/重启失败：%r" % (e,))
    return ev


def main():
    t0 = time.time()
    no_restart = "--no-restart" in sys.argv
    only_json = "--json" in sys.argv
    if only_json:
        global say
        say = lambda s: OUT.append(s)      # noqa: E731  -- 静默跑，只留最后一行 JSON
    say("=== _测试_os_20261209 开始 %s ===" % time.strftime("%Y-%m-%d %H:%M:%S"))
    pid, hd = service_pid()
    if not pid:
        say("服务没在跑（/health 不通）：%r" % (hd,))
        res = {"pass": False, "why": "服务没在跑，先起 8811", "cases": FAILS}
        print(json.dumps(res, ensure_ascii=False))
        return 2
    say("目标服务 pid=%d，version=%r" % (pid, hd.get("version")))

    R = {}
    try:
        R["case1"] = case1()
    except Exception as e:
        fail("判1", "异常：%r" % (e,))
    try:
        R["case4"] = case4()
    except Exception as e:
        fail("判4", "异常：%r" % (e,))
    try:
        R["case5"] = case5()
    except Exception as e:
        fail("判5", "异常：%r" % (e,))
    if no_restart:
        say("（--no-restart：跳过判2/判3/判6）")
    else:
        try:
            R["case2_6"] = case2_6()
        except Exception as e:
            fail("判2", "异常：%r" % (e,))
        try:
            R["case3"] = case3()
        except Exception as e:
            fail("判3", "异常：%r" % (e,))

    code, _, caps = jget("/capabilities")
    final_ok = (code == 200)
    if not final_ok:
        fail("收尾", "结束时 /capabilities 不通：code=%s" % code)
    res = {"pass": not FAILS, "fails": FAILS, "cases": {k: v for k, v in R.items()},
           "final_service_ok": final_ok, "elapsed_s": round(time.time() - t0, 1),
           "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    p = os.path.join(TEMP, "os_test_%s.json" % time.strftime("%Y%m%d-%H%M%S"))
    with open(p, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    say("=== 结果：%s（%.1fs）===" % ("全过" if res["pass"] else "有 FAIL %d 条" % len(FAILS),
                                    res["elapsed_s"]))
    say("明细 JSON: %s" % p)
    # 2026-12-09（收尾）：回归.py 的判据是「从 stdout 里找一行行首 `{` 的完整 JSON，认 ok 键」。
    # 不打这行，回归会把本脚本判成 failed（23:05 那轮就是这样：明细里 pass:true、回归却报 failed）。
    print(json.dumps({"ok": bool(res["pass"]), "pass": bool(res["pass"]), "fails": FAILS,
                      "elapsed_s": res["elapsed_s"], "detail_json": p}, ensure_ascii=False))
    if only_json:
        print(json.dumps(res, ensure_ascii=False))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
