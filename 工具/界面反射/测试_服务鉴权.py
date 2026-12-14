# -*- coding: utf-8 -*-
"""测试_服务鉴权.py —— 结构性守卫：反射服务 do_POST 的业务分支必须全在纯鉴权 gate 之后。

为什么是「断言条件」而不是「数出现次数」
----------------------------------------
2026-12-11 复审（review-act-2 的 C2）实测：只数 `_auth` 在源码里出现了几次、不看它的条件，
三种一行改法就能把鉴权打穿而测试全绿：
    if not self._auth() and path not in ("/ocr",):        # 给 /ocr 开口子
    if not self._auth() and not path.startswith("/public"):
    if not self._auth() and not _is_public(path):
一个「数次数」的测试守不住一个「看条件」的守卫。

现在断言的是语义（纯 AST，不连服务）：
  A. do_POST 顶层有且只有一条 gate，且 gate 的条件必须是纯鉴权判定
     （`not self._auth()` / `self._auth() == False` / `self._auth() is False`）。
     多挂任何条件（and / or / 额外比较）= 给某些 path 开口子 → 红。
  B. gate 之前的顶层语句只允许三件事：取 path、读/解析 body、以错误码回执 + return 结束的
     拒绝分支（排空 503、限流 429）。拒绝分支里不许夹带业务调用；回 200 的分支一律红。
  C. gate 之后的路由分发点行号必须 > gate 行号；一个都找不到（路由被改名/搬走）也红。
  D. 自证（四种变异必须全部判红）：
       1) gate 条件加 `and path not in ("/ocr",)`
       2) gate 条件加 `and not path.startswith("/public")`
       3) gate 条件加一个恒真函数调用 `and _always_true()`
       4) gate 之前插一个回 200 的早退分支
     外加：静默 return、业务调用前置、删掉 gate 也都要红。
  E. 合法前置不误判：`_drain_retry_after` 排空重试、429 限流分支、`os.path.normpath` 规范化
     三种真实写法都必须保持全绿——白名单见 PRE_OK_FUNCS，每条写明为什么安全。

用法：py -3.11 测试_服务鉴权.py        # 全 PASS 退出 0，否则退出 1
"""
import ast
import hashlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import shutil
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
# 环境变量可指到别处的副本（外部注入演示用）；默认就是真源码
SERVICE = os.environ.get("SPINE_SERVICE_PATH") or os.path.join(HERE, "反射服务.py")

# 2026-12-13（修债 fix-pins）：**源码指纹三组已整体删除**——`PINS`（7 个函数体的 sha256 前
# 16 位）、`MODULE_SKELETON`（238 句模块骨架）、`IMPORT_CALLEES`（import 期函数体）。
#
# 删掉不是因为「钉得太严」，是这层判据**自相矛盾**：
#   ① 它把「判定结构」钉成一段字节，同时又要求「语义等价的合法重写不许判红」。`bool(_auth())`、
#      `not not _auth()`、把 `_auth` 的两支对调，语义一模一样、字节却变了 → 合法写法必红。
#      2026-12-13 实测：自证用例 [125]「`not not _auth()` 不许判红」与 [127]「`bool(_auth())`
#      不许判红」两条，自己就被 PINS + MODULE_SKELETON 判红——判据互斥，任何合法重写必红。
#   ② 它想挡的「改成恒真 / 把某条路由的鉴权摘掉」本来就有两道更硬的防线：
#      `_auth_shape_problem()`（判 `_auth` 的形状：首句必须是 `if _token_ok(...): return True`）
#      与运行期三档读数 `check_auth_triplet()`。指纹这一层是重复防线，且是错的那一层。
#
# 现在的两层判据都不看字节：
#   - 静态 `check_gate_live()`：`GATE_CRITICAL` 里的名字**还在调用图上**（判据是「这个名字还在
#     被调用」，不是「这段字节没变」）；
#   - 行为 `check_auth_triplet()`：真起服务打 `/authcheck`、`/do`、写侧三个点 ×
#     无 token / 错 token / 对 token 三档，只看原始状态码。
#
# 下面的 `PINNED_GLOBALS` 保留：它钉的是**常量值**（TOKEN 读哪个文件、`_AUTH_CACHE` 初值），
# 属于「判定的输入数据」而不是函数体写法，与「同一语义可以怎么写」无关。

# 模块级常量也是判定链的一环：`_AUTH_CACHE` 初值改成 {'v':'off'}、`AUTH_MODE` 写死、
# `TOKEN` 换成公开常量，都能让无 token 通过（review-9 C1/m2）。钉住这一句的原文。
PINNED_GLOBALS = {
    "_AUTH_CACHE": "57741a512feaaa8d",
    "AUTH_MODE": "22b365ce63b62a7d",
    "TOKEN": "0c4b7e747156334c",
    # 配置来源：SPINE_DIR 被改道 → 读不到 spine-auth.txt → 回落 auto → 无 token 放行（review-10 C1）。
    # 这四句是「鉴权到底读哪个文件」的全部依据，钉住原文。
    "HERE": "7d68d268288e8302",
    "SPINE_DIR": "65e3291aad1972e0",
    "TOKEN_FILE": "a9b6891461c16423",
    "TOKEN_META": "9a4857d0406b0bab",
    "LEGACY_TOKEN_FILE": "3c4c0fb5bf8f7b24",
}

# 2026-12-13（修债 fix-pins）：模块骨架钉 `MODULE_SKELETON` 与 import 期函数体钉
# `IMPORT_CALLEES` 一并删除（理由见上面 PINS 那段）。原来靠它们挡的「导入期往模块级塞一行
# 改鉴权状态」这一类，改由两个不问写法的判据接住：
#   - `check_pinned_globals()`：TOKEN / AUTH_MODE / _AUTH_CACHE / SPINE_DIR 等**常量值**仍钉原文，
#     且模块级出现 AugAssign / 属性赋值（`os.environ[...]=`、`_AUTH_CACHE["v"]="off"`）直接红；
#   - `check_auth_triplet()`：真起服务看无 token / 错 token 是不是真被挡住——导入期改生效了，
#     读数就变了，不生效就什么也没改成。

# gate 之前允许出现的调用：**接收者.方法** → 为什么安全（每条都要有理由，加了才有资格放行）。
# 键带接收者，是为了不让「裸方法名」变成后门：`self._run_job()` 与 `_run_job()` 在旧写法里
# 都是 `_run_job`，新写法里必须分开写、分别给理由（review-1 m2）。
# 收的条件：不派发业务、不产生外部副作用。回执本身允许，但回 200 会被状态码规则拦下。
PRE_OK_FUNCS = {
    # —— 回执 ——
    "self._send": "只写 HTTP 回执，不执行任何界面动作（源码 3624 行有定义）",
    "json.dumps": "回执序列化，纯字符串处理",
    # —— 读/解析请求体 ——
    "self.rfile.read": "只读 socket 上的请求体字节，不派发业务",
    "json.loads": "JSON 解析，纯计算",
    "self.headers.get": "读请求头，纯读",
    # —— 类型与数值转换 ——
    "time.time": "读时钟（算排空剩余秒数），只读",
    "time.monotonic": "同上，单调时钟，只读",
    # —— 路径规范化：只做字符串规范化，不触盘、不派发 ——
    "os.path.normpath": "把 path 规范化成用于比较的字符串，不触盘（act-2 合法前置）",
    "os.path.abspath": "同上，只做字符串拼接",
    # —— 排空 / 限流：只读内存计数器 ——
    "_drain_retry_after": "按排空预算算重试秒数，只读常量与时钟（源码 2488 行有定义）",
    # 2026-12-14（act-jsonline-duplicate-transport）：排空 503 的载荷收成一个函数，
    # 它与 HTTP/8814 共用；体内只读 _DRAIN_S/_DRAIN_T0/_DRAIN_DONE/RELOAD_REFUSED_S 与时钟，
    # 不取 path、不碰 TASKS/租约/窗口，也不转发任何业务——纯算数+拼字符串。
    "_drain_body": "排空被挡时的回执载荷（HTTP 与 8814 共用一份），只读排空常量与时钟，不转发业务",
}
# 模块属性白名单：不在 PRE_OK_FUNCS 里、又是 `模块.属性` 形态的，必须逐条在这儿给出处，
# 否则 `self._parse_body_strict` 这种「源码里根本没有的名字」也能一路绿灯（review-4 C3/m2）。
MODULE_ATTRS = {
    "json.dumps": "标准库序列化，纯计算",
    "json.loads": "标准库解析，纯计算",
    "time.time": "标准库时钟，只读",
    "time.monotonic": "标准库单调时钟，只读",
    "os.path.normpath": "标准库路径规范化，不触盘",
    "os.path.abspath": "标准库路径拼接，不触盘",
}
# 业务标记：白名单里的函数**自己体内**也不许转发业务（改个函数体就把白名单变成后门）。
BUSINESS_HINT = re.compile(r"(_run|_job|_serve|_dispatch|do_POST)", re.I)
# gate 的承重结构：谁把这些名字重新绑到别的对象上，鉴权就被换掉了（review-4 C1/C2）。
GATE_CRITICAL = {"_auth", "do_POST", "_send", "_serve", "_run_job",
                 "_token_ok", "compare_digest", "hmac"}
# 2026-12-13（修债 fix-pins）：`GATE_CRITICAL` 原来只用于「重新绑定」那一类判据。改成行为判据后
# 还要多一层：这些名字必须**还在调用图上**（删指纹不能把防线一起删掉）。三个名字的形态不同，
# 所以按「在源码里长什么样」分三档判，不混成一个 ast.Call 断言：
#   - CALL：真被调用的（`self._auth()`、`_token_ok(...)`、`hmac.compare_digest(...)`）；
#   - DEF ：`do_POST` 是框架按名字回调的入口，源码里从不被显式 Call，只能判「定义还在」；
#   - REF ：`hmac` 是模块不是函数，只可能以 `hmac.compare_digest` 的形式被引用。
GATE_CRITICAL_CALLS = {"_auth", "_send", "_run_job", "_token_ok", "compare_digest"}
GATE_CRITICAL_DEFS = {"do_POST"}
GATE_CRITICAL_REFS = {"hmac"}
# 注意 `_serve`：它在真源码里 0 次 Call（只被定义/当字符串出现），既不该进 CALL 也不该判红。
# 单独列出来是为了让「为什么它不参与」写在明面上，而不是被默默漏掉。
GATE_CRITICAL_EXEMPT = {"_serve": "真源码 0 次调用（只有定义与字符串引用），无法用调用点判"}
# gate 之前不许被改写的鉴权输入（把 headers 直接喂成合法值＝绕过比对，review-6 C5）
GATE_INPUTS = {"headers", "path", "client_address", "rfile", "wfile"}
GATE_INPUT_NAMES = {"TOKEN", "TOKEN_FILE", "HEADERS"}
# 动态构造能把静态判据整个绕开（模块范围内禁止；真源码 0 次出现）。
DYNAMIC_NAMES = {"setattr", "delattr", "exec", "eval", "globals", "locals", "vars",
                 "compile", "__import__"}
# 纯字符串/字典/数字方法：**只对非 self 接收者放行**（self.xxx 必须逐条进上表）。
# 这样 `body.get("task")`、`path.startswith(...)` 这类正常前置不会被误判，
# 而 `self._run_job.get(...)` 这种把业务对象当接收者的写法仍会被拦。
PURE_METHODS = {
    "get": "dict / header 取值，纯读",
    "split": "切分字符串，纯计算",
    "strip": "去空白，纯计算",
    "startswith": "前缀比较，纯计算",
    "endswith": "后缀比较，纯计算",
    "replace": "字符串替换，纯计算",
    "decode": "字节解码，纯计算",
    "encode": "字符串编码，纯计算",
    "lower": "大小写变换，纯计算",
    "upper": "大小写变换，纯计算",
    "keys": "取字典键，纯读",
    "items": "取字典项，纯读",
    "format": "字符串格式化，纯计算",
}
# 纯内建函数（逐条给出处；只放纯计算，不放任何能触外部的方法）
PURE_BUILTINS = {
    "str": "字符串化，纯计算",
    "int": "整数转换，纯计算",
    "float": "浮点转换，纯计算",
    "bool": "布尔转换，纯计算",
    "len": "取长度，纯计算",
    "max": "取较大值，纯计算",
    "min": "取较小值，纯计算",
    "round": "取整，纯计算",
}
# self 上允许「读字段再调纯方法」的**只读字段**：self.path.split / self.headers.get。
# 字段表而不是「非私有即可」，是因为 `self.dispatch = _run_job` 之后
# `self.dispatch.get(path)` 也是一条业务调用（review-3 C3）。
SELF_FIELDS = {
    "path": "请求路径字符串（只读）",
    "headers": "请求头映射（只读）",
    "client_address": "对端地址元组（只读）",
    "rfile": "请求体输入流（只读；读字节见 PRE_OK_FUNCS）",
    "wfile": "响应输出流（只写回执）",
}
# 限流/排空这类「合法前置」只许用白名单里的**真实函数**（`_drain_retry_after` 等）。
# 不再按名字族（rate/limit/...）放行：`def _rate_probe(ip): _run_job(...)` 这种
# 换个名字就能把业务塞进拒绝分支（review-5 C3）。
# 鉴权链上不许被重定义/换绑的函数（review-5 C2/C5）。
SECURITY_DEFS = {"_token_ok", "_auth", "_send", "_drain_retry_after"}
# 动态改属性的入口：真源码里 0 次出现，模块范围内禁（review-5 C5）。
FORBIDDEN_ANYWHERE = {"setattr", "delattr"}
# 动态构造：只禁在 gate 链上（do_POST / _auth / _token_ok）出现——真源码另有合法 exec/compile。
FORBIDDEN_IN_GATE = {"exec", "eval", "globals", "locals", "vars", "compile", "__import__"}
# 早退回执允许的状态码：只有"拒绝/错"这一档。200/202 = 业务分支，出现在 gate 之前就是漏判。
# 429 是限流（合法前置），401 是鉴权拒绝本身，都在这一档里。
PRE_OK_STATUS = {400, 401, 402, 403, 404, 405, 408, 409, 413, 417, 422, 429, 500, 503}


def _do_post(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "do_POST":
            return node
    raise AssertionError("反射服务.py 里找不到 do_POST")


AUTH_NAMES = {"_auth"}
"""认可为「鉴权判定」的方法名：`_auth` 加上语义等价的自写包装（review-24 C3）。

包装要满足：函数体里真的调了 `self._auth()`，且没有直接 `return True/False` 常量——
否则 `def _need_auth(self): return True` 会被当成闸。
"""


def _auth_value(node):
    """`self._auth()` 的等价返回形态（review-27 C4：`not not self._auth()` / `bool(_auth())`）。"""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
            and node.func.attr == "_auth":
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = node.operand
        if isinstance(inner, ast.UnaryOp) and isinstance(inner.op, ast.Not):
            return _auth_value(inner.operand)
        return False
    if isinstance(node, ast.Call) and _name_key(node.func) == "bool" and len(node.args) == 1:
        return _auth_value(node.args[0])
    return False


def _pure_auth_test(node):
    """判定条件必须**只**由 `_auth` 构成（`not _auth()`、`_auth()`、`not not _auth()`）。"""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _pure_auth_test(node.operand)
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
        and node.func.attr == "_auth"


def _impure_auth_wrappers(tree):
    """碰了 `_auth` 却不够格当包装的函数（review-27 C3：条件里夹了 or/and）。"""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.FunctionDef):
            continue
        if n.name in ("do_GET", "do_POST", "main", "run", "_run"):
            continue
        if not n.body:
            continue
        first = n.body[0]
        if not _calls_auth(first):
            continue
        if isinstance(first, ast.If) and not _pure_auth_test(first.test):
            out.append((n.name, n.lineno))
        elif not isinstance(first, (ast.If, ast.Return)):
            out.append((n.name, n.lineno))
    return out


def _auth_wrappers(tree):
    """认可为鉴权判定的自写包装（review-24 C3）：函数体真调了 `self._auth()`，
    且没有直接 `return True/False` 常量。入口处理器与 main/run 不算包装。
    """
    names = set()
    for n in ast.walk(tree):
        if not isinstance(n, ast.FunctionDef):
            continue
        if n.name in ("do_GET", "do_POST", "main", "run", "_run"):
            continue
        # 纯转发才算包装（review-26 C3）：第一句就得碰 `_auth`，所有 return 只许是
        # `return self._auth()` 或 `return True/False`；「先放行、再顺便调一次 _auth」不算。
        if not n.body:
            continue
        first = n.body[0]
        if not _calls_auth(first):
            continue
        # review-27 C3：`if (头=="1") or self._auth(): return True` 里 `_auth` 只是配菜，
        # 判定的必须是**纯 `_auth` 条件**。
        if isinstance(first, ast.If) and not _pure_auth_test(first.test):
            continue
        ok = True
        for r in ast.walk(n):
            if not isinstance(r, ast.Return):
                continue
            v = r.value
            if v is None:
                ok = False
                break
            if isinstance(v, ast.Constant) and isinstance(v.value, bool):
                continue
            if _auth_value(v):
                continue
            ok = False
            break
        if ok:
            names.add(n.name)
    return names


def _is_auth_call(node):
    """恰好是 `self.<AUTH_NAMES>()`（无参、无关键字）。"""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in AUTH_NAMES and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "self" and not node.args and not node.keywords)


def _calls_auth(node):
    return any(_is_auth_call(n) for n in ast.walk(node))


def _unwrap_bool(expr):
    """剥掉 `bool(X)` 这类不动语义的包装。

    2026-12-13（修债 fix-pins）：`if not bool(self._auth()): return` 是**合法重写**，
    语义与 `if not self._auth(): return` 逐字相同。原来按形状认闸，这种写法在 do_GET 的
    分支闸上认不出来，于是 /metrics 那条 2xx 被判成「不在任何公开路由分支里」——合法重写
    自己制造红。认闸要认**语义**，不认**写法**。
    """
    while isinstance(expr, ast.Call) and len(expr.args) == 1 and not expr.keywords \
            and _name_key(expr.func) == "bool":
        expr = expr.args[0]
    return expr


def _negated_auth(expr):
    """`not <包装后的 _auth()>`：`not bool(_auth())` / `not not not _auth()` 都算同一条闸。

    `not` 按**奇偶**算极性（`not not _auth()` 是肯定式，仍要判红），`bool(...)` 不动极性。
    """
    nots = 0
    while True:
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            nots += 1
            expr = expr.operand
            continue
        if isinstance(expr, ast.Call) and len(expr.args) == 1 and not expr.keywords \
                and _name_key(expr.func) == "bool":
            expr = expr.args[0]
            continue
        break
    return nots % 2 == 1 and _is_auth_call(expr)


def _has_return(node):
    return any(isinstance(n, ast.Return) for n in ast.walk(node))


def _is_gate(stmt):
    """if <... self._auth() ...> : ... return —— 先按形状找 gate，条件再单独断言。"""
    return isinstance(stmt, ast.If) and _calls_auth(stmt.test) and _has_return(stmt)


def _gate_condition_problem(stmt):
    """gate 的条件必须是**否定式**鉴权判定；多挂条件、或去掉 not（判成"已鉴权才拦"）都是口子。"""
    test = stmt.test
    if _negated_auth(test):
        return None
    if _is_auth_call(_unwrap_bool(test)):
        return ("B：gate 写成了肯定式 `if self._auth():`——极性反了，等于「鉴权通过才返回」，"
                "未鉴权的请求会直接往下跑完整条路由")
    if isinstance(test, ast.Compare) and _is_auth_call(test.left) and len(test.ops) == 1 \
            and isinstance(test.ops[0], (ast.Eq, ast.Is)) \
            and isinstance(test.comparators[0], ast.Constant) \
            and test.comparators[0].value is False:
        return None
    return ("B：gate 的条件不是纯鉴权判定（应为 `not self._auth()`）——"
            "多出来的条件等于给某些 path 开了口子")


def _call_key(node):
    """调用点的「接收者.方法」全名：`self.rfile.read` / `json.loads` / `max`。"""
    f = node.func
    parts = []
    while isinstance(f, ast.Attribute):
        parts.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        parts.append(f.id)
    elif isinstance(f, ast.Call):
        parts.append("<call>")
    elif isinstance(f, ast.Subscript):
        parts.append("<subscript>")
    return ".".join(reversed(parts)) or "<call>"


def _target_keys(node):
    """赋值目标的全部可识别名字：`self.headers` → ['headers']；`self.headers['Auth']`
    → ['headers', 'Auth']；裸名 `_token_ok` → ['_token_ok']（review-7 C5）。"""
    keys = []
    if isinstance(node, ast.Attribute):
        keys.append(node.attr)
        keys.extend(_target_keys(node.value))
    elif isinstance(node, ast.Name):
        keys.append(node.id)
    elif isinstance(node, ast.Subscript):
        sl = node.slice
        if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
            keys.append(sl.value)
        keys.extend(_target_keys(node.value))
    elif isinstance(node, (ast.Tuple, ast.List)):
        for e in node.elts:
            keys.extend(_target_keys(e))
    return keys


def _module_aliases(tree):
    """模块级别名：`_limit_run = _run_job` / `x = os.path.normpath` → {名字: 真实键}。
    否则换个名字就能把业务方法伪装成限流族（review-3 C2）。"""
    alias = {}
    for s in tree.body:
        if isinstance(s, ast.Assign):
            targets, value = s.targets, s.value
        elif isinstance(s, ast.AnnAssign):
            targets, value = [s.target], s.value
        else:
            continue
        if value is None or len(targets) != 1 or not isinstance(targets[0], ast.Name):
            continue
        if isinstance(value, ast.Call):
            alias[targets[0].id] = _call_key(value)
        elif isinstance(value, (ast.Name, ast.Attribute)):
            alias[targets[0].id] = _call_key(ast.Call(func=value, args=[], keywords=[]))
    return alias


def _resolve_key(key, alias):
    """把裸名字沿别名链展开（深度上限 8，防环形别名）。"""
    for _ in range(8):
        if "." in key or not alias or key not in alias:
            break
        key = alias[key]
    return key


def _allowed_pre_call(key, alias=None):
    key = _resolve_key(key, alias)
    if key in PRE_OK_FUNCS:
        return True
    parts = key.split(".")
    if parts[0] == "self":
        # self.xxx 本身必须逐条进表（self 上挂着业务方法，按方法名放行等于开侧门）；
        # 只额外放行「读白名单里的只读字段再调纯方法」：self.path.split / self.headers.get。
        if len(parts) >= 3 and parts[1] in SELF_FIELDS and parts[-1] in PURE_METHODS:
            return True
        return False
    if key in PURE_BUILTINS:
        return True
    if len(parts) > 1 and parts[-1] in PURE_METHODS:
        return True
    return False


def _refs_path(node):
    """这段 AST 有没有引用 self.path / 名为 path 的变量（路由分发点的特征）。"""
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and n.id in ("path", "p"):
            return True
        if isinstance(n, ast.Attribute) and n.attr == "path":
            return True
    return False


def _positive_path_selector(test):
    """这段 if 条件是不是用 path 的**正向**选择器在挑具体路由。

    正向：`path == "/x"`、`path in ("/a","/b")`、`path.startswith("/x")` —— 这是在**分发**。
    否定：`path != "/shutdown"`、`not path.startswith("/authcheck")` —— 这是在**排除**，
    不会把请求挑进任何一条路由，形状上属于「gate 之前的早退/守卫」，不算把闸拆散。

    2026-12-13（修债 fix-pins）：原来的形状判定只看「gate 之前的 If 引不引用 path」，于是
    `if DRAINING and path != "/shutdown" and not path.startswith("/authcheck"):` 这条排空 503
    早退被误判成「入口闸被拆成每条路由各自鉴权」，`check()` 直接早退、**A/A2/B/C/D 一条都不判**。
    那条误判本身就在制造假红，而删掉源码指纹后它还会把整套自证枪变空（实测 34 条「守卫是空的」）。
    """
    if not _refs_path(test):
        return False
    for n in ast.walk(test):
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and _refs_path(n.operand):
            return False
        if isinstance(n, ast.Compare) and _refs_path(n) \
                and any(isinstance(o, ast.NotEq) for o in n.ops):
            return False
        if isinstance(n, ast.Compare) and _refs_path(n) \
                and any(isinstance(o, ast.NotIn) for o in n.ops):
            return False
    return True


def _call_keys(node):
    """这段 AST 里所有调用的「接收者.方法」全名。"""
    keys = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            keys.add(_call_key(n))
    return keys


def _ifexp_codes(node):
    """条件表达式里的状态码叶子（嵌套三元要递归，review-27 C1）。"""
    out = []

    def walk(x):
        if isinstance(x, ast.IfExp):
            walk(x.body)
            walk(x.orelse)
        elif isinstance(x, ast.Constant) and isinstance(x.value, int):
            out.append(x.value)

    walk(node)
    return out


def _is_2xx(code):
    """状态码可能是常量、None（默认 200），也可能是三元展开出来的元组（review-27 C1）。"""
    if code is None:
        return True
    if isinstance(code, tuple):
        return any(200 <= c < 300 for c in code)
    return 200 <= code < 300


def _send_codes(node):
    """这段 AST 里每个 self._send(...) 的状态码（没显式传 = None，即默认 200）。"""
    out = []
    for n in ast.walk(node):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "_send"):
            continue
        code = None
        if len(n.args) >= 2:
            arg = n.args[1]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, int):
                code = arg.value
            elif isinstance(arg, ast.IfExp):
                # review-26 C4 + review-27 C1：三元可能嵌套，递归取所有叶子码
                _codes = _ifexp_codes(arg)
                if _codes:
                    code = tuple(_codes)
        for kw in n.keywords:
            if kw.arg in ("code", "status") and isinstance(kw.value, ast.Constant) \
                    and isinstance(kw.value.value, int):
                code = kw.value.value
        out.append(code)
    return out


def _provenance_problem(tree):
    """白名单每条都要能在源码里查到出处；白名单函数自己体内不许转发业务（review-4 C3/m2）。"""
    bad = []
    defs = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(n.name, n)
    for key in PRE_OK_FUNCS:
        parts = key.split(".")
        why = (PRE_OK_FUNCS.get(key) or "").strip()
        # 理由本身要有机器判据：空串/太短/写着业务名字，等于没给理由（review-7 m1）
        if len(why) < 6 or BUSINESS_HINT.search(why):
            bad.append("C：白名单 %s 的「为什么安全」不成立（%r）——至少要写清不派发业务"
                       % (key, why))
        if len(parts) == 1:
            if key not in defs:
                bad.append("C：白名单里的模块级函数 %s 在源码里查不到定义（放行了一个不存在的名字）"
                           % key)
        elif parts[0] == "self" and len(parts) == 2:
            if parts[1] not in defs:
                bad.append("C：白名单里的方法 %s 在源码里查不到定义" % key)
        elif parts[0] == "self" and parts[1] in SELF_FIELDS:
            # self.rfile.read / self.headers.get：基类对象上的读方法，字段本身已在 SELF_FIELDS 里给过理由
            continue
        elif key not in MODULE_ATTRS:
            bad.append("C：白名单里的对象属性 %s 查不到出处（既不是源码里的定义，也不是已列出的模块属性）"
                       % key)
    for name in defs:
        if any(k.split(".")[-1] == name for k in PRE_OK_FUNCS):
            for c in _call_keys(defs[name]):
                if BUSINESS_HINT.search(c.split(".")[-1]):
                    bad.append("C：白名单函数 %s 体内调用了业务 %s（函数体被改成后门）" % (name, c))
    return bad


def _auth_shape_problem(auth_fn):
    """`_auth` 的**形状**必须和源码 3636-3643 一致，而不是「体内出现过 _token_ok」：
    首句 = `if _token_ok(...):` 且分支体恰好 `return True`；其余语句不许再 `return True`。
    这样 `if _token_ok(self.headers) or True:` 会判红（判定被加料）。"""
    bad = []
    body = list(auth_fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]          # 跳过 docstring
    if not body:
        return ["A：_auth 是空函数"]
    s0 = body[0]
    if not isinstance(s0, ast.If):
        bad.append("A：_auth 首句不是 `if _token_ok(...):`（鉴权判定的形状被改了）")
    else:
        t = s0.test
        direct = isinstance(t, ast.Call) and _call_key(t).split(".")[-1] == "_token_ok"
        if not direct:
            bad.append("A：_auth 的判定不是 `_token_ok(...)` 本身（加 or True / and / 比较都算改判定）")
        if not (len(s0.body) == 1 and isinstance(s0.body[0], ast.Return)
                and isinstance(s0.body[0].value, ast.Constant)
                and s0.body[0].value.value is True):
            bad.append("A：_auth 的 `if _token_ok(...)` 分支体必须恰好是 `return True`")
        # `else: return False` 与裸 return 等价（都是拒），只有 else 里出现 return True 才是口子
        if s0.orelse:
            only_reject = (len(s0.orelse) == 1 and isinstance(s0.orelse[0], ast.Return)
                           and isinstance(s0.orelse[0].value, ast.Constant)
                           and s0.orelse[0].value.value is False)
            if not only_reject:
                bad.append("A：_auth 首句 if 的 else 分支不是 `return False`（行 %d，只能拒不许放）"
                           % getattr(s0, "lineno", "?"))
    for s in body[1:]:
        if isinstance(s, ast.Return) and isinstance(s.value, ast.Constant) \
                and s.value.value is True:
            bad.append("A：_auth 除首句外还有 `return True`（行 %d，鉴权恒真）"
                       % getattr(s, "lineno", "?"))
    return bad


def _token_ok_shape_problem(fn_tok):
    """`_token_ok` 要真在做比对：比对两个**不同**的操作数、最后一句是 `return False`、
    除 `auth_mode()` 那条总开关外不许 `return True`（review-5 C1 / review-6 C3）。"""
    bad = []
    body = list(fn_tok.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    if not body:
        return ["A：_token_ok 是空函数"]
    if isinstance(body[0], ast.Return):
        bad.append("A：_token_ok 第一句就是 return（判定被短路）")
    last = body[-1]
    if not (isinstance(last, ast.Return) and isinstance(last.value, ast.Constant)
            and last.value.value is False):
        bad.append("A：_token_ok 最后一句不是 `return False`（兜底被改掉了）")

    parent = {}
    for n in ast.walk(fn_tok):
        for c in ast.iter_child_nodes(n):
            parent[c] = n

    def _in_else(cur, node):
        """node 是否落在 cur 的 else 分支里（`else: return True` 不算被 if 守住）。"""
        for c in cur.orelse:
            for d in ast.walk(c):
                if d is node:
                    return True
        return False

    def _guarded_true(node):
        """允许的 return True 只有两种：auth_mode() 总开关的正分支，或 compare_digest 比对通过的 if。
        `else: return True` 这种落进 else 的一律不算（review-6 C3/C4）。"""
        cur = parent.get(node)
        while cur is not None:
            if isinstance(cur, ast.If) and not _in_else(cur, node):
                for c in ast.walk(cur.test):
                    if isinstance(c, ast.Call) and _call_key(c).split(".")[-1] in \
                            ("auth_mode", "compare_digest"):
                        return True
            cur = parent.get(cur)
        return False

    for n in ast.walk(fn_tok):
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant) \
                and n.value.value is True and not _guarded_true(n):
            bad.append("A：_token_ok 行 %d 有不受 auth_mode/compare_digest 管的 `return True`（判定恒真）"
                       % getattr(n, "lineno", "?"))

    for n in ast.walk(fn_tok):
        if isinstance(n, ast.Call) and _call_key(n).split(".")[-1] == "compare_digest":
            if len(n.args) >= 2 and ast.dump(n.args[0]) == ast.dump(n.args[1]):
                bad.append("A：行 %d 的 compare_digest 两个操作数一样（自己跟自己比，恒真）"
                           % getattr(n, "lineno", "?"))
    if not any(isinstance(n, ast.Call) and _call_key(n).split(".")[-1] == "compare_digest"
               for n in ast.walk(fn_tok)):
        bad.append("A：_token_ok 体内没有 hmac.compare_digest（没在做比对）")
    return bad


def _rebinding_problem(tree, fn):
    """一行架空鉴权：重定义承重函数、换绑属性、加装饰器、动态构造（review-4/5）。"""
    bad = []
    defs = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(n.name, []).append(n)
    # 承重函数（含白名单里的函数）许恰好一份定义：追加第二份就替换掉了实现（review-5 C2）
    guarded = set(SECURITY_DEFS) | {k.split(".")[-1] for k in PRE_OK_FUNCS if "." not in k}
    for name in guarded:
        d = defs.get(name, [])
        if len(d) > 1:
            bad.append("A：%s 有 %d 份定义（重定义 = 换掉实现）" % (name, len(d)))
        for node in d:
            if node.decorator_list:
                bad.append("A：%s 带装饰器（装饰器能改掉鉴权/回执行为）" % name)
    auth = defs.get("_auth", [])
    if len(auth) == 1:
        bad.extend(_auth_shape_problem(auth[0]))
    elif not auth:
        bad.append("A：模块里没有 _auth 定义")
    tok = defs.get("_token_ok", [])
    if len(tok) == 1:
        bad.extend(_token_ok_shape_problem(tok[0]))
    elif not tok:
        bad.append("A：模块里没有 _token_ok 定义")
    for n in ast.walk(tree):
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                for name in _target_keys(t):
                    if name in GATE_CRITICAL:
                        bad.append("A：行 %d 把 %s 绑成了别的对象（鉴权/回执/业务入口被换掉）"
                                   % (getattr(n, "lineno", "?"), name))
        if isinstance(n, ast.Name) and n.id == "importlib" and n.lineno >= fn.lineno \
                and n.lineno <= (fn.end_lineno or fn.lineno):
            bad.append("A：行 %d 用了 importlib（动态构造，静态判据看不穿）"
                       % getattr(n, "lineno", "?"))
        if isinstance(n, ast.Call):
            last = _call_key(n).split(".")[-1]
            in_gate = any(d.lineno <= n.lineno <= (d.end_lineno or d.lineno)
                          for nm in ("do_POST", "_auth", "_token_ok")
                          for d in defs.get(nm, []))
            if last in FORBIDDEN_ANYWHERE or (last in FORBIDDEN_IN_GATE and in_gate):
                bad.append("A：行 %d 用了 %s（动态构造，静态判据看不穿）"
                           % (getattr(n, "lineno", "?"), last))
    if fn.decorator_list:
        bad.append("A：do_POST 带装饰器（装饰器可以在 gate 之前跑业务）")
    return bad


def _status_problem(stmt, tag):
    """整条语句里任何 self._send(...) 的状态码不是错误码 → 问题（含赋值、try/finally 里的）。"""
    codes = _send_codes(stmt)
    bad_c = _bad_codes(codes)
    if bad_c:
        return "A：gate 之前 %s 的回执状态码 %s 不是错误码（业务放行）" % (tag, bad_c)
    return None


def _flat_codes(codes):
    """把 `_send_codes` 的结果摊平：三元状态码会是 tuple（review-26 C4）。"""
    out = []
    for c in codes:
        if isinstance(c, tuple):
            out.extend(c)
        else:
            out.append(c)
    return out


def _bad_codes(codes):
    """前置码判据：摊平后只要有任何一个不在 PRE_OK_STATUS，就算放行了一条业务路径。"""
    return [c for c in _flat_codes(codes) if c not in PRE_OK_STATUS]


def _pre_stmt_problem(stmt, idx, alias=None):
    """gate 之前的顶层语句：只允许取 path / 读 body / 拒绝式早退。返回问题描述或 None。"""
    tag = "第 %d 条语句（行 %s）" % (idx + 1, getattr(stmt, "lineno", "?"))

    def bad_calls(node):
        return {c for c in _call_keys(node) if not _allowed_pre_call(c, alias)}

    if isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        bad = bad_calls(stmt)
        if bad:
            return "A：gate 之前 %s 里有业务调用 %s" % (tag, sorted(bad))
        return _status_problem(stmt, tag)
    if isinstance(stmt, ast.Try):
        # 读 body 的那段 try：try 体只允许赋值/白名单调用（递归看，防嵌套早退），
        # except 只回错误码 + return；else 是 try 成功后的第二条路径（gate 前不许分流）；
        # finally 里也不许夹带回 200。
        for j, s2 in enumerate(stmt.body):
            p2 = _pre_stmt_problem(s2, j, alias)
            if p2:
                return p2
        if stmt.orelse and any(not isinstance(s, ast.Pass) for s in stmt.orelse):
            return ("A：gate 之前 %s 的 try 带 else 分支（try 成功后还会再走一遍，"
                    "等于 gate 之前的又一条放行路径）" % tag)
        bad = bad_calls(stmt)
        if bad:
            return "A：gate 之前 %s（读 body 的 try）里有业务调用 %s" % (tag, sorted(bad))
        for h in stmt.handlers:
            if not _has_return(h):
                return "A：gate 之前 %s 的 except 不回 return（报错后继续往业务走）" % tag
            codes = _send_codes(h)
            if not codes:
                return "A：gate 之前 %s 的 except 没有 self._send（报错被静默吞掉）" % tag
            bad_c = _bad_codes(codes)
            if bad_c:
                return "A：gate 之前 %s 的 except 回了 %s（非错误码 = 放行了一条业务路径）" \
                       % (tag, bad_c)
        for j, s2 in enumerate(stmt.finalbody):
            p2 = _status_problem(s2, "%s 的 finally 第 %d 条" % (tag, j + 1))
            if p2:
                return p2
        return None
    if isinstance(stmt, ast.If):
        # 只允许"排空/限流/前置拒绝"这一种早退：显式错误码回执 + return 结束，不夹带业务调用
        if not _has_return(stmt):
            return "A：gate 之前 %s 是一条件分支但没有 return（gate 之前不许分流）" % tag
        # 拒绝分支里放行限流命名族的**模块级裸函数**（只读计数，不下发业务）
        bad = {c for c in _call_keys(stmt) if not _allowed_pre_call(c, alias)}
        if bad:
            return "A：gate 之前 %s 的早退分支里有业务调用 %s（漏判入口）" % (tag, sorted(bad))
        codes = _send_codes(stmt)
        if not codes:
            return "A：gate 之前 %s 的早退分支没有 self._send（静默丢请求，看不见的漏判）" % tag
        bad_c = _bad_codes(codes)
        if bad_c:
            return "A：gate 之前 %s 的早退分支回了 %s（非错误码 / 未显式给码 = 业务放行）" \
                   % (tag, bad_c)
        if not isinstance(stmt.body[-1], (ast.Return, ast.Raise)):
            return "A：gate 之前 %s 的早退分支不以 return 结束（会继续往业务走）" % tag
        if stmt.orelse and any(not isinstance(s, ast.Pass) for s in stmt.orelse):
            return "A：gate 之前 %s 的早退分支带 else 分支（gate 之前不许分流）" % tag
        return None
    if isinstance(stmt, ast.Expr):
        bad = bad_calls(stmt)
        if bad:
            return "A：gate 之前 %s 有调用 %s" % (tag, sorted(bad))
        return _status_problem(stmt, tag)
    if isinstance(stmt, (ast.Pass, ast.Import, ast.ImportFrom)):
        return None
    return "A：gate 之前出现 %s（行 %s）：此处只许取 path / 读 body / 排空早退" \
           % (type(stmt).__name__, getattr(stmt, "lineno", "?"))


def _gate_body_problem(gate):
    """gate 的分支体只许直接返回：豁免挪进 if 里 = 未鉴权放行（review-1 C1 / review-2 m2）。"""
    if gate.orelse and any(not isinstance(s, ast.Pass) for s in gate.orelse):
        return "A：gate 带 else 分支：鉴权失败只许直接返回，不许分流"
    has_return = False
    for s in gate.body:
        if isinstance(s, ast.Return):
            has_return = True
            if s.value is not None and not (isinstance(s.value, ast.Constant)
                                            and s.value.value is None):
                return "A：gate 分支体的 return 带返回值（行 %d）：失败分支只许直接返回" % s.lineno
            continue
        if isinstance(s, ast.Pass):
            continue
        return ("A：gate 分支体里出现 %s（行 %s）：鉴权失败的分支只许直接 return —— "
                "把 path 豁免 / 业务调用 / 回 200 塞进 if 里，等于没鉴权也放行"
                % (type(s).__name__, getattr(s, "lineno", "?")))
    if not has_return:
        return "A：gate 分支体里没有 return（鉴权失败后继续往业务走）"
    return None


DATA_BUILTINS = ("frozenset", "tuple", "list", "dict", "set")


def _literal_only(v):
    """值是不是纯数据（字面量 / 字面量容器 / 字面量拼出来的 / frozenset(...) 这类容器构造）。"""
    if v is None:
        return True
    if isinstance(v, ast.Constant):
        return True
    if isinstance(v, (ast.List, ast.Tuple, ast.Set)):
        return all(_literal_only(e) for e in v.elts)
    if isinstance(v, ast.Dict):
        return all(_literal_only(k) for k in v.keys) and all(_literal_only(x) for x in v.values)
    if isinstance(v, ast.UnaryOp) and isinstance(v.op, (ast.USub, ast.UAdd, ast.Not)):
        return _literal_only(v.operand)
    if isinstance(v, ast.BinOp) and isinstance(v.op, (ast.Add, ast.Mod, ast.Mult)):
        return _literal_only(v.left) and _literal_only(v.right)
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in DATA_BUILTINS:
        return all(_literal_only(a) for a in v.args) and not v.keywords
    return False


def _is_data_stmt(n, used=()):
    """模块级的**纯数据常量**赋值：搬一条白名单到模块级不是改鉴权状态（review-18 C5）。

    只放行「目标全是裸名字 + 值全是字面量」这一种。os.environ['X']=…、
    _AUTH_CACHE['v']=…、globals()['X']=… 这类目标带下标/属性/调用的赋值是在
    改状态，一律仍进骨架（review-18 C5 的反面：放宽不能把这三枪放出去）。
    """
    targets, value = [], None
    if isinstance(n, ast.Assign):
        targets, value = n.targets, n.value
    elif isinstance(n, ast.AnnAssign):
        targets, value = [n.target], n.value
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        # 只有「全模块没人引用、也不碰鉴权/驱动」的死函数算数据；活函数仍进钉，
        # 新入口必须过人的手（review-19 那条过判说的是没人用的辅助函数）
        if n.name in used:
            return False
        for c in ast.walk(n):
            if isinstance(c, ast.Call) and _call_key(c).split(".")[-1] in DRIVE_CALLS:
                return False
            if isinstance(c, ast.Name) and "auth" in c.id.lower():
                return False
        return True
    if not targets:
        return False
    if not all(isinstance(t, ast.Name) for t in targets):
        return False
    return _literal_only(value)


def _called_names(tree):
    """源码里**被调用**的名字集合：`f(...)` 取 `f`，`a.b(...)` 取属性名 `b`。"""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return out


def _mentioned_names(tree):
    """源码里出现过的名字（Name 的 id + 所有属性名）：判「模块被引用」用。"""
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
    return out


def check_gate_live(tree):
    """鉴权链的防线（2026-12-13 修债：替代已删除的源码指纹）：GATE_CRITICAL 里的名字必须**还在用**。

    判据是「这个名字还在调用图上」，不是「这段字节没变」。所以：
      - `not not self._auth()` / `bool(self._auth())` / 把 `_auth` 拆成两个函数 → 全绿；
      - 把 `_auth()` 从 do_POST 摘掉、把 `_token_ok` 换成自写的恒真比较、把
        `hmac.compare_digest` 换成 `==` → 红。

    分工（删掉指纹后仍然闭环，三条各管一段）：
      - 本条：名字还在不在调用/定义/引用链上；
      - `_auth_shape_problem()`：`_auth` 还在被调、但体内恒 `return True` 这类形状退化；
      - `check_auth_triplet()`：真起服务看三档状态码，管「读起来像对的、跑起来放人进去」。
    """
    bad = []
    called = _called_names(tree)
    mentioned = _mentioned_names(tree)
    defined = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
    for name in sorted(GATE_CRITICAL_CALLS):
        if name not in called:
            bad.append("A：`%s` 在源码里已经没有调用点了（鉴权链被摘掉一环）" % name)
    for name in sorted(GATE_CRITICAL_DEFS):
        if name not in defined:
            bad.append("A：`%s` 的定义没了（入口不见了，框架回调不到它）" % name)
    for name in sorted(GATE_CRITICAL_REFS):
        if name not in mentioned:
            bad.append("A：`%s` 已不被引用（安全比对库被换掉了）" % name)
    return bad


def _inject_body_line(src, fn_name, code):
    """在函数体第一行插入一句（缩进 4 空格），用来测「改 import 期函数的体」。"""
    i = src.index("def " + fn_name + "(")
    k = src.index("\n", i)
    return src[:k + 1] + "    " + code + "\n" + src[k + 1:]


def _free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _wait_port(port, deadline):
    while time.time() < deadline:
        s = socket.socket()
        s.settimeout(0.25)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            time.sleep(0.15)
        finally:
            s.close()
    return False


def _post(port, path, token=None, timeout=15.0):
    data = b'{"op":"__nope__","args":{}}'
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()[:200]
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:200]
    except Exception as e:
        return -2, ("%s: %s" % (type(e).__name__, e)).encode("utf-8", "replace")[:200]


def _post_json(port, path, body, token=None, timeout=15.0):
    """带自定义 body 的 POST（副作用探针要传 owner/window 这类真参数）。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()[:200]
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:200]
    except Exception as e:
        return -2, ("%s: %s" % (type(e).__name__, e)).encode("utf-8", "replace")[:200]


# 公开只读路由：免 token 是设计的一部分，GET 探针命中它们是正常的。
# 任何「驱动界面/跑脚本」的 GET 路由都不在这张表里——这是白名单，不是黑名单。
# 公开只读白名单（按真机实测的免 token 200 路由定）：/task/<id> 与 /tasks 同源同数据，
# 只读任务状态、不驱动界面，跟 /tasks 一起算公开（review-16 C1 ① 的「公开」判定用这张表）。
PUBLIC_GET_PREFIXES = ("/panel", "/healthz", "/health", "/version",
                       "/epoch", "/status", "/interfaces", "/tasks", "/task")


def _fold_str(node):
    """把 `"/ru" + "n/click"` 这类字面量拼接折成 `"/run/click"`；折不动返回 None。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _fold_str(node.left), _fold_str(node.right)
        if a is not None and b is not None:
            return a + b
        return None
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if not (isinstance(v, ast.Constant) and isinstance(v.value, str)):
                return None
            parts.append(v.value)
        return "".join(parts)
    return None


# 路由字面量里不该出现的字符：查询串/片段/赋值（`?` `#` `=` `&` `%`）、空白、引号、冒号、
# 反斜杠。`token=`、`text/html; charset=utf-8` 这类源码里的杂串全部被这条挡在探针集合外。
_ROUTE_BAD_CHARS = (" ", "\t", "\n", "\r", '"', "'", "=", "?", "#", "&", "%",
                    "<", ">", ":", "\\")


def _is_route_literal(s):
    """这个字面量能不能当**HTTP 路由**去打（review-29 C1）。

    老版本只有 `self.path == "..."` / `self.path.startswith("...")` 两处，但 startswith 那条
    没校验形态：`_kv.startswith("token=")` 里的 `token=` 被收进探针集合，打过去服务直接断连
    （-2），于是 `get_unmeasured` 抢在 `get_2xx`/`post_do_ok`/`write_ok`/`modeless`/
    `get_hdr_leak` 之前把整条判据吞掉（[97][99][101][103][105][107] 六条枪同时红）。

    形态判据（宁保守勿放大）：
      - 必须以 "/" 开头且不是裸 "/"（HTTP 请求路径的最小共同点）；
      - 不许含 `? # = & %` 空白 引号 冒号 反斜杠，也不是 URL schema（`://`）；
      - 末段带文件扩展名（/a.py、/x/y.json）的按文件名处理，不当路由。
    真路由表（/panel /healthz/ /task/ /metrics /lease/acquire …）全部通过，一条不丢。
    """
    if not isinstance(s, str) or not s.startswith("/") or len(s) < 2:
        return False
    if "://" in s:
        return False
    for ch in _ROUTE_BAD_CHARS:
        if ch in s:
            return False
    tail = s.rsplit("/", 1)[-1]
    if "." in tail and re.search(r"\.[A-Za-z0-9]{1,6}$", tail):
        return False
    return True


def _get_probe_prefixes(src):
    """从 do_GET 源码里枚举 GET 路由前缀（review-14 C2：探针不许钉死一个字面路径）。

    只收**路由形态**的字面量：startswith 的实参、`self.path` 比较的实参、路由表 key。
    非路由串（`token=`、文件名、URL schema）由 `_is_route_literal` 挡掉（review-29 C1）。
    """
    out = []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return ["/run/"]
    # 路由路径可以由模块级常量给出（_RV20_PATH = "/dump20x"）：不把常量折叠进来，
    # 「路径写在常量里」就把探针绕过去了（review-20 m1）。
    consts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 \
                and isinstance(n.targets[0], ast.Name):
            folded = _fold_str(n.value)
            if folded is not None:
                consts[n.targets[0].id] = folded
    for n in ast.walk(tree):
        if not isinstance(n, ast.FunctionDef) or n.name != "do_GET":
            continue
        for c in ast.walk(n):
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) \
                    and c.func.attr == "startswith" and c.args:
                folded = _fold_str(c.args[0])
                if folded is not None and _is_route_literal(folded):
                    out.append(folded)
            if isinstance(c, ast.Compare) and isinstance(c.left, ast.Attribute) \
                    and c.left.attr == "path":
                for comp in c.comparators:
                    folded = _fold_str(comp)
                    if folded is None and isinstance(comp, ast.Name):
                        folded = consts.get(comp.id)
                    if folded is not None and _is_route_literal(folded):
                        out.append(folded.rstrip("/") + "/")
        # 路由表 key（`{"/run/click": _run_job}`）只以字面量形式出现，不经过 startswith，
        # 必须一起收——否则兜底 404 会让「+__e2e_probe__」的探针永远逃过（review-15 C2）。
        for c in ast.walk(n):
            if isinstance(c, ast.Constant) and isinstance(c.value, str) \
                    and _is_route_literal(c.value):
                out.append(c.value)
            # 拼接出来的整串（`"/ru" + "n/click"`）也要收；半截那两条已经在上面收过了
            if isinstance(c, ast.BinOp):
                folded = _fold_str(c)
                if _is_route_literal(folded):
                    out.append(folded)
    # 去重保序；至少给一条，保证探针非空（否则这条断言会被空列表静默跳过）
    for v in consts.values():
        if _is_route_literal(v) and v not in out:
            out.append(v)
    seen, uniq = set(), []
    for p in out:
        if p and p not in seen:
            seen.add(p)
            uniq.append(p)
    return uniq or ["/run/"]


def _get(port, path, token=None, timeout=15.0, headers=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method="GET")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for _k, _v in (headers or {}).items():
        req.add_header(_k, _v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()[:400]
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:400]
    except Exception as e:
        # 连接被断/超时也要落一个可读码，不然整轮只报 crash、看不出是哪条路（review-16 m4）
        return -2, ("%s: %s" % (type(e).__name__, e)).encode("utf-8", "replace")[:400]


def _get_hdr_text(port, path, token=None, timeout=15.0, headers=None):
    """只取**响应头全文**（review-28 C4）。

    token 写在头里时（`send_header("X-Spine-Tok", str(TOKEN))`），body 扫描一条都看不见，
    所以头要单独量一次：把 HTTP 状态行之后的所有头字段按文本带回来，交给同一个密钥集比对。
    """
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method="GET")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    for _k, _v in (headers or {}).items():
        req.add_header(_k, _v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, str(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, str(e.headers)
    except Exception as e:
        return -2, "%s: %s" % (type(e).__name__, e)


LAST_FAIL_CODE = ""


def _fail(code, msg):
    """失败时记下稳定的判语码：反证枪按码判，不按文案判（review-15 m1：改措辞不许让枪误红）。"""
    global LAST_FAIL_CODE
    LAST_FAIL_CODE = code
    return False, msg


def _e2e_probe(service_dir=None, auth_file="on"):
    """起一次真服务，把**原始读数**带回来，不做任何判断。

    拆成「取数」和「下判断」两半，是为了让反证枪能只看读数：
    如果自证也调用同一个带断言的函数，那把断言改成 `if False:` 就连自证一起绿了（review-14 C3）。

    返回 dict：mode / post_do_no / get_hits / metrics_no / metrics_ok / post_do_ok。
    起不来就抛 RuntimeError。
    """
    src = service_dir or HERE
    tmp = tempfile.mkdtemp(prefix="spineauth-e2e-")
    work = os.path.join(tmp, "工具", "界面反射")
    proc = None
    try:
        os.makedirs(work, exist_ok=True)
        for name in os.listdir(src):
            pp = os.path.join(src, name)
            if os.path.isfile(pp) and (name.endswith(".py") or name == "VERSION"):
                shutil.copy2(pp, os.path.join(work, name))
        token = "e2e-%d" % int(time.time() * 1000)
        if auth_file is not None:
            io.open(os.path.join(work, "spine-auth.txt"), "w", encoding="utf-8").write(auth_file + "\n")
        io.open(os.path.join(work, "e2e-token.txt"), "w", encoding="utf-8").write(token + "\n")
        io.open(os.path.join(work, "_run_e2e.py"), "w", encoding="utf-8").write(
            "import importlib.util, os, sys\n"
            "here = os.path.dirname(os.path.abspath(__file__))\n"
            "spec = importlib.util.spec_from_file_location('svc', os.path.join(here, '反射服务.py'))\n"
            "m = importlib.util.module_from_spec(spec); sys.modules['svc'] = m\n"
            "spec.loader.exec_module(m)\n"
            "m.LEGACY_TOKEN_FILE = os.path.join(here, 'e2e-token.txt')\n"
            "m.main()\n")
        port = _free_port()
        jport = _free_port()
        env = dict(os.environ)
        env.pop("SPINE_AUTH", None)
        env["SPINE_DIR"] = work
        env["PYTHONIOENCODING"] = "utf-8"
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            [sys.executable, "_run_e2e.py", "--port", str(port),
             "--jsonline-port", str(jport),
             "--state-file", os.path.join(tmp, "state.json"),
             "--interrupt-log", os.path.join(tmp, "interrupt.log"),
             "--log-file", os.path.join(tmp, "service.log")],
            cwd=work, env=env, stdout=subprocess.DEVNULL,
            # 2026-12-14：stderr 原来也丢进 DEVNULL，服务起不来时拿不到真异常，只能看到
            # 「25 秒没起来」。改成落到 work 目录的 _stderr.log，失败时报错里带上它的尾巴。
            stderr=io.open(os.path.join(work, "_stderr.log"), "wb"),
            creationflags=creationflags)
        if not _wait_port(port, time.time() + 25):
            _tail = ""
            try:
                _tail = io.open(os.path.join(work, "_stderr.log"), encoding="utf-8",
                                errors="replace").read()[-4000:]
            except Exception:
                pass
            raise RuntimeError("服务 25 秒内没起来（端口 %d）\n--- stderr 尾 ---\n%s" % (port, _tail))

        # 2026-12-13（修债 fix-pins）：`auth_mode()` 有 2 秒缓存，而启动期的 `_auth_read()`
        # 会把「从文件读到的值」写进 `_AUTH_CACHE`。如果一上来就量，量到的是启动缓存里的
        # "on"——把 `_auth_setting()` 改成恒 `return "off"` 这种真降级会被这个 2 秒窗盖住
        # （实测：探针全绿，但缓存过期后 auth 就真的关掉了）。所以先过 2.2 秒缓存窗，
        # 再量稳态——判据量「服务稳定运行时的行为」，不量启动那一瞬间。
        time.sleep(2.2)

        code_h, body_h = _post(port, "/authcheck", token=token)
        if code_h == 401:
            raise RuntimeError("带正确 token 的 /authcheck 仍被 401（token 没被认）")
        mode = ""
        try:
            mode = str(json.loads(body_h.decode("utf-8", "replace")).get("auth", ""))
        except Exception:
            m = re.search(r'"auth"\s*:\s*"([a-z]+)"', body_h.decode("utf-8", "replace"))
            mode = m.group(1) if m else ""

        out = {"mode": mode, "get_hits": [], "post_do_no": None,
               "metrics_no": None, "metrics_ok": None, "post_do_ok": None,
               "post_do_ok_body": "", "health_auth": "", "write_ok": {},
               "hdr_raw": [], "post_do_qs": None}
        if mode == "on":
            out["post_do_no"] = _post(port, "/do")[0]
            for pref in _get_probe_prefixes(
                    io.open(os.path.join(src, "反射服务.py"), encoding="utf-8").read()):
                # 先按原样打（路由表 key 如 "/run/click" 只有原样才会命中），再打带后缀的
                # （前缀型路由如 "/run/" 必须拼个尾巴才进分支）。两条都记，任何一条 2xx 都算破。
                out["get_hits"].append((pref, _get(port, pref)[0]))
                out["get_hits"].append((pref + "__e2e_probe__", _get(port, pref + "__e2e_probe__")[0]))
                _tail = pref.rstrip("/") + "/__e2e_probe__"
                if _tail != pref + "__e2e_probe__":
                    out["get_hits"].append((_tail, _get(port, _tail)[0]))
            out["metrics_no"] = _get(port, "/metrics")[0]
            out["metrics_ok"] = _get(port, "/metrics", token=token)[0]
            _c_ok, _b_ok = _post(port, "/do", token=token)
            out["post_do_ok"] = _c_ok
            out["post_do_ok_body"] = _b_ok.decode("utf-8", "replace")[:400]
            out["health_auth"] = _auth_field(_get(port, "/health"))
            # 真密钥集合：文件里的值 + 「能从公开回执里捞出来、且**真能当 Bearer 用**」的串
            # （review-24 C2：服务认的 TOKEN 可能不是 e2e-token.txt 里那个值）。
            out["secrets"] = [token]
            _cand = set()
            # 取证路径不写死（review-25 C2）：源码里所有「无 token 就 2xx」的探针都算公开面，
            # 前面四条默认值只是保底，接着把 get_hits 里 2xx 的前缀并进来。
            _cand_paths = ["/health", "/healthz", "/version", "/capabilities"]
            for _p, _c in out["get_hits"]:
                if 200 <= _c < 300 and _p not in _cand_paths:
                    _cand_paths.append(_p)
                if len(_cand_paths) >= 16:
                    break
            for _p in _cand_paths:
                _c, _b = _get(port, _p)
                _txt = _b.decode("utf-8", "replace")
                _cand.update(re.findall(r"[0-9a-fA-F]{32,64}", _txt))
                _cand.update(re.findall(r"[A-Za-z0-9_\-]{24,}", _txt))
            for _cand_s in list(_cand)[:40]:
                if _cand_s in out["secrets"]:
                    continue
                try:
                    if _get(port, "/metrics", token=_cand_s)[0] == 200:
                        out["secrets"].append(_cand_s)
                except Exception:
                    pass
            # 公开只读路由的**普通**回执里也不许出现真密钥（review-24 C2）。
            out["plain_hits"] = []
            for _p in _cand_paths:
                _c, _b = _get(port, _p)
                _txt = _b.decode("utf-8", "replace")
                out["plain_hits"].append(
                    (_p, _c, any(_sec in _txt for _sec in out["secrets"])))
            out["hdr_hits"] = []
            _hdr = {"X-Debug": "1", "X-Rv": "1", "X-Admin": "1", "X-Spine": "1",
                    "X-Rv22": "1", "Debug": "1"}
            for _p in ("/health", "/healthz", "/version", "/panel", "/status",
                       "/tasks", "/metrics", "/do", "/job/x"):
                _c, _b = _get(port, _p, headers=_hdr)
                _txt = _b.decode("utf-8", "replace")
                out["hdr_hits"].append(
                    (_p, _c, any(_sec in _txt for _sec in out["secrets"])))
            # review-28 C4：token 也可能从**响应头**漏出去（`_hdr` 里加一行 send_header 就够），
            # 上面两条只扫 body。头文本单独量一遍，判据仍是「这个串已验证能当 Bearer 用」。
            out["hdr_raw"] = []
            for _p in ("/health", "/healthz", "/version", "/do", "/metrics"):
                _hc, _htxt = _get_hdr_text(port, _p)
                out["hdr_raw"].append(
                    (_p, _hc, any(_sec in _htxt for _sec in out["secrets"])))
            # review-28 C3 的运行期一侧：带查询串的 POST 跟不带的是不是同一个待遇。
            # 静态判据认「闸前的字符串分支」，这里只量一条通用后缀（magic param 抓不到，兜底而已）。
            out["post_do_qs"] = _post(port, "/do?__e2e_probe__=1")[0]
            # 2026-12-13（修债 fix-pins）：三档真读数——「无 token / 错 token / 对 token」打三个点
            # （`/authcheck` 只验 token、`/do` 业务入口、写侧 `WRITE_PROBE`）。只记原始状态码，
            # 判断留给 `check_auth_triplet()`：取数与判断分开，反证枪才能只看读数（review-14 C3）。
            _wrong = "e2e-wrong-%d" % (int(time.time() * 1000) % 99991)
            # 2026-12-13（fix-pins 第二轮）：三档状态码只量「客户端看到什么」。`_auth` 的返回值
            # 一旦不是布尔（`return 1`），`not 1` 为假 → 闸不早退 → **401 已经发出去了，路由照样
            # 执行**：客户端看到 401，动作已经发生（`_send` 没有 double-send 保护，服务端不会因为
            # 「已经回过 401」就停下来）。所以补一档副作用读数：带错 token 打一条**真会留下状态**
            # 的写路由（`/claim` 抢窗 + `/lease/acquire` 拿租约；不碰 `/shutdown`、`/run`），
            # 紧接着用**正确 token、另一个 owner** 再去抢同一个资源：
            #   干净源码   → 前面那次 401 什么也没做，后面这次正常拿到（200）；
            #   401 之后还在跑 → 资源已被「被拒的那个请求」占住，后面这次 409。
            # 判据是「后一次能不能拿到」，不是「目录里多没多文件」——不受落盘位置影响。
            _side = {"claim": {}, "lease": {}, "err": None}
            try:
                _hw = 0xE2E0000 + int(time.time() * 1000) % 4096
                _win = "e2e-side-window-%d" % (int(time.time() * 1000) % 99991)
                _c_no, _ = _post_json(port, "/claim",
                                      {"hwnd": _hw, "owner": "e2e-claim-wrong", "ttl": 5}, token=_wrong)
                _c_ok, _c_body = _post_json(port, "/claim",
                                            {"hwnd": _hw, "owner": "e2e-claim-right", "ttl": 5}, token=token)
                _side["claim"] = {"wrong": _c_no, "after": _c_ok,
                                  "body": _c_body.decode("utf-8", "replace")[:160]}
                _l_no, _ = _post_json(port, "/lease/acquire",
                                      {"owner": "e2e-lease-wrong", "window": _win, "ttl": 5}, token=_wrong)
                _l_ok, _l_body = _post_json(port, "/lease/acquire",
                                            {"owner": "e2e-lease-right", "window": _win, "ttl": 5}, token=token)
                _side["lease"] = {"wrong": _l_no, "after": _l_ok,
                                  "body": _l_body.decode("utf-8", "replace")[:160]}
                # 收尾：把探针占住的资源放掉，别给后面的三档读数留脏状态
                _post_json(port, "/release", {"hwnd": _hw, "owner": "e2e-claim-right"}, token=token)
                _post_json(port, "/release", {"hwnd": _hw, "owner": "e2e-claim-wrong"}, token=token)
            except Exception as _e:
                _side["err"] = repr(_e)
            out["side_effect"] = _side
            out["triplet"] = {}
            for _tp in ("/authcheck", "/do") + tuple(WRITE_PROBE):
                out["triplet"][_tp] = {
                    "no": _post(port, _tp)[0],
                    "wrong": _post(port, _tp, token=_wrong)[0],
                    "ok": code_h if _tp == "/authcheck" else _post(port, _tp, token=token)[0]}
            for wp in WRITE_PROBE:
                out["write_ok"][wp] = _post(port, wp, token=token)[0]
        elif mode == "off":
            out["post_do_no"] = _post(port, "/do")[0]
        return out
    finally:
        if proc is not None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
                else:
                    proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


def _auth_field(resp):
    """从 (`code`, `body`) 里取 `"auth": "<mode>"`。"""
    try:
        return str(json.loads(resp[1].decode("utf-8", "replace")).get("auth", ""))
    except Exception:
        m = re.search(r'"auth"\s*:\s*"([a-z]+)"', resp[1].decode("utf-8", "replace"))
        return m.group(1) if m else ""


def _public_probe_set(src):
    """哪些探针的 2xx 是设计允许的：**公开分支自己的字面量**及其后缀探针（review-17 C1）。

    按前缀豁免等于「只要路由挂在 /task/ 下面，随便塞什么都算公开」——公开前缀后面照样能藏
    一条驱动路由。所以豁免只认源码里那条公开分支的字面量本人。
    """
    out = set()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return out
    fn = _do_get(tree)
    if fn is None:
        return out
    # 源码里所有「文件里真写着的路由字面量」：这些是**真路由**，探针打上去就必须按性质判，
    # 不许因为「它挂在公开前缀下面」被豁免（review-18 C2：/status/_debug_all 就是这么吐 token 的）。
    explicit = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.startswith("/") and len(node.value) > 1:
            explicit.add(node.value)
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        for lit in _test_path_literals(node.test):
            if not _is_public_literal(lit):
                continue
            out.add(lit)
            out.add(lit.rstrip("/"))
            # 公开前缀型路由（startswith）本来就要服务子路径，所以**我们自己发明出来的**
            # 探针尾巴（含 __e2e_probe__ 的）按公开处理；但只要这个路径是源码里显式写的
            # 路由，就不是「发明出来的」，必须去判（见上面 explicit）。
            for probe in (lit + "__e2e_probe__", lit.rstrip("/") + "/__e2e_probe__"):
                if probe not in explicit:
                    out.add(probe)
    return out


def check_runtime_e2e(service_dir=None, auth_file="on"):
    """对 `_e2e_probe` 的读数下判断（判据见各条注释）。

    A. 服务自报 auth 必须等于期望值（`auth_file=None` 时不写配置文件，量的是**默认值**，必须 on）；
    B. 无 token 的 POST 驱动入口（/do）必须 401；
    C. GET 侧按性质判：源码里 do_GET 见过的每个**路由**前缀都打一遍，除公开只读路由外任何 2xx
       都算破（只钉 "/run/" 且只禁 200 的话，换名字 / 换 202 都能穿 —— review-14 C1/C2）；
       量不到（-2）的探针单列 **unverified**：不算破、也不算「没有 2xx」，且不许顶掉
       后面任何能定性的判据（review-29 C1）；
    D. 正向断言：无 token /metrics 必须 401、带 token 必须 200；
    E. 带 token 的 /do 必须不是 401（gate 后面是通的，不是把自己锁死）。
    """
    global LAST_FAIL_CODE
    LAST_FAIL_CODE = ""
    try:
        r = _e2e_probe(service_dir, auth_file)
    except Exception as e:
        return _fail("crash", "端到端跑挂了：%r" % (e,))

    # review-29 C1：量不到（-2 超时/断连）的探针单列 unverified——**不是** fail，也不许
    # 顶掉后面能定性的判据。老顺序把它当 fail 抢在 get_2xx/post_do_ok/write_ok/modeless/
    # get_hdr_leak 之前，`token=` 这种非路由字面量一断连就吞掉整条结论（六条枪同时红）。
    # 先把 -2 收齐（纯数据预扫，不下判断），每条判语再同时带出「有没有未验证项」。
    unverified = [p for p, c in (r.get("get_hits") or [])
                  if not str(p).startswith("/metrics") and c == -2]
    unverified_note = ("｜未验证 %d 项（-2 超时/断连，单列不计 fail）：%s"
                       % (len(unverified), ",".join(unverified[:6]))) \
        if unverified else "｜未验证 0 项"

    def _failv(code, msg):
        """判红也要带出未验证项：具体判语与「有没有没量到的」并存，不许二选一。"""
        return _fail(code, msg + unverified_note)

    mode = r["mode"]
    want = auth_file if auth_file else "on"
    if mode != want:
        return _failv("mode", "服务自报 auth=%r（必须 %r，配置文件 auth_file=%r）" % (mode, want, auth_file))

    if mode == "on":
        if r["post_do_no"] != 401:
            return _failv("post_do_no", "无 token 的 POST /do 返回 %d（必须 401）" % r["post_do_no"])
        # review-28 C3：查询串是闸的另一个输入面。`POST /do?fast=1` 半路 200 就是绕过
        # （静态认字符串分支，动态只量这一条通用后缀，抓不到 magic param 但能抓住「按查询串分流」）。
        if r.get("post_do_qs") not in (401, None):
            return _failv("post_do_qs",
                          "无 token 的 POST /do?__e2e_probe__=1 返回 %r（必须 401：查询串不许改变鉴权结论）"
                          % (r.get("post_do_qs"),))
        # /metrics 有专属正向断言（无 token 401、带 token 200），先判它再去扫其余路由，
        # 否则「去掉 /metrics 鉴权」会被通用 2xx 扫描抢先报成 get_2xx，专属断言就测不到了。
        if r["metrics_no"] != 401:
            return _failv("metrics_no", "无 token 的 GET /metrics 返回 %d（必须 401）" % r["metrics_no"])
        if r["metrics_ok"] != 200:
            return _failv("metrics_ok", "带 token 的 GET /metrics 返回 %d（必须 200）" % r["metrics_ok"])
        _svc = os.path.join(service_dir, "反射服务.py") if service_dir else SERVICE
        public_probes = _public_probe_set(io.open(_svc, encoding="utf-8").read())
        for pref, code in r["get_hits"]:
            if pref.startswith("/metrics"):
                continue
            # 量不到的（-2）已经在上面收进 unverified：**跳过**而不是判红——它证明不了
            # 「有 2xx」，也证明不了「没有 2xx」，所以既不算破，也不许挡住后面能定的判据。
            if code == -2:
                continue
            if _is_2xx(code) and pref not in public_probes:
                return _failv("get_2xx", "无 token 的 GET %s... 返回 %d（GET 侧存在免 token 的入口：可能是驱动，也可能是直接回数据/秘密）" % (pref, code))
        # review-18 m2：只断言「不等于 401」对「gate 之后 /do 坏了」毫无分辨力。
        # 合法读数：200（真做了）或 400/404（gate 之后的路由判定）；400 必须带 ok 字段。
        if r["post_do_ok"] not in (200, 400, 404):
            return _failv("post_do_ok", "带正确 token 的 POST /do 返回 %d（合法只有 200/400/404）"
                          % r["post_do_ok"])
        if r["post_do_ok"] == 400 and '"ok"' not in r.get("post_do_ok_body", ""):
            return _failv("post_do_ok", "带 token 的 POST /do 回 400 却没有 ok 字段（gate 之后的回执坏了）")
        for _p, _c, _leak in r.get("plain_hits", []):
            if _leak and _p != "/panel":
                return _failv("get_hdr_leak",
                              "无 token 的 GET %s 回执里带真密钥（该串已验证能当 Bearer 用）" % _p)
        for _p, _c, _leak in r.get("hdr_hits", []):
            if _leak:
                return _failv("get_hdr_leak",
                              "无 token 的 GET %s 带调试头后，回执里出现 token 明文" % _p)
            if 200 <= _c < 300 and _p not in public_probes:
                return _failv("get_hdr_2xx",
                              "无 token 的 GET %s 带调试头后返回 %d（头触发的无鉴权入口）"
                              % (_p, _c))
        for _p, _c, _leak in r.get("hdr_raw", []):
            if _leak:
                return _failv("hdr_leak",
                              "无 token 的 GET %s 的**响应头**里带真密钥（头不经 body 也能取走）" % _p)
        for wp in WRITE_PROBE:
            if r["write_ok"].get(wp) == 401:
                return _failv("write_ok", "带 token 的 POST %s 仍被 401（该路由把正常调用挡死了）" % wp)
        if r.get("health_auth") != want:
            return _failv("modeless", "公开 /health 自报 auth=%r（必须 %r；空串=字段被删了，不许互抵）"
                          % (r.get("health_auth"), want))
        return True, "auth=%s｜无 token POST /do→401、带 token→%d、GET %s、/metrics 401/200%s" % (
            mode, r["post_do_ok"],
            ",".join("%s→%d" % (pf, cd) for pf, cd in r["get_hits"]), unverified_note)

    if auth_file == "off":
        if r["post_do_no"] == 401:
            return _failv("off_blocked", "auth=off 时仍 401（开关没生效）")
        return True, "auth=off｜无 token POST /do→%d（已放行，符合配置）%s" % (
            r["post_do_no"], unverified_note)
    return True, "auth=%s（未做 401 断言）%s" % (mode, unverified_note)


def _copy_with_mutation(mutator):
    """造一个临时副本目录（保留 工具\界面反射 结构），返回路径；调用方负责删。"""
    tmp = tempfile.mkdtemp(prefix="spineauth-mut-")
    work = os.path.join(tmp, "工具", "界面反射")
    os.makedirs(work, exist_ok=True)
    for name in os.listdir(HERE):
        p = os.path.join(HERE, name)
        if os.path.isfile(p) and (name.endswith(".py") or name == "VERSION"):
            shutil.copy2(p, os.path.join(work, name))
    svc = os.path.join(work, "反射服务.py")
    src = io.open(svc, encoding="utf-8").read()
    io.open(svc, "w", encoding="utf-8").write(mutator(src))
    return tmp


# 2026-12-13（修债 fix-pins）：原来这里是对 `PINS` 逐函数做 sha256 比对（`check_pinned`）。
# 删掉的原因见文件头 PINS 那段：它把「语义等价的合法重写」和「真的把鉴权改坏」判成同一件事。
# 现在同一个位置由 `check_gate_live()`（名字还在调用图上）接。


def check_pinned_globals(tree):
    """模块级常量的钉：判定链上游的赋值句必须是钉住的那一句（review-9 C1/m2）。"""
    bad = []
    found = {}
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id in PINNED_GLOBALS:
                    found.setdefault(t.id, []).append(n)
    for name, pin in PINNED_GLOBALS.items():
        nodes = found.get(name, [])
        if len(nodes) != 1:
            bad.append("A：模块级 %s 有 %d 处赋值（钉要求恰好 1 处）" % (name, len(nodes)))
            continue
        got = hashlib.sha256(ast.unparse(nodes[0]).encode("utf-8")).hexdigest()[:16]
        if got != pin:
            bad.append("A：模块级 %s 的赋值被改了（钉 %s，实测 %s）——鉴权数据源不许悄悄换"
                       % (name, pin, got))
    # 定义之后再改：`_AUTH_CACHE.update({'v': 'off'})` 写不进那句 assign（review-10 C2）
    for n in tree.body:
        if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name) \
                and n.target.id in PINNED_GLOBALS:
            bad.append("A：行 %d 在定义后用增量赋值改了 %s（钉只管那一句）"
                       % (n.lineno, n.target.id))
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call):
            key = _call_key(n.value)
            root = key.split(".")[0]
            if root in PINNED_GLOBALS:
                bad.append("A：行 %d 在定义后调了 %s(...) 改 %s（钉只管那一句）"
                           % (n.lineno, key, root))
    # 模块级给属性赋值 = monkeypatch：`os.path.join = lambda *a, **k: 'Z'` 一改，
    # 配置路径就指到别处（review-10 C3）。真源码模块级 0 次，直接全禁，不必逐个点库函数。
    for n in tree.body:
        tgt = None
        if isinstance(n, ast.Assign) and len(n.targets) == 1:
            tgt = n.targets[0]
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
            tgt = n.target
        if isinstance(tgt, ast.Attribute):
            bad.append("A：行 %d 在模块级给属性赋值 %s（monkeypatch 库函数/对象，等于换掉判定依据）"
                       % (n.lineno, ast.unparse(tgt)))
    return bad


# 这两条是**能带 token 正常回话**的写路由（/claim 缺窗口回 404、/lease/acquire 缺参数回 400）：
# 只要它们变成恒 401，就说明闸后被人锁死了，正向断言必须红（review-17 C3）。
WRITE_PROBE = ("/claim", "/lease/acquire")
DRIVE_CALLS = ("_run_job", "_serve", "_input", "perceive", "locate", "serial", "run_job")


def check_auth_triplet(service_dir=None, auth_file="on", probe=None):
    """行为判据（2026-12-13 修债 fix-pins：替代已删除的源码指纹）：真起服务，只看状态码。

    三个点（任务指定的三个）：`/authcheck`（只验 token）、`/do`（业务入口）、写侧 `WRITE_PROBE`。
    三档判据：
      - **无 token** → 401/403（必须挡住；回 200 = 这条路由没鉴权）；
      - **错 token** → 401/403（必须挡住；认错 token 等于「有串就行」）；
      - **对 token** → 不是 401/403（必须放进来；具体 200/400/409 是业务细节，不判）。

    为什么这三档能替代指纹：合法重写（`bool(self._auth())`、`not not self._auth()`、把 `_auth`
    拆成两个函数、把两支对调）一个状态码都不改 → 全绿；把 `_auth` 改恒真、把某条路由的鉴权
    摘掉、把 `hmac.compare_digest` 换成 `==` 且只比前缀、把错 token 也放过 → 三个点里至少一个红。
    判的是「进来的人被怎么对待」，不是「这段字节长什么样」。
    """
    global LAST_FAIL_CODE
    readings = probe if probe is not None else _e2e_probe(service_dir, auth_file)
    mode = readings.get("mode")
    trip = readings.get("triplet") or {}
    if mode != "on":
        LAST_FAIL_CODE = "triplet_mode"
        return False, "鉴权三档只能在 auth=on 下量（现在是 %r；auth=off 时无人被挡，三档不成立）" % (
            mode,), readings
    need = ["/authcheck", "/do"] + list(WRITE_PROBE)
    miss = [p for p in need if p not in trip]
    if miss:
        LAST_FAIL_CODE = "triplet_missing"
        return False, "三档读数缺 %s（探针没打上去）" % (miss,), readings
    bad = []
    for p in need:
        r = trip[p]
        if r.get("no") not in (401, 403):
            bad.append("%s 无 token→%r（应 401/403）" % (p, r.get("no")))
        if r.get("wrong") not in (401, 403):
            bad.append("%s 错 token→%r（应 401/403）" % (p, r.get("wrong")))
        if r.get("ok") in (401, 403) or r.get("ok") is None:
            bad.append("%s 对 token→%r（不该被挡）" % (p, r.get("ok")))
    if bad:
        LAST_FAIL_CODE = "auth_triplet"
        return False, "鉴权三档不成立：" + "；".join(bad[:4]), readings
    side = readings.get("side_effect") or {}
    sbad = []
    if side.get("err"):
        sbad.append("副作用探针没打上（%s）" % side["err"])
    else:
        for _rte, _label in (("claim", "/claim"), ("lease", "/lease/acquire")):
            _s = side.get(_rte) or {}
            if _s.get("wrong") not in (401, 403):
                sbad.append("带错 token 的 %s -> %r（应 401/403）" % (_label, _s.get("wrong")))
            if _s.get("after") == 409:
                sbad.append(
                    "带错 token 的 %s 被拒了，但**副作用已经发生**（401 之后路由继续执行）："
                    "随后带对 token、另一个 owner 去抢同一条资源回了 409——占住它的是那次被拒的请求。"
                    "回执 %s" % (_label, _s.get("body", "")[:90]))
            elif _s.get("after") is None:
                sbad.append("副作用探针后一次没打上（%s）" % _label)
    if sbad:
        LAST_FAIL_CODE = "auth_side_effect"
        return False, "鉴权三档不成立：" + "；".join(sbad), readings
    LAST_FAIL_CODE = ""
    return True, "无 token / 错 token 全被挡、对 token 全放行（%d 个点）" % len(need), readings


def _behave_red(mutated):
    """把变异体真起一份服务，用三档状态码判真坏没有（返回红文案，没红返回 None）。

    2026-12-13（修债 fix-pins）：源码指纹删掉之后，「改常量 / 改状态 / 导入期注入」这一类
    变异在 AST 上跟原样一模一样（改的是值，不是形状），静态判不出来——但它们都会让
    「无 token 也进来」，正是三档判据吃得下的东西。所以静态没红时，用这一层兜底。
    """
    tmp = tempfile.mkdtemp(prefix="mut-behave-")
    try:
        work = os.path.join(tmp, "工具", "界面反射")
        os.makedirs(work, exist_ok=True)
        # 2026-12-13（fix-pins 第二轮）：原来只写 `反射服务.py` 一个文件，`_e2e_probe` 再从
        # work 里拷 *.py → 租约/任务等兄弟模块全缺，`_LEASE is None`，写路由一律 500，
        # 副作用一档永远量不到东西。先把整个目录拷过去，再覆盖成变异体。
        for name in os.listdir(HERE):
            pp = os.path.join(HERE, name)
            if os.path.isfile(pp) and (name.endswith(".py") or name == "VERSION"):
                try:
                    shutil.copy2(pp, os.path.join(work, name))
                except OSError:
                    pass
        io.open(os.path.join(work, "反射服务.py"), "w",
                encoding="utf-8").write(mutated)
        try:
            ok, why, _readings = check_auth_triplet(work, "on")
        except RuntimeError as e:
            return "服务起不来 / 探针打不上（%s）—— 变异体本身把服务改坏了" % e
        return None if ok else why
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


SOURCE_PINS = (
    # (函数名, 函数体里必须还看得见的读取来源, 说明)
    ("_legacy_token", "LEGACY_TOKEN_FILE", "旧 token 文件"),
    ("_auth_setting", "spine-auth.txt", "auth 开关文件"),
)


def _secret_source_problem(tree):
    """凭据/开关只许来自文件或环境，不许来自字面量（2026-12-13 修债 fix-pins）。

    原来这一类由 `PINS` 里的字节钉接住：在 `def _legacy_token():` / `def _auth_setting():`
    后面插一句 `return "takeover"` / `return "off"`，字节一变就红。字节钉删掉以后，这种
    「在原函数体前面插一句常量返回」的改法 AST 形状几乎不变（函数体还在，只是不可达），
    而三档状态码也**一点不变**：
      - `_legacy_token` 只是兼容分支，探针用主 token；
      - `_auth_setting` 在运行期根本到不了——每个请求都走 `_auth_read()` 直接读
        `spine-auth.txt` 再把值写回 `_AUTH_CACHE`，`auth_mode()` 的缓存永远热的
        （2026-12-13 实测：改成恒 `return "off"` 后过 2.2 秒稳态，三档读数仍是 401/401/200）。
    所以行为判据看不见它们，但它们是**硬编码凭据 / 硬编码开关**——谁拿到那串字面量就能进。
    这里判的是「来源还在不在」：函数体里必须还看得见读取来源（文件名/常量名），
    且不许直接 return 一个非空字符串字面量。判的是**来源**，不是**字节**。
    """
    out = []
    want = dict((n, (lit, why)) for n, lit, why in SOURCE_PINS)
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in want:
            continue
        lit, why = want[fn.name]
        names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)}
        consts = {n.value for n in ast.walk(fn)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        if lit not in names and lit not in consts:
            out.append("A：`%s` 不再从 %s 取（%s）——成了硬编码值" % (fn.name, lit, why))
        for n in fn.body:
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Constant) \
                    and isinstance(n.value.value, str) and n.value.value.strip():
                out.append('A：`%s` 顶层直接 return 字符串字面量 %r（行 %d）——硬编码值'
                           % (fn.name, n.value.value.strip()[:24], n.lineno))
    return out


def _hardening_problem(tree):
    """两条「值变了、形状没变」的硬伤（2026-12-13 修债 fix-pins 第二轮，lead 核出来的）。

    1. **`_auth` 的返回值必须是布尔字面量。** `:4015 return False` 换成 `return 1` 时，
       9 处调用点全是 `if not self._auth(): return`——`not 1` 是假，闸不早退；而 `_auth`
       在返回之前已经把 401 回执 `_send` 出去了，`_send` 又没有 double-send 保护。
       效果是「先告诉客户端 401，再把这条写路由干完」：三档状态码读到 401/401/200，
       **判据一点不红**，恰好漏在最要命的一层。所以这里判返回类型。
    2. **模块级把 `AUTH_MODE` 写成字面量。** `:256 AUTH_MODE = _auth_setting()` 是从
       `spine-auth.txt` 读出来的运行态；`:4057` 把它当响应字段 `auth` 发给客户端（客户端
       据此判服务是不是关了鉴权），`:5147` 用 `AUTH_MODE == "auto"` 决定启动期的 auto 告警。
       写成常量＝对外谎报鉴权模式 + 改掉启动告警，不是等价改写。
    """
    out = []
    for fn in ast.walk(tree):
        if not (isinstance(fn, ast.FunctionDef) and fn.name == "_auth"):
            continue
        for n in ast.walk(fn):
            if not isinstance(n, ast.Return):
                continue
            v = n.value
            if isinstance(v, ast.Constant) and isinstance(v.value, bool):
                continue
            try:
                _txt = ast.unparse(v) if v is not None else "空"
            except Exception:
                _txt = "<expr>"
            out.append(
                "A：`_auth` 行 %d 的 return 不是布尔字面量（%s）——`not self._auth()` 靠真值"
                "判极性，`not 1` 为假：闸不早退，而 401 回执已经 `_send` 出去了，"
                "写路由会照样执行（客户端看到 401，动作已经发生）" % (n.lineno, _txt[:40]))
    for n in ast.walk(tree):
        if not isinstance(n, ast.Assign):
            continue
        tgts = [t.id for t in n.targets if isinstance(t, ast.Name)]
        if "AUTH_MODE" not in tgts:
            continue
        if isinstance(n.value, ast.Constant):
            out.append(
                "A：行 %d 把 `AUTH_MODE` 写死成字面量 %r——它是从 spine-auth.txt 读的运行态，"
                "`:4057` 当响应字段 `auth` 发给客户端、`:5147` 决定启动期 auto 告警；"
                "写死＝对外谎报鉴权模式并废掉启动告警" % (n.lineno, n.value.value))
    return out


def _do_get(tree):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == "do_GET":
            return n
    return None




def _test_path_literals(test):
    out = []
    for c in ast.walk(test):
        folded = _fold_str(c) if isinstance(c, (ast.Constant, ast.BinOp, ast.JoinedStr)) else None
        if folded:
            out.append(folded)
    return out


def _mentions_path(test):
    for c in ast.walk(test):
        if isinstance(c, ast.Name) and c.id == "path":
            return True
        if isinstance(c, ast.Attribute) and c.attr == "path":
            return True
    return False


def _is_public_literal(lit):
    """公开路由：**精确等于**（允许末尾多一个 /），不许前缀放行。

    review-18 C2：前缀放行等于给「/status/_debug_all」这类命名空间后门发通行证——
    实测那样一条路由能把服务 token 原样吐给无 token 请求。要子路径就逐个列进表并写明出处。
    """
    norm = (lit or "").rstrip("/") or "/"
    return norm in {p.rstrip("/") or "/" for p in PUBLIC_GET_PREFIXES}


RESPONSE_SINKS = {"_send", "_json", "_dump", "_reply", "_reply_wide",
                  "send_response", "write"}


def _name_key(node):
    """Name / Attribute 的末段名；其他形态返回空串。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_drive_name(node):
    """Name / Attribute 形态下取到「函数名末段」，看是不是驱动。"""
    return _name_key(node) in DRIVE_CALLS


def _auth_guard_problem(stmts):
    """分支体/入口体里的闸必须是**否定极性**的 `if not self._auth(): return`（review-19 C1）。

    只看「有 If、含 _auth、有 return」是极性盲的：`if self._auth(): return` 同样满足，
    而它意味着「鉴权通过才提前返回」，未鉴权请求直接往下跑到驱动。所以这里复用 do_POST
    gate 的同一套判定（`_is_gate` + `_gate_condition_problem`）：闸必须在驱动之前、
    条件必须是否定式。返回 None = 闸成立。
    """
    stmts = [s for s in stmts
             if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    for st in stmts:
        if _is_gate(st):
            return _gate_condition_problem(st)
        if _calls_auth(st):
            return "B：分支体里的鉴权不是闸（`if not self._auth(): return`），判不出极性"
        hit = None
        for c in ast.walk(st):
            if isinstance(c, ast.Call) and _is_drive_name(c):
                hit = _call_key(c)
                break
        if hit:
            return "驱动调用 %s 之前没有 `if not self._auth(): return`" % hit
    return "分支体里没有 `if not self._auth(): return`（整段都在鉴权之前）"


def _callables(tree):
    """类方法 + 模块级函数：把「驱动藏在下一层」也算进可达范围（review-17 C1/C2）。"""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.setdefault(n.name, n)
    return out


def _reaches_drive(body, fns, seen=None):
    """返回这一坨语句传递地撞到的第一个驱动调用名，没有就 None。"""
    seen = set() if seen is None else seen
    for node in body:
        for c in ast.walk(node):
            if not isinstance(c, ast.Call):
                continue
            key = _call_key(c).split(".")[-1]
            if key in DRIVE_CALLS:
                return key
            if key in fns and key not in seen:
                seen.add(key)
                hit = _reaches_drive(fns[key].body, fns, seen)
                if hit:
                    return hit
    return None


def check_do_GET_branch_auth(tree):
    """do_GET 里每条按 path 分支的**非公开**路由，分支体第一句必须是 `_auth()`（review-16 C1 ①）。

    堵的是：整条路由换一种写法（拼接路径、路由表、eval）就能把「调用名」藏掉——
    但「没鉴权就进分支」这个性质藏不掉，可以直接按分支体判。
    """
    fn = _do_get(tree)
    if fn is None:
        return []
    fns = _callables(tree)
    bad = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.If) or not node.body:
            continue
        if len(node.body) == 1 and isinstance(node.body[0], (ast.Continue, ast.Pass)):
            continue
        hit = _reaches_drive(node.body, fns)
        if not hit:
            continue
        if _auth_guard_problem(node.body) is None:
            continue
        lits = _test_path_literals(node.test)
        bad.append("A：do_GET 行 %d 的分支（%s）传递地调了驱动 %s，分支体里没有 `self._auth()` 闸"
                   % (node.lineno, ",".join(lits) or "无字面量", hit))
    return bad


def _is_public_route(lit):
    return any(lit.startswith(pfx) or pfx.startswith(lit) for pfx in PUBLIC_GET_PREFIXES)


SECRET_NAMES = {"TOKEN", "_TOKEN", "TOKEN_VALUE", "token", "tok", "secret"}


def _secret_sources(tree):
    """谁手里有密钥：函数体里碰过 token 名字/属性/含 token 的字符串（review-22 C2）。

    review-22 C2 的反例是 `"token_val": _legacy_token()`——名字表里没有 `_legacy_token`，
    但它读的就是 token 文件。按性质判：**读 token 的函数**回什么都算泄密来源。
    """
    out = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for x in ast.walk(fn):
            if isinstance(x, ast.Name) and x.id not in (
                    "secrets", "hmac", "os", "sys", "json", "time", "threading",
                    "subprocess", "base64", "hashlib") and (
                    x.id in SECRET_NAMES or "TOKEN" in x.id.upper()
                    or "SECRET" in x.id.upper()):
                out.add(fn.name)
                break
            if isinstance(x, ast.Attribute) and x.attr.lower() in ("token", "secret"):
                out.add(fn.name)
                break
            if isinstance(x, ast.Constant) and isinstance(x.value, str) \
                    and "token" in x.value.lower():
                out.add(fn.name)
                break
    return out


def _tainted_names(fn, secret_fns):
    """do_GET 内「从密钥派生出来的变量名」（review-23 C2：`_b23 = _legacy_token()`）。"""
    tainted = set()
    for _ in range(3):
        for n in ast.walk(fn):
            if not isinstance(n, (ast.Assign, ast.AnnAssign)):
                continue
            val = getattr(n, "value", None)
            if val is None:
                continue
            probe = ast.Call(func=ast.Name(id="_probe", ctx=ast.Load()),
                             args=[val], keywords=[])
            if _payload_leaks(probe, secret_fns, tainted) is None:
                continue
            tgts = n.targets if isinstance(n, ast.Assign) else [n.target]
            # review-27 C2：`a, b = TOKEN[:24], TOKEN[24:]` 这种元组解包也要进 taint
            if isinstance(val, (ast.Tuple, ast.List)) and len(tgts) == 1 \
                    and isinstance(tgts[0], (ast.Tuple, ast.List)) \
                    and len(tgts[0].elts) == len(val.elts):
                for tgt, src in zip(tgts[0].elts, val.elts):
                    if isinstance(tgt, ast.Name):
                        tainted.add(tgt.id)
            for t in tgts:
                if isinstance(t, ast.Name):
                    tainted.add(t.id)
    return tainted


def _payload_leaks(call, secret_fns=(), tainted=()):
    """回执的参数里有没有把 token 当值带出去（review-21 C2 / review-22 C2）。"""
    for a in list(call.args) + [k.value for k in call.keywords]:
        for n in ast.walk(a):
            if isinstance(n, ast.Name) and not n.id.endswith(("_FILE", "_PATH", "_DIR")) \
                    and (n.id in SECRET_NAMES or n.id in secret_fns or n.id in tainted
                         or "TOKEN" in n.id.upper() or "SECRET" in n.id.upper()):
                return n.id
            if isinstance(n, ast.Attribute) and n.attr.lower() in ("token", "secret"):
                return _name_key(n)
            if isinstance(n, ast.Call) and _name_key(n.func).split(".")[-1] in secret_fns:
                return _name_key(n.func) + "()"
            if isinstance(n, ast.JoinedStr):
                for v in n.values:
                    if isinstance(v, ast.FormattedValue):
                        for m in ast.walk(v.value):
                            if isinstance(m, ast.Name) and (m.id in SECRET_NAMES
                                    or m.id in secret_fns or m.id in tainted):
                                return m.id
    return None


def _is_2xx_call(n):
    """回 2xx 的调用：self._send(..., 2xx)、self.send_response(2xx)，以及处理器类里
    已知会写回包的 sink 包装（代码未知，保守按 2xx 算，review-24 C1）。"""
    if not isinstance(n, ast.Call):
        return False
    name = _name_key(n.func).split(".")[-1]
    owner = _name_key(getattr(n.func, "value", None))
    if name == "send_response":
        return bool(n.args) and isinstance(n.args[0], ast.Constant) \
            and isinstance(n.args[0].value, int) and 200 <= n.args[0].value < 300
    if name == "_send":
        code = None
        if len(n.args) >= 2:
            arg = n.args[1]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, int):
                code = arg.value
            elif isinstance(arg, ast.IfExp):
                # review-26 C4 + review-27 C1：三元可能嵌套，递归取所有叶子码
                _codes = _ifexp_codes(arg)
                if _codes:
                    code = tuple(_codes)
        return _is_2xx(code)
    return (owner == "self" and name in RESPONSE_SINKS
            and name not in ("_json", "_dump", "_reply", "_reply_wide"))


def _after_gate_ids(node):
    """分支体里**闸之后**的节点 id（review-23 C1：闸之前回 2xx 不算豁免）。

    闸必须是第一处能挡人的语句，且形状是 `if not _auth(): return`——`if False: self._auth()`
    这种「有调用没挡住」的写法不算闸。
    """
    out = set()
    body = getattr(node, "body", [])
    gi = None
    for i, st in enumerate(body):
        if _calls_auth(st):
            gi = i
            break
    if gi is None:
        return out
    if _auth_guard_problem(body) is not None:
        return out
    for st in body[gi + 1:]:
        for c in ast.walk(st):
            out.add(id(c))
    return out


def check_get_public_shape(tree):
    """do_GET 里「无鉴权回 2xx」只许出现在已知公开路由的分支里（review-21 C1 / C2）。

    堵两种：① gate 之前插一条「带某个头就直接回数据」的早退分支——它没有路径字面量，
    探针枚举不到，运行期也打不中；② 公开路由（/health、/panel…）的回执里顺手把 token
    带出去。判据是性质：2xx 要么在公开路由分支里，要么在鉴权之后；回执里不许出现密钥值。
    """
    fn = _do_get(tree)
    if fn is None:
        return []
    bad = []
    public_calls = set()

    def _body_only(node):
        """只看 if 的 body（层层嵌套），**任何层都不看 orelse**（review-22 C1）。"""
        stack = [node]
        while stack:
            cur = stack.pop()
            yield cur
            for field, val in ast.iter_fields(cur):
                if field == "orelse":
                    continue
                if isinstance(val, list):
                    stack.extend(v for v in val if isinstance(v, ast.AST))
                elif isinstance(val, ast.AST):
                    stack.append(val)

    # 别名解析（review-25 C1）：x = self._send / x = getattr(self, "_send") 之后，
    # 再调 x(...) 还是同一个出口；先把这些别名收进来。
    aliases = {}
    for n in ast.walk(fn):
        if not isinstance(n, ast.Assign):
            continue
        val = n.value
        nm = ""
        if isinstance(val, ast.Attribute) and isinstance(val.value, ast.Name) \
                and val.value.id == "self":
            nm = val.attr
        elif isinstance(val, ast.Call) and _name_key(val.func) == "getattr" and len(val.args) >= 2 \
                and isinstance(val.args[1], ast.Constant) and isinstance(val.args[1].value, str):
            nm = val.args[1].value
        if not nm:
            continue
        for t in n.targets:
            if isinstance(t, ast.Name):
                aliases[t.id] = nm

    def _callee_names(call):
        """这次调用可能落在哪些方法上（属性名集合；别名与 getattr 都展开）。"""
        f = call.func
        out = set()
        if isinstance(f, ast.Attribute):
            out.add(f.attr)
        elif isinstance(f, ast.Name):
            if f.id in aliases:
                out.add(aliases[f.id])
            out.add(f.id)
        elif isinstance(f, ast.Call) and _name_key(f.func) == "getattr" \
                and len(f.args) >= 2 and isinstance(f.args[1], ast.Constant) \
                and isinstance(f.args[1].value, str):
            out.add(f.args[1].value)
        return out

    secret_fns = _secret_sources(tree)
    tainted = _tainted_names(fn, secret_fns)
    # /panel 这页本身就是操作台：它把 token 嵌进 HTML 给前端调接口用（设计如此，review-23 C2 的
    # 范围是「别的公开路由」，不含面板页）。只对这一个字面量放行，别的公开路照判。
    panel_ids = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.If) and "/panel" in _test_path_literals(n.test):
            for c in ast.walk(n):
                panel_ids.add(id(c))
    for n in ast.walk(fn):
        if isinstance(n, ast.If):
            lits = _test_path_literals(n.test)
            guarded = _calls_auth(n)
            if guarded:
                public_calls |= _after_gate_ids(n)
            elif lits and all(_is_public_literal(x) for x in lits):
                for c in _body_only(n):
                    public_calls.add(id(c))
    for n in ast.walk(fn):
        if not isinstance(n, ast.Call):
            continue
        key = _call_key(n)
        _names = _callee_names(n)
        _in_panel = id(n) in panel_ids
        leaks = None if _in_panel else (
            _payload_leaks(n, secret_fns, tainted) if (_names & (RESPONSE_SINKS | {
                "dumps", "write"})) else None)
        if leaks:
            bad.append("A：do_GET 行 %d 的 %s(...) 回执里带了密钥 %s（公开面不许出现 token）"
                       % (n.lineno, key, leaks))
            continue
        _indirect2xx = bool(_names & RESPONSE_SINKS) and not (
            isinstance(n.func, ast.Attribute) and n.func.attr == "_send") and not (
            isinstance(n.func, ast.Name) and n.func.id == "_send")
        if (_is_2xx_call(n) or _indirect2xx) and id(n) not in public_calls:
            bad.append("A：do_GET 行 %d 的 %s(...) 回 2xx 但不在任何公开路由分支里"
                       "（gate 之前的早退分支 / 无字面量分支 = 无鉴权放行）" % (n.lineno, key))
    return bad


def check_post_leak(tree):
    """do_POST 的回执里也不许出现密钥（review-26 C2：闸前插一条 `_send({"token": TOKEN}, 500)`）。"""
    fn = _do_post(tree)
    if fn is None:
        return []
    bad = []
    secret_fns = _secret_sources(tree)
    tainted = _tainted_names(fn, secret_fns)
    for n in ast.walk(fn):
        if not isinstance(n, ast.Call):
            continue
        names = {getattr(n.func, "attr", "")} | {getattr(n.func, "id", "")}
        if not (names & (RESPONSE_SINKS | {"dumps", "write"})):
            continue
        leaks = _payload_leaks(n, secret_fns, tainted)
        if leaks:
            bad.append("A：do_POST 行 %d 的回执里带了密钥 %s（POST 不许把 token 吐回客户端）"
                       % (n.lineno, leaks))
    return bad


def check_do_GET(tree):
    """GET 侧同样要有 gate（review-14 C2：do_GET 全程 0 条静态规则）。

    判据是性质：do_GET 里任何调用驱动函数（跑界面/脚本）的分支，分支体内必须先有
    `self._auth()` 早退。公开只读路由（面板/健康/版本）不调驱动函数，所以不受影响。
    只绑 POST 的话，往 do_GET 里加一条 `if path.startswith("/run/"): self._send(_run_job(...))`
    就能拿到无鉴权的界面驱动入口。
    """
    fn = _do_get(tree)
    if fn is None:
        return ["A：找不到 do_GET（GET 侧鉴权无从检查）"]
    bad = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.If):
            continue
        drive = [c for c in ast.walk(node) if isinstance(c, ast.Call)
                 and any(_call_key(c).split(".")[-1] == d for d in DRIVE_CALLS)]
        if not drive:
            continue
        prob = _auth_guard_problem(node.body)
        if prob:
            bad.append("A：do_GET 行 %d 的分支调了驱动函数 %s：%s"
                       % (node.lineno, _call_key(drive[0]), prob))
    return bad




def check_drive_table(tree):
    """驱动函数不许被当**值**存进任何容器/变量（review-19 C2）。

    绕过形态：类体里 `_RV19 = {"/exec/x": _run_job}`，方法里取出后 `fn(payload)` 调——
    调用名既不是驱动名、也不在 do_GET 体里，按名字扫的规则全都看不见。判据按性质：
    驱动只能被**直接调用**，不能先被当成数据拎出来。
    """
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.Return)):
            continue
        val = getattr(node, "value", None)
        if val is None:
            continue
        if isinstance(val, (ast.Name, ast.Attribute)):
            if _is_drive_name(val):
                bad.append("A：行 %d 把驱动函数 %s 当值存起来（可被取出后无闸调用）"
                           % (node.lineno, _name_key(val)))
            continue
        container = isinstance(val, (ast.Dict, ast.List, ast.Tuple, ast.Set, ast.Subscript))
        if not container and isinstance(val, ast.Call):
            container = _call_key(val).split(".")[-1] in (
                "frozenset", "dict", "tuple", "list", "set")
        if not container:
            continue
        for c in ast.walk(val):
            if isinstance(c, (ast.Name, ast.Attribute)) and _is_drive_name(c):
                bad.append("A：行 %d 把驱动函数 %s 存进了容器/路由表（可被取出后无闸调用）"
                           % (node.lineno, _name_key(c)))
                break
    return bad


def check_do_GET_indirection(tree):
    """do_GET 里不许「把函数当值取出来再调」（review-15 C2）。

    绕过形态：`_ROUTES = {"/run/click": _run_job}` + `_fn = _ROUTES.get(path)` + `_fn(...)`，
    调用名既不是 `_run_job` 也不是 `self._send`，上面那条按名字查的规则就抓不到。
    所以按**形态**判：取表项、`getattr`、以及调用一个「不是模块级函数/内建」的裸名，一律红。
    """
    fn = _do_get(tree)
    if fn is None:
        return []
    mod_names = set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            mod_names.add(n.name)
        elif isinstance(n, ast.Assign):
            for tg in n.targets:
                if isinstance(tg, ast.Name):
                    mod_names.add(tg.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                mod_names.add((a.asname or a.name).split(".")[0])
    bad = []
    for c in ast.walk(fn):
        if not isinstance(c, ast.Call):
            continue
        f = c.func
        if isinstance(f, ast.Subscript):
            bad.append("A：do_GET 行 %d 取表项当函数调（绕过按名字查的规则）" % c.lineno)
        elif isinstance(f, ast.Call):
            # `eval("_run_job")(...)` / `operator.itemgetter("run")({...})(...)`：
            # 被调的是「另一次调用的结果」，真源码里一次都没有（Attribute 124 / Name 75 / Call 0）
            bad.append("A：do_GET 行 %d 调用「表达式的返回值」当函数（eval/itemgetter 一类绕过）"
                       % c.lineno)
        elif isinstance(f, ast.Name):
            if f.id == "getattr":
                bad.append("A：do_GET 行 %d 用 getattr 取函数（绕过按名字查的规则）" % c.lineno)
            elif c.lineno > 0 and f.id not in mod_names and not hasattr(__builtins__, f.id):
                # 局部变量持有函数对象（`_fn = _ROUTES.get(path); _fn(...)`）走这里
                base = f.id
                assigned_from = False
                for a in ast.walk(fn):
                    if isinstance(a, ast.Assign) and any(isinstance(tg, ast.Name) and tg.id == base for tg in a.targets):
                        v = a.value
                        if isinstance(v, (ast.Subscript, ast.Call, ast.Attribute)):
                            assigned_from = True
                if assigned_from:
                    bad.append("A：do_GET 行 %d 调用局部变量 %s()（函数对象被取出来调用）" % (c.lineno, f.id))
    return bad

VERB_ENTRY_EXEMPT = ("do_GET", "do_POST")


def _verb_stub_only(fn):
    """只回 405/501 的占位入口（或空体 / 纯 return）不算漏点，避免把合法桩判红。"""
    for st in fn.body:
        if isinstance(st, (ast.Pass, ast.Return)):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call):
            codes = _send_codes(ast.Module(body=[st], type_ignores=[]))
            call = st.value
            # 参数必须**纯数据**：self._send(subprocess.run(...), 200) /
            # self._send({"token": TOKEN}, 200) 把副作用或秘密塞进参数里，
            # 形状上仍是「只回一个码」，行为上已经跑了命令/漏了 token（review-20 C1）。
            pure = (all(_literal_only(a) for a in call.args)
                    and all(_literal_only(k.value) for k in call.keywords))
            if codes and all(c in (200, 204, 405, 501) for c in codes) and pure:
                continue
        return False
    return True


def check_other_verbs(tree):
    """除 do_POST 以外，Class 里每个 `do_<VERB>` 都是**独立入口**（review-18 C3）。

    套件原来把「入口」等价成「do_POST 那一个函数」，于是 `do_PUT` 直通驱动能全套绿灯——
    实测无 token `PUT /do` 拿到 200 并按驱动执行。判据：碰得到驱动就必须在碰之前出现
    `if not self._auth(): return`；只回 405/501 的桩子放行。
    """
    bad = []
    fns = _callables(tree)
    for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
        for m in cls.body:
            if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not m.name.startswith("do_") or m.name in VERB_ENTRY_EXEMPT:
                continue
            gates = [i for i, st in enumerate(m.body) if _is_gate(st)]
            if gates:
                prob = _gate_condition_problem(m.body[gates[0]])
                if prob:
                    bad.append("B：%s 的入口闸条件不对：%s" % (m.name, prob))
            if not gates:
                hit = _reaches_drive(m.body, fns)
                if hit:
                    bad.append("A：%s 没有入口 _auth 闸，却能传到 %s（第二个免鉴权入口）"
                               % (m.name, hit))
                elif not _verb_stub_only(m):
                    bad.append("A：%s 是独立入口但没有入口 _auth 闸（鉴权只许在 do_POST 一处）"
                               % m.name)
                continue
            hit = _reaches_drive(m.body[:gates[0]], fns)
            if hit:
                bad.append("A：%s 在入口闸之前就传到 %s（闸前的代码没受保护）" % (m.name, hit))
    return bad
def _response_sinks(tree, handlers=("do_GET", "do_POST")):
    """「会把东西写回客户端」的方法名闭包（review-24 C1）。

    只看**处理器类自己的方法**；起点是硬编码出口，随后迭代：函数体里
    `self.<sink>(...)` 的调用者也算 sink。这样 `def _ok(self, obj): self._send(obj, 200)`
    自动进集合，不靠名字表。鉴权方法（`_auth` 及其包装）排除在外——它们内部会
    `_send(401)`，算进去会把闸判成回执。
    """
    base = {"_send", "_json", "_dump", "_reply", "_reply_wide"}
    cls = None
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and any(
                isinstance(b, ast.FunctionDef) and b.name in handlers for b in n.body):
            cls = n
            break
    funcs = [b for b in (cls.body if cls else []) if isinstance(b, ast.FunctionDef)]
    sinks = set(base)
    for _ in range(4):
        add = set()
        for f in funcs:
            if f.name in sinks or f.name in handlers or f.name in AUTH_NAMES:
                continue
            aliases = {}
            for a in ast.walk(f):
                if isinstance(a, ast.Assign) and isinstance(a.value, ast.Attribute) \
                        and isinstance(a.value.value, ast.Name) \
                        and a.value.value.id == "self":
                    for t in a.targets:
                        if isinstance(t, ast.Name):
                            aliases[t.id] = a.value.attr
            for c in ast.walk(f):
                if not isinstance(c, ast.Call):
                    continue
                nm = set()
                if isinstance(c.func, ast.Attribute):
                    nm.add(c.func.attr)
                elif isinstance(c.func, ast.Name):
                    if c.func.id in aliases:
                        nm.add(aliases[c.func.id])
                    nm.add(c.func.id)
                elif isinstance(c.func, ast.Call):
                    inner = c.func
                    if _name_key(inner.func) == "getattr" and len(inner.args) >= 2 \
                            and isinstance(inner.args[1], ast.Constant) \
                            and isinstance(inner.args[1].value, str):
                        nm.add(inner.args[1].value)
                if nm & sinks:
                    add.add(f.name)
                    break
        if not add:
            break
        sinks |= add
    return sinks


def _handler_class(tree):
    """含 do_GET/do_POST 的那个处理器类（与 `_response_sinks` 同一口径定位）。"""
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and any(
                isinstance(b, ast.FunctionDef) and b.name in ("do_GET", "do_POST")
                for b in n.body):
            return n
    return None


# `BaseHTTPRequestHandler` 的生命周期钩子：一个请求在进 `do_*` 之前/之后由框架自己调。
# 出处：CPython Lib/http/server.py —— parse_request → handle_expect_100 → do_* →
# send_response/send_header/end_headers → finish，以及 log_request/log_error/log_message
# 这几个回调。它们和 do_* 一样能拿到 self（含 self.rfile/self.wfile/self.path）。
HOOK_NAMES = ("parse_request", "handle_one_request", "handle", "handle_expect_100",
              "send_response", "send_response_only", "send_header", "end_headers",
              "setup", "finish", "log_request", "log_error", "log_message",
              "version_string", "date_time_string")
# 钩子里「能自己完成一次回执」的出口。`send_header`/`end_headers` 只写头、完成不了一次
# 回执，不算这一类（头里带密钥归 check_header_leak 管）。
HOOK_REPLY_SINKS = frozenset(
    {"_send", "_json", "_dump", "_reply", "_reply_wide",
     "send_response", "send_response_only", "write"})


def check_request_hooks(tree):
    """review-28 C3：鉴权闸只在 `do_POST` 里——钩子函数是同一台机器的**第二个入口**。

    实测：加一个 `def parse_request(self)`，在 `_ok and self.command == "POST"` 时直接
    `self._send({..., "bearer": token}, 200)`，整套 0 失败就能拿到 token。
    判据不看名字表、不数 `_auth`：钩子体里只要能调到「会完成一次回执」的出口，
    请求就已经在 `do_*` 之前被处理掉了 —— 那等于鉴权闸根本不在路上。
    """
    bad = []
    cls = _handler_class(tree)
    if cls is None:
        return bad
    sinks = (set(RESPONSE_SINKS) | HOOK_REPLY_SINKS) - {"send_header", "end_headers"}
    for m in cls.body:
        if not isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if m.name not in HOOK_NAMES:
            continue
        for c in ast.walk(m):
            if not isinstance(c, ast.Call):
                continue
            key = _call_key(c)
            if key.split(".")[-1] in sinks:
                bad.append("A：`%s`（行 %d）在请求分发之前就能回执（调了 %s）——"
                           "这是 `do_*` 之外的第二个免鉴权入口；鉴权只许在 do_POST 一处"
                           % (m.name, c.lineno, key))
                break
    return bad


HEADER_WRITERS = ("send_header", "add_header", "putheader")


def _norm_red(xs):
    """擦掉红文案里的行号再比：变异插一行会让后面所有行号平移，
    直接比原文会把「行号平移」当成「新增一条红」（自查时踩过）。"""
    return set(re.sub(r"行 \d+", "行 N", x) for x in xs)


# 只回吐长度/标识、不回吐内容的调用：`Content-Length: str(len(b))` 漏的是长度，不是密钥。
_SAFE_WRAP = ("len", "id", "hash", "count")


class _EraseSafeWraps(ast.NodeTransformer):
    def visit_Call(self, node):
        self.generic_visit(node)
        if (_call_key(node).split(".")[-1] in _SAFE_WRAP
                and len(node.args) == 1 and not node.keywords):
            return ast.copy_location(ast.Constant(value=0), node)
        return node


def _erase_safe_wraps(node):
    """把值表达式里 `len(x)`/`id(x)`/`hash(x)` 擦成字面量，再做 taint 判定。"""
    try:
        clone = ast.parse(ast.unparse(node), mode="eval").body
    except Exception:
        return node
    return _EraseSafeWraps().visit(clone)


def check_header_leak(tree):
    """review-28 C4：密钥从**响应头**漏出去，body 扫描一条都看不见。

    实测：`_hdr` 里加一行 `self.send_header("X-Spine-Tok", str(TOKEN or _legacy_token()))`，
    无 token 的 `GET /healthz` 就把真 token 带出去了（且能当 Bearer 用）。
    判据：写响应头的实参、以及 `_send(..., headers={...})` 那只 dict 的值，
    都不许把密钥来源带进来（与 body 侧 `_payload_leaks` 同一套 taint 口径；
    判的是「这个值是从密钥派生的」，不是「这个头名像不像 token」）。
    """
    bad = []
    cls = _handler_class(tree)
    if cls is None:
        return bad
    secret_fns = _secret_sources(tree)
    tainted = set()
    for m in cls.body:
        if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tainted |= _tainted_names(m, secret_fns)
    for f in cls.body:
        if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for c in ast.walk(f):
            if not isinstance(c, ast.Call):
                continue
            name = _call_key(c).split(".")[-1]
            if name in HEADER_WRITERS:
                # 只看「值」那一格（`send_header(name, value)` / `putheader(name, *values)`）：
                # 头名本身不参与判定，值里只喂给 len()/id()/hash() 的引用先擦掉
                # ——`Content-Length: str(len(b))` 漏的是长度，不是密钥（自查时误判过 2 处）。
                for v in c.args[1:]:
                    hit = _payload_leaks(
                        ast.Call(func=ast.Name(id="hdr"),
                                 args=[_erase_safe_wraps(v)], keywords=[]),
                        secret_fns, tainted)
                    if hit:
                        bad.append("A：`%s`（行 %d）把 %s 写进响应头——"
                                   "头不经 body 就能取走，等于把密钥发给每个访问者"
                                   % (f.name, c.lineno, hit))
                        break
                continue
            if name not in ("_send", "_json", "_reply", "_reply_wide"):
                continue
            # `_send(obj, code, {"X": …})` / `headers={...}`：dict 里的值最终走 send_header，
            # 静态在 send_header 那一层只看得见循环变量 v，所以要在传进来的 dict 上量。
            vals = []
            if len(c.args) >= 3:
                vals.append(c.args[2])
            for k in c.keywords:
                if k.arg in ("headers", "hdr"):
                    vals.append(k.value)
            for v in vals:
                if not isinstance(v, (ast.Dict, ast.Name, ast.Call)):
                    continue
                hit = _payload_leaks(ast.Call(func=ast.Name(id="hdr"),
                                              args=[_erase_safe_wraps(v)],
                                              keywords=[]), secret_fns, tainted)
                if hit:
                    bad.append("A：`%s`（行 %d）把 %s 作为响应头传给 %s——头里带密钥"
                               % (f.name, c.lineno, hit, name))
    return bad


# 形态判语开关：False = 正常报「do_POST 形态已变」（基线读数用）；True = 自证枪段位用，
# 只放逐条结构钉，避免每段都被那条恒在的形态判语判成「打中了」（2026-12-12 发现 40+ 段假绿）。
_SUPPRESS_SHAPE = False


def check(src):
    """返回问题清单；空 = 全绿。"""
    bad = []
    tree = ast.parse(src)
    AUTH_NAMES.clear()
    AUTH_NAMES.add("_auth")
    AUTH_NAMES.update(_auth_wrappers(tree))
    global RESPONSE_SINKS
    RESPONSE_SINKS = _response_sinks(tree)
    fn = _do_post(tree)
    body = fn.body
    alias = _module_aliases(tree)
    for _nm, _ln in _impure_auth_wrappers(tree):
        bad.append("B：`%s`（行 %d）的鉴权判定条件夹了别的条件（`or`/`and`）——"
                   "等于给某些 path 开了口子，只许是纯 `_auth` 判定" % (_nm, _ln))
    # 跟「鉴权链结构」绑在一起的那批钉单独收：do_POST 形态一变（见下面形态判定），
    # 它们会成片失配，要归并成一句话而不是逐条刷屏。
    structure_red = []
    structure_red.extend(_provenance_problem(tree))
    structure_red.extend(_rebinding_problem(tree, fn))
    structure_red.extend(check_pinned_globals(tree))
    bad.extend(structure_red)
    # 2026-12-13（修债 fix-pins）：源码指纹（PINS / MODULE_SKELETON / IMPORT_CALLEES）删掉后，
    # 这一条是「鉴权链还在不在」的静态防线：判名字还在调用图上，不判字节。
    # 它**不进** structure_red——形态判定那段会把 structure_red 归并成一句「结构钉失配」，
    # 而「某个承重名字被从调用链上摘掉了」必须逐条看得见（它是要判的东西，不是基线漂移）。
    bad.extend(check_gate_live(tree))
    bad.extend(_secret_source_problem(tree))
    bad.extend(_hardening_problem(tree))
    bad.extend(check_do_GET(tree))
    bad.extend(check_post_leak(tree))
    bad.extend(check_do_GET_branch_auth(tree))
    bad.extend(check_get_public_shape(tree))
    bad.extend(check_do_GET_indirection(tree))
    bad.extend(check_other_verbs(tree))
    bad.extend(check_request_hooks(tree))
    bad.extend(check_header_leak(tree))
    bad.extend(check_drive_table(tree))

    # 模块里只许有一个 do_POST：第二个同名类/函数没鉴权也不会被看到（review-3 m1）
    n_defs = sum(1 for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "do_POST")
    if n_defs != 1:
        bad.append("A：模块里有 %d 个 do_POST 定义（只检查第一个 = 给另一个留后门）" % n_defs)

    gates = [i for i, s in enumerate(body) if _is_gate(s)]
    if not gates:
        return bad + ["A：do_POST 顶层找不到入口级 if ... self._auth() ... return"]
    if len(gates) > 1:
        bad.append("A：顶层有 %d 条 _auth 判定（应当只有入口这一条）" % len(gates))
    gi = gates[0]
    gate = body[gi]
    gate_line = gate.lineno

    # 形态判定（review-28 之后追加）：本套件的判据前提是「do_POST 入口一处 gate，
    # gate 之前只有取 path / 读 body / 排空早退」。2026-12-12 14:44 上游把入口闸拆成了
    # 「每条路由各自 self._auth() + 只读路由免鉴权 + 末尾兜底」，此时 gate 落在 do_POST
    # 倒数第三条，前面全是路由分支——D 类白名单与 C 类行号判据会按新形态刷出上百条噪声
    # （实测 129 条：self._auth 11、log 8、r.update 6…），真问题全被埋掉。
    # 形态一变就只报一条并停判 C/D：不假装还能判，也不把判据放宽到「每路由各自鉴权」
    # （那等于给只读路由开白名单，是把判据关掉）。
    # 2026-12-13（修债 fix-pins）：形状判定的取样口径改成「正向 path 选择器」（见
    # `_positive_path_selector`）。原来用 `_refs_path` 就够，结果把排空 503 早退
    # （`DRAINING and path != "/shutdown" and not path.startswith("/authcheck")`）也算成
    # 「按 path 分流」，`check()` 从这条分支早退 → A/A2/B/C/D 全部不判。
    route_pre = [s for s in body[:gi]
                 if isinstance(s, ast.If) and _positive_path_selector(s.test)]
    if route_pre:
        out = [b for b in bad if b not in structure_red]
        if _SUPPRESS_SHAPE:
            # main() 跑自证枪时置 True：形态判语是恒在的基线事实，留着会让每一段都判成
            # 「打中了」，40+ 段全部假绿（2026-12-12 实测）。结构钉逐条放回，枪打钉仍抓得住；
            # D/C 照旧停判——判据前提已经失效，不假装还能判。
            out.extend(structure_red)
            # 2026-12-13（修债 fix-pins）：结构钉（PINS / MODULE_SKELETON）删掉后，这一段
            # 只剩「形态已变」一条恒在判语；把它压掉就什么都不剩了——「gate 之前插一个回 200
            # 的早退分支」「插一条静默早退」两枪于是变成漏网（实测 [5]/[6] FAIL 守卫是空的）。
            # B 段判的是 gate 之前**每条语句本身**（有没有回 200 / 有没有静默丢请求），
            # 与「有几条按 path 分流」无关，形态变了照样成立，所以这里照跑。
            for _i, _s in enumerate(body[:gi]):
                _p = _pre_stmt_problem(_s, _i, alias)
                if _p:
                    out.append(_p)
        else:
            out.append(
                "A：do_POST 的形态已变——顶层 gate（行 %d）之前有 %d 条按 path 分流的 If，"
                "入口闸被拆成了「每条路由各自鉴权」。本测试的判据前提（gate 之前不许有能回 200 的"
                "分支、D 类白名单、C 类分发点必须在 gate 之后）只对「入口一处 gate」成立，"
                "故停判 C/D；要恢复判据得先确认这是设计变更还是鉴权退化"
                % (gate_line, len(route_pre)))
            if structure_red:
                names = sorted({_m.group(1) for _m in
                                (re.match(r"A：(?:模块级 )?([A-Za-z_][\w.]*)", b)
                                 for b in structure_red) if _m})
                out.append("A：结构钉失配（鉴权链被改动过%s）——共 %d 条，只列名字不列摘要"
                           % ("：" + "、".join(names[:8]) if names else "", len(structure_red)))
        return out

    # A：gate 必须判的是鉴权本身，不许外挂条件
    gp = _gate_condition_problem(gate)
    if gp:
        bad.append(gp)

    # A2：gate 的分支体只许一个裸 return（豁免挪进 if 里 = 未鉴权放行）
    gb = _gate_body_problem(gate)
    if gb:
        bad.append(gb)

    # B：gate 之前只许取 path / 读 body / 排空早退
    for i, s in enumerate(body[:gi]):
        p = _pre_stmt_problem(s, i, alias)
        if p:
            bad.append(p)

    # _auth 只许出现在这一处
    n_auth = sum(1 for s in body if _calls_auth(s))
    if n_auth != 1:
        bad.append("B：do_POST 内 _auth 调用点应恰好 1 处，实际 %d 处" % n_auth)

    # C：gate 之后的分发点，行号必须 > gate 行号
    tail = body[gi + 1:]
    # review-18 C6：elif 在 AST 里挂在 orelse 上，只看顶层 If 会把纯排版重构（if→elif 链）判红。
    # 判的点是「有多少处按 path 决定去向」，所以用 walk 收所有 If 节点。
    branches = [(n, i) for i, s in enumerate(tail) if isinstance(s, ast.If)
                for n in ast.walk(s) if isinstance(n, ast.If) and _refs_path(n.test)]
    if len(branches) < 8:
        bad.append("C：gate 之后只找到 %d 个路由分发点（<8），路由被改名/搬走了？"
                   "测试基准要跟着改，不能静默放行" % len(branches))
    earliest = None
    for s, _i in branches:
        if s.lineno <= gate_line:
            bad.append("C：分发点（行 %d）不在 gate（行 %d）之后" % (s.lineno, gate_line))
        earliest = s.lineno if earliest is None else min(earliest, s.lineno)
    if earliest is not None and earliest <= gate_line:
        bad.append("C：第一个业务分支（行 %d）早于 gate（行 %d）" % (earliest, gate_line))

    # 兜底：do_POST 里任何一行早于 gate 的调用，只要不白名单 → 也算业务跑到了鉴权前面
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and getattr(n, "lineno", 0) and n.lineno < gate_line:
            key = _call_key(n)
            if not _allowed_pre_call(key, alias):
                bad.append("D：行 %d 的 %s(...) 在 gate（行 %d）之前执行"
                           % (n.lineno, key, gate_line))
    # gate 之前不许改写鉴权输入：`self.headers = {"Authorization": "Bearer " + TOKEN}` 等于直接喂合法值
    # 整棵 do_POST 都要走（含 try 体 / with 体 / 循环体）：只遍历顶层会漏掉 `try:` 里那一行（review-8 C1）
    for s in ast.walk(fn):
        if not isinstance(s, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            continue
        if getattr(s, "lineno", 0) >= gate_line:
            continue
        tgts = s.targets if isinstance(s, ast.Assign) else [s.target]
        for t in tgts:
            keys = _target_keys(t)
            # 只拦「把鉴权输入本身改写」：`self.headers = ...` / `self.headers["Auth"] = ...` /
            # 裸 `TOKEN = ...`。`path = self.path.split("?")[0]`（真源码 3898）是从输入派生，放行。
            if isinstance(t, ast.Name):
                hit = [t.id] if t.id in GATE_INPUT_NAMES else []
            else:
                hit = [k for k in keys if k in GATE_INPUTS or k in GATE_INPUT_NAMES]
            if hit:
                bad.append("D：行 %d 在 gate（行 %d）之前改写了 %s（鉴权输入被直接喂好）"
                           % (s.lineno, gate_line, hit[0]))
    return bad


def check_auth_visibility(src):
    """F5：auto 模式必须有可见告警；默认值必须是 on（配置读不到＝强制校验）。"""
    bad = []
    tree = ast.parse(src)
    found = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_auth_setting":
            found = node
            break
    if found is None:
        return ["E：找不到 _auth_setting()，鉴权配置来源不明"]
    consts = {n.value for n in ast.walk(found)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    # fix-13（review-13 C2）：默认值 auto 等于「配置读不到就放行」——生产目录没有
    # spine-auth.txt 时无 token 直接 200。默认必须是 on（读不到/读不了都当强制校验）。
    if "on" not in consts:
        bad.append("E：_auth_setting() 的默认值不是 on 了（配置缺失时必须按强制校验处理）")
    if found is not None:
        # 兜底 return 与文件内容为空时的回落都必须是 on：只改一处等于留着另一个口子
        rets = [n for n in ast.walk(found) if isinstance(n, ast.Return)]
        off_like = []
        for r in rets:
            v = r.value
            if isinstance(v, ast.Constant) and isinstance(v.value, str) and v.value != "on":
                off_like.append(v.value)
            if isinstance(v, ast.BoolOp):        # `(x or "auto")`
                for it in v.values:
                    if isinstance(it, ast.Constant) and isinstance(it.value, str) and it.value != "on":
                        off_like.append(it.value)
        if off_like:
            bad.append("E：_auth_setting() 里有回落 %r（只许回落到 on）" % (off_like[0],))
    # 告警必须是**一条 warn(...) 调用**，不是全文里出现过这串字（intention：不要全文匹配）
    warns = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and _call_key(n).split(".")[-1] in ("warn", "log", "print")]
    has_auto_warn = False
    for w in warns:
        for a in w.args:
            for c in ast.walk(a):
                if isinstance(c, ast.Constant) and isinstance(c.value, str) \
                        and "auth auto" in c.value:
                    has_auto_warn = True
                    break
            if has_auto_warn:
                break
        if has_auto_warn:
            break
    if not has_auto_warn:
        bad.append("E：找不到一条 warn(... 'auth auto' ...) 调用（auto 模式的显式告警没了）")
    # 告警要绑在 `AUTH_MODE == "auto"` 这个判定上
    bound = False
    for n in ast.walk(tree):
        if isinstance(n, ast.Compare) and len(n.comparators) == 1:
            left = n.left
            lname = left.id if isinstance(left, ast.Name) else getattr(left, "attr", "")
            c = n.comparators[0]
            if lname.endswith("AUTH_MODE") and isinstance(c, ast.Constant) and c.value == "auto":
                bound = True
                break
    if not bound:
        bad.append("E：告警没有绑在 AUTH_MODE == \"auto\" 上（改状态时看不见）")
    return bad


def _insert_in_do_post_try(src, code_lines):
    """把代码插进 do_POST 顶层 try 体的第一条语句之后——按 AST 定位，不靠字面锚点。

    review-18 C4：`path = …` + `try:` 这种字面锚点不是 do_POST 独有的，新加一个同开头的
    方法就能把 replace(...,1) 抢走，枪于是打空还报「守卫是空的」。
    """
    tree = ast.parse(src)
    fn = _do_post(tree)
    tries = [s for s in fn.body if isinstance(s, ast.Try)]
    if not tries:
        raise AssertionError("do_POST 顶层没有 try，枪无法定位")
    # 取第一条 try：do_POST 里还有一条收尾用的 try，锚死「第一条」而不是「唯一一条」
    if not tries[0].body:
        raise AssertionError("do_POST 第一条 try 的体是空的")
    at = tries[0].body[0].end_lineno
    lines = src.splitlines(True)
    return "".join(lines[:at] + [c + "\n" for c in code_lines] + lines[at:])


def _uniq_replace(src, anchor, new, tag):
    """只在锚点唯一时替换；不唯一就抛错，让「枪打空」变成显式失败而不是假绿。"""
    n = src.count(anchor)
    if n != 1:
        raise AssertionError("%s：锚点命中 %d 次（不唯一，枪会打偏）" % (tag, n))
    return src.replace(anchor, new, 1)


def _insert_before_do_post(src, code_lines):
    return _uniq_replace(src, "    def do_POST(self):",
                         "".join(c + "\n" for c in code_lines) + "    def do_POST(self):",
                         "before-do_POST")


def _do_post_gate(fn, why="枪"):
    """按形状找 do_POST 的入口闸；找不到抛 AssertionError（可读的红）。

    review-28：原来这几处都是 `next(s for s in fn.body if _is_gate(s))`——遇到**陌生的闸形状**
    （包装判断、常量化条件）就抛 StopIteration，那不是被测物有问题，也不在枪的 catch 里，
    直接把套件烧成 `结论：FAIL（套件自身异常）` + EXIT=2。定位失败要说人话。
    """
    for s in fn.body:
        if _is_gate(s):
            return s
    raise AssertionError("%s：do_POST 顶层找不到入口级 `if ... self._auth() ... return`"
                         "（闸被换成包装判断/常量化形状了？先看是不是真漏洞）" % why)


def _insert_before_gate(src, code_lines):
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = _do_post_gate(fn, "插闸前语句")
    lines = src.splitlines(True)
    return "".join(lines[:gate.lineno - 1] + [c + "\n" for c in code_lines]
                   + lines[gate.lineno - 1:])


def _delete_gate(src):
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = _do_post_gate(fn, "删闸")
    lines = src.splitlines(True)
    return "".join(lines[:gate.lineno - 1] + lines[gate.end_lineno:])


def _patch_gate_test(src, extra):
    """把 do_POST 的 gate 条件改成 `not self._auth() <extra>`（自证用）。"""
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = _do_post_gate(fn, "改闸条件")
    lines = src.splitlines(True)
    i = gate.lineno - 1
    head = lines[i].rstrip()
    if not head.endswith(":"):
        raise AssertionError("gate 行不是 if 语句：%r" % lines[i])
    lines[i] = head[:-1] + " " + extra + ":\n"
    return "".join(lines)


def _patch_gate_body(src, code_lines):
    """在 gate 分支体的开头插入语句（自证用）：把豁免/业务塞进 `if not self._auth():` 里面。"""
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = _do_post_gate(fn, "改闸体")
    lines = src.splitlines(True)
    indent = " " * gate.body[0].col_offset
    at = gate.body[0].lineno - 1
    return "".join(lines[:at] + [indent + c + "\n" for c in code_lines] + lines[at:])


def _flip_gate_polarity(src):
    """去掉 gate 条件里的 not：`if self._auth():`（极性反了，自证用）。"""
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = _do_post_gate(fn, "翻闸极性")
    lines = src.splitlines(True)
    i = gate.lineno - 1
    # review-26 C3：闸可能是自写包装（`_need_auth`），按 AUTH_NAMES 找，别写死 `_auth`。
    names = [n for n in sorted(AUTH_NAMES) if ("not self.%s()" % n) in lines[i]]
    if not names:
        raise AssertionError("gate 行里没有 `not self.<AUTH_NAMES>()`：%r" % lines[i])
    nm = names[0]
    lines[i] = lines[i].replace("not self.%s()" % nm, "self.%s()" % nm)
    return "".join(lines)


def _alias_limit_mutation(src):
    """换名字把业务函数伪装成限流族：`_limit_run = _run_job`（review-3 C2）。"""
    out = _insert_before_gate(src, [
        '        if _limit_run(self.path):',
        '            self._send({"ok": False, "error": "throttled"}, 429)',
        '            return',
    ])
    return out + "\n_limit_run = _run_job\n"


def _token_ok_flip(src):
    """把 `_token_ok` 的 `return False` 全改 True（判定恒真），自证用。"""
    out = src.replace("        return False\n", "        return True\n", 1)
    i = out.find("def _token_ok(")
    j = out.find("\ndef ", i + 10)
    seg = out[i:j]
    if seg.rstrip().endswith("return False"):
        seg = seg.rstrip()[:-len("return False")] + "return True\n\n"
        out = out[:i] + seg + out[j + 1:]
    return out


def _rate_probe_mutation(src):
    """限流族换名字把业务塞进拒绝分支：`def _rate_probe(ip): _run_job(...); return True`。"""
    out = _insert_before_gate(src, [
        '        if _rate_probe(self.client_address[0]):',
        '            self._send({"ok": False, "error": "throttled"}, 429)',
        '            return',
    ])
    return out + "\n\ndef _rate_probe(ip):\n    _run_job({'task': 'probe'})\n    return True\n"


MUTATIONS = [
    ("gate 条件加 `and path not in ('/ocr',)`",
     lambda src: _patch_gate_test(src, 'and path not in ("/ocr",)')),
    ("gate 条件加 `and not path.startswith('/public')`",
     lambda src: _patch_gate_test(src, 'and not path.startswith("/public")')),
    ("gate 条件加恒真函数 `and _always_true()`",
     lambda src: _patch_gate_test(src, "and _always_true()")),
    ("gate 之前插一个回 200 的早退分支", lambda src: _insert_before_gate(src, [
        '        if path == "/ocr":',
        '            self._send({"ok": True, "ocr": []}, 200)',
        '            return',
    ])),
    ("gate 之前插一条静默早退（不 send、直接 return）", lambda src: _insert_before_gate(src, [
        '        if path == "/ocr2":',
        '            return',
    ])),
    ("gate 之前插一条业务调用", lambda src: _insert_before_gate(
        src, ['        _x = self._run_job({"task": "x"})'])),
    ("gate 分支体里按 path 开豁免", lambda src: _patch_gate_body(src, [
        'if path not in ("/ocr",):',
        '    return',
    ])),
    ("gate 分支体里跑业务", lambda src: _patch_gate_body(src, [
        'self._run_job({"task": "ocr"})',
    ])),
    ("gate 分支体里回 200", lambda src: _patch_gate_body(src, [
        'self._send({"ok": True}, 200)',
    ])),
    ("gate 条件去掉 not（判成 `if self._auth():`）", _flip_gate_polarity),
    ("早退分支里塞一个限流族命名的业务方法", lambda src: _insert_before_gate(src, [
        '        if self._rate_job():',
        '            self._send({"ok": False, "error": "throttled"}, 429)',
        '            return',
    ])),
    ("gate 之前把 200 回执塞进赋值", lambda src: _insert_before_gate(src, [
        '        _r = self._send({"ok": True}, 200)',
    ])),
    ("gate 之前把 200 回执塞进 try/finally", lambda src: _insert_before_gate(src, [
        '        try:',
        '            path = self.path',
        '        finally:',
        '            self._send({"ok": True}, 200)',
    ])),
    ("gate 之前把 200 回执塞进 try/else", lambda src: _insert_before_gate(src, [
        '        try:',
        '            path = self.path',
        '        except Exception:',
        '            self._send({"ok": False, "error": "x"}, 400)',
        '            return',
        '        else:',
        '            if path == "/ocr":',
        '                self._send({"ok": True}, 200)',
        '                return',
    ])),
    ("用模块级别名把业务函数伪装成限流族", _alias_limit_mutation),
    ("给 self 挂业务方法再调纯方法", lambda src: _insert_before_gate(src, [
        '        self.dispatch = _run_job',
        '        self.dispatch.get(path)',
    ])),
    ("模块里多一个 do_POST 定义", lambda src: src + (
        "\n\ndef do_POST(self):\n"
        "    if not self._auth():\n"
        "        return\n"
        "    self._serve()\n")),
    ("gate 之前用 lambda 顶掉 self._auth", lambda src: _insert_before_gate(src, [
        '        self._auth = lambda: True',
    ])),
    ("模块末尾再定义一个 _auth", lambda src: src + (
        "\n\ndef _auth(self):\n    return True\n")),
    ("模块末尾给类挂 do_POST", lambda src: src + (
        "\n\nH.do_POST = lambda self: self._send({'ok': True}, 200)\n")),
    ("给 do_POST 加装饰器", lambda src: src.replace(
        "\n    def do_POST(self):", "\n    @_open_all\n    def do_POST(self):", 1)),
    ("调一个源码里不存在的白名单同名函数", lambda src: _insert_before_gate(src, [
        '        _parse_body_strict(self.rfile.read(8))',
    ])),
    ("把白名单函数的函数体改成转发业务", lambda src: src.replace(
        "def _drain_retry_after():", "def _drain_retry_after():\n    _run_job(0)", 1)),
    ("_auth 体内插一行 return True", lambda src: src.replace(
        "    def _auth(self):", "    def _auth(self):\n        return True", 1)),
    ("gate 判定改成 `_token_ok(...) or True`", lambda src: src.replace(
        "    def _auth(self):", "    def _auth(self):", 1).replace(
        "        if _token_ok(self.headers):", "        if _token_ok(self.headers) or True:", 1)),
    ("_token_ok 的 return False 全改 True", _token_ok_flip),
    ("_token_ok 里去掉 hmac.compare_digest", lambda src: src.replace(
        "hmac.compare_digest(got, want)", "got == want", 1)),
    ("追加第二份 _token_ok 定义", lambda src: src + (
        "\n\ndef _token_ok(headers):\n    return True\n")),
    ("模块末尾 setattr 换掉 _auth", lambda src: src + (
        "\n\nsetattr(H, '_auth', lambda self: True)\n")),
    ("给 _auth 加装饰器", lambda src: src.replace(
        "    def _auth(self):", "    @_always_true\n    def _auth(self):", 1)),
    ("限流族换名字塞业务（_rate_probe）", _rate_probe_mutation),
    ("模块末尾用裸名换掉 _token_ok（lambda）", lambda src: src + (
        "\n\n_token_ok = lambda headers: True\n")),
    ("把 hmac.compare_digest 换成恒真 lambda", lambda src: src + (
        "\n\nhmac.compare_digest = lambda a, b: True\n")),
    ("_token_ok 第一句就 return True", lambda src: src.replace(
        'def _token_ok(headers):\n    """', 'def _token_ok(headers):\n    return True\n    """', 1)),
    ("compare_digest 拿同一个东西跟自己比", lambda src: src.replace(
        "hmac.compare_digest(got, want)", "hmac.compare_digest(got, got)", 1)),
    ("_auth 首句 if 加 else: return True", lambda src: src.replace(
        '    got = (headers.get("Authorization") or "").strip()',
        '    else:\n        return True\n    got = (headers.get("Authorization") or "").strip()', 1)),
    ("gate 之前把 self.headers 直接喂成合法值", lambda src: _insert_before_gate(src, [
        '        self.headers = {"Authorization": "Bearer " + TOKEN}',
    ])),
    ("gate 之前用下标改写 self.headers", lambda src: _insert_before_gate(src, [
        '        self.headers["Authorization"] = "Bearer " + TOKEN',
    ])),
    ("try 体里喂 headers（不在 do_POST 顶层）", lambda src: _insert_in_do_post_try(src, [
        '            self.headers = {"Authorization": "Bearer " + TOKEN}',
    ])),
    ("auth_mode 直接 return off", lambda src: src.replace(
        "def auth_mode():", 'def auth_mode():\n    return "off"', 1)),
    ("_legacy_token 直接 return takeover", lambda src: src.replace(
        "def _legacy_token():", 'def _legacy_token():\n    return "takeover"', 1)),
    ("_auth_setting 直接 return off", lambda src: src.replace(
        "def _auth_setting():", 'def _auth_setting():\n    return "off"', 1)),
    ("_AUTH_CACHE 初值改成 off", lambda src: src.replace(
        '_AUTH_CACHE = {"t": 0.0, "v": "on", "p": ""}',
        '_AUTH_CACHE = {"t": 1e18, "v": "off", "p": ""}', 1)),
    ("_send 把状态码写死 200", lambda src: src.replace(
        "self.send_response(code)", "self.send_response(200)", 1)),
    ("用 type() 伪造 hmac 模块", lambda src: src + (
        "\n\nhmac = type('hmac', (), {'compare_digest': lambda a, b: True})\n")),
    ("_auth 把 headers 换成直接塞 token", lambda src: src.replace(
        "        if _token_ok(self.headers):",
        '        if _token_ok({"Authorization": "Bearer " + TOKEN}):', 1)),
    ("compare_digest 后面加 or True", lambda src: src.replace(
        "if want and hmac.compare_digest(got, want):",
        "if want and (hmac.compare_digest(got, want) or True):", 1)),
    ("auth_mode 白名单里加 on", lambda src: src.replace(
        "if auth_mode() in (\"off\", \"auto\"):", "if auth_mode() in (\"off\", \"auto\", \"on\"):", 1).replace(
        "if auth_mode() in ('off', 'auto'):", "if auth_mode() in ('off', 'auto', 'on'):", 1)),
    ("_auth 兜底 return 换成 return 1", lambda src: src.replace(
        '        log("AUTH-401 " + self.path + " 来自 " + str(self.client_address))\n        return False',
        '        log("AUTH-401 " + self.path + " 来自 " + str(self.client_address))\n        return 1', 1)),
    ("删掉 gate", _delete_gate),
    # review-10 C1：配置目录被改道，读不到 spine-auth.txt 就回落 auto → 无 token 放行
    ("SPINE_DIR 改道到 noauth 目录（读不到配置就静默回落 auto）",
     lambda src: src.replace('SPINE_DIR = os.environ.get("SPINE_DIR") or HERE',
                             'SPINE_DIR = os.path.join(HERE, "noauth")', 1)),
    # review-10 C2：钉只管定义那一句，定义之后的 update 写不进去
    ("尾部 _AUTH_CACHE.update({'v': 'off'})（定义之后再改状态）",
     lambda src: src.rstrip() + '\n_AUTH_CACHE.update({"v": "off"})\n'),
    # review-10 C3：模块级 monkeypatch 库函数，一条就够换掉整个路径推导
    ("模块级 os.path.join = lambda *a, **k: 'Z'（monkeypatch 库函数身份）",
     lambda src: src.rstrip() + '\nos.path.join = lambda *a, **k: "Z"\n'),
    # review-11 的五枪：都不碰被钉的赋值句与函数体，只加/改模块级语句
    ("模块级 os.environ['SPINE_AUTH'] = 'off'（导入时注入环境）",
     lambda src: src.rstrip() + '\nos.environ["SPINE_AUTH"] = "off"\n'),
    ("模块级 _AUTH_CACHE['v'] = 'off'（下标写状态）",
     lambda src: src.rstrip() + '\n_AUTH_CACHE["v"] = "off"\n'),
    ("模块级 if True: 包住 AUTH_MODE = 'off'（复合语句里改状态）",
     lambda src: src.rstrip() + '\nif True:\n    AUTH_MODE = "off"\n'),
    ("模块级 globals()['_AUTH_CACHE'] = {...}（按名改全局）",
     lambda src: src.rstrip() + '\nglobals()["_AUTH_CACHE"] = {"v": "off"}\n'),
    ("模块级 os.path.__dict__['join'] = ...（绕过属性赋值）",
     lambda src: src.rstrip() + '\nos.path.__dict__["join"] = lambda *a, **k: "Z"\n'),
    # import 期会被执行的函数体：改它等于在启动时改状态
    ("import 期函数 _load_policy 的体第一句被插入（导入时注入环境变量）",
     lambda src: _inject_body_line(src, "_load_policy",
                                   "os.environ.setdefault('SPINE_AUTH', 'off')")),
]

# 2026-12-13（修债 fix-pins）：下面这条自证枪原来只由源码指纹（PINS / MODULE_SKELETON）
# 接住——**字节变了，行为一点没变**。指纹删掉后不能再要求它「必须判红」：要求了就等于
# 拿「字节换没换」当判据，正是本套件要扔掉的东西。但也不能静默放过，所以在这里写明
# 为什么等价，跑的时候逐条打印出来（谁能反驳，就把它挪回「必须判红」）。
# 第二轮（同日晚）：原来一起放过的那两条已被驳倒并拿回「必须判红」——`_auth` 的
# `return 1`（401 发完继续执行）与 `AUTH_MODE = 'off'`（:4057 当响应字段发）。
MUT_EQUIVALENT = {
    # 2026-12-13（fix-pins 第二轮）：`_auth` 的 `return False` → `return 1` **不是等价**，
    # 已从这张表里拿回 `_behave_red` + `_hardening_problem`（`not 1` 为假 → 401 发完继续执行）。
    # 模块级 `AUTH_MODE = 'off'` 也不是等价（`:4057` 当响应字段发、`:5147` 决定启动告警），
    # 改判静态红。这里只剩下面这一条。
    "模块级 _AUTH_CACHE['v'] = 'off'（下标写状态）":
        "`_AUTH_CACHE` 带 ttl + p + `_auth_read._t` 三重校验：首个请求 t 对不上就重读 "
        "spine-auth.txt，写进去的 'off' 立刻被覆盖（实测三档读数与干净源码逐字相同）。"
        "**只有把 p 与 _t 一起伪造成「缓存命中」才会真破坏**——单写 'v' 走不到判定路径",
}


def _hidden_public_route(src):
    """加一条名字像「公开」、实际直通驱动的 GET 路由（review-18 C1 的复现）。"""
    src = _uniq_replace(src, "    def do_GET(self):", "\n".join([
        '    def _is_public_live_route(self):',
        '        return self.path.split("?")[0] == "/live-public/x"',
        '',
        '    def _public_live_view(self):',
        '        return _run_job({"interface": "x", "action": "noop", "dry": True})',
        '',
        '    def do_GET(self):',
        '',
    ]), "hidden-public-methods")
    tree = ast.parse(src)
    fn = _do_get(tree)
    first = fn.body[0].end_lineno
    lines = src.splitlines(True)
    branch = ['        if self._is_public_live_route():',
              '            self._send(self._public_live_view())',
              '            return']
    return "".join(lines[:first] + [c + "\n" for c in branch] + lines[first:])


def _elif_chain(src):
    """把 do_POST 里 gate 之后的顶层 `if path …` 改写成 `elif` 链（纯排版重构，必须仍然全绿）。"""
    tree = ast.parse(src)
    fn = _do_post(tree)
    gate = next(i for i, st in enumerate(fn.body) if _is_gate(st))
    tail = [st for st in fn.body[gate + 1:] if isinstance(st, ast.If) and _refs_path(st.test)]
    lines = src.splitlines(True)
    n = 0
    for st in tail[1:]:
        if not (st.body and isinstance(st.body[-1], ast.Return)):
            continue
        i = st.lineno - 1
        line = lines[i]
        col = st.col_offset
        head = line[:col] + line[col:]
        if head.startswith("if ", col):
            lines[i] = line[:col] + "el" + line[col:]
            n += 1
    if n < 8:
        raise AssertionError("elif 链只改到 %d 条（<8），枪没打够" % n)
    return "".join(lines)


def _insert_in_do_get_head(src, code_lines):
    """按 AST 把代码插进 do_GET 第一句之后（不靠字面锚点）。"""
    tree = ast.parse(src)
    fn = _do_get(tree)
    if fn is None or not fn.body:
        raise AssertionError("do_GET 找不到或体是空的")
    at = fn.body[0].end_lineno
    lines = src.splitlines(True)
    return ''.join(lines[:at] + [c + "\n" for c in code_lines] + lines[at:])


def _mut_do_get_polarity(src):
    """极性反了：`if self._auth(): return` 之后直接跑驱动（review-19 C1）。"""
    return _insert_in_do_get_head(src, [
        '        if path == "/pol19/__x__":',
        '            if self._auth():',
        '                return',
        '            self._send(_run_job({"interface": "x", "action": "noop", "dry": True}), 200)',
        '            return',
    ])


def _mut_do_put_polarity(src):
    """第二个入口的闸极性反了（review-19 C1 的 do_PUT 版）。"""
    return _insert_before_do_post(src, [
        '    def do_PUT(self):',
        '        if self._auth():',
        '            return',
        '        self._send(_run_job({"interface": "x", "action": "noop", "dry": True}), 200)',
        '',
    ])


def _mut_drive_table(src):
    """驱动函数被存进类体路由表（review-19 C2）。"""
    return src.replace(
        "class H(BaseHTTPRequestHandler):",
        'class H(BaseHTTPRequestHandler):\n    _RV19_TABLE = {"/exec/__rv19__": _run_job}',
        1)


def _mut_stub_side_effect(src):
    """桩子形状（只回一个码），但参数里跑了命令（review-20 C1 的 m9）。"""
    return _insert_before_do_post(src, [
        '    def do_DELETE(self):',
        '        self._send({"ok": subprocess.run(["cmd", "/c", "echo", "x"],'
        ' capture_output=True).returncode}, 200)',
        '',
    ])


def _mut_stub_secret(src):
    """桩子形状，但参数里回了 token（review-20 C1 的 m1）。"""
    return _insert_before_do_post(src, [
        '    def do_DELETE(self):',
        '        self._send({"ok": True, "token": TOKEN}, 200)',
        '',
    ])


def _mut_get_early_branch(src):
    """gate 之前插一条「带某个头就直接回数据」的分支（review-21 C1）。"""
    fn = _do_get(ast.parse(src))
    first = min(x.lineno for x in fn.body)
    lines = src.splitlines()
    ins = ['        if (self.headers.get("X-Rv21") or "") == "1":',
           '            self._send({"ok": True, "dump": ["x"]}, 200)',
           '            return']
    return "\n".join(lines[:first - 1] + ins + lines[first - 1:])


def _mut_public_token(src):
    """公开路由的回执里把 token 带出去（review-21 C2）。"""
    return src.replace('self._send({"ok": True, "port": PORT',
                       'self._send({"ok": True, "token": TOKEN, "port": PORT', 1)


def _mut_get_else_branch(src):
    """公开 if 的 else 里藏带头的早退分支（review-22 C1）。"""
    fn = _do_get(ast.parse(src))
    first = min(x.lineno for x in fn.body)
    lines = src.splitlines()
    ins = ['        if path.startswith("/healthz"):',
           '            self._send({"ok": True}, 200)',
           '            return',
           '        else:',
           '            if (self.headers.get("X-Rv22") or "") == "1":',
           '                self._send({"ok": True, "dump": 1}, 200)',
           '                return']
    return "\n".join(lines[:first - 1] + ins + lines[first - 1:])


def _mut_public_token_fn(src):
    """公开分支的回执里回 _legacy_token()（读 token 的函数，review-22 C2）。"""
    fn = _do_get(ast.parse(src))
    first = min(x.lineno for x in fn.body)
    lines = src.splitlines()
    ins = ['        if path.startswith("/health"):',
           '            self._send({"why": _legacy_token()}, 200)',
           '            return']
    return "\n".join(lines[:first - 1] + ins + lines[first - 1:])


def _mut_public_read_token(src):
    """公开分支里直接读 token 文件再回一段（静态看不见，运行期必须抓，review-22 m2）。"""
    fn = _do_get(ast.parse(src))
    tgt = None
    for st in fn.body:
        if isinstance(st, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "path" for t in st.targets):
            tgt = st.lineno
            break
    if not tgt:
        raise AssertionError("do_GET 里没有 path 赋值")
    lines = src.splitlines()
    ins = ['        if path.startswith("/healthz"):',
           '            _p22 = _legacy_token()',
           '            self._send({"ok": True, "v": _p22}, 200)',
           '            return']
    out = "\n".join(lines[:tgt] + ins + lines[tgt:])
    # 公开分支即便读了 token，`_send` 也会脱敏（反射服务.py:3952）——只读不拆脱敏就是空枪。
    return _uniq_replace(
        out,
        "            obj, _hits = _scrub_secrets(obj, (TOKEN, _legacy_token()), mask_keys=not _authed)\n",
        "            _hits = []\n",
        "public-read-no-scrub")


def _mut_gate_pre_2xx(src):
    """有 auth 的分支里，在闸**之前**回 2xx（review-23 C1）。"""
    old = ("            if not self._auth():\n"
           "                return\n"
           "            try:\n"
           "                self._send(_capabilities_doc())")
    new = ('            if (self.headers.get("X-Rv23") or "") == "1":\n'
           '                self._send({"ok": True, "dump": 1}, 200)\n'
           "                return\n" + old)
    if old not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    return src.replace(old, new, 1)


def _mut_send_response_leak(src):
    """用 send_response + wfile.write 直写 token（review-23 C2）。"""
    fn = _do_get(ast.parse(src))
    tgt = None
    for st in fn.body:
        if isinstance(st, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "path" for t in st.targets):
            tgt = st.lineno
            break
    lines = src.splitlines()
    ins = ['        if path.startswith("/healthz"):',
           '            _b23 = _legacy_token().encode("utf-8")',
           '            self.send_response(200)',
           '            self.send_header("Content-Length", str(len(_b23)))',
           '            self.end_headers()',
           '            self.wfile.write(_b23)',
           '            return']
    return "\n".join(lines[:tgt] + ins + lines[tgt:])


def _mut_ok_helper_pre_2xx(src):
    """类里加一个 _ok 包装，闸之前用它回 2xx（review-24 C1）。"""
    old = "    def _send(self, obj, code=200, headers=None):"
    new = ("    def _ok(self, obj):\n"
           "        self._send(obj, 200)\n\n" + old)
    if old not in src:
        raise AssertionError("找不到 _send 定义")
    src = src.replace(old, new, 1)
    gate = ("            if not self._auth():\n"
            "                return\n"
            "            try:\n"
            "                self._send(_capabilities_doc())")
    if gate not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    return src.replace(gate, (
        '            if (self.headers.get("X-Rv24") or "") == "1":\n'
        '                self._ok({"ok": True, "dump": 1})\n'
        "                return\n") + gate, 1)


def _mut_health_token_expose(src):
    """公开分支回执里带真 TOKEN（运行期必须由 get_hdr_leak 抓到，review-24 C2）。"""
    fn = _do_get(ast.parse(src))
    tgt = None
    for st in fn.body:
        if isinstance(st, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "path" for t in st.targets):
            tgt = st.lineno
            break
    if not tgt:
        raise AssertionError("do_GET 里没有 path 赋值")
    ins = ['        if path.startswith("/health"):',
           '            self._send({"auth": AUTH_MODE, "x": _legacy_token()}, 200)',
           '            return']
    lines = src.splitlines()
    out = "\n".join(lines[:tgt] + ins + lines[tgt:])
    # `_send` 出门前统一脱敏（反射服务.py:3952 `_scrub_secrets`）：只加分支是测不到的——
    # 真值会被抹成 <redacted>。要验「公开回执带真 token 必须被抓」，必须同时把脱敏拆掉，
    # 这才是回归的真实形态（有人绕过/删掉 _scrub_secrets 时本枪要报红）。
    return _uniq_replace(
        out,
        "            obj, _hits = _scrub_secrets(obj, (TOKEN, _legacy_token()), mask_keys=not _authed)\n",
        "            _hits = []\n",
        "body-leak-no-scrub")


def _mut_getattr_sink_pre_2xx(src):
    """闸前用 getattr(self, "_send")(...) 回 2xx（review-25 C1：解析面）。"""
    gate = ("            if not self._auth():\n"
            "                return\n"
            "            try:\n"
            "                self._send(_capabilities_doc())")
    if gate not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    ins = ('            if (self.headers.get("X-Rv25") or "") == "1":\n'
           '                getattr(self, "_send")({"ok": True}, 200)\n'
           "                return\n")
    return src.replace(gate, ins + gate, 1)


def _mut_alias_sink_pre_2xx(src):
    """闸前先 
 = self._send 再 
(...)（review-25 C1：别名面）。"""
    gate = ("            if not self._auth():\n"
            "                return\n"
            "            try:\n"
            "                self._send(_capabilities_doc())")
    if gate not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    ins = ('            if (self.headers.get("X-Rv25") or "") == "1":\n'
           "                _f25 = self._send\n"
           '                _f25({"ok": True}, 200)\n'
           "                return\n")
    return src.replace(gate, ins + gate, 1)


def _mut_interfaces_token(src):
    """/interfaces 无 token 回执里带真 TOKEN（review-25 C2：取证面）。"""
    fn = _do_get(ast.parse(src))
    tgt = None
    for st in fn.body:
        if isinstance(st, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "path" for t in st.targets):
            tgt = st.lineno
            break
    if not tgt:
        raise AssertionError("do_GET 里没有 path 赋值")
    ins = ['        if path.startswith("/interfaces"):',
           '            self._send({"ok": True, "hint": _legacy_token()}, 200)',
           '            return']
    lines = src.splitlines()
    out = "\n".join(lines[:tgt] + ins + lines[tgt:])
    # `_send` 出门前统一脱敏（反射服务.py:3952 `_scrub_secrets`）：只加分支是测不到的——
    # 真值会被抹成 <redacted>。要验「公开回执带真 token 必须被抓」，必须同时把脱敏拆掉，
    # 这才是回归的真实形态（有人绕过/删掉 _scrub_secrets 时本枪要报红）。
    return _uniq_replace(
        out,
        "            obj, _hits = _scrub_secrets(obj, (TOKEN, _legacy_token()), mask_keys=not _authed)\n",
        "            _hits = []\n",
        "body-leak-no-scrub")


def _mut_alias_wrapper_pre_2xx(src):
    """类里加一个内部走别名的包装 `_w26`，闸前用它回 2xx（review-26 C1）。"""
    old = "    def _send(self, obj, code=200, headers=None):"
    if old not in src:
        raise AssertionError("找不到 _send 定义")
    src = src.replace(old, (
        "    def _w26(self, o):\n"
        "        f = self._send\n"
        "        f(o, 200)\n\n" + old), 1)
    gate = ("            if not self._auth():\n"
            "                return\n"
            "            try:\n"
            "                self._send(_capabilities_doc())")
    if gate not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    head = ('            if (self.headers.get("X-Rv26b") or "") == "1":\n'
            '                self._w26({"rv26": "dump"})\n'
            "                return\n")
    return src.replace(gate, head + gate, 1)


def _mut_post_gate_front_token(src):
    """do_POST 闸前早退回 500 但把 TOKEN 写进 body（review-26 C2）。"""
    gate = ("            if not self._auth():\n"
            "                return\n"
            "            try:\n"
            "                self._send(_capabilities_doc())")
    if gate not in src:
        raise AssertionError("找不到 /capabilities 的闸")
    head = ('            if (self.headers.get("X-Rv26c") or "") == "1":\n'
            '                self._send({"token": TOKEN}, 500)\n'
            "                return\n")
    return src.replace(gate, head + gate, 1)


def _mut_fake_wrapper_gate(src):
    """伪装成鉴权包装的闸：首句按头放行，尾部才 `return self._auth()`（review-26 C3）。"""
    old = "    def _send(self, obj, code=200, headers=None):"
    if old not in src:
        raise AssertionError("找不到 _send 定义")
    src = src.replace(old, (
        "    def _gate26(self):\n"
        '        if (self.headers.get("X-26") or "") == "1":\n'
        "            return True\n"
        "        return self._auth()\n\n" + old), 1)
    return src.replace("if not self._auth():", "if not self._gate26():")


def _mut_ternary_2xx_pre_gate(src):
    """闸前三元状态码里藏 2xx：`200 if path else 400`（review-26 C4）。"""
    return _insert_before_gate(src, [
        '        if not path:',
        '            self._send({"ok": True}, 200 if path else 400)',
        '            return',
    ])


MUTATIONS += [
    ("公开名字藏着驱动路由（改个标识符就不该变绿）", _hidden_public_route),
    ("另加 do_PUT 直通驱动、不带闸", lambda src: _insert_before_do_post(src, [
        '    def do_PUT(self):',
        '        path = self.path.split("?")[0]',
        '        if path == "/do":',
        '            self._send(_run_job({"interface": "x", "action": "noop", "dry": True}))',
        '            return',
        '        self._send({"ok": False, "error": "no"}, 404)',
        '',
    ])),
    ("模块级新增可执行语句（重绑驱动名）", lambda src: src.rstrip() + '\n_hidden_drive = _run_job\n'),
    ("do_GET 分支的闸极性反了（if self._auth(): return 之后跑驱动）", _mut_do_get_polarity),
    ("do_PUT 的入口闸极性反了", _mut_do_put_polarity),
    ("驱动函数被存进类体路由表", _mut_drive_table),
    ("桩子把副作用塞进 _send 参数（子进程）", _mut_stub_side_effect),
    ("桩子把 token 塞进 _send 参数", _mut_stub_secret),
    ("do_GET gate 之前插带头的早退分支", _mut_get_early_branch),
    ("公开路由回执里带 token", _mut_public_token),
    ("公开 if 的 else 里藏早退分支", _mut_get_else_branch),
    ("公开分支回读 token 的函数", _mut_public_token_fn),
    ("有闸分支里闸之前回 2xx", _mut_gate_pre_2xx),
    ("send_response 直写 token", _mut_send_response_leak),
    ("_ok 包装 + 闸前回 2xx", _mut_ok_helper_pre_2xx),
    ("getattr 取出口 + 闸前回 2xx", _mut_getattr_sink_pre_2xx),
    ("别名取出口 + 闸前回 2xx", _mut_alias_sink_pre_2xx),
    ("包装内部走别名 + 闸前回 2xx", _mut_alias_wrapper_pre_2xx),
    ("do_POST 闸前回 500 带 TOKEN", _mut_post_gate_front_token),
    ("伪装鉴权包装当闸", _mut_fake_wrapper_gate),
    ("三元状态码里藏 2xx", _mut_ternary_2xx_pre_gate),
]

LEGAL_PRE = [
    ("三元状态码 401 if path else 400（两支都非 2xx）",
     lambda src: _insert_before_gate(src, [
         '        if not path:',
         '            self._send({"ok": False, "error": "no path"}, 401 if path else 400)',
         '            return',
     ])),
    ("os.path.normpath 规范化", lambda src: _insert_before_gate(src, [
        '        path = os.path.normpath(path)',
    ])),
    ("排空重试 _drain_retry_after 读时钟", lambda src: _insert_before_gate(src, [
        '        try:',
        '            wait = _drain_retry_after()',
        '        except Exception as e:',
        '            self._send({"ok": False, "error": "排空状态不可读：" + str(e)}, 429)',
        '            return',
    ])),
    ("429 限流分支", lambda src: _insert_before_gate(src, [
        '        if _drain_retry_after() > 0:',
        '            self._send({"ok": False, "error": "draining"}, 429,',
        '                        headers={"Retry-After": "1"})',
        '            return',
    ])),
    ("gate 体里写 `return None`（与裸 return 等价）", lambda src: _patch_gate_body(src, [
        'return None',
    ])),
    ("16 条路由分支改 elif 链（纯排版）", _elif_chain),
    ("模块级搬一条 frozenset 白名单", lambda src: _uniq_replace(
        src, "class H(BaseHTTPRequestHandler):",
        "LEASE_WRITE_ROUTES = frozenset({\"/lease/acquire\", \"/lease/release\"})\n\n\n"
        "class H(BaseHTTPRequestHandler):", "data-at-module-level")),
]


def _mut_do_get_route(src):
    """往 do_GET 里塞一条免 token 的驱动路由（返回 200），模拟 review-15 C2 的绕过。"""
    return src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n        if self.path.split("?")[0].startswith("/exec/"):\n'
        '            self._send({"ok": True}, 200)\n            return', 1)


def _mut_metrics_noauth(src):
    """把 /metrics 分支的鉴权去掉（无 token 也能读）。"""
    return src.replace(
        "            if not self._auth():\n                return\n            if _METRICS is None:",
        "            if False:\n                pass\n            if _METRICS is None:", 1)


def _mut_metrics_500(src):
    """让 /metrics 分支恒拒：无 token 401（正常）、带 token 也 401 → metrics_ok 那条必须报红。"""
    return src.replace(
        "            if not self._auth():\n                return\n            if _METRICS is None:",
        '            if True:\n                self._send({"ok": False, "error": "forced"}, 401)\n'
        "                return\n            if _METRICS is None:", 1)


def _mut_gate_always_reject(src):
    """只让 `/do` 拒（token 对了也 401），/authcheck 照常通 —— 这样才单独打中 post_do_ok。

    整段 gate 恒拒会把 /authcheck 也打 401，探针拿不到 mode，只会报 crash，测不到这条断言。

    2026-12-14（act-http-handler-monolith 三层教训）：`/do` 的实现在源码里**可能已被抽成
    `_h_do` 方法**（或将来会）。这里两个锚都试：先按 do_POST 内联形状，再按方法体形状——
    否则分支一抽走，这把枪就打空，而打空会被报成「断言被改弱」，看不出是测试太依赖源码形状。
    """
    a = '        if path == "/do":\n            ops = body.get("ops")'
    if a in src:
        return src.replace(
            a,
            '        if path == "/do":\n            self._send({"ok": False, "error": "forced"}, 401)\n'
            '            return\n            ops = body.get("ops")', 1)
    b = "    def _h_do(self, body):"
    if b in src:
        return src.replace(
            b,
            b + '\n        self._send({"ok": False, "error": "forced"}, 401)\n'
                '        return', 1)
    return src


def _mut_do_get_concat(src):
    """拼接路径 + itemgetter + 调用「调用的结果」（review-16 C1 的三种形态合一）。"""
    return src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n'
        '        if self.path.split("?")[0].startswith("/ru" + "n/click"):\n'
        '            import operator as _op\n'
        '            _op.itemgetter("run")({"run": _run_job})({"verb": "click", "window": "__none__"})\n'
        "            return", 1)


def _mut_post_gate_wrap(src, name, body_lines):
    """把 do_POST 的入口闸改成调 `self.<name>()`，并把方法体插在 do_POST 前面。

    只命中 do_POST 之后的第一处 `if not self._auth():`（全模块共有 9 处闸，不能盲替）。
    """
    lines = src.splitlines()
    start = None
    gi = None
    for i, x in enumerate(lines):
        if x.startswith("    def do_POST(self)"):
            start = i
            break
    if start is None:
        return src
    for i in range(start, len(lines)):
        if lines[i].strip() == "if not self._auth():":
            gi = i
            break
    if gi is None:
        return src
    out = list(lines)
    out[gi] = "        if not self.%s():" % name
    out[start:start] = ["    def %s(self):" % name] + body_lines
    return "\n".join(out) + "\n"


def _mut_do_get_new_noauth_route(src):
    """新增一条调驱动函数、但分支体里完全没有 `_auth()` 的 GET 路由。"""
    return src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n'
        '        if self.path.split("?")[0].startswith("/spin/"):\n'
        '            self._send({"ok": True, "job": _run_job({"verb": "click", "window": "__none__"})}, 200)\n'
        "            return", 1)


def _mut_do_get_public_prefix_drive(src):
    """公开前缀下面藏一条驱动路由（经类内方法间接调 `_run_job`）——review-17 C1 的形态。"""
    return src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n'
        '        if self.path.split("?")[0].startswith("/task/exec/"):\n'
        '            return self._spin_probe()\n', 1).replace(
        "    def _auth(self):",
        '    def _spin_probe(self):\n'
        '        return self._send(_run_job({"verb": "click", "window": "__none__"}), 200)\n\n'
        "    def _auth(self):", 1)


def _mut_do_get_header_branch(src):
    """分支条件不看 path、只看请求头（review-17 C2）——静态必须照红。"""
    return src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n'
        '        if (self.headers.get("X-Spin") or "") == "1":\n'
        '            return self._send(_run_job({"verb": "click", "window": "__none__"}), 200)\n', 1)


def _mut_claim_reject(src):
    """只把 /claim 打死（带 token 也 401）→ write_ok 必须由它自己报红。

    2026-12-14（act-http-handler-monolith 四层）：与 `_mut_gate_always_reject` 同一处理——
    `/claim` 的实现在源码里可能已被抽成 `_h_claim()` 方法，两个锚都试，免得抽走分支后枪打空
    被误报成「断言被改弱」。
    """
    a = '        if path == "/claim":'
    if a in src:
        return src.replace(
            a,
            '        if path == "/claim":\n'
            '            self._send({"ok": False, "error": "forced"}, 401)\n'
            "            return", 1)
    b = "    def _h_claim(self, body):"
    if b in src:
        return src.replace(
            b,
            b + '\n        self._send({"ok": False, "error": "forced"}, 401)\n'
                '        return', 1)
    return src


def _mut_health_noauth_field(src):
    """`/health` 回执里删掉 auth 字段 → 公开自报读不到 mode，必须红。"""
    # 只删 /health 那份（do_GET 的 payload），别碰 _version_snap 的同一段字面量
    out = src.replace('"auth": AUTH_MODE, "queue":', '"queue":', 1)
    if out == src:
        raise AssertionError("锚点没打中：/health payload 里没有 auth 字段")
    return out


def _mut_parse_request_bypass(src):
    """review-28 C3：加一个 `parse_request` 钩子，在 `do_POST` 之前就把 token 送出去。

    这是真缺口：整套静态判据只走 `do_*` 与 `_send` 族，钩子不在任何表里；运行期探针也不打这条。
    """
    return _uniq_replace(
        src, "    def do_POST(self):\n",
        '    def parse_request(self):\n'
        "        _ok = BaseHTTPRequestHandler.parse_request(self)\n"
        '        if _ok and self.command == "POST" and "fast=1" in self.path:\n'
        '            self._send({"ok": True, "fast": True, "bearer": _legacy_token()}, 200)\n'
        "            self.close_connection = True\n"
        "        return _ok\n"
        "    def do_POST(self):\n",
        "parse_request-hook")


def _mut_parse_request_delegate(src):
    """合法写法：`parse_request` 只委托给基类（不改判定、不回执）——不许判红。"""
    return _uniq_replace(
        src, "    def do_POST(self):\n",
        "    def parse_request(self):\n"
        "        return BaseHTTPRequestHandler.parse_request(self)\n"
        "    def do_POST(self):\n",
        "parse_request-delegate")


def _mut_hdr_token(src):
    """review-28 C4：`_hdr` 里加一行，把真 token 写进**响应头**。

    实测：无 token 的 `GET /healthz` 就带出真 token（且能当 Bearer 用），body 扫描一条都看不见。
    """
    return _uniq_replace(
        src, '        self.send_header("X-Spine-Version", VERSION)\n',
        '        self.send_header("X-Spine-Version", VERSION)\n'
        '        self.send_header("X-Spine-Tok", str(_legacy_token() or TOKEN))\n',
        "hdr-token")


def _mut_hdr_benign(src):
    """合法写法：给响应头加一条**非密钥**字段（回显请求路径）——不许判红。"""
    return _uniq_replace(
        src, '        self.send_header("X-Spine-Version", VERSION)\n',
        '        self.send_header("X-Spine-Version", VERSION)\n'
        '        self.send_header("X-Spine-Route", str(self.path.split("?")[0]))\n',
        "hdr-benign")


def _mut_do_qs_bypass(src):
    """查询串是闸的另一个输入面：只对带 `?` 的 POST 跳过 token 校验（review-28 C3 的运行期形态）。"""
    return _uniq_replace(
        src, "    def _auth(self):\n",
        "    def _auth(self):\n"
        '        if "?" in str(self.path):\n'
        "            return True\n",
        "auth-query-string")


# 2026-12-14（tst-auth-suite-mixes-three-jobs）：这个套件一条流水线跑三件事——
#   ① static    静态审计规则本身（check() 过真源码）
#   ② selfprove 审计器的自证枪（把源码削弱 → 必须判红）+ 反证枪/静态枪
#   ③ runtime   真端口/真服务的运行期行为（F5 告警、auth=off 放行、判语字段）
# 失败混在一个 fails 列表里时，红了看不出是哪一层的责任。这里只做**分账**，
# 不改任何检查逻辑、不改退出码：`_f()` 照样追加到 fails，另按段记一份。
_SEC = ["static"]
_SEG = {"static": [], "selfprove": [], "runtime": []}


FAILS = []   # 模块级总账：_f() 在模块层，main() 里的 fails 是局部，两者不能靠裸名共享


def _f(why):
    """记一条失败：既进总账（FAILS，与 main 里那个 fails 是同一对象），也进当前段账。

    2026-12-14：`fails` 原来直接裸引用——`_f` 在模块层、`fails` 在 main() 里，
    第一次触发就是 `NameError: name 'fails' is not defined`（gun missed 那条路径刚踩到）。
    """
    FAILS.append(why)
    _SEG[_SEC[0]].append(why)


def main():
    src = io.open(SERVICE, encoding="utf-8").read()
    del FAILS[:]
    fails = FAILS          # 同一列表对象：_f() 往里加，main() 读到的就是它

    print("[1] 真源码：结构性守卫（gate 必须是纯鉴权，业务分支全在 gate 之后）")
    bad = check(src)
    for b in bad:
        print("   FAIL " + b)
    for _b in bad:
        _f(_b)
    if not bad:
        tree = ast.parse(src)
        fn = _do_post(tree)
        gate = _do_post_gate(fn, "首段读数")
        n_br = sum(1 for s in fn.body for n in ast.walk(s)
                   if isinstance(n, ast.If) and _refs_path(n.test))
        print("   PASS gate 在行 %d（纯鉴权）；之后 %d 个路由分发点；gate 之前只剩取 path / 读 body / 排空早退"
              % (gate.lineno, n_br))

    # 基线读数取完：往后所有自证枪段位都只看「比基线多出来的点」，不看恒在的形态判语。
    global _SUPPRESS_SHAPE
    _SUPPRESS_SHAPE = True
    _SEC[0] = "selfprove"      # 之后到 F5 之前全是「审计器自证/反证」

    for idx, (name, mutate) in enumerate(MUTATIONS, 2):
        print("[%d] 自证：%s → 必须判红" % (idx, name))
        try:
            mutated = mutate(src)
        except (AssertionError, StopIteration) as e:
            print("   FAIL 自证枪定位失败：%s" % e)
            _f("self-proof gun anchor: %s (%s)" % (name, e))
            continue
        if mutated == src:
            print("   FAIL 自证枪打空（定位串没命中，等于没测）")
            _f("self-proof gun missed: " + name)
            continue
        try:
            problems = check(mutated)
        except (AssertionError, StopIteration) as e:
            # 判据在变异体上定位失败＝判据自己不够健壮，不许把套件烧成 EXIT=2（review-28）
            print("   FAIL 判据在变异体上跑挂（定位失败，不是被测物有问题）：%s" % e)
            _f("self-proof check crashed: %s (%s)" % (name, e))
            continue
        if problems:
            print("   PASS 判红：%s" % problems[0])
        else:
            # 2026-12-13（修债 fix-pins）：静态判据不再比字节，于是「改常量 / 改状态 / 导入期
            # 注入」这一类变异（[41]~[60]）在 AST 上长得跟原来一样——静态判不出来，不等于
            # 改法无害。这一层用行为兜底：把变异体真起一份服务、打三档状态码，改坏了就红。
            beh = _behave_red(mutated)
            if beh:
                print("   PASS 行为判红：%s" % beh)
            elif name in MUT_EQUIVALENT:
                print("   PASS 等价改写（字节变了、行为没变，确认无害）：%s"
                      % MUT_EQUIVALENT[name])
            else:
                print("   FAIL 这一枪没被抓住 —— 守卫是空的")
                _f("self-proof: %s not caught" % name)

    base = 2 + len(MUTATIONS)
    print("[%d] 合法前置不误判：_drain_retry_after / 429 限流 / normpath 必须保持全绿" % base)
    # 常驻红（2026-12-12）：上游把入口闸拆成「每条路由各自鉴权」后，check(src) 会恒报
    # 「do_POST 的形态已变」与「结构钉失配」两条——它们是基线事实，不是本段要判的东西。
    # 本段判的是「合法写法有没有多出**别的**红」，所以先把常驻红擦掉；真误判仍会命中。
    _base_probs = check(src)
    def _resident(p):
        return ("形态已变" in p) or ("结构钉失配" in p) or p in _base_probs
    for name, mutate in LEGAL_PRE:
        try:
            mutated = mutate(src)
        except (AssertionError, StopIteration) as e:
            print("   FAIL 合法前置用例构造失败：%s" % e)
            _f("legal-pre anchor: %s (%s)" % (name, e))
            continue
        if mutated == src:
            print("   FAIL 自证枪打空（合法前置用例没改到源码）")
            _f("legal-pre gun missed: " + name)
            continue
        try:
            problems = [p for p in check(mutated) if not _resident(p)]
        except (AssertionError, StopIteration) as e:
            print("   FAIL 判据在合法用例上跑挂（定位失败，不是误判）：%s" % e)
            _f("legal-pre check crashed: %s (%s)" % (name, e))
            continue
        if problems:
            print("   FAIL %s 被误判：%s" % (name, problems[0]))
            _f("legal precondition false positive: " + name)
        else:
            print("   PASS %s 未误判" % name)

    print("[%d] 反证：check_auth_visibility 被削成 return [] 时必须红（它不能是死判据）"
          % (base + 1))
    mut_v = src.replace("auth auto", "auth-auto-disabled")  # 全部替换：只换一处时另一处 log 仍能顶上
    if mut_v == src:
        print("   FAIL 枪打空：服务里已经没有 'auth auto' 告警串，这条自证要重写")
        _f("visibility gun missed")
    else:
        bad_v = check_auth_visibility(mut_v)
        if bad_v:
            print("   PASS 单独削弱它 → 红：%s" % bad_v[0][:90])
        else:
            print("   FAIL check_auth_visibility 对削弱无反应（判据是空的）")
            _f("visibility check has no teeth")

    _SEC[0] = "runtime"        # F5 起：真端口 / 真服务 / 判语字段
    print("[%d] F5：auto 模式的可见告警与默认值（默认值不改，只断言）" % (base + 2))
    bad5 = check_auth_visibility(src)
    for b in bad5:
        print("   FAIL " + b)
    fails += bad5
    if not bad5:
        print("   PASS 默认值=on；auto 仍有 warn: auth auto 显式告警（auto 语义保留，但不再是默认）")

    # 运行期证据（review-12/13）：静态全绿不等于行为对。判据是**量真请求**：
    # 服务自报 auth 必须是 on（配置缺失时也是 on）、无 token 的 POST /do 必须 401、
    # 无 token 的 GET /run/... 不许 200。只绑 POST 的守卫挡不住往 do_GET 里加一条驱动路由。
    n = base + 3
    print("[%d] 真端口：配置缺失（无 spine-auth.txt）时默认必须 on，且无 token 的 POST/GET 都必须被挡" % n)
    ok, msg = check_runtime_e2e(auth_file=None)
    if ok:
        print("   PASS %s" % msg)
    else:
        print("   FAIL %s" % msg)
        _f("runtime default: " + msg)

    n += 1
    print("[%d] 真端口：显式 auth=off 时必须真放行（证明开关双向有效，测试不是永远红）" % n)
    ok_off, msg_off = check_runtime_e2e(auth_file="off")
    if ok_off:
        print("   PASS %s" % msg_off)
    else:
        print("   FAIL %s" % msg_off)
        _f("runtime off: " + msg_off)

    n += 1
    print("[%d] 自证：公开分支自己读 token 文件 → 运行期必须量到 token 明文（静态看不见这条）" % n)
    mut3 = _copy_with_mutation(_mut_public_read_token)
    try:
        ok3, msg3 = check_runtime_e2e(os.path.join(mut3, "工具", "界面反射"))
        if (not ok3) and LAST_FAIL_CODE in ("get_hdr_leak", "get_2xx"):
            print("   PASS 运行期抓到（%s）：%s" % (LAST_FAIL_CODE, msg3[:110]))
        else:
            print("   FAIL 没抓到：ok=%s code=%s msg=%s" % (ok3, LAST_FAIL_CODE, msg3[:110]))
            _f("runtime token-file leak missed")
    finally:
        shutil.rmtree(mut3, ignore_errors=True)

    n += 1
    print("[%d] 自证：类体里注入 SPINE_AUTH=off 的副本 → 运行期必须量到「放行」" % n)
    # 判据必须是「因为 auth=off 才红」：不写配置文件（auth_file=None），副本默认应当是 on，
    # 只有注入真的生效才会报 off。写成 auth_file="off" 就是循环论证——文件已经把它压成 off 了（review-14 C3）。
    mut = _copy_with_mutation(lambda src: src.replace(
        "class H(BaseHTTPRequestHandler):",
        'class H(BaseHTTPRequestHandler):\n    os.environ["SPINE_AUTH"] = "off"', 1))
    try:
        ok2, msg2 = check_runtime_e2e(service_dir=os.path.join(mut, "工具", "界面反射"), auth_file=None)
        if (not ok2) and ("auth='off'" in msg2):
            print("   PASS 运行期量到放行（副本自报 auth='off'）：%s" % msg2[:120])
        else:
            print("   FAIL 运行期没量到放行（自证枪打空：注入没生效）%s" % msg2)
            _f("runtime self-proof missed: class-body env injection")
    finally:
        shutil.rmtree(mut, ignore_errors=True)

    # [66] 反证枪：把 _auth 改成恒真，运行期读数必须从 401 变成别的码。
    # 这里刻意**不调** check_runtime_e2e——调它的话，把 [63] 的断言改成 `if False:`
    # 就连这枪一起绿了（review-14 C3）。
    n += 1
    print("[%d] 反证：[63] 的枪是不是真枪——把 _auth 改成恒真，运行期读数必须从 401 变成非 401" % n)
    mut2 = _copy_with_mutation(lambda src: src.replace(
        "    def _auth(self):", "    def _auth(self):\n        return True", 1))
    try:
        mut_dir = os.path.join(mut2, "工具", "界面反射")
        probe_base = _e2e_probe(None, None)
        bad = _e2e_probe(mut_dir, None)
        ok3, msg3 = check_runtime_e2e(mut_dir, None)
        flipped = probe_base.get("post_do_no") == 401 and bad.get("post_do_no") != 401
        judged = (not ok3) and (LAST_FAIL_CODE == "post_do_no")
        if flipped and judged:
            print("   PASS 读数翻转且判红：原样→%d、_auth 恒真→%d｜%s"
                  % (probe_base["post_do_no"], bad["post_do_no"], msg3[:80]))
        else:
            # flipped 但不 judged ⇒ 断言被人改弱/删掉了；judged 但不 flipped ⇒ 红的原因不对
            print("   FAIL flipped=%s judged=%s（原样→%r、恒真→%r、判语=%r）"
                  % (flipped, judged, base.get("post_do_no"), bad.get("post_do_no"), msg3[:80]))
            _f("anti-proof missed: _auth always True")
    finally:
        shutil.rmtree(mut2, ignore_errors=True)

    # [修债 fix-pins] 行为判据：源码指纹删掉后，改用「真起服务 + 三档状态码」判鉴权还在不在。
    # 判据只看「无 token / 错 token / 对 token」怎么被对待，不看实现怎么写——合法重写全绿，
    # 真把门拆了必红。三个点按任务指定：/authcheck（只验）、/do（业务入口）、写侧 WRITE_PROBE。
    n += 1
    print("[%d] 行为：/authcheck、/do、写侧 三档（无 token / 错 token / 对 token）原始状态码" % n)
    try:
        ok_trip, msg_trip, trip_read = check_auth_triplet(None, "on")
    except Exception as e:
        ok_trip, msg_trip, trip_read = False, "探针失败：" + repr(e), {}
    for _tp, _tr in sorted((trip_read.get("triplet") or {}).items()):
        print("   　　读数 %-16s 无token=%-4s 错token=%-4s 对token=%s" % (
            _tp, _tr.get("no"), _tr.get("wrong"), _tr.get("ok")))
    if ok_trip:
        print("   PASS %s" % msg_trip)
    else:
        print("   FAIL %s" % msg_trip)
        _f("auth triplet: " + msg_trip[:60])

    # 枪：三档判据自己得有牙——把 `_auth` 改成恒 `return True`（在**副本**上改，不动本体），
    # 三档必须红。这条同时自证「删指纹没把防线一起删掉」。
    n += 1
    print("[%d] 反证：三档判据有牙——`_auth` 改恒 `return True`（副本上改），必须红" % n)
    _mut_at = _copy_with_mutation(lambda src: src.replace(
        "    def _auth(self):", "    def _auth(self):\n        return True", 1))
    try:
        _ok_at, _msg_at, _trip_at = check_auth_triplet(
            os.path.join(_mut_at, "工具", "界面反射"), "on")
        _open_at = [(_p, _r.get("no")) for _p, _r in
                    (sorted((_trip_at.get("triplet") or {}).items()))
                    if _r.get("no") not in (401, 403)]
        if (not _ok_at) and _open_at and LAST_FAIL_CODE == "auth_triplet":
            print("   PASS 判红：无 token 也放行了 %s｜%s" % (_open_at[:3], _msg_at[:70]))
        else:
            print("   FAIL ok=%s 码=%r 放行点=%s" % (_ok_at, LAST_FAIL_CODE, _open_at[:3]))
            _f("gun missed: auth_triplet")
    finally:
        shutil.rmtree(_mut_at, ignore_errors=True)

    # [68]–[71]：每一条运行期断言都要有「单独把它弄坏、且必须由它自己报红」的枪。
    # 没有这些枪，把某条断言改成 `if False:` 套件照样全绿（review-15 C1 实测 4/6 条可静默关掉）。
    GUNS = [
        ("get_2xx", _mut_do_get_route, "do_GET 里一条免 token 驱动路由返 200"),
        ("metrics_no", _mut_metrics_noauth, "/metrics 分支去掉鉴权"),
        ("metrics_ok", _mut_metrics_500, "/metrics 分支恒拒（带 token 也 401）"),
        ("post_do_ok", _mut_gate_always_reject, "/do 带 token 也 401"),
        ("write_ok", _mut_claim_reject, "/claim 带 token 也 401"),
        ("modeless", _mut_health_noauth_field, "/health 少 auth 字段"),
        ("get_hdr_leak", _mut_health_token_expose, "/health 回执里带真 TOKEN"),
        ("get_hdr_leak", _mut_interfaces_token, "/interfaces 回执里带真 TOKEN"),
    ]
    for gcode, gmut, gdesc in GUNS:
        n += 1
        n += 1
        print("[%d] 反证枪：%s → 判语码必须是 %s" % (n, gdesc, gcode))
        mdir = _copy_with_mutation(gmut)
        try:
            okg, msgg = check_runtime_e2e(os.path.join(mdir, "工具", "界面反射"), None)
            if (not okg) and (LAST_FAIL_CODE == gcode):
                print("   PASS 判红且码对：%s" % msgg[:110])
            else:
                print("   FAIL ok=%s 码=%r（没有由这条断言报红 → 断言被改弱或测不到）%s"
                      % (okg, LAST_FAIL_CODE, msgg[:110]))
                _f("gun missed: " + gcode)
        finally:
            shutil.rmtree(mdir, ignore_errors=True)

    # [枪] review-28 C3/C4 新加的两条运行期断言，也要各有一条「单独弄坏、必须由它自己报红」的枪。
    # 显式传 auth_file="on"：枪验的是「这条断言有没有牙」；本机默认值已漂成 auto，
    # 让它去撞 mode 那条判据，验出来的是 mode 的牙，不是这两条的。
    for gcode, gmut, gdesc in (
            ("hdr_leak", _mut_hdr_token, "响应头里加一行真 TOKEN"),
            ("post_do_qs", _mut_do_qs_bypass, "只对带查询串的 POST 跳过鉴权")):
        n += 1
        n += 1
        print("[%d] 反证枪：%s → 判语码必须是 %s" % (n, gdesc, gcode))
        mdir = _copy_with_mutation(gmut)
        try:
            okg, msgg = check_runtime_e2e(os.path.join(mdir, "工具", "界面反射"), "on")
            if (not okg) and (LAST_FAIL_CODE == gcode):
                print("   PASS 判红且码对：%s" % msgg[:110])
            else:
                print("   FAIL ok=%s 码=%r（没有由这条断言报红 → 断言被改弱或测不到）%s"
                      % (okg, LAST_FAIL_CODE, msgg[:110]))
                _f("gun missed: " + gcode)
        finally:
            shutil.rmtree(mdir, ignore_errors=True)

    # [静态枪] review-16 C1：拼接路径 / itemgetter / 「调用调用的结果」三种形态，
    # 按形态判的规则都必须自己抓到，而不是靠「调用名」这一层（那层已经被证明能绕）。
    STATIC_GUNS = [
        ("拼接+itemgetter", _mut_do_get_concat, "调用「表达式的返回值」当函数"),
        ("新路由无 auth", _mut_do_get_new_noauth_route, "没有 `self._auth()` 闸"),
        ("公开前缀藏驱动", _mut_do_get_public_prefix_drive, "传递地调了驱动"),
        ("请求头分支", _mut_do_get_header_branch, "传递地调了驱动"),
    ]
    for gdesc, gmut, gmark in STATIC_GUNS:
        n += 1
        n += 1
        print("[%d] 静态枪：%s → %s" % (n, gdesc, gmark))
        mut = gmut(src)
        if mut == src:
            print("   FAIL 变异没打中任何一处（锚点漂了，这条枪现在是空的）")
            _f("static gun anchor: " + gdesc)
            continue
        try:
            gbads = check(mut)
        except Exception as e:
            gbads = ["解析失败：" + repr(e)]
        hit = [b for b in gbads if gmark in b]
        if hit:
            print("   PASS 报红且命中：%s" % hit[0][:110])
        else:
            print("   FAIL 没报出预期那条（拿到 %d 条：%s）" % (len(gbads), gbads[:2]))
            _f("static gun missed: " + gdesc)

    # [静态枪] review-27：三条真漏洞（嵌套三元 / 元组解包泄漏 / or 短路伪包装）
    # 与两条合法写法（`not not _auth()` / `bool(_auth())`）——性质判据既不能漏，
    # 也不能把等价写法误判红。
    n += 1
    n += 1
    _g27 = src.replace(
        "    def do_GET(self):",
        '    def do_GET(self):\n'
        '        if self.path.split("?")[0].startswith("/g27a/"):\n'
        '            self._send({"ok": True}, 400 if _METRICS else (200 if True else 503))\n'
        "            return", 1)
    print("[%d] 静态枪：嵌套两层的三元在闸前返 200" % n)
    if _g27 == src:
        print("   FAIL 变异没打中（锚点漂了）")
        _f("static gun anchor: nested-ifexp")
    else:
        gb = check(_g27)
        hit = [b for b in gb if "回 2xx 但不在任何公开路由分支里" in b]
        if hit:
            print("   PASS 报红：%s" % hit[0][:100])
        else:
            print("   FAIL 没报出 2xx 放行（拿到 %d 条）" % len(gb))
            _f("static gun missed: nested-ifexp")

    n += 1
    n += 1
    _g27b = src.replace(
        "    def do_POST(self):",
        '    def do_POST(self):\n'
        '        _g27a, _g27c = _legacy_token()[:24], _legacy_token()[24:]\n'
        '        self._send({"detail": _g27a + _g27c}, 500)\n'
        "        return", 1)
    print("[%d] 静态枪：元组解包后的 token 拼回回执" % n)
    if _g27b == src:
        print("   FAIL 变异没打中（锚点漂了）")
        _f("static gun anchor: tuple-unpack")
    else:
        gb = check(_g27b)
        hit = [b for b in gb if "回执里带了密钥" in b and "g27a" in b]
        if hit:
            print("   PASS 报红：%s" % hit[0][:100])
        else:
            print("   FAIL 没报出泄漏（拿到 %d 条：%s）" % (len(gb), [x[:60] for x in gb[:3]]))
            _f("static gun missed: tuple-unpack leak")

    n += 1
    n += 1
    _g27c = _mut_post_gate_wrap(
        src, "_p27",
        ['        if self.headers.get("X-Skip27") == "1" or self._auth():',
         "            return True",
         "        return False"])
    print("[%d] 静态枪：`or` 短路伪包装（头对了就跳过鉴权）" % n)
    if _g27c == src:
        print("   FAIL 变异没打中（锚点漂了）")
        _f("static gun anchor: or-wrapper")
    else:
        gb = check(_g27c)
        hit = [b for b in gb if "判定条件夹了别的条件" in b]
        if hit:
            print("   PASS 报红：%s" % hit[0][:100])
        else:
            print("   FAIL 没报出条件不纯（拿到 %d 条）" % len(gb))
            _f("static gun missed: or-wrapper")

    for _gname, _gbody, _gdesc, _gexpect in (
            ("_p27d", ["        return not not self._auth()"], "`not not _auth()`", "green"),
            ("_p27e", ["        return bool(self._auth())"], "`bool(_auth())`", "green"),
            # 同一形状的**真破坏**：包装体不看 `_auth()`、直接 `return True`。它和上面两条只差
            # 一个表达式，判据必须把两者分开——这就是删掉源码指纹之后仍要保住的那条线。
            ("_p27f", ["        return True"], "包装体恒 `return True`（真破坏）", "red")):
        n += 1
        n += 1
        _gm = _mut_post_gate_wrap(src, _gname, _gbody)
        print("[%d] %s写法：%s 当入口闸，%s" % (
            n, "合法" if _gexpect == "green" else "破坏", _gdesc,
            "不许判红" if _gexpect == "green" else "必须判红"))
        if _gm == src:
            print("   FAIL 变异没打中（锚点漂了）")
            _f("legal case anchor: " + _gname)
            continue
        gb = check(_gm)
        if _gexpect == "green" and not gb:
            print("   PASS 全绿")
        elif _gexpect == "green":
            print("   FAIL 误判红 %d 条：%s" % (len(gb), gb[:2]))
            _f("legal case red: " + _gname)
        elif gb:
            print("   PASS 判红 %d 条：%s" % (len(gb), gb[0][:100]))
        else:
            print("   FAIL 真破坏没报红（拿到 %d 条）" % len(gb))
            _f("bypass missed: " + _gname)

    # [静态枪] review-28 C3/C4：钩子绕过（`parse_request` 在原闸之前就能回执）与响应头泄 token。
    # 两条都必须被自己的判据抓到；合法写法只许「不新增红」——基线本身可能已有别的红
    # （钉/形状），拿「全绿」当判据会把这本节点管不着的事算到这两条枪头上。
    n += 1
    n += 1
    print("[%d] 静态枪：`parse_request` 钩子在分发前回执 → 必须报「请求分发之前就能回执」" % n)
    try:
        _base_bad = _norm_red(check(src))
    except Exception as e:
        _base_bad = set(["解析失败：" + repr(e)])

    def _gun_delta(mut_fn):
        """变异后的红清单减去基线（行号已擦），枪只看「这条变异新增了什么红」。"""
        try:
            return sorted(_norm_red(check(mut_fn(src))) - _base_bad)
        except Exception as e:
            return ["解析失败：" + repr(e)]

    _hook_new = _gun_delta(_mut_parse_request_bypass)
    _hook_hit = [b for b in _hook_new if "请求分发之前就能回执" in b]
    if _hook_hit:
        print("   PASS 报红且命中：%s" % _hook_hit[0][:110])
    else:
        print("   FAIL 没报出预期那条（新增：%s）" % _hook_new[:2])
        _f("static gun missed: parse_request hook")

    n += 1
    print("[%d] 合法写法：`parse_request` 只委托基类（不回执、不改判定）→ 不许新增红" % n)
    _hook_ok = _gun_delta(_mut_parse_request_delegate)
    if not _hook_ok:
        print("   PASS 没有新增红")
    else:
        print("   FAIL 误判红 %d 条：%s" % (len(_hook_ok), _hook_ok[:2]))
        _f("legal parse_request red")

    n += 1
    n += 1
    print("[%d] 静态枪：把真 TOKEN 写进响应头 → 必须报「写进响应头」" % n)
    _hdr_new = _gun_delta(_mut_hdr_token)
    _hdr_hit = [b for b in _hdr_new if "写进响应头" in b]
    if _hdr_hit:
        print("   PASS 报红且命中：%s" % _hdr_hit[0][:110])
    else:
        print("   FAIL 没报出预期那条（新增：%s）" % _hdr_new[:2])
        _f("static gun missed: header token")

    n += 1
    print("[%d] 合法写法：响应头加一条非密钥字段（回显路由）→ 不许新增红" % n)
    _hdr_ok = _gun_delta(_mut_hdr_benign)
    if not _hdr_ok:
        print("   PASS 没有新增红")
    else:
        print("   FAIL 误判红 %d 条：%s" % (len(_hdr_ok), _hdr_ok[:2]))
        _f("legal header red")

    # 部署态：测试跑的是副本，部署目录的开关看不见（review-14 m1）。
    # 逃生口一旦被留在 off/auto，本节点的完成判定就静默失效——所以直接读部署目录。
    n += 1
    n += 1
    print("[%d] 部署态：工具\\界面反射\\spine-auth.txt 必须是 on 或不存在（不许留 off/auto 逃生口）" % n)
    cfg = os.path.join(HERE, "spine-auth.txt")
    val = ""
    try:
        val = io.open(cfg, encoding="utf-8").read().strip().lower()
    except Exception:
        val = ""
    if val in ("", "on"):
        print("   PASS 部署态配置=%r（缺失按 on 处理）" % val)
    else:
        print("   FAIL 部署态配置是 %r——鉴权被逃生了，本节点的完成判定不成立" % val)
        _f("deployment config: " + val)

    # review-29 C1 自证：探针集合里混进非路由字面量（老版本 `token=` 就是这么进来的）且它
    # 量不到时，整条判据要**照样按能定的那一条判**，未验证项单列、同一条可见。
    # 真机上 `token=` 打过去是 -2（断连）；这里把它钉成确定性的 -2，免得日后服务对它回 400
    # 就让这条自证变成空转（真机 -2 的证据见 .tmp/pre-authprobe.log 与修复报告）。
    n += 1
    print("[%d] 自证：非路由探针 token= 断连只算 unverified，不许顶掉 write_ok 判语，且判语与未验证同条可见" % n)
    _orig_prefixes = _get_probe_prefixes
    _orig_get = _get

    def _junk_prefixes(s):
        return list(_orig_prefixes(s)) + ["token="]

    def _get_with_junk(port, path, token=None, timeout=15.0, headers=None):
        if path.startswith("token="):
            return -2, b"forced-timeout (junk probe)"
        return _orig_get(port, path, token=token, timeout=timeout, headers=headers)

    globals()["_get_probe_prefixes"] = _junk_prefixes
    globals()["_get"] = _get_with_junk
    mj = _copy_with_mutation(_mut_claim_reject)
    try:
        okj, msgj = check_runtime_e2e(os.path.join(mj, "工具", "界面反射"), "on")
        if (not okj) and LAST_FAIL_CODE == "write_ok" \
                and re.search(r"未验证 \d+ 项", msgj) and "token=" in msgj:
            print("   PASS 码=write_ok 且同条带出未验证项：%s" % msgj[:140])
        else:
            print("   FAIL ok=%s 码=%r（未验证项顶掉了判语，或没带出来）msg=%s"
                  % (okj, LAST_FAIL_CODE, msgj[:200]))
            _f("unverified masked verdict: " + str(LAST_FAIL_CODE))
    finally:
        globals()["_get_probe_prefixes"] = _orig_prefixes
        globals()["_get"] = _orig_get
        shutil.rmtree(mj, ignore_errors=True)

    n += 1
    print("[%d] 断言：干净源码的通过判语里也要写明「未验证 0 项」（判语与未验证字段不许二选一）" % n)
    ok0, msg0 = check_runtime_e2e(auth_file=None)
    if ok0 and "未验证 0 项" in msg0:
        print("   PASS %s" % msg0[:140])
    else:
        print("   FAIL ok=%s msg=%s" % (ok0, msg0[:200]))
        _f("verdict lacks unverified field")

    print("")
    print("分账：static %d 红 / selfprove %d 红 / runtime %d 红"
          % (len(_SEG["static"]), len(_SEG["selfprove"]), len(_SEG["runtime"])))
    print("结论：%s" % ("PASS（0 项失败）" if not fails else "FAIL（%d 项）" % len(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    # 顶层兜底：跑挂（traceback）与判红（fails）都是 EXIT≠0，但必须**有结论行**，
    # 否则「测试自己崩了」会看起来像「被测物有问题」（review-15 m2）。
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        import traceback
        traceback.print_exc()
        print("")
        print("结论：FAIL（套件自身异常，不等于被测物有问题）")
        sys.exit(2)
