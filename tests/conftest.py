# -*- coding: utf-8 -*-
"""会话级夹具：整个测试只起一次服务，用完确认它干净退出（退出码 0 = 关停走的正规路径）。

外加一条全局兜底（复审 C1，2026-12-07）：升级用例会在各自临时根里拉起 `spine serve`
（前端还会再拉一个 `spine._inner`）。测试跑完必须**一个都不剩** —— 否则 logs/<ver>.log
一直被告着，下一次跑连 basetemp 都清不掉（WinError 32）。这里只扫本次测试登记过的根
（`_kit.note_root`），8811/8812 与任何非本测试进程都不碰。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

import _kit
from _kit import Serve


def pytest_configure(config) -> None:
    """系统 TEMP 不可写时，``tempfile.gettempdir()`` 会退回 cwd —— pytest 就把
    ``pytest-of-*`` 建进仓库根，`test_04_leaks` 会把迁移回执 ``schema.json`` 里的
    sha256 当成泄漏（2026-12-07 实测）。这里把临时根挪到工作区的 ``.tmp`` 下。
    """
    repo = Path(__file__).resolve().parents[1]
    root = Path(tempfile.gettempdir()).resolve()
    if root == repo or repo in root.parents:
        base = repo.parents[1] / ".tmp" / "pytest-base"
        base.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(base)


@pytest.fixture(scope="session", autouse=True)
def _no_orphans():
    """会话收尾：本次测试起过的后端/前端一个都不许活下来（按端口登记，只关自己的）。"""
    yield
    left = _kit.sweep_all()
    assert not left, "本次测试留下了 %d 个未退出的后端/前端：%r" % (len(left), left)


@pytest.fixture(scope="session")
def serve():
    s = Serve().start()
    try:
        yield s
    finally:
        code = s.stop()
        assert code == 0, "serve 没干净退出，退出码 %r" % (code,)
