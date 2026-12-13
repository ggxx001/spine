# -*- coding: utf-8 -*-
"""发片闸.py —— 发布前门禁 + 发布后核对（对外动作的两道闸）
用法:
  python 发片闸.py --before                      # 读投稿页 DOM：上传完成/标题/分区/声明/封面
  python 发片闸.py --after --bvid BV1xx --title "标题片段"   # 调接口核对线上稿件
判据:
  --before: uploadDone ∧ 标题非空 ∧ 分区非空 ∧ 声明非空 ∧ 不需要人工设封面  → 才允许点发布
  --after : 接口能查到该 BV ∧ 标题包含给定片段 ∧ state 在允许集合内
退出码: 0=通过 1=不通过 2=环境错
"""
import sys, os, json, subprocess, urllib.request, urllib.parse
try:
    from 回执解析 import 解析 as _解析回执, 记录 as _解析记录
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执, 记录 as _解析记录

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def before():
    r = subprocess.run([PY, os.path.join(HERE, "bili_verify.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    blob = (r.stdout or "") + (r.stderr or "")
    info = None
    # bili_verify.py 输出的是多行缩进 JSON。
    # 2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析（唯一实现）。
    # 改前是「第一个 { 到最后一个 }」整段 loads —— 尾随一行总结/告警就把整段弄坏，
    # 于是回退成「投稿页没打开或 CDP 不通」环境错（rc=2），把「页面对着但解析坏了」误报成环境问题。
    _r = _解析回执(blob, expect="auto")
    if _r["ok"] and isinstance(_r["data"], dict):
        info = _r["data"]
    if info is None:
        return 2, {"ok": False, "err": "bili_verify.py 没给出 JSON（投稿页没打开或 CDP 不通）",
                   "kind": _r["kind"], "why": _r["why"], "tail": blob[-200:]}
    gate = info.get("gate") or []
    ok = bool(info.get("uploadDone")) and not gate
    return (0 if ok else 1), {"ok": ok, "verify": info, "gate": gate, "raw_tail": blob[-160:]}


def after(bvid, title_kw):
    url = "https://api.bilibili.com/x/web-interface/view?bvid=" + urllib.parse.quote(bvid)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return 2, {"ok": False, "err": "接口失败：" + str(e)[:100]}
    if body.get("code") != 0:
        return 1, {"ok": False, "err": "接口返回 code=%s %s" % (body.get("code"), body.get("message"))}
    d = body.get("data") or {}
    real_title = d.get("title") or ""
    st = d.get("state")
    # state: 0=开放浏览 1=审核中 2=被退回 ... 允许 0/1
    title_ok = (not title_kw) or (title_kw in real_title)
    state_ok = st in (0, 1)
    ok = title_ok and state_ok
    return (0 if ok else 1), {"ok": ok, "bvid": bvid, "title": real_title, "state": st,
                              "title_ok": title_ok, "state_ok": state_ok,
                              "expect_title_kw": title_kw, "views": (d.get("stat") or {}).get("view")}


def main():
    a = sys.argv[1:]
    if "--before" in a:
        rc, out = before()
    elif "--after" in a:
        bvid = a[a.index("--bvid") + 1] if "--bvid" in a else ""
        title_kw = a[a.index("--title") + 1] if "--title" in a else ""
        if not bvid:
            print(json.dumps({"ok": False, "err": "缺 --bvid"}, ensure_ascii=False)); return 2
        rc, out = after(bvid, title_kw)
    else:
        print(json.dumps({"ok": False, "err": "usage: --before | --after --bvid BV --title 片段"}, ensure_ascii=False)); return 2
    print(json.dumps(out, ensure_ascii=False))
    return rc


if __name__ == "__main__":
    sys.exit(main())
