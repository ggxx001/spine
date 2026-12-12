# -*- coding: utf-8 -*-
"""画面快环 v0.2：抓帧 + 变化检测 + YOLO 图标 + 模板学习/匹配 + 本地按键。

子命令：
  scan   看一眼：YOLO 图标 top-k + 所有模板命中 + 变化区（相对上一张）
  watch  连续跑：L0 变化闸（不变化就跳过检测），报 fps / 检测次数 / 变化帧
  learn  教一个目标：--rect 或 --near 裁一块存成模板
  find   找模板：单尺度 matchTemplate，报框+分数+耗时
  tap    按键：本地 SendInput，过让位闸（她动键鼠 4 秒内不动）

只读 + 按键；不点鼠标、不改系统。
"""
import argparse, json, os, sys, time, ctypes
import numpy as np
import cv2
import mss
from ctypes import wintypes
from ultralytics import YOLO
HERE = os.path.dirname(os.path.abspath(__file__))   # fix-4：tap 的提权闸要 import 同目录 提权闸.py
ROOT = r"D:\嘎嘎大鱼\_tmp\快环模板"
MODEL_PATH = r"E:\models\OmniParser-v2\icon_detect\model.pt"
_user32 = ctypes.windll.user32

try:
    _MSS = mss.MSS()
except Exception:
    _MSS = mss.mss()

MON = {"left": 0, "top": 0, "width": 2560, "height": 1440}


def parse_rect(s):
    x, y, w, h = [int(v) for v in s.split(",")]
    return x, y, w, h


def imread(path):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite(path, img):
    ok, buf = cv2.imencode(os.path.splitext(path)[1], img)
    if not ok:
        raise RuntimeError("encode failed")
    buf.tofile(path)


def grab(mon=None):
    mon = mon or MON
    return np.asarray(_MSS.grab(mon))[:, :, :3]


# ---------- L0 变化检测 ----------
def motion(frame, prev, ds=0.25, thr_px=12, min_area=400):
    """返回 (变化分数, 变化区列表)。prev 为 None 时当作全变。"""
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=ds, fy=ds, interpolation=cv2.INTER_AREA)
    if prev is None:
        return 1.0, []
    d = cv2.absdiff(g, prev)
    mask = (d > thr_px).astype(np.uint8) * 255
    score = float(mask.mean() / 255.0)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(
        cv2.dilate(mask, np.ones((3, 3), np.uint8), 1), 8)
    regions = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area / (ds * ds):
            continue
        regions.append([int(x / ds), int(y / ds), int(w / ds), int(h / ds)])
    regions.sort(key=lambda r: r[2] * r[3], reverse=True)
    return score, regions[:5]


def gray_small(frame, ds=0.25):
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, None, fx=ds, fy=ds, interpolation=cv2.INTER_AREA)


# ---------- YOLO ----------
_model = None


def get_model():
    global _model
    if _model is None:
        _model = YOLO(MODEL_PATH)
        for _ in range(3):
            detect(np.zeros((720, 1280, 3), np.uint8), 640)
    return _model


def detect(frame, imgsz=640, conf=0.25):
    r = get_model().predict(frame, imgsz=imgsz, verbose=False, device="0", conf=conf)[0]
    out = []
    for b in r.boxes:
        x1, y1, x2, y2 = [float(v) for v in b.xyxy[0]]
        out.append({
            "box": [round(x1), round(y1), round(x2), round(y2)],
            "center": [round((x1 + x2) / 2), round((y1 + y2) / 2)],
            "area": round((x2 - x1) * (y2 - y1)),
            "conf": round(float(b.conf[0]), 3),
        })
    return out


def rank(boxes, w, h, topk, qrect=None):
    """注意力分：query 区域 > 中心偏置 > 面积 > 置信。给 qrect 时框内/近处加分。"""
    scored = []
    for b in boxes:
        cx, cy = b["center"]
        dx = abs(cx - w / 2) / (w / 2 + 1)
        dy = abs(cy - h / 2) / (h / 2 + 1)
        center_bias = 1 - min(1.0, (dx * dx + dy * dy) ** 0.5)
        area_norm = min(1.0, b["area"] / (w * h * 0.02))
        s = 0.5 * b["conf"] + 0.2 * center_bias + 0.3 * area_norm
        if qrect:
            qx, qy, qw, qh = qrect
            if qx <= cx <= qx + qw and qy <= cy <= qy + qh:
                s += 1.0
        scored.append((round(s, 3), b))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [{"score": s, **b} for s, b in scored[:topk]]


# ---------- 模板 ----------
def tpl_path(name):
    return os.path.join(ROOT, name + ".png")


def list_tpl():
    if not os.path.isdir(ROOT):
        return []
    return [f[:-4] for f in os.listdir(ROOT) if f.endswith(".png")]


def crop_around(frame, rect=None, near=None, size=48):
    if rect:
        x, y, w, h = parse_rect(rect)
    else:
        cx, cy = [int(v) for v in near.split(",")]
        x, y, w, h = cx - size // 2, cy - size // 2, size, size
    x, y = max(0, x), max(0, y)
    h_img, w_img = frame.shape[:2]
    w = min(w, w_img - x)
    h = min(h, h_img - y)
    if w <= 0 or h <= 0:
        raise ValueError("rect 超出画面")
    return frame[y:y + h, x:x + w].copy(), (x, y, w, h)


def match(frame, name, thr=0.75, scales=(1.0,), maxhits=3, search_width=1280):
    """先缩到 search_width 宽搜（大模板在 2560 上会慢到 200ms+），命中框再乘回来。"""
    tpl0 = imread(tpl_path(name))
    if tpl0 is None:
        raise FileNotFoundError("模板不存在：" + tpl_path(name))
    H, W = frame.shape[:2]
    ds = max(1.0, W / float(search_width))
    small = frame if ds == 1.0 else cv2.resize(frame, (max(1, int(W / ds)), max(1, int(H / ds))), interpolation=cv2.INTER_AREA)
    hits = []
    for sc in scales:
        tpl = tpl0 if sc == 1.0 else cv2.resize(tpl0, None, fx=sc, fy=sc)
        if ds != 1.0:
            tpl = cv2.resize(tpl, (max(1, int(tpl.shape[1] / ds)), max(1, int(tpl.shape[0] / ds))), interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        if th > small.shape[0] or tw > small.shape[1] or th < 4 or tw < 4:
            continue
        r = cv2.matchTemplate(small, tpl, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(r >= thr)
        for y, x in zip(ys, xs):
            hits.append({"name": name,
                         "box": [int(x * ds), int(y * ds), int((x + tw) * ds), int((y + th) * ds)],
                         "center": [int((x + tw / 2) * ds), int((y + th / 2) * ds)],
                         "score": round(float(r[y, x]), 3), "scale": sc})
    hits.sort(key=lambda h: h["score"], reverse=True)
    keep = []
    for h in hits:
        if all(abs(h["center"][0] - k["center"][0]) > 8 or abs(h["center"][1] - k["center"][1]) > 8 for k in keep):
            keep.append(h)
        if len(keep) >= maxhits:
            break
    return keep


# ---------- 按键 ----------
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


VK = {c: 0x41 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
VK.update({c: 0x30 + i for i, c in enumerate("0123456789")})
VK.update({
    "space": 0x20, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "backspace": 0x08,
    "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f24": 0x87, "w": 0x57, "a": 0x41, "s": 0x53, "d": 0x44,
})


def send_vk(vk, up=False):
    flags = 0x0002 if up else 0
    inp = INPUT(type=1, u=_INPUT_UNION(ki=KEYBDINPUT(vk, 0, flags, 0, None)))
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


_SENDS = []


def idle_ms():
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]
    lii = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    _user32.GetLastInputInfo(ctypes.byref(lii))
    tick = ctypes.windll.kernel32.GetTickCount()
    return tick - lii.dwTime, lii.dwTime


def last_input_is_ours():
    _, t = idle_ms()
    now = ctypes.windll.kernel32.GetTickCount()
    # 注入的输入也会刷新 GetLastInputInfo：3 秒内我们发过的按键算自己的
    return any(0 <= (t - s) % (2 ** 32) < 3000 for s in _SENDS[-5:])


def tap(keys, hold_ms=45, force=False):
    idle, _ = idle_ms()
    if idle < 4000 and not force and not last_input_is_ours():
        return {"ok": False, "reason": "她可能正在用键鼠（%dms 内有输入），让位" % idle, "idle_ms": idle}
    names = [k.strip().lower() for k in keys.split("+")]
    for n in names:
        if n not in VK:
            return {"ok": False, "reason": "未知键：%s" % n}
    # 2026-12-06 fix-4（C2）：提权闸——键发给焦点窗口，前台进程比本进程高就一个键都不发。
    # 上一版 tap 是生产入口（cmd_tap/服务队列都走它）却完全没有提权判定。
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import 提权闸 as _EG
        _el = _EG.for_fg()
    except Exception as _e:
        _el = {"ok": False, "need_user": True, "reason": "unknown_elevation",
               "why": "提权闸不可用（%s）——判不了就不发键" % str(_e)[:120]}
    if _el:
        _el.setdefault("via", "画面快环.tap")
        _el["keys"] = names
        return _el
    t0 = time.perf_counter()
    for n in names[:-1]:
        _SENDS.append(ctypes.windll.kernel32.GetTickCount())
        send_vk(VK[n], False)
    _SENDS.append(ctypes.windll.kernel32.GetTickCount())
    send_vk(VK[names[-1]], False)
    time.sleep(max(10, hold_ms) / 1000.0)
    for n in reversed(names):
        send_vk(VK[n], True)
    _SENDS.append(ctypes.windll.kernel32.GetTickCount())
    return {"ok": True, "keys": names, "hold_ms": hold_ms, "ms": round((time.perf_counter() - t0) * 1000, 1)}


# ---------- 子命令 ----------
def cmd_scan(args):
    frame = grab()
    t0 = time.perf_counter()
    boxes = detect(frame, args.imgsz, args.conf)
    t_det = (time.perf_counter() - t0) * 1000
    hits = []
    t_tpl = 0.0
    names = args.tpl.split(",") if args.tpl else list_tpl()
    for n in names:
        try:
            t1 = time.perf_counter()
            hs = match(frame, n, args.thr)
            t_tpl += (time.perf_counter() - t1) * 1000
            hits.extend(hs)
        except FileNotFoundError:
            pass
    qrect = parse_rect(args.qrect) if args.qrect else None
    res = {
        "ok": True,
        "grab_ms": None,
        "detect_ms": round(t_det, 1),
        "tpl_ms": round(t_tpl, 1),
        "boxes": len(boxes),
        "topk": rank(boxes, MON["width"], MON["height"], args.topk, qrect),
        "templates": names,
        "hits": hits,
    }
    print(json.dumps(res, ensure_ascii=False, indent=1) if args.json else json.dumps(res, ensure_ascii=False))


def cmd_watch(args):
    mon = MON
    get_model()
    detect(grab(), args.imgsz, args.conf)   # 预热，别把首次 2.3s 算进统计
    prev = None
    n = 0
    detected = 0
    skipped = 0
    loop_ms = []
    det_ms = []
    motion_scores = []
    t0 = time.time()
    last = None
    while time.time() - t0 < args.seconds:
        a = time.perf_counter()
        frame = grab(mon)
        g = time.perf_counter()
        gm = gray_small(frame)
        score = 0.0
        regions = []
        if prev is not None:
            score, regions = motion(frame, prev, thr_px=args.thr_px)
        changed = prev is None or score >= args.diff_thr
        boxes = []
        t_det = 0.0
        if changed or not args.gate:
            d0 = time.perf_counter()
            boxes = detect(frame, args.imgsz, args.conf)
            t_det = (time.perf_counter() - d0) * 1000
            det_ms.append(t_det)
            detected += 1
        else:
            skipped += 1
        prev = gm
        b = time.perf_counter()
        n += 1
        loop_ms.append((b - a) * 1000)
        motion_scores.append(round(score, 4))
        if changed:
            last = {"n": n, "motion": round(score, 4), "regions": regions[:3],
                    "boxes": len(boxes), "detect_ms": round(t_det, 1)}
    elapsed = time.time() - t0
    print(json.dumps({
        "fps": round(n / elapsed, 1),
        "frames": n,
        "detected": detected,
        "skipped": skipped,
        "skip_ratio": round(skipped / max(1, n), 3),
        "loop_avg_ms": round(sum(loop_ms) / len(loop_ms), 1),
        "loop_p95_ms": round(sorted(loop_ms)[int(len(loop_ms) * 0.95) - 1], 1) if loop_ms else None,
        "detect_avg_ms": round(sum(det_ms) / len(det_ms), 1) if det_ms else None,
        "motion_max": max(motion_scores) if motion_scores else None,
        "last_changed": last,
    }, ensure_ascii=False, indent=1))


def cmd_learn(args):
    frame = grab()
    crop, used = crop_around(frame, args.rect, args.near, args.size)
    os.makedirs(ROOT, exist_ok=True)
    path = tpl_path(args.name)
    imwrite(path, crop)
    print(json.dumps({"ok": True, "name": args.name, "path": path,
                      "rect": list(used), "size": [crop.shape[1], crop.shape[0]]},
                     ensure_ascii=False, indent=1))


def cmd_find(args):
    frame = grab()
    t0 = time.perf_counter()
    names = args.name.split(",") if args.name else list_tpl()
    hits = []
    for n in names:
        try:
            hits.extend(match(frame, n, args.thr, maxhits=args.maxhits, search_width=args.search_width))
        except FileNotFoundError as e:
            hits.append({"name": n, "error": str(e)})
    ms = round((time.perf_counter() - t0) * 1000, 1)
    ok = any("center" in h for h in hits)
    print(json.dumps({"ok": ok, "ms": ms, "hits": hits, "templates": list_tpl()},
                     ensure_ascii=False, indent=1))


def cmd_tap(args):
    print(json.dumps(tap(args.keys, args.hold, args.force), ensure_ascii=False, indent=1))


def scan_core(q):
    frame = grab()
    boxes = detect(frame, int(q.get("imgsz", 640)), float(q.get("conf", 0.25)))
    t0 = time.perf_counter()
    names = q.get("tpl", "").split(",") if q.get("tpl") else list_tpl()
    hits = []
    for n in names:
        try:
            hits.extend(match(frame, n, float(q.get("thr", 0.75)),
                              maxhits=int(q.get("maxhits", 3)),
                              search_width=int(q.get("search_width", 1280))))
        except FileNotFoundError:
            pass
    t_tpl = (time.perf_counter() - t0) * 1000
    qrect = parse_rect(q["qrect"]) if q.get("qrect") else None
    return {"ok": True, "detect_ms_tpl": round(t_tpl, 1), "boxes": len(boxes),
            "topk": rank(boxes, MON["width"], MON["height"], int(q.get("topk", 5)), qrect),
            "templates": names, "hits": hits}


def cmd_serve(args):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlparse, parse_qs

    get_model()
    detect(grab(), 640, 0.25)
    t_warm = time.time()

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            t0 = time.perf_counter()
            try:
                if u.path == "/ping":
                    res = {"ok": True, "uptime_s": round(time.time() - t_warm, 1), "templates": list_tpl()}
                elif u.path == "/scan":
                    res = scan_core(q)
                elif u.path == "/find":
                    frame = grab()
                    names = q.get("name", "").split(",") if q.get("name") else list_tpl()
                    hits = []
                    for n in names:
                        try:
                            hits.extend(match(frame, n, float(q.get("thr", 0.75)),
                                              maxhits=int(q.get("maxhits", 3)),
                                              search_width=int(q.get("search_width", 1280))))
                        except FileNotFoundError as e:
                            hits.append({"name": n, "error": str(e)})
                    res = {"ok": any("center" in h for h in hits), "hits": hits}
                elif u.path == "/learn":
                    frame = grab()
                    crop, used = crop_around(frame, q.get("rect"), q.get("near"), int(q.get("size", 48)))
                    os.makedirs(ROOT, exist_ok=True)
                    p = tpl_path(q["name"])
                    imwrite(p, crop)
                    res = {"ok": True, "name": q["name"], "path": p, "rect": list(used)}
                elif u.path == "/tap":
                    res = tap(q.get("keys", ""), int(q.get("hold", 45)), q.get("force") == "1")
                elif u.path == "/templates":
                    res = {"ok": True, "templates": list_tpl()}
                else:
                    res = {"ok": False, "error": "unknown path"}
            except Exception as e:
                res = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
            res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
            body = json.dumps(res, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    print(json.dumps({"ok": True, "port": args.port, "pid": os.getpid(),
                      "warm_s": round(time.time() - t_warm, 2)}, ensure_ascii=False), flush=True)
    srv.serve_forever()


def cmd_perf(args):
    frame = grab()
    get_model()
    detect(frame, args.imgsz, args.conf)
    t0 = time.perf_counter()
    for _ in range(10):
        detect(frame, args.imgsz, args.conf)
    print(json.dumps({"detect_avg_ms": round((time.perf_counter() - t0) * 100, 1),
                      "boxes": len(detect(frame, args.imgsz, args.conf))}, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan")
    p.add_argument("--tpl", default="")
    p.add_argument("--thr", type=float, default=0.75)
    p.add_argument("--topk", type=int, default=5)
    p.add_argument("--qrect", default="")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--conf", type=float, default=0.25)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("watch")
    p.add_argument("--seconds", type=float, default=5)
    p.add_argument("--diff-thr", type=float, default=0.002)
    p.add_argument("--thr-px", type=int, default=12)
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--conf", type=float, default=0.25)
    p.add_argument("--gate", type=int, default=1, help="1=不变化就跳过检测")

    p = sub.add_parser("learn")
    p.add_argument("name")
    p.add_argument("--rect", default="")
    p.add_argument("--near", default="")
    p.add_argument("--size", type=int, default=48)

    p = sub.add_parser("find")
    p.add_argument("--name", default="")
    p.add_argument("--thr", type=float, default=0.75)
    p.add_argument("--maxhits", type=int, default=3)
    p.add_argument("--search-width", type=int, default=1280)

    p = sub.add_parser("tap")
    p.add_argument("--keys", required=True)
    p.add_argument("--hold", type=int, default=45)
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8825)

    p = sub.add_parser("perf")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--conf", type=float, default=0.25)

    args = ap.parse_args()
    {"scan": cmd_scan, "watch": cmd_watch, "learn": cmd_learn,
     "find": cmd_find, "tap": cmd_tap, "perf": cmd_perf, "serve": cmd_serve}[args.cmd](args)


if __name__ == "__main__":
    main()
