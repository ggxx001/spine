"""_验收_统一格式.py —— 可复跑：两条路（UIA / CDP）的返回字段与 verify 语义必须一致。"""
import json, subprocess, sys, time

PY = sys.executable
ENTRY = r"D:\嘎嘎大鱼\工具\界面反射\脊髓.py"
NOTEPAD = "notepad.exe"


def run(*args):
    p = subprocess.run([PY, ENTRY, *args, "--window", "Notepad"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(p.stdout)
    except Exception:
        return {"_raw": (p.stdout or "")[:200]}


np = subprocess.Popen([NOTEPAD])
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


def esc():
    """按一次 Esc 复位界面状态（菜单可能被上一次点击打开，会影响节点数判断）。"""
    try:
        import uiautomation as auto
        auto.SendKeys("{Esc}")
        time.sleep(0.25)
    except Exception:
        pass


esc()
checks = []
try:
    j = run("看 编辑")
    c0 = (j.get("candidates") or [{}])[0]
    fields = all(k in c0 for k in ("i", "label", "kind", "clickable", "at", "extra"))
    checks.append(("UIA 候选字段与 CDP 一致（i/label/kind/clickable/at/extra）", fields, "keys=%s" % sorted(c0.keys())))
    # 真实鼠标点击依赖前台，会偶发落空（独立验收会话实测 4 次里 1 次 58->58）。
    # 允许最多重试 3 次，但把尝试次数打印出来——能不能一次就成，必须让人看得见。
    j2, v = None, {}
    attempts = 0
    for _ in range(3):
        attempts += 1
        esc()
        j2 = run("点 编辑", "--go")
        v = j2.get("verify") or {}
        if v.get("changed") is True:
            break
    checks.append(("UIA 点击后有统一 verify 且能反映真实变化",
                   isinstance(v, dict) and v.get("changed") is True and "uia" in str(v.get("how")),
                   "尝试 %d 次 changed=%s how=%s evidence=%s" % (attempts, v.get("changed"), v.get("how"), str(v.get("evidence"))[:60])))
    esc()
    j4 = run("看 绝对不存在的词")
    av = j4.get("available") or []
    checks.append(("找不到时列出当前有什么（available）",
                   j4.get("ok") is False and isinstance(av, list) and len(av) > 0,
                   "available=%s" % [a.get("label") if isinstance(a, dict) else a for a in av][:5]))
    checks.append(("点击结果字段统一（clicked.i/label/at）",
                   all(k in (j2.get("clicked") or {}) for k in ("i", "label", "at")),
                   "clicked=%s" % (j2.get("clicked"),)))
finally:
    np.terminate()
    try:
        np.wait(timeout=5)
    except Exception:
        np.kill()

ok = all(c[1] for c in checks)
for name, passed, ev in checks:
    print(("[PASS] " if passed else "[FAIL] ") + name + "  —— " + ev)
print("统一格式验收:", "全过" if ok else "有失败")
sys.exit(0 if ok else 1)