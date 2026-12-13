# 生成物，勿手改；源=工具/界面反射/归属.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""归属.py —— 窗口归属表 `工具\\界面反射\\脊髓归属.json` 的**唯一实现**（叶子模块）。

2026-12-13 修 `core-owner-table-two-impls`（P1）。改前同一张表有三套读法、两套写法：
  · 反射服务._own_load/_own_save        ：{"windows":{...}}，只有进程内 RLock，无跨进程锁；
  · 脊髓统._owner_load/_owner_save      ：裸 dict，读-改-写，**无任何锁**，异常静默 pass；
  · 反射表._owner_conflict              ：第三份直读，自己算 TTL。
两边的 TTL（120）与死条目口径（max(ttl*2,300)）也各写一遍。CLI 与服务并发 claim/续期时，
后写者用自己手里那份旧快照整表覆盖前写者 —— 归属条目与续期一起消失，而「归属锁」是
唯一闸门的三大件之一（另有租约、消息白名单）。

本模块只依赖标准库 + 租约.py（`_file_lock_acquire/_file_lock_release` 带 `lease_file` 参数的那版），
**不 import 脊髓统 / 反射服务 / 反射表**，因此谁都能 import 它，不会成环。

与 `运行\租约.json`（租约.py）的分工（2026-12-14 债 act-owner-table-vs-lease）：
  两张表都答「谁在用某个资源」，但**维度不同、寿命不同**，不能互相续期——
  · 本表（归属）：**窗口维度**的长期注册。key=hwnd，值=owner/task/at/ttl(默认 120s)，
    过期=空闲谁都能抢。回答「这扇窗现在归谁看」，不需要持有者一直续。
  · 租约表（租约.py）：**干活维度**的短租。key=lease_id，值=owner/window/expires_at，
    干活期间靠 `renew()` 续，拿不到锁时降级（lease_degraded，不发牌）。
    回答「这次动作有没有牌」，动作结束就 release。
  一条任务通常「先 claim 窗口归属，再 acquire 租约」；只续一边不会让另一条失效，
  但两边都会各自过期——判「还是不是我的」时按你要问的那个维度查，别混。

设计口径：
  · 互斥：进程内 RLock（同进程多线程，反射服务是 ThreadingHTTPServer）+ 跨进程锁文件
    `<归属表>.lock`（复用租约那套 O_EXCL 建锁 / 判活接管 / token 校验释放）。
    整段「读 → 判 → 改 → 写」都在同一把锁里，不再出现两份快照各自落盘。
  · 落盘：唯一临时名 `<表>.tmp.<pid>.<rand8>` + fsync + `os.replace` 原子替换。
    改前两边共用 `<表>.tmp`，并发时互相 WinError 32/5（实测 200 次 claim 里刷出上百条写盘失败）。
  · TTL 与死条目口径**只在这里定义一次**：TTL_DEFAULT_S=120、dead_keep=max(ttl*2, 300)。
  · 三态：读不出不是「空表」，是 unknown。`load_ex()` 返回 (obj|None, state)，
    state ∈ ok/missing/bad；`load()` 为兼容旧调用仍返回 {"windows": {...}}。
  · 写不进不装作成功：`save()` / `claim()` / `release(detail=True)` 都带 (ok, 原因)。
    坏表（bad）时 claim **不覆盖**它——改前会把别人的归属整表抹掉。

接口（对齐 租约.py 的形状）：
  load(file=None) / load_ex(file=None) / save(obj, file=None)
  live(entry, now=None)
  claim(owner, hwnd, task="", ttl=TTL_DEFAULT_S, file=None) -> (ok, info)
  release(hwnd=None, owner=None, file=None) -> int；release(..., detail=True) -> (n, ok, why)
  peek(hwnd, owner=None, now=None, file=None) -> (entry|None, state)
  stats(windows=None, file=None, now=None) -> dict
"""
import contextlib
import json
import os
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
# 反射服务.py 的 BASE 可被 SPINE_BASE 覆盖（副本/沙箱隔离），这里跟着同一条口径走；
# 生产态下两者算出来是同一个路径。
BASE = os.path.abspath(os.environ.get("SPINE_BASE") or os.path.dirname(os.path.dirname(HERE)))
OWNER_FILE = os.path.join(BASE, "工具", "界面反射", "脊髓归属.json")

TTL_DEFAULT_S = 120          # t30：默认 120s（她 2026-11-24 定：越方便越好，动作自动续期）
DEAD_KEEP_MIN_S = 300.0      # t31（P4）：死条目阈值 max(ttl*2, 300)s —— 只此一处
LOCK_TIMEOUT_S = 12.0        # 与 租约.LOCK_TIMEOUT_S 同档（> 陈旧锁接管阈值 4s，接管先于降级）

STATE_OK = "ok"
STATE_MISSING = "missing"    # 文件不在 = 还没有人 claim 过，按空表处理，不算错
STATE_BAD = "bad"            # 坏 JSON / 结构不对 = unknown，不覆盖

_RLOCK = threading.RLock()
_TLS = threading.local()


def _path(file=None):
    return os.path.abspath(file) if file else OWNER_FILE


def dead_keep(entry):
    """条目死后多久才算真死：max(ttl*2, 300)s。唯一的死条目口径。"""
    try:
        return max(float((entry or {}).get("ttl") or TTL_DEFAULT_S) * 2.0, DEAD_KEEP_MIN_S)
    except Exception:
        return DEAD_KEEP_MIN_S


def live(entry, now=None):
    """归属还活着：now - at <= ttl；过期=空闲，谁都能抢。"""
    if not isinstance(entry, dict) or not entry.get("owner"):
        return False
    now = time.time() if now is None else now
    try:
        return (now - float(entry.get("at") or 0)) <= float(entry.get("ttl") or TTL_DEFAULT_S)
    except Exception:
        return False


# ==== 互斥 ====

@contextlib.contextmanager
def _locked(file=None, timeout_s=None):
    """进程内 RLock + 跨进程锁文件；yield {"token": str}。token 为空 = 没拿到跨进程锁。"""
    p = _path(file)
    _RLOCK.acquire()
    depth = int(getattr(_TLS, "depth", 0) or 0)
    holder = {"token": "", "path": p}
    try:
        if depth == 0:
            try:
                import 租约 as _ZL
                holder["token"] = _ZL._file_lock_acquire(
                    LOCK_TIMEOUT_S if timeout_s is None else timeout_s, p)
            except Exception:
                holder["token"] = ""
        _TLS.depth = depth + 1
        yield holder
    finally:
        _TLS.depth = depth
        if depth == 0 and holder["token"]:
            try:
                import 租约 as _ZL
                _ZL._file_lock_release(holder["token"], p)
            except Exception:
                pass
        _RLOCK.release()


# ==== 读 / 写 ====

def _read(file=None, now=None):
    """-> (obj|None, state, dead_count)。不写盘；清死条目的落盘由调用方在锁内做。"""
    p = _path(file)
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return {"windows": {}}, STATE_MISSING, 0
    except Exception:
        return None, STATE_BAD, 0
    w = d.get("windows") if isinstance(d, dict) else None
    if not isinstance(w, dict):
        return None, STATE_BAD, 0
    now = time.time() if now is None else now
    keep, dead = {}, 0
    for k, v in w.items():
        if not isinstance(v, dict):
            continue
        try:
            if now - float(v.get("at") or 0) > dead_keep(v):
                dead += 1
                continue
        except Exception:
            dead += 1
            continue
        keep[str(k)] = v
    return {"windows": keep}, STATE_OK, dead


def _write(obj, file=None):
    """原子落盘：唯一临时名（进程 + 随机），fsync 后 os.replace。失败抛异常给调用方定性。"""
    p = _path(file)
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = "%s.tmp.%d.%s" % (p, os.getpid(), uuid.uuid4().hex[:8])
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp, p)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def _windows_of(obj):
    """接受 {"windows": {...}} 或裸 {hwnd: entry}；结构不对返回 None。"""
    if obj is None:
        return {}
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get("windows"), dict):
        return obj["windows"]
    return obj


def load_ex(file=None):
    """-> (obj|None, state)。bad 时 obj=None；missing 时 obj={"windows":{}}。顺手清死条目。"""
    with _locked(file) as lk:
        obj, st, dead = _read(file)
        if dead and obj is not None and lk["token"]:
            try:
                _write(obj, file)
            except Exception:
                pass
        return obj, st


def load(file=None):
    """兼容旧调用：永远给 {"windows": {...}}；读不出就是空表（要看三态用 load_ex）。"""
    obj, _st = load_ex(file)
    return obj if obj is not None else {"windows": {}}


def save(obj, file=None):
    """-> (ok, why)。接收 {"windows":{...}} 或裸窗口字典（兼容 脊髓统._owner_save 的旧形状）。"""
    win = _windows_of(obj)
    if win is None:
        return False, "归属表结构不对：要 {'windows': {...}} 或 {hwnd: entry}，收到 %s" % type(obj).__name__
    with _locked(file) as lk:
        if not lk["token"]:
            return False, "没拿到归属表跨进程锁（%s，等 %.1fs）" % (_path(file) + ".lock", LOCK_TIMEOUT_S)
        try:
            _write({"windows": win}, file)
            return True, ""
        except Exception as e:
            return False, "写盘失败：%r（%s）" % (e, _path(file))


# ==== 语义操作 ====

def claim(owner, hwnd, task="", ttl=TTL_DEFAULT_S, file=None):
    """成功 -> (True, entry)；被别人占着 -> (False, {code:owner_busy,...})。

    三态失败（不再假装成功）：
      owner_degraded   —— 没拿到跨进程锁，本次不下判也不写（避免无互斥覆盖别人）
      owner_store_bad  —— 表读不出（坏 JSON/结构不对），不覆盖
      owner_store_error—— 读出来了但写不进（只读目录/磁盘满），带原因
      owner_missing / owner_bad_hwnd —— 调用方漏参
    """
    try:
        hwnd = int(hwnd)
    except Exception:
        return False, {"ok": False, "code": "owner_bad_hwnd", "owner": str(owner or ""),
                       "why": "hwnd 不是整数：%r" % (hwnd,)}
    owner = str(owner or "")
    if not owner:
        return False, {"ok": False, "code": "owner_missing", "hwnd": hwnd,
                       "why": "claim 缺 owner（谁是占用者）"}
    now = time.time()
    with _locked(file) as lk:
        if not lk["token"]:
            return False, {"ok": False, "code": "owner_degraded", "hwnd": hwnd, "owner": owner,
                           "why": "归属表跨进程锁 %.1fs 未拿到（%s）；本次不 claim——"
                                  "无互斥下写表会覆盖别人的归属" % (LOCK_TIMEOUT_S, _path(file) + ".lock")}
        obj, st, _dead = _read(file, now)
        if st == STATE_BAD or obj is None:
            return False, {"ok": False, "code": "owner_store_bad", "hwnd": hwnd, "owner": owner,
                           "why": "归属表读不出（坏 JSON/结构不对）：%s；不覆盖它" % _path(file)}
        win = obj["windows"]
        e = win.get(str(hwnd))
        was_live = live(e, now)
        if was_live and str(e.get("owner")) != owner:
            remain = max(0, int(float(e.get("ttl") or TTL_DEFAULT_S) - (now - float(e.get("at") or 0))))
            return False, {"ok": False, "code": "owner_busy", "hwnd": hwnd, "owner": e.get("owner"),
                           "task": e.get("task", ""), "remaining_s": remain,
                           "why": "窗口被 %s 占用（剩 %ds）；要排队请用 POST /task"
                                  % (e.get("owner"), remain)}
        win[str(hwnd)] = {"owner": owner, "task": task, "at": now,
                          "ttl": int(ttl), "pid": os.getpid()}
        try:
            _write(obj, file)
        except Exception as _e:
            return False, {"ok": False, "code": "owner_store_error", "hwnd": hwnd, "owner": owner,
                           "why": "归属表写不进：%r（%s）" % (_e, _path(file))}
        return True, {"ok": True, "hwnd": hwnd, "owner": owner, "task": task, "ttl": int(ttl),
                      "refreshed": bool(was_live and str(e.get("owner")) == owner), "at": now}


def release(hwnd=None, owner=None, file=None, detail=False):
    """删归属。成功 -> 删掉的条数；detail=True -> (n, ok, why)。失败 n=-1。"""
    with _locked(file) as lk:
        if not lk["token"]:
            why = "没拿到归属表跨进程锁（%s）" % (_path(file) + ".lock",)
            return (-1, False, why) if detail else -1
        obj, st, _dead = _read(file)
        if obj is None:
            why = "归属表读不出（%s）；不覆盖它" % (st,)
            return (-1, False, why) if detail else -1
        win = obj["windows"]
        n = 0
        for k, e in list(win.items()):
            if hwnd is not None and str(int(hwnd)) != k:
                continue
            if owner and str(e.get("owner")) != owner:
                continue
            win.pop(k, None)
            n += 1
        if not n:
            return (0, True, "") if detail else 0
        try:
            _write(obj, file)
        except Exception as _e:
            why = "归属表写不进：%r（%s）" % (_e, _path(file))
            return (-1, False, why) if detail else -1
        return (n, True, "") if detail else n


def peek(hwnd, owner=None, now=None, file=None):
    """-> (entry|None, state)。entry 非空 = 被「别人」占着且还活着。

    state=bad 时 entry 恒为 None（读不出＝不拦，与改前沿用「宁放行不崩」的守卫口径），
    但调用方可以凭 state 把「读不出」和「没人占」分开报，不再混成一个 None。
    """
    try:
        hwnd = int(hwnd)
    except Exception:
        return None, STATE_BAD
    obj, st = load_ex(file)
    if obj is None:
        return None, STATE_BAD
    e = obj["windows"].get(str(hwnd))
    if not live(e, now):
        return None, st
    if owner and str(e.get("owner")) == str(owner):
        return None, st
    return e, st


def stats(windows=None, file=None, now=None):
    """-> {total, live, claims_live, owners, file, state}。传 windows 用同一份快照，避免读两次互相矛盾。"""
    st = STATE_OK
    if windows is None:
        obj, st = load_ex(file)
        windows = (obj or {"windows": {}})["windows"]
    now = time.time() if now is None else now
    lv = {k: e for k, e in windows.items() if live(e, now)}
    names = {str(e.get("owner")) for e in lv.values()}
    return {"total": len(windows), "live": len(lv), "claims_live": len(lv),
            "owners": sorted(names), "file": _path(file), "state": st}
