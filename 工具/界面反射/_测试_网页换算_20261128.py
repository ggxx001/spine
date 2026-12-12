# -*- coding: utf-8 -*-
"""网页 CSS↔物理换算的单测（2026-11-28 修 Edge 缩放/无渲染子窗）。

真实窗口用现在开着的测试页（Edge，9333）；缩放场景用「把 innerWidth 缩小 1.25 倍」模拟浏览器
放大 125%（物理内容区不变、CSS 视口变小），验证按客户区反推的比例与屏幕矩形。
用法：python _测试_网页换算_20261128.py [窗口标题片段] [端口]
"""
import importlib.util as il
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = il.spec_from_file_location("spine_target", os.path.join(HERE, "目标.py"))
T = il.module_from_spec(spec)
spec.loader.exec_module(T)

frag = sys.argv[1] if len(sys.argv) > 1 else "网页点击测试页"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 9333

win, err = T.pick_window(frag)
if not win:
    # 2026-11-28.54：这条测试需要 Edge 测试页；窗口不在＝环境没准备好，按 SKIP 退 0，不冤枉产品。
    print("SKIP 需要 Edge 测试页（%s），当前找不到窗口: %s" % (frag, err))
    sys.exit(0)

_r = (win.get("rect") or [0, 0, 0, 0])
if _r[0] <= -30000 or _r[1] <= -30000:
    print("SKIP Edge 测试页被最小化（rect=%r），先把它恢复再跑" % (_r,))
    sys.exit(0)

pages = [p for p in json.load(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=5))
         if p.get("type") == "page"]
hit = [p for p in pages if frag.split()[0] in (p.get("title") or "")] or pages
c = T._cdp_mod().CDP(hit[0]["webSocketDebuggerUrl"], timeout=5)
real = c.eval("({iw:innerWidth,ih:innerHeight,dpr:devicePixelRatio})")

fails = []


def chk(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("  " + detail if detail else ""))
    if not cond:
        fails.append(name)


# ① 真实尺寸：视口算得出来、匹配层是实测路径、按钮屏幕矩形对得上 296,770（CSS 180,420 ×1.5 + 视口 26,140）
d1 = {}
vp1 = T._web_viewport(win, real["iw"], real["ih"], real["dpr"], d1)
chk("真实：视口不空", vp1 is not None, json.dumps(d1, ensure_ascii=False)[:180])
if vp1:
    sc1 = getattr(vp1, "scale", (real["dpr"], real["dpr"])) or (real["dpr"], real["dpr"])
    exp1 = [round(vp1[0] + 180 * sc1[0]), round(vp1[1] + 420 * sc1[1]),
            round(260 * sc1[0]), round(90 * sc1[1])]
    r1 = T._web_screen_rect([180, 420, 260, 90], vp1, real["dpr"])
    chk("真实：按钮屏幕矩形=视口+CSS×scale", all(abs(a - b) <= 2 for a, b in zip(r1, exp1)),
        "%s vs %s" % (r1, exp1))
    chk("真实：比例≈1.5", abs(float(sc1[0]) - 1.5) < 0.02, str(getattr(vp1, "scale", None)))

# ② 模拟 125% 缩放：CSS 视口缩小，物理内容区不变 → 反推比例应 ≈1.875，且视口仍在客户区里
zw = real["iw"] / 1.25
zh = real["ih"] / 1.25
d2 = {}
vp2 = T._web_viewport(win, zw, zh, real["dpr"], d2)
chk("缩放：视口不空", vp2 is not None, json.dumps(d2, ensure_ascii=False)[:180])
if vp2:
    k = float(getattr(vp2, "scale", (0, 0))[0])
    chk("缩放：比例≈1.875（dpr×1.25）", abs(k - real["dpr"] * 1.25) < 0.03, "k=%.4f" % k)
    r2 = T._web_screen_rect([180, 420, 260, 90], vp2, real["dpr"])
    # 缩放后同一 CSS 元素的物理位置 = 视口原点 + CSS×k；至少要在窗口里、且宽高随之放大 1.25 倍
    inside = T._box_inside_window(r2, win["rect"])
    chk("缩放：换算框在窗口内", bool(inside), str(r2))
    chk("缩放：框宽≈260×1.875", abs(r2[2] - round(260 * k)) <= 2, str(r2))

# ③ 普通 list（没有 scale）仍按 dpr 走，别把老路径改坏
r3 = T._web_screen_rect([10, 10, 10, 10], [100, 200, 300, 400], 2)
chk("兜底：普通 list 按 dpr", r3 == [120, 220, 20, 20], str(r3))

total = 4 + (2 if vp1 else 0) + (3 if vp2 else 0)
print("\n%d/%d PASS" % (total - len(fails), total))
sys.exit(0 if not fails else 1)
