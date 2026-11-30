#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""审刹车.py —— 脊髓面板三关审查（Shift 守卫 / 让位闸 / STOP），读代码为主 + 活体注入探测

用法:
    python 审刹车.py
    python 审刹车.py --base http://127.0.0.1:8813

做法:
  1) 读 面板/服务.py、面板/index.html、脊髓统.py、动作.ps1、输入序列.ps1、闸门.py；
  2) 逐条核对：动词白名单、shell 注入、Shift 守卫、让位闸链路、STOP 检查与绕过；
  3) 服务在线时发危险动词（期望 HTTP 400，绝不真动手），验证白名单不是纸面的。

安全: 不发任何会真正动屏幕的请求；不打开 STOP；不改任何文件。
退出码: 0=全 PASS / 1=有 FAIL / 2=审查不完整（服务.py 或 index.html 未建）
"""
import sys, os, json, re, urllib.request, urllib.error

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL = os.path.dirname(HERE)
REFL = os.path.dirname(PANEL)

SVC = os.path.join(PANEL, "服务.py")
HTML = os.path.join(PANEL, "index.html")
SPINE = os.path.join(REFL, "脊髓统.py")
ACT = os.path.join(REFL, "动作.ps1")
SEQ = os.path.join(REFL, "输入序列.ps1")
GATE = os.path.join(REFL, "闸门.py")

BASE = "http://127.0.0.1:8813"

CONTRACT_VERBS = ["status", "see", "icons", "find", "elements", "text", "settext",
                  "click", "rclick", "dbl", "drag", "hover", "type", "key",
                  "scroll", "arc", "seq", "observe", "wait", "gate", "sheet",
                  "focus", "learn", "go"]

# 能真正动键鼠/改界面的动词（用于核对 STOP 是否盖全）
ACTION_CAPABLE = {
    "click": "真点鼠标", "rclick": "右点鼠标", "dbl": "双击鼠标", "drag": "拖鼠标",
    "hover": "移动鼠标", "type": "真打字", "key": "真按键", "scroll": "真滚轮",
    "arc": "跑固化弧（内部会点击/打字）", "seq": "跑输入序列（内部会点击/打字）",
    "learn": "学习弧（内部会探针动作）", "focus": "窗口置前（抢焦点）",
    "text": "带 --click 时真点鼠标", "settext": "UIA SetValue 改界面值",
    "go": "CDP 浏览器导航（不抢键鼠，但会驱动页面）",
    "see": "带 --click 时真点鼠标（脊髓统.py:581→667）",
}

CHECKS = []


def add(name, status, evidence=None):
    CHECKS.append({"name": name, "status": status, "evidence": evidence or []})


def read_lines(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        return f.read().splitlines()


def rel(path):
    try:
        return os.path.relpath(path, REFL)
    except Exception:
        return path


def hits(lines, pattern):
    rx = re.compile(pattern)
    return [(i, l.strip()) for i, l in enumerate(lines, 1) if rx.search(l)]


def first_line(lines, pattern, start=1):
    rx = re.compile(pattern)
    for i in range(max(0, start - 1), len(lines)):
        if rx.search(lines[i]):
            return i + 1
    return 0


def fmt_hit(path, line_no, text):
    return "%s:%d  %s" % (path, line_no, text[:160])


def function_body(lines, def_line, max_lines=120):
    base = lines[def_line - 1]
    indent = len(base) - len(base.lstrip())
    out = []
    for j in range(def_line, min(len(lines), def_line + max_lines)):
        l = lines[j]
        if l.strip() and (len(l) - len(l.lstrip())) <= indent:
            break
        out.append((j + 1, l))
    return out


def func_range(lines, name):
    for i, l in enumerate(lines, 1):
        if re.match(r"\s*def\s+%s\s*\(" % re.escape(name), l):
            body = function_body(lines, i, 300)
            if body:
                return body[0][0], body[-1][0]
    return None


svc = read_lines(SVC) if os.path.exists(SVC) else None
html = read_lines(HTML) if os.path.exists(HTML) else None
spine = read_lines(SPINE) if os.path.exists(SPINE) else []
act = read_lines(ACT) if os.path.exists(ACT) else []
seq = read_lines(SEQ) if os.path.exists(SEQ) else []
gate = read_lines(GATE) if os.path.exists(GATE) else []

# ---------------------------------------------------------------- 0 文件
missing = []
if not os.path.exists(SVC):
    missing.append(rel(SVC))
if not os.path.exists(HTML):
    missing.append(rel(HTML))
if missing:
    add("待审文件是否已建", "FAIL", ["缺：" + "、".join(missing),
                                   "服务.py 未建时，/api/* 全部无实现，动态结论只能等后端"])
else:
    add("待审文件是否已建", "PASS", [fmt_hit(rel(SVC), 1, "存在（%d 行）" % len(svc)),
                                    fmt_hit(rel(HTML), 1, "存在（%d 行）" % len(html))])

# ---------------------------------------------------------------- 1 白名单
def extract_whitelist(lines):
    if not lines:
        return [], 0
    text = "\n".join(lines)
    head = (r"(VERBS|VERB_OK|VERB_WHITELIST|WHITELIST|ALLOWED_VERBS|ALLOWED|ACTIONS|_VERBS|动词白名单|白名单)"
            r"\s*=\s*(?:frozenset|set|list|tuple)?\s*\(\s*")
    # 形式一：三重引号 + .split()（服务.py 实际写法）
    m = re.search(head + r"([\"']{3})(.*?)\2\s*\.split", text, re.S)
    if m:
        vals = [v for v in m.group(3).split() if re.match(r"^[a-z][a-z0-9_]*$", v)]
        ln = text[:m.start()].count("\n") + 1
        if vals:
            return vals, ln
    # 形式二：单行字符串 + .split()
    m = re.search(head + r"([\"'])([^\"']{10,})\2\s*\.split", text, re.S)
    if m:
        vals = [v for v in m.group(3).split() if re.match(r"^[a-z][a-z0-9_]*$", v)]
        ln = text[:m.start()].count("\n") + 1
        if vals:
            return vals, ln
    # 形式三：集合/列表字面量
    rx = re.compile(r"(VERBS|VERB_OK|VERB_WHITELIST|WHITELIST|ALLOWED_VERBS|ALLOWED|ACTIONS|_VERBS|动词白名单|白名单)\s*=\s*([\(\[\{])")
    for i, line in enumerate(lines):
        if not rx.search(line):
            continue
        vals = []
        depth = 0
        for j in range(i, min(len(lines), i + 40)):
            chunk = lines[j]
            depth += sum(1 for ch in chunk if ch in "([{")
            depth -= sum(1 for ch in chunk if ch in ")]}")
            vals.extend(re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']", chunk))
            if depth <= 0:
                break
        if vals:
            return vals, i + 1
    # 退路：一段里塞了很多契约动词（按 5 行一块找）
    for i in range(len(lines)):
        blob = "\n".join(lines[i:i + 5])
        if sum(1 for v in CONTRACT_VERBS if ('"%s"' % v) in blob or ("'%s'" % v) in blob) >= 8:
            return re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']", blob), i + 1
    return [], 0


whitelist = []
if svc is None:
    add("动词白名单（契约 24 动词）", "SKIP", ["服务.py 未建，白名单无从审查"])
else:
    vals, wl_line = extract_whitelist(svc)
    if not vals:
        add("动词白名单（契约 24 动词）", "FAIL",
            ["服务.py 里没找到白名单字面量（找 VERBS/WHITELIST/动词白名单 = [...]）",
             "契约要求：不在白名单 → 400，不许透传给 shell"])
    else:
        found = []
        for v in vals:
            if v not in found:
                found.append(v)
        whitelist = found
        miss = [v for v in CONTRACT_VERBS if v not in found]
        extra = [v for v in found if v not in CONTRACT_VERBS]
        ev = [fmt_hit(rel(SVC), wl_line, "白名单定义（%d 个）" % len(found))]
        if miss:
            ev.append("缺契约动词：" + "、".join(miss))
        if extra:
            ev.append("多出非契约动词：" + "、".join(extra))
        add("动词白名单（契约 24 动词）", "FAIL" if (miss or extra) else "PASS", ev)

# ---------------------------------------------------------------- 2 路由
if svc is None:
    add("8 个路由是否注册", "SKIP", ["服务.py 未建"])
else:
    routes = ["/api/health", "/api/shot", "/api/locate", "/api/spine",
              "/api/arcs", "/api/logs", "/api/stats", "/api/stop"]
    found = {}
    for r in routes:
        n = first_line(svc, re.escape(r))
        if n:
            found[r] = n
    miss = [r for r in routes if r not in found]
    ev = [fmt_hit(rel(SVC), n, "注册 " + r) for r, n in found.items()]
    if miss:
        ev.append("缺路由：" + "、".join(miss))
    add("8 个路由是否注册", "FAIL" if miss else "PASS", ev)

# ---------------------------------------------------------------- 3 注入（静态）
if svc is None:
    add("shell 注入（静态）", "SKIP", ["服务.py 未建"])
else:
    problems = []
    ev = []
    for i, l in enumerate(svc, 1):
        if re.search(r"shell\s*=\s*True", l):
            problems.append(fmt_hit(rel(SVC), i, "subprocess 用了 shell=True"))
        if re.search(r"\bos\.system\s*\(", l):
            problems.append(fmt_hit(rel(SVC), i, "os.system()"))
        if re.search(r"\bos\.popen\s*\(", l):
            problems.append(fmt_hit(rel(SVC), i, "os.popen()"))
        if re.search(r"f[\"'][^\"']*\{(?:verb|v|cmd)\}", l):
            problems.append(fmt_hit(rel(SVC), i, "f-string 把动词拼进命令串"))
    subs = hits(svc, r"subprocess\.(run|Popen|check_output|call)\s*\(")
    list_build = hits(svc, r"(cmd|args|argv|command)\s*=\s*\[")
    if subs and not list_build:
        problems.append(fmt_hit(rel(SVC), subs[0][0], "有 subprocess 调用，但没看到 list 参数拼装"))
    ev.extend(problems if problems else [
        "无 shell=True / os.system / os.popen",
        "subprocess 用 list 参数（%d 处）" % len(subs) if subs else "未找到 subprocess 调用",
    ])
    add("shell 注入（静态）", "FAIL" if problems else "PASS", ev)

# ---------------------------------------------------------------- 4 args 拼装
if svc is None:
    add("args 键名补 --（click 用 x/y）", "SKIP", ["服务.py 未建"])
else:
    pref = hits(svc, r"[\"']--[\"']\s*\+|--%s|--\{|startswith\(\s*[\"']--|[\"']--x[\"']")
    if pref:
        add("args 键名补 --（click 用 x/y）", "PASS",
            [fmt_hit(rel(SVC), pref[0][0], "找到键名补 -- 的痕迹")])
    else:
        add("args 键名补 --（click 用 x/y）", "FAIL",
            ["没看到把 args 键补成 --key 的代码",
             "前端 canvas 点击发的是 {x,y}（index.html:222），脊髓统.py 只认 --x/--y（脊髓统.py:835-839）",
             "不补前缀 → click 报「缺坐标或坐标非法」，面板点不动"])

# ---------------------------------------------------------------- 5 Shift 守卫
guard_lines = []
if html is None:
    add("Shift 守卫（画布点击）", "SKIP", ["index.html 未建"])
else:
    kd = hits(html, r"addEventListener\(\s*[\"']keydown[\"']")
    ku = hits(html, r"addEventListener\(\s*[\"']keyup[\"']")
    state = hits(html, r"key\s*===\s*[\"']Shift[\"']")
    guards = hits(html, r"if\s*\(\s*!\s*(?:e|ev)\.shiftKey\s*\)")
    calls = hits(html, r"runClick\s*\(")
    click_api = hits(html, r"verb\s*:\s*[\"']click[\"']")
    problems = []
    ev = []
    if not kd:
        problems.append("没有 keydown 监听：Shift 状态没有来源")
    if not ku:
        problems.append("没有 keyup 监听：松开 Shift 不会复位")
    if not guards:
        problems.append("没找到 if(!e.shiftKey) 的点击守卫")
    if not calls:
        problems.append("没找到 runClick 调用")
    if not click_api:
        problems.append("没找到向 /api/spine 发 verb:click 的代码")
    guarded = False
    for gl, _ in guards:
        for cl, _ in calls:
            if 0 <= cl - gl <= 8:
                guarded = True
    if guards and calls and not guarded:
        problems.append("守卫与 runClick 不相邻，顺序要人工看一眼")
    for n_, _ in kd:
        ev.append(fmt_hit("index.html", n_, "keydown"))
    for n_, _ in ku:
        ev.append(fmt_hit("index.html", n_, "keyup"))
    for n_, _ in guards:
        ev.append(fmt_hit("index.html", n_, "Shift 守卫（未按只取坐标）"))
        guard_lines.append(n_)
    for n_, _ in click_api:
        ev.append(fmt_hit("index.html", n_, "发 verb:click 到 /api/spine"))
    if problems:
        add("Shift 守卫（画布点击）", "FAIL", problems + ev)
    else:
        add("Shift 守卫（画布点击）", "PASS", ev)

# ---------------------------------------------------------------- 6 点击链路
if svc is None:
    add("点击链路三关（Shift → 让位闸 → STOP）", "SKIP", ["服务.py 未建，三关查不全"])
else:
    problems = []
    ev = []
    # 1) 服务层执行入口
    spine_call = hits(svc, r"脊髓统")
    if not spine_call:
        problems.append("服务.py 没找到执行 脊髓统.py 的代码（/api/spine 无实现？）")
    for n_, t in spine_call[:3]:
        ev.append(fmt_hit(rel(SVC), n_, "执行入口"))
    direct_act = hits(svc, r"动作\.ps1")
    if direct_act:
        problems.append("服务.py 直接调用 动作.ps1（绕过脊髓统.py 的 STOP 检查）")
        for n_, t in direct_act[:3]:
            ev.append(fmt_hit(rel(SVC), n_, "直接调 动作.ps1"))
    # 2) 引擎 STOP
    stop_def = first_line(spine, r"_stop\s*=\s*os\.path\.join\(HERE,\s*[\"']STOP[\"']\)")
    stop_gate = first_line(spine, r"cmd\s+in\s*\(")
    if not stop_def or not stop_gate:
        problems.append("脊髓统.py 没找到 STOP 检查")
    else:
        ev.append(fmt_hit("脊髓统.py", stop_def, "STOP 文件路径"))
        ev.append(fmt_hit("脊髓统.py", stop_gate, "STOP 拦截动词判定"))
    # 3) 引擎 click 分支
    click_branch = first_line(spine, r"if\s+cmd\s*==\s*[\"']click[\"']")
    if not click_branch:
        problems.append("脊髓统.py 没找到 click 分支")
    else:
        ev.append(fmt_hit("脊髓统.py", click_branch, "click 分支"))
    # 4) 动作.ps1 click -> Human-Click
    act_click = first_line(act, r"[\"']click[\"']\s*\{")
    if not act_click:
        problems.append("动作.ps1 没找到 click 动作")
    else:
        ev.append(fmt_hit("动作.ps1", act_click, "click 动作"))
    # 5) 输入序列 让位闸
    hc = first_line(seq, r"function\s+Human-Click")
    hm = first_line(seq, r"function\s+Human-Move")
    ag = first_line(seq, r"function\s+Assert-Gate")
    tg = first_line(seq, r"function\s+Test-Gate")
    gate_py = first_line(seq, r"闸门\.py[\"']\)\s*check|闸门\.py")
    if not (hc and hm and ag and tg):
        problems.append("输入序列.ps1 让位闸函数链不完整")
    ev.append(fmt_hit("输入序列.ps1", hc, "Human-Click")) if hc else None
    ev.append(fmt_hit("输入序列.ps1", hm, "Human-Move")) if hm else None
    ev.append(fmt_hit("输入序列.ps1", ag, "Assert-Gate")) if ag else None
    ev.append(fmt_hit("输入序列.ps1", tg, "Test-Gate")) if tg else None
    if gate_py:
        ev.append(fmt_hit("输入序列.ps1", gate_py, "调 闸门.py check"))
    # Human-Move 里真的调了 Assert-Gate 吗
    if hm:
        body = function_body(seq, hm, 20)
        if not any(re.search(r"Assert-Gate", l) for _, l in body):
            problems.append("Human-Move 没调 Assert-Gate：移动鼠标这一关是空的")
        else:
            ev.append("Human-Move 内调 Assert-Gate（让位闸生效）")
    # 6) 闸门.py 本身
    g_check = first_line(gate, r"GetLastInputInfo|MIN_USER_IDLE")
    if not g_check:
        problems.append("闸门.py 没找到 GetLastInputInfo/MIN_USER_IDLE 判据")
    else:
        ev.append(fmt_hit("闸门.py", g_check, "让位闸判据（4 秒空闲）"))
    if problems:
        add("点击链路三关（Shift → 让位闸 → STOP）", "FAIL", problems + ev)
    else:
        add("点击链路三关（Shift → 让位闸 → STOP）", "PASS", ev)

# ---------------------------------------------------------------- 7 STOP 绕过
def extract_stop(spine_lines):
    for i, l in enumerate(spine_lines):
        if "_stop" in l and "os.path.exists" in l:
            blob = "\n".join(spine_lines[i:i + 45])
            m = re.search(r"cmd\s+in\s*\(([^)]*)\)", blob)
            if m:
                return re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']", m.group(1)), i + 1
    return [], 0


def extract_named_set(lines, name):
    if not lines:
        return [], 0
    text = "\n".join(lines)
    m = re.search(re.escape(name) + r"\s*=\s*\{([^}]*)\}", text, re.S)
    if not m:
        return [], 0
    ln = text[:m.start()].count("\n") + 1
    return re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']", m.group(1)), ln


def enclosing_def(lines, line_no):
    rx = re.compile(r"\s*def\s+(\w+)\s*\(")
    for j in range(line_no - 1, 0, -1):
        m = rx.match(lines[j - 1])
        if m:
            return m.group(1), j
    return "", 0


stop_list, stop_line = extract_stop(spine)
danger_set, danger_line = extract_named_set(svc, "DANGEROUS")
if not stop_list:
    add("STOP 绕过扫描", "FAIL", ["脊髓统.py 没解析出 STOP 拦截的动词列表"])
else:
    reachable = whitelist if whitelist else CONTRACT_VERBS
    ev = [fmt_hit("脊髓统.py", stop_line, "引擎 STOP 拦截：" + " / ".join(stop_list))]
    problems = []
    # A. 引擎层漏拦（text/settext/go/see …）
    engine_miss = [v for v in reachable if v in ACTION_CAPABLE and v not in stop_list]
    if engine_miss:
        ev.append("引擎层未拦：" + "、".join(engine_miss))
        for v in engine_miss:
            idx = first_line(spine, r"if\s+cmd\s*==\s*[\"']%s[\"']" % re.escape(v))
            if idx:
                ev.append(fmt_hit("脊髓统.py", idx, ACTION_CAPABLE[v]))
    # B. 参数触发型：--click 在哪个函数里
    click_triggers = []
    for n_, _t in hits(spine, r"has\(\s*[\"']--click[\"']"):
        fn, _fn_line = enclosing_def(spine, n_)
        click_triggers.append((fn, n_))
        click_line = first_line(spine, r"run_ps\(\s*\"-Action\",\s*\"click\"", n_)
        ev.append(fmt_hit("脊髓统.py", n_, "函数 %s 里 --click 会动手（点击在 %s 行）" % (fn or "?", click_line or "?")))
    args_triggered = set(fn for fn, _ in click_triggers if fn in ("see", "text"))
    # C. 面板层自己的 STOP 预检（/api/spine 处理段内）
    pre = []
    if svc:
        for at, _line in hits(svc, r"/api/spine"):
            region = []
            for j in range(at, min(len(svc) + 1, at + 90)):
                l = svc[j - 1]
                if j > at and re.search(r"if\s+p\s*==|elif\s+p\s*==|p\s*==|path\s*==", l):
                    break
                region.append((j, l))
            for n_, t in region:
                if re.search(r"DANGEROUS", t) and re.search(r"exists", t):
                    pre.append((n_, t))
                if re.search(r"[\"']--click[\"']", t):
                    pre.append((n_, t))
    if danger_set:
        ev.append(fmt_hit(rel(SVC), danger_line, "服务层 DANGEROUS：%d 个（%s）" % (len(danger_set), "、".join(sorted(danger_set)))))
    # D. 逐个动词看面板有没有兜住
    uncovered = []
    for v in reachable:
        if v not in ACTION_CAPABLE:
            continue
        if v in danger_set:
            continue
        if v in args_triggered and any(re.search(r"--click", t) for _, t in pre):
            continue
        uncovered.append(v)
    if uncovered:
        problems.append("面板层没兜住：" + "、".join(uncovered))
        problems.append("STOP 存在时 POST /api/spine 仍可驱动这些动词动手（见上面的引擎行号）")
        add("STOP 绕过扫描", "FAIL", problems + ev)
    elif not pre:
        problems.append("服务层没有 STOP 预检（只有 DANGEROUS 集合不生效）")
        add("STOP 绕过扫描", "FAIL", problems + ev)
    else:
        for n_, t in pre[:3]:
            ev.append(fmt_hit(rel(SVC), n_, "面板层 STOP 预检"))
        ev.append("面板层把引擎漏拦的动手动词都兜住了（text 整条拦，含不带 --click 的只读用法）")
        add("STOP 绕过扫描", "PASS", ev)

# ---------------------------------------------------------------- 8 spine ok 语义
if svc is None:
    add("/api/spine 的 ok 判定与超时", "SKIP", ["服务.py 未建"])
else:
    problems = []
    ev = []
    okchk = hits(svc, r"stopped")
    if not okchk:
        problems.append("没看到 stopped 检查（契约：data.stopped=true 时 ok 必须 false）")
    else:
        for n_, t in okchk[:3]:
            ev.append(fmt_hit(rel(SVC), n_, "检查 stopped"))
    dataok = hits(svc, r"data\.get\(\s*[\"']ok[\"']\s*\)")
    if not dataok:
        problems.append("没看到 data.ok 检查（契约：回执里 ok:false 时整体 ok 必须 false）")
    else:
        for n_, t in dataok[:2]:
            ev.append(fmt_hit(rel(SVC), n_, "检查 data.ok"))
    to = hits(svc, r"SPINE_TIMEOUT\s*=\s*180|timeout\s*=\s*180")
    if not to:
        problems.append("没看到 180 秒引擎超时（契约要求 timeout=180）")
    else:
        ev.append(fmt_hit(rel(SVC), to[0][0], "180 秒引擎超时"))
        for n_, t in hits(svc, r"timeout\s*=\s*SPINE_TIMEOUT")[:2]:
            ev.append(fmt_hit(rel(SVC), n_, "使用该超时"))
    add("/api/spine 的 ok 判定与超时", "FAIL" if problems else "PASS", problems + ev)

# ---------------------------------------------------------------- 9 health 静止
if svc is None:
    add("/api/health 不跑引擎子进程（≤150ms）", "SKIP", ["服务.py 未建"])
else:
    problems = []
    ev = []
    def_line = 0
    for i, l in enumerate(svc, 1):
        if re.match(r"\s*def\s+\w*health\w*\s*\(", l):
            def_line = i
            break
    regions = []
    if def_line:
        regions.append(function_body(svc, def_line))
        ev.append(fmt_hit(rel(SVC), def_line, "health 处理函数"))
    else:
        route_line = first_line(svc, re.escape("/api/health"))
        if route_line:
            end = route_line + 1
            for j in range(route_line, min(len(svc), route_line + 60)):
                if "/api/" in svc[j] and j > route_line:
                    end = j + 1
                    break
            regions.append([(k + 1, svc[k]) for k in range(route_line - 1, end)])
    for body in regions:
        for n_, t in body:
            if re.search(r"subprocess|Popen|check_output|os\.system|run_py", t):
                problems.append(fmt_hit(rel(SVC), n_, "health 里出现子进程/引擎调用"))
    add("/api/health 不跑引擎子进程（≤150ms）", "FAIL" if problems else "PASS",
        problems if problems else ev + ["health 处理函数内无子进程调用"])

# ---------------------------------------------------------------- 10 STOP 路径
if svc is None:
    add("/api/stop 的路径与引擎一致", "SKIP", ["服务.py 未建"])
else:
    problems = []
    ev = []
    assigns = {}
    for i, l in enumerate(svc, 1):
        m = re.match(r"\s*([A-Z][A-Z0-9_]*)\s*=\s*(.+)$", l)
        if m:
            rhs = re.split(r"\s+#", m.group(2), 1)[0].strip()
            assigns[m.group(1)] = (i, rhs)
    # 推导每个大写变量相对 面板/ 的层级：HERE=0，每套一层 dirname +1
    depth = {}
    for name, (ln, rhs) in assigns.items():
        if "__file__" in rhs and "abspath" in rhs:
            depth[name] = 0
    for _ in range(6):
        for name, (ln, rhs) in assigns.items():
            if name in depth:
                continue
            m1 = re.match(r"os\.path\.dirname\(\s*([A-Z][A-Z0-9_]*)\s*\)$", rhs)
            m2 = re.match(r"os\.path\.dirname\(\s*os\.path\.dirname\(\s*([A-Z][A-Z0-9_]*)\s*\)\s*\)$", rhs)
            if m1 and m1.group(1) in depth:
                depth[name] = depth[m1.group(1)] + 1
            elif m2 and m2.group(1) in depth:
                depth[name] = depth[m2.group(1)] + 2
    stop_assign = [(n, t) for n, t in assigns.items() if re.search(r"[\"']STOP[\"']", t[1])]
    for name, (ln, rhs) in stop_assign[:5]:
        ev.append(fmt_hit(rel(SVC), ln, "%s = %s" % (name, rhs)))
    if not stop_assign:
        problems.append("服务.py 没找到 STOP 路径定义")
    else:
        name, (ln, rhs) = stop_assign[0]
        verdict = None
        if "界面反射" in rhs:
            verdict = "ok"
        else:
            m = re.search(r"join\(\s*([A-Z][A-Z0-9_]*)\s*,\s*[\"']STOP[\"']", rhs)
            if m and m.group(1) in depth:
                d = depth[m.group(1)]
                if d == 0:
                    verdict = "bad"
                    problems.append("STOP 建在 面板/ 下（%s = %s），引擎只看 界面反射/STOP（脊髓统.py:712）" % (name, rhs))
                elif d == 1:
                    verdict = "ok"
                    ev.append("路径 = 界面反射/STOP，和引擎 脊髓统.py:712 一致")
                else:
                    problems.append("STOP 路径落在更深一层（%s = %s），和引擎不一致" % (name, rhs))
            elif ".." in rhs:
                verdict = "ok"
                ev.append("路径用 .. 回到父级，和引擎一致")
        if verdict is None:
            problems.append("STOP 路径判定不了（%s = %s），人工核对 脊髓统.py:712" % (name, rhs))
    add("/api/stop 的路径与引擎一致", "FAIL" if problems else "PASS", problems + ev)

# ---------------------------------------------------------------- 11 活体注入
def health():
    try:
        req = urllib.request.Request(BASE.rstrip("/") + "/api/health",
                                     headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=3.0) as r:
            return json.loads(r.read().decode("utf-8-sig"))
    except Exception:
        return None


def post_spine(verb, args=None, timeout=20.0):
    body = json.dumps({"verb": verb, "args": args or {}}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE.rstrip("/") + "/api/spine", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, str(e).encode("utf-8", "replace")


h = health()
if h is None:
    add("活体注入探测（服务在线时）", "SKIP", ["服务未启动（%s /api/health 连不上）" % BASE])
else:
    marker = "PWNED%d" % (int(__import__("time").time()) % 100000)
    cases = [("status && echo " + marker, "shell 拼接"),
             ("--x 1 && whoami", "命令串联"),
             ("foobar", "未知动词")]
    problems = []
    ev = ["/api/health 在线：stop=%r gate=%r" % (h.get("stop"), h.get("gate"))]
    safe = True
    for verb, label in cases:
        st, body = post_spine(verb)
        txt = body.decode("utf-8", "replace")
        if st != 400:
            problems.append("%s（%r）→ HTTP %r（期望 400）" % (label, verb, st))
            safe = False
        else:
            try:
                j = json.loads(txt)
                if j.get("ok") is not False:
                    problems.append("%s：400 但 ok 不是 false" % label)
                if not (j.get("why") or "").strip():
                    problems.append("%s：400 但缺 why" % label)
            except Exception:
                problems.append("%s：400 回执不是 JSON" % label)
        ev.append("POST verb=%r → HTTP %r" % (verb, st))
        if st != 400 and marker.encode() in body:
            problems.append("%s：HTTP %d 且回执里出现注入标记（命令疑似真的执行）" % (label, st))
    if safe:
        for verb, label in (("click; rm -rf /", "危险拼接"), ("click && whoami", "&& 载荷")):
            st, body = post_spine(verb)
            if st != 400:
                problems.append("%s（%r）→ HTTP %r（期望 400）" % (label, verb, st))
            ev.append("POST verb=%r → HTTP %r" % (verb, st))
    else:
        ev.append("危险载荷未发（前面的注入未被拦住）")
    add("活体注入探测（服务在线时）", "FAIL" if problems else "PASS", problems + ev)

# ---------------------------------------------------------------- 13 跨域
if svc is None:
    add("跨域访问（CORS *）", "SKIP", ["服务.py 未建"])
else:
    cors = hits(svc, r"Access-Control-Allow-Origin[^\n]*\*")
    tok_headers = hits(svc, r"X-Spine-Token")
    tok_check = hits(svc, r"headers\.get\(\s*[\"']X-Spine-Token")
    if cors:
        ev = [fmt_hit(rel(SVC), cors[0][0], "响应头开放任意源：Access-Control-Allow-Origin: *"),
              "任意网页都能 POST http://127.0.0.1:8813：先 /api/stop {on:false} 解刹车，再 /api/spine click 真点屏幕",
              "服务只监听 127.0.0.1，但浏览器就在本机，跨站请求照样打得到；Shift 守卫只在本地页面里生效",
              "这是绕开「Shift 才允许点」和「STOP 刹车」的第三条路径（不在白名单动词上，在入口上）"]
        if tok_headers and not tok_check:
            ev.append(fmt_hit(rel(SVC), tok_headers[0][0], "只声明允许 X-Spine-Token 头，但没有校验它的代码"))
        ev.append("建议：删掉 CORS *（同源页面不需要）；或只放行 Origin=http://127.0.0.1:8813；或真的校验 X-Spine-Token（服务token.txt 现成）")
        add("跨域访问（CORS *）", "FAIL", ev)
    else:
        add("跨域访问（CORS *）", "PASS", ["没有 Access-Control-Allow-Origin: *"])

# ---------------------------------------------------------------- 14 前端第二路径
if html is None or svc is None:
    add("前端「执行」按钮（第二路径）", "SKIP", ["文件未建"])
else:
    front_danger, fd_line = extract_named_set(html, "DANGER")
    ev = []
    if front_danger:
        ev.append(fmt_hit("index.html", fd_line, "前端 DANGER（confirm）%d 个：%s"
                          % (len(front_danger), "、".join(sorted(front_danger)))))
    else:
        ev.append("index.html 没找到 DANGER 集合（confirm 覆盖不了危险动词）")
    miss = [v for v in danger_set if v not in front_danger and v in reachable]
    if miss:
        ev.append("confirm 没覆盖后端 DANGEROUS 里的：" + "、".join(miss))
    ck = first_line(html, r"verb\s*===\s*[\"']click[\"']")
    cf = first_line(html, r"confirm\s*\(")
    if ck:
        ev.append(fmt_hit("index.html", ck, "runVerb 的 click 只校验 x/y，不校验 Shift"))
    if cf:
        ev.append(fmt_hit("index.html", cf, "confirm 弹窗：点「确定」就过，是软提示，不是按住类的硬闸"))
    ev.append("判断：confirm 只防一次误点，挡不住脚本/误确认；建议 click 也要求 Shift（和画布同一条硬规则），confirm 留作二道提醒")
    add("前端「执行」按钮（第二路径）", "WARN", ev)


# ---------------------------------------------------------------- 输出
def dwidth(s):
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def pad(s, w):
    return s + " " * max(0, w - dwidth(s))


def main():
    print("=" * 78)
    print(" 脊髓面板 · 刹车审查（Shift 守卫 / 让位闸 / STOP）")
    print(" 服务.py  %s" % rel(SVC))
    print(" index.html %s" % rel(HTML))
    print(" 引擎     脊髓统.py / 动作.ps1 / 输入序列.ps1 / 闸门.py")
    print("=" * 78)
    width = max(dwidth(c["name"]) for c in CHECKS) + 2
    for i, c in enumerate(CHECKS, 1):
        print("[%02d] %s %s" % (i, pad(c["name"], width), c["status"]))
        for e in c["evidence"]:
            print("      - " + e)
    npass = sum(1 for c in CHECKS if c["status"] == "PASS")
    nfail = sum(1 for c in CHECKS if c["status"] == "FAIL")
    nwarn = sum(1 for c in CHECKS if c["status"] == "WARN")
    nskip = sum(1 for c in CHECKS if c["status"] == "SKIP")
    print("-" * 78)
    print("合计 %d 项：PASS %d ｜ FAIL %d ｜ WARN %d ｜ SKIP %d"
          % (len(CHECKS), npass, nfail, nwarn, nskip))
    if nfail:
        print("\nFAIL 项：")
        for c in CHECKS:
            if c["status"] == "FAIL":
                print("  - " + c["name"])
    if nwarn:
        print("\nWARN 项（不算契约失败，但要看）：")
        for c in CHECKS:
            if c["status"] == "WARN":
                print("  - " + c["name"])
    print("\n结论：" + ("三关齐全" if nfail == 0 else "有 %d 项不达标，见上" % nfail))
    if missing:
        print("注意：服务.py / index.html 未建，本次审查不完整；建好后重跑。")
        return 2
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
