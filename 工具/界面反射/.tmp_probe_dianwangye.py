import importlib.util
spec = importlib.util.spec_from_file_location("tchk", r"D:\嘎嘎大鱼\工具\界面反射\测试_动作通道收口.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
b = open(r"D:\嘎嘎大鱼\工具\界面反射\点网页.py","rb").read()
sinks, meta = m.scan_bytes(b, "点网页.py")
print("sinks:", [(s["line"], s["func"], s["symbol"], s["kind"], s["own_gate"]) for s in sinks])
print("reach(main):", sorted(m._reach_lines(meta,"main")))
print("main span:", [(x["line"],x["end"]) for x in meta if x["name"]=="main"])
