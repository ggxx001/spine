# -*- coding: utf-8 -*-
"""探针：父亲进程持有 UIA 元素会不会把子进程的 UIA 调用拖慢/卡死。
用法：python _probe_t1_parent.py <hwnd>
分两段：
  A 干净进程 → 起 worker 子进程一次（基线）
  B 本进程先 ControlFromHandle(hwnd)（并拿住 GetChildren）→ 再起 worker 子进程 3 次
"""
import subprocess, sys, time, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
hwnd = int(sys.argv[1])
payload = json.dumps({"here": HERE, "file": "目标.py", "hwnd": hwnd,
                      "win_cls": "Notepad", "title": "无标题 - 记事本",
                      "rect": [41, 857, 900, 521], "name": "编辑(E)", "type": None,
                      "cls_opt": None, "budget_ms": 600, "from_desktop": False})
PY = sys.executable


def run_child(tag):
    t0 = time.perf_counter()
    try:
        r = subprocess.run([PY, "_w.py"], input=payload.encode("utf-8"),
                           capture_output=True, timeout=5.0)
        out = (r.stdout or b"").decode("utf-8", "replace")
        ms = int((time.perf_counter() - t0) * 1000)
        line = [l for l in out.splitlines() if l.startswith("__JSON__")]
        if line:
            d = json.loads(line[-1][8:])
            diag = d.get("diag") or {}
            print("%s wall=%dms nodes=%d seen=%s cand=%s err=%s"
                  % (tag, ms, len(d.get("nodes") or []), diag.get("nodes_scanned"),
                     diag.get("candidates_total"), d.get("err")))
        else:
            print("%s wall=%dms 无 __JSON__  rc=%s stderr=%s"
                  % (tag, ms, r.returncode, (r.stderr or b"")[-300:]))
    except subprocess.TimeoutExpired:
        print("%s 硬超时 5000ms（子进程卡住）" % tag)


print("== A 干净进程（本进程还没碰 UIA）==")
run_child("A")

print("== B 本进程先拿住一个 UIA 元素 ==")
import uiautomation as auto
c = auto.ControlFromHandle(hwnd)
kids = c.GetChildren()
print("   已拿住 ControlFromHandle，GetChildren=%d 个" % len(kids))
for i in range(3):
    run_child("B%d" % (i + 1))
print("   父进程仍持有元素，再跑一次 A'")
run_child("A'")
