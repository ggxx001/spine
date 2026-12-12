# -*- coding: utf-8 -*-
"""把握线（low_confidence）单测：OCR 分数低 / 多处同名 → 不点；其余层不看 score。

2026-12-12（review-2 C1）：判把握这件事要「同结果不变量」——同一份信息，不论它是
「直接 OCR 回来的回执」还是「走轨迹缓存回来的回执」，判把握必须给出同一结论（拦/放），
reason 也必须同一套。原来的用例只按「一个来源一条」写，缺口正好在「同一份歧义换个来源
就从拦变放」上，所以下面按**成对**构造：每个构造都同时跑 ocr 侧与 trace 侧。
断言只锁「拦/放」与 reason，不锁文本。
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# 2026-12-12（review-5 m8）：本档以前**不隔离轨迹**——复审自己跑一遍，它就把她的真实
# `轨迹\元素缓存.json` 重写了一遍（f9a3e3e8 2857B/items6 → c4634ed4 3364B/items7，多出一条
# `元素库回归_单测…`）。真风险：谁跑一次单测，她缓存里就多几条测试垃圾。
# 现在照抄 测试_OCR定位.py 的做法，且**在 import 脊髓统/轨迹 之前**设 env（这两份在 import
# 时就把 STORE 定死了）：缓存读写全落临时目录，跑前跑后真实缓存 sha 必须一致，尾行留证据。
_TMP_TRACE = tempfile.mkdtemp(prefix="spine_trace_hold_")
os.environ["SPINE_TRACE_STORE"] = _TMP_TRACE
_REAL_CACHE = os.path.join(HERE, "轨迹", "元素缓存.json")


def _real_fingerprint():
    """只读指纹：(sha256 前 12 位, items 数)；文件不在就 (None, -1)。证明「没动过」。"""
    if not os.path.exists(_REAL_CACHE):
        return None, -1
    with open(_REAL_CACHE, "rb") as f:
        raw = f.read()
    try:
        n = len((json.loads(raw.decode("utf-8")) or {}).get("items") or {})
    except Exception:
        n = -1
    return hashlib.sha256(raw).hexdigest()[:12], n


import 脊髓统 as S
import 轨迹 as TR

CASES = []


def c(name, got, want):
    CASES.append({"case": name, "pass": got == want, "got": got, "want": want})


def judge(d):
    """判把握的结论：(拦/放, reason)。reason 与点击出口同一套词：
    拦 = low_confidence；放 = ok。"""
    blocked = bool(S._low_conf(d))
    return ("拦", "low_confidence") if blocked else ("放", "ok")


def why(d):
    """点击出口会对人说什么（按命中数分叉）。用两侧同一条规则算，锁「措辞的依据一致」。"""
    try:
        n = int(d.get("n_hits") or 0)
    except Exception:
        n = 0
    if n > 1:
        return "多处同名"
    if d.get("score") is None:
        return "分数未知"
    return "分数不够"


def pair(tag, base_ocr, base_trace):
    """同一份信息的两种来源：直读 vs 缓存。要求结论与 reason 都一致。"""
    o, t = dict(base_ocr), dict(base_trace)
    a, b = judge(o), judge(t)
    c("%s：直读=%s / 缓存=%s（结论一致）" % (tag, a[0], b[0]), a, b)
    if a[0] == "拦":
        c("%s：两侧拦的理由一致" % tag, why(o), why(t))


def main():
    _sha0, _n0 = _real_fingerprint()
    # ---- 0 单点旧用例（判据本体，保住原有语义）----
    c("OCR 高分放行", S._low_conf({"source": "ocr", "score": 1.0, "n_hits": 1}), False)
    c("OCR 0.89 拒", S._low_conf({"source": "ocr", "score": 0.89, "n_hits": 1}), True)
    c("OCR 无分数拒", S._low_conf({"source": "ocr", "n_hits": 1}), True)
    c("OCR 多处同名拒", S._low_conf({"source": "ocr", "score": 0.99, "n_hits": 3}), True)
    c("名字层不看分", S._low_conf({"source": "name", "score": 0.1}), False)
    c("网页层不看分", S._low_conf({"source": "web", "score": 0.1, "n_hits": 9}), False)
    c("轨迹缓存按当初分数判（低分拒）", S._low_conf({"source": "trace", "score": 0.0}), True)
    c("轨迹缓存无分数算没把握", S._low_conf({"source": "trace"}), True)
    c("轨迹缓存高分单命中放行", S._low_conf({"source": "trace", "score": 0.95, "n_hits": 1}), False)
    # 2026-12-12：缓存回执缺 n_hits＝歧义未知，按没把握处理（旧版这里直接按分数放行，是 C1 的洞）
    c("轨迹缓存高分但缺 n_hits 拒", S._low_conf({"source": "trace", "score": 0.95}), True)
    c("阈值可注入", S._low_conf({"source": "ocr", "score": 0.93, "n_hits": 1}, min_score=0.95), True)

    # ---- 1 同结果不变量：五组构造，每组都直读 vs 缓存 ----
    # ① 低分（单命中）
    pair("①低分", {"source": "ocr", "score": 0.52, "n_hits": 1},
         {"source": "trace", "score": 0.52, "n_hits": 1})
    # ② 多命中（分数很高也不许放）——review-2 C1 的正题
    pair("②多命中", {"source": "ocr", "score": 0.97, "n_hits": 3},
         {"source": "trace", "score": 0.97, "n_hits": 3})
    # ③ 无 score（未知）
    pair("③无分数", {"source": "ocr", "n_hits": 1},
         {"source": "trace", "n_hits": 1})
    # ④ 正常高分单命中
    pair("④高分单命中", {"source": "ocr", "score": 0.97, "n_hits": 1},
         {"source": "trace", "score": 0.97, "n_hits": 1})
    # ⑤ exact（名字层 exact 命中／网页层 DOM）——不认字来的，两条都不看分
    pair("⑤exact/结构化层", {"source": "name", "score": 0.10, "n_hits": 5},
         {"source": "web", "score": 0.10, "n_hits": 5})

    # ⑥ 复核要求的字面两条对照（写死数值，改判据会直接红）
    c("ocr 0.97 n_hits=3 → 拦", judge({"source": "ocr", "score": 0.97, "n_hits": 3}),
      ("拦", "low_confidence"))
    c("trace 0.97 n_hits=3 → 拦", judge({"source": "trace", "score": 0.97, "n_hits": 3}),
      ("拦", "low_confidence"))
    # ⑦ 缓存缺字段＝未知→拦（不许默认放行）
    c("trace 缺 n_hits → 拦", judge({"source": "trace", "score": 0.99}), ("拦", "low_confidence"))
    c("trace 缺 score → 拦", judge({"source": "trace", "n_hits": 1}), ("拦", "low_confidence"))
    c("trace 缺 n_hits/score → 拦", judge({"source": "trace"}), ("拦", "low_confidence"))

    # ---- 2 写读同源：缓存里必须同时有 score 与 n_hits，读回来判把握与直读一致 ----
    _tmp = tempfile.mkdtemp(prefix="trace-inv-")
    _old_store, _old_cache, _old_anchor = TR.STORE, TR.CACHE, TR._anchor
    try:
        TR.STORE = _tmp
        TR.CACHE = os.path.join(_tmp, "元素缓存.json")
        TR._anchor = lambda win, box: "0" * 16        # 指纹验证这一步不是本用例的被测面
        _win = {"title": "inv-win", "rect": [0, 0, 1000, 800], "hwnd": 0}
        TR.remember(_win, "多处字", [500, 400], [480, 390, 40, 20],
                    source="ocr", score=0.97, n_hits=3)
        _hit = TR.recall(_win, "多处字")
        c("缓存写入带回 score", (_hit or {}).get("score"), 0.97)
        c("缓存写入带回 n_hits", (_hit or {}).get("n_hits"), 3)
        _cached = {"source": "trace", "score": _hit.get("score"), "n_hits": _hit.get("n_hits")}
        c("同一记录：直读 vs 缓存 结论一致",
          judge({"source": "ocr", "score": 0.97, "n_hits": 3}), judge(_cached))
        # 只写 score 不写 n_hits 的老写法：读回来是 None → 拦截（未知）
        TR.remember(_win, "老记录", [100, 100], [90, 90, 40, 20], source="ocr", score=0.97)
        _hit2 = TR.recall(_win, "老记录") or {}
        c("老记录 n_hits 读回 None", _hit2.get("n_hits"), None)
        c("老记录 recall 带回 source", _hit2.get("source"), "ocr")
        c("老记录判把握=拦（未知不许放行）",
          judge({"source": "trace", "score": _hit2.get("score"), "n_hits": _hit2.get("n_hits")}),
          ("拦", "low_confidence"))
    finally:
        TR.STORE, TR.CACHE, TR._anchor = _old_store, _old_cache, _old_anchor
        try:
            import shutil
            shutil.rmtree(_tmp, ignore_errors=True)
        except Exception:
            pass

    # ---- 3 轨迹隔离自证（review-5 m8）：跑前跑后真实缓存一个字节没变 ----
    c("缓存目录落在临时目录（不碰她的真实缓存）",
      os.path.abspath(TR.CACHE).startswith(os.path.abspath(_TMP_TRACE)), True)
    _sha1, _n1 = _real_fingerprint()
    c("真实缓存 sha 跑前跑后一致", (_sha0, _sha1), (_sha0, _sha0))
    c("真实缓存 items 跑前跑后一致", (_n0, _n1), (_n0, _n0))

    ok = sum(1 for x in CASES if x["pass"])
    print(json.dumps({"pass": ok, "total": len(CASES),
                      "real_cache_sha": [_sha0, _sha1],
                      "real_cache_items": [_n0, _n1],
                      "cache_dir": _TMP_TRACE,
                      "cases": CASES}, ensure_ascii=False, indent=1))
    try:
        shutil.rmtree(_TMP_TRACE, ignore_errors=True)
        print("已清临时轨迹目录 %s（存在=%s）" % (_TMP_TRACE, os.path.exists(_TMP_TRACE)))
    except Exception:
        pass
    return 0 if ok == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
