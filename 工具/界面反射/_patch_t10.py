# -*- coding: utf-8 -*-
"""t10 补丁：menu 发键前核对菜单项（存在/灰）+ 收紧成功证据 + keys_confirmed/keys_unverified。"""
import io, sys

P = r'D:\嘎嘎大鱼\工具\界面反射\脊髓统.py'
s = io.open(P, encoding='utf-8').read()
orig_len = len(s)

# ---------- A. _menu_items_uia 带上 enabled / rect / 助记键 ----------
A_old = '''                out.append({"n": nm, "t": ct})
                walk(k, d + 1)'''
A_new = '''                try:
                    _en = bool(k.IsEnabled)
                except Exception:
                    _en = None
                try:
                    _bb = k.BoundingRectangle
                    _rr = [int(_bb.left), int(_bb.top), int(_bb.width()), int(_bb.height())]
                except Exception:
                    _rr = None
                out.append({"n": nm, "t": ct, "e": _en, "r": _rr,
                            "mn": _menu_mnemonic_of(nm)})
                walk(k, d + 1)'''
assert s.count(A_old) == 1, ('A', s.count(A_old))
s = s.replace(A_old, A_new)

# ---------- B. 三个小工具 ----------
B_anchor = '''def cmd_menu(want_win="", path="", dry=False, gap_ms=260, accel="", verify=True):
    """2026-12-01：菜单点不动时的明确路径。'''
B_new = '''def _menu_mnemonic_of(name):
    """'查找(F)...\\tCtrl+F' → 'F'；没有括号助记键 → None。"""
    import re as _re
    _m = _re.search(r"[（(]\\s*([A-Za-z])\\s*[)）]", str(name or ""))
    return _m.group(1).upper() if _m else None


def _ime_like_window(cls, title):
    """输入法/组字窗：它们冒出来跟「键真生效」没有因果关系（t8 实测：Alt+X 乱按触发输入法，
    组字窗 MSCTFIME Composition 被当成「菜单生效」的证据，正文里还多出个 f）。"""
    _c = str(cls or "")
    _t = str(title or "")
    for _k in ("MSCTFIME", "MSCTF", "Default IME", "CitImeWindow", "InputMethod"):
        if _k in _c or _k in _t:
            return True
    return _c.strip() == "IME"


def _win_of_title(want):
    """标题含 want 的可见顶层窗口 → (hwnd, pid)。找不到 (None, None)。"""
    try:
        import ctypes
        _want = str(want or "").lower()
        _hit = (None, None)
        for _h, _v in (_menu_win_sig() or {}).items():
            if _want and _want in str(_v.get("title") or "").lower():
                _pid = ctypes.c_ulong()
                ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(int(_h)),
                                                             ctypes.byref(_pid))
                _hit = (int(_h), int(_pid.value))
                break
        return _hit
    except Exception:
        return (None, None)


def cmd_menu(want_win="", path="", dry=False, gap_ms=260, accel="", verify=True):
    """2026-12-01：菜单点不动时的明确路径。'''
assert s.count(B_anchor) == 1, ('B', s.count(B_anchor))
s = s.replace(B_anchor, B_new)

# ---------- C. 主体：try 块到函数末尾 ----------
i0 = s.index('    try:\n        if accel:\n            _strategy = "accel"')
i1 = s.index('\n\ndef main():', i0)
old_body = s[i0:i1]
assert 'keys_sent": _sent' in old_body, 'C anchor'

new_body = '''    _pops = []
    _hit_row = None
    _accel_from = ""

    def _level_items():
        """读当前这一层弹层（只读一次；实测连续 50ms 扫菜单会打断激活）。"""
        _sig1 = _menu_win_sig() if verify else {}
        _p = [h for h, v in _sig1.items() if v["cls"] == "#32768" and h not in _sig0]
        _rows = _menu_items_uia(_p[0]) if _p else []
        return _p, _rows

    def _stop_receipt(_reason, _why, _detail=None):
        """项不在/是灰的/菜单没开：不再按后面的键，如实说清卡在哪一层，给出真实项清单。"""
        _d = {"ok": True, "contract": "spine-receipt/1", "window": want_win, "path": _items,
              "strategy": _strategy, "reason": _reason,
              "state": "sent_unverified" if _pops else "no_effect",
              "effect_state": _reason,
              "keys_confirmed": ["Alt+" + _mk[0]] if _pops else [],
              "keys_unverified": ([] if _pops else _sent),
              "keys_sent": _sent, "keys_failed": _failed,
              "effect": {"verified": bool(verify), "new_windows": [], "menu_opened": _pops},
              "extra": dict(_extra, **_detail or {}),
              "why": _why,
              "next_cmd": ("python 脊髓统.py menu --window %s --path \\"%s\\"  （先按上面清单改正项名）"
                           % (want_win, "/".join(_items)))}
        return 0, json.dumps(_d, ensure_ascii=False)

    try:
        if accel:
            _strategy = "accel"
            _bad = _send(accel, _accel_to_spine(accel))
            if _bad:
                return _bad
        else:
            # 第一级：Alt+<助记键> 展开
            _bad = _send("Alt+" + _mk[0], "%" + _mk[0].lower())
            if _bad:
                return _bad
            time.sleep(gap_ms / 1000.0)
            # 2026-12-02（t10）：每往下一级，先核对「这一项在不在、是不是灰的」，再发键。
            # 改前根本不知道那一项存不存在就按助记键：Z 不存在照样进了 keys_sent；
            # 灰的项按了只会把菜单关掉（经典记事本正文为空时「查找」就是灰的）。
            for _i in range(1, len(_items)):
                _want = _re.sub(r"[（(].*?[)）]", "", _items[_i]).strip()
                _mn = _mk[_i]
                _pops, _rows = _level_items()
                _names = [str(r.get("n") or "") for r in _rows if r.get("n")]
                _grey = [n for n, r in zip(_names, [r for r in _rows if r.get("n")])
                         if r.get("e") is False]
                _extra.update({"popup_seen": len(_pops), "menu_items_read": len(_rows),
                               "want_item": _want, "level": _i,
                               "items_grey": _grey[:20]})
                if not _pops:
                    return _stop_receipt(
                        "menu_not_opened",
                        ("第 %d 级：Alt+%s 发出去后没看到菜单弹层（#32768）——这一级开没开不知道，"
                         "不敢接着按项键。先确认前台就是目标窗口、菜单条真的响应 Alt。"
                         % (_i, _mk[_i - 1])))
                _hit_row = None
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
                    return _stop_receipt(
                        "item_not_found",
                        ("第 %d 级菜单里没有「%s」（助记键 %s）。这一层真实有 %d 项：%s —— 没按它，"
                         "因为不知道按下去会落到哪。"
                         % (_i, _want, _mn or "无", len(_names), "、".join(_names[:20]))),
                        {"items": _names[:20]})
                if _hit_row.get("e") is False:
                    return _stop_receipt(
                        "item_disabled",
                        ("第 %d 级「%s」现在是**灰的**（UIA IsEnabled=false）——按了也只会把菜单关掉，"
                         "不会执行。灰的原因在目标窗口自己的状态（例：经典记事本正文为空时「查找」是灰的），"
                         "跟坐标和助记键都无关。" % (_i, _want)),
                        {"item": {"name": _hit_row.get("n"), "enabled": False,
                                  "rect": _hit_row.get("r")}})
                _extra["item_found"] = {"name": _hit_row.get("n"), "enabled": True,
                                        "rect": _hit_row.get("r")}
                _is_last = (_i == len(_items) - 1)
                if _is_last and not _hit_row.get("mn"):
                    # 末项没有括号助记键：读项名尾部的加速键，收掉菜单后再发
                    _strategy = "accel_from_uia"
                    _accel_from = str(_hit_row.get("n") or "").split("\\t")[-1].strip()
                    try:
                        _rc_esc, _sb_esc = run_motor("-Action", "key", "-Keys", "{ESC}")
                        _extra["esc_rc"] = _rc_esc
                        if _rc_esc != 0:
                            _extra["esc_err"] = str(_sb_esc)[:120]
                    except Exception as _e_esc:
                        _extra["esc_err"] = "%s: %s" % (type(_e_esc).__name__, str(_e_esc)[:120])
                    time.sleep(0.15)
                    if not _accel_from or " " in _accel_from:
                        return _stop_receipt(
                            "no_mnemonic",
                            ("这一项「%s」既没有括号助记键、项名尾部也没有可读加速键——"
                             "没有能确定发出去的键。" % _want))
                    _bad = _send(_accel_from, _accel_to_spine(_accel_from))
                    if _bad:
                        return _bad
                else:
                    _key = _hit_row.get("mn") or _mn
                    _bad = _send(_key, _key.lower())
                    if _bad:
                        return _bad
                    if not _is_last:
                        time.sleep(gap_ms / 1000.0)
    except Exception as _em:
        return 1, json.dumps({"ok": False, "reason": "motor_error", "sent": _sent,
                              "why": "发键失败：%s" % str(_em)[:120]}, ensure_ascii=False)

    # ---- 效果证据：只认「能证明是目标窗口自己冒出来的东西」 ----
    _effect = {"verified": bool(verify)}
    _state = "sent_unverified"
    _tpid = None
    if verify:
        try:
            _th, _tpid = _win_of_title(want_win)
        except Exception:
            _tpid = None
    _new, _open, _dropped = [], [], []
    if verify:
        time.sleep(0.35)
        _sig2 = _menu_win_sig()
        for _h, _v in _sig2.items():
            if _h in _sig0:
                continue
            _cls = str(_v.get("cls") or "")
            if _cls == "#32768":
                _open.append(_h)
                continue
            if _ime_like_window(_cls, _v.get("title")):
                _dropped.append({"h": _h, "t": _v.get("title"), "c": _cls,
                                 "why": "输入法/组字窗，不是执行结果"})
                continue
            _pid = None
            try:
                import ctypes as _ct
                _p = _ct.c_ulong()
                _ct.windll.user32.GetWindowThreadProcessId(_ct.c_void_p(int(_h)), _ct.byref(_p))
                _pid = int(_p.value)
            except Exception:
                _pid = None
            # confirmed 只认：目标进程自己的 #32770 对话框，或目标进程的其他窗口。
            # 别人的窗口（比如同花顺那个常驻 hexin_UserEnum 对话框）一律不算。
            if _cls == "#32770" and (_tpid is None or _pid == _tpid):
                _new.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                             "kind": "dialog"})
            elif _tpid is not None and _pid == _tpid:
                _new.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                             "kind": "own_window"})
            else:
                _dropped.append({"h": _h, "t": _v.get("title"), "c": _cls, "pid": _pid,
                                 "why": "不属于目标进程（pid=%s，目标 pid=%s），跟这次键无关"
                                        % (_pid, _tpid)})
        _effect.update({"new_windows": _new, "menu_opened": _open,
                        "dropped_windows": _dropped, "target_pid": _tpid})
        if _new:
            _state = "confirmed"
        elif _open:
            _state = "partial"
        else:
            _state = "sent_unverified"

    # ---- keys_confirmed / keys_unverified：哪个键有独立证据，逐个别写清 ----
    # 改前一句 why 里一半说「键生效」、一半列着 Z/F 这种零证据的键。
    _first = "Alt+" + _mk[0] if (not accel and _mk and _mk[0]) else ""
    _keys_confirmed, _keys_unverified = [], []
    for _lab in _sent:
        if _state == "confirmed":
            _keys_confirmed.append(_lab)
        elif _state == "partial":
            (_keys_confirmed if _lab == _first else _keys_unverified).append(_lab)
        else:
            _keys_unverified.append(_lab)

    _why = ("按 %s 发完键（策略 %s，键：%s）。助记键**一次即可**，不用补回车。"
            % ("/".join(_items) if _items else ("--accel " + accel), _strategy, ",".join(_sent)))
    if _state == "confirmed":
        _why += (" 目标进程（pid=%s）弹出了 %s —— 末级键有独立证据。"
                 % (_effect.get("target_pid"),
                    ", ".join("%s(%s)" % (w.get("t"), w.get("c")) for w in _new[:3])))
        if _dropped:
            _why += " 另有 %d 个新窗口被排除（输入法窗/不属于目标进程，见 dropped_windows）。" % len(_dropped)
    elif _state == "partial":
        _why += (" 前 1 级确定展开（菜单弹层 %d 个），第 %d 级（%s）**未验证**：没看到目标进程冒出对话框或窗口；"
                 "键发过，但没有任何证据说它执行了。"
                 % (len(_open), max(1, len(_items)), ",".join(_sent[1:]) or "-"))
        if _dropped:
            _why += " 顺带排除了 %d 个不能算的新窗口（输入法窗/别人的窗口）。" % len(_dropped)
    else:
        _why += (" 没看到菜单也没看到新窗口——键发出去了，但没有任何证据说它生效；"
                 "要判断请自己读一次界面，别只信 ok。")
    return 0, json.dumps({
        "ok": True, "state": "ok", "effect_state": _state, "contract": "spine-receipt/1",
        "window": want_win, "path": _items,
        "keys_sent": _sent, "keys_confirmed": _keys_confirmed,
        "keys_unverified": _keys_unverified,
        "strategy": _strategy, "effect": _effect, "extra": _extra, "why": _why,
    }, ensure_ascii=False)'''

s = s[:i0] + new_body + s[i1:]

io.open(P, 'w', encoding='utf-8', newline='').write(s)
print('patched', orig_len, '->', len(s))
