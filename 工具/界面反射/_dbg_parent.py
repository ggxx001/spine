import json, sys
sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
import 场景 as S
import 元素 as ELEM
t = ELEM.match_target("询问游戏能力")
raw = ELEM.eval_js(t, S.JS_STRUCT)
if isinstance(raw, str):
    raw = json.loads(raw)
for i, b in enumerate(raw):
    print(i, "pidx=%d" % b.get("pidx", -1), (b.get("cls") or "")[:34].ljust(34), b.get("rect"), "nInt=%d" % b.get("nInt", 0), "|", b.get("sem") or "", "|", (b.get("aria") or "")[:16], "|", (b.get("txt") or "")[:18])
print("HINTS:", S.LABEL_HINTS)
