# -*- coding: utf-8 -*-
"""测试_元素库原子写.py —— 学习库写入口唯一性 + 并发不丢更新。

背景（2026-12-11 act-2）
------------------------
学习到的元素.json 原来有十几处各自 open→json.load→改→json.dump：手眼.py 六处，
加上 目标.py / 登记.py / 学文字元素.py / 学习弧.py / 元素反馈.py 五个模块裸写。
它们没有锁、不是原子写：任何一路非协作写者一落盘，就把别人刚写进去的条目整份盖掉
（复审实测：并发丢更新；元素库 110 条真实条目被一次裸写改成 CRLF 也是这条路）。

现在唯一写入口：手眼.py 的 _learned_write_atomic（临时文件 + fsync + os.replace），
统一由 _learned_update(fn) 在「线程内 RLock + 跨进程文件锁」里读→改→写。

判据
----
  [0] 配置闸门（m2）：等待上限默认 8.0s；SPINE_LEARNED_LOCK_WAIT_S 只认 (0, 300s] 内的有限数
       （inf / nan / 负数 / 0 / 非数字 / 1e6 一律回落默认 8.0s，并落一行 lock_wait_env 告警）
  [1] 双进程各 200 条 → 库 400 条一条不少
  [1b] 4 进程 ×200 条**文件屏障对齐**（全员就位再开写）、写者走**不重试**的 learned_update，
       连跑 5 轮 → 每轮 800/800（这是 C1 的验收主判据：重试读数不算数）
  [1c] 外部进程真攥着锁 3s：写方等待上限**收紧到 2s**（HOLD_WAIT_S）→ 必须在 2–3s 内返回
       lock_timeout、库 sha 不变、持有者的锁不被删
  [0b] 同一件事的**默认口径**：外部持锁 12s → 8–10s 内 lock_timeout。跑两条：(a) 不设 env
       （真默认 8s）、(b) env=inf（回落默认 8s，判据 3 的端到端证据）。两条并列：spec 判据 2 的
       「持锁 3s 必须失败」只在收紧窗口时字面成立
       （默认 8s 下持锁 3s 会等 2.7s 后写成功，那是设计如此，不是缺陷），见 fix-3.md 的口径说明
  [1d] m1 可判别：learn_element 的 created/existed 分得开；四个封装在锁超时时
       一律 ok=False + reason=lock_timeout（bump_score 带 score_gate=unknown），并与「已存在」区分
  [1e] m3：锁名被同名**目录**占住 → 立刻 write_failed（<1s），不空等轮询、不报 lock_timeout
  [2] 同进程双线程各 100 条 → 200 条（同 pid 不再被当陈旧锁删掉）
  [2b] 自证：同负载走无锁写 → 必须丢（证明 [2] 不是空转）
  [2c] 让位代价上界 + skip 不让位：单进程顺序 120 写（默认带让位）→ p95 / max 各有明确上界，
       超限即红；同时给让位函数打桩计数——40 次 skip（fn 返回 _LEARNED_SKIP）让位必须 0 次、
       真写必须每次 ≥1 次（round-4 m3：只测真写耗时的话，拆掉 `if wrote:` 套件仍会全绿）
  [3] 非协作写者（元素反馈.record 真实模块路径）与协作者并发 → attempts 与条目都不丢
  [3b] 面板写者（面板\服务.py 的 element_set 真实代码路径，读-改-写 disabled）与
       learned_update 并发各 200 次 → 协作条目 0 丢；面板 200 次翻转一次不少（奇偶判据）
  [3c] 面板护栏：模板不在库 → ok:false 且库 sha 不变；.bak 只在首次命中写前落一次
       （不置 _ELEM_BAK_DONE，覆盖「首次备份 + 只备份一次」的真实路径）
  [4] 静态扫描源码（**递归到所有子目录**，跳过 _/. /tmp/temp 开头的目录）：
       学习库只剩 手眼.py 的 _learned_write_atomic 一处写入口；报出扫了哪些目录、多少个写者
  [5] 自证：往副本的**子目录文件**里塞一个裸 dump → 扫描必须准确报出来（同时自证递归生效）
  [6] 变异：不加锁整份 dump（多进程）→ 必须丢更新
  [7] 不留 .lock
  [8] 真库 sha256 / mtime 全程未变（所有用例都在副本上跑）；生产告警日志**只认自己的痕迹**：
      从测试窗口起始 offset 起读追加行，其中 pid ∈ 本套件子进程集合（含本进程）的行数必须 0 ——
      别的进程正常写一行（如反射服务启动写 auth-auto）不再假红。归属**只按 pid**，不看 file 路径

2026-12-11（act-p17）：[4] 原来只 os.listdir(root) 扫顶层，面板\服务.py 在子目录里从来没被
扫到——面板 element_set 裸 json.dump 整份覆盖元素库就是这样漏掉的（回退到改动前版本实测：
3 次协作条目全丢，每次 0/200 落地）。
现在扫描递归、[5] 的注入点也挪进子目录；新增 [3b] 把面板写者拉到并发里正面压一次。

2026-12-11（act-2 复审 C1/C2）：[1]/[3]/[3b] 里子进程「每条写后 sleep 2~4ms」是把竞争摊平，
测的不是判据；已删。并发判据改由 [1b] 的**屏障对齐 + 不重试**承担（真并发、真零丢）；
[1c]/[1d]/[1e] 把复审只用手工脚本验过的三条（持锁超时、m1 可判别、m3 目录锁）搬进交付套件。

2026-12-11（act-2 复审 C2/m2/m4/m5，fix-2）：
  - 新增 [0b]：外部持锁 12s → 写方必须 8–10s 内 lock_timeout、库零写入、别人的锁不删。
    fix-3 起跑两条并列：(a) 不设 env（真默认 8s）、(b) env=inf（回落默认 8s，m3 的端到端证据）。
  - _load 容错：JSONDecodeError/UnicodeDecodeError 按 0 条处理（[6] 变异本来就会留下
    「两份 JSON 粘连」的预期坏库，老写法会把整个套件崩掉、[6][7][8] 全拿不到结论）。
  - 退出清理：副本目录用 atexit 删（成功/失败/中途异常都删），不再往 %TEMP% 堆 learned-act2-*。
  - 机读尾行：_done 末尾打一行行首无缩进的 {"pass","total","fail","fails"}，供 回归.py 解析；
    本套件已显式接进 回归.py 的 all_files。
  - SPINE_TEST_TMP_ROOT 可把副本根挪出 %TEMP%（指到工作区测试副本目录用）。

2026-12-11（act-2 复审 review-3 C1/m1/m2/m3/m4，fix-3）：
  - [8] 不再对生产告警日志下「整文件 sha+len」断言（别的进程写一行 `auth-auto` 就假红）。
    改为**只认自己的痕迹**：测试开跑时记下 `warn.jsonl` 的字节 offset，结束时只读 offset 之后
    的追加行，按 **pid** 归属（本套件拉起的子进程 pid 集合 / 本进程）计数，必须 0。
    同时把**所有**子进程的 `SPINE_WARN_FILE` 显式指到测试副本（`_child_env()`），不再靠继承。
    判据双向自证（round-4 m1）：同一归属函数喂两份快照——窗口后放本进程 pid 必须报 1/0；
    只放外来 pid（file 故意指副本）必须报 0/1。两向都进 fails。
  - [1c] 与 [0b] 并列：前者把等待上限收紧到 2s 验「超时语义」，后者用默认 8s + 持锁 12s 验上限。
    spec 判据 2 的「持锁 3s 必失败」只在收紧窗口时字面成立——默认 8s 下持锁 3s 会等 2.7s 后写成功
    （设计如此）。口径说明见 fix-3.md，本条不改判据目标。
  - 新增 [2c]：让位后的单写性能上界（p95 / max），防止 HANDOFF 被调大后「全绿但变慢」。
  - 手眼 `_learned_update` 的让位只在**真落盘**后付（skip 分支不再白睡 12–18ms，复审 m3）。

2026-12-11（act-2 复审 review-4 m1/m2/m3，fix-4）：
  - [8] 归属收成**只按 pid**（去掉「file 指向副本」这条宽口径），自证补第二个方向：
    窗口后只有外来 pid 的行 → mine 必须 0；两向都进 fails。
  - 手眼 `_learned_lock_wait_s` 加硬上限 300s：inf/nan/负数/0/非数字/超上限值一律回落默认 8.0s
    并落一行 `lock_wait_env` 告警（同值去重）；[0] 覆盖 1e6，[0b] 增加 env=1e6 的端到端一臂。
  - [2c] 给让位函数打桩计数：skip 40 次让位必须 0、真写 120 次让位必须每次 ≥1；
    拆掉 手眼.py 的 `if wrote:` → 本用例必红（双向自证见 fix-4.md）。

用法：
    py -3.11 测试_元素库原子写.py
    set SPINE_TEST_TMP_ROOT=<测试副本目录> && py -3.11 测试_元素库原子写.py
    py -3.11 回归.py --only 元素库原子写
    py -3.11 测试_元素库原子写.py --child coop  <库路径> <tag> <n>
    py -3.11 测试_元素库原子写.py --child raw   <库路径> <tag> <n>
    py -3.11 测试_元素库原子写.py --child fb    <库路径> <n>
    py -3.11 测试_元素库原子写.py --child panel <库路径> <模板名> <n>
    py -3.11 测试_元素库原子写.py --child panel_probe <库路径> <模板名> <不存在的模板名>
    py -3.11 测试_元素库原子写.py --child barrier <库路径> <tag> <n> <屏障目录> <名字> <进程数>
    py -3.11 测试_元素库原子写.py --child hold     <库路径> <持锁秒数>
"""
import ast
import atexit
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LEARNED_NAME = "学习到的元素.json"
REAL_LIB = os.path.join(HERE, LEARNED_NAME)

N_PROC = 2
N_EACH = 200            # 每个协作进程 200 条 → 400
N_TH = 2
N_EACH_TH = 100         # 每个线程 100 条 → 200
N_FB = 60               # 非协作写者（元素反馈.record）次数
# [1b] C1 验收主判据：4 进程 ×200，文件屏障对齐，不走重试
N_PROC_BAR = 4
N_EACH_BAR = 200
BAR_ROUNDS = 5
BAR_WAIT_S = 60.0       # 屏障就位的等上限（子进程等别人 ready 文件）
HOLD_SECS = 3.0         # [1c] 外部进程持锁时长
# [1c] 写方等待上限（env 覆盖）。口径：spec 判据 2 说「持锁 3s 必失败」，那只在**把窗口收到小于
# 3s** 时字面成立；默认 8s 下持锁 3s 会等 2.7s 后写成功（设计如此，不是缺陷）。所以 [1c] 用 2s
# 验「超时语义」（kind=lock_timeout、零写入、不动别人的锁），[0b] 用默认 8s + 持锁 12s 验「上限
# 真的有界」（两个方向各一条，缺一条就有一半语义没被测）。默认 8s 不为凑字面口径降下来。
HOLD_WAIT_S = 2
# [2c] 让位代价上界（复审 m2）。判据：单进程顺序 120 写的 p95 与 max，两条都要在上界内——
# 「4×200 全绿」只能证明不丢，证明不了每次点选没被拖慢。上界取值依据（2026-12-11 fix-3 实测，
# 本机同一探针 3 轮 ×120 写：p95 = 30.7 / 31.4 / 34.0 ms、max = 32.0 / 33.8 / 37.0 ms；
# HANDOFF 常量 0.012s 经 Windows 15.6ms 量化后单写约 26ms（复审另测均值 25.22ms/写）。
# 上界取 p95 ≤ 120ms、max ≤ 400ms：约 3.5× / 10× 余量（这台机器上别的会话在跑时 max 会毛刺），
# 同时能把「HANDOFF 从 12ms 调到 80ms」这种改动抓红——那样单写 ≈ 80–160ms，p95 必超 120ms。
PERF_WRITES = 120
PERF_P95_MS = 120.0
PERF_MAX_MS = 400.0
# [2c] round-4 m3：skip 路径的让位次数自证。40 次「fn 返回 _LEARNED_SKIP、一个字节没动」的写，
# 让位函数调用次数必须为 0；随后真写必须每次 ≥1 次。只测真写耗时会漏掉 `if wrote:` 被拆的情况。
SKIP_PROBES = 40
MY_FILES = {"手眼.py", "元素反馈.py", "目标.py", "登记.py", "学文字元素.py", "学习弧.py",
            "反射服务.py", "测试_服务鉴权.py", "服务.py"}
N_COOP = 120            # 与它并发的协作写者条数
N_PANEL = 200           # 面板写者次数（与 N_COOP_PANEL 条 learned_update 并发）
N_COOP_PANEL = 200
PANEL_TPL = "t_x.png"   # BASE_ITEM 的 template 基名 = 面板按模板找到的那一条
BASE_ITEM = {"name": "按钮X", "template": "C:/tpl/t_x.png", "ui_text": "", "status": "active",
             "attempts": 0, "success": 0, "score": 0}


SUITE_PIDS = set()              # 本套件拉起过的所有子进程 pid（+ 自己）：[8] 按 pid 归属
WARN_COPY = {"path": None}      # 测试副本告警落点：子进程一律写这里，绝不写生产日志


def _child_env():
    """子进程环境：SPINE_WARN_FILE 一律指到测试副本（fix-3 C1）。

    旧写法靠 os.environ 继承——只要某条用例在设好副本之前拉起子进程、或子进程自己 pop 掉它，
    那一路的告警就会落到生产 `运行\spine-warn.jsonl`。现在每个 Popen 都显式带上这份 env。
    """
    env = os.environ.copy()
    if WARN_COPY["path"]:
        env["SPINE_WARN_FILE"] = WARN_COPY["path"]
    return env


def _popen(argv, **kw):
    """拉起子进程：登记 pid（供 [8] 按 pid 归属）+ 强制副本告警落点。"""
    cmd = [sys.executable, os.path.abspath(__file__)] + argv
    p = subprocess.Popen(cmd, env=_child_env(), **kw)
    SUITE_PIDS.add(p.pid)
    return p


def _warn_window(path, offset):
    """读「测试窗口起点 offset」之后追加的告警行（只认自己的痕迹，fix-3 C1）。

    返回 (records, note)：records 是能解析成 JSON 对象的追加行；note 说明异常情形
    （文件不存在 / 比 offset 还短 = 被截断或轮转，那不是追加造成的）。
    """
    if not os.path.exists(path):
        return [], "不存在"
    try:
        size = os.path.getsize(path)
        if size < offset:
            return [], "文件比窗口起点还短（%d < %d）：被截断/轮转" % (size, offset)
        with open(path, "rb") as f:
            f.seek(offset)
            blob = f.read()
    except OSError as e:
        return [], "读不了：%s" % e
    recs = []
    for line in blob.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):     # 窗口起点落在半行、或别人写了非 JSON：跳过，不做归属判定
            continue
        try:
            recs.append(json.loads(line))
        except Exception:
            continue
    return recs, ""


def _attrib(recs):
    """按「是不是本套件写的」给告警行分类，回 (本套件行数, 别人的行数, 本套件样本)。

    归属**只按 pid**：pid 属于本套件拉起过的子进程 / 本进程，才算本套件。
    round-4 m1：旧版还把「`file` 指向测试副本目录」算成本套件——外人 pid 写副本也会被算成自己，
    判据名（只认自己 pid）与口径不符，方向是假红。副本路径只用于构造自证数据，不参与归属。
    """
    mine, others, samples = 0, 0, []
    for r in recs:
        if r.get("pid") in SUITE_PIDS:
            mine += 1
            if len(samples) < 3:
                samples.append(r)
        else:
            others += 1
    return mine, others, samples


def _mod(modname, path):
    """按文件路径载模块（模块名唯一，避免和别的测试串）。"""
    spec = importlib.util.spec_from_file_location(modname, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _hand():
    sys.path.insert(0, HERE)
    import 手眼
    return 手眼


def _k(tag, i):
    return "k_%s_%03d" % (tag, i)


def _load(p):
    """读副本库。

    2026-12-11（act-2 复审 C2 fix-2）：非法 JSON（`Extra data` 等）是**无锁写的预期产物**——
    [6] 变异那两路 `open("w")` 截断+写入交错，本来就会留下「两份 JSON 粘在一起」。老写法
    json.load 直接把整个套件崩掉，[6] 拿不到结论、[7][8] 也不跑。现在解析失败按「0 条」处理，
    让判据照常判红；套件不许被自己正在验证的缺陷打断。非 JSON 类错误（文件读不了）仍照抛。
    """
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print("   [容错] %s 不是完整 JSON（%s）→ 按 0 条处理（预期内的无锁写坏库）"
              % (os.path.basename(p), str(e)[:80]))
        return {"items": []}


def _suite_tmp_root():
    """套件临时目录的父目录：默认系统 %TEMP%。

    SPINE_TEST_TMP_ROOT 可指到工作区里的测试副本目录（复审要求别堆在 %TEMP%，也别碰生产库）。
    """
    r = os.environ.get("SPINE_TEST_TMP_ROOT") or tempfile.gettempdir()
    os.makedirs(r, exist_ok=True)
    return r


def _names(data, tag):
    pre = "k_" + tag + "_"
    return [it.get("name") for it in data.get("items", [])
            if isinstance(it, dict) and str(it.get("name") or "").startswith(pre)]


def _fresh(tmp, tag):
    """副本库：一条真实形态的条目（name/template/attempts），落在 tmp 下，绝不碰真库。"""
    d = os.path.join(tmp, tag)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, LEARNED_NAME)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "items": [dict(BASE_ITEM)]}, f, ensure_ascii=False, indent=1)
    return p


def _sig(p):
    """sha256 + 大小 + mtime —— 验真库全程没被动过。"""
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    st = os.stat(p)
    return h.hexdigest().upper(), st.st_size, time.strftime(
        "%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)), st.st_mtime


def _unlocked_append(path, nm):
    """改前的写法（无锁整份 dump）——只用来做「自证」，不许留在产品代码里。"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return            # 读到半截文件＝无锁写的另一类故障，这一条不计入（丢得更彻底）
    d.setdefault("items", []).append({"name": nm})
    time.sleep(0.002)          # 把「读到写」的窗口撑开：这就是丢更新的物理原因
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)

# ---------------------------------------------------------------- 子进程入口
def _child_coop(path, tag, n):
    """协作写者：走 手眼.learned_update（锁 + 原子替换）。"""
    os.environ["SPINE_LEARNED_PATH"] = path
    hy = _hand()
    if os.path.abspath(hy._learned_path()) != os.path.abspath(path):
        sys.stderr.write("env 没生效：%s\n" % hy._learned_path())
        return 3
    for i in range(n):
        nm = _k(tag, i)
        # 2026-12-11（C1/C2）：原来这里每条写后 sleep 2ms，是把竞争摊平——测出来「不丢」不算数。
        # 现在背靠背写，真并发交给 [1b] 的屏障对齐承担。
        hy.learned_update(lambda d, nm=nm: d["items"].append({"name": nm}))
    return 0


def _child_raw(path, tag, n):
    """变异：绕过锁整份 dump（= 修之前那十几处的写法）。"""
    for i in range(n):
        _unlocked_append(path, _k(tag, i))
    return 0


def _child_fb(path, n):
    """非协作写者：走改后的 元素反馈.record 真实模块路径（它现在也走 learned_update）。"""
    os.environ["SPINE_LEARNED_PATH"] = path
    fb = _mod("元素反馈_act2", os.path.join(HERE, "元素反馈.py"))
    fb.LIB = path
    for i in range(n):
        r = fb.record("按钮X", True)
        if not r.get("ok"):
            sys.stderr.write("record 失败：%r\n" % (r,))
            return 2
    return 0


def _child_panel(path, template, n):
    """面板写者：走 面板\服务.py 的 element_set 真实代码路径（读当前值 → 取反 → 写回）。

    每次先按面板的方式读一眼当前 disabled（不带锁，就是用户在界面上看到的值），再调
    element_set 翻转它。n 次翻转全落地 ⇒ 最终 disabled = 初值 xor (n 为奇数)。任何一次
    被并发写者盖掉，奇偶就会翻——这是「面板的写有没有丢」的判据。
    """
    os.environ["SPINE_LEARNED_PATH"] = path
    svc = _mod("面板服务_p17", os.path.join(HERE, "面板", "服务.py"))
    svc.ELEMF = path                  # 只影响备份源；写入路径由 SPINE_LEARNED_PATH 决定
    svc._ELEM_BAK_DONE["v"] = True    # 备份行为不在这条用例里刷文件（副本目录要干净）
    for i in range(n):
        # 不带锁读「用户看到的值」是这条用例的本意；但别的进程正在 os.replace 的一瞬，open 会撞
        # 共享冲突（WinError 32）。原来 except 后 cur=False —— 那一轮就不是「翻转」而是「置 True」，
        # 奇偶判据会假红（2026-12-11 实测 5 次里偶发 1 次：200 次全 ok、最终 disabled=True）。
        # 现在重读几次；仍读不到就报错退出，让「判据不成立」显形，而不是偷偷用 False 顶上。
        cur, rerr = None, None
        for _try in range(6):
            try:
                cur = False
                for it in _load(path).get("items", []):
                    if isinstance(it, dict) and os.path.basename(str(it.get("template") or "")) == template:
                        cur = bool(it.get("disabled"))
                        break
                rerr = None
                break
            except Exception as e:
                rerr = e
                time.sleep(0.01 * (_try + 1))
        if rerr is not None or cur is None:
            sys.stderr.write("读当前值失败（%r）——判据不成立\n" % (rerr,))
            return 3
        r = svc.element_set(template, not cur)
        if not r.get("ok"):
            sys.stderr.write("element_set 失败：%r\n" % (r,))
            return 2
    return 0


def _child_barrier(path, tag, n, bdir, name, procs):
    """[1b] 屏障对齐的协作写者：全员就位（各自 ready 文件）才开始写，写的是**不重试**的 learned_update。

    为什么必须屏障：顺序 Popen 时先起的进程可能已经写完，后起的才开始——那样测的是「串行」，不是判据。
    为什么不能重试：判据 1 问的是「单次写会不会丢」，重试会把丢的补回来，读数失去意义（复审已在
    verify_lock.py 里指出过这一点）。结果写 <bdir>/res_<name>.json，stdout 只回一行。
    """
    os.environ["SPINE_LEARNED_PATH"] = path
    hy = _hand()
    if os.path.abspath(hy._learned_path()) != os.path.abspath(path):
        sys.stderr.write("env 没生效：%s\n" % hy._learned_path())
        return 3
    os.makedirs(bdir, exist_ok=True)
    open(os.path.join(bdir, name + ".ready"), "w").close()
    t0, arrived = time.time(), False
    while time.time() - t0 < BAR_WAIT_S:
        try:
            if len([f for f in os.listdir(bdir) if f.endswith(".ready")]) >= procs:
                arrived = True
                break
        except OSError:
            pass
        time.sleep(0.005)
    if not arrived:      # 屏障没凑齐 = 用例不成立，明确退出，不许闷头写完让判据假绿
        sys.stderr.write("屏障超时：%ds 内只见到 %d/%d 个 ready\n"
                         % (int(BAR_WAIT_S), len([f for f in os.listdir(bdir) if f.endswith(".ready")]), procs))
        return 4
    ok, fails, lat = 0, [], []
    for i in range(n):
        nm = _k(tag, i)
        t1 = time.time()
        try:
            hy.learned_update(lambda d, nm=nm: d["items"].append({"name": nm}))
            ok += 1
        except Exception as e:
            fails.append({"key": nm, "kind": getattr(e, "kind", type(e).__name__),
                          "why": str(e)[:80]})
        lat.append(round(time.time() - t1, 4))
    res = {"name": name, "ok": ok, "n": n, "fails": fails[:6], "fails_n": len(fails),
           "max_s": max(lat) if lat else 0, "over_500ms": sum(1 for x in lat if x > 0.5),
           "elapsed": round(time.time() - t0, 3)}
    with open(os.path.join(bdir, "res_%s.json" % name), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    print("BARRIER %s ok=%d/%d max=%.3fs" % (name, ok, n, res["max_s"]))
    return 0 if ok == n else 5


def _child_hold(path, secs):
    """[1c] 外部持锁进程：按真实锁文件格式建锁（内容=自己的 pid），攥住 secs 秒后自己删。

    这条模拟「别的进程正在写库」——写方必须判 lock_timeout，而不是等、不是降级、不是替持有者删锁。
    """
    os.environ["SPINE_LEARNED_PATH"] = path
    hy = _hand()
    lock = hy._learned_lock_path()
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, str(os.getpid()).encode())
    finally:
        os.close(fd)
    print("HOLDING:%s:%d" % (lock, os.getpid()))
    sys.stdout.flush()
    time.sleep(secs)
    try:
        os.remove(lock)          # 只删自己的锁；删不掉也不影响判据（[7] 会报残留）
    except Exception:
        pass
    return 0


def _child_panel_probe(path, template, missing):
    """[3c] 面板护栏：模板不在库 → ok:false 且库不动；.bak 只在首次写前落一次。

    与 _child_panel 相反，这条**不置** `svc._ELEM_BAK_DONE["v"]`：要正面覆盖「首次命中先备份、
    置位后不再备份」这段逻辑本身（复审 M2 指出的置位绕过）。结果落 <库目录>/panel_probe.json，
    stdout 只回一行路径（_spawn 只截尾巴 300 字，长 JSON 会被截断）。
    """
    os.environ["SPINE_LEARNED_PATH"] = path
    svc = _mod("面板服务_p17c", os.path.join(HERE, "面板", "服务.py"))
    d = os.path.dirname(path)

    def _sha(p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest().upper()

    def _baks():
        return sorted(n for n in os.listdir(d) if ".bak-before-console-" in n)

    out = {"sha_before": _sha(path)}
    r = svc.element_set(missing, True)
    out["miss_ok"] = r.get("ok")
    out["miss_why"] = r.get("why")
    out["sha_after_miss"] = _sha(path)
    out["baks_after_miss"] = _baks()
    r1 = svc.element_set(template, True)
    out["hit1"] = r1
    baks1 = _baks()
    out["baks_after_first"] = baks1
    out["bak_sha"] = _sha(os.path.join(d, baks1[0])) if len(baks1) == 1 else None
    r2 = svc.element_set(template, False)
    out["hit2"] = r2
    baks2 = _baks()
    out["baks_after_second"] = baks2
    # 备份内容必须在第二次写**之后**再取：守卫坏掉时第二次会按同一秒文件名覆盖掉第一份，
    # 只比写前取的那份会漏判（同名覆盖时文件数还是 1）。
    out["bak_sha_after_second"] = _sha(os.path.join(d, baks2[0])) if len(baks2) == 1 else None
    fp = os.path.join(d, "panel_probe.json")
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("PANEL_PROBE:%s" % fp)
    return 0


def _spawn(argv_list, timeout=300):
    """并发拉起若干子进程，回 [(rc, 尾巴输出)]。

    一律走 _popen：登记 pid（[8] 按 pid 归属）+ SPINE_WARN_FILE 强制指副本（C1）。
    """
    procs = []
    for argv in argv_list:
        procs.append(_popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
    out = []
    for p in procs:
        try:
            tail = p.communicate(timeout=timeout)[0].decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            p.kill()
            tail = "<timeout>"
        out.append((p.returncode, tail.strip()[-300:]))
    return out


# ---------------------------------------------------------------- 静态扫描
LEARNED_HINTS = ("学习到的元素", "LEARNED", "_learned_path")
WHITELIST = {("手眼.py", "_learned_write_atomic")}
KNOWN_UTIL = {("元素库.py", "save")}          # 通用 save(data, path)：本次不改，见报告
KNOWN_RAW = {"遗忘元素.py", "补名字.py", "校验元素.py"}   # 独立维护脚本仍裸写：不在本次可改范围，见报告
SKIP_PREFIX = ("_旧版", "_bak", "temp_", "测试_")
# 目录级跳过：归档/回滚/临时目录（.rollback 里有 8000 个备份 py，扫它既慢又没意义）。
# 面板\ 这类产品子目录必须扫到——act-p17 漏的就是它。
SKIP_DIR_PREFIX = ("_", ".", "tmp", "temp", "__pycache__")
AUX_SUFFIX = (".bak", ".tmp", ".lock", "-tmp")


def _base(rel):
    """记录里的 rel（面板/服务.py）→ 文件名（服务.py），白名单表按文件名登记。"""
    return rel.replace("\\", "/").rsplit("/", 1)[-1]


def _hinted(node):
    """表达式文本里直接出现学习库的名字。"""
    try:
        txt = ast.unparse(node)
    except Exception:
        return False
    return any(h in txt for h in LEARNED_HINTS)


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _flat(nodes):
    """一段语句里所有节点，但不钻进内层函数/类（否则模块级扫描会误把函数体算成模块级）。"""
    for n in nodes:
        yield n
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for ch in ast.iter_child_nodes(n):
            for x in _flat([ch]):
                yield x


def _walk_calls(nodes):
    for x in _flat(nodes):
        if isinstance(x, ast.Call):
            yield x


def _is_pathish(node, tainted, depth=0):
    """是不是「学习库那条路径」：字面量带名字，或者由带名字的表达式拼出来的变量。

    只认路径形状（Name / join / dirname / % / format / + ），不认「数据里含学习库内容」——
    否则一个 dict 里装过元素就会把整条调用链都染上，扫描器满屏误报。
    """
    if depth > 4:
        return False
    if _hinted(node):
        return True
    if isinstance(node, ast.Name):
        return node.id in tainted
    if isinstance(node, ast.Attribute):
        return node.attr in tainted
    if isinstance(node, ast.BinOp):
        return (_is_pathish(node.left, tainted, depth + 1)
                or _is_pathish(node.right, tainted, depth + 1))
    if isinstance(node, ast.BoolOp):
        return any(_is_pathish(v, tainted, depth + 1) for v in node.values)
    if isinstance(node, ast.JoinedStr):
        return any(v.value is not None and _is_pathish(v.value, tainted, depth + 1)
                   for v in node.values)
    if isinstance(node, ast.Call):
        if _call_name(node) in ("join", "dirname", "abspath", "normpath", "expanduser",
                                "format", "replace", "basename"):
            return any(_is_pathish(a, tainted, depth + 1) for a in node.args)
    return False


def _scope_taint(nodes, seed):
    """作用域内把「学习库路径」沿赋值链传下去，回 {变量名: 最初那条路径的源码}。"""
    tainted = dict(seed)
    assigns = []
    for x in _flat(nodes):
        if isinstance(x, ast.Assign):
            for t in x.targets:
                if isinstance(t, ast.Name):
                    assigns.append((t.id, x.value))
        elif isinstance(x, ast.AnnAssign) and isinstance(x.target, ast.Name) \
                and x.value is not None:
            assigns.append((x.target.id, x.value))
    for _ in range(8):
        grew = False
        for nm, val in assigns:
            if nm in tainted:
                continue
            if _is_pathish(val, tainted):
                try:
                    tainted[nm] = ast.unparse(val)
                except Exception:
                    tainted[nm] = ""
                grew = True
        if not grew:
            break
    return tainted


def _write_mode(call):
    mode = ""
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = str(call.args[1].value or "")
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = str(kw.value.value or "")
    return mode


def _iter_py(root):
    """递归列出要扫的 .py，回 [(rel, abspath)]。

    2026-12-11（act-p17）：原来只 os.listdir(root) 扫顶层，`面板\服务.py` 在子目录里，
    element_set 的裸 json.dump 从来没进过扫描视野。现在 os.walk 递归；目录级只跳过
    归档/临时目录（SKIP_DIR_PREFIX），产品子目录（面板/适配器/hud/agentkit/…）一律扫。
    """
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(SKIP_DIR_PREFIX))
        for nm in sorted(filenames):
            if not nm.endswith(".py") or nm.startswith(SKIP_PREFIX):
                continue
            ap = os.path.join(dirpath, nm)
            out.append((os.path.relpath(ap, root).replace(os.sep, "/"), ap))
    return out


def scan_writers(root):
    """递归扫 root 下每个 .py：谁在把学习库整份写出去。

    认三种写侧形状：open(<学习库路径>, "w"/"a"/"+")、Path.write_text/write_bytes、
    os.replace(<学习库路径>, ...)。<学习库路径> 认两种：字面量带 学习到的元素 / LEARNED /
    _learned_path，或由它拼出来的变量（p = join(HERE, 学习库) 后 open(p, "w")）。

    回 (viol, aux, util, info)：viol=裸整份写；aux=白名单原子写 / 备份 / 临时文件；
    util=通用 save 实现；info={"dirs": [...], "files": [...], "skipped_dirs": [...]}。
    记录形如 (rel, lineno, 函数名, 目标表达式)，rel 用 "/" 分隔、相对 root。
    """
    viol, aux, util, seen = [], [], [], set()
    files, dirs, skipped = [], [], []
    for dirpath, dirnames, filenames in os.walk(root):
        for d in sorted(dirnames):
            if d.startswith(SKIP_DIR_PREFIX):
                skipped.append(os.path.relpath(os.path.join(dirpath, d), root).replace(os.sep, "/"))
    for rel, path in _iter_py(root):
        try:
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
        except (SyntaxError, UnicodeDecodeError):
            continue
        files.append(rel)
        d = os.path.dirname(rel)
        if d and d not in dirs:
            dirs.append(d)

        def handle(nodes, fname, taint):
            for node in _walk_calls(nodes):
                cn = _call_name(node)
                tgt = None
                if cn == "open" and node.args:
                    if not any(k in _write_mode(node) for k in ("w", "a", "+")):
                        continue
                    tgt = node.args[0]
                elif cn in ("write_text", "write_bytes"):
                    tgt = node.func.value
                elif cn == "replace" and len(node.args) >= 2:
                    tgt = node.args[1]
                else:
                    continue
                if tgt is None or not _is_pathish(tgt, taint):
                    continue
                key = (rel, node.lineno, fname)
                if key in seen:
                    continue
                seen.add(key)
                txt = ast.unparse(tgt)[:70]
                src = txt + " " + (taint.get(getattr(tgt, "id", ""), "") or "")
                rec = (rel, node.lineno, fname, txt)
                if (rel, fname) in WHITELIST or (_base(rel), fname) in WHITELIST \
                        or any(s in src for s in AUX_SUFFIX):
                    aux.append(rec)
                elif (rel, fname) in KNOWN_UTIL or (_base(rel), fname) in KNOWN_UTIL:
                    util.append(rec)
                else:
                    viol.append(rec)

        mod_taint = _scope_taint(tree.body, {})      # 只算模块级（_flat 不钻函数体）
        handle(tree.body, "<module>", mod_taint)
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                handle(fn.body, fn.name, _scope_taint(fn.body, mod_taint))
    info = {"dirs": [root.replace("\\", "/").rsplit("/", 1)[-1] + "/"]
            + [d.replace("\\", "/") for d in dirs],
            "files": files, "skipped_dirs": skipped, "root": root}
    return viol, aux, util, info

def _copy_src(root, dst):
    """把源码里提到学习库的 .py 连相对路径一起复制到 dst，回复制个数。

    保留子目录结构是必须的：act-p17 要往 **面板/服务.py** 里注入裸 dump 自证递归，
    摊平拷贝就没有「子目录」可言了。
    """
    n = 0
    for rel, ap in _iter_py(root):
        try:
            with open(ap, encoding="utf-8") as f:
                txt = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        if not any(h in txt for h in LEARNED_HINTS):
            continue
        out = os.path.join(dst, rel.replace("/", os.sep))
        d = os.path.dirname(out)
        if d:
            os.makedirs(d, exist_ok=True)
        shutil.copy2(ap, out)
        n += 1
    return n


def _atomic_writer_check(name="手眼.py", fn="_learned_write_atomic"):
    p = os.path.join(HERE, name)
    with open(p, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == fn:
            txt = ast.unparse(n)
            return ("os.replace" in txt and "fsync" in txt and "tmp" in txt), txt[:200]
    return False, ""


# ---------------------------------------------------------------- 主流程
def _main_body(fails):
    print("真库（只读基线）：%s" % REAL_LIB)
    rb = _sig(REAL_LIB)
    print("   改前 sha256=%s len=%d mtime=%s" % (rb[0], rb[1], rb[2]))
    tmp = tempfile.mkdtemp(prefix="learned-act2-", dir=_suite_tmp_root())
    # 2026-12-11（act-2 复审 m4 fix-2）：成功、失败、中途抛异常三条退出路径都把副本目录删掉。
    # 老写法一次跑留 45 个目录 / 55MB 在 %TEMP%。atexit 在未捕获异常退出时同样执行；
    # 只在进程被强杀时留下（那种情况连 finally 也不会跑）。
    atexit.register(shutil.rmtree, tmp, True)
    print("副本目录：%s（全部并发/变异用例都在这里跑，不碰真库；退出时自动清理）" % tmp)
    # 告警日志也指到副本目录：否则每跑一次回归就往 运行\spine-warn.jsonl 掺一批 %TEMP% 记录
    os.environ.pop("SPINE_WARN_FILE", None)
    warn_real = _hand()._learned_warn_file()
    # fix-3 C1：不再对生产告警日志下「整文件 sha+len」断言——反射服务启动时会自己追加一行
    # `auth-auto`（反射服务.py:4720-4730，硬编码生产路径、不吃 SPINE_WARN_FILE），那是别人的
    # 正常行为，整文件断言会在每次反射服务重启时假红。现在只记「测试窗口起点」的字节 offset，
    # 结束时只读 offset 之后的追加行，并按 pid 归属（本套件子进程 / file 指向测试副本）计数。
    warn_exists = os.path.exists(warn_real)
    warn_off = os.path.getsize(warn_real) if warn_exists else 0
    SUITE_PIDS.add(os.getpid())
    WARN_COPY["path"] = os.path.join(tmp, "warn.jsonl")
    print("生产告警日志（只记窗口起点，不比整文件）：%s  offset=%d（存在=%s）"
          % (warn_real, warn_off, warn_exists))
    os.environ["SPINE_WARN_FILE"] = WARN_COPY["path"]

    _enter("case1")
    # ---- [1] 双进程各 200 条
    print("[1] 双进程各 %d 条 → 库必须 %d 条（无覆盖）" % (N_EACH, N_PROC * N_EACH))
    p1 = _fresh(tmp, "case1")
    rcs = _spawn([["--child", "coop", p1, "p%d" % i, str(N_EACH)] for i in range(N_PROC)])
    bad = [r for r in rcs if r[0] != 0]
    if bad:
        print("   FAIL 子进程退出非 0：%s" % bad[:2])
        fails.append("case1 child")
    d1 = _load(p1)
    got = len(set(_names(d1, "p0") + _names(d1, "p1")))
    print("   实际条数：%d / %d" % (got, N_PROC * N_EACH))
    if got != N_PROC * N_EACH:
        print("   FAIL 丢更新：少 %d 条" % (N_PROC * N_EACH - got))
        fails.append("case1 lost")
    else:
        print("   PASS 一条不少")

    _mark("case1", fails)
    _enter("case0")
    # ---- [0] 配置闸门（m2）：默认 8.0s、env 只认有限正数
    print("[0] 配置闸门（m2）：等待上限默认 8.0s；SPINE_LEARNED_LOCK_WAIT_S 只认有限正数")
    hy0 = _hand()
    _saved_wait = os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
    seen = {"默认": hy0._learned_lock_wait_s()}
    _w0 = WARN_COPY["path"]
    _w_off0 = os.path.getsize(_w0) if _w0 and os.path.exists(_w0) else 0
    for v in ("inf", "nan", "-3", "0", "abc", "1e6"):
        os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = v
        seen[v] = hy0._learned_lock_wait_s()
    os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = "2.5"
    seen["2.5"] = hy0._learned_lock_wait_s()
    os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
    if _saved_wait is not None:
        os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = _saved_wait
    print("   常量=%r；读数：%s" % (hy0.LEARNED_LOCK_WAIT_S,
          "，".join("%s→%r" % (k, v) for k, v in seen.items())))
    bad0 = []
    if hy0.LEARNED_LOCK_WAIT_S != 8.0:
        bad0.append("默认常量不是 8.0（%r）" % (hy0.LEARNED_LOCK_WAIT_S,))
    if seen["默认"] != hy0.LEARNED_LOCK_WAIT_S:
        bad0.append("不设 env 时读数 != 常量（%r）" % (seen["默认"],))
    for k in ("inf", "nan", "-3", "0", "abc", "1e6"):
        if seen[k] != hy0.LEARNED_LOCK_WAIT_S:
            bad0.append("%s 没回落默认（%r）——超大有限值在旧写法里同样等于无界" % (k, seen[k]))
    if seen["2.5"] != 2.5:
        bad0.append("有限正数 2.5 没被采用（%r）" % (seen["2.5"],))
    # m2（round-4）：超上限必须回落**并落一行告警**——静默回落同样算判据没落地。
    _rec_w0 = [r for r in _warn_window(_w0, _w_off0)[0]
               if r.get("kind") == "lock_wait_env" and str(r.get("raw")) == "1e6"]
    if not _rec_w0:
        bad0.append("1e6 回落了但没有落告警行（kind=lock_wait_env, raw=1e6）")
    elif _rec_w0[0].get("wait_s") != hy0.LEARNED_LOCK_WAIT_S:
        bad0.append("告警里的 wait_s 不是默认值（%r）" % (_rec_w0[0].get("wait_s"),))
    if bad0:
        print("   FAIL %s" % "；".join(bad0))
        fails.append("case0 wait-s gate")
    else:
        print("   PASS inf/nan/负/0/非数字/1e6 全部回落默认并留告警，有限正数照用")

    _mark("case0", fails)
    _enter("case0b")
    # ---- [0b] 判据 2 的**默认口径**（fix-3 m1）：与 [1c] 并列，不互相替代
    # [1c] 把等待上限收紧到 2s（< 持锁 3s）验「超时语义」；本用例用**默认 8s** + 持锁 12s 验「上限
    # 真的有界」。spec 判据 2 的字面写法（持锁 3s 必失败）只在收紧窗口时成立——默认 8s 下持锁 3s
    # 会等 ~2.7s 后写成功，那是设计如此（8s 是为 4×200 抢锁尾部留的余量，见 手眼.py:462-466）。
    # 这里跑两条：(a) 完全不设 env（真默认）；(b) env=inf（回落默认，判据 3 的端到端证据）——
    # 两条的生效上限都必须是常量 8.0s，且都必须真等到点才失败。
    print("[0b] 默认口径（三条并列，各持锁 12s）：(a) 不设 env = 默认 8s；(b) env=inf 回落默认 8s；"
          "(c) env=1e6 超上限回落默认 8s → 写方都必须在 8–10s 内返回 lock_timeout、库零写入")
    _saved_0b = os.environ.get("SPINE_LEARNED_LOCK_WAIT_S")
    bad0b = []
    for tag0b, env0b in (("a 默认(不设 env)", None), ("b inf 回落", "inf"),
                         ("c 1e6 回落", "1000000")):
        p0b = _fresh(tmp, "case0b_" + tag0b[0])
        lock_0b = p0b + ".lock"
        hold0b = _popen(["--child", "hold", p0b, "12"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        t_wait = time.time()
        while not os.path.exists(lock_0b) and time.time() - t_wait < 10:
            time.sleep(0.01)
        lock_seen0b = os.path.exists(lock_0b)
        sha0b, n0b = _sig(p0b)[0], len(_load(p0b).get("items", []))
        os.environ["SPINE_LEARNED_PATH"] = p0b
        if env0b is None:
            os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
        else:
            os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = env0b
        hy0b = _hand()
        t0b, kind0b, rec0b = time.time(), None, None
        try:
            hy0b.learned_update(lambda d: d["items"].append({"name": "k_hold12_must_not_land"}))
        except Exception as e:
            kind0b = getattr(e, "kind", type(e).__name__)
            rec0b = hy0b.learned_failure(e)
        el0b = time.time() - t0b
        lock_alive0b = os.path.exists(lock_0b)
        os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
        os.environ.pop("SPINE_LEARNED_PATH", None)
        sha0b2, n0b2 = _sig(p0b)[0], len(_load(p0b).get("items", []))
        try:
            hold0b.communicate(timeout=30)     # 等持锁进程自己退出（它只删自己的锁）
        except subprocess.TimeoutExpired:
            hold0b.kill()
        lock_left0b = os.path.exists(lock_0b)
        print("   (%s) 锁就位=%s；kind=%r 用时 %.2fs；生效上限 wait_s=%r；库 sha 变=%s 条目 %d→%d"
              % (tag0b, lock_seen0b, kind0b, el0b, (rec0b or {}).get("wait_s"),
                 sha0b2 != sha0b, n0b, n0b2))
        print("      回执：%s" % json.dumps(rec0b, ensure_ascii=False))
        print("      写方返回时别人的锁还在=%s；持锁进程退出后残留锁=%s" % (lock_alive0b, lock_left0b))
        if not lock_seen0b:
            bad0b.append("%s：持锁进程没在 10s 内建好锁，用例不成立" % tag0b)
        if kind0b != "lock_timeout":
            bad0b.append("%s：没被判 lock_timeout（%r）—— 说明等待无界或被当成 write_failed"
                         % (tag0b, kind0b))
        if (rec0b or {}).get("wait_s") != hy0.LEARNED_LOCK_WAIT_S:
            bad0b.append("%s：生效等待上限是 %r，不是默认常量 %r"
                         % (tag0b, (rec0b or {}).get("wait_s"), hy0.LEARNED_LOCK_WAIT_S))
        if not (7.0 <= el0b < 10.0):
            bad0b.append("%s：写方用时 %.2fs 不在 8–10s 内（默认 8s 应真等到点）" % (tag0b, el0b))
        if sha0b2 != sha0b or n0b2 != n0b:
            bad0b.append("%s：库被动了（sha 变=%s，条目 %d→%d）"
                         % (tag0b, sha0b2 != sha0b, n0b, n0b2))
        if not lock_alive0b:
            bad0b.append("%s：写方把别人的锁删了" % tag0b)
        if lock_left0b:
            bad0b.append("%s：持锁进程退出后锁没清掉（[7] 会再报）" % tag0b)
    if _saved_0b is not None:
        os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = _saved_0b
    if bad0b:
        print("   FAIL %s" % "；".join(bad0b))
        fails.append("case0b default bounded")
    else:
        print("   PASS 默认 8s（含 inf / 1e6 回落）都是有界超时、零写入（判据 2 默认口径 + 判据 3/4 端到端）")

    _mark("case0b", fails)
    _enter("case1b")
    # ---- [1b] C1 验收主判据：4×200 屏障对齐、不重试、连跑 5 轮
    tot_bar = N_PROC_BAR * N_EACH_BAR
    print("[1b] %d 进程 ×%d 条（文件屏障：全员就位再开写）＋不重试的 learned_update，连跑 %d 轮"
          % (N_PROC_BAR, N_EACH_BAR, BAR_ROUNDS))
    round_bad = []
    t_bar = time.time()
    for r in range(BAR_ROUNDS):
        pb = _fresh(tmp, "case1b_r%d" % r)
        bdir = os.path.join(tmp, "bar_r%d" % r)
        os.makedirs(bdir, exist_ok=True)
        t_r = time.time()
        rcs = _spawn([["--child", "barrier", pb, "b%d" % i, str(N_EACH_BAR), bdir,
                       "w%d" % i, str(N_PROC_BAR)] for i in range(N_PROC_BAR)], timeout=300)
        okn, fails_n, kinds, maxs = 0, 0, {}, 0.0
        for i in range(N_PROC_BAR):
            try:
                res = _load(os.path.join(bdir, "res_w%d.json" % i))
            except Exception:
                res = None
            if res is None:
                round_bad.append("第%d轮 w%d 没留结果（rc=%s %s）"
                                 % (r + 1, i, rcs[i][0], rcs[i][1][-120:]))
                continue
            okn += res.get("ok") or 0
            fails_n += res.get("fails_n") or 0
            for f in res.get("fails") or []:
                kinds[f.get("kind")] = kinds.get(f.get("kind"), 0) + 1
            maxs = max(maxs, res.get("max_s") or 0)
        db = _load(pb)
        names = set()
        for i in range(N_PROC_BAR):
            names |= set(_names(db, "b%d" % i))
        print("   第 %d 轮：写成功 %d/%d，库内 %d/%d，锁失败 %d%s，单次写 max=%.3fs，耗时 %.2fs"
              % (r + 1, okn, tot_bar, len(names), tot_bar, fails_n,
                 ("（%s）" % "、".join("%s×%d" % kv for kv in sorted(kinds.items()))) if kinds else "",
                 maxs, time.time() - t_r))
        if maxs > 6.0:      # C1 余量告警（不过判据）：上限 8s，贴着上限跑要显形
            print("   WARN 第 %d 轮单次写 max=%.3fs 已超 6s（上限 %.0fs），余量不足"
                  % (r + 1, maxs, hy0.LEARNED_LOCK_WAIT_S))
        if okn != tot_bar or len(names) != tot_bar:
            round_bad.append("第%d轮 写成功 %d、库内 %d（各应 %d）%s"
                             % (r + 1, okn, len(names), tot_bar,
                                "、".join("%s×%d" % kv for kv in sorted(kinds.items()))))
    print("   %d 轮合计耗时 %.2fs" % (BAR_ROUNDS, time.time() - t_bar))
    if round_bad:
        print("   FAIL %s" % "；".join(round_bad[:4]))
        fails.append("case1b barrier lost")
    else:
        print("   PASS %d 轮全部 %d/%d（不重试、真并发）" % (BAR_ROUNDS, tot_bar, tot_bar))

    _mark("case1b", fails)
    _enter("case1c")
    # ---- [1c] 外部进程持锁 3s → 写方 2–3s 内 lock_timeout，库不动、别人的锁不删
    # 口径（fix-3 m1）：这条验的是「超时**语义**」——把等待上限收到 2s（< 持锁 3s）后必须失败。
    # 判据 2 的字面写法「持锁 3s 必失败」只在收紧窗口时成立；默认 8s 下持锁 3s 会等 ~2.7s 后写成
    # 功（设计如此）。默认口径由 [0b]（默认 8s + 持锁 12s）并列覆盖，两条都不许删。
    print("[1c] 外部进程持锁 %.0fs → 写方（等待上限收紧到 %ds）必须在 2–3s 内返回 lock_timeout"
          % (HOLD_SECS, HOLD_WAIT_S))
    pc = _fresh(tmp, "case1c")
    lock_c = pc + ".lock"
    hold = _popen(["--child", "hold", pc, str(HOLD_SECS)],
                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    t_wait = time.time()
    while not os.path.exists(lock_c) and time.time() - t_wait < 10:
        time.sleep(0.01)
    lock_seen = os.path.exists(lock_c)
    holder = ""
    try:
        with open(lock_c, encoding="utf-8") as f:
            holder = f.read().strip()
    except Exception:
        pass
    sha_before, n_before = _sig(pc)[0], len(_load(pc).get("items", []))
    os.environ["SPINE_LEARNED_PATH"] = pc
    hy1c = _hand()
    _saved_wait2 = os.environ.get("SPINE_LEARNED_LOCK_WAIT_S")
    os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = str(HOLD_WAIT_S)
    t0, kind, rec = time.time(), None, None
    try:
        hy1c.learned_update(lambda d: d["items"].append({"name": "k_hold_must_not_land"}))
    except Exception as e:
        kind = getattr(e, "kind", type(e).__name__)
        rec = hy1c.learned_failure(e)
    el = time.time() - t0
    if _saved_wait2 is None:
        os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
    else:
        os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = _saved_wait2
    sha_after, n_after = _sig(pc)[0], len(_load(pc).get("items", []))
    lock_alive = os.path.exists(lock_c)
    try:
        hold.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        hold.kill()
    lock_left = os.path.exists(lock_c)
    print("   锁就位=%s holder=%s；写方返回 kind=%r 用时 %.2fs" % (lock_seen, holder or "?", kind, el))
    print("   回执：%s" % json.dumps(rec, ensure_ascii=False))
    print("   库 sha 变=%s 条目 %d→%d；写方返回时别人的锁还在=%s；持锁进程退出后残留锁=%s"
          % (sha_after != sha_before, n_before, n_after, lock_alive, lock_left))
    bad1c = []
    if not lock_seen:
        bad1c.append("持锁进程没在 10s 内建好锁，用例不成立")
    if kind != "lock_timeout":
        bad1c.append("写方没判 lock_timeout（%r）" % (kind,))
    if not (2.0 <= el <= 3.0):
        bad1c.append("写方用时 %.2fs 不在 2–3s 内（等待上限 %ds）" % (el, HOLD_WAIT_S))
    if sha_after != sha_before or n_after != n_before:
        bad1c.append("库被动了（sha 变=%s，条目 %d→%d）" % (sha_after != sha_before, n_before, n_after))
    if not lock_alive:
        bad1c.append("写方把别人的锁删了")
    if holder and str((rec or {}).get("holder")) != holder:
        bad1c.append("回执 holder=%r 不是持有者 pid %s" % ((rec or {}).get("holder"), holder))
    if lock_left:
        bad1c.append("持锁进程退出后锁没清掉（[7] 会再报）")
    if bad1c:
        print("   FAIL %s" % "；".join(bad1c))
        fails.append("case1c hold timeout")
    else:
        print("   PASS 有界超时、零写入、不动别人的锁")

    _mark("case1c", fails)
    _enter("case1d")
    # ---- [1d] m1：四个封装在锁超时时可判别（与「已存在」分开）
    print("[1d] m1 可判别：created/existed 分得开；锁超时四个封装都回 ok=False + reason=lock_timeout")
    pd = _fresh(tmp, "case1d")
    os.environ["SPINE_LEARNED_PATH"] = pd
    hy1d = _hand()
    tpl_d = os.path.join(tmp, "tpl_目录当模板")       # 目录：learn_element 的拷图必然失败 → 不往 shots 里写文件
    os.makedirs(tpl_d, exist_ok=True)
    r_new = hy1d.learn_element(tpl_d, [1, 2, 3, 4], 10, 20)
    r_dup = hy1d.learn_element(tpl_d, [1, 2, 3, 4], 10, 20)
    print("   首次 learn_element：%s" % json.dumps(r_new, ensure_ascii=False))
    print("   再次 learn_element：%s" % json.dumps(r_dup, ensure_ascii=False))
    bad1d = []

    def _d(x):
        """被测封装不一定还回 dict（2026-12-13 后 learn_element 已改成回 bool）。
        类型不对 → 记成明确的失败项，而不是让整个套件 AttributeError 崩掉。"""
        if isinstance(x, dict):
            return x
        bad1d.append("返回值不是 dict（%r：%r）—— 封装签名已变，本条判据不适用"
                     % (type(x).__name__, x))
        return {}

    r_new, r_dup = _d(r_new), _d(r_dup)
    if not (r_new.get("ok") and r_new.get("created") is True):
        bad1d.append("首次没回 created=True（%r）" % (dict(r_new),))
    if not (r_dup.get("ok") and r_dup.get("created") is False):
        bad1d.append("再次没回 created=False（%r）—— 和写失败分不开" % (dict(r_dup),))
    # score<=-3 闸门：先 +1（=1）再连撞四次 -1 → 1-4 = -3 → 必须 disabled
    hy1d.bump_score(tpl_d, True)
    gate = None
    for _ in range(4):
        gate = hy1d.bump_score(tpl_d, False)
    gate = _d(gate)
    print("   先 +1 再连撞 4 次失败后：%s" % json.dumps(gate, ensure_ascii=False))
    if not (gate.get("ok") and gate.get("score_gate") == "disabled" and gate.get("disabled")):
        bad1d.append("score<=-3 的 disabled 闸门没触发（%r）" % (dict(gate),))
    touch_ok = _d(hy1d.touch_learned(tpl_d))
    prune_ok = _d(hy1d.prune_learned())
    print("   touch_learned：%s ；prune_learned：%s"
          % (json.dumps(touch_ok, ensure_ascii=False), json.dumps(prune_ok, ensure_ascii=False)))
    if not (touch_ok.get("ok") and "pruned" in touch_ok):
        bad1d.append("touch_learned 成功也没给 pruned（%r）" % (dict(touch_ok),))
    if not (prune_ok.get("ok") and "moved" in prune_ok):
        bad1d.append("prune_learned 成功也没给 moved（%r）" % (dict(prune_ok),))
    # 锁被外部攥住时，四个封装必须都回 ok=False + reason=lock_timeout（库零写入）
    sha_d = _sig(pd)[0]
    hold2 = _popen(["--child", "hold", pd, "3"], stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT)
    t_wait = time.time()
    while not os.path.exists(pd + ".lock") and time.time() - t_wait < 10:
        time.sleep(0.01)
    _saved_wait3 = os.environ.get("SPINE_LEARNED_LOCK_WAIT_S")
    os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = "0.3"     # 四调 ×0.3s，不让这条用例拖时间
    locked = {"learn_element": hy1d.learn_element(tpl_d, [1, 2, 3, 4], 10, 20),
              "bump_score": hy1d.bump_score(tpl_d, True),
              "touch_learned": hy1d.touch_learned(tpl_d),
              "prune_learned": hy1d.prune_learned()}
    if _saved_wait3 is None:
        os.environ.pop("SPINE_LEARNED_LOCK_WAIT_S", None)
    else:
        os.environ["SPINE_LEARNED_LOCK_WAIT_S"] = _saved_wait3
    try:
        hold2.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        hold2.kill()
    sha_d2 = _sig(pd)[0]
    for nm, r in locked.items():
        r = _d(r)
        print("   锁住时 %s → ok=%r reason=%r lock_timeout=%r%s"
              % (nm, r.get("ok"), r.get("reason"), r.get("lock_timeout"),
                 "（score_gate=%r）" % r.get("score_gate") if "score_gate" in r else ""))
        if r.get("ok") is not False or r.get("reason") != "lock_timeout" or bool(r):
            bad1d.append("%s 锁超时没回 ok=False/reason=lock_timeout（%r）" % (nm, dict(r)))
    bump_locked = _d(locked.get("bump_score"))
    if "score_gate" in bump_locked and bump_locked.get("score_gate") != "unknown":
        bad1d.append("bump_score 锁超时没标 score_gate=unknown（%r）" % (dict(bump_locked),))
    if sha_d2 != sha_d:
        bad1d.append("锁超时的四次调用动了库（sha 变了）")
    if bad1d:
        print("   FAIL %s" % "；".join(bad1d))
        fails.append("case1d m1 distinguish")
    else:
        print("   PASS created/existed 可分、锁超时四个封装一律 ok=False+lock_timeout、库零写入")

    _mark("case1d", fails)
    _enter("case1e")
    # ---- [1e] m3：锁名被同名目录占住 → 立刻 write_failed，不进轮询
    print("[1e] m3：锁路径是同名目录 → 必须立刻 write_failed（不空等、不报 lock_timeout）")
    pe = _fresh(tmp, "case1e")
    lock_e = pe + ".lock"
    os.makedirs(lock_e)
    os.environ["SPINE_LEARNED_PATH"] = pe
    hy1e = _hand()
    sha_e, n_e = _sig(pe)[0], len(_load(pe).get("items", []))
    t0, kind_e, why_e = time.time(), None, ""
    try:
        hy1e.learned_update(lambda d: d["items"].append({"name": "k_dir_lock_must_not_land"}))
    except Exception as e:
        kind_e, why_e = getattr(e, "kind", type(e).__name__), str(e)[:120]
    el_e = time.time() - t0
    sha_e2, n_e2 = _sig(pe)[0], len(_load(pe).get("items", []))
    try:
        os.rmdir(lock_e)
    except Exception:
        pass
    print("   kind=%r 用时 %.3fs；why=%s" % (kind_e, el_e, why_e))
    bad1e = []
    if kind_e != "write_failed":
        bad1e.append("没判 write_failed（%r）" % (kind_e,))
    if el_e > 1.0:
        bad1e.append("用时 %.2fs 说明还在轮询（应 <1s 立刻失败）" % el_e)
    if sha_e2 != sha_e or n_e2 != n_e:
        bad1e.append("库被动了")
    if bad1e:
        print("   FAIL %s" % "；".join(bad1e))
        fails.append("case1e dir lock")
    else:
        print("   PASS 目录占名 → 立刻 write_failed、库零写入")

    _mark("case1e", fails)
    _enter("case2")
    # ---- [2] 同进程双线程
    print("[2] 同进程 %d 线程各 %d 条 → 必须 %d 条（F3/m1：同 pid 不是陈旧锁）"
          % (N_TH, N_EACH_TH, N_TH * N_EACH_TH))
    p2 = _fresh(tmp, "case2")
    os.environ["SPINE_LEARNED_PATH"] = p2
    hy = _hand()
    errs = []

    def _work(tag):
        for i in range(N_EACH_TH):
            nm = _k(tag, i)
            try:
                hy.learned_update(lambda d, nm=nm: d["items"].append({"name": nm}))
            except Exception as e:
                errs.append(repr(e))

    ts = [threading.Thread(target=_work, args=("t%d" % i,)) for i in range(N_TH)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    d2 = _load(p2)
    got2 = len(set(_names(d2, "t0") + _names(d2, "t1")))
    print("   实际条数：%d / %d；异常：%s" % (got2, N_TH * N_EACH_TH, errs[:2] or "无"))
    if errs:
        fails.append("case2 exception")
    if got2 != N_TH * N_EACH_TH:
        print("   FAIL 线程间丢更新：少 %d 条" % (N_TH * N_EACH_TH - got2))
        fails.append("case2 lost")
    else:
        print("   PASS 一条不少")

    _mark("case2", fails)
    _enter("case2b")
    print("[2b] 自证：同样两线程走无锁写 → 必须丢（否则 [2] 是空转）")
    p2b = _fresh(tmp, "case2b")

    def _work_bad(tag):
        for i in range(N_EACH_TH):
            _unlocked_append(p2b, _k(tag, i))

    ts = [threading.Thread(target=_work_bad, args=("b%d" % i,)) for i in range(N_TH)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    try:
        d2b = _load(p2b)                # 无锁整份写本来就会留下半截文件：那是预期故障，计作全丢
    except Exception:
        d2b = {"items": []}             # 抛出去会打断 [3] 之后全部用例（复审 M1），不许静默当成功
    got2b = len(set(_names(d2b, "b0") + _names(d2b, "b1")))
    print("   无锁版实际条数：%d / %d" % (got2b, N_TH * N_EACH_TH))
    if got2b >= N_TH * N_EACH_TH:
        print("   FAIL 无锁版居然没丢，用例没抓到问题")
        fails.append("case2b blind")
    else:
        print("   PASS 无锁版丢了 %d 条 —— 用例确实能抓" % (N_TH * N_EACH_TH - got2b))

    _mark("case2b", fails)
    _enter("case2c")
    # ---- [2c] 让位代价上界 + skip 不让位（复审 m2 / round-4 m3）
    # 只有「不丢」不够：还要证明让位没把每次写拖慢，且 **skip 分支一次都不让位**。旧写法只测真写耗时，
    # 把 手眼.py 的 `if wrote:` 去掉（让位无条件付）后套件仍全绿 —— 那条修复等于没有回归锁。
    print("[2c] 让位代价上界 + skip 不让位：%d 次 skip（让位须 0 次）＋顺序 %d 写（p95 ≤ %.0fms、"
          "max ≤ %.0fms，真写让位须每次 ≥1 次）"
          % (SKIP_PROBES, PERF_WRITES, PERF_P95_MS, PERF_MAX_MS))
    p2c = _fresh(tmp, "case2c")
    os.environ["SPINE_LEARNED_PATH"] = p2c
    hy2c = _hand()
    # 给让位函数打桩计数：真实实现照旧执行（真写的耗时上界仍是端到端的），只额外记次数。
    hc = {"n": 0}
    _orig_handoff2c = hy2c._learned_lock_handoff

    def _count_handoff2c():
        hc["n"] += 1
        return _orig_handoff2c()

    hy2c._learned_lock_handoff = _count_handoff2c
    try:
        skip_sha0 = _sig(p2c)[0]
        for _ in range(SKIP_PROBES):
            hy2c.learned_update(lambda d: hy2c._LEARNED_SKIP)
        skip_calls = hc["n"]
        skip_sha1 = _sig(p2c)[0]
        lat_ms, err2c = [], []
        for i in range(PERF_WRITES):
            nm = _k("perf", i)
            t1 = time.time()
            try:
                hy2c.learned_update(lambda d, nm=nm: d["items"].append({"name": nm}))
            except Exception as e:
                err2c.append(repr(e)[:80])
            lat_ms.append((time.time() - t1) * 1000.0)
        write_calls = hc["n"] - skip_calls
    finally:
        hy2c._learned_lock_handoff = _orig_handoff2c
    os.environ.pop("SPINE_LEARNED_PATH", None)
    srt = sorted(lat_ms)
    p50 = srt[max(0, int(len(srt) * 0.50) - 1)]
    p95 = srt[max(0, min(len(srt) - 1, int(round(len(srt) * 0.95)) - 1))]
    mx = srt[-1]
    got2c = len(set(_names(_load(p2c), "perf")))
    print("   p50=%.1fms p95=%.1fms max=%.1fms 均值=%.1fms；库内 %d/%d；异常 %s"
          % (p50, p95, mx, sum(lat_ms) / len(lat_ms), got2c, PERF_WRITES, err2c[:2] or "无"))
    print("   让位计数：skip %d 次（须 0）／真写 %d/%d 次（须 ≥1）；skip 循环前后库 sha 变=%s"
          % (skip_calls, write_calls, PERF_WRITES, skip_sha1 != skip_sha0))
    bad2c = []
    if err2c:
        bad2c.append("有写失败（%s）" % err2c[0])
    if got2c != PERF_WRITES:
        bad2c.append("库内 %d/%d（写没全落地）" % (got2c, PERF_WRITES))
    if p95 > PERF_P95_MS:
        bad2c.append("p95 %.1fms 超上界 %.0fms" % (p95, PERF_P95_MS))
    if mx > PERF_MAX_MS:
        bad2c.append("max %.1fms 超上界 %.0fms" % (mx, PERF_MAX_MS))
    if skip_calls != 0:
        bad2c.append("skip 路径也让位了 %d/%d 次（让位漏到 skip：`if wrote:` 被拆掉）"
                     % (skip_calls, SKIP_PROBES))
    if write_calls < 1:
        bad2c.append("真写一次让位都没发生（%d/%d）——让位被删或打桩没接上"
                     % (write_calls, PERF_WRITES))
    if skip_sha1 != skip_sha0:
        bad2c.append("skip 循环把库动了（sha 变）——那个分支不是真 skip")
    if bad2c:
        print("   FAIL %s" % "；".join(bad2c))
        fails.append("case2c perf bound")
    else:
        print("   PASS p95/max 在上界内；skip 让位 0 次、真写让位 %d/%d 次，两向都断言到了"
              % (write_calls, PERF_WRITES))

    _mark("case2c", fails)
    _enter("case3")
    # ---- [3] 非协作写者 vs 协作者
    print("[3] 非协作写者（元素反馈.record ×%d）与协作者（learned_update ×%d）并发"
          % (N_FB, N_COOP))
    p3 = _fresh(tmp, "case3")
    rcs = _spawn([["--child", "coop", p3, "coop", str(N_COOP)],
                  ["--child", "fb", p3, str(N_FB)]])
    bad = [r for r in rcs if r[0] != 0]
    if bad:
        print("   FAIL 子进程退出非 0：%s" % bad[:2])
        fails.append("case3 child")
    d3 = _load(p3)
    items = d3.get("items", [])
    base = [it for it in items if it.get("name") == "按钮X"]
    got3 = len(set(_names(d3, "coop")))
    at = base[0].get("attempts") if base else None
    print("   协作条目：%d / %d；按钮X 命中条数：%d；attempts：%s / %d"
          % (got3, N_COOP, len(base), at, N_FB))
    if got3 != N_COOP:
        print("   FAIL 协作条目被非协作写者盖掉：少 %d 条" % (N_COOP - got3))
        fails.append("case3 lost items")
    if len(base) != 1:
        print("   FAIL 基础条目被写重了：%d 条" % len(base))
        fails.append("case3 dup base")
    elif at != N_FB:
        print("   FAIL attempts 丢了：%s / %d（非协作写者的更新没进库）" % (at, N_FB))
        fails.append("case3 lost attempts")
    else:
        print("   PASS 两路都没丢（改前：非协作写者一 dump 就把协作条目整份盖掉）")

    _mark("case3", fails)
    _enter("case3b")
    # ---- [3b] 面板写者 vs 协作者（act-p17：面板 element_set 原来整份裸 dump）
    print("[3b] 面板写者（服务.element_set ×%d）与 learned_update ×%d 并发 → 共 %d 次写，0 丢"
          % (N_PANEL, N_COOP_PANEL, N_PANEL + N_COOP_PANEL))
    p3b = _fresh(tmp, "case3b")
    rcs = _spawn([["--child", "coop", p3b, "pc", str(N_COOP_PANEL)],
                  ["--child", "panel", p3b, PANEL_TPL, str(N_PANEL)]])
    bad = [r for r in rcs if r[0] != 0]
    if bad:
        print("   FAIL 子进程退出非 0：%s" % bad[:2])
        fails.append("case3b child")
    d3b = _load(p3b)
    items3b = d3b.get("items", [])
    base3b = [it for it in items3b if os.path.basename(str(it.get("template") or "")) == PANEL_TPL]
    got3b = len(set(_names(d3b, "pc")))
    dis = base3b[0].get("disabled") if base3b else None
    print("   协作条目：%d / %d（丢 %d）；基础条目：%d 条；面板 %d 次翻转后 disabled=%s（期望 False）"
          % (got3b, N_COOP_PANEL, N_COOP_PANEL - got3b, len(base3b), N_PANEL, dis))
    if got3b != N_COOP_PANEL:
        print("   FAIL 面板写者把协作条目盖掉了：少 %d 条" % (N_COOP_PANEL - got3b))
        fails.append("case3b lost items")
    if len(base3b) != 1:
        print("   FAIL 基础条目被写重了：%d 条" % len(base3b))
        fails.append("case3b dup base")
    elif dis is not False:
        print("   FAIL 面板的写丢过：%d 次翻转后 disabled=%r（少一次翻转奇偶就翻）"
              % (N_PANEL, dis))
        fails.append("case3b lost panel write")
    if got3b == N_COOP_PANEL and len(base3b) == 1 and dis is False:
        print("   PASS 两路都没丢（改前：面板一次整份 dump 就把协作条目盖掉，回退版本实测 3 次全丢 0/200）")

    _mark("case3b", fails)
    _enter("case3c")
    # ---- [3c] 面板护栏（act-p17 fix-1，复审 M2）：未命中不落盘 + .bak 只在首次写前一次
    print("[3c] 面板护栏：模板不在库 → ok:false 且库 sha 不变；.bak 只在首次命中前落一次")
    p3c = _fresh(tmp, "case3c")
    rcs = _spawn([["--child", "panel_probe", p3c, PANEL_TPL, "绝对不存在的模板.png"]])
    rc3c, tail3c = rcs[0]
    probe = None
    for line in tail3c.splitlines():
        if line.startswith("PANEL_PROBE:"):
            try:
                with open(line.split(":", 1)[1].strip(), encoding="utf-8") as f:
                    probe = json.load(f)
            except Exception:
                probe = None
    if rc3c != 0 or probe is None:
        print("   FAIL 探针没跑起来（rc=%s）：%s" % (rc3c, tail3c[-200:]))
        fails.append("case3c probe")
    else:
        print("   未命中：ok=%r why=%r" % (probe.get("miss_ok"), probe.get("miss_why")))
        print("   未命中后 sha 不变=%s；.bak=%d 个"
              % (probe.get("sha_after_miss") == probe.get("sha_before"),
                 len(probe.get("baks_after_miss") or [])))
        print("   首次命中后 .bak=%d 个，备份内容 sha==写前 sha：%s；第二次命中后 .bak=%d 个、内容仍==写前：%s"
              % (len(probe.get("baks_after_first") or []),
                 probe.get("bak_sha") == probe.get("sha_before"),
                 len(probe.get("baks_after_second") or []),
                 probe.get("bak_sha_after_second") == probe.get("sha_before")))
        bad3c = []
        if probe.get("miss_ok") is not False:
            bad3c.append("未命中却回了 ok=true（库可能被整份写回）")
        if probe.get("sha_after_miss") != probe.get("sha_before"):
            bad3c.append("未命中却动了库")
        if probe.get("baks_after_miss"):
            bad3c.append("未命中就做了备份")
        if not (probe.get("hit1") or {}).get("ok") or not (probe.get("hit2") or {}).get("ok"):
            bad3c.append("命中路径没写成")
        if len(probe.get("baks_after_first") or []) != 1:
            bad3c.append("首次写前没备份（或备份了多份）")
        if probe.get("bak_sha") != probe.get("sha_before"):
            bad3c.append("备份不是「首次写前」的内容")
        if len(probe.get("baks_after_second") or []) != 1:
            bad3c.append("_ELEM_BAK_DONE 没生效：第二次写又备份了一次")
        if probe.get("bak_sha_after_second") != probe.get("sha_before"):
            bad3c.append("第二次写把首次的备份覆盖了（守卫失效）")
        if bad3c:
            print("   FAIL %s" % "；".join(bad3c))
            fails.append("case3c guard")
        else:
            print("   PASS 未命中不落盘、备份只落一次且是写前内容（不置位绕过的真实路径）")

    _mark("case3c", fails)
    _enter("case4")
    # ---- [4] 静态扫描真目录（递归）
    print("[4] 静态扫描源码（递归到子目录）：学习库只允许 手眼._learned_write_atomic 一处写入口")
    viol, aux, util, info = scan_writers(HERE)
    known = [v for v in viol if _base(v[0]) in KNOWN_RAW]
    fresh = [v for v in viol if _base(v[0]) not in KNOWN_RAW]
    mine = [v for v in fresh if _base(v[0]) in MY_FILES]
    writers = sorted({r[0] for r in viol + aux + util})
    print("   扫了 %d 个目录：%s" % (len(info["dirs"]), "、".join(info["dirs"])))
    print("   跳过 %d 个归档/临时目录（%s 开头）" % (len(info["skipped_dirs"]), "/".join(SKIP_DIR_PREFIX)))
    print("   扫了 %d 个 .py；检出写者 %d 个：%s"
          % (len(info["files"]), len(writers), "、".join(writers) or "无"))
    print("   裸写 %d 处（已知维护脚本 %d / 其它 %d）；白名单或备份 %d 处；通用 save %d 处"
          % (len(viol), len(known), len(fresh), len(aux), len(util)))
    for v in fresh:
        print("     违规 %s:%d  in %s  →  %s" % v)
    for v in known:
        print("     已知裸写（本次范围外）%s:%d  in %s  →  %s" % v)
    for a in aux:
        print("     允许 %s:%d  in %s  →  %s" % a)
    for u in util:
        print("     通用实现 %s:%d  in %s  →  %s" % u)
    print("   面板\\服务.py 在扫描范围内：%s" % ("面板/服务.py" in info["files"]))
    if "面板/服务.py" not in info["files"]:
        print("   FAIL 递归没扫到 面板\\服务.py —— 扫描范围又漏了（act-p17 的病根）")
        fails.append("case4 panel not scanned")
    if mine:
        print("   FAIL 我改过的模块里还有裸写：%s" % [(v[0], v[1]) for v in mine][:5])
        fails.append("case4 my module raw")
    if fresh:
        print("   FAIL 出现新的裸写者：%s" % [(v[0], v[1]) for v in fresh][:5])
        fails.append("case4 new raw writer")
    ok_atomic, head = _atomic_writer_check()
    print("   手眼._learned_write_atomic 是 tmp+fsync+os.replace：%s" % ok_atomic)
    if not ok_atomic:
        print("   FAIL 找不到唯一的原子写实现：%s" % (head or "<missing>"))
        fails.append("case4 atomic")
    if not mine and not fresh and ok_atomic:
        print("   PASS 产品路径只剩一处写入口（手眼._learned_write_atomic：先写 tmp 再 os.replace）")
        print("        （另 %d 个独立维护脚本仍裸写，清单见上，写进报告待她拍板）" % len(known))

    _mark("case4", fails)
    _enter("case5")
    # ---- [5] 扫描器自证（注入点子目录：同时证明递归生效）
    print("[5] 自证：往副本的**子目录文件**（面板/服务.py）里塞一个裸 dump → 扫描必须报出来")
    cpy = os.path.join(tmp, "srccopy")
    n_copy = _copy_src(HERE, cpy)
    print("   副本文件：%d 个（= 源码里提到学习库的那些模块，保留子目录结构）" % n_copy)
    viol0, aux0, util0, info0 = scan_writers(cpy)
    print("   注入前副本：扫描 %d 个 .py；裸写 %d 处（白名单/备份 %d，通用 %d）"
          % (len(info0["files"]), len(viol0), len(aux0), len(util0)))
    if [v for v in viol0 if _base(v[0]) not in KNOWN_RAW]:
        print("   FAIL 副本本身就有未知裸写：%s" % [(v[0], v[1]) for v in viol0][:3])
        fails.append("case5 copy dirty")
    bad_lines = [
        "",
        "",
        "def _raw_bad_append(name):",
        '    p = os.path.join(HERE, "%s")' % LEARNED_NAME,
        '    d = json.load(open(p, encoding="utf-8"))',
        '    d.setdefault("items", []).append({"name": name})',
        '    with open(p, "w", encoding="utf-8") as f:',
        '        json.dump(d, f, ensure_ascii=False)',
        "",
    ]
    tgt_rel = "面板/服务.py"
    tgt = os.path.join(cpy, tgt_rel.replace("/", os.sep))
    if not os.path.exists(tgt):
        print("   FAIL 副本里没有 %s，注入点不存在" % tgt_rel)
        fails.append("case5 no inject target")
    else:
        with open(tgt, encoding="utf-8") as f:
            before_lines = f.read().splitlines()
        with open(tgt, "w", encoding="utf-8") as f:
            f.write("\n".join(before_lines + bad_lines))
        viol1, aux1, util1, info1 = scan_writers(cpy)
        before_keys = {(v[0], v[1]) for v in viol0}
        newv = [v for v in viol1 if (v[0], v[1]) not in before_keys]
        print("   注入后副本：裸写 %d 处（新增 %d）" % (len(viol1), len(newv)))
        for v in newv:
            print("     新抓到 %s:%d  in %s  →  %s" % v)
        if len(newv) != 1 or newv[0][0] != tgt_rel:
            print("   FAIL 塞进子目录的裸 dump 没被准确抓到（新增 %d 处）—— 递归扫描是瞎的"
                  % len(newv))
            fails.append("case5 blind scan")
        else:
            print("   PASS 准点抓到 %s:%d（其余一处不多；子目录里的写者终于能看见）"
                  % (newv[0][0], newv[0][1]))
    _mark("case5", fails)
    _enter("case6")
    # ---- [6] 多进程变异
    print("[6] 变异（无锁整份 dump，%d 进程 ×%d 条）：必须丢更新，判红" % (N_PROC, N_EACH))
    p6 = _fresh(tmp, "case6")
    _spawn([["--child", "raw", p6, "r%d" % i, str(N_EACH)] for i in range(N_PROC)])
    d6 = _load(p6)
    got6 = len(set(_names(d6, "r0") + _names(d6, "r1")))
    print("   变异版实际条数：%d / %d" % (got6, N_PROC * N_EACH))
    if got6 >= N_PROC * N_EACH:
        print("   FAIL 变异版没丢更新，用例没抓到问题")
        fails.append("case6 not red")
    else:
        print("   PASS 变异被判红（丢 %d 条）" % (N_PROC * N_EACH - got6))

    _mark("case6", fails)
    _enter("case7")
    # ---- [7] 锁残留
    print("[7] 不留 .lock")
    left = []
    for dirpath, _, files in os.walk(tmp):
        left += [os.path.join(dirpath, n) for n in files if n.endswith(".lock")]
    if left:
        print("   FAIL 锁文件没清：%s" % left[:3])
        fails.append("case7 lock leak")
    else:
        print("   PASS 无残留锁文件")

    _mark("case7", fails)
    _enter("case8")
    # ---- [8] 真库未动
    print("[8] 真库 sha256 / mtime 全程未变")
    ra = _sig(REAL_LIB)
    print("   改后 sha256=%s len=%d mtime=%s" % (ra[0], ra[1], ra[2]))
    if (ra[0], ra[1]) != (rb[0], rb[1]):
        print("   FAIL 真库被这次测试动了：%s → %s" % (rb[:2], ra[:2]))
        fails.append("case8 real lib touched")
    else:
        print("   PASS 未变")
    # fix-3 C1：只认自己的痕迹。读窗口起点之后的追加行，按 pid 归属计数（别人写 auth-auto 不算）。
    recs, note = _warn_window(warn_real, warn_off)
    mine, others, samples = _attrib(recs)
    print("   生产告警日志窗口：追加行 %d（本套件 %d / 别人 %d）%s"
          % (len(recs), mine, others, ("；注：%s" % note) if note else ""))
    if samples:
        print("   本套件行样本：%s" % json.dumps(samples[0], ensure_ascii=False)[:220])
    # 双向自证（round-4 m1）：归属只按 pid，两个方向各喂一份快照副本（都在副本目录，不碰生产）：
    #   ① 窗口后放一行**本进程 pid** → mine 必须 1、others 0（证明判据不是永远 0）；
    #   ② 窗口后只放一行**外来 pid**、且 file 故意指向测试副本 → mine 必须 0、others 1
    #      （证明「file 指向副本」不再被误算成本进程，也证明判据不是永远 1）。
    # 两向都进 fails：任一向塌掉都是判据空转。
    st = os.path.join(tmp, "warn_selftest_own.jsonl")
    with open(st, "w", encoding="utf-8") as f:
        f.write(json.dumps({"at": "x", "kind": "auth-auto", "pid": 999999,
                            "file": os.path.join(HERE, LEARNED_NAME)}, ensure_ascii=False) + "\n")
    st_off = os.path.getsize(st)
    with open(st, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": "x", "kind": "lock_timeout", "pid": os.getpid(),
                            "file": WARN_COPY["path"], "why": "selftest-own"},
                           ensure_ascii=False) + "\n")
    st_recs, _ = _warn_window(st, st_off)
    st_mine, st_others, _ = _attrib(st_recs)

    st2 = os.path.join(tmp, "warn_selftest_foreign.jsonl")
    with open(st2, "w", encoding="utf-8") as f:
        f.write(json.dumps({"at": "x", "kind": "auth-auto", "pid": 999999,
                            "file": os.path.join(HERE, LEARNED_NAME)}, ensure_ascii=False) + "\n")
    st2_off = os.path.getsize(st2)
    with open(st2, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": "x", "kind": "lock_timeout", "pid": 999999,
                            "file": WARN_COPY["path"], "why": "selftest-foreign"},
                           ensure_ascii=False) + "\n")
    st2_recs, _ = _warn_window(st2, st2_off)
    st2_mine, st2_others, _ = _attrib(st2_recs)
    print("   自证①（快照里放本进程 pid）：窗口后本套件行=%d（须 1）、别人=%d（须 0）"
          % (st_mine, st_others))
    print("   自证②（窗口后只有外来 pid、file 指向副本）：本套件行=%d（须 0）、别人=%d（须 1）"
          % (st2_mine, st2_others))
    if mine != 0:
        print("   FAIL 生产告警日志被本套件追加了 %d 行（按 pid 归属）" % mine)
        fails.append("case8 warn log touched")
    elif st_mine != 1 or st_others != 0:
        print("   FAIL [8] 自证①失败：放本进程 pid 没被认出来（%d/%d）——判据可能永远 0"
              % (st_mine, st_others))
        fails.append("case8 warn detector blind")
    elif st2_mine != 0 or st2_others != 1:
        print("   FAIL [8] 自证②失败：外来 pid（file 指副本）被算成本套件（%d/%d）——归属口径混进了路径"
              % (st2_mine, st2_others))
        fails.append("case8 warn attrib too wide")
    else:
        print("   PASS 本套件追加行 0（窗口后共 %d 行都是别人的）；归属双向自证 1/0 与 0/1 都对"
              % others)

    _mark("case8", fails)
    return fails


CASE_IDS = ["case0", "case0b", "case1", "case1b", "case1c", "case1d", "case1e",
            "case2", "case2b", "case2c", "case3", "case3b", "case3c", "case4", "case5",
            "case6", "case7", "case8"]

# ═══════════════════════════════════════════════════════════════════════════════════
# 2026-12-13（tstrun）：判分层改成**三态显式登记**。
#
# 改前的写法是 `pass = len(CASE_IDS) - len(fails)`——用「失败名单的长度」反推通过数。
# 它把「根本没执行的用例」和「执行了且通过」当成同一件事：一个名字从没出现过的用例
# （块没跑到、或整个套件在更早处就崩了）同样被算进 pass。等于把「功能没兑现」擦成绿。
#
# 现在：
#   - 每个 case 块**首** _enter(cid)、**尾** _mark(cid, fails)。只有真执行到块尾才登记 pass；
#   - pass 只由登记表里 S_PASS 的条数得出，不再由 total 减出来；
#   - _done 交叉校验「登记过的 id 集合 == CASE_IDS」，缺的强制 unverified；
#   - 退出码：有 fail → 1；只有 unverified（没有 fail）→ 2；全 pass → 0。
#     unverified 绝不混进绿色——它是「未知」，不是「通过」。
# ═══════════════════════════════════════════════════════════════════════════════════
S_PASS, S_FAIL, S_UNVERIFIED = "pass", "fail", "unverified"


class _Registry(object):
    """三态登记表：默认全是 unverified，只有块尾显式登记才变 pass/fail。"""

    def __init__(self, ids):
        self.ids = list(ids)
        self.state = {}
        self.reset()

    def reset(self):
        self.state = {k: [S_UNVERIFIED, "用例块没有跑到登记点（未执行或执行中途中断）"]
                      for k in self.ids}

    def enter(self, cid):
        """块首：只用于崩溃时定位「崩在哪一块」，不改变登记状态。"""
        self.current = cid

    def mark(self, cid, fails):
        """块尾显式登记：本 case 前缀在 fails 里出现过 → fail；否则 pass。

        没被调用过（块没跑到）→ 保持 unverified，不会被算成通过。
        """
        if cid not in self.state:
            print("   [登记] 未知 case id %r：不参与 pass 计数" % (cid,))
            return
        mine = [str(f) for f in fails if (str(f).split() or [""])[0] == cid]
        if mine:
            self.state[cid] = [S_FAIL, " ; ".join(mine)]
        else:
            self.state[cid] = [S_PASS, ""]

    def unverify(self, cid, why):
        self.state[cid] = [S_UNVERIFIED, why]

    def counts(self):
        c = {S_PASS: 0, S_FAIL: 0, S_UNVERIFIED: 0}
        for k in self.ids:
            c[self.state[k][0]] += 1
        return c


_REG = _Registry(CASE_IDS)
_REG.current = None
_CRASH = {"why": None}      # 套件整体崩溃原因：记 unverified，不记失败


def _enter(cid):
    _REG.enter(cid)


def _mark(cid, fails):
    _REG.mark(cid, fails)


# 本套件依赖 手眼.py 导出的符号。2026-12-13 起写入口整体迁到 元素库.edit/load/save_raw，
# 手眼.py 已不再导出这些名字——「缺符号导致跑不起来」是 unverified，不是 fail，两者含义不同。
DEP_SYMBOLS = ("learned_update", "learned_failure", "_learned_path", "_learned_lock_path",
               "_learned_lock_wait_s", "_learned_write_atomic", "_learned_warn_file",
               "LEARNED_LOCK_WAIT_S")


def _missing_symbols():
    try:
        hy = _hand()
    except Exception as e:
        return ["<import 手眼 失败: %s>" % (str(e)[:60],)]
    return [s for s in DEP_SYMBOLS if not hasattr(hy, s)]


def _done(fails):
    print("")
    planned = list(CASE_IDS)
    # ---- 交叉校验（要求 2）：出现过的 id 集合必须 == CASE_IDS，缺任意一个即记 unverified
    missing = [k for k in planned if k not in _REG.state]
    for k in missing:
        _REG.unverify(k, "交叉校验：CASE_IDS 里有、登记表里没有")
    # fails 里出现、但不属于任何 CASE_IDS 的项：单列 misc，绝不并进 pass
    misc = []
    for f in fails:
        k = (str(f).split() or ["misc"])[0]
        if k not in planned:
            misc.append(str(f))
    miss_syms = _missing_symbols()
    c = _REG.counts()

    print("失败 %d" % c[S_FAIL])
    print("未验证 %d" % c[S_UNVERIFIED])
    print("通过 %d" % c[S_PASS])
    if _CRASH["why"]:
        print("   套件中断：%s —— 未验证的用例是「没跑到」，不是「失败」" % _CRASH["why"])
    if miss_syms:
        print("   被测符号缺失（%d 个）：%s —— 依赖它们却跑不起来的用例只能是 unverified"
              % (len(miss_syms), ", ".join(miss_syms)))
    for k in planned:
        st, why = _REG.state[k]
        if st == S_PASS:
            continue
        tail = why
        if st == S_UNVERIFIED and miss_syms:
            tail = "%s；符号 %s 不存在" % (why, ", ".join(miss_syms))
        print("   %-9s %-10s %s" % (k, st, tail[:220]))
    if misc:
        print("   misc（不属于 CASE_IDS 的失败项 %d 条，计入非 0 退出）：%s"
              % (len(misc), " ; ".join(misc)[:300]))
    ok_all = (c[S_FAIL] == 0 and c[S_UNVERIFIED] == 0 and not misc)
    print("结论：%s" % ("PASS（%d/%d 全通过）" % (c[S_PASS], len(planned)) if ok_all else
                       "FAIL（失败 %d / 未验证 %d / 通过 %d%s）"
                       % (c[S_FAIL], c[S_UNVERIFIED], c[S_PASS],
                          "，另有 misc %d" % len(misc) if misc else "")))
    print(json.dumps({"pass": c[S_PASS], "total": len(planned), "fail": c[S_FAIL],
                      "unverified": c[S_UNVERIFIED], "misc": len(misc),
                      "fails": sorted({(str(f).split() or ["misc"])[0] for f in fails}),
                      "unverified_ids": [k for k in planned
                                         if _REG.state[k][0] == S_UNVERIFIED]},
                     ensure_ascii=False))
    if c[S_FAIL] or misc:
        return 1
    if c[S_UNVERIFIED]:
        return 2
    return 0


def main():
    """外壳：任何中途崩溃都要出尾行——已跑到的块如实登记，没跑到的留 unverified。

    改前 main 是一整段顺序代码，776 行一个 AttributeError 就把整个套件带走，
    连 `_done` 都不执行，回归只看到 traceback、拿不到任何读数。
    """
    fails = []
    _REG.reset()
    _REG.current = None
    _CRASH["why"] = None
    try:
        _main_body(fails)
    except KeyboardInterrupt:
        raise
    except BaseException as e:
        # 跑不起来 ≠ 失败：崩溃不往 fails 里塞（那会变成 misc 失败），只记 unverified 原因。
        traceback.print_exc()
        _CRASH["why"] = "%s: %s" % (type(e).__name__, str(e)[:300])
        print("   [崩溃] %s —— 没跑到的用例一律 unverified，不记作失败" % _CRASH["why"])
        if _REG.current:
            _REG.unverify(_REG.current, "执行到 %s 时异常：%s: %s"
                          % (_REG.current, type(e).__name__, str(e)[:160]))
    return _done(fails)


if __name__ == "__main__":
    if "--child" in sys.argv:
        a = sys.argv[sys.argv.index("--child") + 1:]
        mode = a[0]
        if mode == "coop":
            sys.exit(_child_coop(a[1], a[2], int(a[3])))
        if mode == "raw":
            sys.exit(_child_raw(a[1], a[2], int(a[3])))
        if mode == "fb":
            sys.exit(_child_fb(a[1], int(a[2])))
        if mode == "panel":
            sys.exit(_child_panel(a[1], a[2], int(a[3])))
        if mode == "panel_probe":
            sys.exit(_child_panel_probe(a[1], a[2], a[3]))
        if mode == "barrier":
            sys.exit(_child_barrier(a[1], a[2], int(a[3]), a[4], a[5], int(a[6])))
        if mode == "hold":
            sys.exit(_child_hold(a[1], float(a[2])))
        sys.exit("unknown child mode: %s" % mode)
    sys.exit(main())
