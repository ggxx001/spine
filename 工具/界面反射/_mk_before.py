# -*- coding: utf-8 -*-
src = open("序列.py", encoding="utf-8").read()
orig_len = len(src)

def cut(text, start_marker, end_marker):
    a = text.index(start_marker)
    b = text.index(end_marker, a)
    return text[:a] + text[b:]

src = cut(src, "# ================================================================ 交人步的确认凭证", "def run_task(task_id, steps, resume=False):")
src = cut(src, "    def _prev_why(i):", "    def _before(i, st):")
src = cut(src, '        # 2026-12-13（P1 flow-human-required-resume）：human_required 是**闸**', '        if _prev == "failed" and norm["write"]:')
assert 'if resume and norm["danger"] and not _confirmed:' in src
src = src.replace('if resume and norm["danger"] and not _confirmed:', 'if resume and norm["danger"]:')
a = src.index("        # 2026-12-13（P1 flow-human-required-resume）：本步是靠人的确认凭证放行的")
b = src.index('        if r.get("no_effect"):', a)
src = src[:a] + src[b:]
open("_before_序列.py", "w", encoding="utf-8", newline="").write(src)
print("baseline bytes %d -> %d (removed %d)" % (orig_len, len(src), orig_len - len(src)))
for k in ("CONFIRM_CONTRACT", "confirm_path", "_human_confirm_take", "_human_gate_row", "_prev_why", "not _confirmed"):
    print(k, "->", k in src)

