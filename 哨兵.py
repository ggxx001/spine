# -*- coding: utf-8 -*-
"""哨兵.py —— 给 K3（退出码）绑一个内核可见的副作用。

为什么：rc=0 是「被测进程自称正常」，不是「它真干了活」。
   2026-11-21 实锤：rc=0 但脚本一行没执行。
做法：调用时生成随机 nonce，通过环境变量告诉被验命令「成功后把哨兵写到这里」；
   判定从「rc==0」升级成「rc==0 且 哨兵存在 且 哨兵是这次新写的 且 nonce 对得上」。

用法:
  python 哨兵.py run -- <命令...>          跑命令，按哨兵判成功
  python 哨兵.py demo                      自测（造一个写哨兵的小命令）

被验命令的约定（三行）：
  import os, json
  p = os.environ.get("SENTINEL_PATH")
  if p: json.dump({"nonce": os.environ.get("SENTINEL_NONCE"), "ok": True}, open(p, "w"))
"""
import json, os, subprocess, sys, tempfile, time, uuid


def run(cmd):
    nonce = uuid.uuid4().hex[:12]
    path = os.path.join(tempfile.gettempdir(), "sentinel-%s.json" % nonce)
    try:
        os.remove(path)
    except Exception:
        pass
    env = dict(os.environ)
    env["SENTINEL_PATH"] = path
    env["SENTINEL_NONCE"] = nonce
    t0 = time.time()
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        rc = p.returncode
        out = ((p.stdout or "") + (p.stderr or ""))[-400:]
    except Exception as e:
        rc = -1
        out = "调用异常: %s" % str(e)[:200]

    exists = os.path.exists(path)
    fresh = exists and (os.path.getmtime(path) >= t0 - 1.0)
    nonce_ok = False
    if exists:
        try:
            nonce_ok = json.load(open(path, encoding="utf-8")).get("nonce") == nonce
        except Exception:
            nonce_ok = False

    # 三条同时成立才算「真执行成功」；rc 只是入场券
    ok = (rc == 0) and exists and fresh and nonce_ok
    reasons = []
    if rc != 0:
        reasons.append("rc=%d≠0" % rc)
    if not exists:
        reasons.append("哨兵没写（命令跑了但没干活，或被吞错）")
    elif not fresh:
        reasons.append("哨兵是旧的（mtime 早于本次启动）")
    elif not nonce_ok:
        reasons.append("哨兵 nonce 对不上（可能是拿旧文件冒充）")
    res = {"ok": ok, "rc": rc, "sentinel": path, "exists": exists,
           "fresh": fresh, "nonce_ok": nonce_ok, "ms": int((time.time() - t0) * 1000),
           "why": "" if ok else "；".join(reasons), "tail": out}
    try:
        os.remove(path)
    except Exception:
        pass
    return res


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("run", "demo"):
        print(__doc__)
        return 2
    if sys.argv[1] == "demo":
        # 造两个小命令：一个真写哨兵，一个假成功（rc=0 但不写）
        good = ("import os,json;"
                "p=os.environ.get('SENTINEL_PATH');"
                "json.dump({'nonce':os.environ.get('SENTINEL_NONCE'),'ok':True},open(p,'w'));"
                "print('did the work')")
        bad = "print('pretended to work')"
        a = run([sys.executable, "-c", good])
        b = run([sys.executable, "-c", bad])
        passed = bool(a["ok"] and not b["ok"])
        print(json.dumps({"真干活": a, "假成功": b}, ensure_ascii=False, indent=1))
        print()
        print("判读：真干活应 ok=true；假成功应 ok=false 且 why 提到「哨兵没写」")
        # 末行给自检消费
        print(json.dumps({"ok": passed, "real_ok": a["ok"], "fake_rejected": not b["ok"],
                          "fake_why": b.get("why")}, ensure_ascii=False))
        return 0 if passed else 1
    # run 模式
    i = sys.argv.index("--") if "--" in sys.argv else 2
    cmd = sys.argv[i + 1:] if "--" in sys.argv else sys.argv[2:]
    if not cmd:
        print("缺少命令"); return 2
    r = run(cmd)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
