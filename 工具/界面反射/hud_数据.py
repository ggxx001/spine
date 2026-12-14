# -*- coding: utf-8 -*-
"""HUD 数据层（唯一一份）：事件 → 框（逻辑坐标 + 该框自己那台屏的 scale）与延迟。

为什么要单独一份（2026-12-13 fix-hud-unify）
--------------------------------------------------------------------------
`hud真流.py` 原来自己算 `rect/SCALE`（SCALE = 1.5 写死），`hud试作.py` 自己写死 `*1.5`。
换目录、换屏、多屏不同缩放时框会整体错位，而且没有任何报错路径会告诉人「常量猜错了」。
现在「从哪读、怎么换算」只在这里存在。

坐标口径
--------------------------------------------------------------------------
* 事件里 `target_rect` 是 **[x,y,w,h] 物理像素**（DWM 可见框口径，见 事件流.py:28）。
* 事件里 `at.logical` / `at.physical` 是落点两套坐标（事件流.py:194 `at_of`）。
* `坐标.py` 在 `monitors()` 里第一次调用就 `ensure_aware("pmv2")`，之后的 `scale_for_rect`
  是**实测**缩放（本机 = 1.5）。换算一律按实测，不按常量。
* 换不出逻辑坐标时**不许静默猜**：`box_of()` 返回 `ltrb=None`、`src="unknown"`，
  并记一行 WARNING 说明缺什么；调用方据此**不画框**。

路径
--------------------------------------------------------------------------
事件流一律走 `事件流.EV_PATH()`（`SPINE_EV_PATH` 可改），延迟账本落在事件流同目录，
不再写死 `D:\嘎嘎大鱼\运行\...`。
"""
import json
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 事件流

log = logging.getLogger("hud数据")


# ---------------------------------------------------------------- 路径

def ev_path():
    """事件流路径：唯一来源 事件流.EV_PATH()（尊重 SPINE_EV_PATH）。"""
    return 事件流.EV_PATH()


def lat_path():
    """延迟账本：跟事件流同目录，不再写死绝对路径。"""
    return os.path.join(os.path.dirname(os.path.abspath(ev_path())), "hud延迟.jsonl")


# ---------------------------------------------------------------- 形状

def rect4(v):
    """[x,y,w,h] → (l,t,r,b)；形状不对返回 None（不猜）。"""
    if not isinstance(v, (list, tuple)) or len(v) < 4:
        return None
    try:
        x, y, w, h = [float(t) for t in v[:4]]
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, x + w, y + h)


def _pt2(v):
    if not isinstance(v, (list, tuple)) or len(v) < 2:
        return None
    try:
        x, y = float(v[0]), float(v[1])
    except (TypeError, ValueError):
        return None
    return (x, y)


# ---------------------------------------------------------------- 实测缩放

def _scale_rect(rect_physical):
    """实测缩放：先问 坐标.scale_for_rect（按矩形找屏），失败再问 scale_at（按点）。

    返回 (scale|None, 来源说明)。这里**不读任何常量**。
    """
    if rect_physical is None:
        return None, "没有物理矩形"
    try:
        import 坐标
    except Exception as e:                      # 没有 坐标.py 就没法实测
        return None, "import 坐标 失败：%s" % e
    try:
        s = float(坐标.scale_for_rect(rect_physical))
        if s > 0:
            return s, "坐标.scale_for_rect(实测)"
    except Exception as e:
        log.debug("scale_for_rect 失败：%s", e)
    try:
        cx = (rect_physical[0] + rect_physical[2]) / 2.0
        cy = (rect_physical[1] + rect_physical[3]) / 2.0
        s = float(坐标.scale_at(cx, cy))
        if s > 0:
            return s, "坐标.scale_at(实测)"
    except Exception as e:
        log.debug("scale_at 失败：%s", e)
    return None, "坐标 两个接口都没给出 scale"


def scale_for_point_logical(x, y):
    """给一个**逻辑**坐标点找它所在那台屏的实测 scale（试作的假数据用）。

    做法：把各屏 rect/scale 折成逻辑范围再判断；都不落在里面时才退回
    `坐标.scale_at`（按物理点猜，记日志说明用了哪条路）。
    """
    try:
        import 坐标
        for m in 坐标.monitors():
            l, t, r, b = m["rect"]
            s = float(m["scale"])
            if s <= 0:
                continue
            if l / s <= x < r / s and t / s <= y < b / s:
                return s, "坐标.monitors(逻辑点落屏)"
    except Exception as e:
        log.debug("monitors 失败：%s", e)
    try:
        import 坐标
        s = float(坐标.scale_at(x, y))
        if s > 0:
            log.info("hud 假数据点 (%s,%s) 不落在任何屏的逻辑范围里，按物理点取 scale=%s", x, y, s)
            return s, "坐标.scale_at(按物理点猜)"
    except Exception:
        pass
    return None, "取不到 scale"


# ---------------------------------------------------------------- 事件 → 框

def box_of(ev):
    """一条事件 → 框。返回 {"ltrb": (l,t,r,b) 逻辑 或 None, "scale": s 或 None,
    "src": 来源, "why": 缺什么}。

    取值顺序（有就用，没有就 next，全没有就 unknown 不画）：
      1) 事件自带逻辑矩形（target.rect_logical / target.lrect，若将来写流补上）
      2) target_rect（物理）÷ 实测 scale
      3) target.rect（物理）÷ 实测 scale
    """
    if not isinstance(ev, dict):
        return {"ltrb": None, "scale": None, "src": "unknown", "why": "不是 dict"}

    tg = ev.get("target") if isinstance(ev.get("target"), dict) else {}

    lg = rect4(tg.get("rect_logical") or tg.get("lrect"))
    if lg:
        s, _src = scale_for_logical_rect(lg)
        return {"ltrb": lg, "scale": s, "src": "target.rect_logical(事件自带)", "why": ""}

    phys = rect4(ev.get("target_rect")) or rect4(tg.get("rect"))
    if phys is None:
        log.info("hud 坐标 unknown trace=%s verb=%s：事件没给 target_rect",
                 ev.get("trace"), ev.get("verb"))
        return {"ltrb": None, "scale": None, "src": "unknown",
                "why": "no target_rect"}

    s, src = _scale_rect(phys)
    if not s:
        log.warning("hud 坐标 unknown trace=%s verb=%s：实测 scale 拿不到（%s），不画框",
                    ev.get("trace"), ev.get("verb"), src)
        return {"ltrb": None, "scale": None, "src": "unknown",
                "why": "no measured scale: %s" % src}

    ltrb = (phys[0] / s, phys[1] / s, phys[2] / s, phys[3] / s)
    log.debug("hud box trace=%s src=%s scale=%s phys=%s → logical=%s",
              ev.get("trace"), src, s, phys, ltrb)
    return {"ltrb": ltrb, "scale": s, "src": src, "why": ""}


def scale_for_logical_rect(ltrb):
    """逻辑矩形 → 该矩形所在屏的实测 scale（用中心点找屏，找不到就用它自己的宽高反推 1.0）。"""
    cx = (ltrb[0] + ltrb[2]) / 2.0
    cy = (ltrb[1] + ltrb[3]) / 2.0
    s, src = scale_for_point_logical(cx, cy)
    if s:
        return s, src
    log.warning("hud 逻辑矩形 %s 取不到 scale，按 1.0 画（会偏小），来源=%s", ltrb, src)
    return 1.0, "1.0(兜底，已记日志)"


def point_of(ev):
    """事件落点 → (逻辑 x,y 或 None, 来源)。优先 at.logical，其次 at.physical÷实测。"""
    at = ev.get("at") if isinstance(ev.get("at"), dict) else {}
    lg = _pt2(at.get("logical"))
    if lg:
        return lg, "at.logical(事件自带)"
    ph = _pt2(at.get("physical"))
    if ph:
        s, src = _scale_rect((ph[0], ph[1], ph[0] + 1, ph[1] + 1))
        if s:
            return (ph[0] / s, ph[1] / s), "at.physical÷%s" % src
        log.warning("hud 落点 %s 只有物理坐标且取不到 scale，落点记 unknown", ph)
        return None, "unknown(no scale)"
    return None, "unknown(no at)"


# ---------------------------------------------------------------- 读事件流

def size_of(path):
    try:
        return os.path.getsize(path)
    except Exception:
        return 0


def read_since(path, pos):
    """从 pos 读到文件尾，返回 (事件列表, 新 pos)。被截断时 pos 归零重读。"""
    size = size_of(path)
    if size < pos:
        pos = 0                                  # 被截断 / 换了文件
    if size <= pos:
        return [], pos
    with open(path, "rb") as f:
        f.seek(pos)
        chunk = f.read(size - pos)
    evs = []
    for line in chunk.decode("utf-8", "ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            evs.append(json.loads(line))
        except Exception:
            continue
    return evs, size


def tail(path, n):
    """读末尾 n 行事件（不开窗的 --dry 用）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            back = min(f.tell(), 65536 * max(1, n))
            f.seek(-back, os.SEEK_END)
            raw = f.read()
    except Exception as e:
        log.warning("读 %s 失败：%s", path, e)
        return []
    out = []
    for line in raw.decode("utf-8", "ignore").splitlines()[-n:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


# ---------------------------------------------------------------- 延迟账本

def log_latency(rec):
    """延迟记录追加到事件流同目录的 hud延迟.jsonl（原 LAT 的等价物）。"""
    p = lat_path()
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:
        log.warning("延迟写 %s 失败：%s", p, e)
    return p


# ---------------------------------------------------------------- 假数据档（试作 --fake）

def fake_box(x, y, w, h):
    """试作假数据：逻辑矩形 + 该矩形所在屏的实测 scale。"""
    ltrb = (float(x), float(y), float(x + w), float(y + h))
    s, src = scale_for_point_logical((ltrb[0] + ltrb[2]) / 2.0, (ltrb[1] + ltrb[3]) / 2.0)
    if not s:
        log.warning("试作假数据取不到 scale，按 1.0 画")
        s, src = 1.0, "1.0(兜底，已记日志)"
    return {"ltrb": ltrb, "scale": s, "src": "fake:" + src, "why": ""}


def fake_card(state):
    """试作假数据：卡片文案。与合并前 hud试作.py:81-83 的演示文案逐字一致。"""
    return ([("定位", "L1w → cdp"), ("闸门", "passed · 6.4s"),
             ("落点", "225, 229"), ("倍率", "1.5×")]
            if state == "ok" else
            [("原因", "no_effect"), ("闸门", "passed · 6.4s"),
             ("落点", "225, 229"), ("重试", "1 / 3")])
