# 发布门禁.py —— 只判断「能不能发」，永不点发布
# 用法: python 发布门禁.py [bili|douyin]
import sys, os, json, subprocess
try:
    from 回执解析 import 解析 as _解析回执, 记录 as _解析记录
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析回执, 记录 as _解析记录
HERE = os.path.dirname(os.path.abspath(__file__))
PY = r"C:\Users\28579\AppData\Local\Programs\Python\Python311\python.exe"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

def extract_json(blob):
    """从混合输出里抠出第一个完整 JSON 对象（容忍多行 pretty-print + 后面跟别的话）。

    2026-12-13（债 core-json-scrape-clones）：抓取收到 回执解析.解析（唯一实现）。
    本处要的是**第一个**对象（页面状态在前），所以 expect="first"。
    抓不到返回 None —— 调用方按「读不到页面状态」拒，不拿 {} 冒充成功。
    """
    r = _解析回执(blob, expect="first")
    return r["data"] if r["ok"] else None

def run_js(script, *args):
    out = subprocess.run([PY, os.path.join(HERE, script)] + list(args), capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=ENV, creationflags=0x08000000, timeout=180)
    return (out.stdout or "") + (out.stderr or "")

def bili():
    blob = run_js("bili_verify.py")
    info = extract_json(blob)
    if not info:
        return {"platform": "bili", "ok": False, "why": "读不到页面状态（先打开 B站投稿页）", "raw": blob[-200:]}
    gate = info.get("gate") or []
    return {"platform": "bili", "ok": bool(info.get("publishAllowed")), "missing": gate, "info": info}

def douyin():
    blob = run_js("douyin_verify.py")
    info = extract_json(blob)
    if not info:
        return {"platform": "douyin", "ok": False, "why": "读不到页面状态（先打开抖音发布页）", "raw": blob[-200:]}
    missing = []
    if not info.get("uploadDone"): missing.append("上传没完成")
    inputs = info.get("inputs") or []
    title = next((i.get("val") for i in inputs if "标题" in (i.get("ph") or "")), None)
    if not title: missing.append("标题空")
    if info.get("coverMissing") or ("横" in str(info) and "缺失" in str(info)): missing.append("封面缺（横/竖）")
    return {"platform": "douyin", "ok": not missing, "missing": missing, "info": info}

def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    out = []
    if which in ("bili", "all"): out.append(bili())
    if which in ("douyin", "all"): out.append(douyin())
    for r in out:
        print(json.dumps(r, ensure_ascii=False)[:600])
    ok = all(r.get("ok") for r in out) if out else False
    print("门禁结论：" + ("可以发（仍要人点发布）" if ok else "不能发——缺项见上"))
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())