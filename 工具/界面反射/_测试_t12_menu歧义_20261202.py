# -*- coding: utf-8 -*-
"""t12 ① 验证：菜单同前缀多项 → ambiguous_item（不发键）；带括号照旧可用。
自建记事本靶窗（不碰她的窗口），往正文塞文字让「查找」不是灰的。
"""
import ctypes, json, subprocess, sys, time
from ctypes import wintypes

u = ctypes.windll.user32
u.SetProcessDpiAwareness = None
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
SPINE = HERE + r"\脊髓统.py"


def find_wins(sub):
    out = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(h, l):
        if not u.IsWindowVisible(h):
            return True
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        if sub in b.value:
            out.append((h, b.value))
        return True

    u.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
    u.EnumWindows(WNDENUMPROC(_cb), 0)
    return out


def edit_child(h):
    res = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hh, l):
        cb = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hh, cb, 64)
        if cb.value in ("Edit", "RichEditD2DPT"):
            res.append(hh)
        return True

    u.EnumChildWindows.argtypes = (wintypes.HWND, WNDENUMPROC, wintypes.LPARAM)
    u.EnumChildWindows(h, WNDENUMPROC(_cb), 0)
    return res[0] if res else 0


def run(args, tag):
    p = subprocess.run([sys.executable, "-X", "utf8", SPINE] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=HERE)
    try:
        d = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        d = {"_raw": p.stdout[-600:], "_err": p.stderr[-300:]}
    keep = {k: d.get(k) for k in ("ok", "state", "effect_state", "reason", "keys_sent",
                                  "keys_confirmed", "keys_unverified", "why", "items",
                                  "candidates", "match_by", "example_item", "item_found",
                                  "effect")}
    print("=== %s" % tag)
    print(json.dumps(keep, ensure_ascii=False)[:1400])
    return d


sp = subprocess.Popen([r"C:\WINDOWS\system32\notepad.exe"])
time.sleep(1.6)
wins = find_wins("记事本")
if not wins:
    print("没有记事本窗口"); sys.exit(1)
h, t = wins[-1]
u.ShowWindow(h, 9)
u.SetForegroundWindow(h)
time.sleep(0.6)
e = edit_child(h)
for ch in "t12 hello":
    u.SendMessageW(e, 0x0102, ord(ch), 0)  # WM_CHAR
time.sleep(0.4)
print("靶窗 hwnd=%s title=%s edit=%s" % (h, t, e))

run(["menu", "--window", t, "--path", "编辑(E)/查找"], "改后 ①A 不带括号「查找」（应 ambiguous_item）")
run(["menu", "--window", t, "--path", "编辑(E)/查"], "改后 ①B 单字「查」（应 ambiguous_item）")
run(["menu", "--window", t, "--path", "编辑(E)/查找(f)"], "改后 ①C 带括号「查找(f)」（应 confirmed）")
