# -*- coding: utf-8 -*-
"""诊断：为什么工具入口的回执包装抛 'int' object is not iterable。

只读诊断，不改代码；点的是记事本标题栏（无害）。
"""
import importlib.util as il
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
spec = il.spec_from_file_location("spine_mod", os.path.join(HERE, "脊髓统.py"))
mod = il.module_from_spec(spec)
spec.loader.exec_module(mod)

orig = mod._receipt_wrap


def wrapped(rc, blob, cmd=None, elapsed_ms=None):
    try:
        return orig(rc, blob, cmd=cmd, elapsed_ms=elapsed_ms)
    except Exception:
        print("=== _receipt_wrap 异常 ===", file=sys.stderr)
        traceback.print_exc()
        raise


mod._receipt_wrap = wrapped
sys.argv = ["脊髓统.py", "click", "--rel", "0.5", "0.02", "--window", "记事本"]
rc, blob = mod.main()
print("rc=", rc)
print(blob[:300])
