# -*- coding: utf-8 -*-
"""脊髓实时 HUD：tail 事件流，start 就亮框，end 变色。
不动键鼠、点击穿透、不抢焦点。延迟写事件流同目录的 hud延迟.jsonl。

2026-12-13 fix-hud-unify：
  * 路径不再写死，一律走 `事件流.EV_PATH()`（`SPINE_EV_PATH` 可改）；
  * 坐标不再 `/SCALE`（SCALE=1.5 已删），改用事件 `target_rect` ÷ **实测** scale，
    取不到就 unknown 不画框（`hud_数据.box_of`）；
  * 绘制统一交 `hud_画.render`，与 `hud试作.py --fake` 是同一份代码。

用法：
  python hud真流.py --secs 20
  python hud真流.py --dry --tail 20      # 不开窗：把末尾事件算成的框打印出来（自证用）
"""
import argparse
import datetime
import json
import logging
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import hud_画
import hud_数据

log = logging.getLogger("hud真流")


# ---------------------------------------------------------------- 绘制（唯一入口 hud_画.render）

def paint(ov, frame):
    """一帧交给 hud_画.render。试作 --fake 走的也是这一个函数。"""
    return hud_画.render(ov.cv, frame)


def draw_box(ov, box, color, label):
    return paint(ov, hud_画.frame_真流(box, color, label))


def drop(ov, trace, after_ms=1200):
    if trace in boxes:
        items, _ = boxes.pop(trace)
        for it in items:
            try:
                ov.cv.delete(it)
            except Exception:
                pass


boxes = {}   # trace -> (canvas items, box)


# ---------------------------------------------------------------- 实时轮询

def poll(ov, st):
    try:
        path = hud_数据.ev_path()
        if path != st["path"]:
            # SPINE_EV_PATH 改了：跟过去，从新文件当前末尾开始，不回放旧账
            log.warning("事件流路径变了：%s → %s（从新文件末尾开始）", st["path"], path)
            st["path"] = path
            st["pos"] = hud_数据.size_of(path)
        evs, st["pos"] = hud_数据.read_since(path, st["pos"])
        for ev in evs:
            stat["seen"] += 1
            ph = ev.get("phase")
            tr = ev.get("trace")
            try:
                ts = datetime.datetime.strptime(ev["ts"], "%Y-%m-%d %H:%M:%S.%f").timestamp()
            except Exception:
                ts = time.time()
            delay_ms = (time.time() - ts) * 1000
            if ph == "start":
                stat["start"] += 1
                stat["lat"].append(round(delay_ms, 1))
                box = hud_数据.box_of(ev)
                if box["ltrb"]:
                    boxes[tr] = (draw_box(ov, box, hud_画.ACC,
                                          "%s · 定位中" % ev.get("verb", "")), box)
            elif ph == "end":
                stat["end"] += 1
                stat["lat"].append(round(delay_ms, 1))
                s = ev.get("state")
                col = hud_画.OKC if s is True else (hud_画.ERRC if s is False else hud_画.UNK)
                lab = "%s · %sms · %s" % (ev.get("verb", ""), ev.get("ms", "?"),
                                          "ok" if s is True else ("fail" if s is False else "unknown"))
                if tr in boxes:
                    box = boxes[tr][1]
                    for it in boxes[tr][0]:
                        try:
                            ov.cv.delete(it)
                        except Exception:
                            pass
                    boxes[tr] = (draw_box(ov, box, col, lab), box)
                ov.after(1200, lambda t=tr: drop(ov, t))
    except Exception as e:
        log.warning("poll 出错（继续跑）：%r", e)
    ov.after(60, lambda: poll(ov, st))


def finish(ov, st=None):
    lat = sorted(stat["lat"])
    p50 = statistics.median(lat) if lat else None
    p95 = lat[int(len(lat) * 0.95) - 1] if len(lat) >= 2 else (lat[-1] if lat else None)
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "seen": stat["seen"],
           "start": stat["start"], "end": stat["end"], "n": len(lat),
           "p50_ms": p50, "p95_ms": p95, "max_ms": (lat[-1] if lat else None)}
    hud_数据.log_latency(rec)
    print(json.dumps(rec, ensure_ascii=False))
    if ov is not None:
        ov.close()


# ---------------------------------------------------------------- 不开窗自证模式

def _r(v):
    return None if v is None else [round(x, 3) for x in v]


def dry(a):
    """不开窗：读末尾 N 条事件，把「算出来的框」和「事件自带的逻辑坐标」一起打印。"""
    path = hud_数据.ev_path()
    print(json.dumps({"ev_path": path, "lat_path": hud_数据.lat_path(),
                      "tail": a.tail}, ensure_ascii=False))
    for ev in hud_数据.tail(path, a.tail):
        ph = ev.get("phase")
        row = {"trace": ev.get("trace"), "phase": ph, "verb": ev.get("verb")}
        if ph == "start":
            box = hud_数据.box_of(ev)
            row.update({"rect": _r(box["ltrb"]), "scale": box["scale"],
                        "src": box["src"], "why": box["why"],
                        "target_rect": ev.get("target_rect")})
        else:
            pt, src = hud_数据.point_of(ev)
            row.update({"at_logical": (ev.get("at") or {}).get("logical"),
                        "at_physical": (ev.get("at") or {}).get("physical"),
                        "point": _r(pt), "src": src})
        print(json.dumps(row, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- 入口

stat = {"seen": 0, "start": 0, "end": 0, "lat": []}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=float, default=20.0)
    ap.add_argument("--dry", action="store_true", help="不开窗，只把末尾事件算成框打印")
    ap.add_argument("--once", action="store_true", help="同 --dry（兼容叫法）")
    ap.add_argument("--tail", type=int, default=20, help="--dry 时读末尾几条事件")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    if a.dry or a.once:
        return dry(a)

    ov = hud_画.Overlay()          # 真流不给 alpha（与合并前一致）
    st = {"path": hud_数据.ev_path(), "pos": hud_数据.size_of(hud_数据.ev_path())}
    ov.schedule_click_through(80)
    ov.after(200, lambda: poll(ov, st))
    ov.after(int(a.secs * 1000), lambda: finish(ov, st))
    ov.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
