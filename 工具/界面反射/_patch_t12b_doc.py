# -*- coding: utf-8 -*-
"""把 t12 追补（precheck/verify 拆分）写进交接文档与变更日志。"""
import io, os

DOC = r"D:\嘎嘎大鱼\交接\团队\spine-hardening-t12-收口三项.md"
LOG = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"

DOC_ADD = """

## 7. 追补（队长拍板：拆，永远先做）
**口径**：`--no-verify` 只关**事后**效果验证；**事前核对**（这一项在不在、是不是灰的、有没有歧义）永远做——
核对不是「验证」，是「决定按不按」，判断归人，不归开关。

**改法**：`cmd_menu` 里再分两条账：
- `_precheck = {"done": true, "checks": ["level_popup_exists","item_exists","item_enabled","no_ambiguity"], "levels": [...]}`，
  逐级记 `want / mnemonic / popup_seen / items_read / matched / candidates / enabled / verdict`；
  基线 `_sig0` 和每级 `_sig1` 都**无条件**读（原来 `if verify else {}` 是后门）。
- `verify = {"enabled": bool(verify), "state": ..., "checks": [...]}`，`--no-verify` 时 `enabled:false, checks:[]`。
- 两个字典都进了折叠白名单 `_RECEIPT_KEEP`（否则 `_fold_receipt` 会把它们吞掉——第一次验就是栽在这）。

**回执对照（同一窗口、同一批命令）**
```
# 改前：--no-verify 连事前核对一起关掉 → 读不到弹层，只能报 menu_not_opened，等于瞎按
menu --path "编辑(E)/查" --no-verify
  → （改前）reason:"menu_not_opened"  extra{popup_seen:0, menu_items_read:0}

# 改后：事前核对照做，歧义照拦
  → effect_state:"ambiguous_item" keys_sent:["Alt+E"]
    precheck{1 级: want 查, popup_seen 1, items_read 16,
             candidates:[查找(F)..., 查找下一个(N)..., 查找上一个(V)...], verdict:"ambiguous"}
    verify{enabled:false, state:null, checks:[]}
    why 末尾：「事后验证已关（--no-verify），事前核对照做。」

menu --path "编辑(E)/不存在的项(Z)" --no-verify
  → effect_state:"item_not_found"（改前是 menu_not_opened，等于什么都没核）

menu --path "编辑(E)/全选(A)" --no-verify
  → state:"ok" effect_state:"sent_unverified"
    precheck{1 级: matched "全选(A)\\tCtrl+A", enabled:true, verdict:"ok"}
    verify{enabled:false}  why 里写「事前核对照做：1 级都核过」

menu --path "编辑(E)/全选(A)"（默认 verify 开）
  → effect_state:"sent_unverified"
    precheck{...verdict:"ok"}  verify{enabled:true, state:"sent_unverified",
                                     checks:["new_windows","menu_popup","target_pid"]}
```
备份 `脊髓统.py.bak-t12b-20261202-005731`，补丁脚本 `_patch_t12b.py`；`py_compile` rc=0。
"""

log_add = """

## 2026-12-01.14（t12 追补：precheck / verify 拆开）
- `menu` 的「事前核对」（这一项在不在/是不是灰的/有没有歧义）不再受 `--no-verify` 影响；`--no-verify` 只关事后效果验证。
  回执分两栏：`precheck{done,checks,levels[]}` 与 `verify{enabled,state,checks}`；`--no-verify` 时 why 里写
  「事后验证已关（--no-verify），事前核对照做」。
- 两个键加进 `_RECEIPT_KEEP`（不加就被 `_fold_receipt` 吞掉，第一次验就是栽在这）。
- 改前 `menu --path "编辑(E)/查" --no-verify` → `menu_not_opened`（什么都没核）；改后 → `ambiguous_item` + 3 个候选。
- 备份 `脊髓统.py.bak-t12b-20261202-005731`；补丁 `_patch_t12b.py`。
"""

for p, add in ((DOC, DOC_ADD), (LOG, log_add)):
    s = io.open(p, encoding="utf-8").read()
    io.open(p, "w", encoding="utf-8", newline="").write(s.rstrip() + add)
    print("ok", p, os.path.getsize(p))
