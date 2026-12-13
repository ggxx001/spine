import ast, io, sys
SITES = {
 "反射服务.py": [4267],
 "画面快环.py": [220],
 "动.py": [194],
 "快速点并验.py": [64],
 "点网页.py": [83,94],
 "探测路由.py": [62],
 "ax.py": [65],
 "脊髓统.py": [3104,3107],
}
base = r"D:\嘎嘎大鱼\工具\界面反射"
for fn, lines in SITES.items():
    p = base + "\\" + fn
    try:
        src = open(p, encoding="utf-8", errors="replace").read()
        tree = ast.parse(src)
    except Exception as e:
        print(fn, "ERR", e); continue
    funcs = [n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))]
    for ln in lines:
        best=None
        for f in funcs:
            lo=f.lineno; hi=getattr(f,"end_lineno",lo)
            if lo<=ln<=hi and (best is None or lo>best.lineno): best=f
        print(f"{fn}:{ln} -> {best.name if best else '<module>'}  [{best.lineno if best else '-'}-{getattr(best,'end_lineno','-')}]")
        if best is not None:
            body = src.splitlines()[ln-2:ln+3]
            print("    ctx:", " | ".join(x.strip() for x in body))
