# -*- coding: utf-8 -*-
"""_pwsh守护.py —— 常驻 pwsh 动作通道（2026-12-09，节点 854e874d）。

为什么要有它：`动作.ps1` 每次冷启要 800ms 上下（实测 1796/835/803ms），而点一下真正花的时间
只有 50ms 左右——单步时延的大头就是这份冷启动。这里把 pwsh 一直开着，动作以 JSON 行发进来，
回包带 rc/out/ms。实测热调 48-52ms。

为什么是**独立进程**而不是调用方的子进程：压测是一段一个 `序列.py` 进程，子进程通道会跟着
脚本一起死，每段都要重付 1.2s 的 spawn；共享守护只在第一次付一次，之后所有调用方连上来用。

协议（127.0.0.1，一行一个 JSON）：
  请求  {"token":"<hex>","args":["-Action","click","-X","100","-Y","200"]}
  回包  {"ok":true,"rc":0,"out":"...","ms":52}
  探活  {"token":"<hex>","ping":true} → {"ok":true,"up":true,"restarts":0,"pwsh_pid":1234}

落盘事实（给 /metrics 与报告用，只有一个写者＝本进程）：
  运行\\守护\\pwsh通道.json   {up,pid,restarts_total,idle_exit_s,last_used,at,why}
  运行\\守护\\pwsh通道.token  共享密钥（本进程启动时重写；客户端读它）

开关：本进程**不自己决定要不要被用**——`序列.py` 看 `时延配置.json` 的 daemon.enabled 与
环境变量 SPINE_PWSH_DAEMON，关着就不会有人来 spawn 我。空闲 10 分钟自退（daemon.idle_exit_s），
下次需要时再按需拉起。
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = r"D:\嘎嘎大鱼"
STATE_DIR = os.path.join(BASE, "运行", "守护")
STATE_FILE = os.path.join(STATE_DIR, "pwsh通道.json")
TOKEN_FILE = os.path.join(STATE_DIR, "pwsh通道.token")
HOST = "127.0.0.1"

_PWSH_BIN = "pwsh"
_NO_WIN = 0x08000000
_NEW_GROUP = 0x00000200
_DETACHED = 0x00000008

LOG_FILE = os.path.join(STATE_DIR, "pwsh守护.log")
_LOCK = threading.Lock()
_ST = {"up": False, "pwsh_pid": 0, "restarts_total": 0, "last_used": 0.0,
       "started_at": time.time(), "why": "", "served": 0}


def _unthrottle(pid):
    """给某 pid 关掉 EcoQoS 执行速度节流（服务树里起的 pwsh 会被压到 ~1/2 速）。

    fix-2 的结论：`序列.py` 原来用 Popen 就是为了拿 pid 调这个。常驻体是同一个道理——
    pwsh 的 pid 与守护自己的 pid 都要关，否则这条通道一样慢。
    """
    try:
        import ctypes as _ct

        class _PTS(_ct.Structure):
            _fields_ = [("Version", _ct.c_ulong), ("ControlMask", _ct.c_ulong),
                        ("StateMask", _ct.c_ulong)]

        h = _ct.windll.kernel32.OpenProcess(0x0200, False, int(pid))
        if not h:
            return False
        st = _PTS()
        st.Version = 1
        st.ControlMask = 0x1     # PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        st.StateMask = 0         # 0 = 不节流
        ok = _ct.windll.kernel32.SetProcessInformation(_ct.c_void_p(h), 4,
                                                       _ct.byref(st), _ct.sizeof(st))
        _ct.windll.kernel32.CloseHandle(_ct.c_void_p(h))
        return bool(ok)
    except Exception:
        return False


def _log(msg):
    """一行一条：谁起来了、绑没绑上、预热多久、为什么重启——都留在这条日志里。"""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        try:
            if os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:
                os.replace(LOG_FILE, LOG_FILE + ".1")
        except OSError:
            pass
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("%s [%d] %s\n" % (time.strftime("%H:%M:%S"), os.getpid(), msg))
    except Exception:
        pass


def _state_write(**kw):
    try:
        _ST.update(kw)
        os.makedirs(STATE_DIR, exist_ok=True)
        body = {"up": bool(_ST["up"]), "pid": os.getpid(), "pwsh_pid": int(_ST["pwsh_pid"]),
                "restarts_total": int(_ST["restarts_total"]),
                "idle_exit_s": float(_ST.get("idle_exit_s") or 0), "last_used": _ST["last_used"],
                "served": int(_ST.get("served") or 0), "why": _ST["why"],
                "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass


class Channel(object):
    """一条常驻 pwsh：起一次、之后每条命令一行 JSON 进、一行 JSON 出。"""

    def __init__(self, action_script):
        self.action_script = action_script
        self.p = None
        self.ready = threading.Event()
        self.buf = b""
        self.q = []
        self.q_cv = threading.Condition()
        self.reader = None
        self.lock = threading.Lock()
        self.seq = 0

    # ---------- 生命周期 ----------
    def start(self, timeout=25.0):
        cmd = [_PWSH_BIN, "-NoProfile", "-STA", "-NoExit", "-ExecutionPolicy", "Bypass",
               "-File", os.path.join(HERE, "_常驻动作.ps1"), "-ActionScript", self.action_script]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, bufsize=0,
                                  creationflags=_NO_WIN)
        _unthrottle(self.p.pid)
        self.reader = threading.Thread(target=self._read_loop, name="pwsh-daemon-reader",
                                       daemon=True)
        self.reader.start()
        if not self.ready.wait(timeout):
            raise RuntimeError("常驻 pwsh 未在 %.0fs 内就绪（应看到 __SPINE_READY__）" % timeout)
        return True

    def alive(self):
        return bool(self.p and self.p.poll() is None and self.ready.is_set())

    def stop(self, why=""):
        try:
            if self.p and self.p.poll() is None:
                try:
                    self.p.stdin.close()
                except Exception:
                    pass
                try:
                    self.p.wait(timeout=3)
                except Exception:
                    self.p.kill()
        except Exception:
            pass
        self.ready.clear()

    # ---------- 收包 ----------
    def _read_loop(self):
        f = self.p.stdout
        while True:
            try:
                chunk = f.readline()
            except Exception:
                chunk = b""
            if not chunk:
                with self.q_cv:
                    self.q.append(None)      # 通知所有等待者：通道断了
                    self.q_cv.notify_all()
                return
            line = chunk.decode("utf-8", "replace").strip()
            if not line:
                continue
            if "__SPINE_READY__" in line:
                self.ready.set()
                continue
            if "__SPINE_DAEMON__" not in line:
                continue                      # 动作自己的输出（Probe 行等）不参与匹配
            try:
                msg = json.loads(line.split("__SPINE_DAEMON__", 1)[1].strip())
            except Exception:
                continue
            with self.q_cv:
                self.q.append(msg)
                self.q_cv.notify_all()

    # ---------- 调用 ----------
    def call(self, args, timeout=60.0):
        if not self.alive():
            raise RuntimeError("常驻 pwsh 已不在")
        with self.lock:
            self.seq += 1
            _id = self.seq
            # 2026-12-09 BUG-D：_常驻动作.ps1 读的是 $cmd.args，这里原来只发 argv，结果每一发都变成无参调用
            # （动作.ps1 无参=probe），回执永远是「闸门通过」、动作一次没执行——压测成功率 0% 的根因。
            payload = json.dumps({"id": _id, "args": [str(a) for a in args],
                                 "argv": [str(a) for a in args]},
                                 ensure_ascii=False)
            try:
                self.p.stdin.write((payload + "\n").encode("utf-8"))
                self.p.stdin.flush()
            except Exception as e:
                raise RuntimeError("写进常驻 pwsh 失败：%r" % (e,))
            t0 = time.time()
            while True:
                left = timeout - (time.time() - t0)
                if left <= 0:
                    raise RuntimeError("常驻 pwsh 回包超时（%.0fs）" % timeout)
                with self.q_cv:
                    if not self.q:
                        self.q_cv.wait(min(left, 0.2))
                    if not self.q:
                        continue
                    msg = self.q.pop(0)
                if msg is None:
                    raise RuntimeError("常驻 pwsh 已退出")
                if int(msg.get("id") or 0) != _id:
                    continue
                return int(msg.get("rc") or 0), str(msg.get("out") or "")


_CH = {"ch": None}
# 2026-12-09（fix-1 C4）：建通道要串行。预热线程和第一条请求会同时进 _ensure_channel，
# 两边都看到 _CH["ch"] 为 None 就各 spawn 一条 pwsh —— 实测一个守护挂着两个 pwsh
# （pwsh 进程数 +2，顶掉「100 步后 pwsh 数 ≤+1」）。这里双检 + 一把建通道专用的锁。
_CH_LOCK = threading.Lock()


def _ensure_channel(action_script):
    """拿到一条活着的 pwsh；死了就重起并记一次 restart（2026-12-09 fix-1：重起要留日志）。"""
    ch = _CH["ch"]
    if ch is not None and ch.alive():
        return ch
    with _CH_LOCK:
        ch = _CH["ch"]                 # 双检：等锁期间别人可能刚建好，直接复用，别再 spawn 第二条
        if ch is not None and ch.alive():
            return ch
        if ch is not None:
            with _LOCK:
                _ST["restarts_total"] = int(_ST["restarts_total"]) + 1
                _ST["why"] = "上一轮 pwsh 已退出，重起"
                _n = int(_ST["restarts_total"])
            # 以前这条路径一声不响：/metrics 的 restarts 涨了却没人知道是「哪一步、为什么」。
            _log("重起 pwsh（第 %d 次；上一轮已退出 pid=%s）" % (_n, _ST.get("pwsh_pid")))
            ch.stop()
        ch = Channel(action_script)
        ch.start()
        _CH["ch"] = ch
        with _LOCK:
            _ST["pwsh_pid"] = ch.p.pid
            _ST["up"] = True
            _ST["why"] = ""
        _unthrottle(ch.p.pid)
        _log("pwsh 就绪 pid=%s（_常驻动作.ps1 已加载）" % ch.p.pid)
        _state_write()
        return ch


# ------------------------------------------------------------------ 服务端
def _handle(conn, token, action_script):
    try:
        conn.settimeout(120)
        data = b""
        while b"\n" not in data:
            chunk = conn.recv(65536)
            if not chunk:
                return
            data += chunk
        req = json.loads(data.split(b"\n", 1)[0].decode("utf-8", "replace"))
        if str(req.get("token") or "") != token:
            _log("token 不匹配（请求方拿着别的守护的 token）")
            conn.sendall((json.dumps({"ok": False, "error": "token 不匹配"}) + "\n").encode())
            return
        if req.get("ping"):
            # 2026-12-09（节点 854e874d fix-1）：ping 也算「有人在用」。以前只更新动作分支，
            # 结果一个只被 ping 的守护 last_used 永远是 0 → 空闲自退那条判断
            # （`if _ST["last_used"] and ...`）永不为真 → 永不自退。
            with _LOCK:
                _ST["last_used"] = time.time()
                if not _ST["started_at"]:
                    _ST["started_at"] = _ST["last_used"]
            _state_write()
            conn.sendall((json.dumps({"ok": True, "up": _ST["up"], "restarts": _ST["restarts_total"],
                                      "pwsh_pid": _ST["pwsh_pid"], "served": _ST["served"],
                                      "pid": os.getpid()}) + "\n").encode())
            return
        args = [str(x) for x in (req.get("argv") or [])]
        t0 = time.time()
        try:
            ch = _ensure_channel(action_script)
            rc, out = ch.call(args, float(req.get("timeout") or 60.0))
        except Exception as e:
            _ST["up"] = False
            _ST["why"] = repr(e)[:200]
            _state_write()
            conn.sendall((json.dumps({"ok": False, "error": repr(e)[:300]}) + "\n").encode())
            return
        with _LOCK:
            _ST["last_used"] = time.time()
            _ST["served"] = int(_ST["served"]) + 1
            _ST["up"] = True
        _state_write()
        conn.sendall((json.dumps({"ok": True, "rc": rc, "out": out,
                                  "ms": int((time.time() - t0) * 1000)},
                                 ensure_ascii=False) + "\n").encode())
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def serve(port, action_script, idle_s, token):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Windows 上 SO_REUSEADDR 允许**第二个进程照样绑同一端口**（和 Unix 语义相反）：
    # 2026-12-09 实测一次跑出 6 个守护同时"绑上" 8899，客户端连到哪个全看运气，
    # token 对不上就报警、调用方又去 spawn 下一个 → 六个互相踩。这里改用独占绑定，
    # 第二个实例必须绑失败退出，只剩一个。
    try:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    except Exception:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((HOST, int(port)))
    except OSError as e:
        _log("bind 失败（已有一个在跑，本实例退出）：%r" % (e,))
        print(json.dumps({"ok": False, "error": "bind 失败：%r" % (e,)}), flush=True)
        return 2
    srv.listen(16)
    srv.settimeout(0.5)
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(token)
    # 重启计数跨代累计：上一个守护是被杀/崩掉的就算一次重启；空闲自退不算（那是设计内退出）
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            _prev = json.load(f) or {}
        _n = int(_prev.get("restarts_total") or 0)
        if not str(_prev.get("why") or "").startswith("空闲"):
            _n += 1
            # 2026-12-09（fix-1 m5）：换代也要留一行。以前 restarts_total 涨了却查不出是「哪一轮、
            # 为什么走的」——只能看到数字变，看不到原因。
            _log("守护换代第 %d 次：上一轮 why=%r（空闲自退不计）" % (_n, _prev.get("why")))
        _ST["restarts_total"] = _n
    except Exception:
        pass
    _ST["idle_exit_s"] = float(idle_s)
    _unthrottle(os.getpid())

    def _warm():
        t0 = time.time()
        try:
            ch = _ensure_channel(action_script)
            _log("预热完成 %.0fms pwsh_pid=%s" % ((time.time() - t0) * 1000, ch.p.pid))
        except Exception as e:
            _ST["why"] = "预热失败：%r" % (e,)[:180]
            _log("预热失败 %.0fms：%r" % ((time.time() - t0) * 1000, e))
            _state_write()

    threading.Thread(target=_warm, name="warm", daemon=True).start()   # 先能应答，再等 pwsh
    _state_write(up=True)
    _log("开始监听 %d" % int(port))
    print(json.dumps({"ok": True, "listening": port, "pid": os.getpid(),
                      "pwsh_pid": _ST["pwsh_pid"]}), flush=True)
    while True:
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            conn = None
        except Exception:
            break
        if conn is not None:
            threading.Thread(target=_handle, args=(conn, token, action_script),
                             daemon=True).start()
        # 空闲自退：没有在跑的请求、且超过 idle_s 没被用过
        if _ST["last_used"] and (time.time() - _ST["last_used"]) > idle_s:
            _ST["up"] = False
            _ST["why"] = "空闲 %.0fs 自退" % idle_s
            _state_write()
            try:
                _CH["ch"].stop()
            except Exception:
                pass
            try:
                srv.close()
            except Exception:
                pass
            return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="常驻 pwsh 动作通道")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--action-script", default=os.path.join(HERE, "动作.ps1"))
    ap.add_argument("--idle", type=float, default=600.0)
    ap.add_argument("--token", default="")
    a = ap.parse_args(argv)
    tok = a.token or uuid.uuid4().hex
    return serve(a.port, a.action_script, a.idle, tok)


if __name__ == "__main__":
    sys.exit(main())

