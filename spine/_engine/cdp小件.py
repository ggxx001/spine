# 生成物，勿手改；源=工具/界面反射/cdp小件.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""CDP 的两个小件：调试端口表 + 「等到 id 匹配那一帧」。

为什么单独一个叶子（2026-12-14，债 locate-cdp-client-duplicate）：
端口表原先两份（`区块.CDP_PORTS` 元组、`目标.WEB_DEFAULT_PORTS` 逗号串，同值不同写法），
`socket recv` 的等待逻辑也两份（`区块.shot` 老老实实循环到 `id==1`，`快读.cdp_cmd` 只 recv 一次
——多帧事件时它会拿到事件帧，调用方看到的是「没有 result」，静默变 None）。

这里**只放这两个真共用的东西**，不放客户端本身：`区块.ev/shot` 是「一次性、极简」，
`快读.cdp_cmd` 是「任意 method/params、给点击和求值共用」，两者的参数面与超时策略不同，
合并成一个大客户端会让 区块（轻量）背上 快读 的重依赖。口径写在各家 docstring 里。

零依赖：只用标准库 json；`recv_id` 只碰传进来的 ws 对象，不 import websocket。
"""
import json

#: Chrome/Edge 的候选调试端口。顺序＝优先级（第一个连上的就用）。
PORTS = (9223, 9222, 9333, 9300, 9230, 9229)

#: 覆盖端口表的环境变量名（目标.py 与 区块.py 都认它）。
ENV = "SPINE_CDP_PORTS"

#: 上面那张表的逗号串形式（给「只吃字符串」的老调用方与环境变量默认值）。
DEFAULT_ENV = ",".join(str(p) for p in PORTS)


def parse(raw):
    """逗号串 → 端口元组。空/全非法 → 回默认表（别让一个坏 env 把整条链弄死）。"""
    out = []
    for part in str(raw or "").replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            p = int(part)
        except Exception:
            continue
        if 1 <= p <= 65535:
            out.append(p)
    return tuple(out) or PORTS


def recv_id(ws, want=1, max_frames=50):
    """读到 `id == want` 那一帧为止，返回它（dict）；读不到/超帧数回 None。

    只在「一次请求一帧结果」的用法下成立（Runtime.evaluate / Page.captureScreenshot 都是）：
    CDP 会先推事件帧（`method` 有值、`id` 没有），一次 recv 就返回会让调用方拿到空 result。
    """
    for _ in range(max(1, int(max_frames))):
        m = json.loads(ws.recv())
        if m.get("id") == want:
            return m
    return None
