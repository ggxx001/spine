# -*- coding: utf-8 -*-
"""三套皮肤真机取图：把皮肤画在**她真实在用的窗口**上，逐套上屏一次并截图。

用法：
  python 测_皮肤预览.py --title 设置 --out 运行\\hud\\皮肤预览

纪律：
* 不常驻、不注入事件、不动键鼠；每套只上屏 dwell 秒，随即整窗销毁。
* 截图取「目标可见矩形 + PAD」，是屏幕上真实合成后的画面（不是离屏渲染）。
* 收尾必核对：可见 GagaHudFrame 窗数必须归 0，否则退出码 2。
"""
import argparse
import ctypes
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hud_frame as HF          # noqa: E402
import hud_皮肤 as SK           # noqa: E402

from PIL import ImageGrab       # noqa: E402

PAD = 18
_EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


def hud_windows():
    """当前可见的 GagaHudFrame 顶层窗数（收尾核对用）。"""
    hits = []

    def cb(hwnd, lp):
        if not HF.user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return True
        buf = ctypes.create_unicode_buffer(64)
        HF.user32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 64)
        if buf.value == "GagaHudFrame":
            hits.append(int(hwnd))
        return True

    HF.user32.EnumWindows(_EnumProc(cb), 0)
    return hits


def rect_of(hwnd):
    r = HF.visible_rect(hwnd)
    if isinstance(r, (tuple, list)) and len(r) == 4:
        return tuple(int(v) for v in r)
    rc = HF.RECT()
    HF.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rc))
    return (rc.left, rc.top, rc.right, rc.bottom)


def g_from(dib):
    g = ctypes.c_void_p()
    if HF.gp().GdipCreateFromHDC(ctypes.c_void_p(dib.hdc), ctypes.byref(g)) != 0 or not g.value:
        raise RuntimeError("GdipCreateFromHDC failed")
    HF.gp().GdipSetSmoothingMode(g, 4)
    HF.gp().GdipSetTextRenderingHint(g, 3)
    HF.gp().GdipSetPixelOffsetMode(g, 3)
    return g


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True, help="目标窗口标题片段（她真实在用的窗）")
    ap.add_argument("--out", default=os.path.join(HF.RUNHUD, "皮肤预览"))
    ap.add_argument("--skins", default="abc")
    ap.add_argument("--state", default="scan", choices=("scan", "ok", "err", "unknown"))
    ap.add_argument("--verb", default="click")
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--total", type=int, default=5)
    ap.add_argument("--ms", type=float, default=118.0)
    ap.add_argument("--dwell", type=float, default=0.6)
    ap.add_argument("--anim", type=int, default=1, help="首套皮肤抓几帧做 GIF（>1 生效）")
    ap.add_argument("--dt", type=float, default=0.08, help="动画帧间隔秒")
    a = ap.parse_args(argv)

    hwnd = HF.find_window(a.title)
    if not hwnd:
        print("找不到窗口：%s" % a.title)
        return 1
    x0, y0, x1, y1 = rect_of(hwnd)
    w, h = max(60, x1 - x0), max(60, y1 - y0)
    title = HF.window_title(hwnd) or a.title
    os.makedirs(a.out, exist_ok=True)
    info = {"verb": a.verb, "title": title, "step": a.step, "total": a.total, "ms": a.ms}

    win = HF.LayeredWindow(x0 - PAD, y0 - PAD, w + 2 * PAD, h + 2 * PAD)
    my_hwnd = int(win.hwnd or 0)
    before = set(hud_windows()) - {my_hwnd}      # 生产进程可能本来就有一层在屏上，先扣掉
    saved = []
    frames = []
    try:
        for s in a.skins:
            n = a.anim if (a.anim > 1 and s == a.skins[0]) else 1
            t0 = time.time()
            for i in range(n):
                win.dib.clear()
                g = g_from(win.dib)
                SK.draw(g, s, (float(PAD), float(PAD), float(w - 1), float(h - 1)),
                        info, a.state, t0 + i * a.dt)
                HF.gp().GdipDeleteGraphics(g)
                win.present()
                HF.pump()
                time.sleep(a.dwell if n == 1 else a.dt)
                box = (x0 - PAD, y0 - PAD, x1 + PAD, y1 + PAD)
                im = ImageGrab.grab(bbox=box, all_screens=True)
                if n > 1:
                    frames.append(im)
                else:
                    p = os.path.join(a.out, "皮肤%s_%s.png" % (s.upper(), time.strftime("%H%M%S")))
                    im.save(p)
                    saved.append(p)
            if frames:
                p = os.path.join(a.out, "皮肤%s_流动_%s.gif" % (s.upper(), time.strftime("%H%M%S")))
                frames[0].save(p, save_all=True, append_images=frames[1:],
                               duration=int(a.dt * 1000), loop=0, optimize=True)
                saved.append(p)
                # 再留一张静帧，方便直接看单帧细节
                p2 = os.path.join(a.out, "皮肤%s_静帧_%s.png" % (s.upper(), time.strftime("%H%M%S")))
                frames[len(frames) // 3].save(p2)
                saved.append(p2)
    finally:
        win.destroy()
        HF.pump()

    left = set(hud_windows()) - before
    time.sleep(0.15)
    left = set(hud_windows()) - before
    alive = bool(my_hwnd) and bool(HF.user32.IsWindow(ctypes.c_void_p(my_hwnd)))
    print("target=%r rect=%r" % (title, (x0, y0, x1, y1)))
    for p in saved:
        print("saved " + p)
    print("leftover_hud_windows=%d self_hwnd_alive=%d" % (len(left), 1 if alive else 0))
    return 0 if (not left and not alive) else 2


if __name__ == "__main__":
    sys.exit(main())
