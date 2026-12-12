# -*- coding: utf-8 -*-
"""靶窗.py —— 自造一个普通 Win32 顶窗（tkinter），专给「语义层点窗口按钮」的自检弧当靶。
为什么不用 regedit：regedit.exe 的 manifest 是 requireAdministrator，一启动就弹 UAC，而脊髓在普通权限下既看不见也点不了 UAC（P0 停手）。记事本则没有 UIA 语义树。这个靶窗两者都不是。
用法：python 靶窗.py [标题] [存活秒数]
"""
import sys, tkinter as tk

title = sys.argv[1] if len(sys.argv) > 1 else "脊髓靶窗"
alive = float(sys.argv[2]) if len(sys.argv) > 2 else 90.0

root = tk.Tk()
root.title(title)
root.geometry("900x600+180+120")
root.minsize(400, 300)
tk.Label(root, text="脊髓自检靶窗\n最大化 / 还原 / 关闭 都应该点得到", font=("Microsoft YaHei UI", 14)).pack(expand=True)
root.after(int(alive * 1000), root.destroy)   # 兜底：到时自己关，绝不留在她桌面上
root.mainloop()
