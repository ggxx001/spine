# -*- coding: utf-8 -*-
"""验证 REFLEX_NO_EDGE 在 locate_best 里真的生效。
做法：从样图切一块模板，再做一个「负片版」（颜色全反、边缘结构完全一致）。
  - 原色模板 → color 能中
  - 负片模板 → color 必挂，edge 可能中
于是：
  不设开关 → 应该走 template_edge
  设 REFLEX_NO_EDGE=1 → 应该不再试 edge（结果变成 None 或 heuristic）
"""
import importlib.util, json, os, sys
import numpy as np, cv2

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
spec = importlib.util.spec_from_file_location("sy", os.path.join(HERE, "手眼.py"))
sy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sy)

SHOT = os.path.join(HERE, "_自检样图.png")
if not os.path.exists(SHOT):
    print("样图不存在，先跑 自检.py"); sys.exit(2)
# cv2.imread 读不了中文路径，走 numpy + imdecode（和 脊髓.py 的 imread_u 同一做法）
img = cv2.imdecode(np.fromfile(SHOT, dtype=np.uint8), cv2.IMREAD_COLOR)
if img is None:
    print("样图读不到:", SHOT); sys.exit(2)
h, w = img.shape[:2]
x, y, tw, th = w // 3, h // 3, 120, 80
crop = img[y:y + th, x:x + tw]
tpl_ok = os.path.join(HERE, "_tpl_orig.png")
tpl_neg = os.path.join(HERE, "_tpl_neg.png")
def imwrite_u(path, im):
    ok, buf = cv2.imencode(".png", im)
    if ok:
        buf.tofile(path)
    return ok

imwrite_u(tpl_ok, crop)
imwrite_u(tpl_neg, 255 - crop)

def run(tpl, no_edge):
    old = os.environ.get("REFLEX_NO_EDGE")
    if no_edge:
        os.environ["REFLEX_NO_EDGE"] = "1"
    else:
        os.environ.pop("REFLEX_NO_EDGE", None)
    try:
        r = sy.locate_best(SHOT, tpl, None)
    finally:
        if old is None:
            os.environ.pop("REFLEX_NO_EDGE", None)
        else:
            os.environ["REFLEX_NO_EDGE"] = old
    return r

print("== 原色模板（color 应该中）==")
a = run(tpl_ok, False); print("  不设开关:", json.dumps(a, ensure_ascii=False)[:120])
b = run(tpl_ok, True);  print("  设 NO_EDGE:", json.dumps(b, ensure_ascii=False)[:120])

print("\n== 负片模板（color 必挂，edge 可能中）==")
c = run(tpl_neg, False); print("  不设开关:", json.dumps(c, ensure_ascii=False)[:150])
d = run(tpl_neg, True);  print("  设 NO_EDGE:", json.dumps(d, ensure_ascii=False)[:150])

ok = True
if not a or a.get("src") != "template_color":
    print("  ✗ 原色模板没走 color"); ok = False
if c and c.get("src") == "template_edge":
    if d and d.get("src") == "template_edge":
        print("  ✗ 设了 NO_EDGE 仍然走了 edge —— 接线没修好"); ok = False
    else:
        print("  ✓ NO_EDGE 生效：不设时走 edge，设了就不走")
else:
    print("  ! 负片模板没走到 edge（color 之外没有命中），这轮区分不出开关是否生效")
    print("    不设:", (c or {}).get("src"), " 设了:", (d or {}).get("src"))
for f in (tpl_ok, tpl_neg):
    try: os.remove(f)
    except Exception: pass
# 自检.py 消费用：最后一行输出 JSON
print(json.dumps({"ok": bool(ok), "no_edge_works": bool(c and c.get("src") == "template_edge" and not (d and d.get("src") == "template_edge"))}, ensure_ascii=False))
sys.exit(0 if ok else 1)
