<div align="center">

<img src="docs/banner.svg" alt="脊髓 Spine" width="100%">

# 脊髓 · Spine

**Windows 上的界面操作层。给 AI 一双能读结构的手。**

一次动作 → 一条命令 → 一张可核对的回执。

[![PyPI](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white)](https://github.com/ggxx001/spine)
[![Version](https://img.shields.io/badge/version-2026.12.12.1-7CFFCB)](VERSION)
[![Verbs](https://img.shields.io/badge/verbs-52-FFC46B)](#动词)
[![Contract](https://img.shields.io/badge/contract-spine--receipt%2F1-8A97A6)](#三态回执)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

</div>

---

<div align="center">

<img src="docs/demo.gif" alt="扫 → 框 → 点 → 框消失" width="760">

<sub>框上那行数字是真跑出来的：`L1b` · `rect 1359,262,822,431` · `1307ms` —— 脊髓在屏幕上只留一个框，不留卡片</sub>

</div>

## 三十秒看懂

```powershell
spine find --window 记事本 --by uia --name 保存      # 它在哪
spine act  --window 记事本 --name 保存 --dry         # 只算落点，不动
spine act  --window 记事本 --name 保存               # 真点
```

三条命令，三张回执。最后一张长这样：

```json
{ "ok": true,
  "verb": "act",
  "target": { "name": "保存", "rect": [527, 622, 144, 80] },
  "effect": "画面在 60ms 内变化 3.1%",
  "ok_means": "点在东西上了，不代表点对了",
  "ms": 213 }
```

**`ok: true` 不等于点对了。** 回执给你的是证据——哪一层命中的、控件矩形、中心点、耗时、为什么。判据归你。

## 它解决什么问题

agent 要操作电脑，最难的从来不是「点一下」：

| 真实的麻烦 | 脊髓怎么答 |
| --- | --- |
| 控件在树里叫什么？ | 四层候选：UIA 结构 → CDP DOM → OCR → 图标模板，命中就说是哪一层 |
| 点下去没反应，是没点到还是点了没用？ | 动作前后取像素差，回执里写 `effect`；没变化就说没变化 |
| 用户正在用电脑，脚本把它抢了 | **让位闸**：人一动键鼠就让开，最多等 12 秒，等不到就放弃整条 |
| 报「成功了」，其实什么都没发生 | 三态回执：`true` / `false` / `null`（没查到底，不许当成功） |
| 同一个按钮，换个 DPI 就点偏了 | 按控件矩形算中心点，不用硬编码坐标；DPI 变了也重算 |

<img src="docs/how-it-works.svg" alt="一次点击的五步" width="100%">

## 和别的自动化库比

不是比谁功能多，是比「出错时你知道多少」。

|  | 脊髓 | pyautogui | pywinauto | 纯视觉 computer-use |
| --- | --- | --- | --- | --- |
| 怎么找目标 | 结构优先：UIA → DOM → OCR → 图标，命中就报**哪一层** | 屏幕坐标 / 模板匹配 | UIA / Win32 结构 | 模型看图猜 |
| 回执 | 三态 + 命中层 + 矩形 + 耗时 + 为什么 | 返回值 / 抛异常 | 控件对象 | 模型自述 |
| 查不清时 | 显式 `ok: null` | 通常是 False 或异常 | 异常 | 常常被当成成功 |
| 人正在用电脑 | 让位闸：一动就让开 | 无 | 无 | 视实现 |
| 失败原因 | 分层预算 + 拒因（`low_confidence` / `element_moved`） | 无 | 异常信息 | 不稳定 |

两者不冲突：脊髓也能按坐标点（`click --x --y`），只是它会告诉你这一下有没有落在控件上。


pip install ".[vision]"     # 可选：图标检测 / 模板匹配（会拉 torch，约 3GB）
```

核心安装**不拉** torch / onnxruntime / opencv（numpy 只被像素路径用，在 `[vision]` 里）。一台只想点按钮的机器，不该为界面能力付 3GB。视觉层缺失时相关动词会明确回「这一层不可用」，不静默降级。

### 装完多大（两个数，别混着读）

| 口径 | 实测（2026-12-06，全新 3.11 venv） |
| --- | --- |
| **包自身** `site-packages\spine\` | 90 个文件 / 3,926,063 B = **3.74 MiB** |
| **装完 core 依赖后的 site-packages** | 3,222 个文件 / 93,299,304 B = **89.0 MiB**（其中 venv 自带 pip+setuptools 占 21.5 MiB） |

core 依赖的大头是 `winsdk`（41.6 MiB，随包 OCR 路径）与 Pillow（15.5 MiB，点击验收差分）。

**已知偏差**：验收判据里的「<50MB」量的是**包自身**，这条达标；若按「装完 core 依赖后的 site-packages」量则是 67.5 MiB，**超了**。再往下瘦只有两条路——把 winsdk/OCR 移进 extra（代价：默认装完 `04_ocr_text` 这类示例不再保证 rc=0），或者承认体积口径只算包自身。这需要上层决定，测试两侧都锁着，没有把测试改成只量 `spine\` 糊过去。

## 三态回执

```jsonc
// 动作发生了，留下痕迹
{ "ok": true,  "verb": "click", "layer": "L1w", "rect": [527,622,144,80], "ms": 213 }

// 没做成，原因写清楚
{ "ok": false, "verb": "click", "why": "窗口不在前台且让位闸未放行", "gate": "user_active" }

// 没查到底 —— 不许当成功
{ "ok": null,  "verb": "see",  "why": "视觉层未安装，像素路径不可用", "hint": "pip install .[vision]" }
```

第三种是这套东西最较劲的地方。绝大多数自动化库只有「成功 / 抛异常」两态，而**查不清**才是最危险的：它会被下游当成通过。这里它必须是一个显式的 `null`。

## 动词

`spine verbs` 会回 52 个。按用途分六组：

<details>
<summary><b>看</b>（只读，不改任何东西）</summary>

`status` `vitals` `windows` `window` `list-windows` `elements` `popups` `gate` `models` `verbs` `ps` `sense` `pixeldiff` `pixel`
</details>

<details>
<summary><b>找</b>（定位，命中后回是哪一层）</summary>

`find` `text` `see` `icons` `verify`
</details>

<details>
<summary><b>动</b>（真的点、真的打字）</summary>

`click` `act` `hover` `rclick` `dbl` `drag` `type` `key` `scroll` `settext` `msg` `menu` `menupath` `go`
</details>

<details>
<summary><b>串</b>（把动作连成串，每步仍可停）</summary>

`plan` `task` `ops` `macro` `arc` `record` `mem` `lease` `ledger` `lessons` `sheet`
</details>

<details>
<summary><b>学</b>（观察与适应）</summary>

`learn` `observe` `wait` `focus` `region`
</details>

<details>
<summary><b>系统</b></summary>

`os` `preflight` `selfcheck`
</details>

每个动词的危险等级写在能力表里：`read`（只看）/ `state`（改了，但能改回来）/ `irreversible`（改不回来，例如 `menu --path 文件/退出`、`record clear`）。

## 三层刹车

一次操作可能造成不可撤销的后果，所以刹车上三道：

1. **STOP 标志** —— 一个文件，落地即生效，下一步就停。
2. **让位闸** —— 人一动键鼠就让开；不是「等一会儿」，是放弃整条。
3. **判据** —— 动作前后必须有可观察的变化，没变化就是 `false`，不是「大概成了」。

## 一致性

```powershell
python tests/run_all.py     # 版本 / 路由 / MANIFEST / 泄露 / 安装 / 示例退出码
```

`test_04_leaks.py` 会扫描整个包，确认没有绝对路径、没有本机用户名、没有 token 混进去。发布前它必须全绿。

## 文档

- [上手](docs/上手.md) · [API](docs/API.md) · [排障](docs/排障.md) · [许可](LICENSE)
- `spine --help` / `spine <动词> --help`

## 它不是什么

- **不是 RPA 录制器。** 录了会乱跑；这里的每步都能停、能查。
- **不是 agent 本体。** 它只给事实：找得到、点得动、有记录。**判断留给调用它的模型。**
- **不是「一次跑完 N 步」的黑盒。** 串起来也是一步一停。

## License

MIT
