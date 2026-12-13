# -*- coding: utf-8 -*-
import ctypes, ctypes.wintypes as wt, time, os, sys
sys.path.insert(0, r"D:\嘎嘎大鱼\eye-test")
import importlib.util
spec = importlib.util.spec_from_file_location("ge", r"D:\嘎嘎大鱼\eye-test\gaga-eyes.py")
ge = importlib.util.module_from_spec(spec); spec.loader.exec_module(ge)
print("focus", ge.focus("debug.log"))
ge.key("ctrl+a")     # select my injected text only if it's a separate line; safer: undo below
ge.key("ctrl+z"); ge.key("ctrl+z"); ge.key("ctrl+z")
time.sleep(0.2)
print("done undo")
print("shot", ge.shot(r"D:\嘎嘎大鱼\eye-test\undo.png"))
