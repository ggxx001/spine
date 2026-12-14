# 生成物，勿手改；源=工具/界面反射/元素学习.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""元素学习：模板 + 中心点 + 自评分数 + 停用 + 过期清理，全都围着 `学习到的元素.json` 打交道。

2026-12-14（act-handeye-god-module 第四刀）：这六个函数原先在 `手眼.py` 里（174 行），
它们只依赖 `元素库`（锁 + 原子写）、`os`、`time`，跟截屏/点击/闸门没关系——所以整块搬出来。
`手眼.py` 保留同名导入，四十多个调用点一字未改。

**路径单一来源**：`SHOTS`（模板图存哪）与 `_learned_path()`（库在哪）在这里定义，
`手眼.SHOTS` 直接引用本模块的值——原来两处各写一遍同样的路径。
"""
import json
import os
import time

import 元素库

BASE = os.environ.get("SPINE_HOME") or os.path.join(os.path.expanduser("~"), ".spine")
SHOTS = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼")


def _learned_path():
    """库路径**每次现读** env：import 时锁定的话，换了 SPINE_LEARNED_PATH 也指不走（回归要能隔离真库）。"""
    return (os.environ.get("SPINE_LEARNED_PATH") or os.environ.get("SPINE_LEARNED")
            or os.path.join(HERE, "学习到的元素.json"))


def _learned_warn_file():
    """元素库告警日志的落点。**每次现读** env（回归要能把告警指到副本，别污染生产那本）。

    2026-12-14（act-learned-store-forward-contract）：测试_元素库原子写 一直按这个名字取「生产告警
    日志」记窗口起点 offset，但生产这边没有这个函数——前向契约缺一条。补上后由调用方决定拿它干什么，
    这里只回答「路径是哪本」，不判存在、不建文件。
    """
    return (os.environ.get("SPINE_WARN_FILE")
            or os.path.join(BASE, "运行", "spine-warn.jsonl"))


def _res(ok, **kw):
    """统一回执：dict + bool(回执) 跟随 ok。真身在 元素库.result（回执类型自己的家），这里只是转发。"""
    return 元素库.result(ok, **kw)


def _learned_write_atomic(data, path=None):
    """元素库落盘的唯一原子写：唯一临时名（pid+微秒）→ flush/fsync → os.replace。

    2026-12-13（element-store-bare-writes / 静态扫描 WHITELIST 点名的就是这个函数）：
    手眼.py 里所有写库路径都把它当 writer 交给 元素库.edit()，别再各自 open(...,"w")。
    """
    p = path or _learned_path()
    d = os.path.dirname(p)
    if d:
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    tmp = "%s.tmp.%d.%d" % (p, os.getpid(), int(time.time() * 1000000))
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
    return p


def learn_element(tpl_path, box, cx, cy):
    """点成功后自动记一条「元素」：模板 + 中心点 + 时间。下次不用再裁模板。

    2026-12-13：读-改-写统一走 元素库.edit —— 跨进程文件锁 + 唯一临时名 + os.replace，
    多进程并发 learn 同一元素时不再互相整份覆盖（改前是「后写覆盖前写」）。
    回执 {"ok","created","template","used_count"}；created 区分「新建」与「已存在」，
    拿不到锁时 ok=False + reason=lock_timeout（不再把自己当写成功）。
    """
    name = os.path.splitext(os.path.basename(tpl_path))[0]
    tpl_copy = os.path.join(SHOTS, name + ".png")
    try:
        if os.path.abspath(tpl_path) != os.path.abspath(tpl_copy):
            with open(tpl_path, "rb") as a, open(tpl_copy, "wb") as b:
                b.write(a.read())
    except Exception:
        tpl_copy = tpl_path
    p = _learned_path()
    state = {"created": False, "used_count": 0}
    try:
        with 元素库.edit(p, create=True, writer=_learned_write_atomic) as data:
            data.setdefault("items", [])
            existed = False
            for it in data["items"]:
                if os.path.basename(it.get("template", "")) == os.path.basename(tpl_copy):
                    it["used_count"] = int(it.get("used_count", 0)) + 1
                    it["last_used"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                    state["used_count"] = it["used_count"]
                    existed = True
            if not existed and not any(i.get("template") == tpl_copy for i in data["items"]):
                data["items"].append({"template": tpl_copy, "box": box, "center": [cx, cy],
                                      "learned_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                                      "used_count": 1, "last_used": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")})
                state["created"] = True
                state["used_count"] = 1
    except 元素库.LockBusy as e:
        return _res(False, reason="lock_timeout", lock_timeout=True, template=tpl_copy,
                    holder=e.holder, retry_after_s=e.retry_after_s, why=str(e)[:160])
    except 元素库.LockBroken as e:
        return _res(False, reason="write_failed", template=tpl_copy, why=str(e)[:160])
    except 元素库.BadStore as e:
        return _res(False, reason="bad_store", template=tpl_copy, why=str(e)[:120])
    except Exception as e:
        # 改前口径：不让写盘异常漏进点击链路，但这次不算记上了（ok=False 才能和 created 分开）
        return _res(False, reason="write_failed", template=tpl_copy, why=str(e)[:120])
    return _res(True, created=state["created"], template=tpl_copy, used_count=state["used_count"])


def bump_score(tpl_path, ok):
    """脊髓自评：成功 +1、失败 -1；score<=-3 自动停用（不需要我判断）

    2026-12-13：整段读-改-写在 元素库.edit 的锁里，四路进程同时 bump 不再丢分。
    回执 {"ok","attempts","success","score","score_gate","disabled"}；score_gate 取
    ok / disabled（score<=-3 置停用）/ unknown（没读到条目或没拿到锁，分数没变）。
    """
    name = os.path.basename(tpl_path)
    p = _learned_path()
    hit = None
    try:
        with 元素库.edit(p, writer=_learned_write_atomic) as data:
            for it in data.get("items", []):
                if os.path.basename(it.get("template", "")) == name:
                    it["attempts"] = int(it.get("attempts", 0)) + 1
                    it["success"] = int(it.get("success", 0)) + (1 if ok else 0)
                    it["score"] = int(it.get("score", 0)) + (1 if ok else -1)
                    it["last_try"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                    if it["score"] <= -3:
                        it["disabled"] = True
                    hit = it
    except 元素库.LockBusy as e:
        return _res(False, reason="lock_timeout", lock_timeout=True, score_gate="unknown",
                    holder=e.holder, retry_after_s=e.retry_after_s, why=str(e)[:160])
    except 元素库.LockBroken as e:
        return _res(False, reason="write_failed", score_gate="unknown", why=str(e)[:160])
    except 元素库.BadStore as e:
        return _res(False, reason="bad_store", score_gate="unknown", why=str(e)[:120])
    except Exception as e:
        return _res(False, reason="write_failed", score_gate="unknown", why=str(e)[:120])
    if hit is None:
        return _res(True, score_gate="unknown", disabled=False, why="库里没有这个模板")
    gate = "disabled" if hit.get("disabled") and int(hit.get("score") or 0) <= -3 else "ok"
    return _res(True, template=hit.get("template"), attempts=hit.get("attempts"),
                success=hit.get("success"), score=hit.get("score"), score_gate=gate,
                disabled=bool(hit.get("disabled")))


def is_disabled(tpl_path):
    # 只读：不起写锁（读不该阻塞写），走 元素库.load 的 v2 视图
    try:
        data = 元素库.load(_learned_path())
    except Exception:
        return False
    name = os.path.basename(tpl_path)
    for it in data.get("items", []):
        if os.path.basename(it.get("template", "")) == name and it.get("disabled"):
            return True
    return False


def touch_learned(tpl_path):
    """用过一次就记账：used_count+1、刷新 last_used；顺带把 30 天没用的沉底。

    2026-12-13：记账那次读-改-写在锁里；prune 放到 with 外面 —— 嵌套 edit 只保证不死锁，
    不合并两份内存视图（内层读盘时外层还没落盘，会把外层的改动顶掉）。
    回执 {"ok","used_count","pruned"}；拿不到锁 ok=False + reason=lock_timeout，且不 prune。
    """
    name = os.path.basename(tpl_path)
    p = _learned_path()
    used = {"n": 0}
    try:
        with 元素库.edit(p, writer=_learned_write_atomic) as data:
            for it in data.get("items", []):
                if os.path.basename(it.get("template", "")) == name:
                    it["used_count"] = int(it.get("used_count", 0)) + 1
                    it["last_used"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                    used["n"] = it["used_count"]
    except 元素库.LockBusy as e:
        return _res(False, reason="lock_timeout", lock_timeout=True, pruned=0,
                    holder=e.holder, retry_after_s=e.retry_after_s, why=str(e)[:160])
    except 元素库.LockBroken as e:
        return _res(False, reason="write_failed", pruned=0, why=str(e)[:160])
    except 元素库.BadStore as e:
        return _res(False, reason="bad_store", pruned=0, why=str(e)[:120])
    except Exception as e:
        return _res(False, reason="write_failed", pruned=0, why=str(e)[:120])
    pr = prune_learned()
    return _res(True, used_count=used["n"], pruned=int(pr.get("moved") or 0),
                prune_ok=bool(pr.get("ok")))


def prune_learned(stale_days=30, hard_cap=200):
    """长期没命中的沉底（不删，移到 stale），条目超上限也按 last_used 最旧的沉。

    2026-12-13：整段在 元素库.edit 的锁里；moved==0 时不落盘（与改前 `if moved` 一致）。
    回执 {"ok","moved","kept","stale"}；拿不到锁 ok=False + reason=lock_timeout。
    """
    moved = 0
    kept = 0
    p = _learned_path()
    try:
        with 元素库.edit(p, writer=_learned_write_atomic) as data:
            items = data.get("items", [])
            stale = data.get("stale")
            stale = stale if isinstance(stale, list) else []
            now = time.time()
            keep = []
            for it in items:
                try:
                    ts = time.mktime(time.strptime(it.get("last_used", it.get("learned_at"))[:19], "%Y-%m-%dT%H:%M:%S"))
                except Exception:
                    ts = now
                if (now - ts) > stale_days * 86400:
                    it["stale_why"] = "%d 天没命中" % stale_days
                    stale.append(it)
                    moved += 1
                else:
                    keep.append(it)
            if len(keep) > hard_cap:
                keep.sort(key=lambda i: i.get("last_used", ""), reverse=True)
                stale.extend(keep[hard_cap:])
                moved += len(keep) - hard_cap
                keep = keep[:hard_cap]
            data["items"] = keep
            kept = len(keep)
            if moved:
                data["stale"] = stale
            else:
                kept = len(items)
    except 元素库.LockBusy as e:
        return _res(False, reason="lock_timeout", lock_timeout=True, moved=0,
                    holder=e.holder, retry_after_s=e.retry_after_s, why=str(e)[:160])
    except 元素库.LockBroken as e:
        return _res(False, reason="write_failed", moved=0, why=str(e)[:160])
    except 元素库.BadStore as e:
        return _res(False, reason="bad_store", moved=0, why=str(e)[:120])
    except Exception as e:
        return _res(False, reason="write_failed", moved=0, why=str(e)[:120])
    return _res(True, moved=moved, kept=kept)

def remember_point(x, y):
    try:
        os.makedirs(SHOTS, exist_ok=True)
        with open(os.path.join(SHOTS, "_last_point.json"), "w", encoding="utf-8") as fh: json.dump({"x": x, "y": y}, fh)
    except Exception: pass
