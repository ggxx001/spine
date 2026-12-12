# -*- coding: utf-8 -*-
"""diff 分区三例测试窗（2026-12-01）

三例对应任务 t2 的三个误报来源：
  A 近处变（按钮自己的文字变）——落点 160×120 里就看见变化，旧代码会跳过整窗比较，
    于是 window_diff.bbox=[0,0,0,0] 却仍算出 center（窗口左上角）→ diff_far=true。
  B 远处变（点左下按钮，右上角大字变）——真·远端变化，点击本身是对的。
  C 菜单展开（点按钮 → 菜单在窗口另一处弹出）——变化不在落点，但也是这次点击该有的结果。

窗口会把「控件屏幕坐标」写到 _tmp_diff_cases.json，供 _测试_diff分区_20261201.py 读。
"""
import ctypes
import json
import os
import sys
import tkinter as tk

try:
    # 必须开：否则 winfo_rootx 给的是逻辑像素（150% 缩放下差 1.5 倍），
    # 脊髓的 --x/--y 是物理像素，坐标会整体飘掉。
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "_tmp", "_diff三例_坐标.json")

root = tk.Tk()
root.title("差异三例")
root.geometry("900x700+240+140")
root.attributes("-topmost", True)
state = {"n": 0}

far_lab = tk.Label(root, text="远处变化 #0", font=("Microsoft YaHei", 26), fg="#123456")
far_lab.place(x=520, y=40)


def bump_far():
    state["n"] += 1
    far_lab.configure(text="远处变化 #%d" % state["n"])


near_state = {"n": 0}


def bump_near():
    near_state["n"] += 1
    btn_near.configure(text="近处 #%d" % near_state["n"])


def _drop(m):
    try:
        m.unpost()
        m.destroy()
    except Exception:
        pass


def open_menu():
    m = tk.Menu(root, tearoff=0)
    for i in range(14):
        m.add_command(label="菜单项 %02d" % i)
    # 菜单在窗口右上区域弹出，离按钮很远（模拟工具条下拉/弹层不在落点附近）
    m.post(root.winfo_rootx() + 640, root.winfo_rooty() + 120)
    # 2.5s 后自己收起：不然会一直挂着，下一例的整窗比较里全是这个菜单（第一版就是这样翻车的）
    root.after(2500, lambda: _drop(m))


def open_menu_far():
    """D：小号菜单弹在窗口左上，离按钮 ~700px——用来验「菜单类 → 不报坐标偏了」这一支。
    项数故意只 3 条：菜单一大，总会有一部分伸进落点 ±250px 的邻域，就分不出 near/far 了。
    """
    m = tk.Menu(root, tearoff=0)
    for i in range(3):
        m.add_command(label="远端菜单项 %02d" % i)
    m.post(root.winfo_rootx() + 40, root.winfo_rooty() + 40)
    root.after(2500, lambda: _drop(m))


btn_near = tk.Button(root, text="近处 #0", font=("Microsoft YaHei", 12), width=14, command=bump_near)
btn_near.place(x=70, y=560)
btn_far = tk.Button(root, text="点我改远处", font=("Microsoft YaHei", 12), width=14, command=bump_far)
btn_far.place(x=330, y=560)
btn_menu = tk.Button(root, text="弹出菜单", font=("Microsoft YaHei", 12), width=14, command=open_menu)
btn_menu.place(x=590, y=560)
btn_menu_far = tk.Button(root, text="弹远菜单", font=("Microsoft YaHei", 12), width=12, command=open_menu_far)
btn_menu_far.place(x=760, y=560)
tk.Label(root, text="A 近处：按钮文字自己变 ｜ B 远处：右上角大字变 ｜ C 菜单：窗口另一处弹出 ｜ D 弹远菜单").place(x=70, y=630)


def dump_coords():
    root.update_idletasks()
    def c(w):
        return [w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2]
    data = {"title": "差异三例", "hwnd": root.winfo_id(),
            "root": [root.winfo_rootx(), root.winfo_rooty()],
            "near": c(btn_near), "far": c(btn_far), "menu": c(btn_menu),
            "menu_far": c(btn_menu_far),
            "near_label": [near_state["n"]], "pid": os.getpid()}
    try:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception as e:
        print("write coords failed: %s" % e)
    root.after(700, dump_coords)


root.after(700, dump_coords)
root.mainloop()
