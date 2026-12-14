# 生成物，勿手改；源=工具/界面反射/提权闸.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""提权闸.py —— 给「自己直接发键鼠」的小工具用的**唯一**前置判定入口。

为什么存在（2026-12-06 fix-4 / 复审 C2）：
点并验.py、快速点并验.py、画面快环.py、问Kimi.py 这几条路径不走 脊髓统.run_motor，
于是它们发键鼠前一次提权判定都没有；而「比权限」这件事**只许有一份实现**
（坐标.elevation_gate_hwnd），所以这里只做「目标窗口是谁」的定位，不写第二个比较。

用法（三条，对应三种目标）：
    import 提权闸 as EG
    d = EG.for_point(x, y)   # 鼠标：落点处那个窗口吃输入
    d = EG.for_hwnd(h)       # 已知目标窗口
    d = EG.for_fg()          # 键盘：焦点窗口＝前台
    if d:  # d 是拒绝回执：ok:false / need_user:true / reason
        print(json.dumps(d, ensure_ascii=False)); return 2   # 一个字节都不发

自检：python 提权闸.py --point 100 100 | --fg | --hwnd N（放行 rc0，拒绝 rc2）
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import 坐标 as XY
except Exception as _e:      # 坐标.py 坏了也要 fail-closed
    XY = None
    _ERR = "%s: %s" % (type(_e).__name__, str(_e)[:160])
else:
    _ERR = ""


def _unavailable():
    return {"ok": False, "need_user": True, "reason": "unknown_elevation",
            "why": "提权闸不可用（坐标.py 导入失败：%s）——判不了就不动" % _ERR}


def for_hwnd(hwnd):
    """按窗口判：放行 → None；拒绝 → 回执 dict。"""
    if XY is None:
        return _unavailable()
    if not hwnd:
        return {"ok": False, "need_user": True, "reason": "no_target_window",
                "why": "定位不到目标窗口（没有 hwnd、也没有落点/前台窗口），判不了完整性；未派发"}
    try:
        return XY.elevation_gate_hwnd(int(hwnd))
    except Exception as e:
        return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                "why": "提权判定抛异常（%s: %s），判不了就不动" % (type(e).__name__, str(e)[:140])}


def for_point(x, y, strict=False):
    """按落点判：先定位落点下那个窗口，再交给 for_hwnd。没有窗口 → 放行。

    2026-12-06 fix-5（review-5 fail-open 第 5 处）：这条 fail-open 本轮**保留**，理由与影响写在这里，也抄在
    `交接\\脊髓-什么能用.md` 的「不能用的」表：
    · 为什么保留：本函数被 点并验/读屏.set_cursor/手眼/快速点并验/适配器\\纸牌 当「这个点上
      能不能发输入」用；落点空处（桌面缝隙、窗口之间的桌面背景）确实没有任何进程会收到这份
      输入，改成拒绝会把「把光标移到桌面上」这类正常操作一起禁掉。
    · 影响面：只影响「落点解析不到窗口」这一种情形；解析到窗口就按完整性判（没变）。
    · 什么时候会假成功：判定与真正派发之间有窗口冒出来的竞态（毫秒级）；以及分层/镂空窗口
      让 WindowFromPoint 返回 0 的情形（此时输入会落到它后面的窗口）。
    · 想强制 fail-closed 的调用方传 strict=True（本轮没有调用方用，留着给下一个人）。
    """
    if XY is None:
        return _unavailable()
    h = 0
    try:
        if hasattr(XY, "_hwnd_at_point"):
            h = int(XY._hwnd_at_point(int(x), int(y)) or 0)
        else:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            u.WindowFromPoint.restype = ctypes.c_void_p
            pt = wintypes.POINT(int(x), int(y))
            h = int(u.WindowFromPoint(pt) or 0)
            if h:
                r = u.GetAncestor(ctypes.c_void_p(h), 2)
                h = int(r or h)
    except Exception:
        h = 0
    if not h:
        if strict:
            return {"ok": False, "need_user": True, "reason": "no_target_window",
                    "why": "落点下没有窗口（也读不到前台窗口），判不了目标进程完整性；"
                           "按调用方要求 fail-closed，未动", "gate_target": "none"}
        return None          # 落点下没有窗口：没有进程会吃这份输入（见上面 docstring 的口径）
    return for_hwnd(h)


def for_fg():
    """按前台窗口判（键盘动作的目标就是焦点窗口）。"""
    if XY is None:
        return _unavailable()
    try:
        import ctypes
        h = int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        h = 0
    return for_hwnd(h)


def as_receipt(d, via=""):
    """补上 via，调用方原样透出（别把拒绝改写成成功）。"""
    if d:
        d.setdefault("via", via)
    return d


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--point"] and len(a) >= 3:
        d = for_point(int(a[1]), int(a[2]))
    elif a[:1] == ["--hwnd"] and len(a) >= 2:
        d = for_hwnd(int(a[1], 0))
    elif a[:1] in (["--fg"], []):
        d = for_fg()
    else:
        print(json.dumps({"ok": False, "reason": "bad_args",
                          "why": "要给 --point X Y / --hwnd N / --fg"}, ensure_ascii=False))
        sys.exit(2)
    print(json.dumps(d if d else {"ok": True, "blocked": False}, ensure_ascii=False))
    sys.exit(2 if d else 0)


def elevation_refusal(args, act):
    """提权闸（fix-4 C2）：这条路径的真点击在 click_at → run_action，静态扫 token 看不见，
    所以在 run_action 里补一次显式判定。判据只有一份：坐标.elevation_gate_hwnd。
    目标解析：-Hwnd 优先；click/move/drag 按落点；其余（type/key/scroll）按前台（焦点窗口）。
    """
    _moving = ("click", "rclick", "dbl", "move", "hover", "drag", "scroll", "type", "key")
    if act not in _moving:
        return None
    try:
        import 提权闸 as EG
    except Exception as e:
        return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                "why": "提权闸不可用（%s）——判不了就不动" % str(e)[:120], "via": "手眼"}
    _h = 0
    for _n in ("-Hwnd", "--hwnd"):
        if _n in args:
            try:
                _h = int(str(args[args.index(_n) + 1]), 0)
            except Exception:
                _h = 0
    if _h:
        d = EG.for_hwnd(_h)
    elif act in ("click", "move", "hover", "rclick", "dbl", "drag"):
        try:
            _x = int(str(args[args.index("-X") + 1]))
            _y = int(str(args[args.index("-Y") + 1]))
        except Exception:
            _x = _y = None
        d = EG.for_point(_x, _y) if (_x is not None and _y is not None) else EG.for_fg()
    else:
        d = EG.for_fg()
    if d:
        d.setdefault("via", "手眼")
    return d
