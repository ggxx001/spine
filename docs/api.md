# 脊髓动词参考（40 个引擎动词）

本文是**参考手册**：每个动词的用途、参数、回执字段、真实失败形态、可复制示例。
以代码为准：参数取自 `spine/_engine/脊髓统.py` 里各动词分支实际读的 `arg()/has()`
（标「代码分支，未实跑」的条目是静态取证；标「实跑」的条目附了真实回执）。

## 0. 三个入口

| 入口 | 写法 | 说明 |
|---|---|---|
| 引擎动词（本文主体） | `python -m spine <动词> …` | 40 个，`_VERBS_QUICK`（`脊髓统.py:6800`） |
| 包动词 | `python -m spine --version` / `verbs` / `serve` / `install` / `upgrade` / `rollback` / `升级` | 7 个，`spine/cli.py:18`；升级组见 §9 |
| 脚本直调 | `python 脊髓统.py <动词> …` | 与 `-m spine` 同一条分发链 |

- **`version` 不是动词**：裸 `python -m spine version` 会被引擎当未知动词处理，
  （进程退出码 2）、`reason:"unknown_verb"`（见 §3 失败形态）。要看版本用 `--version`。
- `python -m spine --help` 会落到引擎的 help 分支：`{"ok":true,"help":true,"verbs":[…]}`。
- 运行环境要求：能写 `%USERPROFILE%\.spine`（或设 `SPINE_HOME`），否则启动阶段就报
  `WinError 5`，压根到不了动词。

本文默认：工作目录 `D:\work\spine`，Python 虚拟环境 `.venv`。

---

## 1. 契约：`spine-receipt/1`

来源 `spine/_engine/脊髓-回执schema-v1.json`（生成物，源=`工具/界面反射/回执.py`），
校验器 `spine/_engine/回执.py`。

### 1.1 字段表

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `api_version` | ✅ | string | 固定 `"spine-receipt/1"` |
| `verb` | ✅ | string | 本次动词名；折叠/失败时也可能带参数残留 |
| `contract` | ✅ | string | 同上固定值，冗余但必填 |
| `state` | ✅ | enum | 七态之一，见 §1.2 |
| `layer` | ✅ | string | 哪一层给的结论：`verb`/`none`/`template`/`vision`/`selfcheck`… |
| `ok` | — | bool | 布尔结论。**`status` 这类老动词可以没有这个字段**，此时按进程退出码归一 |
| `dry` | — | bool | 只演算未动手 |
| `stopped` / `blocked` / `over_budget` / `trusted` | — | bool | 中止/被挡/超预算/可信标记 |
| `why` / `reason` / `next` | — | string | 人话原因 / 机读原因 / 下一步建议 |
| `error` / `code` / `name` / `window` / `query` | — | string | 错误原文、错误码、控件名、窗口、查询串 |
| `verdict` / `state_raw` / `steps_kind` | — | string | 老字段（verdict 与 state 同值）、改写前原值、步骤种类 |
| `evidence_dir` / `evidence_path` | — | string | 失败证据目录 / 折叠回执的落盘全量 |
| `ms` | — | number | 动词自报耗时（毫秒）。**是「这个动词一共花了几毫秒」，不代表动作本身的耗时**：`status` 这类要探测多个接口的动词会明显偏大（实测 7097ms，见该条目）；同一份回执里另可能有 `elapsed_ms`/`wall_ms` 等专用计时，冲突时以专用字段为准 |
| `n` / `count` | — | number | 条数 / 计数 |
| `elapsed_ms` / `deadline_ms` / `wall_ms` / `actual_ms` / `budget_ms` | — | number | 预算与实测耗时（find 系真实用） |
| `target` / `identity` | — | object | 目标进程/窗口身份与实例/构建期望 |
| `schema_error` / `schema_error_fields` | — | string/array | 自校验失败时写入 |

**回执顶层没有 `rc` 键**：`rc` 是 `python -m spine …` 这个**子进程的退出码**（`subprocess` 的
`p.returncode`、PowerShell 的 `$LASTEXITCODE`），引擎内部只把它当函数参数传（`_receipt_state(d, rc)`，
`脊髓统.py:6204`），不写进回执顶层。实测 `version`/`status`/`find`/`macro`/`ops` 的顶层键清单里都没有它。
要判结果看 `state`/`ok`；要看进程怎么退，去读退出码（§1.3）。
**但嵌套里确实有 `rc`**，读的时候别混：`ops` 的 `steps[].rc`（子步骤退出码，`脊髓统.py:6010`）、
`drag_retry.rc`（重试那次的退出码，`脊髓统.py:5252`）、`macro` 透传的子回执里的 `rc`（`宏.py:1037`）。

**不在冻结 schema 里的实践字段**：`rect`、`center`、`at`、`box`、`hits`、`rows`、`checks` 等
是各动词自己加的。README 示例回执里的 `rect`/`center` 属这一类——**实践字段，不是契约必填**，
不要写成"回执一定有坐标"。字段表之外的新字段默认放行（allow），不报 schema_error。

**按需出现的公共键（实测汇总，不是每个动词都有）**：`evidence_dir_rel`（证据目录的相对路径，常与 `evidence_dir` 同时出现）、
`layer_ms`（分层耗时）、`degrade_why` / `degraded`（降级自述）、`raw`（底层原文 / 异常原文）、`proc_wall_ms`、
`next_cmd`（下一步命令）、`hint`（写法提示）、`need_user`（要不要人接手）、`self_proc` / `pid`、
`guard_step` / `guard_step_detail` / `screen_rect` / `gate_target`（守卫链的自述：卡在哪一步、虚拟屏边界、目标属谁）、
`window_title` / `window_pattern`、`via`（走了哪条实现）、`验收`（验收关的结构化结论）、`spine_version` / `mode` / `disabled`（`status` 专属；后两个要元素库读得到才有）、
`service_error`（`status` 探 8811 失败时才有）、`spine_latest` / `spine_latest_date` / `spine_latest_error`（`status` 读发布记录时才有）。
这些**条件出现**：看到就当事实用，没看到别当"缺席"写成断言。

**折叠**：回执正文超 1500B 会被折叠并落盘，只留摘要 + `evidence_path`；加 `--full` 取全量。
所以"字段没看到"先怀疑折叠，不是没写。

### 1.2 state 七态

`RECEIPT_STATES`（`脊髓统.py:6099`）：

| state | 意思 | 典型退出码 |
|---|---|---|
| `ok` | 有证据的成事（`ok:true`，或老动词退出码 0） | 0 |
| `no_effect` | 动作/读取做了，但没拿到证据（没找到、没变化、读不出、未捕获异常也归这里） | 1（观测类可为 0） |
| `refused` | 参数不合法、守卫拦下、闸拒绝——**没动手** | 2 |
| `repeat_blocked` | 同一坐标在抑制期内重复点，被 `_repeat_guard` 挡下，没动手 | 2 |
| `sent_unverified` | 键/字**发出去了**，但没读到确认（不等于没生效） | 0 |
| `partial` | 批量/多步只完成了一部分（如 menu 的路径走了几级就断） | 0 或 1 |
| `send_failed` | 发送本身失败 | 2 |

两个容易错的点：

1. `send_failed` 虽然在白名单里，实现把它写在 **`effect_state`** 上，顶层仍是
   `state:"no_effect", reason:"send_failed"`（`cmd_menu` 9518-9556）。按顶层 state 判会读成"没效果"。
2. `_receipt_state`（6204-6216）归一老回执：有 `ok` 键 → `ok if ok is True else no_effect`；
   没有 `ok` 键（如 `status`）→ `ok if rc==0 else no_effect`——这里的 `rc` 是**函数第二个参数**
   （进程退出码），不是回执里的字段。**别把"没有 ok 字段"当成失败。**

### 1.3 退出码表（进程退出码，不是回执字段）

`rc` 这个名字在代码里到处是，但它指的是 `python -m spine …` 子进程的退出码
（`脊髓统.py:5896`/`:6617` 的 `return 124` 这类），**回执 JSON 里没有 `rc` 键**（§1.1）。
下表第一列就是退出码：

| 退出码 | 含义 | 来源 |
|---|---|---|
| 0 | 成事 / 只读达成（即使 `ok:false`，如 `see` 找不到窗口） | 常态 |
| 1 | 执行层红：找不到目标、文本读不出、未捕获异常 | 广泛 |
| 2 | 参数/闸拒绝，未动手 | `refused`、`repeat_blocked`、`bad_point` |
| 3 | 中止开关存在（STOP） | 467/903/7000 |
| 6 | 锁被占：`lock_blocked：另一个进程正在驱动（脊髓锁 15s）` | 5109/5211/5328/5465 |
| 7 | 目标被别的 owner 占着：`code:"owner_busy"` | 5782/7014 |
| 9 | 发给前台了但没验过 | 1616/9936 |
| 124 | ops 单步超时：`timed_out:true` | 5896/6617 |

---

## 2. 参数总表

40 个动词共用一套命令行解析（`arg()`/`has()` 直接扫 `sys.argv`，位置无关）。

| 参数 | 类型 | 作用 | 谁读 |
|---|---|---|---|
| `--window <片段>` | string | 目标窗口标题片段。`rclick`/`dbl` **必填**：不给就 rc 2 `need_window`（`_require_window` 2628 只读 `--window`，`--fg` 代替不了它；要当前前台写 `--window @fg`）；`click` 不必填，省略时按**落点所在窗口**判定（`guard_common` 3058） | 几乎所有动词、`_require_window` |
| `--fg` | flag | 显式声明"就发给当前前台"（`key` 缺窗口时的放行开关） | 只有 `key` 读它（脊髓统.py:1882）；`type`/`act` 按名解析时不读 |
| `--x N` / `--y N` | int | 虚拟屏绝对像素坐标 | `click/rclick/dbl/hover/drag/scroll/menu` |
| `--rel FX FY` | float 0..1 | 窗口客户区比例坐标；与 `--x/--y` 互斥（`_motor_xy`） | 点类动词 |
| `--dry` / `--full` | flag | 只演算不动手（点类仍做守卫与落点判定）/ 回执不折叠给全量 | 多数动词、`_fold_receipt` |
| `--timeout-ms N` / `--deadline-ms N` | int | 本次时间预算（find 默认 4000；`--budget-ms` 是回执包装层预算） | `_main_impl`、`find`、`_receipt_wrap` |
| `--timeout-find N` | int | 找控件的单独超时 | `find` |
| `--allow-covering` / `--allow-now` | flag | 允许点被盖住的点 / 跳过让位闸（她正在动键鼠时强行执行） | `click/rclick/dbl/hover/scroll/type`、`guard_common` |
| `--allow-repeat` / `--repeat-window S` / `--repeat-cap N` | flag/float/int | 放行同点重复 / 抑制期秒数（默认 6.0）/ 60s 内同点上限（默认 3） | `_repeat_guard`（`click`/`dbl`） |
| `--allow-write` | flag | 允许写宏库/录制文件 | `macro`、`learn` |
| `--no-snap` | flag | 不落失败快照 | `fail_snap`、`_evidence_write` |
| `--try N` / `--no-try` / `--settle N` | int/flag/int | 重试次数 / 关掉重试 / 动作后等界面稳定的毫秒 | `act`、`settext`、`dbl` |
| `--min-score F` / `--no-change-frames N` | float/int | 模板与视觉命中阈值 / 判定"无变化"要连续多少帧 | `find`、`dbl` |
| `--expect <终态>` | string | 声明期望终态（如 `none`），供判据比对 | `click/act/type/dbl` |
| `--expect-no-effect` | flag | 声明"这一步本来就该没变化" | `click`（8363） |
| `--expect-instance` / `--expect-build` / `--expect-nonce` | string | 目标身份断言 | `click/dbl/type`、`menu` |
| `--owner <名>` / `--ps-motor` / `--trace-parent <id>` | string/flag/string | owner 名（防两进程抢同一窗口）/ 走 PowerShell 动作层 / 挂到父 trace | `_owner_name`、`_run_motor_raw`、`trace_begin` |
| `--interface <名>` | string | 规则集按界面选（钉钉/B站/抖音/Edge） | `check_rules`、`main` |
| `--no-model` | flag | 见（see）调用时不加载视觉模型 | `see` |

**没有 `--json`**：输出默认就是 JSON，不存在 `--json` 开关。任何文档写 `--json` 都是以讹传讹。

---

## 3. 动词索引

| 动词 | 一句话 | 分组 |
|---|---|---|
| `status` | 一屏现状：服务/闸/元素数/模型/接口 | 运维 |
| `see` | 看一个窗口（或输入的窗口区域），返回截图路径与类型 | 看 |
| `windows` | 列当前所有窗口 | 看 |
| `find` | 按名字/类名/模板/OCR 找控件，给候选与坐标 | 看 |
| `elements` | 列窗口的控件树（UIA/Win32） | 看 |
| `icons` | 图标检测，按行聚类给候选 | 看 |
| `text` | 读窗口文字（视觉面） | 看 |
| `region` | 抓一块屏幕区域，可选存图/比对 | 看 |
| `popups` | 列可见弹窗与屏幕外窗口 | 看 |
| `verify` | 核对某段文字是否真的出现在窗口里 | 看 |
| `sheet` | 筛图：按名字/文字在候选图里挑 | 看 |
| `click` | 左键单击一个点 | 动 |
| `rclick` | 右键单击 | 动 |
| `dbl` | 双击 | 动 |
| `hover` | 移到点上不点 | 动 |
| `drag` | 从 A 拖到 B | 动 |
| `type` | 往焦点里打字 | 动 |
| `key` | 发按键/组合键 | 动 |
| `scroll` | 在点上滚轮 | 动 |
| `settext` | 直接设值（不走键盘） | 动 |
| `msg` | 给指定 hwnd 发窗口消息（点按钮不抢焦点） | 动 |
| `menu` | 走菜单路径（点开→助记键→加速键） | 动 |
| `focus` | 把窗口切到前台 | 动 |
| `act` | 按名字做"一步到位"的动作（找+点/设值） | 动 |
| `plan` | 计划：list/show/save/run/step | 串 |
| `ops` | 批量跑一串动词（JSON 数组） | 串 |
| `macro` | 宏：录制回放/学习入宏库 | 串 |
| `arc` | 学习弧：从轨迹里抽步骤 | 串 |
| `go` | 导航：按页面名/语义找入口并过去 | 串 |
| `record` | 录制开关：start/stop/status/clear | 串 |
| `learn` | 学习弧的底层入口（start/step/finish） | 串 |
| `wait` | 等界面稳定 N 秒 | 时序 |
| `observe` | 观察 N 秒内的变化 | 时序 |
| `preflight` | 开跑前体检：8 项检查 + blocking/warnings | 运维 |
| `vitals` | 服务/面板/闸/锁的实时数值 | 运维 |
| `models` | 视觉模型在位情况，可 `--set` 改开关 | 运维 |
| `lessons` | 教训库统计与落盘位置 | 运维 |
| `gate` | 让位闸现状（她是否在动键鼠） | 运维 |
| `ledger` | 往账本记一笔（谁、动了哪个窗、为什么绕） | 运维 |
| `selfcheck` | 自检：一串固定动作跑一遍，给失败步 | 运维 |

---

## 4. 看

### `status`

**用途**：一屏现状——服务、闸、元素数、模型、已知接口。开跑前第一件事。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| （无） | — | — | — | 不读任何 `--` 参数（代码分支 `status()` 968-1013） |

**回执**：`ok` `gate` `service` `elements` `spine_version` `models{omni_icon,ui_detect}` `interfaces[]` `fastread{…}`
+ `†mode` `†disabled`（未实测：这两个只在元素库读得到时出现——本机 `elements:0` 的 home 里两键都没有；临时放一份两项元素库实测得到 `"mode":"fast"`、`"disabled":1`）
+ 通用 `state/contract/verb`，**含通用字段 `ms`**（实测 7.0–7.1 秒：`上手.md` §6 的回执是 `"ms": 7051`，
本轮复测 7097 / 7115。status 会挨个探测接口，所以这个数偏大；它记的是「整个动词跑完用了几毫秒」，
不是某个动作的耗时——详见 §1.1 的 `ms` 行）。

**失败形态**：它是观测器，不制造失败——服务掉线时 `service:false`、`gate:false`，rc 仍 0；
软失败在字段里，不在 rc 里。这是"看 state 而别看 rc"的典型。

**示例**
```powershell
python -m spine status
```

### `see`

**用途**：看一个窗口，返回截图路径与"这是什么东西"的判断（输入框/网页/自绘区）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 无 | 标题片段；**不给就取前台** |
| `--kind` | 否 | string | `auto` | 期望类型（`input_box` 等），给错会走 `check_rules` 拒因 |
| `--tpl` | 否 | string | 无 | 模板名；与 `--kind` 一起用于校验 |
| `--click` | 否 | flag | 关 | 看完顺手点输入框 |
| `--dry` | 否 | flag | 关 | 只演算 |
| `--full` | 否 | flag | 关 | 回执不折叠 |
| `--no-model` | 否 | flag | 关 | 不加载视觉模型（快、但少了模型判断） |

**回执**：`img` `kind` `tpl` `candidates[]` `channel`（`win32-printwindow`/CDP）`cdp_note` `used[]` `ms`
+ 通用 `ok/state/why/reason/next`。

**失败形态**（实跑，rc **0**）：窗口不存在时
```json
{"img":null,"kind":"input_box","ok":false,"state":"refused","reason":"failed","used":["window_not_found"],"channel":"win32-printwindow","why":"找不到窗口「NO_SUCH_WINDOW_ZZZ」：名字写错或窗口已关（不会退到前台窗口）","next":"先 status/see 看当前窗口，再给精确标题"}
```
触发：`--window` 打错名。**注意 rc=0**：`see` 把"看不成"当正常结果，判成败只认 `ok/state`。

**示例**
```powershell
python -m spine see --window "记事本"
```

### `windows`

**用途**：列当前所有顶层窗口（标题、pid、句柄、层级），给点类动词挑目标。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| （无） | — | — | — | 不读 `--` 参数；内部走 `目标.py`（dispatch 7031） |

**回执**：`count`（窗口数）、`source`、`win…`（窗口数组）+ 通用字段。

**失败形态**：没有失败分支——没窗口就 `count:0`，rc 0。真拿不到会走 `_wrap` 的
`reason:"failed"`（未捕获异常），属环境问题不属动词问题。

**示例**
```powershell
python -m spine windows
```

### `find`

**用途**：按名字/类名/模板/OCR 在窗口里找控件，返回候选、坐标、命中强度。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--name` | 是 | string | — | 要找的字/名；`--cls` 或 `--tpl` 可替代 |
| `--window` | 是 | string | — | 标题片段 |
| `--by` | 否 | enum | `auto` | `auto/uia/web/vision/tpl/template/text/ocr`，白名单外的值直接拒 |
| `--cls` | 否 | string | 无 | 按窗口类名找 |
| `--tpl` | 否 | string | 无 | 按模板图找 |
| `--type` | 否 | string | 无 | 控件类型过滤 |
| `--nth` | 否 | int | 0 | 取第 N 个候选 |
| `--pick` | 否 | string | 不给=不挑 | **取值旗标**，不是开关：`--pick auto` 只对「同名多个、又没给 `--nth`」生效，按评分挑一个并给 `auto_picked`；`--pick <序号>` 会被当取值收下，但选择逻辑只比较 `auto`，序号不改变结果（取第 N 个用 `--nth N`） |
| `--min-score` | 否 | float | 库内默认 | 视觉/模板阈值 |
| `--deadline-ms` | 否 | int | 4000 | 总预算；超了会 `skipped` 掉后面的层 |
| `--timeout-find` | 否 | int | 库内 | 单层超时 |
| `--no-write` | 否 | flag | 关 | 命中后不回填 `学习到的元素.json`（只读查询） |
| `--fuzzy` | 否 | flag | 关 | 名字模糊匹配（名字不完全一致时用） |
| `--uia-timeout` | 否 | int | 库内 | UIA 层超时 |
| `--text-timeout` | 否 | int | 库内 | 文本层超时 |
| `--no-snap` | 否 | flag | 关 | 不落失败快照/证据截图 |
| `--full` | 否 | flag | 关 | 回执不折叠，给全量字段 |
| `--careful` | 否 | flag | 关 | 慢速精细模式（默认就是 `fast`） |
| `--fast` | 否 | flag | 关 | 快速模式（默认值；显式写与不写等价） |
| `--dry` | 否 | flag | 关 | 只找不点 |

`--pick` 的取值（代码依据：`_web_pick` 目标.py:2077/2102、`目标.py` `_parse` 4423、find 白名单 脊髓统.py:7366 与转发 7518/7551）：

| 名称 | 取值 | 默认 | 说明 |
|---|---|---|---|
| `--pick` | `auto` | 不给 | 只在**网页层同名歧义**（`len(pool)>1` 且没给 `--nth`）时生效：按评分挑一个，回执带 `auto_picked{index,why,rule:"pick_auto"}`；UIA（py-walk）层不读它——实跑同名 3 个仍给 `pick.auto:false`、`why:"同名 3 个（py-walk），不猜"` |
| `--pick` | `<序号>` | 不给 | 解析层当取值收下（不报参数错），但选择逻辑只比较 `auto`，序号不改变结果：实跑 `--pick 1` 与不给同形（rc 9，回执带候选 3 个）。取第 N 个写 `--nth N` |

**回执**（2026-12-06 实测，三种命中形态各跑一次；不再整条标 †）：
通用 `ok`/`state`/`layer`/`tier`/`source`/`window`/`name`/`ms`/`why`/`next` + `验收{pass,级别,拒因,checks_n,…}`。
失败路径另有 `reason`/`scan_err`/`elapsed_ms`/`deadline_ms`/`wall_ms`/`proc_wall_ms`/`over_deadline`/`over_deadline_ratio`
（`elapsed_ms`/`deadline_ms` 是 find 系真在用的预算对账）。
坐标类字段随层不同，**不要写成"回执一定有坐标"**：

| 字段 | 谁给 | 实测形态 |
|---|---|---|
| `rect` | UIA / 元素库 / Win32 命中 | `[左,上,右,下]`，实测 `[38,38,1488,776]`；**`--by web` 命中没有 rect** |
| `center` | 同上 + OCR | `[x,y]`；元素库命中可能为 `null`（实测 `--by uia --name 关闭` → `center:null`，坐标看 `rect`） |
| `box` | OCR 层 | 命中框，与 `at` 一起给（`脊髓统.py:1518`） |
| `at` | OCR / 视觉层 | `[x,y]` 落点（`box` 中心） |
| `†score` | OCR / 视觉 / 模板 | 命中分数（本机只 OCR 有分） |
| `candidates` | 三态，见下 | — |
| `n_hits` | `find --by ocr` 命中 | int：同一名字认到几处（`_ocr_resolve`，`脊髓统.py:1519`） |
| `†hits[]` | 多层扫描 | 每层命中清单（未实测：视觉/模板层要 numpy，本机离线无 numpy） |
| `skipped[]` | 预算耗尽时 | 被跳过的层（失败形态 1 实测到） |

`candidates` 的三种状态（都实测到，别只认一种）：

1. **整数 = 候选个数**：UIA/网页层命中时是计数——`--by uia --name 关闭` → `candidates:1`；没有候选写 `0`（`目标.py:3859`）。
2. **`[[文本,[x,y]], …]` = OCR 候选坐标对**：auto 落到 OCR 层时给——`--name 会话` → `candidates:[["D 新 会 话",[236,229]]]`（`目标.py:3640`）。
3. **`[{text,at,score}, …]` 或缺席**：`find --by ocr` 直接走 `_ocr_resolve`（`脊髓统.py:1481`，调用点 `脊髓统.py:7389`）——只认到 1 处时**没有 `candidates`**，改给 `n_hits:1` / `text` / `ocr{…}`；认到多处才补 `candidates`（最多 8 个，元素是 `{text,at,score}`，`脊髓统.py:1521-1523`）。所以"没有 candidates"不等于"没命中"。

**失败形态 0**（实跑，rc 1）：窗口没定位到。窗口名不存在时**回执里没有 `name`/`tier`**（那两字段属于 `click`），
原因写在 `scan_err` 里，`reason` 是 `target_missing`：
```json
{"ok":false,"state":"no_effect","reason":"target_missing","ms":256,"elapsed_ms":253,"deadline_ms":4000,
 "scan_err":"找不到窗口：没有标题包含「NoSuchWindow_xyz」的可见窗口；当前可见：…",
 "next":"名字换成界面里真实的字（含标点/空格都可能不同）…",
 "验收":{"pass":false,"级别":"红","拒因":"回执已红（执行器已红，关卡未比对）"},
 "evidence_dir":"…\\训练\\ui-detect\\失败证据\\20261206-213843-396-find","evidence_path":"…\\回执折叠\\…-find-receipt.json"}
```
命令：`python -m spine find --window "NoSuchWindow_xyz" --name "保存"`（本机 PowerShell 里实测 2026-12-06 21:38）。
**失败形态 1**（实跑，rc 1）：名字在、窗口在，但名字对不上
```json
{"ok":false,"layer":"template","reason":"target_missing","state":"no_effect","skipped":["template","scan"],"why":"预算用完（剩 2297ms），跳过模板层","elapsed_ms":1703,"deadline_ms":4000,"over_deadline":false,"next":"名字换成界面里真实的字（含标点/空格都可能不同）；网页用 --by web --selector，自绘区用 --by ocr，控件树用 --by uia 或 elements 看候选"}
```
触发：`--name` 与界面文案不一致 + 预算耗尽。**注意它把"跳过"写在 `skipped`**，
不读这个字段会误以为"找过了没有"。

**失败形态 2**（实跑，rc 2）：`--by` 不在白名单
```json
{"ok":false,"why":"不认识的 --by=bogus","next":"auto|uia|web|vision|tpl|template|text|ocr"}
```

**示例**
```powershell
python -m spine find --window "记事本" --name 保存 --by auto --dry
```

### `elements`

**用途**：列窗口控件树（UIA/Win32），拿句柄、类名、层级——`find` 找不到时用它看真名。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 是 | string | — | 标题片段 |
| `--depth` | 否 | int | `10` | 树深度（`脊髓统.py:7120` `arg("--depth","10")`） |
| `--timeout-ms` | 否 | int | 库内 | 超时预算 |

**回执**：元素数组（`name/handle/cls/rect/depth`）+ `layer:"verb"` 或 `"vision"` + 通用字段。

**失败形态**（实跑，rc 1）：
```json
{"ok":false,"why":"没找到窗口：NO_SUCH_WINDOW_ZZZ","state":"no_effect","verb":"elements"}
```

**示例**
```powershell
python -m spine elements --window "记事本" --depth 3
```

### `icons`

**用途**：图标检测，按 `center_abs.y` 聚类成行（±20px），给行号方便挑。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 前台 | 标题片段 |
| `--tag` | 否 | string | `_icons` | 打标签，进录制/教训用（`脊髓统.py:7715` `arg("--tag","_icons")`） |
| `--want` | 否 | string | `20` | 想要多少个候选（`脊髓统.py:7715` `arg("--want","20")`；字符串，转发给 `探针.py`） |

**回执**：`rows[]`、`rows_note`（"同一行按 center_abs y 聚类（±20px）；row 从 1 开始"）+ 通用字段。

**失败形态**（实跑，rc 1）：核心进程默认不加载视觉模型
```json
{"ok":false,"error":"worker 档：核心进程不加载 ultralytics（视觉模型在视觉 worker 里，SPINE_VISION_MODE=inproc 可回滚）","rows":[]}
```
触发：默认部署档就是 `worker`。要么用视觉 worker，要么 `SPINE_VISION_MODE=inproc` 回滚。

**示例**
```powershell
python -m spine icons --window "Edge"
```

### `text`

**用途**：读窗口文字（视觉面），给"界面上到底写了什么"；也支持按文字定位。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 前台 | 标题片段 |
| `--text` | 否 | string | 无 | 给了就按文字定位而不是全量读 |
| `--click` | 否 | flag | 关 | 定位到就点 |

**回执**：`state`（常 `no_effect`）、`verb`、`ms`、`evidence_dir_rel`，**可能没有 `ok` 字段**，
按进程退出码归一（`_receipt_state` 的第二个参数，`脊髓统.py:6204`）。

**失败形态**（实跑，rc 1）：无参数/读不出
```json
{"state":"no_effect","verb":"text","ms":70,"evidence_dir_rel":"…/失败证据/…","reason":"failed"}
```
触发：不给 `--window` 且前台读不出；或视觉栈缺依赖（本机只装 core、`numpy` 缺失即走这条，装 `.[vision]` 即解）。
没有 `ok` 键时**别按 `ok:false` 判**，看 `state` + 进程退出码。

**示例**
```powershell
python -m spine text --window "记事本"
```

### `region`

**用途**：抓一块屏幕区域（可存图/前后比对），给"这里到底变了没有"。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y --w --h` | 是 | int | — | 区域矩形（虚拟屏像素） |
| `--save` | 否 | string | 无 | 存图路径 |
| `--diff` | 否 | string | 无 | 基线图路径：给 `--save` 先存一张，之后用 `--diff 那张` 比变化比例（`脊髓统.py:3286` `arg("--diff","")`——**取值，不是开关**） |
| `--tol` | 否 | int | `12` | 像素差容差：单像素任一通道差值 > 它才算「这个像素变了」（`脊髓统.py:3301` `int(arg("--tol","12"))`） |
| `--min` | 否 | float | `0.02` | 变化**比例**阈值 0–1：变化像素占比 ≥ 它才判 `ok`（`脊髓统.py:3302` `float(arg("--min","0.02"))`；`0.02` = 2%）。**不是「最小变化块像素」**——`--min 0.02` 是比例，把 `--min 20` 这种像素量级的数写进去必然一直判红，且不报参数错 |

**回执**（三支字段不同，均未实测：本机缺 numpy 只到 rc 1，没到截图/比像素）：`--save` → `†ok` `†saved` `†box` `†mean`（存图路径、区域矩形、三通道均值）；`--diff <基线>` → `†ok` `†ratio`（变化像素占比 0–1）`†mean` `†tol` `†min` `†box` `†why`；无参 → `†ok` `†box` `†mean` `†hint`

**失败形态**（实跑，rc 1）：视觉栈缺依赖
```json
{"ok":false,"why":"未捕获异常：No module named 'numpy'"}
```
触发：环境里没装 numpy（`手眼.py:19` 直接 import）。这是环境态，装 `pip install ".[vision]"`（`pyproject.toml:31`，含 numpy）即解；只装 core 时 `status` 的 `models` 两项也是 `false`。

**示例**
```powershell
python -m spine region --x 0 --y 0 --w 400 --h 200 --save .\temp\shot.png
```

### `popups`

**用途**：列可见弹窗 + 屏幕外窗口，点之前先知道有没有东西挡着。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| （无） | — | — | — | 不读 `--` 参数（`popups_cmd` 3253） |

**回执**：`count` `dialogs[]` `offscreen_count` `offscreen[]` + 通用字段。

**失败形态**：无失败分支；看不见就 `count:0`，rc 0。

**示例**
```powershell
python -m spine popups
```

### `verify`

**用途**：核对某段文字是否真的出现在窗口里——"我打了字"和"字真的在了"是两件事。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--text` | 是 | string | — | 期望出现的字 |
| `--window` | 是 | string | — | 标题片段 |
| `--by` | 否 | string | 自动多引擎 | `uia`/`cdp-*`/视觉，逐个试 |
| `--exact` | 否 | flag | 关 | 全等而不是包含 |
| `--allow-now` / `--replace` / `--selector` / `--expect` | 否 | — | — | 透传给上层定时/网页分支 |

**回执**：`engine`（谁给的结论）、`engines[]`（每个引擎的 `skip` 原因，如 `foreground_not_target`）
+ 通用字段。

**失败形态 1**（实跑，rc 2）：没给字
```json
{"ok":false,"reason":"empty_text","state":"refused","why":"verify 没有要核对的字（--text 为空）"}
```
**失败形态 2**（实跑，rc 1）：窗口不在前台、引擎都跳过
```json
{"ok":false,"reason":"text_unreadable","engine":null,
 "engines":[{"engine":"uia","skip":"foreground_not_target","foreground":"另一个窗口"}]}
```
触发：目标窗口不是前台（`uia` 只读前台）。先 `focus` 再 `verify`，或用 CDP 引擎。

**示例**
```powershell
python -m spine verify --window "记事本" --text "hello"
```

### `sheet`

**用途**：筛图——在一堆候选截图里按名字/文字挑出想要的那张。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 无 | 限定窗口 |
| `--name` | 否 | string | 无 | 候选名；未实测：引擎只转发 `--window`（`脊髓统.py:7046`），这一项引擎不读 |
| `--text` | 否 | string | 无 | 图里的字；未实测：同上，引擎不转发（`筛图.py:16` 也只读 `--window`） |

**回执**：`†rows[]`/`†picked` + 通用字段。
（未实测：`筛图.py` 成功路径才有（要有可筛的图片目录）；探针 rc=1。）

**失败形态**（实跑，rc 1）：训练目录不存在
```json
{"ok":false,"why":"未捕获异常：[Errno 2] No such file or directory: '…训练\\ui-detect\\…'"}
```
触发：还没跑过自检/学习，训练目录没生成。

**示例**
```powershell
python -m spine sheet --window "Edge" --text 登录
```

---

## 5. 动

点类动词的统一规矩（`guard_common` 3058、`_motor_xy` 729）：

- 坐标二选一：`--x N --y N`（虚拟屏 px）或 `--rel FX FY`（客户区比例 0..1），**互斥**；
- `--window` 分两档：`rclick`/`dbl` **必填**，不给就是 rc 2 `need_window`（`_require_window` 2628，`--fg` 顶不上，要前台写 `--window @fg`）；`click` 可省，省略时按**落点所在窗口**判定（不是前台）；
- 落点越界 → `bad_point`；落点不在 `--window` 那个窗口上 → `guard_step:"point_on_window"`
  （`why:"坐标不在窗口 'X' 上（落点窗口='Y'），已拒绝、未移动鼠标"`，实跑）；
- 窗口比你权限高 → `elevated_target`；被别的 owner 占 → rc 7；
- 给 `--dry` 时仍然做守卫和落点解析（所以 dry 也能造出真实拒绝）。

### `click`

**用途**：左键单击一个点（可先按名字定位控件再点）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y` \| `--rel FX FY` | 是* | int/float | — | 坐标；*与 `--name` 二选一 |
| `--name` | 否 | string | 无 | 按名字定位后点（内部走 find） |
| `--selector` | 否 | string | 无 | 网页元素选择器（配 `--by web`） |
| `--by` | 否 | string | `auto` | 定位方式 |
| `--window` | 否 | string | 落点窗口 | 标题片段；`click` 是点类里唯一不强制它的动词（8293 → `guard_common` 3058），要限定目标就显式给 |
| `--nth` | 否 | int | 0 | 第 N 个候选 |
| `--fuzzy` / `--force` / `--guard-same` | 否 | flag | 关 | 模糊匹配/强行/同点守卫 |
| `--allow-covering` | 否 | flag | 关 | 允许点被盖住的点 |
| `--allow-now` | 否 | flag | 关 | 跳过让位闸 |
| `--allow-repeat` | 否 | flag | 关 | 放行同点重复点 |
| `--expect` / `--expect-no-effect` | 否 | string/flag | — | 声明期望终态 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`†at`、`target{elevated,integrity}`（**`target.pid` 需复核**：文档旧写法把它当必有，实测/代码里失败与折叠路径未必带）、`†gate_target`、`†step`（守卫卡在哪一步）、
`evidence_path`（折叠时）、`†effect`（取值按实测是 `screen`/`screen_elsewhere`/`state`/`ident`/`focus`/`none`——**旧文档写的 `pixel` 不存在**）+ 通用字段。
（未实测：真点击才回这些键；探针被让位闸/提权闸挡在 rc=2（只回 `guard_step`/`screen_rect`），没有走到动作层。）

**失败形态 1**（实跑，rc 2）：坐标越界
```json
{"ok":false,"reason":"bad_point","state":"refused","screen_rect":[0,0,2560,1440],"error":"坐标越界：(99999,99999) 不在虚拟屏 0..2560 / 0..1440 内，已拒绝，未移动鼠标"}
```
**失败形态 2**（实跑，rc 2，`--dry` 也会发生）：落点属于更高权限的窗口
```json
{"ok":false,"state":"refused","reason":"elevated_target","step":"gate","need_user":true,"gate_target":"hwnd:5245694","target":{"pid":28836,"error":"打开进程被拒 (WinError 5)","opened":false},"self_proc":{"pid":6528,"level":"Low","integrity":4096},"why":"…UIPI 会挡 SendInput/PostMessage，坐标对也点不动——需要她本人点，或用管理员身份跑脊髓；已拒绝、未动鼠标","full_hint":"回执超 1500B 已折叠，全量加 --full"}
```
（`error` 原文写的是系统 API 名，这里按文档口径改述成中文；判据看 `reason:"elevated_target"` + `need_user:true`，别去匹配那句错误原文。）
**失败形态 3**（代码分支，未实跑）：抑制期内重复点 → `state:"repeat_blocked"`，
`why:"同一个点 6.0s 内已点过（最近一次 0.3s 前）：同一处不重复点"`，`next:"换落点；确实要点第二次加 --allow-repeat"`（5132-5165）。

`click` 不给 `--window` **不会**报 `need_window`（不像 `rclick`/`dbl`）：它按落点所在窗口判定，
落到提权窗口时给的是上面形态 2 的 `elevated_target`（实跑：`click --x 10 --y 10 --dry` → rc 2，
`gate_target:"hwnd:5245694"`）。

**示例**
```powershell
python -m spine click --x 640 --y 420 --window "记事本" --dry
```

### `rclick`

**用途**：右键单击一个点。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y` \| `--rel` | 是 | — | — | 坐标 |
| `--window` | **是** | string | — | 不给就 `need_window`（`_require_window` 2628 只读 `--window`；要当前前台写 `--window @fg`，`--fg` 顶不上） |
| `--allow-covering` `--dry` | 否 | flag | 关 | 同上 |

**回执**：`†at`、`window` + 通用字段。
（未实测：真点击才回；探针被守卫挡在 rc=2，没走到动作层。）

**失败形态**（实跑，rc 2）：不给窗口
```json
{"ok":false,"reason":"need_window","step":"guard","need_user":true,"gate_target":"none",
 "why":"rclick 需要 --window <标题片段>（当前前台可写 @fg）：没有目标窗口就…"}
```

**示例**
```powershell
python -m spine rclick --x 400 --y 300 --window "记事本" --dry
```

### `dbl`

**用途**：双击。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y` \| `--rel` | 是 | — | — | 坐标 |
| `--window` | **是** | string | — | 不给就 rc 2 `need_window`（`_require_window` 2628；要当前前台写 `--window @fg`） |
| `--allow-covering` `--dry` | 否 | flag | 关 | — |
| `--allow-repeat` `--repeat-window` `--repeat-cap` | 否 | — | 6.0/3 | 同点守卫 |

**回执**：`†at`、`†effect` + 通用字段。
（未实测：真双击才回；探针被守卫挡在 rc=2，没走到动作层。）

**失败形态 1**（实跑，rc 2）：不给窗口
```json
{"ok":false,"reason":"need_window","step":"guard","need_user":true,"gate_target":"none",
 "why":"dbl 需要 --window <标题片段>（当前前台可写 @fg）：没有目标窗口就无法判落点归属与弹窗覆盖，已拒绝、未移动鼠标",
 "hint":"spine dbl --window @fg --x .. --y .."}
```
（`dbl --x 200 --y 400 --dry` 实跑结果；`rclick` 同形。）

**失败形态 2**（代码分支，未实跑）：同点重复被 `_repeat_guard` 拦（5188）
→ `state:"repeat_blocked"`，`why:"这个点在 60s 内点了 3 次（上限 3）"`。

**示例**
```powershell
python -m spine dbl --x 300 --y 200 --window "记事本" --dry
```

### `hover`

**用途**：把指针移到点上，不点。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y` \| `--rel` | 是 | — | — | 坐标 |
| `--window` | 否 | string | 落点窗口 | 回执里给 `window_title` |
| `--allow-covering` | 否 | flag | 关 | 允许被盖住 |
| `--dry` | 否 | flag | 关 | 只演算，返回 `would_hover` |

**回执**：`†at`、`†would_hover`、`†window_title`、`†control_at`（该点控件链）+ 通用字段。
（未实测：真悬停（非 dry、过了守卫）才回；探针被守卫挡在 rc=2。）

**失败形态**（实跑，rc 2）：坐标非法/缺失
```json
{"ok":false,"reason":"bad_point","error":"缺坐标或坐标非法：--x=''",
 "hint":"给法：① --x 180 --y 90 [--rel]（像素） ② --rel 0.5 0.5（窗口客户区比例，0..1）"}
```

**示例**
```powershell
python -m spine hover --x 100 --y 100 --dry
```

### `drag`

**用途**：从 A 拖到 B（带松手重试闸）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--x --y --x2 --y2` | 是 | int | — | 起点/终点（虚拟屏 px） |
| `--window` | 是 | string | — | 不给就 `need_window` |
| `--retry` | 否 | flag | 库内 | 松手没效果时重试一次（`_drag_retry_gate` 5233） |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`†from`/`†to`、`†delta`、`†effect` + 通用字段。
（未实测：真拖拽才回；探针被守卫挡在 rc=2。）

**失败形态**（实跑，rc 2）：缺坐标
```json
{"ok":false,"error":"drag 缺坐标：--x=''","state":"no_effect"}
```
（有坐标无窗口则转 `need_window`，同 rclick。）

**示例**
```powershell
python -m spine drag --x 200 --y 200 --x2 600 --y2 200 --window "记事本" --dry
```

### `type`

**用途**：往当前焦点打字（可先按名字聚焦控件）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--text` | 是 | string | — | 要打的字；空则 `empty_text` |
| `--window` | 是 | string | — | 标题片段；`--by web` 更需要它 |
| `--by` | 否 | string | 自动 | `web`/`uia`/默认 |
| `--selector` | 否 | string | 无 | 网页元素 |
| `--allow-now` | 否 | flag | 关 | 跳过让位闸 |
| `--replace` | 否 | flag | 关 | 先全选再打 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`chars`（发了几个字）、`positional[]`、`†effect`、`†verified`（回读比对结果）+ 通用字段。
（未实测：真打字（非 dry）才回 `verified`；探针走的是 `--dry`，只回 `would_type`。）

**失败形态 1**（实跑，rc 2）：空文本
```json
{"ok":false,"reason":"empty_text","chars":0,"why":"type 没有要打的字（--text 为空）"}
```
**失败形态 2**（实跑，rc 2）：`--by web` 没给窗口
```json
{"ok":false,"reason":"no_window","why":"type --by web 需要 --window（哪个网页）","state":"no_effect"}
```
**失败形态 3**（代码分支，未实跑）：字发出去了但回读不到 → `state:"sent_unverified"`（`_type_state_verdict` 4683）。

**示例**
```powershell
python -m spine type --window "记事本" --text "hello" --dry
```

### `key`

**用途**：发按键/组合键（`ENTER`、`^s`、`ctrl+shift+esc`）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--keys` | 是 | string | — | 键序列；空则 `empty_keys`（rc 2）。**普通窗口只有 `--keys` 一个入口** |
| `--key` | 否 | string | 无 | **不是 `--keys` 的别名**：只在 `--by web` 分支被读（`脊髓统.py:9202-9213`）；普通窗口传 `--key` 会被当成没给键，rc 2 `empty_keys` |
| `--window` \| `--fg` | 是* | string/flag | — | *必须给其一；`--fg` 显式认"当前前台" |
| `--name` | 否 | string | 无 | **是 `--window` 的别名**，不是控件名：`_kw = arg("--window","") or arg("--name","")`（`脊髓统.py:1881`）——填目标窗口片段，给了它就不必再给 `--window` |
| `--ensure-edit` | 否 | flag | 关 | 发键前先找地址栏、把焦点落到它的编辑框（必要时点一下），**键照样发**（`脊髓统.py:1928-1944`）；只有 `^L` 且焦点已在地址栏编辑框时才提前返回、不发键。焦点最终是否落在可输入控件是**发键后的判据**（文本类键不在编辑框 → `ok:false`，`:1993-2001`），不是这个开关的保证 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**（`--dry` 实测 + 成功分支代码）：`dry` 分支回 `keys`/`would_send`（`would_focus` 只在 `--dry` 且目标不是当前前台时出现）；
成功发键回 `sent`（原样回显键串）/`†method`/`†focus_before`/`†focus_after`/`†focus_kept`/`†focus_editable`/`†text_key`，
焦点被菜单接走时多一个 `†menu_opened`；带 `focus`/`window` 与 `†note`。
**没有 `effect`，也没有顶层 `keys[]`**（`keys` 只在 `--dry` 分支出现，且是字符串）。
（未实测：成功发键分支那一整组——探针走 `--dry` 与空键，没真发键；本机前台是提权窗口，发键必被守卫挡下。代码 `脊髓统.py:1993-2007`。）

**失败形态 1**（实跑，rc 2）：空键
```json
{"ok":false,"reason":"empty_keys","sent":"","why":"key 没有要发的键（--keys 为空）：一个键都没发，不算成功"}
```
**失败形态 1b**（实跑，rc 2）：普通窗口误把 `--key` 当成 `--keys` 用——键根本没被读到，回执跟"空键"一模一样
```json
{"ok":false,"reason":"empty_keys","sent":"","state":"refused","verb":"key","ms":73,
 "why":"key 没有要发的键（--keys 为空）：一个键都没发，不算成功",
 "hint":"写法：key --window <标题> --keys ENTER / ^s / ctrl+shift+s",
 "next":"补 --keys <键名>（如 {F5} 或 ^s）"}
```
命令：`python -m spine key --key "^s" --window "PowerShell 7 (x64)"`（2026-12-06 21:38 实测，rc=2）。
**失败形态 2**（实跑，rc 2）：不给窗口也不给 `--fg`
```json
{"ok":false,"reason":"missing_window",
 "why":"key 必须给 --window（键会发给前台，前台可能不是你想的那个窗口）",
 "next":"带上目标窗口标题；确实要发给当前前台就显式加 --fg"}
```
**失败形态 3**（实跑，rc 6）：别处正在驱动 → `{"ok":false,"why":"lock_blocked：另一个进程正在驱动（脊髓锁 15s）"}`（1969）。

**示例**
```powershell
python -m spine key --window "记事本" --keys "^s" --dry
```

### `scroll`

**用途**：在某个点上滚轮。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--dir` | **是** | enum | 无 | `up/down/left/right`；不再默认 `down` |
| `--amount` | 否 | int | 库内（约 3） | 格数 |
| `--x --y` \| `--rel` | 否 | — | 窗口中心 | 滚哪个点 |
| `--window` | 是 | string | — | 不给就 `need_window` |
| `--allow-covering` `--dry` | 否 | flag | 关 | — |

**回执**：`at`、`†dir`、`†amount`、`†effect` + 通用字段。**滚到顶/底不判 `no_effect`**（5478 注释：
"滚到顶/到底本来就不该有变化，判失败会误伤正常调用"）。
（未实测：需要 `--dir` 且过守卫；探针只到 `need_window` / 半坐标拒绝（rc=2），没真滚。）

**失败形态 1**（实跑，rc 2）：不给方向
```json
{"ok":false,"why":"scroll 缺 --dir：必须显式给 up/down/left/right（不再默认 down 静默滚屏）","state":"no_effect"}
```
**失败形态 2**（实跑，rc 2）：窗口在但算不出客户区中心 → `why:"没给 --x/--y，又算不出窗口「X」的客户区中心（最小化或被关掉？）：不知道滚在哪，已拒绝、未滚轮"`
**失败形态 3**（实跑，rc 2）：不给窗口 → `need_window`（同 rclick 文案）。

**示例**
```powershell
python -m spine scroll --dir down --amount 3 --window "记事本" --dry
```

### `settext`

**用途**：直接给控件设值（不走键盘，快，但有些控件不认）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 是 | string | — | 标题片段 |
| `--name` | 是 | string | — | 控件名 |
| `--text` | 是 | string | — | 设成什么 |
| `--by` | 否 | string | 自动 | 未实测：引擎不转发（`脊髓统.py:7052` 只传 window/name/text），`设值.py` 也不读 |
| `--depth` | 否 | int | 库内 | 未实测：同上，引擎不转发 |
| `--timeout-ms` | 否 | int | 库内 | 未实测：同上，引擎不转发 |
| `--click` | 否 | flag | 关 | 未实测：同上，引擎不转发（settext 走 UIA ValuePattern，本来就不点） |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`name`、`†handle`、`†before`/`†after`、`†effect` + 通用字段。
（未实测：需要真实且可写的控件；探针用的是不存在的窗口名，只回 `window_pattern`+信封。）

**失败形态 1**（实跑，rc 1 但 `state:"refused"`）：窗口没匹配上
```json
{"ok":false,"why":"找不到窗口（--window 按正则匹配）","window_pattern":"记事本","state":"refused"}
```
**失败形态 2**（实跑，rc 2）：缺参数 → `{"ok":false,"why":"settext 需要 --window 与 --name"}`

**示例**
```powershell
python -m spine settext --window "记事本" --name 编辑 --text "hello" --dry
```

### `msg`

**用途**：给指定 hwnd 发窗口消息（点按钮不抢焦点，适合后台窗口）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--hwnd` | 是 | int | — | 目标控件句柄（先用 `--window X --list` 找） |
| `--window` | 否 | string | 无 | 配合 `--list` 列按钮句柄 |
| `--list` | 否 | flag | 关 | 列可发消息的控件 |
| `--act` | 否 | string | 库内 | `click`/`setfocus` 等 |
| `--text` | 否 | string | 无 | 带文本的消息 |
| `--keys` | 否 | string | 无 | 带键 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`window`、`†hwnd`、`†children[{hwnd,class,title,rect}]`（`--list` 时）；
发消息时给 `†act`/`†sent`/`code`（消息返回码）+ 通用字段。
（未实测：要真窗口且没 `--dry`；探针是 dry + 不存在的窗口，只回信封。）

**失败形态**（实跑，rc 2）：不给句柄
```json
{"ok":false,"why":"msg 必须显式给 --hwnd <数字>（先用 msg --window X --list 找按钮句柄）"}
```
**失败形态 2**（实跑，rc 2）：窗口没匹配上就列不出子窗口 → `{"ok":false,"why":"给 --window 才列得出子窗口","state":"no_effect"}`
**失败形态 3**（实跑，rc 7）：目标被别的 owner 占 → `code:"owner_busy"`（5782）。

**示例**
```powershell
python -m spine msg --window "<标题片段>" --list
```

### `menu`

**用途**：沿菜单路径走：点开→助记键→加速键，可选回读确认。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--path` | 是 | string | — | 菜单路径，如 `文件(F)/另存为(A)` |
| `--window` | 是 | string | — | 标题片段 |
| `--gap` | 否 | int | 260 | 每级之间的等待毫秒 |
| `--accel` | 否 | string | 无 | 直接用加速键（跳过多级点击） |
| `--no-verify` | 否 | flag | 关 | 不做回读确认 |
| `--dry` | 否 | flag | 关 | 只把路径拆成键，一个键都不发 |

**回执**：`†path[]`、`†keys[]`、`†accel`、`†effect_state`、`†keys_confirmed`、`†keys_unverified`。
顶层 `state` 仍取 §1.2 的七态之一（走完一般是 `ok`）；**`confirmed` / `sent_unverified` / `partial` 是附加字段
`effect_state` 的取值**，不是第八个 state——判「菜单真开了没有」看 `effect_state` 和 `new_windows`（`脊髓统.py:9833`）。
（未实测：要真窗口且 `--path` 命中；探针 `--path` 不存在，只回 `missing_path`/`next_cmd`。）

**失败形态 1**（实跑，rc 0，`--dry`）：只拆键
```json
{"ok":true,"dry":true,"window":"NO_SUCH_WINDOW_ZZZ","path":["文件(F)"],"keys":["F"],
 "why":"--dry：只把路径拆成助记键/加速键，一个键都没发"}
```
**失败形态 2**（代码分支，未实跑）：走到一半菜单没了 → `state:"partial"`，`reached` 记走到第几级（9796-9823）。
**失败形态 3**（代码分支，未实跑）：发键抛异常 → `reason:"send_failed"`，但顶层 `state` 仍是
`no_effect`、只在 `effect_state` 写 `send_failed`（9518-9524）。

**示例**
```powershell
python -m spine menu --window "记事本" --path "文件(F)" --dry
```

### `focus`

**用途**：把目标窗口切到前台（`verify` 的 uia 引擎、`key` 都依赖前台）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 是 | string | — | 标题片段 |

**回执**：`window`、`†hwnd` + 通用字段。
（未实测：需要真窗口且她停手满 4 秒（让位闸）；探针的窗口名不存在（rc=1）。）

**失败形态**（实跑，rc 1）：
```json
{"ok":false,"why":"找不到窗口","window":"NO_SUCH_WINDOW_ZZZ","state":"refused"}
```
注意这是**少见**的"rc 1 但 state=refused"组合：窗口不存在属于"没动手"，不是"动了没效果"。

**示例**
```powershell
python -m spine focus --window "记事本"
```

### `act`

**用途**：按名字一步到位——找控件 + 点/设值，省掉 find→click 两步。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--name` | 是 | string | — | 要动的东西叫什么 |
| `--window` | 否 | string | 落点窗口 | 标题片段 |
| `--by` | 否 | string | `auto` | 定位方式 |
| `--try` / `--no-try` | 否 | int/flag | 库内 | 重试次数 / 关掉重试 |
| `--settle` | 否 | int | 库内 | 动作后等待毫秒 |
| `--expect` | 否 | string | 无 | 期望终态 |
| `--force` | 否 | flag | 关 | 强行（跳过同点守卫） |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`name`、`via`（`act`）、`hwnd`、`pid`、`step`（卡在哪一步）、`evidence`、`target{}` + 通用字段。

**失败形态 1**（实跑，rc 2）：缺 `--name`
```json
{"ok":false,"state":"refused","reason":"bad_args","why":"act 需要 --name（要点的东西叫什么）",
 "next":"spine act --name 新会话 --window '某窗口' --dry"}
```
**失败形态 2**（实跑，rc 2）：目标窗口权限更高
```json
{"ok":false,"need_user":true,"state":"refused","reason":"elevated_target","via":"act","step":"gate","target":{"elevated":null,"level":null,"error":"打开进程被拒 (WinError 5)","opened":false},"why":"…UIPI 会挡 SendInput/PostMessage…已拒绝、未动鼠标"}
```
（`error` 原文是系统 API 名，按文档口径改述成中文。）

**示例**
```powershell
python -m spine act --name 保存 --window "记事本" --dry
```

---

## 6. 串

### `plan`

**用途**：计划的增删查跑：`list / show / save / run / step`。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| 子命令（位置） | 是 | enum | — | `list/show/save/run/step` |
| `--name` | 否 | string | 无 | 计划名 |
| `--step` | 否 | int | 无 | 跑第几步 |
| `--file` | 否 | string | 库内 | 计划文件 |
| `--keep-going` | 否 | flag | 关 | 某步失败继续 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**（随子命令）：list 回 `count`/`plans[]`；show 回 `†plan`；save 回 `†saved`/`†steps`；
run/step 回 `†name`/`†steps`（计划总步数）/`†ran`（真跑了几步）/`†results[{step,verb,ok,ms,why,out}]`/`†dry`。
没有 `failed[]`：哪步失败看 `results[].ok`。（未实测：本机只跑过 `plan list`，其余子命令没跑；
`plan`/`steps[]`/`ran[]`/`failed[]` 是旧文档写法，`steps`/`ran` 在代码里是数字不是数组——`脊髓统.py:510-512`。）

**失败形态**（实跑，rc 2）：子命令不认识
```json
{"ok":false,"why":"未知 plan 子命令：--name（list/show/save/run/step）"}
```

**示例**
```powershell
python -m spine plan list
```

### `ops`

**用途**：一次跑一串动词（JSON 数组），每步独立进程、独立超时。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--ops '<json>'` \| `--ops-file <路径>` | 是 | string | — | 二选一；**没有位置参数写法** |

**回执**：`n`（总步）、`†ok_n`（成几步）、`†total_ms`、`†steps[{i,do,ok,state,rc,ms,result}]`；
顶层 `state` **从行推**（`ok` 当且仅当有行且无坏行），不看单步 `ok`。
（未实测：`--ops` 给非空数组才回（探针没给，被 rc=2 挡下，只回信封）。）

**失败形态 1**（实跑，rc 2）：没给 spec
```json
{"ok":false,"why":"缺 --ops <JSON> 或 --ops-file <路径>","state":"no_effect"}
```
**失败形态 2**（实跑，rc 2）：JSON 不合法 → `why:"ops 不是合法 JSON：Expecting property name enclosed in double quotes: line 1 column 3 (char 2)"`
（每步 JSON 里可带 `timeout_ms`，超了该步 rc=124。）**失败形态 3**（代码分支，未实跑）：
六步全行 ok 但整体 no_effect——6720 的注释记的就是这个坑："整体状态从「行」推，不从 ops 的 ok 推"。

**示例**
```powershell
python -m spine ops --ops '[{"verb":"status"}]'
```

### `macro`

**用途**：宏库：学过的东西存成模板，回放或查看。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--name` | 是 | string | — | 模板 id 或标题片段 |
| `--from` | 否 | string | 无 | 从哪条录制/弧生成 |
| `--title` | 否 | string | 无 | 新建时的标题 |
| `--id` | 否 | string | 无 | 显式 id |
| `--learn` | — | — | — | **不是旗标**：学习模式是位置子命令 `spine macro learn --name X`（`脊髓统.py:7791` 判 `sys.argv[2] == "learn"`）；写 `--learn` 引擎不读 |
| `--allow-write` | 否 | flag | 关 | 允许写宏库 |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：透传 `宏.py library run` 的回执（实测至少带 `id`——命中的模板 id）+ 通用字段；
失败时 `reason:"missing_name"` + 一句 hint（正文说明，不是独立字段）。`macro{id,title,steps}`/`written` 不是这两个分支的字段：
`written` 只出现在写文件的辅助函数里（`脊髓统.py:206`），宏库写入走 `宏.py:615` 的 `宏库.json`。

**失败形态 1**（实跑，rc 2）：库里有没这条
```json
{"ok":false,"why":"没有这条模板","id":"保存步骤","state":"no_effect"}
```
**失败形态 2**（实跑，rc 2）：连名字都没给 → `{"ok":false,"reason":"missing_name","why":"macro 需要 --name 模板 id 或标题片段"}`

**示例**
```powershell
python -m spine macro --name 保存步骤 --dry
```

### `arc`

**用途**：学习弧——从一条操作轨迹里抽步骤。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--name` | 是 | string | — | 弧名（先 `弧.py --list` 看已有） |
| `--dry` | 否 | flag | 关 | 只演算 |

**回执**：`†arc`、`†steps[]`、`†from` + 通用字段。
（未实测：要有一条真弧；探针的弧名不存在，只回失败回执。）

**失败形态**（实跑，rc 2）：
```json
{"ok":false,"reason":"missing_name","why":"arc 需要 --name 弧名（先 弧.py --list 看）"}
```
**失败形态 2**（实跑，rc 1）：弧库文件缺失 → `{"ok":false,"raw":"FileNotFoundError: [Errno 2] No such file or directory: '…弧库…'"}`

**示例**
```powershell
python -m spine arc --name 打开另存为 --dry
```

### `go`

**用途**：导航——按页面名/语义找到入口并过去（网页与本地界面都走）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--page` | 是 | string | — | 页面名/目标名 |
| `--learn` | 否 | flag | 关 | 学一条新路 |
| `--by` `--fuzzy` `--force` `--guard-same` `--nth` `--seconds` `--stable` `--selector` `--window` `--x --y` `--dry` | 否 | — | — | 透传给 `导航.py` |

**回执**：`†page`、`†route[]` + 通用字段。
（未实测：要 `--page` 指向真实页面且浏览器能起；探针没给 `--page`（rc=2）。）

**失败形态 1**（实跑，rc 1）：没学过这条路由
```json
{"ok":false,"why":"没记录这个页面的路由：设置","hint":"用 --learn 学一次","state":"no_effect"}
```
**失败形态 2**（实跑，rc 2）：连页面名都没给 → `{"ok":false,"raw":"go 需要 --page 页面名","state":"no_effect"}`

**示例**
```powershell
python -m spine go --page 设置 --dry
```

### `record`

**用途**：录制开关——`start/stop/status/clear`。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--action` | 否 | enum | `status` | 只认 `start/stop/status/clear`；不给就是 `status`（`脊髓统.py:7765` `arg("--action","status")`） |
| `--from` | 否 | string | 无 | 从某条录制合并/截取 |

**回执**：`record`（动作）、`n`（条数）、`verbs{}`（各动词计数）、`file`（jsonl 路径）+ 通用字段。

**失败形态**（实跑，rc 2）：
```json
{"ok":false,"why":"record 的 --action 只认 start/stop/status/clear","got":"bogus","state":"no_effect"}
```

**示例**
```powershell
python -m spine record --action status
```

### `learn`

**用途**：`学习弧.py` 的底层入口——按 `--tag` 取候选、`--index` 选第几个、`--dry` 只演算
（用法行见 `学习弧.py:5`：`--tag DSH --index 3 --name 插件工坊 [--dry]`）。**不是**
`start/step/finish` 状态机：引擎只把这四个旗标转给脚本（`脊髓统.py:7739`）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--tag` | 是 | string | — | 候选标签；`学习弧.py:50` 声明 required |
| `--index` | 是 | int | — | 候选序号，从 1 开始；`学习弧.py:52` 声明 required |
| `--name` | 否 | string | 无 | 弧名；引擎缺省传空串（`脊髓统.py:7739`） |
| `--dry` | 否 | flag | 关 | 只演算，不落盘 |
| `--window` | 否 | string | — | 未实测：`学习弧.py:51` 接受，但引擎不转发（`脊髓统.py:7739` 只传 tag/index/name/dry） |
| `--action` `--from` `--allow-write` | — | — | — | 未实测/未见声明：引擎与 `学习弧.py` 都不读，给不给都一样 |

**回执**：`†probe{}`（`探针.py` 的原始回执）+ 通用字段。`†probe`/`†action`/`†arc`/`†step`/`†saved`
未实测（成功路径要真实窗口与真实事件；实跑 rc 1 只剩信封与 `why`）。

**失败形态**（实跑，rc 1，**已知缺口**）：
```json
{"ok":false,"why":"未捕获异常：expected str, bytes or os.PathLike object, not NoneType"}
```
触发：`--tag` 与 `--index` 缺任一个——`脊髓统.py:7739` 把 `arg("--tag")` 的 `None` 直接塞进参数表，
`run_py` 拼命令行时炸。实测三条同形：`learn --action start --name 存文件 --window "记事本" --dry`、
`learn --index 1 --dry`、`learn --tag X --dry`——`--action`/`--from` 既不参与、也不解这个错。
这是**缺陷**，不是用法，别把它当"参数写错"。

**示例**
```powershell
python -m spine learn --tag 记事本 --index 1 --dry
```

---

## 7. 时序

### `wait`

**用途**：两条路，别混。`--seconds N` 就是纯 `time.sleep`（`脊髓统.py:7856`），**不看画面**；
`--stable` 才看画面——轮询截图哈希，连续 3 帧一致算静（`手眼.py:810`
`wait_stable(need=3, interval=0.35, timeout=8.0)`），稳定窗口不可调、最多等 8s。
给了 `--stable` 时 `--seconds` 被忽略。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--seconds` | 否 | float | `1` | 纯等待秒数（`脊髓统.py:7856` `arg("--seconds","1")`）；给 `--stable` 时不生效 |
| `--stable` | 否 | flag | 关 | 等画面静止（`脊髓统.py:7844` `has("--stable")`）；**开关，不取值** |

**回执**：两个分支**不同形**，都别拿 `ok` 当唯一判据。
- `--seconds`：`{"ok":false,"raw":"waited","state":"no_effect","verb":"wait","ms":201}`，rc 0。
  等待本身不改界面，`ok:false` / `no_effect` 是设计，判据看 `ms` 是否接近你要的秒数。
- `--stable`：**rc 0 时没有 `ok` 键**（`_receipt_wrap(0, {"stable":true,…})` 实测，keys =
  `api_version/contract/layer/reason/stable/state/verb/waited_ms`，`state:"ok"`、`reason` 兜底成
  `failed`；`脊髓统.py:6542`）——判据看 `state` 与 `waited_ms`，别盯 `ok`。`stable:false` 只表示这
  8s 里画面一直在动（动画界面常态），回执另带 `hint`，不是失败。
- 缺 numpy 时 rc 1，回执**带** `ok:false`、`state:"no_effect"`：`raw` 里是
  `ModuleNotFoundError: No module named 'numpy'`（实跑 `wait --stable`：`{"ok":false,"raw":"  File …手眼.py\", line 19 …","waited_ms":261,…}`，EXIT=1）。

**失败形态**（实跑，rc 0）：`--seconds 0.2`
```json
{"ok":false,"raw":"waited","state":"no_effect","verb":"wait","ms":201}
```

**示例**
```powershell
python -m spine wait --seconds 1     # 睡 1 秒（不看画面）
python -m spine wait --stable        # 等画面静止（需要 [vision]）
```

### `observe`

**用途**：观察 N 秒内的变化（谁在动、动了哪块）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--seconds` | 否 | float | `5` | 观察窗口；引擎传给 `手眼.py watch-events` 的是 5（`脊髓统.py:7840`），脚本自身缺省 12 用不上 |

**回执**：`†changed`、`state` + 通用字段。
（未实测：需要 numpy（`手眼.py` 起不来）；探针 rc=1，只回 `raw` 里的 traceback。）

**失败形态**（实跑，rc 1）：视觉栈缺依赖
```json
{"ok":false,"reason":"failed","raw":"…ModuleNotFoundError: No module named 'numpy'…"}
```
触发：环境没装 numpy（只装 core）。装 `pip install ".[vision]"`（`pyproject.toml:31`）后重跑即正常。

**示例**
```powershell
python -m spine observe --seconds 2
```

---

## 8. 运维

### `preflight`

**用途**：开跑前体检——8 项检查，给 `blocking`（挡住了）与 `warnings`（能跑但打折）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 无 | 想跑的目标窗口，用于 `target` 检查 |

**回执**：`ready`（bool）、`blocking[]`、`warnings[]`、`checks[{id,name,ok,why,critical,detail}]`、`target`；
`checks[]` 里**每一项**都带一个 id 子字段（顶层没有 id），取值含 `stop/service/models/elements/target/gate/screen/lock`。
分流靠每项自己的 `critical`（`脊髓统.py:4531-4532`）：`critical:true` 且 `ok:false` → `blocking`（只有 `stop`/`service`/`target`）；
`critical:false` 且 `ok:false` → 只进 `warnings`（`models`/`elements`/`gate`/`screen`/`lock`）。

**失败形态**（实跑，rc 0，`ready:false`）：靶窗没给/找不到
```json
{"ok":true,"ready":false,"blocking":["target"],"warnings":["models","elements"],"checks":[{"id":"target","name":"手术靶窗","ok":false,"why":"找不到窗口","critical":true},{"id":"elements","name":"突触库","ok":false,"why":"读不到：[Errno 2] …","critical":false}]}
```
`ok:true` 只说"体检做完了"，**能不能点火看 `ready`**——这是最容易读错的一条。
`warnings` 里有没有 `gate` 取决于当时空闲秒数：空闲 ≥4s 时 `gate` 为 ok、不进 `warnings`；她正在动键鼠（空闲 <4s）时才会多出一个 `gate`——那是"现在别动"的提示，不是故障。

**示例**
```powershell
python -m spine preflight --window "记事本"
```

### `vitals`

**用途**：服务/面板/闸/锁的实时数值（8811 反射服务、8813 面板）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| （无） | — | — | — | 不读 `--` 参数（`vitals_cmd` 4539） |

**回执**：`service8811`、`latency8811_ms`、`panel8813`、`idle_s`、`gate`、`stop`、`lock_age_s`、`models{}`。

**失败形态**：无失败分支，恒 rc 0。服务挂就 `service8811:false`，而 `latency8811_ms` 仍是**整数**——毫秒在 `try` 之外算（`脊髓统.py:4542-4548`），服务连不上时约等于那次 1.5s 超时；判在线只看 `service8811`，别等 `latency` 变 `null`（它不会变）。

**示例**
```powershell
python -m spine vitals
```

### `models`

**用途**：视觉模型在位情况；`--set` 可改开关。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--set <k=v>` | 否 | string | 无 | 改模型开关（写进配置） |

**回执**：`flags{omni_icon,ui_detect}`、`models{<名>:{path,…}}` + 通用字段。

**失败形态**（代码分支，未实跑）：只有一条——写开关文件失败 → `{"ok":false,"why":"写模型开关失败：…"}` rc 1（`脊髓统.py:390-391`）。

**不是失败**（实测）：不认识的 `--set` 键、缺 `=` 的片段都被**静默跳过**，回执照样 `ok:true`（`脊髓统.py:381-387`）；模型文件缺失只让 `models.<名>.exists:false`、`size:0`，`flags` 不动，rc 0（`394-398`）。

**示例**
```powershell
python -m spine models
```

### `lessons`

**用途**：教训库统计与落盘位置（写进 `训练/ui-detect/教训.md`）。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| （无） | — | — | — | 不读 `--` 参数（`lessons_cmd` 189） |

**回执**：`total`、`real_fail`、`real_fail_rate`、`usage_refused`、`written[]`（文件绝对路径）。

**失败形态**（代码分支，未实跑）：聚合过程抛异常（教训脚本读不到、trace 坏、写盘失败都算）→ `{"ok":false,"why":"教训聚合失败：…"}` rc 1（`脊髓统.py:212-213`）；库空不是错误，`total:0`、rc 0。

**示例**
```powershell
python -m spine lessons
```

### `gate`

**用途**：让位闸现状——她现在是不是在动键鼠。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 无 | 给落点窗口标定闸目标 |

**回执**：`gate`（bool）、`idle_ms`、`motor`、`gate_target`、`gate_note`。

**失败形态**（实跑）：没给窗口时仍 `ok:true`，但
`gate_target:"none"`、`gate_note:"落点没有窗口：本次没有可判的目标进程"`。
**闸说"通过"不等于"有目标"**——真正的拒绝发生在动作动词的 `step:"gate"` 上。

**示例**
```powershell
python -m spine gate
```

### `ledger`

**用途**：往账本记一笔：谁、动了哪个窗口、为什么绕。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--note` | 是 | string | — | 写清是谁、动了哪个窗口、为什么绕 |
| `--kind` | 否 | string | 库内 | 记录类型 |
| `--extra` | 否 | string | 无 | 附加 JSON |

**回执**：`kind`（写入的记录类型）、`ledger`（账本文件路径）+ 通用字段。没有 `written`/`file`——那两个名字在代码里不是这个分支的字段（`脊髓统.py:5855-5857`）。

**失败形态**（实跑，rc 2）：
```json
{"ok":false,"why":"ledger 缺 --note（写清是谁、动了哪个窗口、为什么绕）"}
```

**示例**
```powershell
python -m spine ledger --note "测试：只读核对"
```

### `selfcheck`

**用途**：自检——一串固定动作跑一遍，回执给**失败步**而不是一句"失败"。

| 参数 | 必填 | 类型 | 默认 | 说明 |
|---|---|---|---|---|
| `--window` | 否 | string | 前台 | 拿哪个窗口做靶 |
| `--text` | 否 | string | 库内 | 打字/核对用的样本字 |
| `--name` | 否 | string | 无 | 给了就**追加三步**：`find`（按这名字找）→`click --dry`（点它但只演算）→`find`（回读身份），即"额外校验这一个控件"；不给则跑 base 三步 `status`/`elements`/`see`。**不是"只跑某一步"**（`脊髓统.py:6647-6659`） |
| `--neg-selftest` | 否 | flag | 关 | 反例自测（故意造失败，验证判据不瞎绿） |
| `--full` | 否 | flag | 关 | 回执不折叠 |

**回执**：`n`（步数）、`ok_n`、`failed_steps[]`、`state_why`、`layer:"selfcheck"`。

**失败形态**（实跑，rc 1，耗时 11s）：靶窗不存在
```json
{"ok":false,"state":"no_effect","layer":"selfcheck","verb":"selfcheck","window":"NO_SUCH_WINDOW_ZZZ","ms":10672,"reason":"failed","n":2,"ok_n":1,"failed_steps":["elements"],"state_why":"未完成步骤：elements(没找到窗口：NO_SUCH_WINDOW_ZZZ)"}
```
读法：`failed_steps` 是**能动手修的那一行**，`state_why` 是它的理由。

**示例**
```powershell
python -m spine selfcheck --window "记事本" --full
```

---

## 9. 包动词（`spine/cli.py:18`，不是引擎动词）

| 命令 | 回执要点 |
|---|---|
| `python -m spine --version` | 版本串（纯文本或 JSON，视入口而定） |
| `python -m spine verbs` | `{"ok":true,"contract":"spine-receipt/1","count":47,"engine":{"count":40,"verbs":[…]}}` |
| `python -m spine serve` | 常驻服务（8811/8813），不返回一次性回执 |
| `python -m spine install` | 把一个包源码目录装成 `<根>/versions/<版本>`，同一版本默认不覆盖（`existed:true`）；`--force` 只在同版本重装时用，current 版或该版后端还在听（用记录端口 `/v1/health` 复核）会被拒（`version_in_use:*`），旧目录挪到 `versions/.trash/<版本>-<时间戳>` |
| `python -m spine upgrade` | 装新版 → 旁路端口起后端 → 健康闸门 → 切 `current` → 连打健康；失败自动切回上一版 |
| `python -m spine rollback` | 一条命令回上一版（`previous`）或 `--to`/`--target` 点名某版，计秒返回 `elapsed_s` |
| `python -m spine 升级 status` / `升级 migrate` | 升级视图（指针、版本目录、`front`/`health`/`recent`；不切指针，有公开端口时探一次 `/v1/health`）／对数据副本做 schema 迁移（按 schema 版本号幂等，`--dry` 只看） |

`count:47` = 40 引擎动词 + 7 个包动词（`version`/`verbs`/`serve`/`install`/`upgrade`/`rollback`/`升级`）。**这解释了为什么"动词表里有 version 却叫不动"**：

**失败形态**（实跑，rc 2）：裸 `version` 落进引擎
```json
{"ok":false,"human_required":true,"reason":"unknown_verb","verb":"version","state":"refused",
 "why":"未知动词: version（找不到对应动作，交给人判断）","verbs":[…40],
 "next":"确认动词拼写…"}
```

---

## 10. 三条读回执的经验

1. **`ok` 不是判据**：`preflight` 的 `ok:true` 只代表"体检做完了"，`see` 的 `ok:false` 带着退出码 0。
   判成败看 `state` + 进程退出码 + 该动词特有的证据字段（`hits`/`failed_steps`/`ready`/`count`）。
2. **折叠会吃掉字段**：超过 1500B 就只留摘要，全量在 `evidence_path`，加 `--full` 重跑。
3. **"没变化"有三层意思**：真没反应（`no_effect`）、本来就该没反应（`--expect-no-effect`）、
   发出去没验过（`sent_unverified`）。只有第一层该被当成失败。
