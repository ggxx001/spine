# -*- coding: utf-8 -*-
"""t3 判定实验：菜单项助记键到底是「只高亮」还是「直接调用」。

不看截图。看三样东西：
  1) 屏幕上有没有 #32768 弹层窗口（Win32 菜单）——有=菜单还开着；
  2) 弹层里的 MenuItem 的 IsSelected / HasKeyboardFocus——谁被高亮/选中；
  3) 有没有新窗口冒出来（记事本的「查找」是 #32770，标题 查找）。

用法：
  python _测试_菜单助记_20261201.py dump   --title 记事本
  python _测试_菜单助记_20261201.py probe  --title 记事本 --variant plain|enter|arrow   [--start]
  python _测试_菜单助记_20261201.py start  --title 记事本      # 新开一个空记事本
  python _测试_菜单助记_20261201.py close  --hwnd 12345
"""
import ctypes
import json
import os
import sys
import threading
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

u32 = ctypes.windll.user32
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
u32.EnumWindows.argtypes = (_WNDENUMPROC, wintypes.LPARAM)
u32.EnumWindows.restype = wintypes.BOOL

_KEEP = []  # 回调不许被 GC
_OUT = []


def _on_win(hwnd, _lp):
    hwnd = int(hwnd)
    if not u32.IsWindowVisible(hwnd):
        return True
    n = u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(hwnd, buf, n + 1)
    cls = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(hwnd, cls, 256)
    r = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    _OUT.append({"hwnd": hwnd, "title": buf.value, "cls": cls.value,
                 "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]})
    return True


_ENUM_CB = _WNDENUMPROC(_on_win)


def _enum_windows():
    del _OUT[:]
    u32.EnumWindows(_ENUM_CB, 0)
    return list(_OUT)


def _fg():
    h = u32.GetForegroundWindow()
    for w in _enum_windows():
        if w["hwnd"] == h:
            return w
    return {"hwnd": int(h), "title": "", "cls": "", "rect": [0, 0, 0, 0]}


def _sem():
    import 目标 as T
    return T._sem()


def _states(c):
    """一个 UIA 节点上能读到的状态，读不到就是 None（不是 False）。"""
    d = {}
    for k, getter in (
        ("sel", lambda: c.IsSelected),
        ("focus", lambda: c.HasKeyboardFocus),
        ("expanded", lambda: c.ExpandCollapseState),
    ):
        try:
            v = getter()
            d[k] = None if v is None else (v if isinstance(v, bool) else str(v))
        except Exception:
            d[k] = None
    return d


def _walk(ctrl, depth=0, max_depth=3, cap=200, acc=None):
    acc = acc if acc is not None else []
    if ctrl is None or depth > max_depth or len(acc) >= cap:
        return acc
    try:
        kids = ctrl.GetChildren()
    except Exception:
        kids = []
    for c in kids:
        if len(acc) >= cap:
            break
        try:
            nm = c.Name or ""
        except Exception:
            nm = ""
        try:
            ct = (c.ControlTypeName or "").replace("Control", "")
        except Exception:
            ct = ""
        try:
            cl = c.ClassName or ""
        except Exception:
            cl = ""
        try:
            r = c.BoundingRectangle
            rect = [int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)]
        except Exception:
            rect = [0, 0, 0, 0]
        try:
            off = bool(c.IsOffscreen)
        except Exception:
            off = None
        row = {"n": nm, "t": ct, "c": cl, "r": rect, "off": off, "d": depth}
        if ct in ("MenuItem", "Menu", "MenuBar", "Window", "Edit", "Button"):
            row.update(_states(c))
        acc.append(row)
        if not off:
            _walk(c, depth + 1, max_depth, cap, acc)
    return acc


def snap(title_sub, deep=True):
    """一次快照：前台、弹层、新窗口、目标窗菜单项状态。"""
    t0 = time.time()
    wins = _enum_windows()
    fg = _fg()
    popups = [w for w in wins if w["cls"] == "#32768"]
    dialogs = [w for w in wins if w["cls"] == "#32770" or "查找" in w["title"] or "替换" in w["title"]]
    tgt = [w for w in wins if title_sub.lower() in (w["title"] or "").lower()]
    out = {"at": round(t0, 3), "fg": {"h": fg["hwnd"], "t": fg["title"], "c": fg["cls"]},
           "popups": [{"h": w["hwnd"], "r": w["rect"]} for w in popups],
           "dialogs": [{"h": w["hwnd"], "t": w["title"], "c": w["cls"]} for w in dialogs],
           "target": [{"h": w["hwnd"], "t": w["title"]} for w in tgt]}
    if deep:
        auto = _sem().auto
        nodes = []
        for w in popups[:3]:
            try:
                nodes += _walk(auto.ControlFromHandle(w["hwnd"]), 0, 3, 80)
            except Exception as e:
                nodes.append({"err": "%s: %s" % (type(e).__name__, e)})
        if tgt:
            try:
                nodes += [dict(x, src="win") for x in _walk(auto.ControlFromHandle(tgt[0]["hwnd"]), 0, 4, 120)
                          if x.get("t") in ("MenuItem", "MenuBar")]
            except Exception as e:
                nodes.append({"err_win": "%s: %s" % (type(e).__name__, e)})
        out["nodes"] = nodes
    out["ms"] = int((time.time() - t0) * 1000)
    return out


def _send(keys):
    import 动作_本地 as A
    A.human_key(keys)


def _focus(title_sub):
    wins = [w for w in _enum_windows() if title_sub.lower() in (w["title"] or "").lower()]
    if not wins:
        return None
    h = wins[0]["hwnd"]
    u32.SetForegroundWindow(h)
    time.sleep(0.2)
    return wins[0]


def probe(title_sub, variant="plain", target="查找"):
    win = _focus(title_sub)
    if not win:
        return {"ok": False, "why": "找不到窗口：%s" % title_sub}
    # 先关掉可能挂着的菜单
    _send("{ESC}")
    time.sleep(0.3)
    samples = []
    stop = {"v": False}

    def sampler():
        while not stop["v"]:
            try:
                samples.append(snap(title_sub, deep=True))
            except Exception as e:
                samples.append({"err": "%s: %s" % (type(e).__name__, e), "at": round(time.time(), 3)})
            time.sleep(0.05)

    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    time.sleep(0.35)                      # 先攒一条 baseline
    t_m1 = time.time()
    _send("%e")                           # Alt+E
    time.sleep(0.45)
    t_m2 = time.time()
    if variant == "arrow":
        _send("{DOWN}")                   # 方向键进菜单（对照组）
        time.sleep(0.3)
        _send("{DOWN}")
    elif variant == "hold":
        time.sleep(1.0)                   # 只开菜单，不发项键——用来读菜单项真名
    elif variant == "nav":
        # 手法2：不靠助记键，逐项 DOWN + 读 UIA 焦点，命中目标项再回车
        steps, hit = [], False
        for i in range(16):
            s = snap(title_sub, deep=True)
            foc = [n["n"] for n in s.get("nodes", []) if n.get("t") == "MenuItem" and n.get("focus")]
            steps.append({"i": i, "focus": foc[:2], "popups": len(s.get("popups") or [])})
            if any(target in f for f in foc):
                hit = True
                break
            _send("{DOWN}")
            time.sleep(0.18)
        globals()["_NAV"] = {"target": target, "hit": hit, "steps": steps}
        if hit:
            _send("{ENTER}")
            time.sleep(0.7)
    elif variant == "post":
        # 手法2：绕开发输入法/SendInput，直接给弹层窗口投键
        pops = [w for w in _enum_windows() if w["cls"] == "#32768"]
        post_info = {"popups": pops}
        if pops:
            h = pops[0]["hwnd"]
            vk = 0x46  # 'F'
            lp = 1 | (u32.MapVirtualKeyW(vk, 0) << 16)
            post_info["wm_keydown"] = int(u32.PostMessageW(h, 0x0100, vk, lp))
            time.sleep(0.05)
            post_info["wm_keyup"] = int(u32.PostMessageW(h, 0x0101, vk, lp | (1 << 30) | (1 << 31)))
        post_info["sent"] = True
        globals()["_POST_INFO"] = post_info
    else:
        _send("f")                        # 项助记键
    time.sleep(0.6)
    t_m3 = time.time()
    if variant == "enter":
        _send("{ENTER}")
        time.sleep(0.6)
    stop["v"] = True
    time.sleep(0.15)
    return {"ok": True, "window": win, "variant": variant,
            "post": globals().get("_POST_INFO"), "nav": globals().get("_NAV"),
            "marks": {"alt_e": round(t_m1, 3), "item_key": round(t_m2, 3), "after": round(t_m3, 3)},
            "samples": samples}


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "dump"
    opt = {}
    i = 2
    while i < len(argv):
        if argv[i].startswith("--"):
            k = argv[i][2:]
            v = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("--") else "1"
            opt[k] = v
            i += 2 if v != "1" else 1
        else:
            i += 1
    title = opt.get("title", "记事本")
    if cmd == "dump":
        s = snap(title)
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    if cmd == "start":
        os.startfile("notepad.exe")
        time.sleep(1.2)
        wins = [w for w in _enum_windows() if w["cls"] == "Notepad"]
        print(json.dumps({"ok": bool(wins), "windows": wins}, ensure_ascii=False))
        return 0
    if cmd == "close":
        h = int(opt.get("hwnd", "0"))
        if h:
            u32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
        print(json.dumps({"ok": True, "hwnd": h}))
        return 0
    if cmd == "probe":
        r = probe(title, opt.get("variant", "plain"), opt.get("target", "查找"))
        print(json.dumps(r, ensure_ascii=False))
        return 0
    print(json.dumps({"ok": False, "why": "未知命令 %s" % cmd}, ensure_ascii=False))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
