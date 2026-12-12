# -*- coding: utf-8 -*-
"""输入审计 —— 把「绕过脊髓直接注入键鼠」这件事变得可发现（不做拦截）。

背景（她 2026-11-27 要求）：要让其他会话不能「完全无意识非语言自主操控」。物理上禁止别的
进程调鼠标做不到，能做到的是让绕行可被发现、让脊髓的入口最便宜。

原理：每 0.2s 读 GetLastInputInfo（系统最近一次输入的时刻）+ 动作账本.jsonl（脊髓统.py
_ledger 写的那个）。若「最后输入时刻」落在账本任何一条 ±1.0s 之外、且 8 秒内没有账本记录，
就当作「未登记输入」记一条到 未登记输入.jsonl。

关键边界（ambiguous:true）：GetLastInputInfo 只给「最近一次输入」，不区分「她本人真在动键鼠」
还是「别的脚本在注入」——两者都不会有账本记录。所以这个能力只做**归因线索**，不做拦截、不做
告警拦截，谁用了看记录自己去判断。

开关：环境变量 SPINE_AUDIT=0 关（默认 1 开）；SPINE_AUDIT_MAX 设未登记记录上限（默认 10000，
防日志爆炸）。

用法：
  python 输入审计.py --seconds 60    跑 60 秒，结束输出 登记/未登记 条数 + top 前台 exe
"""
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
MSG_LEDGER = os.path.join(HERE, "动作账本.jsonl")
OUT_PATH = os.path.join(HERE, "未登记输入.jsonl")


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _idle_info():
    """返回 (idle_ms, last_input_wallclock) 或 None（读不到）。"""
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        tick = ctypes.windll.kernel32.GetTickCount64()
        idle_ms = int(tick) - int(lii.dwTime)
        # last_input_wall = 现在 - 已空闲时长；用 wall clock 好跟账本 ts 对齐
        last_input_wall = time.time() - idle_ms / 1000.0
        return idle_ms, last_input_wall
    except Exception:
        return None


def _foreground_exe():
    """前台窗口进程映像名（小写、不含路径）。取不到返回空串。"""
    try:
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        hwnd = u.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        k.OpenProcess.restype = wintypes.HANDLE
        h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return os.path.basename(buf.value).lower()
            return ""
        finally:
            k.CloseHandle(h)
    except Exception:
        return ""


def _parse_ts(s):
    """账本 ts 是本地时间 'YYYY-MM-DD HH:MM:SS'，转 wall clock 秒。"""
    try:
        import datetime
        return time.mktime(datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timetuple())
    except Exception:
        return None


def _read_ledger_incremental(state):
    """增量读 动作账本.jsonl。state={size,times,last_raw_ts}。文件回退/轮转时重置。"""
    try:
        sz = os.path.getsize(MSG_LEDGER)
    except Exception:
        sz = 0
    if sz == 0:
        state["size"] = 0
        state["times"] = []
        return state
    if sz < state["size"]:  # 文件被截断/轮转
        state["size"] = 0
        state["times"] = []
    if sz == state["size"]:
        return state
    try:
        with open(MSG_LEDGER, "r", encoding="utf-8") as f:
            f.seek(state["size"])
            new_text = f.read()
    except Exception:
        return state
    state["size"] = sz
    for line in new_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        wall = _parse_ts(rec.get("ts") or "")
        if wall:
            state["times"].append(wall)
            state["last_raw_ts"] = rec.get("ts") or ""
    return state


def _friendly(ts_wall):
    if not ts_wall:
        return None
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts_wall))


def run(seconds):
    if os.environ.get("SPINE_AUDIT", "1") == "0":
        print(json.dumps({"ok": False, "why": "SPINE_AUDIT=0，审计已关闭"}, ensure_ascii=False))
        return 2
    try:
        cap = int(os.environ.get("SPINE_AUDIT_MAX", "10000"))
    except Exception:
        cap = 10000
    ledger = {"size": 0, "times": [], "last_raw_ts": None}
    prev_input = None            # 上次看到的「最后输入时刻」，用于判断「有没有新输入」
    registered = 0               # 采到但没有记成未登记的轮次（含 idle、已登记）
    unregistered = 0             # 记成未登记的条数
    exe_counter = {}
    deadline = time.time() + seconds
    while time.time() < deadline:
        idle = _idle_info()
        if idle is not None:
            idle_ms, last_input_wall = idle
            ledger = _read_ledger_incremental(ledger)
            times = ledger["times"]
            last_ledger_wall = times[-1] if times else None
            new_input = (prev_input is not None) and (last_input_wall > prev_input + 0.05)
            if prev_input is None:
                prev_input = last_input_wall  # 首个采样只做基线，不判
            elif new_input:
                matched = any(abs(last_input_wall - w) <= 1.0 for w in times)
                no_recent = (last_ledger_wall is None) or (time.time() - last_ledger_wall > 8.0)
                if (not matched) and no_recent and unregistered < cap:
                    guess = _foreground_exe()
                    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "idle_ms": int(idle_ms),
                           "last_ledger": _friendly(last_ledger_wall),
                           "guess": guess,
                           "ambiguous": True}
                    try:
                        with open(OUT_PATH, "a", encoding="utf-8") as f:
                            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    except Exception:
                        pass
                    unregistered += 1
                    exe_counter[guess] = exe_counter.get(guess, 0) + 1
                else:
                    registered += 1
                prev_input = last_input_wall
            else:
                registered += 1
        time.sleep(0.2)
    top = sorted(exe_counter.items(), key=lambda x: -x[1])[:5]
    return {"ok": True, "seconds": seconds, "registered": registered,
            "unregistered": unregistered, "top_exe": top,
            "out": OUT_PATH, "note": "未登记输入只做归因线索（ambiguous=true），不做拦截"}


def main(argv):
    seconds = 60
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--seconds" and i + 1 < len(argv):
            try:
                seconds = float(argv[i + 1])
            except Exception:
                seconds = 60
            i += 2
        elif a in ("--help", "-h"):
            print(__doc__)
            return 0
        else:
            i += 1
    res = run(seconds)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
