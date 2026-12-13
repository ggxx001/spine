
# -*- coding: utf-8 -*-
"""脊髓实时 HUD 试作：tail 运行\事件流.jsonl，start 就亮框，end 变色。
不动键鼠、点击穿透、不抢焦点。延迟写 运行\hud延迟.jsonl。
用法：python hud真流.py --secs 20
"""
import os, json, time, ctypes, argparse, datetime, statistics
import tkinter as tk

FILE = r"D:\嘎嘎大鱼\运行\事件流.jsonl"
LAT  = r"D:\嘎嘎大鱼\运行\hud延迟.jsonl"
SCALE = 1.5            # 150% 缩放：物理 → 逻辑
ap = argparse.ArgumentParser(); ap.add_argument("--secs", type=float, default=20.0)
a = ap.parse_args()

u32 = ctypes.windll.user32
W, H = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)

ACC = "#3CDCF0"; OK = "#4AD492"; ERR = "#FF5C70"

root = tk.Tk(); root.overrideredirect(True)
root.geometry(f"{W}x{H}+0+0"); root.attributes("-topmost", True)
KEY = "#FF00FE"
try: root.attributes("-transparentcolor", KEY)
except Exception: pass
cv = tk.Canvas(root, bg=KEY, highlightthickness=0, bd=0); cv.pack(fill="both", expand=True)

def click_through():
    hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
    ex = u32.GetWindowLongW(hwnd, -20)
    u32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)

def rrect(x0,y0,x1,y1,r,**kw):
    pts=[x0+r,y0, x1-r,y0, x1,y0, x1,y0+r, x1,y1-r, x1,y1, x1-r,y1, x0+r,y1, x0,y1, x0,y1-r, x0,y0+r, x0,y0]
    return cv.create_polygon(pts, smooth=True, **kw)

# ---- 窗口查找：find 动词的 target 现在只有 title ----
def rect_by_title(title):
    if not title: return None
    found = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        if not u32.IsWindowVisible(h): return True
        n = u32.GetWindowTextLengthW(h)
        if n:
            buf = ctypes.create_unicode_buffer(n+1)
            u32.GetWindowTextW(h, buf, n+1)
            if title[:6] in buf.value:
                r = ctypes.wintypes.RECT() if hasattr(ctypes,"wintypes") else None
                from ctypes import wintypes
                r = wintypes.RECT()
                u32.GetWindowRect(h, ctypes.byref(r))
                if r.right-r.left > 60 and r.bottom-r.top > 40:
                    found.append((r.left, r.top, r.right, r.bottom))
            return True
        return True
    u32.EnumWindows(cb, 0)
    return found[0] if found else None

stat = {"seen":0, "start":0, "end":0, "lat":[]}
pos = None
try:
    pos = os.path.getsize(FILE)
except Exception:
    pos = 0

@ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
def cb(h, l): return True

from ctypes import wintypes
def rect_by_title2(title):
    if not title: return None
    out=[]
    def _cb(h, l):
        if u32.IsWindowVisible(h):
            n=u32.GetWindowTextLengthW(h)
            if n:
                b=ctypes.create_unicode_buffer(n+1); u32.GetWindowTextW(h,b,n+1)
                if title[:6] in b.value:
                    r=wintypes.RECT(); u32.GetWindowRect(h, ctypes.byref(r))
                    if r.right-r.left>60 and r.bottom-r.top>40: out.append((r.left,r.top,r.right,r.bottom))
        return True
    u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(_cb), 0)
    return out[0] if out else None

boxes = {}   # trace -> (canvas items, rect)

def draw_box(rect, color, label):
    x0,y0,x1,y1 = [v/SCALE for v in rect]
    items=[]
    items.append(cv.create_rectangle(x0-6,y0-6,x1+6,y1+6, outline=color, width=2))
    for hx,hy in [(x0-6,y0-6),(x1+6,y0-6),(x0-6,y1+6),(x1+6,y1+6)]:
        items.append(cv.create_rectangle(hx-4,hy-4,hx+4,hy+4, fill="#FFFFFF", outline=color, width=2))
    items.append(cv.create_rectangle(x0-6, y0-30, x0-6+130, y0-8, fill=color, outline=color))
    items.append(cv.create_text(x0+2, y0-19, text=label, anchor="w", fill="#08111C", font=("Microsoft YaHei UI", 9, "bold")))
    return items

def drop(trace, after_ms=1200):
    if trace in boxes:
        items,_ = boxes.pop(trace)
        for it in items:
            try: cv.delete(it)
            except Exception: pass

def poll():
    global pos
    try:
        size = os.path.getsize(FILE)
        if size < pos: pos = 0                      # 被截断
        if size > pos:
            with open(FILE, "rb") as f:
                f.seek(pos); chunk = f.read(size-pos); pos = size
            for line in chunk.decode("utf-8", "ignore").splitlines():
                line=line.strip()
                if not line: continue
                try: ev = json.loads(line)
                except Exception: continue
                stat["seen"] += 1
                ph = ev.get("phase"); tr = ev.get("trace")
                try:
                    ts = datetime.datetime.strptime(ev["ts"], "%Y-%m-%d %H:%M:%S.%f").timestamp()
                except Exception:
                    ts = time.time()
                delay_ms = (time.time()-ts)*1000
                if ph == "start":
                    stat["start"] += 1; stat["lat"].append(round(delay_ms,1))
                    t = ev.get("target") or {}
                    rect = rect_by_title2(t.get("title") or "")
                    if rect:
                        boxes[tr] = (draw_box(rect, ACC, f'{ev.get("verb","")} · 定位中'), rect)
                elif ph == "end":
                    stat["end"] += 1; stat["lat"].append(round(delay_ms,1))
                    st = ev.get("state")
                    col = OK if st is True else (ERR if st is False else "#9AA7B8")
                    lab = f'{ev.get("verb","")} · {ev.get("ms","?")}ms · {"ok" if st is True else ("fail" if st is False else "unknown")}'
                    if tr in boxes:
                        rect = boxes[tr][1]
                        for it in boxes[tr][0]:
                            try: cv.delete(it)
                            except Exception: pass
                        boxes[tr] = (draw_box(rect, col, lab), rect)
                    root.after(1200, lambda t=tr: drop(t))
    except Exception as e:
        pass
    root.after(60, poll)

def finish():
    lat = sorted(stat["lat"])
    p50 = statistics.median(lat) if lat else None
    p95 = lat[int(len(lat)*0.95)-1] if len(lat) >= 2 else (lat[-1] if lat else None)
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "seen":stat["seen"], "start":stat["start"],
           "end":stat["end"], "n":len(lat), "p50_ms":p50, "p95_ms":p95,
           "max_ms":(lat[-1] if lat else None)}
    with open(LAT,"a",encoding="utf-8") as f: f.write(json.dumps(rec,ensure_ascii=False)+"\n")
    print(json.dumps(rec, ensure_ascii=False))
    root.destroy()

root.after(80, click_through)
root.after(200, poll)
root.after(int(a.secs*1000), finish)
root.mainloop()
