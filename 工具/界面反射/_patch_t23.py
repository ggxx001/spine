# -*- coding: utf-8 -*-
"""t23 收尾补丁：三处话不准（why 里的「verdict 留空」、%.0f 把 8.12% 印成 8%、steps_omitted 只认 list）。

可重放：每处替换先 dry-run 全命中才落盘；任何一处 MISS 就整体不动。
用法：python -X utf8 _patch_t23.py [--apply]
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "脊髓统.py")

# ── ㈠+㈡ 比例/放大分支：说清哪个字段留空，并印原始百分比 ──────────────────
A_OLD = '''                out["note"] = "图和 rect 不是同一块地方的比例，没算"
                out["why"] = ("图 %d×%d、rect %d×%d：横竖缩放差 %.0f%%（%.2f×/%.2f×），"
                              "这不像同一块地方的缩略图——不敢按它算归属，verdict 留空。"
                              % (_iw, _ih, _rw, _rh, _err * 100.0, _sx, _sy))
'''
A_NEW = '''                _big = max(_sx, _sy)
                if _err > 0.08:
                    out["note"] = "图和 rect 的横竖比例对不上，没算"
                    # 2026-12-02（t23 ㈡）：阈值判断必须写原始值。改前 %.0f 把 8.12% 印成「8%」，
                    # 而线就是 8%——读的人会以为没超。
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖缩放差 %.2f%%（%.3f×/%.3f×），"
                                  "超了 8%% 的线——这不像同一块地方的缩略图，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _sx, _sy))
                else:
                    out["note"] = "放大超过 8 倍，没算"
                    out["why"] = ("图 %d×%d、rect %d×%d：横竖比例倒是一致（差 %.2f%%），"
                                  "但放大 %.3f× 超过 8 倍的线——这么小的图铺到这么大一块地方，"
                                  "映射误差比结论还大，没算。"
                                  "verdict 给 image_rect_mismatch、trusted 留空："
                                  "这是「没算」，不是「算出来不信任」。"
                                  % (_iw, _ih, _rw, _rh, _err * 100.0, _big))
'''

# ── ㈠ 图比 rect 大：同上，说清留空的是 trusted ────────────────────────────
B_OLD = '''            out["why"] = ("图 %d×%d 比 rect %d×%d 还大：这不是把这块地方缩出来的图（多半喂了整屏、"
                          "或者别的区域）。按它算归属会把采样点压到一处、得出看着可信但坐标全错的结果"
                          "——已拒绝，verdict 留空。" % (_iw, _ih, _rw, _rh))
'''
B_NEW = '''            out["why"] = ("图 %d×%d 比 rect %d×%d 还大：这不是把这块地方缩出来的图（多半喂了整屏、"
                          "或者别的区域）。按它算归属会把采样点压到一处、得出看着可信但坐标全错的结果"
                          "——已拒绝。verdict 给 image_rect_mismatch、trusted 留空："
                          "这是「没算」，不是「算出来不信任」。" % (_iw, _ih, _rw, _rh))
'''

# ── ㈢ steps 两种形状统一口径 ──────────────────────────────────────────────
C_OLD = '''    _steps = d.get("steps")
    _steps = _steps if isinstance(_steps, list) else []
'''
C_NEW = '''    # 2026-12-02（t23 ㈢）：steps 有两种形状——click 是 int（鼠标分几步），selfcheck/macro 是 list
    # （每步回执）。改前只有 list 才写 steps_omitted，click 那条路永远不报；读回执的人还得先猜
    # 这次是哪种。现在 _steps_info 统一成 {"kind","n"}，int 也报省略数，并写 steps_kind 说明形状。
    _st = _steps_info(d.get("steps"))
    _steps = d.get("steps") if isinstance(d.get("steps"), list) else []
'''

D_OLD = '''    if _steps:
        keep["steps_omitted"] = len(_steps)
'''
D_NEW = '''    if _st["n"] > 0:
        keep["steps_omitted"] = _st["n"]
        keep["steps_kind"] = _st["kind"]
'''

E_OLD = '''def _fold_receipt(d, cmd):
'''
E_NEW = '''def _steps_info(v):
    """steps 的两种形状统一成 {"kind": "list"|"count"|"none", "n": 步数}。

    click 的 steps 是 int（鼠标分几步），selfcheck/macro 的是 list（每步回执）。
    2026-12-02（t23 ㈢）：原来折叠只在 list 时写 steps_omitted，click 那条路永远不报；
    读回执的人还得先猜这次是哪种。n = 省掉的步数，两种形状都算得出来。
    """
    if isinstance(v, list):
        return {"kind": "list", "n": len(v)}
    if isinstance(v, bool):
        return {"kind": "none", "n": 0}
    if isinstance(v, int):
        return {"kind": "count", "n": int(v)}
    return {"kind": "none", "n": 0}


def _fold_receipt(d, cmd):
'''

F_OLD = '''    cmd = cmd or _receipt_cmd()
    if "state" not in d:
'''
F_NEW = '''    cmd = cmd or _receipt_cmd()
    # 2026-12-02（t23 ㈢）：steps 是「步数」还是「每步回执」，让回执自己说清，别让读的人猜。
    if "steps" in d and "steps_kind" not in d:
        d["steps_kind"] = _steps_info(d.get("steps"))["kind"]
    if "state" not in d:
'''

PAIRS = [("A", A_OLD, A_NEW), ("B", B_OLD, B_NEW), ("C", C_OLD, C_NEW),
         ("D", D_OLD, D_NEW), ("E", E_OLD, E_NEW), ("F", F_OLD, F_NEW)]


def main():
    src = io.open(TARGET, encoding="utf-8").read()
    out = src
    miss = []
    for tag, old, new in PAIRS:
        n = out.count(old)
        print("%s hits=%d" % (tag, n))
        if n != 1:
            miss.append(tag)
            continue
        out = out.replace(old, new, 1)
    if miss:
        print("MISS:", miss, "-> 不落盘")
        return 2
    if out == src:
        print("no change")
        return 0
    if "--apply" not in sys.argv:
        print("dry-run ok, 未落盘（加 --apply）")
        return 0
    io.open(TARGET + ".t23tmp", "w", encoding="utf-8").write(out)
    os.replace(TARGET + ".t23tmp", TARGET)
    print("applied, %d -> %d bytes" % (len(src.encode("utf-8")), len(out.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
