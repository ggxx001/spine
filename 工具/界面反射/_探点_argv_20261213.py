# -*- coding: utf-8 -*-
"""改前/改后同一把尺：只跑只读动词，采集 rc + stdout + 耗时。

用法：python _探点_argv_20261213.py --tag 改前
输出：_探点_argv_<tag>.json  + 控制台一张表
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")
PROBE = "__argv_probe__"

ENV = os.environ.copy()
ENV.update({"SPINE_EVIDENCE": "0", "SPINE_OCR_FALLBACK": "0", "PYTHONIOENCODING": "utf-8"})

# (组, 用例名, argv)
CASES = [
    # ── A. 缺必填参数 ───────────────────────────────────────────────
    ("缺参", "find/无参", ["find"]),
    ("缺参", "find/只给name", ["find", "--name", PROBE]),
    ("缺参", "elements/无参", ["elements"]),
    ("缺参", "type/无参", ["type"]),
    ("缺参", "verify/无text", ["verify", "--window", PROBE]),
    ("缺参", "task/submit无文件", ["task", "submit"]),
    ("缺参", "plan/save无name", ["plan", "save"]),
    ("缺参", "mem/无参", ["mem"]),
    ("缺参", "lease/坏op", ["lease", "--op", "___nope___"]),
    # ── B. 默认值 / 单位 ────────────────────────────────────────────
    ("默认", "wait/裸调", ["wait", "--stable"]),
    ("默认", "wait/seconds=0", ["wait", "--stable", "--seconds", "0"]),
    ("默认", "find/裸deadline", ["find", "--window", PROBE, "--name", PROBE, "--dry"]),
    ("默认", "elements/裸timeout", ["elements", "--window", PROBE, "--timeout-ms", "300"]),
    # ── C. 全局 --json 在动词内 ────────────────────────────────────
    ("全局", "status/裸", ["status"]),
    ("全局", "status/--json", ["status", "--json"]),
    ("全局", "find/--json", ["find", "--window", PROBE, "--name", PROBE, "--dry", "--json"]),
    ("全局", "type/text=--json(歧义)", ["type", "--text", "--json", "--window", PROBE, "--dry"]),
    ("全局", "type/正常", ["type", "--text", "x", "--window", PROBE, "--dry"]),
    # ── D. --help ──────────────────────────────────────────────────
    ("帮助", "find/--help", ["find", "--help"]),
    ("帮助", "status/--help", ["status", "--help"]),
    ("帮助", "verbs/--help", ["verbs", "--help"]),
    # ── E. 兼容抽查（老命令行，必须逐字节不变）────────────────────
    ("兼容", "status", ["status"]),
    ("兼容", "verbs", ["verbs"]),
    ("兼容", "windows", ["windows"]),
    ("兼容", "plan", ["plan"]),
    ("兼容", "task/status", ["task", "status"]),
    ("兼容", "lease/list", ["lease", "--op", "list"]),
    ("兼容", "mem/stats", ["mem", "--task", "argv-probe", "--stats"]),
    ("兼容", "sense/since0", ["sense", "--since", "0"]),
    ("兼容", "find/dry", ["find", "--window", PROBE, "--name", PROBE, "--dry", "--deadline-ms", "300"]),
    ("兼容", "elements", ["elements", "--window", PROBE, "--timeout-ms", "300"]),
    ("兼容", "icons", ["icons", "--tag", PROBE, "--want", "1"]),
]


def run_once(argv, timeout=90):
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, SPINE] + argv, cwd=HERE, env=ENV,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"rc": r.returncode, "stdout": r.stdout or "", "stderr": r.stderr or "",
                "wall_ms": int((time.time() - t0) * 1000), "timeout": False}
    except subprocess.TimeoutExpired:
        return {"rc": None, "stdout": "", "stderr": "TIMEOUT", "wall_ms": timeout * 1000, "timeout": True}


def main():
    tag = "改前"
    for i, a in enumerate(sys.argv):
        if a == "--tag" and i + 1 < len(sys.argv):
            tag = sys.argv[i + 1]
    rows = []
    for grp, name, argv in CASES:
        r = run_once(argv)
        body = r["stdout"].strip()
        try:
            rec = json.loads(body)
        except Exception:
            rec = None
        rows.append({
            "group": grp, "case": name, "argv": argv,
            "rc": r["rc"], "wall_ms": r["wall_ms"], "timeout": r["timeout"],
            "stdout": r["stdout"], "stderr": r["stderr"],
            "json_ok": isinstance(rec, dict),
            "receipt_verb": (rec or {}).get("verb"),
            "state": (rec or {}).get("state"),
            "ok": (rec or {}).get("ok"),
            "reason": (rec or {}).get("reason"),
            "why": (rec or {}).get("why"),
            "next": (rec or {}).get("next"),
            "perf": {k: (rec or {}).get(k) for k in ("api_version", "contract", "receipt", "full") if isinstance(rec, dict) and k in rec},
            "keys": sorted(rec.keys()) if isinstance(rec, dict) else [],
        })
        print("[%s] %-22s rc=%-3s %5dms %s" % (
            grp, name, r["rc"], r["wall_ms"],
            (rows[-1]["why"] or rows[-1]["reason"] or "")[:80]))
    out = os.path.join(HERE, "_探点_argv_%s.json" % tag)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"tag": tag, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "spine_mtime": os.path.getmtime(SPINE), "rows": rows}, f,
                  ensure_ascii=False, indent=1)
    print("→", out)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
