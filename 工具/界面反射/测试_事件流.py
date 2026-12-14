# -*- coding: utf-8 -*-
"""测试_事件流.py —— 事件流（运行\\事件流.jsonl）的验收测试。

2026-12-13 重写（issue events-selftest-pins-impl-detail / P1）。
旧版把「实现细节」当判据：全局 rows[n0:] 当本次新增、写死 6 行、写死 verbs 串、写死 start 行只能有
target_hwnd/target_rect 那两键、写死 TMP 节点目录 / 计划\\ 文件名 / Python311 绝对路径。同机别的
会话并发写同一条流、plan 加一步、emit 多写一个字段，全会红；反过来 emit 真丢一行只要「恰好 6 行」
也可能绿。

新判据只查流**该有的性质**（不钉实现）：
  1) 先按**字节窗口**、再按 **pid + trace** 收窄到本次自己写的那几行——全局行数、全局 seq、
     别人并发写的行一概不算（2026-12-13 evsself：窗口起点原先是全局行数，并发下会错位）；
  2) 期望值从 plan JSON 推（步数、verbs），不写死行数与动词串；
  3) 每个 trace：start/end 配对、同 verb、start 的 seq 严格小于 end 的 seq；phase 只在 start/end；
  4) 字段只查**覆盖**（必填键都在；start 行额外要求 target_hwnd/target_rect 键存在、可为 null），
     不要求集合相等——以后追加字段不该红；
  5) 本次的行走 seq 严格单调递增；强杀后重跑的 seq 接在「重跑前全流最大值」之后；
  6) 一行一落：写进程还活着时另一个进程就能读到这一行；
  7) 强杀：被杀进程那一笔 start 仍在盘上、内容不变，且没有 end。
  8) 真账本档**只**留一条全局不变量：文件只追加（跑前那一段字节还在、没被改写/清空）。

issue events-selftest-not-isolated-from-live-ledger（P1，2026-12-13）留下的债：旧判据按
全局行数/全局 seq/全局 phase 序列判私有写入，同机任何并发写者都会打红（12-12 实测 19:35
空载 14/14，19:50 有别的进程写账本时 10/14）。本条目的做法就是上面 1) 与 8)：私有语义断言
只读「字节窗口 ∩ pid ∩ trace」，全局只判「不丢行、不清空」。

该抓的仍然抓：真丢行 → trace 不配对 + seq 跳号，必红；start 不配对、seq 不单调，必红。

反向证明（故意丢一行必须红）：python 测试_事件流.py --桩 丢行
  把同一条 plan 写到临时事件文件（SPINE_EV_PATH，不碰生产流），先用同一套断言证明干净数据是绿的，
  再删掉其中一个 trace 的 end 行，要求同一套断言变红。退出码 0 = 证明成立，2 = 不成立。

变异档（故障注入，只给本测试用；会写生产流）：
  python 测试_事件流.py --变异 noflush   # 不 flush → 必须红（退出码 1）
  python 测试_事件流.py --变异 seq1      # seq 恒为 1 → 必须红（退出码 1）

路径不写死：解释器 = sys.executable；TMP = tempfile.mkdtemp()；plan 现场生成到 TMP。
（`plan run --name` 只从 计划\\ 读，name 传绝对路径时 os.path.join 直接返回它 —— plan 就落在 TMP，
  既不占 计划\\、也不会和别的会话撞名。）
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
PY = sys.executable
TMP = tempfile.mkdtemp(prefix="evselftest-")

# 2026-12-14（节点 73fc38d0 fix-2 m4）：测试一律跑在 TMP 里的私有事件流上，**不读也不写生产流**。
# 以前这里 EV 取 事件流.DEFAULT_PATH（=生产流），base_env 又 pop 掉 SPINE_EV_PATH → 自测跑完
# 就往生产 运行\事件流.jsonl 写进实验行（复审误跑实证 9 行）。现在 EV 固定落 TMP，所有子进程默认带
# SPINE_EV_PATH=EV + SPINE_EV_BASE=TMP。
EV = os.path.join(TMP, "事件流.jsonl")
open(EV, "w", encoding="utf-8").close()

# plan 就这一份，期望值全部从它推：步数 = len(steps)，verbs = [st["verb"] for st in steps]。
PLAN_DOC = {
    "name": "事件流自测",
    "desc": "事件流测试：只读 plan（status/verbs/windows），不动键鼠",
    "steps": [{"verb": "status"}, {"verb": "verbs"}, {"verb": "windows", "timeout": 120}],
}
EXPECT_VERBS = [str(s.get("verb") or "") for s in PLAN_DOC["steps"]]

# 字段「覆盖」判据：这些键必须都在（值可以是 null）。start 行另加两个 HUD 用的键。
REQUIRED = ("seq", "ts", "phase", "verb", "target", "at", "gate", "state", "ms", "why", "pid", "trace")
REQUIRED_START = REQUIRED + ("target_hwnd", "target_rect")

fails = []


def check(cond, msg, detail="", bucket=None):
    if cond:
        print("PASS  " + msg)
    else:
        print("FAIL  " + msg + ("  | " + detail if detail else ""))
        (fails if bucket is None else bucket).append(msg)
    return bool(cond)


# ---------- 读流 ----------
def _load(path):
    """读成 dict 列表，带 __line__（文件行号，报错用）。坏行原样留证，不假装看不见。"""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, raw in enumerate(f):
                s = raw.strip()
                if not s:
                    continue
                try:
                    d = json.loads(s)
                except Exception:
                    d = {"__bad__": s[:120]}
                if not isinstance(d, dict):
                    d = {"__bad__": str(d)[:120]}
                d["__line__"] = i + 1
                out.append(d)
    except OSError:
        return []
    return out


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _sha_prefix(path, n):
    """前 n 个字节的 sha256（真账本「只追加」的指纹：这段历史永远不许变）。"""
    h = hashlib.sha256()
    left = int(n)
    try:
        with open(path, "rb") as f:
            while left > 0:
                b = f.read(min(1 << 20, left))
                if not b:
                    break
                h.update(b)
                left -= len(b)
    except OSError:
        return ""
    return h.hexdigest()


def _load_since(path, off):
    """只读 [off, EOF) 这段**字节** —— 私有窗口的起点按字节定，不按行号。

    2026-12-13（issue events-selftest-not-isolated-from-live-ledger / P1）：
    原来窗口起点是 `since=len(_load(EV))`，即「用一次独立读得到的**全局行数**」当起点，
    再拿 `rows[since:]` 当「本次之后写入的那几行」。那个判据描述的不是被测进程的写入：
      · 并发写者在数行之前/之间追加，行号与「本次开始那一刻的文件末尾」错位 —— 轻则把别人
        的行切进窗口（语义断言跟着判别人的行），重则把自己的头几行切掉（假红「没写下行」）；
      · 文件被清空/轮转时，行号直接指向不存在的偏移，窗口变成空切片或随机切片。
    字节偏移只依赖「文件只追加」这一条（c816dd9 的护栏），与别的写者写了多少行无关；
    真正的「只看自己」靠 check_mine 里的 pid + trace 收窄，这里只负责把窗口起点钉准。
    """
    out = []
    try:
        if off > _size(path):        # 比窗口起点还短 = 被清空/轮转；全局不变量另有一条判它
            return out
        with open(path, "rb") as f:
            f.seek(int(off))
            raw = f.read()
    except OSError:
        return out
    if off > 0:
        try:
            with open(path, "rb") as f:
                f.seek(int(off) - 1)
                mid_line = f.read(1) != b"\n"
        except OSError:
            mid_line = False
        if mid_line:                 # 窗口起点落在半行上（有裸写者）：丢掉这段残行尾巴，它不属于本次
            i = raw.find(b"\n")
            raw = raw[i + 1:] if i >= 0 else b""
    if raw and not raw.endswith(b"\n"):
        raw = raw[:raw.rfind(b"\n") + 1]   # 末尾没有换行 = 某写者正在写这一行，还没落定，不算
    for i, rawline in enumerate(raw.splitlines()):
        s = rawline.decode("utf-8", "replace").strip()
        if not s:
            continue
        try:
            d = json.loads(s)
        except Exception:
            d = {"__bad__": s[:120]}
        if not isinstance(d, dict):
            d = {"__bad__": str(d)[:120]}
        d["__line__"] = i + 1        # 窗口内行号（不是全文件行号 —— 报错只对人，不参与判据）
        out.append(d)
    return out


def _iv(v):
    try:
        if isinstance(v, bool):
            return None
        return int(v)
    except (TypeError, ValueError):
        return None


def _max_seq(rows):
    return max([_iv(d.get("seq")) or 0
                for d in rows if not d.get("mut") and not d.get("seq_bad")] or [0])


def base_env(extra=None):
    e = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    # 这三个是我们自己控制的开关，别让外层环境把它们漏进来（会悄悄改被测行为）
    for k in ("SPINE_EV_MUT", "SPINE_EV_PATH", "SPINE_EV_BASE", "SPINE_PLAN_SUBPROC"):
        e.pop(k, None)
    # 默认隔离到测试临时流/临时根；extra 可覆盖（如 case_stub_drop/case_no_ev_scope 自己的 tmp_ev）
    e["SPINE_EV_PATH"] = EV
    e["SPINE_EV_BASE"] = TMP
    if extra:
        e.update(extra)
    return e


def run_pid(cmd, env=None, timeout=300):
    """跑一个进程，返回 (rc, 输出, pid)。要 pid 才认得出「本次自己写的行」。"""
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", env=env or base_env())
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
    return p.returncode, ((out or "") + (err or "")).strip(), p.pid


def write_plan(stem="plan_evselftest"):
    """现场把 plan 写到 TMP，返回**不带 .json 的绝对路径**（直接喂给 --name）。"""
    p = os.path.join(TMP, stem)
    with open(p + ".json", "w", encoding="utf-8") as f:
        json.dump(PLAN_DOC, f, ensure_ascii=False, indent=1)
    return p


# ---------- 核心断言：只看本次自己写的行 ----------
def check_mine(rows, pids, exp_verbs, bucket=None):
    """rows = **本次窗口**（_load_since 从「本次开始那一刻的字节偏移」读出来的那段）→
    再按 pid + trace 收窄成「被测进程自己写的那几行」，逐条查「流该有的性质」。返回是否全绿。

    为什么分两步收窄：
      · 字节窗口排除历史行，也排除「文件被轮转/清空」造成的行号错位；
      · pid 在窗口内区分「我的行」和「同期并发写者写的行」（Windows 的 pid 会复用，实测 30128
        昨天也写过流 —— 但昨天那些行落在窗口外，所以 pid 只用来在同一窗口里分人）。
    只有这两步都做过，判据才描述**被测进程自己的写入**，而不是账本的全局内容。
    """
    ok = True
    # 全局不变量（允许留在真账本档）：窗口里出现撕行 = 有写者没走锁、账本被撕，那是账本的事故，
    # 不是「私有行为」，所以它单列，且只看窗口内 —— 历史里早就有的坏行不拿来判本次。
    torn = [d.get("__bad__") for d in rows if d.get("__bad__")]
    ok &= check(not torn, "窗口内每一行都是完整 JSON（撕行=有写者没走锁，全局事故）",
                "撕行=%s" % torn[:3], bucket)
    mine = [d for d in rows if d.get("pid") in pids]
    ok &= check(bool(mine), "本次进程写下了行（pid=%s）" % sorted(pids),
                "文件里找不到这些 pid 的行（emit 没写进去？）", bucket)
    if not mine:
        return False

    miss = [(d.get("__line__"), sorted(set(REQUIRED) - set(d)))
            for d in mine if set(REQUIRED) - set(d)]
    ok &= check(not miss, "每行都覆盖必填字段（只查覆盖，不要求集合相等）",
                "缺键的行=%s" % miss[:3], bucket)

    miss_s = [(d.get("__line__"), sorted(set(REQUIRED_START) - set(d)))
              for d in mine if d.get("phase") == "start" and set(REQUIRED_START) - set(d)]
    ok &= check(not miss_s, "start 行带 target_hwnd / target_rect（可为 null，键必须在）",
                "缺键的 start 行=%s" % miss_s[:3], bucket)

    bad_ph = [d.get("phase") for d in mine if d.get("phase") not in ("start", "end")]
    ok &= check(not bad_ph, "phase 只在 start/end", "实际=%s" % bad_ph[:5], bucket)

    no_trace = [d.get("__line__") for d in mine if not str(d.get("trace") or "").strip()]
    ok &= check(not no_trace, "每行都带 trace（按 trace 收窄的前提）", "缺 trace 的行=%s" % no_trace[:5], bucket)

    groups, order = {}, []
    for d in mine:
        t = str(d.get("trace") or "")
        if not t:
            continue
        if t not in groups:
            groups[t] = []
            order.append(t)
        groups[t].append(d)

    ok &= check(len(order) == len(exp_verbs),
                "本次的 trace 数 == plan 步数（%d 步）" % len(exp_verbs),
                "实际 %d 条 trace：%s" % (len(order), [x[:12] for x in order[:8]]), bucket)

    bad_pair = []
    for t in order:
        g = groups[t]
        ph = [d.get("phase") for d in g]
        if ph != ["start", "end"]:
            bad_pair.append((t[:12], "phases=%s" % ph))
            continue
        if g[0].get("verb") != g[1].get("verb"):
            bad_pair.append((t[:12], "verb %s/%s" % (g[0].get("verb"), g[1].get("verb"))))
            continue
        s0, s1 = _iv(g[0].get("seq")), _iv(g[1].get("seq"))
        if s0 is None or s1 is None or not s0 < s1:
            bad_pair.append((t[:12], "seq %s→%s" % (s0, s1)))
    ok &= check(not bad_pair, "每个 trace：start/end 配对、同 verb、start 的 seq < end",
                "坏 trace=%s" % bad_pair[:3], bucket)

    got_verbs = [groups[t][0].get("verb") for t in order if groups[t]]
    ok &= check(got_verbs == list(exp_verbs), "verb 序列与 plan 的步一致（期望值从 plan 读）",
                "实际=%s 期望=%s" % (got_verbs, list(exp_verbs)), bucket)

    ends = [d for d in mine if d.get("phase") == "end"]
    ok &= check(all(d.get("state") in (True, False, "unknown") for d in ends),
                "end 行 state ∈ {true, false, \"unknown\"}",
                "坏行=%s" % [d.get("state") for d in ends][:5], bucket)
    ntrue = sum(1 for d in ends if d.get("state") is True)
    ok &= check(ntrue >= 1, "至少一行 state=true（正常成功的动作也进流）",
                "true 行数=%d" % ntrue, bucket)

    seqs = [_iv(d.get("seq")) for d in mine]
    ok &= check(all(s is not None for s in seqs), "本次每一行的 seq 都是整数",
                "seqs=%s" % seqs[:8], bucket)
    mono = [s for s in seqs if s is not None]
    # 2026-12-14 债 events-mono-set-swallows-dupes：原来只比 sorted(set(mono))——set 会把重复 seq
    # 直接吞掉，「两行同一个 seq」这种真故障判绿，而文案写的是「不重复」。先单独判重复，再判回退。
    dup = len(mono) - len(set(mono))
    ok &= check(dup == 0 and mono == sorted(mono), "本次的 seq 严格单调递增（不重复、不回退）",
                "重复 %d 个；seqs=%s" % (dup, mono[:12]), bucket)
    return ok


# ---------- 1. 只读 plan：每个 trace 一对 start/end ----------
def case_plan(env):
    plan = write_plan()
    # 2026-12-13（evsself）：原来这里是 `n0 = len(_load(EV))` —— 拿**全局行数**当私有窗口起点。
    # 并发写者在数行前后各追加几行，窗口就和「本次之后写入的那段」错位；改成字节偏移后，
    # 窗口 = 本次动手那一刻的文件末尾之后，与别的写者写了几行无关。
    off = _size(EV)
    rc, out, pid = run_pid([PY, SPINE, "plan", "run", "--name", plan], env=env, timeout=300)
    check(rc == 0, "plan run 退出码 0", "rc=%s out=%s" % (rc, out[:200]))
    check_mine(_load_since(EV, off), {pid}, EXPECT_VERBS)


# ---------- 2. 强杀：已写行不丢、只留 start；重跑 seq 接在最大值之后 ----------
def case_kill(env):
    # 窗口起点一律用字节偏移（理由同 case_plan）：强杀这一笔与重跑那一笔各有自己的窗口，
    # 行号在这里更容易错位 —— 我们在等 start 行时并发写者一直在追加。
    off0 = _size(EV)
    p = subprocess.Popen([PY, SPINE, "wait", "--seconds", "20"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env)
    pid = p.pid
    row0 = None
    t_end = time.time() + 20
    while time.time() < t_end:
        cand = [d for d in _load_since(EV, off0) if d.get("pid") == pid]
        if cand:
            row0 = cand[0]
            break
        time.sleep(0.05)
    check(row0 is not None, "强杀前 start 行已落盘可读（一行一落）",
          "20s 内没读到 pid=%s 的行" % pid)

    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    try:
        p.wait(timeout=10)
    except Exception:
        pass

    killed = _load(EV)
    got = [d for d in _load_since(EV, off0) if d.get("pid") == pid]
    check(len(got) == 1 and got[0].get("phase") == "start",
          "被强杀的进程只留下 start 一行（没有 end，也没有半截行）",
          "got=%s" % [(d.get("seq"), d.get("phase"), d.get("__bad__")) for d in got])

    if row0 is not None:
        same = [d for d in got if _iv(d.get("seq")) == _iv(row0.get("seq"))]
        unchanged = bool(same) and all(same[0].get(k) == row0.get(k)
                                       for k in ("phase", "verb", "trace", "ts"))
        check(unchanged, "强杀后已写的行一条不丢（seq %s 仍在、内容不变）" % row0.get("seq"),
              "same=%s" % (same[:1] if same else None))

    # smax 用**全流**最大值，是故意的：这一条判的不是「我自己写了什么」，而是「seq 跨写者续号」
    # 这条真账本不变量 —— 并发写者刚拿走的号也必须接上。换成「我上一次的 seq」会把「并发下丢号」
    # 判绿，那不是收紧而是放宽。
    smax = _max_seq(killed)
    off1 = _size(EV)                       # 重跑那一笔的窗口起点（字节），不看 killed 的行数
    rc, out, pid2 = run_pid([PY, SPINE, "status"], env=env, timeout=180)
    mine2 = [d for d in _load_since(EV, off1) if d.get("pid") == pid2]
    check(rc == 0 and len(mine2) == 2, "重跑 status 写下 start/end 两行",
          "rc=%s 行数=%d %s" % (rc, len(mine2), out[:120]))

    seq2 = [_iv(d.get("seq")) for d in mine2]
    check(all(s is not None for s in seq2) and bool(seq2) and seq2[0] > smax,
          "重跑 seq 接在重跑前全流最大值之后（%d → %s）" % (smax, seq2[:2]),
          "实际=%s" % seq2)
    check(len(seq2) == len(set(seq2)) and seq2 == sorted(seq2),
          "重跑两行 seq 递增且不重复（中间可插别人的行，不要求 +1）",
          "实际=%s" % seq2)
    tr = {str(d.get("trace") or "") for d in mine2} - {""}
    check(len(mine2) == 2 and len(tr) == 1, "重跑两行属于同一个 trace",
          "traces=%s" % sorted(tr))


# ---------- 3. 一行一落：进程还活着时另一个进程就能读到 ----------
def case_live_read(env):
    probe = os.path.join(TMP, "_probe_ev.jsonl")
    marker = os.path.join(TMP, "_probe_ready.txt")
    for f in (probe, marker):
        try:
            os.remove(f)
        except OSError:
            pass
    code = (
        "import sys, time\n"
        "sys.path.insert(0, %r)\n"
        "import 事件流 as E\n"
        "E.emit('start', '__probe')\n"
        "open(%r, 'w').write('ready')\n"
        "time.sleep(3)\n" % (HERE, marker)
    )
    env2 = dict(env, SPINE_EV_PATH=probe)
    p = subprocess.Popen([PY, "-c", code], env=env2, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    t_end = time.time() + 20
    while time.time() < t_end and not os.path.exists(marker):
        time.sleep(0.03)
    size = os.path.getsize(probe) if os.path.exists(probe) else 0
    alive = p.poll() is None
    check(alive and size > 0, "写入进程还活着时，这一行已经能被别人读走（每行 flush）",
          "alive=%s size=%s" % (alive, size))
    try:
        p.kill()
        p.wait(timeout=10)
    except Exception:
        pass


# ---------- 7. 作用域复位：plan 跑完不能把「禁事件」漏给同进程的下一条动词 ----------
# issue core-plan-path-events-never-emitted（P1，2026-12-13）：`_NO_EV[0] = True` 以前在
# plan_cmd / ops_cmd 里 set 完就再没有复位点，而反射服务是**常驻进程**
# （反射服务.py 的 _task_exec_inproc 每个请求都在服务进程里调 mod.main()）——一次 plan 之后，
# 后面所有请求都被 _ev() 静音，事件流一行不写。
# 这一条必须在**同一个解释器**里量：子进程跑完就退出，「有没有把开关留给下一条」根本看不见。
def case_no_ev_scope():
    import importlib
    tmp_ev = os.path.join(TMP, "noev_scope.jsonl")
    open(tmp_ev, "w", encoding="utf-8").close()
    stem = write_plan("noev_scope")
    old_env = os.environ.get("SPINE_EV_PATH")
    old_argv = sys.argv[:]
    os.environ["SPINE_EV_PATH"] = tmp_ev          # 只写 TMP，生产流一个字节不碰
    try:
        S = importlib.import_module("脊髓统")
        S._NO_EV[0] = False                       # 起点归零：别被别的用例的残留带进来
        sys.argv = [SPINE, "plan", "run", "--name", stem]
        perr = ""
        try:
            S._main_impl()
        except Exception as e:
            perr = "%s: %s" % (e.__class__.__name__, e)
        n1 = len(_load(tmp_ev))
        check(not perr, "plan 在进程内跑完没抛错", perr, "no-ev")
        check(n1 >= 2, "跑一次 plan，事件流新增 ≥2 行",
              "实际 %d 行（%s）" % (n1, tmp_ev), "no-ev")
        check(S._NO_EV[0] is False, "plan 返回时 _NO_EV[0] 已复位为 False",
              "实际 %r —— 泄漏会让同进程后续动词全部静音" % (S._NO_EV[0],), "no-ev")

        rc, blob = 1, "{}"
        sys.argv = [SPINE, "status"]
        S.trace_begin("status")
        try:
            rc, blob = S._main_impl()
        finally:
            S.trace_end(rc, blob)
        n2 = len(_load(tmp_ev))
        check(n2 >= n1 + 2, "紧接着跑普通动词，事件流仍照常写（start/end 各一行）",
              "plan 后 %d 行 → status 后 %d 行" % (n1, n2), "no-ev")
    finally:
        sys.argv = old_argv
        if old_env is None:
            os.environ.pop("SPINE_EV_PATH", None)
        else:
            os.environ["SPINE_EV_PATH"] = old_env


# ---------- 反向证明：故意丢一行 → 同一套断言必须红 ----------
def case_stub_drop():
    tmp_ev = os.path.join(TMP, "stub_ev.jsonl")
    plan = write_plan("stub_plan")
    env = base_env({"SPINE_EV_PATH": tmp_ev})   # 桩只写临时流，生产流一个字节不碰
    rc, out, pid = run_pid([PY, SPINE, "plan", "run", "--name", plan], env=env, timeout=300)
    print("桩：同一条 plan 写到临时流 %s（不碰生产流），rc=%s pid=%s" % (tmp_ev, rc, pid))

    green_bucket = []
    ok_green = check_mine(_load(tmp_ev), {pid}, EXPECT_VERBS, bucket=green_bucket)
    print("桩·干净数据：%s（同一套断言，失败 %d 项）"
          % ("绿" if ok_green else "红", len(green_bucket)))

    with open(tmp_ev, encoding="utf-8") as f:
        lines = [x for x in f if x.strip()]
    trace_order = []
    for ln in lines:
        t = str(json.loads(ln).get("trace") or "")
        if t and t not in trace_order:
            trace_order.append(t)
    victim = trace_order[1] if len(trace_order) > 1 else trace_order[0]
    kept, dropped = [], None
    for ln in lines:
        d = json.loads(ln)
        if dropped is None and str(d.get("trace") or "") == victim and d.get("phase") == "end":
            dropped = d
            continue
        kept.append(ln)
    with open(tmp_ev, "w", encoding="utf-8") as f:
        f.writelines(kept)
    print("桩·丢行：删掉 trace=%s 的 end 行（seq=%s），剩 %d 行"
          % (victim[:12], (dropped or {}).get("seq"), len(kept)))

    red_bucket = []
    ok_red = check_mine(_load(tmp_ev), {pid}, EXPECT_VERBS, bucket=red_bucket)
    print("桩·丢行后：%s（同一套断言，失败 %d 项）"
          % ("红" if not ok_red else "没红", len(red_bucket)))

    # 第二个反向证明：seq 不单调（把第 4、5 行的 seq 对调）也必须红。
    victims = []
    for i, ln in enumerate(lines):
        d = json.loads(ln)
        if d.get("phase") == "end" and i + 1 < len(lines):
            victims.append(i)
        if len(victims) == 2:
            break
    swapped = [json.loads(x) for x in lines]
    if len(victims) == 2:
        a, b = victims
        swapped[a]["seq"], swapped[b]["seq"] = swapped[b].get("seq"), swapped[a].get("seq")
        with open(tmp_ev, "w", encoding="utf-8") as f:
            for d in swapped:
                dd = dict(d)
                dd.pop("__line__", None)
                f.write(json.dumps(dd, ensure_ascii=False) + "\n")
    seq_bucket = []
    ok_seq = check_mine(_load(tmp_ev), {pid}, EXPECT_VERBS, bucket=seq_bucket)
    print("桩·seq 回退（对调两行 seq）：%s（同一套断言，失败 %d 项）"
          % ("红" if not ok_seq else "没红", len(seq_bucket)))

    if ok_green and not ok_red and not ok_seq:
        print("\n反向证明成立：干净 → 绿；故意丢一行 → 红；seq 回退 → 红")
        return 0
    print("\n反向证明不成立（干净=%s 丢行后=%s seq回退后=%s）" % (ok_green, ok_red, ok_seq))
    return 2


# ---------- 真账本档只保留的全局不变量：只追加 ----------
def case_ledger_append_only(snap0):
    """私有语义断言全部收窄到「本次窗口 + pid + trace」之后，留在真账本上的只剩这一条全局不变量。

    为什么它允许判全局：它描述的是**账本本身**，不是被测进程的行为。任何并发写者只会让文件
    变长，不会让它假红；只有「被清空 / 被截断 / 历史行被改写」才会红 —— 那正是 c816dd9 那次
    事故（一次运行把 13575 行生产账本删空）要挡住的事。判据是「本次跑完，跑前那一段字节还在、
    没变」，与被测进程写了几行无关。
    """
    n1 = _size(EV)
    grew = check(n1 >= snap0["size"],
                 "真账本只追加：跑前 %d 字节 → 跑后 %d 字节（不缩短、不清空）"
                 % (snap0["size"], n1),
                 "少了 %d 字节 —— 账本被截断/清空（历史不可恢复）"
                 % (snap0["size"] - n1))
    if grew:
        check(_sha_prefix(EV, snap0["size"]) == snap0["sha"],
              "真账本跑前那 %d 字节一个字节没改（不丢行、不改历史）" % snap0["size"],
              "前缀 sha256 变了 —— 已有行被改写/删除")


def main():
    argv = sys.argv[1:]
    if "--桩" in argv or "--stub" in argv:
        return case_stub_drop()

    mode = ""
    if "--变异" in argv:
        i = argv.index("--变异")
        mode = argv[i + 1] if i + 1 < len(argv) else "noflush"

    base = _load(EV)
    # 真账本「只追加」的指纹：跑完只比这一段（新增多少行不算数，别人也在写）。
    snap0 = {"size": _size(EV)}
    snap0["sha"] = _sha_prefix(EV, snap0["size"])
    print("事件流：%s" % EV)
    print("跑前：%d 行，最大 seq %d" % (len(base), _max_seq(base)))
    print("解释器：%s" % PY)
    print("TMP：%s" % TMP)

    env = base_env({"SPINE_EV_MUT": mode} if mode else None)
    if mode:
        print("=== 变异档：%s（预期变红、退出码 1）===" % mode)

    case_plan(env)
    case_kill(env)
    case_live_read(env)
    case_no_ev_scope()
    case_ledger_append_only(snap0)   # 真账本档唯一的全局判据（只追加）

    end = _load(EV)
    print("跑后：%d 行，最大 seq %d（本次新增 %d 行）"
          % (len(end), _max_seq(end), len(end) - len(base)))

    if mode:
        if fails:
            print("\n变异档 %s：测试变红（预期）—— 失败 %d 项" % (mode, len(fails)))
            return 1
        print("\n变异档 %s：测试没变红 —— 变异未被发现，测试无效" % mode)
        return 2
    if fails:
        print("\n红：%d 项没过" % len(fails))
        print("失败 %d 条" % len(fails))
        return 1
    print("\n绿：全部判据通过（字节窗口+pid+trace 收窄 / trace 配对 / seq 单调 / 键覆盖 / "
          "强杀续号 / 一行一落 / 真账本只追加）")
    print("失败 0 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
