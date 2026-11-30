# -*- coding: utf-8 -*-
"""脊髓面板 8813 自测：逐个接口真打一遍，把真实回执写进 面板/_测试/api-自测.txt

只读原则：不真点屏幕、不发键鼠。
  - /api/shot、/api/locate、/api/spine(status/gate/click --dry) 都是只读/干跑；
  - /api/stop 先确认真机原本没有 STOP，测试后立即恢复，绝不留下急停。
"""
import json
import os
import time
import socket
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8813"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "api-自测.txt")
STOP = os.path.join(os.path.dirname(HERE), "..", "STOP")

rows = []


def call(method, path, body=None, raw_body=None, timeout=200):
    url = BASE + urllib.parse.quote(path, safe="/?=&=%")  # 中文路径要百分号编码
    data = None
    headers = {}
    if raw_body is not None:
        data = raw_body.encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code = r.status
            txt = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code = e.code
        txt = e.read().decode("utf-8", "replace")
    except Exception as e:
        code = -1
        txt = json.dumps({"client_error": "%s: %s" % (type(e).__name__, str(e)[:160])}, ensure_ascii=False)
    ms = int((time.time() - t0) * 1000)
    try:
        obj = json.loads(txt)
    except Exception:
        obj = {"_raw_text": txt[:2000]}
    rows.append({"req": "%s %s" % (method, path), "body": body if body is not None else raw_body,
                 "http": code, "client_ms": ms, "server_ms": obj.get("ms"), "resp": obj})
    return code, obj


def brief(obj):
    """把大字段换成人能读的摘要，其余原样保留。"""
    o = json.loads(json.dumps(obj, ensure_ascii=False))
    if isinstance(o.get("png"), str):
        o["png"] = "（base64 共 %d 字符，此处截断，头 40 字符：%s…）" % (len(o["png"]), o["png"][:40])
    return o


def main():
    report = []
    report.append("脊髓面板 8813 自测  %s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    report.append("python: %s" % __import__("sys").version.splitlines()[0])
    report.append("目标: %s   8811在线探测: %s" % (BASE, _probe_8811()))
    report.append("说明: 本次全部为只读/干跑（--dry），未真点屏幕、未发键鼠；/api/stop 测后已恢复。")
    report.append("")

    # 0) 端口监听
    report.append("== 端口 ==")
    report.append("GET /api/health 见下；8811 探测 %s" % ("通" if _probe_8811() else "不通"))
    report.append("")

    # 1) health（连打三次，报最慢的，验证 <=150ms）
    hs = []
    for _ in range(3):
        c, o = call("GET", "/api/health")
        hs.append((rows[-1]["client_ms"], o))

    # 2) 各接口
    call("GET", "/api/arcs")
    call("GET", "/api/logs?n=5")
    call("GET", "/api/logs?n=9999")   # 上限应被夹到 500（挑出条数）
    call("GET", "/api/stats")
    named = _pick_dsh_window()
    call("POST", "/api/shot", {"window": ""})
    call("POST", "/api/shot", {"window": "@fg"})
    call("POST", "/api/shot", {"window": named or "这个窗口名字肯定不存在_自测"})
    call("POST", "/api/shot", {"window": "这个窗口名字肯定不存在_自测"})
    # @fg 在自测里可能是自己的控制台（没有输入框），所以另打一个明确的窗口
    call("POST", "/api/locate", {"kind": "input_box", "window": "@fg", "want": 5})
    if named:
        call("POST", "/api/locate", {"kind": "input_box", "window": named, "want": 5})
    call("POST", "/api/locate", {"kind": "不是合法kind", "window": "@fg"})
    call("POST", "/api/spine", {"verb": "status"})
    call("POST", "/api/spine", {"verb": "gate"})
    call("POST", "/api/spine", {"verb": "click", "args": {"x": 400, "y": 500, "--dry": True}})
    call("POST", "/api/spine", {"verb": "rm -rf /", "args": {}})
    call("POST", "/api/spine", raw_body="{这不是JSON")
    call("GET", "/")
    call("GET", "/static/接口契约.md")
    call("GET", "/static/../服务.py")
    call("GET", "/api/does-not-exist")

    # 3) /api/stop（先确认真机没开 STOP，测完立刻恢复）
    pre_stop = os.path.exists(STOP)
    report.append("== STOP 测试 ==")
    report.append("测试前 STOP 存在: %s" % pre_stop)
    if pre_stop:
        report.append("原本就存在 STOP —— 跳过 on 测试，避免覆盖她/别的会话的急停状态。")
    else:
        call("POST", "/api/stop", {"on": True})
        call("POST", "/api/stop", {"on": False})
        report.append("测试后 STOP 存在: %s" % os.path.exists(STOP))
    report.append("")

    # 汇总
    report.append("== 汇总（客户端总耗时 / 服务端自报 ms）==")
    for r in rows:
        line = "%-34s http=%-3s client=%5dms  server=%s" % (
            r["req"], r["http"], r["client_ms"],
            ("%dms" % r["server_ms"]) if isinstance(r["server_ms"], int) else "-")
        report.append(line)
    report.append("")

    # health 明细
    report.append("== GET /api/health（三次）==")
    for i, (ms, o) in enumerate(hs, 1):
        report.append("第%d次 client=%dms  %s" % (i, ms, json.dumps(o, ensure_ascii=False)))
    report.append("health 最慢 %dms（契约要求 <=150ms）" % max(x[0] for x in hs))
    report.append("stop 字段=%s（当前真机状态：%s）" % (
        hs[-1][1].get("stop"), "STOP 存在" if os.path.exists(STOP) else "无 STOP"))
    report.append("")

    # shot 比值校验
    report.append("== /api/shot 比值校验（契约要求 rect[2]/w、rect[3]/h 成立）==")
    for r in rows:
        if r["req"] == "POST /api/shot":
            o = r["resp"]
            if o.get("ok") and o.get("png") is not None:
                rect, w, h, sc = o.get("rect"), o.get("w"), o.get("h"), o.get("scale")
                sx = rect[2] / float(w) if w else None
                sy = rect[3] / float(h) if h else None
                report.append("%-16s w=%d h=%d rect=%s scale=%s  rect[2]/w=%.6f rect[3]/h=%.6f  %s"
                              % (str(r["body"].get("window")) or "(整屏)", w, h, rect, sc, sx, sy,
                                 "OK" if abs(sx - sy) < 1e-6 else "不成立!"))
                report.append("  capture_path=%s  shot_kind=%s  window=%s  png(base64)=%d 字符"
                              % (o.get("capture_path"), o.get("shot_kind"), o.get("window"), len(o.get("png") or "")))
            else:
                report.append("%-16s -> ok=%s why=%s" % (str(r["body"].get("window")), o.get("ok"), o.get("why")))
    report.append("")

    # 逐条原始回执
    report.append("== 逐条真实回执（截断大字段）==")
    for r in rows:
        report.append("")
        report.append(">>> %s   请求=%s" % (r["req"], json.dumps(r["body"], ensure_ascii=False)))
        report.append("    http=%s client=%dms" % (r["http"], r["client_ms"]))
        report.append("    " + json.dumps(brief(r["resp"]), ensure_ascii=False, indent=1)[:6000])

    os.makedirs(HERE, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")
    print("WROTE", OUT)
    print("\n".join(report[:40]))


def _pick_dsh_window():
    """挑一个唯一的 DSH 窗口全名（自测 locate 用，避免 @fg 落在自己的控制台上）。"""
    try:
        import importlib.util
        H = os.path.dirname(os.path.dirname(HERE))  # 面板/_测试 -> 界面反射
        sp = importlib.util.spec_from_file_location("selftest_probe", os.path.join(H, "探针.py"))
        pb = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(pb)
        titles = [w[1] for w in pb.list_windows()
                  if w[2][2] > 400 and w[2][3] > 300 and "DeepSeek Harness" in w[1]]
        for t in titles:
            if sum(1 for o in titles if t in o or o in t) == 1:
                return t
        return titles[0] if titles else None
    except Exception:
        return None


def _probe_8811():
    try:
        s = socket.create_connection(("127.0.0.1", 8811), timeout=0.3)
        s.close()
        return True
    except Exception:
        return False


if __name__ == "__main__":
    main()
