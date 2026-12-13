# 生成物，勿手改；源=工具/界面反射/落盘.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
r"""落盘.py —— jsonl 追加写与 seq 续接的唯一实现。

背景（2026-12-12，节点 events-two-seq-jsonl-writers）：两份序列化写者各写一套 ——

  事件流.py   `_put` / `_tail_last_seq` / `_spill`  反读 1MB、每行 fsync、sidecar `.lock` 跨进程串行
  窗口事件.py `_record` / `_resume_seq`             反读 8KB、不 fsync、8MB 自轮转（保留 2 份）

2026-12-13（issue events-two-seq-jsonl-writers / P1，decision=autofix）：**两处已经都调本模块**——
`append_jsonl`（写）/ `next_seq` + `tail_seq`（续号）/ `lock_file`（锁）/ `rotate`（轮转）/
`jsonl_line`（序列化）/ `append_bytes`（攒批落盘）。两个模块里不再各留一份规则；
剩下的 override 只有三处，全部由调用方实参表达：

                    | 谁 fsync | 轮转        | 反读窗口 | 坏行判据        | 锁
  事件流.py         | 每行 fsync | 不轮转      | 1MB      | seq_bad/mut 跳过 | .lock + LK_LOCK，抢不到照写
  窗口事件.py       | 不 fsync   | 8MB，保留 2 份 | 8KB    | 不跳（没有坏行概念）| 无（单 writer 线程）

两边的差异都是业务口径，统一时用实参表达（谁 fsync、谁轮转、反读多大尾巴）；
落盘语义由本模块保证，改这里之前先想清楚它同时服务两个数据文件：

- 同一 path 并发追加不丢行、不撕行（跨进程 msvcrt 字节锁，按线程可重入）
- seq 单调不重复（锁内续号；文件变短/被轮转就重算）
- 轮转后 seq 仍接上（盘上文件空了就看 .1 的尾巴）
- 坏行（带 seq_bad / mut 标记）不参与取 max —— 那是变异档自己写下的样本，不是真动作

不要在这里做业务判断：调用方拿到的 seq 是它自己那一行的号，含义归调用方。

2026-12-13（sense-worker-private-io P1）：**单文件**持久化也收在这里——
`read_json`（读档位/增长状态）、`write_json_atomic`（tmp → os.replace，写一半崩掉不动原文件）、
`append_line`（日志追加）。视觉进程.py 原来自己 open() 读档位、open(tmp,"w")+os.replace 写增长状态、
open(a) 追加日志，三处都是「同一个动作的第二种写法」。既有函数与 jsonl 语义一行未动（只做加法）。
"""
import json
import os
import threading
import time

# 抢锁最多等多久（秒）：到点还没拿到就放弃这一行（返回 seq=None），默认绝不无锁落盘。
_LOCK_WAIT = 60.0
# seq 捷径缓存：**按路径分条**（2026-12-13 seq 收口）。只在「真持有 .lock」的临界区里读写。
# 原来只存一条 {path,seq,size}，两个数据文件（事件流 / 窗口事件）交替写时会互相顶掉——
# 语义不错但每次都白反读一次；分条后各自命中，行为不变。
_CACHE = {}
# 每线程一把：depth 记账 + 抢到的锁句柄（同线程重入，嵌套写共用一道锁）。
_TLS = threading.local()
DEFAULT_SKIP_KINDS = ("seq_bad", "mut")


def _st():
    st = getattr(_TLS, "st", None)
    if st is None:
        st = {"depth": 0, "f": None}
        _TLS.st = st
    return st


def lock_file(path, timeout=_LOCK_WAIT, blocking=False):
    """抢单文件锁（同**线程**可重入）。返回 True=拿到，False=没拿到。

    拿到锁才许写：没锁却落盘，两个写者就会拿到同一个 seq。

    blocking=False（默认）  非阻塞 + 自己按 timeout 轮询（0.002s 一让），到点返回 False。
    blocking=True           用 msvcrt.LK_LOCK：系统自己重试（约 10 次 × 1s）后抛 OSError，
                            我们不另设上限。事件流.py 原来的 _lock_file 就是这个语义
                            （写账本宁可多等，也不肯把一行挤到别人前面）。
    """
    st = _st()
    if st["depth"] > 0:
        st["depth"] += 1
        return True
    try:
        import msvcrt
    except Exception:
        return False
    try:
        f = open(path, "a+b")
    except Exception:
        return False
    if blocking:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        except Exception:
            try:
                f.close()
            except Exception:
                pass
            return False
        st["depth"] = 1
        st["f"] = f
        return True
    deadline = time.monotonic() + timeout
    while True:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            # 别人正持有：让出 CPU 再来，不要睡 1 秒（一行 fsync 只要毫秒级）
            if time.monotonic() >= deadline:
                try:
                    f.close()
                except Exception:
                    pass
                return False
            time.sleep(0.002)
            continue
        except Exception:
            try:
                f.close()
            except Exception:
                pass
            return False
        st["depth"] = 1
        st["f"] = f
        return True


def unlock_file():
    st = _st()
    if st["depth"] <= 0:
        return
    st["depth"] -= 1
    if st["depth"] > 0:
        return
    f = st["f"]
    st["f"] = None
    if f is None:
        return
    try:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except Exception:
        pass
    try:
        f.close()
    except Exception:
        pass


def size_of(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _num(v):
    try:
        if isinstance(v, bool):
            return None
        return int(v)
    except (TypeError, ValueError):
        return None


def tail_seq(f, size, tail_bytes=1048576, skip_kinds=DEFAULT_SKIP_KINDS):
    """从文件对象末尾反读，找最后一条能解析、带 int seq、且不是坏行的行。

    不假设「最后一行一定是好的」：写一半被杀会留半行，跳过继续往前找。
    """
    if size <= 0:
        return 0
    try:
        f.seek(max(0, size - int(tail_bytes)))
        tail = f.read()
    except Exception:
        return 0
    for raw in reversed(tail.split(b"\n")):
        s = raw.strip()
        if not s:
            continue
        try:
            d = json.loads(s.decode("utf-8", "replace"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        if any(d.get(k) for k in (skip_kinds or ())):
            continue
        v = _num(d.get("seq"))
        if v is not None:
            return v
    return 0


def next_seq(path, tail_bytes=65536, skip_kinds=DEFAULT_SKIP_KINDS, rotated=True):
    """盘上最后一条真实 seq（没有就是 0）。

    rotated=True 时：主文件空了/不存在就去看轮转出来的 .1 —— 轮转刚发生那一刻，
    主文件是空的，只读主文件会让 seq 从 1 重来（那正是窗口事件.py 原来要 max 两份的原因）。
    """
    n = 0
    size = size_of(path)
    if size > 0:
        try:
            with open(path, "rb") as rf:
                n = tail_seq(rf, size, tail_bytes, skip_kinds)
        except Exception:
            n = 0
    if (n or 0) <= 0 and rotated:
        n = next_seq(path + ".1", tail_bytes, skip_kinds, rotated=False)
    return int(n or 0)


def rotate(path, keep=2):
    """path → path.1 → path.2 …，最多保留 keep 份历史（keep=2 就是 .1/.2 各一份）。"""
    if keep < 1:
        return False
    ok = True
    try:
        top = "%s.%d" % (path, keep)
        if os.path.exists(top):
            os.unlink(top)
    except Exception:
        ok = False
    for i in range(keep - 1, 0, -1):
        s, d = "%s.%d" % (path, i), "%s.%d" % (path, i + 1)
        try:
            if os.path.exists(s):
                os.replace(s, d)
        except Exception:
            ok = False
    try:
        if os.path.exists(path):
            os.replace(path, path + ".1")
    except Exception:
        ok = False
    return ok


def open_append(path):
    """追加写句柄（无缓冲）；开不出来返回 None。"""
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    try:
        return open(path, "ab", buffering=0)
    except Exception:
        return None


def _write_bytes(path, data, fsync=False, handle=None):
    """追加写一段字节。handle 是加速用的常开句柄，不给就每次开/关（和旧 _spill 一样）。"""
    f = handle
    if f is not None and not getattr(f, "closed", False):
        try:
            f.write(data)
            if fsync:
                try:
                    f.flush()
                    os.fsync(f.fileno())
                except Exception:
                    pass
            return True
        except Exception:
            return False
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o644)
    except Exception:
        return False
    try:
        os.write(fd, data)
        if fsync:
            try:
                os.fsync(fd)
            except Exception:
                pass
    except Exception:
        return False
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
    return True


def _cache_of(path):
    """取这一条路径的 seq 捷径格（只在持锁临界区里读写）。"""
    c = _CACHE.get(path)
    if c is None:
        c = {"seq": 0, "size": -1}
        _CACHE[path] = c
    return c


def _next_seq_locked(path, tail_bytes, skip_kinds):
    """锁内续号：缓存命中就不反读；文件变短/被轮转就重算（并走 .1 兜底）。"""
    size0 = size_of(path)
    c = _cache_of(path)
    if c.get("size") != size0 or size0 <= 0:
        last = 0
        if size0 > 0:
            try:
                with open(path, "rb") as rf:
                    last = tail_seq(rf, size0, tail_bytes, skip_kinds)
            except Exception:
                last = 0
        if (last or 0) <= 0:
            last = next_seq(path, tail_bytes, skip_kinds)   # 轮转后主文件空 → 接 .1
        c["seq"] = max(int(last or 0), int(c.get("seq") or 0))
        c["size"] = size0
    return int(c.get("seq") or 0)


def jsonl_line(rec):
    """一条 jsonl 记录的字节形式（含末尾换行）。

    序列化口径只放这一处：事件流.py 正常写、以及 noflush 档攒进 _BUF 的，都是这一份字节，
    保证「屏上看到的行」和「盘上的行」逐字节相同（_done 里那份给命名管道投递的就是它）。
    """
    return (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")


def append_jsonl(path, rec, fsync=True, rotate_bytes=None, seq=None,
                 tail_bytes=65536, skip_kinds=DEFAULT_SKIP_KINDS,
                 lock=True, write=True, handle=None, keep=2,
                 lock_block=False, lock_giveup="skip"):
    """追加一条 jsonl 记录，返回 {"seq", "bytes", "rotated", "handle", "line", "locked"}。

    这条函数是两个写者唯一的落盘实现（事件流.py / 窗口事件.py）。**差异用实参表达，
    不要在这里选边**：

    seq=None        按盘上最后一条真实 seq +1（跳过 skip_kinds 标记的坏行）
    seq=<int>       用调用方给的号（窗口事件.py 的 STATE["total"] 自己续号）
    fsync           写后 fdatasync 到盘。**默认 True**：账本必须 fsync，不 fsync 的账本是错的，
                    不是一个选项（2026-12-13 债 events-two-seq-jsonl-writers）。明确可丢的流水
                    （窗口事件.py：8MB 轮转、丢了尾巴不影响判据）必须显式传 False 并在调用处
                    写清理由——这样「忘传」的默认落在安全侧。
    rotate_bytes    写这一行会超就先把 path 轮转成 .1（保留 keep 份）；不给就是不轮转
    write=False     只算号不落盘（事件流.py 的 noflush 变异档靠它，落盘语义不受影响）
    handle          常开追加句柄（加速）；返回的 handle 要回填给下一次调用，轮转后会换新
    lock            True=按 path+".lock" 跨进程串行（默认）；False=调用方自己另有互斥
                    （窗口事件.py 单 writer 线程，历史上就没有文件锁）
    lock_block      交给 lock_file(blocking=)：True 用 LK_LOCK（事件流），False 按 timeout 轮询
    lock_giveup     抢不到锁时怎么办：
                      "skip"  —— 这一行不写，返回 seq=None（默认；少一行可以补）
                      "write" —— 照写（事件流.py 刻意如此：丢事件比丢锁更糟，见该模块注释）
    只有真落了盘才记账：write=False / 写失败时缓存里 size=-1，下一行会重算而不是凭空跳号。
    """
    res = {"seq": None, "bytes": size_of(path), "rotated": False,
           "handle": handle, "line": b"", "locked": not lock}
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    if lock:
        got = lock_file(path + ".lock", blocking=lock_block)
        res["locked"] = got
        if not got and lock_giveup != "write":
            # 抢不到锁就不写：少一行可以补，两个写者拿同一个 seq 会永久吃掉增量读的游标。
            return res
    try:
        if seq is None:
            seq = _next_seq_locked(path, tail_bytes, skip_kinds) + 1
        out = dict(rec)
        out["seq"] = int(seq)
        line = jsonl_line(out)
        res["line"] = line
        if write:
            cur = size_of(path)
            if rotate_bytes and cur > 0 and (cur + len(line)) > int(rotate_bytes):
                if res["handle"] is not None:
                    try:
                        res["handle"].close()
                    except Exception:
                        pass
                rotate(path, keep)
                res["rotated"] = True
                res["handle"] = open_append(path)
                cur = 0
            if not _write_bytes(path, line, fsync, res["handle"]):
                res["seq"] = None
                c = _cache_of(path)
                c["seq"] = int(seq)
                c["size"] = -1
                return res
            res["bytes"] = size_of(path)
            # 只有真落了盘才记账：write=False 只算号不占号（否则下一行会凭空跳一号）。
            c = _cache_of(path)
            c["seq"] = int(seq)
            c["size"] = size_of(path)
        res["seq"] = int(seq)
        return res
    except Exception:
        res["seq"] = None
        return res
    finally:
        if lock:
            unlock_file()


def append_line_atomic(path, rec, fsync=True):
    """追加**一行** JSON，先写同目录临时文件 + fsync 再 append + fsync。

    写断续行专用（反射服务.py 的中断账本）：**不取号、不注 seq、不轮转、不加文件锁**，
    调用方给什么写什么——正常账本请用 append_jsonl()。
    来由：债 core-jsonl-writer-two-impls（2026-12-14）。反射服务.py:3053 原来私有实现一份
    同样的「tmp+fsync+append+fsync」，那是 `追加一行 jsonl` 的第四份代码。
    临时文件保证「这一行」在 append 前已完整落盘；解析端仍容忍末行损坏。
    """
    d = os.path.dirname(os.path.abspath(path)) or "."
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    line = jsonl_line(rec)
    tmp = os.path.join(d, ".atomic.%d.%d.tmp" % (os.getpid(), threading.get_ident()))
    try:
        with open(tmp, "wb") as tf:
            tf.write(line)
            tf.flush()
            os.fsync(tf.fileno())
        with open(path, "ab") as f:
            f.write(line)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return len(line)


def append_bytes(path, data, fsync=False, handle=None):
    """追加一段**已序列化**的字节（不碰 seq、不碰锁）。返回是否写上。

    给事件流.py 的 `_BUF` 攒批用：正常档一次只有一行（写完就清空，等价于 append_jsonl），
    noflush 变异档攒到 64KB 才写一次、且不 fsync —— 那是「没 flush 就不落盘」的真机制，
    必须由调用方决定什么时候写、fsync 与否，所以这里只做最底层那一件事。
    """
    data = data or b""
    if not data:
        return True
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return _write_bytes(path, data, fsync, handle)


# ---------------------------------------------------------------- 单文件（JSON / 文本）
# 2026-12-13（sense-worker-private-io P1）：三个入口，只做加法。调用方只声明路径，
# 编码/BOM/原子性/失败原因都在这里；既有函数签名与行为保持不变。

def read_json(path, default=None):
    """读一个 JSON 文件，返回 (value, err)。

    err 为 None 表示读到了；否则是失败原因（不存在/解析失败都算），value 退回 default。
    编码与旧调用方一致（utf-8-sig：带 BOM 的档位文件也认）。
    """
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f), None
    except FileNotFoundError:
        return default, "文件不存在：%s" % (path,)
    except Exception as e:
        return default, "%s: %s" % (type(e).__name__, e)


def write_json_atomic(path, obj, fsync=False, ensure_ascii=False, indent=None):
    """原子写 JSON：同目录 `<path>.tmp.<pid>` → flush(+fsync) → os.replace(path)。

    返回 (ok, err)。**失败时删掉半成品、不碰原文件**——「写一半崩掉」之后盘上仍是
    上一次那份完整 JSON，读回来依旧合法。tmp 名带 pid：两个写者不会互删对方的半成品。
    """
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=ensure_ascii, indent=indent)
            f.flush()
            if fsync:
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
        os.replace(tmp, path)
        return True, None
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except Exception:
            pass
        return False, "%s: %s" % (type(e).__name__, e)


def append_line(path, line, fsync=False):
    """追加一行文本（自动补 `\\n`），返回是否写上；O_APPEND，从不重写原文件。

    写一半崩掉时最多憋掉当次这一行，前面的行照旧可读——这就是日志要的语义。
    """
    try:
        data = (str(line) + "\n").encode("utf-8")
    except Exception:
        return False
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d:
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return _write_bytes(path, data, fsync=fsync)
