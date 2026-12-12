import importlib.util,json,os,sys,time
HERE=r"D:\嘎嘎大鱼\工具\界面反射"
sys.path.insert(0,HERE)
import 测试_兼容矩阵 as MT
import tkinter as tk
spec=importlib.util.spec_from_file_location("sui_gs2",os.path.join(HERE,"脊髓统.py"))
SP=importlib.util.module_from_spec(spec); sys.modules["sui_gs2"]=SP; spec.loader.exec_module(SP)
hits=os.path.join(r"D:\嘎嘎大鱼\_tmp\_gate_struct","probe_hits2.jsonl")
t=MT.Target(hits); t.pump(0.8)
e=tk.Entry(t.root,width=24); e.insert(0,"gate"); e.place(x=8,y=int(MT.CANVAS_H)-26)
t.root.update(); t.root.focus_force(); e.focus_set(); t.root.update()
print("fg", hex(SP._fg_hwnd() or 0), "target hwnd", hex(MT.win_box(t.title)[0]))
print("focused_info", json.dumps(SP.focused_info(),ensure_ascii=False)[:300])
print("is_edit", SP.is_edit(SP.focused_info()))
# 试：先聚焦窗口再聚焦 entry
SP.focus_window(t.title); time.sleep(0.2); t.root.focus_force(); e.focus_set(); t.root.update(); time.sleep(0.2)
print("after re-focus:", json.dumps(SP.focused_info(),ensure_ascii=False)[:300])
try: t.close()
except Exception: pass
