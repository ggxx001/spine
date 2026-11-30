# -*- coding: utf-8 -*-
"""把握线（low_confidence）单测：OCR 分数低 / 多处同名 → 不点；其余层不看 score。"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 脊髓统 as S

CASES = []


def c(name, got, want):
    CASES.append({"case": name, "pass": got == want, "got": got, "want": want})


def main():
    c("OCR 高分放行", S._low_conf({"source": "ocr", "score": 1.0, "n_hits": 1}), False)
    c("OCR 0.89 拒", S._low_conf({"source": "ocr", "score": 0.89, "n_hits": 1}), True)
    c("OCR 无分数拒", S._low_conf({"source": "ocr", "n_hits": 1}), True)
    c("OCR 多处同名拒", S._low_conf({"source": "ocr", "score": 0.99, "n_hits": 3}), True)
    c("名字层不看分", S._low_conf({"source": "name", "score": 0.1}), False)
    c("轨迹缓存不看分", S._low_conf({"source": "trace", "score": 0.0}), False)
    c("阈值可注入", S._low_conf({"source": "ocr", "score": 0.93, "n_hits": 1}, min_score=0.95), True)
    ok = sum(1 for x in CASES if x["pass"])
    print(json.dumps({"pass": ok, "total": len(CASES), "cases": CASES}, ensure_ascii=False, indent=1))
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
