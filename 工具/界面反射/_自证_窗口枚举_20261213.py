# -*- coding: utf-8 -*-
"""自证 A/B/C：窗口枚举一致性取证。

用法
  python _自证_窗口枚举_20261213.py --probe            # 探针指纹（写 _probe指纹.json）
  python _自证_窗口枚举_20261213.py --before <out.json> # 改前：各实现各跑一次
  python _自证_窗口枚举_20261213.py --after  <out.json> # 改后：同上（各实现应已改调 窗口表）
  python _自证_窗口枚举_20261213.py --trio   <out.json> # 窗口表 三预设 + 与 before 对齐/差集

每个探针在**独立子进程**里跑：一个模块 import 卡死/抛异常不拖死整轮，且
「同一时刻」靠父进程顺序连跑 + 记录每个探针的起止时间戳来交代。
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SELF = os.path.abspath(__file__)

# name, module, callable-expr, shape
PROBES = [
    ("目标.enum_windows", "目标", "enum_windows()", "dict"),
    ("感官.enum_windows", "感官", "enum_windows()", "dict"),
    ("探针.list_windows", "探针", "list_windows()", "tuple3"),
    ("反射表._visible_windows", "反射表", "_visible_windows()", "tuple2"),
    ("反射服务._enum_windows", "反射服务", "_enum_windows()", "tuple2"),
    ("脊髓统._win_all", "脊髓统", "_win_all()", "dict"),
    ("脊髓统._win_list", "脊髓统", '_win_list("")', "dict"),
    ("脊髓统._top_hwnds", "脊髓统", "_top_hwnds()", "set"),
    ("脊髓统._z_windows", "脊髓统", "_z_windows()", "dict_ltrb"),
    ("断言.enum_windows", "断言", "enum_windows()", "tuple2_or_err"),
    ("网页帧._client_rects", "网页帧", "_client_rects()", "tuple5"),
    ("语义._win32_windows", "语义", "_win32_windows()", "dict"),
]


def _norm(shape, val):
    """统一成 [{"hwnd":int,"title":str,"extra":any}]。"""
    out = []
    if shape in ("dict", "dict_ltrb"):
        for w in (val or []):
            out.append({"hwnd": int(w.get("hwnd") or 0), "title": w.get("title") or "",
                        "extra": w.get("rect")})
    elif shape == "tuple2":
        for w in (val or []):
            out.append({"hwnd": int(w[0]), "title": w[1] or "", "extra": None})
    elif shape == "tuple3":
        for w in (val or []):
            out.append({"hwnd": int(w[0]), "title": w[1] or "", "extra": w[2]})
    elif shape == "tuple5":
        for w in (val or []):
            out.append({"hwnd": int(w[0]), "title": "", "extra": list(w[1:])})
    elif shape == "set":
        for h in (val or []):
            out.append({"hwnd": int(h), "title": "", "extra": None})
    elif shape == "tuple2_or_err":
        lst, err = val if isinstance(val, tuple) else (val, "")
        if err:
            raise RuntimeError("枚举失败: %s" % err)
        for w in (lst or []):
            out.append({"hwnd": int(w["hwnd"]), "title": w.get("title") or "", "extra": w.get("rect")})
    return out


def child(name):
    """子进程：import 一个模块，跑一个探针，吐 JSON 到 stdout。"""
    rec = {"name": name, "ok": False, "error": "", "rows": [], "t0": time.time(), "elapsed": 0.0}
    for nm, modname, expr, shape in PROBES:
        if nm != name:
            continue
        try:
            sys.path.insert(0, HERE)
            os.chdir(HERE)
            mod = __import__(modname)
            t = time.time()
            try:
                val = eval(expr, {"__builtins__": __builtins__}, vars(mod))   # noqa: S307
            finally:
                rec["elapsed"] = round(time.time() - t, 3)
            rec["rows"] = _norm(shape, val)
            rec["ok"] = True
        except Exception as e:
            rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:300])
        break
    rec["t1"] = time.time()
    print(json.dumps(rec, ensure_ascii=False))


def run_all(out_path, timeout=120):
    agg = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "probes": []}
    for nm, _, _, _ in PROBES:
        t0 = time.time()
        try:
            p = subprocess.run([sys.executable, SELF, "--child", nm], cwd=HERE,
                               capture_output=True, text=True, timeout=timeout,
                               encoding="utf-8", errors="replace")
            lines = [l for l in (p.stdout or "").strip().splitlines() if l.startswith("{")]
            rec = json.loads(lines[-1]) if lines else {
                "name": nm, "ok": False, "rows": [],
                "error": "child 无输出 rc=%s stderr=%s" % (p.returncode, (p.stderr or "")[-300:]),
                "elapsed": round(time.time() - t0, 2)}
        except subprocess.TimeoutExpired:
            rec = {"name": nm, "ok": False, "rows": [], "elapsed": round(time.time() - t0, 2),
                   "error": "timeout %ss" % timeout}
        rec["wall"] = [round(t0, 3), round(time.time(), 3)]
        agg["probes"].append(rec)
        print("%-26s %-5s %3d 窗  %5.2fs  %s" % (
            nm, "ok" if rec.get("ok") else "FAIL", len(rec.get("rows") or []),
            rec.get("elapsed") or 0, (rec.get("error") or "")[:100]))
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with io.open(out_path, "w", encoding="utf-8") as f:
        json.dump(agg, f, ensure_ascii=False, indent=1)
    print("\n-> %s" % out_path)
    return agg


def trio(out_path, before_path):
    import 窗口表 as WT   # noqa: E402
    res = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "presets": {}}
    for p in ("全部", "可见", "可交互"):
        rows = WT.列举(过滤=p, 排序="z")
        res["presets"][p] = [{"hwnd": w["hwnd"], "title": w["title"]} for w in rows]
    res["有标题"] = [{"hwnd": w["hwnd"], "title": w["title"]} for w in WT.列举(过滤="有标题")]

    before = {}
    if before_path and os.path.exists(before_path):
        with io.open(before_path, "r", encoding="utf-8") as f:
            bg = json.load(f)
        for r in bg["probes"]:
            before[r["name"]] = r

    # C：并集
    union = set()
    per = {}
    for nm, r in before.items():
        s = {int(x["hwnd"]) for x in (r.get("rows") or [])}
        per[nm] = s
        if r.get("ok"):
            union |= s
    all_set = {int(x["hwnd"]) for x in res["presets"]["全部"]}
    res["C"] = {"union_size": len(union), "all_size": len(all_set),
                "missing": sorted(union - all_set),
                "extra": sorted(all_set - union)}
    # B：与某份逐项对齐
    res["B"] = {"counts": {k: len(v) for k, v in res["presets"].items()},
                "有标题": len(res["有标题"]),
                "per_impl": {k: len(v) for k, v in per.items()}}

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with io.open(out_path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)

    print("窗口表：全部 %d / 可见 %d / 有标题 %d / 可交互 %d" % (
        len(res["presets"]["全部"]), len(res["presets"]["可见"]),
        len(res["有标题"]), len(res["presets"]["可交互"])))
    print("改前各实现窗口数：")
    for k, v in sorted(res["B"]["per_impl"].items(), key=lambda kv: -kv[1]):
        print("  %-26s %3d" % (k, v))
    print("C：改前并集 %d，全部 预设 %d，漏 %d 个，多 %d 个" % (
        len(union), len(all_set), len(res["C"]["missing"]), len(res["C"]["extra"])))
    if res["C"]["missing"]:
        print("  漏的：", res["C"]["missing"][:20])
    for k, v in per.items():
        d1 = v - all_set
        d2 = all_set - v
        print("  对比 %-26s 它独有(不在全部里)=%d  全部有它没=%d" % (k, len(d1), len(d2)))
    with io.open(out_path.replace(".json", "_detail.json"), "w", encoding="utf-8") as f:
        json.dump({"per": {k: sorted(v) for k, v in per.items()},
                   "all": sorted(all_set)}, f, ensure_ascii=False)
    print("-> %s" % out_path)
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        raise SystemExit(2)
    if a[0] == "--child":
        child(a[1])
    elif a[0] == "--before":
        run_all(a[1])
    elif a[0] == "--after":
        run_all(a[1])
    elif a[0] == "--trio":
        trio(a[1], a[2] if len(a) > 2 else "")
    else:
        print(__doc__)
        raise SystemExit(2)
