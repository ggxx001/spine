# 生成物，勿手改；源=工具/界面反射/抓屏.py；生成=工具/同步开源.py
"""抓屏.py —— 「把屏幕上某块地方取成像素」的**唯一实现**（2026-12-13，条目 sense-screenshot-three-impls）。

## 为什么要收

改之前，同一件事有三套实现，失败原因各不相同，而且各自只回一个「没拿到」：

  ① 判据验收.py:325 `_抓帧(矩形)`      GDI BitBlt + GetDIBits → 失败一律 `None`
  ② 手眼.py:142     `_grab_image()`    PIL ImageGrab，重试 1 次 + 降级主屏 → 失败 `None`
  ③ 识屏.py:149     `capture_window()` PrintWindow(PW_RENDERFULLCONTENT) → 失败 `(None, why字符串)`
  （另有 感官.py:786 `grab_screen()` 同类 BitBlt，失败**抛 RuntimeError**；
    脊髓统.py:5414 `_grab_region_gdi()` 失败回 None；序列.py:1096 `_grab()` 失败回 None。）

于是判据看到「取不到」时说不清是「屏幕上没这块」「全黑」「旧帧」还是「接口失败」。
现在只有这一个叶子模块，四种失败各有 kind，调用方保留自己原来的返回形状。

## kind 语义（只此四种失败 + ok）

  ok        拿到了，内容可用
  no_screen 屏幕上没有那么一块：矩形越出虚拟屏 / 窗口已最小化 / 句柄不存在
  black     取到了，但整块 RGB 全为 0（DRM/独占显存/硬件加速表面拍成黑）
  stale     取到了，但与上一帧逐字节相同，且调用方声明「期望变化」（缓存没刷新）
  api_fail  抓图接口本身失败：GetDC/GetWindowRect/BitBlt/PrintWindow/GetDIBits 返回失败或抛异常

`ok` 只在 kind=="ok" 时为 True；`black`/`stale` 仍会带回 `img`（调用方要像素还是能拿到），
只是 `ok=False` —— 「拿到了但不能当有效证据」。

## 失败判定的边界（写清楚，免得下次又各猜一套）

- `no_screen` 与 `api_fail` 的分界：**问得到答案**（矩形不在屏内 / 窗口最小化 / 句柄无效）→
  no_screen；**问不到答案**（GDI 调用返回 0、句柄给了但 PrintWindow 不响应）→ api_fail。
- `black` 用「整块 RGB 全为 0」判，不掺 alpha：GDI 32bpp 的 alpha 字节未定义（BitBlt 常给 0），
  拿它判黑会把所有 BitBlt 结果都判成黑。真的纯黑内容会同样命中，`allow_black=True` 可放行。
- `stale` 必须由调用方**声明期望变化**（`expect_change=True` 或传 `prev=`）才可能返回；
  默认永不返回 —— 静止桌面连续两帧相同是正常现象，不能算缓存没刷新。

## 能力保留

`hwnd=` 走 PrintWindow，能抓被遮挡/后台窗口自己的画面（这是 识屏.capture_window 独有的能力）；
不传 hwnd 走 BitBlt 抓屏幕区域（快，4~5ms）。两条路都在这一个函数里，用参数表达。

## 坐标空间（实测，别想当然）

box 是**调用进程自己 DPI 感知下**的屏幕像素。同一台机器上：

  判据验收.py 进程（无 DPI 感知）  虚拟屏 = 0,0,1707,960
  手眼.py 进程（pywinauto 调过 SetProcessDpiAwareness） 虚拟屏 = 0,0,2560,1440

所以同一个 `[0,0,16,16]` 在两个进程里对应**不同的物理区域**——这正是改前 ImageGrab 那两套与
BitBlt 那几套互相对不上的原因之一。`meta["screen"]` 会带回本进程当前的虚拟屏矩形，需要跨进程
对坐标时用它换算，不要假定 1707。
"""
from __future__ import annotations
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")

import ctypes
from ctypes import wintypes
import hashlib
import threading
import time

__all__ = ["抓", "抓成PIL", "抓哈希", "KINDS"]

KINDS = ("ok", "no_screen", "black", "stale", "api_fail")

_LAST = {}          # key -> 上一帧 hash（只为 stale 判定，不缓存像素）
_LAST_EXPECT = {}   # key -> 上一帧是否「声明了期望变化」；只有连续两次都声明才比 stale


# ---------------------------------------------------------------- Win32 绑定
class _BIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class _BMI(ctypes.Structure):
    _fields_ = [("bmiHeader", _BIH), ("bmiColors", ctypes.c_uint32 * 3)]


_BOUND = [False]


def _bind():
    """64 位下句柄必须显式声明：默认 restype=c_int 会把 HDC/HBITMAP 截成 32 位。"""
    if _BOUND[0]:
        return
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    u.GetDC.restype = ctypes.c_void_p
    u.GetDC.argtypes = [ctypes.c_void_p]
    u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    u.GetWindowDC.restype = ctypes.c_void_p
    u.GetWindowDC.argtypes = [ctypes.c_void_p]
    u.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    # 用 wintypes.RECT 而不是 c_long*4：ctypes.windll.user32 是全进程共享对象，
    # 别的模块（识屏.py 等）会把 GetWindowRect 声明成 LP_RECT；两边形状不一致时
    # 后绑的那次会把先绑的顶掉，调用当场 TypeError。声明成同一个 LP_RECT 谁也顶不坏。
    u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
    u.IsWindow.restype = ctypes.c_int
    u.IsWindow.argtypes = [ctypes.c_void_p]
    u.IsIconic.restype = ctypes.c_int
    u.IsIconic.argtypes = [ctypes.c_void_p]
    u.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    u.PrintWindow.restype = ctypes.c_int
    u.GetSystemMetrics.restype = ctypes.c_int
    u.GetSystemMetrics.argtypes = [ctypes.c_int]
    g.CreateCompatibleDC.restype = ctypes.c_void_p
    g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    g.DeleteDC.argtypes = [ctypes.c_void_p]
    g.CreateCompatibleBitmap.restype = ctypes.c_void_p
    g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    g.SelectObject.restype = ctypes.c_void_p
    g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    g.DeleteObject.argtypes = [ctypes.c_void_p]
    g.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
    g.BitBlt.restype = ctypes.c_int
    g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                            ctypes.c_void_p, ctypes.POINTER(_BMI), ctypes.c_uint]
    g.GetDIBits.restype = ctypes.c_int
    _BOUND[0] = True


def _virtual_screen():
    """(l, t, r, b) 虚拟屏 —— 副屏在左/上时 l/t 是负数。取不到返回 None。"""
    u = ctypes.windll.user32
    l, t = int(u.GetSystemMetrics(76)), int(u.GetSystemMetrics(77))
    w, h = int(u.GetSystemMetrics(78)), int(u.GetSystemMetrics(79))
    if w <= 0 or h <= 0:
        return None
    return (l, t, l + w, t + h)


def _bits_to_rgb(mdc, bmp, w, h):
    """GetDIBits → (h, w, 3) uint8 RGB。失败返回 (None, why)。"""
    import numpy as np
    g = ctypes.windll.gdi32
    buf = ctypes.create_string_buffer(w * h * 4)
    bi = _BMI()
    bi.bmiHeader.biSize = ctypes.sizeof(_BIH)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h        # 负 = 自上而下，行序与人眼一致，省一次翻转
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0    # BI_RGB
    got = g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    if got != h:
        return None, "GetDIBits 只回 %s/%s 行（接口失败）" % (got, h)
    arr = np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, w, 4)
    return arr[:, :, 2::-1].copy(), ""      # BGRA → RGB


def _norm_box(box):
    """4 元组 → 整数四元组；形状不对返回 (None, why)。"""
    if box is None:
        return None, ""
    try:
        v = [int(x) for x in box]
    except Exception as e:
        return None, "矩形不可解析：%r（%s）" % (box, e)
    if len(v) != 4:
        return None, "矩形要 4 个数（l,t,r,b），收到 %d 个" % len(v)
    return tuple(v), ""


# ---------------------------------------------------------------- 唯一取像素入口
def _取像素(box, hwnd):
    """真正碰 GDI/PrintWindow 的地方 —— 全模块只有这一处。

    返回 (arr|None, meta, kind, why)。kind 只会是 ok / no_screen / api_fail；
    black 与 stale 在 抓() 里按内容判（要拿到像素才判得了）。
    `_取像素` 可被测试替换（自证里的四种故障桩就换它）。
    """
    import numpy as np
    _bind()
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    vs = _virtual_screen()

    if hwnd is not None:
        # ---------- 路 A：PrintWindow，抓窗口自己的画面（被遮挡也能抓） ----------
        try:
            h = int(hwnd) & 0xFFFFFFFF
        except Exception:
            return None, {}, "no_screen", "句柄不可解析：%r" % (hwnd,)
        if not h:
            return None, {}, "no_screen", "句柄为空（0）——没有可抓的窗口"
        if not u.IsWindow(h):
            return None, {}, "no_screen", "句柄 0x%X 已失效（窗口不存在/已关闭）" % h
        if u.IsIconic(h):
            return None, {}, "no_screen", "窗口 0x%X 已最小化（没有可截的客户区）" % h
        rc = wintypes.RECT()
        if not u.GetWindowRect(h, ctypes.byref(rc)):
            return None, {}, "api_fail", "GetWindowRect 失败（句柄在但问不到矩形）"
        wl, wt, wr, wb = int(rc.left), int(rc.top), int(rc.right), int(rc.bottom)
        w, hh = wr - wl, wb - wt
        if w < 2 or hh < 2:
            return None, {}, "no_screen", "窗口矩形退化（%dx%d）——没有可截的画面" % (w, hh)
        hdc = u.GetWindowDC(h)
        if not hdc:
            return None, {}, "api_fail", "GetWindowDC 失败（拿不到窗口 DC）"
        mdc = bmp = None
        try:
            mdc = g.CreateCompatibleDC(hdc)
            bmp = g.CreateCompatibleBitmap(hdc, w, hh)
            if not mdc or not bmp:
                return None, {}, "api_fail", "CreateCompatibleDC/Bitmap 失败"
            g.SelectObject(mdc, bmp)
            if not u.PrintWindow(h, mdc, 2):    # PW_RENDERFULLCONTENT
                return None, {}, "api_fail", (
                    "PrintWindow 返回 0（窗口不响应 WM_PRINT / DPI 归属不一致）")
            arr, why = _bits_to_rgb(mdc, bmp, w, hh)
            if arr is None:
                return None, {}, "api_fail", why
        finally:
            if bmp:
                g.DeleteObject(bmp)
            if mdc:
                g.DeleteDC(mdc)
            u.ReleaseDC(h, hdc)
        meta = {"via": "printwindow", "window_rect": [wl, wt, wr, wb], "size": [w, hh]}
        if box is not None:
            bl, bt, br, bb = box
            # box 是屏幕坐标；换成窗口内坐标再裁
            cl, ct = max(bl, wl), max(bt, wt)
            cr, cb = min(br, wr), min(bb, wb)
            if cr - cl < 1 or cb - ct < 1:
                return None, meta, "no_screen", (
                    "矩形 %r 与窗口 %r 无交集（窗口可能在别的屏/已移走）" % (list(box), [wl, wt, wr, wb]))
            arr = arr[ct - wt:cb - wt, cl - wl:cr - wl]
            meta["crop"] = [cl, ct, cr, cb]
        return arr, meta, "ok", ""

    # ---------- 路 B：BitBlt 抓屏幕区域 ----------
    if vs is None:
        return None, {}, "api_fail", "GetSystemMetrics 给不出虚拟屏尺寸"
    if box is None:
        bl, bt, br, bb = vs
    else:
        bl, bt, br, bb = box
    w, hh = br - bl, bb - bt
    if w < 1 or hh < 1:
        return None, {}, "no_screen", "矩形退化（%dx%d），没有面积可抓" % (w, hh)
    il, it = max(bl, vs[0]), max(bt, vs[1])
    ir, ib = min(br, vs[2]), min(bb, vs[3])
    if ir - il < 1 or ib - it < 1:
        return None, {}, "no_screen", (
            "矩形 [%d,%d,%d,%d] 完全在虚拟屏 %r 之外" % (bl, bt, br, bb, list(vs)))
    hdc = u.GetDC(None)
    if not hdc:
        return None, {}, "api_fail", "GetDC(0) 失败（屏幕 DC 拿不到）"
    mdc = bmp = None
    try:
        mdc = g.CreateCompatibleDC(hdc)
        bmp = g.CreateCompatibleBitmap(hdc, w, hh)
        if not mdc or not bmp:
            return None, {}, "api_fail", "CreateCompatibleDC/Bitmap 失败"
        g.SelectObject(mdc, bmp)
        if not g.BitBlt(mdc, 0, 0, w, hh, hdc, bl, bt, 0x00CC0020):
            return None, {}, "api_fail", "BitBlt 返回 0（屏幕 DC 被占用 / 显卡驱动拒绝）"
        arr, why = _bits_to_rgb(mdc, bmp, w, hh)
        if arr is None:
            return None, {}, "api_fail", why
    finally:
        if bmp:
            g.DeleteObject(bmp)
        if mdc:
            g.DeleteDC(mdc)
        u.ReleaseDC(None, hdc)
    meta = {"via": "bitblt", "box": [bl, bt, br, bb], "size": [w, hh],
            "screen": list(vs), "clipped": (il, it, ir, ib) != (bl, bt, br, bb)}
    return arr, meta, "ok", ""


# ---------------------------------------------------------------- 对外的唯一入口
def 抓(box=None, *, hwnd=None, timeout=None, expect_change=False, prev=None,
      as_pil=False, allow_black=False):
    """把屏幕上某块地方取成像素。**全仓唯一入口**。

    box      (l, t, r, b) 屏幕物理像素；None = 整个虚拟屏。给了 hwnd 时 box 仍按屏幕坐标解释，
             会换算成窗口内坐标再裁（窗口在别的屏也能对上）。
    hwnd     给了就走 PrintWindow（能抓后台/被遮挡窗口自己的画面）；不给走 BitBlt 屏幕区域。
    timeout  秒。GDI 是同步阻塞调用，超时只能靠工作线程兜：到点回 api_fail，不静默等下去。
    expect_change / prev
             声明「这次期望画面变化」。给了才可能返回 kind="stale"（与上一帧逐字节相同）；
             不给永远不判 stale（静止桌面两帧相同是正常的）。
    as_pil    True 时 img 给 PIL.Image，否则给 (h, w, 3) uint8 RGB 数组。
    allow_black
             True 时全黑也算 ok（调用方明确知道这块本来就该是黑的）。

    返回 dict：
      {"ok": bool, "img": array|PIL|None, "why": str, "kind": KINDS,
       "hash": sha256(RGB bytes)|None, "box": [...], "size": [w,h], "via": str,
       "ms": int, "meta": {...}}
    """
    t0 = time.perf_counter()
    out = {"ok": False, "img": None, "why": "", "kind": "api_fail", "hash": None,
           "box": None, "size": None, "via": None, "ms": 0, "meta": {}}

    bx, why_bad = _norm_box(box)
    if why_bad:
        out.update({"kind": "no_screen", "why": why_bad, "box": list(box) if box else None})
        out["ms"] = int((time.perf_counter() - t0) * 1000)
        return out
    out["box"] = list(bx) if bx else None

    def _work():
        return _取像素(bx, hwnd)

    if timeout is not None and float(timeout) > 0:
        slot = {}

        def _run():
            try:
                slot["r"] = _work()
            except BaseException as e:        # 线程里抛什么都得带回去，不许丢
                slot["e"] = e
        th = threading.Thread(target=_run, daemon=True)
        th.start()
        th.join(float(timeout))
        if th.is_alive():
            out.update({"kind": "api_fail",
                        "why": "抓屏 %.2fs 没回（GDI 卡住/显卡驱动无响应）" % float(timeout)})
            out["ms"] = int((time.perf_counter() - t0) * 1000)
            return out
        if "e" in slot:
            out.update({"kind": "api_fail", "why": "抓屏抛异常：%s" % (slot["e"],)})
            out["ms"] = int((time.perf_counter() - t0) * 1000)
            return out
        arr, meta, kind, why = slot.get("r", (None, {}, "api_fail", "没有结果"))
    else:
        try:
            arr, meta, kind, why = _work()
        except Exception as e:
            arr, meta, kind, why = None, {}, "api_fail", "抓屏抛异常：%s" % (e,)

    out["meta"] = meta or {}
    out["via"] = (meta or {}).get("via")

    if kind != "ok" or arr is None:
        out.update({"kind": kind if kind in KINDS else "api_fail", "why": why or "抓不到"})
        out["ms"] = int((time.perf_counter() - t0) * 1000)
        return out

    h, w = arr.shape[:2]
    out["size"] = [int(w), int(h)]
    raw = arr.tobytes()
    digest = hashlib.sha256(raw).hexdigest()
    out["hash"] = digest

    # ---- black：整块 RGB 全 0。alpha 不参与（GDI 32bpp 的 alpha 未定义） ----
    try:
        all_black = not arr.any()
    except Exception:
        all_black = False
    if all_black and not allow_black:
        out.update({"kind": "black", "img": _as_pil(arr) if as_pil else arr,
                    "why": "取到了但整块 RGB 全为 0（%dx%d）——DRM/独占显存/硬件加速表面常这样；"
                           "确认这块本来就该黑就传 allow_black=True" % (w, h)})
        out["ms"] = int((time.perf_counter() - t0) * 1000)
        return out

    # ---- stale：只在调用方声明期望变化时判，静态桌面两帧相同不算旧帧 ----
    # 而且要比的是「上一次也声明了期望变化」的那一帧：新开的比较链第一帧只立基线，
    # 不能拿几秒前一次普通抓图当「上一帧」——那不是缓存没刷新，是两次不相干的事。
    key = ("hwnd", int(hwnd) & 0xFFFFFFFF) if hwnd is not None else ("screen", tuple(bx or ()))
    prev_hash = None
    if prev is not None:
        prev_hash = prev
    elif expect_change and _LAST_EXPECT.get(key):
        prev_hash = _LAST.get(key)
    _LAST[key] = digest
    _LAST_EXPECT[key] = bool(expect_change or prev is not None)
    if (expect_change or prev is not None) and prev_hash and prev_hash == digest:
        out.update({"kind": "stale", "img": _as_pil(arr) if as_pil else arr,
                    "why": "与上一帧逐字节相同（hash=%s…）且调用方声明期望变化——"
                           "可能是缓存没刷新，也可能是画面真的没动；要区分请隔一段时间再抓一次"
                           % digest[:12]})
        out["ms"] = int((time.perf_counter() - t0) * 1000)
        return out

    out.update({"ok": True, "kind": "ok", "img": _as_pil(arr) if as_pil else arr,
                "why": "ok（%s，%dx%d%s）" % (out["via"] or "?", w, h,
                                             "，全黑但已 allow_black" if all_black else "")})
    out["ms"] = int((time.perf_counter() - t0) * 1000)
    return out


def _as_pil(arr):
    from PIL import Image
    return Image.fromarray(arr, "RGB")


def 抓成PIL(box=None, **kw):
    """便捷包装：成功给 PIL.Image，失败给 None（要 why/kind 就直接调 抓）。"""
    kw["as_pil"] = True
    r = 抓(box, **kw)
    return r["img"] if r["ok"] else None


def 抓哈希(box=None, **kw):
    """便捷包装：成功给 sha256(RGB)，失败给 None（判据比帧用）。"""
    r = 抓(box, **kw)
    return r["hash"] if r["ok"] else None


def client_roi(x, y):
    """点击点所在顶层窗口的客户区 (x0,y0,x1,y1)，物理像素。
    返回 (roi, roi_src, window_title)；取不到就退回整屏并标 roi_src="screen"（不装作拿到了 ROI）。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        hwnd = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        root = u.GetAncestor(hwnd, 2)   # GA_ROOT
        if root:
            hwnd = root
        rc = wintypes.RECT()
        if not u.GetClientRect(hwnd, ctypes.byref(rc)):
            raise ValueError("GetClientRect failed")
        w, h = rc.right - rc.left, rc.bottom - rc.top
        if w <= 0 or h <= 0:
            raise ValueError("empty client rect")
        tl = wintypes.POINT(0, 0)
        u.ClientToScreen(hwnd, ctypes.byref(tl))
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(hwnd, buf, n + 2)
        return (tl.x, tl.y, tl.x + w, tl.y + h), "client", buf.value
    except Exception:
        try:
            sw, sh = ImageGrab.grab(all_screens=True).size
        except Exception:
            sw, sh = 2560, 1440
        return (0, 0, sw, sh), "screen", ""
