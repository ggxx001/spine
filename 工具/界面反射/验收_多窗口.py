# -*- coding: utf-8 -*-
"""验收_多窗口.py —— 四类窗口的「找元素」基线表（可反复跑，防回归）。

量什么：
    对每类窗口跑一次真实主链路 `目标.py resolve --name <元素> --window <窗口> --dry`，
    记录：走了哪条通道（source/tier/engine）、各阶段耗时（tiers）、命中与否、坐标、
    进程内耗时（ms）与整条命令墙钟（wall_ms，含解释器启动）。

四类窗口（判据行）：
    ① 原生 Win32：记事本，找「文件」
    ② Electron：DSH（标题含 DeepSeek Harness），找「新会话」
    ③ 浏览器：Edge
    ④ 另一个 Electron：豆包 / 钉钉

硬约束（脚本里写死，不提供关闭开关）：
    · 永远带 --dry：只解析、不点击、不输入、不移动鼠标键盘
    · 每窗口每次最多等 --timeout 秒（默认 20），到点杀进程树并记 timeout
    · 窗口没找到记 N/A（并区分「进程未运行 / 进程在但无窗口 / 窗口不可见」），绝不启动程序

补充行（--supplement，默认开；非任务判据，只为让「哪类窗口慢」有真实窗口可对比）：
    · 设置（UWP / XAML）
    · dsh-pet 桌宠（Electron，但没开 DevTools 端口 → 最坏情况）

跑法：
    python 验收_多窗口.py                 # 判据行 + 补充行，每行 3 次
    python 验收_多窗口.py --reps 5
    python 验收_多窗口.py --no-supplement  # 只要四类窗口
    python 验收_多窗口.py --channels       # 额外逐通道对照（--by uia/text/vision/ocr）
"""

import argparse
import json
import os
import socket
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TARGET_PY = os.path.join(HERE, "目标.py")
RESULT_JSON = os.path.join(HERE, "验收结果_多窗口.json")
CREATE_NO_WINDOW = 0x08000000

# ---------------------------------------------------------------- 四类窗口（判据行）

TARGETS = [
    {
        "id": "win32_notepad", "cls": "原生 Win32", "label": "记事本",
        "element": "文件", "window": "记事本",
        "alt_windows": ["Notepad", "无标题 - 记事本", "- 记事本"],
        "procs": ["notepad.exe"],
        "cdp_ports": [], "expect_channel": "uia（UIA 控件树，经典 Win32 才给树）",
    },
    {
        "id": "electron_dsh", "cls": "Electron", "label": "DSH",
        "element": "新会话", "window": "DeepSeek Harness",
        "alt_windows": ["DSH"],
        "procs": ["dsh next.exe", "DSH.exe"],
        "cdp_ports": [9223, 9222, 9333, 9300],
        "expect_channel": "cdp（Chromium 不把渲染层交给 UIA）",
    },
    {
        "id": "browser_edge", "cls": "浏览器", "label": "Edge",
        "element": "收藏", "element_alts": ["设置及其他", "设置"],
        "window": "Edge", "alt_windows": ["Microsoft Edge"],
        "procs": ["msedge.exe"],
        "cdp_ports": [9222, 9333, 9444],
        "expect_channel": "cdp（浏览器开了 DevTools 端口）或 uia",
    },
    {
        "id": "electron_doubao", "cls": "Electron（第二个）", "label": "豆包",
        "element": "新对话", "element_alts": ["新会话"],
        "window": "豆包", "alt_windows": ["Doubao", "钉钉"],
        "procs": ["Doubao.exe", "DingTalk.exe", "钉钉"],
        "cdp_ports": [9300, 9230, 9229, 9333],
        "expect_channel": "cdp（有端口才有解；没有只能 OCR）",
    },
]

# ---------------------------------------------------------------- 补充行（非判据）

SUPPLEMENT = [
    {
        "id": "uwp_settings", "cls": "UWP / XAML", "label": "设置",
        "element": "系统", "window": "设置", "alt_windows": ["Settings"],
        "prefer_cls": "ApplicationFrameWindow",
        "procs": ["SystemSettings.exe"], "cdp_ports": [],
        "expect_channel": "uia（XAML 有 UIA provider）",
    },
    {
        "id": "electron_noport", "cls": "Electron（无 CDP 端口）", "label": "dsh-pet 桌宠",
        "element": "新会话", "window": "dsh-pet", "alt_windows": [],
        "procs": ["dsh next.exe"], "cdp_ports": [9223], "cdp_port_owned_by_dsh": True,
        "expect_channel": "只能 vision/OCR 兜底 —— 这行的耗时就是最坏情况",
    },
]

# ---------------------------------------------------------------- 引用数据（本轮没条件复现，注明出处）

REFERENCE = [
    {"class": "原生 Win32", "label": "经典 Win32 自建窗口（STATIC+BUTTON）", "channel": "uia",
     "hit": True, "ms": "18-23", "source": "T1 坐标来源表_数据.json（自建窗口，非跨进程记事本）"},
    {"class": "Electron", "label": "DSH 整窗 OCR", "channel": "ocr（整窗 114 行字）",
     "hit": True, "ms": "3400-7800", "source": "T1 坐标来源表_数据.json"},
    {"class": "Electron", "label": "DSH --by text", "channel": "text（1.5s 硬超时后降级）",
     "hit": False, "ms": "3370", "source": "T3 任务回执"},
    {"class": "Electron", "label": "DSH --by uia", "channel": "uia（py_uia 单次 COM 挂 60s）",
     "hit": False, "ms": "61700", "source": "T3 遗留项（本轮按 20s 上限直接杀，不复现）"},
    {"class": "任意", "label": "优化前找元素", "channel": "OCR 全屏", "hit": True, "ms": "≈13000",
     "source": "团队任务基线（13 秒）"},
]

# ---------------------------------------------------------------- 回归门槛（秒）

def _hit(r):
    try:
        return r and r.get("status") == "measured" and r.get("hit_rate", "0/0").split("/")[0] != "0"
    except Exception:
        return False


def _wall(r, limit):
    m = (r or {}).get("median_wall_ms")
    return m is not None and m < limit


GATE = [
    ("electron_dsh", "Electron+CDP 命中 < 1s（任务判据：13s → 1s 内）",
     lambda r: _hit(r) and _wall(r, 1000)),
    ("win32_notepad", "Win32 UIA 命中 < 1s",
     lambda r: _hit(r) and _wall(r, 1000)),
    ("browser_edge", "浏览器命中 < 1.5s",
     lambda r: _hit(r) and _wall(r, 1500)),
    ("electron_doubao", "第二个 Electron 命中 < 1.5s",
     lambda r: _hit(r) and _wall(r, 1500)),
    ("electron_dsh", "auto 不卡死：未命中也要 < 5s（原病：62s）",
     lambda r: (r or {}).get("status") == "measured" and _wall(r, 5000)),
]


# ================================================================ 基础工具

def _run(cmd, timeout):
    """跑子进程，到点杀整棵进程树。返回 (rc, stdout, stderr, wall_ms, timed_out)。"""
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         cwd=HERE, creationflags=CREATE_NO_WINDOW)
    try:
        out, err = p.communicate(timeout=timeout)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        try:                        # 目标.py 的文本层会再开子进程，必须按树杀
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)],
                           capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10)
        except Exception:
            p.kill()
        try:
            out, err = p.communicate(timeout=5)
        except Exception:
            out, err = b"", b""
    wall = int((time.perf_counter() - t0) * 1000)
    return (p.returncode, (out or b"").decode("utf-8", "replace"),
            (err or b"").decode("utf-8", "replace"), wall, timed_out)


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def _last_json(stdout):
    """最后一块 JSON 回执 → dict；抓不到 None。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    改前只认「整行 {…}」，而 `目标.py resolve` 是 indent=2 输出 → 整张基线表长期读不到回执。
    """
    r = _解析回执(stdout, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else None


def port_open(p, timeout=0.2):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", int(p)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def proc_pids(image_names):
    """按 exe 名查进程 PID。用 Toolhelp32 快照（沙箱里 tasklist 返回 Access denied）。"""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    TH32CS_SNAPPROCESS = 0x00000002

    class PE32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap in (None, -1, 0xFFFFFFFFFFFFFFFF):
        return {}
    want = {n.lower(): n for n in image_names}
    got = {}
    pe = PE32()
    pe.dwSize = ctypes.sizeof(PE32)
    ok = k32.Process32First(snap, ctypes.byref(pe))
    while ok:
        exe = pe.szExeFile.decode("mbcs", "replace")
        key = exe.lower()
        if key in want:
            got.setdefault(want[key], []).append(int(pe.th32ProcessID))
        ok = k32.Process32Next(snap, ctypes.byref(pe))
    k32.CloseHandle(snap)
    return got


def visible_windows():
    """走生产同一条道：目标.py windows（只读枚举），失败退回 矩形推算.window_list。"""
    rc, out, err, ms, to = _run([sys.executable, TARGET_PY, "windows"], 15)
    if not to and out:
        j = _last_json(out)
        if isinstance(j, dict) and isinstance(j.get("windows"), list):
            return j["windows"], {"via": "目标.py windows", "ms": ms}
        if isinstance(j, list):
            return j, {"via": "目标.py windows", "ms": ms}
    try:
        import 矩形推算 as R
        ws = [{"hwnd": w[0], "title": w[1], "cls": w[2]} for w in R.window_list()]
        return ws, {"via": "矩形推算.window_list", "ms": ms, "fallback": str(err)[:200]}
    except Exception as e:
        return [], {"via": "fail", "err": "%s: %s" % (type(e).__name__, e)}


def match_window(wins, want, alts=(), prefer_cls=None):
    """标题精确优先，再子串（大小写不敏感）；prefer_cls 用来在同名双窗口里挑对外那层。
    返回 (window, how)。"""
    cands = [want] + list(alts)
    exact = [w for c in cands for w in wins if str(w.get("title", "")).strip() == c]
    if exact:
        if prefer_cls:
            for w in exact:
                if str(w.get("cls", "")) == prefer_cls:
                    return w, "exact+cls"
        return exact[0], "exact"
    for c in cands:
        for w in wins:
            if c.lower() in str(w.get("title", "")).lower():
                return w, "substr"
    return None, None


IME_CLASSES = ("IME", "Default IME", "MSCTFIME UI", "tooltips_class32", "GDI+ Hook Window Class")


def all_titled_windows():
    """所有带标题的顶层窗口（含不可见）——用来判断「窗口在托盘里」还是「根本没开」。
    过滤输入法/提示类噪声窗口，附 visible/面积。"""
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    out = []

    def cb(h, lp):
        n = u32.GetWindowTextLengthW(h)
        if n <= 0:
            return True
        tb = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(h, tb, n + 1)
        c = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(h, c, 256)
        if c.value in IME_CLASSES:
            return True
        r = wintypes.RECT()
        u32.GetWindowRect(h, ctypes.byref(r))
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        out.append({"hwnd": int(h), "pid": pid.value, "title": tb.value, "cls": c.value,
                    "visible": bool(u32.IsWindowVisible(h)),
                    "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]})
        return True

    u32.EnumWindows(CB(cb), 0)
    return out


def hidden_window_of(pids):
    """按 PID 找不可见的顶层窗口——用来区分「进程没跑」和「窗口在托盘里」。"""
    pids = set(pids)
    return [w for w in all_titled_windows() if w["pid"] in pids]


# ================================================================ 测量

def measure_once(element, window_spec, timeout):
    cmd = [sys.executable, TARGET_PY, "resolve", "--name", str(element),
           "--window", str(window_spec), "--dry", "--json"]
    rc, out, err, wall, to = _run(cmd, timeout)
    if to:
        return {"ok": False, "timeout": True, "wall_ms": wall, "timeout_s": timeout,
                "why": "超过 %ss 未返回，已杀进程树" % timeout, "cmd": " ".join(cmd[1:])}
    j = _last_json(out) or {}
    rec = {
        "ok": bool(j.get("ok")), "wall_ms": wall, "internal_ms": j.get("ms"),
        "startup_ms": (wall - int(j.get("ms") or 0)) if j.get("ms") is not None else None,
        "source": j.get("source"), "tier": j.get("tier"), "engine": j.get("engine"),
        "by": j.get("by"), "tiers": j.get("tiers"), "rect": j.get("rect"),
        "center": j.get("center"), "degraded": j.get("degraded"),
        "auto_pick": j.get("auto_pick"), "auto_why": j.get("auto_why"),
        "why": j.get("why"), "layer_budgets": j.get("layer_budgets"),
        "text_budget_ms": j.get("text_budget_ms"), "vision_budget_ms": j.get("vision_budget_ms"),
        "cmd": " ".join(cmd[1:]),
    }
    if not j:
        rec["raw_tail"] = (out or "")[-300:]
        rec["stderr_tail"] = (err or "")[-300:]
        rec["rc"] = rc
    return rec


def measure_channels(element, window_spec, timeout):
    """逐通道独立对照（不点不输入）：uia / text / vision / ocr，与 auto 同一元素同一窗口。"""
    out = {}
    for by in ("uia", "text", "vision", "ocr"):
        cmd = [sys.executable, TARGET_PY, "resolve", "--name", str(element),
               "--window", str(window_spec), "--by", by, "--dry", "--json"]
        rc, so, se, wall, to = _run(cmd, timeout)
        if to:
            out[by] = {"ok": False, "timeout": True, "timeout_s": timeout, "wall_ms": wall}
            continue
        j = _last_json(so) or {}
        out[by] = {"ok": bool(j.get("ok")), "wall_ms": wall, "internal_ms": j.get("ms"),
                   "tier": j.get("tier"), "engine": j.get("engine"),
                   "why": (j.get("why") or "")[:200]}
    return out


def probe_uia(hwnd):
    """UIA 侧能不能拿到子控件（120-600ms 内出结论，不猜坐标）。"""
    try:
        import 矩形推算 as R
        p = R.probe(hwnd=hwnd, max_nodes=80, timeout_ms=600)
        return {"ok": bool(p.get("ok")), "nodes": p.get("nodes"), "named": p.get("named"),
                "types": p.get("types"), "blocked": p.get("blocked"), "ms": p.get("ms")}
    except Exception as e:
        return {"ok": False, "err": "%s: %s" % (type(e).__name__, e)}


def run_row(t, wins, reps, timeout, channels, chan_timeout):
    row = {"id": t["id"], "class": t["cls"], "label": t["label"],
           "element": t["element"], "window_spec": t["window"],
           "expect_channel": t.get("expect_channel")}
    win, how = match_window(wins, t["window"], t.get("alt_windows") or [], t.get("prefer_cls"))
    procs = proc_pids(t.get("procs") or [])
    row["procs_running"] = procs
    ports = {str(p): port_open(p) for p in (t.get("cdp_ports") or [])}
    row["cdp_ports_open"] = ports

    if not win:
        # 窗口没找到：区分三种原因，绝不启动程序
        allw = all_titled_windows()
        keys = [t["window"]] + list(t.get("alt_windows") or [])
        hid = [w for w in allw
               if (not w["visible"]) and any(k.lower() in w["title"].lower() for k in keys)]
        pk = t["window"].lower()
        # 先排「标题里就是这个窗口名」的，再按面积——避免豆包行里先列出钉钉
        hid.sort(key=lambda w: (0 if pk in w["title"].lower() else 1,
                                -(w["rect"][2] * w["rect"][3])))
        proc_desc = ",".join("%s:%d" % (k, v[0]) for k, v in procs.items()) or "无"
        if hid:
            row["status"] = "N/A"
            row["reason"] = ("窗口在但不显示（托盘/已关窗）：%s —— 主链路只枚举可见窗口，取不到就 N/A"
                             % "; ".join("%s|%s|hwnd=%d" % (h["title"][:28], h["cls"], h["hwnd"])
                                         for h in hid[:3]))
            row["hidden_windows"] = hid[:5]
            row["procs_running"] = procs or row.get("procs_running")
        elif procs:
            row["status"] = "N/A"
            row["reason"] = "进程在（%s），但没有带标题的顶层窗口" % proc_desc
        else:
            row["status"] = "N/A"
            row["reason"] = "进程未运行（%s），按约束不启动程序" % "/".join(t.get("procs") or [])
        return row

    row["status"] = "measured"
    row["window_found"] = {"hwnd": win.get("hwnd"), "title": win.get("title"),
                           "cls": win.get("cls"), "match": how, "rect": win.get("rect")}
    hwnd = int(win["hwnd"])
    # 同名双窗口（如「设置」的 CoreWindow 与 ApplicationFrameWindow）按 cls 挑中时用 hwnd 精确定位，
    # 其余情况用用户会真正输入的标题片段 —— 保持「一条命令能不能用」的实测口径。
    spec = str(hwnd) if how == "exact+cls" else t["window"]
    row["window_spec_used"] = spec

    # 元素名：主名不中就换备选（仅首次尝试，正式测量用命中那个）
    elements = [t["element"]] + list(t.get("element_alts") or [])
    used, ms = t["element"], None
    for el in elements:
        ms = measure_once(el, spec, timeout)
        if ms.get("ok"):
            used = el
            break
    row["element_used"] = used
    reps_out = [ms]
    for _ in range(max(0, reps - 1)):
        reps_out.append(measure_once(used, spec, timeout))
        time.sleep(0.15)
    row["measurements"] = reps_out

    good = [m for m in reps_out if not m.get("timeout")]
    if good:
        row["median_wall_ms"] = int(statistics.median([m["wall_ms"] for m in good]))
        row["median_internal_ms"] = int(statistics.median(
            [m["internal_ms"] for m in good if m.get("internal_ms") is not None] or [0]))
        row["hit_rate"] = "%d/%d" % (sum(1 for m in good if m.get("ok")), len(reps_out))
        row["timeouts"] = len(reps_out) - len(good)
        row["channel_used"] = sorted({str(m.get("tier")) for m in good if m.get("tier")})
        row["stages"] = good[0].get("tiers")
        row["rect"] = good[0].get("rect")
        row["center"] = good[0].get("center")
        row["auto_why"] = good[0].get("auto_why")
        # 稳定坐标判据：多次命中矩形必须一致
        rects = {tuple(m["rect"]) for m in good if m.get("ok") and m.get("rect")}
        if len(rects) > 1:
            row["rect_unstable"] = [list(x) for x in rects]
    row["uia_probe"] = probe_uia(hwnd)

    row["verdict"] = classify(row)
    if channels:
        row["channel_compare"] = measure_channels(used, spec, chan_timeout)
    return row


def classify(row):
    if row.get("status") != "measured":
        return "N/A"
    m = row.get("median_wall_ms")
    if m is None:
        return "timeout"
    ok = row.get("hit_rate", "").split("/")[0] != "0"
    if ok and m < 500:
        return "快（<500ms）"
    if ok and m < 1500:
        return "中（500-1500ms）"
    if ok:
        return "慢（>=1500ms）"
    if m < 5000:
        return "未命中但快速失败（<5s）"
    return "未命中且慢（>=5s）"


# ================================================================ 主流程

def main(argv=None):
    ap = argparse.ArgumentParser(description="四类窗口找元素基线（只读、--dry、不动键鼠）")
    ap.add_argument("--reps", type=int, default=3, help="每个窗口测几次（默认 3）")
    ap.add_argument("--timeout", type=float, default=20.0, help="单次最多等几秒（默认 20）")
    ap.add_argument("--chan-timeout", type=float, default=8.0, help="逐通道对照单次上限（默认 8）")
    ap.add_argument("--channels", action="store_true", help="额外跑 --by uia/text/vision/ocr 逐通道对照")
    ap.add_argument("--no-supplement", action="store_true", help="不跑补充行")
    ap.add_argument("--out", default=RESULT_JSON)
    args = ap.parse_args(argv)

    wins, win_meta = visible_windows()
    rows = []
    for t in TARGETS:
        rows.append(run_row(t, wins, max(1, args.reps), args.timeout, args.channels, args.chan_timeout))
    supp = []
    if not args.no_supplement:
        for t in SUPPLEMENT:
            supp.append(run_row(t, wins, max(1, args.reps), args.timeout, args.channels, args.chan_timeout))

    # 回归门槛
    gates = []
    byid = {r["id"]: r for r in rows}
    for gid, desc, fn in GATE:
        r = byid.get(gid)
        try:
            ok = bool(fn(r))
        except Exception as e:
            ok = False
            desc = desc + "（判据异常 %s）" % type(e).__name__
        gates.append({"id": gid, "check": desc,
                      "result": "pass" if ok else ("skip(N/A)" if (r and r.get("status") != "measured") else "fail")})

    measured = [r for r in rows + supp if r.get("status") == "measured" and r.get("median_wall_ms")]
    slowest = max(measured, key=lambda r: r["median_wall_ms"]) if measured else None
    fastest = min(measured, key=lambda r: r["median_wall_ms"]) if measured else None

    data = {
        "tool": "验收_多窗口.py",
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
        "spine_version": _read(os.path.join(HERE, "VERSION")),
        "env": {"python": "%d.%d.%d" % sys.version_info[:3], "exe": sys.executable,
                "cwd": HERE, "windows_enum": win_meta},
        "constraints": {"dry": True, "mouse_keyboard": "未触碰", "per_call_timeout_s": args.timeout,
                        "launch_program": False, "reps": args.reps},
        "rows": rows,
        "supplement": supp,
        "reference": REFERENCE,
        "gates": gates,
        "summary": {
            "measured": [{"id": r["id"], "label": r["label"], "class": r["class"],
                          "channel": r.get("channel_used"), "median_wall_ms": r.get("median_wall_ms"),
                          "median_internal_ms": r.get("median_internal_ms"),
                          "hit_rate": r.get("hit_rate"), "verdict": r.get("verdict")} for r in measured],
            "na": [{"id": r["id"], "label": r["label"], "reason": r.get("reason")} for r in rows
                   if r.get("status") != "measured"],
            "fastest": (fastest or {}).get("label"),
            "slowest": (slowest or {}).get("label"),
            "slowest_ms": (slowest or {}).get("median_wall_ms"),
        },
    }
    data["table_md"] = render_md(rows, supp, gates, data)

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(data["table_md"])
    print("\n已写 %s" % args.out)
    return 0


def _read(p):
    try:
        return open(p, encoding="utf-8").read().strip()
    except Exception:
        return None


def render_md(rows, supp, gates, data):
    L = []
    L.append("## 四类窗口找元素基线（%s，脊髓 %s）" % (data["when"], data["spine_version"]))
    L.append("")
    L.append("| 类 | 窗口 | 元素 | 状态 | 命中 | 走的通道 | 中位墙钟 | 进程内 | 各阶段(ms) | 坐标 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows + supp:
        st = r.get("status")
        if st != "measured":
            L.append("| %s | %s | %s | **N/A** | - | - | - | - | - | %s |" % (
                r["class"], r["label"], r["element"], (r.get("reason") or "").replace("|", "/")))
            continue
        L.append("| %s | %s | %s | 实测 | %s | %s | **%sms** | %sms | %s | %s |" % (
            r["class"], r["label"], r.get("element_used"),
            r.get("hit_rate"), ",".join(r.get("channel_used") or []) or "—",
            r.get("median_wall_ms"), r.get("median_internal_ms"),
            json.dumps(r.get("stages") or {}, ensure_ascii=False).replace("|", "/"),
            str(r.get("rect"))))
    L.append("")
    L.append("引用（别的实测/任务基线，本轮没条件复现 —— 用来对照「优化前后」）：")
    L.append("")
    L.append("| 类 | 窗口 | 通道 | 命中 | 耗时(ms) | 出处 |")
    L.append("|---|---|---|---|---|---|")
    for x in data.get("reference") or []:
        L.append("| %s | %s | %s | %s | %s | %s |" % (
            x["class"], x["label"], x["channel"], "✓" if x["hit"] else "✗", x["ms"], x["source"]))
    L.append("")
    L.append("| 回归门槛 | 结果 |")
    L.append("|---|---|")
    for g in gates:
        L.append("| %s | %s |" % (g["check"], g["result"]))
    s = data["summary"]
    L.append("")
    L.append("- 最快：**%s** %sms ｜ 最慢：**%s** %sms" % (
        s.get("fastest"), (min([m["median_wall_ms"] for m in s["measured"]]) if s["measured"] else "-"),
        s.get("slowest"), s.get("slowest_ms")))
    for n in s["na"]:
        L.append("- N/A %s：%s" % (n["label"], n["reason"]))
    return "\n".join(L)


if __name__ == "__main__":
    sys.exit(main())
