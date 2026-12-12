# -*- coding: utf-8 -*-
"""直接问旧判据：_screen_rect_uncovered（20 点网格 + WindowFromPoint）对这个 box 怎么说。

用法：python _测试_t15_旧判据.py <h 窗口句柄> <x1> <y1> <x2> <y2>
"""
import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader

OLD = r"D:\嘎嘎大鱼\工具\界面反射\脊髓统.py.bak-t15-20261202-011404"
name = "_spine_old_t15"
loader = SourceFileLoader(name, OLD)
spec = importlib.util.spec_from_loader(name, loader)
mod = importlib.util.module_from_spec(spec)
sys.modules[name] = mod
loader.exec_module(mod)

hwnd = int(sys.argv[1])
box = [int(v) for v in sys.argv[2:6]]
ok_box, det_box = mod._screen_rect_uncovered(hwnd, box)
ok_win, det_win = mod._screen_rect_uncovered(hwnd, None)
print(json.dumps({"box_trusted": ok_box, "box_detail": det_box,
                  "win_trusted": ok_win, "win_detail": det_win},
                 ensure_ascii=False, default=str))
