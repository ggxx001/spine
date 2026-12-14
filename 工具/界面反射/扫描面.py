# -*- coding: utf-8 -*-
"""扫描面.py —— 静态档共用的「扫什么、不扫什么」。

为什么要它（2026-12-13 债 tst-static-scan-skipdirs-divergent）
-------------------------------------------------------------
同一个仓原来有两份排除表，各写一份、各漏一处：

* ``测试_动作通道收口.py`` 的 SKIP_DIRS 有 10 项——排了 ``.rollback``/``_tmp``，但没排
  ``plugin-backups``/``_归档``，于是历史副本被当成现行代码数了一遍（copies 计数虚高）。
* ``测试_闸门结构.py`` 的 SKIP_DIRS 有 18 项——排了 ``_归档``/``_bak``，但漏了 ``.rollback``
  与 ``.agents``，于是 23 份整文件快照进了样本：``_run_motor_raw`` 命中数 2 → 58，
  「只出现在脊髓统.py」变成一份 29 条的快照清单（债 locate-gate-test-parser-self-bug）。

一个仓两套口径，改了一边另一边不会跟着动。所以抽成一份，两边 import 同一个对象；
要新增排除项，改这里一处，两份档同时生效。

判据约定
--------
1. 目录名在 ``SKIP_DIRS`` 里 → 整棵剪掉（快照 / 依赖 / 缓存 / 素材产物）。
2. 相对路径命中 ``SKIP_REL`` 前缀 → 剪掉（导出件 / 发行副本，源码在别处另有一份正本）。
3. 文件名命中 ``SKIP_SUFFIX`` / ``SKIP_PREFIX`` → 跳过（.bak/.orig/.pyc 等编辑器与备份产物）。
4. 其余 ``.py`` 一律进来。要再排某个文件，调用方传 ``skip_names`` / ``skip_prefixes``
   （那是**样本口径**，不是扫描面口径），别改这张表。

2026-12-13 实测（D:\\嘎嘎大鱼 全仓）：本表生效前 20623 个 .py / 140s，
生效后 3702 个 .py / 15s；`.rollback` 19644 个文件、`.tmp` 26286 个、`temp` 11390 个、
`.superworker` 19046 个——不排掉，判据就是在快照堆里找信号。
"""
import os

# ── 整棵剪掉的目录名（按 basename，大小写敏感）──────────────────────────────────
SKIP_DIRS = frozenset({
    # 版本控制 / 依赖 / 缓存
    ".git", "__pycache__", "node_modules", ".venv", "venv", "site-packages",
    ".idea", ".vscode",
    # 快照与工作区副本：这些是「某一天的整份拷贝」，不是现行代码
    ".rollback", ".agents", ".superworker", "plugin-backups", "_bak", "_归档",
    # 临时目录：DSH / superworker / pytest 的中间产物
    ".tmp", "_tmp", "temp",
    # 素材与成片：没有源码判据，扫进来只是拖慢
    "models", "素材", "成片", "eye-test",
})

# ── 相对路径前缀（正斜杠比较）：导出件 / 发行副本，正本在仓内另有一份 ─────────────
SKIP_REL = (
    "开源/spine",
    "插件/dsh-spine",
)

# ── 备份文件的形状 ─────────────────────────────────────────────────────────────
SKIP_SUFFIX = (".bak", ".orig", ".pyc", ".pyo")
SKIP_PREFIX = (".bak-", "~$")

# 每条排除都留一句为什么：这张表是判据的一部分，理由不写就没人敢删。
SKIP_WHY = {
    ".rollback": "本仓整文件快照（工具\\界面反射 下 19644 个文件），历史版本不是现行代码",
    ".agents": "DSH agent worktree 的整树副本，同一份源码的另一份拷贝",
    ".superworker": "superworker 的节点/工作树（19046 个文件），含 temp 与嵌套 .superworker",
    "plugin-backups": "插件日备份快照",
    "_bak": "手工备份目录",
    "_归档": "历史归档（工具\\_归档 281 个文件），不算运行面",
    ".tmp": "临时区（26286 个文件），含 base_/svcev 两份整树拷贝",
    "_tmp": "临时区（脚本自己写的中间产物）",
    "temp": "临时区（11390 个文件）",
    "eye-test": "独立产品的测试目录，不是脊髓运行面",
}


def is_skip_file(name):
    """文件名本身该不该跳过（备份/编译产物）。"""
    low = name.lower()
    if low.endswith(SKIP_SUFFIX):
        return True
    return any(low.startswith(p) for p in SKIP_PREFIX)


def hit_skip_rel(rel_dir):
    for p in SKIP_REL:
        if rel_dir == p or rel_dir.startswith(p + "/"):
            return True
    return False


def iter_py_files(root, skip_names=(), skip_prefixes=()):
    """遍历 root 下所有「该扫」的 .py，yield (dirpath, filename, fullpath, rel)。

    rel 一律用正斜杠，和两份档现有的 rel 口径一致。
    skip_names / skip_prefixes 是**样本口径**（这个档不拿它当判据样本），不是扫描面口径。
    """
    root = os.path.abspath(root)
    names = frozenset(skip_names or ())
    prefixes = tuple(skip_prefixes or ())
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        if rel_dir != "." and hit_skip_rel(rel_dir):
            dirnames[:] = []
            continue
        for fn in sorted(filenames):
            if not fn.endswith(".py") or is_skip_file(fn):
                continue
            if fn in names or (prefixes and fn.startswith(prefixes)):
                continue
            full = os.path.join(dirpath, fn)
            yield dirpath, fn, full, os.path.relpath(full, root).replace("\\", "/")


def token_bytes(tokens):
    """把 token 列表转成小写字节形态，供 may_contain 做子串粗筛。"""
    return tuple(t.encode("utf-8").lower() for t in tokens)


def may_contain(data, tokens_b):
    """字节粗筛：data 里是否出现任一 token（小写比较）。"""
    return any(t in data for t in tokens_b)


def describe():
    """给人看的一行摘要（自检/日志用）。"""
    return "SKIP_DIRS=%d 项 / SKIP_REL=%d 项 / 后缀=%s" % (
        len(SKIP_DIRS), len(SKIP_REL), "/".join(SKIP_SUFFIX))


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    n = 0
    for _d, _f, _full, _rel in iter_py_files(root):
        n += 1
    print(describe())
    print("扫描面: %d 个 .py（root=%s）" % (n, root))
