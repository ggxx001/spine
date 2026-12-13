# 窗口选择验证.py —— 验证 Find-Window 逻辑是否只挑可见窗（多顶层窗应用）
# 用法: python 窗口选择验证.py [--rounds 10]
import sys, json, time, ctypes, ctypes.wintypes as wt
try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
u = ctypes.windll.user32
try: ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception: u.SetProcessDPIAware()

def all_windows():
    """所有有标题的顶层窗口（**不要求可见**）[{"hwnd","title","visible","rect":[l,t,w,h]}]。

    2026-12-13 core-window-enum-clones：枚举收口到 `窗口表.列举`；"不要求可见"
    是本脚本的老口径（要对比可见/不可见），所以这里只用 title 过滤，visible 仅作字段。
    """
    import 窗口表
    return [{"hwnd": int(w["hwnd"]), "title": w["title"], "visible": bool(w["visible"]),
             "rect": list(w["rect"])}
            for w in 窗口表.安全列举(过滤={"title": True}, 排序="z")]

def find_like_script(title_key):
    """复刻 _ui.ps1 Find-Window：标题完全匹配 + IsWindowVisible + 面积最大"""
    best, area = None, 0
    for w in all_windows():
        if w['title'] != title_key: continue
        if not w['visible']: continue
        a = w['rect'][2] * w['rect'][3]
        if a > area: area, best = a, w
    return best

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', type=int, default=8)
    a = ap.parse_args()
    targets = ['钉钉', 'DingTalk', '剪映专业版', 'JianyingPro', '微信', 'WeChat']
    rows = []
    bad = 0
    for i in range(a.rounds):
        for key in targets:
            chosen = find_like_script(key)
            cands = [w for w in all_windows() if w['title'] == key]
            if not cands: continue
            hidden = [w for w in cands if not w['visible']]
            pick_hidden = bool(chosen is None)
            # 若选中的窗口面积与实际可见窗一致则通过
            vis = [w for w in cands if w['visible']]
            ok = bool(chosen is not None and vis and chosen['hwnd'] in [w['hwnd'] for w in vis])
            if not ok: bad += 1
            rows.append({'round': i+1, 'title': key, 'total': len(cands), 'visible': len(vis), 'hidden': len(hidden),
                         'chosen_hwnd': chosen['hwnd'] if chosen else None, 'chosen_visible': bool(chosen and chosen['visible']), 'ok': ok})
        time.sleep(0.2)
    total = len(rows)
    print('样本 %d 次，失败（选中隐藏窗/无可见窗）%d 次' % (total, bad))
    for r in rows:
        if not r['ok']:
            print('  失败:', r)
    out = r'D:\嘎嘎大鱼\交接\窗口选择验证-%s.json' % time.strftime('%Y%m%d-%H%M')
    json.dump({'total': total, 'failed': bad, 'rows': rows}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('写入', out)

if __name__ == '__main__':
    main()