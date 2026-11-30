# 鲁棒性矩阵.py —— 对已学元素做缩放/亮度/模糊矩阵（2026-11-19）
import os, json, subprocess, sys, importlib.util
import cv2, numpy as np
from PIL import Image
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

targets = []
for win, tpl_path, label in (
    ('剪映专业版', r'<WORKSPACE>\训练\ui-detect\elements\剪映\ocr_224317.png', '剪映-模板'),
    ('微信', r'<WORKSPACE>\训练\ui-detect\elements\微信\ocr_224325.png', '微信-文件传输助手'),
):
    arr, off, hwnd = sy.grab_printwindow(win)
    if arr is None:
        print('跳过（抓不到窗口）:', win); continue
    shot = os.path.join(SH, 'base_%s.png' % label)
    imwrite_u(shot, arr)
    targets.append({'label': label, 'shot': shot, 'tpl': tpl_path})

rows = []
for t in targets:
    img = imread_u(t['shot'])
    base = score(t['shot'], t['tpl'])
    rows.append({'元素': t['label'], '变体': '原图', '分数': base})
    for s in (0.75, 0.9, 1.1, 1.25):
        h, w = img.shape[:2]
        p = os.path.join(SH, 'scale_%s_%s.png' % (t['label'], s))
        imwrite_u(p, cv2.resize(img, (int(w*s), int(h*s)), interpolation=cv2.INTER_AREA))
        rows.append({'元素': t['label'], '变体': '缩放 %s' % s, '分数': score(p, t['tpl'])})
    for beta, name in ((25, '亮度 +25'), (-25, '亮度 -25')):
        p = os.path.join(SH, 'b_%s_%s.png' % (t['label'], 'p' if beta > 0 else 'n'))
        imwrite_u(p, cv2.convertScaleAbs(img, alpha=1.0, beta=beta))
        rows.append({'元素': t['label'], '变体': name, '分数': score(p, t['tpl'])})
    for k in (3, 5):
        p = os.path.join(SH, 'blur_%s_%s.png' % (t['label'], k))
        imwrite_u(p, cv2.GaussianBlur(img, (k, k), 0))
        rows.append({'元素': t['label'], '变体': '高斯模糊 %dx%d' % (k, k), '分数': score(p, t['tpl'])})

json.dump(rows, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for r in rows:
    s = r['分数']
    print('%-22s %-14s %s' % (r['元素'], r['变体'], ('%.3f' % s) if isinstance(s, (int, float)) else s))
print('写入', OUT)