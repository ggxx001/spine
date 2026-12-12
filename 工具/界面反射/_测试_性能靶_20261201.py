# -*- coding: utf-8 -*-
"""性能靶：点按钮就改自己的字，保证每次点击落点区域都有真实变化（走 act 的快速路径）。
用法：python -X utf8 _测试_性能靶_20261201.py start   （子进程常驻，标题「性能靶」）
      python -X utf8 _测试_性能靶_20261201.py stop
"""
import ctypes
import json
import os
import subprocess
import sys
import time

TITLE = "性能靶"
FLAG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp_perf_target.pid")


def _app():
    import tkinter as tk
    root = tk.Tk()
    root.title(TITLE)
    root.geometry("380x220+520+300")
    root.attributes("-topmost", True)
    n = {"v": 0}

    def bump():
        n["v"] += 1
        btn.config(text="近处 #%d" % n["v"])

    btn = tk.Button(root, text="近处 #0", width=14, height=2, command=bump)
    btn.place(x=110, y=40)
    tk.Label(root, text="点按钮改字 = 落点必有变化", font=("Microsoft YaHei", 10)).place(x=90, y=150)
    root.mainloop()


def _pid_alive(pid):
    try:
        out = subprocess.check_output(["tasklist", "/FI", "PID eq %d" % pid], text=True,
                                      stderr=subprocess.DEVNULL, encoding="mbcs", errors="ignore")
        return str(pid) in out
    except Exception:
        return False


def cmd_start():
    p = subprocess.Popen([sys.executable, "-X", "utf8", __file__, "run"],
                         creationflags=0x00000008, close_fds=True)
    open(FLAG, "w").write(str(p.pid))
    for _ in range(60):
        time.sleep(0.25)
        try:
            u = ctypes.windll.user32
            h = u.FindWindowW(None, TITLE)
            if h:
                print(json.dumps({"ok": True, "pid": p.pid, "hwnd": int(h)}, ensure_ascii=False))
                return 0
        except Exception:
            pass
    print(json.dumps({"ok": False, "pid": p.pid}, ensure_ascii=False))
    return 1


def cmd_stop():
    try:
        pid = int(open(FLAG).read().strip())
    except Exception:
        pid = 0
    if pid and _pid_alive(pid):
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    try:
        os.remove(FLAG)
    except Exception:
        pass
    print(json.dumps({"ok": True, "killed": pid}, ensure_ascii=False))
    return 0


def cmd_state():
    u = ctypes.windll.user32
    h = int(u.FindWindowW(None, TITLE) or 0)
    print(json.dumps({"hwnd": h, "alive": bool(h)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else "state"
    if c == "run":
        _app()
    elif c == "start":
        sys.exit(cmd_start())
    elif c == "stop":
        sys.exit(cmd_stop())
    else:
        sys.exit(cmd_state())
