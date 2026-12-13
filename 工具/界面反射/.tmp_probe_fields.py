import importlib.util, json, os
spec = importlib.util.spec_from_file_location("tchk", r"D:\嘎嘎大鱼\工具\界面反射\测试_动作通道收口.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
canon = r"D:\嘎嘎大鱼\工具\界面反射"
anchors = [("反射服务.py","_run_job"),("画面快环.py","send_vk"),("动.py","main"),
           ("快速点并验.py","click"),("点网页.py","main"),("探测路由.py","main"),("ax.py","click")]
for fn, fname in anchors:
    b = open(os.path.join(canon, fn), "rb").read()
    sinks, meta = m.scan_bytes(b, fn)
    sp = [x for x in meta if x["name"] == fname]
    reach = m._reach_lines(meta, fname) if sp else set()
    hits = sorted(s["line"] for s in sinks if s["line"] in reach)
    print("%-14s %-8s spans=%s gate=%s gate_lines=%s hits=%s" % (
        fn, fname, [(x["line"], x["end"]) for x in sp],
        [x["gate"] for x in sp], [x["gate_lines"] for x in sp], hits))
t = open(os.path.join(canon, "反射服务.py"), encoding="utf-8", errors="replace").read()
print("literal in file:", 't.get("script")' in t, "| subprocess.run(cmd:", "subprocess.run(cmd" in t)
i = t.find('t.get("script")'); print("ctx:", repr(t[i-120:i+80]))
b = open(os.path.join(canon, "脊髓统.py"), "rb").read(); s2, m2 = m.scan_bytes(b, "脊髓统.py")
gc = [x for x in m2 if x["name"] == "guard_common"]
print("guard_common:", [(x["line"], x["end"], x["gate"], x["gate_lines"]) for x in gc])
src = b.decode("utf-8","replace").splitlines()
if gc:
    body = "\n".join(src[gc[0]["line"]-1:gc[0]["end"]])
    print("  --allow-now in body:", "--allow-now" in body, "| SPINE_IDLE_MIN in body:", "SPINE_IDLE_MIN" in body)
