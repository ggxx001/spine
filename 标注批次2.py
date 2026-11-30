# 标注批次2.py —— 用检测器自己的候选（低阈值）画框，比几何靠谱
import importlib.util, json, os
from PIL import Image, ImageDraw
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
OUTDIR = r'<WORKSPACE>\交接\标注-批次2'
os.makedirs(OUTDIR, exist_ok=True)
made = []
for i, w in enumerate(['DeepSeek', '设置'], 1):
    arr, off, hwnd = sy.grab_printwindow(w)
    if arr is None: continue
    det = sy.from_det('input_box', None, conf=0.10, img_arr=arr)
    det += sy.from_det('overlay', None, conf=0.10, img_arr=arr)
    det.sort(key=lambda c: -(c.get('score') or 0))
    det = det[:5]
    im = Image.fromarray(arr[:, :, ::-1])
    d = ImageDraw.Draw(im)
    for k, c in enumerate(det, 1):
        b = c['box']
        d.rectangle([b[0], b[1], b[0]+b[2], b[1]+b[3]], outline=(255,60,60), width=4)
        d.text((b[0]+8, max(0, b[1]-20)), '%d(%.2f)' % (k, c.get('score') or 0), fill=(255,255,0))
    p = os.path.join(OUTDIR, '%02d_%s.png' % (i, w))
    im.save(p)
    made.append({'n': i, 'window': w, 'file': p, 'cands': [{'i': k, 'box': c['box'], 'score': c.get('score')} for k, c in enumerate(det,1)]})
print(json.dumps({'ok': True, 'made': made}, ensure_ascii=False)[:900])