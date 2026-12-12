# -*- coding: utf-8 -*-
"""不变量 6：示例的退出码 == 文档里承诺的退出码。

2026-12-06 复审 C1 的根因：README 写「示例全跑通 rc=0」，但 02/03 的 `--live` 实测 rc=1
（引擎验收关在 web 回读证据缺失时判红，而页面标记其实已经变了）。文档与行为就这么漂了一天。

这条测试把 `examples/README.md` 的「退出码承诺」块当成契约：
- 解析 `DEFAULT <脚本> = <退出码>` / `LIVE <脚本> = <退出码>` 两列；
- 逐条真跑，退出码必须与承诺一致；
- 承诺非 0 的 `--live` 还要在输出里看到「动作已生效（页面标记变了…），失败在引擎验收关」和
  why 原文——「红在引擎证据关」这句话必须是示例自己说出来的，不能靠读文档的人猜。

引擎哪天把验收关修绿了，02/03 的实测值会变成 0，这条测试就会红——那是要同步改文档的信号，
不是把断言放宽的理由。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

import pytest

from _kit import ROOT

CASE_RE = re.compile(r"^(DEFAULT|LIVE)\s+(\S+\.py)\s*=\s*(-?\d+)\s*$", re.M)
README = ROOT / "examples" / "README.md"


def promises() -> list[tuple[str, str, int]]:
    text = README.read_text(encoding="utf-8")
    cases = [(m.group(1), m.group(2), int(m.group(3))) for m in CASE_RE.finditer(text)]
    assert cases, "examples/README.md 里没找到「退出码承诺」块（DEFAULT/LIVE <脚本> = <码>）"
    return cases


def _run(script: str, live: bool, timeout: float = 180.0) -> tuple[int, str]:
    args = [sys.executable, str(ROOT / "examples" / script)]
    if live:
        args.append("--live")
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)  # 与示例自己的口径一致：只跑装好的那个 spine
    p = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def test_every_example_has_a_default_promise():
    listed = {script for mode, script, _ in promises() if mode == "DEFAULT"}
    on_disk = {p.name for p in (ROOT / "examples").glob("[0-9]*.py")}
    assert on_disk - listed == set(), "这些示例没有 DEFAULT 退出码承诺：%r" % (sorted(on_disk - listed),)
    assert listed - on_disk == set(), "README 承诺了不存在的示例：%r" % (sorted(listed - on_disk),)


@pytest.mark.slow
@pytest.mark.parametrize("mode,script,expected", promises(),
                         ids=["%s-%s" % (m, s) for m, s, _ in promises()])
def test_documented_exit_code_matches_measured(mode, script, expected):
    rc, out = _run(script, mode == "LIVE")
    if rc == 2:
        pytest.skip("缺前置（rc=2，通常是没有 Edge）：%s" % (out.strip().splitlines() or ["<空输出>"])[-1][:200])
    if expected == 0:
        assert rc == 0, "文档承诺 %s %s = 0，实测 rc=%d。默认形态的 0 是保证项，先修示例。输出尾部：\n%s" % (
            mode, script, rc, out[-1500:])
        return
    assert rc == expected, (
        "文档承诺 %s %s = %d，实测 rc=%d——文档与行为漂了。"
        "要么引擎验收关变绿后同步改 examples/README 承诺块与 README，要么修示例；不许只改一边。"
        "输出尾部：\n%s" % (mode, script, expected, rc, out[-1500:]))
    # 红在引擎证据关，必须示例自己喊出来
    assert "动作已生效（页面标记变了" in out, "判红的 --live 没打「动作已生效（页面标记变了…）」这一行：\n%s" % out[-1500:]
    assert "失败在引擎验收关" in out, "判红的 --live 没打「失败在引擎验收关」：\n%s" % out[-1500:]
    why = [ln for ln in out.splitlines() if "引擎 why 原文：" in ln]
    assert why, "判红的 --live 没给引擎 why 原文：\n%s" % out[-1500:]
    assert len(why[0].split("引擎 why 原文：", 1)[1].strip()) > 10, "why 原文是空的：%r" % why[0]
