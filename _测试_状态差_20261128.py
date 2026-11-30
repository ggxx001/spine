# -*- coding: utf-8 -*-
"""状态差判定单测（2026-11-28）：_img_diff 双判据 + _state_diff 字段。

不需要真机。真机验证另跑（记事本标题栏/文件菜单），这是纯函数层的钉子。
"""
import importlib.util as il
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = il.spec_from_file_location("spine_mod", os.path.join(HERE, "脊髓统.py"))
mod = il.module_from_spec(spec)
spec.loader.exec_module(mod)

from PIL import Image, ImageDraw

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra else ""))
    if not cond:
        fails.append(name)


def base():
    im = Image.new("RGB", (480, 270), (245, 245, 245))
    d = ImageDraw.Draw(im)
    d.rectangle([10, 10, 470, 40], fill=(230, 230, 230))
    return im


# 1) 光标/闪烁级：2×16 的一根竖线 → 不算变化（这是旧版整幅比较最容易误报的形态）
a = base()
b = base()
ImageDraw.Draw(b).rectangle([100, 120, 101, 135], fill=(0, 0, 0))
r = mod._img_diff(a, b)
check("caret 微小变化不算 significant", r["significant"] is False, str(r))

# 2) 远处一块 60×60 的更新（落点 160×120 之外）→ 算变化
c = base()
ImageDraw.Draw(c).rectangle([380, 190, 440, 250], fill=(20, 120, 220))
r = mod._img_diff(a, c)
check("远处 60×60 变化算 significant", r["significant"] is True, str(r))

# 3) 细长一行字（比例低但块够长）→ 算变化
d = base()
ImageDraw.Draw(d).rectangle([60, 200, 300, 206], fill=(0, 0, 0))
r = mod._img_diff(a, d)
check("长条文字变化算 significant", r["significant"] is True, str(r))

# 4) 尺寸不同 → 直接算变化（窗口被改大小本身是状态变化）
r = mod._img_diff(a, base().resize((400, 225)))
check("尺寸不同算 significant", r["significant"] is True, str(r))

# 5) None → 不算（拿不到截图不能当证据）
r = mod._img_diff(a, None)
check("None 不算 significant", r["significant"] is False, str(r))

# 6) _state_diff：前台/窗口数/标题
s0 = {"fg": 1, "wins": 10, "title": "无标题 - 记事本"}
s1 = {"fg": 1, "wins": 10, "title": "无标题 - 记事本"}
check("完全相同 → 空列表", mod._state_diff(s0, s1) == [])
s2 = dict(s1, fg=7)
check("前台变了 → fg", mod._state_diff(s0, s2) == ["fg"])
s3 = dict(s1, wins=11)
check("窗口数变了 → wins", mod._state_diff(s0, s3) == ["wins"])
s4 = dict(s1, title="*无标题 - 记事本")
check("标题变了 → title", mod._state_diff(s0, s4) == ["title"])

# 7) click_verdict 未被改坏：只有状态变化时也能通过（changed_any 传进 pixel_changed）
check("click_verdict 状态变化可通过",
      mod.click_verdict(pixel_changed=True, ident_changed=False, focus_only=False,
                        into_typed=False, focus_is_at_point=False) is True)
check("click_verdict 只有焦点变不算",
      mod.click_verdict(pixel_changed=False, ident_changed=False, focus_only=True,
                        into_typed=False, focus_is_at_point=False) is False)

print("\n失败 %d 条" % len(fails))
sys.exit(1 if fails else 0)
