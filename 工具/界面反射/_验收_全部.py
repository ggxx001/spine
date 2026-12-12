"""_验收_全部.py —— 一次跑完脊髓的四个验收脚本，汇总结果。"""
import subprocess, sys, time

PY = sys.executable
BASE = r"D:\嘎嘎大鱼\工具\界面反射"
SUITES = [
    ("入口与路由", "_验收_脊髓入口.py"),
    ("统一格式与退路", "_验收_统一格式.py"),
    ("CDP 执行", "_验收_CDP执行.py"),
    ("链式目标", "_验收_链式.py"),
]

total_pass = 0
total_fail = 0
failed_suites = []
t0 = time.perf_counter()
for name, fn in SUITES:
    print("=== %s (%s) ===" % (name, fn))
    p = subprocess.run([PY, BASE + "\\" + fn], capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.splitlines():
        if line.startswith("[PASS]") or line.startswith("[FAIL]"):
            print("  " + line)
            if line.startswith("[PASS]"):
                total_pass += 1
            else:
                total_fail += 1
    if p.returncode != 0:
        failed_suites.append(name)
        print("  !! 该组退出码 %d" % p.returncode)
    print("")

elapsed = round(time.perf_counter() - t0, 1)
print("总计: %d 项通过 / %d 项失败 / 用时 %.1fs" % (total_pass, total_fail, elapsed))
if failed_suites:
    print("失败的组:", "、".join(failed_suites))
print("脊髓总验收:", "全过" if total_fail == 0 and not failed_suites else "有失败")
sys.exit(0 if total_fail == 0 and not failed_suites else 1)