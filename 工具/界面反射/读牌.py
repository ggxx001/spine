# 读牌.py —— 用 UIA 名字读 UWP 蜘蛛纸牌牌面，不截图
import sys, json
import uiautomation as auto

WIN = "Solitaire & Casual Games"
w = auto.WindowControl(searchDepth=2, Name=WIN)
if not w.Exists(0.5):
    print(json.dumps({"ok": False, "why": "window not found"})); sys.exit(0)
items = []
def walk(node, depth=0):
    if depth > 8: return
    try:
        ch = node.GetChildren()
    except Exception:
        return
    for x in ch:
        try:
            nm = x.Name or ""
            ct = x.ControlTypeName or ""
        except Exception:
            continue
        if "牌" in nm and ct == "CustomControl":
            r = x.BoundingRectangle
            items.append({"name": nm, "x": (r.left + r.right)//2, "y": (r.top + r.bottom)//2, "w": r.right-r.left, "h": r.bottom-r.top})
        walk(x, depth+1)
walk(w)
if not items:
    print(json.dumps({"ok": False, "why": "no cards"})); sys.exit(0)
xs = sorted({i["x"] for i in items})
cols = []
for x in xs:
    if not cols or x - cols[-1][-1] > 60:
        cols.append([x])
    else:
        cols[-1].append(x)
def col_of(x):
    for k, g in enumerate(cols):
        if x in g: return k
    return -1
out = {}
for i in items:
    out.setdefault(col_of(i["x"]), []).append(i)
res = []
for k in sorted(out):
    cs = sorted(out[k], key=lambda i: i["y"])
    res.append([c["name"] for c in cs])
print(json.dumps({"ok": True, "cols": len(res), "board": res}, ensure_ascii=False))