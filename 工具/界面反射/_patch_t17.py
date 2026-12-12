# -*- coding: utf-8 -*-
"""t17 补丁：子窗浮层漏判（真漏）+ --cap/--thr + 三状态说法各归各位。

改前回执错在哪：
  t16 把 90x60 洋红窗 SetParent 到靶窗、压在变化区上，_z_windows 只列顶层窗，
  于是那一点「最顶层」还是靶窗 → trusted:true / foreign_pts:0 / hit_rate:1，
  但肉眼看得到浮层盖着像素。

改法：
  ① 每个采样点先按 Z 序找顶层窗，再沿子窗链（GW_CHILD → GW_HWNDNEXT）往下走到最深可见窗；
     归属判据三条：hwnd==目标 → target；根窗==目标且同 pid → target_child（目标自己的控件）；
     其余 → foreign（被 SetParent 进来的外部窗口正是这一种，回执里写 hwnd）。
  ② --cap / --thr 从命令行读，值写进回执 knobs，谁都能复核「他拿多少点下的结论」。
  ③ 三种状态的 note 各说各的，不许让「没查」冒充「查过且干净」。
"""
import io, re, sys, os

P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "脊髓统.py")
src = io.open(P, encoding="utf-8").read()
orig = src

NEW_HELPERS = r'''def _pix_knobs():
    """采样旋钮：--cap 采样点上限、--thr 像素差阈值。CLI 可改，回执里写出来供复核。"""
    def _gi(name, dflt):
        try:
            for i, a in enumerate(sys.argv):
                if a == name and i + 1 < len(sys.argv):
                    return float(sys.argv[i + 1])
                if a.startswith(name + "="):
                    return float(a.split("=", 1)[1])
        except Exception:
            pass
        return dflt
    try:
        _c = int(_gi("--cap", 64))
        _t = int(_gi("--thr", 18))
    except Exception:
        _c, _t = 64, 18
    return max(8, min(2048, _c)), max(1, min(120, _t))


def _win_root(hwnd):
    import ctypes
    try:
        return int(ctypes.windll.user32.GetAncestor(ctypes.c_void_p(int(hwnd)), 2) or 0)
    except Exception:
        return 0


def _win_probe(hwnd):
    """一个窗口的可判属性，子窗也用同一套（可见/矩形/类名/pid/层级位/父窗/根窗）。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    h = int(hwnd)
    if not h:
        return None
    try:
        if not u.IsWindowVisible(ctypes.c_void_p(h)):
            return None
        r = wintypes.RECT()
        if not u.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)):
            return None
        if r.right - r.left < 1 or r.bottom - r.top < 1:
            return None
        cb = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(ctypes.c_void_p(h), cb, 128)
        tb = ctypes.create_unicode_buffer(120)
        u.GetWindowTextW(ctypes.c_void_p(h), tb, 120)
        _pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(_pid))
        ex = int(u.GetWindowLongW(ctypes.c_void_p(h), -20)) & 0xFFFFFFFF
        par = int(u.GetAncestor(ctypes.c_void_p(h), 1) or 0)      # GA_PARENT
        return {"hwnd": h, "cls": cb.value, "title": tb.value[:60], "pid": int(_pid.value),
                "l": r.left, "t": r.top, "r": r.right, "b": r.bottom,
                "layered": bool(ex & 0x00080000), "transparent": bool(ex & 0x00000020),
                "parent": par, "root": _win_root(h)}
    except Exception:
        return None


def _deepest_at(top, px, py, cache, depth=0):
    """从 top 起沿子窗链往下，返回「这一点上最深的那个可见窗口」。

    子窗 Z 序：GetWindow(GW_CHILD=5) 给最上面的子窗，GW_HWNDNEXT=2 依次往下。
    走不动（没有子窗 / 子窗都不盖这一点）就返回 None，由调用方用上层窗。
    """
    import ctypes
    u = ctypes.windll.user32
    if depth > 6:
        return None
    h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
    n = 0
    while h and n < 400:
        n += 1
        info = cache.get(h, -1)
        if info == -1:
            info = _win_probe(h)
            cache[h] = info
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep = _deepest_at(h, px, py, cache, depth + 1)
            return deep or info
        h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
    return None


'''

i0 = src.index("def _pixel_area_verdict(")
i1 = src.index("def _screen_rect_uncovered(")
OLD_FN = src[i0:i1]

NEW_FN = r'''def _pixel_area_verdict(im0, im1, rect, hwnd, cap=None, thr=None):
    """变化的这些像素，最顶层分别是谁？→ {trusted, points, hit_rate, owners, knobs, ...}

    rect=(x1,y1,x2,y2) 屏幕坐标；im 是这块屏幕的抓图（缩略图也行，按比例映射）。
    trusted: True=所有采样点最顶层都属目标；False=有别人的窗口压着；None=无从判断。

    归属三层（t17）：
      · hwnd == 目标                     → target（目标窗口自己的像素）
      · 根窗 == 目标 且 pid == 目标 pid  → target_child（目标自己的按钮/编辑框等控件）
      · 其余                             → foreign（别的进程的窗；被 SetParent 进来的外部窗也在这里，
                                                   回执 foreign_sample 里带 hwnd，能直接说出来是谁）
    注意：这是**采样推断**，不是像素归属证明。采样密度写在 sampling/knobs 里，可复核。
    """
    if cap is None or thr is None:
        _c0, _t0 = _pix_knobs()
        cap = _c0 if cap is None else cap
        thr = _t0 if thr is None else thr
    out = {"verdict": "unknown", "trusted": None, "points": 0, "foreign_pts": 0,
           "hit_rate": None, "owners": [], "foreign_sample": [],
           "knobs": {"cap": int(cap), "thr": int(thr)},
           "note": "这是采样推断，不是像素归属证明"}
    if not rect:
        out["verdict"] = "no_rect"
        out["note"] = "没有给矩形，归属无从问起"
        return out
    try:
        x1, y1, x2, y2 = [int(v) for v in rect]
    except Exception:
        out["verdict"] = "bad_rect"
        out["note"] = "矩形不合法，归属无从问起"
        return out
    pts, samp = _changed_points(im0, im1, cap=cap, thr=thr)
    out["sampling"] = samp
    if not pts:
        _mode = samp.get("mode")
        out["verdict"] = _mode if _mode in ("no_change", "no_image", "size_mismatch") else "no_changed_pixels"
        if _mode == "no_image":
            out["note"] = "没取到图，没测"
        elif _mode == "size_mismatch":
            out["note"] = "两帧尺寸不一致，没比"
        else:
            out["note"] = "没有找到变化的像素，归属无从问起（不是「干净」，是「没东西可查」）"
        return out
    im_w = im0.size[0] if im0 is not None else 0
    sx = float(x2 - x1) / float(im_w) if im_w else 1.0
    zs = _z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(sx, 2)
    import ctypes
    from ctypes import wintypes
    _u = ctypes.windll.user32
    _tgt = int(hwnd or 0)
    _tgt_pid = 0
    if _tgt:
        _p = wintypes.DWORD()
        try:
            _u.GetWindowThreadProcessId(ctypes.c_void_p(_tgt), ctypes.byref(_p))
            _tgt_pid = int(_p.value)
        except Exception:
            _tgt_pid = 0
    _cache = {}
    mine = 0
    foreign = 0
    none_pt = 0
    child_pts = 0
    owners = {}
    fsample = []

    def _key(kind, hit):
        return (kind, (hit or {}).get("cls", ""), (hit or {}).get("pid", 0),
                (hit or {}).get("hwnd", 0) if kind != "target" else 0)

    for (ix, iy) in pts:
        px = int(x1 + ix * sx)
        py = int(y1 + iy * sx)
        top = None
        for w in zs:
            if w["l"] <= px < w["r"] and w["t"] <= py < w["b"]:
                top = w
                break
        if top is None:
            none_pt += 1
            owners[("none", "", 0, 0)] = owners.get(("none", "", 0, 0), 0) + 1
            if len(fsample) < 4:
                fsample.append({"p": [px, py], "on": None,
                                "note": "这一点上没有可见窗口"})
            continue
        hit = _deepest_at(top["hwnd"], px, py, _cache) or top
        hit_h = int(hit["hwnd"])
        if _tgt and hit_h == _tgt:
            mine += 1
            owners[_key("target", hit)] = owners.get(_key("target", hit), 0) + 1
            continue
        if _tgt and int(hit.get("root") or 0) == _tgt and int(hit.get("pid") or 0) == _tgt_pid:
            mine += 1
            child_pts += 1
            owners[_key("target_child", hit)] = owners.get(_key("target_child", hit), 0) + 1
            continue
        foreign += 1
        _reparented = bool(_tgt and int(hit.get("root") or 0) == _tgt)
        owners[_key("foreign", hit)] = owners.get(_key("foreign", hit), 0) + 1
        if len(fsample) < 4:
            fsample.append({"p": [px, py], "on": hit.get("cls"), "title": hit.get("title"),
                            "hwnd": hit_h, "pid": hit.get("pid"),
                            "layered": hit.get("layered"), "transparent": hit.get("transparent"),
                            "parent": hit.get("parent"), "root": hit.get("root"),
                            "reparented_child": _reparented})
    out["points"] = len(pts)
    out["foreign_pts"] = foreign + none_pt
    out["target_child_pts"] = child_pts
    out["hit_rate"] = round(mine / float(len(pts)), 3)
    out["owners"] = [{"on": k[0], "cls": k[1], "pid": k[2], "hwnd": k[3], "count": v}
                     for k, v in sorted(owners.items(), key=lambda kv: -kv[1])]
    out["foreign_sample"] = fsample
    if foreign or none_pt:
        out["verdict"] = "foreign"
        out["trusted"] = False
        _bits = []
        for k, v in sorted(owners.items(), key=lambda kv: -kv[1]):
            if k[0] in ("target", "target_child"):
                continue
            if k[0] == "none":
                _bits.append("没有可见窗口×%d" % v)
                continue
            _came = "，被 SetParent 进来的子窗" if any(
                s.get("reparented_child") and s.get("hwnd") == k[3] for s in fsample) else ""
            _bits.append("%s hwnd=%s(pid %s%s)×%d" % (k[1] or "?", k[3] or "?", k[2], _came, v))
        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s（采样推断，不是像素归属证明）"
                      % (len(pts), foreign + none_pt, "；".join(_bits)[:220]))
        out["note"] = "这是采样推断，不是像素归属证明"
    else:
        out["verdict"] = "trusted"
        out["trusted"] = True
        _ch = "，其中 %d 个落在目标自己的子控件上" % child_pts if child_pts else ""
        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口%s（采样推断，不是像素归属证明）"
                      % (len(pts), _ch))
        out["note"] = "这是采样推断，不是像素归属证明"
    return out




'''

assert "def _z_windows():" in src
src = src.replace("def _changed_points(im0, im1, cap=64, thr=18):", NEW_HELPERS + "def _changed_points(im0, im1, cap=64, thr=18):", 1)
src = src.replace(OLD_FN, NEW_FN, 1)

# 回执里写明当前旋钮
a = '            d6["pixel_owners"] = _box_own\n'
assert src.count(a) == 1
src = src.replace(a, a + '            d6["pixel_knobs"] = _box_own.get("knobs")\n', 1)
b = '                    _d3["spot_owners"] = _spot_own3\n'
assert src.count(b) == 1
src = src.replace(b, b + '                    _d3["pixel_knobs"] = (_spot_own3 or {}).get("knobs")\n', 1)
c = '                 "pixel_owners", "window_screen_owners", "spot_owners", "pixel_area_trusted",\n'
assert src.count(c) == 1, src.count(c)
src = src.replace(c, '                 "pixel_owners", "window_screen_owners", "spot_owners", "pixel_area_trusted",\n                 "pixel_knobs",\n', 1)

assert src != orig
io.open(P, "w", encoding="utf-8", newline="").write(src)
print("PATCHED", len(orig), "->", len(src))
