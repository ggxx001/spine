"""spine 命令行入口。

分工（刻意做小）：包只认三个自己的能力 —— ``--version`` / ``verbs`` / ``serve``；
其余参数原样交给引擎（``脊髓统.main()``），一个字符都不改写。这样引擎的 40 个动词
永远是唯一实现，包不会长成第二套逻辑。
"""

from __future__ import annotations

import json
import sys

from . import __version__, engine_module, ensure_home

# 与 脊髓统.py:9952 的 HUD 名单一致：这些动词整段活都要亮心跳
_HUD_VERBS = {"click", "type", "key", "scroll", "drag", "hover", "rclick", "dbl", "msg", "ops", "selfcheck"}

_PACKAGE_VERBS = ["version", "verbs", "serve", "install", "upgrade", "rollback", "升级"]

# 升级子命令（2026-12-07）：只做分发，实现全在 spine/升级.py 与 spine/迁移/。
# 这些动词里 upgrade/rollback 是验收点的名字（spec 写 `spine rollback`），所以必须是包动词。
_UPGRADE_VERBS = ("install", "upgrade", "rollback", "升级")
# 合法的旗标名单（升级自己的解析器认这些；列在这里也让文档/校验共用一份）
_UPGRADE_FLAGS = ("--root", "--source", "--version", "--to", "--data", "--port",
                  "--target", "--data-dir", "--health-count", "--timeout", "--reason",
                  "--force", "--json", "--dry", "--help")

_USAGE = """spine —— Windows 界面操作层（可验证回执）

用法：
  spine <动词> [参数]        引擎动词，一条命令一个 JSON（spine verbs 列全）
  spine verbs               列出引擎动词与包动词（分开标注）
  spine --version           打印版本（= 包内 VERSION = /v1/health 的 version）
  spine serve [--port P]    起服务：内环引擎 + 外层网关（/v1/* 与旧 /health）
  spine install|upgrade|rollback   版本安装/升级/回滚（见 `spine 升级 --help`）
  spine 升级 <子命令>        status / migrate（只看不改 / 只对数据副本迁移）
  spine --help              这段说明；引擎自己的帮助用 `spine help`

示例：
  spine status
  spine find --name 确定 --dry
  spine serve --port 8800
  spine install --source . --version 2026.12.5.2 --root <版本根>
  spine upgrade --to 2026.12.6.1 --source . --root <版本根> --port 18811
  spine rollback --root <版本根>
"""


def _fix_stdio() -> None:
    """Windows 控制台默认代码页打不出中文 JSON，先统一成 utf-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def run_engine(argv: list[str]) -> int:
    """按 脊髓统.py 的 __main__ 块原样跑一遍（HUD 心跳、trace、异常兜底都一样）。"""
    mod = engine_module("脊髓统")
    old = sys.argv
    sys.argv = ["脊髓统"] + list(argv)
    cmd0 = argv[0] if argv else "status"
    hud = None
    if cmd0 in _HUD_VERBS:
        try:
            hud = engine_module("提示")
            hud.begin("脊髓·" + cmd0)
        except Exception:
            hud = None
    try:
        try:
            mod.trace_begin(cmd0)
        except Exception:
            pass
        try:
            rc, blob = mod.main()
        except Exception as e:  # 与引擎 __main__ 的兜底同口径
            rc, blob = 1, json.dumps({"ok": False, "why": "未捕获异常：%s" % str(e)[:300]}, ensure_ascii=False)
        try:
            mod.trace_end(rc, blob)
        except Exception:
            pass
    finally:
        sys.argv = old
        try:
            if hud is not None:
                hud.end()
        except Exception:
            pass
    print(blob)
    try:
        sys.stdout.flush()
    except Exception:
        pass
    return int(rc)


def verbs_receipt() -> dict:
    """引擎动词（动态取，取不到才用静态兜底）+ 包动词。"""
    engine_verbs: list[str] = []
    contract = ""
    try:
        mod = engine_module("脊髓统")
        old = sys.argv
        sys.argv = ["脊髓统", "--help"]
        try:
            rc, blob = mod.main()
        finally:
            sys.argv = old
        d = json.loads(blob)
        engine_verbs = [str(v) for v in (d.get("verbs") or [])]
        contract = str(d.get("contract") or "")
    except Exception as e:
        engine_verbs = []
        contract = "unavailable: %s" % str(e)[:120]
    return {
        "ok": bool(engine_verbs),
        "contract": contract,
        "count": len(engine_verbs) + len(_PACKAGE_VERBS),
        "engine": {"count": len(engine_verbs), "verbs": engine_verbs},
        "package": {"count": len(_PACKAGE_VERBS), "verbs": list(_PACKAGE_VERBS)},
    }


def main(argv: list[str] | None = None) -> int:
    _fix_stdio()
    args = list(sys.argv[1:] if argv is None else argv)
    # 2026-12-06：只读分支（--version/--help/verbs）不落盘；家目录只在真要用它的分支里建，
    # 免得只读容器/受限 venv 里一条 `spine --version` 也去打「写不进版本镜像 [Errno 13]」。
    if not args:
        sys.stdout.write(_USAGE)
        return 0
    head = args[0]
    if head in ("--version", "-V", "-v"):
        print(__version__)
        return 0
    if head in ("--help", "-h"):
        sys.stdout.write(_USAGE)
        return 0
    if head == "verbs":
        print(json.dumps(verbs_receipt(), ensure_ascii=False, indent=1))
        return 0
    if head == "serve":
        ensure_home()
        from .serve import main as serve_main

        return serve_main(args[1:])
    if head in _UPGRADE_VERBS:
        # 升级/回滚会自己建版本根目录；这里不 ensure_home()，免得只读环境里多写一份镜像
        from .升级 import main as upgrade_main

        return upgrade_main(args)
    ensure_home()
    return run_engine(args)


if __name__ == "__main__":
    sys.exit(main())
