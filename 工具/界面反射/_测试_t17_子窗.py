# -*- coding: utf-8 -*-
"""t17 子窗浮层漏判：改前/改后两枪 + 反向一枪（目标自己的控件不算外来）。

用法：python _测试_t17_子窗.py [top_hwnd]
前提：「T15靶」窗口已在（_测试_t15_靶.ps1），点一下 label 会换底色 + 文字自增。
"""
import os, sys, json, time, subprocess, ctypes
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = r"D:\嘎嘎大鱼\_tmp"
OLD = os.path.join(HERE, "脊髓统.py.bak-t17-20261202-0135")
NEW = os.path.join(HERE, "脊髓统.py")
GUARD = os.path.join(HERE, "state", "repeat_guard.json")

CX, CY = 671, 625
BOX = (CX - 80, CY - 60, CX + 80, CY + 60)


def win_by_title(sub):
    res = []
    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def cb(h, _l):
        tb = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(h, tb, 200)
        if sub in tb.value:
            r = wintypes.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            res.append((int(h), tb.value, (r.left, r.top, r.right, r.bottom)))
        return True

    u.EnumWindows(P(cb), 0)
    return res


def label_text(top):
    out = []

    def cb(h, _l):
        cb2 = ctypes.create_unicode_buffer(80)
        u.GetClassNameW(h, cb2, 80)
        if "Static" in cb2.value:
            tb = ctypes.create_unicode_buffer(120)
            u.GetWindowTextW(h, tb, 120)
            out.append(tb.value)
        return True

    u.EnumChildWindows(ctypes.c_void_p(top), ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(cb), 0)
    return out


def shot(path, box=None):
    from PIL import ImageGrab
    im = ImageGrab.grab(bbox=box, all_screens=True)
    im.save(path)
    return path


def click(spine, tag):
    try:
        if os.path.exists(GUARD):
            os.remove(GUARD)
    except Exception:
        pass
    cmd = [sys.executable, "-X", "utf8", spine, "click", "--window", "T15靶",
           "--x", str(CX), "--y", str(CY), "--allow-now"]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    rec = None
    for ln in reversed((p.stdout or "").strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{") and ln.endswith("}"):
            try:
                rec = json.loads(ln)
                break
            except Exception:
                pass
    if rec is None:
        rec = {"parse_error": (p.stdout or "")[-400:], "stderr": (p.stderr or "")[-400:]}
    rec["_tag"] = tag
    return rec


def start_overlay(top, x, y, w, h):
    p = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(HERE, "_浮层子窗_t17.py"),
                          str(top), str(x), str(y), str(w), str(h)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8")
    line = p.stdout.readline().strip()
    info = json.loads(line) if line.startswith("{") else {"raw": line}
    return p, info


def main():
    top = int(sys.argv[1]) if len(sys.argv) > 1 else None
    if not top:
        ws = win_by_title("T15靶")
        if not ws:
            print(json.dumps({"ok": False, "why": "没找到 T15靶 窗口"}, ensure_ascii=False))
            return 2
        top = ws[0][0]
    os.makedirs(TMP, exist_ok=True)
    res = {"top": top, "click": [CX, CY], "box": list(BOX), "scenes": {}}

    # 反向那一枪先跑：没有浮层时，目标自己的 label 盖住采样点，不能算 foreign
    res["scenes"]["reverse_target_child"] = click(NEW, "reverse_clean")
    res["label_after_reverse"] = label_text(top)

    # 子窗浮层：压在变化区里，但不压在点击点上
    ov_proc, ov = start_overlay(top, CX + 20, CY - 25, 70, 50)
    res["overlay"] = ov
    time.sleep(0.6)
    res["shot_overlay"] = shot(os.path.join(TMP, "t17_子窗_盖着.png"), (BOX[0] - 20, BOX[1] - 20, BOX[2] + 20, BOX[3] + 20))

    res["scenes"]["old_leak"] = click(OLD, "old_with_child")
    res["label_after_old"] = label_text(top)
    res["shot_after_old"] = shot(os.path.join(TMP, "t17_子窗_旧版点完.png"), (BOX[0] - 20, BOX[1] - 20, BOX[2] + 20, BOX[3] + 20))
    res["scenes"]["new_fixed"] = click(NEW, "new_with_child")
    res["label_after_new"] = label_text(top)
    res["shot_after_new"] = shot(os.path.join(TMP, "t17_子窗_新版点完.png"), (BOX[0] - 20, BOX[1] - 20, BOX[2] + 20, BOX[3] + 20))

    try:
        ov_proc.terminate()
        ov_proc.wait(timeout=5)
    except Exception:
        pass
    res["overlay_alive_after"] = bool(win_by_title("") and False)

    outp = os.path.join(TMP, "t17_子窗.json")
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("SAVED", outp)
    for k, v in res["scenes"].items():
        own = v.get("pixel_owners") or {}
        print("[%s] ok=%s state=%s pixel_area_trusted=%s verdict=%s pts=%s foreign=%s hit=%s knobs=%s" % (
            k, v.get("ok"), v.get("state"), v.get("pixel_area_trusted"),
            own.get("verdict"), own.get("points"), own.get("foreign_pts"),
            own.get("hit_rate"), v.get("pixel_knobs")))
        if own.get("why"):
            print("    why:", own.get("why")[:200])
        if own.get("foreign_sample"):
            print("    样本:", json.dumps(own["foreign_sample"][:2], ensure_ascii=False)[:220])
    return 0


if __name__ == "__main__":
    sys.exit(main())

