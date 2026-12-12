# -*- coding: utf-8 -*-
"""评测靶窗.py —— 给「真实点击评测」当靶子的 Tk 窗口。

2026-11-22 两版：
  v1 用菜单栏（文件/编辑/帮助）当目标 → 失败。词级 OCR 返回的是**单字**，
     并且「编辑」被认成「帮期」、帮助完全没认出——菜单栏只有 12px 高，识别率太低。
  v2（当前）用**大号按钮**当目标，且验证改用最硬的证据：
     点中按钮 → 窗口里的文本框追加一行 "hit: <名字>"，可以从外部读到。

用法：
  python 评测靶窗.py --autoclose 900
"""
import os, sys, time

NAMES = ["新建文件", "打开目录", "保存结果", "运行检查"]


def main():
    import tkinter as tk
    root = tk.Tk()
    root.title("脊髓评测靶窗")
    root.geometry("820x560+240+150")

    tk.Label(root, text="脊髓评测靶窗", font=("Microsoft YaHei", 18)).pack(pady=(18, 4))
    tk.Label(root, text="这块窗属于界面评测专用靶子", font=("Microsoft YaHei", 10)).pack()

    btn_frame = tk.Frame(root)
    btn_frame.pack(pady=18)

    log = tk.Text(root, height=12, width=72, font=("Consolas", 11))
    log.pack(pady=10)

    HITFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "_tmp", "_click_eval", "hits.log")

    def mark(name):
        # 2026-11-22：除了写界面文本，还**写文件**。
        # 原打算从界面 OCR 读 "hit: xxx"，但实测 OCR 只认出 "hit:"、"运行检查" 四个字没认出来，
        # 于是每次点击都被判失败——其实点击是成功的。用文件当证据最硬。
        log.insert("end", "hit: %s\n" % name)
        log.see("end")
        try:
            os.makedirs(os.path.dirname(os.path.abspath(HITFILE)), exist_ok=True)
            with open(HITFILE, "a", encoding="utf-8") as fh:
                fh.write("%s %d\n" % (name, int(time.time() * 1000)))
        except Exception:
            pass

    for i, nm in enumerate(NAMES):
        b = tk.Button(btn_frame, text=nm, font=("Microsoft YaHei", 20), width=11, height=2,
                      command=lambda n=nm: mark(n))
        b.grid(row=i // 2, column=i % 2, padx=14, pady=10)

    root.after(300, lambda: log.insert("end", "ready\n"))

    if "--autoclose" in sys.argv:
        sec = int(sys.argv[sys.argv.index("--autoclose") + 1])
        root.after(sec * 1000, root.destroy)

    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
