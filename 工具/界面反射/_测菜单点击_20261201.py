# -*- coding: utf-8 -*-
"""2026-12-01 实测：菜单点得动吗？（旧版 Win32 记事本）

背景（当晚报的三个「回执说 ok 但界面没动」）：
  · act --name 编辑  -> 真点开了菜单，window_diff 报 changed_px:0
  · act --name 查找  -> 坐标对、光标到位，菜单既不关也不触发
这个脚本把「开菜单 → 读状态 → 点菜单项 → 读状态」放在同一个进程里，
每一步都留证据，用来分辨到底是坐标错、时序错，还是弹层不吃合成点击。

判据：
  · B 能找到「查找」   -> 菜单真展开了，UIA 树里看得见子项
  · D 的「查找」消失   -> 点击被菜单接收
  · E 的 Edit 数变多    -> 「查找」真的把查找框叫出来
"""
import ctypes
import sys
import time

import uiautomation as a

u = ctypes.windll.user32
u.SetProcessDPIAware()


def find_notepad(max_wait=8.0):
    got = []

    def cb(h, lp):
        if not u.IsWindowVisible(h):
            return True
        buf = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, buf, 256)
        if buf.value == "Notepad":
            got.append(int(h))
            return False
        return True

    t0 = time.time()
    while time.time() - t0 < max_wait:
        got.clear()
        u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int)(cb), 0)
        if got:
            return got[0]
        time.sleep(0.3)
    return 0


def click(x, y, hold_ms=80, settle=0.8):
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.25)
    u.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(hold_ms / 1000.0)
    u.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(settle)


def bfs_find(root, prefix, max_nodes=300):
    """自己走 BFS 找节点。不用 uiautomation 的 Name/RegexName——实测它在这棵树上一律
    返回 False，而手工 BFS 明明看得见「编辑(E)」，绕开查找语义的坑。"""
    q = [root]
    n = 0
    while q and n < max_nodes:
        c = q.pop(0)
        n += 1
        try:
            nm = c.Name or ""
            ty = c.ControlTypeName or ""
        except Exception:
            continue
        if nm.startswith(prefix):
            return c, nm
        try:
            q.extend(c.GetChildren())
        except Exception:
            pass
    return None, None


def count_type(root, key, max_nodes=400):
    q, n, c = [root], 0, 0
    while q and n < max_nodes:
        x = q.pop(0)
        n += 1
        try:
            if key in (x.ControlTypeName or ""):
                c += 1
        except Exception:
            continue
        try:
            q.extend(x.GetChildren())
        except Exception:
            pass
    return c


def rect_of(c):
    r = c.BoundingRectangle
    return r.left, r.top, r.right, r.bottom


def main():
    h = find_notepad()
    if not h:
        print("NO_NOTEPAD")
        return 1
    print("hwnd", h)

    # 先取控件对象，再做键鼠——顺序反了会抛 COMError「事件无法调用任何订户」
    w = a.ControlFromHandle(h)
    u.ShowWindow(h, 9)
    u.SetForegroundWindow(h)
    time.sleep(0.9)

    # 确保菜单是关的
    u.keybd_event(0x1B, 0, 0, 0)
    u.keybd_event(0x1B, 0, 2, 0)
    time.sleep(0.6)

    edit, en = bfs_find(w, "编辑")
    if edit is None:
        print("NO_EDIT_MENU")
        return 2
    er = rect_of(edit)
    print("A 编辑菜单: %s rect=%s" % (en, er))

    click((er[0] + er[2]) // 2, (er[1] + er[3]) // 2, settle=0.9)
    f, fn = bfs_find(w, "查找")
    print("B 点开编辑后: 看得见「查找」=%s %s" % (f is not None, rect_of(f) if f else ""))
    if f is None:
        print("MENU_NOT_OPEN")
        return 3

    rf = rect_of(f)
    n0 = count_type(w, "Edit")
    print("C 点查找 (%d,%d)" % ((rf[0] + rf[2]) // 2, (rf[1] + rf[3]) // 2))
    click((rf[0] + rf[2]) // 2, (rf[1] + rf[3]) // 2, settle=1.1)

    f2, _ = bfs_find(w, "查找")
    print("D 点完: 查找还在=%s" % (f2 is not None,))
    print("E Edit数 前=%d 后=%d" % (n0, count_type(w, "Edit")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
