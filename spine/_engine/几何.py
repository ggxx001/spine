# 生成物，勿手改；源=工具/界面反射/几何.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""几何.py —— 矩形关系的唯一实现（iou / 中心点包含 / 覆盖率）

2026-12-14（locate-iou-three-copies）：iou 原来在 场景.py:145、区块.py:175、读屏.py:255 各一份。
三份写法不同（场景版夹 max(0,…)、区块/读屏版早退 iw/ih<=0 再算），但**行为等价**——
3000 组随机矩形实测三份结果零差异（零面积框也一致：iw/ih<=0 早退与 union==0 返回 0.0 是同一件事）。
现在只有这一份；调用方 `from 几何 import iou`。

两个「包含」语义不同，别混（名字分开就是为了不混）：
  contains(outer, inner)   inner 的**中心点**落在 outer 里（场景.py 判归属用）
  inside(a, b, th=0.95)    a 与 b 的交集 >= a 自身面积的 th 倍，即 a 被 b 基本盖住（区块.py 判父子用）

调用方：
  from 几何 import iou, contains, inside, area
"""

IOU_DUP = 0.9     # 「两块重叠超过这个比例就是同一个块」——场景.py 的去重口径
COVER = 0.95      # 「a 有这么多面积被 b 盖住」——区块.py 的父子口径
# 两档不同不是笔误：上面那档问「是不是同一块」，下面那档问「是不是我父子」，问题不同。


def area(r):
    """矩形 (x, y, w, h) 的面积。"""
    return r[2] * r[3]


def iou(a, b):
    """两个矩形 (x, y, w, h) 的交并比；并集为 0（含零面积框）时返回 0.0。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def contains(outer, inner):
    """inner 的**中心点**是否落在 outer 里（场景.py 的归属口径）。"""
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    cx, cy = ix + iw / 2, iy + ih / 2
    return ox <= cx <= ox + ow and oy <= cy <= oy + oh


def inside(a, b, th=COVER):
    """a 与 b 的交集是否 >= a 自身面积的 th 倍（区块.py 的父子口径）。"""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = min(ax + aw, bx + bw) - max(ax, bx)
    ih = min(ay + ah, by + bh) - max(ay, by)
    return iw > 0 and ih > 0 and iw * ih >= aw * ah * th


def center(r):
    """矩形中心点 (x, y)。矩形一律 [x, y, w, h]。"""
    return (r[0] + r[2] / 2.0, r[1] + r[3] / 2.0)


def has_point(r, x, y, pad=0):
    """点是否落在矩形内（pad 向外放宽）。"""
    return (r[0] - pad) <= x <= (r[0] + r[2] + pad) and (r[1] - pad) <= y <= (r[1] + r[3] + pad)


def center_dist(a, b):
    """两个矩形中心的欧氏距离。"""
    ax, ay = center(a)
    bx, by = center(b)
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
