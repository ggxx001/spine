# 记标签：窗口截图 + 候选框 → 训练标签
import importlib.util, json, os, time
from PIL import Image
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
BASE = r'<WORKSPACE>\训练\ui-detect\labels'
os.makedirs(os.path.join(BASE, 'img'), exist_ok=True)
LAB = os.path.join(BASE, 'inputbox.jsonl')
win = 'DeepSeek'
idx = 1
arr, off, hwnd = sy.grab_printwindow(win)
if arr is None:
    print('抓不到窗口'); raise SystemExit(1)
r = sy.locate(kind='input_box', window=win)
cs = r.get('candidates') or []
if len(cs) < idx:
    print('候选不够', len(cs)); raise SystemExit(1)
b = cs[idx-1]['box']
name = 'dsh_%s.png' % time.strftime('%H%M%S')
Image.fromarray(arr[:, :, ::-1]).save(os.path.join(BASE, 'img', name))
local = [b[0]-off[0], b[1]-off[1], b[2], b[3]]
rec = {'img': 'img/' + name, 'window': win, 'box': local, 'cls': 'input_box', 'at': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'), 'by': 'user' }
open(LAB, 'a', encoding='utf-8').write(json.dumps(rec, ensure_ascii=False) + '\n')
n = sum(1 for _ in open(LAB, encoding='utf-8'))
print(json.dumps({'ok': True, 'saved': rec, 'labels': n}, ensure_ascii=False))