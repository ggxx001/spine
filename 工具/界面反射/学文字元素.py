# 学文字元素.py —— 用 OCR 定位 + 裁模板，把 Qt/QML 界面里的按钮学进元素库
# 用法: python 学文字元素.py --window 剪映专业版 --text 模板 --tag 剪映 [--name 模板按钮]
import os, sys, json, time, argparse, importlib.util
from PIL import Image
BASE = r'D:\嘎嘎大鱼'
ELEM = os.path.join(BASE, '训练', 'ui-detect', 'elements')
LEARNED = os.path.join(BASE, '工具', '界面反射', '学习到的元素.json')

def load(mod_name, path):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

_ELIB = None

def _elib():
    """元素库（跨进程锁 + 原子写）——写库只有这一条路。2026-12-13（element-store-bare-writes）"""
    global _ELIB
    if _ELIB is None:
        _ELIB = load('spine_element_store_text', os.path.join(BASE, '工具', '界面反射', '元素库.py'))
    return _ELIB

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--window', required=True)
    ap.add_argument('--text', required=True)
    ap.add_argument('--tag', required=True)
    ap.add_argument('--name', default='')
    ap.add_argument('--pad', type=int, default=6)
    a = ap.parse_args()
    sy = load('sy2', os.path.join(BASE, '工具', '界面反射', '脊髓2.py'))
    oc = load('ocr', os.path.join(BASE, '工具', 'win_ocr.py'))
    arr, off, hwnd = sy.grab_printwindow(a.window)
    if arr is None:
        print(json.dumps({'ok': False, 'why': '抓不到窗口'}, ensure_ascii=False)); return 1
    im = Image.fromarray(arr[:, :, ::-1])
    lines = oc.ocr_pil(im)
    tgt = a.text.replace(' ', '')
    hit = None
    for l in lines:
        if tgt and tgt in (l.get('text') or '').replace(' ', ''):
            hit = l; break
    if not hit:
        print(json.dumps({'ok': False, 'why': 'OCR 没找到该文字', 'ocr_lines': len(lines)}, ensure_ascii=False)); return 1
    p = a.pad
    box = (max(0, hit['x']-p), max(0, hit['y']-p), min(im.width, hit['x']+hit['w']+p), min(im.height, hit['y']+hit['h']+p))
    crop = im.crop(box)
    tagdir = os.path.join(ELEM, a.tag); os.makedirs(tagdir, exist_ok=True)
    ts = time.strftime('%H%M%S')
    # 2026-11-19：同一秒内学两个元素会撞名（实测两条指向同一张模板）→ 名字里带上元素名 + 序号
    _safe = ''.join(c for c in (a.name or hit['text']) if c.isalnum() or c in '-_')[:12] or 'elem'
    _n = 1
    while True:
        _tpl_name = 'ocr_%s_%s_%d.png' % (ts, _safe, _n)
        if not os.path.exists(os.path.join(ELEM, a.tag, _tpl_name)):
            break
        _n += 1
    tpl = os.path.join(tagdir, _tpl_name)
    crop.save(tpl)
    rec = {'tag': a.tag, 'name': (a.name or hit['text'].replace(' ', '')), 'ui_text': hit['text'],
           'template': tpl, 'box': [box[0]+off[0], box[1]+off[1], box[2]-box[0], box[3]-box[1]],
           'score': None, 'status': 'active', 'verified_at': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'),
           'source': 'ocr', 'window': a.window}
    # 2026-12-13（element-store-bare-writes）：写库走 元素库.edit（跨进程锁 + 原子写）。
    # 原来这里是「读→append→open(LEARNED,'w')」，和 元素反馈/手眼 同时写就整份互相覆盖，
    # 写盘时被别的进程按住还会直接抛 WinError 5。
    elib = _elib()
    try:
        with elib.edit(LEARNED, create=True) as data:
            items = data.get('items')
            if not isinstance(items, list):
                items = data.get('elements') if isinstance(data.get('elements'), list) else []
            items.append(rec)
            data['items'] = items
            total = len(items)
    except elib.LockBusy as e:
        print(json.dumps({'ok': False, 'why': '元素库被 %s 占着，%.2fs 后重试（这次没记上）'
                          % (e.holder, e.retry_after_s)}, ensure_ascii=False))
        return 2
    except Exception as e:
        print(json.dumps({'ok': False, 'why': '写元素库失败：%s' % str(e)[:100]}, ensure_ascii=False))
        return 2
    print(json.dumps({'ok': True, 'name': rec['name'], 'tag': a.tag, 'template': tpl, 'box': rec['box'], 'total': total}, ensure_ascii=False))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
