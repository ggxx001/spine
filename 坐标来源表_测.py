# -*- coding: utf-8 -*-
"""坐标来源表_测.py —— 实测「窗口类型 × 坐标通道」的可用性与耗时，产出 坐标来源表.md / .json。

通道：
    uia  = 矩形推算.locate（UIA 控件树 + BoundingRectangle/GetClickablePoint/祖先链）
    cdp  = 通道_cdp.find（DevTools 协议，问 DOM 要矩形，换算屏幕物理像素）
    ocr  = 识屏.find_text（截图 + 文字识别）

窗口类型：
    ① DSH（Electron / Chromium，带 --remote-debugging-port=9223，本机真实目标）
    ② 经典 Win32（本进程自建窗口：STATIC + BUTTON「新会话」+ EDIT）——记事本一类 Win32 程序的替身，
       本会话沙箱里 notepad.exe / charmap.exe 都拉不起来（退出码 0、无窗口），见 md 里的说明
    ③ Edge（Chromium 浏览器）——尝试拉起；沙箱内 DevTools 端口不应答时如实记为不可测
    ④ 豆包（Electron）——尝试拉起；沙箱内拉不起来时如实记为不可测

跑法：python 坐标来源表_测.py [--quick]
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 矩形推算 as R            # noqa: E402
import 通道_cdp as C            # noqa: E402

try:
    import 识屏 as OCR
except Exception as _e:          # pragma: no cover
    OCR = None
    OCR_ERR = "%s: %s" % (type(_e).__name__, _e)

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DOUBAO = r"E:\Doubao\Doubao.exe"
WANT = "新会话"
PORTS_EDGE = (9222,)
PORTS_DOUBAO = (9300, 9230, 9229, 9333, 9223, 9222)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, ctypes.c_uint,
                             ctypes.c_ulonglong, ctypes.c_longlong)
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.DefWindowProcW.restype = ctypes.c_longlong
user32.DefWindowProcW.argtypes = [wintypes.HWND, ctypes.c_uint, ctypes.c_ulonglong, ctypes.c_longlong]

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD, WS_VISIBLE, WS_BORDER = 0x40000000, 0x10000000, 0x00800000


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


# ---------------------------------------------------------------- 工具

def port_open(p, timeout=0.25):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", int(p)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def win_rect(hwnd):
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


def find_window(part, timeout=20.0, exclude_hwnd=None):
    end = time.time() + timeout
    while time.time() < end:
        for w in R.window_list():
            if part.lower() in w[1].lower() and w[0] != exclude_hwnd:
                return w
        time.sleep(0.3)
    return None


def measure_uia(hwnd, name):
    t0 = time.perf_counter()
    try:
        o = R.locate(hwnd=hwnd, name=name, budget_ms=1500)
        return {"ok": bool(o.get("usable")), "ms": int((time.perf_counter() - t0) * 1000),
                "how": o.get("how"), "rect": o.get("rect"), "note": o.get("note"),
                "scan_ms": (o.get("scan") or {}).get("ms")}
    except Exception as e:
        return {"ok": False, "ms": int((time.perf_counter() - t0) * 1000),
                "err": "%s: %s" % (type(e).__name__, e)}


def measure_cdp(name, ports, window_title=None, timeout_ms=1500):
    t0 = time.perf_counter()
    for p in ports:
        if not port_open(p):
            continue
        try:
            o = C.find(name, port=p, window_title=window_title, timeout_ms=timeout_ms)
        except Exception as e:
            return {"ok": False, "ms": int((time.perf_counter() - t0) * 1000),
                    "port": p, "err": "%s: %s" % (type(e).__name__, e)}
        o["port"] = p
        if o.get("ok"):
            o["ms"] = o.get("ms")
            return o
    return {"ok": False, "ms": int((time.perf_counter() - t0) * 1000),
            "err": "端口全关（%s）" % ",".join(str(x) for x in ports)}


def measure_ocr(hwnd, name, area=None):
    if OCR is None:
        return {"ok": False, "err": OCR_ERR}
    box = area or win_rect(hwnd)
    if not box:
        return {"ok": False, "err": "窗口矩形拿不到"}
    l, t, w, h = box
    t0 = time.perf_counter()
    try:
        hits, meta = OCR.find_text((l, t, l + w, t + h), name, exact=False, min_score=0.45, hwnd=None)
    except Exception as e:
        return {"ok": False, "ms": int((time.perf_counter() - t0) * 1000),
                "err": "%s: %s" % (type(e).__name__, e)}
    ms = int((time.perf_counter() - t0) * 1000)
    if hits is None:
        return {"ok": False, "ms": ms, "err": str(meta)}
    return {"ok": bool(hits), "ms": ms,
            "n": (meta or {}).get("n") if isinstance(meta, dict) else None,
            "ms_engine": (meta or {}).get("ms") if isinstance(meta, dict) else None,
            "hit": hits[0] if hits else None}


def row(label, hwnd, title, cdp_ports, note=None, exclude_from=None, uia_retries=1):
    r = {"window": label, "hwnd": hwnd, "title": title}
    if note:
        r["note"] = note
    r["win32_rect"] = win_rect(hwnd) if hwnd else None
    if hwnd:
        u = measure_uia(hwnd, WANT)
        tries = 1
        while not u.get("ok") and tries < uia_retries:
            time.sleep(0.4)
            u = measure_uia(hwnd, WANT)
            tries += 1
        if tries > 1:
            u["tries"] = tries
        r["uia"] = u
    else:
        r["uia"] = {"ok": False, "err": "无窗口"}
    r["cdp"] = measure_cdp(WANT, cdp_ports, window_title=exclude_from) if cdp_ports else \
        {"ok": False, "err": "不适用（该程序没有 DevTools 端口）"}
    r["ocr"] = measure_ocr(hwnd, WANT) if hwnd else {"ok": False, "err": "无窗口"}
    return r


# ---------------------------------------------------------------- 自建经典 Win32 窗口

def make_win32_window(timeout=5.0):
    """在独立线程里造一个经典 Win32 窗口并在同一线程里起消息泵（UIA 的 WM_GETOBJECT 必须由
    创建窗口的那个线程处理，否则 GetChildren 会一直不返回）。返回 (hwnd, stop_fn)。"""
    holder = {}
    done = threading.Event()

    def ui_thread():
        hinst = kernel32.GetModuleHandleW(None)
        cls = "SpineCoordProbe"

        def wndproc(hwnd, msg, wp, lp):
            if msg == 0x0010:      # WM_CLOSE
                user32.DestroyWindow(hwnd)
                return 0
            if msg == 0x0002:      # WM_DESTROY
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(WNDPROC(wndproc), ctypes.c_void_p)
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, 32512)
        wc.hbrBackground = gdi32.CreateSolidBrush(0x00FFFFFF)
        wc.lpszClassName = cls
        if not user32.RegisterClassW(ctypes.byref(wc)):
            holder["err"] = "RegisterClass 失败 %s" % ctypes.get_last_error()
            done.set()
            return
        hwnd = user32.CreateWindowExW(0, cls, "spine_win32_probe（自建）", WS_OVERLAPPEDWINDOW,
                                      80, 80, 460, 300, None, None, hinst, None)
        if not hwnd:
            holder["err"] = "CreateWindow 失败 %s" % ctypes.get_last_error()
            done.set()
            return
        user32.CreateWindowExW(0, "STATIC", "控件坐标测试", WS_CHILD | WS_VISIBLE, 24, 32, 300, 26,
                               hwnd, None, hinst, None)
        user32.CreateWindowExW(0, "BUTTON", "新会话", WS_CHILD | WS_VISIBLE, 30, 80, 220, 64,
                               hwnd, 1001, hinst, None)
        user32.CreateWindowExW(0, "EDIT", "abc", WS_CHILD | WS_VISIBLE | WS_BORDER, 30, 170, 300, 26,
                               hwnd, 1002, hinst, None)
        user32.ShowWindow(hwnd, 5)
        user32.UpdateWindow(hwnd)
        holder["hwnd"] = hwnd
        done.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=ui_thread, daemon=True).start()
    done.wait(timeout)
    hwnd = holder.get("hwnd")

    def stop():
        try:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
        except Exception:
            pass

    return (hwnd, stop) if hwnd else (None, None)


# ---------------------------------------------------------------- 主流程

def main():
    rows = []
    notes = []

    # ---- ① DSH（正在跑的，不动它）
    dsh = find_window("DeepSeek Harness", timeout=5)
    if dsh:
        r = row("DSH (Electron/Chromium)", dsh[0], dsh[1], (9223, 9222, 9333, 9300, 9230, 9229))
        rows.append(r)
    else:
        rows.append({"window": "DSH (Electron/Chromium)", "err": "没找到 DSH 窗口"})

    # ---- ② 经典 Win32（记事本替身）
    hwnd, stop = make_win32_window()
    if hwnd:
        time.sleep(1.2)
        rows.append(row("经典 Win32（自建 STATIC+BUTTON）", hwnd, "spine_win32_probe（自建）", (),
                        note="记事本一类经典 Win32 程序的替身；本会话沙箱里 notepad/charmap 拉不起来",
                        uia_retries=3))
        # 交叉核对：UIA 矩形 vs OCR 命中矩形（同一窗口）
        u = rows[-1]["uia"]
        o = rows[-1]["ocr"]
        if u.get("ok") and o.get("ok") and o.get("hit"):
            ux, uy, uw, uh = u["rect"]
            hx, hy, hw_, hh = o["hit"]["box"]
            rows[-1]["cross_check_uia_vs_ocr_px"] = [abs(ux - hx), abs(uy - hy),
                                                     abs((ux + uw) - (hx + hw_)),
                                                     abs((uy + uh) - (hy + hh))]
        stop()
    else:
        rows.append({"window": "经典 Win32（自建）", "err": "CreateWindow 失败"})

    # ---- ③ Edge
    edge_row = {"window": "Edge (Chromium 浏览器)"}
    if os.path.exists(EDGE):
        prof = os.path.join(HERE, "_edge_prof_%d" % int(time.time()))
        p = subprocess.Popen([EDGE, "--remote-debugging-port=9222", "--user-data-dir=" + prof,
                              "--no-first-run", "--no-default-browser-check", "--new-window",
                              "about:blank"])
        w = find_window("Edge", timeout=15)
        devtools_ok = False
        for _ in range(8):
            if port_open(9222):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1.0):
                        devtools_ok = True
                    break
                except Exception:
                    pass
            time.sleep(1)
        if w:
            edge_row = row("Edge (Chromium 浏览器)", w[0], w[1], PORTS_EDGE)
            if not devtools_ok:
                edge_row["note"] = "窗口在，但 DevTools 端口 9222 不应答（沙箱内 Edge 调试服务启动失败）"
        else:
            edge_row["err"] = "沙箱内 Edge 拉不起来（进程退出码 %s，无窗口）" % p.poll()
            edge_row["devtools_ok"] = devtools_ok
        try:
            p.terminate()
        except Exception:
            pass
    else:
        edge_row["err"] = "Edge 未安装: " + EDGE
    rows.append(edge_row)

    # ---- ④ 豆包
    db_row = {"window": "豆包 (Electron)"}
    if os.path.exists(DOUBAO):
        p = subprocess.Popen([DOUBAO])
        w = find_window("豆包", timeout=20)
        if w:
            db_row = row("豆包 (Electron)", w[0], w[1], PORTS_DOUBAO)
        else:
            db_row["err"] = "沙箱内拉不起窗口（进程退出码 %s）" % p.poll()
        try:
            p.terminate()
        except Exception:
            pass
    else:
        db_row["err"] = "未安装: " + DOUBAO
    rows.append(db_row)

    # ---- 冷/热对照：DSH 的 CDP 与 OCR 各跑 3 次
    if dsh:
        rep = {"window": "DSH 重复测量（热）"}
        cdp_ms = [measure_cdp(WANT, (9223,)).get("ms") for _ in range(3)]
        rep["cdp_ms"] = cdp_ms
        ocr_ms = [measure_ocr(dsh[0], WANT).get("ms") for _ in range(3)]
        rep["ocr_ms"] = ocr_ms
        rep["uia_ms"] = [measure_uia(dsh[0], WANT).get("ms") for _ in range(2)]
        rows.append(rep)

    # ---- 端口不通时的快速失败（任务判据：300ms 内返回 ok:false）
    t0 = time.perf_counter()
    closed = C.find(WANT, port=9299, timeout_ms=1500)
    rows.append({"window": "端口不通（9299 无监听）", "cdp": {
        "ok": closed.get("ok"), "ms": int((time.perf_counter() - t0) * 1000),
        "内部ms": closed.get("ms"), "how": closed.get("how"), "err": closed.get("err")}})

    data = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "want": WANT, "rows": rows, "notes": notes}
    with open(os.path.join(HERE, "坐标来源表_数据.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
