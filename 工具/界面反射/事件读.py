# -*- coding: utf-8 -*-
"""事件文件的读接口 —— 零依赖叶子（只 json / os / time）。

2026-12-14（债 observability-hud-reimplements-event-schema）：事件流.py 原来只写不读，
HUD 就自己 open/seek/按行切/json 一遍，schema 知识多一处副本；而 HUD 又立过「只用 tkinter +
ctypes，不加依赖」的规矩，直接把 事件流.py import 进去会把动作层依赖拖进 HUD。
所以读那半边落在本文件：不认识任何业务字段（phase/verb/target 归调用方），只管
「按偏移切整行 → json → 跳过坏行」，谁都能用。
"""

import json
import os
import time


def read_new(path, off=0, max_lines=None):
    """从 `off` 增量读到文件尾，返回 (objs, new_off, why)。

    why："" 正常；"shrank" 文件比 off 短（被截断/换任务，调用方应从头再读）；
    "nosize" 文件不在；"noopen" 打不开。objs 只含成功解析的 dict，坏行直接跳（不阻断）。
    末尾没换行时不把 off 推到半行之后——下一轮补完再读，不会把半个 JSON 当坏行吃掉。
    """
    try:
        size = os.path.getsize(path)
    except OSError:
        return ([], off, "nosize")
    if size < off:
        return ([], 0, "shrank")
    if size == off:
        return ([], off, "")
    try:
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read()
            new_off = f.tell()
    except OSError:
        return ([], off, "noopen")
    objs = []
    for raw in data.split(b"\n"):
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            objs.append(obj)
            if max_lines and len(objs) >= max_lines:
                break
    if data and not data.endswith(b"\n"):
        new_off = off + data.rfind(b"\n") + 1 if b"\n" in data else off
    return (objs, new_off, "")


def ts_ms(v):
    """时间戳统一成毫秒浮点：认 int/float 毫秒，也认 "2026-12-14 05:20:33.123" 这类字符串。

    认不出回 None —— 调用方自己决定「没时间戳怎么算」，别在别处再猜一遍格式。
    """
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return time.mktime(time.strptime(s[:26], fmt)) * 1000.0
        except Exception:
            continue
    return None
