# -*- coding: utf-8 -*-
"""测试_反射服务_鉴权回执.py —— P0 `service-unauth-response-leaks-secret` 与
`service-auth-default-weakened-in-tree` 的回归用例（2026-12-12）。

为什么要单独一个文件：这两条只碰 反射服务.py 的**默认值 + 回执出口**，不需要真窗口、
不碰别人的批（脊髓统.py / 窗口事件.py / 落盘.py / 事件流.py / 指标.py 一律只读）。
已有的 测试_服务鉴权.py 另有崩溃 issue（_run_e2e.py 缺失），这里不碰它。

用法：python 测试_反射服务_鉴权回执.py      # 全 PASS 退出 0，否则退出 1

真起服务的部分：随机空闲端口；SPINE_DIR / --state-file / --log-file / --interrupt-log 全部指到
`.tmp/` 下的临时目录；`SPINE_VISION_PORT=0`（不碰生产 8812）；`--jsonline-port` 也用随机端口
（不抢 8814）；子进程 CREATE_NO_WINDOW（**不许出可见窗口** —— 她 2026-12-12 17:56 因框乱跳发过火）。
跑完必关：terminate → 等退出 → 仍在就 kill，再确认端口拒连、进程死透。

断言（白名单口径，不靠黑名单列举）：
  A1 auth 默认值 == "on"：没有 SPINE_AUTH、没有 spine-auth.txt 时 _auth_setting() 给 "on"，
     AUTH_MODE / auth_mode() 同值；只有显式配置（环境变量或文件）才允许别的值。
  A2 让位闸在且默认生效：_yield_gate 存在、可调用、fail-closed；_input_job 对 MOVING 动作
     **先过闸再 spawn**，被拒时回执 used_gate=yield / sent_bytes=0。
  A3 无 token 的 GET/POST：回执里不含任何密钥原值（真 token 一个字节都不出现），且凭据类键
     只允许白名单里的元信息（token_file / auth / token_seen …）。
  A4 /panel 不发活 token：无凭证 401 且响应体里没有 token；带对 token（Bearer 或 ?token=）
     才给页面，且页面里确实有 token（证明面板没被弄坏）。
  A5 auto 模式不是拿凭据的许可证：spine-auth.txt 写成 auto 后模式当场生效（/authcheck 放行），
     但这次放行必须在运维面看得见——/healthz 报 auth=auto 且 auth_escape=true（escape ≡
     off/auto，指挥者裁定 C1）；无凭证的 /panel 仍然 401、回执里仍然没有 token；写回 on 立刻
     恢复 401。
  A6 来源与留痕只锁不变量（review-2 m2）：(模式, 来源, 逃生) 随配置来源变——无配置 → on/default/
     false、文件写 auto → auto/file/true、SPINE_AUTH=on → on/env/false；运行中切 auto/on 各在
     stdout 留一行 AUTH-ESCAPE mode=auto source=file / AUTH-ENFORCE mode=on source=file；启动横幅
     有同时含 auth= 与 source= 的一行。只判字段名与值域，不钉整行措辞，不钉行号。
"""
import importlib.util
import inspect
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SVC = os.path.join(HERE, "反射服务.py")
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TMP_ROOT = os.path.join(ROOT, ".tmp")

FIXED_TOKEN = "deadbeef" * 6            # 48 位 hex：只给测试进程用（不改服务代码）
TOKEN_RE = re.compile(r"\b[0-9a-f]{48}\b", re.I)   # token 是 48 位 hex；/version 里的 16 位指纹/40 位 sha 不算

# 凭据类键名（用来判「这个键在不在白名单里」）。判的是键，不是值。
SECRET_KEY_RE = re.compile(
    r"(token|secret|passw|pwd|api[_-]?key|credential|authorization|cookie)", re.I)
# 白名单：这些是**元信息**（路径/模式/布尔），无凭证的请求也允许出现。
ALLOWED_META_KEYS = frozenset({
    "token_file", "token_meta", "token_path", "legacy_token_file", "token_hint",
    "auth", "auth_mode", "token_seen", "has_token", "has_legacy_token", "token_ok",
})

FAILS = []


def ok(name, cond, detail=""):
    if cond:
        print("PASS  " + name)
    else:
        print("FAIL  " + name + ("  <- " + str(detail) if detail else ""))
        FAILS.append(name)
    return bool(cond)


# ---------------------------------------------------------------- 工具
def free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def port_closed(port, timeout=6.0):
    """True = 这个端口已经没人 listen（连不上）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = socket.socket()
        s.settimeout(0.4)
        try:
            s.connect(("127.0.0.1", port))
            s.close()
            time.sleep(0.2)
        except Exception:
            s.close()
            return True
    try:
        s.close()
    except Exception:
        pass
    return False


def http(port, path, method="GET", body=None, token=None, timeout=6.0):
    """返回 (status, text)。status=0 表示连接层失败（异常信息在 text 里）。"""
    url = "http://127.0.0.1:%d%s" % (port, path)
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, "EXC %r" % (e,)


def secretish_keys(obj, prefix=""):
    """递归找出「像凭据」的键（不判值）。返回 [(路径, 键名), …]。"""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            p = prefix + "." + ks if prefix else ks
            if SECRET_KEY_RE.search(ks):
                out.append((p, ks))
            out.extend(secretish_keys(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(secretish_keys(v, "%s[%d]" % (prefix, i)))
    return out


def read_log_lines(path):
    """读服务 stdout 文件（子进程 log() 每行 flush，所以运行中也能读到）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except Exception:
        return []


def wait_log_line(path, pred, since=0, timeout=10.0):
    """等到第 since 行之后出现一行满足 pred 的输出。返回 (行或 None, 当前总行数)。"""
    t0 = time.time()
    lines = []
    while time.time() - t0 < timeout:
        lines = read_log_lines(path)
        for ln in lines[since:]:
            if pred(ln):
                return ln, len(lines)
        time.sleep(0.2)
    return None, len(lines)


def load_svc(spine_dir, modname="refl_svc_authreceipt"):
    """in-process 载入 反射服务.py（只读；SPINE_DIR 指临时目录，不碰生产凭据）。"""
    os.environ["SPINE_DIR"] = spine_dir
    os.environ.pop("SPINE_AUTH", None)
    spec = importlib.util.spec_from_file_location(modname, SVC)
    m = importlib.util.module_from_spec(spec)
    sys.modules[modname] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------- A1 默认值
def t_a1_default_on(m, tmpdir):
    ok("A1 没有 spine-auth.txt 时 _auth_setting() == 'on'",
       m._auth_setting() == "on", m._auth_setting())
    ok("A1 AUTH_MODE == 'on'", m.AUTH_MODE == "on", m.AUTH_MODE)
    ok("A1 auth_mode() == 'on'", m.auth_mode() == "on", m.auth_mode())
    ok("A1 spine-auth.txt 不存在（真没配置）",
       not os.path.exists(os.path.join(tmpdir, "spine-auth.txt")))

    # 显式配置优先：环境变量
    os.environ["SPINE_AUTH"] = "auto"
    try:
        ok("A1 SPINE_AUTH=auto 时取配置值 auto", m._auth_setting() == "auto", m._auth_setting())
        ok("A1 SPINE_AUTH=auto 时 auth_mode() 也是 auto", m.auth_mode() == "auto", m.auth_mode())
    finally:
        os.environ.pop("SPINE_AUTH", None)

    # 显式配置优先：文件（写空文件也要按 on 走 —— 空内容不等于放行）
    p = os.path.join(tmpdir, "spine-auth.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("   \n")
    try:
        ok("A1 spine-auth.txt 是空白时回落 'on'（空白≠放行）", m._auth_setting() == "on",
           repr(m._auth_setting()))
    finally:
        os.remove(p)


# ---------------------------------------------------------------- A2 让位闸
def t_a2_yield_gate(m):
    ok("A2 _yield_gate 存在且可调用", callable(getattr(m, "_yield_gate", None)))

    # 桩：闸门.py check() 两种结果
    class _Gate:
        verdict = (0, "")
        @staticmethod
        def check():
            return _Gate.verdict
    old_gate = sys.modules.get("闸门")
    sys.modules["闸门"] = _Gate
    try:
        _Gate.verdict = (0, "self-test: 她没在动键鼠")
        got = m._yield_gate()
        ok("A2 闸门说可以时 _yield_gate() 返回 (True, 原因)",
           isinstance(got, tuple) and got[0] is True and isinstance(got[1], str), got)
        _Gate.verdict = (3, "她 0.5 秒前还在动键鼠，让开")
        got = m._yield_gate()
        ok("A2 闸门说拦时 _yield_gate() 返回 (False, 原因)",
           isinstance(got, tuple) and got[0] is False and "让开" in str(got[1]), got)
    finally:
        if old_gate is None:
            sys.modules.pop("闸门", None)
        else:
            sys.modules["闸门"] = old_gate

    # 闸门炸了必须 fail-closed
    class _Boom:
        @staticmethod
        def check():
            raise RuntimeError("闸门.py 调不通（测试桩）")
    old_gate = sys.modules.get("闸门")
    sys.modules["闸门"] = _Boom
    try:
        got = m._yield_gate()
        ok("A2 闸门抛异常时 fail-closed（返回 False）",
           isinstance(got, tuple) and got[0] is False and "不可用" in str(got[1]), got)
    finally:
        if old_gate is None:
            sys.modules.pop("闸门", None)
        else:
            sys.modules["闸门"] = old_gate

    # 源码层：_input_job 必须先过闸再 spawn 动作.ps1
    # 锚点用 spawn 那行里的字面量（docstring 里也提到 动作.ps1，不能拿它当顺序判据）
    src = inspect.getsource(m._input_job)
    i_gate = src.find("_yield_gate()")
    i_spawn = src.find('os.path.join(HERE, "动作.ps1")')
    ok("A2 _input_job 里先调 _yield_gate 再 spawn 动作.ps1",
       0 <= i_gate < i_spawn, "gate@%d spawn@%d" % (i_gate, i_spawn))

    # 行为层：闸门拒时不许 spawn、不许产生字节
    spawned = []
    old_popen = m.subprocess.Popen
    old_gate_fn = m._yield_gate
    old_stop = m._stop_exists
    try:
        m.subprocess.Popen = lambda *a, **k: spawned.append(a) or (_ for _ in ()).throw(
            AssertionError("闸门拒了还 spawn 了：" + repr(a)))
        m._yield_gate = lambda: (False, "她 0.5 秒前还在动键鼠，让开")
        m._stop_exists = lambda: False
        r = m._input_job({"action": "click", "x": 10, "y": 20})
        ok("A2 让位闸拒时回执 used_gate=yield",
           isinstance(r, dict) and r.get("used_gate") == "yield" and r.get("moved") is False, r)
        ok("A2 让位闸拒时 sent_bytes=0 且没有 spawn",
           isinstance(r, dict) and r.get("sent_bytes") == 0 and not spawned, r)
    finally:
        m.subprocess.Popen = old_popen
        m._yield_gate = old_gate_fn
        m._stop_exists = old_stop

    ok("A2 MOVING 含 click/type/key（闸门确实覆盖会动手/打字的动作）",
       all(a in m.MOVING for a in ("click", "type", "key")), m.MOVING)
    ok("A2 probe 不在 MOVING（探测不发字节，不该被闸拦）", "probe" not in m.MOVING)


# ---------------------------------------------------------------- 服务生命周期
HARNESS_SRC = '''# -*- coding: utf-8 -*-
"""测试用启动器：以固定 token 起 反射服务（只写在 .tmp/，不是仓库产物）。

为什么要它：非生产端口（!= 8811）的服务只在内存持有 token、不写盘（_gen_token 的设计就是
别让副本换掉生产凭据）。测试要验证「带对 token 时面板照样可用」，就得知道那个 token。
这里只在测试进程内替换 _gen_token，服务代码一行不改。
"""
import importlib.util, sys
svc, fixed = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("svc_fixed_token", svc)
m = importlib.util.module_from_spec(spec)
sys.modules["svc_fixed_token"] = m
spec.loader.exec_module(m)
m._gen_token = lambda: fixed
sys.exit(m.main(sys.argv[3:]) or 0)
'''


def start_service(tmpdir, port):
    harness = os.path.join(tmpdir, "_起服务_固定token.py")
    with open(harness, "w", encoding="utf-8") as f:
        f.write(HARNESS_SRC)
    env = dict(os.environ)
    env.pop("SPINE_AUTH", None)
    env["SPINE_DIR"] = tmpdir                     # token/STOP/spine-auth.txt 全在临时目录
    env["SPINE_VISION_PORT"] = "0"                # 不碰生产 8812
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, harness, SVC, FIXED_TOKEN,
           "--port", str(port), "--jsonline-port", str(free_port()),
           "--state-file", os.path.join(tmpdir, "服务状态.json"),
           "--log-file", os.path.join(tmpdir, "反射日志.txt"),
           "--interrupt-log", os.path.join(tmpdir, "任务中断.jsonl")]
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000          # CREATE_NO_WINDOW：绝不出可见窗口
    log = open(os.path.join(tmpdir, "svc-stdout.txt"), "w+b")
    p = subprocess.Popen(cmd, cwd=HERE, env=env, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=subprocess.STDOUT, **kw)
    return p, log


def wait_ready(port, proc, timeout=40.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if proc.poll() is not None:
            return False
        s, txt = http(port, "/healthz", timeout=2.0)
        if s == 200 and "uptime_s" in txt:
            return True
        time.sleep(0.3)
    return False


def stop_service(p, port):
    """关服务并确认死透：先 terminate，再等，再 kill；端口必须拒连。"""
    try:
        p.terminate()
    except Exception:
        pass
    try:
        p.wait(timeout=10)
    except Exception:
        try:
            p.kill()
            p.wait(timeout=10)
        except Exception:
            pass
    gone = p.poll() is not None
    closed = port_closed(port)
    ok("关得干净：进程已退出", gone, "poll=%r" % (p.poll(),))
    ok("关得干净：端口 %d 已拒连（没有残留实例）" % port, closed)


# ---------------------------------------------------------------- A3/A4/A5 真服务
def t_a3_no_secret_unauth(port):
    probes = ["/healthz", "/version", "/health", "/metrics", "/capabilities", "/sense",
              "/sense/cursor", "/lease", "/ps", "/mem?task=none", "/task/none", "/status",
              "/interfaces", "/epoch", "/tasks", "/vision", "/icons"]
    leaked = []
    bad_keys = []
    statuses = {}
    for path in probes:
        st, txt = http(port, path)
        statuses[path] = st
        if FIXED_TOKEN in txt or TOKEN_RE.search(txt or ""):
            leaked.append((path, st))
        try:
            obj = json.loads(txt)
        except Exception:
            continue
        for pth, key in secretish_keys(obj):
            if key not in ALLOWED_META_KEYS:
                bad_keys.append((path, pth))
    ok("A3 无 token 的 GET 全都没有密钥原值（%d 条路由）" % len(probes), not leaked, leaked)
    ok("A3 无 token 的 GET 只出现白名单里的凭据类键（元信息）", not bad_keys, bad_keys)

    # 写接口：没 token 一律 401，且回执里不带 token
    leak2 = []
    st_map = {}
    for path, body in (("/input", {"action": "probe"}), ("/run", {"interface": "x"}),
                       ("/authcheck", {}), ("/capabilities", {"x": 1})):
        st, txt = http(port, path, method="POST", body=body)
        st_map[path] = st
        if FIXED_TOKEN in txt:
            leak2.append((path, st))
    ok("A3 无 token 的 POST 一律 401（%s）" % st_map,
       all(v == 401 for v in st_map.values()), st_map)
    ok("A3 401 回执里没有 token", not leak2, leak2)

    # 反向证据：/health 照旧免 token 且 ok=true（脱敏没把免 token 的快路径一起打坏）
    st, txt = http(port, "/health")
    try:
        h = json.loads(txt)
    except Exception:
        h = {}
    ok("A3 /health 免 token 仍可用且 ok 不为 0", st == 200 and h.get("ok") is True, (st, h.get("ok")))
    ok("A3 /health 的 auth 字段 == 'on'", h.get("auth") == "on", h.get("auth"))
    return statuses


def t_a4_panel(port):
    st, txt = http(port, "/panel")
    ok("A4 无凭证 GET /panel → 401", st == 401, st)
    ok("A4 401 回执里没有 token、也没有 40+ 位 hex",
       FIXED_TOKEN not in txt and not TOKEN_RE.search(txt), txt[:120])
    st, txt = http(port, "/panel", token=FIXED_TOKEN)
    ok("A4 带对 token GET /panel → 200", st == 200, st)
    ok("A4 认证通过的面板里确实嵌了 token（面板没被弄坏）", FIXED_TOKEN in txt)
    st, txt = http(port, "/panel?token=" + FIXED_TOKEN)
    ok("A4 /panel?token=<对> → 200（浏览器能直接开）", st == 200, st)
    st, txt = http(port, "/panel?token=" + ("0" * 48))
    ok("A4 /panel?token=<错> → 401", st == 401, st)


def t_a5_auto_not_a_licence(port, tmpdir):
    p = os.path.join(tmpdir, "spine-auth.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("auto\n")
    time.sleep(2.4)                      # auth_mode() 有 2 秒缓存
    st, txt = http(port, "/authcheck", method="POST", body={})
    ok("A5 auto 当场生效：无凭证 POST /authcheck → 200", st == 200, st)
    ok("A5 auto 下 /authcheck 报 auth=auto", '"auth": "auto"' in txt, txt[:160])
    ok("A5 auto 下回执仍不含 token", FIXED_TOKEN not in txt and not TOKEN_RE.search(txt), txt[:120])
    # 2026-12-13（review-1 C1）：auto 也是「没在拦」，必须带逃生标记——放行可以，但看不见不行。
    st, txt = http(port, "/healthz")
    try:
        hz = json.loads(txt)
    except Exception:
        hz = {}
    ok("A5 auto 下 /healthz 报 auth=auto 且 auth_escape=true（点名后必须带 ESCAPE 标记）",
       hz.get("auth") == "auto" and hz.get("auth_escape") is True,
       (st, hz.get("auth"), hz.get("auth_escape")))
    st, txt = http(port, "/panel")
    ok("A5 auto 下无凭证 /panel 仍然 401（模式降级不发凭据）", st == 401, st)
    ok("A5 auto 下 401 体里没有 token", FIXED_TOKEN not in txt, txt[:120])

    with open(p, "w", encoding="utf-8") as f:
        f.write("on\n")
    time.sleep(2.4)
    st, txt = http(port, "/authcheck", method="POST", body={})
    ok("A5 写回 on 后无凭证 POST /authcheck 恢复 401", st == 401, st)
    st, txt = http(port, "/authcheck", method="POST", body={}, token=FIXED_TOKEN)
    ok("A5 带对 token 的 /authcheck 仍 200（鉴权没把正常路拦死）", st == 200, st)


# ---------------------------------------------------------------- A6 来源/留痕不变量
def t_a6_auth_source(tmpdir):
    """m2-1：(模式, 来源, 逃生) 必须随「值从哪来」而变——三档各判一次，不判实现。

    每个档位单独 import 一份服务模块（SPINE_DIR 各指一个临时目录），这样读到的是这一档
    当下的配置，不靠清缓存、不靠 sleep 撞 2 秒窗口。
    """
    d0 = os.path.join(tmpdir, "spine-src-default")
    os.makedirs(d0, exist_ok=True)                      # 目录里没有 spine-auth.txt
    m0 = load_svc(d0, "refl_svc_src_default")
    got = m0._auth_state()
    ok("A6 无 env 无文件 → (on, default, False)", tuple(got) == ("on", "default", False), got)

    d1 = os.path.join(tmpdir, "spine-src-file")
    os.makedirs(d1, exist_ok=True)
    with open(os.path.join(d1, "spine-auth.txt"), "w", encoding="utf-8") as f:
        f.write("auto\n")
    m1 = load_svc(d1, "refl_svc_src_file")
    got = m1._auth_state()
    ok("A6 文件写 auto → (auto, file, True)", tuple(got) == ("auto", "file", True), got)

    # env 压过文件：同一目录里文件仍是 auto，此时 SPINE_AUTH=on 必须改口且来源记 env。
    # load_svc 自己会清 SPINE_AUTH，所以环境变量在 load 之后设。
    m2 = load_svc(d1, "refl_svc_src_env")
    os.environ["SPINE_AUTH"] = "on"
    try:
        got = m2._auth_state()
    finally:
        os.environ.pop("SPINE_AUTH", None)
    ok("A6 SPINE_AUTH=on（文件仍是 auto）→ (on, env, False)",
       tuple(got) == ("on", "env", False), got)


def t_a6_auth_trace(tmpdir):
    """m2-2/m2-3：启动横幅与运行中切换必须留痕——只判字段名与值域，不钉整行措辞。"""
    logpath = os.path.join(tmpdir, "svc-stdout.txt")
    p = os.path.join(tmpdir, "spine-auth.txt")

    # 启动横幅：存在一行同时含 auth= 与 source=，且两个值落在值域内
    banner = None
    for ln in read_log_lines(logpath):
        if "auth=" in ln and "source=" in ln:
            banner = ln
            break
    mo = re.search(r"auth=([a-z]+)(?:\s+ESCAPE)?\s+source=([a-z]+)", banner or "")
    ok("A6 启动横幅有 auth=<on|off|auto> + source=<env|file|default>",
       bool(mo) and mo.group(1) in ("on", "off", "auto")
       and mo.group(2) in ("env", "file", "default"), banner)

    # 从此刻的行数起算，避免把 A5 已经打过的那两行当成这一轮的证据
    since = len(read_log_lines(logpath))

    with open(p, "w", encoding="utf-8") as f:
        f.write("auto\n")
    ln, since = wait_log_line(logpath, lambda s: "AUTH-ESCAPE mode=auto source=file" in s,
                              since=since)
    ok("A6 运行中切 auto → 留一行 AUTH-ESCAPE mode=auto source=file",
       ln is not None, ln or "10s 内没等到（_auth_watch 停了？）")

    with open(p, "w", encoding="utf-8") as f:
        f.write("on\n")
    ln, since = wait_log_line(logpath, lambda s: "AUTH-ENFORCE mode=on source=file" in s,
                              since=since)
    ok("A6 运行中切回 on → 留一行 AUTH-ENFORCE mode=on source=file",
       ln is not None, ln or "10s 内没等到（_auth_watch 停了？）")


# ---------------------------------------------------------------- main
def main():
    if not os.path.isdir(TMP_ROOT):
        os.makedirs(TMP_ROOT, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-%d" % os.getpid()
    tmpdir = os.path.join(TMP_ROOT, "auth-receipt-" + stamp)
    os.makedirs(tmpdir, exist_ok=True)
    print("临时目录：" + tmpdir)

    proc = None
    logfh = None
    port = 0
    try:
        # ---- in-process：默认值与让位闸
        m = load_svc(os.path.join(tmpdir, "spine-notouch"))
        os.makedirs(os.path.join(tmpdir, "spine-notouch"), exist_ok=True)
        t_a1_default_on(m, os.path.join(tmpdir, "spine-notouch"))
        t_a2_yield_gate(m)
        t_a6_auth_source(tmpdir)

        # ---- 真起服务
        port = free_port()
        print("起临时实例：port=%d（随机空闲端口，SPINE_DIR/BASE 隔离）" % port)
        proc, logfh = start_service(tmpdir, port)
        if not wait_ready(port, proc):
            ok("服务在 40s 内起来（/healthz 200）", False,
               "见 " + os.path.join(tmpdir, "svc-stdout.txt"))
            return finish()
        ok("服务在 40s 内起来（/healthz 200）", True)
        t_a3_no_secret_unauth(port)
        t_a4_panel(port)
        t_a5_auto_not_a_licence(port, tmpdir)
        t_a6_auth_trace(tmpdir)
        # 先关再汇总：关不干净本身也是断言（她 17:56 因残留/乱跳的框发过火）
        stop_service(proc, port)
        proc = None
        return finish()
    finally:
        if proc is not None:
            stop_service(proc, port)
        if logfh is not None:
            try:
                logfh.close()
            except Exception:
                pass


def finish(proc=None, port=0):
    print("---")
    if FAILS:
        print("FAILED %d 条：" % len(FAILS))
        for n in FAILS:
            print("  - " + n)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
