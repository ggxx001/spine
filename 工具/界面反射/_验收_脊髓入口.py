"""_验收_脊髓入口.py —— 可复跑：验证统一入口的路由与「不乱点」。"""
import json, subprocess, sys, time

PY = sys.executable
ENTRY = r"D:\嘎嘎大鱼\工具\界面反射\脊髓.py"
WIN = "DeepSeek Harness"


def run(*args):
    t0 = time.perf_counter()
    p = subprocess.run([PY, ENTRY, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    ms = round((time.perf_counter() - t0) * 1000)
    try:
        return json.loads(p.stdout), ms, p.returncode
    except Exception:
        return {"_raw": (p.stdout or "")[:200], "_err": (p.stderr or "")[:200]}, ms, p.returncode


checks = []

j, ms, rc = run("--info", "--window", WIN)
checks.append(("Chromium 窗口判为 cdp", j.get("route") == "cdp", "route=%s reason=%s" % (j.get("route"), str(j.get("reason"))[:60])))
checks.append(("路由判定 < 800ms", ms < 800, "%dms" % ms))

j2, ms2, rc2 = run("点 文件", "--go", "--window", WIN)
# CDP 窗口现在会真的走 CDP 去执行；对 dsh://host 这种没有目标元素的页面，返回 not_found 也算「没乱点」
NOT_CLICK = ("route_is_cdp", "route_is_cdp_no_port", "not_found", "no_page_on_port")
checks.append(("CDP 窗口不会用 UIA 硬点（不乱点）", j2.get("ok") is False and j2.get("why") in NOT_CLICK,
               "ok=%s why=%s" % (j2.get("ok"), j2.get("why"))))

j3, ms3, rc3 = run("--info")
checks.append(("无指定窗口时要么给路由、要么明说没有前台窗口", j3.get("route") in ("uia", "cdp") or j3.get("why") == "no_foreground_window", "route=%s why=%s" % (j3.get("route"), j3.get("why"))))

ok = all(c[1] for c in checks)
for name, passed, ev in checks:
    print(("[PASS] " if passed else "[FAIL] ") + name + "  —— " + ev)
print("验收结果:", "全过" if ok else "有失败", "(rc=%d)" % (0 if ok else 1))
sys.exit(0 if ok else 1)