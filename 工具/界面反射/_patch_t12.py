# -*- coding: utf-8 -*-
"""t12 三条收口补丁：① 菜单同前缀/同助记键多项 → ambiguous_item；② H-3 无 --window 时 pixel_changed 假 false；
③ H-4 调用方死线越权。可重放：每处替换都先断言「老文本必须唯一出现一次」。
"""
import io, os, re, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = time.strftime("%Y%m%d-%H%M%S")


def backup(path):
    dst = path + ".bak-t12-" + STAMP
    if not os.path.exists(dst):
        shutil.copyfile(path, dst)
    return dst


def patch(path, label, pairs):
    s = io.open(path, encoding="utf-8").read()
    for i, (old, new) in enumerate(pairs, 1):
        c = s.count(old)
        if c != 1:
            print("FAIL %s 第%d处：老文本出现 %d 次（要求 1 次）\n----\n%s\n----" % (label, i, c, old[:400]))
            return False
        s = s.replace(old, new)
    io.open(path, "w", encoding="utf-8", newline="").write(s)
    print("OK %s（%d 处）" % (label, len(pairs)))
    return True


SPINE = os.path.join(HERE, "脊髓统.py")
TGT = os.path.join(HERE, "目标.py")

# ---------- ① cmd_menu 歧义 ----------
P1 = (
    '''                _hit_row = None
                for _r in _rows:
                    _nm = str(_r.get("n") or "")
                    if not _nm:
                        continue
                    _bare = _re.sub(r"\\t.*$", "", _nm).strip()
                    if (_want and (_bare.startswith(_want) or _nm.startswith(_want))) or \\
                       (_mn and _r.get("mn") == _mn):
                        _hit_row = _r
                        break
                if _hit_row is None:
''',
    '''                # 2026-12-02（t12 ①）：同前缀/同助记键命中多项 = 报歧义，一个键都不发。
                # 改前 编辑(E)/查找 与 编辑(E)/查 会在 查找(F)/查找下一个(N)/查找上一个(V)
                # 三项里按 UIA 返回顺序静默挑一个按下去，还 confirmed —— 等于替调用方决定
                # 「我要哪个」。同一条纪律在元素级已经守住了（两候选不许猜），菜单级没守住。
                _cands = [r for r in _rows if _mn and r.get("mn") == _mn]
                _match_by = "mnemonic" if _cands else "prefix"
                if not _cands and _want:
                    for _r in _rows:
                        _nm = str(_r.get("n") or "")
                        if not _nm:
                            continue
                        _bare = _re.sub(r"\\t.*$", "", _nm).strip()
                        if _bare == _want or _bare.startswith(_want) or _nm.startswith(_want):
                            _cands.append(_r)
                if len(_cands) > 1:
                    _cl = [{"name": str(r.get("n") or ""), "mnemonic": r.get("mn"),
                            "enabled": (r.get("e") is not False),
                            "rect": r.get("r")} for r in _cands]
                    return _stop_receipt(
                        "ambiguous_item",
                        ("第 %d 级按「%s」%s命中 %d 项：%s —— 一个键都没发。脊髓不替你决定按哪个；"
                         "请用带括号的完整项名重来（例：%s）。"
                         % (_i, _want or _mn,
                            ("助记键 %s " % _mn) if _match_by == "mnemonic" else "前缀",
                            len(_cl), "、".join([c["name"] for c in _cl]),
                            str(_cands[0].get("n") or "").split("\\t")[0])),
                        {"candidates": _cl, "match_by": _match_by, "want_item": _want,
                         "example_item": str(_cands[0].get("n") or "").split("\\t")[0]})
                _hit_row = _cands[0] if _cands else None
                if _hit_row is None:
''',
)

# ---------- ② H-3 _tgt_h 兜底 ----------
P2 = (
    '''        _tgt_h = _hwnd_for_title(_want_win) if _want_win else 0
        _pre_hw = _top_hwnds()
''',
    '''        _tgt_h = _hwnd_for_title(_want_win) if _want_win else 0
        if not _tgt_h:
            # 2026-12-02（t12 ② / t6 审 H-3）：不给 --window 时这里原来是 0，下面
            # _screen_rect_uncovered(0, _box) 恒判「被压住」→ pixel_changed 恒 false，
            # note 还把原因写成「被别的窗口压住」——效果为真却判 no_effect（t5 P2 同类）。
            # guard_common 算落点归属时早就知道窗口句柄，拿它顶上。
            try:
                _tgt_h = int((_gc or {}).get("window_hwnd") or 0)
            except Exception:
                _tgt_h = 0
        _pre_hw = _top_hwnds()
''',
)

# ---------- ② pixel_changed 三态 ----------
P3 = (
    '''        pixel_changed_raw = bool(d6.get("changed"))
        pixel_changed = bool(pixel_changed_raw and _box_trust)
        d6["pixel_changed"] = pixel_changed
        d6["pixel_changed_raw"] = pixel_changed_raw
        d6["pixel_changed_source"] = "screen" if _box_trust else "screen_untrusted"
        d6["pixel_area_trusted"] = bool(_box_trust)
        if pixel_changed_raw and not _box_trust:
            d6["pixel_changed_note"] = ("落点区域被别的窗口压住了（%s），这次屏幕像素不算目标的证据"
                                        % str(_box_detail)[:120])
''',
    '''        pixel_changed_raw = bool(d6.get("changed"))
        if not _tgt_h:
            # 2026-12-02（t12 ②）：没有目标窗口时，屏幕像素差证明不了任何事。写 false
            # 等于冒充「测过、没变」——写 null + 说清没测，让读回执的人自己判。
            pixel_changed = None
            d6["pixel_changed_source"] = "no_window"
            d6["pixel_area_trusted"] = False
            d6["pixel_changed_note"] = ("没有目标窗口，落点屏幕像素没测"
                                        "（raw 只是屏幕差值，不能证明是目标窗口的变化）")
        else:
            pixel_changed = bool(pixel_changed_raw and _box_trust)
            d6["pixel_changed_source"] = "screen" if _box_trust else "screen_untrusted"
            d6["pixel_area_trusted"] = bool(_box_trust)
            if pixel_changed_raw and not _box_trust:
                d6["pixel_changed_note"] = ("落点区域被别的窗口压住了（%s），这次屏幕像素不算目标的证据"
                                            % str(_box_detail)[:120])
        d6["pixel_changed"] = pixel_changed
        d6["pixel_changed_raw"] = pixel_changed_raw
''',
)

# ---------- ③ H-4 调用方死线 ----------
P4 = (
    '''            p2, pd2, pe2 = py_uia_find_guarded(win, name, opt.get("type"), opt.get("cls"),
                                               budget_ms=_py_budget,
                                               hard_ms=(max(300, min(2500, _dl_left() - 500))
                                                        if _dl_ms else None))
''',
    '''            # 2026-12-02（t12 ③ / t6 审 H-4）：H1 原来只修在叶子上（硬超时抬到
            # budget+BUDGET_LAUNCH_MS），调用方仍给 max(300, min(2500, 死线-500))——
            # 死线只剩 1000ms 时叶子算出 1600ms 硬跑，越过 --budget-ms 自己承诺的预算。
            # 现在调用方按**剩余死线**反推：预算先缩到「死线-启动余量」，硬超时=预算+余量，
            # 保证整趟不越权；叶子只做兜底（三种取大，不会被这条撑爆）。
            _py_hard = None
            if _dl_ms:
                _dl_now = int(_dl_left())
                _cap = int(_dl_now - BUDGET_LAUNCH_MS)
                if _cap < _py_budget:
                    _pb_was = _py_budget
                    _py_budget = int(max(200, _cap))
                    degraded.append("uia_py_budget_shrunk")
                    why.append("L1b(py-uia): 死线只剩 %dms，预算从 %d 缩到 %d"
                               "（不缩就会越过调用方的预算）" % (_dl_now, _pb_was, _py_budget))
                _py_hard = int(max(200, _py_budget + BUDGET_LAUNCH_MS))
            p2, pd2, pe2 = py_uia_find_guarded(win, name, opt.get("type"), opt.get("cls"),
                                               budget_ms=_py_budget,
                                               hard_ms=_py_hard)
''',
)

P5 = (
    '''            base["uia_py_guard"] = {"mode": pd2.get("guard") or "inline",
                                    "hard_ms": pd2.get("hard_ms"),
                                    "wall_ms": pd2.get("wall_ms"),
''',
    '''            # 2026-12-02（t12 ③）：三个数并排写出来，一眼看出有没有越过自己承诺的预算
            base["uia_py_guard"] = {"mode": pd2.get("guard") or "inline",
                                    "budget_ms": _py_budget,
                                    "hard_ms": pd2.get("hard_ms"),
                                    "wall_ms": pd2.get("wall_ms"),
                                    "over_budget": bool(pd2.get("wall_ms")
                                                        and int(pd2.get("wall_ms") or 0) > int(_py_budget)),
''',
)

ok = True
# 备份放在改之前
for _p, _l in ((SPINE, "脊髓统.py"), (TGT, "目标.py")):
    print("backup:", backup(_p))
ok = patch(SPINE, "脊髓统.py cmd_menu 歧义", [P1]) and ok
ok = patch(SPINE, "脊髓统.py H-3", [P2, P3]) and ok
ok = patch(TGT, "目标.py H-4", [P4, P5]) and ok
print("ALL_OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
