import io, os, time
p = "脊髓统.py"
s = open(p, encoding="utf-8").read()
marker = "    if sub == \"start\":\n        tid = _pos()"
assert s.count(marker) == 1, s.count(marker)
block = '''    # --- 2026-12-10 (node 069e1114): --hud only spawns an independent overlay process ---
    def _spawn_hud(tid):
        try:
            import 任务簿 as _B
            root = _B._root()
        except Exception:
            root = os.path.join(HERE, "任务")
        hpy = os.path.join(HERE, "hud", "hud.py")
        if not os.path.exists(hpy):
            return None
        exe = sys.executable
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(cand):
            exe = cand
        try:
            p = subprocess.Popen([exe, hpy, "--root", root, "--task-id", tid],
                                 cwd=HERE, close_fds=True,
                                 creationflags=0x00000008 | 0x08000000,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return p.pid
        except Exception:
            return None

''' + marker
s = s.replace(marker, block, 1)
m2 = '''            r = _B.start(tid, owner=_who())
        except Exception as e:
            return _book_fail(e)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)'''
assert s.count(m2) == 1, s.count(m2)
s = s.replace(m2, '''            r = _B.start(tid, owner=_who())
        except Exception as e:
            return _book_fail(e)
        # 2026-12-10: without --hud this branch is never taken
        if _has("--hud"):
            _spawn_hud(tid)
        return (0 if r.get("ok") else 1), json.dumps(r, ensure_ascii=False)''', 1)
open(p, "w", encoding="utf-8").write(s)
print("patched", open(p, encoding="utf-8").read().count("_spawn_hud"))
