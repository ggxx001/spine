# 标注批次.py —— 给若干窗口截图并画 4 个候选框（1全条 2左半 3右半 4按钮区），她回「几号对」
import importlib.util, json, os, time
from PIL import Image, ImageDraw
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
OUTDIR = r'<WORKSPACE>\交接\标注-批次1'
os.makedirs(OUTDIR, exist_ok=True)
windows = ['DeepSeek', '设置', 'Notepad']
made = []
for i, w in enumerate(windows, 1):
    arr, off, hwnd = sy.grab_printwindow(w)
    if arr is None:
        continue
    H, W = arr.shape[:2]
    im = Image.fromarray(arr[:, :, ::-1])
    d = ImageDraw.Draw(im)
    # 底部 40% 区域切 4 个候选：1=整条 2=左半 3=右半 4=最底部窄条
    top = int(H * 0.60)
    boxes = [
        ('1', [int(W*0.05), top, int(W*0.95), int(H*0.10)]),
        ('2', [int(W*0.05), top, int(W*0.48), int(H*0.10)]),
        ('3', [int(W*0.52), top, int(W*0.43), int(H*0.10)]),
        ('4', [int(W*0.05), int(H*0.82), int(W*0.90), int(H*0.12)]),
    ]
    for label, (x, y, ww, hh) in boxes:
        d.rectangle([x, y, x+ww, y+hh], outline=(255, 60, 60), width=4)
        d.text((x+8, max(0, y-20)), label, fill=(255,255,0))
    p = os.path.join(OUTDIR, '%02d_%s.png' % (i, w.replace(' ', '_')))
    im.save(p)
    made.append({'n': i, 'window': w, 'file': p, 'size': [W, H]})
print(json.dumps({'ok': True, 'made': made}, ensure_ascii=False))