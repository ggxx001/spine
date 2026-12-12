# 用途：任务对象 / 断点续跑验收（2026-12-07）。六段，可分开跑，原始结果落节点 temp/accept-<stage>.json
# 用法:
#   python _测试_任务断点_20261207.py --stage perf    # A+E：3 遍 20 步任务，逐行 WM_GETTEXT 比对，p95 对比
#   python _测试_任务断点_20261207.py --stage break   # B：第 11 步前杀服务→重启→resume，前 10 步不重放
#   python _测试_任务断点_20261207.py --stage danger  # C：危险词续跑→human_required 且未执行
#   python _测试_任务断点_20261207.py --stage assert  # D：expect_change 不成立→failed + assertion_failed
#   python _测试_任务断点_20261207.py --stage idem    # F：同一 task 重复 resume → 无待跑步、行数不变
# 判据全部用外部读数：EDIT 文本走 WM_GETTEXT(0x000D)，进度走 progress.jsonl，不信回执自证。
import ctypes, json, os, subprocess, sys, time, importlib.util

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
BASE = r"D:\嘎嘎大鱼"
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
TEMP = os.path.dirname(os.path.abspath(__file__))
NO_WIN = 0x08000000

# 2026-12-07（fix3 B）：本脚本自己拉起的 pwsh/python 子进程一律不露脸——
# CREATE_NO_WINDOW 之外再叠 STARTUPINFO(SW_HIDE)，别自己制造「抢前台」的源头。
_SI_CACHE = []


def NO_SI():
    if _SI_CACHE:
        return _SI_CACHE[0]
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        _SI_CACHE.append(si)
        return si
    except Exception:
        _SI_CACHE.append(None)
        return None

SVC = "http://127.0.0.1:8811"
sys.path.insert(0, HERE)
import 本地鉴权  # noqa: F401  自动给 :8811 请求加 token
import urllib.request, urllib.error

LONG = "任务断点续跑" * 16
HARD_STEPS = 40          # 会动键鼠的循环硬上限：步数
HARD_SECONDS = 900.0     # 会动键鼠的循环硬上限：总秒数


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def jprint(o):
    print(json.dumps(o, ensure_ascii=False), flush=True)


# ---------------- 服务 ----------------
def http(path, body=None, timeout=60):
    url = SVC + path
    if body is None:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
    else:
        req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as f:
            return int(getattr(f, "status", 200) or 200), json.loads(f.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return int(e.code), json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return int(e.code), {"ok": False, "error": "HTTP %s" % e.code}
    except Exception as e:
        return 0, {"ok": False, "error": str(e)}


def svc_pid():
    r = subprocess.run(["pwsh", "-NoProfile", "-Command",
                        "(Get-NetTCPConnection -LocalPort 8811 -State Listen -ErrorAction SilentlyContinue)"
                        ".OwningProcess | Select-Object -First 1"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WIN, startupinfo=NO_SI())
    s = (r.stdout or "").strip().splitlines()
    s = s[0].strip() if s else ""
    return int(s) if s.isdigit() else 0


def runner_procs(tid):
    """任务体的进程：服务拉起的 python 序列.py --task <tid>。
    返回 [{pid, cmd}]——报告里要能证明「杀掉的是谁」，不能只报个数；
    cmd 截前 120 字，也顺便看清有没有把靶窗（记事本靶窗.py）误算进来。"""
    r = subprocess.run(["pwsh", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*"
                        + tid + "*' -and $_.CommandLine -like '*--task*' -and $_.CommandLine -notlike '*记事本靶窗*' } | "
                        "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WIN, startupinfo=NO_SI())
    out = []
    for ln in (r.stdout or "").splitlines():
        ln = ln.strip()
        if not ln or "\t" not in ln:
            continue
        pid_s, cmd = ln.split("\t", 1)
        if pid_s.strip().isdigit():
            out.append({"pid": int(pid_s.strip()), "cmd": cmd[:120]})
    return out


def runner_pids(tid):
    return [x["pid"] for x in runner_procs(tid)]


def runner_kill(tid):
    procs = runner_procs(tid)
    for x in procs:
        subprocess.run(["pwsh", "-NoProfile", "-Command", "Stop-Process -Id %d -Force" % x["pid"]],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WIN, startupinfo=NO_SI())
    return procs


def svc_kill():
    pid = svc_pid()
    if not pid:
        return {"killed": False, "why": "8811 没有监听"}
    subprocess.run(["pwsh", "-NoProfile", "-Command", "Stop-Process -Id %d -Force" % pid],
                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WIN, startupinfo=NO_SI())
    t0 = time.time()
    while time.time() - t0 < 15:
        if svc_pid() == 0:
            return {"killed": True, "pid": pid, "after_s": round(time.time() - t0, 1)}
        time.sleep(0.2)
    return {"killed": False, "pid": pid, "why": "15s 内端口没释放"}


def svc_restart():
    r = subprocess.run(["pwsh", "-NoProfile", "-STA", "-File",
                        os.path.join(HERE, "反射服务-重启.ps1")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WIN, startupinfo=NO_SI())
    blob = ((r.stdout or "") + (r.stderr or "")).strip()
    t0 = time.time()
    while time.time() - t0 < 40:
        c, h = http("/health", timeout=5)
        if c == 200 and h.get("ok"):
            return {"ok": True, "rc": r.returncode, "blob": blob[-300:], "health": h,
                    "after_s": round(time.time() - t0, 1), "pid": svc_pid()}
        time.sleep(0.5)
    return {"ok": False, "rc": r.returncode, "blob": blob[-500:]}


# ---------------- 闸门 ----------------
def gate_probe():
    out = subprocess.run(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "动作.ps1"),
                          "-Action", "probe"], capture_output=True, text=True, encoding="utf-8",
                         errors="replace", creationflags=NO_WIN, startupinfo=NO_SI())
    blob = (out.stdout or "") + (out.stderr or "")
    for ln in blob.splitlines():
        if "gate ok=" in ln:
            return ("True" in ln.split("gate ok=", 1)[1]), ln.strip()
    return False, blob.strip()[-200:]


def wait_gate(max_wait=120.0):
    t0 = time.time()
    while True:
        ok, why = gate_probe()
        if ok:
            return True, why
        if time.time() - t0 >= max_wait:
            return False, why
        time.sleep(2.0)


# ---------------- 靶窗 ----------------
def start_bench(tag, geom):
    title_file = "bench_%s.txt" % tag
    p = subprocess.Popen([PY, os.path.join(BASE, "评测", "记事本靶窗.py"),
                          "--file", os.path.join("评测", "_run", title_file),
                          "--geom", geom, "--pos", "900,60,760,700"],
                         cwd=BASE, creationflags=NO_WIN,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    t0 = time.time()
    while time.time() - t0 < 20:
        if os.path.exists(geom):
            try:
                g = json.load(open(geom, encoding="utf-8"))
                if g.get("lines") and g.get("edit_rect"):
                    return p, g
            except Exception:
                pass
        time.sleep(0.2)
    raise SystemExit("靶窗 geom 未生成")


def close_bench(p, hwnd):
    u = ctypes.windll.user32
    u.PostMessageW(ctypes.c_void_p(int(hwnd)), 0x0010, 0, 0)   # WM_CLOSE，只对它自己
    try:
        p.wait(timeout=5)
    except Exception:
        p.kill()


def read_edit(edit_hwnd):
    """WM_GETTEXT(0x000D) 外部读 EDIT 全文——不看回执。"""
    u = ctypes.windll.user32
    n = int(u.SendMessageW(ctypes.c_void_p(int(edit_hwnd)), 0x000E, 0, 0))  # WM_GETTEXTLENGTH
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 2)
    u.SendMessageW(ctypes.c_void_p(int(edit_hwnd)), 0x000D, n + 1, buf)
    return buf.value


def _rel(pt, rect):
    l, t, w, h = rect
    return [round((pt[0] - l) / float(w), 6), round((pt[1] - t) / float(h), 6)]


def build_steps(g, title):
    """20 步。每步都带 expect（内容级）：expect 的文本必须真的出现在窗口里，
    「画面变了」这类粗判（expect_change）只当附加条件——done 由内容断言把关。"""
    rect = g["window_rect"]
    steps = []
    for i in range(4):
        ln = g["lines"][i]
        tag = "L%d," % (i + 1)
        pre = tag + ln["text"]          # 打完前缀后这一行应读成 "L1,第一行 …"
        steps.append({"click_rel": _rel(ln["start"], rect), "window": title,
                      "expect": {"window": title, "text": ln["text"]}})
        steps.append({"type": tag, "window": title,
                      "expect": {"window": title, "text": pre}})
        steps.append({"click_rel": _rel(ln["mid"], rect), "window": title,
                      "expect": {"window": title, "text": pre}})
        steps.append({"click_rel": _rel(ln["start"], rect), "window": title,
                      "expect": {"window": title, "text": pre}})
    ln5 = g["lines"][4]
    er = g["edit_rect"]
    end_pt = (er[0] + er[2] - 30, ln5["start"][1])
    pre5 = "L5," + ln5["text"]
    steps.append({"click_rel": _rel(ln5["start"], rect), "window": title,
                  "expect": {"window": title, "text": ln5["text"]}})
    steps.append({"type": "L5,", "window": title,
                  "expect": {"window": title, "text": pre5}})
    steps.append({"click_rel": _rel(end_pt, rect), "window": title,
                  "expect": {"window": title, "text": pre5}})
    steps.append({"type": LONG, "window": title, "expect_change": True,
                  "expect": {"window": title, "text": [pre5, LONG]}})
    return steps


def expected_lines(g):
    out = ["L%d,%s" % (i + 1, g["lines"][i]["text"]) for i in range(4)]
    out.append("L5," + g["lines"][4]["text"] + LONG)
    return out


def edit_lines(edit_hwnd):
    return read_edit(edit_hwnd).replace("\r\n", "\n").split("\n")


def p95(vals):
    v = sorted(vals)
    if not v:
        return None
    k = max(0, int(-(-0.95 * len(v) // 1)) - 1)
    return v[min(k, len(v) - 1)]


# ---------------- 任务工具 ----------------
def prog_lines(tid):
    p = os.path.join(BASE, "运行", "任务", tid, "progress.jsonl")
    if not os.path.exists(p):
        return []
    out = []
    for ln in open(p, encoding="utf-8"):
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
    return out


def wait_state(tid, want, timeout=600.0, progress_hook=None, min_version=0):
    """等状态落到 want 里。min_version 用来吃掉竞态：resume 刚提交时旧状态（failed/interrupted）
    还没翻页，只按名字判会立刻返回旧结论——要求 version 至少推进一次才算新状态。"""
    t0 = time.time()
    last = {}
    while time.time() - t0 < timeout:
        c, r = http("/job/" + tid, timeout=20)
        last = r if isinstance(r, dict) else {}
        if progress_hook:
            progress_hook(r)
        if last.get("state") in want and int(last.get("version") or 0) > int(min_version or 0):
            return last
        time.sleep(float(os.environ.get("SW_POLL_S") or 2.0))
    return last


def summarize(tid):
    c, r = http("/job/" + tid, timeout=20)
    return r


# ---------------- 段：perf（A 的读数取自 run1，E 取三遍 p95） ----------------
def stage_perf(runs=3):
    ok, why = wait_gate(120.0)
    jprint({"stage": "perf", "gate": ok, "why": why})
    if not ok:
        return 3, {"ok": False, "why": "gate rc=3: " + why}
    out = {"stage": "perf", "runs": [], "gate": why}
    t_hard = time.time()
    for k in range(runs):
        if k >= HARD_STEPS or time.time() - t_hard > HARD_SECONDS:
            break
        rec = {}
        for attempt in (1, 2, 3):
            stamp = time.strftime("%Y%m%d-%H%M%S") + "-p%d-a%d" % (k + 1, attempt)
            geom = os.path.join(TEMP, "bench_geom_%s.json" % stamp)
            p, g = start_bench(stamp, geom)
            try:
                steps = build_steps(g, g["title"])
                tid = "t-perf-%s" % stamp
                c, r = http("/job", {"steps": steps, "task_id": tid, "name": "perf20"}, timeout=30)
                if not r.get("ok"):
                    rec = {"run": k + 1, "attempt": attempt, "submit_fail": r}
                else:
                    t0 = time.time()
                    st = wait_state(tid, {"done", "failed", "paused"}, timeout=600.0)
                    rows = prog_lines(tid)
                    text_lines = edit_lines(g["edit_hwnd"])
                    exp = expected_lines(g)
                    rec = {
                        "run": k + 1, "attempt": attempt, "task_id": tid, "state": st.get("state"),
                        "wall_ms": int((time.time() - t0) * 1000),
                        "progress_rows": len(rows),
                        "progress_done": sum(1 for x in rows if x.get("status") == "done"),
                        "ms": [x.get("ms") for x in rows],
                        "p95_ms": p95([x.get("ms") or 0 for x in rows]),
                        "receipt_all_rows": all(isinstance(x.get("receipt"), dict) and x["receipt"] for x in rows),
                        "verified": [x.get("verified") for x in rows],
                        "all_rows_verified": all(x.get("verified") is True for x in rows),
                        "gate_fields": [x.get("gate") for x in rows],
                        "edit_lines": text_lines, "expected_lines": exp,
                        "text_match": text_lines[:5] == exp,
                        "bail_why": next((x.get("receipt", {}).get("why") for x in rows if x.get("status") != "done"), ""),
                        "rows_snapshot": rows,
                    }
            finally:
                close_bench(p, g["hwnd"])
            jprint({k2: v for k2, v in rec.items() if k2 != "rows_snapshot"})
            if rec.get("state") == "done":
                break
            if "前台不是目标窗口" not in str(rec.get("bail_why") or ""):
                break
            jprint({"stage": "perf", "retry": attempt, "why": "前台被抢（本测试自身的工具调用抢了焦点），靶窗级重试"})
            time.sleep(1.0)
        out["runs"].append(rec)
    all_ms = [m for r in out["runs"] for m in (r.get("ms") or []) if isinstance(m, int)]
    out["samples"] = len(all_ms)
    out["p95_all_ms"] = p95(all_ms)
    out["p95_per_run"] = [r.get("p95_ms") for r in out["runs"]]
    out["all_done"] = all(r.get("state") == "done" for r in out["runs"]) and len(out["runs"]) == runs
    out["all_20_rows"] = all(r.get("progress_rows") == 20 for r in out["runs"])
    out["all_text_match"] = all(r.get("text_match") for r in out["runs"])
    out["all_rows_verified"] = all(r.get("all_rows_verified") for r in out["runs"])
    out["per_run_verified"] = [(r.get("run"), sum(1 for v in (r.get("verified") or []) if v is True),
                                len(r.get("verified") or [])) for r in out["runs"]]
    return 0, out


# ---------------- 段：break（第 11 步前杀服务） ----------------
def stage_nomode(runs=2):
    """对照段：同一台机器、同一份 20 步，走**无任务模式**（序列.py 直接吃 steps.json，不建 task）。
    用来把「今天的机器状态」从「任务对象的开销」里剥出来——baseline 是 08:37 测的，机器负载不同。
    """
    ok, why = wait_gate(120.0)
    jprint({"stage": "nomode", "gate": ok, "why": why})
    if not ok:
        return 3, {"ok": False, "why": "gate rc=3: " + why}
    out = {"stage": "nomode", "runs": [], "gate": why}
    for k in range(runs):
        rec = {}
        for attempt in (1, 2, 3):
            stamp = time.strftime("%Y%m%d-%H%M%S") + "-n%d-a%d" % (k + 1, attempt)
            geom = os.path.join(TEMP, "bench_geom_%s.json" % stamp)
            p, g = start_bench(stamp, geom)
            try:
                steps = build_steps(g, g["title"])
                sf = os.path.join(TEMP, "steps_nomode_%s.json" % stamp)
                with open(sf, "w", encoding="utf-8") as f:
                    json.dump(steps, f, ensure_ascii=False)
                t0 = time.time()
                proc = subprocess.run([sys.executable, os.path.join(HERE, "序列.py"), sf],
                                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      timeout=600,
                                      creationflags=NO_WIN, startupinfo=NO_SI())
                ms, bail = [], ""
                for ln in (proc.stdout or "").splitlines():
                    ln = ln.strip()
                    if ln.startswith("{") and '"ms"' in ln:
                        try:
                            d = json.loads(ln)
                        except Exception:
                            continue
                        if isinstance(d.get("ms"), int):
                            ms.append(d["ms"])
                            if d.get("ok") is False and not bail:
                                bail = str(d.get("why") or d.get("note") or "")
                rec = {"run": k + 1, "attempt": attempt, "rc": proc.returncode,
                       "wall_ms": int((time.time() - t0) * 1000), "rows": len(ms), "ms": ms,
                       "p95_ms": p95(ms), "bail_why": bail,
                       "stdout_tail": (proc.stdout or "")[-400:], "stderr_tail": (proc.stderr or "")[-400:],
                       "text_match": edit_lines(g["edit_hwnd"])[:5] == expected_lines(g),
                       "expect_declared": sum(1 for st in steps if isinstance(st.get("expect"), dict))}
            finally:
                close_bench(p, g["hwnd"])
            jprint(rec)
            if rec.get("rows") == 20:
                break
            if "前台不是目标窗口" not in str(rec.get("bail_why") or ""):
                break
            time.sleep(1.0)
        out["runs"].append(rec)
    all_ms = [m for r in out["runs"] for m in (r.get("ms") or [])]
    out["samples"] = len(all_ms)
    out["p95_all_ms"] = p95(all_ms)
    out["p95_per_run"] = [r.get("p95_ms") for r in out["runs"]]
    return 0, out


def stage_break(before=11):
    ok, why = wait_gate(120.0)
    jprint({"stage": "break", "gate": ok, "why": why})
    if not ok:
        return 3, {"ok": False, "why": "gate rc=3: " + why}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    geom = os.path.join(TEMP, "bench_geom_break_%s.json" % stamp)
    p, g = start_bench(stamp, geom)
    out = {"stage": "break", "gate": why, "before": before}
    tid = "t-break-%s" % stamp
    try:
        steps = build_steps(g, g["title"])
        c, r = http("/job", {"steps": steps, "task_id": tid, "name": "break20"}, timeout=30)
        out["submit"] = r
        if not r.get("ok"):
            return 1, out
        # 等到第 before-1 步落 done 就杀（步骤 ≈5s，窗口足够）
        t0 = time.time()
        killed_at = None
        while time.time() - t0 < 300:
            rows = prog_lines(tid)
            done_n = sum(1 for x in rows if x.get("status") == "done")
            if done_n >= before - 1:
                killed_at = {"rows": len(rows), "done": done_n, "s": round(time.time() - t0, 1)}
                out["runner_killed"] = runner_kill(tid)
                out["kill"] = svc_kill()
                break
            time.sleep(0.05)
        out["killed_at"] = killed_at
        if not killed_at or not out.get("kill", {}).get("killed"):
            return 1, out
        rows_before = prog_lines(tid)
        out["rows_after_kill"] = len(rows_before)
        out["done_after_kill"] = sum(1 for x in rows_before if x.get("status") == "done")
        out["bench_alive_after_kill"] = bool(ctypes.windll.user32.IsWindow(int(g["hwnd"])))
        if not out["bench_alive_after_kill"]:
            out["why_fail"] = "靶窗在断点那一刻已消失，续跑没东西可点——本段结论作废"
            return 1, out
        out["restart"] = svc_restart()
        if not out["restart"].get("ok"):
            return 1, out
        st0 = summarize(tid)
        out["state_before_resume"] = st0.get("state")
        ver0 = int(st0.get("version") or 0)
        c, rr = http("/job/%s/resume" % tid, {}, timeout=30)
        out["resume"] = rr
        if not rr.get("ok"):
            return 1, out
        st = wait_state(tid, {"done", "failed", "paused"}, timeout=600.0, min_version=ver0)
        rows = prog_lines(tid)
        cnt = {}
        for x in rows:
            cnt[int(x.get("i"))] = cnt.get(int(x.get("i")), 0) + 1
        out.update({
            "final_state": st.get("state"),
            "rows": len(rows),
            "per_step_counts": {str(k): v for k, v in sorted(cnt.items())},
            "first10_single": all(cnt.get(i) == 1 for i in range(1, before)),
            "resume_from_step": rr.get("from_step"), "resume_skipped": rr.get("skipped"),
            "edit_lines": edit_lines(g["edit_hwnd"]), "expected_lines": expected_lines(g),
            "text_match": edit_lines(g["edit_hwnd"])[:5] == expected_lines(g),
            "rows_snapshot": rows,
        })
    finally:
        close_bench(p, g["hwnd"])
    out["pass"] = (out.get("final_state") == "done" and out.get("rows") == 20
                   and out.get("first10_single") and out.get("resume_from_step") == before
                   and out.get("text_match"))
    jprint({k: v for k, v in out.items() if k != "rows_snapshot"})
    return (0 if out.get("pass") else 1), out


# ---------------- 段：danger（续跑路径危险步交人，不执行） ----------------
def stage_danger():
    ok, why = wait_gate(120.0)
    jprint({"stage": "danger", "gate": ok, "why": why})
    if not ok:
        return 3, {"ok": False, "why": "gate rc=3: " + why}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    geom = os.path.join(TEMP, "bench_geom_danger_%s.json" % stamp)
    p, g = start_bench(stamp, geom)
    out = {"stage": "danger", "gate": why}
    tid = "t-danger-%s" % stamp
    try:
        rect = g["window_rect"]
        ln1, ln2 = g["lines"][0], g["lines"][1]
        steps = [
            {"click_rel": _rel(ln1["start"], rect), "window": g["title"]},
            {"type": "DK,", "window": g["title"]},
            {"type": "登录", "window": g["title"]},           # 危险步：续跑路径不许执行
            {"type": "ZZZ", "window": g["title"]},
        ]
        c, r = http("/job", {"steps": steps, "task_id": tid, "name": "danger4"}, timeout=30)
        out["submit"] = r
        if not r.get("ok"):
            return 1, out
        t0 = time.time()
        killed_at = None
        while time.time() - t0 < 180:
            rows = prog_lines(tid)
            if sum(1 for x in rows if x.get("status") == "done") >= 2:
                killed_at = {"rows": len(rows), "s": round(time.time() - t0, 1)}
                out["runner_pids"] = runner_kill(tid)
                out["kill"] = svc_kill()
                break
            time.sleep(0.05)
        out["killed_at"] = killed_at
        if not killed_at or not out.get("kill", {}).get("killed"):
            return 1, out
        out["text_after_kill"] = read_edit(g["edit_hwnd"])
        out["restart"] = svc_restart()
        if not out["restart"].get("ok"):
            return 1, out
        ver0 = int(summarize(tid).get("version") or 0)
        c, rr = http("/job/%s/resume" % tid, {}, timeout=30)
        out["resume"] = rr
        st = wait_state(tid, {"paused", "done", "failed"}, timeout=300.0, min_version=ver0)
        rows = prog_lines(tid)
        hr = [x for x in rows if x.get("status") == "human_required"]
        ta = read_edit(g["edit_hwnd"])
        out.update({
            "final_state": st.get("state"),
            "rows": len(rows),
            "human_required_rows": hr,
            "text_after": ta,
            "text_unchanged": ta == out.get("text_after_kill"),
            "danger_verb": hr[0].get("verb") if hr else "",
            "hr_cls": hr[0].get("cls") if hr else "",
            "hr_gate": hr[0].get("gate") if hr else "",
            "hr_why": hr[0].get("why") if hr else "",
            "rows_snapshot": rows,
        })
    finally:
        close_bench(p, g["hwnd"])
    out["pass"] = (out.get("final_state") == "paused" and len(out.get("human_required_rows") or []) == 1
                   and out.get("text_unchanged")
                   and out.get("hr_cls") == "permission_or_stop"
                   and out.get("hr_gate") == "human_required")
    jprint({k: v for k, v in out.items() if k != "rows_snapshot"})
    return (0 if out.get("pass") else 1), out


# ---------------- 段：assert（expect_change 不成立） ----------------
def stage_assert():
    ok, why = wait_gate(120.0)
    jprint({"stage": "assert", "gate": ok, "why": why})
    if not ok:
        return 3, {"ok": False, "why": "gate rc=3: " + why}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    geom = os.path.join(TEMP, "bench_geom_assert_%s.json" % stamp)
    p, g = start_bench(stamp, geom)
    out = {"stage": "assert", "gate": why}
    tid = "t-assert-%s" % stamp
    try:
        rect = g["window_rect"]
        ln1 = g["lines"][0]
        steps = [
            {"click_rel": _rel(ln1["start"], rect), "window": g["title"]},
            # 不动作、只等 1.5s：整屏不变 → expect_change 必不成立。
            # （原来写 type 1 个字，实测被 脊髓统 的 locate-before-type 规则先拦掉，
            #  归类是 unknown 不是 assertion_failed——那验的不是断言，是规则。）
            {"wait": 1.5, "expect_change": True, "window": g["title"]},
            {"type": "YYY", "window": g["title"]},
        ]
        c, r = http("/job", {"steps": steps, "task_id": tid, "name": "assert3"}, timeout=30)
        out["submit"] = r
        st = wait_state(tid, {"failed", "done", "paused"}, timeout=300.0)
        rows = prog_lines(tid)
        out.update({"final_state": st.get("state"), "rows": len(rows),
                    "cls": [x.get("cls") for x in rows],
                    "statuses": [x.get("status") for x in rows],
                    "rows_snapshot": rows, "detail": st})
    finally:
        close_bench(p, g["hwnd"])
    out["pass"] = (out.get("final_state") == "failed" and out.get("rows") == 2
                   and out.get("cls") and out["cls"][-1] == "assertion_failed")
    jprint({k: v for k, v in out.items() if k != "rows_snapshot"})
    return (0 if out.get("pass") else 1), out


# ---------------- 段：idem（重复 resume） ----------------
def stage_idem(tid=""):
    if not tid:
        c, r = http("/jobs?limit=50", timeout=20)
        jobs = r.get("jobs") or []
        # 「done 且 20 步」用 total/steps_n 判，/jobs 行里没有 steps 这个键
        done = [j for j in jobs if j.get("state") == "done"
                and (j.get("total") or j.get("steps_n") or 0) == 20]
        if not done:
            return 1, {"ok": False, "why": "找不到一个 done 的 20 步任务（先跑 perf 或 break 段）"}
        tid = done[-1].get("task_id")
    n0 = len(prog_lines(tid))
    c1, r1 = http("/job/%s/resume" % tid, {}, timeout=30)
    time.sleep(1.0)
    n1 = len(prog_lines(tid))
    c2, r2 = http("/job/%s/resume" % tid, {}, timeout=30)
    time.sleep(1.0)
    n2 = len(prog_lines(tid))
    out = {"stage": "idem", "task_id": tid, "rows_before": n0, "rows_after_1": n1, "rows_after_2": n2,
           "resume1": r1, "resume2": r2}
    out["pass"] = (bool(r1.get("no_pending")) and bool(r2.get("no_pending"))
                   and n0 == n1 == n2)
    jprint(out)
    return (0 if out["pass"] else 1), out


def main():
    stage = arg("--stage", "")
    tid = arg("--task", "")
    fn = {"perf": stage_perf, "nomode": (lambda: stage_nomode(int(arg("--runs", "2") or 2))),
          "break": stage_break, "danger": stage_danger,
          "assert": stage_assert, "idem": (lambda: stage_idem(tid))}.get(stage)
    if not fn:
        # 2026-12-07：默认档（不带 --stage）不跑。这套要真键鼠 + 活靶窗，回归.py 一条命令
        # 跑不了六个阶段；按既有约定自报空跑（rc=0 + 字符串型 skip），让回归记 SKIP 而不是
        # 记成「代码坏了」。要跑就带 --stage <阶段>。
        jprint({"pass": 1, "total": 1,
                "skip": "任务断点验收要给 --stage perf|nomode|break|danger|assert|idem，"
                        "且要活靶窗（评测\\记事本靶窗.py）；默认档什么都不做"})
        return 0
    rc, out = fn()
    p = os.path.join(TEMP, "accept-%s.json" % stage)
    out["rc"] = rc
    out["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    jprint({"stage": stage, "rc": rc, "pass": out.get("pass"), "out": p})
    return rc


if __name__ == "__main__":
    sys.exit(main())

