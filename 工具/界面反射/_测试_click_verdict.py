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

    total = 8
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d/%d 失败" % (len(fails), total))
        return 1
    print("PASS 8/8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
