# -*- coding: utf-8 -*-
"""t19 补丁：撞上限退成 unknown + 穿透窗说出口 + sample_total + no_target/no_image 的 CLI 口。

用法：python -X utf8 _patch_t19.py [--dry]
"""
import io
import sys

SP = r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py"

OLD_DEEP = '''def _deepest_at(top, px, py, cache, depth=0):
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
    return None'''

NEW_DEEP = '''def _deepest_at(top, px, py, cache, depth=0, max_depth=6, max_siblings=400):
    """从 top 起沿子窗链往下，返回 (这一点上最深的可见窗口, 截断说明)。

    子窗 Z 序：GetWindow(GW_CHILD=5) 给最上面的子窗，GW_HWNDNEXT=2 依次往下。

    2026-12-02（t19 / t18 假阴性）：原来撞上限时**静默 return None**，调用方拿上层窗顶替，
    于是「深不下去」被报成了「走到底了、全是目标的」。现在把截断往上抛：
    只要这一层下面还有盖住该点的子窗、而我已经不能再下（层数/兄弟数到顶），
    就返回 truncated 说明——调用方据此把结论降成 unknown，而不是拿上一个好消息冒充。
    """
    import ctypes
    u = ctypes.windll.user32
    if depth >= max_depth:
        _has = False
        _n = 0
        h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
        while h and _n < max_siblings:
            _n += 1
            info = cache.get(h, -1)
            if info == -1:
                info = _win_probe(h)
                cache[h] = info
            if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
                _has = True
                break
            h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
        if _has:
            return None, {"truncated": True, "max_depth": int(max_depth),
                          "hit_depth": int(depth), "at_hwnd": int(top),
                          "siblings": int(_n), "reason": "depth_cap"}
        return None, None
    h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
    n = 0
    while h:
        n += 1
        if n > max_siblings:
            return None, {"truncated": True, "max_depth": int(max_depth),
                          "hit_depth": int(depth), "at_hwnd": int(top),
                          "siblings": int(n), "reason": "sibling_cap"}
        info = cache.get(h, -1)
        if info == -1:
            info = _win_probe(h)
            cache[h] = info
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep, trunc = _deepest_at(h, px, py, cache, depth + 1, max_depth, max_siblings)
            if trunc:
                return None, trunc
            return (deep or info), None
        h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
    return None, None'''

OLD_INIT = '''    _cache = {}
    mine = 0
    foreign = 0
    none_pt = 0
    child_pts = 0'''
NEW_INIT = '''    _cache = {}
    mine = 0
    foreign = 0
    none_pt = 0
    child_pts = 0
    trunc_pts = 0
    trunc_info = None
    transp = 0'''

OLD_HIT = '''        hit = _deepest_at(top["hwnd"], px, py, _cache) or top
        hit_h = int(hit["hwnd"])'''
NEW_HIT = '''        hit, _tr = _deepest_at(top["hwnd"], px, py, _cache)
        if _tr:
            # 撞上限：这一点的归属**没查到底**，不许算成任何一类的证据
            trunc_pts += 1
            if trunc_info is None:
                trunc_info = _tr
            if len(fsample) < 4:
                _sp = dict(_tr)
                _sp.update({"p": [px, py], "on": None, "sample_total": len(pts),
                            "note": "这一点下面还有子窗，我没能看下去"})
                fsample.append(_sp)
            continue
        hit = hit or top
        hit_h = int(hit["hwnd"])'''

OLD_FS = '''        foreign += 1
        _reparented = bool(_tgt and int(hit.get("root") or 0) == _tgt)'''
NEW_FS = '''        foreign += 1
        _transp_here = bool(hit.get("transparent"))
        if _transp_here:
            transp += 1
        _reparented = bool(_tgt and int(hit.get("root") or 0) == _tgt)'''

OLD_FS2 = '''                            "parent": hit.get("parent"), "root": hit.get("root"),
                            "reparented_child": _reparented})'''
NEW_FS2 = '''                            "parent": hit.get("parent"), "root": hit.get("root"),
                            "transparent": bool(hit.get("transparent")),
                            "reparented_child": _reparented,
                            "sample_total": len(pts)})'''

OLD_VERDICT = '''    out["foreign_sample"] = fsample
    if foreign or none_pt:'''
NEW_VERDICT = '''    out["foreign_sample"] = fsample
    out["truncated"] = bool(trunc_pts)
    out["trunc_pts"] = int(trunc_pts)
    out["foreign_transparent_pts"] = int(transp)
    if trunc_info:
        out["trunc"] = trunc_info
    if trunc_pts and not (foreign or none_pt):
        # 2026-12-02（t19 ①）：没查到底 = unknown。既不是 trusted，也不是 foreign。
        _ti = trunc_info or {}
        out["verdict"] = "unknown"
        out["trusted"] = None
        out["why"] = ("有 %d 个采样点只走到第 %s 层就到上限了（%s），这块下面还有东西我没看——"
                      "所以答案是「不知道」，不是「干净」（采样推断，不是像素归属证明）"
                      % (trunc_pts, _ti.get("hit_depth"), _ti.get("reason")))
        out["note"] = "这是采样推断，不是像素归属证明"
        return out
    if foreign or none_pt:'''

OLD_FOREIGN_WHY = '''        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s（采样推断，不是像素归属证明）"
                      % (len(pts), foreign + none_pt, "；".join(_bits)[:220]))'''
NEW_FOREIGN_WHY = '''        _tp = ""
        if transp:
            _tp = "；其中 %d 个是穿透窗（WS_EX_TRANSPARENT）：像素属于它、点击能穿过" % transp
        _tq = ""
        if trunc_pts:
            _tq = "；另有 %d 个点只走到第 %s 层就到上限了，下面没看" % (
                trunc_pts, (trunc_info or {}).get("hit_depth"))
        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s%s%s（采样推断，不是像素归属证明）"
                      % (len(pts), foreign + none_pt, "；".join(_bits)[:200], _tp, _tq))'''

# ---- 调用方：click ----
OLD_CLICK = '''            pixel_changed = bool(pixel_changed_raw and _box_trust is True)
            d6["pixel_changed_source"] = "screen" if _box_trust is True else "screen_untrusted"
            d6["pixel_area_trusted"] = (_box_trust is True)
            d6["pixel_owners"] = _box_own
            d6["pixel_knobs"] = _box_own.get("knobs")
            if pixel_changed_raw and _box_trust is not True:
                d6["pixel_changed_note"] = ("落点这块像素变了，但变化的采样点最顶层不全属目标窗口"
                                            "（%s）——这次屏幕像素不当目标的证据"
                                            % str(_box_own.get("why") or _box_own.get("verdict"))[:160])'''
NEW_CLICK = '''            pixel_changed = bool(pixel_changed_raw and _box_trust is True)
            _box_trunc = bool(_box_own.get("truncated"))
            d6["pixel_changed_source"] = ("screen" if _box_trust is True
                                          else ("screen_unknown" if _box_trunc else "screen_untrusted"))
            # 2026-12-02（t19 ①）：没查到底就写 null，不写 False——False 会被读成「查过、不是目标」
            d6["pixel_area_trusted"] = None if _box_trunc else (_box_trust is True)
            d6["pixel_owners"] = _box_own
            d6["pixel_knobs"] = _box_own.get("knobs")
            if _box_trunc:
                d6["pixel_truncated"] = True
                d6["pixel_changed_note"] = ("落点这块像素变了，但归属没查到底"
                                            "（%s）——这一枪的屏幕像素既不当证据、也不当反证"
                                            % str(_box_own.get("why") or "")[:200])
            elif pixel_changed_raw and _box_trust is not True:
                d6["pixel_changed_note"] = ("落点这块像素变了，但变化的采样点最顶层不全属目标窗口"
                                            "（%s）——这次屏幕像素不当目标的证据"
                                            % str(_box_own.get("why") or _box_own.get("verdict"))[:160])'''

# ---- 调用方：CDP spot ----
OLD_SPOT = '''                    _d3["spot_area_trusted"] = (_spot_own3.get("trusted") is True)'''
NEW_SPOT = '''                    _spot_trunc3 = bool(_spot_own3.get("truncated"))
                    _d3["spot_area_trusted"] = (None if _spot_trunc3
                                                else (_spot_own3.get("trusted") is True))'''
OLD_SPOT_HINT = '''                    if _spot_raw3 and _spot_own3.get("trusted") is not True:
                        _d3["effect_raw"] = "screen_untrusted"'''
NEW_SPOT_HINT = '''                    if _spot_raw3 and _spot_trunc3:
                        _d3["effect_raw"] = "screen_unknown"
                        _d3["effect_hint"] = ("落点这块屏幕像素变了，但归属没查到底（%s）——"
                                              "不当目标的变化，也不当没变"
                                              % str(_spot_own3.get("why") or "")[:140])
                    elif _spot_raw3 and _spot_own3.get("trusted") is not True:
                        _d3["effect_raw"] = "screen_untrusted"'''

OLD_WINTRUST = '''                    _d3["window_screen_trusted"] = bool(_tr3)'''
NEW_WINTRUST = '''                    _d3["window_screen_trusted"] = (None if _win_own3.get("truncated")
                                                    else bool(_tr3))'''

# ---- CLI 口 ----
OLD_DISPATCH = '''    if cmd in ("menu", "menupath"):'''
NEW_DISPATCH = '''    if cmd in ("pixeldiff", "pixel"):
        # 2026-12-02（t19 ④）：no_target / no_image 原来只能 import 直接调，命令行验不了。
        return cmd_pixeldiff()
    if cmd in ("menu", "menupath"):'''

PIXELDIFF_FN = '''

def _load_img(p):
    """读一张图；路径空/不存在/打不开都返回 None（→ _pixel_area_verdict 会报 no_image）。"""
    p = str(p or "").strip()
    if not p:
        return None
    try:
        if not os.path.exists(p):
            return None
        from PIL import Image
        im = Image.open(p)
        im.load()
        return im.convert("RGB")
    except Exception:
        return None


def cmd_pixeldiff():
    """只跑「变化的像素归谁」这一件事，命令行可复现。

    2026-12-02（t19 ④）：
      · no_image  ：--image-a/--image-b 指向不存在或打不开的文件
      · no_target ：图正常但**不给** --hwnd
      · trusted / foreign / unknown / no_change：给齐图和 --rect --hwnd
    """
    _a = str(arg("--image-a", "") or "").strip()
    _b = str(arg("--image-b", "") or "").strip()
    _rect = str(arg("--rect", "") or "").strip()
    if not _rect:
        return 2, json.dumps({"ok": False, "why": "缺 --rect x1,y1,x2,y2"}, ensure_ascii=False)
    try:
        _r = [int(v) for v in _rect.replace("，", ",").replace(";", ",").split(",")[:4]]
        if len(_r) != 4:
            raise ValueError("need 4")
    except Exception:
        return 2, json.dumps({"ok": False, "why": "rect 不合法", "got": _rect}, ensure_ascii=False)
    try:
        _h = int(str(arg("--hwnd", "") or "").strip() or 0)
    except Exception:
        _h = 0
    _c, _t = _pix_knobs()
    _v = _pixel_area_verdict(_load_img(_a), _load_img(_b), _r, _h, cap=_c, thr=_t)
    _v["inputs"] = {"image_a": _a or None, "image_b": _b or None,
                    "rect": _r, "hwnd": _h}
    return 0, json.dumps(_v, ensure_ascii=False, default=str)

'''

PAIRS = [("_deepest_at", OLD_DEEP, NEW_DEEP),
         ("init", OLD_INIT, NEW_INIT),
         ("hit", OLD_HIT, NEW_HIT),
         ("foreign", OLD_FS, NEW_FS),
         ("fsample", OLD_FS2, NEW_FS2),
         ("verdict", OLD_VERDICT, NEW_VERDICT),
         ("foreign_why", OLD_FOREIGN_WHY, NEW_FOREIGN_WHY),
         ("click", OLD_CLICK, NEW_CLICK),
         ("spot", OLD_SPOT, NEW_SPOT),
         ("spot_hint", OLD_SPOT_HINT, NEW_SPOT_HINT),
         ("wintrust", OLD_WINTRUST, NEW_WINTRUST),
         ("dispatch", OLD_DISPATCH, NEW_DISPATCH)]


def main():
    dry = "--dry" in sys.argv
    with io.open(SP, "r", encoding="utf-8") as f:
        src = f.read()
    n = 0
    for name, old, new in PAIRS:
        c = src.count(old)
        print("%-12s %d" % (name, c))
        if c != 1:
            print("!! %s 期望 1 处，实际 %d 处，停" % (name, c))
            return 2
        src = src.replace(old, new, 1)
        n += 1
    # 新函数插在 def cmd_menu 之前
    _anchor = 'def cmd_menu(want_win="", path="", dry=False, gap_ms=260, accel="", verify=True):'
    if src.count(_anchor) != 1:
        print("!! cmd_menu 锚点不唯一")
        return 2
    src = src.replace(_anchor, PIXELDIFF_FN.strip("\n") + "\n\n\n" + _anchor, 1)
    n += 1
    if dry:
        print("dry：%d 处全部命中，未写盘" % n)
        return 0
    with io.open(SP, "w", encoding="utf-8", newline="\n") as f:
        f.write(src)
    print("写入完成：%d 处" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
