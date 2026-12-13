# -*- coding: utf-8 -*-
# 用途：服务与源码同源对账 —— 拉反射服务 GET /version，把「进程里跑的字节」与「磁盘现在的字节」逐模块比；
#       一致 exit 0，不一致 exit 1 并点名文件。附带换版前的回滚快照（--save-rollback）与回滚（--restore），
#       让「热重启失败能不能退回去」有载体、有实测。
"""服务与源码同源对账（2026-12-07 节点 ec8afb28）。

为什么要它：常驻反射服务是 import 一次就长期活着，改了 .py 不重启，进程里跑的还是旧字节。
2026-12-06 就撞过：CLI 跑新代码对、服务端 /act 还是旧的，光看 VERSION 号看不出来（号没动）。
这个脚本问的是同一件事：**跑着的那份，跟磁盘上这份，是不是同一份。**

用法:
  python 版本对账.py                      # 人读：pid / VERSION / 关键模块逐条（不一致的排前面）
  python 版本对账.py --json               # 机器读：单行 JSON（看门、别的脚本用这个）
  python 版本对账.py --port 8812          # 指定端口（测试副本用）
  python 版本对账.py --save-rollback      # 换版前：整片备份 + 绑定成「本次换版」的回滚点（.rollback\\BOUND-<port>.json）
  python 版本对账.py --restore            # 换版失败：写回**绑定**的那份（没有绑定就报错，不猜「最近一份」）
  python 版本对账.py --bound-rollback [--since <epoch>] [--json]
                                          # 只吐绑定的目录（看门用；--since = 绑定必须晚于该时刻）
                                          # --json：{ok,dir,port,file,legacy,created_epoch,reason}，
                                          #   纯 ASCII 输出（无控制台环境下中文路径不会解成乱码）
                                          # 显式传 --since 却是 0/非数 → rc=2 拒绝（不静默放过旧绑定）
  python 版本对账.py --allow-legacy        # 才认没有 port 字段的旧 BOUND.json（默认不认，防跨端口误用）
  python 版本对账.py --list-rollback      # 看有哪些回滚点、各自哪份代码

换版三步（与 交接\\脊髓-一句话上手.md 同文）:
  1) python 工具\\界面反射\\版本对账.py --save-rollback     # 留退路（服务在跑时先要求「跑着的 == 磁盘这份」）
                                                          # 同时把这份绑定成「本次换版」的回滚点
  2) 改代码
  3) powershell -File 工具\\看门.ps1 -Once -RestartNow       # 排空 → 退出 → 拉起 → 校验版本
     python 工具\\界面反射\\版本对账.py                      # 应为 exit 0
  第 3 步校验不过时，看门只回滚到**第 1 步绑定的那份**（BOUND-<port>.json，且必须建于在跑服务启动之后）；
  没有绑定就不动磁盘，直接报「没有绑定到本次换版的回滚点」——绝不拿「最近一份」凑。
  --restore 不带 --rollback-dir 时同样卡代际（M7）：拉不到 /version 判不了代际就 rc=1，一个字节都不写。

环境变量:
  REFLEX_PORT           默认端口（8811）
  SPINE_ROLLBACK_ROOT   回滚根，默认 工具\\界面反射\\.rollback；副本/沙箱测试指到临时目录用

退出码: 0 一致 / 1 不一致（或回滚失败）/ 2 服务不可达或 /version 不可用。
"""
import json
import os
import shutil
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import 模块指纹 as MF  # noqa: E402  共用「哪些算关键模块 / sha256 怎么算」的口径

ROLLBACK_ROOT = os.environ.get("SPINE_ROLLBACK_ROOT") or os.path.join(HERE, ".rollback")
# ↑ M7（review-2）：回滚根给个环境变量入口（SPINE_ROLLBACK_ROOT），副本/沙箱测试就不用去碰
#   这份仓库的真 .rollback；测试也可以直接改这个模块级变量（_bound_file/_list_candidates 都按它现算）。
DEFAULT_PORT = int(os.environ.get("REFLEX_PORT") or 8811)


def _p(s=""):
    try:
        print(s)
    except UnicodeEncodeError:
        print(s.encode("gbk", "replace").decode("gbk", "replace"))


def _pj(obj):
    """机器读一行 JSON（fix-5 / A②）：**纯 ASCII**（ensure_ascii=True）。

    为什么必须 ASCII：看门可能在「无控制台」形态下（WMI 拉起）跑，PowerShell 5.1 拿不到控制台
    句柄时 `[Console]::OutputEncoding` 设不上，管道按 OEM 代码页（936）解码 —— 非 ASCII 的中文路径
    到 PS 手里就是 `鍢庡槑` 这类乱码。转成 \\uXXXX 之后字节全是 ASCII，怎么解码都不坏，
    PS 侧 ConvertFrom-Json 再还原成真字符。人读输出照旧是中文。
    """
    print(json.dumps(obj, ensure_ascii=True, sort_keys=True))


def _short(h):
    return (h or "")[:12]


def fetch(port=None, timeout=3.0):
    """拉 /version；失败抛 RuntimeError（带人话原因）。"""
    port = int(port or DEFAULT_PORT)
    url = "http://127.0.0.1:%d/version" % port
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
    except Exception as e:
        raise RuntimeError("拉 %s 失败：%r（服务没起 / 端口不对 / 这版还没有 /version）" % (url, e))
    try:
        d = json.loads(raw)
    except Exception as e:
        raise RuntimeError("%s 回的不是 JSON：%r（多半是 404/500 的 HTML）" % (url, e))
    if not isinstance(d, dict) or "modules" not in d:
        raise RuntimeError("%s 回执缺 modules 字段（这版 /version 不是 2026-12-07 后的？）: %s"
                           % (url, str(d)[:200]))
    return d


def _svc_start_epoch(port=None):
    """在跑的反射服务启动时刻（epoch 秒）；判不了回 None。

    M7（review-2）：这是 restore() 不给 --rollback-dir 时的**代际下限**——本次换版的回滚点必须建于
    这个时刻之后。原来无参路径不带 since，「上一代留下的 BOUND.json」也算数（看门拿不到启动时刻时
    正好走到那儿），等于拿旧快照把当前代码钉成旧的。
    服务不可达/回执没有 started_at 时**不猜**（回 None）：没有代际就分不清绑定是哪一代的，
    宁可让人显式给目录，也不动磁盘。
    """
    try:
        d = fetch(port)
    except RuntimeError:
        return None
    sa = str(d.get("started_at") or "").strip()
    if not sa:
        return None
    try:
        import datetime as _dt
        return _dt.datetime.fromisoformat(sa.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def compare(d):
    """把 /version 回执算成「一致与否」。只判两件：VERSION 文件、关键模块逐条字节。

    C2（review-7 判据 2）：/version 的 unbacked（运行字节来自一个已不存在的文件）**不进 mismatch**，
    单独带出去；它不参与 ok —— 一个被删掉的文件不许把 ok 打成 false（否则换版闸永远回滚）。
    """
    vf = d.get("version_file") or {}
    mods = d.get("modules") or {}
    items = mods.get("items") or []
    unbacked = mods.get("unbacked") or []
    bad = [i for i in items if not i.get("match")]
    bad.sort(key=lambda i: i.get("file") or "")
    ok = bool(vf.get("match")) and bool(mods.get("ok")) and not bad and not mods.get("error")
    return {
        "ok": ok,
        "pid": d.get("pid"), "port": d.get("port"), "version": d.get("version"),
        "started_at": d.get("started_at"), "uptime_s": d.get("uptime_s"),
        "draining": bool(d.get("draining")),
        "version_file": vf,
        "modules": {"count": mods.get("count"), "match": mods.get("match"),
                    "mismatch": mods.get("mismatch"), "ok": bool(mods.get("ok")),
                    "error": mods.get("error") or "",
                    "checked": mods.get("checked"),
                    "unbacked_count": len(unbacked)},
        "mismatches": [{"module": i.get("module"), "file": i.get("file"),
                        "loaded_sha256": i.get("loaded_sha256"),
                        "disk_sha256": i.get("disk_sha256")} for i in bad],
        "unbacked": [{"module": i.get("module"), "file": i.get("file"),
                      "loaded_sha256": i.get("loaded_sha256"),
                      "note": i.get("note") or ""} for i in unbacked],
    }


def print_human(r, d):
    vf = r["version_file"]
    _p("服务 pid=%s 端口=%s VERSION=%s 启动=%s uptime=%.1fs draining=%s"
       % (r["pid"], r["port"], r["version"], r["started_at"], float(r["uptime_s"] or 0), r["draining"]))
    _p("VERSION 文件  %s  磁盘=%s  %s"
       % (vf.get("path") or "(没找到)", vf.get("disk") or "(空)",
          "一致" if vf.get("match") else "不一致"))
    m = r["modules"]
    _p("关键模块  %s 个  一致 %s  不一致 %s%s"
       % (m["count"], m["match"], m["mismatch"],
          ("  错误：" + m["error"]) if m["error"] else ""))
    if r["mismatches"]:
        _p("")
        _p("不一致的模块（进程里跑的 ≠ 磁盘上的）：")
        for i in r["mismatches"]:
            _p("  [不一致] %-28s %s" % (i["module"], i["file"]))
            _p("             加载=%s  磁盘=%s" % (_short(i["loaded_sha256"]), _short(i["disk_sha256"])))
        _p("")
        _p("→ 进程跑的是旧字节，得换版：")
        _p("   python 工具\\界面反射\\版本对账.py --save-rollback")
        _p("   powershell -File 工具\\看门.ps1 -Once -RestartNow")
    # 一致的模块逐条列（人读想要「这 30 多个都查过了」，但别淹掉结论）
    ok_items = [i for i in (d.get("modules", {}).get("items") or []) if i.get("match")]
    if ok_items:
        _p("")
        _p("已核对（一致）：")
        for i in ok_items:
            _p("  ok  %-28s %s  %s" % (i["module"], i["file"], _short(i["disk_sha256"])))
    if r.get("unbacked"):
        _p("")
        _p("运行字节来自已不存在的文件（unbacked，不计入不一致、不准把 ok 打成 false）：")
        for i in r["unbacked"]:
            _p("  [unbacked] %-24s %s  加载=%s" % (i["module"], i["file"], _short(i["loaded_sha256"])))
    _p("")
    _p("结论：%s（exit %d）" % ("一致 —— 跑着的就是磁盘上这份" if r["ok"] else "不一致", 0 if r["ok"] else 1))


# ==== C3（review-7 判据 6/7）：换版闸的「集合覆盖」判据 ====
# 原来的判据只有「/version ok 且 mismatch=0」：新进程少登记一个模块时，集合变小、剩下的仍逐条一致，
# 于是「收缩集合上判绿」——被收缩掉的那个模块等于没校验。定死两条硬条件：
#   ① 覆盖：新集合 ⊇ 换版前的集合（按文件路径比，少一个就是 shrink，必须判失败）；
#   ② 稳定：连续两次读数一致（间隔 interval，上限 cap_s），且没有 disk_sha256 为空的条目。
# 集合只算「磁盘上真实存在」的模块（unbacked 不进集合，见 模块指纹 口径 4）。
# 基线必须由「本次换版前的主进程」现取（--gate --baseline-out），不许拿上一代留下的文件顶。


def _mod_key(i):
    return str(i.get("file") or i.get("module") or "")


def _mod_set(d):
    mods = d.get("modules") or {}
    out = {}
    for i in (mods.get("items") or []):
        out[_mod_key(i)] = str(i.get("disk_sha256") or "")
    return out


def gate_capture(port=None, out=None):
    """换版前：把主进程当前的模块集合（文件 -> 磁盘 sha）存成基线文件。

    只收 disk_sha256 非空的条目（口径：磁盘上真实存在才算进集合）。老版本服务（还没有 unbacked
    口径）会把已删文件以 disk_sha256="" 报上来——那种不许进基线，否则新进程按新口径不再登记它，
    反而被判 shrink。
    """
    d = fetch(port)
    raw = _mod_set(d)
    files = {k: v for k, v in raw.items() if v}
    gone = [k for k, v in raw.items() if not v]
    base = {
        "port": d.get("port"), "pid": d.get("pid"), "started_at": d.get("started_at"),
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(files), "files": files,
        "unbacked": sorted(gone + [str(i.get("file") or "")
                                   for i in ((d.get("modules") or {}).get("unbacked") or [])]),
    }
    if out:
        p = out if os.path.isabs(out) else os.path.join(ROOT, out)
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(json.dumps(base, ensure_ascii=True, sort_keys=True))
        except OSError as e:
            raise RuntimeError("基线写不进 %s：%s" % (p, e))
    return base


def gate(baseline=None, port=None, cap_s=2.0, interval=0.2):
    """读到「稳定」再和基线比集合覆盖。返 dict，ok=能否放行换版。服务不可达抛 RuntimeError。"""
    t0 = time.time()
    reads = 0
    unstable = False
    prev = None
    d = None
    while True:
        d = fetch(port)
        reads += 1
        cur = _mod_set(d)
        if prev is not None and cur == prev:
            break
        prev = cur
        if (time.time() - t0) >= cap_s:
            unstable = True
            break
        time.sleep(interval)
    cur = _mod_set(d)
    base = (baseline or {}).get("files") or {}
    # 未登记 ≠ 收缩（12-13 修）：/version 的模块集合取决于进程加载路径，不是磁盘清单。
    # 主进程登记了、影子没登记的模块，只要磁盘上这个文件**还在、非空**，就只记 unregistered。
    #
    # 12-13 22:3x 再修（core-watchdog-rollback-eats-worktree 的根因）：原判据要求「字节与基线一致」
    # 才算未登记，可换版**本来就是要改字节**——于是每次换上改过代码的版本都被判 shrink，
    # 判换版失败，看门回滚把整个快照写回主树，工作副本一起被抹掉（22:22 / 22:24 / 22:28 连撞三次，
    # 每次都点名 事件流.py）。字节不一致不能当收缩依据：它是换版的正常形态。
    # 判据原意保留的另一半：不许把被删的模块偷偷摘掉——文件不存在、或 0 字节（被截断）才是真收缩。
    shrink, unregistered = [], []
    for k in [k for k in base if k not in cur]:
        p = k if os.path.isabs(k) else os.path.join(ROOT, k)
        try:
            present = bool(os.path.isfile(p)) and os.path.getsize(p) > 0
        except Exception:
            present = False
        (unregistered if present else shrink).append(k)
    shrink = sorted(shrink)
    unregistered = sorted(unregistered)
    extra = sorted([k for k in cur if k not in base])
    empty = sorted([k for k, v in cur.items() if not v])
    r = compare(d)
    ok = bool(r["ok"]) and not shrink and not empty and not unstable
    g = {
        "ok": ok, "reads": reads, "elapsed_s": round(time.time() - t0, 2),
        "unstable": unstable, "shrink": shrink, "unregistered": unregistered,
        "extra": extra, "empty_sha": empty,
        "baseline_count": len(base), "count": len(cur),
        "baseline_pid": (baseline or {}).get("pid"), "pid": d.get("pid"),
        "compare": r, "reason": [],
    }
    g["reason"] = gate_reason(g)
    return g


def gate_reason(g):
    """把 gate() 的结果说成一句人话（看门直接把它写进日志/回执）。"""
    if g["unstable"]:
        return ["集合 %d 次读数仍在变（上限 2s）：判失败" % g["reads"]]
    if g["shrink"]:
        return ["预检=shrink：新集合比换版前少 %d 个（%s）—— 收缩集合不许判绿"
                % (len(g["shrink"]), ", ".join(os.path.basename(x) for x in g["shrink"]))]
    if g["empty_sha"]:
        return ["有模块读不到磁盘字节（disk_sha256 为空：%s）"
                % ", ".join(os.path.basename(x) for x in g["empty_sha"])]
    r = g["compare"]
    if r["mismatches"]:
        return ["不一致的模块：%s" % ", ".join(str(i.get("module")) for i in r["mismatches"])]
    if not (r.get("version_file") or {}).get("match"):
        return ["VERSION 文件不一致"]
    if not g["ok"]:
        return ["模块集合 ok=%s（原因未归类）" % (r["modules"].get("ok"),)]
    note = ""
    if g.get("unregistered"):
        note = "；未登记 %d 个（磁盘字节与基线一致、进程未加载，不算收缩：%s）" % (
            len(g["unregistered"]),
            ", ".join(os.path.basename(x) for x in g["unregistered"]))
    return ["覆盖 %d 个模块且稳定（%d 次读数，%.2fs）%s" % (g["count"], g["reads"], g["elapsed_s"], note)]


def print_gate(g):
    c = g["compare"]
    _p("闸门 %s  pid=%s  集合=%d 个（基线 %d）  读数=%d  %.2fs"
       % ("放行" if g["ok"] else "拒绝", g["pid"], g["count"], g["baseline_count"],
          g["reads"], g["elapsed_s"]))
    _p("关键模块  一致 %s  不一致 %s  unbacked %s"
       % (c["modules"].get("match"), c["modules"].get("mismatch"),
          c["modules"].get("unbacked_count")))
    if g["extra"]:
        _p("新增（基线里没有，不算失败）：%s" % ", ".join(os.path.basename(x) for x in g["extra"]))
    for line in g["reason"]:
        _p("→ " + line)


# ==== 回滚快照 ====
# 回滚载体口径：**换版前，把「反射服务会加载的那一片代码」整片备份**，不是只备 /version 报上来的那几件
# （首次换版时老服务根本没有 /version，正是要能退回去的时候）。范围：
#   工具\界面反射\**.py（递归，排除 .rollback\temp\__pycache__\_bak*）+ 工具\看门.ps1 + VERSION
# 换版三步里的第 1 步就是它；第 3 步若新服务起不来/版本校验不过，看门调用 --restore 写回，再拉起旧版。
SNAP_ROOTS = ["工具/界面反射"]
# C5（review-3）：VERSION 在 工具\界面反射\VERSION，不是仓库根下——原来写成 "VERSION" 被
# _snapshot_files 的 exists 判断静默跳过，快照里根本没有 VERSION，回滚后 /version 报的还是新版号。
SNAP_EXTRA = ["工具/看门.ps1", "工具/界面反射/VERSION"]
_SKIP_DIRS = {".rollback", "temp", "__pycache__", ".git", "node_modules", ".pytest_cache"}


def _snapshot_files():
    """要备份的相对路径清单（正斜杠，相对仓库根）。"""
    out = []
    for rel in SNAP_ROOTS:
        base = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in _SKIP_DIRS and not d.startswith("_bak")]
            for fn in filenames:
                if not fn.lower().endswith(".py"):
                    continue
                if fn.startswith("_bak") or ".bak" in fn.lower():
                    continue
                out.append(MF.rel(os.path.join(dirpath, fn)))
    for rel in SNAP_EXTRA:
        p = os.path.join(ROOT, rel.replace("/", os.sep))
        if os.path.isfile(p):
            out.append(rel)
    return sorted(set(out))


def _copy(src, dst):
    d = os.path.dirname(dst)
    if d:
        os.makedirs(d, exist_ok=True)
    shutil.copy2(src, dst)


def _inconsistent_why(r):
    """M2（fix-7）：如实说「哪里不一致」。

    以前在 save_rollback 里写 `r["modules"]["mismatch"] or 1`：模块清单为空时 mismatch=0，
    被 `or 1` 说成「1 个模块不同步」——把人指向「某个模块改了」，而真因是 ROOT / 排除规则
    把模块全滤掉了（/version 报 0 个关键模块）。这里按 count / mismatch / version_file 分档说。
    """
    mods = r.get("modules") or {}
    n = int(mods.get("mismatch") or 0)
    if n > 0:
        return "%d 个模块不同步" % n
    vf = r.get("version_file") or {}
    if not vf.get("match"):
        return "VERSION 不一致"
    if mods.get("error"):
        return "对账出错：%s" % str(mods.get("error"))[:120]
    if int(mods.get("count") or 0) == 0:
        return "关键模块清单为空（0 个模块，不是模块不同步）"
    return "对账判不一致（模块 %d 个，其中一致 %d 个）" % (
        int(mods.get("count") or 0), int(mods.get("match") or 0))


def save_rollback(port=None, label="", force=False):
    """换版前留退路：把当前磁盘上的那片代码整片备份。

    闸门：如果服务活着且 /version 说「已经不一致」，就拒绝备份——那时盘上是半改状态，备份它没意义。
    服务不在（或这版还没 /version）：照常备份磁盘，manifest 标 baseline="disk" 并写清楚。
    --force：明知道已经不一致也照备份，manifest 记 gate.forced=True（minor 8：换版闸自己回滚后
    又要留下一份「回滚后现状」，不能因为不一致就永远建不出新绑定）。

    minor 8：绑定里记下**备份那一刻在跑的进程**（pid/启动时刻 svc_epoch），换版后判代际就看它——
    不再只看 created_epoch 与「现在在跑的启动时刻」比大小（备份必然早于重启，那样比永远 rc=1）。
    """
    gate = {"reachable": False, "consistent": None, "note": ""}
    d = None
    try:
        d = fetch(port)
        r = compare(d)
        gate = {"reachable": True, "consistent": bool(r["ok"]),
                "note": "服务 pid=%s VERSION=%s" % (r["pid"], r["version"])}
        if not r["ok"]:
            if not force:
                _p("拒绝备份：服务与磁盘已经不一致（%s），先统一再备份。" % _inconsistent_why(r))
                for i in r["mismatches"]:
                    _p("  [不一致] %s" % i["file"])
                _p("（想要的是「换版前的同源状态」；半改状态备份回去只会把旧代码钉在磁盘上。）")
                _p("（确实要按磁盘现状留一份：加 --force，manifest 会标 gate.forced=true。）")
                return 1
            gate["forced"] = True
            gate["note"] += "（--force：按磁盘现状备份，不一致 %d 个）" % int(r["mismatches"].__len__())
            gate["mismatch_files"] = [i.get("file") for i in r["mismatches"]]
            _p("--force：服务与磁盘不一致（%s），仍按磁盘现状备份。" % _inconsistent_why(r))
    except RuntimeError as e:
        gate["note"] = "服务不可达或不支持 /version（首次换版正常）：%s" % str(e)[:160]

    # minor 8：备份时在跑的那个进程 = 本次换版的「上一代」；绑定带着它，判代际不再靠时间大小猜。
    _svc = {"pid": None, "started_at": None, "epoch": None}
    if gate.get("reachable") and isinstance(d, dict):
        try:
            _svc["pid"] = d.get("pid")
            _sa = str(d.get("started_at") or "")
            if _sa:
                _svc["started_at"] = _sa
                import datetime as _dt
                _svc["epoch"] = _dt.datetime.fromisoformat(_sa.replace("Z", "+00:00")).timestamp()
        except Exception:
            pass

    files_rel = _snapshot_files()
    if not files_rel:
        _p("没有可备份的文件（检查 %s 是否存在）" % os.path.join(ROOT, SNAP_ROOTS[0]))
        return 1
    ts = time.strftime("%Y%m%d-%H%M%S")
    if label:
        ts += "-" + "".join(c for c in label if c.isalnum() or c in "-_")[:24]
    out = os.path.join(ROLLBACK_ROOT, ts)
    if os.path.exists(out):
        _p("回滚点已存在且同名：%s（同一秒内重复备份，换个 --label）" % out)
        return 2
    files = []
    total = 0
    for rel in files_rel:
        src = os.path.join(ROOT, rel.replace("/", os.sep))
        dst = os.path.join(out, "files", rel.replace("/", os.sep))
        _copy(src, dst)
        # M1：校验一律不吃 sha 缓存（同尺寸改字节 + 拍回 mtime 能把缓存骗过去）
        h = MF.sha256_of(dst, no_cache=True)
        if h != MF.sha256_of(src, no_cache=True):
            _p("备份校验失败：%s（备份 %s ≠ 源 %s）"
               % (rel, _short(h), _short(MF.sha256_of(src, no_cache=True))))
            return 1
        sz = os.path.getsize(dst)
        total += sz
        files.append({"file": rel, "sha256": h, "size": sz, "backup": "files/" + rel})
    man = {"created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "label": label,
           "created_epoch": round(time.time(), 3),
           # m3（review-5）：快照自己记下属于哪个端口——显式 --rollback-dir 的 port 闸靠它。
           # 旧快照没有这个字段，restore 会打印一行「旧快照无端口」并照旧写回（不阻塞回滚）。
           "port": int(port or DEFAULT_PORT),
           "baseline": ("version" if gate["consistent"] else "disk"),
           "gate": gate, "count": len(files), "bytes": total,
           # minor 8：备份那一刻在跑的进程（换版的「上一代」），判代际用它而不是靠时间大小猜
           "svc": _svc,
           "version": (d.get("version") if gate["consistent"] else None),
           "files": files}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    _bind_rollback(out, man, port, _svc)
    _p("回滚点已建：%s" % out)
    # m4（review-3）：原来这里硬写「含 VERSION、看门.ps1」——VERSION 路径写错时它照样这么印，
    # 读到的人会以为快照里有 VERSION。改成按实际清单拼，没有就不说。
    _extra = [f for f in files_rel if f not in _snap_root_files()]
    _has_v = "工具/界面反射/VERSION" in files_rel
    _p("  %s；备份 %d 个文件 / %.2f MB%s"
       % (gate["note"] or "服务未起", len(files), total / 1048576.0,
          ("（含 %s）" % "、".join(["VERSION" if f.endswith("/VERSION") else os.path.basename(f)
                                   for f in _extra]) if _extra else "（不含 VERSION/看门.ps1——这两个文件不在）")))
    _p("  已绑定为「本次换版」的回滚点（%s）——下次服务启动后这份绑定自动失效"
       % os.path.basename(_bound_file(port)))
    _p("  手工回滚：python 工具\\界面反射\\版本对账.py --restore --rollback-dir \"%s\"" % out)
    return 0


def _snap_root_files():
    """SNAP_ROOTS 递归出来的那部分（用来区分「额外件」）。"""
    out = set()
    for rel in SNAP_ROOTS:
        base = os.path.join(ROOT, rel.replace("/", os.sep))
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in _SKIP_DIRS and not d.startswith("_bak")]
            for fn in filenames:
                if fn.lower().endswith(".py") and not fn.startswith("_bak") and ".bak" not in fn.lower():
                    out.add(MF.rel(os.path.join(dirpath, fn)))
    return out


# ==== 「本次换版」的回滚点绑定 ====
# 换版三步：1 备份 → 2 改代码 → 3 看门重启校验。第 3 步要回滚的是「这次换版之前」的状态，
# 不是「.rollback 下最近一份」——最近一份可能是上一次换版的、或者是探针留下的（review 实测踩过：
# 探针快照与生产同字节，回滚后什么都没退回）。所以备份成功时把这份写入 BOUND.json，
# 看门只认绑定，且绑定必须**建于当前这个在跑的服务启动之后**（--since），隔一次启动即失效。
# 绑定文件的路径按 ROLLBACK_ROOT 现算（见 _bound_file），测试把根指到沙箱时不会写脏真目录。


def _bound_file(port=None):
    # 文件名跟 ROLLBACK_ROOT 走（测试会把 ROLLBACK_ROOT 指到沙箱，不能写死导入时的路径）。
    # m9（review-3）：BOUND 原来全局一份，副本端口（8898）备份会把生产 8811 的绑定顶掉。
    # 现在按端口各存一份 BOUND-<port>.json；BOUND.json 只作「最近一次」的别名（人看/旧脚本读）。
    p = int(port or DEFAULT_PORT)
    return os.path.join(ROLLBACK_ROOT, "BOUND-%d.json" % p)


def _bound_alias_file():
    return os.path.join(ROLLBACK_ROOT, "BOUND.json")


def _bind_rollback(d, man, port=None, svc=None):
    try:
        os.makedirs(ROLLBACK_ROOT, exist_ok=True)
        _svc = (svc or {}) if isinstance(svc, dict) else {}
        b = {"dir": os.path.abspath(d), "name": os.path.basename(os.path.abspath(d)),
             "created_at": man.get("created_at"), "created_epoch": man.get("created_epoch") or time.time(),
             "label": man.get("label"), "version": man.get("version"),
             "port": int(port or DEFAULT_PORT),
             # minor 8：备份时在跑的进程（上一代）。bound_rollback 判代际优先看这两个字段。
             "svc_epoch": _svc.get("epoch"),
             "svc_started_at": _svc.get("started_at"),
             "svc_pid": _svc.get("pid"),
             "count": man.get("count")}
        for _pth in {_bound_file(port), _bound_alias_file()}:
            try:
                with open(_pth, "w", encoding="utf-8") as f:
                    json.dump(b, f, ensure_ascii=False, indent=1)
            except Exception as e:
                _p("绑定回滚点失败（%s）：%r（--restore 仍需显式给 --rollback-dir）" % (_pth, e))
        return True
    except Exception as e:
        _p("绑定回滚点失败（%s）：%r（--restore 仍需显式给 --rollback-dir）" % (_bound_file(port), e))
        return False


def bound_rollback(since_epoch=None, port=None, allow_legacy=False, why=None, src_out=None):
    """读「本次换版」的绑定；给了 since_epoch 就要求绑定建于它之后（= 本次在跑的服务启动之后）。

    m9：先读本端口那份 BOUND-<port>.json；没有才退回 BOUND.json。
    fix-5（C③）：别名 BOUND.json **不许跨端口被认**。规则三条：
      * 本端口 BOUND-<port>.json：port 字段必须等于 --port（不等 → 不认，写明原因）；
      * 别名 BOUND.json 带 port 字段：必须等于 --port，否则不认（跨端口一律拒，--allow-legacy 也不解）；
      * 别名 BOUND.json **没有** port 字段（旧版 legacy 写的）：默认不认，只有显式 --allow-legacy 才认。
    why 传一个 list 进来可以拿到「为什么没认」，看门会把这句话写进日志/告警。

    回 "" 表示没有可用绑定（文件不在 / 目录丢了 / 建于旧服务时代 / 跨端口）——
    这时宁可不回滚，也不拿旧快照乱写。

    m1（review-5）：传一个 dict 给 src_out，可以拿到「这次到底命中了哪个文件」及其
    created_epoch/port/version。--bound-rollback --json 的回执必须按**命中的那份**报
    legacy/created_epoch，不能再一律去读别名 BOUND.json（否则 port 级绑定会被标成
    legacy:true / created_epoch:null，回执误导排障）。
    """
    def _no(m):
        if why is not None:
            why.append(m)
        return ""

    cands = [("bound", _bound_file(port)), ("alias", _bound_alias_file())]
    b = None
    src = ""
    for kind, pth in cands:
        if not os.path.isfile(pth):
            if kind == "bound":
                _no("%s 不在" % os.path.basename(pth))
            continue
        try:
            obj = json.load(open(pth, encoding="utf-8"))
        except Exception as e:
            _no("%s 读不出：%r" % (os.path.basename(pth), e))
            continue
        if not isinstance(obj, dict):
            _no("%s 不是 JSON 对象" % os.path.basename(pth))
            continue
        _bp = obj.get("port")
        if _bp is None:
            if kind == "alias":
                if not allow_legacy:
                    _no("BOUND.json 是 legacy 格式（无 port 字段），默认不认；确要兼容加 --allow-legacy")
                    continue
                _no("BOUND.json 是 legacy 格式（无 port 字段），按 --allow-legacy 兼容接受")
            b, src = obj, ("legacy-alias" if kind == "alias" else kind)
            break
        try:
            _bpi = int(_bp)
        except Exception:
            _no("%s 的 port 字段不是整数（%r），不认" % (os.path.basename(pth), _bp))
            continue
        if port is not None and _bpi != int(port):
            _no("%s 是端口 %d 的绑定，不是 %d（跨端口不认）"
                % (os.path.basename(pth), _bpi, int(port)))
            continue
        b, src = obj, ("alias" if kind == "alias" else kind)
        break
    if not b:
        return ""
    d = str(b.get("dir") or "")
    if not d or not os.path.isfile(os.path.join(d, "manifest.json")):
        return _no("绑定指向的快照不在了（%s 缺 manifest.json）" % (d or "空路径"))
    if since_epoch:
        try:
            _se = float(since_epoch)
            _svc_ep = b.get("svc_epoch")
            if _svc_ep is not None:
                # minor 8：新格式绑定记了「备份那一刻在跑的进程」（svc_epoch）。判据只问一件事：
                # 这份绑定是不是**现在这个在跑进程**留下的。正常流程里 --save-rollback 与换版是同一次
                # 在跑进程（svc_epoch == since）→ 必须放行；只有 svc_epoch 明显早于 since（绑定属于
                # 上一代、之后服务又重启过）才拒，因为那时代码可能已经换了、快照不再是「本次换版前」。
                # 旧写法拿 created_epoch 跟 since 比（备份必然早于重启），次次 rc=1，回滚通道等于断路。
                if float(_svc_ep) < _se - 0.5:
                    return _no("绑定的 svc_epoch=%.3f 早于在跑服务启动 %.3f：这是上一代留下的绑定"
                               "（备份之后服务又起过），不是「本次换版前」那份，不认"
                               % (float(_svc_ep), _se))
            else:
                # 旧格式绑定（没 svc_epoch）：退回老判据 —— created_epoch 必须晚于在跑服务启动。
                # 一次重启后它必然判「上一代」，所以 --save-rollback 换代写新格式才有意义（minor 8）。
                if float(b.get("created_epoch") or 0) <= _se:
                    return _no("旧格式绑定（无 svc_epoch）建于 %.3f，不晚于在跑服务的启动时刻 %.3f"
                               "（上一代留下的，不算本次；下次换版 --save-rollback 会写新格式）"
                               % (float(b.get("created_epoch") or 0), _se))
        except Exception:
            return _no("绑定的代际字段（svc_epoch/created_epoch）读不出，判不了代际")
    if src == "legacy-alias" and why is not None:
        why.append("用了 legacy 别名 BOUND.json（无 port 字段，--allow-legacy）")
    if why is not None:
        why.append("取自 %s（%s）" % (os.path.basename(_bound_alias_file() if src.endswith("alias") else _bound_file(port)), src))
    if src_out is not None:
        # m1：把「命中哪份文件、那份写了什么」原样带回去，回执不再靠猜/靠别名。
        src_out["src"] = src
        src_out["file"] = os.path.basename(
            _bound_alias_file() if (src.endswith("alias")) else _bound_file(port))
        src_out["created_epoch"] = b.get("created_epoch")
        src_out["port"] = b.get("port")
        src_out["version"] = b.get("version")
    return d


def list_rollback():
    if not os.path.isdir(ROLLBACK_ROOT):
        _p("还没有回滚点（%s 不存在）" % ROLLBACK_ROOT)
        return 0
    names = sorted([n for n in os.listdir(ROLLBACK_ROOT)
                    if os.path.isfile(os.path.join(ROLLBACK_ROOT, n, "manifest.json"))], reverse=True)
    if not names:
        _p("还没有回滚点（%s 下没有 manifest.json）" % ROLLBACK_ROOT)
        return 0
    for n in names:
        try:
            man = json.load(open(os.path.join(ROLLBACK_ROOT, n, "manifest.json"), encoding="utf-8"))
        except Exception as e:
            _p("%-30s manifest 读不出：%r" % (n, e))
            continue
        _p("%-30s VERSION=%-14s 基线=%-8s 文件 %d 个  建于 %s"
           % (n, man.get("version") or "-", man.get("baseline") or "-",
              man.get("count") or len(man.get("files") or []), man.get("created_at")))
    return 0


def _latest_rollback():
    """名字最新的那个回滚点。**只给 --list 候选/测试挑目录用**，restore 不再拿它当默认值——
    换版失败时「最近一份」可能不是这次换版前的状态（见 BOUND.json 那段注释）。"""
    if not os.path.isdir(ROLLBACK_ROOT):
        return ""
    names = sorted([n for n in os.listdir(ROLLBACK_ROOT)
                    if os.path.isfile(os.path.join(ROLLBACK_ROOT, n, "manifest.json"))], reverse=True)
    return os.path.join(ROLLBACK_ROOT, names[0]) if names else ""


def _list_candidates(limit=8):
    """把 .rollback 下的候选点列出来（人读用；返回名字列表）。"""
    names = []
    if os.path.isdir(ROLLBACK_ROOT):
        names = sorted([n for n in os.listdir(ROLLBACK_ROOT)
                        if os.path.isfile(os.path.join(ROLLBACK_ROOT, n, "manifest.json"))], reverse=True)
    for n in names[:limit]:
        _p("  候选：%s" % os.path.join(ROLLBACK_ROOT, n))
    return names


def restore(rollback_dir=None, port=None, allow_legacy=False, force_dir=False):
    """把备份写回磁盘；逐个校验写回的 sha256，任何一条不符就报错退出 1。

    两个入口都要过代际闸（M7 review-2）：
      * 给了 --rollback-dir：按给定的那份写回（看门从 --bound-rollback 拿到绑定的目录后传进来）；
      * 没给：只认 BOUND-<port>.json（或 BOUND.json）的绑定，且必须**建于当前在跑服务的启动时刻之后**；
        服务不可达（判不了代际）或绑定更旧，就 rc=1 并列出候选，一个字节都不动。
    原来无参路径不带 since，会把上一代留下的绑定当成这次的——那正是「回滚后什么都没退回」的来源。
    m3（review-3）：代际源一律按 --port 问（默认 8811）；原来写死问 8811，副本端口（8898）的
    --restore 拿的是生产的启动时刻，代际判定整个错位。
    """
    d = rollback_dir or ""
    if not d:
        _why = []          # fix-5（C③）：把「为什么没认这份绑定」带回来，别只说「没有可用绑定」
        since = _svc_start_epoch(port)
        if since is None:
            _p("判不了代际：拉不到 /version（服务没起/端口不对：%s），不知道现在跑的是哪一代。"
               % ("端口 %s" % (port or DEFAULT_PORT)))
            _p("要回滚请显式给回滚点：--rollback-dir <目录>（看门重启时自动传绑定的那份）")
            _list_candidates()
            return 1
        d = bound_rollback(since, port, allow_legacy, _why)
        if d:
            _p("用绑定的回滚点（%s，建于 %s 之后）：%s"
               % (os.path.basename(_bound_file(port)),
                  time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(since)), d))
        else:
            _p("没有可用绑定：%s 不在，或它建于 %.3f 之前（上一代换版留下的，不算本次）"
               % (os.path.basename(_bound_file(port)), since))
            for _m in _why:
                _p("  原因：" + _m)
            _list_candidates()
            return 1
    man_path = os.path.join(d, "manifest.json")
    if not os.path.isfile(man_path):
        _p("不是回滚点（缺 manifest.json）：%s" % d)
        return 1
    man = json.load(open(man_path, encoding="utf-8"))
    # m3（review-5）：显式 --rollback-dir 以前对「这份快照属于谁」一眼不看——任意目录只要带
    # manifest.json 就照写 ROOT（实测把 8898 的快照写进生产树也会 rc=0）。手抄路径时极易写错树。
    # 现在两道：
    #   * port 闸（结构性）：manifest.port 存在且 ≠ --port → rc=1 拒绝，确要写回显式加 --force-dir；
    #   * version 口径（说明性）：回滚本来就要把 VERSION 改回旧的，所以不做硬闸，但把
    #     「当前磁盘 VERSION / 快照 VERSION」都打出来，让人看得见自己写回的是哪一代。
    _man_port = man.get("port")
    if _man_port is None:
        _p("  端口：这份快照没记 port（旧快照，manifest 无该字段），只按 --port %s 写回"
           % (port if port is not None else DEFAULT_PORT))
    if _man_port is not None and port is not None:
        try:
            _mp = int(_man_port)
        except Exception:
            _mp = None
        if _mp is not None and _mp != int(port):
            if not force_dir:
                _p("拒绝写回：这份快照属于端口 %d，不是 --port %d（%s）" % (_mp, int(port), d))
                _p("  结构性不符（多半抄了别的端口的快照）。确要写回请显式加 --force-dir。")
                return 1
            _p("（--force-dir）快照属于端口 %d，仍按 --port %d 写回：%s" % (_mp, int(port), d))
    _cur_ver = ""
    try:
        with open(os.path.join(ROOT, "工具", "界面反射", "VERSION"), encoding="utf-8") as _vf:
            _cur_ver = _vf.read().strip()
    except Exception:
        _cur_ver = ""
    if man.get("version"):
        _p("版本：快照=%s 当前磁盘=%s%s"
           % (man.get("version"), _cur_ver or "?",
              "（不同属正常：回滚就是把 VERSION 写回快照那一代）"
              if (_cur_ver and man.get("version") != _cur_ver) else ""))
    _p("回滚到：%s（VERSION=%s，原 pid=%s，建于 %s）"
       % (d, man.get("version"), man.get("pid"), man.get("created_at")))
    bad = 0
    for it in man.get("files") or []:
        src = os.path.join(d, it["backup"].replace("/", os.sep))
        dst = os.path.join(ROOT, it["file"].replace("/", os.sep))
        if not os.path.isfile(src):
            _p("  [缺] %s（备份文件不在：%s）" % (it["file"], src))
            bad += 1
            continue
        _copy(src, dst)
        got = MF.sha256_of(dst, no_cache=True)
        if got != it.get("sha256"):
            _p("  [坏] %s 写回后 sha=%s ≠ 期望 %s" % (it["file"], _short(got), _short(it.get("sha256"))))
            bad += 1
        else:
            _p("  ok  %s  %s" % (it["file"], _short(got)))
    if bad:
        _p("回滚未完全成功：%d 个文件有问题（服务当前状态不可信）" % bad)
        return 1
    _p("回滚完成：%d 个文件已写回（重启服务后即生效）" % len(man.get("files") or []))
    return 0


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in a
    allow_legacy = "--allow-legacy" in a
    port = None
    if "--port" in a:
        i = a.index("--port")
        try:
            port = int(a[i + 1])
        except Exception:
            _p("--port 后面要跟端口号")
            return 2
    label = ""
    if "--label" in a:
        i = a.index("--label")
        label = a[i + 1] if i + 1 < len(a) else ""

    if "--gate" in a:
        # C3：换版闸。三种用法：
        #   --gate --port P --baseline-out F     换版前取基线（主进程此刻的集合）
        #   --gate --port P --baseline-file F    影子/新进程：稳定读 + ⊇ 基线 + 无空 sha + 逐条一致
        # --cap 秒：稳定等待上限（默认 2s，间隔 200ms）
        cap = 2.0
        if "--cap" in a:
            try:
                cap = float(a[a.index("--cap") + 1])
            except Exception:
                cap = 2.0
        bf = a[a.index("--baseline-file") + 1] if "--baseline-file" in a and a.index("--baseline-file") + 1 < len(a) else ""
        bo = a[a.index("--baseline-out") + 1] if "--baseline-out" in a and a.index("--baseline-out") + 1 < len(a) else ""
        try:
            if bo:
                base = gate_capture(port, bo)
                if as_json:
                    _pj({"ok": True, "rc": 0, "mode": "capture", "count": base["count"],
                         "pid": base["pid"], "baseline_file": bo})
                else:
                    _p("基线已写：%s（%d 个模块，pid=%s）" % (bo, base["count"], base["pid"]))
                return 0
            bl = None
            if bf:
                p = bf if os.path.isabs(bf) else os.path.join(ROOT, bf)
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        bl = json.loads(f.read())
                except (OSError, ValueError) as e:
                    msg = "基线读不出来（%s）：%s" % (p, e)
                    if as_json:
                        _pj({"ok": False, "rc": 2, "reason": [msg]})
                    else:
                        _p(msg)
                    return 2
            g = gate(bl, port, cap_s=cap)
        except RuntimeError as e:
            if as_json:
                _pj({"ok": False, "rc": 2, "error": str(e)})
            else:
                _p(str(e))
            return 2
        if as_json:
            _pj(g)
        else:
            print_gate(g)
        return 0 if g["ok"] else 1
    if "--list-rollback" in a:
        rc = list_rollback()
        return rc
    if "--bound-rollback" in a:
        # 看门用：只吐「本次换版」绑定的目录（rc0 + 一行路径），没有就 rc1 + 空。
        # fix-5 A②：加 --json —— 看门只解析这一份（纯 ASCII 的 {ok,dir,reason}），
        #          不再从人读中文文本里抠路径（无控制台 WMI 下那行会按 936 解成乱码）。
        # --since <epoch> = 这次绑定必须建于该时刻之后（在跑的那个服务的启动时刻），旧绑定不算数。
        # fix-5 C②：**显式给了** --since 却 <=0（或不是数），说明调用方以为自己在做代际判断、
        #   其实拿到的时刻是 0/垃圾值。这时静默当成「不带 --since」= 悄悄放过任意旧绑定，
        #   所以直接拒绝（rc2），并写明原因——调用方要么修 start_epoch 来源，要么别传 --since。
        _why = []
        since = 0.0
        if "--since" in a:
            i = a.index("--since")
            raw = a[i + 1] if i + 1 < len(a) else ""
            try:
                since = float(raw)
            except Exception:
                since = 0.0
            if not since or since <= 0:
                msg = ("--since 收到 %r（解析=%r），不是有效 epoch：拒绝静默放过旧绑定。"
                       "调用方应传在跑服务的 started_at（epoch 秒），或干脆不传 --since。"
                       % (raw, since))
                if as_json:
                    _pj({"ok": False, "rc": 2, "port": port, "since": since,
                         "reason": [msg]})
                else:
                    _p(msg)
                return 2
        _hit = {}
        d = bound_rollback(since or None, port, allow_legacy, _why, _hit)
        if d:
            if as_json:
                _pj({"ok": True, "rc": 0, "dir": d, "port": port,
                     # m1（review-5）：file/legacy/created_epoch 一律取**本次命中的那份**。
                     # 旧写法 legacy/created_epoch 读别名 BOUND.json，导致正经的
                     # BOUND-<port>.json 绑定被标成 legacy:true / created_epoch:null。
                     "file": _hit.get("file") or os.path.basename(_bound_file(port)),
                     "src": _hit.get("src") or "",
                     "legacy": bool(_hit.get("src") == "legacy-alias"),
                     "created_epoch": _hit.get("created_epoch"),
                     "bound_port": _hit.get("port"),
                     "version": _hit.get("version"),
                     "reason": _why})
            else:
                _p(d)
            return 0
        if as_json:
            _pj({"ok": False, "rc": 1, "port": port,
                 "file": os.path.basename(_bound_file(port)), "reason": _why})
        return 1
    if "--save-rollback" in a:
        try:
            rc = save_rollback(port, label, force=("--force" in a))
        except RuntimeError as e:
            _p(str(e))
            if as_json:
                _pj({"ok": False, "rc": 2, "port": port, "reason": [str(e)]})
            return 2
        return rc
    if "--restore" in a:
        rd = ""
        if "--rollback-dir" in a:
            i = a.index("--rollback-dir")
            rd = a[i + 1] if i + 1 < len(a) else ""
        # m3（review-5）：显式目录也要过 port 闸；--force-dir 是有意越过闸门的唯一方式。
        force_dir = "--force-dir" in a
        rc = restore(rd or None, port, allow_legacy, force_dir)
        if as_json:
            _pj({"ok": rc == 0, "rc": rc, "port": port, "force_dir": force_dir,
                 "rollback_dir": rd or None, "reason": [] if rc == 0 else ["见人读输出/日志"]})
        return rc

    try:
        d = fetch(port)
    except RuntimeError as e:
        if as_json:
            _pj({"ok": False, "rc": 2, "error": str(e)})
        else:
            _p(str(e))
        return 2
    r = compare(d)
    if as_json:
        _pj(r)
    else:
        print_human(r, d)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
