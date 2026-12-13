# 生成物，勿手改；源=工具/界面反射/回执状态.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""回执状态词表——**两层，别混用**（2026-12-14，债 core-spine-py-state-vocab-drift）。

`脊髓统.RECEIPT_STATES`（动词层）与 `序列.py` / `脊髓.py` 的状态元组（序列/一句话入口层）
以前各写一份，看着像「同一份抄两遍」，其实**不是同一套词汇**：

· 动词层有 `no_effect` / `refused` / `repeat_blocked` / `sent_unverified` / `partial` / `send_failed`，
  没有 `failed` / `unverified`；
· 序列层有 `failed` / `unverified`，没有动词层那六个。

所以**不是子集关系**，也不能互相校验：拿动词层表去验序列回执，`failed` 会被当成未知值。
这里把两份原样收成常量（值一个不改，行为不变），各层 import 自己那一份；
`ALL_STATES` 只给「要同时认两层」的汇总场景用，别拿它当某一层的校验表。
"""

VERB_STATES = ("ok", "no_effect", "refused", "repeat_blocked",
               "sent_unverified", "partial", "send_failed")

SEQUENCE_STATES = ("ok", "failed", "unverified")

ALL_STATES = tuple(dict.fromkeys(VERB_STATES + SEQUENCE_STATES))
