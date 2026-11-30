"""_验收_CDP归属.py —— 可复跑：CDP 端口必须属于目标窗口自己的进程，不许串到别家浏览器。

验的是 2026-11-22 剪辑线报的 bug：前台是豆包（Electron，class 同样是 Chrome_WidgetWin_1），
脊髓却连着 9222（Edge）的页面，把 member.bilibili.com 当成「当前窗口」。

判据（从进程/端口事实出发，不信被测代码自报的 route 字符串）：
 A. 端口归属查得对：9222 的 owner 是浏览器 exe；9230 的 owner 是 DSH 自己的 exe
 B. 豆包窗口的 pid 不是 9222 的 owner；window_cdp_info(豆包) 的 usable 为空
 C. CLI `--info --window 豆包`：route=cdp、usable=[]、回执里没有 bilibili
 D. CLI `--window 豆包 "看 大肥鱼"`：ok=false、why=route_is_cdp_no_port、没有 page.url
 E. （Edge 开着时）CLI `--window <Edge 标题>`：usable=[9222] —— 正常的路没被一起堵死

用法：
  py -3.11 _验收_CDP归属.py                # 只读：不抢前台、不点东西
  py -3.11 _验收_CDP归属.py --foreground    # 把豆包切到前台再验一遍（抢焦点约 1 秒；
                                            # 她不在用电脑时跑，脚本会先查 60 秒空闲，不空闲就跳过）

退出码：0=全过 / 1=有失败 / 2=有跳过（和 验收清单.py 一个口径）
"""
import ctypes, importlib.util, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ENTRY = os.path.join(HERE, "脊髓.py")
SPEC = importlib.util.spec_from_file_location("spine", ENTRY)
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)

u = ctypes.windll.user32
u.GetForegroundWindow.restype = ctypes.c_void_p
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def windows():
    """可见顶层窗口：[(hwnd, title, class, pid)]"""
    rows = []

    def cb(h, _l):
        n = ctypes.create_unicode_buffer(300)
        u.GetWindowTextW(ctypes.c_void_p(h), n, 300)
        c = ctypes.create_unicode_buffer(200)
        u.GetClassNameW(ctypes.c_void_p(h), c, 200)
        if u.IsWindowVisible(ctypes.c_void_p(h)) and n.value:
            rows.append((int(h), n.value, c.value, m.hwnd_pid(int(h))))
        return True

    u.EnumWindows(WNDENUMPROC(cb), 0)
    return rows


def cli(*args):
    p = subprocess.run([sys.executable, ENTRY, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    try:
        return json.loads(p.stdout), p.returncode, p.stdout or ""
    except Exception:
        return {"_raw": (p.stdout or "")[:300]}, p.returncode, p.stdout or ""


def idle_ms():
    class _LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("dwTime", ctypes.c_ulong)]
    li = _LII()
    li.cbSize = ctypes.sizeof(_LII)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return int(ctypes.windll.kernel32.GetTickCount()) - int(li.dwTime)


def activate(hwnd):
    """把窗口切到前台（AttachThreadInput 绕过前台锁）。返回是否成功。"""
    try:
        fg = u.GetForegroundWindow()
        if fg == hwnd:
            return True
        t_fg = u.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)
        t_me = ctypes.windll.kernel32.GetCurrentThreadId()
        u.AttachThreadInput(t_me, t_fg, True)
        u.ShowWindow(ctypes.c_void_p(hwnd), 9)      # SW_RESTORE
        u.SetForegroundWindow(ctypes.c_void_p(hwnd))
        u.AttachThreadInput(t_me, t_fg, False)
        time.sleep(0.3)
        return u.GetForegroundWindow() == hwnd
    except Exception:
        return False


checks = []      # (name, status, evidence)  status: pass / fail / skip


def check(name, cond, evidence, skip=False):
    checks.append((name, "skip" if skip else ("pass" if cond else "fail"), evidence))


wins = windows()
doubao = next((w for w in wins if w[1].strip() == "豆包" and "Chrome_WidgetWin" in w[2]), None)
owners = m.listen_owners([9222, 9230, 9333, 9229])

# A 端口归属
o9222 = owners.get(9222)
o9230 = owners.get(9230)
check("9222 的占用者查到了，且是浏览器进程", bool(o9222) and (m.pid_exe(o9222) or "").lower().endswith(".exe"),
      "9222 -> pid=%s exe=%s" % (o9222, m.pid_exe(o9222) if o9222 else ""))
check("9230 的占用者是 DSH 自己", bool(o9230) and "dsh" in (m.pid_exe(o9230) or "").lower(),
      "9230 -> pid=%s exe=%s" % (o9230, m.pid_exe(o9230) if o9230 else ""))

# B 豆包窗口的 pid 对不上 9222
if doubao:
    hwnd, title, cls, pid = doubao
    info = m.window_cdp_info(type("W", (), {"NativeWindowHandle": hwnd, "Name": title,
                                            "ClassName": cls, "_raw": False})())
    check("豆包窗口的 pid 和 9222 的 owner 不是同一个", pid != o9222, "豆包 pid=%s / 9222 owner=%s" % (pid, o9222))
    check("豆包窗口的可用端口为空", info.get("usable") == [],
          "usable=%s note=%s" % (info.get("usable"), str(info.get("note"))[:90]))
else:
    check("找到豆包窗口", False, "没找到标题为「豆包」的可见 Chromium 窗口", skip=True)

# C/D 豆包 CLI
if doubao:
    j, rc, raw = cli("--info", "--window", "豆包")
    check("CLI --info --window 豆包：route=cdp、usable=[]、无 bilibili",
          j.get("route") == "cdp" and (j.get("cdp") or {}).get("usable") == []
          and "bilibili" not in raw.lower(),
          "route=%s usable=%s window=%s" % (j.get("route"), (j.get("cdp") or {}).get("usable"), j.get("window")))
    j2, rc2, raw2 = cli("看 大肥鱼", "--window", "豆包")
    check("CLI 看 大肥鱼 --window 豆包：明说没调试端口，不串页面",
          j2.get("ok") is False and j2.get("why") == "route_is_cdp_no_port"
          and "page" not in j2 and "bilibili" not in raw2.lower(),
          "ok=%s why=%s note=%s" % (j2.get("ok"), j2.get("why"), str(j2.get("note"))[:80]))

# E Edge 窗口仍走 9222（同 pid 可能有好几个窗口，取 UIA 真能找到的那个）
edge_hit = None
for w in [x for x in wins if "Chrome_WidgetWin" in x[2] and x[3] == o9222][:3]:
    j3, rc3, raw3 = cli("--info", "--window", w[1][:18])
    if j3.get("ok"):
        edge_hit = (w, j3)
        break
if edge_hit:
    w, j3 = edge_hit
    check("Edge 窗口仍判 cdp 且用 9222", j3.get("route") == "cdp" and (j3.get("cdp") or {}).get("usable") == [9222],
          "window=%s usable=%s" % (j3.get("window"), (j3.get("cdp") or {}).get("usable")))
    # 2026-11-22 补：--info 只证明路由好看，必须让 CDP 执行路真的拿到端口。
    # 这条是抓「detail 里键名从 ports 改成 usable、执行处还在读 ports」那种改一半的 bug。
    j4, rc4, raw4 = cli("看 标题", "--window", w[1][:18])
    check("CDP 执行路真用上了端口（不只看 --info）",
          bool(j4.get("page")) and j4.get("why") != "route_is_cdp_no_port",
          "ok=%s page=%s why=%s" % (j4.get("ok"), (j4.get("page") or {}).get("url"), j4.get("why")))
else:
    check("找到 9222 对应的浏览器窗口", False, "pid=%s 的 Chromium 窗口 UIA 都找不到" % o9222, skip=True)

# F 可选：真前台
if "--foreground" in sys.argv:
    if not doubao:
        check("真前台：豆包当前台", False, "没有豆包窗口", skip=True)
    else:
        wait = idle_ms()
        if wait < 60000:
            check("真前台：豆包当前台", False, "她 %dms 前还在动键鼠，不抢前台" % wait, skip=True)
        else:
            prev = u.GetForegroundWindow()
            hwnd, title, cls, pid = doubao
            ok_fg = activate(hwnd)
            try:
                if not ok_fg:
                    check("真前台：豆包当前台", False, "系统拒绝切前台", skip=True)
                else:
                    win = m.resolve_foreground()
                    path, why, detail = m.route(win)
                    check("真前台（豆包）：route=cdp 但无可用端口，且不串页面",
                          path == "cdp" and (detail or {}).get("usable") == [],
                          "fg=%s path=%s reason=%s" % (u.GetForegroundWindow(), path, why[:100]))
                    check("真前台（豆包）：回执里没有 bilibili", "bilibili" not in why.lower(), why[:100])
            finally:
                try:
                    if prev:
                        activate(prev)
                except Exception:
                    pass

bad = [c for c in checks if c[1] == "fail"]
skip = [c for c in checks if c[1] == "skip"]
for name, st, ev in checks:
    print(("[PASS] " if st == "pass" else ("[SKIP] " if st == "skip" else "[FAIL] ")) + name + "  —— " + ev)
print("CDP 归属验收：%d 过 / %d 失败 / %d 跳过" % (len(checks) - len(bad) - len(skip), len(bad), len(skip)))
sys.exit(1 if bad else (2 if skip else 0))
