import ast
p=r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py"
src=open(p,encoding="utf-8",errors="replace").read()
tree=ast.parse(src)
funcs=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
for ln in (5000,5010,5028):
    best=None
    for f in funcs:
        lo=f.lineno; hi=getattr(f,"end_lineno",lo)
        if lo<=ln<=hi and (best is None or lo>best.lineno): best=f
    print(ln, "->", best.name if best else "<module>", best.lineno if best else "", getattr(best,"end_lineno","") if best else "")
