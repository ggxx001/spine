import json,os,subprocess,sys,time
sys.path.insert(0,r"D:\嘎嘎大鱼\工具\界面反射")
import 测试_兼容矩阵 as MT
import tkinter as tk
hits=os.path.join(r"D:\嘎嘎大鱼\_tmp\_gate_struct","probe_hits.jsonl")
os.makedirs(os.path.dirname(hits),exist_ok=True)
t=MT.Target(hits); t.pump(0.8)
e=tk.Entry(t.root,width=24); e.insert(0,"gate"); e.place(x=8,y=int(MT.CANVAS_H)-26)
t.root.update(); t.root.focus_force(); e.focus_set(); t.root.update()
time.sleep(0.3); t.root.update()
print("fg==", ctypes_fg:=None)
out=subprocess.run([sys.executable,"脊髓统.py","focus"],capture_output=True,text=True,encoding="utf-8",errors="replace")
print(out.returncode, out.stdout[-400:], out.stderr[-200:])
try: t.close()
except Exception: pass
