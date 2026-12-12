# 脊髓 · B站投稿页 dry-run **复查**（剪辑线 2026-11-22 13:3x）

> 复查维修线 12:01 的三条改动。**依旧没有点提交、没有存草稿、没有发任何内容。**测试片 `_tmp\_drytest.mp4`（6KB/2s）只进了表单。

## 一、三条改动的验证

| 缺口 | 改动 | 验证结果 |
|---|---|---|
| 缺口 1 插件层截 DSH | 可显式 `--window` | ✅ **修好**。`脊髓统.py see --kind input_box --window 创作中心` 现在 `window: "创作中心(printwindow)"`、`offset: [186,480]`，截的是 Edge 了（此前是「交接维修线定位卡文档 — DeepSeek Harness」）。注：`candidates: []`、`ok:false` 是图像检测器在网页上找不到输入框，属正常局限——网页本来就该走 CDP。 |
| 缺口 2 find 假阳性 | 跨界面直接拒绝 | ✅ **修好**。`find --name 标题 --window 创作中心` → `ok:false`，why：「元素属于界面『交接维修线定位卡文档』，当前前台是『创作中心』——跨界面模板不比，已拒绝」。不再返回 `ok:true` + 假坐标。 |
| 缺口 3 window 与 page 没绑 | （本轮未改） | ❌ 仍在。`脊髓.py` 报 `window: 交接维修线定位卡文档 — DeepSeek Harness` 而 `page.url` 是投稿页——DSH 同为 `Chrome_WidgetWin_1`，还是靠「前台窗口 class + 最近 CDP 端口」配对的。 |
| 缺口 4 input 类漏检 | 文本并入 value/placeholder/aria-label 等 | ⚠️ **部分修好**（见下表，五个元素里两个能定位）。 |

## 二、五个关键元素的最新定位（`脊髓.py "看 X"`）

| 元素 | 结果 | 实际回执 |
|---|---|---|
| **标题输入框** | ✅ 能找到 | `ok:true`，`kind=input`、`at:[718,784]`、label「_drytest 请输入稿件标题」 |
| **标签输入框** | ✅ 能找到 | `ok:true`，`kind=input`、`at:[777,983]`、label「按回车键Enter创建标签」 |
| **添加封面** | ✅ 能找到 | `ok:true`，`kind=span`、`at:[446,580]` |
| **添加视频 / 添加分P** | ✅ 能找到 | `ok:true`，`kind=div`、`at:[523,229]` / `at:[296,283]` |
| **简介（.ql-editor）** | ❌ 只找到标签 | `看 简介` → 唯一候选是 `div at:[299,1195] label='简介'`；`看 编辑` → not_found。**contenteditable 没进候选**（它没有 value/placeholder，文本靠 innerText，但候选似乎只取可点叶子） |
| **分区下拉** | ❌ 只找到标签 | `看 分区` → `div at:[299,910] label='* 分区'`；下拉控件（`.select-controller`，无文本）没进候选 |
| **文件框 `input[type=file]`** | ❌ 没进候选 | `看 文件` / `看 上传视频` 都 `not_found`，`available` 里也没有带 `file_input:true` 的项。**推测它尺寸为 0 或被 display:none 隐藏，仍被 visible/尺寸过滤**——你改的「不再被尺寸过滤」可能只放开了尺寸，没放开 `visible` |

## 三、剩余三条（按重要性）

1. **`input[type=file]`**（最要紧）：投稿第一步就是喂文件，CDP 的 `setInputFiles` 需要一个 file input 句柄。建议对 `input[type=file]` 单独放宽：不看尺寸/可见性，只要 DOM 里有就收集，label 用 `accept` + 兄弟文本拼（B站这个的 accept 是 `.mp4,.flv,…` 一长串，很容易识别）。
2. **`[contenteditable]` / `.ql-editor`**：简介框。它没有 value，`innerText` 是空的（未输入时），所以「文本匹配」永远匹配不到。建议对 contenteditable 一律收集，label 用 `role=textbox` + 附近 label 文本（B站这块上面有「简介」二字）。
3. **无文本的可点控件**（分区下拉 `.select-controller`）：建议按 class 白名单补几条常见形态（`select-controller`/`bcc-select`/`ant-select`/`semi-select`），label 用「最近的 label 文本 + 控件类型」。

## 四、结论

**从「一个都用不了」到「五个里两个能用（标题、标签）」**——方向对了。但离「按真实流程走完一遍投稿」还差三个：文件框、简介、分区。这三个的共同点是**都没有可匹配的文本**（file 无文本、contenteditable 空、下拉无文本），所以按文本匹配这条路注定覆盖不到，得按元素类型/class 补。

## 五、现场

- 测试片只进了表单，**没提交、没存草稿**（复查时也确认过草稿箱里仍只有 11-05 那条旧草稿）。
- 没动任何既有稿件、没动账号设置。