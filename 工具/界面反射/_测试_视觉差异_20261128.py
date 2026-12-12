# -*- coding: utf-8 -*-
"""视觉差异反射的单测（2026-11-28.12）

测三件事：
1. 同样的画面 → 不算变；
2. 只改一个小数字（14×21，177px）→ 要算变（旧阈值 28×28 会漏）；
3. 缩略图上的变化框能翻回屏幕坐标，且与 (l,t,r,b) 约定一致。

跑：python _测试_视觉差异_20261128.py
"""
import json
import sys

import 脊髓统 as m

out = []
ok_n = 0


def case(name, cond, detail=""):
    global ok_n
    out.append({"case": name, "pass": bool(cond), "detail": detail})
    ok_n += 1 if cond else 0


def _img(w=480, h=300, color=(255, 255, 255)):
    from PIL import Image
    return Image.new("RGB", (w, h), color)


# 1. 同一张 → 不算变
a = _img()
case("同画面不算变", m._img_diff(a, a)["significant"] is False, json.dumps(m._img_diff(a, a), ensure_ascii=False))

# 2. 小数字变化（14×21）→ 算变
b = _img()
from PIL import ImageDraw
ImageDraw.Draw(b).rectangle([100, 50, 113, 70], fill=(0, 0, 0))
d2 = m._img_diff(a, b)
case("14×21 的小变化算变", d2["significant"] is True, json.dumps(d2, ensure_ascii=False))

# 3. bbox 必须是绝对位置 + 宽高，不是只有宽高
case("bbox 是 [l,t,w,h] 绝对位置", d2["bbox"][:2] == [100, 50] and d2["bbox"][2:] == [14, 21],
     str(d2["bbox"]))

# 4. 缩略图坐标 → 屏幕坐标：(l,t,r,b) 约定
import 目标
import subprocess, time, os
w, _why = 目标.pick_window("远端变化")
_launched = None
if not w:
    # 2026-11-28.22：测试窗不一定开着——自己拉一个，测完关掉，别让用例依赖环境。
    try:
        _launched = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "_测试_远端变化_tk.py")])
        for _ in range(20):
            time.sleep(0.3)
            w, _why = 目标.pick_window("远端变化")
            if w:
                break
    except Exception:
        _launched = None
if w:
    hwnd = w["hwnd"]
    box = m._win_rect(hwnd)          # (l, t, r, b)
    wpx, hpx = box[2] - box[0], box[3] - box[1]
    thumb = m._thumb(box, hwnd=hwnd)
    sz = list(thumb.size)
    fake = {"bbox": [10, 20, 20, 20], "size": sz}
    cen = m._diff_center_screen(fake, hwnd)
    exp_x = int(box[0] + (10 + 10) * wpx / float(sz[0]))
    exp_y = int(box[1] + (20 + 10) * hpx / float(sz[1]))
    case("缩略图中心翻回屏幕坐标", cen == [exp_x, exp_y],
         "got=%s exp=%s box=%s thumb=%s" % (cen, [exp_x, exp_y], box, sz))
    case("翻回来的点在窗口内",
         cen and box[0] <= cen[0] <= box[2] and box[1] <= cen[1] <= box[3], str(cen))
else:
    case("缩略图中心翻回屏幕坐标", False, "没找到「远端变化」测试窗")
    case("翻回来的点在窗口内", False, "没找到「远端变化」测试窗")

if _launched is not None:
    try:
        _launched.terminate()
    except Exception:
        pass

obj = {"pass": ok_n, "total": len(out), "cases": out}
print(json.dumps(obj, ensure_ascii=False))
sys.exit(0 if ok_n == len(out) else 1)
