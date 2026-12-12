# -*- coding: utf-8 -*-
"""不变量 4：包里不许出现她的本机痕迹与疑似密钥。

开源包的判据不是「我觉得没漏」，而是「扫出来 0 条」。这条测试挂掉时，报的是
文件 + 行号 + 命中片段，改起来不用猜。
"""
from __future__ import annotations

import re

from _kit import ROOT

# 她的绝对路径 / 她的历史 token 文件名 / 疑似密钥的写法
FORBIDDEN_LITERALS = [
    "D:\\嘎嘎大鱼",
    "D:/嘎嘎大鱼",
    "C:\\Users\\28579",
    "C:/Users/28579",
    "spine-token",
    "服务token",
    "服务令牌",
]

PATTERNS = {
    "疑似赋值型密钥": re.compile(r"""(?i)\b(secret|passwd|password|api[_-]?key|access[_-]?key)\b\s*=\s*["'][^"'\s]{8,}["']"""),
    "Bearer 令牌": re.compile(r"""(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}"""),
    "长十六进制串": re.compile(r"""\b[0-9a-f]{40,}\b"""),
}

TEXT_EXT = {".py", ".toml", ".md", ".json", ".txt", ".cfg", ".ini", ".ps1"}
SKIP_DIRS = {"_v0快照", ".git", "__pycache__", "build", "dist", ".pytest_cache", "*.egg-info"}
# 射程 = 「会跟着 pip 包发出去的东西」：spine/**、examples/**、pyproject/README/LICENSE/MANIFEST。
# docs/ 里写的是**本仓迁移方案**（要引用她本机的真实路径给人照着做），它不进 wheel，
# 所以不计入泄漏；这条口径写在 `python -m build` 的产物之外，报告里也这么写。
SKIP_TOP = {"docs"}


def iter_files():
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if rel.parts and rel.parts[0] in SKIP_TOP:
            continue
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts):
            continue
        if p.suffix.lower() in TEXT_EXT or p.name in ("LICENSE",):
            yield p


def scan() -> list[dict]:
    hits = []
    for p in iter_files():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        rel = p.relative_to(ROOT).as_posix()
        if rel == "tests/test_04_leaks.py":
            # 本文件自己就写着这些禁忌串（FORBIDDEN_LITERALS），扫自己必然命中
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for lit in FORBIDDEN_LITERALS:
                if lit in line:
                    hits.append({"file": rel, "line": i, "why": "本机痕迹 %r" % lit, "text": line.strip()[:120]})
            for name, pat in PATTERNS.items():
                # MANIFEST 里合法存在 sha256 长串，单独放过（那是内容指纹，不是密钥）
                if name == "长十六进制串" and rel == "MANIFEST.json":
                    continue
                m = pat.search(line)
                if m:
                    hits.append({"file": rel, "line": i, "why": name, "text": line.strip()[:120]})
    return hits


def test_no_local_traces_or_secrets():
    hits = scan()
    assert not hits, "泄漏扫描命中 %d 条：\n%r" % (len(hits), hits[:10])


def test_scan_actually_covers_files():
    # 反向自检：扫描器必须真的走到了包内引擎文件，否则「0 条」可能只是没扫
    files = {p.relative_to(ROOT).as_posix() for p in iter_files()}
    assert "spine/cli.py" in files
    assert "spine/_engine/脊髓统.py" in files
    assert any(f.startswith("examples/") for f in files)
