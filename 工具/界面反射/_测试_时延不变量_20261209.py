# -*- coding: utf-8 -*-
# 用途：节点 854e874d（单步时延/常驻执行体）fix-1 的不变量测试。只锁「会静默错」的四类：
#   ① 证据抽样的签名（`_ev(after,"sample")` 撞单参签名 → TypeError 被吞 → 一张证据都没有）；
#   ② 观察窗（窗口尾那一张不许落到窗口外；「闪一下」不许被当成 changed；变化出现要早收）；
#   ③ 守护状态文件的读法（文件不在/JSON 坏/字段缺都不许抛）；
#   ④ 回执摘要（daemon=off/fallback 的降级标记必须留在 note 里，不许被截掉）；
#   ⑤ 只被 ping 的守护也要更新 last_used（否则空闲自退那条判断永不为真）。
#
# 不锁的：具体毫秒数、抓图次数、字段顺序、cv2/int16 哪条实现路径。
# 跑法：python _测试_时延不变量_20261209.py      末行输出 {"pass":N,"total":M,"fails":[...]}
import json
import os
import socket
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import numpy as np  # noqa: E402

import 序列  # noqa: E402

CASES = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


def _shot(img):
    return 序列._Shot(img)


A = np.zeros((80, 80, 3), dtype=np.uint8)            # 动作前的画面
B = np.full((80, 80, 3), 255, dtype=np.uint8)        # 变化后的画面


# ---------------------------------------------------------------- ① 证据抽样
@case("证据抽样：_ev(_Shot,'sample') 真落盘且文件名带 sample")
def t_ev_sample():
    tmp = tempfile.mkdtemp(prefix="spine_ev_")
    old = 序列.SHOTS
    序列.SHOTS = tmp
    try:
        s = _shot(A)
        p = 序列._ev(s, "sample")
        assert p and os.path.isfile(p), "没落盘：%r" % (p,)
        assert "-sample-" in os.path.basename(p), "文件名没带 sample：%s" % p
        # 幂等只对**同一个 _Shot** 成立（_Shot.save 里 self.path 命中就原样返回）。
        # 2026-12-09（fix-2）：原来这里是 `_ev(_shot(A), "sample") != p or True` —— 恒真、
        # 什么也没断言，却**偷偷又写了一张图**，于是下面的计数被自己顶成 3。
        assert 序列._ev(s, "sample") == p, "同一个 _Shot 第二次落到了别的路径：%r" % (p,)
        p2 = 序列._ev(_shot(A), "sample")
        assert os.path.isfile(p2)
        # 不同抽样必须是两个文件：名字只到毫秒，撞名曾经静默覆盖（盘上少一张，没人报错）。
        assert p2 != p, "第二张抽样覆盖了第一张：%s" % p
        d = os.path.join(tmp, os.listdir(tmp)[0])
        n = len(os.listdir(d))
        assert n == 2, "两次抽样应各写一张，实际 %d 张" % n
        # 同刻连发 8 张：撞名这条路必须每次都落成独立文件，否则证据静默变少。
        ps = [序列._ev(_shot(A), "sample") for _ in range(8)]
        assert len(set(ps)) == 8, "同刻抽样有覆盖：%r" % (sorted(ps)[:4],)
        assert all(os.path.isfile(x) for x in ps), "同刻抽样里有文件没真落盘"
        n2 = len(os.listdir(d))
        assert n2 == 10, "2 张 + 同刻 8 张后目录应有 10 个文件，实际 %d" % n2
    finally:
        序列.SHOTS = old


@case("证据落盘：save 抛异常时 _ev 返回空串但**写日志**（不再静默吞）")
def t_ev_logs():
    class Bad(序列._Shot):
        def save(self, tag="seq"):
            raise OSError("磁盘满了（测试用假异常）")

    lines = []
    old_log = 序列.log
    序列.log = lambda m: lines.append(str(m))
    try:
        out = 序列._ev(Bad(A), "sample")
    finally:
        序列.log = old_log
    assert out == "", "异常时该返回空串，实际 %r" % (out,)
    assert any("证据落盘失败" in x and "sample" in x for x in lines), "没留日志：%r" % (lines,)


# ---------------------------------------------------------------- ② 观察窗
class FakeCap(object):
    """按剧本返回画面；每次抓图固定花 0.2s，用来模拟真截图的开销。"""

    def __init__(self, frames, cost=0.2):
        self.frames = list(frames)
        self.i = 0
        self.cost = cost
        self.t_ref = None       # 由用例设成「与 t0 同一个起点」，用来记每张图的起止
        self.spans = []         # [(start_rel, dur)]，覆盖度不变量靠它

    def __call__(self, _prof=True):
        t = time.time()
        time.sleep(self.cost)
        img = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        if self.t_ref is not None:
            self.spans.append((t - self.t_ref, time.time() - t))
        return 序列._Shot(img)


@case("观察窗：闪一下（抓到变化又回到原样）不算 changed，且窗口不缩水")
def t_observe_flash():
    fake = FakeCap([B, A, A, A, A, A])
    old = 序列.cap
    序列.cap = fake
    try:
        fake.t_ref = t0 = time.time()
        shot, changed, ms = 序列._observe(_shot(A), max_s=0.8, poll_s=0.2, early=True)
        el = time.time() - t0
    finally:
        序列.cap = old
    assert changed is False, "闪一下被当成了变化（changed=%r）" % (changed,)
    assert fake.i >= 3, "观察窗只抓了 %d 张，轮询被砍了" % fake.i
    # 不变量 A（覆盖度）：窗口是被采样的——末张抓图的**结束点**必须落在 max_s 之前一次抓图之内。
    # 这条锁的是「为了省时间把窗口真的砍短」，不锁具体张数与毫秒。
    ends = [s + d for s, d in fake.spans]
    assert max(ends) >= 0.8 - fake.cost - 0.02, \
        "窗口没被采样到最后一张：末张结束 %.3fs（要求 ≥ %.3fs）" % (max(ends), 0.8 - fake.cost - 0.02)
    # 不变量 B（不越界）：窗口外不许再整抓一张。抓图 0.2s 时老实现拖到 0.8+0.2=1.0s。
    assert el <= 0.8 + 0.12, "窗口外还在整抓一张：%.3fs（上限 0.92s）" % el


@case("观察窗：真变化过复认后提前收（不必等满窗）")
def t_observe_early():
    fake = FakeCap([B, B, B, B])
    old = 序列.cap
    序列.cap = fake
    try:
        t0 = time.time()
        shot, changed, ms = 序列._observe(_shot(A), max_s=0.8, poll_s=0.2, early=True)
        el = time.time() - t0
    finally:
        序列.cap = old
    assert changed is True, "变化没被认出来（changed=%r）" % (changed,)
    assert el < 0.8, "复认通过后没有提前收：%.3fs" % el


# ---------------------------------------------------------------- ③ 守护状态文件
@case("daemon_status：文件不在/JSON 坏/字段缺都不抛，up 按值解析")
def t_daemon_status():
    d = tempfile.mkdtemp(prefix="spine_ds_")
    old = 序列._DAEMON_STATE_FILE
    try:
        p = os.path.join(d, "pwsh通道.json")
        序列._DAEMON_STATE_FILE = p
        s = 序列.daemon_status()
        assert s["up"] is False and s["restarts"] == 0, "缺文件时读数不对：%r" % (s,)
        with open(p, "w", encoding="utf-8") as f:
            f.write("{坏掉的 json")
        s = 序列.daemon_status()
        assert s["up"] is False, "坏 JSON 被当成 up：%r" % (s,)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"up": True, "restarts_total": 3, "pid": 12, "pwsh_pid": 34,
                       "served": 9, "why": ""}, f)
        s = 序列.daemon_status()
        assert s["up"] is True and s["restarts"] == 3 and s["pwsh_pid"] == 34, "正常文件读数不对：%r" % (s,)
    finally:
        序列._DAEMON_STATE_FILE = old


# ---------------------------------------------------------------- ④ 回执摘要
@case("回执摘要：daemon=off/fallback 的降级标记留在 note 里不被截")
def t_summary_note():
    r = {"kind": "click", "ok": True, "ms": 12, "changed": False, "effect": "none",
         "effect_px": 0, "note": "[daemon=off fallback=short-lived] click ok 100,200",
         "why": ""}
    s = 序列._回执摘要(r)
    assert s["note"].startswith("[daemon=off fallback=short-lived] "), \
        "降级标记被吃掉了：%r" % (s["note"],)


# ---------------------------------------------------------------- ⑤ 只被 ping 的守护
@case("守护：ping 也更新 last_used（否则永不自退）")
def t_ping_touches_last_used():
    import _pwsh守护 as D
    d = tempfile.mkdtemp(prefix="spine_ping_")
    old_file = D.STATE_FILE
    old_last = D._ST["last_used"]
    try:
        D.STATE_FILE = os.path.join(d, "pwsh通道.json")
        D._ST["last_used"] = 0.0
        a, b = socket.socketpair()
        t = threading.Thread(target=D._handle, args=(a, "tok", os.path.join(HERE, "动作.ps1")),
                             daemon=True)
        t.start()
        b.sendall((json.dumps({"token": "tok", "ping": True}) + "\n").encode())
        buf = b""
        b.settimeout(5)
        while b"\n" not in buf:
            buf += b.recv(4096)
        rep = json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        assert rep.get("ok") is True, "ping 没回 ok：%r" % (rep,)
        assert D._ST["last_used"] > 0, "ping 之后 last_used 还是 0 → 空闲自退永不触发"
    finally:
        D.STATE_FILE = old_file
        D._ST["last_used"] = old_last


@case("守护：并发 8 次 _ensure_channel 只 spawn 一条 pwsh（pwsh 数 +1 不是 +2）")
def t_single_channel():
    import _pwsh守护 as D

    class FakeCh(object):
        n = 0

        def __init__(self, script):
            FakeCh.n += 1
            self.p = type("P", (), {"pid": 4242})()
            self._alive = True

        def alive(self):
            return self._alive

        def start(self):
            time.sleep(0.05)      # 模拟加载 _常驻动作.ps1 的耗时，把竞态放大

        def stop(self):
            self._alive = False

    saved = (D.Channel, D._unthrottle, D._log, D._state_write, D._CH["ch"])
    d = tempfile.mkdtemp(prefix="spine_ch_")
    D.Channel, D._unthrottle, D._log = FakeCh, (lambda pid: None), (lambda m: None)
    D._state_write = lambda *a, **k: None
    D._CH["ch"] = None
    out = []
    try:
        ts = [threading.Thread(target=lambda: out.append(D._ensure_channel("x"))) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
    finally:
        D.Channel, D._unthrottle, D._log, D._state_write, D._CH["ch"] = saved
    assert FakeCh.n == 1, "并发建通道 spawn 了 %d 条 pwsh（应为 1）" % FakeCh.n
    assert len(set(id(x) for x in out)) == 1, "8 个调用拿到的不是同一条通道"


def main():
    fails = []
    for name, fn in CASES:
        try:
            fn()
            print(json.dumps({"case": name, "pass": True}, ensure_ascii=False))
        except Exception as e:
            fails.append({"case": name, "why": "%s: %s" % (type(e).__name__, e),
                          "tb": traceback.format_exc()[-600:]})
            print(json.dumps({"case": name, "pass": False, "why": str(e)}, ensure_ascii=False))
    out = {"pass": len(CASES) - len(fails), "total": len(CASES), "fails": fails}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
