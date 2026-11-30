# -*- coding: utf-8 -*-
"""无名图标：窗口里那些「没有名字、但能点」的控件，现在还有几条路能定位？
判据：① UIA 有名字 → 名字层；② 控件框里/旁边有 OCR 认得出的字 → 可借标签；③ 都无 → 只能模板/视觉，标 unsupported。
只读，不动鼠标。"""
import sys, os, json, subprocess
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 识屏, 目标

SP = os.path.join(HERE, "脊髓统.py")
CLICKY = {"ButtonControl", "MenuItemControl", "ListItemControl", "TabItemControl", "TreeItemControl",
          "CheckBoxControl", "RadioButtonControl", "SplitButtonControl", "ImageControl", "HyperlinkControl"}

def elements(win):
    r = subprocess.run([sys.executable, SP, "elements", "--window", win, "--full"],
                       capture_output=True, text=True, encoding="utf-8", timeout=180)
    for ln in reversed((r.stdout or "").strip().splitlines()):
        ln = ln.strip()
        if ln.startswith("{"):
            try:
                return json.loads(ln)
            except Exception:
                continue
    return None

def main(win):
    d = elements(win)
    if not d:
        print(json.dumps({"ok": False, "why": "elements 没拿到 JSON"}, ensure_ascii=False)); return 1
    nodes = d.get("nodes_all") or []
    w, why = 目标.pick_window(win)
    if not w:
        print(json.dumps({"ok": False, "why": why}, ensure_ascii=False)); return 1
    total = len(nodes)
    named = sum(1 for n in nodes if (n.get("name") or "").strip())
    unnamed = [n for n in nodes if not (n.get("name") or "").strip()
               and (n.get("type") in CLICKY or (n.get("type") or "").endswith("Control"))]
    items, meta = 识屏.ocr_box(w["rect"], hwnd=w.get("hwnd"))
    words = [(it["text"], it["score"], it["center"]) for it in (items or []) if it.get("score", 0) >= 0.5]
    labeled = 0; details = []
    for n in unnamed:
        r = n.get("rect") or []
        hit = None
        if len(r) >= 4 and r[2] > 4 and r[3] > 4:
            l, t, ww, hh = r[0], r[1], r[2], r[3]
            pad = 14
            for text, score, c in words:
                if (l - pad) <= c[0] <= (l + ww + pad) and (t - pad) <= c[1] <= (t + hh + pad):
                    hit = text; break
        if hit:
            labeled += 1
        details.append({"type": n.get("type"), "name": n.get("name"), "rect": r,
                        "near_text": hit, "auto_id": n.get("auto_id")})
    out = {"window": win, "total_nodes": total, "named": named,
           "named_ratio": round(named / total, 3) if total else None,
           "clickable_unnamed": len(unnamed), "label_reachable": labeled,
           "label_ratio": round(labeled / len(unnamed), 3) if unnamed else None,
           "ocr": meta, "samples": [x for x in details if x["rect"] and x["rect"][2] > 4][:12]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "计算器"))
