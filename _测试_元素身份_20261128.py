# -*- coding: utf-8 -*-
"""元素身份守卫（28.20）单测：第一次记录、同一位置复现、位置变了、容差边界、按窗口分开记。"""
import os, sys, json, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 轨迹

tmp = tempfile.mkdtemp(prefix="traj_")
轨迹.ELEM = os.path.join(tmp, "元素身份.json")
out = []


def case(name, fn):
    try:
        ok, why = fn()
    except Exception as e:
        ok, why = False, "异常：%s" % e
    out.append({"case": name, "pass": bool(ok), "why": why})


def c1():
    r = 轨迹.elem_note("窗A", "按钮", [0.1, 0.2, 0.05, 0.03])
    return (r["same"] is None and r.get("first") is True), json.dumps(r, ensure_ascii=False)


def c2():
    r = 轨迹.elem_note("窗A", "按钮", [0.1, 0.2, 0.05, 0.03])
    return (r["same"] is True and r["delta"] == 0.0), json.dumps(r, ensure_ascii=False)


def c3():
    r = 轨迹.elem_note("窗A", "按钮", [0.2, 0.2, 0.05, 0.03])
    return (r["same"] is False and r["delta"] > 0.05), json.dumps(r, ensure_ascii=False)


def c4():
    # 容差内（0.04）算同一个
    r = 轨迹.elem_note("窗A", "按钮", [0.2400, 0.2, 0.05, 0.03])
    return (r["same"] is True), json.dumps(r, ensure_ascii=False)


def c5():
    # 同样的名字、不同窗口 → 各记各的，不会拿别的窗口的指纹比
    r = 轨迹.elem_note("窗B", "按钮", [0.5, 0.5, 0.01, 0.01])
    return (r["same"] is None and r.get("first") is True), json.dumps(r, ensure_ascii=False)


def c6():
    # 窗口尺寸变化不改比例：同一控件在 800×600 与 1600×1200 里 rel 相同 → 认得出
    a = 轨迹.elem_note("窗C", "确定", [0.5, 0.9, 0.1, 0.05])
    b = 轨迹.elem_note("窗C", "确定", [0.5, 0.9, 0.1, 0.05])
    return (a["same"] is None and b["same"] is True), "两窗尺寸同比例"


def c7():
    r = 轨迹.elem_note("窗A", "按钮", [0.1])
    return (r["ok"] is False), json.dumps(r, ensure_ascii=False)


for nm, fn in [("首次记录", c1), ("同位置复现", c2), ("位置变了", c3), ("容差内算同", c4),
               ("不同窗口分开记", c5), ("同比例不同尺寸", c6), ("参数不全拒绝", c7)]:
    case(nm, fn)

shutil.rmtree(tmp, ignore_errors=True)
n = sum(1 for x in out if x["pass"])
print(json.dumps({"pass": n, "total": len(out), "cases": out}, ensure_ascii=False))
sys.exit(0 if n == len(out) else 1)
