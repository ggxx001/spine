import tkinter as tk
r = tk.Tk(); r.title("自绘区测试-3120"); r.geometry("520x260+300+260")
c = tk.Canvas(r, width=520, height=260, bg="#101820", highlightthickness=0); c.pack()
c.create_text(260, 60, text="自绘区三百一十二", fill="#f2b632", font=("Microsoft YaHei", 28, "bold"))
c.create_text(260, 130, text="K=3120.55   +1.2%", fill="#7fd1c0", font=("Consolas", 22, "bold"))
c.create_text(260, 200, text="涨跌  +38.12", fill="#ff6b6b", font=("Microsoft YaHei", 20))
r.mainloop()
