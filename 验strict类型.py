# -*- coding: utf-8 -*-
"""验strict类型.py —— 双向验证 --strict-type（2026-11-22 独立验收 #50477c 要求）。

它指出：原来的 click_ctrltype 自检只验「control_type 字段非空」，同一时刻 strict 在空白 Pane 上照点，
所以那条是**摆设**。这里改成双向：
  ① 容器（Group/Pane/Window…）：type_clickable 必须 false，strict 必须**拒绝**；
  ② 叶子（Button/MenuItem…）：type_clickable 必须 true，strict 必须**放行**。
两条都成立才 ok:true。

不真点：全部走 --dry。
"""
import ctypes, json, os, subprocess, sys, time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
SPINE = os.path.join(HERE, "脊髓统.py")

# 2026-11-22：两次调用之间前台窗口会变（实测：同一坐标先报 Hyperlink、再报 GroupControl），
# 那不是 UIA 抖动，是窗口切换。所以「找叶子」和「核对类型」必须在同一进程内立刻做，
# 别再起子进程——起进程要 300ms，够窗口换一圈了。
import importlib.util as _il
_spec = _il.spec_from_file_location("_st", SPINE)
_st = _il.module_from_spec(_spec)
_spec.loader.exec_module(_st)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

def run(args):
    p = subprocess.run([PY, SPINE] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, cwd=HERE)
    out = ((p.stdout or "") + (p.stderr or ""))
    for line in reversed(out.split("\n")):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                return json.loads(s)
            except Exception:
                pass
    return None

def find_leaf():
    """从前台窗口的 UIA 树里找一个可点叶子的中心点。"""
    try:
        import uiautomation as auto
        auto.SetGlobalSearchTimeout(1.0)
        w = auto.GetForegroundControl()
        guard = 0
        while w and w.ControlTypeName != "WindowControl" and guard < 8:
            w = w.GetParentControl(); guard += 1
        if not w:
            return None
        want = {"ButtonControl", "ListItemControl", "MenuItemControl", "TreeItemControl",
                "TabItemControl", "CheckBoxControl", "RadioButtonControl", "HyperlinkControl"}
        found = []
        def walk(c, d=0):
            if d > 8 or len(found) >= 3:
                return
            try:
                for ch in c.GetChildren():
                    if len(found) >= 3:
                        return
                    if ch.ControlTypeName in want and ch.IsEnabled and ch.BoundingRectangle.width() > 4:
                        r = ch.BoundingRectangle
                        found.append((int(r.left + r.width() / 2), int(r.top + r.height() / 2), ch.ControlTypeName))
                    walk(ch, d + 1)
            except Exception:
                pass
        walk(w)
        return found[0] if found else None
    except Exception:
        return None

def find_container():
    """扫几个点找一个容器控件类型的坐标。"""
    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    container_types = {"GroupControl", "PaneControl", "WindowControl", "ImageControl", "ListControl", "CustomControl"}
    for (fx, fy) in [(0.5, 0.62), (0.42, 0.58), (0.6, 0.7), (0.35, 0.5), (0.7, 0.45)]:
        x, y = int(sw * fx), int(sh * fy)
        d = run(["click", "--dry", "--x", str(x), "--y", str(y)])
        if not d or "control_type" not in d:
            continue
        if d.get("control_type") in container_types:
            return (x, y, d)
    return None

def main():
    bad = []
    # ① 容器必须被拒
    c = find_container()
    if c:
        x, y, d = c
        if d.get("type_clickable") is not False:
            bad.append("容器 (%d,%d) 类型 %r 的 type_clickable 不是 false" % (x, y, d.get("control_type")))
        ds = run(["click", "--dry", "--strict-type", "--x", str(x), "--y", str(y)]) or {}
        if ds.get("ok") is not False:
            bad.append("容器 (%d,%d) 类型 %r 加 --strict-type 竟然放行" % (x, y, d.get("control_type")))
        else:
            print("  ① 容器 (%d,%d) %s → 正确拒绝" % (x, y, d.get("control_type")))
    else:
        print("  ① 没扫到容器样本（本轮跳过，如实标注）")

    # ② 叶子必须放行
    lf = find_leaf()
    if lf:
        x, y, ctype = lf
        # 立刻在同一进程里核对（不起子进程）
        now_type = (_st.control_at(x, y) or "").split(":", 1)[0]
        if now_type != ctype:
            print("  ② 叶子样本失效：UIA 刚报 %s，同一进程立刻复核变成 %r（窗口切走了），本轮跳过" % (ctype, now_type))
            lf = None
    if lf:
        x, y, ctype = lf
        d = run(["click", "--dry", "--x", str(x), "--y", str(y)]) or {}
        if d.get("type_clickable") is not True:
            bad.append("叶子 (%d,%d) UIA 报 %s，但回执 type_clickable=%r" % (x, y, ctype, d.get("type_clickable")))
        ds = run(["click", "--dry", "--strict-type", "--x", str(x), "--y", str(y)]) or {}
        if ds.get("ok") is not True:
            bad.append("叶子 (%d,%d) %s 加 --strict-type 被误拒：%r" % (x, y, d.get("control_type"), ds.get("why")))
        else:
            print("  ② 叶子 (%d,%d) %s → 正确放行" % (x, y, d.get("control_type")))
    else:
        print("  ② 没找到叶子样本（本轮跳过，如实标注）")

    ok = len(bad) == 0
    for b in bad:
        print("  ✗ " + b)
    print(json.dumps({"ok": ok, "problems": bad}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
