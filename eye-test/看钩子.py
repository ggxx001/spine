# -*- coding: utf-8 -*-
"""看钩子.py —— input_watch.py 的看门：它挂了就自动拉起，并写日志。
判据不看进程名，看**症状**：user_idle.json 超过 STALE_SEC 秒没更新 = 钩子死了（或从没起来）。
用法: python 看钩子.py            # 检查一次，必要时拉起
      python 看钩子.py --status   # 只看状态
"""
import os, sys, time, json, subprocess

HERE = r"D:\嘎嘎大鱼\eye-test"
WATCH = os.path.join(HERE, "input_watch.py")
IDLE = os.path.join(HERE, "user_idle.json")
LOG = os.path.join(HERE, "看钩子.log")
PYW = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\pythonw.exe"
STALE_SEC = 120          # 2 分钟没更新就当它死了
DETACHED = 0x00000008    # DETACHED_PROCESS：脱离父进程树，DSH 重启不带走


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def age():
    try:
        return time.time() - os.path.getmtime(IDLE)
    except Exception:
        return None


def start():
    try:
        p = subprocess.Popen([PYW, WATCH], cwd=HERE, creationflags=DETACHED,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return p.pid
    except Exception as e:
        log("启动失败: %s" % e)
        return None


def main():
    status_only = "--status" in sys.argv
    a = age()
    alive = (a is not None and a <= STALE_SEC)
    info = {"idle_file_age_sec": (round(a, 1) if a is not None else None), "alive": alive,
            "stale_sec": STALE_SEC}
    if status_only:
        print(json.dumps(info, ensure_ascii=False))
        return 0 if alive else 1
    if alive:
        print(json.dumps(dict(info, action="none"), ensure_ascii=False))
        return 0
    pid = start()
    time.sleep(2.5)
    a2 = age()
    ok = (a2 is not None and a2 <= STALE_SEC)
    log(("拉起 pid=%s" % pid) + (" 成功" if ok else " 仍未更新"))
    print(json.dumps(dict(info, action="restarted", pid=pid, ok_after=ok,
                          idle_file_age_after=(round(a2, 1) if a2 is not None else None)), ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
