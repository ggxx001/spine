import json, datetime
P = r'D:\嘎嘎大鱼\工具\界面反射\学习到的元素.json'
j = json.load(open(P, encoding='utf-8'))
today = datetime.date.today()
def age(d):
    s = (d or '')[:10]
    try: return (today - datetime.date.fromisoformat(s)).days
    except Exception: return None
n = 0
for e in j['items']:
    if e.get('status') != 'active':
        a = age(e.get('last_miss') or e.get('learned_at'))
        if a is not None and a >= 14 and not e.get('pin'):
            e['pin'] = True; n += 1
json.dump(j, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('pinned', n, 'items', len(j['items']))