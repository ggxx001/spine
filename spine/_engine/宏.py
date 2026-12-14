# 生成物，勿手改；源=工具/界面反射/宏.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
r"""宏.py —— 从真实执行记录里挖「值得编译成宏」的序列，并把弧的动手步骤编译成 ops 批。

    python 宏.py mine   [--min-runs 2] [--out 交接\脊髓-宏候选-YYYYMMDD.md]
    python 宏.py list
    python 宏.py compile --arc "打开计算器（自检用）" [--out 宏\xxx.ops.json] [--dry]
    python 宏.py library list|show|check|add --file|compile --arc|run --id [--dry]

只读：mine 不改任何引擎文件；compile 只写 宏\ 目录下的 ops 文件；
library 只写 宏\ 下的模板/索引，不改引擎文件（弧.py / 脊髓统.py）。
判据来自 PACE（arXiv:2610.02932）：payback 2–16 次复用才值得编译。
"""
import argparse, contextlib, glob, io, json, os, re, statistics, subprocess, sys, tempfile, time

SP = os.path.dirname(os.path.abspath(__file__))
import 子进程尾 as _尾  # 债 flow-subprocess-json-tail-parse-dup：stdout 末个 JSON 回执只在这一处解析
RE = os.path.join(os.path.join(BASE), "训练", "ui-detect", "真实事件")
ARCF = os.path.join(SP, "弧.json")
OUTD = os.path.join(SP, "宏")
# 2026-12-13（flow-danger-verb-lists-divergent）：写/危险/可重做只查 动词属性.py，本文件不再自带名单。
# 宏.py 会被别的模块按不同 cwd import，所以先把本目录压进 sys.path（幂等），否则找不到叶子表。
if SP not in sys.path:
    sys.path.insert(0, SP)
import 动词属性 as _动词属性
ACT_VERBS = tuple(_动词属性.act_verbs())   # 原硬编码九项 (click,key,type,scroll,drag,hover,rclick,dbl,msg)，改后由表派生


def verb_attrs(verb):
    """动词属性（write/danger/idempotent/act/step）——转发 动词属性.py，与 任务/序列 同一份。"""
    return _动词属性.attrs(verb)

# ==== 恢复链（2026-11-28 recovery）：失败分类→策略→放弃，失败路径接上 恢复.py ====
try:
    import 恢复 as _恢复
except Exception:
    _恢复 = None


def _recover_receipt(ev, kind, st_text, reason, target=None, step=None, evidence_path=""):
    """宏失败收口：返回一条恢复回执 dict（分类/策略/放弃），由调用方并入打印。"""
    if _恢复 is None:
        return None
    cls = _恢复.classify(ev)
    pol = _恢复.retry_policy(cls, kind, st_text)
    return _恢复.receipt(cls, ok=False, reason=reason, next=" → ".join(pol["plan"]),
                         evidence_path=evidence_path or ev.get("evidence_dir") or "",
                         human_required=pol["human_required"], target=target, step=step, kind=kind, tracker=None)


def _rows():
    out = []
    for f in glob.glob(os.path.join(RE, "**", "events.jsonl"), recursive=True):
        for L in open(f, encoding="utf-8", errors="replace"):
            L = L.strip()
            if not L:
                continue
            try:
                out.append(json.loads(L))
            except Exception:
                pass
    return out


def _chains(rows):
    g = {}
    for r in rows:
        s = r.get("seq") or ""
        if not s:
            continue
        g.setdefault(s, []).append(r)
    chains = []
    for s, rs in g.items():
        rs.sort(key=lambda x: x.get("step") or 0)
        steps = [r for r in rs if r.get("kind") == "arc_step"]
        if not steps:
            continue
        name = s.split("#")[0]
        breaks = [r for r in rs if r.get("kind") == "arc_break"]
        ok_steps = [r for r in steps if r.get("ok")]
        total_ms = sum((r.get("ms") or 0) for r in steps)
        chains.append({"seq": s, "name": name, "steps": len(steps),
                       "ok_all": len(ok_steps) == len(steps) and not breaks,
                       "break_step": (breaks[0].get("step") if breaks else None),
                       "ms": total_ms, "whys": [str(r.get("why") or "")[:40] for r in steps],
                       "phase": steps[0].get("phase")})
    return chains


def _arc_names():
    try:
        d = json.load(open(ARCF, encoding="utf-8"))
        arcs = d.get("arcs", d if isinstance(d, list) else [])
        return {a.get("name"): a for a in arcs}
    except Exception:
        return {}


def mine(min_runs=2, out=None):
    rows = _rows()
    chains = _chains(rows)
    by_name = {}
    for c in chains:
        by_name.setdefault(c["name"], []).append(c)
    arcs = _arc_names()
    lines = ["# 脊髓 · 宏候选（只读挖掘）", "",
             "来源：%s 的 %d 条真实事件、%d 个序列、%d 次弧运行。" % (RE, len(rows), len(chains), len(chains)),
             "判据：PACE（arXiv:2610.02932）payback 2–16 次复用才值得编译；<2 次不编，>16 次优先编。", "",
             "| 序列 | 跑过 | 成功跑完 | 整链成功率 | p50 链耗时 | 断点步 | 已有弧 | 判据 |",
             "| --- | ---: | ---: | ---: | ---: | --- | --- | --- |"]
    verdicts = {"skip": 0, "candidate": 0, "mature": 0, "broken": 0}
    cand = []
    for name, cs in sorted(by_name.items(), key=lambda kv: -len(kv[1])):
        runs = len(cs)
        ok_runs = sum(1 for c in cs if c["ok_all"])
        okr = ok_runs / runs
        p50 = statistics.median([c["ms"] for c in cs]) if cs else 0
        breaks = [c["break_step"] for c in cs if c["break_step"] is not None]
        bstep = ("第 %d 步 ×%d" % (statistics.mode(breaks), breaks.count(statistics.mode(breaks)))) if breaks else "—"
        has_arc = "是" if name in arcs else "**否**"
        # PACE 的 payback 只算「成功跑完」的次数：反复失败的序列不该被编译，
        # 编译只会把失败固化成一个更快失败。所以先判 broken，再看成功次数。
        if ok_runs == 0:
            v = "broken"
        elif ok_runs > 16:
            v = "mature"
        elif ok_runs >= min_runs:
            v = "candidate"
        else:
            v = "skip"
        verdicts[v] += 1
        tag = {"mature": "优先编译", "candidate": "可编", "skip": "成功样本不足",
               "broken": "**别编·先修**"}[v]
        lines.append("| %s | %d | %d | %.0f%% | %dms | %s | %s | %s |" % (
            name, runs, ok_runs, okr * 100, p50, bstep, has_arc, tag))
        if v not in ("skip", "broken"):
            cand.append({"name": name, "runs": runs, "ok_rate": round(okr, 3),
                         "p50_ms": int(p50), "break_step": bstep,
                         "has_arc": name in arcs, "steps": cs[0]["steps"],
                         "ok_runs": ok_runs, "whys": cs[0]["whys"],
                         "payback": ok_runs - 1, "verdict": v})
    lines += [""];
    lines += ["合计：优先编译 %d 条、可编 %d 条、成功样本不足 %d 条、**反复失败该先修 %d 条**。" % (
        verdicts["mature"], verdicts["candidate"], verdicts["skip"], verdicts["broken"]),
              "", "## 下一步", "",
              "0. 表中「跑过很多但成功跑完很少」的是在反复失败——不编，先按断点步修（PACE 的 payback 只算成功复用）。",
        "1. 宏.py compile --arc <名字> --dry 把弧里的动手步骤编成一串 ops（一次进程、一次鉴权）。",
              "2. 只有「已有弧=是」且 verdict=candidate/mature 的才值得编；「已有弧=否」的先补弧定义。",
              "3. 编译产物带身份断言（窗口标题 + 控件名/坐标容差），运行时逐步对身份，对不上的那一步重新解析再点、不再整串失效。"]
    txt = "\n".join(lines) + "\n"
    if out:
        open(out, "w", encoding="utf-8").write(txt)
        print("written", out)
    else:
        print(txt)
    os.makedirs(OUTD, exist_ok=True)
    json.dump({"built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "chains": len(chains), "candidates": cand},
              open(os.path.join(OUTD, "宏候选.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0


def _step_to_op(st):
    do = (st.get("do") or "").lower()
    if do not in ACT_VERBS:
        return None
    op = {"do": do}
    for k in ("window", "name", "x", "y", "keys", "text", "dir", "direction", "amount", "count",
              "by", "rel", "button", "expect", "effect_px", "hwnd"):
        if k in st:
            op[k] = st[k]
    return op


def _arc_ops(name, window=None):
    """弧名 → (ops, skipped, arcs, near)。唯一实现（债 flow-macro-compile-duplicated，2026-12-14）。

    `compile_arc` 与 `_lib_compile` 原来各写一遍：取弧、判空、`_step_to_op` 过滤、窗口
    `setdefault`。两处跳过判定与产物字段一旦改一处就分叉。现在都从这里取；
    `_step_to_op` 每步只调一次（原来 ops 与 skipped 各算一遍）。
    找不到弧时返回 `(None, None, arcs, near)`，`near` 是名字前四字相近的候选。
    """
    arcs = _arc_names()
    a = arcs.get(name)
    if not a:
        near = [n for n in arcs if name and name[:4] in (n or "")]
        return None, None, arcs, near
    ops, skipped = [], []
    for st in (a.get("steps") or []):
        op = _step_to_op(st)
        if op is None:
            skipped.append(st.get("do"))
        else:
            ops.append(op)
    # 弧里每个动作都跑在「这条弧自己的窗口上下文」里，脊髓统的 CLI 不会继承这个上下文；
    # 编译时必须把窗口显式写进每个动作，否则 scroll/click 会以「缺 --window」被拒。
    if window:
        for op in ops:
            op.setdefault("window", window)
    return ops, skipped, arcs, None


def compile_arc(name, out=None, dry=False, window=None):
    ops, skipped, _arcs, near = _arc_ops(name, window)
    if ops is None:
        print(json.dumps({"ok": False, "why": "没有这条弧", "near": near}, ensure_ascii=False))
        return 2
    payload = {"arc": name, "ops": ops, "skipped": skipped,
               "note": "只编动手步骤；launch/wait_window/verify/close_window 这类等界面的事留在弧里做"}
    p = out or os.path.join(OUTD, ((name.replace("\\", "_").replace("/", "_")[:40]) or "arc") + ".ops.json")
    os.makedirs(OUTD, exist_ok=True)
    open(p, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1))
    res = {"ok": True, "arc": name, "n_ops": len(ops), "skipped": skipped, "path": p, "verbs": [o["do"] for o in ops]}
    if not ops:
        res["ok"] = False
        res["why"] = "这条弧全是等界面/校验步骤（launch/wait/verify），没有可编译的动手动作"
        print(json.dumps(res, ensure_ascii=False))
        return 2
    if dry:
        import subprocess
        # key/type 没有 --dry（真发键、真打字），所以含这两类动词时只做静态校验，绝不执行
        unsafe = [o["do"] for o in ops if o["do"] in ("key", "type", "msg", "drag")]
        if unsafe:
            # 2026-12-14 债 act-macro-dry-static-only：不再只给一句 mode——把「哪几步不可预演、
            # 为什么、能预演几步」列成显式清单，改一次参数不用先真跑一遍才知道覆盖到哪。
            _blocked = [{"i": i, "do": o.get("do"), "why": "该动词没有 --dry 语义（会真发键/真打字/真拖/发消息）"}
                        for i, o in enumerate(ops) if o.get("do") in ("key", "type", "msg", "drag")]
            res["dry_run"] = {"mode": "static_only",
                              "why": "含 %s，无 --dry 语义，不执行" % ",".join(sorted(set(unsafe))),
                              "n_ops": len(ops),
                              "not_previewable": _blocked,
                              "previewable_n": max(0, len(ops) - len(_blocked)),
                              "hint": "要整条预演：删掉/替换这些步再 dry；它们只能在真跑时验证"}
            print(json.dumps(res, ensure_ascii=False))
            return 0
        flat = []
        for o in ops:
            d = dict(o)
            # 注意：_ops_parse 会把键名前面加 "--"，所以这里只能写 dry，不能写 --dry
            d["dry"] = True
            flat.append(d)
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), "ops",
                            "--ops", json.dumps({"ops": flat}, ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        tail = (r.stdout or "").strip().splitlines()
        res["dry_run"] = {"rc": r.returncode, "out_tail": tail[-1][:600] if tail else "", "err": (r.stderr or "")[:300]}
        res["ok"] = (r.returncode == 0)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


# ---------------- 身份断言 + 直接发 ops ----------------
# 为什么：编成 ops 以后就不再「看」了，可窗口换了位置/换了缩放/换了控件，ops 会照着旧坐标点下去。
# 所以产物要带身份（窗口标题 + DPI + 每个动手目标的落点）。v2（逐步身份重定位）：run 逐步对身份，
# 对不上的那一步按名字重新解析改坐标再点，不再整串失效（弧本身还在，极端情况仍可回退跑慢的）。
# v3（句柄快路）：bake 顺带存每步句柄，run 用 click --handle --dry 快校（≈200ms），失效 --refind 1 按名字
# 重解析，再失败退回 resolve（v2 慢路）。SPINE_MACRO_HANDLE=0 可退回 v2 纯逐步重解析。
_CLICKY = ("click", "rclick", "dbl", "hover", "drag")
# 脊髓统里支持 --handle 的点击类动词（drag 不支持 --handle，走 v2 慢路）
_HANDLE_CLICKY = ("click", "rclick", "dbl", "hover")

def _env_on(name, default=True):
    """宏自己的开关口径（与 序列._env_flag 同一张真值表）：没设=默认；0/off/false/no=关；其余=开。

    2026-12-14（债 flow-config-scattered-env-reads）：原来三处各写各的（一处 `!= "0"`、
    一处 `== "1"`、一处 `!= "1"`），同一个「开」在不同变量上含义都不一样。
    """
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return bool(default)
    return str(v).strip().lower() not in ("0", "off", "false", "no")


def _env_float(name, default):
    """浮点型开关（如 SPINE_LOCK_WAIT_S）：设了就用，没设/解析不了用默认。"""
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return float(default)
    try:
        return float(v)
    except Exception:
        return float(default)


def _handle_mode():
    return _env_on("SPINE_MACRO_HANDLE", True)

def _dpi_scale():
    try:
        import ctypes
        u = ctypes.windll.user32
        try:
            v = u.GetDpiForSystem()
        except Exception:
            v = 96
        return round(int(v) / 96.0, 3)
    except Exception:
        return None

def _first_target(ops):
    for i, o in enumerate(ops):
        if o.get("do") in _CLICKY and (o.get("name") or (o.get("x") is not None and o.get("y") is not None)):
            return i, o
    return None, None

def _live_probe(op):
    """只问「它现在在哪」，不动鼠标、不过让位闸。

    有名字的用 目标.py resolve（纯解析，不碰鼠标）；只有坐标的退回 click --dry。
    用 resolve 的原因：窗口被别的窗口盖住时，click --dry 会以 point_on_window 被拒，
    那样身份断言就变成「窗口必须在最前面」——太苛刻，也不是身份问题。
    """
    import subprocess
    if op.get("name") and op.get("window"):
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(SP, "目标.py"), "resolve",
                            "--window", str(op["window"]), "--name", str(op["name"])],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        d = _尾.last_json(r.stdout) or {}
        cen = d.get("center") or d.get("at")
        return {"rc": r.returncode, "ok": bool(d.get("ok")), "at": cen, "rect": d.get("rect"),
                "why": d.get("why"), "ms": d.get("ms"), "via": "resolve"}
    args = [sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), op["do"]]
    for k, v in op.items():
        if k == "do":
            continue
        if v is True:
            args.append("--" + k)
        elif v not in (False, None):
            args += ["--" + k, str(v)]
    args.append("--dry")
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    d = _尾.last_json(r.stdout) or {}
    res = d.get("resolved") or {}
    return {"rc": r.returncode, "ok": bool(d.get("ok")), "at": d.get("at") or res.get("center"),
            "rect": res.get("rect"), "why": d.get("why"), "ms": d.get("ms")}

def _bake_probe(op):
    """bake 用：name+window 走 click --name --dry（只有 click 支持按名解析），顺带把句柄取回来存进身份。
    句柄与动词无关（存的是控件中心），所以硬编码 click 解析没问题。全程 --dry 不动鼠标。"""
    import subprocess
    if op.get("name") and op.get("window"):
        _args = [sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), "click",
                 "--name", str(op["name"]), "--window", str(op["window"]), "--dry"]
        if op.get("by"):
            _args += ["--by", str(op["by"])]  # 网页/Electron 目标必须显式 --by web，否则 auto 不走网页层
        r = subprocess.run(_args,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        d = _尾.last_json(r.stdout) or {}
        res = d.get("resolved") or {}
        return {"rc": r.returncode, "ok": bool(d.get("ok")), "at": d.get("at") or res.get("center"),
                "rect": res.get("rect"), "handle": d.get("handle"), "by": res.get("by"),
                "why": d.get("why"), "ms": d.get("ms"), "via": "click_dry"}
    return _live_probe(op)

def _probe_handle(op, handle, refind=False):
    """run 用句柄快校：<动词> --handle <h> --dry [--refind 1]，全程不动鼠标。
    成功返回 {ok,at,rect,...}；--refind 成功时 at 是新落点、resolved.rehandle="refind"。"""
    import subprocess
    args = [sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), op["do"],
            "--handle", str(handle), "--dry"]
    if refind:
        args += ["--refind", "1"]
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    d = _尾.last_json(r.stdout) or {}
    res = d.get("resolved") or {}
    return {"rc": r.returncode, "ok": bool(d.get("ok")), "at": d.get("at") or res.get("center"),
            "rect": res.get("rect"), "why": d.get("why"), "reason": d.get("reason"),
            "rehandle": res.get("rehandle"), "refind_why": d.get("refind_why"),
            "ms": d.get("ms"), "via": ("handle_refind" if refind else "handle")}

def _dist(a, b):
    if not a or not b:
        return None
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

def bake(path):
    payload = json.load(open(path, encoding="utf-8"))
    ops = payload.get("ops") or []
    # v2 逐步身份：给每个可探的点击类动作各烘一份落点，run 时逐步对上/重定位，不再只看第一个。
    baked_steps = []
    first_ok = None
    for i, op in enumerate(ops):
        if op.get("do") not in _CLICKY:
            continue
        if not (op.get("name") or (op.get("x") is not None and op.get("y") is not None)):
            continue
        live = _bake_probe(op)
        if not live.get("ok"):
            baked_steps.append({"index": i, "name": op.get("name"), "ok": False,
                                "why": (live.get("why") or "探不到落点")[:120]})
            continue
        st = {"index": i, "name": op.get("name"), "window": op.get("window"),
              "at": live.get("at"), "rect": live.get("rect"), "ok": True}
        if live.get("handle"):
            st["handle"] = live["handle"]
        if live.get("by"):
            st["by"] = live["by"]
        baked_steps.append(st)
        if first_ok is None:
            first_ok = st
    if first_ok is None:
        _n_clicky = sum(1 for op in ops if op.get("do") in _CLICKY)
        if _n_clicky:
            print(json.dumps({"ok": False, "why": "这条宏的点击动作都探不到落点（%d 个），无法做身份断言" % _n_clicky},
                             ensure_ascii=False))
            return 2
        # 2026-11-28：只读链（status/wait/verify 这类没有点击步骤）以前在这里被拒，
        # 于是「开工自检」这种最该常跑的链反而跑不了。现在允许：身份记空，run 不做点击断言。
        payload["identity"] = {
            "window": payload.get("window"), "dpi": _dpi_scale(), "steps": [],
            "baked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": "无点击动作：跳过身份断言（只读链）。run 仍会逐步核 expect/回执。",
        }
        open(path, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1))
        print(json.dumps({"ok": True, "baked": payload["identity"], "n_steps": 0, "n_ok": 0,
                          "note": "只读链：无点击步骤，identity.steps 为空"}, ensure_ascii=False))
        return 0
    payload["identity"] = {
        "window": first_ok.get("window") or payload.get("window"),
        "dpi": _dpi_scale(),
        "first_index": first_ok["index"], "first_name": first_ok.get("name"),
        "at": first_ok["at"], "rect": first_ok["rect"],
        "steps": baked_steps,
        "baked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "逐步身份：每个点击类动作各烘一份落点+句柄；run 用句柄快校（click --handle --dry），失效 --refind 1 按名字重解析，再失败退回 resolve。SPINE_MACRO_HANDLE=0 退回纯逐步重解析。DPI 弱校验（非 DPI 感知进程恒 1.0）。",
    }
    open(path, "w", encoding="utf-8").write(json.dumps(payload, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "baked": payload["identity"],
                      "n_steps": len(baked_steps),
                      "n_ok": sum(1 for s in baked_steps if s.get("ok"))}, ensure_ascii=False))
    return 0

def _iou(a, b):
    if not a or not b or len(a) < 4 or len(b) < 4:
        return None
    ax, ay, aw, ah = a[:4]; bx, by, bw, bh = b[:4]
    x1 = max(ax, bx); y1 = max(ay, by); x2 = min(ax + aw, bx + bw); y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = (x2 - x1) * (y2 - y1)
    return inter / float(aw * ah + bw * bh - inter)

def _ops_chain(c, ops):
    """2026-11-28：整条 ops 先一次发（快路、保持原子性）；失败后按 恢复 策略
    只重发「失败步及其之后」的后缀，不重跑前面的写操作。返回合并后的结果 dict。"""
    r = c.ops(ops)
    d2 = r.get("result") if isinstance(r.get("result"), dict) else r
    if not isinstance(d2, dict):
        return {"ok": False, "why": "ops 返回不是对象", "raw": str(r)[:300]}
    if d2.get("ok") or _恢复 is None:
        return d2
    merged = list(d2.get("steps") or [])
    tr = _恢复.Tracker()
    attempts = 0
    while True:
        if not merged:
            break
        last = merged[-1]
        k = int(last.get("i") or 0)
        if k >= len(ops):
            break
        op = ops[k] if isinstance(ops[k], dict) else {}
        ev = last.get("result") if isinstance(last.get("result"), dict) else {
            "ok": False, "why": last.get("why") or "", "effect": last.get("state")}
        cls = _恢复.classify(ev, kind=str(op.get("do") or ""))
        pol = _恢复.retry_policy(cls, str(op.get("do") or ""), json.dumps(op, ensure_ascii=False))
        tr.on_failure(cls, target=str(op.get("name") or "") or None)
        print("  恢复判定：%s / %s" % (cls, pol.get("why")), flush=True)
        if pol.get("human_required") or tr.should_give_up() or attempts >= int(pol.get("auto_retry") or 0):
            d2["recovery"] = {"cls": cls, "retries": attempts, "next": "give_up",
                              "reason": tr.give_up_reason or pol.get("why"),
                              "policy": pol.get("why"),
                              "tracker": {"consecutive": tr.consecutive, "total": tr.total,
                                          "gave_up": bool(tr.gave_up)}}
            break
        attempts += 1
        print("  第 %d 步失败 → 重发第 %d 步之后的后缀（第 %d 次重试）" % (k, k, attempts), flush=True)
        r2 = c.ops(ops[k:])
        d2b = r2.get("result") if isinstance(r2.get("result"), dict) else r2
        if not isinstance(d2b, dict):
            break
        # 这次重试会把第 k 步重跑：旧的失败记录换成新结果，别在 steps 里留两条 i=k
        while merged and int(merged[-1].get("i") or 0) == k and not merged[-1].get("ok"):
            merged.pop()
        for s in (d2b.get("steps") or []):
            if isinstance(s, dict):
                s["i"] = k + int(s.get("i") or 0)
            merged.append(s)
        d2["steps"] = merged
        d2["ok_n"] = sum(1 for s in merged if isinstance(s, dict) and s.get("ok"))
        d2["n"] = len(merged)
        d2["remaining"] = max(0, len(ops) - len(merged))
        if d2b.get("ok"):
            d2["ok"] = True
            d2["retries"] = attempts
            break
    return d2


def _ops_local(ops):
    """本进程直接起一个 脊髓统.py ops 子进程（服务内跑宏时用，避免服务调自己死等）。"""
    r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), "ops",
                        "--ops", json.dumps({"ops": ops}, ensure_ascii=False), "--allow-write"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    v = _尾.last_json(r.stdout)
    if v is not None:
        return v
    return {"ok": False, "rc": r.returncode, "why": "ops 子进程没有回 JSON：%s" % (r.stderr or "")[:300]}


def run(path, owner="macrorun"):
    payload = json.load(open(path, encoding="utf-8"))
    ops = payload.get("ops") or []
    ident = payload.get("identity")
    baked_now = False
    if not ident or not ident.get("steps"):
        # 没有身份，或老文件只有 first_target 单点身份 → 重新烘焙成逐步
        r = bake(path)
        if r != 0:
            return 2
        payload = json.load(open(path, encoding="utf-8"))
        ident = payload.get("identity")
        baked_now = True
    dpi_now = _dpi_scale()
    checks = []
    if ident.get("dpi") is not None and dpi_now is not None:
        checks.append({"name": "dpi", "ok": abs(ident["dpi"] - dpi_now) < 0.01,
                       "baked": ident["dpi"], "now": dpi_now})
    # v2 逐步身份重定位：每个点击类动作对上就照旧，对不上按名字重新解析改坐标，不再整串失效。
    relocated = []
    bad = []
    for st in (ident.get("steps") or []):
        i = st.get("index")
        if i is None or i >= len(ops):
            continue
        op = ops[i]
        if not st.get("ok"):
            bad.append({"i": i, "name": op.get("name"),
                        "why": (st.get("why") or "bake 时这步没探到落点")[:160]})
            continue
        live = None
        how = "resolve"
        # v3 句柄快路：bake 存了句柄 + 这动词支持 --handle → <动词> --handle --dry 快校（≈200ms）
        if _handle_mode() and st.get("handle") and op.get("do") in _HANDLE_CLICKY:
            live = _probe_handle(op, st["handle"])
            if live.get("ok"):
                how = "handle"
            else:
                r2 = _probe_handle(op, st["handle"], refind=True)
                if r2.get("ok"):
                    live = r2
                    how = "refind"
                else:
                    live = None
        if live is None:
            live = _live_probe(op)
        if not live.get("ok"):
            bad.append({"i": i, "name": op.get("name"),
                        "why": (live.get("why") or "重新解析失败")[:160]})
            continue
        d = _dist(st.get("at"), live.get("at"))
        iou = _iou(st.get("rect"), live.get("rect"))
        geo_ok = (d is not None and d <= 24) or (iou is not None and iou >= 0.8)
        if geo_ok:
            relocated.append({"i": i, "name": op.get("name"), "relocated": False, "how": how,
                              "dist_px": round(d, 1) if d is not None else None,
                              "iou": round(iou, 3) if iou is not None else None})
            continue
        # 对不上 → 重新解析：把这一步坐标改到当前落点，别照旧坐标点
        if op.get("name") and live.get("at") and len(live.get("at")) >= 2:
            op["x"] = int(live["at"][0])
            op["y"] = int(live["at"][1])
            relocated.append({"i": i, "name": op.get("name"), "relocated": True, "how": how,
                              "baked_at": st.get("at"), "now_at": live.get("at"),
                              "dist_px": round(d, 1) if d is not None else None,
                              "iou": round(iou, 3) if iou is not None else None})
        else:
            bad.append({"i": i, "name": op.get("name"),
                        "why": "对不上且无名字/新落点，无法重新解析",
                        "dist_px": round(d, 1) if d is not None else None,
                        "iou": round(iou, 3) if iou is not None else None})
    # 安全闸（verifier 2026-11-27 抓到）：任何一步身份无法确认/无法重定位，一律不发 ops。
    # 旧行为是「保留原坐标继续发」，窗口关了/换了页面就会点到旧坐标上，还报 identity=ok。
    if bad and not _env_on("SPINE_MACRO_FORCE", False):
        _rec = _recover_receipt({"ok": False, "reason": "identity_changed",
                                 "why": "有 %d 步身份无法确认或重定位" % len(bad)},
                                "ops", "", "identity_changed：%d 步身份无法确认或重定位" % len(bad))
        _body = {"ok": False, "rc": 3, "reason": "identity_changed",
                 "why": "有 %d 步身份无法确认或重定位，已拒绝发送 ops（不点旧坐标）。确认要强行跑设 SPINE_MACRO_FORCE=1" % len(bad),
                 "bad_steps": bad, "relocated": relocated, "checks": checks,
                 "path": path}
        if _rec:
            _body["recovery"] = _rec
        print(json.dumps(_body, ensure_ascii=False))
        return 3
    try:
        sys.path.insert(0, SP)
        if _env_on("SPINE_OPS_INPROC", False):
            # 从 8814 服务里调进来时，服务是单线程：再走 Client 等于让服务等它自己，必失败。
            # 所以在本进程里另起一个 python 跑 ops（跟 dry-run 同一条路），结果形状对齐 Client。
            r = {"result": _ops_local(ops)}
        else:
            from 客户端 import Client
            c = Client(owner=owner)
            r = {"result": _ops_chain(c, ops)}
            c.close()
    except Exception as e:
        _rec = _recover_receipt({"ok": False, "why": "发 ops 失败：%s" % e}, "ops", "",
                                "发 ops 失败：%s" % e)
        _body = {"ok": False, "why": "发 ops 失败：%s" % e, "checks": checks,
                 "relocated": relocated}
        if _rec:
            _body["recovery"] = _rec
        print(json.dumps(_body, ensure_ascii=False))
        return 2
    d2 = r.get("result") if isinstance(r.get("result"), dict) else r
    n_relocated = sum(1 for x in relocated if x.get("relocated"))
    out = {"ok": bool(d2.get("ok")), "checks": checks, "baked_now": baked_now,
           "relocated": relocated, "n_relocated": n_relocated,
           "n": d2.get("n"), "ok_n": d2.get("ok_n"), "total_ms": d2.get("total_ms"),
           "identity": ("relocated" if n_relocated else "ok"), "path": path}
    if not out["ok"]:
        # 跨步重试已经给过判定就沿用，别再盖一条 unknown
        _rec = d2.get("recovery") if isinstance(d2.get("recovery"), dict) else _recover_receipt(
            {"ok": False, "why": d2.get("why") or d2.get("note") or "ops 不 ok"},
            "ops", json.dumps(ops, ensure_ascii=False)[:2000],
            d2.get("why") or d2.get("note") or "ops 不 ok")
        if _rec:
            out["recovery"] = _rec
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


# ---------------- 宏库：业务链模板 ----------------
# 为什么要有这一层：宏.py 原来只会把「一条弧」编成一串 ops，解决的是「动手」；
# 真实业务是「起浏览器→验登录→门禁→截图→关掉」这种多段链，其中只有一段能编译成 ops。
# 宏库把这种链登记成模板，按步骤类型交回现有执行器，不复制执行器本身：
#   arc  → 弧.py（launch/wait/verify/gate/close 都留在弧里）
#   ops  → 现有 run()（身份断言 + bake + 三档句柄校验原样复用）
#   call → 脊髓统只读动词（只看不改：status/elements/find/see/selfcheck/...）
#   wait → 本进程等；human → 停链交回人
# 风险闸：read 默认可跑；write 要 --allow-write；publish 永不执行（发布只能人/Lead 走弧.py）。
LIBF = os.path.join(OUTD, "宏库.json")
LIB_SCHEMA = 1
CHAIN_GLOB = os.path.join(OUTD, "*.chain.json")
RISK_ORDER = {"read": 0, "write": 1, "publish": 2}
STEP_KINDS = ("arc", "ops", "wait", "call", "human")
CALL_VERBS = ("status", "elements", "find", "see", "selfcheck", "preflight", "vitals", "icons")
CALL_WRITE_VERBS = ("click", "type", "key")  # 2026-11-28.34：write-risk 链可用，跑时仍要 --allow-write
POST_KINDS = ("all_ok", "window", "find", "expect")
DEMO_DIR = os.path.join(OUTD, "演示")
_PH = re.compile(r"\{\{([A-Za-z0-9_\-]{1,40})\}\}")


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _ts():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ph_walk(obj, out):
    if isinstance(obj, str):
        out.update(_PH.findall(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _ph_walk(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _ph_walk(v, out)
    return out


def _ph_fill(obj, params):
    if isinstance(obj, str):
        return _PH.sub(lambda m: str(params.get(m.group(1), m.group(0))), obj)
    if isinstance(obj, list):
        return [_ph_fill(v, params) for v in obj]
    if isinstance(obj, dict):
        return {k: _ph_fill(v, params) for k, v in obj.items()}
    return obj


def _template_errors(t, arcs=None):
    """模板校验：只做静态检查，不碰窗口、不跑脚本。返回 (errors, warnings)。"""
    errs, warns = [], []
    if not isinstance(t, dict):
        return ["模板必须是 JSON 对象"], []
    for k in ("schema", "id", "title", "business", "risk", "steps"):
        if k not in t:
            errs.append("缺字段 %s" % k)
    if t.get("schema") != 1:
        errs.append("schema 必须是 1")
    cid = str(t.get("id") or "")
    if not re.match(r"^[a-z0-9][a-z0-9._-]{1,63}$", cid):
        errs.append("id 只能小写字母/数字/._-，2–64 字")
    if t.get("risk") not in RISK_ORDER:
        errs.append("risk 只能是 read/write/publish")
    params = t.get("params") or {}
    if not isinstance(params, dict):
        errs.append("params 必须是对象")
        params = {}
    for k, v in params.items():
        if not isinstance(v, dict):
            errs.append("params.%s 必须是对象（可放 default/required/desc）" % k)
    steps = t.get("steps")
    if not isinstance(steps, list) or not steps:
        errs.append("steps 必须是非空数组")
        return errs, warns
    if arcs is None:
        arcs = _arc_names()
    used = set()
    for i, st in enumerate(steps, 1):
        if not isinstance(st, dict):
            errs.append("第 %d 步不是对象" % i)
            continue
        do = st.get("do")
        if do not in STEP_KINDS:
            errs.append("第 %d 步 do=%r 不认（只认 %s）" % (i, do, "/".join(STEP_KINDS)))
            continue
        if do == "arc":
            if not st.get("arc"):
                errs.append("第 %d 步 arc 缺弧名" % i)
            elif st["arc"] not in arcs:
                errs.append("第 %d 步弧不存在：%s" % (i, st["arc"]))
        elif do == "ops":
            ops = st.get("ops")
            if not isinstance(ops, list) or not ops:
                errs.append("第 %d 步 ops 必须是非空数组" % i)
            else:
                for j, op in enumerate(ops, 1):
                    if not isinstance(op, dict) or not op.get("do"):
                        errs.append("第 %d 步第 %d 个 op 缺 do" % (i, j))
        elif do == "wait":
            sec = st.get("seconds")
            if not isinstance(sec, (int, float)) or sec < 0 or sec > 600:
                errs.append("第 %d 步 wait.seconds 要 0–600" % i)
        elif do == "call":
            _v = st.get("verb")
            _risk = t.get("risk") or "read"
            if _v not in CALL_VERBS and not (_v in CALL_WRITE_VERBS and _risk in ("write", "publish")):
                errs.append("第 %d 步 call.verb 不认识：%s（只读动词 %s；write 链另可用 %s）"
                            % (i, _v, "/".join(CALL_VERBS), "/".join(CALL_WRITE_VERBS)))
            args = st.get("args", [])
            if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
                errs.append("第 %d 步 call.args 必须是字符串数组" % i)
        elif do == "human":
            if not st.get("text"):
                errs.append("第 %d 步 human 要写 text（交回人要做什么）" % i)
        for ph in _ph_walk(st, set()):
            used.add(ph)
            if ph not in params:
                errs.append("第 %d 步用了未声明参数 {{%s}}" % (i, ph))
    if t.get("risk") == "publish" and not any(
            isinstance(s, dict) and s.get("do") == "human" for s in steps):
        errs.append("publish 链必须含 human 步骤：发布只由人确认")
    for k in params:
        if k not in used:
            warns.append("参数 %s 没在 steps 里用" % k)
    for i, st in enumerate(steps, 1):
        if isinstance(st, dict) and st.get("do") == "ops" and not st.get("identity"):
            if any(isinstance(o, dict) and o.get("do") in _CLICKY for o in (st.get("ops") or [])):
                warns.append("第 %d 步 ops 还没有 identity（首跑会自动 bake）" % i)
    if t.get("risk") == "read":
        for i, st in enumerate(steps, 1):
            if not isinstance(st, dict):
                continue
            if st.get("do") == "arc":
                warns.append("第 %d 步是 arc：read 链里要确认这条弧只读，否则把 risk 改 write" % i)
            if st.get("do") == "ops":
                bad_ops = [o.get("do") for o in (st.get("ops") or [])
                           if isinstance(o, dict) and o.get("do") in ACT_VERBS]
                if bad_ops:
                    errs.append("第 %d 步 read 链不能含动手 ops（%s）；要动界面把 risk 改 write"
                                % (i, "/".join(sorted(set(bad_ops)))))
    post = t.get("post")
    if post is not None:
        if not isinstance(post, list):
            errs.append("post 必须是数组")
        else:
            for j, p in enumerate(post, 1):
                if not isinstance(p, dict) or p.get("kind") not in POST_KINDS:
                    errs.append("post 第 %d 条 kind 只能是 %s" % (j, "/".join(POST_KINDS)))
                    continue
                if p.get("kind") == "window":
                    if not str(p.get("title") or "").strip():
                        errs.append("post 第 %d 条 window 缺 title" % j)
                    if p.get("mode") not in ("exists", "absent", "fg"):
                        errs.append("post 第 %d 条 window.mode 只能是 exists/absent/fg" % j)
                elif p.get("kind") == "find":
                    if not str(p.get("name") or "").strip():
                        errs.append("post 第 %d 条 find 缺 name（要找回的控件名/可见文本）" % j)
    return errs, warns


def lib_reindex(write=True):
    """扫 宏\\*.chain.json 重建索引；统计数从旧索引按 id 继承。"""
    old = _read_json(LIBF, {}) or {}
    stats = {}
    for r in old.get("templates", []):
        if isinstance(r, dict) and r.get("id"):
            stats[r["id"]] = r.get("stats") or {}
    recs = []
    for p in sorted(glob.glob(CHAIN_GLOB)):
        t = _read_json(p, None)
        errs, warns = _template_errors(t)
        cid = (t or {}).get("id")
        recs.append({
            "id": cid,
            "title": (t or {}).get("title"),
            "business": (t or {}).get("business"),
            "risk": (t or {}).get("risk"),
            "n_steps": len(((t or {}).get("steps") or [])),
            "file": os.path.basename(p),
            "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(p))),
            "valid": not errs,
            "errors": errs,
            "warnings": warns,
            "stats": stats.get(cid) or {"runs": 0, "ok": 0, "fail": 0, "ms": []},
        })
    seen = {}
    for r in recs:
        if not r["id"]:
            continue
        if r["id"] in seen:
            for rr in (r, seen[r["id"]]):
                rr["valid"] = False
                rr["errors"] = list(rr["errors"]) + ["id 重复：%s" % r["id"]]
        else:
            seen[r["id"]] = r
    biz = {}
    for r in recs:
        if r.get("business"):
            biz[r["business"]] = biz.get(r["business"], 0) + 1
    d = {"schema": LIB_SCHEMA, "updated": _ts(), "dir": OUTD,
         "n": len(recs), "businesses": biz, "templates": recs}
    if write:
        os.makedirs(OUTD, exist_ok=True)
        _write_json(LIBF, d)
    return d


def _chain_rec(ref):
    d = lib_reindex(write=True)
    for r in d["templates"]:
        if ref and r.get("id") == ref:
            return r, d
    for r in d["templates"]:
        if ref and (ref in (r.get("title") or "") or ref in (r.get("id") or "")):
            return r, d
    return None, d


def _lib_list(a):
    d = lib_reindex(write=True)
    recs = d["templates"]
    if a.business:
        recs = [r for r in recs if a.business in (r.get("business") or "")]
    if a.risk:
        recs = [r for r in recs if r.get("risk") == a.risk]
    if a.json:
        print(json.dumps({"n": len(recs), "templates": recs}, ensure_ascii=False, indent=1))
        return 0
    print("宏库 %s  共 %d 条（筛选后 %d）  %s" % (OUTD, d["n"], len(recs), d["updated"]))
    print("%-26s %-12s %-7s %-4s %-7s %-3s %s" % ("id", "业务", "风险", "步", "跑/成", "坏", "标题"))
    for r in recs:
        s = r.get("stats") or {}
        print("%-26s %-12s %-7s %-4d %-7s %-3s %s" % (
            r.get("id") or "?", r.get("business") or "-", r.get("risk") or "?",
            r.get("n_steps") or 0, "%s/%s" % (s.get("runs", 0), s.get("ok", 0)),
            "" if r.get("valid") else "!", r.get("title") or ""))
    bad = [r for r in recs if not r.get("valid")]
    if bad:
        print("校验不过 %d 条：%s（用 library check 看原因）" % (
            len(bad), ", ".join(str(r.get("id")) for r in bad)))
    return 0


def _lib_show(a):
    ref = a.id or a.ref
    rec, _ = _chain_rec(ref)
    if not rec:
        print(json.dumps({"ok": False, "why": "没有这条模板", "id": ref}, ensure_ascii=False))
        return 2
    t = _read_json(os.path.join(OUTD, rec["file"]), None)
    errs, warns = _template_errors(t)
    out = {"ok": not errs, "template": t, "errors": errs, "warnings": warns,
           "params_default": {k: v.get("default") for k, v in ((t or {}).get("params") or {}).items()
                              if isinstance(v, dict) and "default" in v}}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not errs else 1


def _lib_add(a):
    if not a.file:
        print(json.dumps({"ok": False, "why": "要 --file 模板 JSON"}, ensure_ascii=False))
        return 2
    t = _read_json(a.file, None)
    errs, warns = _template_errors(t)
    if errs:
        print(json.dumps({"ok": False, "why": "模板校验不过", "errors": errs}, ensure_ascii=False))
        return 2
    cid = t["id"]
    dst = os.path.join(OUTD, cid + ".chain.json")
    if os.path.exists(dst) and not a.force:
        print(json.dumps({"ok": False, "why": "已有同名模板；要覆盖加 --force（会先备份）",
                          "path": dst}, ensure_ascii=False))
        return 2
    os.makedirs(OUTD, exist_ok=True)
    if os.path.exists(dst):
        bak = dst + ".bak-before-library-20261127"
        n = 1
        while os.path.exists(bak):
            bak = dst + ".bak-before-library-20261127.%d" % n
            n += 1
        os.replace(dst, bak)
        print("backup", bak)
    _write_json(dst, t)
    d = lib_reindex(write=True)
    print(json.dumps({"ok": True, "id": cid, "path": dst, "n": d["n"],
                      "warnings": warns}, ensure_ascii=False))
    return 0


def _lib_check(a):
    d = lib_reindex(write=True)
    bad = [r for r in d["templates"] if not r.get("valid")]
    warns = [r for r in d["templates"] if r.get("warnings")]
    out = {"ok": not bad, "n": d["n"],
           "bad": [{"id": r.get("id"), "errors": r.get("errors")} for r in bad],
           "warn": [{"id": r.get("id"), "warnings": r.get("warnings")} for r in warns]}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if not bad else 1


def _lib_compile(a):
    if not a.arc or not a.id:
        print(json.dumps({"ok": False, "why": "compile 要 --arc 和 --id"}, ensure_ascii=False))
        return 2
    ops, skipped, arcs, near = _arc_ops(a.arc, a.window)
    if ops is None:
        print(json.dumps({"ok": False, "why": "没有这条弧", "near": near}, ensure_ascii=False))
        return 2
    risk = a.risk or ("write" if ops else "read")
    t = {"schema": 1, "id": a.id, "title": a.title or ("宏库·" + a.arc),
         "business": a.business or "未分类", "risk": risk, "source_arc": a.arc,
         "params": {}, "steps": [], "notes": ""}
    if ops and not skipped:
        t["steps"] = [{"do": "ops", "ops": ops}]
        t["notes"] = "由纯动手弧编译；首跑 bake 身份，之后逐步对身份/重定位。"
    elif ops and skipped:
        t["steps"] = [{"do": "arc", "arc": a.arc}]
        t["notes"] = ("这条弧混了动手与等界面步骤（%s），按顺序只能整条交给 弧.py 跑；"
                      "宏库负责登记、参数、风险闸与统计。" % "/".join(str(x) for x in skipped))
    else:
        t["steps"] = [{"do": "arc", "arc": a.arc}]
        t["notes"] = "纯等界面/校验弧，整条交给 弧.py。"
    errs, warns = _template_errors(t, arcs=arcs)
    out = {"ok": not errs, "dry": bool(a.dry), "template": t, "errors": errs, "warnings": warns,
           "n_ops": len(ops), "skipped": skipped, "path": None}
    if a.dry:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if not errs else 1
    if errs:
        print(json.dumps(out, ensure_ascii=False))
        return 2
    dst = os.path.join(OUTD, a.id + ".chain.json")
    if os.path.exists(dst) and not a.force:
        print(json.dumps({"ok": False, "why": "已有同名模板；要覆盖加 --force", "path": dst},
                         ensure_ascii=False))
        return 2
    _write_json(dst, t)
    d = lib_reindex(write=True)
    out.update({"path": dst, "n": d["n"]})
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def _arc_cmd(name):
    return [sys.executable, "-X", "utf8", os.path.join(SP, "弧.py"), name]


def _spine_cmd(verb, args):
    return [sys.executable, "-X", "utf8", os.path.join(SP, "脊髓统.py"), verb] + list(args)


def _run_sub(cmd, timeout):
    import subprocess as _sp
    r = _sp.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    lines = [L for L in (r.stdout or "").strip().splitlines() if L.strip()]
    tail = lines[-3:]
    return r, (_尾.last_json(r.stdout) or {}), tail


def _merge_params(t, sets):
    spec = t.get("params") or {}
    out = {k: v.get("default") for k, v in spec.items()
           if isinstance(v, dict) and "default" in v}
    bad = []
    for s in sets or []:
        if "=" not in s:
            bad.append("--set %r 不是 k=v" % s)
            continue
        k, v = s.split("=", 1)
        if k not in spec:
            bad.append("未知参数 %s（模板只有 %s）" % (k, ", ".join(spec) or "无"))
            continue
        out[k] = v
    for k, v in spec.items():
        if isinstance(v, dict) and v.get("required") and k not in out:
            bad.append("缺必填参数 %s" % k)
    return out, bad


def _ops_inline(ops, identity, owner):
    """ops 段复用现有 run()：临时文件保留 identity/bake/三档校验语义，跑完把新身份带回来。"""
    os.makedirs(OUTD, exist_ok=True)
    fd, p = tempfile.mkstemp(prefix="chain_", suffix=".ops.json", dir=OUTD)
    os.close(fd)
    try:
        payload = {"ops": ops, "chain": True}
        if identity:
            payload["identity"] = identity
        with open(p, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = run(p, owner)
        txt = buf.getvalue().strip()
        d = _尾.last_json(txt) or {}
        after = _read_json(p, {}) or {}
        return {"rc": rc, "ok": bool(d.get("ok")), "out": d,
                "identity": after.get("identity"), "tail": txt[-400:]}
    finally:
        try:
            os.remove(p)
        except Exception:
            pass


def _stats_bump(cid, ok, ms, paused=False):
    d = _read_json(LIBF, None)
    if not isinstance(d, dict):
        d = lib_reindex(write=False)
    for rec in d.get("templates", []):
        if rec.get("id") != cid:
            continue
        s = rec.setdefault("stats", {"runs": 0, "ok": 0, "fail": 0, "ms": []})
        s["runs"] = int(s.get("runs") or 0) + 1
        if paused:
            s["paused"] = int(s.get("paused") or 0) + 1
        else:
            s["ok" if ok else "fail"] = int(s.get("ok" if ok else "fail") or 0) + 1
        s["ms"] = (list(s.get("ms") or []) + [int(ms)])[-20:]
        s["p50_ms"] = int(statistics.median(s["ms"])) if s["ms"] else None
        s["last"] = _ts()
        s["last_ok"] = (None if paused else bool(ok))
    d["updated"] = _ts()
    _write_json(LIBF, d)


def _check_requires(reqs):
    """返回 (缺失清单, 提示清单)。optional:true 的条件没满足只算提示，不拦（2026-11-28.32）。

    场景：链第一步自己开浏览器，但 requires 写的是「浏览器窗口在」——那是跑完才有的状态。
    """
    try:
        import 目标 as _T
    except Exception as e:
        return [{"kind": "self", "why": "导入 目标.py 失败：%s" % e}], []
    miss, warns = [], []

    def _add(bucket, item, r):
        (warns if (r or {}).get("optional") else bucket).append(item)

    for r in reqs or []:
        k = (r or {}).get("kind")
        if k == "window":
            w, why = _T.pick_window(r.get("title") or "")
            if not w:
                _add(miss, {"kind": "window", "title": r.get("title"), "why": str(why)[:120]}, r)
        elif k == "process":
            exe = (r.get("exe") or "").lower()
            hit = any(exe in (w.get("_exe") or "").lower() for w in _T.enum_windows())
            if not hit:
                _add(miss, {"kind": "process", "exe": r.get("exe"), "why": "没有这个进程的窗口"}, r)
        elif k == "cdp":
            _w, _why = _T.pick_window(r.get("title") or "")
            if not _w:
                _add(miss, {"kind": "cdp", "title": r.get("title"), "why": str(_why)[:120]}, r)
            else:
                _p, _pwhy = _T.web_page_for_window(_w)
                if not _p:
                    _add(miss, {"kind": "cdp", "title": r.get("title"), "why": str(_pwhy)[:120]}, r)
        else:
            _add(miss, {"kind": k or "?", "why": "未知的前置条件类型（只认 window/process/cdp）"}, r)
    return miss, warns


# ================================================================ 宏步 × 任务真源（2026-12-13 收口 B）
# 2026-12-13（P1 flow-macro-lib-run-step-loop）：_lib_run 原来是**第四套**步骤执行循环
# （前三套：序列.run / 序列.run_task / 任务簿）。它自己的步状态、自己的失败处理、自己的回执形状，
# 与 序列.py 那套不互通——同一个宏计划换个入口跑，progress.jsonl 与 task.json 的口径就不一样，
# 续跑判定跟着不一样。收口选 B（理由见 .superworker/issues/repair/20261213/fix-macro-loop.md）：
#   · 步状态真源    → task.json 的 steps[].status（任务.set_step_status / done_steps / resume_plan）
#   · executed 证据 → 任务.append_progress 的 executed 行（序列._step_executed_evidence 读的同一行）
#   · 回执行状      → 序列.receipt()（七值 + contract；layer 记 library 说明来源）
#   · 续跑闸        → 与 序列._before 逐条对齐，判据直接调 序列._step_executed_evidence /
#                     step_redoable / _human_confirm_take
#   · 真源写盘失败  → 序列._TrueSourceWriteFault + 与 序列._close_true_source_fault 同一套收口
#                     （步终态 / 审计行 cls=true_source_write_failed / 任务 FAILED / 毒标记）
# 本文件从此不再有第二份「哪些动词算写」的表：write/danger/idem/可重做一律查 任务.write_of /
# danger_of / 序列.step_redoable（它们都只读 动词属性.py）。


def _macro_verb(st):
    """宏步 → 动词名。这里只做名字映射，属性一律去查 动词属性.py（经 任务/序列），不另立表。"""
    do = str((st or {}).get("do") or "")
    if do == "call":
        # call 步真正动手的是它要调的那个脊髓动词（find/click/run…），用那个名字查属性
        return str((st or {}).get("verb") or "call")
    return do or "?"


def _macro_kind_steps(steps):
    """给每步钉上 kind（=动词名）：任务.norm_steps / write_of / danger_of 全靠它查同一份动词表。"""
    out = []
    for st in steps:
        s = dict(st) if isinstance(st, dict) else {"do": "?"}
        s["kind"] = _macro_verb(s)
        out.append(s)
    return out


def _run_ok(rc, blob, expect=None):
    """子进程步的成败：rc==0 且（声明了 expect 时）输出里含它。

    2026-12-14（flow-macro-run-ok-last-copy）：这条规则现在只有一份实现——序列.run_step_ok。
    这里只做转发，不再自带一份拷贝（原来两份并存，改一边忘另一边就会两个入口给相反答案）。
    """
    import 序列 as _S
    return _S.run_step_ok(rc, blob, expect)


def _macro_finish_step(T, S, tid, i, st, norm, item, ok, ms, run_id, started_at):
    """一步结束的落盘：真源（task.json 步状态）先写、progress 审计行后写——与 序列._after 同序。

    真源写不进 → 抛 序列._TrueSourceWriteFault（executed 如实带上去），由 _macro_fault_close 收口。
    回执统一成 序列.receipt() 的形状：同一个宏计划换个入口跑，键集一致。
    """
    verb = (norm or {}).get("verb") or ""
    cls = "" if ok else str(item.get("cls") or (item.get("recovery") or {}).get("cls") or "")
    if not ok and not cls:
        cls = _恢复.classify(item) if _恢复 is not None else "unknown"
    why = "" if ok else str(item.get("why") or item.get("note") or "")[:200]
    rec = S.receipt(base=item, step=i, kind=verb, ok=bool(ok), why=why, ms=int(ms or 0),
                    executed=True, layer="library", cls=cls,
                    idem_key=(norm or {}).get("idem_key"))
    if not ok:
        try:
            T.set_step_status(tid, i, "failed", cls or "unknown")
        except Exception as e:
            raise S._TrueSourceWriteFault("步 %d 记 failed 状态失败：%s" % (i, e),
                                          step=i, verb=verb, executed=True) from e
    try:
        T.append_progress(tid, {
            "i": i, "verb": verb, "idem_key": (norm or {}).get("idem_key") or "",
            "started_at": started_at or T.now(), "ended_at": T.now(),
            "ms": int(ms or 0), "status": "done" if ok else "failed",
            "ok": bool(ok), "cls": cls, "gate": "", "why": why,
            "verified": None, "executed": True,
            "retried": 0, "retry_modes": [], "receipt": rec, "run": run_id},
            mark_done=bool(ok))
    except Exception as e:
        sys.stderr.write("[宏] 进度落盘失败（步 %d）：%s\n" % (i, e))
    if ok:
        # 真源复核：done 是 append_progress(mark_done=True) 内部写的，它失败时上面那层会把它当
        # 「审计行失败」吞掉。这里回头核一次——真源没落 done 就当写盘失败收口，绝不留
        # 「progress=done、task.json=running」的孤儿行让续跑重跑。
        try:
            _now_st = T.step_status(tid, i)
        except Exception:
            _now_st = "done"
        if _now_st != "done":
            raise S._TrueSourceWriteFault("步 %d 的真源 done 没落盘（现为 %r）" % (i, _now_st),
                                          step=i, verb=verb, executed=True)
    return rec


def _macro_gate_item(T, S, tid, i, st, norm, gate, run_id):
    """交人/危险闸：本步一个字都不执行 → 真源 human_required + 一行 executed=False 审计行。

    与 序列._paused_row 同义：状态写不进就抛 _TrueSourceWriteFault(executed=False)——
    「在动手之前被拦下」，续跑重试是安全的，不该被毒标记锁死。
    """
    why = str(gate.get("why") or "")[:200]
    verb = (norm or {}).get("verb") or ""
    try:
        T.set_step_status(tid, i, "human_required", why)
    except Exception as e:
        raise S._TrueSourceWriteFault("步 %d 记 human_required 失败：%s" % (i, e),
                                      step=i, verb=verb, executed=False) from e
    rec = S.receipt(step=i, i=i, do=(st or {}).get("do"), paused=True,
                    text=str((st or {}).get("text") or ""),
                    kind=verb, ok=False, why=why, ms=0, executed=False,
                    layer="library", gate="human_required", human_required=True,
                    note=str(gate.get("note") or "")[:160],
                    idem_key=(norm or {}).get("idem_key"))
    _cf = gate.get("confirmed")
    if _cf:
        rec.update({"confirm_from": str(_cf.get("from") or ""),
                    "confirm_by": str(_cf.get("by") or ""),
                    "confirm_at": str(_cf.get("at") or ""),
                    "confirm_used_at": str(_cf.get("used_at") or "")})
    try:
        T.append_progress(tid, {
            "i": i, "verb": verb, "idem_key": (norm or {}).get("idem_key") or "",
            "started_at": T.now(), "ended_at": T.now(), "ms": 0,
            "status": "human_required", "ok": False, "cls": "",
            "gate": "human_required", "why": why, "verified": None, "executed": False,
            "retried": 0, "retry_modes": [], "receipt": rec, "run": run_id})
    except Exception as e:
        sys.stderr.write("[宏] 交人行落盘失败（步 %d）：%s\n" % (i, e))
    return rec


def _macro_resume_gate(T, S, tid, i, norm, smap, resume, run_id):
    """续跑闸——与 序列._before 逐条对齐，返回 None 放行 / dict 交人。

    判据源只有两个：task.json 的步状态（真源）+ 序列._step_executed_evidence（单向的「动过手」证据）。
    宏 这里不再自己判「算不算写过」：写/危险/可重做分别来自 任务.write_of、danger_of、序列.step_redoable。
    """
    if not resume:
        return None
    _prev = str((smap or {}).get(int(i)) or "")
    verb = (norm or {}).get("verb") or ""
    _confirmed = None
    if _prev == "human_required":
        _cf, _cf_why = S._human_confirm_take(tid, i, norm, run_id)
        if _cf is None:
            return {"why": ("步 %d 停在 human_required：%s。本步不执行（保持 human_required）。"
                            "要放行：在 %s 的 steps[\"%d\"] 写一条 "
                            "{\"by\": \"她\", \"why\": \"为什么可以继续\", \"idem_key\": %r}"
                            "（一份只放行一次）"
                            % (i, _cf_why, S.confirm_path(tid), i,
                               (norm or {}).get("idem_key"))),
                    "note": "交人：没有确认凭证不放行", "confirmed": None}
        _confirmed = _cf
    if _prev == "failed" and (norm or {}).get("write"):
        # 上轮判 failed 的写步：只有「明确没动手」的证据才允许重试（与 序列:2912 同）
        _hint = S._step_executed_evidence(tid, i)
        if _hint is True or _hint is None:
            return {"why": "上轮该步已 failed（verb=%s）：续跑路径写步一律交人，不自动重试" % verb,
                    "note": "失败步：续跑写步不重试，交人", "confirmed": _confirmed}
    if (norm or {}).get("danger") and not _confirmed:
        return {"why": "危险步（动词属性表里 danger=1，verb=%s）：续跑路径不自动执行" % verb,
                "note": "危险步：续跑路径一律交人，未执行", "confirmed": None}
    if _prev == "running":
        _hint = S._step_executed_evidence(tid, i)
        if (norm or {}).get("write") and _hint is True:
            return {"why": "上轮该步已执行、只是真源状态写不进账（task.json=running，verb=%s）：交人" % verb,
                    "note": "已动手：续跑不重试，交人", "confirmed": _confirmed}
        if (norm or {}).get("write") and _hint is None:
            return {"why": "上轮该步状态不明（task.json=running，无「动过手/没动手」证据，verb=%s）：交人" % verb,
                    "note": "状态不明：续跑不重试，交人", "confirmed": _confirmed}
        if not S.step_redoable(verb):
            return {"why": "上轮被杀在步中间，写步状态不明（task.json=running，verb=%s）" % verb,
                    "note": "被杀在步中间：写步不自动重试，交人", "confirmed": _confirmed}
    return None


def _macro_fault_close(T, S, tid, i, norm, exc, run_id):
    """真源写盘失败收口：步终态 / 审计行 / 任务 FAILED / 毒标记，与 序列._close_true_source_fault 同一套。

    返回 executed 三态（True 动过手 / False 没动 / None 未知）——续跑据此判，绝不把 True 写回 False。
    """
    _claim = getattr(exc, "executed", None)
    if _claim is not None:
        _claim = bool(_claim)
    _ev = S._step_executed_evidence(tid, i) if i > 0 else False
    if _claim is True or _ev is True:
        _ex = True
    elif _claim is False:
        _ex = False if _ev is False else None
    else:
        _ex = None
    _step_to = "failed" if _ex is True else ("pending" if _ex is False else "running")
    _ex_txt = "已执行" if _ex is True else ("未执行" if _ex is False else "执行与否未知")
    why = ("真源写盘失败（%s: %s）：步 %d %s、状态写不进账"
           % (type(exc).__name__, exc, i, _ex_txt))[:200]
    try:
        T.release_run_lock()
    except Exception:
        pass
    step_ok = task_ok = audit_ok = False
    if i > 0:
        for _try in range(3):
            try:
                T.set_step_status(tid, i, _step_to, why)
                step_ok = True
                break
            except Exception as e:
                sys.stderr.write("[宏] 收口：步 %d 写 %s 失败（第 %d 次）：%s\n" % (i, _step_to, _try + 1, e))
                time.sleep(0.05)
    else:
        step_ok = True
    if i > 0:
        try:
            T.append_progress(tid, {
                "i": i, "verb": (norm or {}).get("verb") or "",
                "idem_key": (norm or {}).get("idem_key") or "",
                "started_at": T.now(), "ended_at": T.now(), "ms": 0,
                "status": _step_to, "ok": False, "cls": "true_source_write_failed",
                "gate": "", "why": why, "verified": None, "executed": _ex,
                "retried": 0, "retry_modes": [],
                "receipt": {"kind": (norm or {}).get("verb") or "", "ok": False,
                            "note": why, "cls": "true_source_write_failed",
                            "executed": _ex, "true_source_failed": True},
                "run": run_id})
            audit_ok = True
        except Exception as e:
            sys.stderr.write("[宏] 收口：步 %d 的审计行也写不进：%s\n" % (i, e))
    else:
        audit_ok = True
    for _try in range(3):
        try:
            _cur = T.load(tid)
            if str(_cur.get("status") or "") not in (T.FAILED, T.DONE):
                T.transition(_cur, T.FAILED, why)
            task_ok = True
            break
        except Exception as e:
            sys.stderr.write("[宏] 收口：转 failed 失败（第 %d 次）：%s\n" % (_try + 1, e))
            time.sleep(0.05)
    if _ex is True and not (step_ok and task_ok):
        try:
            _p = os.path.join(T.task_dir(tid), "truth_write_failed.json")
            with open(_p, "w", encoding="utf-8") as _f:
                json.dump({"task_id": tid, "step": i, "why": why, "ts": T.now(),
                           "executed": True, "step_ok": step_ok, "audit_ok": audit_ok,
                           "task_ok": task_ok,
                           "hint": "确认现场后删掉本文件才能续跑"},
                          _f, ensure_ascii=False, indent=1)
            sys.stderr.write("[宏] 收口：真源/终态写不进，已落毒标记 %s\n" % _p)
        except Exception as e:
            sys.stderr.write("[宏] 收口：毒标记也写不进：%s\n" % e)
    if not (step_ok and audit_ok and task_ok):
        _concl = ("该步已动手、状态不可信，禁止盲目续跑（确认现场后删 truth_write_failed.json）"
                  if _ex is True else
                  ("该步未动手，可安全重试" if _ex is False else
                   "该步执行与否未知，禁止盲目续跑（按交人处理）"))
        sys.stderr.write("[宏] 真源写盘失败收口未完全成功：executed=%s step_ok=%s audit_ok=%s "
                         "task_ok=%s｜结论：%s｜%s\n" % (_ex, step_ok, audit_ok, task_ok, _concl, why))
    return _ex


def _lib_run(a):
    ref = a.id or a.ref
    if not ref:
        print(json.dumps({"ok": False, "why": "run 要 --id（或标题片段）"}, ensure_ascii=False))
        return 2
    lib_reindex(write=True)
    rec, _ = _chain_rec(ref)
    if not rec:
        print(json.dumps({"ok": False, "why": "没有这条模板", "id": ref}, ensure_ascii=False))
        return 2
    t = _read_json(os.path.join(OUTD, rec["file"]), None)
    errs, warns = _template_errors(t)
    if errs:
        print(json.dumps({"ok": False, "why": "模板校验不过，拒绝运行", "errors": errs},
                         ensure_ascii=False))
        return 2
    risk = t.get("risk")
    if risk == "publish" and not a.dry:
        print(json.dumps({"ok": False, "rc": 2, "reason": "publish_forbidden",
                          "why": "发布类业务链不由宏库执行：发布/上传只能人确认，走 弧.py 或人工。--dry 只用于看计划。",
                          "id": t["id"]}, ensure_ascii=False))
        return 2
    if risk == "write" and not a.allow_write and not a.dry:
        print(json.dumps({"ok": False, "rc": 2, "reason": "write_needs_allow",
                          "why": "这条链会改界面（开窗/滚动/点击/打字）。确认要跑加 --allow-write；只看计划用 --dry。",
                          "id": t["id"]}, ensure_ascii=False))
        return 2
    if not a.dry:
        _miss, _warns = _check_requires(t.get("requires"))
        if _miss:
            print(json.dumps({"ok": False, "rc": 4, "reason": "missing_requirement",
                              "why": "前置条件没满足，没开始跑（缺什么见 missing）",
                              "missing": _miss, "id": t["id"],
                              "hint": "先把窗口/进程/调试端口准备好；或加 --dry 只看计划"},
                             ensure_ascii=False))
            return 4
        if _warns:
            print("[requires] 只提示不拦：%s" % json.dumps(_warns, ensure_ascii=False), file=sys.stderr)
    # 2026-11-28.41：控制闸——步骤上限 / 时间预算 / 写链没有 post 要出声
    _steps = t.get("steps") or []
    if len(_steps) > int(getattr(a, "max_steps", 40) or 40):
        print(json.dumps({"ok": False, "rc": 2, "reason": "too_many_steps",
                          "why": "链有 %d 步，超过上限 %d；太长就拆成两条" % (len(_steps), a.max_steps),
                          "id": t["id"]}, ensure_ascii=False))
        return 2
    if risk == "write" and not t.get("post"):
        print("[control] 这条写链没有 post 断言：步骤 ok 只能说发得出去，不能证明结果对不对", file=sys.stderr)
    params, perr = _merge_params(t, a.set)
    if perr:
        print(json.dumps({"ok": False, "why": "参数不对", "errors": perr}, ensure_ascii=False))
        return 2
    steps = _ph_fill(t["steps"], params)
    t0 = time.time()
    _t0 = t0
    _budget = int(getattr(a, "budget_ms", 180000) or 180000)
    res, ok_all, paused = [], True, False
    stop = not a.keep_going
    n = len(steps)
    post = _ph_fill(t.get("post") or [], params)
    post_res, post_fail = [], False

    # —— dry：只出计划。不建任务、不落盘、不执行（回执照旧，键一个不少）——
    if a.dry:
        would_pause = False
        for i, st in enumerate(steps, 1):
            do = st.get("do")
            item = {"i": i, "do": do}
            if do == "arc":
                item["arc"] = st.get("arc")
                item.update({"ok": True, "would": _arc_cmd(st.get("arc"))})
            elif do == "ops":
                ops = st.get("ops") or []
                item.update({"n": len(ops), "verbs": [o.get("do") for o in ops]})
                item.update({"ok": True, "would": {"ops": ops,
                                                   "identity": "有" if st.get("identity") else "无（首跑 bake）"}})
            elif do == "wait":
                sec = float(st.get("seconds") or 0)
                item.update({"seconds": sec, "ok": True, "would": "sleep %.1fs" % sec})
            elif do == "call":
                verb = st.get("verb")
                args = [str(x) for x in (st.get("args") or [])]
                item.update({"verb": verb, "args": args, "ok": True, "would": _spine_cmd(verb, args)})
            elif do == "human":
                # 2026-12-14 债 act-macro-dry-step-ok-true：真跑时 human 步是 ok=False、paused=True
                # 后 break 停链；dry 下原来记 ok=True 且 out.paused 恒 False，下游按 step.ok 汇总
                # 会把「会停链」的计划读成全部通过。dry 只出计划，不给 pass——ok 记 None。
                item.update({"ok": None, "would": "停链交回人：" + str(st.get("text")),
                             "paused": True})
                would_pause = True
            res.append(item)
        if post:
            post_res = [{"kind": p.get("kind"), "ok": None, "would": p} for p in post]
        out = {"ok": True, "dry": True, "id": t["id"], "risk": risk, "params": params, "n": n,
               "ok_n": 0, "paused": would_pause, "plan_paused": would_pause,
               "total_ms": int((time.time() - t0) * 1000),
               "steps": res, "warnings": warns, "post": post_res, "post_fail": False,
               "note": "dry：只出计划，没有执行任何脚本/动作"}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    # ==== 真跑：步状态真源＝task.json（任务.py）；判据/回执/收口＝序列.py 那批函数 ====
    import 任务 as T
    import 序列 as S
    plan = _macro_kind_steps(steps)
    meta = {"macro": str(t.get("id") or ""), "title": t.get("title"), "risk": risk,
            "business": t.get("business"), "owner": a.owner, "layer": "library"}
    tid = str(getattr(a, "task", "") or "")
    resume = bool(getattr(a, "resume", False))
    if tid and T.exists(tid):
        _task0 = T.load(tid)
        _ka = [s.get("idem_key") for s in (_task0.get("steps") or [])]
        _kb = [s["idem_key"] for s in T.norm_steps(plan)]
        if _ka != _kb:
            print(json.dumps({"ok": False, "rc": 2, "reason": "task_steps_mismatch",
                              "why": "宏计划与任务 %s 的步内容对不上（idem_key 不一致），拒绝续跑" % tid,
                              "id": t.get("id"), "task_id": tid}, ensure_ascii=False))
            return 2
        _poison = os.path.join(T.task_dir(tid), "truth_write_failed.json")
        if os.path.exists(_poison):
            print(json.dumps({"ok": False, "rc": 1, "reason": "truth_write_failed",
                              "why": "该任务上次真源写盘失败、已落毒标记：确认现场后删掉 truth_write_failed.json 再续跑"
                                     "（与 序列._main_task 同一条拒续跑口径）",
                              "id": t.get("id"), "task_id": tid, "poison": _poison},
                             ensure_ascii=False))
            return 1
        resume = True
        task = _task0
    else:
        task = T.create(plan, task_id=(tid or None), meta=meta, created_by="宏库")
        tid = task["task_id"]
    run_id = time.strftime("%Y%m%d-%H%M%S")
    try:
        T.transition(task, T.RUNNING, "resume" if resume else "macro-run")
    except T.IllegalTransition as e:
        print(json.dumps({"ok": False, "rc": 2, "reason": "task_not_runnable",
                          "why": "任务 %s 状态不可运行：%s" % (tid, e),
                          "id": t.get("id"), "task_id": tid}, ensure_ascii=False))
        return 2
    try:
        T.upsert_index(tid)
    except Exception:
        pass
    _norms = T.norm_steps(plan)
    _task = T.load(tid)
    smap = T.step_status_map(_task)
    done = T.done_steps(tid)
    _plan_now = T.resume_plan(_task)
    resumed_from = _plan_now.get("from_step")
    _fault = False

    for i, st in enumerate(plan, 1):
        norm = _norms[i - 1]
        if i in done:
            # 已 done 的步永不重跑（与 序列.run_task 同一条：只有开头连续这一段可能是 done）
            res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=None,
                                 why="已在任务 %s 里 done，跳过不重跑" % tid, ms=None,
                                 executed=False, layer="library", skipped=True,
                                 do=st.get("do"), done=True))
            continue
        # 时间预算（原口径：停在整步边界，不带着跑）
        _used = int((time.time() - _t0) * 1000)
        if _used > _budget:
            try:
                T.transition(T.load(tid), T.PAUSED, "over_budget：停在步 %d 之前" % i)
            except Exception as e:
                sys.stderr.write("[宏] over_budget 转 paused 失败：%s\n" % e)
            print(json.dumps({"ok": False, "rc": 3, "reason": "over_budget",
                              "why": "用到 %dms，超过预算 %dms；停在整步边界（已完成 %d/%d）"
                                     % (_used, _budget, i - 1, n),
                              "id": t["id"], "task_id": tid, "steps_done": i - 1,
                              "budget_ms": _budget, "total_ms": _used}, ensure_ascii=False))
            return 3
        # 续跑闸：判据与 序列._before 同源（真源步状态 + _step_executed_evidence 单向证据）
        try:
            _gate = _macro_resume_gate(T, S, tid, i, norm, smap, resume, run_id)
        except S._TrueSourceWriteFault as _f:
            _macro_fault_close(T, S, tid, i, norm, _f, run_id)
            res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                 why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                 ms=0, executed=False, layer="library",
                                 cls="true_source_write_failed"))
            ok_all, _fault = False, True
            break
        if _gate:
            try:
                res.append(_macro_gate_item(T, S, tid, i, st, norm, _gate, run_id))
            except S._TrueSourceWriteFault as _f:
                _macro_fault_close(T, S, tid, i, norm, _f, run_id)
                res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                     why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                     ms=0, executed=False, layer="library",
                                     cls="true_source_write_failed"))
                ok_all, _fault = False, True
                break
            paused = True
            break
        # do=="human"：宏自己的交人步＝序列 的 human_required 闸（不执行，落状态后停链）
        if str(st.get("do")) == "human":
            _gwhy = "宏计划在此交回人：%s" % str(st.get("text") or "")[:160]
            try:
                res.append(_macro_gate_item(T, S, tid, i, st, norm,
                                            {"why": _gwhy, "note": "交人步", "confirmed": None},
                                            run_id))
            except S._TrueSourceWriteFault as _f:
                _macro_fault_close(T, S, tid, i, norm, _f, run_id)
                res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                     why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                     ms=0, executed=False, layer="library",
                                     cls="true_source_write_failed"))
                ok_all, _fault = False, True
                break
            paused = True
            break
        # 闸门（让位闸 + 提权闸）：判据在 闸门.guard_common，这里只调 S.wait_gate、不自己判——
        # 与 序列._before（序列.py:1613）同一个调用。她动键鼠/允许操作关了 → 本步一步不动，停链交人（红线 6）。
        try:
            _gres = S.wait_gate(None, step=i, st=st, kind=(norm or {}).get("verb"))
        except TypeError:
            _gres = (False, "wait_gate 调用不兼容（既不吃 step/st/kind 也不吃 timeout）", "")
        _gseq = tuple(list(_gres) + ["", "", ""])[:3]
        _gok, _gwhy, _gkind = _gseq
        if not _gok:
            try:
                res.append(_macro_gate_item(T, S, tid, i, st, norm,
                                            {"why": "闸门不过（%s）：%s"
                                                    % (_gkind or "闸门",
                                                       _gwhy or "她还在动键鼠，或允许操作关了"),
                                             "note": "闸门拦下：这一步一个字都没动",
                                             "confirmed": None}, run_id))
            except S._TrueSourceWriteFault as _f:
                _macro_fault_close(T, S, tid, i, norm, _f, run_id)
                res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                     why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                     ms=0, executed=False, layer="library",
                                     cls="true_source_write_failed"))
                _fault = True
            paused = True
            break
        # 写步：动键鼠全局串行——锁在 任务.py（与 序列 同一把），没锁到手就不动手
        _lock_here = False
        if (norm or {}).get("write"):
            if T.lock_owner() != os.getpid():
                _wait = _env_float("SPINE_LOCK_WAIT_S", 30.0)
                _dl = time.time() + _wait
                _got, _lwhy = False, ""
                while True:
                    _got, _lwhy = T.acquire_run_lock(tid)
                    if _got or time.time() >= _dl:
                        break
                    time.sleep(0.2)
                if not _got:
                    item = {"i": i, "do": st.get("do"), "ok": False, "cls": "lock_refused",
                            "why": "等写步运行锁 %.0f 秒没等到（%s）：动键鼠全局串行，锁没到手就不动手"
                                   % (_wait, _lwhy)}
                    try:
                        res.append(_macro_finish_step(T, S, tid, i, st, norm, item, False, 0,
                                                      run_id, T.now()))
                    except S._TrueSourceWriteFault as _f:
                        _macro_fault_close(T, S, tid, i, norm, _f, run_id)
                        res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                             why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                             ms=0, executed=False, layer="library",
                                             cls="true_source_write_failed"))
                        _fault = True
                    ok_all = False
                    break
                _lock_here = True
        # 执行前落 running（真源）：被杀就留在这个状态，续跑据此交人
        try:
            T.set_step_status(tid, i, "running")
        except Exception as e:
            _f = S._TrueSourceWriteFault("步 %d 记 running 失败：%s" % (i, e),
                                         step=i, verb=(norm or {}).get("verb") or "",
                                         executed=False)
            _macro_fault_close(T, S, tid, i, norm, _f, run_id)
            res.append(S.receipt(step=i, kind=(norm or {}).get("verb"), ok=False,
                                 why="真源写盘失败：%s" % e, ms=0, executed=False,
                                 layer="library", cls="true_source_write_failed"))
            ok_all, _fault = False, True
            break
        _started_at = T.now()
        _t_s = time.time()
        do = st.get("do")
        item = {"i": i, "do": do, "kind": (norm or {}).get("verb"),
                "idem_key": (norm or {}).get("idem_key")}
        _why = ""
        _ok = False
        if do == "arc":
            item["arc"] = st.get("arc")
            r, d, tail = _run_sub(_arc_cmd(st.get("arc")), 900)
            _ok = (r.returncode == 0)
            item.update({"rc": r.returncode, "tail": tail, "err": (r.stderr or "")[-300:]})
            _why = "" if _ok else ((tail or "")[-160:] or "弧返回 rc=%s" % r.returncode)
        elif do == "ops":
            ops = st.get("ops") or []
            item.update({"n": len(ops), "verbs": [o.get("do") for o in ops]})
            r = _ops_inline(ops, st.get("identity"), a.owner)
            if r.get("identity"):
                st["identity"] = r["identity"]
            o = r.get("out") or {}
            _ok = bool(r.get("ok"))
            item.update({"rc": r.get("rc"), "ms": o.get("total_ms"),
                         "relocated": o.get("n_relocated"), "why": o.get("why"),
                         "identity": "relocated" if o.get("n_relocated") else "ok"})
            _why = "" if _ok else str(o.get("why") or (r.get("tail") or "")[-160:] or "ops 段失败")
        elif do == "wait":
            sec = float(st.get("seconds") or 0)
            item["seconds"] = sec
            time.sleep(sec)
            _ok = True
        elif do == "call":
            verb = st.get("verb")
            args = [str(x) for x in (st.get("args") or [])]
            cmd = _spine_cmd(verb, args)
            item.update({"verb": verb, "args": args})
            r, d, tail = _run_sub(cmd, 180)
            blob = (r.stdout or "") + (r.stderr or "")
            exp = st.get("expect")
            _ok = _run_ok(r.returncode, blob, exp)      # 规则只有这一处，同 序列.py:2039
            if _ok and st.get("expect_ok") and not d.get("ok"):
                _ok, _why = False, "JSON 里 ok 不为真"
            elif not _ok:
                _why = ("输出缺「%s」" % exp) if (exp and exp not in blob) else ("rc=%s" % r.returncode)
            item.update({"rc": r.returncode, "json": d or None, "tail": tail,
                         "why": _why or None})
        else:
            _ok, _why = False, "未知步骤 do=%r" % (do,)
        _ms = int((time.time() - _t_s) * 1000)
        if not _ok:
            ok_all = False
            item.setdefault("why", _why or None)
        try:
            res.append(_macro_finish_step(T, S, tid, i, st, norm, item, _ok, _ms, run_id, _started_at))
        except S._TrueSourceWriteFault as _f:
            _macro_fault_close(T, S, tid, i, norm, _f, run_id)
            res.append(S.receipt(base=item, step=i, kind=(norm or {}).get("verb"), ok=False,
                                 why="真源写盘失败：%s" % getattr(_f, "reason", _f),
                                 ms=_ms, executed=True, layer="library",
                                 cls="true_source_write_failed"))
            _fault = True
            if _lock_here:
                try:
                    T.release_run_lock()
                except Exception:
                    pass
            break
        if _lock_here:
            try:
                T.release_run_lock()
            except Exception:
                pass
        if not _ok and stop:
            break
    # 没跑到的步如实标 skipped（ok=None＝未验证，不是「成功」）
    if len(res) < n:
        for j in range(len(res) + 1, n + 1):
            _sj = plan[j - 1]
            res.append({"i": j, "do": _sj.get("do"), "kind": _macro_verb(_sj),
                        "ok": None, "skipped": "前一步失败/要人"})
    if post:
        if not paused and not _fault:
            post_res = _post_check(post, res)
            post_fail = any(x.get("ok") is False for x in post_res)
            if post_fail:
                ok_all = False
    total = int((time.time() - t0) * 1000)
    executed = any(x.get("ok") is not None and not x.get("skipped") and not x.get("done")
                   for x in res)
    if executed:
        _stats_bump(t["id"], bool(ok_all and not paused and not _fault), total, paused=paused)
    # 任务终态：paused→PAUSED（可续跑）/ 全通→DONE / 否则 FAILED（含真源写盘失败收口后的 FAILED）
    if not _fault:
        try:
            _to = T.PAUSED if paused else (T.DONE if (ok_all and not post_fail) else T.FAILED)
            T.transition(T.load(tid), _to,
                         ("交人/跳过：停在步边界" if paused else
                          ("全部通过" if _to == T.DONE else "有步骤失败")))
        except Exception as e:
            sys.stderr.write("[宏] 任务终态落盘失败（%s）：%s\n" % (tid, e))
    try:
        T.set_runtime(tid, ended_at=T.now())
    except Exception:
        pass
    out = {"ok": bool(ok_all and not paused and not _fault), "dry": False, "id": t["id"],
           "risk": risk, "params": params, "n": n,
           "ok_n": sum(1 for x in res if x.get("ok") is True),
           "paused": paused, "total_ms": total, "steps": res, "warnings": warns,
           "post": post_res, "post_fail": post_fail,
           # —— 任务侧（与 序列 同一份 task.json 契约）——
           "task_id": tid, "task_dir": T.task_dir(tid), "resumed_from": resumed_from,
           "contract": S.RECEIPT_CONTRACT, "layer": "library",
           "steps_state": T.step_status_map(tid), "truth": T.summary(tid),
           "executed": bool(executed)}
    if not out["ok"]:
        _why = ""
        if post_fail:
            _p = next((x for x in post_res if x.get("ok") is False), None)
            _why = ((_p or {}).get("why") or "后置条件不过")
        elif paused:
            _p = next((x for x in res if x.get("human_required")), None)
            _why = "链停：交回人（%s）" % str((_p or {}).get("why", ""))[:80]
        else:
            _p = next((x for x in res if x.get("ok") is False), None)
            _why = ((_p or {}).get("why") or (_p or {}).get("note") or "有步骤失败")
        _rec = _recover_receipt({"ok": False, "why": _why}, "library",
                                json.dumps(steps, ensure_ascii=False)[:2000] if steps else "", _why)
        if _rec:
            out["recovery"] = _rec
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if _fault:
        return 1
    return 0 if out["ok"] else (4 if paused else (5 if post_fail else 1))


def _post_check(posts, res):
    """后置条件：只读检查，不动界面。all_ok 看各步结果，window 列可见窗口。"""
    out = []
    for p in posts:
        kind = p.get("kind")
        if kind == "all_ok":
            bad = [x for x in res if x.get("skipped") or x.get("ok") is not True]
            out.append({"kind": kind, "ok": not bad,
                        "why": "全步成功" if not bad else "有 %d 步没成" % len(bad)})
        elif kind == "window":
            title = str(p.get("title") or "")
            mode = p.get("mode") or "exists"
            try:
                import 目标 as TG
                wins = [str(w.get("title") or "") for w in TG.enum_windows()]
            except Exception as e:
                out.append({"kind": kind, "ok": None, "why": "列窗口失败：%s" % e})
                continue
            hit = any(title.lower() in w.lower() for w in wins)
            if mode == "fg":
                try:
                    import 目标 as TG
                    w, _ = TG.pick_window("")
                    hit = bool(w and title.lower() in str(w.get("title") or "").lower())
                except Exception:
                    hit = False
            ok = hit if mode in ("exists", "fg") else (not hit)
            out.append({"kind": kind, "ok": ok, "mode": mode, "title": title,
                        "why": ("找到窗口" if hit else "没有窗口")})
        elif kind == "find":
            # 只读：用 find 的同一套层去找一个控件/可见文本（例如计算器「显示为 7」）
            nm = str(p.get("name") or "")
            win = str(p.get("window") or "")
            cmd = [sys.executable, os.path.join(SP, "脊髓统.py"), "find", "--name", nm]
            if win:
                cmd += ["--window", win]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                                   encoding="utf-8", errors="replace")
                d = {}
                try:
                    d = json.loads((r.stdout or "").strip().splitlines()[-1])
                except Exception:
                    d = {}
                out.append({"kind": kind, "ok": r.returncode == 0 and bool(d.get("ok")),
                            "name": nm, "window": win,
                            "why": d.get("why") or ((r.stdout or "")[-120:] if r.returncode else "ok")})
            except Exception as e:
                out.append({"kind": kind, "ok": None, "why": "find 后置检查失败：%s" % e})
        elif kind == "expect":
            # 2026-11-28.19：后置断言——链自己证明「结果对不对」。
            # 写法：{"kind":"expect","window":"计算器","text":"7"} 或 {"kind":"expect","window":"计算器","title":"计算器"}
            txt = str(p.get("text") or "")
            win = str(p.get("window") or "")
            if txt:
                cmd = [sys.executable, os.path.join(SP, "脊髓统.py"), "verify", "--text", txt]
                if win:
                    cmd += ["--window", win]
                if p.get("exact"):
                    cmd += ["--exact"]
                if p.get("by"):
                    cmd += ["--by", str(p["by"])]
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                                       encoding="utf-8", errors="replace")
                    d = {}
                    try:
                        d = json.loads((r.stdout or "").strip().splitlines()[-1])
                    except Exception:
                        d = {}
                    out.append({"kind": kind, "ok": r.returncode == 0 and bool(d.get("ok")),
                                "text": txt, "window": win, "engine": d.get("engine"),
                                "why": d.get("why") or ((r.stdout or "")[-120:] if r.returncode else "看到期望串")})
                except Exception as e:
                    out.append({"kind": kind, "ok": None, "why": "expect 后置检查失败：%s" % e})
            elif win:
                try:
                    import 目标 as TG
                    w, why = TG.pick_window(win)
                    out.append({"kind": kind, "ok": bool(w), "window": win,
                                "why": "窗口在" if w else why})
                except Exception as e:
                    out.append({"kind": kind, "ok": None, "why": "窗口层不可用：%s" % e})
            else:
                out.append({"kind": kind, "ok": None, "why": "expect 需要 text 或 window"})
        else:
            out.append({"kind": kind, "ok": None, "why": "未知后置条件"})
    return out


def _why_parse(why):
    """把 真实事件 的 why 文本还原成 (op, args)。文本是 弧.py 写的自然语言，不是协议。"""
    w = str(why or "").strip()
    if w.startswith("launch "):
        return "launch", {"path": w[7:].strip()}
    if w.startswith("window "):
        m = re.match(r"window (.+?)\s+->", w)
        raw = m.group(1) if m else ""
        try:
            ts = json.loads(raw.replace("'", '"'))
        except Exception:
            ts = [x.strip().strip("'\"") for x in raw.strip("[]").split(",") if x.strip()]
        return "wait_window", {"titles": ts if isinstance(ts, list) else [raw]}
    if w.startswith("process "):
        m = re.match(r"process (\S+)\s+->\s*(.*)$", w)
        if m:
            return "wait_process", {"exe": m.group(1), "title": m.group(2).strip()}
        return "wait_process", {"exe": w[8:].strip()}
    if w.startswith("key "):
        k = re.split(r"[｜|]", w[4:], 1)[0].strip()
        return "key", {"key": k}
    if w.startswith("type "):
        m = re.match(r"type (\d+)", w)
        return "type", {"chars": int(m.group(1)) if m else None}
    if w.startswith("click "):
        m = re.match(r"click \((\d+),(\d+)\)", w)
        return "click", ({"x": int(m.group(1)), "y": int(m.group(2))} if m else {})
    if w.startswith("scroll"):
        m = re.search(r"scroll\s+(\w+)\s+(\d+)", w)
        return "scroll", ({"dir": m.group(1), "amount": int(m.group(2))} if m else {})
    if w.startswith("verify "):
        body = w[7:]
        m = re.match(r"(.*?)\s+(OK|FAIL)\b", body)
        return "verify", {"expect": (m.group(1) if m else body).strip()}
    if w.startswith("close_own "):
        return "close_own", {"title": w[10:].split("[")[0].strip()}
    if w.startswith("close "):
        return "close_window", {"title": w[6:].split("[")[0].strip()}
    if w.startswith("shot "):
        return "snapshot", {"file": os.path.basename(w[5:].strip())}
    if w in ("waited", "wait", "waiting"):
        return "wait", {}
    if w.startswith("msg "):
        return "msg", {"text": w[4:]}
    return "raw", {"text": w[:100]}


def _canon_step(st):
    st = dict(st or {})
    # 2026-12-13（flow-danger-verb-lists-divergent）：原来只做了 str().lower() 归一，另一套「步类型归一」
    # 散在这里；现在走 动词属性.canon()，与 任务.step_kind / 序列 的 verb 用同一个名字口径。
    # 表里没有的动词 canon() 原样返回（不猜、不改写），所以存量演示的 do 不会被悄悄改名。
    do = _动词属性.canon(str(st.get("do") or ""))
    if isinstance(st.get("args"), dict):
        args = dict(st["args"])
    else:
        args = {k: v for k, v in st.items()
                if k not in ("do", "window", "ok", "ms", "id", "demo", "title", "post")}
    return {"do": do, "args": args, "window": str(st.get("window") or ""),
            "ok": st.get("ok"), "ms": st.get("ms")}


def _norm_demos(ds, group):
    out = []
    for i, d in enumerate(ds or [], 1):
        if not isinstance(d, dict):
            continue
        if isinstance(d.get("steps"), list):
            out.append({"id": str(d.get("id") or d.get("demo") or "%s-%d" % (group, i)),
                        "steps": [_canon_step(s) for s in d["steps"] if isinstance(s, dict)],
                        "post": d.get("post")})
        elif d.get("do"):
            out.append({"id": "%s-%d" % (group, i), "steps": [_canon_step(d)]})
    return [d for d in out if d["steps"]]


def _event_groups(files=None):
    g = {}
    paths = files if files else glob.glob(os.path.join(RE, "**", "events.jsonl"), recursive=True)
    for p in paths:
        if not str(p).lower().endswith((".jsonl", ".json")):
            continue
        try:
            fh = open(p, encoding="utf-8", errors="replace")
        except Exception:
            continue
        with fh:
            for L in fh:
                L = L.strip()
                if not L:
                    continue
                try:
                    r = json.loads(L)
                except Exception:
                    continue
                if not isinstance(r, dict):
                    continue
                seq = r.get("seq") or ""
                if not seq or r.get("kind") not in ("arc_step", None):
                    continue
                g.setdefault(seq.split("#")[0], {}).setdefault(seq, []).append(r)
    out = {}
    for name, runs in g.items():
        demos = []
        for seq, rs in sorted(runs.items()):
            rs.sort(key=lambda x: x.get("step") or 0)
            steps = []
            for r in rs:
                why = str(r.get("why") or "")
                if not why:
                    continue
                op, args = _why_parse(why)
                steps.append(_canon_step({"do": op, "args": args, "window": r.get("window"),
                                          "ok": r.get("ok"), "ms": r.get("ms")}))
            if steps:
                demos.append({"id": seq, "steps": steps})
        if demos:
            out[name] = demos
    return out


def _struct_groups(files):
    out = {}
    for p in files or []:
        base = os.path.splitext(os.path.basename(str(p)))[0]
        try:
            raw = open(p, encoding="utf-8", errors="replace").read().strip()
        except Exception:
            continue
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            obj = []
            for L in raw.splitlines():
                try:
                    obj.append(json.loads(L))
                except Exception:
                    pass
        if isinstance(obj, dict) and isinstance(obj.get("demos"), list):
            g = obj.get("group") or base
            out.setdefault(g, []).extend(_norm_demos(obj["demos"], g))
        elif isinstance(obj, dict) and isinstance(obj.get("steps"), list):
            g = obj.get("group") or base
            out.setdefault(g, []).extend(_norm_demos([obj], g))
        elif isinstance(obj, list):
            for rec in obj:
                if not isinstance(rec, dict):
                    continue
                g = rec.get("group") or base
                if isinstance(rec.get("steps"), list) or rec.get("do"):
                    out.setdefault(g, []).extend(_norm_demos([rec], g))
    return out


def _load_demo_groups(files=None):
    groups = {}
    for g, ds in _event_groups(files).items():
        groups.setdefault(g, []).extend(ds)
    for g, ds in _struct_groups(files).items():
        groups.setdefault(g, []).extend(ds)
    return {g: ds for g, ds in groups.items() if ds}


def _pick_group(ref, groups):
    if ref and ref in groups:
        return ref, groups[ref]
    hits = [k for k in groups if ref and (ref in k or k in ref)]
    if len(hits) == 1:
        return hits[0], groups[hits[0]]
    return None, [{"group": k, "demos": len(groups[k])} for k in sorted(hits)[:12]]


def _vkey(v):
    try:
        return json.dumps(v, ensure_ascii=False, sort_keys=True)
    except Exception:
        return repr(v)


_FIELD_PARAM = {"titles": "window", "title": "title", "expect": "expect", "key": "key",
                "text": "text", "keyword": "keyword", "url": "url", "path": "path",
                "exe": "exe", "x": "x", "y": "y", "chars": "chars", "amount": "amount",
                "seconds": "seconds", "name": "name", "dir": "dir"}
_VOLATILE = {"file", "png", "shot", "raw", "ms", "effect", "handle", "seconds"}
_MISS = "<缺>"


def _diff_demos(demos):
    lens = [len(d.get("steps") or []) for d in demos]
    target = max(set(lens), key=lens.count) if lens else 0
    full = [d for d in demos if len(d.get("steps") or []) == target]
    excluded = [d.get("id") for d in demos if len(d.get("steps") or []) != target]
    demos = full or demos
    k = target if full else (min(lens) if lens else 0)
    out = {"demos": len(demos), "steps": k, "lens": lens, "excluded": excluded,
           "aligned": not excluded, "params": [], "constants": [],
           "unstable": [], "ok": [], "post": []}
    if k == 0:
        return out
    params, sig_by_field, name_by_sig = [], {}, {}
    for i in range(k):
        ops, wins = [], []
        for d in demos:
            st = (d.get("steps") or [])[i] if i < len(d.get("steps") or []) else {}
            ops.append(st.get("do"))
            wins.append(st.get("window") or "")
        if len(set(ops)) > 1:
            out["unstable"].append({"step": i + 1, "ops": ops,
                                    "why": "同一步动词不一致，演示不是同一条链"})
            continue
        keys = set()
        for d in demos:
            st = (d.get("steps") or [])[i]
            keys.update((st.get("args") or {}).keys())
        for field in sorted(keys):
            if field in _VOLATILE:
                continue
            vals = []
            for d in demos:
                st = (d.get("steps") or [])[i]
                vals.append((st.get("args") or {}).get(field, _MISS))
            sig = tuple(_vkey(v) for v in vals)
            distinct = set(sig)
            if len(distinct) == 1:
                if _MISS not in distinct and len(out["constants"]) < 12:
                    out["constants"].append({"step": i + 1, "field": field, "value": vals[0]})
                continue
            base = _FIELD_PARAM.get(field, field)
            if field in sig_by_field and sig_by_field[field][0] == sig:
                name = sig_by_field[field][1]
            elif sig in name_by_sig:
                name = name_by_sig[sig]
            else:
                name = base
                n = 2
                while name in name_by_sig.values() and name_by_sig.get(name) != sig:
                    name = "%s%d" % (base, n)
                    n += 1
            sig_by_field[field] = (sig, name)
            name_by_sig.setdefault(name, sig)
            uni = []
            for v in vals:
                if _vkey(v) not in [_vkey(x) for x in uni]:
                    uni.append(v)
            typ = "int" if all(isinstance(v, int) and not isinstance(v, bool) for v in uni) else "str"
            out["params"].append({"name": name, "field": "step%d.%s" % (i + 1, field),
                                  "step": i + 1, "values": uni[:8], "type": typ,
                                  "default": uni[0] if uni else None})
        if len(set(wins)) > 1:
            base = "window"
            sig = tuple(wins)
            if sig not in name_by_sig:
                name = base
                n = 2
                while name in name_by_sig:
                    name = "%s%d" % (base, n)
                    n += 1
                name_by_sig[name] = sig
                out["params"].append({"name": name, "field": "step%d.window" % (i + 1),
                                      "step": i + 1, "values": list(dict.fromkeys(wins))[:8],
                                      "type": "str", "default": wins[0]})
        known = [st.get("ok") for d in demos
                 for st in [(d.get("steps") or [])[i]] if st and st.get("ok") is not None]
        if known:
            out["ok"].append({"step": i + 1, "n": len(known),
                              "rate": round(sum(1 for x in known if x) / float(len(known)), 3)})
    out["post"] = _mine_post(demos)
    out["params"] = _dedupe_params(out["params"])
    return out


def _dedupe_params(ps):
    seen, out = set(), []
    for p in ps:
        k = (p.get("field"), p.get("name"))
        if k in seen:
            continue
        seen.add(k)
        out.append(p)
    return out


def _mine_post(demos):
    posts = []
    flags = [s.get("ok") for d in demos for s in (d.get("steps") or [])]
    if flags and all(x is True for x in flags):
        posts.append({"kind": "all_ok"})
    evid = []
    for d in demos:
        sts = [s for s in (d.get("steps") or [])
               if s.get("do") not in ("snapshot", "artifact", "raw", "wait", "msg")]
        if not sts:
            continue
        s = sts[-1]
        op, a = s.get("do"), s.get("args") or {}
        if op == "verify":
            e = str(a.get("expect") or "")
            m = re.match(r"bgone[:：]\s*(.+)$", e)
            if m:
                evid.append(("absent", m.group(1).strip()))
                continue
            m = re.match(r"(?:title|contains|exists)[:：]\s*(.+)$", e)
            if m:
                evid.append(("exists", m.group(1).strip()))
        elif op in ("close_window", "close_own"):
            t = str(a.get("title") or s.get("window") or "").strip()
            if t:
                evid.append(("absent", t))
        elif op == "wait_window":
            ts = a.get("titles") or []
            if ts:
                evid.append(("exists", str(ts[0]).strip()))
    if evid and len({_vkey(x) for x in evid}) == 1:
        mode, title = evid[0]
        if title and "{{" not in title:
            posts.append({"kind": "window", "title": title, "mode": mode})
    return posts


def _demo_list(a):
    groups = _load_demo_groups(a.file)
    rows = []
    for g, ds in groups.items():
        steps = [len(d.get("steps") or []) for d in ds]
        ok = sum(1 for d in ds if all(s.get("ok") is not False for s in (d.get("steps") or [])))
        rows.append({"group": g, "demos": len(ds),
                     "steps": max(set(steps), key=steps.count) if steps else 0,
                     "ok": ok})
    if a.group:
        rows = [r for r in rows if a.group in r["group"] or r["group"] in a.group]
    rows.sort(key=lambda r: (-r["demos"], r["group"]))
    if a.json:
        print(json.dumps({"ok": True, "n": len(rows), "groups": rows}, ensure_ascii=False, indent=1))
        return 0
    print("演示库 %s  共 %d 组  %s" % (RE, len(rows), _ts()))
    print("%-40s %6s %6s %8s" % ("组（同一条链的多次演示）", "演示", "步", "全成"))
    for r in rows[:max(1, int(a.limit or 30))]:
        print("%-40s %6d %6d %8s" % (r["group"][:40], r["demos"], r["steps"],
                                     "%d/%d" % (r["ok"], r["demos"])))
    if len(rows) > int(a.limit or 30):
        print("…另有 %d 组（--json 看全部）" % (len(rows) - int(a.limit or 30)))
    return 0


def _demo_diff(a):
    groups = _load_demo_groups(a.file)
    if not a.group:
        print(json.dumps({"ok": False, "why": "diff 要 --group（先 demo list）",
                          "groups": sorted(groups)[:10]}, ensure_ascii=False))
        return 2
    g, ds = _pick_group(a.group, groups)
    if not g:
        print(json.dumps({"ok": False, "why": "没有这组演示", "candidates": ds},
                         ensure_ascii=False))
        return 2
    if len(ds) < int(a.min_demos or 2):
        print(json.dumps({"ok": False, "why": "至少 %s 次演示才能差分" % (a.min_demos or 2),
                          "group": g, "demos": len(ds)}, ensure_ascii=False))
        return 2
    d = _diff_demos(ds)
    d.update({"ok": True, "group": g})
    if a.json:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    print("演示差分：%s ｜ %d 次演示 × %d 步 ｜ %s" % (
        g, d["demos"], d["steps"], "对齐" if d["aligned"] else "长度不齐 %s" % d["lens"]))
    print("可变输入（参数候选）：")
    for p in d["params"]:
        print("  {{%s}}  %-16s 观测 %s  %s" % (p["name"], p["field"],
                                             [str(x)[:24] for x in p["values"]], p["type"]))
    if not d["params"]:
        print("  （没有可变字段：输入恒定，只有时间/结果在变）")
    print("后置条件候选：")
    for p in d["post"]:
        print("  " + json.dumps(p, ensure_ascii=False))
    if d["unstable"]:
        print("不稳：%s" % json.dumps(d["unstable"], ensure_ascii=False))
    return 0


def _demo_learn(a):
    if not a.group or not a.id:
        print(json.dumps({"ok": False, "why": "learn 要 --group 和 --id"}, ensure_ascii=False))
        return 2
    groups = _load_demo_groups(a.file)
    g, ds = _pick_group(a.group, groups)
    if not g:
        print(json.dumps({"ok": False, "why": "没有这组演示", "candidates": ds},
                         ensure_ascii=False))
        return 2
    if len(ds) < int(a.min_demos or 2):
        print(json.dumps({"ok": False, "why": "至少 %s 次演示才能学" % (a.min_demos or 2),
                          "demos": len(ds)}, ensure_ascii=False))
        return 2
    d = _diff_demos(ds)
    arcs = _arc_names()
    notes = []
    params = {}
    steps = []
    if a.arc:
        if a.arc not in arcs and not any(a.arc in n for n in arcs):
            print(json.dumps({"ok": False, "why": "没有这条弧", "arc": a.arc,
                              "near": [n for n in arcs if a.arc[:4] in (n or "")]},
                             ensure_ascii=False))
            return 2
        steps = [{"do": "arc", "arc": a.arc}]
        if d["params"]:
            notes.append("演示里发现 %d 个可变输入，弧.py 不吃参数，已记在 demo.params 供改弧用"
                         % len(d["params"]))
    else:
        pmap = {(p["step"], p["field"].split(".", 1)[-1]): p for p in d["params"]}
        used = set()

        def pv(idx, field, val):
            p = pmap.get((idx, field))
            if not p or not isinstance(val, (str, int, float)):
                return val
            used.add(p["name"])
            return "{{%s}}" % p["name"]

        def win_for(idx):
            p = pmap.get((idx, "window"))
            if p:
                used.add(p["name"])
                return "{{%s}}" % p["name"]
            return (ds[0]["steps"][idx - 1].get("window") or "")

        cur = None
        for idx, st in enumerate(ds[0]["steps"], 1):
            op, args = st.get("do"), dict(st.get("args") or {})
            if op == "wait":
                if cur and cur["ops"]:
                    steps.append(cur)
                    cur = None
                sec = args.get("seconds", 0)
                if isinstance(sec, (int, float)) and sec >= 0:
                    steps.append({"do": "wait", "seconds": sec})
                continue
            if op in ("snapshot", "artifact", "raw", "verify"):
                continue
            if op == "click":
                o = {"do": "click"}
                for k in ("name", "x", "y", "button"):
                    if k in args:
                        o[k] = pv(idx, k, args[k])
            elif op == "type":
                if "text" not in args:
                    notes.append("第 %d 步只记了位数没有文本，跳过" % idx)
                    continue
                o = {"do": "type", "text": pv(idx, "text", args["text"])}
            elif op == "key":
                o = {"do": "key", "key": pv(idx, "key", args.get("key"))}
            elif op in ("scroll", "drag", "hover", "rclick", "dbl", "msg"):
                o = {"do": op}
                for k, v in args.items():
                    if k not in _VOLATILE and isinstance(v, (str, int, float)):
                        o[k] = pv(idx, k, v)
            else:
                notes.append("第 %d 步 %s 不能直接重放，跳过" % (idx, op))
                continue
            w = win_for(idx)
            if cur is None or cur.get("window") != w:
                if cur and cur["ops"]:
                    steps.append(cur)
                cur = {"do": "ops", "window": w, "ops": []}
            cur["ops"].append(o)
        if cur and cur["ops"]:
            steps.append(cur)
        if not steps:
            print(json.dumps({"ok": False, "why": "演示里没有可直接重放的动手段",
                              "params": d["params"]}, ensure_ascii=False))
            return 2
        for p in d["params"]:
            if p["name"] in used and p.get("default") is not None:
                params[p["name"]] = {"default": p["default"],
                                     "desc": "从 %d 次演示差分得到（%s）" % (d["demos"], p["field"])}
    post = [p for p in d["post"] if p.get("kind") in POST_KINDS]
    # 2026-12-13（flow-danger-verb-lists-divergent）：risk 也查表。原来只认「ops 批里含 ACT_VERBS 的」，
    # 于是 move/launch/close/run/type 这些「改世界但不落低层 op」的步骤会被算成 read；现在两步都看表：
    # 步自己的 do 是写动词，或它带的 ops 里有一个写动词，都算 write。
    risk = "write" if any(
        isinstance(s, dict) and (_动词属性.is_write(s.get("do")) or
                                 any(isinstance(o, dict) and _动词属性.is_write(o.get("do"))
                                     for o in (s.get("ops") or [])))
        for s in steps) else "read"
    if a.risk:
        risk = a.risk
    t = {"schema": 1, "id": a.id,
         "title": a.title or ("演示·" + g),
         "business": a.business or "演示",
         "risk": risk, "params": params, "steps": steps, "post": post,
         "demo": {"group": g, "demos": d["demos"], "aligned": d["aligned"],
                  "param_candidates": d["params"], "generated_at": _ts(),
                  "source": "demo-diff"}}
    errs, warns = _template_errors(t, arcs=arcs)
    out = {"ok": not errs, "id": a.id, "template": t, "errors": errs,
           "warnings": warns + notes, "path": None, "dry": bool(a.dry)}
    if errs:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 2
    if a.dry:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    dst = os.path.join(OUTD, a.id + ".chain.json")
    if os.path.exists(dst) and not a.force:
        print(json.dumps({"ok": False, "why": "已有同名模板；要覆盖加 --force（会先备份）",
                          "path": dst}, ensure_ascii=False))
        return 2
    os.makedirs(OUTD, exist_ok=True)
    if os.path.exists(dst):
        bak = dst + ".bak-before-demo-20261127"
        n = 1
        while os.path.exists(bak):
            bak = dst + ".bak-before-demo-20261127.%d" % n
            n += 1
        os.replace(dst, bak)
        print("backup", bak)
    _write_json(dst, t)
    libd = lib_reindex(write=True)
    out.update({"path": dst, "n": libd["n"]})
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def demo_main(a):
    if a.action == "list":
        return _demo_list(a)
    if a.action == "diff":
        return _demo_diff(a)
    if a.action == "learn":
        return _demo_learn(a)
    print(json.dumps({"ok": False, "why": "不认的 demo action", "action": a.action},
                     ensure_ascii=False))
    return 2


def lib_main(a):
    if a.action == "list":
        return _lib_list(a)
    if a.action == "show":
        return _lib_show(a)
    if a.action == "add":
        return _lib_add(a)
    if a.action == "check":
        return _lib_check(a)
    if a.action == "compile":
        return _lib_compile(a)
    if a.action == "run":
        return _lib_run(a)
    if a.action == "reindex":
        d = lib_reindex(write=True)
        print(json.dumps({"ok": True, "n": d["n"], "path": LIBF,
                          "businesses": d["businesses"]}, ensure_ascii=False))
        return 0
    print(json.dumps({"ok": False, "why": "不认的 action", "action": a.action}, ensure_ascii=False))
    return 2


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    m = sub.add_parser("mine"); m.add_argument("--min-runs", type=int, default=2); m.add_argument("--out")
    c = sub.add_parser("compile"); c.add_argument("--arc", required=True); c.add_argument("--out")
    c.add_argument("--window", help="把弧的窗口上下文写进每个动作（弧.py 内部会继承，ops 不会）")
    c.add_argument("--dry", action="store_true")
    sub.add_parser("list")
    b = sub.add_parser("bake"); b.add_argument("--file", required=True)
    ru = sub.add_parser("run"); ru.add_argument("--file", required=True); ru.add_argument("--owner", default="macrorun")
    lb = sub.add_parser("library")
    lb.add_argument("action", choices=["list", "show", "add", "check", "compile", "run", "reindex"])
    lb.add_argument("ref", nargs="?", help="模板 id / 标题片段（show/run 可直接给）")
    lb.add_argument("--id"); lb.add_argument("--file"); lb.add_argument("--arc")
    lb.add_argument("--title"); lb.add_argument("--business"); lb.add_argument("--risk")
    lb.add_argument("--window"); lb.add_argument("--set", action="append", default=[])
    lb.add_argument("--dry", action="store_true"); lb.add_argument("--allow-write", action="store_true")
    lb.add_argument("--owner", default="macrochain"); lb.add_argument("--force", action="store_true")
    lb.add_argument("--max-steps", type=int, default=40, help="一条链最多几步（默认 40）")
    lb.add_argument("--budget-ms", type=int, default=180000, help="整条链时间预算（毫秒，默认 180000）")
    lb.add_argument("--json", action="store_true"); lb.add_argument("--keep-going", action="store_true")
    lb.add_argument("--task", default="", help="续跑：已有 task 目录名（与宏计划 idem_key 必须一致）")
    lb.add_argument("--resume", action="store_true", help="续跑：按 task.json 真源与 executed 证据判跳过/交人")
    dm = sub.add_parser("demo")
    dm.add_argument("action", choices=["list", "diff", "learn"])
    dm.add_argument("--group"); dm.add_argument("--file", action="append", default=[])
    dm.add_argument("--id"); dm.add_argument("--arc"); dm.add_argument("--title")
    dm.add_argument("--business"); dm.add_argument("--risk"); dm.add_argument("--force", action="store_true")
    dm.add_argument("--dry", action="store_true"); dm.add_argument("--json", action="store_true")
    dm.add_argument("--min-demos", type=int, default=2); dm.add_argument("--limit", type=int, default=30)
    a = ap.parse_args()
    if a.cmd == "mine":
        return mine(a.min_runs, a.out)
    if a.cmd == "compile":
        return compile_arc(a.arc, a.out, a.dry, a.window)
    if a.cmd == "bake":
        return bake(a.file)
    if a.cmd == "run":
        return run(a.file, a.owner)
    if a.cmd == "library":
        return lib_main(a)
    if a.cmd == "demo":
        return demo_main(a)
    if a.cmd == "list":
        print(json.dumps(sorted(_arc_names()), ensure_ascii=False, indent=1))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    # 2026-11-25.43 整段宏（run/library run/demo）持续亮；mine/compile 这类只读不算「动手」
    _H = None
    try:
        _c0 = sys.argv[1] if len(sys.argv) > 1 else ""
        if _c0 in ("run", "library", "demo"):
            import 提示 as _H
            _H.begin("脊髓·宏", _c0)
    except Exception:
        _H = None
    try:
        sys.exit(main())
    finally:
        try:
            if _H is not None:
                _H.end()
        except Exception:
            pass


DANGER_SKIP_KEYS = ("title", "notes", "note", "post_note", "desc", "why", "hint",
                     "business", "id", "post", "expect", "assert")


def macro_danger(chain):
    """扫链里**所有替换后会被发出去**的字符串叶子，params.*.default 一并扫。

    2026-12-10 fix-1（复审 C2）：原来只扫 steps[].text/arc/verb、steps[].args、ops 的
    五个键，而 `{{t}}` 是**之后**才被替换的（宏.py:1154-1158 `_merge_params` → `_ph_fill`）：
    闸看到的是 "{{t}}"，默认值或 --set 给的「发布视频」在替换后才出现，闸已经放行了。
    这里改成递归扫整条 chain 的字符串（含 params 默认值），命中就在替换之前拦下；
    替换之后再扫一遍由 宏.py 的同一份词表负责（那条路连 脊髓统 的闸都不经过）。
    """
    try:
        import 恢复 as _R
        words = tuple(getattr(_R, "DANGER_WORDS", ()) or ())
    except Exception:
        words = ("发布", "提交", "支付", "下单", "登录", "删除")
    hits, seen = [], set()

    def _one(val, path):
        s = val.strip()
        if not s:
            return
        for w in words:
            if w in s:
                k = (path, w, s[:60])
                if k not in seen:
                    seen.add(k)
                    hits.append({"step": None, "path": path, "field": path,
                                 "word": w, "text": s[:60]})
                break

    def _walk(o, path):
        if isinstance(o, str):
            _one(o, path)
        elif isinstance(o, dict):
            for k, v in o.items():
                if str(k) in DANGER_SKIP_KEYS:
                    continue
                _walk(v, "%s.%s" % (path, k) if path else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o, 1):
                _walk(v, "%s[%d]" % (path, i))

    _walk(chain, "")
    # 命中的路径里带 steps[N]，把步号填回 step 字段（保持旧回执字段仍在）
    for h in hits:
        p = h.get("path") or ""
        if p.startswith("steps[") and "]" in p:
            try:
                h["step"] = int(p[len("steps["):p.index("]")])
            except Exception:
                pass
    return hits, words
