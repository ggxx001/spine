# -*- coding: utf-8 -*-
"""t7 取证 1：B3（发键失败不许报成功）+ H4（菜单新开算 partial）。
用法：python -X utf8 _测试_t7_menu_rc_20261202.py
"""
import importlib.util
import json
import sys

HERE = r"D:\嘎嘎大鱼\工具\界面反射"
spec = importlib.util.spec_from_file_location("spine", HERE + r"\脊髓统.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

print("=== 1) 发键失败：把 run_motor 打成 rc=7（模拟电机没起来）===")
_orig = m.run_motor
m.run_motor = lambda *a, **k: (7, json.dumps({"ok": False, "why": "假的：电机没起来"}))
rc, blob = m.cmd_menu("记事本", "编辑(E)/查找(F)")
d = json.loads(blob)
print("rc=", rc, "ok=", d.get("ok"), "state=", d.get("state"), "effect_state=", d.get("effect_state"))
print("keys_sent=", d.get("keys_sent"), "keys_failed=", json.dumps(d.get("keys_failed"), ensure_ascii=False))
print("why=", d.get("why"))
m.run_motor = _orig

print()
print("=== 2) 同一句真跑（电机正常）：应为 confirmed ===")
for i in range(2):
    rc, blob = m.cmd_menu("记事本", "编辑(E)/查找(F)")
    d = json.loads(blob)
    print("run%d rc=%s ok=%s effect_state=%s keys_sent=%s new=%s why=%.60s"
          % (i + 1, rc, d.get("ok"), d.get("effect_state"), d.get("keys_sent"),
             [w["t"] for w in (d.get("effect") or {}).get("new_windows") or []], d.get("why")))
    m.run_motor("-Action", "key", "-Keys", "{ESC}")
    m.run_motor("-Action", "key", "-Keys", "{ENTER}")
    import time
    time.sleep(0.4)
