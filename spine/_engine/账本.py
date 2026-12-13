# 生成物，勿手改；源=工具/界面反射/账本.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""账本.py —— 追加账本的唯一实现（2026-12-13，债 flow-two-append-ledgers）。

一套动作，两个调用方：
    任务簿.py   steps.jsonl / receipt.jsonl：seq 连续前缀、坏行隔离、按回执补步
    任务.py     progress.jsonl / index.jsonl：无 seq 的追加、按 id 带锁覆盖、按状态删行

这里只放「行怎么落、号怎么续、坏行怎么认、账怎么修」，不放业务判据：
坏行判据的措辞、警告文案、修复结果的形状都留在各自模块里，逐字不变。

三条不许动的口径（改了就动到盘上的老账本）：
  1. 追加只有一种写法：O_APPEND 打开、一次写完整行、绝不 seek 到中间。单写者靠调用方
     的锁保证（任务簿＝任务级 steps.jsonl.lock；index＝.index.lock）；progress.jsonl
     本来就没有锁，这里也不加——加锁会让两个人的并发追加从可行变成回执失败。
  2. 读账本只认「从第 1 行起、seq 连续递增」的前缀；第一处坏行之后一律 after_break，
     不再往后捞（防止把半行后面接上的新行当成有效步）。
  3. 修账＝坏行原样搬进 .bad + 好前缀原子重写；不删、不改写坏行内容。

叶子模块：只 import 标准库 + 落盘 + 锁。
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 落盘 as _落盘      # append_line（O_APPEND，自动补换行，失败返回 False）
import 锁 as _锁          # acquire / release（index 的单写者锁）

RAW_MAX = 400             # 坏行进 .bad 时留多长（与旧 _parse_rows 的 s[:400] 一致）


class 锁失败(RuntimeError):
    """拿不到账本的单写者锁：这次不写。

    账本层只说明「没拿到」，翻成什么由调用方定（index 翻成 RuntimeError，措辞在 任务.py）。
    """


# ───────────────────────────── 读 ─────────────────────────────

def read_text(path):
    """读整份账本 → (text, exists)。解不动的字节按 replace 变 '?'，不抛。"""
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace"), True
    except FileNotFoundError:
        return "", False


def split_lines(text):
    """text → (lines, tail_no_newline)。最后那个换行不算一行，但「末行没换行」要说出来。"""
    lines = text.split("\n")
    tail_no_newline = bool(text) and not text.endswith("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines, tail_no_newline


def count_lines(path):
    """物理行数（含坏行、含没换行的末行）。receipt 的 seq 就是它 +1。"""
    text, _exists = read_text(path)
    if not text:
        return 0
    lines, tail_no_newline = split_lines(text)
    return len(lines) + (1 if tail_no_newline else 0)


def next_number(path):
    """下一个号：行数 + 1（receipt 的 step_seq 口径）。"""
    return count_lines(path) + 1


def read_rows(path):
    """宽松读 → (rows, bad, meta)。

    跳过空行、跳过读不动的行（**不隔离**，盘上原样留着），用于 progress/index：
    这两个文件从来没有「坏行即截断」的语义，旧实现也是 continue。
    """
    text, exists = read_text(path)
    lines, tail_no_newline = split_lines(text)
    rows, bad = [], []
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception as e:
            bad.append({"line": i, "raw": s[:RAW_MAX], "why": "json:%s" % str(e)[:80]})
            continue
        if not isinstance(obj, dict):
            bad.append({"line": i, "raw": s[:RAW_MAX], "why": "not_object"})
            continue
        rows.append(obj)
    meta = {
        "exists": exists,
        "lines": len(lines),
        "tail_no_newline": tail_no_newline,
        "bytes": len(text.encode("utf-8")),
        "broken_at": 0,
    }
    return rows, bad, meta


def scan_seq(path, required=(), seq_field="seq", start=1, raw_max=RAW_MAX):
    """按「1..N 连续前缀」读账本 → (rows, bad, meta)，与旧 _parse_rows 逐项等价。

    判据（顺序不能换，措辞不能改）：
        空行            → why="blank"
        json 解析失败    → why="json:<异常前 80 字>"
        dict 缺必填字段  → why="missing:a,b"
        seq 不等于期望号 → why="seq:%r!=%d"
        不是 dict 也不是 null → why="not_object"
        json 是 null    → why=""（旧实现如此，随后 broken 记成 "bad"）
    第一处坏行之后的行全部 why="after_break"。
    """
    text, exists = read_text(path)
    lines, tail_no_newline = split_lines(text)
    rows, bad = [], []
    broken = ""
    expect = int(start)
    for i, raw in enumerate(lines, 1):
        s = raw.strip()
        if broken:
            bad.append({"line": i, "raw": s[:raw_max], "why": "after_break"})
            continue
        rec = None
        why = ""
        if not s:
            why = "blank"
        else:
            try:
                obj = json.loads(s)
            except Exception as e:
                obj = None
                why = "json:%s" % str(e)[:80]
            if isinstance(obj, dict):
                miss = [k for k in required if k not in obj]
                if miss:
                    why = "missing:" + ",".join(miss)
                elif obj.get(seq_field) != expect:
                    why = "seq:%r!=%d" % (obj.get(seq_field), expect)
                else:
                    rec = obj
            elif obj is not None:
                why = "not_object"
        if rec is None:
            bad.append({"line": i, "raw": s[:raw_max], "why": why})
            broken = why or "bad"
        else:
            rows.append(rec)
            expect += 1
    meta = {
        "exists": exists,
        "lines": len(lines),
        "tail_no_newline": tail_no_newline,
        "bytes": len(text.encode("utf-8")),
        "broken_at": broken,
    }
    return rows, bad, meta


# ───────────────────────────── 追加 ─────────────────────────────

def append_text(path, text, eol="\n", fsync=False):
    """追加一段文本（一次 O_APPEND 写完整行）。`eol` 是**盘上字节格式**，不是风格问题：

    老的两套实现都是「Windows 文本模式」写追加行（任务簿 os.open 没带 O_BINARY、任务.py
    是 open("a")），CRT 把 "\n" 翻成 "\r\n" —— 所以行尾是 CRLF；而任务簿重写整份用的是
    open("wb")，行尾是 LF。同一个文件里两种行尾并存是历史事实，改一种就是改盘上格式。

    复用 落盘.append_line（O_BINARY，只补一个 "\n"）：要 CRLF 就在正文尾巴上带一个 "\r"，
    落到盘上正好是 CRLF。它失败返回 False，这里翻成异常（旧实现写失败就抛，调用方靠它知道
    「这行没落」）。
    """
    body = str(text)
    while body.endswith("\n") or body.endswith("\r"):
        body = body[:-1]
    if eol == "\r\n":
        body += "\r"
    if not _落盘.append_line(path, body, fsync=fsync):
        raise OSError("账本追加失败：%s" % path)
    return True


def append_row(path, obj, fsync=False, separators=None, eol="\n"):
    """追加一条 JSON 行。

    separators 是要紧的口径：任务簿的 steps/receipt 用紧凑 (",",":")，任务.py 的
    progress/index 用 json 默认（带空格）。eol 同理（见 append_text）。两边字节不同，
    改一边就是改盘上格式。
    """
    if separators is None:
        line = json.dumps(obj, ensure_ascii=False)
    else:
        line = json.dumps(obj, ensure_ascii=False, separators=separators)
    return append_text(path, line, eol=eol, fsync=fsync)


# ───────────────────────────── 重写 / 隔离 / 修账 ─────────────────────────────

def rewrite_texts(path, texts, eol="\n"):
    """整份重写：每段一行，tmp 写完 fsync 再 os.replace（读者永远看到旧账或新账）。

    用二进制写，行尾由 eol 定死，不经过平台的换行翻译（老实现一个用 open("wb")、一个用
    文本模式，落出来一个是 LF 一个是 CRLF，这里照原样分开）。
    """
    tmp = path + ".tmp"
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(tmp, "wb") as f:
        for t in texts:
            f.write((t + eol).encode("utf-8"))
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)
    return True


def rewrite_rows(path, rows, separators=(",", ":"), eol="\n"):
    """把一串 dict 重写成账本（默认紧凑分隔符 + LF，与 任务簿 旧 _rewrite_lines 一致）。"""
    return rewrite_texts(path, [json.dumps(r, ensure_ascii=False, separators=separators)
                                for r in rows], eol=eol)


def isolate(path, bad, bad_path, rows, raw_max=RAW_MAX, bad_eol="\r\n", eol="\n"):
    """坏行隔离：先把坏行原样搬进 bad_path，再把好前缀重写回 path。

    顺序不能倒：先重写后搬坏行，中途崩了就永久丢证据。
    """
    for b in bad:
        append_text(bad_path, str(b.get("raw") or "")[:raw_max], eol=bad_eol)
    rewrite_rows(path, rows, eol=eol)
    return len(bad)


# ───────────────────────────── 按谓词删行（progress 的 paused 清理） ─────────────────────────────

def compact(path, drop, lock_path=None, eol="\n"):
    """按谓词删行 → dropped。

    与旧 drop_progress_status 逐项等价：
      * 空行不写回；
      * 读不动的行**原样保留**（strip 后写回，换行补上）；
      * 一行都没删就**不碰盘**（返回 0，文件 mtime 都不变）。
    """
    text, exists = read_text(path)
    if not exists:
        return 0
    lines, _tail = split_lines(text)
    keep, dropped = [], 0
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception:
            keep.append(s)
            continue
        if isinstance(obj, dict) and drop(obj):
            dropped += 1
            continue
        keep.append(s)
    if not dropped:
        return 0
    rewrite_texts(path, keep, eol=eol)
    return dropped


# ───────────────────────────── 带锁的按 key 覆盖（index.jsonl） ─────────────────────────────

def guard(lock_path, timeout_s=5.0, stale_s=10.0):
    """拿账本的单写者锁 → bool。stale/pid 口径与旧 _index_guard 一致（check_pid=False）。"""
    try:
        h = _锁.acquire(lock_path, timeout_s=timeout_s, stale_s=stale_s,
                        check_pid=False, poll_s=0.02)
    except Exception:
        return False
    return bool(h)


def unguard(lock_path):
    """放锁。删不掉就留着，下一轮按陈旧清（retries=3，与旧 _index_unguard 一致）。"""
    return _锁.release(lock_path, retries=3)


def upsert_keyed(path, lock_path, key_field, key, row, read_fn=None, timeout_s=5.0,
                 separators=None, eol="\n"):
    """按 key 覆盖写一行 → 覆盖后的行数。

    拿不到锁抛 锁失败（**不写、不等**）。语义与旧 upsert_index 一致：
      * 丢掉没有 key 的行（老版本残留）；
      * 同 key 只留第一条，换成新行；多余的同 key 行丢掉；
      * 没有同 key 就追加到末尾。
    """
    key = str(key or "").strip()
    if not key:
        return 0
    if not guard(lock_path, timeout_s=timeout_s):
        raise 锁失败("没有拿到锁：%s（%.1fs）" % (lock_path, timeout_s))
    try:
        rows = read_fn(path) if read_fn else read_rows(path)[0]
        keep, hit = [], False
        for r in rows:
            if not isinstance(r, dict):
                continue
            rid = str(r.get(key_field) or "").strip()
            if not rid:
                continue
            if rid == key:
                if not hit:
                    keep.append(row)
                    hit = True
                continue
            keep.append(r)
        if not hit:
            keep.append(row)
        if separators is None:
            texts = [json.dumps(r, ensure_ascii=False) for r in keep]
        else:
            texts = [json.dumps(r, ensure_ascii=False, separators=separators) for r in keep]
        rewrite_texts(path, texts, eol=eol)
        return len(keep)
    finally:
        unguard(lock_path)
