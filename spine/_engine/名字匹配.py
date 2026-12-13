# 生成物，勿手改；源=工具/界面反射/名字匹配.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""「这个名字算不算同一个控件」——名字判据的唯一实现（债 locate-name-match-scatter，2026-12-14）。

定位层原来至少三套口径各写一遍：
  · UIA 名字带装饰（落点回读「/确定」而缓存是「确定」）→ 先 norm 再严格相等；
  · 元素库缓存写入 / class 借线索命中 → 双向子串包含（「编辑」⊂「编辑框」）。
三处各自 strip、各自定「装饰符」集合，改一处忘另一处就会出现「缓存认它、校验不认」。

两个函数，两种问题，不要混：
  norm(v)      归一化：去首尾空白与装饰符 / \ | · • - — _，用于「同一个名字的不同写法」。
  same(a, b)   norm 后严格相等 —— 名字必须认为相同（UIA 落点回读校验用这个）。
  loose(a, b)  双向子串包含（不 norm）—— 一方是另一方的片段就算（元素库 hint / 缓存写入用这个）。

约定：调用方仍可保留一行本地别名（`_nn = norm`），但**判据本体只在这里**。
"""

DECOR = "/\\|·•-—_ "


def norm(v):
    """去空白与装饰符。UIA 名字常带装饰：落点回读可能是「/确定」而缓存是「确定」。"""
    return str(v or "").strip().strip(DECOR).strip()


def same(a, b):
    """归一化后严格相等。两边都为空时**不算相同**（空名字等于没有可核对的证据）。"""
    na, nb = norm(a), norm(b)
    return bool(na) and na == nb


def loose(a, b):
    """双向子串包含：任一方是另一方的片段就算命中。空串不算命中。"""
    sa, sb = str(a or "").strip(), str(b or "").strip()
    if not sa or not sb:
        return False
    return sa in sb or sb in sa
