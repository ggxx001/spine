# 生成物，勿手改；源=工具/界面反射/探针.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# 探针.py —— 到一个没见过的界面，先「摸底」：把候选可点目标裁成模板存下来（不点）
# 用法: python 探针.py [--tag 界面名] [--want 30] [--conf 0.3]
import os, sys, json, time, argparse, urllib.request, subprocess
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
try:
    import 本地鉴权  # noqa: F401  （给访问 :8811 的请求自动加 token，服务开 SPINE_AUTH=on 时必需）
except Exception:
    pass
try:
    import 坐标 as _XY  # 2026-12-06：DPI/多屏唯一入口（回执里的 scale 每屏实查，不再写死）
except Exception:
    _XY = None
from PIL import Image, ImageGrab
BASE = os.environ.get("SPINE_HOME") or os.path.join(os.path.expanduser("~"), ".spine")
OUT = os.path.join(BASE, "训练", "ui-detect", "elements")


def _dpi_scale(rect_lwh):
    """该窗口所在屏的实际缩放（2026-12-06：每屏查，不再硬编码 1.4988）。

    rect 传 [l, t, w, h]（探针内部的口径）；换算成 [l,t,r,b] 再问 坐标，查不到返回 None
    （None 表示「不知道」，让调用方别拿它乘——不是 1.0）。
    """
    if _XY is None:
        return None
    try:
        l, t, w, h = [int(v) for v in list(rect_lwh)[:4]]
        return round(float(_XY.scale_for_rect([l, t, l + w, t + h])), 4)
    except Exception:
        return None

def _norm_title(s):
    """去掉零宽/格式字符并归一空白——Edge 的标题里夹着 U+200B，-like 永远匹配不上。"""
    if not s:
        return ''
    out = []
    for ch in s:
        o = ord(ch)
        if o in (0x200b, 0x200c, 0x200d, 0x200e, 0x200f, 0xfeff):
            continue
        out.append(ch)
    return ' '.join(''.join(out).split()).lower()

def list_windows():
    """[(hwnd, title, rect(l,t,w,h))]，只取可见且有标题的顶层窗口。"""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    if _XY is not None:
        try: _XY.ensure_aware("pmv2")   # 2026-12-06：走统一入口（原来只 SetProcessDPIAware=System 档）
        except Exception: pass
    else:
        u.SetProcessDPIAware()
    res = []
    class RECT(ctypes.Structure):
        _fields_ = [('L', ctypes.c_long), ('T', ctypes.c_long), ('R', ctypes.c_long), ('B', ctypes.c_long)]
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(h, b, n + 1)
                r = RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                w, ht = r.R - r.L, r.B - r.T
                if w > 0 and ht > 0:
                    res.append((int(h), b.value, [r.L, r.T, w, ht]))
        return True
    u.EnumWindows(EnumProc(cb), 0)
    return res

def win_rect(title):
    """按标题取窗口矩形（物理像素）。匹配规则：去掉零宽字符后做**子串**匹配（大小写无关），
    全标题、前缀、片段都能命中；多个命中取面积最大那个。"""
    want = _norm_title(title)
    if not want:
        return None
    hits = [w for w in list_windows() if want in _norm_title(w[1])]
    if not hits:
        return None
    hits.sort(key=lambda w: w[2][2] * w[2][3], reverse=True)
    return hits[0][2]

# 2026-12-12（execute-2 节点 1a12a1ca）：/icons 的等待必须有界。
#   现场：服务端 worker 卡死时，这里 urlopen 干等 180s 只等来一个空 body，
#   上层 120s 用例超时再叠上去，整条视觉链看起来像「跑不完」。
#   客户端超时 = 服务端硬闸（SPINE_SER_WAIT_S，默认 60s）+ 15s 余量；两边同一个环境变量一起调。
_SRV_WAIT_S = float(os.environ.get("SPINE_SER_WAIT_S") or 0) or 60.0
PROBE_TIMEOUT_S = float(os.environ.get("SPINE_PROBE_TIMEOUT_S") or 0) or (_SRV_WAIT_S + 15.0)

def icons(conf=0.3, want=30):
    body = json.dumps({"conf": conf, "want": want}).encode()
    req = urllib.request.Request("http://127.0.0.1:8811/icons", data=body,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=PROBE_TIMEOUT_S).read().decode("utf-8"))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="探针")
    ap.add_argument("--want", type=int, default=30)
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--window", default="", help="只在这个窗口范围内取候选")
    a = ap.parse_args()
    t0 = time.time()
    try:
        r = icons(a.conf, a.want)
    except Exception as e:
        # 读不到回执（服务端硬闸到点/服务没起）——对外就是「视觉链没应答」。
        print(json.dumps({"ok": False, "reason": "no_response", "tag": a.tag,
                          "why": "视觉链 %ds 未应答（POST /icons 没回执：%s）"
                                 % (int(PROBE_TIMEOUT_S), e)}, ensure_ascii=False))
        return 1
    if not r.get("ok"):
        # 服务端带了 reason/why 就原样透出（worker 档拿不到视觉模型时，它给的 why 仍说明是视觉链问题）；
        # 只回一个 error 字段的话，上层判据分不清「现场没有目标」和「视觉链没应答」，会当成未捕获异常。
        out = {"ok": False, "tag": a.tag,
               "reason": r.get("reason") or "no_response",
               "why": r.get("why") or ("视觉链没给候选：%s" % (r.get("error") or r.get("err") or "无回执"))}
        if r.get("error"):
            out["error"] = r["error"]
        print(json.dumps(out, ensure_ascii=False)); return 1
    shot = os.path.join(OUT, a.tag, "_screen.png")
    os.makedirs(os.path.dirname(shot), exist_ok=True)
    im = ImageGrab.grab(all_screens=True)
    im.save(shot)
    wr = win_rect(a.window) if a.window else None
    # 2026-11-19：指定了窗口却找不到 -> 直接报错，别静默退化成全屏（否则会学错地方）
    if a.window and not wr:
        print(json.dumps({"ok": False, "tag": a.tag, "why": "找不到窗口「%s」：名字写错或窗口已关；不会退化成全屏" % a.window}, ensure_ascii=False)); return 2
    items = []
    for i, b in enumerate(r.get("icons", []), 1):
        x, y, w, h = b["box"]
        if wr:
            wx, wy, ww, wh = wr
            # 只保留落在窗口内 80% 以上的框，坐标改写成相对窗口
            ix = max(0, min(x + w, wx + ww) - max(x, wx)); iy = max(0, min(y + h, wy + wh) - max(y, wy))
            if ix * iy < 0.8 * w * h: continue
            x, y = x - wx, y - wy
        x, y = max(0, x), max(0, y)
        if w < 8 or h < 8: continue
        name = "%02d_%.2f.png" % (i, b["score"])
        p = os.path.join(OUT, a.tag, name)
        im.crop((x, y, x + w, y + h)).save(p)
        # 2026-11-22（#48d0ac）：每条候选要能直接拿起点——窗口内坐标 + 屏幕坐标 + 中心点
        items.append({"file": name, "box": [x, y, w, h], "abs": b["box"], "score": b["score"],
                      "center": [x + w // 2, y + h // 2],
                      "center_abs": [b["box"][0] + w // 2, b["box"][1] + h // 2],
                      "name": "", "window": a.window or None})
    man = os.path.join(OUT, a.tag, "manifest.json")
    with open(man, "w", encoding="utf-8") as f:
        json.dump({"tag": a.tag, "window": a.window or None, "window_rect": wr, "at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
                   "screen": os.path.basename(shot), "count": len(items), "items": items}, f, ensure_ascii=False, indent=1)
    res = {"ok": True, "tag": a.tag, "count": len(items), "dir": os.path.join(OUT, a.tag),
           "ms": int((time.time() - t0) * 1000), "scores": [i["score"] for i in items[:6]],
           # 2026-11-22（#48d0ac）：把候选本身也带出去，否则调用方只能看到分数、点不了
           "items": items,
           "coord": {"box": "窗口内物理像素（相对窗口左上角）",
                     "center_abs": "屏幕物理像素，可直接给 spine click x/y",
                     "window_rect": wr,
                     "dpi_scale": _dpi_scale(wr),
                     "dpi_scale_note": "该窗口所在屏的实测缩放（scale_for_rect）；窗口内/屏幕坐标已是物理像素，不要再乘它",
                     "name": "name 目前为空，可用 spine learn --tag <tag> --index <n> 补名字"}}
    # 2026-11-19：指定窗口却一个候选也没有时，最可能是窗口被挡着（--window 是按屏幕区域裁图）
    if len(items) == 0 and a.window:
        res["why"] = "0 个候选：目标窗口可能被遮挡/不在前台（--window 按屏幕区域裁图，先切前台再探）"
    print(json.dumps(res, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())