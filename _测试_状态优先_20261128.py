# -*- coding: utf-8 -*-
"""状态优先：type 落地判定（打字前后读控件文字）。纯假函数，不动键鼠。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import 脊髓统 as S

cases = []

def chk(name, cond, extra=""):
    cases.append({"case": name, "pass": bool(cond), "extra": extra})

# 1) 文字变长 → 成功，state_fields 有 text
d = {"ok": True}
d = S._type_state_verdict(d, "abc", "abc状态")
chk("文字变了→成功", d["ok"] and d.get("text_changed") is True and d.get("state_fields") == ["text"],
    "lens %s→%s" % (d.get("text_before_len"), d.get("text_after_len")))

# 2) 文字一模一样 → 判没落地
d = {"ok": True}
d = S._type_state_verdict(d, "abc", "abc")
chk("文字没变→判失败", (d["ok"] is False) and d.get("reason") == "text_unchanged" and d.get("state_fields") == [])

# 3) 读不到（None）→ 不下结论，仍 ok
d = {"ok": True}
d = S._type_state_verdict(d, None, "abc")
chk("读不到→不下结论", d["ok"] and "text_changed" not in d)

# 4) 本来就没落地（ok 已 False）→ 不改写原因，但仍带长度证据
d = {"ok": False, "reason": "focus_not_editable"}
d = S._type_state_verdict(d, "x", "x")
chk("已失败→保留原原因", d["reason"] == "focus_not_editable" and d.get("text_changed") is False)

# 5) 删字（变短）也算变了
d = {"ok": True}
d = S._type_state_verdict(d, "abcd", "ab")
chk("变短也算变", d["ok"] and d.get("text_changed") is True)

ok = sum(1 for c in cases if c["pass"])
print(json_dump := __import__("json").dumps({"pass": ok, "total": len(cases), "cases": cases}, ensure_ascii=False, indent=1))
sys.exit(0 if ok == len(cases) else 1)
