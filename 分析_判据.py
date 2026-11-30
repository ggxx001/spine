# -*- coding: utf-8 -*-
"""把 实验_判据.py 的原始 jsonl 摊成报告里的表（只读，不改任何生产脚本）。

跑法：
    python 分析_判据.py [<WORKSPACE>\_tmp\判据实验_正式\raw_判据.jsonl]
输出：逐档判对表 / 阈值扫描表 / 耗时 / 各类原始分布。
"""
import json
import os
import statistics as st
import sys

DEFAULT = r"<WORKSPACE>\_tmp\判据实验_正式\raw_判据.jsonl"


def load(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def fire(r, lg):
    if lg == "a1":
        return r["a1_h"] > 0
    if lg == "a2":
        return r["a2_r"] > 0.01
    if lg == "aw1":
        return r["aw1_h"] > 0
    if lg == "aw2":
        return r["aw2_r"] > 0.01
    if lg == "b":
        return r["b_blob"] >= 16
    n = int(lg[1])
    gate = lg.endswith("s")
    ok = (r["c_votes"] >= n) and r["c_same_place"]
    return ok and (not r["c_unstable"]) if gate else ok


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    rows = load(path)
    ok = [r for r in rows if not r.get("invalid")]
    n_cls = {c: sum(1 for r in ok if r["cls"] == c) for c in "ABC"}
    print("文件: %s" % path)
    print("样本: 总 %d 行，有效 %d 行，按类 %s" % (len(rows), len(ok), n_cls))

    print("\n== 表1 各档判对条数（真值：只有 B 类该判「变了」）==")
    order = ["a1", "a2", "aw1", "aw2", "b", "c2", "c3", "c4", "c5",
             "c2s", "c3s", "c4s", "c5s"]
    for lg in order:
        cells, tot = [], 0
        for c in "ABC":
            rs = [r for r in ok if r["cls"] == c]
            hit = sum(1 for r in rs if fire(r, lg) == (c == "B"))
            cells.append("%s %2d/%d" % (c, hit, len(rs)))
            tot += hit
        print("  %-4s %s | 合计 %d/%d" % (lg, "  ".join(cells), tot, len(ok)))

    print("\n== 表2 单帧 ROI 判据：面积阈值扫描 ==")
    for th in (16, 50, 84, 85, 100, 200, 500, 1000, 1500, 1680, 1681):
        cells, tot = [], 0
        for c in "ABC":
            rs = [r for r in ok if r["cls"] == c]
            hit = sum(1 for r in rs if (r["b_blob"] >= th) == (c == "B"))
            cells.append("%s %2d/%d" % (c, hit, len(rs)))
            tot += hit
        print("  min_blob=%-5d %s | 合计 %d/%d" % (th, "  ".join(cells), tot, len(ok)))

    print("\n== 表3 窗口级像素占比阈值扫描 ==")
    for th in (0.0002, 0.0005, 0.001, 0.002, 0.0029, 0.003, 0.005, 0.01):
        cells, tot = [], 0
        for c in "ABC":
            rs = [r for r in ok if r["cls"] == c]
            hit = sum(1 for r in rs if (r["aw2_r"] > th) == (c == "B"))
            cells.append("%s %2d/%d" % (c, hit, len(rs)))
            tot += hit
        print("  th=%-8.4f %s | 合计 %d/%d" % (th, "  ".join(cells), tot, len(ok)))

    print("\n== 表4 全屏像素占比阈值扫描 ==")
    for th in (0.01, 0.05, 0.1, 0.2, 0.3):
        cells, tot = [], 0
        for c in "ABC":
            rs = [r for r in ok if r["cls"] == c]
            hit = sum(1 for r in rs if (r["a2_r"] > th) == (c == "B"))
            cells.append("%s %2d/%d" % (c, hit, len(rs)))
            tot += hit
        print("  th=%-5.2f  %s | 合计 %d/%d" % (th, "  ".join(cells), tot, len(ok)))

    print("\n== 表5 每类原始量（min–max，median）==")
    for c in "ABC":
        rs = [r for r in ok if r["cls"] == c]

        def rng(k):
            v = [r[k] for r in rs]
            return "%.6g–%.6g (%.6g)" % (min(v), max(v), st.median(v))
        print("  类%s blob=%s | 窗口占比=%s | 全屏占比=%s | votes=%s | drift=%s" %
              (c, rng("b_blob"), rng("aw2_r"), rng("a2_r"), rng("c_votes"), rng("c_drift")))

    print("\n== 表6 耗时（单次全屏抓图 %.0f ms，2560x1440）==" % st.median([r["ms"]["grab"] for r in ok]))
    g = st.median([r["ms"]["grab"] for r in ok])
    for lg, extra_grab in (("a", 0), ("b", 0), ("c", 4)):
        key = lg
        comp = st.median([r["ms"][key] for r in ok])
        wait = st.median([r["ms"].get("c_wait", 0) for r in ok]) if lg == "c" else 0
        if lg == "c":
            comp = comp - wait - st.median([r["ms"]["c_grab"] for r in ok])
        print("  %s 档：抓图 %d 次 %.0f ms + 计算 %.1f ms + 强制等待 %.0f ms = 约 %.0f ms" %
              (lg, 2 + extra_grab, g * (2 + extra_grab), comp, wait, g * (2 + extra_grab) + comp + wait))

    print("\n== 稳定性闸的失效样本（B 类被判 unstable 的）==")
    for r in ok:
        if r.get("c_unstable"):
            print("  cls=%s round=%s c_blobs=%s drift=%s 窗外噪声=%s roi=%s" %
                  (r["cls"], r["round"], r["c_blobs"], r["c_drift"], r["noise_out"], r["roi"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
