r"""随机链实验.py —— 给「连续动作链」造断链样本（t11 / captain m00872）。

为什么要它：序列统计现在只有 3 条自检序列、全成功 = 空结果。链级成功率要能说明问题，
必须主动造失败：每步之间随机注入一次扰动（等待/切前台/遮挡窗/最小化还原/她动了键鼠），
看整弧断在第几步、断点后还能不能从断点续跑。

纪律（captain 定的）：
  · 每轮都走 弧.py 的 seq 管道，不另写落盘（弧.py 逐步落 arc_step / 链断落 arc_break）；
  · 只在让位闸 ok 时动手，任一步闸不放行就整轮停并记 phase；
  · 无人值守长跑必须先拿时间窗（--real 才真动手，默认 --dry-run）。

用法：
  python 随机链实验.py --dry-run                 # 只打印计划，不动键鼠
  python 随机链实验.py --dry-run --rounds 3
  python 随机链实验.py --real --rounds 3 --max-minutes 25   # 拿到时间窗再跑
"""
import os
import sys
import json
import time
import random
import argparse
import subprocess
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
ENV = dict(os.environ)
ENV["PYTHONIOENCODING"] = "utf-8"
NO_WIN = 0x08000000
ARCS = os.path.join(HERE, "弧.json")
OUT = os.path.join(HERE, "_研究", "随机链实验_plan.json")
# 结果只追加、不覆盖（2026-11-24 captain：一条小跑把 35 序列的完整结果覆盖了，
# verifier 溯源直接断掉）。每次一跑一个新文件，文件名带 tag，另维护 index.jsonl。
OUTDIR = os.path.join(HERE, "_研究", "results")


def _result_path(tag, out=None):
    if out:
        return out if os.path.isabs(out) else os.path.join(OUTDIR, out)
    return os.path.join(OUTDIR, "随机链实验_%s.json" % tag)


def verify_result(path):
    """复算 sha256：把 sha256 字段置空后按 indent=1 重新序列化，与文件里的值比。"""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    stored = d.get("sha256") or ""
    d["sha256"] = ""
    chk = hashlib.sha256(json.dumps(d, ensure_ascii=False, indent=1).encode("utf-8")).hexdigest()
    return stored == chk, stored, chk


def _write_result(path, res):
    """写结果并自校验：sha256 算的是「sha256 字段置空」时的 JSON 文本，可复算（verify_result）。"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    body = dict(res)
    body["sha256"] = ""
    h = hashlib.sha256(json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8")).hexdigest()
    body["sha256"] = h
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(body, ensure_ascii=False, indent=1) + "\n")
    return h


def _index_append(res, path, h):
    idx = os.path.join(OUTDIR, "index.jsonl")
    ok = sum(1 for s in res.get("seqs", []) if s.get("rc") == 0)
    try:
        rel = os.path.relpath(path, HERE)
    except Exception:
        rel = path
    line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "tag": res.get("tag"),
            "file": rel, "sequences": len(res.get("seqs", [])),
            "ok": ok, "elapsed_s": res.get("elapsed_s"), "phase": res.get("phase"),
            "sha256": h, "kinds": res.get("kinds"), "arcs": res.get("arcs")}
    try:
        with open(idx, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:
        pass

# 去掉会碰她账号 / 发帖的弧（投稿前体检、auto B站/douyin、打开投稿页、发布前闸），
# 也去掉只是纯读的 1 步自检（没有链可断）。
CANDIDATES = [
    "打开计算器（自检用）", "计算器按键序列（自检键位）", "记事本窗口按钮（语义自检）",
    "靶窗窗口按钮（语义自检）", "打字到当前焦点", "连续滚轮（刷内容）",
    "打开剪映", "打开 Photoshop", "打开 Blender", "训练: SAI2", "训练: xTool Studio", "训练: 豆包",
]
KINDS = ["wait", "fgswitch", "occlude", "minmax", "poke"]
WEIGHTS = [3, 2, 1, 1, 2]
# 2026-11-24（t14）：四档「真阻断」，默认不进随机轮转（会开窗/卡窗/留弹窗），
# 用 --kinds popup_msgbox,... 显式选。每一档都对应 突发阻挡.py 的一个分类。
BLOCK_KINDS = ["popup_msgbox", "popup_save", "hung", "occlude_cover"]
SPAWNED = []   # 本轮扰动拉起的进程，序列结束后统一收（不让它们留在她屏幕上）


def _find_by_pid(pid):
    """按 pid 找它的顶层可见窗口。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    hits = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
            hits.append(h)
        return True
    u.EnumWindows(cb, 0)
    return hits[0] if hits else 0


SPAWN_FILE = os.path.join(HERE, "_研究", "随机链实验_spawned.json")


def _spawn_record(pid):
    """把扰动能拉起的进程 pid 落盘。
    2026-11-24 修的坑：--inject 是 弧.py 用 subprocess 单独起的进程，SPAWNED 只活在它自己
    内存里，跑到 run_real 的 cleanup_spawned() 时列表早空了（实测残留 2→5 个框）。
    改成落盘，cleanup 读盘杀。"""
    try:
        cur = []
        if os.path.exists(SPAWN_FILE):
            with open(SPAWN_FILE, encoding="utf-8") as f:
                cur = json.load(f) or []
        cur.append(int(pid))
        with open(SPAWN_FILE, "w", encoding="utf-8") as f:
            json.dump(cur, f)
    except Exception:
        pass


def cleanup_spawned():
    pids = list(SPAWNED)
    try:
        if os.path.exists(SPAWN_FILE):
            with open(SPAWN_FILE, encoding="utf-8") as f:
                pids += json.load(f) or []
    except Exception:
        pass
    try:
        if os.path.exists(SPAWN_FILE):
            os.remove(SPAWN_FILE)
    except Exception:
        pass
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                           creationflags=NO_WIN, timeout=15)
        except Exception:
            pass
    SPAWNED.clear()


def log(s):
    print(s, flush=True)


def load_arcs():
    with open(ARCS, encoding="utf-8") as f:
        return {a["name"]: a for a in json.load(f).get("arcs", [])}


def gate_ok(wait_s=6):
    """让位闸：她在动键鼠就不动手（与 弧.py 同一把闸）。"""
    for i in range(max(1, int(wait_s))):
        r = subprocess.run([PY, os.path.join(HERE, "闸门.py"), "check"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=ENV, creationflags=NO_WIN, timeout=20)
        if r.returncode == 0:
            return True
        time.sleep(1)
    return False


def build_plan(rounds, arcs_filter=None, seed=20261124, kinds=None):
    arcs = load_arcs()
    names = [n for n in CANDIDATES if n in arcs]
    if arcs_filter:
        names = [n for n in names if n in arcs_filter]
    rnd = random.Random(seed)
    plan = []
    for r in range(rounds):
        order = names[:]
        rnd.shuffle(order)
        for n in order:
            steps = arcs[n].get("steps", [])
            gaps = max(0, len(steps) - 1)
            if kinds:
                ks = rnd.choices(kinds, k=gaps)
            else:
                ks = rnd.choices(KINDS, weights=WEIGHTS, k=gaps)
            plan.append({"round": r + 1, "arc": n, "steps": len(steps), "perturb": ks,
                         "perturb_at": list(range(2, len(steps) + 1))})
    return plan


def summarize_plan(plan):
    steps = sum(p["steps"] for p in plan)
    from collections import Counter
    kc = Counter(k for p in plan for k in p["perturb"])
    arcs = sorted({p["arc"] for p in plan})
    log("【计划】序列 %d 条 ｜ 唯一弧 k=%d ｜ 总步数 %d ｜ 扰动注入 %d 次" %
        (len(plan), len(arcs), steps, sum(kc.values())))
    log("扰动分布：" + " / ".join("%s %d" % (k, kc.get(k, 0)) for k in KINDS + BLOCK_KINDS))
    log("弧：" + "、".join(arcs))
    # 粗估：代码步 ~1s/步，点击步 ~1.5s，扰动 ~0.8s/次
    est = steps * 1.3 + sum(kc.values()) * 0.8
    log("粗估时长 ≈ %.0f 秒（%.1f 分钟）；--real 还受 --max-minutes 硬截" % (est, est / 60.0))
    for p in plan[:6]:
        log("  #%d %s（%d 步）扰动@步 %s = %s" % (p["round"], p["arc"], p["steps"], p["perturb_at"], p["perturb"]))
    if len(plan) > 6:
        log("  …（其余 %d 条见 %s）" % (len(plan) - 6, OUT))


def enum_windows():
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    out = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h) and u.GetWindowTextLengthW(h) > 0:
            n = u.GetWindowTextLengthW(h) + 1
            b = ctypes.create_unicode_buffer(n)
            u.GetWindowTextW(h, b, n)
            out.append((h, b.value))
        return True
    u.EnumWindows(cb, 0)
    return out


def inject(kind, step):
    """执行一次扰动；返回 (ok, why)。不抛——扰动失败也要把链跑下去。"""
    import 真实事件 as ev
    t0 = time.time()
    why = ""
    ok = True
    try:
        if kind == "wait":
            d = random.uniform(0.0, 1.5); time.sleep(d); why = "wait %.0fms" % (d * 1000)
        elif kind == "fgswitch":
            ws = [w for w in enum_windows() if w[1] not in ("", "Program Manager")]
            if ws:
                h, t = random.choice(ws)
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(h)
                why = "切前台 → " + t[:40]
                time.sleep(0.25)
            else:
                why = "没有可切的前台窗"
        elif kind == "occlude":
            p = subprocess.Popen(["notepad.exe"], creationflags=NO_WIN)
            time.sleep(0.6)
            try:
                p.kill()
            except Exception:
                pass
            why = "遮挡窗 notepad 开关一次"
        elif kind == "minmax":
            ws = [w for w in enum_windows() if w[1] not in ("", "Program Manager")]
            if ws:
                import ctypes
                h, t = random.choice(ws)
                u = ctypes.windll.user32
                u.ShowWindow(h, 6)   # SW_MINIMIZE
                time.sleep(0.35)
                u.ShowWindow(h, 9)   # SW_RESTORE
                why = "最小化/还原 " + t[:40]
            else:
                why = "没有可最小化的窗口"
        elif kind == "poke":
            import 动作_本地 as motor
            rc, out = motor.run_cli(["-Action", "move", "-X", "60", "-Y", "60"])
            ok = rc == 0
            why = "移光标(触发让位闸) rc=%d %s" % (rc, str(out)[:60])
        elif kind == "popup_msgbox":
            # 未知 #32770，只有一个「确定」——期望 突发阻挡 按 ENTER 关掉、链继续
            pr = subprocess.Popen([PY, os.path.join(HERE, "_研究", "阻挡靶子.py"), "msgbox",
                                   "--title", "SPINE-TEST-POPUP", "--text", "随机链扰动：未知提示框",
                                   "--buttons", "ok"], creationflags=NO_WIN)
            _spawn_record(pr.pid)
            time.sleep(0.9)
            why = "未知提示框 pid=%d" % pr.pid
        elif kind == "popup_save":
            # 应用确认框（是/否 两个按钮）——期望 突发阻挡 判成 app_confirm：绝不自动点、停链。
            # 2026-11-24 试过真记事本未保存框：Win11 记事本是单实例，notepad.exe 起的新进程
            # 会立刻退出、把文件塞进已有实例的新标签，_find_by_pid 拿不到窗口（实测 10/10「没等到窗口」），
            # 所以改用同形态的 MessageBoxW(MB_OKCANCEL)：形态一致（肯定+否定按钮），可复现。
            pr = subprocess.Popen([PY, os.path.join(HERE, "_研究", "阻挡靶子.py"), "msgbox",
                                   "--title", "SPINE-TEST-CONFIRM", "--text", "未保存的更改，是否保存？",
                                   "--buttons", "okcancel"], creationflags=NO_WIN)
            _spawn_record(pr.pid)
            time.sleep(0.9)
            why = "应用确认框(是/否) pid=%d" % pr.pid
        elif kind == "hung":
            pr = subprocess.Popen([PY, os.path.join(HERE, "_研究", "阻挡靶子.py"), "hung", "--seconds", "6"],
                                  creationflags=NO_WIN)
            _spawn_record(pr.pid)
            time.sleep(1.0)
            why = "靶窗卡 6s pid=%d" % pr.pid
        elif kind == "occlude_cover":
            pr = subprocess.Popen([PY, os.path.join(HERE, "_研究", "阻挡靶子.py"), "occluder"],
                                  creationflags=NO_WIN)
            _spawn_record(pr.pid)
            time.sleep(0.8)
            why = "遮挡窗盖住落点 pid=%d" % pr.pid
        else:
            why = "未知扰动 " + kind
    except Exception as e:
        ok = False
        why = "扰动异常 %r" % (e,)
    ms = (time.time() - t0) * 1000
    ev.record("arc_perturb", why[:40], None, None, None, None, None,
              {"perturb": kind, "step": step}, None, ok, why, ms, phase="closed")
    log("    扰动 %-9s %5.0fms %s" % (kind, ms, why[:70]))
    return ok, why


def last_break_step(seq_hint=""):
    """从今天的 真实事件 里找最近一条 arc_break，返回断点步号。"""
    d = os.path.join(os.path.dirname(HERE), "..", "训练", "ui-detect", "真实事件", time.strftime("%Y%m%d"))
    p = os.path.join(HERE, "..", "..", "..", "训练", "ui-detect", "真实事件", time.strftime("%Y%m%d"), "events.jsonl")
    p = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(HERE)), "训练", "ui-detect", "真实事件",
                                     time.strftime("%Y%m%d"), "events.jsonl"))
    if not os.path.exists(p):
        return 0
    step = 0
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if e.get("kind") == "arc_break" and (not seq_hint or str(e.get("seq", "")).startswith(seq_hint)):
                    step = int(e.get("step") or 0) or step
    except Exception:
        pass
    return step


def run_real(plan, max_minutes=25, out=None, tag=None):
    t_start = time.time()
    deadline = t_start + max_minutes * 60
    res = {"tag": tag or time.strftime("%Y%m%d-%H%M%S"), "plan_sequences": len(plan), "phase": "running",
           "seqs": [], "kinds": sorted(set(k for p in (plan or []) for k in (p.get("perturb") or []))),
           "arcs": sorted(set(p.get("arc") for p in (plan or [])))}
    path = _result_path(res["tag"], out)
    for p in plan:
        if time.time() > deadline:
            res["phase"] = "time_cap"
            log("到 --max-minutes 上限，停。")
            break
        if not gate_ok(6):
            res["phase"] = "gate_blocked"
            log("让位闸不放行（她正在用键鼠），整轮停：%s" % p["arc"])
            break
        env = dict(ENV)
        env["SPINE_PERTURB_CMD"] = os.path.abspath(__file__)
        env["SPINE_PERTURB_PLAN"] = ",".join(p["perturb"])
        env["SPINE_EVENT_LOG"] = "1"
        t0 = time.time()
        log("== 第%d轮 %s（%d 步，扰动 %s）" % (p["round"], p["arc"], p["steps"], ",".join(p["perturb"])))
        r = subprocess.run([PY, os.path.join(HERE, "弧.py"), p["arc"]],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, creationflags=NO_WIN, timeout=max(120, p["steps"] * 60))
        rc = r.returncode
        rec = {"round": p["round"], "arc": p["arc"], "steps": p["steps"], "rc": rc,
               "ms": (time.time() - t0) * 1000, "perturb": p["perturb"], "resume": None}
        log("   整弧 rc=%d %.1fs" % (rc, rec["ms"] / 1000.0))
        if rc != 0:
            b = last_break_step(p["arc"])
            rec["break_step"] = b
            log("   断在第 %d 步 → 重定位后续跑（先确认前序状态；不重放扰动）" % b)
            # 断链时的扰动窗是我们自己开的（记事本/靶窗/遮挡窗），续跑前先收掉，
            # 否则它会一直挡着，重定位永远失败——这不是「续跑」的语义问题。
            cleanup_spawned()
            if b:
                # 2026-11-24（captain）：原来把 env 整个复制过去，扰动按固定索引在同一步重放，
                # 13/13 必再断。续跑要从干净的 ENV 起，交给 弧.py 的 plan_resume() 决定从哪步接。
                env2 = dict(ENV)
                env2["SPINE_ARC_FROM"] = str(max(1, b))
                env2["SPINE_EVENT_LOG"] = "1"
                t1 = time.time()
                r2 = subprocess.run([PY, os.path.join(HERE, "弧.py"), p["arc"]],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                                    env=env2, creationflags=NO_WIN, timeout=max(120, p["steps"] * 60))
                reloc = ""
                for ln in (r2.stdout or "").splitlines():
                    if "续跑重定位" in ln:
                        reloc = ln.strip()
                rec["resume"] = {"from": b, "rc": r2.returncode,
                                 "ms": (time.time() - t1) * 1000, "relocate": reloc,
                                 "tail": [x.strip()[:120] for x in (r2.stdout or "").strip().splitlines()[-8:]]}
                log("   续跑 rc=%d ｜ %s" % (r2.returncode, reloc or "（没有重定位日志）"))
                try:
                    import 真实事件 as ev
                    ev.record("arc_resume", p["arc"], None, None, None, None, None,
                              {"break_step": b, "rc": r2.returncode, "relocate": reloc},
                              None, r2.returncode == 0, reloc or "", rec["resume"]["ms"], phase="closed")
                except Exception:
                    pass
        cleanup_spawned()
        res["seqs"].append(rec)
        _write_result(path, res)          # 中途快照也写本次自己的文件，不碰别人的
    if res["phase"] == "running":
        res["phase"] = "done"
    res["elapsed_s"] = round(time.time() - t_start, 1)
    h = _write_result(path, res)
    _index_append(res, path, h)
    log("【完成】phase=%s 序列 %d 条 用时 %.0fs → %s ｜ sha256=%s"
        % (res["phase"], len(res["seqs"]), res["elapsed_s"], path, h[:16]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inject", default="")
    ap.add_argument("--step", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--arcs", default="")
    ap.add_argument("--seed", type=int, default=20261124)
    ap.add_argument("--max-minutes", type=float, default=25)
    ap.add_argument("--out", default="", help="结果写到哪里（相对路径放 _研究\results\）；默认按 tag 命名")
    ap.add_argument("--kinds", default="", help="逗号分隔；不给=原来五档随机，给了就只在这些档里轮转（可含 %s）"
                    % ",".join(BLOCK_KINDS))
    ap.add_argument("--verify", default="", help="只校验某个结果文件的 sha256，不跑实验")
    a = ap.parse_args()
    if a.verify:
        ok, stored, chk = verify_result(a.verify)
        log("sha256 %s ｜ 文件内 %s ｜ 复算 %s" % ("match" if ok else "MISMATCH", stored[:16] + "…", chk[:16] + "…"))
        return 0 if ok else 1
    if a.inject:
        inject(a.inject, a.step)
        return 0
    filt = [x.strip() for x in a.arcs.split(",") if x.strip()]
    ks = [x.strip() for x in a.kinds.split(",") if x.strip()]
    bad = [x for x in ks if x not in KINDS + BLOCK_KINDS]
    if bad:
        log("未知扰动档：%s（可用：%s）" % (",".join(bad), ",".join(KINDS + BLOCK_KINDS)))
        return 2
    plan = build_plan(a.rounds, filt, a.seed, ks or None)
    # 计划也按 tag 落盘：原来固定写 _研究\\随机链实验_plan.json，一次 dry-run 就会把
    # 正在跑的（或刚跑完的）那一轮的计划覆盖掉，溯源同样会断。
    tag = time.strftime("%Y%m%d-%H%M%S")
    plan_path = os.path.join(OUTDIR, "随机链实验_plan_%s.json" % tag)
    os.makedirs(OUTDIR, exist_ok=True)
    with open(plan_path, "w", encoding="utf-8") as f:
        json.dump({"tag": tag, "seed": a.seed, "rounds": a.rounds, "plan": plan}, f, ensure_ascii=False, indent=1)
    log("计划 → %s" % plan_path)
    summarize_plan(plan)
    if a.real:
        run_real(plan, a.max_minutes, a.out or None, tag=tag)
    else:
        log("【dry-run】只打印计划，没有动键鼠。真跑：python 随机链实验.py --real --rounds N --max-minutes M")
    return 0


if __name__ == "__main__":
    sys.exit(main())
