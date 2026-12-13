# -*- coding: utf-8 -*-
r"""测试_落盘.py —— B（events-two-seq-jsonl-writers）的验收用例。

落盘.py 同时服务两个数据文件（事件流 的 events.jsonl、窗口事件 的 out.jsonl），
所以这里只验「落盘语义」，不验业务：

  1) next_seq：没有文件 → 0；写了 5 行 → 5。
  2) 坏行（seq_bad / mut）不参与取 max。
  3) 轮转后再写：seq 接着涨，不从头来（主文件空了就看 .1）。
  4) 并发追加：两线程 × N、两进程 × N —— 不丢行、seq 不重复、文件里 seq 严格递增。
  5) handle 模式（窗口事件.py 的常开句柄）+ 轮转：handle 换新、seq 接上。
  6) write=False（事件流.py 的 noflush 变异档）：只算号不落盘。

不起窗口、不发键、不点鼠标。子进程一律 CREATE_NO_WINDOW。
用法：python 测试_落盘.py     退出码 0 = 全过。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import 落盘   # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAILS = []
OKS = []          # 汇总用：真实通过的检查条数（ck() 里逐条累计，不写常数）
BASE = None

# 子进程里跑的写者：只用 落盘.append_jsonl，不碰任何界面
WORKER = r'''
import sys
sys.path.insert(0, sys.argv[3])
import 落盘
p, n, who = sys.argv[1], int(sys.argv[2]), sys.argv[4]
for i in range(n):
    r = 落盘.append_jsonl(p, {"who": who, "i": i}, fsync=True, tail_bytes=1048576)
    if r.get("seq") is None:
        sys.exit(3)
sys.exit(0)
'''


def ck(name, got, want):
    if got == want:
        OKS.append(name)
        show = ("len=%d %r" % (len(got), got[:4]) if isinstance(got, list) and len(got) > 8
                else repr(got))
        print("  ok   %s = %s" % (name, show))
    else:
        msg = "%s: got %r, want %r" % (name, got, want)
        print("  FAIL " + msg)
        FAILS.append(msg)


def new_path(tag):
    d = tempfile.mkdtemp(prefix="batch3a-%s-" % tag, dir=BASE)
    return os.path.join(d, "events.jsonl")


def read_seqs(path):
    out = []
    with open(path, "rb") as f:
        for raw in f.read().split(b"\n"):
            s = raw.strip()
            if not s:
                continue
            try:
                out.append(json.loads(s.decode("utf-8")))
            except Exception:
                out.append({"bad": s.decode("utf-8", "replace")})
    return out


def is_increasing(seqs):
    return all(b > a for a, b in zip(seqs, seqs[1:]))


def case_basic():
    print("[1] next_seq / append_jsonl 基本")
    p = new_path("basic")
    ck("缺文件 next_seq", 落盘.next_seq(p), 0)
    seqs = [落盘.append_jsonl(p, {"v": i}, fsync=True)["seq"] for i in range(5)]
    ck("5 行 seq", seqs, [1, 2, 3, 4, 5])
    ck("盘上行数", len(read_seqs(p)), 5)
    ck("next_seq 回读", 落盘.next_seq(p), 5)


def case_badline():
    print("[2] 坏行（seq_bad / mut）不参与取 max")
    p = new_path("bad")
    for i in range(5):
        落盘.append_jsonl(p, {"v": i})
    with open(p, "ab") as f:      # 变异档写下的样本，不是真动作
        f.write(b'{"seq": 999, "seq_bad": true}\n')
        f.write(b'{"seq": 888, "mut": "noflush"}\n')
        f.write(b'{"seq": 777, "mut": "nolock"}\n')
    ck("坏行不抬 seq", 落盘.next_seq(p), 5)
    ck("下一条接 6", 落盘.append_jsonl(p, {"v": "after"})["seq"], 6)
    ck("坏行仍在盘上（没删）", len(read_seqs(p)), 9)


def case_rotate():
    print("[3] 轮转后再写：seq 接得上")
    p = new_path("rot")
    seqs = []
    rotated = []
    for i in range(20):
        r = 落盘.append_jsonl(p, {"pad": "x" * 60, "v": i}, rotate_bytes=400, keep=2)
        seqs.append(r["seq"])
        if r["rotated"]:
            rotated.append(i)
    ck("轮转发生过", bool(rotated), True)
    ck("seq 连号不重置", seqs, list(range(1, 21)))
    ck(".1 存在", os.path.exists(p + ".1"), True)
    ck("没有 .3（keep=2）", os.path.exists(p + ".3"), False)
    # 清空主文件（模拟刚轮转那一刻）后仍要接上，不许从 1 重来
    with open(p, "wb"):
        pass
    n1 = 落盘.next_seq(p)
    ck("主文件空 → 仍读得到号（.1 兜底）", n1 > 0, True)
    ck("再写一条仍单调（不回 1）", 落盘.append_jsonl(p, {"v": "post"})["seq"] > seqs[-1], True)


def case_threads():
    print("[4] 并发：两线程 × 100")
    p = new_path("thr")
    errs = []

    def run(tag):
        try:
            for i in range(100):
                r = 落盘.append_jsonl(p, {"who": tag, "i": i}, fsync=True)
                if r.get("seq") is None:
                    errs.append(tag)
        except Exception as e:
            errs.append("%s:%r" % (tag, e))

    ts = [threading.Thread(target=run, args=(t,)) for t in ("a", "b")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rows = read_seqs(p)
    seqs = [r.get("seq") for r in rows]
    ck("失败线程数", len(errs), 0)
    ck("总行数 = 200", len(rows), 200)
    ck("seq 唯一 = 200", len(set(seqs)), 200)
    ck("seq 集合 = 1..200", sorted(set(seqs)), list(range(1, 201)))
    ck("文件里 seq 严格递增", is_increasing(seqs), True)


def case_processes():
    print("[5] 并发：两进程 × 100（CREATE_NO_WINDOW）")
    p = new_path("proc")
    procs = []
    for tag in ("p1", "p2"):
        procs.append(subprocess.Popen([sys.executable, "-c", WORKER, p, "100", HERE, tag],
                                      creationflags=NO_WINDOW,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    codes = []
    for pr in procs:
        out, err = pr.communicate(timeout=90)
        codes.append(pr.returncode)
        if pr.returncode:
            print("    worker stderr: %s" % (err or b"")[-400:])
    rows = read_seqs(p)
    seqs = [r.get("seq") for r in rows]
    ck("两个子进程退出码", codes, [0, 0])
    ck("总行数 = 200", len(rows), 200)
    ck("seq 唯一 = 200", len(set(seqs)), 200)
    ck("seq 集合 = 1..200", sorted(set(seqs)), list(range(1, 201)))
    ck("文件里 seq 严格递增", is_increasing(seqs), True)
    who = sorted({str(r.get("who")) for r in rows})
    ck("两进程都写了", who, ["p1", "p2"])


def case_handle():
    print("[6] handle 模式（窗口事件.py 路径）+ 轮转")
    p = new_path("hnd")
    h = 落盘.open_append(p)
    ck("open_append 开出句柄", h is not None, True)
    seqs = []
    swapped = None
    try:
        for i in range(12):
            r = 落盘.append_jsonl(p, {"pad": "y" * 70, "v": i}, fsync=False,
                                  rotate_bytes=400, seq=None, tail_bytes=8192,
                                  handle=h)
            if r.get("seq") is None:
                FAILS.append("handle 模式写失败于 i=%d" % i)
                break
            if r.get("rotated"):
                swapped = (i, r["handle"] is not h)
            h = r.get("handle") or 落盘.open_append(p)
            seqs.append(r["seq"])
    finally:
        if h is not None:
            try:
                h.close()
            except Exception:
                pass
    ck("12 行 seq", seqs, list(range(1, 13)))
    ck("轮转后换了新句柄", swapped[1] if swapped else None, True)
    ck("盘上行数（轮转丢历史但主文件在写）", len(read_seqs(p)) > 0, True)


def case_nowrite():
    print("[7] write=False（noflush 变异档）：只算号不落盘")
    p = new_path("nw")
    落盘.append_jsonl(p, {"v": 1})
    n_before = len(read_seqs(p))
    r = 落盘.append_jsonl(p, {"v": 2}, write=False, fsync=True)
    ck("算出的号", r.get("seq"), 2)
    ck("盘上行数没变", len(read_seqs(p)), n_before)
    ck("下一条仍是 2（没落盘就不算占号）", 落盘.append_jsonl(p, {"v": 3})["seq"], 2)


def main():
    global BASE
    root = os.path.abspath(os.path.join(HERE, "..", ".."))
    pref = os.path.join(root, ".superworker", "issues", "repair", "20261212", "temp")
    BASE = pref if os.path.isdir(pref) else tempfile.gettempdir()
    try:
        os.makedirs(BASE, exist_ok=True)
    except Exception:
        BASE = tempfile.gettempdir()
    print("temp 根目录: %s" % BASE)
    for fn in (case_basic, case_badline, case_rotate, case_threads, case_processes,
               case_handle, case_nowrite):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAILS.append("%s 抛异常: %r" % (fn.__name__, e))
    print()
    if FAILS:
        print("FAIL %d 条：" % len(FAILS))
        for f in FAILS:
            print("  - " + f)
        print("%d/%d PASS（失败 %d 条）" % (len(OKS), len(OKS) + len(FAILS), len(FAILS)))
        return 1
    print("PASS 落盘语义全部通过（并发不丢行 / seq 单调 / 轮转接号 / 坏行跳过）")
    print("%d/%d PASS" % (len(OKS), len(OKS) + len(FAILS)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
