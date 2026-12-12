# -*- coding: utf-8 -*-
"""t12 ② 验证：不给 --window 时 pixel_changed 不再恒 false（H-3）。
自建 tk 靶窗（按钮点一次换底色，像素必变），落点坐标由脚本自己算好。
对照：旧版 脊髓统.py.bak-t12-* vs 新版 脊髓统.py。
"""
import ctypes, json, os, subprocess, sys, threading, time
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import tkinter as tk

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
NEW = HERE + r"\脊髓统.py"
OLD = HERE + r"\脊髓统.py.bak-t12-20261202-005333"
POS = (620, 420)


def ui():
    root = tk.Tk()
    root.title("t12点靶")
    root.geometry("300x160+%d+%d" % POS)
    cv = [0]
    cols = ["#d94f4f", "#3f7fd9", "#3fb96a", "#d9c13f"]

    def hit(_e=None):
        cv[0] = (cv[0] + 1) % len(cols)
        b.configure(bg=cols[cv[0]], text="第 %d 次" % cv[0])

    b = tk.Button(root, text="点我", font=("Microsoft YaHei", 14), width=12, height=3, command=hit)
    b.pack(padx=30, pady=30)
    root.after(9000, root.destroy)
    root.mainloop()


def run(path, tag):
    p = subprocess.run([sys.executable, "-X", "utf8", path, "click",
                        "--x", str(CX), "--y", str(CY)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=HERE)
    try:
        d = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        print(tag, "解析失败", p.stdout[-400:], p.stderr[-300:])
        return
    keep = {k: d.get(k) for k in ("ok", "state", "pixel_changed", "pixel_changed_raw",
                                  "pixel_changed_source", "pixel_area_trusted",
                                  "pixel_changed_note", "window_hwnd", "window_changed",
                                  "window_changed_source", "why")}
    print("=== %s" % tag)
    print(json.dumps(keep, ensure_ascii=False)[:900])


t = threading.Thread(target=ui, daemon=True)
t.start()
time.sleep(1.6)
# 按钮中心：窗口 300x160 @(620,420)，padx=30 pady=30 → 按钮约 (650,450)-(870,540)
CX, CY = 760, 495
for i in range(2):
    run(OLD, "改前 旧版 click 不给 --window（第%d次）" % (i + 1))
    time.sleep(6.4)   # 避开 6s 重复闸
    run(NEW, "改后 click 不给 --window（第%d次）" % (i + 1))
    time.sleep(6.4)
