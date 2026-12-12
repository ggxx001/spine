# -*- coding: utf-8 -*-
"""测试_兼容矩阵.py —— 坐标系兼容矩阵的实测脚本（靶窗自建自关，不碰桌面上任何东西）。

判据（每档缩放各跑一遍）：
  1) 10 个靶点 10/10 命中——命中以**靶窗自己写的 hits 日志**为准（被测方之外的证据）；
  2) 落点误差 ≤2px——每次点击前后各截一张图，点击后点位上出现的红点质心 vs 期望点；
  3) 点击一律走 spine CLI（python 脊髓统.py click ...），不直接调 SetCursorPos。

三档（2026-12-06 加 rel）：
  --mode scale      当前系统缩放下用**绝对坐标**打 10 个点（150% 是默认环境；100% 由外部改缩放后重跑）
  --mode rel        同一批靶点改用**相对客户区**给法：5 个 `--rel fx fy` 比例点 + 2 个客户区像素点
                    （`--x cx --y cy --rel`）+ 3 个「hwnd + 坐标.window_rect 取 client_origin」点；
                    frac 期望由测试侧独立复述口径（比例→[0,宽-1] 四舍五入），px 期望取靶窗自报的
                    rootx/rooty，并断言靶窗收到的客户区坐标恰是给的那对像素
                    （2026-12-06 fix-3 之前 px 期望直接调生产函数，被测与期望同源＝自证）
  --mode neg        负坐标用例：纯函数级（注入「副屏在主屏左侧」拓扑，断言不夹 0、能选对屏）+
                    **真跑 CLI**（本机单屏下 click/drag 负坐标必须拒；注入左侧副屏后同一条命令
                    不许再被 bad_point 误拒，回执 at 保留 -500，生产 _point_box 的 x 为负）
  --mode all        三个都跑

用法：
  python 测试_兼容矩阵.py --mode all --tag 150
  python 测试_兼容矩阵.py --mode rel --tag rel150
  python 测试_兼容矩阵.py --mode neg
输出：JSON（stdout 最后一行），原始明细写到 --out 指定的 json。
"""
import argparse
import ctypes
import json
import os
import queue
import random
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# 靶窗要按物理像素报坐标：Tk 创建前就把进程设成 per-monitor v2（Python 3.11 + Tk 8.6 认这个）
try:
    import 坐标 as XY
    _AW = XY.ensure_aware("pmv2")
except Exception:
    XY = None
    _AW = {"effective": "unknown"}

import tkinter as tk

SPINE = os.path.join(HERE, "脊髓统.py")
PY = sys.executable
TMP = os.path.join(r"D:\嘎嘎大鱼", "_tmp", "_compat_matrix")

BTN_W, BTN_H = 150, 96
COLS, ROWS = 5, 2
PAD = 12
CANVAS_W = COLS * BTN_W + (COLS + 1) * PAD
CANVAS_H = ROWS * BTN_H + (ROWS + 1) * PAD


# ------------------------------------------------------------------ 靶窗

class Target(object):
    """自建自关的靶窗：10 个画布按钮，点中哪个就由**按钮自己**写 hits 日志。"""

    def __init__(self, hits_path, n=10):
        self.hits_path = hits_path
        self.n = n
        self.title = "脊髓兼容矩阵-%d-%04d" % (os.getpid(), random.randint(0, 9999))
        self.root = tk.Tk()
        self.root.title(self.title)
        self.root.geometry("%dx%d+%d+%d" % (CANVAS_W, CANVAS_H, 80, 80))
        self.cv = tk.Canvas(self.root, width=CANVAS_W, height=CANVAS_H, bg="#f2f5f8",
                            highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.centers = {}
        for i in range(n):
            r, c = divmod(i, COLS)
            x0 = PAD + c * (BTN_W + PAD)
            y0 = PAD + r * (BTN_H + PAD)
            tag = "b%d" % i
            self.cv.create_rectangle(x0, y0, x0 + BTN_W, y0 + BTN_H, fill="#dfe6ee",
                                     outline="#8fa3b8", width=2, tags=(tag,))
            self.cv.create_text(x0 + BTN_W // 2, y0 + BTN_H // 2, text="靶 %d" % i,
                                fill="#22303c", font=("Microsoft YaHei UI", 16), tags=(tag,))
            self.centers[i] = (x0 + BTN_W // 2, y0 + BTN_H // 2)
            self.cv.tag_bind(tag, "<Button-1>", lambda e, i=i: self.on_click(i, e))
        self.root.update()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.update()

    def on_click(self, i, ev):
        """按钮侧记账：谁点了、打在客户区哪一点——落点像素另由截图判，这里是独立证据。"""
        try:
            rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
            abs_p = (rx + int(ev.x), ry + int(ev.y))
            exp = self.expected(i)
            rec = {"btn": i, "ev": [int(ev.x), int(ev.y)], "abs": list(abs_p),
                   "expect": list(exp),
                   "err": max(abs(abs_p[0] - exp[0]), abs(abs_p[1] - exp[1])),
                   "ts": time.strftime("%H:%M:%S")}
            with open(self.hits_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            # 落点红点：截图里找它，量「真落点 vs 期望点」
            self.cv.create_rectangle(abs_p[0] - rx - 3, abs_p[1] - ry - 3,
                                     abs_p[0] - rx + 3, abs_p[1] - ry + 3,
                                     fill="#ff0000", outline="#ff0000", tags=("dot",))
        except Exception:
            pass

    def clear_dots(self):
        self.cv.delete("dot")
        self.root.update()

    def expected(self, i):
        """期望屏幕点（物理像素）：客户区原点 + 画布中心。"""
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        cx, cy = self.centers[i]
        return (rx + cx, ry + cy)

    def pump(self, sec):
        t0 = time.time()
        while time.time() - t0 < sec:
            try:
                self.root.update()
            except Exception:
                break
            time.sleep(0.02)

    def close(self):
        try:
            self.root.destroy()
        except Exception:
            pass


# ------------------------------------------------------------------ 截图 / 红点

def grab(path):
    from PIL import ImageGrab
    im = ImageGrab.grab(all_screens=True)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)
    return im


def red_centroid(im, box):
    """在 box=(l,t,r,b)（全屏物理坐标）里找红点质心；没有返回 None。"""
    import numpy as np
    l, t, r, b = box
    arr = np.array(im.crop((l, t, r, b)).convert("RGB")).astype(int)
    m = (arr[:, :, 0] > 200) & (arr[:, :, 1] < 80) & (arr[:, :, 2] < 80)
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return (l + float(xs.mean()), t + float(ys.mean()), int(m.sum()))


def win_box(title):
    """找标题为 title 的可见顶层窗口矩形（物理像素）。"""
    u = ctypes.windll.user32
    found = []
    E = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                if b.value == title:
                    found.append(h)
        return True

    u.EnumWindows(E(cb), 0)
    if not found:
        return None, None
    r = wintypes.RECT()
    u.GetWindowRect(wintypes.HWND(found[0]), ctypes.byref(r))
    return found[0], (int(r.left), int(r.top), int(r.right), int(r.bottom))


# ------------------------------------------------------------------ spine 点击

def spine_click(title, x, y, timeout=25):
    """跑一次真实点击（spine CLI），返回 (rc, dict, 原文)。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    p = subprocess.run([PY, SPINE, "click", "--window", title, "--x", str(x), "--y", str(y)],
                       capture_output=True, timeout=timeout, env=env,
                       cwd=HERE, creationflags=0x08000000)
    out = (p.stdout or b"").decode("utf-8", "replace")
    d = None
    for line in reversed([l.strip() for l in out.splitlines() if l.strip()]):
        if line.startswith("{"):
            try:
                d = json.loads(line)
                break
            except Exception:
                continue
    return p.returncode, d or {}, out


# ------------------------------------------------------------------ 缩放档用例

def run_scale(tag, n=10, outdir=TMP):
    os.makedirs(outdir, exist_ok=True)
    hits = os.path.join(outdir, "hits_%s.jsonl" % tag)
    if os.path.exists(hits):
        os.remove(hits)
    res = {"mode": "scale", "tag": tag, "n": n, "dpi_aware": _AW, "cases": []}
    tgt = None
    try:
        tgt = Target(hits)
        hwnd, box = win_box(tgt.title)
        # 等窗口稳定（置前 + 画完）
        tgt.pump(1.2)
        hwnd, box = win_box(tgt.title)
        res["window"] = {"title": tgt.title, "hwnd": hwnd, "rect": list(box) if box else None}
        try:
            res["window_dpi"] = XY.dpi_of_window(hwnd) if (XY and hwnd) else None
            res["scale_at"] = XY.scale_at(tgt.expected(0)[0], tgt.expected(0)[1]) if XY else None
        except Exception:
            pass

        for i in range(n):
            exp = tgt.expected(i)
            tgt.clear_dots()
            tgt.pump(0.15)
            pre = grab(os.path.join(outdir, "pre_%s_%d.png" % (tag, i)))
            pre_dot = red_centroid(pre, (exp[0] - 12, exp[1] - 12, exp[0] + 12, exp[1] + 12))

            q = queue.Queue()
            th = threading.Thread(target=lambda: q.put(spine_click(tgt.title, exp[0], exp[1])))
            th.start()
            # 边等边泵 Tk：不泵的话点击消息排在队列里，spine 判「画面没变化」
            while th.is_alive():
                tgt.pump(0.05)
            th.join()
            rc, d, raw = q.get()
            tgt.pump(0.25)

            post = grab(os.path.join(outdir, "post_%s_%d.png" % (tag, i)))
            dot = red_centroid(post, (exp[0] - 30, exp[1] - 30, exp[0] + 30, exp[1] + 30))
            err = None
            if dot:
                err = max(abs(dot[0] - exp[0]), abs(dot[1] - exp[1]))
            hit = False
            try:
                with open(hits, "r", encoding="utf-8") as f:
                    for line in f:
                        rec = json.loads(line)
                        if rec.get("btn") == i:
                            hit = True
                            break
            except Exception:
                hit = False
            case = {"i": i, "expect": list(exp), "spine_rc": rc,
                    "spine_ok": bool(d.get("ok")), "spine_why": (d.get("why") or d.get("error") or "")[:120],
                    "hit": hit, "pre_red": pre_dot is not None,
                    "dot": [round(dot[0], 1), round(dot[1], 1)] if dot else None,
                    "err_px": err, "pass": bool(hit and err is not None and err <= 2)}
            res["cases"].append(case)
            print("  [%s] 靶 %d 命中=%s 误差=%s spine_ok=%s %s" %
                  (tag, i, hit, err, d.get("ok"), (case["spine_why"] or "")[:60]), flush=True)
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, e)
        res["trace"] = traceback.format_exc()[-1200:]
    finally:
        if tgt is not None:
            tgt.close()
        time.sleep(0.3)
    cases = res.get("cases", [])
    res["hits"] = sum(1 for c in cases if c.get("hit"))
    res["errors"] = [c.get("err_px") for c in cases]
    res["max_err"] = max([c["err_px"] for c in cases if c.get("err_px") is not None] or [None]) \
        if any(c.get("err_px") is not None for c in cases) else None
    res["pass"] = bool(cases) and len(cases) == n and res["hits"] == n and \
        all(c.get("pass") for c in cases)
    return res


def spine_click_rel(title, frac=None, xy=None, timeout=25):
    """相对客户区的真实点击：frac=[fx,fy] 走 `--rel fx fy`（比例）；xy=[cx,cy] 走 `--x cx --y cy --rel`（客户区像素）。"""
    if frac is not None:
        tail = ["--rel", ("%.6f" % frac[0]).rstrip("0").rstrip("."),
                ("%.6f" % frac[1]).rstrip("0").rstrip(".")]
    else:
        tail = ["--x", str(xy[0]), "--y", str(xy[1]), "--rel"]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    p = subprocess.run([PY, SPINE, "click", "--window", title] + tail,
                       capture_output=True, timeout=timeout, env=env,
                       cwd=HERE, creationflags=0x08000000)
    out = (p.stdout or b"").decode("utf-8", "replace")
    d = None
    for line in reversed([l.strip() for l in out.splitlines() if l.strip()]):
        if line.startswith("{"):
            try:
                d = json.loads(line)
                break
            except Exception:
                continue
    return p.returncode, d or {}, out


def click_and_pump(tgt, fn):
    """后台线程跑一次 spine 点击，主线程泵 Tk（不泵的话点击消息排在队列里，spine 判「画面没变化」）。"""
    q = queue.Queue()
    th = threading.Thread(target=lambda: q.put(fn()))
    th.start()
    while th.is_alive():
        tgt.pump(0.05)
    th.join()
    return q.get()


# ------------------------------------------------------------------ rel（相对客户区）档用例

# 10 个点，三种给法各覆盖到：5 比例 rel + 2 客户区像素 rel + 3 hwnd/window_rect 绝对点。
# 每个靶按钮只用一次（b0..b9 各一），点间距 ≥150px，不会撞上「同一点 60s 内 3 次」的重复闸。
REL_PLAN = [
    ("frac", (87, 60), 0, "比例 rel → 靶0"),
    ("frac", (411, 60), 2, "比例 rel → 靶2"),
    ("frac", (735, 60), 4, "比例 rel → 靶4"),
    ("frac", (87, 168), 5, "比例 rel → 靶5"),
    ("frac", (735, 168), 9, "比例 rel → 靶9"),
    ("px", (249, 60), 1, "客户区像素 rel → 靶1"),
    ("px", (573, 168), 8, "客户区像素 rel → 靶8"),
    ("abs", (573, 60), 3, "hwnd+window_rect/client_origin → 靶3"),
    ("abs", (249, 168), 6, "hwnd+window_rect/client_origin → 靶6"),
    ("abs", (411, 168), 7, "hwnd+window_rect/client_origin → 靶7"),
]


def run_rel(tag, n=10, outdir=TMP):
    """`--rel` 与「hwnd + 坐标.window_rect 取 client_origin」两条路径的恒等映射实测。

    判据与 run_scale 相同（靶窗 hits 日志命中 + 截图标定红点误差 ≤2px），另外：
      · frac 点：期望点由**测试侧独立复述口径**算出：客户区 [0,1] 比例映射到 `[0, 宽-1]`
        再四舍五入（`int((cw-1)*fx + 0.5)`），不调用生产函数（2026-12-06 fix-3，m2）；
      · px 点：期望点用**靶窗侧记录**——Tk 自报的客户区原点 rootx/rooty + 客户区像素，
        并断言靶窗收到的客户区坐标 `ev` 恰好等于给的那对像素（这才是换算对不对的证据）；
        原来期望直接调 `坐标.client_to_screen()`，被测换算与期望同一份，恒绿（2026-12-06 fix-3，m2）；
      · abs 点：落点由 `坐标.client_origin(hwnd)` 给，同时断言 `坐标.window_rect(hwnd)` 包含该点、
        且 client_origin 与 Tk 自报 rootx/rooty 一致（≤1px）——window_rect 被改坏时这三条会红。
    """
    os.makedirs(outdir, exist_ok=True)
    hits = os.path.join(outdir, "hits_%s.jsonl" % tag)
    if os.path.exists(hits):
        os.remove(hits)
    res = {"mode": "rel", "tag": tag, "n": n, "dpi_aware": _AW, "cases": [], "paths": {}}
    tgt = None
    try:
        tgt = Target(hits)
        tgt.pump(1.0)
        hwnd, box = win_box(tgt.title)
        if not hwnd:
            raise RuntimeError("靶窗没找到（win_box 返回 None）")
        co = XY.client_origin(hwnd)
        cr = XY.client_rect(hwnd)
        wr = XY.window_rect(hwnd)
        if not (co and cr):
            raise RuntimeError("取不到靶窗客户区：client_origin=%r client_rect=%r" % (co, cr))
        cw, ch = cr[2], cr[3]
        res["window"] = {"title": tgt.title, "hwnd": hwnd, "rect": list(box) if box else None,
                         "window_rect": list(wr) if wr else None,
                         "client_origin": list(co), "client_size": [cw, ch]}
        res["window_dpi"] = XY.dpi_of_window(hwnd) if XY else None
        plan = REL_PLAN[:n]
        for i, (kind, pt, bi, note) in enumerate(plan):
            px, py = int(pt[0]), int(pt[1])
            if kind == "frac":
                fx, fy = (px + 0.5) / float(cw), (py + 0.5) / float(ch)
                # 2026-12-06 fix-3（m2）：期望改成测试侧独立复述生产口径——
                # 比例 [0,1] 映射到客户区 [0, 宽-1] 再四舍五入（原来 int(cw*fx)，fx=1 时越界 1px）。
                # 不调生产函数，否则被测和期望是同一份代码，改坏了也不红。
                exp = (co[0] + int((cw - 1) * fx + 0.5), co[1] + int((ch - 1) * fy + 0.5))
                call = (lambda: spine_click_rel(tgt.title, frac=[fx, fy]))
                given = {"rel": [round(fx, 6), round(fy, 6)]}
            elif kind == "px":
                # 2026-12-06 fix-3（m2）：期望改由靶窗侧记录给出（Tk 自报客户区原点 + 客户区像素），
                # 不再调 坐标.client_to_screen —— 那是被测方，期望和被测同一份等于自证。
                exp = (tgt.root.winfo_rootx() + px, tgt.root.winfo_rooty() + py)
                call = (lambda: spine_click_rel(tgt.title, xy=[px, py]))
                given = {"client_px": [px, py]}
            else:
                exp = (co[0] + px, co[1] + py)
                call = (lambda: spine_click(tgt.title, exp[0], exp[1]))
                given = {"abs": [exp[0], exp[1]]}
            given["btn"] = bi
            given["note"] = note

            tgt.clear_dots()
            tgt.pump(0.15)
            pre = grab(os.path.join(outdir, "pre_%s_%d.png" % (tag, i)))
            pre_dot = red_centroid(pre, (exp[0] - 12, exp[1] - 12, exp[0] + 12, exp[1] + 12))

            rc, d, raw = click_and_pump(tgt, call)
            tgt.pump(0.25)

            post = grab(os.path.join(outdir, "post_%s_%d.png" % (tag, i)))
            dot = red_centroid(post, (exp[0] - 30, exp[1] - 30, exp[0] + 30, exp[1] + 30))
            err = max(abs(dot[0] - exp[0]), abs(dot[1] - exp[1])) if dot else None
            hit = False
            hit_rec = None
            try:
                with open(hits, "r", encoding="utf-8") as f:
                    for line in f:
                        rec = json.loads(line)
                        if rec.get("btn") == bi:
                            hit = True
                            hit_rec = rec
                            break
            except Exception:
                hit = False

            extra = {}
            extra["hit_btn"] = bi
            if hit_rec:
                extra["btn_ev_err"] = hit_rec.get("err")
            ok_extra = True
            if kind == "px":
                # 2026-12-06 fix-3（m2）：px 点除了「命中 + 红点误差」，再断言靶窗收到的
                # 客户区坐标**恰好**是给的那对像素——换算错 1px 就红，不靠期望值与生产同源。
                extra = {"btn_ev": (hit_rec or {}).get("ev"),
                         "btn_abs": (hit_rec or {}).get("abs"),
                         "expect_from": "靶窗自报 rootx/rooty + 客户区像素"}
                ok_extra = bool(hit_rec) and list((hit_rec or {}).get("ev") or []) == [px, py]
                if not ok_extra:
                    extra["fail_reason"] = "靶窗收到的客户区坐标 %r ≠ 给的像素 %r（换算错位）" % (
                        (hit_rec or {}).get("ev"), [px, py])
            if kind == "abs":
                extra = {"rect_contains": bool(wr) and wr[0] <= exp[0] < wr[2] and wr[1] <= exp[1] < wr[3],
                         "co_vs_tk": [abs(co[0] - tgt.root.winfo_rootx()),
                                      abs(co[1] - tgt.root.winfo_rooty())],
                         "window_rect": list(wr) if wr else None}
                ok_extra = bool(extra["rect_contains"]) and max(extra["co_vs_tk"]) <= 1
                if not extra["rect_contains"]:
                    extra["fail_reason"] = "client_origin 落点不在 坐标.window_rect 内（window_rect 改了？）"
                elif max(extra["co_vs_tk"]) > 1:
                    extra["fail_reason"] = "client_origin 与 Tk rootx/rooty 差 >1px"

            case = {"i": i, "kind": kind, "given": given, "expect": list(exp),
                    "spine_rc": rc, "spine_ok": bool(d.get("ok")),
                    "spine_why": (d.get("why") or d.get("error") or "")[:120],
                    "hit": hit, "pre_red": pre_dot is not None,
                    "dot": [round(dot[0], 1), round(dot[1], 1)] if dot else None,
                    "err_px": err}
            case.update(extra)
            case["pass"] = bool(hit and err is not None and err <= 2 and ok_extra)
            res["cases"].append(case)
            print("  [%s] %s 命中=%s 误差=%s spine_ok=%s %s" %
                  (tag, given["note"], hit, err, d.get("ok"), (case["spine_why"] or "")[:60]), flush=True)
    except Exception as e:
        res["error"] = "%s: %s" % (type(e).__name__, e)
        res["trace"] = traceback.format_exc()[-1200:]
    finally:
        if tgt is not None:
            tgt.close()
        time.sleep(0.3)
    cases = res.get("cases", [])
    res["paths"] = {"rel_frac": sum(1 for c in cases if c.get("kind") == "frac"),
                    "rel_px": sum(1 for c in cases if c.get("kind") == "px"),
                    "win_abs": sum(1 for c in cases if c.get("kind") == "abs")}
    res["hits"] = sum(1 for c in cases if c.get("hit"))
    res["max_err"] = max([c["err_px"] for c in cases if c.get("err_px") is not None] or [None]) \
        if any(c.get("err_px") is not None for c in cases) else None
    res["pass"] = bool(cases) and len(cases) == min(n, len(REL_PLAN)) and res["hits"] == len(cases) and \
        all(c.get("pass") for c in cases) and \
        res["paths"]["rel_frac"] >= 5 and res["paths"]["rel_px"] >= 2 and res["paths"]["win_abs"] >= 3
    return res


# ------------------------------------------------------------------ 负坐标（纯函数级 + 真跑 CLI）

# 2026-12-06 fix-3（C2）：模拟「副屏在主屏左侧」时，真起一个子进程，把 user32.GetSystemMetrics
# 换成只在 76..79 上返回假虚拟屏的函数，然后跑**同一个** 脊髓统.main()——
# 走的是完整 CLI 路径（参数解析 → 校验 → guard_common → --dry 回执），不是只调一个函数。
_VS_RUNNER = r"""import ctypes, importlib.util, json, sys
VS = __VS__
u = ctypes.windll.user32
_real = u.GetSystemMetrics
def _fake(i):
    if i == 76: return VS[0]
    if i == 77: return VS[1]
    if i == 78: return VS[2]
    if i == 79: return VS[3]
    return _real(i)
u.GetSystemMetrics = _fake
sys.path.insert(0, __HERE__)
spec = importlib.util.spec_from_file_location("sui_vs", __SPINE__)
m = importlib.util.module_from_spec(spec)
sys.modules["sui_vs"] = m
spec.loader.exec_module(m)
sys.argv = ["脊髓统.py"] + sys.argv[1:]
try:
    rc, blob = m.main()
except SystemExit as e:
    rc, blob = int(e.code or 0), ""
sys.stdout.write((blob or "") + "\n")
try:
    _bx = list(m._point_box(-500, 300))
except Exception as e:
    _bx = ["err", type(e).__name__ + ": " + str(e)]
sys.stdout.write(json.dumps({"__point_box__": _bx, "__rc__": rc}) + "\n")
sys.exit(rc if isinstance(rc, int) else 0)
"""


def _run_cli(argv, vs=None):
    """真跑 CLI。vs 给定时用 _VS_RUNNER 注入假虚拟屏。返回 (rc, 回执 dict, 附加 dict)。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    if vs is None:
        cmd = [PY, SPINE] + list(argv)
    else:
        code = (_VS_RUNNER.replace("__VS__", repr(tuple(vs)))
                         .replace("__HERE__", repr(HERE))
                         .replace("__SPINE__", repr(SPINE)))
        cmd = [PY, "-c", code] + list(argv)
    p = subprocess.run(cmd, capture_output=True, timeout=150, env=env, cwd=HERE,
                       creationflags=0x08000000)
    txt = (p.stdout or b"").decode("utf-8", "replace")
    d, extra = None, {}
    for line in reversed([x.strip() for x in txt.splitlines() if x.strip().startswith("{")]):
        try:
            j = json.loads(line)
        except Exception:
            continue
        if isinstance(j, dict) and "__point_box__" in j:
            extra = j
            continue
        d = j
        break
    if d is None and p.returncode not in (0, None):
        d = {"stderr": (p.stderr or b"").decode("utf-8", "replace")[-300:]}
    return p.returncode, d, extra


def run_neg():
    """给 window_rect / in_screen / css_to_screen 喂负坐标，断言不夹 0、能选对屏。

    本机只有一块屏（AskLink 副屏没挂载），所以这里注入一套「副屏在主屏左侧」的拓扑：
      · 副屏 A：(-1680, 0, 0, 1050)  dpi 96  scale 1.0
      · 主屏 B：(0, 0, 2560, 1440)   dpi 144 scale 1.5
    注入只替换 monitors()/virtual_screen()，被测函数本体不动。
    """
    import importlib
    XYm = importlib.import_module("坐标")
    real_monitors, real_vs = XYm.monitors, XYm.virtual_screen
    MON = [
        {"device": r"\\.\DISPLAYA", "rect": [-1680, 0, 0, 1050], "work": [-1680, 0, 0, 990],
         "primary": False, "dpi": 96, "scale": 1.0},
        {"device": r"\\.\DISPLAYB", "rect": [0, 0, 2560, 1440], "work": [0, 0, 2560, 1368],
         "primary": True, "dpi": 144, "scale": 1.5},
    ]
    VS = (-1680, 0, 2560, 1440)
    XYm.monitors = lambda: [dict(m) for m in MON]
    XYm.virtual_screen = lambda: VS
    out = {"mode": "neg", "cases": []}

    def chk(name, got, want):
        ok = got == want
        out["cases"].append({"case": name, "got": got, "want": want, "pass": ok})
        print("  [neg] %-42s got=%r want=%r %s" % (name, got, want, "PASS" if ok else "FAIL"), flush=True)

    try:
        # 2026-12-06 fix-3（m3）：这三条原来把打桩函数的返回值再抄一遍当期望（被测与期望同源，
        # 打桩写错也恒绿）。改成测试侧独立算：虚拟屏 = 各屏矩形的并集；屏内 = 落在任一矩形里。
        _vs_exp = (min(m["rect"][0] for m in MON), min(m["rect"][1] for m in MON),
                   max(m["rect"][2] for m in MON), max(m["rect"][3] for m in MON))

        def _in_exp(p):
            return any(m["rect"][0] <= p[0] < m["rect"][2] and m["rect"][1] <= p[1] < m["rect"][3]
                       for m in MON)

        chk("virtual_screen 由各屏矩形并集推出", list(XYm.virtual_screen()), list(_vs_exp))
        chk("in_screen(-500,300) 与矩并集一致", XYm.in_screen(-500, 300), _in_exp((-500, 300)))
        chk("in_screen(-1800,300) 屏外", XYm.in_screen(-1800, 300), _in_exp((-1800, 300)))
        chk("in_screen(-1800,300)=False（独立推）", _in_exp((-1800, 300)), False)
        chk("in_screen(100,100) 主屏内", XYm.in_screen(100, 100), _in_exp((100, 100)))
        chk("monitor_at(-500,300) 选副屏", (XYm.monitor_at(-500, 300) or {}).get("device"), r"\\.\DISPLAYA")
        chk("monitor_at(1200,700) 选主屏", (XYm.monitor_at(1200, 700) or {}).get("device"), r"\\.\DISPLAYB")
        chk("scale_at(-500,300)=1.0", XYm.scale_at(-500, 300), 1.0)
        chk("scale_at(1200,700)=1.5", XYm.scale_at(1200, 700), 1.5)
        chk("scale_for_rect 负坐标矩形→副屏 1.0",
            XYm.scale_for_rect([-1600, 100, -200, 900]), 1.0)
        # css_to_screen：副屏上的网页视口（CSS 原点在屏幕 -1680 处，scale=1.0）
        chk("css_to_screen 副屏不夹 0",
            XYm.css_to_screen([10, 20, 100, 40], (-1680.0, 0.0), 1.0), [-1670, 20, 100, 40])
        chk("css_to_screen 主屏 150%",
            XYm.css_to_screen([10, 20, 100, 40], XYm.Viewport((0, 0), (1.5, 1.5)), 1.5),
            [15, 30, 150, 60])
        # window_rect：把 GetWindowRect 打桩成「窗口在副屏上」，断言不夹 0
        u = ctypes.windll.user32
        orig = u.GetWindowRect
        try:
            def fake(hwnd, ptr):
                # 故意伸出虚拟屏左/上：未裁剪时必须原样保留负值，clamp=True 时必须被切到 (-1680, 0)
                rc = ctypes.cast(ptr, ctypes.POINTER(wintypes.RECT)).contents
                rc.left, rc.top, rc.right, rc.bottom = -2000, -100, -500, 700
                return 1
            u.GetWindowRect = fake
            unclamped = XYm.window_rect(1, clamp=False)
            clamped = XYm.window_rect(1, clamp=True)
        finally:
            u.GetWindowRect = orig
        chk("window_rect 不夹 0（负坐标原样）", list(unclamped or []), [-2000, -100, -500, 700])
        chk("window_rect(clamp=True) 与虚拟屏求交", list(clamped or []), [-1680, 0, -500, 700])
        # 2026-12-06：drag 的越界判定改成与 click 同一份（虚拟屏、左闭右开，不夹 0）——补负坐标用例
        import 脊髓统 as SP
        chk("drag 起点(-500,300) 负坐标放行", SP._drag_bounds_error("起点", -500, 300), None)
        chk("drag 终点(-500,300) 负坐标放行", SP._drag_bounds_error("终点", -500, 300), None)
        _bad_d = SP._drag_bounds_error("终点", 2600, 300) or {}
        chk("drag 终点(2600,300) 越界拒绝", _bad_d.get("reason"), "bad_point")
        chk("drag 拒绝回执带虚拟屏矩形", _bad_d.get("screen_rect"), [-1680, 0, 2560, 1440])
        chk("drag 起点(-1800,300) 屏外拒绝", bool(SP._drag_bounds_error("起点", -1800, 300)), True)
        # 2026-12-06 fix-2（C3）：快照框/证据框不许夹 0——负坐标原样保留，只与虚拟屏求交。
        # 夹 0 的话 x=-500 的证据框会变成 (0,…)，量到的是 580px 外的画面，pixel_changed 就成假。
        chk("证据框 x=-500 时 x0 仍是负数",
            list(SP._intersect_screen((-500 - 200, 300 - 150, -500 + 200, 300 + 150))),
            [-700, 150, -300, 450])
        chk("_point_box(-500,300) 不夹 0",
            list(SP._point_box(-500, 300)), [-580, 240, -420, 360])
        chk("完全在虚拟屏左侧的框原样交回（不挪到 0）",
            list(SP._intersect_screen((-3000, -100, -2500, 100))), [-3000, -100, -2500, 100])
        chk("跨屏边界只切到虚拟屏左缘",
            list(SP._intersect_screen((-2000, -100, -1500, 100))), [-1680, 0, -1500, 100])
    finally:
        XYm.monitors, XYm.virtual_screen = real_monitors, real_vs
    # ── 2026-12-06 fix-3（C2）：负坐标必须**真跑 CLI**，不接受「只测函数」────────────
    # (a) 本机单屏拓扑：负坐标在虚拟屏外 → 必须拒，且回执带 4 元 screen_rect。
    try:
        rc, d, _ = _run_cli(["click", "--x", "-500", "--y", "300", "--dry"])
        chk("CLI click 负坐标被拒（rc,reason）", (rc, (d or {}).get("reason")), (2, "bad_point"))
        chk("CLI click 回执带 4 元 screen_rect", len((d or {}).get("screen_rect") or []), 4)
        rc, d, _ = _run_cli(["drag", "--x", "-500", "--y", "200", "--x2", "-400", "--y2", "200", "--dry"])
        chk("CLI drag 负坐标被拒（rc,reason）", (rc, (d or {}).get("reason")), (2, "bad_point"))
        chk("CLI drag 回执带 4 元 screen_rect", len((d or {}).get("screen_rect") or []), 4)
    except Exception as e:
        chk("CLI 负坐标（真实拓扑）跑通", "err:%s" % e, "ok")
    # (b) 注入「副屏在主屏左侧」后，同一条负坐标命令**不许**再被 bad_point 拒——
    #     证明判的是虚拟屏而不是 0..宽；回执照原样保留负坐标，证据框 x 为负。
    try:
        rc, d, extra = _run_cli(["click", "--x", "-500", "--y", "300", "--dry"], vs=VS)
        chk("CLI click -500（左侧副屏）rc", rc, 0)
        chk("CLI click -500 回执 at 保留负坐标", list((d or {}).get("at") or []), [-500, 300])
        chk("CLI click -500 没被 bad_point 拒", (d or {}).get("reason"), None)
        _bx = (extra or {}).get("__point_box__") or []
        chk("证据框 x 为负（生产 _point_box）", bool(_bx) and _bx[0] < 0, True)
        chk("_point_box(-500,300) 与虚拟屏求交", list(_bx), [-580, 240, -420, 360])
        rc, d2, _ = _run_cli(["drag", "--x", "-500", "--y", "200", "--x2", "-400", "--y2", "200",
                              "--dry"], vs=VS)
        chk("CLI drag -500 没被 bad_point 误拒",
            "bad_point" in str((d2 or {}).get("reason")) or "bad_point" in str((d2 or {}).get("why")),
            False)
        # drag 现在还有一条与负坐标无关的前置：必须给 --window（这条在正坐标上照样拒）。
        # 差分对照：把同一组坐标平移到正数，回执里的拒因必须逐字相同——
        # 相同就说明负坐标这一路除了「没被误拒」以外，和正坐标走的是同一条判定。
        rc_p, dp, _ = _run_cli(["drag", "--x", "500", "--y", "200", "--x2", "600", "--y2", "200",
                                "--dry"], vs=VS)
        chk("负坐标 drag 与正坐标 drag 拒因一致", (d2 or {}).get("why"), (dp or {}).get("why"))
        # 2026-12-06 fix-4（C2 m11）：注入拓扑下 drag 原来只有「不被误拒」的否定断言，
        # 补一条**越界正例**：虚拟屏左缘是 -1680，起点 -2000 必须仍被判越界，且回执带同一份虚拟屏矩形。
        # 判据不放松：负数放行只到虚拟屏边界，边界外照样 rc=2 bad_point。
        rc_o, do, _ = _run_cli(["drag", "--x", "-2000", "--y", "200", "--x2", "-1900", "--y2", "200",
                                "--dry"], vs=VS)
        chk("注入拓扑下 drag 起点 -2000（越界）仍被拒", (rc_o, (do or {}).get("reason")),
            (2, "bad_point"))
        # VS 是 (x, y, w, h)：回执里的矩形是 (left, top, right, bottom)，故右/下是 x+w / y+h
        chk("越界回执的 screen_rect 就是注入的虚拟屏", list((do or {}).get("screen_rect") or []),
            [int(VS[0]), int(VS[1]), int(VS[0]) + int(VS[2]), int(VS[1]) + int(VS[3])])
        rc_o2, do2, _ = _run_cli(["drag", "--x", "-500", "--y", "200", "--x2", "2900", "--y2", "200",
                                  "--dry"], vs=VS)
        chk("注入拓扑下 drag 终点 2900（>2560）仍被拒", (rc_o2, (do2 or {}).get("reason")),
            (2, "bad_point"))
    except Exception as e:
        chk("CLI 负坐标（注入左侧副屏）跑通", "err:%s" % e, "ok")
    out["pass"] = all(c["pass"] for c in out["cases"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="all", choices=["scale", "rel", "neg", "all"])
    ap.add_argument("--tag", default="150")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    res = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "aware": _AW,
           "host": {"monitors": XY.monitors() if XY else None,
                    "virtual": list(XY.virtual_screen()) if XY else None,
                    "self": XY.is_elevated(None) if XY else None}}
    if a.mode in ("neg", "all"):
        res["neg"] = run_neg()
    if a.mode in ("rel", "all"):
        res["rel"] = run_rel(a.tag, a.n)
    if a.mode in ("scale", "all"):
        res["scale"] = run_scale(a.tag, a.n)
    res["pass"] = all([res.get(k, {}).get("pass") for k in ("neg", "rel", "scale") if k in res])
    out = a.out or os.path.join(TMP, "matrix_%s.json" % a.tag)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: res[k] for k in ("pass",) if k in res} |
                     {"neg_pass": res.get("neg", {}).get("pass"),
                      "rel_pass": res.get("rel", {}).get("pass"),
                      "rel_paths": res.get("rel", {}).get("paths"),
                      "rel_hits": res.get("rel", {}).get("hits"),
                      "scale_pass": res.get("scale", {}).get("pass"),
                      "hits": res.get("scale", {}).get("hits"),
                      "max_err": res.get("scale", {}).get("max_err"),
                      "out": out}, ensure_ascii=False))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
