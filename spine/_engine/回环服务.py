# 生成物，勿手改；源=工具/界面反射/回环服务.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""回环 HTTP 服务的错误回执外壳 —— 视觉进程(88xx) 与 快读(8814) 共用。

2026-12-14（债 locate-http-service-two）：两个服务原本各写一套 `{"ok": False, ...}`：
视觉进程用 `error` 键（:1480/:1504/:1509），快读用 `err` 键（:125/:129），视觉进程自己
内部还混着用（:1515/:1543 是 `err`）。上层要读两个服务的错误，就得记两套键名；401 那边
快读带 `token_state`、视觉进程不带，同一个「没带 token」在两边形状不同。

这里只统一**外壳**，不动各服务的路由与业务字段：
- `err_body` 同时写 `error` 与 `err`（同值），谁读都行，旧消费者一个都不破；
- `token_state` 只在真有时才写（视觉进程没有这个概念，不硬塞空串）；
- 401 的提示语收成 `NO_TOKEN_MSG`，两边别再各写一句。

不引任何第三方包，也不 import 两个服务里的任何东西——这是叶子模块。
"""

NO_TOKEN_HINT = "需要 X-Spine-Token 或 Authorization: Bearer <token>"


def no_token_msg(token_file):
    """401 的提示语：带上 token 文件位置（两边原本措辞不同，这里合成一句）。"""
    if token_file:
        return "%s（token 在 %s）" % (NO_TOKEN_HINT, token_file)
    return NO_TOKEN_HINT


def err_body(msg, why="", token_state=None, **extra):
    """错误回执外壳。`error` 与 `err` 同值；`why` 为空不写；`token_state` 没有不写。"""
    d = {"ok": False, "error": str(msg), "err": str(msg)}
    if why:
        d["why"] = str(why)
    if token_state:
        d["token_state"] = str(token_state)
    for k, v in extra.items():
        if v is not None:
            d[k] = v
    return d


def ok_body(**extra):
    """正常回执外壳。只保证 `ok: True` 在最前，其余原样。"""
    d = {"ok": True}
    d.update({k: v for k, v in extra.items() if v is not None})
    return d
