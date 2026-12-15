# -*- coding: utf-8 -*-
"""脊髓操作可视化 · 边框载体（节点 51049e1d）。

形态：**状态长在目标窗口自己的边框上**。本进程在目标窗口**看得见的那块矩形**上
盖一层透明、点击穿透、不激活的置顶窗，用逐像素 alpha（UpdateLayeredWindow）
在矩形**内侧 2px** 画三态（不是外侧：最大化窗的外侧没有像素，画了也看不见；这也
是 Fluent 焦点环的画法）：

  ① 定位中  整圈 1px 底光 accent@0.34 + 一道流光（弧长 = 周长 21%，2.1s 一圈）
  ② 已点中  整框亮一次（1.5→1，0.5s）转 ok 1px + 落点三圈脉冲（0.35→3.1，1.05s，
            错开 0.16s）+ 中心 5px 白点
  ③ 没点上  整框 err 1px + 红晕，红闪**只一次**；落点 30px 红叉 + 6px 白点标原点；
            框外下方胶囊写原因（形如 `no_effect · 重试 1/3`）

数据源：`运行\\事件流.jsonl`（只读）。按 `trace` 配对 start / end。
**`at` / `gate` / `progress` 一律「有才画」**：没有就什么都不画，不拿窗口中心凑坐标，
不塞默认值（见 2026-12-12 lead 的硬事实：现网 697 行里 at 全 null）。

底层能力沿用 `hud_cursor.py` 的口径（DPI 感知、WS_EX_TRANSPARENT/NOACTIVATE/TOOLWINDOW、
topmost 补位、日志），但绘制换成 GDI+ 逐像素 alpha —— 因为 0.34 透明度的底光用
tk 的 `-transparentcolor` 只能抠成二值，做不出来。

用法（2026-12-13 起：**无参数 = 常驻画框进程本体**，单进程；带参数 = 原来的单帧/调试）：
    python hud_frame.py                       # 常驻画框（单进程，靠计划任务 GagaHud 保活）
    python hud_frame.py --worker              # 同上（历史写法，向后兼容；两把同一把互斥）
    python hud_frame.py --hold 3              # 保持 3s（录片用）
    python hud_frame.py --dry                 # 只解析最新一条事件 + 找目标窗，不开窗
    python hud_frame.py --selftest            # 打模型 JSON，不开窗
    python hud_frame.py --demo scan|ok|err    # 造真窗口 + 假事件，截图到 交付\\
    python hud_frame.py --变异 color|hold     # 变异档（给 测试_hud.py 验红用）

红线：不抢焦点、不吃点击、不进任务栏；不动键鼠；只读事件流，不写它。
"""
import ctypes
import ctypes.wintypes as WT
import collections
import hashlib
import json
import math
import os
import queue
import struct
import sys
import threading
import time
import unicodedata
import zlib

# ── 路径 ────────────────────────────────────────────────────────────────────
HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
# 2026-12-13（fix-2 / review-2 m7）：认 SPINE_EV_PATH（与 工具\界面反射\事件流.py
# 的 EV_PATH() 同名同义），缺省仍是生产账本。脊髓统 _spawn_hud 起子进程时不传
# --events、靠继承环境变量隔离账本；HUD 不认这个变量的话，测试账本会漏读生产流。
EVENTS = os.environ.get("SPINE_EV_PATH") or os.path.join(WS, "运行", "事件流.jsonl")
RUNHUD = os.path.join(WS, "运行", "hud")
LOG_PATH = os.environ.get("HUD_LOG") or os.path.join(RUNHUD, "hud_frame.log")
DELIVERY = os.path.join(WS, "交付")

# ── 探针（2026-12-13，t2 延迟测量；默认关）──────────────────────────────────
# 只有 HUD_PROBE=1 才动：管道读回的字节带上到达时刻（perf_counter，Windows 上是 QPC，
# 跨进程同一时间基准），首帧 UpdateLayeredWindow 返回后写一行读数到 HUD_PROBE_PATH
# （缺省 运行\hud延迟.jsonl）。生产形态（不设 HUD_PROBE）不写文件、不留额外字段。
PROBE_ON = (os.environ.get("HUD_PROBE", "").strip().lower()
            not in ("", "0", "off", "no", "false"))
PROBE_PATH = os.environ.get("HUD_PROBE_PATH") or os.path.join(WS, "运行", "hud延迟.jsonl")
_PROBE_LOCK = threading.Lock()
_PROBE_T = {}            # 本轮 tick 的分段时刻（模块级，emit 里按 trace 取）

# ── 遮挡判定（2026-12-13，t5；默认开，HUD_COVER=0 关）──────────────────────────
# t3 实测：explorer[347,150,1333,893] 完全盖住记事本后框照画（frame_count_covered=1）
# —— 原来只判 IsIconic()。判据只沿 z 序往上走（GetWindow(GW_HWNDPREV)），**不枚举
# 全窗**；自己进程的窗（HUD 那几层置顶）按 pid 排除。部分覆盖一律不动。
COVER_ON = (os.environ.get("HUD_COVER", "1").strip().lower()
            not in ("0", "off", "no", "false"))
COVER_STAT = os.environ.get("HUD_COVER_STAT", "").strip()   # 给了就逐帧记耗时(ms)
COVER_RESID = 0.004      # 残留 ≤ 目标面积 0.4% 仍算盖满（DWM/GetWindowRect 取整余量）
GW_HWNDPREV = 3          # GetWindow 的 z 序「上面一个」
DWMWA_CLOAKED = 14
_COVER_LOCK = threading.Lock()


def _cover_note(ms, cov, n, title=""):
    """逐帧耗时落盘（COVER_STAT 给了才动；测 span 不含这次写盘）。"""
    try:
        d = os.path.dirname(COVER_STAT)
        if d:
            os.makedirs(d, exist_ok=True)
        with _COVER_LOCK:
            with open(COVER_STAT, "a", encoding="utf-8") as f:
                f.write("%.4f %d %d %s\n" % (ms, 1 if cov else 0, n, str(title or "")[:40]))
    except Exception:
        pass


def _probe_emit(rec, t_paint, fr=None, st=None):
    """rec = {trace,n,src,t_send,t_recv,t_drain}；补 t_paint 与各段差值后落盘。

    fr 给了就把引擎自己的建窗时刻 fr.t_spawn 也切出来：
    队列等待(recv→drain) / 建窗(t_spawn→drain 后到 t_spawn) / 绘制(spawn→paint)。
    """
    rec = dict(rec)
    rec["t_paint"] = t_paint
    rec["send_recv_ms"] = round((rec["t_recv"] - rec["t_send"]) * 1000.0, 4)
    rec["recv_drain_ms"] = round((rec["t_drain"] - rec["t_recv"]) * 1000.0, 4)
    t_sp = getattr(fr, "t_spawn", None) if fr is not None else None
    if t_sp is not None:
        # fr.t_spawn 是引擎 tick 的 now（time.time() 口径），不能和 perf_counter 相减
        rec["t_spawn"] = t_sp
        rec["spawn_paint_ms"] = round((time.time() - t_sp) * 1000.0, 4)
        if st:
            # 建窗+几何 = tick→draw 入口；首帧绘制(GDI+ 全部笔划 + ULW) = draw 入口→ULW 返回
            rec["attach_ms"] = round((st["draw_in"] - t_sp) * 1000.0, 4)
            rec["paint_gdi_ms"] = round((st["ulw_done"] - st["draw_in"]) * 1000.0, 4)
            t_r = getattr(fr, "_probe_t_rect", None)
            t_a = getattr(fr, "_probe_t_attach", None)
            if t_r is not None:
                rec["rect_lookup_ms"] = round((t_r - t_sp) * 1000.0, 4)
            if t_r is not None and t_a is not None:
                rec["attach_only_ms"] = round((t_a - t_r) * 1000.0, 4)
            t_pd = _PROBE_T.get("poll_done")
            t_lp = _PROBE_T.get("loop_in")
            t_st = getattr(fr, "_probe_t_step", None)
            if t_sp is not None and t_pd is not None:
                rec["poll_ms"] = round((t_pd - t_sp) * 1000.0, 4)
            if t_pd is not None and t_lp is not None:
                rec["badge_ms"] = round((t_lp - t_pd) * 1000.0, 4)
            if t_lp is not None and t_st is not None:
                rec["refresh_ms"] = round((t_st - t_lp) * 1000.0, 4)
            if t_st is not None:
                rec["step_to_draw_ms"] = round((st["draw_in"] - t_st) * 1000.0, 4)
    rec["drain_paint_ms"] = round((t_paint - rec["t_drain"]) * 1000.0, 4)
    rec["recv_paint_ms"] = round((t_paint - rec["t_recv"]) * 1000.0, 4)
    rec["send_paint_ms"] = round((t_paint - rec["t_send"]) * 1000.0, 4)
    rec["wall"] = time.strftime("%Y-%m-%d %H:%M:%S")
    rec["hud_pid"] = os.getpid()
    try:
        d = os.path.dirname(PROBE_PATH)
        if d:
            os.makedirs(d, exist_ok=True)
        with _PROBE_LOCK:
            with open(PROBE_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ── design token（spec 表里的值；新增色值＝bug）──────────────────────────────
TOKENS = {
    "surface": "#182231",
    "surface2": "#0d1421",
    "hairline": "#303f58",
    "accent": "#3cdcf0",
    "ok": "#4ad492",
    "err": "#ff5c70",
    "ink": "#e9f0fa",
    "ink3": "#62749a",
}

RADIUS = 12.0            # 圆角（参照图取 12）
INSET = 2                # 框线画在窗口矩形**内侧** 2px（外侧在最大化窗上根本不在屏上）
OUTSIDE_PAD = 18         # 只给 `--变异 inset` 用：把旧的「外侧 pad」几何原样复现，
                         # 用来证明新增的第 11 条判据真的会在改回外侧时变红。正常档恒为 0。
CAP_H = 26.0             # 胶囊高
CAP_GAP = 8.0            # 框底到胶囊
CAP_BOTTOM = 10.0        # 胶囊到窗口底
CAP_OUT_STRIP = CAP_GAP + CAP_H + CAP_BOTTOM   # 框外挂胶囊需要的窗内高度（44）
CAP_OUT_MIN = 40.0       # 用户口径：窗口底距屏幕底 < 40px 就把胶囊挪到窗内侧
DEADBAND_PX = 4          # 目标框四边抖动小于它就不动画布（2026-12-14 她「闪来闪去」）
# 胶囊（框下那条「失败 · click · 用时 Nms …」文字条）开关。默认**关**。
# 2026-12-14 17:05 她原话「不要右下角那个黄色的，上面叠着红色的，恶心死了」——
# 她要的可见物只有一个框，文字条在框大到贴屏底时会被甩到屏幕右下角，看着就是脏。
# 要看文字显式 HUD_CAPSULE=1。
CAP_ON = os.environ.get("HUD_CAPSULE", "0") == "1"
# 2026-12-13（节点 9df89198，fix-7 C1）：胶囊**宽度上限 = 可绘制面宽**。
# 原来 cw = left + text_w + right 没有上限，窄窗上胶囊直接长出画布、右侧字段
# （目标/用时/落点/闸门）整段落在 DIB 外 = 画了看不见，等于判据 4 的四要素消失。
# 现在按「单行 0 级内边距 → 单行 1 级内边距 → 两行 → 两行+目标名中段省略 →
# 按行堆（动词 / 目标名 / 三态字 · 用时）并记 degraded」梯度降级：
# 每一档都保证动词 / 目标名 / 三态字 / 用时 四要素各有笔画（动词/目标名放不下就前缀 +「…」）。
# 2026-12-13（fix-10）：「用时」不参与逐字截断——「29ms」是原子，先丢标签「用时」再整行
# 换行，任何档位都不许出现「用时 29…」或「数字有、单位没了」。
# 内边距两级（不新造数值口径）：0 级 = 现状 11(圆点左)+6(圆点宽)+7(文字留白)、右 16；
# 1 级 = 圆点不动，只收文字的左右留白到 2px（19 / 8）。
CAP_PAD_L0 = 24.0        # 11 + 6 + 7，现状
CAP_PAD_R0 = 16.0        # 现状
CAP_PAD_L1 = 19.0        # 11 + 6 + 2
CAP_PAD_R1 = 8.0
# 2026-12-13（节点 9df89198，fix-11 C1）：胶囊挪到窗内侧时右移的 6px。
# 原来它是 _avail_w / capsule_layout 里两处裸写的 6.0；fix-11 要用它算「最小画布宽度」
# 的窗内侧开销，抽成常量（值不变，行为不变）。
CAP_INSIDE_DX = 6.0
CAP_ROW_LH = 1.35        # 行高 = 字号 × 1.35（与 _capsule 里 (ch - px*1.35)/2 同一口径）
# 2026-12-13（节点 9df89198，fix-8 D1）：单行优先 + 滞回。
# 上一版「avail < 单行全文宽」就换两行，本机面宽 686px 也会触发，密集动作时胶囊高
# 26 ↔ 50.3px 上下跳。现在：
#   ① 单行优先，目标名放不下先中段省略（首尾各 ≥4 个显示宽度单位 + 「…」），
#      动词 / 三态字 / 用时 ms 三项永不省略；
#   ② 只有连「动词 + 1 字目标 + 三态字 + 用时」都放不下才换两行，阈值由 _need_one_min()
#      的实测字形宽度算出（不写死像素）；
#   ③ 滞回：进入两行阈值 = need1，退回单行阈值 = need1 × (1 + CAP_MODE_HYST)，
#      差 8%；同一 renderer（同一 trace）内模式有粘性，不会单帧抖动来回切。
CAP_MODE_HYST = 0.08     # 两行 → 单行的退回阈值得比进入阈值宽 8% 才回

FLOW_FRAC = 0.21         # 流光弧长 = 周长 21%
FLOW_PERIOD = 2.1        # 一圈 2.1s
OK_FLASH = 0.5           # 亮一次 0.5s，1.5→1
PULSE_PERIOD = 1.05      # 落点脉冲 1.05s
PULSE_STAGGER = 0.16     # 三圈错开 0.16s
PULSE_SCALE0, PULSE_SCALE1 = 0.35, 3.1
ERR_FLASH = 0.5          # 红闪一次（0.5s 内收住，之后是稳定红光，不循环）
HOLD_SILENCE = float(os.environ.get("HUD_HOLD_SILENCE", "5.0"))
# 屏幕上同时最多留几个动作框。2026-12-14 17:01 她原话「为啥右下角会弹好几层，恶心死了」——
# 每条命令是不同 trace、各建一个框，HOLD_SILENCE=5.0 内都不撤，连发几条就叠成一片。
# 超上限淘汰最早建的那个（常驻框不算，它有自己的生命周期）。
ACTIVE_MAX = int(os.environ.get("HUD_ACTIVE_MAX", "1"))
# 常驻框（2026-12-13 20:18 她原话「要常驻使用期间反馈，不要一闪一闪的」）：
# 框跟着前台窗一直在，动作只负责点亮它。默认**关**（她要的是动作驱动框，不是空闲也画框），
# HUD_PERSIST=1 才开。2026-12-14 审查修：这里原来定义过两次 PERSIST_ON —— 第一份
# 「默认开」写完立刻被第二份「默认关」覆盖，是死代码，还把「默认开」的口径留在注释里误导人。
# 现在只留实际生效的这一份；开关语义与修前逐位一致（只认字面 "1"）。
PERSIST_TRACE = "__persist__"
# 常驻框开关：默认**关**。2026-12-14 16:59 她原话「怎么右下角叠了一层又一层，搞什么呢，
# 好早之前不是做的挺好的吗」—— 之前认可的行为是「脊髓动作时才有框，动作完就消失」，
# 不是空闲也在屏上留一个大框（那个还会跟着前台候选窗跳，看着就是一层叠一层）。
# 要常驻就显式 HUD_PERSIST=1。
PERSIST_ON = os.environ.get("HUD_PERSIST", "0") == "1"
# 目标去抖：前台句柄要在同一个窗上连续稳这么久，才把框搬过去。
# 起因 2026-12-14 00:04：DSH 是 Electron 多窗，前台 hwnd 在主窗/工具窗/0×0 隐藏窗
# 之间每秒跳好几次，见一个搬一个 = 框闪来闪去（hud_frame.log 里 3 处来回 move 实证）。
PERSIST_SETTLE_S = float(os.environ.get("HUD_PERSIST_SETTLE_MS", "450")) / 1000.0
PERSIST_MIN_W = int(os.environ.get("HUD_PERSIST_MIN_W", "120"))
PERSIST_MIN_H = int(os.environ.get("HUD_PERSIST_MIN_H", "80"))
# t13：没有 target_hwnd 的 start 一律不画框（记 target_unknown）。置 1 则回退到前台窗。
TARGET_FG_FALLBACK = (os.environ.get("HUD_TARGET_FG_FALLBACK", "0").strip().lower()
                      not in ("0", "off", "no", "false"))
EV_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
HOLD_DEFAULT = 1.2       # 完整帧保持
FADE = 0.35              # 淡出

# ── 2026-12-12（节点 9df89198，面 1）：退场与资源的硬约束 ──────────────────────
# end 之后必须归零：hold + FADE 就是默认最晚撤窗时刻（1.55s < 判据 1 的 2s）。
# 注意（review-1 M5）：EXIT_MAX 只是把这条上界写下来给人看的文档常量，退场代码路径
# 不引用它 —— 真正的 2s 保证在 FrameRenderer.expired()（:1310-1324），由 t04
# （测试_hud.py:456 `total <= 2.0`）锁住。改这里不会改退场时刻。
EXIT_MAX = HOLD_DEFAULT + FADE
# start 之后一直没等到 end 的框怎么撤：**不按「静默多久」，按写入方进程死活**。
# 2026-12-12（review-3 C3）：原来这里是 SCAN_MAX = 4.9（本 trace 静默超过 4.9s 就撤）。
# 那条判据方向错了 —— 生产流今天 6765 行、3349 条成对 trace 里就有 **23 条时长 >4.9s**
# （>10s 19 条，最长 54.04s）。它们的形态与「start 之后本 trace 再无新行」完全一样：
# 框在动作还在跑时被撤，end 到达时 trace 已不在 frames，只写 orphan_end 不建帧 ——
# 这条动作的胶囊整条丢掉。而 40s/次的 find 是常态（report.md:196），不是病态。
# 用「静默多久」判死活必然误伤：正常动作可以跑几十秒，唯一能区分「还在跑」和
# 「写的人已经没了」的信号是**写入方进程**——事件流每一行都带 pid（生产流实测
# 400/400 行有），trace 的 start 行 pid 就是它的写入方。
#   · pid 已退出 → 立刻撤，why=writer_dead（量级同 BROKEN_WITHDRAW；判据 3 的
#     「kill 脊髓 5s 内撤」由这条路承保）；
#   · pid 还活着 → 不撤，留到 end（Tracer 的 20s reap 只清 pending 记账，不动框）；
#   · 查不到 / 无权限 / 事件没带 pid → 按「活着」处理，宁可多等。
# 于是静默时长不再是判据，只剩一个纯兜底：进程活着却永远等不到 end 的病态情况。
SCAN_HARD_MAX = 300.0
# pid 死活探测的频率上限（tick 30~60 轮/秒，不必每轮都开句柄）
SCAN_PID_POLL = 0.25
# 事件流坏掉（文件被换名/读不动/被截断重写）：框不是在等 end，是在等一个
# 永远不会来的流 —— 0.6s 内全撤，不等写入方死活。
BROKEN_WITHDRAW = 0.6
# 胶囊里失败原因的显示上限：超了截断加省略号（全文仍在事件流里，框上只放能读的）
WHY_MAX = 40
# 闸门字段的「没有结论」取值：这些不往胶囊上写（intention.md:5 点名「闸门 n/a」这种
# 字段对她没有信息量）。事件流里的原值不动，只是不上框。
GATE_NOISE = ("", "n/a", "na", "none", "-")
# GDI+ 笔/刷缓存上限：原来按 (argb, width) 无界缓存，alpha 随淡出/flash 连续变化
# ⇒ 每帧新增若干永不释放的 GDI+ 对象（RSS 涨的源头）。到顶就按先入先出删旧的。
PEN_CAP = 192
BRUSH_CAP = 96

# ── 2026-12-13（节点 90857426）：常驻形态 / 单实例 / 让开 ─────────────────────
# 常驻形态是**单进程**：无参数启动就是画框进程本体（不再有 supervisor 父进程），
# 保活交给计划任务 GagaHud（eye-test\ensure_hud.ps1，未注册），重拉上限也搬在那边。
# 单实例：一把**按账本分域**的命名互斥 —— 同一本账（同一个 events 文件）只许一个
# 画框进程；不同账本互不干扰。谁重复启动谁自己退（exit 0），不建窗、不弹窗
# （红线：闪一下黑框也算事故）。`--worker` 是历史写法，和「无参数」抢同一个域。
#
# 2026-12-13 fix-2 / review-2 C1：原来是一把全局 `Local\GagaHudFrame.Worker`，
# 连 `--events <测试账本>` 的跑法一起挡 —— 常驻活着时测试起的子 HUD 0.3s 内
# exit 0，`测试_hud.py` 的 t07（:595）与端到端延迟（:1402）在交付态下必红。
# 现在域名 = 前缀 + sha1(归一化后 events 绝对路径)[:12]，见 worker_mutex_name()。
MUTEX_WORKER = r"Local\GagaHudFrame.Worker"
ERROR_ALREADY_EXISTS = 183


def _norm_ev_path(path):
    """事件流路径归一化：abspath → 反斜杠统一 → 小写。

    归一化是为了「同一本账不管怎么写都落到同一个域」：
    `D:\\嘎嘎大鱼\\运行\\事件流.jsonl` 与 `d:/嘎嘎大鱼/eye-test/../运行/事件流.jsonl`
    必须是同一把互斥，否则同账本第二份能悄悄再起一套（双份画框）。
    """
    p = "" if path is None else str(path).strip()
    if not p:
        return p
    try:
        p = os.path.abspath(os.path.expanduser(p))
    except (OSError, ValueError):
        pass
    return p.replace("/", "\\").lower()


def worker_mutex_name(events_path):
    """这本账（events 文件）对应的 Worker 互斥名。

    域 = sha1(归一化绝对路径)[:12]，接在固定前缀后：长度稳定、日志里可对账。
    同一账本 → 同名（第二份 exit 0）；不同账本 → 不同名（各画各的）。
    空路径（`--events` 给了空值 / 没给）**退回 EVENTS 的域** —— 与 main() 里
    「空值回退到 EVENTS」同一口径，不然空串会造出一把没人用的第四个域。
    """
    norm = _norm_ev_path(events_path) or _norm_ev_path(EVENTS)
    dom = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]
    return MUTEX_WORKER + ":" + dom

# ── 命名管道：事件的加速通道（文件仍是唯一真相）──────────────────────────────
# 2026-12-13（节点 373c5928）：脊髓 emit 写完文件之后，把**同一份 bytes** 再投到本
# 管道。HUD 有管道就优先它（快），收不到/断了退回 tail 文件（兜底）。两条路的行一
# 律进同一个解析函数（App._handle_raw），行结构完全相同。
# 管道名按**账本**分域：与 工具\界面反射\事件流.py 的 pipe_name() 同一算法
# （sha1(归一化绝对路径)[:12]），所以测试账本与生产账本永远不会串到同一条管道。
PIPE_PREFIX = "spine_ev_"
PIPE_OFF = ("off", "0", "no", "none", "false")


def pipe_name(events_path=None):
    """这本账（events 文件）对应的管道名；空路径退回 EVENTS 的域（同 worker_mutex_name 口径）。"""
    norm = _norm_ev_path(events_path) or _norm_ev_path(EVENTS)
    if not norm:
        return None
    return PIPE_PREFIX + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


_K32 = None


def _k32():
    """kernel32 的管道接口绑定；非 Windows / 绑定失败返回 False（= 不起管道，只走文件）。"""
    global _K32
    if _K32 is not None:
        return _K32
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateNamedPipeW.restype = ctypes.c_void_p
        k.CreateNamedPipeW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                                       ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                       ctypes.c_uint32, ctypes.c_void_p]
        k.ConnectNamedPipe.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.ConnectNamedPipe.restype = ctypes.c_int
        k.DisconnectNamedPipe.argtypes = [ctypes.c_void_p]
        k.DisconnectNamedPipe.restype = ctypes.c_int
        k.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                               ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        k.ReadFile.restype = ctypes.c_int
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.CloseHandle.restype = ctypes.c_int
        k.CancelIoEx.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k.CancelIoEx.restype = ctypes.c_int
    except Exception:
        _K32 = False
        return _K32
    _K32 = k
    return k


class _PipeIn(threading.Thread):
    """命名管道服务端：阻塞读 → 按 \\n 切行 → on_line(raw_bytes)。

    一条管道名一个实例；对端断开就重建这条管道（线程不重建）。daemon：主进程退出即走。
    任何异常只结束本次连接，不抛、不写日志 —— 管道坏掉不许影响画框。
    """

    def __init__(self, name, on_line, on_state=None):
        threading.Thread.__init__(self, name="hud-pipe", daemon=True)
        self.pipe = name
        self.on_line = on_line
        self.on_state = on_state
        self._stop_ev = threading.Event()
        self._carry = bytearray()
        self._h = None
        self.connects = 0
        self.lines = 0

    def stop(self):
        self._stop_ev.set()
        h, self._h = self._h, None
        k = _k32()
        if h and k:
            try:
                k.CancelIoEx(h, None)   # 打断阻塞中的 ReadFile/ConnectNamedPipe，别让退出等它
            except Exception:
                pass
            try:
                k.CloseHandle(h)
            except Exception:
                pass

    # ---- 内部
    def _open(self):
        if not self.pipe:
            return None             # 没管道名就别拼路径（_PipeIn(None) 不许抛 AttributeError）
        k = _k32()
        if not k:
            return None
        full = (self.pipe if self.pipe.lower().startswith("\\\\.\\pipe\\")
                else "\\\\.\\pipe\\" + self.pipe)
        try:
            h = k.CreateNamedPipeW(
                full,
                0x00000001,          # PIPE_ACCESS_INBOUND
                0x00000000,          # PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT
                0xFF,                # PIPE_UNLIMITED_INSTANCES
                1 << 20, 1 << 20,    # 出入缓冲各 1MB
                0, None)
        except Exception:
            return None
        if not h or h == ctypes.c_void_p(-1).value:
            return None
        return h

    def _feed(self, chunk, t_arrive=None):
        self._carry += chunk
        if len(self._carry) > (8 << 20):     # 防病态对端把内存吃光
            self._carry = bytearray()
        start = 0
        while True:
            i = self._carry.find(b"\n", start)
            if i < 0:
                break
            raw = bytes(self._carry[start:i])
            start = i + 1
            self.lines += 1
            try:
                self.on_line(raw, t_arrive)
            except Exception:
                pass
        if start:
            del self._carry[:start]

    def _session(self, h, buf, n):
        k = _k32()
        if not k.ConnectNamedPipe(h, None):
            # ERROR_PIPE_CONNECTED(535)：客户端在我们 Connect 之前就连上了，照样算连上
            if ctypes.get_last_error() != 535:
                return
        self.connects += 1
        if self.on_state:
            try:
                self.on_state("up")
            except Exception:
                pass
        while not self._stop_ev.is_set():
            n.value = 0
            if not k.ReadFile(h, buf, ctypes.sizeof(buf), ctypes.byref(n), None) or n.value == 0:
                break
            # 探针：这一块字节从 ReadFile 返回的瞬间（同一次读里的多行共享它）
            self._feed(bytes(buf.raw[:n.value]), time.perf_counter())
        if self.on_state:
            try:
                self.on_state("down")
            except Exception:
                pass

    def run(self):
        if not self.pipe:
            return                  # 没给管道名（--pipe off / 推导不出）：静默收工，不建连接也不打日志
        if not _k32():
            return
        buf = ctypes.create_string_buffer(65536)
        n = ctypes.c_uint32(0)
        while not self._stop_ev.is_set():
            h = self._open()
            if not h:
                self._stop_ev.wait(0.2)
                continue
            self._h = h
            try:
                if not self._stop_ev.is_set():
                    self._session(h, buf, n)
            except Exception:
                pass
            finally:
                cur, self._h = self._h, None   # stop() 已经关过就是 None，别二次 CloseHandle
                try:
                    k = _k32()
                    if k and cur:
                        k.DisconnectNamedPipe(cur)
                        k.CloseHandle(cur)
                except Exception:
                    pass
                self._carry = bytearray()


# 让开（spec 判据 4 + AGENTS 红线 6）：
#   她动键鼠 → YIELD_IDLE_MS 内所有框必须不可见（判据 4 原文「1 秒内隐藏」）；
#   停手满 RESUME_IDLE_MS 才允许重新看屏（红线 6 原文「她停手满 4 秒」）。
# 4 秒是「连续空闲」：中途任何输入都会让 GetLastInputInfo 归零，等于重新等 4 秒。
# 空闲读数直接问系统（GetLastInputInfo），不读 eye-test\idle.json —— 那是
# input_watch.py 的产物，它没在跑或落后时，「她动键鼠就让开」就会晚几十秒。
YIELD_IDLE_MS = 1000
RESUME_IDLE_MS = 4000
YIELD_POLL_S = 0.1        # 主循环每 ~100ms 看一次空闲（不必每帧 33ms 都系统调用）
# ── 事件唤醒（2026-12-13，节点 t2）──────────────────────────────────────────
# 管道线程收到一行就 set，run() 的 wait(dt) 立刻返回 → 这一轮就读进 queue、建帧、
# 画首帧；没有事件时仍按 period（30fps≈33ms）兜底走，动画/淡出/断流判定不受影响。
# WAKE_MIN：连续灌行时给两次 tick 之间留个下限，别把帧率顶到几百（当前这一帧已经
# 画完了，只推迟下一帧）。HUD_WAKE=0 关掉唤醒 = 退回纯轮询，用来做同码对照。
WAKE_MIN = 0.008
WAKE_ON = (os.environ.get("HUD_WAKE", "1").strip().lower()
           not in ("0", "off", "no", "false"))

# 变异档：让测试必须能变红的三处。默认空＝正常实现。
#   color / hold —— spec 验收 9 要的两处；
#   inset        —— 2026-12-12 新增：把几何改回「窗口外侧 pad」，第 11 条判据必须变红。
MUTATION = os.environ.get("HUD_FRAME_MUTATION", "")


def slow_tick_s():
    """变异 slowpoll/sp：每轮 tick 先睡 0.5s（等价 fps=2，调度被拖慢）。"""
    return 0.5 if MUTATION in ("slowpoll", "sp") else 0.0


def slow_poll_s():
    """变异 pollslow/ps：poll() 内部被拖慢 0.2s（调度不变，只这一段慢）。"""
    return 0.2 if MUTATION in ("pollslow", "ps") else 0.0

# ── DPI / user32 ────────────────────────────────────────────────────────────
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)


def _dpi_aware():
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per_monitor_v2"
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        return "per_monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "unaware"


DPI_MODE = _dpi_aware()
try:
    _SYSDPI = int(user32.GetDpiForSystem() or 96) or 96
except Exception:
    _SYSDPI = 96

SCALE = _SYSDPI / 96.0


def log(line):
    """只写 运行\\hud\\hud_frame.log（不碰事件流、不碰别的目录）。"""
    try:
        os.makedirs(RUNHUD, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), line))
    except Exception:
        pass


# ── 常驻形态的两个底层动作：空闲读数 / 命名互斥（2026-12-13，节点 90857426）──
kernel32.GetTickCount64.restype = ctypes.c_ulonglong
kernel32.GetTickCount64.argtypes = ()

# 「拿到的互斥句柄」留到进程结束：提前 CloseHandle 就等于放锁，后来者立刻又能起一套。
_MUTEXES = []


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


IDLE_ANOMALY_MS = 86400000      # 24h：超过就当这次读数坏了（坏读数也不再让开，见下）

# 上一次 idle_anomaly 落盘的时刻（限频用，主循环 10Hz，不能每帧写一行）
_IDLE_ANOM = {"at": 0.0, "n": 0}


def _idle_anomaly(diff, tick64, dwTime):
    """读数异常不许静默：至少每 60s 落一行，带累计次数，事后能数出坏多久。"""
    _IDLE_ANOM["n"] += 1
    now = time.time()
    if now - _IDLE_ANOM["at"] < 60.0:
        return
    _IDLE_ANOM["at"] = now
    log("idle_anomaly diff_ms=%d tick64=%d dwTime=%d n=%d -> treat as idle (keep drawing)"
        % (diff, tick64, dwTime, _IDLE_ANOM["n"]))


def idle_ms(tick64=None, dwTime=None):
    """本机空闲毫秒 = 距最后一次键鼠事件多久（GetLastInputInfo，全机口径）。

    返回 None 只有一种情况：GetLastInputInfo 自己调用失败。读数异常（dwTime==0 或
    差值 > 24h）**不再返回 None，而是返回「够大的空闲值」＝按「不在动」处理**，
    调用方照常画框，坏读数只写限频 idle_anomaly 日志。

    2026-12-13（节点 90857426 / C2）：GetLastInputInfo 的 dwTime 只有 32 位，
    GetTickCount64 是 64 位 —— 直接相减从开机满 49.7 天起就差出 2^32 的整数倍，
    空闲值恒 ≫ 4000ms，让开逻辑静默失效（她动键鼠框也不撤）。必须同圈相减。
    tick64/dwTime 可注入，供自证脚本喂边界值。

    2026-12-13（fix-2 / review-2 m1）**口径翻转**：异常读数原来按「她在用」处理
    （return None → 调用方 ms=0 → 让开），而收回让开要 idle ≥ RESUME_IDLE_MS(4s)；
    异常读数恒给不出 4s，于是机器跑过 24h 无输入之后 HUD 永远释放不了，
    脊髓自己的动作一条框都画不出来 —— 功能静默消失。
    反过来想：框是点击穿透、不抢焦点、只持续 1.55s 的纯视觉覆盖，最坏也只是
    在坏读数期间多画几帧；而「读数一坏就永不画框」等于这个功能没了。所以异常
    一律当「不在动」，照常画框。
    """
    if dwTime is None:
        li = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        if not user32.GetLastInputInfo(ctypes.byref(li)):
            return None
        dwTime = int(li.dwTime)
    if tick64 is None:
        tick64 = int(kernel32.GetTickCount64())
    tick64 = int(tick64)
    dwTime = int(dwTime)
    diff = ((tick64 & 0xFFFFFFFF) - dwTime) & 0xFFFFFFFF
    if diff == 0 and dwTime == 0:
        # 差值 0 又赶上「输入时刻 0」：GetLastInputInfo 没真填过 / 开机瞬间的样子。
        # 按「不在动」处理（照常画框），只留日志 —— 理由见上面 docstring 的翻转说明。
        _idle_anomaly(diff, tick64, dwTime)
        return IDLE_ANOMALY_MS
    if diff > IDLE_ANOMALY_MS:
        # 同上：读数坏了＝不在动，不让它把 HUD 永久钉在「让开」里。
        _idle_anomaly(diff, tick64, dwTime)
        return IDLE_ANOMALY_MS
    return diff


# ── 全局输入归属（2026-12-13，节点 t8）──────────────────────────────────────
# 「她本人在动」和「别的会话 SendInput 在动」是两件事，而 GetLastInputInfo 只看得见
# 「有人动过」—— 于是别的会话一发动作，HUD 就撤框，屏幕上什么都没有。
# 唯一的事实来源：工具\界面反射\输入归属.py 的低级钩子写进 运行\user_input.json，
# HUD 与脊髓闸门共读这一份。注入不参与让位；读不到/过期/钩子没装上一律当「未知」，
# 未知 = 照画（框是点击穿透的纯视觉覆盖，最坏也只是多画几帧）。
UIFILE = os.path.join(WS, "运行", "user_input.json")
UIFILE_ENV = "HUD_YIELD_FILE"          # 只给自证脚本换路径用，默认就是上面那个
_UI_CACHE = {"mtime": None, "why": "missing", "d": None}


def input_owner(path=None, fresh_s=1.5):
    """读全局输入归属文件 → (dict|None, why)，why ∈ ok / missing / unreadable / stale。

    · 原子写（临时文件 + os.replace）保证这里读到的总是完整 JSON；
    · 新鲜度：调用方给 fresh_s，落后超过它就算 stale（写进程每 200ms 一次）；
    · mtime 没变就不重新解析 —— 主循环 ~100ms 调一次，别每次都 json.loads。
    """
    p = path or os.environ.get(UIFILE_ENV) or UIFILE
    try:
        st = os.stat(p)
    except OSError:
        _UI_CACHE.update({"mtime": None, "why": "missing", "d": None})
        return None, "missing"
    if _UI_CACHE["mtime"] == st.st_mtime and _UI_CACHE["d"] is not None:
        d, why = _UI_CACHE["d"], _UI_CACHE["why"]
    else:
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = json.load(f)
            _UI_CACHE.update({"mtime": st.st_mtime, "d": d, "why": "ok"})
            why = "ok"
        except Exception:
            _UI_CACHE.update({"mtime": st.st_mtime, "d": None, "why": "unreadable"})
            return None, "unreadable"
    age_ms = max(0.0, (time.time() - st.st_mtime) * 1000.0)
    if age_ms > fresh_s * 1000.0:
        return None, "stale"
    return d, why


# ── 全局来源（2026-12-13，节点 t9）──────────────────────────────────────────
# 原来的框只认「脊髓自己 emit 的动词」：别的会话、别的工具、她本人手点，屏幕上什么都没有。
# 现在由同一个全局钩子（工具\界面反射\输入归属.py）把「操作」写成一行行事实：
#   运行\hud_global.jsonl  {ts,kind,x,y,injected,hwnd_at_point,fg_hwnd,hwnd,rect,src:"global"}
# HUD 只读这个文件（不自己装钩子、不做第二套判定），钩子回调里也没有窗口查询。
# **2026-12-14 16:45 按她要求默认关**（她原话「不要假的…这个框根本没跟随脊髓使用可视化」）：
#   全局框画的是『任何进程的操作』，包括别的会话注入的按键；脊髓动没动它都在画 —— 她看到的
#   正是「框没跟随脊髓」。要开回来：HUD_GLOBAL=1。脊髓自己的动作走事件流那条路，不受影响。
HUD_GLOBAL = (os.environ.get("HUD_GLOBAL") or "0").strip() != "0"
GLOG = os.environ.get("HUD_GLOBAL_FILE") or os.path.join(WS, "运行", "hud_global.jsonl")
GLOBAL_DEDUP_S = 0.3      # 同一窗口 300ms 内的连点合成一帧（不叠框）
GLOBAL_MAX = 2            # 同时最多 2 个全局框（防满屏乱框）
GLOBAL_FILE_STALE_S = 120.0   # 文件这么久没变 = 写它的守护进程不在了（只作读数）


def global_events(path=None, off=0):
    """增量读全局事件流 → (rows, new_off)。

    写方（输入归属.py）是纯追加，一轮 200ms 一批；所以按字节偏移读、只解析完整行。
    文件比上次偏移小（被滚动/重建）就从 0 重读 —— 这是唯一能自愈的重置判据。
    """
    p = path or GLOG
    try:
        st = os.stat(p)
    except OSError:
        return [], 0
    if st.st_size < off:
        off = 0
    if st.st_size == off:
        return [], off
    rows = []
    try:
        with open(p, "rb") as f:
            f.seek(off)
            chunk = f.read(st.st_size - off)
    except Exception:
        return [], off
    cut = chunk.rfind(b"\n")
    if cut < 0:               # 一行还没写完：下一轮再读（偏移不动）
        return [], off
    body = chunk[:cut + 1]
    for raw in body.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            o = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            continue
        if isinstance(o, dict):
            rows.append(o)
    return rows, off + len(body)


def acquire_mutex(name):
    """拿一把命名互斥；返回 (句柄, why)，why ∈ "ok" / "already" / "create_failed"。

    CreateMutexW 成功但 GetLastError()==ERROR_ALREADY_EXISTS 时，拿到的是「已有那把」
    的句柄 —— 必须自己让位，否则两套 HUD 会一起往屏上画。

    2026-12-13（fix-2 / review-2 m10）：老写法两种失败都 return None，调用点只写
    「worker already running -> exit 0」，于是 CreateMutexW 真失败（权限/句柄耗尽）
    和「同账本已有实例在跑」在现场分不清，HUD 静默不画。现在把原因带出去。
    """
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    h = kernel32.CreateMutexW(None, False, name)
    if not h:
        return None, "create_failed"
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(ctypes.c_void_p(h))
        return None, "already"
    _MUTEXES.append(h)
    return h, "ok"


# ── 写入方死活（2026-12-12，review-3 C3）────────────────────────────────────
# 撤「等不到 end 的扫描框」的唯一信号：写 start 那一行的进程还在不在。
# OpenProcess 要的 0x00100000 是 SYNCHRONIZE —— WaitForSingleObject 必须有它；
# 只给 PROCESS_QUERY_LIMITED_INFORMATION(0x1000) 的句柄去 wait 会直接 WAIT_FAILED。
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0 = 0
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
kernel32.WaitForSingleObject.restype = ctypes.c_ulong
kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
kernel32.CloseHandle.restype = ctypes.c_int
kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)


def writer_alive(pid):
    """写入方进程还活着吗：True = 活着（含「查不到 / 无权限」），False = 确定已退出。

    宁可多等也不错杀：撤错一次 = 这条动作的胶囊永远拿不回来（end 只写 orphan_end），
    多等一次最坏只是多挂一个框到 end 或 20s reap。
    """
    try:
        p = int(pid)
    except (TypeError, ValueError):
        return True                     # 事件没带 pid / 不是数字 → 按活着
    if p <= 0:
        return True
    h = kernel32.OpenProcess(SYNCHRONIZE, 0, p)
    if not h:
        return True                     # 查不到 / 无权限 → 按活着
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(h), 0) != WAIT_OBJECT_0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(h))


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT),
                ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]


DWMWA_EXTENDED_FRAME_BOUNDS = 9

# 屏 / 工作区缓存（每帧都问一次 MonitorFromWindow 没必要）
_MON_CACHE = {}


def screen_box():
    return (0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1)))


def monitor_of(hwnd):
    """返回 (屏幕矩形, 工作区矩形)。工作区＝扣掉任务栏那块，判「贴底」用它。"""
    try:
        mon = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)   # NEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(mi)
        if user32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
            a, b = mi.rcMonitor, mi.rcWork
            return ((a.left, a.top, a.right, a.bottom),
                    (b.left, b.top, b.right, b.bottom))
    except Exception:
        pass
    return (screen_box(), screen_box())


def work_area_bottom():
    """主显示器**工作区**底（扣掉任务栏）。取不到才退整屏高。

    2026-12-13（fix-7 M3）：原来 FrameRenderer 的默认 work_bottom 是
    GetSystemMetrics(1) = 整屏高（本机 1440），任务栏 72px 那块被算成可画区
    → 贴任务栏的窗口 (bottom - r[3]) 算成 0 而不是 -72，cap_inside 判成 False，
    胶囊照常挂到窗底外侧、被任务栏盖住。
    SPI_GETWORKAREA(0x0030) 是单显示器口径，挂在别的显示器上时由 monitor_of 覆盖。
    """
    try:
        r = RECT()
        if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            return int(r.bottom)
    except Exception:
        pass
    return int(user32.GetSystemMetrics(1))


def visible_rect(hwnd):
    """窗口**看得见**的那块矩形（屏幕坐标）。

    不用 GetWindowRect：最大化的 Chromium 窗本机实测 GetWindowRect=(-11,-11,2571,1379)，
    四周那 11px 是看不见的缩放边框，照着它画＝画到屏幕外（2026-12-12 实测：
    DSH 主窗就是这个数，Edge 是 (-32,153,2517,1521)，出屏 81px）。
    DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS) 给的是看得见的窗框：
    同一扇 DSH 主窗 = (0,0,2560,1368)，正好等于工作区；「设置」窗 = (510,529,2113,1291)。
    这里返回的就是它（失败才退回 GetWindowRect）。
    """
    r = RECT()
    ok = -1
    try:
        ok = dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                                          ctypes.byref(r), ctypes.sizeof(r))
    except Exception:
        ok = -1
    if ok != 0:
        if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
            return None
    box = (int(r.left), int(r.top), int(r.right), int(r.bottom))
    if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
        return None
    return box


def clamp_to(rect, lim):
    """把 rect 夹进 lim（显示器）；几乎全在外就放弃夹，别把窗做成 1px。"""
    l = max(rect[0], lim[0])
    t = max(rect[1], lim[1])
    r = min(rect[2], lim[2])
    b = min(rect[3], lim[3])
    if r - l < 16 or b - t < 16:
        return rect, False
    out = (l, t, r, b)
    return out, out != rect


# ── t5：z 序遮挡判定 ────────────────────────────────────────────────────────
def _wrect(h):
    """GetWindowRect（快，含看不见的缩放边框）；只当「值不值得细看」的粗筛。"""
    r = RECT()
    if not user32.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)):
        return None
    return (int(r.left), int(r.top), int(r.right), int(r.bottom))


def _rect_x(a, b):
    """交集；不相交返回 None。"""
    l = max(a[0], b[0])
    t = max(a[1], b[1])
    r = min(a[2], b[2])
    d = min(a[3], b[3])
    return (l, t, r, d) if (r > l and d > t) else None


def _rect_sub(pieces, s):
    """pieces（互不重叠）逐个扣掉 s；返回剩下的块。整块被扣掉就消失。"""
    out = []
    for p in pieces:
        if s[2] <= p[0] or s[0] >= p[2] or s[3] <= p[1] or s[1] >= p[3]:
            out.append(p)
            continue
        if s[1] > p[1]:
            out.append((p[0], p[1], p[2], s[1]))
        if s[3] < p[3]:
            out.append((p[0], s[3], p[2], p[3]))
        mt, mb = max(p[1], s[1]), min(p[3], s[3])
        if s[0] > p[0]:
            out.append((p[0], mt, s[0], mb))
        if s[2] < p[2]:
            out.append((s[2], mt, p[2], mb))
    return out


def _area(boxes):
    return sum((b[2] - b[0]) * (b[3] - b[1]) for b in boxes)


def _cloaked(h):
    """DWM cloaked（UWP 幽灵窗：可见但屏幕上没有像素）—— 不当成遮挡物。"""
    try:
        v = ctypes.c_int(0)
        if dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(h), DWMWA_CLOAKED,
                                        ctypes.byref(v), ctypes.sizeof(v)) == 0:
            return bool(v.value)
    except Exception:
        pass
    return False


def cover_probe(target_hwnd):
    """目标窗是否被**盖满**；返回 (covered, 看过的窗数)。

    只从目标窗往 z 序上方走（GetWindow(GW_HWNDPREV)），不枚举全窗；整块被一扇窗盖住
    就早退。两段筛：先 GetWindowRect 粗筛相交（快），真相交才问 DWM 可见框（准）。
    排除：不可见 / 最小化 / cloaked / 自己进程的窗（HUD 置顶层）。
    """
    if not target_hwnd:
        return False, 0
    t = visible_rect(target_hwnd)
    if not t:
        return False, 0
    ta = _area([t])
    if ta <= 0:
        return False, 0
    pad = 24                       # 粗筛外扩：GetWindowRect 两侧各有看不见的边框
    coarse = (t[0] - pad, t[1] - pad, t[2] + pad, t[3] + pad)
    me = os.getpid()
    pieces = [t]
    n = 0
    h = user32.GetWindow(ctypes.c_void_p(target_hwnd), GW_HWNDPREV)
    while h:
        n += 1
        if n > 96:                 # 病态 z 序：别再走，按「没盖住」处理（宁可不撤）
            break
        hh = int(h)
        nxt = user32.GetWindow(ctypes.c_void_p(hh), GW_HWNDPREV)
        if (not user32.IsWindowVisible(ctypes.c_void_p(hh))
                or user32.IsIconic(ctypes.c_void_p(hh))):
            h = nxt
            continue
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hh), ctypes.byref(pid))
        if pid.value == me:        # HUD 自己的框/状态条：置顶层，绝不算遮挡
            h = nxt
            continue
        r = _wrect(hh)
        if r is None or _rect_x(r, coarse) is None:
            h = nxt
            continue
        cv = _cloaked(hh)
        if cv:
            h = nxt
            continue
        s = _rect_x(visible_rect(hh) or r, t)
        if s is None:
            h = nxt
            continue
        if s == t:
            return True, n         # 一扇窗整块盖住：早退，这是常态
        pieces = _rect_sub(pieces, s)
        if not pieces or _area(pieces) <= ta * COVER_RESID:
            return True, n         # 几扇窗合起来盖满（或只剩取整余量）
        h = nxt
    return False, n


# ── 颜色 ────────────────────────────────────────────────────────────────────
def rgb(hexstr):
    h = hexstr.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def argb(a, hexstr):
    r, g, b = rgb(hexstr)
    a = max(0, min(255, int(round(a))))
    return (a << 24) | (r << 16) | (g << 8) | b


def argb_t(a, triplet):
    a = max(0, min(255, int(round(a))))
    r, g, b = triplet
    return (a << 24) | (r << 16) | (g << 8) | b


def work_rect():
    """可用桌面（扣掉任务栏）。状态条要贴它的右下角，才不压在任务栏上。

    2026-12-12（节点 9df89198）B：她说「只要操作就该看得见」，状态条不挡任务栏是硬条件。
    SPI_GETWORKAREA 拿不到时退回主屏尺寸再让出 40px，绝不返回空矩形。
    """
    r = RECT()
    try:
        if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
            if r.right - r.left > 0 and r.bottom - r.top > 0:
                return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    try:
        return (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1) - 40)
    except Exception:
        return screen_box()


def work_rect_for(hwnd):
    """与 GetWindowRect 同一套坐标的工作区（同进程 DPI 虚拟化口径）。

    2026-12-14 17:56：`work_rect()` 走 SPI_GETWORKAREA，拿到 2560×1368「物理」口径；
    但本进程的窗实际落在被系统按 1.5 缩放过的坐标里 —— 状态条按物理右下角算，
    实测落到 (1459,885)、240×19，右下还越出工作区被屏幕边切掉一截。
    这里换成按窗自己的显示器取 rcWork：GetWindowRect 与 rcWork 同口径，夹取才算得对。
    """
    try:
        class _MI(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT),
                        ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]
        # 句柄是 64 位指针：不显式声明 restype 会被截成 32 位，GetMonitorInfo 必失败
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetMonitorInfoW.restype = ctypes.c_bool
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        hmon = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)   # NEAREST
        if hmon:
            mi = _MI()
            mi.cbSize = ctypes.sizeof(_MI)
            if user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                r = mi.rcWork
                if r.right - r.left > 0 and r.bottom - r.top > 0:
                    return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return work_rect()


def place_clamped(win, x, y, w, h):
    """落位后按真实窗口矩形夹回工作区：整条不越边。

    只在真越界时二次落位（位置没变就不碰窗，避免闪烁）；夹了写一行日志留证。
    """
    win.place(x, y, w, h)
    try:
        l, t, r, b = win.rect()
        wr = work_rect_for(win.hwnd)
    except Exception:
        return
    dx = dy = 0
    if r > wr[2]:
        dx = wr[2] - r
    elif l < wr[0]:
        dx = wr[0] - l
    if b > wr[3]:
        dy = wr[3] - b
    elif t < wr[1]:
        dy = wr[1] - t
    if dx or dy:
        win.place(x + dx, y + dy, w, h)
        log("status_clamped dx=%d dy=%d -> (%d,%d)" % (dx, dy, x + dx, y + dy))


def start_fg_hook(q):
    """前台切换 -> 队列（事件驱动，不轮询 EnumWindows）。"""
    PROT = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint,
                              ctypes.c_void_p, ctypes.c_long, ctypes.c_long,
                              ctypes.c_uint, ctypes.c_uint)

    def _cb(hook, ev, hwnd, idobj, idchild, tid, tsec):
        try:
            q.put_nowait(("fg", int(hwnd or 0)))
        except Exception:
            pass

    cb = PROT(_cb)
    user32.SetWinEventHook.restype = ctypes.c_void_p
    v = user32.SetWinEventHook(EV_SYSTEM_FOREGROUND, EV_SYSTEM_FOREGROUND,
                               None, cb, 0, 0, WINEVENT_OUTOFCONTEXT)
    # 2026-12-14 审查修：钩子没装上就明说（调用方 App.__init__ 有 try/except 接住，
    # 常驻框退回每轮问前台，不会崩）；原来返回 NULL 也当成功，日志还写 fg_hook on。
    if not v:
        raise RuntimeError("SetWinEventHook failed err=%s" % ctypes.get_last_error())
    tid = kernel32.GetCurrentThreadId()

    def _pump():
        msg = WT.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    try:
        th = threading.Thread(target=_pump, name="fg-hook", daemon=True)
        th.start()
    except Exception:
        # 泵线程没起来：钩子已经挂上，必须当场解掉，别留一个没人收事件的钩子
        try:
            user32.UnhookWinEvent(ctypes.c_void_p(v))
        except Exception:
            pass
        raise
    log("fg_hook on pid=%d handle=%r ev=0x%04x"
        % (os.getpid(), v, EV_SYSTEM_FOREGROUND))
    return th, v, cb, tid


def stop_fg_hook(hook):
    """解前台钩子（2026-12-14 审查修）：close()/run 退出时调。

    OUTOFCONTEXT 钩子挂在安装它的线程上，必须 PostThreadMessage(WM_QUIT) 让那条
    消息泵退出，再 UnhookWinEvent；cb 引用由 App 持到解钩之后才放，防止回调被 GC。
    hook 为 None / 结构不齐 / 已解过：静默返回，可重复调用。
    """
    if not hook:
        return
    try:
        th, v, cb, tid = hook
    except (TypeError, ValueError):
        return
    try:
        if v:
            user32.UnhookWinEvent(ctypes.c_void_p(v))
    except Exception as e:
        log("fg_unhook_error %r" % e)
    try:
        if tid:
            user32.PostThreadMessageW(ctypes.c_uint(tid), 0x0012, 0, 0)  # WM_QUIT
    except Exception:
        pass
    try:
        if th is not None and th.is_alive():
            th.join(timeout=1.0)
    except Exception:
        pass


def window_title(hwnd):
    """按 hwnd 现取窗口标题；取不到（IsWindow 假 / 长度 0 / 调用炸）返回空串。

    2026-12-12（节点 9df89198）A：她的原话「只要操做就有可视化，脊髓在操作谁」——
    事件流里 target.title 经常空着，但 start 行带 target_hwnd。HUD 自己问这个 hwnd 要标题，
    不改事件流、不改写入方。
    """
    try:
        h = int(hwnd or 0)
        if not h or not user32.IsWindow(ctypes.c_void_p(h)):
            return ""
        ln = user32.GetWindowTextLengthW(ctypes.c_void_p(h))
        if ln <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(ln + 1)
        user32.GetWindowTextW(ctypes.c_void_p(h), buf, ln + 1)
        return (buf.value or "").strip()
    except Exception:
        return ""


def bright(hexstr, k):
    """亮度缩放（ok 态 1.5→1、err 态 1.28→1）。超界夹住，不新增色值。"""
    r, g, b = rgb(hexstr)
    return "#%02x%02x%02x" % (min(255, int(round(r * k))),
                              min(255, int(round(g * k))),
                              min(255, int(round(b * k))))


def ease_out(t):
    """cubic-bezier(.2,.7,.4,1)（动效 HTML 的 ping 曲线）的数值解。"""
    t = max(0.0, min(1.0, t))
    x1, y1, x2, y2 = 0.2, 0.7, 0.4, 1.0

    def bez(p, a, b):
        return 3 * (1 - p) ** 2 * p * a + 3 * (1 - p) * p * p * b + p ** 3

    lo, hi, p = 0.0, 1.0, t
    for _ in range(18):
        x = bez(p, x1, x2)
        if abs(x - t) < 1e-4:
            break
        if x < t:
            lo = p
        else:
            hi = p
        p = (lo + hi) / 2
    return bez(p, y1, y2)


# ── GDI+（逐像素 alpha）─────────────────────────────────────────────────────
class RectF(ctypes.Structure):
    _fields_ = [("X", ctypes.c_float), ("Y", ctypes.c_float),
                ("W", ctypes.c_float), ("H", ctypes.c_float)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_ushort),
                ("biBitCount", ctypes.c_ushort), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


# 显式 argtypes：x64 下 HWND/HDC 是 64 位，不声明会被 ctypes 当 int 截断
user32.CreateWindowExW.argtypes = [
    ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
user32.CreateWindowExW.restype = ctypes.c_void_p
user32.UpdateLayeredWindow.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    ctypes.c_void_p, ctypes.POINTER(POINT), ctypes.c_uint32,
    ctypes.POINTER(BLENDFUNCTION), ctypes.c_uint32]
user32.UpdateLayeredWindow.restype = ctypes.c_bool
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowPos.restype = ctypes.c_bool
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = ctypes.c_bool
user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
user32.DestroyWindow.argtypes = [ctypes.c_void_p]
user32.DestroyWindow.restype = ctypes.c_bool
user32.GetDC.argtypes = [ctypes.c_void_p]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.IsWindow.argtypes = [ctypes.c_void_p]
user32.IsWindow.restype = ctypes.c_bool
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = ctypes.c_bool
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsIconic.restype = ctypes.c_bool
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
user32.GetWindow.restype = ctypes.c_void_p
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                         ctypes.c_uint32]
gdi32.BitBlt.restype = ctypes.c_bool
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                   ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                   ctypes.c_uint32]
gdi32.CreateDIBSection.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint),
                ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint), ("pt", ctypes.c_long * 2)]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", ctypes.c_int), ("SuppressExternalCodecs", ctypes.c_int)]


class _GP(object):
    """GDI+ 的最小封装。只开必要入口，全部显式声明 argtypes/restype
    （ctypes 默认 restype=c_int，会把 64 位句柄截断）。"""

    def __init__(self):
        d = ctypes.WinDLL("gdiplus")
        self.d = d
        vp = ctypes.c_void_p
        d.GdiplusStartup.argtypes = [ctypes.POINTER(vp), ctypes.POINTER(GdiplusStartupInput), vp]
        d.GdiplusStartup.restype = ctypes.c_int
        d.GdipCreateFromHDC.argtypes = [vp, ctypes.POINTER(vp)]
        d.GdipCreateFromHDC.restype = ctypes.c_int
        d.GdipDeleteGraphics.argtypes = [vp]
        d.GdipSetSmoothingMode.argtypes = [vp, ctypes.c_int]
        d.GdipSetCompositingMode.argtypes = [vp, ctypes.c_int]   # 1=SourceCopy
        d.GdipSetTextRenderingHint.argtypes = [vp, ctypes.c_int]
        d.GdipSetPixelOffsetMode.argtypes = [vp, ctypes.c_int]
        d.GdipCreatePen1.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_int, ctypes.POINTER(vp)]
        d.GdipCreatePen1.restype = ctypes.c_int
        d.GdipDeletePen.argtypes = [vp]
        d.GdipDrawLine.argtypes = [vp, vp, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipCreatePath.argtypes = [ctypes.c_int, ctypes.POINTER(vp)]
        d.GdipCreatePath.restype = ctypes.c_int
        d.GdipDeletePath.argtypes = [vp]
        d.GdipAddPathArc.argtypes = [vp, ctypes.c_float, ctypes.c_float, ctypes.c_float,
                                     ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipAddPathLine.argtypes = [vp, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipClosePathFigure.argtypes = [vp]
        d.GdipStartPathFigure.argtypes = [vp]
        d.GdipDrawPath.argtypes = [vp, vp, vp]
        d.GdipFillPath.argtypes = [vp, vp, vp]
        d.GdipDrawEllipse.argtypes = [vp, vp, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipFillEllipse.argtypes = [vp, vp, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipFillRectangle.argtypes = [vp, vp, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        d.GdipCreateSolidFill.argtypes = [ctypes.c_uint32, ctypes.POINTER(vp)]
        d.GdipCreateSolidFill.restype = ctypes.c_int
        d.GdipDeleteBrush.argtypes = [vp]
        d.GdipCreateFontFamilyFromName.argtypes = [ctypes.c_wchar_p, vp, ctypes.POINTER(vp)]
        d.GdipCreateFontFamilyFromName.restype = ctypes.c_int
        d.GdipDeleteFontFamily.argtypes = [vp]
        d.GdipCreateFont.argtypes = [vp, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(vp)]
        d.GdipCreateFont.restype = ctypes.c_int
        d.GdipDeleteFont.argtypes = [vp]
        d.GdipCreateStringFormat.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(vp)]
        d.GdipCreateStringFormat.restype = ctypes.c_int
        d.GdipDeleteStringFormat.argtypes = [vp]
        d.GdipSetStringFormatAlign.argtypes = [vp, ctypes.c_int]
        d.GdipSetStringFormatLineAlign.argtypes = [vp, ctypes.c_int]
        d.GdipDrawString.argtypes = [vp, ctypes.c_wchar_p, ctypes.c_int, vp,
                                     ctypes.POINTER(RectF), vp, vp]
        d.GdipMeasureString.argtypes = [vp, ctypes.c_wchar_p, ctypes.c_int, vp,
                                        ctypes.POINTER(RectF), vp,
                                        ctypes.POINTER(RectF), ctypes.POINTER(ctypes.c_int),
                                        ctypes.POINTER(ctypes.c_int)]
        # fix-11 C1 第二道硬夹：胶囊的所有 glyph 都裁在画布矩形内
        d.GdipSetClipRect.argtypes = [vp, ctypes.POINTER(RectF), ctypes.c_int]
        d.GdipSetClipRect.restype = ctypes.c_int
        d.GdipResetClip.argtypes = [vp]
        d.GdipResetClip.restype = ctypes.c_int
        self.tok = ctypes.c_void_p()
        si = GdiplusStartupInput(1, None, 0, 0)
        if d.GdiplusStartup(ctypes.byref(self.tok), ctypes.byref(si), None) != 0:
            raise RuntimeError("GdiplusStartup failed")


_GPINST = None


def gp():
    global _GPINST
    if _GPINST is None:
        _GPINST = _GP()
    return _GPINST.d


class DIB(object):
    """顶朝下的 32bpp DIB：GDI+ 直接画在上面，交给 UpdateLayeredWindow 用。"""

    def __init__(self, w, h):
        self.w, self.h = max(1, int(w)), max(1, int(h))
        self.hdc = gdi32.CreateCompatibleDC(None)
        bi = BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = self.w
        bi.bmiHeader.biHeight = -self.h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        self.bits = ctypes.c_void_p()
        self._old_bmp = None
        self.hbm = gdi32.CreateDIBSection(self.hdc, ctypes.byref(bi), 0,
                                          ctypes.byref(self.bits), None, 0)
        if not self.hbm or not self.bits:
            # 2026-12-14 审查修：DIB 建失败也要还掉已建的 HDC，原来直接 raise 每次泄漏一个 DC
            if self.hdc:
                gdi32.DeleteDC(self.hdc)
                self.hdc = None
            raise RuntimeError("CreateDIBSection failed")
        self._old_bmp = gdi32.SelectObject(self.hdc, self.hbm)
        self.buf = (ctypes.c_ubyte * (self.w * self.h * 4)).from_address(self.bits.value)

    def clear(self):
        ctypes.memset(self.bits, 0, self.w * self.h * 4)

    def premultiply(self):
        """GDI+ 写进 DIB 的是直通 alpha，ULW_ALPHA 要预乘 —— 每帧出门前乘一次。"""
        n = self.w * self.h
        try:
            import numpy as np
        except ImportError:
            buf = self.buf
            for i in range(0, n * 4, 4):
                a = buf[i + 3]
                if a == 0 or a == 255:
                    continue
                buf[i] = buf[i] * a // 255
                buf[i + 1] = buf[i + 1] * a // 255
                buf[i + 2] = buf[i + 2] * a // 255
            return
        a = np.frombuffer(self.buf, dtype=np.uint8, count=n * 4).reshape(-1, 4)
        al = a[:, 3].astype(np.uint16)
        for c in range(3):
            a[:, c] = (a[:, c].astype(np.uint16) * al // 255).astype(np.uint8)

    def bgra_at(self, x, y):
        x, y = int(x), int(y)
        if not (0 <= x < self.w and 0 <= y < self.h):
            return (0, 0, 0, 0)
        i = (y * self.w + x) * 4
        b, g, r, a = self.buf[i], self.buf[i + 1], self.buf[i + 2], self.buf[i + 3]
        return (r, g, b, a)

    def rgba_at(self, x, y):
        """反预乘，返回视觉颜色（测试取色用）。"""
        r, g, b, a = self.bgra_at(x, y)
        if a in (0, 255):
            return (r, g, b, a)
        return (min(255, int(round(r * 255.0 / a))),
                min(255, int(round(g * 255.0 / a))),
                min(255, int(round(b * 255.0 / a))), a)

    def free(self):
        # 2026-12-14 审查修：位图还选在 DC 里时 DeleteObject 会失败（GDI 规定），
        # 原来每次「释放」其实都漏一个位图句柄，常驻跟随/反复改尺寸时越积越多。
        # 先把原对象选回去，再删位图、删 DC。
        try:
            if self.hdc and getattr(self, "_old_bmp", None):
                gdi32.SelectObject(self.hdc, self._old_bmp)
        except Exception:
            pass
        try:
            gdi32.DeleteObject(self.hbm)
        except Exception:
            pass
        try:
            if self.hdc:
                gdi32.DeleteDC(self.hdc)
        except Exception:
            pass


# 复用画笔/画刷：每帧建几百个句柄太浪费，按 (argb,width) 缓存
_PENS = {}
_BRUSHES = {}
_FONTS = {}
_FAMILIES = {}


def pen(argb_val, width):
    k = (argb_val, round(float(width), 2))
    p = _PENS.get(k)
    if p is None:
        v = ctypes.c_void_p()
        gp().GdipCreatePen1(ctypes.c_uint32(argb_val), ctypes.c_float(width), 2, ctypes.byref(v))
        _PENS[k] = p = v
        _evict(_PENS, PEN_CAP, gp().GdipDeletePen)
    return p


def brush(argb_val):
    b = _BRUSHES.get(argb_val)
    if b is None:
        v = ctypes.c_void_p()
        gp().GdipCreateSolidFill(ctypes.c_uint32(argb_val), ctypes.byref(v))
        _BRUSHES[argb_val] = b = v
        _evict(_BRUSHES, BRUSH_CAP, gp().GdipDeleteBrush)
    return b


def _evict(cache, cap, deleter):
    """缓存到顶：删最早建的那个（dict 保插入序）。

    只在「刚创建、还没交出去用」的时点调用，所以绝不会删掉正在画的对象；
    一帧里主边框+光晕+胶囊的组合远不到 PEN_CAP，不存在同帧把刚拿到的笔删掉的情况。
    """
    while len(cache) > cap:
        k = next(iter(cache))
        v = cache.pop(k)
        try:
            deleter(v)
        except Exception:
            pass


def family(name="Microsoft YaHei UI"):
    f = _FAMILIES.get(name)
    if f is None:
        v = ctypes.c_void_p()
        rc = gp().GdipCreateFontFamilyFromName(name, None, ctypes.byref(v))
        if rc != 0 or not v.value:
            v = ctypes.c_void_p()
            rc = gp().GdipCreateFontFamilyFromName("Microsoft YaHei", None, ctypes.byref(v))
        # 2026-12-14 审查修：① `not v` 判的是 ctypes 对象（恒真），要看 v.value；
        # ② 兜底也失败时不许把空句柄缓存进去 —— 缓存了空句柄，之后每次量字/画字
        # 都拿它去 GdipCreateFont，整条文字路径永久失效且不再重试。失败就返回空、
        # 不进缓存，下一次调用还有机会建成功。
        if rc != 0 or not v.value:
            return v
        _FAMILIES[name] = f = v
    return f


def font(px, bold=False):
    k = (round(float(px), 1), bool(bold))
    f = _FONTS.get(k)
    if f is None:
        v = ctypes.c_void_p()
        rc = gp().GdipCreateFont(family(), ctypes.c_float(px), 1 if bold else 0, 2, ctypes.byref(v))
        if rc != 0 or not v.value:
            return v                      # 2026-12-14 审查修：失败不缓存（同 family()），下次还能重试
        _FONTS[k] = f = v
    return f


# 2026-12-13（节点 9df89198，fix-8 D1.4）：StringFormat 改为**启动时建一次、永久复用**。
# 上一版 measure()/draw_text() 每次调用都 GdipCreateStringFormat + GdipDeleteStringFormat，
# 是每帧唯一新建/销毁的 GDI+ 对象；密集动作时胶囊每帧量字 6~12 次 = 每帧十几次分配。
_SFMT = {}


def _sfmt(align):
    """缓存的 StringFormat。align: 0=量字/绘字左对齐（同一个格式两处通用）。"""
    f = _SFMT.get(align)
    if f is None:
        v = ctypes.c_void_p()
        gp().GdipCreateStringFormat(0, 0, ctypes.byref(v))
        gp().GdipSetStringFormatAlign(v, 0)      # Near
        gp().GdipSetStringFormatLineAlign(v, 0)  # Near
        _SFMT[align] = f = v
    return f


def measure(g, text, px, bold=False):
    fmt = _sfmt(0)
    rf = RectF(0, 0, 4000, 100)
    out = RectF(0, 0, 0, 0)
    c = ctypes.c_int(0)
    l = ctypes.c_int(0)
    gp().GdipMeasureString(g, text, -1, font(px, bold), ctypes.byref(rf), fmt,
                           ctypes.byref(out), ctypes.byref(c), ctypes.byref(l))
    return out.W, out.H


def draw_text(g, text, x, y, px, hexcolor, alpha=255, bold=False):
    fmt = _sfmt(0)
    rf = RectF(float(x), float(y), 2000.0, 200.0)
    gp().GdipDrawString(g, text, -1, font(px, bold), ctypes.byref(rf), fmt,
                        brush(argb(alpha, hexcolor)))


def rr_points(w, h, r, cx=0.0, cy=0.0, n_arc=14):
    """圆角矩形的密集折线（顺时针，从顶边中点起）。返回 [(x,y,弧长)]。"""
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    pts = []

    def line(x0, y0, x1, y1, steps):
        for i in range(steps + 1):
            t = i / float(steps)
            pts.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))

    def arc(cx0, cy0, a0, a1, steps):
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / float(steps))
            pts.append((cx0 + r * math.cos(a), cy0 + r * math.sin(a)))

    # 顶边中点 → 右上角
    line(w / 2.0, 0.0, w - r, 0.0, 6)
    arc(w - r, r, -90, 0, n_arc)
    line(w, r, w, h - r, 6)
    arc(w - r, h - r, 0, 90, n_arc)
    line(w - r, h, r, h, 6)
    arc(r, h - r, 90, 180, n_arc)
    line(0, h - r, 0, r, 6)
    arc(r, r, 180, 270, n_arc)
    line(r, 0, w / 2.0, 0, 6)

    out = []
    acc = 0.0
    prev = None
    for (x, y) in pts:
        if prev is not None:
            acc += math.hypot(x - prev[0], y - prev[1])
        out.append((x + cx, y + cy, acc))
        prev = (x, y)
    return out


def rr_path(g, x, y, w, h, r):
    """GDI+ 圆角矩形路径（用于 fill / stroke）。"""
    p = ctypes.c_void_p()
    gp().GdipCreatePath(0, ctypes.byref(p))
    d = 2 * r
    gp().GdipAddPathArc(p, ctypes.c_float(x + w - d), ctypes.c_float(y), ctypes.c_float(d),
                        ctypes.c_float(d), ctypes.c_float(270), ctypes.c_float(90))
    gp().GdipAddPathArc(p, ctypes.c_float(x + w - d), ctypes.c_float(y + h - d), ctypes.c_float(d),
                        ctypes.c_float(d), ctypes.c_float(0), ctypes.c_float(90))
    gp().GdipAddPathArc(p, ctypes.c_float(x), ctypes.c_float(y + h - d), ctypes.c_float(d),
                        ctypes.c_float(d), ctypes.c_float(90), ctypes.c_float(90))
    gp().GdipAddPathArc(p, ctypes.c_float(x), ctypes.c_float(y), ctypes.c_float(d),
                        ctypes.c_float(d), ctypes.c_float(180), ctypes.c_float(90))
    gp().GdipClosePathFigure(p)
    return p


# ── 事件 → 模型 ─────────────────────────────────────────────────────────────
def _at_of(v):
    """at 只认 [x,y] / {"x":..,"y":..}；别的形状一律 None（绝不拿窗口中心凑）。"""
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        try:
            return (float(v[0]), float(v[1]))
        except (TypeError, ValueError):
            return None
    if isinstance(v, dict):
        try:
            return (float(v["x"]), float(v["y"]))
        except (KeyError, TypeError, ValueError):
            return None
    return None


def _gate_of(v):
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip():
        return {"verdict": v.strip()}
    return None


def _progress_of(o, gate):
    for key in ("progress", "done_total"):
        v = o.get(key)
        if isinstance(v, dict):
            try:
                return (int(v.get("done")), int(v.get("total")))
            except (TypeError, ValueError):
                pass
    if "done" in o and "total" in o:
        try:
            return (int(o["done"]), int(o["total"]))
        except (TypeError, ValueError):
            pass
    if gate:
        try:
            if gate.get("total") is not None:
                return (int(gate.get("done") or 0), int(gate["total"]))
        except (TypeError, ValueError):
            pass
    return None


def _layer_of(v):
    """事件里的 layer → 干净的字符串；没有（null / 空 / 占位「无」）返回 None。

    2026-12-13（fix-8 C2）：胶囊「层级」那一格只认回执说的层级。宁可写「层级 无」，
    也不许拿「有 hwnd」之类的旁证猜一个（她的口径：没有就明说没有）。
    """
    if v is None or isinstance(v, bool):
        return None
    s = str(v).strip()
    if not s or s.lower() in ("none", "null", "-", "—", "无", "?"):
        return None
    return s


def _hwnd_of(*vals):
    """事件里的 target_hwnd：int 或数字字符串；null / 0 / 非数一律 None（没有就是没有）。"""
    for v in vals:
        if v is None or isinstance(v, bool):
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            continue
        if n > 0:
            return n
    return None


def _rect_of(*vals):
    """事件里的 target_rect：[x, y, w, h] → (l, t, r, b)；形状不对就当没有。

    这里是**全模块唯一**做 [x,y,w,h]→(l,t,r,b) 换算的地方：下游（TargetTracker.rect_hint）
    只收 (l,t,r,b)，不许再换一次（2026-12-13 review-4 F1：二次施加会把 hint 算成
    (x, y, x+(x+w), y+(y+h))，兜底框多宽 x px）。

    「物理像素」只是**多数情况**下的前提：写事件的进程开了 per-monitor DPI 感知、
    系统不对它做虚拟化时，target_rect / at 才是物理像素。失效场景：写流进程没开
    DPI 感知 → 系统按虚拟化给它逻辑像素（实测 76×1.5=114 对上 DWM 可见框左边，
    2026-12-13 02:00:13 那条流），此时本函数结果整体偏小 1/SCALE。
    所以它只作校验与兜底，不直接拿去画线 —— 画线一律用 visible_rect()。
    """
    for v in vals:
        if not isinstance(v, (list, tuple)) or len(v) != 4:
            continue
        try:
            x, y, w, h = [int(round(float(k))) for k in v]
        except (TypeError, ValueError):
            continue
        if w <= 0 or h <= 0:
            continue
        return (x, y, x + w, y + h)
    return None


class FrameModel(object):
    """一条 trace 的完整帧（start → end）。字段原样保留，渲染时只用真值。"""

    __slots__ = ("trace", "verb", "title", "pid", "t0", "t1", "state", "ms",
                 "why", "at", "origin", "gate", "progress", "retry", "retry_max",
                 "ev_start", "ev_end", "seq", "target_hwnd", "target_rect", "layer")

    def __init__(self, start=None):
        s = start or {}
        self.trace = s.get("trace") or ""
        self.verb = str(s.get("verb") or "")
        tg = s.get("target") or {}
        self.title = str(tg.get("title") or "") if isinstance(tg, dict) else ""
        # 2026-12-12（节点 51049e1d）：定位改「事件给 hwnd 就用 hwnd」，标题只当兜底。
        # 顶层字段优先，target 里同名/同义字段也认（写事件的那边两种位置都可能）。
        self.target_hwnd = _hwnd_of(s.get("target_hwnd"),
                                    tg.get("hwnd") if isinstance(tg, dict) else None,
                                    s.get("hwnd"))
        self.target_rect = _rect_of(s.get("target_rect"),
                                    tg.get("rect") if isinstance(tg, dict) else None)
        self.pid = s.get("pid")
        self.t0 = _ts(s.get("ts"))
        self.t1 = None
        self.state = None          # 未知就是 None —— 不是 False，更不是 True
        self.ms = None
        self.why = ""
        self.at = _at_of(s.get("at"))
        self.origin = _at_of(s.get("origin"))   # 只有事件真给了才画白点
        self.gate = _gate_of(s.get("gate"))
        # 2026-12-13（fix-8 C2）：回执里的层级（uia / web / image…）照原样留着，
        # 胶囊「层级」那一格只写它；没给就是 None，框上明说「层级 无」。
        self.layer = _layer_of(s.get("layer"))
        self.progress = _progress_of(s, self.gate)
        self.retry = None
        self.retry_max = None
        self.ev_start = s
        self.ev_end = None
        self.seq = s.get("seq")

    def apply_end(self, e):
        self.ev_end = e
        self.t1 = _ts(e.get("ts"))
        st = e.get("state")
        self.state = st if isinstance(st, bool) else None
        self.ms = e.get("ms")
        self.why = str(e.get("why") or "")
        # 2026-12-12（节点 4fb893ef）：这里原来有一段「start 空就由 end 补齐 target_hwnd /
        # target_rect / title」的降级路径。它存在的前提是「脊髓只把目标写在 end 行、start 行恒 null」，
        # 现在脊髓统 trace_begin 已经把目标写进 start（_ev_start_target），这个前提不成立了。
        # 保留它反而会让「框只在动作开始前就有目标时才建」这条判据失效（帧会在动作结束后凭空冒出来），
        # 所以整段拆掉：目标身份只认 start；end 只负责变色。start 里没目标的动作就不建帧。
        a = _at_of(e.get("at"))
        if a is not None:
            self.at = a
        o = _at_of(e.get("origin"))
        if o is not None:
            self.origin = o
        g = _gate_of(e.get("gate"))
        if g is not None:
            self.gate = g
        lay = _layer_of(e.get("layer"))
        if lay is not None:
            self.layer = lay
        pr = _progress_of(e, self.gate)
        if pr is not None:
            self.progress = pr
        for k in ("retry", "retry_count", "attempt"):
            if e.get(k) is not None:
                try:
                    self.retry = int(e[k])
                except (TypeError, ValueError):
                    pass
                break
        for k in ("retry_max", "max_retry", "attempts"):
            if e.get(k) is not None:
                try:
                    self.retry_max = int(e[k])
                except (TypeError, ValueError):
                    pass
                break

    # ── 三态判定 ──────────────────────────────────────────────────────────
    @property
    def ui_state(self):
        if self.ev_end is None:
            return "scan"
        # 2026-12-12 修（真机验收抓到）：脊髓的 why 是**路径解释**（例：
        # 「缓存里认出同一个控件…省掉一次文本层查找」），不是失败理由；原来拿 why 非空
        # 当 err，命中也要画红框。判据按她 12-01 定的口径：state 真 = 过，否则不算过。
        if self.state is True:
            return "ok"
        # 2026-12-13（fix-8 C2）：end 到了却没给 state（缺席）＝「不知道」，不是「假」。
        # 不知道既不许画成绿（像过了），也不许画成红（像失败了）。
        if self.state is None:
            return "unknown"
        return "err"

    @property
    def gate_verdict(self):
        if isinstance(self.gate, dict):
            v = self.gate.get("verdict")
            return str(v) if v not in (None, "") else None
        return None

    def border_color(self):
        st = self.ui_state
        if MUTATION == "color":
            return TOKENS["ok"]          # 变异 A：颜色写死成绿，不看 state
        # 2026-12-14（她整晚在问「框在哪」）：unknown 原来取 ink3 #62749a —— 暗蓝灰，
        # 压在深色窗口标题栏上几乎看不出有线，观感等于「根本没画框」。
        # 三态语义不变（scan 亮青 / ok 绿 / err 红），unknown 改成 accent 压暗 25% 的青，
        # 仍然一眼分得出它还没判定，但不再等于「没有框」。
        return {"scan": TOKENS["accent"], "ok": TOKENS["ok"], "err": TOKENS["err"],
                "unknown": "#2fb6d4"}[st]

    def reason_text(self):
        if self.ui_state != "err":
            return ""
        if self.why:
            return self.why
        if self.state is None:
            return "state_unknown"
        return "no_effect"

    def retry_text(self):
        if self.retry is None:
            return ""
        if self.retry_max:
            return "重试 %d/%d" % (self.retry, self.retry_max)
        return "重试 %d" % self.retry

    def snapshot(self):
        """字段忠实（验收 1）：输入是什么就是什么，不补、不改、不猜。"""
        return {
            "trace": self.trace,
            "verb": self.verb,
            "title": self.title,
            "pid": self.pid,
            "phase": "end" if self.ev_end is not None else "start",
            "state": self.state,
            "state_is_true": self.state,
            "ms": self.ms,
            "why": self.why,
            "at": list(self.at) if self.at else None,
            "gate": self.gate,
            "progress": list(self.progress) if self.progress else None,
            "retry": self.retry,
            "retry_max": self.retry_max,
            "ui_state": self.ui_state,
            "border": self.border_color(),
        }


def _ts(v):
    """'2026-12-12 12:07:03.348' → epoch 秒（配时用）；认不出就用现在。"""
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
            try:
                return time.mktime(time.strptime(v, fmt))
            except ValueError:
                continue
    return time.time()


class Tracer(object):
    """按 trace 配对 start/end（spec：定位靠 trace）。"""

    def __init__(self):
        self.pending = {}
        self.finished = []
        self.dropped = 0

    def feed(self, o):
        """返回 (started_model|None, finished_model|None)。"""
        tr = o.get("trace") or ""
        ph = o.get("phase")
        if ph == "start":
            m = FrameModel(o)
            # 常驻框的落点：只认「真动作带目标」，没目标的不改它（无目标≠把框挪走）
            if m.target_hwnd:
                self._last_target_hwnd = m.target_hwnd
            self.pending[tr] = m
            return m, None
        if ph == "end":
            m = self.pending.pop(tr, None)
            if m is None:
                m = FrameModel({"trace": tr, "verb": o.get("verb"),
                                "target": o.get("target"), "pid": o.get("pid"),
                                "ts": o.get("ts")})
            m.apply_end(o)
            self.finished.append(m)
            del self.finished[:-40]
            return None, m
        return None, None

    def reap(self, now, limit=20.0):
        """start 之后一直没 end 的：丢掉，别留一整圈光在屏幕上。"""
        out = []
        for tr, m in list(self.pending.items()):
            if m.t1 is None and now - m.t0 > limit:
                del self.pending[tr]
                self.dropped += 1
                out.append(m)
        return out


# ── 窗口：贴目标矩形的点击穿透置顶窗 ────────────────────────────────────────
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX = (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE |
         WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
WS_POPUP = 0x80000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200
ULW_ALPHA = 0x00000002
SW_SHOWNOACTIVATE = 4

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint,
                             ctypes.c_size_t, ctypes.c_ssize_t)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("style", ctypes.c_uint),
                ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.c_void_p),
                ("hIcon", ctypes.c_void_p), ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p), ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p), ("hIconSm", ctypes.c_void_p)]


_CLASS_ATOM = [0]
_WNDPROC = [None]


def _ensure_class():
    if _CLASS_ATOM[0]:
        return _CLASS_ATOM[0]

    def _proc(hwnd, msg, wp, lp):
        return user32.DefWindowProcW(ctypes.c_void_p(hwnd), msg, ctypes.c_size_t(wp),
                                     ctypes.c_ssize_t(lp))

    _WNDPROC[0] = WNDPROC(_proc)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = 0
    wc.lpfnWndProc = ctypes.cast(_WNDPROC[0], ctypes.c_void_p)
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.hbrBackground = None
    wc.lpszClassName = "GagaHudFrame"
    atom = user32.RegisterClassExW(ctypes.byref(wc))
    _CLASS_ATOM[0] = atom
    return atom


def pump():
    msg = MSG()
    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


class LayeredWindow(object):
    """一层逐像素 alpha 的置顶窗。画什么由 render() 决定。"""

    def __init__(self, x, y, w, h):
        _ensure_class()
        self.dib = None
        self.visible = False
        self.hwnd = user32.CreateWindowExW(
            WS_EX, "GagaHudFrame", "hud_frame", WS_POPUP,
            int(x), int(y), max(1, int(w)), max(1, int(h)),
            None, None, kernel32.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise RuntimeError("CreateWindowEx failed err=%s" % ctypes.get_last_error())
        try:
            self._resize_dib(w, h)
        except Exception:
            # 2026-12-14 审查修：窗已建出来但 DIB 分配失败 —— 不销毁就会留一扇
            # 没有内容的空窗在屏幕上（调用方拿到的只是异常，没人替它收尾）
            user32.DestroyWindow(ctypes.c_void_p(self.hwnd))
            self.hwnd = None
            raise
        self._set_pos(x, y, w, h)

    def _resize_dib(self, w, h):
        w, h = max(1, int(w)), max(1, int(h))
        if self.dib and (self.dib.w, self.dib.h) == (w, h):
            return
        if self.dib:
            self.dib.free()
        self.dib = DIB(w, h)

    def _set_pos(self, x, y, w, h):
        self.x, self.y = int(x), int(y)
        user32.SetWindowPos(ctypes.c_void_p(self.hwnd), ctypes.c_void_p(-1),
                            self.x, self.y, int(w), int(h),
                            SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_SHOWWINDOW)
        self.visible = True

    def place(self, x, y, w, h):
        # 2026-12-14 17:39 她「右下角还是有闪来闪去」：原来每帧无条件 SetWindowPos，
        # 同一位置反复置顶（-1=HWND_TOPMOST）会让 layered 窗在合成器里闪一帧。
        # 位置尺寸都没变就只更新 DIB（内容），不碰窗口位置。
        _g = (int(x), int(y), int(w), int(h))
        if _g == getattr(self, "_last_geo", None):
            self._resize_dib(w, h)
            self.x, self.y = x, y
            return
        self._last_geo = _g
        self._resize_dib(w, h)
        self._set_pos(x, y, w, h)

    def present(self):
        if not self.hwnd:
            return
        # GDI+ 写进 32bpp DIB 的已经是预乘 ARGB（实测：argb(90,60,220,240) → 存 (22,80,88,90)），
        # ULW_ALPHA 正是要这个格式，不要再乘一次。
        hdc_screen = user32.GetDC(None)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        pt_dst = POINT(self.x, self.y)      # 必须传窗自己的位置，传 (0,0) 会把窗拽到左上角
        sz = SIZE(self.dib.w, self.dib.h)
        pt_src = POINT(0, 0)
        try:
            ok = user32.UpdateLayeredWindow(
                ctypes.c_void_p(self.hwnd), ctypes.c_void_p(hdc_screen),
                ctypes.byref(pt_dst), ctypes.byref(sz),
                ctypes.c_void_p(self.dib.hdc),
                ctypes.byref(pt_src), 0,
                ctypes.byref(blend), ULW_ALPHA)
            if not ok:
                log("UpdateLayeredWindow failed err=%s" % ctypes.get_last_error())
        finally:
            user32.ReleaseDC(None, ctypes.c_void_p(hdc_screen))

    def topmost(self):
        if self.hwnd:
            user32.SetWindowPos(ctypes.c_void_p(self.hwnd), ctypes.c_void_p(-1),
                                0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)

    def rect(self):
        r = RECT()
        user32.GetWindowRect(ctypes.c_void_p(self.hwnd), ctypes.byref(r))
        return (r.left, r.top, r.right, r.bottom)

    def exstyle(self):
        return user32.GetWindowLongW(ctypes.c_void_p(self.hwnd), -20) & 0xFFFFFFFF

    def pixel(self, x, y):
        return self.dib.rgba_at(x, y)

    def destroy(self):
        h = self.hwnd
        self.hwnd = None
        self.visible = False
        if h:
            user32.DestroyWindow(ctypes.c_void_p(h))
        if self.dib:
            self.dib.free()
            self.dib = None


# ── 目标窗跟踪 ──────────────────────────────────────────────────────────────
_EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)


def find_window(title, pid=None):
    """按标题找顶层可见窗；同 pid 优先，精确匹配优先于包含匹配。"""
    if not title:
        return None
    hits = []

    def cb(hwnd, lp):
        if not user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            return True
        ln = user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
        if ln <= 0:
            return True
        buf = ctypes.create_unicode_buffer(ln + 1)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, ln + 1)
        t = buf.value
        if title == t:
            score = 0
        elif title in t:
            score = 1
        else:
            return True
        p = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(p))
        s = score + (0 if (pid is None or p.value == pid) else 2)
        hits.append((s, int(hwnd), t, int(p.value)))
        return True

    cb_ref = _EnumProc(cb)
    user32.EnumWindows(cb_ref, 0)
    hits.sort()
    return hits[0][1] if hits else None


# 2026-12-13（节点 9df89198，fix-7 M1/M2）：事件 rect 的像素口径 + hint 交叉校验容差。
# 事件 `target_rect` 是物理还是逻辑像素，取决于**写流进程**开没开 DPI 感知：
#   · 开了（同进程测试建窗、脊髓统自己 set_dpi_aware）→ 物理像素；
#   · 没开（2026-12-13 02:00 那条流：138×1.5≈207 ↔ vis=216；本机 SCALE=1.5）→ 逻辑像素。
# 所以校验时两种口径各算一遍，报「哪种对上了」（hint_scale）；兜底画框按逻辑像素 ×SCALE。
# 容差：DWM 扩展框与 GetWindowRect 实测每边差 ≤9px（隐形缩放边框）+ 取整。
HINT_TOL = max(2.0, 8.0 * SCALE)


class TargetTracker(object):
    """跟着目标的 rect 走；目标没了就立刻报死（调用方 100ms 内撤框）。

    2026-12-12（节点 51049e1d）：**定位不许靠标题猜**。事件给了 `target_hwnd` 就用 hwnd
    （先 IsWindow 校验），标题只在 hwnd 为 null 或窗口已销毁时兜底，且兜底要留一行日志
    `hwnd_fallback title=...`。标题会重名、会被改，hwnd 不会。

    `rect()`       = GetWindowRect（含看不见的缩放边框，仅供外部对照）
    `frame_rect()` = **看得见**的窗口矩形，再夹进显示器 —— 边框几何只认这个。
    """

    def __init__(self, title, pid=None, hwnd=None, rect_hint=None):
        self.title = title
        self.pid = pid
        self.hwnd = None
        self.hwnd_hint = _hwnd_of(hwnd)      # 事件给的 hwnd（None = 事件没给）
        # 收口，不换算：rect_hint 进到这里时已经是 (l, t, r, b)（FrameModel.target_rect，
        # :808 由事件 [x,y,w,h] 换过一次）。2026-12-13 review-4 F1：原来再套一次 _rect_of，
        # 于是 hint=(x, y, x+(x+w), y+(y+h)) —— 日志撒谎、hint_ok 校验永远对不上、兜底框宽 x px。
        self.rect_hint = tuple(rect_hint) if rect_hint else None
        self.hint_ok = None                  # None=还没校验 / True=与实测对得上 / False=偏差>HINT_TOL
        self.hint_d = None                   # 第一次交叉校验的最小偏差（px）
        self.hint_scale = None               # "1" / "SCALE"：hint 是物理还是逻辑口径
        # 这一帧的 rect 从哪来（frame start 日志里的 rect_src=，用来解释 hint_ok=null）：
        #   vis=visible_rect(DWM) / vis_no_hint=事件没给 rect / gwr=退 GetWindowRect
        #   hint_ok=用事件 rect（已核对） / fallback_hint=没有窗口，拿事件 rect 兜底
        #   none_no_hwnd=既没窗口也没 rect
        self.rect_src = None
        self.fallback_logged = False
        self.last_rect = None
        self.lost = False
        self.work_bottom = None      # 目标所在显示器的工作区底边（判「贴底」用）
        self.screen = None
        self.work = None             # 目标所在显示器的工作区矩形 rcWork（fix-12 C1：画布夹取只认它）
        self.clipped = False         # 窗口有一半在屏外、几何被夹过
        self.cover_hits = 0          # t5：被判「盖满」的帧数（日志/自测读数用）

    def _note_fallback(self, why):
        """退回标题匹配时留痕（一条 trace 只留一次，别刷屏）。"""
        if self.fallback_logged:
            return
        self.fallback_logged = True
        log("hwnd_fallback title=%r why=%s hwnd=%r" % (self.title, why, self.hwnd_hint))

    def resolve(self):
        if self.hwnd and user32.IsWindow(ctypes.c_void_p(self.hwnd)):
            return self.hwnd
        if self.hwnd_hint:
            if user32.IsWindow(ctypes.c_void_p(self.hwnd_hint)):
                self.hwnd = self.hwnd_hint
                return self.hwnd
            self._note_fallback("dead")      # 事件给的窗已经没了
        elif self.title:
            self._note_fallback("no_hwnd")   # 事件根本没给 hwnd，只能靠标题
        self.hwnd = find_window(self.title, self.pid)
        return self.hwnd

    def rect_variants(self):
        """事件 rect 的两种口径：(原样, ×SCALE)。SCALE=1 时只一种。"""
        hint = self.rect_hint
        if not hint:
            return ()
        raw = tuple(hint)
        if SCALE == 1.0:
            return (raw,)
        return (raw, tuple(v * SCALE for v in raw))

    def rect_phys(self):
        """兜底画框用的 hint，按**物理像素**给。

        M2 只允许在「没有 vis、不得不用 hint 兜底」这条路上乘 SCALE；正常路径
        （visible_rect 拿得到）一律用实测，不碰这里。
        """
        v = self.rect_variants()
        if not v:
            return None
        if len(v) == 1:
            return v[0]
        if self.hint_scale == "SCALE":     # 已交叉校验过：hint 是逻辑口径
            return v[1]
        if self.hint_scale == "1":         # 已交叉校验过：hint 本来就是物理
            return v[0]
        return v[1]                        # 还没校验过（连窗都摸不到）：按逻辑口径换算

    def check_hint(self, win):
        """M1：hint 与实测矩形**真比一次**（一条 trace 只比第一次）。

        上一版只在 `rect()`（GetWindowRect 那条路）里比，而 `frame_rect()` 正常路径
        拿的是 `visible_rect()`（DWM 扩展框），永远走不到 `rect()` —— 生产 4137 条
        frame start 全是 hint_ok=None，hint 口径错了永远发现不了。现在正常路径也调这里。
        """
        if self.hint_ok is not None:
            return
        best = None
        for i, hp in enumerate(self.rect_variants()):
            d = max(abs(hp[k] - win[k]) for k in range(4))
            if best is None or d < best[0]:
                best = (d, hp, "1" if i == 0 else "SCALE")
        if best is None:
            return
        d, hp, kind = best
        self.hint_d = int(round(d))
        self.hint_scale = kind
        self.hint_ok = d <= HINT_TOL
        if not self.hint_ok:
            log("rect_hint_mismatch hint=%r phys=%r win=%r d=%d tol=%.0f"
                % (self.rect_hint, hp, win, d, HINT_TOL))

    def rect(self):
        h = self.resolve()
        if not h:
            self.rect_src = "fallback_hint"
            return self.rect_phys()          # 窗口摸不到：事件给的 rect（换算成物理）是唯一线索
        if user32.IsIconic(ctypes.c_void_p(h)):
            return None
        if self.hint_ok is True:
            self.rect_src = "hint_ok"
            return self.rect_phys()          # 上一轮已核对过一致 → 不重复问系统
        r = RECT()
        if not user32.GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r)):
            self.rect_src = "fallback_hint"
            return self.rect_phys()
        win = (r.left, r.top, r.right, r.bottom)
        self.check_hint(win)
        if self.hint_ok:
            self.rect_src = "hint_ok"
            return self.rect_phys()
        self.rect_src = "gwr"
        return win

    def frame_rect(self):
        """看得见的窗口矩形（DWM 扩展框，夹进显示器）。"""
        if MUTATION == "inset":
            # 变异档：原样退回旧实现那条路 —— GetWindowRect（含看不见的缩放边框）
            # 往外再 pad 18。只为让第 11 条判据有红样本，正常档走不到这里。
            return self.rect()
        h = self.resolve()
        if not h:
            # 窗都没了，只剩事件给的 rect：换算成物理像素、夹进屏幕照画
            hint = self.rect_phys()
            self.rect_src = "fallback_hint" if hint else "none_no_hwnd"
            return clamp_to(hint, screen_box())[0] if hint else None
        if user32.IsIconic(ctypes.c_void_p(h)):
            return None
        box = visible_rect(h)
        if not box:
            box = self.rect()                # DWM 问不出来才退到 GetWindowRect / 事件 rect
        else:
            self.rect_src = "vis" if self.rect_hint else "vis_no_hint"
            self.check_hint(box)             # M1：正常路径也真比一次（DWM 框 vs hint）
        if not box:
            return None
        mon, work = monitor_of(h)
        self.screen = mon
        self.work = work                 # fix-12 C1：rcWork 是画布夹取的唯一口径（不是整屏）
        self.work_bottom = work[3]
        box, self.clipped = clamp_to(box, mon)
        self.last_rect = box
        return box

    def covered(self):
        """目标窗被别的窗**完全**盖住？（HUD_COVER=0 时恒 False，零额外开销）

        与 alive() 分开：alive() 判「没了/最小化」（那条撤框路 22.4ms 的现值不许动），
        这里只判 z 序遮挡；两者在 tick 里走同一条撤框路径。部分覆盖不撤。
        """
        if not COVER_ON:
            return False
        h = self.resolve()
        if not h:
            return False
        t0 = time.perf_counter()
        cov = False
        n = 0
        try:
            cov, n = cover_probe(h)
        except Exception as e:
            log("cover_probe_error hwnd=%r %r" % (h, e))
            cov = False
        finally:
            if COVER_STAT:
                _cover_note((time.perf_counter() - t0) * 1000.0, cov, n, self.title)
        if cov:
            self.cover_hits += 1
        return cov

    def alive(self):
        return bool(self.resolve()) and not user32.IsIconic(ctypes.c_void_p(self.hwnd))


# ── 渲染 ────────────────────────────────────────────────────────────────────
def _clip(txt, n=WHY_MAX):
    """失败原因上框：超过 n 字截断 + 省略号（不缩字号、不换行，框宽跟着文字走）。

    只改「框上显示多长」，不改内容：完整 why 仍在事件流里，读流就能拿到全文。
    """
    t = str(txt or "")
    return t if len(t) <= n else t[:n] + "…"


_MEASURE = {}


def _measure_g():
    """量字专用 Graphics（1×1 离屏 DIB 上建，**不建窗**）。

    C1 的第二步要「先知道胶囊几行才定窗高」，而 geometry() 必须在建窗之前就知道高度
    —— 所以拿一个和布局无关的离屏 Graphics 预先量一遍字。只用 GdipMeasureString，
    不出像素。
    """
    g = _MEASURE.get("g")
    if g is not None:
        return g
    d = DIB(1, 1)
    g = ctypes.c_void_p()
    if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0:
        d.free()                      # 2026-12-14 审查修：建 Graphics 失败也要还掉 DIB（HDC+位图），
        return None                   # 原来直接 return，每次重试都泄漏一对 GDI 句柄
    gp().GdipSetTextRenderingHint(g, 3)
    gp().GdipSetPixelOffsetMode(g, 3)
    _MEASURE["dib"] = d               # 持住 DIB，HDC 不能先没
    _MEASURE["g"] = g
    return g


# ── fix-11 C1 第一道：最小画布宽度（四要素可读下限）────────────────────────────
_MIN_CANVAS = {}


def _elem_floor_w(g, px):
    """四要素各自「还认得出」的最短可绘串的宽度（与渲染路径自己的退让下限一一对应）。

    不给这四个数字写死像素：每一条都是拿当前字号实测出来的，换字号/DPI 会自动跟着变。
      · 动词 / 三态字 → 1 个字：`_fit_row` 的最后一档就是 `text[:1]`（连它放不下才返回 None）。
        拉丁字母比汉字窄，取汉字一个字作上界（东亚洲宽字符在 measure 里最宽）。
      · 目标名 → 单个「—」：`_fit_dash` 的最后一档，且它**无条件落笔**（宁可贴边也不换「…」），
        所以它是这一族里的硬下限。
      · 用时 → 整个原子不可截断（「29ms」不许变成「29」），其上界由 SCAN_HARD_MAX 定：
        框活不过 300s（超时即撤，end 再来只写 orphan_end，不建帧），
        所以最长能上屏的用时是 300000ms —— 由代码常量派生，不是拍的数。
    """
    verb_1cjk = measure(g, "失", px, True)[0]          # 一个汉字的宽（单字上界）
    dash = measure(g, "—", px, False)[0]               # _fit_dash 的最后一档
    state_1cjk = measure(g, "失", px, True)[0]         # _fit_row 的最后一档
    ms_atom = measure(g, "%dms" % int(round(SCAN_HARD_MAX * 1000.0)), px, False)[0]
    return {"verb": verb_1cjk, "target": dash, "state": state_1cjk, "ms": ms_atom,
            "need": max(verb_1cjk, dash, state_1cjk, ms_atom)}


def min_canvas_w():
    """本层窗（DIB/画布）宽度的下限 —— 保证四要素在钳制后仍各有笔画（fix-11 C1）。

    算法（全部由字形度量派生，不写死像素；首次调用算一次后缓存成常量）：
      ① need = 四要素「最短可绘串」宽度的最大值（`_elem_floor_w`）——
         一行连 need 都放不下，四要素就不可能同时落笔；
      ② avail_min = ceil(need + CAP_PAD_L1 + CAP_PAD_R1)：
         ⑤ 降级档默认用 1 级内边距（19/8），内边距收 0 只是「刚好放不下原子」时的补丁，
         不能把它当常规档，否则画布宽度会随文案抖动；
      ③ 画布宽 = avail_min + (INSET*2 + 1) + CAP_INSIDE_DX：
         前一项是 `_avail_w` 的窗内缩进（框线内侧 2px ×2 + 1），
         后一项是「胶囊挪到窗内侧」时那 6px 右移；两项相加，外挂档与内侧档都够。
    结果：`geometry()` 取 max(target_w, min_canvas_w())，
    由此 `_avail_w()` 永远不会小于 avail_min，排版层不会再出现「原子比画布宽」。
    """
    v = _MIN_CANVAS.get("w")
    if v is not None:
        return v
    g = _measure_g()
    px = 12.0 * SCALE
    fl = _elem_floor_w(g, px)
    avail_min = float(math.ceil(fl["need"] + CAP_PAD_L1 + CAP_PAD_R1))
    w = avail_min + float(INSET * 2 + 1) + CAP_INSIDE_DX
    _MIN_CANVAS.update({"w": w, "avail_min": avail_min, "floor": fl,
                        "px": px, "inset_dx": CAP_INSIDE_DX})
    return w


class FrameRenderer(object):
    """一帧的生命周期与画面。一个实例 = 一层窗 = 一条 trace。"""

    def __init__(self, model, hold=HOLD_DEFAULT, label=""):
        self.m = model
        self.hold = hold
        self.label = label
        self.win = None
        self.state = "scan" if model.ev_end is None else model.ui_state
        self.t_state = time.time()          # 进入当前状态的时刻
        self.t_vis = None                   # 首次真正上屏（present 返回）的时刻
        self.t_end = None
        self.t_fade = None
        self.dead = False
        self.flash_starts = []              # 红闪次数（验收 3 只许 1）
        self._no_at_logged = False
        self._last_primary = None
        self.rect = None                    # 目标「看得见」的 rect（屏幕坐标）
        self.win_rect = None
        # 目标所在显示器工作区底（贴底判断）。M3：默认取工作区底，不是整屏高 ——
        # 任务栏那 72px 不是可画区，拿整屏高会把贴任务栏的窗口判成「下面还有地方」。
        self.work_bottom = work_area_bottom()

        self.cap_inside = False             # 胶囊是否挪到窗内侧
        self.cap_h = CAP_H                  # 当前胶囊高（两行时 = CAP_H + 一行）
        self._last_plan = None              # 上一次 capsule_layout 的排版计划（探针要读）
        self._degraded_logged = False       # ⑤ 降级日志一条 trace 只记一次
        self._ell_cache = {}                # 目标名中段省略的测量缓存
        self._cap_mode = "one"              # 单行/两行模式（fix-8 D1.3：带滞回、同 trace 粘性）
        self._cap_switches = 0              # 模式切换次数（报告里要报抖动）
        # fix-11 C1 第二道：画布尺寸与「出界钳制」读数（探针/日志都要能读到）
        self._canvas = None                 # draw() 里真 DIB 的 (宽, 高)；离屏探针为 None
        self._clamped_logged = False        # 钳制日志一条 trace 记一次（超界变大再补一条）
        self._clamp_px = 0.0
        self.overflow_px = 0.0              # 最近一帧排版右沿超出画布多少 px（0 = 没超）
        # fix-12 C1：画布被工作区夹取的读数与缓存（几何用，不是字形越界）
        self._cw_used = None                # 最近一次 geometry() 真正落地的画布宽（夹取后）
        self._canvas_off = (0.0, 0.0)       # 窗原点相对「目标左上角 − pad」挪了多少（夹取造成）
        self._screen_clamped = False        # canvas_clamped_screen 日志一条 trace 一行的开关
        self._screen_clamp_px_last = 0.0
        self.screen_clamp_px = 0.0          # 最近一次画布落在工作区外的 px（0 = 没夹）
        # 变异档 inset：把几何退回旧版「窗口外侧 pad」，给第 11 条判据当红样本
        self.out_pad = OUTSIDE_PAD if MUTATION == "inset" else 0

    # ── 几何：窗 = 目标可见矩形（外侧挂胶囊时向下多出来的那段按实际行数算）────
    def _canvas_w(self, r):
        """画布（DIB/窗）宽 = max(目标宽, min_canvas_w())。

        fix-11 C1 第一道：目标窗窄到装不下四要素时，画布不外扩就会把原子画到界外被裁
        （≤83px 的窗原来就是这样把「用时 Nms」画丢的）。下限由字形度量派生，见 min_canvas_w()。
        由此 _avail_w 恒 ≥ avail_min，排版层不再会遇到「原子比画布宽」。
        """
        return max(float(r[2] - r[0]), min_canvas_w())

    def _avail_w(self, r, inside, cw=None):
        """可绘制面宽：画布宽 - INSET*2 - 1（= _frame_box 的 w），窗内侧再减 CAP_INSIDE_DX。

        与 capsule_layout 收到的 `w` 同口径 —— 两处必须一致，否则「上限」就是假的。
        fix-11 C1：宽度取 _canvas_w(r)（含最小画布宽度），不是裸的目标宽。
        fix-12 C1：`cw` 可显式传「屏幕夹取后真正落地的画布宽」——夹窄了要按窄的重排；
        不传时用最近一次 geometry() 的落地宽（已 attach 过），再不然才回到 _canvas_w(r)。
        """
        if cw is None:
            cw = self._cw_used if self._cw_used is not None else self._canvas_w(r)
        w = float(cw) - INSET * 2 - 1
        return float(w - (CAP_INSIDE_DX if inside else 0.0))

    def cap_strip(self, r, inside=False):
        """框下方要给胶囊留的高度（按当前文案实际行数算）。"""
        ch = self._cap_plan(_measure_g(), self._avail_w(r, inside))["ch"]
        return CAP_GAP + ch + CAP_BOTTOM

    def cap_h_now(self, r):
        """当前文案在当前面宽下的胶囊高 —— tick 用它判「文案变长要不要重排」."""
        return self._cap_plan(_measure_g(), self._avail_w(r, self.cap_inside))["ch"]

    def _work_rect(self):
        """目标所在显示器的工作区矩形 rcWork（扣掉任务栏那块）—— 画布夹取只认它。

        fix-12 C1：夹取口径必须是**工作区**，不是整屏。任务栏那 72px 不是可画区，
        拿整屏夹等于把胶囊尾字塞到任务栏底下（和 fix-7 M3 的贴底判断同一个理由）。
        来源：frame_rect() 里 MonitorFromWindow 问过一次，顺手存在 model 上；
        没有 hwnd 的兜底路径（只有事件 rect）就退主显示器工作区。
        """
        w = getattr(self.m, "work", None)
        if w:
            return w
        return monitor_of(0)[1]

    def _clamp_screen(self, box):
        """把画布矩形夹进工作区（fix-12 C1）：超宽/超高按工作区截断，再整体平移。

        为什么必须夹：画布向右多出到 136（最小可读宽）时，目标贴屏右沿 → 多出来的
        那 36px 整块落在屏外。DIB 里画得再全，读者看不见 —— 那是「用时」尾字消失的
        第二个原因（第一个是画布内溢出，fix-11 已治）。review-8 §2.3(b) 指的就是这条。
        `overflow_px` 在这里记的是「夹之前有多少 px 落在工作区外」（截断 + 平移的总量），
        与 `self.overflow_px`（排版右沿 − 画布右沿）是两个量，不要混读。
        """
        wl, wt, wr, wb = self._work_rect()
        x, y = float(box[0]), float(box[1])
        w, h = float(box[2]), float(box[3])
        ww, wh = float(wr - wl), float(wb - wt)
        off = 0.0
        if w > ww:                       # 工作区比画布还窄：按工作区宽截断（宽度是真丢）
            off += w - ww
            w = ww
        if h > wh:
            off += h - wh
            h = wh
        off += max(0.0, wl - x) + max(0.0, (x + w) - wr)
        off += max(0.0, wt - y) + max(0.0, (y + h) - wb)
        x = min(max(x, float(wl)), float(wr) - w)
        y = min(max(y, float(wt)), float(wb) - h)
        out = (int(round(x)), int(round(y)), max(1, int(round(w))), max(1, int(round(h))))
        if off > 0.5:
            self.screen_clamp_px = off
            if not self._screen_clamped or off > self._screen_clamp_px_last + 1.0:
                self._screen_clamped = True
                self._screen_clamp_px_last = off
                log("canvas_clamped_screen=true overflow_px=%.2f work=%r canvas=%.0fx%.0f "
                    "-> %r trace=%s" % (off, (wl, wt, wr, wb), float(box[2]), float(box[3]),
                                        out, self.m.trace))
        return out

    def geometry(self, r):
        """窗（画布）矩形 = 目标矩形 + 胶囊余量，最后夹进工作区（fix-12 C1）。

        顺序：目标宽 → 画布宽（≥ min_canvas_w()）→ 高（按胶囊行数）→ 夹进 rcWork。
        夹窄了要按新面宽**重排一次**（行数可能变多、窗高跟着长），否则 DIB 会切掉行 ——
        这也是「夹完四要素仍必须 painted_px>0」的落地方式：宁可多一行，不许画到画布外。
        """
        x0, y0, x1, y1 = r
        h = y1 - y0
        p = self.out_pad
        g = _measure_g()
        cw = self._canvas_w(r)          # fix-11 C1 第一道：画布宽取 max(目标宽, 最小画布宽度)
        log("geo_in trace=%s r=%r h=%.0f p=%r cw=%.0f" % (self.m.trace, r, float(h), p, float(cw)))
        self._cw_used = None            # 先回到「未夹」口径，_cap_should_inside 才不被旧值污染
        self.cap_inside = self._cap_should_inside(r)
        self.cap_h = self._cap_plan(g, self._avail_w(r, self.cap_inside))["ch"]
        ext = 0 if (self.cap_inside or not CAP_ON) else int(round(CAP_GAP + self.cap_h + CAP_BOTTOM))
        box = self._clamp_screen((x0 - p, y0 - p, int(round(cw)) + 2 * p, h + 2 * p + ext))
        cw2 = float(box[2]) - 2 * p
        if cw2 < cw - 0.5:
            # 屏幕夹取把画布压窄了：按新面宽重排（行数可能变多 → 窗高重定）
            self.cap_h = self._cap_plan(g, self._avail_w(r, self.cap_inside, cw=cw2))["ch"]
            ext = 0 if (self.cap_inside or not CAP_ON) else int(round(CAP_GAP + self.cap_h + CAP_BOTTOM))
            box = self._clamp_screen((box[0], box[1], box[2], h + 2 * p + ext))
            cw2 = float(box[2]) - 2 * p
        self._cw_used = cw2
        self._canvas_off = (box[0] - (x0 - p), box[1] - (y0 - p))
        log("geo_out trace=%s r=%r -> %r cap_inside=%r cap_h=%r"
            % (self.m.trace, r, box, self.cap_inside, self.cap_h))
        return box

    def _cap_should_inside(self, r):
        """窗口底边离可用桌面底还剩多少 —— 不够胶囊条高度（不低于用户口径 40）就挪进窗内。

        最大化窗（本机 DSH 主窗）底边 1368 = 工作区底 1368，差 0 → 一定进窗内；
        所以「贴底」不是特例，是同一套判断。
        """
        need = max(CAP_OUT_MIN, self.cap_strip(r, False))
        bottom = self.work_bottom if self.work_bottom is not None else work_area_bottom()
        # 2026-12-14 17:14 她「不要挡住框里，不要屏幕右下角的闪来闪去的」：
        # 框内会压住窗口内容，屏幕右下角是多个框的胶囊叠着闪。两次都被否，
        # 所以回到这里原本的判据——挂框外紧贴框下沿；「闪」由 HUD_ACTIVE_MAX=1 限死。
        return (bottom - r[3]) < need

    def attach(self, r):
        # 2026-12-14 17:27 她「右下角还是有闪来闪去」：目标窗的 DWM 框每帧抖 1~2px
        # （Electron 自绘框 + 缩放），原来每次都 place → 画布跟着抖，肉眼就是一串闪。
        # 四边都动不到 DEADBAND_PX 就沿用上一帧的 rect：框不动，只有内容重画。
        old = getattr(self, "_att_r", None)
        if old is not None and r is not None:
            if max(abs(r[0] - old[0]), abs(r[1] - old[1]),
                   abs(r[2] - old[2]), abs(r[3] - old[3])) < DEADBAND_PX:
                r = old
        self._att_r = r
        self.rect = r
        g = self.geometry(r)
        if self.win is None:
            self.win = LayeredWindow(*g)
        else:
            self.win.place(*g)
        self.win_rect = self.win.rect()

    def land_local(self):
        """落点在窗内的坐标；没有 at 就返回 None（不拿中心凑）。

        事件里的 at 是屏幕物理像素；本层窗原点＝可见窗口左上角（外挂胶囊时 y 不变），
        换算是「减原点」，不再有 pad 项。
        """
        if not self.m.at:
            if self.state != "scan" and not self._no_at_logged:
                self._no_at_logged = True
                log("no_at trace=%s state=%s" % (self.m.trace, self.state))
            return None
        if not self.win_rect:
            return None
        return (self.m.at[0] - self.win_rect[0],
                self.m.at[1] - self.win_rect[1])

    def origin_local(self):
        """「原点」：事件里真给了 origin 才画，否则没有（不拿落点顶着当原点）。"""
        o = self.m.origin
        if not o or not self.win_rect:
            return None
        return (o[0] - self.win_rect[0], o[1] - self.win_rect[1])

    def transition(self, ui_state, now=None):
        now = now or time.time()
        if ui_state != self.state:
            self.state = ui_state
            self.t_state = now
            if ui_state == "err":
                self.flash_starts.append(now)

    def mark_end(self, now=None):
        now = now or time.time()
        self.t_end = now
        self.transition(self.m.ui_state, now)
        log("frame state trace=%s state=%s t_ms=%.3f"
            % (self.m.trace, self.m.ui_state, now))
        if self.m.ui_state == "err" and not self.flash_starts:
            self.flash_starts.append(now)

    def expired(self, now):
        if self.t_end is None:
            return False
        # 常驻框：动作结束不是撤框理由（撤框只走 tick 的三种理由）
        if getattr(self, "persist_on", False):
            return False
        # ── 一串操作期间不撤（2026-12-13 16:53）──────────────────────────
        # 同窗口动作间隔 ≤HOLD_SILENCE 算同一串：串内框一直在，只更新位置和文字。
        # 静默超过 HOLD_SILENCE 才淡出清理（淡出 FADE=0.35s ≤400ms，不是硬切）。
        if getattr(self, "tracker", None) is not None:
            if now - self.t_end < HOLD_SILENCE:
                return False
            if self.t_fade is None:
                self.t_fade = self.t_end + HOLD_SILENCE
            return (now - self.t_fade) >= FADE
        if MUTATION == "hold":
            return False                     # 变异 B：常驻不淡出
        if self.t_fade is None and now - self.t_end >= self.hold:
            self.t_fade = now
        if self.t_fade is not None and now - self.t_fade >= FADE:
            return True
        return False

    def alpha_now(self, now):
        if getattr(self, "persist_on", False):
            return 0.55 if self.t_end is not None else 1.0
        if self.t_fade is None:
            return 1.0
        k = 1.0 - (now - self.t_fade) / FADE
        return max(0.0, min(1.0, k))

    # ── 画 ────────────────────────────────────────────────────────────────
    def draw(self, now=None):
        now = now or time.time()
        if not self.win or not self.rect:
            return
        _probe_t_in = time.time()
        d = self.win.dib
        d.clear()
        g = ctypes.c_void_p()
        # 2026-12-14 审查修：查返回值。失败时 g 是空句柄，后面整套 GDI+ 调用全打在
        # NULL 上（每帧白打几十次、日志零线索）。失败就跳过本帧不 present，下一帧再试；
        # 窗里留着上一帧像素，比拿空句柄硬画强。成功路径逐位不变。
        if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("draw_no_graphics trace=%s err=%s" % (self.m.trace, ctypes.get_last_error()))
            return
        gp().GdipSetSmoothingMode(g, 4)
        gp().GdipSetTextRenderingHint(g, 3)   # AntiAlias（不用 ClearType：透明底会出彩边）
        gp().GdipSetPixelOffsetMode(g, 3)     # None：坐标对像素角，1px 线不半像素分叉
        a = self.alpha_now(now)
        # fix-11 C1 第二道：把真画布尺寸交给 _capsule（硬夹与 overflow 读数都以它为准）
        self._canvas = (float(d.w), float(d.h))
        try:
            self._paint(g, now, a)
        finally:
            gp().GdipDeleteGraphics(g)
        self.win.present()
        _probe_t_ulw = time.time()
        if self.t_vis is None:
            if PROBE_ON:
                _rec = getattr(self, "_probe_rec", None)
                if _rec is not None:
                    self._probe_rec = None
                    _probe_emit(_rec, time.perf_counter(), self,
                                {"draw_in": _probe_t_in, "ulw_done": _probe_t_ulw})
            # 2026-12-12（review-1 m5）：真上屏时刻在这里（UpdateLayeredWindow 返回之后），
            # 不是 _spawn 里 attach 的时刻。帧 start 的日志行仍在 _spawn 打（那是「这一帧
            # 被建出来」的记录，判据 3 的 frame start 计数要靠它），但延迟表必须用 t_vis，
            # 否则把 GDI+ 首帧绘制的那几毫秒算成「已经看得见」。
            self.t_vis = time.time()
            log("frame vis trace=%s t_vis=%.3f t_spawn=%.3f dt_ms=%.3f"
                % (self.m.trace, self.t_vis, self.t_state,
                   (self.t_vis - self.t_state) * 1000.0))

    def _frame_box(self):
        """框线那一圈在窗内坐标（左/上/宽/高）。

        整数坐标 + PixelOffsetMode=None：1px 线整像素落地（0.5 偏移会分叉成两列各 50%，
        底光实测 alpha 从 87 掉到 44，颜色也会被量化顶偏）。
        正常档：从 (2,2) 起，右/下边落在 w-3 / h-3 —— 即窗口矩形**内侧 2px**。
        fix-12 C2：画布被最小可读宽撑得比目标宽（或反过来被工作区夹窄，仍 > 目标宽）时，
        框线改按**画布**画（框 = 画布内缩）：否则胶囊按画布宽排版、框还按目标宽画，
        窄目标的胶囊就从框里长出去（88 组几何 31 组，最大越框 95.19px）。
        画布宽 == 目标宽时（含 605 参照档）逐位不变。
        """
        w = float(self.rect[2] - self.rect[0])
        h = float(self.rect[3] - self.rect[1])
        p = float(self.out_pad)
        i = 0.0 if p else float(INSET)      # 变异档退回旧行为：贴 GetWindowRect 边
        cw = self._cw_used
        if cw is not None and cw > w + 0.5:
            # 框 = 画布内缩（窗原点就是画布原点，不需要偏移）
            return (p + i, p + i, float(cw) - 1.0 - 2 * i, h - 1.0 - 2 * i)
        ox, oy = self._canvas_off
        # 画布宽 == 目标宽：框仍贴目标；窗被工作区夹着挪过时，按挪动量补回来（没挪则逐位不变）
        return (p + i - ox, p + i - oy, w - 1.0 - 2 * i, h - 1.0 - 2 * i)

    def _stroke(self, g, x, y, w, h, argb_val, width=3.0):
        """主边框：SourceCopy 硬写，不和光晕二次混合。
        否则 0.34 alpha 的线叠在光晕上，预乘 8bit 量化会把颜色顶偏 3/255。
        width：1.0 是原来的细线；常驻跟随框传 2.5，深色桌面上才看得出是个框。"""
        p = rr_path(g, x, y, w, h, RADIUS)
        gp().GdipSetCompositingMode(g, 1)        # CompositingModeSourceCopy
        gp().GdipDrawPath(g, pen(argb_val, width), p)
        gp().GdipSetCompositingMode(g, 0)        # 回到 SourceOver
        gp().GdipDeletePath(p)

    def _info_overlay(self, g, x, y, w, h, st, now, alpha):
        """左上牌 + 右下 meta。懒加载 hud_皮肤（它反向 import 本模块，顶层 import 会成环）。

        字段只写事件里真有的：verb / title 来自 start 行；耗时在 ok/err 用回执的 ms，
        未结束就用「从 t_state 起走到现在」——没有的字段不画，不拿 0 冒充。
        """
        try:
            import hud_皮肤 as SK
        except Exception as e:
            log("skin_import_failed %r" % e)
            return
        info = {"verb": self.m.verb, "title": self.m.title}
        if st in ("ok", "err"):
            if isinstance(self.m.ms, (int, float)):
                info["ms"] = self.m.ms
        else:
            info["ms"] = max(0.0, (now - self.t_state) * 1000.0)
        vis = st if st in ("ok", "err", "scan") else "scan"
        try:
            SK.overlay(g, (x, y, w, h), info, vis, alpha)
        except Exception as e:
            log("skin_overlay_error %r" % e)

    def _corners(self, g, x, y, w, h, col, alpha, lw=5.0):
        """四角 L 形粗括号（B 方案）：叠在 1px 细框上做视觉重音。

        只画 8 段短线，不碰框内内容；SCALE 不参与（这里是设备像素，与 _stroke 同口径）。
        SourceCopy 硬写：细框已经画过一次，二次 SourceOver 会把角上的亮度顶高。
        """
        if alpha <= 0.02 or w < 24 or h < 24:
            return
        ln = min(34.0, min(w, h) * 0.25)
        a = argb(int(255 * min(1.0, alpha)), col)
        pn = pen(a, lw)
        L, T = x + 1.0, y + 1.0
        R, B = x + w - 1.0, y + h - 1.0
        segs = ((L, T, L + ln, T), (L, T, L, T + ln),
                (R - ln, T, R, T), (R, T, R, T + ln),
                (L, B, L + ln, B), (L, B - ln, L, B),
                (R - ln, B, R, B), (R, B - ln, R, B))
        gp().GdipSetCompositingMode(g, 1)
        for x0, y0, x1, y1 in segs:
            gp().GdipDrawLine(g, pn,
                              ctypes.c_float(x0), ctypes.c_float(y0),
                              ctypes.c_float(x1), ctypes.c_float(y1))
        gp().GdipSetCompositingMode(g, 0)

    def _paint(self, g, now, alpha):
        x, y, w, h = self._frame_box()
        col = self.m.border_color()      # 三态的真边框色（变异档从这里改，才算改到真实现）
        st = self.state
        if st == "scan":
            self._glow(g, x, y, w, h, col, 0.55 * alpha)
            self._stroke(g, x, y, w, h, argb(0.34 * 255 * alpha, col), 1.2)
            self._flow(g, x, y, w, h, now, alpha, col)
        elif st == "ok":
            k = 1.0 + 0.5 * max(0.0, 1.0 - (now - self.t_state) / OK_FLASH)
            k = min(1.5, k)
            self._glow(g, x, y, w, h, col, 0.6 * alpha)
            self._stroke(g, x, y, w, h, argb(255 * alpha, bright(col, k)), 1.6)
            self._pulses(g, now, alpha)
        elif st == "err":
            k = 1.0 + 0.28 * max(0.0, 1.0 - (now - self.t_state) / ERR_FLASH)
            self._glow(g, x, y, w, h, col, 0.62 * alpha * min(1.28, k))
            self._stroke(g, x, y, w, h, argb(255 * alpha, bright(col, k)), 1.6)
            self._cross(g, alpha)
        else:
            # unknown（end 到了却没有 state）：不是真、也不是假 —— 不画对勾、不画叉，
            # 只用中性色描一圈（fix-8 C2：不知道不许看起来像过了、也不许像失败了）。
            # 常驻跟随框走这一支：线要粗、要不透明，否则深色桌面上一根 1px 半透明线等于没有。
            lw = 2.5 if getattr(self, "persist_on", False) else 1.2
            la = 255 if getattr(self, "persist_on", False) else int(0.55 * 255)
            self._glow(g, x, y, w, h, col, 0.5 * alpha)
            self._stroke(g, x, y, w, h, argb(la * alpha, col), lw)
        # 2026-12-14 她定（原话：「A，不要四个角，要有流动加载效果，要美观好看」）：
        # 四角粗括号撤掉，换成左上实心牌（动词｜窗口名 + ✓/✗）与右下 meta（耗时）。
        # 信息层复用 hud_皮肤.overlay，和预览稿同一份实现；框线仍由本类画。
        self._info_overlay(g, x, y, w, h, st, now, alpha)
        self._progress(g, x, y, w, h, alpha)
        if CAP_ON:
            self._capsule(g, x, y, w, h, alpha)

    def _glow(self, g, x, y, w, h, hexcolor, strength):
        """软光晕：几层越来越宽、越来越淡的描边（近似 box-shadow blur）。

        2026-12-14（她选 B 方案「玻璃全框」）：外圈再补一层 26px / alpha 0.045，
        让框在浅色壁纸上也有「浮起来」的投影感；内三层系数不动，避免框边发糊。
        """
        for width, k in ((3.0, 0.20), (6.0, 0.13), (10.0, 0.08), (16.0, 0.05),
                         (26.0, 0.045)):
            p = rr_path(g, x, y, w, h, RADIUS)
            gp().GdipDrawPath(g, pen(argb(255 * strength * k, hexcolor), width), p)
            gp().GdipDeletePath(p)

    def _flow(self, g, x, y, w, h, now, alpha, col=None):
        """一道弧长 = 周长 21% 的流光，2.1s 一圈，头亮尾隐。"""
        col = col or TOKENS["accent"]
        pts = rr_points(w, h, RADIUS, x, y)
        total = pts[-1][2] or 1.0
        lo = FLOW_FRAC * total
        phase = ((now - self.t_state) / FLOW_PERIOD) % 1.0
        s0 = phase * total
        # 按弧长取点
        idx = [0]

        def at(s):
            s = s % total
            while idx[0] < len(pts) - 1 and pts[idx[0]][2] < s:
                idx[0] += 1
            i = idx[0]
            if i == 0:
                return pts[0][0], pts[0][1]
            a0, a1 = pts[i - 1], pts[i]
            span = a1[2] - a0[2]
            t = 0.0 if span <= 0 else (s - a0[2]) / span
            return (a0[0] + (a1[0] - a0[0]) * t, a0[1] + (a1[1] - a0[1]) * t)

        N = 48
        prev = at(s0)
        seg = []
        for i in range(1, N + 1):
            cur = at(s0 + lo * i / N)
            seg.append((prev, cur, i / float(N)))
            prev = cur
        # ① 外层晕：用「宽笔 + 低 alpha」近似 blur≈11，垫在光带外面
        for p0, p1, k in seg:
            a_halo = 255 * alpha * (0.06 + 0.94 * (k ** 1.7)) * 0.30
            gp().GdipDrawLine(g, pen(argb(a_halo, col), 11.0),
                              ctypes.c_float(p0[0]), ctypes.c_float(p0[1]),
                              ctypes.c_float(p1[0]), ctypes.c_float(p1[1]))
        # ② 光带本体：头亮尾隐，峰值 alpha 1.0、宽 2.5
        for p0, p1, k in seg:
            head = k ** 1.7
            a = 255 * alpha * (0.06 + 0.94 * head)
            gp().GdipDrawLine(g, pen(argb(a, col), 2.5),
                              ctypes.c_float(p0[0]), ctypes.c_float(p0[1]),
                              ctypes.c_float(p1[0]), ctypes.c_float(p1[1]))
        # 头灯
        hx, hy = at(s0 + lo)
        gp().GdipFillEllipse(g, brush(argb(255 * alpha, col)),
                             ctypes.c_float(hx - 2.5), ctypes.c_float(hy - 2.5),
                             ctypes.c_float(5.0), ctypes.c_float(5.0))

    def _pulses(self, g, now, alpha):
        p = self.land_local()
        if not p:
            return                       # 没有 at 就不画落点（不拿窗口中心凑）
        cx, cy = p
        t = now - self.t_state
        for i in range(3):
            ph = ((t - i * PULSE_STAGGER) / PULSE_PERIOD)
            if ph < 0:
                continue
            ph = ph % 1.0
            k = ease_out(ph)
            r = 12.9 * (PULSE_SCALE0 + (PULSE_SCALE1 - PULSE_SCALE0) * k)
            a = 0.95 * ((1.0 - k) ** 0.8) * alpha
            gp().GdipDrawEllipse(g, pen(argb(255 * a, TOKENS["accent"]), 2.2),
                                 ctypes.c_float(cx - r), ctypes.c_float(cy - r),
                                 ctypes.c_float(2 * r), ctypes.c_float(2 * r))
        # 中心 5px 白点（带一点 accent 光晕）
        gp().GdipFillEllipse(g, brush(argb(70 * alpha, TOKENS["accent"])),
                             ctypes.c_float(cx - 6.0), ctypes.c_float(cy - 6.0),
                             ctypes.c_float(12.0), ctypes.c_float(12.0))
        gp().GdipFillEllipse(g, brush(argb(255 * alpha, "#ffffff")),
                             ctypes.c_float(cx - 2.5), ctypes.c_float(cy - 2.5),
                             ctypes.c_float(5.0), ctypes.c_float(5.0))

    def _cross(self, g, alpha):
        p = self.land_local()
        if not p:
            return                       # 没有 at 就不画叉（不拿窗口中心凑）
        cx, cy = p
        d = 30.0 / 2.0
        r = d / math.sqrt(2.0)
        for sx, sy in ((1, 1), (1, -1)):
            gp().GdipDrawLine(g, pen(argb(255 * alpha, TOKENS["err"]), 3.0),
                              ctypes.c_float(cx - r * sx), ctypes.c_float(cy - r * sy),
                              ctypes.c_float(cx + r * sx), ctypes.c_float(cy + r * sy))
        # 6px 白点：事件里有 origin 就画在原点；没有就画在落点上（并照实说，不当它是原点）
        op = self.origin_local() or (cx, cy)
        gp().GdipFillEllipse(g, brush(argb(255 * alpha, "#ffffff")),
                             ctypes.c_float(op[0] - 3.0), ctypes.c_float(op[1] - 3.0),
                             ctypes.c_float(6.0), ctypes.c_float(6.0))

    def _progress(self, g, x, y, w, h, alpha):
        """边框内侧 2px 短线 = 已过关卡/总关卡（一格一关，不画百分比）。"""
        pr = self.m.progress
        if not pr or not pr[1]:
            return
        done, total = pr
        total = int(total)
        done = max(0, min(int(done), total))
        if total <= 0 or done <= 0:
            return
        inset = 10.0
        span = max(0.0, w - 2 * inset)
        gap = 3.0 if total > 1 else 0.0
        cell = max(1.0, (span - gap * (total - 1)) / float(total))
        col = argb(255 * alpha, self.m.border_color())
        # 2026-12-14 美观修：先铺整条暗轨道（含未过关），再点亮已过关。
        # 原来只画 done 格，读者看不出「总共几关、还剩几关」；轨道用 hairline
        # 低透明度，不抢亮格的对比（t03/t08 只量边框与亮格，不受影响）。
        # B 方案：线高 2.0→2.5，亮格先垫一层 6px 低 alpha 辉光，贴近顶部进度条质感。
        track = argb(255 * alpha * 0.30, TOKENS["hairline"])
        for i in range(total):
            cx = x + inset + i * (cell + gap)
            gp().GdipFillRectangle(g, brush(track), ctypes.c_float(cx),
                                   ctypes.c_float(y + 3.75),
                                   ctypes.c_float(cell), ctypes.c_float(2.5))
        halo = argb(255 * alpha * 0.18, self.m.border_color())
        for i in range(done):
            cx = x + inset + i * (cell + gap)
            gp().GdipFillRectangle(g, brush(halo), ctypes.c_float(cx),
                                   ctypes.c_float(y + 2.0),
                                   ctypes.c_float(cell), ctypes.c_float(6.0))
            gp().GdipFillRectangle(g, brush(col), ctypes.c_float(cx),
                                   ctypes.c_float(y + 3.75),
                                   ctypes.c_float(cell), ctypes.c_float(2.5))

    def capsule_layout(self, g, x, y, w, h):
        """胶囊盒 + 文案。宽度上限 = 可绘制面宽（C1：任何 glyph 不许出画布）。

        `w` 是 _frame_box 给的框宽（= 窗宽 - 5），胶囊左沿在 x（外挂）或 x+CAP_INSIDE_DX（窗内），
        画布右沿在 x+w+3 ⇒ 可用面宽 avail = _avail_w(rect, cap_inside)（与几何层同一口径，
        fix-11 C1：后者含最小画布宽度）；这里只负责定盒与上下位置。
        """
        avail = self._avail_w(self.rect, self.cap_inside) if self.rect else float(w)
        plan = self._cap_plan(g, avail)
        self._last_plan = plan
        cw, ch = plan["cw"], plan["ch"]
        th = float(self.rect[3] - self.rect[1])     # 窗口在窗内坐标里的高度
        if self.cap_inside:
            # 贴底/最大化：胶囊放窗口内侧底部左对齐（外面没地方了）
            return (x + CAP_INSIDE_DX, max(0.0, th - CAP_BOTTOM - ch), cw, ch), plan["head"], plan["meta"]
        return (x, th + CAP_GAP, cw, ch), plan["head"], plan["meta"]

    def _cap_plan(self, g, avail):
        """按可用面宽排胶囊（fix-8 D1，用户 2026-12-13 裁定，不许另立形态）。

        ① 单行优先：全文放得下就单行（0 级内边距优先，再 1 级）
        ② 目标名放不下 → 中段省略（首尾各 ≥4 显示宽度单位 + 「…」）；动词 / 三态字 /
           用时 ms 三项永不省略（`_one_row_plan`）
        ③ 仍放不下 → 只缩到「1 字目标」（D1.2 的下限形态）；连它都放不下才换两行
        ④ 两行：行1「动词 · 目标名」/ 行2「三态字 · 用时 ms」，附加段有地方才加
        ⑤ 极端窄：按行堆「动词 / 目标名 / 三态字 · 用时 ms」，行数 1..4 随需要增减，
           降级只记一行 capsule_degraded（事件流全文照旧可读）。每行处置不同：
           · 动词 / 有名字的目标名：放不下就前缀 +「…」（只砍尾巴）
           · 无目标名：固定画「——」，退也只退成「—」，绝不成裸「…」
           · 用时：「29ms」是原子，永不逐字截断。梯度 = ①「三态字 · 用时 29ms」整行
             → ② 丢标签「用时」→「三态字 · 29ms」→ ③ 整体换行：「三态字」一行、
             「29ms」独占一行；连原子都放不下时收掉内边距整行保留（宁可贴边，
             也不许「数字有、单位没了」）
        单行/两行由实测宽度 need1 决定，并带 CAP_MODE_HYST 滞回：进入两行要
        avail < need1，退回单行要 avail > need1×(1+8%)，同一 trace 内模式有粘性。
        """
        f = self.capsule_fields()
        head, meta = self.capsule_parts()
        px = 12.0 * SCALE
        lh = px * CAP_ROW_LH
        plan = {"avail": avail, "head": head, "meta": meta, "px": px, "lh": lh,
                "text": head + ((" ｜ " + meta) if meta else "")}
        one = self._one_row_plan(g, f, avail, px, head, meta)
        need1 = self._need_one_min(g, f, px)
        plan["need1"] = need1
        mode = self._cap_mode
        if mode == "two":
            # 退回单行必须比进入两行的阈值宽 8%，单帧宽度抖动不会来回切（D1.3）
            if one is not None and avail > need1 * (1.0 + CAP_MODE_HYST):
                mode = "one"
        elif one is None:
            mode = "two"
        if mode != self._cap_mode:
            self._cap_mode = mode
            self._cap_switches += 1
        plan["mode_switches"] = self._cap_switches
        if mode == "one" and one is not None:
            plan.update(one)
            return plan
        pad_l, pad_r = CAP_PAD_L1, CAP_PAD_R1
        room = avail - pad_l - pad_r
        core2 = "%s · %s" % (f["state"], f["ms"])
        w2, segs2 = self._segs_w(g, [(core2, True, "col")], px)
        for ex in f["aux"]:      # 附加段（层级/闸门/落点/why）：放不下就不加
            if not ex:
                continue
            aw, asegs = self._segs_w(g, [(" ｜ ", False, "ink3"), (ex, False, "ink3")], px)
            if w2 + aw <= room:
                segs2 = segs2 + asegs
                w2 += aw
        r1 = "%s · 目标 %s" % (f["verb"], f["target"])
        w1, segs1 = self._segs_w(g, [(r1, True, "col")], px)
        ch2 = CAP_H + lh
        if w1 <= room and w2 <= room:
            plan.update({"mode": "two", "cw": pad_l + max(w1, w2) + pad_r, "ch": ch2,
                         "pad_l": pad_l, "pad_r": pad_r, "rows": [segs1, segs2]})
            return plan
        if w2 <= room:
            fixed, _ = measure(g, "%s · 目标 " % f["verb"], px, True)
            tgt = self._fit_target(g, f["target"], room - fixed, px, True)
            if tgt is not None:
                w1, segs1 = self._segs_w(g, [(("%s · 目标 %s" % (f["verb"], tgt)), True, "col")], px)
                if w1 <= room:
                    plan.update({"mode": "two_ellipsis",
                                 "cw": pad_l + max(w1, w2) + pad_r, "ch": ch2,
                                 "pad_l": pad_l, "pad_r": pad_r, "rows": [segs1, segs2]})
                    return plan
        # ⑤ 极端窄：按行堆（用户 2026-12-13 裁定「任何要素不许 0 px」+「单位不可截断」）
        #    ①动词 ②目标名（无则 ——）③三态字 · 用时 ms。
        #    用时是原子（「29ms」整体），梯度：整行 → 丢标签 → 整体换行；绝不逐字截断。
        unit = self._ms_atom(f["ms"])
        unit_w = measure(g, unit, px, False)[0]
        if unit_w > room and unit_w <= avail:
            # 连 1 级内边距都放不下这一个原子：收掉内边距，保证原子整行落在画布内
            pad_l, pad_r = 0.0, 0.0
            room = avail
        cand = [(f["verb"], True, False)]
        tgt = f["target"] or "——"
        if tgt == "——":
            cand.append((self._fit_dash(g, room, px), False, True))   # 无目标：—/——，不是「…」
        else:
            cand.append((tgt, False, False))
        head2 = "%s · %s" % (f["state"], f["ms"])
        mid2 = "%s · %s" % (f["state"], unit)
        has_num = (unit != "—")      # 没有 ms 时「用时 —」本身就是整块，丢了标签只剩零信息
        if measure(g, head2, px, True)[0] <= room:
            cand.append((head2, True, False))          # ① 标签 + 单位整体
        elif has_num and measure(g, mid2, px, True)[0] <= room:
            cand.append((mid2, True, False))           # ② 丢标签，只留「29ms」
        else:
            cand.append((f["state"], True, False))     # ③ 整体换行
            cand.append((unit if has_num else f["ms"], False, True))   # 原子行：不截断
        d_rows, d_ws = [], []
        for text, bold, atomic in cand:
            if atomic:
                rw, rsegs = self._segs_w(g, [(text, bold, "col")], px)
                d_rows.append(rsegs)
                d_ws.append(rw)
                continue
            segs = self._fit_row(g, text, room, px, bold)
            if segs is None:
                continue
            rw, rsegs = self._segs_w(g, segs, px)
            d_rows.append(rsegs)
            d_ws.append(rw)
        if not d_rows:      # 面宽比一个字形还窄：没有可落笔的地方（仅留空盒）
            d_rows, d_ws = [[]], [0.0]
        cw = min(pad_l + max(d_ws) + pad_r, avail)
        ch = CAP_H + lh * (len(d_rows) - 1)
        if not self._degraded_logged:
            self._degraded_logged = True
            log("capsule_degraded=true reason=too_narrow w=%.0f cw=%.0f rows=%d need=%.0f trace=%s text=%r"
                % (avail, cw, len(d_rows), pad_l + max(d_ws) + pad_r, self.m.trace, plan["text"]))
        plan.update({"mode": "degraded", "cw": cw, "ch": ch,
                     "pad_l": pad_l, "pad_r": pad_r, "rows": d_rows})
        return plan

    def _one_row_plan(self, g, f, avail, px, head_full, meta_full):
        """单行排版（D1.1）：从 capsule_parts 的文案出发，只缩目标名，四要素恒不省。

        顺序：原样（0 级内边距）→ 原样（1 级）→ 丢末尾的闸门 / 落点（有就丢）→
        丢 why/retry（不是四要素）→ 目标名中段省略 → 目标名前缀（最短 1 字）。
        返回 plan 片段；连「1 字目标」都放不下时返回 None —— 只有这时才允许换两行。
        文案为空（判据 5 的「空胶囊」）就只留内边距几何，和原件一致。
        """
        sep = " ｜ "
        sep_w, _ = measure(g, sep, px, False)
        if not head_full and not meta_full:
            return {"mode": "one_empty", "cw": CAP_PAD_L0 + CAP_PAD_R0, "ch": CAP_H,
                    "pad_l": CAP_PAD_L0, "pad_r": CAP_PAD_R0, "rows": [],
                    "head_disp": "", "meta_disp": "", "target_disp": ""}
        core = "%s · %s" % (f["state"], f["verb"])
        if f["state"] == "真" and f["progress"]:
            core += " · %d/%d" % (f["progress"][0], f["progress"][1])
        heads = [head_full]
        if head_full != core:
            heads.append(core)          # 先丢 why/retry（不是四要素），不缩四要素
        toks = meta_full.split(sep) if meta_full else []
        variants = [toks]
        no_gate = [t for t in toks if not t.startswith("闸门")]
        if no_gate != toks:
            variants.append(no_gate)
        core_toks = [t for t in no_gate
                     if not (t.startswith("落点") or t.startswith("原点"))]
        if core_toks != no_gate:
            variants.append(core_toks)
        for pad_l, pad_r in ((CAP_PAD_L0, CAP_PAD_R0), (CAP_PAD_L1, CAP_PAD_R1)):
            base = avail - pad_l - pad_r
            for hd in heads:
                w_h, _ = measure(g, hd, px, True)
                for tk in variants:
                    ti = -1
                    for i, t in enumerate(tk):
                        if t.startswith("目标 "):
                            ti = i
                            break
                    if ti < 0:
                        meta = sep.join(tk)
                        w_m = measure(g, meta, px, False)[0] if meta else 0.0
                        cw = pad_l + w_h + (sep_w if meta else 0.0) + w_m + pad_r
                        if cw <= avail + 0.01:
                            return {"mode": "one", "cw": cw, "ch": CAP_H,
                                    "pad_l": pad_l, "pad_r": pad_r, "rows": [],
                                    "head_disp": hd, "meta_disp": meta,
                                    "target_disp": ""}
                        continue
                    rest = sep.join([t for i, t in enumerate(tk) if i != ti])
                    rest_w = measure(g, rest, px, False)[0] if rest else 0.0
                    room = base - w_h - sep_w - rest_w - (sep_w if rest else 0.0)
                    tgt_full = tk[ti][len("目标 "):]
                    tgt = self._fit_target(g, tgt_full, room, px, False)
                    if tgt is None:
                        continue
                    tk2 = list(tk)
                    tk2[ti] = "目标 " + tgt
                    meta = sep.join(tk2)
                    w_m, _ = measure(g, meta, px, False)
                    cw = pad_l + w_h + sep_w + w_m + pad_r
                    if cw <= avail + 0.01:
                        return {"mode": "one" if tgt == tgt_full else "one_ellipsis",
                                "cw": cw, "ch": CAP_H, "pad_l": pad_l, "pad_r": pad_r,
                                "rows": [], "head_disp": hd, "meta_disp": meta,
                                "target_disp": tgt}
        return None

    def _fit_row(self, g, text, room, px, bold=False):
        """一行按面宽裁（⑤ 堆行档）：整行放得下就整行，放不下就「前缀 + …」。

        只砍这一行的尾巴，绝不让整行消失（判据 4 要求动词 / 目标名 / 三态字 / 用时
        四要素在任何面宽下都有笔画）。连 1 个字都放不下才返回 None —— 那意味面宽
        比一个字形还窄，物理上没有落笔处。
        """
        if room <= 0 or not text:
            return None
        wd, _ = measure(g, text, px, bold)
        if wd <= room:
            return [(text, bold, "col")]
        ell = "…"
        for keep in range(len(text) - 1, 0, -1):
            cand = text[:keep] + ell
            w2, _ = measure(g, cand, px, bold)
            if w2 <= room:
                return [(cand, bold, "col")]
        cand = text[:1]
        if measure(g, cand, px, bold)[0] <= room:
            return [(cand, bold, "col")]
        return None

    def _ms_atom(self, ms):
        """「用时 29ms」→「29ms」；「用时 —」→「—」。

        fix-10：数字+单位是一个不可切分的原子（29ms / 1.2s），窄档只许整块丢标签或
        整行换行，不许按字符回退成「用时 29…」或「29」（单位没了）。
        """
        s = (ms or "").strip()
        if s.startswith("用时"):
            s = s[len("用时"):].strip()
        return s or "—"

    def _fit_dash(self, g, room, px):
        """无目标名的占位：优先整对「——」，窄到放不下退一个「—」，绝不成裸「…」。"""
        for s in ("——", "—"):
            if measure(g, s, px, False)[0] <= room:
                return s
        return "—"      # 连一个破折都放不下（物理下限）：宁可贴边也不换「…」

    def _fit_target(self, g, text, room, px, bold=False):
        """在 room 宽度内给目标名选显示串：全文 → 中段省略 → 前缀（最短 1 字）。

        第三档是 D1.2 的「1 字目标」下限形态：短目标（不足 8 个显示单位）本来就没法
        「首尾各 4」，中段省略也省不出宽（省 1 字 + 加「…」≈ 不退），此时按前缀逐字缩，
        缩到 1 字仍放不下才返回 None（＝允许换两行）。
        """
        if room <= 0:
            return None
        wd, _ = measure(g, text, px, bold)
        if wd <= room:
            return text
        e = self._mid_ellipsis(g, text, room, px, bold)
        if e is not None:
            return e
        for keep in range(len(text) - 1, 0, -1):
            cand = text[:keep]
            w, _ = measure(g, cand, px, bold)
            if w <= room:
                return cand
        return None

    def _need_one_min(self, g, f, px):
        """换两行的门槛：实测「动词 + 1 字目标 + 三态字 + 用时」+ 1 级内边距（D1.2）。

        用同一份字形度量算，不写死像素；只有 avail < 这个值才允许换两行。
        """
        sep_w, _ = measure(g, " ｜ ", px, False)
        core = "%s · %s" % (f["state"], f["verb"])
        if f["state"] == "真" and f["progress"]:
            core += " · %d/%d" % (f["progress"][0], f["progress"][1])
        w = measure(g, core, px, True)[0] + sep_w
        w += measure(g, "目标 ", px, False)[0]
        w += measure(g, (f["target"] or "—")[:1], px, False)[0]
        w += sep_w + measure(g, f["ms"], px, False)[0]
        return CAP_PAD_L1 + w + CAP_PAD_R1

    def _disp_units(self, s):
        """显示宽度单位：全角/宽字符算 2，其余算 1（中段省略的「首尾各 ≥4」按这个算）。"""
        return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)

    def _keep_units(self, s, units, from_end=False):
        """从 s 的头/尾起攒够 ≥units 个显示单位（含跨过边界的那个字），返回那一截。"""
        got = 0
        i = 0
        it = reversed(s) if from_end else iter(s)
        for ch in it:
            got += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            i += 1
            if got >= units:
                break
        if from_end:
            return s[len(s) - i:] if i else ""
        return s[:i]

    def _segs_w(self, g, segs, px):
        """[(text, bold, kind)] → (总宽, [(text, bold, kind, w)])。"""
        tot = 0.0
        out = []
        for t, bold, kind in segs:
            wd, _ = measure(g, t, px, bold)
            out.append((t, bold, kind, wd))
            tot += wd
        return tot, out

    def _mid_ellipsis(self, g, text, max_w, px, bold=False):
        """目标名中段省略：首尾各留 ≥4 个显示宽度单位 + 「…」，放不下返回 None。

        fix-8 D1.1：上一版按字符 60/40 切、且能退到只剩「…」，短目标在窄面上会
        一个字都不剩。现在两端都有下限；连下限都放不下就返回 None，交给调用方
        决定是「1 字目标」还是换两行。
        """
        wd, _ = measure(g, text, px, bold)
        if wd <= max_w:
            return text
        key = (text, round(max_w, 1), round(px, 2), bool(bold))
        if key in self._ell_cache:
            return self._ell_cache[key]
        out = None
        n = len(text)
        for keep in range(n - 1, 1, -1):
            hn = max(4, int(round(keep * 0.6)))
            tn = keep - hn
            if tn < 4:
                tn = 4
                hn = keep - tn
            if hn < 4:
                break
            cand = self._keep_units(text, hn) + "…" + self._keep_units(text, tn, True)
            w, _ = measure(g, cand, px, bold)
            if w <= max_w:
                out = cand
                break
        self._ell_cache[key] = out
        return out

    def capsule_fields(self):
        """胶囊的原子字段：单行文案与两行/降级排版共用这一份来源（不许两处各拼一遍）。

        2026-12-13（fix-8 C2，她的口径「没有就明说没有」）：四个格子
        （层级 / 闸门 / 落点 / 用时）在任何状态下都占位，取不到就写字面「无」——
        不再整段省略（省略等于让读者猜「是没给，还是没测」）。
        三态字只用 待判 / 真 / 假 / 不知道：end 到了但 state 缺席不是「假」。
        """
        m = self.m
        st = self.state
        if st == "scan":
            word, why, retry, prog = "待判", "", "", None
        elif st == "ok":
            word, why, retry, prog = "真", "", "", m.progress
        elif st == "unknown":
            # state 缺席：不是真、也不是假。这里没有失败，所以不打失败理由。
            word, why, retry, prog = "不知道", "", "", None
        else:
            word, why, retry, prog = "假", _clip(m.reason_text()), m.retry_text(), None
        if isinstance(m.ms, (int, float)):
            ms = "用时 %dms" % int(round(m.ms))
        else:
            ms = "用时 无"
        layer = "层级 %s" % m.layer if m.layer else "层级 无"
        if m.at:
            at = "落点 %d, %d" % (int(m.at[0]), int(m.at[1]))
        elif m.origin:
            at = "原点 %d, %d" % (int(m.origin[0]), int(m.origin[1]))
        else:
            at = "落点 无"
        gate = "闸门 无"
        gv = m.gate_verdict
        # 2026-12-12（review-2 C4）：闸门只在真给了有信息量的值时才算「有结论」；
        # 没有结论也占位写「闸门 无」，不再是整段消失。
        if gv is not None:
            gv = str(gv).strip()
            if gv.lower() not in GATE_NOISE:
                gate = "闸门 %s" % gv
                gms = m.gate.get("ms") if isinstance(m.gate, dict) else None
                if isinstance(gms, (int, float)) and not isinstance(gms, bool):
                    gate += " %dms" % int(round(gms))
        return {"state": word, "verb": m.verb or "?", "why": why, "retry": retry,
                "progress": prog, "target": m.title or "——", "ms": ms,
                "layer": layer, "at": at, "gate": gate,
                # 两行档往第二行后面补的附加段（放得下才加）；四格已在 meta 里，不重复
                "aux": [x for x in (layer, gate, at, why) if x]}

    def capsule_parts(self):
        """胶囊文案：动词、目标名、三态字、用时 ms 四样必须在（判据 4）。

        - 三态字只按回执判：end 没到 = 待判；state 真 = 真；state 假 = 假；
          end 到了却没有 state = 不知道（不知道 ≠ 假，不许画成失败）。
          失败原因只认回执里的 why / state，不自造理由（reason_text 就是这套口径）。
        - 目标名没有就写「——」，绝不拿标题猜一个填上。
        - 用时按回执的 ms 原值（整数毫秒）；没有 ms 就写「无」，不拿本地计时凑。
        - 层级 / 闸门 / 落点 / 用时四格恒在：没有就写「无」（fix-8 C2）。
        """
        f = self.capsule_fields()
        head = "%s · %s" % (f["state"], f["verb"])
        if f["state"] == "真":
            if f["progress"]:
                head += " · %d/%d" % (f["progress"][0], f["progress"][1])
        elif f["state"] == "假":
            head += " · " + f["why"]
            if f["retry"]:
                head += " · " + f["retry"]
        bits = ["目标 %s" % f["target"], f["layer"], f["gate"], f["at"], f["ms"]]
        return head, " ｜ ".join(bits)

    def _canvas_box(self):
        """画布尺寸 (W, H)：draw() 里用真 DIB；离屏探针没走 draw()，就从 geometry 反推。"""
        if self._canvas:
            return self._canvas
        if self.rect:
            gx = self.geometry(self.rect)
            return (float(gx[2] - gx[0]), float(gx[3] - gx[1]))
        return (0.0, 0.0)

    def _glyph_overflow(self, g, plan, cx, cw_canv):
        """排版右沿 − 画布右沿（>0 = 有 glyph 会落在画布外）。

        fix-11 C1 的读数来源：按**实际会画的串**累加宽度（rows 用 seg 自带的 sw，
        单行用 head_disp + 「 ｜ 」 + meta_disp 的实测宽），取盒右沿与之的较大者。
        盒宽本身已被 avail 夹住，所以这个数只会在「字形比盒宽」时才 >0 —— 那正是
        原来「用时 Nms 出窗」的形态。
        """
        pad_l = float(plan.get("pad_l") or 0.0)
        right = float(cx) + float(plan.get("cw") or 0.0)
        px = 12.0 * SCALE
        rows = plan.get("rows") or []
        if rows:
            for segs in rows:
                sx = float(cx) + pad_l
                for seg in segs:
                    sx += float(seg[3]) if len(seg) >= 4 else 0.0
                right = max(right, sx)
        else:
            head = plan.get("head_disp") or plan.get("head") or ""
            meta = plan["meta_disp"] if "meta_disp" in plan else (plan.get("meta") or "")
            sx = float(cx) + pad_l + measure(g, head, px, True)[0]
            if meta:
                sx += measure(g, " ｜ ", px, False)[0] + measure(g, meta, px, False)[0]
            right = max(right, sx)
        return max(0.0, right - float(cw_canv))

    def _capsule(self, g, x, y, w, h, alpha):
        (cx, cy, cw, ch), head, meta = self.capsule_layout(g, x, y, w, h)
        plan = self._last_plan or {}
        # ── fix-11 C1 第二道硬夹：所有 glyph 的绘制矩形都裁在画布内 ──────────────
        # 第一道（最小画布宽度）已经让「原子比画布宽」不可能发生；这一道是最后一道保险：
        # 真出界时宁可少画一截，也不许把笔画画到 DIB 外面（LayeredWindow 会直接丢掉）。
        # 夹 ≠ 不画：四要素的绘制起点都在可用面内，夹完后 ink 仍 >0（探针逐要素验）。
        cw_canv, ch_canv = self._canvas_box()
        if cw_canv > 0 and ch_canv > 0:
            gp().GdipSetClipRect(g, ctypes.byref(RectF(0.0, 0.0, cw_canv, ch_canv)), 0)
            self.overflow_px = self._glyph_overflow(g, plan, cx, cw_canv)
            if self.overflow_px > 0.5 and (not self._clamped_logged
                                           or self.overflow_px > self._clamp_px + 1.0):
                self._clamp_px = self.overflow_px
                self._clamped_logged = True
                log("capsule_clamped=true overflow_px=%.1f canvas=%.0fx%.0f cw=%.1f "
                    "pad_l=%.1f rows=%d trace=%s"
                    % (self.overflow_px, cw_canv, ch_canv, float(plan.get("cw") or 0.0),
                       float(plan.get("pad_l") or 0.0), len(plan.get("rows") or []),
                       self.m.trace))
        col = self.m.border_color()
        p = rr_path(g, cx, cy, cw, ch, ch / 2.0)
        # 2026-12-14 17:57 她截图问「怎么黄的红的一个叠着一个」：那三层是
        # ①金色 glow ②胶囊深底 + 状态色描边（这里）③框线本身。她 2026-12-13 的原话
        # 是「配一行无底色的小字」——胶囊不许有自己的底和边，只留字。
        # 所以这里不再 FillPath / DrawPath，只把路径删掉（圆点与文字照旧，靠对比读）。
        gp().GdipDeletePath(p)
        # 状态圆点加一圈同色光晕，三态一眼可辨（点本体位置/大小不变）
        gp().GdipFillEllipse(g, brush(argb(0.22 * 255 * alpha, col)),
                             ctypes.c_float(cx + 8), ctypes.c_float(cy + ch / 2 - 6),
                             ctypes.c_float(12.0), ctypes.c_float(12.0))
        gp().GdipFillEllipse(g, brush(argb(255 * alpha, col)),
                             ctypes.c_float(cx + 11), ctypes.c_float(cy + ch / 2 - 3),
                             ctypes.c_float(6.0), ctypes.c_float(6.0))
        px = 12.0 * SCALE
        pad_l = plan.get("pad_l", 11 + 6 + 7)
        # 压在内容上（贴底/最大化）时灰字读不清：meta 提亮，head 不降透明度
        mcol = bright(TOKENS["ink3"], 1.8) if self.cap_inside else TOKENS["ink3"]
        rows = plan.get("rows") or []
        if not rows:                 # 单行（fix-8 D1：目标名可能已被中段省略）
            # 逻辑全文在 head/meta（判据 4 读），实际画的是 *_disp（不越画布）
            head = plan.get("head_disp") or head
            meta = plan["meta_disp"] if "meta_disp" in plan else meta
            base = cy + (ch - px * 1.35) / 2.0
            draw_text(g, head, cx + pad_l, base, px, col, 255 * alpha, True)
            if meta:
                wd_h, _ = measure(g, head, px, True)
                sep_w, _ = measure(g, " ｜ ", px, False)
                draw_text(g, meta, cx + pad_l + wd_h + sep_w, base, px, mcol, 255 * alpha, False)
            if cw_canv > 0:
                gp().GdipResetClip(g)
            return
        lh = plan.get("lh") or px * CAP_ROW_LH
        top = cy + (ch - lh * len(rows)) / 2.0
        for i, segs in enumerate(rows):
            ry = top + i * lh + (lh - px * 1.35) / 2.0
            sx = cx + pad_l
            for text, bold, kind, sw in segs:
                draw_text(g, text, sx, ry, px, col if kind == "col" else mcol,
                          255 * alpha, bold)
                sx += sw
        if cw_canv > 0:
            gp().GdipResetClip(g)

    # ── 一步推进 ──────────────────────────────────────────────────────────
    def step(self, now):
        """返回 False 表示该撤了。"""
        if self.dead:
            return False
        if self.m.ev_end is not None and self.t_end is None:
            self.mark_end(now)
        if self.expired(now):
            return False
        if self.win is not None and self.t_fade is None and int(now * 1000) % 500 < 34:
            self.win.topmost()
        return True


# ── 主编排 ──────────────────────────────────────────────────────────────────
STALL_AFTER = 2.0        # 事件流静默超过这么久 → 挂「断流」标记（30fps 下不会误报）
STALL_BADGE_H = 30       # 断流标记的高度（逻辑像素，乘 SCALE）
# 2026-12-14 17:52 她答「不要了」：断流标记整个不画。原因（实测）：事件流一空闲就
# `stream_stalled quiet=2.0s`，标记挂 1.5s 再撤、两秒后又挂，屏幕上就是 3.5 秒一轮的
# 「出现—消失」，她原话「右下角还是有闪来闪去」。日志与 stream_resumed 照旧写，
# 只是不画；要回归显式 HUD_BADGE=1。
BADGE_ON = os.environ.get("HUD_BADGE", "0") == "1"
# 2026-12-12（节点 9df89198）：断流胶囊本身也是「赖在屏幕上」的残影——它和框同属
# GagaHudFrame 类，静默时挂上去就再没人撤（实测静默 4 分钟后仍可见）。两条约束：
#   a) 只有真有框在等 end 时才挂（没有待判的框，断流对她没有意义）；
#   b) 挂上之后最多活 BADGE_TTL 秒，到点自己收；写入恢复的下一帧照旧立刻撤。
BADGE_TTL = 1.5          # 断流胶囊的寿命（秒，从挂上算）


# ── 全局状态条（B，2026-12-12 22:04 她的第二条）────────────────────────────
# 她的原话：「只要操做就有可视化」。status / verbs / verify / windows 这类动作没有可贴的
# 窗口，屏幕上什么都不显示，她认为那等于「没在干活」。这里补一条常驻一行：
#   脊髓正在操作 <窗口标题或动词> · <verb>
STATUS_H = 28.0          # 条高（她要求 ≤28）
STATUS_MAXW = 360.0      # 最宽（她要求 ≤360）
STATUS_MARGIN = 12.0     # 离可用桌面右下角的边距（不压任务栏）
# 2026-12-14 17:52 她「右下角还是有闪来闪去」：状态条不再为断流标记/框让位 ——
# 让位时 y 随 badge 挂撤、框进退而变，看着就是上下跳。默认钉死右下角；
# 要回到旧的堆叠避让算法显式 HUD_STATUS_AVOID=1。
STATUS_AVOID = os.environ.get("HUD_STATUS_AVOID", "0") == "1"
STATUS_HOLD = 1.5        # end 之后还留多久（她要求 1.5s；2026-12-14 再设计：完成态驻留见 STATUS_DONE_HOLD）
# 2026-12-14 再设计（她原话「可以做到视觉驻留或者能反馈完整信息吗」）：
# 完成回执到达后，状态条切换成「完成态」多行卡片（三态结论 / 动词·目标 / 用时·层级·闸门·落点），
# 驻留 STATUS_DONE_HOLD 秒再淡出——1.5s 太短读不完一行字。运行中仍是单行、≤28×360 老口径；
# 完成态才长高。HUD_STATUS_DONE_HOLD 可调（设 1.5 即回到旧行为，测试动态读常量不受影响）。
STATUS_DONE_HOLD = float(os.environ.get("HUD_STATUS_DONE_HOLD", "6.0"))
STATUS_FADE = 0.35       # 完成态淡出时长（与框同一口径，不硬切）
STATUS_DONE_H2 = 52.0    # 完成态两行高（逻辑像素；行1 结论+动词+目标，行2 用时/层级/闸门/落点）
STATUS_DONE_H3 = 70.0    # 完成态三行高（失败原因/重试独占第三行时才用）
STATUS_MAXLIFE = 30.0    # 收不到 end 的兜底寿命：只防永驻，不代表动作时长
STATUS_PADL = 11.0 + 6.0 + 7.0   # 圆点 + 间隙 + 文字左内边距（与胶囊同一口径）
STATUS_PADR = 16.0


class StatusBar(object):
    """右下角一行状态条：哪条 trace 在跑就显示哪条，end 后 STATUS_HOLD 收。

    并发只显示**最近开始**的那条，右边标 +N（N = 其余还在跑的条数）。
    颜色只取现有 token：底 = ink3 0.62、描边/圆点 = accent、字 = ink3 提亮（同文件里
    bright() 的老用法），不新增任何色值。窗口类仍是 GagaHudFrame（同一套分层窗）。
    """

    def __init__(self):
        self.win = None
        self.act = {}        # trace -> {"text", "t0", "t_end", "done"|None, "t_fade"|None}
        self.cur = ""
        self.n = 0
        self._sig = None     # 最近一次实绘的内容签名（文案/状态色/透明度档），变了才重画

    # ── 登记 / 收尾 ────────────────────────────────────────────────────
    def start(self, trace, text, now):
        rec = self.act.get(trace)
        if rec:
            rec["text"] = text          # 同名动作连发：刷新文字，不叠加
        else:
            self.act[trace] = {"text": text, "t0": now, "t_end": None,
                               "done": None, "t_fade": None}
        self.n += 1

    def finish(self, trace, now, done=None):
        """end（或强制收尾）到达。done = {"state","verb","target","ms",...} 时进完成态驻留；
        没有回执（断流/writer_dead/目标消失的强制 finish）仍走老口径 STATUS_HOLD 收。"""
        rec = self.act.get(trace)
        if rec is not None:
            rec["t_end"] = now
            rec["done"] = done

    def clear(self, why="manual"):
        self.act.clear()
        w = self.win
        self.win = None
        self.cur = ""
        self._sig = None
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
        return 1 if w is not None else 0

    # ── 每帧 ────────────────────────────────────────────────────────────
    def _pick(self, now):
        """挑要显示的那条：运行中优先（最近开始的），没有运行中才显示完成态驻留。

        过期口径（2026-12-14 再设计）：
          · 有完成回执（done）→ end 后驻留 STATUS_DONE_HOLD，再淡出 STATUS_FADE；
          · 无回执的强制 finish（断流/writer_dead/目标消失）→ 老口径 STATUS_HOLD 收；
          · 一直没 end → STATUS_MAXLIFE 兜底（防永驻，不代表动作时长）。
        """
        drop = []
        for k, v in self.act.items():
            te = v.get("t_end")
            if te is not None:
                if v.get("done") is not None:
                    if v.get("t_fade") is None and now - te >= STATUS_DONE_HOLD:
                        v["t_fade"] = te + STATUS_DONE_HOLD
                    if v.get("t_fade") is not None and now - v["t_fade"] >= STATUS_FADE:
                        drop.append(k)
                elif now - te > STATUS_HOLD:
                    drop.append(k)
            elif now - v["t0"] > STATUS_MAXLIFE:
                drop.append(k)
        for k in drop:
            self.act.pop(k, None)       # 按 trace 摘，不靠「全部清空」兜
        live = sorted(self.act.items(), key=lambda kv: kv[1]["t0"])
        if not live:
            return None, 0
        running = [(k, v) for k, v in live if v.get("t_end") is None]
        pool = running if running else live
        return pool[-1][1], max(0, len(live) - 1)

    def tick(self, now, badge_on=False, frame_rects=(), trace_rects=None):
        """badge_on / frame_rects：右下角避让读数（保留兼容）。
        trace_rects：{trace: (l,t,r,b)}（App 每帧传当前各框的 win_rect）。
        当前显示 trace 在映射里且矩形有效 → 信息胶囊跟随该框；否则回原右下角。"""
        rec, extra = self._pick(now)
        if rec is None:
            if self.win is not None:
                try:
                    self.win.destroy()
                except Exception:
                    pass
                self.win = None
            self.cur = ""
            self._sig = None
            return
        alpha = 1.0
        tf = rec.get("t_fade")
        if tf is not None:
            alpha = max(0.0, min(1.0, 1.0 - (now - tf) / STATUS_FADE))
        cur_trace = self._trace_of(rec)
        cur_rect = self._frame_rect_of(trace_rects, cur_trace)
        sig = (rec.get("done") is not None, rec["text"], extra,
               repr(rec.get("done")) if rec.get("done") else "",
               round(alpha, 2), bool(badge_on), tuple(frame_rects),
               cur_trace, cur_rect)
        if sig != self._sig or self.win is None:
            self._paint(rec, extra, alpha, badge_on, frame_rects,
                        trace_rects, cur_trace)
        else:
            self.win.topmost()

    # ── 跟随当前 trace 的框 ─────────────────────────────────────────────
    def _trace_of(self, rec):
        for k, v in self.act.items():
            if v is rec:
                return k
        return ""

    @staticmethod
    def _frame_rect_of(trace_rects, cur_trace):
        if not trace_rects or not cur_trace:
            return None
        try:
            r = trace_rects.get(cur_trace)
        except AttributeError:
            return None
        if not r:
            return None
        try:
            l, t, rr, bb = [int(round(float(v))) for v in r]
        except (TypeError, ValueError):
            return None
        if rr <= l or bb <= t:
            return None
        return (l, t, rr, bb)

    @staticmethod
    def _frame_position(w, h, frame_rect, work):
        """信息胶囊贴框：优先挂框底外 +8；底部放不下（框底距工作区底 < h+4）
        则进框内底部条带。水平左沿对齐框左沿，整体夹进 work。"""
        l, t, rr, bb = frame_rect
        wl, wt, wr, wb = work
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        x = int(round(l))
        x = max(int(wl), min(x, int(wr) - w))
        if int(wb) - int(bb) < h + 4:
            y = int(bb) - h
            # 别压左上实心牌（牌在 y+10、高 22）：牌下放不下就交给工作区夹取。
            if y < int(t) + 36:
                y = int(t) + 36
        else:
            y = int(round(bb)) + 8
        y = max(int(wt), min(y, int(wb) - h))
        return x, y

    def _place_status(self, win, w, h, badge_on=False, frame_rects=(),
                      trace_rects=None, cur_trace=""):
        """状态条落位：当前 trace 有框就贴框，无框回原右下角。返回 (x, y, 框矩形)。"""
        cur_rect = self._frame_rect_of(trace_rects, cur_trace)
        if cur_rect is not None:
            try:
                work = work_rect_for(win.hwnd)
            except Exception:
                work = work_rect()
            x, y = self._frame_position(w, h, cur_rect, work)
        else:
            r = work_rect()
            x = r[2] - int(w) - int(STATUS_MARGIN)
            y = self._stack_offset(h, badge_on, frame_rects)
        place_clamped(win, x, y, int(w), int(h))
        return x, y, cur_rect

    # ── 右下角堆叠避让 ──────────────────────────────────────────────────
    def _stack_offset(self, h, badge_on, frame_rects):
        """状态条底边要在「断流胶囊 + 与它相交的框画布」之上，互不叠字。

        frame_rects 是各框层窗的屏幕矩形 (l,t,r,b)：框画布含外挂胶囊条，整块都要让。
        只让「与本条横向区间相交且伸进右下角堆叠带」的矩形，别处的框不影响。
        """
        r = work_rect()
        if not STATUS_AVOID:
            # 钉死右下角：只有工作区变化才动，badge / 框怎么进出都不改 y（不闪）
            return max(int(r[1]) + int(4 * SCALE), r[3] - int(STATUS_MARGIN) - int(h))
        x_right = r[2] - int(STATUS_MARGIN)
        x_left = x_right - int(STATUS_MAXW)
        y = r[3] - int(STATUS_MARGIN) - int(h)
        band_top = r[3] - int(STATUS_MARGIN) - int(h) - int(160 * SCALE)
        if badge_on:
            bh = int(STALL_BADGE_H * SCALE)
            y = min(y, r[3] - int(16 * SCALE) - bh - int(8 * SCALE) - int(h))
        for fr_r in frame_rects:
            try:
                l, t, rr, bb = fr_r
            except (TypeError, ValueError):
                continue
            if rr <= x_left or l >= x_right:
                continue
            if bb > band_top and bb <= r[3]:
                y = min(y, int(t) - int(8 * SCALE) - int(h))
        y = max(int(r[1]) + int(4 * SCALE), y)
        return y

    def _paint(self, rec, extra, alpha, badge_on=False, frame_rects=(),
               trace_rects=None, cur_trace=""):
        px = 12.0 * SCALE
        done = rec.get("done")
        if done is not None:
            self._paint_done(done, extra, alpha, px, badge_on, frame_rects,
                             trace_rects, cur_trace)
            return
        text = rec["text"]
        if extra:
            text = "%s  +%d" % (text, extra)
        if self.win is None:
            self.win = LayeredWindow(0, 0, int(STATUS_MAXW), int(STATUS_H))
        win = self.win
        g = ctypes.c_void_p()
        # 2026-12-14 审查修：查返回值，失败不拿空句柄硬画；_sig 不更新 → 下一轮 tick 重试
        if gp().GdipCreateFromHDC(ctypes.c_void_p(win.dib.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("status_no_graphics err=%s" % ctypes.get_last_error())
            return
        gp().GdipSetTextRenderingHint(g, 3)
        try:
            tw, _ = measure(g, text, px, False)
        finally:
            gp().GdipDeleteGraphics(g)
        w = max(80.0, min(STATUS_MAXW, STATUS_PADL + tw + STATUS_PADR))
        _, _, cur_rect = self._place_status(win, w, STATUS_H, badge_on,
                                            frame_rects, trace_rects, cur_trace)
        d = win.dib
        d.clear()
        g = ctypes.c_void_p()
        if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("status_no_graphics err=%s" % ctypes.get_last_error())
            return
        gp().GdipSetSmoothingMode(g, 4)
        gp().GdipSetTextRenderingHint(g, 3)
        gp().GdipSetPixelOffsetMode(g, 3)
        # 2026-12-14 真机取证修：宽封在 STATUS_MAXW(360) 时，长目标名会顶出圆角被切掉
        # （实测「脊髓正在操作 脊髓项目可视化相关问题 -」最后一个字压在右边框上）。
        # 对**最终盒宽**再收敛一次中段省略，用的还是状态条自己那套 _fit_mid。
        try:
            room = float(int(w)) - STATUS_PADL - STATUS_PADR
            if tw > room:
                text = self._fit_mid(g, text, room, px, False)
        except Exception as e:
            log("status_fit_error %r" % e)
        try:
            col = TOKENS["accent"]
            # 2026-12-14 B 方案：外圈两层柔光（玻璃感）+ 1px 半透明描边，
            # 原来是 0.90 实描边，边框比内容还抢眼。
            for gw, ga in ((7.0, 0.10), (3.0, 0.18)):
                p = rr_path(g, 0.5, 0.5, float(int(w)) - 1.0, STATUS_H - 1.0, STATUS_H / 2.0)
                gp().GdipDrawPath(g, pen(argb(255 * alpha * ga, col), gw), p)
                gp().GdipDeletePath(p)
            p = rr_path(g, 0.5, 0.5, float(int(w)) - 1.0, STATUS_H - 1.0, STATUS_H / 2.0)
            gp().GdipFillPath(g, brush(argb(0.92 * 255 * alpha, TOKENS["surface2"])), p)
            gp().GdipDrawPath(g, pen(argb(0.55 * 255 * alpha, col), 1.0), p)
            gp().GdipDeletePath(p)
            # 呼吸点：2.0s 一个周期，0→1 缓入缓出；光晕跟着亮，核只微胀 0.8px
            k = 0.5 - 0.5 * math.cos((time.time() % 2.0) / 2.0 * 2.0 * math.pi)
            cy = STATUS_H / 2.0
            gp().GdipFillEllipse(g, brush(argb(255 * alpha * (0.16 + 0.30 * k), col)),
                                 ctypes.c_float(14.0 - 4.0), ctypes.c_float(cy - 4.0),
                                 ctypes.c_float(8.0), ctypes.c_float(8.0))
            gp().GdipFillEllipse(g, brush(argb(255 * alpha, col)),
                                 ctypes.c_float(14.0 - (3.0 + 0.4 * k)),
                                 ctypes.c_float(cy - (3.0 + 0.4 * k)),
                                 ctypes.c_float(6.0 + 0.8 * k),
                                 ctypes.c_float(6.0 + 0.8 * k))
            draw_text(g, text, STATUS_PADL, (STATUS_H - px * 1.35) / 2.0, px,
                      TOKENS["ink"], 255 * alpha, False)
        finally:
            gp().GdipDeleteGraphics(g)
        win.present()
        win.topmost()
        self.cur = text
        self._sig = (False, rec["text"], extra, "", round(alpha, 2),
                     bool(badge_on), tuple(frame_rects), cur_trace, cur_rect)

    # ── 完成态卡片（2026-12-14 再设计：视觉驻留 + 完整信息）──────────────
    def _done_rows(self, done, extra, g, px, room):
        """完成态文案分行：行1 结论·动词·目标（+N），行2 用时/层级/闸门/落点，
        行3 失败原因·重试（有才加）。所有字段与胶囊同一口径：没有就写「无」，不自造。"""
        st = done.get("state") or "unknown"
        word, col = {"ok": ("完成", TOKENS["ok"]), "err": ("失败", TOKENS["err"]),
                     "unknown": ("完成·未判定", "#2fb6d4")}.get(st, ("完成·未判定", "#2fb6d4"))
        verb = done.get("verb") or "?"
        target = done.get("target") or "——"
        head = "%s · %s · %s" % (word, verb, target)
        if extra:
            head += "  +%d" % extra
        ms = done.get("ms")
        ms_txt = ("用时 %dms" % int(round(ms))) if isinstance(ms, (int, float)) else "用时 无"
        bits = [ms_txt,
                "层级 %s" % (done.get("layer") or "无"),
                "闸门 %s" % (done.get("gate") or "无"),
                done.get("at") or "落点 无"]
        meta = " ｜ ".join(bits)
        rows = [(head, True, col), (meta, False, None)]
        why = done.get("why") or ""
        retry = done.get("retry") or ""
        if st == "err" and (why or retry):
            tail = why + ((" · " + retry) if (why and retry) else retry)
            rows.append((tail, False, TOKENS["err"]))
        # 宽度收敛：超宽的行使目标名/原因中段省略（动词、结论、用时原子不截）
        out = []
        for text, bold, c in rows:
            wd, _ = measure(g, text, px, bold)
            if wd > room and text is head:
                tgt = self._fit_mid(g, target, room - (wd - measure(g, target, px, bold)[0]), px, bold)
                text = "%s · %s · %s" % (word, verb, tgt) + (("  +%d" % extra) if extra else "")
            elif wd > room:
                text = self._fit_mid(g, text, room, px, bold)
            out.append((text, bold, c))
        return out, col

    def _fit_mid(self, g, text, room, px, bold):
        """状态条自己的宽度收敛：先中段省略（首尾各留 4 个显示单位），再前缀截断。"""
        if room <= 0 or not text:
            return text
        wd, _ = measure(g, text, px, bold)
        if wd <= room:
            return text
        n = len(text)
        for keep in range(n - 1, 7, -1):
            hn = max(4, int(round(keep * 0.6)))
            tn = keep - hn
            if tn < 4:
                tn, hn = 4, keep - 4
            if hn < 4:
                break
            cand = self._units_head(text, hn) + "…" + self._units_tail(text, tn)
            if measure(g, cand, px, bold)[0] <= room:
                return cand
        for keep in range(n - 1, 0, -1):
            cand = text[:keep] + "…"
            if measure(g, cand, px, bold)[0] <= room:
                return cand
        return text[:1]

    @staticmethod
    def _units_head(s, units):
        got = i = 0
        for ch in s:
            got += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            i += 1
            if got >= units:
                break
        return s[:i]

    @staticmethod
    def _units_tail(s, units):
        got = i = 0
        for ch in reversed(s):
            got += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            i += 1
            if got >= units:
                break
        return s[len(s) - i:] if i else ""

    def _paint_done(self, done, extra, alpha, px, badge_on, frame_rects,
                    trace_rects=None, cur_trace=""):
        if self.win is None:
            self.win = LayeredWindow(0, 0, int(STATUS_MAXW), int(STATUS_DONE_H2))
        win = self.win
        g = ctypes.c_void_p()
        if gp().GdipCreateFromHDC(ctypes.c_void_p(win.dib.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("status_no_graphics err=%s" % ctypes.get_last_error())
            return
        gp().GdipSetTextRenderingHint(g, 3)
        try:
            room = STATUS_MAXW - STATUS_PADL - STATUS_PADR
            rows, col = self._done_rows(done, extra, g, px, room)
            widths = [measure(g, t, px, b)[0] for t, b, _ in rows]
        finally:
            gp().GdipDeleteGraphics(g)
        h = STATUS_DONE_H3 if len(rows) >= 3 else STATUS_DONE_H2
        w = max(160.0, min(STATUS_MAXW, STATUS_PADL + max(widths) + STATUS_PADR))
        _, _, cur_rect = self._place_status(win, w, h, badge_on,
                                            frame_rects, trace_rects, cur_trace)
        d = win.dib
        d.clear()
        g = ctypes.c_void_p()
        if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("status_no_graphics err=%s" % ctypes.get_last_error())
            return
        gp().GdipSetSmoothingMode(g, 4)
        gp().GdipSetTextRenderingHint(g, 3)
        gp().GdipSetPixelOffsetMode(g, 3)
        try:
            rad = min(14.0, h / 2.0)
            p = rr_path(g, 0.5, 0.5, float(int(w)) - 1.0, h - 1.0, rad)
            gp().GdipFillPath(g, brush(argb(0.92 * 255 * alpha, TOKENS["surface2"])), p)
            gp().GdipDrawPath(g, pen(argb(0.90 * 255 * alpha, col), 1.0), p)
            gp().GdipDeletePath(p)
            # 左沿状态色竖条：三态一眼可辨（与圆点同色，不新增色值）
            gp().GdipFillRectangle(g, brush(argb(255 * alpha, col)),
                                   ctypes.c_float(4.0), ctypes.c_float(rad),
                                   ctypes.c_float(3.0), ctypes.c_float(h - 2 * rad))
            gp().GdipFillEllipse(g, brush(argb(0.22 * 255 * alpha, col)),
                                 ctypes.c_float(11.0), ctypes.c_float(10.0),
                                 ctypes.c_float(12.0), ctypes.c_float(12.0))
            gp().GdipFillEllipse(g, brush(argb(255 * alpha, col)),
                                 ctypes.c_float(14.0), ctypes.c_float(13.0),
                                 ctypes.c_float(6.0), ctypes.c_float(6.0))
            lh = px * 1.35
            top = (h - lh * len(rows)) / 2.0
            mcol = bright(TOKENS["ink3"], 1.8)
            for i, (text, bold, c) in enumerate(rows):
                draw_text(g, text, STATUS_PADL, top + i * lh, px,
                          c or (col if bold else mcol), 255 * alpha, bold)
        finally:
            gp().GdipDeleteGraphics(g)
        win.present()
        win.topmost()
        self.cur = rows[0][0]
        self._sig = (True, "", extra, repr(done),
                     round(alpha, 2), bool(badge_on), tuple(frame_rects),
                     cur_trace, cur_rect)


class App(object):
    def __init__(self, events=EVENTS, hold=HOLD_DEFAULT, from_start=False, demo=None,
                 watch_idle=None, pipe="auto"):
        self.events = events
        self.hold = hold
        self.off = 0
        self.buf = b""
        self.tracer = Tracer()
        self.frames = {}          # trace -> FrameRenderer（活着的）
        self.finished = 0
        self.dropped = 0
        self.stop = False
        self._persist_fr = None
        # 2026-12-14 16:45 她要求「常驻可视化 + 视觉驻留」：常驻框跟**脊髓最近一次动作的目标窗**，
        # 不跟当前前台窗（01:00 她骂「这个框根本没跟随脊髓」骂的就是跟前台那版）。
        self._last_target_hwnd = None
        self._fg_q = None
        self._fg_hook = None
        if PERSIST_ON:
            try:
                self._fg_q = queue.Queue(maxsize=256)
                self._fg_hook = start_fg_hook(self._fg_q)
            except Exception as e:
                log("fg_hook_error %r" % e)
        self.no_at_logged = set()
        # ── 全局来源（t9）：钩子直驱的「操作」事实流，与脊髓事件流并存 ──────────
        # frames 的键是 trace（脊髓）或 "g:<hwnd>"（全局）。g_frames 只记全局框的
        # 出现顺序，用来守住「同时最多 2 个」。起点不重放历史：默认从当前文件尾开始。
        self.g_frames = collections.OrderedDict()     # hwnd -> trace
        self.g_made = 0          # 真建出来的全局框数
        self.g_refresh = 0       # 刷新同一帧的次数（连点不该变多）
        self.g_skipped = 0       # 查到窗但不出框（桌面/任务栏/已被脊髓事件占框）
        self.g_off = 0
        try:
            self.g_off = 0 if from_start else os.path.getsize(GLOG)
        except OSError:
            self.g_off = 0
        # 断流（判定 12）：锁住 / 截断 / 静默 都不许崩，挂标记，恢复后自动续上
        self.t_last_data = time.time()   # 最近一次真读到新行的时刻
        self.stalled = None              # 断流开始时刻（None = 没断）
        self.stall_badge = None          # 断流标记窗（断流时才存在）
        self.stall_count = 0
        self.truncations = 0
        self.seen_data = False           # 这份流真动过（没动过就别挂「断流」吓人）
        # 判据 3（2026-12-12，节点 9df89198）：流「坏掉」的时刻。坏掉 ≠ 安静：
        # 安静可能只是动作在跑（脊髓一个 find 就 4s，中途一行不写）；坏掉是文件被
        # 换名/读不动/被重写，那些 start 的 end 永远不会来。只在坏掉时撤活框。
        self.break_at = None
        # 判据 3（2026-12-12，review-2 C1）：「还活着」的证据按 trace 记。事件流每读进
        # 一条新行，只刷新**它自己这条 trace** 的时刻；等 end 的框按「距本 trace 最后
        # 一条事件多久」算年龄。别的 trace 写行不给它续命 —— 那会把丢了 end 的框留到
        # 写入方彻底安静为止（旧写法配 20s 兜底，直接越过判据 3 的 5s）。
        self.t_trace = {}                # trace -> 本 trace 最后一条事件的时刻
        # review-3 C3：trace -> 写入方 pid（只认 start 行，后续行不改写）。
        # 撤框判据从「静默多久」换成「这个 pid 还活着吗」，所以 pid 要按 trace 记。
        self.t_pid = {}
        self.t_pid_chk = {}              # trace -> (上次探测的时刻, 是否活着)，最多每 SCAN_PID_POLL 查一次
        self.ev_n = 0                    # 已读进的原始行数（新行，不看内容）
        self.ev_seq = None               # 最近一条行的 seq（只作读数，判进度不看它）
        self._withdrawn = 0             # 本轮（同一段断流里）已撤的框数：只记一行，不刷屏
        # 2026-12-13（fix-8 C1）：状态条与常驻框解耦——没有可贴窗口的动作也要看得见，
        # 收尾（close）时一并销毁。测试契约见 测试_hud.py 的 settle_status()。
        self.status = StatusBar()
        if not from_start:
            try:
                self.off = os.path.getsize(events)
            except OSError:
                self.off = 0
        # ── 让开（2026-12-13，节点 90857426，spec 判据 4；t5 起默认关）──────
        # 旧行为：她一动键鼠就把所有框撤掉。可框本身是 WS_EX_LAYERED |
        # TRANSPARENT | NOACTIVATE | TOOLWINDOW | TOPMOST，命中测试透明，物理上
        # 挡不住她 —— 「她动手就全撤」零收益、纯损失（16:18:19 现场：
        # yield busy idle=31ms frames=1 紧接 yield release dropped=1，框刚画就被撤，
        # 她的观感是「操作其他事件操作没有」）。
        # 新默认：不让位。要恢复老行为得显式 HUD_FRAME_YIELD=1；
        # HUD_FRAME_NO_YIELD 保留兼容（设了就一定关，优先级最高）。
        # 与覆盖判定无关：被别的窗口完全盖住仍要撤，两件事互不替代。
        if os.environ.get("HUD_FRAME_NO_YIELD"):
            watch_idle = False
        elif watch_idle is None:
            watch_idle = (os.environ.get("HUD_FRAME_YIELD") or "").strip().lower() \
                in ("1", "on", "true", "yes")
        self.watch_idle = bool(watch_idle)
        self.yielded = False        # True = 已让开：不建框，但**不吞事件**（见 _yield_pending）
        self._yield_pending = None  # 让开期间收到的最近一条 start（收回时补画）
        self.yield_at = None        # 进入 yielded 的时刻（只作读数）
        self.discarded = 0          # 让开期间读到并丢掉的行数（只作读数）
        self._idle_chk = 0.0        # 上次查空闲的时刻（限频到 YIELD_POLL_S）
        # ── 加速通道（2026-12-13，节点 373c5928）──────────────────────────────
        # 文件仍是唯一真相：管道只把「已经写进文件的同一份 bytes」提前送进进程。
        # 收不到/断了就退回 tail —— poll 里两条路每帧都跑，靠 _seen 按整行字节去重。
        # 管道线程只做「读 → put」，Tk 只碰主线程；队列满了就丢（文件里一定有）。
        self._pipe_q = queue.Queue(maxsize=20000)
        # 去重窗口：q 里是 (键, 可淘汰前沿)，set 只做 O(1) 命中（fix-2 m2，见 _evict_seen）
        self._seen_q = collections.deque()
        self._seen_set = set()
        self._seen_max = 8192
        self._seen_hard = self._seen_max * 4     # 文件彻底停住时的内存兜底
        self._file_size_now = 0                  # 本轮 poll 读到的账本大小（管道侧算可淘汰前沿）
        self.pipe_live = False
        self.pipe_in = None
        self._probe_rows = 0
        self._probe_miss = 0
        self._wake = threading.Event()
        _pn = self._resolve_pipe(pipe)
        if _pn:
            self.pipe_in = _PipeIn(_pn, self._pipe_line, self._pipe_state)
            self.pipe_in.start()

    # ── 加速通道 ────────────────────────────────────────────────────────────
    def _resolve_pipe(self, pipe):
        """pipe 参数 → 管道名（None = 不起管道，只走文件）。

        "auto"/True/空 → 按本账本推导；"off"/None/False → 关；其他 → 当作管道名。
        """
        if pipe in (None, False):
            return None
        if isinstance(pipe, str):
            v = pipe.strip()
            if v.lower() in PIPE_OFF:
                return None
            if v.lower() in ("auto", ""):
                return pipe_name(self.events)
            return v if v.lower().startswith("\\\\.\\pipe\\") else PIPE_PREFIX + v
        if pipe is True:
            return pipe_name(self.events)
        return None

    def _pipe_line(self, raw, t_arrive=None):
        """管道线程回调（非主线程）：只入队，绝不碰 Tk。"""
        try:
            self._pipe_q.put_nowait((raw, t_arrive))
        except queue.Full:
            pass            # 队列满就丢这一条：那行在文件里，下几帧从文件补
        except Exception:
            pass
        if WAKE_ON:
            self._wake.set()      # 事件唤醒（见 run()）：收到即画，不等 33ms 节拍

    def _pipe_state(self, s):
        self.pipe_live = (s == "up")

    def _probe_arm(self, raw, t_recv, src, t_drain=None):
        """探针：这一行带 probe_t（发出时刻）→ 挂到它刚建出来的帧上，只记首帧。"""
        if not PROBE_ON:
            return
        try:
            o = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return
        if not isinstance(o, dict):
            return
        t_send = o.get("probe_t")
        if not isinstance(t_send, (int, float)):
            return
        tr = o.get("trace") or ""
        fr = self.frames.get(tr)
        if fr is None or fr.t_vis is not None:
            self._probe_miss += 1
            return
        fr._probe_rec = {"trace": tr, "n": o.get("probe_n"), "src": src,
                         "t_send": float(t_send), "t_recv": t_recv,
                         "t_drain": (t_drain if t_drain is not None
                                     else time.perf_counter())}
        self._probe_rows += 1

    @staticmethod
    def _seen_key(raw):
        return hashlib.blake2b(raw, digest_size=8).digest()

    def _mark_seen(self, raw):
        k = self._seen_key(raw)
        if k in self._seen_set:
            return
        if len(self._seen_q) >= self._seen_max:
            self._evict_seen()
        self._seen_q.append((k, self._file_size_now or self.off))
        self._seen_set.add(k)

    def _evict_seen(self):
        """淘汰「文件再也不可能读到」的键 —— 按条数 FIFO 会漏去重的解法（fix-2 m2）。

        前沿是 `evict_at`：这条行入册时账本有多大。行本身的位置必然 < 它，所以文件读位
        置 `self.off` 一旦越过它，文件后续的追加读就不会再碰这些字节，键可以扔。

        为什么不能直接按条数出队：管道一个突发能灌 9000 行进来，而文件 tail 还停在原处
        （HUD 让开、卡一帧、写方猛写）。按条数出队时被挤掉的行等文件读到，键已不在集合
        里 → 整段二次消费（进度条/计数重复、重复 feed）。带前沿守卫后正常运转仍是 8192
        条窗口（`off` 追着写方走，头部随时可淘汰），上面那种突发期间窗口跟着涨、去重保
        持精确。

        窗口外（文件彻底停住、`off` 一点都不动）的行为：键一律不淘汰，窗口涨到
        `_seen_hard`（4×软上限）就按 FIFO 硬扔 —— 此时去重退化成「只认最近 32768 行」。
        这是「内存上限」与「绝不重复消费」之间唯一能让步的一侧，且只在文件连续停摆、
        HUD 本身已断流的情况下才会踩到。
        """
        q = self._seen_q
        while len(q) >= self._seen_max:
            k, evict_at = q[0]
            if len(q) < self._seen_hard and evict_at > self.off:
                break               # 文件还可能读到这一行：不许扔，等 off 追上来
            q.popleft()
            self._seen_set.discard(k)

    def _was_seen(self, raw):
        """整行字节（blake2b-64）是否已处理过 —— 双向去重的唯一判据。

        窗口外的准确性靠 `_evict_seen` 的前沿守卫保证（键在文件读到那一行之前不会被扔），
        所以这里不需要再兜底判据。不走 seq 判重：seq 在本账本里不保证单调（写方重开、
        t16/t17 的 end 行复用 seq，见 `_note_progress` 那段注释），拿 seq 水位判重会把
        合法新行当重复丢掉。
        """
        return self._seen_key(raw) in self._seen_set

    def _handle_raw(self, raw, now):
        """一行原始 bytes → 喂模型。**管道与文件走同一个函数**，行结构必然一致。

        返回 True = 这是一行有内容的行（空行算 False）。坏 JSON / 非 dict 也算有内容：
        「流在动」这件事不看内容好不好。
        """
        s = raw.decode("utf-8", "replace").strip()
        if not s:
            return False
        try:
            o = json.loads(s)
        except Exception:
            return True
        if not isinstance(o, dict):
            return True
        if self.yielded:
            # 让开期间读到的新行：不建框，但也不许吞（16:18:22.984 那条 verify
            # 就是在这里丢的，她那一手「操作了却什么都没看见」）。
            # 只记住最近一条 start，收回让开态时补画它；其余行照旧只推进读位置。
            self.discarded += 1
            if o.get("phase") == "start":
                self._yield_pending = (o, now)
            return True
        self._note_progress(o, now)
        self.feed(o)
        return True

    def _drain_pipe(self, now):
        """把管道里已到达的行处理掉（快通道）；返回处理了多少条有内容的行。

        两条路（管道 / 文件 tail）按整行字节**双向**去重（fix-1 C3）：先到的那条处理，
        后到的同一条在这里被丢掉；`_was_seen` 必须在 `_mark_seen` 之前查，否则「文件先到、
        管道后到」这一向会双喂。
        """
        got = 0
        if not self._pipe_q.empty():
            # 入册时要记「这条行最多能涨到账本的哪个位置」，一次 stat 够全帧用
            try:
                self._file_size_now = os.stat(self.events).st_size
            except OSError:
                pass
        while True:
            try:
                item = self._pipe_q.get_nowait()
            except queue.Empty:
                break
            except Exception:
                break
            t_drain = time.perf_counter()
            t_arrive = None
            if isinstance(item, tuple):
                raw, t_arrive = item
            else:
                raw = item
            if self._was_seen(raw):
                continue            # 文件 tail 已经把这一行（同一份 bytes）处理过了
            self._mark_seen(raw)
            if self._handle_raw(raw, now):
                got += 1
                if t_arrive is not None:
                    self._probe_arm(raw, t_arrive, "pipe", t_drain)
        return got

    # ── 断流 / 恢复 ─────────────────────────────────────────────────────────
    def _stall(self, now, why):
        if self.stalled is not None:
            return
        self.stalled = now
        self.stall_count += 1
        log("stream_stalled why=%s quiet=%.2fs off=%d"
            % (why, now - self.t_last_data, self.off))

    def _stall_check(self, now):
        if self.stalled is None and self.t_last_data is not None \
                and now - self.t_last_data > STALL_AFTER:
            self._stall(now, "idle")

    def _resume(self, now):
        if self.stalled is None:
            return
        log("stream_resumed after=%.3fs" % (now - self.stalled))
        self.stalled = None
        self._badge_drop()

    def _note_progress(self, o, now):
        """事件流读进一条**新**行 → 记这条 trace 自己的「最后活动时刻」（review-2 C1）。

        判据用「新行」而不是「seq 严格递增」：写入方重开/重放时 seq 可能回退或
        重复（t16/t17 的 end 行就复用 seq），而那行确实是新的。seq 只留作读数
        （ev_seq），不参与判定。
        """
        self.ev_n += 1
        tr = o.get("trace")
        if tr:
            self.t_trace[tr] = now
            if len(self.t_trace) > 64:
                self._prune_trace_times(now)
        seq = o.get("seq")
        if isinstance(seq, int):
            self.ev_seq = seq

    def _prune_trace_times(self, now):
        """trace→时刻 只留活框与最近 30s：长跑几百次动作不许把字典涨成泄漏。"""
        live = set(self.frames)
        for k, t in list(self.t_trace.items()):
            if k not in live and now - t > 30.0:
                del self.t_trace[k]
                self.t_pid.pop(k, None)
                self.t_pid_chk.pop(k, None)
        if len(self.t_trace) > 512:
            drop = len(self.t_trace) - 512
            for k, _t in sorted(self.t_trace.items(), key=lambda kv: kv[1])[:drop]:
                del self.t_trace[k]
                self.t_pid.pop(k, None)
                self.t_pid_chk.pop(k, None)

    def _writer_alive(self, tr, now):
        """本 trace 的写入方还活着吗（review-3 C3）。最多每 SCAN_PID_POLL 秒查一次。"""
        hit = self.t_pid_chk.get(tr)
        if hit is not None and 0.0 <= now - hit[0] < SCAN_PID_POLL:
            return hit[1]
        pid = self.t_pid.get(tr)
        if pid is None:
            pid = getattr(getattr(self.frames.get(tr), "m", None), "pid", None)
        ok = writer_alive(pid)
        self.t_pid_chk[tr] = (now, ok)
        return ok


    def _badge_drop(self):
        b, self.stall_badge = self.stall_badge, None
        if b is not None:
            try:
                b.destroy()
            except Exception:
                pass

    def _badge(self, now):
        """断流标记：右下角一枚小胶囊。只在她真用过（流动过）之后才挂。"""
        secs = max(0.0, now - (self.stalled or now))
        if self.stall_badge is None:
            mon, work = monitor_of(0)
            w = int(250 * SCALE)
            h = int(STALL_BADGE_H * SCALE)
            x = work[2] - w - int(16 * SCALE)
            y = work[3] - h - int(16 * SCALE)
            self.stall_badge = LayeredWindow(x, y, w, h)
        b = self.stall_badge
        d = b.dib
        d.clear()
        g = ctypes.c_void_p()
        # 2026-12-14 审查修：查返回值，失败不拿空句柄硬画（下一轮 tick 重试）
        if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0 or not g.value:
            log("badge_no_graphics err=%s" % ctypes.get_last_error())
            return
        gp().GdipSetSmoothingMode(g, 4)
        w, h = float(d.w), float(d.h)   # 2026-12-12 修：LayeredWindow 没有 w/h，尺寸在它的 DIB 上（badge_error 每帧抛 AttributeError）
        p = rr_path(g, 1.0, 1.0, w - 2.0, h - 2.0, 10.0 * SCALE)
        gp().GdipFillPath(g, brush(argb(226, "#0d1421")), p)
        gp().GdipDeletePath(p)
        p = rr_path(g, 1.0, 1.0, w - 2.0, h - 2.0, 10.0 * SCALE)
        gp().GdipDrawPath(g, pen(argb(255, "#e8a33d"), 1.0), p)
        gp().GdipDeletePath(p)
        txt = "断流 · 事件流 %.1fs 没动" % secs
        px = 12.0 * SCALE
        tw, th = measure(g, txt, px, False)
        draw_text(g, txt, (w - tw) / 2.0, (h - th) / 2.0, px, "#e8a33d", 255, False)
        gp().GdipDeleteGraphics(g)
        b.present()
        b.topmost()

    # 读事件流（只读，追加读）
    # ── 全局来源（t9）────────────────────────────────────────────────────────
    def _poll_global(self, now):
        r"""增量读 运行\hud_global.jsonl → 建/刷新框。

        写方（工具\界面反射\输入归属.py）是纯追加、每 200ms 一批；这里按字节偏移读，
        只解析完整行（半行留到下一轮）。文件变小 = 被滚动/重建 → 从 0 重读。
        """
        if not HUD_GLOBAL:
            return
        # 先清账：上一轮的框可能已经自然过期/目标没了
        for hwnd, tr in list(self.g_frames.items()):
            if tr not in self.frames:
                self.g_frames.pop(hwnd, None)
        try:
            rows, off = global_events(GLOG, self.g_off)
        except Exception as e:
            log("global_read_error %r" % e)
            return
        if not rows:
            return
        self.g_off = off
        for o in rows:
            try:
                self._global_event(o, now)
            except Exception as e:
                log("global_event_error %r" % e)

    def _global_owner_trace(self, hwnd):
        """同一窗口已经被「脊髓事件」占了框 → 全局来源不再叠一个（判据 4）。"""
        for tr, fr in self.frames.items():
            if tr.startswith("g:"):
                continue
            if getattr(fr.m, "target_hwnd", None) == hwnd:
                return tr
        return None

    def _global_event(self, o, now):
        """一条全局事实 → 一个框。没有 verb（胶囊写「操作」），三态是「不知道」。"""
        if not bool(o.get("injected")):
            # 她本人的键鼠：只记一行，**什么都不画**（2026-12-13 17:14 原话
            # 「要卡死了，就框就行别稀奇古怪的」）。注入与脊髓动作照旧画框。
            self.g_human_ignored = getattr(self, "g_human_ignored", 0) + 1
            log("global human ignored kind=%r at=(%r,%r)"
                % (o.get("kind"), o.get("x"), o.get("y")))
            return
        hwnd = _hwnd_of(o.get("hwnd"), o.get("hwnd_at_point"), o.get("fg_hwnd"))
        if hwnd is None:
            self.g_skipped += 1
            return
        tr = "g:%d" % hwnd
        fr = self.frames.get(tr)
        if fr is not None:
            # 同一窗口连着点：只刷新同一帧（不叠框、不另记一行 frame）
            fr.mark_end(now)
            self.g_refresh += 1
            return
        if self._global_owner_trace(hwnd) is not None:
            self.g_skipped += 1
            return
        # 不同窗口同时操作：只留最近 GLOBAL_MAX 个，超出就把最旧的撤掉
        while len(self.g_frames) >= GLOBAL_MAX:
            old = next(iter(self.g_frames))
            self.g_frames.pop(old, None)
            ofr = self.frames.pop("g:%d" % old, None)
            if ofr is not None:
                try:
                    if ofr.win:
                        ofr.win.destroy()
                except Exception:
                    pass
                ofr.dead = True
        ts = o.get("ts")
        try:
            ts = float(ts) / 1000.0
        except (TypeError, ValueError):
            ts = now
        at = None
        if o.get("x") is not None and o.get("y") is not None:
            try:
                at = [int(o["x"]), int(o["y"])]
            except (TypeError, ValueError):
                at = None
        start = {"trace": tr, "phase": "start", "verb": "操作",
                 "target": {"title": window_title(hwnd)},
                 # 原样传 [x,y,w,h]：换算只在 FrameModel.__init__（hud_frame.py:1429）
                 # 做一次，这里再换一次就会变成 (x, y, x+(x+w), y+(y+h))（实测 hint 多宽 x px）
                 "target_hwnd": hwnd, "target_rect": o.get("rect"),
                 "ts": ts, "at": at}
        model = FrameModel(start)
        # 全局事件只知道「发生了」：state 缺席 = 不知道（既不画绿也不画红）
        model.apply_end({"ts": ts + 0.001})
        fr = self._spawn(model, now)
        if fr is None:
            self.g_skipped += 1
            return
        fr.mark_end(now)
        self.g_frames[hwnd] = tr
        self.g_made += 1
        log("global frame hwnd=%s rect=%r src=global kind=%r injected=%s at=%s "
            "n_global=%d made=%d refresh=%d"
            % (hwnd, fr.rect, o.get("kind"), bool(o.get("injected")),
               (o.get("x"), o.get("y")), len(self.g_frames), self.g_made, self.g_refresh))

    def _draw_global_only(self, now):
        """让位期间的自绘路径：只伺候全局框，脊髓事件框仍保持「让开」。

        与 tick 里的主循环同一套收尾判据（step 返回 False = 该走了），
        但只擦自己这一类，不去碰别的 frames。
        """
        if not self.g_frames:
            return
        for hwnd, tr in list(self.g_frames.items()):
            fr = self.frames.get(tr)
            if fr is None:
                self.g_frames.pop(hwnd, None)
                continue
            try:
                r = fr.tracker.frame_rect() if fr.tracker is not None else None
                if r and r != fr.rect:
                    fr.attach(r)
                if not fr.step(now):
                    if fr.win:
                        fr.win.destroy()
                    fr.dead = True
                    self.frames.pop(tr, None)
                    self.g_frames.pop(hwnd, None)
                    continue
                fr.draw(now)
            except Exception as e:
                log("global_draw_error trace=%s %r" % (tr, e))

    def poll(self):
        s = slow_poll_s()
        if s:
            # 变异 pollslow/ps：轮询本身被拖慢 0.2s（不改调度，只改这一段）
            time.sleep(s)
        now = time.time()
        # ⓪ 全局来源（t9）：与账本无关，早读早画；不让下面的早退分支把它跳过
        self._poll_global(now)
        # ① 快通道：管道里已到达的行（写方写完文件才投，所以文件里一定有）
        if self._drain_pipe(now):
            self.t_last_data = now
            self.seen_data = True
            self._resume(now)
        # ② 兜底：文件 tail（与上面按整行字节去重，同一行只处理一次）
        try:
            st = os.stat(self.events)
        except OSError as e:
            # 文件被删 / 换名 / 路径暂时不可读：不是崩，是断流
            if self.break_at is None:
                self.break_at = now
            self._stall(now, "stat:%s" % e.__class__.__name__)
            return
        if st.st_size < self.off:
            # 被截断（另一个进程重写了它）：off/buf 必须重置，否则永远读不到新行
            self.truncations += 1
            log("stream_truncated size=%d off=%d buf=%d -> reset"
                % (st.st_size, self.off, len(self.buf)))
            self.off, self.buf = 0, b""
            # 换了一份账本：旧键对应的行不会再出现，窗口与前沿一起清（否则 off 归零后
            # 所有前沿都「未越过」，窗口只能靠硬上限硬扔）
            self._seen_q.clear()
            self._seen_set.clear()
            self._file_size_now = st.st_size
            if self.break_at is None:
                self.break_at = now
        self._file_size_now = st.st_size      # 文件侧入册的前沿即当前账本大小
        if st.st_size == self.off:
            self._stall_check(now)
            return
        try:
            with open(self.events, "rb") as f:
                f.seek(self.off)
                chunk = f.read()
                self.off = f.tell()
        except OSError as e:
            # 被独占锁住 / 权限：不是崩，是断流
            if self.break_at is None:
                self.break_at = now
            self._stall(now, "open:%s" % e.__class__.__name__)
            return
        self.break_at = None
        self.buf += chunk
        got = 0
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            if self._was_seen(raw):
                continue            # 管道已经把这一行（同一份 bytes）处理过了
            self._mark_seen(raw)
            if self._handle_raw(raw, now):
                got += 1
                if PROBE_ON:
                    self._probe_arm(raw, time.perf_counter(), "file",
                                    time.perf_counter())
        if got:
            self.t_last_data = now
            self.seen_data = True
            self._resume(now)
        else:
            self._stall_check(now)

    def _status_start(self, m, now):
        """B：一条 trace 开始就登记到状态条 —— 有没有窗口可贴都登记。

        这里必须先于 `_spawn` 执行：status / verbs / verify / windows 这类动作
        start 行里既没有 title 也没有 target_hwnd，`_spawn` 会直接放弃建框，
        但它们恰恰是她说的「只在操作就该看得见」的那一类。
        """
        verb = m.verb or "?"
        subj = (m.title or "").strip() or window_title(m.target_hwnd)
        subj = _clip(subj, 24) if subj else ""
        if subj and subj != verb:
            txt = "脊髓正在操作 %s · %s" % (subj, verb)
        else:
            txt = "脊髓正在操作 %s" % (subj or verb)
        try:
            self.status.start(m.trace, txt, now)
        except Exception as e:
            log("status_start_error trace=%s %r" % (m.trace, e))

    def _status_done(self, m):
        """FrameModel → 状态条完成态字典（`_done_rows` 的字段口径）。

        2026-12-14 补：`feed()` 的 end 分支一直在调我（:4482），但这个方法从来
        没写过 —— 一收到 end 就 `AttributeError: 'App' object has no attribute
        '_status_done'`，整个 HUD 当场死。症状是「屏上闪一下就没框了」，从屏幕
        上看不出是崩了，只有 stderr 里有 traceback。
        字段口径与胶囊一致：没有的给 None/""，让 `_done_rows` 自己写「无」，不自造。
        """
        if m is None:
            return None
        try:
            st = ("ok" if m.state is True else
                  ("err" if m.state is False else "unknown"))
            g = m.gate
            if isinstance(g, dict):
                g = g.get("verdict") or g.get("state") or ""
            gate_txt = str(g or "")
            at_txt = ""
            if m.at:
                try:
                    at_txt = "落点 %d,%d" % (int(m.at[0]), int(m.at[1]))
                except (TypeError, ValueError, IndexError):
                    at_txt = ""
            retry_txt = ""
            if m.retry:
                retry_txt = ("重试 %d/%d" % (m.retry, m.retry_max or 0)
                             if m.retry_max else "重试 %d" % m.retry)
            tg = m.title or (("hwnd:%d" % m.target_hwnd) if m.target_hwnd else "")
            return {"state": st, "verb": m.verb or "?", "target": tg,
                    "ms": m.ms, "layer": m.layer, "gate": gate_txt,
                    "at": at_txt, "why": m.why or "", "retry": retry_txt}
        except Exception as e:
            log("status_done_error trace=%s %r" % (getattr(m, "trace", "?"), e))
            return None
    def close(self, why="manual"):
        """收尾：撤掉一切（框 / 断流胶囊 / 状态条），可重复调用。

        2026-12-13（fix-8 C1）：测试在 finally 里一律 `app.close("why")`，生产入口
        退出时也走这里。之前 App 根本没有 close —— 调用方拿到的是 AttributeError，
        框窗就一个一个留在屏幕上（判据「框窗没清干净」）。
        语义：先置 stop（下一轮 run 不再转），再逐帧销毁分层窗（单个失败只记一行，
        不打断其它帧），最后清状态条。返回撤掉的框数，重复调用返回 0 且不报错。
        """
        self.stop = True
        # 2026-12-14 审查修：前台钩子也要收（原来只装不解，同进程重建 App 会叠钩子）
        _hk, self._fg_hook = self._fg_hook, None
        if _hk is not None:
            try:
                stop_fg_hook(_hk)
            except Exception as e:
                log("close_fg_hook_error %r" % e)
        self._fg_q = None
        # 2026-12-14 审查修：让开态也要复位。原来 close 只清 _yield_pending，
        # watch_idle 开着时若在 yielded=True 期间退出，同进程复用 App（热重启/测试
        # finally close 后再 feed）会一直走「让开」分支：不建框、只攒 pending。
        # 收回让开态的正路是 _idle_gate 里 ms>=RESUME_IDLE_MS，close 等不到那一刻。
        self.yielded = False
        self._yield_pending = None
        self.yield_at = None
        self.discarded = 0
        # fix-1 m4：管道服务端也要收 —— 否则同进程重建 App（热重启/二次 main）时旧服务端
        # 还占着同名管道，新实例绑不上，且一行日志都不会有。
        _pi, self.pipe_in = self.pipe_in, None
        if _pi is not None:
            try:
                _pi.stop()
            except Exception as e:
                log("close_pipe_stop_error %r" % e)
            try:
                _pi.join(timeout=1.0)      # stop() 已 CancelIoEx，join 只是等它真退出
            except Exception:
                pass
        n = 0
        for tr, fr in list(self.frames.items()):
            try:
                w = getattr(fr, "win", None)
                if w is not None:
                    w.destroy()
                fr.win = None
                fr.dead = True
                n += 1
            except Exception as e:
                log("close_frame_error trace=%s %r" % (tr, e))
        self.frames.clear()
        self._badge_drop()
        try:
            self.status.clear(why)
        except Exception as e:
            log("status_clear_error %r" % e)
        if n or why != "manual":
            log("app close why=%s frames=%d" % (why, n))
        return n

    # ── 让开（2026-12-13，节点 90857426，spec 判据 4）──────────────────────
    def _yield_now(self, now, ms, src="idle"):
        """她动键鼠 → **立刻**撤掉所有帧，进 yielded 态。

        为什么要硬销毁：正常退场是 1.2s hold + 0.35s 淡出（最坏 1.55s），
        判据 4 要的是「1 秒内不可见」—— 走淡出那条路必然迟到，必须直接 DestroyWindow。
        """
        n = 0
        for tr, fr in list(self.frames.items()):
            try:
                if getattr(fr, "win", None) is not None:
                    fr.win.destroy()
                fr.win = None
                fr.dead = True
                n += 1
            except Exception as e:
                log("yield_frame_error trace=%s %r" % (tr, e))
        self.frames.clear()
        self._badge_drop()
        try:
            self.status.clear("yield")
        except Exception as e:
            log("yield_status_error %r" % e)
        # 半条 trace 留在 pending 里，等她停手后 end 一到就会「补画」一个旧动作 —— 丢掉。
        self.tracer = Tracer()
        self.t_trace.clear()
        self.t_pid.clear()
        self.t_pid_chk.clear()
        self.yielded = True
        self.yield_at = now
        self.discarded = 0
        self.t_last_data = now
        self.stalled = None
        self.break_at = None
        log("yield busy idle=%sms src=%s frames=%d" % (ms, src, n))

    def _idle_now(self):
        """她现在「忙不忙」的读数 → (ms, src)。

        src="file"（默认）：读全局输入归属文件，只看 human_idle_ms —— 她本人多久没动。
          文件缺失/过期/钩子没装上/source!="hook"/human_idle_ms 为 null 全是「未知」，
          未知一律按「不忙」= RESUME_IDLE_MS（照画、不撤框）。injected_* 不参与判定。
        src="idle"：老口径 GetLastInputInfo（HUD_YIELD_SRC=idle 或 HUD_FRAME_YIELD=1）。
        """
        src = os.environ.get("HUD_YIELD_SRC") or (
            "idle" if os.environ.get("HUD_FRAME_YIELD") else "file")
        if src != "file":
            ms = idle_ms()
            return (RESUME_IDLE_MS if ms is None else ms), "idle"
        d, why = input_owner()
        if why != "ok" or not d or d.get("source") != "hook" or d.get("human_idle_ms") is None:
            return RESUME_IDLE_MS, "file:%s" % (why if why != "ok" else (d or {}).get("source") or "unknown")
        return float(d["human_idle_ms"]), "file"

    def _idle_gate(self, now):
        """每 ~100ms 看一次「她本人在不在动」：<1s 就让开；连续 ≥4s 才收回让开态。"""
        if not self.watch_idle:
            return
        if now - self._idle_chk < YIELD_POLL_S:
            return
        self._idle_chk = now
        ms, src = self._idle_now()
        if not self.yielded:
            if ms < YIELD_IDLE_MS:
                self._yield_now(now, ms, src)
            return
        if ms >= RESUME_IDLE_MS:
            self.yielded = False
            self.t_last_data = now
            pend = self._yield_pending
            self._yield_pending = None
            log("yield release idle=%sms src=%s held=%.2fs dropped=%d replay=%d"
                % (ms, src, now - (self.yield_at or now), self.discarded,
                   1 if pend is not None else 0))
            if pend is not None:
                o, t_recv = pend
                if now - t_recv <= 10.0:
                    # 补画：最近一条 start 在收回后立刻出框（不靠下一条事件）
                    self._note_progress(o, t_recv)
                    self.feed(o)
                else:
                    log("yield replay_stale age=%.2fs" % (now - t_recv))

    def when_yielded(self):
        """给测试/自检用：当前是否在让开态。"""
        return self.yielded

    def feed(self, o):
        started, done = self.tracer.feed(o)
        now = time.time()
        if started is not None:
            self._status_start(started, now)
            # 有 hwnd 就不必非有标题（2026-12-12：定位改认 hwnd）
            if not started.title and not started.at and not started.target_hwnd:
                return
            if not started.target_hwnd:
                if not TARGET_FG_FALLBACK:
                    log("target_unknown trace=%s verb=%r title=%r"
                        % (started.trace, started.verb, started.title))
                    return
                started.target_hwnd = user32.GetForegroundWindow()
            self._spawn(started, now)
        if done is not None:
            # 2026-12-12（节点 9df89198）B：end 到了才开始算保留期。
            # 2026-12-14 再设计：把完整回执交给状态条 → 完成态卡片驻留 STATUS_DONE_HOLD，
            # 字段与胶囊同一来源（FrameModel），两处结论永远一致，不会打架。
            self.status.finish(done.trace, now, done=self._status_done(done))
            fr = self.frames.get(done.trace)
            if fr is None:
                # 2026-12-12（review-1 C2）：end 行不建帧。
                # 只读到 end、没有 start 的 trace，说明这一帧的开始根本没看见；
                # 拿「结束时刻」当「开始时刻」补一帧 = 退回「动作做完才冒帧」，
                # 框会晚到、scan→result 的计时也全是假的。记一笔放弃，等真的 start。
                log("orphan_end trace=%s verb=%r hwnd=%r seq=%s"
                    % (done.trace, done.verb, done.target_hwnd, done.seq))
                return
            fr.m = done
            fr.mark_end(now)
            if done.at is None and done.trace not in self.no_at_logged:
                self.no_at_logged.add(done.trace)
                log("no_at trace=%s seq=%s" % (done.trace, done.seq))

    def _persist_usable(self, hwnd):
        """候选目标值不值得搬框：算不出框、或被压成 0×0 / 窄条的一律不认。

        2026-12-14 00:04 的日志里出现过 `to_hwnd=66120 vis=(0,0,0,0)`——
        隐藏辅助窗也当前台报上来，框搬过去就成了一闪而过的残影。
        """
        try:
            r = TargetTracker(window_title(hwnd), None, hwnd=hwnd).frame_rect()
            if not r:
                return False
            l, t, rr, bb = r
            return (rr - l) >= PERSIST_MIN_W and (bb - t) >= PERSIST_MIN_H
        except Exception as e:
            log("persist_usable_error hwnd=%r %r" % (hwnd, e))
            return False

    def _persist_make(self, hwnd, now, move=False):
        """建/挪常驻框。move=True 只平移，不重建。"""
        pf = self._persist_fr
        trk = TargetTracker(window_title(hwnd), None, hwnd=hwnd)
        r = trk.frame_rect()
        if not r:
            return None
        if pf is not None and not getattr(pf, "dead", False) and pf.win is not None:
            pf.tracker = trk
            pf.attach(r)
            if getattr(pf, "_min_hidden", False):
                pf._min_hidden = False
                try:
                    user32.ShowWindow(ctypes.c_void_p(pf.win.hwnd), 4)
                    pf.win.visible = True
                    pf.win.topmost()
                    pf.win.present()
                except Exception as e:
                    log("persist_show_error %r" % e)
            if self.frames.get(PERSIST_TRACE) is not pf:
                self.frames[PERSIST_TRACE] = pf      # 防御：老框被摘掉过就补回来
            pf.win.topmost()
            pf.win.present()
            log("frame move trace=%s to_hwnd=%r vis=%s src=%s"
                % (PERSIST_TRACE, hwnd, pf.rect, "move" if move else "init"))
            return pf
        mdl = FrameModel({"trace": PERSIST_TRACE, "verb": "",
                          "target": {"title": window_title(hwnd)},
                          "target_hwnd": hwnd})
        fr = FrameRenderer(mdl, hold=self.hold)
        fr.persist_on = True
        fr.tracker = trk
        fr.t_spawn = now
        fr.attach(r)
        fr.state = "idle"
        fr.t_end = None
        self._persist_fr = fr
        # 主循环只画 self.frames 里的框（draw 那圈遍历的就是它）。只记 _persist_fr 不注册，
        # 结果是窗建出来了、EnumWindows 也看得见，但一次都没画 → 屏幕上一片空白。
        # 2026-12-14 00:11 现场就是这么空着的（日志只有 frame persist，零条 frame vis）。
        self.frames[PERSIST_TRACE] = fr
        try:
            fr.draw(now)          # 首帧立刻上屏，不等下一轮
        except Exception as e:
            log("persist_first_draw_error %r" % e)
        log("frame persist trace=%s hwnd=%r vis=%s"
            % (PERSIST_TRACE, hwnd, fr.rect))
        return fr

    def _persist_tick(self, now):
        """常驻框：跟随前台（事件驱动）+ 三态撤框（销毁/最小化/遮挡）。
        HUD_PERSIST=1 才开；默认关——她要的是脊髓动作时的框，不是空闲也画框。"""
        if not PERSIST_ON:
            return
        hwnd = None
        if self._fg_q is not None:
            while True:
                try:
                    _k, h = self._fg_q.get_nowait()
                except queue.Empty:
                    break
                hwnd = h
        pf = self._persist_fr
        if pf is None or getattr(pf, "dead", False) or pf.win is None:
            want = self._last_target_hwnd or hwnd or user32.GetForegroundWindow()
            if want:
                try:
                    self._persist_make(want, now)
                except Exception as e:
                    log("persist_make_error %r" % e)
            return
        trk = pf.tracker
        # 遮挡：常驻框也一样撤（同一段 show/hide，日志必须落盘）
        if COVER_ON and trk is not None:
            try:
                cov = trk.covered()
                if COVER_STAT:
                    log("persist_cover_probe hwnd=%r covered=%r rect=%r"
                        % (trk.hwnd_hint, cov, trk.frame_rect()))
                if cov:
                    if not getattr(pf, "_cov_hidden", False):
                        pf._cov_hidden = True
                        user32.ShowWindow(ctypes.c_void_p(pf.win.hwnd), 0)  # SW_HIDE
                        log("target covered trace=%s -> hide t_ms=%.3f"
                            % (PERSIST_TRACE, now))
                    return
                if getattr(pf, "_cov_hidden", False):
                    pf._cov_hidden = False
                    pf.win.visible = True
                    user32.ShowWindow(ctypes.c_void_p(pf.win.hwnd), 4)
                    pf.win.topmost()
                    pf.win.present()
                    log("target restored trace=%s -> show t_ms=%.3f"
                        % (PERSIST_TRACE, now))
            except Exception as e:
                log("persist_cover_error %r" % e)
        # 最小化过：窗口又活 -> 同一块框回来
        if getattr(pf, "_min_hidden", False):
            if trk is not None and trk.alive():
                try:
                    user32.ShowWindow(ctypes.c_void_p(pf.win.hwnd), 4)
                    pf.win.visible = True
                    pf.win.topmost()
                    pf.win.present()
                    pf._min_hidden = False
                    log("target restored trace=%s -> show t_ms=%.3f"
                        % (PERSIST_TRACE, now))
                except Exception as e:
                    log("persist_restore_error %r" % e)
            return
        # 动作进行中：别把框从正在操作的目标上拽走
        if pf.t_end is None:
            return
        if self._last_target_hwnd:
            hwnd = self._last_target_hwnd     # 动作目标优先于前台窗
        if hwnd is None:
            hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return
        if trk is not None and trk.hwnd_hint == hwnd:
            self._fg_cand = None
            return
        # 去抖（见 PERSIST_SETTLE_S）：候选窗要连续稳 PERSIST_SETTLE_S 才搬框，
        # 中途换人就从零计时；不达标的候选直接丢掉，框停在原处不动。
        if not self._persist_usable(hwnd):
            self._fg_cand = None
            return
        if getattr(self, "_fg_cand", None) != hwnd:
            self._fg_cand = hwnd
            self._fg_cand_t = now
            log("persist_cand trace=%s hwnd=%r rect=%r"
                % (PERSIST_TRACE, hwnd,
                   TargetTracker(window_title(hwnd), None, hwnd=hwnd).frame_rect()))
            return
        if now - getattr(self, "_fg_cand_t", now) < PERSIST_SETTLE_S:
            return
        done = self._persist_make(hwnd, now, move=True)
        if done is None:
            self._fg_cand_t = now      # 搬不动就别每帧重算，等下一轮

    def _frame_by_hwnd(self, hwnd):
        """找这扇 hwnd 上还活着的框（复用用）。"""
        for fr in self.frames.values():
            trk = getattr(fr, "tracker", None)
            if trk is not None and getattr(trk, "hwnd", None) == hwnd \
                    and not getattr(fr, "dead", False):
                return fr
        return None

    def _spawn(self, model, now):
        tr = model.trace
        if tr in self.frames:
            return self.frames[tr]
        # t13：没有 target 的动作不画框（第二处入口，两个调用点都要守）
        if not model.target_hwnd and not TARGET_FG_FALLBACK:
            log("target_unknown trace=%s verb=%r title=%r"
                % (tr, model.verb, model.title))
            return None
        # ── 常驻框接管：动作不是新建框，是把常驻那块点亮 ──────────────────
        if PERSIST_ON and tr != PERSIST_TRACE:
            pf = self._persist_fr
            if pf is not None and not getattr(pf, "dead", False) and pf.win is not None:
                try:
                    trk0 = pf.tracker
                    if model.target_hwnd and (trk0 is None
                                              or trk0.hwnd_hint != model.target_hwnd):
                        tr2 = TargetTracker(model.title, model.pid,
                                            hwnd=model.target_hwnd,
                                            rect_hint=model.target_rect)
                        r2 = tr2.frame_rect()
                        if r2:
                            pf.tracker = tr2
                            pf.attach(r2)
                            log("frame move trace=%s to_hwnd=%r vis=%s src=action"
                                % (PERSIST_TRACE, model.target_hwnd, pf.rect))
                    pf.m = model
                    pf.state = "scan" if model.ev_end is None else model.ui_state
                    pf.t_state = now
                    pf.t_end = None
                    pf.t_fade = None
                    self.frames[tr] = pf
                    log("frame reuse trace=%s <- %s hwnd=%r state=%s verb=%r"
                        % (tr, PERSIST_TRACE, model.target_hwnd, pf.state, model.verb))
                    return pf
                except Exception as e:
                    log("persist_takeover_error %r" % e)
        # ── 框不跳（2026-12-13，她原话「要常驻，不要跳来跳去的」）──────────
        # 同一扇窗的连续动作**复用同一个框**：换模型、刷新文字、（真变了才）挪位置，
        # 不销毁重建 —— 重建就是闪一下（帧数 1→0→1，位置上也可能抖）。
        if model.target_hwnd:
            old = self._frame_by_hwnd(model.target_hwnd)
            if old is not None:
                ot = old.m.trace
                old.m = model
                old.state = "scan" if model.ev_end is None else model.ui_state
                old.t_state = now
                old.t_end = None      # 连点时把「淡出中」当场取消：不许淡一半又重建
                old.t_fade = None
                old.dead = False
                self.frames.pop(ot, None)
                self.t_pid.pop(ot, None)
                self.t_pid_chk.pop(ot, None)
                self.frames[tr] = old
                self.t_pid[tr] = model.pid
                log("frame reuse trace=%s <- %s hwnd=%s"
                    % (tr, ot, model.target_hwnd))
                return old
        if not model.title and not model.target_hwnd:
            log("no_title trace=%s" % tr)
            return None
        # ── 换窗口：同一时刻只许 1 个框 ────────────────────────────────
        # 新窗口有动作，就把还在串里的旧框**平移过去**（同一帧内改 rect），
        # 不新建第二个框 —— 她要的是「一个框跟着操作走」，不是两张叠着。
        if model.target_hwnd:
            for ot in list(self.frames.keys()):
                old = self.frames.get(ot)
                trk0 = getattr(old, "tracker", None) if old is not None else None
                if trk0 is None or getattr(old, "dead", False):
                    continue
                if trk0.hwnd_hint == model.target_hwnd:
                    continue
                if old.t_end is not None and now - old.t_end > HOLD_SILENCE:
                    continue          # 老串已结束，交给 tick 清理
                tr2 = TargetTracker(model.title, model.pid,
                                    hwnd=model.target_hwnd,
                                    rect_hint=model.target_rect)
                r2 = tr2.frame_rect()
                if not r2:
                    continue
                old.m = model
                old.tracker = tr2
                old.state = "scan" if model.ev_end is None else model.ui_state
                old.t_state = now
                old.t_spawn = now
                old.t_end = None
                old.t_fade = None
                old.dead = False
                old.attach(r2)     # 同一帧内改 rect = 平移过去，不是先消失再出现
                self.frames.pop(ot, None)
                self.t_pid.pop(ot, None)
                self.t_pid_chk.pop(ot, None)
                self.frames[tr] = old
                self.t_pid[tr] = model.pid
                log("frame move trace=%s <- %s from_hwnd=%r to_hwnd=%r vis=%s"
                    % (tr, ot, trk0.hwnd_hint, model.target_hwnd, r2))
                return old
        fr = FrameRenderer(model, hold=self.hold)
        fr.state = "scan" if model.ev_end is None else model.ui_state
        fr.t_state = now
        fr.t_spawn = now      # 判据 3：扫描框的年龄从建窗这一刻算（只有 SCAN_HARD_MAX 兜底看它）
        self.t_pid[tr] = model.pid    # review-3 C3：写入方 pid 只认 start 行
        self.t_pid_chk.pop(tr, None)

        self._withdrawn = 0   # 新框冒头 = 上一段断流结束，下一次撤框重新记一行
        # 2026-12-12：事件给 hwnd 就认 hwnd（不查标题）；标题只是兜底
        tr_ = TargetTracker(model.title, model.pid,
                            hwnd=model.target_hwnd, rect_hint=model.target_rect)
        r = tr_.frame_rect()                 # 只认「看得见」的窗口矩形
        if PROBE_ON:
            fr._probe_t_rect = time.time()
        if not r:
            log("no_window title=%r hwnd=%r trace=%s"
                % (model.title, model.target_hwnd, tr))
            return None
        if tr_.work_bottom is not None:
            fr.work_bottom = tr_.work_bottom
        fr.attach(r)
        if PROBE_ON:
            fr._probe_t_attach = time.time()
        fr.tracker = tr_
        self.frames[tr] = fr
        # 动作框硬上限（见 ACTIVE_MAX 注释）：超了就淘汰最早建的那个，不碰常驻框。
        try:
            while len(self.frames) > ACTIVE_MAX:
                _cands = sorted((f.t_spawn, k) for k, f in self.frames.items()
                                if not getattr(f, "persist_on", False) and k != tr)
                if not _cands:
                    break
                _old_t, _old_k = _cands[0]
                _old_f = self.frames.pop(_old_k, None)
                if _old_f is not None:
                    if _old_f.win:
                        try:
                            _old_f.win.destroy()
                        except Exception:
                            pass
                    _old_f.win = None
                    _old_f.dead = True
                log("frame evict trace=%s why=active_max(%d) keep=%s"
                    % (_old_k, ACTIVE_MAX, tr))
        except Exception as _e:
            log("frame_evict_error %r" % _e)
        # 2026-12-13（fix-7 M1）：追加 rect_src / hint_d / hint_scale —— hint 交叉校验
        # 现在真跑了（正常路径比 vis），hint_ok=null 时 rect_src 说明为什么没比成：
        # vis_no_hint=事件没给 rect / fallback_hint=没有窗口只能拿 hint 兜底 /
        # none_no_hwnd=既没窗口也没 rect / gwr=退 GetWindowRect 且 hint 对不上。
        log("frame start trace=%s hwnd=%r hint=%r hint_ok=%r title=%r vis=%s"
            " cap_inside=%s clipped=%s t_ms=%.3f rect_src=%s hint_d=%r hint_scale=%s"
            % (tr, tr_.hwnd_hint, tr_.rect_hint, tr_.hint_ok, model.title, r,
               fr.cap_inside, tr_.clipped, now, tr_.rect_src, tr_.hint_d, tr_.hint_scale))
        return fr

    def tick(self, now):
        if PERSIST_ON:
            try:
                self._persist_tick(now)
            except Exception as e:
                log("persist_tick_error %r" % e)
        s = slow_tick_s()
        if s:
            # 变异 slowpoll/sp：一轮固定多睡 0.5s（= fps 2），模拟「调度被拖慢」
            time.sleep(s)
        self.poll()
        if PROBE_ON:
            _PROBE_T["poll_done"] = time.time()
            _PROBE_T["tick_now"] = now
        if self.yielded:
            # 让位只让「脊髓事件框」让开；全局框是她自己/别的来源正在做的事，
            # 让位期间更要看得见（t9：她手点一下也必须出框），所以单独续上。
            self._draw_global_only(now)
            return          # 让开：不建框、不刷状态条、不挂断流胶囊
        # 断流标记：暂停刷新，但窗在、进程活，恢复后 _resume 自己撤掉
        # 2026-12-12（节点 9df89198）：胶囊不许永驻——没有等 end 的框就不挂，挂了也只活 BADGE_TTL。
        want_badge = (BADGE_ON and self.stalled is not None and self.seen_data
                      and bool(self.frames)
                      and (now - self.stalled) <= BADGE_TTL)
        if want_badge:
            try:
                self._badge(now)
            except Exception as e:
                log("badge_error %r" % e)
        else:
            self._badge_drop()
        if PROBE_ON:
            _PROBE_T["loop_in"] = time.time()
        for tr, fr in list(self.frames.items()):
            try:
                fr.tracker = getattr(fr, "tracker", None)
                # 判据 3（2026-12-12，节点 9df89198）：三种「等不到 end」的框必须自己走。
                #   a) 流坏掉（换名/读不动/被截断）：end 永远不会来 → BROKEN_WITHDRAW 内全撤；
                #   b) 写入方进程没了（脊髓被 kill / 一次性 CLI 中途退出）→ 立刻撤 writer_dead；
                #   c) 纯兜底：进程活着却永远等不到 end（病态）→ SCAN_HARD_MAX 才撤。
                # 2026-12-12（review-3 C3）：这里原来还有一条「本 trace 静默 > SCAN_MAX(4.9s)
                # 就撤」。它把「动作慢」当成「写的人死了」：生产流 23 条 >4.9s 的 trace
                # （最长 54s）会因此在动作没跑完时丢框，end 到达只写 orphan_end，胶囊整条没有。
                # 已删。判断一个动作还在不在跑，唯一可靠的信号是写它的进程还在不在。
                broken = (self.break_at is not None
                          and now - self.break_at >= BROKEN_WITHDRAW)
                t_spawn = getattr(fr, "t_spawn", now)
                # quiet 只作读数写进日志，**不再参与判定**（review-3 C3）
                quiet = now - max(t_spawn, self.t_trace.get(tr, t_spawn))
                dead = (fr.m.ev_end is None and not broken
                        and not self._writer_alive(tr, now))
                hard = fr.m.ev_end is None and (now - t_spawn) > SCAN_HARD_MAX
                if getattr(fr, "persist_on", False):
                    continue
                if broken or dead or hard:
                    try:
                        # end 永远不会来：状态条这一条也必须开始收，否则贴到 STATUS_MAXLIFE
                        self.status.finish(tr, now)
                    except Exception as e:
                        log("status_finish_error trace=%s %r" % (tr, e))
                    if fr.win:
                        fr.win.destroy()
                    fr.dead = True
                    self.finished += 1
                    del self.frames[tr]
                    self.t_pid.pop(tr, None)
                    self.t_pid_chk.pop(tr, None)
                    self._withdrawn += 1
                    if self._withdrawn == 1:
                        # 只记一行（撤一批框 = 一行），断流期间不许刷屏
                        log("frame withdraw why=%s age=%.2fs n_pending=%d off=%d quiet=%.2fs"
                            % ("stream_broken" if broken
                               else ("writer_dead" if dead else "scan_hard_max"),
                               now - t_spawn, len(self.frames), self.off, quiet))
                    continue
                if fr.tracker is not None:
                    gone = not fr.tracker.alive()
                    if gone:
                        # 前缀 "target gone trace=%s -> withdraw" 一字不改（老日志检索不受影响），
                        # 只追加 t_ms（tick 的 now，墙钟秒）—— 量「撤框花了多久」用得上
                        log("target gone trace=%s -> withdraw t_ms=%.3f" % (tr, now))
                        try:
                            self.status.finish(tr, now)
                        except Exception as e:
                            log("status_finish_error trace=%s %r" % (tr, e))
                        fr.win.destroy() if fr.win else None
                        fr.win = None
                        fr.dead = True
                        del self.frames[tr]
                        continue
                    # 覆盖 = 被别的窗口整块盖住。这里**不销毁**框（销毁了移开就只能等新事件），
                    # 只把窗藏起来（SW_HIDE，IsWindowVisible=false，屏幕上没有像素）；
                    # 盖住的东西挪开 → 原样 SHOWNOACTIVATE + present() 立刻重画。
                    # 判据 3：覆盖判定不许吞事件，也不许把这条动作的框永久杀掉。
                    cov = fr.tracker.covered()
                    hid = getattr(fr, "_cov_hidden", False)
                    if cov:
                        if not hid:
                            fr._cov_hidden = True
                            try:
                                if fr.win:
                                    user32.ShowWindow(ctypes.c_void_p(fr.win.hwnd), 0)  # SW_HIDE
                            except Exception as e:
                                log("cover_hide_error trace=%s %r" % (tr, e))
                            log("target covered trace=%s -> hide t_ms=%.3f" % (tr, now))
                        continue
                    if hid:
                        fr._cov_hidden = False
                        try:
                            if fr.win:
                                user32.ShowWindow(ctypes.c_void_p(fr.win.hwnd), 4)  # SW_SHOWNOACTIVATE
                                fr.win.visible = True
                                fr.win.topmost()
                                fr.win.present()   # draw 可能因内容没变跳过，这里直接按现成 DIB 重画
                        except Exception as e:
                            log("cover_show_error trace=%s %r" % (tr, e))
                        log("target uncovered trace=%s -> show t_ms=%.3f" % (tr, now))
                    if PROBE_ON:
                        fr._probe_t_loop = time.time()
                    r = fr.tracker.frame_rect()
                    if fr.tracker.work_bottom is not None:
                        fr.work_bottom = fr.tracker.work_bottom
                    if r and (r != fr.rect
                              or fr._cap_should_inside(r) != fr.cap_inside
                              # C1：文案换行数变了（scan→err 加长）就得重排、重定窗高，
                              # 否则两行胶囊会被按单行高度建的 DIB 切掉
                              or fr.cap_h_now(r) != fr.cap_h):
                        fr.attach(r)
                if PROBE_ON:
                    fr._probe_t_step = time.time()
                if not fr.step(now):
                    if fr.win:
                        fr.win.destroy()
                    fr.dead = True
                    self.finished += 1
                    del self.frames[tr]
                    continue
                fr.draw(now)
            except Exception as e:
                log("tick_error trace=%s %r" % (tr, e))
                try:
                    if fr.win:
                        fr.win.destroy()
                except Exception:
                    pass
                fr.dead = True
                self.frames.pop(tr, None)
        for m in self.tracer.reap(now):
            self.dropped += 1
        # B：状态条每帧刷一次（文字没变就只提 z 序）。异常只记一行，不许带崩主循环。
        try:
            # 信息胶囊跟随「当前显示的那条 trace」的框：把各框窗的屏幕矩形传下去。
            st_rects = {}
            for st_tr, st_fr in self.frames.items():
                st_wr = getattr(st_fr, "win_rect", None)
                if st_wr:
                    st_rects[st_tr] = tuple(st_wr)
            self.status.tick(now, trace_rects=st_rects)
        except Exception as e:
            log("status_error %r" % e)

    def run(self, fps=30.0):
        if MUTATION in ("slowpoll", "sp"):
            fps = 2.0          # 变异：真入口也按 500ms 一轮跑，与 t13 被拖慢的形态一致
        period = 1.0 / fps
        while not self.stop:
            # 2026-12-13（节点 t2）：clear 放在 tick 之前 —— tick 期间到达的行 set 的
            # 事件不会被下一轮 clear 吞掉，下一轮 wait 立刻返回（收到即画）。
            self._wake.clear()
            t0 = time.time()
            pump()
            self._idle_gate(t0)       # 先判让开，再 tick（让开态里 tick 自己会跳过建框）
            self.tick(t0)
            dt = period - (time.time() - t0)
            if dt > 0:
                if WAKE_ON:
                    self._wake.wait(dt)      # 有事件立刻醒；没事件就是原来的 33ms 节拍
                    el = time.time() - t0
                    if el < WAKE_MIN:
                        time.sleep(WAKE_MIN - el)
                else:
                    time.sleep(dt)
        # 2026-12-14 审查修：退出走 close() 统一收尾（撤框/断流胶囊/状态条/管道/钩子）。
        # 原来只收胶囊和状态条，stop=True 退出时还活着的框窗会留在屏幕上。
        self.close("run_exit")


# ── 抓屏 / 存 PNG（验收 8 与 demo 用；不依赖 PIL）───────────────────────────
def grab(x, y, w, h):
    """抓屏幕一块，返回 (rgba bytes top-down, w, h)。"""
    d = DIB(w, h)
    try:
        src = user32.GetDC(None)
        try:
            gdi32.BitBlt(d.hdc, 0, 0, w, h, src, int(x), int(y), 0x00CC0020)  # SRCCOPY
        finally:
            user32.ReleaseDC(None, ctypes.c_void_p(src))
        buf = (ctypes.c_ubyte * (d.w * d.h * 4)).from_address(d.bits.value)
        out = bytearray(d.w * d.h * 4)
        for i in range(0, len(out), 4):
            out[i] = buf[i + 2]
            out[i + 1] = buf[i + 1]
            out[i + 2] = buf[i]
            out[i + 3] = 255
        return bytes(out), d.w, d.h
    finally:
        d.free()


def save_png(path, rgba, w, h):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = w * 4
    for y in range(h):
        raw.append(0)
        raw += rgba[y * stride:(y + 1) * stride]
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
           + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return path


# ── demo：造真窗口 + 假事件，截三态图 ───────────────────────────────────────
def run_demo(state, out_path, hold=1.6):
    """造一个真窗口当靶子，喂假事件，截真机图。

    这里的事件是**显式造出来的 demo 数据**（带 at，也带 progress），不是真回执；
    用来出三态对照图，不冒充生产读数。
    """
    import threading
    import tkinter as tk

    # 2026-12-14 审查修：demo 进程关掉全局钩子源。否则她本人此刻的键鼠会被
    # _poll_global 读成「全局动作」，0.75s 内把 demo 框平移到她正用的窗口上，
    # 截图截到的是别人的窗（12:43:16 那条 frame move 就是）。只改本进程读数。
    global HUD_GLOBAL
    HUD_GLOBAL = False

    W, H = 860, 300
    OX, OY = 240, 200
    btn = {"x": 180, "y": 196, "w": 186, "h": 48}

    root = tk.Tk()
    root.title("脊髓操作可视化")
    # 参照图里的「目标窗口」是没有系统标题栏的深色窗；这里也只留客户区，形态才比得准
    root.overrideredirect(True)
    root.geometry("%dx%d+%d+%d" % (W, H, OX, OY))
    root.configure(bg="#182231")
    tk.Label(root, text="   ● ● ●    DSH · 新会话", bg="#182231", fg="#62749a",
             font=("Microsoft YaHei UI", 10), anchor="w").place(x=0, y=0, width=W, height=36)
    for i in range(4):
        tk.Frame(root, bg="#2a3650").place(x=24, y=56 + i * 44, width=120, height=34)
    for i, wd in enumerate((520, 660, 400)):
        tk.Frame(root, bg="#2a3650").place(x=176, y=60 + i * 34, width=wd, height=12)
    b = tk.Button(root, text="⊕  新会话", bg="#2f3f5a", fg="#d6e2f2", relief="flat",
                  font=("Microsoft YaHei UI", 11), highlightthickness=1,
                  highlightbackground="#35476a", activebackground="#3a4c6b")
    b.place(x=btn["x"], y=btn["y"], width=btn["w"], height=btn["h"])
    root.update_idletasks()
    root.update()

    ax = root.winfo_rootx() + btn["x"] + btn["w"] // 2
    ay = root.winfo_rooty() + btn["y"] + btn["h"] // 2

    tr = "t-demo-%s" % state
    # 2026-12-14 审查修：定位改「只认 hwnd」后，demo 假事件不带句柄就建不起帧
    # （feed/_spawn 两道守卫都拦）。把靶窗真句柄写进事件，与生产同一条定位路。
    hwnd = int(root.winfo_id())
    start = {"seq": 9001, "phase": "start", "verb": "click",
             "target": {"title": "脊髓操作可视化"}, "target_hwnd": hwnd, "at": None,
             "gate": {"verdict": "pass", "ms": None}, "why": "",
             "pid": os.getpid(), "trace": tr, "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    end = dict(start)
    end.update({"seq": 9002, "phase": "end", "at": [ax, ay], "ms": 640,
                "state": state == "ok", "why": "" if state != "err" else "no_effect"})
    end["gate"] = {"verdict": "pass", "ms": None}

    app = App(events=os.devnull, hold=hold, from_start=True)
    app.feed(start)
    fr = app.frames.get(tr)
    if fr is None:
        log("demo frame_not_created trace=%s hwnd=%s" % (tr, hwnd))
        try:
            root.destroy()
        except Exception:
            pass
        return None
    fr.m.progress = (0, 8)
    if state != "scan":
        app.feed(end)
        fr.m.progress = (4, 8) if state == "ok" else (1, 8)
        if state == "err":
            fr.m.retry, fr.m.retry_max = 1, 3

    # Tk 只能在自己的线程里 update（跨线程会抛 "main thread is not in main loop"），
    # 所以泵消息和推进渲染都放在主线程，跑够时间再截图。
    dur = {"scan": 0.75, "ok": 0.42, "err": 0.30}.get(state, 0.5)
    _demo_loop(app, root, dur)
    fr = app.frames.get(tr)
    shot = None
    if fr and fr.win:
        x0, y0, x1, y1 = fr.win.rect()
        rgba, w, h = grab(x0, y0, x1 - x0, y1 - y0)
        shot = save_png(out_path, rgba, w, h)
    app.stop = True
    time.sleep(0.15)
    try:
        root.destroy()
    except Exception:
        pass
    return shot


def run_demo_real(title, state, out_path, front=False, hold=HOLD_DEFAULT, at=None):
    """把边框画到**真窗口**上再截图。

    靶子是你此刻真在用的那扇窗（用 TargetTracker 按标题＋pid 定位，跟随逻辑与生产同一条）；
    事件只在本进程内造（带 trace），一个字节都不写 `运行\\事件流.jsonl`。
    所以这不冒充生产读数，但**像素是真界面**，贴在真窗口上看形态对不对。
    """
    global HUD_GLOBAL
    HUD_GLOBAL = False          # 同 run_demo：不被她本人的实时键鼠搬框
    tt = TargetTracker(title)
    hwnd = tt.resolve()
    if not hwnd:
        log("demo-real window_not_found title=%r" % title)
        return None
    if front:
        try:
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        except Exception:
            pass
        time.sleep(0.35)
    r = tt.frame_rect()             # 看得见的窗口矩形（DWM 扩展框，夹进屏）
    if not r:
        log("demo-real rect_unavailable hwnd=%s" % hwnd)
        return None
    log("demo-real target title=%r vis=%s clipped=%s work_bottom=%s"
        % (title, r, tt.clipped, tt.work_bottom))
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    pid = int(pid.value) or None

    tr = "t-demo-real-%s" % state
    start = {"seq": 9101, "phase": "start", "verb": "click",
             "target": {"title": title}, "at": list(at) if at else None,
             "gate": {"verdict": "pass", "ms": None}, "why": "",
             "pid": pid, "trace": tr,
             "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    end = dict(start)
    end.update({"seq": 9102, "phase": "end", "ms": 640,
                "state": state == "ok", "why": "" if state != "err" else "no_effect"})

    # events=os.devnull：App.poll 读不到东西就返回，不会碰真事件流
    app = App(events=os.devnull, hold=hold, from_start=True)
    app.feed(start)
    fr = app.frames.get(tr)
    if fr is None:
        log("demo-real frame_not_created hwnd=%s" % hwnd)
        return None
    fr.m.progress = (0, 8)
    if state != "scan":
        app.feed(end)
        fr = app.frames.get(tr)
        if fr is None:
            return None
        fr.m.progress = (4, 8) if state == "ok" else (1, 8)
        if state == "err":
            fr.m.retry, fr.m.retry_max = 1, 3

    dur = {"scan": 0.80, "ok": 0.45, "err": 0.32}.get(state, 0.5)
    t_end = time.time() + dur
    while time.time() < t_end:
        app.tick(time.time())
        time.sleep(1 / 60.0)

    shot = None
    fr = app.frames.get(tr)
    if fr and getattr(fr, "win", None):
        x0, y0, x1, y1 = fr.win.rect()
        rgba, w, h = grab(x0, y0, x1 - x0, y1 - y0)
        shot = save_png(out_path, rgba, w, h)
    app.stop = True
    time.sleep(0.12)
    for f in list(app.frames.values()):
        try:
            if getattr(f, "win", None):
                f.win.destroy()
        except Exception:
            pass
    log("demo-real done state=%s png=%s" % (state, shot))
    return shot


def _demo_loop(app, root, secs):
    """demo 期间：一边跑 Tk 消息泵，一边推进渲染。"""
    t_end = time.time() + secs
    while time.time() < t_end:
        try:
            root.update()
        except Exception:
            break
        app.tick(time.time())
        time.sleep(1 / 60.0)


# ── 启动预暖（fix-8 D2）──────────────────────────────────────────────────────
def _prewarm_models():
    """三态各造一个最小模型（不读事件流、不建窗），给预暖画帧用。"""
    st = {"trace": "prewarm", "seq": 0, "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
          "phase": "start", "verb": "find", "target": {"title": "计算器"},
          "at": None, "gate": None, "why": "", "pid": 0}
    out = [FrameModel(dict(st))]                       # scan：end 没到
    ok = FrameModel(dict(st))
    ok.apply_end({"trace": "prewarm", "seq": 0, "phase": "end", "state": True,
                  "ms": 29, "at": [1480, 620], "why": "",
                  "gate": {"verdict": "pass", "ms": 3, "target": "win"}})
    out.append(ok)
    bad = FrameModel(dict(st))
    bad.apply_end({"trace": "prewarm", "seq": 0, "phase": "end", "state": False,
                   "ms": 118, "at": None,
                   "why": "没找到可点的控件，退回键盘路径也失败",
                   "gate": {"verdict": "n/a", "ms": None, "target": "none"}})
    out.append(bad)
    return out


def prewarm():
    """启动先离屏画几帧：把 GDI+ 的一次性分配抬到高水位（fix-8 D2）。

    · 只用 DIB + Graphics：不建窗、不 present、不碰键鼠；
    · 三态 × 四档面宽（全宽 / 省略 / 两行 / 降级）各画两遍 alpha，让字形、笔刷、
      路径、格式化器在「第一个被测动作」之前就全部建好，RSS 高水位落在动作之前；
    · 任何异常只写日志，绝不让预暖拖垮启动。
    """
    t0 = time.time()
    n = 0
    try:
        d = DIB(900, 430)
    except Exception as e:                             # noqa: BLE001
        log("prewarm skip err=%r" % (e,))
        return
    g = ctypes.c_void_p()
    # 2026-12-14 审查修：查返回值，失败就还掉 DIB 跳过预暖（预暖本就不许拖垮启动）
    if gp().GdipCreateFromHDC(ctypes.c_void_p(d.hdc), ctypes.byref(g)) != 0 or not g.value:
        log("prewarm skip err=no_graphics")
        d.free()
        return
    gp().GdipSetSmoothingMode(g, 4)
    gp().GdipSetTextRenderingHint(g, 3)
    gp().GdipSetPixelOffsetMode(g, 3)
    try:
        for model in _prewarm_models():
            for w, h in ((881, 344), (420, 344), (300, 368), (120, 344)):
                fr = FrameRenderer(model, hold=HOLD_DEFAULT, label="prewarm")
                fr.rect = (0, 0, w, h)
                fr.win_rect = (0, 0, w, h)
                fr.work_bottom = float(h) + 10000.0     # 预暖一律走外挂几何
                fr.cap_inside = False
                fr._degraded_logged = True              # 预暖不往生产日志里刷降级行
                fr._no_at_logged = True                 # 也不刷 no_at（预暖的 err 例本来就没 at）
                for a in (1.0, 0.55):
                    d.clear()
                    fr._paint(g, time.time(), a)
                    n += 1
    except Exception as e:                             # noqa: BLE001
        log("prewarm err=%r" % (e,))
    finally:
        try:
            gp().GdipDeleteGraphics(g)
        except Exception:                              # noqa: BLE001
            pass
        d.free()
    log("prewarm done frames=%d ms=%.1f" % (n, (time.time() - t0) * 1000.0))


# ── CLI ─────────────────────────────────────────────────────────────────────
def _flag(name, default=""):
    a = sys.argv[1:]
    if name in a:
        i = a.index(name)
        if i + 1 < len(a) and not a[i + 1].startswith("--"):
            return a[i + 1]
        return True
    return default


def main(argv=None):
    global MUTATION
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.argv = [sys.argv[0]] + argv
    # 单实例守卫（2026-12-13 fix-2 / review-2 C1 + m10）：互斥**按账本分域**。
    #   · 同一本账（同一个 events 文件，例如生产 `运行\事件流.jsonl`）→ 同名互斥，
    #     第二份 log 一行 `mutex_busy why=already` 后 exit 0（不建窗、不弹窗）。
    #   · 不同账（`--events 事件流-测试.jsonl`，或环境变量 SPINE_EV_PATH 指向测试账本）
    #     → 不同互斥名，各画各的：常驻活着时测试也能起自己的 HUD。
    #   · `--hold` 这类调参跑法**不算常驻**（ensure_hud.ps1 的 Hud-Procs 同口径改了），
    #     它只要用独立账本就自然落在自己的域里；真去抢生产账本才算「同账本第二份」——
    #     这时 exit 0 仍是正确行为，但日志写明 why，不再静默。
    #   · 一次性调试动词（--dry/--selftest/--demo/--demo-real）不建常驻 App，跳过守卫。
    _ONESHOT = ("--dry", "--selftest", "--demo", "--demo-real")
    if not any(a in argv for a in _ONESHOT):
        _ev_lock = _flag("--events", EVENTS)
        if not isinstance(_ev_lock, str) or not _ev_lock.strip():
            _ev_lock = EVENTS
        _mutex_name = worker_mutex_name(_ev_lock)
        _h, _why = acquire_mutex(_mutex_name)
        if _h is None:
            if _why == "already":
                log("worker already running -> exit 0 pid=%d mutex_busy why=already "
                    "name=%s events=%s"
                    % (os.getpid(), _mutex_name, _ev_lock))
                return 0
            # 锁根本没建起来：这是故障，不许静默 exit 0（否则 HUD 静默不画、没人知道）。
            log("mutex_busy why=create_failed pid=%d name=%s events=%s -> exit 2"
                % (os.getpid(), _mutex_name, _ev_lock))
            return 2
    mut = _flag("--变异", "")
    if isinstance(mut, str) and mut.strip():
        MUTATION = mut.strip()
    if "--dry" in argv:
        return do_dry(argv)
    if "--selftest" in argv:
        return do_selftest(argv)
    if "--demo-real" in argv:
        # 2026-12-12：把边框画到**你在用的真窗口**上再截图。
        # 与 --demo 的区别：--demo 自造一个 tk 窗当靶子（图好看但不是真界面）；
        # 这里靶子就是真窗口，截出来是真实界面像素。事件只在本进程内造，绝不写事件流。
        t = _flag("--demo-real", "")
        if not isinstance(t, str) or not t.strip():
            print(json.dumps({"ok": False, "err": "need_window_title"}, ensure_ascii=False))
            return 2
        t = t.strip()
        st = _flag("--state", "scan")
        st = st if isinstance(st, str) and st in ("scan", "ok", "err") else "scan"
        out = _flag("--out", os.path.join(
            DELIVERY, "脊髓-可视化-真机-%s-%s.png" % (st, time.strftime("%Y%m%d-%H%M%S"))))
        if not isinstance(out, str) or not out:
            out = os.path.join(DELIVERY, "脊髓-可视化-真机-%s.png" % st)
        at = None
        av = _flag("--at", None)
        if isinstance(av, str) and "," in av:
            try:
                at = tuple(int(float(v)) for v in av.split(",")[:2])
            except (TypeError, ValueError):
                at = None
        p = run_demo_real(t, st, out, front=("--front" in argv), at=at)
        print(json.dumps({"ok": bool(p), "png": p, "state": st, "window": t,
                          "at": list(at) if at else None}, ensure_ascii=False))
        return 0 if p else 1

    if "--demo" in argv:
        st = _flag("--demo", "scan")
        st = st if isinstance(st, str) else "scan"
        out = _flag("--out", os.path.join(DELIVERY, "脊髓-可视化-边框-%s-20261212.png" % st))
        p = run_demo(st, out)
        print(json.dumps({"ok": bool(p), "png": p}, ensure_ascii=False))
        return 0 if p else 1
    hold = _flag("--hold", None)
    try:
        hold = float(hold) if hold not in (None, "") else HOLD_DEFAULT
    except (TypeError, ValueError):
        hold = HOLD_DEFAULT
    ev = _flag("--events", EVENTS)
    if not isinstance(ev, str) or not ev.strip():
        ev = EVENTS               # `--events` 后面什么都没跟：回到缺省账本，别把 True 传给 App
    # 加速通道（2026-12-13，节点 373c5928）：`--pipe auto` 按本账本推导管道名；
    # `--pipe off` 只走文件（老形态）；脊髓统 _spawn_hud 会显式传名字，两边 cwd 不同也不串。
    _pipe = _flag("--pipe", "auto")
    if not isinstance(_pipe, str) or not _pipe.strip():
        _pipe = "auto"
    from_start = "--from-start" in argv
    app = App(events=ev, hold=hold, from_start=from_start, pipe=_pipe)
    log("hud_frame start pid=%d dpi=%s scale=%.2f mutation=%r hold=%.2f events=%s pipe=%s "
        "cover=%s yield=%s"
        % (os.getpid(), DPI_MODE, SCALE, MUTATION, hold, ev,
           (app.pipe_in.pipe if app.pipe_in else "off"), COVER_ON,
           bool(getattr(app, "watch_idle", False))))
    # 2026-12-14 17:52：开关真实取值打进日志一行 —— 之前注释写「胶囊默认关」、代码却是
    # 默认开，这种「注释与代码相反」只能靠启动时读真值来断，别再去猜。
    log("hud switches capsule=%d global=%d persist=%d badge=%d status_avoid=%d "
        "active_max=%d hold_s=%.1f"
        % (int(CAP_ON), int(HUD_GLOBAL), int(PERSIST_ON), int(BADGE_ON),
           int(STATUS_AVOID), ACTIVE_MAX, HOLD_SILENCE))
    prewarm()                       # D2：先离屏吃掉 GDI+ 的一次性高水位，再进事件循环
    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        # 2026-12-14 审查修：run() 之外的异常退出也要收尾（close 可重复调用，幂等）
        app.close("main_exit")
    return 0


def load_events(path, limit=None):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                continue
            if isinstance(o, dict):
                out.append(o)
    return out[-limit:] if limit else out


def do_dry(argv):
    """只解析 + 找窗，不开窗。用来验「渲染进程死了也不连累」。"""
    ev = _flag("--events", EVENTS)
    try:
        rows = load_events(ev, 400)
    except OSError as e:
        print(json.dumps({"ok": False, "err": "events_unreadable", "detail": str(e)},
                         ensure_ascii=False))
        return 3
    tr = Tracer()
    last = None
    for o in rows:
        _, done = tr.feed(o)
        if done is not None:
            last = done
    if last is None:
        print(json.dumps({"ok": True, "frames": 0}, ensure_ascii=False))
        return 0
    hwnd = find_window(last.title, last.pid) if last.title else None
    print(json.dumps({"ok": True, "trace": last.trace, "ui_state": last.ui_state,
                      "title": last.title, "hwnd": hwnd,
                      "at": list(last.at) if last.at else None},
                     ensure_ascii=False))
    return 0


def do_selftest(argv):
    ev = _flag("--events", EVENTS)
    try:
        rows = load_events(ev)
    except OSError as e:
        print(json.dumps({"ok": False, "err": str(e)}, ensure_ascii=False))
        return 3
    tr = Tracer()
    models = []
    for o in rows:
        tr.feed(o)
    models = tr.finished[-3:]
    print(json.dumps({"ok": True, "models": [m.snapshot() for m in models]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
