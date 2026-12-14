# _local_motor_judge.py —— 组合测量：本地动作层(动作_本地.py)点击 + region 判据，端到端毫秒/判对率
# 只测，不改生产函数；跑法：python _local_motor_judge.py [--n=30]
import os, sys, time, json, ctypes, importlib.util, threading
HERE = r"D:\嘎嘎大鱼\工具\界面反射"
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass
import tkinter as tk
def load(name, fname):
    sp = importlib.util.spec_from_file_location(name, os.path.join(HERE, fname))
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
h = load("shouyan", "手眼.py")
h.JUDGE_MODE = "region"
motor = load("dongzuo", "动作_本地.py")
grab = load("zhuaping", "抓屏.py")   # client_roi 的真身（2026-12-14 十五层后手眼不再转发）
argv = sys.argv[1:]
N = int([a.split("=")[1] for a in argv if a.startswith("--n=")][0]) if any(a.startswith("--n=") for a in argv) else 30
C1, C2 = "#2f6fbf", "#c0392b"; BLOCK = (40, 40, 100, 68)
root = tk.Tk(); root.title("SPINE-JUDGE-LOCAL"); root.geometry("600x400+240+240")
root.attributes("-topmost", True); root.configure(bg="#1e1e1e")
cv = tk.Canvas(root, width=600, height=400, bg="#1e1e1e", highlightthickness=0, bd=0); cv.pack(fill="both", expand=True)
st = {"fill": C1}; rect = cv.create_rectangle(*BLOCK, fill=C1, outline="")
ent = tk.Entry(cv, width=40, bg="#1e1e1e", fg="#d0d0d0", insertbackground="#ffffff", insertwidth=2, relief="flat", highlightthickness=0, bd=0)
cv.create_window(40, 140, window=ent, anchor="nw", width=340, height=24)
def on_click(e):
    if BLOCK[0] <= e.x <= BLOCK[2] and BLOCK[1] <= e.y <= BLOCK[3]:
        st["fill"] = C2 if st["fill"] == C1 else C1; cv.itemconfig(rect, fill=st["fill"])
cv.bind("<Button-1>", on_click)
root.update(); time.sleep(1.0); root.update()
ox, oy = cv.winfo_rootx(), cv.winfo_rooty()
PTS = {"A": (ox+460, oy+330), "B": (ox+70, oy+54), "C": (ox+200, oy+152)}
res = []
def run():
    for i in range(N):
        cls = ["A", "B", "C"][i % 3]; truth = (cls == "B")
        x, y = PTS[cls]
        roi, src, win = grab.client_roi(x, y)
        before = h.grab_array()
        t0 = time.time()
        rc, out = motor.run_cli(["-Action", "click", "-X", str(x), "-Y", str(y)])
        t_click = time.time()
        time.sleep(h.JUDGE_SETTLE_MS / 1000.0)
        after = h.grab_array()
        changed, info = h.region_judge(before, after, roi)
        ms = (time.time() - t0) * 1000
        res.append({"cls": cls, "truth": truth, "rc": rc, "ok": bool(changed),
                    "correct": bool(changed) == truth, "ms": round(ms),
                    "click_ms": round((t_click-t0)*1000), "judge_ms": round(ms-(t_click-t0)*1000),
                    "blob": info.get("blob")})
        time.sleep(0.1)
    ms_list = sorted(r["ms"] for r in res)
    out = {"n": len(res), "correct": sum(1 for r in res if r["correct"]),
           "p50_ms": ms_list[len(ms_list)//2], "min_ms": ms_list[0], "max_ms": ms_list[-1],
           "click_p50": sorted(r["click_ms"] for r in res)[len(res)//2],
           "judge_p50": sorted(r["judge_ms"] for r in res)[len(res)//2],
           "by_class": {c: {"n": sum(1 for r in res if r["cls"]==c),
                            "correct": sum(1 for r in res if r["cls"]==c and r["correct"]),
                            "blob": sorted(set(r["blob"] for r in res if r["cls"]==c))}
                        for c in "ABC"}}
    print("LOCAL SUMMARY " + json.dumps(out, ensure_ascii=False), flush=True)
    root.after(10, root.destroy)
threading.Thread(target=run, daemon=True).start()
root.mainloop()
