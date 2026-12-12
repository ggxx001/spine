import sys, os, json, time, importlib.util
spec = importlib.util.spec_from_file_location('sy', r'D:\嘎嘎大鱼\工具\界面反射\手眼.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
P = r'D:\嘎嘎大鱼\工具\界面反射\学习到的元素.json'
items = json.load(open(P, encoding='utf-8'))['items']
import uiautomation as _auto
_auto.SetGlobalSearchTimeout(0.6)
def ui_text_at(box):
    try:
        x, y, w, h = box
        c = _auto.ControlFromPoint(int(x + w/2), int(y + h/2))
        if c is None: return ""
        nm = (c.Name or "").strip()
        if not nm:
            p2 = c.GetParentControl()
            nm = ((p2.Name if p2 else "") or "").strip()
        return nm[:40]
    except Exception:
        return ""

# 2026-11-19：只校验「当前屏幕上真的开着」的界面——否则会把它不在屏的元素全降成 candidate
# （实测一次误跑把 202 条降级：它们只是没开窗，不是坏了）
import ctypes, ctypes.wintypes as _wt
_u = ctypes.windll.user32
_title_cache = []
_EP = ctypes.WINFUNCTYPE(_wt.BOOL, _wt.HWND, _wt.LPARAM)
def _cb(h, l):
    if _u.IsWindowVisible(h):
        n = _u.GetWindowTextLengthW(h)
        if n:
            _b = ctypes.create_unicode_buffer(n + 1); _u.GetWindowTextW(h, _b, n + 1)
            _title_cache.append(_b.value)
    return True
_u.EnumWindows(_EP(_cb), 0)
_ALIAS = {'DSH': ['DeepSeek', 'DSH'], '微信': ['微信', 'Weixin'], '剪映': ['剪映', 'Jianying'],
          '钉钉': ['钉钉', 'DingTalk'], 'B站创作中心': ['B站', '哔哩', '创作中心'], '抖音': ['抖音'],
          'Edge': ['Edge', 'Microsoft Edge']}
def _visible(tag):
    if not tag: return True
    keys = _ALIAS.get(tag, [tag])
    return any(k.lower() in t.lower() for k in keys for t in _title_cache)
_SKIPPED = []
cap = sy.capture()
print('cap', type(cap).__name__, (cap if isinstance(cap, str) else ''))
ok = miss = 0
for e in items:
    if not _visible(e.get('tag')):
        _SKIPPED.append(e.get('tag')); continue   # 界面不在屏上就跳过（不动它的状态）
    t = e.get('template') or ''
    if not t or not os.path.exists(t): miss += 1; continue
    try:
        r = sy.locate(cap, t, 0.8)
    except Exception as ex:
        r = {'ok': False}
    if isinstance(r, dict) and r.get('ok') and r.get('box'):
        ok += 1; e['status'] = 'active'; e['verified_at'] = time.strftime('%Y-%m-%dT%H:%M:%S+08:00'); e['match_score'] = r.get('score')
        b = r.get('box') or e.get('box')
        if b and not (e.get('ui_text') or e.get('name')):
            nm = ui_text_at(b)
            if nm: e['ui_text'] = nm
    else:
        # 2026-11-19：没匹配到≠失效——界面开着但元素可能只是不在当前视图/滚动位置
        # 所以只记 last_miss，不降级；降级交给 遗忘元素.py 的年龄规则
        miss += 1; e['last_miss'] = time.strftime('%Y-%m-%dT%H:%M:%S+08:00')
json.dump({'items': items}, open(P,'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('total', len(items), 'matched', ok, 'missed', miss, '| skipped(界面不在屏)', len(_SKIPPED))