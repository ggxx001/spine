# -*- coding: utf-8 -*-
"""t21 验收：①图/rect 尺寸对不上先判 ②折叠保结论字段 ③不可见父窗留痕

三枪分开跑：python -X utf8 _测试_t21.py size|fold|hidden|all
新模块直接 import；旧模块用 SourceFileLoader 载 .bak 副本，同一输入对照。
"""
import ctypes
import json
import os
import subprocess
import sys

ctypes.windll.shcore.SetProcessDpiAwareness(2)   # 150% 缩放下必须，否则坐标全按虚拟算
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
NEW = os.path.join(HERE, "脊髓统.py")
OLD = os.path.join(HERE, "脊髓统.py.bak-t21-20261202-0202")
OUT = os.path.join(HERE, "_tmp")
os.makedirs(OUT, exist_ok=True)

u = ctypes.windll.user32
gdi = ctypes.windll.gdi32


def load(path, name):
    import importlib.util
    from importlib.machinery import SourceFileLoader
    ld = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, ld)
    m = importlib.util.module_from_spec(spec)
    ld.exec_module(m)
    return m


def grab(box):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=box, all_screens=True)


def make_pair(box, delta=40):
    """两次抓同一块：改之前/改之后。为了让「有变化」，往屏幕上画一个会变色的方块不方便，
    所以直接用 PIL 造：以真实屏幕块为底，第二帧在中间贴一块差异色。"""
    from PIL import Image
    im0 = grab(box).convert("RGB")
    im1 = im0.copy()
    w, h = im0.size
    px = im1.load()
    for y in range(h // 3, h // 3 + max(8, h // 4)):
        for x in range(w // 3, w // 3 + max(8, w // 4)):
            px[x, y] = (255, 0, 255)
    return im0, im1


def case_size():
    print("== ① 尺寸闸 ==")
    new = load(NEW, "sp_new_t21")
    old = load(OLD, "sp_old_t21")
    # 找一个可见顶层窗当目标（用桌面上的 DSH 主窗）
    tgt = 0
    hwnd = u.GetForegroundWindow()
    if hwnd:
        tgt = int(hwnd)
    # 现场：整屏图 + 60×40 的 rect（复验员那一枪）
    full0 = grab((0, 0, 2560, 1440)).convert("RGB")
    full1 = full0.copy()
    _p = full1.load()
    # 差异画在 rect_bad 里面，这样「裁出来的正确尺寸图」也真的有变化，能比出旧/新结论
    for y in range(1010, 1032):
        for x in range(1010, 1050):
            _p[x, y] = (255, 0, 255)
    rect_bad = (1000, 1000, 1060, 1040)   # 60 宽
    r_old = old._pixel_area_verdict(full0, full1, rect_bad, tgt)
    r_new = new._pixel_area_verdict(full0, full1, rect_bad, tgt)
    print("旧：", json.dumps({k: r_old.get(k) for k in ("verdict", "trusted", "points", "why")},
                            ensure_ascii=False))
    print("新：", json.dumps({k: r_new.get(k) for k in ("verdict", "trusted", "image_size",
                                                       "rect_size", "note", "why")},
                            ensure_ascii=False))
    ok_bad = (r_new.get("verdict") == "image_rect_mismatch" and r_new.get("trusted") is None
              and r_new.get("verdict") != "trusted")

    # 正确尺寸：裁出 rect 那块再喂
    crop0 = full0.crop(rect_bad)
    crop1 = full1.crop(rect_bad)
    r_old2 = old._pixel_area_verdict(crop0, crop1, rect_bad, tgt)
    r_new2 = new._pixel_area_verdict(crop0, crop1, rect_bad, tgt)
    same = (r_old2.get("verdict") == r_new2.get("verdict")
            and r_old2.get("points") == r_new2.get("points")
            and r_old2.get("foreign_pts") == r_new2.get("foreign_pts"))
    print("正确尺寸 旧：", json.dumps({k: r_old2.get(k) for k in ("verdict", "points", "foreign_pts")},
                                   ensure_ascii=False))
    print("正确尺寸 新：", json.dumps({k: r_new2.get(k) for k in ("verdict", "points", "foreign_pts",
                                                             "size_note", "why")}, ensure_ascii=False))

    # 缩略图（480 宽）路径：横竖比例一致 → 允许，并写 scaled
    th0 = crop0.resize((max(1, crop0.size[0] // 2), max(1, crop0.size[1] // 2)))
    th1 = crop1.resize((max(1, crop1.size[0] // 2), max(1, crop1.size[1] // 2)))
    r_new3 = new._pixel_area_verdict(th0, th1, rect_bad, tgt)
    print("缩略图 新：", json.dumps({k: r_new3.get(k) for k in ("verdict", "scaled", "image_size",
                                                             "rect_size", "size_note")},
                                   ensure_ascii=False))
    ok_thumb = (r_new3.get("verdict") not in ("image_rect_mismatch", None)
                and bool(r_new3.get("scaled")))
    print("① 结论：整屏图被拒=%s 正确尺寸与旧版一致=%s 缩略图=scaled:%s" % (ok_bad, same, ok_thumb))
    return {"mismatch_rejected": ok_bad, "correct_same_as_old": same,
            "thumb_scaled": ok_thumb,
            "old_bad": {k: r_old.get(k) for k in ("verdict", "trusted", "points")},
            "new_bad": {k: r_new.get(k) for k in ("verdict", "trusted", "why")},
            "correct": {k: r_new2.get(k) for k in ("verdict", "points", "why")},
            "thumb": {k: r_new3.get(k) for k in ("verdict", "scaled")}}


def case_fold():
    print("== ② 折叠 ==")
    new = load(NEW, "sp_new_t21_f")
    old = load(OLD, "sp_old_t21_f")
    # 造一条「结论字段 + 一堆细节」的回执，超 1500B
    big = {"ok": True, "state": "ok", "verdict": "trusted", "pixel_area_trusted": True,
           "pixel_changed": True, "reason": None, "why": "变化的 126 个采样点，最顶层全是目标窗口",
           "owners": [{"on": "target_child", "cls": "TkChild", "count": 126}],
           "foreign_pts": 0, "keys_sent": ["Alt+E", "F"], "keys_confirmed": ["Alt+E", "F"],
           "details": ["x" * 100 for _ in range(40)],
           "samples": [[i, i] for i in range(50)], "steps": []}
    s_old = old._fold_receipt(dict(big, ok=True), "click")
    s_new = new._fold_receipt(dict(big, ok=True), "click")
    o = json.loads(s_old)
    n = json.loads(s_new)
    print("旧折叠键：", sorted(o.keys()))
    print("新折叠键：", sorted(n.keys()))
    keep_ok = all(k in n for k in ("ok", "verdict", "pixel_area_trusted", "pixel_changed",
                                   "reason", "why", "owners", "foreign_pts", "keys_sent"))
    zero_ok = ("steps_omitted" not in n)
    lost_old = [k for k in ("verdict", "pixel_area_trusted", "owners") if k not in o]
    # 有 steps 时仍要写
    big2 = dict(big)
    big2["steps"] = [{"do": "move", "ok": True}, {"do": "click", "ok": True}]
    n2 = json.loads(new._fold_receipt(dict(big2, ok=True), "click"))
    steps_ok = n2.get("steps_omitted") == 2
    print("② 结论：旧版丢了 %s；新版关键字段齐=%s；steps 为空时不写 steps_omitted=%s；有 steps 时=%s"
          % (lost_old, keep_ok, zero_ok, steps_ok))
    return {"old_lost": lost_old, "new_keeps": keep_ok, "no_steps_zero": zero_ok,
            "steps_counted": steps_ok, "new_keys": sorted(n.keys())}


def case_hidden():
    """不可见父窗：A(可见顶层) → B(STATIC 子窗，随后隐藏) → C(STATIC 子窗，盖住该点)。"""
    print("== ③ 不可见父窗 ==")
    new = load(NEW, "sp_new_t21_h")
    WS_CHILD, WS_VISIBLE, WS_POPUP = 0x40000000, 0x10000000, 0x80000000
    hinst = ctypes.windll.kernel32.GetModuleHandleW(None)

    # 顶层：用 tk 造一个真窗口，保证在 _z_windows 里
    import tkinter as tk
    root = tk.Tk()
    root.title("T21隐藏父窗")
    root.geometry("420x260+300+300")
    root.attributes("-topmost", True)
    root.update()
    top = int(root.wm_frame(), 16) if root.wm_frame() else 0
    u.GetWindowRect(ctypes.c_void_p(top), ctypes.byref(wintypes.RECT()))
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(top), ctypes.byref(r))
    cl = r.left + 40
    ct = r.top + 40

    u.CreateWindowExW.restype = ctypes.c_void_p
    B = int(u.CreateWindowExW(0, "STATIC", "", WS_CHILD | WS_VISIBLE,
                              0, 0, 200, 140, ctypes.c_void_p(top), None, hinst, None) or 0)
    C = int(u.CreateWindowExW(0, "STATIC", "", WS_CHILD | WS_VISIBLE,
                              10, 10, 120, 80, ctypes.c_void_p(B), None, hinst, None) or 0)
    root.update()
    vis_b_before = bool(u.IsWindowVisible(ctypes.c_void_p(B)))
    # 让 B 排到兄弟里的最上面（HWND_TOP=0），否则可见的 TkChild 压在它上面、
    # 递归先撞到 TkChild 就返回了——那种情况下像素本来也是 TkChild 画的，不算误判。
    u.SetWindowPos(ctypes.c_void_p(B), None, 0, 0, 0, 0, 0x0001 | 0x0002)  # NOSIZE|NOMOVE
    u.ShowWindow(ctypes.c_void_p(B), 0)      # 父窗藏起来（C 也跟着不被绘制）
    root.update()
    vis_b = bool(u.IsWindowVisible(ctypes.c_void_p(B)))
    vis_c = bool(u.IsWindowVisible(ctypes.c_void_p(C))) if C else None
    px, py = cl + 30, ct + 30
    # 两帧：都在同一块地方，人为造点差异，让采样点落在这个位置
    box = (cl - 20, ct - 20, cl + 180, ct + 120)
    im0 = grab(box).convert("RGB")
    im1 = im0.copy()
    _p = im1.load()
    w, h = im1.size
    for y in range(max(1, py - box[1] - 2), min(h, py - box[1] + 3)):
        for x in range(max(1, px - box[0] - 2), min(w, px - box[0] + 3)):
            _p[x, y] = (0, 255, 255) if _p[x, y] != (0, 255, 255) else (255, 0, 255)
    res = new._pixel_area_verdict(im0, im1, box, top)
    print("B=%s C=%s  B 隐藏前可见=%s 隐藏后=%s  C 可见=%s" % (B, C, vis_b_before, vis_b, vis_c))
    print("回执：", json.dumps({k: res.get(k) for k in ("verdict", "trusted", "truncated",
                                                     "trunc_pts", "trunc", "why")},
                              ensure_ascii=False)[:600])
    said = "不可见父窗" in str(res.get("why") or "")
    try:
        u.DestroyWindow(ctypes.c_void_p(top))
    except Exception:
        pass
    try:
        root.destroy()
    except Exception:
        pass
    return {"b_hidden": (vis_b is False), "c_hidden_by_ancestor": (vis_c is False),
            "verdict": res.get("verdict"), "truncated": res.get("truncated"),
            "why_says_hidden": said, "why": res.get("why"), "trunc": res.get("trunc")}


def main():
    what = (sys.argv[1] if len(sys.argv) > 1 else "all").lower()
    out = {}
    if what in ("size", "all"):
        out["size"] = case_size()
    if what in ("fold", "all"):
        out["fold"] = case_fold()
    if what in ("hidden", "all"):
        out["hidden"] = case_hidden()
    p = os.path.join(OUT, "t21_结果.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("写到", p)


if __name__ == "__main__":
    main()
