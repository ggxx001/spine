# -*- coding: utf-8 -*-
"""探针：UWP/WinUI 窗口的节点到底在哪一层可见。
用法：python _probe_t1_uwp.py <hwnd> <pid>
对比三条路：FromHandle(GetChildren BFS) / RootElement 下按 pid 找 / FromHandle(FindAll Descendants)
"""
import sys, time
import uiautomation as auto

hwnd = int(sys.argv[1]); pid = int(sys.argv[2])


def bfs(node, cap=400, budget=3.0):
    t0 = time.time()
    seen = 0
    stack = [node]
    while stack and seen < cap:
        cur = stack.pop()
        try:
            kids = cur.GetChildren()
        except Exception as e:
            print("   GetChildren err:", e)
            break
        seen += 1
        for k in kids:
            if time.time() - t0 > budget:
                return seen, True
            try:
                stack.append(k)
            except Exception:
                pass
    return seen, False


print("== 1) FromHandle(%d) BFS ==" % hwnd)
t0 = time.time()
c = auto.ControlFromHandle(hwnd)
n, cut = bfs(c, budget=2.0)
print("   nodes=%d cut=%s %.0fms" % (n, cut, (time.time() - t0) * 1000))
try:
    print("   name=%r cls=%r type=%s children=%d" % (c.Name, c.ClassName, c.ControlTypeName, len(c.GetChildren())))
except Exception as e:
    print("   err:", e)

print("== 2) RootElement 下按 pid=%d 找 ==" % pid)
t0 = time.time()
root = auto.GetRootControl()
hit = None
for w in root.GetChildren():
    try:
        if w.ProcessId == pid:
            hit = w
            print("   root 直挂: name=%r cls=%r type=%s" % (w.Name, w.ClassName, w.ControlTypeName))
            break
    except Exception:
        pass
if hit is not None:
    n, cut = bfs(hit, budget=2.0)
    print("   nodes=%d cut=%s %.0fms" % (n, cut, (time.time() - t0) * 1000))
else:
    print("   root 下没有 pid=%d 的直挂子窗口（UWP 通常挂在 ApplicationFrameWindow 里）" % pid)

print("== 3) FromHandle FindAll(Descendants) ==")
t0 = time.time()
try:
    allk = c.FindAll(2, auto.ControlViewCondition)
    print("   count=%d %.0fms" % (len(allk), (time.time() - t0) * 1000))
    for k in allk[:25]:
        try:
            print("     %-22s %-30s %r" % (k.ControlTypeName, k.ClassName, (k.Name or "")[:40]))
        except Exception:
            pass
except Exception as e:
    print("   err:", e)
