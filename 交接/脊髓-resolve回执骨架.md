# 脊髓：`resolve()` 回执的骨架

> 2026-12-14 立（债 `locate-resolve-mega-function` 的残差「30 次 `_json` 的键集互不相同」）。
> 数据来源：ast 解析 `目标.py` 里 `resolve()` 的全部 `_json(...)` 出口，逐个取出键名统计。**这不是规范，是现状快照**——改出口时按这张表判断「这个键是骨架还是附加」。

## 一、共同键（30 个出口里 ≥80% 出现）

| 键 | 出现 | 含义 |
|---|---|---|
| `ok` | **30/30** | 这次定位成没成 |
| `why` | 28 | 人读的一句话原因（失败时必有，成功时常省略） |
| `next` | 28 | 下一步建议（给 agent 读的动作提示） |
| `source` | 26 | 哪一路给的答案：`uia`/`web`/`rect`/`text`/`win32`/`template`/`ocr`/`vision`/`trace` |
| `tier` | 26 | 层级，见 `交接\脊髓-回执字段-tier.md` |
| `ms` | 26 | 本层耗时（毫秒） |

**这六个就是骨架。** 其余全部是某一类出口才有的附加。

## 二、两套模板（按 `ok` 分）

**失败出口（`ok:false`）**：`{ok, why, next, source, tier, ms}` + 可选 `reason`（机器可判的码，如 `no_effect`/`template_low_score`/`STOP`）、`diag`（层级诊断）。

**成功出口（`ok:true`）**：`{ok, source, tier, ms}` + 几何 `rect`/`box`/`center`/`at`（四者写法不同，见下）+ `by`（哪种手段：`uia`/`tpl`/`text`/`web`）+ 可选 `score`（模板/相似度）、`exact`（精确余量）。

**几何字段的三种写法（同一个东西，三个名字）**：
- `rect = [l, t, w, h]`（UIA/CDP 路）
- `box = [l, t, w, h]`（模板路）
- `center = [x, y]`（OCR/视觉路，只有中心点）

`目标.hit_keys()` 是「缺哪个补哪个」的唯一实现（12-14 加），读的一方用 `.get("rect") or .get("box")` 之外，建议直接调它。

## 三、三类诊断附加（出现 1-2 次，别当骨架读）

| 前缀 | 键 | 什么时候有 |
|---|---|---|
| `anchor_*` | `anchor_rect`/`anchor_name`/`anchor_type`/`anchor_class`/`anchor_how`/`anchor_strength`/`anchor_candidates`/`anchor_exact`/`anchor` | 「按锚点定位」那一路才填（相对某控件的位置） |
| `text_*` | `text_chars`/`text_matches`/`text_node`/`range_text` | 文本层命中时填（字符数、命中次数、DOM 节点） |
| `glyph_*` | `glyph_rect`/`glyph_trusted` | 字形层（OCR 单字可信度）才填 |

另有 20 个零散键（`selector`/`viewport_diag`/`stages`/`via`/`depth`/`warn`/`hits`/`n_hits`/`tpl`/`tpl_hint`/`tag`/`action`/`clickable`/`auto_picked`/`retries`/`how`/`cls`/`state`/`name`），每个只在 1-2 个出口出现，**不要去「统一」它们**——它们各自回答的是那一路独有的问题。

## 四、`_ensure_receipt` 统一补的键（不在上面 30 个出口的实参里）

`_json()` 在打印前会调 `_ensure_receipt(d)`，给每个回执**补**一批键。2026-12-14 实测（两次 `_json` 调用后统计 `shape_stats()`），被补出来的是这 8 个：

`complete` / `contract` / `degrade_why` / `degraded` / `layer` / `layer_ms` / `route` / `state`

**所以读一个真实回执时，键数 = 6 骨架 + 出口自己写的附加 + 这 8 个统一补的**。上面第三节说的「33 个附加」只是**出口实参里写的**，不含这 8 个。

## 五、读回执的三条经验

1. **先看 `ok`，再看 `tier`，最后才看附加键**。附加键是诊断，不是结论。
2. **`why` 是给人读的，`reason` 才是给程序判的**。`why` 措辞会改，`reason` 是稳定码（改它要连测试一起改）。
3. **`ms` 是这一层的耗时**，不是整条链的；整链耗时在 `resolve()` 自己的回执外层（若有）。
