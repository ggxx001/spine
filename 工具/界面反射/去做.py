"""去做.py —— 用一句话描述目标，让它自己在界面上找，不用写坐标和判据。

以前：--x 1361 --y 415 --expect uia:ButtonControl（得先知道坐标、知道控件类型）
现在：python 去做.py "点 文件"   或   python 去做.py "看 分区" --window 记事本

默认只找不点（dry）；加 --go 才真点。找到多个会列出候选并让你挑。
"""
import argparse, ctypes, json, sys, time

import uiautomation as auto

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

CLICKABLE = {
    "ButtonControl", "MenuItemControl", "ListItemControl", "TreeItemControl",
    "TabItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl",
    "ComboBoxControl", "EditControl",
}


def find_controls(root, words, limit=8):
    """在控件树下找名字含任意关键词的元素（优先可点类型）。"""
    hits = []

    def walk(c, depth):
        if depth > 14 or len(hits) >= limit * 4:
            return
        try:
            nm = (c.Name or "").strip()
            ct = c.ControlTypeName
            if nm and any(w in nm for w in words):
                hits.append({"ctrl": c, "name": nm[:40], "type": ct, "clickable": ct in CLICKABLE, "depth": depth})
            for ch in c.GetChildren():
                walk(ch, depth + 1)
        except Exception:
            return

    walk(root, 0)
    hits.sort(key=lambda h: (0 if h["clickable"] else 1, len(h["name"])))
    return hits[:limit]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("goal", help="比如：点 文件 / 看 分区")
    ap.add_argument("--window", default="", help="窗口标题片段；不给就用前台窗口")
    ap.add_argument("--go", action="store_true", help="真点击（默认只找不点）")
    ap.add_argument("--pick", type=int, default=0, help="选第几个候选（从 0 开始）")
    a = ap.parse_args()
    auto.SetGlobalSearchTimeout(1.5)
    words = [w for w in a.goal.replace("点", " ").replace("看", " ").replace("按", " ").split() if w]
    if not words:
        print("目标里没有可找的词"); return 2
    if a.window:
        win = auto.WindowControl(searchDepth=1, SubName=a.window)
        if not win.Exists(2):
            print(json.dumps({"ok": False, "why": "window_not_found", "window": a.window}, ensure_ascii=False)); return 3
    else:
        win = auto.GetForegroundControl()
        while win and win.ControlTypeName != "WindowControl":
            win = win.GetParentControl()
        if win is None:
            print(json.dumps({"ok": False, "why": "no_foreground_window"}, ensure_ascii=False)); return 3
    t0 = time.perf_counter()
    hits = find_controls(win, words)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    if not hits:
        print(json.dumps({"ok": False, "why": "not_found", "goal": a.goal, "window": (win.Name or "")[:40], "ms": ms}, ensure_ascii=False))
        return 4
    out = {
        "ok": True, "goal": a.goal, "window": (win.Name or "")[:40], "ms": ms,
        "candidates": [{"i": i, "name": h["name"], "type": h["type"], "clickable": h["clickable"], "rect": str(h["ctrl"].BoundingRectangle)} for i, h in enumerate(hits)],
    }
    if not a.go:
        out["note"] = "只找没点（加 --go 才真点）"
        print(json.dumps(out, ensure_ascii=False, indent=1)); return 0
    pick = a.pick if 0 <= a.pick < len(hits) else 0
    c = hits[pick]["ctrl"]
    r = c.BoundingRectangle
    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
    c.Click()
    time.sleep(0.2)
    out["clicked"] = {"i": pick, "name": hits[pick]["name"], "at": [cx, cy]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())