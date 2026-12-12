# -*- coding: utf-8 -*-
"""恢复跨步单测（2026-11-28）：用假 run_once，验 drive 的重试/放弃判定。

真机验证在交接文档里另记（序列 --dry 跑一段必失败步骤）；这里只测判定层，
因为判定层的 bug 不会在真机上自己冒出来——它只会让整串少跑或多跑一步。
"""
import json
import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")
import 恢复  # noqa: E402


def kind_of(st):
    return list(st.keys())[0]


def make_runner(behav):
    """behav: {绝对步号: [ev, ev, ...]}；ev 是 dict（失败）或 "ok"。每跑一次消耗一个。"""
    def run_once(slice_, base, tr):
        out = []
        for k, st in enumerate(slice_, 1):
            a = base + k
            q = behav.setdefault(a, ["ok"])
            ev = q.pop(0) if len(q) > 1 else q[0]
            if ev == "ok":
                if tr is not None:
                    tr.on_success()
                out.append({"step": a, "kind": kind_of(st), "ok": True, "ms": 1})
            else:
                out.append({"step": a, "kind": kind_of(st), "ok": False, "ms": 1,
                            "why": ev.get("why", ""), "effect": ev.get("effect")})
                return out, a
        return out, 0
    return run_once


def main():
    out = []

    # 1) 只读失败一次 → 自动重试后成功（恢复真的接进循环了）
    b = {1: [{"why": "没定位到 模板"}, "ok"]}
    res, failed, tr = 恢复.drive(make_runner(b), [{"find": "按钮"}])
    # 2026-11-28.11：drive 现在按步号去重（回放会重跑同一步），所以一步的成败只留一行
    out.append({"case": "只读失败→重试→成功", "pass": failed == 0 and len(res) == 1 and res[-1]["ok"]})

    # 2) 写操作失败 1 次 → 再试 1 次仍失败 → 停（她 11-28 口径：写最多重试 1 次）
    b = {1: [{"why": "点了但没变", "effect": "none"}] * 2}
    res, failed, tr = 恢复.drive(make_runner(b), [{"click": "保存"}])
    rec = res[-1].get("recovery") or {}
    out.append({"case": "写操作重试 1 次后停", "pass": failed == 1 and len(res) == 1
                and rec.get("retries") == 1 and rec.get("auto_retry") == 1
                and rec.get("cls") == 恢复.NO_EFFECT, "rec": rec})

    # 3) 连续 3 次失败 → 放弃（只读的 auto_retry=2，第 3 次撞上连续上限）
    b = {1: [{"why": "没有变化", "effect": "none"}] * 5}
    res, failed, tr = 恢复.drive(make_runner(b), [{"verify": "界面"}])
    rec = res[-1].get("recovery") or {}
    out.append({"case": "连续 3 次失败放弃", "pass": failed == 1 and "连续" in (rec.get("reason") or ""),
                "reason": rec.get("reason")})

    # 4) 同一目标定位失败 2 次 → 立刻放弃（即使策略还想再试）
    b = {1: [{"why": "没定位到 模板"}, {"why": "没定位到 模板"}]}
    res, failed, tr = 恢复.drive(make_runner(b), [{"find": "确定按钮"}])
    rec = res[-1].get("recovery") or {}
    out.append({"case": "同目标 2 次放弃", "pass": failed == 1 and "同一目标" in (rec.get("reason") or ""),
                "reason": rec.get("reason")})

    # 5) 危险词 → 0 次重试、human_required
    b = {1: [{"why": "没定位到 模板"}] * 3}
    res, failed, tr = 恢复.drive(make_runner(b), [{"click": "发布按钮"}])
    rec = res[-1].get("recovery") or {}
    out.append({"case": "发布类 0 次重试交人", "pass": failed == 1 and len(res) == 1
                and rec.get("human_required") is True and rec.get("auto_retry") == 0, "rec": rec})

    # 6) 回执三件套齐全（reason/next/evidence_path）
    b = {1: [{"why": "没定位到 模板"}] * 3}
    res, failed, tr = 恢复.drive(make_runner(b), [{"find": "x"}])
    rec = res[-1].get("recovery") or {}
    out.append({"case": "回执含 reason/next/evidence_path", "pass": bool(rec.get("reason")) and bool(rec.get("next"))
                and "evidence_path" in rec, "rec": rec})

    n_pass = sum(1 for x in out if x["pass"])
    print(json.dumps({"contract": 恢复.RECOVERY_CONTRACT, "pass": n_pass, "total": len(out), "cases": out},
                     ensure_ascii=False, indent=1))
    return 0 if n_pass == len(out) else 1


if __name__ == "__main__":
    sys.exit(main())
