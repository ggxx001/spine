# -*- coding: utf-8 -*-
"""_做回滚副本_20261213.py —— 生成改前副本 `_before_20261213_序列.py` / `_before_20261213_闸门.py`。

为什么不用 git：她的口径是回滚走 `.rollback\` 或 `_before_` 副本，不许 `git checkout`。
为什么不用现成的 `_before_序列.py`：那是 16:02 的副本，早于今天下午的三处修复
（human_required 凭证层 / executed 单向 / _shot_changed 三态）——拿它回滚会把三处一起冲掉。
所以这里从**当前文件**按「我这次改的三块」逆着切回去，切完自证：副本里 ① 应当重现 ok=True。

用法：python _做回滚副本_20261213.py
"""
import io
import os
import py_compile
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def rd(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


def wr(p, s):
    with io.open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


OLD_LEASE = '''_LEASE_WARN = []    # 本轮回执要带出去的租约降级说明（模块不可用/文件坏），只用于「说清楚」，不改行为


def _lease_gate(i, name, st):
    """租约校验（2026-12-09 节点 1b13efe7）：**给了 lease_id 才校验**，不给＝旧行为、零影响。

    返回 (ok, info)。ok=False 时 info 是可以直接塞进序列回执的拒绝体：
      {"ok": False, "reason": "lease_denied", "need_user": False, "why": "...", "lease_id": "..."}
    调用点在 STOP 检查之后、hooks 与让位闸之前：被拒时一个 Win32 调用都不发（不截图、不点、不打字）。

    窗口一致性：取步里的 `window`（脊髓全线认窗口都用标题片段），步里没写就只校 lease_id
    的存在与有效期——序列的 window 字段本来就是可选的，不该因为没写就判成「窗口不一致」。

    降级：租约模块 import 不了 / 校验抛异常 → 放行 + lease_warn，绝不让动作全挂。
    """
    lid = ""
    if isinstance(st, dict):
        lid = str(st.get("lease_id") or "").strip()
    if not lid:
        lid = str(_opt("--lease-id") or "").strip()
    if not lid:
        return True, {}
    try:
        import 租约 as _L
    except Exception as e:                       # pragma: no cover
        w = "租约模块不可用（%s），本步未校验租约" % type(e).__name__
        _LEASE_WARN.append(w)
        return True, {"lease_warn": w}
    win = ""
    if isinstance(st, dict):
        win = str(st.get("window") or st.get("lease_window") or "").strip()
    try:
        ok, info = _L.check(lid, win or None)
    except Exception as e:                       # pragma: no cover
        w = "租约校验异常（%s），本步按放行处理" % type(e).__name__
        _LEASE_WARN.append(w)
        return True, {"lease_warn": w}
    if not ok:
        info = dict(info)
        info["step"] = i
        info["kind"] = name
        return False, info
    if (info or {}).get("lease_warn"):
        _LEASE_WARN.append(info["lease_warn"])
    return True, info'''


def slice_by_anchor(text, start_anchor, end_anchor, repl, label):
    """[start_anchor 那一行 .. end_anchor 那一行之前) 换成 repl；两锚都必须唯一。"""
    s = text.find(start_anchor)
    assert s >= 0, "找不到起点锚：" + label
    assert text.find(start_anchor, s + 1) < 0, "起点锚不唯一：" + label
    e = text.find(end_anchor, s)
    assert e > s, "找不到终点锚：" + label
    return text[:s] + repl + text[e:]


# ---------------- 序列.py ----------------
seq = rd(os.path.join(HERE, "序列.py"))
seq2 = slice_by_anchor(
    seq,
    "_LEASE_WARN = []    # 本轮回执要带出去的租约降级说明（pass 但带 warn）",
    "# ==== 2026-12-13（P1 act-seq-fastrun-bypass）步骨架",
    OLD_LEASE + "\n\n\n",
    "序列/租约闸",
)
seq2 = slice_by_anchor(
    seq2,
    "    # 2026-12-13（债 flow-lease-gate-inside-executor）：判据在 闸门.guard_lease",
    "    _t_ms = t0      # 本步「动手耗时」起点",
    "    _lok, _linfo = _lease_gate(i, name, st)\n"
    "    if not _lok:\n"
    "        return (dict(_linfo), None, True)\n",
    "序列/prelude消费",
)
seq2 = slice_by_anchor(
    seq2,
    '    if _LEASE_WARN:\n        # 2026-12-13（债 flow-lease-gate-inside-executor）：改前 `r.setdefault',
    "    results.append(r); log(json.dumps(r, ensure_ascii=False))",
    '    if _LEASE_WARN:\n        r.setdefault("lease_warn", _LEASE_WARN[-1])\n',
    "序列/close全量",
)
out_seq = os.path.join(HERE, "_before_20261213_序列.py")
wr(out_seq, seq2)

# ---------------- 闸门.py ----------------
gate = rd(os.path.join(HERE, "闸门.py"))
gate2 = slice_by_anchor(
    gate,
    "# ================================================================ 租约闸（统一下沉 2026-12-13）",
    "def main():",
    "",
    "闸门/guard_lease",
)
out_gate = os.path.join(HERE, "_before_20261213_闸门.py")
wr(out_gate, gate2)

for p in (out_seq, out_gate):
    py_compile.compile(p, doraise=True)
    print("compiled ok:", os.path.basename(p), os.path.getsize(p), "bytes")

# ---------------- 自证：副本里 ① import 失败应当重现 ok=True ----------------
os.environ["SPINE_EFFECT"] = "0"
import importlib.util                       # noqa: E402

spec = importlib.util.spec_from_file_location("序列", out_seq)
m = importlib.util.module_from_spec(spec)
sys.modules["序列"] = m
spec.loader.exec_module(m)
import 闸门 as G                             # noqa: E402
G.check = lambda: (0, "")
saved = sys.modules.get("租约", "<<absent>>")
sys.modules["租约"] = None
try:
    res, failed = m._run_once([{"wait": 0.01, "lease_id": "ROLLBACK-CHECK"}],
                              base=0, tr=None, _compile_off=True)
    r = res[0]
    print("回滚副本 ① import 失败 → ok=%r state=%r lease_warn=%r failed=%r"
          % (r.get("ok"), r.get("state"), r.get("lease_warn"), failed))
    ok_repro = (r.get("ok") is True and r.get("state") == "ok")
finally:
    if saved == "<<absent>>":
        sys.modules.pop("租约", None)
    else:
        sys.modules["租约"] = saved

print("副本是否重现改前 bug（① ok=True）:", ok_repro)
sys.exit(0 if ok_repro else 1)
