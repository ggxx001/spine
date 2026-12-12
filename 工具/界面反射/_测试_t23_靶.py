# -*- coding: utf-8 -*-
"""t23 靶窗：480×300，底色/文字按 _tmp/t23_toggle.txt 里的数字变（由测试脚本推进）。

用文件推进而不是自动闪，是为了「抓 A → 推一格 → 抓 B」可控，两帧一定有差。
"""
import ctypes
import os
import tkinter as tk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

TOG = r"D:\嘎嘎大鱼\工具\_tmp\t23_toggle.txt"
COLS = [("#c81e1e", "#ffffff"), ("#1e8b3e", "#ffffff"), ("#1a3f9e", "#ffffff"),
        ("#a63d00", "#ffffff")]

root = tk.Tk()
root.title("T23靶")
root.geometry("480x300+420+360")
root.attributes("-topmost", True)
lab = tk.Label(root, text="T23 靶 #0", bg=COLS[0][0], fg=COLS[0][1],
               font=("Microsoft YaHei", 30))
lab.pack(fill="both", expand=True)
STATE = {"v": None}


def poll():
    try:
        v = open(TOG, encoding="utf-8").read().strip()
    except Exception:
        v = ""
    if v != STATE["v"]:
        STATE["v"] = v
        try:
            i = int(v)
        except Exception:
            i = 0
        c = COLS[i % len(COLS)]
        lab.configure(bg=c[0], fg=c[1], text="T23 靶 #%d" % i)
        # 注意：这里别再 root.lift()。靶窗和浮层都带 -topmost，lift 会把靶窗提到浮层之上，
        # 「外部浮层压住变化区」这个现场就没了（实测：lift 之后 foreign=0、127 点全归靶自己）。
    root.after(80, poll)


poll()
root.mainloop()
