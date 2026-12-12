# 按键.py —— 用 keybd_event 直接发按键（不走 SendKeys，不依赖前台窗口抢焦点）
# 用法: python 按键.py --key ESC | --key A --mods ctrl | --key TAB
import sys, json, time, argparse, ctypes, ctypes.wintypes as wt

VK = {'ESC': 0x1B, 'ENTER': 0x0D, 'TAB': 0x09, 'SPACE': 0x20, 'BACKSPACE': 0x08,
      'DELETE': 0x2E, 'UP': 0x26, 'DOWN': 0x28, 'LEFT': 0x25, 'RIGHT': 0x27,
      'HOME': 0x24, 'END': 0x23, 'PAGEUP': 0x21, 'PAGEDOWN': 0x22}
MOD = {'ctrl': 0x11, 'shift': 0x10, 'alt': 0x12, 'win': 0x5B}

def vk_of(name):
    n = name.strip().upper()
    if n in VK: return VK[n]
    if len(n) == 1: return ord(n)
    if n.startswith('F') and n[1:].isdigit(): return 0x6F + int(n[1:])
    raise SystemExit('不认识的键: ' + name)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', required=True)
    ap.add_argument('--mods', default='')
    a = ap.parse_args()
    u = ctypes.windll.user32
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: u.SetProcessDPIAware()
    fg = u.GetForegroundWindow()
    sb = ctypes.create_unicode_buffer(128); u.GetWindowTextW(fg, sb, 128)
    mods = [m.strip() for m in a.mods.split(',') if m.strip()]
    for m in mods:
        u.keybd_event(MOD[m], 0, 0, 0); time.sleep(0.03)
    vk = vk_of(a.key)
    u.keybd_event(vk, 0, 0, 0); time.sleep(0.04)
    u.keybd_event(vk, 0, 2, 0); time.sleep(0.03)
    for m in reversed(mods):
        u.keybd_event(MOD[m], 0, 2, 0); time.sleep(0.03)
    print(json.dumps({'ok': True, 'key': a.key, 'mods': mods, 'sent_to': sb.value[:40]}, ensure_ascii=False))
    return 0

if __name__ == '__main__':
    sys.exit(main())
