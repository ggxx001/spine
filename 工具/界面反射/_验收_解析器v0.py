# -*- coding: utf-8 -*-
"""解析器 v0 验收：不点屏、不起 GUI，只跑聚类/判决/预算/路由四组断言。

用法：cd 工具\界面反射 && python _验收_解析器v0.py
可选真实回归（约 60s，会走老链 text 层）：python _验收_解析器v0.py --real
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 解析器v0 as R  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS " if cond else "FAIL ") + name + (("  " + detail) if detail else ""))


def cand(source, rect, name="", role="", score=0.9):
    x, y, w, h = rect
    return {"source": source, "name": name, "role": role, "rect": list(rect),
            "center": [x + w // 2, y + h // 2], "score": score, "ms": 1, "meta": {}}


# ---------- 1. 聚类 ----------
cs = [cand("uia", (100, 100, 40, 40), "插件", "Button"),
      cand("text", (102, 101, 40, 40), "插件"),
      cand("yolo", (300, 300, 40, 40), "", "icon-shape", 0.7)]
cl = R.cluster(cs)
check("cluster: 同矩形两源并簇", len(cl) == 2 and cl[0]["n_sources"] == 2,
      "clusters=%d top_n_sources=%d" % (len(cl), cl[0]["n_sources"]))
check("cluster: 簇自带 rect/center（回执不再 KeyError）",
      "rect" in cl[0] and "center" in cl[0])

cs = [cand("uia", (100, 100, 40, 40), "插件"), cand("text", (120, 100, 40, 40), "插件")]
check("cluster: IoU 0.33 不并簇", len(R.cluster(cs)) == 2)

cs = [cand("uia", (100, 100, 40, 40), "插件"), cand("text", (104, 100, 40, 40), "设置")]
check("cluster: 同位置不同名不并簇", len(R.cluster(cs)) == 2)

cs = [cand("uia", (100, 100, 40, 40), "插件", "Button"),
      cand("yolo", (102, 102, 40, 40), "", "icon-shape", 0.8)]
cl = R.cluster(cs)
check("cluster: icon-shape 是通配票", len(cl) == 1 and cl[0]["n_sources"] == 2)

# ---------- 2. 判决 ----------
d = R.decide({}, R.cluster([cand("uia", (100, 100, 40, 40), "插件")] +
                           [cand("text", (101, 100, 40, 40), "插件"),
                            cand("text", (102, 102, 40, 40), "插件")]), {}, {}, 0)
check("decide: 两源三票 → gate=click", d["gate"] == "click", "reason=%s" % d["reason"])

d = R.decide({}, R.cluster([cand("uia", (100, 100, 40, 40), "插件")]), {}, {}, 0)
check("decide: structure 单组可用 → click + single_source + verify_after",
      d["gate"] == "click" and d["single_source"] is True and d["verify_after"] is True,
      "gate=%s single=%s verify=%s" % (d["gate"], d.get("single_source"), d.get("verify_after")))

# 一致性门：两组指向 IoU<0.5 的不同矩形 → conflict（票再多也拒）
a = [cand("uia", (100, 100, 40, 40), "插件"), cand("text", (101, 100, 40, 40), "插件")]
b = [cand("yolo", (600, 600, 40, 40), "", "icon-shape", 0.95)]
d = R.decide({}, R.cluster(a + b), {}, {}, 0)
check("decide: structure 与 vision 指到不同矩形 → conflict",
      d["gate"] == "refuse" and d["reason"] == "conflict", "reason=%s" % d["reason"])

# 一致性门：同组内两簇（视觉给了两个不同位置）不算 conflict，取排序第一并标单源
v = [cand("yolo", (100, 100, 40, 40), "", "icon-shape", 0.9),
     cand("yolo", (600, 600, 40, 40), "", "icon-shape", 0.8)]
d = R.decide({}, R.cluster(v), {}, {}, 0)
check("decide: 同组多簇（vision）→ t28 起拒点，标 vision_only",
      d["gate"] == "refuse" and d["reason"] == "vision_only",
      "gate=%s reason=%s" % (d["gate"], d.get("reason")))

# 交叉一致：同一矩形被两组指到 → 双组、无 verify_after、confidence_hint 更高
d = R.decide({}, R.cluster([cand("uia", (100, 100, 40, 40), "插件"),
                            cand("yolo", (101, 101, 40, 40), "", "icon-shape", 0.8)]), {}, {}, 0)
check("decide: 交叉一致 → 双组 click，不强制 verify_after",
      d["gate"] == "click" and d["single_source"] is False and d["verify_after"] is False,
      "gate=%s single=%s" % (d["gate"], d.get("single_source")))
check("decide: 双组 confidence_hint > 单组",
      d.get("confidence_hint", 0) > R.decide({}, R.cluster(
          [cand("yolo", (100, 100, 40, 40), "", "icon-shape", 0.8)]), {}, {}, 0).get("confidence_hint", 0),
      "hint=%s" % d.get("confidence_hint"))

# 只有 l0 缓存：没经过 ControlFromPoint 身份校验 → 拒
d = R.decide({}, R.cluster([cand("l0", (100, 100, 40, 40), "插件", "Button")]), {}, {}, 0)
check("decide: 仅 l0 且无身份校验 → cache_only 拒点",
      d["gate"] == "refuse" and d["reason"] == "cache_only", "reason=%s" % d["reason"])

# 只有 l0 缓存但 ControlFromPoint 点验过身份 → 单源放行 + 强制回读（t20-②）
c = cand("l0", (100, 100, 40, 40), "插件", "Button")
c["meta"] = {"validator": "ControlFromPoint(py)"}
d = R.decide({}, R.cluster([c]), {}, {}, 0)
check("decide: l0 + ControlFromPoint 身份一致 → 单源 click + verify_after",
      d["gate"] == "click" and d["single_source"] is True and d["verify_after"] is True,
      "gate=%s single=%s verify=%s" % (d["gate"], d.get("single_source"), d.get("verify_after")))

# 名字否决：低相似度候选被剔除、不参与聚类
keep, vetoed = R.veto_names({"name": "插件"}, [cand("uia", (1, 1, 40, 40), "设置"),
                                               cand("yolo", (9, 9, 40, 40), "", "icon-shape")])
check("veto: 名字明显不符 → 剔除，无名字的保留", len(vetoed) == 1 and len(keep) == 1,
      "keep=%d vetoed=%d" % (len(keep), len(vetoed)))

d = R.decide({}, [], {}, {}, 0)
check("decide: 空候选 → not_found", d["gate"] == "refuse" and d["reason"] == "not_found")

# ---------- 3. 预算硬顶 ----------
def _slow(T, win, q, budget):
    time.sleep(0.6)
    return [cand("template", (1, 1, 10, 10))], {"ran": True, "ms": 600}


R.PROBES["slow"] = _slow
t0 = time.time()
# 2026-12-14 债 locate-dead-runners：_run_batch/_run_par/_run_seq 是同一骨架的三份死拷贝（生产只有
# _run_par_map 在用），已删。这里改用生产执行器验同样的「预算硬顶 / 独立预算」语义。
got, diag = R._run_par_map(None, [("slow", 120)], None, {})
dt = (time.time() - t0) * 1000
del R.PROBES["slow"]
check("预算: 120ms 预算内返回", dt < 400, "%.0fms" % dt)
check("预算: 超时探针回空且标 timeout",
      got.get("slow") == [] and "timeout" in str(diag), str(diag)[:80])

# ---------- 3b. stage2：每探针独立 400ms、并行不互相拖累（t20-③） ----------
def _fast(T, win, q, budget):
    return [cand("template", (5, 5, 20, 20))], {"ran": True, "ms": 30}


def _slow2(T, win, q, budget):
    time.sleep(1.2)
    return [], {"ran": True, "ms": 1200}


R.PROBES["fast"] = _fast
R.PROBES["slow2"] = _slow2
t0 = time.time()
got, diag = R._run_par_map(None, [("fast", 400), ("slow2", 400)], None, {})
dt = (time.time() - t0) * 1000
del R.PROBES["fast"], R.PROBES["slow2"]
check("预算: 并行 stage2 墙钟≈单探针预算（不是两者相加）", dt < 700, "%.0fms" % dt)
check("预算: 快探针有结果、慢探针标 timeout 且不拖累",
      bool(got.get("fast")) and not got.get("slow2") and "timeout" in str(diag),
      "fast=%d slow2=%s" % (len(got.get("fast") or []), str(diag.get("slow2"))[:40]))
# ---------- 2b. t26 文本探针同名歧义 ----------
_rows = [{"rect": [10, 10, 20, 20], "name": "插件", "type": "Button"},
         {"rect": [500, 500, 20, 20], "name": "插件市场", "type": "Button"},
         {"rect": [600, 600, 20, 20], "name": "插件设置", "type": "Button"}]
_c, _m = R.text_filter(_rows, "插件", 100)
check("t26: 有精确同名 → 只留精确那条", len(_c) == 1 and _m["n_exact"] == 1, "n=%d" % len(_c))
check("t26: 被丢掉的兄弟名记进回执", _m["dropped_names"] == ["插件市场", "插件设置"], str(_m["dropped_names"]))
_c2, _m2 = R.text_filter([r for r in _rows if r["name"] != "插件"], "插件", 100)
check("t26: 没有精确同名才退回包含匹配，且降为弱证据",
      len(_c2) == 2 and _m2["n_exact"] == 0 and all(c["score"] <= 0.6 for c in _c2),
      "n=%d scores=%s" % (len(_c2), [c["score"] for c in _c2]))
_d = R.decide({}, R.cluster([R._cand([10, 10, 40, 40], "插件", "Button", "text", 1.0, 0),
                             R._cand([500, 500, 40, 40], "插件", "Button", "text", 1.0, 0)]), {}, {}, 0)
check("t26: 同名控件两处 → refuse/name_ambiguous 并报出两个矩形",
      _d["gate"] == "refuse" and _d["reason"] == "name_ambiguous"
      and "[500, 500, 40, 40]" in _d.get("detail", ""), "reason=%s" % _d.get("reason"))
_d2 = R.decide({}, R.cluster([R._cand([10, 10, 40, 40], "插件", "Button", "text", 1.0, 0),
                              R._cand([500, 500, 40, 40], "", "icon-shape", "yolo", 1.0, 0)]), {}, {}, 0)
check("t26: conflict 的 detail 里带上是哪个名字",
      _d2["reason"] == "conflict" and "插件" in _d2.get("detail", ""), str(_d2.get("detail"))[:80])

# t26-①：文本强锚（唯一精确候选 + 名字完全相等）→ 确定性回执、跳过重感知
_sc, _sm = R.text_filter([{"rect": [1, 1, 20, 20], "name": "应用"}], "应用", 50)
check("t26: 唯一精确候选 → strength=strong",
      _sc[0]["meta"]["strength"] == "strong" and _sm["strength"] == "strong",
      "%s / %s" % (_sc[0]["meta"]["strength"], _sm["strength"]))
_g = R.cluster([R._cand([1, 1, 20, 20], "应用", "Button", "text", 1.0, 0,
                        {"strength": "strong", "exact": True})])
check("t26: 强锚能识别（n_exact=1 且名字完全相等）",
      R._strong_anchor(_g, {"text": {"n_exact": 1, "strength": "strong"}}, {"name": "应用"}) is not None)
check("t26: 两个精确候选不算强锚（仍需歧义处理）",
      R._strong_anchor(_g, {"text": {"n_exact": 2, "strength": "exact_multi"}}, {"name": "应用"}) is None)
check("t26: 名字不完全相等不算强锚",
      R._strong_anchor(_g, {"text": {"n_exact": 1}}, {"name": "应用设置"}) is None)
check("t26: 文本超时（n_exact=0）不算强锚",
      R._strong_anchor(_g, {"text": {"n_exact": 0, "timed_out": True}}, {"name": "应用"}) is None)

check("预算: l0 不在 stage1 预算内（SOURCES1 不含 l0）", "l0" not in R.SOURCES1, str(R.SOURCES1))

# ---------- 3c. t25：text 默认开、独立预算、子进程可回可杀 ----------
check("t25: text 默认在 stage1 计划里", "text" in dict(R.STAGE1_PLAN), str(R.STAGE1_PLAN))
check("t25: 每个探针各自带预算（不是共享池）",
      all(isinstance(b, int) and b > 0 for _n, b in R.STAGE1_PLAN)
      and len({b for _n, b in R.STAGE1_PLAN}) >= 2, str(R.STAGE1_PLAN))
_c, _m = R.probe_text(None, {"hwnd": 999999}, {"name": "插件"}, 400)
check("t25: text 子进程跑通并回 JSON（n/ms 可见）",
      isinstance(_m, dict) and "n" in _m and "ms" in _m and _m.get("child_pid"), str(_m)[:120])
check("t25: text 回来时不拖累别人（ms < 预算+1s）", _m.get("ms", 9999) < 1400, "%sms" % _m.get("ms"))
check("t25: 文本层仍归 structure 组", R.GROUP.get("text") == "structure", R.GROUP.get("text"))

# ---------- 4. 路由：默认关闭 ----------
import 目标 as T  # noqa: E402

calls = []
T.resolve_orig = T.resolve
R.main_orig = R.main
T.resolve = lambda opt: (calls.append("old"), 0)[1]
R.main = lambda argv, mod=None: (calls.append("v0"), 0)[1]
try:
    os.environ.pop("SPINE_RESOLVER", None)
    T.main(["目标.py", "resolve", "--window", "x", "--name", "y", "--dry"])
    check("路由: 无 SPINE_RESOLVER 走老链", calls == ["old"], str(calls))

    os.environ["SPINE_RESOLVER"] = "0"
    calls.clear()
    T.main(["目标.py", "resolve", "--window", "x", "--name", "y", "--dry"])
    check("路由: SPINE_RESOLVER=0 走老链", calls == ["old"], str(calls))

    os.environ["SPINE_RESOLVER"] = "1"
    calls.clear()
    T.main(["目标.py", "resolve", "--window", "x", "--name", "y", "--dry"])
    check("路由: SPINE_RESOLVER=1 走 v0", calls == ["v0"], str(calls))

    os.environ.pop("SPINE_RESOLVER", None)
    calls.clear()
    T.main(["目标.py", "resolve0", "--window", "x", "--name", "y", "--dry"])
    check("路由: resolve0 显式入口走 v0", calls == ["v0"], str(calls))
finally:
    T.resolve = T.resolve_orig
    R.main = R.main_orig
    os.environ.pop("SPINE_RESOLVER", None)

# ---------- 5. 可选真实回归 ----------
if "--real" in sys.argv:
    import subprocess
    t0 = time.time()
    p = subprocess.run([sys.executable, "目标.py", "resolve", "--window", "维修师",
                        "--name", "插件", "--dry"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       cwd=os.path.dirname(os.path.abspath(__file__)))
    dt = time.time() - t0
    out = (p.stdout or "") + (p.stderr or "")
    check("真实回归: 老链回执不含 resolver=v0", '"resolver": "v0"' not in out,
          "%.0fs exit=%d" % (dt, p.returncode))
    check("真实回归: 老链回执含 registry", "registry" in out)



# t26: 端到端——文本强锚必须 click 且不吃 stage2、不重感知
_orig_probes = dict(R.PROBES)
try:
    class _FakeT:
        @staticmethod
        def pick_window(w):
            return {"hwnd": 1, "title": "维修师", "left": 0, "top": 0,
                    "right": 1600, "bottom": 1200, "w": 1600, "h": 1200}, None

    def _mkf(cands=None, meta=None, ms=5):
        def f(T, win, q, b):
            return (cands or []), dict({"ran": True, "ms": ms, "n": len(cands or [])}, **(meta or {}))
        return f

    _tc = [R._cand([224, 12, 64, 40], "应用", "Button", "text", 1.0, 80,
                   {"strength": "strong", "exact": True})]
    R.PROBES = {"l0": _mkf(), "uia": _mkf(), "web": _mkf(),
                "text": _mkf(_tc, {"strength": "strong", "n_exact": 1, "names": ["应用"]}, 80),
                "template": _mkf(), "yolo": _mkf(), "icon": _mkf(), "ocr": _mkf()}
    _o = R.resolve_v0(_FakeT, {"window": "维修师", "name": "应用", "dry": True})
    check("t26: 强锚端到端 → click/deterministic/stage1/零重感知",
          _o["gate"] == "click" and _o.get("deterministic") is True
          and _o.get("stage") == "stage1" and int(_o.get("reperceive_count") or 0) == 0
          and _o.get("rect") == [224, 12, 64, 40],
          "%s %s %s %s" % (_o.get("gate"), _o.get("deterministic"), _o.get("stage"), _o.get("rect")))
    check("t26: 强锚端到端不吃 stage2",
          "stage2" not in (_o.get("probes") or {}), str(list((_o.get("probes") or {}).keys())))
    check("t26: 强锚端到端 groups 只有 structure",
          _o.get("source_groups") == {"text": "structure"}, str(_o.get("source_groups")))
finally:
    R.PROBES = _orig_probes
# ---------- t28：vision 单源只报候选 / 同名多处不强锚 / yolo 800ms ----------
_cv = R.cluster([R._cand([10, 10, 30, 30], "插件", "icon", "yolo", 0.9, 10, {})])
_dv = R.decide({"name": "插件"}, _cv, {}, {"s1": 250, "s2": 400}, 0)
check("t28: vision 单源 → refuse/vision_only",
      _dv["gate"] == "refuse" and _dv["reason"] == "vision_only",
      "%s/%s" % (_dv["gate"], _dv.get("reason")))
check("t28: vision 单源仍报候选（不许点但要说清有哪些）",
      len(_dv.get("candidates") or []) > 0, str(len(_dv.get("candidates") or [])))

_cs = R.cluster([R._cand([10, 10, 30, 30], "插件", "Button", "text", 1.0, 10, {}),
                 R._cand([11, 11, 31, 31], "插件", "icon", "yolo", 0.9, 10, {})])
_ds = R.decide({"name": "插件"}, _cs, {}, {"s1": 250, "s2": 400}, 0)
check("t28: structure+vision 交叉一致 → 仍 click（没误杀）",
      _ds["gate"] == "click" and not _ds["single_source"], "%s single=%s" % (_ds["gate"], _ds["single_source"]))

_a1 = R._cand([0, 0, 20, 20], "对话", "Button", "text", 1.0, 10, {"strength": "strong", "exact": True})
_a2 = R._cand([0, 100, 20, 20], "对话", "Button", "text", 1.0, 10, {"strength": "strong", "exact": True})
_cl2 = R.cluster([_a1, _a2])
check("t28: 同名两处（页签+侧栏）→ 不做强锚",
      R._strong_anchor(_cl2, {"text": {"n_exact": 1, "strength": "strong"}}, {"name": "对话"}) is None)
check("t28: 名字只出现一处 → 仍是强锚",
      R._strong_anchor(R.cluster([_a1]), {"text": {"n_exact": 1, "strength": "strong"}},
                       {"name": "对话"}) is not None)

# 2026-12-14 债 locate-dead-probes：icon/ocr 是空探针已摘，stage2 只剩 template(400) + yolo(800)。
# 这条断言原来还要求 icon/ocr 各 400 —— 那是「空槽也占预算」的旧契约，改成断言没有空槽。
_s2 = dict(R.STAGE2_PLAN)
check("t28: yolo 独立预算 800ms、template 400ms、没有空探针槽",
      _s2.get("yolo") == 800 and _s2.get("template") == 400
      and "icon" not in _s2 and "ocr" not in _s2,
      str(_s2))

_orig2 = dict(R.PROBES)
try:
    class _FakeT2:
        @staticmethod
        def pick_window(w):
            return {"hwnd": 1, "title": "维修师", "left": 0, "top": 0,
                    "right": 1600, "bottom": 1200, "w": 1600, "h": 1200}, None

    def _mkv(cands=None, meta=None, ms=5):
        def f(T, win, q, b):
            return (cands or []), dict({"ran": True, "ms": ms, "n": len(cands or [])}, **(meta or {}))
        return f

    _yc = [R._cand([558, 497, 355, 56], "插件", "icon", "yolo", 0.9, 420, {})]
    R.PROBES = {"l0": _mkv(), "uia": _mkv(), "web": _mkv(),
                "text": _mkv(meta={"timed_out": True, "n_exact": 0}),
                "template": _mkv(), "yolo": _mkv(_yc, {"n": 1}, 420),
                "icon": _mkv(), "ocr": _mkv()}
    _ov = R.resolve_v0(_FakeT2, {"window": "维修师", "name": "插件", "dry": True})
    check("t28: vision-only 端到端 → refuse/vision_only，rect 为空（不点）",
          _ov["gate"] == "refuse" and _ov.get("reason") == "vision_only" and not _ov.get("rect"),
          "%s/%s rect=%s" % (_ov["gate"], _ov.get("reason"), _ov.get("rect")))
    check("t28: vision-only 回执带 candidates 且 budget 写明 yolo=800",
          len(_ov.get("candidates") or []) > 0
          and (_ov.get("budget_ms") or {}).get("stage2_per_probe", {}).get("yolo") == 800,
          str((_ov.get("budget_ms") or {}).get("stage2_per_probe")))
finally:
    R.PROBES = _orig2

# ---------- t31：structure 探针的 python UIA 客户端回退（桌面根） ----------
_calls31 = []


class _FakeUIA3:
    @staticmethod
    def uia_find(win, name, **kw):
        _calls31.append(("helper", name))
        return [], {"engine": "uia-net", "timed_out": False,
                    "budget_ms": kw.get("budget_ms")}, None

    @staticmethod
    def py_uia_find(win, name, type_=None, cls=None, budget_ms=800, from_desktop=False):
        _calls31.append(("py", name, from_desktop))
        return ([{"n": "此电脑", "t": "ListItem", "c": "", "r": [12, 12, 44, 44],
                  "off": False, "en": True}],
                {"engine": "uia-py", "root": "desktop", "nodes_scanned": 152,
                 "truncated": False, "budget_ms": budget_ms}, None)


_fc31, _fm31 = R.probe_uia(_FakeUIA3, {"hwnd": 66016, "cls": "Progman"}, {"name": "此电脑"}, 600)
check("t31: helper 0 命中 → 回退 python UIA（FromHandle 子树，Lead 2026-11-26 改为 from_desktop=False；"
      "桌面根 BFS 每节点约 7s 会超时，clientside provider 341ms 够）",
      [c[0] for c in _calls31] == ["helper", "py"] and _calls31[1][2] is False
      and _fm31.get("fallback", {}).get("ran") is True, str(_calls31))
check("t31: 回退拿到桌面图标 → source=uia / rect / engine=uia-py / mode=fallback",
      len(_fc31) == 1 and _fc31[0]["source"] == "uia" and _fc31[0]["rect"] == [12, 12, 44, 44]
      and _fc31[0]["meta"].get("engine") == "uia-py"
      and _fc31[0]["meta"].get("mode") == "fallback",
      str(_fc31[0] if _fc31 else None))

_calls31.clear()


class _FakeUIA4:
    @staticmethod
    def uia_find(win, name, **kw):
        _calls31.append("helper")
        return ([{"n": "插件", "t": "Button", "c": "Button", "r": [10, 10, 40, 40]}],
                {"engine": "uia-net", "timed_out": False}, None)

    @staticmethod
    def py_uia_find(*a, **k):
        _calls31.append("py")
        return [], {}, None


_fc32, _fm32 = R.probe_uia(_FakeUIA4, {"hwnd": 1, "cls": "Chrome_WidgetWin_1"}, {"name": "插件"}, 600)
check("t31: helper 命中 → 不跑回退（不白付慢引擎）",
      _calls31 == ["helper"] and len(_fc32) == 1 and "fallback" not in _fm32, str(_calls31))


class _FakeUIA5:
    @staticmethod
    def uia_find(win, name, **kw):
        return [], {"engine": "uia-net"}, None


_fc33, _fm33 = R.probe_uia(_FakeUIA5, {"hwnd": 1, "cls": "Chrome_WidgetWin_1"}, {"name": "x"}, 600)
check("t31: T 没有 py_uia_find → 空结果、不抛错",
      _fc33 == [] and _fm33.get("n") == 0, str(_fm33))

# ---------- t33：structure 精确唯一命中 → vision 分歧只记录不拦点 ----------
def _mkp33(uia=None, text=None, yolo=None):
    def _f(c):
        def g(T, w, q, b):
            return (c or []), {"ran": True, "n": len(c or [])}
        return g
    return {"l0": _f([]), "uia": _f(uia), "text": _f(text), "web": _f([]),
            "template": _f([]), "yolo": _f(yolo), "icon": _f([]), "ocr": _f([])}


class _FakeT33:
    @staticmethod
    def pick_window(w):
        return {"hwnd": 1, "title": "维修师", "left": 0, "top": 0,
                "right": 1600, "bottom": 1200, "w": 1600, "h": 1200}, None


_u_exact = [R._cand([100, 100, 40, 40], "插件", "Button", "uia", 1.0, 5,
                    {"exact": True, "engine": "uia-net", "mode": "find"})]
_y_bad = [R._cand([400, 400, 40, 40], "", "icon-shape", "yolo", 0.8, 300, {})]

_g = R._exact_structure_cluster(R.cluster(_u_exact), {}, {"name": "插件"})
check("t33: UIA 精确唯一 → 认作 structure 精确唯一命中",
      bool(_g) and _g["rect"] == [100, 100, 40, 40], str(_g and _g["rect"]))
_text_g = R._exact_structure_cluster(
    R.cluster([R._cand([10, 10, 30, 30], "插件", "Button", "text", 1.0, 5,
                       {"strength": "strong", "exact": True})]),
    {"text": {"n_exact": 1, "strength": "strong"}}, {"name": "插件"})
check("t33: 文本层 n_exact=1 也算 structure 精确唯一命中", bool(_text_g))
_dup_c = [R._cand([100, 100, 40, 40], "插件", "Button", "uia", 1.0, 5, {"exact": True}),
          R._cand([100, 400, 40, 40], "插件", "Button", "uia", 1.0, 5, {"exact": True})]
_dup = R.cluster(_dup_c)
check("t33: 同名两处 → 不算精确唯一（仍走 name_ambiguous）",
      R._exact_structure_cluster(_dup, {}, {"name": "插件"}) is None)
check("t33: 没有 structure 证据（纯 vision）→ 不认",
      R._exact_structure_cluster(R.cluster([R._cand([1, 1, 20, 20], "插件", "icon", "yolo", 0.9, 5, {})]),
                                 {}, {"name": "插件"}) is None)
check("t33: python UIA 回退的 exact 成员也算（t31 回退路复用）",
      bool(R._exact_structure_cluster(
          R.cluster([R._cand([12, 12, 44, 44], "此电脑", "ListItem", "uia", 1.0, 9,
                             {"exact": True, "engine": "uia-py", "mode": "fallback"})]),
          {}, {"name": "此电脑"})))

_orig33 = dict(R.PROBES)
try:
    R.PROBES = _mkp33(uia=_u_exact, yolo=_y_bad)
    _o33 = R.resolve_v0(_FakeT33, {"window": "维修师", "name": "插件", "dry": True})
    check("t33: 强锚 + vision 分歧 → click（不再 conflict 拒点）",
          _o33["gate"] == "click" and _o33.get("rect") == [100, 100, 40, 40],
          "%s rect=%s" % (_o33.get("gate"), _o33.get("rect")))
    check("t33: 分歧被记录：conflict 留着 + conflict_ignored=vision",
          bool(_o33.get("conflict")) and _o33.get("conflict_ignored") == "vision",
          str(_o33.get("conflict_ignored")))
    check("t33: 强锚优先的 click 要 deterministic + 点后回读",
          _o33.get("deterministic") is True and _o33.get("verify_after") is True,
          "det=%s verify=%s" % (_o33.get("deterministic"), _o33.get("verify_after")))
    check("t33: 强锚跳过重感知（reperceive_count=0）",
          int(_o33.get("reperceive_count") or 0) == 0, str(_o33.get("reperceive_count")))

    _u_weak = [R._cand([100, 100, 40, 40], "插件", "Button", "uia", 0.7, 5,
                       {"exact": False, "engine": "uia-net", "mode": "find"})]
    R.PROBES = _mkp33(uia=_u_weak, yolo=_y_bad)
    _o33b = R.resolve_v0(_FakeT33, {"window": "维修师", "name": "插件", "dry": True})
    check("t33: 不是精确唯一（包含命中）+ vision 分歧 → 仍 refuse/conflict",
          _o33b["gate"] == "refuse" and _o33b.get("reason") == "conflict",
          "%s/%s" % (_o33b.get("gate"), _o33b.get("reason")))

    R.PROBES = _mkp33(uia=_dup_c)
    _o33c = R.resolve_v0(_FakeT33, {"window": "维修师", "name": "插件", "dry": True})
    check("t33: 同名两处不被强锚覆盖 → 仍 refuse/name_ambiguous",
          _o33c["gate"] == "refuse" and _o33c.get("reason") == "name_ambiguous",
          "%s/%s" % (_o33c.get("gate"), _o33c.get("reason")))
finally:
    R.PROBES = _orig33

print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
