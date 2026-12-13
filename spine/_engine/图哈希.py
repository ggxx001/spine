# 生成物，勿手改；源=工具/界面反射/图哈希.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""图哈希.py —— 8x8 均值哈希的唯一实现（债 flow-phash-duplicated-from-spine，2026-12-14）。

三处曾各写一份同口径代码：`序列.py:_phash`（回 "0101…" 串）、`脊髓.py:ahash`（回 bool 数组）、
`手眼.py:ahash`（回串，注释里写「与 脊髓.ahash 逐字一致」）。靠注释维持同步，一边改就静默错位：
跨模块比对图片会悄悄失效。现在算法只有这里一份，返回类型按调用方需要。

2026-12-14（同步开源时发现）：numpy/cv2 属于 [vision] 可选依赖，而本模块原来在顶层
`import cv2`，于是只要核心装（不装 vision）就会在 import 阶段炸，连 手眼 都拉不起来。
改成函数内延迟导入：缺 vision 时各函数照旧回 None（调用方本就把 None 当「读不到指纹」）。
"""
def _np_cv2():
    """拿 (numpy, cv2)；没装 vision 就回 (None, None)。"""
    try:
        import numpy as _np
        import cv2 as _cv2
        return _np, _cv2
    except Exception:
        return None, None


def _gray(img):
    if img is None:
        return None
    _np, cv2 = _np_cv2()
    if cv2 is None:
        return None
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if getattr(img, "ndim", 0) == 3 else img


def mask(img, size=8):
    """灰度图的 8x8 均值掩码（bool ndarray）：`small > small.mean()` 逐像素。图读不到回 None。"""
    try:
        _np, cv2 = _np_cv2()
        if cv2 is None:
            return None
        g = _gray(img)
        if g is None:
            return None
        s = int(size)
        small = cv2.resize(g, (s, s), interpolation=cv2.INTER_AREA)
        return small > small.mean()
    except Exception:
        return None


def bits(img, size=8):
    """同 mask()，行主序拼 "0101…" 串（默认 64 位）。"""
    m = mask(img, size)
    if m is None:
        return None
    return "".join("1" if x else "0" for x in m.flatten())


def path_bits(path, size=8):
    """按路径读灰度图再取 bits（读不到回 None）。解码口径与 脊髓.imread_u(GRAYSCALE) 相同。"""
    try:
        np, cv2 = _np_cv2()
        if cv2 is None or np is None:
            return None
        buf = np.fromfile(str(path), dtype=np.uint8)
        g = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        if g is None:
            return None
        return bits(g, size)
    except Exception:
        return None
