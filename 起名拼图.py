# 拼一张“待起名”接触表：把没有名字的 active 模板拼到一张图里，读一次图就能批量起名
import json, os
from PIL import Image, ImageDraw
P = r'<SPINE_HOME>\学习到的元素.json'
OUT = r'<WORKSPACE>\训练\ui-detect\shots\_手眼\_name_sheet.png'
items = json.load(open(P, encoding='utf-8'))['items']
todo = [e for e in items if e.get('status')=='active' and not e.get('disabled') and not (e.get('name') or e.get('ui_text'))]
todo = todo[:12]
print('待起名', len(todo))
cell_w, cell_h = 240, 90
cols, rows = 3, 4
sheet = Image.new('RGB', (cell_w*cols, cell_h*rows), (30, 30, 40))
d = ImageDraw.Draw(sheet)
meta = []
for i, e in enumerate(todo):
    p = e.get('template') or ''
    x, y = (i % cols)*cell_w, (i // cols)*cell_h
    try:
        im = Image.open(p).convert('RGB')
        im.thumbnail((cell_w-10, cell_h-26))
        sheet.paste(im, (x+5, y+22))
    except Exception:
        d.text((x+8, y+30), '(读不到)', fill=(255,120,120))
    d.text((x+6, y+4), '#%d' % (i+1), fill=(255,255,0))
    meta.append({'idx': i+1, 'tag': e.get('tag'), 'tpl': p, 'box': e.get('box')})
sheet.save(OUT)
json.dump(meta, open(OUT + '.json', 'w', encoding='utf-8'), ensure_ascii=False)
print(OUT)