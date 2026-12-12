# -*- coding: utf-8 -*-
"""_测试_任务工作记忆_20261208.py —— spec 判据 1–8（节点 50989bb3：任务工作记忆 scratch.jsonl）

fix-2（2026-12-08）按 review-2 的 3 critical + 5 minor 重写测试口径：
  C1 判 6 只锁稳定不变量（wrote=2000/重试 0/放弃 0、10×200 不换页、增量读 ≤5%、默认读 <2KB）；
     RSS / privateWorkingSet 只写日志行，**不进 failed**（Windows 裁工作集，是环境量）。
  C2 判词改整词相等：planet / "planet 页面标题" / {"cls":"shoulder-button"} 必须能存（误杀 0）；
     nextStep/planB/plan_id/shouldDo/策略_x/下一步/成功判定/失败判定 必须拒（漏放 0）。
  C3 判 3 补碎页：30KB 单行连写能一直写；字节触发允许 rollup.n<150；1MB 上限自然触达。
  m1 判 7 走不折叠视图 GET /ps?all=1（spine ps --receipt 会被 _CAP_KEEP 折成 8 行历史任务）。
  m2 只走公开面（CLI/HTTP/任务.py 公开函数），不断言 _scratch_archives / SCRATCH_CAP_BYTES，
     不 monkeypatch os.replace；改用 4 进程并发写这个真实场景。
  m3 invariants 不在 schema 里，是 契约测试.py:242 现算——报告口径，不在本脚本断言。
  m4 序号与 spec 的 8 条逐条对齐；判 8 = 回归差集（本脚本只登记口径，真正读数在 回归.py）。
  m5 src 接受 VERB / " Human " 变体后规范化，写进 schema.fields.src.desc 并有断言。

fix-3（2026-12-08，只修 review-3 的 3 条 minor，不回复审）：
  m1 判 5 不再锁「行数恰好 5」：kill 落点在 0.05–0.15s 内漂移，断言改 `5 <= len(lines) <= 6`，
     另加「行数随时间单调不减」；重启后读回改 `5 <= len(items) <= 6` 且前 5 条 key 全在。
  m2 value 侧按 spec.md:11 字面口径补一条**整串相等**拒写（成功/失败/成功判定/失败判定），
     包含式观测（点击成功/保存失败）仍放行；CLI 与 HTTP 两面各留断言。
  m3 子进程脚本写进 `tempfile.mkdtemp()`，finally 连目录一起删——产品目录不留 `_tmp_*`。

锁的是**不变量**，不是文案（不锁 JSON 字段顺序、不锁日志文案、不锁压缩字节）：
  1 写入与读回    ：写一条 obs，能按 key+value 读回；同一任务内 t 严格递增
  2 增量游标      ：写 5 条后 --since 3 只回第 4、5 条，新游标 = 最大序号（5）
  3 换页          ：连写 250 条 → 一次换页；scratch.jsonl ≤ 201 行、恰 1 行 kind:rollup、
                    value.n==150、scratch-1.jsonl.z 解压出 150 行；大单行允许碎页
  4 越界拒写      ：key/value 命中判断词 → 退出码 2、回执 refused:judgement_not_allowed、行数不变
  5 断点续存      ：写到第 5 行时 kill 写者 → 只剩完整行（无半行，5~6 行且行数单调不减）；服务重启后仍读得到
  6 内存          ：见上 C1——判不出真增长，缺稳定的内存量法；只锁与负载无关的 4 条不变量
  7 不污染状态机  ：写 scratch 不动 task.json（字节/mtime 全不变），/ps?all=1 同一行不变
  8 不回归        ：回归.py 失败集合新增 0（本脚本只登记口径）

跑法：python _测试_任务工作记忆_20261208.py [--keep] [--no-restart]
末行吐 {"pass":N,"total":M,"failed":[...]}；全过 exit 0，否则 exit 1。
--no-restart：不重启服务（只验本地路径），判 5 会标 FAIL 并写清原因——不许假装过。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
SPINE = os.path.join(HERE, "脊髓统.py")
SVC = "http://127.0.0.1:8811"
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")
RESTART_PS1 = os.path.join(HERE, "反射服务-重启.ps1")
GUARD_PS1 = os.path.join(HERE, "反射服务-看护.ps1")
PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
KEEP = "--keep" in sys.argv
NO_RESTART = "--no-restart" in sys.argv
STAMP = time.strftime("%H%M%S")
ROWS = []


def add(name, ok, detail=""):
    ROWS.append({"name": name, "ok": bool(ok), "detail": str(detail)[:600]})
    return bool(ok)


def mk_tmpdir(tag):
    """测试用临时目录（review-3 m3）：子进程脚本写到 %TEMP% 下，产品目录不留 `_tmp_*`。

    回归.py 到点直接 kill 测试进程，finally 不执行；只有落在 %TEMP% 才不会污染产品目录。
    """
    return tempfile.mkdtemp(prefix="sw-testmem-%s-" % tag)


def spine(*args, timeout=120):
    """跑一条脊髓命令，回 (rc, 解析出的最后一个 JSON 对象或 None, stdout, stderr)。"""
    r = subprocess.run([PY, SPINE] + [str(a) for a in args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=ENV, cwd=BASE, timeout=timeout)
    out, err, rc = r.stdout or "", r.stderr or "", r.returncode
    obj = None
    for line in reversed([x for x in out.splitlines() if x.strip()]):
        try:
            cand = json.loads(line)
        except ValueError:
            continue
        if isinstance(cand, dict):
            obj = cand
            break
    return rc, obj, out, err


def token():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def http_get(path, timeout=20, auth=True):
    import urllib.request as uq
    req = uq.Request(SVC + path, headers={"Accept": "application/json"})
    if auth:
        req.add_header("Authorization", "Bearer " + token())
    try:
        with uq.urlopen(req, timeout=timeout) as f:
            return int(getattr(f, "status", 200) or 200), json.loads(f.read().decode("utf-8") or "{}")
    except Exception as e:
        return 0, {"ok": False, "error": repr(e)[:200]}


def http_post(path, body, timeout=30):
    import urllib.request as uq
    req = uq.Request(SVC + path, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                     headers={"Content-Type": "application/json",
                              "Authorization": "Bearer " + token()})
    try:
        with uq.urlopen(req, timeout=timeout) as f:
            return int(getattr(f, "status", 200) or 200), json.loads(f.read().decode("utf-8") or "{}")
    except Exception as e:
        code = getattr(e, "code", 0) or 0
        body_txt = ""
        try:
            body_txt = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        try:
            return int(code), json.loads(body_txt or "{}")
        except ValueError:
            return int(code), {"ok": False, "error": body_txt[:200] or repr(e)[:200]}


def http_get_len(path, timeout=25):
    """GET 一次，回 (状态码, 响应体字节数, 解析出的 JSON)。给「回执到底多大」量读数用。"""
    import urllib.request as uq
    req = uq.Request(SVC + path, headers={"Accept": "application/json",
                                          "Authorization": "Bearer " + token()})
    try:
        with uq.urlopen(req, timeout=timeout) as f:
            raw = f.read()
            return int(getattr(f, "status", 200) or 200), len(raw), json.loads(raw.decode("utf-8") or "{}")
    except Exception as e:
        return 0, 0, {"ok": False, "error": repr(e)[:200]}


def metrics_text():
    import urllib.request as uq
    req = uq.Request(SVC + "/metrics", headers={"Authorization": "Bearer " + token()})
    try:
        with uq.urlopen(req, timeout=20) as f:
            return f.read().decode("utf-8", "replace")
    except Exception:
        return ""


def metric(name):
    txt = metrics_text()
    m = re.search(r"^%s\s+(\d+)\s*$" % re.escape(name), txt, re.M)
    return int(m.group(1)) if m else -1


def wait_health(deadline_s=60):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        code, r = http_get("/health", timeout=5, auth=False)
        if code == 200 and isinstance(r, dict):
            return True, r
        time.sleep(1)
    return False, {}


def wait_ready(tries=40):
    """等「写」真的能过。health 的 ok=true 挡不住 draining 窗口：服务刚重启时 /health 先活、
    /mem 还返 503 draining（retry_after 19s、drain_budget 9s），判 1 就被打成 rc=1。

    用真实写探针把窗口等过去：同一条探针写必须连续 2 次 200 才算就绪。
    """
    ok_n = 0
    last = ""
    for i in range(tries):
        code, r = http_post("/mem", {"task": tid("ready"), "key": "就绪%d" % i,
                                     "value": {"i": i}, "src": "human"}, timeout=15)
        last = "code=%s %s" % (code, str(r)[:120])
        if code == 200:
            ok_n += 1
            if ok_n >= 2:
                return True, "连续 2 次 /mem 200（第 %d 次探针）| %s" % (i + 1, last)
        else:
            ok_n = 0
        time.sleep(0.5)
    return False, "40 次探针没等到连续 200：%s" % last


def restart_service():
    """重启走项目自带脚本：先 重启.ps1（它是唯一真会重启的），失败再 看护.ps1。
    两条都不成 → 返回 (False, why)，由调用方如实记 FAIL（不换第三种手动方式）。"""
    before = http_get("/health", auth=False)[1]
    out = []
    for ps1 in (RESTART_PS1, GUARD_PS1):
        if not os.path.exists(ps1):
            out.append("%s 不存在" % os.path.basename(ps1))
            continue
        try:
            r = subprocess.run([r"C:\Program Files\PowerShell\7\pwsh.exe", "-NoProfile",
                                "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=120)
            out.append("%s rc=%s %s" % (os.path.basename(ps1), r.returncode,
                                        ((r.stdout or "").strip() + " " + (r.stderr or "").strip())[:200]))
        except Exception as e:
            out.append("%s 跑不动：%r" % (os.path.basename(ps1), e))
        ok, after = wait_health(45)
        if ok and after.get("pid") != before.get("pid"):
            return True, {"pid_before": before.get("pid"), "pid_after": after.get("pid"),
                          "tries": out}
        if ok and not before.get("pid"):
            return True, {"pid_before": before.get("pid"), "pid_after": after.get("pid"),
                          "tries": out}
    return False, {"pid_before": before.get("pid"), "tries": out}


def py_dir():
    sys.path.insert(0, HERE)
    import 任务 as T
    return T


T = py_dir()

TIDS = {}


def tid(tag):
    return TIDS.setdefault(tag, "testmem-%s-%s" % (STAMP, tag))


def fresh(tag, steps=None, meta=None):
    """建（或重建）一条真任务；返回 task_id。"""
    t = tid(tag)
    d = T.task_dir(t)
    if os.path.isdir(d):
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    T.create(steps or [{"do": "status", "note": "测试步"}], task_id=t, meta=meta or {"test": "mem"})
    return t


def scratch_lines(t):
    p = T.scratch_path(t)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return [x for x in f.read().split("\n") if x.strip()]
    except FileNotFoundError:
        return []


def rows_of(t):
    out = []
    for line in scratch_lines(t):
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append({"_bad": line[:80]})
    return out


def arch_names(t):
    """按页号排好的归档文件名——从任务目录的公开文件面数，不碰 任务.py 的私有符号（review-2 m2）。"""
    d = T.task_dir(t)
    try:
        names = [x for x in os.listdir(d) if re.match(r"^scratch-(\d+)\.jsonl\.z$", x)]
    except OSError:
        return []
    return sorted(names, key=lambda x: int(re.search(r"(\d+)", x).group(1)))


# ---------------------------------------------------------------- 判 1 写入与读回
def case_write_read():
    t = fresh("m1")
    rc1, r1, _, e1 = spine("mem", "--task", t, "--write", "--key", "见到的窗口",
                           "--value", json.dumps({"title": "记事本", "hwnd": 1234}, ensure_ascii=False))
    time.sleep(0.01)
    rc2, r2, _, e2 = spine("mem", "--task", t, "--write", "--key", "看到的字", "--value", "空白文档")
    ok_w = (rc1 == 0 and rc2 == 0 and isinstance(r1, dict) and r1.get("ok")
            and isinstance(r2, dict) and r2.get("ok"))
    add("判1 写入两条 rc==0 且回执 ok", ok_w, "rc=%s/%s %s %s" % (rc1, rc2, str(r1)[:200], e1[:120]))
    # fix-1/m2：GET /mem 默认只给摘要（items 为空），要看条目必须显式 --full
    rc, r, out, err = spine("mem", "--task", t, "--full")
    items = (r or {}).get("items") or []
    hit = [x for x in items if x.get("key") == "见到的窗口"]
    add("判1 读回同一条（key+value 一致）",
        bool(hit) and isinstance(hit[0].get("value"), dict) and hit[0]["value"].get("hwnd") == 1234
        and hit[0]["value"].get("title") == "记事本",
        "rc=%s items=%s" % (rc, str(items)[:300]))
    ts = [int(x.get("t") or 0) for x in items if x.get("kind") != "rollup"]
    add("判1 t 严格递增", len(ts) >= 2 and all(ts[i] < ts[i + 1] for i in range(len(ts) - 1)), ts[:6])


# ---------------------------------------------------------------- 判 2 增量游标
def case_cursor():
    t = fresh("m2")
    for i in range(1, 6):
        T.mem_write(t, "k%d" % i, {"i": i})
    rc, r, out, err = spine("mem", "--task", t, "--since", "3", "--full")
    items = (r or {}).get("items") or []
    seqs = [int(x.get("seq") or 0) for x in items]
    add("判2 since=3 只回第 4、5 条", rc == 0 and seqs == [4, 5], "rc=%s seqs=%s out=%s" % (rc, seqs, out[-200:]))
    add("判2 新游标=5", int((r or {}).get("cursor") or 0) == 5, "cursor=%s" % (r or {}).get("cursor"))
    rc2, r2, _, _ = spine("mem", "--task", t, "--since", "5", "--full")
    add("判2 since=游标 → 空增量", rc2 == 0 and not ((r2 or {}).get("items") or []),
        "items=%s" % str((r2 or {}).get("items"))[:120])


# ---------------------------------------------------------------- 判 3 换页
def case_page():
    t = fresh("m3")
    for i in range(1, 251):
        T.mem_write(t, "k%03d" % i, {"i": i})
    lines = scratch_lines(t)
    rows = rows_of(t)
    roll = [x for x in rows if x.get("kind") == "rollup"]
    arch = T.scratch_archive_path(t, 1)
    n_arch = 0
    if os.path.exists(arch):
        with open(arch, "rb") as f:
            n_arch = len([x for x in zlib.decompress(f.read()).decode("utf-8").split("\n") if x.strip()])
    add("判3 换页后 scratch.jsonl ≤ 201 行", len(lines) <= 201, "lines=%d" % len(lines))
    add("判3 恰 1 行 kind:rollup", len(roll) == 1, "rollup=%d kinds=%s"
        % (len(roll), sorted({x.get("kind") for x in rows})))
    add("判3 rollup.value.n == 150",
        bool(roll) and int(((roll[0].get("value") or {}).get("n") or 0)) == 150,
        (roll[0].get("value") if roll else {}).get("n"))
    add("判3 scratch-1.jsonl.z 解压出 150 行", n_arch == 150, "arch_lines=%d path=%s" % (n_arch, arch))
    rc, r, _, _ = spine("mem", "--task", t, "--cursor")
    add("判3 游标连续（=250）", int((r or {}).get("cursor") or 0) == 250, "cursor=%s" % (r or {}).get("cursor"))


# ---------------------------------------------------------------- 判 4 越界拒写
def case_refuse():
    t = fresh("m4")
    T.mem_write(t, "正常观测", {"note": "没问题"})
    before = len(scratch_lines(t))
    rc1, r1, out1, _ = spine("mem", "--task", t, "--write", "--key", "next_step", "--value", "点保存")
    add("判4 key=next_step → 退出码 2 + refused:judgement_not_allowed",
        rc1 == 2 and isinstance(r1, dict) and r1.get("refused") == "judgement_not_allowed",
        "rc=%s %s" % (rc1, out1[-200:]))
    rc2, r2, out2, _ = spine("mem", "--task", t, "--write", "--key", "笔记",
                             "--value", "下一步 should 点保存")
    add("判4 value 命中判断词同样拒", rc2 == 2 and (r2 or {}).get("refused") == "judgement_not_allowed",
        "rc=%s %s" % (rc2, out2[-200:]))
    rc3, _, out3, _ = spine("mem", "--task", t, "--write", "--key", "策略", "--value", "x")
    add("判4 key 含中文判断词同样拒", rc3 == 2, "rc=%s %s" % (rc3, out3[-160:]))
    # fix-3 m2（spec.md:11 字面口径）：value 去空白后**整串**是裸判词 → 拒；
    # 包含式观测（点击成功/保存失败）是动作回执与窗口文本，必须放行。
    rc4, r4, out4, _ = spine("mem", "--task", t, "--write", "--key", "回执", "--value", "成功")
    add("判4 value 整串=「成功」→ 退出码 2 + refused:judgement_not_allowed",
        rc4 == 2 and (r4 or {}).get("refused") == "judgement_not_allowed", "rc=%s %s" % (rc4, out4[-200:]))
    rc5, r5, out5, _ = spine("mem", "--task", t, "--write", "--key", "回执", "--value", " 失败 ")
    add("判4 value 整串=「 失败 」（两侧空白）同样拒",
        rc5 == 2 and (r5 or {}).get("refused") == "judgement_not_allowed", "rc=%s %s" % (rc5, out5[-200:]))
    add("判4 拒写（含裸判词两条）后行数不变", len(scratch_lines(t)) == before,
        "%d → %d" % (before, len(scratch_lines(t))))
    rc6, r6, out6, _ = spine("mem", "--task", t, "--write", "--key", "回执", "--value", "点击成功")
    add("判4 value=「点击成功」（包含式观测）放行", rc6 == 0 and (r6 or {}).get("ok") is True,
        "rc=%s %s" % (rc6, out6[-160:]))
    rc7, r7, out7, _ = spine("mem", "--task", t, "--write", "--key", "回执", "--value", "保存失败")
    add("判4 value=「保存失败」（包含式观测）放行", rc7 == 0 and (r7 or {}).get("ok") is True,
        "rc=%s %s" % (rc7, out7[-160:]))
    add("判4 两条包含式观测确实落盘（行数 +2）", len(scratch_lines(t)) == before + 2,
        "%d → %d" % (before, len(scratch_lines(t))))


# ---------------------------------------------------------------- 判 5 断点续存
CHILD_SRC = r'''
import sys, time
sys.path.insert(0, r"__HERE__")
import 任务 as T
tid = sys.argv[1]
for i in range(1, 11):
    T.mem_write(tid, "步%d" % i, {"i": i, "note": "观测"}, src="verb")
    time.sleep(0.20)
'''.replace("__HERE__", HERE)


def case_durable():
    """判 5：写到第 5 行时 kill 写者 → 只剩完整行（无半行）；服务重启后前 5 步仍读得到。

    fix-3 m1：不再锁「恰好 5 行」。从「第 5 行落盘」到「kill 生效」只有子进程第 6 行的 0.20s
    间隔可用，机器负载高时第 6 行会先落盘——那是量法的时序特性，不是丢数据。改锁三件事：
      · 5 <= len(lines) <= 6（kill 至多多放进一行，判据原文只要求「能读到前 5 行」）；
      · 观测期行数单调不减（追加流，任何回退都是真丢行）；
      · 重启后前 5 条 key 全在。
    """
    t = fresh("m5", steps=[{"do": "status", "note": "步%d" % i} for i in range(1, 11)])
    tmpdir = mk_tmpdir("m5")
    child = os.path.join(tmpdir, "mem_child.py")
    with open(child, "w", encoding="utf-8") as f:
        f.write(CHILD_SRC)
    killed_at, samples = 0, []
    try:
        p = subprocess.Popen([PY, child, t], cwd=BASE, env=ENV,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < 40:
            killed_at = len(scratch_lines(t))
            samples.append(killed_at)
            if killed_at >= 5:
                break
            time.sleep(0.05)
        time.sleep(0.05)
        p.kill()
        p.wait(timeout=15)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    lines = scratch_lines(t)
    samples.append(len(lines))
    rows = rows_of(t)
    bad = [x for x in rows if "_bad" in x]
    dips = [(i, samples[i], samples[i + 1]) for i in range(len(samples) - 1) if samples[i + 1] < samples[i]]
    add("判5 观测量法：行数随时间单调不减（追加流无回退）", not dips,
        "samples=%d dips=%s 首/末=%s" % (len(samples), dips[:3], [samples[0], samples[-1]]))
    add("判5 写到第 5 行时 kill → 文件里只剩完整行（无半行，5~6 行）",
        5 <= len(lines) <= 6 and not bad, "killed_at=%d lines=%d bad=%s"
        % (killed_at, len(lines), bad[:2]))
    add("判5 kill 后没留下 scratch 锁", not os.path.exists(os.path.join(T.task_dir(t), ".scratch.lock")),
        T.task_dir(t))
    # 服务重启后仍可读（判据原文：重启服务后前 5 步观测仍可读）
    if NO_RESTART:
        ok, info = False, {"why": "--no-restart 下不重启，判 5 的重启段无法验证"}
    else:
        ok, info = restart_service()
    if not ok:
        add("判5 服务重启成功（重启前后各记一次 /health）", False, json.dumps(info, ensure_ascii=False)[:400])
        add("判5 重启后仍读得到前 5 条", False, "重启失败，无从验证")
        return
    add("判5 服务重启成功（重启前后各记一次 /health）", True, json.dumps(info, ensure_ascii=False)[:400])
    rc, r, out, err = spine("mem", "--task", t, "--full")
    items = (r or {}).get("items") or []
    got = set(str((x or {}).get("key") or "") for x in items)
    need = set("步%d" % i for i in range(1, 6))
    add("判5 重启后仍读得到前 5 条（5~6 条，前 5 条 key 全在）",
        rc == 0 and 5 <= len(items) <= 6 and need <= got and (r or {}).get("source") == "service",
        "rc=%s n=%s miss=%s source=%s %s"
        % (rc, len(items), sorted(need - got), (r or {}).get("source"), err[:120]))


# ---------------------------------------------------------------- 判 6 内存
def case_mem():
    """判 6（review-2 C1 重写）：只锁与机器负载无关的不变量，RSS/private 只写日志。

    RSS 与 privateWorkingSet 在 Windows 会被裁工作集（review-2 实测 -20.81% / -1.28%），
    两者都是环境量，三次跑能出三种结果；判 6 的对外结论是「判不出真增长，缺稳定的内存量法」。
    硬不变量：wrote=2000 / 重试 0 / 放弃 0；10 任务各 200 条不换页；
    增量读（since < 总数）字节 ≤ 全文件 5%；默认读响应 < 2KB。
    """
    # 判 6 要求「重试 0」，所以先打预热带确认服务已落定（判 5 刚重启过，prewarm 可能还没完）。
    warm_t = tid("m6-warm")
    warm_ok, warm_tries = False, 0
    for warm_tries in range(1, 31):
        code, _w = http_post("/mem", {"task": warm_t, "key": "预热%d" % warm_tries,
                                      "value": {"i": warm_tries}, "kind": "obs", "src": "human"})
        if code == 200:
            warm_ok = True
            break
        time.sleep(0.5)
    add("判6 写前服务就绪（预热带拿到 200，判 6 的 2000 次写才可能「重试 0」）",
        warm_ok, "tries=%d" % warm_tries)
    time.sleep(1.0)

    base = metric("spine_core_rss_bytes")
    base_priv = metric("spine_core_private_bytes")
    tids = []
    for i in range(10):
        tids.append(fresh("m6-%02d" % i))
    payload = {"note": "观测值" * 8, "n": 0}
    wrote, retried, gave_up = 0, 0, []
    for t in tids:
        for i in range(200):
            payload["n"] = i
            body = {"task": t, "key": "n%d" % i, "value": payload, "kind": "obs", "src": "human"}
            code, r = http_post("/mem", body)
            if code == 200:
                wrote += 1
            else:
                gave_up.append({"task": t, "i": i, "code": code, "resp": str(r)[:120]})
    after = metric("spine_core_rss_bytes")
    after_priv = metric("spine_core_private_bytes")
    growth = ((after - base) / float(base) * 100.0) if base > 0 else -1
    priv_growth = ((after_priv - base_priv) / float(base_priv) * 100.0) if base_priv > 0 else -1

    add("判6 2000 条都真的写进去了（经服务：wrote=2000 / 重试 0 / 放弃 0）",
        wrote == 2000 and retried == 0 and not gave_up,
        "wrote=%d 重试=%d 放弃=%s" % (wrote, retried, str(gave_up[:3])[:300]))

    # 归档页从目录文件面数（公开面），不查私有函数。
    lens = [len(scratch_lines(t)) for t in tids]
    archs = [len(arch_names(t)) for t in tids]
    add("判6 10 个任务各 200 行、未触发换页",
        len(lens) == 10 and all(x == 200 for x in lens) and not any(archs),
        "lens=%s arch=%s" % (lens[:12], archs[:12]))

    # 增量读：since=198 < 200 → matched=2，响应体必须远小于全文件（占比 ≤5%）。
    # 口径说明：这里**不带 full**——带 full 会把当前 keys 视图（200 个键 ≈20KB）一并回，那是「当前状态」
    # 不是历史，会把占比抬到 70%；增量读要证明的是「不把整份历史读出来」，所以走摘要+游标这条路，
    # 再用下一条 full=1 做对照（全量确实更大、items 确实是 200 条）。
    inc_bytes, file_bytes, reads, matched = 0, 0, 0, 0
    for t in tids[:3]:
        try:
            file_bytes += os.path.getsize(T.scratch_path(t))
        except OSError:
            pass
        code, n, body = http_get_len("/mem?task=%s&since=198" % t)
        inc_bytes += n
        matched += int((body or {}).get("matched") or 0)
        reads += 1
    ratio = (inc_bytes / float(file_bytes) * 100.0) if file_bytes else -1
    add("判6 增量读（since=198 < 总数）只匹配 2 条/任务、响应字节 ≤ 全文件 5%",
        reads == 3 and matched == 6 and file_bytes > 0 and inc_bytes > 0
        and inc_bytes <= file_bytes * 0.05,
        "reads=%d matched=%d inc_bytes=%d file_bytes=%d 占比=%.2f%%"
        % (reads, matched, inc_bytes, file_bytes, ratio))

    code_f, n_full, body_full = http_get_len("/mem?task=%s&full=1" % tids[0])
    add("判6 对照：full=1 全量比增量大且 items=200（增量不是把全量当增量）",
        code_f == 200 and n_full > inc_bytes and len(body_full.get("items") or []) == 200,
        "full_bytes=%d 增量3任务合计=%d items=%d"
        % (n_full, inc_bytes, len(body_full.get("items") or [])))

    code, n, body = http_get_len("/mem?task=%s" % tids[0])
    add("判6 默认读响应 <2KB（摘要口径，不是 MB 级）",
        code == 200 and 0 < n < 2048, "code=%s bytes=%d" % (code, n))

    # 环境量只留日志：这一行恒 PASS，读数进 detail，方便后续排查时看趋势。
    add("判6 内存读数（日志，不作判据：Windows 会裁工作集）", True,
        "rss_base=%d rss_after=%d growth=%.2f%% private_base=%d private_after=%d priv_growth=%.2f%%"
        % (base, after, growth, base_priv, after_priv, priv_growth))


# ---------------------------------------------------------------- 判 7 不污染状态机
def case_no_pollute():
    """判 7（review-2 m1）：task.json 不动；ps 半边走**不折叠**视图 GET /ps?all=1。

    spine ps --receipt 会被 脊髓统.py:6395 _CAP_KEEP 折成 8 行历史 done 任务，新造的待跑任务不在其中，
    拿它比是空对空；/ps?all=1 走 任务.ps_rows(all_=True) 不过滤 pending，按 task_id 能定位到真行。
    """
    t = fresh("m7", steps=[{"do": "status", "note": "步%d" % i} for i in range(1, 4)])
    p = T.task_path(t)
    st0 = os.stat(p)
    b0 = open(p, "rb").read()
    code0, ps0 = http_get("/ps?all=1")
    row0 = [x for x in ((ps0 or {}).get("rows") or []) if x.get("task_id") == t]
    for i in range(3):
        spine("mem", "--task", t, "--write", "--key", "观测%d" % i, "--value", json.dumps({"i": i}))
    st1 = os.stat(p)
    b1 = open(p, "rb").read()
    code1, ps1 = http_get("/ps?all=1")
    row1 = [x for x in ((ps1 or {}).get("rows") or []) if x.get("task_id") == t]
    add("判7 task.json 字节不变（含 status/version）", b0 == b1,
        "status0=%s status1=%s" % (json.loads(b0.decode("utf-8")).get("status"),
                                   json.loads(b1.decode("utf-8")).get("status")))
    add("判7 task.json mtime 不变（scratch 写入完全没碰它）", int(st0.st_mtime_ns) == int(st1.st_mtime_ns),
        "%s → %s" % (st0.st_mtime_ns, st1.st_mtime_ns))
    # 先证明这条任务真的在视图里（能捕获「新任务没出现在列表里」这类真错），再比前后一致。
    add("判7 /ps?all=1 里能找到这条任务（不折叠视图，不是空对空）",
        code0 == 200 and code1 == 200 and len(row0) == 1 and len(row1) == 1,
        "code=%s/%s n0=%d n1=%d sample=%s"
        % (code0, code1, len(row0), len(row1), str(row0)[:200]))
    add("判7 写入前后同一任务的行完全一致（状态/步数/pid 没被写脏）",
        bool(row0) and row0 == row1, "rows0=%s rows1=%s" % (str(row0)[:200], str(row1)[:200]))
    add("判7 scratch 确实写进去了（不是空转）", len(scratch_lines(t)) == 3, len(scratch_lines(t)))


# ---------------------------------------------------------------- 换页后 key 合并
def case_rollup_merge():
    """判3 补充：换页后旧 key 仍可查，同 key 新值覆盖旧值。"""
    t = fresh("b1")
    T.mem_write(t, "同一扇窗", {"title": "旧标题"})
    T.mem_write(t, "只在页前", {"title": "旧值"})
    for i in range(1, 249):                       # 凑到 250 条 → 触发一次换页
        T.mem_write(t, "噪声%03d" % i, {"i": i})
    T.mem_write(t, "同一扇窗", {"title": "新标题"})
    # 读侧一律走服务 GET：CLI 的 --keys 超过 1500B 会被回执层折叠成 evidence 文件（不丢数据，但打印只剩提示），
    # 这里要验的是「merge 后的 keys 视图」这个不变量本身。
    code, s = http_get("/mem?task=%s&full=1&keys=1" % t)
    keys = (s or {}).get("keys") or {}
    add("判3 补充：换页前的 key 仍在 keys 里（rollup 可查）",
        code == 200 and (keys.get("只在页前") or {}).get("title") == "旧值",
        "code=%s n_keys=%d 只在页前=%s" % (code, len(keys), keys.get("只在页前")))
    add("判3 补充：换页后同 key 新值覆盖旧值（新旧能合并）",
        (keys.get("同一扇窗") or {}).get("title") == "新标题", keys.get("同一扇窗"))
    # CLI 路同样要能读（小任务，回执不会被折叠）：证明 --keys 这条路没坏
    small = fresh("b1b")
    T.mem_write(small, "窗口", {"title": "记事本"})
    T.mem_write(small, "窗口", {"title": "记事本-改"})
    rc, r, out, _ = spine("mem", "--task", small, "--keys")
    lkeys = (r or {}).get("keys") or {}
    add("判3 补充：CLI --keys 在小任务上给出合并后的最新值",
        rc == 0 and (lkeys.get("窗口") or {}).get("title") == "记事本-改", "rc=%s %s" % (rc, out[-200:]))


# ---------------------------------------------------------------- 1MB 上限（自然触达）
def case_full():
    """判3 补充（review-2 m2）：单任务 1MB 上限自然触达，不调私有常数 SCRATCH_CAP_BYTES。

    用 32KB 不可压缩 value（base64 随机）连写，一直写到 ScratchRefused("scratch_full")；
    只验闸门真的在、且拒写不静默丢数据。spec 边界「单任务 ≤1MB」是产品口径，不是测试口径。
    """
    t = fresh("b2")
    T.mem_write(t, "a", {"i": 1})
    before = len(scratch_lines(t))
    import base64
    pad = base64.b64encode(os.urandom(24 * 1024)).decode("ascii")   # 32KB，zlib 压不动
    hit, wrote = None, 0
    for i in range(400):
        try:
            T.mem_write(t, "big%d" % i, {"pad": pad})
            wrote += 1
        except T.ScratchRefused as e:
            hit = getattr(e, "reason", "")
            break
    add("判3 补充：自然触达 1MB 上限时拒写 scratch_full", hit == "scratch_full",
        "wrote=%d reason=%r pages=%d" % (wrote, hit, len(arch_names(t))))
    add("判3 补充：scratch_full 不静默丢数据（行数只增不减）", len(scratch_lines(t)) >= before,
        "%d → %d" % (before, len(scratch_lines(t))))


# ================================================================ fix-1 追加（按 fix-2 口径改名对齐 spec）
def case_pages():
    """判3 补充：每页整 150 行、每页一个独立归档、页号可追；顺手量 records/keys_n。"""
    t = fresh("pages")
    for i in range(1, 501):
        T.mem_write(t, "k%03d" % i, {"i": i})
    rows = rows_of(t)
    roll = [x for x in rows if x.get("kind") == "rollup"]
    obs_live = [x for x in rows if x.get("kind") != "rollup"]
    pv = (roll[0].get("value") or {}) if roll else {}
    names = arch_names(t)
    arch_lines = []
    for name in names:
        p = os.path.join(T.task_dir(t), name)
        with open(p, "rb") as f:
            arch_lines.append(len([x for x in zlib.decompress(f.read()).decode("utf-8").split("\n") if x.strip()]))
    add("判3 补充：每页都整 150 行（行数触发不碎页）",
        bool(arch_lines) and all(n == 150 for n in arch_lines), "arch_lines=%s" % (arch_lines,))
    add("判3 补充：rollup.value.n == 150（只数本页观测行）", int(pv.get("n") or 0) == 150, pv.get("n"))
    add("判3 补充：每页一个独立归档且页号递增",
        names == ["scratch-%d.jsonl.z" % i for i in range(1, len(names) + 1)], names)
    add("判3 补充：页号写进 rollup.value.page（=归档页数）",
        bool(names) and int(pv.get("page") or 0) == len(names),
        "page=%s pages=%d" % (pv.get("page"), len(names)))
    add("判3 补充：rollup 记录已归档条数（=150×页数）",
        int(pv.get("archived_rows") or 0) == 150 * len(names),
        "archived_rows=%s pages=%d" % (pv.get("archived_rows"), len(names)))
    add("判3 补充：live 观测行不超 200、文件 ≤ 201 行",
        len(obs_live) <= 200 and len(scratch_lines(t)) <= 201,
        "lines=%d obs_live=%d" % (len(scratch_lines(t)), len(obs_live)))
    st = T.mem_stats(t)
    add("判3 补充：stats 能直接回答「多少条」（records=500）", int(st.get("records") or 0) == 500,
        st.get("records"))
    add("判3 补充：stats 能直接回答「多少键」（keys_n=500）", int(st.get("keys_n") or 0) == 500,
        st.get("keys_n"))
    add("判3 补充：lines 与 records 口径分得清（records = lines + archived_rows）",
        int(st.get("lines") or 0) + int(st.get("archived_rows") or 0) == int(st.get("records") or 0)
        and int(st.get("lines") or 0) == len(obs_live),
        "lines=%s archived=%s records=%s" % (st.get("lines"), st.get("archived_rows"), st.get("records")))
    code, n, body = http_get_len("/mem?task=%s&stats=1" % t)
    add("判3 补充：服务 /mem?stats=1 与本地 stats 同口径",
        code == 200 and int(body.get("records") or 0) == 500 and int(body.get("keys_n") or 0) == 500,
        "code=%s bytes=%d records=%s keys_n=%s" % (code, n, body.get("records"), body.get("keys_n")))


def case_big_value():
    """判3 补充（review-2 C3）：单条 30KB 大 value 连写 → 字节触发允许碎页、能一直写下去。

    旧行为：`need and len(fresh) > 150` 把字节触发也挡在「必须整页」后面，第 34 条就 scratch_full
    且一次都没换页；回执 why 还谎称「换页后仍超上限」。
    """
    t = fresh("big")
    pad = "观" * 10000                      # ~30KB UTF-8，可压缩
    wrote, err = 0, ""
    for i in range(60):
        try:
            T.mem_write(t, "big%03d" % i, {"pad": pad})
            wrote += 1
        except T.ScratchRefused as e:
            err = "%s::%s" % (getattr(e, "reason", ""), getattr(e, "why", ""))
            break
    rows = rows_of(t)
    roll = [x for x in rows if x.get("kind") == "rollup"]
    names = arch_names(t)
    pv = (roll[0].get("value") or {}) if roll else {}
    add("判3 补充：30KB 单行连写 60 条不撞 scratch_full（旧行为第 34 条就拒）",
        wrote == 60 and not err, "wrote=%d err=%s" % (wrote, err))
    add("判3 补充：字节触发允许碎页（归档页存在、rollup.n=真实行数<150、page 递增）",
        len(names) >= 2 and 1 <= int(pv.get("n") or 0) < 150 and int(pv.get("page") or 0) == len(names),
        "pages=%d rollup_n=%s page=%s" % (len(names), pv.get("n"), pv.get("page")))
    code, s = http_get("/mem?task=%s&keys=1" % t)
    keys = (s or {}).get("keys") or {}
    add("判3 补充：碎页后最早的 key 仍能查到（归档页没丢）",
        code == 200 and (keys.get("big000") or {}).get("pad") == pad,
        "code=%s keys_n=%d" % (code, len(keys)))


def case_summary():
    """判1 补充：默认只给摘要 + 新游标，items 为空；全量必须显式 full=1。"""
    t = fresh("sum")
    for i in range(30):
        T.mem_write(t, "k%02d" % i, {"i": i, "pad": "x" * 40})
    code, n, body = http_get_len("/mem?task=%s" % t)
    add("判1 补充：默认响应 items 为空", code == 200 and not (body.get("items") or []),
        "code=%s items=%s" % (code, str(body.get("items"))[:80]))
    add("判1 补充：默认响应带 total/keys_n/cursor 摘要",
        int(body.get("total") or 0) == 30 and int(body.get("keys_n") or 0) == 30
        and int(body.get("cursor") or 0) == 30,
        "total=%s keys_n=%s cursor=%s" % (body.get("total"), body.get("keys_n"), body.get("cursor")))
    add("判1 补充：默认响应体 < 8KB（不再是 MB 级）", 0 < n < 8192, "bytes=%d" % n)
    code2, n2, body2 = http_get_len("/mem?task=%s&full=1" % t)
    add("判1 补充：显式 full=1 才给全量（30 条）",
        code2 == 200 and len(body2.get("items") or []) == 30,
        "code=%s n=%d bytes=%d" % (code2, len(body2.get("items") or []), n2))


def case_keys_fold():
    """判1 补充：keys 视图超 1.5KB 时回执折叠，不许把整份历史打到 stdout。"""
    t = fresh("keys")
    for i in range(80):
        T.mem_write(t, "窗口%02d" % i, {"title": "记事本-%02d" % i, "hwnd": 1000 + i, "pad": "y" * 60})
    rc, r, out, _ = spine("mem", "--task", t, "--keys")
    add("判1 补充：--keys 回执不大（< 3000 字节）", rc == 0 and len(out) < 3000, "rc=%s len=%d" % (rc, len(out)))
    add("判1 补充：折叠后仍说清多少键（keys_n=80）", int((r or {}).get("keys_n") or 0) == 80,
        (r or {}).get("keys_n"))
    add("判1 补充：折叠给出 head 或全量提示",
        ("keys_head" in (r or {})) or ("keys_omitted" in (r or {})) or ("full_hint" in (r or {})),
        sorted((r or {}).keys())[:12])
    code, n, body = http_get_len("/mem?task=%s&full=1&keys=1" % t)
    add("判1 补充：数据没丢（full=1&keys=1 拿得到 80 个键）",
        code == 200 and len((body.get("keys") or {})) == 80,
        "code=%s n_keys=%d bytes=%d" % (code, len(body.get("keys") or {}), n))


def case_src():
    """判4 补充（review-2 m5）：src 只收 verb|human；大小写与首尾空白变体先规范化再校验。

    规范化（strip+lower）必须同时出现在三处：代码、回执契约（交接\\脊髓-回执schema-v1.json 的
    fields.src.desc）、这里的三条断言——只留在代码里就等于没约定。
    """
    t = fresh("src")
    code, r = http_post("/mem", {"task": t, "key": "服务默认", "value": {"i": 1}})
    add("判4 补充：服务默认 src 落在 verb|human（不是 service）",
        code == 200 and (r or {}).get("src") in ("verb", "human"),
        "code=%s src=%r" % (code, (r or {}).get("src")))
    before = len(scratch_lines(t))
    code2, r2 = http_post("/mem", {"task": t, "key": "非法源", "value": {"i": 2}, "src": "service"})
    add("判4 补充：src=service 拒写（409 + refused:src_invalid）",
        code2 == 409 and (r2 or {}).get("refused") == "src_invalid", "code=%s %s" % (code2, str(r2)[:200]))
    add("判4 补充：非法 src 不落盘", len(scratch_lines(t)) == before,
        "%d → %d" % (before, len(scratch_lines(t))))
    try:
        T.mem_write(t, "本地非法", {"i": 3}, src="service")
        hit = None
    except T.ScratchRefused as e:
        hit = getattr(e, "reason", "")
    add("判4 补充：本地 mem_write(src=service) 同样拒", hit == "src_invalid", "reason=%r" % (hit,))
    rc, r3, _, _ = spine("mem", "--task", t, "--write", "--key", "命令侧", "--value", json.dumps({"i": 4}))
    add("判4 补充：命令侧落 src=verb", rc == 0 and (r3 or {}).get("src") == "verb",
        "rc=%s src=%r" % (rc, (r3 or {}).get("src")))

    # m5：大小写 / 首尾空白变体 → 规范化成 verb|human，不是 409
    variants = [("VERB", "verb"), ("Human", "human"), ("  human  ", "human"), (" Verb ", "verb")]
    var_ok, var_bad = 0, []
    for raw, want in variants:
        code, r = http_post("/mem", {"task": t, "key": "变体-%s" % want,
                                     "value": {"raw": raw}, "src": raw})
        got = (r or {}).get("src")
        if code == 200 and got == want:
            var_ok += 1
        else:
            var_bad.append({"raw": raw, "code": code, "src": got})
    add("判4 补充：src 变体 VERB/Human/含空白 4 例全部规范化为小写并接受（409 者列明）",
        var_ok == len(variants), "ok=%d bad=%s" % (var_ok, str(var_bad)[:300]))
    # 落盘那几行的 src 也必须已经是小写（规范化发生在写入前，不是回执层美化）
    stored = [x.get("src") for x in rows_of(t) if str(x.get("key") or "").startswith("变体-")]
    add("判4 补充：落盘行的 src 已规范化（scratch 里不存在 VERB/Human 原样值）",
        bool(stored) and all(s in ("verb", "human") for s in stored), str(stored)[:200])
    # 契约：schema.fields.src.desc 必须写明这条，否则「规范化」只是代码里的私事
    schema_path = os.path.join(BASE, "交接", "脊髓-回执schema-v1.json")
    try:
        with open(schema_path, encoding="utf-8") as f:
            schema = json.load(f)
        desc = str(((schema.get("fields") or {}).get("src") or {}).get("desc") or "")
        enum = ((schema.get("fields") or {}).get("src") or {}).get("enum") or []
    except Exception as e:
        desc, enum = "", []
        add("判4 补充：能读到回执契约 schema", False, repr(e)[:200])
    add("判4 补充：契约 fields.src 有 enum [verb,human]", [str(x) for x in enum] == ["verb", "human"], enum)
    add("判4 补充：契约 desc 写明大小写/空白规范化与 src_invalid 拒写",
        ("大小写" in desc) and ("空白" in desc) and ("src_invalid" in desc), desc[:300])


def case_contract():
    """回执形状（review-2 m4：不占判据编号——spec 判 8 是「回归新增失败 0」，不是回执形状）。"""
    t = fresh("contract")
    rc, r, out, _ = spine("mem", "--task", t, "--write", "--key", "窗口", "--value",
                          json.dumps({"title": "记事本"}, ensure_ascii=False))
    txt = json.dumps(r or {}, ensure_ascii=False)
    add("回执形状：成功回执带事实字段（scratch_contract/lines/cursor）",
        rc == 0 and (r or {}).get("scratch_contract") == "spine-scratch/1"
        and "lines" in (r or {}) and "cursor" in (r or {}),
        "rc=%s %s" % (rc, sorted((r or {}).keys())[:14]))
    add("回执形状：成功回执不带命令式文本（禁止/自行编造/不许）",
        not any(w in txt for w in ("禁止", "自行编造", "不许")), txt[:300])
    add("回执形状：contract 只是 CLI 契约身份（spine-receipt/1），不是任务层覆盖",
        (r or {}).get("contract") == "spine-receipt/1", (r or {}).get("contract"))
    rc2, r2, out2, _ = spine("mem", "--task", t, "--write", "--key", "next_step", "--value", "点保存")
    add("回执形状：拒写才带 refused 判词", rc2 == 2 and (r2 or {}).get("refused") == "judgement_not_allowed",
        "rc=%s %s" % (rc2, str(r2)[:200]))


CONC_SRC = r'''# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r"__HERE__")
import 任务 as T

tid, base, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
for i in range(n):
    T.mem_write(tid, "c%d-%03d" % (base, i), {"i": i})
'''.replace("__HERE__", HERE)


def case_concurrent():
    """判3 补充（review-2 m2 取代 os.replace monkeypatch）：4 进程并发写同一任务仍全部成功。

    旧写法把 os.replace 换成连挂两次来验重试，锁的是实现细节（Python 在 Windows 上也造不出
    「目标被 deny-share 占用」——open 默认允许替换），而且断言 SCRATCH_REPLACE_TRIES 这种私有常数。
    这里改锁**可观测结果**：并发 + 换页竞争下没有写失败、没有半行、归档页每页 150 行、页号连续。
    os.replace 的重试次数不可观测，故不再断言（转日志说明）。
    """
    t = fresh("conc")
    tmpdir = mk_tmpdir("conc")
    child = os.path.join(tmpdir, "mem_conc.py")
    with open(child, "w", encoding="utf-8") as f:
        f.write(CONC_SRC)
    procs, errs = [], []
    try:
        for b in range(4):
            procs.append(subprocess.Popen([PY, child, t, str(b), "80"], cwd=HERE, env=ENV,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                          text=True, encoding="utf-8", errors="replace"))
        for pr in procs:
            o, e = pr.communicate(timeout=180)
            if pr.returncode != 0:
                errs.append("rc=%s %s" % (pr.returncode, (e or o or "")[-200:]))
    finally:
        for pr in procs:
            if pr.poll() is None:
                pr.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)
    rows = rows_of(t)
    bad = [x for x in rows if "_bad" in x]
    names = arch_names(t)
    arch_lines = []
    for name in names:
        with open(os.path.join(T.task_dir(t), name), "rb") as f:
            arch_lines.append(len([x for x in zlib.decompress(f.read()).decode("utf-8").split("\n") if x.strip()]))
    live = [x for x in rows if x.get("kind") != "rollup"]
    add("判3 补充：4 进程并发写 320 条全部成功（无异常退出）", not errs, str(errs)[:300])
    add("判3 补充：并发下无半行/坏行", not bad and len(rows) > 0,
        "rows=%d bad=%s" % (len(rows), str(bad)[:120]))
    add("判3 补充：并发下归档仍整页 150、页号连续、live 不超 200",
        len(arch_lines) >= 1 and all(n == 150 for n in arch_lines)
        and names == ["scratch-%d.jsonl.z" % i for i in range(1, len(names) + 1)]
        and 0 < len(live) <= 200,
        "arch_lines=%s live=%d names=%s" % (arch_lines, len(live), names))
    add("判3 补充：os.replace 重试在真实场景下不可观测（日志，不作判据）", True,
        "并发写已覆盖「文件被占用仍成功」这个可观测结果；WinError 5 计数属锁实现私有量")


def case_judge():
    """判4 补充（review-2 C2）：整词相等命中——误杀 0 / 漏放 0。

    必拒 8 例（驼峰/下划线/CJK）；必放 5 例（planet 三例是 review-2 的误杀反例）。
    """
    t = fresh("judge")
    ref = [("nextStep", "点保存"), ("planB", "先做 B"), ("plan_id", 3), ("shouldDo", "继续"),
           ("策略_x", "选 A"), (None, "下一步"), (None, "成功判定：保存成功"), (None, "失败判定"),
           (None, "recommended 第二个按钮"), (None, "该走哪条路还没定"),
           (None, {"verdict": "ok"}), (None, "decide 一下"), (None, "接着点保存试试"),
           (None, "成功"), (None, " 失败 "), (None, "成功判定")]
    missed = []
    for idx, (key, val) in enumerate(ref):
        try:
            T.mem_write(t, key if key else "观测%02d" % idx, val, src="verb")
            missed.append({"key": key, "value": val})
        except T.ScratchRefused as e:
            if getattr(e, "reason", "") != "judgement_not_allowed":
                missed.append({"key": key, "value": val, "reason": getattr(e, "reason", "")})
    add("判4 补充：16 例必拒判词全拦（含裸「成功」/「 失败 」/「成功判定」，漏放 %d 例）" % len(missed),
        not missed, str(missed)[:400])
    allow = [("rv2_url", {"url": "https://example.com/planet/index.html"}),
             ("rv2_text", "planet 页面标题"),
             ("rv2_cls", {"cls": "shoulder-button"}),
             ("动作回执", {"ok": True, "effect": "点击成功"}),
             ("窗口文本", "保存失败"),
             ("含前导空白", " 点击成功 ")]
    bad = []
    for key, val in allow:
        try:
            T.mem_write(t, key, val, src="verb")
        except T.ScratchRefused as e:
            bad.append({"key": key, "value": val, "reason": getattr(e, "reason", "")})
    add("判4 补充：6 例必须放（planet URL / planet 文本 / shoulder-button / 点击成功 / 保存失败 /"
        " 带空白「 点击成功 」）（误杀 %d 例）" % len(bad), not bad, str(bad)[:400])
    # 两侧一起看：既不许漏放 16 例，也不许误杀 6 例——「误杀 0 / 漏放 0」是一条联合断言。
    add("判4 补充：误杀 0 且漏放 0（联合）", not missed and not bad,
        "漏放=%s 误杀=%s" % (str(missed)[:200], str(bad)[:200]))
    # fix-3 m2：服务面（HTTP）也要 409，不能只在进程内 mem_write 里拒
    code_r, resp_r = http_post("/mem", {"task": t, "key": "回执", "value": "成功", "kind": "obs", "src": "verb"})
    add("判4 补充：HTTP POST /mem value=「成功」→ 409 + refused:judgement_not_allowed",
        code_r == 409 and (resp_r or {}).get("refused") == "judgement_not_allowed",
        "code=%s %s" % (code_r, json.dumps(resp_r, ensure_ascii=False)[:220]))
    code_a, resp_a = http_post("/mem", {"task": t, "key": "回执", "value": "点击成功", "kind": "obs", "src": "verb"})
    add("判4 补充：HTTP POST /mem value=「点击成功」→ 200 落盘",
        code_a == 200 and (resp_a or {}).get("ok") is True,
        "code=%s %s" % (code_a, json.dumps(resp_a, ensure_ascii=False)[:220]))
    # 前缀式匹配的旧实现在这里必然失败：planet/shoulder 是 review-2 抓到的两个真反例
    add("判4 补充：planet/shoulder 不再被 plan/should 前缀吃掉（C2 回归位）",
        not any(x.get("key") in ("rv2_url", "rv2_text", "rv2_cls") for x in bad),
        "存下 %d 条" % len([x for x in rows_of(t) if str(x.get("key") or "").startswith("rv2_")]))


# ---------------------------------------------------------------- main
def main():
    # 清掉一小时内不动的旧测试目录（只碰 testmem- 前缀）
    now = time.time()
    try:
        for name in os.listdir(T.TASK_ROOT):
            if not name.startswith("testmem-"):
                continue
            d = os.path.join(T.TASK_ROOT, name)
            try:
                if now - os.path.getmtime(d) > 3600:
                    import shutil
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
    except FileNotFoundError:
        pass

    ok, health = wait_health(10)
    add("前置：8811 /health 在线", ok, str(health)[:200])
    if not ok and not NO_RESTART:
        ok, info = restart_service()
        add("前置：服务掉线 → 用项目脚本拉起", ok, json.dumps(info, ensure_ascii=False)[:400])
    # health 活了不等于能写：上一轮 case_durable 重启服务后，/mem 还会有 9~19s 的 draining 窗口。
    ready, why = wait_ready()
    if not ready and not NO_RESTART:
        restart_service()
        ready, why = wait_ready()
    add("前置：服务写就绪（连续 2 次 /mem 200，挡 draining 窗口）", ready, why)

    # 判 5（断点续存）会 kill 写者并重启服务，放在判 6 之后：它前面的重启窗口会把判 6 的
    # 2000 次写打成 503 draining（reason=draining retry_after=19），那是序号错，不是存储错。
    for fn in (case_write_read, case_summary, case_keys_fold, case_cursor,
               case_page, case_pages, case_big_value, case_rollup_merge, case_full, case_concurrent,
               case_refuse, case_judge, case_src, case_mem, case_no_pollute,
               case_contract, case_durable):
        try:
            fn()
        except Exception as e:
            import traceback
            add(fn.__name__ + " 跑炸了", False, traceback.format_exc()[-500:])

    # 判 8（spec）= 回归.py 失败集合与改前相同、新增 0；回归跑 26 分钟且要独占服务端口，
    # 本脚本只登记口径，真正读数在 回归.py 与节点 temp/回归-*.txt。
    add("判8 不回归（口径登记：读数由 回归.py 差集承担，本脚本不覆盖）", True,
        "判8 = 回归失败集合新增 0；本脚本只跑功能面，回归读数见节点 temp/回归-fix2-*.txt 与 fix-2.md")

    # 收尾静默等就绪（不进读数）：case_durable 刚重启过服务，不等下一次连跑就会撞 draining。
    wait_ready()

    if not KEEP:
        import shutil
        for t in set(TIDS.values()):
            shutil.rmtree(T.task_dir(t), ignore_errors=True)

    total = len(ROWS)
    passed = sum(1 for r in ROWS if r["ok"])
    for r in ROWS:
        print(("PASS " if r["ok"] else "FAIL ") + r["name"] + "  |  " + r["detail"])
    bad = [r["name"] + " :: " + r["detail"][:200] for r in ROWS if not r["ok"]]
    print(json.dumps({"pass": passed, "total": total, "failed": bad}, ensure_ascii=False))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
