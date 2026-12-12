# -*- coding: utf-8 -*-
"""量「名字层可寻址率」（2026-11-28）：同一批窗口，UIA 能叫出名字的节点 vs DOM 能寻址的元素。

用途：名字层覆盖率 31% 这个数字要能复核，也要能看出「网页到底该走哪条层」。
只读，不点不动键鼠。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(HERE, "脊髓统.py")
OUT = os.path.join(HERE, "_名字层覆盖_20261128.json")


def _run(args, timeout=90):
    p = subprocess.run([sys.executable] + args, cwd=HERE, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout)
    lines = [l for l in (p.stdout or "").splitlines() if l.strip().startswith("{")]
    try:
        return json.loads(lines[-1]) if lines else None
    except Exception:
        return None


def _uia(title):
    d = _run([SP, "elements", "--window", title, "--full"])
    if not d:
        return {"ok": False}
    return {"ok": bool(d.get("ok")), "nodes": d.get("nodes"), "named": d.get("named"),
            "ms": d.get("ms"), "windows": d.get("window"), "degraded": d.get("degraded")}


_DOM_STATS_JS = r"""
(function () {
  function norm(s) { return (s || '').replace(/\s+/g, ' ').trim(); }
  var all = document.querySelectorAll('*'), total = 0, named = 0, actionable = 0;
  for (var i = 0; i < all.length; i++) {
    var el = all[i], tag = el.tagName.toLowerCase();
    if (tag === 'html' || tag === 'body' || tag === 'script' || tag === 'style') continue;
    var r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    var st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || parseFloat(st.opacity) < 0.05) continue;
    var cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < 0 || cy < 0 || cx >= window.innerWidth || cy >= window.innerHeight) continue;
    total++;
    var nm = norm(el.getAttribute('aria-label')) || norm(el.getAttribute('title'))
          || norm(el.getAttribute('placeholder')) || norm(el.getAttribute('alt'))
          || norm(el.innerText);
    if (nm && nm.length <= 80) named++;
    if (tag === 'button' || tag === 'a' || tag === 'input' || tag === 'textarea'
        || tag === 'select' || ['button', 'link', 'tab', 'menuitem', 'checkbox'].indexOf(el.getAttribute('role')) >= 0) actionable++;
  }
  return {url: location.href, title: document.title, total: total, named: named,
          actionable: actionable, iw: window.innerWidth, ih: window.innerHeight,
          dpr: window.devicePixelRatio, sx: window.screenX, sy: window.screenY};
})()
"""


def _dom_stats(title):
    sys.path.insert(0, HERE)
    import 目标
    w, why = 目标.pick_window(title)
    if not w:
        return {"ok": False, "why": why}
    page, perr = 目标.web_page_for_window(w)
    if not page:
        return {"ok": False, "why": perr}
    try:
        c = 目标._cdp_mod().CDP(page["ws"], timeout=3.0)
        d = c.eval(_DOM_STATS_JS) or {}
    except Exception as e:
        return {"ok": False, "why": "CDP：%s" % e}
    finally:
        try:
            c.close()
        except Exception:
            pass
    d["ok"] = True
    return d


def _dom(title):
    sys.path.insert(0, HERE)
    import 目标
    w, why = 目标.pick_window(title)
    if not w:
        return {"ok": False, "why": why}
    r = 目标.web_find(w, "", fuzzy=True)
    if not r.get("ok"):
        return {"ok": False, "why": r.get("why"), "ms": r.get("ms")}
    els = r.get("elements") or []
    strong = sum(1 for e in els if e.get("strong"))
    actionable = sum(1 for e in els if e.get("tag") in ("button", "a", "input", "textarea", "select")
                     or e.get("role") in ("button", "link", "tab", "menuitem", "checkbox"))
    return {"ok": True, "dom_elements": len(els), "strong": strong, "actionable": actionable,
            "ms": r.get("ms"), "title": (r.get("page") or {}).get("title")}


def main():
    sys.path.insert(0, HERE)
    import 目标
    titles = []
    for t in ("记事本", "计算器", "脊髓项目测评", "网页点击测试页", "画布字"):
        w, _why = 目标.pick_window(t)
        if w:
            titles.append(w.get("title"))
    rows = []
    for t in titles:
        u = _uia(t)
        d = _dom_stats(t)
        row = {"window": t, "uia": u, "dom": d}
        if u.get("nodes"):
            row["uia_named_rate"] = round(100.0 * (u.get("named") or 0) / u["nodes"], 1)
        if d.get("ok") and d.get("total"):
            row["dom_named_rate"] = round(100.0 * d["named"] / d["total"], 1)
        rows.append(row)
    res = {"at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"), "rows": rows}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    for r in rows:
        u, d = r["uia"], r["dom"]
        print("%-28s UIA nodes=%-4s named=%-3s (%s%%)   DOM total=%-4s named=%-4s actionable=%-3s uia_ms=%s dom_ok=%s"
              % (r["window"][:26], u.get("nodes"), u.get("named"), r.get("uia_named_rate"),
                 d.get("total"), d.get("named"), d.get("actionable"), u.get("ms"), d.get("ok")))
    print(json.dumps({"wrote": OUT, "rows": len(rows)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
