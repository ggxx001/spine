# 对比检测器与几何启发.py —— 同一批图上，看检测器能不能复现/补足启发式的候选
import os, sys, json, glob, importlib.util
import numpy as np, cv2
BASE = r"<WORKSPACE>"
HERE = os.path.dirname(os.path.abspath(__file__))
DS = os.path.join(BASE, "训练", "ui-detect", "det", "ds")
W = os.path.join(BASE, "训练", "ui-detect", "det", "runs", "ui3", "weights", "best.pt")
CLS = {0: "input_box", 1: "overlay"}   # v2 只有两类

def rd(p): return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)

def iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by); x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    return inter / float(aw * ah + bw * bh - inter + 1e-9)

def main():
    from ultralytics import YOLO
    spec = importlib.util.spec_from_file_location("hq", os.path.join(HERE, "启发.py"))
    hq = importlib.util.module_from_spec(spec); spec.loader.exec_module(hq)
    model = YOLO(W)
    files = sorted(glob.glob(os.path.join(DS, "images", "*", "*.png")))
    hit = miss = extra = 0; n = 0; per = {"input_box": [0, 0], "overlay": [0, 0], "close_btn": [0, 0]}
    for p in files:
        img = rd(p)
        if img is None: continue
        n += 1
        heur = {"input_box": hq.find_input_box(img), "overlay": hq.find_overlay(img)}
        res = model.predict(img, imgsz=640, conf=0.25, verbose=False)[0]
        det = {0: [], 1: [], 2: []}
        for b in res.boxes:
            c = int(b.cls.item()); x, y, w, h = [float(v) for v in b.xywh[0]]
            det[c].append([x - w / 2, y - h / 2, w, h])
        for ci, name in CLS.items():
            hs = [b[:4] for b in (heur.get(name) or [])]
            ds = det[ci]
            for hb in hs:
                if any(iou(hb, db) > 0.5 for db in ds):
                    hit += 1; per[name][0] += 1
                else:
                    miss += 1; per[name][1] += 1
            extra += sum(1 for db in ds if not any(iou(hb, db) > 0.5 for hb in hs))
    out = {"images": n, "heuristic_recalled": hit, "heuristic_missed": miss,
           "detector_extra": extra, "per_class": per}
    if hit + miss:
        out["recall_vs_heuristic"] = round(hit / float(hit + miss), 3)
    print(json.dumps(out, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())