# -*- coding: utf-8 -*-
"""t15 补丁：H-2（用变化像素问归属）+ H-1（act/CDP 路同一套标准）。"""
import io, re, sys, shutil, time

P = r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py"
BAK = P + ".bak-t15-" + time.strftime("%Y%m%d-%H%M%S")

NEW_FUNCS = r'''
# ---------------------------------------------------------------------------
# 2026-12-02（t15 / t9 审 H-2）：像素归属
#
# 旧问法：「这块矩形有没有被别的窗口压住」（20 点网格 + WindowFromPoint）。
# 两个漏：
#   ① 网格间距 ~40×38px，24×24 的小浮层能整块躲进格点之间（实测能在格点上全落空）；
#   ② WindowFromPoint 跳过 WS_EX_TRANSPARENT 的分层窗——本机 HUD 正是这类，
#      它明明压在上面，WindowFromPoint 却把下面的窗口报上来。
# 新问法：**先看哪几个像素真的变了，再逐点问「这一点最顶层是谁」**。
# 顶层怎么判：EnumWindows 的顺序就是 Z 序（从顶到底），第一个「可见 + 覆盖该点」的
# 窗口就是这一点的最顶层——分层窗、透明窗一个不漏。
# 措辞纪律：全部采样点都属目标，只能说「采样推断这是目标的像素」，
# 不许说成「这块像素一定是自己的」——采样不是证明。
# ---------------------------------------------------------------------------
_Z_PROC = None


def _z_windows():
    """顶层窗口按 Z 序（从顶到底），只留「看得见」的：可见、非最小化、非 DWM 隐藏、面积>0。"""
    import ctypes
    from ctypes import wintypes
    global _Z_PROC
    u = ctypes.windll.user32
    try:
        dw = ctypes.windll.dwmapi
    except Exception:
        dw = None
    out = []
    if _Z_PROC is None:
        _Z_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def _cb(h, _l):
        hh = int(h or 0)
        try:
            if not hh or not u.IsWindowVisible(ctypes.c_void_p(hh)):
                return True
            if u.IsIconic(ctypes.c_void_p(hh)):
                return True
            r = wintypes.RECT()
            if not u.GetWindowRect(ctypes.c_void_p(hh), ctypes.byref(r)):
                return True
            if r.right - r.left < 2 or r.bottom - r.top < 2:
                return True
            if dw is not None:
                _ck = ctypes.c_int(0)
                try:
                    if dw.DwmGetWindowAttribute(ctypes.c_void_p(hh), 14,
                                                ctypes.byref(_ck), 4) == 0 and _ck.value:
                        return True      # cloaked（别的虚拟桌面/暂时隐藏）不算看得见
                except Exception:
                    pass
            cb = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(ctypes.c_void_p(hh), cb, 128)
            tb = ctypes.create_unicode_buffer(160)
            u.GetWindowTextW(ctypes.c_void_p(hh), tb, 160)
            _pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(ctypes.c_void_p(hh), ctypes.byref(_pid))
            ex = int(u.GetWindowLongW(ctypes.c_void_p(hh), -20)) & 0xFFFFFFFF
            out.append({"hwnd": hh, "cls": cb.value, "title": tb.value[:60],
                        "pid": int(_pid.value),
                        "l": r.left, "t": r.top, "r": r.right, "b": r.bottom,
                        "layered": bool(ex & 0x00080000),
                        "transparent": bool(ex & 0x00000020)})
        except Exception:
            pass
        return True

    try:
        u.EnumWindows(_Z_PROC(_cb), 0)
    except Exception:
        return []
    return out


def _changed_points(im0, im1, cap=64, thr=18):
    """两帧里**真正变了**的像素坐标（图内坐标）+ 采样说明。"""
    if im0 is None or im1 is None:
        return [], {"mode": "no_image", "total": 0}
    try:
        from PIL import ImageChops
        a = im0.convert("RGB")
        b = im1.convert("RGB")
        if a.size != b.size:
            return [], {"mode": "size_mismatch", "total": 0}
        g = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > thr else 0)
        bb = g.getbbox()
        if not bb:
            return [], {"mode": "no_change", "total": 0}
        sub = g.crop(bb)
        w, h = sub.size
        buf = sub.tobytes()
        idx = [i for i, v in enumerate(buf) if v]
        total = len(idx)
        pts = [(bb[0] + (i % w), bb[1] + (i // w)) for i in idx]
        if total <= cap:
            return pts, {"mode": "all_changed_pixels", "total": total, "bbox": list(bb)}
        stride = total / float(cap)
        picked = [pts[int(i * stride)] for i in range(cap)]
        # 除了等距抽点，再在变化包围盒里铺一层格子兜住「抽点刚好错过小浮层」
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        step = max(2, int((bw * bh / float(cap)) ** 0.5))
        grid = [(x, y) for y in range(bb[1], bb[3], step) for x in range(bb[0], bb[2], step)][:cap]
        seen = []
        for p in picked + grid:
            if p not in seen:
                seen.append(p)
        return seen, {"mode": "strided+grid", "total": total, "bbox": list(bb),
                      "stride": round(stride, 2), "grid_step": step, "picked": len(seen)}
    except Exception as _e:
        return [], {"mode": "error: %s" % str(_e)[:60], "total": 0}


def _pixel_area_verdict(im0, im1, rect, hwnd, cap=64, thr=18):
    """变化的这些像素，最顶层分别是谁？→ {trusted, points, hit_rate, owners, ...}

    rect=(x1,y1,x2,y2) 屏幕坐标；im 是这块屏幕的抓图（缩略图也行，按比例映射）。
    trusted: True=所有采样点最顶层都属目标；False=有别人的窗口压着；None=无从判断。
    """
    out = {"verdict": "unknown", "trusted": None, "points": 0, "foreign_pts": 0,
           "hit_rate": None, "owners": [], "foreign_sample": [],
           "note": "这是采样推断，不是像素归属证明"}
    if not rect:
        out["verdict"] = "no_rect"
        return out
    try:
        x1, y1, x2, y2 = [int(v) for v in rect]
    except Exception:
        out["verdict"] = "bad_rect"
        return out
    pts, samp = _changed_points(im0, im1, cap=cap, thr=thr)
    out["sampling"] = samp
    if not pts:
        out["verdict"] = samp.get("mode") if samp.get("mode") in (
            "no_change", "no_image", "size_mismatch") else "no_changed_pixels"
        out["note"] = ("没有找到变化的像素，归属无从问起（不是「干净」，是「没东西可查」）"
                       if out["verdict"] != "no_image" else "没有抓图，归属无从问起")
        return out
    im_w = im0.size[0] if im0 is not None else 0
    sx = float(x2 - x1) / float(im_w) if im_w else 1.0
    zs = _z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(sx, 2)
    mine = 0
    foreign = 0
    none_pt = 0
    owners = {}
    fsample = []
    for (ix, iy) in pts:
        px = int(x1 + ix * sx)
        py = int(y1 + iy * sx)
        hit = None
        for w in zs:
            if w["l"] <= px < w["r"] and w["t"] <= py < w["b"]:
                hit = w
                break
        if hit is None:
            none_pt += 1
            key = ("none", "", 0)
            owners[key] = owners.get(key, 0) + 1
            if len(fsample) < 4:
                fsample.append({"p": [px, py], "on": None})
            continue
        is_target = bool(hwnd) and int(hit["hwnd"]) == int(hwnd)
        if is_target:
            mine += 1
            key = ("target", hit["cls"], hit["pid"])
        else:
            foreign += 1
            key = ("foreign", hit["cls"], hit["pid"])
            if len(fsample) < 4:
                fsample.append({"p": [px, py], "on": hit["cls"], "title": hit["title"],
                                "pid": hit["pid"],
                                "layered": hit["layered"], "transparent": hit["transparent"]})
        owners[key] = owners.get(key, 0) + 1
    out["points"] = len(pts)
    out["foreign_pts"] = foreign + none_pt
    out["hit_rate"] = round(mine / float(len(pts)), 3)
    out["owners"] = [{"on": k[0], "cls": k[1], "pid": k[2], "count": v}
                     for k, v in sorted(owners.items(), key=lambda kv: -kv[1])]
    out["foreign_sample"] = fsample
    if foreign or none_pt:
        out["verdict"] = "foreign"
        out["trusted"] = False
        _who = ", ".join("%s(pid %s)×%d" % (k[1] or "?", k[2], v)
                         for k, v in owners.items() if k[0] != "target")
        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s"
                      % (len(pts), foreign + none_pt, _who[:160]))
    else:
        out["verdict"] = "trusted"
        out["trusted"] = True
        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口（采样推断，不是像素归属证明）"
                      % len(pts))
    return out


'''

CLICK_BOX_OLD = """        _box_trust, _box_detail = _screen_rect_uncovered(_tgt_h, _box)
        _win_trust, _win_detail = _screen_rect_uncovered(_tgt_h, None)
"""
CLICK_BOX_NEW = """        # 2026-12-02（t15 / t9 审 H-2）：不再问「这块矩形有没有被压」，改问
        # 「变化的那几个像素最顶层是谁」。整窗那一路要等 _st1 出来才知道哪儿变了，见下面。
        _box_own = _pixel_area_verdict(_img0, _img1, _box, _tgt_h)
        _box_trust = _box_own.get("trusted")
        _box_detail = _box_own
        _win_trust, _win_detail = None, None
"""

CLICK_PX_OLD = """            pixel_changed = bool(pixel_changed_raw and _box_trust)
            d6["pixel_changed_source"] = "screen" if _box_trust else "screen_untrusted"
            d6["pixel_area_trusted"] = bool(_box_trust)
            if pixel_changed_raw and not _box_trust:
                d6["pixel_changed_note"] = ("落点区域被别的窗口压住了（%s），这次屏幕像素不算目标的证据"
                                            % str(_box_detail)[:120])
"""
CLICK_PX_NEW = """            pixel_changed = bool(pixel_changed_raw and _box_trust is True)
            d6["pixel_changed_source"] = "screen" if _box_trust is True else "screen_untrusted"
            d6["pixel_area_trusted"] = (_box_trust is True)
            d6["pixel_owners"] = _box_own
            if pixel_changed_raw and _box_trust is not True:
                d6["pixel_changed_note"] = ("落点这块像素变了，但变化的采样点最顶层不全属目标窗口"
                                            "（%s）——这次屏幕像素不当目标的证据"
                                            % str(_box_own.get("why") or _box_own.get("verdict"))[:160])
"""

WIN_INS_OLD = """        _wdiff_scr = _img_diff(_st0.get("scr_px"), _st1.get("scr_px"), near=_near_scr)
"""
WIN_INS_NEW = """        _wdiff_scr = _img_diff(_st0.get("scr_px"), _st1.get("scr_px"), near=_near_scr)
        # 2026-12-02（t15）：整窗屏幕路也换成「变化像素问归属」，跟落点那一路同一把尺。
        _win_own = _pixel_area_verdict(_st0.get("scr_px"), _st1.get("scr_px"),
                                       _win_rect(_hw_diff) if _hw_diff else None, _hw_diff)
        _win_trust = _win_own.get("trusted")
        _win_detail = _win_own
"""

WIN_TRUST_OLD = """        d6["window_screen_trusted"] = bool(_win_trust)
        d6["window_screen_detail"] = _win_detail if not _win_trust else None
        _wdiff_use = _wdiff if _wdiff.get("significant") else (
            _wdiff_scr if (_win_trust and _wdiff_scr.get("significant")) else _wdiff)
"""
WIN_TRUST_NEW = """        d6["window_screen_trusted"] = (_win_trust is True)
        d6["window_screen_detail"] = _win_detail if _win_trust is not True else None
        d6["window_screen_owners"] = _win_own
        _wdiff_use = _wdiff if _wdiff.get("significant") else (
            _wdiff_scr if (_win_trust is True and _wdiff_scr.get("significant")) else _wdiff)
"""

MERGE_OLD = """        if _win_trust:
            # 屏幕路报告只在「整窗没被压住」时并入；否则它指的是别人的窗口
"""
MERGE_NEW = """        if _win_trust is True:
            # 屏幕路报告只在「变化的像素都属目标」时并入；否则它指的是别人的窗口
"""

ACT_H0_OLD = """                _h30 = _hash_region(_bx3)[0] if _bx3 else None
"""
ACT_H0_NEW = """                _h30, _im30 = _hash_region(_bx3) if _bx3 else (None, None)
"""

ACT_H1_OLD = """                    _h31 = _hash_region(_bx3)[0]
                    _d3["hash_before"], _d3["hash_after"] = _h30, _h31
                    _d3["effect"] = "screen" if (_h31 and _h30 != _h31) else "none"
"""
ACT_H1_NEW = """                    _h31, _im31 = _hash_region(_bx3)
                    _d3["hash_before"], _d3["hash_after"] = _h30, _h31
                    # 2026-12-02（t15 / t9 审 H-1）：act/CDP 路原来直接拿未受信任的屏幕
                    # hash 定 effect，跟 click 路两套标准。现在屏幕像素必须过归属判定才
                    # 进 effect；没过就只进 *_raw 当参考。
                    _spot_own3 = _pixel_area_verdict(_im30, _im31, _bx3,
                                                     _hwx or _st0x.get("fg"))
                    _spot_raw3 = bool(_h31 and _h30 != _h31)
                    _d3["spot_changed_raw"] = _spot_raw3
                    _d3["spot_area_trusted"] = (_spot_own3.get("trusted") is True)
                    _d3["spot_owners"] = _spot_own3
                    _d3["effect"] = ("screen" if (_spot_raw3 and
                                                  _spot_own3.get("trusted") is True) else "none")
                    if _spot_raw3 and _spot_own3.get("trusted") is not True:
                        _d3["effect_raw"] = "screen_untrusted"
                        _d3["effect_hint"] = ("落点这块屏幕像素变了，但变化的采样点最顶层不全属"
                                              "目标窗口（%s）——不当目标的变化"
                                              % str(_spot_own3.get("why") or "")[:140])
"""

ACT_TRUST_OLD = """                    _tr3, _trd3 = _screen_rect_uncovered(_hwx or _fg_hwnd(), None)
"""
ACT_TRUST_NEW = """                    _win_own3 = _pixel_area_verdict(
                        _st0x.get("scr_px"), _st1x.get("scr_px"),
                        _win_rect(_hwx3) if _hwx3 else None, _hwx3)
                    _tr3, _trd3 = (_win_own3.get("trusted") is True), _win_own3
                    _d3["window_screen_owners"] = _win_own3
"""

KEEP_OLD = """                 "settle_confirmed", "settle_end_ms", "pixel_changed_source",
"""
KEEP_NEW = """                 "settle_confirmed", "settle_end_ms", "pixel_changed_source",
                 # 2026-12-02（t15）：像素归属的证据链（采样点数/每点归属/命中率）就是
                 # 「凭什么说这块像素是目标的」本身，折叠掉等于让人无法复核。
                 "pixel_owners", "window_screen_owners", "spot_owners",
                 "spot_changed_raw", "spot_area_trusted", "effect_raw",
"""

src = io.open(P, encoding="utf-8").read()
if "_pixel_area_verdict" in src:
    print("已打过 t15 补丁，退出"); sys.exit(0)
shutil.copy2(P, BAK)
print("backup", BAK)

n = 0
def rep(old, new, tag):
    global src, n
    if old not in src:
        print("MISS", tag); return
    src = src.replace(old, new, 1)
    n += 1
    print("ok", tag)

rep("def _screen_rect_uncovered(hwnd, rect=None):\n", NEW_FUNCS + "\ndef _screen_rect_uncovered(hwnd, rect=None):\n", "insert-funcs")
rep(CLICK_BOX_OLD, CLICK_BOX_NEW, "click-box")
rep(CLICK_PX_OLD, CLICK_PX_NEW, "click-pixel")
rep(WIN_INS_OLD, WIN_INS_NEW, "win-own")
rep(WIN_TRUST_OLD, WIN_TRUST_NEW, "win-trust")
rep(MERGE_OLD, MERGE_NEW, "merge-gate")
rep(ACT_H0_OLD, ACT_H0_NEW, "act-h30")
rep(ACT_H1_OLD, ACT_H1_NEW, "act-h31")
rep(ACT_TRUST_OLD, ACT_TRUST_NEW, "act-trust")
rep(KEEP_OLD, KEEP_NEW, "keep")

io.open(P, "w", encoding="utf-8", newline="").write(src)
print("wrote", P, len(src), "reps", n)
