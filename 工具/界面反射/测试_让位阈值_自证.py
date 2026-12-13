# -*- coding: utf-8 -*-
"""让位阈值自证（债 act-local-move-yield-150ms，2026-12-13）。

只读：不点、不打字、不挪光标、不起 GUI。做法是把「她多久前动过键鼠」这个读数注入进去，
看判据拒不拒；同时打印阈值来源（常量名 + 值），并静态核对三个调用点没有第二个数。

跑法：python 测试_让位阈值_自证.py
退出码 0 = 全部通过。
"""
import io
import os
import re
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [OK]   " if cond else "  [FAIL] ") + name + (("  ← " + detail) if detail else ""))


import 闸门
import 动作_本地 as M

print("== 1. 阈值来源（唯一答案） ==")
TH = 闸门.MIN_USER_IDLE
print("  常量名: 闸门.MIN_USER_IDLE   值: %.1f 秒 (%d ms)" % (TH, int(round(TH * 1000))))
ok("闸门.MIN_USER_IDLE == 4.0（红线：停手满 4 秒）", TH == 4.0, "实得 %.3f" % TH)
ok("动作_本地._yield_threshold_s() 就是同一个数",
   abs(M._yield_threshold_s() - TH) < 1e-9, "实得 %.3f" % M._yield_threshold_s())

print("== 2. 注入读数：她 0.8 秒前动过 → 必须拒 ==")
_g_hook, _g_api, _g_last, _g_mine = 闸门.hook_idle, 闸门.api_ok, 闸门.last_input, 闸门.mine_ts
try:
    # (a) 低级钩子在线
    闸门.hook_idle = lambda *a, **k: 0.8
    _ok, _why, _idle, _src = M.gate_check()
    print("  钩子路径: ok=%s idle=%.1fs src=%s why=%s" % (_ok, _idle, _src, _why))
    ok("0.8s（钩子判定）被拒", _ok is False, str(_why))

    # (b) 钩子离线 → GetLastInputInfo 路径
    _now = time.time()
    闸门.hook_idle = lambda *a, **k: None
    闸门.api_ok = lambda: True
    闸门.last_input = lambda: (_now - 0.8, 0.8)
    闸门.mine_ts = lambda: 0.0
    _ok, _why, _idle, _src = M.gate_check()
    print("  LII 路径: ok=%s idle=%.1fs src=%s why=%s" % (_ok, _idle, _src, _why))
    ok("0.8s（GetLastInputInfo）被拒", _ok is False, str(_why))

    # (c) 0.8s 但那次输入是我自己发的（连点）→ 放，且理由里带读数
    闸门.mine_ts = lambda: _now - 0.8
    _ok, _why, _idle, _src = M.gate_check()
    print("  连点路径: ok=%s idle=%.1fs why=%s" % (_ok, _idle, _why))
    ok("0.8s 但是我的动作 → 放行", _ok is True, str(_why))

    print("== 3. 注入读数：她 4.5 秒前动过 → 必须放 ==")
    _now = time.time()
    闸门.hook_idle = lambda *a, **k: 4.5
    _ok, _why, _idle, _src = M.gate_check()
    print("  钩子路径: ok=%s idle=%.1fs src=%s" % (_ok, _idle, _src))
    ok("4.5s（钩子判定）放行", _ok is True, str(_why))

    闸门.hook_idle = lambda *a, **k: None
    闸门.last_input = lambda: (_now - 4.5, 4.5)
    闸门.mine_ts = lambda: 0.0
    _ok, _why, _idle, _src = M.gate_check()
    print("  LII 路径: ok=%s idle=%.1fs src=%s" % (_ok, _idle, _src))
    ok("4.5s（GetLastInputInfo）放行", _ok is True, str(_why))

    print("== 4. 判不了 → fail-closed（拒） ==")
    闸门.api_ok = lambda: False
    _ok, _why, _idle, _src = M.gate_check()
    ok("拿不到 GetLastInputInfo → 拒", _ok is False, str(_why))

    print("== 5. 闸门.py 自己吐出的阈值 = 4000ms ==")
    import subprocess
    _out = subprocess.run([sys.executable, os.path.join(HERE, "闸门.py"), "threshold"],
                          capture_output=True, text=True, encoding="utf-8")
    print("  " + (_out.stdout or "").strip())
    ok("threshold 子命令 = 闸门.MIN_USER_IDLE = 4000ms",
       '"ms": 4000' in (_out.stdout or "") and '"const": "闸门.MIN_USER_IDLE"' in (_out.stdout or ""))
finally:
    闸门.hook_idle, 闸门.api_ok, 闸门.last_input, 闸门.mine_ts = _g_hook, _g_api, _g_last, _g_mine

print("== 6. 静态：三个调用点没有第二个数 ==")
_src_move = open(os.path.join(HERE, "动作_本地.py"), encoding="utf-8").read()
ok("动作_本地.py 里已无旧判据 `_idle_ms() < 150 and not no_idle`",
   "_idle_ms() < 150 and not no_idle" not in _src_move)
ok("动作_本地.py human_move/run_cli 都问同一个闸 gate_check()",
   _src_move.count("gate_check()") >= 4, "出现 %d 次" % _src_move.count("gate_check()"))
_ps = open(os.path.join(HERE, "输入序列.ps1"), encoding="utf-8-sig").read()
ok("输入序列.ps1 里已无旧判据 `(Get-IdleMs) -lt 150`", "(Get-IdleMs) -lt 150" not in _ps)
ok("输入序列.ps1 的 MOVE 判据读 $script:YieldMs（闸门.MIN_USER_IDLE）",
   "$script:YieldMs" in _ps and "min_user_idle_ms" in _ps)
_spine = open(os.path.join(HERE, "脊髓统.py"), encoding="utf-8").read()
ok("脊髓统.py focus 段已无 `_idle_need = 4.0`", "_idle_need = 4.0" not in _spine)
ok("脊髓统.py 取 闸门.MIN_USER_IDLE", "float(_gate_dflt.MIN_USER_IDLE)" in _spine)
_bad = re.findall(r"if\s+_idle_ms\([^)]*\)\s*<", _src_move)
ok("动作_本地.py 无「if _idle_ms() < 常数」这种硬编码阈值", not _bad, str(_bad))

print("== 7. 端到端：CLI 这条路被 0.8s 读数挡住，一个字节都不发 ==")
_g_hook2 = 闸门.hook_idle
try:
    闸门.hook_idle = lambda *a, **k: 0.8
    M._ACT["injected"] = 0
    _rc, _out = M.run_cli(["-Action", "click", "-X", "1", "-Y", "1"])
    _j = __import__("json").loads(_out)
    print("  run_cli click → rc=%s %s" % (_rc, _out))
    ok("rc=3（拒绝，与 STOP/让位同一写法）", _rc == 3, str(_rc))
    ok("回执 state=refused / gate_target=yield / need_user=True",
       _j.get("state") == "refused" and _j.get("gate_target") == "yield" and _j.get("need_user") is True, str(_j))
    ok("读数 idle=0.8 且带阈值与来源",
       abs(float(_j.get("idle") or -1) - 0.8) < 0.2 and float(_j.get("threshold") or 0) == 4.0, str(_j))
    ok("一个输入事件都没发（injected=0）", M._ACT["injected"] == 0, str(M._ACT["injected"]))
finally:
    闸门.hook_idle = _g_hook2

print()
print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项: " + "; ".join(FAIL))
sys.exit(0 if not FAIL else 1)
