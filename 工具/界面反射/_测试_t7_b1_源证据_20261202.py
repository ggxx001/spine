# -*- coding: utf-8 -*-
"""B1 根因取证（不靠点、直接看两路证据）：

同一个「目标窗口自己没动、上面压着一个在动的浮层」的现场，分别问两条证据通道：
  win_px（PrintWindow）→ 应变（它是目标的像素）
  scr_px（屏幕裁剪）  → 也会变（那是别人的像素）
旧代码把两者取或 ⇒ window_changed=True ⇒ ok:true（假真）。
再问新代码的 `_screen_rect_uncovered` 与 `_pixel_area_trusted` 是否把这条证据挡掉。

用法：python -X utf8 _测试_t7_b1_源证据_20261202.py
"""
import ctypes
import importlib.util
import json
import sys
import threading
import time
from ctypes import wintypes

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
OLD = HERE + r"\脊髓统.py.bak-t7-20261202-0012"
NEW = HERE + r"\脊髓统.py"


def load(path, name):
    from importlib.machinery import SourceFileLoader   # .py.bak-* 不是 .py，必须显式给 loader
    loader = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m


def sig(m, sub):
    for h, v in (m._menu_win_sig() or {}).items():
        if sub.lower() in (v.get("title") or "").lower():
            return int(h)
    return 0


def rect_of(hwnd):
    u = ctypes.windll.user32
    r = wintypes.RECT()
    u.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def overlay(x, y, w=240, h=130):
    import tkinter as tk

    def run():
        root = tk.Tk()
        root.overrideredirect(True)
        root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        root.attributes("-topmost", True)
        lab = tk.Label(root, text="0", bg="#8ad", fg="#000", font=("Consolas", 34))
        lab.pack(expand=True, fill="both")
        n = [0]

        def tick():
            n[0] += 1
            lab.config(text=str(n[0] % 9999))
            root.after(80, tick)

        tick()
        root.mainloop()

    threading.Thread(target=run, daemon=True).start()
    time.sleep(1.5)


def probe(m, hwnd, label):
    st0 = m._snap_state(hwnd)
    time.sleep(0.7)
    st1 = m._snap_state(hwnd)
    wd = m._img_diff(st0.get("win_px"), st1.get("win_px"))
    sd = m._img_diff(st0.get("scr_px"), st1.get("scr_px"))
    out = {"label": label,
           "printwindow": {k: wd.get(k) for k in ("ratio", "changed_px", "significant")},
           "screen": {k: sd.get(k) for k in ("ratio", "changed_px", "significant")},
           "old_window_changed(取或)": bool(wd.get("significant")) or bool(sd.get("significant"))}
    return out


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    om, nm = load(OLD, "sp_old"), load(NEW, "sp_new")
    hwnd = sig(nm, "性能靶")
    if not hwnd:
        print("没有性能靶窗口")
        return 2
    r = rect_of(hwnd)
    print("性能靶 hwnd=%s rect=%s" % (hwnd, r), flush=True)

    a = probe(om, hwnd, "无浮层")
    print(json.dumps(a, ensure_ascii=False), flush=True)

    overlay(r[0] + 6, r[1] + 6)
    print("浮层已起：", sig(nm, "t7浮层") or "(overrideredirect 无标题，用矩形判定)", flush=True)
    b = probe(om, hwnd, "有浮层(压左上角)")
    print(json.dumps(b, ensure_ascii=False), flush=True)

    covered = nm._screen_rect_uncovered(hwnd, None)
    print("新版 _screen_rect_uncovered:", json.dumps(covered, ensure_ascii=False), flush=True)
    print("新版判定：pixel/window 的屏幕路可信 =", covered[0], flush=True)

    json.dump({"a": a, "b": b, "covered": covered},
              open(HERE + r"\_tmp\t7_b1_源证据.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
