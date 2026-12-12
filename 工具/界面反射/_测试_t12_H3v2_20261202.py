# -*- coding: utf-8 -*-
"""t12 ② 验证 v2：靶窗真正置前后再点（v1 靶窗在 DSH 后面，等于在测别人）。
对照：旧版 vs 新版，同一落点、同一命令（不给 --window）。
"""
import ctypes, json, subprocess, sys, threading, time
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import tkinter as tk

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
NEW = HERE + r"\脊髓统.py"
OLD = HERE + r"\脊髓统.py.bak-t12-20261202-005333"
CX, CY = 760, 495


def ui():
    root = tk.Tk()
    root.title("t12点靶")
    root.geometry("300x160+620+420")
    root.attributes("-topmost", True)
    cols = ["#d94f4f", "#3f7fd9", "#3fb96a", "#d9c13f"]
    st = {"n": 0}

    def hit():
        st["n"] += 1
        b.configure(bg=cols[st["n"] % 4], text="第 %d 次" % st["n"])

    b = tk.Button(root, text="点我", font=("Microsoft YaHei", 14), width=12, height=3, command=hit)
    b.pack(padx=30, pady=30)
    root.after(30000, root.destroy)
    root.mainloop()


def run(path, tag):
    f = subprocess.run([sys.executable, "-X", "utf8", HERE + r"\脊髓统.py", "focus", "--window", "t12点靶"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=HERE)
    fa = "focus_fail"
    try:
        fa = json.loads(f.stdout.strip().splitlines()[-1]).get("state")
    except Exception:
        pass
    time.sleep(0.5)
    p = subprocess.run([sys.executable, "-X", "utf8", path, "click", "--x", str(CX), "--y", str(CY),
                        "--allow-repeat"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", cwd=HERE)
    try:
        d = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        print(tag, "解析失败:", p.stdout[-300:], p.stderr[-200:])
        return
    keep = {k: d.get(k) for k in ("ok", "state", "changed", "pixel_changed", "pixel_changed_raw",
                                  "pixel_changed_source", "pixel_area_trusted",
                                  "pixel_changed_note", "window_hwnd", "window_class",
                                  "window_changed", "window_changed_source", "why")}
    print("=== %s  (focus=%s)" % (tag, fa))
    print(json.dumps(keep, ensure_ascii=False)[:1000])


threading.Thread(target=ui, daemon=True).start()
time.sleep(2.0)
run(OLD, "改前 旧版：不给 --window")
time.sleep(1.0)
run(NEW, "改后 新版：不给 --window")
