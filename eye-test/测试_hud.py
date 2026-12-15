#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""脊髓操作可视化 · 边框形态 —— 十条验收。

    python 测试_hud.py                  # 全跑；全过 exit 0，有红 exit 1
    python 测试_hud.py --变异 color     # 变异档：边框颜色写死成绿，必须变红并 exit 1
    python 测试_hud.py --变异 hold      # 变异档：1.2s 保持改常驻，必须变红并 exit 1
    python 测试_hud.py --全量           # 验收 10 真跑一遍 回归.py（默认只查改动面）
    python 测试_hud.py -k 3,8           # 只跑第 3、8 条

判据全部落在真实实现上：概率不靠肉眼，取色取 DIB（未预乘的颜色），
窗口用 EnumWindows / GetWindowLong 查，不猜、不拿窗口中心凑坐标。
"""

import argparse
import ctypes
import hashlib
import inspect
import json
import os
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DELIVERY = os.path.join(ROOT, "交付")
TMP = os.path.join(ROOT, ".tmp")
sys.path.insert(0, HERE)

import hud_frame as H          # noqa: E402
import tkinter as tk           # noqa: E402

TITLE = "脊髓操作可视化·验收靶"
HOLD = H.HOLD_DEFAULT
SESSION_START = "2026-12-12 12:14:00"   # 本次开工时刻（红线文件 mtime 必须早于它）


# ── 小工具 ──────────────────────────────────────────────────────────────────
class Fail(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Fail(msg)


def ev(trace, phase, **kw):
    o = {"seq": 0, "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "phase": phase,
         "verb": "click", "target": {"title": TITLE}, "at": None, "gate": None,
         "why": "", "pid": os.getpid(), "trace": trace}
    o.update(kw)
    return o


_EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


def top_windows(cls=None):
    """所有顶层窗（EnumWindows 顺序＝从上到下）。给 cls 就只留该类名。"""
    out = []

    def cb(hwnd, lp):
        buf = ctypes.create_unicode_buffer(128)
        H.user32.GetClassNameW(ctypes.c_void_p(hwnd), buf, 128)
        name = buf.value
        if cls is None or name == cls:
            out.append((int(hwnd), name))
        return True

    H.user32.EnumWindows(_EnumProc(cb), 0)
    return out


def frame_windows():
    return [h for h, _ in top_windows("GagaHudFrame")]


def own_windows():
    """只数**本进程**的 GagaHudFrame：生产 HUD 用的是同一个窗口类，不能混进来。

    2026-12-12：以前一律用 frame_windows() 数全部窗口，生产件（pid 7172）也在跑，
    基线随它起伏（实测 1~5 个不定），红绿取决于别的进程 —— 判据不成立。
    """
    out = []
    for h in frame_windows():
        pid = ctypes.c_ulong()
        H.user32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
        if pid.value == os.getpid():
            out.append(h)
    return out


def settle_status(app, root):
    """收尾自证（2026-12-12 状态条契约）：动作结束后 1.5s，状态条窗口必须**真销毁**。

    做法：给每条还挂着的 trace 补 end（等价于动作真的结束），量窗口从「在」到
    EnumWindows 数不到花了多久。藏起来不算 —— 这个判据看的是窗口对象。
    返回实测秒数（进 detail）。
    """
    need(app.status.win is not None, "状态条窗口没出现：判据前提不成立")
    for tr in list(app.status.act):
        if app.status.act[tr].get("t_end") is None:
            app.status.finish(tr, time.time())
    t0 = time.time()
    pump_until(app, root, lambda: app.status.win is None, timeout=H.STATUS_HOLD + 0.6)
    dt = time.time() - t0
    need(app.status.win is None,
         "动作结束后 %.2fs 状态条窗口还挂着（STATUS_HOLD=%.1fs）"
         % (dt, H.STATUS_HOLD))
    need(dt <= H.STATUS_HOLD + 0.4,
         "状态条 %.2fs 才销（上限 %.1f+0.4s）" % (dt, H.STATUS_HOLD))
    return dt


def z_index(hwnd):
    for i, (h, _) in enumerate(top_windows()):
        if h == hwnd:
            return i
    return None


def border_pixels(fr, edge="left", pad_from=40, pad_to=40):
    """取边框线上的像素（列都落在 1px 线的整像素上）。返回 [(x, y, rgba)]。"""
    fx, fy, fw, fh = fr._frame_box()
    d = fr.win.dib
    out = []
    x = int(round(fx))
    y0 = int(round(fy)) + pad_from
    y1 = int(round(fy + fh)) - pad_to
    if edge == "top":
        x0 = int(round(fx)) + pad_from
        x1 = int(round(fx + fw)) - pad_to
        for xx in range(x0, x1):
            out.append((xx, int(round(fy)), d.rgba_at(xx, int(round(fy)))))
    else:
        for yy in range(y0, y1):
            out.append((x, yy, d.rgba_at(x, yy)))
    return out


def strongest(pixels):
    return max(pixels, key=lambda p: p[2][3]) if pixels else (0, 0, (0, 0, 0, 0))


def hexof(rgb):
    return "#%02x%02x%02x" % (rgb[0], rgb[1], rgb[2])


def delta(a, b):
    return max(abs(a[i] - b[i]) for i in range(3))


def token(name):
    return H.rgb(H.TOKENS[name])


def composite_window(x, y, w, h, color="#667788"):
    """一块不透明的置顶窗，用来「压」边框（验收 6）。"""
    win = H.LayeredWindow(x, y, w, h)
    d = win.dib
    d.clear()
    g = ctypes.c_void_p()
    H.gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g))
    H.gp().GdipFillRectangle(g, H.brush(H.argb(255, color)), 0.0, 0.0, float(w), float(h))
    H.gp().GdipDeleteGraphics(g)
    win.present()
    return win


def pump(app, root, secs, hook=None):
    """主线程泵：既 update Tk 又推进渲染。Tk 死了也继续跑（验收 2 要用）。"""
    t_end = time.time() + secs
    while time.time() < t_end:
        if root is not None:
            try:
                root.update()
            except Exception:
                root = None
        now = time.time()
        try:
            app.tick(now)
        except Exception:
            traceback.print_exc()
        if hook:
            hook(now)
        time.sleep(1 / 60.0)


def pump_until(app, root, cond, timeout=3.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return time.time() - t0
        pump(app, root, 1 / 60.0)
    return None


class Ctx(object):
    """一套靶子窗 + 一个 App。每条验收自建，互不串味。"""

    def __init__(self, title=TITLE, size=(520, 300), pos=(260, 200)):
        self.title = title
        self.pos = pos
        self.root = tk.Toplevel(_TK_ROOT)
        self.root.title(title)
        self.root.geometry("%dx%d+%d+%d" % (size[0], size[1], pos[0], pos[1]))
        self.root.configure(bg="#182231")
        self.root.update_idletasks()
        self.root.update()
        self.app = H.App(events=os.devnull, hold=HOLD, from_start=True)
        self.rect = self.win_rect()

    def win_rect(self):
        h = H.find_window(self.title, os.getpid())
        if not h:
            raise Fail("靶子窗找不到")
        r = H.RECT()
        H.user32.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r))
        return (r.left, r.top, r.right, r.bottom)

    def move(self, dx, dy):
        self.pos = (self.pos[0] + dx, self.pos[1] + dy)
        self.root.geometry("+%d+%d" % self.pos)
        self.root.update_idletasks()
        self.root.update()

    def frame(self, trace):
        return self.app.frames.get(trace)

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        for fr in list(self.app.frames.values()):
            if fr.win:
                fr.win.destroy()
        self.app.frames.clear()


def make_frame(model, rect=None):
    """不走 App，直接造一个渲染器（配时精确）。"""
    fr = H.FrameRenderer(model, hold=HOLD)
    fr.attach(rect or (300, 220, 900, 520))
    return fr


def hud_procs():
    """数**常驻**画框进程：python*.exe + hud_frame.py，且**不带 --events**。

    2026-12-13（fix-2 / review-2 m6）：原来只认 `Name='python.exe'`，看不见
    pythonw.exe 起的常驻（常驻就是 pythonw 起的），读数恒偏小；而 `测试_常驻.py`
    与 `静置采样.py` 都认 `python*`，三处口径不一致。
    同时排除 `--events` 子进程：那是本文件 t07 / 端到端自己起的一次性画框进程，
    它活着时不能算进「常驻进程数」（review-2 C1 的同一件事）。
    这个数在本文件里只作 detail 记录，不当判据（判据看本进程的框）。
    """
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%.exe'\" | "
             "Where-Object { $_.CommandLine -like '*hud_frame.py*' -and "
             "$_.CommandLine -notlike '*--events*' }).Count"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=40).stdout
        return int((out or "0").strip() or 0)
    except Exception:
        return None


def task_total():
    try:
        out = subprocess.run(["tasklist", "/fi", "imagename eq python.exe", "/nh"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=20).stdout or ""
    except Exception:
        return None
    return len([l for l in out.splitlines() if l.strip()])


# ── 1 字段忠实 ──────────────────────────────────────────────────────────────
def t01(ctx):
    """三条假事件：字段逐项相等；unknown 不许渲染成绿。"""
    s = ev("tr-1", "start", seq=11)
    m = H.FrameModel(s)
    snap = m.snapshot()
    need(snap["phase"] == "start", "start 帧 phase 错：%r" % snap["phase"])
    need(snap["state"] is None, "start 帧 state 应为 None，实际 %r" % (snap["state"],))
    need(snap["ui_state"] == "scan", "start 帧应进 scanning，实际 %r" % snap["ui_state"])

    e_ok = ev("tr-2", "end", seq=12, state=True, ms=530, what="x")
    m_ok = H.FrameModel(ev("tr-2", "start", seq=12))
    m_ok.apply_end(e_ok)
    so = m_ok.snapshot()
    need(so["state"] is True, "end true 帧 state 应为 True")
    need(so["ui_state"] == "ok", "end true 应 ui_state=ok，实际 %r" % so["ui_state"])
    need(so["ms"] == 530, "ms 没透传：%r" % (so["ms"],))
    need(so["border"] == H.TOKENS["ok"], "ok 边框色不是 ok token：%r" % so["border"])

    # unknown：end 有，但没有 state
    e_un = {"seq": 13, "phase": "end", "verb": "click", "target": {"title": TITLE},
            "at": None, "gate": None, "why": "", "pid": os.getpid(),
            "trace": "tr-3", "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    m_un = H.FrameModel(ev("tr-3", "start", seq=13))
    m_un.apply_end(e_un)
    su = m_un.snapshot()
    need(su["state"] is None, "unknown 帧 state 必须还是 None（不许猜 False）：%r" % (su["state"],))
    need(su["ui_state"] != "ok", "unknown 帧被渲染成 ok 了")
    need(su["border"] != H.TOKENS["ok"], "unknown 帧边框是绿的：%r" % (su["border"],))

    fr = make_frame(m_un)
    fr.draw(time.time())
    px = strongest(border_pixels(fr))[2]
    need(delta(px, token("ok")) > 2,
         "unknown 帧真画成了绿（%s）" % hexof(px))
    fr.win.destroy()

    # at / gate 的透传（有就显示、没有就不显示）
    m_at = H.FrameModel(ev("tr-4", "start", seq=14))
    m_at.apply_end(ev("tr-4", "end", seq=14, state=True, at=[120, 340]))
    need(m_at.at == (120.0, 340.0), "at=[x,y] 没解出来：%r" % (m_at.at,))
    m_d = H.FrameModel(ev("tr-5", "start", seq=15))
    m_d.apply_end(ev("tr-5", "end", seq=15, state=True, at={"x": 7, "y": 9}))
    need(m_d.at == (7.0, 9.0), "at={x,y} 没解出来：%r" % (m_d.at,))
    m_n = H.FrameModel(ev("tr-6", "start", seq=16))
    m_n.apply_end(ev("tr-6", "end", seq=16, state=True, at=None))
    need(m_n.at is None, "at=null 被凑出坐标了：%r" % (m_n.at,))
    m_g = H.FrameModel(ev("tr-7", "start", seq=17, gate={"verdict": "pass", "ms": None}))
    need(m_g.gate_verdict == "pass", "gate 没透传：%r" % (m_g.gate_verdict,))
    m_ng = H.FrameModel(ev("tr-8", "start", seq=18))
    need(m_ng.gate is None and m_ng.gate_verdict is None, "gate=null 被塞了默认值")
    return "3 条假事件字段逐项相等；unknown 保持 None 且不绿；at/gate 有才显示"


# ── 2 跟随目标 ──────────────────────────────────────────────────────────────
def t02(ctx):
    """目标移动 → 边框跟着走 ≤2px；目标消失 → 100ms 内撤框。"""
    c = Ctx()
    tr = "tr-follow"
    c.app.feed(ev(tr, "start", seq=21))
    pump(c.app, c.root, 0.20)
    fr = c.frame(tr)
    need(fr is not None and fr.win is not None, "边框没起来")

    r0 = fr.win.rect()
    t0 = c.rect
    d_frame = (r0[0] - t0[0], r0[1] - t0[1])

    c.move(70, 45)
    t1 = c.win_rect()
    pump(c.app, c.root, 0.35)
    r1 = fr.win.rect()
    d_target = (t1[0] - t0[0], t1[1] - t0[1])
    need(abs(d_target[0]) + abs(d_target[1]) > 20, "靶子没真动（%r）" % (d_target,))
    off = (abs((r1[0] - t1[0]) - d_frame[0]), abs((r1[1] - t1[1]) - d_frame[1]))
    need(max(off) <= 2, "跟随偏差 %r px > 2" % (off,))

    # 目标消失
    c.root.destroy()
    c.root = None
    t_kill = time.time()
    t_gone = pump_until(c.app, None, lambda: c.frame(tr) is None, timeout=1.0)
    need(t_gone is not None, "目标消失 1s 后边框还在")
    need(t_gone <= 0.1 + 1 / 30.0, "撤框用了 %.0fms（>100ms）" % (t_gone * 1000))
    need(c.app.stop is False, "撤框后进程状态异常")
    return "移动 70,45 → 边框偏差 %r px；目标消失 %.0fms 撤框" % (off, t_gone * 1000)


# ── 3 三态 ──────────────────────────────────────────────────────────────────
def t03(ctx):
    """scanning → accent 底光 + 流光在走；ok → 绿 + 落点脉冲；err → 红闪一次 + 叉 + 胶囊。"""
    out = []

    # scanning
    m = H.FrameModel(ev("tr-s", "start", seq=31))
    fr = make_frame(m)
    t = time.time()
    fr.draw(t)
    px = strongest(border_pixels(fr))[2]
    need(delta(px, token("accent")) <= 2,
         "定位中底光颜色 %s ≠ accent %s" % (hexof(px), H.TOKENS["accent"]))
    a = px[3]
    need(70 <= a <= 105, "底光 alpha %d 不是 0.34（86±19）" % a)
    out.append("底光 %s alpha %d" % (hexof(px), a))

    d0 = fr.win.dib
    head0 = _flow_head(d0, fr)
    fr.t_state = t - 0.5
    fr.draw(t + 0.5)
    head1 = _flow_head(d0, fr)
    moved = abs(head1 - head0)
    need(moved > 15, "流光没在走（头部位置变化 %.1fpx）" % moved)
    out.append("流光头部移动 %.0fpx/0.5s" % moved)

    # ok
    m2 = H.FrameModel(ev("tr-o", "start", seq=32))
    m2.apply_end(ev("tr-o", "end", seq=32, state=True, at=[520, 380], ms=640))
    m2.progress = (4, 8)
    fr2 = make_frame(m2, rect=(300, 220, 900, 520))
    fr2.t_state = time.time() - 0.9          # 躲开 0.5s 的整框变亮，取稳定态
    fr2.draw(time.time())
    px2 = strongest(border_pixels(fr2))[2]
    need(delta(px2, token("ok")) <= 2,
         "已点中边框 %s ≠ ok %s" % (hexof(px2), H.TOKENS["ok"]))
    out.append("已点中 %s" % hexof(px2))
    land = fr2.land_local()
    need(land is not None, "ok 帧没算落点")
    ring = _count_ring(fr2, land, 4, 30, token("accent"))
    need(ring > 12, "落点没有脉冲圈（命中 %d 像素）" % ring)
    out.append("落点脉冲 %d 像素" % ring)

    # err：红闪只一次
    m3 = H.FrameModel(ev("tr-e", "start", seq=33))
    m3.apply_end(ev("tr-e", "end", seq=33, state=False, why="no_effect",
                    at=[520, 380], ms=610))
    m3.progress = (1, 8)
    m3.retry, m3.retry_max = 1, 3
    fr3 = make_frame(m3)
    t3 = time.time()
    fr3.mark_end(t3)
    for i in range(60):
        fr3.draw(t3 + i * 0.033)
    px3 = strongest(border_pixels(fr3))[2]
    need(delta(px3, token("err")) <= 2,
         "没点上边框 %s ≠ err %s" % (hexof(px3), H.TOKENS["err"]))
    need(len(fr3.flash_starts) == 1, "红闪发生了 %d 次（必须只 1 次）" % len(fr3.flash_starts))
    out.append("红闪 %d 次" % len(fr3.flash_starts))

    land3 = fr3.land_local()
    cross = _count_cross(fr3, land3, token("err"))
    need(cross > 10, "落点没有红叉（命中 %d 像素）" % cross)
    head, meta = fr3.capsule_parts()
    need("no_effect" in head, "原因胶囊没写原因：%r" % head)
    need("重试 1/3" in head, "原因胶囊没写重试次数：%r" % head)
    out.append("胶囊 %r" % head)
    for f in (fr, fr2, fr3):
        f.win.destroy()
    return "；".join(out)


def _flow_head(dib, fr):
    """流光头部：沿上边找 alpha 最大的位置（返回相对 x）。"""
    fx, fy, fw, fh = fr._frame_box()
    best, bx = -1, 0
    for x in range(int(fx) + 2, int(fx + fw) - 2):
        a = dib.rgba_at(x, int(fy))[3]
        if a > best:
            best, bx = a, x
    return bx


def _count_ring(fr, center, r0, r1, rgb):
    cx, cy = center
    d = fr.win.dib
    n = 0
    for rr in range(r0, r1):
        for k in range(0, 360, 6):
            x = int(cx + rr * __import__("math").cos(k * 3.14159 / 180))
            y = int(cy + rr * __import__("math").sin(k * 3.14159 / 180))
            px = d.rgba_at(x, y)
            if px[3] > 25 and delta(px, rgb) <= 8:
                n += 1
    return n


def _count_cross(fr, center, rgb):
    cx, cy = center
    d = fr.win.dib
    n = 0
    for i in range(-12, 13):
        for (x, y) in ((cx + i, cy + i), (cx + i, cy - i)):
            px = d.rgba_at(int(x), int(y))
            if px[3] > 25 and delta(px, rgb) <= 8:
                n += 1
    return n


# ── 4 时序归零 ──────────────────────────────────────────────────────────────
def t04(ctx):
    """1.2s 保持 + 淡出，2s 内**本次 trace 起的框**回基线。

    2026-12-13（fix-2 / review-2 m1）：原来拿 `len(frame_windows())` 比全局窗口数，
    而 GagaHudFrame 这个类名别的节点也在用（本机实测有 `_私有HUD_rss400.py` 在跑），
    谁的探针窗什么时候起落全看我跑的时候别人在干什么 —— 首跑 19/20、复跑 20/20，
    判据不幂等。改成只数**本进程**的框（own_windows），且只要求「这次 trace 起的框
    在 2s 内全没了」：基线之外本来就在的框不参与断言。
    """
    base_own = set(own_windows())
    base_proc = hud_procs()          # 只作 detail 记录，不再当判据（全局进程数会因别人起伏）
    c = Ctx(size=(460, 260), pos=(300, 240))
    tr = "tr-time"
    c.app.feed(ev(tr, "start", seq=41))
    pump(c.app, c.root, 0.25)
    fr = c.frame(tr)
    need(fr is not None, "边框没起来")
    c.app.feed(ev(tr, "end", seq=41, state=True, at=[400, 320], ms=500))
    t_end = time.time()

    pump(c.app, c.root, 1.0)
    need(c.frame(tr) is not None, "1.0s 就撤了（应当保持 %.1fs）" % HOLD)
    pump(c.app, c.root, 0.35)
    need(c.frame(tr) is not None, "1.15s 就撤了（还没到 %.1fs）" % HOLD)

    t_gone = pump_until(c.app, c.root, lambda: c.frame(tr) is None, timeout=2.0)
    need(t_gone is not None, "end 后 2.35s 边框还在")
    total = time.time() - t_end
    need(total <= 2.0, "从 end 到归零用了 %.2fs（>2s）" % total)

    time.sleep(0.1)
    live = set(own_windows())
    extra = live - base_own
    need(not extra,
         "本进程的框没归零：多出来 %r（本进程 %d → %d）" % (extra, len(base_own), len(live)))
    t_proc = hud_procs()
    c.close()
    return "end 后 %.2fs 归零；本进程框 %d→%d（多出 0），渲染进程 %s→%s（仅记录）" % (
        total, len(base_own), len(live), base_proc, t_proc)


# ── 5 不吃点击 / 不抢焦点 ───────────────────────────────────────────────────
def t05(ctx):
    c = Ctx(size=(420, 240), pos=(320, 260))
    # 先把前台还给靶子，模拟「她正在用某个窗口」
    try:
        H.user32.SetForegroundWindow(ctypes.c_void_p(
            H.find_window(c.title, os.getpid())))
    except Exception:
        pass
    pump(c.app, c.root, 0.05)
    fg0 = int(H.user32.GetForegroundWindow() or 0)

    tr = "tr-hit"
    c.app.feed(ev(tr, "start", seq=51))
    pump(c.app, c.root, 0.25)
    fr = c.frame(tr)
    need(fr is not None and fr.win is not None, "边框没起来")

    ex = fr.win.exstyle()
    need(ex & 0x00000020, "缺 WS_EX_TRANSPARENT（exstyle=0x%08x）" % ex)
    need(ex & 0x08000000, "缺 WS_EX_LAYERED（0x%08x）" % ex)
    need(ex & 0x00000080, "缺 WS_EX_TOOLWINDOW（会进 Alt-Tab）0x%08x" % ex)
    need(ex & 0x00000008, "缺 WS_EX_TOPMOST（0x%08x）" % ex)

    fg1 = int(H.user32.GetForegroundWindow() or 0)
    need(fg0 == fg1, "前台被抢了：%d → %d" % (fg0, fg1))
    cls = H.user32.WindowFromPoint  # noqa: F841  （仅确认接口在，不真点）
    c.close()
    return "exstyle=0x%08x（TRANSPARENT|LAYERED|TOOLWINDOW|TOPMOST）；前台 %d 未变" % (ex, fg0)


# ── 6 被盖住能回来 ──────────────────────────────────────────────────────────
def t06(ctx):
    c = Ctx(size=(420, 240), pos=(340, 280))
    tr = "tr-top"
    c.app.feed(ev(tr, "start", seq=61))
    pump(c.app, c.root, 0.2)
    fr = c.frame(tr)
    need(fr is not None, "边框没起来")
    x0, y0, x1, y1 = fr.win.rect()
    blocker = composite_window(x0 + 40, y0 + 40, 260, 160)
    zi_frame = z_index(fr.win.hwnd)
    zi_block = z_index(blocker.hwnd)
    need(zi_block < zi_frame, "前置条件没成：压窗没在上面")

    t = pump_until(c.app, c.root,
                   lambda: (z_index(fr.win.hwnd) or 9999) < (z_index(blocker.hwnd) or 9999),
                   timeout=1.0)
    need(t is not None, "被压住 1s 内没回到上面")
    blocker.destroy()
    c.close()
    return "被压住后 %.0fms 回到上层" % (t * 1000)


# ── 7 坏了不连累 ────────────────────────────────────────────────────────────
def t07(ctx):
    """kill 渲染进程后跑 --dry：返回码与没有渲染时相同，事件流没被动过。"""
    tmp_ev = os.path.join(TMP, "验收7_事件流.jsonl")
    os.makedirs(TMP, exist_ok=True)
    with open(tmp_ev, "w", encoding="utf-8") as f:
        f.write(json.dumps(ev("tr-r", "start", seq=71), ensure_ascii=False) + "\n")
        f.write(json.dumps(ev("tr-r", "end", seq=71, state=True), ensure_ascii=False) + "\n")
    before = hashlib.sha256(open(tmp_ev, "rb").read()).hexdigest()

    def dry():
        p = subprocess.run([sys.executable, os.path.join(HERE, "hud_frame.py"),
                            "--dry", "--events", tmp_ev],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60)
        return p.returncode, (p.stdout or "").strip()

    rc0, out0 = dry()
    need(rc0 == 0, "--dry 自己就挂了 rc=%d %s" % (rc0, out0))

    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "hud_frame.py"),
                             "--events", tmp_ev, "--from-start"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.6)
    alive = proc.poll() is None
    proc.kill()
    proc.wait(timeout=10)
    need(alive, "渲染进程还没撑到被 kill 就自己退了")

    rc1, out1 = dry()
    need(rc1 == rc0, "kill 渲染后 --dry 返回码变了：%d → %d（%s）" % (rc0, rc1, out1))
    after = hashlib.sha256(open(tmp_ev, "rb").read()).hexdigest()
    need(before == after, "事件流被写了（hash 变了）")
    return "kill 渲染进程前后 --dry 均为 rc=%d；事件流 hash 未变" % rc0


# ── 8 视觉对照 ──────────────────────────────────────────────────────────────
def t08(ctx):
    """三张真机截图与参照并排；accent/ok/err 取色误差 ≤2/255。"""
    shots = {}
    for st in ("scan", "ok", "err"):
        p = os.path.join(DELIVERY, "脊髓-可视化-边框-%s-20261212.png" % st)
        need(os.path.exists(p), "缺截图 %s（先跑 --demo %s）" % (p, st))
        shots[st] = p

    # 取色：直接在渲染出来的 DIB 上量（避免桌面颜色混进来）
    got = {}
    m = H.FrameModel(ev("tr-c1", "start", seq=81))
    fr = make_frame(m)
    fr.draw(time.time())
    got["scan"] = list(strongest(border_pixels(fr))[2][:3])
    fr.win.destroy()

    m2 = H.FrameModel(ev("tr-c2", "start", seq=82))
    m2.apply_end(ev("tr-c2", "end", seq=82, state=True))
    fr = make_frame(m2)
    fr.t_state = time.time() - 1.0
    fr.draw(time.time())
    got["ok"] = list(strongest(border_pixels(fr))[2][:3])
    fr.win.destroy()

    m3 = H.FrameModel(ev("tr-c3", "start", seq=83))
    m3.apply_end(ev("tr-c3", "end", seq=83, state=False, why="no_effect"))
    fr = make_frame(m3)
    fr.mark_end(time.time())
    fr.draw(time.time() + 1.0)
    got["err"] = list(strongest(border_pixels(fr))[2][:3])
    fr.win.destroy()

    want = {"scan": token("accent"), "ok": token("ok"), "err": token("err")}
    tname = {"scan": "accent", "ok": "ok", "err": "err"}
    bad = []
    for st in ("scan", "ok", "err"):
        d = delta(got[st], want[st])
        if d > 2:
            bad.append("%s: 实测 %s vs 应当 %s，最大差 %d" % (
                st, hexof(got[st]), H.TOKENS[tname[st]], d))
    need(not bad, "；".join(bad))

    ref = os.path.join(DELIVERY, "脊髓-可视化-A边框-20261212.png")
    side = _side_by_side(ref, shots)
    _write_report(got, want, side, ref)
    return "accent/ok/err 与 token 的最大通道差 %d；对照图 %s" % (
        max(delta(got[k], want[k]) for k in got), side)


def _side_by_side(ref, shots):
    from PIL import Image, ImageDraw
    rows = []
    if os.path.exists(ref):
        rows.append(("参照  脊髓-可视化-A边框-20261212.png", ref))
    rows += [("真机  %s" % k, v) for k, v in shots.items()]
    W = 900
    imgs = []
    for label, p in rows:
        im = Image.open(p).convert("RGB")
        h = int(im.height * W / float(im.width))
        imgs.append((label, im.resize((W, h), Image.LANCZOS)))
    pad, bar = 14, 22
    total = sum(im.height + bar + pad for _, im in imgs) + pad
    canvas = Image.new("RGB", (W + 2 * pad, total), (8, 12, 20))
    dr = ImageDraw.Draw(canvas)
    y = pad
    for label, im in imgs:
        dr.text((pad + 2, y + 5), label, fill=(160, 180, 210))
        y += bar
        canvas.paste(im, (pad, y))
        y += im.height + pad
    out = os.path.join(DELIVERY, "脊髓-可视化-边框-对照-20261212.png")
    os.makedirs(DELIVERY, exist_ok=True)
    canvas.save(out)
    return out


def _write_report(got, want, side, ref):
    lines = ["# 视觉对照（自动生成 by 测试_hud.py 第 8 条）", "",
             "| 态 | 实测 | 应当 | 最大通道差 |", "| --- | --- | --- | --- |"]
    for st in ("scan", "ok", "err"):
        lines.append("| %s | %s | %s | %d |" % (
            st, hexof(got[st]), hexof(want[st]), delta(got[st], want[st])))
    lines += ["", "对照图：%s" % side, "参照图：%s" % ref, "",
              "## 故意差异（不是漏做）",
              "1. 参照图里那扇模拟窗口（`#182231` 底、三圆点标题栏、灰方块）是**图例**，真产物不画窗口底色，只画边框、进度、胶囊、落点。",
              "2. 参照图胶囊右侧的 meta（`L1w → cdp ｜ 闸门 passed · 6.4s`）里的耗时与链路，真产物只写事件里真有的字段：没有 `ms` 就不写，没有 `gate` 就不写。",
              "3. 参照图的进度是整条线；这里按 spec 拆成一格一关的 2px 短线（已过关卡/总关卡，不写百分比），密度是同一条线。",
              "4. 参照图动效里红闪是 infinite；这里按 spec 只闪一次。"]
    p = os.path.join(DELIVERY, "视觉对照报告.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ── 9 变异档 ────────────────────────────────────────────────────────────────
def t09(ctx):
    """正常档下：变异开关必须是关的，否则后面的红都不算数。"""
    need(H.MUTATION == "", "当前带变异跑（HUD_FRAME_MUTATION=%r），这不是正常档" % H.MUTATION)
    return "正常档 MUTATION=''"


# ── 10 前置：脊髓统.py 只许「已知改动的精确行集合」 ─────────────────────────
NODE_FIX_START = "2026-12-13 01:35:00"   # 节点 ce405c93 开工时刻（基线只认它之前的快照）
_SPINE_GATE = os.path.join(HERE, "脊髓统_门禁_已知改动.json")
# 不许回来的旧写法（C4 病灶 + review-2 m4 点名的语义等价写法）：留着它就是把默认 verb
# 当读数，或者用另一种写法把同一件事做回去。字面比对，出现即红。
_SPINE_FORBIDDEN = (
    'd.setdefault("layer", "verb")',
    'd["layer"] = "verb"',
    "d['layer'] = 'verb'",
    'if _lay in (None, "") and "ok" in data',
    '(d.get("layer") or "verb")',
    'data.get("layer") or "verb"',
    # 2026-12-13（fix-3 / review-3 C2）：「动词名当层」不止 verb 一个写法。act 的回执
    # （脊髓统.py 的 target_missing 分支）直接写 "layer": "act"，旧折叠只认 verb → 账本里
    # 冒出「层级 act」。下面三条钉住同一族的默认值写法；第四条钉住折叠条件退回旧形
    # （verb 分支成最后一条 elif、后面直接 except）——真层名 ocr/template/L1 不受影响。
    'd.setdefault("layer", "act")',
    'd["layer"] = "act"',
    "d['layer'] = 'act'",
    '(d.get("layer") or "act")',
    'layer_default") and _lay == "verb":\n                    _lay = None\n        except Exception:',
)


def _spine_baseline():
    """节点开工前最近的一份 .rollback 快照（只用来跟当前 脊髓统.py 逐行比）。"""
    rb = os.path.join(ROOT, "工具", "界面反射", ".rollback")
    if not os.path.isdir(rb):
        return None
    cut = time.mktime(time.strptime(NODE_FIX_START, "%Y-%m-%d %H:%M:%S"))
    best = None
    for name in os.listdir(rb):
        p = os.path.join(rb, name, "files", "工具", "界面反射", "脊髓统.py")
        if not os.path.isfile(p) or os.path.getmtime(p) > cut:
            continue
        if best is None or os.path.getmtime(p) > os.path.getmtime(best[1]):
            best = (name, p)
    return best


def _spine_spans(lines):
    """登记过的函数在给定文件里的 [起, 止] 行号（1-based；认缩进，兼容类内方法）。"""
    out = {}
    for name in ("_ev_emit", "_ev_note_gate", "trace_end", "_receipt_wrap",
                 "run_motor", "_spawn_hud"):
        head = "def %s(" % name
        start = ind = None
        for i, l in enumerate(lines, 1):
            s = l.strip()
            if start is None:
                if s.startswith(head):
                    start, ind = i, len(l) - len(l.lstrip())
                continue
            if not s:
                continue
            cur_ind = len(l) - len(l.lstrip())
            if cur_ind <= ind:
                out[name] = (start, i - 1)
                break
        else:
            if start is not None:
                out[name] = (start, len(lines))
    return out


def _spine_diff(old, cur):
    """基线→当前的改动块（op / 两侧行号 / 两侧原文，逐字）。"""
    import difflib
    sm = difflib.SequenceMatcher(None, old, cur, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append({"op": tag, "a": [i1 + 1, i2], "b": [j1 + 1, j2],
                    "old": old[i1:i2], "new": cur[j1:j2]})
    return out


def _spine_gate_load():
    need(os.path.isfile(_SPINE_GATE),
         "门禁冻结文件不在：%s（人工确认后跑 eye-test\\脊髓统门禁_冻结.py --write）"
         % _SPINE_GATE)
    try:
        g = json.load(open(_SPINE_GATE, encoding="utf-8"))
    except Exception as e:
        raise Fail("门禁冻结文件读不动：%s（%s）" % (_SPINE_GATE, e))
    need(isinstance(g, dict) and g.get("schema") == "spine-gate/1",
         "门禁冻结文件的 schema 不对：%r" % (g.get("schema") if isinstance(g, dict) else g))
    return g


def t10_spine(ctx):
    """脊髓统.py 门禁：以开工前基线为对照，只允许「已冻结的精确改动行集合」通过。

    2026-12-13（fix-2 / review-2 C6）：旧实现按**函数区间放行 + 关键词子串放行**——
    新增行只要落在那六个函数里、或行里带 "layer"/"perf_counter" 之类字样就放行。
    结果：run_motor 函数体里插任意一行也绿；把 layer 旧写法改成 `(d.get("layer") or "verb")`
    这种语义等价写法也绿。那不是门禁，是装饰。

    现在的判据是**行级精确集合**（三道，互相独立）：
      ① 病灶正字面不许出现（含语义等价写法）；
      ② 基线→当前的每一处改动（op + 两侧行号 + 两侧原文，逐字）都必须与冻结文件
         `eye-test/脊髓统_门禁_已知改动.json` 里的那一条完全相同——多一行、少一行、
         同一行换了写法，全红，并指名第几处、哪一行原文对不上；
      ③ 六个登记函数的函数体 sha256 必须等于冻结值（函数体里塞一行也跑不掉，
         哪怕那行文本碰巧与冻结清单同形）。
    基线身份本身也核：sha256/行数对不上就红（说明参照物换了，比下去没意义）。
    """
    cur_p = os.path.join(ROOT, "工具", "界面反射", "脊髓统.py")
    src = open(cur_p, encoding="utf-8", errors="replace").read()
    cur = src.splitlines()
    for bad in _SPINE_FORBIDDEN:
        need(bad not in src, "脊髓统.py 里 C4/m4 的旧写法又回来了：%r" % bad)
    g = _spine_gate_load()
    base = _spine_baseline()
    need(base is not None,
         "找不到 %s 之前的 .rollback 快照，没法跟基线比" % NODE_FIX_START)
    old = open(base[1], encoding="utf-8", errors="replace").read().splitlines()
    old_sha = hashlib.sha256("\n".join(old).encode("utf-8")).hexdigest()
    need(old_sha == g["baseline"]["sha256"] and len(old) == g["baseline"]["lines"],
         "参照物换了：现在取到的基线 %s 是 %d 行 sha=%s…，冻结的是 %d 行 sha=%s…"
         % (base[0], len(old), old_sha[:12], g["baseline"]["lines"],
            g["baseline"]["sha256"][:12]))

    diffs = _spine_diff(old, cur)
    frozen = g["changes"]
    if len(diffs) != len(frozen):
        # 多/少一块：定位到「第几块起对不上」，把那块的原文打出来，让人一眼看到插进去的是什么
        k = 0
        while k < min(len(diffs), len(frozen)) and diffs[k] == frozen[k]:
            k += 1
        now_k = diffs[k] if k < len(diffs) else None
        want_k = frozen[k] if k < len(frozen) else None
        raise Fail("脊髓统.py 改动块数对不上：现在 %d 块（+%d/-%d 行），冻结 %d 块"
                   "（+%d/-%d 行）；第 %d 块起对不上 —— 现在 %r，冻结 %r"
                   "。若这处改动是**有意的**：跑 `python eye-test\\脊髓统门禁_冻结.py` 预览"
                   "全部 diff（不写文件），确认只有预期改动后加 `--write` 重冻结"
                   % (len(diffs), sum(len(c["new"]) for c in diffs),
                      sum(len(c["old"]) for c in diffs), len(frozen),
                      sum(len(c["new"]) for c in frozen), sum(len(c["old"]) for c in frozen),
                      k + 1, now_k, want_k))
    for k, (now, want) in enumerate(zip(diffs, frozen), 1):
        for key in ("op", "a", "b", "old", "new"):
            if now[key] != want[key]:
                raise Fail("第 %d 处改动与冻结清单不一致（%s）：现在 %r @基线%s当前%s，"
                           "冻结 %r —— 清单只认逐字相同的行集合"
                           % (k, key, now[key], now["a"], now["b"], want[key]))

    spans = _spine_spans(cur)
    for name, want in g["span_sha"].items():
        need(name in spans, "登记的落点函数不见了：%s" % name)
        a, b = spans[name]
        got = hashlib.sha256("\n".join(cur[a - 1:b]).encode("utf-8")).hexdigest()
        need(got == want, "函数体被改动了：%s（当前第 %d-%d 行，sha=%s… ≠ 冻结 %s…）"
             % (name, a, b, got[:12], want[:12]))
    return ("脊髓统.py 门禁：相对 %s 共 %d 处改动与冻结清单逐字一致（+%d/-%d 行），"
            "%d 个函数体 sha 一致，病灶写法 0 命中"
            % (g["baseline"]["pick"], len(diffs),
               sum(len(c["new"]) for c in diffs), sum(len(c["old"]) for c in diffs),
               len(g["span_sha"])))


# ── 10 回归 ─────────────────────────────────────────────────────────────────
def t10(ctx, full=False):
    """不新增回归失败：红线文件没被碰 + 我的落点只有两个新文件 +（--全量）回归失败集合不变。

    不去比整棵树的 git status —— 这台机器上别的会话一直在写同一个仓库，
    那样的判据会把别人的改动算到我头上（也不住嘴地红）。

    fix-1/C2：脊髓统.py 由 spec「落点」明确授权给本节点，已从红线名单移出；它的改动面改由
    t10_spine 核（fix-2/C6：不再是「函数区间+关键词放行」，而是与冻结清单逐行逐字比对 +
    函数体 sha256 + 病灶正字面，多一行少一行改个写法都红）。"""
    session_start = time.mktime(time.strptime(SESSION_START, "%Y-%m-%d %H:%M:%S"))
    protected = [
        os.path.join(ROOT, "工具", "界面反射", "hud", "hud.py"),
        os.path.join(HERE, "hud_cursor.py"),
    ]
    spine_note = t10_spine(ctx)
    # mtime 只能说明「有人写过」，说明不了是谁 —— 这台机器上脊髓统.py 正被别的会话天天改
    # （2026-12-12 12:55 它 +129 行就是在别人手里动的）。所以 newer-mtime 只当线索，
    # 再分三类看 diff 的新增行：
    #   ① 逐行都在 _接脊髓.py 打出来的补丁文本里 → applier 打的那块（红线允许的唯一写法）；
    #   ② 不在补丁文本里、带我的落点标记 → 我手改了；红。
    #   ③ 不在补丁文本里、也不带我的词 → 外部会话写的，照实记账但不算我头上。
    patch_lines = set()
    try:
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location(
            "_jsh", os.path.join(ROOT, "工具", "界面反射", "hud", "_接脊髓.py"))
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        for _c in (_m.BLOCK, _m.START_NEW):
            for _l in _c.splitlines():
                patch_lines.add(_l.rstrip())
    except Exception:
        pass
    mine_marks = ("hud_frame", "测试_hud", "_接脊髓", "GagaHudFrame", "cap_inside")
    touched, external = [], []
    for p in protected:
        if not os.path.exists(p) or os.path.getmtime(p) <= session_start:
            continue
        rel = os.path.relpath(p, ROOT)
        stamp = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(p)))
        q = subprocess.run(["git", "diff", "-U0", "--", rel], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=60, cwd=ROOT)
        added = [l for l in (q.stdout or "").splitlines()
                 if l.startswith("+") and not l.startswith("+++")]
        excess = [l for l in added if l[1:].rstrip() not in patch_lines]
        hits = [m for m in mine_marks if any(m in l for l in excess)]
        if hits:
            touched.append("%s（mtime %s，手改的痕迹 %r）" % (rel, stamp, hits))
        elif excess:
            external.append("%s（mtime %s，外部写入 %d 行、无我的标记）"
                            % (rel, stamp, len(excess)))
        elif added:
            external.append("%s（mtime %s，只有 applier 打的那块 %d 行，无手改）"
                            % (rel, stamp, len(added)))
    need(not touched, "红线文件被我改了：%r" % (touched,))

    # 事件流一直在被脊髓服务追加，mtime 说明不了谁写的；改看渲染器只有只读打开
    src = open(os.path.join(HERE, "hud_frame.py"), encoding="utf-8").read()
    for i, line in enumerate(src.splitlines(), 1):
        if "open(" in line and ("self.events" in line or "events_path" in line):
            need('"rb"' in line or "'rb'" in line,
                 "hud_frame.py:%d 用了非只读方式开事件流：%s" % (i, line.strip()))

    p = subprocess.run(["git", "status", "--porcelain", "--", "eye-test"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60, cwd=ROOT)
    lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
    modified = [l for l in lines if not l.startswith("??")]
    need(not modified, "eye-test 里有被改的旧文件：%r" % (modified,))

    if full:
        reg = os.path.join(ROOT, "工具", "界面反射", "回归.py")
        need(os.path.exists(reg), "回归.py 不在")
        q = subprocess.run([sys.executable, reg, "--ci"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=1800, cwd=ROOT)
        tail = [l for l in (q.stdout or "").strip().splitlines() if l.strip()]
        need(bool(tail), "回归没有输出")
        try:
            summary = json.loads(tail[-1])
        except Exception:
            summary = {"raw": tail[-1]}
        fails = set(summary.get("fails") or [])
        new = sorted(fails - set(_baseline()))
        need(not new, "新增回归失败：%r" % (new,))
        return "红线文件 0 处改动；%s；新增文件 %d 个；回归失败 %d 条，无新增" % (
            spine_note, len(lines), len(fails))
    note = ("；".join(external) + "，不是我改的") if external else "红线 2 个文件 mtime 早于开工"
    return "%s；%s；事件流只有 rb 打开；eye-test 内旧文件 %d 项被改" % (
        note, spine_note, len(modified))


def _git_base():
    """开工前的改动快照（`.tmp/验收10_git基线.txt`），只记 eye-test/ 以外的项。
    第一次跑时生成；之后任何 eye-test 以外的新条目都算我碰了不该碰的。"""
    p = os.path.join(TMP, "验收10_git基线.txt")
    if os.path.exists(p):
        return set(l for l in open(p, encoding="utf-8").read().splitlines() if l.strip())
    q = subprocess.run(["git", "status", "--porcelain"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=60, cwd=ROOT)
    keep = [l for l in (q.stdout or "").splitlines()
            if l.strip() and "eye-test/" not in l]
    os.makedirs(TMP, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(keep) + "\n")
    return set(keep)


def _baseline():
    p = os.path.join(TMP, "回归基线.json")
    if not os.path.exists(p):
        return []
    try:
        d = json.load(open(p, encoding="utf-8"))
        return d.get("fails") or []
    except Exception:
        return []


# ── 11 内侧 ─────────────────────────────────────────────────────────────────
# 2026-12-12 用户口径：这台机器上主窗**全是最大化**（DSH 主窗 GetWindowRect=(-11,-11,2571,1379)，
# 看得见的那块只有 (0,0,2560,1368)），框画在窗口外侧＝画到屏幕外，等于白做。
# 所以框线必须画在「看得见的窗口矩形」**内侧**，而且小到贴着边（0–4px）。
# 这条在把几何改回外侧（--变异 inset）时必须变红。
EDGE_BAND = 24          # 从窗口边往里扫多少像素去找那条线
EDGE_BAND_WIDE = 120    # 找不到时放宽再找一次，用来说清它到底跑到哪去了


def _maximized_window():
    """一台真·最大化窗口（优先她此刻在用的 DSH 主窗）。"""
    huds = set(frame_windows())
    best = None
    for hwnd, _cls in top_windows():
        if hwnd in huds:
            continue
        if not H.user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            continue
        if not H.user32.IsZoomed(ctypes.c_void_p(hwnd)):
            continue
        n = H.user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
        if n <= 0:
            continue
        buf = ctypes.create_unicode_buffer(n + 1)
        H.user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, n + 1)
        score = 0 if "深入优化脊髓企业级Agent" in buf.value else 1
        if best is None or score < best[0]:
            best = (score, int(hwnd), buf.value)
    return (best[1], best[2]) if best else (None, None)


def _line_at(fr, edge, band=EDGE_BAND, ref=None):
    """框线那一像素在**屏幕坐标**的落点、以及它离窗口边（ref）的内侧偏移。

    只看 DIB 里真画出来的像素（没画＝alpha 0），不看 `_frame_box()` 自报的坐标 ——
    否则「实现说自己在哪」变成替它自己作证。偏移以 ref（默认＝实现用的矩形，
    这条判据里传的是**看得见的窗口矩形**）最外一像素为 0：外侧 -11 表示落在窗外，
    +2 表示内侧 2px。
    """
    ref = ref or fr.rect
    d = fr.win.dib
    w = fr.rect[2] - fr.rect[0]
    h = fr.rect[3] - fr.rect[1]
    ox = fr.rect[0] - fr.win_rect[0]        # 窗口矩形左上角在 DIB 里的坐标（外扩时为正）
    oy = fr.rect[1] - fr.win_rect[1]

    def scan(cells):
        cells = [c for c in cells if c is not None]
        if not cells:
            return (0, 0)
        return max(cells, key=lambda c: c[1])

    if edge in ("left", "right"):
        ys = [oy + h * i // 8 for i in range(1, 8)]
        ys = [y for y in ys if 0 <= y < d.h]
        if edge == "left":
            xs = [ox + k for k in range(band)]
        else:
            xs = [ox + w - 1 - k for k in range(band)]
        cells = [(x, max(d.rgba_at(x, y)[3] for y in ys)) if 0 <= x < d.w else None
                 for x in xs]
        x, a = scan(cells)
        scr = fr.win_rect[0] + x          # DIB 原点就是框窗自己的左上角
        off = (scr - ref[0]) if edge == "left" else ((ref[2] - 1) - scr)
        return (off, a, ("x", scr))

    # 上下边：横向取三个点，躲开左下的胶囊
    xs = [ox + w * i // 4 for i in (2, 3, 4)]
    xs = [x for x in xs if 0 <= x < d.w]
    if edge == "top":
        ys = [oy + k for k in range(band)]
    else:
        ys = [oy + h - 1 - k for k in range(band)]
    cells = [(y, max(d.rgba_at(x, y)[3] for x in xs)) if 0 <= y < d.h else None
             for y in ys]
    y, a = scan(cells)
    scr = fr.win_rect[1] + y
    off = (scr - ref[1]) if edge == "top" else ((ref[3] - 1) - scr)
    return (off, a, ("y", scr))


def t11(ctx):
    """最大化窗口上，框线必须落在窗口矩形**内侧** 0–4px（外侧改内侧真的生效）。"""
    hwnd, title = _maximized_window()
    fallback = None
    try:
        if hwnd is None:      # 她要是把窗全还原了：拿验收靶自己最大化，几何一样真
            fallback = Ctx()
            fallback.root.state("zoomed")
            fallback.root.update_idletasks()
            fallback.root.update()
            hwnd = H.find_window(fallback.title, os.getpid())
            title = fallback.title
            need(hwnd, "连一个最大化窗口都造不出来，这条判据没法跑")
        need(bool(H.user32.IsZoomed(ctypes.c_void_p(hwnd))),
             "靶子窗不是最大化：%r" % title)

        vis = H.visible_rect(hwnd)
        raw = H.RECT()
        H.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(raw))
        raw = (raw.left, raw.top, raw.right, raw.bottom)

        before = len(frame_windows())
        tt = H.TargetTracker(title)
        r = tt.frame_rect()
        need(r, "TargetTracker.frame_rect() 没拿到矩形")

        m = H.FrameModel(ev("tr-inset", "start", seq=41))
        fr = H.FrameRenderer(m, hold=HOLD)
        fr.work_bottom = tt.work_bottom
        fr.attach(r)
        try:
            need(fr.win is not None, "框窗没起来")
            fr.draw(time.time())
            got = {}
            for e in ("left", "top", "right", "bottom"):
                g = _line_at(fr, e, ref=vis)
                if g[1] < 60:                 # 窗口边往里 24px 没线：放宽看它跑到哪去了
                    g = _line_at(fr, e, band=EDGE_BAND_WIDE, ref=vis)
                got[e] = g
        finally:
            if fr.win is not None:
                fr.win.destroy()
                fr.win = None
        need(len(frame_windows()) == before, "框窗没清干净（%d→%d）"
             % (before, len(frame_windows())))

        bad, good = [], []
        for e in ("left", "top", "right", "bottom"):
            off, a, src = got[e]
            if a < 60:
                bad.append("%s 边整片没框线（最亮 alpha %d）" % (e, a))
            elif not (0 <= off <= 4):
                bad.append("%s 边框线离窗口边 %+dpx（要内侧 0–4，窗外＝负）" % (e, off))
            else:
                good.append("%s %+d" % (e, off))
        need(not bad, "；".join(bad))

        # 把「外侧就是屏外」量化进报告：GetWindowRect 比看得见的框大多少
        out_l, out_t = vis[0] - raw[0], vis[1] - raw[1]
        out_r, out_b = raw[2] - vis[2], raw[3] - vis[3]
        return ("最大化窗 %r：可见框 %r / GetWindowRect %r（外侧不可见 %d,%d,%d,%d）"
                "→ 框线内侧偏移 %s" % (title[:20], vis, raw, out_l, out_t, out_r, out_b,
                                     ", ".join(good)))
    finally:
        if fallback is not None:
            fallback.close()


# ── 12 hwnd 优先（不许靠标题猜）─────────────────────────────────────────────
def _tmp_ev(name):
    p = os.path.join(TMP, name)
    os.makedirs(TMP, exist_ok=True)
    try:
        os.unlink(p)
    except OSError:
        pass
    with open(p, "wb"):
        pass
    return p


def _append(path, o):
    """真写盘：O_APPEND + write + fsync（跟脊髓写事件流一个手法）。"""
    b = (json.dumps(o, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_BINARY)
    try:
        os.write(fd, b)
        os.fsync(fd)
    finally:
        os.close(fd)


def _log_mark():
    try:
        return os.path.getsize(H.LOG_PATH)
    except OSError:
        return 0


def _log_since(mark):
    try:
        with open(H.LOG_PATH, "rb") as f:
            f.seek(mark)
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _top_probe(fr):
    """边框顶边中点那一像素：(alpha, rgb)。"""
    fx, fy, fw, fh = fr._frame_box()
    x = int(round(fx + fw / 2.0))
    y = int(round(fy))
    if fr.win is None:
        return 0, (0, 0, 0)
    rgba = fr.win.dib.rgba_at(x, y)
    return rgba[3], (rgba[0], rgba[1], rgba[2])


def t12(ctx):
    """hwnd 优先：假标题 + 真 hwnd 也贴得住；同 hwnd 换 rect 跟得上；null 才回落标题。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    tt_title = "验收靶·hwnd-12"
    c = Ctx(title=tt_title, size=(420, 280), pos=(320, 260))
    hwnd = H.find_window(tt_title, os.getpid())
    need(hwnd, "靶子窗找不到")
    path = _tmp_ev("ev_t12.jsonl")
    app = H.App(events=path, hold=HOLD, from_start=True)
    before = len(own_windows())
    try:
        vis0 = H.visible_rect(hwnd)
        raw0 = c.win_rect()
        fake = "绝不存在的窗口标题-H12"
        need(H.find_window(fake) is None, "假标题竟然能找到窗，判据前提不成立")
        _append(path, ev("tr-h12a", "start", seq=61,
                         target={"title": fake, "hwnd": hwnd,
                                 "rect": [raw0[0], raw0[1], raw0[2] - raw0[0],
                                          raw0[3] - raw0[1]]},
                         at=[raw0[0] + 60, raw0[1] + 70]))
        need(pump_until(app, None, lambda: app.frames.get("tr-h12a") is not None, 2.0) is not None,
             "给了 target_hwnd 也没起框（还在按标题找）")
        fr = app.frames["tr-h12a"]
        need(fr.tracker.hwnd == hwnd, "tracker 用的不是事件给的 hwnd：%r" % (fr.tracker.hwnd,))
        d0 = max(abs(fr.rect[i] - vis0[i]) for i in range(4))
        need(d0 <= 2, "按 hwnd 定位偏 %dpx（框 %r / 可见框 %r）" % (d0, fr.rect, vis0))
        need(fr.tracker.hint_ok in (True, None), "target_rect 与 GetWindowRect 对不上：%r"
             % (fr.tracker.rect_hint,))

        # 同一个 hwnd、第二条事件 rect 不同（窗真移动了）：框必须跟到新 rect
        c.move(110, 96)
        vis1 = H.visible_rect(hwnd)
        raw1 = c.win_rect()
        need(max(abs(vis1[i] - vis0[i]) for i in range(4)) >= 50, "靶子窗没真移动，判据无效")
        _append(path, ev("tr-h12b", "start", seq=62,
                         target={"title": fake, "hwnd": hwnd,
                                 "rect": [raw1[0], raw1[1], raw1[2] - raw1[0],
                                          raw1[3] - raw1[1]]}))

        def followed():
            f2 = app.frames.get("tr-h12a")
            return f2 is not None and max(abs(f2.rect[i] - vis1[i]) for i in range(4)) <= 2
        need(pump_until(app, None, followed, 2.0) is not None,
             "同 hwnd 换 rect 后框没跟上：%r 期望 %r"
             % ((app.frames.get("tr-h12a") or fr).rect, vis1))
        fr = app.frames["tr-h12a"]
        d1 = max(abs(fr.rect[i] - vis1[i]) for i in range(4))
        need(d1 <= 2, "换 rect 后偏 %dpx" % d1)

        # hwnd=null + 真标题 → 回落标题，不崩，日志留痕
        m2 = _log_mark()
        _append(path, {"seq": 63, "phase": "start", "verb": "click",
                       "target": {"title": tt_title}, "target_hwnd": None, "target_rect": None,
                       "at": None, "gate": None, "why": "", "pid": os.getpid(),
                       "trace": "tr-h12c", "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
        need(pump_until(app, None, lambda: app.frames.get("tr-h12c") is not None, 2.0) is not None,
             "hwnd=null 时没能按标题兜底")
        need("hwnd_fallback" in _log_since(m2), "回落标题却没写 hwnd_fallback 日志")

        # 假标题 + 没 hwnd → 什么都不许画（反证：真没在猜标题）
        _append(path, ev("tr-h12d", "start", seq=64, target={"title": fake}, target_hwnd=None))
        pump(app, None, 0.55)
        need(app.frames.get("tr-h12d") is None, "假标题无 hwnd 也起了框 —— 还在靠标题猜")
        st = settle_status(app, None)   # 状态条：动作结束后 1.5s 必须真销窗
        return ("hwnd=%d 假标题也能贴住：首帧偏 %dpx；移动 (±110,±96) 后偏 %dpx；"
                "null 回落日志命中；假标题+无 hwnd 不画；状态条 end 后 %.2fs 自销"
                % (hwnd, d0, d1, st))
    finally:
        app.close("test")
        c.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        need(len(own_windows()) <= before, "框窗没清干净（%d→%d）"
             % (before, len(own_windows())))


# ── 13 延迟（实测，不许推理）───────────────────────────────────────────────
def t13(ctx):
    """start 落盘→框出现、end 落盘→变色：中位 ≤150ms、最大 ≤300ms，20 轮实测。"""
    # 变异档里这一条必须**照常真跑**：色/保持/几何变异它测不了，但 slowpoll/pollslow
    # 是专门用来证明「判据跟着真实链路走」的，跳过就把自证链掐断了。
    if H.MUTATION and H.MUTATION not in ("slowpoll", "sp", "pollslow", "ps"):
        need(False, "当前带变异跑（%r），这条不测" % H.MUTATION)
    import queue
    import statistics
    import threading

    tt_title = "验收靶·延迟-13"
    c = Ctx(title=tt_title, size=(420, 280), pos=(360, 320))
    hwnd = H.find_window(tt_title, os.getpid())
    need(hwnd, "靶子窗找不到")
    path = _tmp_ev("ev_t13.jsonl")
    app = H.App(events=path, hold=HOLD, from_start=True)
    before = len(own_windows())
    q = queue.Queue()
    done = {}

    def writer():
        while True:
            item = q.get()
            if item is None:
                return
            tok, o = item
            _append(path, o)
            done[tok] = time.time()      # 记的是「已经落盘」的那一刻
    th = threading.Thread(target=writer, daemon=True)
    th.start()
    lat_start, lat_end = [], []
    try:
        for i in range(20):
            trace = "tr-lat-%02d" % i
            tok = ("s", i)
            q.put((tok, ev(trace, "start", seq=100 + i,
                           target={"title": tt_title, "hwnd": hwnd},
                           at=[c.pos[0] + 40, c.pos[1] + 40])))
            while tok not in done:
                time.sleep(0.0002)
            t0 = done[tok]
            hit = None
            while time.time() - t0 < 2.0:
                app.tick(time.time())
                fr = app.frames.get(trace)
                if fr is not None and fr.win is not None and _top_probe(fr)[0] > 40:
                    hit = time.time() - t0
                    break
                time.sleep(0.0005)
            need(hit is not None, "第 %d 轮 start 后 2s 没见到框线" % i)
            lat_start.append(hit * 1000.0)

            # 记下 scan 态那一像素：end 的判据是「这一像素变了」，不是「正好等于 ok token」
            # （ok 态前 0.28s 在打闪，颜色被 bright() 顶上去了，死磕 token 会把延迟量成 300ms）
            a_scan, col_scan = _top_probe(app.frames[trace])

            tok = ("e", i)
            q.put((tok, ev(trace, "end", seq=200 + i, state=True, ms=530,
                           target={"title": tt_title, "hwnd": hwnd},
                           at=[c.pos[0] + 40, c.pos[1] + 40])))
            while tok not in done:
                time.sleep(0.0002)
            t0 = done[tok]
            hit = None
            while time.time() - t0 < 2.0:
                app.tick(time.time())
                fr = app.frames.get(trace)
                if fr is not None and fr.win is not None:
                    a, col = _top_probe(fr)
                    if fr.state != "scan" and a >= 150 and delta(col, col_scan) > 25:
                        hit = time.time() - t0
                        break
                time.sleep(0.0005)
            need(hit is not None, "第 %d 轮 end 后 2s 边框没变色（scan=%s）"
                 % (i, hexof(col_scan)))
            lat_end.append(hit * 1000.0)

            fr = app.frames.pop(trace, None)
            if fr is not None and fr.win is not None:
                fr.win.destroy()
        q.put(None)

        ms = statistics.median(lat_start)
        me = statistics.median(lat_end)
        xs, xe = max(lat_start), max(lat_end)
        need(ms <= 150, "start 中位 %.0fms 超过阈值 150ms" % ms)
        need(xs <= 300, "start 最大 %.0fms 超过阈值 300ms" % xs)
        need(me <= 150, "end 中位 %.0fms 超过阈值 150ms" % me)
        need(xe <= 300, "end 最大 %.0fms 超过阈值 300ms" % xe)

        # 端到端（跨进程、真子进程、只跑一次）：真文件式事件流 → 真进程 → 出框
        e2e = _e2e_latency(tt_title, c)
        st = settle_status(app, None)   # 状态条：动作结束后 1.5s 必须真销窗
        return ("start 中位 %.0fms / 最大 %.0fms；end 中位 %.0fms / 最大 %.0fms（各 20 轮）；"
                "端到端（独立进程）%.0fms；状态条 end 后 %.2fs 自销"
                % (ms, xs, me, xe, e2e, st))
    finally:
        try:
            q.put(None)
        except Exception:
            pass
        app.close("test")
        c.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        need(len(own_windows()) <= before, "框窗没清干净（%d→%d）"
             % (before, len(own_windows())))


def _e2e_latency(title, c):
    """真子进程（python hud_frame.py --events 临时文件）→ 出框的墙钟延迟。"""
    path = _tmp_ev("ev_t13_e2e.jsonl")
    hwnd = H.find_window(title, os.getpid())
    before = set(frame_windows())
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "hud_frame.py"),
                          "--events", path, "--from-start"],
                         cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x08000000)      # CREATE_NO_WINDOW
    try:
        time.sleep(0.9)                                  # 让它起窗、进主循环
        t0 = time.time()
        _append(path, ev("tr-e2e", "start", seq=300,
                         target={"title": title, "hwnd": hwnd},
                         at=[c.pos[0] + 40, c.pos[1] + 40]))
        lat = None
        while time.time() - t0 < 3.0:
            new = [h for h in frame_windows() if h not in before]
            if new:
                lat = (time.time() - t0) * 1000.0
                break
            time.sleep(0.002)
        need(lat is not None, "端到端：独立进程 3s 内没出框")
        need(lat <= 300, "端到端延迟 %.0fms 超 300ms" % lat)
        return lat
    finally:
        try:
            p.terminate()
        except Exception:
            pass
        try:
            p.wait(timeout=6)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
        for _ in range(40):
            new = [h for h in frame_windows() if h not in before]
            if not new:
                break
            for h in new:
                H.user32.PostMessageW(ctypes.c_void_p(h), 0x0010, 0, 0)   # WM_CLOSE
            time.sleep(0.05)
        try:
            os.unlink(path)
        except OSError:
            pass


# ── 14 断流（锁 / 截断 / 静默 → 不崩、挂标记、1s 内续上）─────────────────
def t14(ctx):
    """事件流被锁住 / 被截断：不崩、挂断流标记、恢复 ≤1s；静默无新行不算断流。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    import msvcrt

    tt_title = "验收靶·断流-14"
    c = Ctx(title=tt_title, size=(420, 280), pos=(300, 380))
    hwnd = H.find_window(tt_title, os.getpid())
    need(hwnd, "靶子窗找不到")
    path = _tmp_ev("ev_t14.jsonl")
    app = H.App(events=path, hold=HOLD, from_start=True)
    old_badge = H.BADGE_ON
    H.BADGE_ON = True     # 断流标记日志/窗仍按旧口径验证；生产默认不画（HUD_BADGE=0）
    before = len(own_windows())

    def tgt(trace, seq):
        return ev(trace, "start", seq=seq, target={"title": tt_title, "hwnd": hwnd},
                  at=[c.pos[0] + 40, c.pos[1] + 40])

    try:
        # ① 基线：一行 → 起框
        _append(path, tgt("tr-s1", 71))
        need(pump_until(app, None, lambda: app.frames.get("tr-s1") is not None, 2.0) is not None,
             "第一行都没起框")

        # ② 独占锁：新行已在盘上但读不到 → 不崩 + stream_stalled + 标记窗
        m = _log_mark()
        _append(path, tgt("tr-s2", 72))
        lk = open(path, "rb+")
        try:
            lk.seek(0)
            msvcrt.locking(lk.fileno(), msvcrt.LK_NBLCK, 1 << 20)
            pumped = 0
            t_lock = time.time()
            while pumped < 0.5:
                app.tick(time.time())
                time.sleep(0.01)
                pumped = time.time() - t_lock
            log_txt = _log_since(m)
            need(app.stalled is not None, "被锁住时没进断流状态")
            need("stream_stalled" in log_txt, "被锁住时没写 stream_stalled：%r" % log_txt[-200:])
            need(app.stall_badge is not None, "断流时没挂标记窗")
        finally:
            try:
                lk.seek(0)
                msvcrt.locking(lk.fileno(), msvcrt.LK_UNLCK, 1 << 20)
            except Exception:
                pass
            lk.close()
        t_unlock = time.time()
        need(pump_until(app, None, lambda: app.frames.get("tr-s2") is not None, 2.0) is not None,
             "解锁后没读到积压的那行")
        need(app.stalled is None, "解锁后断流标记没撤")
        need(app.stall_badge is None, "解锁后标记窗还挂着")
        ms_lock = (time.time() - t_unlock) * 1000.0
        need(ms_lock <= 1000, "解锁到恢复 %.0fms 超 1s" % ms_lock)

        # ③ 截断：size 变小 → off/buf 归零，新写入照常渲染
        m = _log_mark()
        with open(path, "r+b") as f:
            f.truncate(0)
        app.tick(time.time())
        need("stream_truncated" in _log_since(m), "截断没被识别（off/buf 不会重置）")
        need(app.off == 0, "截断后 off 没归零：%r" % app.off)
        t0 = time.time()
        _append(path, tgt("tr-s3", 73))
        need(pump_until(app, None, lambda: app.frames.get("tr-s3") is not None, 2.0) is not None,
             "截断后新行没渲染")
        ms_trunc = (time.time() - t0) * 1000.0
        need(ms_trunc <= 1000, "截断后恢复 %.0fms 超 1s" % ms_trunc)

        # ④ 静默：2.4s 没新行 → 不算断流、不打 stream_stalled；再来一行 → 1s 内出框
        m = _log_mark()
        t_q = time.time() + 2.4
        while time.time() < t_q:
            app.tick(time.time())
            time.sleep(0.01)
        need(app.stalled is None, "静默 2.4s 被误判成断流")
        need(app.stall_badge is None, "静默时挂了断流标记窗")
        need("stream_stalled" not in _log_since(m), "静默期间打了 stream_stalled 假停顿")
        t0 = time.time()
        _append(path, tgt("tr-s4", 74))
        need(pump_until(app, None, lambda: app.frames.get("tr-s4") is not None, 2.0) is not None,
             "静默后新行没渲染")
        ms_idle = (time.time() - t0) * 1000.0
        need(ms_idle <= 1000, "静默后新行 %.0fms 才出框" % ms_idle)
        need(app.stalled is None and app.stall_badge is None, "静默后不该有断流态")
        st = settle_status(app, None)   # 状态条：动作结束后 1.5s 必须真销窗
        return ("锁→断流标记→解锁 %.0fms 续上；截断后 off=0、%.0fms 续上；"
                "静默 2.4s 无 stream_stalled、%.0fms 续读；状态条 end 后 %.2fs 自销"
                % (ms_lock, ms_trunc, ms_idle, st))
    finally:
        H.BADGE_ON = old_badge
        app.close("test")
        c.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        need(len(own_windows()) <= before, "框窗没清干净（%d→%d）"
             % (before, len(own_windows())))


# ── 15 孤儿 end：只有 end 行，不许凭空建帧 ──────────────────────────────────
def t15(ctx):
    """只喂一条 end 行（带 target_hwnd/title）→ 不建帧，日志留 orphan_end。

    背景（review-1 C2）：App.feed 里原来有一段「end 找不到 pending 就拿
    now - 0.0001 当开始时刻 _spawn 一帧」的降级路径。等于把「动作做完」当成
    「帧出现」：框会晚一整轮才冒出来，而且这一帧的 t_state 是伪造的（结束时刻
    当开始时刻）。现在只记 orphan_end 然后放弃，等真正的 start。
    """
    c = Ctx()
    hw = H.find_window(c.title, os.getpid())
    need(bool(hw), "靶子窗 hwnd 没拿到")
    tr = "tr-orphan-end"
    mark = _log_mark()
    c.app.feed({"seq": 91, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "phase": "end", "verb": "find", "trace": tr,
                "target": {"title": c.title, "hwnd": hw},
                "state": True, "ms": 120, "at": None, "gate": None,
                "why": "", "pid": os.getpid()})
    pump(c.app, c.root, 0.20)      # 给旧逻辑足够时间冒帧（旧代码在这里会建出来）
    need(tr not in c.app.frames,
         "end-only 凭空建了帧：frames=%r" % (sorted(c.app.frames),))
    need(not c.app.frames, "frames 该为空，实际 %r" % (sorted(c.app.frames),))
    new = _log_since(mark)
    need("orphan_end trace=%s" % tr in new,
         "日志没留 orphan_end：%r" % (new[-300:],))
    need("frame start trace=%s " % tr not in new,
         "日志里出现了 frame start（说明还在建帧）：%r" % (new[-300:],))
    c.close()
    return "只喂 end 行 → frames 空，日志 orphan_end，无 frame start"


# ── 跑 ──────────────────────────────────────────────────────────────────────
# ── 16 扫描框不会永驻（判据 3「等不到 end」面）─────────────────────────────
_K32 = ctypes.WinDLL("kernel32", use_last_error=True)
_K32.OpenProcess.restype = ctypes.c_void_p
_K32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
_K32.CloseHandle.argtypes = (ctypes.c_void_p,)


def t16(ctx):
    """判据 3「等不到 end」的现行契约（fixer3 之后）：**按写入方 pid 死活**，不是
    「静默 N 秒就撤」。四条一起锁，坏一条就红：

      ① 写入方活着、只是还没 end → 框必须留着（正常动作能跑几十秒，静默不是死的证据）；
      ② 写入方进程退出 → 框在 SCAN_PID_POLL 量级内撤，日志 why=writer_dead；
      ③ 撤掉之后迟到的 end 不许把帧捞回来，进程不崩；
      ④ SCAN_HARD_MAX 只兜「进程活着却永远等不到 end」：要比生产最长动作(54s)宽，
         且 tick 里真的引用它（不是写了个没人用的常量）。

    怎么证明它不空转：`python 测试_hud.py --变异 scandeaf -k 16` —— 变异让
    _writer_alive 恒 True（对写入方死活装瞎），这条必须变红。
    """
    need(hasattr(H, "SCAN_HARD_MAX"), "实现里没有 SCAN_HARD_MAX（兜底常量被删？）")
    need(H.SCAN_HARD_MAX > 60.0,
         "SCAN_HARD_MAX=%.1fs 不比生产最长动作(54s)宽：会把正常慢动作砍了"
         % H.SCAN_HARD_MAX)
    need(H.SCAN_HARD_MAX >= H.EXIT_MAX,
         "SCAN_HARD_MAX=%.1fs 比正常退场(%.2fs)还短" % (H.SCAN_HARD_MAX, H.EXIT_MAX))
    need("SCAN_HARD_MAX" in inspect.getsource(H.App.tick),
         "tick 没引用 SCAN_HARD_MAX：兜底是死常量")

    title = "验收靶·孤儿start-16"
    c = Ctx(title=title, size=(420, 280), pos=(340, 320))
    hwnd = H.find_window(title, os.getpid())
    need(hwnd, "靶子窗找不到")
    path = _tmp_ev("ev_t16.jsonl")
    app = H.App(events=path, hold=HOLD, from_start=True)
    before = len(own_windows())
    live, dead = "tr-live", "tr-dead"
    child = hold = None
    try:
        # ① 写入方活着（本进程），一直没有 end：不许被「静默」这个理由撤掉
        _append(path, ev(live, "start", seq=161, target={"title": title, "hwnd": hwnd},
                         at=[c.pos[0] + 40, c.pos[1] + 40], pid=os.getpid()))
        need(pump_until(app, None, lambda: app.frames.get(live) is not None, 2.0) is not None,
             "第一行都没起框")
        keep_s = H.SCAN_PID_POLL * 4 + 0.8
        vanished = pump_until(app, None, lambda: app.frames.get(live) is None, keep_s)
        need(vanished is None,
             "写入方还活着、只是没说话，框 %.1fs 就被撤了（又按静默判死了）" % keep_s)

        # ② 写入方退出：真子进程。自己持 SYNCHRONIZE 句柄 —— 否则 wait() 之后
        #    进程对象被回收，OpenProcess 失败会被当成「活着」，判据测不出东西。
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        hold = _K32.OpenProcess(0x00100000, 0, child.pid)      # SYNCHRONIZE
        need(bool(hold), "拿不到子进程句柄，判据前提不成立")
        need(H.writer_alive(child.pid), "子进程活着，writer_alive 却说是死的")
        m = _log_mark()
        _append(path, ev(dead, "start", seq=162, target={"title": title, "hwnd": hwnd},
                         at=[c.pos[0] + 40, c.pos[1] + 40], pid=child.pid))
        need(pump_until(app, None, lambda: app.frames.get(dead) is not None, 2.0) is not None,
             "带 pid 的 start 没起框")
        child.kill()
        child.wait()
        need(not H.writer_alive(child.pid),
             "子进程已退出，writer_alive 还说是活的（死活探测本身坏了）")
        t0 = time.time()
        gone = pump_until(app, None, lambda: app.frames.get(dead) is None, timeout=2.5)
        need(gone is not None, "写入方已退出 %.1fs，框还挂着（永久框回来了）" % 2.5)
        dt = time.time() - t0
        txt = _log_since(m)
        need("frame withdraw why=writer_dead" in txt,
             "撤了但日志没写 why=writer_dead：%r" % (txt[-300:],))
        need(app.status.act.get(dead, {}).get("t_end") is not None,
             "没有 end 会来了，状态条这一条却没开始收（还会贴到 30s）")

        # ③ 迟到的 end 不许把撤掉的框捞回来
        _append(path, ev(dead, "end", seq=163, state=True, ms=4000,
                         at=[c.pos[0] + 40, c.pos[1] + 40], pid=child.pid))
        pump(app, None, 0.4)
        need(app.frames.get(dead) is None, "撤掉的框被一条迟到的 end 又捞回来了")

        # ④ 活着的那条没被连带撤掉
        need(app.frames.get(live) is not None, "撤死写入方的框时把活着的框一起撤了")
        st = settle_status(app, None)
        return ("活写入方 %.1fs 不撤；写入方退出后 %.2fs 撤（why=writer_dead）；"
                "迟到 end 不建帧；SCAN_HARD_MAX=%.0fs 在 tick 里兜底；"
                "状态条 end 后 %.2fs 自销"
                % (keep_s, dt, H.SCAN_HARD_MAX, st))
    finally:
        app.close("test")
        c.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        if hold:
            _K32.CloseHandle(ctypes.c_void_p(hold))
        if child is not None:
            try:
                child.kill()
            except Exception:
                pass
        need(len(own_windows()) <= before, "框窗没清干净（%d→%d）"
             % (before, len(own_windows())))


# ── 17 流坏掉 → 活框全撤（判据 3「换名/截断」面）───────────────────────────
def t17(ctx):
    """事件流被换名（stat 失败）：活着的框在 BROKEN_WITHDRAW 内全撤，5s 硬线以内；
    换回原名继续写 → 1s 内照常起框，进程不崩、不刷屏。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    need(H.BROKEN_WITHDRAW + 1.0 <= 5.0,
         "BROKEN_WITHDRAW=%.1fs 加余量已超判据 3 的 5s" % H.BROKEN_WITHDRAW)
    title = "验收靶·换名-17"
    c = Ctx(title=title, size=(420, 280), pos=(360, 340))
    hwnd = H.find_window(title, os.getpid())
    need(hwnd, "靶子窗找不到")
    path = _tmp_ev("ev_t17.jsonl")
    bak = path + ".bak"
    try:
        os.unlink(bak)
    except OSError:
        pass
    app = H.App(events=path, hold=HOLD, from_start=True)
    before = len(own_windows())
    try:
        _append(path, ev("tr-a", "start", seq=171, target={"title": title, "hwnd": hwnd},
                         at=[c.pos[0] + 40, c.pos[1] + 40]))
        need(pump_until(app, None, lambda: app.frames.get("tr-a") is not None, 2.0) is not None,
             "第一行都没起框")
        os.replace(path, bak)            # 换名：end 永远不会来了
        m = _log_mark()
        t_break = time.time()
        gone = pump_until(app, None, lambda: not app.frames, timeout=H.BROKEN_WITHDRAW + 2.0)
        need(gone is not None, "事件流换名后 %.1fs 框还挂着" % (H.BROKEN_WITHDRAW + 2.0))
        dt = time.time() - t_break
        need(dt <= 5.0, "撤框用了 %.2fs（判据 3 要求 5s 内）" % dt)
        txt = _log_since(m)
        need(txt.count("frame withdraw") <= 2, "撤框日志写了 %d 行（刷屏）"
             % txt.count("frame withdraw"))
        os.replace(bak, path)
        _append(path, ev("tr-b", "start", seq=172, target={"title": title, "hwnd": hwnd},
                         at=[c.pos[0] + 40, c.pos[1] + 40]))
        need(pump_until(app, None, lambda: app.frames.get("tr-b") is not None, 1.0) is not None,
             "恢复写入后 1s 内没继续工作")
        st = settle_status(app, None)   # 状态条：动作结束后 1.5s 必须真销窗
        return "换名后 %.2fs 全撤（上限 %.1fs，判据 5s）；恢复后重新起框；状态条 end 后 %.2fs 自销" % (
            dt, H.BROKEN_WITHDRAW, st)
    finally:
        app.close("test")
        c.close()
        for p in (path, bak):
            try:
                os.unlink(p)
            except OSError:
                pass
        need(len(own_windows()) <= before, "框窗没清干净（%d→%d）"
             % (before, len(own_windows())))


# ── 18 胶囊文案四件套（判据 4）──────────────────────────────────────────────
def t18(ctx):
    """四类读数（层级/闸门/落点/用时）一格不缺、没有就写「无」；三态分成
    待判 / 真 / 假 / 不知道（不知道 ≠ 失败）；why 超长截断加省略号且全文仍在模型里。

    2026-12-13（节点 ce405c93）按 intention 改口径：「确实没有这个数，就在框里明说没有，
    不许填 0/ok/—」。所以这里断言的是**显式的「无」**，不是「不出现」。
    """
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    made = []

    def cap(m):
        fr = make_frame(m)
        made.append(fr)
        return fr.capsule_parts()

    try:
        # ① 待判：end 没到 —— 四个格子全都要在，且都要明说「无」
        head, meta = cap(H.FrameModel(ev("tr-c1", "start", seq=181)))
        need("待判" in head, "待判态没写「待判」：%r" % head)
        need("click" in head, "待判态没写动词：%r" % head)
        need(TITLE in meta, "没写目标名：%r" % meta)
        for four in ("层级 无", "闸门 无", "落点 无", "用时 无"):
            need(four in meta, "待判态没有明说「%s」：%r" % (four, meta))
        # ② 真：四类读数都是事件里的原值（layer / gate.verdict+ms / at / ms）
        m = H.FrameModel(ev("tr-c2", "start", seq=182))
        m.apply_end(ev("tr-c2", "end", seq=182, state=True, ms=640, at=[520, 380],
                       gate={"verdict": "pass", "ms": 6}, layer="web"))
        head, meta = cap(m)
        need("真" in head and "click" in head, "真态文案不全：%r" % head)
        need("层级 web" in meta, "层级没读到回执 layer：%r" % meta)
        need("闸门 pass 6ms" in meta, "闸门没带上 gate.ms：%r" % meta)
        need("落点 520, 380" in meta, "给了 at 却没写落点：%r" % meta)
        need("用时 640ms" in meta, "用时不是回执里的整数 ms：%r" % meta)
        # ③ 假：只按 state=False 判，为什么只认 why
        m = H.FrameModel(ev("tr-c3", "start", seq=183))
        m.apply_end(ev("tr-c3", "end", seq=183, state=False, why="no_effect"))
        head, meta = cap(m)
        need("假" in head, "state=False 没判「假」：%r" % head)
        need("失败" not in head, "还在用「失败」两个字：%r" % head)
        need("no_effect" in head, "回执给了 why 却没上框：%r" % head)
        need("落点 无" in meta, "没有 at 却没明说「落点 无」：%r" % meta)
        need("层级 无" in meta, "回执没 layer 却没明说「层级 无」：%r" % meta)
        # ④ state 缺席但 ms/gate 都在：不是真、也不是假，而是「不知道」
        m = H.FrameModel(ev("tr-c4", "start", seq=184))
        m.apply_end(ev("tr-c4", "end", seq=184, ms=900, gate={"verdict": "pass"}))
        head, meta = cap(m)
        need("不知道" in head, "state 缺席却没写「不知道」：%r" % head)
        need("真" not in head and "假" not in head,
             "「不知道」被写成了真/假：%r" % head)
        need("闸门 pass" in meta, "有闸结论却没写：%r" % meta)
        need("用时 900ms" in meta, "有 ms 却没写：%r" % meta)
        # ⑤ 三态互斥：同一条 verb，state 真/假/缺席 → 三个不同字
        tri = []
        for kw in ({"state": True}, {"state": False}, {}):
            m2 = H.FrameModel(ev("tr-c6", "start", seq=186))
            m2.apply_end(ev("tr-c6", "end", seq=186, **kw))
            tri.append(cap(m2)[0].split(" · ")[0])
        need(len(set(tri)) == 3, "三态没分开：%r" % (tri,))
        # 「不知道」的边框不许绿、也不许红（不能看起来像过、也不能像失败）
        m_un = H.FrameModel(ev("tr-c7", "start", seq=187))
        m_un.apply_end(ev("tr-c7", "end", seq=187))
        need(m_un.ui_state == "unknown", "state 缺席没落 unknown：%r" % m_un.ui_state)
        need(m_un.border_color() not in (H.TOKENS["ok"], H.TOKENS["err"]),
             "「不知道」的边框用了 ok/err：%r" % m_un.border_color())
        # ⑥ why 超长：上框截断 + 省略号，全文仍读得到
        long_why = "缓存里认出同一个控件省掉一次文本层查找" * 3
        m = H.FrameModel(ev("tr-c5", "start", seq=185))
        m.apply_end(ev("tr-c5", "end", seq=185, state=False, why=long_why))
        head, meta = cap(m)
        need("…" in head, "超长 why 没截断：%r" % head)
        shown = head.split("假 · click · ", 1)[-1]
        need(len(shown) <= H.WHY_MAX + 1,
             "截断后还留 %d 字（上限 %d）：%r" % (len(shown), H.WHY_MAX, shown))
        need(m.why == long_why, "框上截断把 why 原文改了")
        return ("四格齐且没有就写「无」；三态 %s 互斥、不知道不红不绿；"
                "why 截到 %d 字、原文仍在" % ("/".join(tri), H.WHY_MAX))
    finally:
        for fr in made:
            try:
                if fr.win:
                    fr.win.destroy()
            except Exception:
                pass


# ── 19 笔/刷缓存有界（判据 2 资源面）────────────────────────────────────────
def t19(ctx):
    """alpha 连续变化不再无界长 GDI+ 对象：缓存到顶按先入先出削；削完画面颜色不变。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    p0, b0 = len(H._PENS), len(H._BRUSHES)
    for i in range(H.PEN_CAP * 3):
        H.pen(H.argb(i % 256, H.TOKENS["accent"]), 1.0 + (i % 3) * 0.5)
        H.brush(H.argb((i * 7) % 256, H.TOKENS["ink3"]))
    need(len(H._PENS) <= H.PEN_CAP, "笔缓存 %d 超上限 %d" % (len(H._PENS), H.PEN_CAP))
    need(len(H._BRUSHES) <= H.BRUSH_CAP, "刷缓存 %d 超上限 %d" % (len(H._BRUSHES), H.BRUSH_CAP))
    fr = make_frame(H.FrameModel(ev("tr-g1", "start", seq=191)))
    try:
        fr.draw(time.time())
        px = strongest(border_pixels(fr))[2]
        need(delta(px, token("accent")) <= 2,
             "削缓存后底色偏了：%s ≠ accent %s" % (hexof(px), H.TOKENS["accent"]))
    finally:
        try:
            if fr.win:
                fr.win.destroy()
        except Exception:
            pass
    return "笔 %d→%d（上限 %d）、刷 %d→%d（上限 %d）；削完底色不变" % (
        p0, len(H._PENS), H.PEN_CAP, b0, len(H._BRUSHES), H.BRUSH_CAP)


# ── 20 断流胶囊也会退（她原话「怎么框还在」：胶囊同属 GagaHudFrame）────────────
def t20(ctx):
    """断流胶囊只在真读不到（文件被锁）时挂且会退：①静默不算断流、不挂胶囊；
    ②真断流时不管有没有待判框都挂上，且最多活 BADGE_TTL；恢复的下一帧撤掉。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    need(H.BADGE_TTL > 0, "BADGE_TTL=%.2f：胶囊一挂就没" % H.BADGE_TTL)
    import msvcrt

    # ① 静默再久也不算断流，更不许挂胶囊
    p_quiet = _tmp_ev("ev_t20a.jsonl")
    app_q = H.App(events=p_quiet, hold=HOLD, from_start=True)
    try:
        _append(p_quiet, ev("tr-q1", "start", seq=201))
        _append(p_quiet, ev("tr-q1", "end", seq=201, state=True, ms=10))
        pump(app_q, None, 2.4)
        need(app_q.stalled is None, "静默被误判成断流")
        need(app_q.stall_badge is None, "静默时挂了断流胶囊")
    finally:
        app_q._badge_drop()
        app_q.close("test")
        try:
            os.unlink(p_quiet)
        except OSError:
            pass

    # ② 真断流：有框在等 end 时文件被独占锁住读不到 → 胶囊挂上，TTL 自收
    old_badge = H.BADGE_ON
    H.BADGE_ON = True
    title = "验收靶·胶囊-20"
    c = Ctx(title=title, size=(380, 240), pos=(300, 300))
    hwnd = H.find_window(title, os.getpid())
    need(hwnd, "靶子窗找不到")
    p_hold = _tmp_ev("ev_t20b.jsonl")
    app = H.App(events=p_hold, hold=HOLD, from_start=True)
    lk = None
    try:
        _append(p_hold, ev("tr-b1", "start", seq=202,
                           target={"title": title, "hwnd": hwnd},
                           at=[c.pos[0] + 30, c.pos[1] + 30]))
        need(pump_until(app, None, lambda: app.frames.get("tr-b1") is not None, 2.0) is not None,
             "第一行都没起框")
        _append(p_hold, ev("tr-b2", "start", seq=203))
        lk = open(p_hold, "rb+")
        lk.seek(0)
        msvcrt.locking(lk.fileno(), msvcrt.LK_NBLCK, 1 << 20)
        got = pump_until(app, None, lambda: app.stall_badge is not None, timeout=2.0)
        need(got is not None, "真断流（文件被锁）却没挂胶囊")
        t_badge = time.time()
        gone = pump_until(app, None, lambda: app.stall_badge is None,
                          timeout=H.BADGE_TTL + 1.0)
        need(gone is not None, "胶囊挂了 %.1fs 还不收（上限 %.1fs）"
             % (H.BADGE_TTL + 1.0, H.BADGE_TTL))
        age = time.time() - t_badge
        need(age <= H.BADGE_TTL + 0.8, "胶囊活了 %.2fs，超了 %.1fs" % (age, H.BADGE_TTL))
        return ("静默不进断流不挂胶囊；真断流时胶囊挂上 %.2fs 后自收（TTL %.1fs）"
                % (age, H.BADGE_TTL))
    finally:
        if lk is not None:
            try:
                lk.seek(0)
                msvcrt.locking(lk.fileno(), msvcrt.LK_UNLCK, 1 << 20)
            except Exception:
                pass
            try:
                lk.close()
            except Exception:
                pass
        H.BADGE_ON = old_badge
        for f in list(app.frames.values()):
            try:
                if f.win:
                    f.win.destroy()
            except Exception:
                pass
        app.frames.clear()
        app._badge_drop()
        app.close("test")
        c.close()
        try:
            os.unlink(p_hold)
        except OSError:
            pass


# ── 21 有新行才读新行（本节点不变量：不重复消费、无新行不假停顿、通知不双吃）──
def t21(ctx):
    """账本增量读的只锁不变量：每行只消费一次；无新行多轮 tick 不重复消费、
    不打 stream_stalled；管道通知与文件命中同一行也只消费一次。"""
    need(H.MUTATION == "", "当前带变异跑（%r），这条不测" % H.MUTATION)
    path = _tmp_ev("ev_t21.jsonl")
    app = H.App(events=path, hold=HOLD, from_start=True)
    try:
        def note(tr, i):
            return ev(tr, "note", seq=i)

        # 1) 追加两行 → 各消费一次
        _append(path, note("t21-a", 1))
        _append(path, note("t21-b", 2))
        need(pump_until(app, None, lambda: app.ev_n >= 2, 2.0) is not None, "新行没读进来")
        need(app.ev_n == 2, "重复消费：ev_n=%d 应=2" % app.ev_n)

        # 2) 多轮 tick 无新行：不重复消费、不打 stream_stalled
        m = _log_mark()
        t_q = time.time() + 2.3
        while time.time() < t_q:
            app.tick(time.time())
            time.sleep(0.01)
        need(app.ev_n == 2, "无新行时又消费了：ev_n=%d" % app.ev_n)
        need("stream_stalled" not in _log_since(m), "无新行时打了 stream_stalled 假停顿")

        # 3) 同一行既写进账本又被管道通知 → 只消费一次（文件是唯一数据源）
        #    先进入「管道曾连过」模式：生产里是 _pipe_state("up") 置 _pipe_ever，
        #    让这一步真实走 _pipe_ever=True 的分支（review-1 m2）。
        app._pipe_state("up")
        need(app._pipe_ever, "前置不成立：_pipe_ever 未置真")
        _append(path, note("t21-c", 3))
        with open(path, "rb") as f:
            last = f.read().splitlines()[-1]
        app._pipe_line(last, time.perf_counter())
        need(pump_until(app, None, lambda: app.ev_n >= 3, 2.0) is not None, "通知后新行没读进来")
        need(app.ev_n == 3, "管道铃+文件双吃：ev_n=%d 应=3" % app.ev_n)

        # 4) _pipe_ever=True 且没有任何通知：新行仍须按 tick 及时读到（review-1 C3）
        _append(path, note("t21-d", 4))
        dt = pump_until(app, None, lambda: app.ev_n >= 4, 1.5)
        need(dt is not None, "无通知时新行没读进来")
        need(dt <= 0.3, "无通知时新行 %.3fs 才读到，超 300ms 预算" % dt)
        need(app.ev_n == 4, "管道曾连过时重复消费：ev_n=%d 应=4" % app.ev_n)
        return ("2 行各一次；静默 2.3s 不重复/不打 stream_stalled；"
                "管道曾连过+通知同一行只消费一次；无通知新行 %.3fs" % dt)
    finally:
        app.close("test")
        try:
            os.unlink(path)
        except OSError:
            pass


def t22(ctx):
    """落点口径不变量：脊髓 at 里的 physical 才当屏幕物理像素；只有 logical 不冒充物理；无 at 不覆盖旧点。"""
    need(H._at_of({"logical": [10, 20], "physical": [30, 45]}) == (30.0, 45.0),
         "physical 没取到：%r" % (H._at_of({"logical": [10, 20], "physical": [30, 45]}),))
    need(H._at_of({"logical": [10, 20], "physical": None}) is None, "physical 为空却拿了值")
    need(H._at_of({"logical": [10, 20]}) is None, "只有 logical 却当成物理")
    need(H._at_of([7, 8]) == (7.0, 8.0), "[x,y] 兼容丢了")
    need(H._at_of({"x": 7, "y": 8}) == (7.0, 8.0), "{x,y} 兼容丢了")
    need(H._at_of(None) is None and H._at_of("1,2") is None, "坏形状应返回 None")
    st = ev("t22", "start")
    st["at"] = {"logical": [11, 22], "physical": [1650, 990]}
    m = H.FrameModel(st)
    need(m.at == (1650.0, 990.0), "FrameModel 起点没认 physical：%r" % (m.at,))
    e2 = ev("t22", "end", state=True, ms=10)
    e2["at"] = {"logical": [1, 2], "physical": [1700, 1000]}
    m.apply_end(e2)
    need(m.at == (1700.0, 1000.0), "end.at 没更新：%r" % (m.at,))
    m.apply_end(ev("t22", "end", state=True, ms=12, at=None))
    need(m.at == (1700.0, 1000.0), "end 没 at 时旧落点被清了")
    return "physical 命中 / 仅 logical 拒绝 / 无 at 保旧点"


def t23(ctx):
    """取证器量边口径不变量：客户区内侧 2px 的框线量得四边偏差 2；无差分不算找到；半行不消费。"""
    import importlib
    V = importlib.import_module("hud_取证")
    need(V.np is not None, "numpy 不可用")
    np = V.np
    shot = np.zeros((400, 400, 3), dtype=np.uint8)
    base = np.zeros((400, 400, 3), dtype=np.uint8)
    client = [100, 100, 300, 300]
    shot[102, 102:298, :] = 255
    shot[297, 102:298, :] = 255
    shot[102:298, 102, :] = 255
    shot[102:298, 297, :] = 255
    m = V.measure_frame(shot, base, client)
    need(m["found"], "应识别出框线：%r" % (m,))
    need(m["offsets_px"] == {"left": 2, "top": 2, "right": 2, "bottom": 2},
         "偏差读数错：%r" % (m.get("offsets_px"),))
    m0 = V.measure_frame(base.copy(), base, client)
    need(not m0["found"], "无差分也算找到")
    p = _tmp_ev("ev_t23_tail.jsonl")
    try:
        tl = V.Tail(p)
        with open(p, "ab") as f:
            f.write(b'{"trace":"t23-a","seq":1}\n{"trace":"t23-b"')
        got = tl.read()
        need([g.get("trace") for g in got] == ["t23-a"], "半行被提前消费：%r" % (got,))
        need(tl.read() == [], "未写完的补全不该再吐行")
        with open(p, "ab") as f:
            f.write(b',"seq":2}\n')
        got = tl.read()
        need([g.get("trace") for g in got] == ["t23-b"], "补全后没吐第二行：%r" % (got,))
    finally:
        try:
            os.unlink(p)
        except OSError:
            pass
    return "四边偏差 2px 识别正确；空差分不误报；半行不提前消费"


def t24(ctx):
    """C1 反例测试：真实可见 GagaHudFrame 窗必被 hud_windows() 找到；无可见窗时为空。"""
    import importlib
    V = importlib.import_module("hud_取证")

    def visible_hud():
        out = []

        def cb(h, lp):
            if H.user32.IsWindowVisible(ctypes.c_void_p(h)):
                b = ctypes.create_unicode_buffer(64)
                H.user32.GetClassNameW(ctypes.c_void_p(h), b, 64)
                if b.value == "GagaHudFrame":
                    out.append(int(h))
            return True

        H.user32.EnumWindows(_EnumProc(cb), 0)
        return out

    win = H.LayeredWindow(180, 180, 260, 120)
    hw = int(win.hwnd or 0)
    try:
        win.present()
        H.pump()
        need(bool(hw) and H.user32.IsWindowVisible(ctypes.c_void_p(hw)), "前提：靶窗不可见")
        found = V.hud_windows()
        ids = [x["hwnd"] for x in found]
        need(hw in ids, "真实可见 GagaHudFrame 窗没被 hud_windows() 找到：%r" % (found,))
        need(sorted(ids) == sorted(visible_hud()),
             "hud_windows 与独立枚举不一致：%r vs %r" % (ids, visible_hud()))
        me = [x for x in found if x["hwnd"] == hw][0]
        need(me["rect"] == V.window_rect(hw), "rect 与 window_rect 不一致：%r" % (me,))
    finally:
        win.destroy()
        H.pump()
    t0 = time.time()
    while time.time() - t0 < 2.0:
        found = V.hud_windows()
        ids = [x["hwnd"] for x in found]
        if hw not in ids:
            break
        time.sleep(0.02)
    need(hw not in ids, "窗销毁后仍被列出：%r" % (found,))
    indep = visible_hud()
    need(sorted(ids) == sorted(indep), "销毁后与独立枚举不一致：%r vs %r" % (ids, indep))
    if not indep:
        need(found == [], "无可见 GagaHudFrame 窗时应为空：%r" % (found,))
    return "真实可见 GagaHudFrame 窗 hwnd=%d 被找到；销毁后消失；无窗时为空" % hw


def t25(ctx):
    """m4 反例测试：Tail 遇坏 JSON 行不静默——计数、留样、stderr 留痕，正常行照常返回。"""
    import importlib
    import io
    V = importlib.import_module("hud_取证")
    p = _tmp_ev("ev_t25_bad.jsonl")
    err = io.StringIO()
    old_err = sys.stderr
    sys.stderr = err
    try:
        tl = V.Tail(p)
        with open(p, "ab") as f:
            f.write(b'{"trace":"t25-a","seq":1}\n{broken json}\n{"trace":"t25-b","seq":2}\n')
        got = tl.read()
        need([g.get("trace") for g in got] == ["t25-a", "t25-b"],
             "坏行连累了正常行：%r" % (got,))
        need(getattr(tl, "bad_lines", 0) == 1,
             "坏行计数不对：%r" % (getattr(tl, "bad_lines", None),))
        need(len(getattr(tl, "bad_line_samples", [])) == 1,
             "坏行样本没留：%r" % (getattr(tl, "bad_line_samples", None),))
        need(err.getvalue().strip() != "", "坏行没在 stderr 留痕")
    finally:
        sys.stderr = old_err
        try:
            os.unlink(p)
        except OSError:
            pass
    return "坏行计数=1、样本 1 条、stderr 有痕；正常两行照常返回"


def t26(ctx):
    """m3 反例测试：prep 等空闲/归零超时必须抛 RuntimeError，且不抓基线；条件满足时可正常取基线。"""
    import importlib
    import shutil
    import tempfile
    import types
    V = importlib.import_module("hud_取证")
    tmp = tempfile.mkdtemp(prefix="t26_prep_")
    ev = os.path.join(tmp, "ev.jsonl")
    with open(ev, "w", encoding="utf-8") as f:
        f.write("")
    grabbed = []
    from PIL import Image
    saved = (V.idle_ms, V.hud_windows, V._grab)
    try:
        V._grab = lambda box: (grabbed.append(box), Image.new("RGB", (10, 10)))[1]
        # 超时路径：idle=0、HUD 可见窗非 0，0.25s 后必须报错且没抓过基线
        V.idle_ms = lambda: 0
        V.hud_windows = lambda: [{"hwnd": 1, "rect": [0, 0, 10, 10], "pid": 1}]
        args = types.SimpleNamespace(
            out=os.path.join(tmp, "out_bad"), events=ev, hwnd=1, title="x",
            idle_min=4000, baseline_timeout=0.25, seconds=0.1)
        raised = None
        try:
            V.Verifier(args).prep()
        except RuntimeError as e:
            raised = str(e)
        need(raised is not None, "超时后没有抛 RuntimeError（旧行为：静默抓基线）")
        need(not grabbed, "超时后仍抓了基线图：%r" % (grabbed,))
        need("基线未就绪" in raised, "错误信息没说明基线未就绪：%r" % raised)
        # 正路径：条件满足时应正常取到基线（保证上面的反例不是恒红）
        V.idle_ms = lambda: 5000
        V.hud_windows = lambda: []
        args2 = types.SimpleNamespace(
            out=os.path.join(tmp, "out_ok"), events=ev, hwnd=1, title="x",
            idle_min=4000, baseline_timeout=1.0, seconds=0.1)
        info = V.Verifier(args2).prep()
        need(len(grabbed) == 1, "条件满足时没抓基线：%r" % (grabbed,))
        need(info.get("baseline_hud_windows") == [], "正路径基线记录不对：%r" % (info,))
    finally:
        V.idle_ms, V.hud_windows, V._grab = saved
        shutil.rmtree(tmp, ignore_errors=True)
    return "超时路径抛 RuntimeError 且 grabbed=0；条件满足路径抓到 1 次基线"


TESTS = [
    (1, "字段忠实", t01),
    (2, "跟随目标", t02),
    (3, "三态切换", t03),
    (4, "时序归零", t04),
    (5, "不吃点击不抢焦点", t05),
    (6, "被盖住能回来", t06),
    (7, "坏了不连累", t07),
    (8, "视觉对照", t08),
    (9, "变异可用", t09),
    (10, "不新增回归失败", None),
    (11, "边框在内侧", t11),
    (12, "hwnd 优先", t12),
    (13, "延迟实测", t13),
    (14, "断流不崩", t14),
    (15, "孤儿end不建帧", t15),
    (16, "扫描框不永驻", t16),
    (17, "流坏掉全撤", t17),
    (18, "胶囊四件套", t18),
    (19, "笔刷缓存有界", t19),
(20, "胶囊也会退", t20),
(21, "有新行才读新行", t21),
(22, "落点物理坐标", t22),
(23, "取证器量边口径", t23),
(24, "HUD 窗枚举", t24),
(25, "坏行不静默", t25),
(26, "基线等待超时必报错", t26),
]

_TK_ROOT = None


def main():
    global _TK_ROOT
    ap = argparse.ArgumentParser()
    ap.add_argument("--变异", dest="mut", default="")
    ap.add_argument("--全量", dest="full", action="store_true")
    ap.add_argument("-k", dest="only", default="")
    a = ap.parse_args()

    if a.mut:
        H.MUTATION = a.mut.strip()
    only = [int(x) for x in a.only.split(",") if x.strip()] if a.only else None

    import tkinter as tk
    _TK_ROOT = tk.Tk()
    _TK_ROOT.withdraw()
    _TK_ROOT.title("验收靶·根")

    results = []
    for idx, name, fn in TESTS:
        if only and idx not in only:
            continue
        t0 = time.time()
        ctx = None
        try:
            if fn is None:
                detail = t10(ctx, full=a.full)
            else:
                detail = fn(ctx)
            results.append((idx, name, True, detail, time.time() - t0))
            print("[PASS] %2d %-16s %5.1fs  %s" % (idx, name, time.time() - t0, detail))
        except Fail as e:
            results.append((idx, name, False, str(e), time.time() - t0))
            print("[FAIL] %2d %-16s %5.1fs  %s" % (idx, name, time.time() - t0, e))
        except Exception as e:
            tb = traceback.format_exc().strip().splitlines()[-1]
            results.append((idx, name, False, "%s: %s" % (e, tb), time.time() - t0))
            print("[FAIL] %2d %-16s %5.1fs  %s（%s）" % (idx, name, time.time() - t0, e, tb))
        finally:
            try:
                pass
            except Exception:
                pass

    npass = sum(1 for r in results if r[2])
    nfail = len(results) - npass
    print("\n%s  %d/%d 通过" % ("全绿" if nfail == 0 else "有红", npass, len(results)))

    if a.mut:
        # 变异档的判据是反的：必须变红，且是「该红的那几条」红
        want_red = {"color": {1, 3, 8}, "hold": {4}, "inset": {11}}.get(a.mut.strip())
        red = {r[0] for r in results if not r[2]}
        if not red:
            print("[变异 %s] 没变红 —— 测试是假的" % a.mut)
            return 2
        if want_red and not (red & want_red):
            print("[变异 %s] 红了但红错地方：%r" % (a.mut, sorted(red)))
            return 2
        print("[变异 %s] 已让测试变红：%s" % (a.mut, sorted(red)))
        return 1
    return 0 if nfail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
