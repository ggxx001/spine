# 惯用操作训练.py —— 批量跑「人类惯用操作」，每条留证据（2026-11-19）
import os, sys, json, time, argparse, subprocess, hashlib, importlib.util
import ctypes, ctypes.wintypes as wt
HERE = r'<SPINE_HOME>'
PY = r'C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe'
LOG = r'<WORKSPACE>\训练\惯用操作.jsonl'

u = ctypes.windll.user32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: u.SetProcessDPIAware()

def shot_hash():
    from PIL import ImageGrab
    im = ImageGrab.grab(all_screens=True)
    small = im.resize((160, 90))
    return hashlib.md5(small.tobytes()).hexdigest()[:10]

def focus(title):
    import uiautomation as ua
    ua.SetGlobalSearchTimeout(1.5)
    w = ua.WindowControl(searchDepth=1, RegexName='.*' + title + '.*')
    if not w.Exists(1, 1):
        return False, '找不到窗口'
    h = w.NativeWindowHandle
    u.ShowWindow(h, 9); time.sleep(0.35)
    u.keybd_event(0x12,0,0,0); u.keybd_event(0x12,0,2,0); time.sleep(0.15)
    u.SetForegroundWindow(h); time.sleep(0.5)
    return (u.GetForegroundWindow() == h), 'ok'

def run_ps(*args, timeout=60):
    r = subprocess.run(['pwsh','-NoProfile','-STA','-File', os.path.join(HERE,'动作.ps1')] + list(args),
                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()

def click_verified(x, y, window):
    r = subprocess.run([PY, os.path.join(HERE, '点并验.py'), '--x', str(x), '--y', str(y), '--window', window],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    for line in (r.stdout or '').splitlines():
        if line.strip().startswith('{'):
            try:
                d = json.loads(line); return d
            except Exception: pass
    return {'ok': False, 'why': (r.stderr or '')[-80:]}


def key_vk(key, mods=''):
    r = subprocess.run([PY, os.path.join(HERE, '按键.py'), '--key', key, '--mods', mods],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    for line in (r.stdout or '').splitlines():
        if line.strip().startswith('{'):
            try: return json.loads(line)
            except Exception: pass
    return {'ok': False, 'why': (r.stderr or '')[-80:]}


def one(name, title, act, expect_change=True, judge='change'):
    t0 = time.time()
    okf, msg = focus(title)
    if not okf:
        rec = {'op': name, 'window': title, 'ok': False, 'why': '置前失败:' + msg, 'ms': int((time.time()-t0)*1000)}
    else:
        h0 = shot_hash()
        rc, out = act()
        time.sleep(0.7)
        h1 = shot_hash()
        changed = h0 != h1
        if judge == 'exec':
            # 键盘类动作的判据是「执行成功」，不是「画面必须变」——Ctrl+A 只是选中，Esc 只是关层
            ok = (rc == 0)
        else:
            ok = (rc == 0) and (changed == expect_change)
        rec = {'op': name, 'window': title, 'ok': ok, 'judge': judge,
               'rc': rc, 'changed': changed, 'ms': int((time.time()-t0)*1000), 'out': out[-80:]}
    open(LOG, 'a', encoding='utf-8').write(json.dumps(rec, ensure_ascii=False) + '\n')
    return rec
# ---------- 动作表：每条都是「人怎么干」 ----------
# 前置：先把输入框点住（key_* 类动作被规则 locate-before-type 拦过，必须在前面补这一步）
CLICK_INPUT = lambda: run_ps('-Action','click','-X','1500','-Y','1240')

OPS = {
    'click_input':    {'focus': 'DeepSeek', 'kind': 'click', 'x': 1500, 'y': 1240},
    'click_sidebar':  {'focus': 'DeepSeek', 'kind': 'click', 'x': 340,  'y': 250},
    'key_escape':     {'focus': 'DeepSeek', 'kind': 'key',   'key': 'ESC'},
    'key_ctrl_a':     {'focus': 'DeepSeek', 'kind': 'key',   'key': 'A', 'mods': 'ctrl'},
    'scroll_down':    {'focus': 'DeepSeek', 'kind': 'ps',    'args': ['-Action','scroll','-Direction','down','-Amount','3']},
    'type_hi':        {'focus': 'DeepSeek', 'kind': 'ps',    'args': ['-Action','type','-Text','hi']},
}
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--op', default='')
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()
    names = [a.op] if a.op else list(OPS)
    rows = []
    for n in names:
        if n not in OPS:
            print('未知动作', n); continue
        o = OPS[n]
        if a.dry:
            print('[dry]', n, '→ window', o['focus'], '| expect_change', o['expect']); continue
        kind = o.get('kind', 'ps')
        if kind == 'click':
            okf, _ = focus(o['focus'])
            d = click_verified(o['x'], o['y'], o['focus'])
            r = {'op': n, 'window': o['focus'], 'ok': bool(d.get('changed')), 'judge': 'click_verified',
                 'changed': d.get('changed'), 'diff_pct': d.get('diff_pct'), 'noise': d.get('noise'),
                 'ms': 0, 'out': str(d.get('focus_after'))[:40]}
        elif kind == 'key':
            okf, _ = focus(o['focus'])
            d = key_vk(o['key'], o.get('mods', ''))
            r = {'op': n, 'window': o['focus'], 'ok': bool(d.get('ok')), 'judge': 'exec',
                 'changed': None, 'ms': 0, 'out': ('sent_to=' + str(d.get('sent_to'))[:30])}
        else:
            r = one(n, o['focus'], lambda: run_ps(*o['args']), True, 'change')
        rows.append(r)
        print('%-14s ok=%-5s changed=%-5s %4dms %s' % (r['op'], r['ok'], r.get('changed'), r['ms'], (r.get('why') or r.get('out') or '')[:40]))
    if rows:
        ok = sum(1 for r in rows if r['ok'])
        print('小结 %d/%d 通过 ｜ 日志 %s' % (ok, len(rows), LOG))

if __name__ == '__main__':
    raise SystemExit(main())