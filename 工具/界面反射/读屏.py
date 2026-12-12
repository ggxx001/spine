# -*- coding: utf-8 -*-
"""读屏.py —— 快速读画面 + 三套坐标系对齐

坐标系（这是整件事的根）：
  A 屏幕物理像素：mss 抓到的、SendInput/SetCursorPos 用的
  B 窗口客户区物理像素 = A - (客户区左上角屏幕坐标)
  C 页面 CSS 像素：CDP/DOM 用的；B / dpr = C，C * dpr = B

命令：
  read    [--window 名]            快速读：DOM 语义树（区块→元素→干什么的），坐标给物理像素
  visual  [--window 名] [--out p]  纯视觉读：不靠 DOM，CV 分割 + 分类 button/text/icon/block
  eval    [--window 名]            用 DOM 当真值评 visual：召回/精确/类型一致率
  calib   [--window 名]            对齐验证：dpr、客户区原点、截图补丁偏移、hover 落点
  hit     --x 屏 --y 屏            CDP elementFromPoint：这个物理点上是谁
  move    --x 屏 --y 屏            鼠标移到物理点，回读实际位置
  where                            鼠标现在在哪
"""
import argparse, io, json, os, sys, time, base64, urllib.request
import numpy as np
import cv2
import mss
import websocket
from ctypes import wintypes
import ctypes

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import 区块 as BLK
import 元素 as ELEM

_user32 = ctypes.windll.user32
try:
    _MSS = mss.MSS()
except Exception:
    _MSS = mss.mss()
MON = {"left": 0, "top": 0, "width": 2560, "height": 1440}


def grab():
    return np.asarray(_MSS.grab(MON))[:, :, :3]


# ---------------- 窗口与坐标 ----------------
def find_hwnd_by_client(w, h):
    """按客户区物理尺寸找窗口（比标题稳）。"""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lp):
        if not _user32.IsWindowVisible(hwnd):
            return True
        r = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(r))
        if abs(r.right - w) <= 2 and abs(r.bottom - h) <= 2:
            found.append(hwnd)
        return True

    _user32.EnumWindows(cb, 0)
    return found[0] if found else None


def client_origin(hwnd):
    r = wintypes.RECT()
    _user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, r.right, r.bottom


def frames(target):
    d = json.loads(ELEM.eval_js(target, "JSON.stringify({dpr:devicePixelRatio,vw:innerWidth,vh:innerHeight,x:screenX,y:screenY,ox:outerWidth-innerWidth,oy:outerHeight-innerHeight})"))
    dpr = float(d["dpr"])
    vw, vh = int(d["vw"]), int(d["vh"])
    pw, ph = round(vw * dpr), round(vh * dpr)
    hwnd = find_hwnd_by_client(pw, ph)
    if hwnd:
        ox, oy, cw, ch = client_origin(hwnd)
    else:
        ox, oy = None, None
    return {"dpr": dpr, "vw": vw, "vh": vh, "phys": [pw, ph],
            "origin": [ox, oy], "hwnd": int(hwnd) if hwnd else None,
            "check": {"client_size_ok": hwnd is not None}}


def css_to_screen(rect, fr):
    ox, oy = fr["origin"]
    dpr = fr["dpr"]
    x, y, w, h = rect
    return [round(ox + x * dpr), round(oy + y * dpr), round(w * dpr), round(h * dpr)]


def screen_to_css(x, y, fr):
    ox, oy = fr["origin"]
    dpr = fr["dpr"]
    return [(x - ox) / dpr, (y - oy) / dpr]


# ---------------- 鼠标 ----------------
def set_cursor(x, y):
    # 2026-12-06 fix-4（C2）：读屏的 move/hover 落点会真动鼠标，先过提权闸
    # （判据只有一份：坐标.elevation_gate_hwnd，经 提权闸.for_point 定位）。拒绝就抛，不动。
    try:
        import 提权闸 as _EG
        _el = _EG.for_point(int(x), int(y))
    except Exception as _e:
        _el = {"ok": False, "need_user": True, "reason": "unknown_elevation",
               "why": "提权闸不可用（%s）——判不了就不动" % str(_e)[:120]}
    if _el:
        import json as _j
        _el.setdefault("via", "读屏.set_cursor")
        raise RuntimeError("提权闸拒绝：" + _j.dumps(_el, ensure_ascii=False))
    _user32.SetCursorPos(int(x), int(y))
    pt = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    return [pt.x, pt.y]


def get_cursor():
    pt = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    return [pt.x, pt.y]


# ---------------- DOM 读 ----------------
def dom_state(target, fr):
    expr = "(()=>{const B=%s;const E=%s;return JSON.stringify([B,E]);})()" % (BLK.JS_BLOCKS, ELEM.JS_ENUM)
    arr = json.loads(ELEM.eval_js(target, expr))
    d = json.loads(arr[0])
    ed = json.loads(arr[1])
    blocks = BLK.build(d)
    items = ed["items"]
    BLK.assign(items, blocks)
    for it in items:
        it["screen"] = css_to_screen(it["rect"], fr)
        it["func"] = BLK.func_of(it)
        it["region_suf"] = it.get("region") or ""
        it["region"] = BLK.REGION[it["region"]][0] if it.get("region") else ""
    return blocks, items, ed


def count_in(b, blocks, items):
    sufs = BLK.desc_sufs(b, blocks)
    return sum(1 for i in items if i.get("region_suf") in sufs)


def cmd_read(args):
    t0 = time.perf_counter()
    target = BLK.match(args.window or None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面")
    fr = frames(target)
    t_fr = (time.perf_counter() - t0) * 1000
    blocks, items, ed = dom_state(target, fr)
    t_dom = (time.perf_counter() - t0) * 1000
    data = {
        "ok": True, "window": target.get("title"), "frame": fr,
        "ms": {"probe": round(t_fr, 1), "read": round(t_dom, 1)},
        "blocks": [{"id": b["id"], "depth": b.get("depth", 0), "name": BLK.REGION[b["suf"]][0],
                    "use": BLK.REGION[b["suf"]][1], "parent": b["parent"],
                    "rect_screen": css_to_screen(b["rect"], fr),
                    "count": count_in(b, blocks, items)}
                   for b in blocks],
        "items": [{"kind": i["kind"], "name": i["name"], "func": i["func"], "region": i["region"],
                   "rect_screen": i["screen"],
                   "center_screen": [i["screen"][0] + i["screen"][2] // 2, i["screen"][1] + i["screen"][3] // 2]}
                  for i in items],
    }
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return
    print("窗口: %s  物理 %dx%d  dpr %.1f  原点 %s  读 %.0fms  区块 %d  元素 %d" % (
        data["window"], fr["phys"][0], fr["phys"][1], fr["dpr"], fr["origin"], data["ms"]["read"], len(blocks), len(items)))
    for b in data["blocks"]:
        rs = b["rect_screen"]
        print("%s%-9s 屏 %4d,%-4d %4dx%-4d  元素 %2d  → %s" % (
            "  " * b["depth"], b["name"], rs[0], rs[1], rs[2], rs[3], b["count"], b["use"]))
        if args.region and args.region in b["name"]:
            for i in data["items"]:
                if i["region"] == b["name"]:
                    print("    %s %-26s %-20s 中心 %d,%d" % (
                        "点" if i["kind"] == "interactive" else ("字" if i["kind"] == "text" else "图"),
                        i["name"][:24], i["func"][:18], i["center_screen"][0], i["center_screen"][1]))


# ---------------- 纯视觉 ----------------
def visual_boxes(frame, ds=0.5, min_area=120):
    small = cv2.resize(frame, None, fx=ds, fy=ds, interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    bg = cv2.medianBlur(g, 31)
    diff = cv2.absdiff(g, bg)
    thr = max(18, float(diff.mean() + 2.5 * diff.std()))
    mask = (diff > thr).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((4, 12), np.uint8))
    mask = cv2.dilate(mask, np.ones((2, 6), np.uint8), 1)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    edges = cv2.Canny(g, 60, 160)
    boxes = []
    for i in range(1, n):
        x, y, w, h, a = stats[i]
        if a < min_area or w < 8 or h < 6:
            continue
        if w * h > small.shape[0] * small.shape[1] * 0.6:
            continue
        sub = g[y:y + h, x:x + w]
        ed = edges[y:y + h, x:x + w]
        edge_density = float((ed > 0).mean())
        fill_std = float(sub.std())
        aspect = w / h
        # 分类（阈值按物理像素，ds=0.5 换回）
        ph, pw = h / ds, w / ds
        if pw * ph > 0.02 * frame.shape[0] * frame.shape[1] and edge_density < 0.04:
            typ = "block"
        elif ph <= 34 and aspect >= 1.6 and edge_density > 0.05:
            typ = "text"
        elif 30 <= ph <= 90 and 1.1 <= aspect <= 9 and edge_density < 0.10 and fill_std < 60:
            typ = "button"
        elif 16 <= ph <= 70 and 0.5 <= aspect <= 2.2 and edge_density > 0.04:
            typ = "icon"
        else:
            typ = "block"
        boxes.append({
            "type": typ, "box": [int(x / ds), int(y / ds), int(w / ds), int(h / ds)],
            "center": [int((x + w / 2) / ds), int((y + h / 2) / ds)],
            "edge_density": round(edge_density, 3), "fill_std": round(fill_std, 1),
            "aspect": round(aspect, 2)})
    boxes.sort(key=lambda b: (b["box"][1], b["box"][0]))
    return boxes, small


def cmd_visual(args):
    t0 = time.perf_counter()
    frame = grab()
    t_grab = (time.perf_counter() - t0) * 1000
    boxes, small = visual_boxes(frame, args.ds)
    t_cv = (time.perf_counter() - t0) * 1000
    res = {"ok": True, "ms": {"grab": round(t_grab, 1), "cv": round(t_cv, 1)},
           "count": len(boxes),
           "by_type": {k: sum(1 for b in boxes if b["type"] == k) for k in ("button", "text", "icon", "block")},
           "boxes": boxes[:args.limit]}
    if args.out:
        img = frame.copy()
        color = {"button": (0, 220, 0), "text": (0, 200, 255), "icon": (255, 160, 0), "block": (180, 120, 255)}
        for b in boxes:
            x, y, w, h = b["box"]
            cv2.rectangle(img, (x, y), (x + w, y + h), color[b["type"]], 2)
        cv2.imencode(".png", img)[1].tofile(args.out)
        res["out"] = args.out
    print(json.dumps(res, ensure_ascii=False, indent=1))


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = min(ax + aw, bx + bw) - max(ax, bx)
    iy = min(ay + ah, by + bh) - max(ay, by)
    if ix <= 0 or iy <= 0:
        return 0.0
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter)


def cmd_eval(args):
    target = BLK.match(args.window or None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面")
    fr = frames(target)
    blocks, items, _ = dom_state(target, fr)
    frame = grab()
    t0 = time.perf_counter()
    boxes, _ = visual_boxes(frame, args.ds)
    cv_ms = (time.perf_counter() - t0) * 1000

    def inside(pt, r):
        return r[0] <= pt[0] <= r[0] + r[2] and r[1] <= pt[1] <= r[1] + r[3]

    dom_btn = [i for i in items if i["kind"] == "interactive" and i["rect"][2] >= 16 and i["rect"][3] >= 12]
    dom_txt = [i for i in items if i["kind"] == "text"]
    vis_btn = [b for b in boxes if b["type"] == "button"]
    vis_txt = [b for b in boxes if b["type"] == "text"]

    strict = center = btn_hit = 0
    frag = []
    for d in dom_txt:
        c = (d["screen"][0] + d["screen"][2] / 2, d["screen"][1] + d["screen"][3] / 2)
        n_in = sum(1 for v in vis_txt if inside(c, v["box"]))
        if n_in:
            center += 1
            frag.append(n_in)
        if any(iou(d["screen"], v["box"]) >= 0.5 for v in vis_txt):
            strict += 1
    for d in dom_btn:
        c = (d["screen"][0] + d["screen"][2] / 2, d["screen"][1] + d["screen"][3] / 2)
        if any(inside(c, v["box"]) for v in vis_btn):
            btn_hit += 1

    print(json.dumps({
        "ok": True, "cv_ms": round(cv_ms, 1),
        "visual": {"button": len(vis_btn), "text": len(vis_txt), "all": len(boxes)},
        "dom": {"interactive": len(dom_btn), "text": len(dom_txt)},
        "text_recall_iou50": "%d/%d = %.0f%%" % (strict, len(dom_txt), 100.0 * strict / max(1, len(dom_txt))),
        "text_recall_center": "%d/%d = %.0f%%" % (center, len(dom_txt), 100.0 * center / max(1, len(dom_txt))),
        "text_fragments_per_line": round(sum(frag) / max(1, len(frag)), 1),
        "button_recall_center": "%d/%d = %.0f%%" % (btn_hit, len(dom_btn), 100.0 * btn_hit / max(1, len(dom_btn))),
    }, ensure_ascii=False, indent=1))


def cmd_calib(args):
    target = BLK.match(args.window or None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面")
    t0 = time.perf_counter()
    fr = frames(target)
    frame = grab()
    png = BLK.shot(target)
    shot_img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)

    # 候选：可交互元素，标 data-rdp 以便精确判定 hover
    js = """(()=>{const out=[];const VW=innerWidth,VH=innerHeight;
      const els=[...document.querySelectorAll('button,a,input,textarea,select,[role="button"],[role="tab"],[role="treeitem"],[role="menuitem"],[role="checkbox"],[role="combobox"],[contenteditable="true"]')];
      let k=0;
      for(const el of els){const r=el.getBoundingClientRect();
        if(r.width<40||r.height<18) continue;
        if(r.left<0||r.top<0||r.right>VW||r.bottom>VH) continue;
        const cx=r.left+r.width/2, cy=r.top+r.height/2;
        const hit=document.elementFromPoint(cx,cy);
        if(!hit || !(hit===el || el.contains(hit))) continue;
        const id='rdp'+k; el.setAttribute('data-rdp',id); k++;
        out.push({rdp:id,rect:[Math.round(r.left),Math.round(r.top),Math.round(r.width),Math.round(r.height)],
                  name:(el.getAttribute('aria-label')||el.innerText||'').trim().replace(/\s+/g,' ').slice(0,20)});}
      return JSON.stringify({n:k,items:out});})()"""
    cand = json.loads(BLK.ev(target, js))["items"]

    # 1) 截图补丁偏移：CDP 截图里的元素补丁，在 mss 全屏里找
    offs = []
    for it in cand[::max(1, len(cand) // 8)][:8]:
        x, y, w, h = it["rect"]
        px, py = round(x * fr["dpr"]), round(y * fr["dpr"])
        pw, ph = round(w * fr["dpr"]), round(h * fr["dpr"])
        cx, cy = px + pw // 2, py + ph // 2
        half_w, half_h = min(pw // 2, 40), min(ph // 2, 20)
        if half_w < 6 or half_h < 6:
            continue
        patch = shot_img[max(0, cy - half_h):cy + half_h, max(0, cx - half_w):cx + half_w]
        if patch.size == 0:
            continue
        small = cv2.resize(frame, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        ps = cv2.resize(patch, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        if ps.shape[0] >= small.shape[0] or ps.shape[1] >= small.shape[1]:
            continue
        r = cv2.matchTemplate(small, ps, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        offs.append({"name": it["name"], "score": round(mx, 3),
                     "dx": round(loc[0] / 0.5 - (cx - half_w), 1), "dy": round(loc[1] / 0.5 - (cy - half_h), 1)})
    good = [o for o in offs if o["score"] > 0.8]
    dxs = sorted(o["dx"] for o in good)
    dys = sorted(o["dy"] for o in good)
    med = lambda a: (a[len(a) // 2] if a else None)
    within = [o for o in good if abs(o["dx"]) <= 2 and abs(o["dy"]) <= 2]

    # 2) hover 落点：精确到 data-rdp
    hov = []
    try:
        for it in cand[::max(1, len(cand) // 6)][:6]:
            x, y, w, h = it["rect"]
            sx, sy = round(fr["origin"][0] + (x + w / 2) * fr["dpr"]), round(fr["origin"][1] + (y + h / 2) * fr["dpr"])
            set_cursor(sx, sy)
            time.sleep(0.05)
            v = BLK.ev(target, "JSON.stringify([...document.querySelectorAll(':hover')].map(e=>e.getAttribute('data-rdp')).filter(Boolean))")
            ids = json.loads(v) if v else []
            hov.append({"name": it["name"], "screen": [sx, sy], "hover_ids": ids, "expect": it["rdp"],
                        "hit": it["rdp"] in ids})
    except Exception as e:
        hov = [{"error": "%s: %s" % (type(e).__name__, e)}]
    finally:
        set_cursor(args.restore_x, args.restore_y)

    print(json.dumps({
        "ok": True,
        "frame": fr,
        "viewport_css": [fr["vw"], fr["vh"]],
        "viewport_phys": fr["phys"],
        "origin_screen": fr["origin"],
        "dpr": fr["dpr"],
        "shot_size": [shot_img.shape[1], shot_img.shape[0]],
        "patch": {"n": len(offs), "matched": len(good), "within_2px": len(within),
                  "median_dx": med(dxs), "median_dy": med(dys)},
        "patch_offsets": offs,
        "hover": hov,
        "hover_ok": "%d/%d" % (sum(1 for h in hov if h.get("hit")), len([h for h in hov if "hit" in h])),
        "ms": round((time.perf_counter() - t0) * 1000, 1),
    }, ensure_ascii=False, indent=1))


def cmd_hit(args):
    target = BLK.match(args.window or None)
    if not target:
        raise SystemExit("没有匹配的 CDP 页面")
    fr = frames(target)
    cx, cy = screen_to_css(args.x, args.y, fr)
    js = "(()=>{const e=document.elementFromPoint(%f,%f);if(!e)return 'null';const t=(e.innerText||'').trim().replace(/\\s+/g,' ').slice(0,40);return JSON.stringify({tag:e.tagName.toLowerCase(),cls:(e.className||'').toString().slice(0,60),text:t,aria:e.getAttribute('aria-label')||'',role:e.getAttribute('role')||''})})()" % (cx, cy)
    v = BLK.ev(target, js)
    print(json.dumps({"ok": True, "screen": [args.x, args.y], "css": [round(cx, 1), round(cy, 1)],
                      "element": json.loads(v) if v and v != "null" else None}, ensure_ascii=False, indent=1))


def cmd_move(args):
    print(json.dumps({"ok": True, "asked": [args.x, args.y], "now": set_cursor(args.x, args.y)}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("read"); r.add_argument("--window", default=""); r.add_argument("--json", action="store_true"); r.add_argument("--region", default="")
    v = sub.add_parser("visual"); v.add_argument("--window", default=""); v.add_argument("--out", default="")
    v.add_argument("--ds", type=float, default=0.5); v.add_argument("--limit", type=int, default=60)
    e = sub.add_parser("eval"); e.add_argument("--window", default=""); e.add_argument("--ds", type=float, default=0.5)
    c = sub.add_parser("calib"); c.add_argument("--window", default="")
    c.add_argument("--restore-x", type=int, default=1200); c.add_argument("--restore-y", type=int, default=700)
    h = sub.add_parser("hit"); h.add_argument("--x", type=int, required=True); h.add_argument("--y", type=int, required=True)
    h.add_argument("--window", default="")
    m = sub.add_parser("move"); m.add_argument("--x", type=int, required=True); m.add_argument("--y", type=int, required=True)
    sub.add_parser("where")
    args = ap.parse_args()
    if args.cmd == "where":
        print(json.dumps({"ok": True, "cursor": get_cursor()}, ensure_ascii=False))
        return
    {"read": cmd_read, "visual": cmd_visual, "eval": cmd_eval, "calib": cmd_calib,
     "hit": cmd_hit, "move": cmd_move}[args.cmd](args)


if __name__ == "__main__":
    main()