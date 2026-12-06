# -*- coding: utf-8 -*-
"""不变量 7：文档与代码、契约对齐（spec 判定 1/2/3/4/5）。

只锁不变量，不锁措辞、示例回执和行号：

1. `docs/api.md` 覆盖引擎的 40 个动词（每个一条 ``### `verb` `` 条目），并写明契约号与 state 七态；
2. `docs/排障.md` 五层（连接/识别/动作/权限/恢复）都在，且每层表格不少于 3 行；
3. 文档里出现的 ``spine <verb> …`` 命令：动词属于「引擎 40 + 包 3」，
   每个 ``--flag`` 能在 `spine/_engine/脊髓统.py` 或 `spine/cli.py` 里以字面量
   ``"--flag"`` 找到（抽不出命令形态的行跳过，不判红）；文档里任何
   ``examples\\<名>.py`` / ``python examples/…`` 引用，文件必须在 `examples/` 下真实存在；
4. 文档里没有她的本机痕迹，也没有凭据形态串（口径见下面 LEAK_ 注释）；
5. 四份文档与验收记录存在且非空，`上手.md` 里有一条可复制的点击命令。

为什么禁词是转义拼出来的：这个文件本身在仓库里（`tests/` 不进 docs 扫描面，但报告会引用它），
把字面量写死进来等于交付物自己带痕迹。
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
HANDOFF = ROOT.parents[1] / "\u4ea4\u63a5" / "\u810a\u9ad3-\u6587\u6863\u9a8c\u6536\u8bb0\u5f55.md"

ONBOARD = DOCS / "\u4e0a\u624b.md"
API = DOCS / "api.md"
TROUBLE = DOCS / "\u6392\u969c.md"
BOUNDARY = DOCS / "\u8bb8\u53ef\u4e0e\u8fb9\u754c.md"

#: 本节点交付面：四份文档 + 验收记录（判定 5 的扫描目标）
DELIVERABLES = [ONBOARD, API, TROUBLE, BOUNDARY, HANDOFF]

ENGINE_SRC = ROOT / "spine" / "_engine" / "\u810a\u9ad3\u7edf.py"
CLI_SRC = ROOT / "spine" / "cli.py"
EXAMPLES_DIR = ROOT / "examples"

#: 文档里对示例脚本的引用（`examples\01_find_control.py`、`python examples/…py` 都算）。
#: 只认 .py，`examples\README.md` 这类说明文档不在此列。
EXAMPLE_REF = re.compile(r"examples[\\/]([\w.\-]+\.py)")

# 禁词：**从文件系统推导**，不硬编码（用转义/拼接写也只用于与机器无关的那几个词）。
# 写死过一次的教训：工作区名首字抄错一个码位（「嘎」\u560e 抄成「嘶」\u5636），
# 禁词表就永远扫不到它，扫描器静默空转而测试照样绿。推导出来就不存在抄错。
#   工作区根目录名（`ROOT.parents[1]`：本仓库在 <工作区>\开源\spine 下）
#   用户名（`Path.home().name`：Windows 的 C:\Users\<名>）
#   另加三类与具体机器无关的痕迹词：Windows 用户目录、账号、密码
#
# 推导**失败时不许静默通过**（fix-6 m5）：以前直接取 `ROOT.parents[1].name`，
# 仓库被单独 clone 到 `D:\work\spine` 时禁词第一项就成了英文 `work`，
# 而 `D:\work\spine` 正是文档里的示例路径 → 扫描全红，跟泄露毫无关系。
# 现在布局不对、或推出来是通用英文目录名 → `WORKSPACE_SKIP` 非空，
# 四条泄露扫描测试一律 **skip 并写明原因**（pytest 汇总里看得到 `s`），不装作扫过。
_GENERIC_DIR_NAMES = {
    "work", "works", "workspace", "src", "source", "code", "repos", "repo", "git",
    "home", "users", "user", "dev", "temp", "tmp", "test", "tests", "demo", "data",
}


def _derive_workspace_name():
    """`<工作区>/开源/spine` 的上一级；布局不符或推出来是通用英文名 → None。"""
    if ROOT.name != "spine" or ROOT.parent.name != "开源":
        return None
    if len(ROOT.parents) < 2:
        return None
    name = ROOT.parents[1].name
    cf = name.casefold()
    if len(name) < 2 or cf in _GENERIC_DIR_NAMES:
        return None
    if re.fullmatch(r"(work|workspace|repo|src|code|dev|temp|tmp|test|data|home)\d*", cf):
        return None
    return name


WORKSPACE_NAME = _derive_workspace_name()
USER_NAME = Path.home().name

WORKSPACE_SKIP = None if WORKSPACE_NAME else (
    "跳过禁词扫描：推导不到可用的工作区名（ROOT=%s，候选=%r）——"
    "仓库不在 <工作区>\\开源\\spine 布局下，或候选是通用英文目录名，"
    "拿它当禁词会误伤示例路径（如 D:\\work\\spine）" % (ROOT, ROOT.parents[1].name)
)

_NEEDS_WORKSPACE = pytest.mark.skipif(
    WORKSPACE_NAME is None,
    reason=WORKSPACE_SKIP or "",
)

LEAK_LITERALS = [x for x in (WORKSPACE_NAME, USER_NAME) if x] + [
    "C:" + "\\" + "Users",
    "\u8d26\u53f7",
    "\u5bc6\u7801",
]

# 单词级禁词：凭据那个英文词本身也不许出现，**含派生写法**（复数、加后缀、以及
# 系统 API 名里带的那一段）。按子串判而不是词边界判：词边界会漏掉
# 「…Process<Tok>」这种嵌在标识符里的写法也漏，而那种写法照样把英文词留在文档里。
# 正则同样拼接写，避免本文件自己命中。
LEAK_WORD_PATTERNS = [
    ("(?i)" + "tok" + "en", "凭据英文词"),
]

# 凭据形态：只认「带值」的写法（赋值形态才是真凭据，不是概念词）。
_TOK = "tok" + "en"
CREDENTIAL_PATTERNS = [
    (r"(?i)\b%s\s*[=:]\s*['\"]?[A-Za-z0-9._~+/=-]{8,}" % _TOK, "凭据赋值"),
    (r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}", "Bearer <值>"),
    (r"(?i)\bspine[-_]%s\s*[=:：]\s*\S" % _TOK, "本工程令牌赋值"),
    (r"(?i)\bpassword\s*[=:：]\s*\S", "password=<值>"),
    (r"(?i)\bsecret\s*[=:：]\s*\S", "secret=<值>"),
    # fix-9 m3：`api_key = sk-…` 这类赋值以前整条漏过（只认 token=/password=/secret=）。
    (r"(?i)(api[_-]?key|access[_-]?key|secret[_-]?key)\s*[=:：]\s*\S{8,}", "API key 赋值"),
    # fix-9 m3：常见平台的裸 key 形态（OpenAI/Anthropic `sk-`、AWS `AKIA`、GitHub `ghp_`、Slack `xox?-`）。
    (r"\b(?:sk|AKIA|ghp|xox[bap])[-_]?[A-Za-z0-9]{16,}\b", "常见平台 key 形态"),
    (r"\b[0-9a-f]{40,}\b", "40 位以上十六进制串"),
]


def _read(path):
    assert path.exists(), "缺文件：%s" % path
    return path.read_text(encoding="utf-8")


def _engine():
    """按模块名导入引擎（模块名是中文，用 import_module 比 import 语句稳）。"""
    import importlib

    return importlib.import_module("spine._engine.\u810a\u9ad3\u7edf")


def _engine_verbs():
    """直接问代码要 40 个动词，避免文档单向自证。"""
    return list(_engine()._VERBS_QUICK)


def _package_verbs():
    from spine import cli

    return list(cli._PACKAGE_VERBS)


def _receipt_states():
    return list(_engine().RECEIPT_STATES)


def test_api_doc_covers_every_engine_verb():
    """判定 2：api.md 逐个覆盖 40 个动词。"""
    verbs = _engine_verbs()
    assert len(verbs) == 40, "引擎动词数变了（spec 写 40），同步 api.md 与本测试"

    text = _read(API)
    heads = set(re.findall(r"(?m)^###\s+`([a-z][a-z0-9]*)`\s*$", text))
    missing = [v for v in verbs if v not in heads]

    assert not missing, "api.md 缺这些动词的条目：%s" % ", ".join(missing)


def test_api_doc_declares_contract_and_receipt_states():
    """判定 2：契约号与 state 七态都在文档里（值取自代码，不抄字面量）。"""
    text = _read(API)

    assert "spine-receipt/1" in text

    absent = [s for s in _receipt_states() if not re.search(r"\b%s\b" % re.escape(s), text)]
    assert not absent, "api.md 的 state 表缺：%s" % ", ".join(absent)


def test_troubleshoot_doc_has_five_layers_with_rows():
    """判定 3：排障五层齐、每层表格 >= 3 行。

    匹配规则：二级标题 ``## <序号>. <层名>…``，层名按语义关键词认（连接/识别/动作/权限/恢复），
    标题后面的括号说明不计；层内行数只数表格行（以 ``|`` 开头且不是分隔行）。
    三级小标题（``### 1.1 六个现象``）不切段——层里的现象表就挂在它们下面。
    """
    text = _read(TROUBLE)
    layers = ["\u8fde\u63a5", "\u8bc6\u522b", "\u52a8\u4f5c", "\u6743\u9650", "\u6062\u590d"]
    level2 = re.compile(r"^##(?!#)\s*(?:\d+[.、]\s*)?(.+)$")

    found = set()
    for line in text.splitlines():
        m = level2.match(line)
        if m:
            found |= {n for n in layers if m.group(1).startswith(n)}
    assert found == set(layers), "排障缺层：%s" % ", ".join(sorted(set(layers) - found))

    # 按二级标题切段，数每层表格行
    blocks, current = {}, None
    for line in text.splitlines():
        m = level2.match(line)
        if m:
            current = next((n for n in layers if m.group(1).startswith(n)), None)
            if current:
                blocks.setdefault(current, [])
            continue
        if current and line.lstrip().startswith("|"):
            if not re.match(r"^\|[\s:|-]+\|$", line.strip()):
                blocks[current].append(line)

    thin = {name: len(rows) for name, rows in blocks.items() if len(rows) < 3}
    assert not thin, "这些层的表格不足 3 行：%s" % thin


def _doc_commands(text):
    """抽出文档里的 spine 命令：(行号, 动词, [旗标])。抽不出命令形态的行跳过。"""
    out = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        line = re.sub(r"^(?:\$|>|PS>)\s*", "", line)
        m = re.match(r"^(?:python\s+-m\s+spine|spine)\s+(.+)$", line)
        if not m:
            continue
        rest = m.group(1).strip()
        if not rest:
            continue
        verb = rest.split()[0]
        if not re.match(r"^[a-z][a-z0-9]*$", verb):
            continue  # 占位符、反引号里的动词名、变量，一律跳过
        flags = re.findall(r"(?<![\w-])--([a-z0-9][a-z0-9-]*)", rest)
        out.append((no, verb, flags))
    return out


def _doc_example_refs(text):
    """抽出文档里所有 ``examples/<名>.py`` 引用：(行号, 文件名)。"""
    out = []
    for no, line in enumerate(text.splitlines(), 1):
        for m in EXAMPLE_REF.finditer(line):
            out.append((no, m.group(1)))
    return out


def _missing_example_refs(text, examples_dir=None):
    """返回「文档引用了、但 examples/ 下不存在」的 (行号, 文件名)。

    抽成纯函数是为了能**反证**：喂一个不存在的示例路径必须判红。
    """
    directory = Path(examples_dir) if examples_dir is not None else EXAMPLES_DIR
    return [(no, name) for no, name in _doc_example_refs(text)
            if not (directory / name).is_file()]


def test_doc_commands_use_known_verbs_and_flags():
    """判定 4：文档命令的动词/旗标能在代码里找到；示例脚本路径必须真实存在。"""
    verbs = set(_engine_verbs()) | set(_package_verbs())
    src = _read(ENGINE_SRC) + "\n" + _read(CLI_SRC)

    bad_verbs, bad_flags, bad_examples = [], [], []
    for doc in (ONBOARD, API):
        for no, verb, flags in _doc_commands(_read(doc)):
            if verb not in verbs:
                bad_verbs.append("%s:%d spine %s" % (doc.name, no, verb))
            for f in flags:
                if ('"--%s"' % f) not in src:
                    bad_flags.append("%s:%d --%s" % (doc.name, no, f))
    for doc in (ONBOARD, API, TROUBLE, BOUNDARY):
        bad_examples += ["%s:%d examples/%s" % (doc.name, no, name)
                         for no, name in _missing_example_refs(_read(doc))]

    assert not bad_verbs, "文档里的动词代码里没有：%s" % "; ".join(bad_verbs)
    assert not bad_flags, "文档里的旗标代码里没有：%s" % "; ".join(bad_flags)
    assert not bad_examples, "文档引用了不存在的示例脚本：%s" % "; ".join(bad_examples)


def test_example_path_check_catches_missing(tmp_path):
    """反证：示例路径检查对不存在的文件必须判红——「全绿」才有意义。"""
    examples = tmp_path / "examples"
    examples.mkdir()
    (examples / "01_find_control.py").write_text("# ok\n", encoding="utf-8")

    good = "python examples\\01_find_control.py\n& .\\.venv\\Scripts\\python.exe examples/01_find_control.py --live"
    assert _missing_example_refs(good, examples) == [], "真实文件被误判：%s" % _missing_example_refs(good, examples)

    bad = "换 examples\\01_find_controls.py 验「能找到控件」即可"
    hits = _missing_example_refs(bad, examples)
    assert hits and hits[0][1] == "01_find_controls.py", "不存在的示例没被抓到：%s" % hits


def _leak_hits(paths):
    hits = []
    for path in paths:
        if not path.exists():
            continue
        # 文件名本身也是泄露面：整份文件叫「…-<工作区名>-…md」比正文写一次更显眼。
        for lit in LEAK_LITERALS:
            if lit in path.name:
                hits.append("%s:文件名命中禁词" % path.name)
                break
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for lit in LEAK_LITERALS:
                if lit in line:
                    hits.append("%s:%d 命中禁词" % (path.name, no))
            for pattern, label in LEAK_WORD_PATTERNS:
                if re.search(pattern, line):
                    hits.append("%s:%d 命中%s" % (path.name, no, label))
            for pattern, label in CREDENTIAL_PATTERNS:
                if re.search(pattern, line):
                    hits.append("%s:%d 命中凭据形态(%s)" % (path.name, no, label))
    return hits


def _scan_dir(directory):
    """扫一个目录下（不递归）所有 .md，返回命中列表。

    抽成函数是为了能**反证**：同样的扫描逻辑先喂一个造出来的违规目录，
    必须判红；否则「真实 docs/ 绿了」这件事没有意义。
    """
    directory = Path(directory)
    if not directory.is_dir():
        return ["目录不存在：%s" % directory]
    hits = []
    for path in sorted(directory.glob("*.md")):
        hits.extend(_leak_hits([path]))
    return hits


@_NEEDS_WORKSPACE
def test_deliverable_docs_have_no_local_traces():
    """判定 5：本节点交付的 5 份文件里没有她的本机痕迹与凭据。"""
    hits = _leak_hits(DELIVERABLES)
    assert not hits, "交付文档泄露：%s" % "; ".join(hits)


@_NEEDS_WORKSPACE
def test_shipped_docs_directory_has_no_local_traces():
    """判定 5 的全量口径：docs/ 下所有 .md 都不带本机痕迹与那个凭据英文词。

    test_04 把整个 docs/ 放进了 SKIP_TOP（理由是迁移方案要引用真实路径），
    这条补上那个缺口。既有文件若仍引用真实路径，这里会红——改写为占位符，
    不要放宽本测试。
    """
    hits = _scan_dir(DOCS)
    assert not hits, "docs/ 里仍有本机痕迹：%s" % "; ".join(hits)


@_NEEDS_WORKSPACE
def test_leak_literals_are_derived_from_this_machine():
    """禁词必须是从本机推导出来的**真名**，不能是写死的一串字。

    根因：禁词首项曾写死成一串手打的转义码位，其中一个字写错了一个码位，于是扫描器
    永远扫不到工作区真名，测试照样绿。所以禁词一律从本机路径推导，不手写。
    推导 + 这里的断言一起把这条路堵死：改了推导源名字变，禁词跟着变。
    """
    assert len(WORKSPACE_NAME) >= 2, "从 %s 推不出工作区名：%r" % (ROOT.parents[1], WORKSPACE_NAME)
    assert len(USER_NAME) >= 2, "从 %s 推不出用户名：%r" % (Path.home(), USER_NAME)
    assert ROOT.parents[1].is_dir(), "工作区根不是目录：%s" % ROOT.parents[1]
    assert Path.home().is_dir(), "用户主目录不是目录：%s" % Path.home()
    # 推导出来的词必须真的出现在被测面上，否则断言是空转的（扫一个不存在的词也绿）。
    tree = [str(p) for p in DELIVERABLES] + [str(p) for p in DOCS.glob("*.md")]
    assert any(WORKSPACE_NAME in p for p in tree), (
        "推导出的工作区名 %r 不出现在任何被测路径里：%s" % (WORKSPACE_NAME, tree[:3])
    )


def test_leak_scan_skip_reason_is_explicit():
    """fix-6 m5 守门：推不出工作区名时必须是**带理由的 skip**，不是静默通过。

    这条**不挂** `_NEEDS_WORKSPACE`：布局不对时它以 skip 出现在汇总里，理由就是
    `WORKSPACE_SKIP` 原文；正常布局下它断言真名确实进了禁词表、且不是通用英文名。
    """
    if WORKSPACE_NAME is None:
        assert WORKSPACE_SKIP and "跳过禁词扫描" in WORKSPACE_SKIP, (
            "推导失败却没有 skip 理由——这就是静默通过"
        )
        pytest.skip(WORKSPACE_SKIP)
    assert WORKSPACE_NAME in LEAK_LITERALS, "推导出的工作区名没进禁词表：%r" % WORKSPACE_NAME
    assert WORKSPACE_NAME.casefold() not in _GENERIC_DIR_NAMES, WORKSPACE_NAME


@_NEEDS_WORKSPACE
def test_leak_scan_catches_derived_workspace_name(tmp_path):
    """反证 2：**推导出来的**工作区名/用户名出现在文件名或正文里，扫描必须判红。

    这条是本轮 C2 的守门：样本喂的就是推导值。一旦推导值与真实名字脱节（或禁词表
    又被写死成别的字），这里的红立刻说明扫描器在空转。
    """
    bad = tmp_path / "bad2"
    bad.mkdir()
    (bad / ("%s-验收.md" % WORKSPACE_NAME)).write_text("正文干净。\n", encoding="utf-8")
    (bad / "body.md").write_text(
        "第一行：工作区叫 %s\n第二行：用户目录名是 %s\n" % (WORKSPACE_NAME, USER_NAME),
        encoding="utf-8",
    )
    hits = _scan_dir(bad)
    assert hits, "推导禁词（workspace=%r user=%r）扫不出来，扫描器在空转" % (WORKSPACE_NAME, USER_NAME)
    assert any("文件名命中禁词" in h for h in hits), "文件名里的工作区名没被抓到：%s" % hits
    assert len([h for h in hits if "body.md" in h]) >= 2, "正文里的工作区名/用户名没被抓到：%s" % hits


@_NEEDS_WORKSPACE
def test_leak_scan_catches_violations(tmp_path):
    """反证 1：扫描器对违规样本必须判红——「绿」才有意义。

    样本里放四类：凭据英文词（含嵌在标识符里的派生写法）、用户名、用户目录。
    """
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "sample.md").write_text(
        "第一行：这里写了 " + "tok" + "en" + " 这个词\n"
        "第二行：OpenProcess" + "Tok" + "en 也是同一个词\n"
        "第三行：" + USER_NAME + "\n"
        "第四行：" + "C:" + "\\" + "Users" + "\\someone\n",
        encoding="utf-8",
    )
    hits = _scan_dir(bad)
    assert len(hits) >= 4, "扫描没抓到违规样本，判红能力不成立：%s" % hits
    assert any("凭据英文词" in h for h in hits), hits
    assert any("禁词" in h for h in hits), hits

    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.md").write_text("正常文档：只有中文与命令\n", encoding="utf-8")
    assert _scan_dir(clean) == [], "干净目录被判红了：%s" % _scan_dir(clean)


def test_leak_scan_catches_credential_shapes(tmp_path):
    """fix-9 m3 反证：`api_key = sk-…` 与 `AKIA…` 这类裸 key 必须命中（以前整条漏）。

    只造样本、不碰交付物；干净样本里放普通英文词（`task_list`/`risk-…`），
    确认新规则不会把正常英文误判成凭据。
    """
    bad = tmp_path / "creds"
    bad.mkdir()
    (bad / "creds.md").write_text(
        "配置：api_key = sk-" + "abcdef0123456789abcdef" + "\n"
        "另一行：AKIA" + "IOSFODNN7EXAMPLE" + "\n",
        encoding="utf-8",
    )
    hits = _scan_dir(bad)
    assert any("API key 赋值" in h for h in hits), "api_key= 赋值没被抓到：%s" % hits
    assert any("常见平台 key 形态" in h for h in hits), "裸 key 形态没被抓到：%s" % hits

    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.md").write_text(
        "任务：task_list 与 risk-assessment 都是普通英文词\n", encoding="utf-8"
    )
    assert _scan_dir(clean) == [], "普通英文词被误判成凭据：%s" % _scan_dir(clean)


def test_docs_and_acceptance_exist_with_click_command():
    """判定 1（存在性部分）：四份文档与验收记录在、非空；上手.md 有可复制的点击命令。"""
    for path in DELIVERABLES:
        assert path.exists(), "缺文件：%s" % path
        assert path.stat().st_size > 500, "文件过短：%s" % path

    text = _read(ONBOARD)
    assert re.search(r"spine\s+act\s", text) or "examples\\02" in text or "examples/02" in text, (
        "上手.md 里没有可直接复制的点击命令"
    )


# ====================== 判定 2（回执字段存在性） ======================
# 为什么要这一层：api.md 40 个动词的「回执」行是手写的，前四轮复审每轮都能挑出
# 3–6 条「文档有、真实回执里没有」的字段（`key` 的 `keys[]`/`effect` 就是典型）。
# 只手写核对管不住，所以这里把「文档声称的字段 ⊆ 实测回执的顶层键」变成断言。
#
# 口径（探针 `temp/fix4/probe_fields.py` 用的是同一份表，见 RECEIPT_PROBE）：
#   - 一律 `--dry` / 不存在的窗口名 / 只读形态，不碰她的桌面；
#   - 同一动词给 1–2 个形态，键集合取并集（失败回执的字段也算数——跑不通的动词
#     按失败回执比，不跳过）；
#   - 只比**顶层**键：`target{pid,…}` 这类嵌套对象只认 `target`。

#: 动词 → 该动词的探针参数（每个子列表跑一次，键取并集）。40 个必须全覆盖。
RECEIPT_PROBE = {
    "status": [[]],
    "see": [["--window", "NoSuchWindow_zzz"]],
    "windows": [[]],
    "find": [["--window", "NoSuchWindow_zzz", "--name", "x"],
             ["--window", "@fg", "--name", "NoSuchName_zzz", "--by", "uia"]],
    "act": [["--window", "@fg", "--name", "NoSuchName_zzz", "--dry"]],
    "click": [["--window", "@fg", "--x", "10", "--y", "10", "--dry"],
              ["--window", "@fg", "--x", "99999", "--y", "99999"]],
    "rclick": [["--window", "@fg", "--x", "10", "--y", "10", "--dry"]],
    "dbl": [["--window", "@fg", "--x", "10", "--y", "10", "--dry"]],
    "hover": [["--window", "@fg", "--x", "10", "--y", "10", "--dry"]],
    "drag": [["--window", "@fg", "--from", "10,10", "--to", "20,20", "--dry"],
             ["--window", "@fg", "--from", "10,10"]],
    "type": [["--window", "@fg", "--text", "hi", "--dry"],
             ["--window", "@fg", "--text", ""]],
    "key": [["--window", "@fg", "--keys", "ENTER", "--dry"],
            ["--window", "@fg", "--keys", ""]],
    "scroll": [["--window", "@fg", "--dir", "down", "--dry"],
               ["--window", "@fg", "--dir", "down", "--x", "10"]],
    "settext": [["--window", "NoSuchWindow_zzz", "--name", "x", "--text", "hi"], []],
    "text": [["--window", "NoSuchWindow_zzz", "--text", "hi"]],
    "verify": [["--window", "NoSuchWindow_zzz", "--text", "hi"]],
    "wait": [["--seconds", "0.2"]],
    "observe": [["--seconds", "0.2"]],
    "elements": [["--window", "NoSuchWindow_zzz"]],
    "icons": [["--window", "NoSuchWindow_zzz"]],
    "learn": [["--dry"]],
    "popups": [[]],
    "plan": [["list"]],
    "ops": [[]],
    "sheet": [["--window", "NoSuchWindow_zzz"]],
    "macro": [["--name", "NoSuchMacro_zzz", "--dry"]],
    "arc": [["--name", "NoSuchArc_zzz", "--dry"]],
    "go": [[]],
    "msg": [["--window", "NoSuchWindow_zzz", "--text", "hi", "--dry"]],
    "ledger": [["--note", "fix4-probe"]],
    "gate": [[]],
    "selfcheck": [["--window", "NoSuchWindow_zzz"]],
    "lessons": [[]],
    "vitals": [[]],
    "models": [[]],
    "region": [["--window", "NoSuchWindow_zzz"]],
    "preflight": [["--window", "NoSuchWindow_zzz"]],
    "focus": [["--window", "NoSuchWindow_zzz"]],
    "record": [["--action", "status"]],
    "menu": [["--window", "@fg", "--path", "NoSuch/x", "--dry"]],
}

_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]*$")
#: 全角/半角括号：括号里是解释和**枚举取值**，不能算字段名。
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
#: 回执行的收尾判据：空行、别的块、标题、表格、列表、引用。
_BLOCK_STOP = re.compile(r"^\s*(?:\*\*|#|\||-|>)")

#: 「未实测」记号：`†at` 表示这个字段只在没跑到的那条路径上构造，条目里已写明缺什么条件。
#: 带 † 的不参与「⊆ 实测键」断言——它本来就不是断言，是待核的线索；不带 † 的必须实测得到。
DAGGER = "†"

#: §1.1 字段表里集中说明过的信封字段：逐条目不再重复断言（条目里写不写都不参与核对）。
#: 注意这里**没有 `rc`**：`rc` 不是回执字段，是 CLI 子进程的退出码（api.md §1.3）。
#: 把它放进信封，等于让文档写一个不存在的键也能过——那正是本轮 C3 的病根。
ENVELOPE = frozenset("""
api_version verb contract state layer ok dry stopped blocked over_budget trusted
why reason next error code name window query verdict state_raw steps_kind
evidence_dir evidence_path ms n count
elapsed_ms deadline_ms wall_ms actual_ms budget_ms target identity
schema_error schema_error_fields
""".split())


def _receipt_block(lines, start):
    """`**回执**` 那一行起，收到空行 / 下一个块为止——回执行常折成 2–3 行。"""
    out = [lines[start]]
    for nxt in lines[start + 1:]:
        if not nxt.strip() or _BLOCK_STOP.match(nxt):
            break
        out.append(nxt)
    return out


def _doc_receipt_fields(text, conditional=False):
    """api.md 每个 `### `verb`` 条目「回执」行声称的顶层字段：{动词: [字段]}。

    只认反引号里的字段名：先去括号（`effect`（`screen`/`none`）里的取值不是字段），
    再在第一个句号处截断（句号之后是正文，那里出现的 `no_effect` 是取值不是字段）。
    `conditional=False` 取「断言字段」（不带 †）；True 取「未实测字段」（带 †，并去掉 †）。
    """
    lines = text.splitlines()
    out = {}
    cur = None
    for i, line in enumerate(lines):
        m = re.match(r"^###\s+`([a-z][a-z0-9]*)`\s*$", line)
        if m:
            cur = m.group(1)
            continue
        if not cur or not line.startswith("**回执**"):
            continue
        block = " ".join(x.strip() for x in _receipt_block(lines, i)).split("。")[0]
        block = _PAREN_RE.sub("", block)
        # 先占位：有「回执」行就算这个动词有交代——哪怕它的字段全部是未实测（带 †），
        # 也只是「不断言」，不是「没写回执」。
        out.setdefault(cur, set())
        for tok in re.findall(r"`([^`]+)`", block):
            tok = tok.strip()
            daggered = tok.startswith(DAGGER)
            if daggered != conditional:
                continue
            if daggered:
                tok = tok[len(DAGGER):].strip()
            base = re.split(r"[\[{]", tok)[0].strip()
            if _FIELD_RE.match(base):
                out.setdefault(cur, set()).add(base)
    return {verb: sorted(fields) for verb, fields in out.items()}


def _receipt_field_gaps(doc_text, measured):
    """文档断言、实测回执顶层键里没有的字段：{动词: [字段]}。measured: {动词: 键集合}。

    信封字段（§1.1 字段表已集中说明）和带 † 的未实测字段都不参与——只查「文档当成事实
    写下来、但真实回执里根本不出现」的那一类，也就是前四轮复审一直在抓的那一类。
    """
    gaps = {}
    for verb, claimed in _doc_receipt_fields(doc_text).items():
        have = set(measured.get(verb) or ())
        extra = [f for f in claimed if f not in have and f not in ENVELOPE]
        if extra:
            gaps[verb] = extra
    return gaps


def _run_verb(verb, args, home, timeout=180):
    """真跑一次动词，返回 (进程退出码, 回执顶层键集合)。只跑 RECEIPT_PROBE 里那套参数。"""
    env = dict(os.environ)
    env["SPINE_HOME"] = str(home)
    env.pop("SPINE_SCHEMA_CHECK", None)
    proc = subprocess.run(
        # --full：不让折叠把大字段藏起来，否则「实测无」会是折叠造成的假红。
        [sys.executable, "-m", "spine", verb, *args, "--full"],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            receipt = json.loads(line)
        except Exception:
            continue
        if isinstance(receipt, dict):
            return proc.returncode, set(receipt)
    return proc.returncode, set()


def _measured_receipt_keys(home, verbs=None):
    """按 RECEIPT_PROBE 跑一遍，返回 {动词: 顶层键集合}（同一动词多形态取并集）。"""
    out = {}
    for verb in (verbs if verbs is not None else list(RECEIPT_PROBE)):
        acc = set()
        for args in RECEIPT_PROBE[verb]:
            try:
                _rc, keys = _run_verb(verb, args, home)
            except subprocess.TimeoutExpired:
                keys = set()
            acc |= keys
        out[verb] = acc
    return out


def _dagger_verbs_without_note(text):
    """带 † 却没写「未实测」的动词条目：† 是承诺「这里说明了缺什么条件」，光打记号不算。"""
    bad, cur, buf = [], None, []

    def flush():
        if cur and any(DAGGER in line for line in buf) and "未实测" not in "".join(buf):
            bad.append(cur)

    for line in text.splitlines():
        m = re.match(r"^###\s+`([a-z][a-z0-9]*)`\s*$", line)
        if m:
            flush()
            cur, buf = m.group(1), []
            continue
        if cur and line.startswith("## "):
            flush()
            cur, buf = None, []
            continue
        buf.append(line)
    flush()
    return bad


def test_receipt_field_parser_ignores_enum_values():
    """反证（解析器）：括号里的枚举取值、句号后的正文，都不能被当成字段名。"""
    sample = (
        "### `click`\n\n"
        "**回执**：`at`、`effect`（`screen`/`screen_elsewhere`/`none`）、\n"
        "`target{pid,elevated,integrity}` + 通用字段。**滚到顶/底不判 `no_effect`**\n"
    )
    assert _doc_receipt_fields(sample) == {"click": ["at", "effect", "target"]}, (
        _doc_receipt_fields(sample)
    )


def test_receipt_field_parser_separates_daggered_fields():
    """反证（解析器）：`†at` 落进「未实测」那一栏，不冒充断言。"""
    sample = "### `click`\n\n**回执**：`state` `†at` `†effect` + 通用字段。（未实测：真点击才有。）\n"
    assert _doc_receipt_fields(sample) == {"click": ["state"]}, _doc_receipt_fields(sample)
    assert _doc_receipt_fields(sample, conditional=True) == {"click": ["at", "effect"]}, (
        _doc_receipt_fields(sample, conditional=True)
    )


def test_receipt_field_check_catches_extra_field():
    """反证（断言）：文档多写一个实测没有的字段，必须判红。"""
    fake = "### `status`\n\n**回执**：`ok` `gate` `effect_xyz` + 通用字段。\n"
    gaps = _receipt_field_gaps(fake, {"status": {"ok", "gate"}})
    assert gaps == {"status": ["effect_xyz"]}, "多写的字段没被抓到：%s" % gaps
    assert _receipt_field_gaps(fake, {"status": {"ok", "gate", "effect_xyz"}}) == {}, (
        "字段齐全时被误判"
    )


def test_receipt_field_check_red_on_fake_doc(tmp_path):
    """反证（端到端）：造一份「比实测多写一个字段」的假文档，按同口径跑一次必须判红。

    注入点必须落在 `status` 条目自己的「回执」行里——api.md 里 `state` 全文出现很多次，
    替换第一处可能落在别的条目或 §1.1 的字段表上，那样「判红」与否都不说明这条断言有效。
    """
    real = _read(API)
    lines = real.splitlines()
    at = next(i for i, l in enumerate(lines) if l.startswith("### `status`"))
    recv = next(i for i in range(at, len(lines)) if lines[i].startswith("**回执**"))
    assert recv - at < 40, "status 条目的回执行离标题太远，注入点可疑"
    lines[recv] = lines[recv].replace("**回执**：", "**回执**：`phantom_field_zzz` ", 1)
    fake = "\n".join(lines) + ("\n" if real.endswith("\n") else "")
    assert fake != real, "假文档没造出来（status 的回执行不以「**回执**：」开头）"
    assert "phantom_field_zzz" not in real
    _rc, keys = _run_verb("status", [], tmp_path / "home")
    assert keys, "反证用的 status 一个字都没回"
    gaps = _receipt_field_gaps(fake, {"status": keys})
    assert "phantom_field_zzz" in gaps.get("status", []), (
        "假文档多写的字段没被判红：%s" % gaps.get("status")
    )


def test_api_receipt_fields_exist_in_real_receipts(tmp_path):
    """判定 2：api.md 每个动词的「回执」字段 ⊆ 该动词真实回执的顶层键。

    跑不通的动词按失败回执比（不跳过）：失败回执也是回执，它的顶层键同样能被断言。
    信封字段（§1.1 集中说明）与带 † 的未实测字段不参与——它们不是断言。
    """
    verbs = _engine_verbs()
    claimed = _doc_receipt_fields(_read(API))

    assert sorted(claimed) == sorted(verbs), (
        "这些动词没有「**回执**」行：%s" % sorted(set(verbs) - set(claimed))
    )
    assert sorted(RECEIPT_PROBE) == sorted(verbs), (
        "探针参数表与动词表不一致：%s" % sorted(set(verbs) ^ set(RECEIPT_PROBE))
    )

    measured = _measured_receipt_keys(tmp_path / "home")
    silent = [v for v, keys in measured.items() if not keys]
    assert not silent, "这些动词一个字都没回（探针参数或动词本身坏了）：%s" % silent

    gaps = _receipt_field_gaps(_read(API), measured)
    assert not gaps, "api.md 写了、实测回执里没有的字段：%s" % gaps

    no_note = _dagger_verbs_without_note(_read(API))
    assert not no_note, "这些条目打了 † 却没写「未实测：缺什么条件」：%s" % no_note


# ---------------------------------------------------------------------------
# 不变量 6：参数表里的「类型」与「默认值」必须和引擎声明一致（fix-8）
#
# 病根：回执字段与失败形态都对上了账，参数表却整列写反——`wait --stable` 被写成
# 取值的 float（代码是 `has()`，不取值）、`--diff` 被写成开关（代码 `arg()`，取值），
# 默认值也有 5 处凭印象写（`大约 6`/`无`）。这类错误不靠人眼，靠扫。
#
# 口径与 `temp/fix8/probe_flags.py` 一致，但**只断言能证明的**：
#   * 代码在这个动词块里同时有 `has()` 与 `arg()` → 不下断言；
#   * 旗标在该动词块里一处都没声明（委托给子脚本、或引擎级读取）→ 不下断言；
#   * 文档那行说明里带「未实测」→ 跳过（它本来就不是断言，是待核的线索）。
# 所以本测试宁可漏，不会冤。
# ---------------------------------------------------------------------------

_CMD_BLOCK = re.compile(r'^(\s*)if cmd\s+(?:==\s*"([-\w]+)"|in\s*[\(\{]([^)\}]*)[\)\}])\s*:')
_FLAG_HAS = re.compile(r'\bhas\(\s*"(--[a-z0-9-]+)"\s*\)')
_FLAG_ARG = re.compile(r'\barg\(\s*"(--[a-z0-9-]+)"\s*(?:,\s*([^)]*))?\)')
_DOC_SECT = re.compile(r'(?m)^###\s+`([a-z][a-z0-9]*)`\s*$')
_DOC_FLAG_ROW = re.compile(r'(?m)^\|\s*`(--[a-z0-9-]+)`\s*\|(.*)\|\s*$')

#: 函数定义（任意缩进：顶层 `def region_cmd()` 与 `_main_impl` 里的内嵌 helper 都要认）。
_DEF_RE = re.compile(r'^(\s*)def\s+([A-Za-z_]\w*)\s*\(')
_CALL_RE = re.compile(r'\b([A-Za-z_]\w*)\s*\(')

#: 文档里表示「不取值/无默认」的写法
_DOC_OFF_WORDS = {"关", "off", "无", "—", "-", "不给"}


def _def_spans(lines):
    """函数名 → [(def 行, 体末行)]（含 def 行本身）。

    按缩进切体：往后找到第一条非空且缩进 ≤ def 缩进的行即止。同名函数可能有多个
    （`_main_impl` 里就有内嵌 helper），全收。
    """
    out = {}
    for i, line in enumerate(lines):
        m = _DEF_RE.match(line)
        if not m:
            continue
        ind = len(m.group(1))
        end = len(lines)
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if not s.strip():
                continue
            if len(s) - len(s.lstrip()) <= ind:
                end = j
                break
        out.setdefault(m.group(2), []).append((i, end))
    return out


def _merge_spans(spans):
    """[(a, b)] → 合并重叠/相邻后的有序区间。"""
    out = []
    for a, b in sorted(set(spans)):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _verb_blocks(lines):
    """动词 → [(起, 止)]：`if cmd == "x":` 派发块 **加上它调用到的函数体**。

    病根（review-9 C1 元问题）：只有 `if cmd == "region": return region_cmd()` 时，
    这个块里一个 `arg()` 都没有，`region` 的参数表就永远不被检查。现在把块里调用到的
    `def`（含包装函数逐层递归）一并算进切片；别名（`if cmd in ("window", …)`）、
    内嵌 helper、任意缩进都认。
    """
    starts = []
    for i, line in enumerate(lines):
        m = _CMD_BLOCK.match(line)
        if not m:
            continue
        ind = len(m.group(1))
        verbs = [m.group(2)] if m.group(2) else re.findall(r'"([-\w]+)"', m.group(3) or "")
        starts.append((i, ind, verbs))

    defs = _def_spans(lines)
    out = {}
    for k, (i, ind, verbs) in enumerate(starts):
        end = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        spans = [(i, end)]
        seen, queue = set(), [(i, end)]
        while queue:
            a, b = queue.pop()
            for name in _CALL_RE.findall("\n".join(lines[a:b])):
                if name in seen or name not in defs:
                    continue
                seen.add(name)
                for da, db in defs[name]:
                    spans.append((da, db))
                    queue.append((da, db))
        merged = _merge_spans(spans)
        for v in verbs:
            out.setdefault(v, []).extend(merged)
    return {v: _merge_spans(spans) for v, spans in out.items()}


def _flag_decls(text):
    """这段源码里每个旗标的声明形态：{"switch": bool, "values": [默认值表达式, …]}。"""
    decl = {}
    for m in _FLAG_HAS.finditer(text):
        decl.setdefault(m.group(1), {"switch": True, "values": []})
        decl[m.group(1)]["switch"] = True
    for m in _FLAG_ARG.finditer(text):
        d = decl.setdefault(m.group(1), {"switch": False, "values": []})
        d["values"].append((m.group(2) or "").strip() or None)
    return decl


def _doc_flag_rows(text):
    """api.md → [(动词, 旗标, 文档类型, 文档默认, 行号, 说明)]；只认「必填」列是 是/否 的表行。"""
    rows, verb = [], None
    for i, line in enumerate(text.splitlines()):
        m = _DOC_SECT.match(line)
        if m:
            verb = m.group(1)
            continue
        m = _DOC_FLAG_ROW.match(line)
        if not m or not verb:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        if len(cells) < 4 or cells[0].strip("*") not in ("是", "否"):
            continue
        rows.append((verb, m.group(1), cells[1].strip("*"), cells[2].strip("*"),
                     i + 1, cells[3]))
    return rows


def _literal(expr):
    """把 `"10"` / `10` / `None` / `''` 变成可比的值；看不懂的返回 ("expr", 原文)。"""
    if expr is None:
        return None
    e = expr.strip()
    m = re.fullmatch(r'"([^"]*)"', e) or re.fullmatch(r"'([^']*)'", e)
    if m:
        s = m.group(1)
        if s == "":
            return ""
        try:
            return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
        except ValueError:
            return s
    if e in ("None", "null"):
        return None
    try:
        return int(e) if re.fullmatch(r"-?\d+", e) else float(e)
    except ValueError:
        return ("expr", e)


def _doc_literal(raw):
    """文档那一格 → 可比的值；`关/无/—` 归一成 None（= 不取值/无默认）。

    散文默认（`库内`、`落点窗口`、`自动`）不是断言对象：返回原串，调用方只断言数字与「无」。
    """
    s = raw.strip().strip("*").strip("`")
    m = re.search(r"约\s*(-?\d+(?:\.\d+)?)", s)
    if m:
        s = m.group(1)
    if s in _DOC_OFF_WORDS:
        return None
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
    except ValueError:
        return s


def _flag_gaps(doc_text, engine_text):
    """返回 (类型写反, 默认值不符)，元素为可读字符串。"""
    lines = engine_text.splitlines()
    blocks = _verb_blocks(lines)
    type_bad, default_bad = [], []
    for verb, flag, typ, dflt, lineno, note in _doc_flag_rows(doc_text):
        if "未实测" in note:
            continue
        spans = blocks.get(verb)
        if not spans:
            continue
        decl = _flag_decls("\n".join("\n".join(lines[a:b]) for a, b in spans))
        d = decl.get(flag)
        if not d or (d["switch"] and d["values"]):
            continue
        doc_is_flag = typ.strip().lower() in ("flag", "开关", "bool", "boolean")
        if d["values"] and doc_is_flag:
            type_bad.append("api.md:%d %s %s 写成开关，代码是 arg() 取值" % (lineno, verb, flag))
            continue
        if d["switch"] and not doc_is_flag:
            type_bad.append("api.md:%d %s %s 写成取值，代码是 has() 开关" % (lineno, verb, flag))
            continue
        if not d["values"]:
            continue
        want = _doc_literal(dflt)
        # 表达式默认（`sys.argv[...] if … else None`）看不懂就不比，只比字面量
        got = [g for g in (_literal(v) for v in d["values"]) if not isinstance(g, tuple)]
        if not got:
            continue
        if want is None:
            if not any(g in (None, "") for g in got):
                default_bad.append("api.md:%d %s %s 文档写「%s」，代码默认 %r"
                                   % (lineno, verb, flag, dflt, got[0]))
            continue
        if not isinstance(want, (int, float)):
            # 散文默认（`库内`/`落点窗口`/`自动`）：代码里不是字面量，不下断言
            continue
        nums = [g for g in got if isinstance(g, (int, float)) and not isinstance(g, bool)]
        if nums and not any(abs(float(g) - float(want)) < 1e-9 for g in nums):
            default_bad.append("api.md:%d %s %s 文档默认「%s」，代码默认 %r"
                               % (lineno, verb, flag, dflt, nums[0]))
    return type_bad, default_bad


def test_api_doc_flag_types_and_defaults_match_engine():
    """判定 2：参数表的类型/默认值和 `脊髓统.py` 的 `arg()/has()` 声明一致。"""
    type_bad, default_bad = _flag_gaps(_read(API), ENGINE_SRC.read_text(encoding="utf-8"))
    assert not type_bad, "参数表类型写反：\n  " + "\n  ".join(type_bad)
    assert not default_bad, "参数表默认值不符：\n  " + "\n  ".join(default_bad)


def test_flag_check_catches_bad_type_and_default(tmp_path):
    """负对照：写反类型、写错默认值的假文档必须被判红（否则上面那条是空断言）。"""
    fake_engine = (
        "def main():\n"
        "    if cmd == \"wait\":\n"
        "        if has(\"--stable\"):\n"
        "            return 0, \"x\"\n"
        "        time.sleep(float(arg(\"--seconds\", \"1\")))\n"
        "        return 0, \"waited\"\n"
    )
    fake_doc = tmp_path / "api.md"
    fake_doc.write_text(
        "### `wait`\n\n"
        "| 参数 | 必填 | 类型 | 默认 | 说明 |\n"
        "|---|---|---|---|---|\n"
        "| `--seconds` | 否 | float | `2` | 睡多久 |\n"
        "| `--stable` | 否 | float | 库内 | 等画面静 |\n",
        encoding="utf-8",
    )
    type_bad, default_bad = _flag_gaps(fake_doc.read_text(encoding="utf-8"), fake_engine)

    assert any("--stable" in t for t in type_bad), "把开关写成取值没被判红：%s" % type_bad
    assert any("--seconds" in d for d in default_bad), "默认值 1 写成 2 没被判红：%s" % default_bad


def _block_body_lines(lines, spans):
    """切片里去掉派发行、空行、纯注释后剩下的行——用来判「切出了非空函数体」。"""
    out = []
    for a, b in spans:
        for line in lines[a:b]:
            s = line.strip()
            if not s or s.startswith("#") or _CMD_BLOCK.match(line):
                continue
            out.append(line)
    return out


def test_every_engine_verb_slices_a_nonempty_body():
    """fix-9 C1 元断言：40 个动词每个都要能切出非空函数体，切不出就红并点名。

    `region` 的病根：派发块只有 `return region_cmd()`，块里一个 `arg()` 都没有，
    参数表写反也绿。`_verb_blocks` 现在把调用到的函数体并进来；这条断言保证
    全覆盖不是靠某一个动词碰巧有内联代码。
    """
    lines = ENGINE_SRC.read_text(encoding="utf-8").splitlines()
    blocks = _verb_blocks(lines)
    missing = [v for v in _engine_verbs() if not _block_body_lines(lines, blocks.get(v) or [])]
    assert not missing, "这些动词切不出非空函数体（_verb_blocks 覆盖不到）：%s" % ", ".join(missing)