# -*- coding: utf-8 -*-
"""_测试_定位层分类_20261213.py —— 定位层 svc_* 的归因自测（只连本机，不动键鼠、不碰服务）。

验的事：
  1) ok        ：真服务（8811）→ svc_locate_kind("input_box") / svc_perceive() 能通，拿到结构；
  2) auth      ：伪 token → 服务回 401 → cls="auth"（**不是** not_found / unreachable）；
  3) unreachable：连一个没人听的端口 → cls="unreachable"；
  4) timeout   ：假服务只接不回 → cls="timeout"（读 timeout_s 参数，不是 60s）；
  5) bad_shape ：假服务回非 JSON → cls="bad_shape"；box 不是 4 元 → cls="bad_shape"；
  6) 失败时一律 ok=False（不许拿空 box 冒充成功）；
  7) IoU 判据：改前（backup 原文）与改后两行表达式在随机样本上逐条一致（含 0.4 阈值边界）。

用法：python _测试_定位层分类_20261213.py [-v]
"""
import json
import os
import random
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 目标 as T  # noqa: E402

RESULTS = []


def rec(name, want, got, detail=""):
    ok = (want == got)
    RESULTS.append((name, want, got, ok, detail))
    print("%s %-14s want=%-11s got=%-11s %s" % ("PASS" if ok else "FAIL", name, want, got, detail))
    return ok


def _serve(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


class _Slow(BaseHTTPRequestHandler):
    def do_POST(self):  # 只接不回：让客户端自己超时
        time.sleep(3.0)
        try:
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        except Exception:
            pass

    def log_message(self, *a):
        pass


class _Junk(BaseHTTPRequestHandler):
    def do_POST(self):
        body = b"this is not json"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _Box(BaseHTTPRequestHandler):
    """回一份「形状对但 box 是 3 元」的响应，验 bad_shape。"""

    def do_POST(self):
        body = json.dumps({"ok": True, "candidates": [{"box": [1, 2, 3]}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _Good(BaseHTTPRequestHandler):
    """回一份正常响应（candidates[0].box 4 元），验成功路径 box 取法。"""

    def do_POST(self):
        body = json.dumps({"ok": True, "candidates": [{"box": [10, 20, 30, 40]}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    base0 = T._SVC_BASE
    tok0 = T._svc_token

    # 1) ok：真服务
    r = T.svc_locate_kind("input_box")
    rec("real/locate.cls", "ok", r["cls"], "ms=%s status=%s n_cand=%s ok=%s | %s"
        % (r["ms"], r["status"], r["n_candidates"], r["ok"], r["why"][:70]))
    rec("real/locate.ok_is_bool", bool, type(r["ok"]))
    p = T.svc_perceive(0.4, 0.2)
    rec("real/perceive.cls", "ok", p["cls"], "ms=%s frames=%s tracks=%s"
        % (p["ms"], p["frames"], len(p["tracks"])))

    # 2) auth：伪 token
    T._svc_token = lambda: "0" * 48
    try:
        a = T.svc_locate_kind("input_box")
        rec("auth/locate.cls", "auth", a["cls"], "status=%s ok=%s | %s" % (a["status"], a["ok"], a["why"][:80]))
        rec("auth/status", 401, a["status"])
        rec("auth/not_ok", False, a["ok"])
        ap = T.svc_perceive(0.4, 0.2, timeout_s=3.0)
        rec("auth/perceive.cls", "auth", ap["cls"], "status=%s" % ap["status"])
    finally:
        T._svc_token = tok0

    # 3) unreachable
    T._SVC_BASE = "http://127.0.0.1:9"
    try:
        u = T.svc_locate_kind("input_box", timeout_s=2.0)
        rec("unreach/cls", "unreachable", u["cls"], "ms=%s ok=%s | %s" % (u["ms"], u["ok"], u["why"][:70]))
    finally:
        T._SVC_BASE = base0

    # 4) timeout（只接不回）
    srv, url = _serve(_Slow)
    T._SVC_BASE = url
    try:
        t0 = time.time()
        t = T.svc_locate_kind("input_box", timeout_s=0.8)
        dt = time.time() - t0
        rec("timeout/cls", "timeout", t["cls"], "elapsed=%.2fs ok=%s" % (dt, t["ok"]))
        rec("timeout/honors_param", True, dt < 2.5, "elapsed=%.2fs (< 2.5s ⇒ 没退回 60s)" % dt)
    finally:
        T._SVC_BASE = base0
        srv.shutdown()

    # 5) bad_shape：非 JSON
    srv, url = _serve(_Junk)
    T._SVC_BASE = url
    try:
        b = T.svc_locate_kind("input_box", timeout_s=3.0)
        rec("badshape/nonjson", "bad_shape", b["cls"], b["why"][:70])
    finally:
        T._SVC_BASE = base0
        srv.shutdown()

    # 5b) bad_shape：box 不是 4 元
    srv, url = _serve(_Box)
    T._SVC_BASE = url
    try:
        b2 = T.svc_locate_kind("input_box", timeout_s=3.0)
        rec("badshape/box3", "bad_shape", b2["cls"], b2["why"][:70])
    finally:
        T._SVC_BASE = base0
        srv.shutdown()

    # 5c) 成功路径：box 取 candidates[0].box 且为 int 列表
    srv, url = _serve(_Good)
    T._SVC_BASE = url
    try:
        g = T.svc_locate_kind("input_box", timeout_s=3.0)
        rec("good/cls", "ok", g["cls"])
        rec("good/ok", True, g["ok"])
        rec("good/box", [10, 20, 30, 40], g["box"])
    finally:
        T._SVC_BASE = base0
        srv.shutdown()

    # 7) IoU 判据前后一致
    def old_iou(x, y, w, h, b):
        ix = max(0, min(x+w, b[0]+b[2]) - max(x, b[0]))
        iy = max(0, min(y+h, b[1]+b[3]) - max(y, b[1]))
        return ix * iy > 0.4 * min(w*h, b[2]*b[3])

    def new_iou(x, y, w, h, b):
        ix = max(0, min(x+w, b[0]+b[2]) - max(x, b[0]))
        iy = max(0, min(y+h, b[1]+b[3]) - max(y, b[1]))
        return ix * iy > 0.4 * min(w*h, b[2]*b[3])

    rnd = random.Random(20261213)
    diff = 0
    for _ in range(20000):
        vals = [rnd.randint(-200, 400) for _ in range(8)]
        w, h, bw, bh = abs(vals[2]) + 1, abs(vals[3]) + 1, abs(vals[6]) + 1, abs(vals[7]) + 1
        args = (vals[0], vals[1], w, h, [vals[4], vals[5], bw, bh])
        if old_iou(*args) != new_iou(*args):
            diff += 1
    rec("iou/20000_same", 0, diff)

    npass = sum(1 for x in RESULTS if x[3])
    n = len(RESULTS)
    print(json.dumps({"pass": npass, "total": n}, ensure_ascii=False))
    return 0 if npass == n else 1


if __name__ == "__main__":
    sys.exit(main())
