# 只读 UIA，不动鼠标：列出每列的 x 中心、牌数、底牌名与矩形
import json
import uiautomation as auto
WIN = "Solitaire & Casual Games"
w = auto.WindowControl(searchDepth=1, Name=WIN)
rows = []
def walk(c, d=0):
    if d > 12: return
    try:
        for ch in c.GetChildren():
            nm = ch.Name or ""
            if ch.ControlTypeName == "CustomControl" and nm:
                r = ch.BoundingRectangle
                rows.append({"n": nm, "l": r.left, "t": r.top, "r": r.right, "b": r.bottom})
            walk(ch, d + 1)
    except Exception: pass
walk(w)
cards = [x for x in rows if "牌" in x["n"] and "牌组" not in x["n"] and "牌堆" not in x["n"]]
cards.sort(key=lambda c: (c["l"], c["t"]))
cols = []
for c in cards:
    if cols and abs(c["l"] - cols[-1][0]["l"]) < 40:
        cols[-1].append(c)
    else:
        cols.append([c])
out = []
for i, col in enumerate(cols, 1):
    col.sort(key=lambda c: c["t"])
    last = col[-1]
    out.append({"col": i, "x": (last["l"] + last["r"]) // 2, "n": len(col), "bottom": last["n"],
                "top_rect_y": last["t"], "bottom_rect_y": last["b"]})
print(json.dumps(out, ensure_ascii=False))
