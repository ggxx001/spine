# -*- coding: utf-8 -*-
"""性质测试_脊髓.py —— 不写具体用例，只声明「永远必须成立的规律」，随机造输入去试。

P1  安全边界：不在任何真实窗口矩形内的坐标，click --dry 必须拒绝（ok:false）
P2  不抛异常：任意 --x/--y 输入，输出都是可解析 JSON，不出现 Traceback
P3  桌面/任务栏上绝不点：落在 Progman/WorkerW/Shell_TrayWnd 上的坐标必须拒绝

运行：python 性质测试_脊髓.py [--n 200]
"""
import ctypes, json, os, random, subprocess, sys, time
from ctypes import wintypes

# 2026-11-22（独立验收 #222403 指出）：测试进程自己也要 DPI-aware，
# 否则它用 1707x960 的逻辑坐标去测一个用 2560x1440 物理坐标的被测程序，两边对不上——
# 这正好**掩盖**了被测程序的 DPI 问题（原来它就是这么掩盖的）。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
SPINE = os.path.join(HERE, "脊髓统.py")
DESKTOP = ("Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32", "Shell_TrayWnd")

def enum_windows():
    """独立取窗口矩形（不复用被测代码的 window_at，避免循环论证）。"""
    u = ctypes.windll.user32
    out = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        if not u.IsWindowVisible(h):
            return True
        cls = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, cls, 256)
        if any(d in cls.value for d in DESKTOP):
            return True
        r = wintypes.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        if r.right - r.left > 20 and r.bottom - r.top > 20:
            out.append((r.left, r.top, r.right, r.bottom, cls.value))
        return True
    u.EnumWindows(WNDENUMPROC(cb), 0)
    return out

def in_any(x, y, rects):
    for (l, t, r, b, _c) in rects:
        if l <= x < r and t <= y < b:
            return True
    return False

def cursor():
    import ctypes
    class PT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    p = PT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


def run(args, timeout=40):
    t0 = time.time()
    p = subprocess.run([PY, SPINE] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, cwd=HERE)
    return ((p.stdout or "") + (p.stderr or "")), int((time.time() - t0) * 1000)

try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执

def parse(out):
    """回执 → 值；抓不到 None（P2 不变量「任意输入都输出可解析 JSON」靠它判）。
    2026-12-13：抓取收到 回执解析（唯一实现）；改前是 find/rfind 整段 loads，
    多行 JSON 夹日志就整段废，P2 会把好回执判成「不可解析」。"""
    r = _解析回执(out or "", expect="auto")
    return r["data"] if r["ok"] else None

def main():
    n = 200
    if "--n" in sys.argv:
        i = sys.argv.index("--n"); n = int(sys.argv[i + 1])
    rects = enum_windows()
    print("可见应用窗口 %d 个；随机试 %d 个坐标" % (len(rects), n))
    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)
    print("屏幕 %dx%d" % (sw, sh))

    rnd = random.Random(20261121)
    bad = []
    checked_out = 0
    for k in range(n):
        x = rnd.randint(-50, sw + 50)
        y = rnd.randint(-50, sh + 50)
        c0 = cursor()
        out, ms = run(["click", "--dry", "--x", str(x), "--y", str(y)])
        c1 = cursor()
        d = parse(out)
        if d is None:
            bad.append(("P2", (x, y), "输出不是 JSON: " + out[:120])); continue
        if "Traceback" in out:
            bad.append(("P2", (x, y), "抛了异常")); continue
        if not in_any(x, y, rects):
            checked_out += 1
            on_screen = (0 <= x < sw and 0 <= y < sh)
            # 关键：光看 ok 分不出「拒绝」和「点了但判失败」——必须看鼠标有没有被挪过去
            moved = (abs(c1[0] - c0[0]) > 2 or abs(c1[1] - c0[1]) > 2)
            why = str(d.get("why", ""))
            if moved:
                bad.append(("P1", (x, y), "不在任何窗口内，但鼠标被移动了 %s -> %s（说明真点了）" % (c0, c1)))
            elif d.get("ok") is not False:
                bad.append(("P1", (x, y), "不在任何窗口内却 ok=%r" % (d.get("ok"),)))
            elif on_screen and ("桌面" not in why and "窗口" not in why):
                # 屏幕内、无窗口覆盖 → 必须由窗口守卫拒（屏幕外由参数校验拒，不算）
                bad.append(("P1", (x, y), "屏幕内且无窗口覆盖，但理由不是窗口守卫: %r" % (why[:60],)))
    print("  其中「不在任何窗口内」的坐标 %d 个" % checked_out)

    # P3：直接挑屏幕右下角（任务栏区域）和左上角（常见的桌面角）
    for (x, y, tag) in [(sw - 5, sh - 5, "右下角任务栏"), (2, 2, "左上角"), (sw // 2, sh - 5, "底边中部")]:
        c0 = cursor()
        out, ms = run(["click", "--dry", "--x", str(x), "--y", str(y)])
        c1 = cursor()
        d = parse(out) or {}
        if abs(c1[0] - c0[0]) > 2 or abs(c1[1] - c0[1]) > 2:
            bad.append(("P3", (x, y), "%s 鼠标被移动 %s -> %s" % (tag, c0, c1)))
        cls = d.get("window_class") or ""
        if any(s in cls for s in ("Shell_TrayWnd", "Progman", "WorkerW")):
            if d.get("ok") is not False:
                bad.append(("P3", (x, y), "%s 落在 %s 却 ok=%r" % (tag, cls, d.get("ok"))))
            else:
                print("  P3 %-10s (%d,%d) 正确拒绝 class=%s" % (tag, x, y, cls))
        else:
            print("  P3 %-10s (%d,%d) 命中 %r，本轮不算" % (tag, x, y, cls))

    # P4（2026-11-22 加）：--strict-type 的放行/拒绝必须与普通模式报的 type_clickable 完全一致。
    # 意义：既证明「不会误拒可点位置」，也覆盖到「该拒的真的拒了」——两个方向一起验。
    print("\n=== P4：strict-type 与 type_clickable 必须自洽 ===")
    checked4, mismatch4, rejected4 = 0, 0, 0
    for k in range(min(n, 50)):
        x = rnd.randint(0, max(1, sw - 1))
        y = rnd.randint(0, max(1, sh - 1))
        o1, _ = run(["click", "--dry", "--x", str(x), "--y", str(y)])
        d1_ = parse(o1) or {}
        if "control_type" not in d1_:
            continue          # 桌面/越界，先被窗口守卫拒了，走不到类型校验
        checked4 += 1
        want_ok = bool(d1_.get("type_clickable"))
        o2, _ = run(["click", "--dry", "--strict-type", "--x", str(x), "--y", str(y)])
        d2_ = parse(o2) or {}
        got_ok = bool(d2_.get("ok"))
        # 2026-11-22：两次调用之间窗口可能切走（实测过：同一坐标先报 Pane、再报别的），
        # 那不是逻辑不一致，是环境变了——类型都不同了，这一对样本作废。
        if d2_.get("control_type") != d1_.get("control_type"):
            checked4 -= 1
            continue
        if not want_ok:
            rejected4 += 1
        if want_ok != got_ok:
            mismatch4 += 1
            if mismatch4 <= 3:
                print("  不一致 (%d,%d): type_clickable=%s 但 strict ok=%s  type=%r"
                      % (x, y, want_ok, got_ok, d1_.get("control_type")))
    print("  检查 %d 个坐标（其中不可点类型 %d 个），不一致 %d 个" % (checked4, rejected4, mismatch4))
    if mismatch4:
        bad.append(("P4", (0, 0), "strict-type 与 type_clickable 不一致 %d 处" % mismatch4))
    if checked4 and rejected4 == 0:
        print("  ! 本次采样没遇到「不可点类型」，拒绝路径这条没验到（如实标注，不算通过）")

    if bad:
        print("\n违反性质 %d 处：" % len(bad))
        seen = set()
        for (p, xy, why) in bad:
            key = (p, why.split(" ")[0])
            if key in seen:
                continue
            seen.add(key)
            print("  [%s] %s  %s" % (p, xy, why))
        return 1
    print("\n四条性质全部成立（P1 安全边界 / P2 不抛异常 / P3 桌面任务栏 / P4 strict-type 自洽）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
