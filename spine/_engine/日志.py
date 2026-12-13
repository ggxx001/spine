# 生成物，勿手改；源=工具/界面反射/日志.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""反射日志.txt 的唯一写入口（债 core-log-file-two-writers-no-rotation，2026-12-14）。

改之前两个写者各写各的：
- 反射服务.py:932 `log()` —— 认 `--log-file`（`:47` LOG，main 里可换），append 到 LOG；
- 脊髓统.py 五处 —— `_owner_log`、OWNER-BLOCK、MOTOR-GATE、MOTOR-STOP、`_log_gate_line`，
  全部硬编码 `os.path.join(BASE, "反射日志.txt")`，`SPINE_LOG_FILE` 对它无效。

后果有两个，都能在盘上看见：一是副本服务（跑在 .tmp 里、日志该指到自己的目录）照样往生产
`反射日志.txt` 灌行；二是整个文件只增不减，几万行以后排障翻不动。

这里只做两件事，别的不碰：
1. **路径统一**：`path()` = `SPINE_LOG_FILE` > `HERE/反射日志.txt`。反射服务仍保留自己的 LOG
   变量（`--log-file` 是它 main 里的选择），调用时显式传 `p=LOG`。
2. **写入带轮转**：超过 `MAX_BYTES`（默认 8MB，`SPINE_LOG_MAX_BYTES` 可覆盖）先滚成
   `.1/.2/.3`，留 3 份。滚动失败不影响这一次追加。

不做的：去重。脊髓统 `_log_gate_line` 的「同 key 60 秒一行」是它自己的语义（status 每轮都刷
凭据缺失就会灌满），留在调用方；这里若也去重，两处判据会互相吃掉对方的行。

写失败一律吞掉并返回 False：日志是旁路，不许反过来打死主路径（review-4 m4 的口径）。
"""
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "反射日志.txt"
MAX_BYTES = int(os.environ.get("SPINE_LOG_MAX_BYTES") or (8 * 1024 * 1024))
KEEP = 3


def path():
    """反射日志路径：SPINE_LOG_FILE 优先（副本服务指到 .tmp 就只写自己的）。"""
    return os.environ.get("SPINE_LOG_FILE") or os.path.join(HERE, NAME)


def append(line, p=None, stamp=True):
    """追加一行到日志；超过 MAX_BYTES 先滚一份。返回 True=写成功。

    p 缺省走 `path()`；反射服务传自己的 LOG（它支持 --log-file）。
    """
    target = p or path()
    try:
        if os.path.getsize(target) > MAX_BYTES:
            rotate(target)
    except OSError:
        pass
    try:
        with open(target, "a", encoding="utf-8") as f:
            f.write((time.strftime("%m-%d %H:%M:%S") + "  " if stamp else "") + line + "\n")
        return True
    except Exception:
        return False


def rotate(p=None):
    """把 p 滚成 p.1，p.1→p.2 …，最旧的（p.KEEP）丢弃。返回 True=滚了。"""
    target = p or path()
    ok = False
    for i in range(KEEP - 1, 0, -1):
        src, dst = "%s.%d" % (target, i), "%s.%d" % (target, i + 1)
        if os.path.exists(src):
            try:
                os.replace(src, dst)
                ok = True
            except OSError:
                pass
    try:
        os.replace(target, target + ".1")
        ok = True
    except OSError:
        pass
    return ok
