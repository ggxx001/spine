"""`spine serve` —— 内环引擎 + 外层网关。

形状（刻意不合并成一个进程）：

    ┌──────────── 网关进程（本模块，前台）────────────┐
    │  /v1/*   剥掉前缀转发给内环                      │
    │  /health 旧路径，仍可用，但标 Deprecation        │
    └───────────────┬──────────────────────────────────┘
                    │ HTTP 127.0.0.1:<随机端口>
    ┌───────────────┴──────── 内环（子进程）──────────┐
    │ 引擎自己的 反射服务.py（--port、JSONLINE、无预热）│
    └──────────────────────────────────────────────────┘

三条硬约束：
1. 绝不占 8811（她那台机器上 8811 是生产线；这里直接拒绝加提示）。
2. 关停干净：POST /shutdown → 内环走引擎自带的排空路径 → 网关等它退出再退自己；
   父进程被硬杀时，内环用看门狗发现父进程没了也自行退出，不留孤儿。
3. 网关只做转发，不重新实现任何动词。
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, ensure_home, spine_home

HOP_HEADERS = {
    "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length", "accept-encoding",
}


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def port_taken(port: int, host: str = "127.0.0.1") -> bool:
    """这个端口上是不是已经有服务在应答（含别的进程）。

    Windows 上 SO_REUSEADDR 允许「绑定一个已被占用的端口」成功但收不到连接——实测
    8800 上她的 room_server 在听，网关照样 bind 成功，请求却全被对面接走。所以绑之前
    必须先连一次；真占了就换端口，不跟别人的服务抢监听。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        try:
            s.connect((host, int(port)))
            return True
        except Exception:
            return False


def http_json(url: str, method: str = "GET", body: bytes | None = None, timeout: float = 5.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Accept-Encoding", "identity")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.status), r.read()
    except urllib.error.HTTPError as e:
        return int(e.code), e.read() or b""
    except Exception as e:
        return 0, ("%s: %s" % (e.__class__.__name__, e)).encode("utf-8")


class InnerRing:
    """引擎反射服务的子进程壳。"""

    def __init__(self, port: int = 0, jsonline_port: int = 0, verbose: bool = False):
        self.port = int(port or free_port())
        self.jsonline_port = int(jsonline_port or free_port())
        self.proc: subprocess.Popen | None = None
        self.verbose = verbose

    # ---------------------------------------------------------------- 起
    def start(self, timeout: float = 40.0) -> dict:
        pkg_parent = str(Path(__file__).resolve().parent.parent)
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env["PYTHONPATH"] = pkg_parent + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["REFLEX_PORT"] = str(self.port)
        env["SPINE_JSONLINE_PORT"] = str(self.jsonline_port)
        env["SPINE_HOME"] = str(spine_home())
        env.setdefault("SPINE_DIR", str(spine_home()))
        # 内环只做 HTTP：关掉 UIA 预热与视觉预热（视觉预热会拉一个 DETACHED 子进程占 8812）
        env["SPINE_PREWARM"] = env.get("SPINE_PREWARM", "0")
        env["SPINE_VISION_PREWARM"] = "0"
        env["SPINE_PARENT_PID"] = str(os.getpid())
        creation = 0
        if os.name == "nt":
            creation = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "spine._inner"],
            env=env,
            cwd=pkg_parent,
            stdout=subprocess.DEVNULL if not self.verbose else None,
            stderr=subprocess.DEVNULL if not self.verbose else None,
            creationflags=creation,
        )
        deadline = time.time() + timeout
        last = ""
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("内环提前退出（code=%s）" % self.proc.returncode)
            code, body = http_json("http://127.0.0.1:%d/health" % self.port, timeout=1.5)
            if code == 200:
                try:
                    return json.loads(body.decode("utf-8", "replace"))
                except Exception:
                    return {"raw": body.decode("utf-8", "replace")[:400]}
            last = "%s %s" % (code, body[:200])
            time.sleep(0.25)
        raise RuntimeError("内环 %d 秒内没起来（最后：%s）" % (int(timeout), last))

    # ---------------------------------------------------------------- 停
    def stop(self, timeout: float = 15.0) -> dict:
        p = self.proc
        if p is None:
            return {"stopped": True, "how": "noop"}
        how = "already-exited"
        if p.poll() is None:
            code, _ = http_json("http://127.0.0.1:%d/shutdown" % self.port, method="POST", body=b"{}", timeout=3)
            how = "http_shutdown(%s)" % code
            deadline = time.time() + timeout
            while time.time() < deadline and p.poll() is None:
                time.sleep(0.1)
            if p.poll() is None:
                how += "+terminate"
                try:
                    p.terminate()
                except Exception:
                    pass
                try:
                    p.wait(timeout=5)
                except Exception:
                    how += "+kill"
                    try:
                        p.kill()
                    except Exception:
                        pass
        else:
            how = "already-exited(code=%s)" % p.returncode
        self.proc = None
        return {"stopped": True, "how": how, "port_free": port_free(self.port)}


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        try:
            s.connect((host, int(port)))
            return False
        except Exception:
            return True


def _parent_alive(pid: int) -> bool:
    """父进程还在不在（网关被起它的控制台/脚本丢下时自己退，不留孤儿）。"""
    if not pid:
        return True
    try:
        import psutil
    except Exception:
        return True  # 没 psutil 就不判，交给安装目录自检兜底
    try:
        if not psutil.pid_exists(pid):
            return False
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:
        return False


def _install_gone(paths: list[Path]) -> str:
    """自己这份安装是否已经不在盘上了（pip uninstall / 覆盖安装会删包目录、改名正被占用的
    入口 exe）。正在跑的进程内存里还有代码，但盘上没了——再留着就是「卸载后还活着的进程」。"""
    for p in paths:
        try:
            if not p.exists():
                return str(p)
        except Exception:
            return str(p)
    return ""


class Gateway:
    """外层网关：/v1/* 转发（剥前缀）+ 旧 /health（标 deprecated）。"""

    def __init__(self, inner_port: int, host: str = "127.0.0.1", port: int = 0, timeout: float = 60.0):
        self.inner_port = int(inner_port)
        self.host = host
        self.port = int(port or free_port(host))
        self.timeout = timeout
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.stopping = threading.Event()

    def handler_class(self):
        gw = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "spine-gateway/" + __version__

            def log_message(self, fmt, *args):  # 静音：网关不往她的控制台刷访问日志
                if os.environ.get("SPINE_GATEWAY_LOG"):
                    sys.stderr.write("[gateway] " + (fmt % args) + "\n")

            # 所有方法一律转发（引擎自己会对不认识的方法回 501，正好证明路径通了）
            def do_GET(self):
                gw._handle(self)

            do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_GET

            def _read_body(self) -> bytes:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    n = 0
                return self.rfile.read(n) if n > 0 else b""

            def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Spine-Gateway", "1")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

        return H

    # ------------------------------------------------------------------ 路由
    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        try:
            self._route(h)
        except Exception as e:  # 网关自己的 bug 不许变成「连接被重置」这种哑巴现象
            try:
                out = json.dumps({"ok": False, "why": "gateway_error",
                                  "detail": "%s: %s" % (e.__class__.__name__, str(e)[:300])},
                                 ensure_ascii=False).encode("utf-8")
                h._send(500, out, extra={"X-Spine-Gateway-Error": "1"})
            except Exception:
                pass

    def _route(self, h: BaseHTTPRequestHandler) -> None:
        path = h.path.split("?", 1)[0]
        query = ("?" + h.path.split("?", 1)[1]) if "?" in h.path else ""
        body = h._read_body()

        if path == "/shutdown" and h.command == "POST":
            out = json.dumps({"ok": True, "stopping": True, "port": self.port}, ensure_ascii=False).encode("utf-8")
            h._send(200, out)
            self.stopping.set()
            return

        legacy = path in ("/health", "/healthz", "/")
        if not legacy and not (path == "/v1" or path.startswith("/v1/")):
            out = json.dumps({
                "ok": False, "why": "not_found", "path": path,
                "hint": "所有引擎路由都挂在 /v1 下（例：/v1/health、/v1/do）；旧的 /health 仍可用但已标 Deprecation",
            }, ensure_ascii=False).encode("utf-8")
            h._send(404, out)
            return

        target = path if legacy else (path[3:] or "/")
        url = "http://127.0.0.1:%d%s%s" % (self.inner_port, target, query)

        req = urllib.request.Request(url, data=body if h.command not in ("GET", "HEAD") else None, method=h.command)
        for k, v in h.headers.items():
            if k.lower() in HOP_HEADERS:
                continue
            req.add_header(k, v)
        req.add_header("Accept-Encoding", "identity")

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                code, raw, ctype = int(r.status), r.read(), r.headers.get("Content-Type", "application/json; charset=utf-8")
        except urllib.error.HTTPError as e:
            code, raw, ctype = int(e.code), (e.read() or b""), (e.headers.get("Content-Type") or "application/json; charset=utf-8")
        except Exception as e:
            out = json.dumps({"ok": False, "why": "inner_unreachable", "detail": "%s: %s" % (e.__class__.__name__, str(e)[:200]),
                              "inner": "http://127.0.0.1:%d" % self.inner_port}, ensure_ascii=False).encode("utf-8")
            h._send(502, out, extra={"X-Spine-Inner": "down"})
            return

        extra = {}
        if legacy:
            # 旧路径留着可用，但每一条回执都自己说自己过时了。
            # 头一律 ASCII：HTTP 头按 latin-1 编码，中文会直接抛异常把连接掐断。
            extra["Deprecation"] = "true"
            extra["Link"] = '</v1%s>; rel="successor-version"' % target
            extra["Warning"] = '299 - "legacy path %s is deprecated; use /v1%s"' % (path, target)
            if "json" in (ctype or ""):
                try:
                    d = json.loads(raw.decode("utf-8", "replace"))
                    if isinstance(d, dict):
                        d.setdefault("deprecated", True)
                        d.setdefault("deprecated_path", path)
                        d.setdefault("use", "/v1" + target)
                        raw = json.dumps(d, ensure_ascii=False).encode("utf-8")
                        ctype = "application/json; charset=utf-8"
                except Exception:
                    pass
            else:
                extra["Deprecation"] = "true"
        h._send(code, raw, ctype=ctype or "application/json; charset=utf-8", extra=extra)

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> None:
        # 不用 allow_reuse_address：宁可 bind 失败，也不要「绑上了却收不到连接」
        class _Srv(ThreadingHTTPServer):
            allow_reuse_address = False
            daemon_threads = True

        self.server = _Srv((self.host, self.port), self.handler_class())
        self.server.daemon_threads = True
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2},
                                       name="spine-gateway", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
            except Exception:
                pass
            try:
                self.server.server_close()
            except Exception:
                pass
            self.server = None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    port = 0          # 0 = 自己挑一个空闲口（不跟本机别的服务抢）
    inner_port = 0
    host = "127.0.0.1"
    verbose = False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--port", "-p") and i + 1 < len(args):
            port = int(args[i + 1]); i += 2; continue
        if a == "--inner-port" and i + 1 < len(args):
            inner_port = int(args[i + 1]); i += 2; continue
        if a == "--host" and i + 1 < len(args):
            host = args[i + 1]; i += 2; continue
        if a in ("--verbose", "-v"):
            verbose = True; i += 1; continue
        if a in ("--help", "-h"):
            print(__doc__)
            return 0
        sys.stderr.write("[spine serve] 不认识的参数：%s\n" % a)
        return 2

    if port == 8811 or inner_port == 8811:
        sys.stderr.write("[spine serve] 8811 是生产反射服务的口，网关不占它；换个 --port（例：8800）\n")
        return 2
    if port and port_taken(port, host):
        sys.stderr.write("[spine serve] %d 上已经有服务在应答，不跟它抢；换 --port 或省略 --port（自动挑空闲口）\n" % port)
        return 2

    ensure_home()
    inner = InnerRing(port=inner_port, jsonline_port=0, verbose=verbose)
    gw = Gateway(inner.port, host=host, port=port)
    stop_lock = threading.Event()

    def _on_signal(signum, _frame):
        sys.stderr.write("[spine serve] 收到信号 %s，准备关停\n" % signum)
        stop_lock.set()
        gw.stopping.set()

    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        s = getattr(signal, sig, None)
        if s is not None:
            try:
                signal.signal(s, _on_signal)
            except Exception:
                pass

    atexit.register(lambda: gw.stop())

    info = {}
    try:
        health = inner.start()
        gw.start()
        info = {
            "ok": True,
            "version": __version__,
            "engine_version": health.get("version"),
            "gateway": "http://%s:%d" % (host, gw.port),
            "inner": "http://127.0.0.1:%d" % inner.port,
            "endpoints": {
                "v1_health": "http://%s:%d/v1/health" % (host, gw.port),
                "legacy_health": "http://%s:%d/health" % (host, gw.port),
                "v1_do": "http://%s:%d/v1/do" % (host, gw.port),
                "shutdown": "POST http://%s:%d/shutdown" % (host, gw.port),
            },
            "note": "内环是子进程；网关退出时会先叫它排空。旧 /health 带 Deprecation 头与 deprecated:true。",
            "data_home": str(spine_home()),
        }
        print(json.dumps(info, ensure_ascii=False), flush=True)
        # 自检（2026-12-06）：pip uninstall 会删掉包目录、把正被占用的入口 exe 改名到
        # 当前目录；起它的控制台也可能先没了。两种情形都自己退，不留残留进程。
        watch = [Path(__file__)]
        argv0 = sys.argv[0] if sys.argv else ""
        if argv0.lower().endswith(".exe"):
            exe = Path(argv0)
            if exe.exists():
                watch.append(exe)
        parent_pid = os.getppid() if hasattr(os, "getppid") else 0
        last_alive = time.monotonic()
        while not stop_lock.is_set() and not gw.stopping.is_set():
            time.sleep(0.15)
            if inner.proc is not None and inner.proc.poll() is not None:
                sys.stderr.write("[spine serve] 内环自己退了（code=%s），网关跟着退\n" % inner.proc.returncode)
                break
            if time.monotonic() - last_alive >= 2.0:
                last_alive = time.monotonic()
                gone = _install_gone(watch)
                if gone:
                    sys.stderr.write("[spine serve] 自己这份安装已经不在了（%s，多半是 pip uninstall/覆盖安装），网关自行退出\n" % gone)
                    stop_lock.set()
                    gw.stopping.set()
                    break
                if parent_pid and not _parent_alive(parent_pid):
                    sys.stderr.write("[spine serve] 起它的进程（pid=%d）没了，网关自行退出\n" % parent_pid)
                    stop_lock.set()
                    gw.stopping.set()
                    break
    except KeyboardInterrupt:
        pass
    except Exception as e:
        sys.stderr.write("[spine serve] 起不来：%s: %s\n" % (e.__class__.__name__, str(e)[:300]))
        try:
            stop = inner.stop()
        except Exception:
            stop = {"stopped": False}
        gw.stop()
        print(json.dumps({"ok": False, "why": str(e)[:300], "inner_stop": stop}, ensure_ascii=False), flush=True)
        return 1
    finally:
        gw.stop()
        stop = inner.stop()

    print(json.dumps({"ok": True, "stopped": True, "inner_stop": stop,
                      "gateway_port_free": port_free(gw.port)}, ensure_ascii=False), flush=True)
    return 0
