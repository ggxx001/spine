# 失败归类.py —— 把失败分四类计数：定位失败 / 让位闸 / 动作无效 / 校验不过
import os, json, re, collections
BASE = r"<WORKSPACE>"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
LOG = os.path.join(BASE, "工具", "界面反射", "反射日志.txt")
VERIFY = os.path.join(BASE, "通感", "验收.jsonl")

RULES = [
    ('让位闸', ['闸门', 'gate ', 'rc=3', 'user_idle']),
    ('定位失败', ['没定位', 'color/edge', '都没匹配上', '没找到', '找不到', 'NO_WINDOW']),
    ('动作无效', ['"changed": false', '没有变化', '无变化']),
    ('校验不过', ['校验', 'missing', 'publishAllowed', 'expect', '门禁', 'verify']),
]
def cls(text):
    t = (text or "")
    for name, keys in RULES:
        if any(k in t for k in keys): return name
    return "其他"

def main():
    counts = collections.Counter(); samples = collections.defaultdict(list)
    if os.path.exists(DATA):
        for line in open(DATA, encoding="utf-8"):
            line = line.strip()
            if not line: continue
            try: r = json.loads(line)
            except Exception: continue
            if r.get("ok"): continue
            blob = json.dumps(r.get("extra", {}), ensure_ascii=False)
            c = cls(blob); counts[c] += 1
            if len(samples[c]) < 3: samples[c].append((r.get("kind"), r.get("name"), blob[:80]))
    if os.path.exists(LOG):
        for line in open(LOG, encoding="utf-8", errors="replace"):
            if "FAIL" in line or "闸门" in line:
                c = cls(line); counts[c] += 1
                if len(samples[c]) < 3: samples[c].append(("log", "", line.strip()[:80]))
    if os.path.exists(VERIFY):
        for line in open(VERIFY, encoding="utf-8"):
            try: r = json.loads(line)
            except Exception: continue
            if r.get("ok") is False or r.get("flag") == "fail":
                c = cls(json.dumps(r, ensure_ascii=False)); counts[c] += 1
    out = {"total": sum(counts.values()), "by_class": dict(counts),
           "samples": {k: v for k, v in samples.items()}}
    print(json.dumps(out, ensure_ascii=False)[:1200])
    return 0

if __name__ == "__main__":
    import sys; sys.exit(main())