# -*- coding: utf-8 -*-
"""_测试_视觉进程_20261213.py —— 视觉进程配置「单一真源」的结构锁（review-batchC2 m4）

只锁两件事：不锁数值、不起服务、不读视觉档位.json 里的值。
  ① tier_cfg() 认的键集合 == _SPEC 里所有 file= 非空的键集合
     —— 白名单是手抄的，漏一个就是死键（drain_wait_s 在 2026-12-13 之前就是这么漏的：
        档位文件里写着 10、代码永远读不到，静默走默认）。
  ② _SPEC 的每个键都在 _BUDGET 里，且配置段初值 == _SPEC 的 default
     —— _BUDGET 必须由 _SPEC 派生，不许另起一份键表/另一份默认值。

②为什么不是「两个键集合相等」：_BUDGET 里除 15 个配置键外还有一批运行时状态键
（budget_bytes / over_total / growth_actions / baseline_source / last_action …），
它们不是配置项、不在 _SPEC 里；要求集合相等等于把状态键也塞进配置表。所以锁的是
「_SPEC 一个不漏地落进 _BUDGET + 取值同源」，这才是「默认值只有一份」的可检形式。

用法：python _测试_视觉进程_20261213.py
输出：末尾一行 JSON {"pass":N,"total":N,"fails":[...]}；有失败时退出码 1。
"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.path.join(HERE, "视觉进程.py")
CASES = []
FAILS = []

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def case(fn):
    CASES.append(fn)
    return fn


def _load():
    """按路径 load 视觉进程.py：不 import 包、不起服务、不绑定端口（模块级只读 env 与常量）。"""
    spec = importlib.util.spec_from_file_location("_vp_cfg_src", MODULE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


VP = _load()

# 白名单/配置段比对只看这两处；tier_cfg() 读不到文件时也返回全键（值 None），故不依赖档位文件现状。
SPEC_FILE_KEYS = set(s["file"] for s in VP._SPEC.values() if s.get("file"))


@case
def tier_cfg_键集等于_SPEC_file_键集():
    """tier_cfg() 的键表必须与 _SPEC 的 file= 一一对应——漏一个就是又一个死键。"""
    tier_keys = set(VP.tier_cfg().keys())
    missing = sorted(SPEC_FILE_KEYS - tier_keys)
    extra = sorted(tier_keys - SPEC_FILE_KEYS)
    assert not missing, "tier_cfg() 不认这些档位键（写了也读不到=死键）：%s" % (missing,)
    assert not extra, "tier_cfg() 认了 _SPEC 里没有的键（没人消费）：%s" % (extra,)


@case
def BUDGET_配置段由_SPEC_派生():
    """_BUDGET 的 15 个配置键必须全部来自 _SPEC，且初值就是 _SPEC 的 default。"""
    spec_keys = set(VP._SPEC)
    missing = sorted(spec_keys - set(VP._BUDGET))
    assert not missing, "_SPEC 有但 _BUDGET 没有的配置键（解析结果无处落）：%s" % (missing,)
    diff = sorted(k for k in spec_keys if VP._BUDGET[k] != VP._SPEC[k]["default"])
    assert not diff, "配置键初值 != _SPEC 的 default（又出现第二份默认）：%s" % (
        [(k, VP._BUDGET[k], VP._SPEC[k]["default"]) for k in diff],)


def main():
    for fn in CASES:
        try:
            fn()
        except AssertionError as e:
            FAILS.append({"case": fn.__name__, "why": str(e)[:300]})
        except Exception as e:
            FAILS.append({"case": fn.__name__, "why": "%s: %s" % (type(e).__name__, str(e)[:260])})
    total = len(CASES)
    out = {"pass": total - len(FAILS), "total": total, "fails": FAILS}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
