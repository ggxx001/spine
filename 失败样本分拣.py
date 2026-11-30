# -*- coding: utf-8 -*-
"""失败样本分拣（2026-11-22，0 token，只读）
把 训练/ui-detect/失败样本/* 按「来源」分类，防止实验样本混进覆盖率统计。
判定规则（任一命中即判实验/测试语料）：
  R1 模板名含 _tpl_neg 或 neg  -> 负片消融实验
  R2 trail 里某层 skipped 且原因含 REFLEX_NO_ -> 人为关层实验
  R3 kind 为 null 且 text 为 null -> 没给定位线索，不能算算法失败
  R4 text 里含「绝对不会存在」这类假目标 -> 负例测试
输出：维护日志/失败样本分拣-<日期>.md
"""
import json, os, sys, time, collections

BASE = r"<WORKSPACE>"
SRC = os.path.join(BASE, "训练", "ui-detect", "失败样本")
OUT_DIR = os.path.join(BASE, "维护日志")

def classify(meta):
    # 2026-11-22：样本自己带 origin（手眼 _failure_origin 写的）就用它；老样本没有标记 → 按老规则推，标 legacy
    own = str(meta.get("origin") or "").strip().lower()
    if own in ("real", "test"):
        rs = meta.get("reasons") or []
        return ("真实" if own == "real" else "实验"), list(rs), "own"
    o, r = _classify_legacy(meta)
    return o, (r or []), "legacy"


def _classify_legacy(meta):
    tpl = str(meta.get("tpl") or "")
    kind = meta.get("kind")
    text = meta.get("text")
    trail = meta.get("trail") or []
    reasons = []
    if "_tpl_neg" in tpl or tpl.lower().startswith("neg"):
        reasons.append("R1 负片模板")
    for t in trail:
        sk = str(t.get("skipped") or "")
        if "REFLEX_NO_" in sk:
            reasons.append("R2 人为关层(%s)" % sk)
    if kind is None and text is None:
        reasons.append("R3 没给 kind/text")
    if text and ("絶対" in text or "绝对不会存在" in text or "not-exist" in text):
        reasons.append("R4 假目标")
    return ("实验" if reasons else "真实"), reasons

def main():
    rows = []
    if not os.path.isdir(SRC):
        print("没有失败样本目录"); return 0
    for name in sorted(os.listdir(SRC)):
        mp = os.path.join(SRC, name, "meta.json")
        if not os.path.exists(mp):
            continue
        try:
            meta = json.load(open(mp, encoding="utf-8"))
        except Exception as e:
            rows.append({"name": name, "kind": "读不了", "reasons": [str(e)[:60]]}); continue
        origin, reasons, how = classify(meta)
        rows.append({"name": name, "at": meta.get("at"), "origin": origin, "reasons": reasons or [],
                     "how": how, "tpl": meta.get("tpl"), "kind": meta.get("kind"), "text": meta.get("text")})
    cnt = collections.Counter(r.get("origin", "?") for r in rows)
    legacy = sum(1 for r in rows if r.get("how") == "legacy")
    lines = ["# 失败样本分拣 %s" % time.strftime("%Y-%m-%d %H:%M"), "",
             "共 %d 个样本；真实失败 %d 个，实验/测试语料 %d 个，老样本（无 origin 标记）%d 个。" % (
                 len(rows), cnt.get("真实", 0), cnt.get("实验", 0), legacy), "",
             "判定：样本自带 origin（手眼 _failure_origin 写的）优先；老样本按负片模板/关层环境变量/假目标文字推。", "",
             "| 样本 | 来源 | 判定依据 |", "| --- | --- | --- |"]
    for r in rows:
        if r.get("origin") != "实验":
            continue
        lines.append("| %s | %s | %s |" % (r["name"], r["origin"], "；".join(r["reasons"])))
    real = [r for r in rows if r.get("origin") == "真实"]
    lines.append("")
    if real:
        lines.append("## 真实失败（可进覆盖率统计）")
        for r in real:
            lines.append("- %s  tpl=%s kind=%s text=%s" % (r["name"], r.get("tpl"), r.get("kind"), r.get("text")))
    else:
        lines.append("**真实失败：0 个** —— 现在还不能用它算降级链命中率。")
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "失败样本分拣-%s.md" % time.strftime("%Y%m%d"))
    open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("样本 %d，真实 %d，实验 %d -> %s" % (len(rows), cnt.get("真实", 0), cnt.get("实验", 0), out))
    return 0

if __name__ == "__main__":
    sys.exit(main())
