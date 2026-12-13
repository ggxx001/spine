# 生成物，勿手改；源=工具/界面反射/视觉定位.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
# 视觉定位.py —— YOLO 出候选框 + 只对文本行做 OCR（2026-11-29）
#
# 为什么要这么写：全屏 OCR 一次 ~4 秒，其中识别（rec）占 2.9 秒；而「每框跑一次完整
# OCR 流水线」更贵——单框固定开销 300~1200ms（实测），13 个框就要 11 秒。
# 这里改成：全窗只做一次文本检测（缩到短边 736 → ~0.5s，拿到精确行框）→ numpy 直接
# 切片裁行 → 8 线程识别、按宽度升序分块、命中即停（~0.3s）。YOLO（icon_detect，GPU
# 稳态 ~50ms）用来给命中行做归属标记（yolo+ocr / ocr_only）。
# 实测（DSH 窗口 2582×1390 找「新会话」）：稳态 1.4~1.9 秒（原全屏 OCR 7.5 秒）；
# 坐标 [121,211,115,37] 对 识屏.py 的 [121,212,112,34]，中心差 (1.5, 0.5) px。
# 首次调用要付模型加载钱（YOLO 的 CUDA 初始化 ~1.9s + OCR 引擎 ~1.2s）——常驻服务先调
# warmup()，之后就是上面那个稳态数字。
#
# 用法：
#   python 视觉定位.py --text "新会话" --window "DeepSeek Harness"
#   from 视觉定位 import locate, warmup;  warmup();  locate("新会话", window_title="DSH")
#
# 返回：{"ok","matches":[{"rect","text","score","src"}],"ms","stages","err"}
#   rect = [x, y, w, h] 屏幕物理像素
#   src: "yolo+ocr"（文本行且被 YOLO 候选框覆盖）| "ocr_only"（文本行，YOLO 没框住）

import argparse
import difflib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import 视觉契约 as VC   # 2026-12-13：预算默认值/失败分类的唯一来源（叶子模块）
import 抓屏  # 2026-12-13（sense-screenshot-three-impls）：抓屏唯一实现（叶子模块）

VIA = "locate"

_YOLO_WEIGHTS = os.path.join(BASE, "models", "OmniParser-v2", "icon_detect", "model.pt")
_IMGSZ = 1280          # YOLO 输入边长；1280 比 640 多认出 3 倍候选，稳态也只多几十毫秒
_CHUNK = 16            # 每批识别多少行
_WORKERS = 8           # 识别线程数（onnxruntime 的 Run 可并发）
_SHORT_W = 360         # 宽 ≤ 这个值算「标签行」，先认；更宽的是段落，留作回退
_MIN_SIM = 0.5         # 文字相似度门槛（与 识屏.find_text 的「包含」语义一致）
_DET_MIN_SIDE = 736    # 送文本检测的图缩到短边这么长（检测内部本来就这么算）

_C = {"yolo": None, "yolo_err": "", "ocr": None, "ocr_err": ""}


def _want_dev():
    """YOLO 用哪个设备：SPINE_VISION_DEV=cuda|cpu 强制；未设/非法值 → 有 CUDA 就 cuda（旧行为）。

    2026-12-05 加档位开关，是因为视觉搬到独立 worker 后要能明确指定跑哪一档
    （worker --dev cpu 起在没显卡的机器上、或对比两档耗时），不再由 torch 自己说了算。
    """
    want = (os.environ.get("SPINE_VISION_DEV") or "").strip().lower()
    if want == "cpu":
        return "cpu"
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _yolo():
    """懒加载 + 缓存 YOLO。首次含 CUDA 初始化（~2.4s），之后稳态 ~90ms。"""
    if _C["yolo"] is not None or _C["yolo_err"]:
        return _C["yolo"]
    try:
        from ultralytics import YOLO
        dev = _want_dev()
        _C["yolo"] = (YOLO(_YOLO_WEIGHTS), dev)
    except Exception as e:
        _C["yolo_err"] = "YOLO 加载失败：%s" % e
    return _C["yolo"]


def _ocr():
    """懒加载 + 缓存 RapidOCR（检测/识别共用同一个实例，别再新建第二个）。"""
    if _C["ocr"] is not None or _C["ocr_err"]:
        return _C["ocr"]
    try:
        from rapidocr_onnxruntime import RapidOCR
        _C["ocr"] = RapidOCR()
    except Exception as e:
        _C["ocr_err"] = "OCR 引擎加载失败：%s" % e
    return _C["ocr"]


def _ocr_dev():
    """OCR 引擎实际能用的执行设备。快速、纯本地探测 —— 用来别的进程判断这个服务值不值得问。
    注意：torch 说有 CUDA 不代表 onnxruntime 也有（被计划任务/WMI 拉起时见过：YOLO 走 GPU、
    OCR 掉回 CPU，1.3s 变 11s 还常常认不出字）。"""
    try:
        import onnxruntime as ort
        return "cuda" if "CUDAExecutionProvider" in ort.get_available_providers() else "cpu"
    except Exception as e:
        return "unknown(%s)" % repr(e)[:60]


def warmup(do_yolo=True):
    """给常驻服务用：启动时把模型和 CUDA 预热掉，之后 locate 走稳态耗时。"""
    t0 = time.time()
    _ocr()
    if do_yolo:
        y = _yolo()
        if y is not None:
            import numpy as np
            try:
                y[0].predict(np.zeros((64, 64, 3), dtype=np.uint8), imgsz=640,
                             conf=0.2, verbose=False, device=y[1])
            except Exception:
                pass
    return {"ok": not (_C["ocr_err"] or (do_yolo and _C["yolo_err"])),
            "ms": int((time.time() - t0) * 1000),
            # 判定这个进程能不能用 GPU：服务被 WMI/计划任务拉起时可能拿不到 CUDA，
            # 那时 OCR 会退回 CPU（本机实测 1.2s → 11s 且常常认不出字），调用方要据此决定用不用。
            "dev": (_yolo() or (None, "cpu"))[1],
            "ocr_dev": _ocr_dev(),
            "ocr_err": _C["ocr_err"], "yolo_err": _C["yolo_err"]}


def _box_of(window_title, box):
    if box:
        x, y, w, h = [int(v) for v in box]
        return [x, y, x + w, y + h], None
    # 2026-12-13（locate-vision-layer-imports-upper P1）：认窗下沉到 窗口.py（L1 叶子）。
    # 原来这里 `import 目标`——视觉定位 是 视觉进程.py 常驻 worker 的模型层，import 目标
    # 等于 worker 启动后把 4479 行、带 UIA/helper 的 目标.py 拖进来，还形成
    # 目标→视觉定位→目标 的环。文案保持原样（"目标.py 不可用"），只换实现来源。
    try:
        import 窗口
    except Exception as e:
        return None, "取窗口失败（目标.py 不可用）：%s" % e
    win, why = 窗口.pick_window(window_title or "")
    if not win:
        return None, why
    if win.get("minimized"):
        return None, "窗口最小化了：%s" % win.get("title")
    x, y, w, h = [int(v) for v in win["rect"]]
    return [x, y, x + w, y + h], None


def _norm_loose(s):
    """宽松归一化：去标点/空白后 lower，只用于相似度比较。

    不返回下标映射（要映射去用 识屏._norm_with_index）——两者原本同名不同义，
    2026-12-14 改名分开（债 locate-ocr-grab-norm-duplicate）。
    """
    s = str(s or "")
    for ch in " \t\r\n　:：·.,，。-—_|/\\()（）[]【】'\"“”‘’":
        s = s.replace(ch, "")
    return s.lower()


def _sim(want, text):
    a, b = _norm_loose(want), _norm_loose(text)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return min(len(a), len(b)) / float(max(len(a), len(b)))
    return difflib.SequenceMatcher(None, a, b).ratio()


def _yolo_rects(im, model, dev):
    """YOLO 候选框：返回 [[x1,y1,x2,y2,conf], ...]（图像坐标）。"""
    res = model.predict(im, imgsz=_IMGSZ, conf=0.2, iou=0.5, device=dev, verbose=False)
    b = res[0].boxes
    if b is None or len(b) == 0:
        return []
    xyxy = b.xyxy.cpu().numpy()
    conf = b.conf.cpu().numpy()
    return [[float(v[0]), float(v[1]), float(v[2]), float(v[3]), float(c)]
            for v, c in zip(xyxy, conf)]


def _crops_from_boxes(arr, boxes, pad=2):
    """按检测框直接切图（numpy 切片）。别用 eng.get_crop_img_list：它给每张做透视变换，
    116 张要 1.4 秒；切片同数量只要几毫秒，而检测框本身是轴对齐的，不需要透视校正。"""
    import numpy as np
    H, W = arr.shape[:2]
    out = []
    for b in boxes:
        x1 = int(np.floor(b[:, 0].min())) - pad
        y1 = int(np.floor(b[:, 1].min())) - pad
        x2 = int(np.ceil(b[:, 0].max())) + pad
        y2 = int(np.ceil(b[:, 1].max())) + pad
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(W, x2), min(H, y2)
        out.append(arr[y1:y2, x1:x2].copy() if x2 > x1 and y2 > y1 else None)
    return out


def _merge_rows(rects, gap=6.0, ov=0.6, h_ratio=1.5):
    """把同一行里被切断的相邻框并回去（检测常把一个标签切成「新会」+「话」两块）。
    只有竖向重叠 ≥ov、横向缝隙 ≤gap、高度相差不超过 h_ratio 倍才并，避免把相邻按钮黏一起。"""
    if not rects:
        return []
    items = [list(map(float, r)) for r in rects]
    changed = True
    while changed:
        changed = False
        items.sort(key=lambda r: (r[1], r[0]))
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                ha, hb = a[3] - a[1], b[3] - b[1]
                if ha <= 0 or hb <= 0:
                    continue
                oy = min(a[3], b[3]) - max(a[1], b[1])
                if oy / min(ha, hb) < ov:
                    continue
                if max(ha, hb) / min(ha, hb) > h_ratio:
                    continue
                g = max(b[0] - a[2], a[0] - b[2])
                if g > gap:
                    continue
                items[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                items.pop(j)
                changed = True
                break
            if changed:
                break
    return items


def _det_lines(eng, im):
    """全窗只做一次文本检测，返回行：[{rect(图内坐标), w, crop}]，已按宽度升序。

    送检测的图缩到短边 _DET_MIN_SIDE：检测内部本来就会把 min 边拉到 736，直接给大图
    只是多算像素（实测 2582×1390 要 0.9~3.1 秒，缩到 736 后 0.4~0.6 秒，框误差 ≤3px）。
    识别用的裁图仍取原分辨率，文字质量不受影响。
    """
    import numpy as np
    from PIL import Image
    W, H = im.size
    sc = 1.0
    if min(W, H) > _DET_MIN_SIDE:
        sc = _DET_MIN_SIDE / float(min(W, H))
    small = im if sc == 1.0 else im.resize((max(1, int(W * sc)), max(1, int(H * sc))),
                                           Image.BILINEAR)
    boxes, _ = eng.text_det(np.asarray(small)[:, :, ::-1])
    if boxes is None or len(boxes) == 0:
        return []
    boxes = [np.asarray(b, dtype=np.float32).reshape(-1, 2) / sc for b in boxes]
    rects = []
    for b in boxes:
        x1, y1 = float(b[:, 0].min()), float(b[:, 1].min())
        x2, y2 = float(b[:, 0].max()), float(b[:, 1].max())
        if x2 - x1 >= 6 and y2 - y1 >= 6:
            rects.append([x1, y1, x2, y2])
    rects = _merge_rows(rects)
    arr = np.asarray(im)[:, :, ::-1]
    crops = _crops_from_boxes(arr, [np.array([[r[0], r[1]], [r[2], r[3]]], dtype=np.float32)
                                    for r in rects])
    out = []
    for r, c in zip(rects, crops):
        if c is None or getattr(c, "size", 0) == 0:
            continue
        w, h = int(r[2] - r[0]), int(r[3] - r[1])
        out.append({"rect": [int(r[0]), int(r[1]), w, h], "w": w, "crop": c})
    out.sort(key=lambda q: q["w"])
    return out


def _rec_lines(eng, lines, want, deadline=None):
    """多线程识别，按块推进，遇到完全相等（sim==1）就停。返回候选 list。"""
    if not lines:
        return []
    hit = []

    def one(c):
        try:
            r, _ = eng.text_rec([c])
            return r[0] if r else ("", 0.0)
        except Exception:
            return ("", 0.0)

    ex = ThreadPoolExecutor(max_workers=_WORKERS)
    try:
        for i in range(0, len(lines), _CHUNK):
            sub = lines[i:i + _CHUNK]
            res = list(ex.map(one, [q["crop"] for q in sub]))
            for q, (txt, sc) in zip(sub, res):
                s = _sim(want, txt)
                if s >= _MIN_SIM and float(sc) >= 0.3:
                    hit.append({"rect": q["rect"], "text": str(txt),
                                "score": round(float(sc) * s, 3), "_sim": s})
            if hit and max(h["_sim"] for h in hit) >= 1.0:
                break
            if deadline and time.time() > deadline:
                break
    finally:
        ex.shutdown(wait=True)
    return hit


def _tag_src(matches, yrects):
    """把命中的文本行和 YOLO 候选框对一下：被框住标 yolo+ocr，否则 ocr_only。"""
    for m in matches:
        x, y, w, h = m["rect"]
        cx, cy = x + w / 2.0, y + h / 2.0
        covered = False
        for x1, y1, x2, y2, _c in yrects:
            inside = x1 - 4 <= cx <= x2 + 4 and y1 - 4 <= cy <= y2 + 4
            ox = max(0.0, min(x2, x + w) - max(x1, x))
            oy = max(0.0, min(y2, y + h) - max(y1, y))
            big = (ox * oy) >= 0.5 * max(1.0, w * h)
            if inside or big:
                covered = True
                break
        m["src"] = "yolo+ocr" if covered else "ocr_only"
    return matches


def _bad(out, cls, why, t_start, via=VIA):
    """失败收口：保留原来 ok:false/matches/ms/stages/err 全部字段，补 why/cls/via。
    2026-12-13：以前失败只有 err（有时是 None），三条出口的调用方各猜各的；现在一个收口。"""
    out["ok"] = False
    out["err"] = why
    out["why"] = why
    out["cls"] = cls if cls in VC.CLS else "unknown"
    out["ms"] = int((time.time() - t_start) * 1000)
    return VC.normalize(out, via=via, ms=out["ms"], cls=out["cls"])


def locate(want, window_title=None, box=None, topk=5, use_yolo=True, budget_ms=None, image=None):
    """
    在一个窗口/区域里定位文字元素。
    want: 要找的文字，如 "新会话"
    box:  [x, y, w, h] 屏幕区域；None 时按 window_title 取窗口（None/"" = 前台窗口）
    topk: 最多返回几个候选
    use_yolo: False 就跳过 YOLO（只靠 OCR，省 ~90ms）
    budget_ms: 识别阶段的时间上限，超了先返回已有命中（命中即停通常远小于它）；
               None = 视觉契约.DEFAULT_BUDGET_MS（2026-12-13：默认值收到一处）
    image: 现成 png 路径（2026-12-13 加）：给了就直接读这张图，box 当图内坐标，不截屏。
    """
    t_start = time.time()
    if budget_ms is None:
        budget_ms = VC.DEFAULT_BUDGET_MS
    stages = {"capture_ms": 0, "yolo_ms": 0, "ocr_ms": 0}
    out = {"ok": False, "matches": [], "ms": 0, "stages": stages, "err": None}

    im0 = None
    if image:
        try:
            from PIL import Image
            im0 = Image.open(image).convert("RGB")
        except Exception as e:
            return _bad(out, "bad_shape", "图读不到：%s" % e, t_start)
        bx = [0, 0, im0.size[0], im0.size[1]]
    else:
        bx, why = _box_of(window_title, box)
        if not bx or bx[0] is None:
            return _bad(out, "unreachable", why or "没取到区域", t_start)
    l, t, r, b = [int(v) for v in bx]
    if r - l < 24 or b - t < 24:
        return _bad(out, "bad_shape", "区域太小（%dx%d）" % (r - l, b - t), t_start)

    t0 = time.time()
    try:
        # 2026-12-14 债 locate-ocr-grab-norm-duplicate：_grab 薄壳已删，直接调 抓屏 的唯一实现。
        im = im0 if im0 is not None else 抓屏.抓成PIL((l, t, r, b))
    except Exception as e:
        return _bad(out, "unknown", "截屏失败：%s" % e, t_start)
    stages["capture_ms"] = int((time.time() - t0) * 1000)

    yrects = []
    if use_yolo:
        y = _yolo()
        if y is not None:
            t0 = time.time()
            try:
                yrects = _yolo_rects(im, y[0], y[1])
            except Exception as e:
                out["err"] = "YOLO 推理失败：%s" % e
            stages["yolo_ms"] = int((time.time() - t0) * 1000)

    t0 = time.time()
    eng = _ocr()
    if eng is None:
        return _bad(out, "unreachable", _C["ocr_err"] or "OCR 引擎不可用", t_start)
    lines = []
    try:
        lines = _det_lines(eng, im)
    except Exception as e:
        out["err"] = "文本检测失败：%s" % e

    # 预算只计「识别」这一段：检测慢不该把识别整段掐掉（之前就是这么漏掉命中的）
    deadline = time.time() + max(300, int(budget_ms)) / 1000.0
    short = [q for q in lines if q["w"] <= _SHORT_W]
    long_ = [q for q in lines if q["w"] > _SHORT_W]
    hits = _rec_lines(eng, short, want, deadline=deadline)
    if not hits:   # 标签行里没有，才去认段落行（段落又宽又慢，不能一上来就认）
        hits = _rec_lines(eng, long_, want, deadline=time.time() + 1.5)
    stages["ocr_ms"] = int((time.time() - t0) * 1000)

    # 坐标换成屏幕物理像素
    for h in hits:
        x, y, w, hh = h["rect"]
        h["rect"] = [l + x, t + y, w, hh]

    hits = _tag_src(hits, [[l + q[0], t + q[1], l + q[2], t + q[3], q[4]] for q in yrects])
    for h in hits:
        h.pop("_sim", None)

    seen = []
    for m in sorted(hits, key=lambda q: -q["score"]):
        cx, cy = m["rect"][0] + m["rect"][2] // 2, m["rect"][1] + m["rect"][3] // 2
        if any(abs(cx - sx) < 12 and abs(cy - sy) < 12 for sx, sy in seen):
            continue
        seen.append((cx, cy))
        out["matches"].append(m)
        if len(out["matches"]) >= int(topk or 5):
            break

    out["ok"] = bool(out["matches"])
    out["ms"] = int((time.time() - t_start) * 1000)
    if not out["ok"]:
        # 2026-12-13：没命中也要有 why/cls（not_found），不只是 err=None
        out["why"] = out.get("why") or ("没找到 %r" % want)
        out["cls"] = out.get("cls") or "not_found"
    return VC.normalize(out, via=VIA, ms=out["ms"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--window", default="")
    ap.add_argument("--rect", default="")
    ap.add_argument("--image", default="", help="现成 png；给了就不截屏（三出口对表用）")
    ap.add_argument("--topk", type=int, default=5)
    ap.add_argument("--budget-ms", type=int, default=0, help="识别预算，0=用 视觉契约.DEFAULT_BUDGET_MS")
    ap.add_argument("--repeat", type=int, default=1, help="同一进程内连跑几次（看缓存后的稳态耗时）")
    ap.add_argument("--no-yolo", action="store_true")
    ap.add_argument("--warmup", action="store_true", help="先预热模型再计时")
    a = ap.parse_args()
    box = [int(x) for x in a.rect.split(",")] if a.rect else None
    if a.warmup:
        print(json.dumps(warmup(do_yolo=not a.no_yolo), ensure_ascii=False))
    outs = []
    for _i in range(max(1, a.repeat)):
        r = locate(a.text, window_title=a.window, box=box, topk=a.topk, use_yolo=not a.no_yolo,
                   budget_ms=(a.budget_ms or None), image=(a.image or None))
        outs.append(r)
        print(json.dumps(r, ensure_ascii=False))
    last = outs[-1]
    st = last["stages"]
    print("【%s】稳态 %d ms（截屏 %d / YOLO %d / OCR %d）%s" % (
        "命中 %d 处" % len(last["matches"]) if last["ok"] else "没命中",
        last["ms"], st["capture_ms"], st["yolo_ms"], st["ocr_ms"],
        ("｜首次 %d ms" % outs[0]["ms"]) if len(outs) > 1 else ""))
    return 0 if last["ok"] else 9


if __name__ == "__main__":
    sys.exit(main())
