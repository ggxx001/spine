# 连续演示.py —— 连续点 4 个标签页，帧帧留存，最后拼成一张接触表（证明"连续操作+连续看"）
import os, sys, time, subprocess, json
import numpy as np, cv2
from PIL import ImageGrab
BASE = r"<WORKSPACE>"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "训练", "ui-detect", "shots", "_手眼")
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000
PTS = [(577, 238), (655, 238), (735, 238), (813, 238)]   # 素材/音频/文本/贴纸 标签

def act(*a):
    return subprocess.run(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "动作.ps1")] + list(a),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=ENV, creationflags=NO_WIN, timeout=60)

def cap(i):
    p = os.path.join(OUT, "seq_%02d.png" % i)
    ImageGrab.grab(all_screens=True).save(p)
    return p

def main():
    frames = []
    for i, (x, y) in enumerate(PTS, 1):
        r = act("-Action", "probe")
        if "gate ok=True" not in ((r.stdout or "") + (r.stderr or "")):
            print(json.dumps({"ok": False, "step": i, "why": "闸门不过"}, ensure_ascii=False)); return 3
        act("-Action", "click", "-X", str(x), "-Y", str(y))
        time.sleep(1.0)
        frames.append(cap(i))
    # 拼接触表（2x2）
    ims = []
    for p in frames:
        img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
        ims.append(cv2.resize(img, (640, 360)))
    while len(ims) % 2: ims.append(np.zeros_like(ims[0]))
    rows = [np.hstack(ims[i:i+2]) for i in range(0, len(ims), 2)]
    sheet = np.vstack(rows)
    sp = os.path.join(OUT, "连续操作接触表_%s.jpg" % time.strftime("%H%M%S"))
    ok, buf = cv2.imencode(".jpg", sheet, [int(cv2.IMWRITE_JPEG_QUALITY), 82]); buf.tofile(sp)
    print(json.dumps({"ok": True, "clicks": len(PTS), "frames": len(frames), "sheet": sp}, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())