# -*- coding: utf-8 -*-
"""嘎嘎大鱼的手眼最小件 v2：截图 / 移动 / 点击 / 打字(Unicode) / 按键 / 找窗口。
DPI 精确到物理像素，SendInput 结构体按 Windows SDK 对齐（x64 = 40 字节）。"""
import ctypes, ctypes.wintypes as wt, time, sys, os, subprocess

u = ctypes.windll.user32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: pass

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]
class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]
class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]
class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]

def _send(inp):
    n = u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if n != 1:
        raise OSError("SendInput failed err=%d" % ctypes.get_last_error())
    return n

PERM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'perm.json')
REGION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screen-eye.json')
_last_cmd = time.time()   # 进程刚起来时先当作「刚动过」，免得第一条就被自己的心跳门挡住

class Blocked(RuntimeError):
    pass

def _perm():
    try:
        import json
        with open(PERM, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {"allow": True}

USER_IDLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'user_idle.json')

def _user_idle_ms():
    """优先用 input_watch.py 低级钩子的结果——它只算真人输入，
    不会把我自己 SendInput 出去的动作当成她在动。读不到才退回 GetLastInputInfo。"""
    try:
        import json
        with open(USER_IDLE, encoding='utf-8') as f:
            j = json.load(f)
        if time.time() * 1000 - int(j.get('at', 0)) < 3000:
            return int(float(j.get('idleSec', 0)) * 1000)
    except Exception:
        pass
    return None  # 读不到她的状态 → 调用方按 fail-closed 处理，绝不当成「她很闲」

def _real_idle_ms():
    """距离上一次「真实」键鼠输入多久。用 GetLastInputInfo。"""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [('cbSize', wt.UINT), ('dwTime', wt.DWORD)]
    try:
        li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not u.GetLastInputInfo(ctypes.byref(li)):
            return 999999
        k32 = ctypes.windll.kernel32
        now = int(k32.GetTickCount64()) if hasattr(k32, 'GetTickCount64') else int(k32.GetTickCount())
        return now - int(li.dwTime)
    except Exception:
        return 999999

def _region():
    """读屏幕之眼圈的允许区域；没圈（null）就不限制。"""
    try:
        import json
        with open(REGION_FILE, encoding='utf-8') as f:
            r = (json.load(f) or {}).get('region')
        if not r:
            return None
        if r.get('full'):
            return None
        if all(k in r for k in ('x', 'y', 'w', 'h')):
            return (int(r['x']), int(r['y']), int(r['x']) + int(r['w']), int(r['y']) + int(r['h']))
    except Exception:
        return None
    return None

def _in_region(x, y):
    r = _region()
    if r is None:
        return True
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]

def _gate(x=None, y=None):
    """动手前先过两道闸：① 主人用按钮允许了没；② 主人是不是正在用键鼠。"""
    global _last_cmd
    p = _perm()
    if not p.get("allow", True):
        raise Blocked("主人在按钮上停了操作权限，我先不动")
    if x is not None and y is not None and not _in_region(x, y):
        raise Blocked("目标点在允许区域之外，我不动")
    if x is None and y is None:
        cx, cy = pos()
        if not _in_region(cx, cy):
            raise Blocked("光标在允许区域之外，我不动")
    # 让位闸：她一动我就停，force 也不例外（force 只放过区域限制）。
    # 她停手 0.8 秒以上才算「轮到我」；她没停够就先等 8 秒，还不行就认输退出。
    deadline = time.time() + 8.0
    while True:
        idle = _user_idle_ms()
        if idle is None:
            raise Blocked("读不到她的键鼠状态（input_watch 没在跑），我先不动")
        if idle >= 4000:   # 她定的：她停手 4 秒后，才轮到我看/操作
            break
        if time.time() >= deadline:
            raise Blocked("她正在用键鼠（idle %dms，等了 %ds），我先不动" % (idle, int(time.time() - (deadline - 8.0))))
        time.sleep(0.25)

def _mark():
    global _last_cmd
    _last_cmd = time.time()

HUD_BEAT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hud_beat.txt')

HUD_PY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hud_cursor.py')
HUD_PROBE = None

HUD_ON = os.environ.get('GAGA_HUD', '1') != '0'

def _ensure_hud():
    """默认不挂悬浮框（主人说不好看）。要录屏演示时设 GAGA_HUD=1 才拉起。"""
    global HUD_PROBE
    if not HUD_ON:
        return
    _alive = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hud_on.txt')
    if os.path.exists(_alive) and time.time() - os.path.getmtime(_alive) < 5:
        return
    try:
        if HUD_PROBE is not None and HUD_PROBE.poll() is None:
            return
        import subprocess, sys
        HUD_PROBE = subprocess.Popen([sys.executable, HUD_PY], creationflags=0x08000000,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def _beat():
    """每次真的动手时戳一下，HUD 靠这个决定显不显示。"""
    try:
        with open(HUD_BEAT, 'w') as f:
            f.write(str(time.time()))
    except Exception:
        pass
    _ensure_hud()

def screen(): return (u.GetSystemMetrics(0), u.GetSystemMetrics(1))

def shot(path, scale=None):
    if not _perm().get("allow", True):
        raise Blocked("允许操作关着，我不看屏")
    from PIL import ImageGrab, Image
    im = ImageGrab.grab(all_screens=True)
    if scale and scale < 1:
        im = im.resize((int(im.width*scale), int(im.height*scale)), Image.LANCZOS)
    if path.lower().endswith(".jpg"):
        im.convert("RGB").save(path, quality=72)
    else:
        im.save(path)
    return im.size

def shot_crop(x, y, w, h, path, scale=1.0):
    """只截一块并缩放，省 token：一张 400×300 的图大约是全屏的 1/8。"""
    if not _perm().get("allow", True):
        raise Blocked("允许操作关着，我不看屏")
    from PIL import ImageGrab, Image
    im = ImageGrab.grab(bbox=(int(x), int(y), int(x) + int(w), int(y) + int(h)), all_screens=True)
    if scale and scale < 1:
        im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    if str(path).lower().endswith('.jpg'):
        im.convert('RGB').save(path, quality=72)
    else:
        im.save(path)
    return im.size

def pos():
    p = wt.POINT(); u.GetCursorPos(ctypes.byref(p)); return (p.x, p.y)

def move(x, y):
    _gate(x, y); _mark(); _beat()
    u.SetCursorPos(int(x), int(y)); time.sleep(0.04); return pos()

def click(x=None, y=None, button="left"):
    _gate(x, y); _mark(); _beat()
    if x is not None: move(x, y)
    down, up = ((0x0002, 0x0004) if button == "left" else (0x0008, 0x0010))
    i = INPUT(type=0); i.mi = MOUSEINPUT(0, 0, 0, down, 0, 0); _send(i)
    time.sleep(0.03)
    i = INPUT(type=0); i.mi = MOUSEINPUT(0, 0, 0, up, 0, 0); _send(i)
    time.sleep(0.12); return pos()

def type_text(text):
    _gate(); _mark(); _beat()
    cap = INPUT(type=0)  # reuse buffer
    for ch in text:
        for flags in (0x0004, 0x0004 | 0x0002):
            i = INPUT(type=1); i.ki = KEYBDINPUT(0, ord(ch), flags, 0, 0); _send(i)
        time.sleep(0.006)
    return len(text)

VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08, "space": 0x20,
      "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "pageup": 0x21, "pagedown": 0x22,
      "a": 0x41, "b": 0x42, "c": 0x43, "d": 0x44, "e": 0x45, "f": 0x46, "g": 0x47, "h": 0x48, "i": 0x49, "j": 0x4A,
      "k": 0x4B, "l": 0x4C, "m": 0x4D, "n": 0x4E, "o": 0x4F, "p": 0x50, "q": 0x51, "r": 0x52, "s": 0x53, "t": 0x54,
      "u": 0x55, "v": 0x56, "w": 0x57, "x": 0x58, "y": 0x59, "z": 0x5A, "del": 0x2E, "win": 0x5B}

def key(name):
    _gate(); _mark(); _beat()
    parts = name.split("+")
    names = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12}
    if len(parts) == 2:
        mod = names[parts[0]]
        k = VK.get(parts[1]) or ord(parts[1].upper())
        u.keybd_event(mod, 0, 0, 0); u.keybd_event(k, 0, 0, 0)
        time.sleep(0.03)
        u.keybd_event(k, 0, 2, 0); u.keybd_event(mod, 0, 2, 0)
    else:
        v = VK[name]
        u.keybd_event(v, 0, 0, 0); time.sleep(0.05); u.keybd_event(v, 0, 2, 0)
    time.sleep(0.1)

def windows():
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    out = []
    def cb(h, _):
        if u.IsWindowVisible(h):
            n = u.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
                r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
                pid = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                out.append({"hwnd": h, "pid": pid.value, "title": b.value,
                            "rect": [r.left, r.top, r.right, r.bottom]})
        return True
    u.EnumWindows(CB(cb), 0)
    return out

def focus(title_part=None, pid=None):
    hits = [w for w in windows() if (pid and w["pid"] == pid) or (title_part and title_part.lower() in w["title"].lower())]
    if not hits: return None
    h = hits[0]["hwnd"]
    u.ShowWindow(h, 5); u.AllowSetForegroundWindow(0xFFFFFFFF); time.sleep(0.1)
    u.BringWindowToTop(h); u.SetForegroundWindow(h); time.sleep(0.35)
    if u.GetForegroundWindow() != h:
        u.keybd_event(0x12, 0, 0, 0); u.keybd_event(0x12, 0, 2, 0); time.sleep(0.12)
        u.SetForegroundWindow(h); time.sleep(0.3)
    return hits[0]

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "info"
    if cmd == "shot": print(shot(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else None))
    elif cmd == "move": print(move(sys.argv[2], sys.argv[3]))
    elif cmd == "click": print(click(sys.argv[2], sys.argv[3]))
    elif cmd == "type": print(type_text(sys.argv[2]))
    elif cmd == "key": print(key(sys.argv[2]))
    elif cmd == "crop": print(shot_crop(*sys.argv[2:7]))
    elif cmd == "wins":
        for w in windows(): print(w["pid"], w["title"], w["rect"])
    else: print("screen", screen(), "cursor", pos(), "sizeof(INPUT)", ctypes.sizeof(INPUT))