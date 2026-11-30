# 记标签2.py —— 按窗口 + 检测器候选序号存标签（用她的判断）
import importlib.util, json, os, time
from PIL import Image
spec = importlib.util.spec_from_file_location('sy2', r'<SPINE_HOME>\脊髓2.py')
sy = importlib.util.module_from_spec(spec); spec.loader.exec_module(sy)
BASE = r'<WORKSPACE>\训练\ui-detect\labels'
os.makedirs(os.path.join(BASE, 'img'), exist_ok=True)
LAB = os.path.join(BASE, 'inputbox.jsonl')
win = 'DeepSeek'; idx = 2
arr, off, hwnd = sy.grab_printwindow(win)
det = sy.from_det('input_box', None, conf=0.10, img_arr=arr)
det.sort(key=lambda c: -(c.get('score') or 0))
if len(det) < idx:
    print('候选不够', len(det)); raise SystemExit(1)
b = det[idx-1]['box']
name = 'dsh_%s.png' % time.strftime('%H%M%S')
Image.fromarray(arr[:, :, ::-1]).save(os.path.join(BASE, 'img', name))
rec = {'img': 'img/' + name, 'window': win, 'box': [b[0], b[1], b[2], b[3]], 'cls': 'input_box',
       'at': time.strftime('%Y-%m-%dT%H:%M:%S+08:00'), 'by': 'user', 'note': '人判 2号' }
open(LAB, 'a', encoding='utf-8').write(json.dumps(rec, ensure_ascii=False) + '\n')
n = sum(1 for _ in open(LAB, encoding='utf-8'))
print(json.dumps({'ok': True, 'saved': rec['box'], 'labels': n}, ensure_ascii=False))