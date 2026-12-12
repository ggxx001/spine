# -*- coding: utf-8 -*-
"""t7 取证 2（第 2 版）：B1（别人的像素不许当证据）+ B2（早退要稳定确认）。
造一个「压住目标一角、自己在动」的浮层（不压落点），同一空白点分别用旧版/新版点：
旧版应出现「目标没动但 ok:true」（假真），新版应 ok:false 且 window_screen_trusted=false。
最后用一个真按钮验 B2 的 settle_confirmed=true。

用法：python -X utf8 _测试_t7_b1_b2_20261202.py
"""
import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
OLD = HERE + r"\_旧版_脊髓统_2355.py"
NEW = HERE + r"\脊髓统.py"


def load_new():
    spec = importlib.util.spec_from_file_location("spine", NEW)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def find_hwnd(m, title_sub):
    for h, v in (m._menu_win_sig() or {}).items():
        if title_sub.lower() in (v.get("title") or "").lower():
            return int(h), v
    return None, None


def rect_of(hwnd):
    u = ctypes.windll.user32
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def start_overlay(x, y, w=200, h=110):
    """topmost、不许抢焦点、每 80ms 数字变一次——保证它在屏幕上是「动」的。"""
    import tkinter as tk

    def run():
        root = tk.Tk()
        root.title("t7浮层")
        root.overrideredirect(True)
        root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        root.attributes("-topmost", True)
        lab = tk.Label(root, text="0", bg="#ffe08a", fg="#000", font=("Consolas", 30))
        lab.pack(expand=True, fill="both")
        n = [0]

        def tick():
            n[0] += 1
            lab.config(text=str(n[0] % 10000))
            root.after(80, tick)

        tick()
        root.mainloop()

    threading.Thread(target=run, daemon=True).start()
    time.sleep(1.5)


def run_click(spine, x, y, extra=None):
    argv = [sys.executable, "-X", "utf8", spine, "click", "--x", str(x), "--y", str(y),
            "--window", "性能靶", "--full", "--allow-repeat"] + (extra or [])
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", cwd=HERE, timeout=90)
    lines = (p.stdout or "").strip().splitlines()
    return (json.loads(lines[-1]) if lines else {})


def main():
    m = load_new()
    hwnd, info = find_hwnd(m, "性能靶")
    if not hwnd:
        print("没有性能靶窗口——先跑 _测试_性能靶.ps1")
        return 2
    r = rect_of(hwnd)
    w, h = r[2] - r[0], r[3] - r[1]
    print("性能靶 hwnd=%s rect=%s (%dx%d)" % (hwnd, r, w, h), flush=True)
    bx, by = int(r[0] + w * 0.85), int(r[1] + h * 0.15)
    print("空白落点=(%d,%d)" % (bx, by), flush=True)

    print("\n=== 0) 无浮层：_screen_rect_uncovered 应 True ===", flush=True)
    print(m._screen_rect_uncovered(hwnd, None), flush=True)

    print("\n=== 1) 压住左上角、自己在动的浮层（不压落点）===", flush=True)
    start_overlay(r[0] + 4, r[1] + 4)
    oh, ov = find_hwnd(m, "t7浮层")
    print("浮层窗口:", oh, ov, flush=True)
    print("带浮层：", m._screen_rect_uncovered(hwnd, None), flush=True)

    print("\n=== 2) 旧版点空白点（改前）===", flush=True)
    d_old = run_click(OLD, bx, by)
    print("old ok=%s window_changed=%s changed_any=%s window_diff=%s"
          % (d_old.get("ok"), d_old.get("window_changed"), d_old.get("changed_any"),
             json.dumps(d_old.get("window_diff"), ensure_ascii=False)[:80]), flush=True)

    time.sleep(6.8)
    print("\n=== 3) 新版点同一个点（改后）===", flush=True)
    d_new = run_click(NEW, bx, by)
    print("new ok=%s window_changed=%s(screen=%s trusted=%s) pixel_changed=%s(%s) changed_any=%s"
          % (d_new.get("ok"), d_new.get("window_changed"), d_new.get("window_changed_screen"),
             d_new.get("window_screen_trusted"), d_new.get("pixel_changed"),
             d_new.get("pixel_changed_source"), d_new.get("changed_any")), flush=True)
    print("pixel_note=%s" % (d_new.get("pixel_changed_note") or ""), flush=True)

    time.sleep(6.8)
    print("\n=== 4) B2 正例：点真按钮（应 settle_confirmed=true）===", flush=True)
    p = subprocess.run([sys.executable, "-X", "utf8", NEW, "act", "--window", "性能靶",
                        "--name", "近处甲", "--full"], capture_output=True, text=True,
                       encoding="utf-8", cwd=HERE, timeout=90)
    lines = (p.stdout or "").strip().splitlines()
    d_pos = json.loads(lines[-1]) if lines else {}
    print("act ok=%s changed=%s settle_confirmed=%s settle_used=%s settle_polls=%s"
          % (d_pos.get("ok"), d_pos.get("changed"), d_pos.get("settle_confirmed"),
             d_pos.get("settle_used_ms"), d_pos.get("settle_polls")), flush=True)
    json.dump({"old": d_old, "new": d_new, "act": d_pos},
              open(os.path.join(HERE, "_tmp", "t7_b1_b2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
