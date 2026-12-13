# 生成物，勿手改；源=工具/界面反射/反射服务.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# 反射服务.py —— 本机常驻，执行器只读 界面.json（world），不再每套界面写死坐标。
# 用法：pythonw 反射服务.py   默认 127.0.0.1:8811
# 路由：GET /status /interfaces /health /epoch /tasks /task/<id>   POST /run /input /perceive /icons /locate /locate2
# 2026-11-25 t30 多会话协作（改前备份 *.bak-before-ownerlock-20261125）：
#   窗口归属表 脊髓归属.json（谁的窗口谁在用）；POST /claim /release；POST /task 提交即返回 + GET /task/<id> 取结果
#   单 worker 串行跑，执行前自动 claim 目标窗口、执行后释放；别的 owner 占着 -> 409 / 任务 failed 并带剩余秒数
# 2026-11-24 运行期加固（改前备份：*.bak-before-harden-20261124）：
#   ① 单 worker 串行化：会动手/会用手的 POST 全进一个队列，一个 worker 逐个跑；日志写 SER 排队/开始/完成
#      全局单调 epoch：每个改状态的活干完 +1，GET /epoch 可读；手眼.py 点击前后对比 epoch，变了就判「环境已变」
#   ② STOP 前置检查：/input /run 在入队时和真正 spawn 前各查一次 STOP，命中直接返回 {"stopped": true}，不动鼠标
#   ③ 启动生成随机 token → SPINE_DIR/token.txt；/input 和 /run 在 SPINE_AUTH=on 时强制
#      Authorization: Bearer <token>（默认 on，配置缺失也拦；auto 只能被显式点名——SPINE_AUTH=auto
#      或 spine-auth.txt 写 auto——点名后视为未拦截并打 ESCAPE 标记；代码里没有「读不到配置就 auto」这条路）
#      兼容旧 legacy-token.txt（X-Spine-Token 头也认）；SPINE_AUTH=off 可整体关掉校验（逃生开关）
#      所有响应带 X-Spine-Version / X-Spine-Epoch / X-Spine-Pid 头
# 2026-12-12（P0 service-auth-default-weakened-in-tree / service-unauth-response-leaks-secret）：
#   ① 默认值回到 on（spine-auth.txt 缺失时也拦），文档里「默认 auto」的说法一并改掉；
#   ② 回执出口统一脱敏：没凭证的请求拿不到凭据值，/panel 的活 token 只发给认证通过的一方。
import argparse, hashlib, hmac, io, itertools, json, os, queue, re, secrets, socket, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 2026-12-14 债 core-start-target-test-fixed-screen-coords 连带发现：本模块 import 同目录模块
# （日志/落盘/回执…）。被 `spec_from_file_location` 加载（测试_反射服务_鉴权回执.py 起服务就是这样）
# 或从别的 cwd 起时，脚本目录不在 sys.path 上 → `ModuleNotFoundError: No module named '日志'`。
# 这里显式补一次，只影响本进程。
_HERE0 = os.path.dirname(os.path.abspath(__file__))
if _HERE0 not in sys.path:
    sys.path.insert(0, _HERE0)

import 日志  # 2026-12-14
import 落盘 as _落盘  # 2026-12-14 债 core-jsonl-writer-two-impls：一行 JSON 原子落盘只在 落盘.py 实现一次（core-log-file-two-writers-no-rotation）：反射日志.txt 唯一写入口（带轮转、认 SPINE_LOG_FILE）

# ==== DPI 感知（2026-11-20 知鱼知乐补）：保证坐标与截图同坐标系 ====
try:
    import ctypes as _dpi_ct
    try:
        _dpi_ct.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        _dpi_ct.windll.user32.SetProcessDPIAware()
except Exception:
    pass
# ==== DPI 结束 ====

# 2026-12-07 fix-5（D）：BASE 必须能被 SPINE_BASE 覆盖。原来这里是硬常量，于是 SPINE_BASE 形同虚设：
# 副本服务把 运行\服务状态.json、运行\任务中断.jsonl、反射日志.txt 全写回生产，还去抢 8812 的视觉 worker。
# 下面所有派生路径（HERE/TABLE/LOG/DATA/STATE_FILE/INTERRUPT_LOG/SPINE_DIR）都从 BASE 现算 ——
# 副本把 SPINE_BASE 指到临时目录，就与生产整片隔离。
_PROD_BASE = os.environ.get("SPINE_HOME") or os.path.join(os.path.expanduser("~"), ".spine")
BASE = os.path.abspath(os.environ.get("SPINE_BASE") or _PROD_BASE)
# 生产 BASE 才允许默认占用生产的 8812 / 写 运行\（下面 _VW 的端口与视觉预热都看这个）。
IS_PROD_BASE = (BASE.lower() == os.path.abspath(_PROD_BASE).lower())
HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, "界面.json")
# m2（review-3）：副本/探针必须能把这些路径整体挪走。原来只认常量，探针起的副本服务把
# DRAIN 行写进了生产 反射日志.txt（22:18、22:28 各一串），排障时把副本行为当生产行为。
# 环境变量优先，命令行 --log-file / --interrupt-log / --state-file 仍然最后覆盖。
LOG = os.environ.get("SPINE_LOG_FILE") or os.path.join(BASE, "反射日志.txt")
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")

def _opt_import(modname):
    """可选依赖的导入口：失败不拖垮服务，返回 `(模块|None, 错误摘要)`。

    2026-12-14（core-optional-import-five-templates）：原来 指标/感官/租约/模块指纹/_spawn_pinned
    五处各抄一遍 `try: sys.path.insert(0,HERE); import X as _X; _X_ERR="" / except: _X=None;
    _X_ERR=repr(e)[:300]`，截断长度和变量命名全靠人肉对齐，加第六个依赖就要再抄一遍，
    拼写不齐时降级状态会被静默丢掉。现在只有这一个模板，报错截断也在这里统一。
    """
    try:
        sys.path.insert(0, HERE)
        return __import__(modname), ""
    except Exception as e:
        return None, repr(e)[:300]


# ==== 可观测指标（2026-12-05）：/metrics 的注册表在 指标.py ====
# 导入失败不拖垮服务：任务照跑，只让 /metrics 报 500 并说明原因（绝不静默假绿）。
_METRICS, _METRICS_ERR = _opt_import("指标")

# ==== 感官总线（2026-12-08 节点 e4bdc0d8）：/sense 的只读增量感知 ====
# 导入失败不拖垮服务：/sense 报 500 说明原因；采样线程只在 serve 前 start()（见 main）。
# 它自己的状态全在 感官.py（事件历史 + 五类源快照），服务这边只做「起线程 + 转发查询」。
_SENSE, _SENSE_ERR = _opt_import("感官")

# ==== 会话租约（2026-12-09 节点 1b13efe7）：/lease 四路由 + /metrics 两条（spine_lease_active / _denied_total）====
# 真值全在 租约.py（单文件 运行\租约.json，写临时文件再 os.replace）。导入失败不拖垮服务：
# /lease 回 500 说明原因；动作侧（序列/脊髓统）自己 import 失败时按「无租约」继续，动作不会全挂。
_LEASE, _LEASE_ERR = _opt_import("租约")


def _lease_metrics_state():
    """/metrics 的租约段 {active, denied_total, warn}；模块没加载/读失败就空 dict（render 报 -1）。"""
    if _LEASE is None:
        return {"warn": "租约模块未加载：" + _LEASE_ERR}
    try:
        return _LEASE.metrics_state()
    except Exception as e:                       # pragma: no cover
        return {"warn": "租约.metrics_state 失败：" + repr(e)[:160]}


# ==== 关键模块指纹（2026-12-07 节点 ec8afb28）：/version 要能回答「跑着的是不是磁盘上这份代码」====
# 口径在 模块指纹.py；这里只负责「启动时登记一次 + 起后台线程补登记」。导入失败不拖垮服务，
# 但 /version 会带 modules.error 说明原因（不静默假绿：对账脚本看见 error 就当不一致）。
_MODFP, _MODFP_ERR = _opt_import("模块指纹")

# ==== 绑核/绑核拉起这两个模块改成模块级导入（2026-12-08 fix-8）====
# 为什么：看门.ps1 的换版预检要求「影子登记的模块集合 ⊇ 换版前主进程」，影子以 SPINE_VISION_PORT=0
# 起、不经过「拉起视觉 worker」那条路径，于是 _spawn_pinned/_cpu_affinity 只在主进程里被登记，
# 影子恒少两个 —— 实测预检=shrink（_cpu_affinity.py,_spawn_pinned.py），每一次换版都被挡。
# 绑核是核心侧能力、与端口配置无关；而且视觉 worker 是懒起的，主进程的登记集合还会随 uptime
# 从 9 变 11（基线读数不稳定）。模块级导入一次，两边在任何配置/任何时刻都一致。
# 导入失败不拖垮服务：拉起路径本来就有回退（见 _VW spawn 那段的 try/except）。
_SPAWN_PINNED_MOD, _SPAWN_PINNED_ERR = _opt_import("_spawn_pinned")  # 连带 load _cpu_affinity

# ==== 2026-12-01 t1：py-uia 兜底层被 1000ms 硬超时误杀（详见 交接\团队\spine-hardening-svc.md）====
# 病灶链：Win11 新版记事本这类 WinUI 壳窗口，L1 的 .NET helper（uia_helper.exe）只数得到 8 个壳节点
#   （Window/Edit/StatusBar/TitleBar），Edit 的子项、TitleBar 里的菜单栏一概看不见 → L1 必然 0 命中。
#   能看穿的是 L1b 的 python 客户端（comtypes 直连，26 节点，能精确命中「编辑(E)」）。
#   但 helper 一旦被 L1 的 150ms 预算杀掉，它留下的未完成跨进程 UIA 调用会把目标 provider 占住，
#   紧接着起的 py-uia 子进程排在那条队列后面 → 撞上 1000ms 硬超时被杀 → 回执又变成「扫 8 节点、候选 0」。
# 处置：把硬超时下限抬到 2500ms（目标.py 的 _uia_hard_timeout_ms 读这个变量，进程内与子进程都吃得到）。
#   冷启动那一条最难：服务刚起来、provider 也冷，py-uia 子进程实测要排 1.5–2s 才轮到。
#   实测（记事本 hwnd 49353010，同一台机器、同一条命令，每次都是重启服务后的连续调用）：
#     不带 → 3/5 成功，前两次 TIMEOUT 1000ms，成功时也要 822–1400ms
#     1500 → 仍会在冷启动头部 TIMEOUT 1500ms（3 次连挂后转好）
#     2500 → 5/5 成功，236–375ms，py 层 126–165ms
#   代价：真会挂死的目标（UWP「设置」那类 GetChildren 永不返回）最多多等 2.5s；
#   仍受 click 的 4s deadline 约束，超了照旧降级，不会无限等。
# 回退：删掉这一行（或启动时 SPINE_UIA_HARD_TIMEOUT=0 退回内联旧行为）。
os.environ.setdefault("SPINE_UIA_HARD_TIMEOUT", "2500")

# 子进程是 python 时，强制它用 UTF-8 输出（否则管道下默认 GBK，中文会乱码）
CHILD_ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
PORT = int(os.environ.get("REFLEX_PORT", "8811"))
PWSH = r"C:\Program Files\PowerShell\7\pwsh.exe"

# ==== 2026-12-05 运行参数（节点 a29a9b51）====
# 全部由 main() 里的命令行解析覆盖；**无参启动（pythonw 反射服务.py）行为与以前完全一致**：
# 端口仍取 REFLEX_PORT 或 8811，测试口关着，僵死注入关着，状态/中断记录写默认路径。
TEST_VERBS = False                     # --test-verbs：允许 /task 提交合成动词 __sleep__
INJECT_HANG = 0.0                      # --inject-hang：启动后向串行 worker 投一个睡 N 秒的任务
STATE_FILE = os.environ.get("SPINE_STATE_FILE") or os.path.join(BASE, "运行", "服务状态.json")      # --state-file
INTERRUPT_LOG = os.environ.get("SPINE_INTERRUPT_LOG") or os.path.join(BASE, "运行", "任务中断.jsonl")  # --interrupt-log
STARTED_ISO = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")        # 进程启动时刻（状态文件的 started_at）
DRAINING = False                       # 排空窗口：True 期间新工作一律 503，只读接口照常
SRV = None                             # main() 里赋成 ThreadingHTTPServer（优雅停机要拿到它）

# m4（review-5）：换版有两段窗口，口径不同，别混：
#   ① 排空窗口（DRAINING=True）：新工作拿到 503 + Retry-After，客户端读得到「等多久」；
#   ② 释放→拉起窗口：本进程关掉监听、新进程还没 listen，这段里新连接是 **TCP 直接拒连**
#      （没有 HTTP 回执，也就没有 Retry-After 可给）。
# ②的实测值来自 2026-12-07 生产三次换版（停=0.01s / 释放=0.32s / 起=1.38–1.42s）：约 1.7s。
# 这里只做「把窗口和做法写进回执」，不改停机时序（端口预绑定/延迟关旧监听是另一条路，代价更大，
# 本轮不做；见 交接\脊髓-一句话上手.md「换版三步」）。
RELOAD_REFUSED_S = 1.7

# ==== 加固②③用到的路径/开关 ====
# SPINE_DIR：token、epoch 快照、STOP 的落地目录。没有这个环境变量时就是本目录（旧行为不变）
SPINE_DIR = os.environ.get("SPINE_DIR") or BASE
os.environ["SPINE_IN_SERVICE"]="1"  # 2026-11-28.43：子步骤据此跳过会回调服务的动作（单 worker 会自锁）
STOPF = os.path.join(SPINE_DIR, "STOP")
STOPF_ALT = os.path.join(BASE, "STOP")            # 动作_本地.py 的 STOPF 永远在本目录，两个都认
TOKEN_FILE = os.path.join(SPINE_DIR, "token.txt")
TOKEN_META = os.path.join(SPINE_DIR, "token.json")
LEGACY_TOKEN_FILE = os.path.join(BASE, "legacy-token.txt")
# AUTH_MODE：on（默认）/ auto / off
#   默认 on，配置缺失也拦：代码里没有「读不到配置就 auto」这条路（文件空 / 读不到都回落 on）。
#   on  —— 强制 Authorization: Bearer <token>（token 在 SPINE_DIR/token.txt），不通过 401
#   auto —— token 照样生成、版本头照带，但**不拦**请求。auto 只能被**显式点名**：
#           SPINE_AUTH=auto，或 spine-auth.txt 写 auto。点名后视为未拦截，横幅 / `/healthz` /
#           `/version` 一律打 ESCAPE 标记（escape ≡ 模式 ∈ {off,auto}）——「现在没拦」必须看得见。
#           历史：DSH 插件 dsh-spine-console 的 Host 代理早期只转发 content-type、不带 Authorization，
#           一上来就 on 会让 reflex_status/reflex_run 直接 401；插件 index.js 的 call() 2026-11-24
#           起已带 Bearer。
#   off  —— 谁都不拦（逃生开关，调试用），同样打 ESCAPE 标记
# 取值顺序：环境变量 SPINE_AUTH > SPINE_DIR/spine-auth.txt > on。
# 为什么多一个文件：反射服务-重启.ps1 用 WMI Win32_Process.Create 起进程，不继承调用方环境变量，
# 所以「改脚本里的 $env:」不会生效；落文件才可靠（看门.ps1 / 她手动重启 / 自愈都能读到）。
def _auth_setting():
    v = (os.environ.get("SPINE_AUTH") or "").strip().lower()
    if v:
        return v
    try:
        with open(os.path.join(SPINE_DIR, "spine-auth.txt"), "r", encoding="utf-8") as f:
            return (f.read().strip().lower() or "on")
    except Exception:
        return "on"


_AUTH_CACHE = {"t": 0.0, "v": "on", "p": ""}


def _auth_read():
    """一次读齐 (模式, 来源)：env → SPINE_DIR/spine-auth.txt → on / default。

    为什么要合成一次读（review-1 m1）：原来 `auth` 走 auth_mode() 的 2 秒缓存、`auth_source`
    每次都另开一次文件，同一份 /healthz 回执里两个字段可能一真一旧（`auth=auto source=file` 与
    `auth=on source=file` 并存），而且每请求一次 open()。这里模式与来源出自同一次 open，值照旧
    写回 `_AUTH_CACHE`（`auth_mode()` 的结构钉钉住、body 不动，它命中缓存读到的就是这份值），
    来源记在 `_auth_read._t/_auth_read._src` 上——与缓存同一批写入，时间戳对不上就重读 2 字节，
    不让两个字段互相打架。
    """
    env = (os.environ.get("SPINE_AUTH") or "").strip().lower()
    if env:
        return env, "env"
    p = os.path.join(SPINE_DIR, "spine-auth.txt")
    now = time.time()
    if (now - _AUTH_CACHE["t"] < 2.0 and _AUTH_CACHE["p"] == p
            and getattr(_auth_read, "_t", 0.0) == _AUTH_CACHE["t"]):
        return _AUTH_CACHE["v"], _auth_read._src
    raw, src = "", "default"
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = f.read().strip().lower()
        if raw:
            src = "file"
    except Exception:
        raw, src = "", "default"
    v = raw or "on"                 # 文件空 / 读不到 → on（配置缺失也拦）
    _AUTH_CACHE.update({"t": now, "v": v, "p": p})
    _auth_read._t, _auth_read._src = now, src
    return v, src


def _auth_state():
    """(模式, 来源, 是否逃生) 三元组：/healthz、/version、启动横幅同一口径。

    escape ≡ 模式 ∈ {off, auto}（2026-12-13 指挥者裁定 C1）：这两个值**都不拦**请求，所以都必须
    打 ESCAPE 标记。`auto` 只能被显式点名（SPINE_AUTH=auto 或 spine-auth.txt 写 auto），点名后
    就不在拦截——运维面必须看得出「现在没拦、是因为点名了 auto」。
    """
    m, src = _auth_read()
    return m, src, (m in ("off", "auto"))


def auth_mode():
    """每次请求现读 spine-auth.txt（2 秒缓存）：切 on/off 不用重启服务。

    环境变量 SPINE_AUTH 仍在则优先（一次性进程/调试用），否则看文件。
    """
    env = (os.environ.get("SPINE_AUTH") or "").strip().lower()
    if env:
        return env
    p = os.path.join(SPINE_DIR, "spine-auth.txt")
    now = time.time()
    if now - _AUTH_CACHE["t"] < 2.0 and _AUTH_CACHE["p"] == p:
        return _AUTH_CACHE["v"]
    v = _auth_setting()
    _AUTH_CACHE.update({"t": now, "v": v, "p": p})
    return v


AUTH_MODE = _auth_setting()   # 仅启动日志/兼容旧引用；判定一律走 auth_mode()
MOVING = ("click", "rclick", "dbl", "drag", "hover", "move", "scroll", "key", "type")
TOKEN = ""          # main() 里生成
T_START = time.time()


def _read_version():
    for p in (os.path.join(SPINE_DIR, "VERSION"), os.path.join(HERE, "VERSION")):
        try:
            v = open(p, encoding="utf-8").read().strip()
            if v:
                return v
        except Exception:
            pass
    return "0"


VERSION = _read_version()


def _pub_path(p, root=None):
    """M3：/version 免 token，回执里不出现绝对路径。

    仓库内的给相对路径（正斜杠），仓库本身给 "."，仓库外的只给文件名。给不出来就回 ""。
    """
    try:
        p = os.path.abspath(p or "")
        b = os.path.abspath(root or BASE)
        if p == b:
            return "."
        if p.startswith(b + os.sep):
            return os.path.relpath(p, b).replace(os.sep, "/")
        return os.path.basename(p)
    except Exception:
        return ""


def _ver_probe():
    """VERSION 文件实况：本进程启动时读到的值 vs 磁盘当前值。/version 靠它判「版本号本身」是否也过期。"""
    src, now = "", ""
    for p in (os.path.join(SPINE_DIR, "VERSION"), os.path.join(HERE, "VERSION")):
        try:
            now = open(p, encoding="utf-8").read().strip()
            if now:
                src = p
                break
        except Exception:
            pass
    return {"path": _pub_path(src), "disk": now, "match": bool(now) and now == VERSION}


def _stop_exists():
    return os.path.exists(STOPF) or os.path.exists(STOPF_ALT)


def _legacy_token():
    try:
        return open(LEGACY_TOKEN_FILE, encoding="utf-8").read().strip()
    except Exception:
        return ""


def _token_ok(headers):
    """Authorization: Bearer <token> 为准；X-Spine-Token 头和旧 legacy-token.txt 也认（兼容老脚本）"""
    if auth_mode() in ("off", "auto"):
        return True   # 见上面 AUTH_MODE 注释：auto = 只是准备着，不拦
    got = (headers.get("Authorization") or "").strip()
    if got[:7].lower() == "bearer ":
        got = got[7:].strip()
    if not got:
        got = (headers.get("X-Spine-Token") or "").strip()
    if not got:
        return False
    for want in (TOKEN, _legacy_token()):
        if want and hmac.compare_digest(got, want):
            return True
    return False


def _token_ok_str(got):
    """8814 长连接用：直接比对 token 字符串（与 _token_ok 同一套 TOKEN/_legacy_token/auth_mode 判定）。
    auth=auto 时不拦（和 HTTP 一致），auth=on 时才真正 401。"""
    if auth_mode() in ("off", "auto"):
        return True
    got = str(got or "").strip()
    if not got:
        return False
    for want in (TOKEN, _legacy_token()):
        if want and hmac.compare_digest(got, want):
            return True
    return False


def _token_matches(headers):
    """只看「这次请求有没有带对 token」，**不看 auth_mode**。

    为什么单开一个：_token_ok 在 auto/off 下恒 True（放行用），拿它当「是否认证过」的判据，
    auto 模式下无凭证的请求也会被当成已认证 —— 那正是 P0 里「auto 下拿到真密钥」的成因。
    回执脱敏和 /panel 发页面都用这个，模式再怎么降级，凭据也不会发给没凭证的人。
    """
    got = (headers.get("Authorization") or "").strip()
    if got[:7].lower() == "bearer ":
        got = got[7:].strip()
    if not got:
        got = (headers.get("X-Spine-Token") or "").strip()
    return _token_ok_str_raw(got)


def _token_ok_str_raw(got):
    """纯比对（不看 auth_mode）：_token_ok_str 和 _token_matches 共用这一份。"""
    got = str(got or "").strip()
    if not got:
        return False
    for want in (TOKEN, _legacy_token()):
        if want and hmac.compare_digest(got, want):
            return True
    return False


# ── 回执脱敏（2026-12-12，P0 service-unauth-response-leaks-secret）────────────────────────────
# 为什么要有这一层：鉴权只管「进门」，管不住「出门」。原来 /panel 把活 token 直接写进 HTML，
# 任何本机进程一条 GET 就拿到写接口凭据；别处只要哪天顺手把 token 放进回执，同一个洞就再开一次。
# 所以出口统一过一次：凭据类字段换占位符、真值在字符串里被抹掉、没认证的请求连 ok 都翻 0。
#
# 白名单口径（不是黑名单）：_SECRET_KEY_OK 里的键是**元信息**（路径/模式/布尔），照常出现；
# 只有其余命中 _SECRET_KEY_RE 的键才脱。加字段时先问一句「这是凭据还是元信息」，凭据别进白名单。
_SECRET_KEY_OK = frozenset({
    "token_file", "token_meta", "token_path", "legacy_token_file", "token_hint",
    "auth", "auth_mode", "token_seen", "has_token", "has_legacy_token", "token_ok",
})
_SECRET_KEY_RE = re.compile(
    r"(token|secret|passwd|password|passphrase|pwd|api[_-]?key|apikey|credential|"
    r"authorization|cookie|session[_-]?key|private[_-]?key)", re.I)
_SECRET_MASK = "<redacted>"


def _scrub_secrets(obj, secret_values=(), mask_keys=True):
    """把回执里像凭据的东西换掉。返回 (新对象, 命中次数)；不改原对象（调用方可能还要用）。

    - mask_keys=True：键名命中 _SECRET_KEY_RE 且不在 _SECRET_KEY_OK 里 → 值换成 "<redacted>"。
    - 任何字符串里出现 secret_values 的真值 → 一律替换（这条不看键名、不看 auth 状态：
      回执本来就不需要 token，能抹就抹）。
    """
    secrets_ = tuple(s for s in (secret_values or ()) if isinstance(s, str) and s)
    hits = [0]

    def walk(node):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                ks = str(k)
                if (mask_keys and ks not in _SECRET_KEY_OK
                        and _SECRET_KEY_RE.search(ks) and v not in (None, "", [], {})):
                    out[k] = _SECRET_MASK
                    hits[0] += 1
                    continue
                out[k] = walk(v)
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]
        if isinstance(node, tuple):
            return tuple(walk(x) for x in node)
        if isinstance(node, str):
            s = node
            for sec in secrets_:
                if sec in s:
                    s = s.replace(sec, _SECRET_MASK)
                    hits[0] += 1
            return s
        return node

    return walk(obj), hits[0]



# ==== t30：窗口归属表（谁的窗口谁在用）====
# 为什么单独一张表：单 worker 队列只保证「不并发」，不能保证 «B 不去点 A 正在看的窗口»。
# 文件：工具\界面反射\脊髓归属.json
#   {"windows": {"<hwnd>": {"owner": "<会话名>", "task": "<任务号>", "at": <epoch秒>, "ttl": 180, "pid": <int>}}}
# 容错：半写坏/空文件一律当空表（宁放行不崩）；写入走 tmp + os.replace 原子替换。
# 2026-12-13 修 core-owner-table-two-impls：唯一实现搬到 归属.py（叶子模块：跨进程锁 + 唯一临时名 + 原子替换）。
# 本段只留薄包装，函数名/签名/返回形状不变，调用点与 HTTP 回执不用动。
#   {"windows": {"<hwnd>": {"owner": "<会话名>", "task": "<任务号>", "at": <epoch秒>, "ttl": 120, "pid": <int>}}}
# 改前这里自带一份读-改-写、共享临时名 OWNF+".tmp"、异常只 log —— 与 脊髓统 那份互相覆盖。
import 归属 as _OWN  # noqa: E402
# 2026-12-13（core-lock-blocked-receipt-clones）：锁被占回执的唯一构造器（叶子模块，只 import 标准库）。
import 锁回执 as _锁  # noqa: E402
# 2026-12-13（act-four-lock-and-pid-impls）：判活的唯一实现（叶子模块，只 import 标准库）。
import 锁 as _文件锁  # noqa: E402

OWNF = _OWN.OWNER_FILE
OWN_TTL = _OWN.TTL_DEFAULT_S   # 120s，唯一定义在 归属.TTL_DEFAULT_S


def _own_dead_keep(e):
    return _OWN.dead_keep(e)


def _own_load():
    """兼容旧调用：永远给 {"windows": {...}}（读不出给空表）。要三态用 _own_load_ex。"""
    return _OWN.load(OWNF)


def _own_load_ex():
    """-> (obj|None, state)，state ∈ ok/missing/bad。坏表不再被当成空表。"""
    return _OWN.load_ex(OWNF)


def _own_save(t):
    """-> (ok, why)。改前是静默吞异常，写不进也当成功。"""
    ok, why = _OWN.save(t, OWNF)
    if not ok:
        log("归属表写盘失败：" + why)
    return ok, why


def _own_live(e, now=None):
    """归属是否还活着：now - at <= ttl；过期=空闲，谁都能抢"""
    return _OWN.live(e, now)


def _own_claim(owner, hwnd, task="", ttl=OWN_TTL):
    """成功 -> (True, entry)；被别人占着 -> (False, {code:owner_busy, owner, remaining_s})；
    表不可用 -> (False, {code:owner_degraded / owner_store_bad / owner_store_error, why})"""
    return _OWN.claim(owner, hwnd, task=task, ttl=ttl, file=OWNF)


def _own_release(hwnd=None, owner=None):
    """-> 删除条数（失败 -1）。带原因用 _own_release_ex。"""
    return _OWN.release(hwnd=hwnd, owner=owner, file=OWNF)


def _own_release_ex(hwnd=None, owner=None):
    """-> (n, ok, why)"""
    return _OWN.release(hwnd=hwnd, owner=owner, file=OWNF, detail=True)


def _own_peek(hwnd, owner=None, now=None):
    """-> (entry|None, state)：entry 非空 = 被别人占着且还活着。"""
    return _OWN.peek(hwnd, owner=owner, now=now, file=OWNF)



def _own_stats(windows=None):
    """t31（P4）：total=归属文件里（清完尸体后）的条目数，live=其中没过期的。
    传 windows 进来就按同一份快照算，避免「读两次文件、中间被 release 掉」导致 total/live 互相矛盾。

    2026-12-08（review-1 C8）：live 不再只数窗口归属。纯 wait/read 任务根本不 claim 窗口
    （它没动键鼠），于是「2 条 job 在跑、owners.live=0」——判据 3 永远差 2。
    现在 live = 未过期窗口归属 + **在飞 job 里没有自己窗口归属的那些**（按 task_id 去重，
    已经 claim 过窗口的 job 不算两次）。claims_live / jobs_live 分开回报，看的人能拆开核。
    """
    w = _own_load()["windows"] if windows is None else windows
    now = time.time()
    live = {k: e for k, e in w.items() if _own_live(e, now)}
    claim_tasks = {str(e.get("task") or "") for e in live.values() if str(e.get("task") or "")}
    try:
        # 2026-12-08（review-2 m4）：_JOBS 里可能还躺着「磁盘上已经收尾、线程尚未 finally 摘表」的条目
        # （runner 进程退出、任务已 done/failed，_JOBS 还没 pop）。原来直接数 _JOBS 的键 →
        # owners.live 比 ps 的 running 多 1，判据 3 的差值被判成不一致。
        # 现在按 task.json 的真实状态过滤：磁盘上不是 running 的，一律不算 live。
        # 读不到状态（并发写/文件暂时不在）时不排除——宁可多算 1（判据容差 ≤1），也不吞掉活任务。
        jobs = []
        _T = None
        for t in list(_JOBS.keys()):
            if not t or t in claim_tasks:
                continue
            try:
                if _T is None:
                    _T = _job_mod()
                _st = str((_T.load(t) or {}).get("status") or "")
            except Exception:
                _st = ""
            if _st and _st not in (_T.RUNNING, _T.PENDING):
                continue
            jobs.append(t)
    except Exception:
        jobs = []
    names = {str(e.get("owner")) for e in live.values()}
    names |= {str((_JOBS.get(t) or {}).get("owner") or "?") for t in jobs}
    return {"total": len(w) + len(jobs), "live": len(live) + len(jobs),
            "claims_live": len(live), "jobs_live": len(jobs),
            "file": OWNF, "owners": sorted(names),
            # 2026-12-14（债 act-owner-table-vs-lease）：点名这张表问的是**哪个维度**，
            # 并把另一张表指出来——两套「谁在用」并存，看指标的人得知道该查哪个。
            "table": "归属", "ttl_kind": "window-registry",
            "see_also": "运行\\租约.json：短租（lease_id 维度、干活期间 renew、动作结束 release）"}


def _fg_hwnd():
    """前台窗口 hwnd；拿不到返回 0"""
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _win_title(hwnd):
    try:
        import ctypes
        u = ctypes.windll.user32
        n = u.GetWindowTextLengthW(int(hwnd))
        if not n:
            return ""
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(int(hwnd), b, n + 1)
        return b.value
    except Exception:
        return ""


def _enum_windows():
    """所有可见、有标题的顶层窗口 -> [(hwnd, title)]。**不过滤**。

    2026-12-13（core-window-identity-three-ways）：这里只负责列表，不负责判定。
    以前 _find_hwnd 在回调里直接 `want in b.value.lower()`（裸 substring），
    于是 `abcabc` 会命中 `abcabcabc - Notepad` 这扇**别的**窗，而租约那边判它不是同一扇——
    归属与租约互相不认。判定统一交给 租约.resolve_window（归一化 + 词边界 + 歧义不猜）。

    2026-12-13（core-window-enum-clones）：枚举本身也收口到 `窗口表.列举(过滤="有标题")`，
    失败仍吞成 []（本模块是服务，枚举坏一轮不该让 /claim 抛 500）。
    """
    import 窗口表
    return [(int(w["hwnd"]), w["title"])
            for w in 窗口表.安全列举(过滤="有标题", 排序="z")]


_LAST_FIND = ("none", 0)          # 最近一次认窗的 (how, hwnd)——排障用，不改任何既有字段


def _find_hwnd_ex(title, windows=None):
    """标题 -> (hwnd, how)。how ∈ exact/norm/bounded/ambiguous/none/hwnd/error。

    单一实现：租约.resolve_window。窗口表 route 成参数是为了可测（测试塞假窗口表进来，
    走的就是 /claim 同一条代码），正常调用传 None 就现枚举一次整张表。
    """
    global _LAST_FIND
    if _LEASE is None:
        _LAST_FIND = ("no_lease", 0)
        return 0, "no_lease"
    if windows is None:
        windows = _enum_windows()
    try:
        hwnd, how = _LEASE.resolve_window(title, windows)
    except Exception as e:
        _LAST_FIND = ("error", 0)
        log("WINDOW-RESOLVE 失败：%r（window=%r）" % (e, title))
        return 0, "error"
    _LAST_FIND = (how, int(hwnd or 0))
    return int(hwnd or 0), how


def _find_hwnd(title, windows=None):
    """按标题找**唯一**窗口；找不到或多扇都对得上（ambiguous）返回 0。

    2026-12-13：删掉裸 substring，判定走 租约.resolve_window —— 与租约 / 脊髓统同一份。
    """
    return _find_hwnd_ex(title, windows)[0]


# ==== t30：任务队列（提交即返回，单 worker 串行跑）====
TASKS = {}
_TASK_LOCK = threading.Lock()
TASK_KEEP_S = 3600


def _task_snap(rec):
    return {k: rec.get(k) for k in ("task_id", "owner", "verb", "window", "status", "at", "ms", "epoch", "error")}


def _task_set(tid, status, **kw):
    with _TASK_LOCK:
        rec = TASKS.get(tid)
        if not rec:
            return
        ev = rec.get("ev")
        rec["status"] = status
        rec.update(kw)
        if ev:
            ev.set()


def _task_mark_started(tid):
    """2026-12-05：worker 真把这条任务捞起来时打一笔 started_at（只记时间，不改 status，
    免得 /task/<id> 的回执结构跟着漂）。/healthz 的 oldest_task_age_s 用 enqueued_at，
    这里补的 started_at 用来区分「排队久」还是「执行久」。
    """
    with _TASK_LOCK:
        rec = TASKS.get(tid)
        if rec and not rec.get("started_at"):
            rec["started_at"] = time.time()


_SPINE = {"mod": None, "why": "", "mtime": None, "path": None}


def _reg_dyn(key, path, sha, note):
    """C4：把「exec 进私有命名空间」的模块登记进 模块指纹（失败不影响加载）。"""
    if _MODFP is None:
        return False
    try:
        return _MODFP.register_loaded_file(key, path, sha, note)
    except Exception as e:
        log("模块指纹 动态登记失败（%s）：%r" % (key, e))
        return False


# C4（review-3）：上面两条登记都只发生在「真的用到它」之后——脊髓2 是进程内只加载一次、
# 脊髓统 不进 sys.modules，/version 在没用过它们之前根本看不到这两个文件，翻一个字节也报不出来。
# 所以启动时按「声明的动态源」先各真读一次字节登记基线：加载方式是什么不影响判据，
# /version 每次再真读磁盘比对（snapshot 不缓存 sha）。
_DYN_DECL = [
    ("脊髓2", "脊髓2.py", "进程内只加载一次（exec 私有命名空间，不进 sys.modules）；启动时按磁盘字节登记基线，/version 每次真读比对"),
    ("脊髓统", "脊髓统.py", "module_from_spec 加载（不进 sys.modules）；启动时按磁盘字节登记基线，/version 每次真读比对"),
]


def _reg_dyn_declared():
    ok = 0
    for key, fn, note in _DYN_DECL:
        p = os.path.join(SPINE_DIR, fn)   # C4：与加载点同一份文件
        try:
            with open(p, "rb") as f:
                sha = __import__("hashlib").sha256(f.read()).hexdigest()
        except Exception:
            continue
        if _reg_dyn(key, p, sha, note):
            ok += 1
    return ok


def _spine_mod():
    """脊髓统.py 当模块常驻：/task 默认在服务进程内跑动词，省掉每条任务 150–440ms 的 python 启动。
    失败/超时/异常一律回退子进程（SPINE_INPROC=0 可整体关掉），保证服务不会因为内联而卡死。

    2026-12-05（C1）：加 mtime 检查。原来这里 import 一次就永久吃内存里那份——改了
    脊髓统.py 之后，活着的服务进程还在跑旧代码，于是「改完了」只对下一条新起的子进程成立，
    走 /task 的路一条都吃不到。现在每次调用看一眼 脊髓统.py 的文件时间：变了就重新加载，
    活着的 :8814 下次调用就用新代码，不依赖重启。加载失败保留旧的（服务先活着），失败原因
    留在 _SPINE["why"]。

    fix-5（复审 m4）：这里的 mtime **只看 脊髓统.py**，不看 判据验收.py——只改判据时本函数
    不会重新加载脊髓统，但 脊髓统._判据模块 自己按 判据验收.py 的 mtime 热载，所以判据仍会
    在下次调用生效。两者职责分开：本函数管「脊髓统源码」，_判据模块 管「判据源码」。"""
    p = os.path.join(SPINE_DIR, "脊髓统.py")   # C4：副本/沙箱靠 SPINE_DIR 指到自己那份
    try:
        mt = os.path.getmtime(p)
    except Exception:
        mt = None
    if _SPINE["mod"] is not None and (mt is None or mt == _SPINE.get("mtime")):
        return _SPINE["mod"]
    try:
        import hashlib
        import importlib.util as _ilu
        spec = _ilu.spec_from_file_location("spine_cli", p)
        m = _ilu.module_from_spec(spec)
        # C4（review-3）：这里用 module_from_spec 加载，模块**不进 sys.modules**，所以模块指纹的
        # sys.modules 扫描永远看不见 脊髓统.py。改成：先读字节 → 同一份字节算 sha256 → 用这份字节
        # exec（compile+exec 不经过 loader 的二次读盘，堵掉「hash 与 exec 之间改盘」的 Δ 窗口），
        # 再把这份 sha 登记为 loaded —— 翻 脊髓统.py 一个字节，/version 会点名它。
        with open(p, "rb") as _f:
            _src = _f.read()
        _sha = hashlib.sha256(_src).hexdigest()
        exec(compile(_src, p, "exec"), m.__dict__)
        _SPINE.update({"mod": m, "path": p, "mtime": mt, "why": ""})
        _reg_dyn("脊髓统", p, _sha, "module_from_spec 加载（不进 sys.modules），每次热重载再登记")
        return m
    except Exception as e:
        _SPINE["why"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        if _SPINE["mod"] is not None:
            return _SPINE["mod"]
        raise


def _task_exec_inproc(rec, argv_tail):
    """在服务进程里跑一次 脊髓统.main()：抓 stdout/stderr 当回执，rc 与 blob 跟子进程一致。"""
    mod = _spine_mod()
    old_argv = sys.argv[:]
    old_owner = os.environ.get("SPINE_OWNER")
    old_out, old_err = sys.stdout, sys.stderr
    buf, ebuf = io.StringIO(), io.StringIO()
    t0 = time.time()
    # 2026-11-25.43 她 m16615：整段任务常亮——服务路径（在进程内跑 main）也要亮
    _hudtip = None
    if str(rec.get("verb") or "") in ("click", "type", "key", "scroll", "drag", "hover", "rclick", "dbl", "msg", "ops", "selfcheck"):
        try:
            import 提示 as _hudtip
            _hudtip.begin("脊髓·" + str(rec.get("verb")), str(rec.get("owner") or ""))
        except Exception:
            _hudtip = None
    try:
        sys.argv = ["脊髓统.py"] + list(argv_tail)
        os.environ["SPINE_OWNER"] = str(rec["owner"])
        sys.stdout, sys.stderr = buf, ebuf
        try:
            rc, blob = mod.main()
        except SystemExit as e:
            rc, blob = (int(e.code) if isinstance(e.code, int) else 1), ""
        except Exception as e:
            rc, blob = 1, json.dumps({"ok": False, "why": "未捕获异常：%s" % str(e)[:300]}, ensure_ascii=False)
    finally:
        try:
            if _hudtip is not None:
                _hudtip.end()
        except Exception:
            pass
        sys.stdout, sys.stderr = old_out, old_err
        sys.argv = old_argv
        if old_owner is None:
            os.environ.pop("SPINE_OWNER", None)
        else:
            os.environ["SPINE_OWNER"] = old_owner
    out = (buf.getvalue() + "\n" + (blob or "")).strip()
    err = ebuf.getvalue().strip()
    d = None
    for line in reversed((out + chr(10) + err).splitlines()):
        s = line.strip()
        if s.startswith("{"):
            try:
                d = json.loads(s)
                break
            except Exception:
                continue
    return {"rc": rc, "result": d, "out": out[-1500:], "err": err[-1500:],
            "ms": int((time.time() - t0) * 1000), "inproc": True}


def _task_exec(rec):
    """在工作线程/队列里真正跑一条脊髓指令（默认服务进程内，SPINE_INPROC=0 回子进程），
    SPINE_OWNER 传下去让 脊髓统 做归属校验"""
    # 2026-12-05 --test-verbs：合成动词 __sleep__（只在测试口打开时存在）。
    # 它在 worker 里睡 seconds 秒，用来造「队列积压 / 任务停滞」；不碰鼠标、不产出业务回执。
    # rec["internal"]：--inject-hang 自己投的任务不算「外部提交的测试动词」，不受 --test-verbs 约束，
    # 但它同样落在 TASKS 里 —— 这样 oldest_task_age_s 才会真的增长（这是注入的目的）。
    if str(rec.get("verb") or "") == "__sleep__" and (TEST_VERBS or rec.get("internal")):
        _secs = _sleep_seconds(rec.get("args"))
        _t0 = time.time()
        log("TASK %s __sleep__ 开始睡 %.1fs（--test-verbs）" % (rec.get("task_id"), _secs))
        time.sleep(_secs)
        return {"rc": 0, "result": {"ok": True, "test_verb": "__sleep__", "slept_s": _secs},
                "out": "", "err": "", "ms": int((time.time() - _t0) * 1000), "inproc": True}
    argv = [sys.executable, os.path.join(SPINE_DIR, "脊髓统.py"), str(rec["verb"])]
    args = rec.get("args") or []
    if isinstance(args, dict):
        for k, v in args.items():
            if v is True:
                argv.append("--" + k)
            elif v not in (None, False):
                argv += ["--" + k, str(v)]
    elif isinstance(args, str):
        import shlex
        argv += shlex.split(args)
    else:
        argv += [str(x) for x in args]
    env = dict(CHILD_ENV, SPINE_OWNER=str(rec["owner"]))
    log("TASK %s 执行 owner=%s %s" % (rec["task_id"], rec["owner"], " ".join(argv[2:])))
    t0 = time.time()
    if os.environ.get("SPINE_INPROC", "1") != "0":
        try:
            return _task_exec_inproc(rec, argv[2:])
        except Exception as e:
            log("TASK %s 内联失败，回退子进程：%r" % (rec["task_id"], e))
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=0x08000000, timeout=300, env=env)
    except subprocess.TimeoutExpired:
        return {"rc": -9, "result": None, "out": "", "err": "超时 300s",
                "ms": int((time.time() - t0) * 1000), "error": "超时 300s"}
    # t31（P3）：stdout / stderr 分开留，失败回执才能给 out_tail 与 err_tail 两份尾巴
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    d = None
    for line in reversed((out + chr(10) + err).splitlines()):
        s = line.strip()
        if s.startswith("{"):
            try:
                d = json.loads(s)
                break
            except Exception:
                continue
    return {"rc": p.returncode, "result": d, "out": out[-1500:], "err": err[-1500:],
            "ms": int((time.time() - t0) * 1000)}


def _task_tail(s, n=200):
    return str(s or "")[-n:]


def _task_fail(tid, error, rc=None, out="", err="", ms=None, extra=None):
    """t31（P3）：失败回执不再只有一句 error——补 ms / rc / out_tail / err_tail。
    STOP、归属冲突、脚本自己报的错都走这里；原来只写 error，stdout 里那句「STOP 存在…」就丢了。"""
    res = {"ok": False, "why": error, "rc": rc, "ms": ms,
           "out_tail": _task_tail(out), "err_tail": _task_tail(err)}
    if extra:
        res.update(extra)
    _task_set(tid, "failed", result=res, out=(str(out)[-1500:] or None), err=(str(err)[-1500:] or None),
              rc=rc, ms=ms, error=error)
    log("TASK %s failed ｜ %s（rc=%s %sms）" % (tid, str(error)[:120], rc, ms))


def _task_run(tid):
    with _TASK_LOCK:
        rec = TASKS.get(tid)
    if not rec:
        return
    # t30：不传 window 就认「执行这一刻的前台窗口」当目标（调用方不用先查 hwnd、先 claim）；
    # 只读动词（status/probe）不占窗口，免得白占一阵挡住别人。
    _is_move = str(rec.get("verb") or "").split("/")[0] in MOVING
    # 2026-12-13（core-window-identity-three-ways）：认窗走 租约.resolve_window 的唯一实现，
    # 多扇窗都对得上时 how=ambiguous —— 不猜，直接失败给调用方看。
    if rec.get("window"):
        hwnd, _win_how = _find_hwnd_ex(rec.get("window"))
    else:
        hwnd, _win_how = ((_fg_hwnd(), "fg") if _is_move else (0, "none"))
    _t0 = float(rec.get("t0") or time.time())

    def _v_done(ok, ms=None):
        """2026-12-05：一次任务收尾记一笔指标（调用/失败/耗时）；指标异常绝不影响任务本身。

        ms 是脊髓统自报的执行毫秒（result.ms），另进「动词执行耗时」窗口供压测对拍。
        """
        if _METRICS is not None:
            _METRICS.verb_done(rec.get("verb"), ok, time.time() - _t0,
                               exec_seconds=(None if ms is None else float(ms) / 1000.0))
    if rec.get("window") and not hwnd:
        # t31（P3）：失败也带 ms/rc/out_tail/err_tail，调用方不用再猜「跑了多久、卡在哪」
        # 2026-12-13：ambiguous 与 not_found 分开报——前者是「多扇窗都对得上」，不该让调用方以为窗不在。
        _why = ("窗口标题有歧义（多扇窗都对得上，未取第一条）：" if _win_how == "ambiguous"
                else "找不到窗口：") + str(rec.get("window"))
        _task_fail(tid, _why, rc=4,
                   ms=int((time.time() - _t0) * 1000),
                   extra={"window": rec.get("window"), "stage": "resolve_window", "how": _win_how})
        _v_done(False)
        return
    if hwnd:
        ok, info = _own_claim(rec["owner"], hwnd, tid)
        if not ok:
            _task_fail(tid, info["why"], rc=7, ms=int((time.time() - _t0) * 1000),
                       extra={"conflict": info, "stage": "claim", "hwnd": hwnd})
            log("TASK %s 被归属挡住：%s" % (tid, info["why"]))
            _v_done(False)
            return
    try:
        # t30：只有真正会动界面的动词才推进 epoch；status/probe 这类只读活不该让手眼误判「环境已变」
        _mut = str(rec.get("verb") or "").split("/")[0] in MOVING
        r, ep = serial(lambda: _task_exec(rec), "task/" + str(rec["verb"]) + "@" + str(rec["owner"]),
                       mut=_mut, tid=tid)
    except Exception as e:
        _task_fail(tid, "队列里抛异常：" + str(e), ms=int((time.time() - _t0) * 1000),
                   extra={"stage": "serial"})
        if hwnd:
            _own_release(hwnd=hwnd)
        _v_done(False)
        return
    out = r.get("result") or {}
    okk = (r.get("rc") == 0) and bool(out.get("ok", True))
    # t31（P3）：不管成败，result 里都带上 ms/rc/out_tail/err_tail——
    # 失败时尤其重要（STOP 的说明只落在 stdout，以前这份尾巴直接丢了）。
    _res = dict(out) if isinstance(out, dict) else {}
    _res.update({"ok": bool(okk), "ms": r.get("ms"), "rc": r.get("rc"),
                 "out_tail": _task_tail(r.get("out")), "err_tail": _task_tail(r.get("err"))})
    if not okk and not _res.get("why"):
        _res["why"] = r.get("error") or ("rc=%s" % r.get("rc"))
    _task_set(tid, "done" if okk else "failed", result=_res, out=(r.get("out") or None), err=(r.get("err") or None),
              rc=r.get("rc"), ms=r.get("ms"), epoch=ep, error=(None if okk else _res.get("why")))
    log("TASK %s %s rc=%s %dms" % (tid, "done" if okk else "failed", r.get("rc"), r.get("ms") or 0))
    _v_done(bool(okk), r.get("ms"))
    if hwnd:
        _own_release(hwnd=hwnd)


def _task_submit(owner, verb, args, window="", internal=False):
    tid = "tk_" + secrets.token_hex(4)
    _now = time.time()
    rec = {"task_id": tid, "owner": owner, "verb": verb, "window": str(window or ""), "args": args,
           "status": "queued", "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
           # 2026-12-05：enqueued_at=提交时刻（/healthz 的 oldest_task_age_s、中断记录都用它）；
           # started_at=worker 真开始执行时刻（_task_mark_started 打点）。任务记录仍只在内存。
           "t0": _now, "enqueued_at": _now, "started_at": None,
           "ms": None, "epoch": EPOCH["n"], "result": None, "error": None,
           "ev": threading.Event()}   # 8814 长连接用它等终态（不轮询）
    if internal:
        # --inject-hang 自投的合成任务：不是外部调用，_task_exec 用它绕开 --test-verbs 的动词开关
        rec["internal"] = True
    with _TASK_LOCK:
        now = time.time()
        for k in [k for k, v in TASKS.items() if now - float(v.get("t0") or 0) > TASK_KEEP_S]:
            TASKS.pop(k, None)
        TASKS[tid] = rec
    threading.Thread(target=_task_run, args=(tid,), name="spine-task-" + tid, daemon=True).start()
    return _task_snap(rec)


def log(m):
    """写日志——**观测面不许反过来打死主路径**（review-4 m4）。

    2026-12-08：复审那轮 5 条 submit 全 500（`[Errno 22] Invalid argument`），根因是
    stdout 被关/被重定向坏掉后 `print(..., flush=True)` 抛异常，而这个 log() 处在
    HTTP handler 的调用链上 → 请求本身被打成 500。日志是旁路，写不出去顶多丢一行。
    因此：文件写失败吞、stdout 写失败吞，两条都失败时把原因落到 stderr——
    绝不让调用者（submit/resume/worker）看到异常。

    2026-12-14（core-log-file-two-writers-no-rotation）：落盘改走 `日志.append(..., p=LOG)`，
    路径仍是 LOG（`--log-file` 照旧可换），多了超 8MB 自动滚 `.1/.2/.3`。
    """
    try:
        日志.append(m, p=LOG)
    except Exception:
        pass
    # 2026-12-14：这里原来写的 `line` 没有定义（stdout 那半永远 NameError 被吞掉），
    # 于是「日志只进文件、不进 stdout」——测试_反射服务_鉴权回执 的 A6 就是靠 stdout 找
    # AUTH-ESCAPE/AUTH-ENFORCE 留痕的，一直红。先取一次字符串，文件/stdout/stderr 三处同源。
    _line = m if isinstance(m, str) else str(m)
    try:
        print(_line, flush=True)
    except Exception as _e:
        try:
            sys.stderr.write("[log-degraded] " + _line + "  (" + repr(_e) + ")\n")
            sys.stderr.flush()
        except Exception:
            pass

# ==== 事件流：服务侧动作也要进 运行\事件流.jsonl ====
# 2026-12-13（P1 债 service-events-no-emit-on-service-paths）：本服务自己动键鼠/读屏的端点
# （/input /run /icons /locate /locate2 /perceive /vision /claim /release）原来只往
# 训练\ui-detect\实验数据.jsonl 记一行自拼 JSON —— 运行\事件流.jsonl 里一行都没有，HUD
# （hud真流.py tail 那个文件）看不见「谁动了机器」。现在统一走 事件流.emit()，字段与
# 脊髓统.py 那条路一致（ts/phase/verb/target/at/gate/state/ms/why/pid/trace/target_hwnd/
# target_rect），pid 恒为本服务进程 pid —— start 与 end 才配得上。
# 三条纪律：
#   ① 只有 _ev_put() 一个 emit 出口，本文件不许再手拼事件行；
#   ② ok ↔ state 的换算只有 _ev_state_of() 一处（训练账本与事件流共用它）；
#   ③ 事件流是旁路：加载失败/写不进只丢一行并落日志，绝不影响动作本身。
_EVS = {"mod": None, "down": False, "n": 0}
# 2026-12-13（自证实测）：本服务是**多线程**写事件流（/input 的 start 由各自的 HTTP 线程写），
# 而 事件流.py 的续号/落盘在单进程多线程下会把同一行写两次（10 并发实测出现 seq 重复，见
# .tmp\svcev\事件流.jsonl 20:05:55 那一批）。事件流.py 的 seq 逻辑今天刚修过、不改它，
# 所以在**服务侧**把 emit 串成一条线：进程内同一时刻只允许一个 emit 进 事件流。
# RLock 而非 Lock：_ev_trace_id() 也用这把锁，将来有人在持锁路径里再拿一次不至于自锁。
_EVS_LOCK = threading.RLock()


def _ev_mod():
    """懒加载 事件流.py。落盘路径由 事件流.py 自己决定（SPINE_EV_PATH 可隔离，副本/自证用）。"""
    if _EVS["mod"] is not None:
        return _EVS["mod"]
    if _EVS["down"]:
        return None
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 事件流 as _m
        _EVS["mod"] = _m
        return _m
    except Exception as e:
        _EVS["down"] = True
        try:
            log("EVENT 加载失败（服务照常跑，只是没有事件行）：%s: %s"
                % (type(e).__name__, str(e)[:160]))
        except Exception:
            pass
        return None


def _ev_trace_id():
    """与 脊髓统._trace_id() 同格式（t<YYYYmmdd-HHMMSS>-<毫秒3位>），尾部加进程内序号。

    为什么要序号：/input 这类端点的 start 是**各自的 HTTP 线程**写的，10 个并发请求完全可能
    落在同一毫秒 —— trace 撞了就等于两条动作被并成一条，HUD 与 测试_事件流 都配不上对。
    """
    with _EVS_LOCK:
        _EVS["n"] = int(_EVS["n"]) + 1
        _n = int(_EVS["n"])
    return ("t" + time.strftime("%Y%m%d-%H%M%S") + "-"
            + str(int((time.time() % 1) * 1000)).zfill(3) + "-s%d" % _n)


def _ev_put(phase, verb, trace=None, target=None, at=None, gate=None, state=None, ms=None,
            why="", target_hwnd=None, target_rect=None):
    """唯一的 emit 出口。pid 恒为本服务进程；trace 由 _ev_open/_svc_span 给，start/end 共用。"""
    m = _ev_mod()
    if m is None:
        return None
    try:
        # 串行化交给 _EVS_LOCK：事件流.py 的写锁在单进程多线程下不够用（实测 seq 撞号/重复行），
        # 这里保证同进程内 start/end 一行一行进文件，seq 单调。
        with _EVS_LOCK:
            return m.emit(phase, verb, target=target, at=at, gate=gate, state=state, ms=ms,
                          why=why or "", pid=os.getpid(), trace=trace,
                          target_hwnd=target_hwnd, target_rect=target_rect)
    except Exception as e:
        try:
            log("EVENT 写不进（%s %s）：%r" % (phase, verb, e))
        except Exception:
            pass
        return None


def _ev_state_of(ok=None, r=None):
    """三态换算的唯一出处（与 脊髓统._ev_state_of 同口径）：

    · 回执 state=refused、或 stopped/refused 标记 → "unknown"（没做，既不算成也不算败）
    · 回执 state=no_effect → False
    · 回执里明确 ok → 按它；只知道 ok 布尔 → 按它；两样都没有 → "unknown"
    """
    if isinstance(r, dict):
        st = str(r.get("state") or "")
        if st == "no_effect":
            return False
        if st == "refused" or r.get("stopped") or r.get("refused"):
            return "unknown"
        if "ok" in r:
            return True if r.get("ok") else False
    if ok is True:
        return True
    if ok is False:
        return False
    return "unknown"


def _ev_ok_of(ok=None, r=None):
    """动作层成没成的唯一出处 —— 与 _ev_state_of 分开算，两件事各说一句。

    · 账本 ok（训练/ui-detect/实验数据.jsonl）：被拒（refused/stopped）、崩（error/err）、
      超时/忙（timeout/busy）→ False；其余一律 True —— 含 no_effect（点了，界面只是说没变化）、
      含「没查到底」（state=unknown）。训练管道按它算成功率，口径不能跟着界面变化走。
    · 事件流 state（运行/事件流.jsonl）：三态，见 _ev_state_of()，本函数不碰。
    · 调用方显式给 ok 时以显式为准（「排队超时」「异常」这类没有回执的出口自己说清了）。
    """
    if ok is not None:
        return bool(ok)
    if isinstance(r, dict):
        st = str(r.get("state") or "")
        if st == "refused" or r.get("stopped") or r.get("refused"):
            return False
        for k in ("timeout", "timed_out", "timeout_ms", "超时"):
            if r.get(k):
                return False
        if r.get("busy"):
            return False
        if r.get("error") or r.get("err") or r.get("exception"):
            return False
        if st == "no_effect":
            return True          # 点了、界面明确说没变化 = 动作成功（只是没效果）
        if "ok" in r:
            return bool(r.get("ok"))
    return True                  # 「没查到底」不算失败


def _ev_open(verb, target=None, at=None, target_hwnd=None, target_rect=None, extra=None):
    """动作开始：写 start 行，返回句柄（带 trace/t0）。end 行由 record() 收口。"""
    h = {"verb": str(verb), "trace": _ev_trace_id(), "t0": time.time(), "target": target,
         "at": at, "target_hwnd": target_hwnd, "target_rect": target_rect,
         "extra": extra or {}, "gate": None, "closed": False, "state": None, "ms": None}
    if h["target"] is None and target_hwnd:
        h["target"] = target_hwnd
    _ev_put("start", h["verb"], trace=h["trace"], target=h["target"], at=h["at"],
            target_hwnd=h["target_hwnd"], target_rect=h["target_rect"])
    return h


def _svc_span(verb, body=None, window=None, at=None):
    """服务端点的开口：目标窗/落点只**从参数**推（与 脊髓统 的 start 口径一致，不猜、不倒填）。

    · body.hwnd / body.window → 经 租约.resolve_window（_find_hwnd_ex）认窗；歧义当没有。
      认出来的 hwnd 交给 事件流 的 target 补齐算 rect（HUD 才有框可画）。
    · body.x/body.y → 落点，交给 事件流 按 WindowFromPoint 算 hwnd（真耦合，不是我猜的窗）。
    """
    b = body if isinstance(body, dict) else {}
    hw = 0
    try:
        hw = int(b.get("hwnd") or 0)
    except Exception:
        hw = 0
    _win = window if window is not None else b.get("window")
    if not hw and _win:
        try:
            _h2, _how2 = _find_hwnd_ex(str(_win))
            if _how2 != "ambiguous":
                hw = int(_h2 or 0)
        except Exception:
            hw = 0
    if at is None and b.get("x") is not None and b.get("y") is not None:
        try:
            at = {"physical": [int(b.get("x")), int(b.get("y"))]}
        except Exception:
            at = None
    return _ev_open(verb, at=at, target_hwnd=(hw or None))


def record(kind, name, ok=None, ms=None, extra=None, ev=None, why="", r=None, gate=None,
           state=None):
    """实验数据 + 事件流的**唯一薄封装**（2026-12-13 service-events-no-emit-on-service-paths）。

    · 事件流（运行\事件流.jsonl）：ev 是 _ev_open/_svc_span 给的句柄时，用同一个 trace 写 end
      行 —— 和动作开头那条 start 配对；没句柄就自己补一对 start+end，绝不只写半条
      （半条配不上对，HUD 与 测试_事件流 都当脏数据）。
    · 训练账本（训练/ui-detect/实验数据.jsonl）：kind 非空才写，形状一个不动
      （ts/kind/name/ok/ms/extra）—— 训练管道在读它，别改字段。
    · 两件事各一个换算处：state（界面变没变）在 _ev_state_of()，ok（动作成没成）在 _ev_ok_of()，
      本函数只搬运，不再 `ok = (st is True)` 那样把两者压成一个。
    · 句柄已收口（closed）时再调是空操作：端点里的兜底 record 不会写出第二对行。
    """
    st = _ev_state_of(ok, r)
    if state is not None:
        st = state
    _ok = _ev_ok_of(ok, r)       # 账本 ok：动作层；与上面的 st（界面变没变）互不依赖
    _ms = ms
    if _ms is None:
        if isinstance(ev, dict) and ev.get("t0"):
            _ms = max(0, int((time.time() - float(ev["t0"])) * 1000))
        else:
            _ms = 0
    h = ev if isinstance(ev, dict) else _ev_open(str(name))
    if not h.get("closed"):
        h["closed"] = True
        h["state"], h["ms"] = st, int(_ms)
        _g = gate or h.get("gate") or {"verdict": "n/a", "ms": None, "target": "none"}
        _ev_put("end", h["verb"], trace=h["trace"], target=h.get("target"), at=h.get("at"),
                gate=_g, state=st, ms=int(_ms), why=(why or ""),
                target_hwnd=h.get("target_hwnd"), target_rect=h.get("target_rect"))
    if not kind:
        return st
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "kind": kind, "name": name,
           "ok": _ok, "ms": int(_ms), "extra": extra or {}}
    try:
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
        with open(DATA, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return st

def table():
    with open(TABLE, encoding="utf-8") as f: return json.load(f)

def run(iface, action, params, dry, ev=None):
    """跑一个界面脚本。ev：服务端点开的动作句柄（没给就自己开一对，见 record()）。"""
    t = table()["interfaces"].get(iface)
    if not t: return {"ok": False, "error": "没有这个界面：" + iface}
    script = os.path.join(HERE, t.get("script", ""))
    if not os.path.exists(script): return {"ok": False, "error": "脚本还没写：" + script}
    if iface == "钉钉" and not (params.get("path")):
        return {"ok": False, "error": "钉钉需要 params.path（要发的文件），否则脚本参数绑定会失败"}
    cmd = [PWSH, "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", script]
    if params.get("path"): cmd += ["-Path", params["path"]]
    if dry: cmd += ["-DryRun"]
    log("RUN " + iface + "/" + action + (" [dry]" if dry else "") + " " + json.dumps(params, ensure_ascii=False))
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, creationflags=0x08000000, text=True, encoding="utf-8", errors="replace", timeout=180)
    record("run", iface + "/" + action, p.returncode == 0, (time.time() - t0) * 1000,
           {"dry": dry}, ev=ev,
           why=("dry" if dry else "") + (("rc=%d" % p.returncode) if p.returncode else ""))
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    ok = (p.returncode == 0)
    log(("OK  " if ok else "FAIL ") + iface + "/" + action + " rc=" + str(p.returncode))
    return {"ok": ok, "rc": p.returncode, "out": out[-4000:]}

# ==== 加固①：单 worker 串行队列 + 全局单调 epoch ====
_Q = queue.Queue()
# 2026-12-05：/healthz 的队列口径（只读两个计数，不碰文件/视觉/UIA，实测 <5ms）。
#   _Q 里的 job 有两类：① _task_run 派进来的（带 tid）——同一件事已经作为 TASKS 记录算进 active；
#                       ② 直接 serial() 的端点（/input、/icons、/locate、/locate2、启动预热）——没有 TASKS 记录。
#   只把 ② 里「已入队、还没被 worker 取走」的部分加到 active 上，同一件事才不会算两遍。
_QLOCK = threading.Lock()
_QEXTRA = {"other": 0}
# C1（review-2 2026-12-07）：/input、/icons、/locate、/locate2 这些直接 serial() 的动作没有 TASKS 记录，
# 排空原来一律数不到——/shutdown 0.05s 就退，正在动的界面动作被 os._exit 砍断且一行记录都没有。
# 这里按 seq 在册：入队即登记（state=queued），worker 取出时置 running + started_at，finally 里删。
# 排空靠它数「在飞的界面动作」，到点没跑完的照样子写一行 kind=request（见 _request_drain_record）。
_QLIVE = {}   # seq -> {seq, tag, tid, state, t_in, started_at, age}（读写都要持 _QLOCK）
# 2026-12-12 fix-batch3b S1：age（秒）= 现在 - t_in，读取时由 _qlive_rows() 刷新并写回册子。
#   为什么要它：worker 一旦死/卡，这条假 running 会一直挂在册子里，而原来册子只记 t_in、没有任何
#   输出把「挂了多久」算出来——看板只看到「有一条在跑」，看不出它已经挂了两分钟还是两小时。
# m7（review-3）：判「被砍断」原来只看「记录这一刻还在不在册」——worker 在记录前后的几毫秒里跑完，
# 就会被记成 cut_by_exit，而实际上它是排空等到了的。这里让 worker 出册时盖一个**结束时刻**戳，
# 排空按「结束时刻 ≤ 退出时刻」判 finished，其余才按在册状态判 cut/没轮到。
_QDONE = {}   # seq -> 结束时刻（time.time()；读写都要持 _QLOCK，只留最近 120s）
EPOCH = {"n": 0, "at": "", "why": "", "pid": os.getpid()}
_EP_LOCK = threading.Lock()
_SEQ = itertools.count(1)

# 2026-12-12（execute-2 节点 1a12a1ca）：视觉链无界等待的硬闸。
#   现场读数（上一棒 temp + 本轮 /healthz）：14:04 重启后队列积 20 个 job、jobs.running=0，
#   日志里从 14:06:52 起只有「SER 入队 … 前面 M 个（串行等待）」，一条「SER 开始」都没有 ——
#   单 worker 线程已经死/卡死，serial() 里 job["ev"].wait() 就永远不返回，/icons 200s 后仍是 0 字节。
#   两道闸：
#     ① worker 抗 BaseException，不许再静默死亡（死过一次就没人复活它）；线程真死了 _spawn_worker 补一个；
#     ② wait 有界，到点抛 SerialTimeout，端点把它翻成 reason=no_response（视觉层没应答），
#        并把这条 job 标 abandon —— worker 之后活过来也不许再替已经放弃的调用方动手。
#   阈值依据（本轮实测，见 report-2.md A 节）：正常一次 /vision 视觉调用实测 1.34/1.92/2.10s（预热后），
#   重启前含 worker 重热的上沿 11.02s；按上沿 ≈12s × 5 = 60s 作默认（队列里还可能排着别的活）。
#   环境变量 SPINE_SER_WAIT_S 可覆盖（探针.py 用同一个变量 +15s 余量）。
SER_WAIT_S = max(30.0, float(os.environ.get("SPINE_SER_WAIT_S") or 0) or (5.0 * 12.0))


class SerialTimeout(Exception):
    """串行 job 超过 maxtime 还没回执：worker 死了，或者卡在一次视觉调用里"""

    def __init__(self, tag, wait_s):
        self.tag = tag
        self.wait_s = wait_s
        Exception.__init__(self, "视觉链 %ds 未应答（%s 没回执）" % (int(wait_s), tag))

    def receipt(self):
        return {"ok": False, "reason": "no_response", "tag": self.tag,
                "why": "视觉链 %ds 未应答（%s 没回执：串行 worker 无响应）" % (int(self.wait_s), self.tag)}


_WORKER = {"t": None}


def _spawn_worker():
    """起（或复活）唯一的串行 worker：线程死了才补一个，绝不并存第二个（两只手会打架）。"""
    t = _WORKER.get("t")
    if t is not None and t.is_alive():
        return t
    t = threading.Thread(target=_worker_loop, name="spine-serial-worker", daemon=True)
    _WORKER["t"] = t
    t.start()
    return t


def _bump_epoch(why):
    with _EP_LOCK:
        EPOCH["n"] += 1
        EPOCH["at"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
        EPOCH["why"] = why
        return EPOCH["n"]


def _worker_loop():
    """全程只有一个线程碰手/碰状态：队列里一个个来，出日志 SER 排队/开始/完成"""
    while True:
        try:
            job = _Q.get()
        except BaseException as e:      # 队列本身出错也不许把唯一 worker 带走
            log("SER 取队列出错（worker 继续活着）：%r" % (e,))
            continue
        if job.get("abandon"):
            # 调用方已经等超时放弃（serial 里的硬闸）：这条不许再跑 —— 别在别人收尾后再动手。
            with _QLOCK:
                _QLIVE.pop(job["seq"], None)
                if not job.get("tid"):
                    _QEXTRA["other"] = max(0, int(_QEXTRA["other"]) - 1)
            _Q.task_done()
            job["ev"].set()
            log("SER 跳过 seq=%d %s（调用方已超时放弃，不执行）" % (job["seq"], job["tag"]))
            continue
        try:
            # 2026-12-05：出队即结算 —— ① 非任务 job：/healthz 的「未取走」计数减一；
            #                        ② 任务 job：给任务记 started_at（真正的开始执行时刻）。
            # C1：③ 两条都在册里记「已经开工」——排空靠 started_at 分「没轮到」和「跑到一半」。
            with _QLOCK:
                _lv = _QLIVE.get(job["seq"])
                if _lv is not None:
                    _lv["state"] = "running"
                    _lv["started_at"] = time.time()
                if not job.get("tid"):
                    _QEXTRA["other"] = max(0, int(_QEXTRA["other"]) - 1)
            if job.get("tid"):
                _task_mark_started(job["tid"])
            waited = time.time() - job["t_in"]
            if waited >= 0.02:
                log("SER 排队 seq=%d %s 等了 %dms（单 worker，前面还有活）" % (job["seq"], job["tag"], int(waited * 1000)))
            log("SER 开始 seq=%d %s 队列剩 %d" % (job["seq"], job["tag"], _Q.qsize()))
            t0 = time.time()
            r = job["fn"]()
            job["box"]["r"] = r
            ms = int((time.time() - t0) * 1000)
            ep = _bump_epoch(job["tag"]) if job["mut"] else EPOCH["n"]
            job["box"]["epoch"] = ep
            log("SER 完成 seq=%d %s %dms epoch=%d" % (job["seq"], job["tag"], ms, ep))
        except BaseException as e:
            # 2026-12-12（execute-2）：原来只接 Exception —— SystemExit/KeyboardInterrupt 之流
            # 会把这条唯一 worker 直接带走，之后所有端点排队到天荒地老（本轮的 20 条积压就是这么来的）。
            job["box"]["e"] = e
            log("SER 失败 seq=%d %s %r" % (job["seq"], job["tag"], e))
        finally:
            _t_fin = time.time()
            with _QLOCK:
                _QLIVE.pop(job["seq"], None)      # C1：跑完（或抛异常）即出册，排空据此判「这条已结束」
                _QDONE[job["seq"]] = _t_fin        # m7：出册时刻留戳，排空按「结束时刻」判 finished
                if len(_QDONE) > 512:              # 只留最近的一段，长跑服务不攒内存
                    _cut = _t_fin - 120.0
                    for _k in [k for k, v in _QDONE.items() if v < _cut]:
                        _QDONE.pop(_k, None)
            _Q.task_done()
            job["ev"].set()


def serial(fn, tag, mut=False, tid=None, maxtime=None):
    """把一个活丢进单 worker 队列，等它跑完 -> (结果, epoch)；异常原样抛回调用方

    tid：这条 job 属于哪条 TASKS 记录（/task 派进来的才有）。/healthz 靠它避免
    「任务表里算一次、队列里再算一次」的重复计数；没有 tid 的直接调用（/input 等）才进 _QEXTRA。
    C1：入队即在 _QLIVE 里挂个号（state=queued），worker 取出时改成 running —— 排空时
    「在飞的界面动作」就靠这本册子数，没有 TASKS 记录的动作（/input /icons /locate…）也算在内。
    """
    job = {"seq": next(_SEQ), "tag": tag, "fn": fn, "mut": bool(mut), "tid": tid,
           "ev": threading.Event(), "box": {}, "t_in": time.time(), "abandon": False}
    depth = _Q.qsize()
    with _QLOCK:
        _QLIVE[job["seq"]] = {"seq": job["seq"], "tag": tag, "tid": tid, "state": "queued",
                              "t_in": job["t_in"], "started_at": None, "age": 0.0}
        if not tid:
            _QEXTRA["other"] = int(_QEXTRA["other"]) + 1
    _spawn_worker()          # 线程已经死了就补一个（只补死的，不并存）
    _Q.put(job)
    if depth:
        log("SER 入队 seq=%d %s 前面 %d 个（串行等待）" % (job["seq"], tag, depth))
    wait_s = SER_WAIT_S if maxtime is None else float(maxtime)
    if not job["ev"].wait(wait_s):
        # 2026-12-12 fix-batch3b S1：超时＝放弃（abandon），并且**必须留一条能查的账**——
        # 原来只写「SER 超时」，读日志的人看不出是哪个 job、挂了多久、什么时候进的队。
        # 三个读数固定带上：job 名、已等秒数、入册时刻（队列剩多少 / worker 活没活是附注）。
        job["abandon"] = True
        job["ev"].set()
        _aged = max(0.0, time.time() - float(job["t_in"]))
        _in_at = time.strftime("%H:%M:%S", time.localtime(job["t_in"]))
        with _QLOCK:
            _QLIVE.pop(job["seq"], None)
        log("LATE-TIMEOUT seq=%d %s 等了 %.1fs（入册 %s，age=%.1fs；队列剩 %d，worker alive=%s）"
            "—— 已出册并标 abandon，调用方拿到 no_response，不再继续等"
            % (job["seq"], tag, wait_s, _in_at, _aged, _Q.qsize(),
               bool(_WORKER.get("t") is not None and _WORKER["t"].is_alive())))
        raise SerialTimeout(tag, wait_s)
    box = job["box"]
    if "e" in box:
        raise box["e"]
    return box.get("r"), box.get("epoch", EPOCH["n"])

PANEL_HTML = '''<!doctype html><meta charset=utf-8><title>反射台</title>
<style>body{font-family:system-ui;background:#0f1420;color:#e6eefc;margin:24px}
button{background:#1d2a44;color:#e6eefc;border:1px solid #35507d;border-radius:8px;padding:8px 14px;margin:4px;cursor:pointer}
button:hover{background:#274067}pre{background:#0b1018;padding:12px;border-radius:8px;overflow:auto;max-height:60vh}</style>
<h2>反射台（本机 8811）</h2>
<div id=btns></div><h3>输出</h3><pre id=out>点上面按钮</pre>
<script>
const TOKEN='__SPINE_TOKEN__';
function ah(b){const h={'Content-Type':'application/json'};if(TOKEN)h['Authorization']='Bearer '+TOKEN;return h}
async function j(u,b){const r=await fetch(u,b?{method:'POST',headers:ah(b),body:JSON.stringify(b)}:{});return await r.text()}
async function load(){const s=JSON.parse(await j('/status'));const d=document.getElementById('btns');
 d.innerHTML=Object.keys(s.interfaces).map(function(k){return '<button data-k="'+k+'">'+k+' · dry</button>'}).join('');
 d.querySelectorAll('button').forEach(function(b){b.onclick=function(){run(b.getAttribute('data-k'))}});
 document.getElementById('out').textContent=JSON.stringify(s,null,2)}
async function run(k){document.getElementById('out').textContent='跑 '+k+' ...';
 const t=await j('/run',{interface:k,action:'run',params:{},dry:true});document.getElementById('out').textContent=t;load()}
load()
</script>'''

_SY2 = None
def _sy2():
    """懒加载 脊髓2（常驻进程只加载一次，避免每次重开 Python 再加载模型）

    C4（review-3）：这是 脊髓2.py 的唯一加载点，进程内只跑一次、也不进 sys.modules，
    原来翻它一个字节 /version 一点反应都没有。这里按「真正 exec 的那份字节」算 sha256 并登记
    （_reg_dyn → 模块指纹.register_loaded_file），磁盘值由 snapshot 每次现读。
    """
    global _SY2
    if _SY2 is None:
        import hashlib
        import importlib.util
        p = os.path.join(SPINE_DIR, "脊髓2.py")   # C4：同上，沙箱只加载自己那份
        with open(p, "rb") as f:
            src = f.read()
        _sha = hashlib.sha256(src).hexdigest()
        spec = importlib.util.spec_from_file_location("sy2", p)
        m = importlib.util.module_from_spec(spec)
        exec(compile(src, p, "exec"), m.__dict__)
        _reg_dyn("脊髓2", p, _sha, "进程内只加载一次（exec 私有命名空间，不进 sys.modules）")
        _SY2 = m
    return _SY2


# ==== 视觉层（2026-12-05 起：模型搬进独立 worker 进程）====
# 2026-11-29 T5 的原设计是「核心进程里加载一次模型，之后 /vision 只付推理」。2026-12-05 节点
# 069c0b31 把它改成进程分离：YOLO+OCR 归 视觉进程.py，核心只在收到 /vision 时通过回环 HTTP 问它。
# 为什么：视觉栈会崩、会吃 2.9GB 显存，和调度/锁/回执同进程时，模型一崩服务就一起死；
# 分进程后核心私有提交量能压回 <300MB，worker 空闲自退把内存还给系统。
# 回滚开关：SPINE_VISION_MODE=inproc（把模型装回核心进程，会重新吃掉核心的内存预算，仅救急用）。
# 关预热用 SPINE_VISION_PREWARM=0（worker 模式下=启动时不预先拉起 worker，第一次 /vision 现拉）。
_VISION_KEY = "_spine_vision_locate_v1"      # 与 目标.py 的 _VISION_KEEP 同一个 key：认的是同一份模块
_VISION_LOCK = threading.Lock()              # 一次只跑一张，避免两个请求同时抢 CUDA
_VISION_PREWARM = {"done": False, "ms": None, "why": "", "dev": None, "ocr_dev": None, "at": None}

_VISION_TIER_FILE = os.path.join(BASE, "视觉档位.json")   # 2026-12-05 C7：档位落盘，看门重启也保持


def _vision_tier_from_file():
    """读 视觉档位.json（{"mode": "worker"|"inproc"}）。返回 (mode, 状态)。

    状态：ok / missing / bad:<异常> / bad_mode:<值>。只认这两个值，别的值一律当坏文件（不猜）。
    """
    try:
        with open(_VISION_TIER_FILE, "r", encoding="utf-8-sig") as f:
            j = json.load(f)
    except FileNotFoundError:
        return "", "missing"
    except Exception as e:
        return "", "bad:" + repr(e)[:80]
    m = str((j or {}).get("mode") or "").strip().lower()
    if m in ("worker", "inproc"):
        return m, "ok"
    return "", "bad_mode:" + m[:20]


def _resolve_vision_mode():
    """档位解析（2026-12-05 C7）：环境变量 > 视觉档位.json > 默认 worker。

    为什么落文件：看门.ps1 / 反射线守护.ps1 / 反射服务-重启.ps1 都用 `pythonw 反射服务.py` 拉起，
    不传环境变量（WMI Win32_Process.Create 也不继承调用方环境）。回滚只写环境 = 下一次自愈重启
    就悄悄变回 worker，回滚不持久。文件在默认之前：`pythonw 反射服务.py` 重启后仍是文件里的档位；
    环境变量只在手工调试时临时压过文件。返回 (mode, 来源, 说明)。
    """
    env = (os.environ.get("SPINE_VISION_MODE") or "").strip().lower()
    if env in ("worker", "inproc"):
        return env, "env", ""
    note = ""
    if env:
        note = "环境变量 SPINE_VISION_MODE=%r 非法，继续读文件" % (env,)
    fm, fst = _vision_tier_from_file()
    if fm:
        return fm, "file", note
    if fst != "missing":
        note = (note + "；" if note else "") + "视觉档位.json 不可用（%s）" % (fst,)
    return "worker", "default", note


VISION_MODE, VISION_MODE_SRC, _VISION_TIER_NOTE = _resolve_vision_mode()

# ==== 2026-12-05 C1：把 BLAS 线程池压到 1（20 核 × 32MB = 608MB 私有提交）====
# 本机 20 核，`import numpy` 会让 OpenBLAS 按核数预留缓冲：实测核心 private 9.8MB→658MB
# （19×32MB 匿名提交 + 8MB 杂项，probe_private.py 按 AllocationBase 聚合），而核心只是被
# 读屏/脊髓统 带着 import 了 numpy，并不跑 BLAS 重活。压到 1 线程后 private 18.3MB。
# inproc 回滚档不压——那一档模型真在核心进程里跑，压了会拖慢 OCR。
# worker 子进程在 _vw_spawn 里显式去掉这三个变量，不继承这个限制（OCR/YOLO 仍用多线程）。
_THREAD_CAP = {}
if VISION_MODE != "inproc":
    for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        if not (os.environ.get(_k) or "").strip():
            os.environ[_k] = "1"
            _THREAD_CAP[_k] = "1"

# 2026-12-05：worker 档下核心进程装一道 import 闸——任何遗漏的路径想在本进程 import
# torch/ultralytics（模型 1.3GB + CUDA 上下文）都直接失败，而不是悄悄把模型拖回来。
# 实测有 `/task` 子路径绕开 vision_locate 的守卫（`_测试_t12_H3` 系列），逐条堵不如堵根。
if VISION_MODE != "inproc":
    class _NoVisionModels(object):
        _BLOCK = ("torch", "ultralytics")

        def find_spec(self, fullname, path=None, target=None):
            if fullname.split(".")[0] in self._BLOCK:
                # 谁想装模型：留一行调用栈，回归里出问题时能直接指到那条路径
                try:
                    import traceback as _tb
                    _st = " <- ".join("%s:%s" % (f.name, f.lineno) for f in _tb.extract_stack()[-6:-1])
                    log("拦下本进程 import %s（%s）" % (fullname, _st))
                except Exception:
                    pass
                raise ImportError("worker 档：核心进程不加载 %s（视觉模型在视觉 worker 里，"
                                  "SPINE_VISION_MODE=inproc 可回滚）" % fullname)
            return None

    import sys as _sys_hook
    if not any(getattr(f, "__name__", "") == "_NoVisionModels" for f in _sys_hook.meta_path):
        _sys_hook.meta_path.insert(0, _NoVisionModels())

# 2026-12-05 第三轮 m7：这两行在 import 期产生，那时 --log-file 还没解析，LOG 仍是默认的
# 生产路径 —— 副本会因此往生产的 反射日志.txt 里写一行「视觉档位=」。改为先攒字符串，
# main() 里 LOG 换成 --log-file 之后再落盘（副本的日志就只写自己的）。
_BOOT_LOG_NOTE = ""
if _VISION_TIER_NOTE:
    _BOOT_LOG_NOTE += "档位解析：" + _VISION_TIER_NOTE + "\n"
_BOOT_LOG_NOTE += ("视觉档位=%s（来源 %s，配置文件 %s，BLAS 线程上限 %s）"
                   % (VISION_MODE, VISION_MODE_SRC, _VISION_TIER_FILE,
                      (",".join(sorted(_THREAD_CAP)) or "未压（inproc）")))


def _vision_mod():
    """懒加载 视觉定位.py（固定 sys.modules key，目标.py 里 _mod_by_path 认同一个 key）"""
    m = sys.modules.get(_VISION_KEY)
    if m is not None:
        return m
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location(_VISION_KEY, os.path.join(HERE, "视觉定位.py"))
    m = _ilu.module_from_spec(spec)
    m.__name__ = _VISION_KEY
    spec.loader.exec_module(m)
    sys.modules[_VISION_KEY] = m
    return m


# ==== 视觉 worker 客户端（2026-12-05 节点 069c0b31）====
# worker 归 视觉进程.py 管；核心不 import 模型、不碰 torch。拉起用 DETACHED_PROCESS +
# CREATE_NEW_PROCESS_GROUP：worker 不挂在核心的进程树里，核心重启/被杀都不带走它，
# 重启后先问 /health，已在跑就直接复用（不重复加载模型、不重复占显存）。
_VW = {
    # 2026-12-07 fix-5（D）：视觉 worker 端口也随 BASE 走。生产 BASE → 8812（行为不变）；
    # 非生产 BASE（SPINE_BASE 指向副本/沙箱）→ 0 = 不起 worker，绝不抢生产的 8812。
    # 副本真要自己跑视觉，显式给 SPINE_VISION_PORT=<自己的端口>。
    "port": int(os.environ.get("SPINE_VISION_PORT") or (8812 if IS_PROD_BASE else 0)),
    # 默认 cpu：两档实测 CPU 档 p95 1545ms / 峰值 2157MB，GPU 档 6057ms / 2968MB
    # （OCR 本就在 CPU 跑，GPU 档只用上 YOLO，却多占 800MB 显存还慢 3.9 倍）。要 GPU 设 SPINE_VISION_DEV=cuda。
    "dev": (os.environ.get("SPINE_VISION_DEV") or "cpu").strip().lower(),
    "script": os.path.join(HERE, "视觉进程.py"),
    "spawn_lock": threading.Lock(),          # 只让一个线程去拉起，避免并发拉起两个 worker
    "proc": None, "pid": None, "ready": False, "seen_dev": None,
    "restarts": 0,                            # /metrics 的 spine_vision_worker_restarts_total（只增）
    "last_err": "", "last_spawn_at": 0.0,
}
if _VW["dev"] not in ("cuda", "cpu"):
    _VW["dev"] = "cpu"
VW_COLD_TIMEOUT = float(os.environ.get("SPINE_VISION_COLD_TIMEOUT") or 90.0)   # 冷启：模型加载 + CUDA
VW_HOT_TIMEOUT = float(os.environ.get("SPINE_VISION_HOT_TIMEOUT") or 10.0)     # 热启：进程在、还在加载

# ==== 2026-12-08（review-3 m1）：worker 端口与「谁的 worker」====
# 判 7 假绿的根因：端口只认 IS_PROD_BASE，不认 --port。影子实例（--port 8831、SPINE_BASE 指到
# 副本）只要 BASE 是生产，就把自己算成 8812 —— 它 _vw_ensure 问到的、/metrics 数到的都是**生产
# 那只 worker**，于是影子实例 worker_up=1，其实本进程从没拉起过任何 worker。
# 两条口径一起改：
#   ① 端口：显式 SPINE_VISION_PORT 最高；否则只有「生产 BASE 且本服务就是 8811」才算 8812；
#      其余（副本/影子实例）= 0，不起 worker、不碰 8812。
#   ② 归属：拉起时写一份归属记录（worker pid + BASE + port + 拉它的 core pid，落在 temp），
#      之后「答话的 worker 是不是我的」只认这份记录 —— pid 对得上、BASE/port 一致、且记录的
#      core 是本进程（或那只 core 已死 = 上一轮留下的，可接管）。数端口上有人，不算 up。
_VW_CLAIM = {"worker_pid": 0, "base": "", "port": 0, "core_pid": 0, "at": 0.0, "mode": ""}


def _vw_claim_path(port=None):
    import tempfile
    _p = int(port if port is not None else (_VW.get("port") or 0))
    return os.path.join(tempfile.gettempdir(), "spine_vw_owner_%d.json" % _p)


def _vw_claim_write(worker_pid=0, core_pid=None):
    """拉起成功后落归属记录（本进程 = core）。写失败不影响拉起，只记日志。

    core_pid 只在「接管一只别人拉起、那人已死的 worker」时保留原值：
    接管要把真话留下（from=adopted:<原 core>），不能改写成自己拉起的（review-3 m1）。
    """
    _VW_CLAIM.update({"worker_pid": int(worker_pid or 0), "base": BASE,
                      "port": int(_VW.get("port") or 0),
                      "core_pid": int(core_pid) if core_pid else os.getpid(),
                      "at": time.time(), "mode": str(_VW.get("spawn_mode") or "")})
    try:
        with open(_vw_claim_path(), "w", encoding="utf-8") as f:
            json.dump(dict(_VW_CLAIM, base=BASE), f, ensure_ascii=False)
    except Exception as e:
        log("视觉 worker 归属记录写失败（判定会退化成「不认」）：%r" % (e,))


def _vw_claim_read():
    try:
        with open(_vw_claim_path(), "r", encoding="utf-8") as f:
            j = json.load(f)
        if isinstance(j, dict) and int(j.get("worker_pid") or 0):
            return j
    except Exception:
        pass
    return None


def _vw_claim_reconcile(wait_s=10.0):
    """把 claim 里的 worker_pid 对齐到「真正答话的 worker」。

    2026-12-08（review-3 m1 补）：`spawn_pinned` / 起程序 这类拉起方式拿到的是**启动器**的 pid，
    worker 自己会再起一只（实测 claim=60268，8812 上答话/监听的是 56932），
    于是 `_vw_owns_worker` 判「答话 pid ≠ 归属记录」→ owned=0，视觉整块报 down。
    起后轮询 worker /health 取它自报的 pid，对不上就改 claim（判 7 的 pid 归属只能靠这个 pid）。
    """
    if not _VW.get("port"):
        return 0
    end = time.time() + float(wait_s)
    while time.time() < end:
        try:
            j = json.loads(_vw_get_text("/health", timeout=1.5, token=_vw_token()) or "{}")
        except Exception:
            j = {}
        try:
            wp = int((j or {}).get("pid") or 0)
        except Exception:
            wp = 0
        if wp > 0:
            cl = _vw_claim_read() or {}
            if int(cl.get("worker_pid") or 0) != wp:
                _keep = int(cl.get("core_pid") or 0)
                log("视觉 worker claim 对账：启动器 pid=%s → worker 自报 pid=%d（原 core=%s）"
                    % (cl.get("worker_pid"), wp, _keep))
                _vw_claim_write(wp, core_pid=(_keep if _keep and _keep != os.getpid() else None))
            _VW["pid"] = wp
            return wp
        time.sleep(0.3)
    return 0


def _vw_owns_worker(h):
    """「这是本 BASE、由本服务拉起的那个 worker」的唯一判据。返回 (owned, why)。

    owned 为假时调用方一律按 up=0 处理 —— 端口上有人答话也不认。
    """
    if not isinstance(h, dict) or not h.get("ok"):
        return False, "worker 没答 /health"
    try:
        hpid = int(h.get("pid") or 0)
    except Exception:
        hpid = 0
    if hpid <= 0:
        return False, "worker /health 没给 pid"
    cl = _vw_claim_read()
    if not cl:
        return False, "没有归属记录：端口 %s 上的 worker 不是本服务拉起的" % (_VW.get("port"),)
    if int(cl.get("port") or 0) != int(_VW.get("port") or 0):
        return False, ("归属记录 port=%s 与本服务 %s 不一致"
                       % (cl.get("port"), _VW.get("port")))
    if str(cl.get("base") or "").lower() != BASE.lower():
        return False, ("归属记录 BASE=%s 与本服务 %s 不一致"
                       % (cl.get("base"), BASE))
    if int(cl.get("worker_pid") or 0) != hpid:
        return False, ("答话的 pid=%d 不是本服务记录的 %d（端口被别的 worker 占了）"
                       % (hpid, int(cl.get("worker_pid") or 0)))
    ccore = int(cl.get("core_pid") or 0)
    if ccore and ccore != os.getpid() and _task_pid_alive(ccore):
        return False, ("归属记录的 core_pid=%d 还活着（那是另一个服务实例的 worker）" % ccore)
    _take = (ccore != os.getpid())
    # 2026-12-08（review-3 m1 补）：把「这只 worker 是本服务拉起的，还是接管上一只死掉的 core 的」摊开说。
    # 接管是有意保留的（worker 是 DETACHED 进程，不接管就每重启一次多背一份 1.7GB），但接管的那只
    # 是**旧 core 拉起的**，旧 core 一死它自己也会退 —— 判 7 取证时要认 worker_from=spawned，
    # 别把 adopted 当成「本服务拉起」。
    _VW["worker_from"] = ("adopted:%d" % ccore) if _take else "spawned"
    return True, ("pid=%d BASE=%s port=%d core=%d%s  from=%s"
                  % (hpid, cl.get("base"), int(_VW.get("port") or 0), os.getpid(),
                     ("（接管上一只 core=%d）" % ccore) if _take else "",
                     _VW["worker_from"]))


def _vw_settle_port(serve_port):
    """服务起来后调一次：按「本服务监听端口 + BASE」定 worker 端口（判 7 的前半）。"""
    _exp = 0
    try:
        _exp = int(os.environ.get("SPINE_VISION_PORT") or 0)
    except Exception:
        _exp = 0
    if _exp:
        _port, _why = _exp, "SPINE_VISION_PORT=%d（显式指定，最高优先）" % _exp
    elif IS_PROD_BASE and int(serve_port) == 8811:
        _port, _why = 8812, "生产 BASE 且本服务 --port 8811 → 8812"
    else:
        _port, _why = 0, ("非生产实例（BASE=%s，--port=%d）且未给 SPINE_VISION_PORT → worker 关闭，不碰 8812"
                          % (BASE, int(serve_port)))
    _VW["port"] = int(_port)
    _VW["port_why"] = _why
    log("视觉 worker 端口定档 port=%d（%s）" % (_VW["port"], _why))
    return _VW["port"]


def _vw_url(path):
    return "http://127.0.0.1:%d%s" % (int(_VW["port"]), path)


def _vw_get(path, timeout=1.0, token=None):
    req = urllib.request.Request(_vw_url(path))
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _vw_post(path, body, timeout=120.0, token=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(_vw_url(path), data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # 2026-12-06 fix-4（C1）：worker 的 draining 503 是「它在主动排空」，不是故障——
        # 原样把 body（draining/err/retry_after_s）带回给调用方，绝不当成 call_failed 去重启 worker。
        try:
            j = json.loads(e.read().decode("utf-8"))
        except Exception:
            raise
        if isinstance(j, dict):
            j["_http"] = int(getattr(e, "code", 0) or 0)
            j["_retry_after"] = (e.headers or {}).get("Retry-After") if e.headers else None
        else:
            raise
        return j


def _vw_token():
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _vw_get_text(path, timeout=1.0, token=None):
    """GET 一个文本端点（/metrics 是 Prometheus 文本，不是 JSON）。"""
    req = urllib.request.Request(_vw_url(path))
    if token:
        req.add_header("X-Spine-Token", token)
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _parse_prom(text):
    """把 Prometheus 文本解析成 (plain, labels)：plain[name]=值，labels[name][标签原文]=值。

    只关心 `name value` 与 `name{action="x"} 1` 两种形状，注释行跳过。
    """
    plain, labels = {}, {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            lhs, val = line.rsplit(" ", 1)
            val = float(val)
        except ValueError:
            continue
        lhs = lhs.strip()
        if "{" in lhs:
            name, rest = lhs.split("{", 1)
            tag = rest.split("}", 1)[0]
            labels.setdefault(name.strip(), {})[tag] = val
        else:
            plain[lhs] = val
    return plain, labels


def _vw_metrics_fields(timeout=0.6):
    """取 worker `/metrics` 里那套判据字段。返回 dict，取不到返回 None。

    2026-12-07 fix-5（review-3 C2）：聚合行必须取 worker **自己判据**的那个值。
    `/health` 的 `rss` 是工作集（ws），而 worker 判据是 `max(ws, private)`，
    它只以 `spine_vision_rss_bytes` 的名字出现在 `/metrics` 上——所以这里读 /metrics，
    不再从 `/health.rss` 取（两个端点两套名字，读串就是 1.87 倍误差）。
    """
    try:
        txt = _vw_get_text("/metrics", timeout=timeout, token=_vw_token())
    except Exception as e:
        _VW["metrics_err"] = repr(e)[:120]
        return None
    plain, labels = _parse_prom(txt)
    if not plain:
        return None
    fields = {}
    for k in ("spine_vision_rss_bytes", "spine_vision_peak_bytes",
              "spine_vision_budget_bytes", "spine_vision_over_budget_total"):
        if k in plain:
            fields[k.replace("spine_vision_", "")] = int(plain[k])
    _la = "none"
    for tag, v in (labels.get("spine_vision_last_action") or {}).items():
        if v and 'action="' in tag:
            _la = tag.split('action="', 1)[1].split('"', 1)[0] or "none"
    fields["last_action"] = _la
    return fields


def _vw_health(timeout=0.8):
    """GET /health（免 token）。返回 dict 或 None；顺带刷新 _VW 里的 pid/ready/dev。"""
    try:
        j = _vw_get("/health", timeout=timeout)
        if isinstance(j, dict) and j.get("ok"):
            # 只记「看到了什么档位」，不覆盖 _VW["dev"]（那是拉起参数：worker 空闲自退后
            # 仍要按配置的档位重新拉起，不能被上一只 worker 的档位粘住）
            _VW.update({"pid": j.get("pid"), "ready": bool(j.get("ready")),
                        "seen_dev": j.get("dev") or _VW.get("seen_dev"), "last_err": ""})
            return j
    except Exception as e:
        _VW["last_err"] = "%s: %s" % (type(e).__name__, str(e)[:120])
    _VW["ready"] = False
    return None


def _vw_spawn():
    """拉起 worker：默认经 WMI（父进程=WmiPrvSE，不继承核心 job）并绑 P 核；失败回退直连 Popen。"""
    exe = sys.executable or "python"
    env = dict(os.environ)
    # 2026-12-05 C1：核心为了省 608MB 把 BLAS 压到 1 线程，worker 要真算（YOLO/OCR），
    # 所以只把「我们刚注入的那几个变量」摘掉，让她/调试时显式设的值照旧继承。
    for _k in _THREAD_CAP:
        env.pop(_k, None)
    env.update({"SPINE_VISION_DEV": _VW["dev"], "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    cmd = [exe, _VW["script"], "--port", str(int(_VW["port"])), "--dev", _VW["dev"],
           "--token-file", TOKEN_FILE]

    flags = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    # 2026-12-05 C3：核心若由看门用 WMI `Win32_Process.Create` 拉起，自身落在一个带 CPU 限速的 job 里，
    # 子进程会继承这个 job —— 实测同一份代码、同一台机：WMI 树里的 worker 单发 7.2–8.7s、加载 15s；
    # 从普通进程 Popen 的 worker 单发 1.5–1.7s、加载 4.3–4.7s（差 4–5 倍，跟模型代码无关）。
    # CREATE_BREAKAWAY_FROM_JOB 让 worker 跳出继承的 job；job 不允许 breakaway 时 Popen 抛 OSError(5)，
    # 那就退回原 flags（不因为加速手段失败而不拉起）。跳没跳记进 _VW["broke_job"]，/health 与日志可见。
    _kw = dict(cwd=HERE, close_fds=True, stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    # 2026-12-05（第二轮 C-CPU）：先挂起建进程 → 绑 P 核 → 再 Resume。
    # 实测同一份 worker 代码：创建时就带 P 核亲和性 = 预热 4 468ms / p95 2165ms；
    # 创建后（哪怕在 import torch 之前）再绑 = 394–419ms/3M 循环；不绑 = 8035ms p95。
    # 因为降速标记在 CreateProcess 那一刻就贴上了，晚一步只救回一半。
    p = None
    # 2026-12-05（第三轮 C-CPU/冷启）：让 worker 不再是核心的子进程。
    # 核心经 工具\起程序.py（WMI Win32_Process.Create）拉起 _spawn_pinned.py，再由它「挂起→绑 P 核→Resume」
    # 建 worker。worker 的父进程变成 WmiPrvSE：不继承核心那条链的 job（job.in_job 应为 false），
    # 也不吃核心链的调度降速；亲和性仍在解释器启动前生效。
    # 开关：SPINE_VISION_SPAWN=direct 可强制回直连（回滚用）；失败一律回退直连，不影响拉起。
    if os.environ.get("SPINE_VISION_SPAWN", "direct").strip().lower() == "wmi":
        try:
            import tempfile
            _pidf = os.path.join(tempfile.gettempdir(), "spine_vw_%d.json" % int(_VW["port"]))
            try:
                os.remove(_pidf)
            except OSError:
                pass
            _inner = [exe, os.path.join(HERE, "_spawn_pinned.py"), "--pidfile", _pidf, "--cwd", HERE,
                      "--env", "PYTHONUTF8=1", "--env", "PYTHONIOENCODING=utf-8"]
            for _k in _THREAD_CAP:
                _inner += ["--unset", _k]
            _inner += ["--"] + cmd
            _qc = os.path.join(os.path.dirname(HERE), "起程序.py")
            _r = subprocess.run([exe, _qc] + _inner, cwd=HERE, capture_output=True, text=True, timeout=90)
            _pid = None
            for _ in range(80):                      # 最多等 8s 拿 pid（WMI+解释器启动 1–2s）
                try:
                    with open(_pidf, "r", encoding="utf-8") as _f:
                        _pid = int(json.load(_f).get("pid") or 0)
                    break
                except Exception:
                    time.sleep(0.1)
            if not _pid:
                raise OSError("WMI 拉起未回 pid（rc=%s out=%s err=%s）"
                              % (_r.returncode, (getattr(_r, "stdout", "") or "")[:80],
                                 (getattr(_r, "stderr", "") or "")[:80]))
            _VW["spawn_mode"] = "wmi+pinned(pid=%d)" % _pid
            _VW.update({"pid": _pid, "proc": None, "last_spawn_at": time.time(), "broke_job": None})
            _vw_claim_write(_pid)
            log("视觉 worker 拉起 pid=%d port=%d dev=%s 方式=%s（父进程=WmiPrvSE，不继承核心 job）"
                % (_pid, int(_VW["port"]), _VW["dev"], _VW["spawn_mode"]))
            return True
        except Exception as _e:
            _VW["spawn_mode"] = "wmi 失败回退: %s" % (str(_e)[:50],)
            log("视觉 worker WMI 拉起失败，回退直连：%s" % (str(_e)[:160],))
    try:
        from _spawn_pinned import spawn_pinned
        proc, _mask = spawn_pinned(cmd, cwd=HERE, env=env)
        _VW["spawn_mode"] = "pinned(0x%X)" % _mask if _mask else "pinned(no-mask)"
        log("视觉 worker 拉起 pid=%d port=%d dev=%s 方式=%s"
            % (proc.pid, int(_VW["port"]), _VW["dev"], _VW["spawn_mode"]))
        _VW.update({"pid": proc.pid, "proc": proc, "last_spawn_at": time.time()})
        _vw_claim_write(proc.pid)
        _vw_claim_reconcile()      # 拉起器 pid ≠ worker 自报 pid：改 claim（review-3 m1）
        return proc
    except Exception as _e:
        _VW["spawn_mode"] = "Popen(回退: %s)" % (str(_e)[:60],)
        log("视觉 worker 绑核拉起失败，回退普通 Popen：%s" % (str(_e)[:120],))
    try:
        p = subprocess.Popen(cmd, creationflags=flags | 0x01000000, **_kw)   # | CREATE_BREAKAWAY_FROM_JOB
        _VW["broke_job"] = True
    except OSError as _e:
        _VW["broke_job"] = False
        _VW["breakaway_err"] = "%s: %s" % (type(_e).__name__, str(_e)[:80])
        p = subprocess.Popen(cmd, creationflags=flags, **_kw)
    _VW.update({"proc": p, "pid": p.pid, "last_spawn_at": time.time()})
    _vw_claim_write(p.pid)
    log("视觉 worker 拉起 pid=%d port=%d dev=%s 跳出job=%s%s"
        % (p.pid, int(_VW["port"]), _VW["dev"], _VW.get("broke_job"),
           "" if _VW.get("broke_job") else "（%s）" % (_VW.get("breakaway_err") or "—")))
    return p


def _vw_kill():
    pid = _VW.get("pid")
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/F", "/PID", str(int(pid))],
                       capture_output=True, timeout=10)
    except Exception:
        try:
            (_VW.get("proc") or None) and _VW["proc"].kill()
        except Exception:
            pass
    _VW.update({"ready": False, "proc": None})


def _vw_restart(reason):
    """失败链用：杀掉现有 worker（若在）再拉起一次，计数 +1。"""
    _vw_kill()
    _VW["restarts"] = int(_VW.get("restarts") or 0) + 1
    log("视觉 worker 重启 #%d（%s）" % (_VW["restarts"], str(reason)[:160]))
    try:
        _vw_spawn()
        return True
    except Exception as e:
        _VW["last_err"] = "spawn: %r" % (e,)
        log("视觉 worker 拉起失败：%r" % (e,))
        return False


def _vw_ensure(cold_timeout=None, hot_timeout=None):
    """确保 worker 在且模型就绪。返回 (ok, why)。

    热启动（进程在答 /health、但 ready=false）等 hot_timeout；冷启动（根本没在跑）等 cold_timeout。
    已在跑且 ready 的直接复用——核心重启后不会重复加载模型。
    """
    # fix-5（D）：副本隔离档（端口 0）不起 worker、也不去碰生产的 8812。
    if int(_VW.get("port") or 0) <= 0:
        return False, "视觉 worker 关闭（非生产 BASE 且未给 SPINE_VISION_PORT=0 以外的端口）"
    cold_timeout = VW_COLD_TIMEOUT if cold_timeout is None else float(cold_timeout)
    hot_timeout = VW_HOT_TIMEOUT if hot_timeout is None else float(hot_timeout)
    j = _vw_health()
    _own, _ownwhy = _vw_owns_worker(j)
    if _own and j.get("ready"):
        return True, "reuse"
    with _VW["spawn_lock"]:
        j = _vw_health()                      # 双检：等锁期间别的线程可能已经拉起
        _own, _ownwhy = _vw_owns_worker(j)
        if _own and j.get("ready"):
            return True, "reuse"
        if j is not None and not _own:
            # 2026-12-08（review-3 m1 补）：先看是不是「claim 里的 pid 记错了」——拉起方式拿到的是
            # 启动器 pid，worker 自报的是另一个 pid。只有归属记录本来就是本 BASE + 本端口、
            # 且 core 是本进程或已死的上一只时，才对账（影子实例的 claim 落在别的端口，进不来）。
            _cl = _vw_claim_read() or {}
            _cc = int(_cl.get("core_pid") or 0)
            _lineage = (str(_cl.get("base") or "").lower() == BASE.lower()
                        and int(_cl.get("port") or 0) == int(_VW.get("port") or 0)
                        and (_cc == os.getpid() or (_cc > 0 and not _task_pid_alive(_cc))))
            if _lineage and _vw_claim_reconcile(2.0) > 0:
                j = _vw_health()
                _own, _ownwhy = _vw_owns_worker(j)
                if _own and j.get("ready"):
                    return True, "reuse"
        if j is not None and not _own:
            # 2026-12-08（review-3 m1）：端口上有人答话、但不是本服务拉起的那个 → 不认、也不重复拉起。
            # 旧行为是把它当自己的、直接 reuse（影子实例判 7 假绿就是这么来的）。
            _VW["last_err"] = ("端口 %s 上的 worker 不是本服务的（%s）：不认，也不重复拉起"
                               % (_VW.get("port"), _ownwhy))
            log("视觉 worker 不认：" + _VW["last_err"])
            return False, _VW["last_err"]
        p0 = _VW.get("proc")
        _alive = p0 is not None and p0.poll() is None
        if j is None and not _alive:
            try:
                _vw_spawn()
            except Exception as e:
                _VW["last_err"] = "spawn: %r" % (e,)
                return False, _VW["last_err"]
            deadline, why, budget = time.time() + cold_timeout, "cold", cold_timeout
        elif j is None:
            # 2026-12-05 C3：进程活着、只是还没开始监听。旧代码在这里会**再 spawn 一个**，
            # 于是「拉起→1s 内没监听→再拉」循环（日志里 38528 被反复替换就是这个）。
            deadline, why, budget = time.time() + cold_timeout, "cold", cold_timeout
        else:
            deadline, why, budget = time.time() + hot_timeout, "loading", hot_timeout
        while time.time() < deadline:
            time.sleep(0.25)
            j = _vw_health()
            _own, _ownwhy = _vw_owns_worker(j)
            if _own and j.get("ready"):
                # 2026-12-05 C4：warmup_ms = 本次「拉起→就绪」实际等了多久（复用已有 worker 记 0）。
                # 只用于回执/健康检查报数，不参与任何判定。
                _VW["warmup_ms"] = int((time.time() - (_VW.get("last_spawn_at") or time.time())) * 1000)
                _VW["ready_at"] = time.time()
                return True, why
            # 2026-12-05.22：worker 自己退了就别傻等满 90s——端口被占/加载崩溃时
            # 进程会立刻 exit，这一条把「不可用」从 90s 压到 1s 级，回执才来得及给 unavailable。
            p = _VW.get("proc")
            if p is not None and p.poll() is not None:
                _VW["last_err"] = "worker 进程已退出（rc=%s，%s）" % (p.returncode, why)
                _VW["proc"] = None
                return False, _VW["last_err"]
        _VW["last_err"] = "worker 未在 %.0fs 内就绪（%s）" % (budget, why)
        return False, _VW["last_err"]


def _vw_call(payload):
    """POST /vision。成功返回 worker 的 JSON；失败记 last_err 并回 None。"""
    try:
        return _vw_post("/vision", payload, timeout=120.0, token=_vw_token())
    except Exception as e:
        _VW["last_err"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        return None


def _vision_unavailable(t0, why):
    return {"ok": False, "vision": "unavailable",
            "err": ("视觉 worker 不可用：" + str(why or "未知原因"))[:300],
            "ms": int((time.time() - t0) * 1000), "via": "worker", "matches": [],
            "box": None, "box_why": "worker_unavailable", "locate_ms": None,
            "dev": _VW.get("dev"), "worker_pid": _VW.get("pid")}


def _vision_warming(t0, phase, why=""):
    """2026-12-05 C4：冷/热启动时立刻回这个（毫秒级），调用方按 retry_after_ms 重试。

    旧行为是 /vision 在 _vw_ensure 里挂到模型就绪（冷启上限 90s），调用方既不知道「在预热」
    也不知道该等多久，只能按自己的超时判失败——C3 的端到端 33.6s 有一半是这么来的。
    warming 不写 err 味道的失败：ok=false + vision="warming"，调用方重试即可。
    """
    spawned = _VW.get("last_spawn_at") or 0.0
    waited = int((time.time() - spawned) * 1000) if spawned else 0
    return {"ok": False, "warming": True, "vision": "warming", "phase": phase,
            "retry_after_ms": 1000,
            "err": "视觉 worker 正在预热（%s，已等 %dms，就绪后重试即可）" % (phase, waited),
            "ms": int((time.time() - t0) * 1000), "via": "worker", "matches": [],
            "box": None, "box_why": "warming", "locate_ms": None,
            "dev": _VW.get("dev"), "worker_pid": _VW.get("pid"),
            "warmup_ms": _VW.get("warmup_ms"), "why": why}


_VW_BOOT = {"t": 0.0, "thread": None, "why": ""}   # warming 期间后台拉起 worker（只保留一条）


def _vw_boot_async():
    """把「拉起 + 等到就绪」挪到后台，让 warming 的调用方不需要占着线程等 90s。

    返回 (是否已在启动, 说明)。进程已拉起但没就绪 → 只起等待线程；没进程 → 先 spawn 再等。
    spawn 抛异常/返回假 → 返回 (False, 原因)，由调用方回 unavailable（case_unavailable 就走这条）。
    """
    th = _VW_BOOT.get("thread")
    p = _VW.get("proc")
    if p is not None and p.poll() is None:
        if th is not None and th.is_alive():
            return True, "loading"
        _VW_BOOT.update({"t": time.time(), "why": "loading"})
        t = threading.Thread(target=_vw_boot_wait, name="spine-vision-wait", daemon=True)
        _VW_BOOT["thread"] = t
        t.start()
        return True, "loading"
    if th is not None and th.is_alive():
        return True, "starting"
    try:
        sp = _vw_spawn()
    except Exception as e:
        _VW["last_err"] = "spawn: %r" % (e,)
        return False, _VW["last_err"]
    if not sp:
        return False, (_VW.get("last_err") or "worker 拉起失败")
    _VW_BOOT.update({"t": time.time(), "why": "cold"})
    t = threading.Thread(target=_vw_boot_wait, name="spine-vision-wait", daemon=True)
    _VW_BOOT["thread"] = t
    t.start()
    return True, "cold"


def _vw_boot_wait():
    """后台等 worker 就绪（沿用 _vw_ensure 的冷启预算）；失败只记 last_err，不抛。"""
    try:
        ok, why = _vw_ensure()
    except Exception as e:
        ok, why = False, repr(e)[:200]
    if not ok:
        _VW["last_err"] = str(why)[:200]
    log("视觉 worker 后台预热 %s（%s）" % ("ok" if ok else "失败", str(why)[:160]))


def _vision_job(body):
    """POST /vision 的分派：默认走 worker；SPINE_VISION_MODE=inproc 时走进程内旧路径（回滚用）。"""
    if VISION_MODE == "inproc":
        return _vision_job_inproc(body)
    return _vision_job_worker(body)


_CORE_WAIT = {"at": 0.0, "v": 30.0}   # 核心侧等待上限（档位键 core_vision_wait_s）的 5s 缓存


def _core_vision_wait_default():
    """默认等待上限：档位文件 `core_vision_wait_s`，缺省 30s（5s TTL，改文件不用重启核心）。"""
    now = time.time()
    if (now - _CORE_WAIT.get("at", 0.0)) >= 5.0:
        v = None
        try:
            with open(_VISION_TIER_FILE, "r", encoding="utf-8-sig") as f:
                v = (json.load(f) or {}).get("core_vision_wait_s")
        except Exception:
            v = None
        try:
            v = float(v)
            if v <= 0:
                v = None
        except Exception:
            v = None
        _CORE_WAIT["v"] = 30.0 if v is None else min(v, 300.0)
        _CORE_WAIT["at"] = now
    return float(_CORE_WAIT["v"])


def _core_vision_wait_s(body):
    """本次请求的等待上限：body.core_vision_wait_s 覆盖 > 档位键 > 30s（夹到 0.1–600）。"""
    v = (body or {}).get("core_vision_wait_s")
    try:
        v = float(v)
    except Exception:
        v = None
    if v is None or v <= 0:
        v = _core_vision_wait_default()
    return max(0.1, min(v, 600.0))


def _vision_retry_after_s(res, j):
    """worker 让等多久：优先 Retry-After 头 / body.retry_after_s；缺省 ready_wait_s 剩余。"""
    v = None
    if isinstance(res, dict):
        if res.get("_retry_after"):
            v = res.get("_retry_after")
        elif res.get("retry_after_s") is not None:
            v = res.get("retry_after_s")
    try:
        v = float(str(v).strip())
        if v > 0:
            return v
    except Exception:
        pass
    rw = 30.0
    try:
        rw = float((j or {}).get("ready_wait_s") or 30.0)
    except Exception:
        rw = 30.0
    age = time.time() - float(_VW.get("last_spawn_at") or 0.0)
    if age < rw:
        return max(1.0, rw - age)
    return 1.0


def _vision_wait_timeout(t0, waited, why, j=None):
    """等满上限仍没拿到结果：回 ok:false，err 写「已等待 X.Xs：<worker 原话>」。

    2026-12-07 fix-5（review-3 C1）：窗口内不再「毫秒级回 warming」——调用方看到的就是等满之后的
    真实结论，且 err 里带秒数和 worker 原话，不再只有一句「正在预热」。
    """
    return {"ok": False, "warming": True, "vision": "warming", "phase": "timeout",
            "retry_after_ms": 1000,
            "err": ("已等待 %.1fs：%s" % (waited, str(why or "worker 未就绪")))[:300],
            "waited_ms": int(waited * 1000),
            "ms": int((time.time() - t0) * 1000), "via": "worker", "matches": [],
            "box": None, "box_why": "wait_timeout", "locate_ms": None,
            "dev": _VW.get("dev"), "worker_pid": _VW.get("pid"),
            "warmup_ms": _VW.get("warmup_ms"), "ready": bool((j or {}).get("ready")),
            "wait_s": round(waited, 3), "why": why}


def _vision_job_worker(body):
    """客户端：确保 worker 在 → POST /vision → 原样返回。

    2026-12-07 fix-5（review-3 C1/D2）：窗口（冷启/加载/增长回收 draining）内不再立刻把
    ok:false 抛给调用方。改成「等到就绪 / 按 Retry-After 退避重试」，总等待上限
    `core_vision_wait_s`（body 覆盖 > 档位键 > 30s）；超时才回 ok:false（err 带已等待秒数 +
    worker 原话）。等待只占本请求线程（_VISION_LOCK 内），/health 走快路径一直是 200。
    """
    t0 = time.time()
    text = str(body.get("text") or "").strip()
    if not text:
        return {"ok": False, "err": "需要 text", "ms": 0, "via": "worker"}
    # 锁语义与 inproc 完全一致：预热没完等 12s（等模型就绪），预热完了只等 0.3s → 直接回 busy。
    _wait = 12.0 if not _VISION_PREWARM.get("done") else 0.3
    if not _VISION_LOCK.acquire(timeout=_wait):
        return {"ok": False, "busy": True, "err": "视觉层正忙（上一帧还没跑完）",
                "ms": int((time.time() - t0) * 1000), "via": "worker"}
    res = None
    try:
        payload = {"text": text, "window_title": body.get("window_title") or None,
                   "box": body.get("box") or None,
                   "budget_ms": int(body.get("budget_ms") or 2500),
                   "topk": int(body.get("topk") or 5)}
        wait_budget = _core_vision_wait_s(body)
        t_enter = time.time()
        restarted = False
        why_last = "worker 未就绪"
        j = None
        while True:
            j = _vw_health(timeout=0.4)
            if j and j.get("ready"):
                res = _vw_call(payload)
                if isinstance(res, dict) and res.get("draining"):
                    # worker 在增长回收 draining：它自己安排重启前奏，不是 call_failed。
                    # 按 Retry-After 等，绝不在这里杀它（fix-4 C1 的教训）。
                    why_last = str(res.get("err") or "增长回收中")
                    nap = _vision_retry_after_s(res, j)
                    _VW["last_err"] = ""
                elif isinstance(res, dict) and int(res.get("_http") or 0) == 503:
                    # 模型未就绪：body 里有 worker 原话，照它等。
                    why_last = str(res.get("err") or "模型未就绪")
                    nap = _vision_retry_after_s(res, j)
                elif res is None:
                    _why = _VW.get("last_err") or "call_failed"
                    why_last = str(_why)
                    if restarted or not _vw_restart(_why):
                        return _vision_unavailable(t0, _VW.get("last_err") or _why)
                    restarted = True
                    _vw_boot_async()      # 重启后只为拉起；真正的等待在下一轮循环
                    why_last = "worker 已重启（%s），等它加载" % str(_why)[:80]
                    nap = 0.3
                else:
                    break                 # 拿到正常回执
            else:
                okb, whyb = _vw_boot_async()
                if not okb:
                    return _vision_unavailable(t0, whyb)   # 拉不起来才是 unavailable
                why_last = "worker 未就绪（%s）" % (whyb,)
                nap = 0.4
            left = wait_budget - (time.time() - t_enter)
            if left <= 0:
                return _vision_wait_timeout(t0, time.time() - t_enter, why_last, j)
            # 分片睡（≤5s）以便及时看到 worker 就绪；分片也夹在剩余预算内，绝不超上限。
            time.sleep(min(max(nap, 0.05), left, 5.0))
    finally:
        _VISION_LOCK.release()
    out = dict(res or {})
    out["ok"] = bool(out.get("matches"))
    out["ms"] = int((time.time() - t0) * 1000)    # 端到端（含拉起/排队/等待），不是 locate 自报的那一段
    out["locate_ms"] = (res or {}).get("locate_ms")
    out["via"] = "worker"
    out["box"] = (res or {}).get("box")
    out["box_why"] = (res or {}).get("box_why")
    return out


_VMS = {"at": 0.0, "j": None, "m": None}   # /metrics 视觉段的 1s 快照（避免每次请求都去问 worker）
# 债 service-events-metrics-ttl-race（2026-12-14）：TTL 判定 + 三次赋值原来不持锁，
# ThreadingHTTPServer 下并发 /metrics 会各自向 worker 发一次内层 HTTP 再互相覆写（惊群 + 结果撕裂）。
# 现在刷新权单飞：抢到锁的才算 TTL、进锁后再查一次（别人可能刚刷完），其余线程最多等 2s 拿新值。
_VMS_LOCK = threading.Lock()


def _spine_metrics_state():
    """/metrics 的常驻 pwsh 通道段（2026-12-09，节点 854e874d）。

    事实源是 序列.py 写的 运行/守护/pwsh通道.json——本进程不自己探进程、不自己计数，
    否则两份状态迟早分叉。读不到就报 up=0（＝没在线，序列层会回退短命 pwsh），不猜。
    读文件很便宜（几百字节），但 /metrics 会被压测，所以仍加 0.5s TTL。
    """
    _now = time.time()
    if (_now - _SPS.get("at", 0.0)) < 0.5 and _SPS.get("j") is not None:
        return _SPS["j"]
    with _SPS_LOCK:                      # 债 service-events-metrics-ttl-race：刷新单飞 + 进锁双检
        if (_now - _SPS.get("at", 0.0)) < 0.5 and _SPS.get("j") is not None:
            return _SPS["j"]
        j = None
        try:
            with open(os.path.join(BASE, "运行", "守护", "pwsh通道.json"), "r", encoding="utf-8") as f:
                j = json.load(f)
        except Exception:
            j = None
        if not isinstance(j, dict):
            j = {}
        out = {"up": 1 if j.get("up") else 0, "restarts": int(j.get("restarts_total") or 0),
               "pid": int(j.get("pid") or 0), "last_src": j.get("last_src") or j.get("why") or "",
               "last_used": j.get("last_used") or j.get("at") or "", "src": "file"}
        _SPS["j"] = out
        _SPS["at"] = _now
        return out


_SPS = {}
_SPS_LOCK = threading.Lock()


def _vision_metrics_state():
    """/metrics 的视觉段：如实报 worker 形态/存活/RSS/峰值/档位/重启次数/内存预算（没有 worker 就报 0）。

    2026-12-06（节点 1c753d90）：budget_bytes / over_budget_total / last_action 三项由 worker 透传
    （worker 自报，核心不自己算预算），聚合字段名走 spine_vision_worker_* 前缀。

    2026-12-07 fix-5（review-3 C2）：**取数端点统一到 worker `/metrics`**。原来 rss 读 /health.rss
    （工作集），而 worker 的判据是 max(ws, private)——两者可差 1.87 倍，聚合行会低估。现在
    rss/peak/budget/over_budget_total/last_action 全从 /metrics 的判据字段取；/health 只在
    /metrics 取不到时兜底（并显式标 metrics_src=health_fallback），两个端点都没有就报 0。
    `ws_bytes` 是新加的备查行（= /health.rss 工作集），不参与判据。
    """
    if VISION_MODE == "inproc":
        return {"mode": "inproc", "up": 1 if _VISION_PREWARM.get("done") else 0,
                "rss_bytes": 0, "peak_bytes": 0, "ws_bytes": 0,
                "dev": _VISION_PREWARM.get("dev") or _VW["dev"], "src": "inproc",
                "restarts": 0, "budget_bytes": 0, "over_budget_total": 0, "last_action": "none"}
    # 1s TTL：/metrics 会被压测（回归里 100 次 p95 <=30ms 门限），每次真去问 worker 会多一发 HTTP 往返。
    _now = time.time()
    if (_now - _VMS.get("at", 0.0)) >= 1.0:
        # 债 service-events-metrics-ttl-race：只让一个线程去问 worker（单飞），其余等它刷完再读。
        # 等不到（有别的线程正在刷超过 2s）就先用旧值——旧值有 j 时最坏只差一个刷新周期，
        # 没有 j 时也仍然按「没问到」报 0，不编造。
        if _VMS_LOCK.acquire(timeout=2.0):
            try:
                if (time.time() - _VMS.get("at", 0.0)) >= 1.0:
                    j_new = _vw_health(timeout=0.4)
                    m_new = _vw_metrics_fields(timeout=0.6) if j_new is not None else None
                    _VMS["j"] = j_new
                    _VMS["m"] = m_new
                    _VMS["at"] = time.time()
            finally:
                _VMS_LOCK.release()
    j = _VMS.get("j")
    m = _VMS.get("m") or {}
    _own, _ownwhy = _vw_owns_worker(j)
    if j is not None and not _own:
        # 2026-12-08（review-3 m1）：端口上有人答话，但不是本服务拉起的那个 worker。
        # 旧代码这里直接报 up=1（影子实例判 7 假绿）。现在如实报 up=0，并把判据一起给出来。
        return {"mode": "worker", "up": 0, "rss_bytes": 0, "peak_bytes": 0, "ws_bytes": 0,
                "dev": _VW.get("dev"), "restarts": int(_VW.get("restarts") or 0),
                "budget_bytes": 0, "over_budget_total": 0, "last_action": "none",
                "src": "not_mine", "worker_pid": int((j or {}).get("pid") or 0),
                "worker_base": BASE, "worker_port": int(_VW.get("port") or 0),
                "worker_owned": 0, "worker_from": "", "worker_why": _ownwhy}
    if j is None and not m:
        return {"mode": "worker", "up": 0, "rss_bytes": 0, "peak_bytes": 0, "ws_bytes": 0,
                "dev": _VW.get("dev"), "restarts": int(_VW.get("restarts") or 0),
                "budget_bytes": 0, "over_budget_total": 0, "last_action": "none",
                "src": "none", "worker_pid": 0, "worker_base": BASE,
                "worker_port": int(_VW.get("port") or 0), "worker_owned": 0, "worker_from": "",
                "worker_why": _ownwhy}
    j = j or {}
    _la = str(m.get("last_action") or j.get("last_action") or "none")
    if _la not in ("none", "alert", "downgrade", "restart"):
        _la = "alert"          # 旧 worker 没有这个字段 / 未来新增值：归到 alert，不发明新标签
    # 判据值优先；取不到 /metrics 时退回 /health 的 rss_bytes（= worker 自己算的 max(ws,private)），
    # 只有旧版 worker（既无 /metrics 又无 rss_bytes）才退回工作集 rss。
    # 2026-12-12 fix-batch3b S2：三个字节字段统一过 _sample_int —— 原来 int(x or 0) 把
    # None/非数折成 0（未知被显示成「真的没占用」）；现在未知原样 -1 并带 *_ok=0。
    if "rss_bytes" in m:
        _rss_raw, _src = m.get("rss_bytes"), "metrics"
    elif j.get("rss_bytes") is not None:
        _rss_raw, _src = j.get("rss_bytes"), "health.rss_bytes"
    else:
        _rss_raw, _src = j.get("rss"), "health.rss"
    _rss, _rss_ok = _sample_int(_rss_raw)
    _peak, _peak_ok = _sample_int(m.get("peak_bytes") if "peak_bytes" in m else j.get("peak"))
    _ws, _ws_ok = _sample_int(j.get("rss"))
    return {"mode": "worker", "up": 1, "rss_bytes": _rss, "rss_ok": _rss_ok,
            "peak_bytes": _peak, "peak_ok": _peak_ok,
            "ws_bytes": _ws, "ws_ok": _ws_ok,
            "dev": j.get("dev") or _VW.get("dev"), "src": _src,
            "restarts": int(_VW.get("restarts") or 0),
            # 2026-12-13 备注（issue observability-unknown-folded-to-zero）：这两条**故意不动**。
            # 口径文档 交接\脊髓-指标口径.md 第 193/195 行写明 peak/restarts/budget/over_budget
            # 「探不到也是 0，核心里没有 -1 通路，判未知看 spine_vision_probe_ok」；而且
            # `int(-1 or 0)` 得 -1（-1 是真值），本条不是把 -1 折成 0 的那种折叠点。
            "budget_bytes": int(m.get("budget_bytes") or j.get("budget_bytes") or 0),
            "over_budget_total": int(m.get("over_budget_total") or j.get("over_budget_total") or 0),
            "last_action": _la,
            "worker_pid": int(j.get("pid") or 0), "worker_base": BASE,
            "worker_port": int(_VW.get("port") or 0), "worker_owned": 1,
            "worker_from": _VW.get("worker_from") or "",
            "worker_why": _ownwhy}


def _vision_job_inproc(body):
    """POST /vision 的旧实现（模型在核心进程内）。只作为 SPINE_VISION_MODE=inproc 的回滚路径保留。

    注意：走这条路 = 模型重新装进核心进程，核心私有提交量会回到 1.3GB 级，破坏 <300MB 目标。
    """
    t0 = time.time()
    text = str(body.get("text") or "").strip()
    if not text:
        return {"ok": False, "err": "需要 text", "ms": 0, "via": "service"}
    # 预热还没完时排队等它（一次性 6–9s，总比让调用方退回本进程再冷启一遍划算）；
    # 预热完了就只等 0.3s —— 那说明上一帧还没跑完，直接回 busy 让调用方自己决定。
    _wait = 12.0 if not _VISION_PREWARM.get("done") else 0.3
    if not _VISION_LOCK.acquire(timeout=_wait):
        return {"ok": False, "busy": True, "err": "视觉层正忙（上一帧还没跑完）",
                "ms": int((time.time() - t0) * 1000), "via": "service"}
    try:
        m = _vision_mod()
        _wt = body.get("window_title") or None
        _bx, _bw = None, "no_window_title"
        r = m.locate(text, window_title=_wt, box=body.get("box") or None,
                     budget_ms=int(body.get("budget_ms") or 2500))
        # 把「到底截了哪块」带回回执：窗口没找对时，坐标对不上只能靠这个查。
        if _wt:
            try:
                _bx, _bw = m._box_of(_wt, None)
            except Exception:
                _bx, _bw = None, "box_of_failed"
    except Exception as e:
        return {"ok": False, "err": "视觉定位异常：" + repr(e)[:200],
                "ms": int((time.time() - t0) * 1000), "via": "service"}
    finally:
        _VISION_LOCK.release()
    out = dict(r or {})
    out["ok"] = bool(out.get("matches"))
    out["ms"] = int((time.time() - t0) * 1000)   # 端到端（含排队），不是 locate 自报的那一段
    out["locate_ms"] = (r or {}).get("ms")
    out["via"] = "service"
    out["box"] = _bx
    out["box_why"] = _bw
    return out


def _start_vision_prewarm():
    """后台预热视觉层：不阻塞服务就绪（健康检查立刻能过）。

    worker 模式（默认）：预热 = 拉起 worker 并等它 ready，核心进程自己不加载任何模型；
    inproc 模式（回滚）：原来的进程内 warmup。
    """
    if os.environ.get("SPINE_VISION_PREWARM", "1") == "0":
        log("视觉层预热已关（SPINE_VISION_PREWARM=0），第一次 /vision 会付冷启代价")
        return
    # fix-5（D）：副本隔离档（端口 0）不预热——否则副本一启动就去连/拉起 8812，抢生产的视觉帧。
    if int(_VW.get("port") or 0) <= 0:
        _VISION_PREWARM.update(done=True, ms=0, why="worker 关闭（副本隔离）")
        log("视觉层预热跳过：副本隔离档（SPINE_VISION_PORT=0），不占生产 8812")
        return
    if VISION_MODE != "inproc":
        def _run_w():
            t0 = time.time()
            try:
                ok, why = _vw_ensure()
            except Exception as e:
                ok, why = False, repr(e)[:200]
            _j = _vw_health(timeout=1.0) or {}
            _VISION_PREWARM.update(done=True, ms=int((time.time() - t0) * 1000),
                                   why=("ok" if ok else why),
                                   dev=_j.get("dev") or _VW["dev"],
                                   ocr_dev=_j.get("ocr_dev"),
                                   at=time.strftime("%Y-%m-%dT%H:%M:%S+08:00"))
            log("视觉 worker 预热 %s（%sms，pid=%s，dev=%s，OCR=%s）" % (
                _VISION_PREWARM["why"], _VISION_PREWARM["ms"], _j.get("pid") or _VW.get("pid"),
                _VISION_PREWARM["dev"], _VISION_PREWARM["ocr_dev"]))
        threading.Thread(target=_run_w, name="spine-vision-prewarm", daemon=True).start()
        return
    def _run():
        t0 = time.time()
        # 预热带 _VISION_LOCK：这时候来的 /vision 会排队等模型就绪（一次性 6s），
        # 而不是自己再加载一份（否则同一份 CUDA 上下文被两个线程同时初始化）。
        with _VISION_LOCK:
            try:
                _r = _vision_mod().warmup()
                why = "ok"
                _dev = (_r or {}).get("dev") or "?"
                _odev = (_r or {}).get("ocr_dev") or "?"
            except Exception as e:
                why = repr(e)[:200]
                _dev = "?"
                _odev = "?"
        _VISION_PREWARM.update(done=True, ms=int((time.time() - t0) * 1000), why=why,
                               dev=_dev, ocr_dev=_odev,
                               at=time.strftime("%Y-%m-%dT%H:%M:%S+08:00"))
        log("视觉层预热 %s（%sms，YOLO=%s，OCR=%s）" % (_VISION_PREWARM["why"], _VISION_PREWARM["ms"],
                                                      _dev, _odev))
    threading.Thread(target=_run, name="spine-vision-prewarm", daemon=True).start()


_CODE_YIELD_MS = None   # 闸门.MIN_USER_IDLE 的代码现值（毫秒），首次 _yield_gate 时记下


def _yield_gate():
    """让位闸：问她是不是在动键鼠。返回 (ok, why)。

    为什么在 Python 里自己判、不看 动作.ps1 的退出码：Assert-Gate 是 throw（退出码 1），
    和「动作本身就失败」分不开；rc==3 又只留给 STOP。硬凑退出码会让两个语义互相污染，
    所以 spawn 之前在这里问一次，拒了就不 spawn、回执自己写 refused（零字节输入）。
    判据只有一份：还是 闸门.py check()，这里不重写任何阈值。
    为什么 in-process（import 闸门）而不是 subprocess：省一次起进程（sync 路径上 ~120ms），
    而且打桩测试可以直接把 闸门.IDLE_FILE / SELFTEST_FILE / PERM / MINE 指到临时目录，
    不必起真窗口、发真键鼠。异常一律 fail-closed——闸判不了就当她在动。
    """
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 闸门 as _gate_mod
        # 2026-12-14 债 act-declared-only-policy-keys：yield_gate_ms 真接线。
        # 每次调用都按当前策略显式设（有值用值、没值恢复代码现值）：只设不还原，会在
        # 「策略改回默认/删掉」后把旧阈值留在进程里。阈值判据本身仍归 闸门.py。
        global _CODE_YIELD_MS
        try:
            if _CODE_YIELD_MS is None:
                _CODE_YIELD_MS = int(round(float(getattr(_gate_mod, "MIN_USER_IDLE", 4.0)) * 1000))
            _ms = _pos_int((_POLICY_RAW or {}).get("yield_gate_ms")) if POLICY_SRC == "file" else None
            _gate_mod.MIN_USER_IDLE = (_ms if _ms is not None else _CODE_YIELD_MS) / 1000.0
        except Exception:
            pass
        rc, why = _gate_mod.check()
        return (rc == 0), (why or "")
    except Exception as e:
        return False, "让位闸不可用（fail-closed）：%s" % e


def _input_job(body, ev=None):
    """真正调 动作.ps1 的活：spawn 前最后一刻再查一次 STOP（加固②）

    ev：端点（/input）开的动作句柄 —— 本函数在自己的每条出口上用 record(..., ev=ev) 收口，
    这样 start/end 同 trace、state 三态来自同一次判断（2026-12-13 service-events-*）。
    """
    act_name = str(body.get("action", "probe"))
    if act_name in MOVING and _stop_exists():
        log("INPUT-STOP 拦下 " + json.dumps(body, ensure_ascii=False) + "（STOP=" + STOPF + "）")
        record("input", act_name, False, 0, {"stopped": True, "why": "STOP 存在（注入前最后一次检查）"},
               ev=ev, why="STOP 存在（注入前最后一次检查）",
               gate={"verdict": "refused", "ms": 0, "target": "none"})
        return {"ok": False, "stopped": True, "why": "STOP 存在（注入前最后一次检查），没有产生任何动作"}
    # 2026-12-11（节点 c75e1c31，spec 第 1 条）：让位闸。只拦会动键鼠的动作——probe/ping 不发字节。
    if act_name in MOVING:
        _gt0 = time.time()
        _gok, _gwhy = _yield_gate()
        _gms = max(0, int((time.time() - _gt0) * 1000))
        _ghw = "none"
        if isinstance(ev, dict) and ev.get("target_hwnd"):
            _ghw = "hwnd:%d" % int(ev["target_hwnd"])
        if not _gok:
            log("INPUT-YIELD 让开 " + json.dumps(body, ensure_ascii=False) + "（" + _gwhy + "）")
            record("input", act_name, False, 0, {"refused": True, "why": _gwhy}, ev=ev,
                   why=_gwhy, gate={"verdict": "refused", "ms": _gms, "target": _ghw})
            return {"ok": False, "contract": "spine-receipt/1", "state": "refused",
                    "gate_target": "yield", "need_user": True, "used_gate": "yield",
                    "gate_reason": _gwhy, "reason": "yield_gate", "why": _gwhy,
                    "moved": False, "sent_bytes": 0, "stopped": False}
        if isinstance(ev, dict):
            ev["gate"] = {"verdict": "pass", "ms": _gms, "target": _ghw}
    act = [PWSH, "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "动作.ps1"), "-Action", act_name]
    for k, flag in (("x", "-X"), ("y", "-Y"), ("count", "-Count"), ("amount", "-Amount")):
        if body.get(k) is not None: act += [flag, str(body[k])]
    for k, flag in (("button", "-Button"), ("keys", "-Keys"), ("text", "-Text"), ("direction", "-Direction")):
        if body.get(k): act += [flag, str(body[k])]
    # 2026-11-24：text 不再明文进日志（可能是她打的字/隐私），只记长度 + sha256 前 12 位
    _lb = dict(body)
    if isinstance(_lb.get("text"), str):
        _t = _lb["text"]
        _lb["text"] = "<%d chars sha256:%s>" % (len(_t), hashlib.sha256(_t.encode("utf-8")).hexdigest()[:12])
    log("INPUT " + json.dumps(_lb, ensure_ascii=False))
    t0 = time.time()
    try:
        p = subprocess.run(act, capture_output=True, creationflags=0x08000000, text=True, encoding="utf-8", errors="replace", timeout=60)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "动作超时"}
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    stopped = (p.returncode == 3) or ('"stopped":true' in out.replace(" ", "").replace("\n", ""))
    # 2026-12-11：spawn 前判过一次闸，但闸是时变的（她可能正好在这 200ms 里碰了键鼠）。
    # 动作.ps1 最前面那行 Assert-Gate 会在这种情况下 throw，退出码 1 ——这里把它的输出翻回
    # refused，别让「让开」伪装成「动作失败」，否则上层会当成 bug 重试。
    # 2026-12-11 fix-2（m1）：判据不认原因文本。输入序列.ps1 的 Assert-Gate 已在 throw 前打
    # 固定标签 YIELD-GATE:，闸门.py 给的真实原因（「她 0.5 秒前还在动键鼠…」）跟在标签后面，
    # 靠四个旧关键字匹配会漏——那种情况下 rc=1 会被当成普通失败，回执缺 state/sent_bytes。
    # 三条并行认：固定标签、rc=1 + 闸关键字（兼容未带标签的旧副本）、Log-I 的 SKIP 行。
    _GATE_WORDS = ("让位闸拒绝", "允许操作已关闭", "闸门.py 调不通", "让位闸不可用")
    _gate_refused = ("YIELD-GATE:" in out) or (
        p.returncode == 1 and (any(s in out for s in _GATE_WORDS) or "SKIP  " in out))
    _el = body.get("element")
    if _el:
        try:
            import importlib.util as _il4
            _spe = _il4.spec_from_file_location("elem_fb3", os.path.join(HERE, "元素反馈.py"))
            _fbe = _il4.module_from_spec(_spe); _spe.loader.exec_module(_fbe)
            _fbe.record(_el, p.returncode == 0, "反射服务/input")
        except Exception:
            pass
    record("input", str(body.get("action", "probe")), p.returncode == 0, (time.time() - t0) * 1000,
           {"stopped": bool(stopped), "why": (out[-120:] if p.returncode else "")}, ev=ev,
           why=("STOP 存在（ps1 内）" if stopped else ("" if p.returncode == 0 else "rc=%d" % p.returncode)))
    r = {"ok": p.returncode == 0, "rc": p.returncode, "out": out[-2000:]}
    if stopped:
        r["stopped"] = True
    if _gate_refused:
        r["contract"] = "spine-receipt/1"
        r["state"] = "refused"
        r["gate_target"] = "yield"
        r["need_user"] = True
        r["used_gate"] = "yield"
        r["reason"] = "yield_gate"
        r["gate_reason"] = out[-400:]
        r["moved"] = False
        # 2026-12-11 fix-2（m1）：与 spawn 前那条 refused 回执同口径——拒绝就是零字节。
        # ps1 在 switch 之前 throw，Human-* 一个都没进；这里把读数写出来，别让上层去猜。
        r["sent_bytes"] = 0
    return r


def _run_job(body, ev=None):
    """界面脚本的活（careful 先 dry）：spawn 前也查 STOP，理由同 _input_job

    ev：端点开的动作句柄。careful 的 dry 预检**自己开一对**（它是一次真实的脚本调用），
    真跑那次用端点给的 ev 收口 —— 两条动作各自配对，不会出现「一对 start 两个 end」。
    """
    if _stop_exists():
        log("RUN-STOP 拦下 " + json.dumps(body, ensure_ascii=False)[:200])
        return {"ok": False, "stopped": True, "why": "STOP 存在（派活前检查），没有调任何界面脚本"}
    try:
        mode = str(body.get("mode") or "").lower()
        if mode in ("fast", "careful"):
            os.environ["SHRE_MODE"] = mode
        if os.environ.get("SHRE_MODE") == "careful" and not body.get("dry"):
            pre = run(body.get("interface", ""), body.get("action", ""), body.get("params") or {}, True)
            if not pre.get("ok"):
                return {"ok": False, "why": "careful：dry 检查没过，没真做", "dry": pre}
            r = run(body.get("interface", ""), body.get("action", ""), body.get("params") or {}, False,
                    ev=ev)
            r["careful_dry_ok"] = True
        else:
            r = run(body.get("interface", ""), body.get("action", ""), body.get("params") or {},
                    bool(body.get("dry")), ev=ev)
        if r is not None: r["mode"] = os.environ.get("SHRE_MODE", "fast")
    except subprocess.TimeoutExpired:
        r = {"ok": False, "error": "脚本超过 180 秒没结束"}
    except Exception as e:
        r = {"ok": False, "error": str(e)}
    return r


def _perceive_job(body):
    sy2 = _sy2()
    return sy2.perceive(float(body.get("seconds", 3)), float(body.get("every", 0.25)), body.get("kind"))


def _icons_job(body):
    sy2 = _sy2()
    t0 = time.time()
    boxes = sy2.from_icons(conf=float(body.get("conf", 0.25)), want=int(body.get("want", 40)))
    return {"ok": True, "count": len(boxes), "icons": boxes, "ms": int((time.time() - t0) * 1000)}


def _locate2_job(body):
    kind = body.get("kind"); tpl = body.get("template"); win = body.get("window")
    sy2 = _sy2()
    t0 = time.time()
    r = sy2.locate(kind=kind, tpl=tpl, window=win, models=body.get("models"))
    r["ms"] = int((time.time() - t0) * 1000)
    return r


def _locate_job(body):
    cmd = [sys.executable, os.path.join(HERE, "脊髓.py"), "find", body.get("shot"), body.get("template"), str(body.get("thresh", 0.8))]
    p = subprocess.run(cmd, capture_output=True, creationflags=0x08000000, text=True, encoding="utf-8", errors="replace", timeout=60)
    # 2026-11-20 红队 F8：脚本 rc=0 只说明"跑完了"，不代表"命中了"。把内层 ok 透出来。
    _out = (p.stdout or "").strip()
    _inner = None
    for _line in _out.splitlines():
        _line = _line.strip()
        if _line.startswith("{"):
            try:
                _inner = json.loads(_line)
            except Exception:
                _inner = None
    _ok = (p.returncode == 0) if _inner is None else (bool(_inner.get("ok")) and p.returncode == 0)
    return {"ok": _ok, "inner_ok": (None if _inner is None else _inner.get("ok")),
            "run_ok": p.returncode == 0, "out": _out, "err": (p.stderr or "").strip()[-500:]}


def _fix_owner_text(s):
    """HTTP 头是 latin-1 解码的：中文 owner 常被「UTF-8 字节按 latin-1 读出」→ 修回来"""
    try:
        return s.encode("latin-1").decode("utf-8")
    except Exception:
        return s


def _req_owner(handler, body):
    """t30：调用方零负担——owner 不传就用 X-Spine-Owner 头，再退到「调用方-<端口>」"""
    o = str((body or {}).get("owner") or "").strip()
    if o:
        return o
    h = _fix_owner_text((handler.headers.get("X-Spine-Owner") or "").strip())
    if h:
        return h
    try:
        return "调用方-%d" % int(handler.client_address[1])
    except Exception:
        return "调用方"


def _core_snap():
    """唯一的取数点：/health 与 /metrics 的 uptime/队列/任务数都从这里出（同源，不各算一套）。

    队列用 _Q.qsize()；任务数按同一份任务表一次读出（持锁），再分成「未终态」与「保留总数」。
    服务没有显式 running 状态：任务从提交到终态之前都记 queued，因此「执行中」也算 active。
    """
    with _TASK_LOCK:
        statuses = [str(v.get("status") or "") for v in TASKS.values()]
    active = sum(1 for s in statuses if s not in ("done", "failed"))
    # 2026-12-08（review-5 m1）：/health 的 tasks 必须是「在飞 job 数」，不能是 TASKS 表的保留数——
    # /job 提交的任务一个都不写 TASKS（那是 /task 动词的旧表），于是 3 条 job 在跑时它恒为 0，
    # 判 1 的「tasks 计数归零」成了永远成立的空断言。_JOBS 才是 /job 的在飞表（jobs.running 同源）。
    # TASKS 的旧数保留成 tasks_legacy（/metrics 的 spine_tasks_kept_total 还用它）。
    try:
        jobs_running = len(_JOBS)
    except Exception:
        jobs_running = 0
    return {"uptime_s": int(time.time() - T_START), "queue": _Q.qsize(),
            "tasks_total": len(statuses), "tasks_active": active,
            "jobs_running": jobs_running, "ts": time.time()}


# ==== 2026-12-05 健康探针 / 服务状态 / 优雅停机（节点 a29a9b51）====
# 为什么单独一段：intention 要的是「卡死/假死/崩溃能被自己发现并有序恢复，恢复过程不静默丢任务」。
# 这一段只做三件事，都不改任何既有回执：
#   ① GET /healthz —— 毫秒级快照（只读任务表 + 两个计数；不扫 owners、不碰视觉/UIA/psutil）
#   ② 服务状态.json —— 启动即写、每 5s 心跳（临时文件 + os.replace 原子替换）
#   ③ POST /shutdown —— 置 DRAINING（新工作回 503）→ 最多等 10s → 未完成的写 任务中断.jsonl → 退出


def _sleep_seconds(args, cap=3600.0):
    """__sleep__ 的秒数：认 {"seconds": N} / ["N"] / "N"；坏值按 1s，上限 1h（别把 worker 睡死一天）。"""
    v = None
    if isinstance(args, dict):
        v = args.get("seconds")
    elif isinstance(args, (list, tuple)) and args:
        v = args[0]
    elif isinstance(args, str):
        v = args
    try:
        s = float(v)
    except Exception:
        s = 1.0
    return max(0.0, min(s, cap))


try:
    import ctypes as _ct
    from ctypes import wintypes as _wt

    class _PMC(_ct.Structure):
        _fields_ = [("cb", _wt.DWORD), ("PageFaultCount", _wt.DWORD),
                    ("PeakWorkingSetSize", _ct.c_size_t), ("WorkingSetSize", _ct.c_size_t),
                    ("QuotaPeakPagedPoolUsage", _ct.c_size_t), ("QuotaPagedPoolUsage", _ct.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", _ct.c_size_t), ("QuotaNonPagedPoolUsage", _ct.c_size_t),
                    ("PagefileUsage", _ct.c_size_t), ("PeakPagefileUsage", _ct.c_size_t)]

    _k32 = _ct.WinDLL("kernel32", use_last_error=True)
    _psapi = _ct.WinDLL("psapi", use_last_error=True)
    _k32.GetCurrentProcess.restype = _wt.HANDLE
    _psapi.GetProcessMemoryInfo.argtypes = [_wt.HANDLE, _ct.POINTER(_PMC), _wt.DWORD]
    _psapi.GetProcessMemoryInfo.restype = _wt.BOOL
except Exception:      # 非 Windows / 结构建不起来：退化成「没有 rss 读数」，不拖慢 /healthz
    _ct = None
    _PMC = None
    _k32 = None
    _psapi = None


# ==== 2026-12-12 fix-batch3b S2：采样值「未知不折叠」的唯一格式化入口 ====
# 指标口径（指标.py，batch2）：采不到 = -1（未知），不是 0。但本文件里有几处把采样值
# 又做了一次数值运算/格式化（/1048576、round、int(x or 0)），-1 被折成 -0.0 / 0 ——
# 看板与告警看到的是「内存几乎为 0」，而不是「采样失败」。改法：所有这类输出都过这两个
# 函数，未知原样输出 -1 并同时给出 *_ok=0，不在每个调用点各写一遍 if。
UNKNOWN = -1          # 采样未知的哨兵值（与 指标.py 的 -1 同口径；0 是「真的没有」）


def _sample_mb(v, digits=1, nonzero=False):
    """字节采样 → MB，**未知不许折叠**。返回 (值, ok)。

    已知 → (round(v/1048576, digits), 1)；未知（None / 非数 / <0）→ (-1, 0)。
    旧写法 round(float(v or 0) / 1048576.0, 1) 把 -1 折成 -0.0。

    nonzero=True：<=0 也算未知。只给「本进程 RSS」这种物理上不可能为 0 的字段用——
    2026-12-13 追加：指标.py 盘上这份（_sample_process 里 except: pass、初值 0）字段读失败
    会留 rss_bytes=0 且 ok 仍 1，服务侧光看 ok 分不出「0 字节」和「没读到」。活着的进程
    RSS 不可能是 0，所以 0 只能是没采到，按 -1（未知）+ ok=0 报，不再折成 0.0 MB。
    指标.py 若恢复成 -1 口径，这条判断自然仍然成立（-1 走 <0 分支）。
    """
    try:
        n = None if v is None else float(v)
    except Exception:
        n = None
    if n is None or n < 0 or (nonzero and n <= 0):
        return UNKNOWN, 0
    return round(n / 1048576.0, digits), 1


def _sample_int(v):
    """整数采样值原样透传，未知不许折成 0。返回 (值, ok)。

    已知 → (int(v), 1)；未知（None / 非数 / <0）→ (-1, 0)。
    旧写法 int(x or 0) 把 None 折成 0（-1 因为是真值反而不折，两套语义混在一起）。
    """
    try:
        n = None if v is None else int(v)
    except Exception:
        n = None
    if n is None or n < 0:
        return UNKNOWN, 0
    return n, 1


def _proc_rss_mb():
    """当前进程 RSS（MB）。一次 Win32 调用（GetProcessMemoryInfo），失败回 None。

    2026-12-05 C4：看门的 RSS 预算维度此前接不上读数（/healthz 不带 rss，看门恒读 0）。
    这里只用已缓存的 ctypes 结构，不 import psutil、不扫进程、不抛异常——/healthz 仍是毫秒级。
    """
    try:
        pmc = _PMC()
        pmc.cb = _ct.sizeof(_PMC)
        if not _psapi.GetProcessMemoryInfo(_k32.GetCurrentProcess(), _ct.byref(pmc), pmc.cb):
            return None
        return round(pmc.WorkingSetSize / 1048576.0, 1)
    except Exception:
        return None


def _healthz_snap():
    """GET /healthz 的全部取数：只碰 TASKS 与 _Q 的两个计数，无子进程（<5ms）。
    唯一的一处读文件是 auth_state → _auth_read() 的 2 秒缓存（切 on/auto/off 不用重启），
    命中缓存时不开文件；首次/过期那一次读的是 2 字节的 spine-auth.txt。
    模式与来源出自同一次读（review-1 m1），所以 auth=… 与 auth_source=… 不会一真一旧。

    `sense` 块（2026-12-08 review-2 m2）由 感官.healthz_block() 给：只读标量、非阻塞取锁
    （锁被采样/压实占着时回上一份 + `stale:true`），所以这条口径不含它也不会被它拖慢。

    口径（写死在这里，别处不要再算一套）：
      active = TASKS 里 status 不在 done/failed 的条数（提交到终态之前都算 active，含排队与执行中）。
      queue  = active + _QEXTRA["other"]。
               _QEXTRA["other"] 是 _Q 里「已入队、还没被 worker 取走、且没有 TASKS 记录」的 job 数
               （/input、/icons、/locate、/locate2、启动预热这些直接 serial 的活）；
               有 TASKS 记录的 job 已经算在 active 里，不再加 —— 这就是「别重复计」。
      oldest_task_age_s = now - min(enqueued_at)，只看未完成任务；没有未完成任务时为 null。
    """
    now = time.time()
    with _TASK_LOCK:
        recs = list(TASKS.values())
    active = 0
    oldest = None
    for r in recs:
        if str(r.get("status") or "") in ("done", "failed"):
            continue
        active += 1
        t = r.get("enqueued_at")
        if t is None:
            continue
        try:
            t = float(t)
        except Exception:
            continue
        if oldest is None or t < oldest:
            oldest = t
    with _QLOCK:
        extra = int(_QEXTRA["other"])
    # 2026-12-12 fix-batch3b S1：串行队列里在册 job 的 age（秒）从这里看得到。
    #   live=在册条数（含带 tid 的），oldest_age_s=最老那条挂了多久（没活时为 null）。
    #   worker 卡死时 live>0 且 oldest_age_s 只增不减——这就是「有假 running 挂着」的读数。
    _live = _qlive_rows()
    _ages = [r["age"] for r in _live if isinstance(r.get("age"), float)]
    # 2026-12-08（review-2 m2）：`sense` 块就这一处取（感官.py::healthz_block 只读标量，
    # 拿不到锁回上一份并标 stale，所以 /healthz 仍是毫秒级、不阻塞）。
    if _SENSE is not None:
        try:
            sense = _SENSE.healthz_block()
        except Exception as e:
            sense = {"state": "error", "error": repr(e)[:200]}
    else:
        sense = {"state": "unavailable", "error": _SENSE_ERR}
    # 2026-12-12 fix-batch3b S2：rss 取不到时 rss_mb 仍是 null（不折成 0），另给 rss_ok=0——
    #   看门/告警看 rss_ok 就知道「这一格是没采到」而不是「进程内存真的很小」。
    _rss_mb = _proc_rss_mb()
    # 2026-12-13（节点 f0bda03d）：鉴权状态要在免 token 的探针上直接读得到——
    #   auth=模式、auth_source=env|file|default（default＝没有配置、按 on 兜底）、
    #   auth_escape=true 表示这次**没在拦**：auth ∈ {off, auto}（指挥者裁定 C1：auto 也是放行态，
    #   只能被显式点名，点名后同样打 ESCAPE）。三者出自 _auth_read() 的同一次读，不会互相打架；
    #   代价只有 2 秒缓存读（不是每次请求都开文件），毫秒级口径不变。
    _am, _asrc, _aesc = _auth_state()
    return {"ok": True, "pid": os.getpid(), "version": VERSION,
            "auth": _am, "auth_source": _asrc, "auth_escape": _aesc,
            "auth_banner": ("auth=%s%s" % (_am, " ESCAPE" if _aesc else "")),
            "uptime_s": round(now - T_START, 3),
            "queue": active + extra, "active": active,
            "oldest_task_age_s": (None if oldest is None else round(now - oldest, 3)),
            "serial": {"live": len(_live),
                       "oldest_age_s": (max(_ages) if _ages else None)},
            "rss_mb": _rss_mb,
            "rss_ok": (0 if _rss_mb is None else 1),
            "draining": bool(DRAINING), "ts": now,
            # fix-5（E）：预算与实测分开（实测在排空结束那一刻才填，未结束为 null）
            "drain_budget_s": _DRAIN_S,
            "drain_measured_s": _DRAIN_DONE.get("measured_s"),
            "sense": sense}


def _version_snap():
    """GET /version 的回执（2026-12-07 节点 ec8afb28）。

    ok 只表示「这个接口答成了」；一致与否看三处：
      version_file.match —— 本进程启动时读到的 VERSION 与磁盘当前值是否相同
      modules.ok         —— 启动时登记的每个关键模块，加载时刻 sha256 与磁盘当前 sha256 是否全同
      modules.mismatch   —— 不同步的模块数（要具体文件名就看 modules.items 里 match=false 的）
    这样 /healthz 的口径一点不动（看门/插件照旧），想判同源就来这里。
    """
    try:
        hz = _healthz_snap()
        up = hz.get("uptime_s")
    except Exception:
        up = round(time.time() - T_START, 3)
    if _MODFP is not None:
        try:
            mods = _MODFP.snapshot()
        except Exception as e:
            mods = {"ok": False, "error": repr(e)[:200], "count": 0, "match": 0,
                    "mismatch": 0, "items": []}
    else:
        mods = {"ok": False, "error": "模块指纹 导入失败：" + (_MODFP_ERR or "?"),
                "count": 0, "match": 0, "mismatch": 0, "items": []}
    # 2026-12-13（节点 f0bda03d）：/version 与 /healthz 报同一组鉴权字段（含来源）。
    _am, _asrc, _aesc = _auth_state()
    _ver_auth = {"mode": _am, "source": _asrc, "escape": _aesc}
    return {
        "ok": True,
        "api_version": "spine-version/1",
        "pid": os.getpid(), "port": PORT,
        "version": VERSION,
        "version_file": _ver_probe(),
        "started_at": STARTED_ISO, "uptime_s": up,
        "draining": bool(DRAINING),
        "auth": _ver_auth["mode"], "auth_source": _ver_auth["source"],
        "auth_escape": _ver_auth["escape"],
        # M3：三处都只给相对路径/目录名（免 token 接口不交绝对路径）
        "spine_dir": _pub_path(SPINE_DIR),
        "source_root": (os.path.basename(_MODFP.ROOT) if _MODFP is not None else ""),
        "modules": mods,
        "job": _job_inflight(),
        "ts": round(time.time(), 3),
    }


def _write_state():

    """服务状态文件：临时文件 + os.replace 原子写（看门随时读也不会读到半截 JSON）。"""
    d = {"pid": os.getpid(), "port": PORT, "version": VERSION,
         "started_at": STARTED_ISO, "updated_at": time.time(),
         # auth 报的是「是否真在强制校验」：只有 spine-auth.txt/SPINE_AUTH=on 才算 true（auto 只是准备着）
         "auth": auth_mode() == "on",
         "vision_mode": VISION_MODE, "vision_mode_src": VISION_MODE_SRC,
         "draining": bool(DRAINING)}
    p = STATE_FILE
    tmp = "%s.%d.%d.tmp" % (p, os.getpid(), threading.get_ident())
    try:
        _d = os.path.dirname(p)
        if _d:
            os.makedirs(_d, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
        os.replace(tmp, p)
        return True
    except Exception as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        log("服务状态写盘失败（%s）：%s" % (p, str(e)[:160]))
        return False


def _state_heartbeat(interval=5.0):
    """每 5s 刷新 updated_at；外部用「updated_at 多久没变」判状态文件是否还新鲜。"""
    while True:
        time.sleep(interval)
        _write_state()


_DRAIN_LOCK = threading.Lock()
# 排空窗口（秒）：判据 3 的「10s」从 /shutdown 那一刻算到端口关闭，而这条尾巴还有
# 0.4–0.7s（serve_forever 轮询 + server_close + os._exit）。
# 2026-12-05 M3 定 9.5 实测端口 10.23s 才关（review-2 M5 复现）；二轮把窗口收到 8.5，
# 给尾巴留 1.5s 余量——任务仍有 8.5s 收尾，被截断的照样写 interrupted，不再压判据。
# 三轮 m2：宽限与「端口关闭」解耦后，尾巴只剩 server_close + os._exit（实测 <0.3s），
# 宽限回到 9.0s：进行中任务拿满 9s 收尾，端口仍在 10s 内关（见 drain 实测）。
# fix-5（E）：9.0 是**预算**，不是实测。实测释放时长由 _drain_and_exit 量出来放进 _DRAIN_DONE，
# /shutdown 回执与 /healthz 都分开报（drain_budget_s / drain_measured_s），不再拿预算当读数。
_DRAIN_S = 9.0
# 2026-12-07 节点 ec8afb28：排空起点，用来算「还要等多久」→ 503 的 retry_after。
_DRAIN_T0 = 0.0
# fix-5（E）：实测口径（排空开始 → 端口真正关闭）。未完成时为 None，不拿预算顶。
_DRAIN_DONE = {"measured_s": None, "finished_at": None, "budget_s": _DRAIN_S}
# 排空之后「重新拉起 + 版本校验」的最坏预算（与 看门.ps1 的等端口释放/等起来对齐）。
_RESTART_BUDGET_S = 10


def _drain_retry_after():
    """排空期 503 的 Retry-After（秒）= 剩余排空窗口 + 重新拉起预算，**是上界不是承诺**。

    fix-5（E）：原来只有这一个数，读的人会以为「必须等这么久」，而真实窗口是「剩余排空 + 拉起」，
    两者脱钩。现在同时给下界（remaining）与上界（remaining + 10），并把 is_upper 写进回执；
    Retry-After 头继续用上界（保守、不会早于服务就绪）。
    """
    t0 = _DRAIN_T0 or time.time()
    left = max(0.0, _DRAIN_S - (time.time() - t0))
    return int(min(30, max(1, int(left + 0.999) + _RESTART_BUDGET_S)))


def _drain_active():
    """未完成任务数（与 /healthz 的 active 同口径，只数 TASKS）。"""
    with _TASK_LOCK:
        return sum(1 for v in TASKS.values()
                   if str(v.get("status") or "") not in ("done", "failed"))


def _qlive_rows(only_direct=False):
    """_QLIVE 的可观测视图：每条副本都带 age（秒，= 现在 - t_in），并写回册子。

    2026-12-12 fix-batch3b S1：册子原来只存 t_in，没有任何输出把「挂了多久」算出来。
    worker 死了/卡死时那条假 running 会一直挂在册子里，age 就是唯一能看出「它已经挂了两分钟」
    的读数（正常 job 的 age 是毫秒级，异常 job 的 age 只增不减）。
    only_direct=True 只回不带 tid 的（与 /healthz、排空同一口径：带 tid 的已算进 TASKS）。
    """
    now = time.time()
    out = []
    with _QLOCK:
        for v in _QLIVE.values():
            if only_direct and v.get("tid"):
                continue
            row = dict(v)
            try:
                row["age"] = round(max(0.0, now - float(v.get("t_in") or now)), 3)
            except Exception:
                row["age"] = None
            v["age"] = row["age"]
            out.append(row)
    return out


def _serial_inflight():
    """在飞的界面动作（serial 队列里：排队中 + worker 正在执行），每条带 age（秒）。

    只数不带 tid 的（/input /icons /locate /locate2 /启动预热…）——带 tid 的是 /task 派进来的，
    已经算进 _drain_active 的 active 里，两边都数就重复计数（与 /healthz 同一口径）。
    """
    return _qlive_rows(only_direct=True)


def _drain_serial():
    """C1：在飞的界面动作条数。排空必须数它——这些动作也在动键鼠/读屏，砍断等于半个动作留在界面上。"""
    return len(_serial_inflight())


# C1：排空要连 /job 一起算。runner 是独立子进程，原来的 _drain_active 只数 TASKS 内存表，
# 于是有 job 在跑时 /shutdown 照样 0.05s 退出，下一任服务把落盘 running 谎报成 interrupted。
# job 的等待单独封顶（_JOB_DRAIN_S < _DRAIN_S）：它本来就不会因服务退出而死，等太久白吃判据 4 的 15s。
_JOB_DRAIN_S = 6.0


def _drain_jobs():
    """本服务里还有 job 线程在跑的个数（0/1）。

    M4（review-2）：这里**只数本进程的 job 线程**（_JOB_RUNNING），不等运行锁——原 docstring
    写着「或它拉起的 runner 还握着运行锁」，实现从来没有查锁，读到的人会以为「排空 0 个 = 没活」。
    runner 是独立子进程，服务退出不影响它，所以本服务排空不替它等：孤儿 runner 由
    /version.job 的 lock_pid/lock_task_id 和下一任服务的 /job 判据交代（_drain_and_exit 里有一行备注）。
    """
    try:
        with _JOB_LOCK:
            tid = _JOB_RUNNING.get("task_id") or ""
        if not tid:
            return 0
        return 1
    except Exception:
        return 0


def _interrupt_unfinished(reason):
    """把还没终态的任务各写一行 JSONL（临时文件 + fsync 后 append，不靠进程退出的缓冲）。
    返回写入条数。tag 与 serial 的任务标签同构（task/<verb>@<owner>），方便和 反射日志.txt 对行。
    M4：每行带 "was":"running"|"queued"（有 started_at 即已开工）。
    M5（review-2）：status **写成同一个值**——原来它直接抄落盘的 "queued"，和 was="running" 并排，
    读的人分不清「没轮到」还是「跑到一半」。落盘原值另放 disk_status，不再和中断时刻的状态混在一栏。"""
    now = time.time()
    n = 0
    with _TASK_LOCK:
        recs = [(k, dict(v)) for k, v in TASKS.items()]
    try:
        _d = os.path.dirname(INTERRUPT_LOG)
        if _d:
            os.makedirs(_d, exist_ok=True)
    except Exception as e:
        log("中断记录目录建不出来（%s）：%s" % (INTERRUPT_LOG, str(e)[:160]))
        return 0
    for tid, r in recs:
        if str(r.get("status") or "") in ("done", "failed"):
            continue
        _enq = r.get("enqueued_at")
        try:
            _age = (None if _enq is None else round(now - float(_enq), 3))
        except Exception:
            _age = None
        _was = "running" if r.get("started_at") else "queued"
        line = {"ts": round(now, 3), "task_id": tid,
                "verb": r.get("verb"),
                "tag": "task/%s@%s" % (r.get("verb") or "?", r.get("owner") or "?"),
                # M5：status 与 was 同值（中断时刻的状态），落盘原值进 disk_status
                "status": _was,
                "was": _was,
                # m8（review-3）：请求行有 outcome、任务行没有，下游要按「怎么被中断的」聚合时
                # 两条线口径不一致。这里补同一套词：跑着的=cut_by_exit，没轮到的=not_started。
                "outcome": ("cut_by_exit" if _was == "running" else "not_started"),
                "disk_status": r.get("status"),
                "enqueued_at": _enq, "age_s": _age,
                # 判据 3 要能分辨「怎么被中断的」：http_shutdown（看门先礼）/ sigbreak / ...
                # reason 保留原值不动（下游可能在 grep），另加 how 带真实来源。
                "reason": "interrupted_by_shutdown",
                "how": str(reason or "shutdown")}
        try:
            _落盘.append_line_atomic(INTERRUPT_LOG, line)
            n += 1
            log("DRAIN 中断任务 %s（%s，%s，age=%ss）已记入 %s" % (tid, line["tag"], line["was"], _age, INTERRUPT_LOG))
        except Exception as e:
            log("中断记录写失败（%s %s）：%s" % (tid, INTERRUPT_LOG, str(e)[:160]))
    return n


def _job_drain_record(reason):
    """C1：把「这次排空时在飞的 job」也写一行进 任务中断.jsonl。

    原来只写 TASKS 内存表，/job 的任务一条记录都没有——下一任服务只能靠「没活线程」猜，猜错就谎报中断。
    这行写的是**这次排空看到了什么**（runner 还在不在、停在哪一步），不替 runner 判中断：
      runner_alive=true  —— 它握着运行锁，服务退出不影响它，重启后接着跑完，别 resume；
      runner_alive=false —— 没有活的锁主，落盘 running 是残留，重启后 GET /job 会判 interrupted 可续跑。
    """
    try:
        with _JOB_LOCK:
            tid = _JOB_RUNNING.get("task_id") or ""
        if not tid:
            return 0
        T = _job_mod()
        t = T.load(tid)
    except Exception as e:
        log("排空 job 记录取不到任务（%r）" % (e,))
        return 0
    try:
        owner = int(T.lock_owner() or 0)
    except Exception:
        owner = 0
    alive = bool(owner)
    try:
        cur = [str(s.get("step") or "") for s in (t.get("steps") or [])
               if str(s.get("status") or "") == "running"]
    except Exception:
        cur = []
    _enq = t.get("created_at")
    try:
        _age = (None if _enq is None else round(time.time() - float(_enq), 3))
    except Exception:
        _age = None
    line = {"ts": round(time.time(), 3), "task_id": tid, "kind": "job",
            "verb": "job", "tag": "job/%s@http" % tid,
            # M5：status 与 was 同值（排空这一刻的实况），落盘原值进 disk_status
            "status": "running", "disk_status": t.get("status"), "step": (cur[0] if cur else ""),
            "was": "running", "enqueued_at": _enq, "age_s": _age,
            "reason": "interrupted_by_shutdown", "how": str(reason or "shutdown"),
            "runner_pid": owner, "runner_alive": alive,
            "note": ("runner 仍在跑（pid=%d），服务退出不影响它：看进度 GET /job/%s，不用 resume"
                     % (owner, tid)) if alive else
                    ("没有活的 runner 握锁：落盘 running 是残留，重启后 GET /job 会判 interrupted，可 POST /job/%s/resume 续跑" % tid)}
    try:
        _落盘.append_line_atomic(INTERRUPT_LOG, line)
        log("DRAIN job %s（step=%s，runner=%s）已记入 %s"
            % (tid, line["step"] or "-", ("活 pid=%d" % owner) if alive else "无锁主", INTERRUPT_LOG))
        return 1
    except Exception as e:
        log("排空 job 记录写失败（%s %s）：%s" % (tid, INTERRUPT_LOG, str(e)[:160]))
        return 0


def _request_drain_record(reason, snaps):
    """C1：把「这次排空时在飞的界面动作」各写一行（kind=request），返回写入条数。

    这些动作（/input /icons /locate /locate2…）没有 TASKS 记录，原来一条记录都不留——服务一退，
    调用方只看到连接断了，没人知道它跑到哪、也没人知道排空等过它。每行写的是**这次排空看到了什么**：
      outcome=finished_before_exit —— 结束时刻在退出时刻之前（排空等到了它跑完）
      outcome=cut_by_exit          —— 到窗口点还在跑，被 os._exit 砍断；它没有断点可续，重发即可
      outcome=not_started          —— 排到窗口点还没轮到（worker 没取走），同样重发即可
    m7（review-3）：不再用「记录这一刻还在不在册」当唯一判据（那是读到哪算哪，worker 恰好在
    记录前后跑完就被误记成 cut），改按 worker 盖的结束时刻戳（_QDONE）对「退出时刻」判。
    status 与 was 同值（running=已开工，queued=还没轮到），与任务行同一套语义（M5）。
    """
    now = time.time()
    exit_ts = now          # 「退出时刻」：本函数就在 os._exit 之前跑，取入口时刻为界
    n = 0
    with _QLOCK:
        still = {k: dict(v) for k, v in _QLIVE.items()}
        done = dict(_QDONE)
    for s in snaps or []:
        seq = s.get("seq")
        cur = still.get(seq)
        fin_at = done.get(seq)
        if cur is not None:
            # 到点还在册：已开工=被砍断；还没轮到=没开始（两种都要重发，但读数别混）
            started = cur.get("started_at")
            outcome = "cut_by_exit" if started else "not_started"
        elif fin_at is not None:
            # 出册了：结束时刻在退出时刻之前才算「排空等到了」
            started = s.get("started_at")
            outcome = "finished_before_exit" if float(fin_at) <= exit_ts else "cut_by_exit"
        else:
            started = s.get("started_at")
            outcome = "finished_before_exit"
        cut = outcome == "cut_by_exit"
        _was = "running" if started else "queued"
        try:
            _age = round(now - float(s.get("t_in") or now), 3)
        except Exception:
            _age = None
        _note = ("这条界面动作没跑完就被换版砍断（调用方收到断连）：它没有断点可续，重发一次即可"
                 if cut else
                 ("这条还没轮到就被换版收走（调用方收到断连）：重发一次即可"
                  if outcome == "not_started" else
                  "排空等到了它跑完才退出（这一行是排空看到了它的凭证，不是中断）"))
        line = {"ts": round(now, 3), "kind": "request",
                "tag": s.get("tag"), "verb": s.get("tag"),
                "seq": seq, "status": _was, "was": _was,
                "enqueued_at": s.get("t_in"), "started_at": started, "age_s": _age,
                "reason": ("interrupted_by_shutdown" if cut or outcome == "not_started" else "drained_before_exit"),
                "outcome": outcome,
                "finished_at": (round(float(fin_at), 3) if fin_at is not None else None),
                "how": str(reason or "shutdown"),
                "note": _note}
        try:
            _落盘.append_line_atomic(INTERRUPT_LOG, line)
            n += 1
            log("DRAIN 界面动作 %s（seq=%s，%s，age=%ss，%s）已记入 %s"
                % (line["tag"], seq, _was, _age, line["outcome"], INTERRUPT_LOG))
        except Exception as e:
            log("界面动作记录写失败（%s %s）：%s" % (line["tag"], INTERRUPT_LOG, str(e)[:160]))
    return n


def _drain_and_exit(reason="shutdown"):
    """排空 → 关服 → 退出。只在后台线程里跑：handler 线程要先把 /shutdown 的 200 回出去。

    等三样，都封顶在 _DRAIN_S 内（job 另封顶 _JOB_DRAIN_S）：
      任务（TASKS 未终态）、在飞的界面动作（serial 队列：排队中 + 正在执行）、本服务的 job 线程。
    到点仍在跑的各写一行到 运行\\任务中断.jsonl（kind=task / request / job）。
    """
    log("DRAIN 开始（%s）：不再接新工作，最多等 %.0fs 让进行中的收尾（在飞 job 最多再等 %.0fs）"
        % (reason, _DRAIN_S, _JOB_DRAIN_S))
    t_drain0 = _DRAIN_T0 or time.time()
    _write_state()
    deadline = time.time() + _DRAIN_S
    job_deadline = time.time() + min(_JOB_DRAIN_S, _DRAIN_S)
    seen = {}

    def _scan():
        """排空期间见过的界面动作全记下来：到点时它们各要一行（跑完的也要，作为「等过」的凭证）。"""
        for s in _serial_inflight():
            seen.setdefault(s["seq"], s)

    _scan()
    left = _drain_active()
    ser = _drain_serial()
    jobs = _drain_jobs()
    while ((left > 0 or ser > 0) and time.time() < deadline) or (jobs > 0 and time.time() < job_deadline):
        time.sleep(0.05)
        _scan()
        left = _drain_active()
        ser = _drain_serial()
        jobs = _drain_jobs()
    _n = _interrupt_unfinished(reason)
    _rn = _request_drain_record(reason, list(seen.values()))
    _jn = _job_drain_record(reason)
    log("DRAIN 窗口结束：任务未完成 %d 条、在飞界面动作 %d 条、在飞 job %d 个，已写 %d+%d+%d 条到 %s"
        % (left, ser, jobs, _n, _rn, _jn, INTERRUPT_LOG))
    # M4：孤儿 runner 不在本服务的排空口径里（它不随服务退出），但日志里要交代一句，
    # 免得读日志的人把「在飞 job 0 个」当成「没有任何执行者」。
    try:
        _lk = _job_lock_state()
    except Exception:
        _lk = {"pid": 0, "task_id": "", "alive": False}
    if not _jn and _lk.get("alive"):
        log("DRAIN 备注：运行锁在 pid=%d（task=%s）手上，那是独立 runner，不随本服务退出（不在 job 排空口径内）"
            % (int(_lk.get("pid") or 0), _lk.get("task_id") or "未标任务"))
    _write_state()
    # m2（三轮）：宽限与「端口关闭」解耦——收尾一完就关监听 socket 并立刻退出，
    # 不等 serve_forever 的轮询尾巴（SRV.shutdown() 要等主线程从 poll_interval 里醒来，
    # 实测多拖 0.4–1.2s，正好吃掉判据 3 的 10s 余量）。
    # block_on_close=False：handler 线程都是 daemon，关 socket 时不 join 它们；DRAINING 已保证新请求 503。
    try:
        SRV.block_on_close = False
    except Exception:
        pass
    try:
        SRV.server_close()
    except Exception as e:
        log("SRV.server_close 失败：%r" % (e,))
    _meas = time.time() - t_drain0
    log("反射服务已优雅退出（%s，pid=%d，端口 %d 已关闭，排空实测 %.2fs / 预算 %.0fs）"
        % (reason, os.getpid(), PORT, _meas, _DRAIN_S))
    try:
        _DRAIN_DONE.update(measured_s=round(_meas, 3),
                           finished_at=round(time.time(), 3), budget_s=_DRAIN_S)
    except Exception:
        pass
    os._exit(0)


def _begin_drain(reason="http_shutdown"):
    """置 DRAINING 并起后台排空线程；已经在排空中返回 False（/shutdown 幂等靠这个）。"""
    global DRAINING, _DRAIN_T0
    with _DRAIN_LOCK:
        if DRAINING:
            return False
        DRAINING = True
        _DRAIN_T0 = time.time()
    log("DRAINING=True（%s）：新工作一律 503，只读接口照常" % reason)
    threading.Thread(target=_drain_and_exit, args=(reason,), name="spine-drain", daemon=True).start()
    return True


# ==== 任务对象端点（2026-12-07 多步任务 / 断点续跑）：/job 系列 ====
# 和 /task 是两件事，谁也不替谁：
#   /task      = 投「一个动词」给 worker，TASKS 内存表，跑完即散（一条动作）。
#   /job       = 一个落盘的多步任务（运行\任务\<id>\task.json+progress.jsonl），可断点续跑。
# 运行体在服务自己的一条线程里跑 序列.run_task：服务被杀＝这一步之后没了，重启后
# GET /job/<id> 会把落盘的 running 认成 interrupted，再 POST /job/<id>/resume 从断点续。
# 同一时刻只跑一个任务（键鼠只有一套），第二个请求回 409。
_JOB_LOCK = threading.Lock()
_JOB_RUNNING = {"task_id": "", "started": 0.0, "pid": 0}


# ==== 2026-12-08（节点 4ebc9ba6）：并发上限 MAX_JOBS（默认 4）====
# 口径：只认正整数。0/负数/非数字一律回退默认 4 并回执写 why——0 在旧约定里不是「不限」，
# 是「关掉预算」，默认值绝不允许落到那里。
def _parse_max_jobs(raw):
    if raw is None or str(raw).strip() == "":
        return 4, "default（没设 SPINE_MAX_JOBS）"
    try:
        v = int(str(raw).strip())
    except Exception:
        return 4, "回退默认 4：SPINE_MAX_JOBS=%r 不是整数" % (raw,)
    if v <= 0:
        return 4, "回退默认 4：SPINE_MAX_JOBS=%d 不是正整数（0/负数不许当预算）" % v
    return v, "SPINE_MAX_JOBS=%d" % v


# ==== 2026-12-09（节点 b37afe1a）：策略.json 层 ====
# 口径（整个服务只在这一处读这份文件，别处不要再读一遍）：
#   · 只有 max_jobs 真生效：SPINE_MAX_JOBS > 策略.json:max_jobs > 默认 4；source 如实报 env/file/default。
#   · yield_gate_ms **真接线**（2026-12-14 债 act-declared-only-policy-keys）：策略.json 给了
#     正整数就覆盖 闸门.MIN_USER_IDLE（进程内，_yield_gate 每次调用前设），回执 effective 报生效值。
#   · danger_words / memory_budget_mb / vision_mode **不接**：它们在别的进程/别的层生效
#     （危险词在 恢复.DANGER_WORDS、视觉模式在 SPINE_VISION_MODE/视觉分档.json、内存预算无实现），
#     策略.json 写它们只进 policy_unsupported_keys，回执 supported:false + 真值出处，不当旋钮。
#   · forbid_zero_concurrency 代码恒 true：策略写 false 也不采纳，回执 override_refused:true。
#   · 文件缺失 / 坏 JSON / 字段缺 → 默认值 + policy_src="default"，不抛、不阻断启动。
POLICY_FILE = os.path.join(SPINE_DIR, "策略.json")
_POLICY_KEYS = ("max_jobs", "danger_words", "memory_budget_mb", "yield_gate_ms",
                "vision_mode", "forbid_zero_concurrency")


def _load_policy():
    """读 策略.json → (raw, src, unknown, note, missing)。任何异常都退成 default，不抛。

    2026-12-09 fix-1（C1）：spec 落点第 7 行「缺失**或字段缺** → 用代码默认并标 policy_src:default」，
    原先只判了「文件不存在 / 坏 JSON / 顶层非 dict」，**没有齐全性检查**，于是 {"max_jobs":2} 这种
    只写 1 个字段的文件也报 policy_src="file"——文件级来源撒谎。现在六字段缺任一即整份不采信
    （raw 置空、src=default），缺的键落进 missing → /capabilities.policy_missing_keys。
    为什么不「半采信」：逐字段 source 虽然诚实，但文件级 policy_src 只有 file/default 两态，
    留一半来自文件的配置会让「策略到底生没生效」说不清；整份退回默认是可解释的最短路径。
    """
    if not os.path.exists(POLICY_FILE):
        return {}, "default", [], "策略.json 不存在", []
    try:
        with open(POLICY_FILE, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except Exception as e:
        return {}, "default", [], "策略.json 解析失败：%r" % (e,), []
    if not isinstance(raw, dict):
        return {}, "default", [], "策略.json 顶层不是对象，整份忽略", []
    unknown = [k for k in raw.keys() if k not in _POLICY_KEYS]
    missing = [k for k in _POLICY_KEYS if k not in raw]
    if missing:
        return {}, "default", unknown, (
            "策略.json 缺字段 %s（六字段须齐全），整份不采信 → 代码默认" % "/".join(missing)), missing
    return raw, "file", unknown, "", []


_POLICY_RAW, POLICY_SRC, _POLICY_UNKNOWN, _POLICY_NOTE, _POLICY_MISSING = _load_policy()


def _pos_int(v):
    """正整数才认；0/负数/非数字一律 None（0 不是「不限」，是「关掉预算」）。"""
    try:
        n = int(str(v).strip())
    except Exception:
        return None
    return n if n > 0 else None


def _resolve_max_jobs():
    """max_jobs 的唯一解析点。返回 (值, source, why)，source ∈ env/file/default。"""
    env_raw = os.environ.get("SPINE_MAX_JOBS")
    if env_raw is not None and str(env_raw).strip() != "":
        v, why = _parse_max_jobs(env_raw)
        if _pos_int(env_raw) is None:
            return 4, "default", why + "（SPINE_MAX_JOBS 不合法，实际按默认 4）"
        return v, "env", why
    v = _pos_int(_POLICY_RAW.get("max_jobs")) if POLICY_SRC == "file" else None
    if v is not None:
        return v, "file", "策略.json:max_jobs=%d（source=file）" % v
    if POLICY_SRC == "file" and "max_jobs" in _POLICY_RAW:
        return 4, "default", ("策略.json:max_jobs=%r 不是正整数，回退默认 4"
                              % (_POLICY_RAW.get("max_jobs"),))
    why = "default（没设 SPINE_MAX_JOBS，策略.json 也没给 max_jobs）"
    if _POLICY_NOTE:                       # fix-1（C1）：把「整份不采信」的原因带进回执
        why += "；" + _POLICY_NOTE
    return 4, "default", why


MAX_JOBS, MAX_JOBS_SRC, MAX_JOBS_WHY = _resolve_max_jobs()


def _max_jobs_raise_hint():
    """409 max_jobs 的「往哪调」一句话（fix-1/M2）。

    旧文案写死「调大 SPINE_MAX_JOBS」，可现在上限可以来自 策略.json，把人指到 env 上是错的；
    按 MAX_JOBS_SRC 分开说，让人一次改对地方。
    """
    return {"env": "调大环境变量 SPINE_MAX_JOBS（它正覆盖 策略.json）",
            "file": "改 工具\\界面反射\\策略.json 的 max_jobs 后重启服务（六字段须齐全）",
            "default": "设 SPINE_MAX_JOBS，或在 策略.json 里写全六字段并给 max_jobs"}.get(
                MAX_JOBS_SRC, "调大并发预算后重启服务")


def _code_policy_value(key):
    """代码现值（只给回执对照用，不参与任何判定、不改任何行为）。拿不到回 None。"""
    if key == "danger_words":
        try:
            import 恢复 as _R
            return list(getattr(_R, "DANGER_WORDS", ()) or [])
        except Exception:
            return None
    if key == "yield_gate_ms":
        try:
            import 闸门 as _G
            return int(round(float(getattr(_G, "MIN_USER_IDLE", 4.0)) * 1000))
        except Exception:
            return None
    if key == "vision_mode":
        return VISION_MODE
    if key == "memory_budget_mb":
        # 代码里没有强制预算，只有注释里的「核心私有提交量压回 <300MB」目标 → 没有可报的现值
        return None
    return None


def _policy_report():
    """GET /capabilities 的 policy 块。

    value = 策略.json 里写的值（没写就报代码现值，source=default）；
    effective = 实际在用的值（只声明项就是代码现值，可能和 value 不同——差别就在 note 里）。
    """
    out = {}
    # max_jobs：唯一真生效项
    note = MAX_JOBS_WHY
    if MAX_JOBS_SRC == "env" and POLICY_SRC == "file" and _pos_int(_POLICY_RAW.get("max_jobs")) is not None:
        note += "；策略.json 的 %s 被 env 覆盖" % _POLICY_RAW.get("max_jobs")
    out["max_jobs"] = {"value": MAX_JOBS, "source": MAX_JOBS_SRC, "effective": MAX_JOBS, "note": note}
    # yield_gate_ms：真接线（_yield_gate 每次调用前写 闸门.MIN_USER_IDLE）。value/source/effective 同值。
    _code_ms = _code_policy_value("yield_gate_ms")
    _want_ms = _pos_int(_POLICY_RAW.get("yield_gate_ms")) if POLICY_SRC == "file" else None
    _eff_ms = _want_ms if _want_ms is not None else _code_ms
    out["yield_gate_ms"] = {
        "value": _eff_ms, "source": ("file" if _want_ms is not None else "default"),
        "effective": _eff_ms,
        "note": ("真接线：覆盖 闸门.MIN_USER_IDLE=%dms（判据仍在 闸门.py，fail-closed 不变）" % _eff_ms)
                if _want_ms is not None
                else "策略.json 未声明；报代码现值（写正整数即生效）"}
    # 这三个不接：真值在别的进程/别的层，写进策略.json 不算数 —— supported:false + 出处
    for key, home in (("danger_words", "恢复.DANGER_WORDS（脊髓统进程内生效，反射服务改不到）"),
                      ("memory_budget_mb", "代码里没有强制预算实现（注释里的 <300MB 只是目标）"),
                      ("vision_mode", "SPINE_VISION_MODE 环境变量 / 视觉分档.json（启动期解析，早于 策略.json）")):
        code = _code_policy_value(key)
        declared = (POLICY_SRC == "file" and key in _POLICY_RAW)
        out[key] = {"value": (_POLICY_RAW.get(key) if declared else code),
                    "source": ("file" if declared else "default"),
                    "effective": code, "supported": False,
                    "note": ("策略.json 写了 %r 但不支持：真值在 %s" % (_POLICY_RAW.get(key), home))
                            if declared else ("不支持这个旋钮；真值在 %s" % home)}
    # forbid_zero_concurrency：代码恒 true
    fc = {"value": True, "source": "code", "effective": True,
          "note": "并发预算恒为正数（0 不是「不限」，是「关掉预算」）"}
    if POLICY_SRC == "file" and _POLICY_RAW.get("forbid_zero_concurrency") is False:
        fc["override_refused"] = True
        fc["note"] = "策略.json 写 false，已拒绝：并发预算恒为正数（0 不是「不限」）"
    elif POLICY_SRC == "file" and "forbid_zero_concurrency" in _POLICY_RAW:
        fc["note"] += "（策略.json 写 true，与代码一致）"
    out["forbid_zero_concurrency"] = fc
    return out


def _caps_row(row, src):
    """把一行能力归一成同一种形状（2026-12-14 core-capabilities-two-row-shapes）。

    两种来源字段名并不一致：`能力清单.json`（脊髓统.py `verbs --json --write` 的 ast 扫描行）
    带 danger/danger_level/reads/writes/zh/source；`能力表.py` 的登记行只有 verb/danger/zh。
    以前退化路径在字典字面量里**手工改名**（`"danger": r["danger"] != "read"`），等于第三条
    换算规则。现在「危险与否」只有一条真源：`danger_level`——由它派生 danger/writes，
    两条路径读同一个动词必须得到同一个结论。
    """
    r = dict(row or {})
    lvl = r.get("danger_level")
    if not isinstance(lvl, str) or not lvl:
        # 缺 level 的来源：用布尔反推（read=只读，其余一律按不可逆算，宁可多拦）
        lvl = "irreversible" if r.get("danger") else "read"
    r["danger_level"] = lvl
    r["danger"] = lvl != "read"
    r["writes"] = r["danger"]
    r.setdefault("reads", True)
    r.setdefault("zh", "")
    r.setdefault("source", src)
    return r


def _caps_rows():
    """能力清单：优先读 工具\\界面反射\\能力清单.json（脊髓统.py verbs --json --write 生成）；
    缺失/坏掉 → 退到 能力表.py 的登记表（条数以登记表自身为准，别在这里写死数字），
    并在 src 里写清楚退到了什么。两条路径的行都过 `_caps_row()` 归一，形状一致。"""
    path = os.path.join(SPINE_DIR, "能力清单.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                d = json.load(f)
            vs = d.get("verbs") if isinstance(d, dict) else d
            if isinstance(vs, list) and vs:
                return [_caps_row(x, "能力清单.json") for x in vs], "file:能力清单.json"
            return [], "file:能力清单.json（空表）"
        except Exception as e:
            err = repr(e)[:120]
    else:
        err = "文件不存在"
    try:
        import 能力表 as _CAP
        rows = [_caps_row({"name": r["verb"], "danger_level": r["danger"],
                           "zh": r.get("zh") or "", "source": "能力表.py",
                           "note": "能力清单.json 不可用，退到能力表登记"}, "能力表.py")
                for r in _CAP.rows()]
        return rows, "fallback:能力表.py（%s）" % err
    except Exception as e2:
        return [], "unavailable：%s / %r" % (err, e2)


def _capabilities_doc():
    """GET /capabilities（2026-12-09 节点 b37afe1a）的全部取数：与 /health、/healthz、/metrics 同源。

    口径写死在这里，别处不要再算一套：
      runtime.tasks       ← _core_snap()["jobs_running"]（/health.tasks 同源）
      runtime.uptime_s    ← _core_snap()["uptime_s"]（/health.uptime_s 同源）
      runtime.sense_cursor ← _healthz_snap()["sense"]["cursor"]（/healthz.sense.cursor 同源）
      runtime.rss_mb      ← 指标.proc_sample()["rss_bytes"]/1048576 保留 1 位（/metrics 的
                            spine_core_rss_bytes 是同一个采样点、同一份缓存）；**采样未知
                            （psutil 不可用或该字段失败）报 -1 并带 rss_ok=0**，不折成 -0.0。
                            字段失败在指标.py 盘上这份里表现为 rss_bytes=0 且 ok=1（-1 口径被
                            14:41 的 WIP 快照盖回去了），所以 0 也按未知报（活进程 RSS 不可能 0）
    """
    _t0 = time.time()
    try:
        _snap = _core_snap()
    except Exception as e:
        _snap = {"uptime_s": None, "jobs_running": None, "_err": repr(e)[:120]}
    try:
        _hz = _healthz_snap()
    except Exception as e:
        _hz = {"sense": {"state": "error", "error": repr(e)[:120]}}
    # 2026-12-12 fix-batch3b S2：这里原来 `round(float(... or 0)/1048576, 1)` —— psutil 采样失败时
    # rss_bytes=-1（未知）被折成 -0.0，看 /capabilities 的内存曲线看不出「采样失败」。
    # 现在：未知原样报 -1，并同时给 rss_ok=0（不再有「近似 0」这个中间态）。
    # 2026-12-13（issue observability-unknown-folded-to-zero）：nonzero=True —— 指标.py 盘上这份
    # 字段失败会留 rss_bytes=0/ok=1（39cebfa 的 -1 口径被 14:41 的 WIP 快照盖回去了），
    # 只靠 ok 分不出「真的 0 字节」和「没读到」；活进程 RSS 不可能 0，所以 0 一律按未知报。
    rss_mb, rss_ok = UNKNOWN, 0
    if _METRICS is not None:
        try:
            _ps = _METRICS.proc_sample() or {}
            rss_mb, rss_ok = _sample_mb(_ps.get("rss_bytes"), nonzero=True)
            if rss_ok and not int(_ps.get("ok") or 0):
                # psutil 整体不可用：字段值不可信，按未知报（与 指标.py 的 spine_core_psutil_ok 同口径）
                rss_mb, rss_ok = UNKNOWN, 0
        except Exception:
            rss_mb, rss_ok = UNKNOWN, 0
    rows, caps_src = _caps_rows()
    return {"ok": True,
            "policy": _policy_report(),
            "policy_src": POLICY_SRC,
            "policy_file": POLICY_FILE,
            "policy_note": _POLICY_NOTE,
            "policy_missing_keys": _POLICY_MISSING,
            "unknown_policy_keys": _POLICY_UNKNOWN,
            "capabilities": {"count": len(rows), "verbs": rows, "src": caps_src},
            "runtime": {"version": VERSION, "pid": os.getpid(),
                        "uptime_s": _snap.get("uptime_s"),
                        "tasks": _snap.get("jobs_running"),
                        "sense_cursor": ((_hz.get("sense") or {}).get("cursor")
                                         if isinstance(_hz, dict) else None),
                        "rss_mb": rss_mb, "rss_ok": rss_ok},
            "ms": int((time.time() - _t0) * 1000) % 100000}
_JOBS = {}          # tid -> {"owner","started","pid","resume"}：本服务里在飞的 job（唯一权威）
# 2026-12-08（review-1 m5）：启动扫描的收口结果，/health 里能看（每次启动重算）。
_SWEEP = {"at": "", "scanned": 0, "cleared": [], "interrupted": [], "skipped_alive": [],
          "reaped": [], "reap_scanned": 0}
PY_SRV = sys.executable or "python"     # 任务子进程用它拉起（服务是 pythonw 就用 pythonw，和 _run_job 一致）


def _job_mod():
    import 任务 as T
    return T


def _job_lock_owner():
    """运行锁的活锁主 pid（0 = 没锁/锁主已死）。锁在 运行\任务\.lock，runner 子进程一进来就握。"""
    try:
        return int(_job_mod().lock_owner() or 0)
    except Exception:
        return 0


def _job_lock_state():
    """运行锁的当前状态：{pid, task_id, alive}。

    pid/alive 是锁主进程本身；task_id 是锁里记的「这把锁属于哪条任务」（任务.py:acquire_run_lock）。
    M3（review-2）：老锁 / 命令行 runner 可能没写 task_id，那时按「不知道属于谁」处理（空串），
    绝不拿它冒充某条具体任务的执行者。读不到锁一律当没锁。
    """
    out = {"pid": 0, "task_id": "", "alive": False}
    try:
        T = _job_mod()
    except Exception:
        return out
    info = {}
    try:
        fn = getattr(T, "lock_info", None)
        if callable(fn):
            info = fn() or {}
    except Exception:
        info = {}
    try:
        out["task_id"] = str(info.get("task_id") or "")
    except Exception:
        out["task_id"] = ""
    try:
        out["pid"] = int(info.get("pid") or 0)
    except Exception:
        out["pid"] = 0
    try:
        alive = int(T.lock_owner() or 0)
        if alive:
            out["pid"] = alive          # lock_owner 已经做过存活校验，以它为准
            out["alive"] = True
    except Exception:
        out["alive"] = False
    if not out["alive"]:
        out["pid"] = 0
    return out


def _job_fore_owner(tid=""):
    """锁主是**别的进程**、且这把锁属于 tid 这条任务时回那个 pid；否则 0。

    C1：这是「runner 还活着」的硬证据。M3（review-2）：光比 pid 不够——A 的 runner 崩了留下锁、
    B 的 runner 正在跑时，光看 pid 会把 B 的进程当成 A 的执行者，/job/A 就谎报「在跑」。
    所以给了 tid 就要求锁内 task_id 与它相同；锁里没标任务（老锁 / 命令行 runner）时也不认，
    宁可让 /job 判中断并给一句「锁在别人手上」，也不把别人的活算到这条头上。
    """
    st = _job_lock_state()
    own = int(st.get("pid") or 0)
    if not own or own == os.getpid():
        return 0
    if tid and str(st.get("task_id") or "") != str(tid):
        return 0
    return own


def _task_pid_alive(pid):
    """落盘 pid 是不是还活着。

    2026-12-13（act-four-lock-and-pid-impls）：判活实现只留一份（`锁.pid_alive`）。这里有壳是因为
    别处（测试/监视器）按 `反射服务._task_pid_alive` 这个名字 monkeypatch；契约与原实现一致：
    问不出来＝不在。
    """
    try:
        return bool(_文件锁.pid_alive(int(pid), on_error=False))
    except Exception:
        return False


def _job_inflight():
    """/version 用：本服务手里有没有在飞的 job + 运行锁在谁手上。

    M3（review-2）：原来 inflight=0 时把运行锁的锁主 pid 报成 runner_pid，而锁主可能是**别的任务**
    的 runner（A 崩了留锁、B 在跑）——那是另一条线，不能算到这条头上。所以锁的信息单独放
    lock_pid / lock_task_id，runner_pid 只报「本服务正在跑的那条」（没在跑就是 0）。
    """
    try:
        with _JOB_LOCK:
            tid = _JOB_RUNNING.get("task_id") or ""
            pid = int(_JOB_RUNNING.get("pid") or 0)
    except Exception:
        tid, pid = "", 0
    try:
        st = _job_lock_state()
    except Exception:
        st = {"pid": 0, "task_id": "", "alive": False}
    # 2026-12-08（节点 4ebc9ba6）：inflight 从「0/1」变成真实条数，并带上上限——
    # 并发 4 之后「1」已经不能说明任何事。
    return {"inflight": len(_JOBS), "jobs": sorted(_JOBS.keys()),
            "max_jobs": MAX_JOBS, "max_jobs_why": MAX_JOBS_WHY,
            "task_id": tid, "runner_pid": pid,
            "lock_pid": int(st.get("pid") or 0), "lock_task_id": str(st.get("task_id") or "")}


def _job_retry(why):
    """409 的重试指引（C1）：只回一个 why 词，调用方不知道该等还是该放弃。

    retry_after 与排空期 503 的 retry_after 同单位（秒），retry_hint 是一句能照做的话。
    M3（review-2）：锁属于**别的任务**时不能给「停掉那条进程」这种指引——那会打断另一条活任务，
    单列 lock_other_task，把锁内 task_id 说出来，让人等它跑完。
    """
    if why == "lock_other_task":
        st = _job_lock_state()
        return {"retry_after": 10, "runner_pid": int(st.get("pid") or 0),
                "lock_task_id": str(st.get("task_id") or ""),
                "retry_hint": ("运行锁在任务 %s 手上（pid=%s）：那是另一条活任务的 runner，等它跑完再提交；"
                               "别停它——停了那条任务就断在半路" % (st.get("task_id") or "?", st.get("pid") or "?"))}
    if why == "another_runner":
        own = _job_lock_owner()
        return {"retry_after": 10, "runner_pid": own,
                "retry_hint": ("运行锁在 pid=%s 的 runner 手里（锁里没标任务，分不清是谁的）：等它跑完再提交，"
                               "别两边并行动键鼠" % (own or "?"))}
    if why == "already_running":
        return {"retry_after": 5, "retry_hint": "这条任务已经有 runner 了：GET /job/<id> 看进度，别重复提交"}
    if why == "max_jobs":
        return {"retry_after": 5, "max_jobs": MAX_JOBS, "max_jobs_src": MAX_JOBS_SRC,
                "retry_hint": "并发上限 %d 已满（来源：%s）：等一条跑完再提，或%s"
                              % (MAX_JOBS, MAX_JOBS_SRC, _max_jobs_raise_hint())}
    if why == "owner_busy":
        return {"retry_after": 5,
                "retry_hint": "同一个 owner 只许一条在跑：换 owner 或等它跑完（这是为了防止同一个会话自己抢自己）"}
    if why == "owner_required_for_concurrency":
        return {"retry_after": 5,
                "retry_hint": ("没给 owner 时并发强制为 1（fail-closed）：要并行就带 owner（body.owner 或 "
                               "X-Spine-Owner 头），否则等到前一条跑完")}
    if why and why.startswith("已有任务在跑"):
        return {"retry_after": 5,
                "retry_hint": "本服务里已有一条 job 在跑：GET /job/<id> 看进度，跑完再提"}
    return {"retry_after": 5, "retry_hint": "稍后重试；GET /job/<id> 能看当前状态"}


_LOCK_WHY = frozenset(("already_running", "another_runner", "lock_other_task"))


def _锁坐服务(why=""):
    """「谁在等」：本服务进程 + 拒因。只进回执的 waiter，不参与判断。"""
    return "svc@%d/%s" % (os.getpid(), why or "")


def _拒单锁主(why):
    """不知道具体是谁时，尽量从运行锁里把「谁占着」读出来；读不到就留空（不编）。"""
    try:
        st = _job_lock_state()
        if why == "lock_other_task":
            return "task %s(pid=%s)" % (st.get("task_id") or "?", st.get("pid") or "?")
        if st.get("pid"):
            return "pid=%s" % st.get("pid")
    except Exception:
        pass
    return ""


def _job_refuse(why, *, holder="", what="", task_id="", **kw):
    """「锁被占／我正忙」拒单的**唯一**出口。返回 (body, 409, headers)。

    2026-12-13（core-lock-blocked-receipt-clones）：原来 5 处各拼 body（ok/error/why/task_id/live/
    runner_pid…），retry_after 只埋在 _job_retry 里，字段集合各不相同，客户端没法用同一段代码判断
    「该等还是该报错」。现在：
      - 锁类（already_running / another_runner / lock_other_task）统一由 锁回执.锁被占 生成，
        body 的 ok/state/kind/why/holder/retry_after_ms 与 脊髓统 / 租约 / 序列 逐字一致；
      - 机器词仍在 error / reason / why_word（老调用方按 error=="another_runner" 分支的照旧），
        retry_after(秒)/retry_hint/live/runner_pid/lock_task_id/evidence 全部原样保留；
      - 容量类（max_jobs / owner_* 并发）不是「谁占着」，**不并进锁类**：body 保持原形状，另给 kind，
        否则调用方会把「等一条跑完」和「换 owner」当成一回事。
    """
    retry = _job_retry(why) or {}
    ra_s = int(retry.get("retry_after") or 5)
    if why in _LOCK_WHY:
        body = _锁.锁被占(
            _锁坐服务(why), 准谁=str(holder or ""), 等多久可再试=ra_s * 1000,
            被占的东西=what or "任务运行锁",
            error=why, reason=why, why_word=why, retry_after=ra_s,
            task_id=task_id, **kw)
        body.update(retry)
        return body, 409, {"Retry-After": str(ra_s)}
    body = {"ok": False, "state": "failed", "kind": "capacity_blocked",
            "error": why, "why": why, "task_id": task_id, "retry_after_ms": ra_s * 1000}
    body.update(kw)
    body.update(retry)
    return body, 409, {"Retry-After": str(ra_s)}


def _si_hide():
    """2026-12-07 fix4b（M8）：runner 子进程不许弹窗——与 序列.py:_run 的做法对齐。
    creationflags=CREATE_NO_WINDOW 只压控制台，startupinfo 的 SW_HIDE 才是「窗口别出来」那一层。"""
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0        # SW_HIDE
        return si
    except Exception:
        return None


def _job_steps(T, tid):
    return [s.get("step") for s in (T.load(tid).get("steps") or [])]


def _job_runner(tid, resume):
    """任务体跑在**独立子进程**里（python 序列.py --task <id>），不是服务自己的线程。
    理由有两条，都是被坑过的：序列.py import 时会改本进程的 DPI awareness / 拉进 cv2，
    常驻服务不该被这套副作用污染；更重要的是「突然死」要能真的把任务截断在一步中间——
    进程被杀＝进度只到上一步的 done 行，重启后 resume 从下一步接着来。
    """
    try:
        T = _job_mod()
        logf = os.path.join(T.task_dir(tid), "runner-%s.log" % time.strftime("%Y%m%d-%H%M%S"))
        cmd = [PY_SRV, os.path.join(HERE, "序列.py"), "--task", tid] + (["--resume"] if resume else [])
        with open(logf, "ab") as lf:
            p = subprocess.Popen(cmd, cwd=BASE, stdout=lf, stderr=lf,
                                 startupinfo=_si_hide(),
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            log("JOB spawn %s pid=%d resume=%s log=%s" % (tid, p.pid, resume, os.path.basename(logf)))
            with _JOB_LOCK:
                if _JOB_RUNNING.get("task_id") == tid:
                    _JOB_RUNNING["pid"] = p.pid
                if tid in _JOBS:
                    _JOBS[tid]["pid"] = p.pid
            rc = p.wait()
        log("JOB end %s rc=%s log=%s" % (tid, rc, logf))
        # 子进程退出后任务还停在 running ＝ 它没走到收尾（崩了/被杀/异常）。
        # 2026-12-07 fix5（M3）：这里要分开两种，别一律判 failed——
        #   rc≠0 且没有任何步 failed ＝ 被外部杀掉/没跑完（进度完好，可直接续跑）→ interrupted；
        #   rc==0 却没收尾，或已有 failed 步 ＝ 真失败 → failed。
        # 原来一律 failed，于是「杀服务再 resume」复测里 state_before_resume=failed，
        # 文案还写着「任务仍停在 running」，跟「可续跑」自相矛盾。
        try:
            t = T.load(tid)
            if t.get("status") == T.RUNNING:
                _rc = rc if isinstance(rc, int) else -1
                _failed_n = sum(1 for s in (t.get("steps") or [])
                                if str(s.get("status") or "") == "failed")
                _steps = t.get("steps") or []
                _done_n = sum(1 for s in _steps if str(s.get("status") or "") == "done")
                # 2026-12-13（P1 flow-human-required-resume 第二处）：人显式跳过的步是独立终态
                # skipped，不算 done 但也不会再跑。收尾判据因此是「done + skipped 覆盖全部」，
                # 否则一个跳过步就会让 rc=0 的跑被误判成 failed。
                _skipped_n = sum(1 for s in _steps if str(s.get("status") or "") == "skipped")
                if _rc == 0 and _steps and (_done_n + _skipped_n) == len(_steps):
                    # 2026-12-08（review-1 C2 兜底）：步全处置完、rc=0，只是运行时没走到
                    # transition(DONE)（序列.py 里 pause 解除后早退就是这种）——补收尾，
                    # 别把做完的活判成 failed。主修在 序列.py:1597 那个分支。
                    T.transition(t, T.DONE, "runner 退出 rc=0 且 %d/%d 步已处置（done %d、人跳过 %d）（补收尾）"
                                 % (_done_n + _skipped_n, len(_steps), _done_n, _skipped_n))
                elif _rc != 0 and _failed_n == 0:
                    T.transition(t, T.INTERRUPTED,
                                 "runner 异常退出（rc=%s），没有步失败，可续跑（见 %s）"
                                 % (rc, os.path.basename(logf)))
                else:
                    T.transition(t, T.FAILED,
                                 "runner 退出 rc=%s 且任务仍停在 running（failed 步=%d，见 %s）"
                                 % (rc, _failed_n, os.path.basename(logf)))
        except Exception:
            pass
    except Exception as e:
        log("JOB error %s %r" % (tid, e))
        try:
            T = _job_mod()
            t = T.load(tid)
            if t.get("status") == T.RUNNING:
                T.transition(t, T.FAILED, "job error: %s" % e)
        except Exception:
            pass
    finally:
        with _JOB_LOCK:
            if _JOB_RUNNING.get("task_id") == tid:
                _JOB_RUNNING["task_id"] = ""
                _JOB_RUNNING["started"] = 0.0
                _JOB_RUNNING["pid"] = 0
            _JOBS.pop(tid, None)      # 2026-12-08：退出即从在飞表里摘掉（这是 inflight 的唯一来源）
        try:
            _job_mod().upsert_index(tid)
        except Exception:
            pass


def _job_start(tid, resume=False, owner="", explicit_owner=True):
    """起 runner。三条判据（2026-12-08 节点 4ebc9ba6，review-2 C2 删掉 owner_busy）：
    already_running（同一条已起）/ max_jobs（到上限）/
    owner_required_for_concurrency（**没给 owner** 且已有在跑时并发强制 1——fail-closed）。
    运行锁不再在这里判：键鼠串行已经下沉到 序列.py 的写步边界，提交阶段排队会误伤只读任务。

    2026-12-08（review-2 C2）：「每个 owner 同时只准 1 条」这条判据是错的，已删。
    spec.md:36 的口径是——显式传了 owner 的同样输入要能 2 个并行；owner 槽只是给审计/归属用，
    不是并发配额。并发安全由两层各自兜住，跟 owner 无关：
      1) 写步运行锁 任务.acquire_run_lock（序列.py:_lock_step）——键鼠仍然全局串行；
      2) 窗口级 claim（脊髓统.py 的 claim/lease）——同一窗口不会被两条任务同时点。
    所以同 owner 的两条任务可以同时是 running（read-only 步真的并行），但它们的写步会排队。
    """
    owner = str(owner or "")
    with _JOB_LOCK:
        if tid in _JOBS:
            return False, "already_running"
        if _JOBS:
            if not explicit_owner:
                return False, "owner_required_for_concurrency"
            if len(_JOBS) >= MAX_JOBS:
                return False, "max_jobs"
        # 2026-12-07 fix4b（M6）：落盘运行锁——别的进程（命令行 runner / 另一个服务实例）
        # 正握着锁就不许起第二个 runner：两边同时动键鼠，progress 会写成一片假绿。
        # M3（review-2）：还要看锁里的 task_id——锁被**别的任务**占着时回 lock_other_task，
        # 指引是「等它跑完」而不是「停掉那条进程」（停了另一条活任务就断在半路）。
        try:
            _st = _job_lock_state()
        except Exception:
            _st = {"pid": 0, "task_id": "", "alive": False}
        _own = int(_st.get("pid") or 0)
        if _own and _own != os.getpid():
            _lt = str(_st.get("task_id") or "")
            if _lt and _lt != str(tid):
                log("JOB reject %s：运行锁在 pid=%s 手上，属于任务 %s（不是这条）" % (tid, _own, _lt))
                return False, "lock_other_task"
            log("JOB reject %s：运行锁在 pid=%s 手上" % (tid, _own))
            return False, "another_runner"
        # 2026-12-08（review-1 C6）：僵尸清理放在**全部拒单判据之后**。以前在 resume 处理里
        # 一进门就清，于是「owner 没给 / 并发满 / 锁在别人手上」这些 409 也会顺手把
        # kill_reason 抹成空、signal 清掉——人看到「resume 被拒」，但 kill 的证据已经没了。
        # 放在这里＝清了就一定起 runner（清僵尸与起 runner 同一次持锁，中间没人能插队）。
        if resume:
            try:
                _T = _job_mod()
                _tz = _T.load(tid)
                if str(_tz.get("status") or "") == _T.ZOMBIE:
                    _T.transition(_tz, _T.INTERRUPTED,
                                  "resume：先把僵尸清成 interrupted，再从断点续跑")
                    log("JOB zombie→interrupted %s（resume 前清理，判据已全过）" % tid)
                # 2026-12-08（review-3 C2）：resume 必须把上一轮的收尾证据一起清掉。
                # 原来只清 kill_reason，ended_at 还是上一轮的（实测一条 10:59:53 起跑、正在
                # running 的任务上留着 10:51:41 的 ended_at）——任何「ended_at 非空⇒已结束」
                # 的外部判读都会把在跑的活认成完成。kill_reason/ended_at 是同一组收尾证据，一起置空。
                _T.set_runtime(tid, kill_reason="", ended_at="")
                _T.clear_signal(tid)
                # C2 后半：状态要与「在飞表」说同一句话。原来 _JOBS 先登记、序列.py 起进程后
                # 才 transition(RUNNING)，这中间 /health 说 jobs.running=1、/job 却读到
                # interrupted（实测）。这里在起 runner 前就把 interrupted→running 落下，
                # 序列.py 进门那次 transition 同态幂等（任务.py transition 同态直接 return），
                # 两处说法在同一次持锁里对齐；runner 起不来由启动扫描按「running+死 pid」收尸。
                _tc = _T.load(tid)
                if str(_tc.get("status") or "") in (_T.INTERRUPTED, _T.PAUSED, _T.FAILED):
                    _T.transition(_tc, _T.RUNNING,
                                  "resume：服务起 runner 前先把状态落成 running（与在飞表同步）")
                log("JOB resume %s：kill_reason/ended_at 已清，状态=%s"
                    % (tid, str((_T.load(tid) or {}).get("status") or "")))
            except Exception as e:
                log("JOB zombie 清理失败 %s：%r（照常起 runner）" % (tid, e))
        _JOB_RUNNING["task_id"] = tid
        _JOB_RUNNING["started"] = time.time()
        _JOB_RUNNING["pid"] = 0
        _JOBS[tid] = {"owner": owner, "explicit_owner": bool(explicit_owner),
                      "started": time.time(), "pid": 0, "resume": bool(resume)}
    threading.Thread(target=_job_runner, args=(tid, resume), name="spine-job", daemon=True).start()
    return True, ""


def _job_verdict(status, live, fore, running="running", pid=0, pid_alive=False):
    """落盘状态 + 「有没有活的执行者」→ /job 该怎么答（C1 判据，纯函数，便于锁不变量）。

    live=True  本服务有这条 job 的线程在跑；
    fore>0     运行锁在**别的进程**（runner）手里 —— 这是「真在跑」的硬证据，不是残留。
    只有「落盘 running、本进程没线程、锁也没有活锁主」才算中断。原来看不到 fore 这一层，
    服务一重启就把活着的 runner 谎报成 interrupted 并落盘，等于自己把在跑的活判死。

    2026-12-08（review-1 C5）：再加一层硬证据——**落盘 pid**。只读任务（wait/read/hover）
    的 runner 手上没有运行锁（序列.py:1839 起整任务运行锁取消，键鼠串行下沉到写步边界），
    所以 fore 恒为 0；服务一重启 live 也恒为 False，原来的两条判据加起来仍会把活着的
    runner 判 interrupted 并落盘（实证 运行\任务\t-b094639-probe2）。序列.py 的 _main_task
    一进门就 set_runtime(pid=os.getpid())，那个 pid 活着＝执行者还在，不许判中断。
    """
    if status != running:
        return {"interrupted": False, "owner": "", "reason": ""}
    if live:
        return {"interrupted": False, "owner": "self", "reason": ""}
    if fore:
        return {"interrupted": False, "owner": "foreign",
                "reason": "runner 在别的进程里（pid=%s）握着运行锁：不是中断" % fore}
    if pid and pid_alive:
        return {"interrupted": False, "owner": "pid",
                "reason": "落盘 pid=%s 还活着（runner 在跑，只是不握运行锁）：不是中断" % pid}
    return {"interrupted": True, "owner": "",
            "reason": "服务里没有活的运行线程、运行锁没有活锁主、落盘 pid=%s 也已不在："
                      "按中断处理（重启或 runner 已退出）" % (pid or "空")}


def _job_view(tid):
    T = _job_mod()
    t = T.load(tid)
    live = (tid in _JOBS)      # 2026-12-08：在飞表就是唯一权威（原来只看单槽 _JOB_RUNNING）
    # M3：判决要比对锁里的 task_id，不只看「有没有活锁主」——
    # A 崩了留锁、B 在跑同一把锁时，B 的 pid 不能算成 A 的执行者。
    st = {"pid": 0, "task_id": "", "alive": False} if live else _job_lock_state()
    fore = 0 if live else _job_fore_owner(tid)
    # 服务重启 / 线程消失后，落盘还是 running 的 → 认作 interrupted（整套断点续跑的地基）。
    # C1：但「运行锁在别的进程手里（且属于这条任务）」不算中断——判据收在 _job_verdict 里（有测试锁着）。
    # C5：落盘 pid 还活着也不算中断（只读任务的 runner 不握锁，别把它判死）。
    _tpid = int(t.get("pid") or 0)
    _talive = bool(_tpid) and (not live) and (not fore) and _task_pid_alive(_tpid)
    v = _job_verdict(t.get("status"), live, fore, T.RUNNING, pid=_tpid, pid_alive=_talive)
    if v["interrupted"]:
        # 自愈只在这里做：三条硬证据（线程/锁/pid）全都不在场时才落盘改状态。
        try:
            t = T.transition(t, T.INTERRUPTED, v["reason"])
        except Exception:
            pass
    s = T.summary(t)
    s["ok"] = True
    s["state"] = s.get("status")      # 别名：/job 回答里 status 和 state 同值（对新读法更顺）
    s["live"] = bool(live or fore or v.get("owner") == "pid")
    s["owner"] = v["owner"]
    try:
        if live:
            s["runner_pid"] = int((_JOBS.get(tid) or {}).get("pid") or 0)
        elif fore:
            s["runner_pid"] = int(fore or 0)
        elif v.get("owner") == "pid":
            s["runner_pid"] = _tpid
        else:
            s["runner_pid"] = 0
    except Exception:
        s["runner_pid"] = 0
    try:
        s["running_s"] = (round(time.time() - float((_JOBS.get(tid) or {}).get("started") or 0), 1)
                          if live else 0)
    except Exception:
        s["running_s"] = 0
    _lt = str(st.get("task_id") or "")
    if fore:
        s["note"] = ("runner 在别的进程里跑（pid=%d）：它握着运行锁，不是中断；等它跑完或 GET 轮询"
                     % fore)
    elif v.get("owner") == "pid":
        s["note"] = ("runner 是 pid=%d（落盘 pid 还活着，只是不握运行锁）：不是中断；"
                     "别 resume，等它跑完或 GET /job/%s 轮询" % (_tpid, tid))
    elif (not live) and st.get("alive") and _lt and _lt != str(tid):
        # M3：锁在别的任务手上 → 这条没有执行者（已判中断），但续跑要等那条跑完
        s["note"] = ("运行锁在任务 %s 手上（pid=%d），不是这条：这条服务里没有执行者，已按中断处理；"
                     "要续跑 POST /job/%s/resume，等 %s 跑完才起得来"
                     % (_lt, int(st.get("pid") or 0), tid, _lt))
    elif (not live) and st.get("alive") and not _lt:
        s["note"] = ("运行锁有个没标任务的锁主（pid=%d）：分不清是不是这条的执行者，没按「在跑」算；"
                     "续跑前先确认它不是在跑 %s" % (int(st.get("pid") or 0), tid))
    # 2026-12-08（节点 4ebc9ba6）：进程模型五字段与并发读数一起回，ps 与 /job 同口径
    for _k in ("pid", "parent", "quota", "kill_reason", "signal", "started_at", "ended_at"):
        s[_k] = t.get(_k)
    s["max_jobs"] = MAX_JOBS
    s["in_flight"] = len(_JOBS)
    if not s.get("pid"):
        try:
            s["pid"] = int((_JOBS.get(tid) or {}).get("pid") or 0) or int(fore or 0)
        except Exception:
            pass
    if s.get("pid") and not s.get("pid_alive"):
        s["pid_alive"] = bool(_task_pid_alive(s.get("pid")))
    s["progress"] = T.read_progress(tid)[-200:]
    return s


def _sweep_stale(max_age_s=6 * 3600):
    """服务启动扫一遍任务目录，把两种僵死形态一次收干净（债 act-sweep-two-passes）。

    以前是两轮各扫一遍同一棵树：_sweep_orphans 只管「有 signal 没有活 runner」，
    _sweep_reap_stale 只管「running 却没人管」。同一份 task.json 读两次、transition 走两条
    路径，将来加一种僵死形态要同时改两处。现在一次读完，按年龄窗口分别判：

      · 近期（<= max_age_s，默认 6h）：看 signal —— 有 signal、本服务没有它、落盘 pid 已死
        → 清 signal（孤儿信号没有接收者，留着会让下一条 runner 一进门就被 pause）；
        状态 running 的按中断收口（与 _job_view 同一句话）；paused 的**不动状态**。
      · 高龄窗口（60s ~ 7d）：status=running、不在在飞表、不是运行锁持有者、pid 缺失或已死、
        且目录 60s 内没再被写过（正在起跑的不会被碰）→ transition(INTERRUPTED) +
        set_runtime(kill_reason/ended_at)（尸体也要有收尾证据；done 是终态，只读不碰）。

    「宁可漏，不许误杀」不变：两条路径各自的存活判据都保留，只是共用一次读盘。
    scanned = 读了几份 task.json（两个窗口覆盖到的），reap_scanned = 参与收尸判定的。
    """
    out = {"at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "scanned": 0, "cleared": [], "interrupted": [], "skipped_alive": [],
           "reaped": [], "reap_scanned": 0, "err": "", "reap_err": ""}
    try:
        T = _job_mod()
        root = T.TASK_ROOT
        names = os.listdir(root)
    except Exception as e:
        out["err"] = repr(e)
        return out
    try:
        _lock = _job_lock_state()
    except Exception:
        _lock = {}
    _lock_tid = str(_lock.get("task_id") or "")
    _lock_pid = int(_lock.get("pid") or 0)
    _lock_alive = bool(_lock_pid) and _task_pid_alive(_lock_pid)

    _age_max = float(max_age_s or 0.0)
    _horizon = max(_age_max, 7 * 24 * 3600.0)
    now = time.time()

    for name in names:
        tj = os.path.join(root, name, "task.json")
        try:
            if not os.path.isfile(tj):
                continue
            _age = now - os.path.getmtime(tj)
            if _age > _horizon:        # 两个窗口都不覆盖的历史目录，一次也不读
                continue
            t = T.load(name)
        except Exception:
            continue
        out["scanned"] += 1
        tid = str(t.get("task_id") or name)

        # ① 有 signal 却没活 runner（只碰近期；paused 的只清信号、不动状态）
        if _age <= _age_max:
            _sig = ""
            try:
                _sig = str(T.read_signal(name) or "")
            except Exception:
                _sig = ""
            _sig = _sig or str(t.get("signal") or "")
            if _sig and tid not in _JOBS:
                _pid = int(t.get("pid") or 0)
                if _pid and _task_pid_alive(_pid):
                    out["skipped_alive"].append(tid)
                else:
                    try:
                        T.clear_signal(tid)
                        out["cleared"].append(tid)
                        if str(t.get("status") or "") == T.RUNNING:
                            T.transition(T.load(tid), T.INTERRUPTED,
                                         "服务启动扫描：有 signal 没有活 runner，按残留收口")
                            out["interrupted"].append(tid)
                    except Exception as e:
                        out.setdefault("warn", []).append("%s: %r" % (tid, e))

        # ② running 却没人管（60s 内刚写过的正在起跑，不碰）
        if _age < 60.0 or str(t.get("status") or "") != T.RUNNING:
            continue
        if tid in out["interrupted"]:      # ① 已按残留收口过，别重复 transition
            continue
        out["reap_scanned"] += 1
        if tid in _JOBS:
            continue
        if _lock_alive and _lock_tid == tid:
            continue
        _pid = int(t.get("pid") or 0)
        if _pid and _task_pid_alive(_pid):
            continue
        try:
            _why = ("服务启动扫描收尸：状态 running 但%s，没有活 runner（最后写入 %.0f 分钟前）"
                    % (" pid=0（落盘时就没写 pid）" if not _pid else (" pid=%d 已不在" % _pid),
                       _age / 60.0))
            T.transition(T.load(tid), T.INTERRUPTED, _why)
            T.set_runtime(tid, kill_reason=_why, ended_at=T.now())
            try:
                T.upsert_index(tid, {"status": T.INTERRUPTED})
            except Exception:
                pass
            out["reaped"].append(tid)
        except Exception as e:
            out.setdefault("reap_warn", []).append("%s: %r" % (tid, e))

    if out["cleared"] or out["interrupted"]:
        log("启动扫描收口：清信号 %s；判中断 %s" % (out["cleared"], out["interrupted"]))
    if out["reaped"]:
        log("启动扫描收尸：running 但没有活 runner -> interrupted %s（kill_reason 已写）" % (out["reaped"],))
    return out


class H(BaseHTTPRequestHandler):
    server_version = "SpineReflex"
    sys_version = ""

    def handle_one_request(self):
        """2026-12-05：只观测不改行为——每个 HTTP 请求的 handler 耗时记一条（/metrics 自身也算）。

        包在 BaseHTTPRequestHandler.handle_one_request 外面：不碰任何分支的 return 路径。
        """
        _t0 = time.perf_counter()
        try:
            BaseHTTPRequestHandler.handle_one_request(self)
        finally:
            if _METRICS is not None:
                _METRICS.http_done(time.perf_counter() - _t0)

    def _hdr(self):
        self.send_header("X-Spine-Version", VERSION)
        self.send_header("X-Spine-Epoch", str(EPOCH["n"]))
        self.send_header("X-Spine-Pid", str(os.getpid()))

    def _send(self, obj, code=200, headers=None):
        # 2026-12-12（P0 service-unauth-response-leaks-secret）：所有 JSON 回执出门前统一脱敏。
        # 没带 token 的请求：凭据类键换 "<redacted>"、回执里出现的 token 真值抹掉，并且 ok 翻 0
        # （回执本身不再能当拿凭据的通道）。带 token 的请求也只抹真值、不抹键。
        _authed = _token_matches(self.headers)
        if isinstance(obj, dict):
            obj, _hits = _scrub_secrets(obj, (TOKEN, _legacy_token()), mask_keys=not _authed)
            if _hits and not _authed:
                obj["ok"] = 0
                obj["redacted_fields"] = _hits
        b = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        # 2026-12-07：排空期要能带 Retry-After（客户端据此判该等多久），故允许调用方补头
        for k, v in (headers or {}).items():
            self.send_header(str(k), str(v))
        self._hdr()
        self.end_headers()
        self.wfile.write(b)

    def _auth(self):
        """写接口校验 token；不通过直接 401（带版本头，方便对端判是哪版）"""
        if _token_ok(self.headers):
            return True
        self._send({"ok": False, "error": "需要 Authorization: Bearer <token>（token 在 " + TOKEN_FILE + "）",
                    "auth": "bearer"}, 401)
        log("AUTH-401 " + self.path + " 来自 " + str(self.client_address))
        return False

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/panel"):
            # 2026-12-12（P0 service-unauth-response-leaks-secret）：原来这里无条件把**活 token**
            # 塞进面板 HTML —— 本机任何进程（含任何用户态脚本）GET /panel 就拿到写接口凭据，
            # 鉴权在那条路上等于没有。现在：认证通过（Bearer / X-Spine-Token / ?token=）才发页面，
            # 没通过的只回 401 一行，既不吐 token，也不吐页面。
            _q = self.path.split("?", 1)[1] if "?" in self.path else ""
            _ptok = ""
            for _kv in _q.split("&"):
                if _kv.startswith("token="):
                    _ptok = urllib.parse.unquote(_kv[6:])
            if not (_token_matches(self.headers) or _token_ok_str_raw(_ptok)):
                log("AUTH-401 /panel 来自 " + str(self.client_address))
                self._send({"ok": False, "auth": "bearer",
                            "error": "需要 token：/panel?token=<token>（token 在 " + TOKEN_FILE + "）"}, 401)
                return
            b = PANEL_HTML.replace("__SPINE_TOKEN__", TOKEN).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self._hdr()
            self.end_headers()
            self.wfile.write(b)
            return
        # 2026-12-05：/healthz 必须排在 /health 之前 —— /health 用 startswith("/health") 前缀匹配，
        # 放后面会被它整条吞掉（这也是改前 /healthz 返回 /health 回执的原因）。免 token、无副作用。
        if path == "/healthz" or path.startswith("/healthz/"):
            self._send(_healthz_snap())
            return
        # 2026-12-07 节点 ec8afb28：/version —— 一句话回答「跑着的服务是不是磁盘上这份代码」。
        # 与 /healthz 同档：免 token、只读、无副作用、排空期照答（对账要能在 draining 里也看到状态）。
        if path == "/version" or path.startswith("/version/"):
            self._send(_version_snap())
            return
        if path.startswith("/health"):
            # 快路径：不进队列，服务活着就能答（看门狗/监控用）
            _snap = _core_snap()   # uptime/queue/tasks 与 /metrics 同源（2026-12-05）
            self._send({"ok": True, "port": PORT, "pid": os.getpid(), "version": VERSION,
                        "epoch": EPOCH["n"], "epoch_at": EPOCH["at"], "stop": _stop_exists(), "stop_file": STOPF,
                        "auth": AUTH_MODE, "queue": _snap["queue"], "uptime_s": _snap["uptime_s"],
                        "token_file": TOKEN_FILE, "spine_dir": SPINE_DIR,
                        # 2026-12-08（review-5 m1）：tasks = 在飞 job 数（判 1 的「归零」才是真断言）；
                        # tasks_legacy = /task 旧任务表保留数，字段名不同源不同名，不混着读。
                        "owners": _own_stats(), "tasks": _snap["jobs_running"],
                        "tasks_legacy": _snap["tasks_total"],
                        "max_jobs": MAX_JOBS, "max_jobs_why": MAX_JOBS_WHY,
                        "jobs": {"running": len(_JOBS), "max": MAX_JOBS,
                                 "list": sorted(_JOBS.keys())},
                        "sweep": _SWEEP,
                        "prewarm": _PREWARM,
                        "vision_prewarm": _VISION_PREWARM,
                        # 2026-12-05 C7：档位来源要能一眼看出（env=手设/file=视觉档位.json/default）
                        "vision_mode": VISION_MODE, "vision_mode_src": VISION_MODE_SRC,
                        "vision_tier_file": _VISION_TIER_FILE,
                        # 2026-12-05 C3：worker 是否跳出核心继承的 job（False=拉起的 worker 会被限速约 4 倍）
                        "vision_worker_broke_job": _VW.get("broke_job"),
                        "vision_worker_breakaway_err": _VW.get("breakaway_err") or "",
                        # 2026-12-08（review-3 m1）：worker 归属判据要能从 /health 直读，
                        # 不然「up=1」永远看不出数的是不是我拉起的那个（pid/BASE/owned/why）。
                        "vision": _vision_metrics_state(),
                        "ms": int(time.time() * 1000) % 100000})
            return
        if path in ("/metrics", "/metrics/"):
            # 2026-12-05：Prometheus 文本输出。与写接口同 token 校验（/health 的免 token 快路径不扩到这里）。
            # 不加 Access-Control-Allow-Origin；只在本机回环上提供。
            if not self._auth():
                return
            if _METRICS is None:
                self._send({"ok": False, "error": "指标模块未加载：" + _METRICS_ERR}, 500)
                return
            try:
                body = _METRICS.render(_core_snap(), version=VERSION, pid=os.getpid(),
                                       vision=_vision_metrics_state(),
                                       spine=_spine_metrics_state(),
                                       lease=_lease_metrics_state()).encode("utf-8")
            except Exception as e:
                self._send({"ok": False, "error": "指标渲染失败：" + repr(e)[:300]}, 500)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._hdr()
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/capabilities", "/capabilities/"):
            # 2026-12-09（节点 b37afe1a）：能力清单 + 策略 + 运行时的只读聚合，给 `脊髓统 os status` 用。
            # 与 /metrics 同档 token 校验（/health 的免 token 快路径不扩到这里）；不加任何
            # Access-Control-* 头（服务全程不发），401 因此也天然不带 CORS 头。
            if not self._auth():
                return
            try:
                self._send(_capabilities_doc())
            except Exception as e:
                self._send({"ok": False, "error": "capabilities 组装失败：" + repr(e)[:300]}, 500)
            return
        if path in ("/lease", "/lease/", "/lease/list"):
            # 2026-12-09（节点 1b13efe7）：只读列出未过期租约（GET）。与 /metrics 同档 token 校验；
            # 服务全程不发任何 Access-Control-* 头，所以 401 天然不带 CORS 头（与 /metrics 一致）。
            # 不进串行队列：她正在用电脑时，「现在这扇窗归谁」也该查得到。
            if not self._auth():
                return
            if _LEASE is None:
                self._send({"ok": False, "error": "租约模块未加载：" + _LEASE_ERR}, 500)
                return
            try:
                self._send(_LEASE.listing())
            except Exception as e:
                self._send({"ok": False, "error": "租约查询失败：" + repr(e)[:300]}, 500)
            return
        if path in ("/sense", "/sense/"):
            # 2026-12-08（节点 e4bdc0d8）：感官总线的只读增量查询。语义见 交接\脊髓-指标口径.md 与 spec。
            # 与 /metrics 同档 token 校验；**不进串行队列**（不碰 serial/worker）——她正在用电脑时，
            # 查询必须能和动作并行，所以这里只读内存与环形文件。
            if not self._auth():
                return
            if _SENSE is None:
                self._send({"ok": False, "error": "感官模块未加载：" + _SENSE_ERR}, 500)
                return
            try:
                from urllib.parse import parse_qs
                _raw = self.path.split("?", 1)[1] if "?" in self.path else ""
                _q = parse_qs(_raw, keep_blank_values=True)

                def _q1(_name, _default=""):
                    _v = _q.get(_name)
                    return _v[0] if _v else _default

                _s = str(_q1("since", "")).strip()
                since = None if _s in ("", "None", "null") else int(_s)
                kinds = [k.strip() for k in str(_q1("kinds", "")).split(",") if k.strip()] or None
                _lim = str(_q1("limit", "0")).strip()
                limit = int(_lim) if _lim else 0
                full = str(_q1("full", "")).strip().lower() in ("1", "true", "yes", "full")
                # 小页（limit 1..200）默认连事件一起给：`sense --limit 5` 拿到空 events 会让人以为
                # 「没变化」，而不是「你没要」。大页/不限才按 full 走，避免一次搬 5000 条。
                if not full and 0 < limit <= 200:
                    full = True
                self._send(_SENSE.query(since=since, kinds=kinds, limit=limit, full=full))
            except (ValueError, TypeError) as e:
                self._send({"ok": False, "error": "参数不合法（since/limit 要整数）：" + repr(e)[:200]}, 400)
            except Exception as e:
                self._send({"ok": False, "error": "感官查询失败：" + repr(e)[:300]}, 500)
            return
        if path in ("/sense/cursor", "/sense/cursor/"):
            # 只拿游标与保留窗口边界（最便宜的探活；CLI `sense --cursor` 用它）。
            if not self._auth():
                return
            if _SENSE is None:
                self._send({"ok": False, "error": "感官模块未加载：" + _SENSE_ERR}, 500)
                return
            try:
                self._send(_SENSE.cursor_info())
            except Exception as e:
                self._send({"ok": False, "error": "游标读取失败：" + repr(e)[:300]}, 500)
            return
        if path.startswith("/epoch"):
            self._send({"ok": True, "epoch": EPOCH["n"], "epoch_at": EPOCH["at"], "why": EPOCH["why"],
                        "pid": os.getpid(), "version": VERSION})
            return
        if path == "/tasks":
            with _TASK_LOCK:
                items = [_task_snap(v) for v in TASKS.values()]
            items.sort(key=lambda x: x.get("at") or "")
            # t30：每个存活归属给一句话（面板直接显示，不用自己拼 JSON）
            _now = time.time()
            _wl = _own_load()["windows"]
            _humans = []
            for _k, _e in sorted(_wl.items()):
                if not _own_live(_e, _now):
                    continue
                try:
                    _rem = max(0, int(float(_e.get("ttl") or OWN_TTL) - (_now - float(_e.get("at") or 0))))
                except Exception:
                    _rem = 0
                _t = _win_title(_k)[:40] or ("窗口 " + _k)
                _humans.append({"hwnd": int(_k), "owner": str(_e.get("owner")), "window": _t,
                                "task": _e.get("task", ""), "remaining_s": _rem,
                                "human": "%s 正在用 %s，剩 %ds" % (_e.get("owner"), _t, _rem)})
            self._send({"ok": True, "count": len(items), "tasks": items[-50:], "owners": _own_stats(_wl),
                        "humans": _humans})
            return
        if path.startswith("/task/"):
            tid = path[len("/task/"):].strip()
            with _TASK_LOCK:
                rec = TASKS.get(tid)
                snap = dict(rec) if rec else None
            if not snap:
                self._send({"ok": False, "error": "没有这个任务：" + tid}, 404)
                return
            self._send({"ok": True, "task_id": tid, "status": snap.get("status"),
                        "result": snap.get("result"), "out": snap.get("out"), "rc": snap.get("rc"),
                        "ms": snap.get("ms"), "epoch": snap.get("epoch"),
                        "error": snap.get("error"), "owner": snap.get("owner"),
                        "verb": snap.get("verb"), "window": snap.get("window"),
                        "at": snap.get("at")})
            return
        # /jobs /job/<id>：任务对象（落盘、可续跑）。与 /tasks /task/<id> 分开，互不影响。
        # 2026-12-08（节点 4ebc9ba6）：GET /ps —— 一眼看现在在跑什么（含 zombie/配额/kill_reason）
        if path == "/ps":
            if not self._auth():
                return
            try:
                T = _job_mod()
                all_ = ("all=1" in self.path)
                # 2026-12-08（review-3 m2/m3）：把服务自己手里在飞的 task_id 一并交给 ps_rows，
                # 「服务在跑的」不受 mtime/状态两个过滤条件影响（默认视图里必须看得见）。
                _keep = set(_JOBS)
                rows = T.ps_rows(all_=all_, keep_ids=_keep)
                for _r in rows:
                    _r["in_service"] = str(_r.get("task_id") or "") in _keep
                    if "running_in_service" not in _r:
                        _r["running_in_service"] = bool(_r["in_service"])
                self._send({"ok": True, "count": len(rows), "rows": rows,
                            "in_flight": len(_JOBS), "max_jobs": MAX_JOBS,
                            "max_jobs_why": MAX_JOBS_WHY,
                            "running": sum(1 for x in rows if str(x.get("status")) == "running"),
                            "zombie": sum(1 for x in rows if str(x.get("status")) == "zombie")})
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
            return
        if path == "/jobs":
            if not self._auth():
                return
            try:
                n = int((self.path.split("limit=")[-1] if "limit=" in self.path else "20") or 20)
            except Exception:
                n = 20
            try:
                T = _job_mod()
                rows = T.recent(max(1, min(200, n)))
                for _r in rows:
                    _r["state"] = _r.get("status")   # 别名，和 /job/<id> 保持一致
                self._send({"ok": True, "count": len(rows), "jobs": rows})
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
            return
        if path.startswith("/job/"):
            if not self._auth():
                return
            tid = path[len("/job/"):].strip().strip("/")
            if not tid:
                self._send({"ok": False, "error": "要给 job id"}, 400)
                return
            try:
                self._send(_job_view(tid))
            except FileNotFoundError:
                self._send({"ok": False, "error": "没有这个任务：" + tid}, 404)
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
            return
        if path.startswith("/status"):
            try:
                t = table()
                ifs = {k: {"kind": v.get("kind"), "script": v.get("script"), "status": v.get("status", "待写")} for k, v in t["interfaces"].items()}
                self._send({"ok": True, "port": PORT, "count": len(ifs), "interfaces": ifs,
                            "epoch": EPOCH["n"], "version": VERSION})
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
        elif path.startswith("/interfaces"):
            try: self._send(table())
            except Exception as e: self._send({"ok": False, "error": str(e)}, 500)
        else:
            self._send({"ok": False, "error": "未知路由，试 /status /interfaces /health /epoch"}, 404)

    def do_POST(self):
        path = self.path.split("?")[0]
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception as e:
            self._send({"ok": False, "error": "body 不是 JSON：" + str(e)}, 400)
            return
        # 2026-12-05 优雅停机：排空窗口内，所有「会开始新工作」的 POST 一律 503（不是断连接，
        # 调用方看得到 reason=draining，知道该重试）。覆盖 /task /do /input /vision /perceive
        # /locate* /icons /claim /release，以及兜底那条「其余都当界面脚本」的 POST。
        # 放在读 body 之后：先把请求体读完再回，客户端才不会撞上连接被提前关掉（那时它看不到 503）。
        # /shutdown 放行（要幂等），/authcheck 只验 token 不动手，也放行。
        if DRAINING and path != "/shutdown" and not path.startswith("/authcheck"):
            # 2026-12-07 节点 ec8afb28：503 要带明确重试指引（body retry_after + Retry-After 头），
            # 否则调用方只知道「被打回来了」，不知道该等 1s 还是 30s（换版窗口里最常见的误判）。
            _ra = _drain_retry_after()
            _left = max(0.0, _DRAIN_S - (time.time() - (_DRAIN_T0 or time.time())))
            self._send({"ok": False, "reason": "draining",
                        # E（fix-5）：retry_after 只是**上界**（剩余排空 + 重新拉起预算），
                        # 下界是剩余排空窗口；两个数分开给，读的人不必自己猜口径。
                        "retry_after": _ra, "retry_after_s": _ra,
                        "retry_after_is_upper": True,
                        "retry_after_min_s": int(min(30, max(1, int(_left + 0.999)))),
                        "drain_budget_s": round(_DRAIN_S, 1),
                        "drain_left_s": round(_left, 1),
                        # 预算与实测分开报：排空还没结束时实测为 null（不拿预算顶）
                        "drain_measured_s": _DRAIN_DONE.get("measured_s"),
                        "drain_s": round(_DRAIN_S, 1),
                        # 把「下一步该干什么」写进回执：换版排空后重试即可（客户端无需自己判断）
                        # C1：除了任务，在飞的界面动作（/input /icons /locate…）也在排空等待里，一并说清。
                        "retry_hint": ("服务正在排空换版（预算 %.0fs，实测结束前不报秒数），"
                                       "至少等 %.0fs、最多 %ds 后重试；"
                                       "已在飞的任务会跑完，在飞的界面动作最多再等 %.0fs，"
                                       "跑到一半的会记进 运行\\任务中断.jsonl"
                                       % (_DRAIN_S, _left, _ra, _DRAIN_S)),
                        # m4（review-5）：排空结束后还有一段「释放→拉起」的拒连窗口。
                        # 不写这句，调用方会把 conn refused 当成服务挂了。
                        "reload_connect_refused_s": RELOAD_REFUSED_S,
                        "reload_hint": ("排空结束后还有约 %.1fs 是端口释放→新进程 listen，"
                                        "这段新连接直接拒连（TCP 层无 Retry-After）；"
                                        "整轮换版按 4–5s 退避重试即可" % RELOAD_REFUSED_S)},
                       503, headers={"Retry-After": str(_ra), "Connection": "close"})
            return
        # 2026-12-11（A1 act-auth-per-branch-drift）：鉴权从「逐分支记得调」改成「入口判一次」。
        # 原来 _auth() 分散写在每个分支里，/perceive /vision /icons /locate2 /locate 五条直接 serial
        # 的路由漏了调用——它们照样跑 OCR/YOLO/模板匹配、读本地文件、吃 CPU；而函数末尾那句
        # 「其余一律当界面脚本（写操作）：要 token」排在它们 return 之后，永远兜不到。
        # 现在：path 解析、body 读完、排空判定之后，进入任何路由分支之前统一判一次，分支内不再各自判。
        # 免鉴权面不扩大：POST 侧本来就没有白名单（/healthz、/version 是 GET 的免 token 路由）。
        if not self._auth():
            return
        # /shutdown：先回 200 再排空 —— 排空跑在后台线程（spine-drain），handler 线程不被占住。
        # 重复调用幂等：已在排空中就只回 {"ok":true,"draining":true}，不再起第二条排空线程。
        if path == "/shutdown":
            _left0 = max(0.0, _DRAIN_S - (time.time() - (_DRAIN_T0 or time.time())))
            if _begin_drain("http_shutdown"):
                # E（fix-5）：drain_s 原来只回 9.0，读的人会当成「实测排空 9 秒」。现在拆成
                # drain_budget_s（预算 9.0）与 drain_measured_s（本次实测，未结束为 null）。
                self._send({"ok": True, "draining": True,
                            "drain_budget_s": round(_DRAIN_S, 1),
                            "drain_measured_s": _DRAIN_DONE.get("measured_s"),
                            "drain_s": round(_DRAIN_S, 1),
                            "drain_s_note": "drain_s/drain_budget_s 是预算，实测看 drain_measured_s",
                            # m4（review-5）：停机回执要写清「之后那 ~1.7s 是拒连」，否则调用方
                            # 拿到 200 后立刻重试，撞上 conn refused 会误判服务挂了。
                            "reload_connect_refused_s": RELOAD_REFUSED_S,
                            "reload_hint": ("排空退出到新进程 listen 约 %.1fs，期间新连接被直接拒"
                                            "（TCP 层没有 Retry-After）；客户端按整体 4–5s 退避重试"
                                            % RELOAD_REFUSED_S)})
            else:
                self._send({"ok": True, "draining": True,
                            "drain_budget_s": round(_DRAIN_S, 1),
                            "drain_measured_s": _DRAIN_DONE.get("measured_s"),
                            "drain_left_s": round(_left0, 1),
                            "drain_s": round(_DRAIN_S, 1),
                            "reload_connect_refused_s": RELOAD_REFUSED_S,
                            "reload_hint": ("已排空中；排空退出到新进程 listen 约 %.1fs 为新连接被拒，"
                                            "按整体 4–5s 退避重试" % RELOAD_REFUSED_S)})
            return
        # /authcheck：只验 token、不动鼠标不打字。切 SPINE_AUTH 前后用它自检（切token.ps1 调）
        if path == "/authcheck":
            self._send({"ok": True, "auth": auth_mode(), "token_seen": bool(
                (self.headers.get("Authorization") or self.headers.get("X-Spine-Token") or "").strip())})
            return
        # 2026-12-09（节点 1b13efe7）：租约三条写路由。与 /claim 同档鉴权，但**不进串行队列**——
        # 抢窗/释放只是读写一个 JSON；排进队列会让「同窗第二个请求」先等前者动作跑完才判，判据就歪了。
        # 首次成功 200；被占 409（reason=lease_denied，body 里带 holder/expires_at，调用方据此决定等还是问人）；
        # 参数缺 400。force:true 抢占时回执带 forced_from（被抢的那条 lease_id）。
        if path in ("/lease/acquire", "/lease/release", "/lease/renew"):
            if _LEASE is None:
                self._send({"ok": False, "error": "租约模块未加载：" + _LEASE_ERR}, 500)
                return
            try:
                if path.endswith("/acquire"):
                    out = _LEASE.acquire(body.get("owner"), body.get("window"),
                                         body.get("ttl") or body.get("ttl_s"),
                                         force=bool(body.get("force")),
                                         task=str(body.get("task") or ""),
                                         pid=os.getpid())
                elif path.endswith("/renew"):
                    out = _LEASE.renew(body.get("lease_id"),
                                       body.get("ttl") or body.get("ttl_s"))
                else:
                    out = _LEASE.release(body.get("lease_id"))
            except Exception as e:
                self._send({"ok": False, "error": "租约操作失败：" + repr(e)[:300]}, 500)
                return
            log("LEASE %s owner=%s window=%s -> %s" % (
                path, body.get("owner"), body.get("window"),
                "ok" if out.get("ok") else out.get("reason")))
            _code = 200 if out.get("ok") else (409 if out.get("reason") == "lease_denied" else 400)
            self._send(out, _code)
            return
        if path == "/claim":
            owner = _req_owner(self, body)
            hwnd = int(body.get("hwnd") or 0)
            _how = "hwnd" if hwnd else "fg"
            if not hwnd and body.get("window"):
                # 2026-12-13（core-window-identity-three-ways）：认窗走 租约.resolve_window。
                # 歧义（多扇窗都对得上）**不再往下掉到前台**——以前 `_find_hwnd` 返回 0 就会
                # 认前台窗，等于把「abcabc」静默租给「abcabcabc」那扇，别的 owner 被 409 挡住。
                hwnd, _how = _find_hwnd_ex(body.get("window"))
                if not hwnd:
                    self._send({"ok": False, "code":
                                ("window_ambiguous" if _how == "ambiguous" else "window_not_found"),
                                "how": _how,
                                "why": ("窗口标题有歧义（多扇窗都对得上，未取第一条）："
                                        if _how == "ambiguous" else "没找到窗口：") + str(body.get("window"))}, 404)
                    return
            if not hwnd:
                hwnd = _fg_hwnd()   # t30：不传目标就认当前前台——调用方不用先查 hwnd
            if not hwnd:
                self._send({"ok": False, "code": "window_not_found",
                            "why": "没找到窗口：" + str(body.get("window") or body.get("hwnd") or "前台")}, 404)
                return
            # 2026-12-13（service-events-*）：占窗是改外部状态的动作 —— 认到 hwnd 之后
            # 开一对（认不到 hwnd 的两条 404 只是查表，什么都没改，不写）。
            _ev = _ev_open("claim", target_hwnd=(hwnd or None))
            ok, info = _own_claim(owner, hwnd, str(body.get("task") or ""), int(body.get("ttl") or OWN_TTL))
            _code = str(info.get("code") or "")
            log("OWN-CLAIM %s hwnd=%s by %s -> %s" % (owner, hwnd, "ok" if ok else (_code or "busy"),
                                                   info.get("owner")))
            record(None, "claim", ok, None, ev=_ev, why=(_code if not ok else ""))
            # 2026-12-13：表不可用（无锁/坏表/写不进）不是「窗口被占」，不能再回 409 让人以为排队就行
            self._send(info, 200 if ok else (503 if _code in ("owner_degraded", "owner_store_bad",
                                                             "owner_store_error") else 409))
            return
        if path == "/release":
            hwnd = body.get("hwnd")
            _ev = _ev_open("release", target_hwnd=(int(hwnd) if hwnd else None))
            n, _rok, _rwhy = _own_release_ex(hwnd=int(hwnd) if hwnd else None,
                                             owner=str(body.get("owner") or "") or None)
            log("OWN-RELEASE hwnd=%s owner=%s 释放 %d 条%s" % (hwnd, body.get("owner"), n,
                                                             "" if _rok else "（失败：" + _rwhy + "）"))
            record(None, "release", _rok, None, ev=_ev, why=("" if _rok else _rwhy))
            if not _rok:
                self._send({"ok": False, "code": "owner_store_error", "released": 0,
                            "why": _rwhy, "owners": _own_stats()}, 503)
                return
            self._send({"ok": True, "released": n, "owners": _own_stats()})
            return
        # /job：提交一个「多步任务对象」（落盘 + 可续跑）。/task 一字不动，两条路并存。
        if path == "/job":
            try:
                T = _job_mod()
                steps = body.get("steps")
                tid = str(body.get("task_id") or "").strip()
                created = False
                if isinstance(steps, list) and steps:
                    if tid and T.exists(tid):
                        self._send({"ok": False, "error": "任务已存在：" + tid,
                                    "task_id": tid, "hint": "换个 task_id，或 POST /job/" + tid + "/resume"}, 409)
                        return
                    # 2026-12-08（节点 4ebc9ba6）：owner / parent / 配额随提交落盘。
                    # explicit_owner 只看「调用方真的给了 owner」（body 或 X-Spine-Owner 头），
                    # 不能用 _req_owner 的兜底值——那会让「没给 owner」看起来像「给了」。
                    _own = str(body.get("owner") or "").strip()
                    if not _own:
                        _own = _fix_owner_text((self.headers.get("X-Spine-Owner") or "").strip())
                    _q = dict(body.get("quota") or {}) if isinstance(body.get("quota"), dict) else {}
                    if body.get("max_steps") is not None and "max_steps" not in _q:
                        _q["max_steps"] = body.get("max_steps")
                    if body.get("max_seconds") is not None and "max_seconds" not in _q:
                        _q["max_seconds"] = body.get("max_seconds")
                    t = T.create(steps, task_id=tid or None,
                                 meta={"name": str(body.get("name") or "")},
                                 created_by=_own or "http/job",
                                 parent=str(body.get("parent") or ""),
                                 quota=_q)
                    tid = t["task_id"]
                    created = True
                    log("JOB create %s steps=%d" % (tid, len(steps)))
                elif tid and T.exists(tid):
                    t = T.load(tid)
                    if t.get("status") == T.DONE:
                        self._send({"ok": False, "error": "该任务已 done，不重跑",
                                    "task_id": tid, "state": t.get("status")}, 409)
                        return
                else:
                    self._send({"ok": False, "error": "要给 steps 数组，或已存在的 task_id"}, 400)
                    return
                _own2 = str(body.get("owner") or self.headers.get("X-Spine-Owner") or "").strip()
                ok, why = _job_start(tid, resume=False, owner=_own, explicit_owner=bool(_own))
                if not ok:
                    # 2026-12-08（节点 4ebc9ba6）：拒了就别留一条 pending 在 ps 里挂着——
                    # 判 1 的口径是「第 5 条被拒 → ps 里只该有 4 行」，留着 pending 会让它算第 5 行。
                    # 拒因写进 task.json（审计留痕），状态直接落 failed，不进 ps。
                    if created:
                        try:
                            T.transition(T.load(tid), T.FAILED,
                                         "提交被拒（%s），未进入执行" % why)
                        except Exception as _e:
                            log("拒单落 failed 失败 %s：%s" % (tid, _e))
                    _b, _code, _hd = _job_refuse(
                        why, holder=_拒单锁主(why), what="任务运行锁",
                        task_id=tid, queued=False)
                    self._send(_b, _code, headers=_hd)
                    return
                self._send({"ok": True, "job_id": tid, "task_id": tid, "created": created,
                            "status": "queued", "poll": "/job/" + tid})
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
            return
        # 2026-12-08（节点 4ebc9ba6）：POST /job/<id>/signal —— 控制面投信号（pause|kill|degrade）
        if path.startswith("/job/") and path.rstrip("/").endswith("/signal"):
            rest = path[len("/job/"):].strip("/")
            tid = rest[:-len("/signal")].strip("/") if rest.endswith("/signal") else ""
            try:
                T = _job_mod()
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
                return
            if not tid or not T.exists(tid):
                self._send({"ok": False, "error": "没有这个任务：" + str(tid)}, 404)
                return
            sig = str((body or {}).get("signal") or "").strip().lower()
            if sig not in ("pause", "kill", "degrade"):
                self._send({"ok": False, "error": "signal 只认 pause/kill/degrade，收到 %r" % (sig,)}, 400)
                return
            try:
                T.write_signal(tid, sig)
            except Exception as e:
                self._send({"ok": False, "error": "%s：%s" % (sig, e)}, 500)
                return
            extra = {}
            live = tid in _JOBS
            if sig == "kill" and not live:
                # 本服务里没有活的 runner：控制面直接收成僵尸，别留个 running 骗人
                try:
                    _t = T.load(tid)
                    if str(_t.get("status") or "") != T.ZOMBIE:
                        T.set_runtime(tid, kill_reason="signal_kill", ended_at=T.now())
                        T.transition(_t, T.ZOMBIE, "signal kill（本服务里没有活的 runner，控制面直接收）")
                        extra["collected_by"] = "control_plane"
                except Exception as e:
                    extra["warn"] = str(e)
            log("JOB signal %s -> %s（live=%s）" % (tid, sig, live))
            self._send({"ok": True, "task_id": tid, "signal": sig, "live": live, **extra})
            return
        # /job/<id>/resume：从断点续跑。回答三件事：从第几步开始、跳过了几步、还剩几步。
        if path.startswith("/job/") and path.rstrip("/").endswith("/resume"):
            rest = path[len("/job/"):].strip("/")
            tid = rest[:-len("/resume")].strip("/") if rest.endswith("/resume") else ""
            if not tid:
                self._send({"ok": False, "error": "要给 job id"}, 400)
                return
            try:
                T = _job_mod()
                if not T.exists(tid):
                    self._send({"ok": False, "error": "没有这个任务：" + tid}, 404)
                    return
                t = T.load(tid)
                # 2026-12-08（review-1 C6）：僵尸态在这里**不再**清——清理挪到 _job_start
                # 里、全部拒单判据（already_running / owner_* / max_jobs / 锁）都过了之后。
                # 以前在这里一进门就 transition+kill_reason=""，被 409 拒的 resume 也会
                # 把 kill 证据抹掉（「resume 失败了，但 zombie 的 kill_reason 没了」）。
                if t.get("status") == T.RUNNING:
                    # C4（review-1）：判「在跑」用**在飞表 _JOBS**，不是单槽 _JOB_RUNNING。
                    # 并发 2-4 时单槽只记最后启动的那条，对别的 running 任务发 resume 会
                    # 掉到下面那条 transition(INTERRUPTED)，把还在跑的活任务判死。
                    if tid in _JOBS:
                        _rp = int((_JOBS.get(tid) or {}).get("pid") or 0)
                        _b, _code, _hd = _job_refuse(
                            "already_running", holder="task %s(pid=%d)" % (tid, _rp),
                            what="任务运行锁", task_id=tid, live=True, runner_pid=_rp)
                        self._send(_b, _code, headers=_hd)
                        return
                    # C1/M3：运行锁还有活锁主，且锁里记的就是这条任务 ＝ runner 在别的进程里真跑着，
                    # 别在这儿把它判成 interrupted。锁属于**别的任务**时是另一回事：这条没有执行者，
                    # 但不能去停那条（另给 lock_other_task，指引是等它跑完）。
                    _st = _job_lock_state()
                    _lt = str(_st.get("task_id") or "")
                    _fore = _job_fore_owner(tid)
                    if _fore:
                        _b, _code, _hd = _job_refuse(
                            "another_runner", holder="task %s(pid=%s)" % (tid, _fore),
                            what="任务运行锁", task_id=tid, live=True, runner_pid=_fore)
                        self._send(_b, _code, headers=_hd)
                        return
                    if _st.get("alive") and _lt and _lt != tid:
                        _b, _code, _hd = _job_refuse(
                            "lock_other_task", holder="task %s(pid=%s)" % (_lt, _st.get("pid")),
                            what="任务运行锁", task_id=tid, live=False,
                            runner_pid=int(_st.get("pid") or 0), lock_task_id=_lt)
                        self._send(_b, _code, headers=_hd)
                        return
                    # C5（review-1）：落盘 pid 还活着就不是中断。只读任务（wait/read）的 runner
                    # 不握运行锁，服务重启后 fore 恒 0、live 恒 False，光靠上面两条会把它判死。
                    _tpid = int(t.get("pid") or 0)
                    if _tpid and _task_pid_alive(_tpid):
                        _b, _code, _hd = _job_refuse(
                            "another_runner", holder="task %s(pid=%d)" % (tid, _tpid),
                            what="任务运行锁", task_id=tid, live=True,
                            runner_pid=_tpid, evidence="pid_alive")
                        self._send(_b, _code, headers=_hd)
                        return
                    t = T.transition(t, T.INTERRUPTED,
                                     "续跑前：落盘 running 但没有活线程、没有活锁主、落盘 pid 也已不在")
                plan = T.resume_plan(t)
                if plan["no_pending"]:
                    self._send({"ok": True, "task_id": tid, "no_pending": True,
                                "from_step": plan["from_step"], "skipped": plan["skip_n"],
                                "state": t.get("status"), "why": "无待跑步（已全部 done）"})
                    return
                _rown = str(body.get("owner") or "").strip()
                if not _rown:
                    _rown = _fix_owner_text((self.headers.get("X-Spine-Owner") or "").strip())
                # 2026-12-08（节点 4ebc9ba6）第二轮：paused 的任务 **runner 还活着**（序列.py 里 pause
                # 是就地挂住等信号，不是退出）。这种情况「续跑」= 清信号 + 状态回 running，让原 runner
                # 自己接着走；再起一个 runner 只会撞 already_running，人也白等 5 秒退避。
                if str(t.get("status")) == T.PAUSED and tid in _JOBS:
                    T.clear_signal(tid)
                    try:
                        T.transition(t, T.RUNNING, "续跑（signal）：清 pause 信号，原 runner 接着走")
                    except Exception as _e:
                        log("续跑清 paused 失败 %s：%s" % (tid, _e))
                    self._send({"ok": True, "task_id": tid, "resumed": True, "live": True,
                                "mode": "signal", "from_step": plan["from_step"],
                                "skipped": plan["skip_n"], "poll": "/job/" + tid})
                    return
                ok, why = _job_start(tid, resume=True, owner=_rown, explicit_owner=bool(_rown))
                if not ok:
                    _b, _code, _hd = _job_refuse(why, holder=_拒单锁主(why), what="任务运行锁",
                                              task_id=tid)
                    self._send(_b, _code, headers=_hd)
                    return
                self._send({"ok": True, "task_id": tid, "resumed": True,
                            "from_step": plan["from_step"], "skipped": plan["skip_n"],
                            "pending": plan["pending_n"], "danger_pending": plan["danger_pending"],
                            "poll": "/job/" + tid})
            except Exception as e:
                self._send({"ok": False, "error": str(e)}, 500)
            return
        if path == "/task":
            owner = _req_owner(self, body)   # t30：不传 owner 自动认（header / 会话端口）
            verb = str(body.get("verb") or "").strip()
            if not verb:
                self._send({"ok": False, "error": "task 需要 verb"}, 400)
                return
            # 2026-12-05 --test-verbs：__sleep__ 只在测试口打开时存在；关着就明确回 unknown_verb
            # （不让它落到 脊髓统 去跑一个不存在的动词，回执才说得清是「没这个动词」）。
            if verb == "__sleep__" and not TEST_VERBS:
                self._send({"ok": False, "error": "unknown_verb",
                            "why": "未知动词：__sleep__（--test-verbs 未打开）"}, 400)
                return
            snap = _task_submit(owner, verb, body.get("args") or [], body.get("window") or "")
            self._send({"ok": True, "task_id": snap["task_id"], "status": "queued",
                        "owner": owner, "verb": verb, "window": snap["window"],
                        "poll": "/task/" + snap["task_id"]})
            return
        # /do：一次 HTTP 串起一串动作（25.24）。原来 N 个动作 = N 次提交 + N 次轮询，
        # 现在是 1 个 task（verb=ops），逐步回执在 result.steps 里；每步仍各自过 STOP/归属/让位闸。
        if path == "/do":
            ops = body.get("ops")
            if not isinstance(ops, list) or not ops:
                self._send({"ok": False, "error": "需要 ops 数组，形如 [{\"do\":\"click\",\"window\":\"计算器\",\"name\":\"7\"}]"}, 400)
                return
            owner = _req_owner(self, body)
            snap = _task_submit(owner, "ops", {"ops": json.dumps(ops, ensure_ascii=False)},
                                body.get("window") or "")
            self._send({"ok": True, "task_id": snap["task_id"], "status": "queued",
                        "owner": owner, "verb": "ops", "n_ops": len(ops),
                        "poll": "/task/" + snap["task_id"]})
            return
        if path.startswith("/input"):
            act = str(body.get("action", "probe"))
            # 2026-12-13（service-events-no-emit-on-service-paths）：动作开口。start 行在入队前
            # 就落盘（pid=本服务进程），end 由 _input_job 里的 record(…, ev=_ev) 收口；
            # 下面每条出口都留一条兜底 record —— 句柄已收口时它是空操作，不会写出第二对行。
            _ev = _svc_span(act, body)
            # 两道 STOP：入队前早退 + _input_job 里 spawn 前最后一次
            if act in MOVING and _stop_exists():
                log("INPUT-STOP(early) 拦下 " + json.dumps(body, ensure_ascii=False))
                _r = {"ok": False, "stopped": True, "epoch": EPOCH["n"],
                      "why": "STOP 存在（入队前检查），没有产生任何动作"}
                record(None, act, False, None, None, ev=_ev, r=_r, why=_r["why"],
                       gate={"verdict": "refused", "ms": 0, "target": "none"})
                self._send(_r)
                return
            try:
                r, ep = serial(lambda: _input_job(body, ev=_ev), "input/" + act, mut=True)
            except SerialTimeout as e:
                record(None, act, ok=False, ev=_ev, why="排队超时（没有产生任何动作）")
                self._send(e.receipt()); return
            except Exception as e:
                record(None, act, ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
                self._send({"ok": False, "error": str(e)}, 500)
                return
            if isinstance(r, dict):
                r["epoch"] = ep
            record(None, act, ev=_ev, r=(r if isinstance(r, dict) else None))
            self._send(r)
            return
        if path.startswith("/perceive"):
            _ev = _svc_span("perceive", body)
            try: r, ep = serial(lambda: _perceive_job(body), "perceive", mut=False)
            except SerialTimeout as e:
                record(None, "perceive", ok=False, ev=_ev, why="排队超时")
                self._send(e.receipt()); return
            except Exception as e:
                record(None, "perceive", ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
                self._send({"ok": False, "error": str(e)}); return
            record(None, "perceive", ev=_ev, r=(r if isinstance(r, dict) else None))
            self._send(r); return
        # /vision（2026-11-29 T5）：视觉定位（YOLO 候选框 + 框内 OCR）。只读、不进队列——
        # 它要的正是「别排在一个 mut 任务后面」；并发由 _VISION_LOCK 兜着（第二个直接回 busy）。
        if path.startswith("/vision"):
            _ev = _svc_span("vision", body)
            try:
                _vr = _vision_job(body)
            except Exception as e:
                record(None, "vision", ok=False, ev=_ev, why="异常：%s" % repr(e)[:120])
                self._send({"ok": False, "err": repr(e)[:200]}, 500)
                return
            record(None, "vision", ev=_ev, r=(_vr if isinstance(_vr, dict) else None))
            self._send(_vr)
            return
        if path.startswith("/icons"):
            _ev = _svc_span("icons", body)
            try: r, ep = serial(lambda: _icons_job(body), "icons", mut=False)
            except SerialTimeout as e:
                record(None, "icons", ok=False, ev=_ev, why="排队超时")
                self._send(e.receipt()); return
            except Exception as e:
                record(None, "icons", ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
                self._send({"ok": False, "error": str(e)}); return
            record(None, "icons", ev=_ev, r=(r if isinstance(r, dict) else None))
            self._send(r); return
        if path.startswith("/locate2"):
            _ev = _svc_span("locate2", body)
            try: r, ep = serial(lambda: _locate2_job(body), "locate2", mut=False)
            except SerialTimeout as e:
                record(None, "locate2", ok=False, ev=_ev, why="排队超时")
                self._send(e.receipt()); return
            except Exception as e:
                record(None, "locate2", ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
                self._send({"ok": False, "error": str(e)}); return
            record(None, "locate2", ev=_ev, r=(r if isinstance(r, dict) else None))
            self._send(r); return
        if path.startswith("/locate"):
            if not body.get("shot") or not body.get("template"):
                self._send({"ok": False, "error": "要 shot 和 template 两个路径"}); return
            _ev = _svc_span("locate", body)
            try: r, ep = serial(lambda: _locate_job(body), "locate", mut=False)
            except SerialTimeout as e:
                record(None, "locate", ok=False, ev=_ev, why="排队超时")
                self._send(e.receipt()); return
            except Exception as e:
                record(None, "locate", ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
                self._send({"ok": False, "error": str(e)}); return
            record(None, "locate", ev=_ev, r=(r if isinstance(r, dict) else None))
            self._send(r); return
        # 其余一律当界面脚本（写操作）：要 token，进队列
        # 2026-12-13：/run 的动作名 = 「界面/动作」（与训练账本里的 name 同口径）。
        _ifn = str(body.get("interface", "?"))
        _actn = str(body.get("action", ""))
        _ev = _svc_span(_ifn + "/" + _actn, body)
        try:
            r, ep = serial(lambda: _run_job(body, ev=_ev), "run/" + _ifn, mut=True)
        except SerialTimeout as e:
            record(None, _ifn + "/" + _actn, ok=False, ev=_ev, why="排队超时")
            self._send(e.receipt(), 500); return
        except Exception as e:
            record(None, _ifn + "/" + _actn, ok=False, ev=_ev, why="异常：%s" % str(e)[:120])
            self._send({"ok": False, "error": str(e)}, 500)
            return
        if isinstance(r, dict):
            r["epoch"] = ep
        record(None, _ifn + "/" + _actn, ev=_ev, r=(r if isinstance(r, dict) else None))
        self._send(r)

    def log_message(self, *a): pass


def _gen_token():
    """加固③：每次启动换一个随机 token。**只有生产档（PORT==8811）才写盘**。

    2026-12-05 C3（二轮）：三个 token 文件都是一套生产鉴权凭据——
      token.txt / token.json（SPINE_DIR = 脚本所在目录）与 legacy-token.txt（HERE）。
    副本（8841 之类）起来时 SPINE_DIR 默认仍是本目录，无条件写 = 直接把生产凭据换掉
    （12-05 13:30、13:51–14:05 五次事故都是这条链）。所以非生产档只在内存里持有 token，
    不碰任何 token 文件，只落一行日志说明。
    """
    tok = secrets.token_hex(24)
    if PORT != 8811:
        log("非生产档（port=%d），不写 token 文件" % PORT)
        return tok
    try:
        os.makedirs(SPINE_DIR, exist_ok=True)
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(tok + "\n")
        # 2026-11-28.43：旧客户端还读 legacy-token.txt（X-Spine-Token）；不同步它，重启后一律 401
        try:
            with open(LEGACY_TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(tok + "\n")
        except Exception:
            pass
        try:
            os.chmod(TOKEN_FILE, 0o600)
        except Exception:
            pass
        with open(TOKEN_META, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "port": PORT, "version": VERSION, "token_len": len(tok),
                       "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "file": TOKEN_FILE}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("token 写盘失败：" + str(e))
    return tok


def warmup():
    """预热：启动就把模型加载 + 跑一张空图，避免第一次 /locate2 等 12 秒"""
    try:
        t0 = time.time()
        sy = _sy2()
        import numpy as np
        sy._m = None
        sy.from_det("input_box", None, img_arr=np.zeros((720, 1280, 3), dtype="uint8"))
        log("预热完成 %.1fs" % (time.time() - t0))
    except Exception as e:
        log("预热失败：" + str(e))


# ==== UIA 冷启预热（2026-11-25）：首个 find 245ms 里，56–61ms 是 import uiautomation、
# 28–30ms 是 exec 脊髓统、35–36ms 是 ControlFromHandle、30–60ms 是 语义.py 首次加载。
# 这些成本跟「找哪个窗口」无关，放到启动时做掉，第一个真实任务就只剩文本层 + 身份校验。
# SPINE_PREWARM=0 关掉（关掉就等于回到改前的懒加载行为）。
_PREWARM = {"done": False, "ms": None, "why": ""}


def _prewarm_now():
    """必须在 worker 线程里跑：UIA 对象和用它的是同一个线程，换线程用会卡死（实测 worker 版 3s 不返回）。"""
    t0 = time.time()
    out = {}
    try:
        m = _spine_mod()                   # exec 脊髓统.py（28–30ms）
        out["spine_ms"] = int((time.time() - t0) * 1000)
        # 2026-11-25（冷启实测）：prewarm 之后 find1 仍要 206ms，tiers 只占 ~78ms——
        # 剩下 ~128ms 是 目标.py 第一次被 importlib exec（1873 行源码现场编译）+ 元素库.py
        # 第一次 exec + 117KB JSON 首次解析。这三样跟窗口无关，一并放到启动时做掉。
        try:
            tm = m._target_mod()
            out["target_ms"] = int((time.time() - t0) * 1000)
            tm._lib_load()
            out["lib_ms"] = int((time.time() - t0) * 1000)
        except Exception as e:
            out["target_err"] = repr(e)[:200]
    except Exception as e:
        out["spine_err"] = repr(e)[:200]
        return out
    try:
        import importlib.util as _ilu
        spec = _ilu.spec_from_file_location("spine_sem", os.path.join(HERE, "语义.py"))
        sem = _ilu.module_from_spec(spec)
        sem.__name__ = "spine_sem"         # 不叫 _spine_sem_v1，避免 dataclass/自省踩到奇怪名字
        spec.loader.exec_module(sem)       # import uiautomation + comtypes 初始化（57–61ms）
        sys.modules["_spine_sem_v1"] = sem  # 目标.py 的 _sem() 认这个 key，直接复用，不再重载
        out["sem_ms"] = int((time.time() - t0) * 1000)
    except Exception as e:
        out["sem_err"] = repr(e)[:200]
        return out
    try:
        hwnd = _fg_hwnd()
        if hwnd:
            ctrl = sem.auto.ControlFromHandle(hwnd)   # COM attach 一次（35–36ms）
            if ctrl:
                st = sys.modules.get("_spine_ctrl_v1")
                if st is None:
                    st = type(sys)("_spine_ctrl_v1")
                    st.cache = {}
                    sys.modules["_spine_ctrl_v1"] = st
                st.cache[int(hwnd)] = ctrl
                out["ctrl_hwnd"] = int(hwnd)
        out["ctrl_ms"] = int((time.time() - t0) * 1000)
    except Exception as e:
        out["ctrl_err"] = repr(e)[:200]
    # 2026-11-25（cProfile 实测）：find1 里还有 62ms 在 ControlFromPoint——comtypes 第一次
    # 用会现场生成 UIAutomationClient 类型包装（33–41ms）。这里只读地摸一个角落点，
    # 把类型生成做掉；不点任何按钮，不影响界面。
    try:
        sem.auto.ControlFromPoint(4, 4)
        out["point_ms"] = int((time.time() - t0) * 1000)
    except Exception as e:
        out["point_err"] = repr(e)[:200]
    # 2026-11-25（cProfile 实测）：find1 里还有 ~100ms 在 point_identity —— uia_helper.exe
    # serve 子进程第一次被拉起。同样只读地摸一个角落点，把 helper 进程拉起并跑通一次。
    try:
        tm._HELP.call("point --x 4 --y 4")
        out["helper_ms"] = int((time.time() - t0) * 1000)
    except Exception as e:
        out["helper_err"] = repr(e)[:200]
    return out


def _start_prewarm():
    if os.environ.get("SPINE_PREWARM", "1") == "0":
        log("UIA 预热已关（SPINE_PREWARM=0），首个 find 回到懒加载")
        return
    def _run():
        t0 = time.time()
        try:
            r, _ep = serial(_prewarm_now, "prewarm")
        except Exception as e:
            r = {"err": repr(e)[:200]}
        _PREWARM.update(done=True, ms=int((time.time() - t0) * 1000),
                        why=json.dumps(r, ensure_ascii=False))
        log("UIA 预热 %s" % _PREWARM["why"])
    threading.Thread(target=_run, name="spine-prewarm", daemon=True).start()


# ==== 8814 长连接（JSON-lines，2026-11-27 daemon）====
# 为什么：动词真正的固定成本是「每个动词起一个 python 进程」（约 250ms），那条 25.24 已用
# _task_exec_inproc 内联掉了。8814 这条通道解决剩下的重复成本：HTTP 每次 accept + 解析 + 序列化的
# 开销，并给跨语言客户端一条稳定长连接（连上就保持，逐行发请求、逐行回收执）。
# 协议：一行 JSON 请求 → 一行 JSON 响应。请求三种：
#   {"token":"<token.txt>","owner":"名字","verb":"click","args":"--handle H1.xxx --dry"}
#   {"token":"...","owner":"名字","ops":[{...},...]}          # 同 HTTP /do，内部 verb=ops
#   {"ping":1}                                                 # 存活探针（同样要 token）
# 复用 _task_submit → _task_run → serial → _task_exec → _task_exec_inproc，一条都不绕过，
# STOP / epoch / 归属 / 鉴权照旧。响应：{"ok":..,"ms":..,"rc":..,"result":{...}}
JSONLINE_PORT = int(os.environ.get("SPINE_JSONLINE_PORT", "8814"))
_JSONLINE_MAX = 8 * 1024 * 1024   # 单行上限 8MB（ops 大数组也够）


def _jl_send(conn, obj):
    conn.sendall((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))


def _jl_run(owner, verb, args, window=""):
    """把一条 8814 请求提交进现有任务队列，阻塞等它终态，返回 dict（与 HTTP 的 /task/<id> result 同源）。"""
    t0 = time.time()
    snap = _task_submit(owner, verb, args, window)
    tid = snap["task_id"]
    with _TASK_LOCK:
        rec = TASKS.get(tid)
        ev = rec.get("ev") if rec else None
    if ev:
        ev.wait(timeout=300)
    with _TASK_LOCK:
        rec = TASKS.get(tid)
    ms = int((time.time() - t0) * 1000)
    if not rec:
        return {"ok": False, "ms": ms, "rc": -1, "result": None, "why": "任务丢失"}
    d = {"ok": bool(rec.get("status") == "done"), "ms": rec.get("ms") or ms,
         "rc": rec.get("rc"), "result": rec.get("result")}
    if rec.get("epoch") is not None:
        d["epoch"] = rec.get("epoch")
    return d


def _jsonline_handle(conn, addr):
    """一条连接的读循环：逐行读 JSON、逐行回 JSON。任何一行坏了只断这条连接，不影响服务。"""
    conn.settimeout(600)   # 空闲 10 分钟自动断（客户端自己重连）
    try:
        f = conn.makefile("rb")
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        return
    try:
        for raw in f:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception as e:
                _jl_send(conn, {"ok": False, "ms": 0, "rc": -2, "result": None,
                                "why": "请求不是合法 JSON：%s" % str(e)[:120]})
                continue
            if not isinstance(req, dict):
                _jl_send(conn, {"ok": False, "ms": 0, "rc": -2, "result": None,
                                "why": "请求必须是 JSON 对象"})
                continue
            if req.get("ping"):
                if not _token_ok_str(req.get("token")):
                    log("JSONLINE-AUTH-401(ping) 来自 %s" % str(addr))
                    _jl_send(conn, {"ok": False, "ms": 0, "rc": 401, "result": None,
                                    "why": "无 token 或 token 不对（token 在 " + TOKEN_FILE + "）"})
                    continue
                _jl_send(conn, {"ok": True, "ms": 0, "rc": 0, "result": None,
                                "pong": 1, "epoch": EPOCH["n"], "version": VERSION})
                continue
            if not _token_ok_str(req.get("token")):
                log("JSONLINE-AUTH-401 来自 %s" % str(addr))
                _jl_send(conn, {"ok": False, "ms": 0, "rc": 401, "result": None,
                                "why": "无 token 或 token 不对（token 在 " + TOKEN_FILE + "）"})
                continue
            # 2026-12-05 C2：排空窗口内 8814 与 HTTP 同口径——token 已过、执行之前一律 503。
            # ping 已在上面的分支放行（活探针语义），这里只挡真正会开始新工作的 verb/ops。
            if DRAINING:
                log("JSONLINE-DRAINING-503 来自 %s verb=%s" % (str(addr), req.get("verb") or "ops"))
                _jl_send(conn, {"ok": False, "ms": 0, "rc": 503, "result": None, "why": "draining"})
                continue
            owner = str(req.get("owner") or "").strip() or ("jsonline-%s" % str(addr[1]))
            window = str(req.get("window") or "")
            if req.get("ops") is not None:
                ops = req.get("ops")
                if not isinstance(ops, list) or not ops:
                    _jl_send(conn, {"ok": False, "ms": 0, "rc": 2, "result": None,
                                    "why": "ops 需要非空数组"})
                    continue
                _jl_send(conn, _jl_run(owner, "ops",
                                       {"ops": json.dumps(ops, ensure_ascii=False)}, window))
                continue
            verb = str(req.get("verb") or "").strip()
            if not verb:
                _jl_send(conn, {"ok": False, "ms": 0, "rc": 2, "result": None,
                                "why": "需要 verb 或 ops 或 ping"})
                continue
            args = req.get("args")
            if args is None:
                args = []
            elif not isinstance(args, (dict, str, list)):
                args = [str(args)]
            _jl_send(conn, _jl_run(owner, verb, args, window))
    except Exception as e:
        try:
            _jl_send(conn, {"ok": False, "ms": 0, "rc": -1, "result": None,
                            "why": "连接异常：%s" % str(e)[:120]})
        except Exception:
            pass
    finally:
        try:
            f.close()
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass


def _jsonline_busy(port):
    """绑之前先探一次：能连上就说明已有实例在听（C3：副本不许静默抢生产 8814）。

    Windows 的 SO_REUSEADDR 允许重复 bind 同一端口，后绑者接走新连接、旧监听者还不报错，
    所以光靠 bind 的返回值判不出「被抢」。这里用一次 0.5s 超时的 connect 做前置探针。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", int(port)))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def _jsonline_serve(port=None):
    """8814 监听循环：accept 一个连接就开一个线程（每连接串行、多连接并行，和 ThreadingHTTPServer 一致）。"""
    p = int(JSONLINE_PORT if port is None else port)
    if _jsonline_busy(p):
        # M4（二轮）：日志一律打实际端口，不写死 8814——否则 --jsonline-port 8837 时
        # 排障者会照着 8814 去查一个根本没在用的口。
        log("长连接端口已被其他实例占用，本实例不起长连接（port=%d）" % p)
        return
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind(("127.0.0.1", p))
    except OSError as e:
        log("长连接监听失败（端口被占？port=%d）：%s" % (p, str(e)))
        return
    srv.listen(64)
    # 只有真 bind 成功才打「已监听」——副本探到占用时不打，日志里不再有伪报成功
    log("长连接已监听 127.0.0.1:%d（JSON-lines，复用同一队列）" % p)
    while True:
        try:
            conn, addr = srv.accept()
        except Exception:
            continue
        threading.Thread(target=_jsonline_handle, args=(conn, addr),
                         name="spine-jl-" + str(addr[1]), daemon=True).start()


def _parse_args(argv=None):
    """2026-12-05 新增的四个开关（全部有默认值；不带任何参数启动 = 与改前完全一样的服务）。
    默认值直接取模块里已经算好的常量，所以「无参 pythonw 反射服务.py」这条老命令行为不变。
    """
    ap = argparse.ArgumentParser(prog="反射服务.py", add_help=True,
                                 description="脊髓反射服务（默认 127.0.0.1:8811；无参启动行为与旧版一致）")
    ap.add_argument("--port", type=int, default=PORT, help="监听端口，默认 %d" % PORT)
    ap.add_argument("--inject-hang", type=float, default=0.0, dest="inject_hang",
                    help="启动后往串行队列投一个睡眠 N 秒的合成任务（造积压，测 /healthz 与排空）")
    ap.add_argument("--test-verbs", action="store_true", dest="test_verbs",
                    help="打开测试动词 __sleep__（args.seconds；只在 worker 里睡，不碰鼠标）")
    ap.add_argument("--state-file", default=STATE_FILE, dest="state_file",
                    help="服务状态文件，默认 %s" % STATE_FILE)
    ap.add_argument("--interrupt-log", default=INTERRUPT_LOG, dest="interrupt_log",
                    help="停机中断记录，默认 %s" % INTERRUPT_LOG)
    ap.add_argument("--jsonline-port", type=int, default=JSONLINE_PORT, dest="jsonline_port",
                    help="8814 长连接端口，默认 %d（副本测试口建议用别的端口，避免抢生产 8814）" % JSONLINE_PORT)
    # m7（三轮）：日志路径可覆盖。默认仍是生产 反射日志.txt；测试副本必须显式指到 .tmp，
    # 否则副本的启动行/401 会混进生产日志，排障时把副本行为当生产行为。
    ap.add_argument("--log-file", default=LOG, dest="log_file",
                    help="日志文件，默认 %s（测试副本请显式指到 .tmp）" % LOG)
    return ap.parse_args(argv)


def main(argv=None):
    """启动入口：顺序沿用旧 __main__ 块（token → worker → 预热 → 8814 → HTTP），
    只在中间插了状态文件首写/心跳、--inject-hang、SIGBREAK 排空，并把匿名 server 换成命名 SRV
    （/shutdown 的排空线程要能 shutdown()/server_close() 它）。
    """
    global PORT, TOKEN, TEST_VERBS, INJECT_HANG, STATE_FILE, INTERRUPT_LOG, SRV, JSONLINE_PORT, LOG
    a = _parse_args(argv)
    PORT = int(a.port)
    # 2026-12-08（review-3 m1）：worker 端口/归属必须在任何 worker 动作之前定档——预热线程
    # 一起来就会 _vw_ensure，晚一步它已经按 import 期的旧值去问 8812 了。
    _vw_settle_port(PORT)
    JSONLINE_PORT = int(a.jsonline_port)
    TEST_VERBS = bool(a.test_verbs)
    INJECT_HANG = max(0.0, float(a.inject_hang or 0.0))
    STATE_FILE = str(a.state_file)
    INTERRUPT_LOG = str(a.interrupt_log)
    LOG = str(a.log_file)
    # 2026-12-05 第三轮 m7：import 期的档位说明攒在 _BOOT_LOG_NOTE 里，现在才写着落盘目标
    for _ln in (_BOOT_LOG_NOTE or "").splitlines():
        if _ln.strip():
            log(_ln)

    TOKEN = _gen_token()
    # 2026-12-07 节点 ec8afb28：先把「启动时已加载的本仓库模块」按当前磁盘字节登记指纹，
    # 再起后台线程补登记懒加载的（脊髓统/任务 等）。/version 与 版本对账.py 靠它判同源。
    if _MODFP is not None:
        try:
            _nf = _MODFP.start(3.0, log)
            _nd = _reg_dyn_declared()
            log("关键模块指纹：启动登记 %d 个 + 声明式动态源 %d 个（/version 可查；懒加载的 3s 一轮补登记）" % (_nf, _nd))
        except Exception as e:
            log("关键模块指纹启动失败（/version 将报不一致）：%r" % (e,))
    else:
        log("关键模块指纹不可用（/version 将报不一致）：%s" % _MODFP_ERR)
    _spawn_worker()
    threading.Thread(target=warmup, daemon=True).start()
    _start_prewarm()
    _start_vision_prewarm()
    threading.Thread(target=_jsonline_serve, args=(JSONLINE_PORT,), name="spine-jsonline", daemon=True).start()

    # 感官总线（/sense）：五个采样线程 + 环形落盘，只读、绝不碰键鼠。
    # 放在 SRV 就绪前起，是为了 /sense/cursor 一可用就有内容；起不来不挡服务（/sense 报 500 说原因）。
    if _SENSE is not None:
        try:
            _SENSE.start()
            log("感官总线就绪 ring=%s max=%d periods=%s 窗口warm=%ss"
                % (_SENSE.RING_PATH, _SENSE.RING_MAX, _SENSE.PERIODS, _SENSE.WARM_S))
        except Exception as e:
            log("感官总线启动失败（/sense 将报 500）：%r" % (e,))
    else:
        log("感官总线不可用（/sense 将报 500）：%s" % _SENSE_ERR)

    SRV = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    SRV.daemon_threads = True          # 排空时 server_close() 不等 handler 线程，靠 DRAINING 的 503 收口
    _write_state()
    threading.Thread(target=_state_heartbeat, name="spine-state", daemon=True).start()

    # Windows 上 Ctrl+Break / 关窗口发 SIGBREAK：走同一条排空路径（不静默丢正在跑的任务）。
    try:
        import signal as _signal
        if hasattr(_signal, "SIGBREAK"):
            def _on_sigbreak(signum, frame):
                log("收到 SIGBREAK（%s）→ 走优雅停机" % signum)
                _begin_drain("sigbreak")
            _signal.signal(_signal.SIGBREAK, _on_sigbreak)
    except Exception as e:
        log("SIGBREAK 钩子装不上（不影响启动）：%r" % (e,))

    # 2026-12-13（节点 f0bda03d）：横幅要能回答「这次到底拦不拦、这个值谁给的」。
    # auth=off 是逃生开关，生效时必须是一眼能看见的两个词（auth=off ESCAPE），不是夹在别的字段里。
    _bm, _bsrc, _besc = _auth_state()
    log("反射服务启动 :%d version=%s epoch=%d auth=%s%s source=%s spine_dir=%s token=%s metrics=%s"
        % (PORT, VERSION, EPOCH["n"], _bm, " ESCAPE" if _besc else "", _bsrc,
           SPINE_DIR, TOKEN_FILE,
           "on" if _METRICS is not None else ("off:" + _METRICS_ERR)))
    # 2026-12-13（节点 f0bda03d，review-1 m3）：旧块用启动期 AUTH_MODE 判 auto、文案还写着
    # 「默认值是否改 on 待她拍板」——默认值早已是 on，而且运行中切模式它一点都看不见。现在两件事分开：
    #   ① 启动这一刻只报事实：auto 是被点名的、本轮不拦、横幅已打 ESCAPE；
    #   ② 之后每次模式/来源变化由 _auth_watch 打一行 AUTH-ESCAPE（off 与 auto 同等留痕）。
    # 结构约定（测试_服务鉴权.py E 项）：auto 的显式告警必须绑在 `AUTH_MODE == "auto"` 这个判定上。
    # AUTH_MODE 是导入期读到的值、_bm 是 main() 里现读的值，启动这一瞬同源；取「或」是为了
    # 既满足该判据，又不在两者万一不同（导入到 main 之间文件被改）时漏喊。
    if AUTH_MODE == "auto" or _bm == "auto":
        log("AUTH-ESCAPE at start: auth auto 由 %s 点名 —— 本轮不拦 token，横幅/healthz 已标 ESCAPE"
            % (_bsrc,))

    def _auth_watch():
        """运行中每 2s 看一眼（与 auth_mode 的缓存同一个窗口）：模式/来源一变就留一行。

        为什么要常驻看：/healthz 是拉取式的，没人看的时候她把文件写成 off/auto 这件事
        就一点痕迹都没有；intention 要的是每次逃生生效都留痕（review-1 m3）。
        """
        _last = (_bm, _bsrc, _besc)
        while True:
            time.sleep(2.0)
            try:
                _cur = _auth_state()
            except Exception:
                continue
            if _cur == _last:
                continue
            _last = _cur
            if _cur[2]:
                log("AUTH-ESCAPE mode=%s source=%s —— 不拦 token（POST/GET 全放行）" % (_cur[0], _cur[1]))
            else:
                log("AUTH-ENFORCE mode=%s source=%s —— 恢复强制校验" % (_cur[0], _cur[1]))

    threading.Thread(target=_auth_watch, name="spine-auth-watch", daemon=True).start()
    log("健康探针 /healthz 就绪；状态文件 %s（每 5s 心跳）；test_verbs=%s inject_hang=%ss"
        % (STATE_FILE, TEST_VERBS, INJECT_HANG))
    log("同源校验 /version 就绪（免 token）：对账用 python 工具\\界面反射\\版本对账.py")

    if INJECT_HANG > 0:
        # 合成任务进串行队列，worker 里睡 N 秒（不产出业务结果）——用来造 oldest_task_age_s 增长，
        # 同时 HTTP 必须照常可答（这正是 /healthz 存在的理由）。
        # 走 _task_submit 而不是裸 serial：只有落在 TASKS 里的任务才算「未完成任务」，
        # /healthz 的 oldest_task_age_s / queue 才看得见这个积压，排空时它也会被记进中断文件。
        def _inject():
            time.sleep(0.5)
            snap = _task_submit("inject-hang", "__sleep__", {"seconds": INJECT_HANG}, internal=True)
            log("--inject-hang 已投递 %.1fs 合成任务 %s（worker 里睡，HTTP 照常）"
                % (INJECT_HANG, snap.get("task_id")))
        threading.Thread(target=_inject, name="spine-inject-hang", daemon=True).start()

    # 2026-12-08（review-1 m5）：启动先扫一遍「有 signal 没有 runner」的残留（后台线程，
    # 不挡端口就绪；结果进 /health.sweep）。
    def _sweep_bg():
        global _SWEEP
        try:
            _SWEEP = _sweep_stale()
        except Exception as _e:
            _SWEEP = dict(_SWEEP, err=repr(_e))
    threading.Thread(target=_sweep_bg, name="spine-sweep", daemon=True).start()

    try:
        SRV.serve_forever(poll_interval=0.2)
    finally:
        log("serve_forever 退出（pid=%d）" % os.getpid())


if __name__ == "__main__":
    main()
