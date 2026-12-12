# -*- coding: utf-8 -*-
"""动词来源.py —— 动词清单的唯一读取器（2026-12-11，issue-repair C1/C3/C4）。

单一来源 = 脊髓统.py 模块级 _VERB_TABLE（57 行，每行带 motor/owner/gate/quick/stop/rule/dispatch）。
本模块**不 import 脊髓统**，只 ast 解析源码、取那一个字面量字典：
  - import 脊髓统会拉起 uiautomation/comtypes（冷启近 1s），指标端点与 MCP 服务不能被它拖住；
  - 脊髓统 → 能力表 → 本模块 这条链上 import 脊髓统 会成环；
  - 语义仍与 脊髓统._verbs_where(**kw) 完全相同（s.get(k) == val 全字段匹配），顺序取源码顺序。

为什么**不**拿 交接/脊髓-回执schema-v1.json 当来源：schema 是回执契约，它的 verbs 是动词表的下游产物。
把下游当上游 = 让契约反向约束实现，历史事故就是 mem：schema/能力表/spine_mcp 三处都写了 mem，
脊髓统 从来没实现过它（grep 零命中），于是「缺的那个动词」永远修不好。
为什么**不**导出一份随包 JSON 当来源：那仍是第二份物化清单，谁忘了重生成就又漂一次；ast 读源零物化。

方向只能单向：脊髓统._VERB_TABLE → 本模块 → 指标.py / 能力表.py / 契约测试.py / spine_mcp.py / schema。

用法：
    import 动词来源 as VS
    VS.verbs_quick()               # ['status', 'see', ...] 44 个（quick=True，源码顺序）
    VS.verbs_where(gate="click")   # 与 脊髓统._verbs_where 同语义
    VS.table()                     # {verb: {motor:…, owner:…, gate:…, quick:…, …}}
    VS.shape_selftest()            # (ok, detail)：证明取清单不依赖 _VERBS_QUICK 的列表字面量形态
    VS.verbs_quick(spine_py_path)  # 显式指定源文件（spine_mcp 用 SPINE_CLI，契约测试用 SPINE_SRC）

失败一律抛异常，**不返回空清单**：空清单会让上游静默变成「谁都不认识」，比报错更难查。
"""
import ast
import os
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SPINE = os.path.join(HERE, "脊髓统.py")

_TABLE_NAME = "_VERB_TABLE"
_QUICK_NAME = "_VERBS_QUICK"
_cache = {}          # {abspath: (mtime, table)}


def spine_path(path=None):
    """默认源文件：本模块同目录的 脊髓统.py（调用方可显式传 SPINE_SRC / SPINE_CLI）。"""
    return os.path.abspath(path or SPINE)


def _read_source(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError as e:
        raise IOError("读不到动词表源文件 %s：%r" % (path, e))


def _iter_body_assigns(tree, name):
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for t in targets:
            if isinstance(t, ast.Name) and t.id == name:
                yield node, value


def _table_literal_fast(src):
    """快路：顶格扫出 _VERB_TABLE = { … } 这一段，只 literal_eval 它（约 1ms）。

    整份 ast.parse 一个 11703 行 / 526KB 的文件要 ~165ms；指标.py 会在 8811 启动时被导入，
    这笔钱没必要每进程花一次。快路失败就退回归 ast.parse 慢路（下面 table() 里 try/except），
    两条路读的是同一段源码文本，慢路是安全网而不是第二个来源。
    """
    lines = src.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if not line.startswith(_TABLE_NAME):
            continue
        if "=" not in line:
            continue
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if s.strip() and not s[:1].isspace() and s.lstrip().startswith("}"):
                block = "".join(lines[i:j + 1])
                return ast.literal_eval(block.split("=", 1)[1])
        break
    return None


def table(path=None):
    """整张 _VERB_TABLE（dict，顺序 = 源码顺序）。按 (abspath, mtime) 缓存，改文件自动失效。"""
    p = spine_path(path)
    try:
        mtime = os.path.getmtime(p)
    except OSError as e:
        raise IOError("stat 不到 %s：%r" % (p, e))
    hit = _cache.get(p)
    if hit and hit[0] == mtime:
        return hit[1]
    src = _read_source(p)
    t = None
    try:
        t = _table_literal_fast(src)
    except Exception:
        t = None
    if t is None:                      # 快路没命中/写法变了 → 慢路整份 ast 解析（安全网）
        tree = ast.parse(src, filename=p)
        found = None
        for _node, value in _iter_body_assigns(tree, _TABLE_NAME):
            found = value
            break
        if found is None:
            raise LookupError("%s 里找不到模块级 %s 赋值（动词表是单一来源，找不到就不能猜）"
                              % (p, _TABLE_NAME))
        try:
            t = ast.literal_eval(found)
        except Exception as e:
            raise ValueError("%s 的 %s 不是可静态求值的字面量：%r" % (p, _TABLE_NAME, e))
    if not isinstance(t, dict) or not t:
        raise ValueError("%s 的 %s 不是非空字典（got %r）" % (p, _TABLE_NAME, type(t).__name__))
    _cache[p] = (mtime, t)
    return t


def verbs_where(_path=None, **kw):
    """等价于 脊髓统._verbs_where(**kw)：按字段等值筛，顺序 = 源码顺序。"""
    return tuple(v for v, s in table(_path).items()
                 if all(s.get(k) == val for k, val in kw.items()))


def verbs_quick(path=None):
    """quick=True 的动词清单（list）。这就是 脊髓统._VERBS_QUICK 的真值。"""
    out = list(verbs_where(path, quick=True))
    if not out:
        raise ValueError("%s 的 %s 里一个 quick=True 的动词都没有——表结构变了，别静默交空清单"
                         % (spine_path(path), _TABLE_NAME))
    return out


def quick_assign_span(src, path="<src>"):
    """_VERBS_QUICK 赋值右值在源码里的字符区间 (start, end)；没有这条赋值就 None。"""
    tree = ast.parse(src, filename=path)
    for node, value in _iter_body_assigns(tree, _QUICK_NAME):
        lines = src.splitlines(keepends=True)
        start = sum(len(x) for x in lines[:value.lineno - 1]) + value.col_offset
        end = sum(len(x) for x in lines[:value.end_lineno - 1]) + value.end_col_offset
        return start, end
    return None


def shape_selftest(path=None):
    """(ok, detail)：证「取清单」不依赖 _VERBS_QUICK 的字面量形态。

    做法：复制源码，把 _VERBS_QUICK = ... 的右值整段换成非列表形态（("__shape_probe__",)），
    用同一条读取路径再取一次；两次结果必须逐字相同。
    历史事故（C3）：契约测试.py 用正则抠 _VERBS_QUICK = [ ... ] 的方括号内容，脊髓统 把这条
    赋值改成推导式后，正则抠到的是推导式里的 "quick" 字面量——「源码=1 个动词，唯一动词叫 quick」，
    而测试照样跑绿。形态无关的读法才不会被这种改写骗。
    """
    p = spine_path(path)
    src = _read_source(p)
    expect = verbs_quick(p)
    span = quick_assign_span(src, p)
    if span is None:
        return True, "源码里没有 %s 赋值（本身就不依赖列表字面量），清单 %d 个" % (_QUICK_NAME, len(expect))
    probe_src = src[:span[0]] + '("__shape_probe__",)' + src[span[1]:]
    fd, tmp = tempfile.mkstemp(prefix="spine_shape_", suffix=".py")
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(probe_src)
        got = verbs_quick(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    ok = got == expect
    if ok:
        detail = "把 %s 的右值换成元组字面量后仍取到同一清单（%d 个）" % (_QUICK_NAME, len(got))
    else:
        detail = "形态改写后清单变了：期望 %d 个，实得 %d 个 %r" % (len(expect), len(got), got[:6])
    return ok, detail


if __name__ == "__main__":
    import json
    _t = table()
    _q = verbs_quick()
    print(json.dumps({
        "source": spine_path(),
        "table_n": len(_t),
        "quick_n": len(_q),
        "quick": _q,
        "nonquick": [v for v in _t if v not in set(_q)],
        "shape": shape_selftest(),
    }, ensure_ascii=False, indent=1))
