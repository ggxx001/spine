# 挖掘.py —— 脊髓的「自主分析」：从操作序列里挖频繁模式 + 做异常检测（不需要 torch）
import os, json, time, collections, statistics
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
KEEP = ("arc", "sequence", "run", "train", "input", "autonomy")   # 背景事件（vision-watch/observe）不参与挖模式
OUT = os.path.join(BASE, "维护日志", "挖掘-%s.json" % time.strftime("%Y%m%d-%H%M"))

def load():
    rows = []
    for line in open(DATA, encoding="utf-8"):
        line = line.strip()
        if not line: continue
        try: rows.append(json.loads(line))
        except Exception: pass
    rows = [r for r in rows if r.get("kind") in KEEP]
    rows.sort(key=lambda r: r.get("ts") or "")
    return rows

def main():
    rows = load()
    seq = [(r.get("kind"), r.get("name") or r.get("task") or "") for r in rows]
    # 1) 频繁 n-gram（n=2,3），只留出现 >=3 次且不全相同的
    pats = collections.Counter()
    for n in (2, 3):
        for i in range(len(seq) - n):
            win = seq[i:i+n]
            if len({w[0] for w in win}) == 1 and n >= 3: continue
            pats[tuple(w[0] for w in win)] += 1
    top = [{"pattern": list(p), "count": c} for p, c in pats.most_common(10) if c >= 3]
    # 2) 异常检测：按 (kind,name) 的耗时 z-score
    by = collections.defaultdict(list)
    for r in rows:
        if r.get("ms"): by[(r.get("kind"), str(r.get("name"))[:30])].append(r.get("ms"))
    anomalies = []
    for k, vals in by.items():
        if len(vals) < 8: continue
        mu, sd = statistics.mean(vals), statistics.pstdev(vals)
        if sd <= 0: continue
        for v in vals[-5:]:
            z = (v - mu) / sd
            if abs(z) >= 3:
                anomalies.append({"key": list(k), "value": v, "mean": int(mu), "z": round(z, 2)})
                break
    # 3) 失败率突增：按 kind 最近 20 次 vs 历史
    fails = collections.defaultdict(lambda: [0, 0])
    for r in rows[-200:]:
        k = r.get("kind"); fails[k][0] += 0 if r.get("ok") else 1; fails[k][1] += 1
    fail_rates = {k: round(v[0] / v[1], 3) for k, v in fails.items() if v[1] >= 5}
    out = {"rows": len(rows), "frequent": top[:8], "anomalies": anomalies[:8], "fail_rates": fail_rates}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"rows": len(rows), "frequent": len(top), "anomalies": len(anomalies),
                      "top": top[:3], "anom": anomalies[:3], "file": OUT}, ensure_ascii=False)[:1000])
    return 0

if __name__ == "__main__":
    import sys; sys.exit(main())