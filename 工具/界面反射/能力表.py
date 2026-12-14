# -*- coding: utf-8 -*-
"""能力表.py —— 脊髓动词能力清单（给机器读的「系统调用表」）。

唯一真值（分工，2026-12-13 fix-verb-drift 定）
    「有哪些动词」**不在本文件**：唯一口径是 `动词属性.all_verbs()`，它 ast 读
    `脊髓统.py` 模块级 `_VERB_TABLE` 里 dispatch=True 的行（顺序 = 分派表源码顺序）。
    本文件只负责「每个动词干什么、要哪些参数、多危险、回执有什么」——即**描述**。
    所以：分派表新加一个动词，本表没写描述时**不许静默少一个**，`脊髓统.py verbs`
    会把该动词列出来并标「无描述」（`described: false`），同时进 doc.undescribed。
    谁在别处再手抄一份动词名单，`problems()` / `verb` 校验会当场报出来。
    `脊髓统.py` 的 `os capabilities` 只 import 本模块渲染，**不许在别处再抄一份**。

不做什么
    不 import 脊髓统.py（循环依赖，且会拉起 uiautomation/comtypes，冷启 ≈1s）；
    只 import 动词属性.py（叶子、纯 stdlib）来取清单/属性，不碰动作层；零第三方依赖。
    装载与序列化都不发键鼠事件、不开窗口、不读写运行状态——纯数据。

字段（每条 12 个键；`FIELDS` 是唯一真源，改这里必须同步）
    verb            英文动词名，与 CLI 第一位置参数一致
    zh              中文名
    params          接受的参数键，**用 CLI 原拼写**（不带 `--`；`--` 由 CLI 层加）。
                    即 `allow-covering` / `deadline-ms` / `max-steps` 这种连字符写法——
                    在 脊髓统.py 里就是字面量 `"--allow-covering"`。写成下划线 `allow_covering`
                    会被 CLI 当陌生参数（find 有白名单直接 rc=2，其余动词的 arg() 静默吞掉）。
                    位置参数（sub 动词后的裸词）不进 params，写进 note 并标「位置参数」。
    required        必填参数键，必须 ⊆ params（缺了代码会 rc=2）。
                    **any-of 写法**：`a|b` 表示「这几个键至少给一个」（例如 ops 的
                    `["ops|ops-file"]`、find 的 `["name|cls|tpl"]`）。这是字符串约定，
                    不新增字段；`problems()` 会把 `|` 拆开逐段核 params，`a||b`、带空格、
                    段名不在 params 里都算错。语义是「至少一个」，不是「全给」。
                    （review-3 m9：此前 required 只能表达「全给」，ops/find 的任选输入
                    只能写在 preconditions 人话里，机器读不到。）
    danger          read | state | irreversible | elevated（取该动词「最有威力的模式」）
    human_required  代码里是否存在「停手等人」的路径（回执 human_required=true 或转 paused）。
                    注意这**不是**伦理判断，是可核对的代码事实；分级危险的说明看 danger。
    preconditions   前置条件的人话摘要（闸门/焦点/白名单/STOP 之类）
    receipt_fields  回执主干字段（确定存在的公开键；完整字段见 回执schema-v1.json）。
                    `a.b` 是嵌套路径（如 `models.<名>.enabled`），不是顶层键；
                    只有 `--full` 才出现在顶层的键，在 note 里点名。
                    默认形态的键由 _测试_能力表_20261208.py 实跑只读动词核对。
    note            一句话说明，含「温和模式」与危险上限的差别。
                    代码指针一律写「函数名 + 引号里的字面量」，不写行号——行号会随插入漂移，
                    这个文件已经被行号坑过一次（review-1 m4）。
    args            `_fill_signature()` 从 `_VERB_ARGS` 补进来的参数字面量（签名镜像）。
                    **`default` 是 `_arg_default()` 的占位猜测（0/""），不是 CLI 真默认值**——
                    真默认值在 `脊髓统.py` 的 `arg()` 调用处，消费者不许把这里当事实
                    （2026-12-14 ability-selftest-narration-drift；原来这句缺失，docstring 只列了 9 个键）。
    examples        从 `_VERB_ARGS`/`用法()` 生成的示例命令（可照抄执行）。
    receipt_keys    回执键清单：`receipt_fields` 顶层键推导 + `_MEASURED_RECEIPT_KEYS` 实测覆盖；
                    实测为空时 note 带 `_UNMEASURED_NOTE` 前缀说明「未逐动词采键」。

danger 四级定义（判定依据，改级必须改这段注释）
    read          不改变系统状态，只读窗口/控件/像素/进程/文件内容。可无限重复。
    state         改变界面或文件状态，但结果可撤销或可重建（点开菜单、输入文字、滚动、切标签）。
    irreversible  删文件、覆盖保存、提交表单、发送消息等无法回滚的动作。
    elevated      需要 UAC 提权、会穿过安全桌面、或会改动系统级设置。

    分级口径：按「这个动词实际能做到的最重后果」定级，比它温和的模式写进 note。
    所以 `see`/`text` 带 `--click`、`region` 带 `--save`、`sheet` 会落盘，一律按 state 记，
    不按默认模式的 read 记（review-1 C1）——这张表的用法是「先查再动手」，
    按最轻的模式记，会让 `--danger read` 被当成安全白名单用。
    本表 elevated 为 0，理由见下方 ELEVATED_NOTE（工具内没有提权动词，提权目标是被拒绝
    而不是被执行：elevation_gate()/elevation_gate_hwnd() 是 fail-closed 的）。

    平台级统一出口的写入（review-2 C3/C4 定口径，2026-12-09 fix-4 补全列举）
        下面三类写盘由**统一出口**做，与动词自身分支无关，因此不参与 danger 定级：
        (1) 审计 trace：任何动词经 CLI 跑一次，trace_begin()/trace_end() 都会往
            `训练\\ui-detect\\trace.jsonl` 追加一行、并重写 `训练\\ui-detect\\trace-live.json`；
        (2) 回执折叠：回执超 1500B 且没带 `--full` 时，_fold_receipt() 把全量写进
            `训练\\ui-detect\\回执折叠\\<时间>-<动词>-receipt.json`，只返回摘要 + evidence_path；
        (3) 失败快照：任一动词返回 ok=false 时，fail_snap() 把当前屏存成
            `训练\\ui-detect\\fails\\<时间>-<动词>.png`（拒绝路径也走这条）。
        这三条对每个动词一律发生（动词总数见 `动词属性.all_verbs()`，别在这里钉数字）；
        若参与定级，整张表只剩同一个等级，`--danger read` 就失去区分力。
        它们在只读证明里被当作「已知会写的观测项」单列，按「写入来源是否属于本次调用」判定，
        不混进动词定级（review-3 m8 的 A 层折叠 FAIL 就是这个出口造成的，解法是加 `--full`）。

    **动词自己的开关**导致的落盘不享受上面例外，一律按那一级记（review-4 C1 + fix-4 自审）：
        `--stable`（手眼.py 每轮 capture() 存 `训练\\ui-detect\\shots\\<日期>\\*-cap.png`，一次 4 张、
        最多 23 张）→ wait 记 state；`--by web|auto`（verify 走 目标.web_text → web_page_for_window，
        绑定成功覆盖写 `调试端口.json`、失败写 last_fail）→ verify 记 state；
        `--save`（region 存基线）、`--write` 或 `--key --value`（mem 追加）、`--allow-write`（macro 真发）、
        `--learn`（go 回填）同样按该开关的后果记级。note 里必须写「不带该开关时的等价级别」。

    其余口径不变：只读动词自身不写任何文件；写别的文件按 state 记（find 回填元素库、icons 存截图、
    observe 存帧、sheet 存小表图）。动作层拒绝/加载失败写的 `反射日志.txt`、`脊髓统-异常.log`
    是 fail-closed 的异常通道（全部分派动词共用、只在拒绝或异常时发生），同样不参与定级。
    追加型审计日志（ledger 的 动作账本.jsonl）按 state 记：它不销毁既有内容、只增一行；
    只有销毁/覆盖既有内容（删文件、覆盖保存、整段改写）才升 irreversible。
"""

ELEVATED_NOTE = (
    "elevated 目前为 0 条：脊髓没有任何「能提权」的动词——全文没有 runas / ShellExecute / "
    "CreateProcessAsUser。subprocess 的实际启动点共 6 处：run_py / run_ps / _run_op_isolated / "
    "plan_cmd 的一步 / check_rules / ensure_fastread；其中 ensure_fastread 的 subprocess.Popen 是"
    "唯一的**后台常驻**启动点（拉快读服务），其余都是同步跑完就退，且都不带提权参数。"
    "碰到提权目标时走的是 elevation_gate() / elevation_gate_hwnd() 的 fail-closed 分支："
    "「判不了目标进程完整性，已按拒绝处理、不动鼠标」（调用点 guard_common 的拒因 "
    "\"elevated_target\"），msg_cmd 也过同一闸。"
    "也就是说：提权在这套工具里是**被拒绝**的行为，不是被执行的动词。"
    "若将来真加了 runas 类动词，它才进 elevated 级，并把这条注释改成对应函数名与字面量。"
)

DANGER_LEVELS = ("read", "state", "irreversible", "elevated")

FIELDS = ("verb", "zh", "params", "required", "danger",
          "human_required", "preconditions", "receipt_fields", "note", "args",
          "examples", "receipt_keys")


def _r(verb, zh, params, required, danger, human, pre, recv, note):
    """建一条记录：**FIELDS 12 键一次给全**（债 sense-ability-row-two-phase-build，2026-12-14）。

    原来只造前 9 键，`args`/`examples`/`receipt_keys` 靠模块末尾的
    `for _row in _ROWS: _fill_signature(_row)` 补写 —— 于是「表长什么样」取决于
    import 有没有跑到底，读文件前半段看到的形状是假的。现在占位的三个键显式写 None，
    `_build_rows()` 负责派生并核对形状；顺序仍与 `FIELDS` 逐位一致（测试按键比顺序）。
    """
    return {
        "verb": verb,
        "zh": zh,
        "params": list(params),
        "required": list(required),
        "danger": danger,
        "human_required": bool(human),
        "preconditions": list(pre),
        "receipt_fields": list(recv),
        "note": note,
        "args": None,
        "examples": None,
        "receipt_keys": None,
    }


_BASE_RECV = ["ok", "api_version", "verb"]

# 回执键一律按 receipt_fields 顶层键推、未逐动词采键（节点 1a12a1ca 补登记）。
# 只在 note 里留一个短标记，完整说明在这条注释里——原来 44 条 _r(...) 各写一遍 90 字同句，
# 52 条 note 的第一句全是这段常量噪声（债 ability-note-narration-drift，2026-12-14）。
_UNMEASURED_NOTE = "回执键未实测"

_ROWS = [
    # 顺序 = 脊髓统._VERBS_QUICK = 指标.VERBS = 契约测试.VERB_ARGS = schema.verbs，逐字同序；
    # 改顺序要四份一起改，_测试_能力表_20261208.py 会逐位比对。
    _r("status", "状态", [], [], "read", False,
       ["只读一次 /status（服务不在时本进程直调）"],
       _BASE_RECV + ["service", "models", "fastread", "interfaces", "mode", "disabled",
                     "elements", "gate", "spine_version", "spine_latest", "spine_latest_date"],
       "一眼看服务在不在、模型/闸门/元素库有没有；从不动键鼠，除平台审计/折叠/失败快照外不写盘。"
       "`models.<名>` 是子对象里的布尔（不是顶层布尔），服务健康看 `service` 而不是 `up`。"
       "会顺带 ensure_fastread()：8826 上的快读服务没起时拉起 `快读.py`（后台常驻、只读、不落盘），"
       "再 12×0.25s 轮询 ping —— 进程级副作用，幂等，回执的 `fastread` 字段就是它的结果。"),
    _r("see", "看屏", ['window', 'kind', 'full', 'dry', 'click', 'tpl', 'no-model'], [], "state", False,
       ["--window 不给就前台窗", "默认只截图 + 判读，不点",
        "--click 先过 gate_before_motor('see_click') 再 run_motor('-Action','click')"],
       _BASE_RECV + ["window", "hwnd", "kind", "state", "box", "score",
                     "cdp", "channel", "note", "next"],
       "危险上限=state：带 --click 会真的点（_main_impl 的 \"see_click\" 分支先过闸再 run_motor）；带 --tpl 时不点也落盘——"
       "脊髓统.py:2082 run_py(\"手眼.py\",\"see\",tpl) → 手眼.py:1236 capture() → :243 img.save()，全屏 PNG 落到 `训练\\ui-detect\\shots\\_手眼\\<日期>\\<时分秒>-cap.png`；只有既不 --click 也不 --tpl 才等价 read。"),
    _r("windows", "列窗口", [], [], "read", False,
       ["只读 EnumWindows"],
       _BASE_RECV + ["count", "windows", "source"],
       "列可见顶层窗口；只读，不抢前台。窗口数组的键是 `windows`（`rows` 是 ps/sheet 的键，不是这里的）。"
       "回执超 1500B 被统一出口折叠时还会补 `full_hint`/`evidence_path`——那是折叠产物、不是本动词自有键，"
       "看全量加 `--full`（review-3 m8 口径）。"),
    _r("find", "找控件",
       ['name', 'text', 'window', 'hwnd', 'by', 'type', 'cls', 'nth', 'dry', 'no-write', 'fuzzy', 'uia-timeout', 'text-timeout', 'careful', 'fast', 'tpl', 'min-score', 'no-snap', 'full', 'pick', 'deadline-ms', 'timeout-find'],
       ["name|cls|tpl"], "state", False,
       ["name|cls|tpl 至少给一个（any-of：`|` 拆开后至少命中一段）", "网页壳先走 CDP", "总预算默认 4s",
        "参数白名单在 find 里，写错拼写直接 rc=2（别写成下划线）",
        "命中后回填 学习到的元素.json（先备份 .bak 再整份重写）"],
       _BASE_RECV + ["layer", "source", "tier", "ms", "box", "at", "score",
                     "window", "name", "note", "hint", "skipped"],
       "危险上限=state：命中后会回填 `学习到的元素.json`（目标.py 的 _lib_save 先备份 .bak 再整份重写，"
       "调用点在回填分支 `if not opt.get(\"no_write\")` 之后）。"
       "纯读形态：给 `--dry`（不点不回填）或 `--no-write`（只找、不写元素库）任一个即可，"
       "两者都不写任何文件（审计 trace 除外）。"),
    _r("act", "按名字操作",
       ['name', 'window', 'dry', 'by', 'try', 'no-try', 'lite', 'settle', 'expect', 'force', 'cls', 'x', 'y', 'text'],
       ["name"], "state", False,
       ["先过 gate_before_motor('act')", "找不到唯一目标时试错点候选（--try 默认 3）"],
       _BASE_RECV + ["guessed", "clicked", "ok_means", "target", "effect", "rc"],
       "回执里 ok 的含义是「点在东西上了」，不是「点对了」；按 state 记。"),
    _r("click", "左键点击",
       ['x', 'y', 'window', 'dry', 'rel', 'name', 'selector', 'by', 'nth', 'fuzzy', 'force', 'guard-same', 'allow-covering', 'expect', 'lite', 'settle', 'handle', 'refind', 'elem-state', 'no-snap', 'full', 'owner', 'interface', 'allow-repeat', 'expect-build', 'expect-instance', 'expect-no-effect', 'expect-nonce', 'no-change-frames', 'repeat-cap', 'repeat-window'],
       [], "state", True,
       ["坐标是屏幕物理像素；坐标不在窗口上直接拒", "她空闲 <4s 不抢前台",
        "落点归属/控件类型/桌面/弹窗覆盖都要过", "OCR 低分或同名多处 → low_confidence 拒点（--force 才过）"],
       _BASE_RECV + ["dry", "at", "window_class", "window_title", "would_click",
                     "effect", "effect_note", "control_type", "type_clickable",
                     "is_leaf", "channel", "resolved", "owner_busy", "state"],
       "危险上限=state：点一下就点一下，能再点回来。它有两处 human_required 拒点"
       "（_main_impl 的 \"reason\": \"low_confidence\" / \"reason\": \"element_moved\"）"
       "——那是在等人看一眼，不是在提权。"),
    _r("rclick", "右键点击",
       ['x', 'y', 'window', 'dry', 'rel', 'allow-covering', 'handle', 'owner', 'allow-repeat', 'repeat-window', 'repeat-cap'],
       ["window", "x", "y"], "state", False,
       ["必须 --window（2026-11-23.5 起）", "坐标在屏幕内", "归属/让位闸同 click"],
       _BASE_RECV + ["dry", "at", "effect", "control_at", "window_title"],
       "右键会弹上下文菜单——菜单本身可 Esc 关掉，按 state 记。"),
    _r("dbl", "双击",
       ['x', 'y', 'window', 'dry', 'rel', 'allow-covering', 'handle', 'owner', 'wait-effect-ms', 'allow-repeat', 'repeat-window', 'repeat-cap'],
       ["window", "x", "y"], "state", False,
       ["必须 --window", "双击可能触发默认动作（打开/提交），落点先过归属校验"],
       _BASE_RECV + ["dry", "at", "effect", "control_at"],
       "双击在很多界面里=「打开/确认」，但仍可由人回退，按 state 记。"),
    _r("hover", "悬停",
       ['x', 'y', 'window', 'dry', 'rel', 'allow-covering', 'handle'],
       ["x", "y"], "state", False,
       ["坐标在屏幕内", "给 --window 才走 guard_common"],
       _BASE_RECV + ["dry", "at", "would_hover", "control_at"],
       "只移鼠标：会改悬停/提示状态，但不会按下任何键。"),
    _r("drag", "拖拽",
       ['from', 'to', 'x', 'y', 'x2', 'y2', 'window', 'dry', 'rel', 'allow-covering', 'handle', 'allow-repeat', 'repeat-window', 'repeat-cap'],
       ["window"], "state", False,
       ["必须 --window", "--from/--to 或 --x/--y/--x2/--y2 两套写法二选一", "起终点都在屏幕内"],
       _BASE_RECV + ["dry", "from", "to", "effect", "duration_ms"],
       "拖拽落点可能触发排序/移动文件——但一般可再拖回来，按 state 记；"
       "真拖进回收站这类后果由落点决定，不由动词决定。"),
    _r("type", "打字",
       ['text', 'window', 'by', 'selector', 'dry', 'handle', 'replace', 'allow-now', 'careful', 'full', 'owner', 'allow-covering', 'expect', 'expect-build', 'expect-instance'],
       ["text"], "state", False,
       ["前台必须是目标窗（否则 foreground_not_target）", "--by web 需 --window（走 CDP）",
        "焦点不是可输入控件 → focus_not_editable 拒打", "默认「接着写」，--replace 才整段替换"],
       _BASE_RECV + ["sent", "focus", "verified", "verify_engine", "verify_len",
                     "dry", "method", "next"],
       "打字可撤销（Ctrl+Z / 退格），按 state 记；它自己的回读会告诉你有没有真进去。"),
    _r("key", "按键",
       ['keys', 'key', 'name', 'window', 'by', 'dry', 'handle', 'fg', 'ensure-edit'],
       ["keys"], "state", False,
       ["前台必须是目标窗", "--by web 需 --window", "焦点不可输入时拒打"],
       _BASE_RECV + ["sent", "focus_editable", "focus_before", "focus_after",
                     "dry", "method", "via", "next_cmd"],
       "键能触发提交（ENTER），但那是「按键」的后果、不是「提权」；按 state 记。"),
    _r("scroll", "滚动",
       ['dir', 'window', 'amount', 'x', 'y', 'rel', 'allow-covering', 'dry', 'allow-repeat', 'repeat-window', 'repeat-cap'],
       ["dir", "window"], "state", False,
       ["--dir 必填（up/down/left/right）", "必须 --window 或 '@fg'",
        "不给坐标滚客户区中心（point_from=client_center），算不出 rc=2"],
       _BASE_RECV + ["dry", "at", "dir", "amount", "point_from", "effect"],
       "滚了能滚回来，按 state 记。"),
    _r("settext", "直接设值", ['window', 'name', 'text'], ["window", "name"], "irreversible", False,
       ["--window 与 --name 都必需（缺一个 rc=2）", "走 UIA ValuePattern 直接写值，不点不抢焦点"],
       ["wrote", "readback", "window"],
       "危险上限=irreversible：ValuePattern 是**整段覆盖**输入框现值"
       "（_main_impl 注释 \"UIA ValuePattern 直接写值\"），"
       "旧内容工具不保存、也退不回去——正是 spec 里「覆盖保存」那一类。"
       "回执是 设值.py 原样直通（脊髓统.py:7680 run_py 不包壳）："
       "ok/wrote/readback/window，读回不等于写入值时多一个 why；"
       "没有 set / readback_ok / value 这三个键（review-2 C2 同类的幻键，已删）。"),
    _r("text", "按文字找", ['text', 'window', 'click', 'dry', 'full'], ["text"], "state", False,
       ["OCR 认字（Windows 自带）", "--click 才动手，且先过 gate_before_motor('text_click')"],
       _BASE_RECV + ["candidates", "count", "clicked", "state", "why"],
       "危险上限=state：默认只回候选（不点），带 --click 会真的点（_main_impl 的 \"text_click\" 分支）；"
       "--click 时目标提权则 rc=2 且 state=refused。不带 --click 时等价 read。"),
    _r("verify", "验证文本", ['window', 'text', 'exact', 'by'], ["text"], "state", False,
       ["只读控件/UIA/OCR 文本", "不给 --window 用前台窗",
        "CDP 分支会登记调试端口（覆盖写 调试端口.json）"],
       _BASE_RECV + ["found", "engine", "expect", "len", "where", "preview", "focus", "engines"],
       "危险上限=state（fix-4 自审发现，review-4 漏记）：不点、不打字，但默认 `--by auto` 在 UIA 读不到字时"
       "会走 目标.web_text → web_page_for_window，绑定成功即 `_register_debug_port` 覆盖写 `调试端口.json`，"
       "端口超时/拒绝还会写 last_fail（目标.py:1107-1129）。只给 `--by uia` 时不碰 CDP、不写盘，等价 read。"),
    _r("wait", "等待", ['stable', 'seconds', 'window'], [], "state", False,
       ["--stable 等画面稳定（阈值内），否则纯 sleep",
        "--stable 每轮截图落盘（训练\\ui-detect\\shots\\<日期>\\*-cap.png）"],
       _BASE_RECV + ["waited_ms", "hint", "stable", "seconds"],
       "危险上限=state（review-4 C1）：不带 --stable 是纯 sleep、等价 read；带 --stable 时走 "
       "手眼.py wait_stable()，每轮 capture() 存一张全屏 PNG 到 `训练\\ui-detect\\shots\\<日期>\\`"
       "（4 张起、最多 23 张），属落盘而非纯等待。"),
    _r("observe", "观察事件", ['seconds', 'window'], [], "state", False,
       ["看窗口/画面变化事件", "默认 5s", "每帧写 SHOTS\\_last_frame.png，每个事件另存 -ev.png"],
       _BASE_RECV + ["events", "count", "sheet", "seconds"],
       "不改被观察对象，但**会落盘**：手眼.py 的 watch-events 每帧写 _last_frame.png、每个事件写 -ev.png，"
       "回执里 sheet/events[].frame 就是这些路径——按最重后果记 state，不按「只是在看」记 read。"),
    _r("elements", "列控件", ['window', 'hwnd', 'timeout-ms', 'depth'], ["window|hwnd"], "read", False,
       ["必须 --window", "超时退 Win32 子窗（degraded）"],
       _BASE_RECV + ["rows", "count", "degraded", "hwnd", "name"],
       "列一棵控件树；只读。"),
    _r("icons", "图标聚类", ['tag', 'want', 'window'], [], "state", False,
       ["跑 探针.py 截屏找图标", "--tag 默认 _icons，--want 默认 20",
        "会往 训练\\ui-detect\\elements\\<tag> 落盘：整屏 _screen.png + 每候选一张裁剪图 + manifest.json"],
       _BASE_RECV + ["tag", "count", "dir", "ms", "scores", "items", "coord", "rows", "rows_note"],
       "危险上限=state：默认就会落盘（探针.py 存 `_screen.png`、每个候选 `<NN>_<score>.png`、"
       "`manifest.json`，回执 dir 给目录、items[].file 给文件名）——「只是在看」但文件留下了，"
       "所以按 state 记，不按 read。回执没有 `want`（那个只是入参）：候选在 `items`，行聚类在 `rows`。"),
    _r("learn", "学习元素", ['tag', 'index', 'name', 'dry'], [], "state", False,
       ["会沿弧点击/观察来记元素", "STOP 文件存在时拒绝"],
       _BASE_RECV + ["tag", "index", "learned", "steps"],
       "学习过程要动手（点/看），按 state 记；不删除任何东西。"),
    _r("popups", "列弹窗", [], [], "read", False,
       ["只认 #32770 等对话框类", "分 dialogs / offscreen 两区"],
       _BASE_RECV + ["count", "dialogs", "offscreen", "offscreen_count"],
       "列弹窗（含看不见的）；只读，只列不关。"),
    _r("plan", "计划",
       ['name', 'file', 'step', 'dry', 'keep-going', 'trace-parent'], [], "irreversible", False,
       ["run/step 会把 steps 里的动词原样重放", "每步仍各过自己的 STOP/闸门", "STOP 文件存在时拒绝"],
       _BASE_RECV + ["count", "plans", "name", "steps", "ran", "dry", "results", "saved"],
       "危险上限=irreversible：它能重放任意动词（plan_cmd 的 sub in (\"run\",\"step\") 分支），"
       "所以能力上限等于「最坏的那一步」；list/show 是只读的，但分级取上限。"),
    _r("ops", "运维步骤", ['ops', 'ops-file'], ["ops|ops-file"], "irreversible", False,
       ["--ops 给步骤 JSON（--ops-file 读文件，文件优先；any-of，至少给一个）", "每步走自己的 STOP/归属/让位闸", "不能在 ops 里套 ops"],
       _BASE_RECV + ["steps", "ok_n", "remaining", "stopped_by", "results"],
       "危险上限=irreversible：一次进程跑一串动作（ops_cmd），串里可以有提交/删除类动词。"
       "位置参数：无——步骤 JSON 只走 --ops/--ops-file。"),
    _r("sheet", "候选小表", ['window'], [], "state", False,
       ["本地筛完只送小图，省 token", "会写一张小表图到磁盘（回执 saved 给路径）"],
       _BASE_RECV + ["saved", "count", "rows"],
       "危险上限=state：它没有「不落盘」的形态——唯一参数 --window 只做窗口过滤，脊髓统.py:7716-7720 原样 run_py(\"筛图.py\",\"--window\",…)，"
       "筛图.py:81 `sheet.save(OUT)` 无条件执行，所以连默认模式也不能记成 read（review-1 C1；review-5 m2 同类，fix-5 改正）。"),
    _r("macro", "宏", ['name', 'id', 'from', 'title', 'dry', 'allow-write', 'business', 'force', 'list', 'risk', 'set', 'text'],
       ["name"], "irreversible", False,
       ["macro learn 录制；否则按 --name/--id 回放", "--allow-write 才允许写动作"],
       _BASE_RECV + ["name", "ran", "dry", "steps", "learned"],
       "危险上限=irreversible：回放录下来的动作，录的时候点过什么就再点一次。"),
    _r("arc", "弧", ['name', 'dry'], ["name"], "irreversible", False,
       ["--name 必需", "STOP 文件存在时拒绝"],
       _BASE_RECV + ["name", "dry", "steps", "arc_no_receipt"],
       "危险上限=irreversible：跑一条录制好的动作弧（一串点击/输入），后果随内容而定。"),
    _r("go", "导航", ['page', 'learn'], ["page"], "state", False,
       ["--page 必需（转 导航.py）", "网页导航走 CDP"],
       _BASE_RECV + ["page", "url", "title", "learned"],
       "网页内跳页：能后退回来，按 state 记。"),
    _r("msg", "窗口消息",
       ['window', 'hwnd', 'act', 'keys', 'text', 'dry', 'list'], ["act"], "irreversible", False,
       ["只对白名单 exe（现 xiadan.exe；SPINE_MSG_ALLOW 临时放行）",
        "提权目标过 elevation_gate 直接拒", "每次（含拒绝）都写 动作账本.jsonl"],
       _BASE_RECV + ["hwnd", "exe", "posted", "sent", "readback", "readback_ok",
                     "would_post", "note"],
       "危险上限=irreversible：msg_cmd 的 PostMessageW 发 0x0100/0x0101（WM_KEYDOWN/UP）"
       "可以投 ENTER 完成提交，act=text 用 WM_SETTEXT 直接换控件内容；消息投出去没有撤销通道。"),
    _r("ledger", "动作账本", ['note', 'kind', 'extra'], ["note"], "state", False,
       ["--note 必填", "--kind 默认 bypass", "只往 动作账本.jsonl 追加一行"],
       _BASE_RECV + ["kind", "ledger"],
       "绕闸发过 SendInput 要在这里留一行；只追加，不动界面。"),
    _r("gate", "闸门探针", [], [], "read", False,
       ["只问闸门放不放行，不真的动作"],
       _BASE_RECV + ["gate", "why", "idle_ms", "motor"],
       "run_motor -Action probe：回闸门/idle，一格鼠标都不动。"),
    _r("selfcheck", "自检",
       ['window', 'name', 'full', 'text', 'neg-selftest', 'timeout-click', 'timeout-find', 'timeout-see'], [], "state", False,
       ["会真的点/打字来验自己（可 --dry 的部分先干跑）", "STOP 文件存在时拒绝"],
       _BASE_RECV + ["verdict", "steps", "ok_n", "failed_steps", "contract",
                     "negative", "over_budget", "timed_out"],
       "自检会走真实动作路径，所以按 state 记（不是 read）。"),
    _r("lessons", "教训", [], [], "state", False,
       ["读 动作账本/失败样本的统计",
        "默认模式就会覆盖写 训练\\ui-detect\\教训.json 与 训练\\ui-detect\\教训.md（不看 --full/--dry）",
        "写前不备份旧文件：旧教训内容被整份替换，没有回滚通道"],
       _BASE_RECV + ["total", "real_fail", "real_fail_rate", "usage_refused",
                     "written", "hotspots", "verbs"],
       "danger 按「最有威力的默认模式」取 state：lessons_cmd() 每次运行都无条件重写两个文件——"
       "`open(_m.OUT_JSON, \"w\")` / `open(_m.OUT_MD, \"w\")`（fix-3 时点：脊髓统.py 第 207、209 行，"
       "不在任何 --full/--dry 分支里）；两个路径是 训练\\ui-detect\\教训.json 与 教训.md"
       "（脊髓教训.py 的 OUT_JSON/OUT_MD）。它同时是「读账本」和「覆盖写教训库」，所以不能记成 read。"
       "回执默认即带 total/real_fail/real_fail_rate/usage_refused/written/hotspots/verbs；"
       "`--full` 只影响 _fold_receipt 的裁剪，不改变写盘行为——折叠层补的 full_hint/evidence_path "
       "不是本动词自有键，不列在 receipt_fields 里（review-3 m8）。"),
    _r("vitals", "健康", [], [], "read", False,
       ["读服务/面板/计划/预算的本地记录"],
       _BASE_RECV + ["service8811", "latency8811_ms", "panel8813", "idle_s", "gate", "stop",
                     "elements", "plans", "arcs", "models", "trace.total", "trace.per_min",
                     "trace.recent5m", "target.rect"],
       "这台机器的健康面板；只读。失败率/5 分钟计数在子对象里（`trace.per_min` / "
       "`trace.recent5m` / `trace.fails`），不是顶层键。"),
    _r("models", "模型", ['set'], [], "state", False,
       ["读多模态模型的启用旗标", "--set 改的是配置文件"],
       _BASE_RECV + ["flags", "models.<名>.enabled", "models.<名>.path", "models.<名>.mtime"],
       "列模型与开关；危险上限=state：不给 --set 只读，带 --set 会写配置文件（enabled/path/mtime "
       "都嵌在 `models.<名>` 里，不是顶层键）。"),
    _r("region", "区域取色", ['x', 'y', 'w', 'h', 'diff', 'min', 'tol', 'save'], [], "state", False,
       ["只截一块像素算均值/比例", "--save 会落盘"],
       _BASE_RECV + ["box", "mean", "ratio", "min", "tol", "saved"],
       "危险上限=state：默认只量均值/差异不落盘（等价 read），带 --save 会存图（回执 saved 给路径）。"),
    _r("preflight", "预检", ['window'], [], "read", False,
       ["检查窗口/服务/闸门是否就绪"],
       _BASE_RECV + ["ready", "checks", "blocking", "warnings", "target", "at"],
       "动手前先问「现在能不能动」；只读。回执没有 rect（那条是 find/click 的键）。"),
    _r("focus", "置前", ['window', 'name'], [], "state", False,
       ["她空闲 <4s 且非我注入时拒（idle_ge_4s）", "置前后读前台标题要对上"],
       _BASE_RECV + ["want", "fg", "msg", "hint", "next"],
       "把窗口拉到前台——改的是桌面焦点状态，可再切回去，按 state 记。"),
    _r("record", "录动作", ['action', 'from'], ["action"], "irreversible", False,
       ["--action start|stop|status|clear", "start 建空文件，stop/status 统计 verbs/n"],
       _BASE_RECV + ["action", "file", "n", "verbs"],
       "危险上限=irreversible：record clear 会把录制文件删掉（删文件那一类），删了 recording 回不来。"),
    _r("menu", "菜单", ['window', 'path', 'dry', 'gap', 'accel', 'no-verify', 'expect-build', 'expect-instance'], [], "irreversible", False,
       ["默认走 UIA 菜单树，--path 形如 '文件/退出'", "--dry 只演练", "STOP 文件存在时拒绝"],
       _BASE_RECV + ["window", "path", "dry", "clicked", "verified", "items", "accel"],
       "危险上限=irreversible：菜单项可以是「不保存退出」——点下去应用就关了"
       "（_main_impl 里 cmd_menu 的调用点，--path 形如 '文件/退出'）。"),
    _r("task", "任务",
       ['task', 'name', 'owner', 'parent', 'max-steps', 'max-seconds', 'full', 'n', 'note', 'undo', 'all', 'hud', 'root', 'task-id'],
       [], "irreversible", True,
       ["危险步（发布/提交/支付/下单/登录/删除或 danger:true）写 gate=human_required 并转 paused",
        "signal 支持 pause|kill|degrade",
        "2026-12-10（18c1995f）加 start|step|status|close|list：外部写 plan.json、脊髓只读逐步驱动",
        "start/step 不选步、不重试、不跳洞：失败就停在原地等人"],
       _BASE_RECV + ["task_id", "name", "steps", "signal", "error"],
       "危险上限=irreversible：task_cmd 的 \"signal\" 分支 kill 会杀掉任务进程，杀掉的进度回不来；"
       "human_required=True 的依据是危险步真的会停下来等人点头。"
       "位置参数：`submit <steps.json>` 的文件路径、`status/resume/step/close <task_id>` 的 id、"
       "`signal <task_id> pause|kill|degrade` 的两个裸词——都不进 params。"
       "任务簿视图（`task start|step|status|close|list`）落 `工具\\界面反射\\任务\\<task_id>\\` 的"
       "plan.json / steps.jsonl / receipt.jsonl；`status` 双店派发：任务目录有 plan.json 走任务簿，"
       "否则照旧查 `GET /job/<id>`。回执多出的键：`task_state` `next_step` `next_step_id` "
       "`receipt_ref` `bad_lines` `warning`（`--full` 才给 `plan_snapshot`/`step_rows`/`receipt_lines`）。"
       "`steps.jsonl.bad` 是坏行隔离区、`closed.json` 是 close 标记，都不是三件套本体。"),
    _r("ps", "看任务", ['all', 'full', 'receipt'], [], "read", False,
       ["读 任务.py 的进程表"],
       _BASE_RECV + ["rows"],
       "看现在有哪些任务在跑（含租约/回执）；只读。"
       "回执还有 error / source 键，但只在 任务.py 那层失败或标注来源时出现（条件键，不列进必现集合；"
       "实测 `ps --receipt --full` 里没有 source——review-3 m8 口径）。"),
    _r("sense", "感官", ['since', 'kinds', 'limit', 'cursor', 'full'], [], "read", False,
       ["回放增量事件环（ring 5000 行）", "--since 是 seq 不是时间"],
       _BASE_RECV + ["events", "cursor", "count", "since", "has_more",
                     "truncated", "state", "source"],
       "感官总线增量查询；只读一次 HTTP，不算坐标。"
       "游标是 cursor/since（`seq` 从来不是回执键——旧版这里是幻键，已删）；"
       "回放窗口被环挤掉时 evicted/oldest 会告诉你丢了多少。"),
    _r("mem", "任务工作记忆",
       ['task', 'key', 'keys', 'kind', 'value', 'src', 'stats', 'write', 'since', 'limit', 'cursor', 'full'],
       [], "state", False,
       ["不给 --write 就只读（--stats 汇总）", "只追加，不改旧行"],
       _BASE_RECV + ["task", "key", "kind", "value", "src", "rows", "error"],
       "任务工作记忆：默认只读，--write 追加一条（可手工删文件，按 state 记）。"),
    _r("lease", "租约",
       ['op', 'window', 'owner', 'task', 'ttl', 'lease-id', 'force', 'takeover'],
       [], "state", False,
       [
       "不给 --op 就 list",
       "lease 与动作闸的 wait/lease 是同一份状态",
    ],
       ["ok", "api_version", "verb", "op", "leases", "lease", "holder", "ttl", "note"],
       _UNMEASURED_NOTE),
    _r("list-windows", "列窗口(别名)",
       [],
       [], "read", False,
       [
       "只读 EnumWindows，与 windows 同源",
    ],
       ["ok", "api_version", "verb", "count", "windows", "source"],
       _UNMEASURED_NOTE),
    _r("menupath", "按菜单路径点",
       ['path', 'gap', 'accel', 'no-verify', 'expect-build', 'expect-instance', 'window'],
       [], "state", False,
       [
       "--path 用 / 分段",
       "逐跳找菜单项，找不到即停",
    ],
       ["ok", "api_version", "verb", "path", "steps", "state", "note"],
       _UNMEASURED_NOTE),
    _r("os", "系统操作",
       ['op', 'table', 'danger'],
       [], "state", False,
       [
       "--op status 只读；其余 op 真动系统",
       "先过 gate_before_motor",
    ],
       ["ok", "api_version", "verb", "op", "state", "value", "note"],
       _UNMEASURED_NOTE),
    _r("pixel", "取像素",
       ['hwnd', 'image-a', 'image-b', 'rect'],
       [], "read", False,
       [
       "--rect x,y,w,h；只读屏幕",
    ],
       ["ok", "api_version", "verb", "rect", "pixels", "size", "note"],
       _UNMEASURED_NOTE),
    _r("pixeldiff", "像素差",
       ['hwnd', 'image-a', 'image-b', 'rect'],
       [], "read", False,
       [
       "--rect x,y,w,h；与上一帧比，只读",
    ],
       ["ok", "api_version", "verb", "rect", "changed", "ratio", "note"],
       _UNMEASURED_NOTE),
    _r("verbs", "动词清单",
       ['write'],
       [], "read", False,
       [
       "读 能力表/参数表，不动键鼠",
    ],
       ["ok", "api_version", "verb", "verbs", "count", "full"],
       _UNMEASURED_NOTE),
    _r("window", "单窗细节",
       [],
       [], "read", False,
       [
       "只读一次窗属性枚举",
    ],
       ["ok", "api_version", "verb", "window", "hwnd", "rect", "title", "class"],
       _UNMEASURED_NOTE),
]

# ── 2026-12-12（节点 1a12a1ca）：自描述字段归位 ────────────────────────────────
# 12-11 那版把这批字段（args/examples/receipt_keys/_UNIVERSAL/_EXAMPLES）做齐过，12-12 13:08
# 看门按「换版同源」整文件回滚时被吃掉了（回滚点里所有 能力表.py 副本都只剩 12-10 的 44 行），
# 于是 `测试_动词自描述.py` 从 12 红涨到 414 红——红的是字段缺失，不是判据放宽。这里按测试的
# 判据把字段补回来（只加派生，不改当时 44 条原文；此后又补 8 条见 _ROWS 末尾）。
# 2026-12-14（ability-selftest-narration-drift）：条数别在本文件里写死——以 `len(_ROWS)` 为准
# （`_测试_能力表_20261208.py` 也只断言「与 _VERB_TABLE 的 dispatch 全集相等」，不写数字）。
_UNIVERSAL = frozenset({
    "allow-now", "budget-ms", "cap", "careful", "dismiss",
    "dry", "fast", "full", "handle", "help",
    "interface", "json", "kind", "lease-id", "no-snap",
    "owner", "parse-only", "ps-motor", "reason", "receipt",
    "refind", "retry", "strict-type", "thr", "tpl",
    "trace-parent", "window",
})

# 52 条真值 argv（取自 _patch1.py 里 12-11 写好的那份）：动作类一律 --dry，
# 窗口名用 schema 探针名 __schema_probe__（真实存在才命中，不会误点别人的窗），禁尖括号占位。
_EXAMPLES = {
    "act": ["--name", "__schema_probe__", "--window", "__schema_probe__", "--dry"],
    "arc": ["--name", "__schema_probe__", "--dry"],
    "click": ["--x", "100", "--y", "100", "--window", "__schema_probe__", "--dry"],
    "dbl": ["--x", "100", "--y", "100", "--window", "__schema_probe__", "--dry"],
    "drag": ["--from", "100,100", "--to", "200,200", "--window", "__schema_probe__", "--dry"],
    "elements": ["--window", "__schema_probe__", "--timeout-ms", "800"],
    "find": ["--name", "__schema_probe__", "--window", "__schema_probe__", "--deadline-ms", "300"],
    "focus": ["--name", "__schema_probe__"],
    "gate": ["--full"],
    "go": ["--page", "__schema_probe__"],
    "hover": ["--x", "100", "--y", "100", "--window", "__schema_probe__", "--dry"],
    "icons": ["--tag", "__schema_probe__", "--want", "1"],
    "key": ["--keys", "{ESC}", "--window", "__schema_probe__", "--dry"],
    "learn": ["--tag", "__schema_probe__", "--index", "1", "--dry"],
    "lease": ["--op", "list"],
    "ledger": ["--note", "示例：节点交付一行记录"],
    "lessons": ["--full"],
    "list-windows": ["--full"],
    "macro": ["--name", "__schema_probe__", "--dry"],
    "mem": ["--task", "__schema_probe__", "--stats"],
    "menu": ["--window", "__schema_probe__", "--path", "文件/退出", "--dry"],
    "menupath": ["--path", "文件/退出", "--window", "__schema_probe__", "--dry"],
    "models": ["--full"],
    "msg": ["--hwnd", "0", "--act", "close", "--dry"],
    "observe": ["--seconds", "0"],
    "ops": ["--ops", "[{\"verb\": \"status\"}]"],
    "os": ["--op", "status", "--table", "--danger", "state"],
    "pixel": ["--rect", "0,0,100,100"],
    "pixeldiff": ["--rect", "0,0,100,100"],
    "plan": ["--name", "__schema_probe__", "--dry"],
    "popups": ["--full"],
    "preflight": ["--window", "__schema_probe__"],
    "ps": ["--receipt"],
    "rclick": ["--x", "100", "--y", "100", "--window", "__schema_probe__", "--dry"],
    "record": ["--action", "status"],
    "region": ["--x", "0", "--y", "0", "--w", "100", "--h", "100"],
    "scroll": ["--dir", "down", "--window", "__schema_probe__", "--dry"],
    "see": ["--window", "__schema_probe__"],
    "selfcheck": ["--window", "__schema_probe__"],
    "sense": ["--since", "0"],
    "settext": ["--window", "__schema_probe__", "--name", "__schema_probe__"],
    "sheet": ["--window", "__schema_probe__"],
    "status": ["--full"],
    "task": ["status", "--task", "__schema_probe__"],
    "text": ["--text", "x", "--window", "__schema_probe__"],
    "type": ["--text", "x", "--window", "__schema_probe__", "--dry"],
    "verbs": ["--full"],
    "verify": ["--window", "__schema_probe__", "--text", "x"],
    "vitals": ["--full"],
    "wait": ["--stable"],
    "window": ["--full"],
    "windows": ["--full"],
}

# 回执键一律按 receipt_fields 顶层键推，note 里标「回执键未实测」。
# 2026-12-14（债 sense-ability-measured-receipt-dead）：这里原来还有 _MEASURED_RECEIPT_KEYS /
# _RECEIPT_KEYS_EXTRA 两张空表，靠「在表里就用实测、否则推」分派——两张表永远是空的，
# 分派恒走推的分支，等于留了一条永远走不到的路，还把「未实测」写成 52 条 note 的第一句。
# 要真逐动词采键，就把实测结果直接写进 _fill_signature 那一步，别再留空表当接口。


# 参数以参数闸的唯一来源 脊髓统._VERB_ARGS 为准；这里只登记与表内不一致的动词（现在没有）。
import copy
import json
import os as _os

_ARG_TYPES = None
_ARG_TYPE_CONFLICTS = {}
_ARG_TYPE_SRC = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "脊髓统.py")


def _arg_table():
    """参数的真实类型/默认值，懒算一次并缓存（AST 读 脊髓统.py 的 arg()/has()）。"""
    global _ARG_TYPES, _ARG_TYPE_CONFLICTS
    if _ARG_TYPES is None:
        try:
            import 参数类型 as _PT
            _ARG_TYPES, _ARG_TYPE_CONFLICTS = _PT.table(_ARG_TYPE_SRC)
        except Exception:
            _ARG_TYPES, _ARG_TYPE_CONFLICTS = {}, {}
    return _ARG_TYPES


def _arg_type(name):
    """真实类型：int（含 float）/bool/string；源码里没声明的参数退回 string。"""
    rec = _arg_table().get(name)
    if not rec:
        return "string"
    t = rec.get("type")
    if t == "bool":
        return "bool"
    if t in ("int", "float"):
        return "int"
    return "string"


def _arg_default(name):
    """真实默认值；`null` 型（源码给 None）仍回空串，避免 args[].default 出现 null。"""
    rec = _arg_table().get(name)
    if not rec:
        return ""
    if rec.get("type") == "null":
        return ""
    return rec.get("default")


def arg_type_conflicts():
    """同名参数在不同动词给了不同默认的那些（给自检用）。"""
    _arg_table()
    return dict(_ARG_TYPE_CONFLICTS)


def unresolved_args(names):
    """names 里源码既没 arg() 也没 has() 声明的那些——上层用它报出来，而不是猜。"""
    t = _arg_table()
    return sorted(n for n in names if n not in t)


_PARAM_DRIFT = {}

_VERB_ARGS_SRC = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "脊髓统.py")
_VERB_ARGS_CACHE = None


def _verb_args_table():
    """每个动词的**执行器真值**参数表——AST 读 脊髓统._VERB_ARGS，不 import。

    2026-12-14 债 ability-param-override-ghost：参数曾在这里写两份（`_r(...)` 一份、
    `_PARAM_OVERRIDE` 再整体覆盖一份），`_r` 那份与真值打架 10 条、`_PARAM_OVERRIDE`
    与 `_VERB_ARGS` 也不是零差异（6 条）。现在唯一真源是执行器的 `_VERB_ARGS`；
    `_r` 里的 params 只是可读的声明副本，与真值不同就记进 `_PARAM_DRIFT`，由测试报出来。
    """
    global _VERB_ARGS_CACHE
    if _VERB_ARGS_CACHE is None:
        import ast
        import io
        _src = io.open(_VERB_ARGS_SRC, encoding="utf-8").read()
        _v = {}
        for _n in ast.parse(_src).body:
            if isinstance(_n, ast.Assign) and any(
                    getattr(_t, "id", "") == "_VERB_ARGS" for _t in _n.targets):
                try:
                    _v = ast.literal_eval(_n.value)
                except Exception:
                    _v = {}
                break
        _VERB_ARGS_CACHE = {k: list(v) for k, v in (_v or {}).items()}
    return _VERB_ARGS_CACHE


def param_drift():
    """`_r(...)` 声明与执行器真值不一致的动词：{verb: (声明, 真值)}。"""
    return dict(_PARAM_DRIFT)


def _fill_signature(row):
    """按 params 派生 args，按 receipt_fields 派生 receipt_keys，示例取 _EXAMPLES 的真值。"""
    _truth = _verb_args_table().get(row["verb"])
    if _truth is not None:
        if list(row["params"]) != list(_truth):
            _PARAM_DRIFT[row["verb"]] = (list(row["params"]), list(_truth))
        row["params"] = list(_truth)
    params = list(row.get("params") or [])
    req = set()
    for g in (row.get("required") or []):
        req.update(str(g).split("|"))
    row["args"] = [{"name": p, "required": p in req, "type": _arg_type(p),
                    "default": _arg_default(p)} for p in params]
    row["receipt_keys"] = [k for k in (row.get("receipt_fields") or [])
                           if "." not in str(k) and "<" not in str(k)]
    note = str(row.get("note") or "")
    if "回执键未实测" not in note:
        row["note"] = _UNMEASURED_NOTE + ("。" + note if note else "")
    ex = list(_EXAMPLES.get(row["verb"]) or [])
    row["examples"] = [ex] if ex else []
    return row


def _build_rows(rows):
    """把 `_r(...)` 造的行补齐成 FIELDS 的完整形状，并**当场核对**（唯一的构造出口）。

    形状不对就 raise：宁可 import 时炸，也不许留一张「少三键、note 没前缀」的半张表
    让下游按错的形状读（债 sense-ability-row-two-phase-build）。
    """
    out = []
    for row in rows:
        _fill_signature(row)
        if tuple(row.keys()) != FIELDS:
            raise RuntimeError("能力表行形状与 FIELDS 不一致（verb=%r，实际=%s）"
                               % (row.get("verb"), tuple(row.keys())))
        out.append(row)
    return out


_ROWS = _build_rows(_ROWS)


_ROWS_VERBS = tuple(r["verb"] for r in _ROWS)

# ── 清单：唯一来源是 动词属性.all_verbs()（ast 读 脊髓统._VERB_TABLE 的 dispatch=True 行）──
# 本文件只描述；「有哪些动词、按什么顺序」一律不在这里拍板。
# 例外只有一个：副本目录（`插件\dsh-spine\python`、`开源\spine\spine\_engine`）带的是本文件的
# 旧快照、没带 动词来源.py，import 会失败。那里退回本表顺序，`_VERBS_SRC` 写明原因、
# `problems()` 也会报——不许「悄悄退化成两份口径」。
try:
    import 动词属性 as _VA
    VERBS = tuple(_VA.all_verbs())
    _VERBS_SRC = "动词属性.all_verbs()"
except Exception as _e:                # 只在缺 动词属性/动词来源.py 的副本里发生
    VERBS = _ROWS_VERBS
    _VERBS_SRC = "回退 _ROWS 顺序（读不到 动词属性/动词来源：%r）" % (_e,)

_ORDER = {v: i for i, v in enumerate(VERBS)}


def _ordered(items):
    """按 VERBS 排；清单里没有的行（描述写多了）排末尾，同级按名字稳定。"""
    return sorted(items, key=lambda r: (_ORDER.get(r["verb"], len(_ORDER)), r["verb"]))


def rows():
    """返回全部记录（深拷贝一层的字典列表，调用方改不到内部常量）。

    顺序 = VERBS = 分派表源码顺序（2026-12-13 fix-verb-drift 定：不再按 `_ROWS` 书写顺序）。
    """
    return [_copy_row(r) for r in _ordered(_ROWS)]


def _copy_row(r):
    """深拷：`args` 是 list[dict]，`list(v)` 只复制外层——改 `args[0]["type"]` 会污染 `_ROWS`。"""
    return copy.deepcopy(r)


def rows_all():
    """2026-12-12（节点 1a12a1ca）：全集访问器。

    `测试_动词自描述.py:355` 与 `_patch1.py:105` 的注释都按 `rows_all()` 这个名字数
    「52 条全集」，但 12-10 之后这版 `能力表.py` 只留了 `rows()`。两者语义本来就相同
    （`rows()` 返回的就是整张 `_ROWS`、不是过滤后的子集），所以这里只补名字、不改口径。
    """
    return rows()


def by_verb(verb):
    """按动词名取一条（深拷，与 rows() 同口径）；没有就 None。"""
    for r in _ROWS:
        if r["verb"] == verb:
            return _copy_row(r)
    return None


def filter_danger(level):
    """按危险级筛；level 空/None 返回全部。level 不合法抛 ValueError（让调用方回 rc=2）。"""
    if not level:
        return rows()
    lv = str(level).strip().lower()
    if lv not in DANGER_LEVELS:
        raise ValueError("danger 只认 %s（收到 %r）" % ("/".join(DANGER_LEVELS), level))
    return [r for r in rows() if r["danger"] == lv]


def counts():
    """各级条数（过滤判定要用：全量里某级的计数必须等于按该级过滤后的条数）。"""
    return {lv: sum(1 for r in _ROWS if r["danger"] == lv) for lv in DANGER_LEVELS}


def problems():
    """自洽检查：字段齐全、danger 合法、required ⊆ params、动词不重复、顺序无空。返回问题列表。"""
    bad = []
    seen = set()
    for i, r in enumerate(_ROWS):
        miss = [f for f in FIELDS if f not in r]
        if miss:
            bad.append("第 %d 条缺字段：%s" % (i + 1, ",".join(miss)))
        extra = [k for k in r if k not in FIELDS]
        if extra:
            bad.append("%s 有多余字段：%s" % (r.get("verb"), ",".join(extra)))
        v = r.get("verb")
        if v in seen:
            bad.append("动词重复：%s" % v)
        seen.add(v)
        if r.get("danger") not in DANGER_LEVELS:
            bad.append("%s 的 danger 非法：%r" % (v, r.get("danger")))
        _params = set(r.get("params") or [])
        notin = []
        for p in r.get("required") or []:
            _segs = str(p).split("|")
            if any((not _one) or (_one != _one.strip()) for _one in _segs):
                bad.append("%s 的 required 写法非法（`a|b` 拆开后不许空段/空格）：%r" % (v, p))
                continue
            for _one in _segs:
                if _one not in _params:
                    notin.append(p)
                    break
        if notin:
            bad.append("%s 的 required 不在 params 里：%s" % (v, ",".join(notin)))
        if not isinstance(r.get("preconditions"), list) or not r.get("preconditions"):
            bad.append("%s 的 preconditions 空" % v)
        if not isinstance(r.get("receipt_fields"), list) or not r.get("receipt_fields"):
            bad.append("%s 的 receipt_fields 空" % v)
    # 清单与描述必须是同一批动词（2026-12-13 fix-verb-drift）：分派表加了动词而这里没写描述 →
    # 报「无描述」；这里写多了而分派表没有 → 报「白写」。顺序差异不报（顺序本来就由上游定）。
    _only_cli = [v for v in VERBS if v not in seen]
    _only_tbl = [v for v in _ROWS_VERBS if v not in set(VERBS)]
    if _only_cli:
        bad.append("分派表有、能力表无描述（%d 个）：%s" % (len(_only_cli), ",".join(_only_cli)))
    if _only_tbl:
        bad.append("能力表有、分派表没有（%d 个）：%s" % (len(_only_tbl), ",".join(_only_tbl)))
    return bad


if __name__ == "__main__":
    import json
    print(json.dumps(rows(), ensure_ascii=False, indent=1))


_HERE = _os.path.dirname(_os.path.abspath(__file__))


# 2026-12-14 core-monolith-scope-creep 第二十六层：从 脊髓统 搬来。
def dispatch_table(fn_name="_main_impl", src=None):
    """`{动词: 该分支的行数}` —— 主分派 if/elif 链的静态账（**只在读源码时算，不参与运行**）。

    **「行数」的精确语义**（2026-12-14 六层踩过）：从这行 `cmd == "x"` 起到**下一个**
    `cmd == "y"` 之前——中间除了这支自己的代码，还包括它之后**不属于任何分支的公共收尾**。
    所以 `click` 报 604 行，而直接取 `if cmd == "click":` 那个 `If` 节点的 `end_lineno` 只有
    287 行（那只是它自己的块）。两个数都对，差的是「到下一分支」vs「本块体」；想知道某分支
    自己的体有多长，用 ast 直接量 `If` 节点，别用这个函数。

    分支数也会随重构变：把纯转发动词收进 `_QUICK_DISPATCH` 表后，源码里少了那些
    `if cmd == "x"` 字面量，这里的分支数就从 45 掉到 30（预期后果，不是退化）。

    2026-12-14（core-main-impl-god-if）：`_main_impl` 是一条两千多行的 `if cmd == "…"` 链，
    没有表、没有登记、加一个动词要在两千行里找位置。这里先把「有哪些分支、各占多少行」变成可查的数，
    让「哪个分支该抽出去」有依据；**分派顺序仍是源码的书写顺序**，本函数不接管任何判定。

    未识别的 test 形状（如 `if cmd in (...)`）不计入；要统计它们得先统一写法。
    """
    import ast as _ast
    import io as _io
    path = src or _os.path.join(_HERE, "脊髓统.py")
    try:
        tree = _ast.parse(_io.open(path, encoding="utf-8").read())
    except Exception:
        return {}
    out = {}
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.FunctionDef) or node.name != fn_name:
            continue
        for sub in _ast.walk(node):
            if not isinstance(sub, _ast.If):
                continue
            t = sub.test
            if isinstance(t, _ast.Compare) and isinstance(t.left, _ast.Name) \
                    and t.left.id == "cmd" and len(t.comparators) == 1 \
                    and isinstance(t.comparators[0], _ast.Constant) \
                    and isinstance(t.comparators[0].value, str):
                name = t.comparators[0].value
                out[name] = max(out.get(name, 0), sub.end_lineno - sub.lineno + 1)
    return out


# 2026-12-14 core-monolith-scope-creep 第二十七层：从 脊髓统 搬来。
def os_parse(raw):
    """拆 `os` 的 argv：子命令 + `--danger` 取值，顺手判重复与多余位置参数。

    返回 (sub, danger, (rc, body)|None)。子命令只认 status / capabilities；
    `danger is None` 表示没给 `--danger`，`""` 表示给了但没值（交给 bad_danger 判）。
    """
    sub, danger, i, seen, n = "", None, 0, {}, len(raw)
    _HINT = ("用法：python 脊髓统.py os status ｜ "
             "python 脊髓统.py os capabilities [--json] [--danger 级] [--table]")
    while i < n:
        t = raw[i]
        if not t.startswith("-"):
            if i == 0:
                sub = t
                i += 1
                continue
            return "", None, (2, json.dumps(
                {"ok": False, "verb": "os", "arg_gate": True, "reason": "unexpected_positional",
                 "got": t, "state": "no_effect", "rc": 2, "hint": _HINT,
                 "why": "os 只认一个子命令（status / capabilities），多了这个位置参数：%s" % t},
                ensure_ascii=False))
        name, eq, val = t[2:].partition("=")
        seen[name] = seen.get(name, 0) + 1
        if name == "danger":
            if eq:
                danger = val
            elif i + 1 < n and not raw[i + 1].startswith("-"):
                danger = raw[i + 1]
                i += 1
            else:
                danger = ""
        i += 1
    dup = sorted(k for k, c in seen.items() if c > 1)
    if dup:
        return "", None, (2, json.dumps(
            {"ok": False, "verb": "os", "arg_gate": True, "reason": "duplicate_arg",
             "duplicate": ["--" + k for k in dup], "state": "no_effect", "rc": 2, "hint": _HINT,
             "why": "同一个参数给了不止一次：%s" % " ".join("--" + k for k in dup)},
            ensure_ascii=False))
    return sub, danger, None
