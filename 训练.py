# 训练.py —— 反思式训练：反复跑同一套动作，攒成功率与耗时（不改模型，改的是“熟练度数据”）
# 用法: python 训练.py --iface bili --trials 5 | --iface douyin --trials 5 | --handeye 5
import sys, os, json, time, subprocess, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe"
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000
TPL = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼", "tpl_plugins_nav.png")

def log(m): print(m, flush=True)

def rec(kind, name, ok, ms, extra):
    r = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "kind": kind, "name": name, "ok": bool(ok), "ms": int(ms), "extra": extra}
    try:
        with open(DATA, "a", encoding="utf-8") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    except Exception: pass

def sh(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=ENV, creationflags=NO_WIN, timeout=timeout)

def ensure_edge():
    return sh(["pwsh", "-NoProfile", "-File", os.path.join(HERE, "Edge-启动.ps1")], 180)

def close_edge():
    return sh(["pwsh", "-NoProfile", "-File", os.path.join(HERE, "Edge-关闭.ps1")], 120)

def trial_iface(iface, script):
    t0 = time.time()
    out = sh(["pwsh", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, script), "-DryRun"], 240)
    blob = (out.stdout or "") + (out.stderr or "")
    ok = (out.returncode == 0) and ("已登录" in blob) and ("文件输入框" in blob or "找到" in blob)
    rec("train", iface + "/dry", ok, (time.time() - t0) * 1000, {"rc": out.returncode})
    return ok, blob.strip().splitlines()[-1][:80] if blob.strip() else ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", choices=["bili", "douyin"])
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--handeye", type=int, default=0)
    ap.add_argument("--with-edge", action="store_true", default=True)
    a = ap.parse_args()
    okn = 0; total = 0
    if a.iface:
        script = "B站-投稿.ps1" if a.iface == "bili" else "抖音-投稿.ps1"
        log("== 训练 %s × %d" % (a.iface, a.trials))
        ensure_edge(); time.sleep(3)
        for i in range(1, a.trials + 1):
            ok, tail = trial_iface(a.iface, script)
            total += 1; okn += 1 if ok else 0
            log("  第 %d 次 %s %s" % (i, "OK" if ok else "FAIL", tail))
            time.sleep(1.5)
        close_edge()
    if a.handeye:
        log("== 手眼定位训练 × %d（只定位不点）" % a.handeye)
        for i in range(1, a.handeye + 1):
            t0 = time.time()
            out = sh([PY, os.path.join(HERE, "手眼.py"), "see", TPL], 120)
            blob = (out.stdout or "")
            ok = "\"ok\": true" in blob
            rec("train", "handeye/locate", ok, (time.time() - t0) * 1000, {"tail": blob.strip()[-80:]})
            total += 1; okn += 1 if ok else 0
            log("  第 %d 次 %s %s" % (i, "OK" if ok else "FAIL", blob.strip()[-70:]))
            time.sleep(1.0)
    log("训练结束：%d/%d 成功" % (okn, total))
    return 0 if okn == total else 1

if __name__ == "__main__": sys.exit(main())