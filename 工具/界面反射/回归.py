# -*- coding: utf-8 -*-
"""一键回归：跑 `工具/界面反射` 下所有「文件名含『测试』且后缀 .py」的文件，逐条解析 JSON 尾行，出表格。

采集口径（2026-12-12 repair-b1 R2，指挥者裁定）：**单一来源 = `discover_test_files()`**——
目录里文件名含「测试」的 .py 一律进采集，不改代码就能新增套件。`测试清单.json` 降级为
「跳过备注表」：只允许给**已采集**的文件写跳过理由（跑的时候出一行 SKIP，理由原样进 note /
`--ci` 的 `reason`），不再决定准入；它里面写了不在采集面的名字会打 WARN，旧键「采集」「glob」
出现即 WARN（已废弃）。
判据：每条 exit 0 且自报「全过」才算过——结构化结果按自报形状分派，认三种形状：
{"pass":true…}（布尔型：pass===true 且 rc==0 才算过）、{"pass":N,"total":M}（pass==total 且 >0）、
{"pass":N,"fail":M,"fails":[…]}（M==0 且 N>0，fails 非空按红）；三种都不是就只能读文本，
读不出计数一律 FAIL（不认识不当绿）；环境依赖的（需要测试 Edge 的）找不到窗口时标 SKIP，不算失败。
用法：python 回归.py [--verbose] [--ci] [--list] [--only <正则>]
  --ci   stdout 只输出一个机器可读 JSON（ok/total/passed/failed/skipped/duration_ms/cases），
         有 failed 时退出码非 0；不打印表格与明细，便于下游节点直接消费。
  --list 只列出会跑的用例文件名（每行一个，stdout 无别的内容），不跑任何用例，退出码 0。
         列的就是采集面本身（含被跳过表点名的文件——它们跑的时候出一行 SKIP，名字仍在采集面）。
         与 `--ci` 同给时 `--list` 优先：只列名字、不跑、不输出 JSON。`--only` 0 匹配时
         一律 rc=2（`--list` 下同样，stdout 打 `no case matched`）。
  --only <正则>（可写作 --only=<正则>）
         按**用例文件名**筛（忽略大小写，逗号或 `|` 分隔多个 = 或），在拉起子进程之前筛，
         不在跑完之后过滤；只筛用例时不跑末行的「_验文档」对账，故 --ci 的 total 等于筛选条数。
         「_验文档（flag/证据/版本对账）」也可被点名：正则命中 `_验文档` 时只跑这一行对账
         （它名字里没有「测试」，不在采集面里，所以此时 files 为空属正常）。
         用例与对账都没匹配到、打印 `no case matched` 并退出码 2。
"""
import os, re, subprocess, sys, json, time

import 子进程_无窗 as 子进程      # 测试侧统一子进程助手：起进程一律不带控制台窗口

HERE = os.path.dirname(os.path.abspath(__file__))
# 2026-12-12（repair-b1 R2）：清单只当**跳过备注表**，不决定准入；准入 = discover_test_files()。
MANIFEST = os.path.join(HERE, "测试清单.json")
SKIP_HINTS = ("找不到窗口", "没有标题包含", "测试页", "远端变化")
# 2026-12-08（fix-7）：末行文档对账在表格/--ci 里的名字；--only 也可点名它。
DOC_ROW_NAME = "_验文档（flag/证据/版本对账）"

# 2026-12-05 fix-6（节点 4182 m3，复审 minor ③）：reason 里出现 `}`/`{`/截断 JSON 的不算失败文本。
# 很多测试脚本末尾打的是缩进 JSON（或直接 dump 一个 dict），以前直取最后一行 → reason="}"。
_NOISE = re.compile(r"^[\[\]{},;:]+\s*$")
_KEYLIKE = re.compile(r'^"[^"]*"\s*:')
_SCALAR = re.compile(r"^(-?\d+(\.\d+)?|true|false|null|None)\s*,?$", re.I)
_SEVERE = re.compile(r"(Traceback|\w+Error|\w+Exception|失败|拒绝|超时|不一致|不是目标|缺|FAIL)")

# 2026-12-05 fix-6（m3 补）：输出整段/单行是 JSON（缩进或紧凑）时，从字段本身取失败线索
# （why/reason/err/state/pass…），不再把 `{…}` 片段或截断 JSON 当 reason。
_INFORMATIVE = ("why", "reason", "err", "error", "fails", "missing", "state", "pass", "ok",
                "hint", "next", "matched", "far_kind", "far_class", "class_at_probe", "probe",
                "rows", "target", "alive", "hwnd")


def why_from_json(j):
    if not isinstance(j, dict):
        return ""
    bits = []
    for k in _INFORMATIVE:
        v = j.get(k)
        if v in (None, [], {}, "", 0, False):
            continue
        bits.append("%s=%s" % (k, str(v)[:70]))
        if len(bits) >= 3:
            break
    return ("输出是 JSON，取字段：" + "；".join(bits)) if bits else ""


def why_tail(out, n=2):
    """从输出里挑「读得懂的那几行」当 reason：丢掉纯结构行（{ } [ ] ,）、JSON 键行、
    孤立标量行；整行是 JSON 的换成一两个字段摘要（不把 `{…}` 片段当文本）；
    优先取带错误/失败字样的最后几行；一行都没剩就明说读不出，不冒充文本。"""
    lines = [ln.rstrip() for ln in (out or "").splitlines()]
    good = []
    for ln in lines:
        s = ln.strip()
        if not s or _NOISE.match(s) or _KEYLIKE.match(s) or _SCALAR.match(s):
            continue
        if s.startswith("{") or s.startswith("["):
            try:
                jj = json.loads(s)
            except Exception:
                continue           # 截断的 JSON 片段：不当失败文本
            summary = why_from_json(jj)
            if summary:
                good.append(summary)
            continue
        good.append(s)
    if not good:
        last = lines[-1].strip() if lines else ""
        return ("输出只有结构字符，读不出失败文本（末行 %r）" % last[:40]) if last else ""
    sev = [ln for ln in good if _SEVERE.search(ln)]
    pick = (sev or good)[-n:]
    return (" ｜ ".join(pick))[:200]


try:
    from 回执解析 import 记录 as _解析记录
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    import os as _os_hp, sys as _sys_hp
    _sys_hp.path.insert(0, _os_hp.path.dirname(_os_hp.path.abspath(__file__)))
    from 回执解析 import 记录 as _解析记录


def parse_json(out):
    """从输出里取「脚本自报结论」的那一块 JSON（脚本可能先打一堆日志再打结果）。
    2026-12-08（fix-7）：子进程的 stdout/stderr 是分开收的、run_one 里拼成一段，
    脚本的 JSON 尾行后面可能还跟着 **stderr** 的告警（如 `_测试_log不打断` 里服务线程
    打出的 `[log-degraded] …`）——旧写法把 lines[i:] 整体 loads，尾行后面有半个字就废，
    于是「pass 9 / fail 0」被判成 FAIL。改成 raw_decode：从某一行起必须是**完整、能解析
    完的 JSON 值**，它后面还有别的文本不影响；截断的 JSON 仍然解析不出来（不放过）。
    2026-12-08（close-fix-c）：还要认「文档根」，别抓嵌套。缩进 JSON 的每个 case 也是一行
    `{`，旧写法从末尾往前扫，第一个 `{` 行就是**最后那条 case**（`{"case":…,"pass":true}`）——
    于是 `{"pass":6,"total":6}` 这个根被顶掉，计数没了就掉进文本分支，5 个原本绿的用例被判红。
    现在先按「行首无缩进的 `{`」（= 文档根，多行缩进 JSON 与单行紧凑 JSON 都成立）从后往前找，
    根里没有判据键再退到任意缩进（兼容旧行为），最后才认非计数的任意对象供 why_from_json 取线索。

    2026-12-13（债 core-json-scrape-clones）：扫描 / raw_decode / 嵌套剔除这套定位逻辑
    收到 `回执解析.记录`（唯一实现，参数 含嵌套=True 只是把嵌套也交出来）。
    本函数只剩「挑哪一块」这条业务规则——那是判据语义，属于本文件，不进叶子模块。
    """
    recs, _ = _解析记录(out or "", 含嵌套=True)
    roots, nested, first_any = [], [], None
    for obj, _s, _e, 列首 in recs:
        if not isinstance(obj, dict):
            continue
        (roots if 列首 else nested).append(obj)
        if first_any is None:
            first_any = obj
    for pool in (roots, nested):
        # 从后往前：后打印的结论覆盖先前的；优先取「自报判据」的那一块（pass/total/fail）。
        for obj in reversed(pool):
            if "pass" in obj or "total" in obj:
                return obj
        if pool:
            return pool[-1]
    return first_any


def _case_ran(j):
    """这一档「有没有真的跑过 case」——只认 case 级计数，不认 total。

    review-7 C2：SKIP 的唯一合法条件是「整档没有任何 case 被执行」。判据只认自报的 **case 级**
    计数：`pass_n`（跑过并判绿的条数）+ `fail`/`fails`（跑过但判红的条数）。
      · `{"pass_n":13,"fail_n":0,"skips":["机器在忙"],"skip_n":1}` → 跑了 13 条 → True（判 PASS）
      · `{"pass_n":0,"fail_n":0,"skips":["机器在忙","无文档"],"skip_n":2}`  → 一条没跑 → False（判 SKIP）
      · `{"pass":1,"total":1,"skip":"基准脚本：不给 --url/--inproc 就什么都不做"}` → 没有 case 计数，
        无法证明跑过 → False（仍判 SKIP，不放宽成绿）
    """
    v = j.get("pass_n")
    if not isinstance(v, int) or isinstance(v, bool):
        return False
    failn = 0
    f = j.get("fail")
    if isinstance(f, int) and not isinstance(f, bool):
        failn = f
    if isinstance(j.get("fails"), list):
        failn = max(failn, len(j["fails"]))
    return (v + failn) > 0


# 2026-12-13（fix-gaterun）：运行面那 20+2 条（8 个直接键鼠动词 + act/see/text + type×2/key +
# 动.py CLI + 动作.ps1）长期不采集——只给 --mode static，等于「静态绿冒充全套绿」。
# 现在改走 --mode headless：不建任何 HWND、不抢焦点，判定链照旧真跑，三条基线（前台/可见窗/键鼠）
# 由用例自己前后取证。--mode static 的老行为原样保留，谁写 `--mode static` 还是只有静态面。
CASE_ARGS = {"测试_闸门结构.py": ["--mode", "headless"]}

# 2026-12-13 债 tst-static-gates-mutation-selftest-optin：两份档的「判据自证」（把闸改坏，
# 判定必须变红）默认不在常规回归里——单次约 105s。但**不许静默**：
#   · 常规跑：结论区固定印一行「[自证] 未验 …」，谁看回归都知道判据这次没被验；
#   · --with-selftest：真跑这两条，结果作为独立行进表，红就计入 bad。
SELFTEST_CASES = (
    ("测试_闸门结构.py", ["--mode", "static", "--mutate-static"]),
    ("测试_动作通道收口.py", ["--selftest-matrix"]),
)


def run_one(path, args=None):
    # 2026-12-12（fix-batch1 C3）：一个用例一个子进程，全部走 子进程_无窗 —— 从无控制台的宿主
    # 拉起时不再逐个闪黑框；孙进程继承隐藏控制台，整棵树都不弹窗。
    try:
        p = 子进程.跑([sys.executable, path] + list(args or []), cwd=HERE)
    except subprocess.TimeoutExpired:
        return "FAIL", None, None, "超时 600s", ""
    out = (p.stdout or "") + (p.stderr or "")
    j = parse_json(out)
    # 2026-12-12（fix-batch1 C2）：采集面收进 `契约测试.py` 之后，它的自报形状是
    # {"ok":true,"passed":45,"failed_n":0,…}（没有 pass/total）。主分派只认 "pass" 键，
    # 它会掉到文本分支被判红——「收进来却永远红」等于没收。这里单独认 ok 形状，底线不放宽：
    # ok 为真、failed_n==0、passed>0、rc==0 四者同时成立才 PASS。
    if (isinstance(j, dict) and "pass" not in j and isinstance(j.get("ok"), bool)
            and isinstance(j.get("passed"), int) and not isinstance(j.get("passed"), bool)
            and isinstance(j.get("failed_n"), int)):
        _pn, _fn = int(j["passed"]), int(j["failed_n"])
        if j["ok"] is True and _fn == 0 and _pn > 0 and p.returncode == 0:
            return "PASS", _pn, _pn, "自报 ok=true，passed=%d，failed_n=0" % _pn, out
        return "FAIL", _pn, _pn + _fn, ("自报 ok=%r，passed=%d，failed_n=%d，rc=%d"
                                        % (j["ok"], _pn, _fn, p.returncode))[:200], out
    # 2026-12-08（fix-7）：判据认脚本**自报的计数**，两种计数形状都算结构化结果：
    #   ① {"pass":N,"total":M}                     —— 老形状
    #   ② {"pass":N,"fail":M,"fails":[...]}        —— _测试_任务不变量 / _测试_log不打断 的形状
    # 以前只认 ①，② 因为缺 total 键掉到文本正则 → 45 pass / 0 fail 也被判 FAIL。
    # 认 ② 仍然守「不放过」：pass>0、fail==0、rc==0 三者同时成立才 PASS；fail=0 但 fails
    # 列了条目（自报自相矛盾）按条目数判红；rc=3 + 非空 busy + fail=0 才是脚本自报的环境忙。
    _pass = j.get("pass") if isinstance(j, dict) else None
    _bool_shape = isinstance(_pass, bool)
    _fail = j.get("fail") if isinstance(j, dict) else None
    _fail_ok = isinstance(_fail, int) and not isinstance(_fail, bool)
    # 2026-12-08（close-fix-c）：判据按**自报形状**分派，先认形状再判绿红。
    #   ① 布尔型 {"pass": true}（可带 case/got/want…）—— 一条用例自报「我过了/没过」；
    #   ② 计数型 {"pass":N,"total":M} / {"pass":N,"fail":M,"fails":[…]}；
    #   两种都没有、只能读到文本 → 仍走下面的文本分支（不许放宽成「不认识就当绿」）。
    if isinstance(j, dict) and "pass" in j and (_bool_shape or "total" in j or _fail_ok):
        # 2026-12-05 fix-9（复审 m2）：「空跑」不是 PASS。基准脚本不给 --url/--inproc 时输出
        # {"pass":1,"total":1,"skip":"基准脚本：不给 … 就什么都不做"} 且 rc=0，
        # 以前被算成 1/1 PASS——表格里那一行通过数是假的。
        # 跳过标记的三种写法见下（2026-12-12 review-4 C1：字符串 skip / 列表 skips / 计数 skip_n；
        # bool 型 skip 仍然不算——那是开关，不是「这次没真跑」的理由）。
        # 2026-12-05 fix-10（复审 m1）：还必须 rc==0——先打印 {"skip":…} 再崩溃退出的是 FAIL；
        # 崩溃前吐个 skip 就记 SKIP 等于给假绿留门。
        _sk = j.get("skip")
        # 2026-12-12（review-4 C1，节点 f91ef855）：跳过意图有三种写法，以前只认**字符串型**
        # skip。`测试_OCR定位.py` 这类脚本自报的是「计数型」——{"pass":true,"skips":[...],"skip_n":N}
        # ——取不到字符串就掉进下面的布尔分支，SKIP 被记成 PASS（复审实测：perf 档为「机器在忙」
        # 跳过时回归仍打 PASS，等于给假绿留门）。现在三条都认：
        #   skip=字符串理由 / skips=[理由…] / skip_n=N（条数）。
        # 仍然守 fix-10 的底线：只有 rc==0 才算跳过（先打印 skip 再崩溃的是 FAIL），
        # 且自报了失败条目时不许被跳过意图盖掉（fail>0 或 fails 非空 → 不按 SKIP 处理）。
        _sk_list = j.get("skips")
        _sk_n = j.get("skip_n")
        # 计数形状要用到的两个数（下面是字符串/布尔/计数三形状共用的判断，先算出来不重复解析）。
        _count_shape = isinstance(_pass, int) and not isinstance(_pass, bool)
        passed_n = int(_pass) if _count_shape else 0
        try:
            _total = int(j["total"]) if "total" in j else None
        except Exception:
            _total = None
        _sk_why = ""
        if isinstance(_sk, str) and _sk.strip():
            _sk_why = _sk.strip()
        elif isinstance(_sk_list, list) and [x for x in _sk_list if str(x).strip()]:
            _sk_why = "；".join(str(x).strip() for x in _sk_list if str(x).strip())
        elif isinstance(_sk_n, int) and not isinstance(_sk_n, bool) and _sk_n > 0:
            _sk_why = "%d 条（只给了条数，没给理由）" % _sk_n
        _sk_blocks = ((_fail_ok and _fail > 0)
                      or (isinstance(j.get("fails"), list) and bool(j["fails"]))
                      # 2026-12-12（review-4 C1）：布尔型自报 pass=false（这条用例/这档自报红了）
                      # 也不许被跳过意图盖掉。以前这里只看 fail 整数键，`测试_OCR定位.py` 那种
                      # {"pass": false, "skips": ["忙"]} 会被判成 SKIP —— 有红还记空跑的假绿。
                      or (_bool_shape and _pass is False)
                      # 计数型 {"pass":N,"total":M}：N<M 就是有红。
                      or (_count_shape and _total is not None and passed_n < _total))
        # review-7 C2（判定语义，指挥者裁定）：case 级 SKIP 只说明「这一档少跑了几条」，不许把同档
        # 其它 case 的 PASS 一起吞掉。旧逻辑只要自报跳过就整档判 SKIP —— 复审实测：OCR 档
        # 13 条 PASS + 1 条 SKIP（机器在忙）被记成 SKIP，等于把已经跑绿的档藏成「没跑」。
        # 新口径（唯一规则，写在这里，别的分支不许再判 SKIP）：
        #   ① 整档没有任何 case 被执行（自报了 case 计数 pass_n，且 pass_n + fail_n == 0）→ SKIP；
        #   ② 有 case 跑了 → 按 case 结果累加判 PASS/FAIL，跳过理由并进 note（不压 PASS）；
        #   ③ 自报失败（fail>0 / fails 非空 / pass=false）永远压过跳过意图 —— 由 _sk_blocks 挡；
        #   ④ 没有 case 计数（老形状：{"pass":1,"total":1,"skip":"什么都不做"}，如基准脚本）→
        #      无法证明有 case 跑过，仍判 SKIP（不放宽成绿）。
        _sk_suffix = ("；另有跳过：%s" % _sk_why[:120]) if _sk_why else ""
        if _sk_why and p.returncode == 0 and not _sk_blocks and not _case_ran(j):
            return "SKIP", None, None, ("整档没有 case 被执行：" + _sk_why)[:200], out
        if _bool_shape:
            # 布尔型：pass === true 且 rc === 0 → 绿；pass !== true → 红（rc!=0 也红）。
            # 2026-12-12（review-4 C1）：「pass 说 true、fails 里却列着条目」= 自报自相矛盾，
            # 按条目判红（以前只看 pass 布尔值，这种尾巴会被判绿）。
            _contra = ((isinstance(j.get("fails"), list) and bool(j["fails"]))
                       or (_fail_ok and _fail > 0))
            if _pass is True and p.returncode == 0 and not _contra:
                return "PASS", None, None, ("自报 pass=true（布尔型）" + _sk_suffix)[:200], out
            _why = why_from_json(j) or ("自报 pass=%r，rc=%d" % (_pass, p.returncode))
            if _contra and _pass is True:
                _why = ("自报 pass=true 但 fails/fail 里有失败条目；" + str(_why))[:200]
            return "FAIL", None, None, (("自报 pass=true 但 rc=%d；" % p.returncode
                                         if _pass is True and not _contra else "") + _why)[:200], out
        passed = int(j["pass"])
        fails = j.get("fails") or []
        if "total" in j:
            total = int(j["total"])
        else:
            failn = int(_fail)
            # 自报自相矛盾：计数说 0 条失败，fails 里却列着条目 —— 按条目数判，不按计数判。
            if failn == 0 and fails:
                failn = len(fails)
            total = passed + failn
        # 计数型：fail>0 或 fails 非空 → 红；pass==0 且 total==0 → 红；rc!=0 → 红。
        # （给了 total 但 fails 里还有条目 = 自报自相矛盾，同样按红，不放过去。）
        status = "PASS" if (p.returncode == 0 and passed == total and total > 0
                            and not fails) else "FAIL"
        note = _sk_suffix.lstrip("；") if status == "PASS" else ""
        if status == "FAIL":
            if p.returncode == 3 and j.get("busy") and not fails:
                # 脚本自己 exit 3 + busy 非空：环境忙（她正在用键鼠），不是缺陷。
                return "SKIP", passed, total, ("脚本自报环境忙（busy %d 条）：%s"
                                               % (len(j["busy"]), str(j["busy"][:2])))[:200], out
            # 2026-12-05 fix-6（m3）：汇总 JSON 里已经有失败明细时，reason 不能只剩
            # 「退出码非 0 / pass != total」——把那几条 case 的名字/原因抄进来。
            names = []
            for x in (fails or [])[:3]:
                if isinstance(x, dict):
                    names.append(str(x.get("case") or x.get("name") or x.get("why") or "")[:60])
                else:
                    names.append(str(x)[:60])
            note = ("%d/%d 通过；失败：%s" % (passed, total, "；".join([y for y in names if y]))
                    if names else "%d/%d 通过（汇总里没给失败明细）" % (passed, total))
        return status, passed, total, note, out
    # 文本型结果："4/4 PASS" 或 "失败 0 条"
    m = re.search(r"(\d+)/(\d+)\s*PASS", out)
    if m:
        passed, total = int(m.group(1)), int(m.group(2))
        return ("PASS" if (p.returncode == 0 and passed == total) else "FAIL"), passed, total, "", out
    m2 = re.search(r"失败\s*(\d+)\s*条", out)
    if m2 and p.returncode == 0:
        return ("PASS" if int(m2.group(1)) == 0 else "FAIL"), None, None, "失败 %s 条" % m2.group(1), out
    # unittest 风格
    if "OK" in out and p.returncode == 0 and "FAILED" not in out:
        return "PASS", None, None, "unittest OK", out
    hint = next((h for h in SKIP_HINTS if h in out), None)
    # 2026-12-05 fix-6（m3）：末行常常是缩进 JSON 的 `}` —— 换成 why_tail 挑真读得懂的文本；
    # 整段只有 JSON 结构时再从 JSON 字段取线索。
    tail = why_tail(out)
    if (not tail) or tail.startswith("输出只有结构字符"):
        tail = why_from_json(j) or (
            "rc=%d；输出只有 JSON 结构、读不出 PASS/失败计数（顶层键：%s）"
            % (p.returncode, ",".join(list(j)[:8]) if isinstance(j, dict) else "?"))
    return ("SKIP" if (hint and p.returncode != 0) else "FAIL"), None, None, tail, out


def parse_only(argv):
    """从 argv 里取 --only 的值。返回 (正则串 or None, 错误 or None)。"""
    raw = None
    for i, a in enumerate(argv):
        if a == "--only":
            nxt = argv[i + 1] if i + 1 < len(argv) else None
            if nxt is None or nxt.startswith("--"):
                return None, "--only 后面要跟一个正则（如 --only \"任务|闸\"）"
            raw = nxt
        elif a.startswith("--only="):
            raw = a.split("=", 1)[1]
    return raw, None


def compile_only(raw):
    """把 --only 的原始串编成正则（逗号/`|` 分隔多个，忽略大小写）。返回 (rx or None, 错误 or None)。"""
    if raw is None:
        return None, None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return None, "--only 给的是空正则"
    try:
        return re.compile("|".join("(?:%s)" % p for p in parts), re.I), None
    except re.error as e:
        return None, "--only 正则不合法：%s" % e


def load_skip_table():
    """读 测试清单.json 的「跳过」映射：文件名 → 跳过理由。

    2026-12-12（repair-b1 R2，指挥者裁定）：清单**不再决定准入**，只允许给已采集的文件写
    跳过理由。返回 (跳过字典, 备注字典, 错误)；文件缺 / 坏 JSON / 「跳过」不是对象都算错，
    由调用方打 WARN 后**全部照跑**（不静默少跑，也不静默全跳）。
    """
    empty = ({}, {})
    try:
        with open(MANIFEST, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError as e:
        return empty[0], empty[1], "读不到 测试清单.json：%s" % e
    except ValueError as e:
        return empty[0], empty[1], "测试清单.json 不是合法 JSON：%s" % e
    if not isinstance(doc, dict):
        return empty[0], empty[1], "测试清单.json 顶层不是对象"
    skips = doc.get("跳过") or {}
    notes = doc.get("备注") or {}
    if not isinstance(skips, dict):
        return empty[0], empty[1], "测试清单.json 的「跳过」不是对象（文件名 → 理由）"
    if not isinstance(notes, dict):
        return empty[0], empty[1], "测试清单.json 的「备注」不是对象（文件名 → 备注）"
    return ({str(k): str(v) for k, v in skips.items()},
            {str(k): str(v) for k, v in notes.items()}, None)


def discover_test_files():
    """采集的**唯一来源**：目录内文件名含「测试」且有 .py 后缀的文件（排序返回）。

    2026-12-12（repair-b1 R2）：以前这里是「发现存在但没进采集的套件」，准入另由 glob +
    清单「采集」数组决定——新写的 `测试_弹窗判据.py` / `测试_落盘.py` 只能被打成 WARN。
    现在它就是采集面本身：加一个 测试_xxx.py 进目录即进采集，不需要改 回归.py、不需要登记。
    """
    out = []
    try:
        names = os.listdir(HERE)
    except OSError:
        return out
    for fn in names:
        if fn.endswith(".py") and "测试" in fn and os.path.isfile(os.path.join(HERE, fn)):
            out.append(fn)
    return sorted(out)


def main():
    ci = "--ci" in sys.argv
    verbose = ("--verbose" in sys.argv) and not ci
    want_list = "--list" in sys.argv
    with_selftest = "--with-selftest" in sys.argv
    t0 = time.perf_counter()
    raw_only, err = parse_only(sys.argv[1:])
    if err:
        sys.stderr.write(err + "\n")
        return 2
    rx, err = compile_only(raw_only)
    if err:
        sys.stderr.write(err + "\n")
        return 2
    warnings = []

    def _warn(msg):
        warnings.append(msg)
        sys.stderr.write("WARN " + msg + "\n")

    # 2026-12-12（repair-b1 R2，指挥者裁定）：采集只有一条路——文件名含「测试」的 .py 全部进。
    # 以前这里是 glob（_测试_*2026*）+ 清单「采集」数组两路拼，新写的套件只能被打成 WARN；
    # 现在 测试清单.json 只提供跳过理由，谁都不许再拿它当准入表。
    _collected_names = discover_test_files()
    all_files = [os.path.join(HERE, n) for n in _collected_names]
    _skips, _notes, _sk_err = load_skip_table()
    if _sk_err:
        _warn("跳过表不可用（%s），本次全部照跑" % _sk_err)
    _collected_set = set(_collected_names)
    for _name in sorted(_skips):
        if _name not in _collected_set:
            _warn("跳过表里的 %s 不在采集面（不是含『测试』的 .py），这条理由无效" % _name)
    for _name in sorted(_notes):
        if _name not in _collected_set:
            _warn("备注里的 %s 不在采集面，这条备注不会出现在读数里" % _name)
    # 旧键「采集」「glob」已废弃：还留着就是「换了个地方决定准入」，必须出声而不是静默生效。
    try:
        with open(MANIFEST, encoding="utf-8") as _mf:
            _mf_doc = json.load(_mf)
        for _dead in ("采集", "glob"):
            if isinstance(_mf_doc, dict) and _dead in _mf_doc:
                _warn("测试清单.json 里的「%s」已废弃（准入 = 文件名含『测试』的 .py，"
                      "清单只写跳过理由），本次忽略该键" % _dead)
    except (OSError, ValueError):
        pass
    # 2026-12-08（节点 d5894fb0）：筛选在拉起子进程之前做，不在跑完之后过滤。
    files = [f for f in all_files if rx.search(os.path.basename(f))] if rx is not None else all_files
    # 2026-12-08（fix-7）：末行对账 `_验文档_20261128.py` 不是 `_测试_*` 文件，但它是
    # 一行独立结论，必须能单独点名跑/单独复验——`--only` 命中 "_验文档" 就只跑它。
    doc = os.path.join(HERE, "_验文档_20261128.py")
    doc_selected = bool(rx is not None and (rx.search("_验文档") or rx.search(DOC_ROW_NAME)))
    # 2026-12-08（fix-2 m1）：--list 与 --only 同给且 0 匹配时也走 rc=2，别静默 0。
    # fix-7：命中 "_验文档" 时 files 为空是正常的（它不在 _测试_* 里），不算 0 匹配。
    if rx is not None and not files and not doc_selected:
        print("no case matched")
        sys.stderr.write("--only 没匹配到任何用例文件（共 %d 个）\n" % len(all_files))
        return 2
    if want_list:
        for f in files:
            print(os.path.basename(f))
        return 0
    rows, bad = [], 0
    # 2026-12-06（fix-1）：只加读数——每例耗时，用于把总耗时变化归因到具体用例；判据不变。
    ms_by_name = {}

    def add_row(name, status, passed, total, note, out=""):
        rows.append((name, status, passed, total, note))
        if not ci and (verbose or status == "FAIL"):
            print("----", name, status)
            print(out[-1000:])

    for f in files:
        name = os.path.basename(f)
        _t_one = time.perf_counter()
        # 跳过理由只来自 测试清单.json 的「跳过」表（原写死在这里的两条老口径已搬进清单）：
        # 理由原样进 note / --ci.reason，表格里是一行可见的 SKIP —— 不是从采集面里消失。
        _skip_reason = _skips.get(name)
        if _skip_reason:
            add_row(name, "SKIP", None, None, _skip_reason)
            ms_by_name[name] = 0
            continue
        status, passed, total, note, out = run_one(f, CASE_ARGS.get(name))
        ms_by_name[name] = int(round((time.perf_counter() - _t_one) * 1000))
        add_row(name, status, passed, total, note, out)
        if status == "FAIL":
            bad += 1
    # 2026-12-13 债 tst-static-gates-mutation-selftest-optin：判据自证（把闸改坏 → 判定必须红）。
    # 默认不跑（约 105s），但结论里一定会有 [自证] 那一行；--with-selftest 才真跑。
    if with_selftest:
        for _s_name, _s_args in SELFTEST_CASES:
            _t_s = time.perf_counter()
            try:
                _sp = 子进程.跑([sys.executable, os.path.join(HERE, _s_name)] + list(_s_args),
                               cwd=HERE, timeout=900)
                _s_rc = _sp.returncode
                _s_tail = ((_sp.stdout or "") + (_sp.stderr or "")).strip().splitlines()
                _s_note = (_s_tail[-1] if _s_tail else "")[:200]
            except subprocess.TimeoutExpired:
                _s_rc, _s_note = 1, "超时 900s"
            _s_row = "[自证] " + _s_name
            rows.append((_s_row, "PASS" if _s_rc == 0 else "FAIL", None, None, _s_note))
            ms_by_name[_s_row] = int(round((time.perf_counter() - _t_s) * 1000))
            if _s_rc != 0:
                bad += 1
    _selftest_line = ("[自证] 变异自证：本次已验（上表 [自证] 两行）" if with_selftest else
                      "[自证] 判据自证**未验**（加 --with-selftest 才跑：把闸改坏，判定会不会红）")

    if os.path.exists(doc) and (rx is None or doc_selected):
        _t_doc = time.perf_counter()
        p = 子进程.跑([sys.executable, doc], cwd=HERE, timeout=300)
        j = parse_json((p.stdout or "") + (p.stderr or "")) or {}
        okd = bool(j.get("ok"))
        note = "refs %s / flags %s" % (j.get("report_refs"), j.get("flags_total"))
        # 2026-12-08（fix-7）：FAIL 时 reason 要说清是哪一项对不上——以前只有两个计数，
        # 看不出「文档写了代码里没有的 flag」还是「版本五处不齐」。
        _miss = []
        if j.get("flags_missing"):
            _miss.append("文档写了但代码里没有的 flag：" + ",".join(j["flags_missing"][:8]))
        if j.get("verbs_missing"):
            _miss.append("文档写了但代码里没有的动词：" + ",".join(j["verbs_missing"][:8]))
        if j.get("refs_missing"):
            _miss.append("报告引用的证据文件不在盘：" + ",".join(j["refs_missing"][:5]))
        _vers = [("file", j.get("version_file")), ("log", j.get("version_log_latest")),
                 ("code", j.get("version_code")), ("agents", j.get("version_agents_md")),
                 ("quickstart", j.get("version_quickstart"))]
        if len({v for _, v in _vers}) > 1:
            _miss.append("版本五处不齐：" + " / ".join("%s=%s" % kv for kv in _vers))
        if _miss:
            note = (note + "；" + "；".join(_miss))[:300]
        rows.append((DOC_ROW_NAME, "PASS" if okd else "FAIL", None, None, note))
        ms_by_name[DOC_ROW_NAME] = int(round((time.perf_counter() - _t_doc) * 1000))
        if not okd:
            bad += 1
            if not ci:
                print("---- 文档对账 FAIL")
                print(((p.stdout or "") + (p.stderr or ""))[-800:])

    npass = sum(1 for r in rows if r[1] == "PASS")
    nskip = sum(1 for r in rows if r[1] == "SKIP")
    duration_ms = int(round((time.perf_counter() - t0) * 1000))

    if ci:
        cases = []
        for name, status, passed, total, note in rows:
            item = {"name": name,
                    "status": {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped"}.get(status, "failed")}
            if item["status"] == "failed":
                item["reason"] = (note or "退出码非 0 / pass != total")[:200]
            elif item["status"] == "skipped":
                item["reason"] = (note or "环境依赖，跳过")[:200]
            if passed is not None:
                item["passed"], item["total"] = passed, total
            item["ms"] = ms_by_name.get(name)
            cases.append(item)
        print(json.dumps({"ok": bad == 0, "total": len(rows), "passed": npass,
                          "failed": bad, "skipped": nskip, "duration_ms": duration_ms,
                          "selftest": "ran" if with_selftest else "unverified",
                          "warn_n": len(warnings), "warnings": warnings,
                          "cases": cases}, ensure_ascii=False))
        return 0 if bad == 0 else 1

    print("")
    print("%-46s %-5s %s" % ("测试", "结果", "通过/总数"))
    for name, status, passed, total, note in rows:
        cnt = ("%s/%s" % (passed, total)) if passed is not None else (note or "")
        print("%-46s %-5s %s" % (name[:46], status, cnt))
    print("")
    print("合计 %d 条：PASS %d / FAIL %d / SKIP %d" % (len(rows), npass, bad, nskip))
    print(_selftest_line)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
