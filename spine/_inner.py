"""内环：在子进程里跑引擎自己的反射服务（不占 8811、不起视觉预热）。

为什么要子进程：反射服务.main() 在 serve_forever 里阻塞，而且它把 PORT/TOKEN/SRV 放在
模块级全局；放在网关进程里就没法干净地重启它。子进程 + 引擎自带的 POST /shutdown
（排空 → 关服 → os._exit）才是它设计好的停机路径。

看门狗：网关被硬杀（TerminateProcess）时没人来叫 /shutdown，这里每秒看一眼父进程还在不在，
不在就自己退——「不留孤儿进程」这条不能只靠礼貌退出。
"""

from __future__ import annotations

import os
import sys
import threading
import time

from . import ensure_home, prepare_imports


def _watch_parent() -> None:
    pid = os.environ.get("SPINE_PARENT_PID")
    if not pid:
        return
    try:
        parent = int(pid)
    except Exception:
        return

    def loop() -> None:
        try:
            import psutil
        except Exception:
            return
        while True:
            time.sleep(1.0)
            if not psutil.pid_exists(parent):
                os._exit(0)
            try:
                if psutil.Process(parent).status() == psutil.STATUS_ZOMBIE:
                    os._exit(0)
            except Exception:
                os._exit(0)

    threading.Thread(target=loop, name="spine-parent-watch", daemon=True).start()


def main() -> int:
    ensure_home()
    prepare_imports()
    _watch_parent()
    import 反射服务  # noqa: N813  (中文模块名，引擎就是这么叫的)

    argv = ["--port", str(os.environ.get("REFLEX_PORT", "0"))]
    jl = os.environ.get("SPINE_JSONLINE_PORT")
    if jl:
        argv += ["--jsonline-port", str(jl)]
    return int(反射服务.main(argv) or 0)


if __name__ == "__main__":
    sys.exit(main())
