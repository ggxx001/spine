# -*- coding: utf-8 -*-
"""测试_回执next.py —— 失败回执「next 恒不缺」的契约测试（节点 208059c3）

只锁不变量，不锁文案：
  1. 七种 state 的失败回执，经 _fold_receipt 与 _receipt_wrap 两条出口，next 都必须存在且非空；
  2. ok:true 的回执不断言 next（成功不需要下一步）；
  3. 已有的 next / next_cmd 不被覆盖；
  4. _next_for 抛异常时，回执必须带 next_error 且仍有兜底 next（不许静默吞掉）。

变异用法：把 _next_for 的返回改成空串，本测试必须变红。

用法：
    python 测试_回执next.py            # 全跑，末行打 JSON 计数
退出码：全过 0，有失败 1。
环境纪律：只读代码、不碰屏幕、不建窗口；argv 固定带 --no-snap，证据包写入路径关掉。
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# 变异测试用：SPINE_UNDER_TEST 指向改坏的副本（默认测同目录真身）
TARGET = os.environ.get("SPINE_UNDER_TEST") or os.path.join(HERE, "脊髓统.py")
STATES = ("ok", "no_effect", "refused", "repeat_blocked",
          "sent_unverified", "partial", "send_failed")

PASS = 0
FAIL = 0
FAILS = []


def ok(cond, why):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % why)
    else:
        FAIL += 1
        FAILS.append(why)
        print("  FAIL %s" % why)


def load():
    spec = importlib.util.spec_from_file_location("脊髓统_under_test", TARGET)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    # argv 固定：--no-snap 关掉证据包，避免测试碰屏幕/写图
    sys.argv = ["脊髓统.py", "click", "--no-snap"]
    W = load()
    print("[load] %s" % TARGET)

    # ---- 1) 直接过 _fold_receipt：七种 state 的失败回执 next 恒不缺 ----
    print("[case] _fold_receipt × 七种 state")
    for st in STATES:
        d = {"state": st, "ok": False, "verb": "click", "window": "靶窗"}
        out = W._fold_receipt(d, "click")
        got = json.loads(out)
        nxt = got.get("next")
        ok(isinstance(nxt, str) and nxt.strip() != "",
           "_fold_receipt state=%s next 非空（实得 %r）" % (st, nxt))
        ok("next_error" not in got, "_fold_receipt state=%s 无 next_error" % st)

    # ---- 2) 过 _receipt_wrap 这条真实出口：七种 state 同样恒不缺 ----
    print("[case] _receipt_wrap × 七种 state")
    for st in STATES:
        blob = json.dumps({"ok": False, "state": st, "verb": "click",
                           "reason": "window_not_found", "window": "不存在的窗"}, ensure_ascii=False)
        out = W._receipt_wrap(1, blob, cmd="click")
        got = json.loads(out)
        nxt = got.get("next")
        ok(isinstance(nxt, str) and nxt.strip() != "",
           "_receipt_wrap state=%s next 非空（实得 %r）" % (st, nxt))

    # ---- 3) 没有 reason/why/code 的裸失败：也必须给兜底 next ----
    print("[case] 裸失败（无 reason/why/code）")
    out = W._fold_receipt({"ok": False, "state": "no_effect", "verb": "key"}, "key")
    got = json.loads(out)
    ok(isinstance(got.get("next"), str) and got.get("next").strip() != "",
       "裸失败 next 非空（实得 %r）" % got.get("next"))

    # ---- 4) ok:true 不断言 next（只验不炸、不写 next_error） ----
    print("[case] ok:true")
    for blob_d in ({"ok": True, "state": "ok", "verb": "click"},
                   {"ok": True, "state": "ok", "verb": "click", "next": "自定义"}):
        got = json.loads(W._receipt_wrap(0, json.dumps(blob_d, ensure_ascii=False), cmd="click"))
        ok(got.get("ok") is True, "ok:true 回执仍为 ok:true")
        ok("next_error" not in got, "ok:true 不带 next_error")
    got = json.loads(W._receipt_wrap(0, json.dumps({"ok": True, "state": "ok", "verb": "click"}), cmd="click"))
    ok("next" not in got, "ok:true 不追加 next（实得 %r）" % got.get("next"))

    # ---- 5) 只加不覆盖：动词自己写的 next / next_cmd 原样留着 ----
    print("[case] 不覆盖已有 next")
    d = {"ok": False, "state": "refused", "verb": "click", "next": "先 --window 再试"}
    got = json.loads(W._fold_receipt(d, "click"))
    ok(got.get("next") == "先 --window 再试", "已有 next 原样保留")
    d2 = {"ok": False, "state": "refused", "verb": "click", "next_cmd": "python 脊髓统.py status"}
    got2 = json.loads(W._fold_receipt(d2, "click"))
    ok(got2.get("next") is None and got2.get("next_cmd") == "python 脊髓统.py status",
       "只有 next_cmd 时不重复补 next")

    # ---- 6) _next_for 抛异常：next_error 必须出现在回执里，且有兜底 next ----
    print("[case] _next_for 抛异常不静默")
    orig = W._next_for

    def boom(_d):
        raise RuntimeError("模拟 _next_for 元数错")

    W._next_for = boom
    try:
        got3 = json.loads(W._fold_receipt({"ok": False, "state": "no_effect",
                                           "verb": "click", "reason": "x"}, "click"))
    finally:
        W._next_for = orig
    ok(str(got3.get("next_error") or "").startswith("RuntimeError"),
       "异常落进 next_error（实得 %r）" % got3.get("next_error"))
    ok(isinstance(got3.get("next"), str) and got3.get("next").strip() != "",
       "异常时仍有兜底 next（实得 %r）" % got3.get("next"))

    # ---- 7) 折叠后契约字段还在：_RECEIPT_KEEP 漏一个，1500B 摘要层就查不出来 ----
    print("[case] 1500B 折叠后 next / next_error 仍可见")
    big = {"ok": False, "state": "no_effect", "verb": "click",
           "reason": "window_not_found", "window": "靶窗",
           "next": "先 --window 再试", "next_error": "RuntimeError: 模拟",
           "elements": [{"name": "控件%d" % i, "id": i} for i in range(400)]}
    folded = json.loads(W._fold_receipt(big, "click"))
    ok(folded.get("next") == "先 --window 再试",
       "折叠后 next 仍在（实得 %r）" % folded.get("next"))
    ok(folded.get("next_error") == "RuntimeError: 模拟",
       "折叠后 next_error 仍在（实得 %r）" % folded.get("next_error"))

    # ---- 8) _receipt_wrap 这条出口也不许覆盖动词自己写的 next ----
    print("[case] _receipt_wrap 不覆盖已有 next")
    own = json.dumps({"ok": False, "state": "refused", "verb": "type",
                      "next": "先 focus 再打字"}, ensure_ascii=False)
    got4 = json.loads(W._receipt_wrap(1, own, cmd="type"))
    ok(got4.get("next") == "先 focus 再打字",
       "_receipt_wrap 保留动词自己的 next（实得 %r）" % got4.get("next"))

    print(json.dumps({"pass": PASS, "total": PASS + FAIL, "fails": FAILS},
                     ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
