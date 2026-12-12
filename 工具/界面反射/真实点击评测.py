# -*- coding: utf-8 -*-
"""真实点击评测.py —— 在受控窗口上做真机点击，每次都带外部验证。

为什么做这个：论文里「真实点击样本 = 0」是投不了同行评审的唯一硬伤。

2026-11-22 迭代记录（两个坑，都是真的）：
  v1 目标=记事本菜单 → Win11 新版记事本没有传统菜单栏，测了个不存在的东西。
  v2 目标=菜单栏 + 整行 OCR → OCR 把「文件 编辑 帮助」合并成「文件帮期」；
     改词级 OCR 后返回**单字**（文/件/帮/期），「编辑」被认成「帮期」、帮助没认出——
     12px 高的菜单栏识别率太低。
  v3（当前）目标=**大号按钮**，验证=**读靶窗文本框里的 hit 行**（最硬的外部证据，
     不是像素差、不是返回值）。

用法：
  python 真实点击评测.py --n 12
  python 真实点击评测.py --n 12 --dry
"""
import ctypes, json, os, subprocess, sys, time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
BASE = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
SHOTDIR = os.path.join(BASE, "_tmp", "_click_eval")
TARGET_TITLE = "脊髓评测靶窗"
TARGETS = ["新建文件", "打开目录", "保存结果", "运行检查"]
# 2026-11-22：评测脚本自己修好之前那 92 条记录全是假失败（坐标缓存/窗口不在前台/句柄溢出/标题栏按钮）。
# 从现在起每条记录带 phase；统计只认 verified，buggy 段单独列。
PHASE = "verified"

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def log_event(obj):
    try:
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
        obj["ts"] = int(time.time() * 1000)
        with open(DATA, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception as e:
        print("  写日志失败:", e)


def find_target():
    u = ctypes.windll.user32
    found = []
    E = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                if TARGET_TITLE in b.value:
                    found.append(h)
        return True
    u.EnumWindows(E(cb), 0)
    if not found:
        sp = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python311", "pythonw.exe")
        subprocess.Popen([sp, os.path.join(HERE, "评测靶窗.py"), "--autoclose", "1200"])
        time.sleep(2.5)
        u.EnumWindows(E(cb), 0)
    if not found:
        return None, (0, 0)
    h = found[0]
    u.ShowWindow(h, 9)
    u.SetForegroundWindow(h)
    time.sleep(0.6)
    r = wintypes.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    return h, (r.left, r.top)


def grab(hwnd, path):
    try:
        from PIL import Image
        import numpy as np
        u = ctypes.windll.user32; g = ctypes.windll.gdi32
        # 2026-11-22：必须声明句柄类型，否则 64 位 hwnd（如 88411168）传给默认 c_int 参数时
        # 报 OverflowError: int too long to convert，抓图整段失败——12 次里 8 次被跳过。
        u.GetWindowDC.argtypes = [wintypes.HWND]; u.GetWindowDC.restype = wintypes.HDC
        u.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]; g.CreateCompatibleDC.restype = wintypes.HDC
        g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteDC.argtypes = [wintypes.HDC]
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        r = wintypes.RECT(); u.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w <= 0 or h <= 0: return None
        hdc = u.GetWindowDC(hwnd); mdc = g.CreateCompatibleDC(hdc)
        bmp = g.CreateCompatibleBitmap(hdc, w, h); g.SelectObject(mdc, bmp)
        u.PrintWindow(hwnd, mdc, 2)
        class BMI(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]
        bi = BMI(); bi.biSize = ctypes.sizeof(BMI); bi.biWidth = w
        bi.biHeight = -h; bi.biPlanes = 1; bi.biBitCount = 32
        buf = ctypes.create_string_buffer(w * h * 4)
        g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Image.fromarray(arr[:, :, ::-1]).save(path)
        g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(hwnd, hdc)
        return path
    except Exception as e:
        print("  抓图失败:", e); return None


def uia_buttons(hwnd):
    """用 UIA 拿靶窗里所有按钮的真实屏幕坐标，按「上→下、左→右」排序。"""
    import uiautomation as auto
    auto.SetGlobalSearchTimeout(2.0)
    w = auto.ControlFromHandle(hwnd)
    out = []
    def walk(c, d=0):
        if d > 6:
            return
        try:
            for ch in c.GetChildren():
                if ch.ControlTypeName == 'ButtonControl':
                    r = ch.BoundingRectangle
                    # 2026-11-22：必须按**高度**过滤掉标题栏按钮。
                    # 实测标题栏的最小化/最大化/关闭是 71×45，内容按钮是 299×144；
                    # 只用 width>40 and height>40 会把三者都放进来，而它们 y 更小、排在最前——
                    # 第一次点击就点了「最小化」，窗口被收走，后面全报「UIA 只看到 3 个按钮」。
                    if r.width() > 60 and r.height() > 80:
                        out.append((int(r.left + r.width() / 2), int(r.top + r.height() / 2)))
                walk(ch, d + 1)
        except Exception:
            pass
    walk(w)
    out.sort(key=lambda p: (round(p[1] / 40), p[0]))
    return out


def ocr_find(img_path, text):
    """整行 OCR 找按钮文字（按钮字号 20，比菜单栏可靠得多）。"""
    import importlib.util
    from PIL import Image
    p = os.path.join(HERE, "..", "win_ocr.py")
    spec = importlib.util.spec_from_file_location("oc", p)
    oc = importlib.util.module_from_spec(spec); spec.loader.exec_module(oc)
    lines = oc.ocr_pil(Image.open(img_path).convert("RGB"))
    tgt = text.replace(" ", "")
    best = None
    for l in lines:
        t = (l.get("text") or "").replace(" ", "")
        if tgt in t:
            # 取面积最小的那个（按钮本体，不是标题）
            a = l["w"] * l["h"]
            if best is None or a < best[0]:
                best = (a, l)
    if best:
        l = best[1]
        return (l["x"], l["y"], l["w"], l["h"])
    return None


HITFILE = os.path.join(BASE, "_tmp", "_click_eval", "hits.log")


def read_hits(hwnd=None, shot_path=None):
    """读靶窗写下的命中记录文件——这是最硬的外部证据。

    2026-11-22 改：原打算从界面 OCR 读 "hit: xxx"，但实测 OCR 只认出 "hit:"、
    后四个字没认出来，于是每次点击都被判失败（实际点击是成功的）。改用文件。
    """
    try:
        if not os.path.exists(HITFILE):
            return []
        with open(HITFILE, encoding="utf-8") as f:
            return [l.strip() for l in f if l.strip()]
    except Exception:
        return []


def gate_ok():
    g = subprocess.run([PY, os.path.join(HERE, "闸门.py"), "check"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return '"gate": 0' in (g.stdout or "")


def main():
    n = 8
    dry = "--dry" in sys.argv
    if "--n" in sys.argv:
        n = int(sys.argv[sys.argv.index("--n") + 1])
    hwnd, (ox, oy) = find_target()
    if not hwnd:
        print(json.dumps({"ok": False, "why": "拉不起评测靶窗"}, ensure_ascii=False)); return 2
    print("靶窗 hwnd=%s 偏移=(%d,%d) 目标=%s 次数=%d%s" % (hwnd, ox, oy, TARGETS, n, "（dry）" if dry else ""))

    ok = fail = loc_fail = 0
    for i in range(n):
        target = TARGETS[i % len(TARGETS)]
        shot = os.path.join(SHOTDIR, "cur.png")
        if not grab(hwnd, shot):
            continue
        hits_before = read_hits()
        # 2026-11-22：改用 UIA 定位（OCR 报的坐标系统性偏小，点击总打在别的按钮上）
        btns = uia_buttons(hwnd)
        if len(btns) < len(TARGETS):
            loc_fail += 1
            log_event({'kind': 'click_real', 'phase': PHASE, 'ok': False, 'stage': 'locate', 'target': target,
                       'why': 'UIA 只看到 %d 个按钮' % len(btns)})
            print('  [%d] %-6s UIA 只看到 %d 个按钮' % (i + 1, target, len(btns)))
            continue
        ax, ay = btns[TARGETS.index(target)]
        x = y = w = h = 0
        if not gate_ok():
            print("  闸门不放行，中止"); break
        u = ctypes.windll.user32
        # 2026-11-22 修（全 0 的第二个根因）：光 SetForegroundWindow 不够——
        # Windows 只让「前台进程」设前台，实测 GetForegroundWindow()==hwnd 返回 False，
        # 于是点击打到别处。用「最小化→还原」把窗口真正拉到前台（脊髓统.py 的 focus_window 同一做法）。
        if u.GetForegroundWindow() != hwnd:
            u.ShowWindow(hwnd, 6)   # SW_MINIMIZE
            time.sleep(0.25)
            u.ShowWindow(hwnd, 9)   # SW_RESTORE
            time.sleep(0.45)
        if u.GetForegroundWindow() != hwnd:
            u.SetForegroundWindow(hwnd)
            time.sleep(0.35)
        if u.GetForegroundWindow() != hwnd:
            print("  [%d] 拉不到前台，跳过" % (i + 1))
            log_event({"kind": "click_real", "phase": PHASE, "ok": False, "stage": "focus", "target": target})
            continue
        # 2026-12-06 fix-4（C2）：真点击前过提权闸（判据只有一份：坐标.elevation_gate_hwnd）
        try:
            import 提权闸 as _EG
            _el = _EG.for_point(ax, ay)
        except Exception as _e:
            _el = {"ok": False, "need_user": True, "reason": "unknown_elevation",
                   "why": "提权闸不可用（%s）" % str(_e)[:120]}
        if _el:
            print("  [%d] 提权闸拒绝（%s），跳过" % (i + 1, _el.get("reason")))
            log_event({"kind": "click_real", "phase": PHASE, "ok": False,
                       "stage": "elevation_gate", "reason": _el.get("reason"), "target": target})
            continue
        u.SetCursorPos(ax, ay); time.sleep(0.15)
        u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.05)
        u.mouse_event(0x0004, 0, 0, 0, 0); time.sleep(0.6)
        after = os.path.join(SHOTDIR, "after.png")
        grab(hwnd, after)
        hits_after = read_hits()
        gained = [h2 for h2 in hits_after if h2 not in hits_before]
        success = any(target in g for g in gained)
        if success: ok += 1
        else: fail += 1
        log_event({"kind": "click_real", "phase": PHASE, "ok": bool(success), "stage": "click", "target": target,
                   "at": [ax, ay], "box": [w, h], "gained_hits": gained[:3], "verify": "hit_line"})
        print("  [%d] %-6s @(%d,%d) %dx%d -> %s%s" % (i + 1, target, ax, ay, w, h,
              "成功" if success else "失败", ("  " + str(gained[:1])) if gained else ""))

    if not dry:
        total = ok + fail
        rate = (100.0 * ok / total) if total else 0.0
        print("\n结果：点击 %d 次，成功 %d、失败 %d、定位失败 %d；成功率 %.1f%%" % (total, ok, fail, loc_fail, rate))
        print(json.dumps({"ok": True, "n": total, "ok_count": ok, "fail": fail,
                          "locate_fail": loc_fail, "rate": round(rate, 1)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
