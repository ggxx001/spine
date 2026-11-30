# 训练检测器.py —— 用我们自己的截图 + 几何启发自动标注，训一个 3 类小检测器（input_box/overlay/close_btn）
# 用法: python 训练检测器.py [--sample 400] [--epochs 24] [--dry]
import os, sys, json, time, random, argparse, importlib.util
import numpy as np, cv2
BASE = r"<WORKSPACE>"
SHOTS = os.path.join(BASE, "训练", "ui-detect", "shots")
WORK = os.path.join(BASE, "训练", "ui-detect", "det")
HERE = os.path.dirname(os.path.abspath(__file__))
CLS = {"input_box": 0, "overlay": 1}   # 2026-11-18 22:5x：close_btn 是从 overlay 推的，学不会，去掉

def load_hq():
    spec = importlib.util.spec_from_file_location("hq", os.path.join(HERE, "启发.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def rd(p):
    a = np.fromfile(p, dtype=np.uint8)
    return cv2.imdecode(a, cv2.IMREAD_COLOR)

def wr(p, img):
    ok, buf = cv2.imencode(".png", img); buf.tofile(p)

def collect(limit):
    paths = []
    for root, _, files in os.walk(SHOTS):
        for f in files:
            if f.lower().endswith((".png", ".jpg")):
                p = os.path.join(root, f)
                try:
                    if os.path.getsize(p) > 200_000: paths.append(p)
                except Exception: pass
    random.seed(7); random.shuffle(paths)
    return paths[:limit]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=400)
    ap.add_argument("--epochs", type=int, default=24)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--scratch", action="store_true")
    a = ap.parse_args()
    hq = load_hq()
    imgs = collect(a.sample)
    print("取样 %d 张" % len(imgs), flush=True)
    root = os.path.join(WORK, "ds")
    for sub in ("images/train", "images/val", "labels/train", "labels/val"):
        os.makedirs(os.path.join(root, sub), exist_ok=True)
    n_box = 0; used = 0
    for i, p in enumerate(imgs):
        img = rd(p)
        if img is None: continue
        H, W = img.shape[:2]
        try:
            info = {"input_box": hq.find_input_box(img), "overlay": hq.find_overlay(img)}
            ob = info["overlay"]
            if ob:
                pass  # 不再推 close_btn
        except Exception:
            continue
        lines = []
        for k, boxes in info.items():
            for b in (boxes or []):
                x, y, w, h = b[:4]
                if w < 8 or h < 8: continue
                cx, cy = (x + w / 2) / W, (y + h / 2) / H
                lines.append("%d %.6f %.6f %.6f %.6f" % (CLS[k], cx, cy, w / W, h / H))
        if not lines: continue
        split = "val" if (i % 10 == 0) else "train"
        name = "shot_%04d.png" % i
        wr(os.path.join(root, "images", split, name), img)
        with open(os.path.join(root, "labels", split, name.replace(".png", ".txt")), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        n_box += len(lines); used += 1
        if used % 50 == 0: print("已标 %d 张 / %d 框" % (used, n_box), flush=True)
    print("标注完成：%d 张 / %d 框" % (used, n_box), flush=True)
    yml = os.path.join(WORK, "ui.yaml")
    with open(yml, "w", encoding="utf-8") as f:
        f.write("path: %s\ntrain: images/train\nval: images/val\nnames:\n  0: input_box\n  1: overlay\n  2: close_btn\n" % root.replace("\\", "/"))
    print("数据集:", yml, flush=True)
    if a.dry: return 0
    from ultralytics import YOLO
    m = YOLO("yolov8n.yaml" if a.scratch else "yolov8n.pt")
    m.train(data=yml, epochs=a.epochs, imgsz=640, batch=4, workers=2, device=0,
            project=os.path.join(WORK, "runs"), name="ui3", exist_ok=True, verbose=False)
    print("训练完成", flush=True)
    return 0

if __name__ == "__main__": sys.exit(main())