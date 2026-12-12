# 模式.py —— 体检：fast/careful 两档在各流程里落没落（只读）
import os, re
D = r'D:\嘎嘎大鱼\工具\界面反射'
targets = {
    '脊髓统.py': '统一入口', '弧.py': '反射弧', '序列.py': '多步序列',
    '点网页.py': '网页点击', '反射服务.py': '常驻服务 /run', '手眼.py': '像素定位/点击',
}
NEEDLES = ["!= \"careful\"", "== \"careful\"", "== 'careful'", '--careful', 'in ("fast", "careful")', 'MODE == \"careful\"']
rows = []
for f, desc in targets.items():
    p = os.path.join(D, f)
    if not os.path.exists(p):
        rows.append((f, desc, '缺文件')); continue
    t = open(p, encoding='utf-8', errors='replace').read()
    has = 'careful' in t
    branch = any(n in t for n in NEEDLES)
    rows.append((f, desc, ('有' if has else '无') + ('/有分支' if branch else '/无分支')))
print('| 文件 | 用途 | careful |')
print('|---|---|---|')
gap = 0
for f, d, s in rows:
    if '无分支' in s: gap += 1
    print('| %s | %s | %s |' % (f, d, s))
print('')
print('缺分支：%d / %d' % (gap, len(rows)))