# -*- coding: utf-8 -*-
"""闸门.py —— 唯一让位闸（两个执行层都问它，避免各算各的）
核心问题：GetLastInputInfo 不区分「用户输入」和「我自己注入的输入」（红队 2026-11-20 实测）。
解法：
  1) 每次动作后记下「我最后一次动作的时间」(我上次动作.json)
  2) 判闸时：系统空闲很小，但最后一次输入时间≈我的动作时间 → 判为「是我」，放行
  3) 否则判为她 → 拒绝；API 失败/数据读不到 → fail-closed（拒绝）

2026-12-12（节点 613c2fe1）：钩子自检坏了不再永久降级。
  以前 `if not st.get("ok"): return None` 是硬判定——自检一旦坏掉（2026-12-07 起就没再跑过），
  判据永久退回 GetLastInputInfo，钩子进程却一直活着在写 user_idle.json。
  现在：文件还新鲜、只是自检 ok=false / 过期时，由闸门**自己拉起一次复检**（钩子在吗.py），
  同一 300 秒窗口内只试一次（退避），复检成功就自动回到钩子路径。
  阈值一个都没动：4 秒 / 0.3 容差 / 3 秒新鲜度 / 600 秒陈旧上限。source 如实标判据来自哪，
  不知道就说不知道——绝不把 hook_idle=null 包装成「她空闲」。
用法:
  python 闸门.py check          # rc 0=放行 3=拒绝
  python 闸门.py mark           # 记一次「我刚动过」（动作之后调用）
  python 闸门.py status
"""
import sys, os, json, time, ctypes, threading

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
MINE = os.path.join(HERE, "我上次动作.json")
PERM = r"D:\嘎嘎大鱼\eye-test\perm.json"
MIN_USER_IDLE = 4.0
MINE_TOLERANCE = 0.3          # 最后一次输入时刻与我的动作时刻相差这么多秒内 → 认定是我
                              # （红队 P1：原来 1.2 秒会把她真实的输入也认成我，收到 0.3）

u = ctypes.windll.user32
k = ctypes.windll.kernel32


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_ulong)]


def api_ok():
    try:
        return hasattr(u, "GetLastInputInfo")
    except Exception:
        return False


def last_input():
    """返回 (最后一次输入的墙钟时间, 系统空闲秒数)；失败返回 (None, None)"""
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    if not u.GetLastInputInfo(ctypes.byref(li)):
        return None, None
    now_tick = k.GetTickCount64()
    idle = max(0.0, (now_tick - li.dwTime) / 1000.0)
    return time.time() - idle, idle


def mine_ts():
    try:
        return float(json.load(open(MINE, encoding="utf-8")).get("at", 0))
    except Exception:
        return 0.0


def mark():
    try:
        json.dump({"at": time.time()}, open(MINE, "w", encoding="utf-8"))
    except Exception:
        pass


def perm_allows():
    """perm.json 不存在 = 老行为（允许）；存在但读不出来 = fail-closed（红队 P2）"""
    if not os.path.exists(PERM):
        return True
    try:
        return json.load(open(PERM, encoding="utf-8")).get("allow") is not False
    except Exception:
        return False


IDLE_FILE = r"D:\嘎嘎大鱼\eye-test\user_idle.json"
SELFTEST_FILE = r"D:\嘎嘎大鱼\eye-test\hook_selftest.json"

# ── 自检自愈（2026-12-12 节点 613c2fe1） ────────────────────────────────────────
SELFTEST_MAX_AGE_MS = 600000.0   # 老规矩不动：自检 10 分钟内做过才采信
RECHECK_BACKOFF = 300.0          # 复检退避：同一窗口内只试一次，别把自检当轮询打
RECHECK_STATE = r"D:\嘎嘎大鱼\eye-test\钩子复检状态.json"   # 上次复检的时刻（mtime 即时间戳；运行时状态放 eye-test，不污染工具目录）
RECHECK_COUNT = 0                # 本进程内真正触发过几次复检（测试按它断言，不靠看日志）
_LAST_RECHECK_NOW = 0.0          # 状态文件写不进去时的进程内退避时刻（m1：只兜底，落盘成功就归零）
# review-2 m4：来源标注与「值是不是本文件读出来的」都按线程存。
# 反射服务.py 是多线程的；原来放在模块级 dict 里，B 线程会把 A 线程的 LAST_CHECK 覆盖掉，
# 回执的「判据来源」会张冠李戴（只影响标注，不影响放行/拒绝）。threading.local 不加锁、不阻塞。
_TLS = threading.local()


def _tls(name, factory):
    d = getattr(_TLS, name, None)
    if d is None:
        d = factory()
        setattr(_TLS, name, d)
    return d


def _last_check():
    """本线程最近一次 check() 的判据来源 {source, why, at}。"""
    return _tls("check", lambda: {"source": None, "why": "", "at": 0.0})


def _last_read():
    """本线程最近一次 hook_idle() 真读到的结果（连同序号）：check() 用它判「这次的值是读出来的还是被打桩的」"""
    return _tls("read", lambda: {"info": None, "seq": 0})


def _selftest_verdict():
    """自检能不能采信。返回 (ok, why)。ok=True 只代表「文件说钩子在收事件且没过期」。"""
    try:
        if not os.path.exists(SELFTEST_FILE):
            return False, "自检文件不存在（钩子自检从没跑过）"
        st = json.load(open(SELFTEST_FILE, encoding="utf-8"))
    except Exception as e:
        return False, "自检文件读不出来：%s: %s" % (type(e).__name__, str(e)[:80])
    if not st.get("ok"):
        return False, "自检失败：%s" % (st.get("why") or "自检 ok=false")
    try:
        age_ms = time.time() * 1000.0 - float(st.get("at", 0) or 0)
    except Exception:
        return False, "自检时间戳读不出来"
    if age_ms > SELFTEST_MAX_AGE_MS:
        return False, "自检已过期 %.0f 秒（采信上限 %.0f 秒）" % (age_ms / 1000.0,
                                                                SELFTEST_MAX_AGE_MS / 1000.0)
    return True, ""


def _last_recheck_at():
    """上次复检的时刻。用状态文件的 mtime，比解析 JSON 便宜，坏文件也不影响时钟。

    2026-12-12（review-1 m1）：状态落盘失败时（eye-test 权限变化 / 路径被占成目录 / 磁盘满），
    进度记在进程内 _LAST_RECHECK_NOW——否则这里恒 0，每次 hook_read 都再拉一个子进程。"""
    try:
        file_at = os.path.getmtime(RECHECK_STATE)
    except Exception:
        file_at = 0.0
    return max(file_at, _LAST_RECHECK_NOW)


def _note_recheck(now):
    """落一次复检时刻。review-2 m2 起调用点在 spawn 成功之后（起不来的复检不消耗退避）。
    返回是否落盘成功；失败时把时刻记进进程内（见 _last_recheck_at），退避照样成立。"""
    global _LAST_RECHECK_NOW
    try:
        os.makedirs(os.path.dirname(RECHECK_STATE), exist_ok=True)
        with open(RECHECK_STATE, "w", encoding="utf-8") as f:
            json.dump({"at": now}, f)
        os.utime(RECHECK_STATE, (now, now))
    except Exception:
        _LAST_RECHECK_NOW = now
        return False
    # 落盘成功就以文件为准：文件 mtime 可被测试回拨（rewind_backoff），内存值只做兜底
    _LAST_RECHECK_NOW = 0.0
    return True


def spawn_recheck_default():
    """拉起一次真正的自检（钩子在吗.py 独立进程：注入 ±1px、看 any 涨没涨、写自检文件）。
    独立进程而不是线程：`闸门.py status` 这种短命进程退出时不能把复检掐死。"""
    import subprocess
    script = os.path.join(HERE, "钩子在吗.py")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    subprocess.Popen([sys.executable, script], cwd=HERE, creationflags=flags,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# 可替换（测试打桩用；生产走上面这个真身）
SPAWN_RECHECK = spawn_recheck_default


def maybe_recheck(why, now=None):
    """自检坏了就自己修：触发一次复检；300 秒内不重复触发。返回回执 dict（写进 status）。

    review-2 m2：先起复检、起得来才计数与写退避。原来计数在前、spawn 在后，spawn 抛异常时
    既虚增 RECHECK_COUNT，又已经把 300 秒退避吃掉（期间没人再试），回执却还有 spawned=True 的影子。
    现在起不来就 spawned=False、计数不动、退避不写——下一次读还能立刻重试（起不来本来就不该等 5 分钟）。
    """
    global RECHECK_COUNT
    now = time.time() if now is None else now
    last = _last_recheck_at()
    gap = (now - last) if last else None
    if last and gap < RECHECK_BACKOFF:
        return {"spawned": False, "why": why, "last_ago": round(gap, 1),
                "next_in": round(RECHECK_BACKOFF - gap, 1)}
    try:
        SPAWN_RECHECK()
    except Exception as e:
        return {"spawned": False, "why": "复检起不来：%s: %s" % (type(e).__name__, str(e)[:120]),
                "last_ago": round(gap, 1) if last else None, "n": RECHECK_COUNT}
    RECHECK_COUNT += 1
    _stored = "file" if _note_recheck(now) else "memory"
    return {"spawned": True, "why": why, "n": RECHECK_COUNT,
            "state_stored": _stored,
            "last_ago": round(gap, 1) if last else None}


def hook_read(max_age=3.0, allow_recheck=True):
    """读钩子状态，连同「这条判据是哪来的」一起回。

    返回 {source, hook_idle, hook_why, idle_file_age, recheck}：
      · source="hook"：钩子在用，hook_idle 是它统计的真人空闲秒；
      · source="GetLastInputInfo"：钩子**没在用**，hook_idle 一律 None（不知道就说不知道），
        hook_why 写清为什么不用它；自检坏了但钩子文件还在写时，recheck 记录这次自修尝试。
    采信条件与老版一字不变：文件存在、mtime ≤ max_age、自检 ok 且 10 分钟内做过。
    """
    info = {"source": "GetLastInputInfo", "hook_idle": None, "hook_why": "",
            "idle_file_age": None, "recheck": None}
    try:
        if not os.path.exists(IDLE_FILE):
            info["hook_why"] = "user_idle.json 不存在（钩子没起过）"
            return info
        age = time.time() - os.path.getmtime(IDLE_FILE)
        info["idle_file_age"] = round(age, 2)
        if age > max_age:
            info["hook_why"] = "user_idle.json 已 %.1f 秒没刷新（采信上限 %.0f 秒）" % (age, max_age)
            return info
        ok, why = _selftest_verdict()
        if not ok:
            info["hook_why"] = why
            # 钩子进程活着（文件每秒都在写）只是自检坏了 → 这是唯一能自修的情形：
            # 拉起一次复检。钩子压根没在写文件时（上一分支）复检也修不回来，不白放 ±1px 注入。
            if allow_recheck:
                info["recheck"] = maybe_recheck(why)
            return info
        j = json.load(open(IDLE_FILE, encoding="utf-8"))
        info["hook_idle"] = float(j.get("idleSec", 99))
        info["source"] = "hook"
        return info
    except Exception as e:
        info["hook_why"] = "读钩子状态出错：%s: %s" % (type(e).__name__, str(e)[:80])
        return info


def hook_idle(max_age=3.0):
    """优先读低级钩子写的 user_idle.json（input_watch.py，已按 INJECTED 标志过滤掉我自己注入的输入）。
    只有文件够新鲜、自检也通过才采信；否则返回 None，退回时间邻近法。
    2026-11-20：她问「还不会抢操作吗」——时间邻近法有一档弱（mark 后 0.3s 内她的真实输入会被认成我），
    钩子法是按 INJECTED 标志从源头区分的，才是正解。
    2026-12-12：自检坏了会在这里顺手触发一次复检（300s 退避），见 hook_read()。
    仍然是 check() 取钩子值的**唯一入口**——验收.py:205-212 / 验收清单.py:312 靠替换本函数注入判定分支，
    改成直接调 hook_read() 会让那两条验收夹具静默失效。"""
    info = hook_read(max_age)
    lr = _last_read()
    lr["info"] = info
    lr["seq"] += 1
    return info["hook_idle"]


def last_source():
    """最近一次 check() 采信的判据来源（脊髓统回执用它写 gate_source）。没问过就是 None。
    review-2 m4：按线程取——别的线程那次 check 的来源不算这条请求的，取不到就说没问过。"""
    return _last_check().get("source")


def check():
    lc = _last_check()
    lr = _last_read()
    if not perm_allows():
        lc.update({"source": "perm-closed", "why": "允许操作已关闭", "at": time.time()})
        return 3, "允许操作已关闭"
    _seq0 = lr["seq"]
    hidle = hook_idle()          # 走唯一入口，保持可被打桩（验收夹具）
    info = lr["info"] if lr["seq"] != _seq0 else None
    if info is not None:
        lc.update({"source": info["source"], "why": info["hook_why"], "at": time.time()})
    else:
        # hook_idle 被外部替换：这次的值不是本文件读出来的，来源就是「不知道」，不许假装是钩子
        lc.update({"source": None, "why": "hook_idle 被外部替换（打桩），判据来源未知",
                   "at": time.time()})
    if hidle is not None:
        # 钩子在线：它只统计真人输入，我注入的点击不会污染它
        if hidle < MIN_USER_IDLE:
            return 3, "她 %.1f 秒前还在动键鼠（低级钩子判定）" % hidle
        return 0, ""
    if not api_ok():
        return 3, "拿不到 GetLastInputInfo（fail-closed，宁可不做）"
    last_wall, idle = last_input()
    if idle is None:
        return 3, "读不到空闲时间（fail-closed）"
    mine = mine_ts()
    if idle < MIN_USER_IDLE:
        # 最近这次输入是不是我自己发的？
        if mine and last_wall is not None and abs(last_wall - mine) <= MINE_TOLERANCE:
            return 0, "最近一次输入是我自己的动作（%.1f 秒前），放行" % (time.time() - mine)
        return 3, "她 %.1f 秒前还在动键鼠" % idle
    return 0, ""


def status_dict():
    """status 的回执。钩子状态只读一次（老版 137/139 各读一次，两次判定可能不一致）。
    source 不是 "hook" 时 hook_idle 必为 null——不拿「不知道」冒充「她空闲」。"""
    info = hook_read()
    last_wall, idle = last_input()
    return {"idle_sec": idle,
            "hook_idle": info["hook_idle"],
            "source": info["source"],
            "hook_why": info["hook_why"],
            "recheck": info["recheck"],
            "mine_ago": (time.time() - mine_ts()) if mine_ts() else None,
            "perm": perm_allows()}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "mark":
        mark()
        print(json.dumps({"ok": True, "marked": True}, ensure_ascii=False)); return 0
    if cmd == "status":
        print(json.dumps(status_dict(), ensure_ascii=False)); return 0
    rc, why = check()
    print(json.dumps({"ok": rc == 0, "gate": rc, "why": why,
                      "source": last_source()}, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
