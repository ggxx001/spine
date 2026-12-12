# -*- coding: utf-8 -*-
"""t14：H-4 收尾。① --deadline-ms 单位错（当秒用了）→ 紧死线永不生效；② 总账字段；
③ precheck verdict 在「项不存在」时写 ok；④ 一级弹层偶发假阴性；⑤ 点按钮 why 写成输入框。
"""
import io, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
STAMP = time.strftime("%Y%m%d-%H%M%S")

PAIRS = [
    # ① --deadline-ms 是毫秒（内部调用方传的就是毫秒），--timeout-find / SPINE_FIND_DEADLINE_S 是秒。
    (
        '''        try:
            _budget_ms = int(float(arg("--deadline-ms") or arg("--timeout-find")
                                  or os.environ.get("SPINE_FIND_DEADLINE_S", "4") or 4) * 1000)
        except Exception:
            _budget_ms = 4000
''',
        '''        # 2026-12-02（t14）：这里原先把 --deadline-ms 也当「秒」乘了 1000——
        # 而本文件内部所有调用点传的都是毫秒（str(max(400, _left_ms()))），
        # 于是 `--deadline-ms 200` 被读成 200000ms，紧死线永远不生效，
        # 每条 find 还白多出 1000 倍预算。名字写的是 ms，就按 ms 读。
        try:
            _dl_raw = str(arg("--deadline-ms") or "").strip()
            if _dl_raw:
                _budget_ms = int(float(_dl_raw))          # 毫秒
                _dl_unit = "ms"
            else:
                _sec = (arg("--timeout-find")
                        or os.environ.get("SPINE_FIND_DEADLINE_S", "4") or 4)
                _budget_ms = int(float(_sec) * 1000)      # 这两个历史上是秒
                _dl_unit = "s"
        except Exception:
            _budget_ms, _dl_unit = 4000, "ms"
        _FIND_ACCT.clear()
        _FIND_ACCT.update({"deadline_ms": _budget_ms, "deadline_unit": _dl_unit, "t0": _t_find0})
''',
    ),
    # ② 传给 目标.py 的下限不能再硬顶 400/800——死线只剩 200ms 时那等于擅自加价
    (
        '''                _args_w += ["--deadline-ms", str(max(400, _left_ms()))]
''',
        '''                _args_w += ["--deadline-ms", str(max(120, _left_ms()))]
''',
    ),
    (
        '''                _args_n += ["--deadline-ms", str(max(400, _left_ms()))]
''',
        '''                _args_n += ["--deadline-ms", str(max(120, _left_ms()))]
''',
    ),
    (
        '''                _rc2, _b2 = _resolve(["resolve", "--by", "auto", "--name", nm, "--window", _w,
                                      "--deadline-ms", str(max(400, _left_ms()))])
''',
        '''                _rc2, _b2 = _resolve(["resolve", "--by", "auto", "--name", nm, "--window", _w,
                                      "--deadline-ms", str(max(120, _left_ms()))])
''',
    ),
    (
        '''                _rc_o, _b_o = _resolve(["resolve", "--by", "ocr", "--name", nm, "--window", _w,
                                        "--deadline-ms", str(max(800, _left_ms()))])
''',
        '''                _rc_o, _b_o = _resolve(["resolve", "--by", "ocr", "--name", nm, "--window", _w,
                                        "--deadline-ms", str(max(200, _left_ms()))])
''',
    ),
    # ③ 总账：在 main() 里给每一条 find 回执盖戳（find 有一堆提前 return，逐处改必漏）
    (
        '''    _t0 = time.time()
    _rec_depth = len(_REC_PENDING)
    rc, blob = _main_impl()
''',
        '''    _t0 = time.time()
    _rec_depth = len(_REC_PENDING)
    rc, blob = _main_impl()
    # 2026-12-02（t14）：find 的总账。改前只有「走到最后一条路」的那条分支才写
    # elapsed_ms/deadline_ms；命中/候选/OCR 这些提前 return 的分支什么都不写，
    # 于是 900ms 跑完、调用方要 200ms，回执里一个字不提。这里统一盖戳。
    try:
        if _FIND_ACCT.get("deadline_ms"):
            _dac = json.loads(blob)
            if isinstance(_dac, dict):
                _dl = int(_FIND_ACCT.get("deadline_ms") or 0)
                _wall = int((time.time() - _t0) * 1000)
                _dac["deadline_ms"] = _dl
                _dac["deadline_unit"] = _FIND_ACCT.get("deadline_unit")
                _dac["wall_ms"] = _wall
                _dac["over_deadline_ratio"] = round(_wall / float(_dl), 2) if _dl else None
                _dac["over_deadline"] = bool(_dl and _wall > _dl)
                if _dac["over_deadline"]:
                    _dac["why"] = ((_dac.get("why") or "") +
                                   " 实际跑了 %dms，调用方要的是 %dms（%.2f 倍）——超了对调用方的承诺，"
                                   "我把它写在这儿，不等人来量。"
                                   % (_wall, _dl, _wall / float(_dl))).strip()
                blob = json.dumps(_dac, ensure_ascii=False)
    except Exception:
        pass
''',
    ),
    # ④ precheck 的 verdict 在「这一级一个候选都没有」时不许写 ok
    (
        '''                    "verdict": ("ambiguous" if len(_cands) > 1 else
                                ("disabled" if (_cands and (_cands[0] or {}).get("e") is False) else "ok")),
''',
        '''                    "verdict": ("ambiguous" if len(_cands) > 1 else
                                "missing" if not _cands else
                                ("disabled" if (_cands[0] or {}).get("e") is False else "ok")),
''',
    ),
    # ⑤ 一级弹层偶发假阴性：只在「没读到」时补读（只读状态，不重发任何键），最多 3 次
    (
        '''        _sig1 = _menu_win_sig()
        _p = [h for h, v in _sig1.items() if v["cls"] == "#32768" and h not in _sig0]
        _rows = _menu_items_uia(_p[0]) if _p else []
        return _p, _rows
''',
        '''        # 2026-12-02（t14）：同一条命令第一遍 popup_seen:0、第二遍正常——菜单刚弹出时
        # EnumWindows 有时还看不到 #32768。这里只补「读」，不重发键（重发就是替调用方按了）。
        _p, _tries = [], 0
        while _tries < 3:
            _tries += 1
            _sig1 = _menu_win_sig()
            _p = [h for h, v in _sig1.items() if v["cls"] == "#32768" and h not in _sig0]
            if _p:
                break
            time.sleep(0.12)
        _precheck["popup_reads"] = int(_precheck.get("popup_reads") or 0) + _tries
        _rows = _menu_items_uia(_p[0]) if _p else []
        return _p, _rows
''',
    ),
    # ⑥ 点按钮时 why 写「点中了输入框」：判据要落点本身在可输入控件矩形内
    (
        '''        _into_typed = bool(rc6 == 0 and _focus_is_typed and (_typed_before or _point_in_focus))
''',
        '''        # 2026-12-02（t14）：原来只要「焦点在 Edit 里」就算点中了输入框——记事本里焦点
        # 一直停在正文 Edit，点「最大化」按钮时也是它，于是 why 写成「点中了输入框」，
        # 而 control_before 明明是 ButtonControl:最大化。判据补上「落点本身落在该控件矩形内」。
        _into_typed = bool(rc6 == 0 and _focus_is_typed and _point_in_focus)
''',
    ),
    # ⑦ 模块级账本
    (
        '''_RECEIPT_FOLD_DIR = os.path.join(BASE, "训练", "ui-detect", "回执折叠")
''',
        '''_RECEIPT_FOLD_DIR = os.path.join(BASE, "训练", "ui-detect", "回执折叠")
# 2026-12-02（t14）：find 的总账（deadline_ms/起点），由 main() 在出口处盖到回执上。
_FIND_ACCT = {}
''',
    ),
    # ⑧ 总账字段要能活过折叠
    (
        '''                 "precheck", "verify")''',
        '''                 "precheck", "verify",
                 # 2026-12-02（t14）：超承诺这种事折叠掉就等于没说
                 "deadline_unit", "wall_ms", "over_deadline", "over_deadline_ratio")''',
    ),
]


def main():
    s = io.open(SPINE, encoding="utf-8").read()
    for i, (old, new) in enumerate(PAIRS, 1):
        c = s.count(old)
        if c != 1:
            print("FAIL 第%d处：出现 %d 次\n%s" % (i, c, old[:260]))
            return 1
        s = s.replace(old, new)
    bak = SPINE + ".bak-t14-" + STAMP
    shutil.copyfile(SPINE, bak)
    io.open(SPINE, "w", encoding="utf-8", newline="").write(s)
    print("OK %d 处；backup: %s" % (len(PAIRS), bak))
    return 0


sys.exit(main())
