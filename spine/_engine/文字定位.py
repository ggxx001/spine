# 生成物，勿手改；源=工具/界面反射/文字定位.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""文字定位：把「按看得见的字找落点」从 脊髓统 里分出来（只读，不点不写）。

2026-12-14（core-monolith-scope-creep 十五层）从 脊髓统.py 整段搬来四个：
`ocr_resolve`（100 行，主逻辑）/ `low_conf` / `low_conf_why` / `receipt_api_version`。
搬之前先量过：三个小函数对脊髓统**零依赖**；`ocr_resolve` 里的 `识屏`/`目标`/`轨迹`
也早就是可注入依赖（`find_text`/`pick_window`/`trace_recall`），不传才回落真实现。

所以这个模块能脱离 脊髓统 单独 import、单独单测。脊髓统 里留同名转发，调用点未动。
"""
import 把握  # low_conf 的唯一实现（叶子，2026-12-13 立的）



def ocr_resolve(want, window_title="", exact=False, *,
                 pick_window=None, trace_recall=None, find_text=None):
    """最后一路：对窗口区域做本地 OCR，按「看得见的字」找落点（自绘区/canvas/图片字）。
    只读，不点不写。返回 (回执 dict 或 None, 失败 dict 或 None)。
    失败 dict 一定带 reason：ocr_unavailable / window_not_found / ocr_error / no_text_match。
    2026-11-28 加：同花顺 K 线/盘口这类自绘区，UIA 和 CDP 都拿不到字，只能看屏幕。
    2026-12-12（节点 f91ef855）：--by ocr 显式要文字时低分不丢（keep_low），带 low_confidence；
    引擎被强制关掉时回 ocr_unavailable，不许兜底成 UIA/网页成功。

    2026-12-14（core-monolith-scope-creep 十二层）：三个跨界依赖改成**可注入**——
    `pick_window` / `trace_recall` / `find_text`，不传就用原来的 目标.pick_window、
    轨迹.recall、识屏.find_text。注入之后这个函数能脱离真实窗口与 OCR 引擎单测，
    也为将来整块搬出脊髓统铺路（搬走时不用把三个模块跟着搬）。

    2026-12-14（十五层，搬之前的账）：整段搬走还差**三个本模块名字**——`_low_conf`、
    `_low_conf_why`、`_receipt_api_version`（都是 脊髓统 里的模块级函数，不是在函数体内的局部）。
    这三个要么一起搬、要么也做成可注入；加上 100 行的体量和「识屏 是本模块自己 import 的」，
    所以这一轮没有动它，先把账写在这里。"""
    try:
        import 识屏 as _OCR
        import 目标 as _T
    except Exception as e:
        return None, {"reason": "ocr_unavailable", "why": "OCR 模块不可用：%s" % e}
    # 2026-12-12：引擎被强制关掉时，连轨迹缓存也不许给绿——缓存不是「这次识别成功」，
    # 否则 SPINE_OCR_ENGINE=none 还能拿到 ok:true，就是假绿。
    try:
        _off = getattr(_OCR, "_disabled", None)
        if callable(_off) and _off():
            return None, {"reason": "ocr_unavailable",
                          "why": "OCR 引擎被禁用（SPINE_OCR_ENGINE=none / SPINE_OCR_DISABLE=1），"
                                 "这次不认字、也不拿轨迹缓存冒充识别结果",
                          "ocr": {"ok": False, "state": "unavailable", "reason": "ocr_unavailable",
                                  "engine": "none"}}
    except Exception:
        pass
    w, why = (pick_window or _T.pick_window)(window_title or "")
    if not w:
        return None, {"reason": "window_not_found", "why": "找不到窗口：%s" % why}
    # 2026-11-28.13 轨迹缓存：认过的字先验指纹，验过了直接给坐标（OCR 一次 2-4 秒，能省就省）
    try:
        import 轨迹 as _trace
        _hit = (trace_recall or _trace.recall)(w, want)
        if _hit:
            # 2026-12-12（review-1 C1）：缓存回执把当初的 score 带出来——缓存命中没有重新
            # 识别，把握只能等于当初记下的那份信息。
            # 2026-12-12（review-3 C1）：这里**不再自己比数字**。以前这段是
            # `float(_hs) < _LOW_CONF_SCORE` 加一句「缺 n_hits 不清零」，与 low_conf(0.90)
            # 在 (0.70, 1 命中) 与 (0.97, 缺 n_hits) 两种组合上结论相反：同一份回执，
            # 「点不点」有两套答案。判把握只认 _low_conf 一处，缺字段由它按「未知＝没把握」判。
            _hs = _hit.get("score")
            _hn = _hit.get("n_hits")
            _hl = low_conf({"source": "trace", "score": _hs, "n_hits": _hn})
            _rtr = {"contract": receipt_api_version(), "window": w.get("title"), "want": want,
                    "layer": "trace", "source": "trace", "state": "ok",
                    "ok": True, "at": _hit["at"], "box": _hit["box"], "score": _hs,
                    "n_hits": _hn, "low_confidence": _hl,
                    "hits": _hit["hits"], "anchor": _hit["anchor"], "ms": 0,
                    "note": "坐标来自轨迹缓存（窗口画面指纹验证过），不是这次重新识别的"}
            if _hl:
                # review-3 M2：缓存命中也要说清「为什么没把握」，不能只丢一个 true 出去
                _rtr["why"] = low_conf_why(_hs, _hn)
            return _rtr, None
    except Exception:
        pass
    hits, meta = (find_text or _OCR.find_text)(
        w["rect"], want, exact=exact, hwnd=w.get("hwnd"), keep_low=True)
    if hits is None:
        _md = meta if isinstance(meta, dict) else {}
        _rsn = _md.get("reason")
        if _rsn not in ("ocr_unavailable", "ocr_error"):
            _rsn = "ocr_error"
        return None, {"reason": _rsn,
                      "why": "OCR 识别失败：%s" % (meta,), "ocr": meta}
    base = {"contract": receipt_api_version(), "window": w.get("title"), "want": want,
            "ocr": meta, "layer": "ocr", "source": "ocr", "state": "ok"}
    if not hits:
        return None, {"reason": "no_text_match",
                      "why": "OCR 在这块区域没找到「%s」（识别到 %d 行）"
                             % (want, (meta or {}).get("n", 0)), "ocr": meta}
    h = hits[0]
    # review-2 C1：判把握只走一处语义（本模块 _low_conf）——多命中 / 无分数 / 低分都在那里判。
    # 直读回执与缓存回执因此对同一份信息给同一结论（_测试_把握线_20261128 逐对锁住）。
    _low_h = low_conf({"source": "ocr", "score": h.get("score"), "n_hits": len(hits)})
    h["low_confidence"] = _low_h
    if not _low_h:
        # 2026-12-12（review-1 C1）：低置信命中不写轨迹缓存，否则第二次会按缓存坐标
        # 无声点下去。宁可下次重认一遍。
        try:
            import 轨迹 as _trace2
            _trace2.remember(w, want, h["center"], h["box"], source="ocr",
                             score=h.get("score"), n_hits=len(hits))
        except Exception:
            pass
    base.update({"ok": True, "at": h["center"], "box": h["box"], "text": h["text"],
                 "score": h["score"], "n_hits": len(hits),
                 "low_confidence": bool(h.get("low_confidence")),
                 "note": "坐标来自屏幕 OCR，不是控件身份；不确定就先 --dry 看一眼"})
    if _low_h:
        # review-3 M1：措辞与数字统一走 _low_conf_why（印真闸 0.90），不在这里另拼一份
        base["why"] = low_conf_why(h.get("score"), len(hits))
    if len(hits) > 1:
        base["candidates"] = [{"text": x["text"], "at": x["center"], "score": x["score"],
                               "low_confidence": bool(x.get("low_confidence"))}
                              for x in hits[:8]]
    return base, None


def low_conf(d, min_score=None):
    """判把握的唯一实现：2026-12-13（locate-vision-layer-imports-upper P1）已下沉到 把握.py。

    保留本函数名，是为了本文件里的老调用点（3400/3470 一带）和静态守护
    `_测试_把握单一源_20261212.py`（它按本文件里的 `def _low_conf` 找白名单行段）继续成立；
    判据、阈值、fail-closed 语义全部在 把握.py，这里只是一行转调。
    """
    return 把握._low_conf(d, min_score=min_score)


def low_conf_why(score, n_hits):
    """「为什么没把握」的措辞：多命中 / 处数未知 / 分数未知 / 低于把握线。

    2026-12-13（locate-vision-layer-imports-upper P1）：文案实现下沉到 把握._low_conf_why，
    这里保留名字与签名（本文件 3456/3494 等调用点不变），只做转调。
    """
    return 把握._low_conf_why(score, n_hits)


def receipt_api_version():
    try:
        import 回执 as _R
        return str(_R.api_version() or RECEIPT_CONTRACT)
    except Exception:
        return RECEIPT_CONTRACT
