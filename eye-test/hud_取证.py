#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""HUD 真机取证器（被动）。

只读事件流（默认本仓 运行/事件流.jsonl），对真实窗口上真实脊髓动词的 trace：
  start 事件 → 抓 scan 态；end 事件 → 抓 ok/err 态；顺带每 ~120ms 抓一帧做 anim GIF。
不建窗、不发任何输入、不写事件流。每次抓屏前用 GetLastInputInfo 确认已停手 ≥4s；
她一动键鼠就跳过该 trace，不硬抓。

量边口径：以空闲时的整屏基线图做差，在目标客户区四边内侧 band 像素带里找差值和峰值
（峰值＝框线中心线）；与客户区四边的差值：left/top 为距客户区左/上边，right/bottom
为距客户区最外一像素向内（与 测试_hud.py t11 的 _line_at 同口径）。四边均 ≤2px 为过。

用法（工作树里）:
    python -X utf8 eye-test/hud_取证.py --out 运行/hud/真机取证/<YYYYMMDD-HHMM> \
        --events D:\嘎嘎大鱼\运行\事件流.jsonl --title "Conduct pipeline session" --seconds 40
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import shutil
import sys
import time
import traceback
from ctypes import wintypes as wt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hud_frame as H  # noqa: E402

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

IDLE_MIN_MS = 4000
BAND = 18
ANIM_DT = 0.12
ANIM_TAIL = 2.4
MAX_ANIM_FRAMES = 120
MAX_ANIM_S = 14.0
MIN_PEAK = 20.0
PEAK_OVER_MEDIAN = 1.4
ANIM_WIDTH = 960
CARD_STABLE_S = 0.12    # 状态卡连续可见这么久才算稳定（m1：scan 静图必须带「进行中」卡）
CARD_MAX_W = 1200       # 状态卡是小窗；框窗撑满目标客户区（≈目标宽）
CARD_MAX_H = 400

_EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


# ── Win32 小工具 ─────────────────────────────────────────────────────────────
class _LII(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def idle_ms():
    li = _LII()
    li.cbSize = ctypes.sizeof(_LII)
    if not H.user32.GetLastInputInfo(ctypes.byref(li)):
        return -1
    tick = ctypes.windll.kernel32.GetTickCount()
    return int((tick - li.dwTime) & 0xFFFFFFFF)


def _class_of(hwnd):
    b = ctypes.create_unicode_buffer(128)
    H.user32.GetClassNameW(ctypes.c_void_p(hwnd), b, 128)
    return b.value


def _title_of(hwnd):
    n = int(H.user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd)))
    b = ctypes.create_unicode_buffer(n + 1)
    H.user32.GetWindowTextW(ctypes.c_void_p(hwnd), b, n + 1)
    return b.value


def client_rect(hwnd):
    r = wt.RECT()
    H.user32.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    p = wt.POINT(0, 0)
    H.user32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(p))
    return [int(p.x), int(p.y), int(p.x + r.right), int(p.y + r.bottom)]


def window_rect(hwnd):
    """必须用 hud_frame 的 RECT：hud_frame 已把 GetWindowRect.argtypes 设成 POINTER(H.RECT)。"""
    r = H.RECT()
    if not H.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
        raise OSError("GetWindowRect failed: hwnd=%r err=%s" % (hwnd, ctypes.GetLastError()))
    return [int(r.left), int(r.top), int(r.right), int(r.bottom)]


def hud_windows():
    """所有可见的 GagaHudFrame 顶层窗（生产框 + 状态条）。失败不静默。"""
    out = []
    errors = []

    def cb(h, lp):
        try:
            if H.user32.IsWindowVisible(ctypes.c_void_p(h)) and _class_of(h) == "GagaHudFrame":
                pid = ctypes.c_ulong()
                H.user32.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(pid))
                out.append({"hwnd": int(h), "rect": window_rect(h), "pid": int(pid.value)})
        except Exception as e:
            errors.append((int(h) if h else 0, "%s: %s" % (type(e).__name__, e)))
        return True

    if not H.user32.EnumWindows(_EnumProc(cb), 0):
        errors.append((0, "EnumWindows failed err=%s" % ctypes.GetLastError()))
    if errors:
        raise RuntimeError("hud_windows failed: %r" % (errors,))
    return out


def find_target(fragment, hwnd=0):
    if hwnd:
        return int(hwnd)
    frag = (fragment or "").strip().lower()
    if not frag:
        return 0
    cands = []

    def cb(h, lp):
        try:
            if not H.user32.IsWindowVisible(ctypes.c_void_p(h)) or H.user32.IsIconic(ctypes.c_void_p(h)):
                return True
            t = _title_of(h).lower()
            if frag in t:
                r = client_rect(h)
                area = max(0, r[2] - r[0]) * max(0, r[3] - r[1])
                cands.append((area, int(h), t))
        except Exception:
            pass
        return True

    H.user32.EnumWindows(_EnumProc(cb), 0)
    if not cands:
        return 0
    cands.sort(key=lambda x: x[0], reverse=True)
    return cands[0][1]


# ── 量边（纯逻辑，可单测）──────────────────────────────────────────────────
def edge_offsets(peaks, client):
    """框线屏幕坐标 vs 客户区 [x0,y0,x1,y1]：left/top 距外边像素；right/bottom 距最外像素向内。"""
    x0, y0, x1, y1 = [int(v) for v in client]
    return {
        "left": int(peaks["left"]) - x0,
        "top": int(peaks["top"]) - y0,
        "right": (x1 - 1) - int(peaks["right"]),
        "bottom": (y1 - 1) - int(peaks["bottom"]),
    }


def pick_peak(profile, coords, min_peak=MIN_PEAK, over_median=PEAK_OVER_MEDIAN):
    """一维差值剖面的峰值 → (屏幕坐标 or None, 峰值得分, 中位数)。"""
    if profile is None or len(profile) == 0:
        return None, 0.0, 0.0
    idx = int(np.argmax(profile))
    val = float(profile[idx])
    med = float(np.median(profile))
    if val < min_peak or val < med * over_median:
        return None, val, med
    return int(coords[idx]), val, med


def measure_frame(shot, base, client, band=BAND):
    """shot/base: 同尺寸整屏 HxWx3 uint8 numpy 数组；client=[x0,y0,x1,y1]（屏幕物理像素）。

    只在客户区四边 band px 带内做差（同一条边的中段，避开圆角与信息牌），峰值列/行
    即框线中心线。返回 dict(found, peaks, scores, medians, offsets_px, max_abs_offset_px)。
    """
    if np is None:
        raise RuntimeError("numpy 不可用")
    sh, sw = shot.shape[:2]
    x0, y0, x1, y1 = [int(v) for v in client]
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    cx0 = max(0, x0 - 6)
    cy0 = max(0, y0 - 6)
    cx1 = min(sw, x1 + 6)
    cy1 = min(sh, y1 + 6)
    A = shot[cy0:cy1, cx0:cx1, :3].astype(np.int16)
    B = base[cy0:cy1, cx0:cx1, :3].astype(np.int16)
    D = np.abs(A - B).sum(axis=2).astype(np.float32)

    def col_prof(xs, xe, ys, ye):
        xs = max(xs, cx0)
        xe = min(xe, cx1)
        ys = max(ys, cy0)
        ye = min(ye, cy1)
        if xe <= xs or ye <= ys:
            return None, None
        sub = D[ys - cy0:ye - cy0:2, xs - cx0:xe - cx0]
        return sub.mean(axis=0), np.arange(xs, xe)

    def row_prof(ys, ye, xs, xe):
        ys = max(ys, cy0)
        ye = min(ye, cy1)
        xs = max(xs, cx0)
        xe = min(xe, cx1)
        if xe <= xs or ye <= ys:
            return None, None
        sub = D[ys - cy0:ye - cy0, xs - cx0:xe - cx0:2]
        return sub.mean(axis=1), np.arange(ys, ye)

    prof, coords = col_prof(x0 - 4, x0 + band, y0 + int(0.30 * h), y0 + int(0.80 * h))
    lx, ls, lm = pick_peak(prof, coords)
    prof, coords = col_prof(x1 - band, x1 + 4, y0 + int(0.30 * h), y0 + int(0.80 * h))
    rx, rs, rm = pick_peak(prof, coords)
    prof, coords = row_prof(y0 - 4, y0 + band, x0 + int(0.20 * w), x0 + int(0.80 * w))
    ty, ts, tm = pick_peak(prof, coords)
    prof, coords = row_prof(y1 - band, y1 + 4, x0 + int(0.20 * w), x0 + int(0.80 * w))
    by, bs, bm = pick_peak(prof, coords)

    out = {
        "found": all(v is not None for v in (lx, rx, ty, by)),
        "peaks": {"left": lx, "top": ty, "right": rx, "bottom": by},
        "scores": {"left": round(ls, 1), "top": round(ts, 1), "right": round(rs, 1), "bottom": round(bs, 1)},
        "medians": {"left": round(lm, 1), "top": round(tm, 1), "right": round(rm, 1), "bottom": round(bm, 1)},
    }
    if out["found"]:
        offs = edge_offsets(out["peaks"], client)
        out["offsets_px"] = offs
        out["max_abs_offset_px"] = max(abs(int(v)) for v in offs.values())
    return out


# ── 事件流增量读 ─────────────────────────────────────────────────────────────
class Tail(object):
    BAD_SAMPLES_MAX = 20

    def __init__(self, path):
        self.path = path
        self.off = os.path.getsize(path) if os.path.exists(path) else 0
        self.buf = b""
        self.bad_lines = 0
        self.bad_line_samples = []

    def read(self):
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.off:
            self.off = 0
            self.buf = b""
        if size == self.off:
            return []
        with open(self.path, "rb") as f:
            f.seek(self.off)
            data = f.read(size - self.off)
        self.off = size
        data = self.buf + data
        parts = data.split(b"\n")
        self.buf = parts[-1]
        out = []
        for ln in parts[:-1]:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln.decode("utf-8", "replace")))
            except Exception as e:
                # m4：坏行不静默丢弃——计数、留样（有上限）、stderr 留痕
                self.bad_lines += 1
                if len(self.bad_line_samples) < self.BAD_SAMPLES_MAX:
                    self.bad_line_samples.append({
                        "error": "%s: %s" % (type(e).__name__, e),
                        "line": ln[:160].decode("utf-8", "replace"),
                    })
                sys.stderr.write("[hud_取证] bad json line #%d in %s: %s: %s (len=%d)\n" % (
                    self.bad_lines, self.path, type(e).__name__, str(e)[:120], len(ln)))
                sys.stderr.flush()
                continue
        return out


# ── 抓屏/时间 ────────────────────────────────────────────────────────────────
def _grab(box):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=(int(box[0]), int(box[1]), int(box[2]), int(box[3])), all_screens=True)


_FAST = {"sct": None}


def _grab_fast(box):
    """动效帧专用：mss 抓一块（失败退回 ImageGrab）。屏幕物理像素坐标。"""
    try:
        import mss
        from PIL import Image
        sct = _FAST["sct"]
        if sct is None:
            sct = mss.MSS()
            _FAST["sct"] = sct
        left = int(box[0])
        top = int(box[1])
        raw = sct.grab({"left": left, "top": top,
                        "width": int(box[2]) - left, "height": int(box[3]) - top})
        return Image.frombytes("RGB", raw.size, raw.rgb)
    except Exception:
        return _grab(box)


def _iso():
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)) + (".%03d" % int((t % 1) * 1000))


def _rect_wh_to_ltrb(v):
    """事件里的 [x,y,w,h] → (l,t,r,b)；失败 None。"""
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    try:
        x, y, w, h = [int(round(float(k))) for k in v]
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return [x, y, x + w, y + h]


def wait_baseline_ready(idle_min, timeout_s, poll=0.15, idle_getter=None, windows_getter=None):
    """等「停手 ≥ idle_min 且可见 GagaHudFrame 为 0」；超时抛 RuntimeError，绝不返回（m3）。"""
    if idle_getter is None:
        idle_getter = idle_ms
    if windows_getter is None:
        windows_getter = hud_windows
    t_end = time.time() + max(0.0, float(timeout_s))
    last_idle = -1
    last_n = -1
    while True:
        last_idle = idle_getter()
        last_n = len(windows_getter())
        if last_idle >= idle_min and last_n == 0:
            return
        if time.time() >= t_end:
            break
        time.sleep(poll)
    raise RuntimeError(
        "基线未就绪：%.2fs 内未满足 idle>=%dms 且 hud_windows()==0（当前 idle=%sms、可见 HUD 窗=%d），不抓基线"
        % (float(timeout_s), int(idle_min), last_idle, last_n))


def gif_frame_durations(path):
    """读回 GIF 每帧实际 duration（ms），以保存落盘后的文件为准（m2）。"""
    from PIL import Image
    out = []
    with Image.open(path) as im:
        n = int(getattr(im, "n_frames", 1))
        for i in range(n):
            im.seek(i)
            out.append(int(im.info.get("duration", 0) or 0))
    return out


class Verifier(object):
    def __init__(self, args):
        self.args = args
        self.out = os.path.abspath(args.out)
        self.tmp = os.path.join(self.out, "_anim_tmp")
        self.events = args.events or os.path.join(ROOT, "运行", "事件流.jsonl")
        self.hwnd = find_target(args.title, args.hwnd)
        self.records = []
        self.by_trace = {}
        self.base = None
        self.screen = None
        self.tail = None

    def prep(self):
        H._dpi_aware()
        os.makedirs(self.out, exist_ok=True)
        os.makedirs(self.tmp, exist_ok=True)
        if not os.path.exists(self.events):
            raise RuntimeError("事件流不存在: %s" % self.events)
        if not self.hwnd:
            raise RuntimeError("找不到目标窗（--title %r）" % self.args.title)
        if np is None:
            raise RuntimeError("numpy 不可用")
        sb = H.screen_box()
        self.screen = [int(sb[0]), int(sb[1]), int(sb[2]), int(sb[3])]
        # 等安静基线：HUD 可见窗为 0 且停手 ≥ idle_min（超时 = 明确失败，不抓脏基线；m3）
        wait_baseline_ready(self.args.idle_min, getattr(self.args, "baseline_timeout", 15.0))
        im = _grab(self.screen)
        self.base = np.asarray(im.convert("RGB"), dtype=np.uint8)
        return {
            "events": self.events, "out": self.out, "target_hwnd": int(self.hwnd),
            "target_title": _title_of(self.hwnd), "screen": self.screen,
            "baseline_idle_ms": idle_ms(), "baseline_hud_windows": hud_windows(),
            "baseline_ts": _iso(),
        }

    @staticmethod
    def _status_card(windows):
        """从 hud_windows() 结果里挑出状态卡（小窗）；框窗≈目标客户区大小。没有返回 None。"""
        for w in windows:
            r = w.get("rect") or []
            if len(r) == 4 and (r[2] - r[0]) < CARD_MAX_W and (r[3] - r[1]) < CARD_MAX_H:
                return w
        return None

    # 抓一张整屏、量边；找到框线就把图存 tmp 并返回 info（含 tmp_png）
    def _try_capture(self, rec, kind, windows=None):
        idl = idle_ms()
        if idl < self.args.idle_min:
            rec["skip"] = "user_active"
            return None
        sb = self.screen
        im = _grab(sb)
        arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
        client = client_rect(self.hwnd)
        m = measure_frame(arr, self.base, client)
        ws = hud_windows() if windows is None else windows
        info = {
            "ts": _iso(),
            "idle_ms": idl,
            "target_client_rect": client,
            "hud_windows": ws,
            "status_card": self._status_card(ws),
            "measured": m,
        }
        if m.get("found"):
            path = os.path.join(self.tmp, "%s_%s.png" % (kind, rec["trace"]))
            im.save(path)
            info["tmp_png"] = path
        return info

    def _anim_frame(self, rec):
        if idle_ms() < self.args.idle_min:
            rec["skip"] = "user_active"
            return False
        client = client_rect(self.hwnd)
        x0 = max(self.screen[0], client[0] - 6)
        y0 = max(self.screen[1], client[1] - 6)
        x1 = min(self.screen[2], client[2] + 6)
        y1 = min(self.screen[3], client[3] + 6)
        if x1 - x0 < 20 or y1 - y0 < 20:
            return False
        im = _grab_fast([x0, y0, x1, y1])
        from PIL import Image
        w = ANIM_WIDTH
        h = max(1, int(round(im.height * (float(w) / im.width))))
        im = im.resize((w, h), Image.BILINEAR)
        idx = len(rec["frames"])
        path = os.path.join(rec["anim_dir"], "%04d.png" % idx)
        im.save(path, compress_level=1)
        rec["frames"].append({"t": round(time.time() - rec["t_detect"], 3), "png": path})
        if len(rec["frames"]) >= MAX_ANIM_FRAMES:
            rec["anim_until"] = min(rec["anim_until"], time.time())
        return True

    def watch(self):
        tail = Tail(self.events)
        self.tail = tail
        t0 = time.time()
        deadline = t0 + float(self.args.seconds)
        try:
            while time.time() < deadline:
                now = time.time()
                for ev in tail.read():
                    tr = ev.get("trace")
                    ph = ev.get("phase")
                    th = ev.get("target_hwnd")
                    if ph == "start" and th and int(th) == int(self.hwnd):
                        rec = self.by_trace.get(tr)
                        if rec is None:
                            rec = {
                                "trace": tr, "verb": ev.get("verb"), "start_ev": ev,
                                "t_detect": now, "client": client_rect(self.hwnd),
                                "scan": None, "state": None, "want_state": None,
                                "end_ev": None, "t_end": None, "skip": None,
                                "frames": [], "last_scan": None, "last_state": None,
                            }
                            rec["next_scan_try"] = now + 0.02
                            rec["next_anim"] = now + 0.02
                            rec["anim_until"] = now + MAX_ANIM_S
                            rec["anim_dir"] = os.path.join(self.tmp, "anim_" + str(tr).replace("/", "_"))
                            os.makedirs(rec["anim_dir"], exist_ok=True)
                            if idle_ms() < self.args.idle_min:
                                rec["skip"] = "busy_at_start"
                            self.records.append(rec)
                            self.by_trace[tr] = rec
                    elif ph == "end" and tr in self.by_trace:
                        rec = self.by_trace[tr]
                        if rec["end_ev"] is None:
                            rec["end_ev"] = ev
                            rec["t_end"] = now
                            st = ev.get("state")
                            rec["want_state"] = ("ok" if st else "err") if isinstance(st, bool) else None
                            rec["next_state_try"] = now + 0.02
                            rec["anim_until"] = max(rec["anim_until"], now + ANIM_TAIL)

                for rec in self.records:
                    if rec.get("done") or rec.get("skip"):
                        continue
                    if rec["end_ev"] is None and time.time() - rec["t_detect"] > MAX_ANIM_S:
                        rec["skip"] = "no_end_timeout"
                        continue
                    if idle_ms() < self.args.idle_min:
                        rec["skip"] = "user_active"
                        continue
                    now = time.time()
                    # scan 态：end 未到、状态卡稳定出现后才抓（m1）
                    if rec["end_ev"] is None and rec["scan"] is None and now >= rec["next_scan_try"] and now <= rec["t_detect"] + 2.5:
                        ws = hud_windows()
                        card = self._status_card(ws)
                        if card is None:
                            rec["next_scan_try"] = now + 0.04
                            continue
                        if rec.get("card_seen") is None or rec.get("card_hwnd") != card["hwnd"]:
                            rec["card_seen"] = now
                            rec["card_hwnd"] = card["hwnd"]
                            rec["next_scan_try"] = now + CARD_STABLE_S
                            continue
                        if now - rec["card_seen"] < CARD_STABLE_S:
                            rec["next_scan_try"] = rec["card_seen"] + CARD_STABLE_S
                            continue
                        info = self._try_capture(rec, "scan", windows=ws)
                        rec["next_scan_try"] = now + 0.08
                        if info is None:
                            continue
                        rec["last_scan"] = info
                        if info["measured"].get("found"):
                            rec["scan"] = info
                    # 终态：end 已到且 state 明确
                    if rec["end_ev"] is not None and rec["want_state"] and rec["state"] is None and rec["next_state_try"] and now >= rec["next_state_try"] and now <= rec["t_end"] + 1.5:
                        info = self._try_capture(rec, rec["want_state"])
                        rec["next_state_try"] = now + 0.08
                        if info is None:
                            continue
                        rec["last_state"] = info
                        if info["measured"].get("found"):
                            rec["state"] = info
                    # anim 帧
                    if now >= rec["next_anim"] and now <= rec["anim_until"] and len(rec["frames"]) < MAX_ANIM_FRAMES:
                        rec["next_anim"] = now + ANIM_DT
                        self._anim_frame(rec)
                    # done 判据：该拿的都拿了，动效还要拍到 end 后 ANIM_TAIL 秒（罩住脉冲/回落）
                    if rec["scan"] is not None and (rec["want_state"] is None or rec["state"] is not None):
                        if rec["end_ev"] is not None and time.time() > rec["t_end"] + ANIM_TAIL + 0.05:
                            rec["done"] = True
                    if rec["end_ev"] is not None and rec["want_state"] and rec["state"] is None and time.time() > rec["t_end"] + 1.6:
                        rec["done"] = True
                time.sleep(0.01)
        finally:
            pass
        return self.finalize()

    def finalize(self):
        # 选三态：各取第一个 found 且偏差最小的记录
        chosen = {}
        for state in ("scan", "ok", "err"):
            cands = []
            for rec in self.records:
                if rec.get("skip"):
                    continue
                info = rec.get("scan") if state == "scan" else (rec.get("state") if rec.get("want_state") == state else None)
                if info and info["measured"].get("found"):
                    cands.append((info["measured"].get("max_abs_offset_px", 999), rec, info))
            if cands:
                cands.sort(key=lambda x: x[0])
                chosen[state] = (cands[0][1], cands[0][2])

        stamp = time.strftime("%H%M%S")
        files = {}
        for state, (rec, info) in chosen.items():
            verb = str(rec.get("verb") or "op").replace("/", "_")
            name = "%s_%s_%s.png" % (state, verb, stamp)
            dst = os.path.join(self.out, name)
            shutil.copyfile(info["tmp_png"], dst)
            m = info["measured"]
            ev = rec["start_ev"] if state == "scan" else rec["end_ev"]
            doc = {
                "file": name,
                "state": state,
                "trace": rec["trace"],
                "verb": rec.get("verb"),
                "target_hwnd": int(self.hwnd),
                "target_title": _title_of(self.hwnd),
                "target_rect": rec["start_ev"].get("target_rect"),
                "target_client_rect": info["target_client_rect"],
                "target_visible_rect": H.visible_rect(self.hwnd),
                "frame_edges_screen": m["peaks"],
                "frame_rect": [m["peaks"]["left"], m["peaks"]["top"], m["peaks"]["right"], m["peaks"]["bottom"]],
                "offsets_px": m["offsets_px"],
                "max_abs_offset_px": m["max_abs_offset_px"],
                "pass_le_2px": bool(m["max_abs_offset_px"] <= 2),
                "captured_at": info["ts"],
                "idle_ms": info["idle_ms"],
                "hud_windows": info["hud_windows"],
                "event": ev,
                "method": "diff vs idle baseline; peak column/row inside band of %d px around client edges; stroke centerline" % BAND,
            }
            with open(os.path.join(self.out, os.path.splitext(name)[0] + ".json"), "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, indent=2)
            files[state] = name

        # anim GIF：按 scan → ok → err 顺序拼所选记录的帧（同一 trace 的 scan/ok 共用记录，按路径去重）
        # m5：每帧带 state/trace 标记，anim_segments 写明每段 trace、状态与最终帧范围（含拼接点）
        anim_name = None
        anim_meta = {"frames": 0, "duration_ms": 0, "frame_durations_ms": [],
                     "total_duration_ms": 0, "requested_duration_ms": 0}
        anim_segments = []
        frame_entries = []
        tagged = []
        seen = set()
        for state in ("scan", "ok", "err"):
            if state in chosen:
                rec = chosen[state][0]
                for fr in rec["frames"]:
                    p = fr["png"]
                    if p in seen:
                        continue
                    seen.add(p)
                    tagged.append({"fr": fr, "state": state, "trace": rec["trace"], "verb": rec.get("verb")})
        if len(tagged) >= 4:
            from PIL import Image
            if len(tagged) > 45:
                idx = sorted(set(int(round(i)) for i in np.linspace(0, len(tagged) - 1, 45)))
                tagged = [tagged[i] for i in idx]
            frame_entries = [t["fr"] for t in tagged]
            for i, t in enumerate(tagged):
                if (anim_segments and anim_segments[-1]["trace"] == t["trace"]
                        and anim_segments[-1]["state"] == t["state"]):
                    anim_segments[-1]["frame_end"] = i
                    anim_segments[-1]["frames"] += 1
                else:
                    anim_segments.append({
                        "trace": t["trace"], "state": t["state"], "verb": t["verb"],
                        "frame_start": i, "frame_end": i, "frames": 1,
                    })
            dts = []
            for a, b in zip(frame_entries, frame_entries[1:]):
                if b["t"] > a["t"] and b["t"] - a["t"] < 1.0:
                    dts.append(b["t"] - a["t"])
            step = sorted(dts)[len(dts) // 2] if dts else ANIM_DT
            dur = int(round(max(50.0, min(400.0, step * 1000.0))))
            imgs = []
            for fr in frame_entries:
                with Image.open(fr["png"]) as im0:
                    imgs.append(im0.convert("RGB"))
            anim_name = "anim_3states_%s.gif" % stamp
            anim_path = os.path.join(self.out, anim_name)
            imgs[0].save(
                anim_path, save_all=True, append_images=imgs[1:],
                duration=dur, loop=0, optimize=True,
            )
            actual = gif_frame_durations(anim_path)
            if not actual:
                raise RuntimeError("GIF 写后读不回帧时长: %s" % anim_path)
            anim_meta = {
                "frames": len(actual),
                "duration_ms": actual[0],
                "frame_durations_ms": actual,
                "all_frames_equal": len(set(actual)) == 1,
                "total_duration_ms": sum(actual),
                "requested_duration_ms": dur,
            }

        # 收尾：等 GagaHudFrame 可见窗归 0（最多 8s）
        waits = []
        tw = time.time()
        while time.time() - tw < 8.0:
            hw = hud_windows()
            if not hw:
                break
            time.sleep(0.1)
        after = hud_windows()
        waits.append(round(time.time() - tw, 3))

        summary = {
            "ok": bool(all(s in files for s in ("scan", "ok", "err")) and anim_name and len(after) == 0),
            "out": self.out,
            "target_hwnd": int(self.hwnd),
            "target_title": _title_of(self.hwnd),
            "files": files,
            "anim": anim_name,
            "anim_frames": anim_meta["frames"],
            "anim_duration_ms": anim_meta["duration_ms"],
            "anim_frame_durations_ms": anim_meta["frame_durations_ms"],
            "anim_all_frames_equal": anim_meta.get("all_frames_equal", False),
            "anim_total_duration_ms": anim_meta["total_duration_ms"],
            "anim_requested_duration_ms": anim_meta["requested_duration_ms"],
            "anim_segments": anim_segments,
            "bad_lines": int(getattr(self.tail, "bad_lines", 0)),
            "bad_line_samples": list(getattr(self.tail, "bad_line_samples", [])),
            "states": {},
            "hud_windows_after_stop": after,
            "wait_s_for_zero": waits[0],
            "idle_ms_at_end": idle_ms(),
            "records": [],
        }
        for state, (rec, info) in chosen.items():
            m = info["measured"]
            summary["states"][state] = {
                "trace": rec["trace"], "verb": rec.get("verb"),
                "offsets_px": m["offsets_px"],
                "max_abs_offset_px": m["max_abs_offset_px"],
                "frame_edges_screen": m["peaks"],
                "target_client_rect": info["target_client_rect"],
                "idle_ms": info["idle_ms"],
            }
        for rec in self.records:
            summary["records"].append({
                "trace": rec["trace"], "verb": rec.get("verb"), "skip": rec.get("skip"),
                "scan_ok": bool(rec["scan"]), "state": rec.get("want_state") if rec["state"] else None,
                "last_scan": (rec["last_scan"] or {}).get("measured"),
                "last_state": (rec["last_state"] or {}).get("measured"),
                "frames": len(rec["frames"]),
                "start_ev": rec["start_ev"], "end_ev": rec["end_ev"],
            })
        with open(os.path.join(self.out, "summary.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        try:
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass
        return summary


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="产物目录（运行/hud/真机取证/<YYYYMMDD-HHMM>）")
    ap.add_argument("--events", default="", help="事件流 jsonl 路径（默认本仓 运行/事件流.jsonl）")
    ap.add_argument("--title", default="", help="目标窗标题片段（找真实窗口）")
    ap.add_argument("--hwnd", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--idle-min", type=int, default=IDLE_MIN_MS)
    ap.add_argument("--baseline-timeout", type=float, default=15.0,
                    help="等安静基线（停手≥idle_min 且 HUD 窗为 0）的超时秒数；超时明确失败")
    a = ap.parse_args(argv)
    v = Verifier(a)
    try:
        info = v.prep()
        print(json.dumps({"prep": info}, ensure_ascii=False))
        summary = v.watch()
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if summary.get("ok") else 1
    except Exception as e:
        print(json.dumps({"ok": False, "why": "%s: %s" % (type(e).__name__, e), "tb": traceback.format_exc()[-1500:]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
