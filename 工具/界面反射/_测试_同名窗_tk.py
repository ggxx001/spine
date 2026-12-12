# -*- coding: utf-8 -*-
"""两个同名窗口（都叫「同名窗测试」），用来验 elements/find 的自动择优。"""
import ctypes
import tkinter as tk

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

root = tk.Tk()
root.title("同名窗测试")
root.geometry("520x260+120+120")
tk.Label(root, text="A 窗口：我来证明同名也能自己挑", font=("Microsoft YaHei", 14)).pack(pady=40)

second = tk.Toplevel(root)
second.title("同名窗测试")
second.geometry("520x260+720+120")
tk.Label(second, text="B 窗口：另一个同名", font=("Microsoft YaHei", 14)).pack(pady=40)

root.mainloop()
