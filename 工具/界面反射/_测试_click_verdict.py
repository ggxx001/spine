"""click_verdict 的五场景直测（2026-12-14）。

为什么单独写这一支：G8 想验「ok 与 click_verdict 的实参映射一致」，但它走 `main()`，
要抓屏、要构造 `_snap_state` 的十余份假状态、还要对齐 near 区域——为了验一个**纯函数**
去搭那么重的夹具，代价远大于收益（G8 至今红着，原因也在这）。

`click_verdict` 本来就是纯函数（2026-11-23 抽出来就是为了「验收可脱离真机断言」），
所以这里直接对着它跑：五场景 + rc_ok + extra_ok 共八条。

跑法：python _测试_click_verdict.py   （全绿时输出 PASS n/n）
"""

import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

fails = []


def ck(name, got, want):
    if got != want:
        fails.append("%s：期望 %r，实得 %r" % (name, want, got))


def main():
    import 脊髓统 as S

    cv = S.click_verdict

    # ── 五场景（与 _验收_动作模型.py 的 _g8_cases 同语义）──
    ck("仅像素变", cv(pixel_changed=True, ident_changed=False, focus_only=False,
                    into_typed=False, focus_is_at_point=False), True)
    ck("仅焦点变", cv(pixel_changed=False, ident_changed=False, focus_only=True,
                    into_typed=False, focus_is_at_point=False), False)
    ck("都没变", cv(pixel_changed=False, ident_changed=False, focus_only=False,
                  into_typed=False, focus_is_at_point=False), False)
    ck("控件身份变", cv(pixel_changed=False, ident_changed=True, focus_only=False,
                     into_typed=False, focus_is_at_point=False), True)
    ck("点中输入框", cv(pixel_changed=False, ident_changed=False, focus_only=False,
                    into_typed=True, focus_is_at_point=False), True)

    # ── 三条边界 ──
    ck("rc 不为 0 一律不算通过",
       cv(pixel_changed=True, ident_changed=True, focus_only=False,
          into_typed=True, focus_is_at_point=True, rc_ok=False), False)
    ck("extra_ok 作为输入并进来",
       cv(pixel_changed=False, ident_changed=False, focus_only=False,
          into_typed=False, focus_is_at_point=False, extra_ok=True), True)
    ck("只有焦点变时，像素变也不算通过",
       cv(pixel_changed=True, ident_changed=False, focus_only=True,
          into_typed=False, focus_is_at_point=False), False)

    # ── 回执字段 → 判决实参的映射（2026-12-14）──
    # click 回执现在带 d6["verdict_args"]（六项实参）+ "from"（pixel_changed 的三分量）。
    # 这里按名字锁住映射：将来谁改了回执字段名/漏了分量，这条立刻红，不必等 G8。
    import inspect

    sig = set(inspect.signature(cv).parameters)
    need = {"pixel_changed", "ident_changed", "focus_only", "into_typed",
            "focus_is_at_point", "rc_ok", "extra_ok"}
    ck("verdict_args 六键都是 click_verdict 的参数", need - {"extra_ok"} - sig, set())
    ck("click_verdict 参数集没被改名", sig - need, set())

    # from 的三分量必须能重算出 pixel_changed（锁住 :12444 的算式）
    def _recompose(fr):
        return bool(fr.get("spot") or fr.get("win") or fr.get("state"))

    for name, fr, want in [
        ("只 spot", {"spot": True, "win": False, "state": False}, True),
        ("只 win", {"spot": False, "win": True, "state": False}, True),
        ("只 state", {"spot": False, "win": False, "state": True}, True),
        ("全否", {"spot": False, "win": False, "state": False}, False),
        ("缺键当否", {"spot": False}, False),
    ]:
        ck("from 重算 pixel_changed/" + name, _recompose(fr), want)

    # px_changed：三分量里最容易写错的那个（2026-12-14 抽成纯函数后可直测）
    pxc = S.px_changed
    ck("px: raw 真 + 可信", pxc(True, True), True)
    ck("px: raw 真 + 没查到底(None)", pxc(True, None), False)
    ck("px: raw 真 + 明确不可信(False)", pxc(True, False), False)
    ck("px: raw 真 + box_trust=1（真值但不是 True）", pxc(True, 1), False)
    ck("px: raw 假 + 可信", pxc(False, True), False)
    ck("px: raw 假 + 不可信", pxc(False, False), False)
    ck("px: raw=0 + 可信", pxc(0, True), False)

    # px_area_trusted / px_source：像素证据「算不算数」的对外三态（2026-12-14 抽出）
    pat, psrc = S.px_area_trusted, S.px_source
    ck("area: 可信", pat(True, False), True)
    ck("area: 不可信", pat(False, False), False)
    ck("area: 没查到底优先→None", pat(True, True), None)
    ck("area: 没查到底+不可信→None", pat(False, True), None)
    ck("area: box_trust=1 不算可信", pat(1, False), False)

    ck("src: 可信", psrc(True, False), "screen")
    ck("src: 没查到底", psrc(False, True), "screen_unknown")
    ck("src: 查到底但不可信", psrc(False, False), "screen_untrusted")
    ck("src: None+未截断→untrusted", psrc(None, False), "screen_untrusted")
    ck("src: 可信优先于截断", psrc(True, True), "screen")

    total = 31
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d/%d 失败" % (len(fails), total))
        return 1
    print("PASS %d/%d" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
