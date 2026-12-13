# -*- coding: utf-8 -*-
"""把两条对账函数改成吃一个 ctx（正本元信息/文本/rel 口径命中表），并把调用点接上。"""
import io

p = r'D:\嘎嘎大鱼\工具\界面反射\测试_动作通道收口.py'
s = io.open(p, encoding='utf-8').read()
n0 = len(s)
def rep(old, new, tag):
    global s
    assert s.count(old) == 1, "not unique/found: " + tag
    s = s.replace(old, new)

# ── _reconcile_bypass 头
rep("def _reconcile_bypass(canon_meta, canon_text, canon_hits, canon_gated, fname, anchor, pattern):",
    "def _reconcile_bypass(ctx, fname, anchor, pattern):", "bypass sig")

rep('''    metas = canon_meta.get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在（不在这棵树里 / 改名了）：这一条该删" % fname}''',
    '''    metas = ctx["meta"].get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在（不在这棵树里 / 改名了）：这一条该删" % fname}''',
    "bypass meta")

rep('''    own_gates = list(span.get("gate_lines") or [])
    body = _func_body_text(canon_text.get(fname) or "", span)''',
    '''    own_gates = list(span.get("gate_lines") or [])
    body = _func_body_text(ctx["text"].get(fname) or "", span)''', "bypass body")

rep('''    reach = _reach_lines(metas, anchor)
    hits = sorted(ln for ln in canon_hits.get(fname, {}) if ln in reach)
    ungated = [ln for ln in hits if not canon_gated.get(fname, {}).get(ln)]''',
    '''    reach = _reach_lines(metas, anchor)
    # 命中只看「正本目录顶层那一份」——同一 basename 在正本子树里的旧拷贝（_bak_dpi/…）不许顶账。
    rel0 = ctx["rel"].get(fname)
    hits_map = ctx["hits"].get(rel0, {}) if rel0 else ctx["hits_by_name"].get(fname, {})
    gated_map = ctx["gated"].get(rel0, {}) if rel0 else ctx["gated_by_name"].get(fname, {})
    hits = sorted(ln for ln in hits_map if ln in reach)
    ungated = [ln for ln in hits if not gated_map.get(ln)]''', "bypass hits")

# ── _reconcile_flag
rep("def _reconcile_flag(canon_meta, canon_text, fname, anchor, literal):",
    "def _reconcile_flag(ctx, fname, anchor, literal):", "flag sig")

rep('''    metas = canon_meta.get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在：这一条该删" % fname}''',
    '''    metas = ctx["meta"].get(fname)
    if metas is None:
        return "stale", {"note": "正本文件 %s 不存在：这一条该删" % fname}''', "flag meta")

rep('''    base = {"anchor": anchor, "anchor_lines": [span.get("line"), span.get("end")]}
    body = _func_body_text(canon_text.get(fname) or "", span)
    if literal not in body:''',
    '''    base = {"anchor": anchor, "anchor_lines": [span.get("line"), span.get("end")]}
    body = _func_body_text(ctx["text"].get(fname) or "", span)
    if literal not in body:''', "flag body")

# ── 调用点：先组 ctx，再改两处调用
rep('''    known, stale = [], []
    for f, anchor, what, why, pattern in KNOWN_BYPASS:
        verdict, d = _reconcile_bypass(canon_meta, canon_text, canon_hits, canon_gated,
                                       f, anchor, pattern)''',
    '''    known, stale = [], []
    _bypass_ctx = {"meta": canon_meta, "text": canon_text, "rel": canon_rel,
                   "hits": canon_hits_rel, "gated": canon_gated_rel,
                   "hits_by_name": canon_hits, "gated_by_name": canon_gated}
    for f, anchor, what, why, pattern in KNOWN_BYPASS:
        verdict, d = _reconcile_bypass(_bypass_ctx, f, anchor, pattern)''', "call bypass")

rep('''        verdict, d = _reconcile_flag(canon_meta, canon_text, f, anchor, literal)''',
    '''        verdict, d = _reconcile_flag(_bypass_ctx, f, anchor, literal)''', "call flag")

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print("patched ctx:", n0, "->", len(s))
