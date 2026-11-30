# 元素库回归.py —— 对当前窗口跑一遍 active 元素的多尺度 find，出通过率
# 用法: python 元素库回归.py [--limit 60] [--tag DSH] [--out 结果.json]
import sys, json, os, time, argparse, subprocess, ctypes, ctypes.wintypes as wt
try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
LIB = os.path.join(HERE, '学习到的元素.json')

def visible_titles():
    u = ctypes.windll.user32
    try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception: u.SetProcessDPIAware()
    out = []
    EP = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n+1); u.GetWindowTextW(h, b, n+1)
            r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
            if r.left > -30000 and (r.right-r.left) > 200:
                out.append(b.value)
        return True
    u.EnumWindows(EP(cb), 0)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=60)
    ap.add_argument('--tag', default='')
    ap.add_argument('--scales', default='0.75,1.25,0.025')
    ap.add_argument('--out', default='')
    a = ap.parse_args()
    items = json.load(open(LIB, encoding='utf-8')).get('items') or []
    titles = ' | '.join(visible_titles())
    rows = []
    cand = []
    for it in items:
        if (it.get('status') or '') != 'active': continue
        tpl = it.get('template') or ''
        if not tpl or not os.path.exists(tpl): continue
        tag = it.get('tag') or ''
        if a.tag and a.tag.lower() not in tag.lower(): continue
        cand.append(it)
    # 先按 tag 抓一次窗口图（PrintWindow），供 find 用
    import importlib.util
    spec = importlib.util.spec_from_file_location('sy2', os.path.join(HERE, '脊髓2.py'))
    sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
    from PIL import Image
    shots = {}
    TAG_WINDOW = {'DSH': 'DeepSeek'}   # 2026-11-20：tag 不是窗口标题，必须显式映射
    tags = sorted({(it.get('tag') or '') for it in cand})
    for tag in tags:
        try:
            win = TAG_WINDOW.get(tag, tag)
            arr, off, hwnd = sy.grab_printwindow(win)
            if arr is not None:
                sp = os.path.join(HERE, '训练', 'ui-detect', 'shots', '_回归_%s.png' % tag)
                os.makedirs(os.path.dirname(sp), exist_ok=True)
                Image.fromarray(arr[:, :, ::-1]).save(sp)
                shots[tag] = sp
        except Exception as e:
            print('抓图失败', tag, str(e)[:50])
    print('抓到窗口图:', list(shots.keys()))
    print('active 可回测元素:', len(cand), '| 当前可见窗标题数:', len(titles.split(' | ')))
    hit = miss = err = 0
    t0 = time.time()
    for it in cand[:a.limit]:
        if time.time() - t0 > 900:
            print('到达 15 分钟上限，停止'); break
        name, tag, tpl = it.get('name'), it.get('tag'), it.get('template')
        shot = shots.get(tag) or shots.get('_default')
        if not shot:
            err += 1; rows.append({'name': name, 'tag': tag, 'err': 'no-shot'}); continue
        args = [PY, os.path.join(HERE, '脊髓.py'), 'find', shot, tpl, '0.5', '--scales', a.scales]
        try:
            p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=90)
        except Exception as e:
            err += 1; rows.append({'name': name, 'tag': tag, 'err': str(e)[:60]}); continue
        d = None
        for line in (p.stdout or '').splitlines():
            if line.strip().startswith('{'):
                try: d = json.loads(line); break
                except Exception: pass
        if not d:
            err += 1; rows.append({'name': name, 'tag': tag, 'err': 'no-json'}); continue
        score = d.get('score'); ok = bool(d.get('ok'))
        prev = it.get('box') or []
        box = d.get('box') or []
        shift = None
        if len(prev) == 4 and len(box) == 4:
            shift = max(abs((box[0]+box[2]/2) - (prev[0]+prev[2]/2)), abs((box[1]+box[3]/2) - (prev[1]+prev[3]/2)))
        # 2026-11-20 修正：shift 是屏幕绝对坐标差，窗口一挪就全算"偏移"——只作参考，判据用 score
        passed = bool(ok and isinstance(score, (int, float)) and score >= 0.8)
        if passed: hit += 1
        else: miss += 1
        rows.append({'name': name, 'tag': tag, 'tpl': tpl, 'score': score, 'ok': ok, 'shift': shift, 'passed': passed})
    total = hit + miss + err
    res = {'total': total, 'passed': hit, 'failed': miss, 'errors': err,
           'pass_rate': (round(hit/total*100, 1) if total else None),
           'scales': a.scales, 'rows': rows}
    out = a.out or os.path.join(HERE, '训练', 'ui-detect', '元素库回归-%s.json' % time.strftime('%Y%m%d-%H%M'))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(res, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('结果: 通过 %d / 失败 %d / 错误 %d ｜ 通过率 %s%%' % (hit, miss, err, res['pass_rate']))
    print('写入', out)
    for r in rows:
        if not r.get('passed'):
            print('  失败:', r.get('name'), '|', r.get('tag'), '| score', r.get('score'), '| shift', r.get('shift'), '|', r.get('err',''))

if __name__ == '__main__':
    main()