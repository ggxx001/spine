# 鲁棒性矩阵3.py —— 单尺度 vs 多尺度对照（2026-11-19 23:2x）
import os, json, subprocess, importlib.util
import cv2, numpy as np
HERE = r'<SPINE_HOME>'
PY = r'C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe'
SH = r'<WORKSPACE>\训练\ui-detect\shots\_手眼'
OUT = r'<WORKSPACE>\训练\ui-detect\鲁棒性矩阵-多尺度.json'

def imread_u(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
def imwrite_u(p, img):
    ok, buf = cv2.imencode('.png', img)
    if ok: buf.tofile(p)
def find(shot, tpl, thresh='0.5', scales=None, mode='color'):
    args = [PY, os.path.join(HERE, '脊髓.py'), 'find', shot, tpl, thresh, '--mode', mode]
    if scales: args += ['--scales', scales]
    p = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=0x08000000)
    for line in (p.stdout or '').splitlines():
        if line.strip().startswith('{'):
            try: return json.loads(line)
            except Exception: pass
    return {'ok': False, 'score': None, 'err': (p.stderr or '')[-60:]}

spec = importlib.util.spec_from_file_location('sy2', os.path.join(HERE, '脊髓2.py'))
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
arr, off, hwnd = sy.grab_printwindow('DeepSeek')
base = os.path.join(SH, 'base_dsh3.png'); imwrite_u(base, arr)
img = imread_u(base)
lib = json.load(open(os.path.join(HERE, '学习到的元素.json'), encoding='utf-8'))
items = [i for i in (lib.get('items') or []) if (i.get('tag') or '') == 'DSH' and i.get('name') and os.path.exists(i.get('template') or '')]
pick = items[:3]
rows = []
for it in pick:
    tpl = it['template']; label = it['name']
    for s in (1.0, 0.75, 0.9, 1.1, 1.25):
        h, w = img.shape[:2]
        if s == 1.0:
            shot = base
        else:
            shot = os.path.join(SH, 'ms_%s_%s.png' % (label[:6], s))
            imwrite_u(shot, cv2.resize(img, (int(w*s), int(h*s)), interpolation=cv2.INTER_AREA))
        r1 = find(shot, tpl)
        r2 = find(shot, tpl, scales='0.75,1.25,0.025')
        r3 = find(shot, tpl, mode='edge')
        r4 = find(shot, tpl, scales='0.75,1.25,0.025', mode='edge')   # 2026-11-20 补：多尺度 edge
        rows.append({'元素': label, '缩放': s, '单尺度color': r1.get('score'), '多尺度color': r2.get('score'),
                     '单尺度edge': r3.get('score'), '多尺度edge': r4.get('score'), '多尺度scale': r2.get('scale')})
json.dump(rows, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for r in rows:
    def f(x): return ('%.3f' % x) if isinstance(x, (int, float)) else str(x)
    print('%-8s x%-4s color=%-6s multi=%-6s edge=%-6s multiEdge=%-6s' % (r['元素'][:6], r['缩放'], f(r['单尺度color']), f(r['多尺度color']), f(r['单尺度edge']), f(r['多尺度edge'])))