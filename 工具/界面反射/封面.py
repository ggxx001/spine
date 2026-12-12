# 封面.py —— 从视频抽一帧做封面：B站 16:9、抖音 3:4（黑底+标题文字，留白足）
# 用法: python 封面.py <视频> <标题> [输出目录]
import os, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

FF = r"C:\Users\28579\.dsh\bili-whale\bin\ffmpeg.exe"
FONT = r"C:\Windows\Fonts\msyhbd.ttc"

def grab(video, out_png):
    subprocess.run([FF, "-y", "-ss", "1", "-i", video, "-frames:v", "1", out_png],
                   check=True, capture_output=True, creationflags=0x08000000)

def cover(src, out, size, title, fontsize):
    W, H = size
    im = Image.open(src).convert("RGB")
    # 等比裁切铺满
    sw, sh = im.size
    scale = max(W / sw, H / sh)
    im = im.resize((int(sw * scale) + 1, int(sh * scale) + 1), Image.LANCZOS)
    x = (im.width - W) // 2; y = (im.height - H) // 2
    im = im.crop((x, y, x + W, y + H))
    # 压暗下半部，让字读得出
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d0 = ImageDraw.Draw(ov)
    d0.rectangle([0, int(H * 0.55), W, H], fill=(0, 0, 0, 150))
    im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(FONT, fontsize)
    # 简易换行：每行最多 12 字
    lines = [title[i:i + 12] for i in range(0, len(title), 12)][:3]
    lh = fontsize + 12
    total = lh * len(lines)
    ty = H - int(H * 0.08) - total
    for i, ln in enumerate(lines):
        w = d.textlength(ln, font=f)
        d.text(((W - w) // 2, ty + i * lh), ln, font=f, fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))
    im.save(out, quality=92)
    return out

def main():
    if len(sys.argv) < 3: print("用法: 封面.py <视频> <标题> [输出目录]"); return 2
    video, title = sys.argv[1], sys.argv[2]
    outdir = sys.argv[3] if len(sys.argv) > 3 else os.path.dirname(video)
    os.makedirs(outdir, exist_ok=True)
    frame = os.path.join(outdir, "_frame.png")
    if not os.path.exists(video): print("视频不存在: " + video); return 2
    grab(video, frame)
    b = cover(frame, os.path.join(outdir, "封面-bili-16x9.jpg"), (1920, 1080), title, 88)
    d = cover(frame, os.path.join(outdir, "封面-douyin-3x4.jpg"), (1080, 1440), title, 80)
    print(b); print(d)
    os.remove(frame)
    return 0

if __name__ == "__main__": sys.exit(main())