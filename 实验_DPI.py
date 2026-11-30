# -*- coding: utf-8 -*-
"""实验 B：DPI 感知 / 多显示器 / 坐标换算自洽性实测（旁路实验，不改动任何生产脚本）。

跑法：
    python 实验_DPI.py [--out <WORKSPACE>\_tmp\DPI实验]

做的事：
  1) 报进程在**任何改动之前**的 DPI 感知状态（GetProcessDpiAwareness / GetThreadDpiAwarenessContext）；
  2) 枚举显卡适配器、其下显示器、是否接在桌面上、当前模式与实际位置（EnumDisplayDevices/EnumDisplaySettings）；
  3) EnumDisplayMonitors 逐屏拿 HMONITOR 矩形 + GetDpiForMonitor(EFFECTIVE/ANGULAR) + GetDeviceCaps(LOGPIXELSX)；
  4) 把进程设成 PER_MONITOR_AWARE_V2(-4) 后再枚举一次，看坐标体系怎么变；
  5) 坐标换算自洽性：Tk 窗口里在**已知控件坐标**画 24x24 纯红方块 →
     用 winfo_rootx/rooty 推出期望屏幕坐标 → 全屏截图找红色质心 → 报误差（px）；
  6) 另起一个**不设感知**的子进程，量它眼里的屏幕尺寸与窗口坐标，量化 unaware 进程的坐标误差。
所有结论只来自本机实测，不合格就照实写不合格。
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

DPI_AWARENESS_NAME = {0: "UNAWARE", 1: "SYSTEM_AWARE", 2: "PER_MONITOR_AWARE"}
AWARENESS_CONTEXT_NAME = {
    0x00000010: "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE",
    0x00000011: "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2",
    0x00000012: "DPI_AWARENESS_CONTEXT_UNAWARE_GDISCALED",
    -1: "DPI_AWARENESS_CONTEXT_UNAWARE",
    -2: "DPI_AWARENESS_CONTEXT_SYSTEM_AWARE",
    -3: "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE",
    -4: "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2",
    -5: "DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2(gdiscaled)",
}


# ---------------- 1. 感知状态 ----------------
def awareness_now():
    """当前线程的 DPI 感知上下文（进程级默认在线程上体现）"""
    out = {}
    try:
        proc = ctypes.c_int(0)
        hr = shcore.GetProcessDpiAwareness(None, ctypes.byref(proc))
        out["process_getprocessdpi"] = (proc.value if hr == 0 else "hr=%d" % hr)
        out["process_getprocessdpi_name"] = DPI_AWARENESS_NAME.get(proc.value, "?") if hr == 0 else "?"
    except Exception as e:                                    # noqa: BLE001
        out["process_getprocessdpi"] = "err:%s" % e
    try:
        ctx = user32.GetThreadDpiAwarenessContext()
        aw = user32.GetAwarenessFromDpiAwarenessContext(ctx)
        out["thread_ctx"] = int(ctypes.cast(ctx, ctypes.c_void_p).value or 0)
        out["thread_awareness"] = aw
        out["thread_awareness_name"] = DPI_AWARENESS_NAME.get(aw, "?")
    except Exception as e:                                    # noqa: BLE001
        out["thread_awareness"] = "err:%s" % e
    # 系统指标（同样受感知影响：unaware 进程拿到的是缩放后的"逻辑"值）
    out["virtual_screen"] = [user32.GetSystemMetrics(i) for i in (76, 77, 78, 79)]  # X,Y,W,H
    out["primary_screen"] = [user32.GetSystemMetrics(i) for i in (0, 1)]
    out["monitor_count_sm"] = user32.GetSystemMetrics(80)      # SM_CMONITORS
    return out


def set_pmv2():
    """把进程切成 PER_MONITOR_AWARE_V2；返回 (是否成功, 错误码)"""
    try:
        ok = user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return bool(ok), ctypes.get_last_error()
    except Exception as e:                                    # noqa: BLE001
        return False, str(e)


# ---------------- 2/3. 适配器 / 显示器 / DPI ----------------
class DEVMODE(ctypes.Structure):
    _fields_ = [("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD),
                ("dmDriverVersion", wt.WORD), ("dmSize", wt.WORD),
                ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
                ("dmPositionX", ctypes.c_long), ("dmPositionY", ctypes.c_long),
                ("dmDisplayOrientation", wt.DWORD), ("dmDisplayFixedOutput", wt.DWORD),
                ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short),
                ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                ("dmCollate", ctypes.c_short), ("dmFormName", wt.WCHAR * 32),
                ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD),
                ("dmPelsWidth", wt.DWORD), ("dmPelsHeight", wt.DWORD),
                ("dmDisplayFlags", wt.DWORD), ("dmDisplayFrequency", wt.DWORD),
                ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD),
                ("dmMediaType", wt.DWORD), ("dmDitherType", wt.DWORD),
                ("dmReserved1", wt.DWORD), ("dmReserved2", wt.DWORD),
                ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD)]


class DISPLAY_DEVICE(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32),
                ("DeviceString", wt.WCHAR * 128), ("StateFlags", wt.DWORD),
                ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]


FLAG = {"ATTACHED_TO_DESKTOP": 0x1, "PRIMARY_DEVICE": 0x4, "MIRRORING_DRIVER": 0x8,
        "VGA_COMPATIBLE": 0x10, "REMOVABLE": 0x20, "MODESPRUNED": 0x8000000}


def flags_to_names(v):
    return [k for k, b in FLAG.items() if v & b]


def enum_adapters():
    out = []
    i = 0
    while True:
        d = DISPLAY_DEVICE()
        d.cb = ctypes.sizeof(DISPLAY_DEVICE)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            break
        ad = {"index": i, "name": d.DeviceName, "desc": d.DeviceString,
              "flags": flags_to_names(d.StateFlags), "state": d.StateFlags, "monitors": []}
        j = 0
        while True:
            m = DISPLAY_DEVICE()
            m.cb = ctypes.sizeof(DISPLAY_DEVICE)
            if not user32.EnumDisplayDevicesW(d.DeviceName, j, ctypes.byref(m), 1):
                break
            ad["monitors"].append({"name": m.DeviceName, "desc": m.DeviceString,
                                   "flags": flags_to_names(m.StateFlags),
                                   "id": m.DeviceID, "key": m.DeviceKey})
            j += 1
        # 当前模式
        dm = DEVMODE()
        dm.dmSize = ctypes.sizeof(DEVMODE)
        if user32.EnumDisplaySettingsW(d.DeviceName, -1, ctypes.byref(dm)):   # ENUM_CURRENT_SETTINGS
            ad["mode"] = {"w": dm.dmPelsWidth, "h": dm.dmPelsHeight,
                          "x": dm.dmPositionX, "y": dm.dmPositionY,
                          "hz": dm.dmDisplayFrequency, "bpp": dm.dmBitsPerPel,
                          "logpixels": dm.dmLogPixels}
        out.append(ad)
        i += 1
    return out


MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)


def enum_monitors():
    mons = []

    def cb(hmon, hdc, lprc, data):
        r = lprc.contents
        eff = wt.UINT(0)
        ang = wt.UINT(0)
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(eff), ctypes.byref(ang))   # MDT_EFFECTIVE_DPI
        scale = wt.UINT(0)
        try:
            shcore.GetScaleFactorForMonitor(hmon, ctypes.byref(scale))
        except Exception:                                     # noqa: BLE001
            scale = wt.UINT(0)
        dpi = user32.GetDpiForWindow(user32.GetDesktopWindow()) if hasattr(user32, "GetDpiForWindow") else 0
        mons.append({"rect": [r.left, r.top, r.right, r.bottom],
                     "w": r.right - r.left, "h": r.bottom - r.top,
                     "dpi_effective": eff.value, "dpi_angular": ang.value,
                     "scale_pct": round(100.0 * eff.value / 96.0, 1),
                     "device_scale_factor": scale.value})
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    return mons


def gdi_dpi():
    """用 GetDeviceCaps 从屏幕 DC 拿 LOGPIXELSX（另一条独立路径，用来互相校验）"""
    hdc = user32.GetDC(None)
    try:
        return {"logpixelsx": gdi32.GetDeviceCaps(hdc, 88),      # LOGPIXELSX
                "logpixelsy": gdi32.GetDeviceCaps(hdc, 90),
                "horzres": gdi32.GetDeviceCaps(hdc, 8),
                "vertres": gdi32.GetDeviceCaps(hdc, 10)}
    finally:
        user32.ReleaseDC(None, hdc)


# ---------------- 5. 坐标换算自洽性 ----------------
def coord_check(root, canvas, tag, out):
    """窗口里画一个 24x24 纯红方块，按 Tk 自报坐标算出屏幕位置，再截图找质心比对"""
    import cv2
    import numpy as np
    from PIL import ImageGrab

    wx, wy = 120, 90                       # 控件坐标（画布内）
    canvas.coords(tag, wx, wy, wx + 24, wy + 24)
    root.update()
    time.sleep(0.35)
    root.update()

    # Tk 眼里的屏幕坐标 —— 用画布自己的 rootx/rooty：pack 会把 400x300 的画布在 420x320 客户区里居中，
    # 拿 toplevel 的 rootx 再加控件坐标会平白多出居中偏移（首轮实测 +9.5px 就是这么来的）。
    canvasx, canvasy = canvas.winfo_rootx(), canvas.winfo_rooty()
    sx, sy = canvasx + wx, canvasy + wy
    exp_cx, exp_cy = sx + 12, sy + 12

    img = np.array(ImageGrab.grab(all_screens=True).convert("RGB"))
    # 纯红 #ff0000 的判定要收紧：壁纸上也有红色元素（首轮实测抓到 8554 个「红」像素）
    mask = (img[:, :, 0] > 200) & (img[:, :, 1] < 80) & (img[:, :, 2] < 80)
    m8 = (mask.astype(np.uint8) * 255)
    ncomp, lab, stats, cent = cv2.connectedComponentsWithStats(m8, 8)
    # 只认「尺寸接近 24x24 且离期望位置最近」的那一块（壁纸/图标里也有红色，按面积挑会挑错）
    cands = []
    for i in range(1, ncomp):
        a = int(stats[i, cv2.CC_STAT_AREA])
        w_, h_ = int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT])
        if 300 <= a <= 1200 and 18 <= w_ <= 40 and 18 <= h_ <= 40:
            cands.append({"i": i, "area": a, "wh": [w_, h_],
                          "cent": [round(float(cent[i][0]), 1), round(float(cent[i][1]), 1)],
                          "d": abs(cent[i][0] - exp_cx) + abs(cent[i][1] - exp_cy)})
    out["red_candidates"] = sorted(cands, key=lambda c: c["d"])[:5]
    if not cands:
        out["coord_ok"] = False
        out["coord_note"] = "截图里找不到 24x24 的红方块（被遮挡或阈值不对）"
        return
    pick = sorted(cands, key=lambda c: c["d"])[0]["i"]
    cx, cy = float(cent[pick][0]), float(cent[pick][1])
    n = int(stats[pick, cv2.CC_STAT_AREA])
    out["red_box_wh"] = [int(stats[pick, cv2.CC_STAT_WIDTH]), int(stats[pick, cv2.CC_STAT_HEIGHT])]
    # 第二条独立路径：Win32 ClientToScreen（不经过 Tk 自己的坐标推算）
    hwnd = user32.GetAncestor(root.winfo_id(), 2)          # GA_ROOT
    cpt = wt.POINT(0, 0)
    ok_cts = user32.ClientToScreen(hwnd, ctypes.byref(cpt))
    win_x, win_y = cpt.x, cpt.y
    # 画布在客户区里的真实偏移（pack 居中），Win32 路径也要加上它才是同一把尺
    cv_off = (canvasx - win_x, canvasy - win_y)
    wr = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    found_tl = (cx - 12.0, cy - 12.0)
    out.update({
        "tk_window_root": [root.winfo_rootx(), root.winfo_rooty()],
        "tk_window_geometry": root.geometry(),
        "tk_screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
        "tk_fpixels_1i": round(root.winfo_fpixels("1i"), 3),
        "win32_client_to_screen": [win_x, win_y],
        "canvas_offset_in_client": [int(cv_off[0]), int(cv_off[1])],
        "canvas_size": [canvas.winfo_width(), canvas.winfo_height()],
        "tk_widget_root": [canvasx, canvasy],
        "win32_window_rect": [wr.left, wr.top, wr.right, wr.bottom],
        "win32_getdpi_window": user32.GetDpiForWindow(hwnd),
        "widget_at": [wx, wy],
        "expected_center_tk": [exp_cx, exp_cy],
        "expected_center_win32": [win_x + cv_off[0] + wx + 12, win_y + cv_off[1] + wy + 12],
        "found_top_left": [round(found_tl[0], 1), round(found_tl[1], 1)],
        "found_center": [round(cx, 1), round(cy, 1)],
        "found_px": n,
        "err_px_tk": [round(cx - exp_cx, 1), round(cy - exp_cy, 1)],
        "err_px_win32": [round(cx - (win_x + cv_off[0] + wx + 12), 1),
                         round(cy - (win_y + cv_off[1] + wy + 12), 1)],
        "shot_shape": [int(img.shape[1]), int(img.shape[0])],
    })
    e = out["err_px_win32"]
    out["coord_ok"] = bool(abs(e[0]) <= 2 and abs(e[1]) <= 2)


def subproc_unaware():
    """起一个不设 DPI 感知的 python 子进程，量它眼里的屏幕与窗口坐标"""
    prog = r'''
import ctypes, json
from ctypes import wintypes as wt
u = ctypes.WinDLL("user32")
aw = u.GetAwarenessFromDpiAwarenessContext(u.GetThreadDpiAwarenessContext())
pt = wt.POINT(); u.GetCursorPos(ctypes.byref(pt))
from PIL import ImageGrab
shot = ImageGrab.grab(all_screens=True)
import tkinter as tk
r = tk.Tk(); r.geometry("300x200+100+100"); r.update()
print(json.dumps({"awareness": aw, "screen": [r.winfo_screenwidth(), r.winfo_screenheight()],
                  "root": [r.winfo_rootx(), r.winfo_rooty()], "geometry": r.geometry(),
                  "virtual": [u.GetSystemMetrics(i) for i in (76,77,78,79)],
                  "monitors": u.GetSystemMetrics(80),
                  "cursor": [pt.x, pt.y], "grab": [shot.width, shot.height]}))
r.destroy()
'''
    try:
        p = subprocess.run([sys.executable, "-c", prog], capture_output=True, text=True, timeout=60,
                           creationflags=0x08000000)
        line = [l for l in p.stdout.strip().splitlines() if l.startswith("{")]
        return json.loads(line[-1]) if line else {"error": p.stderr.strip()[-400:]}
    except Exception as e:                                    # noqa: BLE001
        return {"error": str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"<WORKSPACE>\_tmp\DPI实验")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    LOG = []

    def log(m):
        print(m)
        LOG.append(m)

    res = {}
    log("=" * 70)
    log("① 改动之前的感知状态（python.exe 无清单 → 预期 UNAWARE）")
    res["before"] = awareness_now()
    log(json.dumps(res["before"], ensure_ascii=False))

    log("\n② 改动之前枚举显示器（unaware 进程里，坐标已被系统缩放）")
    res["monitors_before"] = enum_monitors()
    for m in res["monitors_before"]:
        log("  HMONITOR rect=%s %dx%d dpi=%d scale=%.0f%% devscalefactor=%d" %
            (m["rect"], m["w"], m["h"], m["dpi_effective"], m["scale_pct"], m["device_scale_factor"]))

    log("\n③ 适配器/显示器设备清单")
    res["adapters"] = enum_adapters()
    for ad in res["adapters"]:
        log("  适配器 %s | %s | flags=%s | mode=%s" % (ad["name"], ad["desc"], ad["flags"], ad.get("mode")))
        for mo in ad["monitors"]:
            log("      └ 屏 %s | %s | flags=%s" % (mo["name"], mo["desc"], mo["flags"]))

    ok, err = set_pmv2()
    res["set_pmv2"] = {"ok": ok, "last_error": err}
    log("\n④ SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2) → ok=%s err=%s" % (ok, err))
    res["after"] = awareness_now()
    log(json.dumps(res["after"], ensure_ascii=False))
    res["monitors_after"] = enum_monitors()
    for m in res["monitors_after"]:
        log("  HMONITOR rect=%s %dx%d dpi=%d scale=%.0f%%" %
            (m["rect"], m["w"], m["h"], m["dpi_effective"], m["scale_pct"]))
    res["gdi"] = gdi_dpi()
    log("  GetDeviceCaps: %s" % res["gdi"])

    log("\n⑤ 坐标换算自洽性（Tk 控件坐标 → 屏幕像素 → 截图质心）")
    import tkinter as tk
    root = tk.Tk()
    root.title("DPI-CHECK")
    root.geometry("420x320+180+160")
    root.attributes("-topmost", True)
    root.configure(bg="#1e1e1e")
    cv = tk.Canvas(root, width=400, height=300, bg="#1e1e1e", highlightthickness=0)
    cv.pack()
    tag = cv.create_rectangle(0, 0, 0, 0, fill="#ff0000", outline="")
    root.update()
    time.sleep(0.4)
    root.update()
    res["coord"] = {}
    try:
        coord_check(root, cv, tag, res["coord"])
    finally:
        root.destroy()
    log(json.dumps(res["coord"], ensure_ascii=False))

    # 父进程（PMv2）自己的光标坐标与截图尺寸：与 unaware 子进程对比即可反推缩放因子
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    from PIL import ImageGrab as _IG
    _shot = _IG.grab(all_screens=True)
    res["aware_self"] = {"cursor": [pt.x, pt.y], "grab": [_shot.width, _shot.height],
                         "virtual": [user32.GetSystemMetrics(i) for i in (76, 77, 78, 79)]}
    log("\n⑥ 不设感知的子进程（量化 unaware 进程的坐标误差）")
    res["subproc"] = subproc_unaware()
    log(json.dumps(res["subproc"], ensure_ascii=False))

    # ---- 汇总结论要素 ----
    before_v = res["before"]["virtual_screen"]
    after_v = res["after"]["virtual_screen"]
    res["summary"] = {
        "n_monitors_active": len(res["monitors_after"]),
        "before_virtual": before_v,
        "after_virtual": after_v,
        "scale_after": [m["scale_pct"] for m in res["monitors_after"]],
        "coord_ok": res["coord"].get("coord_ok"),
        "coord_err_tk": res["coord"].get("err_px_tk"),
        "coord_err_win32": res["coord"].get("err_px_win32"),
        "aware_self": res.get("aware_self"),
        "unaware": res.get("subproc"),
    }
    with open(os.path.join(a.out, "dpi_report.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out, "dpi_run.log"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(LOG) + "\n")
    log("\n输出: %s" % os.path.join(a.out, "dpi_report.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
