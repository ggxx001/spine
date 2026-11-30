# -*- coding: utf-8 -*-
"""core 成员（agent-2）2026-11-28 A3/A4/A5 测试与清单生成。

不改任何生产脚本，只读 + 输出两个证据到 交接\：
  1. gen_downgrade_list()  -> 交接\脊髓-模板降级清单-20261128.json
  2. run_find_tests()      -> 交接\脊髓-find实测-20261128.json

用法：
  python _测试_core_20261128.py list    # 只生成降级清单
  python _测试_core_20261128.py find    # 只跑 find 覆盖实测
  python _测试_core_20261128.py all     # 两者都跑（默认）
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))          # <WORKSPACE>
HANDOFF = os.path.join(ROOT, "交接")
LEARNED = os.path.join(HERE, "学习到的元素.json")
TEMPLATE_JUDGE = os.path.join(HERE, "_研究", "模板判定.json")
SPINE = os.path.join(HERE, "脊髓统.py")
PY = sys.executable

STALE_DAYS = 30


def _load_learned():
    try:
        with open(LEARNED, encoding="utf-8") as f:
            return json.load(f).get("items", [])
    except Exception as e:
        print("读学习到的元素.json 失败：%r" % e)
        return []


def _load_judge():
    try:
        with open(TEMPLATE_JUDGE, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print("读模板判定.json 失败：%r" % e)
        return {}


def _age_days(e):
    """last_used 优先，缺则 learned_at，返回天数或 None。"""
    ts = e.get("last_used") or e.get("learned_at")
    if not ts:
        return None
    try:
        from datetime import datetime
        s = str(ts).replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return (datetime.now(dt.tzinfo) - dt).total_seconds() / 86400.0
    except Exception:
        return None


def gen_downgrade_list():
    items = _load_learned()
    judge = _load_judge()
    rows = judge.get("rows", [])

    by_tpl = {}
    for it in items:
        t = os.path.basename(str(it.get("template") or ""))
        if t:
            by_tpl.setdefault(t, []).append(it)

    stale_30d = []      # 判据②：30 天未用
    geom_bad = []       # 判据①：模板判定.json 里 verdict=坐标失效（learned_from 几何失效）

    for it in items:
        age = _age_days(it)
        if age is not None and age > STALE_DAYS:
            stale_30d.append({
                "template": os.path.basename(str(it.get("template") or "")),
                "name": it.get("name") or "",
                "tag": it.get("tag") or "",
                "reason": "30 天未用（age=%.1f 天）" % age,
                "last_used": it.get("last_used") or it.get("learned_at") or "",
            })

    for r in rows:
        if r.get("verdict") != "坐标失效":
            continue
        t = os.path.basename(str(r.get("template") or ""))
        its = by_tpl.get(t, [])
        it = its[0] if its else {}
        geom_bad.append({
            "template": t,
            "name": r.get("name") or it.get("name") or "",
            "tag": r.get("tag") or it.get("tag") or "",
            "win": r.get("win") or "",
            "reason": "坐标失效：模板 center(%s) 已不在当前窗口 rect 内（learned_from 与目标窗口不匹配）" % (
                r.get("center") or "?"),
            "last_used": (it or {}).get("last_used") or (it or {}).get("learned_at") or "",
        })

    out = {
        "generated_by": "core(agent-2)",
        "date": "2026-11-28",
        "rule": "模板降级不删：① learned_from/tag 与目标窗口不匹配；② 30 天未用（last_used 缺则 learned_at）。降级项不参与 top-1、只进候选。",
        "summary": {
            "元素库总数": len(items),
            "坐标失效(几何失效)降级": len(geom_bad),
            "30天未用降级": len(stale_30d),
            "模板判定.json verdict分布": judge.get("summary", {}),
        },
        "downgraded_geom": geom_bad,
        "downgraded_stale_30d": stale_30d,
    }
    os.makedirs(HANDOFF, exist_ok=True)
    dst = os.path.join(HANDOFF, "脊髓-模板降级清单-20261128.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("已写 %s（几何失效 %d 条，30天未用 %d 条）" % (dst, len(geom_bad), len(stale_30d)))
    return dst


def _run_find(name, window, template_first="0"):
    env = dict(os.environ)
    env["SPINE_FIND_TEMPLATE_FIRST"] = template_first
    t0 = time.time()
    p = subprocess.run([PY, SPINE, "find", "--name", name, "--window", window],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=45, env=env)
    ms = int((time.time() - t0) * 1000)
    try:
        j = json.loads((p.stdout or "").strip())
    except Exception:
        j = {"ok": False, "why": "非JSON回执", "raw": (p.stdout or p.stderr or "")[:200]}
    return ms, p.returncode, j


def run_find_tests():
    cases = [
        ("tk", "tk"),
        ("设置", "设置"),
        ("桌宠", "dsh-pet 桌宠（桌面模式）"),
        ("开始", "开始"),
        ("记事本", "记事本 的跳转列表"),
    ]
    rows = []
    for name, win in cases:
        try:
            ms, rc, j = _run_find(name, win)
        except subprocess.TimeoutExpired:
            ms, rc, j = 45000, 124, {"ok": False, "why": "超时45s（web CDP 探测卡住，目标.py 既有行为）"}
        rows.append({
            "window": win, "name": name, "ok": j.get("ok"),
            "layer": j.get("layer"), "source": j.get("source"), "tier": j.get("tier"),
            "ms": j.get("ms"), "total_ms": ms, "rc": rc,
            "by_auto": j.get("by_auto"), "fallback": j.get("fallback"),
            "why": j.get("why"),
            "candidates": j.get("candidates") if isinstance(j.get("candidates"), list) else None,
        })
    out = {
        "generated_by": "core(agent-2)",
        "date": "2026-11-28",
        "env": {"SPINE_FIND_TEMPLATE_FIRST": "0"},
        "note": "本地窗口默认名字层优先（resolve --by auto）；名字层无果退回模板（layer=template）。记事本/资源管理器未开（仅「记事本 的跳转列表」跳转列表），用已开的 tk/设置/桌宠/开始/跳转列表替代；DSH/Edge 属网页壳走 web-first，CDP 探测卡住（目标.py 既有，非本次改动）。",
        "rows": rows,
    }
    os.makedirs(HANDOFF, exist_ok=True)
    dst = os.path.join(HANDOFF, "脊髓-find实测-20261128.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    # 打印覆盖表
    print("\n窗口                             命中  layer      src   tier  总耗时ms  why")
    for r in rows:
        print("%-32s %-5s %-10s %-6s %-5s %-8s %s" % (
            r["window"][:32], r["ok"], r["layer"], r["source"], r["tier"],
            r["total_ms"], (r["why"] or "")[:50]))
    print("已写 %s" % dst)
    return dst


def _run_a6(cmdargs):
    p = subprocess.run([PY, SPINE] + cmdargs, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=30)
    try:
        j = json.loads((p.stdout or "").strip())
    except Exception:
        j = {"ok": False, "raw": (p.stdout or p.stderr or "")[:200]}
    return p.returncode, j


def run_a6_tests():
    """A6 单测：三种 refused 回执带非空 reason+next；未知动词 human_required=true。"""
    cases = [
        ("click 缺坐标", ["click"],
         lambda j: j.get("state") == "refused" and bool(j.get("reason")) and bool(j.get("next"))),
        ("click 坐标越界", ["click", "--x", "99999", "--y", "99999"],
         lambda j: j.get("state") == "refused" and bool(j.get("reason")) and bool(j.get("next"))),
        ("scroll 非法方向", ["scroll", "--dir", "sideways", "--window", "tk"],
         lambda j: j.get("state") == "refused" and bool(j.get("reason")) and bool(j.get("next"))),
        ("未知动词 human_required", ["bogus_verb_xyz"],
         lambda j: j.get("human_required") is True),
    ]
    rows = []
    all_pass = True
    for name, argv, check in cases:
        rc, j = _run_a6(argv)
        ok = bool(check(j))
        all_pass = all_pass and ok
        rows.append({"case": name, "argv": argv, "rc": rc, "pass": ok,
                     "state": j.get("state"), "reason": j.get("reason"),
                     "next": j.get("next"), "human_required": j.get("human_required")})
        print("%-24s %s  reason=%r next=%r human_required=%r" % (
            name, "PASS" if ok else "FAIL", j.get("reason"), j.get("next"), j.get("human_required")))
    out = {"generated_by": "core(agent-2)", "date": "2026-11-28", "all_pass": all_pass,
           "note": "A6 回执缺口单测：三种 refused 回执带非空 reason+next；未知动词 human_required=true。",
           "rows": rows}
    os.makedirs(HANDOFF, exist_ok=True)
    dst = os.path.join(HANDOFF, "脊髓-回执缺口单测-20261128.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("单测%s：all_pass=%s，已写 %s" % ("通过" if all_pass else "失败", all_pass, dst))
    return dst


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("list", "all"):
        gen_downgrade_list()
    if mode in ("find", "all"):
        run_find_tests()
    if mode == "a6":
        run_a6_tests()
