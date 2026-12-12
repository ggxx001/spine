# -*- coding: utf-8 -*-
"""t14 交接文档 + 变更日志。"""
import io, os

DOC = r"D:\嘎嘎大鱼\交接\团队\spine-hardening-t14-H4死线总账.md"
LOG = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"

DOC_BODY = """# t14 — H-4 收尾：紧死线没生效 / 跑超 4.5 倍不吭声

日期 2026-12-02 ｜ 成员 spine-engineer ｜ attempt 37a8d368-94b9-4c1c-a1e7-133d117f62de
备份 `脊髓统.py.bak-t14-20261202-010338`（改前）｜补丁脚本 `_patch_t14.py`

## 1. 调用链追踪：`--deadline-ms` 在哪一步丢的

不是「py-uia 走另一次调用没带参数」——**参数一直在传，是单位读错了**。

`脊髓统.py` 里同一个开关有两套语义，自己撞自己：

| 位置 | 写法 | 语义 |
| --- | --- | --- |
| 5837（find 解析） | `int(float(arg("--deadline-ms") or ...) * 1000)` | 当**秒** |
| 5888 / 5921 / 5995 / 6015（本文件往 `目标.py` 传） | `str(max(400, _left_ms()))` | 当**毫秒** |
| `目标.py:3458` | `opt.get("deadline_ms")` 直接当毫秒 | 毫秒 |

所以 `--deadline-ms 200` 被读成 **200000ms**：
- `_left_ms()` 一直是十几万，`max(400, ...)` 永远取大的那个；
- `目标.py:4024` 的 `_cap = _dl_now(≈199900) - BUDGET_LAUNCH_MS(400)` 远大于 `_py_budget(1200)`，**缩预算那段一次不进**；
- `degraded` 里没有 `uia_py_budget_shrunk`，`guard` 自然是 `{1200,1600}`。

## 2. t12 的 `{200,600,277}` 为什么 t13 复现不出来（现在能了）

- t12 那次用的是 **环境变量** `SPINE_FIND_DEADLINE_S=1.0`（走的是「秒」那条分支，没被乘错）→ 1000ms 真死线 → 命中缩预算 → `{200,600,277}`。
- t13 用的是 **命令行** `--deadline-ms 200`（走「秒」分支 ×1000）→ 200 秒 → 不缩。
- 两者环境一样，**只差入口不同**。修完后两条入口都一致：

```
# 命令行入口（修后）
目标.py resolve --window 记事本 --name "UTF-8" --deadline-ms 200
  → guard {"mode":"hard","budget_ms":200,"hard_ms":600,"wall_ms":248..294,"over_budget":false,"result":"ok"}
    degraded ["text_miss","uia_py_budget_shrunk"]
# 环境变量入口（修后，t12 的老口径）
  → guard {"budget_ms":200,"hard_ms":600,"wall_ms":246}     ← t12 的 277 在这一档
```

## 3. 改了什么

1. **单位**：`--deadline-ms` 按毫秒读；`--timeout-find` 与 `SPINE_FIND_DEADLINE_S` 仍按秒（名字里带 S）。回执新增 `deadline_unit`。
2. **传下去的下限**：`max(400, _left_ms())` → `max(120, _left_ms())`（OCR 那处 800→200）。死线只剩 200ms 时再硬顶 400 就是擅自加价。
3. **总账**（`main()` 出口统一盖戳，覆盖 find 的所有提前 return）：

| 字段 | 含义 |
| --- | --- |
| `deadline_ms` / `deadline_unit` | 调用方要的（及其单位） |
| `wall_ms` | find 段实际跑了多久（`main()` 起算） |
| `proc_wall_ms` | 进程起算的整条命令 wall（跟复验员秒表同口径） |
| `over_deadline` / `over_deadline_ratio` | 超没超、几倍 |
| `why` 追加 | 超了就把「实际 X ms / 要的是 Y ms（Z 倍）」写进 why |

4. 三个小毛病：`precheck.levels[].verdict` 项不存在时写 `missing`（原写 `ok`）；一级弹层读不到时**只补读不重发键**（最多 3 次，回执 `popup_reads`）；点按钮时 why 不再说「点中了输入框」。

## 4. 改前 / 改后原文

```
# ① 紧死线（复验员那三条命令之「垂直滚动条」）
改前: deadline_ms 字段根本不存在；guard {budget_ms:1200, hard_ms:1600}
改后: python 脊髓统.py find --window 记事本 --name 垂直滚动条 --deadline-ms 200
  → {"ok":true,"deadline_ms":200,"deadline_unit":"ms","wall_ms":952,"over_deadline":true,
     "over_deadline_ratio":4.76, "why":"…L1b(py-uia): 死线只剩 -286ms，预算从 1200 缩到 200…
            实际跑了 952ms，调用方要的是 200ms（4.76 倍）——超了对调用方的承诺，我把它写在这儿，不等人来量。"}
三条：垂直滚动条 952ms/4.76×、文本编辑器 802ms/4.01×、状态栏 813ms/4.07×（全部 over_deadline:true）

# ② 默认（不带开关）
  → deadline_ms 4000, deadline_unit "s", wall_ms 183, proc_wall_ms 184, over_deadline false

# ③ 小毛病：项不存在
改前: precheck.levels[0] = {matched:null, candidates:[], verdict:"ok"}
改后: {matched:null, candidates:[], verdict:"missing"}（外层 reason 仍是 item_not_found）

# ④ 小毛病：点按钮 why
改前（.bak-t7 版，点叠在输入框上的 Label）: control_before "TextControl:  点我  "，
     why "点中了输入框（输入框不随点击改变画面）…"
改后: into_input false,
     why "点中了：画面有变化（pixel_changed=True…）。落点上点前是 TextControl:  点我  ——不是输入框，别按输入框读这条回执"
对照组（真落在 Edit 上）: into_input true，照旧「点中了输入框」——宽松面没被误伤。

# ⑤ 弹层假阴性
改后连跑三次 编辑(E)/全选(A)：popup_seen 1 / popup_reads 1 / verdict ok（三次一致）
```

## 5. 老实说清楚的三件事

1. **命令整体仍是 ~1.0s，对 200ms 是 4.0–4.8 倍**。缩的是 py-uia 那段预算，不是解释器启动（~90ms）和前面几层。要真的 200ms 内跑完，只能「少做几层」——那是另一个决定，我没替调用方做；现在回执把倍数写出来了。
2. 判据收紧（`_into_typed` 现在要求「点之前落点上就是 Edit/Document」）：可能把「点在网页画布上、焦点落进内部输入框」这类老宽松面判成没点中——真值上更准，但**这是收紧，不是放宽**，若某条老命令因此变红，按新回执的 `control_before` 看就行。
3. `over_budget`（guard 层）比的是 `budget+400ms` 启动余量，不是裸 budget；两个口径同时在回执里，别看混。

## 6. 现场清理
- 测试靶窗（叠加靶 pid 30012、输入框按钮靶 pid 36164）已关。
- 她的记事本 58069300：测试「最大化」时被最大化过一次，已 `ShowWindow(SW_RESTORE)` 还原到 `(27,571,600×347)`、`IsZoomed=0`；正文未动。

## 7. 文件
- 改：`工具\\界面反射\\脊髓统.py`（单位解析、下限、总账、verdict、补读、why、`_RECEIPT_KEEP` 加 4 个字段）
- 新增：`_patch_t14.py`、`_测试_叠加靶.ps1`、`_测试_输入框按钮靶.ps1`
- 备份：`脊髓统.py.bak-t14-20261202-010338`
"""

LOG_ADD = """

## 2026-12-01.15（t14：H-4 死线收尾 + 总账）
- 根因：`--deadline-ms` 在 `脊髓统.py:5837` 被当**秒**乘了 1000，而内部调用点传的是**毫秒**——
  `--deadline-ms 200` 实际成了 200000ms，缩预算那段永不触发。现按毫秒读；`--timeout-find`/
  `SPINE_FIND_DEADLINE_S` 仍按秒，回执加 `deadline_unit`。
- 传给 `目标.py` 的下限 `max(400,…)`→`max(120,…)`（OCR 800→200），不再擅自加价。
- find 回执加总账：`deadline_ms / deadline_unit / wall_ms / proc_wall_ms / over_deadline / over_deadline_ratio`，
  超了自动写进 why（例：952ms vs 200ms，4.76 倍）。折叠白名单同步加这 4 个键。
- 小毛病：`precheck.levels[].verdict` 项不存在写 `missing`；一级弹层读不到时只补读不重发键（`popup_reads`）；
  点按钮 why 不再写「点中了输入框」（判据改为「点之前落点上就是 Edit/Document」）。
- 备份 `脊髓统.py.bak-t14-20261202-010338`；补丁 `_patch_t14.py`。
"""

for p, add in ((DOC, DOC_BODY), (LOG, LOG_ADD)):
    if p == DOC:
        io.open(p, "w", encoding="utf-8", newline="").write(add)
    else:
        s = io.open(p, encoding="utf-8").read()
        io.open(p, "w", encoding="utf-8", newline="").write(s.rstrip() + add)
    print("ok", p, os.path.getsize(p))
