# 生成物，勿手改；源=工具/界面反射/窗口.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""窗口.py — 认窗的唯一叶子实现（L1）。

2026-12-13（locate-vision-layer-imports-upper P1）：
`_pid_of` / `enum_windows` / `pick_window` 从 目标.py（L2，4479 行，带 UIA/helper）
下沉到这里。识屏.py 与 视觉定位.py（L3 视觉）只认窗口，不该为了取一个 rect 把整个
目标.py 连同它的依赖链拖进 OCR 进程和 视觉进程.py 这个常驻 worker。

本模块只依赖 ctypes + 窗口表.py + 坐标.py（都是叶子），不 import 任何 L2/L3 模块。
返回值形状与 目标.py 原实现逐个字段一致（hwnd/title/cls/pid/rect/minimized/maximized
/+ window_from）；错误文案也照抄。

DPI：与 目标.py 同口径走 坐标.ensure_aware("pmv2")，幂等。窗口表.py 自己不碰 DPI
（见它文件头），所以谁 import 谁负责——这里负责。识屏/视觉定位 都是**函数内** import
本模块，只有真去取窗口那一刻才设 DPI，import 阶段没有副作用。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

u32 = ctypes.windll.user32

try:
    import 坐标 as _XY
    # 2026-12-06：统一走 pmv2（与 目标.py 一致，不复用 shcore v1，否则档位永远停在 v1）
    _XY.ensure_aware("pmv2")
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            u32.SetProcessDPIAware()
        except Exception:
            pass


# ==== 窗口（原 目标.py:293-381）====
def _pid_of(hwnd):
    pid = wt.DWORD()
    u32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
    return int(pid.value)


def enum_windows():
    """可见、带标题的顶层窗口（EnumWindows 顺序 = 自顶向下 z 序）。

    2026-12-13 core-window-enum-clones：枚举收口到 `窗口表.列举`，本函数只剩
    「选哪个预设 + 摆成什么字段」。预设 `有标题` = 可见 + 标题非空，与本函数
    历史口径逐字一致（不过滤 cloaked / 工具窗 / 尺寸 / 自身 pid）。
    `windows` 动词与 `find --window` 认窗都吃这张表，别在这里加私有判据。
    """
    import 窗口表
    out = []
    for w in 窗口表.列举(过滤="有标题", 排序="z"):
        out.append({"hwnd": int(w["hwnd"]), "title": w["title"], "cls": w["cls"],
                    "pid": _pid_of(w["hwnd"]),
                    "rect": list(w["rect"]),
                    "minimized": bool(w["iconic"]), "maximized": bool(w["maximized"])})
    return out


def pick_window(spec, _enum=None):
    """空=前台；全数字=hwnd；否则标题片段（精确优先，再包含，取 z 序最上）

    `_enum` 只给 目标.py 的包装用：`目标.enum_windows = 假表` 这类旧测试桩依赖
    「pick_window 用目标模块里的那个全局名」，包装把当前值传进来，桩继续生效。
    识屏/视觉定位 不传，走本模块自己的 enum_windows。
    """
    _list = _enum if _enum is not None else enum_windows
    if not spec:
        h = u32.GetForegroundWindow()
        for w in _list():
            if w["hwnd"] == int(h):
                return dict(w, window_from="fg"), None
        return None, "取不到前台窗口"
    spec = str(spec).strip()
    # 「桌面」不能走标题模糊匹配：桌面图标的宿主窗口叫 Program Manager，
    # 而模糊匹配会先撞上「dsh-pet 桌宠（桌面模式）」（2026-11-26 实测）。
    _ALIAS = {"桌面": "Program Manager", "desktop": "Program Manager", "程序管理器": "Program Manager"}
    if spec.lower() in (k.lower() for k in _ALIAS):
        spec = _ALIAS[[k for k in _ALIAS if k.lower() == spec.lower()][0]]
    if spec.isdigit():
        for w in _list():
            if w["hwnd"] == int(spec):
                return dict(w, window_from="hwnd"), None
        return None, "hwnd=%s 不在可见窗口列表里" % spec
    wins = _list()
    # 2026-11-29.61：屏幕外窗口优先排除。实测 `--window DSH` 会先撞上一个 rect=(1683,-393)
    # 的离屏窗口（标题也含 DSH），于是模板命中被判「跨窗口假阳性」、CDP 也对不上 page。
    # 判据：与虚拟屏幕有交集才算候选；全部离屏时才退回原列表（不改变原来的 z 序取舍）。
    def _on_screen(w):
        try:
            l, t, ww, hh = [int(v) for v in w["rect"]]
            vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
            vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
            return (min(l + ww, vx + vw) - max(l, vx) > 0) and (min(t + hh, vy + vh) - max(t, vy) > 0)
        except Exception:
            return True
    # 标题匹配不够用：Windows 11 记事本在本机叫「无标题 - 记事本」，写成 --window Notepad 会一个都找不到
    # （验收与交接文档里的例子全是英文名）。所以标题不中时再按「进程名 / 窗口类名」认一次。
    def _by_proc_or_class(w):
        try:
            exe = (w.get("exe") or "").lower()
            if exe and exe == spec.lower().replace(".exe", "") + ".exe":
                return True
            if (w.get("cls") or "").lower() == spec.lower():
                return True
            return spec.lower() in (w.get("exe") or "").lower()
        except Exception:
            return False
    _all = ([w for w in wins if w["title"] == spec]
            or [w for w in wins if spec.lower() in w["title"].lower()]
            or [w for w in wins if _by_proc_or_class(w)])

    def _vis_area(w):
        try:
            l, t, ww, hh = [int(v) for v in w["rect"]]
            vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
            vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
            return max(0, min(l + ww, vx + vw) - max(l, vx)) * max(0, min(t + hh, vy + vh) - max(t, vy))
        except Exception:
            return 0
    # 2026-11-29.61：屏幕外/大半在屏外的窗口会抢先命中。实测 `--window DSH` 先撞上
    # dsh-pet 桌宠（rect=1683,-393,1386x1232，屏幕内只露出一角），于是模板命中被判
    # 「跨窗口假阳性」、CDP 也对不上 page。判据：按「露在屏幕内的面积」从大到小取，
    # 面积相同才保留原来的 z 序（稳定排序）。
    hit = [w for w in _all if _vis_area(w) > 0] or _all
    hit.sort(key=lambda w: -_vis_area(w))
    if not hit:
        return None, "没有标题包含「%s」的可见窗口；当前可见：%s" % (
            spec, "、".join((w["title"][:24] or w["cls"]) for w in wins[:8]))
    return dict(hit[0], window_from="title"), None
