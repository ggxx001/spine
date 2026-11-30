# 沉淀.py v2 —— 把记忆分成 A/B/C，只为 A 类生成「规则草案」（不直接写库）
import os, sys, json, re, sqlite3, time
DB = r"<WORKSPACE>\.dsh-meow\memory.db"
RULES = r"<SPINE_HOME>\反射规则.json"
OUT = r"<WORKSPACE>\维护日志\沉淀草案-%s.json" % time.strftime("%Y%m%d-%H%M")

MECH = re.compile(r"(UTF-8|BOM|编码|超时|timeout|exit code|退出码|路径|pwsh|python\b|reg add|taskkill|必须|否则|会报|报错|坑)")
JUDGE = re.compile(r"(先看|再谈|判据|判断|口径|优先|不要|别把|应该)")

def cls(text):
    if MECH.search(text) and not JUDGE.search(text[:80]): return "A"
    if JUDGE.search(text): return "B"
    return "C"

def main():
    rows = []
    for table in ("lesson", "fact", "rules"):
        try:
            con = sqlite3.connect(DB)
            for i, c in con.execute("SELECT id, content FROM %s WHERE status='active'" % table):
                if c: rows.append({"level": table, "id": i, "content": c})
            con.close()
        except Exception: pass
    try:
        existing = json.load(open(RULES, encoding="utf-8")).get("rules", [])
    except Exception:
        existing = []
    ex_ids = {r.get("id") for r in existing}
    buckets = {"A": [], "B": [], "C": []}
    for r in rows:
        buckets[cls(r["content"])].append(r)
    drafts = []
    for r in buckets["A"][:40]:
        head = r["content"][:40].replace("\n", " ")
        rid = "mem-" + r["id"][:8]
        if rid in ex_ids: continue
        drafts.append({"id": rid, "source": r["id"], "level": r["level"],
                       "require": [r["content"][:110]], "why": head})
    json.dump({"A": len(buckets["A"]), "B": len(buckets["B"]), "C": len(buckets["C"]),
               "drafts": drafts}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"A": len(buckets["A"]), "B": len(buckets["B"]), "C": len(buckets["C"]),
                      "drafts": len(drafts), "file": OUT,
                      "sample": [d["why"] for d in drafts[:6]]}, ensure_ascii=False)[:1200])
    return 0

if __name__ == "__main__": sys.exit(main())