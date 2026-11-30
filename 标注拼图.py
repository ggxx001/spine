# 标注拼图.py —— 给每个界面画上候选框并编号，她只要说「几号对/几号错」
import importlib.util, json, os, time
from PIL import Image, ImageDraw, ImageFont
from PIL import ImageGrab
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
OUT = r'<WORKSPACE>\训练\ui-detect\shots\_手眼\_label_sheet.png'
wins = [w for w in ('DeepSeek', 'Notepad') ]
panels = []
for w in wins:
    arr, off, hwnd = sy.grab_printwindow(w)
    if arr is None:
        continue
    r = sy.locate(kind='input_box', window=w)
    panels.append((w, arr, off or (0,0), r.get('candidates') or []))
if not panels:
    print('没有可用窗口'); raise SystemExit(1)
PW = 760
imgs = []
for w, arr, off, cands in panels:
    im = Image.fromarray(arr[:, :, ::-1])
    scale = PW / im.width
    im = im.resize((PW, int(im.height*scale)))
    d = ImageDraw.Draw(im)
    for i, c in enumerate(cands[:6], 1):
        b = c['box']
        x1 = (b[0]-off[0])*scale; y1 = (b[1]-off[1])*scale
        x2 = x1 + b[2]*scale; y2 = y1 + b[3]*scale
        d.rectangle([x1, y1, x2, y2], outline=(255, 60, 60), width=3)
        d.text((x1+6, max(0, y1-18)), str(i), fill=(255,255,0))
    d.text((8, 8), w, fill=(0,255,0))
    imgs.append(im)
H = sum(i.height for i in imgs) + 30*len(imgs)
sheet = Image.new('RGB', (PW, H), (20,20,26))
y = 0
for i in imgs:
    sheet.paste(i, (0, y)); y += i.height + 8
sheet.save(OUT)
print(json.dumps({'ok': True, 'sheet': OUT, 'panels': [{'win': w, 'cands': len(c)} for w, _, _, c in panels]}, ensure_ascii=False))