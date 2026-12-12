# 测试_事件流.py —— 事件流（运行\事件流.jsonl）的验收测试
#
# 节点 ad584ae7（落库/续号/一行一落）+ 节点 58f62e54（并发撞号）。
# 只用只读动词（status / verbs / windows / wait），一个键鼠都不发。
#
# 判据（与 spec 完成判定 1..5 对应）：
#   [conc]   判定 1/2：8 进程×50 行、8 线程×50 行，各跑 3 轮；
#            每轮 len(lines)==400、len(set(seq))==400、落盘顺序相邻行后>前。
#   [kill]   判定 3：写到一半 taskkill /F 一个写者，后续写者 seq 严格大于已落盘最大值、无重复。
#   [delivery] 判定 5：账本里本次运行的行按 pid 认领，seq 递增且唯一。
#            默认落 TMP\_delivery.jsonl（临时文件，跑完不留话）；--真账本 才落本树交付账本 EV。
#   [plan]/[live] 原有判据：3 步只读 plan → 6 行、seq 连续、start/end 交替、state 合法、
#            ≥3 行 state=true、强杀后已写行不丢、一行一落（别人进程活着就能读到）。
#
# 变异档（故障注入，只给本测试用；**一律写临时文件**，快照不落进真账本）：
#   python 测试_事件流.py --变异 nolock    # 抢锁那一步去掉      → 判定 1（[conc]）自己红，退出码 1
#   python 测试_事件流.py --变异 noflush   # 去掉每行 flush       → [conc]/[live] 红，退出码 1
#   python 测试_事件流.py --变异 seq1      # seq 每次从 1 开始    → [plan]/[kill]/[delivery] 红，退出码 1
#   python 测试_事件流.py --真账本          # [delivery] 才落本树真交付账本 EV（默认落 TMP\_delivery.jsonl）
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))           # 工作区根（worktree 里就是 worktree 根）
PY = sys.executable or r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
SPINE = os.path.join(HERE, "脊髓统.py")
TOOLDIR = HERE
EV = os.path.join(ROOT, "运行", "事件流.jsonl")          # 本树的真交付账本（主树里=生产账本）
PLAN = os.path.join(HERE, "计划", "事件流自测-3步.json")
TMP = os.path.join(ROOT, ".tmp", "ev58f62e54")           # 临时账本一律放本树 .tmp 下
DLV = os.path.join(TMP, "_delivery.jsonl")               # [delivery] 默认落点：临时账本（不碰 EV）
CREATE_NO_WINDOW = 0x08000000     # 她的机器上不许弹窗
N_PROC = 8
M_EACH = 50
ROUNDS = 3

BASE_N = 0      # 进场时交付文件已有几行 / 最大 seq（只看本次运行写的那一段）
BASE_SEQ = 0

ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

PLAN_DOC = {
    "name": "事件流自测-3步",
    "desc": "事件流测试：3 步只读 plan（status/verbs/windows），不动键鼠",
    "steps": [{"verb": "status"}, {"verb": "verbs"}, {"verb": "windows", "timeout": 120}],
}

WORKER_PROC = (
    "import sys, os\n"
    "sys.path.insert(0, r'" + TOOLDIR + "')\n"
    "import 事件流 as E\n"
    "tag = sys.argv[1]; n = int(sys.argv[2])\n"
    "for i in range(n):\n"
    "    E.emit('start', 'probe', why='p' + tag + '-' + str(i))\n"
)

WORKER_THREAD = (
    "import sys, os, threading\n"
    "sys.path.insert(0, r'" + TOOLDIR + "')\n"
    "import 事件流 as E\n"
    "n = int(sys.argv[1]); m = int(sys.argv[2])\n"
    "def one(t):\n"
    "    for i in range(m):\n"
    "        E.emit('start', 'probe', why='t' + str(t) + '-' + str(i))\n"
    "ths = [threading.Thread(target=one, args=(t,)) for t in range(n)]\n"
    "for t in ths: t.start()\n"
    "for t in ths: t.join()\n"
)

fails = []
passes = 0
notes = []


def check(cond, msg, detail=""):
    global passes
    if cond:
        passes += 1
        print("PASS  " + msg)
    else:
        print("FAIL  " + msg + ("  | " + detail if detail else ""))
        fails.append(msg)
    return bool(cond)


def ev_path(env):
    return (env.get("SPINE_EV_PATH") or EV)


def ev_lines(env=None):
    path = ev_path(env or ENV)
    try:
        with open(path, encoding="utf-8") as f:
            raw = [x.strip() for x in f if x.strip()]
    except OSError:
        return []
    out = []
    for i, s in enumerate(raw):
        try:
            d = json.loads(s)
        except Exception:
            d = {"__bad__": s[:120], "__line__": i + 1}
        out.append(d)
    return out


def last_seq(rows):
    for d in reversed(rows):
        try:
            return int(d.get("seq") or 0)
        except (TypeError, ValueError):
            continue
    return 0


def run(cmd, timeout=300, env=None):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env or ENV, timeout=timeout,
                       creationflags=CREATE_NO_WINDOW)
    return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()


def ensure_plan():
    os.makedirs(os.path.dirname(PLAN), exist_ok=True)
    try:
        cur = json.load(open(PLAN, encoding="utf-8"))
    except Exception:
        cur = None
    if cur != PLAN_DOC:
        with open(PLAN, "w", encoding="utf-8") as f:
            json.dump(PLAN_DOC, f, ensure_ascii=False, indent=1)


def fresh(path):
    """清掉一个**临时**账本。真交付账本 EV 一律拒绝——见 2026-12-12 事故。

    事故：case_delivery 在 --真账本 档下把 tgt 设成 EV（主树生产账本）后仍走 fresh()，
    os.remove() 直接把 13577 行历史删成一空文件（只剩随后写的 2 行 probe）。
    os.remove 不进回收站，D:\ 无卷影副本，不可恢复。所以护栏放在这里：
    任何调用点想让 EV 走清空路径，当场抛错，而不是删完再靠断言发现。
    """
    if os.path.abspath(path) == os.path.abspath(EV):
        raise RuntimeError("拒绝清空真交付账本 %s（历史不可恢复；只能追加）" % path)
    for p in (path, path + ".lock"):
        try:
            os.remove(p)
        except OSError:
            pass


BAD_LINES = []          # 坏行（无锁写者会写出半截/交错行）——计数用，不算行数


def read_rows(path):
    """读账本；坏行不抛异常（变异档里被写坏的行要当「丢了」处理，而不是让测试崩）。
    坏掉的字节记进 BAD_LINES，判据想把这件事判红就自己查 BAD_LINES。"""
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for x in fh:
                if not x.strip():
                    continue
                try:
                    rows.append(json.loads(x))
                except ValueError:
                    BAD_LINES.append(x[:80])
    except OSError:
        return rows
    return rows


# ---------- 判定 1 / 2：并发写者不撞号 + 落盘顺序单调 ----------
def no_bad(tag):
    """坏行判据：无锁写者会把别人的行切成交错字节——JSON 解析不了就是丢了事件。"""
    n = len(BAD_LINES)
    first = BAD_LINES[0] if BAD_LINES else ""
    BAD_LINES.clear()
    check(n == 0, tag, "坏行 %d 条 首条=%r" % (n, first))


def case_conc(env):
    path = os.path.join(TMP, "_conc_e2e.jsonl")
    os.makedirs(TMP, exist_ok=True)
    for r in range(1, ROUNDS + 1):
        fresh(path)
        env2 = dict(env, SPINE_EV_PATH=path)
        procs = [subprocess.Popen([PY, "-c", WORKER_PROC, str(k), str(M_EACH)], env=env2,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  creationflags=CREATE_NO_WINDOW) for k in range(N_PROC)]
        errs = []
        for p in procs:
            _, e = p.communicate()
            if p.returncode != 0:
                errs.append(e.decode("utf-8", "replace")[-200:])
        rows = read_rows(path)
        seqs = [x.get("seq") for x in rows]
        want = N_PROC * M_EACH
        check(len(rows) == want and not errs,
              "[conc] 第 %d 轮：%d 进程×%d 行，落盘恰好 %d 行" % (r, N_PROC, M_EACH, want),
              "实际 %d 行 errs=%s" % (len(rows), errs[:1]))
        check(len(set(seqs)) == want, "[conc] 第 %d 轮：%d 行有 %d 个唯一 seq（不撞号）" % (r, want, want),
              "唯一 %d 个，重复 %d" % (len(set(seqs)), len(seqs) - len(set(seqs))))
        check(all(b > a for a, b in zip(seqs, seqs[1:])),
              "[conc] 第 %d 轮：落盘顺序相邻两行后 > 前（不是大致递增）" % r,
              "首个逆序位置=%s" % next((i for i, (a, b) in enumerate(zip(seqs, seqs[1:])) if b <= a), None))
        no_bad("[conc] 第 %d 轮：没有半截行/交错行（每行都是完整 JSON）" % r)

    # 同一进程多线程：8811 服务是 ThreadingHTTPServer，这条才是线上撞号的现场
    path = os.path.join(TMP, "_conc_threads_e2e.jsonl")
    for r in range(1, ROUNDS + 1):
        fresh(path)
        env2 = dict(env, SPINE_EV_PATH=path)
        rc, out = run([PY, "-c", WORKER_THREAD, str(N_PROC), str(M_EACH)], env=env2)
        rows = read_rows(path)
        seqs = [x.get("seq") for x in rows]
        want = N_PROC * M_EACH
        check(rc == 0 and len(rows) == want and len(set(seqs)) == want,
              "[conc] 第 %d 轮：%d 线程×%d 行同进程并发也 %d 个唯一 seq" % (r, N_PROC, M_EACH, want),
              "rc=%s 行=%d 唯一=%d out=%s" % (rc, len(rows), len(set(seqs)), out[-160:]))
        check(all(b > a for a, b in zip(seqs, seqs[1:])),
              "[conc] 第 %d 轮：多线程落盘顺序后 > 前" % r,
              "首个逆序位置=%s" % next((i for i, (a, b) in enumerate(zip(seqs, seqs[1:])) if b <= a), None))
        no_bad("[conc] 第 %d 轮：多线程也没写出半截行" % r)


# ---------- 判定 3：强杀不丢号也不回退 ----------
def case_kill(env):
    path = ev_path(env)
    before = ev_lines(env)
    n0, s0 = len(before), last_seq(before)
    p = subprocess.Popen([PY, SPINE, "wait", "--seconds", "6"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env, creationflags=CREATE_NO_WINDOW)
    rows = []
    t_end = time.time() + 20
    while time.time() < t_end:
        rows = ev_lines(env)
        if len(rows) > n0:
            break
        time.sleep(0.05)
    check(len(rows) > n0, "[kill] 强杀前 start 行已可读（一行一落）",
          "等待 20s 内没看到新行：%s" % (rows[-1:] if rows else None))
    subprocess.run(["taskkill", "/F", "/PID", str(p.pid)], capture_output=True,
                   creationflags=CREATE_NO_WINDOW)
    try:
        p.wait(timeout=10)
    except Exception:
        pass
    killed_rows = ev_lines(env)
    got = killed_rows[n0:]
    check(len(got) == 1 and got[0].get("phase") == "start",
          "[kill] 被强杀的进程只留下 start 一行（没写 end，也没写半截行）", "got=%s" % got[:2])
    check(len(killed_rows) >= n0 + 1, "[kill] 强杀后已写行一条不丢",
          "行数 %d → %d" % (n0, len(killed_rows)))
    smax = last_seq(killed_rows)
    rc, out = run([PY, SPINE, "status"], timeout=120, env=env)
    after = ev_lines(env)
    new2 = after[len(killed_rows):]
    check(rc == 0 and len(new2) == 2, "[kill] 重跑 status 追加 2 行",
          "rc=%s 新行=%d %s" % (rc, len(new2), out[:120]))
    check(new2 and new2[0].get("seq") == smax + 1,
          "[kill] 强杀后首个新 seq 严格大于已落盘最大值且紧接（%d → %d）" % (smax, smax + 1),
          "实际=%s" % [d.get("seq") for d in new2])
    # 本段（从进场起）落盘顺序必须严格递增：既不回退，也没有跨写者的重复
    seg = [d.get("seq") for d in after[BASE_N:] if isinstance(d.get("seq"), int)]
    check(seg == list(range(BASE_SEQ + 1, BASE_SEQ + 1 + len(seg))),
          "[kill] 本次进场后写入的 seq 严格递增、无重复、无回退（%d 起共 %d 行）" % (BASE_SEQ + 1, len(seg)),
          "实际=%s" % seg[:24])


# ---------- 判定 5：账本里按 pid 认领本次运行的行（默认临时账本 DLV；--真账本 才用 EV）----------
def case_delivery(target=None):
    """判定 5：账本里按 pid 认领本次运行的两行。

    落点 target 默认 DLV（TMP\\_delivery.jsonl，临时账本）——正常档跑多少次都不碰 EV；
    只有显式 --真账本 时 target 才是 EV（本树真交付账本，主树里=生产账本）。
    """
    import importlib
    if TOOLDIR not in sys.path:
        sys.path.insert(0, TOOLDIR)
    tgt = os.path.abspath(target or DLV)
    os.makedirs(os.path.dirname(tgt), exist_ok=True)
    to_real = tgt == os.path.abspath(EV)
    if to_real:
        # 真账本：只追加，绝不清空。fresh() 里另有硬护栏会把这条路直接拦下。
        # 代价是它会永久多出本次两行 probe —— 这是显式 --真账本 档的已知副作用，
        # 默认档写 DLV（临时账本），EV 一行都不碰。
        print("[delivery] 真账本模式：不清空历史，只在末尾追加本次两行")
    else:
        fresh(tgt)
    denv = dict(ENV, SPINE_EV_PATH=tgt)
    print("[delivery] 落点 %s（%s）" % (tgt, "真账本 EV" if tgt == os.path.abspath(EV) else "临时账本，不碰 EV"))
    # 本用例在**测试进程内**调 emit，所以落点必须靠 os.environ 钉住 —— 否则 事件流.DEFAULT_PATH
    # 会把它写到自己那棵树的生产账本上（worktree 里跑就等于偷偷写主树）。
    prev = os.environ.get("SPINE_EV_PATH")
    os.environ["SPINE_EV_PATH"] = tgt
    try:
        E = importlib.import_module("事件流")
        check(E.EV_PATH() == tgt, "[delivery] 落点被 SPINE_EV_PATH 钉在 %s" % tgt, "EV_PATH=%s" % E.EV_PATH())
        ev0 = len(ev_lines())          # ENV 里没有 SPINE_EV_PATH → 读的就是真交付账本 EV
        before = ev_lines(denv)
        s0 = last_seq(before)
        me = os.getpid()
        a = E.emit("start", "probe", why="case_delivery claim by pid")
        b = E.emit("end", "probe", state=True, ms=0, why="case_delivery claim by pid")
        after = ev_lines(denv)
        ev1 = len(ev_lines())
        mine = [d for d in after[len(before):] if d.get("pid") == me]
        ok_ev = (ev1 >= ev0 + 2) if to_real else (ev1 == ev0)     # 默认档必须一行都没写进 EV
        check(ev1 >= ev0, "[delivery] 跑完账本行数没有减少（真账本只能追加，绝不清空）",
              "行数 %d → %d（减了就是把历史删了）" % (ev0, ev1))
        check(len(mine) == 2 and a is not None and b is not None and ok_ev,
              "[delivery] 本次两行可按 pid %d 认领，且 EV 行数 %d → %d（%s）"
              % (me, ev0, ev1, "--真账本 落 EV" if to_real else "默认档不碰 EV"),
              "认领到 %d 行 a=%s b=%s" % (len(mine), a, b))
        seqs = [d.get("seq") for d in mine]
        check(seqs == [s0 + 1, s0 + 2], "[delivery] 认领行的 seq 紧接账本最大值（%d → %d）" % (s0, s0 + 1),
              "实际=%s" % seqs)
        check(len(set(seqs)) == len(seqs) and all(x > s0 for x in seqs),
              "[delivery] 认领行 seq 唯一且大于此前最大值（增量读不会跨过它们）", "实际=%s" % seqs)
        print("[delivery] 落点收口：认领 %d 行写在 %s；EV 行数 %d → %d" % (len(mine), tgt, ev0, ev1))
    finally:
        if prev is None:
            os.environ.pop("SPINE_EV_PATH", None)
        else:
            os.environ["SPINE_EV_PATH"] = prev


# ---------- 原有：3 步只读 plan → 6 行 ----------
def case_plan(env):
    before = ev_lines(env)
    n0, s0 = len(before), last_seq(before)
    rc, out = run([PY, SPINE, "plan", "run", "--name", "事件流自测-3步"], timeout=300, env=env)
    rows = ev_lines(env)
    new = rows[n0:]
    check(rc == 0, "[plan] plan run 退出码 0", "rc=%s out=%s" % (rc, out[:200]))
    check(len(new) == 6, "[plan] 3 步 plan 恰好 6 行", "实际 %d 行" % len(new))
    seqs = [d.get("seq") for d in new]
    check(seqs == list(range(s0 + 1, s0 + 7)), "[plan] seq 连续（从 %d 起无洞）" % (s0 + 1), "seqs=%s" % seqs)
    phases = [d.get("phase") for d in new]
    check(phases == ["start", "end"] * 3, "[plan] phase 严格 start/end 交替", "phases=%s" % phases)
    bad = [d for d in new if d.get("phase") == "end"
           and d.get("state") not in (True, False, "unknown")]
    check(not bad, "[plan] end 行 state ∈ {true,false,unknown}", "坏行=%s" % bad[:2])
    ntrue = sum(1 for d in new if d.get("phase") == "end" and d.get("state") is True)
    check(ntrue >= 3, "[plan] ≥3 行 state=true（正常成功动作也进流）", "实际 %d 行" % ntrue)
    verbs = [d.get("verb") for d in new]
    check(verbs == ["status", "status", "verbs", "verbs", "windows", "windows"],
          "[plan] verb 与 plan 的 3 步一致", "verbs=%s" % verbs)


# ---------- 原有：一行一落 ----------
def case_live_read(env):
    probe = os.path.join(TMP, "_probe_ev.jsonl")
    marker = os.path.join(TMP, "_probe_ready.txt")
    os.makedirs(TMP, exist_ok=True)
    fresh(probe)
    for f in (marker,):
        try:
            os.remove(f)
        except OSError:
            pass
    code = (
        "import sys, os, time\n"
        "sys.path.insert(0, r'%s')\n"
        "import 事件流 as E\n"
        "E.emit('start', '__probe')\n"
        "open(r'%s','w').write('ready')\n"
        "time.sleep(3)\n" % (TOOLDIR, marker)
    )
    env2 = dict(env, SPINE_EV_PATH=probe)
    p = subprocess.Popen([PY, "-c", code], env=env2, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", creationflags=CREATE_NO_WINDOW)
    t_end = time.time() + 20
    while time.time() < t_end and not os.path.exists(marker):
        time.sleep(0.03)
    size = os.path.getsize(probe) if os.path.exists(probe) else 0
    alive = p.poll() is None
    check(alive and size > 0, "[live] 写入进程还活着时这一行已能被别人读走（每行 flush）",
          "alive=%s size=%s" % (alive, size))
    try:
        p.kill()
        p.wait(timeout=10)
    except Exception:
        pass
    check(p.poll() is not None, "[live] 探针进程已收掉（不留后台写者）", "poll=%s" % p.poll())


def main():
    mode = ""
    if "--变异" in sys.argv:
        i = sys.argv.index("--变异")
        mode = sys.argv[i + 1] if i + 1 < len(sys.argv) else "nolock"
    real_ev = "--真账本" in sys.argv       # [delivery] 默认写 DLV，只有这个开关才写 EV
    global BASE_N, BASE_SEQ
    # 不继承外面可能残留的落点/变异开关：本测试自己定落点，且落点必须在本树之内。
    for _k in ("SPINE_EV_PATH", "SPINE_EV_MUT"):
        os.environ.pop(_k, None)
        ENV.pop(_k, None)
    check(os.path.abspath(EV).startswith(os.path.abspath(ROOT) + os.sep),
          "[meta] 真交付账本在本树内（worktree 里跑就绝不写主树生产账本）", EV)
    _base = ev_lines()
    BASE_N, BASE_SEQ = len(_base), last_seq(_base)
    env = dict(ENV)
    if mode:
        # 变异产物一律写临时文件：快照/变异残留绝不落进真账本（2026-12-12 真账本里那 55 行
        # seq=1 就是旧测试把变异档写进交付文件留下的）。
        mut_path = os.path.join(TMP, "_mut_%s.jsonl" % mode)
        os.makedirs(TMP, exist_ok=True)
        fresh(mut_path)
        env["SPINE_EV_MUT"] = mode
        env["SPINE_EV_PATH"] = mut_path
        print("=== 变异档：%s（预期测试变红、退出码 1；写 %s）===" % (mode, mut_path))
        BASE_N, BASE_SEQ = 0, 0
    ensure_plan()
    if mode:
        case_conc(env)
        case_plan(env)
        case_kill(env)
        case_live_read(env)
        print("\n（变异档不跑 [delivery]：真账本不许被变异写过）")
    else:
        # 行为判据跑临时文件：账本是活的（8811 服务随时会写自己的行），挪开才数得准。
        case_delivery(EV if real_ev else DLV)
        beh = os.path.join(TMP, "_behav.jsonl")
        os.makedirs(TMP, exist_ok=True)
        fresh(beh)
        env = dict(ENV, SPINE_EV_PATH=beh)
        BASE_N, BASE_SEQ = 0, 0
        case_conc(env)
        case_plan(env)
        case_kill(env)
        case_live_read(env)

    print("\n通过 %d 项，失败 %d 项" % (passes, len(fails)))
    if mode:
        # 一个变异可能同时点亮多个前缀（noflush 既打 [conc] 也打 [live]），所以 want 用集合。
        want = {"nolock": {"[conc]"}, "noflush": {"[conc]", "[live]"}, "seq1": {"[plan]"}}.get(mode, set())
        hit = [m for m in fails if any(m.startswith(w) for w in want)]
        if fails and hit:
            print("变异档 %s：判定自己红了（命中 %d 项：%s）—— 变异被检出" % (mode, len(hit), hit[0]))
            return 1
        if fails:
            print("变异档 %s：红了但不是对应判定（期望命中 %s 之一）—— 变异与判定没对上"
                  % (mode, "/".join(sorted(want)) or "?"))
            return 2
        print("变异档 %s：测试没变红 —— 变异未被发现，测试无效" % mode)
        return 2
    if fails:
        print("\n红：%d 项没过" % len(fails))
        return 1
    print("\n绿：全部 %d 项判据通过（并发不撞号 / 落盘单调 / 强杀续号 / 一行一落 / 真账本认领）" % passes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
