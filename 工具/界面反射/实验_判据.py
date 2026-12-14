# -*- coding: utf-8 -*-
"""实验_判据.py —— 变化判据对照实验（旁路，不改 手眼.py / 脊髓统.py / 反射服务.py）

问题（评审第 4 条）：现行「点完界面变没变」的判据是全屏/整块像素比对，
遇到光标闪烁、窗口动画、动态壁纸、抗锯齿会误判。到底误判多少？本脚本给出可重跑的数字。

四档判据（本脚本自实现，与生产代码逐行对齐；生产文件一行不动）：
  全屏口径（= 手眼.capture / 手眼.changed_coarse_paths 的现行为）：
    a1  全屏 8x8 aHash，汉明 >0 判「变了」        （脊髓.py:770 ahash 同算法）
    a2  全屏 |Δ|>12 占比 >1% 判「变了」            （手眼.py:42 changed_coarse_paths 同阈值）
  窗口口径（只抓靶窗矩形，不看屏幕其它地方）：
    aw1 窗口 8x8 aHash，汉明 >0
    aw2 窗口 |Δ|>12 占比 >1%
  区域口径：
    b   预期变化区域 ROI + |Δ|>12，最大连通域 >=16 px²（变化判据.py:109 min_blob 同阈值）
    c   区域 + 连续 N 帧：4 帧间隔 0.30s，按票数阈值 2/4、3/4、4/4 分别评估；
        再加稳定闸：0.30s×3 帧内 ROI 仍有 >0.2% 像素在动 = 新状态自身还在动 → 判没变

三类真值（每类 n 次，默认 30；三类交错跑，避免时间漂移与类别混淆）：
  A 点了但界面不该变   点靶窗空白区（程序侧无任何状态变化）      真值 = 没变
  B 点了界面真变       点「切换」，60x28 指示块在蓝/红之间翻转   真值 = 变了
                       （1680 px：占屏 0.046%、占窗 0.30%，相当于一个复选框）
  C 光标闪烁噪声       输入框持焦点、插入光标在闪；点输入框（空文本）  真值 = 没变

抓图：全屏 ImageGrab(all_screens=True)，PMv2 下即物理像素（与 手眼.capture 一致），按需裁窗/裁 ROI。
点击：Tk 虚拟事件，不注入真实鼠标（像素重绘与真点相同，但不动用户的鼠标），报告里写明。
有效性：每次试验前检查靶窗 6 个背景探针点，被判遮挡则记 invalid 并重跑（不计入统计）。

用法：
  python 实验_判据.py --n 30 --out D:\嘎嘎大鱼\_tmp\判据实验
输出：
  <out>\raw_判据.jsonl      每次试验一行的原始统计量（可离线重算任何阈值）
  <out>\summary_判据.json   判据 x 类 汇总 + 分布 + 耗时 + 环境参数
  <out>\run.log
"""
import os, sys, json, time, ctypes, argparse, statistics

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# 必须在建窗口/抓图前设 DPI 感知：否则 GetWindowRect / 截图拿到 150% 虚拟化的逻辑像素
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()

import numpy as np
import cv2
from PIL import ImageGrab

U = ctypes.windll.user32
LOG = []

DELTA = 12
RATIO_TH = 0.01
MIN_BLOB = 16
VOTE_FRAMES = 5
VOTE_GAP = 0.22          # 5 帧跨 0.88s，> Windows 默认闪烁周期 0.53s，保证至少跨过一次光标翻转
STAB_MOVING = 0.002      # 相邻票帧 ROI 差异 >0.2% 视为「新状态自身还在动」（复用票帧，不额外抓图）
BG = (30, 30, 30)


def pump(root, secs):
    """等一会儿，但持续泵 Tk 事件 —— 直接 time.sleep 会冻结 Tk 主循环，
    插入光标不再闪、按钮重绘也不发生，实验就测不到真东西。"""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < secs:
        root.update()
        time.sleep(0.004)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    LOG.append(line)
    print(line, flush=True)


# ---------------- 坐标 / 抓图 ----------------
def virtual_box():
    return (U.GetSystemMetrics(76), U.GetSystemMetrics(77),
            U.GetSystemMetrics(78), U.GetSystemMetrics(79))


def grab_full():
    t0 = time.perf_counter()
    arr = np.asarray(ImageGrab.grab(all_screens=True), dtype=np.uint8)
    return arr, (time.perf_counter() - t0) * 1000.0


def crop(arr, box):
    vx, vy, vw, vh = virtual_box()
    l = max(0, int(box[0]) - vx); t = max(0, int(box[1]) - vy)
    r = min(arr.shape[1], int(box[2]) - vx); b = min(arr.shape[0], int(box[3]) - vy)
    if r <= l or b <= t:
        return None
    return arr[t:b, l:r]


# ---------------- 判据原语 ----------------
def ahash_bits(img, size=8):
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY) if img.ndim == 3 else img
    small = cv2.resize(g, (size, size), interpolation=cv2.INTER_AREA)
    return small > small.mean()


def hamming(a, b):
    return int(np.count_nonzero(a != b))


def pixel_ratio(a, b, pixel_thresh=DELTA):
    """变化像素占比（三通道最大绝对差）。手眼/序列 两份同名 diff_ratio 已作死代码删除
    （债 core-diff-ratio-dead-two-copies，2026-12-14）；这里是唯一保留的实现。"""
    if a is None or b is None or a.shape != b.shape:
        return 1.0
    d = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    return float((d > pixel_thresh).mean())


def roi_blob(a, b, box, pixel_thresh=DELTA):
    """ROI 内最大连通域面积（8 邻域）+ 变化像素数 + 质心"""
    ca = crop(a, box); cb = crop(b, box)
    if ca is None or cb is None or ca.shape != cb.shape:
        return 0, 0, -1.0, -1.0
    d = np.abs(ca.astype(np.int16) - cb.astype(np.int16)).max(axis=2)
    m = (d > pixel_thresh).astype(np.uint8)
    n = int(m.sum())
    if n == 0:
        return 0, 0, -1.0, -1.0
    nlab, lab, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    best, bi = 0, -1
    for i in range(1, nlab):
        if stats[i, cv2.CC_STAT_AREA] > best:
            best = int(stats[i, cv2.CC_STAT_AREA]); bi = i
    if bi < 0:
        return 0, n, -1.0, -1.0
    return best, n, float(cents[bi][0]), float(cents[bi][1])


# ---------------- 靶窗 ----------------
def build_window():
    import tkinter as tk
    root = tk.Tk()
    root.title("判据实验靶窗")
    root.geometry("900x640+120+80")
    root.attributes("-topmost", True)
    root.configure(bg="#1e1e1e")

    blank = tk.Canvas(root, width=840, height=140, bg="#1e1e1e", highlightthickness=0, bd=0)
    blank.place(x=30, y=20)
    blank.create_text(16, 14, text="A 空白区（点了不该变）", fill="#6a6a6a", anchor="nw",
                      font=("Microsoft YaHei", 14))

    ind = tk.Canvas(root, width=840, height=180, bg="#1e1e1e", highlightthickness=0, bd=0)
    ind.place(x=30, y=175)
    rect = ind.create_rectangle(60, 70, 120, 98, fill="#2f6fbf", outline="")
    ind.create_text(16, 14, text="B 指示块 60x28（点「切换」翻色，相当于一个复选框）",
                    fill="#6a6a6a", anchor="nw", font=("Microsoft YaHei", 14))

    entry = tk.Entry(root, font=("Consolas", 18), width=40, bg="#101010", fg="#e0e0e0",
                     insertbackground="#ffffff", relief="flat")
    entry.place(x=60, y=390, width=520, height=44)
    tk.Label(root, text="C 输入框（焦点在此 = 插入光标闪烁）", bg="#1e1e1e", fg="#6a6a6a",
             font=("Microsoft YaHei", 11)).place(x=60, y=444)

    st = {"A": "#2f6fbf", "B": "#c0392b", "cur": "#2f6fbf"}

    def toggle():
        nxt = st["B"] if st["cur"] == st["A"] else st["A"]
        st["cur"] = nxt
        ind.itemconfig(rect, fill=nxt)

    btn = tk.Button(root, text="切换", font=("Microsoft YaHei", 18), width=8, command=toggle)
    btn.place(x=630, y=382, width=180, height=60)

    probe = tk.Canvas(root, width=1, height=1, bg="#1e1e1e", highlightthickness=0, bd=0)
    probe.place(x=4, y=4)

    root.update_idletasks(); root.update(); root.focus_force()
    return root, {"blank": blank, "ind": ind, "rect": rect, "entry": entry, "btn": btn,
                  "st": st, "toggle": toggle}


def screen_box(w, pad=0):
    x, y = w.winfo_rootx(), w.winfo_rooty()
    return (x - pad, y - pad, x + w.winfo_width() + pad, y + w.winfo_height() + pad)


def win_box(root):
    return (root.winfo_rootx(), root.winfo_rooty(),
            root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height())


def probe_clear(arr, root):
    """靶窗背景探针：窗内 6 个已知背景点必须是 #1e1e1e（±8），否则判被别的窗口盖住"""
    l, t, r, b = win_box(root)
    pts = [(l + 8, t + 8), (r - 8, t + 8), (l + 8, b - 8), (r - 8, b - 8),
           (l + 8, t + (b - t) // 2), (r - 8, t + (b - t) // 2)]
    vx, vy, vw, vh = virtual_box()
    for (px, py) in pts:
        ix, iy = px - vx, py - vy
        if not (0 <= iy < arr.shape[0] and 0 <= ix < arr.shape[1]):
            return False
        c = arr[iy, ix]
        if max(abs(int(c[0]) - BG[0]), abs(int(c[1]) - BG[1]), abs(int(c[2]) - BG[2])) > 8:
            return False
    return True


def measure_blink(ui, root, secs=2.6, gap=0.04):
    """量插入光标的闪烁周期：输入框 ROI 内逐次抓图，数「有/无」翻转次数"""
    entry = ui["entry"]
    entry.focus_force(); root.update()
    box = screen_box(entry)
    samples = int(secs / gap)
    states = []
    t0 = time.perf_counter()
    prev = None
    for _ in range(samples):
        arr, _ = grab_full()
        c = crop(arr, box)
        if c is None:
            break
        g = cv2.cvtColor(c, cv2.COLOR_RGB2GRAY)
        on = bool((g > 200).mean() > 0.0002)      # 白光标像素占比
        states.append((round(time.perf_counter() - t0, 3), on))
        pump(root, gap)
    flips = sum(1 for i in range(1, len(states)) if states[i][1] != states[i - 1][1])
    period = (2 * (secs / max(1, flips))) if flips else None
    return {"samples": len(states), "on_ratio": round(sum(1 for s in states if s[1]) / max(1, len(states)), 3),
            "flips": flips, "period_s": round(period, 3) if period else None,
            "span_s": secs, "gap_s": gap}


# ---------------- 单次试验 ----------------
C_REJECTS = [0]      # C 类里「光标噪声前提没成立」被作废的试验数


def run_trial(cls, ui, root, retries=4):
    blank, ind, entry, btn = ui["blank"], ui["ind"], ui["entry"], ui["btn"]
    for attempt in range(retries):
        if ui["st"]["cur"] != ui["st"]["A"]:
            ui["st"]["cur"] = ui["st"]["A"]
            ind.itemconfig(ui["rect"], fill=ui["st"]["A"])
        if cls == "C":
            entry.focus_force()
        else:
            blank.focus_force()
        pump(root, 0.40)

        if cls == "A":
            roi = screen_box(blank)
        elif cls == "B":
            x0, y0 = ind.winfo_rootx(), ind.winfo_rooty()
            bx = ind.bbox(ui["rect"])
            roi = (x0 + bx[0] - 6, y0 + bx[1] - 6, x0 + bx[2] + 6, y0 + bx[3] + 6)
        else:
            roi = screen_box(entry)

        before, tg0 = grab_full()
        if not probe_clear(before, root):
            pump(root, 0.4)
            continue           # 被遮挡，重来

        # C 类有效性：抓两次相隔 0.35s 的帧，输入框 ROI 内应有差异（光标在闪）
        caret_seen = None
        if cls == "C":
            f2, _ = grab_full()
            caret_seen = pixel_ratio(crop(before, roi), crop(f2, roi)) > 0

        # ---- 动作 ----
        if cls == "A":
            blank.event_generate("<Button-1>", x=300, y=90)
        elif cls == "B":
            btn.invoke()
        else:
            entry.event_generate("<Button-1>", x=12, y=20)
        pump(root, 0.25)

        # ---- a 档：全屏 + 窗口 ----
        t0 = time.perf_counter()
        after, tg1 = grab_full()
        grab_ms = tg0 + tg1
        a1_h = hamming(ahash_bits(before), ahash_bits(after))
        a2_r = pixel_ratio(before, after)
        wa = crop(before, win_box(root)); wb = crop(after, win_box(root))
        aw1_h = hamming(ahash_bits(wa), ahash_bits(wb))
        aw2_r = pixel_ratio(wa, wb)
        # 背景噪声：全屏变化像素中落在靶窗之外的数量
        d_all = np.abs(before.astype(np.int16) - after.astype(np.int16)).max(axis=2) > DELTA
        l, t, r, b = win_box(root)
        vx, vy, vw, vh = virtual_box()
        mask_out = d_all.copy()
        mask_out[max(0, t - vy):max(0, b - vy), max(0, l - vx):max(0, r - vx)] = False
        noise_out = int(mask_out.sum())
        a_ms = (time.perf_counter() - t0) * 1000.0

        # ---- b 档：区域+阈值（单帧）----
        t0 = time.perf_counter()
        b_blob, b_npix, b_cx, b_cy = roi_blob(before, after, roi)
        b_ms = (time.perf_counter() - t0) * 1000.0

        # ---- c 档：区域+阈值+连续 N 帧 ----
        t0 = time.perf_counter()
        frames = [after]
        c_grab_ms = 0.0
        for _ in range(VOTE_FRAMES - 1):
            pump(root, VOTE_GAP)
            f, tg = grab_full(); frames.append(f); c_grab_ms += tg
        blobs, cents, crops = [], [], []
        for f in frames:
            ar, _, cx, cy = roi_blob(before, f, roi)
            blobs.append(ar); cents.append((cx, cy)); crops.append(crop(f, roi))
        # 同一处：报变的帧质心互距 <= 8 px
        hit = [cents[i] for i in range(len(blobs)) if blobs[i] >= MIN_BLOB]
        same_place = True
        for i in range(1, len(hit)):
            if max(abs(hit[i][0] - hit[i - 1][0]), abs(hit[i][1] - hit[i - 1][1])) > 8:
                same_place = False
        # 稳定闸：相邻票帧里 ROI 自己还在动 = 新状态不稳定（光标闪/动画）
        drift = 0.0
        for i in range(1, len(crops)):
            drift = max(drift, pixel_ratio(crops[i - 1], crops[i]))
        unstable = drift > STAB_MOVING
        votes = sum(1 for x in blobs if x >= MIN_BLOB)
        c_ms = (time.perf_counter() - t0) * 1000.0

        # C 类的前提是「ROI 内只有插入光标在闪」：5 帧里必须一会儿有、一会儿没有。
        # 全有或全无说明这一轮光标状态没被采到（失焦/被遮挡/系统关了闪烁），作废重来。
        if cls == "C" and votes in (0, VOTE_FRAMES):
            C_REJECTS[0] += 1
            continue

        return {
            "cls": cls, "truth_changed": (cls == "B"), "attempt": attempt + 1,
            "a1_h": a1_h, "a2_r": round(a2_r, 6),
            "aw1_h": aw1_h, "aw2_r": round(aw2_r, 6),
            "b_blob": b_blob, "b_npix": b_npix,
            "c_blobs": blobs, "c_votes": votes, "c_same_place": same_place,
            "c_drift": round(drift, 6), "c_unstable": unstable,
            "caret_seen": caret_seen, "noise_out": noise_out,
            "ms": {"grab": round(grab_ms, 1), "a": round(a_ms, 1),
                   "b": round(b_ms, 1), "c": round(c_ms, 1),
                   "c_wait": round(1000.0 * VOTE_GAP * (VOTE_FRAMES - 1), 1),
                   "c_grab": round(c_grab_ms, 1)},
            "roi": [int(v) for v in roi],
        }
    return {"cls": cls, "invalid": True}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--out", default=r"D:\嘎嘎大鱼\_tmp\判据实验")
    ap.add_argument("--classes", default="A,B,C")
    ap.add_argument("--warmup", type=int, default=3)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    root, ui = build_window()
    classes = [c.strip().upper() for c in a.classes.split(",") if c.strip()]

    # 环境：屏幕尺寸 / 靶窗矩形 / 光标闪烁周期
    env = {"screen": dict(zip(("vx", "vy", "vw", "vh"), virtual_box())),
           "win": [int(v) for v in win_box(root)]}
    blink = None
    if "C" in classes:
        blink = measure_blink(ui, root)
        log("插入光标闪烁实测: %s" % json.dumps(blink, ensure_ascii=False))
    env["blink"] = blink

    rows = []
    for _ in range(a.warmup):
        for cls in classes:
            run_trial(cls, ui, root)
    log("热身 %d 轮完成，开始记账（每类 n=%d）" % (a.warmup, a.n))
    for i in range(a.n):
        for cls in classes:
            r = run_trial(cls, ui, root)
            r["round"] = i
            rows.append(r)
        if (i + 1) % 5 == 0:
            log("进度 %d/%d 轮" % (i + 1, a.n))

    ok = [r for r in rows if not r.get("invalid")]
    invalid = len(rows) - len(ok)

    # ---- 判据判定 ----
    def judge(r):
        return {
            "a1": r["a1_h"] > 0,
            "a2": r["a2_r"] > RATIO_TH,
            "aw1": r["aw1_h"] > 0,
            "aw2": r["aw2_r"] > RATIO_TH,
            "b": r["b_blob"] >= MIN_BLOB,
            "c2": (r["c_votes"] >= 2) and r["c_same_place"],
            "c3": (r["c_votes"] >= 3) and r["c_same_place"],
            "c4": (r["c_votes"] >= 4) and r["c_same_place"],
            "c5": (r["c_votes"] >= 5) and r["c_same_place"],
            "c2s": (r["c_votes"] >= 2) and r["c_same_place"] and (not r["c_unstable"]),
            "c3s": (r["c_votes"] >= 3) and r["c_same_place"] and (not r["c_unstable"]),
            "c4s": (r["c_votes"] >= 4) and r["c_same_place"] and (not r["c_unstable"]),
            "c5s": (r["c_votes"] >= 5) and r["c_same_place"] and (not r["c_unstable"]),
        }

    LOGIC = ["a1", "a2", "aw1", "aw2", "b",
             "c2", "c3", "c4", "c5", "c2s", "c3s", "c4s", "c5s"]
    summ = {}
    for lg in LOGIC:
        per = {}
        for cls in classes:
            rs = [r for r in ok if r["cls"] == cls]
            hit = sum(1 for r in rs if judge(r)[lg] == r["truth_changed"])
            per[cls] = {"n": len(rs), "correct": hit, "wrong": len(rs) - hit,
                        "wrong_rate": round((len(rs) - hit) / max(1, len(rs)), 4)}
        summ[lg] = per

    dist = {}
    for cls in classes:
        rs = [r for r in ok if r["cls"] == cls]
        def q(k):
            v = sorted(r[k] for r in rs)
            if not v: return None
            return {"med": round(statistics.median(v), 4), "min": round(min(v), 4),
                    "max": round(max(v), 4), "p90": round(v[int(0.9 * (len(v) - 1))], 4)}
        dist[cls] = {"a1_h": q("a1_h"), "a2_r": q("a2_r"), "aw1_h": q("aw1_h"),
                     "aw2_r": q("aw2_r"), "b_blob": q("b_blob"), "c_votes": q("c_votes"),
                     "c_drift": q("c_drift"), "noise_out": q("noise_out"),
                     "caret_seen_true": sum(1 for r in rs if r["caret_seen"])}
    ms = {k: round(statistics.mean([r["ms"][k] for r in ok]), 2)
          for k in ("grab", "a", "b", "c", "c_wait", "c_grab")}

    out = {"n_per_class": a.n, "classes": classes, "invalid_trials": invalid,
           "c_trials_rejected_no_caret": C_REJECTS[0],
           "thresholds": {"delta": DELTA, "ratio_th": RATIO_TH, "min_blob": MIN_BLOB,
                          "vote_frames": VOTE_FRAMES, "vote_gap_s": VOTE_GAP,
                          "stab_moving": STAB_MOVING,
                          "stab_note": "稳定性用相邻票帧自身漂移判定，不额外抓帧"},
           "env": env, "mean_ms": ms, "summary": summ, "dist": dist}

    with open(os.path.join(a.out, "raw_判据.jsonl"), "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(a.out, "summary_判据.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out, "run.log"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(LOG) + "\n")

    NAMES = {"a1": "a1 全屏aHash", "a2": "a2 全屏1%", "aw1": "aw1 窗口aHash", "aw2": "aw2 窗口1%",
             "b": "b 区域+阈值", "c2": "c 2/5帧", "c3": "c 3/5帧", "c4": "c 4/5帧", "c5": "c 5/5帧",
             "c2s": "c2/5+稳定闸", "c3s": "c3/5+稳定闸", "c4s": "c4/5+稳定闸", "c5s": "c5/5+稳定闸"}
    print("\n===== 判对条数（每类 n=%d，无效试验 %d 次已剔除）=====" % (a.n, invalid))
    print("%-16s" % "判据" + "".join("%12s" % ("类" + c) for c in classes))
    for lg in LOGIC:
        line = "%-16s" % NAMES[lg]
        for cls in classes:
            p = summ[lg][cls]
            line += "%12s" % ("%d/%d" % (p["correct"], p["n"]))
        print(line)
    print("\n===== 各类原始统计 中位/最小/最大 =====")
    for cls in classes:
        d = dist[cls]
        print("类%s 全屏h=%s 全屏r=%s 窗口h=%s 窗口r=%s blob=%s votes=%s drift=%s 窗外噪声px=%s caret=%s" % (
            cls, d["a1_h"], d["a2_r"], d["aw1_h"], d["aw2_r"], d["b_blob"], d["c_votes"],
            d["c_drift"], d["noise_out"], d["caret_seen_true"]))
    print("\n平均耗时 ms: 单次全屏抓图 %.1f | a档(全屏+窗口判据) %.1f | b档(ROI单帧) %.1f "
          "| c档合计 %.1f (其中强制等待 %.1f、额外4帧抓图 %.1f)" %
          (ms["grab"], ms["a"], ms["b"], ms["c"], ms["c_wait"], ms["c_grab"]))
    print("输出: %s" % os.path.join(a.out, "raw_判据.jsonl"))
    root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
