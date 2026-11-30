# 点图.py —— 在「同一张截图」上量坐标并点击，自动按图片/屏幕比例换算，避免 1.5 倍错位
# 用法: python 点图.py --shot X.png --x 180 --y 28 [--dry]
import os, sys, json, time, argparse, subprocess
from PIL import Image, ImageGrab

# ==== DPI 感知（2026-11-20 知鱼知乐补）：保证坐标与截图同坐标系 ====
try:
    import ctypes as _dpi_ct
    try:
        _dpi_ct.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        _dpi_ct.windll.user32.SetProcessDPIAware()
except Exception:
    pass
# ==== DPI 结束 ====
HERE = os.path.dirname(os.path.abspath(__file__))
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
NO_WIN = 0x08000000

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", required=True)
    ap.add_argument("--x", type=float, required=True)
    ap.add_argument("--y", type=float, required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    try:
        im = Image.open(a.shot)
    except Exception as e:
        print(json.dumps({"ok": False, "error": "图打不开：" + str(e)}, ensure_ascii=False)); return 1
    scr = ImageGrab.grab(all_screens=True)
    sx = scr.width / float(im.width)
    sy = scr.height / float(im.height)
    px, py = int(round(a.x * sx)), int(round(a.y * sy))
    out = {"shot": os.path.basename(a.shot), "img": [im.width, im.height], "screen": [scr.width, scr.height],
           "scale": [round(sx, 3), round(sy, 3)], "clicked_at": [px, py], "dry": a.dry}
    if a.dry:
        print(json.dumps(out, ensure_ascii=False)); return 0
    r = subprocess.run(["pwsh", "-NoProfile", "-STA", "-File", os.path.join(HERE, "动作.ps1"),
                        "-Action", "click", "-X", str(px), "-Y", str(py)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=ENV, creationflags=NO_WIN, timeout=90)
    out["ok"] = r.returncode == 0
    out["note"] = ((r.stdout or "") + (r.stderr or "")).strip()[-160:]
    print(json.dumps(out, ensure_ascii=False))
    return 0 if r.returncode == 0 else 1

if __name__ == "__main__": sys.exit(main())