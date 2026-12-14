# -*- coding: utf-8 -*-
"""fix-3 CLI 级回归：web click/key/type、text --click / 无 click 查询、key --fg / 无窗 type 计划窗≠前台、msg --list。

自证方式：目标模块与窗口 API 全部用桩替换；唯一真实子进程是只读的 `msg --list`。
不碰真实浏览器/键鼠。每个用例独立子进程（模块状态互不污染）。

用法：
  python 测试_fix3_动作目标CLI.py            # 跑全部用例
  python 测试_fix3_动作目标CLI.py --case X   # 单跑
  环境变量 FIX3_TMP 指定事件流临时目录（默认系统临时目录）。
"""
import json
import os
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
ROOT = os.path.dirname(os.path.dirname(HERE))
CREATE_NO_WINDOW = 0x08000000
A_HWND, B_HWND = 0x1111, 0x2222
RA = [10, 20, 300, 200]
RB = [400, 500, 640, 480]
SCHEMA = os.environ.setdefault("SPINE_RECEIPT_SCHEMA",
                               r"D:\嘎嘎大鱼\交接\脊髓-回执schema-v1.json")
_TMP = os.environ.get("FIX3_TMP") or tempfile.gettempdir()


def _new_ev(name):
    p = os.path.join(_TMP, "fix3_cli_%s.jsonl" % name)
    try:
        os.remove(p)
    except FileNotFoundError:
        pass
    return p


def _new_ev4(name):
    p = os.path.join(_TMP, "fix4_test_%s.jsonl" % name)
    try:
        os.remove(p)
    except FileNotFoundError:
        pass
    return p


def _rows(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except Exception:
                    pass
    except FileNotFoundError:
        pass
    return out


def _start_row(path, tid=None):
    for r in _rows(path):
        if r.get("phase") == "start" and (tid is None or r.get("trace") == tid):
            return r
    return None


def _load():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import 脊髓统 as S
    return S


def _patch_windows(S, fg=B_HWND, rects=None, fg_text="B - 别的窗口"):
    rects = rects or {A_HWND: RA, B_HWND: RB}
    ev = S._ev_mod()
    ev._fg_hwnd = lambda: fg
    ev._root = lambda h: int(h or 0)
    ev._class_of = lambda h: "TkTopLevel"
    S._fg_hwnd = lambda: fg
    S._ev_root = lambda h: int(h or 0)
    S._ev_rect_of = lambda h: (list(rects[int(h)]) if int(h or 0) in rects else None)
    S.fg_title = lambda: fg_text
    S.focused_info = lambda: ""
    S.mark = lambda *a, **k: None
    S._dpi = lambda *a, **k: None


def _install_fake_target(ev_path, log, resolve=None):
    mod = types.ModuleType("目标")
    mod.pick_calls = []

    def _snapshot(tag):
        rs = _rows(ev_path)
        log.append((tag, sum(1 for r in rs if r.get("phase") == "start")))

    def main(argv):
        log.append(("target.main", list(argv)))
        cmd = argv[1] if len(argv) > 1 else ""
        if cmd == "resolve":
            print(json.dumps(resolve or {"ok": True, "source": "web", "score": 0.98,
                                         "n_hits": 1, "center": [100, 120],
                                         "rect": [90, 110, 20, 20]}))
            return 0
        if cmd == "webclick":
            _snapshot("before_webclick")
            print(json.dumps({"ok": True, "click_via": "cdp", "center": [100, 120],
                              "rect": [90, 110, 20, 20], "dry": True}))
            return 0
        print(json.dumps({"ok": False, "why": "unknown"}))
        return 2

    def pick_window(win=None):
        mod.pick_calls.append(win)
        return {"hwnd": A_HWND, "title": "WIN"}, None

    def web_key(win, key="ENTER"):
        _snapshot("before_web_key")
        log.append(("web_key", win, key))
        return {"ok": True, "sent": key}

    def web_type(win, text, selector=None):
        _snapshot("before_web_type")
        log.append(("web_type", win, text, selector))
        return {"ok": True, "text": text}

    mod.main = main
    mod.pick_window = pick_window
    mod.web_key = web_key
    mod.web_type = web_type
    mod.registered_ports = lambda: {}
    sys.modules["目标"] = mod
    sys.modules["_spine_target_mod_v1"] = mod
    return mod


def _run_case_cli(S, ev_path, argv, setup=None):
    os.environ["SPINE_EV_PATH"] = ev_path
    os.environ["SPINE_EV_BASE"] = os.path.dirname(ev_path) or HERE
    sys.argv = list(argv)
    if setup:
        setup()
    S._VP.set_src(None)
    S._NO_EV[0] = False
    S._EV_OFF[0] = False
    S._EV_BYPASS[0] = False
    S._EV_DOWN[0] = False
    verb = argv[1] if len(argv) > 1 else "status"
    S.trace_begin(verb)
    tid = (S._T or {}).get("id")
    rc, blob = 0, ""
    try:
        rc, blob = S.main(list(argv))
    except SystemExit as e:
        rc = int(e.code or 0)
    finally:
        S.trace_end(rc, blob)
    return rc, blob, tid


class Checks(object):
    def __init__(self, name):
        self.name = name
        self.items = []

    def ck(self, cond, msg, detail=""):
        self.items.append((bool(cond), msg, detail))

    def done(self):
        ok = all(c for c, _, _ in self.items)
        for c, m, d in self.items:
            print("%s  %s  %s" % ("PASS" if c else "FAIL", m, ("" if c else (" | " + str(d)[:500]))))
        print("CASE %s: %s (%d/%d)" % (self.name, "OK" if ok else "FAIL",
                                       sum(1 for c, _, _ in self.items if c), len(self.items)))
        return 0 if ok else 1


def _run_real_cli(ev_path, argv, timeout=60):
    env = dict(os.environ)
    env["SPINE_EV_PATH"] = ev_path
    env["SPINE_EV_BASE"] = os.path.dirname(ev_path) or HERE
    env["SPINE_RECEIPT_SCHEMA"] = SCHEMA
    p = subprocess.Popen([sys.executable, SPINE] + list(argv), cwd=ROOT,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=(CREATE_NO_WINDOW if os.name == "nt" else 0), env=env)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        return -9, "", "timeout", p.pid
    return p.returncode, (out or b"").decode("utf-8", "replace"), \
        (err or b"").decode("utf-8", "replace"), p.pid


def case_msg_list():
    ev = _new_ev("msg_list")
    ck = Checks("msg_list")
    rc, out, err, pid = _run_real_cli(ev, ["msg", "--list"])
    rows = [r for r in _rows(ev) if r.get("pid") == pid]
    st = [r for r in rows if r.get("phase") == "start"]
    ck.ck(rc == 0, "msg --list rc=0", "rc=%s err=%s" % (rc, err[:300]))
    ck.ck(len(st) == 1, "msg --list 恰好 1 条 start 行", str(rows)[:600])
    if st:
        r = st[0]
        ck.ck(r.get("target_hwnd") is None, "msg --list target_hwnd=null", str(r))
        ck.ck(r.get("target_rect") is None, "msg --list target_rect=null", str(r))
        ck.ck(r.get("target_why") == "query_no_target", "msg --list target_why=query_no_target", str(r))
        ck.ck(not r.get("reject"), "msg --list 不带 reject", str(r))
    return ck.done()


def case_text_query():
    ev = _new_ev("text_query")
    ck = Checks("text_query")
    S = _load()
    log = []

    def setup():
        _patch_windows(S)
        S.run_py = lambda script, *a, **k: (0, json.dumps(
            {"ok": True, "candidates": [{"text": "按钮", "box": [100, 120, 40, 20], "score": 0.95}]}))
        _install_fake_target(ev, log)

    argv = ["脊髓统.py", "text", "--text", "按钮", "--window", "WIN"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "text 查询 rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "text 查询有 start 行", str(_rows(ev))[:500])
    if st:
        ck.ck(st.get("target_hwnd") is None, "text 查询 target_hwnd=null", str(st))
        ck.ck(st.get("target_rect") is None, "text 查询 target_rect=null", str(st))
        ck.ck(st.get("target_why") == "query_no_target", "text 查询 target_why=query_no_target", str(st))
    return ck.done()


def case_text_click():
    ev = _new_ev("text_click")
    ck = Checks("text_click")
    S = _load()
    log = []

    def setup():
        _patch_windows(S)
        S.run_py = lambda script, *a, **k: (0, json.dumps(
            {"ok": True, "candidates": [{"text": "按钮", "box": [100, 120, 40, 20], "score": 0.95}]}))
        S.gate_before_motor = lambda *a, **k: None
        S.focus_window = lambda w: (True, "")
        S.gate_decision = lambda *a, **k: (None, None)
        S.stop_exists = lambda: False
        S._ev_window_pick_like_focus = lambda w: A_HWND

        class _M(object):
            def run_cli(self, args):
                log.append(("motor", list(args), sum(1 for r in _rows(ev) if r.get("phase") == "start")))
                return 0, json.dumps({"ok": True, "dry": False})

        S._SPINE_MOTOR = _M()
        _install_fake_target(ev, log)

    argv = ["脊髓统.py", "text", "--text", "按钮", "--window", "WIN", "--click"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "text --click rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "text --click 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "text --click target_hwnd=A", str(st))
        ck.ck(st.get("target_rect") == RA, "text --click target_rect=RA", str(st))
        ck.ck(st.get("target_why") != "not_executed", "text --click 不是 not_executed", str(st))
        ck.ck(not st.get("reject"), "text --click 不带 reject", str(st))
    mot = [x for x in log if x[0] == "motor"]
    ck.ck(bool(mot) and mot[0][2] >= 1, "text --click start 行写在动作之前", str(log)[:600])
    return ck.done()


def case_web_click():
    ev = _new_ev("web_click")
    ck = Checks("web_click")
    S = _load()
    log = []

    def setup():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._snap_state = lambda h: {"fg": B_HWND, "wins": 0, "title": "WIN",
                                   "win_px": None, "scr_px": None}
        S._intersect_screen = lambda *a: None
        S._hash_region = lambda *a: (None, None)
        S._target_mod = lambda: sys.modules["目标"]
        _install_fake_target(ev, log)

    argv = ["脊髓统.py", "click", "--by", "web", "--name", "按钮", "--window", "WIN", "--dry"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "web click rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "web click 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "web click target_hwnd=A", str(st))
        ck.ck(st.get("target_rect") == RA, "web click target_rect=RA", str(st))
        ck.ck(st.get("target_why") != "not_executed", "web click 不是 not_executed", str(st))
        ck.ck(not st.get("reject"), "web click 不带 reject", str(st))
    snaps = [x for x in log if x[0] == "before_webclick"]
    ck.ck(bool(snaps) and snaps[0][1] >= 1, "web click start 行写在 webclick 之前", str(log)[:600])
    return ck.done()


def case_web_key():
    ev = _new_ev("web_key")
    ck = Checks("web_key")
    S = _load()
    log = []

    def setup():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._snap_state = lambda h: {}
        S._target_mod = lambda: sys.modules["目标"]
        _install_fake_target(ev, log)

    argv = ["脊髓统.py", "key", "--by", "web", "--window", "WIN", "--key", "ENTER"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "web key rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "web key 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "web key target_hwnd=A", str(st))
        ck.ck(st.get("target_rect") == RA, "web key target_rect=RA", str(st))
        ck.ck(st.get("target_why") != "not_executed", "web key 不是 not_executed", str(st))
    wk = [x for x in log if x[0] == "web_key"]
    snaps = [x for x in log if x[0] == "before_web_key"]
    ck.ck(bool(wk), "web key 桩被调用", str(log)[:600])
    ck.ck(bool(snaps) and snaps[0][1] >= 1, "web key start 行写在 web_key 之前", str(log)[:600])
    return ck.done()


def case_web_type():
    ev = _new_ev("web_type")
    ck = Checks("web_type")
    S = _load()
    log = []

    def setup():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._target_mod = lambda: sys.modules["目标"]
        _install_fake_target(ev, log)

    argv = ["脊髓统.py", "type", "--by", "web", "--window", "WIN", "--text", "你好", "--dry"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "web type rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "web type 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "web type target_hwnd=A", str(st))
        ck.ck(st.get("target_rect") == RA, "web type target_rect=RA", str(st))
        ck.ck(st.get("target_why") != "not_executed", "web type 不是 not_executed", str(st))
    snaps = [x for x in log if x[0] == "before_web_type"]
    ck.ck(bool(snaps) and snaps[0][1] >= 1, "web type start 行写在 web_type 之前", str(log)[:600])
    return ck.done()


def case_key_fg_plan_mismatch():
    ev = _new_ev("key_fg")
    ck = Checks("key_fg_plan_mismatch")
    S = _load()

    def setup():
        _patch_windows(S)
        S._PLAN_TARGET[0] = (A_HWND, RA)

    argv = ["脊髓统.py", "key", "--fg", "--keys", "a", "--dry"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "key --fg --dry rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "key --fg 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == B_HWND, "key --fg 记实际前台 B（不是计划窗 A）", str(st))
        ck.ck(st.get("target_rect") == RB, "key --fg rect=RB", str(st))
        ck.ck(st.get("target_hwnd") != A_HWND, "key --fg 不等于计划窗 A", str(st))
    return ck.done()


def case_type_plan_fg_mismatch():
    ev = _new_ev("type_plan_fg")
    ck = Checks("type_plan_fg_mismatch")
    S = _load()

    def setup():
        _patch_windows(S)
        S._PLAN_TARGET[0] = (A_HWND, RA)

    argv = ["脊髓统.py", "type", "--text", "hi", "--dry"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "type --dry rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "type --dry 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == B_HWND, "无窗 type 记实际前台 B（不是计划窗 A）", str(st))
        ck.ck(st.get("target_rect") == RB, "无窗 type rect=RB", str(st))
        ck.ck(st.get("target_hwnd") != A_HWND, "无窗 type 不等于计划窗 A", str(st))
    return ck.done()


def case_key_explicit_window():
    ev = _new_ev("key_explicit")
    ck = Checks("key_explicit_window")
    S = _load()

    def setup():
        _patch_windows(S)
        S._PLAN_TARGET[0] = (B_HWND, RB)
        S._ev_window_pick_like_focus = lambda w: A_HWND

    argv = ["脊髓统.py", "key", "--window", "WIN", "--keys", "a", "--dry"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "key --window --dry rc=0", "rc=%s blob=%s" % (rc, blob[:300]))
    ck.ck(st is not None, "key --window 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "显式 --window 记目标窗 A", str(st))
        ck.ck(st.get("target_rect") == RA, "显式 --window rect=RA", str(st))
    return ck.done()


def case_argv_seq_inproc():
    """C1：同一进程连续 plan 步骤，参数/目标随当前 sys.argv 变化，不吃上一步的 VP 源缓存。"""
    ev = _new_ev4("argv_seq")
    ck = Checks("argv_seq_inproc")
    S = _load()
    os.environ["SPINE_EV_PATH"] = ev
    os.environ["SPINE_EV_BASE"] = os.path.dirname(ev) or HERE
    rects = {111: [10, 20, 300, 200], 222: [400, 500, 640, 480]}
    _patch_windows(S, fg=222, rects=rects)
    evm = S._ev_mod()
    evm._hwnd_at = lambda pt: 222
    evm._meas = lambda h: list(rects.get(int(h), [])) or None
    S._ev_window_pick_like_focus = lambda w: 111 if str(w).strip() == "111" else 0
    S._VP.set_src(None)
    S._NO_EV[0] = False
    S._EV_OFF[0] = False
    S._EV_BYPASS[0] = False
    S._EV_DOWN[0] = False
    steps = [
        ("key", {"--window": "111", "--keys": "a", "--dry": True}, 111, "given_window", rects[111], True),
        ("key", {"--fg": True, "--keys": "a", "--dry": True}, 222, "front_by_design", rects[222], True),
        ("key", {"--window": "111", "--keys": "a", "--dry": True}, 111, "given_window", rects[111], True),
        ("hover", {"--rel": True, "--x": "10", "--y": "20", "--dry": True}, None, "rel_needs_window", None, False),
        ("hover", {"--x": "333", "--y": "444", "--dry": True}, 222, "point_hit_abs", rects[222], False),
    ]
    for i, (verb, args, want_h, want_why, want_rect, want_rc0) in enumerate(steps, 1):
        before = len(_rows(ev))
        rc, blob, data = S._run_verb_inproc(verb, args, dry=False)
        got = [r for r in _rows(ev)[before:] if r.get("phase") == "start"]
        ck.ck(len(got) == 1, "步%d(%s) 恰好 1 条 start" % (i, verb), "rc=%s rows=%s" % (rc, got))
        if want_rc0:
            ck.ck(rc == 0, "步%d(%s) rc=0" % (i, verb), "rc=%s blob=%s" % (rc, str(blob)[:300]))
        if got:
            st = got[0]
            ck.ck(st.get("target_hwnd") == want_h,
                  "步%d(%s) 目标随 argv：%r" % (i, verb, want_h), str(st))
            ck.ck(st.get("target_why") == want_why,
                  "步%d(%s) target_why=%s" % (i, verb, want_why), str(st))
            ck.ck(st.get("target_rect") == want_rect,
                  "步%d(%s) target_rect 随 argv" % (i, verb), str(st))
    # 直接用事件流口径验 `--hwnd 111`→`--fg`→`--hwnd 111`（key CLI 的合法写法是 --window 111；
    # 这里锁住事件解析必须逐次读 argv，不能拿上一步的 _TGT/_argv 缓存顶替）。
    hwnd_seq = [
        (["脊髓统.py", "key", "--hwnd", "111", "--dry"], 111, "given_window"),
        (["脊髓统.py", "key", "--fg", "--dry"], 222, "front_by_design"),
        (["脊髓统.py", "key", "--hwnd", "111", "--dry"], 111, "given_window"),
    ]
    for argv, want_h, want_why in hwnd_seq:
        sys.argv = argv
        S._VP.set_src(None)
        got_h, got_r = S._ev_start_target("key")
        ck.ck(got_h == want_h and got_r == (rects.get(want_h) if want_h else None),
              "事件直读 hwnd/fg 目标 %r" % want_h, "argv=%s got=%s,%s" % (argv, got_h, got_r))
    S._VP.set_src(None)
    return ck.done()


def case_see_click_action():
    """C2/m1：see --click 进入动作类，真实点击前先写带落点窗口的 start；不碰真实窗口/键鼠。"""
    ev = _new_ev4("see_click")
    ck = Checks("see_click_action")
    S = _load()
    log = []

    class _FB(object):
        def penalty(self, tpl):
            return 1.0

        def record(self, *a, **k):
            return {"hit": 0}

    def fake_rm(*a, **k):
        n = sum(1 for r in _rows(ev) if r.get("phase") == "start")
        log.append(("motor", list(a), n))
        return 0, json.dumps({"ok": True, "clicked": [25, 30]})

    def setup():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._cdp_for_window = lambda w: (None, "stub")
        S.run_py = lambda script, *a, **k: (0, json.dumps({
            "ok": True, "box": [10, 20, 30, 20],
            "candidates": [{"box": [10, 20, 30, 20], "score": 0.99}], "source": "ocr"}))
        S._load_sibling = lambda name: _FB()
        S.verify_target = lambda box: (True, "")
        S.gate_before_motor = lambda *a, **k: None
        S.run_motor = fake_rm
        S._ev_mod()._hwnd_at = lambda pt: B_HWND

    sys.argv = ["脊髓统.py", "see", "--click"]
    S._VP.set_src(None)
    ck.ck(S._ev_is_action_now("see") is True, "see --click 动态判为动作类")
    sys.argv = ["脊髓统.py", "see"]
    S._VP.set_src(None)
    ck.ck(S._ev_is_action_now("see") is False, "see 无 --click 判为查询")
    argv = ["脊髓统.py", "see", "--tpl", "t", "--window", "WIN", "--click"]
    rc, blob, tid = _run_case_cli(S, ev, argv, setup)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "see --click 桩跑 rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "see --click 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == B_HWND, "see --click target_hwnd=B(落点窗)", str(st))
        ck.ck(st.get("target_rect") == RB, "see --click target_rect=RB", str(st))
        ck.ck(st.get("target_why") != "not_executed", "see --click 不是 not_executed", str(st))
    motors = [x for x in log if x[0] == "motor"]
    ck.ck(bool(motors) and motors[0][2] >= 1, "see --click start 写在 run_motor 之前", str(log)[:600])
    return ck.done()


def _see_dry_setup(S, hwnd_at):
    class _FB(object):
        def penalty(self, tpl):
            return 1.0

        def record(self, *a, **k):
            return {"hit": 0}

    _patch_windows(S)
    S._hwnd_for_title = lambda w: A_HWND
    S._cdp_for_window = lambda w: (None, "stub")
    S.run_py = lambda script, *a, **k: (0, json.dumps({
        "ok": True, "box": [10, 20, 30, 20],
        "candidates": [{"box": [10, 20, 30, 20], "score": 0.99}], "source": "ocr"}))
    S._load_sibling = lambda name: _FB()
    S.verify_target = lambda box: (True, "")
    S.gate_before_motor = lambda *a, **k: None
    S.run_motor = lambda *a, **k: (0, json.dumps({"ok": True, "clicked": [25, 30]}))
    S._ev_mod()._hwnd_at = hwnd_at


def case_see_click_dry_action():
    """C1（fix-9）：see --click --dry 可解析窗口时 start 带落点目标；解析不到时非 0 拒绝、null+why。"""
    ck = Checks("see_click_dry_action")
    S = _load()
    argv = ["脊髓统.py", "see", "--tpl", "t", "--window", "WIN", "--click", "--dry"]
    ev = _new_ev4("see_click_dry")
    rc, blob, tid = _run_case_cli(S, ev, argv, lambda: _see_dry_setup(S, lambda pt: B_HWND))
    st = _start_row(ev, tid)
    try:
        rcpt = json.loads(blob)
    except Exception:
        rcpt = {}
    ck.ck(rc == 0, "see --click --dry rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(rcpt.get("dry") is True and rcpt.get("would_click") is True,
          "see --click --dry 回执 dry/would_click=true", str(blob)[:300])
    ck.ck(st is not None, "see --click --dry 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == B_HWND, "see --click --dry target_hwnd=B(落点窗)", str(st))
        ck.ck(st.get("target_rect") == RB, "see --click --dry target_rect=RB", str(st))
        ck.ck(st.get("target_why") != "not_executed", "see --click --dry 不是 not_executed", str(st))

    # 防静默错：窗口解析不到时 dry 同样拒绝，start=null+非空 why（不是 not_executed）
    ev2 = _new_ev4("see_click_dry_unresolved")

    def setup_unresolved():
        _see_dry_setup(S, lambda pt: 0)
        S._ev_window_pick_like_focus = lambda w: 0

    rc2, blob2, tid2 = _run_case_cli(S, ev2, argv, setup_unresolved)
    st2 = _start_row(ev2, tid2)
    try:
        rcpt2 = json.loads(blob2)
    except Exception:
        rcpt2 = {}
    ck.ck(rc2 == 2, "see --click --dry 目标解析不到 rc=2", "rc=%s blob=%s" % (rc2, str(blob2)[:300]))
    ck.ck(rcpt2.get("ok") is False and rcpt2.get("reason") == "see_click_target_unresolved",
          "see --click --dry 拒收回执 see_click_target_unresolved", str(blob2)[:300])
    ck.ck(st2 is not None, "see --click --dry 拒绝仍有 start 行", str(_rows(ev2))[:600])
    if st2:
        ck.ck(st2.get("target_hwnd") is None and st2.get("target_rect") is None,
              "see --click --dry 拒绝 start 目标=null", str(st2))
        ck.ck(st2.get("target_why") == "see_click_target_unresolved",
              "see --click --dry 拒绝 start target_why=see_click_target_unresolved", str(st2))
    return ck.done()


def case_web_explicit_unresolved():
    """C3/m1：web 动作显式 --window 解析不到时不退活动顶层窗，拒绝且 start=null+web_window_unresolved。"""
    ck = Checks("web_explicit_unresolved")
    S = _load()
    cases = [
        ("click", ["脊髓统.py", "click", "--by", "web", "--name", "按钮",
                   "--window", "MISSING", "--dry"], "before_webclick"),
        ("key", ["脊髓统.py", "key", "--by", "web", "--window", "MISSING",
                 "--key", "ENTER"], "web_key"),
        ("type", ["脊髓统.py", "type", "--by", "web", "--window", "MISSING",
                  "--text", "你好", "--dry"], "web_type"),
    ]
    for verb, argv, marker in cases:
        ev = _new_ev4("web_fail_" + verb)
        log = []

        def setup(ev=ev, log=log):
            _patch_windows(S)
            S._hwnd_for_title = lambda w: 0
            S._snap_state = lambda h: {"fg": B_HWND, "wins": 0, "title": "WIN",
                                       "win_px": None, "scr_px": None}
            S._intersect_screen = lambda *a: None
            S._hash_region = lambda *a: (None, None)
            S._target_mod = lambda: sys.modules["目标"]
            S._ev_window_pick_like_focus = lambda w: 0
            m = _install_fake_target(ev, log)
            m.pick_window = lambda w: (None, "no_such_window")

        rc, blob, tid = _run_case_cli(S, ev, argv, setup)
        st = _start_row(ev, tid)
        ck.ck(rc != 0, "%s 显式窗解析不到 rc!=0" % verb, "rc=%s blob=%s" % (rc, str(blob)[:300]))
        ck.ck(st is not None, "%s 失败仍有 start 行" % verb, str(_rows(ev))[:600])
        if st:
            ck.ck(st.get("target_hwnd") is None, "%s target_hwnd=null(不退活动窗 B)" % verb, str(st))
            ck.ck(st.get("target_rect") is None, "%s target_rect=null" % verb, str(st))
            ck.ck(st.get("target_why") == "web_window_unresolved",
                  "%s target_why=web_window_unresolved" % verb, str(st))
        ck.ck(not any(x[0] == marker for x in log),
              "%s 未调用真实 web 方法" % verb, str(log)[:600])
    return ck.done()


def case_action_verb_enum():
    """C2 防回退：CLI 动作 verb 集合 == 事件流动词类判定集合（文本/see 仅在 --click 时算动作）。"""
    ck = Checks("action_verb_enum")
    S = _load()
    ev = S._ev_mod()
    expected = {"click", "rclick", "dbl", "hover", "drag", "type", "key", "scroll",
                "act", "focus", "menu", "menupath", "msg", "settext", "text", "see"}
    ck.ck(set(ev._CLI_ACTION_VERBS) == expected,
          "事件流 _CLI_ACTION_VERBS == 预期 16 个动作 verb", str(sorted(ev._CLI_ACTION_VERBS)))
    actual = set()
    mismatch = []
    for v, spec in S._VERB_TABLE.items():
        if not spec.get("dispatch"):
            continue
        sys.argv = ["脊髓统.py", v, "--click"] if v in ("text", "see") else ["脊髓统.py", v]
        S._VP.set_src(None)
        on_s = bool(S._ev_is_action_now(v))
        on_e = bool(ev._action_verb_now(v))
        if on_s != on_e:
            mismatch.append((v, on_s, on_e))
        if on_s:
            actual.add(v)
    ck.ck(not mismatch, "S._ev_is_action_now 与 事件流 同口径", str(mismatch))
    ck.ck(actual == expected, "所有 dispatch verb 的动作判定集合 == expected", str(sorted(actual)))
    motors = {v for v, s in S._VERB_TABLE.items() if s.get("motor") and s.get("dispatch")}
    ck.ck(motors <= expected, "所有 motor CLI verb 都在动作集合中", str(sorted(motors)))
    # 文本/see 无 --click 时必须是查询类
    for v in ("text", "see"):
        sys.argv = ["脊髓统.py", v]
        S._VP.set_src(None)
        ck.ck(S._ev_is_action_now(v) is False, "%s 无 --click 是查询类" % v)
    S._VP.set_src(None)
    return ck.done()


def case_fix5_eq_cli():
    """fix-5 C1/m1：`--k=v` 写法（window/by）与 `--click=0/1` 判定必须与 CLI 实际分派同口径。"""
    ck = Checks("fix5_eq_cli")
    S = _load()
    evmod = S._ev_mod()

    # —— 纯判定：CLI has("--x") (出现即开) 与 事件流 _action_verb_now/_flag_on 必须一致 —
    for v in ("text", "see"):
        for tok in ("--click", "--click=1", "--click=0", "--click=false"):
            sys.argv = ["脊髓统.py", v, tok]
            S._VP.set_src(None)
            ck.ck(S.has("--click") is True, "%s %s CLI has=开" % (v, tok),
                  "has=%s arg=%s" % (S.has("--click"), S.arg("--click")))
            ck.ck(S._ev_is_action_now(v) is True, "%s %s 脊髓统判为动作类" % (v, tok))
            ck.ck(evmod._action_verb_now(v) is True, "%s %s 事件流 _action_verb_now=True" % (v, tok))
            ck.ck(evmod._flag_on("--click") is True, "%s %s 事件流 _flag_on=开" % (v, tok))
        sys.argv = ["脊髓统.py", v]
        S._VP.set_src(None)
        ck.ck(S.has("--click") is False and S._ev_is_action_now(v) is False
              and evmod._action_verb_now(v) is False,
              "%s 不带 --click 是查询类" % v)
        # 查询类目标判定：null + query_no_target
        hw, rc, src, why, unk = evmod._target_for("start", v, None, None, None, None)
        ck.ck(hw is None and rc is None and why == "query_no_target",
              "%s 无 --click → null+query_no_target" % v, "%r,%r,%r" % (hw, rc, why))
    # msg --list=0：CLI has("--list")=开 → 只读列表子路径；事件同样排除出动作类
    sys.argv = ["脊髓统.py", "msg", "--list=0"]
    S._VP.set_src(None)
    ck.ck(S.has("--list") is True and evmod._action_verb_now("msg") is False,
          "msg --list=0 与 CLI 同为只读列表子路径")

    # —— _argv() 解析 `--k=v`：与 CLI arg() 同值 —
    sys.argv = ["脊髓统.py", "click", "--by=web", "--window=T", "--x=10", "--y=20", "--dry"]
    S._VP.set_src(None)
    av = evmod._argv()
    ck.ck(av.get("--by") == "web" and av.get("--window") == "T"
          and av.get("--x") == "10" and av.get("--y") == "20",
          "事件流 _argv() 认 --by=web/--window=T/--x=10/--y=20", str(av)[:300])
    ck.ck(av.get("--by") == S.arg("--by") and av.get("--window") == S.arg("--window"),
          "事件流 _argv() 键值与 CLI arg() 一致")
    # 等号写法不应吞掉开关
    sys.argv = ["脊髓统.py", "key", "--dry", "--window=T", "--keys=a"]
    S._VP.set_src(None)
    av = evmod._argv()
    ck.ck("--window" in av and av.get("--window") == "T" and av.get("--dry") is not True,
          "--dry 开关不被当成下一个值的孤儿键", str(av)[:300])
    S._VP.set_src(None)

    # —— 真实走 S.main（窗口/目标桩）：key --window=T 记声明窗 A（不是活动窗 B）—
    ev = _new_ev4("fix5_key_eq")
    def setup_key():
        _patch_windows(S)
        S._PLAN_TARGET[0] = (B_HWND, RB)
        S._ev_window_pick_like_focus = lambda w: A_HWND if str(w).strip() == "T" else 0
    rc, blob, tid = _run_case_cli(S, ev, ["脊髓统.py", "key", "--window=T", "--keys", "a", "--dry"],
                                  setup_key)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "key --window=T rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "key --window=T 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "key --window=T 记声明窗 A", str(st))
        ck.ck(st.get("target_rect") == RA, "key --window=T rect=RA", str(st))
        ck.ck(st.get("target_why") != "front_by_design", "key --window=T 不走 fg 兜底", str(st))

    ev = _new_ev4("fix5_type_eq")
    def setup_type():
        _patch_windows(S)
        S._PLAN_TARGET[0] = (B_HWND, RB)
        S._ev_window_pick_like_focus = lambda w: A_HWND if str(w).strip() == "T" else 0
    rc, blob, tid = _run_case_cli(S, ev, ["脊髓统.py", "type", "--window=T", "--text", "hi", "--dry"],
                                  setup_type)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "type --window=T rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "type --window=T 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "type --window=T 记声明窗 A", str(st))
        ck.ck(st.get("target_rect") == RA, "type --window=T rect=RA", str(st))
        ck.ck(st.get("target_why") != "front_by_design", "type --window=T 不走 fg 兜底", str(st))

    # —— web --by=web --window=WIN 成功路径：不判 web_window_unresolved —
    ev = _new_ev4("fix5_web_click_eq")
    log = []
    def setup_web_click():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._snap_state = lambda h: {"fg": B_HWND, "wins": 0, "title": "WIN",
                                   "win_px": None, "scr_px": None}
        S._intersect_screen = lambda *a: None
        S._hash_region = lambda *a: (None, None)
        S._target_mod = lambda: sys.modules["目标"]
        _install_fake_target(ev, log)
    rc, blob, tid = _run_case_cli(
        S, ev, ["脊髓统.py", "click", "--by=web", "--name", "按钮", "--window=WIN", "--dry"],
        setup_web_click)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "web click --by=web --window=WIN rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "web click(=写法) 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") == A_HWND, "web click(=写法) target=A", str(st))
        ck.ck(st.get("target_why") != "web_window_unresolved", "web click(=写法) 不判 unresolved", str(st))
        ck.ck(st.get("target_why") != "query_no_target", "web click(=写法) 不是查询类", str(st))
    snaps = [x for x in log if x[0] == "before_webclick"]
    ck.ck(bool(snaps) and snaps[0][1] >= 1, "web click(=写法) start 写在 webclick 之前", str(log)[:600])

    # —— --by=web 且显式窗解析不到（= 写法）→ 必须判为 web 动作并拒绝 —
    ev = _new_ev4("fix5_web_fail_eq")
    log = []
    def setup_web_fail():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: 0
        S._snap_state = lambda h: {"fg": B_HWND, "wins": 0, "title": "WIN",
                                   "win_px": None, "scr_px": None}
        S._intersect_screen = lambda *a: None
        S._hash_region = lambda *a: (None, None)
        S._target_mod = lambda: sys.modules["目标"]
        S._ev_window_pick_like_focus = lambda w: 0
        m = _install_fake_target(ev, log)
        m.pick_window = lambda w: (None, "no_such_window")
    rc, blob, tid = _run_case_cli(
        S, ev, ["脊髓统.py", "click", "--by=web", "--name", "按钮", "--window=MISSING", "--dry"],
        setup_web_fail)
    st = _start_row(ev, tid)
    ck.ck(rc != 0, "web click --by=web 显式窗找不到 rc!=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "web click --by=web 失败仍有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") is None, "web click --by=web 失败 target=null", str(st))
        ck.ck(st.get("target_why") == "web_window_unresolved",
              "web click --by=web 失败 why=web_window_unresolved", str(st))
    ck.ck(not any(x[0] == "before_webclick" for x in log),
          "--by=web 失败未调用 webclick", str(log)[:600])

    # —— text --click=0/1（真实走 S.main，桩）：实际分派点了 → 动作类且带目标 A —
    for val in ("0", "1"):
        ev = _new_ev4("fix5_text_click_eq_%s" % val)
        log = []
        def setup_text(ev=ev, log=log):
            _patch_windows(S)
            S.run_py = lambda script, *a, **k: (0, json.dumps(
                {"ok": True, "candidates": [{"text": "按钮", "box": [100, 120, 40, 20], "score": 0.95}]}))
            S.gate_before_motor = lambda *a, **k: None
            S.focus_window = lambda w: (True, "")
            S.gate_decision = lambda *a, **k: (None, None)
            S.stop_exists = lambda: False
            S._ev_window_pick_like_focus = lambda w: A_HWND
            class _M(object):
                def run_cli(self, args):
                    log.append(("motor", list(args)))
                    return 0, json.dumps({"ok": True, "dry": False})
            S._SPINE_MOTOR = _M()
            _install_fake_target(ev, log)
        rc, blob, tid = _run_case_cli(
            S, ev, ["脊髓统.py", "text", "--text", "按钮", "--window", "WIN", "--click=" + val],
            setup_text)
        st = _start_row(ev, tid)
        ck.ck(rc == 0, "text --click=%s rc=0" % val, "rc=%s blob=%s" % (rc, str(blob)[:300]))
        ck.ck(st is not None, "text --click=%s 有 start 行" % val, str(_rows(ev))[:600])
        if st:
            ck.ck(st.get("target_hwnd") == A_HWND, "text --click=%s 动作类带目标 A" % val, str(st))
            ck.ck(st.get("target_why") != "query_no_target",
                  "text --click=%s 不判 query_no_target" % val, str(st))
        ck.ck(any(x[0] == "motor" for x in log), "text --click=%s 实际调用 motor 点击" % val,
              str(log)[:600])

    # —— see --click=0/1（真实走 S.main，桩）：实际分派点了 → 动作类且带落点窗 B —
    class _FB(object):
        def penalty(self, tpl):
            return 1.0
        def record(self, *a, **k):
            return {"hit": 0}
    for val in ("0", "1"):
        ev = _new_ev4("fix5_see_click_eq_%s" % val)
        log = []
        def setup_see(ev=ev, log=log):
            _patch_windows(S)
            S._hwnd_for_title = lambda w: A_HWND
            S._cdp_for_window = lambda w: (None, "stub")
            S.run_py = lambda script, *a, **k: (0, json.dumps({
                "ok": True, "box": [10, 20, 30, 20],
                "candidates": [{"box": [10, 20, 30, 20], "score": 0.99}], "source": "ocr"}))
            S._load_sibling = lambda name: _FB()
            S.verify_target = lambda box: (True, "")
            S.gate_before_motor = lambda *a, **k: None
            def fake_rm(*a, **k):
                log.append(("motor", list(a)))
                return 0, json.dumps({"ok": True, "clicked": [25, 30]})
            S.run_motor = fake_rm
            S._ev_mod()._hwnd_at = lambda pt: B_HWND
        rc, blob, tid = _run_case_cli(
            S, ev, ["脊髓统.py", "see", "--tpl", "t", "--window", "WIN", "--click=" + val],
            setup_see)
        st = _start_row(ev, tid)
        ck.ck(rc == 0, "see --click=%s rc=0" % val, "rc=%s blob=%s" % (rc, str(blob)[:300]))
        ck.ck(st is not None, "see --click=%s 有 start 行" % val, str(_rows(ev))[:600])
        if st:
            ck.ck(st.get("target_hwnd") == B_HWND, "see --click=%s 动作类带目标 B" % val, str(st))
            ck.ck(st.get("target_why") != "query_no_target",
                  "see --click=%s 不判 query_no_target" % val, str(st))
        ck.ck(any(x[0] == "motor" for x in log), "see --click=%s 实际调用 motor 点击" % val,
              str(log)[:600])

    # —— 非点击（无 --click）text/see 走完整 CLI：查询类 null+query_no_target（不执行 motor）—
    ev = _new_ev4("fix5_text_query_noclick")
    def setup_text_q():
        _patch_windows(S)
        S.run_py = lambda script, *a, **k: (0, json.dumps(
            {"ok": True, "candidates": [{"text": "按钮", "box": [100, 120, 40, 20], "score": 0.95}]}))
        _install_fake_target(ev, [])
    rc, blob, tid = _run_case_cli(
        S, ev, ["脊髓统.py", "text", "--text", "按钮", "--window", "WIN"], setup_text_q)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "text 无 --click rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "text 无 --click 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") is None and st.get("target_rect") is None
              and st.get("target_why") == "query_no_target",
              "text 无 --click → null+query_no_target", str(st))

    ev = _new_ev4("fix5_see_query_noclick")
    see_log = []
    def setup_see_q():
        _patch_windows(S)
        S._hwnd_for_title = lambda w: A_HWND
        S._cdp_for_window = lambda w: (None, "stub")
        S.run_py = lambda script, *a, **k: (0, json.dumps({
            "ok": True, "box": [10, 20, 30, 20],
            "candidates": [{"box": [10, 20, 30, 20], "score": 0.99}], "source": "ocr"}))
        S._load_sibling = lambda name: _FB()
        S.verify_target = lambda box: (True, "")
        S.run_motor = lambda *a, **k: (see_log.append(list(a)) or (0, json.dumps({"ok": True})))
        _install_fake_target(ev, [])
    rc, blob, tid = _run_case_cli(
        S, ev, ["脊髓统.py", "see", "--tpl", "t", "--window", "WIN"], setup_see_q)
    st = _start_row(ev, tid)
    ck.ck(rc == 0, "see 无 --click rc=0", "rc=%s blob=%s" % (rc, str(blob)[:300]))
    ck.ck(st is not None, "see 无 --click 有 start 行", str(_rows(ev))[:600])
    if st:
        ck.ck(st.get("target_hwnd") is None and st.get("target_rect") is None
              and st.get("target_why") == "query_no_target",
              "see 无 --click → null+query_no_target", str(st))
    ck.ck(not see_log, "see 无 --click 不执行 motor", str(see_log)[:300])
    S._VP.set_src(None)
    return ck.done()


def case_fix6_explicit_window_fail():
    """fix-6：16 个动作 CLI verb 显式 --window/--hwnd 解析失败/非法 → start 必须 null+非空 why，不退回活动窗。"""
    ck = Checks("fix6_explicit_window_fail")
    S = _load()
    evmod = S._ev_mod()
    verbs = sorted(evmod._CLI_ACTION_VERBS)
    ck.ck(len(verbs) == 16, "动作 verb 共 16 个", str(verbs))
    _old_ev = os.environ.get("SPINE_EV_PATH")
    _old_base = os.environ.get("SPINE_EV_BASE")
    _old_target_mod = S._target_mod

    def _fake_winmod():
        mod = types.ModuleType("目标")
        mod.pick_window = lambda w: (None, "no_such_window")
        sys.modules["目标"] = mod
        sys.modules["_spine_target_mod_v1"] = mod
        S._target_mod = lambda: mod

    def _mk(v, extra):
        return ["脊髓统.py", v] + (["--click"] if v in ("text", "see") else []) + list(extra)

    specs = [("--window", "MISSING_WIN"), ("--hwnd", "abc"), ("--hwnd", "0")]
    try:
        for spec in specs:
            for v in verbs:
                ev = _new_ev4("fix6_%s_%s_%s" % (v, spec[0].strip("-"), spec[1]))
                _patch_windows(S)
                S._hwnd_for_title = lambda w: 0
                S._ev_window_pick_like_focus = lambda w: 0
                S.fg_is_target = lambda *a, **k: False
                _fake_winmod()
                argv = _mk(v, spec)
                os.environ["SPINE_EV_PATH"] = ev
                os.environ["SPINE_EV_BASE"] = os.path.dirname(ev) or HERE
                sys.argv = argv
                S._VP.set_src(None)
                S._NO_EV[0] = False
                S._EV_OFF[0] = False
                S._T = {"id": "fix6-%s-%s-%s" % (v, spec[0].strip("-"), spec[1]),
                        "verb": v, "ts": 0, "t0": 0.0, "stages": []}
                S._EV_START_DONE[0] = None
                S._EV_DEFERRED[0] = None
                S._ev_action_start()
                st = _start_row(ev)
                tag = "%s %s=%s" % (v, spec[0], spec[1])
                ck.ck(st is not None, tag + " 有 start 行", str(_rows(ev))[:400])
                if st:
                    ck.ck(st.get("target_hwnd") is None, tag + " target_hwnd=null", str(st))
                    ck.ck(st.get("target_rect") is None, tag + " target_rect=null", str(st))
                    why = str(st.get("target_why") or "")
                    ck.ck(bool(why) and "fg_active_window" not in why and "front_by_design" not in why
                          and "wheel_to_focus" not in why,
                          tag + " 非空 why 且不回退活动/焦点窗", str(st))
                h, r = S._ev_start_target(v)
                ck.ck(h is None and r is None, tag + " _ev_start_target=(None,None)", "%r,%r" % (h, r))

        # event 层兜底：直接 emit start（hw 为空）也不退回活动窗
        for v in verbs:
            ev = _new_ev4("fix6_emit_%s" % v)
            os.environ["SPINE_EV_PATH"] = ev
            os.environ["SPINE_EV_BASE"] = os.path.dirname(ev) or HERE
            sys.argv = _mk(v, ["--window", "MISSING_WIN"])
            S._VP.set_src(None)
            evmod._fg_hwnd = lambda: B_HWND
            evmod._root = lambda h: int(h or 0)
            evmod._class_of = lambda h: "TkTopLevel"
            evmod._meas = lambda h: list(RB)
            evmod.emit("start", v, target_hwnd=None, target_rect=None)
            st = _start_row(ev)
            ck.ck(st is not None and st.get("target_hwnd") is None
                  and st.get("target_rect") is None and bool(st.get("target_why"))
                  and "fg_active_window" not in str(st.get("target_why")),
                  "event.emit %s 显式窗失败 null+why（不退回活动窗）" % v, str(st))

        # 正向：显式窗口解析得到 → 仍记该窗（16 verb）
        for v in verbs:
            _patch_windows(S)
            S._hwnd_for_title = lambda w: A_HWND
            S._ev_window_pick_like_focus = lambda w: A_HWND
            S.fg_is_target = lambda *a, **k: False
            sys.argv = _mk(v, ["--window", "T"])
            S._VP.set_src(None)
            h, r = S._ev_start_target(v)
            ck.ck(h == A_HWND and r == RA, "%s 显式窗可解析 → 记目标 A" % v, "%r,%r" % (h, r))
    finally:
        S._target_mod = _old_target_mod
        if _old_ev is None:
            os.environ.pop("SPINE_EV_PATH", None)
        else:
            os.environ["SPINE_EV_PATH"] = _old_ev
        if _old_base is None:
            os.environ.pop("SPINE_EV_BASE", None)
        else:
            os.environ["SPINE_EV_BASE"] = _old_base
        S._T = None
        S._VP.set_src(None)
    return ck.done()


def case_rel_fg_target():
    """C1 回归：--window @fg --rel --dry 的 start 必须指向活动顶层窗；含 hover/drag 与 --hwnd 0x 口径。"""
    ck = Checks("rel_fg_target")
    S = _load()
    evmod = S._ev_mod()

    def setup():
        _patch_windows(S, fg=B_HWND, rects={A_HWND: RA, B_HWND: RB}, fg_text="WIN")
        S._hwnd_for_title = lambda w: B_HWND
        S.guard_common = lambda *a, **k: (0, {
            "cx": 110, "cy": 120, "at": [110, 120],
            "window_hwnd": B_HWND, "window_class": "TkTopLevel", "window_title": "WIN",
            "control_before": "Button:ok", "control_type": "Button",
            "type_clickable": True, "is_leaf": True,
        })
        S.window_at = lambda *a: (B_HWND, "TkTopLevel", "WIN")
        S.control_at = lambda *a: "Button:ok"
        S._repeat_guard = lambda *a, **k: None
        evmod._meas = lambda h: (list(RB) if int(h or 0) == B_HWND else None)

    specs = [
        ("click", ["click", "--window", "@fg", "--x", "100", "--y", "100", "--rel", "--dry"]),
        ("hover", ["hover", "--window", "@fg", "--x", "100", "--y", "100", "--rel", "--dry"]),
        ("drag", ["drag", "--window", "@fg", "--x", "100", "--y", "100",
                  "--x2", "120", "--y2", "120", "--rel", "--dry"]),
    ]
    for verb, args in specs:
        ev = _new_ev4("relfg_" + verb)
        rc, blob, tid = _run_case_cli(S, ev, ["脊髓统.py"] + args, setup)
        st = _start_row(ev, tid)
        ck.ck(rc == 0, "%s @fg rel rc=0" % verb, "rc=%s blob=%s" % (rc, str(blob)[:300]))
        ck.ck(st is not None, "%s @fg rel 有 start" % verb, str(_rows(ev))[:500])
        if st:
            ck.ck(st.get("target_hwnd") == B_HWND, "%s @fg rel target_hwnd=B" % verb, str(st))
            ck.ck(st.get("target_rect") == RB, "%s @fg rel target_rect=RB" % verb, str(st))
            ck.ck(st.get("target_why") != "rel_needs_window",
                  "%s @fg rel 不写 rel_needs_window" % verb, str(st))

    # event 层直接 emit（不传 target_hwnd）：同样从 @fg 取活动顶层窗
    ev = _new_ev4("relfg_event_emit")
    setup()
    os.environ["SPINE_EV_PATH"] = ev
    os.environ["SPINE_EV_BASE"] = os.path.dirname(ev) or HERE
    sys.argv = ["脊髓统.py", "click", "--window", "@fg", "--x", "1", "--y", "1", "--rel", "--dry"]
    S._VP.set_src(None)
    evmod.emit("start", "click")
    st = _start_row(ev)
    ck.ck(st is not None and st.get("target_hwnd") == B_HWND and st.get("target_rect") == RB
          and st.get("target_why") == "fg_active_window",
          "event emit @fg rel 解析活动顶层 B", str(st))

    # --hwnd 0x 写法在 _ev_start_target 与声明窗校验同口径
    setup()
    sys.argv = ["脊髓统.py", "key", "--hwnd", "0x2222", "--dry"]
    S._VP.set_src(None)
    h, r = S._ev_start_target("key")
    ck.ck(h == B_HWND and r == RB, "key --hwnd 0x2222 解析 B", "%r,%r" % (h, r))
    S._VP.set_src(None)
    return ck.done()


CASES = {
    "msg_list": case_msg_list,
    "text_query": case_text_query,
    "text_click": case_text_click,
    "web_click": case_web_click,
    "web_key": case_web_key,
    "web_type": case_web_type,
    "key_fg_plan_mismatch": case_key_fg_plan_mismatch,
    "type_plan_fg_mismatch": case_type_plan_fg_mismatch,
    "key_explicit_window": case_key_explicit_window,
    "argv_seq_inproc": case_argv_seq_inproc,
    "see_click_action": case_see_click_action,
    "see_click_dry_action": case_see_click_dry_action,
    "web_explicit_unresolved": case_web_explicit_unresolved,
    "action_verb_enum": case_action_verb_enum,
    "fix5_eq_cli": case_fix5_eq_cli,
    "fix6_explicit_window_fail": case_fix6_explicit_window_fail,
    "rel_fg_target": case_rel_fg_target,
}


def main():
    if "--case" in sys.argv:
        name = sys.argv[sys.argv.index("--case") + 1]
        return CASES[name]()
    only = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in CASES else None
    names = [only] if only else list(CASES)
    env = dict(os.environ)
    env.setdefault("SPINE_RECEIPT_SCHEMA", SCHEMA)
    env.setdefault("FIX3_TMP", _TMP)
    bad = 0
    for n in names:
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--case", n], cwd=ROOT,
                           creationflags=(CREATE_NO_WINDOW if os.name == "nt" else 0),
                           env=env, timeout=180)
        print("--- %s exit=%d" % (n, p.returncode))
        if p.returncode != 0:
            bad += 1
    print("SUMMARY cases=%d failed=%d" % (len(names), bad))
    print("失败 %d 条" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
