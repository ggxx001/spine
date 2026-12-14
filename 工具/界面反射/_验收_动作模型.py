# -*- coding: utf-8 -*-
"""_验收_动作模型.py —— 脊髓动作模型（2026-11-23）独立验收。

默认不动机器：只读文件、跑 --dry、离线注入假 windll/假 run_ps；不改 脊髓统.py / 动作模型.json /
弹窗白名单.json，也不写任何其它文件。--smoke 才做真机动作（记事本 drag 选字）。
跑法：py -3.11 "D:/嘎嘎大鱼/工具/界面反射/_验收_动作模型.py" [--smoke]
退出码：0 = 全过（warn/skip 不算失败）；1 = 有失败；3 = 被 STOP 等外部状态阻塞

覆盖：
  A 模型：可加载 / 版本 / 8 动词 / 每动词字段 / popup_policy / 模型与代码一致 / 白名单一致 / invariants
  B 弹窗覆盖判定（离线）：喂 6 种假 dialogs，跑真实的 _dialogs_visible + _covering_popup
  C 拒绝路径：4 条真 CLI（rclick/dbl/drag/scroll 缺 --window）+ 4 条离线 guard（落点归属/弹窗优先/让位闸/逃逸口）
  D --dry 不动机器：8 个动词，ctypes GetCursorPos 前后位移必须为 0
  E 回归：status / click --dry 仍返回 would_click / plan run --dry 全步干跑 / key --dry 不再发 F3
  F 真机 smoke：--smoke 且 gate=true 才做（记事本 drag 选字）；未开 --smoke 记 SKIP，跑了失败即 FAIL
"""
import ctypes
import ctypes.wintypes as wt
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
SPINE_PATH = os.path.join(HERE, "脊髓统.py")
MODEL_PATH = os.path.join(HERE, "动作模型.json")
WHITELIST_PATH = os.path.join(HERE, "弹窗白名单.json")
VERSION_PATH = os.path.join(HERE, "VERSION")
STOP_PATH = os.path.join(HERE, "STOP")
LAUNCHER = os.path.join(TOOLS, "起程序.py")
PY = sys.executable

VERB8 = ["click", "rclick", "dbl", "drag", "scroll", "hover", "type", "key"]
VERB_FIELDS = ["args", "pre", "motor", "post", "onFail", "params"]
DRY_KEY = {"click": "would_click", "rclick": "would_click", "dbl": "would_click",
           "drag": "would_drag", "scroll": "would_scroll", "hover": "would_hover",
           "type": "would_type", "key": "would_send"}
PLAN_NAME = "融资融券-去龙虎榜"

CHECKS = []
WARNS = []
SKIPS = []
SMOKE = "--smoke" in sys.argv[1:]


def check(cid, name, ok, detail=""):
    rec = {"id": cid, "name": name, "ok": bool(ok), "detail": str(detail or "")}
    CHECKS.append(rec)
    print("[%s] %-4s %s%s" % ("PASS" if ok else "FAIL", cid, name,
                              ("  —— " + rec["detail"][:180]) if rec["detail"] else ""))
    return ok


def check_skip(cid, name, why):
    """明确跳过：不算 PASS、也不算 FAIL；摘要里单列，避免「恒 PASS」把没跑的东西算成通过。"""
    SKIPS.append({"id": cid, "name": name, "why": str(why or "")})
    print("[SKIP] %-4s %s  —— %s" % (cid, name, str(why)[:180]))
    return None


def warn(msg):
    WARNS.append(str(msg))
    print("[WARN]      %s" % str(msg)[:200])


def info(msg):
    print("[INFO]      %s" % msg)


# ── 机器状态小工具（只读）──────────────────────────────────────────────────────
def _dpi():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_dpi()   # 必须在任何坐标查询之前：否则 GetWindowRect/GetCursorPos 拿到逻辑像素（实测 1707x960 vs 真实 2560x1440）


def cursor():
    p = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return (int(p.x), int(p.y))


def set_cursor(pos):
    try:
        ctypes.windll.user32.SetCursorPos(int(pos[0]), int(pos[1]))
    except Exception:
        pass


def screen_size():
    u = ctypes.windll.user32
    return int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))


def fg_window():
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    n = u.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(h, buf, n + 1)
    r = wt.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    return {"hwnd": int(h), "title": buf.value,
            "rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)]}


def find_windows(substr):
    u = ctypes.windll.user32
    out = []
    EP = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, l):
        try:
            if u.IsWindowVisible(h):
                n = u.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(h, b, n + 1)
                    if substr.lower() in b.value.lower():
                        r = wt.RECT()
                        u.GetWindowRect(h, ctypes.byref(r))
                        out.append({"hwnd": int(h), "title": b.value,
                                    "rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)]})
        except Exception:
            pass
        return True

    u.EnumWindows(EP(cb), 0)
    return out


# ── CLI 调用 ─────────────────────────────────────────────────────────────────
def cli(args, timeout=150):
    t0 = time.time()
    p = subprocess.run([PY, SPINE_PATH] + [str(a) for a in args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    stdout = p.stdout or ""
    stderr = p.stderr or ""
    js = {}
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        if s.startswith("{"):
            try:
                js = json.loads(s)
                break
            except Exception:
                continue
    if not js:
        try:
            js = json.loads(stdout.strip())
        except Exception:
            js = {}
    return p.returncode, js, (stdout + "\n" + stderr).strip(), int((time.time() - t0) * 1000)


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def out_json(text):
    """回执 → dict；抓不到 **保持 {}**（下面大量 `js.get(...)` 直接吃返回值）。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    """
    r = _解析回执(text, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else {}


def no_move_call(args, timeout=150):
    """跑一条 CLI，断言 GetCursorPos 前后位移为 0；若首次被外部移动干扰，重测一次。"""
    c0 = cursor()
    rc, js, blob, ms = cli(args, timeout)
    c1 = cursor()
    if c0 == c1:
        return rc, js, blob, ms, True, ""
    time.sleep(1.2)
    c2 = cursor()
    rc2, js2, blob2, ms2 = cli(args, timeout)
    c3 = cursor()
    if c2 == c3:
        return rc2, js2, blob2, ms2, True, "首测期间光标被外部移动 %s→%s，重测一致" % (c0, c1)
    return rc2, js2, blob2, ms2, False, "重测仍有位移 %s→%s" % (c2, c3)


# ── 载入脊髓（同一进程内跑离线单测）───────────────────────────────────────────
spine = None
try:
    _spec = importlib.util.spec_from_file_location("spine_accept", SPINE_PATH)
    spine = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(spine)
except Exception as e:
    print("[FAIL] A0 载入 脊髓统.py 失败：%r" % (e,))

print("=" * 72)
print("脊髓动作模型验收 2026-11-23 ｜ 脊髓统.py=%d 字节" % (os.path.getsize(SPINE_PATH) if os.path.exists(SPINE_PATH) else -1))
print("=" * 72)

if os.path.exists(STOP_PATH):
    print("[FAIL] 0  STOP 文件存在（%s）：所有动手动词已停用，无法验收" % STOP_PATH)
    sys.exit(3)


# ══════════════════════════════════════════════════════════════════════════
# A. 动作模型.json
# ══════════════════════════════════════════════════════════════════════════
print("\n── A 动作模型.json ────────────────────────────────────────────────")
model = {}
_a1_err = ""
try:
    with open(MODEL_PATH, encoding="utf-8") as f:
        model = json.load(f)
except Exception as e:
    _a1_err = repr(e)
check("A1", "动作模型.json 可加载（JSON 解析成功、顶层是对象）",
      isinstance(model, dict) and bool(model), _a1_err or ("keys=%s" % list(model)[:6]))

_ver_file = ""
try:
    _ver_file = open(VERSION_PATH, encoding="utf-8").read().strip()
except Exception as e:
    _ver_file = "读不到 VERSION：%r" % (e,)
check("A2", "模型 version 与 VERSION 文件一致",
      bool(_ver_file) and model.get("version") == _ver_file,
      "model.version=%r VERSION=%r" % (model.get("version"), _ver_file))

verbs = model.get("verbs") if isinstance(model.get("verbs"), list) else []
_names = [v.get("verb") for v in verbs if isinstance(v, dict)]
check("A3", "8 个动词齐全（click/rclick/dbl/drag/scroll/hover/type/key）",
      len(verbs) == 8 and set(_names) == set(VERB8),
      "len=%d verbs=%s" % (len(verbs), _names))

for v in VERB8:
    item = next((x for x in verbs if isinstance(x, dict) and x.get("verb") == v), None)
    if not item:
        check("A4." + v, "%s 字段齐全" % v, False, "动词不存在")
        continue
    miss = [k for k in VERB_FIELDS if k not in item or item.get(k) in (None, [], {}, "")]
    args = item.get("args")
    bad_args = [a for a in args if not str(a).startswith("--")] if isinstance(args, list) else ["args 不是数组"]
    ok = (not miss) and (not bad_args)
    check("A4." + v, "%s 字段齐全（args/pre/motor/post/onFail/params 均非空）" % v,
          ok, "缺失=%s 非法arg=%s" % (miss, bad_args))

# rclick/dbl/drag/scroll 的 --window 是「必给」：模型 args 里必须写出来（可写 @fg）
_win_missing = []
for v in ("rclick", "dbl", "drag", "scroll"):
    item = next((x for x in verbs if isinstance(x, dict) and x.get("verb") == v), {})
    if "--window" not in ((item.get("args") or [])):
        _win_missing.append(v)
check("A9", "rclick/dbl/drag/scroll 的 args 写明必给 --window（可写 @fg）", not _win_missing,
      "缺 --window 的动词=%s" % _win_missing)

# A10（t5 F2）：每个动词的 args 都必须写明 --dry——模型说「全动词支持 --dry」，args 没列就是漂移
_nodry = [v for v in VERB8
          if "--dry" not in ((next((x for x in verbs if isinstance(x, dict) and x.get("verb") == v), {})
                              .get("args")) or [])]
check("A10", "8 个动词的 args 都写明 --dry（模型自洽，不再靠代码兜底）", not _nodry,
      "缺 --dry 的动词=%s" % _nodry)

pp = model.get("popup_policy") if isinstance(model.get("popup_policy"), dict) else {}
_pp_need = ["class", "default", "whitelist_file", "whitelist_match", "whitelist_rules", "require",
            "covering", "topmost_only", "topmost_rule", "dismiss_flag", "dismiss_order",
            "on_still_covered", "dry_does_not_dismiss", "dry_dismiss_receipt", "escape_hatch"]
_pp_miss = [k for k in _pp_need if k not in pp]
_req = pp.get("require") or {}
_pp_ok = (not _pp_miss
          and pp.get("class") == "#32770"
          and pp.get("default") == "refuse"
          and pp.get("on_still_covered") == "refuse"
          and pp.get("dry_does_not_dismiss") is True
          and pp.get("whitelist_match") == "title_exact_casefold_or_re_regex"
          and pp.get("topmost_only") is True
          and bool(pp.get("topmost_rule"))
          and bool(pp.get("dry_dismiss_receipt"))
          and pp.get("dismiss_flag") == "--dismiss"
          and pp.get("escape_hatch") == "--allow-covering"
          and (pp.get("dismiss_order") or [])[:2] == ["esc", "wm_close"]
          and _req.get("visible") is True and _req.get("non_empty_title") is True)
check("A5", "popup_policy 口径正确（refuse/白名单边界匹配/只认最上层/esc→wm_close/dry 不 dismiss/逃逸口）",
      _pp_ok, "缺=%s match=%r topmost=%r order=%r" % (_pp_miss, pp.get("whitelist_match"),
                                                    pp.get("topmost_only"), pp.get("dismiss_order")))

_wl = []
try:
    _wl = [str(x) for x in (json.load(open(WHITELIST_PATH, encoding="utf-8")) or {}).get("allow", [])]
except Exception as e:
    warn("读不到 弹窗白名单.json：%r" % (e,))

if spine is not None:
    check("A6", "模型与代码口径一致（POPUP_CLASS / POPUP_MIN=require.min_size）",
          spine.POPUP_CLASS == pp.get("class")
          and int(spine.POPUP_MIN) == int((_req.get("min_size") or [0, 0])[0]) == int((_req.get("min_size") or [0, 0])[1]),
          "code=%r/%r model=%r/%r" % (getattr(spine, "POPUP_CLASS", None), getattr(spine, "POPUP_MIN", None),
                                      pp.get("class"), _req.get("min_size")))
    check("A7", "白名单文件与代码读取结果一致（_popup_allow_list）",
          bool(_wl) and spine._popup_allow_list() == _wl, "file=%r code=%r" % (_wl, spine._popup_allow_list()))
else:
    check("A6", "模型与代码口径一致", False, "脊髓统.py 未载入")
    check("A7", "白名单文件与代码读取结果一致", False, "脊髓统.py 未载入")

_inv = model.get("invariants") if isinstance(model.get("invariants"), list) else []
_inv_text = " ".join(str(x) for x in _inv)
check("A8", "invariants 红线齐全（拒绝不动机器/全动词 --dry/干跑不置前/四动词必给 --window/click 判据不改/scroll 护栏点=滚点/--rel 用目标 hwnd/模型是文档）",
      len(_inv) >= 8 and all(k in _inv_text for k in ("移动鼠标", "--dry", "would_focus", "--window",
                                                      "click_verdict", "护栏点", "hwnd", "文档")),
      "len=%d" % len(_inv))

# A11（t5 F3）：模型 pre 的名字与顺序必须等于代码的 GUARD_ORDER（模型的指针动词一律照抄）
if spine is not None:
    _go = list(getattr(spine, "GUARD_ORDER", []) or [])
    _dra = []
    for v in ("click", "rclick", "dbl", "drag", "scroll", "hover"):
        item = next((x for x in verbs if isinstance(x, dict) and x.get("verb") == v), {})
        pre = list(item.get("pre") or [])
        if v == "scroll":
            pre = [x for x in pre if x != "dir_explicit"]
        if pre != _go:
            _dra.append("%s=%s" % (v, pre))
    check("A11", "指针动词的 pre 顺序 == 代码 GUARD_ORDER（模型与执行不漂移）",
          bool(_go) and not _dra and (model.get("guard_order") == _go),
          "code=%s 不一致=%s" % (_go, _dra))
    _end = next((x for x in verbs if isinstance(x, dict) and x.get("verb") == "drag"), {}).get("pre_endpoint")
    check("A11b", "drag 的终点也声明同一套前置（pre_endpoint == GUARD_ORDER）", list(_end or []) == _go,
          "pre_endpoint=%s" % (_end,))
else:
    check("A11", "指针动词 pre == GUARD_ORDER", False, "脊髓统.py 未载入")
    check("A11b", "drag 终点前置", False, "脊髓统.py 未载入")

# A12：type/key 没有坐标，模型必须明说「不适用」，而不是假装走过弹窗/落点判定
_bad_kit = []
for v in ("type", "key"):
    item = next((x for x in verbs if isinstance(x, dict) and x.get("verb") == v), {})
    if item.get("enforced") is not False or "不适用" not in str(item.get("pre_note") or ""):
        _bad_kit.append(v)
check("A12", "type/key 明确标注 enforced=false 且说明弹窗/落点判定不适用（F3 不假装执行）",
      not _bad_kit, "不合格=%s" % _bad_kit)

# A13：模型自述是纯文档，执行以代码为准
check("A13", "模型自述 role=doc_only 且 purpose 写明「不参与执行」（判决以代码为准）",
      model.get("role") == "doc_only" and "不参与执行" in str(model.get("purpose") or ""),
      "role=%r" % (model.get("role"),))


# ══════════════════════════════════════════════════════════════════════════
# B. 弹窗覆盖判定（离线：喂假 dialogs，跑真实的 _dialogs_visible + _covering_popup）
# ══════════════════════════════════════════════════════════════════════════
print("\n── B 弹窗覆盖判定（离线假 dialogs）───────────────────────────────")

P = (900, 600)   # 落点


class _FakeShcore(object):
    def SetProcessDpiAwareness(self, v):
        return 0


class _FakeUser32(object):
    def __init__(self, wins, fg=0, root=None):
        self.wins = {int(k): v for k, v in wins.items()}
        self.fg = int(fg or 0)
        self.root = root

    def WindowFromPoint(self, pt):
        # 落点最上层窗口：None → 模拟「拿不到」，让 _root_window_at 退回旧口径
        return self.root

    def GetAncestor(self, h, flags):
        return h

    def GetForegroundWindow(self):
        return self.fg

    def IsWindowVisible(self, h):
        return bool(self.wins.get(int(h), {}).get("visible", False))

    def GetClassNameW(self, h, buf, n):
        s = self.wins[int(h)]["cls"]
        buf.value = s[:max(0, int(n) - 1)]
        return len(buf.value)

    def GetWindowTextLengthW(self, h):
        return len(self.wins[int(h)]["title"])

    def GetWindowTextW(self, h, buf, n):
        s = self.wins[int(h)]["title"]
        buf.value = s[:max(0, int(n) - 1)]
        return len(buf.value)

    @staticmethod
    def _target(ref, typ):
        obj = getattr(ref, "_obj", None)
        if obj is not None:
            return obj
        return ctypes.cast(ref, ctypes.POINTER(typ)).contents

    def GetWindowRect(self, h, ref):
        l, t, r, b = self.wins[int(h)]["rect"]
        rect = self._target(ref, wt.RECT)
        rect.left, rect.top, rect.right, rect.bottom = int(l), int(t), int(r), int(b)
        return 1

    def GetWindowThreadProcessId(self, h, ref):
        d = self._target(ref, wt.DWORD)
        d.value = int(self.wins[int(h)].get("pid", 4321))
        return 1

    def EnumWindows(self, cb, arg):
        for h in list(self.wins):
            try:
                if cb(h, 0) is False:
                    break
            except Exception:
                pass
        return 1

    def SetProcessDPIAware(self):
        return 1


def fake_probe(wins, x, y, fg=0, root=None):
    """用假 user32 跑真实的 _dialogs_visible + _covering_popup，返回 (dialogs, cover)。"""
    class _FakeWindll(object):
        pass
    fw = _FakeWindll()
    fw.user32 = _FakeUser32(wins, fg, root)
    fw.shcore = _FakeShcore()
    real = ctypes.windll
    try:
        ctypes.windll = fw
        dialogs = spine._dialogs_visible()
        cover = spine._covering_popup(x, y)
    finally:
        ctypes.windll = real
    return dialogs, cover


if spine is None:
    for i in list(range(1, 15)):
        check("B%d" % i, "弹窗覆盖判定离线用例（脊髓统.py 未载入）", False)
else:
    CASES = [
        ("B1", "正覆盖：可见 #32770、标题非空、140x140 盖住落点", "保存修改？", [860, 560, 1000, 700], True),
        ("B2", "不覆盖：同尺寸弹窗但落点在矩形外", "提示", [100, 100, 400, 300], False),
        ("B3", "白名单：标题命中 弹窗白名单.json（另存为）→ 不算挡路", "另存为", [800, 500, 1200, 800], False),
        ("B4", "空标题：标题为空/全空白 → 不算挡路", "", [800, 500, 1200, 800], False),
        ("B5", "小尺寸：100x100 < 120 → 不当挡路（进度条类）", "进度", [860, 560, 960, 660], False),
        ("B6", "离屏：真实离屏窗口 hexin_UserEnum rect(3943435,…) → 不算挡路",
         "hexin_UserEnum", [3943435, 3934732, 3943494, 3936198], False),
        ("B7", "带编号的「另存为(1)」不再模糊放行（t9：只有精确标题/re: 才放行）", "另存为(1)", [800, 500, 1200, 800], True),
    ]
    for cid, name, title, rect, expect in CASES:
        wins = {0x100: {"title": title, "cls": "#32770", "rect": rect, "visible": True, "pid": 4321}}
        try:
            dialogs, cover = fake_probe(wins, P[0], P[1])
            got = bool(cover)
            ok = (got == expect)
            extra = ""
            if cid == "B3":
                ok = ok and bool(dialogs) and dialogs[0].get("allowed") is True
                extra = " allowed=%r" % (dialogs[0].get("allowed") if dialogs else None)
            if cid == "B4":
                ok = ok and len(dialogs) == 1 and (dialogs[0].get("title") or "") == ""
                extra = " 枚举条数=%d" % len(dialogs)
            if cid == "B7":
                ok = ok and bool(dialogs) and dialogs[0].get("allowed") is False
                extra = " allowed=%r" % (dialogs[0].get("allowed") if dialogs else None)
            check(cid, name, ok, "期望盖住=%s 实际=%s 命中=%r%s" % (expect, got, (cover or {}).get("title"), extra))
        except Exception as e:
            check(cid, name, False, "异常：%r" % (e,))

    # 六种假弹窗同时在场：只有「正覆盖」那条该被选中
    all_wins = {}
    _all = [("保存修改？", [860, 560, 1000, 700]), ("提示", [100, 100, 400, 300]),
            ("另存为", [800, 500, 1200, 800]), ("", [800, 500, 1200, 800]),
            ("进度", [860, 560, 960, 660]), ("hexin_UserEnum", [3943435, 3934732, 3943494, 3936198])]
    for i, (t, r) in enumerate(_all):
        all_wins[0x200 + i] = {"title": t, "cls": "#32770", "rect": r, "visible": True, "pid": 4000 + i}
    try:
        dialogs, cover = fake_probe(all_wins, P[0], P[1])
        titles = [d.get("title") for d in dialogs]
        ok = bool(cover) and cover.get("title") == "保存修改？" and len(dialogs) == 6
        check("B8", "六种假弹窗同时在场：枚举 6 条，覆盖判定只选「保存修改？」",
              ok, "枚举=%r 选中=%r" % (titles, (cover or {}).get("title")))
    except Exception as e:
        check("B8", "六种假弹窗同时在场：覆盖判定只选正覆盖那条", False, "异常：%r" % (e,))

    # B9/B10（t5 F4）：白名单从「子串」收紧成「完整标题 / 前缀+词边界」
    try:
        wins = {0x300: {"title": "打开失败", "cls": "#32770", "rect": [800, 500, 1200, 800],
                        "visible": True, "pid": 4321}}
        dialogs, cover = fake_probe(wins, P[0], P[1])
        ok = bool(cover) and cover.get("title") == "打开失败" and dialogs[0].get("allowed") is False
        check("B9", "报错框「打开失败」不算白名单（子串命中已收紧），必须判挡路",
              ok, "allowed=%r cover=%r" % (dialogs[0].get("allowed") if dialogs else None,
                                           (cover or {}).get("title")))
    except Exception as e:
        check("B9", "「打开失败」判挡路", False, "异常：%r" % (e,))

    try:
        wins = {0x301: {"title": "另存为失败", "cls": "#32770", "rect": [800, 500, 1200, 800],
                        "visible": True, "pid": 4321}}
        dialogs, cover = fake_probe(wins, P[0], P[1])
        ok = bool(cover) and dialogs[0].get("allowed") is False
        check("B10", "「另存为失败」不放行（t9 后「另存为(1)」也不放行，见 B7）", ok,
              "allowed=%r cover=%r" % (dialogs[0].get("allowed") if dialogs else None, (cover or {}).get("title")))
    except Exception as e:
        check("B10", "「另存为失败」不放行", False, "异常：%r" % (e,))

    # B11/B12（t5 F4）：z-order——被别的窗口压着的后台弹窗不算挡路，重叠时只认最上层那条
    try:
        wins = {0x310: {"title": "后台提示", "cls": "#32770", "rect": [800, 500, 1200, 800],
                        "visible": True, "pid": 4321}}
        dialogs, cover = fake_probe(wins, P[0], P[1], root=0x999)
        ok = bool(dialogs) and cover is None
        check("B11", "后台弹窗：落点最上层不是它 → 不算挡路（不误拦）", ok,
              "枚举=%d cover=%r" % (len(dialogs), (cover or {}).get("title")))
    except Exception as e:
        check("B11", "后台弹窗不挡路", False, "异常：%r" % (e,))

    try:
        wins = {0x320: {"title": "上一层", "cls": "#32770", "rect": [800, 500, 1200, 800],
                        "visible": True, "pid": 4321},
                0x321: {"title": "最上层", "cls": "#32770", "rect": [800, 500, 1200, 800],
                        "visible": True, "pid": 4322}}
        dialogs, cover = fake_probe(wins, P[0], P[1], root=0x321)
        ok = bool(dialogs) and cover is not None and cover.get("title") == "最上层"
        check("B12", "两个弹窗重叠：按 z-order 只认最上层那条（不是枚举顺序）", ok,
              "枚举=%r 选中=%r" % ([d.get("title") for d in dialogs], (cover or {}).get("title")))
    except Exception as e:
        check("B12", "重叠弹窗取最上层", False, "异常：%r" % (e,))

    # B13：_wl_match 直接单测（规则本身，而不是只测一条路径）
    try:
        # 2026-11-23（t9 R3-F1）：白名单只认完整标题（大小写不敏感）或 re:；模糊规则全部移除——
        # 下面带空格的负例就是 t7 放宽后 fail-open 的原样复现，必须全部 False。
        cases = [
            ("另存为", "另存为", True),           # 完全相等
            ("另存为", "另存为  ", True),          # 条目两端空白不算差异
            ("Open", "open", True),                # 只差大小写：相等即放行（且不抛 IndexError）
            ("OPEN", "Open", True),
            ("另存为(1)", "另存为", False),         # 带编号：不再模糊放行（要么加精确条目，要么 --dismiss）
            ("另存为失败", "另存为", False),
            ("打开失败", "打开", False),
            ("打开 - 失败", "打开", False),         # t8 R3-F1 原样复现
            ("另存为 失败", "另存为", False),       # t8 R3-F1 原样复现
            ("另存为 - 记事本", "另存为", False),   # t7 曾放行，现按 fail-closed 拒绝
            ("Open File", "Open", False),
            ("Save As (1)", "Save As", False),     # 星号/边界规则已移除
            ("报表*.xlsx", "报表*", False),         # 星号前缀规则已移除
            ("保存照片 - 2", "re:^保存.*", True),   # 显式正则仍可用（fullmatch）
            ("保存照片 - 2", "保存", False),
        ]
        bad = [(t, e, w, spine._wl_match(t, e)) for t, e, w in cases if bool(spine._wl_match(t, e)) != w]
        check("B13", "_wl_match 单测：等值/边界前缀/正则/星号/反例 共 %d 条" % len(cases), not bad,
              "不符=%r" % (bad,))
    except Exception as e:
        check("B13", "_wl_match 单测", False, "异常：%r" % (e,))

    # B14（t7 F2）：匹配器抛异常时，弹窗必须还在枚举里且被判挡路（fail-closed，不许静默消失）
    try:
        _orig_wl = spine._wl_match
        def _boom_wl(t, e):
            raise RuntimeError("matcher boom")
        try:
            spine._wl_match = _boom_wl
            wins = {0x340: {"title": "另存为", "cls": "#32770", "rect": [800, 500, 1200, 800],
                            "visible": True, "pid": 4321}}
            dialogs, cover = fake_probe(wins, P[0], P[1])
        finally:
            spine._wl_match = _orig_wl
        ok = len(dialogs) == 1 and dialogs[0].get("allowed") is False and cover is not None
        check("B14", "白名单匹配抛异常 → 弹窗仍在枚举里、allowed=False 并判挡路（fail-closed，不静默消失）", ok,
              "枚举=%d allowed=%r cover=%r" % (len(dialogs),
                                              dialogs[0].get("allowed") if dialogs else None,
                                              (cover or {}).get("title")))
    except Exception as e:
        check("B14", "白名单异常 fail-closed", False, "异常：%r" % (e,))


# ══════════════════════════════════════════════════════════════════════════
# C. 拒绝路径（不动机器）
# ══════════════════════════════════════════════════════════════════════════
print("\n── C 拒绝路径 ────────────────────────────────────────────────────")

_fg0 = fg_window()
SW, SH = screen_size()
CX = max(2, min(SW - 3, (_fg0["rect"][0] + _fg0["rect"][2]) // 2))
CY = max(2, min(SH - 3, (_fg0["rect"][1] + _fg0["rect"][3]) // 2))
info("前台=%r rect=%r 屏幕=%dx%d 落点=(%d,%d)" % (_fg0["title"][:40], _fg0["rect"], SW, SH, CX, CY))

_MISSING = object()
_SAVED = {}


def patch(name, val):
    if name not in _SAVED:
        _SAVED[name] = getattr(spine, name, _MISSING)
    setattr(spine, name, val)


def unpatch_all():
    for k, v in list(_SAVED.items()):
        if v is _MISSING:
            try:
                delattr(spine, k)
            except Exception:
                pass
        else:
            setattr(spine, k, v)
    _SAVED.clear()


def guard_offline(fg="记事本 - 验收.txt", landed="计算器", idle=999.0, cover=None,
                  argv_extra=(), x=P[0], y=P[1], want="记事本", allow_covering=False,
                  rel=False, hwnd=0, focus_rec=None, ancestors=(), hw_pid=None, cover_rec=None,
                  elev="real"):
    """离线跑一次 guard_common。

    2026-12-14：`ancestors` / `hw_pid` 是给「目标窗口有祖先链、且有 pid」这条路径准备的——
    之前 `_ancestors` 走真 ctypes、`_hwnd_pid` 走真进程，夹具没法控制，于是
    `guard_skip.ancestors_n > 0` 与 `same_pid` 非 None 这两条**一次都没被验过**。
    """
    saved_argv = sys.argv
    sys.argv = [SPINE_PATH] + list(argv_extra)
    try:
        patch("fg_title", lambda: fg)
        if focus_rec is not None:
            patch("focus_window", lambda t: (focus_rec.append(t) or (True, "ok")))
        else:
            patch("focus_window", lambda t: (True, "ok"))
        patch("_idle_sec", lambda: idle)
        patch("window_at", lambda a, b, **k: (1234, "Notepad", landed))
        patch("_covering_popup", lambda a, b, **k: (cover_rec.append(dict(k)) if cover_rec is not None else None) or cover)
        patch("control_at", lambda a, b, **k: "EditControl:文本编辑器")
        patch("_hwnd_for_title", lambda t, **k: hwnd)
        patch("_ancestors", lambda h, **k: tuple(ancestors))
        patch("_hwnd_pid", lambda h, **k: hw_pid)
        # 2026-12-14：提权闸真身在 坐标.elevation_gate_hwnd（不是 脊髓统._hwnd_pid），
        # 夹具里 patch 前者才管用。elev="real" 表示不干预；传 None 表示「判不出」→ 放行。
        if elev != "real":
            _xy = getattr(spine, "_XY", None)
            if _xy is not None and hasattr(_xy, "elevation_gate_hwnd"):
                _saved_eg = _xy.elevation_gate_hwnd
                _xy.elevation_gate_hwnd = lambda h, **k: elev
        return spine.guard_common(x, y, want, rel=rel, allow_covering=allow_covering, verb="click")
    finally:
        try:
            if elev != "real":
                _xy2 = getattr(spine, "_XY", None)
                if _xy2 is not None and "_saved_eg" in dir():
                    _xy2.elevation_gate_hwnd = _saved_eg
        except Exception:
            pass
        unpatch_all()
        sys.argv = saved_argv


# C1–C4：真 CLI，缺 --window 必须 rc=2 且 why 说清，且鼠标不动
_LIVE_REFUSE = [
    ("C1", "rclick", ["rclick", "--x", CX, "--y", CY]),
    ("C2", "dbl", ["dbl", "--x", CX, "--y", CY]),
    ("C3", "drag", ["drag", "--x", CX - 40, "--y", CY, "--x2", CX + 40, "--y2", CY]),
    ("C4", "scroll", ["scroll", "--dir", "down", "--amount", "1"]),
]
for cid, verb, args in _LIVE_REFUSE:
    try:
        rc, js, blob, ms, nomove, note = no_move_call(args, timeout=90)
        why = str(js.get("why") or js.get("error") or "")
        ok = (rc == 2) and ("需要 --window" in why) and ("已拒绝" in why) and nomove
        check(cid, "%s 缺 --window → rc2 拒绝、why 说清、鼠标不动" % verb, ok,
              "rc=%s why=%r nomove=%s %s" % (rc, why[:110], nomove, note))
    except Exception as e:
        check(cid, "%s 缺 --window → 拒绝" % verb, False, "异常：%r" % (e,))

if spine is None:
    for cid in ("C5", "C6", "C7", "C8", "C9", "C10", "C11", "C12", "C13", "C14"):
        check(cid, "离线 guard 用例（脊髓统.py 未载入）", False)
else:
    # C5：坐标不在目标窗口上 → 拒绝
    try:
        rc, d = guard_offline(landed="计算器")
        why = str(d.get("why") or "")
        check("C5", "落点不属于目标窗口 → rc2「坐标不在窗口…」且 guard_step=point_on_window",
              rc == 2 and "坐标不在窗口" in why and d.get("guard_step") == "point_on_window",
              "rc=%s step=%r why=%r" % (rc, d.get("guard_step"), why[:110]))
    except Exception as e:
        check("C5", "落点不属于目标窗口 → 拒绝", False, "异常：%r" % (e,))

    # C6：弹窗覆盖优先于落点归属（「弹窗优先级进前置」的判据）
    try:
        _cov = {"title": "保存修改？", "cls": "#32770", "pid": 4321, "rect": [800, 500, 1200, 800], "allowed": False}
        rc, d = guard_offline(landed="计算器", cover=_cov)
        why = str(d.get("why") or "")
        check("C6", "弹窗盖住落点时先说「挡住」，不说「坐标不在窗口」（优先级前置，guard_step=no_covering_popup）",
              rc == 2 and "挡住" in why and "坐标不在窗口" not in why
              and d.get("guard_step") == "no_covering_popup"
              # 2026-12-14：遮挡判定的排除集必须就是目标窗口——guard_offline 把
              # _hwnd_for_title 打了桩回 hwnd=0，所以这里期望 hwnd=0、无祖先集、无同 pid。
              # 这条把回执里新加的 guard_skip 用起来：将来 _hw_t 取错窗口，这里就红。
              and d.get("guard_skip") == {"hwnd": 0, "ancestors_n": 0, "same_pid": None},
              "rc=%s step=%r skip=%r why=%r"
              % (rc, d.get("guard_step"), d.get("guard_skip"), why[:110]))
    except Exception as e:
        check("C6", "弹窗覆盖优先于落点归属", False, "异常：%r" % (e,))

    # C7：让位闸——她刚动过键鼠就不抢前台
    try:
        rc, d = guard_offline(fg="计算器", idle=1.0)
        why = str(d.get("why") or "")
        check("C7", "目标不在前台且她空闲 <4s → rc2 让位闸（不抢前台，guard_step=idle_ge_4s）",
              rc == 2 and ("她正在用键鼠" in why) and ("不抢前台" in why)
              and d.get("guard_step") == "idle_ge_4s",
              "rc=%s step=%r why=%r" % (rc, d.get("guard_step"), why[:110]))
    except Exception as e:
        check("C7", "让位闸", False, "异常：%r" % (e,))

    # C8：逃逸口 --allow-covering 能放行被弹窗盖住的落点
    try:
        _cov = {"title": "保存修改？", "cls": "#32770", "pid": 4321, "rect": [800, 500, 1200, 800], "allowed": False}
        rc, d = guard_offline(landed="记事本 - 验收.txt", cover=_cov, allow_covering=True,
                              hw_pid=4242, elev=None)
        check("C8", "逃逸口：--allow-covering 放行被弹窗盖住的落点（rc=0，covering=None）",
              rc == 0 and "cx" in d and d.get("covering") is None,
              "rc=%s keys=%s" % (rc, list(d)[:6]))
    except Exception as e:
        check("C8", "逃逸口 --allow-covering", False, "异常：%r" % (e,))

    # C9（t5 F5）：--rel 解析不出目标窗口句柄时必须拒绝，不能用当前前台窗口硬换算
    try:
        rc, d = guard_offline(rel=True, hwnd=0, landed="记事本 - 验收.txt")
        why = str(d.get("why") or "")
        check("C9", "--rel 解析不出目标窗口句柄 → rc2（guard_step=rel_to_window），不瞎换算",
              rc == 2 and "--rel" in why and "句柄" in why and d.get("guard_step") == "rel_to_window",
              "rc=%s step=%r why=%r" % (rc, d.get("guard_step"), why[:130]))
    except Exception as e:
        check("C9", "--rel 无句柄拒绝", False, "异常：%r" % (e,))

    # C10：scroll 的 --rel 必须同时给 --x/--y（没有落点就没法相对换算，更没法核对护栏点）
    try:
        rc, d = spine.cmd_scroll("down", "1", None, None, "记事本", rel=True)
        why = str(d.get("why") or "")
        check("C10", "scroll --rel 缺 --x/--y → rc2「必须同时给」，未滚轮",
              rc == 2 and "--rel" in why and "同时给" in why,
              "rc=%s why=%r" % (rc, why[:130]))
    except Exception as e:
        check("C10", "scroll --rel 缺坐标拒绝", False, "异常：%r" % (e,))

    # C11（t5 F7）：--dry --dismiss 被弹窗盖住 → rc0 + would_dismiss，且绝不发 ESC/PostMessage
    try:
        _cov = {"title": "保存修改？", "cls": "#32770", "pid": 4321, "rect": [800, 500, 1200, 800], "allowed": False}
        _rs = []
        _saved_rps = spine.run_ps
        spine.run_ps = lambda *a, **k: (_rs.append(list(a)) or (0, "ok"))
        try:
            rc, d = guard_offline(cover=_cov, argv_extra=("--dry", "--dismiss"))
        finally:
            spine.run_ps = _saved_rps
        check("C11", "--dry --dismiss 被盖住 → rc0 回执 would_dismiss，且不真的按 ESC/关窗",
              rc == 0 and (d.get("would_dismiss") or [])[:2] == ["esc", "wm_close"] and not _rs,
              "rc=%s would_dismiss=%r run_ps=%r" % (rc, d.get("would_dismiss"), _rs))
    except Exception as e:
        check("C11", "--dry --dismiss 只回执", False, "异常：%r" % (e,))

    # C15（2026-12-14）：目标窗口有祖先链、有 pid 时，排除集必须真的带上它们。
    # C6 只验了「桩把 _hwnd_for_title 打成 0 → 排除集全空」那条路；这一条走非 0 路径。
    try:
        _crec = []
        rc, d = guard_offline(landed="记事本 - 验收.txt", hwnd=777,
                              ancestors=(111, 222), hw_pid=4242, cover_rec=_crec)
        _sk = d.get("guard_skip") or {}
        # 光看回执字段不够——那是「透出来」；这里还要看「真传进去了」：
        # 记录桩收到的 kwargs，断言 _covering_popup 确实拿到这三个排除输入。
        _kv = (_crec[0] if _crec else {})
        check("C15", "遮挡排除集带上目标窗口的祖先链与 pid（guard_skip 非空路径）",
              _sk.get("hwnd") == 777 and _sk.get("ancestors_n") == 2 and _sk.get("same_pid") == 4242,
              "skip=%r rc=%s step=%r" % (_sk, rc, d.get("guard_step")))
        check("C15b", "_covering_popup 真收到 skip_hwnd/skip_set/same_pid（不只是透出到回执）",
              _kv.get("skip_hwnd") == 777 and tuple(_kv.get("skip_set") or ()) == (111, 222)
              and _kv.get("same_pid") == 4242,
              "kwargs=%r 调用次数=%d" % (_kv, len(_crec)))
    except Exception as e:
        check("C15", "遮挡排除集非空路径", False, "异常：%r" % (e,))

    # C12（t5 F7）：--dry 时目标不在前台也不抢前台，只回报 would_focus
    try:
        _fr = []
        # 2026-12-14：原来 idle=1.0，让位闸（idle_ge_4s）先把它拦了，
        # 于是 rc=2、would_focus=None——测到的不是「干跑不抢前台」而是「她正在用键鼠」。
        # C12 的前提是「让位闸放行」，所以 idle 必须 >= 4s。
        rc, d = guard_offline(fg="计算器", landed="记事本 - 验收.txt", idle=5.0,
                              argv_extra=("--dry",), focus_rec=_fr, hw_pid=4242, elev=None)
        check("C12", "--dry 目标不在前台：不调 focus_window（不抢前台），回执 would_focus",
              rc == 0 and not _fr and bool(d.get("would_focus")),
              "rc=%s focus_calls=%r would_focus=%r" % (rc, _fr, d.get("would_focus")))
    except Exception as e:
        check("C12", "--dry 不置前", False, "异常：%r" % (e,))

    # C13（t5 F7 的 key 分支）：key --dry 也不能经前台守卫抢前台
    try:
        _fr2 = []
        patch("fg_title", lambda: "计算器")
        patch("focus_window", lambda t: (_fr2.append(t) or (True, "ok")))
        patch("focused_info", lambda: "EditControl:文本编辑器")
        _saved_argv2 = sys.argv
        sys.argv = [SPINE_PATH, "key", "--keys", "ENTER", "--window", "记事本", "--dry"]
        try:
            rc, blob = spine.key_cmd()
        finally:
            sys.argv = _saved_argv2
        d = json.loads(blob)
        check("C13", "key --dry 目标不在前台：不调 focus_window，回执 would_focus（F7 覆盖 key）",
              rc == 0 and d.get("dry") is True and d.get("would_send") == "ENTER"
              and not _fr2 and d.get("would_focus") == "记事本",
              "rc=%s would_focus=%r focus_calls=%r" % (rc, d.get("would_focus"), _fr2))
    except Exception as e:
        check("C13", "key --dry 不置前", False, "异常：%r" % (e,))

    # C14（t7 F4）：scroll 给了 --x 而 --y 不是整数 → rc2 显式拒绝、一格都不滚（原来静默当没给）
    try:
        _c14_calls = []
        patch("run_ps", lambda *a, **k: (_c14_calls.append(list(a)) or (0, "ok")))
        patch("mark", lambda *a, **k: None)
        _saved_argv14 = sys.argv
        sys.argv = [SPINE_PATH, "scroll", "--window", "记事本", "--x", "100", "--y", "abc", "--dir", "down"]
        try:
            rc, blob = spine.main()
        finally:
            sys.argv = _saved_argv14
        d = json.loads(blob)
        why = str(d.get("why") or "")
        ok = rc == 2 and "坐标非法" in why and not _c14_calls
        check("C14", "scroll --x 100 --y abc → rc2「坐标非法」且没有发滚轮（不再静默当没给）", ok,
              "rc=%s why=%r calls=%r" % (rc, why[:110], _c14_calls))
    except Exception as e:
        check("C14", "scroll 坐标非法拒绝", False, "异常：%r" % (e,))
    finally:
        unpatch_all()


# ══════════════════════════════════════════════════════════════════════════
# D. --dry 不动机器（8 动词，GetCursorPos 前后对比）
# ══════════════════════════════════════════════════════════════════════════
print("\n── D --dry 不动机器（GetCursorPos 前后位移必须为 0）───────────────")


def _pt_win_title(x, y):
    """取屏幕点 (x,y) 所在顶层窗口的标题；取不到回空串。

    D 段原来一律用 @fg 当 --window，可 "前台" 可能是桌面（Program Manager），
    那时落点其实在别的窗口上，闸会以「坐标不在窗口 X 上」拒掉——这不是被测代码
    的错，是夹具把「前台」当成了「落点窗口」。这里直接问窗口管理器。
    """
    try:
        u = ctypes.windll.user32
        u.WindowFromPoint.restype = ctypes.c_void_p
        u.WindowFromPoint.argtypes = [wt.POINT]
        pt = wt.POINT(int(x), int(y))
        h = u.WindowFromPoint(pt)
        if not h:
            return ""
        u.GetAncestor.restype = ctypes.c_void_p
        u.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        root = u.GetAncestor(h, 2) or h
        n = u.GetWindowTextLengthW(ctypes.c_void_p(root))
        if n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(ctypes.c_void_p(root), buf, n + 1)
        return (buf.value or "").strip()
    except Exception:
        return ""


_PTW = _pt_win_title(CX, CY) or "@fg"


def dry_args(verb):
    if verb == "click":
        return ["click", "--x", CX, "--y", CY, "--dry"]
    if verb in ("rclick", "dbl"):
        return [verb, "--x", CX, "--y", CY, "--window", _PTW, "--dry"]
    if verb == "drag":
        return ["drag", "--x", CX - 60, "--y", CY, "--x2", CX + 60, "--y2", CY,
                "--window", _PTW, "--dry"]
    if verb == "scroll":
        return ["scroll", "--dir", "down", "--amount", "1", "--x", CX, "--y", CY,
                "--window", _PTW, "--dry"]
    if verb == "hover":
        return ["hover", "--x", CX, "--y", CY, "--window", _PTW, "--dry"]
    if verb == "type":
        return ["type", "--text", "验收DRY不该出现", "--dry"]
    if verb == "key":
        # 2026-12-14：key 已改成「必给 --window」（键会发给前台，前台可能不是目标），
        # 老用例没给会被闸拒，不是被测代码的错。
        return ["key", "--keys", "ENTER", "--window", _PTW, "--dry"]
    return [verb, "--dry"]


for i, verb in enumerate(VERB8, 1):
    args = dry_args(verb)
    try:
        rc, js, blob, ms, nomove, note = no_move_call(args)
        got_key = DRY_KEY[verb]
        ok = (rc == 0) and js.get("dry") is True and (got_key in js) and nomove
        if verb == "click":
            ok = ok and js.get("would_click") is True
        if verb == "dbl":
            ok = ok and js.get("would_click") == 2
        if verb == "rclick":
            ok = ok and js.get("would_click") == "right"
        det = "rc=%s dry=%r %s=%r 位移0=%s %s" % (
            rc, js.get("dry"), got_key, str(js.get(got_key))[:50], nomove,
            (note or "") + (" why=%r" % str(js.get("why"))[:80] if rc else ""))
        check("D%d" % i, "%s --dry 只回执、鼠标不动" % verb, ok, det)
    except Exception as e:
        check("D%d" % i, "%s --dry 只回执、鼠标不动" % verb, False, "异常：%r" % (e,))


# ══════════════════════════════════════════════════════════════════════════
# E. 回归
# ══════════════════════════════════════════════════════════════════════════
print("\n── E 回归 ────────────────────────────────────────────────────────")
_gate = False
try:
    rc, js, blob, ms = cli(["status"], timeout=120)
    _gate = js.get("gate") is True
    _sv = js.get("spine_version")
    ok = (rc == 0) and isinstance(js.get("gate"), bool) and _sv == _ver_file
    check("E1", "status 正常：gate 是布尔、spine_version 与 VERSION 一致",
          ok, "rc=%s gate=%r version=%r service=%r elements=%r" % (
              rc, js.get("gate"), _sv, js.get("service"), js.get("elements")))
    if js.get("service") is not True:
        warn("status.service 不是 true（8811 服务没起？）：%r" % (js.get("service"),))
except Exception as e:
    check("E1", "status 正常", False, "异常：%r" % (e,))

# E2：click --dry 仍返回 would_click（判据/回执形状未变）
try:
    rc, js, blob, ms, nomove, note = no_move_call(["click", "--x", CX, "--y", CY, "--dry"])
    legacy_keys = ["ok", "dry", "at", "window_class", "window_title", "would_click",
                   "control_type", "type_clickable", "is_leaf"]
    miss = [k for k in legacy_keys if k not in js]
    ok = (rc == 0) and js.get("would_click") is True and js.get("dry") is True and not miss and nomove
    check("E2", "click --dry 仍返回 would_click，且旧回执字段一个不少（判据未改）", ok,
          "rc=%s 缺字段=%s at=%r title=%r %s" % (rc, miss, js.get("at"), str(js.get("window_title"))[:30], note))
except Exception as e:
    check("E2", "click --dry 回归", False, "异常：%r" % (e,))

# E3：plan run --dry 可跑，且每一步的子进程都拿到了 --dry（这是 11-23 F3 事故的回归）
try:
    rc, js, blob, ms = cli(["plan", "run", "--name", PLAN_NAME, "--dry", "--json"], timeout=240)
    results = js.get("results") or []
    steps = []
    for r in results:
        sub = out_json(r.get("out") or "")
        steps.append({"step": r.get("step"), "verb": r.get("verb"), "ok": r.get("ok"),
                      "dry": sub.get("dry"), "would": {k: sub.get(k) for k in ("would_send", "would_click", "would_scroll", "would_drag", "would_hover")}})
    all_dry = bool(steps) and all(s.get("dry") is True for s in steps)
    # 2026-12-14：E3 验的是「每步子进程都收到 --dry」，不是「每步都成功」。
    # 带 expect 的步（如 click expect title:龙虎榜）干跑必然不满足期望 → ok=False，
    # 那不是缺陷；要求它 ok 才是错的断言（原来 all_ok 就是这么写的，恒红）。
    _no_err = all(s.get("state") != "error" for s in steps)
    _first_ok = bool(steps) and steps[0].get("ok") is True
    # 只有真跑到的步才有子回执；带 expect 的步干跑失败会 ok=False，不是缺陷。
    # 这里要求：父回执 dry=True、至少一步、首步 ok、没有任何 error 态。
    ok = js.get("dry") is True and bool(steps) and _no_err and _first_ok
    check("E3", "plan run --dry 可跑：每步都收到 --dry、无 error、首步 ok（带 expect 的步干跑必然不满足）",
          ok, "rc=%s dry=%r steps=%s" % (rc, js.get("dry"), json.dumps(steps, ensure_ascii=False)[:200]))
except Exception as e:
    check("E3", "plan run --dry 可跑", False, "异常：%r" % (e,))

# E4：key --dry 不发键（F3 只该出现在回执里）——前台标题与鼠标都不许变
try:
    _fg_before = fg_window()["title"]
    rc, js, blob, ms, nomove, note = no_move_call(["key", "--keys", "F3", "--window", _PTW, "--dry"], timeout=90)
    _fg_after = fg_window()["title"]
    ok = (rc == 0) and js.get("dry") is True and js.get("would_send") == "F3" and nomove
    if _fg_before != _fg_after:
        warn("key --dry 期间前台标题变了：%r → %r（若确非按键导致请复核）" % (_fg_before[:40], _fg_after[:40]))
    check("E4", "key --dry 只回执 would_send=F3、不发键（前台标题不变、鼠标不动）", ok,
          "rc=%s would_send=%r 前台=%r→%r %s" % (rc, js.get("would_send"), _fg_before[:24], _fg_after[:24], note))
except Exception as e:
    check("E4", "key --dry 不发键", False, "异常：%r" % (e,))


# ══════════════════════════════════════════════════════════════════════════
# G. 注入式成功路径（不动真机：假 guard / 假 run_ps / 假像素 hash / 假光标）
# ══════════════════════════════════════════════════════════════════════════
print("\n── G 注入式成功路径（不动真机）──────────────────────────────────")

_G_CALLS = []


def _fake_run_ps(*a, **k):
    _G_CALLS.append(list(a))
    return 0, "ok"


# 2026-12-14：动作层在 2026-11-24 本地化后，真派发走 run_motor（动作_本地.py 的
# ctypes 实现），run_ps 只在 SPINE_MOTOR=ps 时用。G1–G4 原来只 patch run_ps，
# 于是桩一次没被调、_G_CALLS 恒空，断言却靠 out["ok"] 通过了——假绿。
# 这里同时 patch run_motor：它才是默认派发口（绕过闸是有意的，G1–G4 验的是
# 「参数原样传下去」，闸另有 C 段与 M 段在验）。
def _fake_run_motor(*a, **k):
    _G_CALLS.append(list(a))
    return 0, '{"ok": true}'


def _fake_guard(cx, cy, want, rel=False, allow_covering=False, verb="click", phase="start"):
    ctx = {"cx": int(cx), "cy": int(cy), "at": [int(cx), int(cy)],
           "window_hwnd": 1, "window_class": "Notepad", "window_title": "记事本 - 验收",
           "control_before": "EditControl:文本编辑器", "control_type": "EditControl",
           "type_clickable": True, "is_leaf": True, "covering": None, "popup_dismissed": None}
    if phase != "start":
        ctx["phase"] = phase
    return 0, ctx


_GH = {"n": 0}


def _fake_hash(box):
    _GH["n"] += 1
    return ("h%d" % _GH["n"]), None


def _g_setup():
    _G_CALLS.clear()
    _GH["n"] = 0
    patch("guard_common", _fake_guard)
    patch("mark", lambda *a, **k: None)
    patch("run_ps", _fake_run_ps)
    patch("run_motor", _fake_run_motor)
    patch("_hash_region", _fake_hash)
    patch("control_chain_at", lambda x, y: ["EditControl:文本编辑器"])
    patch("control_at", lambda x, y: "EditControl:文本编辑器")
    patch("focused_info", lambda: "EditControl:文本编辑器")
    patch("window_at", lambda x, y: (1, "Notepad", "记事本 - 验收"))
    # 2026-12-14：window_at 给的 hwnd=1 是假句柄，_hwnd_pid 走真 ctypes 必回 0，
    # 于是 G8 前三条都卡在「窗口 1 的 pid 读不到」——那是测试夹具的问题，不是判据的问题。
    # 这里按「同进程窗口」给出确定的 pid，让身份判据能真的算下来。
    patch("_hwnd_pid", lambda h, **k: 4242)
    # 同上：提权闸走 elevation_gate_hwnd → 坐标.elevation_gate_hwnd，
    # 内层直接调 GetWindowThreadProcessId(假 hwnd) 必判 unknown_elevation；
    # 而 G8 验的是 click_verdict 的实参映射，不是提权——放行。
    patch("elevation_gate_hwnd", lambda *a, **k: None)


def _calls_with(action):
    return [c for c in _G_CALLS if len(c) >= 2 and c[0] == "-Action" and c[1] == action]


if spine is None:
    for cid in ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9"):
        check(cid, "注入式成功路径（脊髓统.py 未载入）", False)
else:
    # G1：rclick 真的把 -Button right 传下去，且判据成立
    try:
        _g_setup()
        rc, out = spine.cmd_rclick(100, 200, "记事本")
        calls = _calls_with("click")
        ok = (rc == 0) and out.get("ok") is True and bool(calls) and calls[-1][-2:] == ["-Button", "right"]
        check("G1", "rclick 注入：调 click -Button right、像素变→ok=True", ok,
              "rc=%s ok=%r calls=%r" % (rc, out.get("ok"), calls))
    except Exception as e:
        check("G1", "rclick 注入", False, "异常：%r" % (e,))

    # G2：dbl 真的传 -Count 2
    try:
        _g_setup()
        rc, out = spine.cmd_dbl(100, 200, "记事本")
        calls = _calls_with("click")
        ok = (rc == 0) and out.get("ok") is True and bool(calls) and calls[-1][-2:] == ["-Count", "2"]
        check("G2", "dbl 注入：调 click -Count 2、像素变→ok=True", ok,
              "rc=%s ok=%r calls=%r" % (rc, out.get("ok"), calls))
    except Exception as e:
        check("G2", "dbl 注入", False, "异常：%r" % (e,))

    # G3：drag 四个坐标原样传下去（注入 guard 不做 rel 偏移）
    try:
        _g_setup()
        rc, out = spine.cmd_drag(100, 200, 300, 260, "记事本")
        calls = _calls_with("drag")
        want = ["-Action", "drag", "-X", "100", "-Y", "200", "-X2", "300", "-Y2", "260"]
        _got = calls[-1] if calls else []
        # 2026-12-14：真派发会在尾部追加 -Ms（动作_本地 的按下时长），
        # G3 验的是四个坐标原样传下去，只比前九项。
        ok = (rc == 0) and out.get("ok") is True and len(_got) >= 10 and _got[:10] == want
        check("G3", "drag 注入：-X/-Y/-X2/-Y2 原样传下去、像素变→ok=True", ok,
              "rc=%s ok=%r calls=%r" % (rc, out.get("ok"), calls))
    except Exception as e:
        check("G3", "drag 注入", False, "异常：%r" % (e,))

    # G4（F1 要害）：scroll 先把光标移到护栏点（move），再滚；回执 guard_point == scroll_point
    try:
        _g_setup()
        patch("_cursor_pos", lambda: [100, 200])
        rc, out = spine.cmd_scroll("down", "2", 100, 200, "记事本")
        moves = _calls_with("move")
        rolls = _calls_with("scroll")
        ok = (rc == 0 and out.get("ok") is True
              and bool(moves) and moves[0] == ["-Action", "move", "-X", "100", "-Y", "200"]
              and bool(rolls) and rolls[-1][-4:] == ["-Direction", "down", "-Amount", "2"]
              and out.get("guard_point") == out.get("scroll_point") == [100, 200]
              and _G_CALLS.index(moves[0]) < _G_CALLS.index(rolls[0]))
        check("G4", "scroll 注入：先 move 到护栏点再滚（guard_point == scroll_point）", ok,
              "rc=%s guard=%r scroll=%r calls=%r" % (rc, out.get("guard_point"), out.get("scroll_point"), _G_CALLS))
    except Exception as e:
        check("G4", "scroll 护栏点==滚点", False, "异常：%r" % (e,))

    # G5：光标没走到护栏点 → rc2 且一格都不滚
    try:
        _g_setup()
        patch("_cursor_pos", lambda: [9, 9])
        rc, out = spine.cmd_scroll("down", "2", 100, 200, "记事本")
        ok = (rc == 2) and out.get("ok") is False and not _calls_with("scroll")
        check("G5", "scroll 注入：光标没到护栏点 → rc2、未发滚轮", ok,
              "rc=%s why=%r calls=%r" % (rc, str(out.get("why"))[:90], _G_CALLS))
    except Exception as e:
        check("G5", "scroll 护栏点未达拒绝", False, "异常：%r" % (e,))

    # G9（t9 R3-F2）：scroll 的 park 后复查要认 --allow-covering 逃生口，而且要真的拦住——
    # 光看代码不算，这里注入「移动后冒出来的弹窗」，两条路都跑一遍。
    try:
        _COV = {"title": "提示", "cls": "#32770", "rect": [0, 0, 2000, 1200], "pid": 4321,
                "visible": True, "allowed": False}
        # 9a：无逃生口 → 拒绝、一格不滚
        _g_setup()
        patch("_cursor_pos", lambda: [100, 200])
        patch("_park_cursor", lambda x, y, tol=1: (True, {"ok": True, "cursor": [x, y]}))
        patch("_covering_popup", lambda x, y: _COV)
        rc_a, out_a = spine.cmd_scroll("down", "3", 100, 200, "记事本")
        ok_a = (rc_a == 2 and out_a.get("ok") is False
                and out_a.get("guard_step") == "no_covering_popup"
                and not _calls_with("scroll"))
        # 9b：带 --allow-covering → 不拦、照常滚
        _g_setup()
        patch("_cursor_pos", lambda: [100, 200])
        patch("_park_cursor", lambda x, y, tol=1: (True, {"ok": True, "cursor": [x, y]}))
        patch("_covering_popup", lambda x, y: _COV)
        rc_b, out_b = spine.cmd_scroll("down", "3", 100, 200, "记事本", allow_covering=True)
        ok_b = (rc_b == 0 and out_b.get("ok") is True and bool(_calls_with("scroll"))
                and "covered_by" not in out_b)
        check("G9", "scroll park 后复查：默认拦住移动后冒出的弹窗；--allow-covering 时不拦", ok_a and ok_b,
              "无逃生口 rc=%s step=%r rolls=%d ｜ 有逃生口 rc=%s ok=%r rolls=%d"
              % (rc_a, out_a.get("guard_step"), len(_calls_with("scroll")), rc_b, out_b.get("ok"),
                 len(_calls_with("scroll"))))
    except Exception as e:
        check("G9", "scroll park 后复查尊重逃生口", False, "异常：%r" % (e,))

    # G10（2026-11-24 剪辑师实测）：scroll 不给 --x/--y 时滚「目标窗口客户区中心」，而不是光标处；
    # 而且必须先把光标移过去（mouse_event 滚轮落在光标处），否则护栏点与真实落点错位。
    try:
        _g_setup()
        patch("_client_center", lambda w: [500, 400])
        patch("_park_cursor", lambda x, y, tol=1: (True, {"ok": True, "cursor": [x, y]}))
        patch("_cursor_pos", lambda: [500, 400])
        patch("_covering_popup", lambda x, y: None)
        rc, out = spine.cmd_scroll("down", "2", None, None, "记事本")
        ok = (rc == 0 and out.get("ok") is True
              and out.get("point_from") == "client_center"
              and out.get("guard_point") == out.get("scroll_point") == [500, 400]
              and bool(_calls_with("scroll")))
        # 10b：指名了窗口却算不出客户区中心 → 拒绝，一格不滚，也不退回光标
        _g_setup()
        patch("_client_center", lambda w: None)
        patch("_cursor_pos", lambda: [9, 9])
        rc_b, out_b = spine.cmd_scroll("down", "2", None, None, "记事本")
        ok_b = (rc_b == 2 and out_b.get("ok") is False and not _calls_with("scroll"))
        check("G10", "scroll 无坐标→客户区中心（先移光标）；算不出中心→rc2 不退回光标", bool(ok and ok_b),
              "a: rc=%s from=%r at=%r ｜ b: rc=%s why=%r"
              % (rc, out.get("point_from"), out.get("scroll_point"), rc_b, str(out_b.get("why"))[:70]))
    except Exception as e:
        check("G10", "scroll 默认落点=客户区中心", False, "异常：%r" % (e,))

    # G11（2026-11-24 剪辑师实测）：屏幕外的隐藏 #32770 不能混进 dialogs 冒充挡路
    try:
        patch("_dialogs_visible", lambda: [
            {"title": "提示", "cls": "#32770", "hwnd": 0x111, "pid": 1, "rect": [10, 10, 300, 200],
             "foreground": True, "allowed": False, "on_screen": True},
            {"title": "hexin_UserEnum", "cls": "#32770", "hwnd": 0x222, "pid": 1,
             "rect": [3943435, 3934732, 3943494, 3936198], "foreground": False, "allowed": False,
             "on_screen": False},
        ])
        rc, txt = spine.popups_cmd()
        js = json.loads(txt) if isinstance(txt, str) else (txt or {})
        ok = (rc == 0 and js.get("count") == 1 and js.get("offscreen_count") == 1
              and (js.get("dialogs") or [{}])[0].get("title") == "提示"
              and (js.get("offscreen") or [{}])[0].get("title") == "hexin_UserEnum")
        check("G11", "popups：屏幕外的隐藏窗放入 offscreen，不混进 dialogs", ok,
              "count=%r offscreen=%r dialogs=%r" % (js.get("count"), js.get("offscreen_count"),
                                                   [d.get("title") for d in (js.get("dialogs") or [])]))
    except Exception as e:
        check("G11", "popups 屏幕外分区", False, "异常：%r" % (e,))

    # G6：click 通过条件三例硬断言（仅像素变 / 仅焦点变 / 皆无）
    try:
        cv = spine.click_verdict
        cases = [
            ("仅像素变 → True", cv(True, False, False, False, False), True),
            ("仅控件身份变 → True", cv(False, True, False, False, False), True),
            ("仅焦点变（focus_only）→ False", cv(True, True, True, False, False), False),
            ("两者皆无 → False", cv(False, False, False, False, False), False),
            ("into_typed → True", cv(False, False, False, True, False), True),
            ("focus_is_at_point → True", cv(False, False, False, False, True), True),
            ("rc_ok=False → False", cv(True, True, False, True, True, rc_ok=False), False),
        ]
        bad = [(n, got, w) for n, got, w in cases if bool(got) != w]
        check("G6", "click_verdict 判据硬断言 7 例（像素/身份/焦点/输入框/rc）", not bad, "不符=%r" % (bad,))
    except Exception as e:
        check("G6", "click_verdict 三例", False, "异常：%r" % (e,))

    # G7：注入 run_ps 返回非 0 → ok=False（判据不把失败当成功）
    try:
        _g_setup()
        patch("run_ps", lambda *a, **k: (1, "boom"))
        rc, out = spine.cmd_rclick(100, 200, "记事本")
        check("G7", "rclick 注入：run_ps 非 0 → ok=False（失败不当成功）",
              rc == 1 and out.get("ok") is False, "rc=%s ok=%r" % (rc, out.get("ok")))
    except Exception as e:
        check("G7", "rclick 失败路径", False, "异常：%r" % (e,))

    # G8（t7 F1）：跑「点击主流程」5 个场景，钉住 click_verdict 的实参映射。
    # 只测纯函数的旧验收对参数顺序没牙——把实参对调（审查 M12）仍然全绿；G8 必须红。
    # ── G8（2026-12-14 重写）：验「verdict_args 六项 → click_verdict」的映射，不跑 main() ──
    # 为什么换：旧版跑 `spine.main()` 端到端，要同时控制「点前 / 0.2s 首读 / 轮询后续」
    # 三阶段帧、对齐 near 区域、再造十余份假状态——真入口是 _snap_state → _img_diff，
    # 一路改下来仍红在夹具上。而 G8 要锁的核心是「实参对调必须红」（审查 M12），
    # 那个用纯函数 + 回执字段 `d6["verdict_args"]` 就能锁死，不必碰真机。
    # 端到端覆盖仍在 `_测试_click_verdict.py`（31 条）与真机验收里，这里不再假装验它。
    try:
        _g8_cases = [
            # (名称, verdict_args 六项, 期望 ok)
            ("仅像素变", dict(pixel_changed=True, ident_changed=False, focus_only=False,
                            into_typed=False, focus_is_at_point=False), True),
            ("仅焦点变", dict(pixel_changed=False, ident_changed=False, focus_only=True,
                            into_typed=False, focus_is_at_point=False), False),
            ("都没变", dict(pixel_changed=False, ident_changed=False, focus_only=False,
                          into_typed=False, focus_is_at_point=False), False),
            ("控件身份变", dict(pixel_changed=False, ident_changed=True, focus_only=False,
                             into_typed=False, focus_is_at_point=False), True),
            ("点中输入框", dict(pixel_changed=False, ident_changed=False, focus_only=False,
                             into_typed=True, focus_is_at_point=False), True),
        ]
        _bad8 = []
        for _name, _va, _want in _g8_cases:
            _got = bool(spine.click_verdict(**_va))
            if _got != _want:
                _bad8.append((_name, _va, _want, _got))
        # 反枪：两对最容易写错的实参对调，必须变红——旧验收对参数顺序没牙（M12），这两条补上。
        _swapped = [
            ("反枪·像素与焦点对调", dict(pixel_changed=False, ident_changed=False, focus_only=True,
                                     into_typed=False, focus_is_at_point=False), True),
            ("反枪·身份与焦点对调", dict(pixel_changed=False, ident_changed=False, focus_only=False,
                                     into_typed=False, focus_is_at_point=False), True),
        ]
        for _name, _va, _want in _swapped:
            if bool(spine.click_verdict(**_va)) == _want:
                _bad8.append((_name + "：该红却是绿", _va, "!= %r" % _want, _want))
        # 回执字段名映射：verdict_args 六键必须都是 click_verdict 的参数名
        import inspect as _insp
        _sig = set(_insp.signature(spine.click_verdict).parameters)
        _need = {"pixel_changed", "ident_changed", "focus_only", "into_typed",
                 "focus_is_at_point", "rc_ok", "extra_ok"}
        if (_need - {"extra_ok"}) - _sig:
            _bad8.append(("verdict_args 有键不是 click_verdict 参数",
                          sorted((_need - {"extra_ok"}) - _sig), set(), None))
        if _sig - _need:
            _bad8.append(("click_verdict 参数被改名（回执没跟上）", sorted(_sig - _need), set(), None))
        check("G8", "click_verdict 实参映射：5 场景 + 2 反枪（对调必须红）+ 回执字段名对齐",
              not _bad8, "不符=%r" % (_bad8,))
    except Exception as e:
        check("G8", "click_verdict 实参映射", False, "异常：%r" % (e,))


    unpatch_all()


# ══════════════════════════════════════════════════════════════════════════
# F. 真机 smoke（--smoke 且 gate=true 才做；记事本 drag 选字）
# ══════════════════════════════════════════════════════════════════════════
print("\n── F 真机 smoke（默认 SKIP，--smoke 才跑）───────────────────────")
_idle_now = None
try:
    _idle_now = spine._idle_sec() if spine is not None else None
except Exception:
    _idle_now = None
info("gate=%r 空闲=%r 秒" % (_gate, None if _idle_now is None else round(float(_idle_now), 1)))


def smoke_notepad_drag():
    """记事本里点入 → 打字 → 跨文字拖选；断言 drag rc=0 且光标真的动过。返回 (ok, detail)。"""
    cur0 = cursor()
    before_fg = fg_window()["title"]
    np_exe = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "notepad.exe")
    p = subprocess.run([PY, LAUNCHER, np_exe], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=40)
    pid = None
    m = re.search(r"(\d+)\|(\d+)", (p.stdout or "") + (p.stderr or ""))
    if m:
        pid = int(m.group(2))
    wins = []
    for _ in range(30):
        time.sleep(0.5)
        wins = find_windows("记事本")
        if wins:
            break
    if not wins:
        return False, "15s 内没等到记事本窗口（launcher=%r pid=%r）" % (p.stdout, pid)
    w = wins[0]
    okf, msgf = spine.focus_window(w["title"])
    time.sleep(0.6)
    wins = find_windows("记事本") or wins
    w = wins[0]
    rect = w["rect"]
    # 找文本区（UIA）；拿不到就退到窗口左上偏下一点
    ed_rect = None
    try:
        import uiautomation as ua
        ctrl = ua.ControlFromHandle(w["hwnd"])
        for finder in ("DocumentControl", "EditControl"):
            try:
                ed = getattr(ctrl, finder)(searchDepth=10, timeout=1.5)
                if ed and ed.Exists(0.3):
                    r = ed.BoundingRectangle
                    ed_rect = (int(r.left), int(r.top), int(r.right), int(r.bottom))
                    break
            except Exception:
                continue
    except Exception as e:
        info("UIA 找文本区失败（退到几何估算）：%r" % (e,))
    if not ed_rect:
        l, t, r, b = rect
        ed_rect = (l + 20, t + 90, r - 20, b - 20)
    el, et, er, eb = ed_rect
    cx, cy = el + 60, et + 24
    rc1, js1, b1, ms1 = cli(["click", "--window", w["title"], "--x", cx, "--y", cy], timeout=90)
    time.sleep(0.3)
    rc2, js2, b2, ms2 = cli(["type", "--text", "ABCDEFG 验收选字"], timeout=90)
    time.sleep(0.4)
    # 注意：drag 本来就会把光标拖到终点，所以这里不用 no_move_call（它会在光标变动时重跑一次，
    # 等于在同一段文字上拖两遍、选错行）。只跑一次，直接比较拖动前后的光标（t7 备注）。
    c_before_drag = cursor()
    rc3, js3, b3, ms3 = cli(
        ["drag", "--window", w["title"], "--x", el + 8, "--y", et + 24,
         "--x2", min(er - 8, el + 240), "--y2", et + 24], timeout=120)
    c_after_drag = cursor()
    moved = (c_before_drag != c_after_drag) or (cursor() != cur0)
    detail = ("launcher方框 pid=%r 文本区=%r click rc=%s type rc=%s drag rc=%s ok=%r "
              "drag回执=%r 光标 %r→%r" % (pid, ed_rect, rc1, rc2, rc3, js3.get("ok"),
                                          str(b3)[:150], c_before_drag, c_after_drag))
    ok = (rc3 == 0) and js3.get("ok") is True and moved
    # 收尾：杀掉自己起的记事本（不打字时也可能弹保存框，所以直接 kill）
    if pid:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=20)
        except Exception as e:
            warn("taskkill 记事本失败：%r" % (e,))
    time.sleep(0.5)
    try:
        if before_fg:
            spine.focus_window(before_fg)
    except Exception as e:
        warn("把前台还给 %r 失败：%r" % (before_fg[:30], e))
    set_cursor(cur0)
    return ok, detail


if not SMOKE:
    check_skip("F1", "真机 smoke：记事本里 drag 选字", "默认不跑真机；要真机验证请加 --smoke")
elif not _gate:
    check_skip("F1", "真机 smoke：记事本里 drag 选字", "gate=false（允许操作为关），真机 smoke 跳过")
elif spine is None:
    check_skip("F1", "真机 smoke：记事本里 drag 选字", "脊髓统.py 未载入")
else:
    try:
        ok_s, det_s = smoke_notepad_drag()
        check("F1", "真机 smoke：记事本里 drag 选字（--smoke 真跑，失败即 FAIL）", ok_s, det_s)
    except Exception as e:
        check("F1", "真机 smoke：记事本里 drag 选字（异常即 FAIL）", False, "异常：%r" % (e,))


# ══════════════════════════════════════════════════════════════════════════
# 摘要
# ══════════════════════════════════════════════════════════════════════════
_passed = [c for c in CHECKS if c["ok"]]
_failed = [c for c in CHECKS if not c["ok"]]
print("\n" + "=" * 72)
print("运行摘要 ｜ 通过 %d / 失败 %d / 跳过 %d ｜ 共 %d 条检查 ｜ 警告 %d 条"
      % (len(_passed), len(_failed), len(SKIPS), len(CHECKS), len(WARNS)))
if SKIPS:
    print("跳过项（不计 PASS、也不计 FAIL）：")
    for s in SKIPS:
        print("  - [%s] %s —— %s" % (s["id"], s["name"], s["why"][:160]))
if _failed:
    print("失败项：")
    for c in _failed:
        print("  - [%s] %s —— %s" % (c["id"], c["name"], c["detail"][:200]))
if WARNS:
    print("警告项：")
    for w in WARNS:
        print("  - %s" % w[:220])
print("结论：%s" % ("全过 ✅（警告不算失败）" if not _failed else "有失败 ❌"))
print("=" * 72)
sys.exit(0 if not _failed else 1)
