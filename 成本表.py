# 成本表.py —— 反射/脊髓这条线的成本对比（本地 0 token vs 过脑一次多少钱）
import json, os, sys, time
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
POLICY = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼", "_policy.json")

# 保守估计：一张 1680x708 的接触表约 1.1k token；命中缓存价 0.04/百万、未命中 2/百万
IMG_TOKENS = 1100
PRICE_HIT = 0.04
PRICE_MISS = 2.0

def main():
    rows = []
    if os.path.exists(DATA):
        for line in open(DATA, encoding="utf-8"):
            line = line.strip()
            if line:
                try: rows.append(json.loads(line))
                except Exception: pass
    watch = [r for r in rows if r.get("kind") in ("vision-watch", "observe")]
    total_s = sum((r.get("extra", {}).get("seconds") or 0) for r in watch if r.get("kind") == "observe")
    if not total_s:
        total_s = sum((int(str(r.get("name", "0s")).split("s")[0]) if "s" in str(r.get("name")) else 0) for r in watch)
    events = sum((r.get("extra", {}).get("events") or 0) for r in watch)
    sheets = sum(1 for r in watch if r.get("extra", {}).get("sheet"))
    made = surfaced = 0
    if os.path.exists(POLICY):
        try:
            p = json.load(open(POLICY, encoding="utf-8")); made, surfaced = p.get("made", 0), p.get("surfaced", 0)
        except Exception: pass
    print("# 反射层成本表（%s）" % time.strftime("%Y-%m-%d %H:%M"))
    print("")
    print("| 项 | 值 |")
    print("|---|---|")
    print("| 本地观察总时长 | %d 秒 |" % total_s)
    print("| 观察轮数 | %d |" % len(watch))
    print("| 捕获事件数 | %d |" % events)
    print("| 生成接触表 | %d 张 |" % sheets)
    print("| 策略评估(made) / 放行(surfaced) | %d / %d |" % (made, surfaced))
    print("| 本地视觉 token 成本 | **0** |")
    if sheets:
        lo = sheets * IMG_TOKENS * PRICE_HIT / 1e6
        hi = sheets * IMG_TOKENS * PRICE_MISS / 1e6
        print("| 只看 %d 张表的过脑成本 | ¥%.4f（未命中 ¥%.4f） |" % (sheets, lo, hi))
    naive = max(1, total_s) * IMG_TOKENS
    print("| 若整段逐秒都喂给模型（%d 秒） | 约 %d 万 token |" % (total_s, naive // 10000))
    ratio = (naive / max(1, sheets * IMG_TOKENS)) if sheets else 0
    if ratio:
        print("| 压缩倍数 | 约 %.0f× |" % ratio)
    print("")
    print("口径：接触表按 1680×708 ≈ 1100 token；缓存命中 ¥0.04/百万、未命中 ¥2/百万；本地计算不计费。")
    return 0

if __name__ == "__main__": sys.exit(main())