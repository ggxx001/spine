# -*- coding: utf-8 -*-
"""t21 补丁：①图/rect 尺寸对不上先判 ②折叠保留结论字段、steps_omitted 只写非零 ③不可见父窗留痕

用法：python -X utf8 _patch_t21.py [--dry]
每条替换都断言命中次数；不命中就整份不落盘（先写 .new- 文件，全过了才替换）。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "脊髓统.py")
DRY = "--dry" in sys.argv

OLD_NEW = []


def rep(old, new, why):
    OLD_NEW.append((old, new, why))


# ---------------------------------------------------------------- ① 尺寸先判
rep(
    '''    if not hwnd:
        out["verdict"] = "no_target"
        out["note"] = "没给目标窗口，归属无从问起（不是「干净」）"
        return out
    pts, samp = _changed_points(im0, im1, cap=cap, thr=thr)''',
    '''    if not hwnd:
        out["verdict"] = "no_target"
        out["note"] = "没给目标窗口，归属无从问起（不是「干净」）"
        return out
    # 2026-12-02（t21 ①）：先判「图和 rect 是不是同一块地方」，再算归属。
    # 改前 sx = rect_w/im_w 无条件按比例压：喂整屏 2560×1440 的图 + 60 宽的 rect，
    # sx=0.0234，一百多个采样点全挤到左边缘，结论照样 trusted —— 坐标算错了还理直气壮判可信。
    # 现在：同尺寸（差≤1px）免缩放；图比 rect 小且横竖比例一致（差≤8%、放大≤8 倍）按缩略图映射
    # 并在回执写 scaled；其余一律 image_rect_mismatch、不算。
    _sz0 = tuple(im0.size) if (im0 is not None and hasattr(im0, "size")) else None
    _rw, _rh = int(x2 - x1), int(y2 - y1)
    _sc = {"sx": 1.0, "sy": 1.0, "kind": "same_size"}
    _size_note = ""
    if _sz0 and _rw > 0 and _rh > 0:
        _iw, _ih = int(_sz0[0]), int(_sz0[1])
        if abs(_iw - _rw) <= 1 and abs(_ih - _rh) <= 1:
            _size_note = "图 %d×%d、rect %d×%d（未缩放）" % (_iw, _ih, _rw, _rh)
        elif _iw <= _rw + 1 and _ih <= _rh + 1:
            _sx = float(_rw) / float(max(1, _iw))
            _sy = float(_rh) / float(max(1, _ih))
            _err = abs(_sx - _sy) / max(_sx, _sy, 1e-9)
            if _err > 0.08 or max(_sx, _sy) > 8.0:
                out["verdict"] = "image_rect_mismatch"
                out["trusted"] = None
                out["image_size"] = [_iw, _ih]
                out["rect_size"] = [_rw, _rh]
                out["note"] = "图和 rect 不是同一块地方的比例，没算"
                out["why"] = ("图 %d×%d、rect %d×%d：横竖缩放差 %.0f%%（%.2f×/%.2f×），"
                              "这不像同一块地方的缩略图——不敢按它算归属，verdict 留空。"
                              % (_iw, _ih, _rw, _rh, _err * 100.0, _sx, _sy))
                return out
            _sc = {"sx": _sx, "sy": _sy, "kind": "downscaled"}
            out["scaled"] = {"from": [_iw, _ih], "to": [_rw, _rh],
                             "sx": round(_sx, 4), "sy": round(_sy, 4), "kind": "downscaled"}
            _size_note = "图 %d×%d、rect %d×%d（按 %.2f×/%.2f× 缩小图映射回 rect）" % (
                _iw, _ih, _rw, _rh, _sx, _sy)
        else:
            out["verdict"] = "image_rect_mismatch"
            out["trusted"] = None
            out["image_size"] = [_iw, _ih]
            out["rect_size"] = [_rw, _rh]
            out["note"] = "图比 rect 大，不是这块地方的截图，没算"
            out["why"] = ("图 %d×%d 比 rect %d×%d 还大：这不是把这块地方缩出来的图（多半喂了整屏、"
                          "或者别的区域）。按它算归属会把采样点压到一处、得出看着可信但坐标全错的结果"
                          "——已拒绝，verdict 留空。" % (_iw, _ih, _rw, _rh))
            return out
    if _size_note:
        out["size_note"] = _size_note
    pts, samp = _changed_points(im0, im1, cap=cap, thr=thr)''',
    "①-1 尺寸闸（插在 pts 之前）",
)

rep(
    '''    im_w = im0.size[0] if im0 is not None else 0
    sx = float(x2 - x1) / float(im_w) if im_w else 1.0
    zs = _z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(sx, 2)''',
    '''    sx = float(_sc["sx"])
    sy = float(_sc["sy"])
    zs = _z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(max(sx, sy), 2)''',
    "①-2 用尺寸闸算出的缩放（横竖分开）",
)

rep(
    '''        px = int(x1 + ix * sx)
        py = int(y1 + iy * sx)''',
    '''        px = int(x1 + ix * sx)
        py = int(y1 + iy * sy)''',
    "①-3 y 方向别再用 sx（非等比缩放会错）",
)

# ---------------------------------------------------------------- ①-4 why 带尺寸
rep(
    '''        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口%s（采样推断，不是像素归属证明）"
                      % (len(pts), _ch))
        out["note"] = "这是采样推断，不是像素归属证明"
    return out''',
    '''        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口%s（采样推断，不是像素归属证明）"
                      % (len(pts), _ch))
        out["note"] = "这是采样推断，不是像素归属证明"
    # 2026-12-02（t21 ①）：why 里必须读得出「这张图多大、rect 多大、有没有缩放」——
    # 不然出了偏差，读回执的人无法自己判断证据是不是同一块地方的。
    if _size_note and out.get("why"):
        out["why"] = _size_note + "。" + str(out["why"])
    return out''',
    "①-4 why 前缀尺寸说明",
)

# ---------------------------------------------------------------- ② 折叠白名单
rep(
    '''__RECEIPT_CRITICAL_PLACEHOLDER__''',
    '''__RECEIPT_CRITICAL_PLACEHOLDER__''',
    "",
)
OLD_NEW.pop()  # 占位，不用

rep(
    '''    keep = {k: d[k] for k in _RECEIPT_KEEP if k in d}''',
    '''    keep = {k: d[k] for k in _RECEIPT_KEEP if k in d}
    # 2026-12-02（t21 ②）：结论字段永远留在摘要层。改前 verdict/pixel_area_trusted/owners 都在
    # 折叠里没了，读回执只看到 ok:true + full_hint —— 等于把答案折起来，还以为是省 token。
    for _ck in _RECEIPT_CRITICAL:
        if _ck in d:
            keep[_ck] = d[_ck]
    for _k2 in d:
        if str(_k2).startswith("keys_") and _k2 not in keep:
            keep[_k2] = d[_k2]''',
    "②-1 keep 合并关键字段 + keys_*",
)

rep(
    '''    keep["steps_omitted"] = len(_steps)''',
    '''    # 2026-12-02（t21 ②）：一步没省就别写 steps_omitted:0 —— 那个 0 会被读成「折过了」，
    # 而实际什么都没省。只有真的省了才写。
    if _steps:
        keep["steps_omitted"] = len(_steps)''',
    "②-2 steps_omitted 只在非零时写",
)

rep(
    '''_RECEIPT_KEEP = ("ok", "state", "contract", "layer", "verb", "name", "query", "window",''',
    '''# 2026-12-02（t21 ②）：折叠时永远留在摘要层的「结论字段」。和 _RECEIPT_KEEP 分开写，
# 因为这两个名单的用途不一样：一个是「本来就短、留着不心疼」，一个是「折了就等于骗人」。
_RECEIPT_CRITICAL = ("verdict", "pixel_area_trusted", "pixel_changed", "pixel_changed_source",
                     "effect_state", "effect_raw", "truncated", "trunc_pts", "trunc",
                     "ambiguous", "candidates", "owners", "foreign_pts", "target_child_pts",
                     "hit_rate", "scaled", "image_size", "rect_size", "size_note",
                     "precheck", "verify", "target_pid")

_RECEIPT_KEEP = ("ok", "state", "contract", "layer", "verb", "name", "query", "window",''',
    "②-3 新增 _RECEIPT_CRITICAL",
)

# ---------------------------------------------------------------- ③ 不可见父窗
rep(
    '''        info = cache.get(h, -1)
        if info == -1:
            info = _win_probe(h)
            cache[h] = info
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep, trunc = _deepest_at(h, px, py, cache, depth + 1, max_depth, max_siblings)''',
    '''        info = cache.get(h, -1)
        if info == -1:
            info = _win_probe(h)
            cache[h] = info
        if not info:
            # 2026-12-02（t21 ③）：不可见窗（_win_probe 直接 return None）以前被静默跳过，
            # 于是「父窗藏着、子窗盖着这一点」整条链看不见、什么都不留。现在至少留一句：
            # 这一层不可见，我没往下看。Windows 也不画它，所以按「看不见」记，不按「看错」。
            _ir = None
            try:
                _ir = _win_rect(h)
            except Exception:
                _ir = None
            if _ir and _ir[0] <= px < _ir[2] and _ir[1] <= py < _ir[3]:
                return None, {"truncated": True, "max_depth": int(max_depth),
                              "hit_depth": int(depth), "at_hwnd": int(h),
                              "siblings": int(n), "reason": "hidden_parent"}
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep, trunc = _deepest_at(h, px, py, cache, depth + 1, max_depth, max_siblings)''',
    "③-1 分支循环里不可见窗留痕",
)

rep(
    '''            if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
                _has = True
                break
            h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)''',
    '''            if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
                _has = True
                break
            if not info:
                try:
                    _ir2 = _win_rect(h)
                except Exception:
                    _ir2 = None
                if _ir2 and _ir2[0] <= px < _ir2[2] and _ir2[1] <= py < _ir2[3]:
                    _has = True
                    _hid = int(h)
                    break

            h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)''',
    "③-2 depth 到顶时的兄弟遍历也认不可见窗",
)

rep(
    '''    if depth >= max_depth:
        _has = False
        _n = 0
        h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)''',
    '''    if depth >= max_depth:
        _has = False
        _n = 0
        _hid = 0
        h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)''',
    "③-0 depth 到顶时给 _hid 一个默认值",
)

rep(
    '''                          "siblings": int(_n), "reason": "depth_cap"}''',
    '''                          "siblings": int(_n),
                          "reason": ("hidden_parent" if _hid else "depth_cap")}''',
    "③-3 到顶时把「不可见」和「层数到顶」分开报",
)

rep(
    '''        _ti = trunc_info or {}
        out["verdict"] = "unknown"
        out["trusted"] = None
        out["why"] = ("有 %d 个采样点只走到第 %s 层就到上限了（%s），这块下面还有东西我没看——"
                      "所以答案是「不知道」，不是「干净」（采样推断，不是像素归属证明）"
                      % (trunc_pts, _ti.get("hit_depth"), _ti.get("reason")))''',
    '''        _ti = trunc_info or {}
        out["verdict"] = "unknown"
        out["trusted"] = None
        if _ti.get("reason") == "hidden_parent":
            out["why"] = ("有 %d 个采样点落在不可见父窗里（hwnd=%s，第 %s 层）：这一层 Windows 自己"
                          "都不画，我按可见性判断到这儿就断了——所以答案是「不知道」，不是「干净」"
                          "（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("at_hwnd"), _ti.get("hit_depth")))
        else:
            out["why"] = ("有 %d 个采样点只走到第 %s 层就到上限了（%s），这块下面还有东西我没看——"
                          "所以答案是「不知道」，不是「干净」（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("hit_depth"), _ti.get("reason")))''',
    "③-4 unknown 的 why 分两种说法",
)


def main():
    src = io.open(TARGET, encoding="utf-8").read()
    out = src
    for old, new, why in OLD_NEW:
        if not old:
            continue
        c = out.count(old)
        if c != 1:
            print("MISS(%d) %s" % (c, why))
            print("--- 片段 ---")
            print(old[:200])
            return 1
        out = out.replace(old, new, 1)
        print("ok  %s" % why)
    print("长度 %d -> %d" % (len(src), len(out)))
    if DRY:
        print("dry-run，不落盘")
        return 0
    tmp = TARGET + ".new-t21"
    io.open(tmp, "w", encoding="utf-8", newline="\n").write(out)
    import py_compile
    py_compile.compile(tmp, cfile=tmp + "c", doraise=True)
    os.replace(tmp, TARGET)
    print("已写入 %s" % TARGET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
