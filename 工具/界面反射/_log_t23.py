# -*- coding: utf-8 -*-
"""把 t23 那条追加进 交接\\脊髓-变更日志.md（用 python 写，避开 pwsh here-string 吃反引号/转义）。"""
import io
import os

LOG = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"

ENTRY = """
## 2026-12-01.20 — 三处话不准收尾：说清留空的是哪一项、阈值写原始值、steps 形状统一（t23）

- **改了什么**：① 尺寸闸两条拒绝语的 `why` 从「verdict 留空」改成「verdict 给 image_rect_mismatch、trusted 留空：这是「没算」，不是「算出来不信任」」（事实是 verdict 有值、留空的是 trusted）；比例那条另起一句写「放大 N× 超过 8 倍的线」（原来比例一致但放大超 8 倍也套用「横竖缩放差」的句子）。② 百分比 `%.0f` → `%.2f`，8.125% 不再印成「8%」——阈值线就是 8%，取整会让人以为没超。③ 新增 `_steps_info(v)` 把 steps 的两种形状（click 的 int / selfcheck·macro 的 list）统一成 `{"kind","n"}`；`_fold_receipt` 只要真省了步数就写 `steps_omitted` + `steps_kind`；`_receipt_wrap` 见到 `steps` 就补 `steps_kind`；`cmd_selfcheck` brief 分支原来 `len(d.get("steps") or [])` 遇 int 会 TypeError，改走 `_steps_info`；折叠白名单补 `steps_omitted`/`steps_kind`（顺手修了 selfcheck 自己算好的步数一直被折掉）。
- **为什么**：t22 复验三条不挡判据但「话不准」的建议——今晚一整晚治的就是回执说假话，最后一处不留。
- **实测**：`image_rect_mismatch` 两条 why 原文见文档；7.5%（图 240×148 → rect 240×160）仍放行 `scaled{1.0,1.0811}`。steps：int 3 → `steps_omitted:3 steps_kind:"count"`；list 2 项 1 失败 → `2 / "list" / failed_steps:["b"]`；同一条 click 回执改前 `steps_kind:null, steps_omitted:null`（30 步被折掉不说）→ 改后 `30 / "count"`；`spine selfcheck --brief` 改前无此字段 → 改后 `steps_omitted:3 steps_kind:"list"`。
- **补一枪（外部浮层压住变化区，尺寸闸前/后逐字段对照）**：verdict `foreign`/`foreign`、trusted `false`/`false`、points `127`/`127`、foreign_pts `12`/`12`、hit_rate `0.906`/`0.906`、owners `[target_child Static ×115, foreign TkChild pid12096 ×12]` 逐字段相同 ⇒ 尺寸闸没偷偷改 foreign 的判法。
- **备份**：脊髓统.py.bak-t23-20261202-021558；补丁 `_patch_t23.py`（A–F 六处，可重放）。
- **文档**：交接\\团队\\spine-hardening-t23-收尾三处措辞.md。
- **坑**：靶窗与浮层都 `-topmost` 时，靶窗一 `lift()` 就把浮层压下去，现场消失、回执变成 `trusted / 127 点全 target_child`，跟「浮层没起来」长得一样；测试脚本与夹具读的 toggle 文件必须是同一个路径，否则靶窗一动没动，唯一变化的像素是浮层自己的动画。
- **局限**：`why` 里的「8%」是硬编码文案，阈值在 `_err > 0.08` / `max(_sx,_sy) > 8.0` 两处，改阈值要同步改文案；尺寸闸只比宽高、不比内容（t21 已知）。
"""

src = io.open(LOG, encoding="utf-8").read()
if "2026-12-01.20" in src:
    print("already there, skip")
else:
    io.open(LOG, "a", encoding="utf-8").write(ENTRY)
    src2 = io.open(LOG, encoding="utf-8").read()
    print("appended, %d -> %d bytes" % (len(src.encode("utf-8")), len(src2.encode("utf-8"))))
