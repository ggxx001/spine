# 汇总报表.py —— 把实验数据 + 策略状态汇成一张 markdown 表（论文/日报都能用）
import json, os, sys, time, collections
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
POLICY = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼", "_policy.json")

def load():
    if not os.path.exists(DATA): return []
    rows = []
    for line in open(DATA, encoding="utf-8"):
        line = line.strip()
        if not line: continue
        try: rows.append(json.loads(line))
        except Exception: pass
    return rows

def main():
    rows = load()
    out = []
    out.append("# 反射层实验汇总（%s）" % time.strftime("%Y-%m-%d %H:%M"))
    out.append("")
    out.append("| kind | name | 次数 | 成功 | 成功率 | 平均耗时ms |")
    out.append("|---|---|---|---|---|---|")
    def norm(r):
        k, n = r.get("kind"), str(r.get("name") or "")
        if k == "vision-watch":
            if "@" in n: n = n.split("@")[0]          # 阈值不进表名，避免一行一个阈值
            return (k, n)
        if k == "observe": n = "每轮"
        return (k, n)
    by = collections.defaultdict(list)
    for r in rows: by[norm(r)].append(r)
    for (kind, name), rs in sorted(by.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))):
        ok = sum(1 for r in rs if r.get("ok"))
        ms = [r.get("ms", 0) for r in rs]
        avg = sum(ms) / len(ms) if ms else 0
        out.append("| %s | %s | %d | %d | %.0f%% | %.0f |" % (kind, str(name)[:28], len(rs), ok, 100.0 * ok / len(rs), avg))
    fails = [r for r in rows if not r.get("ok")]
    if fails:
        out.append("")
        out.append("## 失败样本（最近 5 条）")
        for r in fails[-5:]:
            out.append("- %s / %s：%s" % (r.get("kind"), r.get("name"), json.dumps(r.get("extra", {}), ensure_ascii=False)[:120]))
    out.append("")
    if os.path.exists(POLICY):
        try:
            p = json.load(open(POLICY, encoding="utf-8"))
            made, surfaced = p.get("made", 0), p.get("surfaced", 0)
            rate = (100.0 * (1 - surfaced / made)) if made else 0.0
            out.append("## 筛选抑制率（%s）" % p.get("day", "-"))
            out.append("")
            out.append("- 生成事件/表：**%d**；真正上报：**%d**；抑制率 **%.0f%%**" % (made, surfaced, rate))
            out.append("- 今日张数：%d" % p.get("count", 0))
        except Exception as e:
            out.append("（策略状态读不了：%s）" % e)
    # 任务队列
    q = os.path.join(BASE, "工具", "界面反射", "任务队列.jsonl")
    d = os.path.join(BASE, "工具", "界面反射", "任务队列-已完成.jsonl")
    pend = len([l for l in open(q, encoding="utf-8").read().splitlines() if l.strip()]) if os.path.exists(q) else 0
    done_rows = []
    if os.path.exists(d):
        for line in open(d, encoding="utf-8"):
            try: done_rows.append(json.loads(line))
            except Exception: pass
    okn = sum(1 for r in done_rows if r.get("ok"))
    out.append("")
    out.append("## 任务队列")
    out.append("- 待跑 **%d** 条；已完成 **%d** 条（成功 %d）" % (pend, len(done_rows), okn))
    for r in done_rows[-3:]:
        out.append("  - %s %s %s %s" % (r.get("kind"), r.get("name") or r.get("verb"), "成" if r.get("ok") else "败", r.get("ms", 0)))
    print("\n".join(out))
    md = os.path.join(BASE, "维护日志", "反射层汇总-%s.md" % time.strftime("%Y%m%d-%H%M"))
    os.makedirs(os.path.dirname(md), exist_ok=True)
    open(md, "w", encoding="utf-8").write("\n".join(out) + "\n")
    print("\n（已写 %s）" % md)
    return 0

if __name__ == "__main__": sys.exit(main())