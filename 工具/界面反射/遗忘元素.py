# 遗忘元素.py —— 画面元素也会过期：久未命中的降级、久没见过的删掉（不删真文件，只删库条目）
import json, os, sys, datetime
P = r'D:\嘎嘎大鱼\工具\界面反射\学习到的元素.json'
APPLY = '--apply' in sys.argv
ACT_DAYS, CAND_DAYS = 3, 14
j = json.load(open(P, encoding='utf-8'))
items = j['items']
today = datetime.date.today()
def age(d):
    s = (d or '')[:10]
    try: return (today - datetime.date.fromisoformat(s)).days
    except Exception: return None
demote, drop = [], []
# 2026-11-20 修：原来读 verified_at（库里没有这个字段），所以永远 0 降级 0 删除。
# 实际字段：learned_at / last_miss / status（success/attempts 全 0，见待办：反馈回路断了）。
for e in items:
    if e.get('pin'):            # 2026-12-08 加：pin=True 的条目永不自动降级/删除（等主人点头）
        continue
    if e.get('status') == 'active':
        a = age(e.get('last_hit') or e.get('learned_at'))   # 没有命中记录就按学习时间算
        if a is not None and a >= ACT_DAYS: demote.append(e)
    else:
        a = age(e.get('last_miss') or e.get('learned_at'))
        if a is not None and a >= CAND_DAYS: drop.append(e)
print('降级(active 超 %d 天没验过): %d ｜ 删除(候选超 %d 天没命中): %d' % (ACT_DAYS, len(demote), CAND_DAYS, len(drop)))
if APPLY:
    for e in demote: e['status'] = 'candidate'
    ids = {id(e) for e in drop}
    j['items'] = [e for e in items if id(e) not in ids]
    json.dump(j, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('已降级', len(demote), '｜已删条目', len(drop), '｜剩', len(j['items']))