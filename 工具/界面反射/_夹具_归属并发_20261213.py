# -*- coding: utf-8 -*-
"""夹具：同一张 脊髓归属.json 被 CLI 侧（脊髓统）与服务侧（反射服务）并发 read-modify-write 时，
      到底会丢多少条归属/续期。

2026-12-13 修 core-owner-table-two-impls（P1）。改前两边是两套裸实现：
  脊髓统._owner_load/_owner_save   ：裸 dict、读-改-写、无锁、异常静默 pass
  反射服务._own_load/_own_save     ：{"windows":{...}}、只有进程内 RLock、无跨进程锁
于是 CLI 与服务同时 claim/续期 → 后写者整表覆盖前写者：条目凭空消失。

跑法（不动键鼠、不连服务、只写 --file 指定的临时文件）：
  python _夹具_归属并发_20261213.py --mode old     # 改前：两边各走各自的裸 RMW
  python _夹具_归属并发_20261213.py --mode new     # 改后：两边都走 归属.claim（唯一实现 + 跨进程锁）
  python _夹具_归属并发_20261213.py --boundary     # 边界：坏 JSON / 文件缺失 / 只读目录
输出：一行 JSON（期望 200 条；改前会明显少）。rc 恒 0——读数由调用方判，脚本不自称通过。
"""
import argparse
import json
import multiprocessing as mp
import os
import random
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

N_PER_PROC = 50          # 每个进程 claim/续期多少个不同窗口
CLI_BASE_HWND = 700000
SVC_BASE_HWND = 800000


# ---------- 工作进程 ----------

def _entry(owner, hwnd, ttl=120):
    return {"owner": owner, "task": "fixture", "at": time.time(), "ttl": int(ttl), "pid": os.getpid()}


def _work(side, mode, path, n, base_hwnd, barrier, q):
    """side=cli/svc，mode=old/new。每个窗口做一次 claim + 一次续期（同一 hwnd 再写一遍 at）。"""
    sys.path.insert(0, HERE)
    done = 0
    err = ""
    try:
        if side == "cli":
            import 脊髓统 as S
            S.OWNERF = path
        else:
            import 反射服务 as V
            V.OWNF = path
        barrier.wait(timeout=30)
        for i in range(n):
            hwnd = base_hwnd + i
            for _round in range(2):          # 0=claim，1=续期
                if mode == "old":
                    # 改前口径：读整表 → 改 → 写整表（中间故意留一点窗口，等价于真实 claim 的执行间隙）
                    if side == "cli":
                        w = S._owner_load()
                        w[str(hwnd)] = _entry("cli-%d" % os.getpid(), hwnd)
                        time.sleep(random.uniform(0.0, 0.002))
                        S._owner_save(w)
                    else:
                        t = V._own_load()
                        t["windows"][str(hwnd)] = _entry("svc-%d" % os.getpid(), hwnd)
                        time.sleep(random.uniform(0.0, 0.002))
                        V._own_save(t)
                else:
                    if side == "cli":
                        ok, _info = S._owner_claim("cli-%d" % os.getpid(), hwnd, "fixture", 120)
                    else:
                        ok, _info = V._own_claim("svc-%d" % os.getpid(), hwnd, "fixture", 120)
                    if not ok:
                        err = str((_info or {}).get("code") or _info)
                done += 1
    except Exception as e:
        err = "%s: %r" % (type(e).__name__, e)
    q.put({"side": side, "pid": os.getpid(), "ops": done, "err": err})


def _read_file(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return (d or {}).get("windows") or {}


# ---------- 并发丢更新 ----------

def run_concurrent(mode, path, n, procs_per_side=2):
    if os.path.exists(path):
        os.remove(path)
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(procs_per_side * 2)
    q = ctx.Queue()
    jobs = []
    for side in ("cli", "svc"):
        base = CLI_BASE_HWND if side == "cli" else SVC_BASE_HWND
        for k in range(procs_per_side):
            p = ctx.Process(target=_work, args=(side, mode, path, n, base + k * n, barrier, q))
            p.start()
            jobs.append(p)
    reports = [q.get(timeout=180) for _ in jobs]
    for p in jobs:
        p.join(timeout=60)
    try:
        win = _read_file(path)
    except Exception as e:
        win = {}
        reports.append({"side": "reader", "err": repr(e)})
    expect = n * procs_per_side * 2
    cli_left = sum(1 for k in win if int(k) >= CLI_BASE_HWND and int(k) < CLI_BASE_HWND + n * procs_per_side)
    svc_left = sum(1 for k in win if int(k) >= SVC_BASE_HWND and int(k) < SVC_BASE_HWND + n * procs_per_side)
    return {"mode": mode, "expect": expect, "kept": len(win),
            "lost": expect - len(win), "cli_kept": cli_left, "svc_kept": svc_left,
            "errors": [r for r in reports if r.get("err")],
            "file": path}


# ---------- 边界三态 ----------

def _probe(path, label):
    """同一组边界在「当前代码」下的读数。改前跑一次、改后跑一次，两份对照。"""
    import 反射服务 as V
    import 脊髓统 as S
    V.OWNF = path
    S.OWNERF = path
    out = {"case": label}
    # 读
    t = V._own_load()
    out["svc_load_windows"] = len((t or {}).get("windows") or {})
    out["svc_load_shape"] = "windows" if isinstance(t, dict) and "windows" in t else repr(type(t))
    w = S._owner_load()
    out["cli_load_items"] = len(w or {})
    # 写
    try:
        V._own_save({"windows": {str(CLI_BASE_HWND): _entry("probe", CLI_BASE_HWND)}})
        out["svc_save_raised"] = False
    except Exception as e:
        out["svc_save_raised"] = repr(e)
    try:
        S._owner_save({str(CLI_BASE_HWND): _entry("probe", CLI_BASE_HWND)})
        out["cli_save_raised"] = False
    except Exception as e:
        out["cli_save_raised"] = repr(e)
    # claim 三态：成功 / 被占 / 读不出
    ok, info = V._own_claim("probe", CLI_BASE_HWND, "boundary", 120)
    out["svc_claim_ok"] = bool(ok)
    out["svc_claim_code"] = str((info or {}).get("code") or "")
    ok2, info2 = S._owner_claim("probe2", CLI_BASE_HWND, "boundary", 120) if hasattr(S, "_owner_claim") else (None, {})
    out["cli_claim_ok"] = ok2
    out["cli_claim_code"] = str((info2 or {}).get("code") or "")
    return out


def run_boundary():
    res = []
    d = tempfile.mkdtemp(prefix="ownfix_")
    # 1) 坏 JSON
    p1 = os.path.join(d, "bad.json")
    with open(p1, "w", encoding="utf-8") as f:
        f.write('{"windows": {"123": {"owner": "x"')      # 半截
    res.append(_probe(p1, "坏JSON"))
    # 2) 文件缺失
    p2 = os.path.join(d, "missing.json")
    res.append(_probe(p2, "文件缺失"))
    # 3) 只读目录（icacls 拒写当前用户；用完 /remove:d 复原）
    p3dir = os.path.join(d, "ro")
    os.makedirs(p3dir, exist_ok=True)
    user = os.environ.get("USERNAME") or ""
    ro_ok = False
    if user:
        rc = os.system('icacls "%s" /deny "%s:(W,D)" >nul 2>&1' % (p3dir, user))
        ro_ok = (rc == 0)
    p3 = os.path.join(p3dir, "owner.json")
    res.append(_probe(p3, "只读目录" + ("" if ro_ok else "(icacls失败，按普通目录跑)")))
    if ro_ok:
        os.system('icacls "%s" /remove:d "%s" >nul 2>&1' % (p3dir, user))
    try:
        for f in os.listdir(p3dir):
            os.remove(os.path.join(p3dir, f))
        os.rmdir(p3dir)
        for f in ("bad.json",):
            try:
                os.remove(os.path.join(d, f))
            except Exception:
                pass
        try:
            os.remove(p1 + ".lock")
        except Exception:
            pass
        os.rmdir(d)
    except Exception:
        pass
    return {"boundary": res}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="", choices=["", "old", "new"])
    ap.add_argument("--boundary", action="store_true")
    ap.add_argument("--file", default="")
    ap.add_argument("--n", type=int, default=N_PER_PROC)
    a = ap.parse_args()
    if a.boundary:
        print(json.dumps(run_boundary(), ensure_ascii=False))
        return 0
    if not a.mode:
        ap.error("要 --mode old|new 或 --boundary")
    d = tempfile.mkdtemp(prefix="ownfix_conc_")
    path = a.file or os.path.join(d, "脊髓归属.json")
    out = run_concurrent(a.mode, path, a.n)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
