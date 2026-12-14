"""`_dismiss_popup` 的五条直测（2026-12-14）。

`--dismiss` 的顺序是 ESC → WM_CLOSE → 交回拒绝（动作模型 popup_policy.dismiss_order）。
这段逻辑要发键、要 PostMessage，看起来只能真机；但两个外部都可以 patch：
`run_motor`（发 ESC）与 `_popup_alive`（弹窗还在不在），于是能离线验顺序与短路。

跑法：python _测试_dismiss_popup.py   （全绿时输出 PASS n/n）
"""

import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

fails = []


def ck(name, got, want):
    if got != want:
        fails.append("%s：期望 %r，实得 %r" % (name, want, got))


def main():
    import 脊髓统 as S

    _old = (S.run_motor, S._popup_alive, S.time.sleep)
    try:
        # 1 dry：一个键都不发、不 PostMessage，两步都标 skipped=dry
        _calls = []
        S.run_motor = lambda *a, **k: (_calls.append(a) or (0, "{}"))
        S._popup_alive = lambda h: True
        ok, steps = S._dismiss_popup({"hwnd": 11, "title": "x"}, dry=True)
        ck("dry 不发键", _calls, [])
        ck("dry 两步都 skipped", [s.get("skipped") for s in steps], ["dry", "dry"])
        ck("dry 返回 False", ok, False)

        # 2 ESC 就把它关掉了 → 短路，不发 WM_CLOSE
        _calls = []
        S.run_motor = lambda *a, **k: (_calls.append(a) or (0, "{}"))
        S._popup_alive = lambda h: False          # 第一次查就没了
        S.time.sleep = lambda s: None
        ok, steps = S._dismiss_popup({"hwnd": 11, "title": "x"})
        ck("ESC 关掉就短路", [s["step"] for s in steps], ["esc"])
        ck("ESC 成功返回 True", ok, True)
        ck("ESC 真发了一次键", len(_calls), 1)

        # 3 ESC 无效 → 再发 WM_CLOSE；WM_CLOSE 后仍活 → False
        _calls = []
        S.run_motor = lambda *a, **k: (_calls.append(a) or (0, "{}"))
        S._popup_alive = lambda h: True
        S.time.sleep = lambda s: None
        ok, steps = S._dismiss_popup({"hwnd": 11, "title": "x"})
        ck("ESC 无效就补 WM_CLOSE", [s["step"] for s in steps], ["esc", "wm_close"])
        ck("都无效返回 False", ok, False)

        # 4 hwnd=0 时不能调 _popup_alive（没有句柄可查），仍走完两步
        _alive_calls = []
        S.run_motor = lambda *a, **k: (0, "{}")
        S._popup_alive = lambda h: (_alive_calls.append(h) or False)
        S.time.sleep = lambda s: None
        ok, steps = S._dismiss_popup({"title": "no-hwnd"})
        ck("无 hwnd 不查存活", _alive_calls, [])
        ck("无 hwnd 走完两步", [s["step"] for s in steps], ["esc", "wm_close"])
        ck("无 hwnd 返回 False", ok, False)

        # 5 WM_CLOSE 关掉 → True，且只到 wm_close 为止
        S.run_motor = lambda *a, **k: (0, "{}")
        _n = {"i": 0}

        def _alive(h):
            _n["i"] += 1
            return _n["i"] < 2                     # 第一次活、第二次死
        S._popup_alive = _alive
        S.time.sleep = lambda s: None
        ok, steps = S._dismiss_popup({"hwnd": 11, "title": "x"})
        ck("WM_CLOSE 关掉返回 True", ok, True)
        ck("WM_CLOSE 关掉步骤对", [s["step"] for s in steps], ["esc", "wm_close"])
    finally:
        (S.run_motor, S._popup_alive, S.time.sleep) = _old

    total = 13
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d/%d 失败" % (len(fails), total))
        return 1
    print("PASS %d/%d" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
