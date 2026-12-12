# -*- coding: utf-8 -*-
"""隔离验：HUD 盖在 (295,370,175,130)，直接问 _z_windows / _pixel_area_verdict 看见谁。"""
import ctypes
import os
import subprocess
import sys
import time

ctypes.windll.shcore.SetProcessDpiAwareness(2)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import importlib.util
from importlib.machinery import SourceFileLoader

name = "_spine_dbg"
loader = SourceFileLoader(name, os.path.join(HERE, "脊髓统.py"))
spec = importlib.util.spec_from_loader(name, loader)
mod = importlib.util.module_from_spec(spec)
sys.modules[name] = mod
loader.exec_module(mod)

edge = mod._hwnd_for_title("T15 网页靶")
print("edge_hwnd", edge, flush=True)
_h0, im0 = mod._hash_region((295, 370, 470, 500))
print("before", _h0, flush=True)
im0.save(os.path.join(os.environ["TEMP"],"t15_im0.png"))

p = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(HERE, "_浮层_t15.py"),
                      "295", "370", "175", "130", "transparent"],
                     creationflags=0x00000008, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1.5)
_h1, im1 = mod._hash_region((295, 370, 470, 500))
print("after", _h1, flush=True)
im1.save(os.path.join(os.environ["TEMP"],"t15_im1.png"))
zs = mod._z_windows()
print("z_total", len(zs), flush=True)
hits = [w for w in zs if w["l"] <= 380 < w["r"] and w["t"] <= 440 < w["b"]][:3]
print("top_at_380_440", [(w["cls"], w["title"][:20], w["pid"], w["transparent"]) for w in hits], flush=True)
v = mod._pixel_area_verdict(im0, im1, (295, 370, 470, 500), edge)
print("verdict", v.get("verdict"), v.get("trusted"), v.get("points"), v.get("foreign_pts"),
      v.get("hit_rate"), flush=True)
print("owners", v.get("owners")[:5], flush=True)
print("foreign_sample", v.get("foreign_sample")[:3], flush=True)
p.terminate()
