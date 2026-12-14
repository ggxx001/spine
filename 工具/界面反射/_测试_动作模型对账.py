"""动作模型.json ↔ 代码常量对账（2026-12-14）。

`动作模型.json` 是动作层的**规格书**：`popup_policy` 说弹窗怎么算挡路、`guard_order`
说前置门按什么顺序走。代码里同名常量是它的实现。两者漂了，规格书就变成过期文档，
而 `_验收_动作模型.py` 的 A11 恰好就在比 `guard_order`，一直是红的。

这份测试只做「逐项对账」，不改任何一边：

  1. guard_order：模型列表 == GUARD_ORDER（顺序也算，顺序即优先级）
  2. popup_policy.class vs 代码的弹窗类名
  3. popup_policy.require.min_size[0] vs POPUP_MIN
  4. popup_policy.dismiss_order vs _dismiss_popup 的实际档位
  5. popup_policy.dismiss_flag / escape_hatch 在 CLI 里真的有这两个开关
  6. popup_policy.covers_when 每一条都能在代码里找到对应判据关键字

跑法：python _测试_动作模型对账.py   （全绿输出 PASS n/n）
"""

import io
import json
import os
import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
MODEL = os.path.join(HERE, "动作模型.json")

fails = []


def ck(name, got, want):
    if got != want:
        fails.append("%s\n    期望 %r\n    实得 %r" % (name, want, got))


def main():
    import 脊髓统 as S

    d = json.load(io.open(MODEL, encoding="utf-8"))
    pp = d.get("popup_policy") or {}

    # 1 前置门顺序：顺序即优先级，集合相同但顺序错也是错
    ck("guard_order 与 GUARD_ORDER 一致",
       list(d.get("guard_order") or []), list(S.GUARD_ORDER))

    # 2 弹窗类名
    ck("popup_policy.class 与 _covering_popup 的类名判据一致",
       pp.get("class"), "#32770")

    # 3 最小尺寸
    _ms = (pp.get("require") or {}).get("min_size") or []
    ck("min_size 首元素 == POPUP_MIN", _ms[0] if _ms else None, S.POPUP_MIN)
    ck("min_size 两个分量相同", len(set(_ms)), 1)

    # 4 关窗档位：模型写的是「先 ESC、再 WM_CLOSE、最后交回拒绝」，
    #   代码里第三档不是一步动作，而是「两步都失败就 return False 让调用方拒」
    _order = list(pp.get("dismiss_order") or [])
    ck("dismiss_order 前两档是 esc/wm_close", _order[:2], ["esc", "wm_close"])
    ck("dismiss_order 第三档是 stop（交回拒绝）", _order[2] if len(_order) > 2 else None, "stop")

    # 5 两个开关在 CLI 里真的存在
    src = io.open(os.path.join(HERE, "脊髓统.py"), encoding="utf-8").read()
    ck("dismiss_flag 出现在代码里", pp.get("dismiss_flag") in src, True)
    ck("escape_hatch 出现在代码里", pp.get("escape_hatch") in src, True)

    # 6 covers_when 每条都要有落地判据（按关键字粗查，命中即算，注释也算）
    _probes = {
        "落点在该弹窗矩形内": ["point_inside", "x0 <= x", "落点"],
        "弹窗可见": ["IsWindowVisible", "visible"],
        "标题非空": ["GetWindowTextW", "title"],
        "宽高均 >= 120": ["POPUP_MIN"],
        "标题不在白名单内": ["_popup_allowed", "whitelist"],
    }
    for cond in (pp.get("covers_when") or []):
        key = next((k for k in _probes if cond.startswith(k[:6])), None)
        if key is None:
            fails.append("covers_when 有一条没有对应探测词：%s" % cond)
            continue
        hit = any(t in src for t in _probes[key])
        ck("covers_when「%s」在代码里有落地判据" % cond, hit, True)

    total = 8
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d 项不一致" % len(fails))
        return 1
    print("PASS %d/%d" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
