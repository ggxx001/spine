#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""冻结 `脊髓统.py` 的门禁基线：把「相对开工前基线的每一处改动」逐字写进 JSON。

    python 脊髓统门禁_冻结.py            # 打印将要冻结的改动清单（不写文件）
    python 脊髓统门禁_冻结.py --write    # 真的写 eye-test\\脊髓统_门禁_已知改动.json

为什么要有这一步（2026-12-13 fix-2 / review-2 C6）：
    测试_hud.py 的 t10 原来按「函数区间 + 关键词子串」放行脊髓统.py 的改动，等于没门禁
    （run_motor 里插一行也绿）。现在 t10 拿本文件冻结出来的清单做**逐行精确比对**：
    op / 两侧行号 / 两侧原文全部逐字相同才算「已知改动」，多一行少一行改了写法都红。

冻结是人的决定，不是测试的自动行为：只有明确知道「这一版脊髓统.py 就是节点允许的
最终形态」时才跑 --write，跑完把 diff 里的清单给复核人看。
"""

import argparse
import difflib
import hashlib
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TARGET_REL = os.path.join("工具", "界面反射", "脊髓统.py")
OUT = os.path.join(HERE, "脊髓统_门禁_已知改动.json")
NODE_FIX_START = "2026-12-13 01:35:00"
SPANS = ("_ev_emit", "_ev_note_gate", "trace_end", "_receipt_wrap", "run_motor", "_spawn_hud")


def baseline():
    rb = os.path.join(ROOT, "工具", "界面反射", ".rollback")
    cut = time.mktime(time.strptime(NODE_FIX_START, "%Y-%m-%d %H:%M:%S"))
    best = None
    for name in os.listdir(rb):
        p = os.path.join(rb, name, "files", TARGET_REL)
        if not os.path.isfile(p) or os.path.getmtime(p) > cut:
            continue
        if best is None or os.path.getmtime(p) > os.path.getmtime(best[1]):
            best = (name, p)
    return best


def spans_of(lines):
    out = {}
    for name in SPANS:
        head = "def %s(" % name
        start = ind = None
        for i, l in enumerate(lines, 1):
            s = l.strip()
            if start is None:
                if s.startswith(head):
                    start, ind = i, len(l) - len(l.lstrip())
                continue
            if not s:
                continue
            if len(l) - len(l.lstrip()) <= ind:
                out[name] = (start, i - 1)
                break
        else:
            if start is not None:
                out[name] = (start, len(lines))
    return out


def changes(old, cur):
    sm = difflib.SequenceMatcher(None, old, cur, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append({"op": tag, "a": [i1 + 1, i2], "b": [j1 + 1, j2],
                    "old": old[i1:i2], "new": cur[j1:j2]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    base = baseline()
    if base is None:
        print("找不到 %s 之前的 .rollback 快照" % NODE_FIX_START)
        return 2
    cur_p = os.path.join(ROOT, TARGET_REL)
    old = open(base[1], encoding="utf-8", errors="replace").read().splitlines()
    cur = open(cur_p, encoding="utf-8", errors="replace").read().splitlines()
    ch = changes(old, cur)
    spans = spans_of(cur)
    doc = {
        "schema": "spine-gate/1",
        "frozen_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": TARGET_REL.replace("\\", "/"),
        "baseline": {"pick": base[0],
                     "path": os.path.relpath(base[1], ROOT).replace("\\", "/"),
                     "lines": len(old),
                     "sha256": hashlib.sha256("\n".join(old).encode("utf-8")).hexdigest()},
        "target_state": {"lines": len(cur),
                         "sha256": hashlib.sha256("\n".join(cur).encode("utf-8")).hexdigest()},
        "changes": ch,
        "spans": {k: list(v) for k, v in spans.items()},
        "span_sha": {k: hashlib.sha256("\n".join(cur[v[0] - 1:v[1]]).encode("utf-8")).hexdigest()
                     for k, v in spans.items()},
    }
    nadd = sum(len(c["new"]) for c in ch)
    nrem = sum(len(c["old"]) for c in ch)
    print("基线 %s（%d 行）→ 当前 %d 行：%d 处改动，+%d/-%d 行"
          % (base[0], len(old), len(cur), len(ch), nadd, nrem))
    for k, c in enumerate(ch, 1):
        print("  #%02d %-8s 基线 %s 当前 %s" % (k, c["op"], c["a"], c["b"]))
        for l in c["old"]:
            print("      - %s" % l)
        for l in c["new"]:
            print("      + %s" % l)
    print("函数体 sha：")
    for k, v in doc["span_sha"].items():
        print("  %-14s %s… 行 %s" % (k, v[:12], doc["spans"][k]))
    if not a.write:
        print("\n（只预览，没写文件；确认这是节点允许的最终形态后再跑 --write）")
        return 0
    open(OUT, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    print("\n已冻结 → %s" % OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
