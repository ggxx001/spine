# -*- coding: utf-8 -*-
"""测试_设值收口.py —— settext 收口判据（2026-12-13 债 ability-settext-bypass-foundation）

四条判据，全部用桩，不碰真键鼠、不对真实窗口写字：
  T1 闸拒零写入   桩「她 0.5 秒前动过键鼠」→ guard_common 返拒 → 目标控件收到的写事件 0
  T2 闸放行照写   桩「空闲 30 秒」→ 正常写入，回执七值齐全，先闸后写
  T3 认窗一致     真 目标.pick_window 跑假窗口表：唯一标题 / @fg 结论一致；同名歧义时拒
  T4 读回重试     值延迟两拍才生效 → 重试到稳定，回执里有 readback_ms/readback_tries；
                  顺带核 UIA 全局搜索超时被还原

用法:
  python 测试_设值收口.py                     # 测 设值.py（改后）
  python 测试_设值收口.py --module ..\..\.tmp\设值.py.bak-20261213-settext   # 测改前，要能看到红
"""
import sys
import os
import io
import json
import types
import argparse
import importlib.util
import importlib.machinery
import contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

FIELD_ORDER = ("ok", "state", "contract", "layer", "verb", "ms", "why")
RESULTS = []


def check(tag, name, cond, detail=""):
    RESULTS.append((tag, name, bool(cond), detail))
    print("   %s %s %s%s" % ("PASS" if cond else "FAIL", tag, name, ("  —— " + detail) if detail else ""))
    return bool(cond)


# ---------------------------------------------------------------- 桩：uiautomation
class FakeVP:
    def __init__(self, owner):
        self.owner = owner
        self._v = ""
        self.pending = None
        self.delay = 0
        self.reads = 0

    def SetValue(self, v):
        self.owner.events.append(("write", v))
        self.pending = v
        self.delay = self.owner.apply_reads

    @property
    def Value(self):
        self.reads += 1
        if self.pending is not None:
            if self.delay <= 0:
                self._v = self.pending
                self.pending = None
            else:
                self.delay -= 1
        self.owner.events.append(("read", self._v))
        return self._v


class FakeCtrl:
    ClassName = "Edit"
    ControlTypeName = "EditControl"
    IsEnabled = True
    IsReadOnly = False

    def __init__(self, owner, name):
        self.owner = owner
        self.Name = name
        self.vp = FakeVP(owner)

    def Exists(self, *a, **kw):
        return True

    def GetValuePattern(self):
        return self.vp


class FakeWin:
    ClassName = "Notepad"
    ControlTypeName = "WindowControl"

    def __init__(self, owner, hwnd, ctrl_name="正文"):
        self.owner = owner
        self.hwnd = hwnd
        self.Name = "记事本"
        self.ctrl = FakeCtrl(owner, ctrl_name)

    def Exists(self, *a, **kw):
        return True

    def EditControl(self, Name=None, **kw):
        self.owner.events.append(("EditControl", Name))
        return self.ctrl if Name == self.ctrl.Name else None


class FakeUIA(types.ModuleType):
    def __init__(self, hwnds=(100,), ctrl_name="正文", apply_reads=0):
        super().__init__("uiautomation")
        self.events = []
        self.timeout = 3.0
        self.timeout_sets = []
        self.apply_reads = apply_reads
        self.wins = {int(h): FakeWin(self, int(h), ctrl_name) for h in hwnds}

    def ControlFromHandle(self, h):
        self.events.append(("ControlFromHandle", int(h)))
        return self.wins.get(int(h))

    def WindowControl(self, **kw):
        self.events.append(("WindowControl", dict(kw)))
        return self.wins.get(100)

    def GetGlobalSearchTimeout(self):
        return self.timeout

    def SetGlobalSearchTimeout(self, t):
        self.timeout_sets.append((self.timeout, t))
        self.timeout = t

    # 计数
    def writes(self):
        return [e for e in self.events if e[0] == "write"]

    def touched(self):
        return [e for e in self.events if e[0] in ("ControlFromHandle", "WindowControl", "EditControl")]


# ---------------------------------------------------------------- 桩：闸门
def make_gate(allow, why="", kind="", order=None):
    m = types.ModuleType("闸门")
    m.LAST = {}

    def guard_common(**kw):
        if order is not None:
            order.append("gate")
        m.LAST = dict(kw)
        return (allow, why, kind)

    m.guard_common = guard_common
    return m


# ---------------------------------------------------------------- 桩：目标（真 pick_window + 假窗口表）
class FakeU32:
    def __init__(self, fg=100):
        self.fg = fg

    def GetForegroundWindow(self):
        return self.fg

    def GetSystemMetrics(self, i):
        return {76: 0, 77: 0, 78: 1920, 79: 1080}.get(i, 0)


def win(hwnd, title="记事本", pid=555, rect=(0, 0, 800, 600), cls="Notepad"):
    return {"hwnd": hwnd, "title": title, "cls": cls, "pid": pid, "rect": list(rect),
            "minimized": False, "maximized": False}


def use_target(wins, fg=100):
    """把真 目标.py 的窗口表与 u32 换成假的 —— pick_window 自己的判据照跑。"""
    import 目标 as T
    T.enum_windows = lambda: [dict(w) for w in wins]
    T.u32 = FakeU32(fg)
    return T


# ---------------------------------------------------------------- 加载被测模块
def install(mod, uia):
    """桩装两处：sys.modules（新版本在函数内 import）和模块的 ua 属性（老版本模块级 import 已绑死）。"""
    sys.modules["uiautomation"] = uia
    if hasattr(mod, "ua"):
        mod.ua = uia
    return uia


def load(mod_path, name="settext_ut"):
    # 备份文件名没有 .py 后缀，spec_from_file_location 猜不出 loader，这里显式给 SourceFileLoader
    loader = importlib.machinery.SourceFileLoader(name, mod_path)
    spec = importlib.util.spec_from_file_location(name, mod_path, loader=loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_main(mod, argv):
    """调被测模块的 main，抓 stdout 里的回执。老版本 main() 只吃 sys.argv，兼容两种签名。"""
    buf = io.StringIO()
    err = io.StringIO()
    old_argv = sys.argv
    sys.argv = ["设值.py"] + list(argv)
    rc = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            try:
                try:
                    rc = mod.main(list(argv))
                except TypeError:  # 老版本 main() 只吃 sys.argv
                    rc = mod.main()
            except SystemExit as e:  # argparse 不认新旗标 / 模块自己 sys.exit
                rc = e.code if isinstance(e.code, int) else 2
    finally:
        sys.argv = old_argv
    txt = buf.getvalue().strip().splitlines()
    d = {}
    for line in txt:
        try:
            d = json.loads(line)
        except Exception:
            pass
    note = err.getvalue().strip().splitlines()
    return rc, d, (buf.getvalue() + ("\n[stderr] " + note[-1] if note else ""))


# ---------------------------------------------------------------- T1 闸拒零写入
def t1_gate_refuse(mod):
    print("-- T1 闸拒零写入（桩：她 0.5 秒前动过键鼠）")
    uia = install(mod, FakeUIA())
    why = "让位闸：她 0.5 秒前还在动键鼠（低级钩子判定）（预算 0.0s，已等 0.00s）"
    sys.modules["闸门"] = make_gate(False, why, "yield")
    use_target([win(100)])
    rc, d, raw = run_main(mod, ["--window", "记事本", "--name", "正文", "--text", "不许写进来"])
    check("T1", "目标控件收到的写事件 = 0", len(uia.writes()) == 0, "writes=%d events=%s" % (len(uia.writes()), uia.events[:4]))
    check("T1", "连控件都没去碰（ControlFromHandle=0）", len(uia.touched()) == 0, "touched=%s" % (uia.touched()[:3],))
    check("T1", "回执 ok=False", d.get("ok") is False, json.dumps({k: d.get(k) for k in ("ok", "state", "gate")}, ensure_ascii=False))
    check("T1", "state=refused", d.get("state") == "refused", "state=%r" % (d.get("state"),))
    check("T1", "gate 带闸门原因", bool(d.get("gate")) and "让位闸" in str(d.get("gate")), "gate=%r" % (d.get("gate"),))
    check("T1", "rc 非 0", rc != 0, "rc=%r" % (rc,))
    return raw


# ---------------------------------------------------------------- T2 闸放行照写
def t2_gate_allow(mod):
    print("-- T2 闸放行照写（桩：空闲 30 秒）")
    uia = install(mod, FakeUIA())
    order = []
    sys.modules["闸门"] = make_gate(True, "", "", order=order)
    use_target([win(100)])
    rc, d, raw = run_main(mod, ["--window", "记事本", "--name", "正文", "--text", "写进来"])
    write_idx = [i for i, e in enumerate(uia.events) if e[0] == "write"]
    check("T2", "确实写了一次", len(uia.writes()) == 1, "writes=%s" % (uia.writes(),))
    check("T2", "先过闸再写", order == ["gate"] and write_idx and write_idx[0] >= 1, "order=%s events=%s" % (order, uia.events[:3]))
    check("T2", "回执 ok=True", d.get("ok") is True, json.dumps({k: d.get(k) for k in ("ok", "state")}, ensure_ascii=False))
    check("T2", "state=ok", d.get("state") == "ok", "state=%r" % (d.get("state"),))
    missing = [k for k in FIELD_ORDER if k not in d]
    check("T2", "七值齐全", not missing, "missing=%s keys=%s" % (missing, [k for k in d][:12]))
    check("T2", "contract=spine-receipt/1", d.get("contract") == "spine-receipt/1", "contract=%r" % (d.get("contract"),))
    check("T2", "layer=motor / verb=settext", d.get("layer") == "motor" and d.get("verb") == "settext",
          "layer=%r verb=%r" % (d.get("layer"), d.get("verb")))
    check("T2", "扩展字段保留 wrote/readback", d.get("wrote") == "写进来" and d.get("readback") == "写进来",
          "wrote=%r readback=%r" % (d.get("wrote"), d.get("readback")))
    check("T2", "ms 是整数", isinstance(d.get("ms"), int), "ms=%r" % (d.get("ms"),))
    check("T2", "rc=0", rc == 0, "rc=%r" % (rc,))
    return raw


# ---------------------------------------------------------------- T3 认窗一致
def t3_window(mod):
    print("-- T3 认窗一致（真 目标.pick_window 跑假窗口表）")
    uia = install(mod, FakeUIA())
    sys.modules["闸门"] = make_gate(True, "", "")
    raw = {}

    # (a) 唯一标题 → 与 pick_window 同一个 hwnd
    T = use_target([win(100, "记事本")], fg=100)
    pw, _ = T.pick_window("记事本")
    _, why = mod.resolve_window("记事本") if hasattr(mod, "resolve_window") else (None, "no resolve_window")
    got = mod.resolve_window("记事本")[0] if hasattr(mod, "resolve_window") else None
    check("T3a", "唯一标题：与 pick_window 同 hwnd", bool(got) and got["hwnd"] == (pw or {}).get("hwnd"),
          "pick_window=%s resolve=%s" % ((pw or {}).get("hwnd"), (got or {}).get("hwnd")))
    raw["a"] = "pick_window=%s resolve=%s" % ((pw or {}).get("hwnd"), (got or {}).get("hwnd"))

    # (b) @fg → 前台窗口
    T = use_target([win(100, "记事本"), win(101, "别的东西", rect=(0, 0, 400, 300))], fg=101)
    pw, _ = T.pick_window("")
    got = mod.resolve_window("@fg")[0] if hasattr(mod, "resolve_window") else None
    check("T3b", "@fg：与 pick_window 同 hwnd", bool(got) and got["hwnd"] == (pw or {}).get("hwnd"),
          "pick_window=%s resolve=%s" % ((pw or {}).get("hwnd"), (got or {}).get("hwnd")))

    # (c) 同名歧义 → pick_window 会猜面积大的（100），但写字必须拒
    T = use_target([win(100, "记事本", pid=555, rect=(0, 0, 1200, 900)),
                    win(101, "记事本", pid=777, rect=(0, 0, 300, 200))], fg=100)
    pw, _ = T.pick_window("记事本")
    got, why = mod.resolve_window("记事本") if hasattr(mod, "resolve_window") else (None, "no resolve_window")
    check("T3c", "同名歧义：pick_window 猜了 hwnd=%s（面积最大）" % ((pw or {}).get("hwnd"),), (pw or {}).get("hwnd") == 100,
          "pick_window=%s" % ((pw or {}).get("hwnd"),))
    check("T3c", "同名歧义：认窗拒（不给错窗写字）", got is None, "resolve=%r why=%r" % ((got or {}).get("hwnd"), why))
    check("T3c", "拒绝理由点出同名", "同名" in (why or "") or "同标题" in (why or ""), "why=%r" % (why,))
    uia.events.clear()
    rc, d, _ = run_main(mod, ["--window", "记事本", "--name", "正文", "--text", "别写错窗"])
    check("T3c", "歧义下零写入 + ok=False", len(uia.writes()) == 0 and d.get("ok") is False,
          "writes=%d ok=%r why=%r" % (len(uia.writes()), d.get("ok"), d.get("why")))
    raw["c"] = "pick_window=%s resolve=%s why=%s" % ((pw or {}).get("hwnd"), got, (why or "")[:40])

    # (d) pid 入口：唯一给 hwnd，重复拒
    T = use_target([win(100, "记事本", pid=555), win(101, "另一个", pid=777)], fg=100)
    got = mod.resolve_window("pid:555")[0] if hasattr(mod, "resolve_window") else None
    check("T3d", "pid:555 → 唯一窗口 100", bool(got) and got["hwnd"] == 100, "resolve=%r" % ((got or {}).get("hwnd"),))
    T = use_target([win(100, "记事本", pid=555), win(101, "另一个", pid=555)], fg=100)
    got, why = mod.resolve_window("pid:555") if hasattr(mod, "resolve_window") else (None, "")
    check("T3d", "pid 多窗 → 拒", got is None, "resolve=%r why=%r" % ((got or {}).get("hwnd"), why))
    return raw


# ---------------------------------------------------------------- T4 读回重试 + 超时还原
def t4_readback(mod):
    print("-- T4 读回重试到稳定 + UIA 全局超时还原")
    uia = install(mod, FakeUIA(apply_reads=2))
    sys.modules["闸门"] = make_gate(True, "", "")
    use_target([win(100)])
    rc, d, raw = run_main(mod, ["--window", "记事本", "--name", "正文", "--text", "慢慢生效",
                                "--readback-ms", "800", "--readback-poll", "20"])
    check("T4", "读到稳定（readback 等于写入）", d.get("readback") == "慢慢生效", "readback=%r" % (d.get("readback"),))
    check("T4", "readback_tries ≥ 2（真重试了）", int(d.get("readback_tries") or 0) >= 2, "tries=%r" % (d.get("readback_tries"),))
    check("T4", "readback_ms 有实际读数", isinstance(d.get("readback_ms"), int) and d["readback_ms"] >= 0,
          "readback_ms=%r" % (d.get("readback_ms"),))
    check("T4", "全局 UIA 超时被还原（3.0 → 1.0 → 3.0）",
          uia.timeout == 3.0 and (3.0, 1.0) in [tuple(x) for x in uia.timeout_sets],
          "timeout=%r sets=%r" % (uia.timeout, uia.timeout_sets))
    return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", default=os.path.join(HERE, "设值.py"))
    a = ap.parse_args()
    print("== settext 收口判据  module=%s" % a.module)
    # 老版本 import 时就会 SetGlobalSearchTimeout，先装桩再加载
    sys.modules["uiautomation"] = FakeUIA()
    mod = load(a.module)
    raw1 = t1_gate_refuse(mod)
    raw2 = t2_gate_allow(mod)
    raw3 = t3_window(mod)
    raw4 = t4_readback(mod)
    nfail = sum(1 for r in RESULTS if not r[2])
    print("== 共 %d 条断言，%d 失败" % (len(RESULTS), nfail))
    for tag, name, ok, detail in RESULTS:
        if not ok:
            print("   FAIL %s %s  —— %s" % (tag, name, detail))
    print("== 结论：%s" % ("PASS" if nfail == 0 else "FAIL"))
    return 0 if nfail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
