# -*- coding: utf-8 -*-
"""脊髓数据迁移：元素库（``学习到的元素.json``）与弧注册表（``弧.json``）的 schema 升级。

三条纪律：

1. **纯内容变换**：迁移函数只吃文档、吐文档，不读时钟、不读随机数。同输入必同输出，
   所以「跑两次结果一致」是可以直接比字节的（幂等不靠记忆，靠函数本身是纯的）。
2. **痕迹写在旁边**：跑过哪几步、每步前后哈希与条目数，写进同目录的 ``schema.json``，
   不往数据里塞时间戳 —— 否则数据文件每次跑都不一样。
3. **只动副本**：调用方给什么目录就只改那个目录；第一次改之前把原件抄进
   ``.backup/v<原 schema>/``，抄过一次就不再抄（重复跑不会多出备份）。

schema 演进（为什么是这两步）::

    v0  旧形状：可能是裸 list，也可能 dict 但没有 schema 字段
    v1  容器归一：dict + ``items``/``arcs`` 列表 + ``schema: 1``
    v2  稳定身份：每个条目补 ``id``（与内容绑定，哈希前 12 位；已有 id 不动）
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 2

FILES = {
    "elements": "学习到的元素.json",
    "arcs": "弧.json",
}
KEY = {
    "elements": "items",
    "arcs": "arcs",
}
ID_PREFIX = {
    "elements": "el",
    "arcs": "arc",
}
RECEIPT = "schema.json"


# ------------------------------------------------------------------ 基础
def canonical(doc) -> str:
    """唯一写盘形状：键排序、缩进 1、不转义中文。两次跑必须出同一串字节。"""
    return json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def count(kind: str, doc) -> int:
    key = KEY[kind]
    if isinstance(doc, list):
        return len(doc)
    if isinstance(doc, dict) and isinstance(doc.get(key), list):
        return len(doc[key])
    return 0


def schema_of(doc) -> int:
    if isinstance(doc, dict):
        try:
            return int(doc.get("schema") or 0)
        except Exception:
            return 0
    return 0


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_atomic(path: Path, text: str) -> None:
    """按字节写：文本模式在 Windows 上会把 \\n 翻成 \\r\\n，哈希就跟内存里的串对不上。"""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


# ------------------------------------------------------------------ 迁移体
def _m1_container(kind: str, doc):
    """v1：容器归一（裸 list / 无 schema 的 dict 都收成 {key: [...], schema: 1}）。"""
    key = KEY[kind]
    if isinstance(doc, list):
        doc = {key: doc}
    if not isinstance(doc, dict):
        raise ValueError("%s 顶层既不是对象也不是列表：%s" % (FILES[kind], type(doc).__name__))
    if not isinstance(doc.get(key), list):
        if doc.get(key) is None:
            doc[key] = []
        else:
            raise ValueError("%s 的 %s 不是列表：%s" % (FILES[kind], key, type(doc.get(key)).__name__))
    doc["schema"] = 1
    return doc


def _m2_ids(kind: str, doc):
    """v2：给每个条目补稳定 id（与内容绑定；已有 id 一律不动）。"""
    key = KEY[kind]
    prefix = ID_PREFIX[kind]
    for item in doc.get(key) or []:
        if not isinstance(item, dict):
            continue
        if item.get("id"):
            continue
        item["id"] = "%s-%s" % (prefix, sha256(canonical(item))[:12])
    doc["schema"] = 2
    return doc


MIGRATIONS = [
    {"version": 1, "name": "container", "apply": _m1_container},
    {"version": 2, "name": "ids", "apply": _m2_ids},
]


# ------------------------------------------------------------------ 执行
def apply(data_dir: str | Path, target: int = SCHEMA_VERSION, dry: bool = False,
          kinds: list[str] | None = None) -> dict:
    """把 ``data_dir`` 里的数据文件迁到 ``target``，返回回执。

    回执给验收看的是读数而不是措辞：每个文件的 schema / 条目数 / sha256，
    以及本次真正跑过哪几步（``applied``）——重复跑第二次 ``applied`` 为空、哈希不变。
    """
    d = Path(data_dir)
    kinds = list(kinds or FILES.keys())
    out = {
        "ok": True,
        "data_dir": str(d),
        "target": int(target),
        "dry": bool(dry),
        "applied": [],
        "files": {},
        "changed": False,
    }
    if not d.is_dir():
        out.update({"ok": False, "why": "data_dir_missing"})
        return out

    for kind in kinds:
        name = FILES[kind]
        p = d / name
        if not p.is_file():
            out["files"][name] = {"present": False, "schema": None, "count": 0, "sha256": None}
            continue
        raw = p.read_text(encoding="utf-8")
        try:
            doc = json.loads(raw)
        except Exception as e:
            out.update({"ok": False, "why": "bad_json", "file": name,
                        "detail": "%s: %s" % (e.__class__.__name__, str(e)[:200])})
            return out

        cur = schema_of(doc)
        entry = {"present": True, "schema": cur, "count": count(kind, doc), "sha256": sha256(raw)}
        if cur >= target:
            entry["skipped"] = True
            out["files"][name] = entry
            continue

        before = raw
        steps = [m for m in MIGRATIONS if cur < int(m["version"]) <= int(target)]
        for m in steps:
            doc = m["apply"](kind, doc)
        text = canonical(doc)
        entry.update({
            "schema": schema_of(doc),
            "count": count(kind, doc),
            "sha256": sha256(text),
            "before_sha256": sha256(before),
            "steps": [m["name"] for m in steps],
            "skipped": False,
        })
        out["files"][name] = entry
        if text != before:
            out["changed"] = True
            out["applied"].append({"file": name, "kind": kind, "from": cur,
                                   "to": schema_of(doc), "steps": entry["steps"]})
            if not dry:
                bdir = d / ".backup" / ("v%d" % cur)
                bfile = bdir / name
                if not bfile.exists():          # 只在第一次改之前抄一份
                    bdir.mkdir(parents=True, exist_ok=True)
                    bfile.write_text(before, encoding="utf-8")
                _write_atomic(p, text)

    out["schema"] = max([int((v or {}).get("schema") or 0) for v in out["files"].values()] or [0])
    if not dry:
        prev = {}
        rp = d / RECEIPT
        if rp.is_file():
            try:
                prev = json.loads(rp.read_text(encoding="utf-8"))
            except Exception:
                prev = {}
        history = list(prev.get("history") or [])
        if out["applied"]:
            history.append({"at": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "target": int(target), "applied": out["applied"]})
        receipt = {
            "schema": out["schema"],
            "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
            "files": {k: {kk: vv for kk, vv in v.items()} for k, v in out["files"].items()},
            "history": history[-20:],
        }
        try:
            _write_atomic(rp, canonical(receipt))
        except Exception as e:  # 回执写不下去不算迁移失败，但要说出来
            out["receipt_error"] = "%s: %s" % (e.__class__.__name__, str(e)[:200])
    return out


def copy_data(src_dir: str | Path, dst_dir: str | Path, names: list[str] | None = None) -> dict:
    """只抄数据文件（不含 .backup / schema.json），给升级前向搬运用。"""
    s, t = Path(src_dir), Path(dst_dir)
    done = []
    for name in (names or FILES.values()):
        sp = s / name
        if not sp.is_file():
            continue
        t.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sp, t / name)
        done.append(name)
    return {"copied": done, "src": str(s), "dst": str(t)}
