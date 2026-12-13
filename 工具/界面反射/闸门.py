# -*- coding: utf-8 -*-
"""闸门.py —— 唯一让位闸（两个执行层都问它，避免各算各的）
核心问题：GetLastInputInfo 不区分「用户输入」和「我自己注入的输入」（红队 2026-11-20 实测）。
解法：
  1) 每次动作后记下「我最后一次动作的时间」(我上次动作.json)
  2) 判闸时：系统空闲很小，但最后一次输入时间≈我的动作时间 → 判为「是我」，放行
  3) 否则判为她 → 拒绝；API 失败/数据读不到 → fail-closed（拒绝）
用法:
  python 闸门.py check          # rc 0=放行 3=拒绝
  python 闸门.py mark           # 记一次「我刚动过」（动作之后调用）
  python 闸门.py status
"""
import sys, os, json, time, ctypes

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


def hook_idle(max_age=3.0):
    """优先读低级钩子写的 user_idle.json（input_watch.py，已按 INJECTED 标志过滤掉我自己注入的输入）。
       只有文件够新鲜才采信；否则返回 None，退回时间邻近法。
       2026-11-20：她问「还不会抢操作吗」——时间邻近法有一档弱（mark 后 0.3s 内她的真实输入会被认成我），
       钩子法是按 INJECTED 标志从源头区分的，才是正解。"""
    try:
        if not os.path.exists(IDLE_FILE):
            return None
        if time.time() - os.path.getmtime(IDLE_FILE) > max_age:
            return None
        # 2026-11-29：文件新鲜不等于钩子在收事件（实测进程活着、每秒写文件，any 却一直不涨）。
        # 只有自检（注入 1px 看 any 有没有涨）通过且 10 分钟内做过，才采信钩子。
        try:
            st = json.load(open(SELFTEST_FILE, encoding="utf-8"))
            if not st.get("ok"):
                return None
            if time.time() * 1000 - float(st.get("at", 0)) > 600000:
                return None
        except Exception:
            return None
        j = json.load(open(IDLE_FILE, encoding="utf-8"))
        return float(j.get("idleSec", 99))
    except Exception:
        return None


def human_busy():
    """她是否还在动键鼠 —— 让位判据的**唯一**实现，阈值唯一来源 MIN_USER_IDLE。

    红线 6：她停手满 MIN_USER_IDLE 秒才算「空」，才允许本层动一下。
    返回 (busy, why, idle_sec, source)：
      busy=True  → 现在不许动；why 是给回执的一句话（带读数与判据）
      busy=False → 可以动；why 说明凭什么放（钩子读数 / 最近这次输入是我自己的）
      idle_sec   → 量到的「她上一次真动键鼠」秒数；判不了是 None
      source     → "hook"（低级钩子，按 INJECTED 标志滤掉我注入的输入）/"GetLastInputInfo"
    判不了（API 失败、读不到）→ busy=True，fail-closed，宁可不做。

    2026-12-13（债 act-local-move-yield-150ms）：动作_本地 原来在移动途中自己判
    `_idle_ms() < 150`、输入序列.ps1 也是 150ms、脊髓统 里另写一个 4.0——同一件事三套阈值。
    现在「她停手多久才允许我动」只有这一个数：MIN_USER_IDLE。调用方只许问本函数，
    不许再写秒数或毫秒数（动作_本地._yield_busy / 输入序列.ps1 的 $script:YieldMs 都取这里）。
    """
    hidle = hook_idle()
    if hidle is not None:
        # 钩子在线：它只统计真人输入，我注入的点击不会污染它
        if hidle < MIN_USER_IDLE:
            return True, "她 %.1f 秒前还在动键鼠（低级钩子判定）" % hidle, hidle, "hook"
        return False, "", hidle, "hook"
    if not api_ok():
        return True, "拿不到 GetLastInputInfo（fail-closed，宁可不做）", None, "GetLastInputInfo"
    last_wall, idle = last_input()
    if idle is None:
        return True, "读不到空闲时间（fail-closed）", None, "GetLastInputInfo"
    if idle < MIN_USER_IDLE:
        mine = mine_ts()
        if mine and last_wall is not None and abs(last_wall - mine) <= MINE_TOLERANCE:
            return (False, "最近一次输入是我自己的动作（%.1f 秒前），放行" % (time.time() - mine),
                    idle, "GetLastInputInfo")
        return True, "她 %.1f 秒前还在动键鼠" % idle, idle, "GetLastInputInfo"
    return False, "", idle, "GetLastInputInfo"


def check():
    """让位闸的唯一判定入口：rc 0=放行 3=拒绝；why 说清凭什么（读数 + 判据来源）。"""
    if not perm_allows():
        return 3, "允许操作已关闭"
    busy, why, _idle, _src = human_busy()
    return (3, why) if busy else (0, why)


# ================================================================ 统一闸：让位闸 + 提权闸
# 2026-12-13（fix-D / 问题 flow-executor-self-gate-bypass）：
# 序列.py / 批处理这类「自己跑闸」的执行器原来只跑 `动作.ps1 -Action probe` 再抠字符串
# （`"gate ok=True" in blob`），既没有提权闸，也不认识让位闸的超时值（执行器里硬编码
# 6.0/0.0）。于是这里给出**唯一**入口 guard_common：目标怎么定、超时等多久、被谁拦，
# 全在这一处；执行器只许消费 (ok, why, gate_kind)，不许自己判、不许自己写秒数。
# 「比权限」仍然只有一份实现（坐标.elevation_gate_hwnd），本文件只做目标定位 + 补进程名。

GATE_KIND_YIELD = "让位闸"
GATE_KIND_ELEV = "提权闸"
# 让位闸的等待预算：只在闸门里有数，执行器不许再写 6.0/0.0。
STEP_GATE_TIMEOUT = 6.0          # 非首步：她可能正在动键鼠，最多等这么久
FIRST_STEP_GATE_TIMEOUT = 0.0    # 首步：她还没被打扰过，不等（与旧口径 i>1 才等一致）
GATE_POLL_S = 0.4                # 等待时每这么久探一次（沿用旧节奏）
# 完全不发键鼠的步：没有目标窗口，不该被提权闸拦（让位闸照旧）
NO_INPUT_KINDS = frozenset({"wait", "stable", "expect", "gate", "run"})

LAST = {}                        # 最近一次判定的完整读数（自证/排查用，不是回执）


def gate_timeout(step=0, kind=None):
    """这一步让位闸最多等多久——**唯一来源**。执行器传步号，不传秒数。

    step <= 1（首步）不等；其余等 STEP_GATE_TIMEOUT。整批可用环境变量
    SPINE_GATE_TIMEOUT 覆盖（自证时用它证明执行器跟着闸门走，而不是写死 6.0）。
    """
    env = os.environ.get("SPINE_GATE_TIMEOUT")
    if env not in (None, ""):
        try:
            v = float(env)
            if v >= 0 and v == v:      # 负数/NaN 不认
                return v
        except Exception:
            pass
    try:
        step = int(step or 0)
    except Exception:
        step = 0
    return FIRST_STEP_GATE_TIMEOUT if step <= 1 else STEP_GATE_TIMEOUT


def _proc_name(pid):
    """pid → 进程名（只用于把 why 写清是哪个进程；取不到返回空串，不影响判定）。"""
    try:
        pid = int(pid or 0)
        if pid <= 0:
            return ""
        ctypes2 = ctypes
        h = ctypes2.windll.kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes2.create_unicode_buffer(1024)
            n = ctypes2.c_ulong(1024)
            if ctypes2.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes2.byref(n)):
                return os.path.basename(buf.value or "")
        finally:
            ctypes2.windll.kernel32.CloseHandle(h)
    except Exception:
        return ""
    return ""


def _fg_hwnd():
    try:
        return int(u.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _elev(hwnd=0, point=None, keyboard=False):
    """提权闸：返回 (拒绝回执或 None, 用到的 hwnd, 目标来源)。判不了 → 回执（fail-closed）。

    目标解析沿用 脊髓统.gate_before_motor 的同一链，不另造一套：
      声明窗口 hwnd → 字面落点 point → 前台（键盘的目标就是焦点窗口）。
    """
    try:
        import 提权闸 as EG
    except Exception as e:          # 提权闸.py 坏了也必须 fail-closed
        return ({"ok": False, "need_user": True, "reason": "unknown_elevation",
                 "why": "提权闸不可用（提权闸.py 导入失败：%s: %s），判不了就不动"
                        % (type(e).__name__, str(e)[:120])}, int(hwnd or 0), "none")
    h = int(hwnd or 0)
    src = "hwnd"
    if not h and point:
        src = "point"
        try:
            h = int(EG.XY._hwnd_at_point(int(point[0]), int(point[1])) or 0) if EG.XY else 0
        except Exception:
            h = 0
    if not h:
        src = "fg" if not point else "point-empty"
        h = _fg_hwnd()
    if h:
        return EG.for_hwnd(h), h, src
    # 落点下没有窗口、也读不到前台：for_point 的既有口径是「没有进程会吃这份输入」→ 放行。
    return EG.for_point(int(point[0]), int(point[1])) if point else EG.for_fg(), 0, src


def _elev_why(d, hwnd=0):
    """把拒绝回执写成一句人话：拦的是哪个进程、为什么。"""
    why = (d.get("why") or d.get("reason") or "目标进程权限高于本进程")
    tgt = d.get("target") or {}
    pid = 0
    for _v in (tgt.get("pid"), d.get("pid")):
        try:
            pid = int(_v or 0)
            if pid:
                break
        except Exception:
            pid = 0
    name = _proc_name(pid)
    bits = []
    if name:
        bits.append("进程 %s" % name)
    if pid:
        bits.append("pid=%d" % pid)
    il = tgt.get("level") if isinstance(tgt, dict) else None
    if il:
        bits.append("完整性 %s" % il)
    if hwnd:
        bits.append("hwnd=%s" % int(hwnd))
    return "%s（%s）" % (why, "，".join(bits)) if bits else why


def guard_common(step=0, hwnd=0, point=None, keyboard=False, kind=None,
                 timeout=None, want_win=None):
    """让位闸 + 提权闸的**唯一**入口。返回 (ok, why, gate_kind)。

    放行 → (True, "", "")；被拒 → (False, "<说清谁在拦、拦的是什么>", "让位闸"|"提权闸")。
    - 先提权闸：确定性判据，等也没用 → 立刻拒，一个字节都不发。
    - 再让位闸：她动键鼠就等她停手满 MIN_USER_IDLE，最多 gate_timeout(step) 秒。
    - 放行前**复核**一次提权闸：等待期间前台/落点可能换人（只加严，不放水）。
    timeout 不给就用 gate_timeout(step) —— 执行器不许自己写秒数。
    完整读数留在 LAST（含 timeout/waited/probes/hwnd/source），自证时直接打印。
    """
    global LAST
    t_all = time.time()
    tmo = gate_timeout(step, kind) if timeout is None else max(0.0, float(timeout))
    kd = str(kind or "")
    rec = {"step": step, "kind": kd or None, "timeout": round(tmo, 3),
           "hwnd": int(hwnd or 0), "point": (list(point) if point else None),
           "keyboard": bool(keyboard), "source": None, "probes": 0,
           "waited": 0.0, "ok": False, "why": "", "gate_kind": "",
           "elev_checked": False, "at": time.time()}
    _needs_elev = kd not in NO_INPUT_KINDS

    def _close(ok, why, gk):
        global LAST
        rec["ok"] = bool(ok)
        rec["why"] = why or ""
        rec["gate_kind"] = gk or ""
        rec["waited"] = round(time.time() - t_all, 3)
        LAST = dict(rec)
        return bool(ok), rec["why"], rec["gate_kind"]

    # ---- 1) 提权闸
    if _needs_elev:
        d, h, src = _elev(hwnd=hwnd, point=point, keyboard=keyboard)
        rec["hwnd"] = int(h or 0)
        rec["source"] = src
        rec["elev_checked"] = True
        if d:
            return _close(False, "提权闸：%s" % _elev_why(d, h), GATE_KIND_ELEV)

    # ---- 2) 让位闸（等她停手；等多久由闸门给）
    t0 = time.time()
    why = ""
    while True:
        rec["probes"] += 1
        rc, why = check()
        if rc == 0:
            break
        _el = time.time() - t0
        if _el >= tmo:
            return _close(False, "让位闸：%s（预算 %.1fs，已等 %.2fs）"
                                 % (why or "她还在动键鼠，或允许操作关了", tmo, _el),
                          GATE_KIND_YIELD)
        time.sleep(max(0.0, min(GATE_POLL_S, tmo - _el)))

    # ---- 3) 复核提权闸（等的过程里前台可能换人）
    if _needs_elev:
        d2, h2, src2 = _elev(hwnd=hwnd, point=point, keyboard=keyboard)
        if d2:
            rec["hwnd"] = int(h2 or 0)
            rec["source"] = src2
            return _close(False, "提权闸：%s（放行前复核）" % _elev_why(d2, h2), GATE_KIND_ELEV)
    return _close(True, "", "")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "mark":
        mark()
        print(json.dumps({"ok": True, "marked": True}, ensure_ascii=False)); return 0
    if cmd == "status":
        last_wall, idle = last_input()
        print(json.dumps({"idle_sec": idle, "hook_idle": hook_idle(),
                          "mine_ago": (time.time() - mine_ts()) if mine_ts() else None,
                          "perm": perm_allows(), "source": ("hook" if hook_idle() is not None else "GetLastInputInfo")},
                         ensure_ascii=False)); return 0
    if cmd == "guard":
        # 统一闸的最小命令行探针：python 闸门.py guard [--step N] [--hwnd N] [--point X Y]
        #                                         [--keyboard] [--kind K] [--timeout S]
        a = sys.argv[2:]
        kw = {"step": 0, "hwnd": 0, "point": None, "keyboard": False,
              "kind": None, "timeout": None}
        i = 0
        while i < len(a):
            if a[i] == "--step" and i + 1 < len(a):
                kw["step"] = int(a[i + 1]); i += 2
            elif a[i] == "--hwnd" and i + 1 < len(a):
                kw["hwnd"] = int(a[i + 1], 0); i += 2
            elif a[i] == "--point" and i + 2 < len(a):
                kw["point"] = (int(a[i + 1]), int(a[i + 2])); i += 3
            elif a[i] == "--keyboard":
                kw["keyboard"] = True; i += 1
            elif a[i] == "--kind" and i + 1 < len(a):
                kw["kind"] = a[i + 1]; i += 2
            elif a[i] == "--timeout" and i + 1 < len(a):
                kw["timeout"] = float(a[i + 1]); i += 2
            else:
                i += 1
        ok, why, gk = guard_common(**kw)
        print(json.dumps({"ok": ok, "why": why, "gate_kind": gk, "last": LAST},
                         ensure_ascii=False))
        return 0 if ok else 3
    if cmd == "threshold":
        # 唯一的「她停手多久才允许我动」——给 PowerShell 侧取数用（输入序列.ps1 / 动作.ps1），
        # 免得它在自己的文件里再写一个 150 或 4000。
        print(json.dumps({"ok": True, "const": "闸门.MIN_USER_IDLE",
                          "s": MIN_USER_IDLE, "ms": int(round(MIN_USER_IDLE * 1000))},
                         ensure_ascii=False)); return 0
    rc, why = check()
    print(json.dumps({"ok": rc == 0, "gate": rc, "why": why,
                      "min_user_idle_s": MIN_USER_IDLE,
                      "min_user_idle_ms": int(round(MIN_USER_IDLE * 1000)),
                      "threshold_source": "闸门.MIN_USER_IDLE"}, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
