# -*- coding: utf-8 -*-
"""t23 ㈢ 端到端：真跑一条 click（steps 是 int），看折叠后回执里有没有 steps_omitted / steps_kind。

靶子是自己起的「T23靶」窗口，点完就关；不动她的窗口。
"""
import ctypes
import io
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

ctypes.windll.shcore.SetProcessDpiAwareness(2)
u = ctypes.windll.user32
HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "_测试_t23_靶.py")
SPINE = os.path.join(HERE, "脊髓统.py")
if len(sys.argv) > 1:
    SPINE = sys.argv[1]
TOG = r"D:\嘎嘎大鱼\工具\_tmp\t23_toggle.txt"
OUT = os.path.join(HERE, "_tmp")


def _rect_of(title):
    hit = []

    def _cb(h, _l):
        if not u.IsWindowVisible(ctypes.c_void_p(int(h))):
            return True
        b = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(ctypes.c_void_p(int(h)), b, 200)
        if b.value == title:
            r = wintypes.RECT()
            u.GetWindowRect(ctypes.c_void_p(int(h)), ctypes.byref(r))
            hit.append([r.left, r.top, r.right, r.bottom])
        return True

    P = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    u.EnumWindows(P(_cb), 0)
    return hit[0] if hit else None


def main():
    io.open(TOG, "w", encoding="utf-8").write("0")
    pr = subprocess.Popen([sys.executable, "-X", "utf8", TARGET],
                          creationflags=0x00000008,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    r = None
    for _ in range(60):
        time.sleep(0.25)
        r = _rect_of("T23靶")
        if r:
            break
    if not r:
        pr.terminate()
        print(json.dumps({"ok": False, "why": "靶窗没起来"}, ensure_ascii=False))
        return 1
    cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
    p = subprocess.run([sys.executable, "-X", "utf8", SPINE, "click", "--window", "T23靶",
                        "--x", str(cx), "--y", str(cy), "--allow-now", "--allow-repeat"],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore")
    lines = [l for l in p.stdout.splitlines() if l.strip().startswith("{")]
    d = json.loads(lines[-1]) if lines else {}
    keep = {k: d.get(k) for k in ("ok", "state", "steps", "steps_kind", "steps_omitted",
                                 "full_hint", "ms", "found", "pixel_changed")}
    keep["_raw_keys"] = sorted(d.keys())
    p2 = os.path.join(OUT, "t23_steps_click.json")
    io.open(p2, "w", encoding="utf-8").write(json.dumps(keep, ensure_ascii=False, indent=1))
    print(json.dumps(keep, ensure_ascii=False, indent=1))
    print("->", p2)
    pr.terminate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
