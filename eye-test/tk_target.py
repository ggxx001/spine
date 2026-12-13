# -*- coding: utf-8 -*-
import tkinter as tk
r = tk.Tk()
r.title("GAGA-HAND-TEST")
r.geometry("900x420+500+300")
r.configure(bg="#1b1b1f")
t = tk.Text(r, bg="#101014", fg="#e8e8f0", insertbackground="#ffd166", font=("Consolas", 20), bd=0)
t.pack(fill="both", expand=True, padx=18, pady=18)
t.focus_set()
r.after(90000, r.destroy)
r.mainloop()
