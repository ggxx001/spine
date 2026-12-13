# -*- coding: utf-8 -*-
"""测试_plan批量.py —— plan run 的批量执行与三态验收（2026-12-12，P18）。

跑法：
    python 工具\界面反射\测试_plan批量.py          # 全绿 → 退出码 0；任一断言红 → 退出码 1
    python 工具\界面反射\测试_plan批量.py --变异   # 把「state 恒真」注入实现；抓到变异（断言变红）→ 1，
                                                 # 变异存活（仍然全绿）→ 0。退出码承载语义，见 测试_plan两档.py

只读：造三份临时 plan（动词只用 status/verbs/windows/find——不动键鼠），跑完删掉。
[C-W]/[F]/[G2] 只碰自建靶窗（评测\记事本靶窗.py），她动键鼠就让位闸挡下并明说。
不点、不打字别人窗口、不重启 8811、不改任何生产文件；被测 plan.json 执行前后字节与 mtime 必须一字不变。

断言（2026-12-12 fix-2 后的口径）：
  A 5 步只读计划总耗时 < 3.0s（测试侧整进程秒表，含解释器启动）
  B 每步都有 state，取值只在 true/false/unknown 三者内（真正跑过的步）
  C 第 3 步断言必假 → 4/5 步 state="skipped"、failed_at==3、动作账本零副作用
  C9 skipped 步的 failure_class 必须是 None（没跑过就没有失败分类）
  C-W 失败即停的零副作用（可观测写入版）：第 4 步是 type 标记串，没跑 → 靶窗正文不含标记
      （测试侧 WM_GETTEXT 外部读，不信回执）＋ 账本行数/字节/mtime 不变；变异档下必红
  D 断言字段回执里没有 → state=unknown 且不计为通过
  E 执行前后 plan.json 的字节与 mtime 不变
  F 真实动作 5 步（自建两个记事本靶窗：激活→点编辑区→打字→断言文本），跑 3 次：
    全步 true、**总耗时（按回车→回执，含解释器启动）取三次 dt 中位数 < 3.0s**、
    cmd_wall_ms 只作分项打印、启动税 0 <= dt*1000-cmd_wall_ms <= 600、
    sum_ms <= elapsed_ms（构造保证，仅 sanity）、unaccounted_ms <= _UNACC_INPROC_MS（可用 SPINE_PLAN_UNACC_INPROC_MS 覆盖）、
    每条 result 都带 state/failure_class/expect_results、收尾后靶窗进程与顶层窗口归零
  F-t 启动税对照：同一条只读计划 进程内 vs SPINE_PLAN_SUBPROC=1，同一条判据在子进程档必红
  G 目标窗口已关（一开始就不存在）→ 该步 state=unknown、总 ok=false（unknown 不算通过）
  G2 端到端：窗口存在过、执行中消失（测试 terminate 靶窗）→ 该步 unknown + no_target_window
  G3 独立探针：「她自己点了 X」这条动作路径 —— PostMessage(hwnd, WM_CLOSE) 确定性关窗，
     落在 [G2] 之后、不串进现有 5 步；关窗后下一步必须 unknown + no_target_window
  H expect 字段名：expect 写假时该步 false、expect_results 非空、failed_at=1
  U _plan_step_verdict 单测：window_gone / no_target_window → unknown（复现 G2 的判据层）
"""
import ctypes
import io
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

import 闸门                        # 让位闸：她动键鼠时这里必须让开，真动作测试只在空闲窗里跑
import 子进程_无窗 as 子进程      # 测试侧统一子进程助手：起进程一律不带控制台窗口

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
# 2026-12-14（core-plan-test-writes-into-prod-plans-dir）：临时计划写到 .tmp\计划_自测，
# **不落生产计划目录**。原来写进 界面反射\计划\，只靠 finally 的 os.remove 清场；回归对单条
# 用例 timeout=600s 直接 kill 子进程，finally 不执行，`_自测_plan批量_<pid>_<ts>_*.json`
# 就留在她的真实计划列表里。脊髓统.py 的 PLAN_DIR 现在读 SPINE_PLAN_DIR，子进程继承 os.environ。
BASE = os.path.dirname(HERE)                      # D:\嘎嘎大鱼
PLAN_DIR = os.path.join(BASE, ".tmp", "计划_自测")
os.environ["SPINE_PLAN_DIR"] = PLAN_DIR
LEDGER = os.path.join(HERE, "动作账本.jsonl")          # 动作账本（谁动了机器都留痕的那本）
TAG = "_自测_plan批量_%d_%d" % (os.getpid(), int(time.time()))
# 2026-12-12（P18 fix-2 / 复审 m1）：两档对照读数存这里，供 [F] 的 F3b 引用
# （子进程档的 unaccounted_ms 是「同一条判据在子进程档必红」的反向证据（同一个阈值））。
_TAX = {}
STATES = ("true", "false", "unknown")
FAILURE_CLASSES = ("bad_point", "gate", "no_target_window", "no_effect",
                   "timeout", "ocr_miss", "ambiguous")
# 解释器：脊髓自己写死的是 Python311（换 python 会静默缺 uiautomation/rapidocr）
PY_CANDIDATES = [r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe",
                 sys.executable]
PY = next((p for p in PY_CANDIDATES if p and os.path.exists(p)), sys.executable)
# 自己的靶窗（记事本类窗口）：真动作测试只用它，不碰她正开着的窗口。
FIXTURE = os.path.normpath(os.path.join(HERE, "..", "..", "评测", "记事本靶窗.py"))
TEMP_DIR = os.path.join(HERE, "temp")


# ── 真实动作的地基：让位闸 + 自建靶窗 + 收尾核对 ────────────────────────────────
def _wait_gate(limit=240.0):
    """等一个「她停手 ≥4s」的空闲窗；等不到就明说，绝不硬闯。"""
    t0 = time.time()
    why = ""
    while time.time() - t0 < limit:
        try:
            rc, why = 闸门.check()
        except Exception as e:                      # 闸门自身坏了也不能当放行
            return False, "闸门报错：%s: %s" % (e.__class__.__name__, str(e)[:80])
        if rc == 0:
            return True, ""
        time.sleep(0.25)
    return False, "等了 %.0fs 仍不放行（她一直在动键鼠）" % (time.time() - t0)


def _top_titles(substr):
    """可见顶层窗口里标题包含 substr 的那些——用来核对「收尾后窗口归零」。"""
    u = ctypes.windll.user32
    hits = []
    CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(h, lp):
        try:
            if u.IsWindowVisible(h):
                n = u.GetWindowTextLengthW(h)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(h, buf, n + 1)
                    if substr.lower() in buf.value.lower():
                        hits.append(buf.value)
        except Exception:
            pass
        return True

    u.EnumWindows(CB(_cb), 0)
    return hits


def _pid_alive(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))      # QUERY_LIMITED_INFORMATION
    if not h:
        return False
    k.CloseHandle(h)
    return True


def _spawn_fixture(label, pos, extra=None):
    """起一个自己的靶窗，等它把 geom（点击坐标/编辑区矩形）写盘。"""
    os.makedirs(TEMP_DIR, exist_ok=True)
    geo = os.path.join(TEMP_DIR, "%s_fix%s_geom.json" % (TAG, label))
    try:
        os.remove(geo)
    except OSError:
        pass
    txt = os.path.join(TEMP_DIR, "%s_fix%s.txt" % (TAG, label))
    p = subprocess.Popen([PY, FIXTURE, "--file", txt, "--geom", geo, "--pos", pos] + list(extra or []),
                         cwd=HERE, creationflags=0x08000000)   # CREATE_NO_WINDOW：不闪黑框
    t0 = time.time()
    while time.time() - t0 < 15:
        try:
            if os.path.getsize(geo) > 10:
                with open(geo, encoding="utf-8") as f:
                    return p, json.load(f), geo, txt
        except OSError:
            pass
        time.sleep(0.05)
    return p, None, geo, txt



# ── 造/删临时计划（只读动词：status / verbs / windows / find）─────────────────────
def _edit_text(edit_hwnd):
    """WM_GETTEXT(0x000D) 从**测试这一侧**读靶窗正文——不看脊髓回执，自证用。

    2026-12-12（P18 fix-1 / 复审 C3）：[C-W] 的判据要「靶窗里到底有没有被写进去」，
    只有从外面读正文才算证据；回执里的 ok/state 是被测对象自己说的。
    """
    u = ctypes.windll.user32
    n = int(u.SendMessageW(ctypes.c_void_p(int(edit_hwnd)), 0x000E, 0, 0))   # WM_GETTEXTLENGTH
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 2)
    u.SendMessageW(ctypes.c_void_p(int(edit_hwnd)), 0x000D, n + 1, buf)      # WM_GETTEXT
    return buf.value


def _steps_ok():
    return [
        {"verb": "status", "assert": {"field": "ok", "op": "==", "value": True}},
        {"verb": "verbs", "assert": {"field": "count", "op": ">=", "value": 1}},
        {"verb": "windows", "assert": {"field": "count", "op": ">=", "value": 1}},
        {"verb": "status"},
        {"verb": "verbs"},
    ]


def _steps_fail():
    steps = _steps_ok()
    # 第 3 步断言必假：窗口数不可能是 9999（这一步只读，不动机器）
    steps[2] = {"verb": "windows", "assert": {"field": "count", "op": ">=", "value": 9999}}
    return steps


def _steps_unknown():
    steps = _steps_ok()
    # 第 3 步断言要看的字段回执里根本没有 → 没查到底 → unknown（不是通过）
    steps[2] = {"verb": "windows",
                "assert": {"field": "__回执里没有这个字段__", "op": "==", "value": 1}}
    return steps


# ── 生产事件流只读读法（2026-12-13 fix-3 / lead m01064：每步都要出可视化框）────────
# 依据：HUD（eye-test\hud_frame.py）按 start 行的 target_rect 画框；原来 plan 父进程一句
# _NO_EV[0]=True 把进程内每步的 start/end 一起掐掉 → 一次 plan 在生产流里一条都没有。
# 这里**只读生产流**，绝不设 SPINE_EV_PATH：重定向到临时文件＝把要验的东西绕掉。
def _ev_path():
    import 事件流 as _EVT
    return _EVT.EV_PATH()


def _ev_rows_from(off):
    """读生产事件流里 off 字节之后的行（只读；坏行跳过）。"""
    rows = []
    try:
        with open(_ev_path(), "rb") as f:
            f.seek(max(0, int(off or 0)))
            for ln in f:
                s = ln.decode("utf-8", "replace").strip()
                if not s.startswith("{"):
                    continue
                try:
                    rows.append(json.loads(s))
                except ValueError:
                    pass
    except OSError:
        pass
    return rows


def _rect_near(a, b, tol=2):
    return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple))
            and len(a) == 4 and len(b) == 4
            and all(abs(int(a[i]) - int(b[i])) <= tol for i in range(4)))


def _write_plan(slot, steps):
    os.makedirs(PLAN_DIR, exist_ok=True)
    path = os.path.join(PLAN_DIR, "%s_%s.json" % (TAG, slot))
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"name": "%s_%s" % (TAG, slot), "desc": "临时验收计划（跑完即删）",
                   "steps": steps}, f, ensure_ascii=False, indent=1)
    return path


def _fingerprint(path):
    """字节 + mtime（纳秒）——断言 E 的判据。"""
    st = os.stat(path)
    with open(path, "rb") as f:
        raw = f.read()
    return raw, st.st_mtime_ns


# ── 两种执行器：真 CLI（子进程）/ --变异 档（进程内 + 注入「state 恒真」）──────────
try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def _last_json(text):
    """回执 → dict；抓不到 None（本文件判据吃 None＝「没回执」）。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    """
    r = _解析回执(text, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else None


def _run_cli(name, full=True):
    cmd = [PY, SPINE, "plan", "run", "--name", name] + (["--full"] if full else [])
    t0 = time.perf_counter()
    # 2026-12-12（fix-batch1 C3）：走 子进程_无窗（CREATE_NO_WINDOW），批量跑不再闪黑框。
    p = 子进程.跑(cmd, cwd=HERE, timeout=300)
    dt = time.perf_counter() - t0
    return p.returncode, (p.stdout or "") + (p.stderr or ""), dt


def _mod_globals(m):
    """模块级可赋值全局的浅快照（跳过 __dunder__ 与函数/类/模块对象）。

    抓的是「引用」：main() 里给全局重新赋值能被抓回，但改的是可变容器（dict/list）**内部**就抓不到。
    变异档只在同一次运行里读几个计数器，够用；真要连容器内容一起复位，得给每个容器登记深拷，代价不值。
    """
    import types
    out, keep = {}, set()
    for k, v in list(vars(m).items()):
        if k.startswith("__"):
            keep.add(k)
            continue
        if isinstance(v, (types.FunctionType, type, types.ModuleType)):
            keep.add(k)      # 函数/类/模块不参与复位，但也**不是**「新增」，不许删
            continue
        out[k] = v
    return out, keep


def _restore_globals(m, snap):
    """把快照之后新增的全局删掉、被换掉引用的改回去。返回改动条数。

    `snap` = `_mod_globals()` 的 (值快照, 跳过键集合)。跳过键（函数/类/模块/dunder）**不删**——
    2026-12-14 首版忘了这一步，把 `main` 当「新增全局」删掉，变异档第二轮直接
    `AttributeError: module '脊髓统_变异' has no attribute 'main'`。
    """
    vals, keep = snap if isinstance(snap, tuple) else (snap, set())
    n = 0
    for k in list(vars(m)):
        if k.startswith("__") or k in keep or k in vals:
            continue
        try:
            delattr(m, k)
            n += 1
        except Exception:
            pass
    for k, v in vals.items():
        if getattr(m, k, _MISSING) is not v:
            try:
                setattr(m, k, v)
                n += 1
            except Exception:
                pass
    return n


_MISSING = object()


def _run_mutated():
    """导入脊髓，把「一步的结论」强制成恒真——再跑同一套断言，测试必须变红。

    **为什么必须在进程内跑**：变异要作用在「同一份实现」上——起子进程就没法把 mod 里的判据换成恒真，
    那变异档就退化成「再跑一遍生产档」。代价是这个 716KB 模块的模块级副作用（建目录、读 token）
    和 main() 对全局的赋值都落在本进程里，所以每次 run 都要**逐项复位**（cwd / argv / stdout / 模块全局）。

    2026-12-14（债 core-mutation-inprocess-runs-prod-main）：原先 finally 只还原 argv 与 stdout，
    cwd 与模块全局原样带进下一轮；且不判让位闸——她在动键鼠时变异档照样调 main()。现已补上。
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location("脊髓统_变异", SPINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._plan_step_verdict = lambda st, data, rc: ("true", None, {})
    base_snap = _mod_globals(mod)

    def run(name, full=True):
        argv = ["脊髓统.py", "plan", "run", "--name", name] + (["--full"] if full else [])
        old_argv, old_out, old_cwd = sys.argv[:], sys.stdout, os.getcwd()
        buf = io.StringIO()
        t0 = time.perf_counter()
        gate_rc, why = 闸门.check()
        if gate_rc:
            return 3, "[变异档让开] %s" % (why or "她正在用键鼠"), 0.0
        try:
            mod._T = None
            sys.argv = argv
            sys.stdout = buf
            rc, blob = mod.main()
        finally:
            sys.stdout = old_out
            sys.argv = old_argv
            try:
                if os.getcwd() != old_cwd:
                    os.chdir(old_cwd)
            except Exception:
                pass
            _restore_globals(mod, base_snap)
        return rc, str(blob or "") + "\n" + buf.getvalue(), time.perf_counter() - t0

    return run


# ── 断言收集 ────────────────────────────────────────────────────────────────
class Checker:
    def __init__(self):
        self.fails = []
        self.n = 0

    def ok(self, name, cond, expect, actual):
        self.n += 1
        if cond:
            print("  [PASS] %s" % name)
        else:
            self.fails.append((name, expect, actual))
            print("  [FAIL] %s\n         期望：%s\n         实际：%s" % (name, expect, actual))
        return bool(cond)


def _states_of(doc):
    return [r.get("state") for r in (doc.get("results") or [])]


def run_suite(run, real=True):
    ck = Checker()
    paths = {slot: _write_plan(slot, steps) for slot, steps in
             (("ok", _steps_ok()), ("fail", _steps_fail()), ("unknown", _steps_unknown()))}
    fp_before = {k: _fingerprint(p) for k, p in paths.items()}
    ledger_before = _fingerprint(LEDGER) if os.path.exists(LEDGER) else None
    try:
        # ── A / B / E：5 步全过的计划 ───────────────────────────────────
        print("\n[A/B/E] 5 步只读计划（status/verbs/windows/status/verbs）")
        rc, text, dt = run("%s_ok" % TAG, True)
        doc = _last_json(text) or {}
        print("  5 步总耗时：%.3fs（上限 3.000s）｜rc=%s｜results=%d"
              % (dt, rc, len(doc.get("results") or [])))
        ck.ok("A 5 步总耗时 < 3.0s", dt < 3.0, "< 3.0s", "%.3fs" % dt)
        ck.ok("A' 全过时 rc==0", rc == 0, "rc=0", "rc=%s" % rc)
        ck.ok("A'' 5 步都真跑了（没有 skipped）",
              len(doc.get("results") or []) == 5 and not any(r.get("skipped") for r in doc["results"]),
              "5 条结果、无 skipped", "results=%d skipped=%d" % (
                  len(doc.get("results") or []),
                  sum(1 for r in (doc.get("results") or []) if r.get("skipped"))))
        sts = _states_of(doc)
        ck.ok("B 每步都有 state 字段",
              len(sts) == 5 and all(s is not None for s in sts), "5 个 state", repr(sts))
        ck.ok("B' state 只在 true/false/unknown 内",
              all(s in STATES for s in sts), "⊆ %s" % (STATES,), repr(sts))
        ck.ok("B'' 全过时每步 state 都是 true", sts == ["true"] * 5, '["true"]*5', repr(sts))
        raw_after, mt_after = _fingerprint(paths["ok"])
        ck.ok("E plan.json 字节不变", raw_after == fp_before["ok"][0],
              "%d bytes" % len(fp_before["ok"][0]), "%d bytes" % len(raw_after))
        ck.ok("E' plan.json mtime 不变", mt_after == fp_before["ok"][1],
              str(fp_before["ok"][1]), str(mt_after))

        # ── C：第 3 步断言必假 ──────────────────────────────────────────
        print("\n[C] 第 3 步断言必假（windows.count >= 9999）")
        rc, text, dt = run("%s_fail" % TAG, True)
        doc = _last_json(text) or {}
        res = doc.get("results") or []
        print("  rc=%s  elapsed_ms=%s  failed_at=%s  failure_class=%s  plan_states=%s"
              % (rc, doc.get("elapsed_ms"), doc.get("failed_at"),
                 doc.get("failure_class"), doc.get("plan_states")))
        ck.ok("C 第 3 步判 false", len(res) > 2 and res[2].get("state") == "false",
              'results[2].state="false"', repr(res[2].get("state") if len(res) > 2 else None))
        ck.ok("C' 第 3 步带 failure_class（七类之内）",
              len(res) > 2 and res[2].get("failure_class") in FAILURE_CLASSES,
              "∈ %s" % (FAILURE_CLASSES,), repr(res[2].get("failure_class") if len(res) > 2 else None))
        ck.ok("C'' failed_at == 3", doc.get("failed_at") == 3, "3", repr(doc.get("failed_at")))
        ck.ok("C''' 第 4 步 skipped 且 state=skipped",
              len(res) > 3 and res[3].get("skipped") is True and res[3].get("state") == "skipped",
              "skipped=True state=skipped",
              "skipped=%r state=%r" % (res[3].get("skipped"), res[3].get("state")) if len(res) > 3 else "缺")
        ck.ok("C'''' 第 5 步 skipped 且 state=skipped",
              len(res) > 4 and res[4].get("skipped") is True and res[4].get("state") == "skipped",
              "skipped=True state=skipped",
              "skipped=%r state=%r" % (res[4].get("skipped"), res[4].get("state")) if len(res) > 4 else "缺")
        ck.ok("C''''' 跳过的步骤没有任何输出/耗时",
              all((r.get("out") or "") == "" and r.get("ms") == 0 for r in res[3:]),
              "out='' ms=0", repr([(r.get("out"), r.get("ms")) for r in res[3:]]))
        ck.ok("C6 停在第 3 步时 only 3 步真跑（ran==3）", doc.get("ran") == 3, "3", repr(doc.get("ran")))
        # 2026-12-12（P18 fix-2 / 复审 m3）：skipped 步的 failure_class 必须**显式为 None**——
        # 不是「有七类之一」，也不是「缺键」。「没跑过」和「跑了但判不准」是两件事，
        # 回执口径必须能分开：failure_class 有值＝真失败了；None＝压根没跑。
        ck.ok("C9 skipped 步的 failure_class 是 None（没跑过就没有失败分类）",
              len(res) >= 5 and all(r.get("failure_class", "缺键") is None for r in res[3:]),
              "[None, None]", repr([r.get("failure_class", "缺键") for r in res[3:]]))
        # 折叠档（不给 --full）：failed_at 不能靠 --full 才看得见
        rc2, text2, _ = run("%s_fail" % TAG, False)
        doc2 = _last_json(text2) or {}
        ck.ok("C7 折叠后的回执仍带 failed_at==3", doc2.get("failed_at") == 3,
              "3", repr(doc2.get("failed_at")))
        ck.ok("C8 折叠后的回执仍带每步三态",
              doc2.get("plan_states") == ["true", "true", "false", "skipped", "skipped"],
              '["true","true","false","skipped","skipped"]', repr(doc2.get("plan_states")))

        # ── D：断言看的字段回执里没有 → unknown，且不算通过 ──────────────
        print("\n[D] 第 3 步断言字段在回执里不存在")
        rc, text, dt = run("%s_unknown" % TAG, True)
        doc = _last_json(text) or {}
        res = doc.get("results") or []
        st3 = res[2].get("state") if len(res) > 2 else None
        print("  rc=%s  第 3 步 state=%s  ok=%s  顶层 ok=%s"
              % (rc, st3, res[2].get("ok") if len(res) > 2 else None, doc.get("ok")))
        ck.ok("D 未知时 state == unknown", st3 == "unknown", "unknown", repr(st3))
        ck.ok("D' 未知不计为通过（该步 ok=false、顶层 ok=false）",
              len(res) > 2 and res[2].get("ok") is False and doc.get("ok") is False,
              "ok=False / ok=False",
              "ok=%r / ok=%r" % (res[2].get("ok") if len(res) > 2 else None, doc.get("ok")))
        ck.ok("D'' 未知也当场停（4/5 步 skipped、rc=1）",
              rc == 1 and len(res) > 4 and res[3].get("skipped") and res[4].get("skipped"),
              "rc=1 且 4/5 步 skipped",
              "rc=%s skipped=%r" % (rc, [r.get("skipped") for r in res[3:]]))
        ck.ok("D''' 通过的步数只算 true（2 步）",
              sum(1 for s in _states_of(doc) if s == "true") == 2, "2",
              repr(sum(1 for s in _states_of(doc) if s == "true")))

        # ── 账本零副作用 ────────────────────────────────────────────────
        ledger_after = _fingerprint(LEDGER) if os.path.exists(LEDGER) else None
        # spec ③ 要「用动作账本行数比对」：把前后行数直接写进断言名，PASS 行自己就带读数。
        _lrows_b = 0 if ledger_before is None else ledger_before[0].count(b"\n")
        _lrows_a = 0 if ledger_after is None else ledger_after[0].count(b"\n")
        ck.ok("账本零副作用：动作账本.jsonl 行数 %d → %d（字节/mtime 也不变）" % (_lrows_b, _lrows_a),
              _lrows_b == _lrows_a and
              ((ledger_before is None and ledger_after is None) or
               (ledger_before and ledger_after and ledger_before == ledger_after)),
              "行数相同且字节与 mtime 不变",
              "before=%s after=%s 行 %d→%d" % (
                  None if ledger_before is None else len(ledger_before[0]),
                  None if ledger_after is None else len(ledger_after[0]), _lrows_b, _lrows_a))
        for slot, p in paths.items():
            ck.ok("E 全流程 %s.json 字节/mtime 不变" % slot,
                  _fingerprint(p) == fp_before[slot],
                  "字节与 mtime 不变", "变了")

        # ── G：目标窗口已关 → 判不了（unknown），不算通过 ────────────────
        print("\n[G] 目标窗口已关（verify 找不到窗口）")
        gone_mark = "P18已关窗%d" % os.getpid()
        gpath = _write_plan("gone", [
            {"verb": "status"},
            {"verb": "status", "assert": {"field": "ok", "op": "==", "value": True}},
            {"verb": "verify", "args": {"--window": "%s_窗口不存在.txt" % TAG, "--text": gone_mark},
             "assert": [{"text": gone_mark}]},
            {"verb": "status"},
        ])
        gfp = _fingerprint(gpath)
        try:
            rc, text, dt = run("%s_gone" % TAG, True)
            gdoc = _last_json(text) or {}
            gres = gdoc.get("results") or []
            gst = gres[2].get("state") if len(gres) > 2 else None
            print("  rc=%s  第 3 步 state=%s  failure_class=%s  plan_states=%s"
                  % (rc, gst, gdoc.get("failure_class"), gdoc.get("plan_states")))
            ck.ok("G 目标窗口已关时 state == unknown", gst == "unknown", "unknown", repr(gst))
            ck.ok("G' unknown 不算通过（顶层 ok=false、rc=1、failed_at=3）",
                  gdoc.get("ok") is False and rc == 1 and gdoc.get("failed_at") == 3,
                  "ok=False rc=1 failed_at=3",
                  "ok=%r rc=%s failed_at=%r" % (gdoc.get("ok"), rc, gdoc.get("failed_at")))
            ck.ok("G'' 该步 failure_class 归到「没目标窗口」这一类",
                  gdoc.get("failure_class") == "no_target_window", "no_target_window",
                  repr(gdoc.get("failure_class")))
            ck.ok("G''' 第 4 步仍然 skipped（unknown 也当场停）",
                  len(gres) > 3 and gres[3].get("state") == "skipped", "skipped",
                  repr(gres[3].get("state") if len(gres) > 3 else None))
            ck.ok("G'''' 全流程 plan.json 字节/mtime 不变", _fingerprint(gpath) == gfp,
                  "字节与 mtime 不变", "变了")
        finally:
            try:
                os.remove(gpath)
            except OSError:
                pass

        # ── C-W / H / U：失败即停的零副作用（可观测写入）、expect 字段名、判据单测 ──
        _suite_c_write(ck, run)
        _suite_expect(ck, run)
        _suite_verdict_unit(ck)

        # ── F：真实动作 5 步（只用自己的靶窗；她动键鼠就让开）────────────
        if real:
            _suite_subproc_tax(ck)
            _suite_real(ck, run)
            _suite_window_gone_e2e(ck, run)
            _suite_wmclose_probe(ck, run)       # 复审 m4：她点 X 的动作路径，独立在 [G2] 之后
        else:
            print("\n[F/G2] 真动作档跳过（变异档只跑 [C-W] 的靶窗写入 + 只读判据，不点别人窗口）")
    finally:
        for p in paths.values():
            try:
                os.remove(p)
            except OSError:
                pass
    return ck


# 2026-12-14（债 tst-plan-batch-hardcoded-ms-thresholds）：启动税判据原来把 120 / 600 两个
# 毫秒数写死在两处断言里，等于「同一条判据的阈值」被拆成两个必须同步改的常数——改一处忘另一处，
# 两档结论立刻自相矛盾；机器忙或调度抖动直接假红。现在只留**一个**进程内阈值，子进程档的
# 反向对照拿它比（> 阈值即证明判据能红），不再另立 600。
_UNACC_INPROC_MS = int(os.environ.get("SPINE_PLAN_UNACC_INPROC_MS") or 120)


def _run_cli_subproc(name, full=True):
    """老路对照：SPINE_PLAN_SUBPROC=1 plan run（每步一个子进程）——只用来量「启动税」。

    2026-12-12（P18 fix-1 / 复审 C4）：开关从 `--subproc` 改成环境变量。CLI 上不再有这个
    参数名，参数表也就不再和 能力表.py 打架（测试_动词自描述 那条「多=['--subproc']」消失）。
    """
    cmd = [PY, SPINE, "plan", "run", "--name", name] + (["--full"] if full else [])
    old = os.environ.get("SPINE_PLAN_SUBPROC")
    os.environ["SPINE_PLAN_SUBPROC"] = "1"      # 子进程继承环境变量
    try:
        p = 子进程.跑(cmd, cwd=HERE, timeout=300)
    finally:
        if old is None:
            os.environ.pop("SPINE_PLAN_SUBPROC", None)
        else:
            os.environ["SPINE_PLAN_SUBPROC"] = old
    return p.returncode, (p.stdout or "") + (p.stderr or ""), None


def _suite_subproc_tax(ck):
    """同一条只读计划跑两遍：进程内 vs 每步子进程，用**同一个判据**两版读数对照。

    2026-12-12（P18 fix-1 / 复审 C1）：判据从「sum(ms) >= elapsed_ms」改成
    「sum_ms <= elapsed_ms 且 unaccounted_ms <= 120」。改前那条按构造恒真（elapsed 就是
    sum 的别名），这条不是：子进程档每步的进程启动税落在 elapsed 里、不在 sum(ms) 里，
    unaccounted_ms 立刻从个位数涨到 5 步 × 启动税 —— 于是同一条判据在子进程档**必红**。
    2026-12-12（P18 fix-2 / 复审 m1）：两条判据拆开写 —— `sum_ms <= elapsed_ms` 由
    「逐步下取整 + 总计上取整」构造保证，只作 sanity；真正能红的是 `unaccounted_ms<=120`，
    它在子进程档的反向读数（>600）由 F4'' 给出，F3b 的 actual 里直接引用同一次读数。
    """
    print("\n[F-t] 启动税对照：同一条 5 步只读计划，进程内 vs SPINE_PLAN_SUBPROC=1")
    path = _write_plan("tax", _steps_ok())
    fp = _fingerprint(path)
    try:
        rc0, t0, dt0 = _run_cli("%s_tax" % TAG)
        rc1, t1, dt1 = _run_cli_subproc("%s_tax" % TAG)
        d0, d1 = _last_json(t0) or {}, _last_json(t1) or {}
        ms0 = [r.get("ms") for r in (d0.get("results") or [])]
        ms1 = [r.get("ms") for r in (d1.get("results") or [])]
        print("  进程内：rc=%s 每步 ms=%s  sum_ms=%s elapsed_ms=%s unaccounted_ms=%s"
              % (rc0, ms0, d0.get("sum_ms"), d0.get("elapsed_ms"), d0.get("unaccounted_ms")))
        print("  子进程：rc=%s 每步 ms=%s  sum_ms=%s elapsed_ms=%s unaccounted_ms=%s"
              % (rc1, ms1, d1.get("sum_ms"), d1.get("elapsed_ms"), d1.get("unaccounted_ms")))
        # 2026-12-12（P18 fix-2 / 复审 m1）：把两档读数存起来，[F] 的 F3b 直接引用，
        # 一条断言里同时给出「进程内 <=120」和「子进程那档 >600」的反向对照。
        _TAX["inproc_unaccounted"] = d0.get("unaccounted_ms")
        _TAX["subproc_unaccounted"] = d1.get("unaccounted_ms")
        # 判据①：进程内档必须满足（步间开销 < 阈值）
        ck.ok("F4' 进程内：sum_ms <= elapsed_ms 且 unaccounted_ms <= %d" % _UNACC_INPROC_MS,
              isinstance(d0.get("sum_ms"), int) and isinstance(d0.get("elapsed_ms"), int)
              and isinstance(d0.get("unaccounted_ms"), int)
              and d0["sum_ms"] <= d0["elapsed_ms"] and d0["unaccounted_ms"] <= _UNACC_INPROC_MS,
              "sum<=elapsed 且 unaccounted<=%d" % _UNACC_INPROC_MS,
              "sum=%s elapsed=%s unaccounted=%s" % (d0.get("sum_ms"), d0.get("elapsed_ms"),
                                                    d0.get("unaccounted_ms")))
        # 判据②：同一条判据在子进程档**必红**（启动税撑爆 unaccounted）——这就是它的反例。
        # 阈值与判据①同一个：只要求「超过它」，不另立一个更大的数（否则改一处必忘另一处）。
        ck.ok("F4'' 同一条判据在子进程档必红（unaccounted_ms > %d）" % _UNACC_INPROC_MS,
              isinstance(d1.get("elapsed_ms"), int) and isinstance(d1.get("unaccounted_ms"), int)
              and d1["unaccounted_ms"] > _UNACC_INPROC_MS,
              "unaccounted_ms > %d（5 步 × 启动税）" % _UNACC_INPROC_MS,
              "unaccounted=%s elapsed=%s" % (d1.get("unaccounted_ms"), d1.get("elapsed_ms")))
        ck.ok("F4''' 两版 sum_ms 都 <= 各自的 elapsed_ms（下取整/上取整保证）",
              isinstance(d1.get("sum_ms"), int) and d1["sum_ms"] <= d1["elapsed_ms"]
              and d0["sum_ms"] <= d0["elapsed_ms"],
              "两版都成立",
              "%s/%s ｜ %s/%s" % (d0.get("sum_ms"), d0.get("elapsed_ms"),
                                  d1.get("sum_ms"), d1.get("elapsed_ms")))
        ck.ok("F4'''' 两版结论一致（都 5 步 true、ok 相同）且子进程档 subproc=True",
              d0.get("plan_states") == d1.get("plan_states") == ["true"] * 5
              and d0.get("ok") == d1.get("ok") is True and d1.get("subproc") is True,
              'plan_states=["true"]*5 ok=True subproc=True',
              "%r/%r ok=%r/%r subproc=%r" % (d0.get("plan_states"), d1.get("plan_states"),
                                             d0.get("ok"), d1.get("ok"), d1.get("subproc")))
        ck.ok("F4t 两版都不改 plan.json 字节/mtime", _fingerprint(path) == fp, "不变", "变了")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _suite_c_write(ck, run):
    """[C-W] 失败即停的**零副作用**：第 4 步是个写入（type 一段标记串），必须没跑。

    2026-12-12（P18 fix-1 / 复审 C3）：改前 [C] 的第 4/5 步都是只读动词（status/verify），
    失败即停就算失效、第 4 步真跑了，动作账本也不会变 —— 那条「零副作用」断言按构造恒真。
    现在第 4 步改成对自建靶窗的**可观测写入**，判据两条：
      ① 靶窗正文里没有那个标记串，且正文与运行前逐字相同（测试侧 WM_GETTEXT 外部读，
         不看脊髓回执——回执的 ok/state 是被测对象自己说的）；
      ② 动作账本 行数/字节/mtime 三点不变（辅判据：type 这个动词本来就不写账本，
         所以它在变异档里仍然绿，真正会红的解释权归 ①）。
    变异档（_plan_step_verdict 恒真）下第 3 步不会停，第 4 步真的会把标记打进靶窗 → ① 必红。
    """
    print("\n[C-W] 失败即停的零副作用：第 4 步是写入（type 标记串），必须没跑")
    ok_gate, why_gate = _wait_gate()
    ck.ok("C-W0 让位闸放行（本段要碰自建靶窗）", ok_gate, "放行（她停手 ≥4s）", why_gate or "放行")
    if not ok_gate:
        return
    mark = "P18不该写入%d" % os.getpid()
    p = None
    path = None
    got = {}
    try:
        p, g, _geo, _txt = _spawn_fixture("W", "1500,80,600,480")
        if not g:
            ck.ok("C-W1 靶窗起来了", False, "geom 一份", "没起来")
            return
        line0 = g["lines"][0]["mid"]
        steps = [
            {"verb": "focus", "args": {"--window": g["title"]}},
            {"verb": "click", "args": {"--x": line0[0], "--y": line0[1], "--window": g["hwnd"]}},
            {"verb": "windows", "assert": {"field": "count", "op": ">=", "value": 9999}},
            {"verb": "type", "args": {"--text": mark, "--window": g["hwnd"]}},
            {"verb": "status"},
        ]
        path = _write_plan("cwrite", steps)
        fp0 = _fingerprint(path)
        led0 = _fingerprint(LEDGER) if os.path.exists(LEDGER) else None
        txt0 = _edit_text(g["edit_hwnd"])
        rc, text, dt = run("%s_cwrite" % TAG, True)
        doc = _last_json(text) or {}
        res = doc.get("results") or []
        txt1 = _edit_text(g["edit_hwnd"])
        led1 = _fingerprint(LEDGER) if os.path.exists(LEDGER) else None
        got = {"rc": rc, "doc": doc, "res": res, "txt0": txt0, "txt1": txt1,
               "led0": led0, "led1": led1, "fp0": fp0, "fp1": _fingerprint(path)}
        print("  rc=%s  plan_states=%s  靶窗正文改前 %d 字 / 改后 %d 字"
              % (rc, doc.get("plan_states"), len(txt0), len(txt1)))
    finally:
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
        if p is not None:
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.4)
        pid = getattr(p, "pid", None)
        p = None
        import gc as _gc2
        _gc2.collect()
        got["alive_after"] = [pid] if (pid and _pid_alive(pid)) else []
        got["titles_after"] = _top_titles(TAG)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    res, doc = got.get("res") or [], got.get("doc") or {}
    st3 = res[2].get("state") if len(res) > 2 else None
    ck.ok("C-W1 第 3 步判 false（windows.count>=9999 不可能成立）", st3 == "false", "false", repr(st3))
    ck.ok("C-W2 failed_at==3，第 4/5 步 skipped（失败即停真生效，写入步没被放行）",
          doc.get("failed_at") == 3 and len(res) == 5
          and all(r.get("skipped") is True and r.get("state") == "skipped" for r in res[3:]),
          "failed_at=3 且 4/5 步 skipped",
          "failed_at=%r states=%r" % (doc.get("failed_at"), [r.get("state") for r in res]))
    _t0, _t1 = got.get("txt0"), got.get("txt1")
    ck.ok("C-W3 靶窗正文不含写入标记，且与运行前逐字相同（外部 WM_GETTEXT 读）",
          isinstance(_t0, str) and isinstance(_t1, str) and mark not in _t1 and _t1 == _t0,
          "不含标记串且与运行前逐字相同",
          "含标记=%r 内容变化=%r 改后前 60 字=%r"
          % (mark in (_t1 or ""), _t1 != _t0, (_t1 or "")[:60]))
    lb, la = got.get("led0"), got.get("led1")
    lrows_b = 0 if lb is None else lb[0].count(b"\n")
    lrows_a = 0 if la is None else la[0].count(b"\n")
    ck.ok("C-W4 动作账本行数/字节/mtime 不变（%d → %d 行）" % (lrows_b, lrows_a),
          lrows_b == lrows_a and ((lb is None and la is None) or (lb and la and lb == la)),
          "行数相同且字节与 mtime 不变",
          "before=%s after=%s 行 %d→%d" % (None if lb is None else len(lb[0]),
                                           None if la is None else len(la[0]), lrows_b, lrows_a))
    ck.ok("C-W5 plan.json 字节/mtime 不变",
          bool(got.get("fp0")) and got.get("fp1") == got.get("fp0"), "不变", "变了")
    ck.ok("C-W6 收尾：靶窗进程与顶层窗口归零",
          got.get("alive_after") == [] and got.get("titles_after") == [],
          "[] / []", "%r / %r" % (got.get("alive_after"), got.get("titles_after")))


def _suite_expect(ck, run):
    """[H] 字段名 `expect` 本身有用：expect 写一条必假的，这一步必须 false（不许被忽略）。

    2026-12-12（P18 fix-1 / 复审 m6）：`_plan_expects` 认 expect/expects/assert 三个键。
    把 expect 支持删掉后，这一步会退化成「没有断言 → 只看动词 ok → true」，
    H/H' 立刻变红 —— 这条覆盖就是为了让「删掉 expect 支持」必然变红。
    """
    print("\n[H] expect 字段名：expect 写假断言时这一步必须 false（没被当成没写）")
    path = _write_plan("expect", [
        {"verb": "status", "expect": [{"field": "ok", "op": "==", "value": False}]},
        {"verb": "status"},
    ])
    fp = _fingerprint(path)
    try:
        rc, text, dt = run("%s_expect" % TAG, True)
        doc = _last_json(text) or {}
        res = doc.get("results") or []
        ex = (res[0].get("expect_results") if res else None) or []
        print("  rc=%s  步1 state=%s  expect_results=%r  failed_at=%s"
              % (rc, res[0].get("state") if res else None, ex, doc.get("failed_at")))
        ck.ok("H 步1 用 expect 判 false（status 的 ok 明明是 true，expect 要求 false）",
              bool(res) and res[0].get("state") == "false", 'results[0].state="false"',
              repr(res[0].get("state") if res else None))
        ck.ok("H' expect 结果进了 expect_results（每个 expect 一条、state=false）",
              len(ex) == 1 and ex[0].get("state") == "false", "1 条、state=false", repr(ex))
        ck.ok("H'' failed_at==1 且步2 skipped（expect 不成立也当场停）",
              doc.get("failed_at") == 1 and len(res) > 1 and res[1].get("state") == "skipped",
              "failed_at=1 且步2 skipped",
              "failed_at=%r states=%r" % (doc.get("failed_at"), [r.get("state") for r in res]))
        ck.ok("Ht plan.json 字节/mtime 不变", _fingerprint(path) == fp, "不变", "变了")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _plan_ok_of(state):
    """回执口径：只有 state=='true' 才算过（unknown/false/skipped 都不算）。"""
    return state == "true"


def _suite_verdict_unit(ck):
    """[U] `_plan_step_verdict` 单测：window_gone（窗口存在过、执行中消失）必须判 unknown。

    2026-12-12（P18 fix-1 / 复审 m3）：端到端那条（[G2]）走的是真窗口，这条走判据函数本身，
    两条一起才算把「执行中消失」覆盖到位。顺带覆盖 m6：带 expect 的步在盲观察下
    expect_results 非空（expect 字段名没被忽略）。
    """
    print("\n[U] _plan_step_verdict 单测：window_gone / no_target_window → unknown")
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location("脊髓统_单测", SPINE)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    gone_win = "%s_此刻不存在.txt" % TAG
    step = {"verb": "verify", "args": {"--window": gone_win}, "expect": [{"text": "P18单测串"}]}
    s1, c1, i1 = mod._plan_step_verdict(step, {"ok": False, "reason": "window_gone",
                                               "why": "窗口在动作中消失"}, 1)
    s2, c2, i2 = mod._plan_step_verdict(step, {"ok": False, "reason": "no_target_window",
                                               "why": "没找到窗口"}, 1)
    print("  window_gone → %r / %r  ｜ no_target_window → %r / %r" % (s1, c1, s2, c2))
    ck.ok("U1 window_gone（窗口存在过、执行中消失）→ unknown，不算通过", s1 == "unknown", "unknown", repr(s1))
    ck.ok("U2 window_gone 的 failure_class 归到 no_target_window", c1 == "no_target_window",
          "no_target_window", repr(c1))
    ck.ok("U3 no_target_window → unknown（同一类盲观察）", s2 == "unknown", "unknown", repr(s2))
    ck.ok("U4 expect 字段名被认：expect_results 非空且每条都是 unknown",
          bool((i1 or {}).get("expect_results")) and
          all(x.get("state") == "unknown" for x in (i1 or {}).get("expect_results") or []),
          "非空、全 unknown", repr((i1 or {}).get("expect_results")))
    # 2026-12-12（P18 fix-3 / 复审 C4）：让位闸拒绝的语义——实测过 state='false' class='no_effect'
    # why='她正在用键鼠（空闲 0.1s），不抢前台'。那是「没许我动」，不是「动了没效果」：
    # 结论必须 unknown（判不了）、分类必须 gate，且 gate 本来就在七类闭集里。
    _gd = {"ok": False, "guard_step": "idle_ge_4s", "idle": 0.1,
           "why": "她正在用键鼠（空闲 0.1s），不抢前台：去掉 --window 或稍后再点",
           "gate_source": "GetLastInputInfo", "next": "等 5 秒再跑同一条"}
    s3, c3, i3 = mod._plan_step_verdict({"verb": "click"}, _gd, 2)
    print("  让位闸拒绝 → %r / %r ｜why=%r" % (s3, c3, ((i3 or {}).get("why") or "")[:60]))
    ck.ok("C4a 让位闸拒绝 → state=unknown（不是 false）", s3 == "unknown", "unknown", repr(s3))
    ck.ok("C4b 让位闸拒绝 → failure_class=gate（不是 no_effect）", c3 == "gate", "gate", repr(c3))
    ck.ok("C4c gate 在 PLAN_FAILURE_CLASSES 闭集里（不是临时造的词）",
          "gate" in getattr(mod, "PLAN_FAILURE_CLASSES", ()), "gate ∈ 闭集",
          repr(getattr(mod, "PLAN_FAILURE_CLASSES", None)))
    ck.ok("C4d 闸门拒绝时顶层 ok 仍为 false（unknown 不算通过）",
          _plan_ok_of(s3) is False, "ok=false", repr(_plan_ok_of(s3)))


def _suite_window_gone_e2e(ck, run):
    """[G2] 端到端：窗口**存在过**、到该步时已经没了 → 该步 unknown（复审 m3 的第二条腿）。

    为什么不做「点靶窗自己的关窗按钮」那种形状：本机合成点击按不到靶窗那个按钮——实测点完
    靶窗日志里既没有 0x0201/0x0202，窗口也不销毁（temp\fix1-点击落地-输出.txt），那种形状
    只能靠时序赌，红了也分不清是判据坏了还是点击没打进去。所以端到端拆成两段确定性动作：
      ① 靶窗起好后先跑 [window, focus] 两步 → 两步都 true（窗口**确实存在过**）；
      ② 由测试把靶窗杀掉、等到窗口真的不在了，再跑 [click(带断言), verify] → 第一步判
         unknown + no_target_window（不是 false、也不是 true），后一步 skipped，顶层 ok=false / rc=1。
    覆盖边界说清楚：「消失发生在**单个动作内部**（点完目标自毁）」这条由 [U] 直接调用
    _plan_step_verdict 的单测覆盖；端到端覆盖的是「窗口在计划执行到这一步时已经不在 → unknown」，
    以及「unknown 不算通过（顶层 ok=false）、后面的步 skipped」这条整链。
    """
    print("\n[G2] 端到端：靶窗存在过、到该步时已经没了 → 该步 unknown")
    ok_gate, why_gate = _wait_gate()
    ck.ok("G2-0 让位闸放行（本段点的是自建靶窗）", ok_gate, "放行（她停手 ≥4s）", why_gate or "放行")
    if not ok_gate:
        return
    p = None
    paths = []
    got = {}
    try:
        p, g, _geo, _txt = _spawn_fixture("G", "1500,600,600,420")
        if not g:
            ck.ok("G2-1 靶窗起来了（geom 一份）", False, "geom 非空", repr(not g))
            return
        mid = g["lines"][0]["mid"]
        mark = "P18消失%d" % os.getpid()
        patha = _write_plan("goneA", [
            {"verb": "window", "args": {"--window": g["hwnd"]}},
            {"verb": "focus", "args": {"--window": g["title"]}},
        ])
        paths.append(patha)
        rca, texta, _dta = run("%s_goneA" % TAG, True)
        doca = _last_json(texta) or {}
        resa = doca.get("results") or []
        got["rc"] = rca
        got["doc"] = doca
        got["res"] = resa
        print("  相位① rc=%s states=%r" % (rca, [r.get("state") for r in resa]))
        # 相位②：把靶窗真的杀掉，等到进程没了（窗口随之销毁），再让计划去碰它
        pid = getattr(p, "pid", None)
        try:
            p.terminate()
        except Exception:
            pass
        try:
            p.wait(timeout=8)
        except Exception:
            try:
                p.kill()
                p.wait(timeout=5)
            except Exception:
                pass
        t0 = time.time()
        while time.time() - t0 < 5.0 and pid and _pid_alive(pid):
            time.sleep(0.1)
        # 判「窗口真的没了」只认屏幕上的顶层窗口（复用收尾用的 _top_titles），不信 pid：
        # 进程还没彻底退出时 OpenProcess 仍可能成功，但窗口已经销毁——这里要的是后者。
        while time.time() - t0 < 6.0 and _top_titles(TAG):
            time.sleep(0.1)
        got["pid_gone"] = bool(pid) and not _pid_alive(pid)
        got["window_gone"] = (_top_titles(TAG) == [])
        time.sleep(0.3)
        pathb = _write_plan("goneB", [
            {"verb": "click", "args": {"--x": mid[0], "--y": mid[1], "--window": g["hwnd"]},
             "assert": [{"text": mark}]},
            {"verb": "verify", "args": {"--text": mark, "--window": g["hwnd"]},
             "assert": [{"text": mark}]},
        ])
        paths.append(pathb)
        rcb, textb, _dtb = run("%s_goneB" % TAG, True)
        docb = _last_json(textb) or {}
        resb = docb.get("results") or []
        got["rc_b"] = rcb
        got["doc_b"] = docb
        got["res_b"] = resb
        print("  相位② rc=%s ok=%s states=%r classes=%r"
              % (rcb, docb.get("ok"), [r.get("state") for r in resb],
                 [r.get("failure_class") for r in resb]))
    finally:
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
        if p is not None:
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.4)
        pid = getattr(p, "pid", None)
        p = None
        import gc as _gc3
        _gc3.collect()
        got["alive_after"] = [pid] if (pid and _pid_alive(pid)) else []
        got["titles_after"] = _top_titles(TAG)
        for f in paths:
            try:
                os.remove(f)
            except OSError:
                pass

    resa, resb = got.get("res") or [], got.get("res_b") or []
    docb = got.get("doc_b") or {}
    first = resb[0] if resb else {}
    ck.ok("G2-1 窗口确实存在过：相位①的 window/focus 两步都 true",
          len(resa) >= 2 and resa[0].get("state") == "true" and resa[1].get("state") == "true",
          "步1/2 state=true", "states=%r" % ([r.get("state") for r in resa],))
    ck.ok("G2-2 测试把靶窗关掉了（顶层窗口重扫归零）",
          got.get("window_gone") is True, "窗口已销毁", "window_gone=%r pid_gone=%r titles=%r"
          % (got.get("window_gone"), got.get("pid_gone"), got.get("titles_after")))
    ck.ok("G2-3 窗口没了之后的动作步判 unknown + no_target_window（不是 false，也不是 true）",
          first.get("state") == "unknown" and first.get("failure_class") == "no_target_window",
          "state=unknown + failure_class=no_target_window",
          "state=%r class=%r why=%r" % (first.get("state"), first.get("failure_class"),
                                        str(first.get("why") or "")[:120]))
    ck.ok("G2-4 unknown 不算通过：顶层 ok=false、rc=1、后一步 skipped",
          docb.get("ok") is False and got.get("rc_b") == 1
          and any(r.get("state") == "skipped" for r in resb),
          "ok=False rc=1 且有 skipped", "ok=%r rc=%s states=%r"
          % (docb.get("ok"), got.get("rc_b"), [r.get("state") for r in resb]))
    ck.ok("G2-5 收尾：靶窗进程与顶层窗口归零",
          got.get("alive_after") == [] and got.get("titles_after") == [],
          "[] / []", "%r / %r" % (got.get("alive_after"), got.get("titles_after")))


def _suite_wmclose_probe(ck, run):
    """[G3] 独立探针：「她自己点了 X」这条动作路径（复审 m4）。

    为什么单列一条、不串进 [F] 的 5 步：G2 用 `p.terminate()` 造「窗口没了」，那是**测试把进程打死**，
    不是她自己点 X。真实路径是窗口过程收到 WM_CLOSE → 销毁窗口 → 进程退出；她点标题栏那个 X 走的
    就是这条消息。这里用 `PostMessage(hwnd, WM_CLOSE=0x0010)` 投一条一模一样的关窗消息，让靶窗
    **自己**销毁，再让计划去碰那个 hwnd：必须判 unknown + no_target_window（不是 false、不是 true）。

    靶窗侧静态证据：`评测\记事本靶窗.py` 的窗口过程 `if msg == WM_CLOSE: DestroyWindow(h)` →
    WM_DESTROY → PostQuitMessage（304–309 行），所以 WM_CLOSE 一定销毁窗口，不用赌时序。
    退路（实测首选不生效才走，并在读数里留证据）：`SendMessageTimeout(WM_CLOSE, SMTO_ABORTIFHUNG)`
    → `DestroyWindow`。三条路的实测读数都进断言 actual，不挑绿的那条。
    """
    print("\n[G3] 独立探针：她自己点 X（PostMessage WM_CLOSE 关窗）→ 下一步 unknown")
    ok_gate, why_gate = _wait_gate()
    ck.ok("G3-0 让位闸放行（本段只碰自建靶窗）", ok_gate, "放行（她停手 ≥4s）", why_gate or "放行")
    if not ok_gate:
        return
    WM_CLOSE = 0x0010
    p = None
    paths = []
    got = {}
    try:
        p, g, _geo, _txt = _spawn_fixture("X", "1520,120,560,380")
        if not g:
            ck.ok("G3-1 靶窗起来了（geom 一份）", False, "geom 非空", repr(not g))
            return
        hwnd = int(g["hwnd"])
        mid = g["lines"][0]["mid"]
        mark = "P18点X%d" % os.getpid()
        u = ctypes.windll.user32
        got["alive_before"] = bool(u.IsWindow(ctypes.c_void_p(hwnd)))
        # ① 首选：PostMessage(WM_CLOSE)——靶窗自己走「她点 X」那条销毁路径
        u.PostMessageW(ctypes.c_void_p(hwnd), WM_CLOSE, 0, 0)
        got["method"] = "PostMessage(WM_CLOSE)"
        t0 = time.time()
        while time.time() - t0 < 3.0 and (u.IsWindow(ctypes.c_void_p(hwnd)) or _top_titles(TAG)):
            time.sleep(0.02)
        got["gone"] = (not bool(u.IsWindow(ctypes.c_void_p(hwnd)))) and (_top_titles(TAG) == [])
        # ② 退路一：SendMessageTimeout(WM_CLOSE)，SMTO_ABORTIFHUNG=0x0002——窗口过程卡住也能等到返回
        if not got["gone"]:
            res = wintypes.DWORD()
            u.SendMessageTimeoutW(ctypes.c_void_p(hwnd), WM_CLOSE, 0, 0, 0x0002, 1000,
                                  ctypes.byref(res))
            t1 = time.time()
            while time.time() - t1 < 2.0 and (u.IsWindow(ctypes.c_void_p(hwnd)) or _top_titles(TAG)):
                time.sleep(0.02)
            got["gone"] = (not bool(u.IsWindow(ctypes.c_void_p(hwnd)))) and (_top_titles(TAG) == [])
            got["method"] = "SendMessageTimeout(WM_CLOSE, SMTO_ABORTIFHUNG)"
        # ③ 退路二：DestroyWindow（跨线程通常返回 0；读数留证据）
        if not got["gone"]:
            got["destroy_rc"] = int(u.DestroyWindow(ctypes.c_void_p(hwnd)))
            time.sleep(0.3)
            got["gone"] = not bool(u.IsWindow(ctypes.c_void_p(hwnd)))
            got["method"] += " → DestroyWindow(rc=%r)" % got.get("destroy_rc")
        print("  关窗方式=%s  alive_before=%s  gone=%s  destroy_rc=%r  顶层标题=%r"
              % (got.get("method"), got.get("alive_before"), got.get("gone"),
                 got.get("destroy_rc"), _top_titles(TAG)))
        pathb = _write_plan("xclose", [
            {"verb": "click", "args": {"--x": mid[0], "--y": mid[1], "--window": g["hwnd"]},
             "assert": [{"text": mark}]},
            {"verb": "status"},
        ])
        paths.append(pathb)
        rcb, textb, _dtb = run("%s_xclose" % TAG, True)
        docb = _last_json(textb) or {}
        resb = docb.get("results") or []
        got["rc_b"] = rcb
        got["doc_b"] = docb
        got["res_b"] = resb
        print("  关窗后 rc=%s ok=%s states=%r classes=%r"
              % (rcb, docb.get("ok"), [r.get("state") for r in resb],
                 [r.get("failure_class") for r in resb]))
    finally:
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
        if p is not None:
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.4)
        pid = getattr(p, "pid", None)
        p = None
        import gc as _gc4
        _gc4.collect()
        got["alive_after"] = [pid] if (pid and _pid_alive(pid)) else []
        got["titles_after"] = _top_titles(TAG)
        for f in paths:
            try:
                os.remove(f)
            except OSError:
                pass

    resb = got.get("res_b") or []
    first = resb[0] if resb else {}
    docb = got.get("doc_b") or {}
    ck.ok("G3-1 关窗前窗口在、WM_CLOSE 把它确定性关掉（IsWindow=false 且本测试顶层标题归零）",
          got.get("alive_before") is True and got.get("gone") is True,
          "关窗前 IsWindow=true / 关窗后 false 且标题归零",
          "方式=%s alive_before=%r gone=%r destroy_rc=%r 标题=%r"
          % (got.get("method"), got.get("alive_before"), got.get("gone"),
             got.get("destroy_rc"), got.get("titles_after")))
    ck.ok("G3-2 她点 X 之后的第一步判 unknown + no_target_window（不是 false，也不是 true）",
          first.get("state") == "unknown" and first.get("failure_class") == "no_target_window",
          "state=unknown + failure_class=no_target_window",
          "state=%r class=%r why=%r" % (first.get("state"), first.get("failure_class"),
                                        str(first.get("why") or "")[:120]))
    ck.ok("G3-3 unknown 不算通过：顶层 ok=false、rc=1",
          docb.get("ok") is False and got.get("rc_b") == 1, "ok=False rc=1",
          "ok=%r rc=%s" % (docb.get("ok"), got.get("rc_b")))
    ck.ok("G3-4 收尾：靶窗进程与顶层窗口归零",
          got.get("alive_after") == [] and got.get("titles_after") == [],
          "[] / []", "%r / %r" % (got.get("alive_after"), got.get("titles_after")))


def _suite_real(ck, run):
    """[F] 真实动作 5 步：记事本 → 激活 → 点编辑区 → 打字 → 断言文本存在。

    只碰自己 spawn 的两个靶窗（A 作靶、B 后建抢前台，让「激活」这一步真的要从后面拉到前面）。
    收尾一律 terminate + 核对进程/顶层窗口归零；她动键鼠时让位闸不放行就明说，不硬闯。
    """
    print("\n[F] 真实动作 5 步（自建靶窗：激活→点编辑区→打字→断言文本）")
    ok_gate, why_gate = _wait_gate()
    ck.ok("F0 让位闸放行", ok_gate, "放行（她停手 ≥4s）", why_gate or "放行")
    if not ok_gate:
        return
    mark = "P18真动作%d" % os.getpid()
    pa = pb = None
    pids, path = [], None
    got = {}
    try:
        pa, ga, geoa, _ta = _spawn_fixture("A", "820,80,700,620")
        pb, gb, geob, _tb = _spawn_fixture("B", "120,80,500,400")
        pids = [p for p in (getattr(pa, "pid", None), getattr(pb, "pid", None)) if p]
        if not (ga and gb):
            ck.ok("F1 两个靶窗都起来了", False, "geom 两份", "A=%s B=%s" % (bool(ga), bool(gb)))
            return
        line0 = ga["lines"][0]["mid"]
        print("  靶窗 A hwnd=%s 标题=%r 首行中点=%s" % (ga["hwnd"], ga["title"], line0))
        # 事件流锚点：三次真实档跑之前先记字节偏移，跑完只数这一段里「属于本靶窗」的 start 行。
        # 同一个流别人也在写（别的线），所以按 target_hwnd 过滤，不信「这段时间的都是我的」。
        got["ev0"] = os.path.getsize(_ev_path()) if os.path.exists(_ev_path()) else 0
        got["hwnd"] = ga["hwnd"]
        got["target_rect"] = ga.get("window_rect") or []
        steps = [
            {"verb": "window", "args": {"--window": ga["hwnd"], "--full": True}},
            # focus 的 --window 传**标题片段**：脊髓统 focus 用「标题里包含 --window」收口
            # （传纯 hwnd 时置前成功但 ok 会算 false，见 脊髓统.py focus 分支）
            {"verb": "focus", "args": {"--window": ga["title"]}},
            {"verb": "click", "args": {"--x": line0[0], "--y": line0[1], "--window": ga["hwnd"],
                                       # 2026-12-12（P18 fix-2）：三次连跑时，第 2/3 次的这一步会被
                                       # click 的「同一个点 6.0s 内已点过」闸拦下（实测读数见
                                       # temp\fix2-probe-real-三次.py：步3 state=false class=gate
                                       # why='同一个点 6.0s 内已点过（最近一次 2.6s 前）'）。
                                       # 那是本测试「同一份 plan 连跑三次」造成的重复，不是 plan 的问题，
                                       # 也不是判据要覆盖的东西（重复点防护另有自己的用例）。加 --allow-repeat
                                       # 让同一份 plan 能跑三次而语义不变：仍是一次真实落点点击。
                                       "--allow-repeat": True}},
            {"verb": "type", "args": {"--text": mark, "--window": ga["hwnd"]}},
            {"verb": "verify", "args": {"--text": mark, "--window": ga["hwnd"]},
             "assert": [{"text": mark}]},
        ]
        path = _write_plan("real", steps)
        fp0 = _fingerprint(path)
        # 2026-12-12（P18 fix-2 / 复审 C1-④、m2）：真实档跑 3 次，dt 取中位数判 3.0s。
        # 理由（复审读数）：两次真实档读数 2.941s / 2.785s，一次绿说明不了下次绿；
        # 单次读数落在噪声带里时，「挑绿的那次」就是自欺。三次读数全部打印，判据按中位数。
        runs = []
        for k in (1, 2, 3):
            _rc, _text, _dt = run("%s_real" % TAG, True)
            _doc = _last_json(_text) or {}
            _res = _doc.get("results") or []
            runs.append({"k": k, "rc": _rc, "doc": _doc, "res": _res, "dt": _dt})
            print("  第 %d 次：dt=%.3fs  cmd_wall_ms=%s  elapsed_ms=%s  sum_ms=%s  unaccounted_ms=%s"
                  "  每步 ms=%s  plan_states=%r"
                  % (k, _dt, _doc.get("cmd_wall_ms"), _doc.get("elapsed_ms"), _doc.get("sum_ms"),
                     _doc.get("unaccounted_ms"), [r.get("ms") for r in _res],
                     _doc.get("plan_states")))
        med = sorted(runs, key=lambda r: r["dt"])[1]
        rc, doc, res, dt = med["rc"], med["doc"], med["res"], med["dt"]
        # 2026-12-12（P18 fix-3 / 复审 C1 / 指挥官裁定）：**中位数从此只作打印**。
        # 用户感知的那一次就是某一次（他自己按回车那一次），三次里任意一次破 3.0 都是摔了的体验；
        # 拿中位数当判据等于「三次里允许坏一次」，是判据层面的糊弄。判据改成三次逐次断言 + 最差余量。
        print("  三次 dt=%s → 中位数 %.3fs（仅供参考，不再作判据）"
              % ("/".join("%.3f" % r["dt"] for r in runs), dt))
        _worst = max(runs, key=lambda r: r["dt"])
        print("  最差一次 %.3fs（余量 %.0fms）" % (_worst["dt"], (3.0 - _worst["dt"]) * 1000))
        got = {"rc": rc, "doc": doc, "res": res, "dt": dt, "runs": runs,
               "fp_after": _fingerprint(path), "fp0": fp0,
               "ev0": got.get("ev0") or 0, "hwnd": got.get("hwnd"),
               "target_rect": got.get("target_rect") or []}
    finally:
        for p in (pa, pb):
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass
        for p in (pa, pb):
            if p is None:
                continue
            try:
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        time.sleep(0.4)
        # 收尾核对：进程还在吗？顶层窗口里还有我们的标题吗？
        # 注意：Popen 对象还握着进程句柄时 OpenProcess 仍会成功（进程对象没回收），
        # 所以先按 poll() 判一次，再把对象丢掉 gc 后用 pid 独立复核一次，两次都空才算归零。
        got["alive_after"] = [p.pid for p in (pa, pb) if p is not None and p.poll() is None]
        pa = pb = None
        try:
            del p          # 循环变量还引用着最后一个 Popen，不删句柄不关，pid 会「假存活」
        except Exception:
            pass
        import gc as _gc
        _gc.collect()
        got["alive_after"] += [x for x in pids if _pid_alive(x)]
        got["titles_after"] = _top_titles(TAG)
        try:
            if path:
                os.remove(path)
        except OSError:
            pass

    doc, res, rc = got.get("doc") or {}, got.get("res") or [], got.get("rc")
    runs = got.get("runs") or []
    sts = [r.get("state") for r in res]
    ck.ok("F1 5 步都真跑过且全 true（三次都成立）",
          bool(runs) and all(r["rc"] == 0 and [x.get("state") for x in r["res"]] == ["true"] * 5
                             for r in runs),
          '三次都 rc=0 / ["true"]*5',
          "; ".join("第%d次 rc=%s %r" % (r["k"], r["rc"], [x.get("state") for x in r["res"]])
                    for r in runs))
    # ── [Fh] 每一步都有自己的可视化框（2026-12-13 fix-3 / lead m01064，她原话：
    #    「你测试的时候出现脊髓可视化了吗…没有的话要改到全部都出现」）──────────────
    _rows = [r for r in _ev_rows_from(got.get("ev0") or 0)
             if r.get("phase") == "start"
             and int(r.get("target_hwnd") or 0) == int(got.get("hwnd") or 0)]
    _rects = [r.get("target_rect") for r in _rows]
    _wr = got.get("target_rect") or []
    # 2026-12-13 fix-3：`window_rect` 已经是 (x, y, w, h) 物理矩形，别再拿它当 (x1,y1,x2,y2)
    #   反算——那会算出负宽度（-120），把本来正确的 start 行判红。
    _std = ([int(_wr[0]), int(_wr[1]), int(_wr[2]), int(_wr[3])]
            if len(_wr) == 4 and int(_wr[2]) > 0 and int(_wr[3]) > 0 else [])
    _n_steps = sum(len(r["res"]) for r in runs)
    print("  事件流：靶窗 hwnd=%s 真实矩形(物理)=%r ；新增 start %d 条，rect=%r"
          % (got.get("hwnd"), _wr, len(_rows), _rects))
    ck.ok("Fh1 真实档每一步都在**生产**事件流里落一条 start（三次共 %d 步 → ≥%d 条）"
          % (_n_steps, _n_steps),
          bool(_n_steps) and len(_rows) >= _n_steps,
          "≥%d 条 start" % _n_steps, "实测 %d 条（hwnd=%s）" % (len(_rows), got.get("hwnd")))
    ck.ok("Fh2 每条 start 的 target_rect 非空、且就是该步靶窗的物理矩形（HUD 拿它画框）",
          bool(_std) and bool(_rects) and all(_rect_near(x, _std) for x in _rects),
          "每条 == %r" % (_std,), "%r" % (_rects,))
    # 2026-12-12（P18 fix-3 / 复审 C1）：每步毫秒拆六段打印——「时间花在哪」不用猜。
    #   pre=动词自己回执的 guard_ms（让位闸/置前闸/弹窗闸）｜verb=动作本体｜guard=plan 侧让步重试等待
    #   mark=记「我刚动过」｜judge=判据｜tail=记账收尾
    _worst2 = max(runs, key=lambda r: r["dt"])
    print("  步内分项（第 %d 次，单位 ms）：" % _worst2["k"])
    for _x in (_worst2.get("res") or []):
        _sm = _x.get("step_ms") or {}
        if _x.get("state") == "skipped":
            continue
        print("    步%s %-6s ms=%-5s  pre=%-4s verb=%-5s guard=%-4s mark=%-3s judge=%-4s tail=%-3s  tries=%s"
              % (_x.get("step"), _x.get("state"), _x.get("ms"), _sm.get("pre"), _sm.get("verb"),
                 _sm.get("guard"), _sm.get("mark"), _sm.get("judge"), _sm.get("tail"), _x.get("gate_tries")))
    _bp_keys = {"pre", "verb", "guard", "mark", "judge", "tail"}
    _bp_bad = [(r["k"], x.get("step"), sorted(set(_sm) ^ _bp_keys) if isinstance(_sm, dict) else "缺 step_ms")
               for r in runs for x in r["res"] if x.get("state") != "skipped"
               for _sm in [x.get("step_ms") or {}]
               if set(_sm) != _bp_keys or sum(_sm.values()) != (x.get("ms") or 0)]
    _gw_bad = [(r["k"], x.get("step"), (x.get("why") or "")[:60])
               for r in runs for x in r["res"] if "她在用键鼠" in str(x.get("why") or "")]
    ck.ok("F2e plan 自己的合成动作不被算成「她在用键鼠」（三次 %d 步，零次让步拒绝）"
          % sum(len(r["res"]) for r in runs),
          not _gw_bad, "[]", repr(_gw_bad[:3]))
    ck.ok("F2d 每步都有 pre/verb/guard/mark/judge/tail 六段且之和 == ms（三次 %d 步）"
          % sum(1 for r in runs for x in r["res"] if x.get("state") != "skipped"),
          not _bp_bad, "六段齐全、之和==ms", repr(_bp_bad[:4]))
    cw, rd, pl, ov = doc.get("cmd_wall_ms"), doc.get("read_ms"), doc.get("plan_ms"), doc.get("cmd_overhead_ms")
    print("  命令墙钟分项（中位数那次的回执）：cmd_wall_ms=%s（进程起手→回执，含模块顶层执行）"
          "｜read_ms=%s（读 plan）｜plan_ms=%s（读盘→循环跑完）｜cmd_overhead_ms=%s（回执组装＋收尾）"
          % (cw, rd, pl, ov))
    # 2026-12-12（P18 fix-2 / 复审 C1-②）：F2 断的是**测试侧整进程 dt**——按回车→回执，
    # 含解释器启动与模块顶层执行，跟复验员手上秒表一个口径。cmd_wall_ms 只作分项打印：
    # 它是进程内部的账，启动前那 200~400ms 不在里面，拿它当判据就是给免检区留门（复审判据1）。
    for _r in runs:
        ck.ok("F2 总耗时（按回车→回执，含解释器启动）< 3.0s（第%d次，逐次判，不看中位数）" % _r["k"],
              _r["dt"] < 3.0, "< 3.0s", "%.3fs" % _r["dt"])
    _worst2 = max(runs, key=lambda r: r["dt"])
    ck.ok("F2c 最差一次的余量 >= 250ms（机器上有别的活时也要留出缓冲区）",
          (3.0 - _worst2["dt"]) >= 0.25, ">= 0.250s",
          "最差 %.3fs，余量 %.0fms" % (_worst2["dt"], (3.0 - _worst2["dt"]) * 1000))
    # 2026-12-12（P18 fix-2 / 复审 C1-③）：启动税断言——测试侧整进程 dt 与进程内 cmd_wall_ms
    # 的差就是「解释器启动 + 平台起进程」的那一段。它必须是个有界的小数字：
    #   下界 0：dt 不可能比进程内自报还短（短了说明两个秒表对不上，读数不可信）；
    #   上界 600：三次实测 274/348/396ms → 给一倍多余量；超了就是启动被什么东西拖住，
    #   3.0s 判据里那部分不再是「稳定的税额」而是漂移，必须当场红。
    tax = [(r["dt"] * 1000 - r["doc"].get("cmd_wall_ms"))
           if isinstance(r["doc"].get("cmd_wall_ms"), int) else None for r in runs]
    ck.ok("F2b 启动税 0 <= dt*1000 - cmd_wall_ms <= 600（三次都成立）",
          all(t is not None and 0 <= t <= 600 for t in tax), "0..600ms",
          ", ".join("第%d次 %s" % (r["k"], "缺读数" if t is None else "%.0fms" % t)
                    for r, t in zip(runs, tax)))
    # 2026-12-12（P18 fix-2 / 复审 m1）：F3 拆两条，别再混成一条含糊的「sum<=elapsed 且 unaccounted<=120」。
    # ① sum_ms <= elapsed_ms 是**构造保证**（逐步下取整 + 总计上取整），只作 sanity：它红了说明
    #    ms 的记账代码写错了，不说明性能；它永远绿也不代表快。
    ck.ok("F3a sum_ms <= elapsed_ms（构造保证：逐步下取整+总计上取整，仅 sanity）",
          isinstance(doc.get("sum_ms"), int) and isinstance(doc.get("elapsed_ms"), int)
          and doc["sum_ms"] <= doc["elapsed_ms"],
          "sum<=elapsed", "sum=%r elapsed=%r" % (doc.get("sum_ms"), doc.get("elapsed_ms")))
    # ② 真正能红的是 unaccounted_ms <= 120：plan 循环墙钟里没被任何一步 sum 认领的部分。
    #    同一条判据在子进程档（SPINE_PLAN_SUBPROC=1）反向成立：每步的进程启动税落在 elapsed
    #    里、不在 sum(ms) 里，[F-t] 实测 800~950ms → 必红。actual 里直接引那次读数。
    ck.ok("F3b unaccounted_ms <= 120（实质判据；同一判据在子进程档 >600，见 F4''）",
          isinstance(doc.get("unaccounted_ms"), int) and 0 <= doc["unaccounted_ms"] <= 120,
          "0..120ms",
          "进程内 unaccounted=%r｜子进程档（同一判据）unaccounted=%r → 反向必红"
          % (doc.get("unaccounted_ms"), _TAX.get("subproc_unaccounted")))
    # 2026-12-12（P18 fix-2 / 复审 m3）：键存在性遍历断言——原来只验失败步的 failure_class，
    # 成功步/跳过步的键有没有人管过没人验。这里每条 result 都验（成功步也算），三种 state 一视同仁。
    _allx = [(r["k"], i, x) for r in runs for i, x in enumerate(r["res"])]
    ck.ok("F9a 每条 result 的 state 落在三态（true/false/unknown）+ skipped 占位之外无别的值"
          % (), all(x.get("state") in ("true", "false", "unknown", "skipped") for _k, _i, x in _allx),
          "⊆ true/false/unknown/skipped",
          repr([(k, i, x.get("state")) for k, i, x in _allx
                if x.get("state") not in ("true", "false", "unknown", "skipped")][:5]))
    # 2026-12-12（P18 fix-3 / 复审 m5）：failure_class 的规则按 state 分开断——
    #   true / skipped：None（成功与没跑都没有失败分类，不许凭空给一个类）
    #   false：必须是七类之一的非空字符串（失败必须有分类，不许空着蒙过去）
    #   unknown：None 或七类之一（「判不了」有时有类有时没有，两种都合法）
    def _fc_bad(x):
        st, fc = x.get("state"), x.get("failure_class", "缺键")
        if st in ("true", "skipped"):
            return fc is not None
        if st == "false":
            return not (isinstance(fc, str) and fc in FAILURE_CLASSES)
        return not (fc is None or (isinstance(fc, str) and fc in FAILURE_CLASSES))
    ck.ok("F9b failure_class 规则：成功/跳过=None、失败=七类之一、unknown=None 或七类之一（三次 %d 条）"
          % len(_allx), not [1 for _k, _i, x in _allx if _fc_bad(x)], "按 state 分档成立",
          repr([(k, i, x.get("state"), x.get("failure_class", "缺键"))
                for k, i, x in _allx if _fc_bad(x)][:5]))
    ck.ok("F9c 每条 result 都带 state/failure_class/expect_results 三个键",
          all(isinstance(x.get("state"), str) and "failure_class" in x and "expect_results" in x
              for _k, _i, x in _allx), "每条都齐全",
          repr([(k, i) for k, i, x in _allx
                if not (isinstance(x.get("state"), str) and "failure_class" in x
                        and "expect_results" in x)][:5]))
    # 2026-12-13（P18 fix-3 / 复审 C4-②）：plan **自己**的合成动作不许被让位闸当成
    #   「她正在用键鼠」。判据：真实档五次运行共 15 步里，紧跟在自身动作后面的那些步
    #   （第 3 步 click 之后就是第 4 步 type）不得出现「她正在用键鼠」这类拒绝——它们
    #   本该 ok；出现一次就说明自注入事件没被豁免、或被豁免得太窄。
    _refused = [(k, i + 1, x.get("failure_class"), str(x.get("why") or "")[:60])
               for k, i, x in _allx
               if "她正在用键鼠" in str(x.get("why") or "")
               or str(x.get("failure_class") or "") == "gate"]
    ck.ok("C4e 自身动作之后紧跟的那一步不得因「她正在用键鼠」被让位闸拒（三次 ×5 步）",
          not _refused, "0 条 gate 拒绝",
          "实测 %d 条：%r" % (len(_refused), _refused[:5]))
    ck.ok("F3' 回执声明 elapsed_ms 是 plan 循环墙钟（elapsed_scope）",
          doc.get("elapsed_scope") == "plan_loop_wall", "plan_loop_wall",
          repr(doc.get("elapsed_scope")))
    ck.ok("F5 回执声明 subproc=False", doc.get("subproc") is False, False, repr(doc.get("subproc")))
    ck.ok("F6 收尾：靶窗进程全部退出（进程数归零）", got.get("alive_after") == [],
          "[]", repr(got.get("alive_after")))
    ck.ok("F7 收尾：屏幕上没有本测试的顶层窗口（窗口数归零）", got.get("titles_after") == [],
          "[]", repr(got.get("titles_after")))
    ck.ok("F8 真实动作全流程 plan.json 字节/mtime 不变",
          bool(got.get("fp0")) and got.get("fp_after") == got.get("fp0"), "不变",
          "%r → %r" % (got.get("fp0") and len(got["fp0"][0]), got.get("fp_after") and len(got["fp_after"][0])))


_HELP = """测试_plan批量.py —— plan run 的批量执行与三态验收

用法：
  python 测试_plan批量.py            常规档：全绿 → 退出码 0；任一断言红 → 退出码 1
  python 测试_plan批量.py --变异     变异档（把「state 恒真」注入实现，看这套断言抓不抓得到）：
                                     抓到变异（断言变红）→ 退出码 1
                                     变异存活（仍然全绿）→ 退出码 0
  python 测试_plan批量.py --help     本帮助

退出码契约（2026-12-13 fix-mutant-exit 定：两条分支**必须是不同值**）：
  变异档 1 = 好（这套测试能红）；变异档 0 = 坏（这套测试拦不住假绿）。
  所以「变异档退出码 1」不是恒真的不变量，而是一条真判据：它绿不绿取决于注进去的变异
  有没有被抓到。也正因如此，变异档的 0 **不许**被当成「通过」用——它恰好是这条债的病灶：
  假绿在这里退 0，和真绿同一个码，谁看码谁被骗。
  机器读者（含 foreman 的单条 acceptance）请走 测试_plan两档.py：它把两档收进一个进程，
  正常档与变异档各判一次，外层恒 0/1，退出码与「变异被捕获」文案两条互相校核。
"""


def main():
    if any(a in ("--help", "-h", "/?") for a in sys.argv[1:]):
        print(_HELP)
        return 0
    mutate = "--变异" in sys.argv
    print("测试_plan批量 ｜解释器 %s ｜%s" % (PY, "变异档" if mutate else "常规档"))
    run = _run_mutated() if mutate else _run_cli
    ck = run_suite(run, real=not mutate)
    print("\n—— 合计 %d 条断言，红 %d 条 ——" % (ck.n, len(ck.fails)))
    # 2026-12-12（P18 fix-3 / 复审 C3）：回归.py:198 只认「失败 N 条」这一句（N=0 才算过），
    # 以前这里只打「合计 N 条断言，红 M 条」，于是回归把它判成「读不出计数」→ FAIL。
    # 这一行专门给回归读，上面那行留给人看；N 就是红条数，不为绿而改判据。
    print("失败 %d 条（回归.py 口径：0 = 通过；明细见上面的 [RED] 行）" % len(ck.fails))
    if mutate:
        # 2026-12-12（fix-batch1 C1）：退出码承载语义，两个方向都能证。
        #   抓到变异（断言变红）→ 1；变异存活（仍然全绿）→ 0。
        #   以前两分支都 return 1，「变异档必须退出码 1」这条不变量恒真，单条验收永远绿。
        # 2026-12-14（债 tst-plan-two-tier-cn-text-coupling）：给外层一条机器可读判据，
        # 别让验收靠抠中文文案。中文那两句留给人读，判据看这一行。
        print("MUTATE %d %s" % (1 if ck.fails else 0, "caught" if ck.fails else "survived"))
        if ck.fails:
            print("变异被捕获：%d 条断言变红（上面已列出期望/实际）—— 这套测试能红。" % len(ck.fails))
            return 1
        print("变异存活：注入了「state 恒真」，所有断言仍然绿 —— 这套测试拦不住假绿。")
        return 0
    if ck.fails:
        for name, expect, actual in ck.fails:
            print("[RED] %s ｜期望 %s ｜实际 %s" % (name, expect, actual))
        return 1
    print("全绿。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
