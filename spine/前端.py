# -*- coding: utf-8 -*-
"""spine 升级前端：占住公开端口，把请求转给「当前版本」，并顺手看住后端进程。

为什么要这么一个独立进程（而不是让某个版本自己占公开端口）：

* 升级要换版本，换的瞬间端口不能跟着换 —— 否则调用方看到的是连接拒绝，不是一次升级；
* 它只用标准库、由 ``spine install`` 抄到 ``<root>/front.py`` 落盘，所以**升级换掉某个版本
  的包，前端照样活着**；
* 它不实现任何动词，只转发 —— 与 ``serve.py`` 的网关同一条纪律。

状态只认一个文件 ``<root>/front.json``（升级/回滚只原子改它，不跟前端进程对话）::

    {"schema": 1, "public_port": 18811, "active": "2026.12.5.2",
     "targets": {"2026.12.5.2": {"port": 18812}},
     "updated": "2026-12-07T00:00:00+08:00"}

每 0.3 秒读一次（按 mtime 缓存）：``targets`` 里没起来的后端拉起来，不在 ``targets`` 里的
后端发 ``/shutdown`` 关掉；请求先给 ``active``，它不健康就退到任一在应答的后端 ——
所以「切换那一刻」与「回滚那一刻」都没有空窗。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOP_HEADERS = {
    "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length", "accept-encoding",
}
STATE = "front.json"
TICK = 0.3
MIN_RESPAWN_GAP = 1.5


# ----------------------------------------------------------------- 小工具
def json_call(url: str, method: str = "GET", body: bytes | None = None, timeout: float = 2.0):
    """返回 (status, headers, bytes)；连不上时 status=0（不抛，状态码本身是读数）。"""
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Accept-Encoding", "identity")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.status), r.headers, r.read()
    except urllib.error.HTTPError as e:
        return int(e.code), e.headers, e.read() or b""
    except Exception as e:
        return 0, {}, ("%s: %s" % (e.__class__.__name__, e)).encode("utf-8")


def backend_alive(port: int, timeout: float = 0.6) -> bool:
    if not port:
        return False
    code, _, _ = json_call("http://127.0.0.1:%d/v1/health" % int(port), timeout=timeout)
    return code == 200


def backend_version(port: int, timeout: float = 2.0) -> str:
    code, _, raw = json_call("http://127.0.0.1:%d/v1/health" % int(port), timeout=timeout)
    if code != 200:
        return ""
    try:
        return str(json.loads(raw.decode("utf-8", "replace")).get("version") or "")
    except Exception:
        return ""


def free_port(host: str = "127.0.0.1") -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def port_taken(port: int, host: str = "127.0.0.1") -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        try:
            s.connect((host, int(port)))
            return True
        except Exception:
            return False


def wait_port_free(port: int, timeout: float = 10.0, host: str = "127.0.0.1") -> bool:
    """等端口真的没人应答。「进程退出了」和「端口放开了」是两件事，都要有读数。"""
    if not port:
        return True
    end = time.time() + float(timeout)
    while True:
        if not port_taken(port, host):
            return True
        if time.time() >= end:
            return False
        time.sleep(0.1)


def pid_on_port(port: int) -> int:
    """谁在 LISTEN 这个端口（Windows: netstat -ano）；查不到返回 0。"""
    if os.name != "nt" or not port:
        return 0
    try:
        p = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        return 0
    tail = ":%d" % int(port)
    for line in (p.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
            if parts[1].endswith(tail):
                try:
                    return int(parts[4])
                except Exception:
                    continue
    return 0


def kill_pid(pid: int, tree: bool = True) -> bool:
    """按进程树硬杀（spine serve 底下还挂着一个 spine._inner）。拒绝杀自己和本进程组。"""
    pid = int(pid or 0)
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        if os.name == "nt":
            args = ["taskkill", "/F", "/PID", str(pid)] + (["/T"] if tree else [])
            r = subprocess.run(args, capture_output=True, text=True, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.returncode == 0
        os.kill(pid, 9)
        return True
    except Exception:
        return False


class State:
    """front.json 的按 mtime 缓存读。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._mtime: int | None = None
        self.data: dict = {}

    def get(self) -> dict:
        try:
            m = self.path.stat().st_mtime_ns
        except OSError:
            self.data = {}
            self._mtime = None
            return self.data
        if m != self._mtime:
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                self.data = d if isinstance(d, dict) else {}
            except Exception:
                pass  # 升级正在写（原子写不会读到半个文件），读不到就沿用上一次
            self._mtime = m
        return self.data


# ----------------------------------------------------------------- 看住后端
class Supervisor:
    """按 front.json 的 targets 拉起/关停 `spine serve`，一个版本一个。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.logs = self.root / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self._last_spawn: dict[str, float] = {}
        self._seen: dict[str, int] = {}   # 版本 → 端口：见过就记住，targets 里删掉时按它关
        self._procs: dict[str, subprocess.Popen] = {}

    def _log(self, msg: str) -> None:
        try:
            with open(self.logs / "front.log", "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), msg))
        except Exception:
            pass

    def version_dir(self, ver: str) -> Path:
        return self.root / "versions" / ver

    def spawn(self, ver: str, port: int) -> None:
        vd = self.version_dir(ver)
        if not vd.is_dir():
            self._log("版本目录不存在，跳过拉起：%s" % vd)
            return
        env = dict(os.environ)
        env.update({
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "SPINE_HOME": str(self.root / "home"),
            "SPINE_DIR": str(self.root / "state" / ver),
            "PYTHONPATH": str(vd),
            "SPINE_PREWARM": "0",
            "SPINE_VISION_PREWARM": "0",
            # 不拉 8812 视觉 worker：升级验收只验 HTTP 契约，不碰她机器上的视觉进程
            "SPINE_VISION_MODE": "inproc",
        })
        env.pop("SPINE_GATEWAY_LOG", None)
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = open(self.logs / ("%s.log" % ver), "ab", buffering=0)
        try:
            p = subprocess.Popen(
                [sys.executable, "-m", "spine", "serve", "--port", str(int(port))],
                cwd=str(vd), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                creationflags=flags, close_fds=True,
            )
        except Exception as e:
            self._log("拉起 %s 失败：%s" % (ver, e))
            return
        finally:
            try:
                out.close()
            except Exception:
                pass
        self._procs[ver] = p
        self._log("拉起 %s 端口 %d pid=%s" % (ver, int(port), getattr(p, "pid", "?")))

    def shutdown(self, ver: str, port: int) -> dict:
        """关掉一版后端，返回读数（关没关掉要能事后核对，不能只看「发过 /shutdown」）。

        三级：POST /shutdown → 等进程退出 → 不退就 terminate → 再不行按进程树 kill。
        端口最后还没放开时，按端口找 pid 硬杀一次（只杀确认是 spine 后端的那一个）。
        """
        port = int(port or 0)
        out = {"version": ver, "port": port, "ok": True, "how": "none", "pid": None}
        if not port:
            out["ok"] = False
            out["why"] = "no_port"
            return out
        code, _, _ = json_call("http://127.0.0.1:%d/shutdown" % port, method="POST",
                               body=b"{}", timeout=3)
        out["http"] = code
        p = self._procs.pop(ver, None)
        if p is not None:
            out["pid"] = getattr(p, "pid", None)
            try:
                p.wait(timeout=15)
                out["how"] = "waited"
            except Exception:
                try:
                    p.terminate()
                    p.wait(timeout=5)
                    out["how"] = "terminate"
                except Exception:
                    out["how"] = "kill"
                    kill_pid(getattr(p, "pid", 0))
                    try:
                        p.wait(timeout=5)
                    except Exception:
                        pass
        if not wait_port_free(port, timeout=8.0):
            # 前端重启过 / 不是本进程拉起的：按端口找回 pid，确认是 spine 后端再硬杀
            pid = pid_on_port(port)
            if pid and backend_alive(port, timeout=1.0):
                out["how"] = "kill_by_port"
                out["pid"] = pid
                kill_pid(pid)
        out["port_free"] = wait_port_free(port, timeout=4.0)
        out["ok"] = bool(out["port_free"])
        self._log("关停 %s 端口 %d（%s，port_free=%s，pid=%s）"
                  % (ver, port, out["how"], out["port_free"], out["pid"]))
        return out

    def _recorded(self) -> dict[str, int]:
        """本进程真实记着的后端：`_seen`（见过的版本 → 端口）∪ `_procs`（拉起的进程）。

        C1（2026-12-07 复审）：只认 Supervisor 自己持有的状态，不读外部对象、不碰未定义
        属性。`ensure()` 对每个 target 都会先写 `_seen`，所以「前端重启后接着看住一个已经
        在跑的后端」也覆盖得到；升级时先加后删的那一版同样还在 `_seen`/`_procs` 里。
        """
        want: dict[str, int] = {}
        for ver, port in list(self._seen.items()):
            want[str(ver)] = int(port or 0)
        for ver in list(self._procs):
            want.setdefault(str(ver), 0)
        return want

    def stop_all(self) -> dict:
        """关掉**所有**见过的后端 —— 不只是 front.json 里现在还在的 targets。

        C1（2026-12-07 复审）：升级时 targets 先加后删，被删掉的那一版仍是本进程拉起的；
        `/shutdown` 之后 tick 不再发生，`ensure()` 里「移出 targets 就关掉」永远等不到，
        孤儿进程会一直占着 logs/<ver>.log —— 下一次测试连 basetemp 都清不掉。
        所以退出时按 `_seen ∪ _procs` 关（Supervisor 自己记着的那份），并逐个确认端口放开。
        """
        want = self._recorded()
        done = []
        for ver, port in want.items():
            if not port:
                # 只知道进程、不知道端口：按进程树硬杀，不留半份
                p = self._procs.get(ver)
                pid = int(getattr(p, "pid", 0) or 0)
                try:
                    exited = p is not None and p.poll() is not None
                except Exception:
                    exited = False
                killed = True if exited else (kill_pid(pid) if pid else False)
                done.append({"version": ver, "port": 0,
                             "ok": bool(killed), "how": "already_exited" if exited else "kill_by_handle",
                             "pid": pid})
                continue
            try:
                done.append(self.shutdown(ver, port))
            except Exception as e:
                done.append({"version": ver, "port": port, "ok": False,
                             "why": "%s: %s" % (e.__class__.__name__, str(e)[:200])})
        self._seen.clear()
        self._procs.clear()
        self._last_spawn.clear()
        left = [d for d in done if not d.get("ok")]
        return {"ok": not left, "stopped": done, "leftover": left,
                "recorded": sorted(want)}

    def _force_stop_recorded(self) -> list[dict]:
        """兜底：不再走 /shutdown 协议，按记录到的端口/进程句柄硬杀，逐个给读数。"""
        out: list[dict] = []
        for ver, port in self._recorded().items():
            p = self._procs.get(ver)
            pid = pid_on_port(port) if port else 0
            if not pid and p is not None:
                pid = int(getattr(p, "pid", 0) or 0)
            try:
                exited = p is not None and p.poll() is not None
            except Exception:
                exited = False
            try:
                killed = True if exited else (kill_pid(pid) if pid else False)
            except Exception:
                killed = False
            free = wait_port_free(port, timeout=3.0) if port else True
            out.append({"version": ver, "port": port, "pid": pid,
                        "killed": bool(killed), "port_free": bool(free)})
        self._seen.clear()
        self._procs.clear()
        self._last_spawn.clear()
        return out

    def ensure(self, state: dict) -> None:
        targets = {str(v): int((t or {}).get("port") or 0) for v, t in (state.get("targets") or {}).items()}
        # 1) 见过的版本不在 targets 里了（或换了端口）→ 关掉
        for ver, port in list(self._seen.items()):
            want = targets.get(ver, 0)
            if not want:
                self.shutdown(ver, port)
                self._seen.pop(ver, None)
                continue
            if want != port:
                self.shutdown(ver, port)
                self._seen[ver] = want
                self._last_spawn[ver] = 0.0
        # 2) targets 里没起来的 → 拉起（限速，免得进程崩了把 CPU 打满）
        for ver, port in targets.items():
            if not port:
                continue
            self._seen[ver] = port
            if backend_alive(port):
                continue
            now = time.time()
            if now - self._last_spawn.get(ver, 0.0) < MIN_RESPAWN_GAP:
                continue
            self._last_spawn[ver] = now
            self.spawn(ver, port)


# ----------------------------------------------------------------- 转发
class Front:
    def __init__(self, root: Path, host: str = "127.0.0.1", port: int = 0):
        self.root = Path(root)
        self.host = host
        self.state = State(self.root / STATE)
        self.port = int(port or int(self.state.get().get("public_port") or 0) or 18811)
        self.stopping = threading.Event()
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.sup = Supervisor(self.root)

    # 选后端：active 优先，不健康就退到任一在应答的
    def pick(self) -> tuple[str, int]:
        st = self.state.get()
        targets = st.get("targets") or {}
        active = str(st.get("active") or "")
        order = []
        if active and active in targets:
            order.append(active)
        order += [v for v in targets if v != active]
        for ver in order:
            port = int((targets.get(ver) or {}).get("port") or 0)
            if port and backend_alive(port):
                return ver, port
        return "", 0

    def handler(self):
        front = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "spine-front/1"

            def log_message(self, fmt, *args):
                if os.environ.get("SPINE_FRONT_LOG"):
                    sys.stderr.write("[front] " + (fmt % args) + "\n")

            def do_GET(self):
                front.handle(self)

            do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_GET

            def read_body(self) -> bytes:
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except Exception:
                    n = 0
                return self.rfile.read(n) if n > 0 else b""

            def send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
                     extra: dict | None = None) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Spine-Front", "1")
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

        return H

    def handle(self, h: BaseHTTPRequestHandler) -> None:
        try:
            self.route(h)
        except Exception as e:
            try:
                out = json.dumps({"ok": False, "why": "front_error",
                                  "detail": "%s: %s" % (e.__class__.__name__, str(e)[:300])},
                                 ensure_ascii=False).encode("utf-8")
                h.send(500, out, extra={"X-Spine-Front-Error": "1"})
            except Exception:
                pass

    def route(self, h: BaseHTTPRequestHandler) -> None:
        path = h.path.split("?", 1)[0]
        body = h.read_body()
        if path == "/_front" and h.command in ("GET", "HEAD"):
            st = self.state.get()
            out = json.dumps({"front": 1, "root": str(self.root), "port": self.port,
                              "active": str(st.get("active") or ""),
                              "targets": sorted(st.get("targets") or {}),
                              "pid": os.getpid()}, ensure_ascii=False).encode("utf-8")
            h.send(200, out)
            return
        if path == "/shutdown" and h.command == "POST":
            out = json.dumps({"ok": True, "stopping": True, "port": self.port}, ensure_ascii=False).encode("utf-8")
            h.send(200, out)
            self.stopping.set()
            return

        st = self.state.get()
        targets = st.get("targets") or {}
        active = str(st.get("active") or "")
        tried: list[str] = []
        order = ([active] if active in targets else []) + [v for v in targets if v != active]
        last_detail = "no_target"
        for ver in order:
            port = int((targets.get(ver) or {}).get("port") or 0)
            if not port or ver in tried:
                continue
            tried.append(ver)
            url = "http://127.0.0.1:%d%s" % (port, h.path)
            req = urllib.request.Request(url, data=body if h.command not in ("GET", "HEAD") else None,
                                         method=h.command)
            for k, v in h.headers.items():
                if k.lower() in HOP_HEADERS:
                    continue
                req.add_header(k, v)
            req.add_header("Accept-Encoding", "identity")
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    code, raw = int(r.status), r.read()
                    ctype = r.headers.get("Content-Type") or "application/json; charset=utf-8"
            except urllib.error.HTTPError as e:
                code, raw = int(e.code), (e.read() or b"")
                ctype = e.headers.get("Content-Type") or "application/json; charset=utf-8"
            except Exception as e:
                last_detail = "%s: %s" % (e.__class__.__name__, str(e)[:200])
                continue
            h.send(code, raw, ctype=ctype, extra={"X-Spine-Version": ver, "X-Spine-Backend": str(port)})
            return

        out = json.dumps({"ok": False, "why": "no_backend_alive", "detail": last_detail,
                          "active": active, "targets": sorted(targets)}, ensure_ascii=False).encode("utf-8")
        h.send(502, out, extra={"X-Spine-Front-Down": "1"})

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        class _Srv(ThreadingHTTPServer):
            allow_reuse_address = False
            daemon_threads = True

        self.server = _Srv((self.host, self.port), self.handler())
        self.server.daemon_threads = True
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2},
                                       name="spine-front", daemon=True)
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

    def close_backends(self) -> dict:
        """关停本前端拉起的全部后端（含已从 targets 里删掉的），返回可核对回执。

        C1（2026-12-07 复审）：原来只遍历 front.json 当前 targets；升级过程中被移出
        targets 的那一版就没人关了 —— 连续跑测试会留下孤儿 `spine serve`，锁住
        logs/<ver>.log，下一次跑直接 PermissionError。

        异常不许被吞成「看起来执行过」：进 front.log，回执 `ok:false` 且带 `detail`，
        同时按 `_seen`/`_procs` 硬杀一遍，尽力不把后端留在机器上。
        """
        try:
            return self.sup.stop_all()
        except Exception as e:
            detail = "%s: %s" % (e.__class__.__name__, str(e)[:300])
            self.sup._log("关停后端异常，改按记录硬杀：%s" % detail)
            rescue = self.sup._force_stop_recorded()
            left = [r for r in rescue if not (r.get("killed") or r.get("port_free"))]
            return {"ok": False, "why": "stop_all_failed", "detail": detail,
                    "rescue": rescue, "leftover": left}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = ""
    port = 0
    host = "127.0.0.1"
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--root", "-r") and i + 1 < len(args):
            root = args[i + 1]; i += 2; continue
        if a in ("--port", "-p") and i + 1 < len(args):
            port = int(args[i + 1]); i += 2; continue
        if a == "--host" and i + 1 < len(args):
            host = args[i + 1]; i += 2; continue
        if a in ("--help", "-h"):
            sys.stdout.write(__doc__ or "")
            return 0
        sys.stderr.write("[spine front] 不认识的参数：%s\n" % a)
        return 2

    if not root:
        sys.stderr.write("[spine front] 缺 --root\n")
        return 2
    rt = Path(root)
    st = State(rt / STATE)
    if not port:
        port = int(st.get().get("public_port") or 0)
    if not port:
        sys.stderr.write("[spine front] 缺 --port，且 front.json 里没有 public_port\n")
        return 2
    if port_taken(port, host):
        sys.stderr.write("[spine front] %d 上已经有服务在应答（前端已在跑？）\n" % port)
        return 2

    front = Front(rt, host=host, port=port)
    try:
        front.start()
    except Exception as e:
        print(json.dumps({"ok": False, "why": "bind_failed", "port": port,
                          "detail": "%s: %s" % (e.__class__.__name__, str(e)[:300])}, ensure_ascii=False),
              flush=True)
        return 1

    print(json.dumps({"ok": True, "front": "http://%s:%d" % (host, front.port), "pid": os.getpid(),
                      "root": str(rt), "state": str(rt / STATE)}, ensure_ascii=False), flush=True)

    backends: dict = {}
    try:
        while not front.stopping.is_set():
            try:
                front.sup.ensure(front.state.get())
            except Exception as e:
                front.sup._log("看住后端出错：%s" % e)
            time.sleep(TICK)
    except KeyboardInterrupt:
        pass
    finally:
        front.stop()
        backends = front.close_backends()

    print(json.dumps({"ok": True, "stopped": True, "port_free": not port_taken(front.port, host),
                      "backends": backends}, ensure_ascii=False), flush=True)
    return 0 if backends.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
