# 登记.py —— 把「探针候选」登记进元素库（status=candidate，不参与自动点击）
# 只有真正点成功一次（学习弧）才升级为 active；失败 3 次才停用。
import os, json, glob, time
BASE = r"<WORKSPACE>"
HERE = os.path.dirname(os.path.abspath(__file__))
ELEM = os.path.join(BASE, "训练", "ui-detect", "elements")
LEARNED = os.path.join(HERE, "学习到的元素.json")

def main():
    try: lib = json.load(open(LEARNED, encoding="utf-8"))
    except Exception: lib = {"items": []}
    items = lib.setdefault("items", [])
    known = {(i.get("tag"), os.path.basename(i.get("template", ""))) for i in items}
    added = 0
    for man in glob.glob(os.path.join(ELEM, "*", "manifest.json")):
        tag = os.path.basename(os.path.dirname(man))
        try: m = json.load(open(man, encoding="utf-8"))
        except Exception: continue
        for it in m.get("items", []):
            key = (tag, it["file"])
            if key in known: continue
            tpl = os.path.join(os.path.dirname(man), it["file"])
            if not os.path.exists(tpl): continue
            box = it.get("box") or [0, 0, 0, 0]
            items.append({"name": "", "tag": tag, "template": tpl, "box": box,
                          "center": [box[0] + box[2] // 2, box[1] + box[3] // 2],
                          "status": "candidate", "score": 0, "attempts": 0, "success": 0,
                          "learned_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                          "from": "probe"})
            added += 1
    json.dump(lib, open(LEARNED, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    act = sum(1 for i in items if i.get("status") != "candidate" and not i.get("disabled"))
    cand = sum(1 for i in items if i.get("status") == "candidate")
    dis = sum(1 for i in items if i.get("disabled"))
    print(json.dumps({"added": added, "total": len(items), "active": act, "candidate": cand, "disabled": dis}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    import sys; sys.exit(main())