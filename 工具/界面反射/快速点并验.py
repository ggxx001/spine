# -*- coding: utf-8 -*-
# 快速点并验.py —— 进程内循环版：一次进程跑 N 次「点击→settle→verify」，
# 复用截图缓冲，去掉每次的子进程启动与重复截图开销。
# 2026-11-21 起因：P2 实测单次 6.2s(P50)，其中 1.9–4.6s 是进程/启动/截图开销。
#
# 用法：
#   python 快速点并验.py --x 900 --y 500 --window "记事本" --n 20 [--expect fg-title:记事本]
#   python 快速点并验.py --selftest          # 不碰屏幕，用合成帧验算法
import argparse, ctypes, json, os, statistics, sys, time
from ctypes import wintypes

PATCH = None

def _dpi():
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try: ctypes.windll.user32.SetProcessDPIAware()
        except Exception: pass

def grab(rect=None):
    """抓一帧，返回 PIL Image；rect=(l,t,w,h) 可裁剪。"""
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True) if rect is None else ImageGrab.grab(bbox=(rect[0], rect[1], rect[0]+rect[2], rect[1]+rect[3]))
    return img.convert('L')

def ratio(a, b, tol=12):
    """两帧差异像素占比（与 点并验.py 同口径：灰度 |Δ|>tol 的像素比例）"""
    if a.size != b.size: return 1.0
    pa, pb = a.tobytes(), b.tobytes()
    n = len(pa)
    diff = sum(1 for x, y in zip(pa, pb) if abs(x - y) > tol)
    return diff / n

class ElevationBlocked(Exception):
    """提权闸拒绝：带拒绝回执，由 main 原样透出（rc=2），一个字节都不发。"""

    def __init__(self, receipt):
        super().__init__("elevated_target")
        self.receipt = receipt


def _elevation_refusal(x, y):
    """落点窗口比本进程高 → 返回拒绝回执；放行 → None。
    判据只有一份：坐标.elevation_gate_hwnd（经 提权闸.for_point 定位）。
    2026-12-06 fix-4（C2）：这条路径原来裸发 SetCursorPos+mouse_event，没有提权判定。"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import 提权闸 as EG
    except Exception as e:
        return {"ok": False, "need_user": True, "reason": "unknown_elevation",
                "why": "提权闸不可用（%s）——判不了就不动" % str(e)[:120], "via": "快速点并验"}
    d = EG.for_point(x, y)
    if d:
        d.setdefault("via", "快速点并验")
    return d


def click(x, y):
    _el = _elevation_refusal(x, y)
    if _el:
        raise ElevationBlocked(_el)
    u = ctypes.windll.user32
    u.SetCursorPos(int(x), int(y))
    u.mouse_event(0x0002, 0, 0, 0, 0)
    u.mouse_event(0x0004, 0, 0, 0, 0)

def settle(gap=0.12, eps=0.002, max_ms=2500, rect=None):
    t0 = time.time(); prev = grab(rect); samples = []
    while (time.time()-t0)*1000 < max_ms:
        time.sleep(gap)
        cur = grab(rect)
        d = ratio(prev, cur); samples.append(round(d*100, 4))
        prev = cur
        if d <= eps: break
    return round((time.time()-t0)*1000), samples

def hwnd_at(x, y):
    """Kimi 建议的第 3 条：验落点——WindowFromPoint 命中的 hwnd 是不是我们要点的窗口。"""
    u = ctypes.windll.user32
    class POINT(ctypes.Structure):
        _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]
    pt = POINT(int(x), int(y))
    u.WindowFromPoint.restype = wintypes.HWND
    return u.WindowFromPoint(pt)

def hwnd_root(h):
    """WindowFromPoint 命中的常是子窗口（如 DSH 里是 Chrome Legacy Window），
    要比对顶层窗口标题必须先取根（GA_ROOT=2）。"""
    u = ctypes.windll.user32
    u.GetAncestor.restype = wintypes.HWND
    return u.GetAncestor(h, 2) or h


def hwnd_title(h):
    n = ctypes.windll.user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    ctypes.windll.user32.GetWindowTextW(h, b, n + 1)
    return b.value


def fg_poll(want, ms=500, gap=0.025):
    """Kimi 建议的实现：点击后 20–30ms 轮询前台，只要在窗口内出现过目标标题 ≥1 次就算真。"""
    t0 = time.time(); seen = 0; titles = []
    while (time.time() - t0) * 1000 < ms:
        t = fg_title()
        titles.append(t[:24])
        if want.lower() in t.lower(): seen += 1
        time.sleep(gap)
    return seen, titles[-3:]

def fg_title():
    u = ctypes.windll.user32
    h = u.GetForegroundWindow()
    n = u.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n+1)
    u.GetWindowTextW(h, b, n+1)
    return b.value


def _uia_judge(x, y):
    """调用 判据uia.judge(x,y)（不改它的接口）；失败时返回保守的空结构。"""
    try:
        import sys as _sys
        _here = os.path.dirname(os.path.abspath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        import 判据uia as _u
        return _u.judge(x, y)
    except Exception as e:
        return {"ok": False, "why": "uia-unavailable: " + str(e)[:80],
                "ctype": "", "name": "", "contains": False, "ms": 0.0}

def selftest():
    from PIL import Image
    a = Image.new('L', (200, 100), 100)
    b = Image.new('L', (200, 100), 100)
    for x in range(0, 40): b.putpixel((x, 10), 200)
    r = ratio(a, b)
    assert abs(r - 40/20000) < 1e-9, r
    assert ratio(a, a) == 0.0
    print(json.dumps({'selftest': 'PASS', 'ratio_moved': round(r, 6), 'ratio_same': 0.0}))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--x', type=int); ap.add_argument('--y', type=int)
    ap.add_argument('--window', default=''); ap.add_argument('--n', type=int, default=10)
    ap.add_argument('--expect', default=''); ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--settle', action='store_true', help='只作等待：点前/点后各跑一次 settle，不参与成败')
    ap.add_argument('--out', default=r'D:\嘎嘎大鱼\交接\脊髓收尾-证据账.jsonl')
    a = ap.parse_args()
    if a.selftest: selftest(); return
    if a.x is None or a.y is None: print('need --x --y'); sys.exit(2)
    _dpi()
    rows = []
    for i in range(1, a.n+1):
        t0 = time.time()
        s_ms, samples, post = 0, [], []
        if a.settle:
            s_ms, samples = settle()          # 只作等待，不参与成败
        t1 = time.time()
        try:
            click(a.x, a.y)
        except ElevationBlocked as _eb:
            # 提权闸拒绝：一次都没点，直接以拒绝回执收场（不许继续循环假装点过）
            print(json.dumps(_eb.receipt, ensure_ascii=False))
            sys.exit(2)
        c_ms = round((time.time()-t1)*1000)
        jx = _uia_judge(a.x, a.y)
        judge = {'ctype': jx.get('ctype', ''), 'name': (jx.get('name') or '')[:40],
                 'contains': bool(jx.get('contains')), 'ms': round(float(jx.get('ms') or 0), 3)}
        if a.settle:
            post = settle(max_ms=1200)[1]     # 只作等待
        v_ms = max(0, round((time.time()-t1)*1000) - c_ms)
        ok = False; label = ''
        hit = hwnd_at(a.x, a.y)
        hit_root = hwnd_root(hit)
        hit_title = hwnd_title(hit_root) or hwnd_title(hit)
        if a.expect.startswith('uia:'):
            parts = a.expect.split(':', 2)
            want_type = parts[1].strip().lower()
            want_name = parts[2].strip().lower() if len(parts) > 2 else ''
            ok = bool(jx.get('ok')) and judge['contains'] and judge['ctype'].lower() == want_type \
                 and (want_name in judge['name'].lower() if want_name else True)
            if not ok: label = 'uia_mismatch:%s/%s' % (judge['ctype'] or '?', judge['name'] or '?')
        elif not a.expect:
            # 默认判据：UIA 判到「真是控件」才算成功（窗口/面板不算）
            ok = bool(jx.get('ok')) and judge['contains'] and judge['ctype'] not in ('WindowControl', 'PaneControl')
            if not ok: label = 'uia_not_control:%s' % (judge['ctype'] or '?')
        elif a.expect.startswith('hit:'):
            want = a.expect.split(':', 1)[1]
            ok = want.lower() in (hit_title or '').lower()
            if not ok: label = 'hit_wrong_window:' + (hit_title or '?')[:30]
        elif a.expect.startswith('fg-title:'):
            want = a.expect.split(':', 1)[1]
            seen, tail = fg_poll(want)
            ok = seen > 0
            if not ok: label = 'fg_never_seen:' + '|'.join(tail)
        elif a.expect.startswith('fg-stable:'):
            want = a.expect.split(':', 1)[1]
            got = fg_title()
            ok = want.lower() in got.lower()
            if not ok: label = 'fg_stable_mismatch:' + got[:30]
        else:
            label = 'unknown_expect:' + a.expect[:30]
        wall = round((time.time()-t0)*1000)
        row = {'i': i, 'phase': 'cold' if i <= 3 else 'hot', 'batch': 'P2-fast',
               'wall_ms': wall, 'click_ms': c_ms, 'settle_ms': s_ms, 'verify_ms': v_ms,
               'judge': judge, 'hit_hwnd': hit, 'hit_title': (hit_title or '')[:40],
               'pre_samples': samples, 'post_samples': post, 'ok': ok, 'fail_label': label,
               'ts': time.strftime('%Y-%m-%dT%H:%M:%S')}
        rows.append(row); print(json.dumps(row, ensure_ascii=False))

    def st(k, ph):
        v = sorted(r[k] for r in rows if r['phase'] == ph)
        if not v: return None
        pick = lambda q: v[min(len(v)-1, max(0, int(round(q*(len(v)-1)))))]
        return {'n': len(v), 'p50': pick(.5), 'p95': pick(.95)}
    hot = [r for r in rows if r['phase'] == 'hot']
    summary = {'hot': {k: st(k, 'hot') for k in ('wall_ms','click_ms','settle_ms','verify_ms')},
               'fail_rate': round(1 - sum(1 for r in hot if r['ok'])/len(hot), 3) if hot else None}
    with open(a.out, 'a', encoding='utf-8') as fh:
        fh.write(json.dumps({'batch': 'P2-fast', 'summary': summary}, ensure_ascii=False) + '\n')
        for r in rows: fh.write(json.dumps(r, ensure_ascii=False) + '\n')
    print('SUMMARY ' + json.dumps(summary, ensure_ascii=False))

if __name__ == '__main__':
    main()