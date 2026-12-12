import io, json, os, tokenize
ROOT=r"D:\嘎嘎大鱼"
SKIP={".git","node_modules","__pycache__",".venv","venv","site-packages",".superworker","_tmp",".tmp",".idea",".vscode","models","素材","成片"}
RAW=("SendInput","mouse_event","SetCursorPos")
hits={}; err={}; n=0
for dp,dn,fn in os.walk(ROOT):
    dn[:]=[d for d in dn if d not in SKIP]
    for f in fn:
        if not f.endswith(".py"): continue
        p=os.path.join(dp,f); n+=1
        try:
            src=open(p,"rb").read()
            if len(src)>3_000_000: continue
            h=[]
            for t in tokenize.tokenize(io.BytesIO(src).readline):
                if t.string in RAW: h.append((t.start[0],t.string))
        except Exception as e:
            err[os.path.relpath(p,ROOT)]="%s"%type(e).__name__; continue
        if h: hits[os.path.relpath(p,ROOT)]=h
print(json.dumps({"scanned":n,"files":len(hits),"errors":len(err)},ensure_ascii=False))
for k in sorted(hits): print("HIT", k, hits[k][:4])
for k in sorted(err): print("ERR", k, err[k])
