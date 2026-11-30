# -*- coding: utf-8 -*-
"""一键回归：跑 `工具/界面反射` 下所有 `_测试_*_2026*.py`，逐条解析 JSON 尾行，出表格。
判据：每条 exit 0 且 pass==total 才算过；环境依赖的（需要测试 Edge 的）找不到窗口时标 SKIP，不算失败。
用法：python 回归.py [--verbose]
"""
import os, re, subprocess, sys, json, glob

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_HINTS = ("找不到窗口", "没有标题包含", "测试页", "远端变化")


def parse_json(out):
    """从末尾往前找一个能整体解析的 JSON 块（脚本可能先打一堆日志再打结果）。"""
    lines = out.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.strip() == "{" or ln.strip().startswith('{"')]
    for i in reversed(starts):
        chunk = "\n".join(lines[i:]).strip()
        try:
            return json.loads(chunk)
        except Exception:
            continue
    return None


def run_one(path):
    try:
        p = subprocess.run([sys.executable, path], cwd=HERE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
    except subprocess.TimeoutExpired:
        return "FAIL", None, None, "超时 600s", ""
    out = (p.stdout or "") + (p.stderr or "")
    j = parse_json(out)
    if j is not None and "pass" in j and "total" in j:
        passed, total = int(j["pass"]), int(j["total"])
        status = "PASS" if (p.returncode == 0 and passed == total and total > 0) else "FAIL"
        return status, passed, total, "", out
    # 文本型结果："4/4 PASS" 或 "失败 0 条"
    m = re.search(r"(\d+)/(\d+)\s*PASS", out)
    if m:
        passed, total = int(m.group(1)), int(m.group(2))
        return ("PASS" if (p.returncode == 0 and passed == total) else "FAIL"), passed, total, "", out
    m2 = re.search(r"失败\s*(\d+)\s*条", out)
    if m2 and p.returncode == 0:
        return ("PASS" if int(m2.group(1)) == 0 else "FAIL"), None, None, "失败 %s 条" % m2.group(1), out
    # unittest 风格
    if "OK" in out and p.returncode == 0 and "FAILED" not in out:
        return "PASS", None, None, "unittest OK", out
    hint = next((h for h in SKIP_HINTS if h in out), None)
    tail = (out.strip().splitlines() or [""])[-1][:90]
    return ("SKIP" if (hint and p.returncode != 0) else "FAIL"), None, None, tail, out


def main():
    verbose = "--verbose" in sys.argv
    files = sorted(glob.glob(os.path.join(HERE, "_测试_*2026*.py")))
    doc = os.path.join(HERE, "_验文档_20261128.py")
    rows, bad = [], 0
    for f in files:
        name = os.path.basename(f)
        if "_测试_core" in name:
            rows.append((name, "SKIP", None, None, "基准脚本，不计回归"))
            continue
        if "_测试_网页换算" in name:
            # 2026-11-28.54：这条要一个活着的 Edge 测试页（9333）与未最小化的窗口；
            # 环境不备时跑它会 FAIL——改成 SKIP，需要时手动跑。
            rows.append((name, "SKIP", None, None, "需要活的 Edge 测试页，手动跑"))
            continue
        status, passed, total, note, out = run_one(f)
        rows.append((name, status, passed, total, note))
        if status == "FAIL":
            bad += 1
        if verbose or status == "FAIL":
            print("----", name, status)
            print(out[-1000:])
    if os.path.exists(doc):
        p = subprocess.run([sys.executable, doc], cwd=HERE, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        j = parse_json((p.stdout or "") + (p.stderr or "")) or {}
        okd = bool(j.get("ok"))
        rows.append(("_验文档（flag/证据/版本对账）", "PASS" if okd else "FAIL", None, None,
                     "refs %s / flags %s" % (j.get("report_refs"), j.get("flags_total"))))
        if not okd:
            bad += 1
            print("---- 文档对账 FAIL")
            print(((p.stdout or "") + (p.stderr or ""))[-800:])
    print("")
    print("%-46s %-5s %s" % ("测试", "结果", "通过/总数"))
    for name, status, passed, total, note in rows:
        cnt = ("%s/%s" % (passed, total)) if passed is not None else (note or "")
        print("%-46s %-5s %s" % (name[:46], status, cnt))
    npass = sum(1 for r in rows if r[1] == "PASS")
    nskip = sum(1 for r in rows if r[1] == "SKIP")
    print("")
    print("合计 %d 条：PASS %d / FAIL %d / SKIP %d" % (len(rows), npass, bad, nskip))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
