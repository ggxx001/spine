# 测试_start行目标.py —— start 行带目标（节点 4fb893ef）的验收测试
#
# 只锁不变量，不锁 formula / 不锁 UI / 不锁实现：
#   1) 有目标的动作（给窗口标题 / 给 --hwnd / 给屏幕坐标压在某个窗口上）→ start 行的
#      target_hwnd 是个非零整数，target_rect 是 4 个整数且宽高 > 0；
#   2) 无目标的动作（status / windows / verbs / ps / lease）→ target_hwnd 与 target_rect 都是 null；
#   3) 动作**成不成功不影响** start 行有没有目标（find 一个找不到的名字仍然带目标：目标只从参数推，
#      不看执行结果）—— 这条是「不许用结果倒推目标」的护栏；
#   4) rect 只跟 hwnd 走：hwnd 为 null 时 rect 必须也是 null；
#   5) 事件流 _rect4 的入参过滤（长度 4、元素可转数字、宽高 > 0，否则 None）。
#
# 全程不动真键鼠：只有 find（只读认窗口）、click --dry（演练不点）、以及 status/windows/verbs/ps/lease。
# 靶窗是本测试自己起的 Tk 小窗，用时 <3s，跑完即销毁；起子进程一律 CREATE_NO_WINDOW（不弹黑框）。
#
# 用法：python 测试_start行目标.py            → 全绿 rc=0，有 FAIL rc=1
#      python 测试_start行目标.py --keep-ev  → 保留临时事件流副本路径打印出来（排查用）
import ctypes
import ctypes.wintypes as W
import json
import os
import subprocess
import sys
import time

PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
# 2026-12-14（节点 73fc38d0）：路径**跟本文件走**，不再写死主树 D:\嘎嘎大鱼 —— 写死的话在 worktree
# 里跑会把 worktree 的测试文件配上主树的脊髓统/事件流（改了一份、绿的却是另一份）。事件流落点从
# 事件流自己的 EV_PATH() 取（它才是唯一真相），取不到才退工作区根的 运行\事件流.jsonl。
DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(DIR))          # 工具\界面反射 → 工作区根（worktree 或主树）
SPINE = os.path.join(DIR, "脊髓统.py")
# 2026-12-14（节点 73fc38d0 fix-2 m4）：不设 SPINE_EV_PATH 时**默认落到系统 temp\**（绝不默认写
# 生产流 运行\事件流.jsonl）；显式设了 SPINE_EV_PATH 才用它。
import tempfile as _tempfile
_ENV_EV = (os.environ.get("SPINE_EV_PATH") or "").strip()
if _ENV_EV:
    EV = _ENV_EV
else:
    EV = os.path.join(_tempfile.gettempdir(), "spine-starttarget-ev.jsonl")
    try:
        if os.path.exists(EV):
            os.remove(EV)
    except Exception:
        pass
TITLE = "spine-node73-starttarget-selftest"
CREATE_NO_WINDOW = 0x08000000
u32 = ctypes.WinDLL("user32", use_last_error=True)
# 2026-12-14 债 core-start-target-test-fixed-screen-coords：本档要按屏幕尺寸摆靶窗、
# 还要用 WindowFromPoint 判「这个点压在哪个顶层窗上」，而脊髓统那边是 per-monitor-v2 aware。
# 本进程不设的话，150% 缩放下这里报的是虚拟化坐标、对面报物理像素，同一个 (x,y) 指的不是一个地方。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        u32.SetProcessDPIAware()
    except Exception:
        pass

ENV = {k: v for k, v in os.environ.items() if k not in ("SPINE_EV_PATH", "SPINE_EV_BASE")}
ENV.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
# 子进程写到本测试读的同一份账本：EV = 显式 SPINE_EV_PATH，或默认系统 temp 文件（fix-2 m4）。
# SPINE_EV_BASE 一并隔离到 EV 所在目录，避免 事件流.DEFAULT_PATH 被任何路径读到生产流。
ENV["SPINE_EV_PATH"] = EV
ENV["SPINE_EV_BASE"] = os.path.dirname(EV)

fails = []


def check(cond, msg, detail=""):
    if cond:
        print("PASS  " + msg)
    else:
        print("FAIL  " + msg + ("  | " + detail if detail else ""))
        fails.append(msg)
    return bool(cond)


def fsize(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def tail_rows(off):
    """从 off 读新增的完整行（半行不算）。"""
    try:
        with open(EV, "rb") as f:
            f.seek(off)
            raw = f.read()
    except OSError:
        return []
    cut = raw.rfind(b"\n")
    if cut < 0:
        return []
    out = []
    for ln in raw[:cut + 1].decode("utf-8", "replace").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out


def root_hwnd(tk):
    """Tk 窗口的顶层 hwnd（GA_ROOT=2），和脊髓统 is_desktop/GA_ROOT 的口径一致。"""
    child = u32.GetParent(tk.winfo_id()) or tk.winfo_id()
    return int(u32.GetAncestor(ctypes.c_void_p(child), 2) or child)


def run_verb(verb, args, pump=None, timeout=60):
    """跑一条动词，返回它的 start 行（以及是否成功）。pump() 在等待时被反复调用。"""
    return run_many([(verb, args)], pump=pump, timeout=timeout)[0]


def run_many(items, pump=None, timeout=60):
    """并发跑一组动词，返回按 items 顺序的 (start 行, rc, stderr)。

    事件流 _put 有跨进程文件锁，多进程并发写同一账本安全；按 pid 取各自的第一条 start 行。
    """
    off = fsize(EV)
    procs = []
    for verb, args in items:
        p = subprocess.Popen([PY, SPINE, verb] + list(args), cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=CREATE_NO_WINDOW, env=ENV)
        procs.append((verb, args, p))
    t_end = time.time() + timeout
    while any(p.poll() is None for _, _, p in procs) and time.time() < t_end:
        if pump:
            try:
                pump()
            except Exception:
                pass
        time.sleep(0.02)
    outs = []
    for verb, args, p in procs:
        if p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass
        try:
            out, err = p.communicate(timeout=20)
        except Exception:
            p.kill()
            out, err = b"", b""
        outs.append((p.pid, p.returncode, err))
    rows = tail_rows(off)
    res = []
    for pid, rc, err in outs:
        st = None
        for r in rows:
            if r.get("pid") == pid and r.get("phase") == "start":
                st = r
                break       # 取第一条（trace_begin 打的那条就是动作入口那条）
        res.append((st, rc, err))
    return res


def is_rect4(v):
    return isinstance(v, list) and len(v) == 4 and all(isinstance(x, int) for x in v)


def main():
    sys.path.insert(0, DIR)
    print("== 5) 事件流 _rect4 的入参过滤 ==")
    try:
        import 事件流 as ev_mod
    except Exception as e:
        check(False, "能 import 事件流", repr(e))
        ev_mod = None
    if ev_mod is not None:
        r4 = getattr(ev_mod, "_rect4", None)
        check(callable(r4), "事件流 有 _rect4")
        if callable(r4):
            check(r4([10, 20, 300, 200]) == [10, 20, 300, 200], "_rect4 正常 4 元数原样保留")
            check(r4((1, 2, 3, 4)) == [1, 2, 3, 4], "_rect4 接受 tuple")
            check(r4([1, 2, 3]) is None, "_rect4 长度 3 → None")
            check(r4([1, 2, 3, 4, 5]) is None, "_rect4 长度 5 → None")
            check(r4([1, 2, 0, 10]) is None, "_rect4 宽 0 → None")
            check(r4([1, 2, 10, -1]) is None, "_rect4 高 <0 → None")
            check(r4(None) is None, "_rect4 None → None")
            check(r4("10,20,30,40") is None, "_rect4 字符串 → None")
            check(r4([1, "x", 3, 4]) is None, "_rect4 非数字元素 → None")

    print("\n== 2) 无目标动作：start 行两个字段都是 null ==")
    _no_target = [("status", ()), ("windows", ("--json",)), ("verbs", ()),
                  ("ps", ()), ("lease", ("--op", "show")),
                  ("window", ()), ("msg", ("--list",))]
    for (verb, args), (st, rc, err) in zip(_no_target, run_many(_no_target)):
        if not check(st is not None, "%s 有 start 行" % verb,
                     (err or b"").decode("utf-8", "replace")[-160:]):
            continue
        check(st.get("target_hwnd") is None, "%s start.target_hwnd = null" % verb, repr(st.get("target_hwnd")))
        check(st.get("target_rect") is None, "%s start.target_rect = null" % verb, repr(st.get("target_rect")))

    print("\n== 1) 有目标动作：start 行带非空 target_hwnd + 正尺寸 rect ==")
    import tkinter as tk
    root = tk.Tk()
    try:
        root.title(TITLE)
        # 靶窗放在主屏右下、留边。原来写死 +2280+1230，换小屏 / 多屏 / 缩放一变就跑到屏外，
        # 后面 (c) 的 WindowFromPoint 也就压不到它（那是假红）。
        _cx, _cy = int(u32.GetSystemMetrics(0)), int(u32.GetSystemMetrics(1))
        root.geometry("200x90+%d+%d" % (max(0, _cx - 280), max(0, _cy - 220)))
        root.update()
        root.lift()
        hwnd_tk = root_hwnd(root)
        check(hwnd_tk > 0, "靶窗拿到顶层 hwnd", str(hwnd_tk))

        def pump():
            root.update()
            time.sleep(0.02)

        # (c) 的期望值先用独立实现算：取靶窗中心（WindowFromPoint + GA_ROOT）。
        _r = W.RECT()
        u32.GetWindowRect(ctypes.c_void_p(hwnd_tk), ctypes.byref(_r))
        x, y = (int(_r.left) + int(_r.right)) // 2, (int(_r.top) + int(_r.bottom)) // 2
        pt = W.POINT(int(x), int(y))
        under = int(u32.WindowFromPoint(pt) or 0)
        under = int(u32.GetAncestor(ctypes.c_void_p(under), 2) or under) if under else 0

        # 四个只读/dry 动词并发跑（互不依赖），按 pid 取各自 start 行
        items = [
            ("find", ("--window", TITLE, "--name", "x", "--deadline-ms", "200")),
            ("find", ("--hwnd", str(hwnd_tk), "--name", "x", "--deadline-ms", "200")),
            ("click", ("--dry", "--x", str(x), "--y", str(y))),
            ("find", ("--window", TITLE, "--name", "这个字一定不存在-3f9b", "--deadline-ms", "150")),
        ]
        (st, rc, err), (st_b, rc_b, err_b), (st_c, rc_c, err_c), (st_d, rc_d, err_d) = \
            run_many(items, pump=pump)

        # (a) 给标题：目标来自 --window
        if check(st is not None, "find --window 有 start 行", (err or b"").decode("utf-8", "replace")[-160:]):
            check(st.get("target_hwnd") == hwnd_tk, "find --window 的 start.target_hwnd = 靶窗",
                  "got=%r want=%r" % (st.get("target_hwnd"), hwnd_tk))
            check(is_rect4(st.get("target_rect")), "find --window 的 start.target_rect 是 4 元整数",
                  repr(st.get("target_rect")))
            r = st.get("target_rect") or [0, 0, 0, 0]
            if is_rect4(st.get("target_rect")):
                check(r[2] > 0 and r[3] > 0, "find --window 的 rect 宽高 > 0", repr(r))

        # (b) 给 hwnd：目标来自 --hwnd（优先级最高那条）
        if check(st_b is not None, "find --hwnd 有 start 行"):
            check(st_b.get("target_hwnd") == hwnd_tk, "find --hwnd 的 start.target_hwnd = 传进来的 hwnd",
                  "got=%r want=%r" % (st_b.get("target_hwnd"), hwnd_tk))

        # (c) 给屏幕坐标压在某个窗口上：目标来自 window_at 反查。
        #     期望值用独立实现算（WindowFromPoint + GA_ROOT），不用「我以为的那个窗」——
        #     因为靶窗可能被别的窗口压住，规则是「坐标压在哪就是哪」。
        if check(st_c is not None, "click --dry --x/--y 有 start 行"):
            check(st_c.get("target_hwnd") == under, "click --dry 压 (x,y) 上 → start.target_hwnd = 该点顶层窗",
                  "got=%r want=%r" % (st_c.get("target_hwnd"), under))
            check(st_c.get("target_hwnd") is not None, "click --dry 压在有窗的地方 → target_hwnd 非空", repr(under))
            check(is_rect4(st_c.get("target_rect")), "click --dry 的 start.target_rect 是 4 元整数",
                  repr(st_c.get("target_rect")))

        # (d) 3) 结果无关：find 一个必然找不到的名字，start 行照样带目标
        if check(st_d is not None, "find 找不到名字时也有 start 行"):
            check(st_d.get("target_hwnd") == hwnd_tk,
                  "find 未命中时 start.target_hwnd 仍 = 靶窗（目标只从参数推，不看结果）",
                  "got=%r want=%r" % (st_d.get("target_hwnd"), hwnd_tk))
        # 4) hwnd/rect 同生共死
        st = st_d
        check((st.get("target_hwnd") is None) == (st.get("target_rect") is None),
              "hwnd 与 rect 同为 null 或同为非 null", "hwnd=%r rect=%r" % (st.get("target_hwnd"), st.get("target_rect")))
    finally:
        try:
            root.destroy()
        except Exception:
            pass

    print("\n== 汇总 ==")
    if fails:
        print("FAIL 共 %d 条：" % len(fails))
        for m in fails:
            print("  - " + m)
        print("失败 %d 条" % len(fails))
        return 1
    print("PASS 全部通过")
    print("失败 0 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
