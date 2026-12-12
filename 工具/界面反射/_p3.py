p='脊髓统.py'
s=open(p,encoding='utf-8').read()

# ---- C2: owner / allow-now 是平台层旗标，必须通用
old_u = '''    "lease-id", "refind", "tpl", "window", "reason", "trace-parent", "no-snap", "parse-only",
                  "help",  # 2026-12-11：see/verbs 都写 `--help`，属全局约定
                  })'''
new_u = '''    "lease-id", "refind", "tpl", "window", "reason", "trace-parent", "no-snap", "parse-only",
                  "help",  # 2026-12-11：see/verbs 都写 `--help`，属全局约定
    # 2026-12-11 review-1 C2：owner 由 _owner_name() 读、_owner_guard() 对**所有** OWNER_MOVING
    # 动词调用（8792），allow-now 由 _allow_now_reason() 读；它们不是某个动词的私有参数。
    # 漏登记的后果是真的回归：hover/drag/key/scroll --owner 被闸判 rc=2（既有一句话上手文档
    # 第 53 行要求跨会话显式 --owner）。
    "owner", "allow-now",
                  })'''
assert old_u in s
s = s.replace(old_u, new_u, 1)

# ---- m3/m2: 扫描时区分「旗标」与「旗标的值」，next 文案分两段
old_g = '''    allowed = frozenset(allowed)
    argv = sys.argv[2:]
    unknown = []
    for t in argv:
        if not t.startswith("--"):
            continue                    # 位置参数与负数值不算旗标
        name = t[2:].split("=", 1)[0]
        if name not in allowed and name not in _UNIVERSAL_ARGS:
            unknown.append(t)'''
new_g = '''    allowed = frozenset(allowed)
    argv = sys.argv[2:]
    unknown = []
    i = 0
    while i < len(argv):
        t = argv[i]
        i += 1
        if t == "--":
            break                       # end-of-options：其后一律当值
        if not t.startswith("--"):
            continue                    # 位置参数与负数值不算旗标
        name = t[2:].split("=", 1)[0]
        if not name:
            continue
        if name not in allowed and name not in _UNIVERSAL_ARGS:
            unknown.append(t)
            continue
        # 2026-12-11 review-1 m3：`--text --hello` 里的 `--hello` 是**值**不是旗标。
        # 只有「取值类旗标」才吃掉下一个 token；未知旗标不吃，免得把 `--zz 1 --yy` 吞掉。
        if "=" not in t and not _is_switch(name):
            i += 1'''
assert old_g in s
s = s.replace(old_g, new_g, 1)

old_n = '''        body["next"] = "这个动词只收：%s" % (" ".join(sorted("--" + a for a in allowed)) or "（无自有参数）")'''
new_n = '''        body["next"] = "专属旗标：%s；通用旗标：%s" % (
            " ".join(sorted("--" + a for a in allowed)) or "（无自有参数）",
            " ".join(sorted("--" + a for a in _UNIVERSAL_ARGS)))'''
assert old_n in s
s = s.replace(old_n, new_n, 1)

# ---- _is_switch 助手 + 取值旗标集合（放在 _arg_spec_table 之前）
anchor = 'def _arg_spec_table():'
helper = '''# 开关类旗标（不带值）。判据只影响「下一个 token 算不算它的值」，不影响拒/放行——
# 认错方向的代价是漏判一个陌生旗标，所以只登记确定的开关，其余一律按「取值」处理。
_SWITCH_HINT = frozenset({
    "dry", "full", "json", "receipt", "careful", "fast", "parse-only", "help", "handle",
    "refind", "no-snap", "table", "write", "set", "list", "stats", "force", "takeover",
    "hud", "all", "undo", "save", "diff", "pick", "rel", "fuzzy", "replace", "click",
    "stable", "exact", "learn", "keep-going", "neg-selftest", "accel", "no-verify",
    "allow-write", "no-write", "no-model", "fg", "ensure-edit", "allow-now",
    "allow-repeat", "no-change-frames", "allow-covering", "elem-state", "guard-same",
    "lite", "settle", "expect", "try", "no-try", "no-verify", "verify", "click",
})
_SWITCH_PREFIX = ("allow-", "no-", "expect", "guard-")


def _is_switch(name):
    return name in _SWITCH_HINT or name.startswith(_SWITCH_PREFIX)


'''
assert anchor in s
s = s.replace(anchor, helper + anchor, 1)

# ---- m5: 闸回执统一带 验收（原来只有 find 走 _验收关卡）
old_e = '''    if _cmd0 == "find":
        try:
            _df = json.loads(blob)'''
new_e = '''    if _cmd0 and _cmd0 != "find":
        # 参数闸回执也要同一个出口过一遍：以前只有 find 调 _验收关卡，于是 hover/key/type 的
        # 闸回执没有 `验收`，形状不一致（review m5）。
        try:
            _dg = json.loads(blob)
        except Exception:
            _dg = None
        if isinstance(_dg, dict) and _dg.get("arg_gate"):
            _dg = _验收关卡(_cmd0, _dg)
            blob = json.dumps(_dg, ensure_ascii=False)
    if _cmd0 == "find":
        try:
            _df = json.loads(blob)'''
assert old_e in s
s = s.replace(old_e, new_e, 1)

open(p,'w',encoding='utf-8').write(s)
print('patched 脊髓统')
