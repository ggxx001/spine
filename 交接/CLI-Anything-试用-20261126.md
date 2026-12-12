# CLI-Anything / CLI-Hub 试用记录（2026-11-26）

起因：她两次发 https://b23.tv/w7Diq7v（BV1o5yyz2ETj《一句命令，AI操控任何软件》），说「你看着弄吧，看看有没有更好的办法啥的，自己方便就行」。

## 一、它是什么
- 仓库 HKUDS/CLI-Anything（港大，Apache 2.0，65,666 星，arXiv:2606.03854）。不是点界面，是**给每个软件生成一个命令行工具**：读代码/接口 → 设计 CLI → 实现 → 测试 → SKILL.md → `pip install cli-anything-<软件>`。
- 配 CLI-Hub（`pip install cli-anything-hub`）装社区现成件；本机装到 0.4.1，目录里 **103 个 CLI**（79 harness + 24 public）。
- 关键前提：底层必须调真软件（Blender 真渲染、LibreOffice 真出 PDF、Audacity 走 sox）。README 明写「别用 Pillow 替 GIMP」。

## 二、装法与两个坑（下次照抄）
1. `python -m pip install --user -q cli-anything-hub`（脚本落在 `C:\Users\28579\AppData\Roaming\Python\Python311\Scripts`，**不在 PATH**，要先加）。
2. `cli-hub install comfyui` 失败两次：
   - `UnicodeDecodeError: 'gbk' codec can't decode` → cli-hub 用默认编码读子进程输出；解决＝设 `$env:PYTHONUTF8='1'`。
   - `git clone ... exit code 128 / Failed to connect to github.com port 443` → 这台机器 **git 走不通 github.com**，但 codeload 通。解决＝`curl -sL https://codeload.github.com/HKUDS/CLI-Anything/tar.gz/refs/heads/main -o repo.tgz`（49,964,921 B 字节，49964921 B），`tar -xzf`，再 `pip install --user <repo>\<软件>\agent-harness`。

## 三、实测（真跑通，不是只装）
- `cli-anything-comfyui system stats` / `models checkpoints`（2 个：Counterfeit-V3.0_fp16、v1-5-pruned-emaonly-fp16）/ `queue status` 全部正常。
- 端到端出图：手写 SD1.5 API 格式工作流（512×512、12 步、seed 20261126、euler/normal）→ `queue prompt -w wf_sd15.json` 拿到 prompt_id 114edbb2-f0d9-4b4d-9066-8bebc7523977 → **13 秒**出图 → `images download-all --prompt-id … --output-dir …` 落盘 `cli-test_00001_.png`（344,296 B，512×512，内容正常：夜空+跃出的鲸）。
- `cli-anything-obs-studio --help` 正常：它编的是 OBS **场景集合 JSON**（scene/source/filter/transition/output），不是活体控制。本机 OBS 已装在 `C:\Program Files\obs-studio`。

## 四、它自己的 bug（用之前要知道）
- `system info` 打的是 `GET /`，ComfyUI 根路径返 HTML → `Expecting value: line 1 column 1` 报错。正确的是 `system stats`（打 /system_stats）。
- `workflow list` 把**当前目录下任何 *.json** 当工作流列出来（`_tmp_eth_main.tex.json`、`plugin-machine-state.json` 都进了列表），别拿它当工作流库。
- 参数名是 `--output-dir` 不是 `--output`（报错提示倒是对的）。

## 五、和我们六条线的关系（结论）
- **不替换主链**：video-creation 矩阵 preflight 结果 16/19 能力覆盖，但覆盖项几乎都是我们已经有的（ffmpeg、yt-dlp、faster-whisper、ASS+ffmpeg、sox）；缺的是付费 API（Veo/Kling/ElevenLabs/Suno）或没装的软件（melt/kdenlive/shotcut/gimp/krita/inkscape）。
- **GUI-only 软件它没有**：`cli-hub search` 查 photoshop / premiere / jianying / wechat / thunder / stock **全部 0 结果**。所以微信、同花顺、剪映、PS、DSH 自己仍只能靠脊髓（UIA/视觉层）。两者互补，不是替代。
- **可以直接用起来的**：① `cli-anything-comfyui`——任意工作流 JSON + 队列/模型/取图，比 DSH 的 qwen-paint 插件少一层壳，适合我从命令行批量出图；② `cli-anything-obs-studio`——离线编场景集合，录屏/录课前置配置可以脚本化。

## 六、值得抄进脊髓的三条判据（HARNESS.md）
1. **导出 exit 0 ≠ 成功**：要验 magic bytes / 结构 / 像素 / RMS / 时长。脊髓现在的「点完回读」正是这条，但缺产物级校验。
2. **必须调真软件**，别用模拟件自证（对应我们「合成色块 90/90 不能当真实成功率」那条教训）。
3. **滤镜/参数翻译会静默丢效果**（MLT→ffmpeg 重复滤镜）；对应脊髓「工具参数对了但目标错窗口」这类静默错。

## 七、回退
```
python -m pip uninstall -y cli-anything-hub cli-anything-comfyui cli-anything-obs-studio
cmd /c rmdir /s /q D:\嘎嘎大鱼\_tmp\cli-anything
```
仓库源码留着不删也没事（`D:\嘎嘎大鱼\_tmp\cli-anything\CLI-Anything-main`，解包 300MB 左右），其它 harness 可以从这里直接本地装。

## 八、如果她说这不对，最可能是
她要的不是「多一个 CLI 玩具」，而是「脊髓能不能也像视频里那样一句命令操作软件」——那要答的是脊髓的调用形态（一句话接口、可被别的 agent 调），不是这批现成件。