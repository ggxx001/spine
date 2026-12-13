# -*- coding: utf-8 -*-
"""recorder3.py —— 可分段的录屏：start / pause / resume / stop，最终自动拼成一个文件。
命令：往 C:\gdm\rec_cmd.txt 写一行字（utf-8-sig，写完会被删）。
状态：C:\gdm\rec_state.json（界面读它）。
"""
import ctypes, json, os, subprocess, time

FF = r'C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe'
OUTDIR = r'D:\嘎嘎大鱼\demo-mouse'
CMD = r'C:\gdm\rec_cmd.txt'
STATE = r'C:\gdm\rec_state.json'
LOG = r'C:\gdm\rec3.log'
FPS = 20

os.makedirs(OUTDIR, exist_ok=True)
S = {'state': 'idle', 'startedAt': 0, 'pausedAt': 0, 'pausedMs': 0, 'segs': [], 'file': ''}
proc = {'p': None}

def log(m):
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(time.strftime('%H:%M:%S ') + str(m) + '\n')
    except Exception:
        pass

def save():
    try:
        with open(STATE, 'w', encoding='utf-8') as f:
            json.dump(S, f, ensure_ascii=False)
    except Exception:
        pass


# ---------- 录制时自动让开：把不需要的窗口最小化，录完复原 ----------
import ctypes as _ct
from ctypes import wintypes as _wt

MINIMIZE_RULES = ['微信', 'WeChat', '钉钉', 'QQ', 'Telegram', 'Discord',
                  '文件资源管理器', 'File Explorer', 'Edge', 'Chrome', 'Firefox',
                  'Windows 输入体验', '设置']
minimized = []

def _enum():
    u = _ct.windll.user32
    u.GetWindowTextW.argtypes = [_wt.HWND, _wt.LPWSTR, _ct.c_int]
    out = []
    @_ct.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
    def cb(h, l):
        if u.IsWindowVisible(h) and not u.IsIconic(h):
            b = _ct.create_unicode_buffer(512)
            u.GetWindowTextW(h, b, 512)
            t = b.value.strip()
            if t:
                out.append((h, t))
        return True
    u.EnumWindows(cb, 0)
    return out

def quiet_down():
    u = _ct.windll.user32
    keep = ('直播姬', 'Livehime', 'Steam', 'OBS', '桌宠', '游戏')
    for h, t in _enum():
        if any(k.lower() in t.lower() for k in keep):
            continue
        if any(rule.lower() in t.lower() for rule in MINIMIZE_RULES):
            u.ShowWindow(h, 6)
            minimized.append(h)
    log('quiet: minimized %d' % len(minimized))

def restore_up():
    u = _ct.windll.user32
    for h in minimized:
        try:
            u.ShowWindow(h, 9)
        except Exception:
            pass
    log('quiet: restored %d' % len(minimized))
    minimized.clear()

# ---------- 缓存清理 ----------
KEEP_DAYS = 7
KEEP_MAX_BYTES = 5 * 1024 ** 3
KEEP_NEWEST = 8

def sweep():
    try:
        now = time.time()
        vids = []
        for fn in os.listdir(OUTDIR):
            p = os.path.join(OUTDIR, fn)
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            if fn.startswith('seg-') and (now - st.st_mtime > 24 * 3600):
                os.remove(p); log('sweep seg ' + fn); continue
            if fn.startswith('rec-') and fn.endswith('.mp4'):
                vids.append((st.st_mtime, st.st_size, p))
        vids.sort(reverse=True)
        total = sum(v[1] for v in vids)
        for i, (mt, sz, p) in enumerate(vids):
            if i >= KEEP_NEWEST or (now - mt > KEEP_DAYS * 86400) or (total > KEEP_MAX_BYTES and i >= 3):
                os.remove(p); total -= sz; log('sweep ' + os.path.basename(p))
    except Exception as e:
        log('sweep err ' + str(e))

def seg_path(i):
    return os.path.join(OUTDIR, 'seg-%s-%02d.mp4' % (time.strftime('%m%d-%H%M%S'), i))

def start_seg():
    idx = len(S['segs']) + 1
    out = seg_path(idx)
    args = [FF, '-y', '-hide_banner', '-loglevel', 'error', '-f', 'gdigrab',
            '-framerate', str(FPS), '-draw_mouse', '1', '-i', 'desktop',
            '-vf', 'scale=1600:-2', '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '23', '-pix_fmt', 'yuv420p', out]
    proc['p'] = subprocess.Popen(args, stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=0x08000000)  # CREATE_NO_WINDOW：别再弹控制台 */

    S['segs'].append(out)
    log('seg start -> ' + out)

def stop_seg():
    p = proc['p']
    if p and p.poll() is None:
        try:
            p.stdin.write(b'q'); p.stdin.flush()
        except Exception:
            p.terminate()
        try:
            p.wait(timeout=20)
        except Exception:
            p.kill()
    proc['p'] = None
    log('seg stop')

def do_start():
    if S['state'] == 'recording':
        return
    sweep()
    quiet_down()
    S.update({'state': 'recording', 'startedAt': time.time(), 'pausedAt': 0, 'pausedMs': 0, 'segs': [], 'file': ''})
    start_seg(); save(); log('start')

def do_pause():
    if S['state'] != 'recording':
        return
    stop_seg()
    S['state'] = 'paused'; S['pausedAt'] = time.time(); save(); log('pause')

def do_resume():
    if S['state'] != 'paused':
        return
    if S['pausedAt']:
        S['pausedMs'] += int((time.time() - S['pausedAt']) * 1000)
    S['pausedAt'] = 0; S['state'] = 'recording'
    start_seg(); save(); log('resume')

def do_stop():
    if S['state'] == 'idle':
        return
    stop_seg()
    segs = [s for s in S['segs'] if os.path.exists(s) and os.path.getsize(s) > 10000]
    final = ''
    if len(segs) == 1:
        final = os.path.join(OUTDIR, 'rec-%s.mp4' % time.strftime('%m%d-%H%M%S'))
        os.replace(segs[0], final)
    elif len(segs) > 1:
        lst = r'C:\gdm\rec3-list.txt'
        with open(lst, 'w', encoding='utf-8') as f:
            for s in segs:
                f.write("file '%s'\n" % s.replace('\\', '/'))
        final = os.path.join(OUTDIR, 'rec-%s.mp4' % time.strftime('%m%d-%H%M%S'))
        subprocess.run([FF, '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst, '-c', 'copy', final],
                   creationflags=0x08000000)  # CREATE_NO_WINDOW
        for s in segs:
            try: os.remove(s)
            except Exception: pass
    S.update({'state': 'idle', 'segs': [], 'file': final, 'startedAt': 0, 'pausedMs': 0, 'pausedAt': 0})
    save(); log('stop -> ' + str(final))
    restore_up()
    sweep()

def hotkey_down():
    """Ctrl+Alt+P 暂停/继续，Ctrl+Alt+S 停止（真人按键才可靠，合成按键抓不到）"""
    u = ctypes.windll.user32
    ctrl = u.GetAsyncKeyState(0x11) & 0x8000
    alt = u.GetAsyncKeyState(0x12) & 0x8000
    if not (ctrl and alt):
        return ''
    if u.GetAsyncKeyState(0x50) & 0x8000:
        return 'toggle'
    if u.GetAsyncKeyState(0x53) & 0x8000:
        return 'stop'
    return ''

log('recorder3 up'); save()
prev = ''
while True:
    if os.path.exists(CMD):
        try:
            v = open(CMD, encoding='utf-8-sig').read().strip().lower()
            os.remove(CMD)
            if v == 'start': do_start()
            elif v == 'pause': do_pause()
            elif v == 'resume': do_resume()
            elif v == 'stop': do_stop()
            elif v == 'toggle':
                (do_pause if S['state'] == 'recording' else do_start)()
            log('cmd ' + v)
        except Exception as e:
            log('cmd err ' + str(e))
    hk = hotkey_down()
    if hk and hk != prev:
        if hk == 'toggle':
            (do_pause if S['state'] == 'recording' else do_start)()
        elif hk == 'stop':
            do_stop()
        log('hotkey ' + hk)
    prev = hk
    time.sleep(0.15)
