# -*- coding: utf-8 -*-
"""_测试_感官_20261208.py —— 感官总线（节点 e4bdc0d8）的不变量测试。

只锁不变量，不锁具体数值/快照：
  1) 游标单调只增；同一查询里 seq 严格递增
  2) since 语义：since=cursor 无事件；since 落在保留窗口之前 → truncated=true（不是假装无变化）
  3) 环形覆盖：行数 ≤ RING_MAX，覆盖后 cursor 不倒退，能看出「覆盖过」
  4) 取数失败必须发 kind=error 事件，不许静默跳过
  5) cache_bytes 与事件量同向、且 ≤20MB 上限
  6) 窗口三类语义：屏幕外靶窗 added / 改标题 modified（key 相同）/ 关窗 removed（key 相同）
  7) 指标与行数一致：spine_sense_events_total 合计 == ring 行数 + 已覆盖旧行

输出 `{"pass":N,"total":M,"fails":[...]}`，全绿 rc=0。跑在临时 ring 上，不碰生产
`运行\感官\ring.jsonl`（测试期间服务正在写它）。
"""
import ctypes
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

FAILS = []
PASS = [0]


def check(name, cond, detail=""):
    if cond:
        PASS[0] += 1
        print("  ok   %s  %s" % (name, detail))
    else:
        FAILS.append({"case": name, "detail": str(detail)[:300]})
        print("  FAIL %s  %s" % (name, detail))


def main():
    tmpdir = tempfile.mkdtemp(prefix="spine_sense_test_")
    ring = os.path.join(tmpdir, "ring.jsonl")
    os.environ["SPINE_SENSE_RING"] = ring
    os.environ["SPINE_SENSE_RING_MAX"] = "20"     # 小上限，几条事件就能逼出覆盖
    os.environ["SPINE_SENSE_FILE_DIR"] = ""       # 文件源默认关（本测试单独验）
    import 感官 as S

    def ring_lines():
        try:
            with open(ring, "r", encoding="utf-8") as f:
                return [json.loads(x) for x in f if x.strip()]
        except FileNotFoundError:
            return []

    # ---- 1) 游标单调 ----
    S.sample_win()
    c1 = S._SEQ
    S.sample_win()
    c2 = S._SEQ
    check("游标只增", c2 >= c1, "c1=%s c2=%s" % (c1, c2))
    q = S.query(0, None, None, True)
    seqs = [e["seq"] for e in q["events"]]
    check("同一查询里 seq 严格递增", all(b > a for a, b in zip(seqs, seqs[1:])), "n=%d" % len(seqs))
    check("cursor == 最后一条 seq", (not seqs) or q["cursor"] == seqs[-1], "cursor=%s last=%s" % (q["cursor"], seqs[-1:] or None))

    # ---- 2) since 语义 ----
    cur = S.query(0)["cursor"]
    q2 = S.query(cur)
    check("since=cursor 无事件", q2["count"] == 0 and q2["cursor"] >= cur, "count=%s cursor=%s" % (q2["count"], q2["cursor"]))
    q3 = S.query(0)
    check("since=0 不报 truncated", q3["truncated"] is False, "oldest=%s" % q3["oldest"])

    # ---- 2b) next_since：增量推进不许跳事件（2026-12-08 实测踩过：按 cursor 推进会漏） ----
    for _ in range(6):
        S._append("win", "adv-test", "modified", {"n": 1})
    q5 = S.query(0)
    check("query 给 next_since", "next_since" in q5, "has=%s" % ("next_since" in q5))
    want = [e["seq"] for e in q5["events"]]
    got, since = [], q5["since"]
    for _ in range(len(want) + 5):
        qq = S.query(since, None, 1)
        rows = [e["seq"] for e in qq["events"]]
        got.extend(rows)
        since = qq["next_since"]
        if not rows:
            break
    check("按 next_since 一条条推进能取全（不跳事件）", got[:len(want)] == want,
          "got_head=%s want_n=%d" % (got[:5], len(want)))
    check("next_since 无事件时原地不动", S.query(S._SEQ)["next_since"] == S._SEQ,
          "next=%s seq=%s" % (S.query(S._SEQ)["next_since"], S._SEQ))

    # ---- 3) 环形覆盖 ----
    for _ in range(40):
        S.sample_win()
    lines = ring_lines()
    check("环形行数 ≤ RING_MAX", len(lines) <= S.RING_MAX, "lines=%d max=%d" % (len(lines), S.RING_MAX))
    cur_after = S._SEQ
    check("覆盖后游标不倒退", cur_after >= c2, "before=%s after=%s" % (c2, cur_after))
    oldest_ring = lines[0]["seq"] if lines else None
    check("覆盖真的发生了（ring 里第一条 seq > 1）", bool(lines) and oldest_ring > 1,
          "oldest_ring=%s ring_lines=%d" % (oldest_ring, len(lines)))
    q4 = S.query(1)
    check("since 早于保留窗口 → truncated=true", q4["truncated"] is True,
          "since=1 oldest=%s evicted=%s" % (q4["oldest"], q4["evicted"]))

    # ---- 3b) 写盘后行数恒 ≤ RING_MAX（review-2 m4：原来写完到顶才压实，文件能到 RING_MAX+1） ----
    peak, over = 0, 0
    for i in range(3 * S.RING_MAX):
        S._append("win", "ring-cap-%d" % i, "modified", {"i": i})
        n = len(ring_lines())
        peak = max(peak, n)
        if n > S.RING_MAX:
            over += 1
    check("连续追加 3×RING_MAX 期间文件行数恒 ≤ RING_MAX", over == 0,
          "peak=%d max=%d over=%s" % (peak, S.RING_MAX, over))
    check("压实确实在动（compacts>0 且 last_evicted>0）",
          S._RING_COMPACTS > 0 and S._LAST_EVICTED > 0,
          "compacts=%s last_evicted=%s" % (S._RING_COMPACTS, S._LAST_EVICTED))

    # ---- 3c) since=0 两条路径同一结论（review-2 m3） ----
    # 语义：0/不给 = 「从头取当前窗口」（首次读没有「被丢掉的那一段」）→ 不算回退，truncated=false；
    # 只有具体游标（since>0）早于保留窗才 truncated=true。服务路径见 §2 的 since=0 用例。
    import 脊髓统 as _M
    _ok0, _r0 = _M._sense_local_query(0, None, None, False)
    _ok1, _r1 = _M._sense_local_query(1, None, None, False)
    check("ring 回退：since=0 不报 truncated（与服务同口径）",
          _ok0 and _r0.get("truncated") is False, "truncated=%s oldest=%s" % (_r0.get("truncated"), _r0.get("oldest")))
    check("ring 回退：since=1 早于保留窗 → truncated=true",
          _ok1 and _r1.get("truncated") is True, "truncated=%s oldest=%s" % (_r1.get("truncated"), _r1.get("oldest")))

    # ---- 4) 取数失败要发 error ----
    before_err = len([e for e in S.query(0, ["error"])["events"] if e["kind"] == "error"])
    # 造一个必失败的取数：文件源指向一个不存在的目录
    _saved = S.FILE_DIR
    S.FILE_DIR = os.path.join(tmpdir, "no_such_dir_%d" % int(time.time()))
    try:
        S.sample_file()
    finally:
        S.FILE_DIR = _saved
    q5 = S.query(0, ["error"])
    errs = [e for e in q5["events"] if e["kind"] == "error"]
    check("取数失败产生 kind=error 事件", len(errs) > before_err, "errors=%d" % len(errs))
    check("error 事件带 change=error（不混进三类语义）",
          all(e.get("change") == "error" for e in errs) if errs else False,
          "changes=%s" % sorted({e.get("change") for e in errs}))

    # ---- 5) cache_bytes ----
    cb1 = S.query(0)["cache_bytes"]
    for _ in range(10):
        S.sample_win()
    cb2 = S.query(0)["cache_bytes"]
    check("cache_bytes > 0 且 ≤ 20MB", 0 < cb2 <= 20 * 1024 * 1024, "cb=%d" % cb2)
    check("cache_bytes 不因新事件下降", cb2 >= cb1 - 4096, "before=%d after=%d" % (cb1, cb2))

    # ---- 6) 窗口三类语义（屏幕外靶窗，不抢前台） ----
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = ctypes.c_void_p
    fg0 = int(u.GetForegroundWindow() or 0)
    S.sample_win()
    c0 = S.query(0)["cursor"]
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    win = tk.Toplevel(root)
    win.overrideredirect(True)             # 无边框，WM 一般不给焦点
    win.geometry("300x120+3600+400")       # 屏幕外
    win.title("感官不变量靶窗A")
    win.update()
    time.sleep(0.15)
    S.sample_win()
    c1b = S.query(0)["cursor"]
    added = [e for e in S.query(c0, ["win"])["events"]
             if e["change"] == "added" and "感官不变量靶窗" in json.dumps(e.get("data") or {}, ensure_ascii=False)]
    key = added[0]["key"] if added else None
    check("改出靶窗 → added 1 条", len(added) == 1, "added=%d key=%s" % (len(added), key))

    win.title("感官不变量靶窗B")
    win.update()
    time.sleep(0.15)
    S.sample_win()
    mod = [e for e in S.query(c1b, ["win"])["events"]
           if e["change"] == "modified" and "感官不变量靶窗" in json.dumps(e.get("data") or {}, ensure_ascii=False)]
    check("改标题 → modified 且 key 与上次相同",
          len(mod) == 1 and key is not None and mod[0]["key"] == key,
          "key_same=%s" % (bool(mod) and mod[0].get("key") == key))

    c2b = S.query(0)["cursor"]
    win.destroy()
    root.update()
    time.sleep(0.2)
    S.sample_win()
    rem = [e for e in S.query(c2b, ["win"])["events"] if e["change"] == "removed" and e["key"] == key]
    check("关窗 → removed 且 key 与上次相同", len(rem) == 1, "removed=%d" % len(rem))
    root.destroy()
    fg1 = int(u.GetForegroundWindow() or 0)
    check("靶窗测试期间前台 hwnd 未变（不抢前台）", fg0 == fg1, "fg0=%s fg1=%s" % (fg0, fg1))

    # ---- 7) 指标与行数一致 ----
    m = S.metrics_lines()
    total_line = [x for x in m if x.startswith("spine_sense_events_total{")]
    tot = 0
    for x in total_line:
        try:
            tot += int(x.rsplit(" ", 1)[1])
        except Exception:
            pass
    evicted = S._EVICTED
    lines_now = len(ring_lines())
    # 环形文件按「到上限才整份压实」工作，压实目标是 RING_MAX-SLACK，
    # 所以文件行数与「内存窗口 + 已覆盖」之间会有一个 ≤SLACK 的余量，不许漂得更大。
    dev = abs(lines_now + evicted - tot)
    check("events_total 与 ring 行数一致（偏差 ≤ 压实余量）", dev <= S._RING_SLACK,
          "total=%d lines=%d evicted=%d dev=%d slack=%d" % (tot, lines_now, evicted, dev, S._RING_SLACK))
    check("六条 kind 序列齐全", len(total_line) == 6, "n=%d" % len(total_line))

    # ---- 8) 调用方路径的裸 socket 客户端（判定4 提速落点，2026-12-08 复审 C1） ----
    # 口径：sense 的一次冷启动不许吃 urllib 的导入（服务端 _send 恒带 Content-Length、不 chunked），
    # 但 token 必须在——auth=on 时会 401，所以 Authorization 头要照发。
    import http.server
    import subprocess
    import threading

    _seen = {}

    class _Echo(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            _seen["auth"] = self.headers.get("Authorization") or ""
            _seen["path"] = self.path
            b = json.dumps({"ok": True, "verb": "sense", "cursor": 7}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), _Echo)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.handle_request, daemon=True)
    th.start()
    tk = os.path.join(tmpdir, "tok.txt")
    open(tk, "w", encoding="utf-8").write("TESTTOKEN\n")
    import 脊髓统 as M
    code, r = M._svc_get_raw("/sense/cursor", timeout=5, host="127.0.0.1", port=port,
                             token_paths=[tk])
    th.join(3)
    srv.server_close()
    check("裸 socket 客户端：HTTP 码/JSON 体解析", code == 200 and r.get("cursor") == 7,
          "code=%s body=%s" % (code, r))
    check("裸 socket 客户端：带 Authorization: Bearer <token>",
          _seen.get("auth") == "Bearer TESTTOKEN", "auth=%r" % (_seen.get("auth"),))
    check("裸 socket 客户端：请求行与路径原样", _seen.get("path") == "/sense/cursor",
          "path=%r" % (_seen.get("path"),))
    check("token 文件缺失时不带 Authorization（与 本地鉴权 同规则）",
          M._svc_token([os.path.join(tmpdir, "nope.txt")]) == "", "tk=%r" % (M._svc_token([os.path.join(tmpdir, "nope.txt")]),))

    # sense 分支不许 import urllib.request；同一份代码的其它动词必须照旧（它们的 Request 靠补丁带 token）
    def _urllib_loaded(verb):
        code = ("import sys;sys.path.insert(0,%r);sys.argv=['x',%r];import 脊髓统;"
                "print('urllib.request' in sys.modules)" % (HERE, verb))
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=120)
        return p.stdout.decode("utf-8", "replace").strip()

    check("sense 冷启动不加载 urllib.request（省 ~45ms 导入）", _urllib_loaded("sense") == "False",
          "sense=%r" % (_urllib_loaded("sense"),))
    check("其它动词仍加载 urllib.request（token 补丁不失效）", _urllib_loaded("status") == "True",
          "status=%r" % (_urllib_loaded("status"),))

    # ---- 9) /healthz sense 块的取数契约（review-2 m2） ----
    hz = S.healthz_block()
    need = {"state", "cursor", "oldest", "count", "evicted", "last_evicted", "compacts",
            "cache_bytes", "ring_lines", "ring_max", "ring_error", "samples", "stale"}
    check("healthz_block 键齐（spec 承诺的 sense 块）", need <= set(hz), "keys=%s" % sorted(hz))
    check("healthz_block 与 query 同一口径（cursor/count/cache_bytes）",
          hz["cursor"] == S.query(0)["cursor"] and hz["cache_bytes"] == S.query(0)["cache_bytes"],
          "hz=%s/%s q=%s/%s" % (hz["cursor"], hz["cache_bytes"],
                                S.query(0)["cursor"], S.query(0)["cache_bytes"]))
    check("healthz_block 的 ring_lines 也守 ≤ RING_MAX", hz["ring_lines"] <= S.RING_MAX,
          "ring_lines=%s max=%s" % (hz["ring_lines"], S.RING_MAX))
    check("本测试没起线程 → state=stopped，且 stale=false", hz["state"] == "stopped" and hz["stale"] is False,
          "state=%s stale=%s ring_error=%r" % (hz["state"], hz["stale"], hz["ring_error"]))

    shutil.rmtree(tmpdir, ignore_errors=True)
    out = {"pass": PASS[0], "total": PASS[0] + len(FAILS), "fails": FAILS}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
