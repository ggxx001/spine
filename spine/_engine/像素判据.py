# 生成物，勿手改；源=工具/界面反射/像素判据.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""像素判据：一次点击之后「画面到底变没变」的判定（原 脊髓统._pixel_area_verdict / _z_windows / _changed_points）。

2026-12-14（core-monolith-scope-creep 第七层）：三个函数合计 289 行，原本住在 脊髓统.py 里。
它们只用 画面差 与 stdlib；唯一的外部旋钮 `--cap` / `--thr` 由调用方通过 `knobs=` 传进来
（脊髓统._pixel_area_verdict 转发时传 `_pix_knobs()`），所以本文件**不读命令行**。

为什么单独成文件：它是「落点小矩形 + 整窗两段 + 双判据」的**判据组合**，与 画面差（纯像素算子）、
画面判据（手眼侧画布判据）都不是一回事。
"""
import 画面差

def z_windows():
    """顶层窗口按 Z 序（从顶到底），只留「看得见」的：可见、非最小化、非 DWM 隐藏、面积>0。

    2026-12-13（core-window-enum-clones）：枚举收口到 `窗口表`，四条判据写成显式过滤
    （visible / iconic=False / cloaked=False / min_size=2），z 序即 EnumWindows 序。
    注意与 `_win_all` 的口径差：这里**排除最小化**（`IsIconic`）。历史上 目标.enum_windows
    会列最小化的资源管理器、这里不列——这是「同一扇窗在一个动词里在、在另一个动词里不在」
    的典型现场，保留差异（采样只该采看得见的像素），但现在是**同一个枚举源上的一个显式筛选项**，
    不是两段各自为政的回调。
    """
    import 窗口表
    out = []
    for w in 窗口表.安全列举(过滤={"visible": True, "iconic": False,
                               "cloaked": False, "min_size": 2}, 排序="z"):
        out.append({"hwnd": int(w["hwnd"]), "cls": w["cls"], "title": w["title"][:60],
                    "pid": int(w["pid"]),
                    "l": int(w["rect_ltrb"][0]), "t": int(w["rect_ltrb"][1]),
                    "r": int(w["rect_ltrb"][2]), "b": int(w["rect_ltrb"][3]),
                    "layered": bool(w["layered"]), "transparent": bool(w["transparent"])})
    return out


def changed_points(im0, im1, cap=64, thr=画面差.THR_PIXEL):
    """两帧里**真正变了**的像素坐标（图内坐标）+ 采样说明。

    2026-12-14（债 core-pixel-diff-clones）：像素算术搬进 `画面差.points`（唯一实现），
    阈值默认值同源（`画面差.THR_PIXEL`=18）。这里只剩「异常时别把整条动作带崩」这一层。
    """
    try:
        return 画面差.points(im0, im1, cap=cap, thr=thr)
    except Exception as _e:
        return [], {"mode": "error: %s" % str(_e)[:60], "total": 0}


def verdict(im0, im1, rect, hwnd, cap=None, thr=None, knobs=None):
    """变化的这些像素，最顶层分别是谁？→ {trusted, points, hit_rate, owners, knobs, ...}

    rect=(x1,y1,x2,y2) 屏幕坐标；im 是这块屏幕的抓图（缩略图也行，按比例映射）。
    trusted: True=所有采样点最顶层都属目标；False=有别人的窗口压着；None=无从判断。

    归属三层（t17，2026-12-11 假红判据起判定走 `_hit_belongs_to_target`）：
      · hwnd == 目标                              → target（目标窗口自己的像素）
      · 同句柄 / GA_ROOT 相同 / 同 pid 任一成立   → target_child（目标自己的按钮/编辑框等控件，
                                                     含 Chrome_RenderWidgetHostHWND 这类前台子窗）
      · 其余                                      → foreign（别的进程的窗；被 SetParent 进来的外部窗也在这里，
                                                    回执 foreign_sample 里带 hwnd，能直接说出来是谁）
    注意：这是**采样推断**，不是像素归属证明。采样密度写在 sampling/knobs 里，可复核。
    """
    if cap is None or thr is None:
        _c0, _t0 = knobs if knobs else (64, 18)  # CLI 旋钮由调用方（脊髓统._pixel_area_verdict）传进来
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
    if not hwnd:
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
                _big = max(_sx, _sy)
                if _err > 0.08:
                    out["note"] = "图和 rect 的横竖比例对不上，没算"
                    # 2026-12-02（t23 ㈡）：阈值判断必须写原始值。改前 %.0f 把 8.12% 印成「8%」，
                    # 而线就是 8%——读的人会以为没超。
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖缩放差 %.2f%%（%.3f×/%.3f×），"
                                  "超了 8%% 的线——这不像同一块地方的缩略图，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _sx, _sy))
                else:
                    out["note"] = "放大超过 8 倍，没算"
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖比例倒是一致（差 %.2f%%），"
                                  "但放大 %.3f× 超过 8 倍的线——这么小的图铺到这么大一块地方，"
                                  "映射误差比结论还大，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _big))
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
                          "——已拒绝。verdict 给 image_rect_mismatch、trusted 留空："
                          "这是「没算」，不是「算出来不信任」。" % (_iw, _ih, _rw, _rh))
            return out
    if _size_note:
        out["size_note"] = _size_note
    pts, samp = changed_points(im0, im1, cap=cap, thr=thr)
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
    sx = float(_sc["sx"])
    sy = float(_sc["sy"])
    zs = z_windows()
    out["z_scanned"] = len(zs)
    out["granularity_px"] = round(max(sx, sy), 2)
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
    trunc_pts = 0
    trunc_info = None
    transp = 0
    owners = {}
    fsample = []

    def _key(kind, hit):
        return (kind, (hit or {}).get("cls", ""), (hit or {}).get("pid", 0),
                (hit or {}).get("hwnd", 0) if kind != "target" else 0)

    for (ix, iy) in pts:
        px = int(x1 + ix * sx)
        py = int(y1 + iy * sy)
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
        hit, _tr = deepest_at(top["hwnd"], px, py, _cache)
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
        hit_h = int(hit["hwnd"])
        if _tgt and hit_h == _tgt:
            mine += 1
            owners[_key("target", hit)] = owners.get(_key("target", hit), 0) + 1
            continue
        # 2026-12-11 假红判据：目标进程自己的前台子窗（如 Chrome_RenderWidgetHostHWND）
        # 也算 target_child——按 hwnd/GA_ROOT/同 pid 判，不再只认「root+pid 双等」。
        if _tgt and hit_belongs_to_target(hit, _tgt):
            mine += 1
            child_pts += 1
            owners[_key("target_child", hit)] = owners.get(_key("target_child", hit), 0) + 1
            continue
        foreign += 1
        _transp_here = bool(hit.get("transparent") or hit.get("transparent_up"))
        if _transp_here:
            transp += 1
        _reparented = bool(_tgt and int(hit.get("root") or 0) == _tgt)
        owners[_key("foreign", hit)] = owners.get(_key("foreign", hit), 0) + 1
        if len(fsample) < 4:
            fsample.append({"p": [px, py], "on": hit.get("cls"), "title": hit.get("title"),
                            "hwnd": hit_h, "pid": hit.get("pid"),
                            "layered": hit.get("layered"), "transparent": hit.get("transparent"),
                            "transparent_up": hit.get("transparent_up"),
                            "parent": hit.get("parent"), "root": hit.get("root"),
                            "transparent": bool(hit.get("transparent")),
                            "reparented_child": _reparented,
                            "sample_total": len(pts)})
    out["points"] = len(pts)
    out["foreign_pts"] = foreign + none_pt
    out["target_child_pts"] = child_pts
    # 全部点都撞上限时 mine=0 会让 hit_rate 读成「0% 属于目标」——那是假数，写 null
    out["hit_rate"] = (None if (trunc_pts and not (mine or foreign or none_pt))
                        else round(mine / float(len(pts)), 3))
    out["owners"] = [{"on": k[0], "cls": k[1], "pid": k[2], "hwnd": k[3], "count": v}
                     for k, v in sorted(owners.items(), key=lambda kv: -kv[1])]
    out["foreign_sample"] = fsample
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
        if _ti.get("reason") == "hidden_parent":
            out["why"] = ("有 %d 个采样点落在不可见父窗里（hwnd=%s，第 %s 层）：这一层 Windows 自己"
                          "都不画，我按可见性判断到这儿就断了——所以答案是「不知道」，不是「干净」"
                          "（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("at_hwnd"), _ti.get("hit_depth")))
        else:
            out["why"] = ("有 %d 个采样点只走到第 %s 层就到上限了（%s），这块下面还有东西我没看——"
                          "所以答案是「不知道」，不是「干净」（采样推断，不是像素归属证明）"
                          % (trunc_pts, _ti.get("hit_depth"), _ti.get("reason")))
        out["note"] = "这是采样推断，不是像素归属证明"
        return out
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
        _tp = ""
        if transp:
            _tp = "；其中 %d 个是穿透窗（WS_EX_TRANSPARENT）：像素属于它、点击能穿过" % transp
        _tq = ""
        if trunc_pts:
            _tq = "；另有 %d 个点只走到第 %s 层就到上限了，下面没看" % (
                trunc_pts, (trunc_info or {}).get("hit_depth"))
        out["why"] = ("变化的 %d 个采样点里有 %d 个最顶层不是目标窗口：%s%s%s（采样推断，不是像素归属证明）"
                      % (len(pts), foreign + none_pt, "；".join(_bits)[:200], _tp, _tq))
        out["note"] = "这是采样推断，不是像素归属证明"
    else:
        out["verdict"] = "trusted"
        out["trusted"] = True
        _ch = "，其中 %d 个落在目标自己的子控件上" % child_pts if child_pts else ""
        out["why"] = ("变化的 %d 个采样点，最顶层全是目标窗口%s（采样推断，不是像素归属证明）"
                      % (len(pts), _ch))
        out["note"] = "这是采样推断，不是像素归属证明"
    # 2026-12-02（t21 ①）：why 里必须读得出「这张图多大、rect 多大、有没有缩放」——
    # 不然出了偏差，读回执的人无法自己判断证据是不是同一块地方的。
    if _size_note and out.get("why"):
        out["why"] = _size_note + "。" + str(out["why"])
    return out


def deepest_at(top, px, py, cache, depth=0, max_depth=6, max_siblings=400):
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
        _hid = 0
        h = int(u.GetWindow(ctypes.c_void_p(int(top)), 5) or 0)
        while h and _n < max_siblings:
            _n += 1
            info = cache.get(h, -1)
            if info == -1:
                info = win_probe(h)
                cache[h] = info
            if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
                _has = True
                break
            if not info:
                try:
                    _ir2 = win_rect(h)
                except Exception:
                    _ir2 = None
                if _ir2 and _ir2[0] <= px < _ir2[2] and _ir2[1] <= py < _ir2[3]:
                    _has = True
                    _hid = int(h)
                    break

            h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
        if _has:
            return None, {"truncated": True, "max_depth": int(max_depth),
                          "hit_depth": int(depth), "at_hwnd": int(top),
                          "siblings": int(_n),
                          "reason": ("hidden_parent" if _hid else "depth_cap")}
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
            info = win_probe(h)
            cache[h] = info
        if not info:
            # 2026-12-02（t21 ③）：不可见窗（_win_probe 直接 return None）以前被静默跳过，
            # 于是「父窗藏着、子窗盖着这一点」整条链看不见、什么都不留。现在至少留一句：
            # 这一层不可见，我没往下看。Windows 也不画它，所以按「看不见」记，不按「看错」。
            _ir = None
            try:
                _ir = win_rect(h)
            except Exception:
                _ir = None
            if _ir and _ir[0] <= px < _ir[2] and _ir[1] <= py < _ir[3]:
                return None, {"truncated": True, "max_depth": int(max_depth),
                              "hit_depth": int(depth), "at_hwnd": int(h),
                              "siblings": int(n), "reason": "hidden_parent"}
        if info and info["l"] <= px < info["r"] and info["t"] <= py < info["b"]:
            deep, trunc = deepest_at(h, px, py, cache, depth + 1, max_depth, max_siblings)
            if trunc:
                return None, trunc
            return (deep or info), None
        h = int(u.GetWindow(ctypes.c_void_p(h), 2) or 0)
    return None, None


def win_probe(hwnd):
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
        # 穿透/分层样式常常挂在祖先上（tk 画布窗自己不带 WS_EX_TRANSPARENT，带的是它的包裹窗），
        # 只读自己那一层会把「点击穿得过去的窗」误读成普通窗——t19 实测。
        _up_t = bool(ex & 0x00000020)
        _up_l = bool(ex & 0x00080000)
        _hp = par
        for _i in range(8):
            if not _hp:
                break
            _ex2 = int(u.GetWindowLongW(ctypes.c_void_p(_hp), -20)) & 0xFFFFFFFF
            _up_t = _up_t or bool(_ex2 & 0x00000020)
            _up_l = _up_l or bool(_ex2 & 0x00080000)
            _hp = int(u.GetAncestor(ctypes.c_void_p(_hp), 1) or 0)
        return {"hwnd": h, "cls": cb.value, "title": tb.value[:60], "pid": int(_pid.value),
                "l": r.left, "t": r.top, "r": r.right, "b": r.bottom,
                "layered": bool(ex & 0x00080000), "transparent": bool(ex & 0x00000020),
                "layered_up": _up_l, "transparent_up": _up_t,
                "parent": par, "root": win_root(h)}
    except Exception:
        return None


def win_root(hwnd):
    import ctypes
    try:
        return int(ctypes.windll.user32.GetAncestor(ctypes.c_void_p(int(hwnd)), 2) or 0)
    except Exception:
        return 0


def win_rect(hwnd):
    """窗口整幅矩形（物理像素）；拿不到返回 None。

    2026-12-06：改成走 坐标.window_rect——**不再把 left/top 夹到 0**。副屏挂在主屏左侧/上方时
    窗口坐标本来就是负的，夹 0 会把「相对窗口」的偏移和落点一起算错（而且错得很像成功）。
    """
    try:
        box = _XY.window_rect(hwnd) if _XY is not None else None
        if not box:
            return None
        if box[2] - box[0] < 40 or box[3] - box[1] < 30:
            return None
        return box
    except Exception:
        return None


def hit_belongs_to_target(hit, tgt):
    """采样点最顶层是否属于目标窗口（2026-12-11 假红判据）。

    归属成立任一即可：同 hwnd / GA_ROOT 相等 / 同进程 pid。
    原来只认「root==目标 且 pid==目标 pid」，把 Chrome_RenderWidgetHostHWND
    这类目标进程自己的前台子窗判成外人 → click 假红。
    """
    if not hit or not tgt:
        return False
    try:
        _h, _t = int(hit.get("hwnd") or 0), int(tgt)
    except Exception:
        return False
    if not _h or not _t:
        return False
    if _h == _t:
        return True
    import ctypes
    import 坐标 as _XY
    u = ctypes.windll.user32
    try:
        _rt = int(u.GetAncestor(_t, 2) or _t)
        if int(u.GetAncestor(_h, 2) or _h) == _rt:
            return True
        if hit.get("root") and int(hit.get("root")) == _rt:
            return True
        _p1, _p2 = _XY.pid_of_hwnd(_h), _XY.pid_of_hwnd(_t)
        if _p1 and _p2 and _p1 == _p2:
            return True
    except Exception:
        pass
    return False
