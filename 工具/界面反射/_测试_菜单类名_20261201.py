# -*- coding: utf-8 -*-
"""验 _far_kind 的「菜单/弹层」这一支（2026-12-01，t2）

为什么要单独验：真点击时按钮自己会有焦点框，near 总为 True，走不到 menu_popup 分支。
这一支只能拿一个确定在弹着的菜单直接问 _far_kind：类名是不是 #32768、判定是不是 menu_popup。

踩过的两个坑（都写进流程了）：
  1) tk.Menu.post 在 Windows 上是**阻塞**的（自己的模态消息循环）——坐标要先落盘再 post；
  2) 菜单是弹在被 post 的窗口上面；那个窗口不在前台时，探测点上是别的前台窗口（实测是
     Chrome_WidgetWin_1）。所以子进程先报 ready，外面把窗口置前，再发 GO 让它 post。

用法：python _测试_菜单类名_20261201.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.abspath(os.path.join(HERE, "..", "..", "_tmp"))
PT = os.path.join(TMP, "_菜单点.json")
READY = os.path.join(TMP, "_菜单窗_ready.flag")
GO = os.path.join(TMP, "_菜单窗_go.flag")
TITLE = "菜单类名"


def child():
    import ctypes
    import tkinter as tk
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    root = tk.Tk()
    root.title(TITLE)
    root.geometry("260x200+320+320")
    root.attributes("-topmost", True)
    m = tk.Menu(root, tearoff=0)
    for i in range(3):
        m.add_command(label="菜单项 %02d" % i)
    root.update_idletasks()
    with open(READY, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    state = {"posted": False}

    def watch():
        if state["posted"]:
            return
        if os.path.exists(GO):
            state["posted"] = True
            mx = root.winfo_rootx() + 40
            my = root.winfo_rooty() + 40
            # 先落盘再 post：post 之后这一行都执行不到
            with open(PT, "w", encoding="utf-8") as f:
                json.dump({"post": [mx, my], "probe": [mx + 50, my + 34]}, f, ensure_ascii=False)
            m.post(mx, my)      # 阻塞到菜单被关掉
            return
        root.after(100, watch)

    root.after(200, watch)
    root.after(15000, root.destroy)
    root.mainloop()


def main():
    if "--child" in sys.argv:
        child()
        return 0
    for p in (PT, READY, GO):
        try:
            os.remove(p)
        except Exception:
            pass
    proc = subprocess.Popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "--child"],
                            cwd=HERE)
    try:
        t0 = time.time()
        while time.time() - t0 < 12 and not os.path.exists(READY):
            time.sleep(0.2)
        if not os.path.exists(READY):
            print(json.dumps({"ok": False, "why": "菜单窗没起来"}, ensure_ascii=False))
            return 2
        spec = importlib.util.spec_from_file_location("spine_mod", os.path.join(HERE, "脊髓统.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.argv = ["脊髓统.py"]
        spec.loader.exec_module(mod)
        mod.focus_window(TITLE)      # 把被测窗口置前，否则探测点上是别的前台窗口
        time.sleep(0.5)
        with open(GO, "w", encoding="utf-8") as f:
            f.write("1")
        pt = None
        t0 = time.time()
        while time.time() - t0 < 8:
            if os.path.exists(PT):
                with open(PT, encoding="utf-8") as f:
                    pt = json.load(f)
                break
            time.sleep(0.2)
        if not pt:
            print(json.dumps({"ok": False, "why": "菜单没弹出来（没读到点位）"}, ensure_ascii=False))
            return 2
        time.sleep(0.6)
        cls = mod._class_at_point(*pt["probe"])
        kind, cls2 = mod._far_kind({"far": {"center": pt["probe"], "significant": True,
                                           "changed_px": 500}}, {})
        out = {"probe": pt["probe"], "class_at_probe": cls, "far_kind": kind,
               "far_class": cls2, "pass": bool(kind == "menu_popup" and cls == "#32768")}
        print(json.dumps(out, ensure_ascii=False))
        with open(os.path.join(TMP, "菜单类名_结果.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        return 0 if out["pass"] else 1
    finally:
        try:
            proc.terminate()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
