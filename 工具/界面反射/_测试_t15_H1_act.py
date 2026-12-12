# -*- coding: utf-8 -*-
"""t15 / H-1 对照：click 走 CDP（source=web）时，落点上有 WS_EX_TRANSPARENT 分层浮层在动。

旧版：屏幕 hash 变了就当 effect=screen（没问这块像素是谁的）
新版：变化像素的最顶层全是浮层 → spot_area_trusted=false，effect 不进判定（只留 effect_raw）
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "脊髓统.py.bak-t15-20261202-011404")
NEW = os.path.join(HERE, "脊髓统.py")
FLOAT = os.path.join(HERE, "_浮层_t15.py")

env = dict(os.environ)
env["SPINE_CDP_PORTS"] = "9444"

KEEP = ("ok", "state", "channel", "effect", "effect_raw", "effect_hint",
        "spot_changed_raw", "spot_area_trusted", "hash_before", "hash_after",
        "window_changed", "pixel_changed", "click_via", "web")


def run(script, tag):
    # 测试专用：清掉重复闸历史（不改产品行为，只是让两版对同一落点各点一次）
    try:
        os.remove(os.path.join(HERE, "state", "repeat_guard.json"))
    except Exception:
        pass
    t0 = time.time()
    p = subprocess.run([sys.executable, "-X", "utf8", script, "click",
                        "--window", "T15 网页靶", "--name", "T15 按钮"],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore", env=env)
    wall = int((time.time() - t0) * 1000)
    line = [l for l in p.stdout.splitlines() if l.strip().startswith("{")]
    d = json.loads(line[-1]) if line else {}
    out = {k: d.get(k) for k in KEEP}
    o = d.get("spot_owners") or {}
    out["spot_owners"] = {k: o.get(k) for k in
                          ("verdict", "trusted", "points", "foreign_pts", "hit_rate", "why")}
    out["foreign_sample"] = (o.get("foreign_sample") or [])[:2]
    out["sampling"] = o.get("sampling")
    out["wall_ms"] = wall
    print(tag, json.dumps(out, ensure_ascii=False), flush=True)


fl = subprocess.Popen([sys.executable, "-X", "utf8", FLOAT, "295", "370", "175", "130", "transparent"],
                      creationflags=0x00000008, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.0)
run(OLD, "OLD")
time.sleep(2.0)
run(NEW, "NEW")
try:
    fl.terminate()
except Exception:
    pass
