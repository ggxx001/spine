# 对比OmniParser.py —— 用我们自己的截图量 OmniParser 的 icon_detect 覆盖率和速度
import os, sys, glob, json, time, random, importlib.util
import numpy as np, cv2
BASE = r"<WORKSPACE>"
HERE = os.path.dirname(os.path.abspath(__file__))
DS = os.path.join(BASE, "训练", "ui-detect", "det", "ds", "images")
W1 = r"E:\models\OmniParser-v2\icon_detect\model.pt"
W3 = r"E:\models\OmniParser-v2\icon_detect_v3\model.pt"

def rd(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
def iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1]); x2, y2 = min(a[0]+a[2], b[0]+b[2]), min(a[1]+a[3], b[1]+b[3])
    inter = max(0, x2-x1) * max(0, y2-y1)
    return inter / float(a[2]*a[3] + b[2]*b[3] - inter + 1e-9)

def bench(weight, tag, files, hq):
    from ultralytics import YOLO
    m = YOLO(weight)
    hit = miss = boxes = 0; t0 = time.time(); n = 0
    for p in files:
        img = rd(p)
        if img is None: continue
        res = m.predict(img, imgsz=640, conf=0.25, verbose=False, device=0)[0]
        det = []
        for b in res.boxes:
            x, y, w, h = [float(v) for v in b.xywh[0]]
            det.append([x-w/2, y-h/2, w, h])
        boxes += len(det)
        heur = hq.find_input_box(img) or []
        for hb in heur:
            if any(iou(hb[:4], d) > 0.5 for d in det): hit += 1
            else: miss += 1
        n += 1
    dt = (time.time()-t0)/max(1, n)
    return {"tag": tag, "images": n, "det_boxes": boxes, "heur_hit": hit, "heur_miss": miss,
            "recall": round(hit/float(hit+miss), 3) if hit+miss else None, "ms_per_img": round(dt*1000, 1)}

def main():
    spec = importlib.util.spec_from_file_location("hq", os.path.join(HERE, "启发.py"))
    hq = importlib.util.module_from_spec(spec); spec.loader.exec_module(hq)
    files = sorted(glob.glob(os.path.join(DS, "*", "*.png")))
    random.seed(3); random.shuffle(files)
    files = files[:100]
    out = []
    for w, tag in ((W1, "icon_detect"), (W3, "icon_detect_v3")):
        try: out.append(bench(w, tag, files, hq))
        except Exception as e: out.append({"tag": tag, "error": str(e)[:120]})
    print(json.dumps(out, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())