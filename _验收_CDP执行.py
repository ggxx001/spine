"""_验收_CDP执行.py —— 可复跑：起一个临时 Edge（独立 profile + 9334 端口），
在测试页上验证「一句话找元素 / 点击 / 变化确认」三段，跑完自己关掉。"""
import json, os, shutil, subprocess, sys, time

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROF = r"<WORKSPACE>\_tmp\edgeprof-verify"
PORT = 9334
ENTRY = r"<SPINE_HOME>\脊髓.py"
PY = sys.executable


def start_edge():
    os.makedirs(PROF, exist_ok=True)
    args = ["--user-data-dir=" + PROF, "--remote-debugging-port=%d" % PORT,
            "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble",
            "--window-size=900,600", "--disable-sync", "--disable-features=SyncConfirmationDialog",
            "data:text/html;charset=utf-8,<h1>验收页</h1><button id=b>验收按钮</button>"]
    p = subprocess.Popen([EDGE] + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        time.sleep(0.3)
        try:
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:%d/json" % PORT, timeout=1) as r:
                if json.loads(r.read().decode()) :
                    return p
        except Exception:
            continue
    return p


def run(*args):
    p = subprocess.run([PY, ENTRY, *args, "--port", str(PORT)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    try:
        return json.loads(p.stdout), p.returncode
    except Exception:
        return {"_raw": (p.stdout or "")[:200]}, p.returncode


p = start_edge()
checks = []
try:
    j, rc = run("看 验收按钮")
    hit = bool(j.get("candidates"))
    c0 = (j.get("candidates") or [{}])[0]
    checks.append(("CDP 一句话找到元素（统一字段 label/kind/at）", hit and all(k in c0 for k in ("label", "kind", "at", "clickable")),
                   "route=%s ms=%s label=%s kind=%s at=%s" % (j.get("route"), j.get("ms"), c0.get("label"), c0.get("kind"), c0.get("at"))))
    j2, rc2 = run("点 验收按钮", "--go")
    checks.append(("CDP 点击并给出确认（统一 verify）", j2.get("ok") is True and j2.get("clicked") is not None and isinstance(j2.get("verify"), dict) and "changed" in j2["verify"],
                   "clicked=%s verify=%s raw=%s" % (j2.get("clicked"), j2.get("verify"), json.dumps(j2, ensure_ascii=False)[:160])))
    j3, rc3 = run("看 绝对不存在的词")
    checks.append(("找不到就明说（不乱点）", j3.get("ok") is False and j3.get("why") == "not_found",
                   "ok=%s why=%s" % (j3.get("ok"), j3.get("why"))))
finally:
    try:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    except Exception:
        pass
    time.sleep(0.5)
    shutil.rmtree(PROF, ignore_errors=True)

ok = all(c[1] for c in checks)
for name, passed, ev in checks:
    print(("[PASS] " if passed else "[FAIL] ") + name + "  —— " + ev)
print("CDP 执行验收:", "全过" if ok else "有失败")
sys.exit(0 if ok else 1)