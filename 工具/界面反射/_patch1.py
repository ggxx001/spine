import io,re
p='能力表.py'
s=open(p,encoding='utf-8').read()
orig=s

# --- 1) amount/gap 默认值改整数（m1）
s=s.replace('"by": "", "dir": "down", "amount": "3", "gap": "260", "op": "status", "full": False,',
            '"by": "", "dir": "down", "amount": 3, "gap": 260, "op": "status", "full": False,')

# --- 2) 通用旗标副本（示例与 problems 判据要认它）
anchor='_BOOL_PREFIX = ("allow-", "no-", "expect", "elem-state", "guard-")'
uni='''# 平台层对所有动词都认的旗标（与 脊髓统._UNIVERSAL_ARGS 同集合；这里只用于「示例/回执键」判据，
# 参数闸的真身仍在 脊髓统，不在这里执行任何拦截）。
_UNIVERSAL = frozenset({
    "careful", "fast", "dry", "full", "json", "receipt", "handle", "interface", "kind",
    "lease-id", "refind", "tpl", "window", "reason", "trace-parent", "no-snap",
    "parse-only", "help", "owner", "allow-now",
})
# any-of 必填的固定句式（review m6：required 只能写名字数组，组合约束写不清 → 写进 note 开头）
_REQUIRED_HINTS = {
    "click": "必填：--x+--y 或 --name/--selector",
    "rclick": "必填：--x+--y",
    "dbl": "必填：--x+--y",
    "hover": "必填：--x+--y",
    "drag": "必填：--from+--to 或四点 --x/--y/--x2/--y2",
    "scroll": "必填：--window（或 @fg）+ --dir",
    "act": "必填：--name",
}
'''+anchor
s=s.replace(anchor,uni,1)

# --- 3) _fill_signature：只留真示例；回执键只取顶层；note 前置必填句式
old_fill=s[s.index('    row["receipt_keys"] = list(row.get("receipt_fields") or [])'):s.index('    return row\n\n\n_ALL_ROWS')]
new_fill='''    # 回执键只放**顶层键**：receipt_fields 里有 models.<名>.enabled / trace.total 这类嵌套路径，
    # 调用方按 key 取值会取空（review m4）。嵌套路径不进判据字段，留在 note 里说明。
    row["receipt_keys"] = [k for k in (row.get("receipt_fields") or [])
                           if "." not in str(k) and "<" not in str(k)]
    hint = _REQUIRED_HINTS.get(row["verb"])
    if hint and not str(row.get("note") or "").startswith(hint):
        row["note"] = hint + "。" + str(row.get("note") or "")
    # 示例只认真值：没有实测 argv 就是 []，由 problems()/测试判红（review C1：以前在这里
    # 用 required 拼出 `<ACT>` 占位，等于给了条抄了也跑不了的命令）。
    ex = list(_EXAMPLES.get(row["verb"]) or [])
    row["examples"] = [ex] if ex else []
'''
s=s.replace(old_fill,new_fill,1)

# --- 4) _EXAMPLES 整表换掉：52 条真值，无尖括号占位
start=s.index('_EXAMPLES = {')
end=s.index('for _row in _ALL_ROWS:\n    _fill_signature(_row)')
EX = r'''_EXAMPLES = {
    "act": ['--name', '__schema_probe__', '--window', '__schema_probe__', '--dry'],
    "arc": ['--name', '__schema_probe__', '--dry'],
    "click": ['--x', '100', '--y', '100', '--window', '__schema_probe__', '--dry'],
    "dbl": ['--x', '100', '--y', '100', '--window', '__schema_probe__', '--dry'],
    "drag": ['--from', '100,100', '--to', '200,200', '--window', '__schema_probe__', '--dry'],
    "elements": ['--window', '__schema_probe__', '--timeout-ms', '800'],
    "find": ['--name', '__schema_probe__', '--window', '__schema_probe__', '--deadline-ms', '300'],
    "focus": ['--name', '__schema_probe__'],
    "gate": ['--full'],
    "go": ['--page', '__schema_probe__'],
    "hover": ['--x', '100', '--y', '100', '--window', '__schema_probe__', '--dry'],
    "icons": ['--tag', '__schema_probe__', '--want', '1'],
    "key": ['--keys', '{ESC}', '--window', '__schema_probe__', '--dry'],
    "learn": ['--tag', '__schema_probe__', '--index', '1', '--dry'],
    "lease": ['--op', 'list'],
    "ledger": ['--note', '示例：节点交付一行记录'],
    "lessons": ['--full'],
    "list-windows": ['--full'],
    "macro": ['--name', '__schema_probe__', '--dry'],
    "mem": ['--task', '__schema_probe__', '--stats'],
    "menu": ['--window', '__schema_probe__', '--path', '文件/退出', '--dry'],
    "menupath": ['--path', '文件/退出', '--dry'],
    "models": ['--full'],
    "msg": ['--list'],
    "observe": ['--seconds', '0'],
    "ops": ['--ops', '[{"verb": "status"}]'],
    "os": ['--op', 'status'],
    "pixel": ['--rect', '0,0,100,100'],
    "pixeldiff": ['--rect', '0,0,100,100'],
    "plan": ['--name', '__schema_probe__', '--dry'],
    "popups": ['--full'],
    "preflight": ['--window', '__schema_probe__'],
    "ps": ['--receipt'],
    "rclick": ['--x', '100', '--y', '100', '--window', '__schema_probe__', '--dry'],
    "record": ['--action', 'example'],
    "region": ['--x', '0', '--y', '0', '--w', '100', '--h', '100'],
    "scroll": ['--dir', 'down', '--window', '__schema_probe__', '--dry'],
    "see": ['--window', '__schema_probe__'],
    "selfcheck": ['--window', '__schema_probe__'],
    "sense": ['--since', '0'],
    "settext": ['--window', '__schema_probe__', '--name', '__schema_probe__'],
    "sheet": ['--window', '__schema_probe__'],
    "status": ['--full'],
    "task": ['status', '--task', '__schema_probe__'],
    "text": ['--text', 'x', '--window', '__schema_probe__'],
    "type": ['--text', 'x', '--window', '__schema_probe__', '--dry'],
    "verify": ['--window', '__schema_probe__', '--text', 'x'],
    "verbs": ['--full'],
    "vitals": ['--full'],
    "wait": ['--stable'],
    "window": ['--full'],
    "windows": ['--full'],
}
# 上表 52 条 = rows_all() 全集，每条都是**真值 argv**（照抄能跑）：动作类一律带 --dry，
# 窗口名用 schema 探针名 __schema_probe__（真实存在这种窗口时才命中，不会误点别人的窗）。
# 禁止尖括号占位——`<ACT>` 那种抄了等于没抄（review C1）。
'''
s = s[:start] + EX + s[end:]

# --- 5) problems()：示例非空/无占位、回执键顶层、旗标认通用集
s=s.replace('''        for ex in r.get("examples") or []:
            stray = [t for t in ex if str(t).startswith("--") and str(t)[2:].split("=", 1)[0] not in _params]''',
'''        if not (r.get("examples") or []):
            bad.append("%s 的 examples 为空（判据：每个动词至少一条可跑示例）" % v)
        for k in r.get("receipt_keys") or []:
            if "." in str(k) or "<" in str(k):
                bad.append("%s 的 receipt_keys 含非顶层键：%r" % (v, k))
        for ex in r.get("examples") or []:
            ph = [t for t in ex if "<" in str(t) or ">" in str(t)]
            if ph:
                bad.append("%s 的示例里有占位符：%s" % (v, ph))
            stray = [t for t in ex if str(t).startswith("--")
                     and str(t)[2:].split("=", 1)[0] not in _params
                     and str(t)[2:].split("=", 1)[0] not in _UNIVERSAL]''')

open(p,'w',encoding='utf-8').write(s)
print('changed', len(orig), '->', len(s))
