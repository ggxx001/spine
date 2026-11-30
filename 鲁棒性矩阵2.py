# 鲁棒性矩阵2.py —— 用 DSH 元素跑矩阵（窗口常在有保证）
import os, json, subprocess, importlib.util
import cv2, numpy as np
HERE = r'<SPINE_HOME>'
PY = r'C:\Users\<USER>\AppData\Local\Programs\Python\Python311\python.exe'
SH = r'<WORKSPACE>\训练\ui-detect\shots\_手眼'
OUT = r'<WORKSPACE>\训练\ui-detect\鲁棒性矩阵.json'
def imread_u(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
def imwrite_u(p, img):
    ok, buf = cv2.imencode('.png', img)
    if ok: buf.tofile(p)
def score(shot, tpl):
    out = subprocess.run([PY, os.path.join(HERE, '脊髓.py'), 'find', shot, tpl, '0.5'],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=0x08000000)
    for line in (out.stdout or '').splitlines():
        if line.strip().startswith('{'):
            try: return json.loads(line).get('score')
            except Exception: pass
    return None
spec = importlib.util.spec_from_file_location('sy2', os.path.join(HERE, '脊髓2.py'))
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
lib = json.load(open(os.path.join(HERE, '学习到的元素.json'), encoding='utf-8'))
items = [i for i in (lib.get('items') or []) if (i.get('tag') or '') == 'DSH' and i.get('name')]
pick = []
seen = set()
for i in items:
    n = i.get('name')
    if n in seen or not os.path.exists(i.get('template') or ''): continue
    seen.add(n); pick.append(i)
    if len(pick) >= 3: break
arr, off, hwnd = sy.grab_printwindow('DeepSeek')
if arr is None:
    print('抓不到 DSH 窗口'); raise SystemExit(1)
shot = os.path.join(SH, 'base_dsh.png')
imwrite_u(shot, arr)
img = imread_u(shot)
rows = []
for it in pick:
    tpl = it['template']; label = it['name']
    rows.append({'元素': label, '变体': '原图', '分数': score(shot, tpl)})
    for s in (0.75, 0.9, 1.1, 1.25):
        h, w = img.shape[:2]
        p = os.path.join(SH, 'sc_%s_%s.png' % (label[:6], s))
        imwrite_u(p, cv2.resize(img, (int(w*s), int(h*s)), interpolation=cv2.INTER_AREA))
        rows.append({'元素': label, '变体': '缩放 %s' % s, '分数': score(p, tpl)})
    for beta, nm in ((25, '亮度 +25'), (-25, '亮度 -25')):
        p = os.path.join(SH, 'br_%s_%s.png' % (label[:6], 'p' if beta > 0 else 'n'))
        imwrite_u(p, cv2.convertScaleAbs(img, alpha=1.0, beta=beta))
        rows.append({'元素': label, '变体': nm, '分数': score(p, tpl)})
    for k in (3, 5):
        p = os.path.join(SH, 'bl_%s_%s.png' % (label[:6], k))
        imwrite_u(p, cv2.GaussianBlur(img, (k, k), 0))
        rows.append({'元素': label, '变体': '模糊 %dx%d' % (k, k), '分数': score(p, tpl)})
json.dump(rows, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for r in rows:
    s = r['分数']
    print('%-14s %-12s %s' % (r['元素'][:12], r['变体'], ('%.3f' % s) if isinstance(s, (int, float)) else s))