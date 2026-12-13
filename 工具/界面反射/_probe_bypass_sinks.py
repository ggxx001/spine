# -*- coding: utf-8 -*-
import importlib.util, sys, os
p = r"D:\嘎嘎大鱼\工具\界面反射\测试_动作通道收口.py"
spec = importlib.util.spec_from_file_location("tclose", p)
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
base = r"D:\嘎嘎大鱼\工具\界面反射"
FILES = ["反射服务.py","画面快环.py","动.py","快速点并验.py","点网页.py","探测路由.py","ax.py","脊髓统.py"]
for fn in FILES:
    data = open(os.path.join(base,fn),"rb").read()
    sinks, metas = t.scan_bytes(data, fn)
    print("="*70); print(fn, "sinks=",len(sinks))
    byf = {}
    for s in sinks: byf.setdefault(s["func"], []).append((s["line"], s["kind"], s["symbol"], s["own_gate"]))
    for k,v in byf.items(): print("   SINK", k, v[:8])
    gm = {m["name"]: (m["line"], m["end"], m.get("gate_lines")) for m in metas if m.get("gate_lines")}
    for k,v in sorted(gm.items(), key=lambda x:x[1][0]):
        print("   GATE", k, v)
    for cand in ("do_POST","_run_job","send_vk","main","click","_gate_args","guard_common","_fast_dbl"):
        r = t._reach_lines(metas, cand)
        hh = sorted(ln for ln in {s["line"] for s in sinks} if ln in r)
        if hh: print("   REACH", cand, "hits", hh)
