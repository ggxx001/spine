# -*- coding: utf-8 -*-
"""t19 对照：同两张图、同一块矩形，旧版 _pixel_area_verdict 说什么、新版说什么。

旧版用 .bak 直接载入（CLI 里的 pixeldiff 是 t19 才加的口，旧版没有）。
"""
import importlib.util
import io
import json
import os
import sys
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
OLD = os.path.join(HERE, "脊髓统.py.bak-t19-20261202-0145")
NEW = os.path.join(HERE, "脊髓统.py")


def load(path, name):
    loader = SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def main():
    shot = json.load(io.open(os.path.join(os.path.dirname(HERE), "_tmp", "t19_shot.json"),
                             encoding="utf-8"))
    from PIL import Image
    im0 = Image.open(shot["a"]).convert("RGB")
    im1 = Image.open(shot["b"]).convert("RGB")
    rect = shot["rect"]
    hwnd = shot["form"]
    out = {}
    for label, path, name in (("old", OLD, "_old_spine_t19"), ("new", NEW, "_new_spine_t19")):
        mod = load(path, name)
        v = mod._pixel_area_verdict(im0, im1, rect, hwnd)
        out[label] = {k: v.get(k) for k in ("verdict", "trusted", "points", "foreign_pts",
                                            "hit_rate", "target_child_pts", "truncated",
                                            "trunc_pts", "trunc", "why", "note")}
        out[label]["owners"] = (v.get("owners") or [])[:3]
    out["scene"] = {"images": [shot["a"], shot["b"]], "rect": rect, "hwnd": hwnd,
                    "overlay": shot["overlay"], "inner": shot["inner"]}
    p = os.path.join(os.path.dirname(HERE), "_tmp", "t19_对照.json")
    io.open(p, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, indent=1))
    for k in ("old", "new"):
        d = out[k]
        print("%-4s verdict=%-8s trusted=%-5s pts=%s foreign=%s hit=%s trunc=%s depth=%s" % (
            k, d["verdict"], d["trusted"], d["points"], d["foreign_pts"], d["hit_rate"],
            d["truncated"], (d.get("trunc") or {}).get("hit_depth")))
        print("     why=%s" % d.get("why"))
    print("->", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
