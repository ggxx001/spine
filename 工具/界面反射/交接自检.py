# 用途：交付自检——只锁不变量（七类表结构 / 快照哈希 / 三处同源 / 判据措辞 / 路径与哈希），不锁任何数值结论
# 用法：python D:\嘎嘎大鱼\工具\界面反射\交接自检.py
# 退出码：0 全过；1 有不变量不成立（逐条打印 PASS/FAIL）
import hashlib
import io
import json
import os
import re
import sys

ROOT = r"D:\嘎嘎大鱼"
NODE = os.path.join(ROOT, r".superworker\nodes\7b18ea9d-1e83-4e79-804d-aec90bff6eb9")
MD = os.path.join(ROOT, r"交接\脊髓-长跑基线-20261207.md")
JSON = os.path.join(ROOT, r"交接\脊髓-长跑基线-20261207.json")
REPORT = os.path.join(NODE, "report.md")
DIR = os.path.join(ROOT, r"运行\压测\长跑-20261207")
SNAP = os.path.join(DIR, "corpus_snapshot.json")
TEMP_RERUN = os.path.join(NODE, r"temp\rerun-r1.log")

results = []


def ck(name, ok, detail=""):
    results.append((bool(ok), name, str(detail)[:200]))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest().upper()


def txt(p):
    return io.open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def main():
    md, rep = txt(MD), txt(REPORT)
    js = json.load(io.open(JSON, encoding="utf-8")) if os.path.exists(JSON) else {}
    snap = json.load(io.open(SNAP, encoding="utf-8")) if os.path.exists(SNAP) else {}

    # 1) 快照自洽：哈希能由文件清单按快照自带的 sha256_rule 重算（m6）
    rule = snap.get("sha256_rule") or {}
    print("快照哈希规则 sha256_rule：")
    print(json.dumps(rule, ensure_ascii=False, indent=1) if rule else "  （缺字段）")
    ck("快照含 sha256_rule 且规则字段齐全",
       isinstance(rule, dict) and all(k in rule for k in
       ("sort_key", "sort_comparer", "row_format", "row_sep", "trailing_newline", "encoding", "digest_case")),
       sorted(rule)[:8])
    files = snap.get("files") or []
    lines = sorted("%s|%s|%d" % (f["path"], f["sha256"], f["bytes"]) for f in files)  # Ordinal 排序、LF 连接、无尾换行
    rehash = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest().upper()
    ck("快照文件清单数 = files_n", len(files) == (snap.get("files_n") or -1), "%d vs %s" % (len(files), snap.get("files_n")))
    ck("按 Ordinal/LF/无尾换行重算与 snapshot_sha256 一致（规则可复算）",
       rehash == (snap.get("snapshot_sha256") or ""), rehash[:16])
    must_not = rule.get("must_not") or {}
    ck("规则声明的错误变体都不等于 snapshot_sha256（规则可判别）",
       len(must_not) >= 3 and all(v != snap.get("snapshot_sha256") for v in must_not.values()),
       "%d 个变体" % len(must_not))
    ck("快照清单里每个文件都在盘上", all(os.path.exists(os.path.join(ROOT, f["path"])) for f in files),
       "缺 %d 个" % sum(0 if os.path.exists(os.path.join(ROOT, f["path"])) else 1 for f in files))
    bad = []
    for f in files[:60]:  # 抽样 60 个重算，够锁「清单与内容一致」这条不变量
        p = os.path.join(ROOT, f["path"])
        if os.path.exists(p) and sha(p) != f["sha256"]:
            bad.append(f["path"])
    ck("抽样 60 个文件的 sha256 与清单一致", not bad, "不一致：%s" % bad[:3])

    # 2) 七类表：7 行、按 CLASSES 顺序、零样本写 N=0
    order = snap.get("classes_order") or []
    ck("恢复.CLASSES 顺序取自快照", len(order) == 7, order)
    rows = re.findall(r"^\|\s*(\d+)\s*\|\s*`([a-z_]+)`\s*\|", md, re.M)
    ck("七类表恰好 7 行", len(rows) == 7, "行数=%d" % len(rows))
    ck("七类行按 CLASSES 顺序", [r[1] for r in rows] == order, [r[1] for r in rows])
    for k in ("handle_stale", "blocked_by_dialog"):
        row = [ln for ln in md.splitlines() if re.match(r"^\|\s*\d+\s*\|\s*`%s`" % k, ln)]
        ck("零样本类 `%s` 行保留且写 N=0" % k, bool(row) and "本轮语料无样本（N=0）" in row[0],
           (row[0][:80] if row else "缺行"))
    ck("零样本类不进「全库首次出现位置」列表",
       not re.search(r"^- `(handle_stale|blocked_by_dialog)` ", md, re.M), "")
    for k in ("gate_blocked", "human_required"):
        ck("非七类 `%s` 未作七类行" % k, not re.search(r"^\|\s*\d+\s*\|\s*`%s`" % k, md, re.M), "")
        ck("非七类 `%s` 在表注里被点名" % k, k in md, "")

    # 3) 语料数字只引快照
    for k in ("files_n", "rows_total", "rows_not_done"):
        ck("md 含快照 %s=%s" % (k, snap.get(k)), str(snap.get(k)) in md, "")
    ck("md 含快照哈希前 16", (snap.get("snapshot_sha256") or "")[:16] in md, "")
    ck("md 不再出现旧时点值 4044 / 3987", ("4044" not in md) and ("3987" not in md), "")

    # 4) 三处同源（md / report / json）
    r1, r2 = js.get("run1") or {}, js.get("run2") or {}
    for tag, r in (("r1", r1), ("r2", r2)):
        for fld in ("wall_s", "blocked_n"):
            v = r.get(fld)
            ck("%s.%s 在 md 里出现" % (tag, fld), str(v) in md, "%s=%s" % (fld, v))
        ck("%s.success_rate_executed 在 report 里出现" % tag,
           ("%s%%" % r.get("success_rate_executed")) in rep if r.get("success_rate_executed") is not None else True, "")
        for fld in ("executed_script_sha256", "success_rate_executed", "success_rate_all", "blocked_n", "stamp"):
            ck("%s 有字段 %s（不沿用旧名）" % (tag, fld), fld in r, list(r)[:6])
    ck("json 不再有旧字段 success_rate / blocked / script_sha256",
       not ({"success_rate", "blocked", "script_sha256"} & set(r1)), sorted(set(r1) & {"success_rate", "blocked", "script_sha256"}))
    core1 = ((r1.get("resource") or {}).get("core") or {})
    ck("r1 core 增长读数在三处一致",
       ("%.1f%%" % (core1.get("growth_rate", 0) * 100)) in md and ("%.1f%%" % (core1.get("growth_rate", 0) * 100)) in rep,
       "%.1f%%" % (core1.get("growth_rate", 0) * 100))
    ck("kill 主口径在两处一致",
       (str((r1.get("kill_test") or {}).get("kill_to_ok_primary")) in md) and
       (str((r1.get("kill_test") or {}).get("kill_to_ok_primary")) in rep),
       (r1.get("kill_test") or {}).get("kill_to_ok_primary"))

    # 5) 判据措辞：3 不达标、6 证据不足、1 双口径
    ck("md 判据 3 写「不达标」", "不达标" in md, "")
    ck("report 判据 3 写「不达标」", "不达标" in rep, "")
    ck("md 判据 6 写「证据不足」", "证据不足" in md, "")
    ck("report 判据 6 写「证据不足」", "证据不足" in rep, "")
    ck("md 判据 1 同时给执行口径与全分母", ("执行口径" in md) and ("按计划步" in md), "")

    # 6) 路径：r2 必须是 20261207-185900，181405 只能作为作废件出现
    ck("json r2.stamp = 20261207-185900", r2.get("stamp") == "20261207-185900", r2.get("stamp"))
    ck("md 写明 r2 = 20261207-185900", "20261207-185900" in md, "")
    bad181405 = [ln for ln in rep.splitlines() if "181405" in ln and ("superseded" not in ln and "作废" not in ln)]
    ck("report 里 181405 只出现在作废件语境", not bad181405, bad181405[:2])
    ck("md 里 181405 只出现在作废件语境",
       not [ln for ln in md.splitlines() if "181405" in ln and "superseded" not in ln], "")

    # 7) 哈希与作废件
    frozen = os.path.join(DIR, r"压测_长跑.frozen-89C519A2.py")
    ck("冻结副本存在且哈希以 89C519A2 开头", os.path.exists(frozen) and sha(frozen).startswith("89C519A2"),
       sha(frozen)[:16] if os.path.exists(frozen) else "缺文件")
    ck("run1.log 与 temp\\rerun-r1.log 同哈希",
       os.path.exists(TEMP_RERUN) and sha(os.path.join(DIR, "run1.log")) == sha(TEMP_RERUN), "")
    for n in ("run1.old-181405.superseded-20261207-2057.log",
              "run1.old-181405.superseded-20261207-2057.json",
              "run1.old-181405.pre-recompute.superseded-20261207-2057.json"):
        ck("作废件 %s 仍在（未删）" % n, os.path.exists(os.path.join(DIR, n)), "")
        ck("md 声明 %s 结论不引用" % n, ("结论不引用" in md) and (n in md), "")

    # 8) 执行期哈希的诚实性：没有就写 null，不许编
    ck("两轮 executed_script_sha256 都是 null（没编）",
       r1.get("executed_script_sha256") is None and r2.get("executed_script_sha256") is None, "")
    ck("md 写了「推定相同」而不是「同一份脚本」",
       ("推定" in md) and ("同一份执行脚本" not in md), "")

    # 9) fix-3（m1–m7）表述可核对性
    snap_sha = sha(SNAP)
    ck("json corpus_snapshot.file_sha256 与盘上文件一致",
       (js.get("corpus_snapshot") or {}).get("file_sha256") == snap_sha, snap_sha[:16])
    ck("md 出现快照文件哈希前 16", snap_sha[:16] in md, snap_sha[:16])
    ck("md 引用 sha256_rule（复算规则随快照落盘）", "sha256_rule" in md, "")
    # m3：窗口只认 run_started/run_ended，旧的无出处时刻不再出现
    r1j = json.load(io.open(os.path.join(DIR, "run1.json"), encoding="utf-8"))
    ck("md/report 不再出现窗口外时刻 20:01:30", ("20:01:30" not in md) and ("20:01:30" not in rep), "")
    ck("md 用 run_started 起算 r1 窗口",
       str(r1j.get("run_started", ""))[11:19] in md and str(r1j.get("run_ended", ""))[11:19] in md,
       "%s→%s" % (r1j.get("run_started"), r1j.get("run_ended")))
    # m1：首现 attempt 从 a0 起算，两轮无 a2
    ck("归因表首现 attempt 写 a0（不是 a1/a2）",
       ("步 90 / a0" in md) and ("步 4 / a0" in md) and ("/ a2" not in md) and ("步 90 / a1" not in md), "")
    # m2：次数列分「全库」与「本轮」
    ck("归因表列名分「全库（含历史语料）」与「本轮 r1+r2」",
       ("全库次数（含历史语料）" in md) and ("本轮 r1+r2" in md), "")
    af_row = [ln for ln in md.splitlines() if re.match(r"^\|\s*7\s*\|\s*`assertion_failed`", ln)]
    cells = [c.strip() for c in af_row[0].split("|")] if af_row else []
    ck("assertion_failed 行同时给全库 55 与本轮 4",
       bool(af_row) and ("55" in cells) and ("4" in cells), cells[3:6])
    # m5：r1 的 worker pid 列写「未记录」，探针值只在注明出处的行出现
    ck("r1 采样表 worker pid 列写「—（未记录）」", md.count("—（未记录）") >= 5, "出现 %d 次" % md.count("—（未记录）"))
    def _pid_line_ok(ln):
        if "探针" in ln:
            return True
        return "14200" not in ln and "kill" in ln.lower()  # 20596 也可作为 kill 实测值出现在 §四

    ck("14200/20596 只出现在点明「探针」或 kill 实测的行",
       all(_pid_line_ok(ln) for ln in md.splitlines() if ("14200" in ln or "20596" in ln)),
       [ln[:40] for ln in md.splitlines() if ("14200" in ln or "20596" in ln) and not _pid_line_ok(ln)][:2])
    # m7：private 与 RSS 两种口径的增长率都在表里
    ck("md/report 判据 3 同时给 private 19.5% 与 RSS 22.87%",
       ("19.51%" in md) and ("22.87%" in md) and ("22.87%" in rep) and ("19.5%" in rep), "")
    ck("md 写明判据 3 的判定口径是 spine_core_private_bytes",
       ("spine_core_private_bytes" in md) and ("判定口径" in md), "")
    # m4：交付副本的创建时刻与来源副本
    ck("md 写明交付副本 20:56:46 由 temp 副本 19:58:18 复制",
       ("20:56:46" in md) and ("19:58:18" in md), "")

    # 输出
    fail = [r for r in results if not r[0]]
    for ok, name, detail in results:
        print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  ← " + detail) if detail and not ok else ""))
    print(json.dumps({"n": len(results), "fail": len(fail), "pass": not fail}, ensure_ascii=False))
    return 0 if not fail else 1


if __name__ == "__main__":
    sys.exit(main())
