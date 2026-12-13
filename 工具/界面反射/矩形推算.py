# -*- coding: utf-8 -*-
"""矩形推算.py —— 给一个 UIA 元素，穷举「它到底在屏幕哪儿」的所有来源。

三条来源，按可信度排：
  1. 元素自己的 BoundingRectangle（最准，直接是物理像素）
  2. 元素自己的 GetClickablePoint（UIA 给的「可点中心」，只有点没有宽高）
  3. 沿祖先链往上找第一个有矩形的容器（能点，但范围是整个容器）
推不出来就如实报 none，绝不按文字估算坐标。

接口：
    rect_of(element, max_depth=6)
        element: uiautomation Control / 整数 hwnd / 窗口标题字符串（取该窗口根）
        -> {rect:[x,y,w,h]|None, how:"self|clickable|ancestor:<n>|none",
            depth, ms, chain, usable, note}
    locate(window=None, name=None, hwnd=None, exact=True, max_depth=6, budget_ms=1500)
        先按名字在窗口 UIA 树里找，找到再 rect_of；找不到给「扫了多少节点」的证据。

三态（2026-12-13，P1 locate-rectcalc-second-l2）：
    locate 的顶层现在有 state / incomplete_reason / truncated / blocked / nodes_scanned /
    named / complete。state 只答「这次查询本身可不可信」，与 found 正交：
      ok          查询结论可用：found=True（拿到了元素）或 found=False（整棵树扫完，确实没有）；
      incomplete  没查到底（扫到预算/上限，或某支子树 GetChildren 不返回）→ 不能当「没有」；
      unknown     连窗口/树根都没拿到（没开查），不是「没有」。
    found=True 时 state 恒为 ok（答案已拿到），若扫描中途被截断，complete=False +
    incomplete_reason=truncated|budget|blocked 说明「这不是全集里的唯一答案」。
    incomplete_reason ∈ {"truncated","blocked","budget",""}；空串表示没有具体原因。
    probe(window=None, hwnd=None)
        只报窗口的 UIA 树规模（证明 Chromium 这类窗口到底有没有把渲染层交出来）。

自测：
    python 矩形推算.py --window "DeepSeek Harness" --name "新会话"
    python 矩形推算.py --window "文件资源管理器" --name "视图"
    python 矩形推算.py --probe --window "DeepSeek Harness"
"""

import argparse
import ctypes
import json
import queue
import sys
import threading
import time

# 屏幕物理像素：不设 DPI 感知时 UIA 给逻辑像素，和截图/点击对不上
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

_AUTO = [None]


def _auto():
    """懒加载 uiautomation，并把全局搜索超时压到 1.5s（默认 10s，miss 会拖死调用方）。"""
    if _AUTO[0] is None:
        import uiautomation as auto
        try:
            auto.SetGlobalSearchTimeout(1.5)
        except Exception:
            pass
        _AUTO[0] = auto
    return _AUTO[0]


# ---------------------------------------------------------------- 基础取值

def _name(c):
    try:
        return (c.Name or "").strip()
    except Exception:
        return ""


def _cls(c):
    try:
        return c.ClassName or ""
    except Exception:
        return ""


def _type(c):
    try:
        return (c.ControlTypeName or "").replace("Control", "")
    except Exception:
        return ""


def _rect(c):
    """BoundingRectangle → [x,y,w,h]；取不到或退化返回 None。"""
    try:
        r = c.BoundingRectangle
    except Exception:
        return None
    try:
        x, y = int(round(r.left)), int(round(r.top))
        w, h = int(round(r.right - r.left)), int(round(r.bottom - r.top))
    except Exception:
        return None
    if w <= 0 or h <= 0:
        return None
    return [x, y, w, h]


def _offscreen(c):
    try:
        return bool(c.IsOffscreen)
    except Exception:
        return None


def _clickable(c):
    """GetClickablePoint → (x,y) 或 None。"""
    try:
        x, y, ok = c.GetClickablePoint()
        if ok and x is not None and y is not None:
            return [int(round(x)), int(round(y))]
    except Exception:
        pass
    return None


def _parent(c):
    try:
        p = c.GetParentControl()
        return p
    except Exception:
        return None


_CHROMIUM_CLS = ("Chrome_WidgetWin_0", "Chrome_WidgetWin_1", "Chrome_RenderWidgetHostHWND",
                 "Chrome_WidgetWin_2")


def _kids(c, timeout_ms=800):
    """GetChildren 带硬超时。Chromium 的 UIA provider 会在这里阻塞 60s（26.11.29 实测
    DSH 窗口 GetChildren 60018ms，同一个调用有时又是 0ms——不确定，只能当会卡）。
    做法：daemon 线程里调，超时就放弃这一支，把「卡住」当证据返回，绝不等。"""
    q = queue.Queue(1)
    is_chromium = _cls(c) in _CHROMIUM_CLS
    wait_ms = 120 if is_chromium else timeout_ms   # Chromium 不等——它要么立刻给，要么卡死

    def work():
        try:
            q.put((c.GetChildren() or [], None))
        except Exception as e:
            q.put(([], e))

    th = threading.Thread(target=work, daemon=True)
    th.start()
    try:
        kids, err = q.get(timeout=max(0.02, wait_ms / 1000.0))
    except queue.Empty:
        return [], {"blocked_ms": wait_ms, "chromium": is_chromium}
    return kids, ({"err": "%s: %s" % (type(err).__name__, err)} if err else None)


def _resolve(element):
    """把 element 归一成一个 Control。"""
    auto = _auto()
    if hasattr(element, "BoundingRectangle") and hasattr(element, "GetParentControl"):
        return element
    if isinstance(element, int):
        return auto.ControlFromHandle(element)
    if isinstance(element, str):
        win = auto.WindowControl(searchDepth=1, Name=element)
        return win
    return None


# ---------------------------------------------------------------- 核心

def rect_of(element, max_depth=6):
    """穷举一个元素的矩形来源。返回结构见模块 docstring。"""
    t0 = time.perf_counter()
    chain = []

    def done(rect, how, depth, usable=True, note=None):
        return {"rect": rect, "how": how, "depth": depth,
                "ms": int((time.perf_counter() - t0) * 1000),
                "chain": chain, "usable": bool(rect) and usable, "note": note}

    try:
        node = _resolve(element)
    except Exception as e:
        chain.append({"depth": -1, "err": "%s: %s" % (type(e).__name__, e)})
        node = None
    if node is None:
        chain.append({"depth": -1, "err": "element 解析失败（不是 Control / hwnd / 窗口标题）"})
        return done(None, "none", None, False, "element 解析失败")

    win_rect = None
    depth = 0
    while node is not None and depth <= max_depth:
        ent = {"depth": depth, "name": _name(node), "type": _type(node), "class": _cls(node)}
        r = _rect(node)
        off = _offscreen(node)
        ent["rect"] = r
        ent["offscreen"] = off

        # ① 自己的 BoundingRectangle
        if r and not off:
            chain.append(ent)
            if depth == 0:
                return done(r, "self", 0)
            # 祖先：只当容器比窗口本身小才有意义（整窗矩形推不出「元素在哪」）
            if win_rect is None:
                win_rect = r
            if depth == 1:
                root = _rect(_resolve_root(node))
                if root:
                    win_rect = root
            cov = (float(r[2] * r[3]) / float(win_rect[2] * win_rect[3])) if win_rect and win_rect[2] and win_rect[3] else 1.0
            if cov < 0.85:
                return done(r, "ancestor:%d" % depth, depth, True,
                            "矩形来自第 %d 层祖先（容器范围，不是元素本身）" % depth)
            ent["note"] = "祖先矩形覆盖窗口 %.0f%%，不能当元素位置" % (cov * 100)
            chain.append(ent)
            node = _parent(node)
            depth += 1
            continue

        # ② 自己的 GetClickablePoint（没有宽高，只给一个点）
        pt = _clickable(node)
        ent["clickable"] = pt
        chain.append(ent)
        if pt and not off:
            return done([pt[0], pt[1], 1, 1], "clickable", depth, True,
                        "UIA 只给了可点中心，没有宽高")

        node = _parent(node)
        depth += 1

    return done(None, "none", None, False,
                "BoundingRectangle / GetClickablePoint / 第 0–%d 层祖先都没给可用矩形" % max_depth)


def _resolve_root(node):
    """从任意节点往上找到 top-level 窗口（parent 为空的那个）。"""
    cur = node
    for _ in range(12):
        p = _parent(cur)
        if p is None:
            return cur
        cur = p
    return cur


# ---------------------------------------------------------------- 按名字找

def _dfs(root, name, exact=True, budget_ms=1500, cap=4000, match=None):
    """深度优先按名字找控件；返回 (hit, 统计)。不依赖 Control(Name=...)，避免 miss 时等 10s。
    每个节点的 GetChildren 都带硬超时；卡住一次就停（那支子树的 provider 不可用）。

    2026-12-13（P1 locate-rectcalc-second-l2）：本函数现在是全工程唯一一份「UIA 树按名字 DFS」。
    目标.py 的 name_dfs 只做形状适配，通过 match= 传入它自己的判据（match_name，剥 Win32 助记键），
    所以两处对同一棵树、同一批节点给出同一个结论。统计多了 limit ∈ {"budget","cap",None}：
    「没扫完」到底是预算到点还是节点上限，调用方/Q 报告要能分开说。"""
    t0 = time.perf_counter()
    want = (name or "").strip()
    want_l = want.lower()
    stack = [root]
    seen = named = 0
    blocked = None
    limit = None

    def stat(hit_truncated):
        return {"nodes": seen, "named": named, "truncated": bool(hit_truncated),
                "blocked": blocked, "limit": limit, "budget_ms": budget_ms, "cap": cap,
                "ms": int((time.perf_counter() - t0) * 1000)}

    while stack:
        if (time.perf_counter() - t0) * 1000 > budget_ms:
            limit = "budget"
            return None, stat(True)
        if seen >= cap:
            limit = "cap"
            return None, stat(True)
        c = stack.pop()
        seen += 1
        nm = _name(c)
        if nm:
            named += 1
            if match is not None:
                ok = bool(match(nm, want))
            else:
                ok = (nm == want) if exact else (want_l in nm.lower())
            if ok:
                return c, stat(False)
        kids, why = _kids(c)
        if why and why.get("blocked_ms"):
            blocked = {"node": nm, "type": _type(c), "cls": _cls(c),
                       "waited_ms": why["blocked_ms"]}
            break
        for k in reversed(kids):
            stack.append(k)
    return None, stat(bool(stack))


_W32 = [None]


def _w32():
    """Win32 窗口枚举：UIA 的桌面根在本机这个进程里拿不到子节点（GetChildren()=0），
    所以窗口一律用 EnumWindows 找 hwnd，再 ControlFromHandle —— hwnd 路径是通的。"""
    if _W32[0] is None:
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.EnumWindows.restype = ctypes.c_bool
        u.EnumWindows.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindow.argtypes = [wintypes.HWND]
        _W32[0] = u
    return _W32[0]


def window_list(visible_only=True):
    """[(hwnd, title, class)]，Win32 视角。

    2026-12-13 core-window-enum-clones：枚举收口到 `窗口表.列举`；visible_only
    是唯一开关，标题非空仍是老口径（class 由窗口表一并给出）。
    """
    import 窗口表
    flt = [{"title": True}]
    if visible_only:
        flt.insert(0, {"visible": True})
    return [(int(w["hwnd"]), w["title"], w["cls"])
            for w in 窗口表.安全列举(过滤=flt, 排序="z")]


def window_by_title(title, visible_only=True):
    """标题精确优先、其次包含；返回 (hwnd,title,class) 或 None。"""
    wins = window_list(visible_only)
    t = (title or "").strip()
    for w in wins:
        if w[1] == t:
            return w
    low = t.lower()
    for w in wins:
        if low in w[1].lower():
            return w
    return None


def _window_ctrl(window=None, hwnd=None):
    auto = _auto()
    if hwnd:
        return auto.ControlFromHandle(int(hwnd))
    if window:
        w = window_by_title(window)
        if w:
            return auto.ControlFromHandle(w[0])
        return None
    return None


def _state_fields(stat, found, usable):
    """把「这棵树扫到哪、为什么停」抬到顶层（2026-12-13 P1 locate-rectcalc-second-l2）。

    改前这些证据只在 note 中文串和 chain[0].scan 里——调用方只能 ok/found 二值判断，
    「扫一半放弃」和「确实没有」在机器可读层面长得一模一样。
    返回的字段全部是加法，不删任何旧字段。"""
    stat = stat or {}
    tr = bool(stat.get("truncated"))
    blk = stat.get("blocked")
    limit = stat.get("limit")
    if found:
        state = "ok" if usable else "incomplete"
        if not usable:
            reason = ""                     # 元素找到了、推不出矩形：note/chain 已说明
        elif blk:
            reason = "blocked"
        elif tr and limit == "budget":
            reason = "budget"
        elif tr:
            reason = "truncated"
        else:
            reason = ""
    elif blk:
        state, reason = "incomplete", "blocked"
    elif tr and limit == "budget":
        state, reason = "incomplete", "budget"
    elif tr:
        state, reason = "incomplete", "truncated"
    else:
        state, reason = "ok", ""            # 整棵树扫完、确实没有
    return {"state": state, "incomplete_reason": reason,
            "truncated": tr, "blocked": blk,
            "nodes_scanned": stat.get("nodes"), "named": stat.get("named"),
            "complete": (not tr and not blk)}


def locate(window=None, name=None, hwnd=None, exact=True, max_depth=6, budget_ms=1500,
           match=None):
    """在窗口 UIA 树里按名字找元素，再推矩形。找不到时给出扫描证据。

    三态见模块 docstring：found 回答「有没有拿到元素」，state 回答「这次查询可不可信」。
    truncated=True 且没找到时 state 必为 incomplete——绝不把「扫一半放弃」当「确实没有」。

    match(nm, want)->bool：命中判据。默认 None = 本模块的 exact/包含；
    目标.py 传入它的 match_name（剥 Win32 助记键），保证两处对同一节点同一结论。"""
    t0 = time.perf_counter()
    c = _window_ctrl(window, hwnd)
    if c is None:
        return {"rect": None, "how": "none", "depth": None,
                "ms": int((time.perf_counter() - t0) * 1000),
                "chain": [{"err": "窗口没找到: %s" % (window or hwnd)}],
                "usable": False, "note": "窗口没找到", "found": False,
                "state": "unknown", "incomplete_reason": "",
                "truncated": False, "blocked": None, "nodes_scanned": 0,
                "named": 0, "complete": False}
    hit, stat = _dfs(c, name, exact=exact, budget_ms=budget_ms, match=match) if name else (c, {"nodes": 1, "named": 1, "truncated": False, "blocked": None, "limit": None, "ms": 0})
    if hit is None:
        blk = stat.get("blocked")
        note = "UIA 树里没有「%s」：扫了 %d 个节点，其中 %d 个有名字%s" % (
            name, stat["nodes"], stat["named"],
            "（被预算截断）" if stat.get("truncated") else "")
        if blk:
            note += "；在 %s/%s 上 GetChildren 超过 %dms 不返回，该支子树不可读" % (
                blk.get("type") or "?", blk.get("cls") or "?", blk["waited_ms"])
        return dict({"rect": None, "how": "none", "depth": None,
                     "ms": int((time.perf_counter() - t0) * 1000),
                     "chain": [{"scan": stat, "window": _name(c), "window_class": _cls(c)}],
                     "usable": False, "found": False, "note": note},
                    **_state_fields(stat, found=False, usable=False))
    out = rect_of(hit, max_depth=max_depth)
    out["found"] = True
    out["scan"] = stat
    out["ms"] = int((time.perf_counter() - t0) * 1000)
    out.update(_state_fields(stat, found=True, usable=bool(out.get("usable"))))
    return out


def probe(window=None, hwnd=None, max_nodes=600, timeout_ms=800):
    """报窗口 UIA 树的规模与组成——用来证明「不是没找，是这棵树里根本没有」。"""
    t0 = time.perf_counter()
    c = _window_ctrl(window, hwnd)
    if c is None:
        return {"ok": False, "err": "窗口没找到: %s" % (window or hwnd),
                "ms": int((time.perf_counter() - t0) * 1000)}
    kinds = {}
    named = 0
    seen = 0
    blocked = None
    stack = [c]
    while stack and seen < max_nodes:
        n = stack.pop()
        seen += 1
        if _name(n):
            named += 1
        k = _type(n) or "?"
        kinds[k] = kinds.get(k, 0) + 1
        kids, why = _kids(n, timeout_ms)
        if why and why.get("blocked_ms"):
            blocked = {"node": _name(n), "type": _type(n), "cls": _cls(n),
                       "waited_ms": why["blocked_ms"],
                       "why": "UIA provider 不响应 GetChildren（Chromium 渲染层特征）"}
            break
        stack.extend(kids or [])
    return {"ok": True, "window": _name(c), "window_class": _cls(c),
            "window_rect": _rect(c), "nodes": seen, "named": named,
            "types": dict(sorted(kinds.items(), key=lambda kv: -kv[1])[:12]),
            "truncated": bool(stack), "blocked": blocked,
            "ms": int((time.perf_counter() - t0) * 1000)}


# ---------------------------------------------------------------- 自测

def main():
    ap = argparse.ArgumentParser(description="UIA 矩形推算自测")
    ap.add_argument("--window", default=None, help="窗口标题（精确或包含）")
    ap.add_argument("--hwnd", type=int, default=None)
    ap.add_argument("--name", default=None, help="控件名字")
    ap.add_argument("--fuzzy", action="store_true", help="名字按包含匹配")
    ap.add_argument("--depth", type=int, default=6)
    ap.add_argument("--budget", type=int, default=1500)
    ap.add_argument("--probe", action="store_true", help="只报 UIA 树规模")
    a = ap.parse_args()

    if a.probe:
        out = probe(a.window, a.hwnd)
    elif a.name:
        out = locate(a.window, a.name, a.hwnd, exact=not a.fuzzy,
                     max_depth=a.depth, budget_ms=a.budget)
    else:
        c = _window_ctrl(a.window, a.hwnd)
        out = rect_of(c, a.depth) if c is not None else {"rect": None, "how": "none",
                                                        "note": "窗口没找到"}
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
