import io
p1 = "_测试_判据_20261205.py"
s = io.open(p1, encoding="utf-8").read()

# 1) click 整窗差分：新契约要求调用方 nonce（window_changed 必须带 nonce）
old = '''                             window_changed_source="printwindow",
                             diff_regions={"near": {"significant": True, "changed_px": 12,
                                                    "center": [3, 4]}}))'''
new = '''                             window_changed_source="printwindow",
                             # 2026-12-05（节点 4182 C4）：整窗变了必须带调用方 nonce ＋ 动作前后
                             # 的行证据；之前这条用例只是把回执塞满字段就期望放行。
                             nonce="N1", diff_rows_before=["基线"],
                             diff_rows_after=["基线", "新行:N1"],
                             diff_regions={"near": {"significant": True, "changed_px": 12,
                                                    "center": [3, 4]}}))'''
assert old in s
s = s.replace(old, new)

# 2) menu 证据齐全：身份期望取目标窗口真实所有者 pid；新窗口行各带自己的 pid
old2 = '''    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770"}]},
                        "precheck": {"levels": [{"level": 0, "verdict": "ok"},
                                                {"level": 1, "verdict": "ok"}]}})
    assert r["pass"] is True, r'''
new2 = '''    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        # 2026-12-05（节点 4182 C4）：身份期望改取目标窗口真实所有者 pid
                        # （GetWindowThreadProcessId），新窗口行必须各带自己的 pid。
                        "menu_owner_pid": 99, "diff_rows_before": [1, 2, 3],
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770", "pid": 99}]},
                        "precheck": {"levels": [{"level": 0, "verdict": "ok"},
                                                {"level": 1, "verdict": "ok"}]}})
    assert r["pass"] is True, r'''
assert old2 in s
s = s.replace(old2, new2)
io.open(p1, "w", encoding="utf-8").write(s)
import ast; ast.parse(s)

p2 = "_测试_生产验收_20261205.py"
s2 = io.open(p2, encoding="utf-8").read()
old3 = '''                        "effect": {"target_pid": 99, "new_windows": [{"h": 1, "c": "#32770"}]},'''
print("old3 count:", s2.count(old3))
io.open(p2, "w", encoding="utf-8").write(s2)
print("done")
