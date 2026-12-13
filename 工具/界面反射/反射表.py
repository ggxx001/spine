# -*- coding: utf-8 -*-
"""反射表：事件（可见顶层窗口标题匹配）→ 动作（经 脊髓统.py ops 执行）。

不经 LLM、不经自然语言，常驻按条件触发。
- 事件 = 存在一个可见顶层窗口，其标题命中规则 when.window_regex
        （EnumWindows + IsWindowVisible + 非自己进程）
- 动作 = do:[{verb, args}] 经 脊髓统.py ops 执行（不自己写鼠标代码）
- 命中前闸门：冷却/每小时上限/STOP 文件/让位闸(idle)/归属锁(--owner reflex)
  任何一条不过就记日志、不执行
- 日志 = 反射日志.jsonl；递归去重 = id+窗口(hwnd) → 记 skipped:recursive
- SPINE_REFLEX=0 关闭常驻

用法：
  python 反射表.py list
  python 反射表.py test --id <规则id>
  python 反射表.py run --once
  python 反射表.py run --seconds 60
  python 反射表.py run                 # 常驻，Ctrl+C 停
  python 反射表.py run --rules <path>  # 用别的规则文件（测试用）
"""
import os
import re
import sys
import json
import time
import ctypes
import tempfile
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
if not os.path.exists(PY):
    PY = sys.executable
RULES_FILE = os.path.join(HERE, "反射表.json")
LOG_FILE = os.path.join(HERE, "反射日志.jsonl")
STOP_FILE = os.path.join(HERE, "STOP")
SPINE_PY = os.path.join(HERE, "脊髓统.py")
# 2026-12-13：归属表的唯一实现（跨进程锁 + 原子替换 + 三态）。这里只读、只判，不 claim。
if HERE not in sys.path:
    sys.path.insert(0, HERE)          # 被别处 import（cwd 不在本目录）时也能找到 归属.py
import 归属 as _OWN  # noqa: E402

OWNER_FILE = _OWN.OWNER_FILE

DEFAULT_POLL_S = 2.0
DEFAULT_IDLE_GE_S = 4.0
DEFAULT_OWNER = "reflex"
DEFAULT_OWNER_TTL = _OWN.TTL_DEFAULT_S   # 120s，唯一定义在 归属.TTL_DEFAULT_S
OWNER_MOVING = ("click", "rclick", "dbl", "drag", "hover", "move", "scroll", "key", "type")
CREATE_NO_WINDOW = 0x08000000
_SELF_PID = os.getpid()


# ============ 基础工具 ============

def _ts():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _log(rec):
    """追加一条 JSON 行到 反射日志.jsonl。字段见 交接\脊髓-反射表-20261127.md。"""
    rec.setdefault("ts", _ts())
    rec.setdefault("epoch", round(time.time(), 3))
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:
        print("[reflect] 写日志失败: %s" % e, file=sys.stderr)


def load_rules(path=None):
    """读规则文件，返回 (meta, rules)。"""
    p = path or RULES_FILE
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    meta = data.get("meta") or {}
    rules = data.get("rules") or []
    return meta, rules


def _visible_windows():
    """所有可见、有标题、标题 strip 后非空的顶层窗口 [(hwnd:int, title:str)]，排除自己进程。

    2026-12-13 core-window-enum-clones：枚举收口到 `窗口表.列举`。这里的两条
    私有判据（strip 非空、排除 _SELF_PID）作为**显式过滤**传给窗口表，不再自带回调。
    """
    import 窗口表
    return [(int(w["hwnd"]), w["title"].strip())
            for w in 窗口表.列举(过滤=[{"visible": True, "title": True},
                                     {"strip_title": True},
                                     {"pid_not": _SELF_PID}],
                             排序="z")]


def _idle_sec():
    """GetLastInputInfo 空闲秒数；读不到返回 None。"""
    try:
        class LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        li = LII()
        li.cbSize = ctypes.sizeof(LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        tick = ctypes.windll.kernel32.GetTickCount()
        return max(0.0, (tick - li.dwTime) / 1000.0)
    except Exception:
        return None


def _stop_active():
    return os.path.exists(STOP_FILE)


def _owner_conflict(hwnd, owner):
    """读 脊髓归属.json：前台 hwnd 被「别的存活 owner」占着 → 返回冲突 dict；否则 None。
    只读、只判，不写、不 claim（claim 交给 脊髓统 ops / 反射服务）。

    2026-12-13 修 core-owner-table-two-impls：这里是同一张表的**第三份直读**（自己算 TTL）。
    现在统一走 归属.peek（唯一实现：TTL 与死条目口径只在那定义一次）。读不出=不拦（返回 None），
    与改前「宁放行不崩」一致，但不再是这里自己解析 JSON。"""
    if not hwnd:
        return None
    try:
        e, _st = _OWN.peek(hwnd, owner=owner, file=OWNER_FILE)
        if not e:
            return None
        remain = max(0, int(float(e.get("ttl") or DEFAULT_OWNER_TTL)
                            - (time.time() - float(e.get("at") or 0))))
        return {"owner": str(e.get("owner")), "remaining_s": remain, "hwnd": hwnd}
    except Exception:
        return None


def _build_ops(do_list):
    """[{verb, args}] -> [{do:verb, **args}]（ops 动词要的形状）。"""
    ops = []
    for item in do_list or []:
        verb = str(item.get("verb") or item.get("do") or "").strip()
        if not verb:
            continue
        args = item.get("args")
        op = {"do": verb}
        if isinstance(args, dict):
            for k, v in args.items():
                if v is not None and v is not False:
                    op[k] = v
        ops.append(op)
    return ops


def execute_ops(ops, owner):
    """经 脊髓统.py ops 执行（子进程，SPINE_OWNER=owner，归属锁由 脊髓统 把关）。
    返回解析后的 ops 回执 dict；失败返回 {"ok": False, "error": ...}。"""
    if not ops:
        return {"ok": True, "n": 0, "ok_n": 0, "total_ms": 0, "steps": [], "note": "empty-do"}
    fd, tmp = tempfile.mkstemp(prefix="reflect-ops-", suffix=".json", dir=HERE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(ops, f, ensure_ascii=False)
        env = dict(os.environ)
        env["SPINE_OWNER"] = str(owner)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        p = subprocess.run(
            [PY, SPINE_PY, "ops", "--ops-file", tmp],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=180, creationflags=CREATE_NO_WINDOW, env=env, cwd=HERE,
        )
        out = (p.stdout or "").strip()
        res = None
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    res = json.loads(line)
                    break
                except Exception:
                    continue
        if res is None:
            res = {"ok": (p.returncode == 0), "rc": p.returncode,
                   "raw": out[-1500:], "proc_rc": p.returncode}
        elif "proc_rc" not in res:
            res["proc_rc"] = p.returncode
        return res
    except Exception as e:
        return {"ok": False, "error": str(e)[:200], "proc_rc": None}
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _find_element(name, window):
    """elem_name 条件：窗口里找得到这个元素才命中。读操作，走 脊髓统.py find。"""
    try:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        argv = [PY, SPINE_PY, "find", "--name", str(name)]
        if window:
            argv += ["--window", str(window)]
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, creationflags=CREATE_NO_WINDOW,
                           env=env, cwd=HERE)
        return p.returncode == 0
    except Exception:
        return False


def _has_owner_busy(res):
    """ops 回执里有没有「锁被占」这一类（归属锁 + 脊髓锁 + 运行锁）。

    2026-12-13（core-lock-blocked-receipt-clones）：以前只认 `rc==7 或 code==owner_busy`，
    而 rc 7 同时也是**提权闸**的退出码 —— 一次「她没授权」会被记成「窗口被别人占着」，
    反过来脊髓锁被占（rc 6）又被记成普通 error。现在：新回执带 kind，**有 kind 就只按 kind 判**；
    只有老回执（没 kind）才退回 rc 6/7 与 code 这两种旧迹象。
    """
    for st in res.get("steps") or []:
        r = st.get("result")
        if isinstance(r, dict) and r.get("kind"):
            if r.get("kind") == "lock_blocked":
                return True
            continue                      # 带 kind 的闸门拒不是锁类：各归各
        if st.get("rc") in (6, 7):
            return True
        if isinstance(r, dict) and r.get("code") == "owner_busy":
            return True
    return False


def _owner_busy_detail(res):
    """谁占着 + 等多久：新回执读 holder/retry_after_ms，老回执读 owner/remaining_s。"""
    for st in res.get("steps") or []:
        r = st.get("result")
        if isinstance(r, dict) and (r.get("code") == "owner_busy"
                                    or r.get("kind") == "lock_blocked"):
            return {"step": st.get("i"), "owner": r.get("owner") or r.get("holder"),
                    "remaining_s": r.get("remaining_s"),
                    "retry_after_ms": r.get("retry_after_ms"), "why": r.get("why")}
    return None


# ============ 运行时状态 ============

class RuleState:
    __slots__ = ("fired_hwnds", "last_hit_ts", "hit_times")

    def __init__(self):
        self.fired_hwnds = set()   # 已触发过的窗口 hwnd（id+窗口去重）
        self.last_hit_ts = 0.0
        self.hit_times = []        # 命中时间（算 max_per_hour）

    def recent_hits(self, now, window_s=3600.0):
        return [t for t in self.hit_times if now - t < window_s]


def _new_counters():
    return {"hit": 0, "skipped": 0, "error": 0, "disabled": 0,
            "recursive": 0, "cooldown": 0, "rate_limit": 0, "stop": 0,
            "idle": 0, "owner_busy": 0, "min_gap": 0, "elem": 0}


# ============ 单轮扫描 ============

def tick(meta, rules, states, counters, dry=False):
    """扫一轮：匹配可见窗口 → 过闸门 → 执行。"""
    now = time.time()
    idle = _idle_sec()
    stop = _stop_active()
    idle_ge = float(meta.get("idle_ge_s", DEFAULT_IDLE_GE_S))
    wins = _visible_windows()

    for rule in rules:
        if not rule.get("enabled", True):
            counters["disabled"] += 1
            continue
        rid = str(rule.get("id") or "")
        when = rule.get("when") or {}
        pattern = str(when.get("window_regex") or "")
        if not pattern:
            continue
        try:
            rx = re.compile(pattern)
        except re.error as e:
            counters["error"] += 1
            _log({"event": "error", "rule": rid, "reason": "bad_regex",
                  "window_regex": pattern, "error": str(e)[:120]})
            continue

        matched = [(h, t) for h, t in wins if t and rx.search(t)]
        st = states.setdefault(rid, RuleState())
        # 只保留「此刻还匹配」的已触发窗口；窗口消失就忘掉，可再次触发
        st.fired_hwnds &= {h for h, _t in matched}

        for hwnd, title in matched:
            # min_gap_s（两次命中之间的最短间隔）
            mg = float(when.get("min_gap_s") or 0)
            if mg and st.last_hit_ts and (now - st.last_hit_ts) < mg:
                counters["skipped"] += 1
                counters["min_gap"] += 1
                _log({"event": "skipped", "rule": rid, "reason": "min_gap",
                      "window": title, "hwnd": hwnd, "min_gap_s": mg,
                      "since_last_hit_s": round(now - st.last_hit_ts, 2)})
                continue

            # cooldown_s（命中后冷却）
            cd = float(rule.get("cooldown_s") or 0)
            if cd and st.last_hit_ts and (now - st.last_hit_ts) < cd:
                counters["skipped"] += 1
                counters["cooldown"] += 1
                _log({"event": "skipped", "rule": rid, "reason": "cooldown",
                      "window": title, "hwnd": hwnd, "cooldown_s": cd,
                      "since_last_hit_s": round(now - st.last_hit_ts, 2)})
                continue

            # max_per_hour（滚动小时上限）
            mph = int(rule.get("max_per_hour") or 0)
            if mph:
                n_recent = len(st.recent_hits(now, 3600.0))
                if n_recent >= mph:
                    counters["skipped"] += 1
                    counters["rate_limit"] += 1
                    _log({"event": "skipped", "rule": rid, "reason": "rate_limit",
                          "window": title, "hwnd": hwnd, "max_per_hour": mph,
                          "hits_last_hour": n_recent})
                    continue

            # 递归去重（id+窗口）：这个窗口已经触发过本规则且窗口还在 → 跳过
            if hwnd in st.fired_hwnds:
                counters["skipped"] += 1
                counters["recursive"] += 1
                _log({"event": "skipped", "rule": rid, "reason": "recursive",
                      "window": title, "hwnd": hwnd})
                continue

            # elem_name（给了就再找一次元素，找不到不算命中）
            elem = when.get("elem_name")
            if elem:
                if not _find_element(elem, title):
                    counters["skipped"] += 1
                    counters["elem"] += 1
                    _log({"event": "skipped", "rule": rid, "reason": "elem_not_found",
                          "window": title, "hwnd": hwnd, "elem_name": elem})
                    continue

            # 闸门 1：STOP 文件
            if stop:
                counters["skipped"] += 1
                counters["stop"] += 1
                _log({"event": "skipped", "rule": rid, "reason": "stop",
                      "window": title, "hwnd": hwnd,
                      "why": "STOP 文件存在（她急停），不执行"})
                continue

            # 闸门 2：让位闸
            if rule.get("require_gate", True):
                if idle is None:
                    counters["skipped"] += 1
                    counters["idle"] += 1
                    _log({"event": "skipped", "rule": rid, "reason": "idle",
                          "window": title, "hwnd": hwnd, "idle_s": None,
                          "why": "读不到空闲秒数（GetLastInputInfo 失败），保守不执行"})
                    continue
                if idle < idle_ge:
                    counters["skipped"] += 1
                    counters["idle"] += 1
                    _log({"event": "skipped", "rule": rid, "reason": "idle",
                          "window": title, "hwnd": hwnd, "idle_s": round(idle, 2),
                          "idle_ge_s": idle_ge,
                          "why": "她正在输入（空闲 %.1fs < %.1fs），让位闸拦下" % (idle, idle_ge)})
                    continue

            # 闸门 3：归属锁（引擎预检；执行时 脊髓统 还会再把关）
            owner = str(rule.get("owner") or meta.get("owner_default") or DEFAULT_OWNER)
            conflict = _owner_conflict(hwnd, owner)
            if conflict:
                counters["skipped"] += 1
                counters["owner_busy"] += 1
                _log({"event": "skipped", "rule": rid, "reason": "owner_busy",
                      "window": title, "hwnd": hwnd, "owner": owner,
                      "held_by": conflict["owner"],
                      "remaining_s": conflict["remaining_s"],
                      "why": "窗口被 %s 占用（剩 %ds），归属锁拦下" % (conflict["owner"], conflict["remaining_s"])})
                continue

            # 执行
            ops = _build_ops(rule.get("do") or [])
            if dry:
                counters["hit"] += 1
                st.fired_hwnds.add(hwnd)
                st.last_hit_ts = now
                st.hit_times.append(now)
                _log({"event": "hit", "rule": rid, "reason": "dry", "window": title,
                      "hwnd": hwnd, "owner": owner, "ops": ops})
                continue

            res = execute_ops(ops, owner)
            if not isinstance(res, dict):
                counters["error"] += 1
                _log({"event": "error", "rule": rid, "reason": "execute_failed",
                      "window": title, "hwnd": hwnd, "error": "ops 无回执"})
                continue

            if _has_owner_busy(res):
                counters["skipped"] += 1
                counters["owner_busy"] += 1
                d = _owner_busy_detail(res) or {}
                _log({"event": "skipped", "rule": rid, "reason": "owner_busy",
                      "window": title, "hwnd": hwnd, "owner": owner,
                      "held_by": d.get("owner"), "remaining_s": d.get("remaining_s"),
                      "why": d.get("why") or "归属锁拦下"})
                continue

            if res.get("ok"):
                st.fired_hwnds.add(hwnd)
                st.last_hit_ts = now
                st.hit_times.append(now)
                counters["hit"] += 1
                _log({"event": "hit", "rule": rid, "window": title, "hwnd": hwnd,
                      "owner": owner, "ok": True, "rc": 0, "ms": res.get("total_ms"),
                      "n": res.get("n"), "ok_n": res.get("ok_n")})
            else:
                counters["error"] += 1
                _log({"event": "error", "rule": rid, "reason": "ops_failed",
                      "window": title, "hwnd": hwnd, "ok": False,
                      "rc": res.get("proc_rc"), "n": res.get("n"),
                      "detail": res.get("raw") or res.get("error") or res.get("steps")})


# ============ CLI ============

def _print_summary(counters):
    print("反射表 run 完成：")
    print("  hit: %d" % counters["hit"])
    print("  skipped: %d (recursive=%d, cooldown=%d, rate_limit=%d, stop=%d, "
          "idle=%d, owner_busy=%d, min_gap=%d, elem=%d)"
          % (counters["skipped"], counters["recursive"], counters["cooldown"],
             counters["rate_limit"], counters["stop"], counters["idle"],
             counters["owner_busy"], counters["min_gap"], counters["elem"]))
    print("  error: %d" % counters["error"])
    print("  disabled: %d" % counters["disabled"])


def cmd_list(rules):
    if not rules:
        print("（空规则表）")
        return
    for r in rules:
        when = r.get("when") or {}
        print("- %s  %s  regex=%r  do=%s  cooldown=%ss  max/h=%s  gate=%s  owner=%s"
              % (r.get("id"), "ON" if r.get("enabled", True) else "OFF",
                 when.get("window_regex"), json.dumps(r.get("do"), ensure_ascii=False),
                 r.get("cooldown_s") or 0, r.get("max_per_hour") or 0,
                 r.get("require_gate", True), r.get("owner", "")))


def cmd_test(meta, rules, rule_id):
    rule = None
    for r in rules:
        if str(r.get("id")) == rule_id:
            rule = r
            break
    if rule is None:
        print("找不到规则 %s" % rule_id)
        return 2
    when = rule.get("when") or {}
    print("规则: %s  (%s)" % (rule.get("id"), "启用" if rule.get("enabled", True) else "停用"))
    print("  when: %s" % json.dumps(when, ensure_ascii=False))
    print("  do: %s" % json.dumps(rule.get("do"), ensure_ascii=False))
    print("  cooldown_s=%s  max_per_hour=%s  require_gate=%s  owner=%s"
          % (rule.get("cooldown_s") or 0, rule.get("max_per_hour") or 0,
             rule.get("require_gate", True), rule.get("owner", "")))

    pattern = str(when.get("window_regex") or "")
    wins = _visible_windows()
    matched = [(h, t) for h, t in wins if re.search(pattern, t)] if pattern else []
    print("当前可见匹配窗口:")
    if not matched:
        print("  （无）")
    for h, t in matched:
        print("  [hwnd=%d] %s" % (h, t))

    idle = _idle_sec()
    idle_ge = float(meta.get("idle_ge_s", DEFAULT_IDLE_GE_S))
    owner = str(rule.get("owner") or meta.get("owner_default") or DEFAULT_OWNER)
    print("闸门:")
    print("  STOP: %s" % ("存在（拦）" if _stop_active() else "无（过）"))
    print("  让位闸: 空闲 %s（%s）"
          % (("无数据" if idle is None else "%.1fs" % idle),
             "过" if (idle is not None and idle >= idle_ge) else "拦（<%.1fs）" % idle_ge))
    if matched:
        c = _owner_conflict(matched[0][0], owner)
        print("  归属锁: %s" % ("被 %s 占用（拦）" % c["owner"] if c else "无人占用（过）"))
    print("若命中将执行的 ops:")
    print("  " + json.dumps(_build_ops(rule.get("do") or []), ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(prog="反射表.py", description="事件→动作反射表（无模型、无条件触发）")
    ap.add_argument("cmd", choices=["run", "list", "test"])
    ap.add_argument("--once", action="store_true", help="只扫一轮")
    ap.add_argument("--seconds", type=float, default=None, help="常驻跑多少秒")
    ap.add_argument("--id", help="test 用的规则 id")
    ap.add_argument("--rules", default=None, help="规则文件路径（默认 反射表.json）")
    ap.add_argument("--dry", action="store_true", help="只记 hit 不真执行（调试）")
    args = ap.parse_args()

    if os.environ.get("SPINE_REFLEX") == "0":
        _log({"event": "disabled", "reason": "SPINE_REFLEX=0"})
        print("反射表已关闭（SPINE_REFLEX=0）")
        return 0

    meta, rules = load_rules(args.rules)
    states = {}
    counters = _new_counters()

    if args.cmd == "list":
        cmd_list(rules)
        return 0
    if args.cmd == "test":
        return cmd_test(meta, rules, args.id)

    # run
    _log({"event": "start", "mode": "once" if args.once else
          ("%ss" % args.seconds if args.seconds else "resident"),
          "rules": len(rules), "rules_file": args.rules or RULES_FILE})
    t0 = time.time()
    try:
        while True:
            tick(meta, rules, states, counters, dry=args.dry)
            if args.once:
                break
            if args.seconds is not None and (time.time() - t0) >= args.seconds:
                break
            time.sleep(float(meta.get("poll_s", DEFAULT_POLL_S)))
    except KeyboardInterrupt:
        print("（Ctrl+C 停）")
    _log({"event": "stop", "elapsed_s": round(time.time() - t0, 2),
          "hit": counters["hit"], "skipped": counters["skipped"],
          "error": counters["error"]})
    _print_summary(counters)
    return 0


if __name__ == "__main__":
    sys.exit(main())
