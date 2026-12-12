"""spine —— Windows 界面操作层：结构优先、可验证回执、一条命令一个 JSON。

这个包是 `工具/界面反射/脊髓统.py` 那套引擎的**可安装外壳**：

* 引擎模块原样躺在 ``spine/_engine/``（由 ``工具/同步开源.py`` 生成，逐文件 sha256 进 MANIFEST.json）；
* 外壳只做三件事：把引擎目录挂上 ``sys.path``、把参数原样转给引擎、把版本与路径收敛到一处。

数据目录：
* ``SPINE_HOME``（默认 ``%USERPROFILE%\\.spine``）—— token、元素库、运行日志、视觉档位、VERSION 镜像；
* 引擎随包的只读部分（脚本、``界面.json``、``uia_helper.exe``）在 ``spine/_engine/``，
  目录里除了同步清单里的文件不该有别的（``工具/同步开源.py`` 会清掉运行时残留）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
ENGINE_DIR = _HERE / "_engine"
VERSION_FILE = _HERE / "VERSION"


def _read_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "0.0.0"
    except Exception:
        return "0.0.0"


__version__ = _read_version()


def spine_home() -> Path:
    """用户数据目录：SPINE_HOME 优先，默认 %USERPROFILE%\\.spine。"""
    env = (os.environ.get("SPINE_HOME") or "").strip()
    return Path(env) if env else Path.home() / ".spine"


def ensure_home() -> Path:
    """建目录并把包内 VERSION 镜像进去。

    为什么要镜像：引擎读版本只有一条路——``SPINE_DIR/VERSION`` 或脚本同目录 VERSION
    （反射服务.py:136 ``_read_version()``）。把 SPINE_DIR 指到 SPINE_HOME，再把包内
    VERSION 抄过去，``spine --version`` 与 ``/v1/health`` 的 version 才可能相等；
    包内 VERSION 仍是唯一版本源，这里只是把它摊到引擎认的位置。
    """
    home = spine_home()
    # 建不出来要说出来：以前这里静默 except，结果整条链路看起来正常，只有 /health 的
    # version 退成 "0"（2026-12-06 就是在 %TEMP% 下一个带特殊 ACL 的目录上这么踩的）。
    try:
        home.mkdir(parents=True, exist_ok=True)
    except Exception as e:  # pragma: no cover - 环境问题才走到
        print("[spine] 建不出数据目录 %s：%s（版本镜像会失效，/health 可能报 version=0）"
              % (home, e), file=sys.stderr)
    if os.environ.get("SPINE_DIR") in (None, ""):
        os.environ["SPINE_DIR"] = str(home)
    target = Path(os.environ["SPINE_DIR"]) / "VERSION"
    try:
        want = __version__ + "\n"
        if not target.is_file() or target.read_text(encoding="utf-8") != want:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(want, encoding="utf-8")
    except Exception as e:  # pragma: no cover
        print("[spine] 写不进版本镜像 %s：%s" % (target, e), file=sys.stderr)
    return home


def prepare_imports() -> Path:
    """把引擎目录挂到 sys.path 最前，返回该目录。

    引擎模块互相 ``import 目标``/``import 识屏``，而且依赖「同目录即模块目录」这个前提
    （``HERE = dirname(__file__)``）。所以不改它们的 import 语句，只把目录加进搜索路径。
    """
    d = str(ENGINE_DIR)
    if d not in sys.path:
        sys.path.insert(0, d)
    return ENGINE_DIR


def engine_module(name: str = "脊髓统"):
    """按名字取引擎模块（中文模块名，import 前必须 prepare_imports）。"""
    prepare_imports()
    import importlib

    return importlib.import_module(name)


__all__ = [
    "__version__",
    "ENGINE_DIR",
    "VERSION_FILE",
    "spine_home",
    "ensure_home",
    "prepare_imports",
    "engine_module",
]
