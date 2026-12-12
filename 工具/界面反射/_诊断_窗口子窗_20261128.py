# -*- coding: utf-8 -*-
"""看 Edge 顶层窗口的子窗结构：哪些窗口有 Chrome_RenderWidgetHostHWND、多大。只读。"""
import importlib.util as il
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = il.spec_from_file_location("spine_target", os.path.join(HERE, "目标.py"))
T = il.module_from_spec(spec)
spec.loader.exec_module(T)

for w in T.enum_windows():
    if "Edge" not in w["title"] and "测试页" not in w["title"]:
        continue
    print("\n窗口:", w["title"][:70], "hwnd=", w["hwnd"], "rect=", w["rect"], "min=", w["minimized"])
    try:
        kids = T.win32_children(w["hwnd"])
    except Exception as e:
        print("  children 失败:", e)
        continue
    for r in kids:
        c = r.get("c") or ""
        if c == "Chrome_RenderWidgetHostHWND" or c.startswith("Chrome_"):
            print("   %-32s %s" % (c, r["r"]))
    rw = [r for r in kids if (r.get("c") or "") == "Chrome_RenderWidgetHostHWND"]
    print("   RWHW 数:", len(rw))
