# -*- coding: utf-8 -*-
"""快读.py —— 常驻读屏服务：一个请求 = 场景 + 定位 + 前后 diff

为什么：CLI 每起一次进程 2.2s，一圈四五个命令 = 十秒；常驻后一圈一个 HTTP 请求 ~200ms。

接口（GET，全部返回 JSON）：
  /ping                       活没活、已读几次
  /state?window=词           场景全量（区块 + 元素 + 屏幕坐标），顺手更新快照
  /q?text=词&top=5           语义定位（场景超过 1.5s 才重读）
  /diff                       重读一帧，和上次快照比：多了什么、少了什么、挪到哪
  /circle?text=词            一圈：diff + 定位，一次拿全（这是主接口）

判断仍归我：/diff 只回答「画面变了没变、变了哪块」，不回答「这样对不对」。
"""
import argparse, ctypes, json, os, sys, threading, time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import websocket

DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DIR)
import 场景 as SC
import 元素 as ELEM


class _LII(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwTime", wintypes.DWORD)]


def idle_ms():
    """她多久没动键鼠（毫秒）。让位闸用它：<4000ms 不点。"""
    li = _LII(); li.cbSize = ctypes.sizeof(_LII)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 10 ** 9
    return ctypes.windll.kernel32.GetTickCount() - li.dwTime


def cdp_cmd(target, method, params=None, timeout=10):
    ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=timeout, suppress_origin=True)
    try:
        ws.send(json.dumps({"id": 1, "method": method, "params": params or {}}))
        return json.loads(ws.recv())
    finally:
        ws.close()


def click_css(target, x, y):
    """在页面坐标（CSS px）点一下：按下+抬起，不碰真实鼠标。"""
    base = {"x": x, "y": y, "button": "left", "clickCount": 1}
    r1 = cdp_cmd(target, "Input.dispatchMouseEvent", dict(base, type="mousePressed"))
    r2 = cdp_cmd(target, "Input.dispatchMouseEvent", dict(base, type="mouseReleased"))
    return {"pressed": "error" not in r1, "released": "error" not in r2}

STATE = {
    "window": None,
    "t_read": 0.0,
    "scene": None,
    "sig": None,
    "reads": 0,
    "started": time.time(),
}
LOCK = threading.Lock()


def atom(it):
    return {"name": it["name"], "kind": it["kind"], "func": it["func"], "region": it["region"],
            "center": [it["screen"][0] + it["screen"][2] // 2, it["screen"][1] + it["screen"][3] // 2],
            "rect": it["screen"]}


def atoms_of(sc):
    return [atom(it) for it in sc["items"]]


def blocks_of(sc):
    return [{"id": b["id"], "label": b["label"], "parent": b.get("parent"),
             "rect": SC.css_to_screen(b["rect"], sc["frame"]), "count": b["count"], "use": b["use"]}
            for b in sc["blocks"]]


def read_scene(window=None, force=True):
    with LOCK:
        age = (time.perf_counter() - STATE["t_read"]) * 1000
        if not force and STATE["scene"] is not None and age < 1500 and (window in (None, STATE["window"])):
            return STATE["scene"], age, False
        t0 = time.perf_counter()
        sc = SC.build_scene(window=window)
        ms = (time.perf_counter() - t0) * 1000
        STATE["scene"] = sc
        STATE["window"] = sc["window"]
        STATE["t_read"] = time.perf_counter()
        STATE["sig"] = SC.screen_sig()
        STATE["reads"] += 1
        return sc, ms, True


def _snapshot():
    if STATE["scene"] is None:
        return None, 0.0
    return {"items": atoms_of(STATE["scene"]), "blocks": blocks_of(STATE["scene"])}, STATE["t_read"]


def js_eval(target, expr, timeout=10):
    r = cdp_cmd(target, "Runtime.evaluate", {"expression": expr, "returnByValue": True}, timeout)
    return (((r.get("result") or {}).get("result")) or {}).get("value")


ACTIVE_TAB_JS = ('(()=>{const t=[...document.querySelectorAll("[role=tab]")]'
                 '.find(x=>x.getAttribute("aria-selected")==="true");'
                 'return t?t.innerText.trim().replace(/\\s+/g," "):"none"})()')


def in_box(atom, box):
    x, y, w, h = box
    cx, cy = atom["center"]
    return x - 2 <= cx <= x + w + 2 and y - 2 <= cy <= y + h + 2


def box_view(atoms, box):
    return [(a["name"], a["kind"]) for a in atoms if in_box(a, box)]


def diff_against(snap, sc):
    """上次快照 vs 现在：元素按 名字+类型 配，中心偏 >3px 算挪；区块按 名字 配，矩形偏 >4px 算变。"""
    t0 = time.perf_counter()
    now_items = atoms_of(sc)
    if snap is None:
        return {"first": True, "changed": True, "items_added": [], "items_removed": [], "items_moved": [],
                "blocks_added": [], "blocks_removed": [], "blocks_changed": [],
                "counts": {"items": len(now_items)}, "ms": 0.0}
    old = snap["items"]
    pool = {}
    for o in old:
        pool.setdefault((o["name"], o["kind"]), []).append(o)
    unchanged = 0
    moved, added = [], []
    for n in now_items:
        lst = pool.get((n["name"], n["kind"]))
        if not lst:
            added.append(n); continue
        best = min(lst, key=lambda o: abs(o["center"][0] - n["center"][0]) + abs(o["center"][1] - n["center"][1]))
        lst.remove(best)
        dx = n["center"][0] - best["center"][0]; dy = n["center"][1] - best["center"][1]
        if abs(dx) > 3 or abs(dy) > 3:
            moved.append({"name": n["name"], "kind": n["kind"], "d": [dx, dy]})
        else:
            unchanged += 1
    removed = [o for lst in pool.values() for o in lst]
    oldb = {b["label"]: b for b in snap["blocks"]}
    nowb = {b["label"]: b for b in blocks_of(sc)}
    b_added = [b["label"] for k, b in nowb.items() if k not in oldb]
    b_removed = [k for k in oldb if k not in nowb]
    b_changed = []
    for k, b in nowb.items():
        o = oldb.get(k)
        if o and (abs(o["rect"][2] - b["rect"][2]) > 4 or abs(o["rect"][3] - b["rect"][3]) > 4 or
                  abs(o["rect"][0] - b["rect"][0]) > 4 or abs(o["rect"][1] - b["rect"][1]) > 4):
            b_changed.append({"label": k, "from": o["rect"], "to": b["rect"]})
    ms = (time.perf_counter() - t0) * 1000
    return {"first": False,
            "changed": bool(added or removed or moved or b_added or b_removed or b_changed),
            "items_added": added[:10], "items_removed": removed[:10], "items_moved": moved[:10],
            "blocks_added": b_added, "blocks_removed": b_removed, "blocks_changed": b_changed,
            "counts": {"items": len(now_items), "unchanged": unchanged,
                       "added": len(added), "removed": len(removed), "moved": len(moved)},
            "ms": round(ms, 2)}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query)
        win = qs.get("window", [None])[0]
        try:
            if u.path == "/ping":
                self._send({"ok": True, "reads": STATE["reads"], "window": STATE["window"],
                            "uptime_s": round(time.time() - STATE["started"], 1)})
            elif u.path == "/state":
                sc, ms, fresh = read_scene(win, force=True)
                self._send({"ok": True, "ms": round(ms, 1), "window": sc["window"], "fresh": fresh,
                            "frame": sc["frame"], "blocks": blocks_of(sc), "items": atoms_of(sc)})
            elif u.path == "/q":
                text = qs.get("text", [""])[0]
                top = int(qs.get("top", ["5"])[0])
                t0 = time.perf_counter()
                sc, ms, fresh = read_scene(win, force=False)
                res = SC.do_query(text, sc, top)
                self._send({"ok": True, "read_ms": round(ms, 1), "fresh": fresh,
                            "q_ms": round((time.perf_counter() - t0) * 1000, 2), **res})
            elif u.path == "/diff":
                snap, _ = _snapshot()
                t0 = time.perf_counter()
                sc, ms, fresh = read_scene(win, force=True)
                d = diff_against(snap, sc)
                self._send({"ok": True, "read_ms": round(ms, 1), "window": sc["window"],
                            "total_ms": round((time.perf_counter() - t0) * 1000, 1), **d})
            elif u.path == "/circle":
                text = qs.get("text", [""])[0]
                top = int(qs.get("top", ["3"])[0])
                t_start = time.perf_counter()
                snap, _ = _snapshot()
                sc, ms, fresh = read_scene(win, force=True)
                d = diff_against(snap, sc)
                hit = SC.do_query(text, sc, top) if text else None
                self._send({"ok": True, "read_ms": round(ms, 1), "window": sc["window"],
                            "total_ms": round((time.perf_counter() - t_start) * 1000, 1),
                            "diff": d, "hit": hit})
            elif u.path == "/click":
                text = qs.get("text", [""])[0]
                nth = int(qs.get("nth", ["0"])[0])
                t_start = time.perf_counter()
                snap, _ = _snapshot()
                sc, ms, fresh = read_scene(win, force=True)
                inreg = qs.get("in", [""])[0]
                res = SC.do_query(text, sc, 200 if inreg else max(nth + 1, 3))
                cands = res["top"] or []
                if inreg:
                    blk = next((b for b in blocks_of(sc) if b["label"] == inreg), None)
                    if blk is None:
                        self._send({"ok": False, "refused": "no_block", "in": inreg,
                                    "blocks": [b["label"] for b in blocks_of(sc)]}); return
                    bx = blk["rect"]
                    cands = [c for c in cands
                             if bx[0] <= c["rect_screen"][0] + c["rect_screen"][2] / 2 <= bx[0] + bx[2]
                             and bx[1] <= c["rect_screen"][1] + c["rect_screen"][3] / 2 <= bx[1] + bx[3]]
                    if not cands:
                        self._send({"ok": False, "refused": "not_in_region", "query": text,
                                    "in": inreg, "regions": sorted({i.get("region") or "" for i in sc["items"]})}); return
                if not cands:
                    self._send({"ok": False, "err": "定位为空", "query": text, "read_ms": round(ms, 1)}); return
                hit = cands[nth]
                minscore = float(qs.get("min_score", ["40"])[0])
                if float(hit.get("score") or 0) < minscore:
                    self._send({"ok": False, "refused": "low_score", "min_score": minscore,
                                "hit": hit, "candidates": cands,
                                "why": "分数太低，可能是猜的；要么换说法，要么显式 min_score 放低"}); return
                it = next((i for i in sc["items"] if i["name"] == hit["name"] and i["screen"] == hit["rect_screen"]), None)
                if it is None:
                    self._send({"ok": False, "err": "命中项对不回元素", "hit": hit}); return
                if ((it.get("merged") or "·" in hit["name"]) and it.get("role") != "tab"
                        and qs.get("allow_merged", ["0"])[0] != "1"):
                    self._send({"ok": False, "refused": "merged_name", "hit": hit,
                                "why": "这个名字是多个子元素拼出来的（如 概览 · 任务），点它等于点容器；换更准的说法，或显式 allow_merged=1"}); return
                im = idle_ms()
                if im < 4000:
                    self._send({"ok": False, "refused": "gate", "idle_ms": im,
                                "why": "她 4 秒内动过键鼠，让位", "hit": hit}); return
                target = ELEM.match_target(win) if win else ELEM.match_target(None)
                if not target:
                    self._send({"ok": False, "err": "没有 CDP 页面"}); return
                cx = it["rect"][0] + it["rect"][2] / 2.0
                cy = it["rect"][1] + it["rect"][3] / 2.0
                box = it["screen"]
                before_set = set(box_view(atoms_of(sc), box))
                clk = click_css(target, cx, cy)
                time.sleep(0.22)
                sc2, ms2, _ = read_scene(win, force=True)
                after_set = set(box_view(atoms_of(sc2), box))
                added = sorted(after_set - before_set)
                removed = sorted(before_set - after_set)
                appeared = (len(after_set) - len(before_set)) > 0
                d = diff_against(snap, sc2)
                sel_now = None
                if it.get("sel") is not None:
                    me = next((a for a in sc2["items"] if a["name"] == it["name"] and a.get("region") == it.get("region")), None)
                    sel_now = (me or {}).get("sel")
                active_tab = None
                try:
                    active_tab = js_eval(target, ACTIVE_TAB_JS)
                except Exception:
                    active_tab = None
                intended = (it["name"] or "").replace(" ", "")
                tab_ok = bool(active_tab and active_tab != "none" and active_tab.replace(" ", "") == intended)
                self._send({"ok": bool(clk.get("pressed")), "hit": hit, "idle_ms": im,
                            "click": clk, "css": [round(cx, 1), round(cy, 1)],
                            "target_box": box,
                            "target": {"changed": bool(added or removed) or tab_ok, "appeared": appeared,
                                       "added": added[:6], "removed": removed[:6],
                                       "sel_before": it.get("sel"), "sel_after": sel_now,
                                       "active_tab": active_tab, "intended": it["name"]},
                            "diff": d, "read_ms": round(ms, 1), "verify_ms": round(ms2, 1),
                            "total_ms": round((time.perf_counter() - t_start) * 1000, 1)})
            else:
                self._send({"ok": False, "err": "unknown path", "paths": ["/ping", "/state", "/q", "/diff", "/circle", "/click"]}, 404)
        except Exception as e:
            self._send({"ok": False, "err": "%s: %s" % (type(e).__name__, e)}, 500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8826)
    ap.add_argument("--window", default=None)
    a = ap.parse_args()
    if a.window:
        STATE["window"] = a.window
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    srv.daemon_threads = True
    print(json.dumps({"ok": True, "listen": "127.0.0.1:%d" % a.port}, ensure_ascii=False), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
