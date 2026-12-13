import io,difflib,re
def lines(p): return io.open(p,encoding="utf-8").read().splitlines(keepends=True)
for a,b in (("_before_20261213_序列.py","序列.py"),("_before_20261213_闸门.py","闸门.py")):
    d=list(difflib.unified_diff(lines(a),lines(b),a,b,n=0))
    hunks=[x.rstrip() for x in d if x.startswith("@@")]
    add=sum(1 for x in d if x.startswith("+") and not x.startswith("+++"))
    rm=sum(1 for x in d if x.startswith("-") and not x.startswith("---"))
    print("%s -> %s : %d hunks, +%d/-%d"%(a,b,len(hunks),add,rm))
    for h in hunks: print("   ",h)
def loc(p,pats):
    ls=lines(p)
    for pat in pats:
        for i,l in enumerate(ls,1):
            if pat in l: print("%-8s %-5d %s"%(p,i,l.rstrip()[:96])); break
loc("序列.py",["def _lease_gate","_lvd, _linfo = _lease_gate","r[\"lease_warns\"] = list(_warns)","def _step_prelude","def _step_close"])
loc("闸门.py",["GATE_KIND_LEASE = ","def guard_lease","def main("])
