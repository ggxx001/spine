# 实验汇总.py —— 读 实验数据.jsonl，出论文能用的表（成功率/耗时/次数）
import json, os, sys, collections
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")

def main():
    if not os.path.exists(DATA): print("还没有实验数据"); return 1
    rows = [json.loads(l) for l in open(DATA, encoding="utf-8") if l.strip()]
    by = collections.defaultdict(list)
    for r in rows: by[(r["kind"], r["name"])].append(r)
    print("总记录：%d 条" % len(rows))
    print("%-6s %-22s %4s %6s %10s %10s" % ("kind", "name", "次数", "成功", "平均ms", "成功率"))
    for (kind, name), rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        ok = sum(1 for r in rs if r["ok"])
        ms = sum(r["ms"] for r in rs) / len(rs)
        print("%-6s %-22s %4d %6d %10.0f %9.0f%%" % (kind, name[:22], len(rs), ok, ms, 100.0 * ok / len(rs)))
    return 0

if __name__ == "__main__": sys.exit(main())