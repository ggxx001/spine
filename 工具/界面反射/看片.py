# 看片.py —— 本地看视频（0 token）：场景切换、运动量、亮度、关键帧
# 用法: python 看片.py <视频> [--max 60] [--save-frames] [--json 输出路径]
import sys, os, json, time, subprocess
import cv2, numpy as np
BASE = r"D:\嘎嘎大鱼"
DATA = os.path.join(BASE, "训练", "ui-detect", "实验数据.jsonl")

def record(kind, name, ok, ms, extra=None):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"), "kind": kind, "name": name, "ok": bool(ok), "ms": int(ms), "extra": extra or {}}
    try:
        os.makedirs(os.path.dirname(DATA), exist_ok=True)
        with open(DATA, "a", encoding="utf-8") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception: pass
OUT = os.path.join(BASE, "训练", "ui-detect", "看片")

def imwrite_u(p, img):
    ok, b = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    if ok: b.tofile(p)
    return ok

def analyze(path, max_seconds=120, save_frames=False, fps_sample=1.0):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened(): return {"ok": False, "error": "打不开视频"}
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = total / fps if total else 0
    step = max(1, int(round(fps / max(0.5, fps_sample))))  # 默认每秒 1 帧；--fps-sample 30 就是逐帧算指标
    prev_hist = None; prev_gray = None
    secs = []; cuts = []; frames_dir = None
    if save_frames:
        frames_dir = os.path.join(OUT, os.path.splitext(os.path.basename(path))[0])
        os.makedirs(frames_dir, exist_ok=True)
    i = 0; n = 0
    while True:
        ok, frame = cap.read()
        if not ok: break
        if i % step: i += 1; continue
        t = i / fps
        if t > max_seconds: break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, 90))
        hist = cv2.calcHist([frame], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256])
        cv2.normalize(hist, hist)
        motion = 0.0
        if prev_gray is not None:
            motion = float(np.abs(small.astype(np.int16) - prev_gray.astype(np.int16)).mean())
        cut = 0.0
        if prev_hist is not None:
            cut = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
        secs.append({"t": round(t, 2), "motion": round(motion, 2), "brightness": round(float(small.mean()), 1), "cut": round(cut, 3)})
        if cut > 0.35: cuts.append(round(t, 2))
        if save_frames and cut > 0.35:
            imwrite_u(os.path.join(frames_dir, "cut_%05.1fs.jpg" % t), frame)
        prev_hist = hist; prev_gray = small
        i += 1; n += 1
    cap.release()
    if not secs: return {"ok": False, "error": "没解出帧"}
    motions = [s["motion"] for s in secs]
    bright = [s["brightness"] for s in secs]
    return {"ok": True, "file": os.path.basename(path), "duration": round(dur, 2), "sampled": len(secs),
            "fps": round(fps, 2), "cuts": cuts, "cut_count": len(cuts),
            "motion_avg": round(float(np.mean(motions)), 2), "motion_max": round(float(max(motions)), 2),
            "brightness_avg": round(float(np.mean(bright)), 1), "brightness_min": round(float(min(bright)), 1),
            "frames_dir": frames_dir, "timeline": secs[:120]}

def classify_pair(a, b):
    out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "识别.py"), a, b],
                         capture_output=True, text=True, encoding="utf-8", errors="replace",
                         creationflags=0x08000000,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
    try: return json.loads((out.stdout or "").strip().splitlines()[-1])
    except Exception: return None

def watch_screen(seconds=12, interval=1.0, region=None):
    """看「正在播的东西」：按 interval 抓屏，出同样的逐秒指标（0 token）。"""
    from PIL import ImageGrab
    rows = []; prev_hist = None; prev_gray = None; cuts = []; prev_path = None
    t0 = time.time(); k = 0
    while time.time() - t0 < seconds:
        img = ImageGrab.grab(all_screens=True, bbox=region) if region else ImageGrab.grab(all_screens=True)
        frame = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (160, 90))
        hist = cv2.calcHist([frame], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256])
        cv2.normalize(hist, hist)
        motion = float(np.abs(small.astype(np.int16) - prev_gray.astype(np.int16)).mean()) if prev_gray is not None else 0.0
        cut = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)) if prev_hist is not None else 0.0
        t = round(time.time() - t0, 2)
        cls = None
        if prev_path is not None:
            cur = os.path.join(OUT, "_screen_cur.png")
            os.makedirs(OUT, exist_ok=True)
            img.save(cur)
            c0 = classify_pair(prev_path, cur)
            if c0: cls = {"label": c0.get("label"), "conf": c0.get("conf")}
        prev_path = os.path.join(OUT, "_screen_prev.png")
        try: img.save(prev_path)
        except Exception: prev_path = None
        row = {"t": t, "motion": round(motion, 2), "brightness": round(float(small.mean()), 1), "cut": round(cut, 3)}
        if cls: row.update(cls)
        rows.append(row)
        if cut > 0.35: cuts.append(t)
        prev_hist = hist; prev_gray = small; k += 1
        time.sleep(max(0.0, interval - ((time.time() - t0) - t)))
    motions = [r["motion"] for r in rows] or [0]
    bright = [r["brightness"] for r in rows] or [0]
    return {"ok": True, "seconds": seconds, "samples": len(rows), "cuts": cuts,
            "motion_avg": round(float(np.mean(motions)), 2), "motion_max": round(float(max(motions)), 2),
            "brightness_avg": round(float(np.mean(bright)), 1), "timeline": rows}

def main():
    if len(sys.argv) < 2: print("用法: 看片.py <视频> [--max 秒] [--save-frames] [--json 路径]"); return 2
    if sys.argv[1] == "--screen":
        secs = float(sys.argv[sys.argv.index("--seconds") + 1]) if "--seconds" in sys.argv else 12
        r = watch_screen(secs)
        brief = {k: v for k, v in r.items() if k != "timeline"}
        print(json.dumps(brief, ensure_ascii=False))
        return 0
    path = sys.argv[1]
    mx = float(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 120
    save = "--save-frames" in sys.argv
    fps_sample = float(sys.argv[sys.argv.index("--fps-sample") + 1]) if "--fps-sample" in sys.argv else 1.0
    t0 = time.time()
    r = analyze(path, mx, save, fps_sample)
    record("vision", os.path.basename(path), bool(r.get("ok")), (time.time() - t0) * 1000,
           {"cuts": r.get("cut_count"), "motion_avg": r.get("motion_avg"), "brightness_avg": r.get("brightness_avg"), "sampled": r.get("sampled")})
    out = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f: json.dump(r, f, ensure_ascii=False, indent=1)
    brief = {k: v for k, v in r.items() if k != "timeline"}
    print(json.dumps(brief, ensure_ascii=False))
    return 0 if r.get("ok") else 1

if __name__ == "__main__": sys.exit(main())