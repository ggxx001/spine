# -*- coding: utf-8 -*-
"""t15 / H-1：网页 CDP 路，浮层精确盖住**实测落点**，对照旧版/新版 effect 判定。

用法：python _测试_t15_H1_web.py
输出：D:\嘎嘎大鱼\_tmp\t15_H1_web.json + 终端两行
"""
import ctypes
import json
import os
import subprocess
import sys
import time

ctypes.windll.shcore.SetProcessDpiAwareness(2)
HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "脊髓统.py.bak-t15-20261202-011404")
NEW = os.path.join(HERE, "脊髓统.py")
FLOAT = os.path.join(HERE, "_浮层_t15.py")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
OUT = r"D:\嘎嘎大鱼\_tmp\t15_H1_web.json"

env = dict(os.environ)
env["SPINE_CDP_PORTS"] = "9444"


def run(script, verb_args):
    try:
        os.remove(os.path.join(HERE, "state", "repeat_guard.json"))
    except Exception:
        pass
    p = subprocess.run([sys.executable, "-X", "utf8", script] + verb_args,
                       capture_output=True, text=True, encoding="utf-8", errors="ignore", env=env)
    line = [l for l in p.stdout.splitlines() if l.strip().startswith("{")]
    d = json.loads(line[-1]) if line else {}

    def pack(dd):
        o = dd.get("spot_owners") or {}
        return {
            "ok": dd.get("ok"), "state": dd.get("state"), "effect": dd.get("effect"),
            "effect_raw": dd.get("effect_raw"), "at": dd.get("at"),
            "spot_changed_raw": dd.get("spot_changed_raw"),
            "spot_area_trusted": dd.get("spot_area_trusted"),
            "window_changed": dd.get("window_changed"),
            "owners": {k: o.get(k) for k in ("verdict", "trusted", "points", "foreign_pts",
                                             "hit_rate", "z_scanned", "granularity_px")},
            "why": o.get("why"),
            "foreign_sample": (o.get("foreign_sample") or [])[:2],
            "sampling": o.get("sampling"),
        }
    return pack(d)


# 1) 重开 Edge，固定窗口位置，保证视口映射稳定
subprocess.run("taskkill /F /IM msedge.exe /T", shell=True, capture_output=True)
time.sleep(2)
subprocess.Popen([sys.executable, "-X", "utf8", r"D:\嘎嘎大鱼\工具\起程序.py", EDGE,
                  "--remote-debugging-port=9444",
                  r"--user-data-dir=D:\嘎嘎大鱼\_tmp\edge_t15",
                  "file:///D:/嘎嘎大鱼/_tmp/t15_page.html"],
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(6)

u = ctypes.windll.user32
hwnd = 0
while not hwnd:
    hwnd = u.FindWindowW(None, "T15 网页靶")
    if not hwnd:
        time.sleep(0.5)
print("edge_hwnd", hwnd, flush=True)
print("setpos", u.SetWindowPos(ctypes.c_void_p(hwnd), None, 80, 80, 1200, 900, 0x0040), flush=True)
time.sleep(1.5)

res = run_by = None
p = subprocess.run([sys.executable, "-X", "utf8", os.path.join(HERE, "目标.py"), "resolve",
                    "--window", "T15 网页靶", "--name", "T15 按钮"],
                   capture_output=True, text=True, encoding="utf-8", errors="ignore", env=env)
d = json.loads([l for l in p.stdout.splitlines() if l.strip().startswith("{")][-1])
at = d.get("at") or d.get("center")
print("resolve_at", at, "rect", d.get("rect"), flush=True)

# 2) 浮层精确盖住落点框（±80/±60 的落点框）
cx, cy = int(at[0]), int(at[1])
fl = subprocess.Popen([sys.executable, "-X", "utf8", FLOAT,
                       str(cx - 90), str(cy - 70), "180", "140", "transparent"],
                      creationflags=0x00000008, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.2)
shot = os.path.join(r"D:\嘎嘎大鱼\_tmp", "t15_H1_covered.png")
subprocess.run([sys.executable, "-X", "utf8", "-c",
                "from PIL import ImageGrab;ImageGrab.grab(bbox=(%d,%d,%d,%d),all_screens=True).save(r'%s')"
                % (cx - 140, cy - 110, cx + 140, cy + 110, shot)], env=env)

old = run(OLD, ["click", "--window", "T15 网页靶", "--name", "T15 按钮"])
print("OLD", json.dumps(old, ensure_ascii=False), flush=True)
time.sleep(2.0)
new = run(NEW, ["click", "--window", "T15 网页靶", "--name", "T15 按钮"])
print("NEW", json.dumps(new, ensure_ascii=False), flush=True)

try:
    fl.terminate()
except Exception:
    pass
json.dump({"at": at, "old": old, "new": new, "shot": shot},
          open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved", OUT, flush=True)
