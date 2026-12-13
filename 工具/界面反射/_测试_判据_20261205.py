# -*- coding: utf-8 -*-
"""_测试_判据_20261205.py —— 判据层不变量测试（2026-12-05，节点 4182）

目的：把「判据的判据」钉住，让 评测\变异.py 有东西可杀。
只锁不变量（阈值语义 / 掩码语义 / 边界包含 / 类型判定 / 回执校验分支），
不锁公式形状、不锁快照、不锁实现细节。

用法：python _测试_判据_20261205.py
输出：末尾一行 JSON {"pass":N,"total":N,"fails":[...]}；有失败时退出码 1。
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np

import 变化判据 as C
import 元素状态 as E
import 判据uia as J
import 回执 as R
import 判据验收 as Y

CASES = []
FAILS = []
SKIPS = []


class _跳过(Exception):
    """缺依赖时显式跳过（m10：不许静默 return 装成通过——那看着像绿，其实什么都没测）。"""


def case(fn):
    CASES.append(fn)
    return fn


# ---------------------------------------------------------------- 变化判据：diff_mask
# 诊断文案片段（**不是契约**）：判据/找控件给的 why 是给人看的，改文案不该让测试假红，
# 但也不能完全不验——这里只钉「是哪一类失败」的特征片段，改文案时改这三个常量一处即可。
# 2026-12-14（tst-judge-assert-by-name-rest）：原先三处直接写中文字面量在断言里。
MSG_NOT_FOUND = "没找到"
MSG_OVER_BUDGET = "超预算"
MSG_NA = "不适用"


@case
def diff_mask_floor_exact():
    """差值正好等于 floor(8) 不算变化：8 > 8 为假。"""
    a = np.zeros((4, 4), np.int16)
    b = np.full((4, 4), 8, np.int16)
    m = C.diff_mask(a, b, np.zeros((4, 4)), np.zeros((4, 4), bool))
    assert not m.any(), "diff=8 应被 floor 挡住，实际 mask=%r" % m


@case
def diff_mask_floor_above():
    a = np.zeros((4, 4), np.int16)
    b = np.full((4, 4), 9, np.int16)
    m = C.diff_mask(a, b, np.zeros((4, 4)), np.zeros((4, 4), bool))
    assert m.all(), "diff=9 应超过 floor，实际 mask=%r" % m


@case
def diff_mask_sigma_three_times():
    """3σ 生效：σ=6 时阈值 18，差 19 算变化。"""
    a = np.zeros((3, 3), np.int16)
    b = np.full((3, 3), 19, np.int16)
    m = C.diff_mask(a, b, np.full((3, 3), 6.0), np.zeros((3, 3), bool))
    assert m.all(), "σ=6/diff=19 应判变化（阈值 3σ=18），实际 %r" % m


@case
def diff_mask_sigma_under_threshold():
    """同样的 σ=6、差 16：3σ=18 挡得住（2.5σ 就挡不住，锁系数）。"""
    a = np.zeros((3, 3), np.int16)
    b = np.full((3, 3), 16, np.int16)
    m = C.diff_mask(a, b, np.full((3, 3), 6.0), np.zeros((3, 3), bool))
    assert not m.any(), "diff=16 < 3σ=18 不应判变化，实际 %r" % m


@case
def diff_mask_flicker_masked():
    """idle 时动过的像素（flicker）永不算变化。"""
    a = np.zeros((3, 3), np.int16)
    b = np.full((3, 3), 80, np.int16)
    m = C.diff_mask(a, b, np.zeros((3, 3)), np.ones((3, 3), bool))
    assert not m.any(), "flicker 像素应被掩掉，实际 %r" % m


# ---------------------------------------------------------------- 变化判据：max_blob
@case
def max_blob_empty():
    assert C.max_blob(np.zeros((5, 5), bool)) == 0


@case
def max_blob_single():
    """面积按 1px 4 邻域膨胀后的掩码计：单像素 → 十字 5 像素。"""
    m = np.zeros((7, 7), bool)
    m[3, 3] = True
    assert C.max_blob(m) == 5, "单像素膨胀后应为 5，实际 %r" % C.max_blob(m)


@case
def max_blob_inner_block():
    """3x3 块经 4 邻域膨胀成十字（21 像素），面积按膨胀后掩码计。"""
    m = np.zeros((9, 9), bool)
    m[2:5, 2:5] = True
    assert C.max_blob(m) == 21, "3x3 膨胀后应为 21，实际 %r" % C.max_blob(m)


@case
def max_blob_two_blocks():
    m = np.zeros((9, 14), bool)
    m[2:5, 2:5] = True     # 膨胀后 21
    m[1:3, 10:12] = True   # 膨胀后 12，与前者不相连
    assert C.max_blob(m) == 21, "应取最大连通域 21，实际 %r" % C.max_blob(m)


# ---------------------------------------------------------------- 变化判据：blob_info（需要 cv2）
def _cv2_ready():
    try:
        import cv2  # noqa: F401
        return True
    except Exception:
        return False


def _需要cv2():
    """m10：缺 cv2 不是「通过」，是「跳过」——skip 会进 SKIPS 并打出来，不再静默算绿。"""
    if not _cv2_ready():
        raise _跳过("缺 cv2（blob_info 走 cv2 连通域）")


@case
def blob_info_empty():
    _需要cv2()
    assert C.blob_info(np.zeros((4, 4), bool)) == (0, -1, -1)


@case
def blob_info_single_component():
    _需要cv2()
    m = np.zeros((8, 8), bool)
    m[2:5, 2:5] = True
    area, cx, cy = C.blob_info(m)
    assert area == 9, "纯 cv2 连通域面积应为 9，实际 %r" % area
    assert abs(cx - 3.0) < 0.6 and abs(cy - 3.0) < 0.6, (cx, cy)


@case
def blob_info_takes_largest():
    _需要cv2()
    m = np.zeros((10, 10), bool)
    m[0:2, 0:2] = True       # 面积 4
    m[5:8, 5:8] = True       # 面积 9
    area, _, _ = C.blob_info(m)
    assert area == 9, "应取最大连通域 9，实际 %r" % area


@case
def blob_info_single_pixel():
    """单像素也要算一个连通域（面积 1）：空掩码才该返回 (0,-1,-1)。"""
    _需要cv2()
    m = np.zeros((5, 5), bool)
    m[1, 3] = True
    area, cx, cy = C.blob_info(m)
    assert area == 1, "单像素面积应为 1，实际 %r（把空掩码判据错写成 sum<=k 会在这里露）" % area
    assert abs(cx - 3.0) < 0.6 and abs(cy - 1.0) < 0.6, (cx, cy)


# ---------------------------------------------------------------- 变化判据：calibrate / anim
@case
def calibrate_static_no_flicker():
    stack = [np.zeros((3, 3), np.int16) for _ in range(4)]
    old = C.frames
    C.frames = lambda box, k, gap: stack
    try:
        sigma, flicker = C.calibrate((0, 0, 3, 3), k=4, gap=0)
    finally:
        C.frames = old
    assert not flicker.any(), "静止画面不应有 flicker"
    assert float(np.abs(sigma).max()) == 0.0


@case
def calibrate_flicker_threshold():
    """flicker 判据是 diffmax > 8：波动 8 不算，9 算。"""
    stack = []
    for i in range(4):
        f = np.zeros((2, 2), np.int16)
        f[0, 0] = 0 if i % 2 == 0 else 8   # 波动 8：不算
        f[0, 1] = 0 if i % 2 == 0 else 9   # 波动 9：算
        stack.append(f)
    old = C.frames
    C.frames = lambda box, k, gap: stack
    try:
        sigma, flicker = C.calibrate((0, 0, 2, 2), k=4, gap=0)
    finally:
        C.frames = old
    assert not bool(flicker[0, 0]), "波动 8 不应算 flicker"
    assert bool(flicker[0, 1]), "波动 9 应算 flicker"


@case
def anim_mask_static():
    stack = np.zeros((4, 3, 3), np.int16)
    anim, sigma = C.anim_mask(stack)
    assert not anim.any(), "静止栈不应报动画"


@case
def calibrate_default_frames():
    """默认采 10 帧（API 契约）。"""
    got = {}
    old = C.frames

    def fake(box, k, gap):
        got["k"] = k
        return [np.zeros((2, 2), np.int16) for _ in range(k)]

    C.frames = fake
    try:
        C.calibrate((0, 0, 2, 2), gap=0)
    finally:
        C.frames = old
    assert got["k"] == 10, "calibrate 默认应采 10 帧，实际 %r" % got


@case
def anim_mask_three_frames_flat():
    """3 帧时走「帧差波动」之外的分支，不能把整屏抖动判成动画区。"""
    stack = np.zeros((3, 3, 3), np.int16)
    stack[1, :, :] = 20
    anim, sigma = C.anim_mask(stack)
    assert not anim.any(), "3 帧交替不应判为动画区"


@case
def anim_mask_small_sigma_not_periodic():
    """σ=2.5 抖动（<3σ）不算周期性动画。"""
    stack = np.zeros((4, 3, 3), np.int16)
    for i, v in enumerate((97, 102, 97, 102)):
        stack[i, 0, 0] = v
    anim, sigma = C.anim_mask(stack)
    assert not bool(anim[0, 0]), "σ=2.5 不应判为动画区"


@case
def anim_mask_periodic_only():
    """单像素以 σ=3 持续抖动、其余静止：第一判据（σ>max(3,p60)）为假，靠周期性判据成真。
    锁的是「两判据取并」这一不变量。"""
    stack = np.zeros((4, 2, 2), np.int16)
    for i in range(4):
        stack[i, 0, 0] = 100 + (6 if i % 2 else 0)
    anim, sigma = C.anim_mask(stack)
    assert bool(anim[0, 0]), "周期性抖动像素应判为动画区"
    assert not bool(anim[1, 1]), "静止像素不应判为动画区"


# ---------------------------------------------------------------- 元素状态：diff
@case
def diff_identical():
    assert E.diff({"enabled": True}, {"enabled": True}) == {}


@case
def diff_rect_small_ignored():
    out = E.diff({"rect": [0, 0, 10, 10]}, {"rect": [5, 0, 15, 10]})
    assert out == {}, "5px 平移不算变化，实际 %r" % out


@case
def diff_rect_6px_reported():
    out = E.diff({"rect": [0, 0, 10, 10]}, {"rect": [6, 0, 16, 10]})
    assert "rect" in out, "6px 平移应算变化"


@case
def diff_none_one_side():
    out = E.diff({"value": None}, {"value": "x"})
    assert "value" in out, "一边有值一边 None 应算变化"


# ---------------------------------------------------------------- 元素状态：match_expect
@case
def match_expect_empty():
    ok, bad = E.match_expect({"enabled": True}, {})
    assert ok and bad == {}


@case
def match_expect_missing_field():
    ok, bad = E.match_expect({"enabled": True}, {"enabled": True, "value": "x"})
    assert not ok, "读不到的字段不能算符合"
    assert "value" in bad


@case
def match_expect_value_compare():
    ok, _ = E.match_expect({"enabled": True}, {"enabled": "True"})
    assert ok, "期望按字符串比较（'True' 与 True 同值）"


@case
def match_expect_mismatch():
    ok, bad = E.match_expect({"enabled": False}, {"enabled": True})
    assert not ok and "enabled" in bad


# ---------------------------------------------------------------- 元素状态：observe
@case
def observe_one_state_missing():
    seq = iter([{}, {"enabled": True}])
    r = E.observe(lambda: next(seq), lambda: None, settle=0, sleep=lambda s: None)
    assert r["changed"] is None, "任一次读不到就不下结论，实际 %r" % r


@case
def observe_field_changed():
    seq = iter([{"enabled": True}, {"enabled": False}])
    r = E.observe(lambda: next(seq), lambda: None, settle=0, sleep=lambda s: None)
    assert r["changed"] is True and r["keys"] == ["enabled"]


@case
def observe_rect_only():
    seq = iter([{"rect": [0, 0, 10, 10]}, {"rect": [0, 0, 30, 10]}])
    r = E.observe(lambda: next(seq), lambda: None, settle=0, sleep=lambda s: None)
    assert r["changed"] is True and r["keys"] == [], "只有 rect 变化时 changed 为真、keys 为空"


@case
def observe_default_settle():
    """默认 settle=0.15：动作后先等再读（API 契约）。"""
    got = {}

    def fake_sleep(s):
        got["s"] = s

    seq = iter([{"a": 1}, {"a": 1}])
    E.observe(lambda: next(seq), lambda: None, sleep=fake_sleep)
    assert got.get("s") == 0.15, "默认 settle 应为 0.15，实际 %r" % got


# ---------------------------------------------------------------- 元素状态：find_control
class _FakeCtrl(object):
    def __init__(self, name, kids=()):
        self.Name = name
        self._kids = list(kids)

    def GetChildren(self):
        return list(self._kids)


class _FakeAuto(object):
    def __init__(self, root):
        self._root = root

    def ControlFromHandle(self, hwnd):
        return self._root


@case
def find_control_by_name():
    target = _FakeCtrl("目标按钮")
    root = _FakeCtrl("窗口", [_FakeCtrl("别的"), target])
    old = E._uia_safe
    E._uia_safe = lambda: _FakeAuto(root)
    try:
        c, why = E.find_control(1, "目标按钮")
    finally:
        E._uia_safe = old
    assert c is target and why == "ok", (c, why)


@case
def find_control_missing():
    root = _FakeCtrl("窗口", [_FakeCtrl("别的")])
    old = E._uia_safe
    E._uia_safe = lambda: _FakeAuto(root)
    try:
        c, why = E.find_control(1, "不存在")
    finally:
        E._uia_safe = old
    assert c is None and MSG_NOT_FOUND in why, (c, why)


@case
def find_control_name_exact():
    """名字匹配是整串比，不是包含：'确定' 不能命中 '取消确定键'。"""
    root = _FakeCtrl("窗口", [_FakeCtrl("取消确定键")])
    old = E._uia_safe
    E._uia_safe = lambda: _FakeAuto(root)
    try:
        c, _ = E.find_control(1, "确定")
    finally:
        E._uia_safe = old
    assert c is None, "子串不应算命中"


@case
def find_control_missing_args():
    root = _FakeCtrl("窗口", [_FakeCtrl("x")])
    old = E._uia_safe
    E._uia_safe = lambda: _FakeAuto(root)
    try:
        c, why = E.find_control(0, "x")
    finally:
        E._uia_safe = old
    assert c is None and why == "缺 hwnd 或 name", (c, why)


@case
def find_control_budget_boundary():
    """节点预算 400：第 402 个被访问的控件不再看（预算语义）。"""
    target = _FakeCtrl("目标")
    root = _FakeCtrl("窗口", [target] + [_FakeCtrl("f%d" % i) for i in range(400)])
    old = E._uia_safe
    E._uia_safe = lambda: _FakeAuto(root)
    try:
        c, why = E.find_control(1, "目标")
    finally:
        E._uia_safe = old
    assert c is None and MSG_OVER_BUDGET in why, (c, why)


# ---------------------------------------------------------------- 回执：_type_ok
@case
def type_ok_bool_not_integer():
    assert not R._type_ok(True, "integer")
    assert R._type_ok(5, "integer")


@case
def type_ok_number_bool():
    assert not R._type_ok(True, "number")
    assert R._type_ok(1.5, "number") and R._type_ok(3, "number")


# ---------------------------------------------------------------- 回执：validate
def _schema(**kw):
    sch = {"api_version": "v1", "contract": "v1", "fields": {
        "api_version": {"type": "string", "required": True},
        "verb": {"type": "string", "required": True},
        "ok": {"type": "boolean", "required": True},
        "n": {"type": "integer"},
        "mode": {"type": "string", "enum": ["a", "b"]},
        "kind": {"type": "string", "const": "k1"},
    }}
    sch.update(kw)
    return sch


@case
def validate_missing_required():
    errs = R.validate({"verb": "click", "ok": True}, _schema())
    assert [e["error"] for e in errs] == ["missing_required"], errs


@case
def validate_type_mismatch():
    errs = R.validate({"api_version": "v1", "verb": "click", "ok": "yes"}, _schema())
    assert "type_mismatch" in [e["error"] for e in errs], errs


@case
def validate_ok():
    assert R.validate({"api_version": "v1", "verb": "click", "ok": True}, _schema()) == []


@case
def validate_api_version_mismatch():
    errs = R.validate({"api_version": "v2", "verb": "click", "ok": True}, _schema())
    assert any(e["error"] == "const_mismatch" and e["field"] == "api_version" for e in errs), errs


@case
def validate_contract_mismatch():
    sch = _schema()
    sch["fields"]["contract"] = {"type": "string"}
    errs = R.validate({"api_version": "v1", "contract": "v0", "verb": "click", "ok": True}, sch)
    assert any(e["error"] == "contract_mismatch" for e in errs), errs


@case
def validate_enum():
    errs = R.validate({"api_version": "v1", "verb": "click", "ok": True, "mode": "c"}, _schema())
    assert any(e["error"] == "enum_mismatch" for e in errs), errs


@case
def validate_const():
    errs = R.validate({"api_version": "v1", "verb": "click", "ok": True, "kind": "k2"}, _schema())
    assert any(e["error"] == "const_mismatch" and e["field"] == "kind" for e in errs), errs


@case
def validate_extra_field_strict():
    sch = _schema()
    sch["extra_fields"] = {"default": "reject"}
    errs = R.validate({"api_version": "v1", "verb": "click", "ok": True, "x": 1}, sch)
    assert any(e["error"] == "unexpected_field" for e in errs), errs
    # 默认（allow）不报
    assert R.validate({"api_version": "v1", "verb": "click", "ok": True, "x": 1}, _schema()) == []


@case
def validate_not_object():
    errs = R.validate([], _schema())
    assert errs and errs[0]["error"] == "not_object"


# ---------------------------------------------------------------- 回执：schema_problems
@case
def schema_problems_ok():
    assert R.schema_problems({"api_version": "v1", "contract": "v1"}) == []


@case
def schema_problems_missing_av():
    probs = R.schema_problems({"contract": "v1"})
    assert [p["error"] for p in probs] == ["schema_missing_api_version"]


@case
def schema_problems_contract_conflict():
    probs = R.schema_problems({"api_version": "v2", "contract": "v1"})
    assert any(p["error"] == "schema_version_conflict" and p["at"] == "contract" for p in probs), probs


@case
def schema_problems_const_conflict():
    probs = R.schema_problems({"api_version": "v2",
                               "fields": {"api_version": {"const": "v1"}}})
    assert any(p["error"] == "schema_version_conflict" and p["at"] == "fields.api_version.const"
               for p in probs), probs


# ---------------------------------------------------------------- 回执：inject
@case
def inject_keeps_existing():
    r = {"api_version": "keep", "verb": ""}
    R.inject(r, "click", _schema())
    assert r["api_version"] == "keep", "已有的 api_version 不许被覆盖"
    assert r["verb"] == "click", "空 verb 应补上"


@case
def inject_keeps_verb():
    r = {"verb": "type", "api_version": "v9"}
    R.inject(r, "click", _schema())
    assert r["verb"] == "type"


# ---------------------------------------------------------------- 回执：check_enabled
@case
def check_enabled_values():
    assert R.check_enabled({"SPINE_SCHEMA_CHECK": "1"})
    assert R.check_enabled({"SPINE_SCHEMA_CHECK": " TRUE "})
    assert not R.check_enabled({"SPINE_SCHEMA_CHECK": "0"})
    assert not R.check_enabled({})


# ---------------------------------------------------------------- 判据uia：judge
class _Rect(object):
    def __init__(self, l, t, r, b):
        self.left, self.top, self.right, self.bottom = l, t, r, b


class _Ctrl(object):
    ControlTypeName = "ButtonControl"
    ClassName = "Button"
    Name = "确定"

    def __init__(self, rect):
        self.BoundingRectangle = rect


class _FakePointAuto(object):
    def __init__(self, ctrl):
        self._ctrl = ctrl

    def ControlFromPoint(self, x, y):
        return self._ctrl


@case
def judge_boundary_inclusive():
    """矩形包含判定是闭区间：右下边界点也算命中。"""
    old = J.auto
    J.auto = _FakePointAuto(_Ctrl(_Rect(10, 20, 110, 120)))
    try:
        for x, y, want in ((10, 20, True), (110, 120, True), (60, 70, True),
                           (9, 20, False), (111, 120, False), (60, 121, False)):
            r = J.judge(x, y)
            assert r["ok"] is True, r
            assert r["contains"] is want, "(%d,%d) contains 期望 %s 实际 %s" % (x, y, want, r["contains"])
    finally:
        J.auto = old


@case
def judge_ms_unit():
    """ms 是毫秒：perf_counter 差 0.002s → 2.0ms。"""
    class _FakeTime(object):
        def __init__(self):
            self.vals = iter([10.0, 10.002])

        def perf_counter(self):
            return next(self.vals)

    old_a, old_t = J.auto, J.time
    J.auto = _FakePointAuto(_Ctrl(_Rect(0, 0, 100, 100)))
    J.time = _FakeTime()
    try:
        r = J.judge(5, 5)
    finally:
        J.auto, J.time = old_a, old_t
    assert r["ms"] == 2.0, "2ms=0.002s，实际 %r" % r["ms"]


@case
def judge_no_element():
    old = J.auto
    J.auto = _FakePointAuto(None)
    try:
        r = J.judge(5, 5)
    finally:
        J.auto = old
    assert r["ok"] is False and r["why"] == "no-element", r


@case
def judge_rect_failed():
    class _Bad(object):
        ControlTypeName = "ButtonControl"
        ClassName = "Button"
        Name = "坏控件"

        @property
        def BoundingRectangle(self):
            raise RuntimeError("gone")

    old = J.auto
    J.auto = _FakePointAuto(_Bad())
    try:
        r = J.judge(5, 5)
    finally:
        J.auto = old
    assert r["ok"] is False and "rect-failed" in r["why"], r


# ---------------------------------------------------------------- 判据验收：关卡（生产验收）
# 这些用例钉住「证据不足时拒」的具体边界：每条 check 都有正反两例，
# 变异.py 打 判据验收.py 时靠它们杀。
_身份 = {"pid": 99, "hwnd": 4242, "title": "靶窗", "build": "notepad.exe|99|1"}


def _点击(**kw):
    """2026-12-05（C2）：生产回执现在带身份证据（点前/点后的 pid/hwnd/title/build），
    夹具照生产那份写——不然夹具是「缺证据的回执」，正例本来就该红。"""
    d = {"ok": True, "effect": "screen", "pixel_changed": True, "pixel_area_trusted": True,
         "settle_confirmed": True, "window_hwnd": 4242, "window_pid": 99, "window_title": "靶窗",
         "window_build": _身份["build"], "fg_is_target": True, "pixel_changed_source": "screen",
         # 2026-12-05 fix-7（指挥者裁定 4，复审 C1）：光有 pixel_changed=True 这种自报布尔
         # 不再算「证据齐全」——生产回执里带的是像素差分**数值**（window_diff.changed_px）。
         # 夹具照生产写，否则正例本来就只有自报、判据该给未验证。
         "window_diff": {"changed_px": 37, "bbox": [1, 2, 16, 16], "center": [8, 8]},
         "identity_expected": dict(_身份), "identity_actual": dict(_身份)}
    d.update(kw)
    return d


def _打字(**kw):
    """生产 type 回执：带打前/打后的窗口身份与焦点证据。"""
    d = {"ok": True, "identity_expected": dict(_身份), "identity_actual": dict(_身份),
         "focus_before": "EditControl:正文", "focus_after": "EditControl:正文",
         "focus_kept": True}
    d.update(kw)
    return d


class 自读:
    """测试接缝（2026-12-05 fix-5 / C3）：把「判据自己回读」替换成给定正文。

    生产里这条由 判据实时回读() 用 UIA/Win32 直读目标控件；夹具没有真窗口，
    只能在这里注入一个确定的读数。**只在这一层用**——生产代码不会 import 它。
    """

    def __init__(self, 正文):
        self.正文 = 正文

    def __enter__(self):
        self._真 = Y.判据实时回读
        Y.判据实时回读 = lambda **kw: self.正文
        return self

    def __exit__(self, *a):
        Y.判据实时回读 = self._真
        return False


def _屏稳(box=(0, 0, 16, 16)):
    """判据自己连抓 3 帧是否一致。2026-12-05 fix-6（m5）：稳定绿改成判据自己抓帧后，
    屏幕上有东西在动（HUD/时钟/光标）时正例钉不死——这时跳过，不许伪造证据。"""
    帧 = [Y._抓帧(list(box)) for _i in range(3)]
    有效 = [h for h in 帧 if h is not None]
    return len(有效) >= 2 and len(set(有效)) == 1


@case
def 关卡_click_证据齐全放行():
    if not _屏稳():
        return
    r = Y.关卡("click", _点击(target_rect=[0, 0, 16, 16]))
    assert r["pass"] is True and r["拒因"] is None, r
def 关卡_click_像素归属没查到底红():
    r = Y.关卡("click", _点击(pixel_area_trusted=None))
    assert r["pass"] is False and "屏幕像素归属" in r["拒因"], r


@case
def 关卡_click_只信settle自报不算稳定绿_缺帧记未验证():
    """2026-12-05 fix-6（节点 4182 m5，复审 minor ⑤）：稳定绿不许只信 settle_confirmed 自报。
    2026-12-13（fix-stability）改口径：settle_confirmed=True、但没有落点矩形 → 判据抓不了帧
    → 「缺证据」记未验证（不再判红，也不再拿自报当稳定证据）：
    不放行（gate_pass=False）、级别不是绿、动作层结果保持（pass=True）。
    与 判无变化 同一构造的裁定一致（那边同样记未验证），口径统一在 _三帧稳定。"""
    r = Y.关卡("click", _点击(target_rect=None))
    assert r["pass"] is True and r["gate_pass"] is False and r["级别"] == "未验证", r
    # 2026-12-14（债 tst-judge-assert-by-name）：这里原来断言「拒因」里含中文子串「稳定绿」「未验证」。
    # 判据层的契约键是 ASCII id（判据验收.判据键），「拒因」只是拼给人看的显示文案——
    # 改一个字就假红，文案里恰好含这词又假绿。改成按 id 取 check、看它的三态字段。
    _c = [c for c in r["checks"] if c.get("id") == "stable_green"][0]
    assert _c["绿"] is None and _c["允许未验证"] is True, _c
    assert "settle_confirmed=True" in _c["why"] and "自抓 0/0" in _c["why"], _c
    assert "缺的是" in _c["why"], _c


@case
def 关卡_click_settle自报False但自抓帧一致_仍绿():
    """反过来：执行器自报 settle_confirmed=False，但判据自己抓到的帧一致 → 绿。
    结论只由判据自己抓的帧决定，自报既不背锅也不加分。"""
    if not _屏稳():
        return
    r = Y.关卡("click", _点击(target_rect=[0, 0, 16, 16], settle_confirmed=False))
    assert r["pass"] is True, r


@case
def 关卡_click_整窗差分来源不对红():
    r = Y.关卡("click", _点击(effect="ident", window_changed=True,
                             window_changed_source="screen", diff_regions={"near": {}}))
    assert r["pass"] is False and "PrintWindow" in r["拒因"], r


@case
def 关卡_click_整窗差分缺分区指纹_判红():
    """fix-5（裁定 3）：整窗变了却拿不到本轮分区指纹 = 差分新命中没绿。
    传了 nonce 就要求它必须绿，不再停在「未验证」放行。"""
    r = Y.关卡("click", _点击(effect="ident", ident_changed=True, window_changed=True,
                             window_changed_source="printwindow", diff_regions=None,
                             nonce="N1", diff_rows_before=["基线"],
                             diff_rows_after=["基线", "新行:N1"]))
    assert r["pass"] is False and r["级别"] == "红", r
    assert "差分新命中" in r["拒因"], r


@case
def 关卡_click_整窗差分齐全放行():
    r = Y.关卡("click", _点击(effect="ident", ident_changed=True, window_changed=True,
                             pixel_changed=False,
                             window_changed_source="printwindow",
                             # 2026-12-05（节点 4182 C4）：整窗变了必须带调用方 nonce ＋ 动作前后
                             # 的行证据；之前这条用例只是把回执塞满字段就期望放行。
                             nonce="N1", diff_rows_before=["基线"],
                             diff_rows_after=["基线", "新行:N1"],
                             diff_regions={"near": {"significant": True, "changed_px": 12,
                                                    "center": [3, 4]}}))
    assert r["pass"] is True, r


@case
def 关卡_click_身份缺hwnd_需声明_未验证不冒充绿():
    """fix-5（裁定 3）：身份两头都少了 hwnd = 没得比 = 身份类需声明。
    允许停在「未验证」（pass 保持），但级别不许是绿——也不许冒充核过。"""
    _缺 = dict(_身份, hwnd=None)
    r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False,
                             window_hwnd=None,
                             identity_expected=dict(_缺), identity_actual=dict(_缺)))
    assert r["级别"] == "未验证" and r["pass"] is True, r
    assert any(x.startswith("身份") for x in r["未验证"]), r


@case
def 关卡_click_前台不是目标窗口红():
    """2026-12-05 fix-6（节点 4182 C3，复审 critical ③）：fg_is_target=0（点完前台不是目标窗口，
    正是点错窗口的证据）必须红。改前只判「没出错 且 不是 None」，0 照样绿。"""
    r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False,
                             fg_is_target=False))
    assert r["pass"] is False and r["级别"] == "红", r
    assert "前台核对" in r["拒因"], r


@case
def 关卡_click_前台核对出错_缺前台证据_未验证():
    """fg_is_target=None（没数据/核对出错）→ 未验证，拒因写明「缺前台证据」，不许绿也不许红。"""
    r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False,
                             fg_is_target=None, fg_check_error="uia gone"))
    assert r["级别"] == "未验证" and r["pass"] is True, r
    assert "缺前台证据" in (r["拒因"] or ""), r


@case
def 关卡_click_非屏幕效应不查像素():
    """ident/focus 类效应不该被屏幕像素那两条挡住（否则等于把判据挪到别的动词上）。
    2026-12-05（m1 修正）：不查像素 ≠ 不查证据——effect=ident 必须带 ident_changed=True，
    否则「效应说自己变了、回执里没有变化字段」本身就是假的。"""
    r = Y.关卡("click", _点击(effect="ident", ident_changed=True, pixel_changed=False,
                             pixel_area_trusted=None, settle_confirmed=False))
    assert r["pass"] is True, r


@case
def 关卡_click_效应ident却没有任何变化红():
    """m1：effect=ident 但 ident_changed 没有 / 为 False → 红（旧版是空检查表放行）。"""
    r = Y.关卡("click", _点击(effect="ident", ident_changed=False))
    assert r["pass"] is False and "终态匹配" in r["拒因"], r


@case
def 关卡_click_效应none未声明_判红():
    """fix-5（裁定 3）：no_effect 没声明（没有 --expect none）= 判据没拿到终态证据。
    未验证不再放行，必须判红并写拒因。"""
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False))
    assert r["pass"] is False and r["级别"] == "红", r
    assert "终态匹配" in r["拒因"], r


@case
def 关卡_click_效应none声明无变化_抓不到帧记未验证():
    """声明了 --expect none，但判据抓不到帧（没有落点矩形）→ 缺独立证据。
    2026-12-13（fix-stability）改口径：「抓不到」不等于「没变化」，也不等于「变化了」——
    记未验证（不放行、不判红），动作层结果 ok 保持；与 验点击 的 screen 分支同构造同裁定。
    （fix-5 的那条「不许拿未验证冒充放行」仍然成立：gate_pass 必须 False。）"""
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False, expect_no_effect=True))
    assert r["pass"] is True and r["gate_pass"] is False and r["级别"] == "未验证", r
    assert "终态匹配" in r["拒因"] and "未验证" in r["拒因"], r


@case
def 关卡_click_效应none声明无变化_换窗红():
    """声明了 --expect none，但点完目标窗换了（window_hwnd_after 不同）→ 红：
    这不是「什么都没发生」，是点到了别人/窗口没了。"""
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False, expect_no_effect=True,
                             window_hwnd_after=999))
    assert r["pass"] is False and "no_effect" in r["拒因"], r


@case
def 关卡_click_效应none声明无变化_帧一致绿():
    """声明了 --expect none，判据自己连抓 3 帧一致 + 同一扇窗 → 绿（真·无变化终态）。
    帧来自真实屏幕固定小矩形（16x16）；抓不到/屏幕本来在动就跳过，由「抓不到帧=未验证」
    那条用例兜着（不在这里伪造证据——判据只认自己抓的帧）。"""
    box = [0, 0, 16, 16]
    帧 = [Y._抓帧(box) for _i in range(3)]
    if len([h for h in 帧 if h is not None]) < 2 or len(set([h for h in 帧 if h is not None])) > 1:
        return
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False, expect_no_effect=True,
                             target_rect=box))
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_type_读不回文字红():
    r = Y.关卡("type", {"ok": True}, 输入="abc", 后文本=None)
    assert r["pass"] is False and "终态回读" in r["拒因"], r


@case
def 关卡_type_回读里没有期望串红():
    r = Y.关卡("type", {"ok": True}, 输入="abc", 后文本="xyz")
    assert r["pass"] is False and "终态匹配" in r["拒因"], r


@case
def 关卡_type_正常落地放行():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 稳定=True, 轮询=2)
    assert r["pass"] is True, r


@case
def 关卡_type_没读够两轮红():
    """C2：type 必须有稳定绿 —— 只读到一次就放行等于认「偶发一次绿」。"""
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 读数=["abc"])
    assert r["pass"] is False and "稳定绿" in r["拒因"], r


@case
def 关卡_type_两轮读数都命中放行():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 读数=["abc", "abc"])
    assert r["pass"] is True, r


@case
def 关卡_type_读数只中了一轮红():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 读数=["abc", "xyz"])
    assert r["pass"] is False and "稳定绿" in r["拒因"], r


@case
def 关卡_type_身份需声明_未验证不冒充绿():
    """fix-5（裁定 3 / m3 改名）：身份是「需声明」类——没侧车就停在未验证。
    未验证 ≠ 绿：这里断言级别不是绿；身份类不判红也不冒充核过。"""
    with 自读("abc"):
        r = Y.关卡("type", {"ok": True}, 输入="abc", 后文本="abc", 稳定=True, 轮询=2)
    assert r["级别"] == "未验证" and r["pass"] is True, r
    assert any(x.startswith("身份") for x in r["未验证"]), r


@case
def 关卡_type_判据自己回读缺失_必红():
    """fix-5（C3 核心）：没有「判据自己回读」这条独立证据 → 判红，不许停在未验证放行。"""
    r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 稳定=True, 轮询=2)
    assert r["pass"] is False and r["级别"] == "红", r
    assert "判据自己回读" in r["拒因"], r


@case
def 关卡_type_追加顶掉原文红():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 前文本="原文还在", 后文本="abc",
                   稳定=True, 轮询=2)
    assert r["pass"] is False and "顶掉" in r["拒因"], r


@case
def 关卡_type_替换模式不算顶掉():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 前文本="原文还在", 后文本="abc", 替换=True,
                   稳定=True, 轮询=2)
    assert r["pass"] is True, r


@case
def 关卡_type_回读还在变红():
    with 自读("abc"):
        r = Y.关卡("type", _打字(), 输入="abc", 后文本="abc", 稳定=False, 轮询=3)
    assert r["pass"] is False and "稳定绿" in r["拒因"], r


@case
def 关卡_type_焦点身份变了红():
    d = {"ok": True, "focus_before": "EditControl:a", "focus_after": "ButtonControl:b",
         "focus_kept": False, "identity_expected": dict(_身份), "identity_actual": dict(_身份)}
    with 自读("abc"):
        r = Y.关卡("type", d, 输入="abc", 后文本="abc", 稳定=True, 轮询=2)
    assert r["pass"] is False and "焦点身份" in r["拒因"], r


@case
def 关卡_type_纯按键输入不适用终态匹配():
    with 自读(""):
        r = Y.关卡("type", _打字(), 输入="{ENTER}", 后文本="", 稳定=True, 轮询=2)
    assert r["pass"] is True, r
    why = [c for c in r["checks"] if c["判据"].startswith("终态匹配")][0]["why"]
    assert MSG_NA in why, r


@case
def 关卡_menu_没开事后验证放行():
    r = Y.关卡("menu", {"ok": True, "effect_state": "sent_unverified",
                        "verify": {"enabled": False}})
    assert r["pass"] is True, r


@case
def 关卡_menu_读不到目标pid红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": None, "new_windows": [{"h": 1}]}})
    assert r["pass"] is False and "pid" in r["拒因"], r


@case
def 关卡_menu_没有差分基线红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 0},
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1}]}})
    assert r["pass"] is False and "基线" in r["拒因"], r


@case
def 关卡_menu_未确认红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "sent_unverified",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": []}})
    assert r["pass"] is False and "终态匹配" in r["拒因"], r


@case
def 关卡_menu_partial_红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "partial",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": []}})
    assert r["pass"] is False, r


@case
def 关卡_menu_confirmed没有新窗口红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": []}})
    assert r["pass"] is False and "差分新命中" in r["拒因"], r


@case
def 关卡_menu_证据齐全放行():
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        # 2026-12-05（节点 4182 C4）：身份期望改取目标窗口真实所有者 pid
                        # （GetWindowThreadProcessId），新窗口行必须各带自己的 pid。
                        "menu_owner_pid": 99, "diff_rows_before": [1, 2, 3],
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770", "pid": 99}]},
                        "precheck": {"levels": [{"level": 0, "verdict": "ok"},
                                                {"level": 1, "verdict": "ok"}]}})
    assert r["pass"] is True, r


@case
def 关卡_menu_逐级没核对完红():
    """C2：menu 要 严格_稳定绿 逐级核对（N 级全绿），只发出键不算。"""
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770"}]},
                        "precheck": {"levels": [{"level": 0, "verdict": "ok"},
                                                {"level": 1, "verdict": "missing"}]}})
    assert r["pass"] is False and "稳定绿" in r["拒因"], r


@case
def 关卡_menu_没有逐级账本红():
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770"}]},
                        "precheck": {"levels": []}})
    assert r["pass"] is False and "稳定绿" in r["拒因"], r


@case
def 关卡_find_有命中证据放行():
    """2026-12-05 fix-6（节点 4182 C1，复审 critical ①）：期望名来自请求，
    回执 items 里的命中名必须与之精确相等，才放行绿。"""
    r = Y.关卡("find", {"ok": True, "matched": 1, "items": [{"name": "保存"}],
                        "uia_name": "保存"}, 期望名="保存")
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_find_请求名与回执不一致红():
    """请求 --name 保存(S)，回执自报 uia_name/items 是「剪切(T)」→ 红。
    改前执行器自报的名字顶替了期望名，这条会绿（复审复现的最小场景）。"""
    r = Y.关卡("find", {"ok": True, "name": "保存(S)", "uia_name": "剪切(T)", "matched": 1,
                        "items": [{"name": "剪切(T)"}]}, 期望名="保存(S)")
    assert r["pass"] is False and r["级别"] == "红", r
    assert "不一致" in r["拒因"], r


@case
def 关卡_find_没给期望只到未验证():
    """2026-12-05 fix-7（指挥者裁定 1，复审 C2）：--name／--cls／--tpl 都没给时，
    find 不是「缺期望名→红」而是「无期望→未验证」（合法用法不许判红）；
    执行器自报的 uia_name 仍然不许顶替期望（这条不变）。
    旧名 关卡_find_请求没给名字红：它要求红，与裁定 1 冲突，故改。"""
    r = Y.关卡("find", {"ok": True, "matched": 1, "items": [{"name": "保存"}],
                        "uia_name": "保存"})
    assert r["pass"] is True and r["级别"] == "未验证", r
    assert "无期望" in r["拒因"] and "uia_name" in r["拒因"], r


@case
def 关卡_find_只有位置证据未验证():
    """2026-12-05 fix-9（指挥者裁定 C2）：回执只给 rect/center、没有名字证据（items/ident/
    uia_identity 都没有）→ 命中名字核不了 → **未验证**（旧版判红，把自报层缺证据当矛盾）。
    红只留给「有外部证据且对不上」：见 关卡_find_请求名与回执不一致红。"""
    r = Y.关卡("find", {"ok": True, "rect": [10, 20, 30, 40], "uia_name": "保存"},
              期望名="保存")
    assert r["pass"] is True and r["级别"] == "未验证", r
    assert "未验证" in r["拒因"] and "名字" in r["拒因"], r


@case
def 关卡_find_cls真实回执绿():
    """2026-12-05 fix-9（复审 C1）：回执形状照抄 UIA 成功分支（`目标.py:4232-4239`）——
    source=uia、顶层 class、uia_identity、candidates=1、**没有 items**。
    以前只认 items → 合法 `find --cls ApplicationFrameWindow` 判红；现在读 class 判绿。"""
    r = Y.关卡("find", {"ok": True, "source": "uia", "class": "ApplicationFrameWindow",
                        "uia_name": "设置", "candidates": 1, "rect": [370, 365, 1621, 771],
                        "uia_identity": {"uia_name": "设置", "type": "Window",
                                         "class": "ApplicationFrameWindow"}},
              期望类="ApplicationFrameWindow")
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_find_cls走ident绿():
    """同 C1：证据也可能坐在 ident 里（fix-7 实现读 ident.cls），同样要能绿。"""
    r = Y.关卡("find", {"ok": True, "candidates": 1, "rect": [1, 2, 3, 4],
                        "ident": {"cls": "Notepad"}}, 期望类="notepad")
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_find_cls类名对不上红():
    """反向核：有外部类名证据、但和请求的不是一个 → 红。"""
    r = Y.关卡("find", {"ok": True, "class": "Notepad", "candidates": 1,
                        "rect": [1, 2, 3, 4]}, 期望类="ApplicationFrameWindow")
    assert r["pass"] is False and r["级别"] == "红", r
    assert "类名对不上" in r["拒因"], r


@case
def 关卡_find_cls两头都拿不到未验证():
    """只有 items 名字+位置、全回执没有任何类名字段 → 期望类核不了 → 未验证（不猜、不判红）。"""
    r = Y.关卡("find", {"ok": True, "candidates": 1,
                        "items": [{"name": "x", "center": [1, 1]}]}, 期望类="Edit")
    assert r["pass"] is True and r["级别"] == "未验证", r
    assert "类名" in r["拒因"], r


@case
def 关卡_find_名字来自uia_identity绿():
    """C2 另一半：没有 items 时，名字证据可以来自 uia_identity（外部控件身份），要能绿。"""
    r = Y.关卡("find", {"ok": True, "candidates": 1, "rect": [1, 2, 3, 4],
                        "uia_identity": {"uia_name": "保存"}}, 期望名="保存")
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_find_tpl没分数未验证():
    """--tpl 给了期望，但回执没有分数（score/best_score/pick.score/ident.score 都没有）
    → 匹配度核不了 → 未验证（旧版因无 items 判红）。"""
    r = Y.关卡("find", {"ok": True, "candidates": 1,
                        "items": [{"name": "x", "center": [1, 1]}]}, 期望模板="btn.png")
    assert r["pass"] is True and r["级别"] == "未验证", r
    assert "模板匹配度" in r["拒因"], r


@case
def 关卡_find_tpl低于下限红():
    """反向核：分数确实低于下限 → 红（有证据且矛盾）。"""
    r = Y.关卡("find", {"ok": True, "candidates": 1, "score": 0.5,
                        "items": [{"name": "x"}]}, 期望模板="btn.png")
    assert r["pass"] is False and r["级别"] == "红", r
    assert "低于下限" in r["拒因"], r


@case
def 关卡_find_ok但没有任何命中证据红():
    """C2 ①：find 的「找到了」必须能指出命中项（rect/action/uia_name/candidates 之一），
    只有 ok:true 不算 —— 这是 find 上最容易出现的假绿。"""
    r = Y.关卡("find", {"ok": True})
    assert r["pass"] is False and "至少命中" in r["拒因"], r


@case
def 关卡_web_字段真变了放行():
    r = Y.关卡("web", {"ok": True, "changed": True,
                       "field_before": {"val": "旧"}, "field_after": {"val": "旧N1"}}, nonce="N1")
    assert r["pass"] is True, r


@case
def 关卡_web_没给nonce红():
    """fix-5（裁定 3）：web 打字要有「这一轮的字」的证据；没 nonce 就分不清新值
    是不是这轮写的 → 缺独立证据，判红（不再停在未验证放行）。"""
    r = Y.关卡("web", {"ok": True, "changed": True,
                       "field_before": {"val": "旧"}, "field_after": {"val": "旧N1"}})
    assert r["pass"] is False and r["级别"] == "红", r
    assert any("nonce" in x for x in r["未验证"]), r


@case
def 关卡_dry不判红():
    r = Y.关卡("click", {"ok": True, "dry": True})
    assert r["pass"] is True and r["checks"][0]["判据"].startswith("dry"), r


@case
def 关卡_未覆盖动词只到未验证():
    """2026-12-05 fix-6（m1）：没有判据的动词不再拿一条绿 check 放行，级别只能是「未验证」。
    2026-12-05 fix-7（复审 m3，裁定 5）：unknown_verb 的 pass／gate_pass 也不许留 True——
    没有判据就不放行（级别仍是未验证，说明这不是判红）。"""
    r = Y.关卡("scroll", {"ok": True})
    assert r["pass"] is False and r["gate_pass"] is False, r
    assert r["级别"] == "未验证", r
    assert "没有生产验收判据" in r["checks"][0]["why"], r


@case
def 关卡_本来就红的_级别也必须是红():
    """fix-5（裁定 2）：回执已经红了，关卡的级别不能还写着绿。
    关卡不重判、也不把执行器判的红翻回绿——但判决必须如实写红。"""
    bad = {"ok": False, "effect": "screen", "pixel_area_trusted": None, "settle_confirmed": False}
    r = Y.关卡("click", bad)
    assert r["pass"] is False and r["级别"] == "红", r
    assert r.get("already_red") is True and "回执已红" in r["拒因"], r


@case
def 关卡_判据自身出错按拒处理():
    """回执结构不对导致判据抛异常时：宁可拒，不许当成绿放过。"""
    r = Y.关卡("menu", {"ok": True, "verify": "不是字典"})
    assert r["pass"] is False and "验收判据执行出错" in r["拒因"], r


@case
def 关卡_动词大小写不敏感():
    """有判据的动词大小写不敏感（fix-7：原来拿未覆盖的 STATE 验，改 pass=False 后不再适用，
    换成 CLICK／CliCk 两个写法的同一份回执，级别应一致）。"""
    a = Y.关卡("CLICK", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False))
    b = Y.关卡("CliCk", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False))
    assert a["pass"] is True and a["级别"] == b["级别"], (a, b)


@case
def 关卡_click_effect_state_读到窗口正文也不算外部证据():
    """2026-12-05 fix-8（节点 4182 C1，复审 critical ①）：effect=state 不许拿「窗口正文读到字」
    当外部证据——读到字只证明窗口里有字，证明不了这次点击改出了什么。
    这里 stub 一个非空正文、其余自报字段齐全：旧代码判绿，现在只能停在未验证。"""
    _orig = Y._win32_正文
    Y._win32_正文 = lambda hwnd: "靶窗里有字"
    try:
        r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False,
                                 window_hwnd=4242, window_diff=None))
    finally:
        Y._win32_正文 = _orig
    assert r["级别"] == "未验证" and r["pass"] is True, r
    _c = [c for c in r["checks"] if str(c.get("判据") or "").startswith("外部信源")][0]
    assert _c["绿"] is None and "effect=state" in _c["判据"], _c


@case
def 关卡_click_effect_state_带像素数值仍绿():
    """同一场景给一条**带数值**的像素差分（changed_px>0）→ 外部证据成立、级别绿。
    收紧只针对「只有自报＋窗口正文」这一路，不放宽其它分支。"""
    r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False))
    assert r["级别"] == "绿" and r["pass"] is True, r


def main():
    for fn in CASES:
        try:
            fn()
        except _跳过 as e:
            SKIPS.append({"case": fn.__name__, "why": str(e)[:200]})
        except AssertionError as e:
            FAILS.append({"case": fn.__name__, "why": str(e)[:300]})
        except Exception as e:
            FAILS.append({"case": fn.__name__, "why": "%s: %s" % (type(e).__name__, str(e)[:260])})
    total = len(CASES) - len(SKIPS)
    passed = total - len(FAILS)
    out = {"pass": passed, "total": total, "fails": FAILS}
    if SKIPS:
        out["skipped"] = SKIPS
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not FAILS else 1



# ============================================================ fix-4 新分支（指挥者裁定第 4 条）
# 这些以前只在 temp 脚本里跑过（复审 C6）：现在常驻，回归 --ci 每次都跑。


@case
def 关卡_click_点完窗口消失_绿():
    """window_gone 真分支：动作前窗口活 + click 返回 ok + 动作后 hwnd 失效 = 成功终态。
    不该因为「点后读不到身份」判红（复审 C2 的老洞）。"""
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False, window_gone=True,
                             window_alive_before=True, click_returned_ok=True,
                             window_alive_after=False, identity_before=dict(_身份)))
    assert r["pass"] is True and r["级别"] == "绿", r


@case
def 关卡_click_点完窗口消失_点前就没活_红():
    r = Y.关卡("click", _点击(effect="none", pixel_changed=False, window_gone=True,
                             window_alive_before=False, click_returned_ok=True,
                             window_alive_after=False, identity_before=dict(_身份)))
    assert r["pass"] is False and "window_gone" in r["拒因"], r


@case
def 关卡_click_screen_elsewhere_无nonce判红():
    """fix-5（裁定 3）：声称「画面变了、变在别处」却拿不出这一轮的 nonce 指纹
    = 没有独立证据 → 判红，不许停在未验证放行。"""
    r = Y.关卡("click", _点击(effect="screen_elsewhere", pixel_changed=False,
                             window_changed=True, window_changed_source="printwindow",
                             diff_regions={"near": {"significant": True, "changed_px": 9,
                                                    "center": [1, 2]}}))
    assert r["pass"] is False and r["级别"] == "红", r
    assert "nonce" in r["拒因"], r


@case
def 关卡_click_nonce被污染_红():
    """基线里已经有 nonce 那一行 = 证明不了是这次动作写出来的 → 红。"""
    r = Y.关卡("click", _点击(effect="screen", nonce="N1",
                             diff_rows_before=["靶窗旧行 N1"], diff_rows_after=["靶窗旧行 N1"]))
    assert r["pass"] is False and "污染" in r["拒因"], r


@case
def 关卡_click_侧车缺失fail_closed_红():
    """裁定 4：调用方声明了实例/构建但找不到侧车 = 拿不到独立期望 = 红（不是未验证）。"""
    r = Y.关卡("click", _点击(sidecar_status="missing", identity_declared={"instance": "E9"}))
    assert r["pass"] is False and "侧车" in r["拒因"], r


@case
def 关卡_click_侧车冲突_红():
    r = Y.关卡("click", _点击(sidecar_status="conflict", sidecar_path=r"C:\x\instance.json"))
    assert r["pass"] is False and "侧车" in r["拒因"], r


@case
def 关卡_三态字段_未验证说得清():
    """三态本体：未验证 → pass=True（动作结果保持）、gate_pass=False（不放行）、级别=未验证、
    未验证 列出缺哪条、拒因写明不判红也不放行。
    2026-12-13（复审 m1）：此前断言钉的是 gate_pass=True，等于把「没查到底」写成「可以放行」。
    用「身份需声明」造未验证（fix-5 起只有这类还允许停在未验证）。"""
    _缺 = dict(_身份, hwnd=None)
    r = Y.关卡("click", _点击(effect="state", state_fields={"a": 1}, pixel_changed=False,
                             window_hwnd=None,
                             identity_expected=dict(_缺), identity_actual=dict(_缺)))
    assert r["pass"] is True and r["gate_pass"] is False and r["级别"] == "未验证", r
    assert r["未验证"] and "未验证" in r["拒因"], r


@case
def 判无变化_只有window_rect也抓帧_且连抓3帧():
    """变异体 判无变化-077（or → and）与 -078（3 → 4）都靠这条杀：

    回执只给 window_rect（没有 target_rect）时，判据也要拿它自己抓帧，
    而且契约写死是「连抓 3 帧」——帧数变了、或者抓不到帧退成未验证，这里就红。
    """
    if Y._抓帧([0, 0, 16, 16]) is None:
        return          # 这台机器抓不到屏（无桌面/权限）→ 这条测不了，不装成通过
    r = Y.判无变化({"expect_no_effect": True, "window_rect": [0, 0, 16, 16],
                  "window_hwnd": 7, "window_hwnd_after": 7})
    assert r["绿"] is True, r
    assert "3/3" in r["why"], r


@case
def 三帧稳定_两条路径同构造同裁定_且缺证据都未验证():
    """2026-12-13（fix-stability，条目 sense-judge-stability-two-verdicts）：
    「判据自己抓 3 帧 / 有效≥2 / 帧间一致」只有一份实现 _三帧稳定，
    判无变化 与 验点击 的 screen 分支都必须调它，缺证据的口径由调用方显式选，
    且两边缺证据时都记未验证（历史债：一个未验证、一个判红）。纯内存桩，不截屏。"""
    _真抓 = Y._抓帧

    def _桩工厂(序列):
        _own = [0]

        def 桩(box):
            if box is None:
                return None
            i = min(_own[0], len(序列) - 1)
            _own[0] += 1
            return 序列[i]
        return 桩

    try:
        for 序列, 期望 in (([11, 22, 33], False), ([44, 44, 44], True)):
            for 有矩形 in (True, False):
                box = [0, 0, 8, 8] if 有矩形 else None
                Y._抓帧 = _桩工厂(序列)
                r1 = Y.判无变化({"expect_no_effect": True, "window_hwnd": 7,
                              "window_hwnd_after": 7,
                              "target_rect": box, "window_rect": box})
                Y._抓帧 = _桩工厂(序列)
                r2 = Y.关卡("click", _点击(effect="screen", pixel_changed=True,
                                        window_hwnd=7, window_hwnd_after=7,
                                        target_rect=box, window_rect=box))
                if not 有矩形:
                    # 缺证据：两条路径都 未验证、都不放行、都不判红
                    assert r1["绿"] is None and r2["级别"] == "未验证", (r1, r2)
                    assert r2["pass"] is True and r2["gate_pass"] is False, r2
                    assert "缺的是" in r1["why"] and "缺的是" in [c for c in r2["checks"]
                        if c["判据"].startswith("稳定绿")][0]["why"], (r1, r2)
                else:
                    assert r1["绿"] is 期望, r1
                    assert r2["级别"] == ("绿" if 期望 else "红"), r2
    finally:
        Y._抓帧 = _真抓


@case
def 判无变化_判决走严格_稳定绿_不是内联手算():
    """注释点名的辅助函数必须真被调用（历史债：注释写 严格_稳定绿，代码内联手算了 集合相等）。
    「只认稳定绿」这句话只由 严格_稳定绿 产出：why 里有它 = 判决确实走了那个函数。"""
    _真抓 = Y._抓帧
    try:
        _n = [0]

        def 全同框(box):
            _n[0] += 1
            return 7
        Y._抓帧 = 全同框
        r = Y.判无变化({"expect_no_effect": True, "window_hwnd": 7, "window_hwnd_after": 7,
                      "target_rect": [0, 0, 8, 8]})
        assert r["绿"] is True and "只认稳定绿" in r["why"] and "3/3" in r["why"], r
    finally:
        Y._抓帧 = _真抓


if __name__ == "__main__":
    sys.exit(main())
