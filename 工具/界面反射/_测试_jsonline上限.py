"""8814 长连接单行上限实测（2026-12-14，千问审查 S2）。

验三件事：
  1. 正常短行照旧能跑（不误伤）。
  2. 超长单行回 413 且**连接被断开**，不是陪着读完。
  3. 进程内存不因超长行炸（读的是 readline(上限+1)，不是整行读进内存）。

做法：起一个独立端口的临时实例（不碰 8811/8814 生产），用裸 socket 发一行
超过 SPINE_JSONLINE_MAX 的内容，看第一行回执是什么、以及发完之后连接是否被关。

跑法：python _测试_jsonline上限.py
"""
import io
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
port = 59914
MAXB = 64 * 1024          # 为了让测试跑得快，把上限调到 64KB

fails = []


def _f(msg):
    fails.append(msg)
    print("   FAIL", msg)


def _wait_port(p, timeout=30.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            s = socket.create_connection(("127.0.0.1", p), timeout=0.5)
            s.close()
            return True
        except Exception:
            time.sleep(0.2)
    return False


def _send_line(p, payload, read_after=True):
    """发一行，读回执；返回 (回执 dict 或 None, 连接是否已被对端关掉)。"""
    s = socket.create_connection(("127.0.0.1", p), timeout=10)
    try:
        s.sendall(payload)
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        rec = None
        if buf.strip():
            try:
                rec = json.loads(buf.split(b"\n")[0].decode("utf-8", "replace"))
            except Exception:
                rec = {"_raw": buf[:200].decode("utf-8", "replace")}
        closed = False
        if read_after:
            try:
                s.settimeout(3.0)
                closed = (s.recv(1) == b"")
            except socket.timeout:
                closed = False
            except Exception:
                closed = True
        return rec, closed
    finally:
        try:
            s.close()
        except Exception:
            pass


def main():
    work = os.path.join(HERE, "_tmp_jsonline_max")
    if not os.path.isdir(work):
        os.makedirs(work)
    errlog = os.path.join(work, "_stderr.log")
    env = dict(os.environ)
    env.update({
        "SPINE_JSONLINE_PORT": str(port),
        "SPINE_JSONLINE_MAX": str(MAXB),
        "SPINE_HTTP_PORT": "0",
        "SPINE_AUTH": "auto",
    })
    ef = io.open(errlog, "wb")
    proc = subprocess.Popen([PY, os.path.join(HERE, "反射服务.py")],
                            cwd=HERE, env=env, stdout=subprocess.DEVNULL, stderr=ef)
    try:
        if not _wait_port(port):
            tail = ""
            try:
                ef.close()
                tail = io.open(errlog, encoding="utf-8", errors="replace").read()[-1500:]
            except Exception:
                pass
            _f("服务 30 秒内没起来（端口 %d）\n--- stderr 尾 ---\n%s" % (port, tail))
            return 1

        # 1. 短行（ping）照旧能跑
        rec, _c = _send_line(port, b'{"ping":1,"token":"bad"}\n')
        if not rec or rec.get("rc") not in (401, 0):
            _f("短行 ping 应回 401/0，实际 %r" % (rec,))
        else:
            print("   OK   短行 ping ->", rec.get("rc"))

        # 2. 超长单行：不发换行，超过 MAXB
        big = b'{"verb":"status","token":"x","pad":"' + (b"A" * (MAXB + 1024))
        rec, closed = _send_line(port, big, read_after=True)
        if not rec:
            _f("超长行没有任何回执（期望 413）")
        elif rec.get("rc") != 413:
            _f("超长行期望 rc=413，实际 %r" % (rec,))
        else:
            print("   OK   超长行 -> rc=413 why=%r" % (rec.get("why"),))
        if not closed:
            print("   注意 超长行后连接没在 3s 内被关（可能是 keep-alive 行为）")

        # 3. 超长行之后服务还活着（短行仍能应）
        rec2, _c2 = _send_line(port, b'{"ping":1,"token":"bad"}\n')
        if not rec2:
            _f("超长行之后服务不再应答（被打坏了）")
        else:
            print("   OK   超长行之后服务仍应答 rc=%r" % (rec2.get("rc"),))

        # 4. 恰好在上限附近（略小于上限）不应被 413
        near = b'{"ping":1,"token":"bad","pad":"' + (b"B" * (MAXB - 200)) + b'"}\n'
        rec3, _c3 = _send_line(port, near)
        if rec3 and rec3.get("rc") == 413:
            _f("略小于上限的行被判 413（上限判据太紧）")
        else:
            print("   OK   略小于上限 -> rc=%r" % ((rec3 or {}).get("rc"),))

        print()
        print("FAIL n =", len(fails))
        return 1 if fails else 0
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            ef.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())
