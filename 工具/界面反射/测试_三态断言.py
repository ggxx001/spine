# -*- coding: utf-8 -*-
"""测试_三态断言.py —— 断言.py 的不变量（2026-12-10，节点 f58cfc46）

只锁不变量，不锁文案、不锁毫秒、不锁实现细节：
  1. 观测手段失败 → unknown（不是 failed，也不是 true）
  2. 查到底得到否定 → failed，且 evidence 里带 checked=True
  3. 谓词集之外 / 结构不合法 / 条件过大 → unknown + 具体 reason
  4. passed / failed 的 unknown_reason 必须为空；unknown 必须非空
  5. not/all/any 走 Kleene 三值逻辑
  6. evaluate() 永不抛异常，结果形状恒定

用法：
    python 测试_三态断言.py                 # 全跑（含自建记事本窗口 / 自建子进程）
    python 测试_三态断言.py --logic-only     # 只跑纯逻辑（不碰屏幕、不建窗口），变异测试用
    python 测试_三态断言.py --evaluator X.py # 换一个求值器（变异副本）来跑
退出码：全过 0，有失败 1。
环境纪律：只读系统状态；窗口/进程/文件一律自建自清；不点、不打字、不碰已有窗口。
"""
import json
import os
import random
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TEMP = os.path.join(HERE, "_tmp_断言测试")
STAMP = "%06d" % random.randint(0, 999999)

PASS = 0
FAIL = 0
CASES = []


def ok(cond, why):
    global PASS, FAIL
    if cond:
        PASS += 1
        return True
    FAIL += 1
    print("    FAIL: %s" % why)
    return False


def case(name):
    CASES.append(name)
    print("[case] %s" % name)


def load_evaluator(path=None):
    """按路径导入求值器；默认导入同目录 断言.py。"""
    if path is None:
        path = os.path.join(HERE, "断言.py")
    import importlib.util
    spec = importlib.util.spec_from_file_location("断言_under_test_" + STAMP, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def shape_ok(r, why):
    """形状不变量：字段齐、outcome 合法、unknown_reason/unknown_detail 与 outcome 一致。"""
    fields = ("contract", "predicate", "outcome", "evidence", "unknown_reason",
              "unknown_detail", "why", "ms")
    missing = [f for f in fields if f not in r]
    good = ok(not missing, "%s：结果缺字段 %r" % (why, missing))
    good &= ok(r.get("outcome") in ("passed", "failed", "unknown"),
               "%s：outcome 非法 %r" % (why, r.get("outcome")))
    good &= ok(isinstance(r.get("evidence"), dict), "%s：evidence 不是 dict" % why)
    if r.get("outcome") == "unknown":
        good &= ok(bool(r.get("unknown_reason")), "%s：unknown 却没给 reason" % why)
        good &= ok(bool(r.get("unknown_detail")), "%s：unknown 却没给具体 detail" % why)
    else:
        good &= ok(r.get("unknown_reason") == "", "%s：%s 却带了 reason %r"
                   % (why, r.get("outcome"), r.get("unknown_reason")))
        good &= ok(r.get("unknown_detail") == "", "%s：%s 却带了 detail %r"
                   % (why, r.get("outcome"), r.get("unknown_detail")))
    good &= ok(isinstance(r.get("why"), str) and r.get("why").strip() != "",
               "%s：why 为空" % why)
    return good


# ───────────────────────── 纯逻辑：结构不合法一律 unknown ─────────────────────────

def test_structure(E):
    case("结构不合法 → unknown（不静默 true）")
    bad = [
        ("空字典", {}),
        ("多键", {"file_exists": {"path": HERE}, "process_alive": {"pid": os.getpid()}}),
        ("未知谓词", {"window_title_contains": {"x": 1}}),
        ("list 当条件", [{"file_exists": {"path": HERE}}]),
        ("字符串当条件", "file_exists"),
        ("None 当条件", None),
        ("整数当条件", 7),
        ("all 空", {"all": []}),
        ("any 空", {"any": []}),
        ("all 成员非对象", {"all": [{"file_exists": {"path": HERE}}, 5]}),
        ("any 成员非对象", {"any": [None]}),
        ("not 里非对象", {"not": "x"}),
        ("file_exists 参数非 dict", {"file_exists": "C:\\Windows"}),
        ("file_exists 缺 path", {"file_exists": {}}),
        ("file_exists min_bytes 负", {"file_exists": {"path": HERE, "min_bytes": -1}}),
        ("file_exists min_bytes 非整", {"file_exists": {"path": HERE, "min_bytes": "9"}}),
        ("file_exists min_bytes 布尔", {"file_exists": {"path": HERE, "min_bytes": True}}),
        ("process_alive 缺参", {"process_alive": {}}),
        ("process_alive pid 非正", {"process_alive": {"pid": 0}}),
        ("process_alive pid 与 name 同给", {"process_alive": {"pid": 1, "name": "x.exe"}}),
        ("process_alive 参数非 dict", {"process_alive": [1]}),
        ("window_text 缺 window", {"window_text": {"text": "x"}}),
        ("window_text 缺 text", {"window_text": {"window": "x"}}),
        ("window_text 空 text", {"window_text": {"window": "x", "text": ""}}),
        ("window_text 参数非 dict", {"window_text": 3}),
    ]
    for name, cond in bad:
        try:
            r = E.evaluate(cond)
        except Exception as e:                                  # 永不抛异常
            ok(False, "%s：evaluate 抛了 %s:%s" % (name, e.__class__.__name__, e))
            continue
        good = shape_ok(r, name)
        ok(r.get("outcome") == "unknown", "%s：期望 unknown，实际 %r" % (name, r.get("outcome")))

    case("条件树过大 → unknown(unsupported_predicate / condition_too_large)")
    big = {"all": [{"file_exists": {"path": HERE}}] * 400}
    r = E.evaluate(big)
    ok(r.get("outcome") == "unknown", "400 成员 all 期望 unknown，实际 %r" % r.get("outcome"))
    ok(r.get("unknown_reason") == "unsupported_predicate",
       "期望 reason=unsupported_predicate，实际 %r" % r.get("unknown_reason"))
    ok(str(r.get("unknown_detail")).startswith("condition_too_large"),
       "期望 detail 以 condition_too_large 开头，实际 %r" % r.get("unknown_detail"))

    case("unknown_reason 必须是稳定码（白名单）；结构性拒绝统一 unsupported_predicate")
    codes = {"unsupported_predicate", "window_enum_failed", "text_unreadable",
             "path_query_failed", "size_unknown_for_directory", "process_enum_failed",
             "evaluator_error"}
    seen = set()
    for name, cond in bad:
        r = E.evaluate(cond)
        seen.add(r.get("unknown_reason"))
        ok(r.get("unknown_reason") == "unsupported_predicate",
           "%s：结构性问题应统一 reason=unsupported_predicate，实际 %r"
           % (name, r.get("unknown_reason")))
    bad_codes = [c for c in seen if c not in codes]
    ok(not bad_codes, "出现了白名单外的 reason：%r" % bad_codes)

    case("unknown_detail 必须是具体细分码，不许笼统")
    vague = {"", "unknown", "error", "failed"}
    for name, cond in bad:
        d = E.evaluate(cond).get("unknown_detail")
        ok(bool(d) and d not in vague, "%s：detail 太笼统 %r" % (name, d))


# ───────────────────────── 纯逻辑：Kleene 三值表 ─────────────────────────

def test_kleene(E):
    T = {"file_exists": {"path": HERE}}                      # 恒 passed
    F = {"file_exists": {"path": os.path.join(TEMP, "绝不存在_" + STAMP + ".txt")}}
    U = {"file_exists": {}}                                   # 结构不合法 → unknown

    case("not：passed→failed，failed→passed，unknown→unknown 且透传 reason")
    ok(E.evaluate({"not": T})["outcome"] == "failed", "not(passed) 应为 failed")
    ok(E.evaluate({"not": F})["outcome"] == "passed", "not(failed) 应为 passed")
    r = E.evaluate({"not": U})
    ok(r["outcome"] == "unknown", "not(unknown) 应为 unknown")
    ok(r["unknown_reason"] == E.evaluate(U)["unknown_reason"],
       "not 应透传内层 reason，实际 %r" % r["unknown_reason"])

    case("all：四格真值表")
    ok(E.evaluate({"all": [T, T]})["outcome"] == "passed", "T∧T 应 passed")
    ok(E.evaluate({"all": [T, F]})["outcome"] == "failed", "T∧F 应 failed")
    ok(E.evaluate({"all": [F, U]})["outcome"] == "failed", "F∧U 应 failed（否定优先）")
    ok(E.evaluate({"all": [T, U]})["outcome"] == "unknown", "T∧U 应 unknown")

    case("any：四格真值表")
    ok(E.evaluate({"any": [F, T]})["outcome"] == "passed", "F∨T 应 passed")
    ok(E.evaluate({"any": [F, F]})["outcome"] == "failed", "F∨F 应 failed")
    ok(E.evaluate({"any": [F, U]})["outcome"] == "unknown", "F∨U 应 unknown")
    ok(E.evaluate({"any": [T, U]})["outcome"] == "passed", "T∨U 应 passed（肯定优先）")

    case("单成员 dict 等价于 list")
    ok(E.evaluate({"all": T})["outcome"] == "passed", "all 给单 dict 应等价 [dict]")
    ok(E.evaluate({"any": T})["outcome"] == "passed", "any 给单 dict 应等价 [dict]")

    case("嵌套：not(any(...)) 三态")
    ok(E.evaluate({"not": {"any": [F, F]}})["outcome"] == "passed", "not(F∨F) 应 passed")
    ok(E.evaluate({"not": {"all": [T, U]}})["outcome"] == "unknown", "not(T∧U) 应 unknown")


# ───────────────────────── 真机：文件 ─────────────────────────

def test_file(E):
    case("file_exists：存在/不存在/大小下限/目录/上级不是目录")
    p = os.path.join(TEMP, "有内容_" + STAMP + ".txt")
    with open(p, "wb") as f:
        f.write(b"x" * 64)

    r = E.evaluate({"file_exists": {"path": p}})
    ok(r["outcome"] == "passed", "存在应为 passed，实际 %r" % r["outcome"])
    ok(r["evidence"].get("size") == 64, "evidence.size 应为 64，实际 %r" % r["evidence"].get("size"))

    r = E.evaluate({"file_exists": {"path": p, "min_bytes": 64}})
    ok(r["outcome"] == "passed", "min_bytes=实际大小 应 passed")

    r = E.evaluate({"file_exists": {"path": p, "min_bytes": 65}})
    ok(r["outcome"] == "failed", "min_bytes 大于实际 应 failed")
    ok(r["evidence"].get("exists") is True, "failed 时 evidence.exists 应为 True（文件确实在）")

    miss = os.path.join(TEMP, "没有_" + STAMP + ".txt")
    r = E.evaluate({"file_exists": {"path": miss}})
    ok(r["outcome"] == "failed", "不存在应 failed，实际 %r" % r["outcome"])
    ok(r["evidence"].get("checked") is True, "不存在时 evidence.checked 必须为 True（表示查过了）")

    r = E.evaluate({"file_exists": {"path": TEMP, "min_bytes": 1}})
    ok(r["outcome"] == "unknown", "目录给 min_bytes 应 unknown，实际 %r" % r["outcome"])
    ok(r["unknown_reason"] == "size_unknown_for_directory",
       "期望 size_unknown_for_directory，实际 %r" % r["unknown_reason"])

    r = E.evaluate({"file_exists": {"path": os.path.join(p, "子", "x.txt")}})
    ok(r["outcome"] == "failed", "上级不是目录应 failed，实际 %r" % r["outcome"])


# ───────────────────────── 真机：进程 ─────────────────────────

def test_process(E):
    case("process_alive：自建子进程活着/杀掉后/按名字/死 pid")
    code = "import time\nprint('ready', flush=True)\ntime.sleep(60)"
    pr = subprocess.Popen([sys.executable, "-c", code],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        pr.stdout.readline()
        r = E.evaluate({"process_alive": {"pid": pr.pid}})
        ok(r["outcome"] == "passed", "自建子进程应 passed，实际 %r" % r["outcome"])

        r = E.evaluate({"process_alive": {"name": "python.exe"}})
        ok(r["outcome"] == "passed", "按名字 python.exe 应 passed，实际 %r" % r["outcome"])

        r = E.evaluate({"process_alive": {"name": "PYTHON.EXE"}})
        ok(r["outcome"] == "passed", "按名字应忽略大小写")

        r = E.evaluate({"process_alive": {"name": "python"}})
        ok(r["outcome"] == "passed", "按名字应容忍省略 .exe")

        r = E.evaluate({"process_alive": {"pid": 999999}})
        ok(r["outcome"] == "failed", "死 pid 应 failed，实际 %r" % r["outcome"])
        ok(r["evidence"].get("checked") is True, "死 pid 时 evidence.checked 必须为 True")

        r = E.evaluate({"process_alive": {"name": "嘎嘎没有这个进程"}})
        ok(r["outcome"] == "failed", "不存在的进程名应 failed，实际 %r" % r["outcome"])

        pid = pr.pid
        pr.kill()
        pr.wait(timeout=15)
        time.sleep(0.3)
        r = E.evaluate({"process_alive": {"pid": pid}})
        ok(r["outcome"] == "failed", "杀掉的 pid 应 failed，实际 %r" % r["outcome"])
    finally:
        try:
            if pr.poll() is None:
                pr.kill()
                pr.wait(timeout=10)
        except Exception:
            pass


# ───────────────────────── 真机：窗口 ─────────────────────────

def _wait_window(E, sub, timeout=15.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        wins, err = E.enum_windows(sub)
        if wins:
            return wins
        time.sleep(0.3)
    return []


def _hwnd_pid(hwnd):
    """窗口句柄 → 进程 pid（Win11 的 notepad 可能是启动器派生，别只 kill 启动器）。"""
    import ctypes
    pid = ctypes.c_ulong(0)
    try:
        ctypes.windll.user32.GetWindowThreadProcessId(
            ctypes.c_void_p(int(hwnd)), ctypes.byref(pid))
    except Exception:
        return 0
    return int(pid.value)


def _close_windows(E, sub, timeout=12.0):
    """把标题含 sub 的窗口连同进程树关掉，并等到窗口真的消失。返回是否关干净。"""
    wins, _ = E.enum_windows(sub)
    for pid in {_hwnd_pid(w["hwnd"]) for w in (wins or [])}:
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        wins, _ = E.enum_windows(sub)
        if not wins:
            return True
        time.sleep(0.3)
    return False


def test_window(E):
    case("window_text：自建记事本窗口（标题命中/正文命中/正文没有/无此窗口）")
    token = "脊髓探针" + STAMP
    body = "正文片段_" + STAMP
    path = os.path.join(TEMP, token + ".txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body + "\n")

    np = subprocess.Popen(["notepad.exe", path])
    try:
        wins = _wait_window(E, token)
        if not ok(bool(wins), "记事本窗口没起来（标题含 %s）" % token):
            return
        ok(all(token in w["title"] for w in wins), "枚举结果里混进了别人的窗口：%r"
           % [w["title"] for w in wins])

        r = E.evaluate({"window_text": {"window": token, "text": token}})
        ok(r["outcome"] == "passed", "标题命中应 passed，实际 %r（reason=%r）"
           % (r["outcome"], r["unknown_reason"]))
        ok(r["evidence"].get("source") == "title", "标题命中 evidence.source 应为 title")

        r = E.evaluate({"window_text": {"window": token, "text": body}})
        ok(r["outcome"] == "passed", "正文命中应 passed，实际 %r（reason=%r）"
           % (r["outcome"], r["unknown_reason"]))
        ok(r["evidence"].get("source") == "uia", "正文命中 evidence.source 应为 uia")
        ok(body in (r["evidence"].get("snippet") or ""),
           "evidence.snippet 里应能看到命中的片段")

        r = E.evaluate({"window_text": {"window": token, "text": "绝对没有这个片段" + STAMP}})
        ok(r["outcome"] == "failed", "正文没有该片段应 failed，实际 %r（reason=%r）"
           % (r["outcome"], r["unknown_reason"]))
        ok(bool(r["evidence"].get("windows")), "failed 时应给 evidence.windows（凭哪些窗口判的）")

        r = E.evaluate({"window_text": {"window": "没有这个标题" + STAMP, "text": token}})
        ok(r["outcome"] == "failed", "无此窗口应 failed，实际 %r" % r["outcome"])
        ok(r["evidence"].get("checked") is True, "无此窗口时 evidence.checked 必须为 True")
        ok(r["evidence"].get("matched_windows") == 0, "无此窗口时 matched_windows 应为 0")
    finally:
        np.poll()
        gone = _close_windows(E, token)
        try:
            if np.poll() is None:
                np.kill()
                np.wait(timeout=10)
        except Exception:
            pass
        ok(gone, "自建记事本窗口没关干净（标题含 %s）——环境纪律：必须自关" % token)

    case("window_text：关掉窗口后判 failed（清理后判据仍成立）")
    time.sleep(0.4)
    r = E.evaluate({"window_text": {"window": token, "text": body}})
    ok(r["outcome"] == "failed", "窗口关掉后应 failed，实际 %r" % r["outcome"])


# ───────────────────────── 主流程 ─────────────────────────

def main(argv):
    logic_only = "--logic-only" in argv
    ev_path = None
    if "--evaluator" in argv:
        ev_path = argv[argv.index("--evaluator") + 1]
    E = load_evaluator(ev_path)
    print("求值器：%s" % (ev_path or os.path.join(HERE, "断言.py")))
    print("契约：%s" % getattr(E, "CONTRACT", "?"))
    print("谓词：%s" % (getattr(E, "PREDICATES", "?"),))
    ok(getattr(E, "CONTRACT", None) == "spine-assert/1", "契约名应为 spine-assert/1")
    ok(tuple(getattr(E, "PREDICATES", ())) ==
       ("window_text", "file_exists", "process_alive", "not", "all", "any"),
       "谓词集与契约文档不一致：%r" % (getattr(E, "PREDICATES", None),))

    if os.path.isdir(TEMP):
        shutil.rmtree(TEMP, ignore_errors=True)
    os.makedirs(TEMP, exist_ok=True)

    t0 = time.time()
    try:
        test_structure(E)
        test_kleene(E)
        test_file(E)
        if not logic_only:
            test_process(E)
            test_window(E)
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)

    n = PASS + FAIL
    dur = time.time() - t0
    tail = {"pass": FAIL == 0, "pass_n": PASS, "fail_n": FAIL,
            "cases": len(CASES), "checks": n, "sec": round(dur, 2),
            "logic_only": logic_only}
    print("\n%s  checks=%d pass=%d fail=%d cases=%d %.2fs"
          % ("PASS" if FAIL == 0 else "FAIL", n, PASS, FAIL, len(CASES), dur))
    print(json.dumps(tail, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
