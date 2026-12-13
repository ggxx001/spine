# 生成物，勿手改；源=工具/界面反射/视觉契约.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""视觉契约.py —— 三条视觉/OCR 出口的最小契约（2026-12-13，节点 locate-vision-three-outlets）

为什么要有它：同一个「识别这张图」的请求有三条出口，各带自己的超时、自己的失败表达、
自己的回执形状——上层只好为每条写一份兼容代码，判绿标准也各不相同：
  ① 子进程（一次性调 识屏.py / 视觉定位.py）
  ② 常驻服务（视觉进程.py 跑在 127.0.0.1:8812 的 POST /vision）
  ③ 模板专用通道（手眼.py 的 locate / locate_any / locate_best → 脊髓.py 子进程）

这里只做三件事，不做框架、不装模型、不连网：
  1) 超时只有一份：TIMEOUT_S（含子进程硬超时、引擎单次、常驻服务等就绪、HTTP 客户端）；
  2) 成功回执必有 {ok:true, boxes|text, ms, via}；
  3) 失败回执必有 {ok:false, why, cls}，cls ∈ CLS。
不改、不删任何现有字段；只补齐。缺字段时 fail-closed（不知道就按失败表达，不猜成功）。

这是叶子模块：只用标准库，谁都可以 import，它不 import 任何业务模块。
"""

import json
import os
import subprocess
import time

# 失败分类：只有这五个值。上层按 cls 决定重试/换窗口/报错，不用读中文 why。
CLS = ("timeout", "unreachable", "bad_shape", "not_found", "unknown")

# 超时单一来源（秒）。这里是唯一一处定义；调用方不许再写自己的魔法数。
# - ocr_engine：Windows OCR 单次识别轮询上限（识屏._ocr_windows）
# - ocr_cli / locate_cli：一次性子进程的硬超时（调用方杀进程用）
# - template：手眼.py 调 脊髓.py 做模板匹配/哈希的子进程硬超时（与 目标.py 的 120s 同量级）
# - worker_ready：常驻服务等模型就绪的上限（视觉进程 _SPEC.ready_wait_s 的默认值从这里取）
# - worker_http：HTTP 客户端等一次 /vision 回执的上限（反射服务 _vw_post 的 120s 同量级）
# - worker_probe：探活 /health 的上限
TIMEOUT_S = {
    "ocr_engine": 8.0,
    "ocr_cli": 20.0,
    "locate_cli": 20.0,
    "template": 120.0,
    "worker_ready": 30.0,
    "worker_http": 120.0,
    "worker_probe": 2.0,
}

# 识别阶段的默认预算（毫秒）：视觉定位.locate 的 budget_ms 默认值从这里取。
DEFAULT_BUDGET_MS = 2500

# 回执形状（自检/测试用，不是运行时校验器）。
SUCCESS_REQUIRED = ("ok", "ms", "via")
FAILURE_REQUIRED = ("ok", "why", "cls")


def _now_ms(t0):
    return int((time.time() - t0) * 1000)


def fail(cls, why, *, ms=None, via=None, **extra):
    """失败回执：{ok:false, why, cls}。cls 非法按 unknown（不抛，回执本身不能失败）。"""
    c = str(cls or "").strip().lower()
    if c not in CLS:
        c = "unknown"
    out = {"ok": False, "why": str(why or "未知失败"), "cls": c}
    if ms is not None:
        out["ms"] = int(ms)
    if via is not None:
        out["via"] = str(via)
    for k, v in extra.items():
        if k not in out:
            out[k] = v
    return out


def ok(via, ms=None, **extra):
    """成功回执骨架。boxes/text 由调用方补；这里只保证 ok/ms/via 三个键在。"""
    out = {"ok": True}
    if ms is not None:
        out["ms"] = int(ms)
    if via is not None:
        out["via"] = str(via)
    for k, v in extra.items():
        out[k] = v
    return out


def boxes_from(obj):
    """从任意一条出口的回执里取框：matches[].rect / items[].box / hits[].box / box。"""
    if not isinstance(obj, dict):
        return []
    out = []
    for m in (obj.get("matches") or []):
        if isinstance(m, dict) and m.get("rect"):
            out.append(list(m["rect"]))
    if out:
        return out
    for key in ("items", "hits"):
        for m in (obj.get(key) or []):
            if isinstance(m, dict) and m.get("box"):
                out.append(list(m["box"]))
    if out:
        return out
    b = obj.get("box")
    if isinstance(b, (list, tuple)) and len(b) >= 4:
        return [list(b[:4])]
    return []


def text_from(obj):
    """从回执里取可读文字：text → matches[].text → items[].text → hits[].text。"""
    if not isinstance(obj, dict):
        return None
    if obj.get("text"):
        return str(obj["text"])
    for key in ("matches", "items", "hits"):
        rows = obj.get(key) or []
        txt = [str(m.get("text")) for m in rows if isinstance(m, dict) and m.get("text")]
        if txt:
            return "\n".join(txt)
    return None


def cls_of_text(why):
    """按失败说明猜 cls——只在调用方没给 cls 时用；宁可 unknown，不硬套。"""
    s = str(why or "").lower()
    for k in ("超时", "timeout", "timed out", "未返回", "没回"):
        if k in s:
            return "timeout"
    for k in ("连不上", "连接被拒", "拒绝连接", "不可用", "未就绪", "没装", "加载失败",
              "unreachable", "refused", "connection", "not found 窗口", "找不到窗口"):
        if k in s:
            return "unreachable"
    for k in ("不是 json", "不是json", "json", "格式", "body", "参数", "区域太小", "字段"):
        if k in s:
            return "bad_shape"
    return "unknown"


def normalize(obj, *, via, ms=None, cls=None):
    """给任意一条出口的回执补齐契约字段；**不删任何现有键**。

    - 成功：保证 ok/ms/via 在，且 boxes 或 text 至少有一个键；
    - 失败：保证 ok:false/why/cls 在（why 依次取 why/err/error/reason）；
    - 传进来的 cls 优先于按文字猜。
    """
    if not isinstance(obj, dict):
        return fail("bad_shape", "回执不是 dict：%r" % (obj,), ms=ms, via=via, raw=repr(obj)[:200])
    out = dict(obj)
    if ms is not None:
        out.setdefault("ms", int(ms))
    else:
        out.setdefault("ms", int(out.get("ms") or 0))
    out.setdefault("via", via)
    if "ok" not in out:
        out["ok"] = bool(boxes_from(out) or text_from(out))
    if not out.get("ok"):
        _why = out.get("why") or out.get("err") or out.get("error") or out.get("reason")
        if not _why:
            _why = "没找到目标" if boxes_from(out) == [] else "未知失败"
        out.setdefault("why", str(_why))
        out.setdefault("cls", cls or cls_of_text(_why))
        if out["cls"] not in CLS:
            out["cls"] = "unknown"
        return out
    if "boxes" not in out:
        out["boxes"] = boxes_from(out)
    if "text" not in out:
        t = text_from(out)
        if t:
            out["text"] = t
    return out


def missing(obj):
    """回执缺哪些契约字段（测试/自检用）。成功看 boxes|text，失败看 why/cls。"""
    if not isinstance(obj, dict):
        return ["<not-a-dict>"]
    lack = []
    if obj.get("ok"):
        for k in SUCCESS_REQUIRED:
            if k not in obj:
                lack.append(k)
        if "boxes" not in obj and "text" not in obj:
            lack.append("boxes|text")
    else:
        for k in FAILURE_REQUIRED:
            if k not in obj:
                lack.append(k)
        if obj.get("cls") not in CLS:
            lack.append("cls∈%s" % (CLS,))
    return lack


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def parse_json_line(text):
    """从子进程输出里取最后一块 JSON（脚本可能先打人话再打 JSON）。取不到返回 (None, 尾巴)。

    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现）。
    改前只认「整行是一个 {…}」：视觉回执是 indent=2 多行 JSON，一行都匹配不上 →
    整条出口都判「回执不是 JSON」（cls=bad_receipt），契约测试里三个视觉动词长期靠
    单行紧凑输出的偶然性才绿。
    """
    tail = (text or "").strip()
    r = _解析回执(tail, expect="last")
    if r["ok"] and isinstance(r["data"], dict):
        return r["data"], tail[-200:]
    return None, tail[-200:]


def run_cli(argv, *, via, timeout_s, cwd=None):
    """一次性子进程出口的统一调用：超时/拉不起来/回执不是 JSON 都变成契约失败。

    不吞脚本自己给的字段：拿到 JSON 就原样返回（调用方再 normalize），只补 ms。
    """
    t0 = time.time()
    flags = 0x08000000 if os.name == "nt" else 0     # CREATE_NO_WINDOW：不弹黑框
    try:
        p = subprocess.run(list(argv), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=float(timeout_s), cwd=cwd,
                           creationflags=flags)
    except subprocess.TimeoutExpired:
        return fail("timeout", "子进程 %.1fs 未返回（%s）" % (float(timeout_s), os.path.basename(str(argv[0]))),
                    ms=_now_ms(t0), via=via, argv=[str(x) for x in argv][:6])
    except FileNotFoundError as e:
        return fail("unreachable", "子进程拉不起来：%s" % (e,), ms=_now_ms(t0), via=via)
    except OSError as e:
        return fail("unreachable", "子进程启动失败：%s" % (e,), ms=_now_ms(t0), via=via)
    blob = ((p.stdout or "") + ("\n" + p.stderr if p.stderr else "")).strip()
    obj, tail = parse_json_line(blob)
    if obj is None:
        return fail("bad_shape", "子进程没有输出 JSON（rc=%s）：%s" % (p.returncode, tail),
                    ms=_now_ms(t0), via=via, rc=p.returncode)
    obj.setdefault("ms", _now_ms(t0))
    obj.setdefault("rc", p.returncode)
    return obj


def http_post_json(url, body, *, timeout_s, token=None, via="worker"):
    """常驻服务出口的统一调用：连不上→unreachable，等不到→timeout，回执不是 JSON→bad_shape。

    不改连接方式（仍是 urllib 的一次 POST），只是把失败折成契约回执。
    """
    import urllib.error
    import urllib.request
    t0 = time.time()
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if token:
        req.add_header("X-Spine-Token", str(token))
    # 2026-12-13：本机回环请求不走系统代理——代理在时「端口没开」会被代理拖成 timeout，
    # 失败分类就从 unreachable 变成 timeout（探针实测 2010ms 才回）。空 ProxyHandler 关掉它。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=float(timeout_s)) as r:
            raw = r.read().decode("utf-8", "replace")
            code = int(getattr(r, "status", 200) or 200)
    except urllib.error.HTTPError as e:
        raw = ""
        try:
            raw = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        code = int(e.code)
        obj, _tail = parse_json_line(raw)
        if obj is None:
            return fail("bad_shape", "HTTP %d 回执不是 JSON：%s" % (code, raw[-160:]),
                        ms=_now_ms(t0), via=via, http=code)
        obj.setdefault("http", code)
        obj.setdefault("ms", _now_ms(t0))
        return obj
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        why = str(getattr(e, "reason", e))
        cls = "timeout" if ("timed out" in why.lower() or "超时" in why) else "unreachable"
        return fail(cls, "连不上 %s：%s" % (url, why[:160]), ms=_now_ms(t0), via=via)
    obj, tail = parse_json_line(raw)
    if obj is None:
        return fail("bad_shape", "HTTP %d 回执不是 JSON：%s" % (code, tail),
                    ms=_now_ms(t0), via=via, http=code)
    obj.setdefault("http", code)
    obj.setdefault("ms", _now_ms(t0))
    return obj
