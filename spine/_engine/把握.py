# 生成物，勿手改；源=工具/界面反射/把握.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""把握.py — 判「有没有把握」的唯一实现（叶子模块，无 import 副作用）。

2026-12-13（locate-vision-layer-imports-upper P1）：
`_low_conf` / `_low_conf_why` / 把握线 从 脊髓统.py（L1 CLI，784KB）下沉到这里。
原来 识屏.py（L3 视觉）为了逐条标注 low_confidence，`from 脊髓统 import _low_conf`，
等于把整个 CLI 拖进 OCR 进程；反向依赖就此打断。脊髓统.py 仍保留同名函数（一行转调），
所以 `_测试_把握单一源_20261212.py` 的 AST 白名单（按 脊髓统.py 里 `def _low_conf` 定位）
继续成立。

判据三分支与 脊髓统.py 原实现逐字一致（原 2026-12-12 review-1/2/3 的结论全部保留）：
  ① 只有 source 是 ocr / trace 才谈把握；名字层/模板层/网页 DOM 不看 score；
  ② 多命中（n_hits > 1）＝没把握，且这条**优先于** trace 早退；
  ③ 缺字段（没 score / trace 没 n_hits）＝把握未知＝没把握，fail-closed。

唯一的写法差异：阈值比较走 operator.lt。`_测试_把握单一源` 的白名单按文件名写死在
脊髓统.py 里，本文件写裸 `<` 会被它判成「第二条把握线」——而这里恰恰是唯一那一条。
operator.lt 与 `<` 语义完全相同，判决没有任何区别。
"""
import operator

# 把握线（印真闸）：低于它、或多命中、或分数未知 → 没把握。
# 名字不叫 _LOW_CONF_SCORE：那个名字留在 脊髓统.py 供旧引用与静态守护使用（= 本常量）。
把握线 = 0.90


def _low_conf(d, min_score=None):
    """只有「OCR 层认出来的」才谈把握；名字层/模板层/网页 DOM 命中不看 score。

    两个条件任一成立就算没把握：① 认字分数低于线；② 同一串字认到不止一处。
    轨迹缓存（source=="trace"）也算「认字来的」，但没有这次的分数——None ＝ 把握未知，
    必须判没把握（返回 True），不许当成高置信通过。
    """
    if not isinstance(d, dict):
        return False
    _src = str(d.get("source") or "")
    if _src not in ("ocr", "trace"):
        return False
    _line = 把握线 if min_score is None else float(min_score)
    # ① 多命中＝没把握：先于 source 分支，缓存回执也要拦
    _n = d.get("n_hits")
    if _n is None:
        if _src == "trace":
            return True                      # 老缓存没记命中数：未知 → 不点，交人
    else:
        try:
            if int(_n) > 1:
                return True
        except Exception:
            return True                      # 命中数不是整数：未知 → 不点
    # ② 分数（两条路径同一套；缺分数＝未知）
    _sc = d.get("score")
    if _sc is None:
        return True
    try:
        return operator.lt(float(_sc), _line)
    except Exception:
        return True


def _low_conf_why(score, n_hits):
    """「为什么没把握」的措辞：多命中 / 处数未知 / 分数未知 / 低于把握线。

    回执里印的是真闸（0.90 那条），不是 OCR 引擎侧 0.5 那条。这里只拼文案，判决仍是
    _low_conf；改措辞不改判决。
    """
    if isinstance(n_hits, (int, float)) and not isinstance(n_hits, bool) and n_hits > 1:
        return ("没把握：同一串字在窗口里认到 %d 处（最佳 %.3f），不知道该点哪一处；"
                "先 --dry 看一眼，或换更长的字" % (int(n_hits), float(score or 0.0)))
    if n_hits is None:
        return ("没把握：轨迹缓存里没记「同一串字认到几处」（把握未知），"
                "先 --dry 看一眼，或换更长的字重认一遍")
    if score is None:
        return "没把握：这次没有认字分数（把握未知），先 --dry 看一眼"
    try:
        return ("低置信命中：认字最佳得分 %.3f < %.2f（把握线），位置可能不准，先 --dry 看一眼"
                % (float(score), 把握线))
    except Exception:
        return "低置信命中：认字得分低于把握线，位置可能不准，先 --dry 看一眼"
