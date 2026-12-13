import json, collections
p = r"D:\嘎嘎大鱼\运行\事件流.jsonl"
rows=[json.loads(l) for l in open(p,encoding="utf-8") if l.strip()]
real=[r for r in rows if not r.get("seq_bad")]
g=collections.defaultdict(list)
for i,r in enumerate(real): g[r.get("seq")].append((i,r))
multi={k:v for k,v in g.items() if len(v)>1}
print("real dup seq groups", len(multi), "extra", sum(len(v)-1 for v in multi.values()))
# shape signature: key order
sig=collections.Counter("|".join(list(r.keys())[:2]) for r in real)
print("keyorder top", sig.most_common(6))
# for dup groups, print pids and phases
k=sorted(multi)[:1]
for kk in list(multi)[:2]:
    print("--- seq", kk)
    for i,r in multi[kk]: print("   idx",i,r.get("ts"),r.get("phase"),r.get("verb"),"pid",r.get("pid"),"keys",list(r.keys())[:3])
# interleaving: dup rate by pid
pids=collections.Counter(r.get("pid") for r in real)
duprows=[r for kk,v in multi.items() for i,r in v]
print("dup-involved pids", collections.Counter(r.get("pid") for r in duprows).most_common(10))
