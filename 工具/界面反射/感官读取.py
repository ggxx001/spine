"""感官环形文件的只读退路（2026-12-14 core-monolith-scope-creep 第二十四层从 脊髓统 搬出）。

服务不可达时，「看看最近采到了什么」只能直接读 `运行/感官/ring.jsonl` 自己算。
**只读**——不 import 感官（那会起采样线程，两个进程抢同一份环形文件，谁都看不全）。

零依赖叶子：只 json + os。`HERE` 自算，与 脊髓统.py 同目录，所以 `base` 的算法不变。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def sense_local_query(since, kinds, limit, full):
    """服务不可达时的退路：只读 ring.jsonl 自己算。返回 (ok, payload)。

    只读——不 import 感官（那会起采样线程，两个进程抢同一份环形文件，谁都看不全）。
    """
    base = os.path.dirname(os.path.dirname(HERE))
    ring = os.environ.get("SPINE_SENSE_RING") or os.path.join(base, "运行", "感官", "ring.jsonl")
    evs, bad, oldest = [], 0, None
    try:
        with open(ring, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    bad += 1
                    continue
                seq = e.get("seq")
                if not isinstance(seq, int):
                    continue
                if oldest is None or seq < oldest:
                    oldest = seq
                evs.append(e)
    except FileNotFoundError:
        return True, {"ok": True, "source": "ring", "ring": ring, "cursor": None, "since": since,
                      "truncated": False, "events": [], "count": 0, "counts": {},
                      "oldest": None, "bad_lines": 0,
                      "why": "ring.jsonl 还不存在：服务没跑过，感官没采过样"}
    except Exception as e:
        return False, {"ok": False, "source": "ring", "ring": ring, "error": "ring 读不动：%r" % (e,)}
    evs.sort(key=lambda x: x["seq"])
    cur = evs[-1]["seq"] if evs else None
    sel = evs
    if since is not None:
        sel = [e for e in sel if e["seq"] > since]
    if kinds:
        ks = set(kinds)
        sel = [e for e in sel if e.get("kind") in ks]
    total = len(sel)
    # 2026-12-08（review-2 m3）：与 感官.query 同一条判据——`since=0`/不给 = 从头取当前窗口，不是回退，
    # 所以不报 truncated；只有具体游标早于保留窗（since>0 且 since<oldest-1）才截断。
    # 说法只有一处：交接\脊髓-一句话上手.md「保留窗与去重」那条。
    truncated = bool(since is not None and since > 0 and oldest is not None and since < oldest - 1)
    if limit and total > limit:
        sel = sel[:limit]
    counts = {}
    for e in sel:
        counts[e.get("kind") or "?"] = counts.get(e.get("kind") or "?", 0) + 1
    payload = {"ok": True, "source": "ring", "ring": ring, "cursor": cur, "since": since,
               "count": total, "counts": counts, "truncated": truncated, "oldest": oldest,
               "bad_lines": bad, "has_more": total > len(sel)}
    if full:
        payload["events"] = sel
    else:
        payload["keys"] = [{"seq": e["seq"], "t": e.get("t"), "kind": e.get("kind"),
                            "key": e.get("key"), "change": e.get("change")} for e in sel]
    return True, payload
