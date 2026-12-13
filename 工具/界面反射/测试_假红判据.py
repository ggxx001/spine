# -*- coding: utf-8 -*-
"""假红判据探针（节点 ce08bb6d，2026-12-11）。

四条「做对了却被判红」的现场，各一组正向 + 反向用例：
  1. type 追加误判：真实靶窗追加成功 + 判据层「前文本读错控件」的假红。
     2026-12-11（review-2 m3）补一条真反例：前文本包含在终值里（旧口径必绿）、
     但输入框原值已被顶掉 → 新判据必须红。没有这条，正向那条对追加判据没有推翻力。
  2. dbl 等待窗：0.25s 不改、600ms 才改的靶窗；反向靶窗永不改。
  3. click 落点归属：真 Chrome_RenderWidgetHostHWND 子窗；反向用别的 pid。
  4. key --window <纯数字 hwnd>：真实按键落进靶窗 Edit；反向用别的进程 hwnd 判前台。

用法：
    python 测试_假红判据.py --expect old   # 改前：四条正向应全红（反向也应红）
    python 测试_假红判据.py --expect new   # 改后：正向全绿、反向仍红

2026-12-11（review-2 m2）：回归.py 已经把这个文件显式登记进采集清单（它名字不带
`_测试_…2026`），末尾也打一行 JSON（`{"ok":…,"passed":…,"failed":…}`）——
进不了日常回归的守护测试等于没写。

2026-12-11（review-2 m8）：不再用「点一下输入框 + 死等 4.5s」。靶窗自己会把焦点留在 EDIT 上，
所以改成 _activate（不注入输入事件）+ 轮询闸门放行；只有闸门真的不放行才等到上限。

只占用自建靶窗与独立 Edge profile；不碰 8811/8812/8814，不重启常驻服务。
try/finally 关窗，退出前核对自建窗口数=0、自建进程数=0。
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
sys.path.insert(0, HERE)

import 判据验收 as YL  # noqa: E402

try:
    import 闸门 as GATE  # noqa: E402  （唯一让位闸；这里只问不放宽）
except Exception:  # 闸门不可用时退回旧行为：脊髓统自己判
    GATE = None

try:
    import 脊髓统 as SP  # noqa: E402
except Exception as _e:  # 改前/改后都应能 import；失败就把原因带进读数
    SP = None
    SP_ERR = "%s: %s" % (type(_e).__name__, _e)

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
TITLE_PREFIX = "脊髓假红靶-"

TARGET_SRC = r'''# -*- coding: utf-8 -*-
import ctypes, json, os, sys, tkinter as tk
from ctypes import wintypes
mode = sys.argv[1]
outf = sys.argv[2]
init = sys.argv[3] if len(sys.argv) > 3 else ""
u = ctypes.windll.user32
try:
    u.SetProcessDPIAware()   # 靶窗与测试同坐标：否则 Tk 的 +900+520 会被 DPI 虚拟化成 1350/780
except Exception:
    pass
root = tk.Tk()
root.title("脊髓假红靶-%d" % os.getpid())
root.geometry("420x260" + ("+900+520" if mode in ("type", "dbl") else "+300+520"))
root.update_idletasks()
root.update()
edit = 0
if mode in ("type", "key"):
    u.GetAncestor.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
    u.SetFocus.argtypes = [wintypes.HWND]
    u.CreateWindowExW.restype = wintypes.HWND
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                  wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                  wintypes.HINSTANCE, wintypes.LPVOID]
    top0 = u.GetAncestor(root.winfo_id(), 2)
    # WS_CHILD|WS_VISIBLE|WS_BORDER = 0x50800000
    edit = int(u.CreateWindowExW(0, "EDIT", init, 0x50800000, 20, 80, 360, 28, top0, 0, 0, 0) or 0)
    def focus_edit(*a):
        if edit:
            u.SetFocus(edit)
    root.bind("<FocusIn>", focus_edit)
    def _keep_focus():
        # 前台切过来之后把焦点留在 EDIT 上（模拟用户点进输入框），每 300ms 一次
        try:
            fg = u.GetForegroundWindow()
            if edit and fg and fg == u.GetAncestor(root.winfo_id(), 2):
                u.SetFocus(edit)
        except Exception:
            pass
        root.after(300, _keep_focus)
    root.after(150, _keep_focus)
else:
    cv = tk.Canvas(root, bg="#c8c8c8", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    cv.create_rectangle(30, 30, 390, 230, fill="#e8e8e8", outline="")
    if mode == "dbl":
        def on_dbl(e):
            # 变化必须落在采样点上：矩形盖住了中心，只改 bg 像素不动，所以连矩形一起删
            root.after(600, lambda: (cv.delete("all"), cv.configure(bg="#2f6fd0")))
        cv.bind("<Double-Button-1>", on_dbl)
root.update_idletasks()
root.update()
top = u.GetAncestor(root.winfo_id(), 2)
rect = wintypes.RECT()
u.GetWindowRect(top, ctypes.byref(rect))
json.dump({"pid": os.getpid(), "top": int(top), "edit": int(edit),
           "rect": [rect.left, rect.top, rect.right, rect.bottom]},
          open(outf, "w"))
root.mainloop()
'''


def _dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            u32.SetProcessDPIAware()
        except Exception:
            pass


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def _last_json(text):
    """回执 → dict；抓不到 **保持 {}**（本文件多处 `d.get(...)` 直接吃返回值）。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    """
    r = _解析回执(text, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else {}


def run_spine(args, timeout=90):
    p = subprocess.run([sys.executable, SPINE] + [str(x) for x in args],
                       cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, _last_json(p.stdout + "\n" + p.stderr), (p.stdout or "") + (p.stderr or "")


def _title(h):
    n = u32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(h, b, n + 1)
    return b.value


def _cls(h):
    b = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(h, b, 256)
    return b.value


def _pid(h):
    p = wintypes.DWORD()
    u32.GetWindowThreadProcessId(wintypes.HWND(h), ctypes.byref(p))
    return int(p.value)


def _rect(h):
    r = wintypes.RECT()
    u32.GetWindowRect(wintypes.HWND(h), ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def _windows(pid=None, prefix=None):
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _l):
        try:
            if not u32.IsWindowVisible(h):
                return True
            t = _title(h)
            if pid is not None and _pid(h) != int(pid):
                return True
            if prefix is not None and not t.startswith(prefix):
                return True
            out.append({"hwnd": int(h), "pid": _pid(h), "title": t, "rect": _rect(h)})
        except Exception:
            pass
        return True

    u32.EnumWindows(cb, 0)
    return out


def _wait(pred, timeout=15, interval=0.1):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(interval)
    return None


def _activate(hwnd, edit=0):
    """把自建靶窗切到前台（测试夹具的职责：模拟「用户已经把窗口摆在前面」）。

    当前会话的前台属于 DSH，直接 SetForegroundWindow 会被前台锁拒绝；
    标准解法：把当前线程和前台线程、目标线程的输入队列接在一起再置前。
    焦点这一步不用 Alt 键、也不用 SetFocus：Alt 会让 UIA 的全局焦点误报成 DSH 菜单，
    SetFocus 只是改输入队列记录；真实点一下输入框才等于用户动作。
    """
    try:
        fg = u32.GetForegroundWindow()
        cur = k32.GetCurrentThreadId()
        tf = u32.GetWindowThreadProcessId(fg, None)
        tt = u32.GetWindowThreadProcessId(hwnd, None)
        if tf:
            u32.AttachThreadInput(cur, tf, True)
        u32.AttachThreadInput(cur, tt, True)
        u32.ShowWindow(hwnd, 9)
        u32.BringWindowToTop(hwnd)
        u32.SetForegroundWindow(hwnd)
        time.sleep(0.2)
        u32.AttachThreadInput(cur, tt, False)
        if tf:
            u32.AttachThreadInput(cur, tf, False)
        if edit:
            r = wintypes.RECT()
            u32.GetWindowRect(wintypes.HWND(edit), ctypes.byref(r))
            u32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)
            u32.mouse_event(2, 0, 0, 0, 0)   # LEFTDOWN
            u32.mouse_event(4, 0, 0, 0, 0)   # LEFTUP
            time.sleep(0.2)
        return u32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _fore(hwnd, tries=3):
    """切前台；失败重试几次。2026-12-11（review-2 m8）：不再点输入框——点一次就刷新系统的
    「最后输入时间」，让位闸要多等 4 秒，而靶窗自己每 300ms 把焦点放回 EDIT（_keep_focus）。"""
    for _ in range(tries):
        if _activate(hwnd):
            return True
        time.sleep(0.2)
    return False


def _wait_gate(max_s=4.6):
    """等让位闸放行（review-2 m8）：轮询替代死等 4.5s。

    闸门.check() 就是脊髓统 _yield_gate 用的同一个判据（同目录、同一份 perm/idle/mine），
    已经在放行就立刻走；不放行最多等 max_s——只快不松。
    """
    if GATE is None:
        return True
    end = time.time() + max_s
    while time.time() < end:
        try:
            rc, _why = GATE.check()
        except Exception:
            return True
        if rc == 0:
            return True
        time.sleep(0.15)
    return False


def _read_edit(hwnd):
    n = int(u32.SendMessageW(wintypes.HWND(hwnd), 0x000E, 0, 0))
    b = ctypes.create_unicode_buffer(n + 1)
    u32.SendMessageW(wintypes.HWND(hwnd), 0x000D, n + 1, b)
    return b.value


class Target:
    def __init__(self, mode, init=""):
        self.mode = mode
        self.dir = tempfile.mkdtemp(prefix="spine-fake-red-")
        self.script = os.path.join(self.dir, "target.py")
        with open(self.script, "w", encoding="utf-8") as f:
            f.write(TARGET_SRC)
        self.out = os.path.join(self.dir, "target.json")
        self.proc = subprocess.Popen([sys.executable, self.script, mode, self.out, init],
                                     cwd=self.dir, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        info = _wait(lambda: self._info(), timeout=12)
        if not info:
            raise RuntimeError("靶窗没起来（mode=%s）" % mode)
        self.info = info
        self.top = int(info["top"])
        self.edit = int(info.get("edit") or 0)
        _wait(lambda: u32.IsWindowVisible(self.top), timeout=5)

    def _info(self):
        try:
            with open(self.out, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    @property
    def rect(self):
        return _rect(self.top)

    def center(self):
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def close(self):
        try:
            u32.PostMessageW(wintypes.HWND(self.top), 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
        try:
            self.proc.wait(timeout=4)
        except Exception:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                                   capture_output=True)
                except Exception:
                    pass
        self.alive = self.proc.poll() is None
        shutil.rmtree(self.dir, ignore_errors=True)


class EdgeChild:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="spine-edge-profile-")
        html = os.path.join(self.dir, "anim.html")
        with open(html, "w", encoding="utf-8") as f:
            f.write("""<!doctype html><meta charset=utf-8>
<style>html,body{margin:0;height:100%}#a{height:100%;background:#e11;
animation:p 1s infinite}@keyframes p{0%{background:#e11}50%{background:#1e1}
100%{background:#e11}}</style><div id=a></div>""")
        edge = shutil.which("msedge") or r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        self.proc = subprocess.Popen([
            edge, "--user-data-dir=" + os.path.join(self.dir, "profile"),
            "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--app=file:///" + html.replace("\\", "/"),
            "--window-size=420,300", "--window-position=80,80",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wins = _wait(lambda: _windows(pid=self.proc.pid) or None, timeout=20)
        if not wins:
            raise RuntimeError("Edge 没起来")
        wins.sort(key=lambda w: -((w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1])))
        self.top = wins[0]["hwnd"]
        self.render = _wait(self._find_render, timeout=15)
        if not self.render:
            raise RuntimeError("没找到 Chrome_RenderWidgetHostHWND")

    def _find_render(self):
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(h, _l):
            if _cls(h) == "Chrome_RenderWidgetHostHWND":
                found.append(int(h))
                return False
            return True

        u32.EnumChildWindows(wintypes.HWND(self.top), cb, 0)
        return found[0] if found else 0

    def point(self):
        r = wintypes.RECT()
        u32.GetClientRect(wintypes.HWND(self.render), ctypes.byref(r))
        pt = wintypes.POINT((r.right - r.left) // 2, (r.bottom - r.top) // 2)
        u32.ClientToScreen(wintypes.HWND(self.render), ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def close(self):
        try:
            u32.PostMessageW(wintypes.HWND(self.top), 0x0010, 0, 0)
        except Exception:
            pass
        try:
            self.proc.wait(timeout=6)
        except Exception:
            try:
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                               capture_output=True, timeout=10)
            except Exception:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


def _append_check(checks):
    for c in checks or []:
        n = str(c.get("判据") or "")
        if n.startswith("追加原值（") or n.startswith("追加模式没顶掉原文"):
            return c
    return None


def case_type(t):
    if not _fore(t.top):
        return False, {"error": "靶窗切不到前台（_activate 失败）"}
    # 让位闸：不再用鼠标点输入框（点一下＝注入输入，闸门要重新等 4 秒），靶窗自己把焦点留在 EDIT
    _wait_gate()
    rc, out, raw = run_spine(["type", "--window", str(t.top), "--text", "新字"])
    final = _read_edit(t.edit)
    c = _append_check((out.get("验收") or {}).get("checks"))
    end_ok = bool(rc == 0 and out.get("ok") and final.endswith("原值新字")
                  and c is not None and c.get("绿") is True)
    # 判据层：前文本来自别的控件（1 字 "A"），输入框真实原值为空 → 旧代码假红
    checks = YL.验打字({"ok": True}, 输入="BCDEFGHIJKLMNOPQ", 前文本="A",
                       后文本="BCDEFGHIJKLMNOPQ", 追加原值="", 替换=False)
    c2 = _append_check(checks)
    synth_ok = bool(c2 is not None and c2.get("绿") is True)
    return end_ok and synth_ok, {"rc": rc, "ok": out.get("ok"), "final": final,
                                 "append_check": c, "synthetic": c2,
                                 "raw_tail": raw[-300:]}


def case_type_neg():
    checks = YL.验打字({"ok": True}, 输入="新字", 前文本="",
                       后文本="别的", 追加原值="原值", 替换=False)
    c = _append_check(checks)
    red = not (c is not None and c.get("绿") is True)
    return ("red" if red else "green"), {"append_check": c}


def case_type_torn():
    """review-2 m3：给「原值没被顶掉」这条判据一个独立反例。

    构造：前文本 "A" 包含在终值 "ABCDE" 里（旧口径只比前文本 → 必绿），
    但输入框原值 "X" 已经不在终值里（原文被顶掉）——新判据必须判红。
    少了这条，正向那条绿只能证明「没判错」，证不了这条判据还拦得住事。
    """
    checks = YL.验打字({"ok": True}, 输入="BCDE", 前文本="A",
                       后文本="ABCDE", 追加原值="X", 替换=False)
    c = _append_check(checks)
    red = not (c is not None and c.get("绿") is True)
    return ("red" if red else "green"), {"append_check": c,
                                         "old_rule_would_be": "green（前文本 A 在 ABCDE 里）"}


def case_dbl(t, wait_ms):
    x, y = t.center()
    _activate(t.top)
    rc, out, raw = run_spine(["dbl", "--x", str(x), "--y", str(y), "--window", str(t.top),
                              "--wait-effect-ms", str(wait_ms),
                              "--allow-now", "--reason", "假红判据自测"])
    return bool(rc == 0 and out.get("ok")), {"rc": rc, "ok": out.get("ok"),
                                             "wait_effect_ms": out.get("wait_effect_ms"),
                                             "pixel_changed": out.get("pixel_changed"),
                                             "raw_tail": raw[-300:]}


def case_click(edge):
    if SP is None:
        return "red", {"error": "脊髓统 import 失败: " + SP_ERR}
    fn = getattr(SP, "_hit_belongs_to_target", None)
    if fn is None:
        return "red", {"error": "_hit_belongs_to_target 不存在"}
    x, y = edge.point()
    top = None
    for w in SP._z_windows():
        if w["l"] <= x < w["r"] and w["t"] <= y < w["b"]:
            top = w
            break
    hit, trunc = SP._deepest_at((top or {}).get("hwnd") or edge.top, x, y, {})
    ok = bool(hit and not trunc and fn(hit, edge.render))
    # 不变量：--window 给纯数字 hwnd 时，子窗也算归属（按 pid/祖先链判，不要求标题相等）
    num_ok = bool(SP.hwnd_is_target((hit or {}).get("hwnd") or edge.top, str(edge.top)))
    return ("green" if ok and num_ok else "red"), {"hit": hit, "trunc": trunc,
                                                   "render": edge.render, "point": [x, y],
                                                   "numeric_hwnd_ok": num_ok}


def case_click_neg(edge):
    if SP is None:
        return "red", {"error": "脊髓统 import 失败（缺判据=按红处理）"}
    fn = getattr(SP, "_hit_belongs_to_target", None)
    if fn is None:
        return "red", {"error": "_hit_belongs_to_target 不存在（缺判据=按红处理）"}
    # 2026-12-11（review-1 m1）：反向用例必须用**真异进程窗口**。原来用
    # {"pid": os.getpid(), "hwnd": 1} 这种假 dict——hwnd=1 不是窗口，能红只是因为
    # 「假 pid 恰好等于当前进程」，判据真坏也照样红，等于没测。现在起一个真 Tk 靶窗
    #（另一个进程），用它的真 hwnd/真 pid 构 hit：必须判「不属于 Edge」；再做两条正控制：
    # Edge 自己的 hwnd 仍算归属、同 pid 假 dict 不再被认（堵掉按 dict 里的 pid 认亲的洞）。
    foreign = None
    try:
        foreign = Target("static")
        fh = int(foreign.top)
        hit = {"hwnd": fh, "root": fh, "pid": SP._hwnd_pid(fh), "cls": "ForeignTk"}
        ok = bool(fn(hit, edge.render))
        own = bool(fn({"hwnd": int(edge.render), "root": int(edge.render),
                       "pid": SP._hwnd_pid(int(edge.render))}, edge.render))
        fake = bool(fn({"pid": os.getpid(), "root": 0, "hwnd": 1, "cls": "FakeForeign"},
                       edge.render))
        return ("red" if (not ok and own and not fake) else "green"), {
            "foreign_hwnd": fh, "foreign_pid": hit["pid"], "foreign_accepted": ok,
            "own_accepted": own, "fake_dict_accepted": fake}
    except Exception as e:
        return "green", {"error": "%s: %s" % (type(e).__name__, str(e)[:120])}
    finally:
        if foreign is not None:
            try:
                foreign.close()
            except Exception:
                pass


def case_key(t):
    if not _fore(t.top):
        return False, {"error": "靶窗切不到前台（_activate 失败）"}
    _wait_gate()   # 同 type：不再点输入框，只等闸门真的放行
    before = _read_edit(t.edit)
    rc, out, raw = run_spine(["key", "--window", str(t.top), "--keys", "a"])
    final = _read_edit(t.edit)
    # review-2 m4：原来只证到「没被拒 + 焦点是输入框」。这里补一条真落字读数：
    # 能读到正文增量就必须含 "a"（读到却不对＝判红）；读不到增量就明写「已知未解决」，
    # 不拿「不锁正文」含糊过去。
    landed = None
    _delta = final[len(before):] if final.startswith(before) else final
    if _delta:
        landed = ("a" in _delta)
    ok = bool(rc == 0 and out.get("ok") and out.get("focus_editable") is True
              and str(out.get("focus_before") or "").startswith("Edit"))
    if landed is False:
        ok = False
    return ok, {"rc": rc, "ok": out.get("ok"), "sent": out.get("sent"),
                "focus_before": out.get("focus_before"),
                "focus_editable": out.get("focus_editable"),
                "edit_before": before, "final": final, "landed": landed,
                "known_gap": (None if landed is not None else
                              "中文 IME 把 SendKeys 的单字母吃进拼音缓冲、Edit 正文不落字；"
                              "本次只证到「未拒 + 焦点在 Edit」，真落字未验"),
                "raw_tail": raw[-300:]}


def case_key_neg(edge):
    if SP is None:
        return "red", {"error": "脊髓统 import 失败（缺判据=按红处理）"}
    got = SP.fg_is_target(str(edge.top))
    return ("red" if not got else "green"), {"fg_is_target_foreign": got, "edge_top": edge.top}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--expect", choices=("old", "new"), default="new")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    _dpi()
    made = []
    edge = None
    rows = []
    try:
        t_type = Target("type", "原值")
        made.append(t_type)
        t_dbl = Target("dbl")
        made.append(t_dbl)
        t_static = Target("static")
        made.append(t_static)
        t_key = Target("key", "")
        made.append(t_key)
        try:
            edge = EdgeChild()
        except Exception as e:
            print("[warn] Edge 子窗不可用：%s" % e)

        def add(name, want, observed, detail):
            rows.append({"case": name, "want": want, "observed": observed,
                         "pass": want == observed, "detail": detail})

        pos_want = "green" if a.expect == "new" else "red"
        neg_want = "red"
        ok, det = case_type(t_type)
        add("type 追加（正向）", pos_want, "green" if ok else "red", det)
        obs, det = case_type_neg()
        add("type 追加（反向）", neg_want, obs, det)
        obs, det = case_type_torn()
        add("type 追加（反向-原值被顶掉）", neg_want, obs, det)

        ok, det = case_dbl(t_dbl, 3000)
        add("dbl 等待窗（正向）", pos_want, "green" if ok else "red", det)
        ok, det = case_dbl(t_static, 400)
        add("dbl 等待窗（反向）", neg_want, "green" if ok else "red", det)

        # 新增逻辑只锁不变量：钳位端点/默认值，不锁文案、不锁耗时
        def case_clamp():
            if SP is None or not hasattr(SP, "_wait_effect_ms"):
                return "red", {"error": "_wait_effect_ms 不存在（缺判据=按红处理）"}
            got = [SP._wait_effect_ms(v)[0] for v in (None, 50, 200, 3000, 15000, 99999)]
            want = [3000, 200, 200, 3000, 15000, 15000]
            notes = [bool(SP._wait_effect_ms(v)[1]) for v in (50, 99999)]
            ok = got == want and all(notes)
            return ("green" if ok else "red"), {"got": got, "want": want, "notes": notes}
        obs, det = case_clamp()
        add("wait-effect 钳位（正向）", pos_want, obs, det)

        if edge:
            obs, det = case_click(edge)
            add("click 子窗归属（正向）", pos_want, obs, det)
            obs, det = case_click_neg(edge)
            add("click 子窗归属（反向）", neg_want, obs, det)
        else:
            rows.append({"case": "click 子窗归属", "want": "-", "observed": "skip",
                         "pass": False, "detail": {"error": "Edge 不可用"}})

        ok, det = case_key(t_key)
        add("key --window hwnd（正向）", pos_want, "green" if ok else "red", det)
        if edge:
            obs, det = case_key_neg(edge)
        else:
            obs, det = "red", {"error": "Edge 不可用（缺对照=按红处理）"}
        add("key --window hwnd（反向）", neg_want, obs, det)
    finally:
        for t in made:
            try:
                t.close()
            except Exception:
                pass
        if edge:
            try:
                edge.close()
            except Exception:
                pass
        # 等进程真的退出（关窗到进程消失有几十毫秒到几百毫秒的差）；还不退就强杀再等。
        _procs = [t.proc for t in made] + ([edge.proc] if edge else [])
        for _ in range(40):
            if all(p.poll() is not None for p in _procs):
                break
            time.sleep(0.1)
        for p in _procs:
            if p.poll() is None:
                try:
                    p.kill()
                except Exception:
                    pass
        for p in _procs:
            try:
                p.wait(timeout=3)
            except Exception:
                pass
        time.sleep(0.5)
        left_w = _windows(prefix=TITLE_PREFIX)
        left_p = [t.proc.pid for t in made if t.proc.poll() is None]
        if edge and edge.proc.poll() is None:
            left_p.append(edge.proc.pid)
        print("\n清理核对：自建靶窗剩 %d 个；自建进程剩 %d 个" % (len(left_w), len(left_p)))
        for r in rows:
            print("%-4s %-26s 期望=%-5s 实测=%-5s %s" % (
                "PASS" if r["pass"] else "FAIL", r["case"], r["want"], r["observed"],
                json.dumps(r["detail"], ensure_ascii=False)[:220]))
        payload = {"expect": a.expect, "rows": rows,
                   "left_windows": left_w, "left_pids": left_p,
                   "spine_import": SP is not None}
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        bad = [r for r in rows if not r["pass"]]
        print("结果：%d/%d 符合预期%s" % (len(rows) - len(bad), len(rows),
                                         "；清理未归零" if (left_w or left_p) else "；清理归零"))
        for r in rows:
            if isinstance(r.get("detail"), dict) and r["detail"].get("known_gap"):
                print("[已知未解决] %s：%s" % (r["case"], r["detail"]["known_gap"]))
        # 2026-12-11（review-2 m2）：回归.py 靠这一行判 PASS/FAIL，也靠它读计数。
        # 形状必须是回归认的那两种之一（`{"pass":N,"total":M,"fails":[…]}` 计数型 / `{"pass":bool}`）。
        # fix-2 实测：只给 passed/failed 时回归认不出形状 → 10/10 全对仍被判 FAIL，所以这里显式给
        # pass / fails；passed/failed 留着给人看，不影响判定。
        print(json.dumps({
            "ok": not bad and not left_w and not left_p,
            "pass": len(rows) - len(bad),
            "fails": [{"case": r["case"], "want": r["want"], "observed": r["observed"],
                       "detail": r.get("detail")} for r in bad],
            "expect": a.expect, "total": len(rows),
            "passed": len(rows) - len(bad), "failed": len(bad),
            "left_windows": len(left_w), "left_pids": len(left_p),
            "known_gaps": [r["case"] for r in rows
                           if isinstance(r.get("detail"), dict) and r["detail"].get("known_gap")],
            "cases": [{"name": r["case"], "want": r["want"], "observed": r["observed"],
                       "pass": r["pass"]} for r in rows],
        }, ensure_ascii=False))
        sys.exit(0 if not bad and not left_w and not left_p else 1)


if __name__ == "__main__":
    main()
