# 补名字.py —— 给元素补上「界面自己的文字」（UIA 控件名），没有就用我起的别名
import json, os, sys, time

TAG = None
for i, a in enumerate(sys.argv):
    if a == '--tag' and i + 1 < len(sys.argv): TAG = sys.argv[i + 1]
import uiautomation as auto
auto.SetGlobalSearchTimeout(1.5)
P = r'D:\嘎嘎大鱼\工具\界面反射\学习到的元素.json'
j = json.load(open(P, encoding='utf-8'))
items = j['items']
got = 0; miss = 0
for e in items:
    if e.get('disabled'): continue
    if TAG and e.get('tag') != TAG: continue
    if e.get('ui_text') or e.get('name'): continue
    box = e.get('box')
    if not box: continue
    x, y, w, h = box
    cx, cy = int(x + w/2), int(y + h/2)
    try:
        ctl = auto.ControlFromPoint(cx, cy)
    except Exception:
        ctl = None
    name = ''
    if ctl is not None:
        try:
            name = (ctl.Name or '').strip()
            if not name:
                p = ctl.GetParentControl()
                name = ((p.Name if p else '') or '').strip()
        except Exception:
            name = ''
    if name:
        e['ui_text'] = name[:40]; got += 1
    else:
        e['ui_text'] = ''; miss += 1
json.dump(j, open(P,'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('ui_text 拿到', got, '｜没有', miss)