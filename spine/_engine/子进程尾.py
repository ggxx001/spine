# 生成物，勿手改；源=工具/界面反射/子进程尾.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
"""子进程 stdout 的「最后一个 JSON 回执」——语义薄壳，解析逻辑不在这里。

来由：`flow-subprocess-json-tail-parse-dup`（2026-12-14）。`序列.py` 的 `locate` / `_do_expect`
与 `宏.py` 的 `_live_probe` / `_bake_probe` / `_probe_handle` / `_ops_local` / `_run_sub` /
`_ops_inline` 各自写一遍「逐行从后往前 try json.loads、失败 continue」，失败返回值各不相同
（`{}` / `{"ok": False}` / 空串 / None）。口径统一到这一个函数。

2026-12-14（债 core-tests-three-json-tail-parsers）：本文件原来自己逐行扫，是 `回执解析.py`
（core-json-scrape-clones 那次收的统一实现）之外的**第五套**解析，而且更弱——它只认「整行就是
一个 JSON」，多行 pretty JSON 一行都取不到。现在解析一律走 `回执解析.解析(expect="last")`，
本文件只剩「谁要什么默认值」这条业务规则：

- 取到对象/数组 → 返回它；
- 取不到（没有 JSON、真坏、顶上不是对象/数组）→ 返回 `default`，由调用方决定给 `{}`、`""` 还是 None；
- 不抛异常，也不打印。
"""

import os as _os
import sys as _sys

try:
    from 回执解析 import 解析 as _解析
except ImportError:      # 被当包内模块导入时，脚本目录不在 sys.path
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    from 回执解析 import 解析 as _解析


def last_json(text, default=None):
    """text 里最后一个可解析为对象/数组的回执；没有就返回 default。"""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).decode("utf-8", "replace")
    try:
        r = _解析(text or "", expect="last")
    except Exception:
        return default
    if r.get("ok") and isinstance(r.get("data"), (dict, list)):
        return r["data"]
    return default
