# 生成物，勿手改；源=工具/界面反射/动词参数.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""动词参数 —— 脊髓统 CLI 的**唯一**参数解析入口（债 core-argv-side-parsers）。

为什么要它
----------
改前 `脊髓统.py` 里同一组命令行被解析了七八遍：
  · 全局 `arg()/has()`（读整条 sys.argv，`list.index` 找第一次出现）
  · `_arg_gate()` 的扫描器（`sys.argv[2:]`）
  · `find` 分支自己的 `_FIND_FLAGS` 白名单 + 自己的 `--help` + 自己的"不认识"文案
  · `task_cmd()` 的 `_flag/_has/_pos`（只看 `sys.argv[3:]`）
  · `type` 分支那个 `while _i < len(sys.argv)` 位置参数扫描
  · `plan_cmd()` 的"第一个非 -- token 就是子命令"
  · `--rel` / `--set` / `--repeat-window` 各自 `enumerate(sys.argv)` 摸值
  · `MODE` 在 import 期直接 `"--careful" in sys.argv`

后果（改前实测，见 .superworker/issues/repair/20261213/fix-argv.md 自证 A）：
  · `type --text --json` 把全局开关当成了要打的字（would_type="--json", chars=6），
    同时 `--json` 又照旧生效（回执 folded=false/fold_skipped=json）——一个 token 被解释了两次。
  · 缺必填参数有四种口径：`find` 无参 rc=1 真的拿空名字去搜了；`elements` 无参 rc=2 但先吐
    裸字符串（靠 no_receipt 兜底）；`type` rc=2 用 reason+hint；`task/mem` rc=2 用 error+reason=failed。
  · `--help` 只有 find 有；`status --help` / `verbs --help` 直接执行了动词，看不到帮助。

它做什么
--------
一次扫描 → 一个 `视图`；所有读取都问这个视图：
  · `取值(name, default)` / `有(name)`   —— 替换 `arg()/has()`，语义对**位置正确**的调用完全不变
  · `位置()` / `子命令(known)`           —— 替换 task/plan 手写的位置扫描
  · `闸(verb, argv, ...)`                —— 未知参数与缺必填的**唯一**判据与**唯一**文案模板
  · `帮助(verb, ...)`                    —— 全局开关 + 本动词参数，一张表出

设计约束（不许破）
------------------
1. 老命令行一字不改仍能用：取值规则与旧 `arg()` 一致——`--k` 后面那个 token 就是值（即使它以
   `--` 开头），除非下一个 token 是**已登记的开关**。后者正是"二次解释"的修复点。
2. `sys.argv` 会被 `_handle_apply()` / plan 的 `_run_verb_inproc()` 临时改写；视图按
   `tuple(sys.argv)` 缓存，argv 一变就重解析，没有缓存失效问题。
3. 本模块不 import 脊髓统（脊髓统 import 它），也不 import 任何 GUI/动作层——叶子模块。
"""

# ── 参数类型／单位／默认值：**单源** ────────────────────────────────────────────
# 类型： "switch"=不带值的开关；"str"/"int"/"float"=取值。
# 单位写清楚，是因为改前同一个"超时"在不同动词里一处按毫秒读、一处按秒读
# （find 的 --deadline-ms 是 ms，--timeout-find 是 s，elements 的 --timeout-ms 是 ms 且默认 8000）。
# 默认值写在这里 = 全文件唯一的一份；调用点要默认值就问 默认(verb, name)。
参数定义 = {
    # 值类：窗口/目标
    "window": {"类型": "str", "默认": "", "说明": "窗口标题片段；@fg 表示前台窗"},
    "hwnd": {"类型": "int", "默认": None, "说明": "窗口句柄（与 --window 二选一）"},
    "name": {"类型": "str", "默认": "", "说明": "控件名 / 计划名 / 模板名（按动词解释）"},
    "text": {"类型": "str", "默认": "", "说明": "可见文字 / 要打的字（按动词解释）"},
    "cls": {"类型": "str", "默认": "", "说明": "控件类名"},
    "by": {"类型": "str", "默认": "auto", "说明": "定位通道 auto|uia|web|vision|tpl|text|ocr"},
    "selector": {"类型": "str", "默认": "", "说明": "网页 CSS 选择器"},
    "nth": {"类型": "int", "默认": 0, "说明": "同名候选里取第几个（0=第一个）"},
    "depth": {"类型": "int", "默认": 10, "说明": "控件树深度"},

    # 值类：坐标
    "x": {"类型": "int", "默认": None, "说明": "屏幕 X"},
    "y": {"类型": "int", "默认": None, "说明": "屏幕 Y"},
    "x2": {"类型": "int", "默认": None, "说明": "拖拽终点 X"},
    "y2": {"类型": "int", "默认": None, "说明": "拖拽终点 Y"},
    "from": {"类型": "str", "默认": "", "说明": "拖拽起点 x,y"},
    "to": {"类型": "str", "默认": "", "说明": "拖拽终点 x,y"},
    "rect": {"类型": "str", "默认": "", "说明": "矩形 x,y,w,h"},

    # 值类：时间预算（单位一律写明）
    "timeout-ms": {"类型": "int", "默认": 8000, "单位": "ms", "说明": "元素树整体预算"},
    "uia-timeout": {"类型": "float", "默认": 2.0, "单位": "s", "说明": "UIA 单次查询上限"},
    "text-timeout": {"类型": "float", "默认": 2.0, "单位": "s", "说明": "文字层单次查询上限"},
    "deadline-ms": {"类型": "float", "默认": None, "单位": "ms", "说明": "find 总预算（毫秒）"},
    "timeout-find": {"类型": "float", "默认": 4.0, "单位": "s", "说明": "find 总预算（秒，旧名）"},
    "budget-ms": {"类型": "int", "默认": None, "单位": "ms", "说明": "整条链/单步预算"},
    "wait-effect-ms": {"类型": "int", "默认": None, "单位": "ms", "说明": "等效果出现的上限"},
    "settle": {"类型": "int", "默认": 0, "单位": "ms", "说明": "动作后静置"},
    "retry": {"类型": "int", "默认": None, "说明": "重试次数"},
    "cap": {"类型": "int", "默认": None, "说明": "差异像素上限"},
    "thr": {"类型": "int", "默认": None, "说明": "差异阈值"},
    "min-score": {"类型": "float", "默认": None, "说明": "模板最低相似度"},
    "gap": {"类型": "int", "默认": 260, "单位": "ms", "说明": "菜单逐级间隔"},
    "amount": {"类型": "int", "默认": 3, "说明": "滚动格数"},
    "repeat-window": {"类型": "float", "默认": 6.0, "单位": "s", "说明": "同点重复点击的抑制窗口"},
    "repeat-cap": {"类型": "int", "默认": 3, "说明": "抑制窗口内同点最多点几次"},

    # 值类：任务/租约/计划
    "task": {"类型": "str", "默认": "", "说明": "任务 id"},
    "task-id": {"类型": "str", "默认": "", "说明": "任务 id（长名）"},
    "owner": {"类型": "str", "默认": "", "说明": "归属是谁（跨会话必填）"},
    "parent": {"类型": "str", "默认": "", "说明": "父任务 id"},
    "lease-id": {"类型": "str", "默认": "", "说明": "租约 id"},
    "ttl": {"类型": "float", "默认": None, "单位": "s", "说明": "租约时长"},
    "op": {"类型": "str", "默认": "list", "说明": "子操作名"},
    "reason": {"类型": "str", "默认": "", "说明": "--allow-now 的显式理由"},
    "file": {"类型": "str", "默认": "", "说明": "来源文件"},
    "step": {"类型": "str", "默认": "", "说明": "只跑某一步"},
    "key": {"类型": "str", "默认": "", "说明": "键名"},
    "keys": {"类型": "str", "默认": "", "说明": "键序列"},
    "dir": {"类型": "str", "默认": "", "说明": "滚动方向"},
    "kind": {"类型": "str", "默认": "", "说明": "种类"},
    "tag": {"类型": "str", "默认": "", "说明": "标签"},
    "want": {"类型": "str", "默认": "", "说明": "想要什么"},
    "page": {"类型": "str", "默认": "", "说明": "页面"},
    "path": {"类型": "str", "默认": "", "说明": "菜单路径 / 文件路径"},
    "since": {"类型": "str", "默认": "", "说明": "事件起点"},
    "act": {"类型": "str", "默认": "", "说明": "窗口消息动作"},
    "handle": {"类型": "str", "默认": "", "说明": "元素句柄 token"},
    "seconds": {"类型": "num", "默认": None, "单位": "s",
                "说明": "看多久/等多久（默认按动词不同，见 动词默认：observe 5、wait 1、record 1）"},

    # 开关类
    "dry": {"类型": "switch", "说明": "只判前置，不产生动作"},
    "json": {"类型": "switch", "说明": "回执不折叠"},
    "full": {"类型": "switch", "说明": "回执给全量"},
    "receipt": {"类型": "switch", "说明": "走统一回执"},
    "careful": {"类型": "switch", "说明": "认真慢路（不可逆/对外）"},
    "fast": {"类型": "switch", "说明": "无脑快路"},
    "help": {"类型": "switch", "说明": "看帮助"},
    "refind": {"类型": "switch", "说明": "句柄失效时重定位"},
    "no-snap": {"类型": "switch", "说明": "失败不留快照"},
    "parse-only": {"类型": "switch", "说明": "只解析不执行"},
}

# 每个动词对默认值的覆盖——**显式登记**，一眼能看见不一致并写明为什么。
# 改前这些数字散落在函数体里（"5"/"1"/"8000"/"4"），同名不同默认且没有一处能一次看全。
动词默认 = {
    "observe": {"seconds": 5},       # 观察窗口：看一段事件流，5s 够读出节奏
    "wait": {"seconds": 1},          # 等多久：默认 1s。改前是硬写在 wait 分支里的 "1"，
                                     # 与 observe 的 5 同名不同默认，也没有一处能同时看到两个数
    "record": {"seconds": 1},        # 单次采样间隔：只要落在两帧之间，1s 就够
    "elements": {"timeout-ms": 8000},
    "find": {"timeout-find": 4.0, "deadline-ms": None},
}

# 单位表：同名参数在不同动词若单位不同，这里必须写死并解释（防止"6 秒被当 6 毫秒"）。
单位说明 = {
    "timeout-ms": "ms", "deadline-ms": "ms", "budget-ms": "ms", "wait-effect-ms": "ms",
    "settle": "ms", "timeout-find": "s", "uia-timeout": "s", "text-timeout": "s", "ttl": "s",
}

# 必填声明：只有**改前就已经硬报错**的动词才登记（不新造必填，免得老调用被拦）。
# 组 = 任意一个给了就算满足（"window|hwnd"）；每条自带 why/next，但**模板**只有一套。
必填 = {
    "elements": [{"组": ("window", "hwnd"), "why": "elements 需要 --window <窗口名> 或 --hwnd <句柄>",
                  "next": "elements --window <标题片段>，或 elements --hwnd <句柄>"}],
    "type": [{"组": ("text",), "why": "type 没有要打的字（--text 为空）",
              "next": "写法：type --window <标题> --text \"要打的字\""}],
    "verify": [{"组": ("text",), "why": "verify 没有要核对的字（--text 为空）",
                "next": "写法：verify --window <标题> --text \"期望的字\""}],
    # 改前 settext 的文案是「settext 需要 --window 与 --name」一句话，但只在两个都缺时才这么说；
    # 只缺 --name 时它也说同一句（其实是错的）。这里按参数各一条，缺哪个说哪个。
    "settext": [{"组": ("window",),
                 "why": "settext 需要 --window <标题片段>",
                 "next": "写法：settext --window <标题> --name <控件名> --text \"字\""},
                {"组": ("name",), "why": "settext 需要 --name <控件名>",
                 "next": "写法：settext --window <标题> --name <控件名> --text \"字\""}],
    "mem": [{"组": ("task", "task-id"), "why": "要给 --task <id>（scratch 按任务落盘）",
             "next": "mem --task <任务id> --stats"}],
}

# 内置开关（脊髓统 import 时会用 配置() 覆盖成它自己的全集）
# 这份列表不是手拍的：按源里 `has("--X")` / `"--X" in sys.argv` 与 `arg("--X")` 的**实际读法**
# 求差集算出"只当开关用"的那批（`keys/kind/tpl` 两种读法都有 → 按带值处理；带值时也记进 flags，
# 所以 `has()` 照样成立）。`rel` 只当开关用：它的两个数走位置参数（见 相对坐标 段）。
# `repeat-window / repeat-cap / settle / handle / try / set / pick …` 都是**带值**的，
# 谁把它们写进开关表，`arg("--handle")` 就会当场变空——这是本文件最容易踩的一脚。
_开关 = frozenset({
    "all", "allow-covering", "allow-now", "allow-repeat", "allow-write", "b", "careful",
    "click", "cursor", "dismiss", "dry", "elem-state", "ensure-edit", "exact",
    "expect-no-effect", "fast", "fg", "force", "full", "fuzzy", "guard-same", "help", "hud",
    "json", "keep-going", "learn", "list", "lite", "neg-selftest", "no-model", "no-snap",
    "no-try", "no-verify", "no-write", "parse-only", "ps-motor", "receipt", "rel", "replace",
    "retry", "stable", "stats", "strict-type", "table", "takeover", "write",
})
_开关前缀 = ("allow-", "no-", "guard-")
# 前缀里的例外：名字虽以 no- 开头，实际是**取值**参数（写进开关表就会被吃掉一个 token）。
_前缀例外 = frozenset({"no-change-frames"})
_通用 = frozenset()

_未给 = object()

# 帮助里的说明：动词特有的那句话（改前只写在 find 自己的帮助里，现在跟着动词走）
_通用注 = ("全局开关（--json/--full/--dry/--careful/--fast/--help/--window/--owner …）在每个动词里"
           "语义一致，由 动词参数.py 统一解析；参数不对时统一 rc=2，回执带 "
           "reason=unknown_arg|missing_arg 与 usage。")
动词注 = {
    "find": "--text 是 --name 的别名（同一个字段、同一套判据）；--by ocr 时用 --text 更自然；"
            "两个同时给且不同 → rc=2。",
    "type": "--text 缺失即 rc=2（reason=missing_arg），不会拿位置参数凑；"
            "--text 后面跟别的旗标时，那个旗标按旗标算，不会变成要打的字。",
    "elements": "--window 与 --hwnd 二选一即可；--timeout-ms 是毫秒（默认 8000），"
                "find 的 --timeout-find 是秒（默认 4）——单位不同，别混。",
    "observe": "--seconds 默认 5（看一段事件流），record 的同名参数默认 1（单次采样间隔）。",
    "record": "--seconds 默认 1（单次采样间隔），observe 的同名参数默认 5（看一段事件流）。",
}
特殊用法 = {
    "find": "python 脊髓统.py find --window <标题片段> --name <控件名> | --text <可见文字> "
            "[--by auto|uia|ocr|web|tpl|text]",
    "type": "python 脊髓统.py type --window <标题片段> --text \"要打的字\" [--dry]",
}


def 配置(通用=None, 开关=None, 前缀=None):
    """脊髓统 在 import 时把自己的 `_UNIVERSAL_ARGS` / `_SWITCH_HINT` 交进来。

    这样做而不是让本模块 import 脊髓统：本模块要能单独被测试 import（叶子模块，无副作用）。
    `开关` 只是**补充**，不是替换——谁把带值旗标塞进来都会让 `arg()` 变空，这里取并集不踩坑。
    """
    global _开关, _通用, _开关前缀
    if 开关 is not None:
        _开关 = _开关 | frozenset(开关)
    if 通用 is not None:
        _通用 = frozenset(通用)
    if 前缀 is not None:
        _开关前缀 = tuple(前缀)
    _缓存[0] = None


def _是开关(name):
    """只认"不带值"的旗标。**不许**把 `_通用`（全局旗标全集）算进来——那张表里
    `--window/--handle/--owner/--reason/--tpl/--interface/--lease-id/--trace-parent` 都是**带值**的，
    算进来就等于 `arg("--window")` 当场变空（2026-12-13 实测踩过：elements 给了 --window 还说缺参）。
    开关全集在 `_开关`，前缀类由 `_开关前缀` 兜，取值类一律不当开关。"""
    if name in _前缀例外:
        return False
    return name in _开关 or name.startswith(_开关前缀)


def _裸(names):
    """把 `--x` / `x` 统一成 `x`，比较与渲染都走这一处。"""
    return frozenset(str(n).lstrip("-") for n in (names or ()))


class 视图(object):
    """一次扫描的结果。只读；所有动词都问它，不再各扫 sys.argv。"""

    __slots__ = ("argv", "verb", "opts", "flags", "pos", "旗标", "多值")

    def __init__(self, argv):
        self.argv = list(argv)
        self.verb = self.argv[0] if self.argv else "status"
        self.opts = {}
        self.flags = set()
        self.pos = []          # [(原下标, token)]，不含旗标与旗标值
        self.旗标 = []          # [(name, 原 token, 原下标)]，按出现顺序
        self.多值 = {}          # name -> [每次出现的值]，给 `--set a=1 --set b=2` 这种重复旗标
        self._扫描(self.argv[1:], 1)

    def _扫描(self, toks, base):
        i, n = 0, len(toks)
        seen_dd = False
        while i < n:
            t = str(toks[i])
            idx = base + i
            if not seen_dd and t == "--":
                seen_dd = True
                i += 1
                continue
            if seen_dd or not t.startswith("--") or t == "--":
                self.pos.append((idx, t))
                i += 1
                continue
            body = t[2:]
            if not body:
                self.pos.append((idx, t))
                i += 1
                continue
            if "=" in body:
                k, v = body.split("=", 1)
                self.opts[k] = v
                self.多值.setdefault(k, []).append(v)
                self.flags.add(k)
                self.旗标.append((k, t, idx))
                i += 1
                continue
            k = body
            if _是开关(k):
                self.flags.add(k)
                self.多值.setdefault(k, []).append(True)
                self.旗标.append((k, t, idx))
                i += 1
                continue
            # 取值类：下一个 token 就是值——**除非**它是已登记的开关。
            # 旧 arg() 无条件吃下一个 token，于是 `type --text --json` 把全局开关当字打；
            # 这里放行唯一一种"看起来像值其实是开关"的情形，其余与旧行为逐字一致。
            if i + 1 < n:
                nxt = str(toks[i + 1])
                nk = nxt[2:].split("=", 1)[0] if nxt.startswith("--") else ""
                if nk and _是开关(nk):
                    self.opts[k] = ""
                    self.多值.setdefault(k, []).append("")
                    self.flags.add(k)
                    self.旗标.append((k, t, idx))
                    i += 1
                    continue
                self.opts[k] = nxt
                self.多值.setdefault(k, []).append(nxt)
                # 2026-12-14（core-os-capabilities-regressed）：取值类旗标以前**不登记**到
                # flags/旗标，于是闸的 unknown 检测对所有「带值的陌生旗标」全瞎——
                # `--dager read` 被当成合法参数静默放行（`--bogus` 末尾无值才碰巧被拦）。
                self.flags.add(k)
                self.旗标.append((k, t, idx))
                i += 2
                continue
            self.opts[k] = ""
            self.多值.setdefault(k, []).append("")
            self.flags.add(k)
            self.旗标.append((k, t, idx))
            i += 1

    # ── 读取 ────────────────────────────────────────────────────────────
    def 取值(self, name, default=None):
        v = self.opts.get(name, _未给)
        if v is not _未给:
            return v
        return default

    def 多次(self, name):
        """同一旗标给了多次时的全部值（`--set a=1 --set b=2`）。改前是一段
        `enumerate(sys.argv)` 手扫，只在这一处生效、别处想用还得再写一遍。"""
        return list(self.多值.get(name) or ())

    def 有(self, name):
        return name in self.flags

    def 给了(self, name):
        """这个参数**出现在命令行里**了吗（给了空串也算给了）。
        `有()` 只认开关；`--text ""` 这种"给了但为空"改前靠手扫 `sys.argv` 才知道。"""
        return name in self.opts

    def 位置(self, 起点=2):
        """位置参数（不含动词自己，`argv[0]` 是脚本名、`argv[1]` 是动词）。
        子命令后面的位置参数用 起点=3。改前各动词各扫各的：plan 认"第一个非 -- token"，
        task 只看 `sys.argv[3:]`，type 从 `sys.argv[2:]` 摸到这同一个 token 被三处解释三次。"""
        if 起点 is None:
            return [t for _, t in self.pos]
        return [t for i, t in self.pos if i >= 起点]

    def 子命令(self, known, default):
        """紧跟动词、且不是旗标的那个 token 才算显式子命令（`task --json` 不算给了子命令）。"""
        toks = [t for _, t in self.pos if not str(t).startswith("-")]
        if toks and len(self.argv) > 2 and str(self.argv[2]) == toks[0]:
            return toks[0]
        hit = [t for t in toks if t in known]
        return hit[0] if hit else default

    def 缺(self, verb):
        miss = []
        for rule in 必填.get(verb, ()):
            if not any(self.有(n) or str(self.取值(n, "")).strip() for n in rule["组"]):
                miss.append(rule)
        return miss


_缓存 = [None, None]      # (key, 视图)


# 2026-12-14（core-argv-rewrite-reentry 一层）：参数源可注入。
# 默认 None = 读 sys.argv（生产路径一字未变）；谁要「拿一份独立 argv 调同一套解析」（外移
# cmd_menu/plan_cmd、写回归、跑 plan 步做进程内复算），set_src(argv) 指过去，用完 set_src(None) 还原。
# 只影响本模块的 取值/有/解析/位置；`脊髓统` 里那些直接 `sys.argv[...]` 的手扫点不在范围内。
import sys  # 2026-12-14：`原始()` 要读 sys.argv。这个模块此前只在函数内零散 import，文件级没有

_SRC = None


def src():
    """当前参数源（None 表示跟随 sys.argv）。"""
    return _SRC


def set_src(argv=None):
    """指一份独立 argv 当参数源；传 None 还原成跟随 sys.argv。返回旧值，便于 with 风格还原。"""
    global _SRC
    old, _SRC = _SRC, (None if argv is None else list(argv))
    重置()
    return old


def 改写(new):
    """整条换掉当前参数源：同时写 `_SRC`（arg()/has() 读它）与 `sys.argv`，再清缓存。返回旧值。

    2026-12-14（core-argv-rewrite-reentry 八层）：`_handle_apply` 原来直接 `sys.argv = _args`，
    而 `arg()` 现在读的是 `_SRC`——传 argv 的场景下改了 sys.argv、arg() 看不到。走这里就一致了。
    """
    global _SRC
    old = _SRC if _SRC is not None else sys.argv
    sys.argv = list(new)
    _SRC = sys.argv
    重置()
    return old


def 追加(pairs):
    """在当前参数源末尾追加若干 token（原地 extend，不换对象），再清缓存。返回追加后长度。

    原地 extend 是关键：`_main_impl(argv)` 的局部 argv 与 `_SRC` 是同一个列表对象，
    extend 之后它那边的 `for _t in argv` 也能看到新 token。
    """
    tgt = _SRC if _SRC is not None else sys.argv
    tgt.extend(list(pairs))
    重置()
    return len(tgt)


def 原始():
    """当前参数源**整条 argv 的副本**（含 argv[0]）。要走「按位置扫全表」的调用方用这个。

    2026-12-14（core-argv-rewrite-reentry 四层）：`脊髓统.py` 里还有若干处直接写
    `sys.argv[i]`/`enumerate(sys.argv)` 做「动词识别」或「记录原始参数」。它们**不该**改成
    读这里——识别动词本来就是入口的职责，注入对这个场景没意义。但将来如果把 `cmd_menu`
    这类块整块外移，它需要一条完整的 argv，那时读 `原始()` 才跟 `set_src()` 对得上。
    """
    return list(_SRC) if _SRC is not None else list(sys.argv)


def 解析(argv=None):
    """按 tuple(参数源) 缓存——_handle_apply / plan / --rel 展开会改写 sys.argv，
    key 一变自动重解析；就地显式失效用 重置()。

    参数源优先级：显式 `argv` 入参 > `set_src()` 定的 `_SRC` > `sys.argv`。
    """
    import sys
    base = sys.argv if _SRC is None else _SRC
    src_l = list(base) if argv is None else list(argv)
    key = tuple(src_l)
    if _缓存[0] == key and _缓存[1] is not None:
        return _缓存[1]
    v = 视图(src_l)
    _缓存[0], _缓存[1] = key, v
    return v


def 重置():
    """丢掉缓存。改写 sys.argv 之后调用（内容相同也能强制重解析，省得依赖 key 比较）。"""
    _缓存[0], _缓存[1] = None, None


def 取值(name, default=None):
    return 解析().取值(name, default)


def 有(name):
    return 解析().有(name)


def 给了(name):
    return 解析().给了(name)


def 默认(verb, name):
    """该动词该参数的默认值（单源）。查不到就回参数定义里的默认。"""
    sc = 动词默认.get(verb) or {}
    if name in sc:
        return sc[name]
    d = 参数定义.get(name) or {}
    return d.get("默认")


def 单位(name):
    return 单位说明.get(name) or (参数定义.get(name) or {}).get("单位") or ""


# ── 闸：未知参数 / 缺必填 的唯一判据与唯一文案 ────────────────────────────────
def _参数不对(verb, reason, why, next_, allowed, missing=None, unknown=None,
              spec_source="builtin", 收录=None):
    """**唯一**的"参数不对"回执形状。改前这件事有四种形状（why 型 / error+reason=failed 型 /
    reason+reason 重复型 / 裸字符串），退出码也有 1、2 两种；现在只此一份：rc 恒 2。

    `收录`＝改前某些动词的这条回执里本来就有的键（find 的 `accepted`/`universal`），
    照旧带上，免得老调用方按老键取值时取空。"""
    body = {
        "ok": False, "verb": verb, "arg_gate": True, "spec_source": spec_source,
    }
    if unknown:
        body["unknown"] = list(unknown)
    if 收录:
        body.update(收录)
    if missing:
        body["missing"] = list(missing)
    body.update({
        "reason": reason, "state": "no_effect", "rc": 2,
        "why": why, "next": next_,
        "usage": 用法(verb, allowed),
        # 2026-12-14（core-os-capabilities-regressed）：[_测试_能力表_20261208.py] [10] 的口径是
        # 「rc=2 且带一句用法提示」，提示键叫 hint；usage 是完整命令行（含「用法：」前缀）。
        "hint": "%s（或 python 脊髓统.py %s --help）" % (用法(verb, allowed), verb),
    })
    return 2, body


def 闸(verb, argv, allowed, universal, spec_source="builtin"):
    """返回 None＝放行；否则 (rc, body)。所有"参数不对"都从这里出去。"""
    if allowed is None:
        return None
    allowed = _裸(allowed)
    universal = _裸(universal)
    v = 解析([verb] + list(argv))
    ok_names = allowed | universal
    unknown = [tok for name, tok, _i in v.旗标 if name not in ok_names]
    if unknown:
        return _参数不对(
            verb, "unknown_arg",
            "%s 不认识这些参数：%s" % (verb, " ".join(unknown)),
            "专属旗标：%s；通用旗标：%s" % (
                " ".join(sorted("--" + a for a in allowed)) or "（无自有参数）",
                " ".join(sorted("--" + a for a in universal))),
            allowed, unknown=unknown, spec_source=spec_source,
            收录={"accepted": sorted("--" + a for a in allowed),
                  "universal": sorted("--" + a for a in universal)})
    miss = v.缺(verb)
    if miss:
        return _参数不对(
            verb, "missing_arg",
            "；".join(r["why"] for r in miss),
            "；".join(r["next"] for r in miss),
            allowed, missing=["|".join(r["组"]) for r in miss], spec_source=spec_source)
    if v.有("parse-only"):
        return 0, {
            "ok": True, "verb": verb, "arg_gate": True, "spec_source": spec_source,
            "unknown": [],
            "accepted": sorted("--" + a for a in allowed),
            "universal": sorted("--" + a for a in universal),
            "accepted_n": len(allowed),
            "how": "只解析、不执行：本次没有发键/点鼠标/读窗口",
        }
    return None


def 用法错(verb, why, next_, allowed=None, reason="bad_usage"):
    """子命令/取值不认识（不是缺参、也不是陌生旗标）。形状与 缺参 同族，只换 reason。"""
    return _参数不对(verb, reason, why, next_, _裸(allowed or ()))


def 缺参(verb, missing, why, next_, allowed=None):
    """动词自己判出来的"缺必填"（比静态 必填 表更动态的情形，例如 plan 的 --name 只对
    save/run/step 成立）。形状与 闸 的 missing_arg **一模一样**——改前这里各写一套，
    plan 用 why、task/mem 用 error+reason=failed、elements 干脆返回裸字符串。"""
    return _参数不对(verb, "missing_arg", why, next_, _裸(allowed or ()), missing=missing)


def 用法(verb, allowed):
    special = 特殊用法.get(verb)
    if special:
        return "用法：" + special
    own = " ".join(sorted("--" + a for a in (allowed or ())))
    return "用法：python 脊髓统.py %s%s" % (verb, (" " + own) if own else "")


def 帮助(verb, allowed, universal, spec_source="builtin"):
    """全局开关 + 本动词参数，一张表。`args` 仍是**名字列表**（旧回执形状不变），
    新增 `args_detail`/`global` 给人和机器看类型、单位、默认值。"""
    allowed = tuple(_裸(allowed))
    universal = tuple(_裸(universal))

    def 行(names, verb_scoped):
        out = []
        for n in sorted(names):
            d = 参数定义.get(n) or {}
            row = {"name": "--" + n, "类型": d.get("类型", "str")}
            dv = 默认(verb, n) if verb_scoped else d.get("默认")
            if dv is not None and d.get("类型") != "switch":
                row["默认"] = dv
            u = 单位(n)
            if u:
                row["单位"] = u
            if d.get("说明"):
                row["说明"] = d["说明"]
            out.append(row)
        return out

    return {
        "ok": True, "help": True, "verb": verb,
        "usage": 用法(verb, allowed),
        "args": sorted(allowed),                 # 旧形状，原样保留
        "args_detail": 行(allowed, True),
        "global": sorted(universal),             # 全局开关（每个动词都认）
        "global_detail": 行(universal, False),
        "note": 动词注.get(verb) or _通用注,
        "note_global": _通用注,
        "spec_source": spec_source,
    }
