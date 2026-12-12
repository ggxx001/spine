# ---- 按需启停闸门（2026-12-09 她定：不需要时关闭，需要再打开）----
# 状态\观照.stop 存在就不干活，直接退出；删掉该文件即恢复。
import os as _os_gate, sys as _sys_gate
if _os_gate.path.exists(r"D:\嘎嘎大鱼\状态\观照.stop"):
    _sys_gate.exit(0)
# ---- 闸门结束 ----
# 自转.py —— 不需要模型的那半边：新窗口自动探测、定时出固化建议（0 token）
# 由看门拉起（pythonw，不弹窗）；日志 维护日志\自转.log
import os, sys, time, json, subprocess, ctypes
from ctypes import wintypes
BASE = r"D:\嘎嘎大鱼"
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
LOG = os.path.join(BASE, "维护日志", "自转.log")
STATE = os.path.join(BASE, "维护日志", "_自转状态.json")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000
user32 = ctypes.windll.user32

def log(m):
    line = time.strftime("%m-%d %H:%M:%S") + "  " + str(m)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f: f.write(line + "\n")
    except Exception: pass

def windows():
    """枚举可见有标题的顶层窗口 -> {title: pid}"""
    out = {}
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                t = buf.value.strip()
                if t and not t.startswith("tk"): out[t] = 0
        return True
    user32.EnumWindows(EnumProc(cb), 0)
    return out

def run(args, timeout=300):
    return subprocess.run([PY] + args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=ENV, creationflags=NO_WIN, timeout=timeout)

def load_state():
    try: return json.load(open(STATE, encoding="utf-8"))
    except Exception: return {"seen": [], "last_fix": 0}

def save_state(s):
    try: json.dump(s, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception: pass

MAXQ = 50          # 队列上限，防止狂写拖住机器
DEDUPE_SEC = 300   # 同类任务 5 分钟内只跑一次
QUEUE = os.path.join(HERE, "任务队列.jsonl")
DONE = os.path.join(HERE, "任务队列-已完成.jsonl")

def drain_queue():
    """任务队列：每行一个 JSON 任务，worker 逐条跑完移到已完成。写一行 = 一次委托，不用对话调用。"""
    if not os.path.exists(QUEUE): return 0
    try:
        lines = [l for l in open(QUEUE, encoding="utf-8").read().splitlines() if l.strip()]
    except Exception:
        return 0
    if not lines: return 0
    if len(lines) > MAXQ:
        log("队列超上限（%d>%d），只取前 %d 条" % (len(lines), MAXQ, MAXQ))
        lines = lines[:MAXQ]
    open(QUEUE, "w", encoding="utf-8").close()
    # 去重：读已完成的，5 分钟内同 (kind,name/verb) 不再跑
    recent = set()
    try:
        for l in open(DONE, encoding="utf-8").read().splitlines()[-200:]:
            r0 = json.loads(l)
            if time.time() - time.mktime(time.strptime(r0.get("at", "")[:19], "%Y-%m-%dT%H:%M:%S")) < DEDUPE_SEC:
                recent.add((r0.get("kind"), r0.get("name") or r0.get("verb")))
    except Exception: pass
    n = 0
    for line in lines:
        try: task = json.loads(line)
        except Exception: continue
        key = (task.get("kind"), task.get("name") or task.get("verb"))
        if key in recent:
            log("跳过重复任务 " + str(key)); continue
        kind = task.get("kind")
        t0 = time.time()
        ok = False; note = ""
        if kind == "arc":
            r = run([os.path.join(HERE, "弧.py"), task["name"]], 600)
            ok = r.returncode == 0; note = (r.stdout or "").strip()[-160:]
        elif kind == "seq":
            r = run([os.path.join(HERE, "序列.py"), task["path"]], 600)
            ok = r.returncode == 0; note = (r.stdout or "").strip()[-160:]
        elif kind == "verb":
            args = [os.path.join(HERE, "脊髓统.py"), task.get("verb", "status")]
            for k, v in (task.get("args") or {}).items():
                args += [k, str(v)]
            r = run(args, 300)
            ok = r.returncode == 0; note = (r.stdout or "").strip()[-160:]
        else:
            note = "未知任务类型 " + str(kind)
        rec = dict(task, ok=ok, ms=int((time.time()-t0)*1000), note=note,
                   at=time.strftime("%Y-%m-%dT%H:%M:%S+08:00"))
        try:
            with open(DONE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception: pass
        log("任务 " + str(kind) + ":" + str(task.get("name") or task.get("verb")) + " " + ("成" if ok else "败") + " " + note[:80])
        n += 1
    return n

LAST_FG = {"title": ""}

def fg_title():
    try:
        p = user32.GetForegroundWindow()
        n = user32.GetWindowTextLengthW(p)
        if not n: return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(p, buf, n + 1)
        return buf.value.strip()
    except Exception:
        return ""

def sheet_on_switch():
    """前台窗口变了就本地筛一张小表存文件（0 token；不推送给我，要时我自己取）"""
    t = fg_title()
    if not t or len(t) < 4 or t == LAST_FG["title"]:
        return
    LAST_FG["title"] = t
    out_dir = os.path.join(BASE, "维护日志", "屏表")
    try: os.makedirs(out_dir, exist_ok=True)
    except Exception: pass
    safe = "".join(ch for ch in t if ch.isalnum() or ch in "-_ ")[:24].strip() or "win"
    out = os.path.join(out_dir, safe + ".png")
    r = run([os.path.join(HERE, "筛图.py"), "--window", t, "--out", out], 120)
    log("前台切换「%s」→ 屏表 %s" % (t[:20], "成功" if "\"ok\": true" in (r.stdout or "") else "跳过"))

def main():
    interval = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    log("自转启动（每 %ds 一轮，0 token）" % interval)
    st = load_state()
    seen = set(st.get("seen", []))
    last_fix = st.get("last_fix", 0)
    while True:
        try:
            ws = windows()
            new = [t for t in ws if t not in seen and len(t) > 3][:3]
            for t in new:
                tag = "auto_" + "".join(ch for ch in t if ch.isalnum() or ch in " _-")[:20].strip() or "win"
                r = run([os.path.join(HERE, "探针.py"), "--tag", tag, "--window", t, "--want", "20"], 240)
                ok = "\"ok\": true" in (r.stdout or "")
                log("新窗口「%s」探测 %s" % (t[:24], "成功" if ok else "失败/无候选"))
                if ok:
                    # 2026-11-19：探到候选就顺手用 UIA 补名字（不点击，安全）
                    rn = run([os.path.join(HERE, "补名字.py"), "--tag", tag], 180)
                    log("  补名字：" + ((rn.stdout or "").strip()[-80:]))
                seen.add(t)
            sheet_on_switch()
            drain_queue()
            now = time.time()
            if now - last_fix > 1800:
                r = run([os.path.join(HERE, "固化.py")], 180)
                log("固化建议：" + ((r.stdout or "").strip()[-160:]))
                last_fix = now
            if len(seen) > 400: seen = set(list(seen)[-200:])
            save_state({"seen": list(seen), "last_fix": last_fix})
        except Exception as e:
            log("出错：" + str(e)[:120])
        time.sleep(interval)

if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: pass