import json, sys
sys.path.insert(0, r"<SPINE_HOME>")
from 客户端 import Client
ops = json.load(open(r"<SPINE_HOME>\_ops.json", encoding="utf-8"))
if isinstance(ops, dict): ops = ops.get("ops") or ops
c = Client(owner="probe")
r = c.ops(ops)
c.close()
d = r.get("result") if isinstance(r.get("result"), dict) else r
print(json.dumps({"ok": d.get("ok"), "n": d.get("n"), "ok_n": d.get("ok_n"),
                  "steps": [{k: s.get(k) for k in ("i","do","ok","rc","why","at")} for s in (d.get("steps") or [])]},
                 ensure_ascii=False)[:1500])
