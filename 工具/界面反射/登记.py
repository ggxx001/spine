# 登记.py —— 把「探针候选」登记进元素库（status=candidate，不参与自动点击）
# 只有真正点成功一次（学习弧）才升级为 active；失败 3 次才停用。
import os, json, glob, time
BASE = r"D:\嘎嘎大鱼"
HERE = os.path.dirname(os.path.abspath(__file__))
ELEM = os.path.join(BASE, "训练", "ui-detect", "elements")
LEARNED = os.path.join(HERE, "学习到的元素.json")
_ELIB = None


def _elib():
    """元素库（跨进程锁 + 原子写）——写库只有这一条路。2026-12-13（element-store-bare-writes）"""
    global _ELIB
    if _ELIB is None:
        try:
            import 元素库 as m
        except Exception:
            import importlib.util
            spec = importlib.util.spec_from_file_location("spine_element_store_reg", os.path.join(HERE, "元素库.py"))
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
        _ELIB = m
    return _ELIB


def main():
    elib = _elib()
    added = 0
    stats = {"total": 0, "active": 0, "candidate": 0, "disabled": 0}
    try:
        # 原来这里是「读→append→open(LEARNED,"w")」整份覆盖；现在整段在锁里，moved==0 也不白写盘
        with elib.edit(LEARNED, create=True) as lib:
            items = lib.setdefault("items", [])
            known = {(i.get("tag"), os.path.basename(i.get("template", ""))) for i in items}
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
            stats = {"total": len(items),
                     "active": sum(1 for i in items if i.get("status") != "candidate" and not i.get("disabled")),
                     "candidate": sum(1 for i in items if i.get("status") == "candidate"),
                     "disabled": sum(1 for i in items if i.get("disabled"))}
    except elib.LockBusy as e:
        print(json.dumps({"added": 0, "ok": False,
                          "why": "元素库被 %s 占着，%.2fs 后重试（这次没登记）" % (e.holder, e.retry_after_s)},
                         ensure_ascii=False))
        return 2
    except Exception as e:
        print(json.dumps({"added": 0, "ok": False, "why": "写元素库失败：%s" % str(e)[:100]}, ensure_ascii=False))
        return 2
    print(json.dumps(dict({"added": added}, **stats), ensure_ascii=False))
    return 0

if __name__ == "__main__":
    import sys; sys.exit(main())