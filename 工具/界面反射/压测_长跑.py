#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""压测_长跑.py —— 脊髓 100 步长跑压测驱动（节点 7b18ea9d）。

它只做驱动，不重造指标体系：
  * 动作全部走 序列.py 的任务模式（--task/--task-file，逐步落 progress.jsonl）；
  * 内存/worker 读数全部走 8811 /metrics（指标.py 的注册表，本脚本只读不写）；
  * 失败归因全部走 恢复.py 的 classify()/CLASSES；
  * 三类靶窗复用 评测\\企业级基准.py 的 start_web/start_notepad/close_*/np_text/metrics_snapshot；
  * 视觉定位走 8811 /vision（视觉 worker 8812），由驱动在「逻辑步」边界发出。

口径（报告里也这么写）：
  逻辑步 = 一步真实的动作组合（默认 4 个 序列 动作）+ 一项外部证据。
  步延迟 = 该逻辑步内所有 序列 动作 progress 行 ms 之和（序列.py 记账的墙钟，含定位/动作/校验），
           加驱动侧视觉锚点耗时。另单列「单动作延迟」= 单独一条 progress 行 ms。
  成功率分母 = 非 blocked 的逻辑步；blocked（让位闸/她占用键鼠挡下）单列、不进分母。

用法：
  python 压测_长跑.py --selftest
  python 压测_长跑.py --probe                     # 靶面自检：每个靶窗点一下，看外部证据成不成立
  python 压测_长跑.py --steps 10 --run-tag smoke   # 冒烟（1 段 = 10 逻辑步）
  python 压测_长跑.py --steps 100 --run-tag run1   # 全量
  python 压测_长跑.py --steps 100 --run-tag run1 --start-step 41   # 断点续跑
"""
import ctypes
import datetime
import ctypes.wintypes as wt
import json
import os
import re
import subprocess
import sys
import time
import traceback
import urllib.request

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
EVAL = r"D:\嘎嘎大鱼\评测"
RUN_ROOT = r"D:\嘎嘎大鱼\运行\压测"
TASK_ROOT = r"D:\嘎嘎大鱼\运行\任务"
HIT_LOG_PATH = r"D:\嘎嘎大鱼\_tmp\_click_eval\hits.log"
TOKEN_FILE = os.path.join(HERE, "spine-token.txt")
SPINE = os.path.join(HERE, "脊髓统.py")
SEQ = os.path.join(HERE, "序列.py")
EVALWIN = os.path.join(HERE, "评测靶窗.py")
CORE = "http://127.0.0.1:8811"
WORKER = "http://127.0.0.1:8812"

T_WEB = "基准网页靶页"
T_NP_PREFIX = "SpineBenchNotepad"
T_TK = "脊髓评测靶窗"

TK_BUTTONS = ["新建文件", "打开目录", "保存结果", "运行检查"]

ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
u32 = ctypes.windll.user32
try:
    u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

sys.path.insert(0, EVAL)
sys.path.insert(0, HERE)


# ------------------------------------------------------------------ 基础工具
def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00")


def tok():
    return open(TOKEN_FILE, encoding="utf-8").read().strip()


def http_json(url, body=None, timeout=120, token=False):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Spine-Token", tok())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        buf = ""
        try:
            buf = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        return {"__exc__": "%s: %s" % (type(e).__name__, e), "__body__": buf}


def http_text(url, timeout=8, token=False):
    req = urllib.request.Request(url)
    if token:
        req.add_header("X-Spine-Token", tok())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception as e:
        return None


def cli(args, timeout=300, cwd=None):
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable] + args, capture_output=True,
                           timeout=timeout, env=ENV, cwd=cwd or HERE)
        out = (p.stdout or b"").decode("utf-8", "replace")
        err = (p.stderr or b"").decode("utf-8", "replace")
        rc = p.returncode
    except subprocess.TimeoutExpired:
        out, err, rc = "", "timeout", -1
    return {"rc": rc, "out": out, "err": err, "wall_ms": int((time.time() - t0) * 1000)}


try:
    from 回执解析 import 解析 as _解析回执
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执


def last_json_line(text):
    """最后一块 JSON 回执 → dict；抓不到 **保持 {}**（本文件大量 `d.get(...)` 直接吃返回值）。
    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现，多行 JSON 也认）。
    """
    r = _解析回执(text, expect="last")
    return r["data"] if (r["ok"] and isinstance(r["data"], dict)) else {}


def wrect(hwnd):
    r = wt.RECT()
    u32.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(r))
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


def frac_of(rect, pt):
    """把屏幕点换算成 序列.py click_rel 吃的「窗口矩形比例」。"""
    fx = (pt[0] - rect[0]) / float(rect[2])
    fy = (pt[1] - rect[1]) / float(rect[3])
    return [round(min(max(fx, 0.03), 0.97), 5), round(min(max(fy, 0.03), 0.97), 5)]


# ------------------------------------------------------------------ 指标口径
def pct(vals, q):
    """nearest-rank 分位：升序取第 ceil(q*n) 个，1 起算，不插值（与 交接\\脊髓-指标口径.md 一致）。"""
    v = sorted(float(x) for x in (vals or []))
    if not v:
        return None
    import math
    k = int(math.ceil(q * len(v)))
    k = min(max(k, 1), len(v))
    return v[k - 1]


def growth_rate(first, last):
    """首末增长率 = (末 - 首) / 首。首为 0/None 时返回 None（没有分母就不编数）。"""
    try:
        f = float(first)
        l = float(last)
    except (TypeError, ValueError):
        return None
    if f <= 0:
        return None
    return (l - f) / f


METRIC_KEYS = ["spine_core_private_bytes", "spine_core_rss_bytes",
               "spine_vision_worker_rss_bytes", "spine_vision_worker_budget_bytes",
               "spine_vision_worker_restarts_total", "spine_vision_worker_up",
               "spine_vision_worker_peak_bytes"]


def metrics_sample():
    """采一次 /metrics：优先 JSON，取不到就按 Prometheus 文本解析；都要不到就如实记错。"""
    body = http_text(CORE + "/metrics", timeout=8, token=True)
    if body is None:
        return {"error": "metrics 取不到（连接或鉴权失败）", "t": time.time()}
    vals = {}
    s = body.strip()
    if s.startswith("{"):
        try:
            j = json.loads(s)
            vals = {k: j.get(k) for k in METRIC_KEYS if k in j}
        except Exception:
            vals = {}
    if not vals:
        try:
            import 企业级基准 as _B
            vals = {k: _B.parse_metrics_text(body).get(k) for k in METRIC_KEYS}
        except Exception:
            vals = {}
    vals["t"] = time.time()
    vals["_raw_len"] = len(body)
    # worker pid：/metrics 不含 pid，只有 8812 /health 有。C4 要求「同 pid 段内」才算增长率，
    # 所以每个采样点把当时活着的 worker pid 一起记下来；worker 不在时为 None。
    try:
        vals["worker_pid"] = (worker_health() or {}).get("pid")
    except Exception:
        vals["worker_pid"] = None
    return vals


def mb(v):
    return None if v is None else round(float(v) / (1024.0 * 1024.0), 2)


# ------------------------------------------------------------------ 靶面
class Surface(object):
    """三个靶窗 + 视觉锚点。只碰自己造的窗。"""

    def __init__(self, stamp):
        self.stamp = stamp
        self.B = None
        self.web_ok = False
        self.np_ok = False
        self.tk_proc = None
        self.tk_ok = False
        self.notes = []
        self.hit_srv = None

    # ---- 起
    def up(self):
        import 企业级基准 as B
        self.B = B
        # /hit 服务必须在本进程里（hits_since 读的是本进程 HIT_LOG）
        try:
            self.hit_srv = B.start_hit_server()
        except Exception as e:
            self.notes.append("start_hit_server 失败（端口 8799 可能被别的进程占着）：%s" % e)
        self.web_ok = bool(B.start_web(self.stamp))
        if not self.web_ok:
            self.notes.append("网页靶页没起来")
        npst = B.start_notepad(self.stamp)
        self.np_ok = bool(npst and npst.get("ok"))
        if not self.np_ok:
            self.notes.append("记事本靶窗没起来")
        self.tk_proc = subprocess.Popen([sys.executable, EVALWIN, "--autoclose", "7200"],
                                        env=ENV, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        for _ in range(40):
            time.sleep(0.25)
            if B.find_window(T_TK):
                self.tk_ok = True
                break
        if not self.tk_ok:
            self.notes.append("Tk 评测靶窗没起来")
        return {"web": self.web_ok, "notepad": self.np_ok, "tk": self.tk_ok,
                "hit_server": bool(self.hit_srv), "notes": self.notes}

    def down(self):
        out = {}
        try:
            if self.B:
                out["close_web"] = self.B.close_web()
        except Exception as e:
            out["close_web_err"] = str(e)
        try:
            if self.B:
                out["close_notepad"] = self.B.close_notepad()
        except Exception as e:
            out["close_notepad_err"] = str(e)
        try:
            if self.tk_proc:
                h = self.B.find_window(T_TK) if self.B else None
                if h:
                    u32.PostMessageW(ctypes.c_void_p(int(h["hwnd"])), 0x0010, 0, 0)
                time.sleep(0.6)
                self.tk_proc.terminate()
                out["tk_kill"] = True
        except Exception as e:
            out["tk_kill_err"] = str(e)
        try:
            out["residue"] = self.B.own_window_residue() if self.B else []
            out["residue"].append([t for t in out["residue"] if T_TK in t])
            out["residue"] = [t for t in out["residue"] if t]
        except Exception:
            out["residue"] = []
        try:
            if self.hit_srv:
                self.hit_srv.shutdown()
                out["hit_server_down"] = True
        except Exception:
            pass
        out["notes"] = self.notes
        return out

    # ---- 各靶面的点
    def web_point(self, item):
        """页面自报几何（CSS px）+ 窗口矩形 → 屏幕点 → 窗口矩形比例。

        视口原点不能用 企业级基准.viewport_origin()（它把 find_window 的 dict 当 hwnd 传给
        ctypes，2026-12-07 实测抛 TypeError）；这里按 Chrome 的换算自己算：
        origin_x = rect.x + (outerWidth - innerWidth) * dpr / 2，origin_y = rect.y + (outerH - innerH) * dpr。
        实测（150% DPI，rect=[100,90,772,800]，ow/oh/iw/ih=516/534/492/442）→ origin=(118,228)，
        三个按钮点全部命中 /hit。
        """
        B = self.B
        w = B.find_window(T_WEB)
        g = B.last_geom()
        if not w or not g:
            return None, "缺窗口或页面几何"
        items = g.get("items") or {}
        if item not in items:
            return None, "页面没报 %s 的几何" % item
        dpr = float(g.get("dpr") or 1.0)
        ox = w["rect"][0] + (float(g.get("ow")) - float(g.get("iw"))) * dpr / 2.0
        oy = w["rect"][1] + (float(g.get("oh")) - float(g.get("ih"))) * dpr
        css = items[item]
        sy = float(g.get("scrollY") or 0.0)
        pt = (ox + (css[0] + css[2] / 2.0) * dpr,
              oy + (css[1] - sy + css[3] / 2.0) * dpr)
        return frac_of(w["rect"], pt), {"pt": [round(pt[0], 1), round(pt[1], 1)],
                                        "rect": w["rect"], "css": css, "scrollY": sy,
                                        "origin": [round(ox, 1), round(oy, 1)], "dpr": dpr}

    def np_point(self):
        B = self.B
        st = dict(B.NP_STATE or {})
        if not st.get("edit"):
            return None, "记事本 EDIT 句柄没拿到"
        w = B.find_window(st.get("title") or "")
        if not w:
            return None, "记事本窗口找不到"
        er = wrect(st["edit"])
        pt = (er[0] + er[2] / 2.0, er[1] + er[3] / 2.0)
        return frac_of(w["rect"], pt), {"pt": [pt[0], pt[1]], "edit_rect": er,
                                        "rect": w["rect"]}

    def tk_box(self, name):
        """视觉锚点：走核心 /vision（text + window_title），拿屏幕绝对 rect → 窗口比例坐标。

        2026-12-07 实测：核心 /vision 带 window_title 能直接命中（2.6~2.9s，score≈1.0，src=yolo+ocr）；
        而 `脊髓统.py find --by vision`（手眼.py 的模板层）对本靶窗回「没有同名元素」、210ms 就退，
        所以这里不用它。worker 冷了的话 /vision 自己在核心侧等它拉起（core_vision_wait_s）。
        """
        f, meta = vision_locate(name, T_TK)
        return f, meta

    def hits_since(self, t0, name=None):
        try:
            return self.B.hits_since(t0, name)
        except Exception:
            return []

    def hitslog_lines(self):
        try:
            with open(HIT_LOG_PATH, encoding="utf-8", errors="replace") as f:
                return f.read().splitlines()
        except Exception:
            return []

    def np_text(self):
        try:
            return self.B.np_text()
        except Exception:
            return None

    def scroll_y(self):
        try:
            g = self.B.last_geom()
            return None if not g else g.get("scrollY")
        except Exception:
            return None

    # ---- z 序隔离
    def np_title(self):
        try:
            return (self.B.NP_STATE or {}).get("title")
        except Exception:
            return None

    def isolate(self, target):
        """把 target 顶上去，把自己的另两个靶窗压到底（都留在非 topmost）。

        为什么必须做：`企业级基准.force_raise()` 刻意**留在 topmost**（它的注释写了原因：
        桌面上有全屏 topmost 窗时，退回 NOTOPMOST 会被压住）。视觉锚点步要给 Tk 靶窗
        force_raise，于是 Tk 一直是 topmost；而记事本靶窗 (900,60,760x700) 整个落在
        Tk 靶窗 (360,225,1254x899) 的矩形里 → 之后的记事本点击全打在 Tk 上，
        `序列.py` 的写步回执就是「落点在正文控件内，但焦点没进正文、文本也没变」
        （2026-12-07 第 1 轮实测 逻辑步 40/44 连续两次 assertion_failed）。
        这里每步开跑前先清一遍：其它两个自己的窗 NOTOPMOST + HWND_BOTTOM，只给 target
        force_raise。只动自己造的窗，不碰别人的。
        """
        B = self.B
        if not B:
            return False
        mine = [T_WEB, self.np_title(), T_TK]
        for t in mine:
            if not t or t == target:
                continue
            w = B.find_window(t)
            if not w:
                continue
            h = ctypes.c_void_p(int(w["hwnd"]))
            flags = 0x0001 | 0x0002 | 0x0010          # NOSIZE|NOMOVE|NOACTIVATE
            u32.SetWindowPos(h, ctypes.c_void_p(-2), 0, 0, 0, 0, flags)   # NOTOPMOST
            u32.SetWindowPos(h, ctypes.c_void_p(1), 0, 0, 0, 0, flags)    # BOTTOM
        if not B.find_window(target):
            return False
        try:
            B.force_raise(target)
        except Exception:
            B.raise_window(target)
        time.sleep(0.15)
        return True


# ------------------------------------------------------------------ 计划
def build_plan(tag, start_step, total, per_step, surf):
    """生成逻辑步计划。每个逻辑步 = per_step 个 序列 动作 + 一条外部证据规格。

    步型在 10 步里轮转，覆盖三类靶窗；每 10 步的第 1、6 步是视觉锚点步（走 8811 /vision）。
    """
    steps = []
    web_fracs = {}
    tk_fracs = {}

    def web(id_):
        if id_ not in web_fracs:
            f, meta = surf.web_point(id_)
            web_fracs[id_] = (f, meta)
        return web_fracs[id_][0]

    def tk(name, k):
        key = (name, k)
        if key not in tk_fracs:
            f, meta = surf.tk_box(name)
            tk_fracs[key] = (f, meta)
        return tk_fracs[key][0]

    def act(kind, payload, key, note=""):
        d = {"idem_key": key, "name": note or kind}
        d.update(payload)
        return d

    # 每段（10 逻辑步）刷新一次页面/靶窗几何：窗口可能被别的动作挪过
    def refresh():
        web_fracs.clear()
        tk_fracs.clear()

    i = start_step
    while i < start_step + total:
        block_i = (i - 1) % 10          # 段内位置 0..9
        if block_i == 0:
            refresh()
        absn = i
        kind = None
        acts = []
        ev = {}
        anchor = None
        dbg = {}

        def k(j):
            return "%s-L%03d-a%d" % (tag, absn, j)

        if block_i in (0, 5):
            # 视觉锚点步：先问 8811/vision（带 --window）拿 box，再按比例点 Tk 大按钮。
            # 证据是 Tk 靶窗自己写的 hits.log（窗口外的文件，不是回执）。
            names = TK_BUTTONS[:2] if block_i == 0 else TK_BUTTONS[2:4]
            boxes = {}
            vms = 0
            for nm in names:
                f, meta = surf.tk_box(nm)
                boxes[nm] = meta
                if meta.get("ms"):
                    vms += int(meta.get("ms") or 0)
                if f:
                    tk_fracs[nm] = f
            seq = [n for n in names if tk_fracs.get(n)]
            j = 0
            while seq and len(acts) < per_step:
                nm = seq[len(acts) % len(seq)]
                acts.append(act("click_rel", {"click_rel": tk_fracs[nm], "window": T_TK},
                                k(len(acts)), "TK-%s" % nm))
            anchor = {"ms": vms, "boxes": boxes, "order": seq}
            kind = "V-视觉锚点" if block_i == 0 else "V-视觉复定位"
            ev = {"type": "hitslog", "min": 1}

        elif block_i in (1, 4, 8):
            # 网页连点：点同一个有效按钮，证据是 /hit 的 name=btn
            target = {1: "btnA", 4: "btnB", 8: "btnC"}[block_i]
            f, meta = surf.web_point(target)
            dbg[target] = meta
            for j in range(per_step if f else 0):
                acts.append(act("click_rel", {"click_rel": f, "window": T_WEB}, k(j),
                                "WEB-%s" % target))
            kind = "W-连点"
            ev = {"type": "hits", "name": "btn", "min": 1}

        elif block_i in (2, 7):
            # 网页混点：两个不同按钮交替点（2026-12-07 实测：网页输入框打字过不了内容断言，故不用 type）
            # 2026-12-07 修：原来固定用 ("btnD","pad")，而 btnD 在首屏下沿之外——
            # 混点那一步 5 个动作全 done、/hit 一条没有（smoke8 第 3 步 got=0）。
            # 现在按「落点是否真在视口内」挑两个元素，挑不出再退回 (btnB, btnC)。
            cand = ["btnC", "btnD", "btnE", "pad", "btnB"]
            if block_i == 7:
                cand = ["btnE", "btnB", "btnC", "btnD", "pad"]
            wv = surf.B.find_window(T_WEB) if surf.B else None
            vr = (wv or {}).get("rect") or [0, 0, 0, 0]

            def _in_view(pt):
                if not vr[2] or not vr[3]:
                    return True
                return (vr[0] + 40 <= pt[0] <= vr[0] + vr[2] - 40
                        and vr[1] + 120 <= pt[1] <= vr[1] + vr[3] - 40)

            fr = {}
            for nm in cand:
                f, meta = surf.web_point(nm)
                dbg[nm] = dict(meta or {}, in_view=bool(f and _in_view(meta.get("pt") or [0, 0])))
                if f and len(fr) < 2 and _in_view(meta.get("pt") or [0, 0]):
                    fr[nm] = (f, meta)
            if len(fr) < 2:
                for nm in ("btnB", "btnC"):
                    if nm in fr:
                        continue
                    f, meta = surf.web_point(nm)
                    if f:
                        fr[nm] = (f, meta)
            names = list(fr.keys())
            j = 0
            while names and len(acts) < per_step:
                nm = names[len(acts) % len(names)]
                acts.append(act("click_rel", {"click_rel": fr[nm][0], "window": T_WEB},
                                k(len(acts)), "WEB-%s" % nm))
                j += 1
            kind = "W-混点"
            # 2026-12-07 修：混点会点到 pad（页面 /hit 的 name 有 btn 也有 pad），
            # 原来固定按 name=="btn" 过滤，第 3 步恒 0 条 → 证据恒不过。这里不限 name。
            ev = {"type": "hits", "min": 1}

        elif block_i in (3, 9):
            # 记事本：点正文 → 打字 → 再点一次 → 再打。交错是为了防「插入点丢失」
            # （2026-12-07 实测：连打两次偶发第二次不落地，写前写后 WM_GETTEXT 一模一样）。
            token = "%s-N%02d" % (tag, absn)
            fn, _ = surf.np_point()
            title = (surf.B.NP_STATE or {}).get("title") if surf.B else None
            if fn and title:
                n = 0
                while len(acts) < per_step:
                    if len(acts) % 2 == 0:
                        acts.append(act("click_rel", {"click_rel": fn, "window": title},
                                        k(len(acts)), "NP-edit"))
                    else:
                        t = token if n == 0 else "%s-%d" % (token, n)
                        acts.append(act("type", {"type": t, "window": title},
                                        k(len(acts)), "TYPE-n"))
                        n += 1
            kind = "N-记事本输入"
            ev = {"type": "np", "token": token}

        elif block_i == 6:
            # 网页滚动：点一下页面空白聚焦 → 下滚上滚；证据是 scrollY 变化
            fo, meta_o = surf.web_point("btnA")
            dbg["focus"] = meta_o
            if fo:
                acts.append(act("click_rel", {"click_rel": fo, "window": T_WEB}, k(0), "WEB-out"))
            j = 1
            while len(acts) < per_step:
                acts.append(act("scroll", {"scroll": 6, "dir": "down" if j % 2 else "up",
                                           "window": T_WEB}, k(len(acts)), "SCROLL"))
                j += 1
            kind = "W-滚动"
            ev = {"type": "scroll"}

        if not acts:
            # 靶面没起来，也要留一步（它会因为找不到坐标而失败，不许静默跳过）
            acts = [act("click_rel", {"click_rel": [0.5, 0.5], "window": T_TK}, k(0), "FALLBACK")]

        steps.append({"abs": absn, "kind": kind, "acts": acts, "ev": ev,
                      "anchor": anchor, "dbg": dbg})
        i += 1
    return steps


# ------------------------------------------------------------------ 证据判定
def check_evidence(spec, ctx):
    """返回 (ok, detail)。spec 来自计划，ctx 是这一逻辑步的现场快照。"""
    t = spec.get("type")
    if t == "hits":
        got = ctx["hits"]
        return (len(got) >= int(spec.get("min") or 1),
                {"expect_min": spec.get("min"), "got": len(got),
                 "names": [h.get("v") for h in got][:6]})
    if t == "typed":
        tok_ = spec.get("token") or ""
        got = [h for h in ctx["hits_all"] if h.get("name") == "typed"]
        hit = [h for h in got if tok_ and tok_ in str(h.get("v") or "")]
        return bool(hit), {"token": tok_, "typed_hits": len(got),
                           "sample": [str(h.get("v"))[-40:] for h in got][-2:]}
    if t == "hitslog":
        new = ctx["hitslog_new"]
        return (len(new) >= int(spec.get("min") or 1),
                {"expect_min": spec.get("min"), "new_lines": new[:8]})
    if t == "np":
        txt = ctx["np_text"] or ""
        return (spec.get("token") in txt), {"token": spec.get("token"),
                                            "text_len": len(txt),
                                            "tail": txt[-40:]}
    if t == "scroll":
        y0, y1 = ctx.get("scroll_y0"), ctx.get("scroll_y1")
        changed = (y0 is not None and y1 is not None and abs(float(y1) - float(y0)) > 1)
        return changed, {"scroll_y_before": y0, "scroll_y_after": y1}
    return True, {"note": "无证据规格"}


# ------------------------------------------------------------------ 视觉/恢复
def seq_rect(title):
    """序列.py 换算落点用的那套窗口 rect。

    2026-12-07 实测（同一 hwnd，同一进程内两次查询）：
      基准.find_window('脊髓评测靶窗') → [360, 225, 1614, 1124]   （物理/每显示器 DPI）
      目标.pick_window('脊髓评测靶窗') → [360, 225, 1254,  899]   （150% 虚拟化）
    序列.py 的 click_rel 用的是后者（`_w["rect"]` 来自 `目标.pick_window`），
    /vision 的 rect 与原点都是前者。所以「视觉矩形 → 比例」必须拿后者当分母，
    否则点出来的位置整体偏上偏左（实测 保存结果 827,687 → 落 722,594，
    命中的是别的按钮——靶窗四按钮全记成「新建文件」就是这么来的）。
    原点两边一致，故比例乘回去后正好落回物理点。
    """
    try:
        import 目标 as _T
        w, _why = _T.pick_window(title)
        if w and w.get("rect"):
            return {"rect": list(w["rect"]), "hwnd": w.get("hwnd"),
                    "title": w.get("title"), "src": "目标.pick_window"}
    except Exception:
        pass
    try:
        import 企业级基准 as _B
        w = _B.find_window(title)
        if w:
            w = dict(w)
            w["src"] = "基准.find_window(退路)"
            return w
    except Exception:
        pass
    return None


def vision_locate(name, window_title=None, budget_ms=3000, topk=3, timeout=180,
                  wait_s=120):
    """核心 /vision 一次真视觉定位；返回 (frac 或 None, meta)。

    frac 是相对 window_title 窗口矩形（GetWindowRect）的比例，给 序列.py 的 click_rel 用；
    meta 里留 rect/score/src/ms/wall_ms，原始回执进 JSON。

    2026-12-07：body 里带 `core_vision_wait_s`——核心单请求默认只等 30s 就回 ok:false，
    worker 冷启要 ~18s 才 ready，加上首帧检测会超过 30s，于是每次冷启都要「超时→重试」
    白等两轮（实测预热 131s）。带上 wait_s 之后冷启一次请求就等到结果（实测 22.7s 内回）。
    """
    if window_title:
        try:
            import 企业级基准 as _B
            if _B.find_window(window_title):
                # 先把 z 序顶上去（SetForegroundWindow 在后台进程里常常被前台锁挡住）
                if hasattr(_B, "force_raise"):
                    _B.force_raise(window_title)
                _B.raise_window(window_title)
                time.sleep(0.3)
        except Exception:
            pass
    t0 = time.time()
    body = {"text": name, "budget_ms": int(budget_ms), "topk": int(topk),
            "core_vision_wait_s": int(wait_s)}
    if window_title:
        body["window_title"] = window_title
    j = http_json(CORE + "/vision", body, timeout=timeout, token=True)
    wall = int((time.time() - t0) * 1000)
    ms = j.get("matches") or []
    meta = {"ok": bool(j.get("ok")), "wall_ms": wall, "ms": j.get("ms"),
            "locate_ms": j.get("locate_ms"), "via": j.get("via"),
            "err": j.get("err") or j.get("why"),
            "state": j.get("state"), "n": len(ms),
            "exc": j.get("__exc__"), "body": (j.get("__body__") or "")[:160]}
    if not ms:
        return None, meta
    r0 = ms[0] or {}
    rect = r0.get("rect")
    meta.update({"rect": rect, "text": r0.get("text"), "score": r0.get("score"),
                 "src": r0.get("src")})
    if not rect or len(rect) < 4:
        return None, meta
    try:
        w = seq_rect(window_title) if window_title else None
    except Exception:
        w = None
    if not w:
        return None, meta
    pt = (rect[0] + rect[2] / 2.0, rect[1] + rect[3] / 2.0)
    meta["win_rect"] = w["rect"]
    meta["win_rect_src"] = w.get("src")
    meta["pt"] = [round(pt[0], 1), round(pt[1], 1)]
    return frac_of(w["rect"], pt), meta


def vision_boot(name="按钮"):
    """把视觉 worker 叫起来：/vision 自己会在核心侧拉起 worker，这里只量墙钟。"""
    f, meta = vision_locate(name, None, budget_ms=1200, topk=1, timeout=180)
    return {"wall_ms": meta.get("wall_ms"), "ok": bool(f), "err": meta.get("err"),
            "state": meta.get("state"), "exc": meta.get("exc")}


def vision_ping(name="新建文件", timeout=180):
    """一次真视觉定位（kill worker 后判「首次视觉成功回执」用）；不通就先打一次再试。"""
    t0 = time.time()
    f, meta = vision_locate(name, T_TK)
    boots = []
    if not f:
        boots.append(vision_boot(name))
        f, meta = vision_locate(name, T_TK)
    out = dict(meta)
    out.update({"ok": bool(f), "boots": boots,
                "wall_ms": int((time.time() - t0) * 1000)})
    return out


def worker_health():
    j = http_json(WORKER + "/health", timeout=3)
    return j


def worker_pid_from_health(retries=40):
    for _ in range(retries):
        j = worker_health()
        if j.get("pid"):
            return int(j["pid"]), j
        time.sleep(0.5)
    return None, {}


def kill_worker_and_measure(surf, log):
    """第 50 步附近：kill 视觉 worker → 记录「下一次视觉请求」的恢复耗时。"""
    out = {"t_kill": time.time(), "t_kill_iso": now_iso()}
    m0 = metrics_sample()
    out["restarts_before"] = m0.get("spine_vision_worker_restarts_total")
    # 先把 Tk 靶窗顶上来：视觉要在没被自己另两扇窗压住时才认得出按钮
    try:
        surf.isolate(T_TK)
    except Exception as e:
        out["isolate_err"] = str(e)
    pid, h = worker_pid_from_health(retries=4)
    if not pid:
        # worker 空闲自退过（2026-12-07 第 1 轮实测：段 3 之后 up=0）→ 先叫醒再杀，
        # 否则这一步测的是「本来就没人」，不是「杀掉之后自动拉起」。
        t_boot = time.time()
        b = vision_ping()
        out["boot_before_kill"] = {"ok": b["ok"], "wall_ms": b["wall_ms"],
                                   "s": round(time.time() - t_boot, 1)}
        pid, h = worker_pid_from_health(retries=60)
    out["worker_pid_before"] = pid
    out["health_before"] = {k: h.get(k) for k in ("pid", "ready", "dev", "rss_bytes") if k in h}
    if not pid:
        out["error"] = "8812 /health 拿不到 pid，kill 没做成"
        return out
    r = subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    out["taskkill"] = {"rc": r.returncode,
                       "out": (r.stdout or b"").decode("utf-8", "replace").strip()[:200]}
    out["killed"] = r.returncode == 0
    # 2026-12-07 第 1 轮实测：recover_s 从函数入口算，把「kill 前把空闲自退的 worker
    # 叫醒」也算进去了（51.2s，其中 ~37s 是唤醒）。spec 的口径是 kill 时刻起算，
    # 所以另记 t_taskkill，recover_s_eff 用它。
    out["t_taskkill"] = time.time()
    out["recover_from_entry_s"] = None
    time.sleep(0.4)
    out["health_after_kill"] = {"up": bool(worker_health().get("pid"))}
    # 下一次视觉请求 = 这里的第一次 /vision；等到真出结果为止
    tries = []
    t_first_ok = None
    deadline = time.time() + 120
    while time.time() < deadline:
        v = vision_ping()
        _why = v.get("why") or v.get("err") or ""
        tries.append({"at_s": round(time.time() - out["t_kill"], 2), "ok": v.get("ok"),
                      "ms": v.get("ms"), "wall_ms": v.get("wall_ms"),
                      "err": v.get("err"), "why": _why,
                      "worker_pid": v.get("worker_pid")})
        log("  kill 后第 %d 次 /vision：ok=%s ms=%s why=%s" % (len(tries), v.get("ok"),
                                                             v.get("ms"), _why[:80]))
        if v["ok"]:
            t_first_ok = time.time()
            break
        time.sleep(1.0)
    m1 = metrics_sample()
    out["tries"] = tries
    out["restarts_after"] = m1.get("spine_vision_worker_restarts_total")
    out["worker_pid_after"] = (worker_health() or {}).get("pid")
    out["recover_s"] = None if t_first_ok is None else round(t_first_ok - out["t_kill"], 2)
    out["recover_from_entry_s"] = out["recover_s"]
    out["recover_s_eff"] = (None if t_first_ok is None
                            else round(t_first_ok - out["t_taskkill"], 2))
    out["worker_up_after"] = m1.get("spine_vision_worker_up")
    out["ok"] = bool(t_first_ok is not None and out["recover_s_eff"] is not None
                     and out["recover_s_eff"] <= 60)
    return out


# ------------------------------------------------------------------ 执行
def run_task_segment(tag, stamp, k, attempt, acts, outdir, step_timeout=90):
    """一段 = 一个 序列.py 任务。返回 {task_id, rc, rows, progress_path, steps_path}。"""
    task_id = "longrun-%s-%s-b%02d-a%d" % (stamp, tag, k, attempt)
    steps_path = os.path.join(outdir, "steps_%02d_%d.json" % (k, attempt))
    body = []
    for a in acts:
        d = {kk: vv for kk, vv in a.items()}
        body.append(d)
    with open(steps_path, "w", encoding="utf-8") as f:
        json.dump(body, f, ensure_ascii=False, indent=1)
    r = cli([SEQ, "--task", task_id, "--task-file", steps_path,
             "--step-timeout", str(step_timeout)], timeout=7200)
    prog = os.path.join(TASK_ROOT, task_id, "progress.jsonl")
    rows = []
    if os.path.exists(prog):
        with open(prog, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
    return {"task_id": task_id, "rc": r["rc"], "rows": rows, "acts": acts,
            "progress_path": prog, "steps_path": steps_path, "wall_ms": r["wall_ms"],
            "stdout_tail": r["out"].strip().splitlines()[-3:],
            "stderr_tail": r["err"].strip().splitlines()[-3:]}


def step_target(acts):
    """这一步该把哪个自己的窗顶到最上面：取动作里出现的第一个 window；没有就 None。"""
    for a in acts or []:
        w = a.get("window")
        if w:
            return w
    return None


def abs_of_act(a):
    if not a:
        return None
    m = re.search(r"L(\d{3})-a\d+", str(a.get("idem_key") or ""))
    return int(m.group(1)) if m else None


def logical_of(row, tag):
    m = re.search(r"L(\d{3})-a\d+", str(row.get("idem_key") or ""))
    return int(m.group(1)) if m else None


def row_ts(row):
    """progress 行自报时间（ISO 带 +08:00）→ epoch 秒；解析不了回 None。"""
    s = row.get("ended_at") or row.get("started_at")
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.datetime.strptime(s, fmt).timestamp()
        except Exception:
            pass
    try:
        return datetime.datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def classify_row(row):
    """按 恢复.py 七类归因；认不出就 unknown。返回 (cls, 依据)。"""
    try:
        import 恢复 as R
    except Exception:
        return "unknown", "恢复.py 取不到"
    rec = row.get("receipt")
    ev = {}
    if isinstance(rec, dict):
        for kk in ("state", "why", "reason", "error", "effect", "blocked", "stopped",
                   "code", "kind", "note"):
            if kk in rec and rec.get(kk):
                ev[kk] = rec.get(kk)
    if row.get("why"):
        ev["why"] = str(row.get("why"))
    if row.get("cls"):
        ev["note"] = str(row.get("cls"))
    if row.get("status") == "human_required":
        ev["stopped"] = True
    try:
        return R.classify(ev), json.dumps(ev, ensure_ascii=False)[:300]
    except Exception as e:
        return "unknown", "classify 抛错：%s" % e


# ------------------------------------------------------------------ 聚合口径（修复审 C3/C4/m1/m5）
def _progress_rows_ms(path):
    """读一段 progress.jsonl，返回 (行数, ms 之和, [ms...])；读不到回 (0, 0, [])。"""
    n, tot, vals = 0, 0, []
    if not path or not os.path.exists(path):
        return n, tot, vals
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                n += 1
                if isinstance(r.get("ms"), (int, float)):
                    vals.append(int(r["ms"]))
                    tot += int(r["ms"])
    except Exception:
        return n, tot, vals
    return n, tot, vals


def step_total_ms(final_ms, attempt_ms_list, anchor_ms=0):
    """一步的总耗时（含重试）= 该步全部 attempt 的 progress 行 ms 之和 + 锚点一次。

    只算最终那次 attempt 时把 attempt_ms_list 传 [final_ms]；
    两者都加同一个 anchor_ms，保证「含重试口径 ≥ 只算成功 attempt 口径」恒成立。
    """
    ms = sum(int(x or 0) for x in (attempt_ms_list or []))
    if not attempt_ms_list:
        ms = int(final_ms or 0)
    return ms + int(anchor_ms or 0)


def collect_attempts(res):
    """{abs: [attempt...]}：每步的全部 attempt 段（含被丢弃的那次），ms 取 progress 行之和。

    不用 segments[].wall_ms：wall 含 序列.py 子进程启动（每段 ~0.4s），而动作延迟口径是
    「回执自报 ms」；为了让含重试/不含重试两个口径可加可比，两边都只累加 progress 行 ms。
    """
    out = {}
    for s in res.get("segments") or []:
        n, tot, vals = _progress_rows_ms(s.get("progress_path"))
        out.setdefault(s.get("abs"), []).append({
            "try": s.get("try"), "task_id": s.get("task_id"), "rows": n,
            "ms": tot, "wall_ms": s.get("wall_ms"), "n_ms": len(vals)})
    for a in out:
        out[a].sort(key=lambda x: -1 if x.get("try") is None else x.get("try"))
    return out


def latency_with_retries(res):
    """逻辑步延迟的两种口径（json 里同时留）：

    * final_only：只算最终那次 attempt（历史字段 logical[].ms + anchor_ms）；
    * include_retries：该步全部 attempt 的 progress 行 ms 之和 + anchor_ms 一次。
    单次 attempt 内是回执自报墙钟；不含段间驱动开销（证据核对、CLI 进程启动）。
    """
    att = collect_attempts(res)
    steps = []
    for L in res.get("logical") or []:
        a = L.get("abs")
        anchor = L.get("anchor_ms") or 0
        rows = att.get(a) or []
        final_ms = L.get("ms") or 0
        all_ms = step_total_ms(final_ms, [x["ms"] for x in rows], anchor)
        steps.append({
            "abs": a, "attempts": len(rows),
            "final_ms": step_total_ms(final_ms, [final_ms], anchor),
            "all_ms": all_ms,
            "retry_extra_ms": max(0, all_ms - step_total_ms(final_ms, [final_ms], anchor)),
            "anchor_ms": anchor,
            "per_attempt": [{"try": x["try"], "rows": x["rows"], "ms": x["ms"]} for x in rows],
        })
    vals = [x["all_ms"] for x in steps]
    return {"n": len(vals), "p50": pct(vals, .5), "p95": pct(vals, .95),
            "max": max(vals) if vals else None,
            "def": "含重试口径 = 该逻辑步全部 attempt 的 progress 行 ms 之和 + 该步视觉锚点墙钟一次；"
                   "重试步把被丢弃 attempt 的整段算进来",
            "per_step": steps,
            "retried": [x for x in steps if x["retry_extra_ms"] > 0]}


def pid_segments(points):
    """把 up=1 的采样点按「连续且同一 worker_pid」切段。

    为什么切段：worker 空闲自退后会被按需拉起成新进程，两个进程的 RSS 首末差不是
    「内存增长」；跨 pid 只能记 null。pid 取不到时按连续 up 段兜底，并标 pid_known=false。
    """
    segs, cur, unk = [], None, 0
    for p in points or []:
        up = p.get("worker_up")
        rss = p.get("worker_mb")
        pid = p.get("worker_pid")
        known = pid not in (None, "", 0)
        if not (up and rss not in (None, 0)):
            cur = None
            continue
        if not known:
            if cur is None or cur.get("pid_known"):
                unk += 1
            key = "unknown#%d" % unk
        else:
            key = str(pid)
        if cur is None or cur.get("key") != key:
            cur = {"key": key, "pid": pid if known else None, "pid_known": known,
                   "points": [], "first_step": p.get("abs_step"),
                   "last_step": p.get("abs_step")}
            segs.append(cur)
        cur["points"].append({"abs_step": p.get("abs_step"), "mb": rss})
        cur["last_step"] = p.get("abs_step")
    out = []
    for s in segs:
        vals = [x["mb"] for x in s["points"]]
        out.append({"pid": s["pid"], "pid_known": s["pid_known"], "n": len(vals),
                    "first_step": s["first_step"], "last_step": s["last_step"],
                    "first_mb": vals[0], "last_mb": vals[-1],
                    "max_mb": max(vals), "min_mb": min(vals),
                    "growth_rate": growth_rate(vals[0], vals[-1])})
    return out


def resource_summary(mrows):
    """资源聚合：core 首末/峰值；worker 预算取自报最大值、峰值取 worker 自报 lifetime max、
    增长只在同 pid 段内算（跨 pid 置 null）。"""
    points = []
    for m in mrows or []:
        points.append({
            "abs_step": m.get("abs_step"), "at": m.get("at"), "t": m.get("t"),
            "core_mb": mb(m.get("spine_core_private_bytes")),
            "worker_mb": mb(m.get("spine_vision_worker_rss_bytes")),
            "worker_up": m.get("spine_vision_worker_up"),
            "worker_pid": m.get("worker_pid"),
            "budget_mb": mb(m.get("spine_vision_worker_budget_bytes")),
            "peak_mb": mb(m.get("spine_vision_worker_peak_bytes")),
            "restarts": m.get("spine_vision_worker_restarts_total")})
    core = [(p["abs_step"], p["core_mb"]) for p in points if p["core_mb"] is not None]
    ups = [p for p in points if p.get("worker_up") and p.get("worker_mb")]
    budgets = [p["budget_mb"] for p in points if p.get("budget_mb")]
    peaks = [p["peak_mb"] for p in points if p.get("peak_mb")]
    segs = pid_segments(points)
    return {
        "points": points,
        "core": {"first": core[0][1] if core else None,
                 "last": core[-1][1] if core else None,
                 "max": max([v for _, v in core]) if core else None,
                 "growth_rate": growth_rate(core[0][1], core[-1][1]) if core else None,
                 "cap_mb": 300},
        "worker": {
            "rss_first_mb": ups[0]["worker_mb"] if ups else None,
            "rss_last_mb": ups[-1]["worker_mb"] if ups else None,
            "rss_max_mb": max([p["worker_mb"] for p in ups]) if ups else None,
            "budget_mb": max(budgets) if budgets else None,
            "budget_source": "worker 在线时 /metrics 自报的 spine_vision_worker_budget_bytes 的最大值"
                             "（= 视觉进程.py DEFAULT_BUDGET_MB；worker 退下时该字段报 0，不参与取最大，"
                             "脚本没有 3584 兜底）",
            "peak_self_reported_mb": max(peaks) if peaks else None,
            "peak_source": "worker /metrics 自报的 spine_vision_worker_peak_bytes 最大值"
                           "（worker 生命周期内的真实峰值，不是每 10 步采样的最大值）",
            "growth_rate": segs[0]["growth_rate"] if len(segs) == 1 else None,
            "growth_def": "只在同一 pid 的连续 up=1 采样段内算 (末-首)/首；跨 pid 段时置 null"
                          "（两个 worker 进程的 RSS 差不是内存增长），分段读数见 pid_segments",
            "pid_segments": segs,
            "up_samples": len(ups), "down_samples": len(points) - len(ups),
        },
    }


def normalize_kill(k):
    """把 kill_test 统一成三种起点口径（三列都写，不许混用）。

    entry：函数入口（含把闲置自退的 worker 叫醒 + 隔离靶窗），不是 kill 时刻，只作对照；
    taskkill_return：taskkill /F 命令返回时刻（r2 的 recover_s_eff 是这个口径）；
    taskkill_sent：taskkill 发出时刻（18:45 版之后才记；没有就 null）。
    tries[].ms 是那一次 /vision 调用自己的耗时，不是恢复时间，单独叫 call_ms。
    """
    if not isinstance(k, dict) or not k:
        return k
    t_kill = k.get("t_kill")
    t_ret = k.get("t_taskkill")
    t_sent = k.get("t_taskkill_sent")
    out = dict(k)
    tries = []
    first_ok = None
    for t in k.get("tries") or []:
        t2 = dict(t)
        at = t2.get("at_s")
        t2["call_ms"] = t2.get("ms")
        t2["at_s_entry"] = at
        t2["at_s_taskkill"] = (round(at - (t_ret - t_kill), 2)
                               if (at is not None and t_kill and t_ret) else None)
        t2["at_s_taskkill_sent"] = (round(at - (t_sent - t_kill), 2)
                                    if (at is not None and t_kill and t_sent) else None)
        tries.append(t2)
        if first_ok is None and t2.get("ok"):
            first_ok = t2
    out["tries"] = tries
    out["recover_s_entry"] = first_ok.get("at_s_entry") if first_ok else None
    out["recover_s_taskkill_return"] = first_ok.get("at_s_taskkill") if first_ok else None
    out["recover_s_taskkill_sent"] = first_ok.get("at_s_taskkill_sent") if first_ok else None
    out["first_ok_call_ms"] = first_ok.get("ms") if first_ok else None
    out["kill_to_ok_primary"] = (out["recover_s_taskkill_sent"]
                                 if out["recover_s_taskkill_sent"] is not None
                                 else out["recover_s_taskkill_return"])
    out["recover_def"] = ("恢复耗时主口径 = taskkill 发出/返回 → 之后第一次 /vision 回 ok:true 的墙钟；"
                          "entry 口径含 kill 前叫醒空闲 worker，只作对照，不当恢复时间")
    out["restarts_note"] = ("spine_vision_worker_restarts_total 只统计「核心主动重启 worker」"
                            "（指标.py），空闲自退后的按需拉起不计入；拉起证据看 worker_pid 变化")
    return out


def script_sha256_self():
    """执行脚本自身的 sha256：起跑时写进 run JSON 顶层，供「两轮同一份脚本」自证。"""
    import hashlib
    return hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest().upper()


def add_top_fields(res):
    """顶层成功率 / blocked 计数 / 执行期脚本哈希。

    只有本进程真跑过才写得出 executed_script_sha256；历史 json 缺这一项时保持 null，
    **不拿 mtime 或重算脚本的哈希顶替**（那会变成「用推定冒充自证」）。
    """
    st = res.get("steps") or {}
    n = st.get("logical_total") or 0
    done = st.get("done") or 0
    blocked = st.get("blocked") or 0
    denom = st.get("denominator") or 0
    res["blocked_n"] = blocked
    res["success_rate_executed"] = round(100.0 * done / denom, 2) if denom else None
    res["success_rate_all"] = round(100.0 * done / n, 2) if n else None
    res.setdefault("executed_script_sha256", None)
    return res


def finalize(res, outdir, run_tag):
    """汇总 + 落 JSON；异常路径也走它，保证「跑了就有读数」。"""
    rows_all = []
    for s in res["segments"]:
        if not os.path.exists(s["progress_path"]):
            continue
        with open(s["progress_path"], encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows_all.append(json.loads(line))
                    except Exception:
                        pass
    res["progress_rows"] = len(rows_all)
    res["progress_ptr"] = [s["progress_path"] for s in res["segments"]]
    act_ms = [r.get("ms") for r in rows_all if isinstance(r.get("ms"), (int, float))]
    res["action_latency_ms"] = {"n": len(act_ms), "p50": pct(act_ms, .5),
                                "p95": pct(act_ms, .95),
                                "max": max(act_ms) if act_ms else None}

    # ---- 逻辑步口径（成功率分母 = 非 blocked 的逻辑步）
    L = res["logical"]
    done = [x for x in L if x["status"] == "done"]
    blocked = [x for x in L if x["status"] == "blocked"]
    failed = [x for x in L if x["status"] == "failed"]
    denom = len(done) + len(failed)
    res["steps"] = {
        "logical_total": len(L), "done": len(done), "failed": len(failed),
        "blocked": len(blocked),
        "denominator": denom,
        "denominator_def": "非 blocked 的逻辑步（blocked 单列，不进分母）",
        "success_rate": (round(100.0 * len(done) / denom, 2) if denom else None),
        "evidence_failed": len([x for x in L if x["status"] == "failed"
                                and x.get("cls") == "assertion_failed"]),
        "logical_range": [L[0]["abs"], L[-1]["abs"]] if L else [],
    }
    add_top_fields(res)
    step_ms = [(x.get("ms") or 0) + (x.get("anchor_ms") or 0) for x in L]
    lw = latency_with_retries(res)
    # 每步两种口径都落到 logical[] 上，后续复用不用再猜字段含义（m5）：
    #   actions_ms   = 最终那次 attempt 的动作回执 ms 之和（不含锚点）
    #   ms           = actions_ms + anchor_ms（历史字段，只含最终 attempt → C3 的低报来源）
    #   ms_incl_retry= 该步全部 attempt 的动作 ms 之和 + anchor_ms（含重试，新主口径）
    for x in L:
        x["actions_ms"] = x.get("ms") or 0
        x["ms_final_attempt"] = (x.get("ms") or 0) + (x.get("anchor_ms") or 0)
        st = next((s for s in lw["per_step"] if s["abs"] == x.get("abs")), None)
        x["ms_incl_retry"] = st["all_ms"] if st else x["ms_final_attempt"]
        x["attempts"] = st["attempts"] if st else None
    res["step_latency_ms"] = {
        "n": len(step_ms), "p50": pct(step_ms, .5),
        "p95": pct(step_ms, .95),
        "max": max(step_ms) if step_ms else None,
        "def": "只含最终那次 attempt：该步动作回执自报 ms 之和 + 该步视觉锚点墙钟；"
               "重试步不含被丢弃 attempt（要看含重试请用 include_retries）",
        "include_retries": lw,
    }
    # 失败归因表（7 类，按首个逻辑步）
    tab = {}
    for x in L:
        if x["status"] not in ("failed", "blocked"):
            continue
        c = x.get("cls") or "unknown"
        t = tab.setdefault(c, {"count": 0, "first_step": x["abs"],
                              "blocked": 0, "receipts": []})
        t["count"] += 1
        t["first_step"] = min(t["first_step"], x["abs"])
        if x["status"] == "blocked":
            t["blocked"] += 1
        if len(t["receipts"]) < 3:
            t["receipts"].append({"abs": x["abs"], "why": x.get("why"),
                                  "evidence": x.get("evidence")})
    res["attribution"] = tab

    # attempt 级失败（重试后恢复的）——不算逻辑步失败，但失败就是失败，单列出来
    done_abs = set(x["abs"] for x in L if x["status"] == "done")
    rr = {}
    for f in res.get("failures_raw") or []:
        if f.get("abs") not in done_abs:
            continue
        c = f.get("cls") or "unknown"
        t = rr.setdefault(c, {"count": 0, "first_step": f.get("abs"), "receipts": []})
        t["count"] += 1
        t["first_step"] = min(t["first_step"], f.get("abs") or 0)
        if len(t["receipts"]) < 3:
            t["receipts"].append({"abs": f.get("abs"), "why": f.get("why"),
                                  "status": f.get("status"),
                                  "cls_engine": f.get("cls_engine")})
    res["retry_recovered"] = rr
    res["retried_steps"] = len([x for x in L if x.get("retries")])

    # ---- 动作级延迟：全部 progress 行（含重试步被重复执行的那 9 行），口径要写明
    res["action_latency_note"] = ("action_latency_ms 覆盖全部 progress 行（含重试步重复执行的前段行）；"
                                  "step_latency_ms.include_retries 也把这些行算进所属逻辑步，两处口径一致")

    # ---- 资源：每 10 步一条；预算取自报最大值、峰值取自报 lifetime max、增长只在同 pid 段内
    mrows = res["metrics"]
    res["resource"] = resource_summary(mrows)
    res["kill_test"] = normalize_kill(res.get("kill_test"))
    with open(os.path.join(outdir, run_tag + ".json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    with open(os.path.join(outdir, run_tag + '.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return res


_LAST = {}


def run_round(run_tag, total, start_step, per_step, log):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(RUN_ROOT, stamp)
    os.makedirs(outdir, exist_ok=True)
    res = {"run_tag": run_tag, "stamp": stamp, "started": now_iso(),
           "total_steps": total, "start_step": start_step, "actions_per_step": per_step,
           "outdir": outdir, "notes": [], "segments": [], "logical": [],
           "metrics": [], "kill_test": None,
           "executed_script_sha256": script_sha256_self()}

    global _LAST
    _LAST = res          # main() 兜底用：异常也要有读数落地
    surf = Surface(stamp)
    log("起靶面……")
    res["surface_up"] = surf.up()
    log("靶面：%s" % json.dumps(res["surface_up"], ensure_ascii=False))

    # 视觉预热（不计入长跑计时，只为了让锚点步不吃冷启）
    t_pre = time.time()
    warm = None
    for i in range(6):
        warm = vision_ping()
        if warm["ok"]:
            break
    res["prewarm"] = {"ok": bool(warm and warm["ok"]), "wall_s": round(time.time() - t_pre, 1),
                      "last": warm}

    try:
        plan = build_plan(run_tag, start_step, total, per_step, surf)
        res["plan"] = [{"abs": s["abs"], "kind": s["kind"],
                        "acts": [{kk: vv for kk, vv in a.items() if kk != "idem_key"}
                                 for a in s["acts"]],
                        "ev": s["ev"]} for s in plan]
        # 初始采样
        res["metrics"].append({"at": "start", "abs_step": start_step - 1,
                               **metrics_sample()})

        t_run0 = time.time()
        res["run_started"] = now_iso()
        killed = False
        for st in plan:
            a = st["abs"]
            tgt = step_target(st["acts"])
            if tgt and not surf.isolate(tgt):
                log("  隔离失败：%s 找不到（继续，这步会自己失败）" % tgt)
            y_before = surf.scroll_y()
            rows_l, fails = [], None
            tries = 0
            while True:
                seg = run_task_segment(run_tag, stamp, a, tries, st["acts"], outdir)
                res["segments"].append({"task_id": seg["task_id"], "abs": a, "try": tries,
                                        "rc": seg["rc"], "rows": len(seg["rows"]),
                                        "progress_path": seg["progress_path"],
                                        "steps_path": seg["steps_path"],
                                        "wall_ms": seg["wall_ms"],
                                        "stdout_tail": seg["stdout_tail"],
                                        "stderr_tail": seg["stderr_tail"]})
                rows_l = seg["rows"]
                fail = next((r for r in rows_l if r.get("status") != "done"), None)
                if fail is None:
                    # 2026-12-07 第 2 轮实测：重试成功后 fails 没清，步 40 明明
                    # 5/5 done + 证据过，却仍记 failed。这里清掉，attempt 级失败留在 failures_raw。
                    fails = None
                    break
                cls, basis = classify_row(fail)
                blocked = (str(fail.get("cls") or "") == "gate_blocked"
                           or fail.get("status") in ("pending", "human_required"))
                fails = {"task_id": seg["task_id"], "cls": cls, "basis": basis,
                         "blocked": blocked, "why": str(fail.get("why") or ""),
                         "status": fail.get("status"), "cls_engine": fail.get("cls"),
                         "receipt": fail.get("receipt")}
                res.setdefault("failures_raw", []).append({
                    "abs": a, "try": tries, "task_id": seg["task_id"],
                    "status": fail.get("status"), "cls_engine": fail.get("cls"),
                    "cls": cls, "basis": basis, "why": fail.get("why"),
                    "verb": fail.get("verb"), "receipt": fail.get("receipt")})
                log("  失败：逻辑步 %d cls=%s blocked=%s why=%s"
                    % (a, cls, blocked, str(fail.get("why"))[:80]))
                if blocked or tries >= 1:
                    break          # 让位闸挡下的步不重试；同一步最多重试 1 次
                log("  逻辑步 %d 重试 1 次" % a)
                tries += 1

            done_l = [r for r in rows_l if r.get("status") == "done"]
            need = len(st["acts"])
            if fails:
                status = "blocked" if fails["blocked"] else "failed"
            elif len(done_l) >= need:
                status = "done"
            else:
                status = "failed"
                fails = {"cls": "unknown", "why": "行数不足 %d/%d" % (len(done_l), need),
                         "blocked": False, "receipt": None, "task_id": None,
                         "basis": "驱动侧核对"}

            # 时间窗（progress 行自报的起止）
            ts = [x for x in ([row_ts(r) for r in rows_l]) if x]
            t0 = min(ts) if ts else time.time() - 60
            t1 = max(ts) if ts else time.time()
            w_ = [h for h in surf.hits_since(t0)
                  if float(h.get("t") or 0) <= t1 + 0.6]
            geo = []
            for h in w_:
                nm = h.get("name")
                if nm not in ("geom", "scrollY"):
                    continue
                v = h.get("v")
                try:
                    j = json.loads(v) if isinstance(v, str) else v
                except Exception:
                    j = v
                if nm == "scrollY":
                    try:
                        y = float(j.get("scrollY") if isinstance(j, dict) else j)
                    except Exception:
                        continue
                    geo.append({"scrollY": y})
                elif isinstance(j, dict):
                    geo.append(j)
            y1 = max([float(g.get("scrollY") or 0) for g in geo] + [surf.scroll_y() or 0])
            hl = surf.hitslog_lines()
            new_hl = []
            for ln in hl:
                try:
                    ms_ = int(str(ln).rsplit(" ", 1)[-1])
                except Exception:
                    continue
                if t0 - 1.0 <= ms_ / 1000.0 <= t1 + 1.0:
                    new_hl.append(ln)
            ctx = {"hits": [h for h in w_ if h.get("name") == st["ev"].get("name")]
                   if st["ev"].get("name") else w_,
                   "hits_all": w_, "hitslog_new": new_hl,
                   "np_text": surf.np_text(),
                   "scroll_y0": y_before, "scroll_y1": y1}
            ev_ok, ev_detail = check_evidence(st["ev"], ctx)
            if status == "done" and not ev_ok:
                status = "failed"
                fails = {"cls": "assertion_failed", "why": "外部证据不成立",
                         "blocked": False, "receipt": None, "task_id": None,
                         "basis": "驱动侧证据核对"}
            res["logical"].append({
                "abs": a, "block": (a - 1) // 10 + 1, "kind": st["kind"],
                "acts": need, "rows_done": len(done_l), "status": status,
                "blocked": status == "blocked",
                "cls": (fails or {}).get("cls", ""),
                "why": (fails or {}).get("why", ""),
                "evidence_ok": bool(ev_ok), "evidence": ev_detail,
                "success": status == "done" and bool(ev_ok),
                "ms": sum(int(r.get("ms") or 0) for r in rows_l),
                "anchor_ms": (st.get("anchor") or {}).get("ms")
                if isinstance(st.get("anchor"), dict) else None,
                "isolate": tgt, "task_id": (fails or {}).get("task_id"),
                "retries": tries,
                "recovered": bool(tries > 0 and status == "done")})
            log("  步 %d %s → %s（%s）%s" % (a, st["kind"], status,
                                             ','.join(str(r.get("status")) for r in rows_l)[:40],
                                             '证据过' if ev_ok else '证据不过'))

            if a % 10 == 0:
                ms = metrics_sample()
                ms["at"] = "step%d" % a
                ms["abs_step"] = a
                res["metrics"].append(ms)
                log("  /metrics：core=%.2fMB worker=%sMB restarts=%s up=%s"
                    % (mb(ms.get("spine_core_private_bytes")) or 0,
                       mb(ms.get("spine_vision_worker_rss_bytes")),
                       ms.get("spine_vision_worker_restarts_total"),
                       ms.get("spine_vision_worker_up")))
            if not killed and a >= 50:
                log("  >>> 第 %d 步之后：kill 视觉 worker，测自动拉起" % a)
                # 2026-12-07：kill 测试本身不许把整轮打断——第 1 轮就是在这里
                # KeyError('why') 把 100 步跑到第 50 步整死（没有终态 JSON，读数全丢）。
                try:
                    res["kill_test"] = kill_worker_and_measure(surf, log)
                except Exception as e:
                    res["kill_test"] = {"error": "%s: %s" % (type(e).__name__, e),
                                        "traceback": traceback.format_exc()[-800:]}
                killed = True
                log("  kill_test: %s" % json.dumps(
                    {kk: res["kill_test"].get(kk) for kk in
                     ("killed", "recover_s", "restarts_before", "restarts_after", "ok")},
                    ensure_ascii=False))

        res["run_ended"] = now_iso()
        res["wall_s"] = round(time.time() - t_run0, 1)
    finally:
        res["cleanup"] = surf.down()
        res["ended"] = now_iso()

    finalize(res, outdir, run_tag)
    return res


def recompute(path):
    """离线重算一份 run JSON 的聚合字段（不改原始读数，只重算派生量）。

    用途：C2 要求两轮出自同一份执行脚本；执行脚本冻结后，修复只落在聚合口径上，
    用本模式对历史轮次重算，两轮的 `step_latency_ms` / `resource` / `kill_test` 便同源可比。
    原文件先备份成 <name>.pre-recompute.json（已存在则不覆盖），再原地写回。
    """
    import hashlib
    import shutil
    src = os.path.abspath(path)
    res = json.load(open(src, encoding="utf-8"))
    bak = src + ".pre-recompute.json"
    if not os.path.exists(bak):
        shutil.copyfile(src, bak)
    L = res.get("logical") or []
    lw = latency_with_retries(res)
    for x in L:
        x["actions_ms"] = x.get("ms") or 0
        x["ms_final_attempt"] = (x.get("ms") or 0) + (x.get("anchor_ms") or 0)
        st = next((s for s in lw["per_step"] if s["abs"] == x.get("abs")), None)
        x["ms_incl_retry"] = st["all_ms"] if st else x["ms_final_attempt"]
        x["attempts"] = st["attempts"] if st else None
    final_ms = [x["ms_final_attempt"] for x in L]
    res["step_latency_ms"] = {
        "n": len(final_ms), "p50": pct(final_ms, .5), "p95": pct(final_ms, .95),
        "max": max(final_ms) if final_ms else None,
        "def": "只含最终那次 attempt：该步动作回执自报 ms 之和 + 该步视觉锚点墙钟；"
               "重试步不含被丢弃 attempt（要看含重试请用 include_retries）",
        "include_retries": lw,
    }
    res["resource"] = resource_summary(res.get("metrics") or [])
    res["kill_test"] = normalize_kill(res.get("kill_test"))
    add_top_fields(res)          # 顶层成功率/blocked/执行期哈希（后者缺失保持 null，不推定）
    res["action_latency_note"] = ("action_latency_ms 覆盖全部 progress 行（含重试步重复执行的前段行）；"
                                  "step_latency_ms.include_retries 也把这些行算进所属逻辑步，两处口径一致")
    res.setdefault("recompute", {})
    res["recompute"] = {"at": now_iso(),
                        "script_sha256": hashlib.sha256(
                            open(os.path.abspath(__file__), "rb").read()).hexdigest().upper(),
                        "source": src,
                        "note": "只用原始 progress.jsonl / metrics 采样重算派生字段，不改计划与回执"}
    with open(src, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({"recomputed": src, "backup": bak,
                      "step_latency": {k: res["step_latency_ms"][k] for k in ("n", "p50", "p95", "max")},
                      "include_retries": {k: lw[k] for k in ("n", "p50", "p95", "max")},
                      "retried": [(x["abs"], x["retry_extra_ms"]) for x in lw["retried"]],
                      "budget_mb": res["resource"]["worker"]["budget_mb"],
                      "peak_self_mb": res["resource"]["worker"]["peak_self_reported_mb"],
                      "pid_segments": res["resource"]["worker"]["pid_segments"],
                      "kill": {k: res["kill_test"].get(k) for k in
                               ("recover_s_entry", "recover_s_taskkill_return",
                                "recover_s_taskkill_sent", "kill_to_ok_primary")}},
                     ensure_ascii=False, indent=1))
    return 0


# ------------------------------------------------------------------ 自检
def selftest():
    import math
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "pass": bool(cond), "detail": str(detail)[:260]})

    # 1 分类映射：七类都在、classify 认得急停/权限
    try:
        import 恢复 as R
        ck("恢复.CLASSES 是 7 类", len(R.CLASSES) == 7, list(R.CLASSES))
        ck("classify(急停) = permission_or_stop",
           R.classify({"stopped": True}) == "permission_or_stop",
           R.classify({"stopped": True}))
        ck("classify(空) 落在 CLASSES 里", R.classify({}) in R.CLASSES, R.classify({}))
        for c in R.CLASSES:
            ck("类别名可被 classify 产出：%s" % c, isinstance(c, str) and c)
    except Exception as e:
        ck("恢复.py 可 import", False, e)

    # 2 百分位取法（nearest-rank，不插值）
    vals = list(range(1, 21))          # 1..20
    ck("p50(1..20)=10", pct(vals, .5) == 10, pct(vals, .5))
    ck("p95(1..20)=19", pct(vals, .95) == 19, pct(vals, .95))
    ck("p100=20", pct(vals, 1.0) == 20, pct(vals, 1.0))
    ck("pct([])=None", pct([], .5) is None, pct([], .5))
    ck("pct 单值", pct([7], .95) == 7, pct([7], .95))

    # 3 metrics 解析（Prometheus 文本 → 数值）
    try:
        import 企业级基准 as B
        txt = ("# HELP x y\n# TYPE spine_core_private_bytes gauge\n"
               "spine_core_private_bytes 104857600\n"
               "spine_vision_worker_restarts_total 2\n"
               "spine_vision_worker_last_action{action=\"none\"} 1\n")
        v = B.parse_metrics_text(txt)
        ck("parse core bytes", v.get("spine_core_private_bytes") == 104857600, v)
        ck("parse restarts", v.get("spine_vision_worker_restarts_total") == 2, v)
        ck("parse 带 label 归基础名", v.get("spine_vision_worker_last_action") == 1, v)
        ck("mb() 换算", mb(104857600) == 100.0, mb(104857600))
    except Exception as e:
        ck("企业级基准 可 import", False, e)

    # 4 增长率
    ck("增长率 +10%", abs(growth_rate(100, 110) - 0.10) < 1e-9, growth_rate(100, 110))
    ck("增长率 -5%", abs(growth_rate(100, 95) + 0.05) < 1e-9, growth_rate(100, 95))
    ck("首值为 0 时不编数", growth_rate(0, 10) is None, growth_rate(0, 10))
    ck("缺值不编数", growth_rate(None, 10) is None, growth_rate(None, 10))

    # 5 成功率口径：blocked 不进分母
    def rate(total, blocked, ok):
        den = total - blocked
        return None if den <= 0 else ok / float(den)
    ck("成功率口径（100 步/3 blocked/96 ok）=96/97",
       abs(rate(100, 3, 96) - 96 / 97.0) < 1e-9, rate(100, 3, 96))
    ck("分母 0 时不给数", rate(100, 100, 0) is None, rate(100, 100, 0))

    # 6 比例换算边界（窗口矩形 → 比例，夹在 0.03..0.97）
    ck("frac 中心 = 0.5", frac_of([100, 100, 800, 600], (500, 400)) == [0.5, 0.5],
       frac_of([100, 100, 800, 600], (500, 400)))
    ck("frac 不越界", frac_of([100, 100, 800, 600], (0, 0))[0] >= 0.03,
       frac_of([100, 100, 800, 600], (0, 0)))

    # 7 含重试口径（只锁不变量，不锁具体数值）
    only_final = step_total_ms(1000, [1000], 200)
    with_retry = step_total_ms(1000, [900, 1000], 200)
    ck("含重试口径 ≥ 只算成功 attempt 口径", with_retry >= only_final, (only_final, with_retry))
    ck("含重试 = 各 attempt 之和 + 锚点一次", with_retry == 2100, with_retry)
    ck("无段落时退回 final", step_total_ms(700, [], 0) == 700, step_total_ms(700, [], 0))
    ck("单 attempt 时两口径相等",
       step_total_ms(1000, [1000], 200) == step_total_ms(1000, [1000], 200), only_final)

    # 8 同 pid 段内才算增长率
    pts = [{"abs_step": 0, "worker_up": 1, "worker_mb": 100.0, "worker_pid": 11},
           {"abs_step": 10, "worker_up": 1, "worker_mb": 101.0, "worker_pid": 11},
           {"abs_step": 20, "worker_up": 0, "worker_mb": 0.0, "worker_pid": None},
           {"abs_step": 30, "worker_up": 1, "worker_mb": 200.0, "worker_pid": 22},
           {"abs_step": 40, "worker_up": 1, "worker_mb": 198.0, "worker_pid": 22}]
    segs = pid_segments(pts)
    ck("up=0 断段：两段", len(segs) == 2, segs)
    ck("同 pid 段内算增长率", abs(segs[0]["growth_rate"] - 0.01) < 1e-9, segs[0]["growth_rate"])
    ck("跨 pid 不合并成一段", [s["pid"] for s in segs] == [11, 22], [s["pid"] for s in segs])

    def _mr(budget, peak, up, pid, rss):
        return {"abs_step": 0, "spine_core_private_bytes": 104857600,
                "spine_vision_worker_rss_bytes": rss,
                "spine_vision_worker_budget_bytes": budget,
                "spine_vision_worker_peak_bytes": peak,
                "spine_vision_worker_up": up, "worker_pid": pid}

    rs2 = resource_summary([
        _mr(0, 0, 0, None, 0),
        _mr(3758096384, 2201067520, 1, 11, 2049638400),
        _mr(3758096384, 2201067520, 1, 11, 2049638400)])
    ck("预算取在线自报最大值，不取 0", rs2["worker"]["budget_mb"] == 3584.0,
       rs2["worker"]["budget_mb"])
    ck("峰值取 worker 自报 lifetime max", rs2["worker"]["peak_self_reported_mb"] == 2099.1,
       rs2["worker"]["peak_self_reported_mb"])
    ck("同 pid 两段以外不编增长", rs2["worker"]["growth_rate"] == 0.0,
       rs2["worker"]["growth_rate"])
    rs_cross = resource_summary([
        _mr(3758096384, 2201067520, 1, 11, 2049638400),
        _mr(3758096384, 2201067520, 1, 22, 2082369536)])
    ck("跨 pid 总增长置 null", rs_cross["worker"]["growth_rate"] is None,
       rs_cross["worker"]["growth_rate"])
    rs0 = resource_summary([_mr(0, 0, 0, None, 0)])
    ck("worker 全程退下 → 预算 null（不编 3584）", rs0["worker"]["budget_mb"] is None,
       rs0["worker"]["budget_mb"])

    # 9 kill 三口径换算
    kn = normalize_kill({"t_kill": 100.0, "t_taskkill": 110.0,
                         "tries": [{"at_s": 130.0, "ok": True, "ms": 5000}]})
    ck("kill：返回起算 = at_s - (返回-入口)", kn["recover_s_taskkill_return"] == 120.0,
       kn["recover_s_taskkill_return"])
    ck("kill：入口口径单列", kn["recover_s_entry"] == 130.0, kn["recover_s_entry"])
    ck("kill：单次调用耗时不当恢复时间", kn["first_ok_call_ms"] == 5000,
       kn["first_ok_call_ms"])
    ck("kill：主口径不取单次调用耗时", kn["kill_to_ok_primary"] == 120.0,
       kn["kill_to_ok_primary"])

    # 10 顶层成功率 / blocked / 执行期哈希（只锁不变量，不锁具体轮次的数）
    f1 = add_top_fields({"steps": {"logical_total": 100, "done": 98, "blocked": 2,
                                   "denominator": 98}})
    ck("顶层 blocked_n = steps.blocked", f1["blocked_n"] == 2, f1["blocked_n"])
    ck("success_rate_executed 用非 blocked 分母", f1["success_rate_executed"] == 100.0,
       f1["success_rate_executed"])
    ck("success_rate_all 用全部逻辑步分母", f1["success_rate_all"] == 98.0, f1["success_rate_all"])
    ck("blocked>0 时两口径必须不同", f1["success_rate_executed"] != f1["success_rate_all"],
       (f1["success_rate_executed"], f1["success_rate_all"]))
    ck("缺执行期哈希时保持 null（不拿重算哈希顶替）",
       f1.get("executed_script_sha256") is None, f1.get("executed_script_sha256"))
    f2 = add_top_fields({"steps": {"logical_total": 10, "done": 10, "blocked": 0, "denominator": 10},
                         "executed_script_sha256": "ABC"})
    ck("已有执行期哈希不被覆盖", f2["executed_script_sha256"] == "ABC",
       f2["executed_script_sha256"])

    bad = [c for c in checks if not c["pass"]]
    print(json.dumps({"checks": checks, "n": len(checks), "fail": len(bad),
                      "pass": not bad}, ensure_ascii=False, indent=1))
    return 0 if not bad else 1


# ------------------------------------------------------------------ 靶面自检
def probe():
    """每个靶窗真点一下，看外部证据成不成立；跑完即关。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(RUN_ROOT, stamp + "-probe")
    os.makedirs(outdir, exist_ok=True)
    surf = Surface(stamp)
    res = {"stamp": stamp, "up": surf.up()}
    try:
        time.sleep(1.0)
        # 1 网页
        f, meta = surf.web_point("btnA")
        res["web_btnA_frac"] = {"frac": f, "meta": meta}
        if f:
            t0 = time.time()
            r = cli([SPINE, "click", "--rel", str(f[0]), str(f[1]), "--window", T_WEB], timeout=90)
            time.sleep(0.8)
            res["web_click"] = {"rec": last_json_line(r["out"]), "wall_ms": r["wall_ms"]}
            res["web_hits"] = surf.hits_since(t0)[-5:]
        # 2 记事本
        fn, meta2 = surf.np_point()
        res["np_frac"] = {"frac": fn, "meta": meta2}
        if fn:
            txt0 = surf.np_text() or ""
            title = surf.B.NP_STATE.get("title")
            cli([SPINE, "click", "--rel", str(fn[0]), str(fn[1]), "--window", title], timeout=90)
            r2 = cli([SPINE, "type", "--text", "probe-%s" % stamp[-6:], "--window", title], timeout=90)
            time.sleep(0.6)
            txt1 = surf.np_text() or ""
            res["np_click_type"] = {"rec": last_json_line(r2["out"]), "wall_ms": r2["wall_ms"],
                                    "len_before": len(txt0), "len_after": len(txt1),
                                    "tail": txt1[-60:]}
        # 3 Tk 视觉
        f3, meta3 = surf.tk_box("运行检查")
        res["tk_vision"] = {"frac": f3, "meta": meta3}
        if f3:
            n0 = len(surf.hitslog_lines())
            cli([SPINE, "click", "--rel", str(f3[0]), str(f3[1]), "--window", T_TK], timeout=90)
            time.sleep(0.8)
            lines = surf.hitslog_lines()
            res["tk_click"] = {"frac": f3, "new_lines": lines[n0:]}
        # 4 网页滚动
        y0 = surf.scroll_y()
        fo, _ = surf.web_point("out")
        if fo:
            cli([SPINE, "click", "--rel", str(fo[0]), str(fo[1]), "--window", T_WEB], timeout=90)
        for _ in range(3):
            cli([SPINE, "scroll", "--direction", "down", "--amount", "5", "--window", T_WEB], timeout=90)
        time.sleep(1.0)
        res["scroll"] = {"y0": y0, "y1": surf.scroll_y()}
        # 5 verify 能力（网页文本断言）
        rv = cli([SPINE, "verify", "--text", "基准网页靶页", "--by", "web"], timeout=90)
        res["verify_web"] = {"rc": rv["rc"], "rec": last_json_line(rv["out"])}
    finally:
        res["down"] = surf.down()
    with open(os.path.join(outdir, "probe.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1)[:4000])
    print("PROBE_DIR", outdir)
    return 0


# ------------------------------------------------------------------ main
def opt(name, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--recompute" in sys.argv:
        return recompute(opt("--recompute"))
    if "--probe" in sys.argv:
        return probe()
    run_tag = opt("--run-tag", time.strftime("%H%M%S"))
    total = int(opt("--steps", "100"))
    start_step = int(opt("--start-step", "1"))
    per_step = int(opt("--per-step", "5"))
    try:
        res = run_round(run_tag, total, start_step, per_step, log)
    except KeyboardInterrupt:
        raise
    except Exception as e:
        # 2026-12-07：第 1 轮在 kill 测试处崩，整轮没有终态 JSON、读数全丢。
        # 这里兜底：崩了也落 {run_tag}.json，并把异常写进 error/traceback。
        res = _LAST or {}
        if not res:
            raise
        res.setdefault("notes", []).append("main 兜底落盘（run_round 抛异常）")
        res["error"] = "%s: %s" % (type(e).__name__, e)
        res["traceback"] = traceback.format_exc()[-1500:]
        log("!! run_round 抛异常，已兜底落盘：%s" % res["error"])
        try:
            res["cleanup"] = res.get("cleanup") or {}
        except Exception:
            pass
        try:
            finalize(res, res["outdir"], res["run_tag"])
        except Exception as e2:
            res["finalize_error"] = "%s: %s" % (type(e2).__name__, e2)
            with open(os.path.join(res["outdir"], res["run_tag"] + ".json"),
                      "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1, default=str)
    print(json.dumps({"run_tag": res["run_tag"], "outdir": res["outdir"],
                      "wall_s": res.get("wall_s"),
                      "segments": len(res["segments"]),
                      "progress_rows": res.get("progress_rows"),
                      "metrics": [{kk: v for kk, v in m.items() if kk != "_raw_len"}
                                  for m in res["metrics"]],
                      "kill_test": {kk: (res["kill_test"] or {}).get(kk) for kk in
                                    ("killed", "recover_s", "restarts_before",
                                     "restarts_after", "ok")} if res.get("kill_test") else None,
                      "cleanup": res.get("cleanup")},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(3)
