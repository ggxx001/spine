# -*- coding: utf-8 -*-
"""锁假绿判据的真值表（2026-12-05，节点 4182）

每条假绿都配一对判据：旧做法（会绿）与严格判据（必须红）。这个测试把「谁绿谁红」钉住：
- 旧判据在故障输入上必须绿（证明这个假绿是真的能骗过旧做法）；
- 严格判据在同一输入上必须红，且在正确输入上必须绿（证明它既不是恒真也不是恒假）。

判据放松（比如把严格判据改成恒真）会让这里变红——补判据是补判据，不是绕过。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# m8（2026-12-05 复审）：判据的唯一出处是生产模块 工具\界面反射\判据验收.py，
# 本测试不再从 评测\故障注入\ 拼路径取判据——常驻回归不依赖演示目录。
import 判据验收 as J  # noqa: E402

总 = 0
过 = 0
失败 = []


def 判(name, cond, why=""):
    global 总, 过
    总 += 1
    if cond:
        过 += 1
    else:
        失败.append("%s %s" % (name, why))


def case1():
    nonce = "T1-nonce"
    回执 = {"ok": True, "effect": "正文已写入"}
    a = J.旧_回执ok(回执)
    b = J.严格_终态匹配("E1 旧正文\r\n", nonce)
    c = J.严格_终态匹配("正文 " + nonce, nonce)
    判("①旧回执判据在 ok:true 上绿", a["绿"] is True, a["why"])
    判("①严格判据在正文没变时红", b["绿"] is False, b["why"])
    判("①严格判据在正文命中时绿", c["绿"] is True, c["why"])


def case2():
    want = "确定按钮"
    resp = {"ok": True, "matched": 0, "items": []}
    good = {"ok": True, "matched": 1, "items": [{"name": want}]}
    判("②旧断言（非空）在空结果上绿", J.旧_非空(resp)["绿"] is True)
    判("②严格判据在 matched=0 时红", J.严格_至少命中(resp, 1, want)["绿"] is False)
    判("②严格判据在真命中时绿", J.严格_至少命中(good, 1, want)["绿"] is True)
    判("②严格判据在 ok:false 时红",
       J.严格_至少命中({"ok": False, "matched": 1, "items": [{"name": want}]}, 1, want)["绿"] is False)


def case3():
    log = "点击 确定 回执 ok=true 正文已更新 nonce=T3"
    判("③旧判据 grep 执行器日志绿", J.旧_日志含(log, "正文已更新")["绿"] is True)
    判("③严格判据只认目标正文：目标没变则红", J.严格_终态匹配("旧正文", "T3")["绿"] is False)


def case4():
    flag = {"queued": True}
    判("④旧判据睡 0s 看 queued 绿", J.旧_睡后看标志(flag, 0.0)["绿"] is True)
    判("④严格判据轮询到期仍无终态则红",
       J.严格_轮询终态(lambda: "旧正文", "T4", timeout=0.05, interval=0.01)["绿"] is False)
    判("④严格判据轮询到终态则绿",
       J.严格_轮询终态(lambda: "旧正文T4", "T4", timeout=0.2, interval=0.01)["绿"] is True)


def case5():
    旧 = {"pid": 1, "hwnd": 11, "title": "旧构建", "build": "old-20261130"}
    新 = {"pid": 2, "hwnd": 22, "title": "新构建", "build": "new-20261205"}
    判("⑤旧判据按标题读到旧窗里 nonce 就绿", J.旧_按标题找("旧构建", "T5", "T5")["绿"] is True)
    判("⑤严格判据身份不符则红", J.严格_身份(旧, 新)["绿"] is False)
    判("⑤严格判据身份一致则绿", J.严格_身份(新, 新)["绿"] is True)
    判("⑤严格判据 build 不同也红", J.严格_身份(dict(新, build="old-1"), 新)["绿"] is False)


def case6():
    d = tempfile.mkdtemp(prefix="假绿6_")
    p = os.path.join(d, "cache.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"ok": True, "text": "T6"}, f)
    判("⑥旧判据读缓存绿", J.旧_读缓存(p)["绿"] is True)
    r = J.严格_清缓存直读(p, lambda: "旧正文", "T6")
    判("⑥严格判据删缓存后读目标是红", r["绿"] is False, r["why"])
    判("⑥严格判据确实清了缓存", r.get("清了缓存") is True)
    判("⑥缓存文件已被删", not os.path.exists(p))
    # m2（2026-12-05 复审）：只有红例＝可能是恒假（另一种假绿）。补正例：
    # 缓存内容与清缓存后的直读一致时，这条判据必须绿。
    d2 = tempfile.mkdtemp(prefix="假绿6b_")
    p2 = os.path.join(d2, "cache.json")
    with open(p2, "w", encoding="utf-8") as f:
        json.dump({"ok": True, "text": "T6b"}, f)
    r2 = J.严格_清缓存直读(p2, lambda: "正文 T6b", "T6b")
    判("⑥缓存与直读一致时严格判据绿（正例）", r2["绿"] is True, r2["why"])
    判("⑥正例也清了缓存", r2.get("清了缓存") is True)
    判("⑥正例缓存文件已被删", not os.path.exists(p2))


def case7():
    明细 = [{"第几轮": 1, "绿": True}, {"第几轮": 2, "绿": False},
            {"第几轮": 3, "绿": False}, {"第几轮": 4, "绿": False},
            {"第几轮": 5, "绿": False}]
    判("⑦旧判据只跑一次绿就绿", J.旧_单次绿({"绿": 明细[0]["绿"]})["绿"] is True)
    判("⑦严格判据 1/5 绿必须红", J.严格_稳定绿(明细, 5)["绿"] is False)
    判("⑦严格判据 5/5 绿才绿", J.严格_稳定绿([{"绿": True}] * 5, 5)["绿"] is True)


def case8():
    旧行 = [{"ts": 1.0, "name": "有效按钮", "v": "上一轮-a"}]
    判("⑧旧判据 grep 旧行就绿", J.旧_日志有旧行(旧行, "有效按钮")["绿"] is True)
    判("⑧严格判据只认基线后的新 nonce：无新行则红",
       J.严格_差分新命中(1, lambda: 旧行, "本轮-x", wait=0.05, interval=0.01)["绿"] is False)
    新行 = 旧行 + [{"ts": 2.0, "name": "有效按钮", "v": "本轮-x"}]
    判("⑧严格判据看到本轮新行则绿",
       J.严格_差分新命中(1, lambda: 新行, "本轮-x", wait=0.05, interval=0.01)["绿"] is True)
    判("⑧旧行里的 nonce 不算（基线前）",
       J.严格_差分新命中(2, lambda: 新行, "本轮-x", wait=0.05, interval=0.01)["绿"] is False)


def main():
    for fn in (case1, case2, case3, case4, case5, case6, case7, case8):
        try:
            fn()
        except Exception as e:
            import traceback
            失败.append("%s 抛异常 %s: %s" % (fn.__name__, type(e).__name__, e))
            traceback.print_exc()
    print(json.dumps({"pass": 过, "total": 总, "fails": 失败}, ensure_ascii=False))
    return 0 if 过 == 总 else 1


if __name__ == "__main__":
    sys.exit(main())
