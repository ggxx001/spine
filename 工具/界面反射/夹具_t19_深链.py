# -*- coding: utf-8 -*-
"""t19 夹具：N 层子窗链（默认 8）+ 一个被 SetParent 进去的外部洋红浮层。

    python -X utf8 夹具_t19_深链.py                  # 8 层 + 浮层（深链，撞 6 层上限）
    python -X utf8 夹具_t19_深链.py --frames 3        # 3 层 + 浮层（浅链，必须仍能判出来）
    python -X utf8 夹具_t19_深链.py --frames 3 --no-overlay
    python -X utf8 夹具_t19_深链.py --frames 3 --transparent   # 浮层带 WS_EX_TRANSPARENT
    python -X utf8 夹具_t19_深链.py --close

观察点：别的进程写 工具\\_tmp\\t19_shot.req，本进程就抓「变之前/变之后」两张图，
并在**同一个 Z 序时刻**用旧版(.bak-t19-…)和新版各判一次，结果一起写进 t19_shot.json。
（归属判据依赖实时 Z 序；隔一会儿再判，问的就不是抓图那一刻谁在最上面了。）
"""
import ctypes
import json
import os
import sys
import time
import tkinter as tk
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
TDIR = os.path.join(HERE, "..", "_tmp")
OUT = os.path.join(TDIR, "t19_深链.json")
SHOT = os.path.join(TDIR, "t19_shot.json")
REQ = os.path.join(TDIR, "t19_shot.req")
OLD_BAK = os.path.join(HERE, "脊髓统.py.bak-t19-20261202-0145")
NEW_SP = os.path.join(HERE, "脊髓统.py")

u = ctypes.windll.user32
SETPARENT = u.SetParent
SETPARENT.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
SETPARENT.restype = ctypes.c_void_p
MOVEWINDOW = u.MoveWindow
MOVEWINDOW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, ctypes.c_bool)


def dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def rect(h):
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(int(h)), ctypes.byref(r))
    return [int(r.left), int(r.top), int(r.right), int(r.bottom)]


def cls_of(h):
    buf = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(ctypes.c_void_p(int(h)), buf, 256)
    return buf.value


def _load(path, name):
    import importlib.util
    from importlib.machinery import SourceFileLoader
    ld = SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, ld))
    ld.exec_module(mod)
    return mod


def _judge(a, b, r, form):
    """旧版/新版各判一次（同一时刻、同一 Z 序）。"""
    out = {}
    for lab, path, nm in (("old", OLD_BAK, "_t19old"), ("new", NEW_SP, "_t19new")):
        try:
            mod = _load(path, nm)
            v = mod._pixel_area_verdict(a, b, r, form)
            out[lab] = {k: v.get(k) for k in ("verdict", "trusted", "points", "foreign_pts",
                                              "hit_rate", "target_child_pts", "truncated",
                                              "trunc_pts", "trunc", "why", "note")}
            out[lab]["owners"] = (v.get("owners") or [])[:4]
            out[lab]["foreign_sample"] = (v.get("foreign_sample") or [])[:3]
        except Exception as e:
            out[lab] = {"error": str(e)[:300]}
    return out


def main():
    dpi()
    if "--close" in sys.argv:
        found = []
        PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(h, l):
            if not u.IsWindowVisible(h):
                return True
            b = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(h, b, 256)
            if b.value == "T19深链":
                found.append(h)
            return True
        u.EnumWindows(PROC(cb), 0)
        for h in found:
            u.PostMessageW(ctypes.c_void_p(h), 0x0010, 0, 0)
        print(json.dumps({"closed": found}, ensure_ascii=False))
        return 0

    nframes = 8
    for i, a in enumerate(sys.argv):
        if a == "--frames" and i + 1 < len(sys.argv):
            nframes = int(sys.argv[i + 1])
    want_ov = "--with-overlay" in sys.argv   # 默认不自带浮层：浮层用 _浮层_t15.py 单独进程起

    root = tk.Tk()
    root.title("T19深链")
    root.geometry("560x420+300+300")
    root.configure(bg="#204060")
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    chain = [root]
    parent = root
    for i in range(1, nframes + 1):
        f = tk.Frame(parent, bg="#%02x%02x%02x" % (40 + i * 8, 90, 140 - i * 6),
                     highlightthickness=2, highlightbackground="#ffffff")
        f.place(x=6, y=6, relwidth=1.0, relheight=1.0, width=-12, height=-12)
        chain.append(f)
        parent = f
    inner = chain[-1]

    state = {"n": 0}

    def on_click(_e=None):
        state["n"] += 1
        inner.configure(bg="#f0f0f0" if state["n"] % 2 else "#3060a0")
        return "break"

    inner.bind("<Button-1>", on_click)
    root.update()
    time.sleep(0.4)
    root.update()

    hwnds = [int(w.winfo_id()) for w in chain]
    in_hw = hwnds[-1]
    ir = rect(in_hw)
    cx, cy = int((ir[0] + ir[2]) / 2), int((ir[1] + ir[3]) / 2)

    ov_hw, mover, wrap = 0, 0, 0
    if want_ov:
        ov = tk.Toplevel(root)
        ov.overrideredirect(True)
        ov.geometry("70x50+{}+{}".format(ir[0] + 40, ir[1] + 40))
        ov.configure(bg="#ff00ff")
        ov.update()
        ov_hw = int(ov.winfo_id())
        try:
            wrap = int(str(ov.wm_frame()), 16)
        except Exception:
            wrap = 0
        mover = wrap if (wrap and wrap != ov_hw) else ov_hw
        # 顶层窗要真变成子窗：先换 WS_POPUP → WS_CHILD，否则 SetParent 后 parent 还是 0
        _GW, _EX = -16, -20
        try:
            st = u.GetWindowLongW(ctypes.c_void_p(mover), _GW)
            u.SetWindowLongW(ctypes.c_void_p(mover), _GW,
                             (st & ~0x80000000 & 0xFFFFFFFF) | 0x40000000)
            ex = u.GetWindowLongW(ctypes.c_void_p(mover), _EX)
            ex = (ex & ~(0x00000008 | 0x00000080 | 0x00080000)) & 0xFFFFFFFF
            if "--transparent" in sys.argv:
                ex = (ex | 0x00000020 | 0x00080000) & 0xFFFFFFFF   # WS_EX_TRANSPARENT|LAYERED
            u.SetWindowLongW(ctypes.c_void_p(mover), _EX, ex)
        except Exception as e:
            print("style fix failed: %s" % e)
        SETPARENT(ctypes.c_void_p(mover), ctypes.c_void_p(in_hw))
        iw, ih = ir[2] - ir[0], ir[3] - ir[1]
        MOVEWINDOW(ctypes.c_void_p(mover), int(iw / 2 + 30), int(ih / 2 + 15), 70, 50, True)
        u.ShowWindow(ctypes.c_void_p(mover), 5)
        root.update()
        time.sleep(0.3)

    # 目标窗口 = 链根的真顶层（GA_ROOT）。tk.Tk 的 winfo_id 是客户区子窗，
    # 拿它当目标会让整条链的「根窗==目标」永远不成立，于是全判 foreign（实测）。
    form_hw = int(u.GetAncestor(ctypes.c_void_p(hwnds[0]), 2) or hwnds[0])
    data = {
        "form": form_hw, "form_winfo": hwnds[0], "chain": hwnds, "chain_cls": [cls_of(h) for h in hwnds],
        "chain_rect": [rect(h) for h in hwnds],
        "depth_of_innermost": len(hwnds) - 1, "frames": nframes,
        "overlay_hwnd": ov_hw, "overlay_moved": mover,
        "overlay_parent": int(u.GetParent(ctypes.c_void_p(mover)) or 0) if mover else 0,
        "overlay_visible": bool(u.IsWindowVisible(ctypes.c_void_p(mover))) if mover else False,
        "overlay_rect": rect(mover) if mover else [0, 0, 0, 0],
        "overlay_transparent": "--transparent" in sys.argv,
        "click": [cx, cy], "inner_rect": ir, "at": time.strftime("%H:%M:%S"),
    }
    os.makedirs(TDIR, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(json.dumps(data, ensure_ascii=False))

    def watch():
        try:
            if os.path.exists(REQ):
                os.remove(REQ)
                from PIL import ImageGrab
                root.lift()
                root.update()
                time.sleep(0.2)
                r = rect(in_hw)
                a = ImageGrab.grab(bbox=(r[0], r[1], r[2], r[3]), all_screens=True)
                pa = os.path.join(TDIR, "t19_deep_a.png")
                a.save(pa)
                on_click()
                root.update()
                time.sleep(0.25)
                b = ImageGrab.grab(bbox=(r[0], r[1], r[2], r[3]), all_screens=True)
                pb = os.path.join(TDIR, "t19_deep_b.png")
                b.save(pb)
                res = {"a": pa, "b": pb, "rect": r, "inner": in_hw, "overlay": mover,
                       "form": form_hw, "rect_form": rect(form_hw),
                       "frames": nframes, "verdicts": _judge(a, b, r, form_hw)}
                with open(SHOT, "w", encoding="utf-8") as f:
                    json.dump(res, f, ensure_ascii=False)
        except Exception as e:
            try:
                with open(SHOT, "w", encoding="utf-8") as f:
                    json.dump({"error": str(e)[:300]}, f, ensure_ascii=False)
            except Exception:
                pass
        finally:
            root.after(200, watch)

    root.after(200, watch)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
