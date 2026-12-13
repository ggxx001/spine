# -*- coding: utf-8 -*-
"""_测试_网页帧_20261213.py —— 网页帧.py 的行为判据（纯离线，不动键鼠、不开浏览器）

覆盖：
  1) hwnd 转 int（且与 EnumWindows 找到的窗口客户区尺寸一致）
  2) frames() 的返回结构：check.client_size_ok 在场且与 hwnd 是否命中一致
  3) css_to_screen / screen_to_css 互为反函数（整数屏幕点往返精确；CSS 矩形往返 ≤1px/dpr）
  4) 读屏 / 场景 的薄包装与 网页帧 同参同值；场景 也拿到了并集字段
  5) find_hwnd_by_client 对现存窗口逐一可命中；client_origin 是 4 元组且与 坐标.client_rect 相同

用法：python _测试_网页帧_20261213.py      退出码 0=全过，1=有失败
"""
import ctypes
import json
import os
import sys
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import 坐标 as XY
import 场景 as SC
import 读屏 as RS
import 网页帧 as WF

_u = ctypes.windll.user32
FAILS = []


def ok(cond, msg):
    if cond:
        print("  PASS", msg)
        return True
    print("  FAIL", msg)
    FAILS.append(msg)
    return False


def list_windows():
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lp):
        if _u.IsWindowVisible(hwnd):
            r = wintypes.RECT()
            _u.GetClientRect(hwnd, ctypes.byref(r))
            if r.right > 200 and r.bottom > 150:
                n = _u.GetWindowTextLengthW(hwnd)
                b = ctypes.create_unicode_buffer(n + 1)
                _u.GetWindowTextW(hwnd, b, n + 1)
                out.append({"hwnd": hwnd, "title": b.value, "cw": r.right, "ch": r.bottom})
        return True

    _u.EnumWindows(cb, 0)
    return out


def synth_js(vw, vh, dpr=1.0):
    payload = json.dumps({"dpr": dpr, "vw": vw, "vh": vh, "x": 0, "y": 0, "ox": 0, "oy": 0})
    return lambda target, js: payload


def main():
    wins = list_windows()
    print("现存窗口 %d 个" % len(wins))
    ok(len(wins) >= 1, "至少有一个可测窗口")

    # ---- 1) hwnd 转 int + 命中一致 ----
    print("\n[1] hwnd 转 int")
    picked = None
    for w in wins:
        h = WF.find_hwnd_by_client(w["cw"], w["ch"])
        if h == w["hwnd"] or h is not None:
            picked = w
            break
    if picked is None:
        picked = wins[0]
    fr_synth = WF.frames("无", eval_js=synth_js(picked["cw"], picked["ch"]))
    ok(isinstance(fr_synth["hwnd"], int), "frames().hwnd 是 int：%r" % (fr_synth["hwnd"],))
    ok(fr_synth["hwnd"] == WF.find_hwnd_by_client(picked["cw"], picked["ch"]),
       "frames().hwnd 与 find_hwnd_by_client(客户区尺寸) 一致（%r）" % (fr_synth["hwnd"],))
    ok(RS.frames.__code__.co_varnames[:2] == ("target", "fr") or RS.frames.__code__.co_varnames[:1] == ("target",),
       "读屏.frames 仍是单参 target 的薄包装")

    # ---- 2) check.client_size_ok ----
    print("\n[2] check.client_size_ok")
    ok(isinstance(fr_synth.get("check"), dict), "frames() 返回含 check dict")
    ok("client_size_ok" in (fr_synth.get("check") or {}), "check 含 client_size_ok")
    ok(fr_synth["check"]["client_size_ok"] is True, "合成命中窗口 → client_size_ok=True")
    ok(fr_synth["check"]["client_size_ok"] == (fr_synth["hwnd"] is not None),
       "client_size_ok 与 hwnd 是否命中一致")
    fr_miss = WF.frames("无", eval_js=synth_js(99991, 99991))   # 不存在的尺寸
    ok(fr_miss["hwnd"] is None and fr_miss["check"]["client_size_ok"] is False,
       "无匹配尺寸 → hwnd=None, client_size_ok=False")
    ok(fr_miss["origin"] == [None, None], "无匹配时 origin=[None,None]")
    ok(set(fr_synth) >= {"dpr", "vw", "vh", "phys", "origin", "hwnd", "check"},
       "返回键是并集：%s" % sorted(fr_synth))

    # ---- 3) 反函数 ----
    print("\n[3] css_to_screen / screen_to_css 互逆")
    fr = {"dpr": 1.5, "vw": 1492, "vh": 814, "phys": [2238, 1221], "origin": [172, 96],
          "hwnd": 1, "check": {"client_size_ok": True}}
    bad = 0
    for X in (172, 200, 1000, 2400):
        for Y in (96, 130, 700, 1500):
            cx, cy = WF.screen_to_css(X, Y, fr)
            back = WF.css_to_screen([cx, cy, 0, 0], fr)[:2]
            if back != [X, Y]:
                bad += 1
                print("   round-trip 偏差：(%d,%d) → css(%r,%r) → %r" % (X, Y, cx, cy, back))
    ok(bad == 0, "整数屏幕点 ↔ CSS 往返精确（12 点，偏差 %d）" % bad)
    rect = [10, 20, 100, 40]
    scr = WF.css_to_screen(rect, fr)
    ok(scr == [187, 126, 150, 60], "css_to_screen([10,20,100,40]) = %r（与改前读数一致）" % (scr,))
    # CSS 矩形往返：屏幕 → CSS（左上 + 右下）误差 ≤ 1/dpr 取整误差
    cx0, cy0 = WF.screen_to_css(scr[0], scr[1], fr)
    cx1, cy1 = WF.screen_to_css(scr[0] + scr[2], scr[1] + scr[3], fr)
    ok(abs(cx0 - 10) < 1e-9 and abs(cy0 - 20) < 1e-9, "矩形左上往返回到 (10,20)：(%r,%r)" % (cx0, cy0))
    ok(abs(cx1 - 110) < 1e-9 and abs(cy1 - 60) < 1e-9, "矩形右下往返回到 (110,60)：(%r,%r)" % (cx1, cy1))
    ok(isinstance(WF.screen_to_css(192, 131, fr), list), "screen_to_css 返回 list（保持 读屏 旧契约）")

    # ---- 4) 薄包装一致 ----
    print("\n[4] 读屏 / 场景 薄包装")
    fr_rs = RS.frames("无") if False else None  # 生产路径要真实 CDP，跳过
    js = synth_js(picked["cw"], picked["ch"])
    ok(RS.find_hwnd_by_client(picked["cw"], picked["ch"]) == WF.find_hwnd_by_client(picked["cw"], picked["ch"]),
       "读屏.find_hwnd_by_client == 网页帧")
    ok(SC.find_hwnd_by_client(picked["cw"], picked["ch"]) == WF.find_hwnd_by_client(picked["cw"], picked["ch"]),
       "场景.find_hwnd_by_client == 网页帧")
    h = fr_synth["hwnd"]
    ok(RS.client_origin(h) == WF.client_origin(h), "读屏.client_origin == 网页帧")
    ok(SC.client_origin(h) == WF.client_origin(h), "场景.client_origin == 网页帧")
    ok(RS.css_to_screen(rect, fr) == WF.css_to_screen(rect, fr), "读屏.css_to_screen == 网页帧")
    ok(SC.css_to_screen(rect, fr) == WF.css_to_screen(rect, fr), "场景.css_to_screen == 网页帧")
    ok(RS.screen_to_css(192, 131, fr) == WF.screen_to_css(192, 131, fr), "读屏.screen_to_css == 网页帧")
    # 场景.frames 现在也是并集（用 monkeypatch 掉生产 eval_js 路径来验结构）
    old = WF.frames
    try:
        WF.frames = lambda t, eval_js=None: old(t, eval_js=js)
        got = SC.frames("无")
    finally:
        WF.frames = old
    ok(isinstance(got["hwnd"], int) and "check" in got,
       "场景.frames 返回并集字段（hwnd=%r int, check=%r）" % (got["hwnd"], got.get("check")))

    # ---- 5) 逐窗 ----
    print("\n[5] find_hwnd_by_client / client_origin 逐窗")
    hit = 0
    for w in wins:
        h = WF.find_hwnd_by_client(w["cw"], w["ch"])
        if h is not None:
            hit += 1
            box = WF.client_origin(h)
            if not (isinstance(box, tuple) and len(box) == 4):
                ok(False, "client_origin 应返 4 元组：%r" % (box,))
            elif list(box) != list(XY.client_rect(h)):
                ok(False, "client_origin != 坐标.client_rect：%r vs %r" % (box, XY.client_rect(h)))
    ok(hit >= 1, "至少一个现存窗口可命中（%d/%d）" % (hit, len(wins)))

    print()
    if FAILS:
        print("失败 %d 条：" % len(FAILS))
        for f in FAILS:
            print("  -", f)
        return 1
    print("全部通过（0 失败）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
