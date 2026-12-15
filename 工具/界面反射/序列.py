# 序列.py —— 连续操作：按步骤跑「找→过闸→动→验」，每步重新定位（画面变了也不怕）
# 用法: python 序列.py steps.json
# 步骤格式: [{"click":"模板路径"},{"wait":1.0},{"stable":true},{"key":"^v"},{"expect_change":true}]
import sys, os, json, time, socket, uuid, subprocess, tempfile as _tempfile
import traceback    # 2026-12-13（flow-step-status-two-sources E3）：真源写失败收口要留 traceback
import random      # 2026-12-09：成功步证据图抽样
import threading   # 2026-12-08（节点 4ebc9ba6）：看门线程（signal kill / 配额 / 父任务）
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import 动词属性 as _动词属性   # 2026-12-13（flow-danger-verb-lists-divergent）：写/危险/可重做的唯一口径
try:
    import 本地鉴权  # noqa: F401  （给访问 :8811 的请求自动加 token，服务开 SPINE_AUTH=on 时必需）
except Exception:
    pass
import numpy as np, cv2
import 图哈希  # 债 flow-phash-duplicated-from-spine：8x8 均值哈希唯一实现
import 子进程尾 as _尾  # 债 flow-subprocess-json-tail-parse-dup：stdout 末个 JSON 回执只在这里解析
from PIL import ImageGrab
import 抓屏  # 2026-12-13（sense-screenshot-three-impls）：抓屏唯一实现（叶子模块）
import 锁回执 as _锁  # 2026-12-13（core-lock-blocked-receipt-clones）：锁被占/闸门拒回执的唯一构造器
import 落盘 as _落盘  # 2026-12-14 债 flow-sequence-scattered-append-logs：追加统一走这里
import 落地  # 2026-12-14 债 act-type-proof-two-standards：「字落没落」只认这一处判据

# —— Win32 结构体：唯一一份（债 flow-ctypes-struct-inline-redef，2026-12-14）——
# 以前 _fg_focus 与 _caret_point 各在函数体里写一遍逐字相同的 _GTI（12 字段），
# _caret_point 另写 _PT/_RC；字段要动就得改四遍，且看不出它们本该相同。
import ctypes as _ct  # noqa: E402


class _WinGUIThreadInfo(_ct.Structure):
    _fields_ = [("cbSize", _ct.c_uint), ("flags", _ct.c_uint),
                ("hwndActive", _ct.c_void_p), ("hwndFocus", _ct.c_void_p),
                ("hwndCapture", _ct.c_void_p), ("hwndMenuOwner", _ct.c_void_p),
                ("hwndMoveSize", _ct.c_void_p), ("hwndCaret", _ct.c_void_p),
                ("rcL", _ct.c_long), ("rcT", _ct.c_long),
                ("rcR", _ct.c_long), ("rcB", _ct.c_long)]


class _WinPoint(_ct.Structure):
    _fields_ = [("x", _ct.c_long), ("y", _ct.c_long)]


class _WinRect(_ct.Structure):
    _fields_ = [("l", _ct.c_long), ("t", _ct.c_long),
                ("r", _ct.c_long), ("b", _ct.c_long)]



# 2026-12-07（任务对象）：回执里偶尔带 U+FFFD（窗口标题编码残留），
# Windows 下 stdout 是 gbk 时 print 会抛 UnicodeEncodeError 把整个 runner 打死。
# 只放宽错误处理，不改编码——调用方仍按原编码解。
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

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

# 2026-12-13（flow-danger-verb-lists-divergent）：动词属性只查 动词属性.py。
# 原来 _before 里硬编码 ("type","key","run","gate","drag") 判「上轮被杀在步中间能否重来」，
# 同一件事 任务/宏/序列 三处各自维护，同一个动词能给出「危险/写/可重做」三套答案。
def verb_attrs(verb):
    """动词属性（write/danger/idempotent/act/step）——三处共用同一份表。"""
    return _动词属性.attrs(verb)


def step_redoable(verb):
    """上轮被杀在步中间，这一步能不能自动重来：idempotent=True 才放行，否则交人（= 步骤可重做）。"""
    return bool(_动词属性.is_idempotent(verb))


HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
SHOTS = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼")
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
NO_WIN = 0x08000000
# 2026-12-07 fix4b（M2）：单步墙钟上限。--step-timeout 覆盖，默认 60s。
# 一处定义、act() 默认值与任务路径的「超上限即 failed」都用它，免得两处各写一个数。
_STEP_TIMEOUT = 60.0

# ==== 2026-12-07（fix3 B）子进程一律不露脸 ====
# CREATE_NO_WINDOW 之外再叠 STARTUPINFO(SW_HIDE)：本节点（序列.py / 验收脚本）拉起的
# 每个子进程都不许出现可见控制台，避免自己制造「抢前台」的源头。
_SI_CACHE = []


def _SI_HIDE():
    """返回一个 STARTF_USESHOWWINDOW + SW_HIDE 的 STARTUPINFO（缓存一份，构不出来返回 None）。"""
    if _SI_CACHE:
        return _SI_CACHE[0]
    try:
        import ctypes as _ct
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0          # SW_HIDE
        _SI_CACHE.append(si)
        return si
    except Exception:
        _SI_CACHE.append(None)
        return None

# ==== 2026-12-07（fix2）EcoQoS 执行节流：服务是 WMI 拉起的（工具\起程序.py），
# 那条进程树里 Windows 给子进程套 EcoQoS，同一个 pwsh 动作从 1.1s 变成 2.4s、CPU 翻倍。
# 实测（temp\fix2-wmi3.json，WMI 起 pythonw）：plain 2383/1906ms、关执行节流 1027ms、
# 提到 ABOVE_NORMAL 1046ms。动作语义一字没动，只是别让系统把子进程降速。
_PTS_T = None


def _unthrottle(pid):
    """给某个 pid 关掉 EcoQoS 执行速度节流（失败就当没这回事，绝不抛）。"""
    global _PTS_T
    try:
        import ctypes as _ct
        if _PTS_T is None:
            class _PTS(_ct.Structure):
                _fields_ = [("Version", _ct.c_ulong), ("ControlMask", _ct.c_ulong),
                            ("StateMask", _ct.c_ulong)]
            _PTS_T = _PTS
        h = _ct.windll.kernel32.OpenProcess(0x0200, False, int(pid))
        if not h:
            return False
        st = _PTS_T()
        st.Version = 1
        st.ControlMask = 0x1   # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        st.StateMask = 0       # 0 = 不节流
        ok = _ct.windll.kernel32.SetProcessInformation(_ct.c_void_p(h), 4,
                                                       _ct.byref(st), _ct.sizeof(st))
        _ct.windll.kernel32.CloseHandle(_ct.c_void_p(h))
        return bool(ok)
    except Exception:
        return False


try:
    if __name__ == "__main__":
        _unthrottle(os.getpid())   # runner 自己的截图/解码也别被降速
except Exception:
    pass


# ==== 2026-12-09（节点 854e874d）单步时延：开关 / 分段计时 / 内存截图 / 常驻 pwsh 通道 ====
# 口径与读数见 交接\脊髓-单步时延-20261209.md。三件事都不改动作语义：动作.ps1 一行没动，
# 让位闸、前台复核、读回文本校验、幂等/效果判定、回执字段都还在；只换「谁来跑 pwsh」
# 和「截图在哪算哈希」。开关默认开，可在 时延配置.json 或环境变量里关（不写死在代码里）。
PWSH = "pwsh"
_DELAY_CFG_FILE = os.path.join(HERE, "时延配置.json")
_DELAY_CFG = {
    "daemon": {"enabled": True, "idle_exit_s": 600.0, "start_timeout_s": 20.0},
    "cap": {"evidence_sample": 0.05},
    "observe": {"early_exit": True, "max_s": 0.8, "poll_s": 0.2, "confirm_s": 0.12},
}
_CFG_STATE = {"loaded": False, "path": _DELAY_CFG_FILE, "why": ""}
_DAEMON_STATE_FILE = os.path.join(BASE, "运行", "守护", "pwsh通道.json")
_STEP_JSONL = os.path.join(BASE, "运行", "时延", "steps.jsonl")

# 段名固定 15 个：两跑之间段名集合必须一模一样，否则 p50 对不上（时延分解.py 按这张表出表）。
SEG_NAMES = ("resolve", "gate", "foreground", "act", "observe", "cap", "hash", "effect",
             "text", "verify", "retry", "evidence", "persist", "other", "total")


def _delay_cfg_load():
    """读 时延配置.json；缺文件/坏 json 都退回内置默认并把原因留在 _CFG_STATE（不装成功）。"""
    try:
        with open(_DELAY_CFG_FILE, encoding="utf-8") as f:
            j = json.load(f)
        for sec in ("daemon", "cap", "observe"):
            if isinstance(j.get(sec), dict):
                _DELAY_CFG.setdefault(sec, {}).update(j[sec])
        _CFG_STATE.update(loaded=True, why="file")
    except FileNotFoundError:
        _CFG_STATE.update(loaded=False, why="缺文件，用内置默认")
    except Exception as e:
        _CFG_STATE.update(loaded=False, why="读不了：%s" % repr(e)[:120])


def _cfg(path, default):
    cur = _DELAY_CFG
    for k in str(path).split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def _env_flag(name):
    """环境变量开关：None=没设；1/on/true/yes=开；0/off/false/no=关（其余当没设）。"""
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return None
    return str(v).strip().lower() not in ("0", "off", "false", "no")


def cfg_daemon_on():
    v = _env_flag("SPINE_PWSH_DAEMON")
    return bool(_cfg("daemon.enabled", True)) if v is None else bool(v)


def cfg_float(env, path, default):
    v = os.environ.get(env)
    if v is not None and str(v).strip() != "":
        try:
            return float(v)
        except Exception:
            pass
    try:
        return float(_cfg(path, default))
    except Exception:
        return float(default)


def cfg_int(env, path, default):
    """整数型配置：环境变量 > 时延配置.json > 内置默认——与 cfg_float 同一套优先级。"""
    v = os.environ.get(env)
    if v is not None and str(v).strip() != "":
        try:
            return int(float(v))
        except Exception:
            pass
    try:
        return int(float(_cfg(path, default)))
    except Exception:
        return int(default)


def cfg_observe_on():
    v = _env_flag("SPINE_OBSERVE_EARLY")
    return bool(_cfg("observe.early_exit", True)) if v is None else bool(v)


class _Prof(object):
    """一步之内按段累计毫秒。段名固定（SEG_NAMES），未发生的段记 0——集合恒定才可比。

    other = 本步墙钟 - 已记段之和（python 自身开销/没归段的零碎），不是误差掩盖：
    它单列报出来，落在回执里谁都看得见。
    """

    def __init__(self):
        self.started = time.time()
        self.t = {k: 0.0 for k in SEG_NAMES if k not in ("other", "total")}

    def add(self, seg, ms):
        if seg in self.t:
            self.t[seg] += max(0.0, float(ms))

    def snapshot(self, total_ms=None):
        d = {k: int(round(v)) for k, v in self.t.items()}
        if total_ms is None:
            total_ms = (time.time() - self.started) * 1000.0
        d["total"] = int(round(max(0.0, float(total_ms))))
        d["other"] = max(0, d["total"] - sum(d[k] for k in self.t))
        return d


_PROF = {"cur": None}


def _prof_add(seg, ms):
    p = _PROF["cur"]
    if p is not None:
        try:
            p.add(seg, ms)
        except Exception:
            pass


class _Shot(object):
    """一次整屏快照：像素留在内存里，哈希进程内算；只有要留证时才落盘。

    2026-12-09：原来每步固定 1 张 PNG（cap）+ 一个 脊髓.py hash 子进程 + 两次 imdecode 读回。
    现在这三笔都省了：png 只在「失败」或「成功抽样命中」时写，哈希直接从内存数组算
    （算法与 脊髓.py ahash 逐字一致：灰度 → 8x8 INTER_AREA → 与均值比 → 64 位 0/1 串）。
    """

    __slots__ = ("img", "path", "t", "_h")

    def __init__(self, img):
        self.img = img
        self.path = ""
        self.t = time.time()
        self._h = None

    def hash(self):
        if self._h is None:
            _t = time.time()
            self._h = _phash(self.img)
            _prof_add("hash", (time.time() - _t) * 1000.0)
        return self._h

    def save(self, tag="seq"):
        if self.path:
            return self.path
        _t = time.time()
        try:
            d = os.path.join(SHOTS, time.strftime("%Y%m%d"))
            os.makedirs(d, exist_ok=True)
            if self.img is not None:
                ok, buf = cv2.imencode(".png", self.img)
                if ok:
                    # 2026-12-09（节点 854e874d fix-2）：原来的名字只到毫秒，同一毫秒里的两张图
                    # （抽样连拍、失败+抽样同刻）会**互相覆盖**——盘上文件比证据少，事后看上去像
                    # 「少存了一张」，没有任何报错。改成 O_EXCL 独占创建，撞名就换下一个名字。
                    data = buf.tobytes()
                    base = "%s-%s-%03d" % (time.strftime("%H%M%S"), tag,
                                           int(time.time() * 1000) % 1000)
                    for _n in range(1000):
                        p = os.path.join(d, base + ("" if not _n else "-%d" % _n) + ".png")
                        try:
                            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                                         | getattr(os, "O_BINARY", 0), 0o666)
                        except FileExistsError:
                            continue
                        try:
                            with os.fdopen(fd, "wb") as f:
                                f.write(data)
                        except Exception:
                            try:
                                os.unlink(p)      # 写一半失败别留半张图冒充证据
                            except Exception:
                                pass
                            raise
                        self.path = p
                        break
                    else:
                        # 撞名 1000 次还拿不到名字 = 落盘没成；不许返回空串装成「不需要证据」。
                        log("证据落盘失败 tag=%s：1000 次撞名仍未拿到文件名" % tag)
                else:
                    log("证据落盘失败 tag=%s：cv2.imencode 返回 False（图坏了？）" % tag)
        except Exception:
            pass
        finally:
            _prof_add("evidence", (time.time() - _t) * 1000.0)
        return self.path

    def __str__(self):
        return self.path or ""


def _phash(img, size=8):
    """进程内 8x8 均值哈希——实现只在 图哈希.py:bits()（债 flow-phash-duplicated-from-spine）。"""
    try:
        if img is None:
            return None
        return 图哈希.bits(img, size)
    except Exception:
        return None


def _sp_img(x):
    """_Shot / 路径 / ndarray → BGR 数组。effect 与哈希都从这里拿图，不再经 PNG 落盘读回。"""
    try:
        if x is None:
            return None
        if isinstance(x, _Shot):
            return x.img
        if isinstance(x, str):
            return _imread(x)
        return x
    except Exception:
        return None


def _ev(x, tag="fail"):
    """证据路径：_Shot 立刻落盘（失败必存、成功抽样存）；字符串原样返回；None → 空串。

    2026-12-09（节点 854e874d fix-1）：签名带 tag。调用点 `_ev(after, "sample")` 以前撞上
    单参签名 → TypeError 被外层 `except: pass` 吞掉，抽样证据一张都没落地。现在 tag 透传给
    `_Shot.save(tag)`，文件名里的标记就是「谁要的这张图」。
    """
    try:
        if isinstance(x, _Shot):
            return x.save(tag)
        return str(x or "")
    except Exception as e:          # 落盘失败不许再静默：留一行，别让「没证据」看起来像「不需要证据」
        log("证据落盘失败 tag=%s：%s: %s" % (tag, type(e).__name__, e))
        return ""


_DAEMON = {"obj": None, "last_src": "off", "last_err": "", "spawned": 0}
_DAEMON_TOK = {"v": "", "at": 0.0}
_DAEMON_TRY = {"at": 0.0}
_DAEMON_TOKEN_FILE = os.path.join(BASE, "运行", "守护", "pwsh通道.token")
_DAEMON_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_pwsh守护.py")


def _daemon_port():
    try:
        return cfg_int("SPINE_DAEMON_PORT", "daemon.port", 8899)
    except Exception:
        return 8899


def _daemon_token():
    """读共享密钥（守护启动时写；读不到就空串，守护会拒，调用方回退短命 pwsh）。"""
    if _DAEMON_TOK["v"] and (time.time() - _DAEMON_TOK["at"]) < 30:
        return _DAEMON_TOK["v"]
    try:
        with open(_DAEMON_TOKEN_FILE, encoding="utf-8") as f:
            _DAEMON_TOK.update(v=f.read().strip(), at=time.time())
        return _DAEMON_TOK["v"]
    except Exception:
        return ""


def _daemon_send(req, timeout=3.0):
    """一次请求一行 JSON（127.0.0.1）；回 dict，连不上/回包坏 → None。"""
    try:
        s = socket.create_connection(("127.0.0.1", _daemon_port()), timeout=timeout)
    except Exception as e:
        _DAEMON["last_err"] = repr(e)[:160]
        return None
    try:
        s.settimeout(timeout)
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf and len(buf) < 8 * 1024 * 1024:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        if b"\n" not in buf:
            return None
        try:
            return json.loads(buf.split(b"\n", 1)[0].decode("utf-8", "replace"))
        except Exception:
            return None
    except Exception as e:
        _DAEMON["last_err"] = repr(e)[:160]
        return None
    finally:
        try:
            s.close()
        except Exception:
            pass


def _daemon_ping(timeout=0.5):
    """探活。token 对不上（守护换过一代）就地刷新密钥重试一次——
    否则会拿旧 token 一直敲到 20s 超时，白等一轮（2026-12-09 实测 21.5s 白等）。"""
    tok = _daemon_token()
    r = _daemon_send({"token": tok, "ping": True}, timeout=timeout)
    if r and r.get("ok"):
        return r
    _err = str((r or {}).get("error") or "")
    if "token" in _err:
        _DAEMON_TOK.update(v="", at=0.0)
        r = _daemon_send({"token": _daemon_token(), "ping": True}, timeout=timeout)
        if r and r.get("ok"):
            return r
    return None


def _daemon_spawn():
    """按需拉起共享守护（detached：本进程退出后它继续活着，空闲自退）。"""
    tok = uuid.uuid4().hex
    try:
        os.makedirs(os.path.dirname(_DAEMON_STATE_FILE), exist_ok=True)
    except Exception:
        pass
    args = [sys.executable, _DAEMON_SCRIPT, "--port", str(_daemon_port()),
            "--idle", str(cfg_float("SPINE_DAEMON_IDLE_S", "daemon.idle_exit_s", 600.0)),
            "--token", tok]
    flags = 0x00000008 | 0x00000200 | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        subprocess.Popen(args, cwd=BASE, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception as e:
        _DAEMON["last_err"] = "拉起守护失败：%s" % repr(e)[:150]
        return False
    _DAEMON["spawned"] = int(_DAEMON["spawned"]) + 1
    _DAEMON_TRY["at"] = time.time()
    _DAEMON_TOK.update(v="", at=0.0)     # 新守护会重写 token 文件，别用上一代的
    return True


def _daemon_ensure():
    """确认有一条能用的守护；没有就拉一次。返回 True/False，绝不抛。"""
    if not cfg_daemon_on():
        _DAEMON["last_src"] = "off"
        return False
    if _daemon_ping():
        _DAEMON["last_err"] = ""      # 通了就不留上次「连不上」的噪声
        return True
    if time.time() - _DAEMON_TRY["at"] < 3.0:      # 刚试过且没成，本步别再 spawn
        return False
    _DAEMON_TRY["at"] = time.time()
    if not _daemon_spawn():
        return False
    deadline = time.time() + cfg_float("SPINE_DAEMON_START_S", "daemon.start_timeout_s", 8.0)
    while time.time() < deadline:
        time.sleep(0.12)
        if _daemon_ping():
            return True
    _DAEMON["last_err"] = "守护 %.1fs 内没就绪" % cfg_float(
        "SPINE_DAEMON_START_S", "daemon.start_timeout_s", 8.0)
    return False


def _pwsh_call(args, timeout):
    """走常驻通道；返回 (rc, out, "daemon")。接不上/超时/出错 → None，调用方回退短命 pwsh。

    None 不静默：last_src 记成 off（开关关着）或 fallback（该在却没用上），act() 把
    daemon=off / fallback=short-lived 写进回执。
    """
    if not _daemon_ensure():
        if _DAEMON["last_src"] != "off":
            _DAEMON["last_src"] = "fallback"
        return None
    r = _daemon_send({"token": _daemon_token(), "argv": [str(x) for x in args],
                      "timeout": float(timeout)}, timeout=float(timeout) + 5.0)
    if not r or not r.get("ok"):
        _DAEMON["last_src"] = "fallback"
        _DAEMON["last_err"] = str((r or {}).get("error") or "回包坏")[:200]
        return None
    _DAEMON["last_src"] = "daemon"
    _DAEMON["last_err"] = ""
    return int(r.get("rc") or 0), str(r.get("out") or ""), "daemon"


def daemon_status():
    """一行状态：开关、这条调用用的通道、守护是否在、重启次数（读状态文件，不打网络）。"""
    st = {}
    try:
        with open(_DAEMON_STATE_FILE, encoding="utf-8") as f:
            st = json.load(f) or {}
    except Exception:
        st = {}
    return {"on": bool(cfg_daemon_on()), "src": _DAEMON["last_src"],
            "up": bool(st.get("up")), "pid": int(st.get("pid") or 0),
            "pwsh_pid": int(st.get("pwsh_pid") or 0),
            "spawns": int(_DAEMON["spawned"]), "restarts": int(st.get("restarts_total") or 0),
            "served": int(st.get("served") or 0), "why": str(st.get("why") or ""),
            "err": _DAEMON["last_err"], "cfg": _CFG_STATE.get("why")}


def _step_timing_log(i, name, prof, ms):
    """把这一步的 12 段写进 运行/时延/steps.jsonl（/metrics 的直方图与时延分解都读它）。

    2026-12-14（债 flow-sequence-scattered-append-logs）：原来自己 `os.replace` 轮转、裸
    `open("a")` 追加——并发跑 4 个任务时两行会交错，轮转也不是原子的。现在走
    `落盘.append_jsonl`（跨进程取 `steps.jsonl.lock`、写这一行前才轮转、抢不到锁就跳过这一行）。
    `fsync=False`：这是流水（丢了尾巴不影响判据），与窗口事件.py 同一档；多带一个 `seq`
    字段，正好给「读增量」当游标。
    """
    try:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "task": _CUR_TASK.get("id") or "",
               "step": int(i), "kind": str(name), "ms": int(ms or 0),
               "src": _DAEMON["last_src"], "seg": dict(prof or {})}
        _落盘.append_jsonl(_STEP_JSONL, rec, fsync=False, rotate_bytes=8 * 1024 * 1024,
                           keep=1, lock=True, lock_giveup="skip")
    except Exception:
        pass


_delay_cfg_load()

_TRACE_TIMING = "--trace-timing" in sys.argv


def _trace_print(i, name, r):
    """--trace-timing：每步把 12 段按「耗时多的在前」打一行，便于人眼定位是谁慢。"""
    try:
        p = r.get("prof") or {}
        segs = [(k, v) for k, v in p.items() if k not in ("total", "other")]
        segs.sort(key=lambda kv: -kv[1])
        body = " ".join("%s=%d" % (k, v) for k, v in segs)
        print("[trace] step %-3d %-9s total=%dms %s" % (i, name, int(p.get("total") or r.get("ms") or 0), body),
              flush=True)
    except Exception:
        pass


def _fg_lock(hwnd, tries=8, wait=0.15):
    """把指定 hwnd 抢回前台，并复核到「GetForegroundWindow()==hwnd」（2026-12-07 fix3）。
    为什么要有 AttachThreadInput：外部控制台一闪而过时，前台锁在别的线程手里，
    单纯 SetForegroundWindow 常常只闪一下就弹回；把自己挂进那个前台线程的输入队列再抢才稳。
    失败返回 False，调用方自己决定是记失败步还是继续。"""
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        k = _ct.windll.kernel32
        hwnd = int(hwnd or 0)
        if not hwnd:
            return False
        for _ in range(max(1, int(tries))):
            if int(u.GetForegroundWindow() or 0) == hwnd:
                return True
            u.ShowWindow(_ct.c_void_p(hwnd), 9)          # SW_RESTORE
            _fg = int(u.GetForegroundWindow() or 0)
            _t1 = u.GetWindowThreadProcessId(_ct.c_void_p(_fg), None) if _fg else 0
            _t2 = k.GetCurrentThreadId()
            _att = False
            if _t1 and int(_t1) != int(_t2):
                _att = bool(u.AttachThreadInput(int(_t1), int(_t2), True))
            u.SetForegroundWindow(_ct.c_void_p(hwnd))
            u.BringWindowToTop(_ct.c_void_p(hwnd))
            # 2026-12-07 fix3：SwitchToThisWindow 是不产生输入事件里最强的一招（老 API，
            # 绕过前台锁），控制台窗口抢走前台时比 SetForegroundWindow 稳。
            try:
                u.SwitchToThisWindow(_ct.c_void_p(hwnd), True)
            except Exception:
                pass
            if _att:
                u.AttachThreadInput(int(_t1), int(_t2), False)
            time.sleep(wait)
            if int(u.GetForegroundWindow() or 0) == hwnd:
                return True
            # 2026-12-07 fix3（关键）：**不许**在这里按 ALT 松锁。
            # 输入序列.ps1:109 的让位闸读 GetLastInputInfo，keybd_event 也算「刚有人动键鼠」，
            # 于是下一条 act() 直接被它拦成 `SKIP 她 1.5 秒前还在动键鼠`（rc=1，动作根本没发），
            # 整步记失败——temp\%TEMP%\序列-act-fail.log 里两条 12:30:2x / 12:30:3x 就是它，
            # 而这两次正好都是「刚有控制台抢过前台、_fg_lock 走了 ALT 分支」的步。
            # 现在只重试窗口 API（SetForegroundWindow / BringWindowToTop），不产生任何输入事件。
            u.ShowWindow(_ct.c_void_p(hwnd), 5)          # SW_SHOW
            u.SetWindowPos(_ct.c_void_p(hwnd), _ct.c_void_p(-1), 0, 0, 0, 0, 0x0003)  # HWND_TOPMOST→noback
            u.SetWindowPos(_ct.c_void_p(hwnd), _ct.c_void_p(-2), 0, 0, 0, 0, 0x0003)  # HWND_NOTOPMOST
        return int(u.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


def _fg_lock_timed(hwnd, tries=8, wait=0.15):
    """_fg_lock 的计时壳（2026-12-09）：抢前台整段记在 foreground 段。
    口径不变——只是把耗时记下来，成功与否仍由 _fg_lock 自己决定。"""
    t = time.time()
    try:
        return _fg_lock(hwnd, tries, wait)
    finally:
        _prof_add("foreground", (time.time() - t) * 1000.0)


_EDIT_CACHE = {}


def _edit_child(hwnd):
    """在窗口 hwnd 下找真正的输入控件（class 含 Edit）；找不到就退回 hwnd 自己。
    带缓存 + IsWindow 复核：每一步都重枚举子控件是白花的钱。"""
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        top = int(hwnd or 0)
        if not top:
            return 0
        _e = _EDIT_CACHE.get(top)
        if _e and u.IsWindow(_ct.c_void_p(int(_e))):
            return int(_e)
        for ch in _children(top):
            buf = _ct.create_unicode_buffer(64)
            u.GetClassNameW(_ct.c_void_p(int(ch)), buf, 63)
            if "edit" in (buf.value or "").lower():
                _EDIT_CACHE[top] = int(ch)
                return int(ch)
        return top
    except Exception:
        return int(hwnd or 0)


def _edit_sel(hwnd):
    """只读复核：对输入控件发 EM_GETSEL(0xB0) + WM_GETTEXTLENGTH(0xE) → (sel_start, sel_end, len)。
    用途是「补打前确认上一次的字到底落没落」：不发任何输入、不改控件。取不到返回 None。"""
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        h = _edit_child(hwnd)
        if not h:
            return None
        _r = int(u.SendMessageW(_ct.c_void_p(h), 0x00B0, 0, 0))
        _n = int(u.SendMessageW(_ct.c_void_p(h), 0x000E, 0, 0))
        return (_r & 0xFFFF, (_r >> 16) & 0xFFFF, _n)
    except Exception:
        return None


def _fg_focus():
    """前台线程的焦点控件句柄（跨进程只读）。用途：确认键盘焦点真在正文控件上——
    2026-12-07 fix3：有一次前台已经是靶窗、抢回来了，但焦点落在窗口框而不是正文，
    SendInput(unicode) 连发 3 次一个字没进（WM_GETTEXT 100 字一个字没变）。取不到返回 0。"""
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        fg = int(u.GetForegroundWindow() or 0)
        if not fg:
            return 0
        tid = int(u.GetWindowThreadProcessId(_ct.c_void_p(fg), None))

        _GTI = _WinGUIThreadInfo
        g = _GTI()
        g.cbSize = _ct.sizeof(_GTI)
        if not u.GetGUIThreadInfo(_ct.c_uint(tid), _ct.byref(g)):
            return 0
        return int(g.hwndFocus or 0)
    except Exception:
        return 0


def _focus_body(hwnd, edit):
    """把焦点挂回正文控件，**不动插入点**。返回 (ok, 说明)。

    2026-12-07 fix4b（C3）新增。为什么不用「照插入点真点一下」：那一下点击本身会改插入点，
    而拿不到光标位置（焦点不在正文时 GetGUIThreadInfo 的 hwndCaret 不是正文）时唯一能算出的
    落点是控件中心；短文档里控件中心在最后一行之下，点下去等于把插入点送到文档末尾，
    打字就全追加到结尾了。挂焦点不改插入点，是这条路上唯一不破坏语义的修法。
    """
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        k = _ct.windll.kernel32
        if not edit:
            return False, '没有正文控件'
        fg = int(u.GetForegroundWindow() or 0)
        my = int(k.GetCurrentThreadId())
        theirs = int(u.GetWindowThreadProcessId(_ct.c_void_p(fg), None)) if fg else 0
        att = False
        if theirs and theirs != my:
            att = bool(u.AttachThreadInput(my, theirs, True))
        try:
            u.SetForegroundWindow(_ct.c_void_p(int(hwnd)))
            u.BringWindowToTop(_ct.c_void_p(int(hwnd)))
            u.SetFocus(_ct.c_void_p(int(edit)))
            foc = int(u.GetFocus() or 0)
        finally:
            if att:
                u.AttachThreadInput(my, theirs, False)
        if foc == int(edit):
            return True, '挂回正文焦点（插入点不动）'
        return False, '挂焦点失败(focus=%s)' % foc
    except Exception as _e:
        return False, '挂焦点异常(%s)' % _e


def _caret_point(hwnd):
    """正文控件里插入点（拿不到用控件中心）的屏幕坐标，用来把焦点点回正文。取不到返回 None。"""
    try:
        import ctypes as _ct
        u = _ct.windll.user32
        h = _edit_child(hwnd)
        if not h:
            return None
        fg = int(u.GetForegroundWindow() or 0)
        tid = int(u.GetWindowThreadProcessId(_ct.c_void_p(fg), None)) if fg else 0

        _GTI = _WinGUIThreadInfo

        _PT = _WinPoint

        _RC = _WinRect
        pt = None
        if tid:
            g = _GTI()
            g.cbSize = _ct.sizeof(_GTI)
            if u.GetGUIThreadInfo(_ct.c_uint(tid), _ct.byref(g)):
                if int(g.hwndCaret or 0) == int(h) and (g.rcR > g.rcL or g.rcB > g.rcT):
                    pt = _PT(int((g.rcL + g.rcR) // 2), int((g.rcT + g.rcB) // 2))
                    u.ClientToScreen(_ct.c_void_p(int(g.hwndCaret)), _ct.byref(pt))
        if pt is None:
            rc = _RC()
            if not u.GetClientRect(_ct.c_void_p(h), _ct.byref(rc)):
                return None
            pt = _PT(int((rc.l + rc.r) // 2), int((rc.t + rc.b) // 2))
            u.ClientToScreen(_ct.c_void_p(h), _ct.byref(pt))
        return (int(pt.x), int(pt.y))
    except Exception:
        return None


def _ensure_fore(spec, tries=3, wait=0.12):
    """把目标窗口抢回前台并复核（2026-12-07 fix2，fix3 起内部走 _fg_lock）。
    起因：丢字不是点击偏/选区坏，而是打字那几秒被外部控制台抢了前台
    （temp\fix2-c2-diag1.json：step10 len 59→59、sel 26→26；来源见 temp\fix3-fg-steal.jsonl：
    计划任务 \RecycleBinAutoPurge 每 3 分钟、\嘎嘎大鱼-会话巡检 每 5 分钟各闪一个控制台窗口）。
    抢不到就当没做，原来的「前台不是目标就不打字」那道闸还在。"""
    try:
        import 目标 as _T
        _w = _T.pick_window(spec) if spec else None
        win = _w[0] if isinstance(_w, tuple) else _w
        return _fg_lock_timed(int((win or {}).get("hwnd") or 0), tries, wait)
    except Exception:
        return False


def log(m):
    """runner 侧日志：stdout 断了也不许把 runner 打死（review-4 m4 同口径）。"""
    try:
        print(m, flush=True)
    except Exception as _e:
        try:
            sys.stderr.write("[log-degraded] " + str(m) + "  (" + repr(_e) + ")\n")
            sys.stderr.flush()
        except Exception:
            pass


# ==== 编码兜底（2026-12-07 任务对象 m2）：解子进程输出时不许静默吃替换字符 ====
# 回执里 25~36 个 U+FFFD 的根因：pwsh 在这台机器上打 gbk，旧代码按 utf-8 + errors="replace" 解。
# 现在的口径：先严格 utf-8，失败退 gbk；仍有替换字符 → 回执记 encoding_replaced=true，
# 并把原始字节 hex 前 64 字节落到 artifact\encoding\（审计文件里出现静默乱码就算没修好）。
_ENC = {"replaced": False, "step_hit": False, "notes": []}
_CUR_TASK = {"id": ""}


def _enc_dir():
    try:
        if _CUR_TASK["id"]:
            import 任务 as _T
            return os.path.join(_T.artifact_dir(_CUR_TASK["id"]), "encoding")
    except Exception:
        pass
    return os.path.join(BASE, "运行", "任务", "_adhoc", "artifact", "encoding")


def _dump_bytes(raw, tag="out"):
    try:
        d = _enc_dir()
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "%s-%s.hex" % (time.strftime("%Y%m%d-%H%M%S"), tag))
        with open(p, "w", encoding="utf-8") as f:
            f.write(raw[:64].hex())
        return p
    except Exception:
        return ""


def _dec(raw, tag="out"):
    """bytes → str：utf-8 → gbk → utf-8(replace)。最后一步发生时留痕（flag + 原始字节 hex）。"""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for cand in ("utf-8", "gbk"):
        try:
            return raw.decode(cand)
        except UnicodeDecodeError:
            continue
    t = raw.decode("utf-8", errors="replace")
    if "\ufffd" in t:
        _ENC["replaced"] = True
        _ENC["step_hit"] = True
        _ENC["notes"].append(_dump_bytes(raw, tag))
    return t


def _run(args, **kw):
    """subprocess.run 的替身：拿字节自己解（带编码兜底记录），调用方照旧用 .stdout/.stderr/.returncode。
    2026-12-07（fix2）：改用 Popen，子进程一出生就关掉 EcoQoS 执行节流（WMI 树里 pwsh 会慢一倍）。"""
    kw.pop("text", None)
    kw.pop("encoding", None)
    kw.pop("errors", None)
    cap = kw.pop("capture_output", True)
    if cap:
        kw.setdefault("stdout", subprocess.PIPE)
        kw.setdefault("stderr", subprocess.PIPE)
    timeout = kw.pop("timeout", None)
    inp = kw.pop("input", None)
    kw.setdefault("creationflags", NO_WIN)
    # 2026-12-07（fix3 B）：CREATE_NO_WINDOW 只保证「没有控制台」，可有些场景下
    # 子进程仍会短暂激活一个窗口并抢走前台（计划任务那类控制台就是这样偷走打字）。
    # 本节点自己拉起的子进程统一再加一层 STARTUPINFO：SW_HIDE，别让它出现在台面上。
    kw.setdefault("startupinfo", _SI_HIDE())
    p = subprocess.Popen(args, **kw)
    _unthrottle(p.pid)
    try:
        so, se = p.communicate(input=inp, timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise
    return subprocess.CompletedProcess(args, p.returncode,
                                       _dec(so if so is not None else b"", "stdout"),
                                       _dec(se if se is not None else b"", "stderr"))

# ==== 恢复链（2026-11-28 recovery）：失败分类→策略→放弃，失败路径接上 恢复.py ====
try:
    import 恢复 as _恢复
except Exception:
    _恢复 = None
try:
    import 编译 as _编译
except Exception:
    _编译 = None


def record_experiment(kind, name, task, results, failed, ok_n, steps_n):
    """一次序列跑完的审计行：写 训练/ui-detect/实验数据.jsonl（写不进就吞，不改退出码）。

    2026-12-14（P3 flow-main-tail-duplicated）：这个记录块原来在 _main_task 与 main 里
    各抄一份，字段顺序靠人肉同步；两处差别只有 kind / name / task 三值，其余全同。
    """
    try:
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "kind": kind,
               "name": name, "task": task, "ok": failed == 0,
               "ms": sum(r.get("ms", 0) for r in results),
               "extra": {"steps": steps_n, "ok_steps": ok_n, "failed_step": failed}}
        p = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")
        # 2026-12-14（债 flow-sequence-scattered-append-logs）：裸 open("a") 改走 落盘（带锁）。
        _落盘.append_jsonl(p, rec, fsync=False, lock=True, lock_giveup="skip")
    except Exception:
        pass


def run_step_ok(rc, blob, expect=None):
    """子进程步算不算「成」：rc==0，且（给了 expect 时）输出里含它。

    2026-12-14（P2 flow-main-tail-duplicated 同源债）：这条规则原来在 序列.py 与
    宏.py:1147 `_run_ok` 各写一份，宏 那份已降为薄转发到这里。改判据只改这一处。"""
    return rc == 0 and ((expect in blob) if expect else True)


def _recover_attach(r, i, name, st_text, tr, evidence_path="", target=None, count=False):
    """把恢复链判定（分类/策略/放弃）附到失败回执 r 上（原地改）。target 是定位目标短名。

    `count=True` 表示**这条路上没有 恢复.drive**，本函数要负责把失败记进 Tracker（见下）。
    """
    if _恢复 is None:
        return
    cls = _恢复.classify(r)
    # 2026-12-14（债 flow-two-recovery-drivers）：任务模式（run_task）也挂 Tracker，但它没有
    # 恢复.drive，没人 on_failure —— 于是 tr 永远 consecutive=0、should_give_up() 恒 False，
    # 「失败计数」在任务模式里是空的。这里加参数而不是无条件计数：drive 那条路自己会记，
    # 再记一次会让同目标失败被算成 2 次（2026-11-28 18:05 实测：第一次失败直接放弃）。
    if count and tr is not None:
        tr.on_failure(cls, target)
    pol = _恢复.retry_policy(cls, name, st_text)
    r["recovery"] = _恢复.receipt(
        cls, ok=False,
        reason=r.get("why") or r.get("note") or "失败",
        next=" → ".join(pol["plan"]),
        evidence_path=evidence_path or r.get("evidence_dir") or "",
        human_required=pol["human_required"],
        target=target, step=i, kind=name, tracker=tr)


# ==== 回执骨架（P1 flow-receipt-shape-five-variants，2026-12-13）====
# 架构约定 flow 层回执带齐七值：contract / state / layer / verb / ms / ok / why。
# 改前 _run_once 正常出口、_fail 出口、_fast_run 出口各写一套 dict，同一件事三种形状，
# 消费方只能逐处兼容。这里收敛成**一个构造器**：只做加法——现有 changed / effect /
# executed / prof / daemon / stopped / note / mode / retried … 原样保留，七值缺哪补哪；
# ms 缺失就如实留 None，不编数。
# state 三态只按证据推：ok=True→ok / ok=False→failed / ok=None→unverified。
# 「没验证」不许机器读成「成了」：unverified 且 ok=True 时 ok 降 None、原值留 ok_raw。
RECEIPT_CONTRACT = "spine-receipt/1"
RECEIPT_LAYER = "seq"   # 序列执行层。layer 字段现有取值都是语义词（act/ocr/template/verb/trace/selfcheck），不是 L1x 定位层编码——别按 L1w/L1t 类推

_UNSET = object()
_RECEIPT_STATES = ("ok", "failed", "unverified")


def _receipt_state(ok):
    """ok 的三态读法。np.bool_ 之类非 True 的布尔实现按真值判，别把 True 读成 unverified。"""
    if ok is None:
        return "unverified"
    return "ok" if bool(ok) else "failed"


def receipt(step=_UNSET, kind=_UNSET, ok=_UNSET, state=None, why=_UNSET,
            layer=_UNSET, ms=_UNSET, executed=_UNSET, changed=_UNSET,
            effect=_UNSET, base=None, **extra):
    """一份带齐七值的回执。字段只增不减。

    base：已有回执 dict（_fail 出口接着改它）——原字段全部原样保留，一个都不丢；
    step/kind/ok/why/layer/ms/executed/changed/effect：给了才覆盖，不给不动；
    extra：其余扩展字段（effect_px / note / mode / prof / daemon …）直接并进去。
    state：只接受「降级」——显式 state="unverified" 可把有 ok 的回执标成未验证；
           反过来（ok=None 却写 state="ok"/"failed"）不认，调用方原话留 state_raw。
    """
    r = dict(base) if isinstance(base, dict) else {}
    for _k, _v in (("step", step), ("kind", kind), ("ok", ok), ("why", why),
                   ("layer", layer), ("ms", ms), ("executed", executed),
                   ("changed", changed), ("effect", effect)):
        if _v is not _UNSET:
            r[_k] = _v
    if extra:
        r.update(extra)
    r["contract"] = RECEIPT_CONTRACT
    if r.get("verb") in (None, ""):
        r["verb"] = r.get("kind")       # 七值里的 verb：动作名沿用 kind，另给 verb 的以 verb 为准
    if not r.get("layer"):
        r["layer"] = RECEIPT_LAYER
    r.setdefault("step", None)
    r.setdefault("kind", "")
    r.setdefault("ms", None)
    r.setdefault("why", "")
    if "ok" not in r:
        r["ok"] = None
    _st = _receipt_state(r.get("ok"))
    if state in _RECEIPT_STATES and state != _st:
        if state == "unverified":
            _st = "unverified"
        else:
            r.setdefault("state_raw", state)   # 与证据不一致的写法留档，state 按证据
    if _st == "unverified" and r.get("ok") is True:
        r["ok_raw"] = r["ok"]
        r["ok"] = None
    r["state"] = _st
    return r


def _fail(results, i, r, name, st, tr, evidence_path=""):
    """序列失败收口：附恢复回执 → 入 results → 记日志 → 返回断点。不改变「首次失败即停」语义。

    2026-12-07 fix5（M1）：_fail 的 7 个调用点全在**动手之前**（STOP 文件 / 让位闸 / 定位失败 /
    点前校验 / 找不到窗口 / type 前台不是目标窗口），所以这里统一打 executed=False。
    run_task 收口靠这个字段区分「压根没执行」和「执行过而失败」——原来它用的
    `any(x.get("step") == failed)` 恒真，于是未执行的步被记成 failed，和 progress 没有任何行打架。
    """
    r = receipt(base=r, step=i, kind=(r.get("kind") or name),
                ok=(r.get("ok") if "ok" in r else False), layer=RECEIPT_LAYER)
    r.setdefault("executed", False)
    evidence_path = _ev(evidence_path)      # 2026-12-09：失败必存——_Shot 在这里落盘一次（幂等）
    if tr is not None:
        st_text = json.dumps(st, ensure_ascii=False) if isinstance(st, dict) else str(st)
        target = None
        if isinstance(st, dict):
            target = st.get("click") or st.get("click_kind") or st.get("do") or name
        _recover_attach(r, i, name, st_text, tr, evidence_path, target)
    results.append(r)
    log(json.dumps(r, ensure_ascii=False))
    return results, i

# 2026-12-14（flow-diff-judges-divergent-thresholds）：两组阈值的**唯一**出处。
# PIXEL_THR 用于「逐通道最大差」类判据（占比口径），EDGE_PX_THR 用于灰度差类（计数口径）。
# 它们不是同一个量：12 是 RGB 通道差阈值、16 是灰度差阈值，换算关系不成立，别合并成一个数。
PIXEL_THR = 12
EDGE_PX_THR = 16


    # 用谁：老流程「路径版有没有变」（1%）。要判点对了用 点到位.py --expect；内存版见 _shot_changed。
def changed_coarse_paths(a_path, b_path, pixel_thresh=PIXEL_THR, ratio_thresh=0.01):
    """路径版「有没有变」：桌面上一直有别的窗口在动，静止两帧也有 ~0.28% 差别，阈值取 1%。
       要判「点对了」请用 点到位.py --expect，别用这个。

       三态（2026-12-13，act-seq-shotfail-as-changed）：路径缺／读不出／尺寸不符 → **None**。
       旧版这里 return True（「保守判为有变化」），等于把「没查到底」写成「成立」——
       调用方一看 True 就当天变了，失败被当成证据。判不了就说不出来，别替它判。"""
    if not a_path or not b_path:
        return None
    try:
        a = cv2.imdecode(np.fromfile(a_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        b = cv2.imdecode(np.fromfile(b_path, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None
    if a is None or b is None or a.shape != b.shape:
        return None
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return bool((d > pixel_thresh).mean() > ratio_thresh)


    # 用谁：内存版粗判，0.2% 或 ≥24px——比 _shot_changed 敏感，抓小目标用它；判定「点对了」别用。
def changed_coarse(a, b, pixel_thresh=PIXEL_THR, ratio_thresh=0.002, min_pixels=24):
    """粗判「有没有变」：占比过阈 或 变化的像素数≥24（小目标也能被抓到）。
       注意这是**粗信号**，要判定「点对了」请用 点到位.py --expect。

       三态（2026-12-13，act-seq-shotfail-as-changed）：任一张 None 或尺寸不符 → **None**
       （旧版 return True，「保守判为有变化」＝把「没查到底」写成「成立」）。"""
    if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
        return None
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    mask = (d > pixel_thresh)
    return bool(mask.mean() > ratio_thresh or int(mask.sum()) >= min_pixels)



# ==== 2026-11-27：effect 观察（与 弧.py 25.18 同一套口径：灰度差 >16 的像素个数）====
# 为什么不用整屏哈希/占比：光标闪烁、桌宠、别的窗口都会动；只看「动作前定死的那块区域」才判得准。
def _effect_on():
    """观测开关（SPINE_EFFECT）：**每次调用现读**。

    2026-12-14（债 flow-config-scattered-env-reads）：原来在模块导入时定值，同进程里改环境变量
    一律无效（测试想在一条用例里关了观测只能起子进程），也和 `_env_flag` 的「现读」口径不一致。
    """
    v = os.environ.get("SPINE_EFFECT")
    if v is None or str(v).strip() == "":
        return True
    return str(v).strip().lower() not in ("0", "off", "false", "no")


def _effect_px():
    """观测用「够动」像素阈值（SPINE_EFFECT_PX，默认 120），同样现读。"""
    try:
        return int(float(os.environ.get("SPINE_EFFECT_PX") or 120))
    except Exception:
        return 120


def _imread(path):
    if not path:
        return None
    try:
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def _fg_box():
    """前台窗口矩形（屏幕物理像素）；取不到返回 None"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        if not h:
            return None
        rc = wintypes.RECT()
        if not u.GetWindowRect(h, ctypes.byref(rc)):
            return None
        return (rc.left, rc.top, rc.right, rc.bottom)
    except Exception:
        return None


def _pt_box(pt, half_w=80, half_h=60):
    if not pt:
        return None
    x, y = int(pt[0]), int(pt[1])
    return (x - half_w, y - half_h, x + half_w, y + half_h)


    # 用谁：要「变了多少像素」这个量（灰度差 >16），不是「变没变」的结论。
def _diff_px(a, b, box=None, pixel_thresh=EDGE_PX_THR):
    """两张图的灰度差 >pixel_thresh 的像素个数；box=(l,t,r,b) 区域，None=整图。
       任一张读不出、尺寸不一致 → None（unknown，不当成失败）"""
    if a is None or b is None:
        return None
    if box:
        h, w = a.shape[:2]
        l, t, r, btm = [int(v) for v in box]
        l, t = max(0, l), max(0, t)
        r, btm = min(w, r), min(h, btm)
        if r - l < 8 or btm - t < 8:
            return None
        a = a[t:btm, l:r]
        b = b[t:btm, l:r]
    if a.shape != b.shape or a.size == 0:
        return None
    if a.ndim == 3:
        a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
        b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    d = np.abs(a.astype(np.int16) - b.astype(np.int16))
    return int((d > pixel_thresh).sum())


def _effect_value(before_img, after_img, pt, need_px=None):
    """返回 (effect, px)；region 与 reason 由调用方补。effect ∈ screen/none/unknown"""
    box = _pt_box(pt) or _fg_box()
    px = _diff_px(before_img, after_img, box)
    if px is None:
        return "unknown", None
    return ("screen" if px >= (need_px or _effect_px()) else "none"), px
# ==== effect 观察结束 ====

def _grab():
    """整屏抓一张进内存，转 cv2 的 BGR 数组。抓失败返回 None（原因见 抓屏.抓 的 kind）。"""
    r = 抓屏.抓(None)
    if not r["ok"]:
        return None
    arr = r["img"]
    return np.ascontiguousarray(arr[:, :, 2::-1])   # RGB → BGR


def cap(_prof=True):
    """截一张：只进内存，不落盘（2026-12-09）。落盘交给 _Shot.save()——失败必存、成功抽样存。"""
    t = time.time()
    s = _Shot(_grab())
    if _prof:
        _prof_add("cap", (time.time() - t) * 1000.0)
    return s


def ahash(p):
    """兼容旧签名：路径或 _Shot 都收。路径走一次解码，不再起 脊髓.py hash 子进程。"""
    if p is None:
        return None
    if isinstance(p, _Shot):
        return p.hash()
    try:
        t = time.time()
        return _phash(_imread(str(p)))
    finally:
        _prof_add("hash", (time.time() - t) * 1000.0)


def _shot_changed(a, b, ratio_thresh=0.01, pixel_thresh=PIXEL_THR):
    """内存版 changed_coarse_paths：口径逐字保持（灰度?不，逐通道最大差 >12 的占比 >1%）。

    保持 1%：桌面静止两帧本身也有 ~0.28% 差别，阈值降了就变成「永远 changed=True」。
    2026-12-09（节点 854e874d fix-1）：先试 cv2.absdiff。uint8 无符号差 |a-b| ≤255，
    absdiff 的饱和减法与 int16 版逐元素相等（a-b 不会溢出），所以这是**同一个判据的
    快实现**，不是放宽；cv2 不可用/形状不符时退回 int16 老路子。

    三态（2026-12-13，act-seq-shotfail-as-changed）：任一张 None／尺寸不符／算不出 →
    **None（不知道）**。旧版 return True（「保守判为有变化」），后果是截屏失败时
    `expect_change:true` 的步照样 ok=True——「没查到底」被写成了「成立」。
    判不了就是判不了，不许替它判有变化。
    """
    if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
        return None
    try:
        d = None
        if cv2 is not None and a.dtype == np.uint8 and b.dtype == np.uint8:
            d = cv2.absdiff(a, b).max(axis=2)
        if d is None:
            d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
        return bool((d > pixel_thresh).mean() > float(ratio_thresh))
    except Exception:
        return None


def _shot_why(a, b, a_why=""):
    """两图判不出变化时，说清**是哪一张缺、什么原因**（只用于回执，不改判据）。

    2026-12-13（act-seq-shotfail-as-changed）：changed=None 必须带得动原因，
    否则回执里 null 和「没变化」在字面上分不开。
    """
    if a is None and b is None:
        return "两张都缺：%s；动作后那一张也抓不到" % (a_why or "动作前那张为空")
    if a is None:
        return "动作前那张缺：%s" % (a_why or "读不出")
    if b is None:
        # 措辞注意（2026-12-13）：别写「权限」/「闸门」/「被挡住」——恢复.classify 按子串归类，
        # 这几个词会把它归成 permission_or_stop（等闸不放人），而抓图失败其实是「不知道，交人看」。
        return "动作后那一张缺：截图返回空（抓图失败／显示器掉线）"
    if getattr(a, "shape", None) != getattr(b, "shape", None):
        return "两图尺寸不符：%s vs %s（换屏／分辨率变了，逐像素比不了）" % (
            tuple(getattr(a, "shape", None) or ()), tuple(getattr(b, "shape", None) or ()))
    return "两图都在但算不出差值（absdiff 抛异常）"


# 最后一次观察窗的结论（2026-12-13，act-seq-shotfail-as-changed）：
# `_observe` 的返回形状是 (shot, changed, ms) 三元组，外部还有测试按三元组解包
# （_测试_时延不变量_20261209.py），所以「为什么不知道」走模块级这条侧带，不改返回值形状。
_OBS_LAST = {"changed": None, "why": ""}


def _observe(before, max_s=None, poll_s=None, early=None, need_pt=None, need_px=None):
    """动作后的观察窗（2026-12-09）：变化一出现就提前收，最长仍是 max_s 秒。

    判定口径不变：仍然给出一张 after 快照 + changed/effect 两个值，幂等与效果判定都在原处。
    提前收要过两道：首次判到「变了」后再隔 confirm_s 抓一张仍然变，才提前结束——
    光标闪烁、托盘图标闪一下这类一闪而过的变化不许当成「变化已出现」。
    """
    max_s = float(max_s if max_s is not None else cfg_float("SPINE_OBSERVE_MAX", "observe.max_s", 0.8))
    poll_s = float(poll_s if poll_s is not None else cfg_float("SPINE_OBSERVE_POLL", "observe.poll_s", 0.2))
    early = cfg_observe_on() if early is None else bool(early)
    confirm_s = float(cfg_float("SPINE_OBSERVE_CONFIRM", "observe.confirm_s", 0.12))
    _b = before.img if isinstance(before, _Shot) else _imread(str(before))
    _b_why = "" if _b is not None else "动作前那张图读不出（before 为空／路径解不开）"
    t0 = time.time()
    shot = None
    # 2026-12-13（act-seq-shotfail-as-changed）：初值是「判不了」（None），不是 False——
    # 观察窗里一次都比不了时，出口不许落成「没变化」。原因走 _obs_why。
    changed = None
    _obs_why = ""
    _capcost = 0.0        # 上一次抓图实测耗时（用来把「窗口尾那一张」排进窗口内，不预估）
    while True:
        _ts = time.time()
        shot = cap(_prof=False)          # 观察窗内的抓图记在 observe 段，不重复记 cap
        _capcost = time.time() - _ts
        changed = _shot_changed(_b, shot.img if shot is not None else None)
        if changed is None:
            _obs_why = _shot_why(_b, shot.img if shot is not None else None, _b_why)
        if changed and early:
            _rem = max_s - (time.time() - t0)
            if _rem > confirm_s:
                time.sleep(confirm_s)
                shot2 = cap(_prof=False)
                _c2 = _shot_changed(_b, shot2.img if shot2 is not None else None)
                # 复认到就收；只有第一次是自己闪了一下才继续等
                if _c2:
                    shot = shot2
                    break
            # 已经到上限的那一张就是最终画面（下面按 t0 收口）
        _rem = max_s - (time.time() - t0)
        if _rem <= 0:
            break
        # 2026-12-09（fix-1）：原来「睡到窗口尾再抓」——最后一张图必然落在 max_s 之后，
        # 实测 observe 952ms 而窗口只有 800ms，多出来的是窗口外的一次抓图。窗口长度、
        # 轮询节奏、提前收的复认闸一律没动，只把下一次抓图的**起点**提前 _capcost，
        # 让它收在窗口尾（_capcost 是本轮实测，不是估的；抓图变慢时下一步自动回退）。
        # 窗口里已经放不下一张抓图（_rem < 上次实测的抓图耗时）：末张的结束点已在
        # max_s - _capcost 之后，覆盖够了，就此收口——再抓一定落到窗口外（慢机实测 1.000s）。
        if _rem - _capcost <= 0.02:
            break
        time.sleep(max(0.0, min(poll_s, _rem - _capcost)))
    ms = (time.time() - t0) * 1000.0
    _prof_add("observe", ms)
    # 2026-12-13（act-seq-shotfail-as-changed）：None 原样带出，并附上「哪一张缺、为什么」。
    _OBS_LAST["changed"] = changed
    _OBS_LAST["why"] = "" if changed is not None else (_obs_why or _shot_why(_b, _sp_img(shot)))
    return shot, changed, ms


# 2026-12-13（fix-D / 问题 flow-executor-self-gate-bypass）：让位闸 + 提权闸只在 闸门.py 里判。
# 本文件以前拿 `动作.ps1 -Action probe` 的输出抠 "gate ok=True" 自己判——那条路径上既没有提权闸，
# 也不认识闸门的超时（执行器里写死 6.0/0.0）。现在只消费 闸门.guard_common 的 (ok, why, gate_kind)。
try:
    import 闸门 as _GATE
except Exception as _ge:
    _GATE = None
    _GATE_ERR = "%s: %s" % (type(_ge).__name__, str(_ge)[:120])

_GATE_HWND_CACHE = {}      # 声明窗口 → hwnd（同一条链里每步重找窗口是白花的钱）
_KEY_KINDS = ("key", "type")   # 目标是焦点窗口，不是声明的窗口


def _gate_target(st, kind):
    """这一刻输入会落到哪（交给 闸门.guard_common 判提权闸）。
    解析链与 脊髓统.gate_before_motor 一致：声明窗口 → 字面落点 → 前台。
    key/type 的目标是焦点窗口，所以按键步不看声明窗口，直接按前台判。"""
    st = st or {}
    if kind in _KEY_KINDS:
        return {"hwnd": 0, "point": None, "keyboard": True}
    if kind == "move":
        try:
            _mv = st.get("move") or []
            if len(_mv) >= 2:
                return {"hwnd": 0, "point": (int(_mv[0]), int(_mv[1])), "keyboard": False}
        except Exception:
            pass
    _t = str(st.get("window") or st.get("lease_window") or "").strip()
    if _t:
        try:
            _h = int(_resolve_hwnd(_t, _GATE_HWND_CACHE) or 0)
        except Exception:
            _h = 0
        if _h:
            return {"hwnd": _h, "point": None, "keyboard": False}
    return {"hwnd": 0, "point": None, "keyboard": False}   # 前台兜底


def _g_unpack(r):
    """统一成 (ok, why, gate_kind)。2 元组是测试桩的旧口径（只给 ok/why），照样认。"""
    try:
        if isinstance(r, (tuple, list)):
            if len(r) >= 3:
                return bool(r[0]), (r[1] or ""), (r[2] or "")
            if len(r) == 2:
                return bool(r[0]), (r[1] or ""), ""
    except Exception:
        pass
    return False, "闸门返回了看不懂的东西（fail-closed）", ""


def gate(step=0, st=None, kind=None):
    """返回 (ok, why, gate_kind)。判据全在 闸门.guard_common（让位闸 + 提权闸）。
    只探一次、不等——连续动作里要等就用 wait_gate。"""
    if _GATE is None:
        return False, "闸门.py 不可用（%s）——判不了就不动" % _GATE_ERR, ""
    try:
        return _GATE.guard_common(step=step, kind=kind, timeout=0.0, **_gate_target(st, kind))
    except Exception as e:
        return False, "闸门判定抛异常（%s: %s），判不了就不动" % (type(e).__name__, str(e)[:120]), ""


def wait_gate(timeout=None, step=0, st=None, kind=None):
    """连续动作里，上一步是我自己注入的输入，会让「她刚动过」在几秒内为真。
        这里不立刻判失败，而是最多等 闸门.gate_timeout(step) 秒（每 0.4s 探一次），超时再报。
        **超时值由闸门给**（step<=1 不等，其余 6s，SPINE_GATE_TIMEOUT 可整批覆盖）；
        timeout 只留给显式覆盖/测试，执行器调用点不写秒数。
        2026-12-09：整段（含等与探）记在 gate 段——时延表里「让位闸」就是这一笔。"""
    t0 = time.time()
    try:
        if _GATE is None:
            return False, "闸门.py 不可用（%s）——判不了就不动" % _GATE_ERR, ""
        try:
            return _GATE.guard_common(step=step, kind=kind, timeout=timeout,
                                      **_gate_target(st, kind))
        except Exception as e:
            return False, "闸门判定抛异常（%s: %s），判不了就不动" % (type(e).__name__, str(e)[:120]), ""
    finally:
        _prof_add("gate", (time.time() - t0) * 1000.0)

ACTION_PS1 = os.path.join(HERE, "动作.ps1")   # 动作脚本唯一路径：三处拼命令行都引它
TIMEOUT_ACT_SHORT = 25.0       # 短命 pwsh 跑一次动作的上限（原 _act_short 的默认值）
TIMEOUT_PROBE = 60.0           # careful 复探的上限（原来**不给** timeout，pwsh 挂住就一直等）
TIMEOUT_STEP_SCRIPT = 300.0    # 自定义脚本步的上限（原 run 步写死的 300）


def _pwsh_file(script, args=(), sta=True, bypass=False):
    """pwsh 命令行的唯一拼法：`pwsh -NoProfile [-STA] [-ExecutionPolicy Bypass] -File <script> <args>`。

    2026-12-14（债 flow-pwsh-launch-five-paths）：原来三处各拼一遍，只有「自定义脚本步」那一处带
    `-ExecutionPolicy Bypass`——同一个动作脚本在受限策略的机器上，两处能跑、一处被拦。
    """
    cmd = [PWSH, "-NoProfile"]
    if sta:
        cmd.append("-STA")
    if bypass:
        cmd += ["-ExecutionPolicy", "Bypass"]
    return cmd + ["-File", script] + [str(x) for x in args]


def _act_short(args, timeout):
    """短命 pwsh 的老路子（原 act 的实现，口径一字未改）：常驻通道接不上时用它兜底。"""
    _cmd = _pwsh_file(ACTION_PS1, args)
    try:
        out = _run(_cmd, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "act 超时（%ss）：%s" % (timeout, " ".join(str(x) for x in args)[:120])
    _blob = ((out.stdout or "") + (out.stderr or "")).strip()
    if out.returncode != 0:
        _dump_act_fail(out.returncode, args, _blob)
    return out.returncode == 0, _blob[-200:]


def _dump_act_fail(rc, args, blob):
    """2026-12-07（fix3 诊断）：失败时把**完整**输出留一份在系统临时目录，
    回执里的 200 字尾巴只剩 caret 行，看不到报错头。只在失败时写，不参与判据。"""
    try:
        # 2026-12-14（债 flow-sequence-scattered-append-logs）：裸 open("a") 改走 落盘.append_line
        # （O_APPEND 单次写，行不被别的 runner 从中间切开）。
        _落盘.append_line(os.path.join(_tempfile.gettempdir(), "序列-act-fail.log"),
                          "\n==== %s rc=%s args=%r\n%s" % (
                              time.strftime("%H:%M:%S"), rc, list(args), blob))
    except Exception:
        pass


def act(*args, timeout=None):
    """动作原语。2026-12-07 fix4（M2）：给墙钟上限——挂死的 pwsh 不再把整步/整个任务拖住；
    超时按失败回执走（叫得出去、回不来＝这一步没做成），由上层归类/交人。
    fix4b：默认值取 _STEP_TIMEOUT（--step-timeout），单处可调；显式传的（闸门 200/run 300）照旧。
    2026-12-09（节点 854e874d）：先走常驻 pwsh 通道（热调 ~50ms）；通道接不上/超时就回退短命 pwsh，
    **并且留痕**——回执里带 [fallback=short-lived]（开关关着时是 [daemon=off fallback=short-lived]），
    不许静默回退成「看起来一切正常」。"""
    timeout = _STEP_TIMEOUT if timeout is None else timeout
    t0 = time.time()
    try:
        _hit = _pwsh_call(list(args), timeout)
        if _hit is not None:
            rc, blob = _hit[0], (_hit[1] or "")
            if rc != 0:
                _dump_act_fail(rc, args, blob.strip())
            msg = blob.strip()[-200:]
            if rc == 0:
                return True, msg
            return False, (msg or ("act rc=%s" % rc))
        ok, msg = _act_short(args, timeout)
        _tag = "[daemon=off fallback=short-lived] " if _DAEMON["last_src"] == "off" else "[fallback=short-lived] "
        return ok, (_tag + (msg or ""))
    finally:
        _prof_add("act", (time.time() - t0) * 1000.0)

def locate(tpl):
    out = _run([PY, os.path.join(HERE, "手眼.py"), "see", tpl])
    return _尾.last_json(out.stdout, {"ok": False})

# ==== 复核门的外部读数（2026-12-07 任务对象 C2）====
# 回执说「成功」不算数：任务模式下每步收口前，若步里声明了 expect，就从窗口外部把文本读回来比一遍。
# 读法＝WM_GETTEXT(0x000D)：记事本正文在 EDIT 子控件里，子控件文本也一起取（跨进程可用，毫秒级）。
# 读不到任何文本时才退回既有证据链（脊髓统.py verify 子进程），语义与老 expect 步一致。
_WM_GETTEXT, _WM_GETTEXTLEN = 0x000D, 0x000E
_SMTO_ABORTIFHUNG = 0x0002
_WM_TIMEOUT = [0]        # 累计：SendMessageTimeoutW 超时次数（步前/步后各取一次，超时记 no_effect）


def _sendmsg(h, msg, wparam=0, lparam=0, timeout_ms=2000):
    """SendMessageTimeoutW 的薄包装：返回 (ok, 结果)。
    2026-12-07 fix4（M1）：阻塞的 SendMessageW 会让挂死的靶窗把整条序列拖住，
    这里加 SMTO_ABORTIFHUNG + 2000ms，超时 ok=False 并把 _WM_TIMEOUT 计数 +1——
    调用方据此把这一步记成 no_effect（收到的是「读不到」，不是「读到了空」）。"""
    import ctypes
    _out = ctypes.c_size_t(0)
    try:
        ok = int(ctypes.windll.user32.SendMessageTimeoutW(
            ctypes.c_void_p(int(h)), int(msg), ctypes.c_size_t(int(wparam)), lparam,
            _SMTO_ABORTIFHUNG, int(timeout_ms), ctypes.byref(_out)))
    except Exception:
        ok = 0
    if not ok:
        _WM_TIMEOUT[0] += 1
        return False, 0
    return True, int(_out.value)


def _wm_text(h):
    import ctypes
    try:
        ok, n = _sendmsg(h, _WM_GETTEXTLEN)
        if not ok or n <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(int(n) + 2)
        ok2, _r = _sendmsg(h, _WM_GETTEXT, int(n) + 1, buf)
        if not ok2:
            return ""
        return buf.value
    except Exception:
        return ""


def _children(h, cap=64):
    import ctypes
    u = ctypes.windll.user32
    out = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(ch, lp):
        if len(out) < cap:
            out.append(int(ch))
        return True
    try:
        u.EnumChildWindows(ctypes.c_void_p(int(h)), CB(_cb), 0)
    except Exception:
        pass
    return out


def _resolve_hwnd(title, cache=None):
    """窗口句柄带缓存：同一条链里每步都重找窗口是白花的钱，IsWindow 复核后直接复用。"""
    import ctypes
    cache = cache if cache is not None else {}
    h = cache.get(title)
    if h:
        try:
            if ctypes.windll.user32.IsWindow(ctypes.c_void_p(int(h))):
                return int(h)
        except Exception:
            pass
        cache.pop(title, None)
    try:
        import 目标 as _T
        w, _why = _T.pick_window(title)
    except Exception:
        w = None
    hw = int((w or {}).get("hwnd") or 0)
    if hw:
        cache[title] = hw
    return hw


def window_text(title="", hwnd=0, cache=None):
    """窗口自述 + 所有子控件自述拼起来的文本（外部读数，不读回执）。"""
    if not hwnd:
        hwnd = _resolve_hwnd(title, cache)
    if not hwnd:
        return ""
    parts = []
    t = _wm_text(hwnd)
    if t:
        parts.append(t)
    for ch in _children(hwnd):
        t = _wm_text(ch)
        if t:
            parts.append(t)
    return "\n".join(parts)


def _verify_expect(ex, state=None):
    """expect 步的唯一求值器，返回三态 (ok|None, why)。

    2026-12-15（P0 act-expect-two-judges）：改前 expect 步走 _do_expect（verify，带 --by/--exact），
    任务模式 _after 又调这个函数（先 WM_GETTEXT、回落 verify 不传 --by），同一断言两套判据各判一次。
    现在它是唯一判据，_do_expect 与 _after 都只调它：
      True  = 确实成立：WM 外部读数命中（与 verify 同一套去空白比较）或 verify 判找到；
      False = 确实不成立：verify 明确 text_not_found / text_mismatch，或窗口确实不在；
      None  = 未知：读不到文本 / verify 没给出 JSON / 运行失败 / 窗口层不可用；不当通过也不当不成立。
    WM 外部读数只是本函数里一路证据：命中即成立；没命中、读不到都回落到 verify 取证据，
    不让 WM 单独成第二套判据（例如 --by web/ocr 指定的是另一路证据）。
    """
    ex = ex if isinstance(ex, dict) else {}
    state = state if state is not None else {}
    cache = state.setdefault("hwnd", {})
    win = str(ex.get("window") or "")
    raw = ex.get("text")
    wants = [str(raw)] if isinstance(raw, str) else [str(x) for x in (raw or [])]
    wants = [w for w in wants if w]

    def _de_gap(s):
        return "".join(ch for ch in (s or "") if not ch.isspace())

    if wants:
        blob = ""
        try:
            blob = window_text(win, cache=cache) or ""
        except Exception:
            blob = ""
        if blob:
            if ex.get("exact"):
                ok = all((w.strip() == blob.strip() or _de_gap(w) == _de_gap(blob))
                         for w in wants)
            else:
                ok = all((w in blob) or (_de_gap(w) and _de_gap(w) in _de_gap(blob))
                         for w in wants)
            if ok:
                return True, "外部读数命中「%s」" % wants[0][:40]
        _res = []
        _why2 = ""
        _eng = ""
        for _w in wants:
            args = [PY, os.path.join(HERE, "脊髓统.py"), "verify", "--text", _w]
            if win:
                args += ["--window", win]
            if ex.get("exact"):
                args += ["--exact"]
            if ex.get("by"):
                args += ["--by", str(ex["by"])]
            try:
                out = _run(args)
            except Exception as e:
                _res.append(None)
                _why2 = "%s: %s" % (type(e).__name__, str(e)[:80])
                continue
            _j = {}
            try:
                _j = _尾.last_json(out.stdout) or {}
            except Exception:
                _j = {}
            if _j:
                _eng = "engine=%s，where=%s" % (_j.get("engine"), _j.get("where"))
            if out.returncode == 0 or _j.get("found") is True or _j.get("ok") is True:
                _res.append(True)
            elif str(_j.get("reason") or "") in ("text_mismatch", "text_not_found"):
                _res.append(False)
                _why2 = str(_j.get("reason") or "")
            else:
                _res.append(None)
                _why2 = str(_j.get("reason") or "verify 没给出结论")
        if all(v is True for v in _res):
            _s = "verify 成立：看到「%s」" % wants[0][:40]
            return True, (_s + ("（%s）" % _eng if _eng else ""))
        if any(v is False for v in _res):
            _bad = [w for w, v in zip(wants, _res) if v is False]
            _s = "verify 不成立：没看到「%s」" % (_bad[0] if _bad else wants[0])[:40]
            return False, (_s + ("（%s）" % _eng if _eng else ""))
        _s = "verify 未知：读不到或读不懂（%s）" % (_why2 or "没有结论")
        return None, (_s + ("（%s）" % _eng if _eng else ""))
    if win:
        try:
            import 目标 as _T
            _w, _why = _T.pick_window(win)
        except Exception as _e:
            return None, "窗口层不可用：%s" % _e
        if _w:
            return True, "窗口在（%s）" % ((_w or {}).get("title") or win)
        return False, "窗口不在（%s）：%s" % (win, _why)
    return False, "expect 需要 window 或 text"


_LEASE_WARN = []    # 本轮回执要带出去的租约降级说明（pass 但带 warn），**全量**按序进回执


def _lease_gate(i, name, st):
    """把步里的 lease_id/window 递给 闸门.guard_lease —— **判据不在本文件**，这里只绑参数。

    2026-12-13（债 flow-lease-gate-inside-executor）：改前这里自己判，并且
    「import 失败 / check 抛异常」一律 return True（没验证当成 pass），
    「返回结构不对」还会 AttributeError 把 runner 打死。现在：
      - 判据唯一来源＝闸门.guard_lease（与让位闸/提权闸同层，执行器只消费结论）；
      - 读不到/读不懂 → "unverified"（回执 ok=None / state=unverified / why=为什么没验证）；
      - check 说不行 → "deny"；没给 lease_id → "skip"（旧行为，零影响）。
    返回 (verdict, info)，verdict ∈ {"skip","pass","deny","unverified"}。

    窗口一致性：取步里的 `window`（脊髓全线认窗口都用标题片段），步里没写就只校 lease_id
    的存在与有效期——序列的 window 字段本来就是可选的，不该因为没写就判成「窗口不一致」。
    """
    lid = ""
    if isinstance(st, dict):
        lid = str(st.get("lease_id") or "").strip()
    if not lid:
        lid = str(_opt("--lease-id") or "").strip()
    if not lid:
        return "skip", {}
    win = ""
    if isinstance(st, dict):
        win = str(st.get("window") or st.get("lease_window") or "").strip()

    if _GATE is None or not hasattr(_GATE, "guard_lease"):
        w = ("闸门.guard_lease 不可用（%s），租约没校验 —— 不当作通过"
             % ("闸门.py 未导入" if _GATE is None else "闸门.py 里没有 guard_lease"))
        return "unverified", {"ok": None, "state": "unverified", "verified": False,
                              "reason": "lease_degraded", "need_user": False,
                              "why": w, "lease_warn": w, "lease_id": lid,
                              "gate_kind": "租约闸", "lease_verified": False,
                              "step": i, "kind": name}
    try:
        return _GATE.guard_lease(lid, win or None, step=i, kind=name)
    except Exception as e:                       # 闸门自己炸了也不能当成通过
        w = ("租约闸抛异常（%s: %s），租约没校验 —— 不当作通过"
             % (type(e).__name__, str(e)[:120]))
        return "unverified", {"ok": None, "state": "unverified", "verified": False,
                              "reason": "lease_degraded", "need_user": False,
                              "why": w, "lease_warn": w, "lease_id": lid,
                              "gate_kind": "租约闸", "lease_verified": False,
                              "step": i, "kind": name}


# ==== 2026-12-13（P1 act-seq-fastrun-bypass）步骨架：闸/钩子/观测/回执只此一处 ====
# 债：_fast_run 自己走一套「act 完就返回」的路——不查 STOP 与租约、不过让位闸、不跑任务钩子
# （写前底数 _before / 证明门 _after）、不观测 changed/effect，回执只有 {step,kind,ok,ms,note,
# mode}；type 步还直接 SetForegroundWindow 抢前台。结果同一个动作两条执行语义，「--fast 下已
# 过闸」这个说法不成立。
# 修法：把「动手前」收成 _step_prelude，「动手后」收成 _step_settle + _step_close，type/expect
# 收成 _do_type/_do_expect；慢路（_run_once）与快路（_fast_run）都只调这几处，没有第二套闸、
# 第二套钩子、第二种回执形状。--fast 只省「怎么点」（复用落点、不做定位与轨迹），
# 不省「过不过闸、留不留证」。

def _step_prelude(i, name, st, hooks=None):
    """动手之前的一整套：STOP → 租约 → 钩子 before → 让位闸/提权闸 → 底数快照。

    返回 (stop_r, info, via_fail)：
      stop_r 非 None ＝ 这一步不许执行，回执就是它：
        via_fail=True  拦下类（STOP / 租约 / 闸门）→ 调用方走 _fail（补恢复链、executed=False）；
        via_fail=False 钩子自己已经落过行（交人 / pause / 配额）→ 调用方原样 append 并停。
      info ＝ (t_ms, before, pre_img)，动手计时起点、动作前底数帧、effect 用的内存帧。
    """
    t0 = time.time()
    # 2026-11-22：急停开关——序列每步前先看 STOP 文件（和 弧.py / 脊髓统.py 同一套开关）
    if os.path.exists(os.path.join(HERE, "STOP")):
        return ({"step": i, "kind": name, "ok": False, "stopped": True,
                 "why": "STOP 文件存在：序列停下（删掉 工具\界面反射\STOP 恢复）"}, None, True)
    # 2026-12-09（节点 1b13efe7）：租约校验。放在 STOP 之后、hooks 与让位闸之前——
    # 被拒时一个 Win32 调用都不发（不截图、不点、不打字）。不给 lease_id 时整段跳过＝旧行为。
    # 2026-12-13（债 flow-lease-gate-inside-executor）：判据在 闸门.guard_lease（与让位闸/提权闸同层），
    # 这里只消费四态：deny → 拒；**unverified → 也不执行**（读不到租约≠可以动手），
    # 回执带 ok=None / state=unverified / why=为什么没验证，由 _fail 收口。
    _lvd, _linfo = _lease_gate(i, name, st)
    if _lvd in ("deny", "unverified"):
        return (dict(_linfo), None, True)
    if _lvd == "pass" and (_linfo or {}).get("lease_warn"):
        _LEASE_WARN.append(str(_linfo["lease_warn"]))
    _t_ms = t0      # 本步「动手耗时」起点；任务模式由 hooks["t0"] 精确到 _before 放行那一刻
    # 2026-12-07（任务对象）：任务模式在这里落「步前」状态（标 running / 危险步交人 / 写前底数）。
    # 钩子返回 dict ＝ 这一步不执行，按它的回执收口（用来交人，不碰动作原语）。
    if hooks and hooks.get("before"):
        _pre = hooks["before"](i, st)
        if _pre is not None:
            return (_pre, None, False)
        # 2026-12-08（review-4 m3）：_before 放行的那一刻才是本步计时起点。
        # 任务模式下 _before 可能原地等 pause 解除（几分钟），那段时间不算本步动手耗时。
        if hooks.get("t0"):
            try:
                _t_ms = float(hooks["t0"](i) or t0)
            except Exception:
                _t_ms = t0
    _ENC["step_hit"] = False
    # 2026-12-13（fix-D）：判据与超时都交给 闸门.guard_common——本步不再出现 6.0/0.0。
    # 回执写明是哪个闸拦的（让位闸 / 提权闸）；提权闸还会点名是哪个进程。
    # 2026-12-08（review-5 m2）的旧口径「按实际 timeout 与实际耗时写」由闸门自己写进 why。
    try:
        _gres = wait_gate(None, step=i, st=st, kind=name)
    except TypeError:
        # 测试桩的老口径：wait_gate = lambda timeout=6.0: (True, "…")（不吃 step/st/kind）
        try:
            _gres = wait_gate(_GATE.gate_timeout(i) if _GATE is not None else 0.0)
        except TypeError:
            _gres = (False, "wait_gate 调用不兼容（既不吃 step/st/kind 也不吃 timeout）", "")
    _gok, _gwhy, _gkind = _g_unpack(_gres)
    if not _gok:
        return ({"step": i, "kind": name, "ok": False, "gate_kind": _gkind,
                 "why": "闸门不过（%s）：%s"
                        % (_gkind or "闸门", (_gwhy or "她还在动键鼠，或允许操作关了"))}, None, True)
    before = cap()          # 2026-12-09（fix-1）：h_before 从来没被读过（changed 走内存比对），
    #                          每步白算一次全屏 8x8 哈希 → 去掉，判据一点没动
    return None, (_t_ms, before, (_sp_img(before) if _effect_on() else None)), False


def _text_snapshot(st, state=None, hwnd=None):
    """写步底数快照。readable=False 表示「读不到」（WM 超时/无窗口），不等于「读到空」。

    2026-12-15（P0 act-type-two-proofs）：从 run_task 里提成模块级——_before 的写前底数、
    _do_type 的补打决策、_after 的终判读的是同一套快照/同一个窗口（hwnd 给了就固定读它）。
    """
    _t0 = _WM_TIMEOUT[0]
    title = str((st or {}).get("window") or "")
    cache = state.setdefault("hwnd", {}) if isinstance(state, dict) else {}
    hw = 0
    if hwnd is not None:
        try:
            hw = int(hwnd or 0)
        except Exception:
            hw = 0
    elif title:
        try:
            hw = int(_resolve_hwnd(title, cache) or 0)
        except Exception:
            hw = 0
    blob, edit, sel = "", 0, None
    if hw:
        try:
            blob = window_text("", hwnd=hw, cache=cache) or ""
        except Exception:
            blob = ""
        try:
            edit = int(_edit_child(hw) or 0)
        except Exception:
            edit = 0
        try:
            sel = _edit_sel(hw)
        except Exception:
            sel = None
    _wm_d = _WM_TIMEOUT[0] - _t0
    return {"hwnd": hw, "edit": edit, "blob": blob, "len": len(blob),
            "tail": blob[-40:], "sel": (list(sel) if sel else None),
            "wm_timeout": _wm_d, "readable": bool(hw) and _wm_d == 0}


def _type_landing(pre, post, typed):
    """type 步落地唯一判据（P0 act-type-two-proofs），三态 (verdict, why)。

      True  = 确实落地：写前写后文本都可读，所打前 8 字在写后文本里且文本变了；
              或文本读不到但正文选区确实动了（旧兜底证据，只认「真的动了」）。
      False = 确实没落地：写前写后文本都可读但不满足上面两条（含没给 type 文本）。
      None  = 未知：文本读不到，选区也证明不了（无窗口 / WM 超时 / 选区没动）。
    未知不当通过，也不当失败去重打。
    """
    pre = pre if isinstance(pre, dict) else {}
    post = post if isinstance(post, dict) else {}
    typed = str(typed or "")
    if not typed:
        return False, "type 步没有 type 文本，无从证明"
    if pre.get("readable") and post.get("readable"):
        b, a = str(pre.get("blob") or ""), str(post.get("blob") or "")
        head = typed[:8]
        if head not in a:
            return False, "外部读数里没有所打内容「%s」（读到 %d 字）" % (head, len(a))
        if a == b:
            return False, "外部读数与写前完全一致（%d 字）：「%s」不算新落地" % (len(a), head)
        return True, "外部读数含「%s」，%d→%d 字" % (head, len(b), len(a))
    _ps, _qs = pre.get("sel"), post.get("sel")
    if _ps and _qs and list(_ps) != list(_qs):
        return True, "文本读不到，选区 %s→%s 动了，按落地处理" % (list(_ps), list(_qs))
    return None, "文本读不到（写前 readable=%s，写后 readable=%s），选区也没证明落地" % (
        bool(pre.get("readable")), bool(post.get("readable")))


def _wait_type_landing(pre, typed, st, secs=0.6, every=0.1):
    """按 _type_landing 轮询，返回最终 (post, verdict, why)。

    True 立刻返回；False/None 等到超时。固定读 pre 里那个 hwnd，跟写前底数同一窗口。
    """
    if not (pre or {}).get("hwnd"):
        return pre, None, "没有可读的窗口（写前快照 hwnd=0）：落地未知"
    try:
        _t = time.time() + float(secs)
        post = pre
        while True:
            time.sleep(every)
            post = _text_snapshot(st, hwnd=(pre or {}).get("hwnd"))
            _v, _why = _type_landing(pre, post, typed)
            if _v is True or time.time() >= _t:
                return post, _v, _why
    except Exception as e:
        return pre, None, "落地读数失败：%s: %s" % (type(e).__name__, str(e)[:80])


def _do_type(i, st, before="", hooks=None):
    """type 步的唯一实现：抢前台 → 打字 → 用统一落地判据从窗口外读回。

    P0 act-type-two-proofs（2026-12-15）：
      - 落地判据只有 _type_landing 一套（三态）；False（确实没落地）才补打，最多 2 次；
        None（未知）不当通过，也不当失败去重打。
      - 写前快照与 run_task 的 _after 终判共用同一份：任务模式由 _before 存进 _state["proof"]，
        这里经 hooks["proof_pre"] 取；结果经 hooks["proof_save"] 交回给 _after 消费，终判不重读窗口。
    返回 (fail_r, ok, msg, repaste)：fail_r 非 None ＝ 前台不是目标窗口，一个字都没打。
    """
    ok, msg = False, ""
    _wt = str(st.get("window") or "")
    _thwnd, _fgt = 0, ""
    if _wt:
        try:
            import 目标 as _T2
            _wg = _T2.pick_window(_wt)
            _thwnd = int((((_wg[0] if isinstance(_wg, tuple) else _wg) or {})
                          .get("hwnd")) or 0)
        except Exception:
            _thwnd = 0
        _fore_ok = _fg_lock_timed(_thwnd, 12, 0.15) if _thwnd else False
        try:
            import 目标 as _T3
            _fgw, _ = _T3.pick_window("")
            _fgt = str((_fgw or {}).get("title") or "")
        except Exception:
            _fgt = ""
        if not _fore_ok and _wt.lower() not in _fgt.lower():
            return ({"step": i, "kind": "type", "ok": False,
                     "why": "前台不是目标窗口（前台=「%s」，试了 12 次没抢回来），不往里打字" % _fgt},
                    False, "", 0)
    _pre = None
    if hooks and hooks.get("proof_pre"):
        try:
            _pre = hooks["proof_pre"](i)
        except Exception:
            _pre = None
    if not isinstance(_pre, dict) or not _pre:
        _pre = _text_snapshot(st, hwnd=(_thwnd or None))
    if not isinstance(_pre, dict):
        _pre = {}       # 快照被打桩/返回非 dict：按空快照处理
    _sel0 = _pre.get("sel") or _edit_sel(_thwnd)
    _fs = ""
    try:
        _foc = _fg_focus() if _thwnd else 0
        _ech = _edit_child(_thwnd) if _thwnd else 0
        if _ech and _foc and _foc != _ech:
            # 2026-12-07 fix4b（C3）：焦点不在正文时**不许拿控件中心当插入点**（会把插入点送到
            # 文档末尾），改为把焦点挂回正文线程、只 SetFocus 正文控件。
            _fok, _fhow = _focus_body(_thwnd, _ech)
            _fs = "focus=%s/正文=%s→%s" % (_foc, _ech, _fhow)
    except Exception:
        _fs = ""
    ok, msg = act("-Action", "type", "-Text", st["type"])
    _type_repaste = 0
    _landed = False
    _post, _verdict, _vwhy = _pre, None, ""
    while True:
        if ok:
            _post, _verdict, _vwhy = _wait_type_landing(_pre, st["type"], st, 0.6)
            if _verdict is True:
                _landed = True
                break
        else:
            _verdict, _vwhy = False, "act(type) 返回失败"
        if _verdict is None:
            break               # 未知：不当通过，也不当失败去重打
        if _type_repaste >= 2:
            break
        _fore2 = _ensure_fore(_wt) if _wt else False
        _type_repaste += 1
        _ok2, _m2 = act("-Action", "type", "-Text", st["type"])
        ok = bool(ok or _ok2)
        msg = (msg or "") + " | 补打#%d(fore=%s,act=%s%s)" % (
            _type_repaste, "ok" if _fore2 else "no", "ok" if _ok2 else "fail",
            ("," + _fs) if _fs else "")
        time.sleep(0.15)
    if not _landed:
        msg = (msg or "") + " | 未确认落地(%s)" % (_vwhy or "无结论")
    _save = (hooks or {}).get("proof_save")
    if _save:
        try:
            _save(i, _pre, _post, _verdict, _vwhy)
        except Exception:
            pass
    return None, ok, msg, _type_repaste


def _do_expect(st):
    """expect 步入口：判据只走 _verify_expect（唯一求值器），三态 (ok|None, msg) 原样返回。

    expect = 这一条链自己证明「结果对不对」，不是靠人看屏幕。断言失败不重试（它是判据，不是动作）。
    """
    ex = st.get("expect") if isinstance(st, dict) else {}
    return _verify_expect(ex if isinstance(ex, dict) else {})


def _step_settle(i, name, st, before, pre_img, pt, t_ms, ok, msg, careful, pf, retried0=0, moved=0):
    """动手之后的唯一出口：观察窗 → changed/effect → expect 复核与重试 → 回执 → 计时/证据/落点。

    返回 (r, good, moved)：moved 是本步累计动作数（重试多点的那几下也算进去）。
    回执字段只在这里造：step/kind/ok/ms/changed/executed/effect/layer/why/effect_px/
    effect_region/note/mode/retried/retry_left/retry_mode/retry_modes（+prof/daemon/at/…）。
    """
    # 2026-12-09（节点 854e874d）：固定 0.8s 观察窗换成「变化一出现就提前收、最长仍 0.8s」。
    after, changed, _obs_ms = _observe(before)
    # 2026-11-27（25.25）：effect 与弧同一口径——只量「动作前定死的那块区域」
    _eff, _eff_px = ("unknown", None)
    if _effect_on():
        _eff, _eff_px = _effect_value(pre_img, _sp_img(after), pt, st.get("effect_px"))
    _eff_region = "point" if pt else ("fg" if _fg_box() else "none")
    expect = st.get("expect_change", None)
    good = ok and (changed if expect is True else True)
    # 2026-12-15（P0 act-expect-two-judges）：expect 只在 _step_settle 求值一次（慢路/快路/
    # 任务/非任务同一条），回执 r["expect_ok"] 交给 _after 消费，不再两套判据各判一次。
    _has_expect = (name == "expect") or (
        isinstance(st.get("expect"), dict) and bool(st.get("expect")))
    _xp_ok, _xp_why = True, ""
    if _has_expect:
        _xp_ok, _xp_why = _do_expect(st)
        if _xp_ok is True:
            if not msg:
                msg = "内容断言成立：%s" % _xp_why
        elif _xp_ok is False:
            good = False
            msg = "内容断言不成立：%s" % _xp_why
        else:
            if good is not False:
                good = None
            msg = "内容断言未知：%s" % _xp_why
    _want_eff = st.get("expect_effect")
    # 2026-11-27（25.27）：点了但界面没变 → 可选重试（默认关，只在步骤显式写 retry_on_none 且
    # expect_effect=screen 时生效）。重试前先重新定位：click 重 locate、click_kind 重找类别。
    _retried = int(retried0 or 0)   # fix3：补打也算重试，行里不许不报
    _retry_modes = []
    _rtry = int(st.get("retry_on_none") or 0)
    _pt0 = pt
    while (ok and _effect_on() and _want_eff == "screen" and _eff == "none" and _rtry > 0
           and name in ("click", "click_kind") and pt):
        _rtry -= 1; _retried += 1; moved += 1
        time.sleep(0.35)
        _rpt = None
        _rmode = "same_point"
        if name == "click":
            _rr = locate(st["click"])
            if _rr.get("ok") and _rr.get("box"):
                _bx, _by, _bw, _bh = _rr["box"]
                _rpt = (_bx + _bw // 2, _by + _bh // 2)
        else:  # click_kind：重找类别
            # 2026-12-13（P1 flow-executor-direct-http-locate）：原来这里自己拼 /locate2（端口写死、
            # timeout=60、except Exception 静默吞 → 401 与「没找到」都变成 _rpt=None，退化成同点再点）。
            # 现在走定位层：只有真拿到 box 才算 refind，其余失败在 _retry_modes 里写明是哪一类。
            import 目标 as _T2
            _lk2 = _T2.svc_locate_kind(st["click_kind"])
            if _lk2.get("ok") and _lk2.get("box"):
                _x2, _y2, _w2, _h2 = _lk2["box"]
                _rpt = (_x2 + _w2 // 2, _y2 + _h2 // 2)
            elif _lk2.get("cls") != "ok":
                _rmode = "refind_unavailable:%s" % _lk2.get("cls")
        if _rpt:
            _rmode = "refind"
            pt = _rpt
        else:
            pt = _pt0
        _retry_modes.append(_rmode)
        _ok2, _msg2 = act("-Action", "click", "-X", str(pt[0]), "-Y", str(pt[1]))
        after, changed, _obs_ms = _observe(before, max_s=0.5)
        _eff, _eff_px = _effect_value(pre_img, _sp_img(after), pt, st.get("effect_px"))
        if not _ok2:
            ok = False
        msg = (msg or "") + " ｜ 重试%d次(%s)后 effect=%s(%s px)" % (_retried, _rmode, _eff, _eff_px)
    # 2026-12-13（act-seq-shotfail-as-changed）：changed 判不了（抓图没成）≠ 有变化。
    # 三态：good 落 None（没验证），回执由 _receipt_state 落 state="unverified"，
    # why/note 写明是哪一张缺、什么原因；上层 `if not good` 仍然停步（None 为假）。
    _uwhy = ""
    if expect is True and changed is None and ok and good is not False:
        good = None
        _uwhy = "抓图没成（changed 判不了）：%s" % (
            _OBS_LAST.get("why") or "观察窗里没拿到可比的两张图")
    if _want_eff in ("screen", "none") and _eff in ("screen", "none") and _eff != _want_eff:
        good = False
        msg = "expect_effect=%s 实际 %s(%s px)" % (_want_eff, _eff, _eff_px)
    if careful and good and name not in ("wait", "stable"):
        # 慢路多一拍：动作后再过一次闸，确认没有误触她正在用的窗口
        _run(_pwsh_file(ACTION_PS1, ["-Action", "probe"]), timeout=TIMEOUT_PROBE)
    _why_out = "" if good else msg[:120]
    _note_out = msg[:80]
    if good is None:
        # 抓图没成 / expect 未知：回执写清是哪一种未知，别把 null 读成「有变化」
        _why_out = (_uwhy or msg or "未验证")[:120]
        _note_out = (_uwhy or msg or "未验证")[:80]
    r = receipt(step=i, kind=name, ok=good, ms=int((time.time() - t_ms) * 1000),
                changed=changed, executed=True, effect=_eff, layer=RECEIPT_LAYER,
                why=_why_out,
                effect_px=_eff_px, effect_region=_eff_region,
                note=_note_out, mode="careful" if careful else "fast",
                retried=_retried,
                retry_left=max(0, int(st.get("retry_on_none") or 0) - _retried),
                retry_mode=_retry_modes[-1] if _retry_modes else None,
                retry_modes=_retry_modes)
    if _has_expect:
        # 唯一一次求值的结果随回执带出去，run_task 的 _after 只消费不再重判
        r["expect_ok"] = _xp_ok
        r["expect_why"] = _xp_why
        if _xp_ok is None:
            r["expect_unknown"] = True
    if good is None:
        # 2026-12-13（act-seq-shotfail-as-changed）：三态落盘——ok=None / state="unverified"
        # （receipt 按 _receipt_state 已经落了），另带原因与标记，别让人把 null 读成「没变化」。
        r["verified"] = None
        if _uwhy:
            r["changed_why"] = _uwhy
            r["change_unknown"] = True
    # 2026-12-09（节点 854e874d）：分段计时随回执返回（--trace-timing 另打一行），
    # 常驻通道状态与抽样证据一并带上——回执本身就能回答「这一步慢在谁身上」。
    try:
        r["prof"] = pf.snapshot(total_ms=r["ms"])
        _ds = daemon_status()
        r["daemon"] = {"up": bool(_ds.get("up")), "src": _DAEMON["last_src"],
                       "restarts": int(_ds.get("restarts") or 0)}
        if good and random.random() < cfg_float("SPINE_EVIDENCE_SAMPLE", "cap.evidence_sample", 0.05):
            _pe = _ev(after, "sample") if after is not None else ""
            if _pe:
                r["evidence"] = _pe
    except (KeyError, OSError, TypeError, ValueError) as e:
        # 2026-12-09（fix-1）：这一段以前是裸 except: pass —— 抽样证据 0 张却没人知道。
        log("回执收尾失败（prof/daemon/evidence）：%s: %s" % (type(e).__name__, e))
    # 2026-12-07 fix4b（C-B）：把本次落点带出去——写步证明「点进可编辑区」要看落点是否在正文控件内。
    try:
        if pt:
            r["at"] = [int(pt[0]), int(pt[1])]
    except (TypeError, ValueError) as e:
        log("回执落点写不进（at）：%s: %s" % (type(e).__name__, e))
    if _ENC["step_hit"]:
        r["encoding_replaced"] = True
    return r, good, moved, pt   # pt 也带出去：重试换过落点，_plan 记的是最后那一下


def _step_close(i, name, st, r, good, hooks, tr, results, before, tr_count=False):
    """一步的收口：钩子 after（证明门）→ 恢复计数 → 时延行 → 追加回执。返回最终的 good。

    2026-12-07（任务对象 C2 复核门）：钩子可以把 good 翻成 False（断言不成立 → failed），
    因此「回执说成了」不再等于「记 done」。快路同样要过这道门——以前快路完全没有它。
    """
    if hooks and hooks.get("after"):
        _was_unknown = (r.get("ok") is None)   # 抓图没成：这是三态里的「没验证」
        _good = hooks["after"](i, st, r, good)
        # P0-A C1（2026-12-15）：after 钩子把结论落成 None（写步落地未知）同样是「没验证」，
        # 不能因 bool(None)=False 被洗成 confirmed failed。
        _was_unknown = _was_unknown or (_good is None)
        good = bool(_good)
        r["ok"] = good
        # 2026-12-13（act-seq-shotfail-as-changed）：钩子把 good 翻了，三态跟着走；
        # 但「没验证」（ok=None）不许因为 bool(None)=False 被洗成 failed——那是两件事。
        r["state"] = "unverified" if _was_unknown else _receipt_state(good)
    if good and tr is not None:
        tr.on_success()
    if not good and tr is not None:
        _recover_attach(r, i, name, json.dumps(st, ensure_ascii=False), tr,
                       evidence_path=_ev(before), count=tr_count)
    _step_timing_log(i, name, r.get("prof") or {}, r.get("ms"))
    if _TRACE_TIMING:
        _trace_print(i, name, r)
    if _LEASE_WARN:
        # 2026-12-13（债 flow-lease-gate-inside-executor）：改前 `r.setdefault("lease_warn", _LEASE_WARN[-1])`
        # 只带最后一条，前面几条降级说明被吞。现在全量按序：
        #   lease_warns 永远是 list（本步之前发生过的全部降级说明）；
        #   lease_warn   一条时保持字符串（旧读法不变），多条时给 list（不再丢）。
        _warns = []
        for _w in _LEASE_WARN:
            _s = str(_w or "").strip()
            if _s and _s not in _warns:
                _warns.append(_s)
        _had = r.get("lease_warn")
        if isinstance(_had, str) and _had.strip() and _had not in _warns:
            _warns.append(_had.strip())
        if _warns:
            r["lease_warns"] = list(_warns)
            r["lease_warn"] = _warns[0] if len(_warns) == 1 else list(_warns)
    results.append(r); log(json.dumps(r, ensure_ascii=False))
    return good


def _run_once(steps, base=0, tr=None, _compile_off=False, hooks=None, tr_count=False):
    # 模式：显式 --careful 或清单里出现 gate/发布类 run → 自动 careful（多重验证）
    careful_flags = [s.get("mode") == "careful" or ("gate" in s) or ("run" in s and "投稿" in str(s.get("run"))) for s in steps]
    careful = ("--careful" in sys.argv) or any(careful_flags)
    if base == 0:
        # 2026-12-08（review-4 m4）：这两行原先是裸 print(flush=True)——stdout 一坏就抛
        # OSError(22)，直接炸在 _run_once 里，任务一行 progress 都落不下来。观测面不许影响
        # 主路径，统一走 log()（log 自己吞异常并落 stderr）。
        log("模式：careful（含门禁/投稿/显式要求）" if careful else "模式：fast")
    moved = 0; results = []
    _plan = []
    _LEASE_WARN[:] = []
    _tr = tr if tr is not None else (_恢复.Tracker() if _恢复 else None)
    for idx, st in enumerate(steps, 1):
        i = base + idx
        name = list(st.keys())[0]
        _PROF["cur"] = _pf = _Prof()   # 2026-12-09：本步分段计时（随结果返回 / --trace-timing 打印）
        # 2026-12-13（P1 act-seq-fastrun-bypass）：动手前的一整套（STOP / 租约 / 钩子 before /
        # 让位闸 / 底数）收进 _step_prelude——快路走的是同一个函数，不再各判一套。
        _stop_r, _pre_info, _via_fail = _step_prelude(i, name, st, hooks)
        if _stop_r is not None:
            if _via_fail:
                return _fail(results, i, _stop_r, name, st, _tr)
            results.append(_stop_r)          # 钩子自己落过的行（交人 / pause / 配额），原样收口
            log(json.dumps(_stop_r, ensure_ascii=False))
            return results, i
        _t_ms, before, _pre_img = _pre_info
        _pt = None  # 本次动作的落点（有的话），effect 观察区优先用它
        _type_repaste = 0  # 2026-12-07 fix3：type 步补打次数（_do_type 里改，行里记 retried）
        _rect_plan = None  # 这一行要记的窗口矩形（动作级编译用）
        if "click_kind" in st:
            # 按类别定位 → 点前实时校验 → 点（这是唯一该用的「点容器」方式）
            # 2026-12-13（P1 flow-executor-direct-http-locate）：这里以前自带一条直连路径——
            # 自己拼 http://127.0.0.1:8811/locate2 与 /perceive、超时写死 60s、自己解 candidates[0].box。
            # 现在一律走 目标.py 的定位层（svc_locate_kind / svc_perceive）：地址与端点在那边只写一次，
            # 超时是参数，401/连不上/超时/形状不对各自归因——鉴权失败不许再被当成「没找到目标」。
            import 目标 as _T
            k = st["click_kind"]
            _lk = _T.svc_locate_kind(k)
            if _lk["cls"] != "ok":
                r = {"step": i, "kind": "click_kind", "ok": False,
                     "why": "定位服务不可用（%s）：%s" % (_lk["cls"], _lk["why"]),
                     "locate_error": _lk["cls"], "locate_status": _lk["status"]}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            box = _lk.get("box")
            if not box:
                r = {"step": i, "kind": "click_kind", "ok": False,
                     "why": "没定位到 %s（%s）" % (k, _lk.get("why") or "candidates=0"),
                     "locate_error": "not_found", "locate_status": _lk["status"]}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            _pv = _T.svc_perceive(0.4, 0.2)
            if _pv["cls"] != "ok":
                r = {"step": i, "kind": "click_kind", "ok": False,
                     "why": "点前校验拿不到跟踪（%s）：%s" % (_pv["cls"], _pv["why"]),
                     "locate_error": _pv["cls"], "locate_status": _pv["status"]}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            x, y, w, h = box
            keep = False
            for tk in _pv.get("tracks") or []:
                b = tk.get("last_box") or []
                if len(b) != 4: continue
                ix = max(0, min(x+w, b[0]+b[2]) - max(x, b[0])); iy = max(0, min(y+h, b[1]+b[3]) - max(y, b[1]))
                if ix * iy > 0.4 * min(w*h, b[2]*b[3]): keep = True; break
            if not keep:
                r = {"step": i, "kind": "click_kind", "ok": False, "why": "点前校验不过（目标不在跟踪里）"}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            _pt = (x + w // 2, y + h // 2)
            ok, msg = act("-Action", "click", "-X", str(x + w // 2), "-Y", str(y + h // 2)); moved += 1
        elif "click_rel" in st:
            # 2026-11-28.23：按窗口相对位置点（端到端链用）。序列原来的 click 只吃模板名。
            import 目标 as _T
            _wt = str(st.get("window") or "")
            _w, _why = (_T.pick_window(_wt) if _wt else (None, "没给 window"))
            if not _w:
                r = {"step": i, "kind": "click_rel", "ok": False, "why": "找不到窗口：%s" % _why}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            _l, _t0, _ww, _hh = _w["rect"]
            _rx, _ry = float(st["click_rel"][0]), float(st["click_rel"][1])
            _pt = (int(_l + _ww * _rx), int(_t0 + _hh * _ry))
            _rect_plan = list(_w["rect"])
            # 2026-12-07（fix3 B2）：点之前先把目标窗口抬到前台再看落点。
            # 起因：run3 第 13 步的点击落在「抢了前台的 console 窗口」上，靶窗的插入点没被设置，
            # 第 14 步的 "L4," 就贴到了文档末尾（temp\fix3-c2-fix3b.json run3：第4行没有前缀、
            # 全文 103 字）。前台是本窗时这一步只是 GetForegroundWindow 一次，不花时间。
            _fg_lock_timed(int(_w.get("hwnd") or 0), 6, 0.12)
            ok, msg = act("-Action", "click", "-X", str(_pt[0]), "-Y", str(_pt[1]))
            moved += 1
        elif "click" in st:
            r0 = locate(st["click"])
            if not r0.get("ok"):
                r = {"step": i, "kind": "click", "ok": False, "why": "没定位到模板"}
                return _fail(results, i, r, name, st, _tr, evidence_path=before)
            bx, by, bw, bh = r0["box"]
            _pt = (bx + bw // 2, by + bh // 2)
            ok, msg = act("-Action", "click", "-X", str(_pt[0]), "-Y", str(_pt[1]))
            moved += 1
        elif "move" in st:
            ok, msg = act("-Action", "move", "-X", str(st["move"][0]), "-Y", str(st["move"][1])); moved += 1
        elif "scroll" in st:
            ok, msg = act("-Action", "scroll", "-Direction", st.get("dir", "down"), "-Amount", str(st["scroll"])); moved += 1
        elif "key" in st:
            ok, msg = act("-Action", "key", "-Keys", st["key"]); moved += 1
        elif "type" in st:
            # 2026-12-13（P1 act-seq-fastrun-bypass）：整段搬进 _do_type，快路也走同一段。
            # 以前快路是「SetForegroundWindow 一下就 act(type)」——抢前台（_fg_lock_timed）、
            # 焦点修复、落地复核、补打全被绕过。现在没有第二条打字实现。
            _tf, ok, msg, _type_repaste = _do_type(i, st, before, hooks=hooks)
            if _tf is not None:
                return _fail(results, i, _tf, name, st, _tr, evidence_path=before)
            moved += 1 + _type_repaste
        elif "gate" in st:
            platform = st["gate"] or "all"
            out = _run([PY, os.path.join(HERE, "发布门禁.py"), platform], timeout=200)
            blob = ((out.stdout or "") + (out.stderr or "")).strip()
            expect_pass = bool(st.get("expect_pass", True))
            is_pass = ("可以发" in blob)
            ok = (out.returncode == 0) if expect_pass else (out.returncode != 0)
            msg = blob.splitlines()[-1][:120] if blob else "no output"
        elif "run" in st:
            spec = st["run"]
            script = os.path.join(HERE, spec.get("script", ""))
            args = spec.get("args", [])
            out = _run(_pwsh_file(script, args, bypass=True), timeout=TIMEOUT_STEP_SCRIPT)
            blob = (out.stdout or "") + (out.stderr or "")
            expect = spec.get("expect")
            ok = run_step_ok(out.returncode, blob, expect)
            msg = ("rc=%d " % out.returncode) + blob.strip()[-120:].replace("\n", " ")
        elif "wait" in st:
            time.sleep(float(st["wait"])); ok, msg = True, "waited"
        elif "stable" in st:
            out = _run([PY, os.path.join(HERE, "手眼.py"), "stable"])
            ok = "true" in (out.stdout or "").lower(); msg = "stable"
        elif "expect" in st:
            # 2026-11-28.14：expect = 这一条链自己证明「结果对不对」，不是靠人看屏幕。
            # 写法：{"expect": {"window": "计算器", "text": "显示为 7"}} 或 {"expect": {"window": "计算器", "title": "计算器"}}
            # 2026-12-15（P0 act-expect-two-judges）：判据只在 _step_settle 里由 _do_expect/
            # _verify_expect 求值一次（三态），这里只放行到动作后段；断言失败不重试（它是判据，不是动作）。
            ok, msg = True, ""
        else:
            ok, msg = False, "未知步骤 " + name
        # 2026-12-13（P1 act-seq-fastrun-bypass）：动作后的整段（观察窗 / changed / effect /
        # expect 复核与重试 / 回执 / 分段计时 / 抽样证据 / 落点）收进 _step_settle，收口钩子
        # 收进 _step_close——快路共用同一份字段，回执形状没有第二种。
        r, good, moved, _pt = _step_settle(i, name, st, before, _pre_img, _pt, _t_ms, ok, msg,
                                           careful, _pf, retried0=_type_repaste, moved=moved)
        good = _step_close(i, name, st, r, good, hooks, _tr, results, before, tr_count=tr_count)
        if not good: return results, i
        _plan.append({"i": i, "kind": name, "at": _pt, "window": (st.get("window") or None), "rect": _rect_plan})
    if base == 0 and not _compile_off and _编译 is not None and _plan:
        try:
            _编译.remember(_编译.key_of(steps), _plan)
        except Exception:
            pass
    return results, 0


def _fast_run(steps, hooks=None, tr=None):
    """动作级编译的重放（28.42）：只做 click_rel / wait / type / expect；任何一步不认识就返回 None 整条回退。

    2026-12-13（P1 act-seq-fastrun-bypass）：快路只在「怎么点」上快——落点用上次成功那一份
    （不定位、不算轨迹、不做点前校验）；「过不过闸、留不留证」与慢路是**同一段代码**：
        _step_prelude（STOP → 租约 → 钩子 before → 让位闸/提权闸 → 底数）
        → 动作（click_rel 复用落点 / type 走 _do_type / expect 走 _do_expect）
        → _step_settle（观察窗 / changed / effect / 回执）
        → _step_close（钩子 after 证明门 / 恢复链 / 时延行 / 追加回执）
    因此快路回执与慢路字段一字不差；--fast 省的是定位与等待，不是闸门与证据。
    另：整条链在**动手之前**先验一遍——不支持的动作或缺落点就整条回退，不点了一半再从头跑。
    """
    import 目标 as _T
    ok, why = _编译.can_replay(_编译.key_of(steps))
    if not ok:
        log("快路不用：%s" % why)
        return None
    plan = _编译.recall(_编译.key_of(steps))
    rows = {r["i"]: r for r in plan["rows"]}
    # 先验一遍再动手（原来边跑边 return None：前面几步已经点过，回退慢路会把它们再点一次）
    for idx, st in enumerate(steps, 1):
        _n = list(st.keys())[0]
        if _n not in ("wait", "click_rel", "type", "expect"):
            log("快路不用：第 %d 步 %s 快路做不了（整条回退，一个动作都不发）" % (idx, _n))
            return None
        if _n == "click_rel" and not (rows.get(idx) or {}).get("at"):
            log("快路不用：第 %d 步没有上次成功的落点（整条回退）" % idx)
            return None
    results = []
    _LEASE_WARN[:] = []
    log("快路：按上次成功的落点重放（%d 步，闸/钩子/观测与慢路同一段）" % len(steps))
    for i, st in enumerate(steps, 1):
        name = list(st.keys())[0]
        _PROF["cur"] = _pf = _Prof()
        _stop_r, _pre_info, _via_fail = _step_prelude(i, name, st, hooks)
        if _stop_r is not None:
            if _via_fail:
                return _fail(results, i, _stop_r, name, st, tr, evidence_path="")[0]
            results.append(_stop_r)
            log(json.dumps(_stop_r, ensure_ascii=False))
            return results
        _t_ms, before, _pre_img = _pre_info
        _pt, okk, msg, _repaste = None, True, "", 0
        row = rows.get(i) or {}
        if name == "wait":
            time.sleep(float(st["wait"])); okk, msg = True, "waited"
        elif name == "click_rel":
            _at = row["at"]
            _pt = (int(_at[0]), int(_at[1]))
            _wt = str(st.get("window") or "")
            if _wt:
                _w, _wwhy = _T.pick_window(_wt)
                if not _w:
                    # 窗口不在：与慢路同一条失败口径，一个 Win32 调用都不发
                    return _fail(results, i,
                                 {"step": i, "kind": "click_rel", "ok": False,
                                  "why": "找不到窗口：%s" % _wwhy},
                                 name, st, tr, evidence_path=before)[0]
                # 2026-12-07 fix3 B2 的口径照搬：点之前先把目标窗口抬到前台
                _fg_lock_timed(int(_w.get("hwnd") or 0), 6, 0.12)
            okk, msg = act("-Action", "click", "-X", str(_pt[0]), "-Y", str(_pt[1]))
        elif name == "type":
            _tf, okk, msg, _repaste = _do_type(i, st, before, hooks=hooks)
            if _tf is not None:
                return _fail(results, i, _tf, name, st, tr, evidence_path=before)[0]
        elif name == "expect":
            okk, msg = True, ""
        r, good, _mv, _pt = _step_settle(i, name, st, before, _pre_img, _pt, _t_ms, okk, msg,
                                         False, _pf, retried0=_repaste, moved=0)
        good = _step_close(i, name, st, r, good, hooks, tr, results, before)
        if not good:
            return results
    _编译.hit(_编译.key_of(steps))
    return results


def run(steps):
    """带跨步恢复的入口（2026-11-28）：失败按策略重试，连续 3 步或同目标定位失败 2 次才停。

    执行仍在 _run_once（原样，不重写动作原语）；这里只决定「要不要从失败步再跑一次」。
    28.42：命令行带 --fast 且这条链编译过、窗口没变，就先走重放。

    **与任务模式不同**：这条路会**自动重试**、可回溯一次只读步；`run_task()` 失败即交人、
    不重试。两套为什么不能简单统一、要统一先决定什么，见 交接\脊髓-恢复两套驱动.md。
    """
    if "--fast" in sys.argv and _编译 is not None:
        fast = _fast_run(steps)
        if fast is not None:
            return fast, (0 if all(r.get("ok") for r in fast) else (fast[-1]["step"] if fast else 1))
    if _恢复 is None:
        return _run_once(steps, 0, None)
    out, failed, _tr = _恢复.drive(lambda rest, b, tracker: _run_once(rest, b, tracker), steps)
    if failed and out:
        rec = (out[-1] or {}).get("recovery") or {}
        log("恢复判定：%s / %s（重试 %s 次，上限 %s）→ %s" % (
            rec.get("cls"), rec.get("reason"), rec.get("retries"),
            rec.get("auto_retry"), rec.get("next")))
        if rec.get("backtrack_used") or any(r.get("backtracked") for r in out):
            log("回溯：失败前回放过一次只读步（等/看/确认），写操作没有重放")
    return out, failed

# ==== 任务模式（2026-12-07 任务对象 / 断点续跑）====
# 用法：python 序列.py steps.json --task <task_id> [--resume]
#       python 序列.py --task <task_id> [--resume]      # 步从 task.json 读
# 与无任务模式的关系：每一步仍原样交给 _run_once（一步一次调用＝一次原语执行），任务模式只在
# 「这一步之前/之后」落盘与判状态，不碰动作原语、不改既有回执字段。

def _opt(name, default=None):
    a = sys.argv
    if name in a and a.index(name) + 1 < len(a):
        return a[a.index(name) + 1]
    return default


def _回执摘要(r, n=160):
    if not isinstance(r, dict):
        return {}
    rec = r.get("recovery") or {}
    out = {"kind": r.get("kind"), "ok": r.get("ok"), "ms": r.get("ms"),
           "changed": r.get("changed"), "effect": r.get("effect"),
           "effect_px": r.get("effect_px"),
           # 2026-12-13（act-seq-shotfail-as-changed）：changed 的三态要连着 state/原因一起看，
           # 只给一个 null 分不清「没变化」和「没看到」。
           "state": r.get("state"),
           "note": str(r.get("note") or "")[:n], "why": str(r.get("why") or "")[:n]}
    if r.get("changed_why"):
        out["changed_why"] = str(r.get("changed_why"))[:n]
    if isinstance(rec, dict) and rec:
        out["recovery_cls"] = rec.get("cls")
        out["next"] = rec.get("next")
        out["human_required"] = bool(rec.get("human_required"))
    return out


# 2026-12-08（review-3 m6）：写步抢不到运行锁 = 拒（rc=3）。
# 一条 runner 进程只跑一条任务，所以「拒过」用模块级字典带到 _main_task 的返回值上，
# 不改 run_task 的返回元组形状（调用方/测试都按 (results, failed) 解包）。
_REFUSED = {"task_id": "", "why": ""}


# 2026-12-13（flow-step-status-two-sources E3 / review-batchE2 C1）：真源写盘失败具名化。
# 上一轮把写序改成「真源（task.json 步状态）先写、失败上抛」之后，异常从 _after /
# _paused_row 一路裸穿到 _main_task 之外：runner traceback + rc=1、任务停在 running、
# 步停在 running、progress 一行不留、finally 还写出 running + ended_at；服务侧
# （反射服务.py:3561）按「rc≠0 且无 failed 步」只能判 INTERRUPTED（可续跑），
# 续跑就把「已经动过手、只是写不进账」的写步当没执行重跑一遍。这是旧写序在同样故障下
# 能走到终态 FAILED 的回归。给它一个具名类型，由 run_task 内的收口点捕获。
class _TrueSourceWriteFault(Exception):
    def __init__(self, reason, step=None, verb="", executed=False):
        Exception.__init__(self, str(reason))
        self.reason = str(reason)
        self.step = int(step or 0)
        self.verb = str(verb or "")
        # 这一步到底动没动手：_after 抛＝动过（executed=True）；_paused_row 抛＝在动手之前
        # 就被拦下（executed=False）。收口要按这个区分「跑了一半写不进账」和「真没跑」。
        self.executed = bool(executed)


def _step_executed_evidence(task_id, i):
    """某一步「曾经动过手」的落盘证据：True=有正面证据 / False=明确没动手 / None=不确定。

    2026-12-13（flow-step-status-two-sources E4 / review-batchE3 F1+F3）。

    「动过手」是**单向**事实：只允许 False/None → True，任何收口都不许把 True 写回 False。
    所以 status 说 pending / human_required / running 时，不能直接当「没跑」，还要回头扫一遍
    progress：该步只要有过一行 executed=True，就永久按「动过手」记账（续跑交人，不许重跑）。

    status 给出的口径（task.json 的 steps[].status 仍是真源）：
      done / failed          → True（这两个状态只可能在动手之后落）；
      pending/human_required → 没有 True 证据时 False（真没跑，重试是安全的）；
      running / 其他 / 读不到 → 没有 True 证据时 None（死在步中间或账写不进，不敢断言）。
    """
    import 任务 as T
    try:
        st = str(T.step_status(task_id, int(i)) or "")
    except Exception:
        st = ""
    if st in ("done", "failed"):
        return True
    try:
        _rows = T.read_progress(task_id)
    except Exception:
        _rows = []
    for _row in _rows:
        try:
            if int(_row.get("i") or 0) != int(i):
                continue
        except Exception:
            continue
        if _row.get("executed") is True:
            return True
    if st in ("pending", "human_required"):
        return False
    return None


# ================================================================ 交人步的确认凭证
# 2026-12-13（P1 flow-human-required-resume）：步停在 human_required 之后，resume 曾把它当
# 「没执行过」直接跑一遍——本该交人点头的步被无声重跑，写步（click/type/scroll）等于二次动手。
# 现在 human_required 是闸：没有人的确认凭证就拒绝续跑，本步一个字都不执行，状态留在 human_required。
#
# 凭证＝任务目录下一份文件，由人写（不是 resume 自己写——再调一次 resume 永远不构成凭证）：
#   运行\任务\<id>\confirm.json
#   {"contract": "spine-confirm/1",
#    "steps": {"3": {"by": "她", "why": "看过了，继续", "at": "2026-12-13T16:00:00+08:00",
#                    "idem_key": "<可选，写上就核>"}}}
# 一份凭证只放行一次：用过就在该条上写 used_at/run，第二次 resume 看到它照样拒（why 写「已用过」）。
# idem_key 对不上＝步内容改过、人没看过新内容，同样拒。凭证从哪来要能在回执里读到（confirm_from）。
CONFIRM_CONTRACT = "spine-confirm/1"


def confirm_path(task_id):
    """确认凭证文件路径（任务目录下 confirm.json，与 truth_write_failed.json 同一层）。"""
    import 任务 as _T
    return os.path.join(_T.task_dir(str(task_id)), "confirm.json")


def _confirm_read(path):
    """读凭证文件 → (obj, "")；读不出/形状不对 → ({}, 原因)。"""
    if not path or not os.path.exists(path):
        return {}, "没有确认凭证文件"
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    except Exception as e:
        return {}, "确认凭证读不出（%s）" % e
    if not isinstance(obj, dict):
        return {}, "确认凭证不是对象"
    if not isinstance(obj.get("steps"), dict):
        return {}, "确认凭证没有 steps 表"
    return obj, ""


def _confirm_write(path, obj):
    """原子写回凭证文件（tmp + replace，40 次退避，和任务模块同一套）。"""
    tmp = "%s.tmp-%d-%d" % (path, os.getpid(), threading.get_ident())
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    last = None
    for _ in range(40):
        try:
            os.replace(tmp, path)
            return True, ""
        except Exception as e:
            last = e
            time.sleep(0.02)
    try:
        os.remove(tmp)
    except Exception:
        pass
    return False, str(last)


def _human_confirm_take(task_id, i, norm, run_id):
    """取本步确认凭证：有且没用过 → (entry, "")，顺手标成已用；否则 (None, 拒因)。

    entry = {"from": 凭证文件路径, "by", "at", "why", "idem_key", "used_at", "run"}
    """
    path = confirm_path(task_id)
    obj, why = _confirm_read(path)
    if why:
        return None, "%s（应为 %s）" % (why, path)
    ent = (obj.get("steps") or {}).get(str(i))
    if not isinstance(ent, dict):
        return None, "凭证 %s 里没有步 %d 的条目" % (path, i)
    # 2026-12-13（P1 flow-human-required-resume 续）：同一份 confirm.json 承载三种人的意图，
    # 只有 mode=retry（或无 mode 的老凭证，等价 retry）能走到「放行＝真的执行一次」。
    # mode=skip / mode=confirm 在续跑入口就被 _skip_human_steps 消费成 skipped（不执行），
    # 绝不许在这里被当成「放行＝再执行一次」——否则人写的是「确认/跳过」、机器读成「再点一次」，
    # 正是本债「没说跑却真跑了」的另一条路。
    _mode = str(ent.get("mode") or "")
    if _mode in ("skip", "confirm"):
        return None, ("凭证 %s 里步 %d 是「%s」凭证（mode=%s）：它只表示「这步不执行」"
                      "（续跑入口已按 skipped 收口），不是放行重跑的凭证。要它再执行一次请用 "
                      "--retry-step %d" % (path, i, "跳过" if _mode == "skip" else "确认", _mode, i))
    if str(ent.get("idem_key") or "") and str(ent.get("idem_key")) != str(norm["idem_key"]):
        return None, "凭证 idem_key 与当前步不符（步内容改过、人没看过新内容）：%s" % path
    used = str(ent.get("used_at") or "")
    if used:
        return None, "凭证已用过（used_at=%s，run=%s），一份只放行一次：%s" % (
            used, str(ent.get("run") or ""), path)
    ent = dict(ent)
    ent["from"] = path
    ent["used_at"] = time.strftime("%Y-%m-%dT%H:%M:%S+08:00")
    ent["run"] = str(run_id)
    obj["steps"][str(i)] = ent
    ok, werr = _confirm_write(path, obj)
    if not ok:
        return None, "凭证写不回（%s），不敢当它放行过：%s" % (werr, path)
    return ent, ""


def _skip_human_steps(task_id, steps, run_id, norms):
    """人显式「这一步不执行」：消费掉 mode=skip / mode=confirm 的凭证，该步按 skipped 收口。

    2026-12-13（P1 flow-human-required-resume 续 / requirement 2 的第二条开关）：human_required
    是「等人」不是「等重试」，默认 resume 一个字都不执行；人要表示「这步别做了，往下走」，
    走 --skip-step N（mode=skip）；要表示「我确认过了、这步不用再动」，走 --confirm --step N
    （mode=confirm）——两者**都不执行**，区别只在凭证上留的 mode 与回执里的 via。

    2026-12-13 第二处（驳回「跳过记成 done」）：落盘状态是 **skipped**，不是 done。
    task.json 是步状态唯一真源，记 done 会让 summary/resume_plan/交接看板都当成真做过；
    skipped 是独立终态：done_n 不含它、next_step 掠过它、看板按「人跳过」显示。

    落点为什么在 run_task 入口而不是 _before：_before 返回非 None 就是「停」，
    跳过必须发生在 done/stmap/pending 算出来之前——否则 _run_once 仍会把它当「该跑的第 N 步」。

    与 _human_confirm_take 共用同一份 confirm.json、同一套 idem_key 校验、同样一份只放行一次；
    区别只在语义：retry＝真的再执行该步，skip/confirm＝一个字都不执行、按 skipped 收口并留审计行。
    返回被跳过的步号列表（空＝没有任何跳过凭证，行为与改动前完全一致）。
    """
    import 任务 as T
    path = confirm_path(task_id)
    obj, why = _confirm_read(path)
    if why:
        return []
    steps_map = obj.get("steps") or {}
    smap = T.step_status_map(task_id)
    out = []
    dirty = False
    for i, st in enumerate(steps, 1):
        # 只跳「真的停在等人」的步：pending 的步本来就会跑，running/failed 的步要交人不能替人决定
        if str(smap.get(int(i)) or "") != "human_required":
            continue
        ent = steps_map.get(str(i))
        _mode = str((ent or {}).get("mode") or "") if isinstance(ent, dict) else ""
        if _mode not in ("skip", "confirm"):
            continue                       # retry（含无 mode 的老凭证）走 _before 的放行分支去执行
        if str(ent.get("used_at") or ""):
            continue                       # 一份只放行一次
        norm = norms[i - 1] if 0 < int(i) <= len(norms) else {}
        if str(ent.get("idem_key") or "") and str(ent.get("idem_key")) != str((norm or {}).get("idem_key")):
            # 步内容改过、人没看过新内容：这里不吞，留给 _before 的闸去拒（拒因会写 idem_key 不符）
            log("步 %d：跳过凭证的 idem_key 与当前步不符，不跳过（交人重看）" % i)
            continue
        ent = dict(ent)
        ent["used_at"] = T.now()
        ent["run"] = str(run_id)
        steps_map[str(i)] = ent
        dirty = True
        _why_skip = (("人跳过（--skip-step %d，by=%s，未执行）：%s" if _mode == "skip"
                      else "人确认放行（--confirm --step %d，by=%s，未执行，标记为跳过）：%s")
                     % (i, str(ent.get("by") or "她"), str(ent.get("why") or "未写原因")))[:200]
        try:
            # 真源先写（与 _paused_row/_after 同一写序），写不进就不跳，绝不留下「行说 skipped、状态说 human_required」
            T.set_step_status(task_id, i, "skipped", _why_skip)
        except Exception as e:
            log("步 %d：人跳过写 done 失败（%s），不跳过它" % (i, e))
            continue
        _rec = {"contract": RECEIPT_CONTRACT, "state": "skipped", "layer": RECEIPT_LAYER,
                "kind": "skipped_by_human", "verb": (norm or {}).get("verb") or "",
                "ok": None, "skipped": True, "executed": False, "via": _mode,
                "why": _why_skip, "confirm_from": path,
                "confirm_by": str(ent.get("by") or ""),
                "note": "人跳过：本步一个字都没执行，结果未经执行验证"}
        try:
            T.append_progress(task_id, {
                "i": i, "verb": (norm or {}).get("verb") or "",
                "idem_key": (norm or {}).get("idem_key") or "",
                "started_at": T.now(), "ended_at": T.now(), "ms": 0,
                "status": "skipped", "ok": None, "cls": "skipped_by_human", "gate": "human_required",
                "why": _why_skip, "executed": False, "skipped": True, "verified": None,
                "kind": "skipped_by_human", "receipt": _rec, "run": run_id})
        except Exception as e:
            log("步 %d：人跳过的审计行落盘失败：%s" % (i, e))
        log("步 %d：人跳过（%s），续跑从下一步接着走" % (i, _why_skip))
        out.append(i)
    if dirty:
        ok, werr = _confirm_write(path, obj)
        if not ok:
            log("跳过凭证写不回（%s）：%s" % (werr, path))
    return out


def run_task(task_id, steps, resume=False):
    """按任务对象跑：剩余步骤整条交给**同一次** _run_once 驱动（与无任务模式同一条动作路径）。

    任务对象只在「每步之前/之后」落盘，不改变动作执行路径：
      以前 = 每步一次 _run_once([st], i-1)（20 次进程级固定开销，p95 1.29× 基线）；
      现在 = 一次 _run_once(pending, base) ，base 传「第一条待跑步 - 1」，绝对步号照旧。
    步前：task.json 该步标 running（被杀＝这里留 running，progress 仍每步恰好一行）；
    步后：落一行 progress，并按步里声明的 expect 做外部读数复核（不成立 → failed/assertion_failed）。
    返回 (results, failed)：failed>0＝停在该绝对步号；0＝全部完成（或本来就没有待跑步）。

    **与无任务模式不同**：这条路**不自动重试**，失败即停 + 交人（`_paused_row`/`stopped`），
    停机靠 `_watch` 看门线程（kill/墙钟/父任务）。两套对照表见 交接\脊髓-恢复两套驱动.md；
    任务模式的 `Tracker` 只记数（`tr_count=True`）供日志读，**不**调 `should_give_up()`
    （它有副作用，会置 `gave_up` 被回执读进去）。
    """
    import 任务 as T
    _CUR_TASK["id"] = task_id
    task = T.load(task_id)
    plan = T.resume_plan(task)
    if plan["no_pending"]:
        log("无待跑步（%d/%d 已 done），不改状态、不重放" % (plan["skip_n"], len(steps)))
        return [], 0
    if not resume and T.read_progress(task_id):
        resume = True          # 已有进度＝这是续跑，按续跑语义（危险步交人）
    # 2026-12-13 E4（review-batchE3 F4）：入口 T.transition(RUNNING) 原来在 try 之外——
    # task.json 一写不进就裸穿出 _main_task（rc=None、task 停 pending、无回执）。
    # 现在把异常记下来，等 _close_true_source_fault 定义好后走与 _after 抛错同一条收口路径。
    _entry_fault = None
    try:
        T.transition(task, T.RUNNING, "resume" if resume else "run")
    except T.IllegalTransition as e:
        log("状态不可运行：%s" % e)
        return [{"step": 0, "kind": "task", "ok": False, "why": str(e)}], 1
    except Exception as e:
        log("任务 %s 入口写 running 失败（真源写盘失败，待收口）：%s" % (task_id, e))
        _entry_fault = _TrueSourceWriteFault(
            "任务入口写 running 失败：%s" % e, step=0, verb="", executed=False)
        _entry_fault.__cause__ = e
    tr = _恢复.Tracker() if _恢复 is not None else None
    run_id = time.strftime("%Y%m%d-%H%M%S")
    norms = T.norm_steps(steps)
    # 2026-12-13（P1 flow-human-required-resume 续）：人在 resume 之前用 --skip-step N / --confirm --step N
    # 表的态，在这一行消费掉——它把该步按 skipped 收口（不执行），必须发生在 done/stmap/pending 之前。
    _skipped = _skip_human_steps(task_id, steps, run_id, norms)
    done = T.done_steps(task_id)
    # 快照在消费跳过之后重新读：此时被跳过的步已经是 skipped，pending 才不会把它当「该跑的第 N 步」。
    stmap = T.step_status_map(task_id)       # running＝上轮被杀在步中间
    _skip_set = {i for i, v in stmap.items() if str(v or "") == "skipped"}
    pending = []
    for i, st in enumerate(steps, 1):
        if i in done and not pending:
            continue                          # 已 done 的步永不重跑（只可能是开头这一段）
        if i in _skip_set:
            continue                          # 人跳过的步永不重跑，也不算 done（任务簿/看板按 skipped 显示）
        pending.append((i, st))
    base = (pending[0][0] - 1) if pending else 0
    if _skipped and not pending:
        # 人把剩下的步全跳过了：没有可跑的步就按完成收口（原来这里只可能是 no_pending 早退，
        # 那条路径一个字不改；这一支只在「本轮真的消费过跳过凭证」时才走）。
        try:
            T.transition(T.load(task_id), T.DONE,
                         "人跳过步 %s（skipped，不是 done），无剩余步"
                         % ",".join(str(x) for x in _skipped))
        except Exception as e:
            log("跳过收尾转 done 失败：%s" % e)
        log("任务 %s：人跳过步 %s，没有剩余步，按 done 收口"
            % (task_id, ",".join(str(x) for x in _skipped)))
        return [], 0
    _state = {"started": {}, "hwnd": {}, "fail": ""}

    # ==== 2026-12-08（节点 4ebc9ba6）：signal / 配额 / 父任务 / 写步运行锁 ====
    # 并发从 1 提到 4 之后，这里补三件「只有一个人跑」时不需要的事：
    #   ① 每个步骤边界读一次 运行\任务\<id>\signal：pause 停在这一步之前；kill 交给看门线程当场收；
    #   ② 配额（quota.max_steps / quota.max_seconds）到点就 failed，kill_reason 写清楚；
    #   ③ 父任务没了 → interrupted + parent_killed，不许留在那儿假装还在跑。
    # 键鼠串行仍复用 任务.acquire_run_lock（不另造一套）：整任务锁取消，改成「写步」边界拿、写完就放，
    # 只读步之间才是真并行。idem_key 的「已 done 不重跑」逻辑一行没动。
    _state["lock"] = False
    _state["kill_reason"] = ""
    _state["stop"] = None
    _state["lock_refused"] = None
    _SIG = {"done": False}
    try:
        _t0_task = T.load(task_id) or {}
    except Exception:
        _t0_task = {}
    _quota = _t0_task.get("quota") if isinstance(_t0_task.get("quota"), dict) else {}
    try:
        _max_steps = int(_quota.get("max_steps") or 0)
    except Exception:
        _max_steps = 0
    try:
        _max_s = float(_quota.get("max_seconds") or 0)
    except Exception:
        _max_s = 0.0
    _parent = str(_t0_task.get("parent") or "")
    _WALL0 = time.time()

    def _flush_exit(code):
        _state["lock"] = False
        try:
            T.release_run_lock()
        except Exception:
            pass
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        os._exit(code)

    def _wd_kill(reason, target, code, why):
        """看门线程的终止路径：先落 kill_reason + 状态，再清信号，最后硬退。

        为什么 os._exit：主线程可能正卡在某个动作原语里（SendInput / 等窗口），
        优雅退出等于等它，而判据要的是「≤3 秒进程没了」。落盘都在这之前做完了。
        """
        _SIG["done"] = True
        try:
            T.set_runtime(task_id, kill_reason=reason, ended_at=T.now())
        except Exception as e:
            log("写 kill_reason 失败（%s）：%s" % (reason, e))
        try:
            T.transition(T.load(task_id), target, why)
        except Exception as e:
            log("看门转 %s 失败：%s" % (target, e))
        try:
            T.clear_signal(task_id)
        except Exception:
            pass
        log(json.dumps({"task_id": task_id, "killed": reason, "why": why,
                        "pid": os.getpid()}, ensure_ascii=False))
        _flush_exit(code)

    def _watch():
        while not _SIG["done"]:
            time.sleep(0.3)
            try:
                _now_st = str((T.load(task_id) or {}).get("status") or "")
            except Exception:
                _now_st = ""
            if _now_st != T.RUNNING:
                return      # 任务已经被别人收了（done/paused/...），看门不再动手
            if T.read_signal(task_id) == "kill":
                _wd_kill("signal_kill", T.ZOMBIE, 1, "收到 kill 信号：进程当场终止")
                return
            if _max_s and (time.time() - _WALL0) > _max_s:
                _wd_kill("quota_wall", T.FAILED, 3, "墙钟超过 max_seconds=%g 秒" % _max_s)
                return
            if _parent:
                try:
                    _pst = str((T.load(_parent) or {}).get("status") or "")
                except Exception:
                    _pst = ""
                if _pst in (T.ZOMBIE, T.INTERRUPTED, T.FAILED, T.DONE) or not _pst:
                    _wd_kill("parent_killed", T.INTERRUPTED, 4,
                             "父任务 %s 已是 %s，子任务不再单独跑" % (_parent, _pst or "不存在"))
                    return

    threading.Thread(target=_watch, name="spine-watch-%s" % task_id, daemon=True).start()

    def _lock_step(wait_s=30.0):
        """写步拿运行锁（复用任务.acquire_run_lock）。拿到返回 True。

        2026-12-08（review-2 m6）：等锁耗时单独累进 _state["lock_wait_ms"]，随行落进 receipt。
        原来行内 ms 把「等运行锁」也算进这一步的执行时长，于是 fix-1 那次出现
        ms=20178 而行内 started_at→ended_at 只有 5s —— 那 15s 是在等别的任务让锁，
        不是这一步动手时间。计时口径拆开之后，ms 才有可能被当成串行的证据；
        但真正的串行证据仍要以靶窗自己的点击日志（毫秒时间戳）为准。
        """
        if _state.get("lock"):
            return True
        t0 = time.time()
        while True:
            ok, why = T.acquire_run_lock(task_id)
            if ok:
                _state["lock"] = True
                _state["lock_at"] = T.now()
                _state["lock_wait_ms"] = (int(_state.get("lock_wait_ms") or 0)
                                          + int((time.time() - t0) * 1000))
                return True
            if time.time() - t0 >= wait_s:
                _state["lock_why"] = why
                return False
            time.sleep(0.1)

    def _unlock_step(why=""):
        """放写步锁。`why` 记在 `_state["lock_release_why"]`——锁谁放的、为什么放，
        事后只看回执就能追（债 flow-run-lock-release-scattered，2026-12-14）。幂等。"""
        if _state.get("lock"):
            try:
                T.release_run_lock()
            except Exception:
                pass
            _state["lock"] = False
            _state["lock_released_at"] = T.now()
            _state["lock_release_why"] = why or "未说明"

    def _progress_row(status, cls, gate, norm, i, why, note=None, receipt=None, extra=None):
        """progress 行唯一构造器（债 flow-four-progress-row-builders，2026-12-14）。

        只造**行**，不写盘——落盘点、失败吞法、与真源（task.json 步状态）的先后
        是各收口自己的语义（_paused_row 真源先写并上抛、_refuse_row 行先、_sig_paused_row 只记日志），
        不收进来。`_quota_stop` 不造行（它的判据要求 progress 只有真跑过的那几行）。
        """
        _rec = {"kind": norm["verb"], "ok": False, "gate": gate, "why": why, "executed": False}
        if note is not None:
            _rec["note"] = note
        if receipt is not None:
            _rec = receipt
        d = {"i": i, "verb": norm["verb"], "idem_key": norm["idem_key"],
             "started_at": T.now(), "ended_at": T.now(), "ms": 0,
             "status": status, "ok": False, "cls": cls, "gate": gate,
             "why": why, "executed": False, "receipt": _rec, "run": run_id}
        if extra:
            d.update(extra)
        return d

    def _sig_paused_row(i, norm, why):
        """pause 信号：本步不执行，落一行 status=paused，任务转 PAUSED。"""
        try:
            T.append_progress(task_id, _progress_row(
                "paused", "paused_signal", "signal", norm, i, why,
                note="收到 pause 信号，本步未执行"))
        except Exception as e:
            log("pause 行落盘失败（步 %d）：%s" % (i, e))
        try:
            T.transition(T.load(task_id), T.PAUSED, "步 %d 收到 pause 信号" % i)
        except Exception as e:
            log("转 paused（signal）失败：%s" % e)
        _state["stop"] = {"reason": "pause", "step": i}
        return {"step": i, "kind": norm["verb"], "ok": False, "paused": True,
                "cls": "paused_signal", "gate": "signal", "why": why, "executed": False}

    def _quota_stop(i, norm, kind, why):
        """配额到点：不执行本步，也不写 progress 行（判据要求 progress 就只有已跑那几行）。"""
        try:
            T.set_runtime(task_id, kill_reason=kind, ended_at=T.now())
        except Exception as e:
            log("写 kill_reason 失败：%s" % e)
        try:
            T.transition(T.load(task_id), T.FAILED, why)
        except Exception as e:
            log("转 failed（%s）失败：%s" % (kind, e))
        try:
            T.clear_signal(task_id)
        except Exception:
            pass
        _state["stop"] = {"reason": kind, "step": i}
        return {"step": i, "kind": norm["verb"], "ok": False, "cls": "quota",
                "gate": "quota", "why": why, "executed": False, "kill_reason": kind}

    def _paused_row(i, norm, why, note):
        """交人：一行 progress（status=human_required）+ 状态转 paused。
        cls 只填 恢复.py:22-30 七类之一（这里是 permission_or_stop）；交人原因走 gate/why 两个字段。
        2026-12-07 fix5（M2）：交人＝没动手，行里 executed=False 说清楚。

        2026-12-13（flow-step-status-two-sources / review-batchE F2）：写序与 done 路径对齐——
        真源（task.json 的步状态）先写、progress 审计行后写；状态写盘失败即上抛，不吞。
        旧序（行先、状态后）在状态写失败时留下「progress=human_required、task.json=running」，
        续跑会把一个已交人的步当没处理过。"""
        try:
            T.set_step_status(task_id, i, "human_required", why)
        except Exception as e:
            log("步 %d 记 human_required 状态失败（真源写盘失败，上抛）：%s" % (i, e))
            # 2026-12-13（E3 / review-batchE2 C1）：具名上抛，交给 run_task 的收口点转终态 FAILED；
            # from e 保留原始 traceback，stderr 里能一路看到真正失败的那次写盘。
            raise _TrueSourceWriteFault(
                "步 %d 记 human_required 状态失败：%s" % (i, e),
                step=i, verb=norm["verb"], executed=False) from e
        # 2026-12-14（flow-two-recovery-drivers 二层）：交人时把 tracker 的连续失败数一并写进
        # note——「因为是第 3 次失败才交人」和「第一次失败就交人」是完全不同的处置依据，
        # 而原来 progress 行只有 why、看不出这一点。**只读不据此停**（任务模式仍是失败即交人）。
        try:
            _sn = tr.snapshot() if tr is not None else {}
            _cn = int(_sn.get("consecutive") or 0)
            if _cn > 1:
                note = ("%s｜连续失败 %d 次（同目标 %s）" %
                        (note or "", _cn, _sn.get("target_fails") or {}))
        except Exception:
            pass
        T.append_progress(task_id, _progress_row(
            "human_required", "permission_or_stop", "human_required", norm, i, why,
            note=note))
        try:
            T.transition(T.load(task_id), T.PAUSED, "步 %d 交人：%s" % (i, why))
        except Exception as e:
            log("转 paused 失败（步 %d）：%s" % (i, e))
        return {"step": i, "kind": norm["verb"], "ok": False, "human_required": True,
                "cls": "permission_or_stop", "gate": "human_required", "why": why}

    def _refuse_row(i, norm, why):
        """写步抢不到运行锁 → 拒（review-3 m6）。

        旧口径（并发上限 4 之前）是**整任务**层面「拿不到锁就 rc=3 拒」，并发之后那段被整块
        删掉了，于是两个 runner 的写步会同时动手。现在按契约本意恢复互斥，只是把锁的边界
        从「整任务」收敛到「动键鼠步」：只读步照样能并行直跑，写步抢不到锁就拒。

        与 _paused_row 的区别：交人是「等人来按继续」，拒是「这条活退回去，请调停者决定」——
        所以步退回 pending（没动手，续跑从这步接着来）、任务判 interrupted、runner 以 rc=3 退出
        （与旧口径的 3 是同一个编码），行里 executed=False 说清没动过手。
        """
        _state["lock_refused"] = {"step": i, "why": why}
        # 2026-12-13：唯一构造器。row 的老键 cls/gate="lock_busy" 与 why=长句 原样保留（读它们的人照旧）；
        # 新加的 kind/holder/retry_after_ms/waiter/retryable 与 receipt 里的六字段同源，调用方二选一都行。
        _lr = T.locked_receipt(why, task_id)
        _lrec = dict(_lr, verb=norm["verb"], note="写步运行锁没拿到，本步未执行",
                     gate="lock_busy", executed=False)
        try:
            T.append_progress(task_id, _progress_row(
                "pending", "lock_busy", "lock_busy", norm, i, why,
                receipt=_lrec,
                extra={"verified": None, "state": _lr["state"], "kind": _lr["kind"],
                       "holder": _lr["holder"], "retry_after_ms": _lr["retry_after_ms"],
                       "retryable": _lr["retryable"], "waiter": _lr["waiter"]}))
        except Exception as e:
            log("拒收行落盘失败（步 %d）：%s" % (i, e))
        try:
            T.set_step_status(task_id, i, "pending", why)
        except Exception as e:
            log("步 %d 退回 pending 失败：%s" % (i, e))
        try:
            # 拒也要留收尾证据：kill_reason + ended_at 一组，和 signal kill 的行一样能读出来
            T.set_runtime(task_id, kill_reason="lock_busy：写步 %d 没拿到运行锁（%s）" % (i, why),
                          ended_at=T.now())
        except Exception as e:
            log("拒收行的 kill_reason 落盘失败：%s" % (e,))
        try:
            T.transition(T.load(task_id), T.INTERRUPTED,
                         "写步 %d 没拿到运行锁（another_runner），按拒收口" % i)
        except Exception as e:
            log("转 interrupted（lock_busy）失败：%s" % (e,))
        _REFUSED.update({"task_id": str(task_id), "why": why})
        _state["stop"] = {"reason": "lock_busy", "step": i}
        return {"step": i, "kind": norm["verb"], "ok": False, "executed": False,
                "cls": "lock_busy", "gate": "lock_busy", "why": why, "stopped": True,
                "receipt": _lrec, "state": _lr["state"], "holder": _lr["holder"],
                "retry_after_ms": _lr["retry_after_ms"], "retryable": _lr["retryable"],
                "waiter": _lr["waiter"]}

    # ==== 2026-12-07 fix4b（C-B）：没声明 expect 的写步，也要有外部读数证明「真生效」====
    # 判据只认 WM_GETTEXT(0x000D) 前后差：写前取一次（全文＋长度＋末尾 40 字＋正文选区），写后取一次。
    #   type        ：落点文本必须含所打内容前 8 字，且与写前不同；
    #   key         ：文本或选区变了；
    #   click 类    ：落点落在真正的正文控件矩形内，且焦点进正文或文本变了；
    # 证明不了（ok=False）→ 这一步不算做成：failed + assertion_failed + 停步。
    # 读不到（超时/无窗口）也按「证明不了」走——「读不到」不许降级成「读到空」。
    # 唯一不判死的是「落点不在正文控件内且文本没变」（点按钮、勾选这类文本证明不了）：
    # 如实记 verified=None + unverified_write，不把它当已验证，也不误杀。
    _PROOF_TYPE = ("type",)
    _PROOF_KEY = ("key",)
    _PROOF_CLICK = ("click", "click_rel", "click_kind", "dbl", "rclick", "drag")

    def _click_in_edit(pt, edit_hwnd, win_hwnd):
        """落点是否落在「真正的正文控件」矩形内。edit == win 表示没找到子控件，不算。"""
        if not pt or not edit_hwnd or int(edit_hwnd) == int(win_hwnd or 0):
            return False
        try:
            import ctypes as _ct
            from ctypes import wintypes as _wt
            _r = _wt.RECT()
            if not _ct.windll.user32.GetWindowRect(_ct.c_void_p(int(edit_hwnd)), _ct.byref(_r)):
                return False
            return (int(_r.left) <= int(pt[0]) <= int(_r.right)
                    and int(_r.top) <= int(pt[1]) <= int(_r.bottom))
        except Exception:
            return False

    def _verify_write_proof(i, st, norm, r):
        """返回 (ok|None, why, detail)。None＝文本证明不了（如实记未复核，不判死也不认已验证）。

        P0 act-type-two-proofs（2026-12-15）：type 步用 _type_landing 同一套三态判据；写前快照
        用 _before 存下的同一份、写后快照用 _do_type 交回的同一份，不再各自重读重判；
        非 type 写步保持原样。
        """
        pre = (_state.get("proof") or {}).get(i) or {}
        if not isinstance(pre, dict):
            pre = {}
        verb = norm["verb"]
        _stored_post = (_state.get("proof_post") or {}).get(i) if verb in _PROOF_TYPE else None
        if isinstance(_stored_post, dict) and _stored_post:
            post = _stored_post
        else:
            post = _text_snapshot(st, _state)
            if not isinstance(post, dict):
                post = {}       # 快照被打桩/返回非 dict：按空快照处理，不让 .get 崩
        typed = str(st.get("type") or "")
        detail = {"before_len": pre.get("len"), "after_len": post.get("len"),
                  "before_tail": str(pre.get("tail") or "")[-12:],
                  "after_tail": str(post.get("tail") or "")[-12:],
                  "sel_before": pre.get("sel"), "sel_after": post.get("sel"),
                  "wm_timeout": int(pre.get("wm_timeout") or 0) + int(post.get("wm_timeout") or 0),
                  "at": r.get("at"), "edit": post.get("edit"),
                  "post_reused": bool(_stored_post)}
        if verb in _PROOF_TYPE:
            _v, _why = _type_landing(pre, post, typed)
            detail["landing"] = ("true" if _v is True else ("false" if _v is False else "unknown"))
            return _v, _why, detail
        if not post.get("hwnd"):
            return False, "写步没有声明 window，无法从外部读回来证明生效", detail
        if not pre.get("readable"):
            return False, "写前就读不到（WM_GETTEXT 超时/无窗口），证明不了这一步生效", detail
        if not post.get("readable"):
            return False, "写后读不到（WM_GETTEXT 超时/无窗口）：记 no_effect，不当「读到空」", detail
        b, a = str(pre.get("blob") or ""), str(post.get("blob") or "")
        if verb in _PROOF_KEY:
            if a != b or pre.get("sel") != post.get("sel"):
                return True, "外部读数：文本/选区变了（%d→%d 字）" % (len(b), len(a)), detail
            return False, "外部读数：文本与选区都没变", detail
        if verb in _PROOF_CLICK:
            pt = r.get("at")
            if _click_in_edit(pt, post.get("edit"), post.get("hwnd")):
                foc = 0
                try:
                    foc = int(_fg_focus() or 0)
                except Exception:
                    foc = 0
                detail["focus"] = foc
                if foc and foc == int(post.get("edit") or 0):
                    return True, "落点在正文控件内，焦点已进正文（%s）" % foc, detail
                if a != b:
                    return True, "落点在正文控件内，文本变了（%d→%d 字）" % (len(b), len(a)), detail
                return False, "落点在正文控件内，但焦点没进正文、文本也没变", detail
            if a != b:
                return True, "文本变了（%d→%d 字）" % (len(b), len(a)), detail
            return None, "落点不在正文控件内且文本未变：文本证明不了（记未复核）", detail
        return None, "该动词不在文本证明范围（记未复核）", detail

    def _exec_hint(i):
        """该步「动没动手」：True=动过，False=没动手，None=不确定。

        2026-12-13（flow-step-status-two-sources）：真源是 task.json 的 steps[].status（5 值契约），
        不再读 progress 行的 executed 字段当状态——否则和 resume_plan 各读一侧，续跑会误判。

        2026-12-13 E4（review-batchE3 F1+F3）：判定收进 _step_executed_evidence——「动过手」是
        单向事实，只允许 False/None → True：
          · status 的 done/failed → True（这两个状态只可能在动手之后落）；
          · status 说 pending/human_required/running 时，仍要扫一遍 progress：该步有过
            executed=True 的行就永久算「动过手」——旧版这里直接返回 False，把上轮「已点过」
            覆盖成「没跑」，续跑就重放了一次点击；
          · 没有正面证据的 running → None（死在步中间 / 账写不进，不敢断言）。
        """
        return _step_executed_evidence(task_id, i)

    def _prev_why(i):
        """本步上次停在 human_required 时记下的 why（task.json steps[i-1].status_why）。"""
        try:
            _t = T.load(task_id) or {}
            _s = ((_t.get("steps") or [])[int(i) - 1] or {})
            return str(_s.get("status_why") or "")[:200]
        except Exception as e:
            log("读步 %d 的 status_why 失败：%s" % (i, e))
            return ""

    def _human_gate_row(i, norm, why, cred_path):
        """步状态是 human_required 但没有确认凭证：拒绝续跑，本步不执行。

        2026-12-13（P1 flow-human-required-resume）。与 _paused_row 的分工：那是「新的交人」
        （写状态、换 reason）；这里只是「同一道闸又拦了一次」——不重写状态、不换 reason，
        只落一行 executed=False 的审计（谁都能从行里读到「这轮 resume 被拒了、拒因是什么」），
        任务保持 PAUSED，步保持 human_required。

        2026-12-13 续（本债 requirement 3）：回执必须能区分两种「在等人」的现场——
          · acted_before=False：这一步从来没动过手，人放行它只是「第一次执行」，安全；
          · acted_before=True ：这一步上轮已经动过手（落盘有 executed=True 的证据，旧 progress 行
            或 task.json 的 done/failed），人再放行它就是**二次点击**，后果不一样。
        两者这轮都 executed=False（本轮一个字都没执行）；区别写在 acted_before / action_needed /
        note 上，不靠调用方猜 kind。
        """
        _hint = _exec_hint(i)
        _acted = (_hint is True)
        _why_extra = ("该步上轮已动过手（落盘有 executed=True 的证据）：人放行它＝再执行一次，即二次点击"
                      if _acted else
                      "该步没动过手：人放行它＝第一次执行")
        why = ("%s｜%s" % (why, _why_extra))[:400]
        _rec = {
            "contract": RECEIPT_CONTRACT, "state": "human_required", "layer": RECEIPT_LAYER,
            # requirement 的 kind="awaiting_human"：这行说的是「在等人」，不是某个动词的动作回执；
            # 动词本身仍留在 verb 字段（读回执的人照旧能按动词过滤）。
            "kind": "awaiting_human", "verb": norm["verb"], "ok": False, "why": why,
            "executed": False, "acted_before": _acted, "awaiting": "human",
            "action_needed": ("confirm_or_skip（再执行会二次点击，优先 --skip-step %d）" % i
                              if _acted else "confirm_or_skip"),
            "gate": "human_required", "confirm_from": cred_path,
            "note": ("在等人，未执行；该步上轮动过手，放行会二次点击" if _acted
                     else "在等人，未执行")}
        try:
            T.append_progress(task_id, {
                "i": i, "verb": norm["verb"], "idem_key": norm["idem_key"],
                "started_at": T.now(), "ended_at": T.now(), "ms": 0,
                "status": "human_required", "ok": False, "cls": "permission_or_stop",
                "gate": "human_required", "why": why, "executed": False,
                "kind": "awaiting_human", "acted_before": _acted,
                "receipt": _rec, "run": run_id})
        except Exception as e:
            log("步 %d 拒跑审计行落盘失败：%s" % (i, e))
        # 状态纠回 human_required：万一被别的路径改成 pending，它就会看起来像「没跑过」
        try:
            if str(T.step_status(task_id, i) or "") != "human_required":
                T.set_step_status(task_id, i, "human_required", why[:200])
        except Exception as e:
            log("步 %d human_required 状态纠回失败：%s" % (i, e))
        try:
            T.transition(T.load(task_id), T.PAUSED,
                         "步 %d 停在 human_required，缺确认凭证：不续跑" % i)
        except Exception as e:
            log("步 %d 拒跑后转 paused 失败：%s" % (i, e))
        return {"step": i, "kind": "awaiting_human", "verb": norm["verb"],
                "ok": False, "human_required": True,
                "cls": "permission_or_stop", "gate": "human_required", "why": why,
                "executed": False, "acted_before": _acted,
                "confirm_from": cred_path,
                "receipt": _rec, "contract": RECEIPT_CONTRACT, "state": "human_required"}

    def _before(i, st):
        norm = norms[i - 1]
        # 2026-12-13（E3 / review-batchE2 C1）：记下「当前停在第几步」——真源写失败时异常
        # 从 _after 抛上来，收口点要靠它把步终态落对（_after 抛时 results 里还没有本步回执）。
        _state["cur"] = i
        _state["lock_wait_ms"] = 0      # review-2 m6：每步单独记等锁耗时（写进该行 receipt）
        # 2026-12-08（节点 4ebc9ba6）：步骤边界先看信号与配额，再谈动手
        _sg = T.read_signal(task_id)
        if _sg == "kill":
            _SIG["done"] = True
            _wd_kill("signal_kill", T.ZOMBIE, 1, "收到 kill 信号：进程当场终止")
        if _sg == "pause":
            _prow = _sig_paused_row(i, norm, "收到 pause 信号：本步不执行，停在步 %d 之前" % i)
            # 2026-12-08（节点 4ebc9ba6）第二轮：pause 的本义是**原地挂住**，不是跳过本步往下走。
            # 第一轮把它当「本步已有一行」继续走，结果 runner 一路扫到队尾退出，人看到的是
            # 「paused」但进程已经没了；随后 POST /resume 又因为 _JOBS 里还有这条 → already_running。
            # 这里改成：落行 + 转 PAUSED，然后就地 0.3s 一轮等信号，等到「清信号且状态回 running」才放行。
            _pt0 = time.time()
            while True:
                time.sleep(0.3)
                _sg2 = T.read_signal(task_id)
                try:
                    _st2 = str(T.load(task_id).get("status") or "")
                except Exception:
                    _st2 = ""
                if _sg2 == "kill" or _st2 == T.ZOMBIE:
                    _SIG["done"] = True
                    _wd_kill("signal_kill", T.ZOMBIE, 1, "暂停中等到了 kill 信号：进程当场终止")
                if _st2 in (T.DONE, T.FAILED, T.INTERRUPTED):
                    _state["stop"] = {"step": i, "reason": "pause 中被外部置成 %s" % _st2}
                    _SIG["done"] = True
                    return _prow
                if _st2 == T.RUNNING and _sg2 in ("", "degrade"):
                    T.clear_signal(task_id)
                    # 2026-12-08（review-1 C2）：解除 pause 必须把早退条件撤掉。以前只 return None，
                    # _state["stop"] 还留着 {"reason":"pause"}，run_task 跑到队尾时 1753 命中
                    # `if _state.get("stop")` 直接 return，跳过 1809 的 transition(DONE)，
                    # 任务永远停在 running（判 4「pause 后能跑完并落 done」就是死在这里）。
                    _state["stop"] = None
                    # 2026-12-08（review-2 C1）：就地续跑这条路原来没清 paused 行 → pause 在步 3 时
                    # progress 会留下「步 3 paused」+「步 3 done」两行，判 4 的「行数严格 = 2+N、
                    # 同一步不出现两次」直接不成立（复审实测 9 行、步 3 出现两次）。
                    # 新 runner 续跑在 1850 一带走的是 clear_signal + drop_progress_status；这里补同一口径：
                    # 本步还没真正执行，把刚落的 paused 行收掉，净效果就是 2+N 行、步号唯一。
                    try:
                        _dropN = T.drop_progress_status(task_id, "paused")
                        if _dropN:
                            log("步 %d：pause 解除，清掉 %d 行 paused 进度（保持 2+N）" % (i, _dropN))
                    except Exception as _e:
                        log("步 %d：清 paused 行失败（行数会多 1）：%s" % (i, _e))
                    log("步 %d：pause 解除，接着做" % i)
                    # 2026-12-08（review-4 C1 + m1）：这里**不许 return**。
                    # return 只是「放行这一步」，代价是把 _before 后半段整块跳过——
                    # 写步的 _lock_step（运行\任务\.lock）、set_step_status(running)、
                    # started 计时、proof 写前底数，全在 return 之后（见下方 175x 一带）。
                    # 于是「pause → 原地 resume」之后落到的那个写步既不握锁（复审实测：
                    # 对照任务 101/249 PRESENT，pause 任务 0/251），也没有底数（m1 误判 failed）。
                    # 改成 break：只跳出这条「原地等信号」的循环，余下按正常步再走一遍；
                    # 配额/上轮 failed/危险步/锁/状态/底数一并恢复，行为与没 pause 过一致。
                    _state["resumed_inplace"] = {"step": i, "at": time.time()}
                    break
                # review-1 m5：原来挂 3600s，服务重启后这条就成了没人收的孤儿 runner
                # （t-b094417-probe-p pid=44604 实测）。改成 60s：到点就地退出，
                # 状态留在 paused 且 runner 让出 _JOBS 槽位，POST /job/<id>/resume 会起新 runner 续跑。
                if time.time() - _pt0 > 60:
                    log("步 %d：pause 挂了 60s 没人续，退出（任务仍留在 paused，可 resume）" % i)
                    _state["stop"] = {"step": i, "reason": "pause 超时退出"}
                    _SIG["done"] = True
                    return _prow
        if _max_steps and i > _max_steps:
            return _quota_stop(i, norm, "quota_steps",
                               "配额 max_steps=%d：步 %d 不执行" % (_max_steps, i))
        if _max_s and (time.time() - _WALL0) > _max_s:
            return _quota_stop(i, norm, "quota_wall",
                               "墙钟超过 max_seconds=%g 秒：步 %d 不执行" % (_max_s, i))
        _prev = str(stmap.get(int(i)) or "")
        # 2026-12-13（P1 flow-human-required-resume）：human_required 是**闸**，不是「没跑过」。
        # 没有人的确认凭证就拒绝续跑：本步一个字都不执行，状态留在 human_required。
        # 凭证必须是任务目录下 confirm.json 里的人写条目；再调一次 resume 永远不构成凭证
        # （resume 只读不写 confirm.json）。有凭证则记账并放行——包括本该被 danger 拦下的步，
        # 人的确认已经替代了那条自动闸。
        _confirmed = None
        if _prev == "human_required":
            _cf, _cf_why = _human_confirm_take(task_id, i, norm, run_id)
            if _cf is None:
                _why = ("步 %d 停在 human_required：%s。本步不执行（保持 human_required）。"
                        "原交人原因：%s。人的意图必须显式表达（三条路，只有第一条会执行）："
                        "`--task %s --retry-step %d`（**真的再执行一次**，唯一会动手的那条）；"
                        "`--task %s --skip-step %d`（跳过该步继续，不执行）；"
                        "`--confirm %s --step %d`（我确认这步已处置，不执行）；"
                        "三者都写进 %s 的 steps[\"%d\"]，一份只放行一次；"
                        "也可以手写一条 {\"by\": \"她\", \"why\": \"为什么可以继续\", \"idem_key\": %r}"
                        "（等价 retry）。只再点一次 resume 永远不算表态"
                        % (i, _cf_why, _prev_why(i) or "（未记）", task_id, i, task_id, i,
                           task_id, i, confirm_path(task_id), i, norm["idem_key"]))
                log(json.dumps({"step": i, "gate": "human_required", "refused": True,
                                "why": _why}, ensure_ascii=False))
                return _human_gate_row(i, norm, _why, confirm_path(task_id))
            _confirmed = _cf
            _state.setdefault("confirm", {})[i] = _cf
            log("步 %d：human_required → 有确认凭证（%s，by=%s），放行本步"
                % (i, _cf.get("from"), _cf.get("by") or "未署名"))
        # 2026-12-14（flow-two-recovery-drivers 三层）：这一段原来五处各自内联一套
        # 「该不该交人」判据，判据和文案混在一起，改一条要看五处。现在判据统一走
        # `恢复.resume_verdict`（纯函数，直测见 _测试_resume_verdict.py），
        # 这里只按它回的 code 选文案——文案里带 verb / hint 这类运行期数据，留在本地。
        _rv_hint = None
        if (_prev == "failed" and norm["write"]) or _prev == "running":
            _rv_hint = _exec_hint(i)
        _rv_refuse, _rv_code = (_恢复.resume_verdict(
            resume=resume, danger=norm["danger"], is_write=norm["write"],
            prev_failed=(_prev == "failed" and norm["write"]),
            prev_running=(_prev == "running"),
            hint=_rv_hint, redoable=step_redoable(norm["verb"]),
            confirmed=_confirmed) if _恢复 is not None else (False, ""))
        if _rv_code == "prev_failed" and (_rv_hint is False or _rv_hint is None):
            log("步 %d 上轮 failed 但真源（task.json）无「动过手」证据（hint=%s），按未执行重试"
                % (i, _rv_hint))
        elif _rv_refuse:
            _RV_MSG = {
                "prev_failed": (
                    "上轮该步已 failed（verb=%s）：续跑路径写步一律交人，不自动重试" % norm["verb"],
                    "失败步：续跑写步不重试，交人"),
                "danger": (
                    "危险步（命中 恢复.DANGER_WORDS）：续跑路径不自动执行",
                    "危险步：续跑路径一律交人，未执行"),
            }
            if _rv_code in _RV_MSG:
                return _paused_row(i, norm, *_RV_MSG[_rv_code])
        if stmap.get(int(i)) == "running":
            # 2026-12-13（E3 / review-batchE2 C1）：先看落盘证据。上轮「真源写不进账」的收口
            # 会留一行 executed=True —— 那说明这步已经动过手，哪怕 verb 是 click / move，
            # 也不许按「没执行」重跑（旧分支只看 verb 白名单，click 类写步会被重跑一次）。
            _hint = _rv_hint
            if _rv_code == "acted":
                return _paused_row(
                    i, norm,
                    "上轮该步已执行、只是真源状态写不进账（task.json=running，verb=%s）：交人" % norm["verb"],
                    "已动手：续跑不重试，交人")
            # 2026-12-13 E4（review-batchE3 F3）：「动过手 / 没动手」两边都没有证据＝未知。
            # 未知不能当「没跑」去重放一次点击，也不能吞掉；按交人处理，步停 running。
            if _rv_code == "unknown":
                return _paused_row(
                    i, norm,
                    "上轮该步状态不明（task.json=running，无「动过手/没动手」的落盘证据，verb=%s）：交人"
                    % norm["verb"],
                    "状态不明：续跑不重试，交人")
            # 上轮被杀在这步中间：task.json 说 running、progress 一行都没有。
            # 2026-12-07 裁定口径：判据是「重来一遍会不会改变世界」，不是 恢复.WRITE_KINDS 的粗分类——
            # 点/移/滚/等/看 重做一次等价（光标落点重设），type/key/run/gate/drag 可能已写进去半截，重来会重复。
            # 2026-12-13（flow-danger-verb-lists-divergent）：上面这句元组改成查 动词属性.py 的
            # idempotent——原来这三个名字和 任务.write_of/宏.ACT_VERBS 是两份口径，改一处另两处不跟。
            # 「点/移/滚」→ idempotent=True 照旧放行；type/key/run/drag/gate → False 交人（gate 只读但
            # 重跑等于再问一次门禁，keep 原口径不放行）。
            if _rv_code == "not_redoable":
                return _paused_row(i, norm,
                                   "上轮被杀在步中间，写步状态不明（task.json=running，verb=%s）" % norm["verb"],
                                   "被杀在步中间：写步不自动重试，交人")
            log("步 %d 上轮被杀但只读/可重做（verb=%s），允许重试" % (i, norm["verb"]))
        if norm["write"]:
            # 2026-12-08（节点 4ebc9ba6）：动键鼠的步全局串行——锁在 任务.py，不另造一套
            # 2026-12-08（review-3 m6）：抢不到锁是**拒**（rc=3），不是暂停、也不是静默并行。
            _wait = cfg_float("SPINE_LOCK_WAIT_S", "lock.wait_s", 30.0)
            if not _lock_step(_wait):
                return _refuse_row(i, norm,
                                   "等写步运行锁 %.0f 秒没等到（%s）：动键鼠全局串行，锁没到手就不动手"
                                   % (_wait, _state.get("lock_why") or ""))
        T.set_step_status(task_id, i, "running")   # 执行前落盘：被杀就留在这个状态
        # 2026-12-08（review-4 m3）：本步「动手耗时」的起点定在这里，和行内 started_at 同一时刻。
        # pause 原地挂住的墙钟发生在这行之前，永远不进 ms；_run_once 通过 hooks["t0"] 取这个数，
        # 于是 ms == ended_at - started_at（同一段区间），不会再出现「ms=7333、行内 0 秒」。
        _state.setdefault("t0", {})[i] = time.time()
        _state["started"][i] = {"i": i, "verb": norm["verb"], "idem_key": norm["idem_key"],
                                "started_at": T.now(), "run": run_id}
        # 2026-12-07 fix4b：M1 记本步 WM 超时基线；C-B 对「写步且没声明 expect」取写前底数。
        _state.setdefault("wmt", {})[i] = _WM_TIMEOUT[0]
        # 2026-12-08（节点 4ebc9ba6，run 步证明口）：run 的证明在动作层自己做完了——
        # 序列.py:999 已按「退出码 == 0 且输出含 expect 子串」判定成败，这里再取文本底数没有意义。
        if norm["write"] and norm["verb"] != "run" and not (isinstance(st.get("expect"), dict) and st.get("expect")):
            try:
                _state.setdefault("proof", {})[i] = _text_snapshot(st, _state)
            except Exception as e:
                _state.setdefault("proof", {})[i] = {}
                log("写步底数读取失败（步 %d）：%s" % (i, e))
        return None

    def _after(i, st, r, good):
        norm = norms[i - 1]
        ex = st.get("expect")
        verified = None
        # 2026-12-07 fix4b（M1）：本步 WM 超时是否涨了——涨了＝「读不到」，不是「读到空」。
        _wmt_d = int(_WM_TIMEOUT[0]) - int((_state.get("wmt") or {}).get(i, _WM_TIMEOUT[0]))
        if isinstance(ex, dict) and ex:
            # P0 act-expect-two-judges（2026-12-15）：判据只在 _step_settle 里求值一次，
            # 这里只消费回执里的 expect_ok（缺失才退回唯一求值器 _verify_expect，仍只算一次）。
            if "expect_ok" in r:
                vok, vwhy = r.get("expect_ok"), str(r.get("expect_why") or "")
            else:
                vok, vwhy = _verify_expect(ex, _state)
            verified = vok            # 三态原样保留：None 是未知，不 bool() 成 False
            r["verify_why"] = vwhy
            if vok is False:
                msg = "内容断言不成立：%s" % vwhy
                r["note"] = (str(r.get("note") or "") + " ｜ " + msg)[:160]
                r["why"] = msg[:120]
                good = False
            elif vok is None:
                r["expect_unknown"] = True
                if good is not False:
                    good = None
                msg = "内容断言未知：%s" % vwhy
                r["note"] = (str(r.get("note") or "") + " ｜ " + msg)[:160]
        elif norm["write"] and norm["verb"] != "run":
            # 2026-12-08（节点 4ebc9ba6，run 步证明口）：原来这里不分动词，run 步也被要求拿窗口文本
            # 前后差自证——run 不声明 window 就必然 failed（实测 rev5-control/pause 步 3 都是
            # "写步未声明 expect 且证明不了生效：写步没有声明 window"）。run 的成败由它自己的
            # 退出码 + expect 子串判定（:999），回执里的 ok 已经带着，不该在这里二次判死。
            # 2026-12-07 fix4b（C-B）：没声明 expect 的写步不再「直接写 done」——
            # 必须用外部 WM_GETTEXT 前后差证明文本发生了期望变化，证明不了就 failed + 停步。
            _pok, _pwhy, _pdetail = _verify_write_proof(i, st, norm, r)
            verified = _pok
            r["verify_why"] = _pwhy
            r["write_proof"] = _pdetail
            if _pok is False:
                msg = "写步未声明 expect 且证明不了生效：%s" % _pwhy
                r["note"] = (str(r.get("note") or "") + " ｜ " + msg)[:160]
                r["why"] = msg[:120]
                good = False
            elif _pok is None:
                # P0-A C1（2026-12-15）：未知不可当通过（与 expect 未知分支同口径）——
                # 落地证明不了就把 good 落 None（不重打、不判死），收口按 unverified 落盘。
                r["unverified_write"] = True   # 文本证明不了（点按钮等）：如实记未复核，不认已验证
                if good is not False:
                    good = None
                msg = "写步落地未知：%s" % _pwhy
                r["note"] = (str(r.get("note") or "") + " ｜ " + msg)[:160]
        if _wmt_d > 0:
            r["no_effect"] = True
            r["wm_timeout_delta"] = _wmt_d
        if int(r.get("ms") or 0) > int(_STEP_TIMEOUT * 1000):
            # 2026-12-07 fix4b（M2）：单步墙钟超上限 → failed + cls=unknown + why=step_timeout。
            r["cls_override"] = "unknown"
            r["why"] = "step_timeout"
            r["note"] = (str(r.get("note") or "") + " ｜ 单步墙钟 %dms > %.0fs" % (
                int(r.get("ms") or 0), _STEP_TIMEOUT))[:160]
            good = False
        r["verified"] = verified
        ok = bool(good)
        # 2026-12-14（flow-two-recovery-drivers 一层）：这段判据链搬进 恢复.classify_step，
        # 让 run 与 run_task 两条驱动共用同一套失败优先级（原来各判一套）。
        cls = (_恢复.classify_step(r, ok, verified, st)
               if _恢复 is not None else ("" if ok else ""))
        st0 = _state["started"].get(i) or {}
        # 2026-12-07 fix5（M5）：expect_change 不成立时 why 只有 "waited"，光看行读不出「为什么没成」。
        if not ok and cls == "assertion_failed" and st.get("expect_change") is True \
                and r.get("changed") is False and verified is not False:
            r["why"] = "expect_change 不成立：窗口内容未变"
        rec = _回执摘要(r)
        rec["verified"] = verified
        rec["executed"] = True   # 2026-12-07 fix5（M2）：走到 after 钩子＝这一步真跑过动作路径
        rec["verify_why"] = str(r.get("verify_why") or "")[:120]
        # 2026-12-07 fix4b：补打/重试次数也要在行里看得到——原来只进 msg 文本和动作回执内部字段，
        # progress 行里根本取不到，复测要「retried 可见」时只能翻日志。
        rec["retried"] = int(r.get("retried") or 0)
        rec["retry_modes"] = r.get("retry_modes") or []
        # 2026-12-13（P1 flow-human-required-resume）：本步是靠人的确认凭证放行的，把凭证
        # 从哪来、谁签的、签在什么时候一起落进回执——"放行了"这件事必须可追溯到具体文件。
        _cfd = (_state.get("confirm") or {}).pop(i, None)
        if _cfd:
            _cff = {"confirm_from": str(_cfd.get("from") or ""),
                    "confirm_by": str(_cfd.get("by") or ""),
                    "confirm_at": str(_cfd.get("at") or ""),
                    "confirm_used_at": str(_cfd.get("used_at") or "")}
            rec.update(_cff)
            r.update(_cff)
        # 2026-12-08（review-2 m6）：本步行内 ms 里有多少是等运行锁（不含真执行）。
        rec["lock_wait_ms"] = int(_state.get("lock_wait_ms") or 0)
        if r.get("no_effect"):
            rec["no_effect"] = True
            rec["wm_timeout_delta"] = int(r.get("wm_timeout_delta") or 0)
        if not ok:
            _state["fail"] = cls or "unknown"
            # 2026-12-13（flow-step-status-two-sources / review-batchE F2）：failed 与 done 同序——
            # 真源（task.json 的步状态）先写、progress 审计行后写。旧序是行先写、状态后写，状态写盘
            # 一失败就留「progress=failed、task.json=running」，续跑把一个动过手的失败步当没执行，
            # 自动重跑一遍。写失败不许吞：先放锁再上抛（调用方看到的是真值写不进去）。
            try:
                T.set_step_status(task_id, i, "failed", cls or "unknown")
            except Exception as e:
                log("步 %d 记 failed 状态失败（真源写盘失败，上抛）：%s" % (i, e))
                # 放锁交给 _after_guarded 的 finally（债 flow-run-lock-release-scattered）
                # 2026-12-13（E3 / review-batchE2 C1）：具名上抛，run_task 收口成终态 FAILED；
                # from e 保留原始 traceback（stderr 里要能看到是哪次写盘失败）。
                raise _TrueSourceWriteFault(
                    "步 %d 记 failed 状态失败：%s" % (i, e),
                    step=i, verb=norm["verb"], executed=True) from e
        try:
            # 复核门：mark_done 只在 ok 且（没声明 expect 或 expect 成立）时给——done 行＝真的验过；
            # mark_done=True 时 append_progress 内部同样先写 task.json 状态、再落审计行。
            T.append_progress(task_id, {
                "i": i, "verb": norm["verb"], "idem_key": norm["idem_key"],
                "started_at": st0.get("started_at") or T.now(), "ended_at": T.now(),
                "ms": int(r.get("ms") or 0), "status": "done" if ok else "failed",
                "ok": ok, "cls": cls, "gate": "",
                "why": ("" if ok else str(r.get("why") or "")[:200]),
                "verified": verified, "executed": True,
                "retried": int(r.get("retried") or 0),
                "retry_modes": r.get("retry_modes") or [],
                "receipt": rec, "run": run_id}, mark_done=ok)
        except Exception as e:
            log("进度落盘失败（步 %d）：%s" % (i, e))
        return good             # 放锁交给 _after_guarded 的 finally（写步做完就放）

    def _after_guarded(i, st, r, good):
        """`_after` 的唯一释放点（债 flow-run-lock-release-scattered，2026-12-14）。

        原来写步锁在 `_after` 里有两条释放路径（正常收尾、真源写失败上抛前各一次），
        任何**非预期**异常（`_verify_expect` 崩、`append_progress` 之外的意外）都会漏放，
        只能等进程退出时的 atexit 兜底。现在外层套一层 finally：正常、可预期上抛、
        意外异常三种都从这一处放锁，锁归属静态可查（`_state["lock_release_why"]` 记原因）。
        """
        try:
            return _after(i, st, r, good)
        finally:
            _unlock_step("after")

    def _close_true_source_fault(i, norm, exc):
        """真源写盘失败在 run_task 内收口：步 failed/running/pending（带 executed 证据）+ 任务 FAILED。

        2026-12-13（flow-step-status-two-sources E3 / review-batchE2 C1）。

        2026-12-13 E4（review-batchE3 F1/F3/F4）三处修正：
          · F1 executed 只许单向升级。旧版 `_ex = bool(getattr(exc, "executed", True))` 直接采信
            「本轮没动手」，于是 _paused_row 抛的 executed=False（它先把步改 human_required 失败
            就上抛）会把上轮写下的 executed=True 覆盖成 False、步退回 pending，续跑把已经点过的
            click 重放一次（复审实测 act=1）。现在先问 _step_executed_evidence：该步只要有过
            executed=True 的落盘证据，就永远按 True 收，任何路径都不许 True→False。
          · F3 兜底路径拿不到证据时不再默认 True，而是 None（未知）：步停 running + 审计行
            executed=None，_exec_hint 见 None 走交人，既不重跑也不吞。
          · F4 入口 T.transition(RUNNING) 写失败也走进这里（run_task 的 _entry_fault），
            不再裸穿出 _main_task（rc=None、无回执）。

        为什么必须收在这里：_after / _paused_row 的「真源先写、失败上抛」把异常交给了
        run_task 的调用方，而 _main_task 只有 finally 没有 except —— 结果 runner
        traceback + rc=1，任务与步都停在 running、progress 一行不留，finally 还写出
        running + ended_at；服务侧（反射服务.py:3561）按「rc≠0 且无 failed 步」判
        INTERRUPTED（可续跑），续跑就把已经动过手的写步当「没执行」重跑。

        收口三件，各自独立重试，任一路成功即留下证据，绝不静默：
          ① 真源：步 → failed（动过手）/ running（未知）/ pending（没动手），why 写明真源写盘失败；
          ② 审计：progress 一行 cls=true_source_write_failed，executed 如实写 True/False/None ——
             task.json 写不进时旁路文件通常还写得进，这是「跑了一半写不进账」的落盘证据；
          ③ 终态：任务 → FAILED（不是 INTERRUPTED：后者可续跑，会让写步二次执行）。
        区分三种故障：
          · executed=True  —— 步已经执行过、只是状态写不进账。必须留 executed=True 证据，
            续跑读到即交人，绝不当「没执行」重跑；三条写不全时落毒标记，续跑见到即拒。
          · executed=False —— 步在动手之前就被拦下（_paused_row 那条路），真没跑。
            审计行如实写 executed=False，步退回 pending，毒标记不落 —— 这种情况续跑重试
            是对的，不该被旧证据误锁。
          · executed=None  —— 兜底路径拿不到证据（不是 _TrueSourceWriteFault 抛上来的）。
            不猜「动过手」，步停 running + 审计行 None，续跑按「状态不明」交人。
        返回 (results, failed) 形状，与 run_task 其它出口一致。
        """
        i = int(i or 0)
        # —— F1/F3：三态判定 + 单向升级。本轮的说法（exc.executed）与历史落盘证据一起看 ——
        _claim = getattr(exc, "executed", None)
        if _claim is not None:
            _claim = bool(_claim)
        _ev = _step_executed_evidence(task_id, i) if i > 0 else False
        if _claim is True or _ev is True:
            _ex = True                      # 动过手：任何路径都不许再写回 False（F1）
        elif _claim is False:
            # 本轮明确没动手。但步已经落过 running（步前 set_step_status）时，上轮动没动过手
            # 仍是未知 —— 按 None 收，步停 running 交人，不许写回 pending 让人重跑。
            _ex = False if _ev is False else None
        else:
            _ex = None                      # F3：拿不到明确证据就是未知，不默认「动过手」
        if _ex is True:
            _step_to = "failed"
        elif _ex is False:
            _step_to = "pending"
        else:
            _step_to = "running"            # 未知：停在步中间，续跑据此交人
        _ex_txt = "已执行" if _ex is True else ("未执行" if _ex is False else "执行与否未知")
        why = ("真源写盘失败（%s: %s）：步 %d %s、状态写不进账"
               % (type(exc).__name__, exc, i, _ex_txt))[:200]
        _unlock_step("true_source_fault")   # _after_guarded 的 finally 已放过；这里是
                                            # 其它上抛路径（步前收口）的兜底，幂等
        step_ok = task_ok = audit_ok = False
        if i > 0:
            for _try in range(3):
                try:
                    T.set_step_status(task_id, i, _step_to, why)
                    step_ok = True
                    break
                except Exception as _e:
                    log("收口：步 %d 写 %s 失败（第 %d 次）：%s" % (i, _step_to, _try + 1, _e))
                    time.sleep(0.05)
        else:
            step_ok = True      # 没有具体步（故障发生在步之前）：没有步账要写
        if i > 0:
            try:
                T.append_progress(task_id, {
                    "i": i, "verb": (norm or {}).get("verb") or "",
                    "idem_key": (norm or {}).get("idem_key") or "",
                    "started_at": T.now(), "ended_at": T.now(), "ms": 0,
                    "status": _step_to, "ok": False, "cls": "true_source_write_failed",
                    "gate": "", "why": why, "verified": None,
                    # executed 如实写：True＝动过手（续跑据此交人，不许当「没执行」重试，
                    # 见 _exec_hint）；False＝真没跑（续跑重试是安全的）；None＝未知（同样交人）。
                    "executed": _ex,
                    "retried": 0, "retry_modes": [],
                    "receipt": {"kind": (norm or {}).get("verb") or "", "ok": False,
                                "note": why, "cls": "true_source_write_failed",
                                "executed": _ex, "true_source_failed": True},
                    "run": run_id})
                audit_ok = True
            except Exception as _e:
                log("收口：步 %d 的审计行也写不进：%s" % (i, _e))
        else:
            audit_ok = True
        for _try in range(3):
            try:
                _cur = T.load(task_id)
                if str(_cur.get("status") or "") not in (T.FAILED, T.DONE):
                    T.transition(_cur, T.FAILED, why)
                task_ok = True
                break
            except Exception as _e:
                log("收口：转 failed 失败（第 %d 次）：%s" % (_try + 1, _e))
                time.sleep(0.05)
        # 毒标记只针对「动过手但账写不进」——真没跑 / 状态不明的步不该被它锁死续跑。
        if _ex is True and not (step_ok and task_ok):
            try:
                _p = os.path.join(T.task_dir(task_id), "truth_write_failed.json")
                with open(_p, "w", encoding="utf-8") as _f:
                    json.dump({"task_id": task_id, "step": i, "why": why,
                               "ts": T.now(), "executed": True,
                               "step_ok": step_ok, "audit_ok": audit_ok,
                               "task_ok": task_ok,
                               "hint": "确认现场后删掉本文件才能续跑"},
                              _f, ensure_ascii=False, indent=1)
                log("收口：真源/终态写不进，已落毒标记 %s" % _p)
            except Exception as _e:
                log("收口：毒标记也写不进：%s" % _e)
        if not (step_ok and audit_ok and task_ok):
            # 2026-12-13 E4（review-batchE3 F3）：stderr 把「下一步该怎么办」写明白——
            # 拿不到正面证据时不再默认「动过手」，也就不能让人照着旧文案去确认现场。
            _concl = ("该步已动手、状态不可信，禁止盲目续跑（确认现场后删 truth_write_failed.json）"
                      if _ex is True else
                      ("该步未动手，可安全重试" if _ex is False else
                       "该步执行与否未知，禁止盲目续跑（按交人处理）"))
            sys.stderr.write(
                "[序列] 真源写盘失败收口未完全成功：executed=%s step_ok=%s audit_ok=%s task_ok=%s｜结论：%s｜%s\n"
                % (_ex, step_ok, audit_ok, task_ok, _concl, why))
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
        _state["fail"] = "true_source_write_failed"
        _state["cur"] = i
        log("任务 %s 收口：步 %d 真源写盘失败 → 步 %s / 终态 failed（executed=%s step_ok=%s audit_ok=%s task_ok=%s）"
            % (task_id, i, _step_to, _ex, step_ok, audit_ok, task_ok))
        return [], i

    # 2026-12-13 E4（review-batchE3 F4）：入口写 running 失败也走同一条收口——
    # 不再裸穿出 _main_task（那会让 rc=None、进程崩、task 停 pending、无任何回执）。
    if _entry_fault is not None:
        _ci = int(pending[0][0]) if pending else 0
        _cn = norms[_ci - 1] if 0 < _ci <= len(norms) else {}
        _entry_fault.step = _ci
        _entry_fault.verb = (_cn or {}).get("verb") or ""
        return _close_true_source_fault(_ci, _cn, _entry_fault)

    def _proof_save(i, pre, post, verdict, why):
        """P0 act-type-two-proofs（2026-12-15）：_do_type 把写前/写后同一份快照与三态结论
        交回给 _after 消费（_verify_write_proof 不再重读重判）。"""
        _state.setdefault("proof", {})[i] = pre
        _state.setdefault("proof_post", {})[i] = post
        _state.setdefault("proof_verdict", {})[i] = {"ok": verdict, "why": why}

    _hooks = {"before": _before, "after": _after_guarded,
              # P0 act-type-two-proofs：_do_type 取 _before 存下的同一份写前快照、交回同一份写后快照
              "proof_pre": lambda _i: (_state.get("proof") or {}).get(_i),
              "proof_save": _proof_save,
              # 2026-12-08（review-4 m3）：本步计时起点＝_before 放行时刻
              "t0": lambda _i: (_state.get("t0") or {}).get(_i)}
    try:
        # 2026-12-13（P1 act-seq-fastrun-bypass）：--fast 也进任务路径，但只换「怎么点」——
        # 让位闸/提权闸、钩子（写前底数 _before / 证明门 _after）、观测与回执走的是与
        # _run_once 同一段 _step_*。快路先整条验一遍，做不了就返回 None 落回 _run_once，
        # 不会「点了一半再回退」把已点过的步再点一次。
        _fres = None
        if base == 0 and "--fast" in sys.argv and _编译 is not None and pending:
            _fres = _fast_run([st for _i, st in pending], hooks=_hooks, tr=tr)
        if _fres is not None:
            res = _fres
            failed = 0 if all(r.get("ok") for r in _fres) else int(
                (_fres[-1].get("step") if _fres else pending[0][0]) or 1)
            log("快路：任务 %s 重放 %d 步，%s"
                % (task_id, len(_fres), "全部通过" if failed == 0 else "停在第 %d 步" % failed))
        else:
            res, failed = _run_once([st for _i, st in pending], base, tr,
                                    _compile_off=(base != 0),
                                    hooks=_hooks, tr_count=True)
    except _TrueSourceWriteFault as _ft:
        # 2026-12-13（E3 / review-batchE2 C1）：真源写失败的唯一收口点。不许再穿出 _main_task。
        _ci = int(getattr(_ft, "step", 0) or _state.get("cur") or 0)
        _cn = norms[_ci - 1] if 0 < _ci <= len(norms) else {}
        return _close_true_source_fault(_ci, _cn, _ft)
    except Exception as _e:
        # 兜底：任何从 _run_once 逃出来的异常都不许把任务留在 running——留在 running
        # 且没有 failed 步，服务侧会判 INTERRUPTED（可续跑），等于把「跑到一半」当成「没跑」。
        _ci = int(_state.get("cur") or 0)
        _cn = norms[_ci - 1] if 0 < _ci <= len(norms) else {}
        log("任务 %s 在步 %s 处抛出未预期异常：%s: %s" % (task_id, _ci, type(_e).__name__, _e))
        return _close_true_source_fault(_ci, _cn, _e)
    results = res or []
    # 2026-12-08（节点 4ebc9ba6）：信号 pause / 配额到点 已经在钩子里把状态收好，
    # 这里必须早退——否则下面「failed 但没动过手」的分支会把它改判成 interrupted 并多写一行。
    if _state.get("stop"):
        _SIG["done"] = True
        log("任务 %s 停在步 %s（%s）" % (task_id, (_state["stop"] or {}).get("step"),
                                     (_state["stop"] or {}).get("reason")))
        return results, failed
    last = results[-1] if results else {}
    # 2026-12-14（债 flow-two-recovery-drivers）：把任务模式自己的失败计数与「该不该放弃」
    # 写进日志。**不据此停**——任务模式的停止语义是「失败即交人（_paused_row）」，比无任务
    # 模式的「连续 3 步才停」更严；这里只让那套判据在任务模式下也有读数可查。
    # 注意：**不许**在这里调 tr.should_give_up()——它有副作用（置 gave_up / give_up_reason），
    # 而 gave_up 会被 _recover_attach 的 receipt 读进回执，测试按「第 1 步应跑完」直接判红。
    if tr is not None and failed:
        _tr_snap = tr.snapshot()
        _would = (bool(_tr_snap.get("consecutive", 0) >= tr.max_consecutive)
                  or any(c >= tr.max_same_target for c in (_tr_snap.get("target_fails") or {}).values())
                  or bool(_tr_snap.get("gave_up")))
        log("任务 %s 失败计数：连续 %d / 同目标 %s / 累计 %d；恢复链判「该放弃」=%s" % (
            task_id, _tr_snap.get("consecutive"), _tr_snap.get("target_fails"),
            _tr_snap.get("total"), _would))
    if failed and last.get("human_required"):
        return results, failed          # 交人：状态已由 _paused_row 转 paused，不再改
    if failed:
        # 2026-12-07 fix5（M1+M2）：判据从「results 里有没有这步」改成「这步到底动没动手」。
        # 原来 `any(x.get("step") == failed)` 恒真（失败收口总会 append 一条带 step 的回执），
        # 于是「让位闸/前置检查挡在动手之前」也被记成 failed：task.json=failed、progress 一行都没有，
        # 两处说法打架，续跑还被 1394 的「上轮 failed 写步一律交人」白拦成人工。
        # 现在 _fail 统一带 executed=False、正常动作路径带 executed=True，两种情形分别收口。
        # 2026-12-13 E4（review-batchE3 F1）：再加一道单向证据——results 一行都没有时回头问
        # _step_executed_evidence，该步曾经动过手就不许判 interrupted（会被续跑重放）。
        _executed = (any(int(x.get("step") or 0) == int(failed) and x.get("executed") is not False
                         for x in results)
                     or _step_executed_evidence(task_id, failed) is True)
        _n = norms[failed - 1] if 0 < failed <= len(norms) else {}
        if not _executed:
            # 没动过手（闸门/定位/点前校验/前台校验拦下）→ 步退回 pending + progress 落一行 pending，
            # 两处一致；任务判 interrupted（不是 failed：没有任何一步失败，下一次 resume 接着跑）。
            _why = ("未执行（闸门/前置检查拦下，已退回 pending）："
                    + (str(last.get("why") or last.get("note") or "unknown")))[:240]
            # 2026-12-13：闸门拒是**另一类**（kind=gate_blocked），与锁被占用的是同一个构造器的
            # 不同入口 —— 两类字段形状一致，种类不同，不许互相冒充。
            _grec = _锁.闸门拒(
                "seq@%d/%s" % (os.getpid(), task_id), 为什么=_why,
                reason="gate_blocked", note=_why, gate="gate_blocked", executed=False)
            try:
                T.set_step_status(task_id, failed, "pending", _why)
            except Exception as e:
                log("步 %d 退回 pending 失败：%s" % (failed, e))
            try:
                T.append_progress(task_id, {
                    "i": failed, "verb": _n.get("verb") or "", "idem_key": _n.get("idem_key") or "",
                    "started_at": T.now(), "ended_at": T.now(), "ms": 0,
                    "status": "pending", "ok": False, "cls": "gate_blocked", "gate": "gate_blocked",
                    "why": _why, "verified": None, "executed": False,
                    "receipt": dict(_grec, verb=_n.get("verb") or ""),
                    "run": run_id,
                    "state": _grec["state"], "retry_after_ms": _grec["retry_after_ms"],
                    "retryable": _grec["retryable"], "waiter": _grec["waiter"]})
            except Exception as e:
                log("步 %d 退回 pending 的 progress 行落盘失败：%s" % (failed, e))
            try:
                T.transition(T.load(task_id), T.INTERRUPTED, _why)
            except Exception as e:
                log("转 interrupted 失败（步 %d）：%s" % (failed, e))
            return results, failed
        # 动过手而失败 → task.json 停在 failed（progress 已写 failed 行，两边一致）。
        try:
            if str(T.step_status(task_id, failed) or "") != "failed":
                T.set_step_status(task_id, failed, "failed",
                                  str(_state.get("fail") or last.get("why") or "unknown")[:200])
        except Exception as e:
            log("步 %d 记 failed 失败：%s" % (failed, e))
        try:
            T.transition(T.load(task_id), T.FAILED,
                         "步 %d 失败（%s）" % (failed, _state["fail"] or "unknown"))
        except Exception as e:
            log("转 failed 失败（步 %d）：%s" % (failed, e))
        return results, failed
    try:
        T.transition(T.load(task_id), T.DONE, "all steps done")
    except Exception as e:
        log("转 done 失败：%s" % e)
    return results, 0


def _main_task(task_id=None, task_file=None, resume=False):
    import 任务 as T
    steps = None
    if task_file:
        with open(task_file, encoding="utf-8") as f:
            steps = json.load(f)
    if task_id and T.exists(task_id):
        task = T.load(task_id)
        if steps is None:
            steps = [s.get("step") for s in (task.get("steps") or [])]
        else:
            a = [s.get("idem_key") for s in (task.get("steps") or [])]
            b = [s["idem_key"] for s in T.norm_steps(steps)]
            if a != b:
                log("步内容与任务 %s 不一致（idem_key 对不上），拒绝续跑" % task_id)
                return 2
    elif steps is not None:
        task = T.create(steps, task_id=task_id)
        task_id = task["task_id"]
    else:
        log("没有步可跑：给 steps.json（可配 --task <id>）或已存在的 --task <id>")
        return 2
    # 2026-12-13（flow-step-status-two-sources E3 / review-batchE2 C1）：上轮真源写盘失败的
    # 最后一手证据。task.json 自己写不进时，收口把「该步已执行、状态不可信」落在 task 目录。
    # 续跑见到它一律拒：不许按「没执行」把动过手的写步重跑一遍。删掉它才能续跑＝交人。
    if resume and task_id:
        _poison = ""
        try:
            _poison = os.path.join(T.task_dir(task_id), "truth_write_failed.json")
        except Exception as _e:
            log("毒标记路径取不到（%s）：%s" % (task_id, _e))
        if _poison and os.path.exists(_poison):
            try:
                with open(_poison, encoding="utf-8") as _pf:
                    _pv = json.load(_pf)
            except Exception as _e:
                _pv = {}
                log("毒标记读不出（%s）：%s" % (_poison, _e))
            _msg = ("上轮真源写盘失败（步 %s：%s）：该步已动手、状态不可信，续跑拒跑；"
                    "确认现场后删掉 %s 再续"
                    % (_pv.get("step"), str(_pv.get("why") or "")[:120], _poison))
            log(_msg)
            sys.stderr.write("[序列] %s\n" % _msg)
            try:
                T.transition(T.load(task_id), T.FAILED, _msg[:200])
            except Exception as _e:
                log("毒标记存在但转 failed 失败：%s" % _e)
            return 1
    log("任务 %s：%d 步，%s" % (task_id, len(steps), "续跑" if resume else "首跑"))
    # 2026-12-08（节点 4ebc9ba6）：**整任务运行锁取消**——并发上限 4 之后，键鼠串行
    # 改由「写步」边界拿锁（run_task._before/_after 里的 _lock_step/_unlock_step）。
    # 这里只负责进程身份（pid/started_at）与审计索引；续跑前清残留信号与 paused 行。
    try:
        T.clear_signal(task_id)
        T.drop_progress_status(task_id, "paused")
        # 2026-12-08（review-3 C2）：起跑必须清上一轮的 ended_at —— 它和 kill_reason 是同一组
        # 收尾证据。留着旧 ended_at，任何「ended_at 非空 ⇒ 已结束」的判读都会把正在跑的活认成完成。
        T.set_runtime(task_id, pid=os.getpid(), started_at=T.now(), kill_reason="", ended_at="")
        T.upsert_index(task_id)
    except Exception as e:
        log("任务身份落盘失败（%s）：%s" % (task_id, e))
    try:
        results, failed = run_task(task_id, steps, resume=resume)
    finally:
        try:
            T.release_run_lock()
        finally:
            try:
                # 2026-12-13（E3 / review-batchE2 C1）：ended_at 只许在终态/暂停态写。
                # 留在 running 却写 ended_at，正是 :2677-2678 点名的矛盾态——任何
                # 「ended_at 非空 ⇒ 已结束」的判读都会把正在跑的活认成完成。正常路径
                # （done/failed/paused/interrupted/zombie）读数与以前一致，只有「不该
                # 结束却还没收口」的异常路径不再写这个字段。
                _st_end = str((T.load(task_id) or {}).get("status") or "")
                if _st_end in (T.DONE, T.FAILED, T.INTERRUPTED, T.PAUSED, T.ZOMBIE):
                    T.set_runtime(task_id, ended_at=T.now())
                else:
                    log("任务 %s 收尾时仍是 %s，不写 ended_at（避免 running+ended_at 矛盾态）"
                        % (task_id, _st_end or "空"))
                T.upsert_index(task_id)
            except Exception as e:
                log("任务收尾落盘失败（%s）：%s" % (task_id, e))
    # 2026-12-08（review-3 m6）：写步没拿到运行锁 → 拒退出码。
    # 2026-12-13（core-lock-blocked-receipt-clones）：改用 _锁.RC_LOCK_BLOCKED(6)。
    # 旧口径是 rc=3，但 3 已被 反射服务.py:2329 当作 STOP（急停）用：两者混用会把
    # 「锁被占」误报成「用户停手」，比退出码不统一更糟。
    # 状态已由 _refuse_row 收成 interrupted、步退回 pending，这里只负责退出码。
    if str(_REFUSED.get("task_id") or "") == str(task_id):
        log("任务 %s：写步没拿到运行锁，按拒退出 rc=%d（%s）"
            % (task_id, _锁.RC_LOCK_BLOCKED, str(_REFUSED.get("why") or "")[:160]))
        return _锁.RC_LOCK_BLOCKED
    ok = sum(1 for r in results if r.get("ok"))
    log("任务 %s 完成 %d/%d，%s" % (task_id, ok, len(results),
                                  ("停在第 %d 步" % failed) if failed else "全部通过"))
    log(json.dumps({"task_id": task_id, "ok": failed == 0, "failed_step": failed,
                    "steps": len(steps), "ok_steps": ok, "task_dir": T.task_dir(task_id)},
                   ensure_ascii=False))
    record_experiment("sequence-task", task_id, task_id, results, failed, ok, len(steps))
    return 0 if failed == 0 else 1


def _cli_confirm():
    """写一条人工表态凭证（confirm.json）——人「显式表态」的唯一入口，一份只放行一次。

    2026-12-13 补：human_required 改成真闸之后，放行只能手写 confirm.json，
    交人回执上没人会知道要写这个文件——给它一个说得出口的入口。

    2026-12-13 续（P1 flow-human-required-resume）：human_required 是「等人」不是「等重试」，
    默认 resume 一个字都不执行；人要做什么必须显式说出来。同一份凭证承载三种意图
    （同一套 idem_key 校验、同样一份只放行一次），**只有 retry 会执行**：
      --retry-step N   再执行第 N 步                     → mode=retry  （唯一会执行的那一条）
      --skip-step  N   跳过第 N 步、往下走                → mode=skip   （不执行，按 skipped 收口）
      --confirm --step N  我确认这步已处置、别再动它      → mode=confirm（不执行，按 skipped 收口）

    2026-12-13 第二处（驳回「--confirm 当 retry 的别名」）：--confirm 的原意是「我确认这步安全/
    已处置」，不是「再执行一次」。把它映射成 retry ＝ 让一次安全确认变成重复点击，比原来更难防
    （人以为自己只是放行）。现在 --confirm 只写 mode=confirm，全程不执行；要真跑必须打
    --retry-step N，独立命名、独立 mode、不由任何老参数映射而来。

    用法：
      序列.py --task <tid> --retry-step N   [--by 名字] [--why 原因] [--idem key]
      序列.py --task <tid> --skip-step  N   [--by 名字] [--why 原因] [--idem key]
      序列.py --confirm <tid> --step N      [--by 名字] [--why 原因] [--idem key]
    """
    _skipv = _opt("--skip-step")
    _retv = _opt("--retry-step")
    if _skipv is not None:
        mode = "skip"
    elif _retv is not None:
        mode = "retry"
    else:
        mode = "confirm"           # --confirm <tid> --step N：确认放行＝不执行，绝不映射成 retry
    tid = _opt("--confirm") or _opt("--task") or ""
    if not tid:
        print("用法：序列.py --task <tid> --retry-step N ｜ --skip-step N ｜ "
              "序列.py --confirm <tid> --step N（＝确认，不执行）")
        return 2
    st = _skipv if _skipv is not None else (_retv if _retv is not None else _opt("--step"))
    if st is None:
        print("缺步号：--retry-step N ／ --skip-step N ／ --step N（配 --confirm）")
        return 2
    try:
        i = int(st)
    except Exception:
        print("--step 要整数：%s" % st)
        return 2
    by = _opt("--by") or os.environ.get("USERNAME") or "她"
    why = _opt("--why") or "人工确认放行"
    idem = _opt("--idem") or ""
    path = confirm_path(tid)
    if os.path.exists(path):
        obj, err = _confirm_read(path)
        if err:
            # 读不出就不覆盖：宁可报错也不把她的凭证抹掉
            print("现有凭证读不出，不敢覆盖：%s" % err)
            return 1
    else:
        obj = {"contract": CONFIRM_CONTRACT, "steps": {}}
    obj.setdefault("contract", CONFIRM_CONTRACT)
    steps = obj.get("steps")
    if not isinstance(steps, dict):
        steps = {}
        obj["steps"] = steps
    old = steps.get(str(i))
    if isinstance(old, dict) and str(old.get("used_at") or ""):
        print("注意：第 %d 步原有凭证已用过（used_at=%s），本次覆盖成新的一份"
              % (i, old.get("used_at")))
    ent = {"by": str(by), "why": str(why), "mode": mode,
           "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    if idem:
        ent["idem_key"] = str(idem)
    steps[str(i)] = ent
    ok, werr = _confirm_write(path, obj)
    if not ok:
        print("凭证写不进（%s）：%s" % (werr, path))
        return 1
    print(json.dumps({"ok": True, "task": str(tid), "step": i, "by": str(by),
                      "why": str(why), "mode": mode, "path": path, "need_resume": True},
                     ensure_ascii=False))
    return 0


def main():
    global _STEP_TIMEOUT
    # 2026-12-13：人工放行入口，先于其余分支（--task/--resume 都不该抢它）。
    # 2026-12-13 续：人的两种显式意图 --retry-step / --skip-step 也走这个入口——
    # 它们只写 confirm.json，绝不在这里顺手 resume（写凭证与执行分开，人才看得见发生了什么）。
    if ("--confirm" in sys.argv or "--retry-step" in sys.argv
            or "--skip-step" in sys.argv):
        return _cli_confirm()
    # 2026-12-07 fix4b（M2）：单步墙钟上限接到任务路径——--step-timeout 秒，默认 60。
    try:
        _st = _opt("--step-timeout")
        if _st:
            _STEP_TIMEOUT = max(1.0, float(_st))
    except Exception:
        pass
    _tid = _opt("--task")
    _tfile = _opt("--task-file")
    if _tid or _tfile:
        return _main_task(_tid, _tfile, resume=("--resume" in sys.argv))
    if len(sys.argv) < 2: print(__doc__ or "用法见文件头"); return 2
    with open(sys.argv[1], encoding="utf-8") as f: steps = json.load(f)
    log("步数 %d，开始（每步都会重新定位 + 过闸）" % len(steps))
    results, failed = run(steps)
    ok = sum(1 for r in results if r.get("ok"))
    log("完成 %d/%d，%s" % (ok, len(results), ("第 %d 步失败" % failed) if failed else "全部通过"))
    task_name = sys.argv[sys.argv.index("--task") + 1] if "--task" in sys.argv else os.path.basename(sys.argv[1])
    record_experiment("sequence", task_name, task_name, results, failed, ok, len(steps))
    return 0 if failed == 0 else 1

if __name__ == "__main__":
    # 2026-11-25.43 整段序列持续亮（含步间空档）
    _H = None
    try:
        import 提示 as _H
        _H.begin("脊髓·序列", os.path.basename(sys.argv[1]) if len(sys.argv) > 1 else "")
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