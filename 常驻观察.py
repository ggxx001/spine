# 常驻观察.py —— 后台常驻：每轮自适应阈值看一段屏，有事件就出接触表（0 token）
# 起法：pythonw 常驻观察.py [每轮秒数，默认30] [轮数，0=一直跑]
import sys, os, json, time, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe"
BASE = r"<WORKSPACE>"
LOG = os.path.join(BASE, "维护日志", "常驻观察.log")

def log(m):
    line = time.strftime("%m-%d %H:%M:%S") + "  " + m
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f: f.write(line + "\n")
    except Exception: pass

DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

def record(rounds, tail, ok):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "kind": "observe", "name": "round%d" % rounds,
           "ok": bool(ok), "ms": 0, "extra": {"tail": tail[:400]}}
    try:
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
        with open(DATA, "a", encoding="utf-8") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception: pass

def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    log("常驻观察启动 每轮 %.0fs 轮数 %s" % (secs, rounds or "无限"))
    k = 0
    while True:
        k += 1
        try:
            out = subprocess.run([PY, os.path.join(HERE, "手眼.py"), "watch-sheet", str(secs), "--auto"],
                                 capture_output=True, creationflags=0x08000000, text=True, encoding="utf-8", errors="replace", timeout=secs + 60)
            tail = (out.stdout or "").strip().splitlines()[-1:] or [""]
            line = tail[0][:300]
            log("第 %d 轮 " % k + line)
            record(k, line, True)
        except Exception as e:
            log("第 %d 轮 失败：%s" % (k, e))
        if rounds and k >= rounds: break
        time.sleep(2)

if __name__ == "__main__": main()