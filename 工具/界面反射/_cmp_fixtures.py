# -*- coding: utf-8 -*-
"""四个既有序列夹具：改前(_before_序列.py) vs 改后(序列.py) 的输出签名对比。"""
import json, subprocess, sys, os
sys.stdout.reconfigure(encoding="utf-8")
FIX = ["_测试_序列_断言.json", "_测试_序列_断言失败.json", "_测试_序列_恢复.json", "_测试_序列_回溯.json"]

def run(prog, fx):
    p = subprocess.run([sys.executable, prog, fx], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = []
    for ln in ((p.stdout or "") + "\n" + (p.stderr or "")).splitlines():
        s = ln.strip()
        if not s:
            continue
        if s[0] == "{":
            try:
                o = json.loads(s)
            except Exception:
                lines.append("RAW " + s[:80]); continue
            lines.append(json.dumps({k: o.get(k) for k in ("step", "kind", "ok", "why", "state", "executed", "changed", "cls", "gate", "human_required") if k in o}, ensure_ascii=False, sort_keys=True))
        else:
            lines.append(s)
    return p.returncode, lines

bad = 0
for fx in FIX:
    ra, la = run("_before_序列.py", fx)
    rb, lb = run("序列.py", fx)
    same = (ra == rb) and (la == lb)
    print("%-28s rc %d/%d  lines %d/%d  %s" % (fx, ra, rb, len(la), len(lb), "SAME" if same else "DIFF"))
    if not same:
        bad += 1
        import difflib
        for d in list(difflib.unified_diff(la, lb, "before", "after", lineterm=""))[:24]:
            print("   " + d[:240])
print(json.dumps({"fixtures": len(FIX), "diff": bad}, ensure_ascii=False))
sys.exit(1 if bad else 0)
