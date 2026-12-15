# -*- coding: utf-8 -*-
"""锁 —— 文件锁与进程判活的**唯一实现**（2026-12-13，节点 act-four-lock-and-pid-impls）。

来由：`工具\\界面反射\\` 里原本有四套 O_CREAT|O_EXCL 文件锁、四份 `_pid_alive`，陈旧判据各不相同：
  · 任务.py       运行\\任务\\.lock        只看 pid 判活，没有锁龄
  · 任务.py       .index.lock             只看锁龄 >10s，从不看 pid
  · 任务簿.py     steps.jsonl.lock        死 pid 立刻清；活 pid 还要锁龄 >120s
  · 租约.py       <lease>.lock            死 pid 清；活 pid 锁龄 >15s；删锁要过 `<lock>.steal` 单赢家

本次只统一**实现**，不统一**语义**：四套的阈值、Windows EACCES 处理、强取条件一个字没改，
全部从各自模块的常量经参数传进来（见 `acquire()` 的形参表）。所以本模块**不许**出现 4/10/15/120
这类阈值常量——那些属于调用方的口径。

叶子模块：只依赖 os / time / ctypes，不 import 任何业务模块（`工具\\同步开源.py` 的 MODULES
里有它，`import 锁` 必须能独立跑起来）。

用法（老调用方都不用改）：
    任务.acquire_run_lock / 任务._index_guard / 任务簿._Lock / 租约._file_lock_acquire
都已改成调这里；外部直接用：

    with 锁.acquire(p, timeout_s=12.0, stale_s=4.0, stale_live_pid_s=15.0) as h:
        ...临界区...
    # 或手动：h = 锁.acquire(p, ...); if h: ...; h.release()

判活：
    锁.pid_alive(pid)                  # 活=True / 死=False；问不出来时按 on_error 定
    锁.holder(path)                    # {"pid","token","raw","age_s","alive"}，只读不改
    锁.is_stale(path, stale_s=..., stale_live_pid_s=...) -> (bool, why)
    锁.steal(path, token, ...)         # 只经 <path>.steal 单赢家删陈旧锁

本仓「锁」的全景（2026-12-14，core-lock-four-implementations；先看这张表再动手，别再加第五套）：
  锁.py             O_CREAT|O_EXCL + pid 判活 + .steal 单赢家 —— **互斥锁**的唯一实现
                    （任务 run/index、任务簿 steps、租约 lease、任务 scratch 都走这里）
  落盘.py lock_file  msvcrt 区域锁（LK_LOCK 阻塞 / LK_NBLCK 轮询）—— **追加写账本**用：
                    靠系统在进程死时自动解锁，不偷死锁、不需要 pid；语义不同，别并进本模块
  反射服务.py         threading.Lock/RLock（_TASK_LOCK/_EVS_LOCK/_VISION_LOCK）—— 同进程线程互斥，
                    与文件锁不在同一层
  序列.py save()     O_CREAT|O_EXCL 只拿来「独占占一个 PNG 文件名」防同毫秒覆盖，**不是锁**
"""
import ctypes
import os
import time

__all__ = ["pid_alive", "acquire", "release", "holder", "steal", "is_stale", "持有"]

_K32 = [None]
_SWEEP_TS = {}          # 目录 → 上次清孤儿 .stale.* 的时刻（节流用）


def _kernel32():
    """kernel32 句柄（延迟取，non-Windows 上不碰）。use_last_error 才能读到 ERROR_ACCESS_DENIED。"""
    if _K32[0] is None:
        _K32[0] = ctypes.WinDLL("kernel32", use_last_error=True)
    return _K32[0]


# ───────────────────────────── 判活 ─────────────────────────────

def pid_alive(pid, on_error=True):
    """进程还活着吗。

    与四份旧实现的对应：
      · 任务.py / 任务簿.py 的 `_pid_alive` 调 `pid_alive(pid, on_error=False)`：
        OpenProcess 失败就是「不在」，问不出来也当「不在」。
      · 租约.py 的旧实现调默认值 `on_error=True`：拿不到句柄但是 ACCESS_DENIED(5) → 算活；
        抛异常也按活（保守，宁可等也不抢别人的锁）。
    共同点（四份都一样，也是它们能合并的原因）：pid<=0 → 死；pid==本进程 → 活；
    Windows 走 OpenProcess(0x1000) + GetExitCodeProcess==STILL_ACTIVE(259)。
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        except Exception:
            return bool(on_error)
    try:
        k = _kernel32()
        h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            if on_error and ctypes.get_last_error() == 5:   # ERROR_ACCESS_DENIED：有人在挡，判活
                return True
            return False
        try:
            code = ctypes.c_ulong(0)
            if not k.GetExitCodeProcess(h, ctypes.byref(code)):
                return bool(on_error)
            return code.value == 259               # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    except Exception:
        return bool(on_error)


# ───────────────────────────── 读锁文件 ─────────────────────────────

def _read(path, limit=200):
    """读锁文件的前 limit 字节（去空白）。读不到 → None。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(limit).strip()
    except Exception:
        return None


def _num_after(s, key):
    """从 `{"pid": 123` / `pid=123` / `pid 123` 里抠出 int。抠不到 → 0。"""
    i = s.find(key)
    if i < 0:
        return 0
    j = i + len(key)
    n = len(s)
    while j < n and s[j] in " \t\r\n\"'=:":
        j += 1
    k = j
    while k < n and s[k].isdigit():
        k += 1
    try:
        return int(s[j:k]) if k > j else 0
    except ValueError:
        return 0


def _str_after(s, key):
    """抠 `"token": "abc"` / `token=abc` 里的值。抠不到 → ""。"""
    i = s.find(key)
    if i < 0:
        return ""
    j = i + len(key)
    n = len(s)
    while j < n and s[j] in " \t\r\n\"'=:":
        j += 1
    k = j
    while k < n and s[k] not in "\"',} \t\r\n":
        k += 1
    return s[j:k]


def _owner_fields(raw):
    """锁文件正文 → (pid, token)。任务簿的 `pid=N ts=…`、租约的 JSON、纯数字 pid 都认。"""
    s = raw or ""
    pid = _num_after(s, "pid")
    if not pid:
        t = s.strip()
        if t.isdigit():
            pid = int(t)
    return pid, _str_after(s, "token")


def _age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except Exception:
        return None


def holder(path):
    """锁现在在谁手上（只读）。age_s 读不出 → None；alive 无 pid → None。"""
    raw = _read(path)
    pid, token = _owner_fields(raw or "")
    return {"path": path, "pid": pid, "token": token, "raw": raw or "",
            "age_s": _age(path), "alive": (pid_alive(pid) if pid else None)}


# ───────────────────────────── 陈旧判定 ─────────────────────────────

def is_stale(path, **kw):
    """这把锁该不该被接管 → (bool, why)。读一次现场，交给 _judge。"""
    age = _age(path)
    raw = _read(path)
    if raw is None and age is None:
        return True, "锁文件读不到（刚被别处删掉）"
    return _judge(raw, age, **kw)


def _judge(raw, age, *, stale_s=None, stale_live_pid_s=None, check_pid=True,
           self_pid_stale=False, assume_stale_without_age=True, on_error=True):
    """陈旧判定本体：吃「正文 + 锁龄」，不吃路径。

    为什么单独抽出来：`steal()` 用原子改名把锁改名到 `.stale.<token>` 之后，
    要复查的对象已经是**改名到手的那一份**（路径变了、正文和 mtime 不变），
    这时只能拿 raw+age 判，不能再按路径读一次（那一份已经不在了）。

    参数就是四套差异的全部，按各自口径传（默认值＝保守那套）：
      check_pid=False           从不看 pid，只看锁龄（任务.py 的 .index.lock：>10s）
      stale_s=None              不按锁龄强取（任务.py 的运行锁：只看 pid 死活）
      stale_live_pid_s          活 pid 也给一个上限（租约 15s / 任务簿 120s）；
                                给 None ＝「活 pid 永不强取」
      self_pid_stale            锁主是本进程也算残留（租约：临界区靠 RLock，能走到这里
                                说明上一把没释放；任务簿/任务 不这么看）
      assume_stale_without_age  pid 读不出时算不算陈旧。任务.py 的 `lock_owner()` 对 pid 读不出
                                回 0（falsy）→ 会清锁，所以它是 True；
                                任务簿必须 False（读不出就按锁龄判，不许一读不出就抢）
    判定顺序与 租约.py:135 `_lock_is_stale` 一致（它是四套里最完整的那份）：
      pid 读不出 → 看锁龄；本进程 → 残留；pid 死了 → 陈旧；活着 → 看 stale_live_pid_s。
    """
    pid, _tok = _owner_fields(raw or "")

    if not check_pid:
        if stale_s is None:
            return False, "这套锁不看 pid，也没给锁龄阈值"
        if age is None:
            return False, "锁龄读不出，不抢"
        if age > stale_s:
            return True, "锁龄 %.1fs > %.0fs" % (age, stale_s)
        return False, "锁龄 %.1fs 未超 %.0fs" % (age, stale_s)

    if not pid:
        if age is None:
            return bool(assume_stale_without_age), "锁主 pid 与锁龄都读不出"
        if stale_s is None:
            return bool(assume_stale_without_age), "锁主 pid 读不出（锁龄 %.0fs，这套锁不看）" % age
        if age > stale_s:
            return True, "锁主 pid 读不出、锁龄 %.0fs > %.0fs" % (age, stale_s)
        return False, "锁主 pid 读不出、锁龄 %.0fs 未超 %.0fs" % (age, stale_s)

    if self_pid_stale and pid == os.getpid():
        return True, "锁主是本进程 pid=%d（上一把没释放）" % pid
    if not pid_alive(pid, on_error=on_error):
        return True, "持有者 pid=%d 已不在" % pid
    if stale_live_pid_s is None:
        return False, "持有者 pid=%d 还活着（这套锁不看锁龄）" % pid
    if age is None:
        return False, "pid=%d 活着、锁龄读不出，不抢" % pid
    if age > stale_live_pid_s:
        return True, "pid=%d 活着但锁龄 %.0fs > %.0fs，按陈旧强取" % (pid, age, stale_live_pid_s)
    return False, "pid=%d 活着、锁龄 %.0fs 未超 %.0fs" % (pid, age, stale_live_pid_s)


# ───────────────────────────── 单赢家接管 ─────────────────────────────

def _sweep_stale(path, max_age_s=60.0, every_s=30.0):
    """清掉接管失败留下的孤儿 `<path>.stale.*`（龄 > 60s），免得在 运行\\ 里堆垃圾。

    按目录节流（30s 一次），只在赢家收尾时调，平时不扫盘。
    """
    d = os.path.dirname(path) or "."
    now = time.time()
    if now - _SWEEP_TS.get(d, 0.0) < every_s:
        return
    _SWEEP_TS[d] = now
    base = os.path.basename(path) + ".stale."
    try:
        for fn in os.listdir(d):
            if not fn.startswith(base):
                continue
            p = os.path.join(d, fn)
            try:
                if now - os.path.getmtime(p) > max_age_s:
                    os.remove(p)
            except OSError:
                pass
    except OSError:
        pass


def _take_guard(sp, token, guard_stale=4.0):
    """拿 `<path>.steal` 守卫。True=拿到 / None=别人正在接管（提前退出）/ False=没拿到但照抢。

    **守卫只是优化，不再承担正确性**（2026-12-13 定）：谁赢由 `steal()` 里那次原子改名决定。
    `False` 这一档就是「守卫在，但龄 > guard_stale —— 上个接管者可能死在半路」：
    这时**不删别人的守卫**（旧写法正是这么删的，那是 W1/W2 双持的入口），
    而是直接空手去抢改名权；改名本身保证只有一个赢家，所以既不会双持，也不会被一具
    守卫尸体永久堵死。
    """
    try:
        fd = os.open(sp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(sp) > guard_stale:
                return False                       # 守卫疑是尸体：不删它，空手抢
        except Exception:
            pass
        return None
    except Exception:
        return False
    try:
        try:
            os.write(fd, str(token or "").encode("ascii", "ignore"))
        except Exception:
            pass
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
    return True


def _drop_guard(sp, token):
    """只删自己的守卫（正文 token 对得上才删），不碰别人的。"""
    try:
        raw = _read(sp) or ""
    except Exception:
        raw = ""
    if token and token not in raw:
        return
    try:
        os.remove(sp)
    except Exception:
        pass


def _lock_ident(path):
    """锁文件身份快照（stat 签名 + 正文前 200 字）：确认「还是同一把锁」。读不到 → None。"""
    try:
        st = os.stat(path)
        raw = _read(path)
    except OSError:
        return None
    if raw is None:
        return None
    return (getattr(st, "st_dev", 0), getattr(st, "st_ino", 0),
            getattr(st, "st_mtime_ns", 0), getattr(st, "st_size", 0), raw)


def steal(path, token="", **stale_kw):
    """接管一把陈旧锁：**原子改名**，改成功的那一个才算赢。

    为什么从「删锁」改成「改名」（2026-12-13，W1/W2 真洞，30 轮复现 10 次双持）：
      旧写法是「拿 `<path>.steal` 守卫 → 判陈旧 → os.remove(path)」。守卫自己会过期
      （龄 > guard_stale 就被后来者删掉自接管），于是两个接管者同时进临界区：
      后者的 os.remove 删掉的是**前者刚建好的锁**，两边都认为自己持有。
      改名是同路径上的原子操作：两个 rename 只有一个能成功，另一个必 FileNotFoundError。
      所以「谁赢了改名」＝「谁赢了接管」，守卫即使被人删掉也破坏不了互斥。
    赢家还会复查**改名到手的那一份**：万一判陈旧之后锁被换成了活锁，就还回去（尽力）。
    """
    mine = token or _new_token()
    sp = path + ".steal"
    guard_stale = stale_kw.get("stale_s")
    if guard_stale is None:
        guard_stale = 4.0                     # 只是「守卫是否疑为尸体」的容忍度，不决定谁赢
    guard = _take_guard(sp, mine, float(guard_stale))
    if guard is None:                     # 别人正在接管 → 提前退出（优化，不是判据）
        return False
    dst = path + ".stale." + mine
    try:
        # Windows 上另一进程正在读锁文件时 rename 可能抛 PermissionError
        # （ERROR_ACCESS_DENIED / ERROR_SHARING_VIOLATION）。短暂退让重试几次，
        # 否则两个接管者可能一个守卫被挡、一个改名被挡，最后谁都没拿到（全 busy）。
        # 仍是谁的 rename 成功谁赢，原子性不变。
        renamed = False
        last = None
        ident = _lock_ident(path)         # 首次 rename 前拍下身份，重试前核对还是同一把
        for _i in range(5):
            if _i:
                # 重试前复核：首次 rename 被挡期间锁若被换成新活锁，放弃接管。
                # 把活锁 rename 走再「尽力还回」不是原子的，会重演双持（P0）。
                if _lock_ident(path) != ident:
                    return False
                try:
                    still, _why_try = is_stale(path, **stale_kw)
                except Exception:
                    still = False
                if not still:
                    return False
            try:
                os.rename(path, dst)
                renamed = True
                break
            except FileNotFoundError:
                return False              # 已经被别人改名拿走，或已被释放
            except OSError as _e:
                last = _e
                if isinstance(_e, PermissionError) or getattr(_e, "winerror", None) in (5, 32, 33):
                    time.sleep(0.004)
                    continue
                return False
        if not renamed:
            return False
        raw = _read(dst)
        age = _age(dst)                   # rename 保留 mtime，锁龄与判陈旧时同一口径
        try:
            st, _why = _judge(raw if raw is not None else "", age, **stale_kw)
        except Exception:
            st = False
        if not st:                        # 改到手的是活锁 → 还回去，不接管
            if not os.path.exists(path):
                try:
                    os.rename(dst, path)
                except OSError:
                    pass
            return False
        try:
            os.remove(dst)                # 赢家删掉自己改名得到的文件
        except OSError:
            pass
        _sweep_stale(path)                # 顺手清孤儿（30s 节流）
        return True
    finally:
        if guard:
            _drop_guard(sp, mine)


# ───────────────────────────── 持有对象 ─────────────────────────────

class 持有(object):
    """一次持锁。bool(h) == h.acquired；用完 h.release()（或 with）。"""

    def __init__(self, path, token):
        self.path = path
        self.token = token
        self.pid = 0
        self.acquired = False
        self.stale_taken = False       # 这次是强取来的
        self.stale_why = ""            # 强取的依据（人话）
        self.why = ""                  # ok / stale_taken / busy / attempts / timeout / error
        self.error = None              # 建锁时抛的非 FileExistsError 异常
        self.tries = 0
        self.holder = {}               # 忙的时候那把锁的现场快照（holder(path)）
        self.release_retries = 1
        self.release_pid_only = False

    def __bool__(self):
        return self.acquired

    __nonzero__ = __bool__

    def __enter__(self):
        if not self.acquired:
            raise OSError("没拿到锁：%s（%s）" % (self.path, self.why or "busy"))
        return self

    def __exit__(self, *exc):
        self.release()
        return False

    def release(self):
        """只放自己那把（token/pid 对不上就不删）。返回是否确认放掉。"""
        if not self.acquired:
            return False
        ok = release(self.path, self.token, pid_only=self.release_pid_only,
                     retries=self.release_retries)
        self.acquired = False
        return ok

    def __repr__(self):
        return "<持有 %s pid=%d %s%s>" % (
            self.path, self.pid, self.why or "?",
            (" / " + self.stale_why) if self.stale_why else "")


# ───────────────────────────── 抢锁 ─────────────────────────────

def acquire(path, *, timeout_s=None, stale_s=None, stale_live_pid_s=None,
            on_stale=None, content=None, steal_guard=True,
            stale_probe_s=None, stale_max_probes=None, poll_s=0.005,
            attempts=None, retry_on_busy=True, mode=None, eacces="fail",
            check_pid=True,
            self_pid_stale=False, assume_stale_without_age=True,
            on_error=True, token=None, release_retries=1, release_pid_only=False):
    """抢一把 O_CREAT|O_EXCL 文件锁 → 持有（bool 真值＝抢到了）。

    参数按「哪套锁」挑，别顺手归一（四套阈值是业务口径，不是实现细节）：

    | 调用方                    | timeout | attempts | stale_s | stale_live_pid_s | 其它 |
    |--------------------------|---------|----------|---------|------------------|------|
    | 任务.acquire_run_lock     | None    | 2        | None    | None             | assume_stale_without_age=True, poll_s=0, eacces="fail", retry_on_busy=False |
    | 任务._index_guard         | 5.0     | None     | 10.0    | None             | check_pid=False, poll_s=0.02 |
    | 任务簿._Lock              | None    | 2        | 120.0   | 120.0            | stale_max_probes=1, assume_stale_without_age=False, eacces="raise", retry_on_busy=False |
    | 租约._file_lock_acquire   | 12.0    | None     | 4.0     | 15.0             | steal_guard=True, stale_probe_s=0.05, self_pid_stale=True, eacces="retry" |

    各参含义：
      timeout_s          等多久（None＝只试 attempts 次，不等）
      attempts           建锁最多试几次（None＝配 timeout_s 一直等）
      retry_on_busy      False＝「锁被活人拿着」当场返回（任务/任务簿的老口径：只有清掉
                         陈旧锁之后才许再开一次）；True＝继续按 timeout/attempts 磨
      stale_s            锁龄超过它＝陈旧（None＝不看锁龄）
      stale_live_pid_s   pid 活着也给个上限（None＝活 pid 永不强取）
      on_stale           强取时的回调 on_stale(why, holder_snapshot)，异常吞掉
      content            锁文件正文（各套格式不同，由调用方给；None＝JSON pid/token/at）
      steal_guard        兼容旧调用方保留；现在陈旧锁一律走 steal() 原子改名（唯一路径），
                         不再有直接 os.remove 的分支
      stale_probe_s      判陈旧最多每 N 秒一次（租约 0.05；None＝每次都判）
      stale_max_probes   判陈旧最多判几次（任务簿 1；None＝不限）
      poll_s             没抢到时歇多久（0＝不歇，只走 attempts）
      mode               os.open 的权限位（None＝os.open 默认）
      eacces             PermissionError 怎么办：retry=当忙继续 / fail=当错误返回 /
                         raise=往上抛（任务簿不许把 EACCES 咽掉）
      on_error           见 pid_alive
    """
    h = 持有(path, token or _new_token())
    h.release_retries = int(release_retries or 1)
    h.release_pid_only = bool(release_pid_only)

    d = os.path.dirname(path)
    if d:
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass

    if content is None:
        content = json_like_default(h.token)
    body = content.encode("utf-8")

    stale_kw = dict(stale_s=stale_s, stale_live_pid_s=stale_live_pid_s,
                    check_pid=check_pid, self_pid_stale=self_pid_stale,
                    assume_stale_without_age=assume_stale_without_age,
                    on_error=on_error)

    t0 = time.time()
    nxt_check = 0.0
    probes = 0
    while True:
        if attempts is not None and h.tries >= attempts:
            h.why = "attempts"
            return h
        if timeout_s is not None and (time.time() - t0) > float(timeout_s):
            h.why = "timeout"
            return h
        try:
            if mode is None:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            else:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
            h.tries += 1
            try:
                os.write(fd, body)
            finally:
                os.close(fd)
            h.acquired = True
            h.pid = os.getpid()
            h.why = "ok"
            return h
        except FileExistsError:
            h.tries += 1
            snap = holder(path)
            h.holder = snap
            now = time.time()
            judge = True
            if stale_probe_s is not None and now < nxt_check:
                judge = False
            if stale_max_probes is not None and probes >= stale_max_probes:
                judge = False
            if judge:
                nxt_check = now + float(stale_probe_s or 0.0)
                probes += 1
                try:
                    st, why = is_stale(path, **stale_kw)
                except Exception:
                    st, why = False, ""
                if st:
                    # 陈旧锁只走 steal()：原子 rename，赢改名的那一个才算接管。
                    # 原先的 os.remove 分支会和守卫过期赛跑，两个接管者都以为自己持锁。
                    got = steal(path, h.token, **stale_kw)
                    if got:
                        h.stale_taken = True
                        h.stale_why = why
                        h.why = "stale_taken"
                        if on_stale is not None:
                            try:
                                on_stale(why, snap)
                            except Exception:
                                pass
                        continue
            h.why = "busy"
            if not retry_on_busy:
                return h
        except PermissionError as e:
            # Windows：另一进程正在建/删这把锁的那一瞬，O_EXCL 抛的是 EACCES 而不是 EEXIST
            h.tries += 1
            if eacces == "raise":
                raise
            if eacces != "retry":
                h.why = "error"
                h.error = e
                return h
            h.why = "busy"
        except Exception as e:
            h.tries += 1
            if eacces == "raise":
                raise
            h.why = "error"
            h.error = e
            return h
        if poll_s:
            time.sleep(float(poll_s))


def _new_token():
    """随机 token（不引 random/uuid：uuid4 只需 os.urandom 的十六进制，够用）。"""
    try:
        return os.urandom(16).hex()
    except Exception:
        return "%d-%d" % (os.getpid(), int(time.time() * 1000))


def json_like_default(token):
    """默认正文：与 租约.py 的锁文件同形（pid/token/at）。"""
    return '{"pid": %d, "token": "%s", "at": %.3f}' % (os.getpid(), token, round(time.time(), 3))


# ───────────────────────────── 放锁 ─────────────────────────────

def release(path, token="", *, pid_only=False, retries=1, retry_sleep_s=0.01):
    """删自己那把锁，返回是否确认放掉。

    token     锁文件里的 token 与它不一致 → 不删（别人接管过了，租约.py:246 的口径）
    pid_only  True＝只比 pid 是不是本进程（任务.py:616 的口径）
    retries   删不掉时重试几次。**这个数字本身就是口径**：租约 6 次 ×10ms（Windows 上
              等待方每 50ms 读一次锁文件，那一瞬 os.remove 会报 WinError 32）；
              任务 / 任务簿 / index 保持 1 次（删不掉就留着，下一轮按陈旧清）。
    """
    raw = _read(path)
    if raw is None and not os.path.exists(path):
        return True
    if pid_only:
        pid, _tok = _owner_fields(raw or "")
        if pid and pid != os.getpid():
            return False
    elif token:
        _pid, tok = _owner_fields(raw or "")
        if tok and tok != token:
            return False
    n = max(1, int(retries or 1))
    for i in range(n):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if i + 1 < n:
                time.sleep(float(retry_sleep_s))
    return False
