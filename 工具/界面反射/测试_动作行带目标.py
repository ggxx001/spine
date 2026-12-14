# 测试_动作行带目标.py —— 动作类动词 start 行目标不变量（节点 73fc38d0 / fix-2）
#
# 指挥者裁定的三档语义（fix-2）：
#   a) 动作有天然目标（--window/--hwnd/落点窗口/元素所属窗等）→ 记那个窗口；
#   b) 动作按自身语义省略窗口也会在前台窗口上真实执行（act --name X 省略 --window、
#      key/type 无窗、无落点 scroll 等）→ 记发出瞬间的活动顶层窗口
#      （GetForegroundWindow → GA_ROOT，排除桌面类与自家 GagaHud* 类）及其 rect；
#   c) 动作被任何守卫拒绝、实际没有执行 → 一律 null + target_why（reject 传入），
#      不许挂前台窗或任何"意图窗"。
#
# 只锁不变量，不锁实现、不锁文案、不碰真屏幕：
#   1) 全部真实动作 verb（14 个）在可执行语义下都能带目标：key/type → fg/front_by_design；
#      无落点 scroll → fg/wheel_to_focus；其余动作无天然目标 → fg/fg_active_window；
#   2) 前台窗给不出来（None/0/桌面类/GagaHud* 类）→ null + target_why + target_unknown；
#   3) 查询类（status/windows/window/verbs/ps/lease…）、读动词（find/see/text）与只读
#      `msg --list` 恒 null + target_why；`msg` 带窗体参数仍是动作；
#   4) 天然目标优先级不变：元素/声明窗/落点 WindowFromPoint；key/type 有 --window 线索时
#      优先声明窗（a 档），无窗时才用发出瞬间活动顶层窗（b 档）；
#   5) a 档/ c 档优先级：被守卫拒绝的（rel 无窗、落点偏窗、落点空、reject 传入）→ null+why；
#   6) rect 只跟 hwnd 走：hwnd 为 null ⇔ rect 为 null，且要等于该窗口量出来的框；
#   7) _ACTION_VERBS 只含 CLI 里真实分派的 14 个动作 verb（m5），与无目标名单不相交。
#
# 全程离线：把 _fg_hwnd / _root / _class_of / _meas / _clue_hwnd / _hwnd_at / _argv
# 等外部读数换成假值，不发键、不点、不建窗、不写事件流；_fg_top 走真实现（不 patch），
# 所以桌面类/GagaHud 类排除与 GA_ROOT 归一都是走真调用路径验的。
#
# 用法：python 测试_动作行带目标.py      → 全绿 rc=0，有 FAIL rc=1
import io
import os
import sys

DIR = os.path.dirname(os.path.abspath(__file__))
if DIR not in sys.path:
    sys.path.insert(0, DIR)

import 事件流 as ev          # noqa: E402

FG = 0x1234                  # 假的「活动顶层窗」
ROOTED = 0xAB12              # 假的「归一 GA_ROOT 之后的窗」
CLUE = 0x5678                # 假的「命令行声明的窗」
RECT = [10, 20, 300, 200]    # 假的量出来的物理框

EXPECTED_ACTION_VERBS = frozenset({
    "click", "rclick", "dbl", "drag", "scroll", "type", "key", "act",
    "hover", "focus", "menu", "menupath", "msg", "settext",
})

fails = []


def check(cond, msg, detail=""):
    if cond:
        print("PASS  " + msg)
    else:
        print("FAIL  " + msg + ("  |  " + detail if detail else ""))
        fails.append(msg)
    return bool(cond)


class Fake(object):
    """把 _target_for 用到的那几个外部读数换成假值（只在本 with 里生效）。"""

    def __init__(self, fg=FG, cls="notepad", rect=RECT, clue=None, hit=None,
                 argv=None, rel=False, pt=None, dhint=None, tgt_on=True,
                 root=None):
        self.want = dict(fg=fg, cls=cls, rect=rect, clue=clue, hit=hit,
                         argv=argv, rel=rel, pt=pt, dhint=dhint, tgt_on=tgt_on,
                         root=root)
        self.old = {}

    def __enter__(self):
        m = ev
        self.old = {k: getattr(m, k) for k in
                    ("_fg_hwnd", "_root", "_class_of", "_meas", "_clue_hwnd",
                     "_hwnd_at", "_argv", "_rel_on", "_argv_pt", "_tgt_on",
                     "_argv_window_hwnd", "_is_input_overlay", "_fg_fallback_on")}
        w = self.want
        root = w["root"]
        m._fg_hwnd = lambda: w["fg"]
        m._root = (lambda h: root(h) if root else h)
        m._class_of = lambda h: w["cls"] if h else ""
        m._meas = lambda h: list(w["rect"]) if (w["rect"] and h) else None
        m._clue_hwnd = lambda target, gate: w["clue"]
        m._hwnd_at = lambda pt: (w["hit"] if pt and w["hit"] else None)
        m._argv = lambda: (w["argv"] or {})
        m._argv_window_hwnd = lambda: w["dhint"]
        m._rel_on = lambda: bool(w["rel"])
        m._argv_pt = lambda: w["pt"]
        m._is_input_overlay = lambda h: False
        m._fg_fallback_on = lambda: False
        # tgt_on=False 时用模块原来的 _tgt_on（真读 SPINE_EVT_TARGET 环境变量）
        m._tgt_on = (lambda: True) if w["tgt_on"] else self.old["_tgt_on"]
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(ev, k, v)
        return False


def tgt(verb, at=None, target_hwnd=None, target_rect=None, reject=None):
    return ev._target_for("start", verb, None, None, target_hwnd, target_rect,
                          at=at, reject=reject)


print("== 0) _ACTION_VERBS 口径（m5：只留 CLI 真实分派的 14 个动作 verb）==")
check(set(ev._ACTION_VERBS) == set(EXPECTED_ACTION_VERBS),
      "_ACTION_VERBS 恰好等于 14 个真实动作 verb",
      "actual=%s" % sorted(ev._ACTION_VERBS))
for v in sorted(EXPECTED_ACTION_VERBS):
    check(v in ev._ACTION_VERBS, "真实动作 verb %s 在白名单里" % v)
for v in ("choose", "click_rel", "dclick", "hotkey", "keys", "keyseq",
          "maximize_active", "move", "press", "scroll_bottom"):
    check(v not in ev._ACTION_VERBS, "多余/不存在的 verb %s 已从白名单删除" % v)
check("window" not in ev._ACTION_VERBS, "window 不在动作类白名单里（fix-1 C1）")
check("msg" in ev._ACTION_VERBS, "msg 本身仍是动作类（只读 --list 子路径单独处理）")
clash = sorted(set(ev._ACTION_VERBS) & set(ev._START_NO_TARGET_VERBS))
check(not clash, "动作类与无目标名单不相交", repr(clash))
for v in ("find", "see", "text", "status", "verify", "window"):
    check(v not in ev._ACTION_VERBS, "读/查询动词 %s 不在动作类里" % v)

print("\n== 1) 三档 b：可执行动作省略窗口 → 发出瞬间的活动顶层窗；天然语义 why 区分 ==")
FG_WHY = {"scroll": "wheel_to_focus"}
for v in sorted(EXPECTED_ACTION_VERBS):
    with Fake():
        hw, rc, src, why, unk = tgt(v)
    if v in ev._KEY_VERBS:
        want_why = "front_by_design"
    elif v == "scroll":
        want_why = "wheel_to_focus"
    else:
        want_why = "fg_active_window"
    check(hw == FG and rc == RECT and src == "fg" and why == want_why and unk is False,
          "%s：无天然目标（可执行）→ fg 目标 + rect + why=%s" % (v, want_why),
          "hwnd=%r rect=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))

print("\n== 2) 前台窗给不出来 / 桌面类 / GagaHud 类：一律 null + why，绝不编 ==")
for fg, tag in ((None, "无前台窗"), (0, "GetForegroundWindow=0")):
    for v in ("key", "scroll", "click", "act"):
        with Fake(fg=fg):
            hw, rc, src, why, unk = tgt(v)
        check(hw is None and rc is None and src is None and bool(why) and unk is True,
              "%s/%s：写空 + target_unknown + why" % (tag, v),
              "hwnd=%r rect=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))
for cls, tag in (("Progman", "桌面 Progman"), ("WorkerW", "桌面 WorkerW"),
                 ("GagaHudFrame", "自家 HUD 框"), ("GagaHudToast", "自家 HUD 提示")):
    for v in ("click", "act", "scroll", "key"):
        seen = []
        with Fake(cls=cls):
            real_class = ev._class_of
            ev._class_of = lambda h, _rc=real_class, _s=seen: (_s.append(h), _rc(h))[1]
            hw, rc, src, why, unk = tgt(v)
        check(hw is None and rc is None and src is None and why == "fg_unavailable"
              and unk is True and seen and seen[0] == FG,
              "%s 不算目标：%s 写空 + fg_unavailable（类名排除走真 _fg_top 路径，_class_of(FG) 被调用）" % (tag, v),
              "hwnd=%r rc=%r src=%r why=%r unk=%r seen=%r" % (hw, rc, src, why, unk, seen[:3]))

with Fake(cls=""):
    hw, rc, src, why, unk = tgt("click")
check(hw is None and rc is None and why == "fg_unavailable" and unk is True,
      "类名拿不到（空串）也算排除 → null + fg_unavailable",
      "hwnd=%r why=%r" % (hw, why))
with Fake(root=lambda h: ROOTED):
    hw, rc, src, why, unk = tgt("act")
check(hw == ROOTED and src == "fg" and why == "fg_active_window",
      "活动窗经 _root(GA_ROOT) 归一后才记账",
      "hwnd=%r src=%r why=%r" % (hw, src, why))

print("\n== 3) 查询类 / 读动词 / window / msg --list：恒 null + why ==")
for v in sorted(ev._START_NO_TARGET_VERBS):
    with Fake():
        hw, rc, src, why, unk = tgt(v)
    check(hw is None and rc is None and src is None and why == "query_no_target",
          "%s：恒 null + target_why=query_no_target（哪怕前台窗存在）" % v,
          "hwnd=%r rc=%r src=%r why=%r" % (hw, rc, src, why))
check("window" in ev._START_NO_TARGET_VERBS,
      "window 在无目标名单里（fix-1 C1）")
for v in ("find", "see", "text"):
    with Fake():
        hw, rc, src, why, unk = tgt(v)
    check(hw is None and rc is None and bool(why), "%s：读动词仍 null + why 必写" % v,
          "hwnd=%r why=%r" % (hw, why))

_old_argv = list(sys.argv)
try:
    sys.argv = ["脊髓统.py", "msg", "--list", "--window", "ignored-title"]
    with Fake(fg=FG, clue=CLUE):
        hw, rc, src, why, unk = tgt("msg")
finally:
    sys.argv = _old_argv
check(hw is None and rc is None and src is None and why == "query_no_target" and unk is True,
      "msg --list 只读路径：即使带窗体线索也恒 null + query_no_target",
      "hwnd=%r rc=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))

with Fake(clue=CLUE):
    hw, rc, src, why, unk = tgt("msg")
check(hw == CLUE and rc == RECT and src == "elem" and why == "element_window" and unk is False,
      "msg 带窗体参数（非 --list）仍按动作带目标（--hwnd 是元素所属窗：elem/element_window）",
      "hwnd=%r src=%r why=%r" % (hw, src, why))

print("\n== 4) 三档 a：天然目标优先于前台 ==")
with Fake(clue=CLUE):
    hw, rc, src, why, unk = tgt("act")
check(hw == CLUE and rc == RECT and src in ("elem", "arg"),
      "act 带 --hwnd 线索 → 用线索（元素窗优先），不盖成前台窗",
      "hwnd=%r rc=%r src=%r why=%r" % (hw, rc, src, why))
for v in ("key", "type"):
    with Fake(clue=CLUE, argv={"--window": "TargetWin"}):
        hw, rc, src, why, unk = tgt(v)
    check(hw == CLUE and rc == RECT and src == "arg" and why == "given_window" and unk is False,
          "%s 带显式 --window → 记声明窗（fix-3 C2：显式窗才是 a 档目标）" % v,
          "hwnd=%r rc=%r src=%r why=%r" % (hw, rc, src, why))
for v in ("key", "type"):
    with Fake(clue=CLUE, argv={"--fg": ""}):
        hw, rc, src, why, unk = tgt(v)
    check(hw == FG and rc == RECT and src == "fg" and why == "front_by_design" and unk is False,
          "%s 带 --fg → 记动作发出瞬间的实际前台窗（不看 clue/计划窗）（fix-3 C2）" % v,
          "hwnd=%r rc=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))
# 计划窗 A ≠ 实际前台 B：调用方传进来的 target_hwnd 是计划窗 A，argv 无显式窗口 → 必须记 B
PLAN_A = 0x5A5A
for v in ("key", "type"):
    with Fake(fg=FG, clue=PLAN_A, argv={}):
        hw, rc, src, why, unk = tgt(v, target_hwnd=PLAN_A, target_rect=[1, 2, 3, 4])
    check(hw == FG and rc == RECT and src == "fg" and why == "front_by_design" and unk is False,
          "%s 计划窗 A≠实际前台 B：不带窗口参数必须记 B（fix-3 C2 回归）" % v,
          "hwnd=%r rc=%r src=%r why=%r" % (hw, rc, src, why))
# key/type --hwnd 显式数值 → 记那个窗口
for v in ("key", "type"):
    with Fake(fg=FG, argv={"--hwnd": "0x7777"}):
        hw, rc, src, why, unk = tgt(v)
    check(hw == 0x7777 and src == "arg" and why == "given_window" and unk is False,
          "%s 带显式 --hwnd → 记 --hwnd 那个窗口（fix-3 C2）" % v,
          "hwnd=%r src=%r why=%r" % (hw, src, why))

# text 只有带 --click 才是动作类（fix-3 C3）
_old_argv2 = list(sys.argv)
try:
    sys.argv = ["脊髓统.py", "text", "--click"]
    with Fake(clue=CLUE, argv={"--window": "TargetWin"}):
        hw, rc, src, why, unk = tgt("text", target_hwnd=CLUE, target_rect=RECT)
    check(hw == CLUE and rc == RECT and src == "arg" and why == "given_window" and unk is False,
          "text --click 是动作类：带目标（fix-3 C3）", "hwnd=%r why=%r unk=%r" % (hw, why, unk))
    sys.argv = ["脊髓统.py", "text"]
    with Fake():
        hw, rc, src, why, unk = tgt("text")
    check(hw is None and rc is None and why == "query_no_target" and unk is True,
          "text 不带 --click 是查询类：null + query_no_target（fix-3 C3）",
          "hwnd=%r why=%r unk=%r" % (hw, why, unk))
finally:
    sys.argv = _old_argv2

with Fake(clue=CLUE, rel=True):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw == CLUE and rc == RECT and src == "pt_client" and why == "rel_client_in_window",
      "click --rel 且声明窗解析得出来 → 客户区落点语义不变",
      "hwnd=%r rc=%r src=%r why=%r" % (hw, rc, src, why))
with Fake(hit=0x9999):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw == 0x9999 and rc == RECT and why == "point_hit_abs", "click 落点压在某窗上 → 用落点窗口",
      "hwnd=%r why=%r" % (hw, why))
with Fake(hit=0x9999, dhint=0x9999):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw == 0x9999 and rc == RECT and src == "arg" and why == "declared_window_on_top",
      "click 声明窗与落点同窗（且在最上面）→ 记声明窗",
      "hwnd=%r src=%r why=%r" % (hw, src, why))

print("\n== 5) 三档 c：被守卫拒绝/未执行 → 保留 null+why（reject 通道 + 各拒绝路径）==")
for v in sorted(EXPECTED_ACTION_VERBS):
    with Fake():
        hw, rc, src, why, unk = tgt(v, reject="guard_refused")
    check(hw is None and rc is None and src is None and why == "guard_refused" and unk is True,
          "%s：reject 传入 → 一律 null + why（不挂前台窗）" % v,
          "hwnd=%r rc=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))
with Fake(clue=None, rel=True):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw is None and rc is None and src is None and why == "rel_needs_window" and unk is True,
      "click --rel 声明窗没了 → null + rel_needs_window + target_unknown",
      "hwnd=%r rc=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))
with Fake(hit=0x9999, dhint=0x7777):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw is None and rc is None and src is None and why == "point_off_declared_window" and unk is True,
      "click 声明了窗、落点被别的窗盖住 → null + point_off_declared_window",
      "hwnd=%r why=%r unk=%r" % (hw, why, unk))
with Fake(hit=None, dhint=0x7777):
    hw, rc, src, why, unk = tgt("click", at={"physical": [5, 5]})
check(hw is None and rc is None and src is None and why == "point_hit_none" and unk is True,
      "click 声明了窗、落点却无窗 → null + point_hit_none + target_unknown",
      "hwnd=%r rc=%r src=%r why=%r unk=%r" % (hw, rc, src, why, unk))

print("\n== 6) rect 只跟 hwnd 走（同生共死）==")
cases = []
for v in sorted(EXPECTED_ACTION_VERBS) + ["find", "status", "window"]:
    with Fake():
        cases.append((v, tgt(v)))
    with Fake(fg=None):
        cases.append((v + "/无前台", tgt(v)))
    with Fake(cls="GagaHudFrame"):
        cases.append((v + "/HUD", tgt(v)))
ok = all((h is None) == (r is None) for _, (h, r, _s, _w, _u) in cases)
check(ok, "hwnd 与 rect 同为 null 或同为非 null", repr(cases))
ok2 = all(r == RECT for _, (h, r, _s, _w, _u) in cases if h is not None)
check(ok2, "带目标的行 rect 等于量出来的框", repr(cases))

print("\n== 7) SPINE_EVT_TARGET=0 真通过环境变量关掉自动补齐 ==")
_old_env = os.environ.get("SPINE_EVT_TARGET")
try:
    os.environ["SPINE_EVT_TARGET"] = "0"
    with Fake(tgt_on=False):
        off = ev._tgt_on()
        hw, rc, src, why, unk = tgt("key")
    check(off is False and hw is None and rc is None and src is None and why is None and unk is False,
          "关掉时：SPINE_EVT_TARGET=0 解析为关，key 的 target/why/src/unknown 全空",
          "off=%r hwnd=%r rc=%r src=%r why=%r unk=%r" % (off, hw, rc, src, why, unk))
    os.environ["SPINE_EVT_TARGET"] = "1"
    with Fake(tgt_on=False):
        on = ev._tgt_on()
        hw, rc, src, why, unk = tgt("key")
    check(on is True and hw == FG and rc == RECT and src == "fg" and why == "front_by_design",
          "SPINE_EVT_TARGET=1 时重新启用天然目标与 fg 目标",
          "on=%r hwnd=%r why=%r" % (on, hw, why))
finally:
    if _old_env is None:
        os.environ.pop("SPINE_EVT_TARGET", None)
    else:
        os.environ["SPINE_EVT_TARGET"] = _old_env

print("\n== 8) 生产代码真实调用（不是死代码）==")
src_code = io.open(ev.__file__, encoding="utf-8").read()
check("v in _ACTION_VERBS" in src_code and "_fg_top()" in src_code,
      "事件流.py 里 _ACTION_VERBS 与 _fg_top() 在 _target_for 中有真实调用")
check(ev._fg_top is not None and callable(ev._fg_top),
      "事件流._fg_top 可调用")

if fails:
    print("\nFAIL %d 项：%s" % (len(fails), "; ".join(fails)))
    print("失败 %d 条" % len(fails))
else:
    print("\n全绿（失败 0 项）")
    print("失败 0 条")
sys.exit(0 if not fails else 1)
