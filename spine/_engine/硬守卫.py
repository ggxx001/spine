# 生成物，勿手改；源=工具/界面反射/硬守卫.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""硬守卫——「整趟子进程 + 硬超时」的唯一骨架（债 locate-guarded-subprocess-dupe）。

2026-12-14 抽出来之前，`目标.py` 里有两份逐行同构的实现：
`py_uia_find_guarded` + `_UIA_WORKER_SRC`（:899/:869）与
`text_find_guarded` + `_TEXT_WORKER_SRC`（:3657/:3628）。骨架是：
  - 超时上限 = 环境变量 → 默认值（0/off 关守卫）
  - 调用方给小上限时，不能让子进程连「预算 + 启动开销」都跑不完
  - subprocess.run([PY, "-c", SRC], input=payload, capture_output=True, timeout=hard/1000)
  - 逆序找以 `__JSON__` 开头的行解析
  - 超时 / 起不来 / 没吐结果都回到同一个 miss，交给调用方降级
两份各改一处就得同步两遍，漏一遍两层行为就不一致，所以收成这一份。

worker 源码（_UIA_WORKER_SRC / _TEXT_WORKER_SRC）留在各自模块：那里面是 COM 遍历与文本
探测的正文，不是骨架。
"""

import json
import os
import subprocess
import sys

HARD_MIN_MS = 200
HARD_MAX_MS = 10000
OFF_WORDS = ("0", "off", "false", "no")
JSON_PREFIX = "__JSON__"


def timeout_ms(env_name, default_ms):
    """环境变量 → 毫秒。空 → default；0/off/false/no → 0（关守卫）；否则夹在 200..10000。"""
    env = (os.environ.get(env_name) or "").strip()
    if not env:
        return default_ms
    if env.lower() in OFF_WORDS:
        return 0
    try:
        return max(HARD_MIN_MS, min(HARD_MAX_MS, int(float(env))))
    except Exception:
        return default_ms


def deadline_ms(base_hard, budget_ms=0, launch_ms=0, caller_ms=None):
    """真正等多久。

    base_hard <= 0 → 0（关守卫，调用方退回内联实现）。
    调用方给了 caller_ms 时三者取大（2026-12-02 t6 审 H1：曾有版本用 caller_ms 直接盖掉
    budget+launch 的余量，死线紧时子进程还没跑完就被杀，必然 hard_timeout）。
    否则至少留够 budget + launch。
    """
    base = int(base_hard or 0)
    if base <= 0:
        return 0
    room = int(budget_ms or 0) + int(launch_ms or 0)
    if caller_ms:
        return max(HARD_MIN_MS, int(caller_ms or 0), room)
    return max(base, room) if budget_ms and int(budget_ms) > 0 else base


def run_guarded(worker_src, payload, hard_ms, tag, py=None, creationflags=0):
    """跑一次守卫子进程。返回 (obj, err, wall_ms)。

    obj 为 None 表示没拿到结果，err 是人话原因（tag 作层前缀，调用方靠
    `err.startswith(tag + "硬超时")` 判 kind=hard_timeout）。
    """
    py = py or sys.executable
    body = payload if isinstance(payload, bytes) else str(payload).encode("utf-8")
    t0 = __import__("time").perf_counter()
    try:
        r = subprocess.run([py, "-c", worker_src], input=body, capture_output=True,
                           timeout=hard_ms / 1000.0, creationflags=creationflags)
    except subprocess.TimeoutExpired:
        return None, "%s硬超时 %dms：子进程 COM 调用挂死，已杀进程，按 miss 降级" % (tag, hard_ms), \
            int((__import__("time").perf_counter() - t0) * 1000)
    except Exception as e:
        return None, "%s子进程失败：%s: %s" % (tag, type(e).__name__, e), \
            int((__import__("time").perf_counter() - t0) * 1000)
    txt = (r.stdout or b"").decode("utf-8", "replace")
    for line in reversed(txt.splitlines()):
        if line.startswith(JSON_PREFIX):
            try:
                return json.loads(line[len(JSON_PREFIX):]), None, \
                    int((__import__("time").perf_counter() - t0) * 1000)
            except Exception as e:
                return None, "%s喂回的 JSON 解析失败：%s" % (tag, e), \
                    int((__import__("time").perf_counter() - t0) * 1000)
    err = "子进程没吐出结果（rc=%s）：%s" % (
        r.returncode, ((r.stderr or b"").decode("utf-8", "replace") or txt)[-400:])
    return None, "%s%s" % (tag, err), int((__import__("time").perf_counter() - t0) * 1000)
