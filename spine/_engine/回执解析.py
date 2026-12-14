# 生成物，勿手改；源=工具/界面反射/回执解析.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""回执解析.py —— 「从混合文本里抓出 JSON 回执」的唯一实现。

债：core-json-scrape-clones（2026-12-13）
以前这段逻辑在 12+ 处各写一份，差别集中在四件事上：
  · 找第一个 `{` 还是最后一个 `{`；
  · 只认「整行是一个 JSON」还是认多行 pretty-print；
  · 尾部跟着 `=== 结论：FAIL ===` 这类总结行时算不算失败；
  · 抓不到时返回异常 / {} / None / 原文。
结果同一份坏回执在不同动词里，一处报错、一处静默当成「没有数据」。

本模块只做一件事：**文本 → 一个 JSON 值，或一个说清原因的失败**。
不做业务判断（不知道什么叫 ok、什么算闸拒绝），不读盘，不起进程。

用法：
    from 回执解析 import 解析
    r = 解析(blob)
    if not r["ok"]:
        return 2, json.dumps({"ok": False, "reason": "no_receipt",
                              "why": r["why"], "kind": r["kind"]}, ensure_ascii=False)
    d = r["data"]

约定（硬）：
  · `data` 在 `ok=False` 时**一定是 None**，绝不用 {} 冒充「解析成功但没内容」。
  · 不抛异常。任何输入都返回四键字典。
  · 容错保留两条：前置日志行（`[INFO] ...`/进度条）、尾随垃圾（多余换行、总结行）。
  · 真坏仍报坏：截断的半个 JSON → kind="bad_json"，不许被容错「修好」成半个 dict。
"""

import json
import re

__all__ = ["解析", "候选", "解码", "版本"]

版本 = "2026-12-13.1"

# 默认上限：超过就不解析。1MB+ 的真实回执要能过（债里点名了 >1MB），
# 但 200MB 的日志粘进来时不能把调用方卡死。
默认最大字节 = 4 * 1024 * 1024

_空白 = " \t\r\n"
_BOM = "\ufeff"


# ─────────────────────────── 解码 ───────────────────────────

def 解码(raw, encoding=None):
    """bytes → (str, info)。info: {"encoding": 用了哪个, "replaced": bool, "why": str}

    非 bytes 原样返回（str/None）。
    顺序：显式 encoding → utf-8 → utf-8-sig → gbk → gb18030 → utf-8(replace)。
    最后一步会产生 U+FFFD；发生时不吞，记 replaced=True 让调用方自己判。
    `why` 只在「显式指定的 encoding 也解不开」时非空（此时返回值仍是 replace 后的文本）。
    """
    info = {"encoding": None, "replaced": False, "why": ""}
    if raw is None:
        return "", info
    if isinstance(raw, str):
        info["encoding"] = "str"
        if _BOM in raw:
            raw = raw.replace(_BOM, "")
        # str 里已经有 U+FFFD = 上游解码时就丢了字节（子进程 text=True 拿到 gbk 字节的情况）。
        # 这里不猜着复原（信息已经没了），但必须标记出来——否则调用方会把
        # 「结构能解析、值全是乱码」的回执当成好回执。
        info["replaced"] = "\ufffd" in raw
        return raw, info
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        # 奇怪的类型：不猜，交给 str()
        info["encoding"] = "str()"
        return str(raw), info
    b = bytes(raw)
    cands = []
    if encoding:
        cands.append(encoding)
    cands += ["utf-8", "utf-8-sig", "gbk", "gb18030"]
    seen = set()
    for cand in cands:
        key = cand.lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        try:
            t = b.decode(cand)
        except (UnicodeDecodeError, LookupError):
            continue
        info["encoding"] = cand
        if _BOM in t:
            t = t.replace(_BOM, "")
        return t, info
    t = b.decode("utf-8", errors="replace")
    if _BOM in t:
        t = t.replace(_BOM, "")
    info["encoding"] = "utf-8/replace"
    info["replaced"] = "\ufffd" in t
    if encoding:
        info["why"] = "按 %s 解不开，已退回 utf-8(replace)：%d 字节" % (encoding, len(b))
    return t, info


# ─────────────────────────── 扫描 ───────────────────────────

def _顶层候选(text, 最多扫描=200000, 含嵌套=False):
    """扫出全部「完整可解析」的 JSON 值，只留**顶层**（被外层包住的嵌套候选丢掉）。

    返回 [(value, start, end, 列首)]，按 start 升序。
    列首 = 该 `{`/`[` 是否在一行开头（前面只有空白）——用于区分「文档根」与「缩进里的 case」。

    `含嵌套=True` 时不剔嵌套，把每个能解析的 `{` 都算一条——给需要「根坏了退到 case」
    的调用方（回归.py）。默认 False。

    为什么这么写：多行 pretty-print 的回执，从根 `{` 处 raw_decode 能一口气吃到结尾；
    而根里面每个 case 也是 `{`，单独 raw_decode 也能成功——所以必须按 span 包含关系
    把嵌套的剔掉，否则「最后一条 case」会顶掉整份回执（回归.py 2026-12-08 踩过）。
    """
    dec = json.JSONDecoder()
    n = len(text)
    raw = []
    试过 = 0
    i = 0
    while i < n:
        ch = text[i]
        if ch not in "{[":
            i += 1
            continue
        试过 += 1
        if 试过 > 最多扫描:
            break
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        # 列首：本行前面只有空白
        ls = text.rfind("\n", 0, i) + 1
        列首 = text[ls:i].strip() == ""
        raw.append((obj, i, end, 列首))
        i = end if end > i else i + 1
    if not raw:
        return []
    if 含嵌套:
        return raw
    # 剔除被别的候选包住的嵌套项：start 落在某个更早候选的 [start,end) 内
    顶层 = []
    for obj, s, e, col in raw:
        if 顶层 and s < 顶层[-1][2]:
            continue
        顶层.append((obj, s, e, col))
    return 顶层


def 记录(text, *, encoding=None, max_bytes=None, 含嵌套=False):
    """扫描结果全量：[(value, start, end, 列首)]，给需要自己按业务键挑的调用方。

    与 解析() 共用同一段扫描代码；差别只在「不替调用方选哪一块」。
    返回 (列表, 诊断)；解析失败时列表为空，诊断里带 kind/why。
    """
    diag = _预处理(text, encoding=encoding, max_bytes=max_bytes)
    if diag["ok"] is False:
        return [], diag
    s = diag.pop("_text")
    tops = _顶层候选(s, 含嵌套=含嵌套)
    diag["candidates"] = len(tops)
    diag["ok"] = bool(tops)
    diag["data"] = None
    if not tops:
        diag["kind"] = "bad_json" if ("{" in s or "[" in s) else "no_json"
        diag["why"] = _没抓住的说明(s)
    return tops, diag


def 候选(text, *, encoding=None, max_bytes=None):
    """只要值、不要位置：给「拿一个就用」的调用方。返回 (列表, 诊断)。"""
    tops, diag = 记录(text, encoding=encoding, max_bytes=max_bytes)
    return [t[0] for t in tops], diag


# ─────────────────────────── 主入口 ───────────────────────────

def _预处理(text, *, encoding=None, max_bytes=None):
    """解码 + 上限 + 空判。返回 dict：ok 为 True 时带 `_text`（内部用，调用方 pop 掉）。"""
    out = {"ok": False, "data": None, "why": "", "kind": "no_json",
           "encoding": None, "replaced": False, "bytes": 0}
    if max_bytes is None:
        max_bytes = 默认最大字节
    if isinstance(text, (bytes, bytearray, memoryview)):
        nbytes = len(bytes(text))
    else:
        nbytes = len(str(text or "").encode("utf-8", "replace"))
    out["bytes"] = nbytes
    if max_bytes and nbytes > max_bytes:
        out["kind"] = "too_big"
        out["why"] = "回执 %d 字节，超过上限 %d 字节；未解析（避免卡死）" % (nbytes, max_bytes)
        return out
    s, info = 解码(text, encoding=encoding)
    out["encoding"] = info["encoding"]
    out["replaced"] = info["replaced"]
    if info["why"]:
        out["why"] = info["why"]
    if not s or not s.strip(_空白):
        out["kind"] = "empty"
        out["why"] = out["why"] or "输出为空（子进程/接口没有任何内容）"
        return out
    out["_text"] = s
    out["ok"] = True
    return out


def _没抓住的说明(s):
    """给「有 { 但解析不出来」一句能读的原因，带尾部原文。"""
    尾巴 = [x.strip() for x in s.splitlines() if x.strip()]
    尾 = (尾巴[-1][-160:] if 尾巴 else "")
    n = s.count("{") + s.count("[")
    if not n:
        return "输出里没有任何 JSON 开头（{ 或 [）；最后一行：%s" % (尾 or "(无)")
    return ("找到 %d 处 {/[，但没有一处是完整的 JSON（最可能是被截断或粘了半个）；最后一行：%s"
            % (n, 尾 or "(无)"))


def 解析(text, *, expect="auto", encoding=None, max_bytes=None):
    """从混合文本里抓一个 JSON 回执。

    text    : str 或 bytes（bytes 会自动解码；BOM 会剥掉）
    expect  : 选哪一块
              "auto"  —— 有「行首（列 0）开始的顶层对象」就用最后一个这样的，否则用最后一个顶层值。
                          默认值。对「前面日志 + 正文 JSON + 后面总结行」和「多行缩进 JSON」都成立。
              "root"  —— 只认列 0 的顶层对象（文档根），没有就退回 auto。
              "last"  —— 最后一个顶层值（JSONL 流里取末条）。
              "first" —— 第一个顶层值（抓第一份完整对象）。
    encoding: 指定输入编码（如 "gbk"）。None = 自动（utf-8 → utf-8-sig → gbk → gb18030）。
    max_bytes: 超过就不解析，kind="too_big"。None = 4 MiB。

    返回 {"ok","data","why","kind","encoding","replaced","bytes","span"}
      kind: "ok" | "empty" | "no_json" | "bad_json" | "too_big" | "encoding"
      ok=False 时 data 一定是 None。
    """
    out = {"ok": False, "data": None, "why": "", "kind": "no_json",
           "encoding": None, "replaced": False, "bytes": 0, "span": None}
    try:
        pre = _预处理(text, encoding=encoding, max_bytes=max_bytes)
        out.update({k: v for k, v in pre.items() if k != "_text"})
        if not pre["ok"]:
            # 显式编码解不开：kind 归到 encoding（比 no_json 更能说明是谁的错）
            if encoding and pre.get("replaced"):
                out["kind"] = "encoding"
            if out["data"] is not None:      # 不变式兜底
                out["data"] = None
            return out
        s = pre["_text"]
        tops = _顶层候选(s)
        if not tops:
            has_open = ("{" in s) or ("[" in s)
            out["ok"] = False                      # 预处理过了不代表解析成功
            out["kind"] = "bad_json" if has_open else "no_json"
            out["why"] = out["why"] or _没抓住的说明(s)
            out["data"] = None
            return out

        if expect == "first":
            pick = tops[0]
        elif expect == "last":
            pick = tops[-1]
        elif expect == "root":
            根 = [t for t in tops if t[3]]
            pick = 根[-1] if 根 else tops[-1]
        else:  # auto
            根 = [t for t in tops if t[3]]
            pick = 根[-1] if 根 else tops[-1]

        out["ok"] = True
        out["kind"] = "ok"
        out["data"] = pick[0]
        out["span"] = [pick[1], pick[2]]
        out["why"] = ""
        return out
    except Exception as e:      # 不抛：解析器自己坏了也要给出可读原因
        out.update({"ok": False, "data": None, "kind": "bad_json",
                    "why": "回执解析自身异常：%s: %s" % (type(e).__name__, str(e)[:200])})
        return out


# ─────────────────────────── 自测 ───────────────────────────

if __name__ == "__main__":
    import sys

    样 = [
        ('纯 JSON', '{"ok": true, "n": 1}'),
        ('前置日志行', '[INFO] 启动\n[DEBUG] 端口 8811\n{"ok": true, "n": 2}'),
        ('尾随总结行', '{"ok": true, "n": 3}\n=== 结论：FAIL ==='),
        ('多行缩进', '日志\n{\n  "ok": true,\n  "steps": [1, 2]\n}\nEND'),
        ('BOM', b'\xef\xbb\xbf{"ok": true, "n": 5}'),
        ('GBK', '{"ok": true, "名字": "窗口"}'.encode("gbk")),
        ('截断', '{"ok": true, "steps": [1, 2'),
    ]
    bad = 0
    for name, t in 样:
        r = 解析(t)
        print("%-10s ok=%-5s kind=%-9s %s" % (name, r["ok"], r["kind"], r["why"][:60]))
        if name == "截断" and (r["ok"] or r["kind"] != "bad_json" or r["data"] is not None):
            bad += 1
    print("自测：%s" % ("失败 %d 条" % bad if bad else "全过"))
    sys.exit(1 if bad else 0)


def reason_from_receipt(d):
    """失败回执的 reason 兜底（2026-12-12，节点 1a12a1ca）。

    只在这一种情况下被调用：回执 ok=false 且自己没写 reason。以前一律写 "failed"，
    于是「窗口根本不在」「弧不存在」「页面路由没记录」「任务句柄过期」这些**目标不在现场**
    的失败全被读成「执行失败」，判据与实际现场对不上（示例自证 14 条红就是这么来的）。
    判据只读回执里已有的文本，一个字都不改写；命中不了仍落 "failed"。
    """
    _txt = " ".join(str(d.get(_k) or "") for _k in
                    ("why", "error", "raw", "state_why", "detail", "hint", "msg"))
    # 先分「坐标不对」和「目标不在」：坐标不对是调用方给错了点（bad_coords），
    # 目标不在是名字找不到（target_missing）——两者读起来都是「没点到」，但改法完全不同。
    for _h in ("坐标不在窗口", "算不出窗口", "不知道滚在哪"):
        if _h in _txt:
            return "bad_coords"
    # 界面子系统自己抛了（UIA/COM 事件订户失效之类）：不是调用方给错参数，也不是名字找不到，
    # 是「那边这次没应答」——按 no_response 落，重试通常就好（judge 侧 no_response 也在目标类里）。
    for _h in ("COMError", "事件无法调用任何订户", "UIA provider", "uiautomation"):
        if _h in _txt:
            return "no_response"
    for _h in ("解析失败", "找不到窗口", "没找到窗口", "没有这条弧", "没有这个任务",
               "没记录这个页面的路由", "句柄无效或窗口已关闭", "没有同名",
               "没有匹配", "不存在"):
        if _h in _txt:
            return "target_missing"
    return "failed"


HINTS = {
    "empty_text": "补 --text <内容>（不能为空）",
    "empty_keys": "补 --keys <键名>（如 {F5} 或 ^s）",
    "focus_not_editable": "先 --name <输入框> 定位到可编辑控件再打字",
    "window_minimized": "先恢复窗口（任务栏图标或 Alt+Tab）再重试",
    "window_not_found": "用 --window <更精确标题>，或先 status/see 看当前有哪些窗口",
    "not_on_window": "把目标窗口切前台，或补 --window 指定",
    "use_cdp": "网页壳改走 CDP 名字层：find --by web，别走像素",
    "no_display": "目标窗口可能最小化/已关，先恢复再试",
    "bad_point": "补有效 --x --y 或 --name，坐标需落在窗口内",
    "bad_dir": "--dir 只支持 up/down/left/right",
    "text_unreadable": "目标字回读不到，换更清晰的窗口或先切前台",
    "timeout": "目标没在预算内就位，加大 --budget-ms 或换窗口",
    "rel_window_missing": "补 --window <目标窗口标题>，相对定位要有基准窗口",
    "rel_window_dead": "基准窗口已关，重新打开后再定位",
    "foreground_not_target": "先 --window <目标窗口> 切前台再发动作",
    "idle_ge_4s": "刚有键鼠操作，等她停手满 4 秒再发",
}


# 2026-12-11（节点 208059c3）：next 是失败回执的契约字段，缺它等于回执说假话。
# 认不出该建议什么时也必须给一句能动手的话——空串不许再出现在失败回执里。
FALLBACK = ("先看回执的 why/error 字段，按提示补参数；仍不行跑 "
                  "selfcheck --window <标题> 取一次诊断")


def next_for(d):
    """失败回执补 next：按 reason/code/why/error/hint 给一句「下一步能做什么」；认不出给兜底句。"""
    reason = str(d.get("reason") or "")
    code = str(d.get("code") or "")
    why = str(d.get("why") or "")
    error = str(d.get("error") or "")
    hint = str(d.get("hint") or "")
    blob = " ".join(x for x in (reason, code, why, error, hint) if x)
    if d.get("stopped") or d.get("blocked"):
        return "STOP 急停已触发，先确认原因并清 STOP 标记再重试"
    if d.get("guard_step"):
        return "守卫拦下，先看 guard_step 是哪一步、补齐参数/前置再重试"
    if code == "owner_busy":
        return "目标窗口正被别人操作，等她停手 4 秒再试"
    if reason in HINTS:
        return HINTS[reason]
    if reason.startswith("handle_"):
        return "句柄失效，用 find 重新定位，别复用旧 H1 句柄"
    if "window_not_found" in code or "rel_window" in code:
        return "用 --window <更精确标题>，或先 status/see 看当前窗口"
    for k, hint2 in (("解析失败", "名字没解析出来，换更精确 --name 或加 --by uia"),
                     ("窗口没定位", "用 --window <更精确标题> 定位窗口"),
                     ("找不到窗口", "先 status/see 看当前窗口，再给精确标题"),
                     ("请写更精确的名字", "换更精确 --name，或 --by uia 走 UIA 名字层"),
                     ("缺坐标或坐标非法", "补 --x --y 或 --name 定位"),
                     ("坐标越界", "给落在屏幕内的 --x --y，或 --name 按名字定位"),
                     ("方向非法", "--dir 只支持 up/down/left/right")):
        if k in blob:
            return hint2
    if hint:
        return hint
    return FALLBACK
