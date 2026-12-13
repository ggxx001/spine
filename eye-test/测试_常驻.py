# -*- coding: utf-8 -*-
"""测试_常驻.py —— hud_frame.py 常驻形态（单进程 / 单实例 / 让开 / 重拉上限 / 不闪窗）不变量测试。

只锁**不变量**，不锁公式、不锁快照、不锁实现细节：
  t1_singleton   同时只活一个 HUD 进程（无参数）；第二份 exit 0 且不建新窗；
                 历史写法 `--worker` 抢同一把互斥，也 exit 0
  t2_yield       她在动键鼠 → 1000ms 内框不可见；停手 6 秒不自动抢回；只有新 trace 才重新上框
  t3_cap         杀一次 → 手工跑 ensure_hud.ps1 起回来；连续 4 轮，第 4 轮 gave_up 且不再起；
                 第 5 次 ensure 走 skip-gaveup，进程数仍 0
  t4_noflash     run-hidden.vbs → ensure_hud.ps1 这条生产链路起一次，全程无新增可见顶层窗口
  t5_idle_probe  被动探针能跑、JSONL 字段齐；10 分钟整段由指挥者后台跑（这里只自证 10 秒）

跑法：
  python eye-test\\测试_常驻.py              # 快档（t5 只跑 10 秒）
  python eye-test\\测试_常驻.py --keep       # 不杀跑前发现的既有 hud 进程（默认会杀，见下）
  python eye-test\\测试_常驻.py --only t2    # 只跑某几条

为什么要杀既有 hud 进程：判据是「进程数恒为 1 / 可见框恒为 0」，而历史孤儿进程不带互斥、
命令行同样是 pythonw hud_frame.py，留着它两条判据都不成立。杀之前会把它的 pid/内存记账写进
结果 JSON（原件在 report.md 里说明）。

每条用例 try/finally 关净：跑完杀干净自己起的进程、还原 hud_relaunch.*、还原鼠标位置。
跑前跑后都要求 EnumWindows 里可见 GagaHudFrame = 0。
"""
import ctypes
import ctypes.wintypes as WT
from ctypes.wintypes import HWND
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HUD = os.path.join(HERE, "hud_frame.py")
SPINE = os.path.join(ROOT, "工具", "界面反射", "脊髓统.py")
RUNHUD = os.path.join(ROOT, "运行", "hud")
# 2026-12-13（fix-2 / review-2 m5）：ensure 的三本账全放**测试自己的状态目录**，
# 不碰生产 运行\hud —— 生产 hud_relaunch.json / hud_relaunch.log / hud_ensure.log
# 一个字节都不许动（跑前跑后做指纹断言）。目录由 GAGA_HUD_STATE_DIR 传给 ensure_hud.ps1。
STATE_DIR = os.environ.get("HUD_TEST_STATE") or os.path.join(HERE, "temp", "state")
RELAUNCH_JSON = os.path.join(STATE_DIR, "hud_relaunch.json")
RELAUNCH_LOG = os.path.join(STATE_DIR, "hud_relaunch.log")
ENSURE_LOG = os.path.join(STATE_DIR, "hud_ensure.log")
# 生产侧那三本账 + 生产 HUD 日志（只读，用来断言没被动过）
PROD_RELAUNCH_JSON = os.path.join(RUNHUD, "hud_relaunch.json")
PROD_RELAUNCH_LOG = os.path.join(RUNHUD, "hud_relaunch.log")
PROD_ENSURE_LOG = os.path.join(RUNHUD, "hud_ensure.log")
HUDLOG = os.path.join(RUNHUD, "hud_frame.log")
VBS = os.path.join(HERE, "run-hidden.vbs")
ENSURE_PS1 = os.path.join(HERE, "ensure_hud.ps1")
PROBE = os.path.join(HERE, "temp", "静置采样.py")
OUT = os.environ.get("HUD_TEST_OUT") or os.path.join(HERE, "temp")

# 2026-12-13 / m7：测试靶的 trace 一律写这里，绝不碰生产 运行\事件流.jsonl。
# 生产流是她的真实账本（几 MB、上万行），测试往里塞一条「验收靶·…」就再也洗不掉。
PROD_EV = os.path.join(ROOT, "运行", "事件流.jsonl")
EV_TEST = os.environ.get("HUD_EV_TEST") or os.path.join(OUT, "事件流-测试.jsonl")

PY = sys.executable
PYW = os.path.join(os.path.dirname(PY), "pythonw.exe")
if not os.path.exists(PYW):
    PYW = PY

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
PROCESS_TERMINATE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002
MOUSEEVENTF_MOVE = 0x0001
HUD_CLASS = "GagaHudFrame"

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32.GetTickCount64.restype = ctypes.c_ulonglong
u32.mouse_event.argtypes = [WT.DWORD, ctypes.c_long, ctypes.c_long, WT.DWORD, ctypes.c_void_p]
u32.mouse_event.restype = None

T0 = time.time()
LOG = []          # 每条用例的过程记号，报告要用


def say(msg):
    line = "[%6.2fs] %s" % (time.time() - T0, msg)
    LOG.append(line)
    print(line, flush=True)


# ---------------------------------------------------------------- 系统探针


class LII(ctypes.Structure):
    _fields_ = [("cbSize", WT.DWORD), ("dwTime", WT.DWORD)]


def idle_ms():
    """全机空闲毫秒；None = 查不到或读数异常（调用方按「她在用」处理）。

    2026-12-13 / C2 同款缺陷：GetLastInputInfo 的 dwTime 只有 32 位，直接减 64 位
    GetTickCount64 会在开机满 49.7 天后恒差 2^32 的整数倍，t2 的「她是否在用」门槛
    就永远判成「在用」。同圈相减才成立。
    """
    li = LII(ctypes.sizeof(LII), 0)
    if not u32.GetLastInputInfo(ctypes.byref(li)):
        return None
    tick64 = int(k32.GetTickCount64())
    diff = ((tick64 & 0xFFFFFFFF) - int(li.dwTime)) & 0xFFFFFFFF
    if diff > 86400000:          # > 24h 视作坏读数，不当时长用
        return None
    return diff


class PE32(ctypes.Structure):
    _fields_ = [("dwSize", WT.DWORD), ("cntUsage", WT.DWORD), ("th32ProcessID", WT.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", WT.DWORD),
                ("cntThreads", WT.DWORD), ("th32ParentProcessID", WT.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", WT.DWORD),
                ("szExeFile", WT.WCHAR * 260)]


def snap():
    h = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not h or h == ctypes.c_void_p(-1).value:
        return []
    rows = []
    e = PE32()
    e.dwSize = ctypes.sizeof(PE32)
    ok = k32.Process32FirstW(h, ctypes.byref(e))
    while ok:
        rows.append({"pid": int(e.th32ProcessID), "ppid": int(e.th32ParentProcessID),
                     "name": e.szExeFile})
        ok = k32.Process32NextW(h, ctypes.byref(e))
    k32.CloseHandle(h)
    return rows


class RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                ("r", ctypes.c_long), ("b", ctypes.c_long)]


PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


def windows():
    rows = []

    def cb(h, lp):
        vis = bool(u32.IsWindowVisible(ctypes.c_void_p(h)))
        cls = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(ctypes.c_void_p(h), cls, 256)
        n = u32.GetWindowTextLengthW(ctypes.c_void_p(h))
        buf = ctypes.create_unicode_buffer(n + 2)
        u32.GetWindowTextW(ctypes.c_void_p(h), buf, n + 2)
        r = RECT()
        u32.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r))
        rows.append({"hwnd": int(h), "cls": cls.value, "title": buf.value, "vis": vis,
                     "rect": (r.l, r.t, r.r, r.b)})
        return True

    u32.EnumWindows(PROC(cb), 0)
    return rows


def hud_visible():
    return [w for w in windows() if w["cls"] == HUD_CLASS and w["vis"]]


def visible_frames():
    """屏上可见的框（hwnd 集合）。

    2026-12-13（fix-2 / review-2 m5）：测试只对「本次测试账本起的框」负责 ——
    生产常驻随时可能因为真动作画一帧，拿全局 hud_visible() 当判据会假红。
    这里给调用方一个基线快照的口径：只断言「相对基线新增的框」。
    """
    return set(w["hwnd"] for w in hud_visible())


def rect_inter(a, b):
    return (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])


def hud_frames_on(win):
    """贴在该窗口上的框（不是右下角那条状态胶囊）。"""
    return [w for w in hud_visible() if rect_inter(w["rect"], win["rect"])]


def top_visible_hwnds():
    """屏上可见顶层窗的 hwnd 集合 —— **不含自家框**。

    2026-12-13（fix-2 / review-2 m8）：t4「全程不弹窗」比的是这个集合的前后差，
    而生产常驻在交付态一直在画（1.55s 的点击穿透覆盖也是可见顶层窗）。不排除
    自家类，她/别的会话随便动一下，t4 就假红。自家框另由 hud_visible() 记账。
    """
    return set(w["hwnd"] for w in windows() if w["vis"] and w["cls"] != HUD_CLASS)


def _cmd_events(cmd):
    """从命令行里抠 --events 的值（没有就返回 ''）。

    2026-12-13（fix-2 / review-2 m5）：测试只认**自己这本账**的进程 —— 生产常驻
    （无 --events）和别的账本上的画框进程都不许进 hud_procs()，否则 t1 的数会因
    生产常驻活着而变成 2，kill 也会顺手杀掉别人的进程。
    """
    s = str(cmd or "")
    i = s.find("--events")
    if i < 0:
        return ""
    rest = s[i + 8:].lstrip()
    if not rest:
        return ""
    if rest[0] == '"':
        j = rest.find('"', 1)
        return rest[1:j] if j > 0 else ""
    if rest[0] == "'":
        j = rest.find("'", 1)
        return rest[1:j] if j > 0 else ""
    return rest.split()[0]


def _norm_path(p):
    """与 hud_frame.py:_norm_ev_path 同口径：abspath → 反斜杠统一 → 小写。"""
    if not p:
        return ""
    try:
        p = os.path.abspath(os.path.expanduser(str(p)))
    except (OSError, ValueError):
        p = str(p)
    return p.replace("/", "\\").lower()


def hud_procs_all():
    """所有命令行含 hud_frame.py 的 python 进程（含生产常驻、含 --events 子进程）。"""
    ps = ("$o=@(); Get-CimInstance Win32_Process | ForEach-Object { "
          "if ($_.Name -like 'python*' -and $_.CommandLine -like '*hud_frame.py*') { "
          "$o += [pscustomobject]@{pid=$_.ProcessId; ppid=$_.ParentProcessId; "
          "cmd=[string]$_.CommandLine} } }; $o | ConvertTo-Json -Compress -Depth 3")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, timeout=30,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return []
    raw = (r.stdout or "").strip()
    if not raw:
        return []
    try:
        d = json.loads(raw)
    except Exception:
        return []
    if isinstance(d, dict):
        d = [d]
    out = []
    for x in d or []:
        cmd = str(x.get("cmd") or "")
        out.append({"pid": int(x.get("pid") or 0), "ppid": int(x.get("ppid") or 0), "cmd": cmd,
                    "events": _cmd_events(cmd),
                    "role": "hud" if "--worker" not in cmd else "worker"})
    return out


def hud_procs(scope="test"):
    """画框进程清单。

    scope="test"（默认）：只算**测试这本账**（--events == EV_TEST）的进程 —— 单进程形态下
        这个数必须恒为 1；生产常驻、别的账本一概不算。
    scope="prod"：只算**生产常驻**（不带 --events 的），用来断言「没碰生产」。
    scope="all"：全都要（诊断用）。
    2026-12-13（fix-2 / review-2 m5/m6）：原来不分域，跑前 kill 会把生产常驻杀掉。
    """
    procs = hud_procs_all()
    if scope == "all":
        return procs
    want = _norm_path(EV_TEST)
    if scope == "prod":
        return [x for x in procs if not x["events"]]
    return [x for x in procs if _norm_path(x["events"]) == want]


def hud_count():
    """(测试账本上活着的 HUD 进程数, 清单)。单进程形态下这个数必须恒为 1。"""
    p = hud_procs()
    return len(p), p


class PMCE(ctypes.Structure):
    _fields_ = [("cb", WT.DWORD), ("PageFaultCount", WT.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def proc_mem(pid):
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        m = PMCE()
        m.cb = ctypes.sizeof(PMCE)
        if not ctypes.WinDLL("psapi").GetProcessMemoryInfo(h, ctypes.byref(m), m.cb):
            return None
        return {"ws_mb": round(m.WorkingSetSize / 1048576.0, 1),
                "private_mb": round(m.PrivateUsage / 1048576.0, 1),
                "peak_mb": round(m.PeakWorkingSetSize / 1048576.0, 1)}
    finally:
        k32.CloseHandle(h)


# ---------------------------------------------------------------- 进程控制


def term(pid):
    h = k32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not h:
        return False
    try:
        return bool(k32.TerminateProcess(h, 1))     # 退出码 1 = 非 0（模拟「崩」，不是正常收工）
    finally:
        k32.CloseHandle(h)


def gone(pid, timeout=5.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not any(r["pid"] == pid for r in snap()):
            return True
        time.sleep(0.05)
    return False


def kill_test_hud():
    """只杀**测试账本**上的 hud_frame 进程。返回被杀清单，供报告记账。

    2026-12-13（fix-2 / review-2 m5）：老名字 kill_hud_all() 是「见一个杀一个」，
    main() 开跑就先把生产常驻（实测 pid=38296）杀了，GagaHud 又没注册，跑完它
    不会自己回来 —— 测试把她的常驻干掉了。现在按账本分域，生产常驻不进来。
    """
    killed = []
    for x in hud_procs():
        killed.append({"pid": x["pid"], "role": x["role"], "mem": proc_mem(x["pid"])})
        term(x["pid"])
    for k in killed:
        gone(k["pid"], 5.0)
    return killed


def wait(fn, timeout=10.0, interval=0.02):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(interval)
    return None


def spawn_hud():
    """无参数起 HUD：这就是常驻形态（单进程，没有父 supervisor）。

    m7：--events 指到测试账本，与 run_spine 的 SPINE_EV_PATH 同一个文件 ——
    靶 trace 在测试流里可见，生产 运行\\事件流.jsonl 一个字节都不动。
    """
    return subprocess.Popen([PYW, HUD, "--events", EV_TEST], cwd=HERE, close_fds=True,
                            env=spine_env(),
                            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def spawn_worker():
    """历史写法 `--worker`：应该和上面的常驻抢**同一本账**的互斥，第二份 exit 0。

    2026-12-13（fix-2 / review-2 C1）：互斥改成按账本分域后，`--worker` 不带 --events
    就会落到生产账本的域里 —— t1 那一份会被放行、真去画生产流的框。所以显式带
    `--events EV_TEST`（`--worker` 只是历史别名，照样认），并继承 SPINE_EV_PATH（m7）。
    """
    return subprocess.Popen([PY, HUD, "--worker", "--events", EV_TEST], cwd=HERE, close_fds=True,
                            env=spine_env(),
                            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def state_env():
    """跑 ensure_hud.ps1 的环境：把它的三本账和「照哪本账判常驻」都指到测试侧（m5）。

    · GAGA_HUD_STATE_DIR → hud_relaunch.json/.log、hud_ensure.log 写进 STATE_DIR，
      生产 运行\\hud 一个字节不动；
    · GAGA_HUD_EVENTS    → 只把 `--events 测试账本` 的进程算常驻，起进程时也显式带
      同一个 --events（互斥按账本分域，带对了才不跟生产常驻互相挡）。
    """
    os.makedirs(STATE_DIR, exist_ok=True)
    e = spine_env()
    e["GAGA_HUD_STATE_DIR"] = STATE_DIR
    e["GAGA_HUD_EVENTS"] = EV_TEST
    return e


def run_ensure(timeout=90):
    """直接跑一次 ensure_hud.ps1（不经 vbs：t4 才验生产链路 + 不闪窗）。

    返回 (rc, stdout, stderr)；判决在它自己写的 STATE_DIR\\hud_ensure.log 里（m5：隔离）。
    """
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-File", ENSURE_PS1],
                       cwd=HERE, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, creationflags=CREATE_NO_WINDOW,
                       env=state_env())
    return r.returncode, (r.stdout or ""), (r.stderr or "")


def wait_hud(timeout=15.0, exclude=()):
    """等一个（不在 exclude 里的）HUD 进程出现，返回 pid。"""
    v = wait(lambda: [x for x in hud_procs() if x["pid"] not in exclude], timeout)
    return v[0]["pid"] if v else None


# ---------------------------------------------------------------- 运行环境


def reset_relaunch(archive=None):
    """把（测试状态目录里的）hud_relaunch.json/.log/hud_ensure.log 挪走。

    2026-12-13（fix-2 / review-2 m5）：三本账已在 STATE_DIR 下，这里只清测试侧，
    **不再动生产 运行\\hud**（原来这一步就是把生产重拉账本挪走，还说成「归档」）。
    """
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(STATE_DIR, exist_ok=True)
    for p in (RELAUNCH_JSON, RELAUNCH_LOG, ENSURE_LOG):
        if os.path.exists(p):
            if archive:
                dst = os.path.join(OUT, "%s-%s" % (archive, os.path.basename(p)))
            else:
                dst = p + ".bak"
            try:
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(p, dst)
                say("归档 %s -> %s" % (os.path.basename(p), dst))
            except Exception as e:
                say("归档失败 %s: %r" % (p, e))


def read_relaunch_json():
    try:
        with open(RELAUNCH_JSON, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def read_relaunch_log():
    try:
        with open(RELAUNCH_LOG, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def ensure_log_tail(n=8000):
    """ensure_hud.ps1 的流水账（UTF-8，可能带 BOM）。"""
    try:
        with open(ENSURE_LOG, "rb") as f:
            f.seek(0, 2)
            sz = f.tell()
            f.seek(max(0, sz - n))
            return f.read().decode("utf-8-sig", "replace")
    except Exception:
        return ""


def hudlog_tail(n=4000):
    try:
        with open(HUDLOG, "rb") as f:
            f.seek(0, 2)
            sz = f.tell()
            f.seek(max(0, sz - n))
            return f.read().decode("utf-8", "replace")
    except Exception:
        return ""


def spine_env():
    """跑脊柱子进程的环境：SPINE_EV_PATH 指向测试账本（m7）。

    脊髓统/事件流.py 里 EV_PATH() 优先读 SPINE_EV_PATH，所以测试不用改生产文件，
    只靠这一条环境变量就把靶 trace 拦在 eye-test\\temp 里。
    """
    os.makedirs(os.path.dirname(EV_TEST) or OUT, exist_ok=True)
    e = os.environ.copy()
    e["SPINE_EV_PATH"] = EV_TEST
    return e


def ev_fingerprint(path=PROD_EV):
    """事件流的指纹（行数 + sha256 + 字节数）——用来证明测试没往生产流里写字。"""
    fp = {"path": path, "lines": 0, "bytes": 0, "sha256": ""}
    try:
        h = hashlib.sha256()
        n = 0
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
                n += blk.count(b"\n")
        fp["lines"] = n
        fp["bytes"] = os.path.getsize(path)
        fp["sha256"] = h.hexdigest()
    except FileNotFoundError:
        fp["missing"] = True
    return fp


def file_fingerprint(path):
    """任意文件的行数/字节/sha256（不存在 → exists=False）。"""
    fp = {"path": path, "exists": os.path.exists(path)}
    try:
        h = hashlib.sha256()
        n = 0
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
                n += blk.count(b"\n")
        fp.update({"lines": n, "bytes": os.path.getsize(path), "sha256": h.hexdigest()})
    except Exception as e:
        fp["err"] = repr(e)
    return fp


def prod_state():
    """生产侧的现场：三本账的指纹 + 正在跑的生产常驻。

    2026-12-13（fix-2 / review-2 m5）：跑前跑后各取一次，断言「一个字节都没动、
    进程也还活着」。原来测试跑完把生产常驻杀了、把生产重拉账本挪走了，没有任何断言兜。
    """
    return {"relaunch_json": file_fingerprint(PROD_RELAUNCH_JSON),
            "relaunch_log": file_fingerprint(PROD_RELAUNCH_LOG),
            "ensure_log": file_fingerprint(PROD_ENSURE_LOG),
            "hud": hud_procs(scope="prod")}


def run_spine(args, timeout=60):
    r = subprocess.run([PY, SPINE] + args, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=spine_env(),
                       timeout=timeout, creationflags=CREATE_NO_WINDOW)
    out = (r.stdout or "").strip()
    d = {}
    try:
        d = json.loads(out)
    except Exception:
        for line in reversed(out.splitlines()):
            try:
                d = json.loads(line)
                break
            except Exception:
                continue
    return r.returncode, d, out


def root_of(hwnd):
    r = u32.GetAncestor(HWND(hwnd), 2)                    # GA_ROOT
    return int(r or hwnd)


def on_top_at(win):
    """窗口中心点上真的是它自己（没被别人盖住）——框画上去才看得见、截图才不是拍别人。"""
    l, t, r, b = win["rect"]
    p = WT.POINT((l + r) // 2, (t + b) // 2)
    if p.x < 0 or p.y < 0:
        return False
    under = u32.WindowFromPoint(p)
    return bool(under) and root_of(under) == win["hwnd"]


def pick_target(exclude=()):
    """挑一个真实可见、够大、标题非空、且**没被盖住**的顶层窗口当靶子（不自建靶窗）。"""
    skip_cls = {HUD_CLASS, "Progman", "WorkerW", "ConsoleWindowClass", "Shell_TrayWnd",
                "Windows.UI.Core.CoreWindow", "ApplicationFrameWindow", "CEF-OSC-WIDGET"}
    best = None
    for w in windows():
        if not w["vis"] or w["cls"] in skip_cls or not w["title"].strip():
            continue
        if w["hwnd"] in exclude:
            continue
        l, t, r, b = w["rect"]
        area = max(0, r - l) * max(0, b - t)
        if area < 60000:
            continue
        if l < -1000 or t < -1000:
            continue
        if not on_top_at(w):
            continue                                   # 被别人压着的窗，框画上去也看不见
        if "Notepad" in w["cls"] or ".txt" in w["title"]:
            area *= 60                                  # 记事本最稳（UIA 秒回、DocumentControl 够大、无网页噪声）
        if best is None or area > best["area"]:
            best = dict(w, area=area)
    return best


def spine_control_name(win_title):
    """从真实窗口里读一个真实控件名：优先**名字唯一**的大块控件（重名会让 find 判歧义）。"""
    rc, d, raw = run_spine(["elements", "--window", win_title, "--full"])
    nodes = d.get("nodes_all") or []
    names = [str(n.get("name") or "").strip() for n in nodes if str(n.get("name") or "").strip()]
    dup = {nm for nm in names if names.count(nm) > 1}
    best = None
    for n in nodes:
        nm = str(n.get("name") or "").strip()
        typ = str(n.get("type") or "")
        rect = n.get("rect") or [0, 0, 0, 0]
        try:
            area = max(0, int(rect[2])) * max(0, int(rect[3]))
        except Exception:
            area = 0
        if not nm or area <= 0 or typ not in ("DocumentControl", "PaneControl",
                                             "TextControl", "ButtonControl"):
            continue
        if nm in dup:
            continue                                    # 重名 → find 会判 no_effect，跳过
        if best is None or area > best[0]:
            best = (area, nm, typ)
    if best:
        return best[1]
    for n in nodes:
        nm = str(n.get("name") or "").strip()
        if nm:
            return nm
    return "文本编辑器"


def nudge_mouse(dx):
    """真实注入 1px 相对移动（SetCursorPos 不刷新 GetLastInputInfo，探测已证）。"""
    u32.mouse_event(MOUSEEVENTF_MOVE, dx, 0, 0, None)


def cursor():
    p = WT.POINT()
    u32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def grab(path):
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    img.save(path)
    return {"path": path, "size": list(img.size)}


# ---------------------------------------------------------------- 用例


def t1_singleton():
    """只活一个 HUD 进程；第二份（无参或历史 --worker）exit 0、不建窗。"""
    reset_relaunch("t1")
    # 2026-12-13（fix-2 / review-2 m5）：屏上可能本来就有生产常驻画的框 ——
    # 只断言「相对基线新增的框」为 0，不再拿全局 hud_visible() 当判据（会假红）。
    base_frames = visible_frames()
    p1 = spawn_hud()
    pid1 = wait_hud(timeout=15)
    assert pid1 and pid1 == p1.pid, "第一份 HUD 没起来（期望 pid=%d，实际 %r）" % (p1.pid, pid1)
    say("HUD pid=%d 起来" % pid1)

    p2 = spawn_hud()
    rc2 = p2.wait(15)
    assert rc2 == 0, "第二个 HUD 退出码 %r（要求 0）" % rc2
    say("第二个 HUD exit=%d" % rc2)

    p3 = spawn_worker()
    rc3 = p3.wait(15)
    assert rc3 == 0, "历史写法 --worker 退出码 %r（要求 0）" % rc3
    say("--worker 第二份 exit=%d" % rc3)

    assert p1.poll() is None, "第一个 HUD 不该死"
    n, procs = hud_count()
    assert n == 1, "HUD 进程数 %d != 1：%r" % (n, procs)
    vis = hud_visible()
    new_frames = visible_frames() - base_frames
    assert not new_frames, "无动作时不该有可见框（新增 %r，全屏 %r）" % (new_frames, vis)
    tail = hudlog_tail()
    assert "worker already running" in tail, "第二份没留一行 log"
    return {"hud_pid": pid1, "rc2": rc2, "rc3": rc3, "count": n,
            "mem": proc_mem(pid1)}


def t2_yield():
    """她在动键鼠 → 1s 内撤框；停手 6s 不抢回；新 trace 才重新上框。"""
    idle = idle_ms()
    say("跑前 idle=%sms" % idle)
    if idle is None or idle < 300000:
        return {"skipped": True,
                "why": "她 idle=%sms < 300000ms，不出可见框" % idle}
    reset_relaunch("t2")
    base_frames = visible_frames()      # 只对自己账本起的框负责（m5）
    cx, cy = cursor()
    p = spawn_hud()
    pid = wait_hud(timeout=15)
    assert pid and pid == p.pid, "HUD 没起来"
    say("HUD pid=%d" % pid)

    target = pick_target()
    assert target, "找不到真实靶窗"
    say("靶窗 hwnd=%d cls=%s title=%r" % (target["hwnd"], target["cls"], target["title"]))
    ctrl = spine_control_name(target["title"])
    say("靶控件名 %r" % ctrl)

    before_shot = grab(os.path.join(OUT, "t2_起框前-%s.png" % time.strftime("%H%M%S")))
    rc, d, out = run_spine(["find", "--window", target["title"], "--name", ctrl])
    say("find rc=%d ok=%r state=%r" % (rc, d.get("ok"), d.get("state")))
    fw = wait(lambda: hud_frames_on(target), 15)
    all_vis = hud_visible()
    say("本刻可见 HUD 窗 %d 个：%r" % (len(all_vis), [(w["rect"]) for w in all_vis]))
    assert fw, "find 之后靶窗上没有框（可见 HUD 窗 %r，find 回执 %s）" % (
        [w["rect"] for w in all_vis], out[:300])
    fw.sort(key=lambda w: (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1]),
            reverse=True)
    shot = grab(os.path.join(OUT, "t2_框真在这-%s.png" % time.strftime("%H%M%S")))
    crop_path = ""
    diff_bbox = None
    try:
        from PIL import Image, ImageChops
        im = Image.open(shot["path"]).convert("RGB")
        a = Image.open(before_shot["path"]).convert("RGB")
        # 抓图是**物理像素**（2560x1440），而本进程 DPI 不感知拿到的窗口坐标是虚拟化过的（1707x960）。
        # 所以「框在哪」不靠换算，靠两张图的像素差：差出来的那块就是刚画上去的框。
        scale = im.size[0] / float(u32.GetSystemMetrics(0) or im.size[0])
        l, t, r, b = target["rect"]
        box = (int(max(0, l) * scale) - 8, int(max(0, t) * scale) - 8,
               int(min(im.size[0], (r) * scale)) + 8, int(min(im.size[1], (b) * scale)) + 8)
        diff = ImageChops.difference(a.crop(box), im.crop(box))
        bb = diff.getbbox()
        if bb:
            diff_bbox = [box[0] + bb[0], box[1] + bb[1], box[0] + bb[2], box[1] + bb[3]]
            cp = os.path.join(OUT, "t2_框特写-%s.png" % time.strftime("%H%M%S"))
            m = 24
            im.crop((max(0, diff_bbox[0] - m), max(0, diff_bbox[1] - m),
                     min(im.size[0], diff_bbox[2] + m), min(im.size[1], diff_bbox[3] + m))).save(cp)
            crop_path = cp
            say("像素差出的框 %r（DPI 缩放 %.2f）" % (diff_bbox, scale))
    except Exception as e:
        say("特写裁图失败 %r" % (e,))
    say("框出现 %r -> %s" % (fw[0]["rect"], shot["path"]))
    vis_log = None
    try:
        # hud_frame 自己是 per-monitor-v2（scale=1.50），它日志里的 vis= 才是屏上真实的物理矩形
        cand = re.findall(r"vis=\((\d+), (\d+), (\d+), (\d+)\)", hudlog_tail(12000))
        if cand:
            vis_log = [int(x) for x in cand[-1]]
            say("日志里这一帧的 vis=%r" % (vis_log,))
    except Exception as e:
        say("读 vis 失败 %r" % (e,))

    # 真实 1px 鼠标移动（不是 SetCursorPos：它不刷新 GetLastInputInfo）
    nudge_mouse(1)
    t_hit = time.time()
    hid = wait(lambda: not (visible_frames() - base_frames), 3.0)
    dt = time.time() - t_hit
    nudge_mouse(-1)                                  # 立刻把光标还原
    assert hid, "动键鼠后 3s 内框还在（让开没生效）"
    assert dt <= 1.0 + 0.05, "撤框用了 %.3fs > 1s" % dt
    say("动键鼠后 %.3fs 撤净" % dt)
    assert cursor() == (cx, cy), "鼠标没还原：%r != %r" % (cursor(), (cx, cy))

    # 停手 6 秒：不许自动抢回
    t_sil = time.time()
    grabbed = None
    while time.time() - t_sil < 6.0:
        vis = list(visible_frames() - base_frames)      # 只盯本次测试账本起的框（m5）
        if vis:
            grabbed = vis
            break
        time.sleep(0.02)
    assert not grabbed, "停手期间框被自动抢回（%.1fs）：%r" % (time.time() - t_sil, grabbed)
    say("停手 6s 无抢回，期间 idle=%sms" % idle_ms())

    # 释放之后：只有新 trace 才允许上框
    rc2, d2, out2 = run_spine(["find", "--window", target["title"], "--name", ctrl])
    fw2 = wait(lambda: hud_frames_on(target), 15)
    assert fw2, "释放后新 trace 没在靶窗上画框（find rc=%d ok=%r，可见 HUD=%r）" % (
        rc2, d2.get("ok"), [w["rect"] for w in hud_visible()])
    fw2.sort(key=lambda w: (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1]),
             reverse=True)
    say("新 trace 重新上框 %r（可见 HUD 窗 %d 个）" % (fw2[0]["rect"], len(hud_visible())))

    tail = hudlog_tail(40000)
    assert "yield" in tail, "hud_frame.log 没有 yield 字样"
    return {"hud_pid": pid, "target": [target["hwnd"], target["title"]],
            "control": ctrl, "hide_ms": round(dt * 1000, 1), "png": shot["path"],
            "png_crop": crop_path, "frame_rect": list(fw[0]["rect"]),
            "frame_rect_virtualized": list(fw[0]["rect"]),
            "frame_vis_log_physical": vis_log, "pixel_diff_bbox": diff_bbox,
            "before_png": before_shot["path"],
            "hud_windows_at_frame": [list(w["rect"]) for w in all_vis],
            "frame_rect_after_resume": list(fw2[0]["rect"]),
            "png_size": shot["size"], "find_ok": [d.get("ok"), d2.get("ok")],
            "log_yield_lines": [ln for ln in tail.splitlines() if "yield" in ln][-6:]}


def t4_noflash():
    """生产链路 run-hidden.vbs → ensure_hud.ps1 起一次：全程无新增可见顶层窗口。"""
    reset_relaunch("t4")
    before = top_visible_hwnds()
    n_before = len(before)
    say("起之前可见顶层窗口 %d 个" % n_before)
    p = subprocess.Popen(["wscript.exe", "//nologo", VBS, ENSURE_PS1], cwd=ROOT,
                         creationflags=CREATE_NO_WINDOW, env=state_env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    new = {}
    t0 = time.time()
    while time.time() - t0 < 3.0:
        for w in windows():
            if not w["vis"] or w["hwnd"] in before:
                continue
            if w["cls"] == HUD_CLASS:                 # HUD 层窗无动作不显示，不算黑框
                continue
            new[w["hwnd"]] = [w["cls"], w["title"]]
        time.sleep(0.05)
    p.wait(30)
    assert not new, "这 3 秒里冒出了新可见窗口（黑框/控制台）：%r" % (new,)
    say("3 秒采样无新增可见窗口（%d 次采样）" % 60)

    pid = wait_hud(timeout=25)
    assert pid, "ensure_hud.ps1 没把 HUD 拉起来"
    n, procs = hud_count()
    assert n == 1, "拉起后 HUD 进程数 %d != 1：%r" % (n, procs)
    say("ps1 拉起 HUD pid=%d（进程数 %d）" % (pid, n))
    return {"new_windows": new, "hud_pid": pid, "count": n,
            "visible_before": n_before, "ensure_log": ensure_log_tail()[-300:]}


def t3_cap():
    """杀一次 → 跑 ensure_hud.ps1：前 3 轮起回来（attempts=1/2/3），第 4 轮放弃，
    第 5 次 ensure 走 skip-gaveup、进程数仍 0。"""
    reset_relaunch("t3")
    p = spawn_hud()
    pid = wait_hud(timeout=15)
    assert pid == p.pid, "初始 HUD 没起来（期望 pid=%d，实际 %r）" % (p.pid, pid)
    say("初始 HUD pid=%d" % pid)

    rounds = []
    for r in range(1, 5):
        assert term(pid), "杀不掉 HUD pid=%d" % pid
        assert gone(pid, 5.0), "HUD pid=%d 没死" % pid
        say("第 %d 轮：杀掉 pid=%d" % (r, pid))
        rc, so, se = run_ensure()
        d = read_relaunch_json()
        if r < 4:
            assert rc == 0, "第 %d 轮 ensure rc=%r stderr=%r" % (r, rc, se[-300:])
            new = wait_hud(timeout=25)
            assert new, "第 %d 轮 ensure 没把 HUD 起回来（json=%r log=%r）" % (
                r, d, ensure_log_tail()[-300:])
            assert int(d.get("attempts") or 0) == r, "第 %d 轮 attempts=%r != %d" % (
                r, d.get("attempts"), r)
            assert not d.get("gave_up"), "第 %d 轮不该 gave_up：%r" % (r, d)
            n, procs = hud_count()
            assert n == 1, "第 %d 轮进程数 %d != 1：%r" % (r, n, procs)
            say("第 %d 轮：起回来 pid=%d attempts=%d" % (r, new, d["attempts"]))
            rounds.append({"round": r, "pid": new, "attempts": d.get("attempts")})
            pid = new
        else:
            assert rc == 0, "第 4 轮 ensure rc=%r stderr=%r" % (rc, se[-300:])
            assert int(d.get("attempts") or 0) == 4, "第 4 轮 attempts=%r != 4" % d.get("attempts")
            assert d.get("gave_up") is True, "第 4 轮 gave_up 不是 true：%r" % d
            n, procs = hud_count()
            assert n == 0, "第 4 轮放弃后还有进程：%r" % (procs,)
            lg = read_relaunch_log()
            assert "give_up" in lg and "attempts=4" in lg and "last_alive=" in lg, \
                "hud_relaunch.log 没写放弃原因：%r" % lg[-400:]
            el = ensure_log_tail()
            assert "giveup" in el, "hud_ensure.log 没有 giveup 判决：%r" % el[-300:]
            say("第 4 轮：gave_up=true、进程数 0、放弃原因已写入")
            rounds.append({"round": r, "attempts": 4, "gave_up": True,
                           "relaunch_log_tail": lg.strip().splitlines()[-1:]})

    # 第 5 次：skip-gaveup，绝不再起
    rc, so, se = run_ensure()
    assert rc == 0, "skip-gaveup 那次 ensure rc=%r" % rc
    last = [ln for ln in ensure_log_tail().strip().splitlines() if ln.strip()]
    assert last and "skip-gaveup" in last[-1], "第 5 次 ensure 最后一行不是 skip-gaveup：%r" % (
        last[-2:] if last else [])
    n, procs = hud_count()
    assert n == 0, "skip-gaveup 之后还起了进程：%r" % (procs,)
    say("第 5 次：skip-gaveup，进程数 0")
    return {"rounds": rounds, "final_json": read_relaunch_json(),
            "ensure_log_tail": last[-4:], "final_count": n}


def t5_idle_probe(seconds=10):
    """被动探针可跑：不建窗、JSONL 字段齐、对着真实 HUD 单进程采到数。"""
    assert os.path.exists(PROBE), "探针不存在：%s" % PROBE
    reset_relaunch("t5")
    p = spawn_hud()
    pid = wait_hud(timeout=15)
    assert pid == p.pid, "HUD 没起来"
    before = top_visible_hwnds()
    outdir = os.path.join(OUT, "静置")
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    # 2026-12-13（verify-3）：探针也可能被全机视角骗到 —— 常驻活着时，全机 HUD 数恒为 2
    # （生产常驻 + 本用例起的测试 HUD）。把账本显式传给探针，它只数本账的进程，
    # `hud == 1` 才回到「这本账只有一个画框进程」的本来含义（交付态下两者同为 1）。
    r = subprocess.run([PY, PROBE, "--seconds", str(seconds), "--out", outdir,
                        "--events", EV_TEST], cwd=HERE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=seconds + 90, env=spine_env(),
                       creationflags=CREATE_NO_WINDOW)
    el = time.time() - t0
    new = [w for w in windows() if w["vis"] and w["hwnd"] not in before
           and w["cls"] != HUD_CLASS]
    assert not new, "探针期间冒出新可见窗口（探针不该建窗）：%r" % (
        [(w["cls"], w["title"]) for w in new],)
    line = (r.stdout or "").strip().splitlines()[-1:] or [""]
    try:
        d = json.loads(line[0])
    except Exception:
        raise AssertionError("探针没回 JSON：rc=%r out=%r err=%r"
                             % (r.returncode, (r.stdout or "")[-300:], (r.stderr or "")[-300:]))
    assert d.get("ok") and os.path.exists(d.get("path", "")), "探针没落盘：%r" % d
    rows = []
    with open(d["path"], encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                rows.append(json.loads(ln))
    assert len(rows) >= max(6, seconds - 3), "样本数 %d 太少" % len(rows)
    need = ("ts", "hud", "procs", "idle_ms", "visible_windows")
    for k in need:
        assert k in rows[0], "样本缺字段 %s" % k
    assert any(r0["hud"] == 1 for r0 in rows), \
        "探针没采到单进程 hud=1：%r" % [r0["hud"] for r0 in rows[:5]]
    ws = [x.get("WorkingSet64") for r0 in rows for x in r0["procs"]
          if not x.get("gone")]
    assert ws and min(ws) > 1048576, "HUD WorkingSet64 不合理：%r" % ws[:5]
    say("探针 %d 样本 / %.1fs，HUD ws=%.1fMB" % (len(rows), el, min(ws) / 1048576.0))
    return {"probe": PROBE, "jsonl": d["path"], "samples": len(rows), "probe_seconds": round(el, 1),
            "hud_ws_mb": [round(v / 1048576.0, 1) for v in ws[:3]],
            "hud_private_mb": [round(x["PrivateMemorySize64"] / 1048576.0, 1)
                               for r0 in rows[:1] for x in r0["procs"] if not x.get("gone")][:1],
            "cpu_s": [x.get("cpu_s") for r0 in rows[-1:] for x in r0["procs"]][:2]}


CASES = [("t1_singleton", t1_singleton), ("t2_yield", t2_yield), ("t4_noflash", t4_noflash),
         ("t3_cap", t3_cap), ("t5_idle_probe", t5_idle_probe)]


def cleanup():
    """关净**测试账本**上的画框进程（生产常驻不碰，m5）。"""
    kill_test_hud()


def main(argv):
    keep = "--keep" in argv
    only = None
    for i, a in enumerate(argv):
        if a == "--only" and i + 1 < len(argv):
            only = [x.strip() for x in argv[i + 1].split(",") if x.strip()]
    os.makedirs(OUT, exist_ok=True)
    open(EV_TEST, "a", encoding="utf-8").close()      # 测试账本只要存在；内容是靶 trace
    prod_before = ev_fingerprint()
    prod_st_before = prod_state()
    say("OUT=%s STATE=%s PY=%s PYW=%s" % (OUT, STATE_DIR, PY, PYW))
    say("测试事件流=%s ｜ 生产事件流 before lines=%d sha256=%s"
        % (EV_TEST, prod_before["lines"], prod_before["sha256"][:16]))
    say("生产常驻（无 --events）%r" % ([x["pid"] for x in prod_st_before["hud"]],))
    say("跑前 idle=%sms 可见 HUD=%d" % (idle_ms(), len(hud_visible())))
    report = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "cases": {}, "pre": {}}
    report["pre"]["prod_state"] = prod_st_before
    report["pre"]["state_dir"] = STATE_DIR

    # 2026-12-13（fix-2 / review-2 m5）：跑前**只**清测试账本上的残留，不杀生产常驻。
    if not keep:
        killed = kill_test_hud()
        report["pre"]["killed"] = killed
        if killed:
            say("跑前清掉测试账本残留进程：%r" % killed)
    assert os.path.exists(HUD), "目标文件不存在：%s" % HUD
    base_frames = visible_frames()
    if base_frames:
        say("跑前屏上已有 %d 个可见框（生产常驻画的，基线里排除）" % len(base_frames))

    rc_all = 0
    for name, fn in CASES:
        if only and name.split("_")[0] not in only:
            continue
        say("=== %s 开始 ===" % name)
        t0 = time.time()
        try:
            fp = fn()
            if isinstance(fp, dict) and fp.get("skipped"):
                report["cases"][name] = {"status": "skipped", "seconds": round(time.time() - t0, 2),
                                         **fp}
                say("=== %s SKIP %s ===" % (name, fp.get("why")))
            else:
                report["cases"][name] = {"status": "pass", "seconds": round(time.time() - t0, 2),
                                         "facts": fp}
                say("=== %s PASS %.2fs ===" % (name, time.time() - t0))
        except Exception as e:
            rc_all = 1
            report["cases"][name] = {"status": "fail", "seconds": round(time.time() - t0, 2),
                                     "err": "%s: %s" % (type(e).__name__, e),
                                     "tb": traceback.format_exc()[-1500:]}
            say("=== %s FAIL %.2fs %s: %s ===" % (name, time.time() - t0, type(e).__name__, e))
        finally:
            cleanup()
            reset_relaunch("keep-%s" % name)
            if visible_frames() - base_frames:
                kill_test_hud()
                time.sleep(0.3)
            report["cases"][name]["visible_after"] = len(visible_frames() - base_frames)

    left = visible_frames() - base_frames
    report["post"] = {"visible_hud": len(left), "idle_ms": idle_ms(),
                      "hud_procs": hud_procs(scope="all"), "tail": hudlog_tail(3000)}
    if left:
        rc_all = 1
        say("收尾仍有本次测试起的可见框：%r" % (left,))
    # m7 收口：跑完整轮，生产事件流的行数与 sha256 必须和跑前一模一样
    prod_after = ev_fingerprint()
    untouched = (prod_before["lines"] == prod_after["lines"]
                 and prod_before["sha256"] == prod_after["sha256"])
    report["post"]["prod_ev_before"] = prod_before
    report["post"]["prod_ev_after"] = prod_after
    report["post"]["prod_ev_untouched"] = untouched
    report["post"]["test_ev"] = ev_fingerprint(EV_TEST)
    say("生产事件流 after  lines=%d sha256=%s untouched=%s"
        % (prod_after["lines"], prod_after["sha256"][:16], untouched))
    assert untouched, "测试动了生产事件流：before=%r after=%r" % (prod_before, prod_after)

    # m5 收口：生产那三本账一个字节都不许动，生产常驻也不许被碰
    prod_st_after = prod_state()
    report["post"]["prod_state"] = prod_st_after
    moved = []
    for k in ("relaunch_json", "relaunch_log", "ensure_log"):
        b, a = prod_st_before[k], prod_st_after[k]
        if (b.get("exists"), b.get("sha256"), b.get("bytes")) != \
           (a.get("exists"), a.get("sha256"), a.get("bytes")):
            moved.append({k: [b, a]})
    pids_b, pids_a = (sorted(x["pid"] for x in prod_st_before["hud"]),
                      sorted(x["pid"] for x in prod_st_after["hud"]))
    report["post"]["prod_files_untouched"] = (not moved)
    report["post"]["prod_hud_pids"] = [pids_b, pids_a]
    say("生产 hud 账本 untouched=%s ｜ 生产常驻 pid before=%r after=%r"
        % (not moved, pids_b, pids_a))
    assert not moved, "测试动了生产 hud 重拉账本/流水账：%r" % (moved,)
    assert pids_b == pids_a, "生产常驻被动了：before=%r after=%r" % (pids_b, pids_a)
    report["ok"] = (rc_all == 0)
    report["log"] = LOG
    path = os.path.join(OUT, "测试_常驻-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    say("结果 JSON：%s" % path)
    for name, c in report["cases"].items():
        say("%-14s %-7s %5.1fs" % (name, c["status"], c["seconds"]))
    return rc_all


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
