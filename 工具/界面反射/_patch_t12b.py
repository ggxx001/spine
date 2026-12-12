# -*- coding: utf-8 -*-
"""t12 追补（队长拍板）：把 menu 的「事前核对」从 verify 里拆出来，--no-verify 只关事后验证。
回执里分两处：precheck（事前核对了什么）/ verify（事后验了什么、是否被关）。
"""
import io, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
STAMP = time.strftime("%Y%m%d-%H%M%S")

PAIRS = [
    # A. 基线窗口签名：始终读（事前核对要用），不再由 verify 决定
    (
        '''    _sig0 = _menu_win_sig() if verify else {}
    _sent, _failed, _strategy, _extra = [], [], "mnemonic", {}
''',
        '''    # 2026-12-02（t12 追补，队长拍板）：基线始终要读——它是「事前核对」的底，
    # 不是「事后验证」。--no-verify 只关事后那一步。
    _sig0 = _menu_win_sig()
    _sent, _failed, _strategy, _extra = [], [], "mnemonic", {}
    # 事前核对账本：每一级核对了什么、结论是什么，逐级写进回执 precheck。
    _precheck = {"done": True, "levels": [],
                 "checks": ["level_popup_exists", "item_exists", "item_enabled", "no_ambiguity"]}
''',
    ),
    # B. 读弹层：不受 --no-verify 影响
    (
        '''        _sig1 = _menu_win_sig() if verify else {}
''',
        '''        # 2026-12-02（t12 追补）：读弹层是「决定按不按」的证据，不是「点完看好不好」，
        # 所以不受 --no-verify 影响。改前 --no-verify 会把这项核对照样省掉，
        # 等于给「不许瞎按」这条红线开了个后门。
        _sig1 = _menu_win_sig()
''',
    ),
    # C. 逐级记账（在歧义判定之前记，歧义那级也要留痕）
    (
        '''                if len(_cands) > 1:
''',
        '''                _precheck["levels"].append({
                    "level": _i, "want": _want, "mnemonic": _mn,
                    "popup_seen": len(_pops), "items_read": len(_rows),
                    "matched": (str((_cands[0] or {}).get("n") or "") if len(_cands) == 1 else None),
                    "candidates": [str((c or {}).get("n") or "") for c in _cands][:8],
                    "enabled": (None if not _cands else ((_cands[0] or {}).get("e") is not False)),
                    "verdict": ("ambiguous" if len(_cands) > 1 else
                                ("disabled" if (_cands and (_cands[0] or {}).get("e") is False) else "ok")),
                })
                if len(_cands) > 1:
''',
    ),
    # D. 停手回执也带 precheck / verify 两栏
    (
        '''              "effect": {"verified": bool(verify), "new_windows": [], "menu_opened": _pops},
              "extra": dict(_extra, **_detail or {}),
''',
        '''              "effect": {"verified": bool(verify), "new_windows": [], "menu_opened": _pops},
              "precheck": _precheck,
              "verify": {"enabled": bool(verify), "state": None,
                         "checks": (["new_windows", "menu_popup", "target_pid"] if verify else [])},
              "extra": dict(_extra, **_detail or {}),
''',
    ),
    # E. 发键失败回执同样带 precheck
    (
        '''            "keys_sent": _sent, "keys_failed": _failed, "extra": _extra, "why": _why,
            "next_cmd": "python 脊髓统.py selfcheck  （先看电机在不在，再重跑同一句）",
''',
        '''            "keys_sent": _sent, "keys_failed": _failed, "extra": _extra, "why": _why,
            "precheck": _precheck,
            "verify": {"enabled": bool(verify), "state": None,
                       "checks": (["new_windows", "menu_popup", "target_pid"] if verify else [])},
            "next_cmd": "python 脊髓统.py selfcheck  （先看电机在不在，再重跑同一句）",
''',
    ),
    # F. 正常回执：两栏分开 + --no-verify 时 why 说清
    (
        '''        "strategy": _strategy, "effect": _effect, "extra": _extra, "why": _why,
    }, ensure_ascii=False)
''',
        '''        "strategy": _strategy, "effect": _effect, "extra": _extra, "why": _why,
        "precheck": _precheck,
        "verify": {"enabled": bool(verify), "state": _state,
                   "checks": (["new_windows", "menu_popup", "target_pid"] if verify else [])},
    }, ensure_ascii=False)
''',
    ),
    # G. --no-verify 的 why 说明
    (
        '''    _why = ("按 %s 发完键（策略 %s，键：%s）。助记键**一次即可**，不用补回车。"
            % ("/".join(_items) if _items else ("--accel " + accel), _strategy, ",".join(_sent)))
''',
        '''    _why = ("按 %s 发完键（策略 %s，键：%s）。助记键**一次即可**，不用补回车。"
            % ("/".join(_items) if _items else ("--accel " + accel), _strategy, ",".join(_sent)))
    if not verify:
        _why += (" 事后验证已关（--no-verify），事前核对照做：%d 级都核过「这一项在不在、是不是灰的、有没有歧义」。"
                 % len(_precheck["levels"]))
''',
    ),
]


def main():
    s = io.open(SPINE, encoding="utf-8").read()
    for i, (old, new) in enumerate(PAIRS, 1):
        c = s.count(old)
        if c != 1:
            print("FAIL 第%d处：出现 %d 次\n%s" % (i, c, old[:300]))
            return 1
        s = s.replace(old, new)
    bak = SPINE + ".bak-t12b-" + STAMP
    shutil.copyfile(SPINE, bak)
    io.open(SPINE, "w", encoding="utf-8", newline="").write(s)
    print("OK 7 处；backup:", bak)
    return 0


sys.exit(main())
