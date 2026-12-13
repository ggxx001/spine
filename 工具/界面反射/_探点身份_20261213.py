# -*- coding: utf-8 -*-
"""落点身份三路对照探针（locate-point-identity-three，2026-12-13）。

只读：只调 UIA / ControlFromPoint，不点键鼠、不写缓存、不改窗口。

两种跑法：
  python _探点身份_20261213.py [模块路径] --dump 夹具.json    # 现场抓夹具（几何+entry）
  python _探点身份_20261213.py [模块路径] --use 夹具.json     # 用同一批输入跑三路

「同批输入」靠 --dump/--use：屏幕会动（16:14 分辨率 2560x1440→1707x960，
记事本标题也被改过），现场各扫一遍就不是同一批了。夹具只在抓取时用一次，
之后改前/改后两个模块跑的是同一份坐标与 entry。

六组：
  G1 正落在控件上   entry = 落点上那个有名字的控件
  G2 落在子元素上   entry = 同 pid、矩形完整包住 G1 且面积 ≥4 倍的容器
  G3 落在空处       entry = G1 控件，坐标离开矩形（屏幕右下角）
  G4 落在别家窗口上 entry 的 pid = 目标窗，落点属于别的进程
  G5 被遮挡处       entry = 真实全屏根窗，落点在它矩形内却命中另一个进程（overlay 盖住）
  G6 refind 档（桩）py 被拒 + net 本机本来就拒时，靠精确名字 FindFirst 复核
"""
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def load(path):
    from importlib.machinery import SourceFileLoader
    name = "目标_ptprobe"
    loader = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    loader.exec_module(m)
    return m


def jd(v):
    return json.dumps(v, ensure_ascii=False, default=str)


def brief_node(n):
    if not n:
        return None
    return {"name": (n.get("uia_name") or "")[:36], "type": n.get("type"), "cls": n.get("class"),
            "rect": n.get("rect"), "pid": n.get("pid"), "via": n.get("via"), "relax": n.get("relax")}


def pick_target(m):
    wins = m.enum_windows()
    dsh = [w for w in wins if "DeepSeek Harness" in (w.get("title") or "")]
    if dsh:
        return dsh[0], wins
    for w in wins:
        r = w["rect"]
        if r[2] > 300 and r[3] > 200 and not w.get("minimized"):
            return w, wins
    return None, wins


def scan_points(m, win):
    l, t, w, h = win["rect"]
    out = []
    for kx in (0.2, 0.35, 0.5, 0.65, 0.8):
        for ky in (0.2, 0.35, 0.5, 0.65, 0.8):
            x, y = l + int(w * kx), t + int(h * ky)
            n, e = m._py_point(x, y)
            out.append(((x, y), n, e))
    return out


def dump_fixture(m):
    target, wins = pick_target(m)
    env = {"screen": m.u32.GetSystemMetrics(0), "screen_h": m.u32.GetSystemMetrics(1),
           "target": (target or {}).get("title"), "target_hwnd": (target or {}).get("hwnd"),
           "target_pid": int((target or {}).get("pid") or 0),
           "windows": [(w["hwnd"], (w["title"] or "")[:28], w["pid"], w["rect"]) for w in wins]}
    groups = {}

    pts = scan_points(m, target)
    named = [p for p in pts
             if p[1] and (p[1].get("uia_name") or "").strip()
             and int(p[1].get("pid") or 0) == env["target_pid"]
             and len((p[1].get("uia_name") or "").strip()) <= 30
             and (p[1].get("rect") or [0, 0, 0, 0])[2] * (p[1].get("rect") or [0, 0, 0, 0])[3]
             < 0.06 * env["screen"] * env["screen_h"]]
    if not named:
        for x in range(100, env["screen"] - 100, 120):
            for y in range(100, env["screen_h"] - 100, 100):
                n, e = m._py_point(x, y)
                if (n and (n.get("uia_name") or "").strip()
                        and int(n.get("pid") or 0) == env["target_pid"]
                        and len((n.get("uia_name") or "").strip()) <= 30):
                    named = [((x, y), n, e)]
                    break
            if named:
                break
    if not named:
        raise SystemExit("找不到目标窗里名字短、体积小的 UIA 落点，无法构造 G1")
    named.sort(key=lambda p: len((p[1].get("uia_name") or "")))
    (x1, y1), n1, _ = named[0]
    r1 = n1["rect"]
    p1 = int(n1.get("pid") or 0)
    hwnd1 = int(target["hwnd"])
    g1_entry = {"name": n1.get("uia_name"), "cls": n1.get("class"), "type": n1.get("type"),
                "rect": list(r1), "pid": p1, "hwnd": hwnd1}
    groups["G1"] = {"label": "G1 正落在控件上", "center": [x1, y1], "entry": g1_entry}

    # G2：同 pid、矩形包含 G1 且面积 ≥4 倍的容器（真实节点，从目标窗的 helper tree 里挑）
    g2_entry = None
    jt, et = m._HELP.call("tree --hwnd %d --max 400" % hwnd1, timeout=3.0)
    best = None
    for nd in ((jt or {}).get("nodes") or []):
        rr = nd.get("r") or [0, 0, 0, 0]
        if rr[2] <= 0 or rr[3] <= 0:
            continue
        if int(nd.get("pid") or 0) not in (0, p1):
            continue
        if not (rr[0] <= r1[0] and rr[1] <= r1[1]
                and r1[0] + r1[2] <= rr[0] + rr[2] and r1[1] + r1[3] <= rr[1] + rr[3]):
            continue
        if rr[2] * rr[3] < 4 * (r1[2] * r1[3]):
            continue
        area = rr[2] * rr[3]
        if best is None or area < best[0]:
            best = (area, nd, rr)
    if best is not None:
        nd, rr = best[1], best[2]
        g2_entry = {"name": nd.get("n"), "cls": nd.get("c"), "type": nd.get("t"),
                    "rect": list(rr), "pid": p1, "hwnd": hwnd1}
    groups["G2"] = {"label": "G2 落在子元素上", "center": [x1, y1], "entry": g2_entry}

    xe, ye = max(2, int(env["screen"] * 0.97)), max(2, int(env["screen_h"] * 0.97))
    groups["G3"] = {"label": "G3 落在空处", "center": [xe, ye], "entry": dict(g1_entry)}

    # G4 落在别家窗口上：落点在目标窗矩形**之外**、命中别的进程（点到别人的窗口去了）
    tl, tt, tw, th = target["rect"]
    foreign = None
    cands = [(2490, 1390), (2470, 1380), (20, env["screen_h"] - 30)]
    cands += [(x, env["screen_h"] - 12) for x in range(tl + 200, tl + tw - 40, 160)]
    for c in cands:
        if tl <= c[0] <= tl + tw and tt <= c[1] <= tt + th:
            continue
        n, e = m._py_point(c[0], c[1])
        if n and int(n.get("pid") or 0) not in (0, p1):
            foreign = (c, n)
            break
    if foreign is not None:
        (xf, yf), nf = foreign
        groups["G4"] = {"label": "G4 落在别家窗口上", "center": [xf, yf],
                        "entry": {"name": "目标窗里本该在这儿的控件", "cls": "Pane", "type": "Pane",
                                  "rect": [xf - 40, yf - 40, 80, 80], "pid": p1, "hwnd": hwnd1},
                        "note": {"落点实际": {"pid": nf.get("pid"), "cls": nf.get("class"),
                                              "rect": nf.get("rect")}}}
    else:
        groups["G4"] = {"label": "G4 落在别家窗口上", "center": None, "entry": None,
                        "note": "当轮没找到目标窗外、属于别家进程的落点"}

    # G5 被遮挡处：entry 是目标窗里**真实存在**的容器（G2 那个 pane），落点落在它矩形内，
    # 命中的却是另一个进程——控件还在原位，点被别的窗口盖住了。
    g5 = None
    if g2_entry:
        cr = g2_entry["rect"]
        for (x, y), n, e in pts:
            if n and int(n.get("pid") or 0) not in (0, p1):
                g5 = {"label": "G5 被遮挡处", "center": [x, y], "entry": dict(g2_entry),
                      "note": {"盖住它的": {"pid": n.get("pid"), "cls": n.get("class"),
                                            "rect": n.get("rect")}}}
                break
        if g5 is None:
            for x in range(cr[0] + 20, cr[0] + cr[2] - 20, 90):
                for y in range(cr[1] + 20, cr[1] + cr[3] - 20, 90):
                    n, e = m._py_point(x, y)
                    if n and int(n.get("pid") or 0) not in (0, p1):
                        g5 = {"label": "G5 被遮挡处", "center": [x, y], "entry": dict(g2_entry),
                              "note": {"盖住它的": {"pid": n.get("pid"), "cls": n.get("class"),
                                                    "rect": n.get("rect")}}}
                        break
                if g5:
                    break
    groups["G5"] = g5 or {"label": "G5 被遮挡处", "center": None, "entry": None,
                          "note": "目标窗容器里没有属于别家进程的落点，构造不出遮挡"}

    g6 = None
    for w in wins:
        if not (w.get("title") or "").strip() or w.get("minimized"):
            continue
        j, err = m._HELP.call("find --hwnd %d --name %s" % (w["hwnd"], w["title"]), timeout=1.5)
        nodes = (j or {}).get("nodes") or []
        if len(nodes) == 1:
            nn = nodes[0]
            rr = nn.get("r") or [0, 0, 0, 0]
            if rr[2] > 0 and rr[3] > 0:
                g6 = {"label": "G6 refind（桩：py 被拒）",
                      "center": [rr[0] + rr[2] // 2, rr[1] + rr[3] // 2],
                      "entry": {"name": w["title"], "cls": nn.get("c"), "type": nn.get("t"),
                                "rect": list(rr), "pid": int(w.get("pid") or 0),
                                "hwnd": int(w["hwnd"])},
                      "note": {"find 命中": len(nodes), "name": w["title"]}}
                break
    groups["G6"] = g6 or {"label": "G6 refind（桩：py 被拒）", "center": None, "entry": None}

    fx = {"at": time.strftime("%F %T"), "env": env, "groups": groups}
    fx["env"]["g1_node"] = brief_node(n1)
    return fx


def run_three(m, fx):
    rows = []
    for key in ("G1", "G2", "G3", "G4", "G5", "G6"):
        g = fx["groups"].get(key) or {}
        row = {"key": key, "group": g.get("label"), "center": g.get("center"),
               "entry": g.get("entry"), "note": g.get("note")}
        if not g.get("center") or not g.get("entry"):
            row["skip"] = "夹具里这一组为空"
            rows.append(row)
            continue
        x, y = int(g["center"][0]), int(g["center"][1])
        entry = g["entry"]
        t = time.perf_counter()
        ident = m.point_identity(x, y)
        row["point_identity"] = {"ms": round((time.perf_counter() - t) * 1000, 1),
                                 "ret": brief_node(ident)}
        t = time.perf_counter()
        n, e = m._py_point(x, y)
        row["_py_point"] = {"ms": round((time.perf_counter() - t) * 1000, 1),
                            "ret": brief_node(n), "err": None if n else e}
        t = time.perf_counter()
        if key == "G6":
            # 只让 py 这一层失败，net 本机本来就拒——逼出 refind
            if hasattr(m, "_point_py_raw"):
                orig, m._point_py_raw = m._point_py_raw, (lambda _x, _y: (None, "桩：py 被拒"))
            else:
                orig, m._py_point = m._py_point, (lambda _x, _y: (None, "桩：py 被拒"))
            try:
                rcv = {}
                ok, why, val = m._l0_validate(entry, g["center"], receipt=rcv) if _takes_receipt(m) \
                    else m._l0_validate(entry, g["center"])
            finally:
                if hasattr(m, "_point_py_raw"):
                    m._point_py_raw = orig
                else:
                    m._py_point = orig
        else:
            rcv = {}
            ok, why, val = m._l0_validate(entry, g["center"], receipt=rcv) if _takes_receipt(m) \
                else m._l0_validate(entry, g["center"])
        row["_l0_validate"] = {"ms": round((time.perf_counter() - t) * 1000, 1),
                               "ok": ok, "why": why, "validator": val,
                               "via": rcv.get("via"), "relax": rcv.get("relax")}
        if hasattr(m, "validate_point"):
            vp = {}
            for lvl in ("strict", "loose"):
                rc = {}
                ok2, why2, val2 = m.validate_point(x, y, entry, lvl, receipt=rc)
                vp[lvl] = {"ok": ok2, "validator": val2, "via": rc.get("via"),
                           "relax": rc.get("relax"), "why": why2}
            row["validate_point"] = vp
        rows.append(row)
    return rows


_RECEIPT = {}


def _takes_receipt(m):
    if "v" not in _RECEIPT:
        import inspect
        try:
            _RECEIPT["v"] = "receipt" in inspect.signature(m._l0_validate).parameters
        except Exception:
            _RECEIPT["v"] = False
    return _RECEIPT["v"]


def main(argv):
    args = [a for a in argv[1:]]
    path, mode, fxpath = None, None, None
    i = 0
    while i < len(args):
        if args[i] in ("--dump", "--use"):
            mode, fxpath = args[i], args[i + 1]
            i += 2
        else:
            path = args[i]
            i += 1
    path = os.path.abspath(path) if path else os.path.join(HERE, "目标.py")
    m = load(path)
    print("== 模块 ==", path)
    print("== validate_point:", hasattr(m, "validate_point"), "| 时间:", time.strftime("%F %T"))
    if mode == "--dump":
        fx = dump_fixture(m)
        with open(fxpath, "w", encoding="utf-8") as f:
            json.dump(fx, f, ensure_ascii=False, indent=1)
        print("== 夹具已写 ==", fxpath, "| 抓于", fx["at"])
        print("== 环境 ==", jd({k: fx["env"][k] for k in ("screen", "screen_h", "target", "target_pid")}))
        print("== 窗口 ==", jd(fx["env"]["windows"]))
        for k in ("G1", "G2", "G3", "G4", "G5", "G6"):
            g = fx["groups"][k]
            print("  ", k, "center=", g.get("center"), "entry=", jd(g.get("entry")), "note=", jd(g.get("note")))
        return 0
    if mode == "--use":
        with open(fxpath, encoding="utf-8") as f:
            fx = json.load(f)
        print("== 夹具 ==", fxpath, "| 抓于", fx["at"])
    else:
        fx = dump_fixture(m)
        print("== 现场夹具（未落盘）==", fx["at"])
        print("== 环境 ==", jd({k: fx["env"][k] for k in ("screen", "screen_h", "target", "target_pid")}))
    rows = run_three(m, fx)
    for r in rows:
        print()
        print("----", r["group"], "center=", r["center"])
        print("     entry=", jd(r.get("entry")))
        if "skip" in r:
            print("  !!", r["skip"], "|", jd(r.get("note")))
            continue
        if r.get("note"):
            print("     note =", jd(r["note"]))
        print("  point_identity:", jd(r["point_identity"]))
        print("  _py_point     :", jd(r["_py_point"]))
        print("  _l0_validate  :", jd(r["_l0_validate"]))
        if "validate_point" in r:
            print("  validate_point:", jd(r["validate_point"]))
    print()
    print("== JSON ==")
    print(json.dumps({"at": fx["at"], "rows": rows}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
