# 生成物，勿手改；源=工具/界面反射/识屏.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# 识屏.py —— 屏幕文字的本地识别（2026-11-28 加，给自绘区/图片字兜底）
# 为什么要有它：UIA 和 CDP 都读不到「画在 canvas 里的字」（同花顺 K 线/盘口、截图、图片按钮），
# 而这类界面以前只能靠模板匹配猜位置。这里用本地 OCR 把一块屏幕区域变成「文字 + 框」，
# 上层（脊髓统.py 的 find/verify）就能按可见文本找落点、按文本验结果。
#
# 2026-11-30：加 Windows 自带 OCR 快路（winsdk）。同一张 2593×1401 的 DSH 窗口，
# Windows OCR 297ms / 64 行，RapidOCR 3–4 秒——差一个数量级，慢 OCR 是 find 超时的主因之一。
# 另外 PrintWindow 失败（UWP/Chromium 常见）时退回截屏幕，而不是直接回「0 行」。
#
# 用法：
#   python 识屏.py --window 计算器            # 整窗识别，打印 JSON
#   python 识屏.py --rect 0,0,800,600         # 指定屏幕区域
#   python 识屏.py --window 计算器 --text 7   # 只报含「7」的行
#   python 识屏.py --window 设置 --engine rapid   # 指定引擎（auto|windows|rapid）
#
# 依赖：rapidocr_onnxruntime（本地模型，不联网、不花钱）；winsdk（Windows OCR，可选但优先）。

import 文字相似 as _文字相似
import argparse
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import 视觉契约 as VC   # 2026-12-13：超时单一来源 + 失败分类（叶子模块，不 import 业务模块）
import 抓屏  # 2026-12-13（sense-screenshot-three-impls）：抓屏唯一实现（叶子模块）

# 本出口的回执标记（三出口统一用 via 区分：子进程 / 常驻服务 / 模板通道）
VIA = "ocr-cli"
_ENGINE = None
_ENGINE_ERR = ""
_WIN_ENGINE = None
_WIN_ENGINE_ERR = ""

# 低置信门槛：低于它不丢，只标 low_confidence（--by ocr 显式调用时才这么用）。
# 与 视觉定位.py 的 _MIN_SIM = 0.5 同口径。
# 2026-12-12（review-3 C1）：这个数只是逐条「标而不丢」的标注线，**不判点不点**；
# 「有没有把握」的唯一实现是 把握._low_conf（把握线 = 0.90，数字只在 把握.py），见 _low_conf_fn()。
# 名字也不再叫 LOW_CONF_SCORE——留着那个名字，静态守护（_测试_把握单一源_20261212）
# 就分不清「第二条把握线」和「引擎侧标注线」，谁都能再并一套阈值进来说它只是标注。
KEEP_LOW_LINE = 0.5

_LOWF = None


def _low_conf_fn():
    """判把握的唯一实现（`把握._low_conf`）的进程内缓存引用。

    2026-12-12（review-3 C1）：识屏 逐条标注 low_confidence 也要走同一处，不再自己比数字。
    2026-12-13（locate-vision-layer-imports-upper P1）：实现搬到 把握.py（叶子），
    这里不再 `from 脊髓统 import`——那会把 784KB 的 CLI 整个拖进 OCR 进程（L3 → L1 反向）。
    取不到就返回 None——调用方 fail-closed（标成没把握），不许退回到本地再写一套阈值。"""
    global _LOWF
    if _LOWF is None:
        try:
            from 把握 import _low_conf as _f
            _LOWF = _f
        except Exception:
            return None
    return _LOWF


def _low_conf(d, min_score=None):
    """本模块对外的唯一判把握出口：转调 `脊髓统._low_conf`（全库唯一实现）。

    2026-12-12（review-3 C1）：保留这个名字，是为了让静态守护
    （`_测试_把握单一源_20261212.py`）能一眼数出「识屏 确实在问同一处」；
    取不到实现就 fail-closed 返回 True（当成没把握），绝不退回本地比数字。"""
    _f = _low_conf_fn()
    if _f is None:
        return True
    return bool(_f(d, min_score=min_score))


def _disabled():
    """引擎强制不可用（测试注入用）：SPINE_OCR_ENGINE=none/off 或 SPINE_OCR_DISABLE=1。
    故意做成环境变量而不是代码开关：不假绿这条判据必须能在不碰源码的情况下复现。"""
    v = os.environ.get("SPINE_OCR_ENGINE", "").strip().lower()
    if v in ("none", "off", "disabled", "disable", "no", "0"):
        return True
    d = os.environ.get("SPINE_OCR_DISABLE", "").strip().lower()
    return d in ("1", "true", "yes", "on")


def _engine():
    """懒加载 RapidOCR 引擎（一次加载，进程内复用）。"""
    global _ENGINE, _ENGINE_ERR
    if _disabled():
        _ENGINE_ERR = "OCR 引擎被禁用（SPINE_OCR_ENGINE=none / SPINE_OCR_DISABLE=1）"
        return None
    if _ENGINE is not None:
        return _ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception as e:  # 没装就如实说，不假装能识别
        _ENGINE_ERR = "没装 rapidocr_onnxruntime：%s" % e
        return None
    try:
        _ENGINE = RapidOCR()
    except Exception as e:
        _ENGINE_ERR = "OCR 引擎加载失败：%s" % e
        return None
    return _ENGINE


def _win_engine():
    """Windows 自带 OCR（winsdk）。语言跟系统用户配置走，中文环境是 zh-Hans-CN。"""
    global _WIN_ENGINE, _WIN_ENGINE_ERR
    if _disabled():
        _WIN_ENGINE_ERR = "OCR 引擎被禁用（SPINE_OCR_ENGINE=none / SPINE_OCR_DISABLE=1）"
        return None
    if _WIN_ENGINE is not None:
        return _WIN_ENGINE
    try:
        from winsdk.windows.media.ocr import OcrEngine
    except Exception as e:
        _WIN_ENGINE_ERR = "没装 winsdk：%s" % e
        return None
    try:
        eng = OcrEngine.try_create_from_user_profile_languages()
        if eng is None:
            _WIN_ENGINE_ERR = "Windows OCR 没有可用语言包（系统没装 OCR 语言）"
            return None
        _WIN_ENGINE = eng
    except Exception as e:
        _WIN_ENGINE_ERR = "Windows OCR 加载失败：%s" % e
        return None
    return _WIN_ENGINE


def _engine_choice():
    """auto：有 Windows OCR 就用它（快 10 倍），没有退 RapidOCR；也可用环境变量强制。
    none/off：引擎强制不可用 → 返回 "none"，由 ocr_box 直接回 ocr_unavailable（不假绿、不兜底）。"""
    if _disabled():
        return "none"
    v = os.environ.get("SPINE_OCR_ENGINE", "auto").strip().lower()
    if v in ("windows", "win"):
        return "windows"
    if v in ("rapid", "rapidocr"):
        return "rapid"
    return "windows" if _win_engine() is not None else "rapid"


def capture_window(hwnd):
    """把窗口画到内存里再识别，而不是截屏幕 —— 走 PrintWindow，被遮挡的窗口也能拿到自己的画面。

    2026-12-13（sense-screenshot-three-impls）：抓屏收成 抓屏.py 的唯一实现；这里保留原来的
    返回形状：(im, meta) 或 (None, why字符串)。PrintWindow 接口级失败时仍回
    state="unknown" / via="printwindow-failed" 的 dict（调用方按这个 key 判未知）。
    不再 SetForegroundWindow 重试、也不退回整屏截图——读一眼不该改前台、也不该改画面归属。
    """
    r = 抓屏.抓(hwnd=hwnd, as_pil=True)
    if r["ok"]:
        return r["img"], {"ms": r["ms"], "size": r["size"], "via": "printwindow",
                          "rect": (r["meta"] or {}).get("window_rect")}
    if r["kind"] == "no_screen":
        return None, r["why"]
    return None, {"ok": False, "state": "unknown", "via": "printwindow-failed",
                  "kind": r["kind"], "printwindow": False, "size": r["size"],
                  "note": r["why"]}


def _ocr_windows(im, min_score=0.0):
    """Windows OCR。返回 [{text, score, box, center, words}]（坐标相对 im 左上角）。
    中文会按字加空格（'新 会 话'），所以匹配前统一去空白；words 用来还原每个词的框。"""
    from winsdk.windows.foundation import AsyncStatus
    from winsdk.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winsdk.windows.security.cryptography import CryptographicBuffer
    eng = _win_engine()
    if eng is None:
        return None, _WIN_ENGINE_ERR
    rgba = im.convert("RGBA")
    w, h = rgba.size
    data = rgba.tobytes()
    try:
        buf = CryptographicBuffer.create_from_byte_array(bytearray(data))
    except TypeError:
        buf = CryptographicBuffer.create_from_byte_array(list(data))
    sb = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.BGRA8, int(w), int(h))
    # winsdk 的 IAsyncOperation 在这里不能直接给 asyncio.run（不是 coroutine），
    # 用「轮询 status + get_results」同步等，2ms 一查，失败如实抛。
    op = eng.recognize_async(sb)
    _lim = float(VC.TIMEOUT_S["ocr_engine"])          # 2026-12-13：原来硬写 8.0，改成契约里那一处
    t_end = time.time() + _lim
    while op.status == AsyncStatus.STARTED:
        if time.time() > t_end:
            raise TimeoutError("Windows OCR %.0f 秒没回" % _lim)
        time.sleep(0.002)
    if op.status != AsyncStatus.COMPLETED:
        raise RuntimeError("Windows OCR 失败（status=%s）" % op.status)
    res = op.get_results()
    items = []
    for line in res.lines:
        words = []
        for wd in line.words:
            r = wd.bounding_rect
            l, t = int(r.x), int(r.y)
            ww, hh = int(r.width), int(r.height)
            words.append({"text": str(wd.text), "box": [l, t, ww, hh]})
        if not words:
            continue
        l = min(x["box"][0] for x in words)
        t = min(x["box"][1] for x in words)
        r2 = max(x["box"][0] + x["box"][2] for x in words)
        b2 = max(x["box"][1] + x["box"][3] for x in words)
        ww, hh = r2 - l, b2 - t
        items.append({"text": str(line.text), "score": 1.0,
                      "box": [l, t, ww, hh], "center": [l + ww // 2, t + hh // 2],
                      "words": words})
    items.sort(key=lambda x: (x["box"][1], x["box"][0]))
    return items, None


def _fail_from(meta, via=VIA, ms=None):
    """把库里的失败 meta（str 或 dict）折成契约回执 {ok:false, why, cls}，不删 meta 里原有键。
    2026-12-13：以前 ocr_box 失败只回 None + str/dict，三条出口各写一份兼容；现在只有一个折法。"""
    base = dict(meta) if isinstance(meta, dict) else {"why": str(meta or "识别失败")}
    base["ok"] = False
    if "why" not in base:
        base["why"] = base.get("reason") or base.get("note") or "识别失败"
    cls = None
    if base.get("reason") == "ocr_unavailable" or base.get("via") == "printwindow-failed":
        cls = "unreachable"          # 引擎没装/加载失败/拿不到窗口画面：都不是「没找到」
    elif "区域太小" in str(base.get("why")):
        cls = "bad_shape"
    return VC.normalize(base, via=via, ms=ms, cls=cls)


def ocr_box(box, min_score=0.45, hwnd=None, engine=None, image=None):
    """识别屏幕区域 box=(l,t,r,b)，返回 [{text, score, box:[l,t,w,b], center:[x,y]}]（屏幕物理像素）。
    给了 hwnd 就用窗口自身画面（被遮挡也准）；否则截屏幕。
    给了 image（png 路径）就直接读这张图——box 当图内坐标用（2026-12-13 加：
    三条出口要能拿同一张现成截图跑，不许为了对表去新截屏）。
    engine: auto（默认，Windows OCR 优先）/ windows / rapid。"""
    if image:
        from PIL import Image
        try:
            im = Image.open(image).convert("RGB")
        except Exception as e:
            return None, {"ok": False, "why": "图读不到：%s" % e, "cls": "bad_shape",
                          "via": "image", "image": str(image)}
        box = [int(x) for x in (box or [0, 0, im.size[0], im.size[1]])]
        ox, oy = 0, 0                 # 图内坐标即回执坐标，不叠加屏幕偏移
        imeta = {"via": "image", "rect": box, "size": [im.size[0], im.size[1]]}
    else:
        box = [int(x) for x in box]
        ox, oy = box[0], box[1]
    if hwnd and not image:
        im, imeta = capture_window(hwnd)
        if im is None:
            return None, imeta
        # 窗口画面是整个窗口；调用方给的 box 可能只是其中一块 → 按屏幕坐标裁出来
        wr = imeta.get("rect") or [0, 0, im.size[0], im.size[1]]
        cx, cy = box[0] - wr[0], box[1] - wr[1]
        cw, ch = box[2] - box[0], box[3] - box[1]
        if cw > 0 and ch > 0 and (cx or cy or cw != im.size[0] or ch != im.size[1]):
            try:
                im = im.crop((max(0, cx), max(0, cy), max(1, cx + cw), max(1, cy + ch)))
                ox, oy = box[0], box[1]
            except Exception:
                pass
    elif not image:
        w, h = box[2] - box[0], box[3] - box[1]
        if w < 8 or h < 8:
            return [], "区域太小"
        # 2026-12-14 债 locate-ocr-grab-norm-duplicate：原来这里是本文件的 _grab 薄壳，
        # 与 视觉定位._grab 各一份、都只转发 抓屏.抓成PIL。薄壳去掉，直接调唯一实现。
        im = 抓屏.抓成PIL(tuple(box))
        imeta = {"via": "screen", "rect": box}
    t0 = time.time()
    choice = engine if engine in ("windows", "rapid") else _engine_choice()
    if choice == "none":
        # 不假绿：引擎被强制关掉时如实回「不可用」，调用方必须把它报成 ocr_unavailable，
        # 不许退回 UIA/网页判定成功（2026-12-12 spec 第 3 条）。
        return None, {"ok": False, "state": "unavailable", "reason": "ocr_unavailable",
                      "engine": "none", "via": imeta.get("via"),
                      "err": "OCR 引擎被禁用（SPINE_OCR_ENGINE=none / SPINE_OCR_DISABLE=1）"}
    items = None
    errs = []
    via = imeta.get("via")
    if choice == "windows":
        try:
            items, werr = _ocr_windows(im)
            if items is None:
                errs.append("windows: %s" % werr)
        except Exception as e:
            errs.append("windows: %s" % e)
    if not items and choice == "windows" and engine != "windows":
        errs.append("windows: 读到 0 行")
        items = None
    if items is None:
        eng = _engine()
        if eng is None:
            return None, _ENGINE_ERR if not errs else ("%s; %s" % ("; ".join(errs), _ENGINE_ERR))
        try:
            out, _elapse = eng(im)
        except Exception as e:
            return None, "OCR 识别失败：%s" % ("; ".join(errs + [str(e)]))
        items = []
        for row in out or []:
            # rapidocr 返回 [box(4点), text, score]
            try:
                pts, text, score = row[0], row[1], float(row[2])
            except Exception:
                continue
            if not text:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            l = int(min(xs))
            t = int(min(ys))
            ww = int(max(xs) - min(xs))
            hh = int(max(ys) - min(ys))
            items.append({"text": str(text), "score": round(score, 3),
                          "box": [l, t, ww, hh], "center": [l + ww // 2, t + hh // 2]})
        items.sort(key=lambda x: (x["box"][1], x["box"][0]))
        choice = "rapid"
    # 统一到屏幕坐标 + 过滤低分（Windows OCR 没有分数，给 1.0）
    out_items = []
    for it in items:
        if float(it.get("score", 1.0)) < min_score:
            continue
        it2 = dict(it)
        l, t, ww, hh = it["box"]
        it2["box"] = [ox + l, oy + t, ww, hh]
        it2["center"] = [ox + l + ww // 2, oy + t + hh // 2]
        if it.get("words"):
            it2["words"] = [{"text": x["text"],
                             "box": [ox + x["box"][0], oy + x["box"][1], x["box"][2], x["box"][3]]}
                            for x in it["words"]]
        out_items.append(it2)
    return out_items, {"ms": int((time.time() - t0) * 1000), "n": len(out_items), "via": via,
                       "engine": choice, "errs": errs or None}


def _norm_with_index(t):
    """归一化并**记住下标**：返回 (去空白后的串, 规范下标→原下标)。

    与 视觉定位._norm_loose 不是同一个东西——那个只去标点+lower 用来比相似度，
    这个多返回一张下标映射，供 _sub_center 在原始 OCR 行里定位词框（债
    locate-ocr-grab-norm-duplicate：同名不同义已改名，防止互相误用）。
    """
    """去空白并给出「规范化字符 → 原字符下标」的映射（Windows OCR 中文按字加空格）。"""
    s = str(t or "")
    idx = [i for i, ch in enumerate(s) if not ch.isspace()]
    return "".join(s[i] for i in idx), idx


def _sub_center(it, want):
    """一行 OCR 里挤着好几个词时（「文件编辑渲染窗口帮助」），按字符位置估目标词的中心。
    直接取整行中心会点到隔壁菜单——2026-11-29 Blender 实测点「文件」弹出来的是「渲染」。
    有 words（Windows OCR）时按词的框取并集，比按比例估准。"""
    t = str(it.get("text", "")).strip()
    nline, _ = _norm_with_index(t)
    nwant, _ = _norm_with_index(want)
    if not nwant or nline == nwant:
        return it["center"]
    i = nline.find(nwant)
    if i < 0:
        return it["center"]
    words = it.get("words") or []
    if words:
        # 把 words 拼成原文，找到目标词覆盖的字符区间 → 取相交词的框并集
        pos = 0
        spans = []
        for wd in words:
            wt = str(wd["text"])
            spans.append((pos, pos + len(wt), wd["box"]))
            pos += len(wt)
        _, idx = _norm_with_index(t)
        lo = idx[i] if i < len(idx) else 0
        hi = idx[i + len(nwant) - 1] + 1 if i + len(nwant) - 1 < len(idx) else len(t)
        hit = [bx for (a, b, bx) in spans if b > lo and a < hi]
        if hit:
            l = min(b[0] for b in hit)
            tp = min(b[1] for b in hit)
            r = max(b[0] + b[2] for b in hit)
            bt = max(b[1] + b[3] for b in hit)
            return [(l + r) // 2, (tp + bt) // 2]
    l, tp, ww, hh = it["box"]
    n = max(1, len(nline))
    x0 = l + ww * (i / n)
    x1 = l + ww * ((i + len(nwant)) / n)
    return [int(round((x0 + x1) / 2)), tp + hh // 2]


def find_text(box, want, exact=False, min_score=0.45, hwnd=None, engine=None,
              keep_low=False, floor=0.0, image=None):
    """在一块区域里找文字：返回 (命中项 list, meta)。exact=True 要整行相等，否则包含。
    比较前统一去空白，所以「新会话」能对上 OCR 的「新 会 话」。
    命中项的 center 已按目标词在行内的位置换算，可以直接当落点用。

    keep_low=True（--by ocr 显式要文字时用）：低于 min_score 的候选不丢，
    门槛降到 floor，命中项带 low_confidence（由 脊髓统._low_conf 判，标注线 KEEP_LOW_LINE）。
    默认 False 时行为与以前完全一致（低分在 ocr_box 阶段就滤掉），
    这样 verify --by ocr 等既有调用方的门槛不变。"""
    eff_min = float(floor) if keep_low else float(min_score)
    items, meta = ocr_box(box, min_score=eff_min, hwnd=hwnd, engine=engine, image=image)
    if items is None:
        return None, meta
    nwant, _ = _norm_with_index(str(want or "").strip())
    if not nwant:
        return [], meta
    hits = []
    for it in items:
        nline, _ = _norm_with_index(it["text"])
        # 2026-12-14（locate-ocr-engine-singletons）：非精确档的统一命中判据在 文字相似.hit；
        # exact 档仍按去空白后的严格相等（那是「找一个字不差的名字」，不能放宽）。
        ok = (nline == nwant) if exact else _文字相似.hit(nline, nwant)
        if not ok:
            continue
        it2 = dict(it)
        if keep_low:
            # 2026-12-12（review-3 C1）：逐条「标而不丢」也不在这里比数字——问 脊髓统._low_conf
            # 同一处（min_score 传引擎侧标注线，语义仍是「标而不丢」，判据 5 的口径不变）。
            # 判不了就当没把握（fail-closed），不在这里留第二套阈值。
            it2["low_confidence"] = _low_conf({"source": "ocr", "score": it.get("score"),
                                               "n_hits": 1}, min_score=KEEP_LOW_LINE)
        if nline != nwant:
            it2["center"] = _sub_center(it, want)
            it2["sub"] = {"row": it["text"], "at": nline.find(nwant), "of": len(nline)}
        hits.append(it2)
    return hits, meta


def _win_box(title):
    # 2026-12-13（locate-vision-layer-imports-upper P1）：认窗下沉到 窗口.py（L1 叶子），
    # 不再 import 目标.py（L2）——识屏 只是要看窗口矩形，不该把 UIA/helper 整条链拉起来。
    import 窗口 as W
    w, why = W.pick_window(title or "")
    if not w:
        return None, why
    l, t, ww, hh = w["rect"]          # pick_window 给的是 [左,上,宽,高]，这里统一成 [左,上,右,下]
    return [int(l), int(t), int(l) + int(ww), int(t) + int(hh)], None


def main():
    t0 = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", default="")
    ap.add_argument("--hwnd", type=int, default=0)
    ap.add_argument("--rect", default="")
    ap.add_argument("--image", default="")     # 2026-12-13：直接读现成 png（三出口对表用，不新截屏）
    ap.add_argument("--text", default="")
    ap.add_argument("--exact", action="store_true")
    ap.add_argument("--min-score", type=float, default=0.45)
    ap.add_argument("--engine", default="auto", choices=["auto", "windows", "rapid"])
    a = ap.parse_args()
    box = None
    if a.image:
        box = [int(x) for x in a.rect.split(",")] if a.rect else None
    elif a.rect:
        box = [int(x) for x in a.rect.split(",")]
    elif a.window:
        box, err = _win_box(a.window)
        if not box:
            r = VC.fail("unreachable", err, ms=int((time.time() - t0) * 1000), via=VIA)
            print(json.dumps(r, ensure_ascii=False))
            return 1
        if not a.hwnd:                     # 按窗口截（被遮挡/出屏也读得到），别退回整屏
            try:
                import 窗口 as _W
                _w2, _ = _W.pick_window(a.window)
                a.hwnd = int((_w2 or {}).get("hwnd") or 0)
            except Exception:
                a.hwnd = 0
    else:
        r = VC.fail("bad_shape", "要 --window / --rect / --image", via=VIA)
        print(json.dumps(r, ensure_ascii=False))
        return 2
    eng = None if a.engine == "auto" else a.engine

    def _ms():
        return int((time.time() - t0) * 1000)

    if a.text:
        hits, meta = find_text(box, a.text, exact=a.exact, min_score=a.min_score, engine=eng,
                               hwnd=(a.hwnd or None) if not a.image else None,
                               image=(a.image or None))
        if hits is None:
            r = _fail_from(meta, ms=_ms())
            print(json.dumps(r, ensure_ascii=False))
            return 1
        if not hits:
            # 2026-12-13：以前这里 ok:false 却没有 why；现在 not_found + 原字段都留着
            r = VC.fail("not_found", "没找到 %r" % a.text, ms=_ms(), via=VIA)
            r.update({"n": 0, "hits": [], "meta": meta, "box": box})
            print(json.dumps(r, ensure_ascii=False))
            return 9
        r = VC.normalize({"ok": True, "n": len(hits), "hits": hits[:8], "meta": meta,
                          "box": box}, via=VIA, ms=_ms())
        print(json.dumps(r, ensure_ascii=False))
        return 0
    items, meta = ocr_box(box, min_score=a.min_score, engine=eng,
                          hwnd=(a.hwnd or None) if not a.image else None,
                          image=(a.image or None))
    if items is None:
        r = _fail_from(meta, ms=_ms())
        print(json.dumps(r, ensure_ascii=False))
        return 1
    r = VC.normalize({"ok": True, "box": box, "meta": meta, "items": items[:40]},
                     via=VIA, ms=_ms())
    print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
