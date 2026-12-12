# -*- coding: utf-8 -*-
"""示例共用的小工具：跑 spine、拉起夹具、按真值断言。

三条规矩（所有示例都守）：
  1. 夹具由示例自己拉起（本地页面或 tkinter 窗口），只操作自己的夹具，不碰别人的桌面。
  2. 默认 --dry：只解析目标、打印回执，不点不敲；要真动必须自己加 --live。
  3. 判据看「界面的真值」（页面标题 / 窗口标题 / DOM 文本），不看回执的 ok ——
     脊髓的回执是事实，不是命令；回执 ok:false 而界面确实变了，这条路径是存在的
     （引擎的验收关比现实严格），示例把两边都打出来。
"""
from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG_ROOT = HERE.parent                      # 开源/spine（只用来找仓库内的 .tmp，不进 sys.path）


# 2026-12-06 fix-1（复审 critical-4）：示例是**安装态**的验收样本，不是源码树自测。
# 所以只认 `spine` 这个已安装入口（console script 优先，退 `python -m spine`）：
# 不注入 PYTHONPATH，cwd 不指源码树——否则「示例跑通」证明不了装出来的那个包能跑。
def _spine_entry() -> list:
    exe = shutil.which("spine")
    if exe:
        return [exe]
    try:
        import importlib.util
        spec = importlib.util.find_spec("spine")
    except Exception:
        spec = None
    if spec is None or not getattr(spec, "origin", None):
        raise SystemExit(
            "[示例] 找不到已安装的 spine。示例按「安装态」验收：先在仓库根\n"
            "        python -m pip install .\n"
            "        再用同一个解释器跑示例；直接拿源码树跑不算数（PYTHONPATH 不做兜底）。")
    return [sys.executable, "-m", "spine"]


SPINE_M = _spine_entry()
try:
    import importlib.util as _ilu
    _SPEC = _ilu.find_spec("spine")
except Exception:
    _SPEC = None
SPINE_ORIGIN = getattr(_SPEC, "origin", None)
print("[示例] spine 包=%s 入口=%s" % (SPINE_ORIGIN, " ".join(SPINE_M)))


def writable_base(name: str) -> Path:
    """找一个**真的能写**的目录放夹具/数据。

    为什么不直接用 tempfile 的默认值：这台机器上 `%TEMP%` 与用户主目录都被策略挡了
    （`PermissionError: WinError 5`），而 `tempfile.gettempdir()` 在候选都不可写时会
    静默退回当前目录——夹具就会掉进包里，再被自己的泄漏扫描扫到（踩过）。
    所以按顺序试：SPINE_EXAMPLE_TMP → 工作区 .tmp/ → %TEMP% → 用户主目录，取第一个能写的。
    工作区 .tmp 排在 %TEMP% 前面：%TEMP% 不可写时 `gettempdir()` 会退回当前目录（=包里），
    宁可显式用工作区的临时目录，也别让夹具掉进包里。
    """
    cands = []
    env_dir = (os.environ.get("SPINE_EXAMPLE_TMP") or "").strip()
    if env_dir:
        cands.append(Path(env_dir))
    cands.append(PKG_ROOT.parent.parent / ".tmp")          # 工作区根/.tmp
    cands.append(Path(tempfile.gettempdir()))
    cands.append(Path.home() / ".spine-examples")
    for base in cands:
        target = base / "spine-examples"
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / (name + ".probe")
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return target
        except Exception:
            continue
    return Path.cwd() / "spine-examples"


EXAMPLES_TMP = writable_base("tmp")
# 跑 CLI 的工作目录：一个**空的临时目录**，不是源码树。
# cwd 在源码树里时，`python -m spine` 会先撞上仓库里的 spine/ 目录（＝根本没用安装的那份），
# 这就是复审 critical-4 说「示例只证明源码树能跑」的根因。
RUN_CWD = EXAMPLES_TMP / ("cwd-%d-%d" % (os.getpid(), int(time.time())))
RUN_CWD.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------- 跑 CLI
def spine_env(extra: dict | None = None) -> dict:
    env = dict(os.environ)
    # 不注入 PYTHONPATH：示例只跑「装好的那个 spine」（复审 critical-4）
    env.pop("PYTHONPATH", None)
    env.setdefault("SPINE_HOME", str(EXAMPLES_TMP / "home"))
    env.setdefault("SPINE_PREWARM", "0")           # 示例不需要 UIA 预热，省 1-2 秒
    env.setdefault("SPINE_VISION_PREWARM", "0")    # 别去拉视觉进程占 8812
    if extra:
        env.update(extra)
    return env


def spine(*args: str, env: dict | None = None, timeout: int = 90) -> tuple[int, str]:
    """跑一条 spine 命令，返回 (退出码, stdout)。--json 之类由调用方自己加。"""
    p = subprocess.run(SPINE_M + [str(a) for a in args], cwd=str(RUN_CWD), env=env or spine_env(),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    out = (p.stdout or "").strip()
    if not out and (p.stderr or "").strip():
        out = p.stderr.strip()
    return p.returncode, out


def receipt(out: str) -> dict:
    """回执是输出的最后一个 JSON 对象。

    为什么从后往前找 `{`：引擎有时先打一行 HUD/日志，正文又是很长一条 JSON，从前往后
    撞上的第一个 `{` 可能落在某个嵌套对象里，解析出来就变成一个「短得可疑」的 dict
    （实测踩过：拿到的回执只有 at/layer，没有 text/ocr）。从后往前第一个能整段解析的才是它。
    """
    s = (out or "").strip()
    i = len(s)
    while True:
        i = s.rfind("{", 0, i)
        if i < 0:
            return {}
        try:
            obj = json.loads(s[i:])
        except Exception:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def say(*parts) -> None:
    print(" ".join(str(p) for p in parts), flush=True)


def unique_title(base: str) -> str:
    """每次跑给夹具换个窗口标题。

    为什么：脊髓有个「轨迹层」，会按「窗口标题 + 控件名」缓存上一次的落点，第二次跑同样
    的组合时直接回放旧结果（回执里 layer 会写 trace，text 是空的），示例就测不到真东西了。
    换标题最省事。
    """
    return "%s %d" % (base, os.getpid() % 100000)


def die(code: str, why: str) -> "NoReturn":  # noqa: F821 - 只做退出
    say("失败[%s] %s" % (code, why))
    sys.exit(1)


def skip(code: str, why: str) -> "NoReturn":  # noqa: F821
    say("跳过[%s] %s" % (code, why))
    sys.exit(2)


# --------------------------------------------------------------------- 找 Edge
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge() -> str:
    for c in EDGE_CANDIDATES:
        if os.path.isfile(c):
            return c
    skip("缺前置", "没找到 msedge.exe。这 4 个示例用 Edge 的本地页面当夹具（也可以用 --browser 指定 Chrome）")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _cdp_value(ws_url: str, expr: str, timeout: float = 10.0):
    """最小 CDP 客户端：连 ws → Runtime.evaluate → 返回值本身（不是整条消息）。"""
    from websockets.sync.client import connect

    with connect(ws_url, open_timeout=timeout, close_timeout=2) as ws:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                            "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
        while True:
            msg = json.loads(ws.recv(timeout=timeout))
            if msg.get("id") == 1:
                res = (msg.get("result") or {}).get("result") or {}
                return res.get("value")


class _Page(http.server.BaseHTTPRequestHandler):
    """把夹具 HTML 用本机 HTTP 端点发出去（见 EdgeFixture 的说明）。"""

    payload = b""

    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler 的接口名
        body = type(self).payload
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # 别把访问日志打到示例输出里
        pass


class EdgeFixture:
    """本地页面当夹具：--app 窗口 + 独立 user-data-dir + 独立 CDP 端口。

    为什么用 --app：不要地址栏，屏幕矩形和 DOM 一致，点起来不跑偏；
    为什么用独立 user-data-dir：绝不碰她自己那个 Edge 配置和登录态；
    为什么用 http:// 而不是 file://：工作区路径里有中文（<WORKSPACE>），file:// 里
    得 percent-encode，而 Edge 的 --app 对这种 URL 会开成空白页/把路径当标题——实测
    页面 title 一直是空，示例就永远等不到窗口。开个 127.0.0.1 的小 HTTP 端点最省事。
    """

    HTML = """<!doctype html><meta charset="utf-8">
<title>{title}</title>
<style>
  body{{font:18px "Microsoft YaHei",sans-serif;padding:26px;margin:0}}
  nav a{{display:inline-block;padding:8px 18px;background:#eef;margin-right:10px;color:#123;text-decoration:none}}
  button{{font-size:20px;padding:10px 26px;margin:8px 0}}
  input{{font-size:18px;padding:6px;width:260px}}
  h2{{margin:14px 0}}
  #marker{{color:#a00}}
</style>
<nav>
  <a href="#" id="menu-file" onclick="mark('菜单已开');return false;">文件(F)</a>
  <a href="#" id="menu-edit" onclick="mark('编辑已开');return false;">编辑(E)</a>
</nav>
<h2>识别目标 ABC123</h2>
<p><button id="save" onclick="mark('已保存')">保存</button></p>
<p><label>名称 <input id="name" oninput="mark('已填：'+this.value)"></label></p>
<p>标记：<span id="marker">（无）</span></p>
<script>function mark(s){{document.getElementById('marker').textContent=s;}}</script>
"""

    def __init__(self, title: str, browser: str | None = None, size: str = "780,560", pos: str = "360,280"):
        self.title = title
        self.dir = tempfile.mkdtemp(prefix="spine-example-", dir=str(EXAMPLES_TMP))
        self.html = os.path.join(self.dir, "fixture.html")
        payload = self.HTML.format(title=title).encode("utf-8")
        with open(self.html, "wb") as f:
            f.write(payload)
        handler = type("_BoundPage", (_Page,), {"payload": payload})
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.http_port = int(self.httpd.server_address[1])
        threading.Thread(target=self.httpd.serve_forever, name="spine-example-http", daemon=True).start()
        self.url = "http://127.0.0.1:%d/fixture.html" % self.http_port
        self.cdp_port = free_port()
        self.proc = None
        self.listed = False
        self.browser = browser or find_edge()
        self.size, self.pos = size, pos

    # -- 生命周期 ------------------------------------------------------
    def __enter__(self):
        env = dict(os.environ)
        # 这台机器上 %TEMP% 被策略挡了（写不进），Edge 的临时文件得有个能写的地方
        env["TEMP"] = env["TMP"] = str(EXAMPLES_TMP / "edge-temp")
        os.makedirs(env["TEMP"], exist_ok=True)
        argv = [self.browser, "--app=" + self.url,
                "--user-data-dir=" + os.path.join(self.dir, "profile"),
                "--remote-debugging-port=%d" % self.cdp_port,
                "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-extensions",
                # 为什么要 --no-sandbox：在 DSH 的沙箱里，Chromium 的渲染进程起不来，
                # 窗口只剩标题栏 + URL（页面空白、document.title 永远为空）。实测只有这个开关能救。
                # 它只作用于示例自己拉起来的这一个 Edge 实例，加载的是本进程发的本地页面。
                "--no-sandbox",
                "--window-size=" + self.size, "--window-position=" + self.pos]
        last = None
        for _ in range(3):
            try:
                # 偶发 WinError 2（Edge 启动器在同一秒被连开两个时会这样），重试就过去了
                self.proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             env=env)
                break
            except OSError as e:
                last = e
                time.sleep(0.6)
        if self.proc is None:
            die("起不来 Edge", "%r（argv=%r）" % (last, argv))
        self._wait_cdp()
        self._wait_title()
        # 窗口真正出现在 spine windows 里还要再等一下（Edge 的 app 窗口是先出壳后出内容）
        self.listed = self._wait_window(15.0)
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        if self.proc:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                           capture_output=True, text=True)
            try:
                self.proc.wait(timeout=10)
            except Exception:
                self.proc.kill()
            self.proc = None
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        self.proc = None

    def _wait_cdp(self, timeout: float = 25.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/json/version" % self.cdp_port, timeout=1)
                return
            except Exception:
                time.sleep(0.3)
        die("CDP 起不来", "%.0fs 内 http://127.0.0.1:%d/json/version 没应答" % (timeout, self.cdp_port))

    def _wait_title(self, timeout: float = 20.0):
        """等到页面 <title> 就是我们要的那个标题。

        没等到的时候窗口标题会是那串 file:/// URL（Edge 先出壳、后出内容），
        拿它去 spine windows 里比名字会一直比不上——踩过。
        """
        end = time.time() + timeout
        while time.time() < end:
            if self.page_title() == self.title:
                return
            time.sleep(0.3)
        die("页面没加载", "%.0fs 内页面标题还不是 %r（现在是 %r）"
            % (timeout, self.title, self.page_title()))

    def _wait_window(self, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.window_listed():
                return True
            time.sleep(0.5)
        return False

    # -- 读真值 --------------------------------------------------------
    def pages(self) -> list[dict]:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % self.cdp_port, timeout=5) as r:
            return json.load(r)

    def page_title(self) -> str:
        for p in self.pages():
            if p.get("url", "").endswith("fixture.html"):
                return p.get("title", "")
        return ""

    def eval_page(self, expr: str, timeout: float = 10.0):
        """在夹具页面里跑一句 JS，返回它的值（走 CDP Runtime.evaluate）。"""
        try:
            return _cdp_value(self._ws_url(), expr, timeout=timeout)
        except Exception:
            return None

    def _ws_url(self) -> str:
        for p in self.pages():
            if p.get("url", "").endswith("fixture.html"):
                return p["webSocketDebuggerUrl"]
        raise RuntimeError("CDP 里看不到夹具页面")

    def page_marker(self) -> str:
        """页面上的可见标记（#marker 的文本）。

        为什么不用 document.title 当真值：引擎打完字/点完会比对窗口身份（pid/hwnd/title），
        title 一变它就判「身份不符」→ 回执红。**动作真到了，只是我们把真值写在了标题上**
        ——夹具不该用「改标题」来证明自己，改用一个可见元素，两边都不吃亏。
        """
        try:
            return str(_cdp_value(self._ws_url(), "document.getElementById('marker').textContent") or "")
        except Exception:
            return ""

    def env(self) -> dict:
        return spine_env({"SPINE_CDP_PORTS": str(self.cdp_port)})

    def window_listed(self) -> bool:
        rc, out = spine("windows", env=self.env())
        try:
            names = [w.get("title", "") for w in (receipt(out).get("windows") or [])]
        except Exception:
            names = []
        return any(self.title in (n or "") for n in names)


def tk_run(title: str, build, worker, size: str = "560x300", pos: str = "380,300") -> int:
    """拉起一个 tkinter 夹具窗口，主线程跑 mainloop，worker(root, done) 在后台线程干活。

    worker 做完要调 done()（它会把 mainloop 停掉）。这样窗口在动作期间一直在刷新，
    OCR 抓到的才是画出来的字——反过来（主线程去等子进程）窗口会僵住，OCR 抓空。
    """
    import threading
    import tkinter as tk

    root = tk.Tk()
    root.title(title)
    root.geometry("%s+%s" % (size, pos.replace(",", "+")))
    build(root)
    box = {}

    def done():
        root.after(0, root.quit)

    def run():
        try:
            worker(root, done)
        except BaseException as e:      # noqa: BLE001 - 任何异常都要让 mainloop 退出
            box["err"] = e
            done()

    root.after(300, lambda: threading.Thread(target=run, daemon=True).start())
    root.mainloop()
    root.destroy()
    if "err" in box:
        raise box["err"]
    return 0
