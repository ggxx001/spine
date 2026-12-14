# 自动固化.py —— 满足条件就自己写成弧（可逆动作才允许；发布/删除/账号永不自动）
# 用法: python 自动固化.py [--apply] [--min 5]
import os, sys, json, time, collections
BASE = r"D:\嘎嘎大鱼"
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:            # 2026-12-14：要 import 弧（唯一写入口），不靠 cwd
    sys.path.insert(0, HERE)
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
ARCS = os.path.join(HERE, "弧.json")
LOG = os.path.join(BASE, "维护日志", "自动固化.log")
FORBIDDEN = ("publish", "发布", "删除", "delete", "账号", "login", "扫码")
ALLOWED_KINDS = ("run", "train", "sequence", "click_kind", "autonomy")
# 只有能还原成「一条可重放命令」的动作才允许自动固化；还原不了就只能提议
MAPPING = {
    "B站/投稿": {"script": "B站-投稿.ps1", "args": ["-DryRun"]},
    "bili/dry": {"script": "B站-投稿.ps1", "args": ["-DryRun"]},
    "douyin/dry": {"script": "抖音-投稿.ps1", "args": ["-DryRun"]},
}

def log(m):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f: f.write(time.strftime("%m-%d %H:%M:%S") + "  " + str(m) + "\n")
    except Exception: pass

def main():
    apply = "--apply" in sys.argv
    min_n = int(sys.argv[sys.argv.index("--min") + 1]) if "--min" in sys.argv else 5
    rows = []
    if os.path.exists(DATA):
        for line in open(DATA, encoding="utf-8"):
            line = line.strip()
            if line:
                try: rows.append(json.loads(line))
                except Exception: pass
    arcs = json.load(open(ARCS, encoding="utf-8")) if os.path.exists(ARCS) else {"arcs": []}
    names = {a.get("name", "") for a in arcs.get("arcs", [])}
    grp = collections.defaultdict(list)
    for r in rows:
        if r.get("kind") not in ALLOWED_KINDS: continue
        grp[(r.get("kind"), str(r.get("name")))].append(r)
    made = []; skipped = []
    for (kind, name), rs in grp.items():
        ok = [r for r in rs if r.get("ok")]
        bad = len(rs) - len(ok)
        low = (kind + name).lower()
        if any(f in low for f in FORBIDDEN):
            skipped.append({"name": name, "why": "含发布/删除/账号类动作，永不自动"}); continue
        # 2026-11-19 放宽（我拍板）：成功率 >=95% 且成功次数 >=20，允许个别失败——否则 32/33 这种稳活永远进不来
        rate_ok = (len(ok) >= 20 and (bad / float(len(ok) + bad)) <= 0.05)
        if (len(ok) < min_n or bad > 0) and not rate_ok:
            skipped.append({"name": name, "why": "成功 %d 次/失败 %d 次，未达 %d 次无失败（成功率 %s）" % (len(ok), bad, min_n, rate_ok)}); continue
        arc_name = "auto: " + name[:40]
        if arc_name in names: continue
        cmd = MAPPING.get(name)
        if not cmd:
            skipped.append({"name": name, "why": "能重放但没登记命令映射，只提议不写入"}); continue
        made.append({"name": arc_name, "trigger": "自动固化（%d 次成功、0 失败）" % len(ok),
                     "auto": True, "steps": [{"do": "run", "script": cmd["script"], "args": cmd["args"]},
                                             {"do": "snapshot"}]})
    if apply and made:
        # 2026-12-14（act-arcjson-four-direct-writers）：不再自己 open("w") 整份 dump——
        # 弧.edit_arcs 是唯一写入口（持 弧.json.lock 读-改-写 + 校验 + .bak + 原子替换）。
        # 原来这条路径与 弧.py 的 edit_arcs 并发时会互相覆盖，被杀还会留半截 JSON。
        import 弧 as _弧

        def _writer(data):
            data.setdefault("arcs", []).extend(made)

        _弧.edit_arcs(_writer, ARCS)
    for m in made: log(("写入" if apply else "建议") + " " + m["name"])
    out = {"apply": apply, "min": min_n, "proposed": len(made), "skipped": len(skipped),
           "made": made[:8], "skip_examples": skipped[:5]}
    print(json.dumps(out, ensure_ascii=False)[:1000])
    return 0

if __name__ == "__main__": sys.exit(main())