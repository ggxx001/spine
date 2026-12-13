"""文字规范化与相似度：**唯一**实现（零依赖叶子，只 re + difflib + stdlib）。

2026-12-14（locate-ocr-engine-singletons）：同一句「找这段文字」在三个入口各有各的归一与打分——
`识屏` 只去空白靠包含、`视觉定位._sim` 用 difflib 加包含比例（门槛 0.5）、`解析器v0._name_sim`
包含直接给 0.9 否则 SequenceMatcher。回执里的 score 因此没有跨层意义。这里只收「怎么归一、怎么打分」
这两件纯计算，门槛仍由调用方给（它们各自服务不同档位，不在这里统一）。
"""
import difflib
import re

# 归一：去空白、lower、去尾部省略号、把前后装饰符与常见分隔符压掉。
# 宁可放宽（去标点）也不收紧——放宽只会让原本命中的继续命中，收紧会静默丢命中。
_DECOR = "　 \t\r\n/\\|·•-—_—―、,，。.:：;；!！?？'\"“”‘’()（）[]【】<>《》"
_TAIL = "…."


def norm(a):
    """字符串归一：trim + lower + 去尾部省略号 + 去掉 _DECOR 里的装饰/分隔符。"""
    s = (a or "").strip().lower()
    s = s.rstrip(_TAIL)
    if s:
        s = re.sub("[" + re.escape(_DECOR) + "]", "", s)
    return s


def norm_with_index(t):
    """去空白并给「规范串下标 → 原串下标」映射（供 识屏 用词框定位，别在别处重写）。

    返回 (规范串, 映射表)。只去空白，不 lower、不去标点——下标必须对得回原串。
    """
    out = []
    idx = []
    for i, ch in enumerate(t or ""):
        if ch.strip():
            out.append(ch)
            idx.append(i)
    return ("".join(out), idx)


def score(a, b):
    """0..1：归一后相等 1.0；互相包含 0.9；否则 SequenceMatcher 比例。空任一侧 0.0。"""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.9
    return difflib.SequenceMatcher(None, na, nb).ratio()


def hit(a, b, min_sim=0.5):
    """b 是否算在 a 里命中（a=一行文字，b=要找的那句）。空 b 不算命中。"""
    if not norm(b):
        return False
    return score(a, b) >= min_sim
