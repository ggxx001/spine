# -*- coding: utf-8 -*-
"""断言.py —— 意图达成三态求值器（2026-12-10，节点 f58cfc46）。

脊髓只做一件事：把「动作发出去了」和「这件事真成了」分开。
本模块负责后半句——给一条 `postcondition`，回 `passed` / `failed` / `unknown`。

    断言(cond) → {"outcome": "passed"|"failed"|"unknown",
                  "evidence": {...},          # 命中的证据：窗口标题+文本片段 / 路径+大小 / 进程名+pid
                  "unknown_reason": "...",    # 仅 unknown：粗类。结构性拒绝一律 unsupported_predicate
                  "unknown_detail": "...",    # 仅 unknown：具体细分码（判据 1 要的「不许笼统」在这里）
                  "why": "一句话人话", "predicate": "...", "ms": 12}

铁律（spec 第 17/27 行 + run.md 决策③）：
  1. 查到底得到否定 → `failed`；**观测手段本身失败** → `unknown`。
     · 窗口枚举成功但没有该标题窗口            → failed（查过，不存在）
     · 窗口在、文本读不到（UIA 抛错/无权限）    → unknown(text_unreadable)
     · 文件查询成功且不存在                    → failed
     · 文件查询自己抛错（权限/网络盘断开）      → unknown(path_query_failed)
     · 进程枚举成功且不在                      → failed
     · 进程枚举本身失败                        → unknown(process_enum_failed)
  2. 谓词集之外 / 结构不合法 / 条件过大 → `unknown` + `unknown_reason: "unsupported_predicate"`
     （spec 第 17 行原话），具体是缺 window、多键、还是条件过大，写在 `unknown_detail`。
     **绝不静默当 true。**
  3. 不用超时判 false：这里不做等待、不做轮询，读一次就给结论。超时只说明没查到。

谓词（`plan.json` 的 `postcondition`）：
    {"window_text":   {"window": "<标题子串>", "text": "<片段>", "exact": false}}
    {"file_exists":   {"path": "<路径>", "min_bytes": 1}}
    {"process_alive": {"name": "<exe 名>"}  或  {"pid": 1234}}
    {"not": <cond>}
    {"all": [<cond>, ...]}
    {"any": [<cond>, ...]}

只读：不点、不打字、不动键鼠、不改任何文件。唯一的副作用是读 UIA 树。

自检：python 断言.py '{"file_exists": {"path": "D:\\"}}'
"""
import json
import os
import time

__all__ = ["evaluate", "PREDICATES", "CONTRACT"]

CONTRACT = "spine-assert/1"
PREDICATES = ("window_text", "file_exists", "process_alive", "not", "all", "any")

# UIA 遍历的两个上限：树可能上万节点，断言不许把一步卡成分钟级
_MAX_NODES = 240
_MAX_DEPTH = 6
_MAX_COND_NODES = 240      # 条件树自身节点上限：一条 postcondition 不该比这更大


# ───────────────────────────── 结果形状 ─────────────────────────────

def _res(outcome, pred, why, evidence=None, unknown_reason="", ms=None, detail=""):
    return {"contract": CONTRACT, "predicate": pred, "outcome": outcome,
            "evidence": evidence if evidence is not None else {},
            "unknown_reason": (unknown_reason if outcome == "unknown" else ""),
            "unknown_detail": (detail if outcome == "unknown" else ""),
            "why": why, "ms": int(ms if ms is not None else 0)}


# 结构性拒绝：spec 第 17 行 + run.md 决策③要求这类一律 reason=unsupported_predicate，
# 但「具体原因」不能被吃掉 —— 落到 unknown_detail 里（判据 1 要求每条 unknown 都具体）。
_STRUCTURAL = ("invalid_condition", "unknown_predicate", "condition_too_large")


def _unknown(pred, detail, why, evidence=None, ms=None):
    reason = "unsupported_predicate" if detail in _STRUCTURAL else detail
    d = detail if detail else reason
    return _res("unknown", pred, why, evidence, unknown_reason=reason, ms=ms, detail=d)


def _failed(pred, why, evidence=None, ms=None):
    return _res("failed", pred, why, evidence, ms=ms)


def _passed(pred, why, evidence=None, ms=None):
    return _res("passed", pred, why, evidence, ms=ms)


def _gap(s):
    """去掉所有空白：Windows OCR/中文界面常按字加空格，去空白再比一次。"""
    return "".join(ch for ch in (s or "") if not ch.isspace())


def _match(text, want, exact=False):
    """返回 (命中, 位置)。先原样比，不中再去空白比。"""
    a, b = text or "", want or ""
    if exact:
        if a.strip() == b.strip() or _gap(a) == _gap(b):
            return True, 0
        return False, -1
    w = a.find(b)
    if w >= 0:
        return True, w
    fb = _gap(b)
    if fb and fb in _gap(a):
        head = b[:1]
        return True, (a.find(head) if head and head in a else 0)
    return False, -1


def _snippet(text, pos, whole=120):
    """命中处前后各 40 字的证据片段——回执里要能看见「凭哪几个字判的」。"""
    t = text or ""
    if pos is None or pos < 0:
        return t[:whole]
    lo = max(0, pos - 40)
    hi = min(len(t), pos + 80)
    s = t[lo:hi]
    return s if len(s) <= whole else s[:whole]


# ───────────────────────────── 窗口枚举（只读） ─────────────────────────────

def enum_windows(title_sub=""):
    """可见且标题含 `title_sub` 的顶层窗口。返回 (list, err)：
    err 非空＝**枚举本身失败**（调用方必须判 unknown，不许当「没有这个窗口」）。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    out = []
    sub = (title_sub or "").lower()
    EP = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, l):
        try:
            if u.IsWindowVisible(h):
                n = u.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(h, b, n + 1)
                    if sub in b.value.lower():
                        r = wintypes.RECT()
                        u.GetWindowRect(h, ctypes.byref(r))
                        out.append({"hwnd": int(h), "title": b.value,
                                    "rect": [int(r.left), int(r.top),
                                             int(r.right - r.left), int(r.bottom - r.top)]})
        except Exception:
            pass                       # 单个窗口读不到不算枚举失败：枚举真的跑完了
        return True

    try:
        ok = u.EnumWindows(EP(cb), 0)
    except Exception as e:
        return None, "enum_call_failed:%s:%s" % (e.__class__.__name__, str(e)[:60])
    if not ok:
        return None, "enum_returned_false"
    return out, ""


def read_window_text(hwnd, max_nodes=_MAX_NODES):
    """从一个 hwnd 读它的**内容文字**（不含标题栏标题，标题单独由调用方算）。

    返回 (text, info)：
      text 为 str（可能是 ""，表示读得到、里面确实没字）或 None（读不到）。
      info = {"nodes": n, "engine": "uia"|"none", "err": "..."}
    """
    info = {"nodes": 0, "engine": "none", "err": ""}
    try:
        import uiautomation as auto
    except Exception as e:
        info["err"] = "uia_import:%s" % str(e)[:60]
        return None, info
    parts = []
    try:
        try:
            auto.SetGlobalSearchTimeout(0.5)
        except Exception:
            pass
        root = auto.ControlFromHandle(hwnd)
    except Exception as e:
        info["err"] = "control_from_handle:%s:%s" % (e.__class__.__name__, str(e)[:60])
        return None, info
    if root is None:
        info["err"] = "control_from_handle_none"
        return None, info
    info["engine"] = "uia"

    def push(v):
        if isinstance(v, str) and v.strip():
            parts.append(v)

    def walk(ctl, depth):
        if depth > _MAX_DEPTH or info["nodes"] >= max_nodes:
            return
        info["nodes"] += 1
        try:
            if depth > 0:                       # 第 0 层是窗口本身，标题由调用方比
                push(ctl.Name)
            try:
                vp = ctl.GetValuePattern()
                if vp:
                    push(vp.Value)
            except Exception:
                pass
            try:
                tp = ctl.GetTextPattern()
                if tp:
                    push(tp.DocumentRange.GetText(4000))
            except Exception:
                pass
            kids = ctl.GetChildren()
        except Exception:
            return
        for ch in kids or []:
            walk(ch, depth + 1)

    try:
        walk(root, 0)
    except Exception as e:
        info["err"] = "walk:%s:%s" % (e.__class__.__name__, str(e)[:60])
        if not parts:
            return None, info
    return "\n".join(parts), info


# ───────────────────────────── 三个基础谓词 ─────────────────────────────

def _eval_window_text(args, t0):
    if not isinstance(args, dict):
        return _unknown("window_text", "invalid_condition",
                        "window_text 的参数必须是对象", {"cond": args},
                        ms=(time.time() - t0) * 1000)
    win = args.get("window")
    frag = args.get("text")
    if not isinstance(win, str) or not win.strip():
        return _unknown("window_text", "invalid_condition",
                        "window_text 少了 window（要判哪个窗口的标题子串）",
                        {"cond": args}, ms=(time.time() - t0) * 1000)
    if not isinstance(frag, str) or frag == "":
        return _unknown("window_text", "invalid_condition",
                        "window_text 少了 text（要找的片段；空片段等于没判据）",
                        {"cond": args}, ms=(time.time() - t0) * 1000)
    exact = bool(args.get("exact"))
    wins, err = enum_windows(win)
    if err:
        return _unknown("window_text", "window_enum_failed",
                        "窗口枚举本身失败（%s）：这不是「没有这个窗口」，是没查成" % err,
                        {"window": win, "err": err}, ms=(time.time() - t0) * 1000)
    if not wins:
        return _failed("window_text",
                       "枚举完成，没有标题含「%s」的可见窗口（查过、不存在）" % win,
                       {"window": win, "matched_windows": 0, "checked": True},
                       ms=(time.time() - t0) * 1000)

    seen = []
    unreadable = []
    for w in wins:
        hit, where = _match(w["title"], frag, exact)
        if hit:
            return _passed("window_text",
                           "窗口「%s」标题里就有「%s」" % (w["title"], frag),
                           {"window": win, "hwnd": w["hwnd"], "title": w["title"],
                            "source": "title", "snippet": _snippet(w["title"], where),
                            "matched_windows": len(wins)},
                           ms=(time.time() - t0) * 1000)
        body, info = read_window_text(w["hwnd"])
        if body is None:
            unreadable.append({"hwnd": w["hwnd"], "title": w["title"], "err": info.get("err")})
            seen.append({"hwnd": w["hwnd"], "title": w["title"], "readable": False})
            continue
        hit, where = _match(body, frag, exact)
        seen.append({"hwnd": w["hwnd"], "title": w["title"], "readable": True,
                     "chars": len(body), "found": bool(hit)})
        if hit:
            return _passed("window_text",
                           "窗口「%s」正文里有「%s」" % (w["title"], frag),
                           {"window": win, "hwnd": w["hwnd"], "title": w["title"],
                            "source": "uia", "snippet": _snippet(body, where),
                            "chars": len(body), "matched_windows": len(wins)},
                           ms=(time.time() - t0) * 1000)

    readable_n = len([x for x in seen if x.get("readable")])
    if readable_n == 0:
        # 窗口在、文本读不到 —— 不能证明也不能否认（run.md 决策③）
        return _unknown("window_text", "text_unreadable",
                        "找到 %d 个标题含「%s」的窗口，但正文一个字都读不到"
                        "（UIA 抛错或无文本提供器）：判不了，不是没有" % (len(wins), win),
                        {"window": win, "matched_windows": len(wins),
                         "unreadable": unreadable[:4]}, ms=(time.time() - t0) * 1000)
    return _failed("window_text",
                   "窗口「%s」正文读到了（%d 个窗口、%d 个可读），里面没有「%s」"
                   % (win, len(wins), readable_n, frag),
                   {"window": win, "matched_windows": len(wins), "windows": seen[:6]},
                   ms=(time.time() - t0) * 1000)


def _eval_file_exists(args, t0):
    if not isinstance(args, dict):
        return _unknown("file_exists", "invalid_condition",
                        "file_exists 的参数必须是对象", {"cond": args},
                        ms=(time.time() - t0) * 1000)
    p = args.get("path")
    if not isinstance(p, str) or not p.strip():
        return _unknown("file_exists", "invalid_condition",
                        "file_exists 少了 path", {"cond": args},
                        ms=(time.time() - t0) * 1000)
    mb = args.get("min_bytes")
    if mb is not None:
        if isinstance(mb, bool) or not isinstance(mb, int) or mb < 0:
            return _unknown("file_exists", "invalid_condition",
                            "min_bytes 必须是非负整数（收到 %r）" % (mb,), {"cond": args},
                            ms=(time.time() - t0) * 1000)
    ap = os.path.abspath(os.path.expanduser(p))
    try:
        st = os.stat(ap)
    except FileNotFoundError:
        return _failed("file_exists", "查询完成，路径不存在：%s" % ap,
                       {"path": ap, "exists": False, "checked": True},
                       ms=(time.time() - t0) * 1000)
    except NotADirectoryError:
        return _failed("file_exists", "查询完成，路径上的上级不是目录：%s" % ap,
                       {"path": ap, "exists": False, "checked": True},
                       ms=(time.time() - t0) * 1000)
    except OSError as e:
        return _unknown("file_exists", "path_query_failed",
                        "查询本身失败（%s）：判不了，不是不存在" % (e.__class__.__name__ + ":" + str(e)[:60]),
                        {"path": ap, "err": str(e)[:120]}, ms=(time.time() - t0) * 1000)
    is_dir = os.path.isdir(ap)
    if mb is not None and is_dir:
        return _unknown("file_exists", "size_unknown_for_directory",
                        "路径存在，但它是目录，大小下限无从比较：存在性成立、大小判不了",
                        {"path": ap, "exists": True, "is_dir": True},
                        ms=(time.time() - t0) * 1000)
    if mb is not None and st.st_size < mb:
        return _failed("file_exists",
                       "文件在，但只有 %d 字节，少于下限 %d" % (st.st_size, mb),
                       {"path": ap, "exists": True, "size": int(st.st_size), "min_bytes": mb},
                       ms=(time.time() - t0) * 1000)
    return _passed("file_exists",
                   "路径在：%s（%d 字节）" % (ap, st.st_size),
                   {"path": ap, "exists": True, "size": int(st.st_size),
                    "is_dir": bool(is_dir), "min_bytes": mb},
                   ms=(time.time() - t0) * 1000)


def list_processes():
    """枚举进程 (list, err)。err 非空＝枚举本身失败。用 Toolhelp，不依赖 psutil。"""
    import ctypes
    from ctypes import wintypes

    class PE32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k = ctypes.windll.kernel32
    try:
        h = k.CreateToolhelp32Snapshot(0x2, 0)
    except Exception as e:
        return None, "snapshot_call_failed:%s" % (e.__class__.__name__,)
    if not h or h == -1 or h == 0xFFFFFFFFFFFFFFFF:
        return None, "snapshot_failed"
    out = []
    pe = PE32()
    pe.dwSize = ctypes.sizeof(PE32)
    try:
        ok = k.Process32FirstW(h, ctypes.byref(pe))
        guard = 0
        while ok and guard < 20000:
            guard += 1
            out.append({"pid": int(pe.th32ProcessID), "name": pe.szExeFile or ""})
            ok = k.Process32NextW(h, ctypes.byref(pe))
    except Exception as e:
        return None, "walk_failed:%s" % (e.__class__.__name__,)
    finally:
        try:
            k.CloseHandle(h)
        except Exception:
            pass
    if not out:
        return None, "empty_snapshot"
    return out, ""


def _eval_process_alive(args, t0):
    if not isinstance(args, dict):
        return _unknown("process_alive", "invalid_condition",
                        "process_alive 的参数必须是对象", {"cond": args},
                        ms=(time.time() - t0) * 1000)
    pid = args.get("pid")
    name = args.get("name")
    has_pid, has_name = pid is not None, isinstance(name, str) and name.strip() != ""
    if has_pid and has_name:
        return _unknown("process_alive", "invalid_condition",
                        "pid 与 name 只能给一个（同时给判不准到底要哪个）",
                        {"cond": args}, ms=(time.time() - t0) * 1000)
    if not has_pid and not has_name:
        return _unknown("process_alive", "invalid_condition",
                        "process_alive 少了 pid 或 name", {"cond": args},
                        ms=(time.time() - t0) * 1000)
    if has_pid and (isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0):
        return _unknown("process_alive", "invalid_condition",
                        "pid 必须是正整数（收到 %r）" % (pid,), {"cond": args},
                        ms=(time.time() - t0) * 1000)
    ps, err = list_processes()
    if err:
        return _unknown("process_alive", "process_enum_failed",
                        "进程枚举本身失败（%s）：判不了" % err, {"err": err},
                        ms=(time.time() - t0) * 1000)
    if has_pid:
        hit = [p for p in ps if p["pid"] == int(pid)]
        if hit:
            return _passed("process_alive", "pid %d 活着（%s）" % (pid, hit[0]["name"]),
                           {"pid": int(pid), "name": hit[0]["name"]}, ms=(time.time() - t0) * 1000)
        return _failed("process_alive", "枚举完成，pid %d 不在进程表里（查过、没这个进程）" % pid,
                       {"pid": int(pid), "checked": True, "total": len(ps)},
                       ms=(time.time() - t0) * 1000)
    want = name.strip().lower()
    hits = []
    for p in ps:
        n = (p["name"] or "").lower()
        if n == want or os.path.splitext(n)[0] == want or n == want + ".exe":
            hits.append(p)
    if hits:
        return _passed("process_alive", "进程 %s 活着（%d 个）" % (name, len(hits)),
                       {"name": name, "matched": hits[:6], "count": len(hits)},
                       ms=(time.time() - t0) * 1000)
    return _failed("process_alive", "枚举完成，没有 %s（查过、不在）" % name,
                   {"name": name, "checked": True, "total": len(ps)},
                   ms=(time.time() - t0) * 1000)


# ───────────────────────────── 组合谓词（Kleene 三值逻辑） ─────────────────────────────

def _eval_not(inner, t0):
    if not isinstance(inner, dict):
        return _unknown("not", "invalid_condition", "not 里必须是一条条件对象",
                        {"cond": inner}, ms=(time.time() - t0) * 1000)
    r = _evaluate(inner, t0)
    ms = (time.time() - t0) * 1000
    if r["outcome"] == "passed":
        return _failed("not", "取反：里面那条成立了（%s）" % r["why"],
                       {"of": r}, ms=ms)
    if r["outcome"] == "failed":
        return _passed("not", "取反：里面那条确实不成立（%s）" % r["why"],
                       {"of": r}, ms=ms)
    return _unknown("not", r["unknown_reason"] or "operand_unknown",
                    "取反：里面那条自己判不出来（%s）" % r["why"], {"of": r}, ms=ms)


def _as_list(v):
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v]
    return None


def _eval_all(raw, t0):
    items = _as_list(raw)
    if not items:
        return _unknown("all", "invalid_condition", "all 里必须给至少一条条件",
                        {"cond": raw}, ms=(time.time() - t0) * 1000)
    rs = []
    for it in items:
        if not isinstance(it, dict):
            return _unknown("all", "invalid_condition", "all 的成员必须是条件对象（收到 %r）" % (it,),
                            {"cond": raw}, ms=(time.time() - t0) * 1000)
        rs.append(_evaluate(it, t0))
    ms = (time.time() - t0) * 1000
    bad = [x for x in rs if x["outcome"] == "failed"]
    if bad:
        return _failed("all", "全部成立里有一条不成立：%s" % bad[0]["why"],
                       {"items": rs}, ms=ms)
    unk = [x for x in rs if x["outcome"] == "unknown"]
    if unk:
        return _unknown("all", unk[0]["unknown_reason"] or "operand_unknown",
                        "全部成立里有 %d 条判不出来：%s" % (len(unk), unk[0]["why"]),
                        {"items": rs}, ms=ms)
    return _passed("all", "%d 条全部成立" % len(rs), {"items": rs}, ms=ms)


def _eval_any(raw, t0):
    items = _as_list(raw)
    if not items:
        return _unknown("any", "invalid_condition", "any 里必须给至少一条条件",
                        {"cond": raw}, ms=(time.time() - t0) * 1000)
    rs = []
    for it in items:
        if not isinstance(it, dict):
            return _unknown("any", "invalid_condition", "any 的成员必须是条件对象（收到 %r）" % (it,),
                            {"cond": raw}, ms=(time.time() - t0) * 1000)
        rs.append(_evaluate(it, t0))
    ms = (time.time() - t0) * 1000
    good = [x for x in rs if x["outcome"] == "passed"]
    if good:
        return _passed("any", "有一条成立：%s" % good[0]["why"], {"items": rs}, ms=ms)
    unk = [x for x in rs if x["outcome"] == "unknown"]
    if unk:
        return _unknown("any", unk[0]["unknown_reason"] or "operand_unknown",
                        "全部不成立里有 %d 条判不出来：%s" % (len(unk), unk[0]["why"]),
                        {"items": rs}, ms=ms)
    return _failed("any", "%d 条都不成立" % len(rs), {"items": rs}, ms=ms)


_DISPATCH = {"window_text": _eval_window_text, "file_exists": _eval_file_exists,
             "process_alive": _eval_process_alive, "not": _eval_not,
             "all": _eval_all, "any": _eval_any}


def _evaluate(cond, t0):
    if not isinstance(cond, dict):
        return _unknown("", "invalid_condition",
                        "postcondition 必须是对象（收到 %s）" % type(cond).__name__, {},
                        ms=(time.time() - t0) * 1000)
    keys = list(cond.keys())
    if len(keys) != 1:
        return _unknown("", "invalid_condition",
                        "postcondition 必须恰好一个谓词键（收到 %d 个：%s）" % (len(keys), keys[:6]),
                        {"cond": cond}, ms=(time.time() - t0) * 1000)
    k = keys[0]
    fn = _DISPATCH.get(k)
    if fn is None:
        # spec 第 17 行：谓词集之外一律 unknown，不许静默当 true
        return _unknown(k or "", "unknown_predicate",
                        "不认识这个谓词「%s」：本求值器只认 %s"
                        % (k, "/".join(PREDICATES)),
                        {"cond": cond, "known": list(PREDICATES)},
                        ms=(time.time() - t0) * 1000)
    try:
        return fn(cond[k], t0)
    except Exception as e:
        # 求值器自己炸了＝观测手段失败，不是「条件不成立」
        return _unknown(k, "evaluator_error",
                        "求值器在「%s」上抛了 %s:%s" % (k, e.__class__.__name__, str(e)[:80]),
                        {"cond": cond}, ms=(time.time() - t0) * 1000)


def _count_nodes(cond, depth=0):
    """数条件树的节点（每个 dict 算一个，all/any 的成员逐个递归，not 递归内层）。"""
    if depth > _MAX_DEPTH + 2:
        return _MAX_COND_NODES + 1          # 已经深到不该再数：直接判超限
    if not isinstance(cond, dict):
        return 1
    n = 1
    for k, v in cond.items():
        if k == "not":
            n += _count_nodes(v, depth + 1)
        elif k in ("all", "any"):
            items = v if isinstance(v, list) else [v]
            for it in items:
                n += _count_nodes(it, depth + 1)
    return n


def evaluate(cond):
    """给一条 postcondition，回三态之一。永远返回形状完整的 dict，不抛异常。"""
    t0 = time.time()
    try:
        size = _count_nodes(cond)
        if size > _MAX_COND_NODES:
            # 过大的条件不猜：宁可 unknown 也不做半途而废的求值
            return _unknown("", "condition_too_large",
                            "条件树有 %d 个节点，超过上限 %d：这条判不了，请拆小"
                            % (size, _MAX_COND_NODES),
                            {"nodes": size}, ms=(time.time() - t0) * 1000)
        return _evaluate(cond, t0)
    except Exception as e:                                  # 兜底：连分派都没走通
        return _unknown("", "evaluator_error",
                        "求值器分派失败：%s:%s" % (e.__class__.__name__, str(e)[:80]),
                        {"cond": cond}, ms=(time.time() - t0) * 1000)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print(json.dumps({"usage": "python 断言.py '<postcondition json>'",
                          "predicates": list(PREDICATES),
                          "outcomes": ["passed", "failed", "unknown"]},
                         ensure_ascii=False, indent=1))
        raise SystemExit(2)
    raw = sys.argv[1]
    if os.path.exists(raw):                                 # 也接受「文件里放着条件」
        with open(raw, "r", encoding="utf-8") as f:
            raw = f.read()
    cond = json.loads(raw)
    r = evaluate(cond)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    raise SystemExit(0 if r["outcome"] == "passed" else (1 if r["outcome"] == "failed" else 2))
