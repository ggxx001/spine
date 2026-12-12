import io
p = "脊髓统一.tmp"
p = "脊髓统.py"
s = io.open(p, encoding="utf-8").read()
old = '''    for p in cands:
        s, p, _why = _读实例(p)'''
new = '''    # 2026-12-05（节点 4182 C1 修）：同一个标签可能留下好几轮旧侧车，按 mtime 从新到旧找，
    # 否则「期望」会拿上一轮那个窗口的身份（那正是「连错环境」）。
    def _mt(x):
        try:
            return os.path.getmtime(x)
        except Exception:
            return 0.0
    cands.sort(key=_mt, reverse=True)
    for p in cands:
        s, p, _why = _读实例(p)'''
assert old in s
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8").write(s)
import ast; ast.parse(s); print("OK")
