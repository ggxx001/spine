# 进程归属.py —— 「这次弧/这个 run 拉起的东西，收尾时只关我自己起的」
#
# 2026-12-14（债 arc-hygiene-shim-dead）：弧.py 一直调 `import 卫生; 卫生.record_launch/
# alive/find_by_title/is_unsaved/close_hwnd/begin_run/close_run/light_sweep/end_run`，
# 而 `工具/界面反射/卫生.py` 是**仓库卫生扫描器**（check_compile/scan_temp/scan_bak），
# 一个同名模块撞车上——那些调用全被 try/except 吞掉：
#   · launch 步的进程归属记录从没落过；
#   · close_own 步永远走 except，ok=False；
#   · 弧收尾的「只关我自己起的」整段失效（回执里那句「收尾清理异常 AttributeError」就是它）。
# 本模块只做这一件事，接口按 弧.py 的调用面来。
#
# 红线（与她定的一致）：**只发 WM_CLOSE，绝不 TerminateProcess**；她正在用的窗口（前台 pid）、
# 系统外壳进程、白名单一律跳过；标题以 `*` 开头的（未保存）不碰——关它会弹保存框＝替她做决定。
import ctypes
import ctypes.wintypes as wintypes
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
RUN_DIR = os.path.join(BASE, "运行")
LEDGER = os.path.join(RUN_DIR, "弧启动归属.jsonl")

WM_CLOSE = 0x0010
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080

# 系统外壳/输入法/桌面合成：关了会让她正在用的东西变形或弹错
_WHITELIST_EXE = {
    "explorer.exe", "dwm.exe", "applicationframehost.exe", "textinputhost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe",
    "searchapp.exe", "sihost.exe", "ctfmon.exe", "taskmgr.exe",
}

_u = ctypes.windll.user32
_k = ctypes.windll.kernel32
_psapi = ctypes.windll.psapi


def _win_title(h):
    n = _u.GetWindowTextLengthW(h)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    _u.GetWindowTextW(h, buf, n + 1)
    return buf.value


def _win_pid(h):
    pid = wintypes.DWORD(0)
    _u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return int(pid.value)


def _pid_exe(pid):
    """进程 exe 名（小写）。取不到回空串——按「认不出」处理，别当白名单。

    2026-12-14（债 core-exe-name-clones）：实现在 坐标.exe_of_pid（全仓唯一一份）。
    """
    try:
        import 坐标 as _C
        return _C.exe_of_pid(pid)
    except Exception:
        return ""


def alive(pid):
    """进程还活着吗。OpenProcess 拿得到句柄且退出码 = STILL_ACTIVE(259) 才算活。"""
    try:
        pid = int(pid)
    except Exception:
        return False
    if pid <= 0:
        return False
    h = _k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD(0)
        if not _k.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == 259
    finally:
        _k.CloseHandle(h)


def _visible_windows():
    """当前所有「有标题、看得见、不是工具窗」的顶层窗 → [(hwnd, pid, title)]。"""
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(h, _l):
        if not _u.IsWindowVisible(h):
            return True
        t = _win_title(h)
        if not t.strip():
            return True
        ex = _u.GetWindowLongW(h, _GWL_EXSTYLE)
        if ex & _WS_EX_TOOLWINDOW:
            return True
        out.append((int(h), _win_pid(h), t))
        return True

    _u.EnumWindows(_cb, 0)
    return out


def find_by_title(title):
    """按标题找窗：字符串 → 大小写不敏感的全等或包含；列表 → 任一命中。返回 [(hwnd, pid, title)]。"""
    wants = [title] if isinstance(title, str) else list(title or ())
    wants = [str(w) for w in wants if str(w or "").strip()]
    if not wants:
        return []
    hits = []
    for h, p, t in _visible_windows():
        for w in wants:
            if t == w or w.lower() in t.lower():
                hits.append((h, p, t))
                break
    return hits


def is_unsaved(title):
    """标题以 `*` 开头 = 有未保存改动（记事本/VS Code/Office 都这么标）。这种窗不许自动关。"""
    return str(title or "").strip().startswith("*")


def close_hwnd(hwnd):
    """只发 WM_CLOSE。返回是否投递成功（投递成功 ≠ 对方关了）。"""
    try:
        return bool(_u.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0))
    except Exception:
        return False


# ==== 归属账本 ====

def record_launch(pid, path, title="", run_id=""):
    """记一条「这个 pid 是某次弧拉起的」。写失败不抛（弧不因此中断）。"""
    try:
        os.makedirs(RUN_DIR, exist_ok=True)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "run_id": run_id or "",
               "pid": int(pid), "path": path or "", "title": title or ""}
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


def _run_launches(run_id):
    if not os.path.exists(LEDGER):
        return []
    out = []
    with open(LEDGER, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if str(rec.get("run_id") or "") == str(run_id):
                out.append(rec)
    return out


def _snap_path(run_id):
    return os.path.join(RUN_DIR, "_归属快照_%s.json" % str(run_id).replace("#", "_").replace("/", "_"))


def begin_run(run_id):
    """弧开始前快照一次可见窗口，收尾时只关「这次之后新出现的」。"""
    try:
        os.makedirs(RUN_DIR, exist_ok=True)
        snap = {"ts": time.time(), "wins": [[h, p, t] for h, p, t in _visible_windows()]}
        with open(_snap_path(run_id), "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        return True
    except Exception:
        return False


def _load_snap(run_id):
    try:
        with open(_snap_path(run_id), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"wins": []}


def _freed_mb(pids):
    """尽力估释放的内存；拿不到就算 0（回执要一个数，但不许编）。"""
    total = 0
    for pid in pids:
        h = _k.OpenProcess(0x1000 | 0x0400, False, int(pid))   # QUERY_INFORMATION | VM_READ
        if not h:
            continue
        try:
            class _PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            if _psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
                total += int(pmc.WorkingSetSize)
        finally:
            _k.CloseHandle(h)
    return round(total / (1024.0 * 1024.0), 1)


def _close_targets(run_id, before):
    """本轮该关的窗：本次新出现的 + 记账里属于这个 run 的，且不在白名单/不是她正在用的。"""
    fg_pid = _win_pid(_u.GetForegroundWindow() or 0)
    before_h = {int(x[0]) for x in before}
    owned_pid = {int(r.get("pid") or 0) for r in _run_launches(run_id)}
    closed, skipped, pids = 0, 0, []
    for h, p, t in _visible_windows():
        if h in before_h and p not in owned_pid:
            continue                                     # 弧之前就有、也不是我起的
        if not (h not in before_h or p in owned_pid):
            continue
        why_skip = ""
        if p == fg_pid:
            why_skip = "她正在用"
        elif _pid_exe(p) in _WHITELIST_EXE:
            why_skip = "系统外壳"
        elif is_unsaved(t):
            why_skip = "未保存"
        if why_skip:
            skipped += 1
            continue
        if close_hwnd(h):
            closed += 1
            pids.append(p)
    return closed, skipped, pids


def close_run(run_id):
    """收尾：关掉本次弧拉起的、且安全可关的窗口。返回 {closed, skipped, freed_mb}。"""
    snap = _load_snap(run_id)
    before = snap.get("wins") or []
    closed, skipped, pids = _close_targets(run_id, before)
    if closed:
        time.sleep(0.6)                                   # 给 WM_CLOSE 一点时间落地
    return {"closed": closed, "skipped": skipped, "freed_mb": _freed_mb(sorted(set(pids)))}


def light_sweep(run_id):
    """再扫一遍（有的应用要两下才关）。只数，不重复记账。"""
    t0 = time.time()
    snap = _load_snap(run_id)
    closed, _skipped, _pids = _close_targets(run_id, snap.get("wins") or [])
    return {"closed": closed, "ms": int((time.time() - t0) * 1000)}


def end_run(run_id):
    """删本次快照；账本里的行留着（事后能查是谁起的）。"""
    try:
        os.remove(_snap_path(run_id))
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "self":
        me = os.getpid()
        print(json.dumps({"alive_self": alive(me), "alive_0": alive(0),
                          "unsaved_star": is_unsaved("*未保存 - 记事本"),
                          "unsaved_plain": is_unsaved("无标题 - 记事本"),
                          "windows": len(_visible_windows()),
                          "ledger": LEDGER}, ensure_ascii=False, indent=1))
    else:
        print("用法: python 进程归属.py self")
