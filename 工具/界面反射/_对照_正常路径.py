import json,io
def objs(p):
    out=[]
    for line in io.open(p,encoding="utf-8",errors="replace"):
        line=line.strip()
        if line.startswith("{") and '"contract": "spine-receipt/1"' in line:
            try: out.append(json.loads(line))
            except Exception: pass
    return out
before=objs("_基线_租约三态_改前.log"); after=objs("_改后_租约三态.log")
VOLE={"ms","prof","daemon","step"}
def pick(lst):
    for r in lst:
        if r.get("state")=="ok" and r.get("ok") is True and "lease_warn" not in r and "lease_warns" not in r:
            return r
print("改前 receipt 条数:",len(before)," 有 lease_warn 的:",sum(1 for r in before if "lease_warn" in r))
print("改后 receipt 条数:",len(after)," 有 lease_warn 的:",sum(1 for r in after if "lease_warn" in r))
b,a=pick(before),pick(after)
print("匹配到 改前:",bool(b)," 改后:",bool(a))
kb,ka=set(b or {}),set(a or {})
print("只改前有的键:",sorted(kb-ka))
print("只改后有的键:",sorted(ka-kb))
same=[];diff=[]
for k in sorted(kb&ka):
    if k in VOLE: continue
    (same if b[k]==a[k] else diff).append((k,b[k],a[k]) if b[k]!=a[k] else k)
print("逐条一致 %d 项:"%len(same))
for k in same: print("   %-14s = %r"%(k,b[k]))
print("值不同 %d 项:"%len(diff))
for k,x,y in diff: print("   %-14s 改前=%r 改后=%r"%(k,x,y))
