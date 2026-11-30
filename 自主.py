# 自主.py —— 不需要中介的闭环：给一个目标，自己「看→判→动→验」，失败重试，超限停手
# 用法: python 自主.py <目标> [--tries 3]
# 目标: close_dialog（关弹窗） / ensure_edge（确保 9222 在） / show_ready（体检一下别动手）
import sys, os, json, time, subprocess

# ==== DPI 感知（2026-11-20 知鱼知乐补）：保证坐标与截图同坐标系 ====
try:
    import ctypes as _dpi_ct
    try:
        _dpi_ct.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        _dpi_ct.windll.user32.SetProcessDPIAware()
except Exception:
    pass
# ==== DPI 结束 ====
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe"
NO_WIN = 0x08000000
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

def log(m): print(m, flush=True)

def run(*args, timeout=120):
    return subprocess.run([PY] + [os.path.join(HERE, a) if a.endswith(".py") else a for a in args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=ENV, creationflags=NO_WIN, timeout=timeout)

def see():
    """看一眼：几何候选 + 有没有弹窗"""
    out = subprocess.run([PY, os.path.join(HERE, "启发.py"), _cap()], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=ENV, creationflags=NO_WIN, timeout=120)
    try: return json.loads((out.stdout or "").strip().splitlines()[-1])
    except Exception: return {}

def _cap():
    p = os.path.join(HERE, "_auto_cap.png")
    code = "from PIL import ImageGrab; ImageGrab.grab(all_screens=True).save(r'%s')" % p
    subprocess.run([PY, "-c", code], capture_output=True, env=ENV, creationflags=NO_WIN, timeout=60)
    return p

def do_action(*a):
    out = subprocess.run(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "动作.ps1")] + list(a),
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env=ENV, creationflags=NO_WIN, timeout=120)
    return out.returncode == 0, ((out.stdout or "") + (out.stderr or "")).strip()[-160:]

def call_handeye(*a):
    return run("手眼.py", *a, timeout=180)

# ---- 目标实现 ----
def goal_show_ready():
    info = see()
    ok = bool(info)
    return ok, "屏幕 %s，input_box %s，overlay %s" % (info.get("size"), len(info.get("input_box") or []), bool(info.get("overlay")))

def goal_close_dialog():
    info = see()
    if not info.get("overlay"):
        return True, "没有弹窗，不动手"
    out = call_handeye("click-kind", "close_btn")
    log("  点关闭钮 rc=%d %s" % (out.returncode, (out.stdout or "").strip()[-80:]))
    if out.returncode != 0:
        ok, msg = do_action("-Action", "key", "-Keys", "{ESC}")
        log("  退回 ESC rc=%s" % ok)
    time.sleep(1.2)
    after = see()
    return (not after.get("overlay")), "关闭后 overlay=%s" % bool(after.get("overlay"))

def goal_ensure_edge():
    try:
        import urllib.request
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=3).read()
        return True, "9222 已经在跑"
    except Exception:
        pass
    out = subprocess.run(["pwsh", "-NoProfile", "-File", os.path.join(HERE, "Edge-启动.ps1")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env=ENV, creationflags=NO_WIN, timeout=180)
    ok = "9222" in ((out.stdout or "") + (out.stderr or ""))
    return ok, (out.stdout or "").strip()[-100:]

def goal_focus_input():
    out = call_handeye("click-kind", "input_box")
    ok = out.returncode == 0
    return ok, (out.stdout or "").strip()[-100:]

def goal_scroll_bottom():
    ok, msg = do_action("-Action", "scroll", "-Direction", "down", "-Amount", "10")
    time.sleep(0.8)
    return ok, msg

def goal_wait_stable():
    out = call_handeye("stable")
    ok = "true" in (out.stdout or "").lower()
    return ok, (out.stdout or "").strip()[-80:]

def goal_self_check():
    out = subprocess.run(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "就绪检查.ps1")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env=ENV, creationflags=NO_WIN, timeout=180)
    blob = (out.stdout or "") + (out.stderr or "")
    fails = blob.count("[fail]")
    return (fails == 0), "%d 项失败" % fails

def goal_cleanup_edge():
    out = subprocess.run(["pwsh", "-NoProfile", "-File", os.path.join(HERE, "Edge-关闭.ps1")],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env=ENV, creationflags=NO_WIN, timeout=120)
    ok = out.returncode == 0
    return ok, (out.stdout or "").strip()[-80:]

def goal_focus_window():
    """聚焦窗口：用 _ui.ps1 的 Find-Window + Focus-Window（按标题/类名）"""
    title = os.environ.get("REFLEX_WINDOW", "钉钉")
    ps = '. "$env:RFL_UI"; $h = Find-Window -titleExact "%s" -classLike $null; if (-not $h) { "NO"; exit 1 }; if (Focus-Window $h) { "OK" } else { "FOCUS_FAIL"; exit 1 }' % title
    env = dict(ENV, RFL_UI=os.path.join(HERE, "_ui.ps1"))
    out = subprocess.run(["pwsh", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=env, creationflags=NO_WIN, timeout=60)
    blob = (out.stdout or "") + (out.stderr or "")
    return ("OK" in blob), ("%s -> %s" % (title, blob.strip()[-60:]))

def goal_maximize_active():
    ps = "Add-Type -Namespace M -Name W -MemberDefinition '[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow(); [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr h,int c);'; $h=[M.W]::GetForegroundWindow(); [void][M.W]::ShowWindow($h,3); 'MAX'"
    out = subprocess.run(["pwsh", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=ENV, creationflags=NO_WIN, timeout=60)
    return ("MAX" in (out.stdout or "")), "最大化前台窗口"

def goal_snapshot():
    p = os.path.abspath(os.path.join(HERE, "..", "..", "训练", "ui-detect", "shots", "_手眼", "snap_" + time.strftime("%H%M%S") + ".png"))
    code = "from PIL import ImageGrab; ImageGrab.grab(all_screens=True).save(r'%s')" % p
    r0 = subprocess.run([PY, "-c", code], capture_output=True, env=ENV, creationflags=NO_WIN, timeout=60)
    return (r0.returncode == 0), os.path.basename(p)

def goal_probe():
    import glob as _g
    tag = os.environ.get("REFLEX_PROBE_TAG", "探针")
    out = subprocess.run([PY, os.path.join(HERE, "探针.py"), "--tag", tag, "--want", "30"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         env=ENV, creationflags=NO_WIN, timeout=300)
    blob = (out.stdout or "").strip()
    ok = '"ok": true' in blob
    return ok, blob[-120:]

GOALS = {
    "probe": goal_probe,
    "close_dialog": goal_close_dialog,
    "focus_window": goal_focus_window,
    "maximize_active": goal_maximize_active,
    "snapshot": goal_snapshot,
    "ensure_edge": goal_ensure_edge,
    "show_ready": goal_show_ready,
    "focus_input": goal_focus_input,
    "scroll_bottom": goal_scroll_bottom,
    "wait_stable": goal_wait_stable,
    "self_check": goal_self_check,
    "cleanup_edge": goal_cleanup_edge,
}

QUEUE = os.path.join(HERE, "目标清单.json")
DATA = os.path.join(BASE if 'BASE' in dir() else r"<WORKSPACE>", "训练", "ui-detect", "实验数据.jsonl")

AUTO_GOALS = [
    {"goal": "show_ready", "why": "自动补货：看清当前屏幕", "tries": 1},
    {"goal": "self_check", "why": "自动补货：四套界面就绪", "tries": 1},
    {"goal": "snapshot", "why": "自动补货：留一张底", "tries": 1},
]

def refill(items, keep_done=20):
    """队列空了就自己补货（这是「身体」自己的事，不等人给）。"""
    pending = [i for i in items if i.get("status") == "pending"]
    if pending: return items, 0
    # 老 done 只留最近 keep_done 条，别让文件无限长
    done = [i for i in items if i.get("status") == "done"]
    failed = [i for i in items if i.get("status") == "failed"]
    add = [dict(g, status="pending", at=None, note=None) for g in AUTO_GOALS]
    keep = failed[-10:] + done[-keep_done:]
    return keep + add, len(add)

def run_queue(limit=20):
    """队列模式：我给自己排的目标清单，逐条跑 pending，跑完改状态并记账。"""
    try:
        with open(QUEUE, encoding="utf-8") as f: q = json.load(f)
    except Exception:
        log("没有 目标清单.json"); return 2
    items = q.get("goals", [])
    items, added = refill(items)
    if added: log("队列空了，自动补货 %d 条" % added)
    done = 0
    for it in items:
        if done >= limit: break
        if it.get("status") != "pending": continue
        goal = it.get("goal")
        tries = int(it.get("tries", 2))
        if goal not in GOALS:
            it["status"] = "unknown"; it["note"] = "没有这个目标实现"; continue
        log("== 队列项：%s（%s）" % (goal, it.get("why", "")))
        ok = False
        for i in range(tries):
            ok, why = GOALS[goal]()
            log("   第 %d 次 %s %s" % (i + 1, "达成" if ok else "未达成", why))
            if ok: break
            time.sleep(0.8)
        it["status"] = "done" if ok else "failed"
        it["note"] = why
        it["at"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
        done += 1
        try:
            rec = {"ts": it["at"], "kind": "autonomy", "name": goal, "ok": bool(ok), "ms": 0, "extra": {"why": str(why)[:200]}}
            os.makedirs(os.path.dirname(DATA), exist_ok=True)
            with open(DATA, "a", encoding="utf-8") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception: pass
    q["goals"] = items
    try:
        with open(QUEUE, "w", encoding="utf-8") as f: json.dump(q, f, ensure_ascii=False, indent=1)
    except Exception: pass
    okn = sum(1 for i in items if i.get("status") == "done")
    log("队列结束：done=%d failed=%d 待做=%d" % (okn, sum(1 for i in items if i.get("status") == "failed"), sum(1 for i in items if i.get("status") == "pending")))
    return 0

def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--queue":
        return run_queue()
    if len(sys.argv) < 2 or sys.argv[1] not in GOALS:
        print("用法: 自主.py <%s> [--tries N]" % "|".join(GOALS)); return 2
    goal = sys.argv[1]
    tries = int(sys.argv[sys.argv.index("--tries") + 1]) if "--tries" in sys.argv else 3
    log("目标 %s，最多 %d 次" % (goal, tries))
    for i in range(1, tries + 1):
        ok, why = GOALS[goal]()
        log("  第 %d 次：%s  %s" % (i, "达成" if ok else "未达成", why))
        if ok: return 0
        time.sleep(1.0)
    log("超限停手（%d 次都没成），不硬试" % tries)
    return 1

if __name__ == "__main__": sys.exit(main())