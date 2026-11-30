# 实验_判据_生产路径.py —— 把 researcher 的 90 次对照组搬到真生产路径（手眼.py click_checked）
# 用法:
#   python 实验_判据_生产路径.py --judge=region --n=90 [--warmup=3] [--out=...]
# 靶窗：600x400 客户区、#1e1e1e，同 researcher 规格（指示块 60x28 翻色 = 1680px；空输入框光标 ≤84px）
# 三类真值：A 点空白=没变；B 点指示块=变了；C 点输入框=没变
import os, sys, json, time, threading, importlib.util, ctypes

HERE = r"<SPINE_HOME>"
BASE = r"<WORKSPACE>"
OUTDIR = os.path.join(BASE, "_tmp", "判据实验_生产路径")
os.makedirs(OUTDIR, exist_ok=True)

argv = sys.argv[1:]
def arg(name, dflt):
    for i, a in enumerate(argv):
        if a.startswith("--" + name + "="):
            return a.split("=", 1)[1]
        if a == "--" + name and i + 1 < len(argv):
            return argv[i + 1]
    return dflt

JUDGE = arg("judge", "region")
N = int(arg("n", "90"))
WARM = int(arg("warmup", "3"))
TAG = arg("tag", JUDGE)
OUT = arg("out", os.path.join(OUTDIR, "生产路径_%s_%s.jsonl" % (TAG, time.strftime("%H%M%S"))))
os.environ["SHRE_JUDGE"] = JUDGE
os.environ["SHRE_MODE"] = "careful"

# DPI 感知必须在 Tk 之前（否则 winfo_rootx 是逻辑像素，和截图/GetCursorPos 差 1.5 倍）
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try: ctypes.windll.user32.SetProcessDPIAware()
    except Exception: pass

import tkinter as tk

spec = importlib.util.spec_from_file_location("shouyan", os.path.join(HERE, "手眼.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
print("[harness] 手眼 loaded, JUDGE_MODE=%s MODE=%s min_blob=%s ratio=%s settle=%s" % (
    h.JUDGE_MODE, h.MODE, h.JUDGE_MIN_BLOB, h.JUDGE_RATIO, h.JUDGE_SETTLE_MS), flush=True)

C1, C2 = "#2f6fbf", "#c0392b"
BLOCK = (40, 40, 100, 68)      # 60x28
root = tk.Tk()
root.title("SPINE-JUDGE-PROD")
root.geometry("600x400+240+240")
root.attributes("-topmost", True)
root.configure(bg="#1e1e1e")
cv = tk.Canvas(root, width=600, height=400, bg="#1e1e1e", highlightthickness=0, bd=0)
cv.pack(fill="both", expand=True)
state = {"fill": C1}
rect = cv.create_rectangle(*BLOCK, fill=C1, outline="")
ent = tk.Entry(cv, width=40, bg="#1e1e1e", fg="#d0d0d0", insertbackground="#ffffff",
               insertwidth=2, relief="flat", highlightthickness=0, bd=0)
cv.create_window(40, 140, window=ent, anchor="nw", width=340, height=24)

def on_click(e):
    if BLOCK[0] <= e.x <= BLOCK[2] and BLOCK[1] <= e.y <= BLOCK[3]:
        state["fill"] = C2 if state["fill"] == C1 else C1
        cv.itemconfig(rect, fill=state["fill"])
cv.bind("<Button-1>", on_click)
root.update()
time.sleep(1.0)      # 首帧：窗口刚 map 时抓图会抓到未绘制完的画面（冒烟测试里 A 类假阳性的原因）
root.update()

ox, oy = cv.winfo_rootx(), cv.winfo_rooty()
PTS = {
    "A": (ox + 460, oy + 330),   # 空白
    "B": (ox + 70, oy + 54),     # 指示块中心
    "C": (ox + 200, oy + 152),   # 输入框中部
}
print("[harness] canvas origin=(%d,%d) pts=%s" % (ox, oy, PTS), flush=True)

trials = [("A", PTS["A"], False), ("B", PTS["B"], True), ("C", PTS["C"], False)]
results = []
stats = {"correct": 0, "total": 0, "invalid": 0, "by_class": {}}

def run_all():
    out = open(OUT, "w", encoding="utf-8")
    seq = []
    for i in range(N):
        seq.append(trials[i % 3])
    moved_warn = 0
    for idx, (cls, (x, y), truth) in enumerate(seq, 1):
        attempt = 0
        while True:
            attempt += 1
            h._LAST_JUDGE = None
            t0 = time.time()
            ok, msg = h.click_checked(x, y)
            ms = (time.time() - t0) * 1000.0
            info = dict(h._LAST_JUDGE) if h._LAST_JUDGE else {}
            bad = any(k in (msg or "") for k in ("点击没执行", "环境已变，重定位", "闸门", "LOCK", "规则拦截"))
            rec = {"i": idx, "cls": cls, "truth": truth, "ok": bool(ok), "ms": round(ms),
                   "click_ms": info.get("click_ms"), "judge_ms": info.get("judge_ms"),
                   "attempt": attempt, "invalid": bad, "msg": msg, "judge": info,
                   "t": time.strftime("%H:%M:%S")}
            out.write(json.dumps(rec, ensure_ascii=False) + "\n"); out.flush()
            if bad and attempt < 5:
                stats["invalid"] += 1
                time.sleep(0.4)
                continue
            break
        if not bad:
            c = (bool(ok) == truth)
            stats["total"] += 1
            stats["correct"] += 1 if c else 0
            bc = stats["by_class"].setdefault(cls, {"n": 0, "correct": 0})
            bc["n"] += 1; bc["correct"] += 1 if c else 0
            results.append({"cls": cls, "ok": bool(ok), "truth": truth, "ms": round(ms),
                            "judge_ms": info.get("judge_ms"), "click_ms": info.get("click_ms")})
        time.sleep(0.1)
    out.close()
    ms_list = sorted(r["ms"] for r in results)
    jm = sorted(r["judge_ms"] for r in results if r.get("judge_ms") is not None)
    cm = sorted(r["click_ms"] for r in results if r.get("click_ms") is not None)
    def pct(a, q):
        return a[min(len(a) - 1, int(len(a) * q))] if a else None
    p50 = ms_list[len(ms_list)//2] if ms_list else 0
    summary = {"judge": JUDGE, "n": stats["total"], "correct": stats["correct"],
               "accuracy": round(stats["correct"]/max(1, stats["total"]), 4),
               "invalid": stats["invalid"], "by_class": stats["by_class"],
               "p50_ms": p50, "p90_ms": ms_list[int(len(ms_list)*0.9)] if ms_list else 0,
               "judge_p50_ms": pct(jm, 0.5), "judge_p90_ms": pct(jm, 0.9),
               "click_p50_ms": pct(cm, 0.5),
               "min_ms": ms_list[0] if ms_list else 0, "max_ms": ms_list[-1] if ms_list else 0,
               "out": OUT, "finished": time.strftime("%Y-%m-%d %H:%M:%S")}
    with open(OUT + ".summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("[harness] SUMMARY " + json.dumps(summary, ensure_ascii=False), flush=True)
    root.after(10, root.destroy)

threading.Thread(target=run_all, daemon=True).start()
root.mainloop()
print("[harness] 窗口已关，退出", flush=True)
