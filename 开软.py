# 开软.py —— 一个软件一条命令：open / probe / close（退出方式记在 软件档案.json）
import os, sys, json, time, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe"
BOOK = os.path.join(HERE, "软件档案.json")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000

def book():
    return json.load(open(BOOK, encoding="utf-8"))["apps"]

def main():
    if len(sys.argv) < 3: print("用法: 开软.py <软件名> open|probe|close"); return 2
    name, cmd = sys.argv[1], sys.argv[2]
    apps = book()
    if name not in apps:
        print(json.dumps({"ok": False, "why": "档案里没有：" + name, "known": list(apps)}, ensure_ascii=False)); return 1
    a = apps[name]
    if cmd == "open":
        r = subprocess.run(["pwsh", "-NoProfile", "-Command",
                            "Start-Process -FilePath '%s' %s -PassThru | ForEach-Object { $_.Id }"
                            % (a["exe"], ("-ArgumentList '%s'" % a["args"]) if a.get("args") else "")],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=ENV, creationflags=NO_WIN, timeout=60)
        pid = ((r.stdout or "").strip().splitlines() or [""])[0]
        for _ in range(20):
            time.sleep(1)
            chk = subprocess.run(["pwsh", "-NoProfile", "-Command",
                                  "Get-Process | Where-Object { $_.MainWindowTitle -like '*%s*' } | Select-Object -First 1 | ForEach-Object { $_.Id }" % a["window"]],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 env=ENV, creationflags=NO_WIN, timeout=30)
            if (chk.stdout or "").strip():
                print(json.dumps({"ok": True, "app": name, "pid": pid, "window": a["window"]}, ensure_ascii=False)); return 0
        print(json.dumps({"ok": False, "app": name, "why": "20 秒内没等到窗口"}, ensure_ascii=False)); return 1
    if cmd == "probe":
        r = subprocess.run([PY, os.path.join(HERE, "探针.py"), "--tag", a["probe_tag"], "--window", a["window"], "--want", "25"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=ENV, creationflags=NO_WIN, timeout=300)
        print((r.stdout or "").strip().splitlines()[-1] if r.stdout else r.stderr[-200:]); return r.returncode
    if cmd == "close":
        r = subprocess.run(["pwsh", "-NoProfile", "-Command",
                            "Get-Process | Where-Object { $_.ProcessName -like '%s*' } | ForEach-Object { taskkill /PID $_.Id /F 2>&1 | Out-Null }; 'done'" % name],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=ENV, creationflags=NO_WIN, timeout=120)
        print(json.dumps({"ok": True, "app": name, "how": a["exit"]}, ensure_ascii=False)); return 0
    print("未知动作"); return 2

if __name__ == "__main__": sys.exit(main())