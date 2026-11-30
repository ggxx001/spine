# 待学清单.py —— 自转的“下一步该学什么”：按界面对比 active 与 candidate
import json, os, time
P = r'<SPINE_HOME>\学习到的元素.json'
OUT = r'<WORKSPACE>\交接\待学清单.md'
items = json.load(open(P, encoding='utf-8'))['items']
by = {}
for e in items:
    tag = e.get('tag') or '（无标签）'
    d = by.setdefault(tag, {'active': 0, 'cand': 0, 'named': 0})
    if e.get('disabled'): continue
    if e.get('status') == 'active': d['active'] += 1
    else: d['cand'] += 1
    if e.get('ui_text') or e.get('name'): d['named'] += 1
rows = sorted(by.items(), key=lambda kv: (-kv[1]['cand'], -kv[1]['active']))
lines = ['# 待学清单（' + time.strftime('%Y-%m-%d %H:%M') + '）', '',
         '> 由 `待学清单.py` 每夜生成：candidate 多、active 少 = 这个界面还没学完。', '',
         '| 界面 | active | candidate | 有名字 | 建议 |', '|---|---|---|---|---|']
todo = 0
for tag, d in rows:
    tip = '学 3 个常用按钮' if d['cand'] >= 10 and d['active'] == 0 else ('补名字' if d['active'] > 0 and d['named'] < d['active'] else '—')
    if tip != '—': todo += 1
    lines.append('| %s | %d | %d | %d | %s |' % (tag, d['active'], d['cand'], d['named'], tip))
lines += ['', '**有活要干的界面：%d 个**' % todo]
open(OUT, 'w', encoding='utf-8').write('\n'.join(lines))
print(json.dumps({'tags': len(rows), 'todo': todo, 'file': OUT}, ensure_ascii=False))