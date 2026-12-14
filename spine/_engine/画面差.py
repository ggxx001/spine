# 生成物，勿手改；源=工具/界面反射/画面差.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""画面差.py —— 「这两帧算不算变了」的唯一实现（债 core-pixel-diff-clones，2026-12-14）。

来由：同一件事原来在 `脊髓统.py` 里写了两套判据、阈值各一份——
  · `_changed_points(im0, im1, cap=64, thr=18)`：变化的像素坐标 + 采样说明；
  · `_img_diff(im0, im1, min_ratio=0.0015, min_block=12, near=None)`：比例/包围盒双判据，
    阈值 18 硬编码在 `point()` 里，另有近/远分区；
  · `region_cmd` 的 `--tol` 默认 12 又是第三个数。
同一块屏幕在不同动词里可能得出相反结论（12 与 18 的差正好落在一批低对比度变化上）。

本模块只做像素算术，不做业务判断：
  · `THR_PIXEL` 是「一个像素算不算变了」的默认亮度差（18/255，约 7%）；调用方要更松/更严自己传；
  · `mask()` 出二值掩膜（尺寸不符给 None，不猜）；
  · `stats()` 出 {changed_px, ratio, bbox=[l,t,w,h], size, significant}；
  · `points()` 出变化点坐标 + 采样说明（等距抽点 + 包围盒铺格，两种都留，免得小浮层被抽点错过）。
阈值 12 与 18 的差别不是笔误而是两个用途（`--tol` 是给人调的抗噪档，`THR_PIXEL` 是判「变没变」的
默认线），所以只统一默认值，不强行统一所有调用方。
"""

from PIL import ImageChops

__all__ = ["THR_PIXEL", "MIN_RATIO", "MIN_BLOCK", "MIN_PX", "mask", "stats", "points", "significant"]

#: 一个像素「算变了」的默认亮度差（0-255）。两处旧实现都用 18。
THR_PIXEL = 18
#: 变化像素占全图比例达到多少算「显著」（0.15%）。
MIN_RATIO = 0.0015
#: 变化包围盒至少多大才算「显著」（12×12，2026-11-28 从 28 调下来：
#: 「远处变化 #0→#1」只改一个数字，14×21/177px，28×28 会把它判成没变）。
MIN_BLOCK = 12
#: 包围盒够大时，变化像素数还得过这条线，免得闪烁光标被放大成「变了」。
MIN_PX = 40


def mask(im0, im1, thr=THR_PIXEL):
    """两张 PIL 图的差异二值掩膜（L 模式，变化处 255）；尺寸不符/取不到给 None。"""
    if im0 is None or im1 is None:
        return None
    if im0.size != im1.size:
        return None
    try:
        return (ImageChops.difference(im0.convert("RGB"), im1.convert("RGB"))
                .convert("L").point(lambda v: 255 if v > thr else 0))
    except Exception:
        return None


def stats(g, min_ratio=MIN_RATIO, min_block=MIN_BLOCK, min_px=MIN_PX):
    """掩膜 → {changed_px, ratio, bbox, size, significant}。

    bbox 是**绝对位置** [l, t, w, h]（掩膜坐标系），无变化给 [0,0,0,0]——
    调用方要靠它算「变化在哪」，只给宽高不够（_diff_center_screen 就是靠这个翻译成屏幕坐标的）。
    """
    out = {"changed_px": 0, "ratio": 0.0, "bbox": [0, 0, 0, 0], "size": [0, 0], "significant": False}
    if g is None:
        return out
    try:
        bb = g.getbbox()
        cnt = int(g.histogram()[255])
        w, h = g.size
        out["size"] = [w, h]
        out["changed_px"] = cnt
        out["ratio"] = round(cnt / float(max(1, w * h)), 5)
        bw = (bb[2] - bb[0]) if bb else 0
        bh = (bb[3] - bb[1]) if bb else 0
        out["bbox"] = [bb[0], bb[1], bw, bh] if bb else [0, 0, 0, 0]
        out["significant"] = bool(out["ratio"] >= min_ratio
                                  or (bw >= min_block and bh >= min_block and cnt >= min_px))
    except Exception:
        pass
    return out


def significant(im0, im1, thr=THR_PIXEL, min_ratio=MIN_RATIO, min_block=MIN_BLOCK, min_px=MIN_PX):
    """一步到位：两张图 → (是否显著, stats)。尺寸不符按「变了」（size）处理，与旧实现一致。"""
    if im0 is None or im1 is None:
        return False, stats(None)
    if im0.size != im1.size:
        s = stats(None)
        s.update({"significant": True, "ratio": 1.0, "reason": "size",
                  "bbox": [0, 0, im1.size[0], im1.size[1]], "size": [im1.size[0], im1.size[1]]})
        return True, s
    s = stats(mask(im0, im1, thr), min_ratio, min_block, min_px)
    return s["significant"], s


def points(im0, im1, cap=64, thr=THR_PIXEL):
    """两帧里真正变了的像素坐标（图内坐标）+ 采样说明。

    变化点数 <= cap 全给；超过就等距抽 cap 个，再在包围盒里铺一层格子兜住「抽点刚好错过小浮层」。
    """
    g = mask(im0, im1, thr)
    if g is None:
        return [], {"mode": ("no_image" if (im0 is None or im1 is None) else "size_mismatch"), "total": 0}
    bb = g.getbbox()
    if not bb:
        return [], {"mode": "no_change", "total": 0}
    sub = g.crop(bb)
    w, h = sub.size
    buf = sub.tobytes()
    idx = [i for i, v in enumerate(buf) if v]
    total = len(idx)
    pts = [(bb[0] + (i % w), bb[1] + (i // w)) for i in idx]
    if total <= cap:
        return pts, {"mode": "all_changed_pixels", "total": total, "bbox": list(bb)}
    stride = total / float(cap)
    picked = [pts[int(i * stride)] for i in range(cap)]
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    step = max(2, int((bw * bh / float(cap)) ** 0.5))
    grid = [(x, y) for y in range(bb[1], bb[3], step) for x in range(bb[0], bb[2], step)][:cap]
    seen = []
    for p in picked + grid:
        if p not in seen:
            seen.append(p)
    return seen, {"mode": "strided+grid", "total": total, "bbox": list(bb),
                  "stride": round(stride, 2), "grid_step": step, "picked": len(seen)}


def img_diff(im0, im1, min_ratio=None, min_block=None, near=None):
    """两张缩略图的差异是否「够大」：{significant, ratio, changed_px, bbox, size}。

    判据两条取或（实现见 `画面差.stats`）：变化像素占比 ≥0.15%；或变化区域 ≥12×12 且像素数 ≥40。
    只按比例，长列表里一行字的变化会被稀释；只按包围盒，闪烁光标会被放大成「变了」。

    2026-12-14（债 core-pixel-diff-clones）：像素算术与阈值默认值都搬进 `画面差.py`，
    本函数只剩「近/远怎么分区」这条业务规则。分区理由见下（2026-12-01 t2）：
    给 near=(l,t,r,b) 就把变化拆两区，各带 changed_px / bbox / significant——旧版只给一个聚合
    bbox，「菜单在落点外弹出 / 标题栏刷新 / 落点内真变了」三种情况全塞进一个 far 标志里，
    回执只能笼统喊「坐标偏了」。注意分区里的 significant 仍按**全图**面积比，不是按分区自身面积。
    """
    # 2026-12-14（core-monolith-scope-creep 三层）：从 脊髓统._img_diff 原样搬来，只把两个默认值
    # 改成 None 现读，这样同进程改 env（SHRE_MIN_RATIO / SHRE_MIN_BLOCK）立刻生效。
    if min_ratio is None:
        min_ratio = MIN_RATIO
    if min_block is None:
        min_block = MIN_BLOCK
    out = {"significant": False, "ratio": 0.0, "changed_px": 0, "bbox": [0, 0], "size": [0, 0]}
    if im0 is None or im1 is None:
        return out
    if im0.size != im1.size:
        out.update({"significant": True, "ratio": 1.0, "reason": "size",
                    "bbox": [0, 0, im1.size[0], im1.size[1]], "size": [im1.size[0], im1.size[1]]})
        return out
    try:
        g = mask(im0, im1)
        if g is None:
            return out
        st = stats(g, min_ratio, min_block)
        out.update({"ratio": st["ratio"], "changed_px": st["changed_px"],
                    "bbox": st["bbox"], "size": st["size"], "significant": st["significant"]})
        if near:
            _full_area = float(max(1, g.size[0] * g.size[1]))

            def _zone(img, ox=0, oy=0):
                # min_ratio 传 0：只要计数与包围盒，显著性按**全图**面积另算（保持原口径）
                z = stats(img, 0.0, min_block)
                bb = z["bbox"]
                zc, zw, zh = z["changed_px"], bb[2], bb[3]
                return {"changed_px": zc,
                        "bbox": ([bb[0] + ox, bb[1] + oy, zw, zh] if (zw or zh) else [0, 0, 0, 0]),
                        "significant": bool(zc and (zc / _full_area >= min_ratio or
                                                    (zw >= min_block and zh >= min_block
                                                     and zc >= MIN_PX)))}

            try:
                nl, nt, nr, nb = [int(v) for v in near]
                nl, nt = max(0, nl), max(0, nt)
                nr, nb = min(g.size[0], nr), min(g.size[1], nb)
                if nr > nl and nb > nt:
                    out["near"] = _zone(g.crop((nl, nt, nr, nb)), nl, nt)
                    _far_img = g.copy()
                    _far_img.paste(0, (nl, nt, nr, nb))
                    out["far"] = _zone(_far_img)
                    out["near_box"] = [nl, nt, nr - nl, nb - nt]
            except Exception as e2:
                out["zone_error"] = str(e2)[:60]
    except Exception as e:
        out["error"] = str(e)[:80]
    return out
