# -*- coding: utf-8 -*-
"""_对照_定位路径_20261213.py —— 改前直连 vs 改后定位层：同一份响应字节喂两条路径，逐条比对。

代码来源都是**原文抠出来的**：
  旧：`.rollback\\20261213-164500-fix-seq-locate\\files\\工具\\界面反射\\序列.py` 里 click_kind 段；
  新：当前 `序列.py` 里 click_kind 段（调 目标.svc_locate_kind / svc_perceive）。

A. 真服务取一份 fixture（/locate2 + /perceive 的真实响应字节）；
B. 同一份 fixture 喂两条路径 → 比 box / keep(IoU) / 点击点 / 失败原因；
C. 随机 300 组 fixture（含阈值附近的重叠）再比一遍，确认判据没动。

只读本机 8811；不动键鼠。
"""
import json
import os
import random
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 本地鉴权  # noqa: E402,F401  （与 序列.py 同款 token 补丁）
import 目标 as T  # noqa: E402

BACKUP = os.path.join(HERE, ".rollback", "20261213-164500-fix-seq-locate",
                      "files", "工具", "界面反射", "序列.py")


def _grab(src_path, start_marker, end_marker):
    src = open(src_path, encoding="utf-8").read()
    i0 = src.index(start_marker)
    i1 = src.index(end_marker, i0)
    return src[i0:i1]


def build_fn(block, name):
    """把 click_kind 段变成函数；末尾把局部 box/keep 交出来（exec 的 ns 里没有局部量）。"""
    lines = block.splitlines()[1:]          # 去掉外层 if
    body = "\n".join(l[8:] if len(l) >= 8 else l for l in lines)
    code = ("def %s():\n" % name) + body + \
        "\n    return {'box': locals().get('box'), 'keep': locals().get('keep')}\n"
    ns = {"json": json, "act": lambda *a, **k: (True, "ok"),
          "_fail": lambda *a, **k: {"__fail__": (a[2] or {}).get("why") if len(a) > 2 else None},
          "results": [], "i": 0, "name": "click_kind", "_tr": {}, "before": None,
          "moved": 0, "st": {"click_kind": "input_box"}}
    exec(compile(code, "<%s>" % name, "exec"), ns)
    return ns[name]


def _pack(r):
    if isinstance(r, dict) and "__fail__" in r:
        return {"fail": r["__fail__"], "box": None, "keep": None, "pt": None}
    b = (r or {}).get("box")
    return {"fail": None, "box": b, "keep": (r or {}).get("keep"),
            "pt": ((b[0] + b[2] // 2, b[1] + b[3] // 2) if b else None)}


def run_old(fixture):
    fn = build_fn(_grab(BACKUP, OLD_START, OLD_END), "_old")

    class _R:
        def __init__(self, b):
            self._b = b

        def read(self):
            return self._b

    real = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=None: _R(
        fixture["locate"] if "locate2" in req.full_url else fixture["perceive"])
    try:
        r = fn()
    finally:
        urllib.request.urlopen = real
    return _pack(r)


def run_new(fixture):
    fn = build_fn(_grab(os.path.join(HERE, "序列.py"), OLD_START, NEW_END), "_new")
    real_post = T.svc_post
    jl, jp = json.loads(fixture["locate"]), json.loads(fixture["perceive"])

    def fake_post(path, body, timeout_s=6.0):
        if path == T._SVC_PATH_LOCATE2:
            return jl, "ok", "", 200, 1
        return jp, "ok", "", 200, 1

    T.svc_post = fake_post
    try:
        r = fn()
    finally:
        T.svc_post = real_post
    return _pack(r)


def real_fixture():
    tok = T._svc_token()
    out = {}
    for key, path, body in (("locate", T._SVC_PATH_LOCATE2, {"kind": "input_box"}),
                            ("perceive", T._SVC_PATH_PERCEIVE, {"seconds": 0.4, "every": 0.2})):
        req = urllib.request.Request(T.svc_url(path), data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        if tok:
            req.add_header("Authorization", "Bearer " + tok)
        out[key] = urllib.request.urlopen(req, timeout=10).read()
    return out


def synth(rnd):
    x, y = rnd.randint(0, 800), rnd.randint(0, 500)
    w, h = rnd.randint(20, 400), rnd.randint(20, 200)
    loc = {"ok": True, "candidates": [{"box": [x, y, w, h]}] if rnd.random() > 0.1 else []}
    tracks = []
    for _ in range(rnd.randint(0, 3)):
        bw, bh = rnd.randint(10, 400), rnd.randint(10, 200)
        if rnd.random() < 0.6:                   # 贴目标放，制造阈值附近的重叠
            tracks.append({"last_box": [x + rnd.randint(-w // 2, w // 2),
                                        y + rnd.randint(-h // 2, h // 2), bw, bh]})
        else:
            tracks.append({"last_box": [rnd.randint(0, 900), rnd.randint(0, 600), bw, bh]})
    return {"locate": json.dumps(loc).encode(),
            "perceive": json.dumps({"ok": True, "frames": 2, "tracks": tracks}).encode()}


OLD_START = '        if "click_kind" in st:'
OLD_END = '            _pt = (x + w // 2, y + h // 2)'
NEW_END = '            _pt = (x + w // 2, y + h // 2)'


def main():
    print("== A. 真实 fixture ==")
    fx = real_fixture()
    print("locate  :", " ".join(fx["locate"].decode().split())[:220])
    print("perceive:", " ".join(fx["perceive"].decode().split())[:220])
    print("== B. 同一 fixture 两条路径 ==")
    o, w = run_old(fx), run_new(fx)
    print("real old=%s" % json.dumps(o, ensure_ascii=False))
    print("real new=%s" % json.dumps(w, ensure_ascii=False))
    print("real SAME=%s" % (o == w))

    print("== C. 随机 300 组 ==")
    rnd = random.Random(20261213)
    bad, click_yes, stop_no, wording = 0, 0, 0, 0
    for _ in range(300):
        f = synth(rnd)
        o, w = run_old(f), run_new(f)
        if o.get("fail") and w.get("fail") and o["fail"] in w["fail"]:
            wording += 1
            o = dict(o, fail=w["fail"])
        if o != w:
            bad += 1
            if bad <= 3:
                print("MISMATCH old=%s new=%s fx=%s" % (o, w, f))
        if o.get("keep") is True:
            click_yes += 1
        if o.get("fail"):
            stop_no += 1
    print(json.dumps({"random": 300, "mismatch": bad, "click_cases": click_yes,
                      "stop_cases": stop_no, "wording_only": wording}, ensure_ascii=False))
    return 0 if (bad == 0 and o == w) else 1


if __name__ == "__main__":
    sys.exit(main())
