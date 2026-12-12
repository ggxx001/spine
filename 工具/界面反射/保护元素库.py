# -*- coding: utf-8 -*-
"""保护元素库.py —— 元素库的备份/校验/自愈（2026-11-20 加）
为什么：元素反馈.py 现在会频繁写 学习到的元素.json（命中/失败/状态），这文件一旦写坏或误删，
整个学习积累就没了——而它是「遗忘」和「敏化」的唯一数据源。

用法:
  python 保护元素库.py --check     只校验，不改
  python 保护元素库.py --backup    备份一份（保留最近 7 份）
  python 保护元素库.py             check → 坏了就从最新备份恢复 → backup
"""
import json, os, sys, time, shutil, glob

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "学习到的元素.json")
BAK_DIR = os.path.join(HERE, "_bak_elem")
KEEP = 7


def log(msg):
    try:
        os.makedirs(BAK_DIR, exist_ok=True)
        with open(os.path.join(BAK_DIR, "保护日志.txt"), "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def check():
    """返回 (ok, 说明, 条数)"""
    if not os.path.exists(LIB):
        return False, "文件不存在", 0
    try:
        with open(LIB, encoding="utf-8") as f:
            j = json.load(f)
    except Exception as e:
        return False, "JSON 解析失败：" + str(e)[:80], 0
    items = j.get("items")
    if not isinstance(items, list):
        return False, "没有 items 列表", 0
    if len(items) == 0:
        return False, "items 为空（可能是被写坏或误清）", 0
    return True, "ok", len(items)


def backup():
    ok, why, n = check()
    if not ok:
        log("跳过备份：" + why)
        return None
    os.makedirs(BAK_DIR, exist_ok=True)
    dst = os.path.join(BAK_DIR, "元素库-%s.json" % time.strftime("%Y%m%d-%H%M"))
    shutil.copy2(LIB, dst)
    # 只留最近 KEEP 份
    files = sorted(glob.glob(os.path.join(BAK_DIR, "元素库-*.json")))
    for old in files[:-KEEP]:
        try:
            os.remove(old)
        except Exception:
            pass
    log("已备份 %s（%d 条）" % (os.path.basename(dst), n))
    return dst


def restore():
    files = sorted(glob.glob(os.path.join(BAK_DIR, "元素库-*.json")))
    for f in reversed(files):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
            if isinstance(j.get("items"), list) and j["items"]:
                shutil.copy2(f, LIB)
                log("已从 %s 恢复（%d 条）" % (os.path.basename(f), len(j["items"])))
                return f, len(j["items"])
        except Exception:
            continue
    return None, 0


def main():
    a = sys.argv[1:]
    if "--check" in a:
        ok, why, n = check()
        print(json.dumps({"ok": ok, "why": why, "items": n}, ensure_ascii=False))
        return 0 if ok else 1
    if "--backup" in a:
        p = backup()
        print(json.dumps({"ok": bool(p), "backup": p}, ensure_ascii=False))
        return 0 if p else 1
    # 默认：校验 → 坏了恢复 → 备份
    ok, why, n = check()
    restored = None
    if not ok:
        log("校验失败：" + why)
        restored, rn = restore()
        ok2, why2, n2 = check()
        print(json.dumps({"ok": ok2, "before": why, "restored_from": restored, "items": n2}, ensure_ascii=False))
        if ok2:
            backup()
        return 0 if ok2 else 1
    p = backup()
    print(json.dumps({"ok": True, "items": n, "backup": p}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
