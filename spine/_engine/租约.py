# 生成物，勿手改；源=工具/界面反射/租约.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""租约.py —— 会话租约（窗口级独占）的唯一实现。

一份事实源：`D:\\嘎嘎大鱼\\运行\\租约.json`
  {"version": 1, "denied_total": 0,
   "leases": {"<lease_id>": {"lease_id","owner","window","window_norm","task","pid","ttl_s","acquired_at","expires_at"}}}

为什么单文件 + 原子替换：反射服务（8811）、序列.py（每条活一个子进程）、脊髓统.py（每条命令一个进程）
三方都要读同一份真值；就地覆写会在断电/被杀时留下半截 JSON，读的人就把「没租约」当成「谁都能动」。
写临时文件再 os.replace，读的人只会看见旧的完整版本或新的完整版本。

为什么窗口标识用「标题片段」而不是 hwnd：脊髓全线（--window / 序列 steps.window / 归属表之外的调用）
都用标题片段认窗口，新造一套 id 会让调用方必须多传一个字段才能用租约。标题归一化后比较，
两段只要一段以**词边界**包含另一段（长度≥3）就算同一扇窗。

2026-12-13（core-window-identity-three-ways）：**「片段 -> hwnd」的裁定也只有这一份实现**
（本文件 resolve_window，窗口表由调用方枚举后传进来）。反射服务 /claim、/task 与 脊髓统
--window 归属守卫都调它，别再各写一份 lower()+substring：三套判定会让同一扇窗在归属和租约里
互相不认（`abcabc` 命中 `abcabcabc`、`*未保存` 一边对得上一边对不上）。

降级（spec 语义约束最后一条，2026-12-09 fix-2 按 review-2 C2 收紧）：
  - **读不出/写不进/拿不到跨进程锁 → acquire 不发租约**，返回 {ok:false, reason:"lease_degraded",
    lease_warn:<原因>}，不再在无互斥的情况下「读-改-写」发一张只在本地成立的牌；
  - spec:19 的「降级为无租约并继续」指的是**不带 lease_id 的旧动作照常执行**（动作侧不受影响），
    不是在租约发放侧假装成功——假装成功会让 6 个进程同时以为自己是持窗者（review-2 C2 实测）。

本模块只 import 标准库与同目录叶子模块（锁.py / 锁回执.py），可以被 反射服务 / 序列 / 脊髓统
任何一方导入，不启动线程、不碰 Win32。
"""
import contextlib
import json
import os
import sys
import threading
import time
import uuid

# 2026-12-13（core-lock-blocked-receipt-clones）：拒绝回执不再本文件自己拼 dict。
# 锁回执.py 是叶子模块（只 import 标准库），与租约.py 同目录同生命周期，不会多一层依赖。
import 锁回执 as _锁

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
# 2026-12-13（act-four-lock-and-pid-impls）：文件锁与判活的唯一实现；被 spec 加载时同目录未必在
# sys.path 上，先补一下（和 元素库.py 对 租约 的处理同款）。
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import 锁 as _文件锁  # noqa: E402
LEASE_FILE = os.path.join(BASE, "运行", "租约.json")

SCHEMA_VERSION = 1
DEFAULT_TTL_S = 120
MIN_TTL_S = 5
MAX_TTL_S = 3600

# 降级用内存兜底（只在文件读写失败时启用；正常路径永远以文件为真值）
_MEM = {"leases": {}, "denied_total": 0, "on": False, "warn": ""}


# ==== 互斥（2026-12-09 fix-1 / review-1 C1；fix-2 / review-2 C2·m1·m2）====
# 为什么需要：acquire 是「读整表 → 判断有没有人持有 → 写整表」，三步之间没有任何互斥时，
# 两个并发调用会同时读到「没人持有」，双双拿到牌——同窗互斥就整个失效（复审实测 12/12 ok）。
# 两道锁：
#   1. 进程内 `threading.RLock`：反射服务是 ThreadingHTTPServer，/lease 写路由不进串行队列，
#      同一进程的两个 POST 是两条真线程。RLock 是因为 acquire 内部还会调用 _bump_denied。
#   2. 跨进程锁文件 `<租约>.lock`（O_CREAT|O_EXCL，原子创建）：序列.py / 脊髓统.py / 服务是
#      三个进程，进程内锁管不到它们。锁文件里写 {"pid","token","at"}，接管前**先读 pid 判活**，
#      再退回 mtime；释放时比对 token，只删自己那把（m1/m2）。
# fix-2（review-2 C2）：原先 LOCK_TIMEOUT_S(8s) < LOCK_STALE_S(15s)，等待者总是先超时降级、
# 「陈旧锁接管」成了走不到的死分支；现在 12s > 4s，接管先于降级。降级时**不发租约**——
# 拿不到跨进程互斥还发牌，等于让 N 个进程同时以为自己是持窗者（实测 6 进程全 ok、只留 1 条）。
# 降级只影响「发新牌」；不带 lease_id 的旧动作照常执行（spec:19）。
LOCK_TIMEOUT_S = 12.0
LOCK_STALE_S = 4.0
# 2026-12-13（element-store-edit-degrades-without-lock）：pid **活着**却按 4s 判残留，等于把
# 持锁 12s 的活进程的锁「接管」掉——写者照样写进库，这就是「锁超时仍然动了库」。活 pid 一律
# 只在锁龄超过 15s（> 12s 等待窗口）才当残留；pid 死了仍立刻接管（.steal 里的清残也仍用 4s）。
LOCK_STALE_LIVE_PID_S = 15.0
_RLOCK = threading.RLock()
_TLS = threading.local()


def _lock_path(lease_file=None):
    """锁文件跟着 LEASE_FILE 走（测试会把 LEASE_FILE 指到 .tmp 下，锁也必须跟着走）。

    2026-12-13（act-learned-json-read-modify-write）：多了个可选 lease_file——
    元素库.py 要复用的只是这套「O_EXCL 建锁 + 判活接管 + token 校验释放」，
    它的临界区是另一份文件（学习到的元素.json），不是租约表。传 None 时行为与以前完全一致。
    """
    return (lease_file or LEASE_FILE) + ".lock"


def _pid_alive(pid):
    """pid 还活着吗。实现已收口到 `锁.pid_alive`（2026-12-13，act-four-lock-and-pid-impls）。

    租约这第四份的老口径是四份里唯一「拿到句柄就算活、问不出来也当活」的（保守：宁可等超时，
    也不抢活人的锁），对应 `锁.pid_alive(pid)` 的默认 `on_error=True`——本文件不传这个参数，
    被抹平的那一条差异写进报告 §9 第 3 条。
    """
    return _文件锁.pid_alive(pid)


def _read_lock_info(p):
    """读锁文件 -> (pid, token)。兼容 fix-1 的纯数字 pid 文本；读不懂返回 (0, "")。"""
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read(400).strip()
    except Exception:
        return 0, ""
    try:
        d = json.loads(raw)
        if isinstance(d, dict):
            return int(d.get("pid") or 0), str(d.get("token") or "")
    except Exception:
        pass
    try:
        return int(raw), ""
    except Exception:
        return 0, ""


def _lock_is_stale(p):
    """这把锁该不该被接管。

    优先判活：锁文件里的 pid 不在了 → 立刻接管（不再等 mtime 变老）；pid 是**本进程**也算残留
    （本进程进临界区靠 RLock，能走到这里说明上一把没释放）。pid 读不出来时才只看 mtime。

    但「pid 活着」不等于「还该占着」：临界区只有一次整表读写（毫秒级），一份比 LOCK_STALE_S
    还老的锁，只可能是进程死在临界区里、或者上一版代码留下的（fix-2 复跑实测：留着这类锁时
    5 个进程全被钉到 12s 超时降级）。所以 pid 活着但锁龄超过阈值 → 也按残留接管。
    """
    try:
        age = time.time() - os.path.getmtime(p)
    except Exception:
        age = None
    pid, _tok = _read_lock_info(p)
    if not pid:
        return age is None or age > LOCK_STALE_S
    if pid == os.getpid():
        return True
    if not _pid_alive(pid):
        return True
    return age is not None and age > LOCK_STALE_LIVE_PID_S


def _steal_lock_stale(p, token):
    """接管一把陈旧锁：**第二次判陈旧 + 删** 这两步只在 `<lock>.steal` 持有者里做。

    为什么非要多这把锁（fix-2 复跑实测）：6 个进程同刻醒来时全都判「pid 999999 已死」，
    A 删锁→A 建锁→A 进临界区；B 的 os.remove 紧跟其后，删掉的是 **A 刚建好的那把**，B 也进去
    → 两个写者同时读-改-写（ok=2、条目互丢）。删除动作必须单赢家。
    """
    sp = p + ".steal"
    try:
        fd = os.open(sp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:                                  # 接管者自己死在半路：按 mtime 清掉，别把锁永久钉住
            if time.time() - os.path.getmtime(sp) > LOCK_STALE_S:
                os.remove(sp)
        except Exception:
            pass
        return False
    except Exception:
        return False
    try:
        try:
            os.write(fd, token.encode("ascii", "ignore"))
        except Exception:
            pass
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
    try:
        if not _lock_is_stale(p):             # 拿到接管权后再确认一次：可能已被上一个接管者换成活锁
            return False
        os.remove(p)
        return True
    except FileNotFoundError:
        return True                           # 已经没了，等于接管成功
    except Exception:
        return False
    finally:
        try:
            os.remove(sp)
        except Exception:
            pass


def _file_lock_acquire(timeout_s, lease_file=None):
    """O_CREAT|O_EXCL 建锁文件，内容 {"pid","token","at"}。返回 token；超时/建不了返回 ""。

    lease_file 给非租约表的临界区用（元素库.py）；不给就是 <LEASE_FILE>.lock，口径不变。
    实现走 `锁.acquire`（2026-12-13，act-four-lock-and-pid-impls）：阈值与 Windows EACCES 处理
    原样搬过去当参数——超时 12s、死 pid 清、活 pid 锁龄 >15s、<lock>.steal 单赢家、判陈旧每 50ms 一次。
    """
    p = _lock_path(lease_file)
    token = uuid.uuid4().hex
    h = _文件锁.acquire(
        p, timeout_s=timeout_s, stale_s=LOCK_STALE_S,
        stale_live_pid_s=LOCK_STALE_LIVE_PID_S, check_pid=True,
        self_pid_stale=True, assume_stale_without_age=False,
        steal_guard=True, stale_probe_s=0.05, poll_s=0.005,
        eacces="retry", token=token,
        content=json.dumps({"pid": os.getpid(), "token": token,
                            "at": round(time.time(), 3)}))
    return token if h else ""


def _file_lock_release(token, lease_file=None):
    """只删自己那把：锁文件里的 token 必须与本次持有的一致（m2：不删别人接管的锁）。

    2026-12-13（element-store-edit-degrades-without-lock）：删除要重试。Windows 上等待方
    每 50ms 读一次锁文件判陈旧，那一瞬 `os.remove` 会报 WinError 32——放不掉的锁会被后来者
    当成活锁，所有写者一起等到超时（实测 case3/case3b 全红）。重试 6 次 × 10ms 即可让开。
    """
    p = _lock_path(lease_file)
    for _ in range(6):
        try:
            _pid, tok = _read_lock_info(p)
            if tok and token and tok != token:
                return
            os.remove(p)
            return
        except FileNotFoundError:
            return
        except Exception:
            time.sleep(0.01)


def write_bytes_atomic(path, data, fsync=True):
    """整份替换一个文件的唯一实现：唯一临时名（pid+随机）→ flush/fsync → os.replace。

    2026-12-13（element-store-bare-writes）：元素库.py 的 save_raw / 手眼.py 的
    _learned_write_atomic / 面板与反馈的写库路径都走这里，别再各自抄一份 open("w")。
    临时名带 pid+随机，是为了多个进程各写各的 tmp，谁也别踩谁的半截文件；replace 前重试，
    是因为 Windows 上刚被别的进程句柄按住时会短暂报 WinError 5（共享冲突）。
    """
    d = os.path.dirname(path)
    if d:
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    tmp = "%s.tmp.%d.%s" % (path, os.getpid(), uuid.uuid4().hex[:8])
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            if fsync:
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
        last = None
        for i in range(40):
            try:
                os.replace(tmp, path)
                return path
            except PermissionError as e:      # WinError 5：别人正开着，10ms 后再试
                last = e
                time.sleep(0.01 + 0.002 * i)
        raise last
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


@contextlib.contextmanager
def _guard():
    """整表「读-判断-写」的互斥。yield {"degraded": bool, "token": str}；token 为空即没拿到跨进程锁。"""
    _RLOCK.acquire()
    depth = int(getattr(_TLS, "depth", 0) or 0)
    holder = {"degraded": False, "token": ""}
    try:
        if depth == 0:
            tok = _file_lock_acquire(LOCK_TIMEOUT_S)
            if tok:
                holder["token"] = tok
            else:
                holder["degraded"] = True
        _TLS.depth = depth + 1
        yield holder
    finally:
        _TLS.depth = depth
        if depth == 0 and holder["token"]:
            _file_lock_release(holder["token"])
        _RLOCK.release()


def _degraded_warn(holder):
    if holder.get("degraded"):
        return ("租约跨进程锁 %.1fs 未拿到（陈旧锁接管阈值 %.1fs），本次不发租约；"
                "不带 lease_id 的旧动作照常执行" % (LOCK_TIMEOUT_S, LOCK_STALE_S))
    return ""


def _degraded_out(warn):
    """降级回执：不给牌，但把原因带出去（动作侧据此照常执行旧行为）。"""
    w = str(warn or "租约层降级")
    return {"ok": False, "reason": "lease_degraded", "need_user": False, "lease_warn": w,
            "why": "租约层降级（%s）：本次不发租约——无互斥下发牌会让多个进程同时以为自己是持窗者；"
                   "不带 lease_id 的旧动作照常执行" % w}


def _now():
    return time.time()


# ==== 窗口标识 ====

def norm_window(w):
    """标题归一化：去首尾空白、去记事本/编辑器前面的未保存 `*`、压缩内部空白、转小写。"""
    s = str(w or "").strip()
    while s[:1] in ("*", " "):
        s = s[1:].strip()
    return " ".join(s.split()).lower()


def _glue(ch):
    """字符是否「粘着」——字母/数字/下划线算粘着。用来判「片段落在词的中间」还是「落在词的边界」。"""
    return ch.isalnum() or ch == "_"


def _bounded_in(short, long_):
    """short 是否以**词边界**出现在 long_ 里。

    只判裸 substring 会把「abcabc」当成「abcabcabc - Notepad」的一部分（后者确实包含前者，
    从第 4 个字符起），于是两扇**不同**的记事本窗被判成同一扇——租约就会拦错窗。
    要求片段前后是空格/连字符/字符串边界，才算同一扇窗的标题片段。
    """
    start = 0
    n = len(short)
    while True:
        i = long_.find(short, start)
        if i < 0:
            return False
        before = long_[i - 1] if i > 0 else " "
        after = long_[i + n] if i + n < len(long_) else " "
        if not (_glue(before) or _glue(after)):
            return True
        start = i + 1


def same_window(a, b):
    """两段窗口标识是否指同一扇窗：归一化后相等，或短的一段**以词边界**出现在长的一段里（长度≥3）。

    为什么允许包含：脊髓 全线用标题**片段**认窗口（--window abc），而序列 steps 里可能写全标题
    （abc - Notepad）。严格相等会让「同一扇窗」在这两处被判成两扇窗，租约就拦自己人。
    为什么必须是词边界：裸 substring 会让「abcabc」命中「abcabcabc - Notepad」——那是另一扇窗。
    """
    na, nb = norm_window(a), norm_window(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    return len(short) >= 3 and _bounded_in(short, long_)


def bounded_in(short, long_):
    """公有词边界判定（2026-12-13）：归一化后相等，或 short 以**词边界**出现在 long_ 里（长度≥3）。

    给「只判两段标题是不是同一扇窗、不需要挑 hwnd」的调用方用；与 same_window 同一口径。
    别再用 `short in long_` —— 裸 substring 是这条债（core-window-identity-three-ways）的根因：
    `abcabc` 会命中 `abcabcabc - Notepad`，那是**另一扇**记事本窗。
    """
    na, nb = norm_window(short), norm_window(long_)
    if not na or not nb:
        return False
    if na == nb:
        return True
    return len(na) >= 3 and _bounded_in(na, nb)


# ==== 窗口解析（三处共用；2026-12-13 修 core-window-identity-three-ways / P1）====
# 为什么要有它：同一扇窗原来有三套判定——
#   ① 租约.same_window：norm_window（去未保存 `*` / 压缩空白 / 小写）+ 词边界；
#   ② 反射服务._find_hwnd：`lower().strip()` 之后**裸 substring 包含**（/claim 与 /task 都用它）；
#   ③ 脊髓统._owner_hwnd：走 _win_list 的「精确标题优先」，而 _win_list 自己也是裸 substring。
# 后果（实测过的两条）：`abcabc` 在 /claim 会命中 `abcabcabc - Notepad` 这扇**别的**窗、在租约里不会；
# `*未保存` 在租约里归一化能对上、在 /claim 里对不上。归属与租约互相不认，就是这条债。
# 所以「给定一个标题串，从窗口表里挑出唯一 hwnd」只留这一个函数，三方都调它。
# 窗口表由调用方给（本模块只 import 标准库、不碰 Win32）：[(hwnd, title)] 或 [{"hwnd","title"}]。

def _row_hwnd_title(row):
    """窗口表的一行 -> (hwnd, title)；dict 与二元组两种形态都吃。"""
    if isinstance(row, dict):
        return row.get("hwnd"), row.get("title")
    try:
        return row[0], row[1]
    except Exception:
        return None, ""


def _uniq_hwnd(seq):
    out = []
    for x in seq:
        if x not in out:
            out.append(x)
    return out


def resolve_window(title_or_hwnd, windows):
    """给定标题串（或 hwnd），从窗口表里挑出**唯一** hwnd -> (hwnd|None, how)。

    how：
      hwnd      调用方直接给了句柄（纯数字）——不查表，原样返回；
      exact     标题原文完全相等（脊髓统原来的「精确标题优先」就是这一档）；
      norm      归一化后相等（去未保存 `*`、压缩空白、小写）；
      bounded   片段以**词边界**出现在标题里（长度≥3；与 same_window 同一口径）；
      ambiguous 同一档命中多扇窗——**不取第一条**，让调用方明确报歧义；
      none      一档都没命中（含空串、窗口表为空）。

    为什么歧义不取第一条：取第一条会让 `abcabc` 静默落到 `abcabcabc` 那扇窗上，
    正是这条债要断掉的行为；调用方宁可拿到 0 报 ambiguity，也不要拿一个「大概是它」的句柄。
    为什么高档歧义不下探低档：档位越高越可信，高档已经存在「多扇都对得上」时，
    再用低档去挑一扇，等于把歧义洗成确定性。
    """
    raw = str(title_or_hwnd or "").strip()
    if not raw:
        return None, "none"
    if raw.isdigit():
        return int(raw), "hwnd"
    want = norm_window(raw)
    if not want:                       # 只有 `*` / 全空白：归一化后什么都不剩
        return None, "none"
    rows = []
    for x in (windows or []):
        hwnd, title = _row_hwnd_title(x)
        try:
            h = int(hwnd or 0)
        except Exception:
            h = 0
        if h:
            rows.append((h, str(title or "")))
    if not rows:
        return None, "none"

    ex = _uniq_hwnd(h for h, t in rows if t.strip() == raw)
    if len(ex) > 1:
        return None, "ambiguous"
    if ex:
        return ex[0], "exact"

    nm = _uniq_hwnd(h for h, t in rows if norm_window(t) == want)
    if len(nm) > 1:
        return None, "ambiguous"
    if nm:
        return nm[0], "norm"

    bd = _uniq_hwnd(h for h, t in rows if len(want) >= 3 and _bounded_in(want, norm_window(t)))
    if len(bd) > 1:
        return None, "ambiguous"
    if bd:
        return bd[0], "bounded"
    return None, "none"


# ==== 文件读写（原子替换）====

def _load():
    """读租约表 -> (dict, warn)。读不出/坏文件：回空表 + warn（调用方据此降级放行）。

    只清理严格过期的条目（expires_at <= now）。这里不做写入——读路径不该有副作用，
    过期条目的物理清理交给下一次 acquire/release 时的保存。
    """
    d = {"version": SCHEMA_VERSION, "denied_total": 0, "leases": {}, "_read_ok": True}
    warn = ""
    try:
        if not os.path.exists(LEASE_FILE):
            return d, ""
        raw = None
        for _i in range(8):                     # 别人 os.replace 换名的那一瞬，Windows 会拒掉这次 open
            try:
                with open(LEASE_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                break
            except (PermissionError, FileNotFoundError) as e:
                if _i >= 7:
                    raise
                last = e
                time.sleep(0.02)
                if not os.path.exists(LEASE_FILE):
                    return d, ""                # 换名中间态：文件暂时不在，等于空表
    except Exception as e:
        d["_read_ok"] = False
        return d, "租约文件读不出（%s），本轮按无租约继续" % str(e)[:120]
    if not isinstance(raw, dict) or not isinstance(raw.get("leases"), dict):
        d["_read_ok"] = False
        return d, "租约文件结构不认识（%s），本轮按无租约继续" % LEASE_FILE
    try:
        d["denied_total"] = int(raw.get("denied_total") or 0)
    except Exception:
        d["denied_total"] = 0
    if raw.get("version") not in (None, SCHEMA_VERSION):
        # 版本不认识也照读：字段名没变就先当成同构，只在 warn 里说一句
        warn = "租约文件 version=%r（本模块 %d），按同构读取" % (raw.get("version"), SCHEMA_VERSION)
    now = _now()
    for k, v in (raw.get("leases") or {}).items():
        if not isinstance(v, dict):
            continue
        try:
            if float(v.get("expires_at") or 0) > now:
                d["leases"][str(k)] = v
        except Exception:
            continue
    return d, warn


def _save(d):
    """原子落盘：写 <file>.tmp-<uuid4> 再 os.replace。返回 warn（空串=写成功）。

    tmp 名必须唯一：两个写者共用同一个 `.tmp` 时，A 写完 B 覆盖，A 的 os.replace 把 B 的半个文件
    搬成正式版（复审实测读到 `JSONDecodeError: Extra data`）。
    """
    tmp = ""
    try:
        os.makedirs(os.path.dirname(LEASE_FILE), exist_ok=True)
        tmp = "%s.tmp-%s" % (LEASE_FILE, uuid.uuid4().hex)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": SCHEMA_VERSION,
                       "denied_total": int(d.get("denied_total") or 0),
                       "leases": d.get("leases") or {}}, f, ensure_ascii=False, indent=1)
        # 读者（/metrics、GET /lease）正好开着文件时，Windows 的 os.replace 会 sharing violation。
        # 重试几十毫秒足够让读者读完——这不改语义，只是别把「有人正在读」当成「写失败」。
        last = None
        for _i in range(12):
            try:
                os.replace(tmp, LEASE_FILE)
                last = None
                break
            except PermissionError as e:             # noqa: PERF203
                last = e
                time.sleep(0.01)
        if last is not None:
            raise last
        return ""
    except Exception as e:
        if tmp:
            try:
                os.remove(tmp)
            except Exception:
                pass
        return "租约文件写不进（%s），本轮按无租约继续" % str(e)[:120]


def _bump_denied():
    """denied 计数 +1 并落盘。落盘失败只把计数留在内存——指标少一次，不影响动作判定。

    整表读改写，必须在 _guard() 里做（并发下裸 count+1 会丢更新，指标读数就不可信）。
    """
    with _guard() as _h:
        if _h.get("degraded"):
            # 无互斥时不写整表：为了一次计数把并发者刚拿到的租约抹掉，代价远大于少一次指标（fix-2 / C2）
            _MEM["on"] = True
            _MEM["denied_total"] = _MEM["denied_total"] + 1
            return
        d, warn = _load()
        n = int(d.get("denied_total") or 0) + 1
        d["denied_total"] = n
        if warn:
            _MEM["on"] = True
            _MEM["denied_total"] = _MEM["denied_total"] + 1
            return
        _save(d)


def _ttl(ttl_s):
    """ttl 归一到 5–3600 秒；给了非数字按默认。返回 (ttl, clamped)。"""
    try:
        v = float(ttl_s)
    except (TypeError, ValueError):
        return DEFAULT_TTL_S, False
    if v != v or v <= 0:                      # NaN / 0 / 负数
        return DEFAULT_TTL_S, False
    if v < MIN_TTL_S:
        return MIN_TTL_S, True
    if v > MAX_TTL_S:
        return MAX_TTL_S, True
    return v, False


# ==== 四个动作 ====

def acquire(owner, window, ttl_s=None, force=False, task="", pid=0):
    """抢窗口租约。

    成功：{"ok":True,"lease_id","window","expires_at","ttl_s","owner"[,"forced_from"][,"lease_warn"]}
    被占：{"ok":False,"reason":"lease_denied","holder","expires_at","lease_id"}(被占者那条)
    降级：{"ok":False,"reason":"lease_degraded","lease_warn":<原因>,"need_user":False}

    「读表 → 判断有没有人持有 → 写我持有」整段在 _guard() 里：进程内 RLock 挡本进程的并发线程，
    跨进程锁文件挡 序列/脊髓统/服务 三方同时写。没有这两道锁，两个并发调用会同时读到空表、
    双双拿到牌（review-1 C1）。

    fix-2（review-2 C2）：拿不到跨进程锁时**直接返回 lease_degraded，连读-改-写都不进**——
    无互斥下发牌就是「同窗多持 + 丢条目」的根因；不带 lease_id 的旧动作不受影响。
    """
    with _guard() as _h:
        if _h.get("degraded"):
            return _degraded_out(_degraded_warn(_h))
        return _acquire_locked(owner, window, ttl_s, force, task, pid)


def _acquire_locked(owner, window, ttl_s=None, force=False, task="", pid=0):
    owner = str(owner or "").strip()
    win = str(window or "").strip()
    if not owner or not win:
        return {"ok": False, "reason": "need_owner_window",
                "why": "acquire 需要 owner 与 window（窗口标识沿用脊髓的 --window 标题片段）"}
    ttl, clamped = _ttl(ttl_s)
    now = _now()
    d, warn = _load()
    if d.get("_read_ok") is False:
        # 读不出就不知道谁在持窗；拿空表照写会把别人刚拿到的租约整片抹掉 → 不发牌（fix-2 / C2）
        _MEM["on"] = True
        return _degraded_out(warn)
    forced_from = ""
    for lid, e in list((d.get("leases") or {}).items()):
        if not same_window(e.get("window"), win):
            continue
        try:
            live = float(e.get("expires_at") or 0) > now
        except Exception:
            live = False
        if not live:
            d["leases"].pop(lid, None)
            continue
        if str(e.get("owner")) == owner:
            # 同一 owner 再抢同一窗 = 续期，不换 lease_id（调用方手里那个继续有效）
            e["expires_at"] = now + ttl
            e["ttl_s"] = ttl
            e["acquired_at"] = now
            w2 = _save(d)
            if w2:
                _MEM["on"] = True
                return _degraded_out(w2)
            _MEM["leases"] = dict(d.get("leases") or {})
            out = {"ok": True, "lease_id": lid, "window": win, "owner": owner,
                   "expires_at": e["expires_at"], "ttl_s": ttl, "renewed": True}
            if warn:
                out["lease_warn"] = warn
            return out
        if not force:
            _bump_denied()
            # 2026-12-13：唯一构造器。retry_after_ms 由 锁回执.剩余毫秒 算（整秒向上取整），
            # 与归属表 / 服务 409 同一口径；reason 别名保留，老调用方按 lease_denied 分支照旧。
            return _锁.锁被占(
                owner, 准谁=e.get("owner"),
                等多久可再试=_锁.剩余毫秒(e.get("expires_at"), now),
                被占的东西=e.get("window"),
                reason="lease_denied", lease_id=lid, window=e.get("window"),
                expires_at=e.get("expires_at"), need_user=False,
                hint="叫持租的会话 release，或等租约到期（TTL 在 expires_at）")
        forced_from = lid
        d["leases"].pop(lid, None)
    lid = "lease-" + uuid.uuid4().hex[:12]
    ent = {"lease_id": lid, "owner": owner, "window": win, "window_norm": norm_window(win),
           "task": str(task or ""), "pid": int(pid or 0), "ttl_s": ttl,
           "acquired_at": now, "expires_at": now + ttl}
    d.setdefault("leases", {})[lid] = ent
    w2 = _save(d)
    if w2:
        # 没落盘就不算拿到：返回 lease_degraded，内存表也不记这条（否则同进程 check() 会认假牌）
        _MEM["on"] = True
        return _degraded_out(w2)
    _MEM["leases"] = dict(d.get("leases") or {})
    out = {"ok": True, "lease_id": lid, "window": win, "owner": owner,
           "expires_at": ent["expires_at"], "ttl_s": ttl}
    if clamped:
        out["ttl_clamped"] = True
    for w in (warn, w2):
        if w:
            out["lease_warn"] = w
            _MEM["on"] = True
            break
    if forced_from:
        out["forced_from"] = forced_from
    return out


def release(lease_id):
    """释放。lease_id 不存在也算 ok（幂等），但 released=false 说清楚。

    fix-2：降级时不写整表（同样会抹掉并发者刚拿到的租约）；返回 lease_degraded，租约按 TTL 自然过期。
    """
    with _guard() as _h:
        if _h.get("degraded"):
            return _degraded_out(_degraded_warn(_h))
        return _release_locked(lease_id)


def _release_locked(lease_id):
    lid = str(lease_id or "").strip()
    if not lid:
        return {"ok": False, "reason": "need_lease_id", "why": "release 需要 lease_id"}
    d, warn = _load()
    had = lid in (d.get("leases") or {})
    if had:
        d["leases"].pop(lid, None)
        w2 = _save(d)
        warn = warn or w2
    _MEM["leases"] = dict(d.get("leases") or {})
    out = {"ok": True, "released": bool(had), "lease_id": lid}
    if not had:
        out["why"] = "该 lease_id 不在租约表里（可能已过期或已释放）"
    if warn:
        out["lease_warn"] = warn
    return out


def renew(lease_id, ttl_s=None):
    """续期。过期/不存在 -> lease_denied（不复活已经到期的租约，避免「迟到的续期把窗口又锁住」）。

    fix-2：与 acquire 同口径——拿不到跨进程锁/读不出/写不进 → lease_degraded，不假装续上了。
    """
    with _guard() as _h:
        if _h.get("degraded"):
            return _degraded_out(_degraded_warn(_h))
        return _renew_locked(lease_id, ttl_s)


def _renew_locked(lease_id, ttl_s=None):
    lid = str(lease_id or "").strip()
    if not lid:
        return {"ok": False, "reason": "need_lease_id", "why": "renew 需要 lease_id"}
    ttl, clamped = _ttl(ttl_s)
    now = _now()
    d, warn = _load()
    e = (d.get("leases") or {}).get(lid)
    if not isinstance(e, dict) or float(e.get("expires_at") or 0) <= now:
        _bump_denied()
        # 没有 holder：拦住续期的不是「谁占着」，是这张牌本身没了。retryable=False——
        # 等下去不会自己变好，重新 acquire 才有牌。
        return _锁.锁被占(
            lid, reason="lease_denied", lease_id=lid, need_user=False,
            why="租约不存在或已过期（续期不复活过期租约，重新 acquire）",
            hint="重新 acquire 拿新 lease_id")
    e["expires_at"] = now + ttl
    e["ttl_s"] = ttl
    e["acquired_at"] = now
    w2 = _save(d)
    if w2:
        _MEM["on"] = True
        return _degraded_out(w2)
    out = {"ok": True, "lease_id": lid, "expires_at": e["expires_at"], "ttl_s": ttl}
    if clamped:
        out["ttl_clamped"] = True
    for w in (warn, w2):
        if w:
            out["lease_warn"] = w
            break
    return out


def listing():
    """GET /lease：只列未过期（_load 已经过滤）。"""
    d, warn = _load()
    rows = []
    for lid, e in (d.get("leases") or {}).items():
        rows.append({"lease_id": lid, "owner": e.get("owner"), "window": e.get("window"),
                     "expires_at": e.get("expires_at"), "ttl_s": e.get("ttl_s"),
                     "pid": e.get("pid"), "task": e.get("task"),
                     "remaining_s": round(max(0.0, float(e.get("expires_at") or 0) - _now()), 1)})
    rows.sort(key=lambda x: x.get("expires_at") or 0)
    out = {"ok": True, "leases": rows, "count": len(rows)}
    if warn:
        out["lease_warn"] = warn
    return out


def check(lease_id, window=None):
    """动作前的校验：存在、未过期、（给了 window 就）窗口一致。

    返回 (ok, info)。ok=True 时 info 带 lease_id/owner/remaining_s；ok=False 时 info 是
    可以直接塞进回执的拒绝体（reason/need_user/why/holder）。
    **不给 lease_id 时调用方不该走到这里**（那是旧行为，不校验）。
    """
    lid = str(lease_id or "").strip()
    if not lid:
        return True, {}
    now = _now()
    d, warn = _load()
    e = (d.get("leases") or {}).get(lid)
    if _MEM["on"] and not isinstance(e, dict):
        e = _MEM["leases"].get(lid)
    if not isinstance(e, dict):
        _bump_denied()
        # 2026-12-13：唯一构造器；无 holder（牌不存在，不是被谁占着），retryable=False。
        return False, _锁.锁被占(
            lid, reason="lease_denied", need_user=False, lease_id=lid,
            why="lease_id %s 不存在（可能已过期或已释放）" % lid[:24])
    try:
        live = float(e.get("expires_at") or 0) > now
    except Exception:
        live = False
    if not live:
        _bump_denied()
        return False, _锁.锁被占(
            lid, reason="lease_denied", need_user=False, lease_id=lid,
            expires_at=e.get("expires_at"),
            why="租约 %s 已过期" % lid[:24],
            hint="重新 acquire 拿新 lease_id")
    if window and not same_window(e.get("window"), window):
        _bump_denied()
        # 持有者是真的人（e.owner），但等多久都没用——手里这张牌不是这扇窗的。
        return False, _锁.锁被占(
            lid, 准谁=e.get("owner"), reason="lease_denied", need_user=False,
            lease_id=lid, window=e.get("window"),
            why="租约窗口是「%s」，本次动作目标是「%s」" % (e.get("window"), window),
            hint="对目标窗口重新 acquire")
    info = {"lease_id": lid, "owner": e.get("owner"), "window": e.get("window"),
            "remaining_s": round(max(0.0, float(e.get("expires_at") or 0) - now), 1)}
    if warn:
        info["lease_warn"] = warn
    return True, info


def metrics_state():
    """/metrics 用：{active, denied_total, warn}。读不出文件就 0/0 + warn，不猜。"""
    d, warn = _load()
    return {"active": len(d.get("leases") or {}),
            "denied_total": int(d.get("denied_total") or 0),
            "warn": warn}
