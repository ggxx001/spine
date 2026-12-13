# -*- coding: utf-8 -*-
"""_测_凭据_统一_20261213.py —— 桩实测：三份读法统一到 凭据.py 之后，读数是否真的一致。

不起服务、不碰真 token（把 凭据.HERE 与 SPINE_DIR 都指到临时目录）、不发网络请求。
用法：python _测_凭据_统一_20261213.py   （末尾一行 JSON 是可对账的结论）
"""
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import 凭据

TMP = tempfile.mkdtemp(prefix="cred_stub_")
# 目录口径整体搬到临时目录：spine-token.txt 走 SPINE_DIR，服务token.txt 走 凭据.HERE
凭据.HERE = TMP
os.environ["SPINE_DIR"] = TMP
for _k in ("SPINE_TOKEN_FILE", "SPINE_VISION_TOKEN_FILE"):
    os.environ.pop(_k, None)

P_SPINE = os.path.join(TMP, "spine-token.txt")
P_LEGACY = os.path.join(TMP, "服务token.txt")
TOK1 = "AAA-spine-111"
TOK2 = "BBB-legacy-222"

CASES = []


def load(name, fname):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fname))
    m = importlib.util.module_from_spec(spec)
    m.__name__ = name
    spec.loader.exec_module(m)
    return m


def write(p, s):
    with open(p, "w", encoding="utf-8") as f:
        f.write(s + "\n")


def clear():
    for p in (P_SPINE, P_LEGACY):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def case(name, got, want, extra=""):
    ok = got == want
    CASES.append({"case": name, "ok": ok, "got": got, "want": want})
    print("%-46s %s  got=%r want=%r %s" % (name, "OK " if ok else "FAIL", got, want, extra))
    return ok


def main():
    TGT = load("_stub_target", "目标.py")
    VP = load("_stub_vp", "视觉进程.py")
    KR = load("_stub_kr", "快读.py")

    print("=== ① 只放 spine-token.txt（TOK1） ===")
    clear()
    write(P_SPINE, TOK1)
    a = TGT._svc_token()
    b = VP.token()
    c, cerr = KR.service_token()
    print("目标._svc_token()      =", repr(a))
    print("视觉进程.token()       =", repr(b))
    print("快读.service_token()   =", repr((c, cerr)))
    case("① 目标 读到 TOK1", a, TOK1)
    case("① 视觉进程 读到 TOK1", b, TOK1)
    case("① 快读 读到 TOK1", (c, cerr), (TOK1, ""))

    print("\n=== ② 只放 服务token.txt（TOK2） ===")
    clear()
    write(P_LEGACY, TOK2)
    a = TGT._svc_token()
    b = VP.token()
    c, cerr = KR.service_token()
    print("目标._svc_token()      =", repr(a))
    print("视觉进程.token()       =", repr(b))
    print("快读.service_token()   =", repr((c, cerr)))
    case("② 目标 读到 TOK2", a, TOK2)
    case("② 视觉进程 读到 TOK2", b, TOK2)
    case("② 快读 读到 TOK2", (c, cerr), (TOK2, ""))

    print("\n=== ③ 两种头都过 check（服务token.txt=TOK2） ===")
    for label, h in (("X-Spine-Token", {"X-Spine-Token": TOK2}),
                     ("Authorization: Bearer", {"Authorization": "Bearer " + TOK2}),
                     ("Bearer 小写", {"Authorization": "bearer " + TOK2})):
        got = 凭据.check(h)
        print("凭据.check(%-22s) = %r" % (label, got))
        case("③ %s 通过" % label, got, (True, ""))

    print("\n=== ④ 错 token / 无头 / 无凭据 ===")
    got = 凭据.check({"X-Spine-Token": "WRONG"})
    print("凭据.check(错 X-Spine-Token)      =", repr(got))
    case("④ 错 token → mismatch", got, (False, "mismatch"))
    got = 凭据.check({"Authorization": "Bearer WRONG"})
    print("凭据.check(错 Bearer)             =", repr(got))
    case("④ 错 Bearer → mismatch", got, (False, "mismatch"))
    got = 凭据.check({})
    print("凭据.check(无头)                  =", repr(got))
    case("④ 无头 → no_header", got, (False, "no_header"))
    print("快读.token_state(无头)            =", repr(KR.token_state({})))
    case("④ 快读 无头 → no_header", KR.token_state({}), "no_header")
    print("快读.token_state(错头)            =", repr(KR.token_state({"X-Spine-Token": "WRONG"})))
    case("④ 快读 错头 → mismatch", KR.token_state({"X-Spine-Token": "WRONG"}), "mismatch")

    print("\n=== ⑤ 删文件后 2 秒缓存必须立刻失效（旧测试 快读写路由收口 依赖这条） ===")
    clear()
    got = 凭据.read_token()
    print("凭据.read_token(全删)             =", repr(got))
    case("⑤ 全删 → no_file", got, ("", "no_file"))
    print("快读.service_token(全删)          =", repr(KR.service_token()))
    case("⑤ 快读 全删 → no_file", KR.service_token(), ("", "no_file"))
    print("快读.token_state(全删)            =", repr(KR.token_state({"X-Spine-Token": TOK2})))
    case("⑤ 快读 state → file_no_file", KR.token_state({"X-Spine-Token": TOK2}), "file_no_file")
    write(P_LEGACY, "")
    got = 凭据.read_token()
    print("凭据.read_token(空文件)           =", repr(got))
    case("⑤ 空文件 → empty", got, ("", "empty"))

    print("\n=== ⑥ why_text 各码一句（401 的话术只有这一份） ===")
    for code in ("no_file", "empty", "read_err", "no_token", "no_header", "mismatch"):
        t = 凭据.why_text(code)
        print("why_text(%-9s) = %s" % (code, t))
        case("⑥ why_text(%s) 非空" % code, bool(t) and t != 凭据.WHY_FALLBACK, True)
    case("⑥ no_file 话术点名 服务token.txt", "服务token.txt" in 凭据.why_text("no_file"), True)
    case("⑥ no_file 话术说「不存在」", "不存在" in 凭据.why_text("no_file"), True)

    bad = [c for c in CASES if not c["ok"]]
    out = {"pass": len(CASES) - len(bad), "total": len(CASES),
           "fails": [c["case"] for c in bad]}
    print("\n" + json.dumps(out, ensure_ascii=False))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
