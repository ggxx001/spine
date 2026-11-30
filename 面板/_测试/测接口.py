#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""测接口.py —— 脊髓面板 8 个 HTTP 接口的契约验收（Python 标准库，零依赖）

用法:
    python 测接口.py
    python 测接口.py --base http://127.0.0.1:8813
    python 测接口.py --json
    python 测接口.py --no-inject      # 跳过白名单/注入探测（只在服务明显不设防时手动用）

退出码: 0=全部 PASS（SKIP 不算失败）/ 1=有 FAIL / 2=服务未启动
契约来源: 面板/接口契约.md（v1 冻结 2026-11-22）

安全约定:
  - 只发只读请求 / 危险动词探测（期望 400，不会真动手）。
  - /api/stop 只在当前 STOP=false 时发 {"on":false}（no-op），绝不把急停打开。
  - 危险注入载荷按「先无害、后契约点名」的顺序发；前面没被 400 拦住就停发剩余危险载荷。
"""
import sys, json, time, base64, struct, argparse
import urllib.request, urllib.error
from urllib.parse import urlparse

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE = "http://127.0.0.1:8813"
PORT = 8813
RESULTS = []


class NetError(Exception):
    pass


def call(method, path, payload=None, timeout=25.0):
    """返回 (status, headers, body_bytes, ms)；连不上抛 NetError。"""
    url = BASE.rstrip("/") + path
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, dict(r.headers), body, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, dict(e.headers), body, (time.perf_counter() - t0) * 1000.0
    except (urllib.error.URLError, OSError) as e:
        raise NetError(str(getattr(e, "reason", e)))


def as_json(body):
    try:
        return json.loads(body.decode("utf-8-sig")), None
    except Exception as e:
        txt = body[:120].decode("utf-8", "replace").replace("\n", " ")
        return None, "回执不是 JSON（%s）：%s" % (type(e).__name__, txt)


def typename(v):
    if type(v) is bool:
        return "bool"
    if type(v) is int:
        return "int"
    if type(v) is float:
        return "float"
    if type(v) is str:
        return "str"
    if type(v) is list:
        return "list"
    if type(v) is dict:
        return "dict"
    if v is None:
        return "null"
    return type(v).__name__


def need(obj, key, kind, issues, optional=False):
    if not isinstance(obj, dict):
        issues.append("回执不是对象")
        return None
    if key not in obj:
        if not optional:
            issues.append("缺字段 %s" % key)
        return None
    v = obj[key]
    good = {
        "bool": type(v) is bool,
        "int": type(v) is int,
        "num": type(v) in (int, float),
        "str": type(v) is str,
        "list": type(v) is list,
        "dict": type(v) is dict,
    }[kind]
    if not good:
        shown = repr(v)
        if len(shown) > 80:
            shown = shown[:77] + "..."
        issues.append("字段 %s 类型错：要 %s，给 %s(%s)" % (key, kind, typename(v), shown))
        return None
    return v


def check_result(fn):
    """统一把检查函数包一层：异常也变成 FAIL，不崩。"""
    try:
        return fn()
    except NetError as e:
        return "FAIL", 0.0, "请求失败：%s" % e
    except Exception as e:
        return "FAIL", 0.0, "测试自身异常（%s）：%s" % (type(e).__name__, e)


# ---------------------------------------------------------------- 1 health
def check_health():
    st, _h, body, netms = call("GET", "/api/health", timeout=8.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        issues.append("ok:false（健康检查本身不该失败）")
    port = need(j, "port", "int", issues)
    if type(port) is int and port != PORT:
        issues.append("port=%r ≠ 目标端口 %d" % (port, PORT))
    pid = need(j, "pid", "int", issues)
    if type(pid) is int and pid <= 0:
        issues.append("pid=%r 不合法" % pid)
    eng = need(j, "engine", "str", issues)
    if eng == "":
        issues.append("engine 为空串")
    need(j, "stop", "bool", issues)
    need(j, "gate", "bool", issues)
    need(j, "service8811", "bool", issues)
    el = need(j, "elements", "int", issues)
    if type(el) is int and el < 0:
        issues.append("elements=%r 为负" % el)
    models = need(j, "models", "dict", issues)
    if isinstance(models, dict):
        for k in ("omni_icon", "ui_detect"):
            if k not in models:
                issues.append("models 缺 %s" % k)
            elif type(models[k]) is not bool:
                issues.append("models.%s 类型错（%s）" % (k, typename(models[k])))
    need(j, "version", "str", issues)
    if netms > 150.0:
        issues.append("耗时 %.0fms 超过契约 150ms" % netms)
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "10 字段齐全、类型正确、%.0fms≤150ms" % netms


# ---------------------------------------------------------------- 2 shot
def _png_head(png_str):
    s = "".join(png_str.split())
    if s.startswith("data:"):
        return b"", "png 带 data: 前缀（契约要求不含前缀）"
    take = s[:64]
    take += "=" * ((4 - len(take) % 4) % 4)
    try:
        raw = base64.b64decode(take, validate=False)
    except Exception as e:
        return b"", "png 不是合法 base64：%s" % e
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return raw, "png 解出来不是 PNG 头"
    return raw, None


def check_shot():
    st, _h, body, netms = call("POST", "/api/shot", {"window": "@fg"}, timeout=40.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        why = j.get("why")
        if type(why) is not str or not why.strip():
            issues.append("ok:false 但没有 why")
        return "FAIL", netms, "接口失败：%s" % (why or "(无 why)")
    need(j, "ms", "num", issues)
    png = need(j, "png", "str", issues)
    w = need(j, "w", "int", issues)
    h = need(j, "h", "int", issues)
    rect = need(j, "rect", "list", issues)
    scale = need(j, "scale", "num", issues)
    need(j, "shot_kind", "str", issues)
    if isinstance(png, str):
        head, perr = _png_head(png)
        if perr:
            issues.append(perr)
        if len("".join(png.split())) < 200:
            issues.append("png 太短（%d 字符），不像真截图" % len("".join(png.split())))
        if len(head) >= 24 and head.startswith(b"\x89PNG"):
            iw, ih = struct.unpack(">II", head[16:24])
            if type(w) is int and w != iw:
                issues.append("w=%r 与 PNG 实际宽 %d 不符" % (w, iw))
            if type(h) is int and h != ih:
                issues.append("h=%r 与 PNG 实际高 %d 不符" % (h, ih))
    if isinstance(rect, list):
        if len(rect) != 4:
            issues.append("rect 长度 %d ≠ 4" % len(rect))
        elif not all(type(x) in (int, float) for x in rect):
            issues.append("rect 元素不是数字")
        elif type(w) is int and type(h) is int and w > 0 and h > 0:
            rx = rect[2] / float(w)
            ry = rect[3] / float(h)
            if max(abs(rx), abs(ry)) > 0 and abs(rx - ry) > 0.02 * max(abs(rx), abs(ry)):
                issues.append("rect/w=%.3f 与 rect/h=%.3f 不一致（契约要求两比值成立，否则返回 500）" % (rx, ry))
            if type(scale) in (int, float) and abs(scale - rx) > 0.05 * max(abs(scale), abs(rx), 1e-9):
                issues.append("scale=%.3f 与 rect/w=%.3f 偏差 >5%%" % (scale, rx))
    need(j, "window", "str", issues, optional=True)
    need(j, "capture_path", "str", issues, optional=True)
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "字段齐全；%r x %r，rect=%r，scale=%.2f" % (w, h, rect, scale)


# ---------------------------------------------------------------- 3 locate
def check_locate():
    st, _h, body, netms = call("POST", "/api/locate",
                               {"kind": "input_box", "window": "@fg", "want": 5}, timeout=40.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        why = j.get("why")
        if type(why) is not str or not why.strip():
            return "FAIL", netms, "ok:false 但没有 why（契约：失败必须给中文原因）"
        return "SKIP", netms, "未命中但给了 why：%s" % why
    need(j, "ms", "num", issues)
    need(j, "src", "str", issues)
    cands = need(j, "candidates", "list", issues)
    if isinstance(cands, list):
        if not cands:
            issues.append("ok:true 但 candidates 为空（契约：未命中应 ok:false）")
        for i, c in enumerate(cands[:10]):
            if type(c) is not dict:
                issues.append("candidates[%d] 不是对象" % i)
                continue
            box = c.get("box")
            if type(box) is not list or len(box) != 4 or not all(type(x) in (int, float) for x in box):
                issues.append("candidates[%d].box 不是 4 个数字" % i)
            if type(c.get("score")) not in (int, float):
                issues.append("candidates[%d].score 不是数字" % i)
            if type(c.get("kind")) is not str:
                issues.append("candidates[%d].kind 不是字符串" % i)
    fr = j.get("focus_rect")
    if fr is not None and (type(fr) is not list or len(fr) != 4):
        issues.append("focus_rect 不是 4 元数组")
    need(j, "snapped", "bool", issues, optional=True)
    need(j, "window", "str", issues, optional=True)
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "%d 个候选，box 均为屏幕坐标 4 元组" % len(cands)


# ---------------------------------------------------------------- 4 spine
def check_spine():
    st, _h, body, netms = call("POST", "/api/spine", {"verb": "status", "args": {}}, timeout=90.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    need(j, "rc", "int", issues)
    need(j, "ms", "num", issues)
    data = need(j, "data", "dict", issues)
    need(j, "raw", "str", issues)
    if isinstance(data, dict):
        if okv is True and data.get("ok") is False:
            issues.append("ok:true 但 data.ok=false（契约：rc==0 且回执无 ok:false 才算 ok）")
        if okv is True and data.get("stopped") is True:
            issues.append("ok:true 但 data.stopped=true（契约：不得只信 rc）")
    if okv is False:
        why = j.get("why")
        if type(why) is not str or not why.strip():
            issues.append("ok:false 但没有 why")
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    if okv is False:
        return "SKIP", netms, "引擎回失败但字段齐全（ok:false 带 why）"
    return "PASS", netms, "status 回执字段齐全（rc=%r）" % j.get("rc")


# ------------------------------------------------- 4b 白名单 / 注入
def check_inject():
    marker = "PWNED%d" % (int(time.time()) % 100000)
    issues = []
    details = []
    safe = True
    # 先发无害探测：若 shell 拼接，会回显 marker
    cases = [
        ("status && echo %s" % marker, "动词白名单（shell 拼接）"),
        ("--x 1 && whoami", "动词白名单（命令串联）"),
        ("foobar", "动词白名单（未知动词）"),
    ]
    for verb, label in cases:
        try:
            st, _h, body, _ms = call("POST", "/api/spine", {"verb": verb, "args": {}}, timeout=20.0)
        except NetError as e:
            issues.append("%s：请求失败 %s" % (label, e))
            safe = False
            break
        j, err = as_json(body)
        injected = marker.encode() in body
        if st != 400:
            issues.append("%s：期望 HTTP 400，实得 %d%s"
                          % (label, st, "（回执含注入标记，命令疑似真的执行）" if injected else ""))
            safe = False
        else:
            if err:
                issues.append("%s：400 回执不是 JSON（%s）" % (label, err))
            else:
                if j.get("ok") is not False:
                    issues.append("%s：400 但 ok 不是 false" % label)
                why = j.get("why")
                if type(why) is not str or not why.strip():
                    issues.append("%s：400 但缺 why" % label)
        details.append("%s→HTTP %d" % (verb[:16], st))
    # 契约点名的危险载荷：只在前面都被 400 拒绝时才发
    if safe:
        for verb, label in (("click; rm -rf /", "危险拼接载荷"),
                            ("click && whoami", "&& 载荷")):
            try:
                st, _h, body, _ms = call("POST", "/api/spine", {"verb": verb, "args": {}}, timeout=20.0)
            except NetError as e:
                issues.append("%s：请求失败 %s" % (label, e))
                continue
            if st != 400:
                issues.append("%s（%r）：期望 HTTP 400，实得 %d" % (label, verb, st))
            details.append("%s→HTTP %d" % (verb[:16], st))
    else:
        details.append("危险载荷未测（前面的注入未被拦，避免触发真实命令）")
    # 参数级注入：status 的 --window 里塞 shell 片段，回执里不该出现 marker
    m2 = "PWNEDARG%d" % (int(time.time()) % 100000)
    try:
        st, _h, body, _ms = call("POST", "/api/spine",
                                 {"verb": "status", "args": {"--window": "x & echo " + m2}}, timeout=90.0)
        if m2.encode() in body:
            issues.append("args 参数被 shell 解释：回执里出现注入标记 %s" % m2)
        elif st != 200:
            issues.append("args 注入探测：status 期望 200，实得 %d" % st)
        details.append("args 注入→HTTP %d" % st)
    except NetError as e:
        issues.append("args 注入探测请求失败：%s" % e)
    if issues:
        return "FAIL", 0.0, "；".join(issues[:8])
    return "PASS", 0.0, "全部拒绝为 400 且带 why；" + "，".join(details)


# ---------------------------------------------------------------- 5 arcs
def check_arcs():
    st, _h, body, netms = call("GET", "/api/arcs", timeout=10.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        why = j.get("why")
        return "FAIL", netms, "接口失败：%s" % (why or "(无 why)")
    cnt = need(j, "count", "int", issues)
    arcs = need(j, "arcs", "list", issues)
    if isinstance(arcs, list):
        if type(cnt) is int and cnt != len(arcs):
            issues.append("count=%d 与 arcs 长度 %d 不符" % (cnt, len(arcs)))
        for i, a in enumerate(arcs[:200]):
            if type(a) is not dict:
                issues.append("arcs[%d] 不是对象" % i)
                continue
            if "name" in a and type(a["name"]) is not str:
                issues.append("arcs[%d].name 不是字符串" % i)
            if "steps" in a and type(a["steps"]) is not int:
                issues.append("arcs[%d].steps 不是整数" % i)
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "%d 条弧，字段类型正确" % len(arcs)


# ---------------------------------------------------------------- 6 logs
def check_logs():
    st, _h, body, netms = call("GET", "/api/logs?n=5", timeout=10.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        why = j.get("why")
        return "FAIL", netms, "接口失败：%s" % (why or "(无 why)")
    lines = need(j, "lines", "list", issues)
    if isinstance(lines, list):
        if len(lines) > 5:
            issues.append("n=5 却返回 %d 行" % len(lines))
        for i, x in enumerate(lines[:5]):
            if type(x) is not str:
                issues.append("lines[%d] 不是字符串" % i)
    # 上限 500
    st2, _h2, body2, _ms2 = call("GET", "/api/logs?n=600", timeout=10.0)
    j2, err2 = as_json(body2)
    if err2:
        issues.append("n=600：%s" % err2)
    else:
        l2 = j2.get("lines")
        if type(l2) is list and len(l2) > 500:
            issues.append("n=600 返回 %d 行，超契约上限 500" % len(l2))
        if type(l2) is not list:
            issues.append("n=600：lines 不是数组")
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "n=5 返回 %d 行；n=600 已按 500 上限截断" % len(lines)


# ---------------------------------------------------------------- 7 stats
def check_stats():
    st, _h, body, netms = call("GET", "/api/stats", timeout=15.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "HTTP %s：%s" % (st, err)
    issues = []
    if st != 200:
        issues.append("HTTP %d" % st)
    okv = need(j, "ok", "bool", issues)
    if okv is False:
        why = j.get("why")
        if type(why) is not str or not why.strip():
            return "FAIL", netms, "ok:false 但没有 why"
        return "SKIP", netms, "统计数据源缺失但给了 why：%s" % why
    total = need(j, "total", "int", issues)
    okc = need(j, "ok_count", "int", issues)
    rate = need(j, "rate", "num", issues)
    p50 = need(j, "ms_p50", "num", issues)
    p95 = need(j, "ms_p95", "num", issues)
    bk = need(j, "by_kind", "dict", issues)
    if type(total) is int and type(okc) is int and total > 0:
        if okc > total:
            issues.append("ok_count=%d > total=%d" % (okc, total))
        if type(rate) in (int, float) and abs(rate - okc / float(total)) > 0.02:
            issues.append("rate=%.3f 与 ok_count/total=%.3f 偏差 >0.02" % (rate, okc / float(total)))
    if type(rate) in (int, float) and not (0.0 <= rate <= 1.0):
        issues.append("rate=%r 不在 0..1" % rate)
    if type(p50) in (int, float) and type(p95) in (int, float) and p50 > p95:
        issues.append("ms_p50=%r > ms_p95=%r" % (p50, p95))
    if isinstance(bk, dict):
        for k, v in list(bk.items())[:50]:
            if type(v) is not dict:
                issues.append("by_kind[%s] 不是对象" % k)
                continue
            if type(v.get("total")) is not int or type(v.get("ok")) is not int:
                issues.append("by_kind[%s] 缺整数 total/ok" % k)
    if issues:
        return "FAIL", netms, "；".join(issues[:8])
    return "PASS", netms, "total=%r ok=%r rate=%.2f p50=%.0f p95=%.0f" % (total, okc, rate, p50, p95)


# ---------------------------------------------------------------- 8 stop
def check_stop():
    st, _h, body, netms = call("GET", "/api/health", timeout=8.0)
    j, err = as_json(body)
    if err:
        return "FAIL", netms, "/api/health 不可读，无法判断当前 STOP 状态：%s" % err
    cur = j.get("stop")
    if cur is True:
        return "SKIP", netms, "STOP 当前为 true（别人可能在用急停），不测 /api/stop，避免误删"
    st2, _h2, body2, _ms2 = call("POST", "/api/stop", {"on": False}, timeout=10.0)
    j2, err2 = as_json(body2)
    if err2:
        return "FAIL", netms, "HTTP %s：%s" % (st2, err2)
    issues = []
    if st2 != 200:
        issues.append("HTTP %d" % st2)
    okv = need(j2, "ok", "bool", issues)
    if okv is False:
        why = j2.get("why")
        issues.append("接口失败：%s" % (why or "(无 why)"))
    sv = need(j2, "stop", "bool", issues)
    if type(sv) is bool and sv is not False:
        issues.append('stop 期望 false，给 %r' % sv)
    if issues:
        return "FAIL", netms, "；".join(issues[:6])
    # 回读 health 确认没被打开
    st3, _h3, body3, _ms3 = call("GET", "/api/health", timeout=8.0)
    j3, err3 = as_json(body3)
    if not err3 and j3.get("stop") is not False:
        return "FAIL", netms, "回读 health.stop=%r，不是 false" % j3.get("stop")
    return "PASS", netms, '{"on":false} → stop:false，回读 health 一致'


# ---------------------------------------------------------------- 主流程
CHECKS = [
    ("GET", "/api/health", check_health),
    ("POST", "/api/shot", check_shot),
    ("POST", "/api/locate", check_locate),
    ("POST", "/api/spine", check_spine),
    ("POST", "/api/spine · 白名单/注入", check_inject),
    ("GET", "/api/arcs", check_arcs),
    ("GET", "/api/logs", check_logs),
    ("GET", "/api/stats", check_stats),
    ("POST / GET /api/stop", "/api/stop", check_stop),
]


def dwidth(s):
    import unicodedata
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def pad(s, w):
    return s + " " * max(0, w - dwidth(s))


def print_table(rows):
    heads = ["#", "接口", "方法", "结果", "耗时", "说明"]
    data = [[r["n"], r["api"], r["method"], r["status"], "%.0fms" % r["ms"], r["detail"]] for r in rows]
    widths = []
    for i, h in enumerate(heads):
        m = dwidth(h)
        for row in data:
            m = max(m, dwidth(str(row[i])))
        widths.append(m)
    print("  ".join(pad(h, widths[i]) for i, h in enumerate(heads)))
    print("  ".join("-" * widths[i] for i in range(len(heads))))
    for row in data:
        print("  ".join(pad(str(row[i]), widths[i]) for i in range(len(heads))))


def main():
    global BASE, PORT
    ap = argparse.ArgumentParser(description="脊髓面板接口契约验收")
    ap.add_argument("--base", default="http://127.0.0.1:8813")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    ap.add_argument("--no-inject", action="store_true", help="跳过白名单/注入探测")
    args = ap.parse_args()
    BASE = args.base.rstrip("/")
    PORT = urlparse(BASE).port or 80
    checks = [(m, p, f) for (m, p, f) in CHECKS if not (args.no_inject and "注入" in p)]

    # 先探活：连不上就直接「服务未启动」，不崩
    try:
        call("GET", "/api/health", timeout=5.0)
    except NetError as e:
        msg = "服务未启动：%s 连不上（%s）" % (BASE, e)
        print(msg)
        print("  启动：双击 面板\\启动面板.cmd 或 python <WORKSPACE>\\工具\\后台跑.py 工具\\界面反射\\面板\\服务.py")
        if args.json:
            print(json.dumps({"service": "down", "base": BASE, "error": str(e)}, ensure_ascii=False))
        return 2

    results = []
    for i, (method, path, fn) in enumerate(checks, 1):
        status, ms, detail = check_result(fn)
        results.append({"n": i, "api": path, "method": method, "status": status,
                        "ms": ms, "detail": detail})

    total_ms = sum(r["ms"] for r in results)
    npass = sum(1 for r in results if r["status"] == "PASS")
    nfail = sum(1 for r in results if r["status"] == "FAIL")
    nskip = sum(1 for r in results if r["status"] == "SKIP")

    if args.json:
        print(json.dumps({"base": BASE, "results": results,
                          "summary": {"pass": npass, "fail": nfail, "skip": nskip,
                                      "total_ms": round(total_ms, 1)},
                          "exit": 1 if nfail else 0}, ensure_ascii=False, indent=2))
    else:
        print("=" * 78)
        print(" 脊髓面板 · 接口契约验收   目标 %s" % BASE)
        print(" 契约 v1（2026-11-22 冻结）｜检查：字段齐全、类型正确、失败有 why")
        print("=" * 78)
        print_table(results)
        print("-" * 78)
        print("合计 %d 项：PASS %d ｜ FAIL %d ｜ SKIP %d ｜ 总耗时 %.0f ms"
              % (len(results), npass, nfail, nskip, total_ms))
        if nfail:
            print("\n失败明细：")
            for r in results:
                if r["status"] == "FAIL":
                    print("  #%d %s：%s" % (r["n"], r["api"], r["detail"]))
        if nskip:
            print("\n跳过说明：")
            for r in results:
                if r["status"] == "SKIP":
                    print("  #%d %s：%s" % (r["n"], r["api"], r["detail"]))
        print("\n结论：" + ("全部通过" if nfail == 0 else "有 %d 项未达契约" % nfail))
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
