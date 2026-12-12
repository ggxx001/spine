# -*- coding: utf-8 -*-
"""不变量 3：同步清单完整性。

包内 spine/_engine/ 是生成物；MANIFEST.json 是它和源之间的凭证。
这里锁三件事：
1) 目录里每个模块都在清单里（没有偷偷塞进来的文件）；
2) 每个文件的 sha256 与清单一致（没有手改过的生成物）；
3) 如果这台机器上还有源目录（作者本机），源文件的 sha256 也要和清单记的一致
   —— 也就是「包里这份 == 源那份」可复算。别人 clone 下来没有源目录时，这一条自动跳过。
"""
from __future__ import annotations

import hashlib
import json
import re
import warnings
from pathlib import Path

from _kit import ENGINE, PKG, ROOT, manifest, version

HEAVY = ("torch", "onnxruntime", "ultralytics", "opencv-python")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def entries() -> dict:
    return {f["dst"]: f for f in manifest()["files"]}


def test_every_engine_module_is_in_manifest():
    on_disk = {"spine/_engine/%s" % p.name for p in ENGINE.glob("*.py")}
    listed = {k for k in entries() if k.startswith("spine/_engine/") and k.endswith(".py")}
    missing = sorted(on_disk - listed)
    assert not missing, "这些引擎文件不在 MANIFEST 里（同步脚本漏了？）：%r" % (missing,)


def test_manifest_sha256_matches_files():
    bad = []
    for dst, e in entries().items():
        p = ROOT / dst
        if not p.is_file():
            bad.append({"file": dst, "why": "文件不存在"})
        elif sha(p) != e["sha256"]:
            bad.append({"file": dst, "why": "sha256 与清单不一致（手改了生成物？）"})
    assert not bad, "%r" % (bad,)


def test_manifest_module_count_matches():
    m = manifest()
    py = [k for k in entries() if k.startswith("spine/_engine/") and k.endswith(".py")]
    assert m["module_count"] == len(py)
    assert len(py) >= 38, "核心模块少于 38 个，闭包被截了：%d" % len(py)


def test_engine_files_carry_generated_header():
    missing = []
    for p in ENGINE.glob("*.py"):
        first = p.read_text(encoding="utf-8").splitlines()[0]
        if not first.startswith("# 生成物，勿手改；源="):
            missing.append(p.name)
    assert not missing, "生成物缺首行标记：%r" % (missing,)


def test_version_files_are_both_listed():
    e = entries()
    assert "spine/VERSION" in e and "VERSION" in e
    for k in ("spine/VERSION", "VERSION"):
        assert (ROOT / k).read_text(encoding="utf-8").strip() == version()


def test_source_sha256_matches_when_source_present():
    src_root = ROOT.parents[1] / "工具" / "界面反射"
    if not src_root.is_dir():
        # 2026-12-06 复审 m5：原来这里 pytest.skip，静默跳过＝这条不变量在别人机器上永远没人看。
        # 改成警告 + 仍然核对「清单里记了源指纹」，README 的「发布前必跑」也写明了这一步。
        warnings.warn("本机没有源目录（不是作者机器），源文件逐字节比对跳过；"
                      "发布前请在能看见 工具/界面反射 的机器上跑 python 工具/同步开源.py --check")
        missing = [dst for dst, e in entries().items()
                   if e.get("kind") == "module" and not (e.get("src") and e.get("src_sha256"))]
        assert not missing, "清单里这些模块没记源路径/源指纹：%r" % (missing,)
        return
    bad = []
    for dst, e in entries().items():
        s = e.get("src")
        if not s or e.get("kind") not in ("module",):
            continue
        sp = ROOT.parents[1] / s
        if not sp.is_file():
            bad.append({"src": s, "why": "清单记的源文件不存在"})
        elif sha(sp) != e["src_sha256"]:
            bad.append({"src": s, "why": "源文件已改，包内副本是旧的（跑一次 工具/同步开源.py）"})
    assert not bad, "%r" % (bad,)


def test_engine_dir_has_nothing_outside_manifest():
    """引擎目录只许有清单里的东西。

    这条是踩出来的：引擎把运行日志/视觉档位写在自己目录，在包里跑一次 status 就往
    spine/_engine/ 里落 反射日志.txt（里面带着她的绝对路径），泄漏扫描当场命中。
    同步脚本会写运行时可写路径到 SPINE_HOME，这里再兜一道。
    """
    listed = {k.split("/")[-1] for k in entries() if k.startswith("spine/_engine/")}
    stray = sorted(p.name for p in ENGINE.iterdir() if p.name not in listed and p.name != "__pycache__")
    assert not stray, "spine/_engine/ 里有多出清单的文件（运行时残留）：%r" % (stray,)


def test_manifest_has_no_absolute_paths():
    text = (ROOT / "MANIFEST.json").read_text(encoding="utf-8")
    assert "D:\\\\" not in text and "C:\\\\" not in text, "清单里出现了绝对路径"


def _dist():
    import importlib.metadata as md

    try:
        return md.distribution("spine")
    except md.PackageNotFoundError:
        return None


def test_package_is_small_enough():
    """包自身（spine/ 目录）必须 <50MB——这是发布判据，不许把口径换成只量一部分蒙过去。"""
    total = sum(p.stat().st_size for p in PKG.rglob("*") if p.is_file())
    mb = total / (1024 * 1024)
    print("spine/ 目录 %.2f MiB（%d 字节，上限 50 MiB）" % (mb, total))
    assert total < 50 * 1024 * 1024, "spine/ 目录 %.2f MB，超过 50MB 判据" % mb


def test_core_deps_exclude_heavy_vision_stack():
    """核心依赖里不许出现视觉栈大件（装了就等于「核心安装其实拉了 3GB」）。

    复审 C3 的口径：site-packages 总量仍然 >50MB（winsdk 41.6MB + pillow 15.5MB 是核心真需要，
    numpy 已移进 [vision]），这是真实读数、已写进 README「安装体积」与报告，标为需要上层决定的
    偏差项；这条只锁两件事——包自身 <50MB（上一条）与 core 依赖不含 torch/onnxruntime/
    ultralytics/opencv（numpy 也只许在 [vision] 里）。
    """
    import importlib.util

    d = _dist()
    if d is None:
        warnings.warn("本环境里 spine 不是安装态，跳过「核心依赖清单」核对（请用装好的 venv 跑）")
    else:
        core = []
        for raw in d.requires or []:
            if "extra ==" in raw:
                continue
            name = re.split(r"[<>=!;\[\s]", raw.strip(), 1)[0].lower()
            core.append(name)
        forbidden = {n.lower() for n in HEAVY} | {"numpy"}
        hit = sorted(forbidden & set(core))
        assert not hit, "核心依赖里出现了 %r（这些只该在 [vision] 里）：%r" % (hit, core)

    installed = []
    for mod in ("torch", "onnxruntime", "ultralytics", "cv2", "numpy"):
        try:
            if importlib.util.find_spec(mod) is not None:
                installed.append(mod)
        except Exception:
            pass
    assert not installed, "测试环境里装着 %r：核心安装不该带它们（装 [vision] 才带）" % (installed,)


def test_site_packages_size_is_reported():
    """把「装完 core 之后 site-packages 实际体积」打出来，并设回归上限。

    这个数含 winsdk/pillow/pytest，>50MB 是已知偏差（README 已标「需上层决定」）；
    这里只防它悄悄涨回 150MB 那种体量。
    """
    import sysconfig

    sp = Path(sysconfig.get_paths()["purelib"])
    total = sum(p.stat().st_size for p in sp.rglob("*") if p.is_file())
    print("site-packages = %.1f MiB（%d 字节；本次测试环境，含 winsdk/pillow/pytest）"
          % (total / (1024 * 1024), total))
    assert total < 200 * 1024 * 1024, "site-packages %.1f MiB，超过 200MiB 回归上限" % (total / (1024 * 1024))
