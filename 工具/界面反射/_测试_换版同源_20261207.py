# -*- coding: utf-8 -*-
# 用途：换版同源校验的不变量（2026-12-07 节点 ec8afb28）。只锁「判据成不成立」，不锁具体公式/数值：
#   A 模块指纹口径：哪些 .py 算关键模块、登记后改字节能否被抓到、loaded 冻结不变、
#     A6 导入那一刻的字节被记住（baseline=import）、A7 同尺寸+拍回 mtime 也要抓到（不靠 mtime 判）
#   B 版本对账.compare 口径：只看 VERSION 文件 + 模块逐条字节，其他字段不参与判定
#   C 回滚包：manifest 字段、备份 sha 与源盘一致、restore 正路写回、坏包不许当成功、
#     C6 备份绑定成「本次换版」、C7 没有绑定就不猜「最近一份」
#   D /version 契约：字段齐全、模块清单结构、本进程与磁盘同源、排空期 retry_after 落在 1..30、
#     D6 免 token 接口不交绝对路径、D7 409/排空给出的重试指引与 job 排空口径
#   E 版本对账.py CLI：服务不可达 → exit 2（换版脚本据此判「拉不到」而不是「不一致」）、E3 过期绑定不算数
#   F 看门.ps1：换版四件套的落点都在、PowerShell 解析通过、安全闸不符时 -RestartNow 直接拒（exit 2）、
#     回滚必须走「绑定的那份」而不是「最近一份」
#   G review-2 修复的不变量：G1 指纹判据不靠缓存（同尺寸改字节+拍回 mtime 也抓到）、
#     G2 在飞界面动作进排空计数、G3 排空给界面动作留行（等到了/被砍断两分）、
#     G4 中断行 status==was + disk_status、G5 判决比对锁内 task_id、G6 --restore 无参卡代际 + SPINE_ROLLBACK_ROOT
#   J review-6 修复（fix-7）：影子命令行 --port 只出现一次且等于影子端口、预检期主端口 owner 不变量、
#     预检等监听一个硬上限、版本对账 0 个模块如实报、换版三步文档与实现同文、看门自身同源自检
# 用法: python _测试_换版同源_20261207.py      # 退出码 0=全过；末行是 JSON 汇总（回归.py 按它判）
# 全程不启服务、不改仓库源码：A/C 在仓库外的临时沙箱里做（改的是沙箱里的文件），D 直接调接口函数。
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PY = sys.executable
RECON = os.path.join(HERE, "版本对账.py")
DOOR = os.path.join(ROOT, "工具", "看门.ps1")
sys.path.insert(0, HERE)

CASES = []
# 沙箱放在 %LOCALAPPDATA% 下：路径里不能出现 temp/插件/.rollback 这些被排除的段，否则模块指纹口径测不出来
SANDBOX_PARENT = os.environ.get("LOCALAPPDATA") or os.path.dirname(HERE)


def case(name, ok, why=""):
    CASES.append({"case": name, "ok": bool(ok), "why": "" if ok else str(why)[:200]})
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else "   ← " + str(why)[:200]), flush=True)


def skip(name, why):
    """记一条 SKIP：算通过，但必须在输出里显式出现 + 带原因，不许静默 PASS。

    C2（review-5）：F2a 要「没有 5.1 时 SKIP 并打印原因」——判别门槛有没有真跑。
    """
    CASES.append({"case": name, "ok": True, "skip": True, "why": str(why)[:200]})
    print("  SKIP " + name + "   ← " + str(why)[:200], flush=True)


def write(p, s):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(s)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def mk(name):
    p = os.path.join(SANDBOX_PARENT, "%s-%d" % (name, os.getpid()))
    if os.path.isdir(p):
        shutil.rmtree(p, ignore_errors=True)
    os.makedirs(p, exist_ok=True)
    return p


# ---------------- A 模块指纹口径 ----------------
def sec_a():
    print("A 模块指纹口径", flush=True)
    import 模块指纹 as MF

    sbx = mk("spine-fp")
    a = os.path.join(sbx, "a.py")
    b = os.path.join(sbx, "b.py")
    write(a, "X = 1\n")
    write(b, "Y = 2\n")
    m1 = types.ModuleType("_mfp_a")
    m1.__file__ = a
    m2 = types.ModuleType("_mfp_b")
    m2.__file__ = b
    sys.modules["_mfp_a"] = m1
    sys.modules["_mfp_b"] = m2
    saved_root, saved_loaded, saved_cache = MF.ROOT, dict(MF.LOADED), dict(MF.CACHE)
    try:
        MF.ROOT = sbx
        MF.LOADED.clear()
        MF.CACHE.clear()
        s1 = MF.snapshot()
        case("A1 沙箱两个模块都被登记且一致（count=2 match=2 ok=true）",
             s1["count"] == 2 and s1["match"] == 2 and s1["ok"] is True,
             {"count": s1["count"], "match": s1["match"], "ok": s1["ok"]})

        # 改字节（长度也变，避免 mtime_ns+size 缓存因同毫秒同长度而命中旧值）
        write(a, "X = 2  # 改过\n")
        s2 = MF.snapshot()
        ia1 = [i for i in s1["items"] if i["module"] == "_mfp_a"]
        ia2 = [i for i in s2["items"] if i["module"] == "_mfp_a"]
        case("A2 磁盘字节变了 → 该模块 match=false、汇总 ok=false",
             s2["count"] == 2 and s2["mismatch"] == 1 and s2["ok"] is False
             and ia2 and ia2[0]["match"] is False,
             {"count": s2["count"], "mismatch": s2["mismatch"], "ok": s2["ok"]})
        case("A3 loaded_sha256 冻结（只有 disk_sha256 变）",
             ia1 and ia2 and ia1[0]["loaded_sha256"] == ia2[0]["loaded_sha256"]
             and ia1[0]["disk_sha256"] != ia2[0]["disk_sha256"],
             {"loaded": [i.get("loaded_sha256") for i in ia1 + ia2],
              "disk": [i.get("disk_sha256") for i in ia1 + ia2]})

        write(a, "X = 1\n")     # 还原字节 → 又一致
        s3 = MF.snapshot()
        case("A4 字节还原后又一致（ok=true）", s3["ok"] is True and s3["mismatch"] == 0, s3["ok"])
    finally:
        MF.ROOT, MF.LOADED, MF.CACHE = saved_root, saved_loaded, saved_cache
        sys.modules.pop("_mfp_a", None)
        sys.modules.pop("_mfp_b", None)
        shutil.rmtree(sbx, ignore_errors=True)

    # 排除口径（ROOT 已还原成真仓库根）
    sp = os.path.join(ROOT, "工具", "界面反射")
    excl = {
        ".rollback 下": os.path.join(sp, ".rollback", "x.py"),
        "temp 下": os.path.join(sp, "temp", "x.py"),
        "node_modules 下": os.path.join(ROOT, "node_modules", "x.py"),
        "插件 下": os.path.join(ROOT, "插件", "x.py"),
        "仓库外": os.path.join(SANDBOX_PARENT, "x.py"),
        "非 .py": os.path.join(sp, "反射服务.txt"),
    }
    bad = [k for k, v in excl.items() if MF.is_repo_py(v) is not False]
    case("A5 排除口径：暂存/缓存/插件/第三方/仓库外都不算关键模块",
         not bad and MF.is_repo_py(os.path.join(sp, "反射服务.py")) is True, bad)

    # A6/M2：真 import 一次，loaded_sha256 必须是「导入那一刻」的字节（baseline=import），
    # 之后改盘只动 disk_sha256。这条锁的是口径来源，不是某个公式。
    sbx2 = mk("spine-fp-hook")
    mod_name = "m_live_%d" % os.getpid()
    mod_path = os.path.join(sbx2, mod_name + ".py")
    write(mod_path, "V = 1\n")
    saved_root2, saved_loaded2 = MF.ROOT, dict(MF.LOADED)
    sys.path.insert(0, sbx2)
    try:
        MF.ROOT = sbx2
        toggled = MF.enable_import_hook()
        mod = importlib.import_module(mod_name)
        sha_at_import = MF.sha256_of(mod_path, no_cache=True)
        MF.register_from_sys_modules(late=False)
        e1 = MF._item(mod_name, MF.LOADED[mod_name])
        write(mod_path, "V = 2\n")
        e2 = MF._item(mod_name, MF.LOADED[mod_name])
        case("A6 导入时刻的字节被记住（baseline=import；之后改盘 loaded 不变、match 变 false）",
             toggled is True and e1["baseline"] == "import"
             and e1["loaded_sha256"] == sha_at_import and e1["match"] is True
             and e2["baseline"] == "import" and e2["loaded_sha256"] == sha_at_import
             and e2["match"] is False,
             {"hook": toggled, "b1": e1.get("baseline"), "b2": e2.get("baseline"),
              "loaded": [e1.get("loaded_sha256"), e2.get("loaded_sha256")],
              "match": [e1.get("match"), e2.get("match")]})

        # A7/M1：同尺寸改字节 + 把 mtime 拍回原值，判据仍要判「不一致」（不能靠 mtime+size 缓存下结论）
        st0 = os.stat(mod_path)
        write(mod_path, "V = 3\n")          # 与 "V = 2\n" 同长度
        os.utime(mod_path, ns=(st0.st_atime_ns, st0.st_mtime_ns))
        e3 = MF._item(mod_name, MF.LOADED[mod_name])
        case("A7 同尺寸且 mtime 被拍回去，仍判不一致（关键路径不吃 mtime+size 缓存）",
             os.stat(mod_path).st_size == st0.st_size
             and e3["disk_sha256"] != sha_at_import and e3["match"] is False,
             {"size": [st0.st_size, os.stat(mod_path).st_size],
              "disk": e3.get("disk_sha256"), "match": e3.get("match")})
    finally:
        MF.ROOT, MF.LOADED = saved_root2, saved_loaded2
        sys.modules.pop(mod_name, None)
        try:
            sys.path.remove(sbx2)
        except ValueError:
            pass
        shutil.rmtree(sbx2, ignore_errors=True)


# ---------------- B compare 口径 ----------------
def sec_b():
    print("B 版本对账.compare 口径", flush=True)
    import 版本对账 as RC

    def payload(match_a=True, vf=True, mods_ok=None, api="spine-version/1"):
        items = [
            {"module": "反射服务", "file": "工具/界面反射/反射服务.py",
             "loaded_sha256": "aa", "disk_sha256": ("aa" if match_a else "bb"), "match": match_a},
            {"module": "语义", "file": "工具/界面反射/语义.py",
             "loaded_sha256": "cc", "disk_sha256": "cc", "match": True},
        ]
        mm = 0 if match_a else 1
        return {"ok": True, "api_version": api, "pid": 1, "port": 8811, "version": "2026-12-07.1",
                "version_file": {"path": "VERSION", "disk": "v", "match": vf},
                "modules": {"count": 2, "match": 2 - mm, "mismatch": mm,
                            "ok": (match_a if mods_ok is None else mods_ok), "items": items}}

    r1 = RC.compare(payload())
    case("B1 全一致 → ok=true", r1["ok"] is True, r1["ok"])

    r2 = RC.compare(payload(match_a=False))
    case("B2 有一条模块不同 → ok=false 且点出具体文件",
         r2["ok"] is False and [x["file"] for x in r2["mismatches"]] == ["工具/界面反射/反射服务.py"],
         r2["mismatches"])

    r3 = RC.compare(payload(vf=False))
    case("B3 VERSION 文件不一致 → ok=false（模块全同也不行）", r3["ok"] is False, r3["ok"])

    r4 = RC.compare(payload(mods_ok=False))
    case("B4 modules.ok=false（清单为空/指纹模块挂了）→ ok=false", r4["ok"] is False, r4["ok"])

    p5 = payload(api="whatever")
    p5["modules"]["error"] = "模块指纹 导入失败"
    r5 = RC.compare(p5)
    case("B5 modules.error 非空 → ok=false", r5["ok"] is False, r5["ok"])

    r6 = RC.compare(payload(api="whatever"))
    case("B6 判定不看 api_version 等装饰字段（换个值仍 ok=true）", r6["ok"] is True, r6["ok"])


# ---------------- C 回滚包 ----------------
def sec_c():
    print("C 回滚包（manifest / 备份 sha / restore 正路 / 坏包）", flush=True)
    import 版本对账 as RC

    sbx = mk("spine-rb")
    f = os.path.join(sbx, "a.py")
    write(f, "A = 1\n")
    saved = (RC.ROOT, RC.ROLLBACK_ROOT, RC._snapshot_files, RC.fetch)
    try:
        RC.ROOT = sbx
        RC.ROLLBACK_ROOT = os.path.join(sbx, ".rollback")
        RC._snapshot_files = lambda: ["a.py"]

        def _no_svc(port=None, timeout=3.0):
            raise RuntimeError("沙箱：没有服务（模拟首次换版、老服务没有 /version）")

        RC.fetch = _no_svc
        rc1 = RC.save_rollback(8811, "ut")
        d = RC._latest_rollback()
        man = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8")) if d else {}
        case("C1 回滚点建得起来：rc=0、manifest 字段齐全、服务不可达时 baseline=disk",
             rc1 == 0 and d and all(k in man for k in
                                    ("created_at", "label", "baseline", "gate", "count", "bytes", "files"))
             and man.get("baseline") == "disk" and man.get("count") == 1,
             {"rc": rc1, "keys": sorted(man)})
        case("C2 备份的 sha256 与源盘一致（manifest 里的值不是照抄）",
             bool(man.get("files")) and man["files"][0]["sha256"] == RC.MF.sha256_of(f),
             man.get("files"))

        # C6：备份成功即绑定成「本次换版」的回滚点（看门据此回滚，不取「最近一份」）
        bound = RC.bound_rollback()
        case("C6 备份绑定成「本次换版」的回滚点（bound_rollback 指回刚建的那份）",
             bool(bound) and os.path.abspath(bound) == os.path.abspath(d or ""),
             {"bound": bound, "d": d})

        # C6b：绑定必须晚于在跑服务的启动时刻；拿一个未来的 since 去问，过期/不合时代的不算数
        stale = RC.bound_rollback(since_epoch=4102444800)   # 2100-01-01
        case("C6b 绑定不合时代（--since 晚于绑定时刻）→ 返回空，宁可回滚不了也不拿旧快照", stale == "", stale)

        write(f, "A = 999  # 换版后盘上被改\n")
        rc2 = RC.restore(d)
        case("C3 restore 正路：rc=0 且文件内容回到备份那份",
             rc2 == 0 and read(f) == "A = 1\n", {"rc": rc2, "body": read(f)})

        # C7：没有绑定时不许「猜最近一份」——磁盘原样不动，退出码非 0
        write(f, "A = 777  # 无绑定时的盘面\n")
        try:
            os.remove(os.path.join(RC.ROLLBACK_ROOT, "BOUND.json"))
        except OSError:
            pass
        rc7 = RC.restore()
        case("C7 没有绑定 → restore() 拒绝猜「最近一份」（rc=1 且磁盘一个字节都没动）",
             rc7 == 1 and read(f) == "A = 777  # 无绑定时的盘面\n",
             {"rc": rc7, "body": read(f)})
        write(f, "A = 999  # 换版后盘上被改\n")

        write(os.path.join(d, "files", "a.py"), "TAMPERED\n")   # 备份文件被换掉，manifest 里的 sha 还是旧的
        rc3 = RC.restore(d)
        case("C4 坏包不许当成功：备份 sha 对不上 → rc=1", rc3 == 1, rc3)

        case("C5 list_rollback 认得这个回滚点（rc=0 且列了出来）",
             RC.list_rollback() == 0, "")
    finally:
        RC.ROOT, RC.ROLLBACK_ROOT, RC._snapshot_files, RC.fetch = saved
        shutil.rmtree(sbx, ignore_errors=True)


# ---------------- D /version 契约 ----------------
def sec_d():
    print("D /version 契约（直接调接口函数，不启服务）", flush=True)
    import 反射服务 as RS

    RS._MODFP.start(3600, None)          # 只登记已 import 的模块，不启轮询线程干活
    s = RS._version_snap()
    need = ("ok", "api_version", "pid", "port", "version", "version_file", "started_at",
            "uptime_s", "draining", "auth", "spine_dir", "source_root", "modules", "ts")
    case("D1 回执字段齐全（/version 契约）",
         all(k in s for k in need) and str(s.get("api_version")).startswith("spine-version/"),
         {"missing": [k for k in need if k not in s], "api_version": s.get("api_version")})

    mods = s.get("modules") or {}
    items = mods.get("items") or []
    case("D2 模块清单结构：每条 module/file/loaded_sha256/disk_sha256/match",
         mods.get("count", 0) >= 1 and items
         and all(all(k in i for k in ("module", "file", "loaded_sha256", "disk_sha256", "match"))
                 for i in items),
         {"count": mods.get("count"), "keys": sorted(items[0]) if items else []})

    case("D3 本进程与磁盘同源（mismatch=0、modules.ok、VERSION 也一致）",
         mods.get("mismatch") == 0 and mods.get("ok") is True
         and bool((s.get("version_file") or {}).get("match")),
         {"mismatch": mods.get("mismatch"), "modules_ok": mods.get("ok"),
          "version_file": s.get("version_file")})

    case("D4 ok 只表示接口答成（draining 是 bool，不是拿 ok 混同「服务可用」）",
         s.get("ok") is True and isinstance(s.get("draining"), bool),
         {"ok": s.get("ok"), "draining": s.get("draining")})

    ra = RS._drain_retry_after()
    case("D5 排空期 retry_after 落在 1..30（客户端据此重试，不会拿到 0 或无穷）",
         1 <= ra <= 30, ra)

    # D6/M3：/version 免 token，所以不许把绝对路径交出去（盘符、UNC、反斜杠绝对路径都算）
    def leak(v):
        s = str(v or "")
        return bool(s) and (":" in s or s.startswith("\\\\") or s.startswith("/"))

    vpath = (s.get("version_file") or {}).get("path")
    leaked = [k for k, v in (("version_file.path", vpath), ("spine_dir", s.get("spine_dir")),
                             ("source_root", s.get("source_root"))) if leak(v)]
    case("D6 免 token 接口不交绝对路径（version_file.path / spine_dir / source_root 都是相对名）",
         not leaked and bool(vpath) and "\\" not in str(s.get("source_root") or ""),
         {"leaked": leaked, "path": vpath, "spine_dir": s.get("spine_dir"),
          "source_root": s.get("source_root")})

    # D7/C1：job 这条线也要「排空 + 不留谎报」。锁三件事：job 排空口径存在且不比任务窗口长、
    # /version 里有在飞 job 的口径、409 的重试指引是能照做的一句话（不是只回一个 why 词）。
    job = s.get("job") or {}
    r1 = RS._job_retry("another_runner")
    r2 = RS._job_retry("已有任务在跑：x")
    okr = all(1 <= int(r.get("retry_after") or 0) <= 30 and str(r.get("retry_hint") or "").strip()
              for r in (r1, r2))
    case("D7 job 线的重试指引与在飞口径齐全（retry_after 1..30 + 一句能照做的 hint；/version 报 job）",
         okr and all(k in job for k in ("inflight", "task_id", "runner_pid"))
         and int(RS._drain_jobs()) in (0, 1)
         and 0 < float(RS._JOB_DRAIN_S) <= float(RS._DRAIN_S),
         {"r1": r1, "r2": r2, "job": job, "drain": [RS._JOB_DRAIN_S, RS._DRAIN_S]})

    # D8/C1：/job 的判据真值表——落盘 running 的三种「执行者」情形各答什么。
    # 锁的是「活的 runner 不许被谎报成 interrupted」，不是某段代码怎么写。
    verdict = RS._job_verdict
    v_dead = verdict("running", False, 0)      # 没线程、锁没活主 → 才是中断
    v_self = verdict("running", True, 0)       # 本进程在跑
    v_fore = verdict("running", False, 4242)   # 别的进程握着锁（真在跑）
    v_done = verdict("done", False, 0)         # 非 running 不动
    case("D8 /job 判据：只有「没线程且锁没活主」才算 interrupted；锁在别的进程手里不算",
         v_dead["interrupted"] is True and v_dead["owner"] == ""
         and v_self["interrupted"] is False and v_self["owner"] == "self"
         and v_fore["interrupted"] is False and v_fore["owner"] == "foreign"
         and v_done["interrupted"] is False,
         {"dead": v_dead, "self": v_self, "fore": v_fore, "done": v_done})

    # D8b：锁主是「别的 pid」时认得出来，是本进程时不算外部 runner（否则重启后会一直谎报在跑）
    saved_jobmod = RS._job_mod

    class _FakeMod:
        pid = 4242

        def lock_owner(self):
            return self.pid

    fake = _FakeMod()
    try:
        RS._job_mod = lambda: fake
        f_other = RS._job_fore_owner()
        fake.pid = os.getpid()
        f_self = RS._job_fore_owner()
    finally:
        RS._job_mod = saved_jobmod
    case("D8b 运行锁的锁主判定：别的 pid → 认得（>0）；自己的 pid → 不算外部 runner（0）",
         f_other == 4242 and f_self == 0, {"other": f_other, "self": f_self})

    # D9/C1：排空（/shutdown）时在飞的 job 要留一行「这次看到了什么」——
    # 判据：记了 kind=job、runner 在不在、以及对应的下一步提示；不替 runner 判中断、不改落盘状态。
    import 任务 as TK
    sbx3 = mk("spine-job")
    saved_int, saved_jr = RS.INTERRUPT_LOG, dict(RS._JOB_RUNNING)
    saved_root3 = TK.TASK_ROOT
    try:
        TK.TASK_ROOT = os.path.join(sbx3, "任务")
        RS.INTERRUPT_LOG = os.path.join(sbx3, "任务中断.jsonl")
        tid = "t-fix1-drain"
        t = TK.create([{"step": "s1", "verb": "ping"}], task_id=tid)
        t = TK.transition(t, TK.RUNNING, "ut")
        with RS._JOB_LOCK:
            RS._JOB_RUNNING.update({"task_id": tid, "started": time.time(), "pid": 0})
        n = RS._job_drain_record("shutdown")
        with open(RS.INTERRUPT_LOG, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        ln = lines[-1] if lines else {}
        note = str(ln.get("note") or "")
        case("D9 排空时在飞的 job 落一行（kind=job / 记 runner 在不在 / 提示语与它对应）",
             n == 1 and ln.get("kind") == "job" and ln.get("task_id") == tid
             and "runner_alive" in ln and ("runner 仍在跑" in note or "残留" in note),
             {"n": n, "line": ln})
        case("D9b 排空记录只写中断表，不改落盘状态（续跑与否留给 /job 判）",
             TK.load(tid).get("status") == "running",
             {"status": TK.load(tid).get("status")})
    finally:
        RS.INTERRUPT_LOG, TK.TASK_ROOT = saved_int, saved_root3
        with RS._JOB_LOCK:
            RS._JOB_RUNNING.clear()
            RS._JOB_RUNNING.update(saved_jr)
        shutil.rmtree(sbx3, ignore_errors=True)


# ---------------- E 对账 CLI ----------------
def sec_e():
    print("E 版本对账.py CLI", flush=True)
    p = subprocess.run([PY, RECON, "--json", "--port", "9"], cwd=HERE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    out = (p.stdout or "") + (p.stderr or "")
    j = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                j = json.loads(line)
            except Exception:
                pass
    case("E1 服务不可达 → exit 2 且 JSON 里 ok=false（换版脚本据此判「拉不到」而非「不一致」）",
         p.returncode == 2 and isinstance(j, dict) and j.get("ok") is False,
         {"rc": p.returncode, "tail": out[-200:]})

    p2 = subprocess.run([PY, RECON, "--list-rollback"], cwd=HERE, capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=120)
    case("E2 --list-rollback 可跑（rc=0，没有回滚点也算正常）", p2.returncode == 0,
         {"rc": p2.returncode, "tail": ((p2.stdout or "") + (p2.stderr or ""))[-160:]})

    # E3：--bound-rollback 是看门回滚的唯一入口；--since 不合时代时必须 rc=1（空输出=不回滚）
    p3 = subprocess.run([PY, RECON, "--bound-rollback", "--since", "4102444800"], cwd=HERE,
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    case("E3 --bound-rollback --since <未来> → rc=1（绑定不合时代就不给目录，看门据此不动磁盘）",
         p3.returncode == 1, {"rc": p3.returncode,
                              "tail": ((p3.stdout or "") + (p3.stderr or ""))[-160:]})


# ---------------- F 看门换版路径 ----------------
def sec_f():
    print("F 看门.ps1 换版路径", flush=True)
    txt = read(DOOR)
    need = ["function Test-VersionMatch", "[switch]$RestartNow", "RestartNow 拒绝",
            "版本对账.py", "--restore", "--rollback-dir", "rollback_hold", "校验=",
            "Get-SvcStartEpoch", "--bound-rollback", "--since"]
    miss = [n for n in need if n not in txt]
    case("F1 换版四件套的落点都在看门里（校验函数 / -RestartNow / 回滚 / 停手窗口）",
         not miss, miss)

    # F1b：回滚必须回「绑定的那份」——既要有 --bound-rollback 取目录，也要把目录喂给 --restore，
    # 且再没有「无参 --restore 取最近一份」这条路。
    case("F1b 回滚走绑定快照（--bound-rollback 取目录 → --restore --rollback-dir 写回；不再无参猜最近一份）",
         "--restore --rollback-dir" in txt
         and txt.count("--bound-rollback") >= 1
         and "--restore 2>&1" not in txt,
         {"has_dir_restore": "--restore --rollback-dir" in txt,
          "bare_restore": "--restore 2>&1" in txt})

    parse = subprocess.run(
        ["pwsh", "-NoProfile", "-Command",
         "$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$t,[ref]$e);"
         "if($e -and $e.Count){$e.Count}else{0}" % DOOR.replace("'", "''")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    case("F2 看门.ps1 语法解析零错误",
         parse.returncode == 0 and (parse.stdout or "").strip().endswith("0"),
         {"rc": parse.returncode, "out": ((parse.stdout or "") + (parse.stderr or ""))[-200:]})

    # F2b（review-5 C2）：生产看门跑的是 **Windows PowerShell 5.1**，它对无 BOM 的 UTF-8 .ps1
    # 一律按 cp936 解码 → 整脚本语法错、看门起不来；而 pwsh 7 解析同一份 0 错，所以只测 F2
    # 看不见这条（fix-4 P5 踩过一次，00:23:27 又踩回来）。门槛第一条：首三字节必须是 EF BB BF。
    try:
        with open(DOOR, "rb") as _f:
            _head = _f.read(3)
        _head_err = ""
    except Exception as e:
        _head, _head_err = b"", repr(e)
    case("F2b 看门.ps1 首三字节是 UTF-8 BOM（EF BB BF）——5.1 靠它才按 UTF-8 解码",
         _head == b"\xef\xbb\xbf", {"head": list(_head), "err": _head_err})

    # F2a：拿生产宿主（5.1）真解析一次看门，错误数必须 0。本机没有 5.1 就 **SKIP 并打印原因**，
    # 不许静默 PASS——「门槛没跑」与「门槛通过」在报告里必须长得不一样。
    _ps51 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                         "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if not os.path.isfile(_ps51):
        skip("F2a 看门.ps1 在 Windows PowerShell 5.1 下解析零错误（生产宿主）",
             "本机没有 5.1：%s 不存在" % _ps51)
    else:
        _p51 = subprocess.run(
            [_ps51, "-NoProfile", "-NonInteractive", "-Command",
             "$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$t,[ref]$e);"
             "if($e -and $e.Count){ 'ERR=' + $e.Count + ' FIRST=' + $e[0].Message }else{ 'ERR=0' }"
             % DOOR.replace("'", "''")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        _o51 = ((_p51.stdout or "") + (_p51.stderr or "")).strip()
        case("F2a 看门.ps1 在 Windows PowerShell 5.1 下解析零错误（生产宿主）",
             _p51.returncode == 0 and _o51.endswith("ERR=0"),
             {"rc": _p51.returncode, "out": _o51[-200:]})

    # 安全闸：端口与 ServiceArgs 不符时，-RestartNow 必须在「碰服务之前」就退出 2。
    # 只传 8899（不是 8811，也不带 --port 8899），所以闸门不过 → 不该有任何服务动作。
    gate = subprocess.run(
        ["pwsh", "-NoProfile", "-File", DOOR, "-Port", "8899", "-Once", "-RestartNow"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    out = (gate.stdout or "") + (gate.stderr or "")
    case("F3 安全闸：参数与端口不符时 -RestartNow 直接拒（exit 2，不停服务）",
         gate.returncode == 2 and "RestartNow 拒绝" in out,
         {"rc": gate.returncode, "tail": out[-200:]})


def sec_g():
    """G 段（review-2 修复的不变量）：指纹不靠缓存、在飞界面动作进排空、中断行语义、锁内 task_id、回滚代际。"""
    print("G review-2 修复的不变量", flush=True)
    import 模块指纹 as MF
    import 反射服务 as RS

    # G1/M2：判据路径的 sha256 不许靠缓存——同尺寸改字节 + 把 mtime 拍回去也要抓到。
    # 顺带钉住「为什么默认关缓存」：no_cache=False 那条路确实会被骗（返回旧值），所以判据不许用它。
    sbx = mk("spine-fpcache")
    p1 = os.path.join(sbx, "m.py")
    write(p1, "A = 1\n")                     # 6 字节
    st0 = os.stat(p1)
    h1 = MF.sha256_of(p1, no_cache=False)    # 先让缓存记住这个 key
    time.sleep(0.01)
    write(p1, "A = 2\n")                     # 同尺寸改字节
    os.utime(p1, ns=(st0.st_atime_ns, st0.st_mtime_ns))   # mtime 拍回去（Windows 的 ctime=创建时间，不会变）
    h_def = MF.sha256_of(p1)                 # 默认：不缓存 → 真读
    h_cached = MF.sha256_of(p1, no_cache=False)          # 走缓存 → 还是旧值
    case("G1 模块指纹默认不缓存：同尺寸改字节 + 拍回 mtime 也抓到新字节；走缓存那条路会被骗（故判据不许用）",
         bool(h1) and h_def and h_def != h1 and h_cached == h1,
         {"h1": (h1 or "")[:12], "default": (h_def or "")[:12], "cached": (h_cached or "")[:12],
          "size": os.path.getsize(p1)})
    shutil.rmtree(sbx, ignore_errors=True)

    # G2/C1：在飞的界面动作（serial 无 tid）要能被数到；带 tid 的不重复计数（已算进 active）。
    saved_live = dict(RS._QLIVE)
    try:
        with RS._QLOCK:
            RS._QLIVE.clear()
            RS._QLIVE[9101] = {"seq": 9101, "tag": "input", "tid": None, "state": "queued", "t_in": time.time()}
            RS._QLIVE[9102] = {"seq": 9102, "tag": "icons", "tid": None, "state": "running",
                               "t_in": time.time(), "started_at": time.time()}
            RS._QLIVE[9103] = {"seq": 9103, "tag": "task/ping", "tid": "t-x", "state": "running",
                               "t_in": time.time(), "started_at": time.time()}
        infl = RS._serial_inflight()
        case("G2 在飞界面动作计数：只数没有 tid 的（/input /icons …），带 tid 的不重复计数",
             RS._drain_serial() == 2 and len(infl) == 2
             and all(not v.get("tid") for v in infl)
             and {v["tag"] for v in infl} == {"input", "icons"},
             {"drain_serial": RS._drain_serial(), "tags": [v.get("tag") for v in infl]})

        # G3/C1+M5+M6：排空记录分得清「等到了」和「被砍断」，且两种都留行。
        sbx2 = mk("spine-reqrec")
        saved_int = RS.INTERRUPT_LOG
        try:
            RS.INTERRUPT_LOG = os.path.join(sbx2, "任务中断.jsonl")
            snaps = [{"seq": 9102, "tag": "icons", "t_in": time.time() - 1,
                      "started_at": time.time() - 1},     # 还在册（G2 里登记过）→ 到点没跑完
                     {"seq": 9104, "tag": "locate", "t_in": time.time() - 2, "started_at": None}]  # 不在册 → 已跑完
            n = RS._request_drain_record("shutdown", snaps)
            with open(RS.INTERRUPT_LOG, encoding="utf-8") as f:
                lines = [json.loads(x) for x in f if x.strip()]
            by = {ln.get("tag"): ln for ln in lines}
            ic, lc = by.get("icons") or {}, by.get("locate") or {}
            case("G3 在飞界面动作在排空时各留一行：等到了记 finished_before_exit，被砍断记 cut_by_exit（status==was）",
                 n == len(snaps) and len(lines) == 2
                 and ic.get("outcome") == "cut_by_exit"
                 and ic.get("reason") == "interrupted_by_shutdown"
                 and lc.get("outcome") == "finished_before_exit"
                 and lc.get("reason") == "drained_before_exit"
                 and all(ln.get("kind") == "request" and ln.get("status") == ln.get("was") for ln in lines)
                 and "重发" in str(ic.get("note") or "")
                 and "等到了" in str(lc.get("note") or ""),
                 {"n": n, "lines": lines})
        finally:
            RS.INTERRUPT_LOG = saved_int
            shutil.rmtree(sbx2, ignore_errors=True)
    finally:
        with RS._QLOCK:
            RS._QLIVE.clear()
            RS._QLIVE.update(saved_live)

    # G4/M5：任务中断行要一眼分得清「没开工」和「跑到一半」——status 与 was 同值，落盘原值另放 disk_status。
    sbx3 = mk("spine-intline")
    saved_int, saved_tasks = RS.INTERRUPT_LOG, dict(RS.TASKS)
    try:
        RS.INTERRUPT_LOG = os.path.join(sbx3, "任务中断.jsonl")
        with RS._TASK_LOCK:
            RS.TASKS.clear()
            RS.TASKS["t-q"] = {"verb": "ping", "owner": "u", "status": "queued",
                               "enqueued_at": time.time() - 3}
            RS.TASKS["t-r"] = {"verb": "ping", "owner": "u", "status": "running",
                               "enqueued_at": time.time() - 3, "started_at": time.time() - 2}
        n = RS._interrupt_unfinished("shutdown")
        with open(RS.INTERRUPT_LOG, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
        by = {ln.get("task_id"): ln for ln in lines}
        q, r = by.get("t-q") or {}, by.get("t-r") or {}
        case("G4 中断行语义：status==was，排队中=queued / 跑到一半=running，落盘原值在 disk_status",
             n == 2 and len(lines) == 2
             and q.get("status") == q.get("was") == "queued" and q.get("disk_status") == "queued"
             and r.get("status") == r.get("was") == "running" and r.get("disk_status") == "running"
             and all("disk_status" in ln for ln in lines),
             {"n": n, "lines": lines})
    finally:
        RS.INTERRUPT_LOG = saved_int
        with RS._TASK_LOCK:
            RS.TASKS.clear()
            RS.TASKS.update(saved_tasks)
        shutil.rmtree(sbx3, ignore_errors=True)

    # G5/M3：判决必须比对锁里的 task_id——A 崩了留锁、B 在跑时，不能把 B 的 pid 算成 A 的执行者。
    saved_jobmod, saved_jr = RS._job_mod, dict(RS._JOB_RUNNING)

    class _FakeLock:
        def __init__(self, pid, tid):
            self.pid, self.tid = pid, tid

        def lock_owner(self):
            return self.pid

        def lock_info(self):
            return {"pid": self.pid, "task_id": self.tid}

    try:
        fake = _FakeLock(4242, "A")
        RS._job_mod = lambda: fake
        f_a = RS._job_fore_owner("A")
        f_b = RS._job_fore_owner("B")
        fake.tid = ""
        f_no = RS._job_fore_owner("A")
        fake.tid = "A"
        with RS._JOB_LOCK:
            RS._JOB_RUNNING["task_id"] = ""
            RS._JOB_RUNNING["pid"] = 0
        inf = RS._job_inflight()
        hint = RS._job_retry("lock_other_task")
        case("G5 锁内 task_id 决定归属：同 id 才算这条的执行者；别的 id / 没标任务都不算",
             f_a == 4242 and f_b == 0 and f_no == 0,
             {"same": f_a, "other": f_b, "untagged": f_no})
        case("G5b /version 的 job 口径把「本服务在跑」与「锁主」分开；锁在别的任务上给的指引是等它跑完（不是停它）",
             inf.get("inflight") == 0 and inf.get("runner_pid") == 0
             and inf.get("lock_task_id") == "A" and int(inf.get("lock_pid") or 0) == 4242
             and "等它跑完" in str(hint.get("retry_hint") or "")
             and "停掉" not in str(hint.get("retry_hint") or ""),
             {"inflight": inf, "hint": hint})
    finally:
        RS._job_mod = saved_jobmod
        with RS._JOB_LOCK:
            RS._JOB_RUNNING.clear()
            RS._JOB_RUNNING.update(saved_jr)

    # G6/M7：--restore 无参也要卡代际：拉不到 /version（判不了代际）就 rc=1，且一个字节都不写；
    # SPINE_ROLLBACK_ROOT 让副本沙箱能测（不着真 .rollback）。
    sbx4 = mk("spine-rb")
    target = os.path.join(sbx4, "keep.txt")
    write(target, "ORIGINAL\n")
    rb = os.path.join(sbx4, "rollback", "20261207-000000")
    write(os.path.join(rb, "manifest.json"), json.dumps(
        {"files": [{"path": target, "sha256": "0" * 64, "rel": "keep.txt"}]}, ensure_ascii=False))
    write(os.path.join(sbx4, "rollback", "BOUND.json"),
          json.dumps({"dir": rb, "ts": time.time()}, ensure_ascii=False))
    env = dict(os.environ)
    env.update({"SPINE_ROLLBACK_ROOT": os.path.join(sbx4, "rollback"), "REFLEX_PORT": "9"})
    r = subprocess.run([PY, RECON, "--restore"], cwd=HERE, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    out = (r.stdout or "") + (r.stderr or "")
    lr = subprocess.run([PY, RECON, "--list-rollback"], cwd=HERE, env=env, capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=120)
    lout = (lr.stdout or "") + (lr.stderr or "")
    case("G6 --restore 无参卡代际：判不了代际（服务不可达）→ rc=1，不碰磁盘",
         r.returncode == 1 and "判不了代际" in out and read(target) == "ORIGINAL\n",
         {"rc": r.returncode, "target": read(target).strip(), "tail": out[-200:]})
    case("G6b SPINE_ROLLBACK_ROOT 生效：--list-rollback 读到沙箱里的候选（副本可测，不着真 .rollback）",
         lr.returncode == 0 and "20261207-000000" in lout,
         {"rc": lr.returncode, "tail": lout[-200:]})
    shutil.rmtree(sbx4, ignore_errors=True)


# ---------------- H review-3 修复的不变量（fix-3，2026-12-07） ----------------
# 只锁「判据成不成立」，不锁具体文案/数值：
#   H1 判据1 两类加载方式（脊髓2 进程内 exec / 脊髓统 module_from_spec）都进 /version 同源清单，
#      且登记点与加载点解析同一个 SPINE_DIR（副本/沙箱才测得准）
#   H2 登记后翻一个字节 → /version 清单 match=False，版本对账.compare 把该文件列进 mismatches（=对账 exit 1 的同一判据）
#   H3 快照含 VERSION（不是仓库根下那个）+ restore 把旧版本号写回
#   H4 BOUND 按端口各一份，bound_rollback 只读本端口那份（副本端口不顶掉生产 8811 的绑定）
#   H5 排空记录按「结束时刻 vs 退出时刻」判 outcome；任务行也带 outcome（m7/m8）
#   H6 看门：回滚不被 `if ($res.ok)` 包住（三条失败都要回滚+告警）、换版互斥锁、两个回滚入口都带 --port
#   H7 排空口径 9.0 一处（看门里不再出现 9.5）
def _load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sec_h():
    print("H review-3 修复的不变量", flush=True)
    import 模块指纹 as MF
    import 反射服务 as RS
    RC = _load_mod("_recon_h", RECON)
    door = read(DOOR)
    src = read(os.path.join(HERE, "反射服务.py"))

    # H1：两类动态源都声明了，且加载点/登记点解析同一份 SPINE_DIR
    declared = {fn for _k, fn, _n in RS._DYN_DECL}
    same_dir = (src.count('os.path.join(SPINE_DIR, "脊髓2.py")') >= 1
                and src.count('os.path.join(SPINE_DIR, "脊髓统.py")') >= 2)   # 加载点 + 声明登记点
    case("H1 判据1 的动态源两种加载方式都在清单里（脊髓2 exec / 脊髓统 module_from_spec），"
         "且加载点与登记点用的是同一个 SPINE_DIR（副本/沙箱测得准）",
         declared == {"脊髓2.py", "脊髓统.py"} and same_dir,
         {"declared": sorted(declared), "same_dir": same_dir})

    # H2：登记 → 翻字节 → /version 点名 + 对账判不一致
    # 副本必须落在仓库树里：模块指纹.register_loaded_file 只收 is_repo_py 的文件（这就是线上
    # 「脊髓2/_脊髓统在 工具\界面反射 下」的真实形态），挪去 %LOCALAPPDATA% 会被直接拒收。
    sbx = os.path.join(HERE, "_h2_%d" % os.getpid())
    os.makedirs(sbx, exist_ok=True)
    p2 = os.path.join(sbx, "脊髓2.py")
    p3 = os.path.join(sbx, "脊髓统.py")
    write(p2, "# spine2\n")
    write(p3, "# spine9\n")
    RS._reg_dyn("脊髓2", p2, MF.sha256_of(p2, no_cache=True), "H2 沙箱")
    RS._reg_dyn("脊髓统", p3, MF.sha256_of(p3, no_cache=True), "H2 沙箱")
    snap = RS._version_snap()
    items = {i.get("module"): i for i in (snap.get("modules") or {}).get("items") or []}
    base_ok = all((items.get(k) or {}).get("match") for k in ("脊髓2", "脊髓统"))
    raw = bytearray(open(p2, "rb").read())
    orig = raw[0]
    raw[0] = ord("%") if orig != ord("%") else ord("&")
    open(p2, "wb").write(bytes(raw))
    snap2 = RS._version_snap()
    it2 = {i.get("module"): i for i in (snap2.get("modules") or {}).get("items") or []}
    r2 = RC.compare(snap2)
    named = [m.get("file") or "" for m in r2.get("mismatches") or []]
    case("H2 翻 脊髓2.py 一个字节 → /version 清单 match=False，版本对账把该文件点名（对账 exit 1 的同一判据）",
         base_ok and (it2.get("脊髓2") or {}).get("match") is False and r2["ok"] is False
         and any(x.endswith("脊髓2.py") for x in named),
         {"base_ok": base_ok, "item": it2.get("脊髓2"), "mismatches": named[:5]})
    raw[0] = orig
    open(p2, "wb").write(bytes(raw))
    with MF._LOCK:
        for k in ("脊髓2", "脊髓统"):
            MF._EXTRA.pop(k, None)
    shutil.rmtree(sbx, ignore_errors=True)

    # H3：快照含 VERSION（在 工具\界面反射\VERSION）+ restore 写回旧版本号
    sbx3 = mk("spine-snap")
    fake_root = os.path.join(sbx3, "root")
    write(os.path.join(fake_root, "工具", "界面反射", "VERSION"), "v-OLD\n")
    write(os.path.join(fake_root, "工具", "界面反射", "脊髓2.py"), "# a\n")
    write(os.path.join(fake_root, "工具", "看门.ps1"), "# w\n")
    saved_root, saved_rb, saved_mfroot = RC.ROOT, RC.ROLLBACK_ROOT, MF.ROOT
    try:
        RC.ROOT = fake_root
        MF.ROOT = fake_root          # rel() 按 MF.ROOT 算相对路径；不换会把 ..\AppData\… 拼回源文件
        RC.ROLLBACK_ROOT = os.path.join(sbx3, "rb")
        rc = RC.save_rollback(port=9, label="h3")       # port=9 → 必然拉不到，按磁盘基线
        rbdir = RC.bound_rollback(None, 9) or ""
        man = json.load(open(os.path.join(rbdir, "manifest.json"), encoding="utf-8")) if rbdir else {}
        rels = [f.get("file") for f in man.get("files") or []]
        has_v = "工具/界面反射/VERSION" in rels
        write(os.path.join(fake_root, "工具", "界面反射", "VERSION"), "v-NEW\n")
        rc2 = RC.restore(rbdir, port=9) if rbdir else 1
        back = read(os.path.join(fake_root, "工具", "界面反射", "VERSION")).strip()
        case("H3 快照含 VERSION（工具/界面反射/VERSION）且 --restore 把旧版本号写回（回滚后 /version 报旧版）",
             rc == 0 and has_v and rc2 == 0 and back == "v-OLD",
             {"save_rc": rc, "restore_rc": rc2, "has_version": has_v, "after": back})
    finally:
        RC.ROOT, RC.ROLLBACK_ROOT, MF.ROOT = saved_root, saved_rb, saved_mfroot
        shutil.rmtree(sbx3, ignore_errors=True)

    # H4：BOUND 按端口分文件，取回各自那份
    sbx4 = mk("spine-bound")
    saved_rb, saved_port = RC.ROLLBACK_ROOT, RC.DEFAULT_PORT
    try:
        RC.ROLLBACK_ROOT = os.path.join(sbx4, "rb")
        os.makedirs(RC.ROLLBACK_ROOT, exist_ok=True)
        dirs = {}
        for pt in (8898, 8899):
            d = os.path.join(RC.ROLLBACK_ROOT, "snap-%d" % pt)
            write(os.path.join(d, "manifest.json"), json.dumps({"files": []}, ensure_ascii=False))
            dirs[pt] = d
            RC._bind_rollback(d, {"files": []}, pt)
        f1, f2 = RC._bound_file(8898), RC._bound_file(8899)
        pick1 = RC.bound_rollback(None, 8898)
        pick2 = RC.bound_rollback(None, 8899)
        case("H4 BOUND 按端口各一份（BOUND-<port>.json），bound_rollback 只读本端口——副本端口的绑定不顶掉生产 8811",
             f1 != f2 and "8898" in os.path.basename(f1) and "8899" in os.path.basename(f2)
             and os.path.normcase(pick1) == os.path.normcase(dirs[8898])
             and os.path.normcase(pick2) == os.path.normcase(dirs[8899]),
             {"f1": os.path.basename(f1), "f2": os.path.basename(f2),
              "pick1": pick1, "pick2": pick2})
    finally:
        RC.ROLLBACK_ROOT, RC.DEFAULT_PORT = saved_rb, saved_port
        shutil.rmtree(sbx4, ignore_errors=True)

    # H5：排空记录按「结束时刻 vs 退出时刻」判 outcome；任务行也带 outcome
    sbx5 = mk("spine-outcome")
    saved_int, saved_log = RS.INTERRUPT_LOG, RS.LOG
    try:
        RS.INTERRUPT_LOG = os.path.join(sbx5, "任务中断.jsonl")
        # m2（review-3）：以前只换中断表，服务的 log() 还写生产 反射日志.txt（23:23:09 那 4 行
        # DRAIN 就是这么进去的）。探针一律把日志也指到沙箱。
        RS.LOG = os.path.join(sbx5, "反射日志.txt")
        now = time.time()
        snaps = [{"seq": 1, "tag": "run", "t_in": now - 3, "started_at": now - 2},
                 {"seq": 2, "tag": "queue", "t_in": now - 3, "started_at": None},
                 {"seq": 3, "tag": "done", "t_in": now - 3, "started_at": now - 2}]
        with RS._QLOCK:
            RS._QLIVE.clear()
            RS._QDONE.clear()
            RS._QLIVE[1] = {"seq": 1, "tag": "run", "state": "running", "started_at": now - 2, "t_in": now - 3}
            RS._QLIVE[2] = {"seq": 2, "tag": "queue", "state": "queued", "started_at": None, "t_in": now - 3}
            RS._QDONE[3] = now - 0.5
        n = RS._request_drain_record("shutdown", snaps)
        lines = [json.loads(x) for x in open(RS.INTERRUPT_LOG, encoding="utf-8") if x.strip()]
        by = {ln.get("seq"): ln for ln in lines}
        case("H5 排空记录按退出时刻判：到点还在跑=cut_by_exit、还没轮到=not_started、"
             "结束戳早于退出=finished_before_exit",
             n == 3 and by.get(1, {}).get("outcome") == "cut_by_exit"
             and by.get(2, {}).get("outcome") == "not_started"
             and by.get(3, {}).get("outcome") == "finished_before_exit"
             and by.get(3, {}).get("finished_at") is not None,
             {"n": n, "outcomes": {k: v.get("outcome") for k, v in by.items()}})
        with RS._QLOCK:
            RS._QLIVE.clear()
            RS._QDONE.clear()
        saved_tasks = dict(RS.TASKS)
        try:
            with RS._TASK_LOCK:
                RS.TASKS.clear()
                RS.TASKS["h5-r"] = {"verb": "ping", "owner": "u", "status": "running",
                                    "enqueued_at": now - 2, "started_at": now - 1}
            RS._interrupt_unfinished("shutdown")
            rows = [json.loads(x) for x in open(RS.INTERRUPT_LOG, encoding="utf-8") if x.strip()]
            trow = [r for r in rows if r.get("task_id") == "h5-r"]
            case("H5b 任务中断行也带 outcome（跑到一半=cut_by_exit），与请求行同一套语义",
                 bool(trow) and trow[-1].get("outcome") == "cut_by_exit",
                 {"rows": trow[-1:]})
        finally:
            with RS._TASK_LOCK:
                RS.TASKS.clear()
                RS.TASKS.update(saved_tasks)
    finally:
        RS.INTERRUPT_LOG, RS.LOG = saved_int, saved_log
        with RS._QLOCK:
            RS._QLIVE.clear()
            RS._QDONE.clear()
        shutil.rmtree(sbx5, ignore_errors=True)

    # H6/H7：看门静态判据
    not_gated = ("$failWhy = '新进程没起来" in door
                 and "elseif (-not $ver.ok)" in door
                 and "if ($failWhy -ne '' -and $SkipRollback)" in door)
    alerts = door.count("Write-Alert (") + door.count("Write-Alert(")
    case("H6 看门：回滚判据不吃「成功才判」（起不来/版本不过都进 $failWhy），回滚成功也写告警，"
         "换版锁与两个回滚入口的 --port 都在",
         not_gated and "换版失败已回滚" in door and "换版中.lock" in door
         and "$judge = 'change_lock'" in door and "判据=" in door and alerts >= 3
         and "'--bound-rollback', '--port'" in door
         and "--restore --rollback-dir $rbDir --port $p" in door,
         {"failWhy": not_gated, "alerts": alerts})
    stray95 = [ln.strip() for ln in door.splitlines()
               if "9.5" in ln and not ln.lstrip().startswith("#")]
    case("H7 排空口径一处：反射服务 _DRAIN_S=9.0，看门里没有以 9.5 当口径的行（注释里的沿革不算）",
         float(RS._DRAIN_S) == 9.0 and not stray95,
         {"drain_s": RS._DRAIN_S, "stray": stray95[:3]})


    # ---------------- fix-4 补的不变量（H8/H9/H10，2026-12-07 23:34 生产事故）----------------
    # 事故：`-RestartNow` 换版期间端口消失，常驻看门的「端口掉线 → 提前醒」分支不读锁，
    #   醒了就判 healthz_timeout → 插一次 restart（23:34:50 打死 pid=38860），一次换版变两次。
    # 只锁不变量，不锁文案/数值：
    #   H8 有换版锁 → 端口掉线不能触发 restart（函数级 Test-SwapInFlight + 结构：先读锁、有锁 continue）
    #   H9 锁在手上时第二个换版进不来；陈旧锁可被接管（同一个数 120s 说话）；同一进程二次 Enter 也进不来
    #   H10 探针每轮现读 token：服务换 token 后下一次调用就拿到新值（不缓存），读的就是服务写盘那份
    import 本地鉴权 as AUTH

    def _ps_blk(name):
        i = door.index("function " + name)
        j = door.index("{", i)
        depth = 0
        for k in range(j, len(door)):
            if door[k] == "{":
                depth += 1
            elif door[k] == "}":
                depth -= 1
                if depth == 0:
                    return door[i:k + 1]
        raise ValueError("找不到函数体：" + name)

    PS = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
    _FNS = "\n\n".join(_ps_blk(n) for n in
                       ("Get-ChangeLockPath", "Read-ChangeLock", "Test-SwapInFlight",
                        "Enter-ChangeLock", "Exit-ChangeLock", "Reset-FailWindow"))

    def _ps_head(param=""):
        return (param
                + "$ErrorActionPreference = 'Stop'\n"
                + "$Root = '" + sbx8.replace("'", "''") + "'\n"
                + "$script:ChangeLockStaleS = 120\n"
                + "$script:ChangeLockStream = $null\n"
                + "$script:SwapSaidPid = 0\n"
                + "$script:RestartAt = @()\n"
                + "function Mlog($m) { }\n"
                + _FNS + "\n")

    def _run_ps(tag, body, args=(), timeout=90):
        p = os.path.join(sbx8, tag + ".ps1")
        write(p, body)
        r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-File", p] + list(args), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    def _kv(out):
        d = {}
        for ln in out.splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                d[k.strip()] = v.strip()
        return d

    sbx8 = mk("spine-lock")
    try:
        os.makedirs(os.path.join(sbx8, "运行"), exist_ok=True)
        h8 = _ps_head() + r'''
$lk = Get-ChangeLockPath
"LOCKPATH=" + $lk
"NONE=" + [string]([bool](Test-SwapInFlight 8898))
$now = (Get-Date).ToFileTime()
$enc = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($lk, ("999|8898|" + $now + "|h8"), $enc)
"THIS=" + [string]([bool](Test-SwapInFlight 8898))
"OTHER=" + [string]([bool](Test-SwapInFlight 8899))
[System.IO.File]::WriteAllText($lk, ("999|8898|" + ((Get-Date).AddSeconds(-130)).ToFileTime() + "|h8"), $enc)
"STALE=" + [string]([bool](Test-SwapInFlight 8898))
Remove-Item -LiteralPath $lk -Force
$script:RestartAt = @((Get-Date), (Get-Date), (Get-Date))
"BEFORE_RESET=" + $script:RestartAt.Count
Reset-FailWindow
"AFTER_RESET=" + $script:RestartAt.Count
'''
        rc8, out8 = _run_ps("h8", h8)
        d8 = _kv(out8)
        ok8 = (rc8 == 0 and d8.get("NONE") == "False" and d8.get("THIS") == "True"
               and d8.get("OTHER") == "False" and d8.get("STALE") == "False"
               and d8.get("BEFORE_RESET") == "3" and d8.get("AFTER_RESET") == "0")
        case("H8a 换版锁按端口判：锁在 8898 → 本端口算「换版在动手」、8899 不算、陈旧 130s 不算；"
             "一旦确认换版就把退避阶梯清零（被吃掉的 1/2/5s 不会让真故障撞 backoff_cap）",
             ok8, {"rc": rc8, "readings": d8, "tail": out8[-200:]})

        b0 = door.index("if ($listen8811 -and -not (Listening $Port))")
        win = door[b0:b0 + 1400]
        i_lock = win.find("Test-SwapInFlight $Port")
        i_cont = win.find("continue")
        i_drop = win.find("端口掉线：")
        case("H8b 结构：轮末「端口掉线」分支先读锁（Test-SwapInFlight），有锁 continue 跳过本轮，"
             "没锁才 Mlog 端口掉线 + break（分支里不许直接 Restart-Spine）",
             0 <= i_lock < i_cont < i_drop and "Restart-Spine" not in win[:i_drop],
             {"i_lock": i_lock, "i_cont": i_cont, "i_drop": i_drop})

        h9 = _ps_head("param([string]$Mode = 'try')\n") + r'''
switch ($Mode) {
  'once' { $a = Enter-ChangeLock 8898 'h9a'; "E1=" + $a
           $b = Enter-ChangeLock 8898 'h9b'; "E2=" + $b
           if ($a) { Exit-ChangeLock } }
  'hold' { $a = Enter-ChangeLock 8898 'hold'; "HELD=" + $a; Start-Sleep -Seconds 4
           if ($a) { Exit-ChangeLock } }
  'try'  { $a = Enter-ChangeLock 8898 'try'; "TOOK=" + $a; if ($a) { Exit-ChangeLock } }
}
'''
        lk = os.path.join(sbx8, "运行", "换版中.lock")
        enc = "utf-8"
        _fresh = "999|8898|%d|fresh" % int(time.time() * 10000000 + 116444736000000000)
        write(lk, _fresh)
        rc9a, out9a = _run_ps("h9a", h9, ["-Mode", "try"])
        d9a = _kv(out9a)
        try:
            os.remove(lk)          # 上一轮是被拒的，锁文件仍留在盘上；下一次要一个干净起点
        except OSError:
            pass
        rc9o, out9o = _run_ps("h9o", h9, ["-Mode", "once"])
        d9o = _kv(out9o)
        case("H9a 锁在手上时第二个换版进不来：新锁（刚写）→ Enter 拒；同一进程连开两次 → 第二次也拒",
             rc9a == 0 and rc9o == 0 and d9a.get("TOOK") == "False"
             and d9o.get("E1") == "True" and d9o.get("E2") == "False",
             {"fresh": d9a, "once": d9o, "tail": (out9a + out9o)[-200:]})

        _stale = "999|8898|%d|stale" % int((time.time() - 130) * 10000000 + 116444736000000000)
        write(lk, _stale)
        rc9b, out9b = _run_ps("h9b", h9, ["-Mode", "try"])
        d9b = _kv(out9b)
        case("H9b 陈旧锁（130s > 120s 上限）可被接管：不把换版永久堵死",
             rc9b == 0 and d9b.get("TOOK") == "True", {"stale": d9b, "tail": out9b[-200:]})

        try:
            os.remove(lk)
        except OSError:
            pass
        write(os.path.join(sbx8, "h9h.ps1"), h9)
        # 真·跨进程：持锁进程必须先把脚本写盘再启动，否则 powershell 找不到文件
        ph = subprocess.Popen([PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-File", os.path.join(sbx8, "h9h.ps1"), "-Mode", "hold"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace")
        time.sleep(1.5)
        rc9c, out9c = _run_ps("h9c", h9, ["-Mode", "try"])
        d9c = _kv(out9c)
        hout = ""
        try:
            hout, _ = ph.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            ph.kill()
        case("H9c 跨进程互斥（内核级，不是看文件）：另一个进程持锁时 Enter 拒，锁不是靠「读文件猜」保证的",
             d9c.get("TOOK") == "False", {"other_process": d9c, "holder": (hout or "")[:120]})

        sbx10 = mk("spine-token")
        try:
            t1 = os.path.join(sbx10, "spine-token.txt")
            t2 = os.path.join(sbx10, "服务token.txt")
            write(t1, "T-A\n")
            a1 = AUTH.token([t1, t2])
            write(t1, "T-B-rotated\n")           # 服务重启 → 同一份文件换成新 token
            a2 = AUTH.token([t1, t2])
            write(t1, "")                        # 启动写盘中途被读到
            a3 = AUTH.token([t1, t2])
            write(t2, "T-LEGACY\n")              # 旧凭据链回落
            a4 = AUTH.token([t1, t2])
            a5 = AUTH.token([os.path.join(sbx10, "nope.txt")])
            case("H10 探针每轮现读 token：换 token 后下一次调用就是新值（不缓存），"
                 "空文件/缺失依次回落，全无返回空串",
                 a1 == "T-A" and a2 == "T-B-rotated" and a3 == "" and a4 == "T-LEGACY" and a5 == "",
                 {"a1": a1, "a2": a2, "a3": a3, "a4": a4, "a5": a5})
            case("H10b 探针读的第一份凭据 == 服务写盘那份（同源，不是自己另编一份）",
                 os.path.normcase(AUTH._TOKEN_FILES[0]) == os.path.normcase(RS.TOKEN_FILE)
                 and os.path.normcase(os.path.dirname(AUTH._TOKEN_FILES[0])) == os.path.normcase(RS.SPINE_DIR),
                 {"probe": AUTH._TOKEN_FILES[0], "svc": RS.TOKEN_FILE, "spine_dir": RS.SPINE_DIR})
        finally:
            shutil.rmtree(sbx10, ignore_errors=True)
    finally:
        shutil.rmtree(sbx8, ignore_errors=True)


def sec_i():
    print("I review-4 修复的不变量（fix-5：编码 / 影子预检 / 代际闸 / 副本隔离）", flush=True)
    import 反射服务 as RS

    sbx = mk("spine-enc")
    try:
        # ---------- A①②：中文路径 + 纯 ASCII 机器回执（乱码的根在这里） ----------
        # 路径里故意带中文：PS 无控制台时按 936 解码，非 ASCII 路径必然坏 —— 所以回执必须全 ASCII。
        rb_root = os.path.join(sbx, "影子回滚-中文")
        snap = os.path.join(rb_root, "20261207-234500-快照-中文")
        write(os.path.join(snap, "manifest.json"), json.dumps({"files": [], "version": "v-T"}, ensure_ascii=False))
        RC = _load_mod("_recon_i", RECON)
        RC.ROLLBACK_ROOT = rb_root
        RC._bind_rollback(snap, {"files": []}, 8898)
        env = dict(os.environ)
        env.update({"SPINE_ROLLBACK_ROOT": rb_root, "PYTHONIOENCODING": "utf-8"})
        r = subprocess.run([PY, RECON, "--bound-rollback", "--port", "8898", "--json"],
                           cwd=HERE, env=env, capture_output=True, timeout=120)
        raw = r.stdout or b""
        try:
            nonascii = [b for b in raw if b > 127]
        except TypeError:
            nonascii = []
        jo = {}
        try:
            jo = json.loads(raw.decode("ascii"))
        except Exception:
            jo = {}
        case("I-A1 --bound-rollback --json 回执纯 ASCII（含中文路径时一个 >127 字节都没有），"
             "且 dir 解出来就是绑定那份（PS 按 936 解码也不会坏）",
             r.returncode == 0 and not nonascii and jo.get("ok") is True
             and os.path.normcase(jo.get("dir") or "") == os.path.normcase(snap)
             and os.path.basename(jo.get("file") or "") == "BOUND-8898.json",
             {"rc": r.returncode, "nonascii": len(nonascii), "json": jo, "tail": raw[-160:]})

        # A①：看门进程内三层编码设置（有控制台/无控制台都要生效），且解析走 --json 不再抠人读文本
        door = read(DOOR)
        a1 = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8" in door
              and "$env:PYTHONIOENCODING = 'utf-8'" in door)
        a2 = ("'--bound-rollback', '--port', [string]$p, '--json'" in door
              and "ConvertFrom-Json" in door)
        a3 = "Select-Object -Last 1)\n    }\n    if (-not $rbDir)" not in door   # 老的「取最后一行」抠法已不在
        case("I-A2 看门：①进程内 OutputEncoding=UTF8 + PYTHONIOENCODING/PYTHONUTF8 都设（try 包住），"
             "②回滚选点只吃 --json 那份并用 ConvertFrom-Json 取 dir，不再从人读文本抠最后一行",
             a1 and a2 and a3, {"env": a1, "json": a2, "no_lastline": a3})

        # A③：真·无控制台（WMI Win32_Process）跑同一个解析路径，中文路径必须原样回来
        ps = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
        probe = os.path.join(sbx, "wmi-probe.ps1")
        outfile = os.path.join(sbx, "wmi-out.txt")
        script = ("param([string]$Out)\r\n"
                  + "$ErrorActionPreference = 'Continue'\r\n"
                  + "$env:SPINE_ROLLBACK_ROOT = '" + rb_root.replace("'", "''") + "'\r\n"
                  + "$env:PYTHONIOENCODING = 'utf-8'\r\n"
                  + "$lines = New-Object System.Collections.ArrayList\r\n"
                  + "try {\r\n"
                  + "  $raw = @(& '" + PY + "' '" + RECON + "' --bound-rollback --port 8898 --json 2>&1)\r\n"
                  + "  $rc = $LASTEXITCODE\r\n"
                  + "  [void]$lines.Add('RC=' + $rc)\r\n"
                  + "  $line = (@($raw) | ForEach-Object { ([string]$_).Trim() } | Where-Object { $_ -match '^\\{' } | Select-Object -Last 1)\r\n"
                  + "  $jo = $line | ConvertFrom-Json\r\n"
                  + "  [void]$lines.Add('OK=' + [string]$jo.ok)\r\n"
                  + "  [void]$lines.Add('DIR=' + [string]$jo.dir)\r\n"
                  + "  [void]$lines.Add('EXISTS=' + [string](Test-Path -LiteralPath ([string]$jo.dir)))\r\n"
                  + "} catch {\r\n"
                  + "  [void]$lines.Add('ERR=' + $_.Exception.Message)\r\n"
                  + "}\r\n"
                  + "try { [System.IO.File]::WriteAllLines($Out, [string[]]$lines.ToArray(), (New-Object System.Text.UTF8Encoding($false))) } catch { }\r\n")
        write(probe, script)
        launcher = os.path.join(sbx, "wmi-launch.ps1")
        write(launcher,
              "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = '"
              + '"' + ps + '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + probe + '" -Out "' + outfile + '"'
              + "' } | Out-Null\r\n")
        wm = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                             "-File", launcher],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        got = ""
        for _ in range(80):
            if os.path.isfile(outfile) and os.path.getsize(outfile) > 0:
                try:
                    got = read(outfile)
                except Exception:
                    got = ""
                if "RC=" in got or "ERR=" in got:
                    break
            time.sleep(0.25)
        kv = {}
        for ln in (got or "").splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                kv[k.strip()] = v.strip()
        case("I-A3 无控制台（WMI Win32_Process.Create）形态下同一路径取到中文目录：RC=0、EXISTS=True、"
             "且没有 鍢庡槑 类替换字符（路径是原样带回来的，不是从坏字节里猜的）",
             kv.get("RC") == "0" and kv.get("OK") == "True" and kv.get("EXISTS") == "True"
             and "\ufffd" not in (kv.get("DIR") or "") and (kv.get("DIR") or "") != "",
             {"wmi_rc": wm.returncode, "readings": kv, "raw": (got or "")[:200]})

        # ---------- C：代际闸 ----------
        # C②：显式 --since 0/垃圾 → 拒绝（rc=2），不静默放过旧绑定
        r0 = subprocess.run([PY, RECON, "--bound-rollback", "--port", "8898", "--json", "--since", "0"],
                            cwd=HERE, env=env, capture_output=True, timeout=120)
        j0 = {}
        try:
            j0 = json.loads((r0.stdout or b"").decode("ascii"))
        except Exception:
            j0 = {}
        case("I-C1 --since 显式为 0 → rc=2 拒绝并写明原因（原来会静默当成「不带 --since」，旧绑定直接放行）",
             r0.returncode == 2 and j0.get("ok") is False
             and any("--since" in str(x) for x in (j0.get("reason") or [])),
             {"rc": r0.returncode, "json": j0})

        # C③：legacy alias（无 port 字段）默认不认，只认 --allow-legacy；跨端口别名一律拒
        RC.ROLLBACK_ROOT = rb_root
        alias = os.path.join(rb_root, "BOUND.json")
        write(alias, json.dumps({"dir": snap, "ts": time.time()}, ensure_ascii=False))
        try:
            os.remove(RC._bound_file(8898))
        except OSError:
            pass
        why1 = []
        p_default = RC.bound_rollback(None, 8898, False, why1)
        why2 = []
        p_allow = RC.bound_rollback(None, 8898, True, why2)
        write(alias, json.dumps({"dir": snap, "ts": time.time(), "port": 8899}, ensure_ascii=False))
        why3 = []
        p_cross = RC.bound_rollback(None, 8898, True, why3)
        case("I-C2 legacy 别名（BOUND.json 无 port）默认不认（并给原因），显式 --allow-legacy 才认；"
             "别名写着别的端口时连 --allow-legacy 也不认（跨端口不许被接受）",
             p_default == "" and p_allow and os.path.normcase(p_allow) == os.path.normcase(snap)
             and p_cross == "" and any("legacy" in x for x in why1) and any("跨端口" in x for x in why3),
             {"default": p_default, "allow": p_allow, "cross": p_cross,
              "why1": why1[:2], "why3": why3[:2]})

        # C①：--save-rollback 真的写出 BOUND-<port>.json（生产 .rollback 里只有无 port 的 legacy 别名，
        #       就是「代际闸在生产上形同没装」的原因）
        rb2 = os.path.join(sbx, "rb-save")
        env2 = dict(os.environ)
        env2.update({"SPINE_ROLLBACK_ROOT": rb2, "REFLEX_PORT": "1"})
        rs = subprocess.run([PY, RECON, "--save-rollback", "--port", "8898", "--label", "i-c1"],
                            cwd=HERE, env=env2, capture_output=True, timeout=180)
        bf = os.path.join(rb2, "BOUND-8898.json")
        bj = {}
        try:
            bj = json.load(open(bf, encoding="utf-8"))
        except Exception:
            bj = {}
        case("I-C3 --save-rollback 生成 BOUND-<port>.json（不是只有无 port 的 legacy BOUND.json），"
             "且 port / created_epoch / dir 三项齐全",
             os.path.isfile(bf) and int(bj.get("port") or 0) == 8898
             and float(bj.get("created_epoch") or 0) > 0
             and os.path.isdir(str(bj.get("dir") or "")),
             {"rc": rs.returncode, "bound": bj})

        # ---------- D：副本真隔离（BASE 从环境来，派生目录都跟着走） ----------
        src = read(os.path.join(HERE, "反射服务.py"))
        d1 = 'BASE = os.path.abspath(os.environ.get("SPINE_BASE") or _PROD_BASE)' in src
        d2 = ('HERE = os.path.join(BASE' in src) and ('DATA = os.path.join(BASE' in src) \
            and ('os.path.join(HERE, "反射日志.txt")' in src)
        d3 = "IS_PROD_BASE =" in src and 'os.environ.get("SPINE_VISION_PORT")' in src
        case("I-D1 反射服务：BASE 由 SPINE_BASE 决定（缺省才回生产），HERE/LOG/DATA 从 BASE 派生，"
             "视觉 worker 端口可由 SPINE_VISION_PORT 覆盖",
             d1 and d2 and d3, {"base": d1, "derived": d2, "vw": d3})

        sbx_base = os.path.join(sbx, "副本基")
        env3 = dict(os.environ)
        env3.update({"SPINE_BASE": sbx_base, "SPINE_VISION_PORT": "0"})
        code = ("import json,反射服务 as RS;"
                "print(json.dumps({'BASE':RS.BASE,'LOG':RS.LOG,'DATA':RS.DATA,"
                "'VW':int(RS._VW.get('port') or 0),"
                "'VW_ENSURE':RS._vw_ensure()[0]},ensure_ascii=False))")
        r3 = subprocess.run([PY, "-c", code], cwd=HERE, env=env3, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=180)
        try:
            v = json.loads((r3.stdout or "").strip().splitlines()[-1])
        except Exception:
            v = {}
        nb = os.path.normcase(sbx_base)
        vw_port = v.get("VW")
        case("I-D2 副本（SPINE_BASE 指沙箱）启动后：BASE/LOG/DATA 全落沙箱、视觉 worker 端口=0 且 "
             "_vw_ensure 不起（8812 与生产 运行\\ 都不被碰）",
             bool(v) and os.path.normcase(v.get("BASE") or "") == nb
             and os.path.normcase(v.get("LOG") or "").startswith(nb)
             and os.path.normcase(v.get("DATA") or "").startswith(nb)
             and vw_port is not None and int(vw_port) == 0 and v.get("VW_ENSURE") is False,
             {"rc": r3.returncode, "readings": v, "err": (r3.stderr or "")[-160:]})

        # ---------- B：换版必须保旧（结构 + 端口选择） ----------
        i_gate = door.find("Test-ServiceArgsGate $p $argsText")
        i_pre = door.find("Invoke-ShadowPrecheck $p $argsText")
        i_shut = door.find("'/shutdown'")
        i_pre_def = door.find("function Invoke-ShadowPrecheck")
        pre_blk = door[i_gate:i_shut] if 0 <= i_gate < i_shut else ""
        case("I-B1 看门结构：影子预检的定义在先、调用在安全闸之后 /shutdown 之前；预检不过就 return"
             "（下面的 token 读取与 Stop-Process 一个都不执行）",
             0 <= i_pre_def < i_gate < i_pre < i_shut
             and "if (-not $pre.ok)" in pre_blk and "return $res" in pre_blk
             and "Stop-Process" not in pre_blk,
             {"def": i_pre_def, "gate": i_gate, "call": i_pre, "shutdown": i_shut})

        i_skip = door.find("if ($q -eq $p -or $q -eq 8812) { continue }")
        # I-B2 锁的是 fix-5 定下来的**隔离口径**（不是注释里的话）：
        #   ① 影子端口避开主端口与 8812；② 影子**不许**改 SPINE_BASE（它指工作区根，HERE 从它算，
        #   改了影子就找不到 VERSION/界面.json，同源校验变成「影子自己残了」）；③ 会写盘的三样
        #   （--state-file / --interrupt-log / SPINE_LOG_FILE）全落临时目录；④ 收尾杀影子。
        i_b2 = door.find("function Invoke-ShadowPrecheck")
        i_b2e = door.find("\nfunction ", i_b2 + 10) if i_b2 >= 0 else -1
        # fix-7（C1）：`--state-file`/`--interrupt-log` 这两个字面量搬进了纯函数 Get-ShadowArgPlan
        # （绑定参数拼装要能被单测），所以切片要从它开始——隔离口径本身没变。
        i_pl = door.find("function Get-ShadowArgPlan")
        i_from = min([x for x in (i_pl, i_b2) if x >= 0]) if 0 <= i_b2 < i_b2e else i_b2
        sh_blk = door[i_from:i_b2e] if 0 <= i_b2 < i_b2e else ""
        case("I-B2 影子端口避开主端口与 8812；影子不改 SPINE_BASE（保持生产根才能同源），"
             "写盘三样（state/interrupt-log/SPINE_LOG_FILE）全落临时目录，SPINE_VISION_PORT=0，收尾杀影子",
             0 <= i_skip and sh_blk != ""
             and "$env:SPINE_BASE" not in sh_blk
             and "$env:SPINE_VISION_PORT = '0'" in sh_blk
             and "$env:SPINE_LOG_FILE = $lgLog" in sh_blk
             and "[System.IO.Path]::GetTempPath()" in sh_blk
             and "'--state-file'" in sh_blk and "'--interrupt-log'" in sh_blk
             and "Stop-Process -Id $o2 -Force" in sh_blk,
             {"skip": i_skip, "blk": len(sh_blk), "base": "$env:SPINE_BASE" in sh_blk})
    finally:
        shutil.rmtree(sbx, ignore_errors=True)


# ---------------- J review-6 修复的不变量（fix-7，2026-12-08）----------------
# 来源：review-6 的三条实测事实——
#   ① 影子命令行里 `--port` 出现两次（影子端口 + -ServiceArgs 里的主端口），argparse 后者胜，
#      state 文件 port=8898、8898 上两个 owner；② 预检注释写 8s、实测 20.76–21.64s；
#   ③ 看门进程跑的是旧字节（pid 22284 起于 01:00:38，文件 mtime 01:04:49）。
def sec_j():
    print("J fix-7 修复的不变量（影子绑定 / 预检上限 / 自身同源 / 报数如实）", flush=True)
    door = read(DOOR)

    # J1：影子命令行拼装是纯函数，直接跑它——「--port 只出现一次且等于影子端口」必须成立
    ps = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
    sbx = mk("spine-shplan")
    try:
        i_a = door.find("$script:ShadowDropKeys")
        i_b = door.find("\nfunction Invoke-ShadowPrecheck")
        seg = door[i_a:i_b] if 0 <= i_a < i_b else ""
        if not seg.strip():
            case("J1 影子命令行拼装：--port 只出现一次且等于影子端口", False, "取不到 Get-ShadowArgPlan")
        else:
            src = os.path.join(sbx, "plan-src.ps1")
            write(src, seg)
            drv = os.path.join(sbx, "plan.ps1")
            out = os.path.join(sbx, "plan-out.txt")
            write(drv,
                  "param([string]$Out)\r\n"
                  + "try {\r\n"
                  + "  . ([scriptblock]::Create((Get-Content -LiteralPath '" + src.replace("'", "''") + "' -Raw -Encoding UTF8)))\r\n"
                  + "  $rows = New-Object System.Collections.ArrayList\r\n"
                  + "  $a = Get-ShadowArgPlan '--port 8898' 8905 'S.json' 'I.jsonl' 'spine.py'\r\n"
                  + "  $b = Get-ShadowArgPlan '' 8905 'S.json' 'I.jsonl' 'spine.py'\r\n"
                  + "  $c = Get-ShadowArgPlan '--port=8898 --host 0.0.0.0 --base D:\\x --jsonline-port 8833 --state-file S.json' 8905 'S.json' 'I.jsonl' 'spine.py'\r\n"
                  + "  [void]$rows.Add('A_CMD=' + ($a.cmd -join '|'))\r\n"
                  + "  [void]$rows.Add('A_NOTE=' + $a.note)\r\n"
                  + "  [void]$rows.Add('B_CMD=' + ($b.cmd -join '|'))\r\n"
                  + "  [void]$rows.Add('B_NOTE=' + $b.note)\r\n"
                  + "  [void]$rows.Add('C_CMD=' + ($c.cmd -join '|'))\r\n"
                  + "  [void]$rows.Add('C_NOTE=' + $c.note)\r\n"
                  + "} catch {\r\n"
                  + "  [void]$rows.Add('ERR=' + $_.Exception.Message)\r\n"
                  + "}\r\n"
                  + "[System.IO.File]::WriteAllLines($Out, [string[]]$rows.ToArray(), (New-Object System.Text.UTF8Encoding($false)))\r\n")
            subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-File", drv, "-Out", out],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            kv = {}
            for ln in (read(out) if os.path.isfile(out) else "").splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    kv[k] = v
            def _toks(s):
                return [x for x in s.split("|") if x]

            def _port_pair(tk):
                """('--port' 的次数, --port 后面的值)。"""
                n = sum(1 for t in tk if t == "--port")
                val = tk[tk.index("--port") + 1] if n == 1 and tk.index("--port") + 1 < len(tk) else ""
                return n, val

            na, va = _port_pair(_toks(kv.get("A_CMD", "")))
            nb, vb = _port_pair(_toks(kv.get("B_CMD", "")))
            tc = _toks(kv.get("C_CMD", ""))
            nc, vc = _port_pair(tc)
            j1a = na == 1 and va == "8905" and "已剔除 1 项：--port 8898" in kv.get("A_NOTE", "")
            j1b = nb == 1 and vb == "8905" and kv.get("B_NOTE", "") == ""
            j1c = (nc == 1 and vc == "8905"
                   and "--host" not in tc and "--base" not in tc
                   and "8833" in tc                       # --jsonline-port 只是端口，不改绑定目标 → 保留
                   and kv.get("C_NOTE", "").count("--") >= 3)
            case("J1 影子命令行：--port 只出现一次且等于影子端口（8898→8905）；"
                 "`--port/--host/--base/--service-base` 从 -ServiceArgs 里剔除并留「已剔除 N 项」；"
                 "`--jsonline-port` 这类不改绑定目标的保留",
                 j1a and j1b and j1c,
                 {"A": kv.get("A_CMD", ""), "Anote": kv.get("A_NOTE", ""),
                  "B": kv.get("B_CMD", ""), "C": kv.get("C_CMD", ""), "Cnote": kv.get("C_NOTE", "")})
    finally:
        shutil.rmtree(sbx, ignore_errors=True)

    # J2：预检里的「主端口 owner 数」不变量 —— 拉影子前后各取一次 owner 全集，多出来的那个就是被盖掉端口的影子
    i_p = door.find("function Invoke-ShadowPrecheck")
    i_pe = door.find("\nfunction ", i_p + 10) if i_p >= 0 else -1
    sh_blk = door[i_p:i_pe] if 0 <= i_p < i_pe else ""
    case("J2 预检期主端口 owner 不变量：拉影子前后各取一次 owner 全集，"
         "多出未预期的 pid 就判 steal 并点名（owner 必须仍是 1 个）",
         sh_blk != ""
         and sh_blk.count("Get-PortOwnerSet $p") >= 2
         and "$ownersBefore -notcontains $_" in sh_blk
         and "Get-ShadowArgPlan $argsText" in sh_blk
         and "已剔除" in door and "影子预检：" in sh_blk
         and "主端口 ' + $p + ' 现在 owner=" in sh_blk,
         {"n_ownerset": sh_blk.count("Get-PortOwnerSet $p"), "len": len(sh_blk)})

    # J3：预检等监听有硬上限，且「一个数说了算」——注释/日志/判据都取 $script:PrecheckWaitS，不再 40 轮 × 0.5s
    mv = None
    m = __import__("re").search(r"\$script:PrecheckWaitS\s*=\s*([0-9.]+)", door)
    if m:
        mv = float(m.group(1))
    case("J3 预检等监听：上限是 $script:PrecheckWaitS 一个数（≤8s），超限判 timeout；"
         "不再 40 轮 × Listening（实测 20.76/21.21/21.64s）",
         0 < (mv or 0) <= 8
         and "while ((((Get-Date) - $t0).TotalSeconds) -lt $capS)" in sh_blk
         and "how = 'timeout'" in sh_blk
         and "-lt 40" not in sh_blk,
         {"cap": mv})

    # J4：M2 报数如实 —— 模块清单为空时不许说成「1 个模块不同步」
    import 版本对账 as RC
    w0 = RC._inconsistent_why({"ok": False, "version_file": {"match": True},
                               "modules": {"count": 0, "match": 0, "mismatch": 0, "ok": True}, "mismatches": []})
    w1 = RC._inconsistent_why({"ok": False, "version_file": {"match": True},
                               "modules": {"count": 13, "match": 11, "mismatch": 2, "ok": False}, "mismatches": []})
    w2 = RC._inconsistent_why({"ok": False, "version_file": {"match": False},
                               "modules": {"count": 13, "match": 13, "mismatch": 0, "ok": True}, "mismatches": []})
    case("J4 版本对账：0 个模块如实报「清单为空」，不当成 1 个不一致；"
         "有不同步报真数；VERSION 不符单独点名",
         "0 个" in w0 and "1 个模块不同步" not in w0 and "2 个模块不同步" in w1 and "VERSION" in w2,
         {"w0": w0, "w1": w1, "w2": w2})

    # J5：文档与实现逐字一致（spec 判据 5）
    doc = read(os.path.join(ROOT, "交接", "脊髓-一句话上手.md"))
    seg5 = doc[doc.find("换版三步"):doc.find("换版三步") + 2600] if "换版三步" in doc else ""
    case("J5 换版三步文档：绑定写的是 BOUND-<port>.json（按端口各一份），"
         "无参 --restore 只认 BOUND-<port>.json，无 port 的旧别名默认不认、要 --allow-legacy",
         "BOUND-<port>.json" in seg5 and "--allow-legacy" in seg5
         and "只认 BOUND.json，没有绑定就拒绝" not in seg5
         and "BOUND-<port>.json" in read(RECON),
         {"seg": len(seg5)})

    # J6：看门自身同源（M5）——启动记 sha，-Once 与常驻循环各查一次，变了就告警 + 同一命令行自重启
    case("J6 看门自身同源：启动记 sha256/长度/mtime；循环每轮查、-RestartNow 入口也查；"
         "变了写告警并按同一命令行自重启",
         "function Test-SelfSync" in door and "function Restart-Self" in door
         and "function Get-SelfLaunchTail" in door
         and "$ss = Test-SelfSync" in door and "$ssr = Test-SelfSync" in door
         and "看门同源：" in door and "不自动重启自身" in door,
         {"self": door.count("Test-SelfSync")})


def main():
    print("== 换版同源校验不变量（节点 ec8afb28）==", flush=True)
    only = [x for x in sys.argv[1:] if not x.startswith("-")]
    for fn in (sec_a, sec_b, sec_c, sec_d, sec_e, sec_f, sec_g, sec_h, sec_i, sec_j):
        if only and fn.__name__[4:] not in only and fn.__name__ not in only:
            continue
        try:
            fn()
        except Exception as e:
            case(fn.__name__ + " 段整体抛异常", False, repr(e)[:180])
    npass = sum(1 for c in CASES if c["ok"])
    total = len(CASES)
    print("")
    print("合计 %d 条：PASS %d / FAIL %d" % (total, npass, total - npass))
    print(json.dumps({"pass": npass, "total": total,
                      "fails": [c for c in CASES if not c["ok"]]}, ensure_ascii=False))
    return 0 if (total > 0 and npass == total) else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
