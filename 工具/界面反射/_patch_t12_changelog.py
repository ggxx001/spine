# -*- coding: utf-8 -*-
import io, os

p = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"
s = io.open(p, encoding="utf-8").read()
add = """

## 2026-12-01.13（t12 收口三项）
- **菜单同前缀多项不再静默挑一个**：`cmd_menu` 命中多项 → `effect_state:"ambiguous_item"`，一个键都不发，
  列全部候选（name/mnemonic/enabled/rect）+ `match_by` + `example_item`；带括号 `查找(f)` 照旧执行。
  改前 `编辑(E)/查找`、`编辑(E)/查` 都是 confirmed + keys_sent[Alt+E,F]；改后只发 Alt+E 并报歧义。
- **H-3 无 `--window` 时 `pixel_changed` 不再假 false**：`_tgt_h` 用 `_gc["window_hwnd"]` 顶上，真无窗口写
  `pixel_changed:null` + `pixel_changed_source:"no_window"`。对照：改前 `changed:true → ok:false no_effect`，
  改后 `pixel_changed:true → ok:true state:ok`。
- **H-4 死线不再被叶子硬超时越权**：`目标.py` py-uia 调用方按剩余死线反推预算（记 `uia_py_budget_shrunk`），
  `hard_ms = 预算 + BUDGET_LAUNCH_MS`；`uia_py_guard` 增 `budget_ms`/`over_budget`。
  死线 1s 对照：改前 hard_ms=1600（越过 1000ms 死线），改后 budget_ms=200 / hard_ms=600。
- 备份 `脊髓统.py.bak-t12-20261202-005333`、`目标.py.bak-t12-20261202-005333`；补丁脚本 `_patch_t12.py`。
- 已知旁路：`--no-verify` 会连带关掉菜单项核对（读弹层就是 verify 的一部分），口径待定。
  交接：`交接\\团队\\spine-hardening-t12-收口三项.md`。
"""
io.open(p, "w", encoding="utf-8", newline="").write(s.rstrip() + add)
print("ok", os.path.getsize(p))
