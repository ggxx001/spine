# -*- coding: utf-8 -*-
"""模板体检：229 条元素逐条给判定（只判不改）。

判据（都在这里写死，输出里带 reason）：
- missing_file   ：模板图不在盘上
- tag_mismatch   ：tag 对应的窗口标题里没有 learned_from（标签与窗口的映射坏了）
- stale_geom     ：center 不在当前任何窗口矩形内（窗口关了/坐标旧了）
- stale_target   ：learned_from 那个窗口现在没开，验不了（不是判它坏）
- ok_geometry    ：窗口开着且坐标落在它矩形内（仅几何自洽，不代表识别对）
- no_learned_from：记录里根本没有窗口标题

用法：python 模板体检.py [--out 文件名.json]
"""
import ctypes
import json
import re
import os
import sys
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
ELEM = os.path.join(HERE, "学习到的元素.json")


def windows_now():
    out = []
    u = ctypes.windll.user32
    u.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
    u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

    def cb(hwnd, _lp):
        if u.IsWindowVisible(hwnd):
            n = u.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                r = wintypes.RECT()
                u.GetWindowRect(hwnd, ctypes.byref(r))
                out.append({"hwnd": int(hwnd), "title": buf.value,
                            "rect": [r.left, r.top, r.right, r.bottom]})
        return True

    u.EnumWindows(u.EnumWindows.argtypes[0](cb), 0)
    return out


def inside(pt, rect, pad=2):
    x, y = pt
    return rect[0] - pad <= x <= rect[2] + pad and rect[1] - pad <= y <= rect[3] + pad


def main():
    db = json.load(open(ELEM, encoding="utf-8"))
    elems = db.get("items") or db.get("elements") or []
    wins = windows_now()
    tag_wins = db.get("windows") or {}
    rows = []
    for e in elems:
        tpl = e.get("template")
        if not tpl:
            continue
        name = e.get("name") or (e.get("ui_text") or "")[:24]
        lf = e.get("window") or ""
        if not lf:
            for t in (e.get("targets") or []):
                if isinstance(t, dict) and t.get("window"):
                    lf = str(t["window"]).strip()
                    break
                m = re.search(r"window=([^;]+);", str(t))
                if m:
                    lf = m.group(1).strip()
                    break
        tag = e.get("tag") or ""
        center = e.get("center") or [0, 0]
        row = {"template": os.path.basename(tpl), "name": name, "tag": tag,
               "learned_from": lf, "center": center, "status": e.get("status")}
        if not os.path.exists(tpl):
            row["verdict"] = "missing_file"
        elif not lf:
            row["verdict"] = "no_learned_from"
        else:
            # tag → 窗口标题的映射是不是还认得 learned_from
            tw = (tag_wins.get(tag) or {}).get("titles") or []
            alias = (tag_wins.get(tag) or {}).get("aliases") or []
            if lf == tag or lf in alias:
                # learned_from 记的是别名/标签名，不是真标题：拿 tag 的真标题去认窗口
                live = [w for w in wins if any((t in w["title"]) or (w["title"] in t) for t in tw)]
                if live and any(inside(center, w["rect"]) for w in live):
                    row["verdict"] = "ok_geometry"
                elif live:
                    row["verdict"] = "stale_geom"
                else:
                    row["verdict"] = "alias_no_window"
                rows.append(row)
                continue
            if tw and not any((lf in t) or (t in lf) for t in tw):
                row["verdict"] = "tag_mismatch"
                row["tag_titles"] = tw[:3]
            else:
                live = [w for w in wins if lf in w["title"] or w["title"] in lf]
                if live and any(inside(center, w["rect"]) for w in live):
                    row["verdict"] = "ok_geometry"
                elif live:
                    row["verdict"] = "stale_geom"
                else:
                    row["verdict"] = "stale_target"
        rows.append(row)

    from collections import Counter
    cnt = Counter(r["verdict"] for r in rows)
    out = {"generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
           "total_templates": len(rows), "counts": dict(cnt),
           "open_windows": [w["title"] for w in wins], "rows": rows}
    dest = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else os.path.join(HERE, "_模板体检_20261128.json")
    json.dump(out, open(dest, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"total": len(rows), "counts": dict(cnt), "out": dest}, ensure_ascii=False))
    # 按 tag 汇总，便于看映射坏在哪
    by_tag = {}
    for r in rows:
        by_tag.setdefault(r["tag"], Counter())[r["verdict"]] += 1
    print(json.dumps({k: dict(v) for k, v in sorted(by_tag.items())}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

