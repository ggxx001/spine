# spine（脊髓）

Windows 上的**界面操作层**：把「找控件 / 点 / 打字 / 按键 / 滚动 / 读画面」变成一条命令、一个 JSON 回执。

它不是 RPA 录制器，也不是给某个软件写的脚本。它只给你三样东西：

1. **一条命令** —— `spine click --window 记事本 --name 保存`
2. **一个回执** —— JSON，里面有你需要的全部事实：哪一层命中的、控件矩形、耗时、为什么
3. **一个可复算的判据** —— 回执 `ok:true` **不等于**点对了。判据归你。

```json
{"ok": true, "verb": "click", "layer": "L1w",
 "rect": [527, 622, 144, 80], "center": [599, 662],
 "why": "L1w(web): CDP DOM 里精确命中「保存」（button「保存」，text）",
 "contract": "spine-receipt/1", "ms": 213}
```

## 装

```powershell
pip install .                 # 核心：UIA + OCR + CDP，不含视觉模型
pip install ".[vision]"       # 可选：图标检测 / 模板匹配（会拉 torch，约 3GB）
```

核心安装**不拉** torch / onnxruntime / opencv，也不拉 numpy（numpy 只被像素路径用：
`region` 动词、视觉预热、图标检测——那些都在 `[vision]` 里）。理由很实在：一台只想点按钮
的机器，不该为它的界面能力付 3GB。视觉层缺失时相关动词会明确回「这一层不可用」，
而不是静默降级（`spine region` 没装 `[vision]` 时会直接报缺 numpy）。

### 装完多大（两个数，别混着读）

| 口径 | 实测（2026-12-06，全新 3.11 venv） |
| --- | --- |
| **包自身** `site-packages\spine\` | 90 个文件 / 3,926,063 B = **3.74 MiB** |
| **装完 core 依赖后的 site-packages** | 3,222 个文件 / 93,299,304 B = **89.0 MiB**（其中 venv 自带的 pip+setuptools 占 21.5 MiB，core 依赖+spine 共 67.5 MiB） |

core 依赖的大头是 `winsdk`（41.6 MiB，随包 OCR 路径）与 Pillow（15.5 MiB，点击验收差分），
其余 comtypes / uiautomation / websockets / psutil 合计约 6 MiB。

**已知偏差**：验收判据里的「<50MB」量的是**包自身**，这条达标；若按「装完 core 依赖后的
site-packages」量则是 67.5 MiB（不含 pip/setuptools），**超了**。再往下瘦只有两条路——
把 winsdk/OCR 移进 extra（代价：默认装完 `04_ocr_text` 这类示例就不再保证 rc=0），
或者承认体积口径只算包自身。这需要上层决定，测试两侧都锁着（`tests\test_03_manifest.py`
同时断言「包自身 <50MB」与「core 依赖不含 torch/onnxruntime/ultralytics/opencv-python/numpy」），
没有把测试改成只量 `spine\` 糊过去。

## 用

```powershell
spine --version                  # 2026.12.12.1（包内 VERSION 是唯一版本源）
spine verbs                      # 引擎 40 个动词 + 包自带 7 个，分开标注
spine windows                    # 现在有哪些窗口
spine find --window 记事本 --by uia --name 保存
spine act  --window 记事本 --name 保存 --dry     # 只解析落点，不动
spine act  --window 记事本 --name 保存           # 真点
spine serve                      # 起服务：网关 + 内环（见下）
```

参数原样透传给引擎：`spine <动词> [参数…]` 与 `python 脊髓统.py <动词> [参数…]` 等价。

## serve：一层是给程序用的，一层是给机器守的

```
你的程序 ──HTTP──> 网关 127.0.0.1:<随机或 --port>   /v1/*  → 剥掉 /v1 转发
                                                   /health → 旧路径，仍 200，但带 Deprecation
                        │
                        └──> 内环 127.0.0.1:<随机>  引擎反射服务本体（--inner-port 可钉）
```

- 默认**不占固定端口**，也不碰本机可能已在跑的 8811。
- 关停干净：SIGINT / Ctrl+C / `POST /shutdown` → 网关先叫内环 `/shutdown` 排空，再放开端口。
  另有两道自检（每 2 秒，不额外开线程）：起它的进程没了，或者**自己这份安装从盘上消失**
  （`pip uninstall` / 覆盖安装会删包目录、把正被占用的 `spine.exe` 改名到当前目录），
  网关都自己退——不会出现「卸载完还活着的 spine 进程」。
- `/v1/*` 是正式面；旧 `/health` 只是兼容，响应里有 `deprecated: true` 和 `Deprecation` 头。

## 数据放哪

| 位置 | 内容 |
| --- | --- |
| `SPINE_HOME`（默认 `%USERPROFILE%\.spine`） | 引擎自己的数据目录：token、任务状态、界面表、日志 |
| 环境变量 `SPINE_DIR` | 覆盖「引擎从哪读 VERSION / token」（默认 `SPINE_HOME`） |
| `SPINE_CDP_PORTS` | 覆盖网页层探测的调试端口（默认 `9223,9222,9333,9300,9230,9229`） |
| `SPINE_OCR_ENGINE` | `auto`（默认，优先 Windows OCR）/ `windows` / `rapid` |

包内 `spine/_engine/界面.json` 是**空壳**（`interfaces: {}`）。界面登记是你的数据，
第一次 `spine status` 看到 `count: 0` 是正常的，你自己往里加。
回执契约的唯一版本源 `spine/_engine/脊髓-回执schema-v1.json` 随包发布（安装态
`contract` 就是 `spine-receipt/1`，不是 `unknown`）；要换契约就改这一个文件。
引擎**运行时写的东西**（日志、锁、STOP、token、缓存、账本、计划/录制/宏）一律落在
`SPINE_HOME`，安装目录保持只读——卸载不会留下运行时残渣。

> 本仓库**不含**引擎的开发快照 `_v0快照/`（已写进 `.gitignore`）：它是历史备份，
> 既不是发布物也不是构建输入。需要对照旧行为时去源仓库取，不要指望这里有一份。

## 示例

```powershell
python examples\01_find_control.py
python examples\02_click_menu.py            # 默认形态：只算落点，退出码 0
python examples\02_click_menu.py --live     # 实验形态：真点（引擎验收关判红时返回非零）
python examples\03_fill_form.py             # 默认形态
python examples\03_fill_form.py --live      # 实验形态：真点 + 真打字
python examples\04_ocr_text.py
python examples\05_web_cdp.py
```

口径（2026-12-06 定）：**默认形态（不加开关）退出码 0 是保证项；`--live` 是实验形态**——
引擎的验收关在 web 回读证据缺失时会判红并返回非零（02/03 当前实测 rc=1，而页面标记已经变了，
也就是动作生效、失败在引擎证据关）。逐条期望值写在 `examples\README.md` 的「退出码承诺」块，
`tests/test_06_example_exitcodes.py` 会拿实测退出码逐条核对那一块——文档与行为不许再漂。

五个示例全部**自己拉起目标窗口**（Edge `--app` 夹具页或 tkinter 夹具），
只操作自己的夹具，不在你的桌面上乱点。详见 `examples\README.md`。

## 三层视图，先信结构再信像素

| 层 | 什么时候命中 | 代价 |
| --- | --- | --- |
| `L1u` UIA | 原生 Windows 控件 | 最快，最准 |
| `L1w` CDP DOM | Chromium / Electron 窗口 | 准，能拿到 DOM 里的名字 |
| `L1t` 文本 | 白名单窗口类（Chrome / 资源管理器 / 记事本 / VS Code） | 中 |
| `ocr` | 以上都不行（tkinter、游戏、远程桌面） | 慢，但你只有它 |

引擎会按这个顺序试，回执里 `layer` 字段就是**它到底用了哪一层**——
这一个字段决定了你手上这个坐标可不可信。

## 版本与来源

- `spine/VERSION` 是**唯一版本源**；`spine --version` 与 `/v1/health` 的 `version` 必须一致。
- 包内 `spine/_engine/*.py` 是**生成物**（首行有标记），由源目录同步而来，
  不要手改；改源再同步。`MANIFEST.json` 记每个文件的 `sha256`，可复算。
- **发布前必跑** `python 工具\同步开源.py --check`（在能看见源目录的机器上）：退出码非 0
  （有 drift / stray 文件）就别发。没有源目录的机器上测试只对这条**警告**，不会静默跳过。
- `spine\_engine\_v0` 之类历史快照不进包。

## 升级与回滚

版本目录并存，不是覆盖安装：`<根>/versions/<版本>` 每版一份，一个都不删；`<根>/current` 是一行
文本指针，指谁就谁在服务，`<根>/previous` 记上一版。`<根>` 缺省 `%USERPROFILE%\.spine\升级`，
可用 `--root` 或 `SPINE_UPGRADE_ROOT` 换。

```powershell
spine install  --source . --version 2026.12.6.1 --root $env:SPINE_UPGRADE_ROOT
spine upgrade  --to 2026.12.6.1 --source . --port 18811   # 旁路起新版 → 健康闸门 → 切指针
spine rollback --port 18811                               # 不点名＝回 previous；--to / --target 可点名
spine 升级 status  --root $env:SPINE_UPGRADE_ROOT          # 升级视图：指针、装了哪几版
spine 升级 migrate --data-dir <数据副本> --dry              # 对副本做 schema 迁移，--dry 只看
```

- `install` 对已存在的同版本默认不覆盖（回 `existed:true`，目录原样）；`--force` 只用于同版本
  重装——目标就是 `current`、或该版记录的端口上还能探到它（`/v1/health` 复核）会被拒
  （`version_in_use:*`），允许重装时旧目录整份挪到 `versions/.trash/<版本>-<时间戳>`，不删。
- `upgrade` 默认连打 100 次 `/v1/health`，成功 ≥99% 才切指针（`--health-count` 调小，阈值仍是
  99%）；新版本起不来或健康不过就自动切回上一版，不留半新半旧。`timeout` 默认 90 秒。
- `rollback` 默认等 30 秒（`--timeout` 可调），等不到就把指针切回原版并写 `rollback_failed`。
- 元素库/弧表跟着搬；两份条目数相同时按内容判，回执 `carried` 里写是 `identical`、
  `same_count_newer_kept` 还是 `same_count_copied`。
- 日志落在 `<根>/logs/upgrade.jsonl`（一行一个 JSON，`event` 为 `install` / `upgrade` /
  `rollback` / `upgrade_failed` / `rollback_failed`）。
- `spine 升级 status` 与 `spine status` 不是一回事：前者看版本指针与 `front.json`（只读，不改
  指针、不切流），后者看引擎进程本身。两条命令说「不一样」是正常的。

逐条示例与两个 `status` 的分工见 [`docs/上手.md`](docs/上手.md) 第 9 节。

## 卸载

```powershell
# 1) 先让在跑的服务自己退（在它的控制台里 Ctrl+C 也行）
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:<网关端口>/shutdown"
# 2) 再卸
pip uninstall spine
```

不留服务、不留开机项、不留后台进程。Windows 上卸载时，正被占用的 `spine.exe` 会被 pip
改名成当前目录下 `pip-uninstall-<随机>`：serve 的自检会在 2 秒内发现包目录没了并自行退出，
那个改名文件随后可以删（`del pip-uninstall-*`）。`SPINE_HOME` 下的数据目录不会被删
（那是你的数据，想清就自己删）。

## 许可

MIT，见 `LICENSE`。
