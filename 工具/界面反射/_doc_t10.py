# -*- coding: utf-8 -*-
import io

doc = r'''# t10：menu 发键前核对菜单项 + 收紧成功证据（B3）

日期：2026-12-02 00:48 ｜ 文件：`D:\嘎嘎大鱼\工具\界面反射\脊髓统.py` ｜ 备份：`脊髓统.py.bak-t10-20261202-0047`

## 三句

1. **改哪个**：`脊髓统.py` 的 `cmd_menu`（含 `_menu_items_uia` 加 enabled/rect/助记键、新增 `_menu_mnemonic_of` / `_ime_like_window` / `_win_of_title`、`_RECEIPT_KEEP` 加字段）。
2. **为什么**：t8 复验指出 B3 没过——菜单项存不存在从不校验（`Z` 不存在的项照样进 `keys_sent`），效果判定把任何新窗口都当成功（输入法组字窗被当成「菜单生效」）。
3. **改完哪个表现变**：`menu --path "编辑(E)/不存在的菜单项(Z)"` 从「发了 Z、报 partial」变成「不发 Z、报 `item_not_found` 并列出该层真实 13 项」；`--path "不存在的菜单(X)/查找(F)"` 从「confirmed（靠输入法窗）」变成 `menu_not_opened`。

## 改前 → 改后（同一条命令，原文回执）

| 命令 | 改前（t8 记录的原文） | 改后（本次实测） |
| --- | --- | --- |
| `menu --path "编辑(E)/不存在的菜单项(Z)"` | `ok:true effect_state:"partial" keys_sent:["Alt+E","Z"] menu_opened:[…]` | `ok:true reason:"item_not_found" keys_sent:["Alt+E"] keys_confirmed:["Alt+E"] keys_unverified:[]`，why 里列出 13 个真实项 |
| `menu --path "不存在的菜单(X)/查找(F)"` | `ok:true effect_state:"confirmed"`，理由 `new_windows:[{c:"MSCTFIME Composition"}]` | `ok:true reason:"menu_not_opened" state:"no_effect" keys_unverified:["Alt+X"]`，why：「Alt+X 发出去后没看到菜单弹层，不敢接着按项键」 |
| `menu --path "编辑(E)/查找(F)"`（正文非空） | `sent_unverified`，windows 里没有「查找」 | `effect_state:"confirmed"`，`new_windows:[{"t":"查找","c":"#32770","pid":5380,"kind":"dialog"}]`，`keys_confirmed:["Alt+E","F"]` |
| 同上（正文为空） | `sent_unverified`（当时误以为是回归） | `reason:"item_disabled"`，why：「第 1 级「查找」现在是灰的（UIA IsEnabled=false）——按了也只会把菜单关掉」 |

## t3 → t8 那条「回归」的根因（已查清）

不是代码回归，也不是 IME：**经典记事本的「查找」在正文为空时是灰的**（`IsEnabled=false`）。
t3 那次正文里有字，`查找` 可用 → `confirmed`；t10 复现时正文是空的 → 按 `F` 只会把菜单关掉，什么都不发生。
同时段旁证：同一窗口 `Ctrl+H`（替换）能开、`Ctrl+G`（转到）能开、`Ctrl+F` 什么都不发生——因为 `查找` 灰了。
现在这条状态在发键**之前**就读出来并写进回执，不会再被当成「坐标偏了 / 键没发出去」。

## 具体改法

1. **发键前核对（①）**：每进一级，`Alt+助记键` 之后读一次弹层项（`_menu_items_uia` 现在返回 `n` 名称 / `e` IsEnabled / `r` 矩形 / `mn` 助记键）。三种判定：
   - 没弹层 → `menu_not_opened`（不再往下按）；
   - 找不到该项 → `item_not_found` + `items` 真实清单 + `next_cmd`；
   - 找到但 `e=false` → `item_disabled`（why 说明灰的原因在目标窗口自己的状态）。
   找不到 / 是灰的，**一个键都不往下一级发**。
2. **成功证据收紧（②）**：`confirmed` 只认「属于目标进程的 `#32770` 对话框」或「目标进程自己的新窗口」；输入法窗（类名或标题含 `MSCTFIME` / `MSCTF` / `Default IME` / `CitImeWindow` / `InputMethod`，或类名恰为 `IME`）直接排除；别人的窗口（如常驻的 `hexin_UserEnum`，#32770、pid 37824）按 pid 排除。被排除的都进 `effect.dropped_windows` 并写明理由。
3. **keys_confirmed / keys_unverified（t9 追加要求）**：`keys_confirmed` 只放有独立证据的键，`keys_unverified` 放「发出去了但没有任何证据」的键；`partial` 的 why 不再出现「生效」，改成「前 N 级确定展开，第 N+1 级未验证」。
4. `_RECEIPT_KEEP` 加 `keys_sent / keys_confirmed / keys_unverified / keys_failed / effect_state / strategy / items / items_grey / item / item_found / popup_seen / menu_items_read / want_item`——折叠后仍看得出哪个键有证据。

## 验证记录（原文）

```
python 脊髓统.py menu --window "无标题 - 记事本" --path "编辑(E)/查找(F)"
→ effect_state=confirmed  keys_confirmed=["Alt+E","F"]  new_windows=[{t:查找,c:#32770,pid:5380,kind:dialog}]  ms=839

python 脊髓统.py menu --window "无标题 - 记事本" --path "编辑(E)/不存在的菜单项(Z)"
→ reason=item_not_found  keys_sent=["Alt+E"]  keys_confirmed=["Alt+E"]  keys_unverified=[]  items 13 项

python 脊髓统.py menu --window "无标题 - 记事本" --path "不存在的菜单(X)/查找(F)"
→ reason=menu_not_opened  state=no_effect  keys_unverified=["Alt+X"]

python 脊髓统.py menu --window "无标题 - 记事本" --path "编辑(E)/查找(F)"   # 正文清空后
→ reason=item_disabled  keys_confirmed=["Alt+E"]  item={"name":"查找(F)...\tCtrl+F","enabled":false}
```

IME 过滤单测（逐个类名过 `_ime_like_window`）：`MSCTFIME UI`→True、`MSCTFIME Composition`→True、`IME / Default IME`→True、`#32770 查找`→False、`#32768`→False、`Notepad 无标题 - 记事本`→False，PASS。

## 局限 / 没做的

- 3 层以上路径的逐级核对代码走到了，但没真窗口验证（记事本只有 2 层）。
- 「项存在且可用、键也发了、界面就是没反应」仍只报 `sent_unverified`（诚实标未验证），不自愈重试。
- WinUI3 记事本（项名无括号助记键）走 `--accel` / 项名尾部加速键那条路，本次没回归。
- `--accel` 路径没有「发前核对」——那条路本来不查菜单项。

## 回退

```
Copy-Item 脊髓统.py.bak-t10-20261202-0047 脊髓统.py -Force
```
'''
p = r'D:\嘎嘎大鱼\交接\团队\spine-hardening-t10-B3菜单项核对.md'
io.open(p, 'w', encoding='utf-8').write(doc)
print('written', p, len(doc))

log = r'D:\嘎嘎大鱼\交接\脊髓-变更日志.md'
entry = '''
## 2026-12-01.12（t10，2026-12-02 00:48）menu：发键前核对菜单项 + 收紧成功证据

- **发键前核对**：每进一级先读弹层项（名称/IsEnabled/矩形/助记键）。弹层没开 → `menu_not_opened`；项不存在 → `item_not_found` + 真实项清单；项是灰的 → `item_disabled`。这三种情况都**不再往下发键**。
- **成功证据**：`confirmed` 只认目标进程的 `#32770` 或目标进程自己的新窗口；输入法窗（MSCTFIME/MSCTF/Default IME/IME）与外来窗口进 `effect.dropped_windows` 并注明理由。
- **keys_confirmed / keys_unverified**：按证据把键分两列；`partial` 的 why 不再说「生效」。
- 查清 t3→t8 的「回归」：不是代码也不是 IME，是**记事本正文为空时「查找」是灰的**（旁证：同窗口 Ctrl+H / Ctrl+G 都能开，Ctrl+F 没反应）。
- 备份 `脊髓统.py.bak-t10-20261202-0047`；交接 `交接\\团队\\spine-hardening-t10-B3菜单项核对.md`。
'''
io.open(log, 'a', encoding='utf-8').write(entry)
print('log appended')
