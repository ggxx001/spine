# -*- coding: utf-8 -*-
"""t23 验收：①两处 why 措辞原文 ②steps 两种形状统一口径 ③外部浮层压住变化区，尺寸闸改前/改后逐字段对照。

用法：python -X utf8 _测试_t23.py word|steps|foreign|all
"""
import ctypes
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
from importlib.machinery import SourceFileLoader

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32

HERE = os.path.dirname(os.path.abspath(__file__))
NEW = os.path.join(HERE, "脊髓统.py")
OLD = os.path.join(HERE, "脊髓统.py.bak-t21-20261202-0202")   # 尺寸闸之前
FLOAT = os.path.join(HERE, "_浮层_t15.py")
TARGET = os.path.join(HERE, "_测试_t23_靶.py")
OUT = os.path.join(HERE, "_tmp")
os.makedirs(OUT, exist_ok=True)
TOG = r"D:\嘎嘎大鱼\工具\_tmp\t23_toggle.txt"   # 必须和 _测试_t23_靶.py 里那条同一个文件


def load(path, name):
    loader = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# ───────────────────────── ① 措辞 ─────────────────────────
def _img(w, h, color=(10, 20, 30)):
    from PIL import Image
    return Image.new("RGB", (w, h), color)


def case_word():
    sys.argv = ["_test"]
    mod = load(NEW, "_spine_t23_word")
    res = {}

    # 1) 图比 rect 大（多半喂了整屏）
    a = _img(600, 400)
    b = _img(600, 400, (10, 20, 31))
    v = mod._pixel_area_verdict(a, b, (100, 100, 340, 260), 1)
    res["bigger"] = {k: v.get(k) for k in ("verdict", "trusted", "note", "why",
                                           "image_size", "rect_size")}

    # 2) 横竖比例差 ≈8.12%（搜一对尺寸，别拿整数百分比糊过去）
    rect_w, rect_h = 240, 160
    pick = None
    for iw in range(120, rect_w + 1):
        for ih in range(80, rect_h + 1):
            sx, sy = rect_w / float(iw), rect_h / float(ih)
            err = abs(sx - sy) / max(sx, sy)
            if ("%.2f" % (err * 100.0)) == "8.12":
                pick = (iw, ih, err)
                break
        if pick:
            break
    iw, ih, err = pick if pick else (240, 147, 0.0812)
    a = _img(iw, ih)
    b = _img(iw, ih, (10, 20, 31))
    v = mod._pixel_area_verdict(a, b, (0, 0, rect_w, rect_h), 1)
    res["ratio"] = {k: v.get(k) for k in ("verdict", "trusted", "note", "why",
                                          "image_size", "rect_size")}
    res["ratio"]["_picked"] = [iw, ih, round(err * 100.0, 2)]

    # 3) 7.5% 仍该放行（别为改措辞把闸改死）—— 图里真画一块差，证明它走到了采样那一步
    a = _img(240, 148)
    b = _img(240, 148)
    b.paste((240, 240, 240), (40, 30, 160, 110))
    v = mod._pixel_area_verdict(a, b, (0, 0, 240, 160), 1)
    res["pass_7p5"] = {k: v.get(k) for k in ("verdict", "trusted", "scaled", "sampling")}

    # 4) 比例一致但放大超过 8 倍
    a = _img(24, 16)
    b = _img(24, 16, (10, 20, 31))
    v = mod._pixel_area_verdict(a, b, (0, 0, 240, 160), 1)
    res["zoom8"] = {k: v.get(k) for k in ("verdict", "trusted", "note", "why")}

    p = os.path.join(OUT, "t23_word.json")
    io.open(p, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    for k in ("bigger", "ratio", "pass_7p5", "zoom8"):
        print("== %s" % k)
        print(json.dumps(res[k], ensure_ascii=False))
    print("->", p)
    return res


# ───────────────────────── ② steps ─────────────────────────
def case_steps():
    sys.argv = ["_test"]
    mod = load(NEW, "_spine_t23_steps")
    res = {}

    def fold(d):
        raw = mod._fold_receipt(dict(d), "click")
        return json.loads(raw)

    big = "x" * 2000
    res["int"] = fold({"ok": True, "state": "ok", "steps": 3, "filler": big})
    res["list"] = fold({"ok": True, "state": "ok",
                        "steps": [{"do": "a", "ok": True}, {"do": "b", "ok": False}],
                        "filler": big})
    res["none"] = fold({"ok": True, "state": "ok", "filler": big})
    res["wrap_int"] = json.loads(mod._receipt_wrap(0, json.dumps({"ok": True, "steps": 3})))

    slim = {}
    for k in ("int", "list", "none"):
        slim[k] = {kk: res[k].get(kk) for kk in ("steps_omitted", "steps_kind",
                                                 "failed_steps", "ok", "state")}
    slim["wrap_int"] = {kk: res["wrap_int"].get(kk) for kk in ("ok", "steps", "steps_kind")}
    p = os.path.join(OUT, "t23_steps.json")
    io.open(p, "w", encoding="utf-8").write(json.dumps(slim, ensure_ascii=False, indent=1))
    print(json.dumps(slim, ensure_ascii=False, indent=1))
    print("->", p)
    return slim


# ───────────────────────── ③ 外部浮层压住变化区 ─────────────────────────
PROCS = []


def _kill():
    for pr in PROCS:
        try:
            pr.terminate()
        except Exception:
            pass
    PROCS[:] = []
    time.sleep(0.2)


def _rect_of(title):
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


def _root_of(h):
    return int(u.GetAncestor(ctypes.c_void_p(int(h)), 2) or 0)


def case_foreign():
    from PIL import ImageGrab
    _kill()
    io.open(TOG, "w", encoding="utf-8").write("0")
    PROCS.append(subprocess.Popen([sys.executable, "-X", "utf8", TARGET],
                                  creationflags=0x00000008,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    hwnd, r = 0, None
    for _ in range(60):
        time.sleep(0.25)
        hwnd, r = _rect_of("T23靶")
        if hwnd:
            break
    if not hwnd:
        print(json.dumps({"ok": False, "why": "靶窗没起来"}, ensure_ascii=False))
        return {}
    cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    box = [cx - 120, cy - 80, cx + 120, cy + 80]      # 240×160，与图同尺寸
    # 外部浮层（独立进程的 TkTopLevel，压在变化区里，但不盖落点中心）
    PROCS.append(subprocess.Popen([sys.executable, "-X", "utf8", FLOAT,
                                   str(cx + 10), str(cy + 5), "80", "50"],
                                  creationflags=0x00000008,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(1.1)
    io.open(TOG, "w", encoding="utf-8").write("1")
    time.sleep(0.55)
    imA = ImageGrab.grab(bbox=tuple(box), all_screens=True).convert("RGB")
    io.open(TOG, "w", encoding="utf-8").write("2")
    time.sleep(0.55)
    imB = ImageGrab.grab(bbox=tuple(box), all_screens=True).convert("RGB")
    pa = os.path.join(OUT, "t23_foreign_a.png")
    pb = os.path.join(OUT, "t23_foreign_b.png")
    imA.save(pa)
    imB.save(pb)

    root = _root_of(hwnd) or hwnd
    res = {"scene": {"target": hwnd, "target_root": root, "rect": box,
                     "images": [pa, pb], "overlay": [cx + 10, cy + 5, 80, 50],
                     "image_size": list(imA.size)}}
    for label, path, name in (("old", OLD, "_old_t23"), ("new", NEW, "_new_t23")):
        try:
            mod = load(path, name)
            v = mod._pixel_area_verdict(imA, imB, box, root)
            res[label] = {k: v.get(k) for k in
                          ("verdict", "trusted", "points", "foreign_pts", "hit_rate",
                           "target_child_pts", "truncated", "granularity_px", "why")}
            res[label]["owners"] = (v.get("owners") or [])[:4]
        except Exception as e:
            res[label] = {"error": str(e)[:200]}
    res["same"] = {}
    for k in ("verdict", "trusted", "points", "foreign_pts", "hit_rate", "owners"):
        res["same"][k] = (json.dumps(res["old"].get(k), ensure_ascii=False, sort_keys=True)
                          == json.dumps(res["new"].get(k), ensure_ascii=False, sort_keys=True))
    p = os.path.join(OUT, "t23_foreign.json")
    io.open(p, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    _kill()
    for k in ("old", "new"):
        d = res[k]
        print("%-3s verdict=%s trusted=%s pts=%s foreign=%s hit=%s tc=%s trunc=%s" % (
            k, d.get("verdict"), d.get("trusted"), d.get("points"), d.get("foreign_pts"),
            d.get("hit_rate"), d.get("target_child_pts"), d.get("truncated")))
        print("    why=%s" % d.get("why"))
    print("same:", json.dumps(res["same"], ensure_ascii=False))
    print("->", p)
    return res


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("word", "all"):
        case_word()
    if what in ("steps", "all"):
        case_steps()
    if what in ("foreign", "all"):
        case_foreign()
    return 0


if __name__ == "__main__":
    sys.exit(main())
