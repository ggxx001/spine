# 生成物，勿手改；源=工具/界面反射/画面判据.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""画面判据：ROI/整屏「变没变」的三个容器级判据 + 单帧区域判据。

2026-12-14（act-handeye-god-module 第二刀）：从 手眼.py 搬出。它们只依赖 numpy（+ cv2 可选），
不读策略文件、不碰元素库、不发 HTTP——所以能独立测、独立调。手眼.py 保留同名转发。

**口径别混**：这里是「像素级粗判」，回答「画面动没动」；`画面差.py` 是另一套（mask/stats 的
几何口径，回答同一问题的另一种算法）；`点到位.py --expect` 才是「点对了没」的判据。
三者的阈值表见 交接\\画面变没变-判据表.md。
"""
import os

import numpy as np

# 参数默认取 researcher 实测可用区间中值（交接\\反射-研究推进-20261124.md）：
#   面积阈值 800 px（可用区间 (84,1680]）、窗口占比 0.0015（可用区间 (0.00025,0.00292]）。
# 每次现读 env，同进程改 env 立即生效（原来在 手眼.py 模块级定值，改 env 要重启进程）。
def MIN_BLOB():
    return int(os.environ.get("SHRE_MIN_BLOB") or 800)


def RATIO():
    return float(os.environ.get("SHRE_JUDGE_RATIO") or 0.0015)


def PIXEL_THRESH():
    return int(os.environ.get("SHRE_JUDGE_DELTA") or 12)


def changed_coarse_paths(a_path, b_path, pixel_thresh=12, ratio_thresh=0.01):
    """路径版「有没有变」：桌面上一直有桌宠/别的窗口在动，实测静止两帧也有 ~0.28% 像素差，
       所以阈值取 1%（低于这个的差别分不出来——真要判「点对了」必须用 点到位.py --expect）。
       2026-11-20 红队第二轮：原来把 capture() 返回的**路径字符串**当图像传进来，直接 AttributeError。
      2026-11-25（t29-2）：**点击判据别再走这个 1%**——它是整屏比例，2560x1368 上等于 35020px，
      600x400 客户区里 1680px 的真变化永远判不到（t5 B 类 0/30 的根）。点击主路改走
      changed_coarse_roi（ROI 面积口径）；这个函数留给「整屏粗看」类调用。"""
    import numpy as _np
    import cv2 as _cv
    if not a_path or not b_path:
        return True
    try:
        a = _cv.imdecode(_np.fromfile(a_path, dtype=_np.uint8), _cv.IMREAD_COLOR)
        b = _cv.imdecode(_np.fromfile(b_path, dtype=_np.uint8), _cv.IMREAD_COLOR)
    except Exception:
        return True
    if a is None or b is None or a.shape != b.shape:
        return True
    d = _np.abs(a.astype(_np.int16) - b.astype(_np.int16)).max(axis=2)
    return bool((d > pixel_thresh).mean() > ratio_thresh)

def changed_coarse(a, b, pixel_thresh=12, ratio_thresh=0.002, min_pixels=24):
    """粗判「有没有变」：占比过阈 或 变化的像素数≥24（小目标也能被抓到）。
       注意这是**粗信号**，要判定「点对了」请用 点到位.py --expect。"""
    if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
        return True
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    mask = (d > pixel_thresh)
    return bool(mask.mean() > ratio_thresh or int(mask.sum()) >= min_pixels)

def changed_coarse_roi(a_path, b_path, roi, pixel_thresh=12, min_blob=None, ratio_thresh=None):
    """ROI 口径的变化判定（2026-11-25 t29-2 修）。

    旧口径 changed_coarse_paths 的 1% 是**整屏**比例：2560x1368 上等于 35020px 阈值，
    600x400 客户区里 1680px 的真变化（t5 B 类）永远到不了线——这就是 B 类 0/30 漏检的根。
    新口径：只裁 ROI（默认 = 点击点所在窗口客户区），面积和占比都按 ROI 算；
    ratio_thresh=None 时取 JUDGE_RATIO（默认 0.0015，可用 SHRE_JUDGE_RATIO 覆盖），
    ratio_thresh=0 时保留「blob ≥ min_blob 就算变」的老语义。
    返回 (changed, info)，info 回显全部参数与 ROI 来源，便于对账。
    """
    import numpy as _np
    import cv2 as _cv
    min_blob = JUDGE_MIN_BLOB if min_blob is None else int(min_blob)
    ratio_thresh = JUDGE_RATIO if ratio_thresh is None else float(ratio_thresh)
    info = {"judge": "roi", "roi": [int(v) for v in roi], "min_blob": min_blob,
            "ratio_thresh": ratio_thresh, "pixel_thresh": pixel_thresh}
    if not a_path or not b_path:
        info.update({"changed": True, "why": "缺图路径，保守算变了"})
        return True, info
    try:
        a = _cv.imdecode(_np.fromfile(a_path, dtype=_np.uint8), _cv.IMREAD_COLOR)
        b = _cv.imdecode(_np.fromfile(b_path, dtype=_np.uint8), _cv.IMREAD_COLOR)
    except Exception:
        a = b = None
    if a is None or b is None or a.shape != b.shape:
        info.update({"changed": True, "why": "读不到图或尺寸不一致，保守算变了"})
        return True, info
    h, w = a.shape[:2]
    x0, y0, x1, y1 = [int(v) for v in roi]
    x0, x1 = max(0, min(x0, w)), max(0, min(x1, w))
    y0, y1 = max(0, min(y0, h)), max(0, min(y1, h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        info.update({"changed": True, "why": "ROI 越界（%s）" % ([x0, y0, x1, y1],)})
        return True, info
    ca = a[y0:y1, x0:x1]
    cb = b[y0:y1, x0:x1]
    changed, sub = region_judge(_np.ascontiguousarray(ca), _np.ascontiguousarray(cb),
                                (0, 0, x1 - x0, y1 - y0), pixel_thresh, min_blob, ratio_thresh)
    info.update(sub)
    info["roi"] = [x0, y0, x1, y1]
    info["judge"] = "roi"
    return changed, info

def region_judge(a, b, roi, pixel_thresh=None, min_blob=None, ratio_thresh=None):
    """单帧区域判据：ROI 内逐像素差 > pixel_thresh 的最大连通域面积 ≥ min_blob 且占 ROI 比 ≥ ratio_thresh。
    返回 (changed, info)。info 里所有参数都回显，便于日志对齐口径。"""
    pixel_thresh = PIXEL_THRESH() if pixel_thresh is None else pixel_thresh
    min_blob = MIN_BLOB() if min_blob is None else min_blob
    ratio_thresh = RATIO() if ratio_thresh is None else ratio_thresh
    info = {"judge": "region", "roi": [int(v) for v in roi], "min_blob": int(min_blob),
            "ratio_thresh": ratio_thresh, "pixel_thresh": pixel_thresh}
    if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
        info.update({"changed": True, "why": "拿不到图或尺寸不一致，保守算变了"})
        return True, info
    h, w = a.shape[:2]
    x0, y0, x1, y1 = [int(v) for v in roi]
    x0, x1 = max(0, min(x0, w)), max(0, min(x1, w))
    y0, y1 = max(0, min(y0, h)), max(0, min(y1, h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        info.update({"changed": True, "why": "ROI 越界（%s）" % ([x0, y0, x1, y1],)})
        return True, info
    d = np.abs(a[y0:y1, x0:x1].astype(np.int16) - b[y0:y1, x0:x1].astype(np.int16)).max(axis=2)
    mask = d > pixel_thresh
    roi_px = int(mask.shape[0] * mask.shape[1])
    blob, method = 0, "pixel.sum"
    try:
        import cv2
        n, lab, stats, cents = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
        for i in range(1, n):
            blob = max(blob, int(stats[i, cv2.CC_STAT_AREA]))
        method = "cv2.blob"
    except Exception:
        blob = int(mask.sum())
    ratio = blob / float(roi_px) if roi_px else 0.0
    changed = bool(blob >= min_blob and ratio >= ratio_thresh)
    info.update({"changed": changed, "blob": int(blob), "ratio": round(ratio, 6),
                 "roi_px": roi_px, "method": method,
                 "roi_wh": [x1 - x0, y1 - y0]})
    return changed, info

