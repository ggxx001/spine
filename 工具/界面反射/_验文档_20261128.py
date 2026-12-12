# -*- coding: utf-8 -*-
"""文档对账（扩大版）：一句话上手里的 flag/动词 + 报告里引用的证据文件是否都在盘 + 版本号是否三处一致。

只读。输出 JSON；有问题 rc=2。
"""
import io, os, re, sys, json

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(os.path.dirname(HERE))
DOC = os.path.join(BASE, "交接", "脊髓-一句话上手.md")
REP = os.path.join(BASE, "交接", "脊髓-测评报告-20261128.md")
CL = os.path.join(BASE, "交接", "脊髓-变更日志.md")
CODE = ["脊髓统.py", "宏.py", "序列.py", "目标.py", "轨迹.py", "识屏.py", "恢复.py", "弧.py",
        # 2026-12-08（fix-7）：文档第 33-35 行点名 `python 工具\界面反射\版本对账.py --save-rollback…`
        # 并把它的 --list-rollback / --restore / --rollback-dir / --allow-legacy / --force-dir /
        # --bound-rollback 写进「留退路 / 对账」两步；这些 flag 真实存在于本文件，必须纳入核对源，
        # 否则「文档登记了真 flag」会被误判成「文档写了不存在的 flag」。
        "版本对账.py"]
# fix-11：文档里的 flag 也可能出自评测工具（不在 HERE 下），按工作区根拼，单独处理
CODE_EXTRA = ["评测\\故障注入\\跑全部.py", "评测\\变异.py"]

doc = io.open(DOC, encoding="utf-8").read()
rep = io.open(REP, encoding="utf-8").read()
cl = io.open(CL, encoding="utf-8").read()
src = {}
for f in CODE:
    p = os.path.join(HERE, f)
    src[f] = io.open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""
for f in CODE_EXTRA:
    p = os.path.join(BASE, f)
    src[f] = io.open(p, encoding="utf-8", errors="replace").read() if os.path.exists(p) else ""
allsrc = "\n".join(src.values())

flags = sorted(set(re.findall(r"`(--[a-zA-Z0-9\-_]+)", doc)))
missing_flags = [f for f in flags if f not in allsrc]

verbs = sorted(set(re.findall(r"`([a-z_]{3,12})`", doc)))
known = ("find", "click", "type", "key", "scroll", "verify", "see", "selfcheck",
         "status", "elements", "popups", "macro", "arc", "wait", "expect")
# 2026-12-08（fix-7）：动词不都是顶层 `cmd == "x"`。`expect` 是**步内字段/步类型**
# （执行面是 `[{"kind": "expect", "window": …, "text": …}]`，`脊髓统.py:6968`；也接受顶层
# `--expect` 传参），照旧只查 `cmd == "expect"` 就会把真实现判成「代码里没有」。
# 判据不放松：仍然必须在 脊髓统.py 里找到**命令分支或步类型**之一，找不到照样算缺。
def _verb_impl(v):
    st = src["脊髓统.py"]
    return bool(re.search(r'cmd\s*==\s*"%s"' % v, st)
                or re.search(r'"kind"\s*:\s*"%s"' % v, st))


verbs_missing = [v for v in verbs if v in known and not _verb_impl(v)]

# 报告里引用的证据文件
refs = sorted(set(re.findall(r"交接[\\/](脊髓-[^\s，。；、）)`]+?\.md)", rep)))
missing_files = []
for r in refs:
    p = os.path.join(BASE, "交接", r.replace("/", os.sep))
    if not os.path.exists(p):
        missing_files.append(r)

# 版本号一致性
ver_file = io.open(os.path.join(HERE, "VERSION"), encoding="utf-8").read().strip()
heads = re.findall(r"^## (2026-\d{2}-\d{2}\.\d+)", cl, re.M)
latest_log = heads[-1] if heads else None
# 代码里的版本从 VERSION 文件读；另外核 AGENTS.md 状态块与一句话上手首行
st = io.open(os.path.join(HERE, "脊髓统.py"), encoding="utf-8").read()
ver_code = ver_file if '"VERSION"' in st or "'VERSION'" in st else None
agents = io.open(os.path.join(BASE, "AGENTS.md"), encoding="utf-8").read()
m2 = re.search(r"脊髓 v(2026-\d{2}-\d{2}\.\d+)", agents)
ver_agents = m2.group(1) if m2 else None
m3 = re.search(r"v(2026-\d{2}-\d{2}\.\d+)", doc)
ver_doc = m3.group(1) if m3 else None

out = {
    "flags_total": len(flags), "flags_missing": missing_flags,
    "verbs_missing": verbs_missing,
    "report_refs": len(refs), "refs_missing": missing_files,
    "version_file": ver_file, "version_log_latest": latest_log, "version_code": ver_code,
    "version_agents_md": ver_agents, "version_quickstart": ver_doc,
}
out["ok"] = not missing_flags and not verbs_missing and not missing_files \
    and len({ver_file, latest_log, ver_code, ver_agents, ver_doc}) == 1
print(json.dumps(out, ensure_ascii=False, indent=1))
sys.exit(0 if out["ok"] else 2)
