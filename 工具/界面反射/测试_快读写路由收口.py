# -*- coding: utf-8 -*-
"""测试_快读写路由收口.py —— 快读服务写路由的不变量（凭据 → 让位闸 → 才派发）

锁的是不变量，不是公式/快照/实现细节：
  A. 写路由（/click、/circle）只收 POST：GET 打过来一律 405 + `Allow: POST`。
  B. 凭据 fail-closed：没头 / 错头 / token 文件读不到 / token 文件为空 → 401 err=no_token。
     四种情形都必须拒——「读不到就放行」是最容易悄悄回来的退化。
  C. 凭据对了但闸门拒绝 → 403 err=gate_blocked，且**一个事件都不发**（click_css 零调用）。
  D. 凭据 + 闸门都过 → 200，且派发**恰好一次**（不是零次、不是两次）。
  E. 派发点自带闸（不靠路由层）：直接调 click_css，闸拒时 cdp_cmd 零调用且 refused=gate；
     闸放行时恰好两次 mousePressed/mouseReleased。这一条守的是「将来给 /circle 加点击
     或新增调用方时绕不过去」。
  F. 读路由不受影响：闸门拒绝的情况下 /ping 仍然 200——读路由不认凭据、不问闸门。

做法：真起一个 ThreadingHTTPServer（随机端口）跑 快读.H，token 指向临时文件（不碰真 token），
闸门与 CDP 派发用桩替换——这条测试不派发任何真实键鼠事件，也不连 CDP。

用法：python 测试_快读写路由收口.py      # 全 PASS 退出 0，否则退出 1
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import 快读 as KR

FAILS = []
CHECKS = [0]


def check(name, ok, detail=""):
    CHECKS[0] += 1
    if not ok:
        FAILS.append("%s%s" % (name, ("  —— " + detail) if detail else ""))
    return ok


# ── 桩：闸门 / CDP / 场景（本测试不碰真键鼠、不连 CDP） ─────────────────────────
GATE = {"verdict": (0, "")}
DISPATCH = []


def fake_check():
    return GATE["verdict"]


def fake_click_css(target, x, y):
    DISPATCH.append(("click_css", x, y))
    if GATE["verdict"][0] != 0:
        return {"pressed": False, "released": False, "refused": "gate", "why": GATE["verdict"][1]}
    return {"pressed": True, "released": True}


def fake_cdp(target, method, params=None, timeout=10):
    DISPATCH.append((method, (params or {}).get("type")))
    return {"id": 1, "result": {}}


SCENE = {"window": "T", "frame": {"x": 0, "y": 0, "w": 800, "h": 600},
         "items": [{"name": "按钮甲", "kind": "button", "func": "", "region": "主区",
                    "rect": [10, 10, 100, 30], "screen": [10, 10, 100, 30],
                    "merged": False, "role": None, "sel": None}],
         "blocks": []}


def fake_read_scene(window=None, force=True):
    return SCENE, 1.0, True


def fake_blocks_of(sc):
    return [{"id": 1, "label": "主区", "parent": None, "rect": [0, 0, 800, 600], "count": 1, "use": ""}]


def fake_atoms_of(sc):
    return [{"name": "按钮甲", "kind": "button", "func": "", "region": "主区",
             "center": [60, 25], "rect": [10, 10, 100, 30]}]


def fake_do_query(text, sc, top=3):
    return {"top": [{"name": "按钮甲", "rect_screen": [10, 10, 100, 30], "score": 90}]}


def fake_diff(snap, sc):
    return {"first": False, "changed": True, "counts": {}}


KR.闸门.check = fake_check
KR.cdp_cmd = fake_cdp
KR.read_scene = fake_read_scene
KR.blocks_of = fake_blocks_of
KR.atoms_of = fake_atoms_of
KR.diff_against = fake_diff
KR.idle_ms = lambda: 999999
KR.js_eval = lambda target, expr, timeout=10: "按钮甲"
KR.ELEM.match_target = lambda *a, **k: {"webSocketDebuggerUrl": "ws://stub"}
KR.SC.do_query = fake_do_query

TOK = "TEST-TOKEN-0123456789"
TMPDIR = tempfile.mkdtemp(prefix="okread_")
TOKFILE = os.path.join(TMPDIR, "服务token.txt")
with open(TOKFILE, "w", encoding="utf-8") as f:
    f.write(TOK + "\n")
KR.TOKEN_FILE = TOKFILE
KR.DIR = TMPDIR            # 凭据告警日志落临时目录，不污染正本 反射日志.txt（fix-1 m3）

SRV = KR.ThreadingHTTPServer(("127.0.0.1", 0), KR.H)
SRV.daemon_threads = True
PORT = SRV.server_address[1]
TH = threading.Thread(target=SRV.serve_forever, daemon=True)
TH.start()
BASE = "http://127.0.0.1:%d" % PORT


def req(method, path, headers=None, data=None):
    r = urllib.request.Request(BASE + path, method=method, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, dict(resp.headers), json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        try:
            obj = json.loads(body)
        except Exception:
            obj = {"raw": body}
        return e.code, dict(e.headers), obj


def post(path, token=None, body=None):
    h = {"Content-Type": "application/x-www-form-urlencoded"}
    if token:
        h["X-Spine-Token"] = token
    data = body.encode("utf-8") if body else b""
    return req("POST", path, headers=h, data=data)


def main():
    # 路由表的唯一来源：新增写路由必须自动落进这一套不变量
    write_paths = list(getattr(KR, "WRITE_PATHS", ()))
    check("写路由表非空", bool(write_paths), "WRITE_PATHS=%r" % (write_paths,))

    # A. 写路由只收 POST
    for p in write_paths:
        code, hdrs, obj = req("GET", p + "?x=10&y=10")
        check("GET %s → 405" % p, code == 405, "got %s %r" % (code, obj))
        allow = hdrs.get("Allow") or hdrs.get("allow") or ""
        check("GET %s 给 Allow: POST" % p, allow.upper() == "POST", "Allow=%r" % allow)

    # B. 凭据 fail-closed 四形态
    GATE["verdict"] = (0, "")
    for p in write_paths:
        code, _h, obj = post(p)
        check("POST %s 无头 → 401" % p, code == 401 and obj.get("err") == "no_token",
              "got %s %r" % (code, obj))
        code, _h, obj = post(p, token="WRONG")
        check("POST %s 错头 → 401" % p, code == 401 and obj.get("err") == "no_token",
              "got %s %r" % (code, obj))
    try:
        KR._TOKEN_WARN.update(state="", t=0.0)      # 让 401 告警在这次缺失时必然落一行
        os.remove(TOKFILE)
        code, _h, obj = post(write_paths[0], token=TOK)
        check("token 文件不存在 → 401（fail-closed）",
              code == 401 and obj.get("err") == "no_token", "got %s %r" % (code, obj))
        # fix-1 m3：401 必须能归因到「本机没有凭据文件」，而不是「客户端没带头」
        check("token 文件不存在 → token_state=file_no_file",
              obj.get("token_state") == "file_no_file", "got %r" % (obj.get("token_state"),))
        check("token 文件不存在 → why 指向 服务token.txt（不是「你没带头」）",
              "服务token.txt" in (obj.get("why") or "") and "不存在" in (obj.get("why") or ""),
              "why=%r" % (obj.get("why"),))
        _logp = os.path.join(TMPDIR, "反射日志.txt")
        _log = open(_logp, encoding="utf-8").read() if os.path.exists(_logp) else ""
        check("token 文件不存在 → 反射日志.txt 有一行 401 归因（file_no_file）",
              "快读 8826 写路由 401" in _log and "file_no_file" in _log, "log=%r" % _log[-160:])
        open(TOKFILE, "w", encoding="utf-8").close()
        code, _h, obj = post(write_paths[0], token=TOK)
        check("token 文件为空 → 401（fail-closed）",
              code == 401 and obj.get("err") == "no_token", "got %s %r" % (code, obj))
        check("token 文件为空 → token_state=file_empty",
              obj.get("token_state") == "file_empty", "got %r" % (obj.get("token_state"),))
    finally:
        with open(TOKFILE, "w", encoding="utf-8") as f:
            f.write(TOK + "\n")

    # F. 读路由不问凭据、不问闸门：闸门拒绝时 /ping 仍 200
    GATE["verdict"] = (3, "她 1.2 秒前还在动键鼠（低级钩子判定）")
    code, _h, obj = req("GET", "/ping")
    check("闸门拒绝时 /ping 仍 200（读路由不受影响）", code == 200 and obj.get("ok") is True,
          "got %s %r" % (code, obj))

    # C. 凭据对了但闸门拒绝 → 403，且零派发
    del DISPATCH[:]
    for p in write_paths:
        code, _h, obj = post(p, token=TOK)
        check("POST %s 闸门拒绝 → 403" % p,
              code == 403 and obj.get("err") == "gate_blocked", "got %s %r" % (code, obj))
        check("POST %s 闸门拒绝回执带 why" % p, bool(obj.get("why")), "obj=%r" % (obj,))
        check("POST %s 闸门拒绝不搞场景/不派发" % p, not DISPATCH, "dispatch=%r" % (DISPATCH,))

    # D. 凭据 + 闸门都过 → 200 且派发恰好一次（/click 走真派发路径，桩掉 click_css）
    GATE["verdict"] = (0, "")
    orig_click = KR.click_css
    KR.click_css = fake_click_css
    try:
        del DISPATCH[:]
        code, _h, obj = post("/click", token=TOK)
        check("POST /click 放行 → 200", code == 200, "got %s %r" % (code, obj))
        check("POST /click 放行 → 回执 ok:true", obj.get("ok") is True, "obj=%r" % (obj,))
        check("POST /click 放行 → 派发恰好一次", len(DISPATCH) == 1, "dispatch=%r" % (DISPATCH,))
        # 参数走 body 也要认（POST 不只是换个动词）
        del DISPATCH[:]
        code, _h, obj = post("/click", token=TOK, body="text=%E6%8C%89%E9%92%AE%E7%94%B2")
        check("POST /click 参数在 body 里也能点", code == 200 and len(DISPATCH) == 1,
              "got %s dispatch=%r" % (code, DISPATCH))
        del DISPATCH[:]
        code, _h, obj = post("/circle", token=TOK)
        check("POST /circle 放行 → 200 且不派发",
              code == 200 and obj.get("ok") is True and not DISPATCH,
              "got %s %r dispatch=%r" % (code, obj, DISPATCH))
    finally:
        KR.click_css = orig_click

    # E. 派发点自带闸：直接调 click_css（不经过路由）
    del DISPATCH[:]
    GATE["verdict"] = (3, "允许操作已关闭")
    out = KR.click_css({"webSocketDebuggerUrl": "ws://stub"}, 10, 10)
    check("click_css 闸拒 → refused=gate", out.get("refused") == "gate", "out=%r" % (out,))
    check("click_css 闸拒 → 零 CDP 事件", not DISPATCH, "dispatch=%r" % (DISPATCH,))
    check("click_css 闸拒 → pressed/released 都是 False",
          out.get("pressed") is False and out.get("released") is False, "out=%r" % (out,))

    del DISPATCH[:]
    GATE["verdict"] = (0, "")
    out = KR.click_css({"webSocketDebuggerUrl": "ws://stub"}, 10, 10)
    kinds = [d[1] for d in DISPATCH]
    check("click_css 放行 → 恰好两次 CDP 事件", len(DISPATCH) == 2, "dispatch=%r" % (DISPATCH,))
    check("click_css 放行 → 先按下后抬起", kinds == ["mousePressed", "mouseReleased"], "kinds=%r" % (kinds,))
    check("click_css 放行 → pressed/released 都是 True",
          out.get("pressed") is True and out.get("released") is True, "out=%r" % (out,))

    SRV.shutdown()
    print("")
    print("检查 %d 项" % CHECKS[0])
    print("结论：%s" % ("PASS（0 项失败）" if not FAILS else "FAIL（%d 项）" % len(FAILS)))
    for f in FAILS:
        print("   - " + f)
    # 自报计数：回归.py 的文本兜底认不出「0 项失败」（只认 "N/M PASS" 与 "失败 N 条"），
    # 缺这一行时全绿也会被汇总判红。形状 {"pass":N,"total":M,"fails":[…]}。
    print(json.dumps({"pass": CHECKS[0] - len(FAILS), "total": CHECKS[0], "fails": FAILS},
                     ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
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
