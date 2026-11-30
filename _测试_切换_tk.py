# -*- coding: utf-8 -*-
"""一个能切换的窗口：给 click --elem-state 做真机样本（点了控件自己的状态会变）。"""
import tkinter as tk

try:
    import ctypes
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

root = tk.Tk()
root.title("切换测试")
root.geometry("460x260+700+300")
v = tk.BooleanVar(value=False)
cb = tk.Checkbutton(root, text="开关测试", variable=v, font=("Microsoft YaHei UI", 15))
cb.pack(pady=40)
lab = tk.Label(root, textvariable=v, font=("Microsoft YaHei UI", 13))
lab.pack()
root.mainloop()
