import sys
try:
    import uiautomation as auto
except Exception as e:
    print("no uiautomation:", e); sys.exit(0)
h = 49353010
w = auto.ControlFromHandle(h)
print("root:", w.ControlTypeName, repr(w.Name), repr(w.ClassName))
def walk(el, d=0, out=None, cap=500):
    if out is None: out=[]
    if len(out)>cap: return out
    out.append("  "*d + el.ControlTypeName + " " + repr(el.Name)[:40] + " cls=" + repr(el.ClassName))
    for c in el.GetChildren():
        walk(c, d+1, out, cap)
    return out
# control view
cv = walk(w, 0, [])
print("== python GetChildren 节点数:", len(cv))
for line in cv[:40]: print(line)
