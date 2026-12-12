# -*- coding: utf-8 -*-
"""往变更日志追加 2026-12-01.19（t21）。用 python 写，避开 pwsh here-string 吃转义的老坑。"""
import io
import os

P = r"D:\嘎嘎大鱼\交接\脊髓-变更日志.md"
TXT = """
## 2026-12-01.19 — 尺寸对不上先判、折叠保结论字段、不可见父窗留痕（t21）

- **改了什么**：`_pixel_area_verdict` 在估算样点之前先比「图 vs rect」尺寸——差 ≤1px 免缩放；图更小且横竖比例差 ≤8%、放大 ≤8 倍按缩略图映射并写 `scaled{from,to,sx,sy}`；图更大或比例离谱直接 `verdict:"image_rect_mismatch"`、`trusted:null`、不算；why 一律带「图 W×H、rect W×H、有没有缩放」。顺手修 y 方向误用 `sx` 的错位。`_fold_receipt` 新增 `_RECEIPT_CRITICAL` 白名单（verdict/trusted/points/note/pixel_area_trusted/owners/foreign_pts/truncated/scaled/…）永远留在摘要层，`keys_*` 全留，`steps_omitted` 只在真省了步骤时写。`_deepest_at` 遇到不可见窗不再静默跳过，盖住该点就返回 `reason:"hidden_parent"` 截断说明，结论退成 unknown。
- **为什么**：t20 复验踩出两个「回执照样说假话」的坑。① 喂整屏 2560×1440 的图 + 60 宽 rect，`sx=0.0234` 把采样点全压到左边缘，结论照样 `trusted` —— 坐标算错还理直气壮判可信；② 折叠把 `verdict`/`owners` 折没了、`steps_omitted:0` 还照写，读回执的人只看得到 ok:true。
- **实测**：整屏图 + 60 宽 rect，旧 `verdict:"trusted" points:123` → 新 `verdict:"image_rect_mismatch" image_size:[2560,1440] rect_size:[60,40]`；同 rect 换正确尺寸裁图，旧/新逐字段相同（`foreign` / 123 点 / 49 个 foreign_pts）；整窗缩略图路 rect 900×600 + 图 480×320 → `scaled{1.875,1.875}` 未被误挡。折叠：旧摘要缺 `verdict`/`owners`，新摘要齐；`steps` 空→不写 `steps_omitted`，有 2 步→`steps_omitted:2`。不可见父窗：`verdict:"unknown" trusted:null trunc{reason:"hidden_parent",at_hwnd:19531004}`，why「这一层 Windows 自己都不画，我按可见性判断到这儿就断了」。
- **回执变化**：多出 `size_note` / `scaled` / `image_size` / `rect_size`；`image_rect_mismatch` 是第 6 种不可判状态（前有 no_rect/bad_rect/no_target/no_image/no_change）。
- **备份**：脊髓统.py.bak-t21-20261202-0202；补丁 `_patch_t21.py`；验 `_测试_t21.py`。
- **文档**：交接\\团队\\spine-hardening-t21-尺寸与折叠.md。
- **局限**：只比宽高，两张不同区域但尺寸相同的图仍当同一块；`hidden_parent` 只在隐藏窗排最上层时出现；`_RECEIPT_CRITICAL` 是手维护名单，加新动词要记得添字段。
"""

s = io.open(P, encoding="utf-8").read()
if "2026-12-01.19" in s:
    print("已经追加过，跳过")
else:
    io.open(P, "w", encoding="utf-8", newline="\n").write(s.rstrip("\n") + "\n" + TXT)
    print("追加完成，长度 %d -> %d" % (len(s), os.path.getsize(P)))
