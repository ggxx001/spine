"""_验收_链式.py —— 可复跑：一串目标按顺序做，任一步失败要停并说清卡在第几步。"""
import json, subprocess, sys, time

PY = sys.executable
ENTRY = r"D:\嘎嘎大鱼\工具\界面反射\脊髓.py"


def run(goal):
    p = subprocess.run([PY, ENTRY, goal, "--window", "Notepad"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(p.stdout), p.returncode
    except Exception:
        return {"_raw": (p.stdout or "")[:200]}, p.returncode


np = subprocess.Popen(["notepad.exe"])
time.sleep(1.8)


def focus_notepad():
    """把记事本窗口显式置前——串联跑验收时前一组可能留下别的窗口在前台。"""
    import uiautomation as auto
    for _ in range(25):
        w = auto.WindowControl(searchDepth=1, SubName="Notepad")
        if w.Exists(0.3):
            try:
                w.SetActive()
                time.sleep(0.35)
                return True
            except Exception:
                pass
        time.sleep(0.2)
    return False

focus_notepad()
checks = []
try:
    j, rc = run("看 文件；看 编辑")
    checks.append(("两步都成",
                   j.get('ok') is True and j.get('steps_done') == 2 and j.get('total') == 2, 
                   "ok=%s steps_done=%s total=%s rc=%s" % (j.get("ok"), j.get("steps_done"), j.get("total"), rc)))
    j2, rc2 = run("看 文件；点 完全不存在的东西")
    av = j2.get("available") or []
    checks.append(("第二步失败立刻停并报位置",
                   j2.get('ok') is False and j2.get('failed_at') == 2 and j2.get('steps_done') == 1, 
                   "failed_at=%s steps_done=%s why=%s" % (j2.get("failed_at"), j2.get("steps_done"), j2.get("why"))))
    checks.append(("失败时仍给出退路（available）", isinstance(av, list) and len(av) > 0,
                   "available=%s" % [a.get("label") if isinstance(a, dict) else a for a in av][:4]))
finally:
    np.terminate()
    try:
        np.wait(timeout=5)
    except Exception:
        np.kill()

ok = all(c[1] for c in checks)
for name, passed, ev in checks:
    print(("[PASS] " if passed else "[FAIL] ") + name + "  —— " + ev)
print("链式验收:", "全过" if ok else "有失败")
sys.exit(0 if ok else 1)