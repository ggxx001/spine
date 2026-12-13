# -*- coding: utf-8 -*-
"""把豁免对账的命中表从「按 basename 合并」收紧成「按正本那一份的相对路径」。"""
import io

p = r'D:\嘎嘎大鱼\工具\界面反射\测试_动作通道收口.py'
s = io.open(p, encoding='utf-8').read()
n0 = len(s)

old_decl = """    # 2026-12-13 修债：豁免要按「锚函数正文里还有没有那个字面量」核对，所以正本还要留一份文本。
    # 只在豁免点名的文件上 decode（≤10 个），不碰 5784 个文件的常态扫描路径。
    canon_text = {}"""
new_decl = """    # 2026-12-13 修债：豁免要按「锚函数正文里还有没有那个字面量」核对，所以正本还要留一份文本。
    # 只在豁免点名的文件上 decode（≤10 个），不碰 5784 个文件的常态扫描路径。
    canon_text = {}
    # 同一个 basename 在正本子树里可能有多份（例如 _bak_dpi/ 里的旧拷贝），canon_hits 按 basename
    # 合并会把旧拷贝的动手点算到正本头上（点网页.py:83 就是这么冒出来的）。豁免对账改用**相对路径**
    # 口径的这两张表：只认「正本目录顶层那一份」。
    canon_rel = {}          # basename -> 选定那一份的 rel
    canon_hits_rel = {}     # rel -> {行: [符号]}
    canon_gated_rel = {}    # rel -> {行: 该行是否 own_gate}"""
assert s.count(old_decl) == 1, "decl not found"
s = s.replace(old_decl, new_decl)

old_pick = """                if fn not in canon_meta or os.path.abspath(dirpath) == canon_dir:
                    canon_meta[fn] = metas"""
new_pick = """                if fn not in canon_meta or os.path.abspath(dirpath) == canon_dir:
                    canon_meta[fn] = metas
                    canon_rel[fn] = rel"""
assert s.count(old_pick) == 1, "pick not found"
s = s.replace(old_pick, new_pick)

old_hit = """                    canon_hits.setdefault(fn, {}).setdefault(s["line"], []).append(s["symbol"])
                    canon_gated.setdefault(fn, {})[s["line"]] = bool(
                        canon_gated.get(fn, {}).get(s["line"], False) or gated)"""
new_hit = """                    canon_hits.setdefault(fn, {}).setdefault(s["line"], []).append(s["symbol"])
                    canon_gated.setdefault(fn, {})[s["line"]] = bool(
                        canon_gated.get(fn, {}).get(s["line"], False) or gated)
                    canon_hits_rel.setdefault(rel, {}).setdefault(s["line"], []).append(s["symbol"])
                    canon_gated_rel.setdefault(rel, {})[s["line"]] = bool(
                        canon_gated_rel.get(rel, {}).get(s["line"], False) or gated)"""
assert s.count(old_hit) == 1, "hit not found"
s = s.replace(old_hit, new_hit)

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print("patched:", n0, "->", len(s))
