# 画图.py —— 论文用的两张图（深色底、统一色系、只给关键信息上色）
import os
from PIL import Image, ImageDraw, ImageFont
BASE = r"<WORKSPACE>"
OUT = os.path.join(BASE, "知识", "工作流")
F = r"C:\Windows\Fonts\msyh.ttc"
FB = r"C:\Windows\Fonts\msyhbd.ttc"
BG = (14, 20, 32)
FG = (226, 236, 250)
DIM = (120, 140, 170)
ACC = (100, 180, 255)
ACC2 = (250, 200, 90)
ACC3 = (120, 220, 160)

def canvas(w, h):
    im = Image.new("RGB", (w, h), BG)
    return im, ImageDraw.Draw(im)

def box(d, xy, title, lines, color=DIM, title_color=FG):
    d.rounded_rectangle(xy, radius=14, outline=color, width=2, fill=(20, 28, 44))
    x, y = xy[0] + 18, xy[1] + 14
    d.text((x, y), title, font=ImageFont.truetype(FB, 26), fill=title_color)
    yy = y + 40
    for ln in lines:
        d.text((x, yy), ln, font=ImageFont.truetype(F, 18), fill=FG)
        yy += 28

def arrow(d, p1, p2, color=DIM, w=2):
    d.line([p1, p2], fill=color, width=w)
    # 箭头三角
    dx, dy = p2[0] - p1[0], p2[1] - p1[1]
    import math
    ang = math.atan2(dy, dx)
    L = 12
    for s in (0.4, -0.4):
        d.line([p2, (p2[0] - L * math.cos(ang - s), p2[1] - L * math.sin(ang - s))], fill=color, width=w)

def fig_layers():
    W, H = 1500, 760
    im, d = canvas(W, H)
    d.text((40, 26), "图 1  三层操作架构：只有最后一层过脑", font=ImageFont.truetype(FB, 30), fill=FG)
    box(d, (60, 100, 1440, 240), "语言层（模型 / 上下文）", [
        "负责：判断「这是什么、要不要做、做完对不对」",
        "代价：每次请求几十–几百 token，且要重发上下文",
        "不负责：逐帧观察、重复动作"], color=ACC)
    box(d, (60, 300, 1440, 440), "反射层（脚本 + 界面表）", [
        "负责：固定路径的动作序列；带判据、失败即停、截图存档",
        "代价：一个调用、几毫秒启动、0 token",
        "不负责：新情况、发布决策"], color=ACC2)
    box(d, (60, 500, 1440, 640), "脊髓层（本地 CV + 规则）", [
        "负责：看、找、识别、筛选（模板匹配 / 几何启发 / 变化分类）",
        "代价：每帧毫秒级、0 token",
        "不负责：语义理解"], color=ACC3)
    arrow(d, (750, 240), (750, 300), ACC)
    arrow(d, (750, 440), (750, 500), ACC2)
    d.text((60, 690), "硬边界：判断不进反射层；对外发布永不自动。", font=ImageFont.truetype(FB, 20), fill=ACC2)
    p = os.path.join(OUT, "图-三层架构.png"); im.save(p); return p

def fig_fallback():
    W, H = 1500, 620
    im, d = canvas(W, H)
    d.text((40, 26), "图 2  定位回退链：每一档都有实测分数兜底", font=ImageFont.truetype(FB, 30), fill=FG)
    ys = 130
    box(d, (60, ys, 470, ys + 130), "① 模板 color", ["原图 1.000 / 换主题 0.42"], color=ACC)
    box(d, (540, ys, 950, ys + 130), "② 模板 edge", ["反色 0.919 / 模糊 0.53"], color=ACC2)
    box(d, (1020, ys, 1440, ys + 130), "③ 几何启发", ["输入框/弹窗/关闭钮候选"], color=ACC3)
    arrow(d, (470, ys + 65), (540, ys + 65), DIM)
    arrow(d, (950, ys + 65), (1020, ys + 65), DIM)
    box(d, (540, 320, 950, 470), "④ 通用腿（截图 + 模型判断）", ["慢、贵、但能处理任意未见过界面", "失败两次就退到这里，不硬点"], color=(230, 120, 120))
    arrow(d, (1230, ys + 130), (950, 320), (230, 120, 120))
    d.text((60, 520), "缩放是硬伤：整屏缩放 5% 时单尺度 1.000→0.635；加多尺度（0.75–1.25/0.025）恢复 1.000。", font=ImageFont.truetype(F, 20), fill=FG)
    p = os.path.join(OUT, "图-回退链.png"); im.save(p); return p

if __name__ == "__main__":
    print(fig_layers()); print(fig_fallback())