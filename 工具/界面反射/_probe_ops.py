import json, sys
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
from 客户端 import Client
ops = json.load(open(r"D:\嘎嘎大鱼\工具\界面反射\_ops.json", encoding="utf-8"))
if isinstance(ops, dict): ops = ops.get("ops") or ops
c = Client(owner="probe")
r = c.ops(ops)
c.close()
d = r.get("result") if isinstance(r.get("result"), dict) else r
print(json.dumps({"ok": d.get("ok"), "n": d.get("n"), "ok_n": d.get("ok_n"),
                  "steps": [{k: s.get(k) for k in ("i","do","ok","rc","why","at")} for s in (d.get("steps") or [])]},
                 ensure_ascii=False)[:1500])
