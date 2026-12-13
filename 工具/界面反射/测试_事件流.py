# 测试_事件流.py —— 事件流（运行\事件流.jsonl）的验收测试（节点 ad584ae7）
#
# 只用只读动词（status / verbs / windows / wait），一个键鼠都不发。
# 判据（spec 完成判定 1/2/3 之外的全部）：
#   1) 一条 3 步只读 plan → 恰好 6 行、seq 连续、phase start/end 交替、end 的 state ∈ {true,false,unknown}、
#      其中 ≥3 行 state=true（正常成功动作也进流——这是与动作账本的关键差异，单独断言）；
#   2) 强杀后重跑：被杀进程已写的行一条不丢，下一次运行 seq 从上次最大值 +1 继续；
#   3) 一行一落：写完后进程还活着的时候，另一个进程就能读到这一行（去掉 flush 就红）。
#
# 变异档（故障注入，只给本测试用）：
#   python 测试_事件流.py --变异 noflush   # 去掉每行 flush  → 必须变红，退出码 1
#   python 测试_事件流.py --变异 seq1      # seq 每次从 1 开始 → 必须变红，退出码 1
import json
import os
import subprocess
import sys
import time

PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
# 2026-12-13（节点 373c5928）：改用**本文件旁边**的脊髓统.py —— 在 worktree 里跑就测 worktree 的代码，
# 不再固定指主树那份（否则测的是没改过的实现）。
_HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(_HERE, "脊髓统.py")
# 2026-12-13（fix-2 / review-2 C5）：测试**不写生产账本**。
# 病根：EV 指着 `运行\事件流.jsonl`，每跑一次就把 status/verbs/windows 的测试行写进她的
# 生产流（02:41 那 9 行 seq 15141–15149 就是这么进去的）。
# 现在：EV = 本节点 temp 下的临时账本，并通过 **SPINE_EV_PATH**（事件流.EV_PATH() 认这个
# 环境变量，见 事件流.py:149-152）让所有被它拉起的子进程都写这份临时账本；
# 生产账本只读：跑之前记 (行数, 字节, sha256, 最后 seq)，跑完逐项断言没变。
PROD_EV = r"D:\嘎嘎大鱼\运行\事件流.jsonl"
TMP = r"D:\嘎嘎大鱼\.superworker\nodes\373c5928-ca83-4261-9330-cb25b853d756\temp\测试_事件流"
EV = os.path.join(TMP, "事件流-自测.jsonl")
# 2026-12-13（节点 373c5928）：计划文件也放本文件旁边（worktree 内）——脊髓统 `plan run --name` 只在
# 自己目录下的 计划\ 里按名字找，指到别处它找不到（报「没有这个计划」）。
PLAN = os.path.join(_HERE, "计划", "事件流自测-3步.json")
BASE_N = 0      # 进场时交付文件已有几行 / 最大 seq（只看本次运行写的那一段）
BASE_SEQ = 0

ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", SPINE_EV_PATH=EV)

PLAN_DOC = {
    "name": "事件流自测-3步",
    "desc": "事件流测试：3 步只读 plan（status/verbs/windows），不动键鼠",
    "steps": [{"verb": "status"}, {"verb": "verbs"}, {"verb": "windows", "timeout": 120}],
}

fails = []
notes = []
# 2026-12-13（fix-4 / review-4 C1）：收尾要能报 PASS/FAIL/XFAIL/XPASS 四个计数，别让人去数行。
CNT = {"pass": 0, "fail": 0, "xfail": 0, "xpass": 0}


def check(cond, msg, detail=""):
    if cond:
        CNT["pass"] += 1
        print("PASS  " + msg)
    else:
        CNT["fail"] += 1
        print("FAIL  " + msg + ("  | " + detail if detail else ""))
        fails.append(msg)
    return bool(cond)


def ev_lines():
    try:
        with open(EV, encoding="utf-8") as f:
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
                       errors="replace", env=env or ENV, timeout=timeout)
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


# ---------- 1. 3 步只读 plan → 6 行 ----------
def case_plan(env):
    before = ev_lines()
    n0, s0 = len(before), last_seq(before)
    rc, out = run([PY, SPINE, "plan", "run", "--name", "事件流自测-3步"], timeout=300, env=env)
    rows = ev_lines()
    new = rows[n0:]
    check(rc == 0, "plan run 退出码 0", "rc=%s out=%s" % (rc, out[:200]))
    check(len(new) == 6, "3 步 plan 恰好 6 行", "实际 %d 行" % len(new))
    seqs = [d.get("seq") for d in new]
    check(seqs == list(range(s0 + 1, s0 + 7)), "seq 连续（从 %d 起无洞）" % (s0 + 1), "seqs=%s" % seqs)
    phases = [d.get("phase") for d in new]
    check(phases == ["start", "end"] * 3, "phase 严格 start/end 交替", "phases=%s" % phases)
    bad = [d for d in new if d.get("phase") == "end"
           and d.get("state") not in (True, False, "unknown")]
    check(not bad, "end 行 state ∈ {true,false,unknown}", "坏行=%s" % bad[:2])
    ntrue = sum(1 for d in new if d.get("phase") == "end" and d.get("state") is True)
    check(ntrue >= 3, "≥3 行 state=true（正常成功动作也进流）", "实际 %d 行" % ntrue)
    verbs = [d.get("verb") for d in new]
    check(verbs == ["status", "status", "verbs", "verbs", "windows", "windows"],
          "verb 与 plan 的 3 步一致", "verbs=%s" % verbs)
    # 2026-12-13（节点 ce405c93）：layer 是纯追加字段。每行都要有这个键（没有就是 null，
    # 不许「不出现」—— HUD 的「层级」一格靠它，缺键与 null 在框上都要能分成「无」）。
    # fix-2 / review-2 m4：回执不再拿 verb 填 layer（对外就是 null），所以「至少一行 layer
    # 有值」这条旧判据本身就过时了；改成下面两条：① 键必须在；② 账本里**不许**出现填充出来的
    # verb 层（这正是 m4 要的那句「账本里没有填充出来的 verb」）。
    ends = [d for d in new if d.get("phase") == "end"]
    # 2026-12-13（fix-4 / review-4 C1）：双向 tripwire。
    #   (1) `else` 分支不再 `check(True, ...)`——先把 end 行**其余字段**真验一遍（齐全且非空）；
    #   (2) `EXPECT_MISS_LAYER` 写死在文件里，代表「预期 layer 键缺」这件事（写入侧欠节点 ce405c93）：
    #       仍缺 → 记一条带 reason 的 XFAIL，不判红；键真出现了 → XPASS 判红，并把「请摘掉这条
    #       xfail 标记」写进错误行。单向静默不算修好（review-4 C1 的第 2 条要求）。
    #   标记怎么摘：ce405c93 落地、这一项翻红 XPASS 时，把 EXPECT_MISS_LAYER 改成 False 即可，
    #   那之后走 check(...) 正判，缺键即红。
    EXPECT_MISS_LAYER = True
    _END_REQ = ("ts", "phase", "verb", "state", "ms", "pid", "trace", "seq")
    if not ends:
        check(False, "有 end 行可判 layer 键", "new=%s" % [d.get("seq") for d in new])
    _end_bad = [(d.get("seq"), [k for k in _END_REQ if k not in d or d.get(k) in (None, "")])
                for d in ends if [k for k in _END_REQ if k not in d or d.get(k) in (None, "")]]
    check(not _end_bad, "end 行其余字段（ts/phase/verb/state/ms/pid/trace/seq）齐全且非空",
          "坏行=%s" % _end_bad)
    _miss_layer = [d.get("seq") for d in ends if "layer" not in d]
    if EXPECT_MISS_LAYER:
        if _miss_layer:
            CNT["xfail"] += 1
            notes.append({
                "id": "xfail/layer-key",
                "reason": "预期失败：end 行缺 layer 键 seq=%s —— layer 的**写入侧**欠节点 ce405c93；"
                          "由 ce405c93 落地时的修复者摘掉本文件里的 EXPECT_MISS_LAYER"
                          "（本项届时会判红 XPASS 来提醒他）" % _miss_layer,
            })
            print("XFAIL end 行都带 layer 键（没有就 null）  | 缺键=%s → 欠 ce405c93" % _miss_layer)
        else:
            # 期望缺、实际不缺 = XPASS：必须判红，否则标记永远没人摘。
            CNT["xpass"] += 1
            CNT["fail"] += 1
            msg = ("XPASS end 行都带 layer 键：layer 已出现在 seq=%s —— layer 已出现，"
                   "请摘掉这条 xfail 标记（测试_事件流.py:140 的 EXPECT_MISS_LAYER 改成 False）"
                   % [d.get("seq") for d in ends])
            print("FAIL  " + msg)
            fails.append("XPASS：layer 已出现，请摘掉 xfail 标记")
    else:
        check(not _miss_layer, "end 行都带 layer 键（没有就 null）", "缺键 seq=%s" % _miss_layer)
    filled = [d.get("seq") for d in new if isinstance(d.get("layer"), str)
              and d.get("layer") == "verb"]
    check(not filled, "账本里没有填充出来的 verb 层（m4：缺层就 null，不拿 verb 顶）",
          "seq=%s" % filled)
    check(all(d.get("layer") is None or d.get("layer") in
              ("web", "name", "template", "ocr", "tier", "act", "verb")
              for d in ends if "layer" in d),
          "layer 取值只能是真层名或 null", "layer=%s" % [d.get("layer") for d in ends])


# ---------- 2. 强杀后重跑：seq 续号、已写行不丢 ----------
def case_kill(env):
    before = ev_lines()
    n0, s0 = len(before), last_seq(before)
    p = subprocess.Popen([PY, SPINE, "wait", "--seconds", "6"], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8",
                         errors="replace", env=env)
    rows = []
    t_end = time.time() + 20
    while time.time() < t_end:
        rows = ev_lines()
        if len(rows) > n0:
            break
        time.sleep(0.05)
    started = len(rows) > n0
    check(started, "强杀前 start 行已可读（一行一落）",
          "等待 20s 内没看到新行：%s" % (rows[-1:] if rows else None))
    # 强杀：taskkill /F（不给它机会收尾）
    subprocess.run(["taskkill", "/F", "/PID", str(p.pid)], capture_output=True)
    try:
        p.wait(timeout=10)
    except Exception:
        pass
    killed_rows = ev_lines()
    got = killed_rows[n0:]
    check(len(got) == 1 and got[0].get("phase") == "start",
          "被强杀的进程只留下 start 一行（没写 end，也没写半截行）", "got=%s" % got[:2])
    check(len(killed_rows) >= n0 + 1, "强杀后已写行一条不丢", "行数 %d → %d" % (n0, len(killed_rows)))
    # 重跑：seq 从上次最大值 +1 继续
    smax = last_seq(killed_rows)
    rc, out = run([PY, SPINE, "status"], timeout=120, env=env)
    after = ev_lines()
    new2 = after[len(killed_rows):]
    check(rc == 0 and len(new2) == 2, "重跑 status 追加 2 行", "rc=%s 新行=%d %s" % (rc, len(new2), out[:120]))
    check([d.get("seq") for d in new2] == [smax + 1, smax + 2],
          "重跑 seq 从上次最大值 +1 继续（%d → %d）" % (smax, smax + 1),
          "实际=%s" % [d.get("seq") for d in new2])
    # 本次运行写下的整段 seq：从进场时的最大值 +1 起，连续、无洞、无重复
    # （只看本次这一段：交付文件上还留着更早的运行记录，全文件比对会把别人的行算进来）
    myseq = [d.get("seq") for d in after[BASE_N:] if isinstance(d.get("seq"), int)]
    check(myseq == list(range(BASE_SEQ + 1, BASE_SEQ + 1 + len(myseq))),
          "本次运行写入的 seq 连续无序（%d 起，共 %d 行）" % (BASE_SEQ + 1, len(myseq)),
          "实际=%s" % myseq)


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
        "import sys, os, time\n"
        "sys.path.insert(0, r'%s')\n"
        "import 事件流 as E\n"
        "E.emit('start', '__probe')\n"
        "open(r'%s','w').write('ready')\n"
        "time.sleep(3)\n" % (os.path.dirname(SPINE), marker)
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


def prod_snapshot():
    """生产账本的指纹（行数 / 字节 / sha256 / 最后 seq）——只读，一个字节都不写。"""
    try:
        raw = open(PROD_EV, "rb").read()
    except OSError:
        return None
    try:
        tail = json.loads(raw.decode("utf-8", "replace").strip().splitlines()[-1])
        last = int(tail.get("seq") or 0)
    except Exception:
        last = None
    import hashlib
    return {"lines": raw.count(b"\n") + (0 if raw.endswith(b"\n") or not raw else 1),
            "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "last_seq": last}


def main():
    mode = ""
    if "--变异" in sys.argv:
        i = sys.argv.index("--变异")
        mode = sys.argv[i + 1] if i + 1 < len(sys.argv) else "noflush"
    global BASE_N, BASE_SEQ
    os.makedirs(TMP, exist_ok=True)
    prod0 = prod_snapshot()
    _base = ev_lines()
    BASE_N, BASE_SEQ = len(_base), last_seq(_base)
    env = dict(ENV)
    if mode:
        env["SPINE_EV_MUT"] = mode
        print("=== 变异档：%s（预期测试变红、退出码 1）===" % mode)
    print("临时账本：%s（%d 行起）" % (EV, BASE_N))
    ensure_plan()
    case_plan(env)
    case_kill(env)
    case_live_read(env)

    # 2026-12-13（fix-2 / C5）：跑完必须证「生产账本一个字节没动」
    prod1 = prod_snapshot()
    check(prod0 is not None and prod0 == prod1,
          "生产账本 运行\\事件流.jsonl 跑前跑后完全一致（行数/字节/sha256/最后 seq）",
          "跑前=%s 跑后=%s" % (prod0, prod1))
    check(prod1 is not None and prod1["lines"] > 0,
          "生产账本仍然存在且非空（没被测试改名/截断）", "prod=%s" % (prod1,))

    if notes:
        print("\nxfail（预期失败，不判红，归别的节点）：")
        for s in notes:
            if isinstance(s, dict):
                print("  · [%s] %s" % (s.get("id"), s.get("reason")))
            else:
                print("  · " + s)
    # 2026-12-13（fix-4 / review-4 C1）：四个计数一起报，XPASS 必须是 0 才算绿。
    print("\n计数：PASS %d  FAIL %d  XFAIL %d  XPASS %d"
          % (CNT["pass"], CNT["fail"], CNT["xfail"], CNT["xpass"]))
    if mode:
        if fails:
            print("\n变异档 %s：测试变红（预期）—— 失败 %d 项" % (mode, len(fails)))
            return 1
        print("\n变异档 %s：测试没变红 —— 变异未被发现，测试无效" % mode)
        return 2
    if fails:
        print("\n红：%d 项没过" % len(fails))
        return 1
    print("\n绿：全部判据通过（6 行 / seq 连续 / start-end 交替 / state 合法 / ≥3 true / "
          "end 其余字段齐全 / 强杀续号 / 一行一落；XFAIL %d 项归 ce405c93、XPASS 0）"
          % CNT["xfail"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
