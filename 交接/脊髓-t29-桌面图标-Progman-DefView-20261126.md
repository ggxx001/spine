# t29 桌面图标识别：Progman/DefView 的 SysListView32（2026-11-26）

> 任务：task_mwxi0ow6hzch44。只读实测，未点击、未启动窗口、未改设置。
> 探针：`工具\界面反射\_研究\t29_probe.py`、`_研究\_il.py`；原始数据 `_研究\t29_desktop.json`。

## 一句话

**窗口链找得到、图标确实在显示，但当前会话（Low IL 沙箱进程）拿不到桌面图标的「名字+坐标」**：UIA 返回 0 个子节点、LVM 消息被 UIPI 拦成 0、跨进程开内存被拒。名字有替代（Shell 命名空间 152 项），坐标只能靠 Medium IL 进程或视觉。

## 1. 窗口链（实测，2026-11-26 19:5x）

| 层 | hwnd | 类名 | 窗口标题 | 矩形（屏幕物理像素） | 可见 |
|---|---|---|---|---|---|
| 桌面根 | 66016 | `Progman` | Program Manager | 0,0,1707×960 | ✓ |
| 图标容器 | 66026 | `SHELLDLL_DefView` | — | 0,0,1707×960 | ✓ |
| 图标列表 | 66028 | `SysListView32` | **FolderView** | 0,0,1707×960 | ✓ |
| （列头） | 66040 | `SysHeader32` | — | 0,0,0×0 | ✗ |

- `WindowFromPoint(20,20)`、`(20,90)`、`(20,160)` 三点全部命中 **66028**，父窗口 66026 —— 图标像素确实画在这个 SysListView32 上，不是别的窗口。
- 另有一个 `WorkerW` 子窗（131534，1707×960）和顶层一堆 WorkerW，但都只有 135×37 或 0×0，不是图标容器。
- 桌面命名空间（`Shell.Application.Namespace(0)`）**152 项**，路径 `D:\桌面`。

## 2. 图标确实在显示（与「列表为空」的假象）

19:28 的基准截图 `训练\ui-detect\resolve-bench\shots\screen_20261126_1928.png` 里有 5 个桌面图标，坐标成规律网格：

| id | 名字 | 矩形 | 行距 |
|---|---|---|---|
| t070 | 此电脑 | 12,12,44,44 | — |
| t071 | Excel | 12,82,44,44 | +70 |
| t072 | games | 12,152,44,44 | +70 |
| t073 | tools | 12,222,44,44 | +70 |
| t074 | 微信 | 10,292,44,44 | +70 |

所以 `LVM_GETITEMCOUNT` 返回的 **0 是假的**，下面第 3 节解释。

## 3. 三条取名/取坐标的路，各自卡在哪

| 路 | 实测结果 | 卡点 |
|---|---|---|
| UIA（`uiautomation`） | `Progman` 子节点 **0**（32.5ms）、`DefView` 子节点 **0**（0.31ms）、`SysListView32` 子节点 **0**（0.41ms）；连 `GetRootControl().GetChildren()` 都是 **0** | UIA 跨进程 COM 在 Low IL 下拿不到 Medium 应用的 provider；窗口自身属性还能读（Name=Program Manager/FolderView） |
| LVM（`SendMessage` 到 SysListView32） | `LVM_GETITEMCOUNT → 0`、`LVM_GETHEADER → 0`；而 `WM_GETTEXT → 'FolderView'`（10 字符）、`WM_NULL → 0` | **UIPI**：本进程 Low IL，explorer 在 Medium；≥ `WM_USER`(0x400) 的消息被过滤，返回 0 —— 不是列表空，是消息没送到 |
| LVM 远程缓冲（`LVM_GETITEMTEXT/RECT/POSITION`） | `OpenProcess(0x438/0x400/0x410)` 全部 **拒绝 err=5**；只有 `0x1000`（QUERY_LIMITED）能拿到句柄 | Low IL 不能对 Medium 进程用 VM_OPERATION/VM_READ/VM_WRITE；经典「在 explorer 里分配缓冲区」这条路整条不通 |
| Shell 命名空间（COM） | 152 项，可枚举名字 | 只给名字，**不给屏幕坐标**；且枚举顺序是文件系统序，不等于显示顺序 |

根因一条：**本会话的 agent python 进程是 Low Mandatory Level**（`whoami /groups` → `Mandatory Label\Low Mandatory Level S-1-16-4096`）。Low→Medium 的三个后果同时成立：UIPI 消息过滤、进程内存拒绝、UIA 跨进程 provider 不可用。

## 4. 这解释了一个旧冲突，必须写死

`交接\脊髓-解析器v0-实现-20261126.md:147` 与 `脊髓-解析器v0.1-独立复测-20261126.md:10` 都记「UIA 在本机整体取不到节点，连桌面 Progman 都是 0 节点」；而 `脊髓-UIA覆盖勘察-20261125.md:34` 记 Progman 141 元素/139 有名/99%。**两份都对，差别是运行上下文**：11-25 的勘察跑在 Medium IL 会话，今天的探针跑在 Low IL 沙箱子会话（同 `脊髓-解析器v0.1-独立复测:11` 的「子会话沙盒数字不可用于结论」）。今后引用 UIA 覆盖率必须带 IL 限定语，否则会得出「桌面可命名/GUI 不可命名」两种相反结论。

## 5. 能做什么（给脊髓的落地建议）

1. **名字**：Shell 命名空间可枚举（152 项，秒级），做「桌面图标名册」够用；要中文语义名就取条目 `Name`。
2. **坐标**：只有两条路 —— ①在 **Medium IL 进程**（无沙箱的 python / 脊髓服务）里跑同一段 LVM 探针（`LVM_GETITEMRECT` + 远程缓冲，或 UIA 子树）；②视觉：截屏 + 模板/检测（已有 §15 的 46.7% 结果与「只做候选不自动点」边界）。网格推断（列 x≈12、行距 70）只能当**顺序已知**时的兜底，标注为推断。
3. **不点桌面**：这条是既有红线，`脊髓统.py:852` `DESKTOP_CLASSES` 与 `性质测试_脊髓.py:6,27`（P3「落在 Progman/WorkerW/Shell_TrayWnd 上的坐标必须拒绝」）已经把桌面列成永不可点区；本节的坐标能力只用于「报位置/做候选」，不改变这条。

## 6. 未做 / 不可外推

- 没在 Medium IL 下复测同一探针（我没有提权通道），所以「Medium IL 就能拿到名字+坐标」是**推断**，未实测。
- 没验证 explorer 进程的具体 IL（Low IL 读不到它 token），「explorer=Medium」是由 UIPI 行为反推的。
- 只有 5 个可见图标的截图坐标；152 项命名空间里其余 147 项没有屏幕坐标证据。
- 没起 GUI、没点屏、没改「显示桌面图标」设置。

如果她说这不对，最可能是：**我把 Low IL 当成全局约束**——她的主会话/服务可能是 Medium IL，那里 UIA 与 LVM 都正常，本节结论只该约束「沙箱子会话」。

## Lead 复核（生产 Medium IL，2026-11-26 20:0x）：结论要改

本报告的核心判断「拿不到桌面图标名字与坐标，根因 Low IL」只在**子 agent 沙箱内**成立。生产 shell 的 Mandatory Level 是 **Medium（S-1-16-8192）**，同一条路能走通：

- `python 目标.py resolve --window "Program Manager" --name 此电脑 --dry` → **ok=true**、source=uia、tier=L1、engine=uia-py、rect=[1,8,114,85]、type=ListItem、nodes_scanned=140、ms=522（uia 135 + uia_py 341）；why 明写「helper 扫 6 节点 0 命中，python 客户端精确命中 1 个」。
- 所以 Low IL 下 `LVM_GETITEMCOUNT`=0、`OpenProcess` err=5 是 UIPI 拦 ≥WM_USER 消息的假象——这一点报告里判断对了，只是不该外推成「本机拿不到」。

### 顺带修掉的真 bug（与 IL 无关）

`目标.py pick_window` 的标题模糊匹配：传 `--window 桌面` 会先撞上「dsh-pet 桌宠（桌面模式）」，于是解析器一直在对着桌宠窗口找「此电脑」。已加别名：桌面 / desktop / 程序管理器 → `Program Manager`（备份 `目标.py.bak-before-desktopalias-20261126`）。修完 `resolve0 --window 桌面` 才能落到 Progman(hwnd 66016)。

### 还没解决的

`resolve0` 的 structure 探针只有 helper 路，helper 在 Progman 返回 0 节点 → 只剩 yolo → refuse/vision_only。已派 t31 给它补 python UIA 客户端回退。回放基准（t30）与这条互不影响。
