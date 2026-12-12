#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读检查：口径是否统一（不改任何文件）。

用途（2026-12-07，节点 1c753d90 fix-7 review-5 C1-C4；fix-9 review-7 m8 扩到三类）：
  扫 **三类** 载体，命中下列禁用模式即 exit 1，逐条打印 `文件:行: 原因`；全一致 exit 0。
    ① 文档：`交接\\脊髓-内存预算.md`、`交接\\脊髓-指标口径.md`
    ② 回执：节点目录下 `fix-*.md` 与 `report.md`（路径可用 `--node` 覆盖；目录不存在则跳过并提示）
    ③ 档位说明：`工具\\界面反射\\视觉档位.json` 的所有字符串值（逐键当一行检查）
  回执按「当时写的历史」对待：只要该行带 历史/当时/旧/披露/已推翻 等限定就放行，避免误报。

禁用模式：
  R1 `max_sample_growth_pct` 与「判绿口径」同处一行（该字段只能作披露）。
  R2 `max_sample_growth_pct` 与「判据/判红」同行，却没有「披露/非判据/不判绿/当时/不采用/历史」限定。
  R3 把视觉栈现状写成 `当前 inproc`（现状是 worker）。
  R4 `00:29` 与「旧进程/旧代码/要重启/必须重启」同行，且未标「历史/已失效」。
  R5 出现档位键写法 `growth_settle_s`（实现是内部常量 GROWTH_SETTLE_S，不是档位键）。
  R6 `GROWTH_SETTLE_S` 同行只写 5s、既无 20s 也无「历史/旧」，或把它写成可配置。
  R7 文档里出现旧余量 `493MB`（正确值 518.4MB）且未标「旧/更正/误写」。
  R8 文档里出现旧测试计数 `60 个用例` 且未标「当时/旧/fix-4」。
  R9 文档里把 `测试_长跑度量.py` 写成 7 个且未标「旧/当时」。
  R10 文档里写 `判据` + `max_growth_steady_pct` 却同时出现 `cold` 或 `ready+20s` 旧基线口径且未标「旧/已推翻」。
  R11 只报绿的一半：出现判据绿值 `1.98%` 的行，没有**并列严格口径**（必须带 严格/调用前/一次性/14.33 之一）。
      「修前/历史/当时/披露」只作附加信息，不放行——2026-12-07 fix-13 按 review-10 m2 收紧
      （旧版放行「+1.98%，修前 +65.77%」这种「严格值被标成历史」的半报形态）。
  R12 文件级：文档必须写「指挥者裁定」块，且含「严格口径」与「一次性」；裁定块里必须有「30 分钟口径」同时带 ① 和 ②。
      （2026-12-07 fix-12 按指挥者裁定 2/3/4 加：绿值不许单独出现，30 分钟口径必须①严格/②扣首调用并列。）

用法：`python 工具\\界面反射\\检查_文档口径.py [--node 节点目录] [--quiet]`
退出码：0 = 一致；1 = 有命中。
"""
import glob
import io
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))  # 工具\界面反射 -> 工具 -> 项目根

DEFAULT_DOCS = [
    os.path.join(_ROOT, "交接", "脊髓-内存预算.md"),
    os.path.join(_ROOT, "交接", "脊髓-指标口径.md"),
]
DEFAULT_NODE = os.path.join(
    _ROOT, ".superworker", "nodes", "1c753d90-e778-4f7d-8dc6-181540a21246")
DEFAULT_TIER = os.path.join(_ROOT, "工具", "界面反射", "视觉档位.json")

_OK_SAMPLE = ("披露", "非判据", "不判绿", "当时", "不采用", "历史", "只作")
_OK_HIST = ("历史", "已失效", "当时", "旧", "已推翻", "更正", "误写")
# R11：判据绿值出现时必须并列的另一口径（指挥者裁定 2）
# 2026-12-07 fix-13（review-10 m2）：放行词收紧成「严格口径本身」——严格 / 调用前 / 一次性 / 14.33。
# 旧版把「修前 / 历史 / 当时 / 披露」也当放行词，于是「+1.98%，修前 +65.77%」这种
# **只给绿值 + 一个红读数、严格值被标成历史**的半报形态能过闸门（负向实测不命中）。
# 现在这些词只作附加信息，不再具备放行能力。
_GREEN_VALUE = "1.98%"
_GREEN_VALUES = (_GREEN_VALUE,)
_OK_DUAL = ("严格", "调用前", "一次性", "14.33")
_OK_DUAL_HINT = ("披露", "历史", "修前", "当时", "非判据", "不判绿")  # 只作附加信息，不放行
# R12：文件级锚点
_DOC_ANCHORS = ("指挥者裁定", "严格口径", "一次性")
_MODE_CURRENT_INPROC = re.compile(r"当前\s*(是\s*)?\**\s*inproc", re.I)
_SETTLE_KEY = re.compile(r"growth_settle_s(?![A-Za-z0-9_])")  # 只抓小写档位键写法


def check_line(line, kind="doc"):
    """返回该行的命中原因列表（空列表 = 通过）。kind: doc / receipt / tier。"""
    hits = []
    low = line.lower()
    ok_hist = any(k in line for k in _OK_HIST)

    has_sample = "max_sample_growth_pct" in low
    has_verdict_word = ("判据" in line) or ("判红" in line)
    if has_sample and "判绿口径" in line and not any(k in line for k in _OK_SAMPLE):
        hits.append("R1 `max_sample_growth_pct` 被写成「判绿口径」（只能作披露）")
    if has_sample and has_verdict_word and not any(k in line for k in _OK_SAMPLE):
        hits.append("R2 `max_sample_growth_pct` 与「判据/判红」同行且无披露限定")

    if _MODE_CURRENT_INPROC.search(line):
        hits.append("R3 现状被写成 `当前 inproc`（现行是 worker 档）")

    if "00:29" in line:
        bad = any(k in line for k in ("旧进程", "旧代码", "要重启", "必须重启"))
        if bad and not ok_hist:
            hits.append("R4 `00:29 旧进程/要重启` 未标「历史/已失效」")

    if _SETTLE_KEY.search(line):
        hits.append("R5 出现档位键写法 `growth_settle_s`（实现是内部常量 GROWTH_SETTLE_S）")

    if "GROWTH_SETTLE_S" in line:
        has_5 = ("5s" in low) or ("5 秒" in line) or ("5秒" in line)
        has_20 = ("20s" in low) or ("20 秒" in line) or ("20秒" in line) or ("=20" in line)
        configurable = any(k in line for k in ("可配置", "可配", "档位键（", "由档位"))
        if has_5 and not has_20 and not ok_hist:
            hits.append("R6 `GROWTH_SETTLE_S` 被写成 5s（现行 20s 常量）")
        if configurable and "不可配置" not in line and "不是档位键" not in line:
            hits.append("R6b `GROWTH_SETTLE_S` 被写成可配置")

    if kind == "doc":
        if "493MB" in line and not ok_hist:
            hits.append("R7 旧余量 493MB（应为 518.4MB，3584−3065.6）")
        if ("60 个用例" in line) and not ok_hist:
            hits.append("R8 旧测试计数「60 个用例」（现行 65，1 skip）")
        if "测试_长跑度量.py" in line and "7 个" in line and not ok_hist:
            hits.append("R9 `测试_长跑度量.py` 旧计数 7 个（现行 9）")
        if ("max_growth_steady_pct" in line) and ("ready+20s" in line or "cold" in line) and not ok_hist:
            hits.append("R10 判据行仍按旧 cold 基线口径写（现行 warm 预热基线）")
    if any(g in line for g in _GREEN_VALUES) and not any(k in line for k in _OK_DUAL):
        hits.append("R11 只报绿的一半：出现判据绿值 %s，同行没有并列严格口径"
                    "（必须带 严格/调用前/一次性/14.33 之一；「修前/历史/当时/披露」"
                    "只是附加信息，不能替代严格值）" % _GREEN_VALUE)
    return hits


def check_doc_anchors(path):
    """R12 文件级：文档要写裁定块，且 30 分钟口径必须 ① 严格 / ② 扣首调用 并列。"""
    if not os.path.isfile(path):
        return []
    text = io.open(path, "r", encoding="utf-8", errors="replace").read()
    out = []
    for anchor in _DOC_ANCHORS:
        if anchor not in text:
            out.append("%s:0: R12 文档缺「%s」（指挥者裁定块未落）" % (path, anchor))
    if "30 分钟口径" not in text:
        out.append("%s:0: R12 文档缺「30 分钟口径」的落点" % path)
    else:
        line_ok = False
        for i, raw in iter_lines(path):
            if "30 分钟口径" in raw and "①" in raw and "②" in raw:
                line_ok = True
                break
        if not line_ok:
            out.append("%s:0: R12 「30 分钟口径」行未并列 ①（严格首末）与 ②（扣首调用）" % path)
    return out


def iter_lines(path):
    with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, 1):
            yield i, line.rstrip("\r\n")


def check_plain(path, kind):
    if not os.path.isfile(path):
        return ["%s:0: 文件不存在" % path]
    out = []
    for i, raw in iter_lines(path):
        for why in check_line(raw, kind):
            out.append("%s:%d: %s" % (path, i, why))
    return out


def check_tier(path):
    """档位说明是 JSON：逐键（一行一个字符串值）检查，行号按 key 在文件中的位置。"""
    if not os.path.isfile(path):
        return ["%s:0: 文件不存在" % path]
    out = []
    try:
        with io.open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:  # noqa: BLE001 - 报错即口径问题
        return ["%s:0: JSON 解析失败 %s" % (path, exc)]
    for i, raw in iter_lines(path):
        stripped = raw.strip()
        if not stripped.startswith('"'):
            continue
        for why in check_line(stripped, "tier"):
            out.append("%s:%d: %s" % (path, i, why))
    # JSON 本身也要求两个新键在场（review-7 C1/D1/D2 的落点）
    for key in ("growth_warmup_s", "growth_action"):
        if key not in data:
            out.append("%s:0: 缺档位键 `%s`" % (path, key))
    if data.get("growth_action") not in ("restart", "downgrade", "alert", "off", None):
        out.append("%s:0: growth_action 非法值 %r" % (path, data.get("growth_action")))
    return out


def main(argv):
    node_dir = DEFAULT_NODE
    quiet = False
    args = argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--node" and i + 1 < len(args):
            node_dir = args[i + 1]
            i += 2
        elif args[i] == "--quiet":
            quiet = True
            i += 1
        else:
            i += 1

    problems = []
    for p in DEFAULT_DOCS:
        problems.extend(check_plain(p, "doc"))
    # R12 只套「内存预算」那份（裁定块落在这里）；指标口径是字段字典，不写裁定
    problems.extend(check_doc_anchors(DEFAULT_DOCS[0]))

    receipts = []
    if os.path.isdir(node_dir):
        # 回执只检**最新一轮**（fix-N.md 里 N 最大那份）+ report.md；更早的轮次是冻结归档，
        # 它们按设计会引用「当时」的错误写法（fix-3 的判绿口径、fix-7 的规则清单），
        # 对它们套禁用模式只会产生误报，故按历史归档跳过并在输出里注明。
        all_fix = sorted(glob.glob(os.path.join(node_dir, "fix-*.md")))

        def _fix_no(p):
            # 按 N 的**数值**排（fix-10 在 fix-9 之后）。字符串序会把 fix-10/fix-11 排到 fix-1 后面，
            # 于是 fix-10 起的最新回执一直被当成冻结归档跳过——2026-12-07 fix-11 发现并改正。
            m = re.search(r"fix-(\d+)\.md$", os.path.basename(p))
            return int(m.group(1)) if m else -1

        all_fix = sorted(all_fix, key=_fix_no)
        latest = all_fix[-1:] if all_fix else []
        receipts = latest + sorted(glob.glob(os.path.join(node_dir, "report.md")))
        skipped = max(0, len(all_fix) - len(latest))
        for p in receipts:
            problems.extend(check_plain(p, "receipt"))
        if skipped and not quiet:
            print("[提示] 冻结归档 %d 份按历史对待，不套禁用模式（只检最新一轮 %s）"
                  % (skipped, os.path.basename(latest[0]) if latest else "-"))
    elif not quiet:
        print("[提示] 回执目录不存在，跳过：%s" % node_dir)

    problems.extend(check_tier(DEFAULT_TIER))

    if problems:
        for p in problems:
            print(p)
        print("[FAIL] 命中 %d 处，口径不一致" % len(problems))
        return 1
    if not quiet:
        print("[OK] 口径一致：文档 %d 份 | 回执 %d 份 | 档位说明 1 份"
              % (len(DEFAULT_DOCS), len(receipts)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
