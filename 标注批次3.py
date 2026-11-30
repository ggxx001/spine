# 标注批次3.py —— 生成图时把候选和序号一起存 JSON，避免下次重检测序号变了
import importlib.util, json, os
from PIL import Image, ImageDraw
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
OUTDIR = r'<WORKSPACE>\交接\标注-批次3'
DESK = r'D:\桌面'
os.makedirs(OUTDIR, exist_ok=True)
made = []
for i, w in enumerate(['设置', 'DeepSeek'], 1):
    arr, off, hwnd = sy.grab_printwindow(w)
    if arr is None: continue
    det = sy.from_det('input_box', None, conf=0.10, img_arr=arr)
    det.sort(key=lambda c: -(c.get('score') or 0))
    det = det[:4]
    if not det: continue
    im = Image.fromarray(arr[:, :, ::-1])
    d = ImageDraw.Draw(im)
    for k, c in enumerate(det, 1):
        b = c['box']
        d.rectangle([b[0], b[1], b[0]+b[2], b[1]+b[3]], outline=(255,60,60), width=5)
        d.text((b[0]+10, max(0, b[1]-24)), '%d  (%.2f)' % (k, c.get('score') or 0), fill=(255,255,0))
    jpg = os.path.join(DESK, '标注%d-看这个.jpg' % i)
    im.convert('RGB').save(jpg, quality=82)
    rec = {'window': w, 'n': i, 'img': jpg, 'cands': [{'i': k, 'box': c['box'], 'score': c.get('score')} for k, c in enumerate(det, 1)]}
    made.append(rec)
json.dump(made, open(os.path.join(OUTDIR, 'cands.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(json.dumps({'ok': True, 'made': [{'n': m['n'], 'window': m['window'], 'img': m['img'], 'cands': len(m['cands'])} for m in made]}, ensure_ascii=False))