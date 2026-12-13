"""指标文本形状自检（2026-12-14，债 observability-handrolled-prometheus）。

只检「Prometheus 会不会静默丢掉这一行」：每条样本有 HELP 与 TYPE、TYPE 合法、HELP 名与 TYPE 名一致、
没有孤儿声明。刻意不检语义（单位、单调性）。

跑法：python 测试_指标形状.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 指标 as M

fails = []


def 判(name, cond, why=""):
    if cond:
        print("  PASS %s" % name)
    else:
        print("  FAIL %s  %s" % (name, why))
        fails.append(name)


print("[1] 真 render 的形状")
r = M.check_prom_shape(M.render({}))
判("1.1 形状全绿", r["ok"], "no_help=%s no_type=%s orphan=%s bad=%s" % (
    r["no_help"][:4], r["no_type"][:4], r["orphan"][:4], r["bad_type"]))
判("1.2 样本数 > 400", r["samples"] > 400, r["samples"])
判("1.3 HELP 与 TYPE 条数相等", r["help"] == r["type"], (r["help"], r["type"]))

print("[2] 坏样本必须被抓住")
bad = "\n".join([
    "# HELP spine_a 甲",
    "spine_a 1",
    "# TYPE spine_b gauge",
    "spine_b 2",
    "# TYPE spine_c badtype",
    "# HELP spine_c 丙",
    "spine_c 3",
])
rb = M.check_prom_shape(bad)
判("2.1 整体判坏", rb["ok"] is False)
判("2.2 抓到无 TYPE 的 spine_a", rb["no_type"] == ["spine_a"], rb["no_type"])
判("2.3 抓到无 HELP 的 spine_b", rb["no_help"] == ["spine_b"], rb["no_help"])
判("2.4 抓到非法类型", rb["bad_type"] == ["spine_c=badtype"], rb["bad_type"])

print("[3] _m 三行格式")
L = []
M._m(L, "spine_x_total", "counter", "测试计数", 5)
M._m(L, "spine_y", "gauge", "测试量表", 1.5, labels={"a": "b"})
判("3.1 六行（两条各三行）", len(L) == 6, L)
判("3.2 HELP 行", L[0] == "# HELP spine_x_total 测试计数", L[0])
判("3.3 TYPE 行", L[1] == "# TYPE spine_x_total counter", L[1])
判("3.4 值行整数化", L[2] == "spine_x_total 5", L[2])
判("3.5 带标签的样本名", L[5] == 'spine_y{a="b"} 1.5', L[5])

print("[4] _m 拒绝未知类型")
try:
    M._m([], "spine_z", "histogramm", "拼错", 1)
    判("4.1 未知类型应 raise", False, "没抛")
except ValueError:
    判("4.1 未知类型 raise", True)

print("[5] 自产文本必须自洽")
L2 = []
M._m(L2, "spine_k_total", "counter", "自检", 3)
判("5.1 _m 产出能过 check_prom_shape", M.check_prom_shape("\n".join(L2))["ok"] is True)

print("")
if fails:
    print("失败 %d 条：%s" % (len(fails), fails))
    sys.exit(1)
print("全部通过")
