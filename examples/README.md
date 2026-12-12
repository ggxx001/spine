# 示例

五个能直接跑的示例。**每一个都自己拉起目标窗口**（Edge `--app` 夹具页），只操作自己拉起来的
那个夹具，跑完把它和它的临时目录一起关掉。不会去点你的桌面、你开着的程序或任何真实软件。

```powershell
python examples\01_find_control.py
python examples\02_click_menu.py            # 默认 dry：只算落点，不动手
python examples\02_click_menu.py --live     # 真点（只点夹具里的那个链接）
python examples\03_fill_form.py             # 默认 dry
python examples\03_fill_form.py --live      # 真点 + 真打字（只落在夹具窗口里）
python examples\04_ocr_text.py
python examples\05_web_cdp.py
```

## 前提

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11 |
| Python | ≥ 3.11 |
| 浏览器 | Edge（`msedge.exe`），下面两个路径之一存在：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`、`C:\Program Files\Microsoft\Edge\Application\msedge.exe` |
| 包 | 在包根目录跑（`python -m spine` 可用）；装过也在包根目录跑 |
| 可写目录 | 夹具临时目录按 `SPINE_EXAMPLE_TMP` → `<包根的上级>/.tmp` → `%TEMP%` → `~/.spine-examples` 的顺序找第一个**真能写**的；都不行会直接报错退出，不会悄悄写进包里 |

缺 Edge 时示例会打印 `SKIP 找不到 Edge` 并退出码 **2**，不是失败。

## 五个示例各自证明什么

| 示例 | 它证明的事 | 期望最后两行 | 退出码 |
| --- | --- | --- | --- |
| `01_find_control.py` | 脊髓能把一个名字翻成**屏幕矩形**，且这个矩形真的落在窗口里 | `PASS 找到「保存」：layer=L1w rect=[..] center=[..]` / `PASS 矩形落在夹具窗口 [..] 内` | 0 |
| `02_click_menu.py` | 真点之后**界面真的变了**（用页面标题当真值，不信回执 rc） | `LIVE 点完标题 = spine 示例 02 点菜单 \| 菜单已开` / `PASS 菜单真的开了` | 0（`--live` 见下方承诺块） |
| `03_fill_form.py` | 点中输入框 + 真实键盘注入，字真的落进去了 | `页面标题 = .. \| 已填：张三` / `PASS 「张三」真的落进了输入框` | 0（`--live` 见下方承诺块） |
| `04_ocr_text.py` | 只剩像素可用时，OCR 这一层也能找到字（正命中有坐标 + 负对照找不到） | `PASS OCR 命中「识别目标」：at=[..] box=[..]` / `PASS 负对照：不存在的词没有坐标` | 0 |
| `05_web_cdp.py` | 网页层不是另起一套浏览器：示例自己的 CDP 与脊髓读到**同一份 DOM** | `CDP Runtime.evaluate → {"buttons":1,"links":2,...}` / `PASS CDP 与脊髓看到的是同一个页面、同一个按钮` | 0 |

失败时退出码 **1**，第一行是 `FAIL <什么>：<为什么>`。

## 退出码承诺（`tests/test_06_example_exitcodes.py` 逐条解析这一块并实测核对）

口径：**默认形态（不加开关）退出码 0 是保证项**；`--live` 是实验形态——引擎的验收关在
web 回读证据缺失时会判红并返回非零，这是引擎证据关的行为，不是示例或打包坏了。
所以下面的 `LIVE` 期望值是**当前引擎的真实读数**，不是理想值；改引擎让验收关变绿时，
示例的实测值会变 0、这条测试就会红，逼着把这一块和 README 一起改掉（承诺与实测永远同步）。

```
DEFAULT 01_find_control.py = 0
DEFAULT 02_click_menu.py = 0
DEFAULT 03_fill_form.py = 0
DEFAULT 04_ocr_text.py = 0
DEFAULT 05_web_cdp.py = 0
LIVE 02_click_menu.py = 1
LIVE 03_fill_form.py = 1
```

`--live` 判红时，02/03 会在失败行**之前**多打两行：
`动作已生效（页面标记变了 → '…'），失败在引擎验收关` 和 `引擎 why 原文：…`——
一眼能看出动作生效了、卡在引擎的证据关，而不是示例点错了或装坏了。
缺 Edge（返回码 2）时测试跳过并说明，不算失败。

## 四个必须知道的真事（都是写示例时实测踩出来的）

1. **回执 rc=9（ok:false）不代表没做**，反过来 `ok:true` 也不代表做对了。
   引擎带一层「验收关」（画面或控件身份要有可见变化）；一个链接点开只改了 `document.title`，
   验收关不认，于是 rc=9、而菜单其实已经开了。
   所以示例一律**以界面真实状态判据**（页面标题、DOM 内容、窗口矩形），
   同时把回执 rc 打出来供你对账。这正是脊髓的设计：**它给事实，判据归你。**

2. **引擎没有 `--live`，正好相反：默认就真动，`--dry` 才是不动。**
   示例的 `--live` 是示例自己的开关，意思是「这次不传 `--dry`」。

3. **回执太长会被裁短**。同一条 `find` 的输出超长时，引擎只保留关键字段，
   `text` / `ocr` 明细会被丢掉（实测：1084 字节那版带 `text`，带上完整验收段之后就没了）。
   所以 `04` 不拿 `text` 当判据，改成「正命中有坐标 + 同一个窗口找一个不存在的词必须找不到」。

4. **Chromium 窗口只有网页层能用**。Chromium 不把渲染层无障碍树交给 UIA，
   `--by uia` 在 Edge 上只拿到 3 个窗口级节点；`--by text` 也不认 Edge 里的网页内容。
   所以 01/02/03 走 `--by web`，04 走 `--by ocr`，05 自己用 CDP 对账。

   顺带一条（为什么 04 不用 tkinter 当夹具）：`spine windows` 给 tkinter 窗口的矩形和
   `识屏.capture_window()` 抓到的画面不是同一套尺寸（实测窗口 576x339，windows 报
   `[570,450,864,509]`），引擎按前者裁后者，只剩标题栏那条，永远只「识别到 1 行」。

## 网页层怎么找到你的浏览器

| 环境变量 | 作用 |
| --- | --- |
| `SPINE_CDP_PORTS` | 空格或逗号分隔的调试端口表，默认 `9223,9222,9333,9300,9230,9229` |
| `SPINE_WEB` | `0` 关掉网页层 |

示例自己用 `--remote-debugging-port=<随机空闲端口>` 拉起 Edge，并把端口塞进 `SPINE_CDP_PORTS`，
所以不会去连你日常开的浏览器。反过来：**你自己的网页自动化**要连你的浏览器时，
要么让它带 `--remote-debugging-port=9222` 起，要么把实际端口写进 `SPINE_CDP_PORTS`。

## 夹具长什么样

- 页面（`01/02/03/04/05` 共用一份 HTML）：`nav > a#menu-file`「文件(F)」（点击 → 标题后缀
  `| 菜单已开`）、`button#save`「保存」（点击 → `| 已保存`）、`input#name`（输入 → `| 已填：<值>`）、
  `h2`「识别目标 ABC123」（给 OCR 用）。
  标题即真值探针：**点没点到、字有没有进去，看标题就知道**。

## 三处实现上的坑（写示例时踩的，留个记号）

1. **Edge 起不来页面是沙箱问题，不是路径问题**。这台机器上 Chromium 渲染进程起不来，
   `--app=<url>` 只显示 URL、页面空白；加 `--disable-gpu` / `--single-process` 都没用，
   只有 `--no-sandbox` 有效。另外子进程的 `TEMP`/`TMP` 要指到可写目录。
2. **标题每次要变**。引擎「轨迹层」按 (窗口标题 + 控件名) 缓存上次落点，标题固定时第二次跑
   会直接回放旧结果，示例就测不到真东西了——所以 `unique_title()` 给标题加进程号后缀。
3. **dry 分支别用 `act --dry`**。`act` 有一道「落点必须在目标窗口上」的闸，Edge 刚起来时
   窗口标题还是 URL，闸会拒（`guard_step: point_on_window`）。dry 用 `find`（只读不动）取
   `center` 更稳。
