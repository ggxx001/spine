# -*- coding: utf-8 -*-
"""诊断：网页视口 CSS↔物理换算。

用法：python _诊断_网页视口_20261128.py [窗口标题片段] [CDP端口]
给了端口就直连该端口（绕开 9223 被 DSH 占着的干扰），否则走 目标.web_page_for_window。
只读，不点任何东西。
"""
import ctypes
import importlib.util as il
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
spec = il.spec_from_file_location("spine_target", os.path.join(HERE, "目标.py"))
T = il.module_from_spec(spec)
spec.loader.exec_module(T)

frag = sys.argv[1] if len(sys.argv) > 1 else "Edge"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 0

win, err = T.pick_window(frag)
if not win:
    print("没找到窗口:", err)
    sys.exit(1)
print("窗口:", win["title"], "hwnd=", win["hwnd"], "rect=", win["rect"])

page = None
if port:
    try:
        lst = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=5).read())
        pages = [p for p in lst if p.get("type") == "page"]
        hit = [p for p in pages if frag in (p.get("title") or "")] or pages
        if hit:
            page = dict(hit[0], port=port, ws=hit[0]["webSocketDebuggerUrl"])
        else:
            print("端口 %d 上没有 page" % port)
    except Exception as e:
        print("端口 %d 查询失败: %s" % (port, e))
else:
    page, perr = T.web_page_for_window(win)
    if not page:
        print("page:", perr)

if not page:
    sys.exit(2)

c = T._cdp_mod().CDP(page["ws"], timeout=5)
d = c.eval("({iw:innerWidth, ih:innerHeight, dpr:devicePixelRatio, sx:screenX, sy:screenY,"
           " vv:(window.visualViewport?{w:visualViewport.width,h:visualViewport.height,"
           " scale:visualViewport.scale,ox:visualViewport.offsetLeft,oy:visualViewport.offsetTop}:null),"
           " ow:outerWidth, oh:outerHeight, sw:screen.width, sh:screen.height})")
print("page 度量:", json.dumps(d, ensure_ascii=False))

u32, wt = T.u32, T.wt
cr = wt.RECT()
u32.GetClientRect(int(win["hwnd"]), ctypes.byref(cr))
pt = wt.POINT(0, 0)
u32.ClientToScreen(int(win["hwnd"]), ctypes.byref(pt))
cw, ch = cr.right - cr.left, cr.bottom - cr.top
print("客户区: origin=%s size=%s" % ([pt.x, pt.y], [cw, ch]))

iw, ih = float(d.get("iw") or 0), float(d.get("ih") or 0)
if iw and ih:
    kx, ky = cw / iw, ch / ih
    print("客户区/视口: kx=%.4f ky=%.4f  (dpr=%.2f)" % (kx, ky, float(d.get("dpr") or 1)))
    print("若按 kx 换算：内容区应为 [%d,%d,%d,%d]（顶边 = 客户区底 - ih*kx）"
          % (pt.x, pt.y + ch - int(round(ih * kx)), int(round(iw * kx)), int(round(ih * kx))))

for r in T.win32_children(win["hwnd"]):
    if (r.get("c") or "") == "Chrome_RenderWidgetHostHWND":
        l, t, w, h = r["r"]
        print("  RWHW rect=%s kx=%.4f ky=%.4f" % ([l, t, w, h], (w / iw if iw else 0), (h / ih if ih else 0)))
