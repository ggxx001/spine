# 生成物，勿手改；源=工具/界面反射/凭据.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""凭据.py —— 服务凭据的唯一定义：文件名、读法、认头策略、比较方式。

为什么要有这个文件（2026-12-13，节点 locate-token-policy-divergent P1）：
  同一份服务凭据以前有三份读法，互相看不见对方：
    · 目标.py:_svc_token        先 token.txt 再 legacy-token.txt，只发 Authorization: Bearer
    · 视觉进程.py:token()       只读 token.txt（或 SPINE_VISION_TOKEN_FILE），两种头都认，
                                比较用 `got == want`（非常数时间）
    · 快读.py:service_token()   只读 legacy-token.txt，只认 X-Spine-Token，比较用 hmac.compare_digest
  后果：换机器/换启动方式后只要服务实际写的是其中一个文件名，另一个模块的写路由就永久 401；
  三处 401 的 why 又各写一份，同一件事看起来像三种病。
  现在文件名、读法、认头、比较、原因话术都只在这里写一次，三处调它。

本模块是叶子：只 import 标准库，不 import 任何上层模块，import 期没有副作用（不建文件、不起线程、不读盘）。
"""
import hmac
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))

# 候选文件名，顺序即优先级：先 token.txt（8811 反射服务写的正本），
# 再 legacy-token.txt（旧客户端的兼容副本）。**只在这里排序**，别处不许再手抄一份。
TOKEN_CANDIDATES = ("token.txt", "legacy-token.txt")

ENV_OVERRIDE = ("SPINE_TOKEN_FILE", "SPINE_VISION_TOKEN_FILE")   # 环境变量覆盖（前者优先）
CACHE_TTL_S = 2.0                                                # 同 视觉进程 旧口径：2 秒


def token_paths():
    """候选文件的绝对路径列表（按优先级）。环境变量覆盖时只返回那一份。

    目录口径与旧代码一致：token.txt 在 SPINE_DIR（未设=本目录），legacy-token.txt 在本目录。
    """
    for name in ENV_OVERRIDE:
        v = (os.environ.get(name) or "").strip()
        if v:
            return (v,)
    spine = (os.environ.get("SPINE_DIR") or "").strip() or HERE
    return (os.path.join(spine, TOKEN_CANDIDATES[0]),
            os.path.join(HERE, TOKEN_CANDIDATES[1]))


def _sig(p):
    """文件指纹：用来让「2 秒缓存」在文件被删/被改的瞬间失效（不然删了文件还在用旧 token）。"""
    try:
        st = os.stat(p)
        return (int(st.st_mtime_ns), int(st.st_size))
    except FileNotFoundError:
        return None
    except Exception:
        return "stat_err"


_CACHE = {"paths": None, "sig": None, "t": -1e9, "tok": "", "err": "no_file"}


def read_token(paths=None):
    """按候选顺序读第一个非空凭据。返回 (token, err)，err 归因码："" / "no_file" / "empty" / "read_err"。

    语义（与 目标.py 旧循环一致）：某个候选存在但内容为空时**继续看下一个**，不是直接判成功。
    缓存 2 秒，但键里带 (mtime_ns, size)：文件一被删/被改，下一次调用立刻重读。
    """
    ps = tuple(paths) if paths else token_paths()
    now = time.time()
    sig = tuple(_sig(p) for p in ps)
    c = _CACHE
    if c["paths"] == ps and c["sig"] == sig and now - c["t"] < CACHE_TTL_S:
        return c["tok"], c["err"]

    tok, err = "", "no_file"
    seen_empty, seen_err = False, False
    for p in ps:
        try:
            with open(p, encoding="utf-8") as f:
                t = (f.read() or "").strip()
        except FileNotFoundError:
            continue
        except Exception:
            seen_err = True
            continue
        if t:
            tok, err = t, ""
            break
        seen_empty = True                      # 文件在、内容空：往下试下一个候选
    else:
        # 全都没有可用的：读不了 > 空文件 > 不存在（越靠前越该被看见）
        err = "read_err" if seen_err else ("empty" if seen_empty else "no_file")

    c.update(paths=ps, sig=sig, t=now, tok=tok, err=err)
    return tok, err


def header_token(headers):
    """从请求头里取 token：X-Spine-Token 优先，其次 Authorization: Bearer。没有返回 ""。"""
    if not headers:
        return ""
    try:
        got = (headers.get("X-Spine-Token") or "").strip()
        if got:
            return got
        a = (headers.get("Authorization") or "").strip()
    except Exception:
        return ""
    if a[:7].lower() == "bearer ":
        return a[7:].strip()
    return ""


def check(headers, want=None):
    """统一鉴权：两种头都认，常数时间比较。返回 (ok, err)，err 归因码："" / "no_token" / "no_header" / "mismatch"。

    want 省略时自己读凭据（读不到 → (False, "no_token")，不假装通过）。
    """
    if want is None:
        want, _ferr = read_token()
    if not want:
        return False, "no_token"
    got = header_token(headers)
    if not got:
        return False, "no_header"
    try:
        ok = hmac.compare_digest(got, want)
    except TypeError:
        # compare_digest 对含非 ASCII 的 str 会抛 TypeError（请求头里可能真塞了中文）——
        # 退成 bytes 比，仍然常数时间，且「不等于」的结论不变。
        ok = hmac.compare_digest(got.encode("utf-8", "replace"), want.encode("utf-8", "replace"))
    return (True, "") if ok else (False, "mismatch")


_WHY = {
    "no_file": "本机没有凭据文件：token.txt / legacy-token.txt 都不存在（不是客户端没带头，"
               "是这台机器上没有凭据）——写路由与要鉴权的读路由一律 401。换机或新克隆需让 8811 反射服务"
               "重新生成，或手工放置 工具\\界面反射\\token.txt 或 legacy-token.txt",
    "empty": "凭据文件是空的（token.txt / legacy-token.txt 存在但内容为空）：一律 401。"
             "先让 8811 反射服务把凭据写进去，或手工填一行 token",
    "read_err": "凭据文件读不了（权限/编码，token.txt / legacy-token.txt）：一律 401。"
                "先确认本进程能 open 它",
    "no_token": "本机读不到可用 token（凭据文件缺失/为空/读不了），没法校验请求——一律 401，"
                "先修凭据文件再谈请求头",
    "no_header": "请求既没带 X-Spine-Token 头，也没带 Authorization: Bearer 头——两种头都认，"
                 "值必须等于凭据文件（token.txt / legacy-token.txt）的内容",
    "mismatch": "带来的 token 与凭据文件不一致（服务重启后 token 会变，须重新读文件；"
                "两种头都认：X-Spine-Token 或 Authorization: Bearer）",
}

WHY_FALLBACK = "凭据不可用（未知归因码）"


def why_text(err):
    """归因码 → 一句中文原因。三处 401 的 why 都用它，不再各写一份。"""
    return _WHY.get(str(err or ""), WHY_FALLBACK)
