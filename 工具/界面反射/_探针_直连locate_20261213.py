# -*- coding: utf-8 -*-
"""取证：序列.py 那条裸 urllib 直连，带 token / 不带 token 各一次，看真实返回。
不改任何生产文件，只打读数。"""
import json, time, sys, os, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("REFLEX_PORT", "8811"))
BASE = "http://127.0.0.1:%d" % PORT
TOK = ""
for p in (os.path.join(HERE, "spine-token.txt"), os.path.join(HERE, "服务token.txt")):
    try:
        t = open(p, encoding="utf-8").read().strip()
        if t:
            TOK = t
            break
    except OSError:
        pass
print("token_present=%s len=%d" % (bool(TOK), len(TOK)))


def call(path, body, tok=None, timeout=60):
    data = json.dumps(body).encode()
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    req = urllib.request.Request(BASE + path, data=data, headers=h)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return {"status": r.status, "ms": int((time.time() - t0) * 1000),
                    "body_head": raw[:200], "exc": None}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        return {"status": e.code, "ms": int((time.time() - t0) * 1000),
                "body_head": raw[:200], "exc": "HTTPError"}
    except Exception as e:
        return {"status": None, "ms": int((time.time() - t0) * 1000),
                "body_head": "", "exc": "%s: %s" % (type(e).__name__, e)}


# 0) health
try:
    t0 = time.time()
    with urllib.request.urlopen(BASE + "/health", timeout=3) as r:
        hj = json.loads(r.read().decode())
    print("health: status=%s ms=%d keys=%s" % (r.status, int((time.time() - t0) * 1000),
                                               sorted(hj.keys())[:12]))
except Exception as e:
    print("health: FAIL %s: %s" % (type(e).__name__, e))

for path, body in (("/locate2", {"kind": "button"}), ("/perceive", {"seconds": 0.4, "every": 0.2})):
    print("--- %s no-token ---" % path)
    print(json.dumps(call(path, body, tok=None), ensure_ascii=False))
    print("--- %s with-token ---" % path)
    print(json.dumps(call(path, body, tok=TOK), ensure_ascii=False))
