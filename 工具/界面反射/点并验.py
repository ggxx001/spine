# 点并验.py —— 点一下并给出可判定的证据（2026-11-19 重写）
# 关键修正（审稿指出 changed 恒为 True）：
#  1) 不拿全屏缩略图做零容差 hash —— 屏幕一直有噪点（HUD/桌宠/别的会话在动）
#  2) 改成：裁目标窗口区域 + 逐像素差比 + 立阈值（默认 0.5% 像素变化才算变）
#  3) 同时报 focus_before/after 与 diff_pct
# 2026-11-20 修（基线被上一次动作污染 → 连续点两次第二次判 changed:false）：
#  changed = (diff_pct > 阈值) or (焦点变了 and diff_pct > 静态下限)
#  阈值 = 封顶后的 3×噪声底；噪声底 = 等画面稳住后若干短格的最小值，再与上次基线衰减融合。
#  详细理由见下面 NOISE_* 注释块，规则本体在 脊髓.py（fuse_noise / thr_from_noise）。
import sys, json, time, os, argparse, ctypes, ctypes.wintypes as wt
try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# ==== 噪声基线与阈值（2026-11-20 修：连续点两次时基线被上一次动作污染）====
# 现象（实测）：连点两次，第二次 thresh 0.025 → 0.413、noise 0.0128 → 0.1377，
#   明明点中了（焦点从 ListItemControl 变成 EditControl:地址栏）却判 changed:false。
# 根因：旧实现是「点之前拿一格 0.7s 的两张整帧相减」当噪声底，再拿 3×它当阈值。
#   上一个动作留下的动画（资源管理器地址栏进编辑态、窗口切换淡入、列表滚动惯性）持续 200-400ms，
#   正好整段落进这 0.7s 的测量窗口里，于是动画被当成「屏幕噪声」，阈值一次被抬到 0.4，真实变化被吃掉。
# 新逻辑（常量逐条可解释）：
#   1) SETTLE：先等画面稳住（连续两格差 < SETTLE_EPS 才算静，最多等 SETTLE_MAX_MS），
#      —— 这就是「连续操作时的基线重置」：不等上一个动作收尾就采，采到的必然是它的动画尾巴。
#   2) NOISE_SAMPLES 个短格（NOISE_GAP=0.12s，短于一次点击动画）取最小值当噪声底，
#      不取大间隔整帧差：动画/闪烁是加性瞬态，只会把差往上加，最静的那一格才是地板。
#   3) 与上次基线做 EMA 融合（NOISE_EMA=0.5，一次污染最多抬高一半，下一轮自动回落），
#      但结果不许超过本轮实测的 NOISE_MAX_RATIO=2 倍 —— 本轮实测永远有否决权。
#      上次基线超过 STATE_TTL=120s 直接丢弃（屏幕状态早换了）。
#   4) 阈值 = max(3×噪声底, --thresh)，再封顶 THR_CAP=0.08：整块窗口 8% 以上像素都在抖，
#      那不是噪声是动画/视频，此时不靠抬阈值判「没变」，改由焦点判据兜底。
# 规则本体只有一份，在 脊髓.py（fuse_noise / thr_from_noise）；这里取不到时才用下面的兜底实现。
NOISE_SAMPLES = 5        # 采 5 个短格
NOISE_GAP = 0.12         # 每格 120ms：短于一次点击动画(200-400ms)，不会被整段动画吞掉
SETTLE_EPS = 0.002       # 两格之间像素变化 ≤0.2% 视为「静」（低于默认阈值的一半）
SETTLE_MAX_MS = 2500     # 最多等 2.5s，等不到静也继续（别把点击拖死）
NOISE_EMA = 0.5          # 与上次基线的融合权重
NOISE_MAX_RATIO = 2.0    # 旧基线最多把本轮实测抬高 2 倍
THR_NOISE_K = 3.0        # 噪声底的 3 倍当阈值（正常判定的抖动上限经验值）
THR_CAP = 0.08           # 阈值封顶 8% 像素
STATE_TTL = 120.0        # 上次基线 120s 内算「连续操作」
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_噪声基线.json")


def _fuse_noise(raw_now, last_noise=None, last_ts=None, now=None):
    """兜底版：与 脊髓.py:fuse_noise 同规则（取不到那个模块时用）。"""
    raw = float(raw_now or 0.0)
    if last_noise is None or last_ts is None:
        return raw
    if (float(now or time.time()) - float(last_ts)) > STATE_TTL:
        return raw
    return min(NOISE_EMA * float(last_noise) + (1.0 - NOISE_EMA) * raw, raw * NOISE_MAX_RATIO)


def _thr_from_noise(noise, base=0.005):
    """兜底版：与 脊髓.py:thr_from_noise 同规则。返回 (阈值, 是否封顶)。"""
    thr = max(THR_NOISE_K * float(noise or 0.0), float(base))
    if thr > THR_CAP:
        return THR_CAP, True
    return thr, False


def _rules():
    """规则只有一份，在 脊髓.py；这里 fail-soft 地取用，取不到就退回上面的兜底实现，
    保证「点并验」不会因为 cv2 之类的无关依赖问题挂掉。"""
    try:
        import importlib.util as _ilu
        _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "脊髓.py")
        _sp = _ilu.spec_from_file_location("_spine_noise_rules", _p)
        _m = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        return _m.fuse_noise, _m.thr_from_noise
    except Exception:
        return _fuse_noise, _thr_from_noise


def _load_noise_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return float(d.get("noise")), float(d.get("ts") or 0)
    except Exception:
        return None, 0.0


def _save_noise_state(noise):
    try:
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "noise": round(float(noise), 6),
                       "at": time.strftime("%Y-%m-%dT%H:%M:%S")}, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


def fg_window_title():
    """前台窗口标题：默认只比这一块，全屏比会把 HUD/桌宠/别的会话的动画算成噪声。"""
    try:
        u = ctypes.windll.user32
        h = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(h)
        if not n:
            return ""
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        return b.value.strip()
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--x', type=int, required=True)
    ap.add_argument('--y', type=int, required=True)
    ap.add_argument('--window', default='', help='窗口标题片段（给了就裁这块比）')
    ap.add_argument('--thresh', type=float, default=0.005, help='像素变化比例阈值')
    ap.add_argument('--expect', default='', help='目标状态回读，如 fg-title:记事本 / title:另存为 / bgone:计算器 / pixel:x,y,#hex,tol')
    ap.add_argument('--wait', type=int, default=2500, help='目标状态最长等待毫秒')
    a = ap.parse_args()
    u = ctypes.windll.user32
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: u.SetProcessDPIAware()
    from PIL import ImageGrab
    import numpy as np

    def rect_for():
        if not a.window:
            return (0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1))
        hits = []
        EP = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def cb(h, l):
            if u.IsWindowVisible(h):
                n = u.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
                    if a.window.lower() in b.value.lower():
                        r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r)); hits.append((r.left, r.top, r.right, r.bottom))
            return True
        u.EnumWindows(EP(cb), 0)
        return hits[0] if hits else (0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1))

    def grab():
        box = rect_for()
        return np.array(ImageGrab.grab(all_screens=True).crop(box).convert('L'), dtype=np.int16)

    def focus_name():
        import uiautomation as ua
        try:
            f = ua.GetFocusedControl()
            return ((f.ControlTypeName or '') + ':' + (f.Name or ''))[:50] if f else None
        except Exception:
            return None

    import uiautomation as ua
    ua.SetGlobalSearchTimeout(0.8)
    # 2026-11-20 修：裁剪范围默认取「点击时前台窗口」那一块。原来 empty --window 就比整屏，
    # 整屏里 HUD/桌宠/别的会话一直在动，噪声底天生就高，再乘 3 就判不动了。
    if not a.window:
        a.window = fg_window_title()

    def _ratio(p, q):
        if p.shape != q.shape:
            return 1.0
        return float((np.abs(p - q) > 12).mean())

    def settle(max_ms=SETTLE_MAX_MS, eps=SETTLE_EPS):
        """等画面稳住再量基线。上一个动作的动画（地址栏进编辑态/窗口淡入/列表惯性）在 200-400ms 内收尾，
        不等它收尾就采，动画就被当成噪声 —— 这正是「连续点两次第二次判 changed:false」的根因。"""
        t0 = time.time(); prev = grab(); calm = 0
        while (time.time() - t0) * 1000 < max_ms:
            time.sleep(0.12)
            cur = grab()
            if _ratio(prev, cur) <= eps:
                calm += 1
                if calm >= 2:      # 连续两格都静才算静（单格静可能只是动画里两帧恰好相似）
                    break
            else:
                calm = 0
            prev = cur
        return int((time.time() - t0) * 1000)

    def measure_noise():
        """噪声底 = 若干短格差值里的最小值。动画只加不减，地板是最静的那一格；
        旧实现用一格 0.7s 的整帧差，正好把整段动画装进去。"""
        prev = grab(); rs = []
        for _ in range(NOISE_SAMPLES):
            time.sleep(NOISE_GAP)
            cur = grab()
            rs.append(_ratio(prev, cur)); prev = cur
        return (min(rs) if rs else 1.0), [round(r, 5) for r in rs]

    settled_ms = settle()
    noise_raw, noise_samples = measure_noise()
    _fuse, _thr_for = _rules()
    _last_noise, _last_ts = _load_noise_state()
    noise = _fuse(noise_raw, _last_noise, _last_ts, time.time())
    thr, thr_capped = _thr_for(noise, a.thresh)
    _save_noise_state(noise)
    # 2026-11-20 红队：spine click 原来完全不过闸。这里补上（与 动.py 同一个闸门）
    import subprocess as _sp
    _gate = _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "闸门.py"), "check"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace")
    if _gate.returncode != 0:
        print(json.dumps({"ok": False, "gate": _gate.returncode,
                          "why": (_gate.stdout or "").strip()[:160]}, ensure_ascii=False))
        return 3
    # 2026-12-06 fix-4（C2）：提权闸——落点窗口比本进程高就一个字节都不发（判据只有一份：
    # 坐标.elevation_gate_hwnd，经 提权闸.for_point 定位）。上一版这条路径完全没有提权判定。
    try:
        import 提权闸 as _EG
        _el = _EG.for_point(a.x, a.y)
    except Exception as _e:
        _el = {"ok": False, "need_user": True, "reason": "unknown_elevation",
               "why": "提权闸不可用（%s）——判不了就不动" % str(_e)[:120]}
    if _el:
        _el.setdefault("via", "点并验")
        print(json.dumps(_el, ensure_ascii=False))
        return 2
    b0 = grab(); f0 = focus_name()
    u.SetCursorPos(a.x, a.y); time.sleep(0.12)
    u.mouse_event(0x0002, 0, 0, 0, 0); time.sleep(0.06); u.mouse_event(0x0004, 0, 0, 0, 0)
    try:
        _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "闸门.py"), "mark"],
                capture_output=True, timeout=10)
    except Exception:
        pass
    time.sleep(0.25)
    post_settle_ms = settle(1200)   # 点完也等动画收尾再比：拿「动画中间帧」和「静止帧」比会两头错
    b1 = grab(); f1 = focus_name()
    diff_pct = _ratio(b0, b1)
    focus_changed = (f0 != f1)
    # 2026-11-20 红队致命项：原来 changed = 像素变 or 焦点变 —— 点后台窗空白处只要焦点跳过去就报成功。
    # 现在：主判据仍是像素真的变；但允许「焦点跳了 + 像素超过静态下限」这一条，
    # 因为地址栏进编辑态只改一小块像素，用被动画抬高的 thr 会永远判不动（本次修的第二个坑）。
    # 这里用的是静态下限 a.thresh（不被噪声抬高），点后台窗空白处 diff_pct≈0，仍然判 false。
    changed = (diff_pct > thr) or (focus_changed and diff_pct > a.thresh)
    # ==== 效应器回读：验「目标状态成没成」，而不是「画面变没变」====
    expect_res = None
    goal_ok = changed
    if a.expect:
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        try:
            p = subprocess.run([sys.executable, os.path.join(here, '验.py'), a.expect,
                                '--timeout', str(a.wait)],
                               capture_output=True, text=True, encoding='utf-8', timeout=(a.wait / 1000.0) + 5)
            expect_res = json.loads((p.stdout or '{}').strip() or '{}')
        except Exception as e:
            expect_res = {'ok': False, 'err': str(e)[:120]}
        goal_ok = bool(expect_res.get('ok'))
    print(json.dumps({'ok': goal_ok, 'changed': changed, 'expect': expect_res, 'diff_pct': round(diff_pct, 5),
                      'thresh': round(thr, 5), 'noise': round(noise, 5),
                      'noise_raw': round(noise_raw, 5), 'noise_prev': (round(_last_noise, 5) if _last_noise is not None else None),
                      'noise_samples': noise_samples, 'settled_ms': settled_ms, 'post_settle_ms': post_settle_ms,
                      'thr_capped': thr_capped, 'focus_changed': focus_changed,
                      'focus_before': f0, 'focus_after': f1,
                      'at': [a.x, a.y], 'window': a.window or '(全屏)'}, ensure_ascii=False))
    # 2026-11-20 独立验收 F2/F3：原来永远 return 0，插件层把「进程退出码 0」当成功 → 失败报成功。
    # 现在按目标状态返回：有 --expect 就只认 goal_ok；没有 --expect 才退回「画面变了」
    return 0 if goal_ok else 1

if __name__ == '__main__':
    sys.exit(main())
