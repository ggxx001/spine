# -*- coding: utf-8 -*-
"""远端变化测试窗：点左下按钮 → 右上角远处那行大字变一下（同一窗口内，变化离落点很远）。
用来验 click 回执的 diff_center / diff_distance / diff_far_from_target。
"""
import tkinter as tk
import ctypes
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

root = tk.Tk()
root.title("远端变化")
root.geometry("900x700+260+200")
root.attributes("-topmost", True)
state = {"n": 0}
lab = tk.Label(root, text="远处变化 #0", font=("Microsoft YaHei", 26), fg="#123456")
lab.place(x=560, y=40)


def bump():
    state["n"] += 1
    lab.configure(text="远处变化 #%d" % state["n"])


tk.Button(root, text="点我改远处", font=("Microsoft YaHei", 12), command=bump).place(x=80, y=560)
tk.Label(root, text="按钮在左下，变化在右上").place(x=80, y=620)
root.mainloop()
