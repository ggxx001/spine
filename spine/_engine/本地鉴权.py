# 生成物，勿手改；源=工具/界面反射/本地鉴权.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""本地鉴权.py —— 让本机所有访问 127.0.0.1:8811 的调用自动带上 Authorization: Bearer <token>。

为什么：2026-11-24 起反射服务支持 SPINE_AUTH=on（写接口 401），但本地调用方（脊髓统/手眼/序列/探针/筛图/面板）
有十几处自己拼 urllib Request，逐个改容易漏。这里在 import 时给 urllib.request.Request 打一个薄补丁：
URL 里含 :8811 且没显式给 Authorization 时，自动读 token.txt 补上。

用法：入口脚本最前面一行  import 本地鉴权  # noqa（不需要其它改动）。
不开 on 时也完全无害：服务端 auto 不校验，多一个头而已。
"""
import os
import urllib.parse as _up
import urllib.request as _ur

_DIR = os.path.dirname(os.path.abspath(__file__))
_TOKEN_FILES = (os.path.join(BASE, "token.txt"), os.path.join(BASE, "legacy-token.txt"))


def token(paths=None):
    """现读现取，**不缓存**（fix-4）：服务每次启动换一个随机 token，
    缓存住旧值会让换版窗口后的每个请求都 401（23:32 那轮 1743 条就是这么来的）。
    paths 给定时按给定顺序读（探针测沙箱/副本时用），缺省读生产两份。"""
    for p in (paths if paths else _TOKEN_FILES):
        try:
            with open(p, "r", encoding="utf-8") as f:
                t = f.read().strip()
            if t:
                return t
        except OSError:
            pass
    return ""


def _auth_ports():
    """哪些端口算「本机反射服务」。默认 8811；
    SPINE_AUTH_PORTS=8811,8814 可加（8814 长连接那路不走 urllib，加着备用无害）。"""
    raw = os.environ.get("SPINE_AUTH_PORTS", "")
    out = {8811}
    for s in raw.split(","):
        s = s.strip()
        if s.isdigit():
            out.add(int(s))
    return out


_LOOPBACK_HOSTS = frozenset(("127.0.0.1", "localhost", "::1", "[::1]"))


def _needs(url):
    """只有「本机回环 + 反射服务端口」才配附 token。

    2026-12-14 债（千问审查 S1）：原来这里是 `":8811" in url`——
    `http://evil.example.com/?x=:8811` 这种 URL 也会命中，
    等于把 Bearer token 主动送给任意外部站点（路径/查询串里带 :8811 即可）。
    改成解析 scheme+host+port 逐项判。
    """
    if not isinstance(url, str):
        return False
    try:
        u = _up.urlsplit(url)
    except Exception:
        return False
    if (u.scheme or "").lower() not in ("http", "https"):
        return False
    if (u.hostname or "").lower() not in _LOOPBACK_HOSTS:
        return False
    try:
        port = u.port
    except ValueError:          # 端口非法（如 :99999）→ 不附
        return False
    return port in _auth_ports()


if not getattr(_ur.Request, "_token_patched", False):
    _orig_init = _ur.Request.__init__

    def _init(self, url, data=None, headers=None, *a, **kw):
        h = dict(headers or {})
        if _needs(url) and "Authorization" not in h:
            tk = token()
            if tk:
                h["Authorization"] = "Bearer " + tk
        _orig_init(self, url, data=data, headers=h, *a, **kw)

    _ur.Request.__init__ = _init
    _ur.Request._token_patched = True
