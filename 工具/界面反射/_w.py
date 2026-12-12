import importlib.util, json, os, sys
p = json.loads(sys.stdin.buffer.read().decode("utf-8"))
spec = importlib.util.spec_from_file_location("tgt", os.path.join(p["here"], p["file"]))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
win = {"hwnd": p["hwnd"], "cls": p.get("win_cls") or "", "title": p.get("title") or "",
       "rect": p.get("rect") or [0, 0, 0, 0]}
nodes, diag, err = m.py_uia_find(win, p.get("name"), p.get("type"), p.get("cls_opt"),
                                 budget_ms=p.get("budget_ms") or 1500,
                                 from_desktop=bool(p.get("from_desktop")))
sys.stdout.write("__JSON__" + json.dumps({"nodes": nodes, "diag": diag, "err": err},
                                        ensure_ascii=False, default=str) + "\n")
