# -*- coding: utf-8 -*-
"""B1 端到端取证：同一现场、同一条命令，旧版/新版回执对比。

现场：性能靶窗口静止 + 一个压住左上角、自己在动的浮层（不压落点）。
期望：旧版 window_changed=True → ok:true（假真：别人的像素算成目标变了）
      新版 window_changed 只认 PrintWindow + 屏幕路 withheld → ok:false

用法：python -X utf8 _测试_t7_b1_端到端_20261202.py
"""
import ctypes
import json
import subprocess
import sys
import threading
import time
from ctypes import wintypes

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
OLD = HERE + r"\脊髓统.py.bak-t7-20261202-0012"
NEW = HERE + r"\脊髓统.py"
X, Y = 1366, 499


def rect_of_title(sub):
    u = ctypes.windll.user32
    found = []

    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if sub.lower() in b.value.lower():
                r = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                found.append([h, r.left, r.top, r.right, r.bottom])
        return True

    cb_t = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb)
    u.EnumWindows(cb_t, None)
    return found[0] if found else None


def raise_win(hwnd):
    """把目标窗口提到最前（不抢 topmost 属性）：先 TOPMOST 再取消，等于「抬到同层最上」。"""
    u = ctypes.windll.user32
    HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
    u.SetWindowPos(ctypes.c_void_p(int(hwnd)), HWND_TOPMOST, 0, 0, 0, 0,
                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    u.SetWindowPos(ctypes.c_void_p(int(hwnd)), HWND_NOTOPMOST, 0, 0, 0, 0,
                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    time.sleep(0.4)


def at_point(x, y):
    u = ctypes.windll.user32
    u.WindowFromPoint.restype = ctypes.c_void_p
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    cls = ctypes.create_unicode_buffer(128)
    if h:
        u.GetClassNameW(ctypes.c_void_p(int(h)), cls, 128)
    return int(h or 0), cls.value


def overlay(x, y, w=240, h=130):
    import tkinter as tk

    def run():
        root = tk.Tk()
        root.overrideredirect(True)
        root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        root.attributes("-topmost", True)
        lab = tk.Label(root, text="0", bg="#8ad", fg="#000", font=("Consolas", 34))
        lab.pack(expand=True, fill="both")
        n = [0]

        def tick():
            n[0] += 1
            lab.config(text=str(n[0] % 9999))
            root.after(80, tick)

        tick()
        root.mainloop()

    threading.Thread(target=run, daemon=True).start()
    time.sleep(1.5)


def click(script, label, hwnd=0):
    argv = [sys.executable, "-X", "utf8", script, "click", "--x", str(X), "--y", str(Y),
            "--window", "性能靶", "--full", "--allow-repeat"]
    if hwnd:
        argv += ["--hwnd", str(int(hwnd))]   # 控制台窗口标题里也含「性能靶」，必须按 hwnd 锁定
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", cwd=HERE, timeout=120)
    lines = (p.stdout or "").strip().splitlines()
    d = json.loads(lines[-1]) if lines else {"raw": (p.stdout or "")[-300:] + (p.stderr or "")[-300:]}
    print("%s: ok=%s state=%s window_changed=%s src=%s screen=%s trusted=%s pixel=%s(%s) "
          "changed_any=%s settle_confirmed=%s"
          % (label, d.get("ok"), d.get("state"), d.get("window_changed"),
             d.get("window_changed_source"), d.get("window_changed_screen"),
             d.get("window_screen_trusted"), d.get("pixel_changed"),
             d.get("pixel_changed_source"), d.get("changed_any"), d.get("settle_confirmed")),
          flush=True)
    print("   why=%s" % (d.get("why") or "")[:160], flush=True)
    return d


def main():
    # DPI：脊髓是 per-monitor aware，坐标是物理像素；本脚本不设的话拿到的是虚拟坐标，
    # 两者差 1.5 倍，落点会落到别的窗口上（实测 911 vs 1366）。
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    r = rect_of_title("性能靶")
    if not r:
        print("没有性能靶窗口")
        return 2
    global X, Y
    _w, _h = r[3] - r[1], r[4] - r[2]
    X, Y = int(r[1] + _w * 0.85), int(r[2] + _h * 0.16)   # 窗口内空白处，不压按钮、不被浮层压住
    print("性能靶 hwnd=%s rect=%s 落点=(%d,%d)" % (r[0], r[1:], X, Y), flush=True)
    overlay(r[1] + 6, r[2] + 6)   # 压住左上角，远离落点
    raise_win(r[0])
    _h1, _c1 = at_point(X, Y)
    print("浮层已起；抬前后：(落点 on hwnd=%s cls=%s, 目标=%s)"
          % (_h1, _c1, r[0]), flush=True)
    print("浮层已起（压住窗口左上角，每 80ms 变一次）", flush=True)

    d_old = click(OLD, "改前(备份 0012)", r[0])
    time.sleep(7.2)
    d_new = click(NEW, "改后(现行)", r[0])
    json.dump({"old": d_old, "new": d_new},
              open(HERE + r"\_tmp\t7_b1_端到端.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
