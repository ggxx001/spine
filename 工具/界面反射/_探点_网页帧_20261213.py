# -*- coding: utf-8 -*-
"""_探点_网页帧_20261213.py —— 网页帧五件（find_hwnd_by_client / client_origin / frames /
css_to_screen / screen_to_css）改前改后逐字段读数。

不点键鼠、不开窗口、不连服务：只 EnumWindows 读现有窗口 + 一次 CDP Runtime.evaluate（只读）。
  python _探点_网页帧_20261213.py --tag 改前
产物：_探点_网页帧_<tag>.json（同目录），供 _对照_网页帧_20261213.py 逐字段比对。
"""
import argparse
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
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

_user32 = ctypes.windll.user32

PREFER = ("资源管理器", "记事本", "DeepSeek", "Edge", "Chrome", "Visual Studio Code", "Cursor", "PowerShell")


def enum_windows():
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lp):
        try:
            if not _user32.IsWindowVisible(hwnd):
                return True
            n = int(_user32.GetWindowTextLengthW(hwnd))
            buf = ctypes.create_unicode_buffer(n + 1)
            _user32.GetWindowTextW(hwnd, buf, n + 1)
            r = wintypes.RECT()
            _user32.GetClientRect(hwnd, ctypes.byref(r))
            cw, ch = int(r.right), int(r.bottom)
            if cw >= 200 and ch >= 150:
                out.append({"hwnd": int(hwnd), "title": buf.value, "cw": cw, "ch": ch})
        except Exception:
            pass
        return True

    _user32.EnumWindows(cb, 0)
    return out


def pick(wins, limit=6):
    """去重（同客户区尺寸只留第一条），优先标题里带常见程序名的。"""
    seen, picked = set(), []
    for w in sorted(wins, key=lambda w: (0 if any(k in w["title"] for k in PREFER) else 1, w["hwnd"])):
        key = (w["cw"], w["ch"])
        if key in seen:
            continue
        seen.add(key)
        picked.append(w)
        if len(picked) >= limit:
            break
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    import 读屏 as RD
    import 场景 as SC
    try:
        import 坐标 as XY
    except Exception:
        XY = None
    try:
        import 网页帧 as WF
    except Exception:
        WF = None
    import 元素 as ELEM

    rec = {"tag": args.tag, "cases": [], "modules": {}, "windows": []}

    def add(cid, mod, fn, inp, out, err=None):
        rec["cases"].append({"id": cid, "mod": mod, "fn": fn, "in": inp, "out": out, "err": err})

    def call(cid, mod, fn, inp, f, *a, **kw):
        try:
            v = f(*a, **kw)
            add(cid, mod, fn, inp, v)
            return v
        except Exception as e:
            add(cid, mod, fn, inp, None, "%s: %s" % (type(e).__name__, str(e)[:200]))
            return None

    wins = enum_windows()
    rec["windows"] = wins
    picked = pick(wins)
    rec["modules"]["读屏.frames_has_check"] = None  # 由下面真实读数填
    for w in picked:
        add("find:%d" % w["hwnd"], "读屏", "find_hwnd_by_client", [w["cw"], w["ch"]],
            call("find:%d" % w["hwnd"], "读屏", "find_hwnd_by_client", [w["cw"], w["ch"]],
                 RD.find_hwnd_by_client, w["cw"], w["ch"]))
        add("origin:%d" % w["hwnd"], "读屏", "client_origin", [w["hwnd"]],
            call("origin:%d" % w["hwnd"], "读屏", "client_origin", [w["hwnd"]],
                 RD.client_origin, w["hwnd"]))
        add("origin:%d" % w["hwnd"], "场景", "client_origin", [w["hwnd"]],
            call("origin:%d" % w["hwnd"], "场景", "client_origin", [w["hwnd"]],
                 SC.client_origin, w["hwnd"]))
        if XY is not None:
            add("xy_origin:%d" % w["hwnd"], "坐标", "client_origin", [w["hwnd"]],
                call("xy_origin:%d" % w["hwnd"], "坐标", "client_origin", [w["hwnd"]],
                     XY.client_origin, w["hwnd"]))
            add("xy_rect:%d" % w["hwnd"], "坐标", "client_rect", [w["hwnd"]],
                call("xy_rect:%d" % w["hwnd"], "坐标", "client_rect", [w["hwnd"]],
                     XY.client_rect, w["hwnd"]))

    # ---- 真实 CDP 路径（9223 的页面；只 evaluate 一个只读表达式）
    target = None
    try:
        target = ELEM.match_target(None)
    except Exception as e:
        rec["cdp_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    rec["cdp_target"] = {"title": target.get("title"), "url": target.get("url")} if target else None
    fr_real = None
    if target:
        for mod, fn in (("读屏", RD.frames), ("场景", SC.frames)):
            fr = call("frames_real", mod, "frames", "<cdp:%s>" % target.get("title"), fn, target)
            if mod == "读屏":
                fr_real = fr
        if fr_real:
            css = call("css_real", "读屏", "css_to_screen", [[10, 20, 100, 40], "fr_real"],
                       RD.css_to_screen, [10, 20, 100, 40], fr_real)
            if css:
                call("back_real", "读屏", "screen_to_css",
                     [[css[0] + 5, css[1] + 5], "fr_real"], RD.screen_to_css,
                     css[0] + 5, css[1] + 5, fr_real)
            if XY is not None:
                add("xy_css_real", "坐标", "css_to_screen", [[10, 20, 100, 40], "fr_real"],
                    XY.css_to_screen([10, 20, 100, 40], fr_real, fr_real["dpr"]))

    # ---- 合成视口：拿 picked[0] 的客户区尺寸当 CSS 视口（dpr=1.0），
    #      这样 pw,ph 正好等于该窗客户区，find_hwnd_by_client 必然命中它自己那条尺寸。
    patched = []
    if picked:
        w0 = picked[0]
        fake = json.dumps({"dpr": 1.0, "vw": w0["cw"], "vh": w0["ch"],
                           "x": 0, "y": 0, "ox": 0, "oy": 0})
        orig = ELEM.eval_js
        ELEM.eval_js = lambda t, js, timeout=20: fake
        patched.append("元素.eval_js")
        try:
            for mod, fn in (("读屏", RD.frames), ("场景", SC.frames)):
                fr = call("frames_synth", mod, "frames", {"synthetic": [w0["cw"], w0["ch"]], "dpr": 1.0},
                          fn, None)
                if mod == "读屏" and fr:
                    css = call("css_synth", "读屏", "css_to_screen", [[10, 20, 100, 40], "fr_synth"],
                               RD.css_to_screen, [10, 20, 100, 40], fr)
                    if css:
                        call("back_synth", "读屏", "screen_to_css",
                             [[css[0], css[1]], "fr_synth"], RD.screen_to_css, css[0], css[1], fr)
        finally:
            ELEM.eval_js = orig
    rec["patched"] = patched

    # ---- 网页帧 直连（改前不存在 → 记 missing）
    if WF is not None:
        rec["modules"]["网页帧"] = "present"
        if picked:
            w0 = picked[0]
            call("wf_find", "网页帧", "find_hwnd_by_client", [w0["cw"], w0["ch"]],
                 WF.find_hwnd_by_client, w0["cw"], w0["ch"])
            call("wf_origin", "网页帧", "client_origin", [w0["hwnd"]], WF.client_origin, w0["hwnd"])
    else:
        rec["modules"]["网页帧"] = "missing"

    out = args.out or os.path.join(HERE, "_探点_网页帧_%s.json" % args.tag)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(json.dumps({"out": out, "cases": len(rec["cases"]),
                      "windows": len(wins), "cdp": bool(target),
                      "网页帧": rec["modules"].get("网页帧")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
