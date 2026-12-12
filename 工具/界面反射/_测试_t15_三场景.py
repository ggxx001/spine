# -*- coding: utf-8 -*-
"""t15 三场景对照：同一现场，旧版（20 点网格 + WindowFromPoint）vs 新版（变化像素问归属）。

场景：① clean 干净  ② small 24×24 小浮层躲进旧网格格点之间  ③ hud WS_EX_TRANSPARENT 分层窗
每场景跑两次点击（旧版、新版），隔着 7.2s 避开 6s 重复闸。
"""
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "脊髓统.py.bak-t15-20261202-011404")
NEW = os.path.join(HERE, "脊髓统.py")
FLOAT = os.path.join(HERE, "_浮层_t15.py")
TARGET_PS1 = os.path.join(HERE, "_测试_t15_靶.ps1")
OUT = r"D:\嘎嘎大鱼\_tmp"
os.makedirs(OUT, exist_ok=True)


def rect_of(title):
    hit = []

    def _cb(h, _l):
        if not u.IsWindowVisible(ctypes.c_void_p(int(h))):
            return True
        b = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(ctypes.c_void_p(int(h)), b, 200)
        if b.value == title:
            r = wintypes.RECT()
            u.GetWindowRect(ctypes.c_void_p(int(h)), ctypes.byref(r))
            hit.append((int(h), [r.left, r.top, r.right, r.bottom]))
        return True

    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows(P(_cb), 0)
    return hit[0] if hit else (0, None)


def ensure_target():
    h, r = rect_of("T15靶")
    if h:
        return h, r
    subprocess.Popen(["pwsh", "-NoProfile", "-File", TARGET_PS1],
                     creationflags=0x00000008)
    for _ in range(80):
        time.sleep(0.25)
        h, r = rect_of("T15靶")
        if h:
            return h, r
    return 0, None


FLOATERS = []


def kill_floaters():
    global FLOATERS
    for pr in FLOATERS:
        try:
            pr.terminate()
        except Exception:
            pass
    FLOATERS = []
    time.sleep(0.2)


def start_floater(x, y, w, h, transparent=False):
    args = [sys.executable, "-X", "utf8", FLOAT, str(x), str(y), str(w), str(h)]
    if transparent:
        args.append("transparent")
    FLOATERS.append(subprocess.Popen(args, creationflags=0x00000008,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(0.9)


def run_click(script, cx, cy):
    t0 = time.time()
    p = subprocess.run([sys.executable, "-X", "utf8", script, "click",
                        "--window", "T15靶", "--x", str(cx), "--y", str(cy),
                        "--allow-repeat"],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    wall = int((time.time() - t0) * 1000)
    line = [l for l in p.stdout.splitlines() if l.strip().startswith("{")]
    d = json.loads(line[-1]) if line else {}
    keep = ("ok", "state", "changed", "pixel_changed", "pixel_changed_source",
            "pixel_area_trusted", "window_screen_trusted")
    out = {k: d.get(k) for k in keep}
    own = d.get("pixel_owners") or {}
    out["pixel_owners"] = {k: own.get(k) for k in
                           ("verdict", "trusted", "points", "foreign_pts", "hit_rate",
                            "sampling", "granularity_px", "foreign_sample", "why")}
    if d.get("pixel_changed_note"):
        out["note"] = d["pixel_changed_note"][:200]
    out["wall_ms"] = wall
    return out


def shot(tag, box):
    try:
        from PIL import ImageGrab
        im = ImageGrab.grab(bbox=tuple(box), all_screens=True)
        p = os.path.join(OUT, "t15_%s.png" % tag)
        im.save(p)
        return p
    except Exception as e:
        return "shot_fail: %s" % e


def main():
    h, r = ensure_target()
    if not h:
        print(json.dumps({"ok": False, "why": "靶窗没起来"}, ensure_ascii=False))
        return
    cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    box = (cx - 80, cy - 60, cx + 80, cy + 60)
    print("target hwnd=%s rect=%s click=(%d,%d) box=%s" % (h, r, cx, cy, list(box)), flush=True)

    res = {"target": {"hwnd": h, "rect": r, "click": [cx, cy], "box": list(box)},
           "scenes": {}}
    scenes = [
        ("clean", None),
        ("small", (cx - 32, cy - 12, 24, 24, False)),
        ("hud", (cx - 70, cy - 50, 90, 60, True)),
    ]
    for name, fl in scenes:
        kill_floaters()
        time.sleep(0.4)
        if fl:
            start_floater(*fl)
        time.sleep(0.6)
        old = run_click(OLD, cx, cy)
        time.sleep(1.8)
        new = run_click(NEW, cx, cy)
        time.sleep(0.9)
        sp = shot(name, box)
        # 另外，直接问旧判据（20 点网格）对这个现场的结论——回执会被折叠表过滤，
        # 这里直接调函数，避免「回执里没有就当没说过」。
        try:
            import subprocess as _sp2
            _o = _sp2.run([sys.executable, "-X", "utf8",
                           os.path.join(HERE, "_测试_t15_旧判据.py"),
                           str(h), str(box[0]), str(box[1]), str(box[2]), str(box[3])],
                          capture_output=True, text=True, encoding="utf-8", errors="ignore")
            _old_trust = json.loads([l for l in _o.stdout.splitlines() if l.startswith("{")][-1])
        except Exception as _e:
            _old_trust = {"error": str(_e)[:120]}
        res["scenes"][name] = {"floater": fl, "old": old, "new": new, "shot": sp,
                               "old_grid_verdict": _old_trust}
        print("== %s\n  OLD %s\n  NEW %s" % (name,
                                            json.dumps(old, ensure_ascii=False),
                                            json.dumps(new, ensure_ascii=False)), flush=True)
        time.sleep(1.6)
    kill_floaters()
    p = os.path.join(OUT, "t15_三场景.json")
    json.dump(res, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved", p)


main()
