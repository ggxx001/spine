# -*- coding: utf-8 -*-
"""测试用的公共夹具：一律跑**已安装**的 spine（复审 critical-4）。

规矩（本仓的测试只锁不变量）：
- 锁「同一件事在两处读数必须一致」（版本、路由、清单、泄漏）。
- 不锁具体文案、不锁坐标、不锁耗时 —— 那些一变就假红，红了也没人看。
- 安装态是验收形态：不注入 PYTHONPATH、cwd 不指源码树；源码树只用来读 MANIFEST/VERSION。
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "spine"
ENGINE = PKG / "_engine"

# 数据目录用「每次跑新建一个」而不是固定名字：固定名一旦被别的进程建成只读/带特殊 ACL
# （实测 WinError 5 拒绝访问、mkdir 静默失败），整轮测试都会看到 version="0" 的假红。
# 位置放在包目录**外面**（工作区 .tmp/），否则引擎写进去的日志会被泄漏扫描当成包内容。
_WS = ROOT.parents[1] if len(ROOT.parents) > 1 else ROOT.parent
(_WS / ".tmp").mkdir(parents=True, exist_ok=True)
TEST_HOME = Path(tempfile.mkdtemp(prefix="spine-tests-home-", dir=str(_WS / ".tmp")))
# CLI 的工作目录：空临时目录。放在源码树里跑 = `-m spine` 先命中仓库目录，
# 测的就不是装好的那个包了（复审 critical-4 的原洞）。
RUN_CWD = Path(tempfile.mkdtemp(prefix="spine-tests-cwd-", dir=str(_WS / ".tmp")))


def installed_origin():
    """已安装 spine 的包路径（None＝没装）。安装态验收拿它排除「跑的是源码树」。

    2026-12-07 复审 C1：必须**在进程外、以中立 cwd** 问一句 `import spine` 落在哪，
    否则测试进程自己 `sys.path.insert(0, ROOT)` 之后看到的永远是源码树，等于自证。
    """
    code = "import importlib.util as u; s = u.find_spec('spine'); print(s.origin if s else '')"
    e = dict(os.environ)
    e.pop("PYTHONPATH", None)
    e.setdefault("PYTHONIOENCODING", "utf-8")
    p = subprocess.run([sys.executable, "-c", code], cwd=str(RUN_CWD), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60, env=e)
    lines = [ln.strip() for ln in (p.stdout or "").splitlines() if ln.strip()]
    return lines[-1] if lines else None


def spine_cmd(*args: str) -> list[str]:
    exe = shutil.which("spine")
    if exe:
        return [exe, *args]
    return [sys.executable, "-m", "spine", *args]


def run_spine(*args: str, timeout: float = 120.0, env: dict | None = None) -> subprocess.CompletedProcess:
    e = dict(os.environ)
    e.setdefault("PYTHONIOENCODING", "utf-8")
    e.setdefault("SPINE_HOME", str(TEST_HOME))
    e["SPINE_PREWARM"] = "0"
    e["SPINE_VISION_PREWARM"] = "0"
    e.pop("PYTHONPATH", None)          # 安装态：不靠源码树进 sys.path
    if env:
        e.update(env)
    return subprocess.run(spine_cmd(*args), cwd=str(RUN_CWD), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=e)


def http(url: str, method: str = "GET", body: dict | None = None, timeout: float = 40.0):
    """返回 (status, headers(dict 小写), body 文本)。404/500 不抛 —— 状态码本身是读数。"""
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read().decode("utf-8", "replace")


class Serve:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.gateway = ""
        self.inner = ""
        self.startup: dict = {}

    def start(self, wait: float = 60.0) -> "Serve":
        env = dict(os.environ)
        env.update({
            "PYTHONIOENCODING": "utf-8",
            "SPINE_HOME": str(TEST_HOME),
        })
        env.pop("PYTHONPATH", None)     # 安装态：不靠源码树进 sys.path
        self.proc = subprocess.Popen(spine_cmd("serve", "--port", "0", "--inner-port", "0"),
                                     cwd=str(RUN_CWD), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, encoding="utf-8", errors="replace", env=env)
        q: queue.Queue = queue.Queue()

        def reader() -> None:
            for line in self.proc.stdout:  # type: ignore[union-attr]
                q.put(line)

        threading.Thread(target=reader, daemon=True).start()
        line = q.get(timeout=wait)
        got = json.loads(line)
        self.startup = got
        self.gateway = got["gateway"]
        self.inner = got["inner"]
        deadline = wait
        while deadline > 0:
            st, _, _ = http(self.gateway + "/v1/health", timeout=5)
            if st == 200:
                return self
            deadline -= 0.5
        raise RuntimeError("网关没起来：%r" % (line,))

    def stop(self) -> int:
        if not self.proc:
            return -1
        try:
            http(self.gateway + "/shutdown", method="POST", body={}, timeout=10)
        except Exception:
            pass
        try:
            return self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            return self.proc.wait(timeout=10)


def manifest() -> dict:
    return json.loads((ROOT / "MANIFEST.json").read_text(encoding="utf-8"))


def version() -> str:
    return (PKG / "VERSION").read_text(encoding="utf-8").strip()


def installed_schema() -> dict:
    """装好的那份 _engine/脊髓-回执schema-v1.json —— 回执契约的唯一权威来源。"""
    origin = installed_origin()
    assert origin, "spine 没装"
    p = Path(origin).parent / "_engine" / "脊髓-回执schema-v1.json"
    return json.loads(p.read_text(encoding="utf-8"))


def do_ops(gateway: str, ops: list, timeout: float = 40.0):
    """POST /v1/do 跑一串 op，等任务结束，返回 (rc, 顶层回执 JSON 文本)。"""
    import time
    st, _, body = http(gateway + "/v1/do", method="POST", body={"owner": "tests", "ops": ops})
    assert st == 200, (st, body[:300])
    tid = json.loads(body)["task_id"]
    end = time.time() + timeout
    while time.time() < end:
        st, _, body = http(gateway + "/v1/task/" + tid)
        if st == 200:
            got = json.loads(body)
            if got.get("status") not in ("queued", "running"):
                return int(got.get("rc", -1)), json.dumps(got.get("result") or {}, ensure_ascii=False)
        time.sleep(0.3)
    raise RuntimeError("任务 %s 超时没结束" % tid)


# ---------------------------------------------------------------- 进程卫生（C1）
# 复审 C1（2026-12-07）：升级测试会在临时根里拉起 `spine serve`（前端还会再拉一个
# `spine._inner`）。进程一旦活过测试进程，logs/<ver>.log 一直被占着，下一次跑清理
# basetemp 就 PermissionError。这里记「本次测试起过哪些根」，收尾按**端口**把它们关掉 ——
# 只认这些根，8811/8812 和任何非本测试进程一律不碰。
_PROTECTED_PORTS = (8811, 8812)
_MY_ROOTS: list[Path] = []
_ROOT_PORTS: dict[str, set[int]] = {}


def _ports_in(root: Path) -> set[int]:
    """一个根里出现过（或出现过）的后端端口：front.json 的 targets + front.log 的「端口 N」。"""
    ports: set[int] = set()
    try:
        st = json.loads((Path(root) / "front.json").read_text(encoding="utf-8"))
        for t in (st.get("targets") or {}).values():
            p = int((t or {}).get("port") or 0)
            if p:
                ports.add(p)
        pp = int(st.get("public_port") or 0)
        if pp:
            ports.add(pp)
    except Exception:
        pass
    try:
        log = (Path(root) / "logs" / "front.log").read_text(encoding="utf-8", errors="replace")
        for line in log.splitlines():
            if "端口" not in line:
                continue
            token = line.rsplit("端口", 1)[-1].strip().split()
            if token:
                try:
                    ports.add(int(token[0]))
                except Exception:
                    pass
    except Exception:
        pass
    return {p for p in ports if 0 < p < 65536}


def note_root(root) -> Path:
    """登记本次测试使用的版本根（收尾只扫这些根）。返回 resolve 后的路径。"""
    r = Path(root).resolve()
    k = str(r).casefold()
    if k not in _ROOT_PORTS:
        _ROOT_PORTS[k] = set()
        _MY_ROOTS.append(r)
    _ROOT_PORTS[k] |= _ports_in(r)
    return r


def mark_case() -> int:
    return len(_MY_ROOTS)


def _listening(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        try:
            s.connect(("127.0.0.1", int(port)))
            return True
        except Exception:
            return False


def _wait_free(port: int, timeout: float = 8.0) -> bool:
    import time
    end = time.time() + timeout
    while time.time() < end:
        if not _listening(port):
            return True
        time.sleep(0.1)
    return not _listening(port)


def _pid_on_port(port: int) -> int:
    if os.name != "nt":
        return 0
    try:
        p = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, timeout=15)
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


def _kill_tree(pid: int) -> bool:
    """按进程树硬杀（serve 底下还有一个 _inner）。绝不杀自己、绝不杀保护端口上的进程。"""
    pid = int(pid or 0)
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        if os.name == "nt":
            r = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                               text=True, timeout=20)
            return r.returncode == 0
        os.kill(pid, 9)
        return True
    except Exception:
        return False


def _backend_version(port: int) -> str:
    """这个口上是不是还活着的 spine（200 且带 version）→ 返回版本号，否则空串。"""
    try:
        st, _, body = http("http://127.0.0.1:%d/v1/health" % int(port), timeout=1.5)
    except Exception:
        return ""
    if st != 200:
        return ""
    try:
        return str(json.loads(body).get("version") or "")
    except Exception:
        return ""


def stop_port(port: int, timeout: float = 8.0) -> dict:
    """关掉一个本测试端口：先 /shutdown，再不行按端口找 pid 杀进程树。返回读数。"""
    p = int(port or 0)
    out = {"port": p, "ok": True, "how": "none", "was": ""}
    if p <= 0:
        out.update({"ok": False, "why": "bad_port"})
        return out
    if p in _PROTECTED_PORTS:
        out.update({"ok": False, "why": "protected_port"})
        return out
    if not _listening(p):
        out["how"] = "already_free"
        return out
    out["was"] = _backend_version(p)
    if out["was"]:
        try:
            http("http://127.0.0.1:%d/shutdown" % p, method="POST", body={}, timeout=5)
        except Exception:
            pass
        if _wait_free(p, timeout):
            out["how"] = "shutdown"
            return out
    pid = _pid_on_port(p)
    out["pid"] = pid
    if pid and pid != os.getpid():
        _kill_tree(pid)
        out["how"] = "kill_tree"
    out["ok"] = _wait_free(p, 4.0)
    return out


def known_ports(root) -> set[int]:
    """这个根里出现过（或出现过）的全部端口：front.json + front.log 的「端口 N」。"""
    return _ports_in(Path(root))


def pid_on_port(port: int) -> int:
    """谁在 LISTEN 这个端口（0 = 没有）。给「关停直测」取证用。"""
    return _pid_on_port(int(port or 0))


def sweep_roots(roots=None) -> list:
    """扫一批根（默认全部登记过的），返回**清理前**仍在监听的读数。

    复审 m5（2026-12-07）：原来是「先 stop_port 再返回还在监听的」—— 扫尾自己把证据
    擦掉了，`assert not left` 永远看不到「前端退出时没关后端」。现在先记录、再清理；
    记录下来的才是断言该看的东西（清理仍做，保证下一条用例不受残留影响）。
    """
    targets: set[int] = set()
    for r in (roots if roots is not None else list(_MY_ROOTS)):
        k = str(Path(r).resolve()).casefold()
        _ROOT_PORTS[k] = _ROOT_PORTS.get(k, set()) | _ports_in(Path(r))
        targets |= _ROOT_PORTS[k]
    left = [{"port": p, "version": _backend_version(p)} for p in sorted(targets) if _listening(p)]
    for p in sorted(targets):
        stop_port(p)
    return left


def sweep_case(mark: int) -> list:
    """只清这条用例新登记的根，返回残留。"""
    roots = list(_MY_ROOTS[mark:])
    if not roots:
        return []
    return sweep_roots(roots)


def sweep_all() -> list:
    return sweep_roots()


def _atexit_sweep() -> None:
    try:
        sweep_all()
    except Exception:
        pass


# 测试进程里的硬退出（sys.exit / 异常穿透）也要收干净；正常情况下 conftest 的
# session teardown 已经扫过一遍，这里只会是「已经没人应答」的幂等空转。
import atexit  # noqa: E402
atexit.register(_atexit_sweep)


