# -*- coding: utf-8 -*-
"""spine 升级 —— 版本目录 + ``current`` 指针 + 旁路健康检查 + 一键回滚 + 数据迁移。

形状（一个根目录装全部状态）::

    <root>/
      versions/<版本>/spine/…     每个版本一整份包（互不覆盖，旧的永不删）
      current                     纯文本指针：现在跑哪一版（可读、可切）
      previous                    纯文本指针：上一版（rollback 默认目标）
      front.json                  前端状态：公开端口 / active / 各版本后端端口
      front.py                    前端进程脚本（独立于任何版本，升级不影响它）
      state/<版本>/VERSION        每版自己的 SPINE_DIR（/v1/health 的 version 从这来）
      home/                       共享 SPINE_HOME
      logs/upgrade.jsonl          升级日志（版本、耗时、健康读数、切换点、回滚点）
      logs/front.log              前端/后端的进程日志

切换为什么不掉请求：公开端口由 ``front.py`` 一直占着，升级只原子改 ``front.json``
（先加新版本 target → 等它健康 → active 指过去 → 再删旧 target）。任何一步失败都把
``current``/``active`` 切回上一版 —— 半新半旧的状态不允许留在盘上。

命令（都回一行 JSON；``--json`` 只是显式声明，输出形状不变）::

    spine install  --source <目录> --version <版本> [--root <根>] [--data <目录>] [--force]
                （--force 只用于同版本重装；current 版或后端在听时拒绝，旧目录挪到 versions/.trash/）
    spine upgrade  --to <版本> [--source <目录>] [--root <根>] [--port <公开端口>]
                   [--health-count N] [--timeout 秒]
    spine rollback [--to <版本>] [--root <根>] [--port <公开端口>] [--timeout 秒]
    spine 升级 status  [--root <根>]
    spine 升级 migrate --data-dir <目录> [--target N] [--dry]
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from . import 迁移 as migrate_lib

DATA_FILES = tuple(migrate_lib.FILES.values())
POINTERS = ("current", "previous")
LOG_NAME = "upgrade.jsonl"


# ------------------------------------------------------------------ 小工具
def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def port_taken(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        try:
            s.connect((host, int(port)))
            return True
        except Exception:
            return False


def http_call(url: str, method: str = "GET", body: bytes | None = None, timeout: float = 3.0):
    """返回 (status, headers(dict 小写), bytes)；连不上 status=0。"""
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Accept-Encoding", "identity")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.status), {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return int(e.code), {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""
    except Exception as e:
        return 0, {}, ("%s: %s" % (e.__class__.__name__, e)).encode("utf-8")


def probe(port: int, timeout: float = 2.0) -> dict:
    """探一次 ``/v1/health``：ok = 200 且能读到 version。"""
    t0 = time.time()
    code, headers, raw = http_call("http://127.0.0.1:%d/v1/health" % int(port), timeout=timeout)
    out = {"port": int(port), "code": code, "ok": code == 200, "version": "", "ms": int((time.time() - t0) * 1000),
           "front": bool(headers.get("x-spine-front")), "detail": ""}
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
        if isinstance(d, dict):
            out["version"] = str(d.get("version") or "")
    except Exception:
        out["detail"] = raw.decode("utf-8", "replace")[:200]
    if code == 200 and not out["version"]:
        out["ok"] = False
        out["detail"] = out["detail"] or "health 没有 version 字段"
    return out


def wait_version(port: int, want: str, timeout: float = 60.0, interval: float = 0.25) -> dict:
    """等公开端口上的 ``/v1/health`` 报出 ``want``。返回读数（ok/耗时/尝试次数）。"""
    t0 = time.time()
    attempts = 0
    last = {}
    while time.time() - t0 < timeout:
        attempts += 1
        last = probe(port)
        if last.get("ok") and str(last.get("version")) == str(want):
            return {"ok": True, "version": want, "elapsed_s": round(time.time() - t0, 2),
                    "attempts": attempts, "health": last}
        time.sleep(interval)
    return {"ok": False, "version": last.get("version", ""), "elapsed_s": round(time.time() - t0, 2),
            "attempts": attempts, "health": last, "want": want}


def wait_ok(port: int, timeout: float = 60.0, interval: float = 0.25) -> dict:
    """等公开端口上出现「200 且带 version」的后端（不限定是哪一版）。"""
    t0 = time.time()
    attempts = 0
    last = {}
    while time.time() - t0 < timeout:
        attempts += 1
        last = probe(port)
        if last.get("ok"):
            return {"ok": True, "elapsed_s": round(time.time() - t0, 2), "attempts": attempts, "health": last}
        time.sleep(interval)
    return {"ok": False, "elapsed_s": round(time.time() - t0, 2), "attempts": attempts, "health": last}


def measure(port: int, want: str, n: int = 20, gap: float = 0.0) -> dict:
    """连打 n 次 ``/v1/health``，数成功率（升级自己的验收闸门用）。"""
    total = max(1, int(n))
    success = 0
    versions: dict[str, int] = {}
    lat: list[int] = []
    first_bad = None
    for _ in range(total):
        r = probe(port)
        lat.append(int(r.get("ms") or 0))
        v = str(r.get("version") or "")
        versions[v or "?"] = versions.get(v or "?", 0) + 1
        if r.get("ok") and (not want or v == want):
            success += 1
        elif first_bad is None:
            first_bad = r
        if gap:
            time.sleep(gap)
    lat.sort()
    return {"total": total, "success": success, "rate": round(success / total, 4),
            "versions": versions, "p50_ms": lat[len(lat) // 2] if lat else 0,
            "max_ms": lat[-1] if lat else 0, "first_failure": first_bad}


# ------------------------------------------------------------------ 状态目录
class Store:
    def __init__(self, root: str | Path | None = None):
        env = (os.environ.get("SPINE_UPGRADE_ROOT") or "").strip()
        self.root = Path(root or env or (Path.home() / ".spine" / "升级"))

    # 路径
    @property
    def versions(self) -> Path:
        return self.root / "versions"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def front_json(self) -> Path:
        return self.root / "front.json"

    @property
    def front_py(self) -> Path:
        return self.root / "front.py"

    @property
    def log_file(self) -> Path:
        return self.logs / LOG_NAME

    def pointer(self, name: str) -> Path:
        return self.root / name

    def ensure(self) -> "Store":
        for d in (self.root, self.versions, self.logs, self.state, self.home):
            d.mkdir(parents=True, exist_ok=True)
        src = Path(__file__).with_name("前端.py")
        try:
            text = src.read_text(encoding="utf-8")
            if not self.front_py.is_file() or self.front_py.read_text(encoding="utf-8") != text:
                self.front_py.write_text(text, encoding="utf-8")
        except Exception as e:
            raise RuntimeError("前端脚本落盘失败：%s: %s" % (e.__class__.__name__, str(e)[:200]))
        return self

    # 指针
    def read_pointer(self, name: str) -> str:
        p = self.pointer(name)
        try:
            return p.read_text(encoding="utf-8").strip()
        except Exception:
            return ""

    def write_pointer(self, name: str, value: str) -> None:
        p = self.pointer(name)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_bytes(((value or "") + "\n").encode("utf-8"))
        os.replace(tmp, p)

    def version_dir(self, ver: str) -> Path:
        return self.versions / ver

    def engine_dir(self, ver: str) -> Path:
        return self.version_dir(ver) / "spine" / "_engine"

    def version_list(self) -> list[str]:
        try:
            return sorted(d.name for d in self.versions.iterdir()
                          if d.is_dir() and not d.name.startswith("."))
        except Exception:
            return []

    # front.json
    def read_front(self) -> dict:
        try:
            d = json.loads(self.front_json.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def write_front(self, st: dict) -> dict:
        st = dict(st)
        st.setdefault("schema", 1)
        st["updated"] = _now()
        tmp = self.front_json.with_name("front.json.tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.front_json)
        return st

    # 日志
    def log(self, event: dict) -> dict:
        rec = {"at": _now()}
        rec.update(event)
        self.logs.mkdir(parents=True, exist_ok=True)
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def log_tail(self, n: int = 5) -> list[dict]:
        try:
            lines = self.log_file.read_text(encoding="utf-8").splitlines()
        except Exception:
            return []
        out = []
        for line in lines[-max(1, int(n)):]:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        return out


# ------------------------------------------------------------------ 版本安装
def _count_file(path: Path, kind: str) -> int:
    try:
        return migrate_lib.count(kind, json.loads(path.read_text(encoding="utf-8")))
    except Exception:
        return -1


def install(store: Store, source: str | Path, version: str = "", data_dir: str | Path | None = None,
            force: bool = False) -> dict:
    """把一个包源码目录装成一个版本目录（``versions/<版本>``），旧版本目录一个不动。

    ``force`` 只用于同版本重装：current 版或该版后端还在监听时直接拒绝；其余情况把旧目录
    整份挪到 ``versions/.trash/<版本>-<时间戳>`` 再写新版（不 rmtree，数据文件留底）。
    """
    store.ensure()
    src = Path(source).expanduser()
    pkg = src / "spine" if (src / "spine").is_dir() else src
    if not (pkg / "__init__.py").is_file():
        return {"ok": False, "verb": "install", "why": "source_not_package", "source": str(src),
                "hint": "给包含 spine/ 的目录，或直接给 spine 包目录"}
    ver = (version or "").strip()
    if not ver:
        try:
            ver = (pkg / "VERSION").read_text(encoding="utf-8").strip()
        except Exception:
            ver = ""
    if not ver:
        return {"ok": False, "verb": "install", "why": "no_version", "source": str(src)}
    dest = store.version_dir(ver)
    trashed = ""
    if dest.exists() and not force:
        out = {"ok": True, "verb": "install", "version": ver, "root": str(store.root),
               "dir": str(dest), "existed": True, "data": []}
        if not store.read_pointer("current"):
            store.write_pointer("current", ver)
            out["became_current"] = True
        return out
    if dest.exists() and force:
        # m4（2026-12-07 复审）：--force 只是「同版本重装」的显式许可，不是「把在用的目录挖掉」。
        # intention 第一条：版本目录并存、不覆盖正在跑的目录 —— current 版或该版后端还在听就拒。
        cur = store.read_pointer("current")
        fport = int((((store.read_front().get("targets") or {}).get(ver) or {}).get("port")) or 0)
        why = ""
        if cur and ver == cur:
            why = "version_in_use:current"
        elif fport and port_taken(fport):
            h = probe(fport, 1.0)
            if (not h.get("ok")) or str(h.get("version")) == ver:
                why = "version_in_use:backend_listening(port=%d)" % fport
        if why:
            return {"ok": False, "verb": "install", "version": ver, "root": str(store.root),
                    "dir": str(dest), "why": why,
                    "hint": "current 版或后端在听的版本不许 --force 重装；换一个版本号再装"}

    tmp = store.versions / (".tmp-%s-%d" % (ver, os.getpid()))
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        shutil.copytree(pkg, tmp / "spine",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "tests", ".pytest_cache"))
        (tmp / "spine" / "VERSION").write_text(ver + "\n", encoding="utf-8")
        (tmp / "VERSION").write_text(ver + "\n", encoding="utf-8")
        data_done = []
        if data_dir:
            d = Path(data_dir).expanduser()
            engine = tmp / "spine" / "_engine"
            for name in DATA_FILES:
                sp = d / name
                if sp.is_file():
                    shutil.copy2(sp, engine / name)
                    data_done.append(name)
        meta = {"version": ver, "source": str(src), "installed_at": _now(), "data": data_done}
        (tmp / "META.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        if dest.exists():
            # 不删只挪：旧目录整份移到 versions/.trash/<ver>-<时间戳>，_engine 里的数据文件跟着留底
            trash_dir = store.versions / ".trash"
            trash_dir.mkdir(parents=True, exist_ok=True)
            trashed = str(trash_dir / ("%s-%s" % (ver, datetime.now().strftime("%Y%m%d-%H%M%S-%f"))))
            os.replace(dest, trashed)
        os.replace(tmp, dest)
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return {"ok": False, "verb": "install", "why": "install_failed",
                "detail": "%s: %s" % (e.__class__.__name__, str(e)[:300])}

    out = {"ok": True, "verb": "install", "version": ver, "root": str(store.root), "dir": str(dest),
           "existed": False, "trashed": trashed, "data": data_done, "versions": store.version_list()}
    # 第一个装进来的版本自动成为 current（空根目录时没得选）；后续 install 不抢指针
    if not store.read_pointer("current"):
        store.write_pointer("current", ver)
        out["became_current"] = True
    store.log({"event": "install", "version": ver, "source": str(src), "data": data_done,
               "became_current": bool(out.get("became_current")), "trashed": trashed})
    return out


_STAMP_FIELDS = ("updated", "updated_at", "rev", "revision", "version", "mtime", "ts")
_CONFLICT_MARK = "_carry"
_SIG_DROP = ("id", _CONFLICT_MARK)


def _canon(rec) -> str:
    try:
        return json.dumps(rec, ensure_ascii=False, sort_keys=True)
    except Exception:
        return repr(rec)


def _doc_records(kind: str, doc) -> list:
    if isinstance(doc, list):
        return list(doc)
    if isinstance(doc, dict) and isinstance(doc.get(migrate_lib.KEY[kind]), list):
        return list(doc[migrate_lib.KEY[kind]])
    return []


def _rec_key(rec, kind: str) -> str:
    """记录的身份：优先记录自己的 ``id``；没有 id 的旧数据用内容哈希兜底（确定性，不看 mtime）。"""
    if isinstance(rec, dict):
        rid = str(rec.get("id") or "").strip()
        if rid:
            return rid
    return "h:" + migrate_lib.sha256(_canon(rec))[:16]


def _rec_stamp(rec):
    """记录自带的版本/更新时间：('num'|'str', 值, 字段名)。没有就 None。

    只认明确表达「这条更新」的字段；``last_used`` / ``learned_at`` 是行为时间不是版本，不参与裁决。
    """
    if not isinstance(rec, dict):
        return None
    for field in _STAMP_FIELDS:
        v = rec.get(field)
        if v is None or isinstance(v, (dict, list, bool)):
            continue
        if isinstance(v, (int, float)):
            return ("num", float(v), field)
        if isinstance(v, str) and v.strip():
            return ("str", v.strip(), field)
    return None


def _rec_sig(rec) -> str:
    """内容身份：忽略迁移会补上的字段（``id`` / ``_carry``），用来跨 schema 认「同一条记录」。

    没有它就无法完成「schema1 的回滚」：migrate 的 ``ids`` 一步会给老记录补 id，
    源侧（schema2，有 id）与目标侧（schema1，无 id）按 id 永远对不上，
    并集就会把同样 119 条再补一遍（2026-12-07 验收判定 2 实测 119→238）。
    """
    if isinstance(rec, dict):
        body = {k: v for k, v in rec.items() if k not in _SIG_DROP}
    else:
        body = rec
    return migrate_lib.sha256(_canon(body))


def _merge_doc(kind: str, src_doc, dst_doc, frm: str, to: str) -> tuple[dict, dict]:
    """按记录 ``id`` 逐条并集，返回 (合并后的文档, 读数)。

    m4（2026-12-07 复审）：原来「条目数相等但字节不同」时按 ``st_mtime_ns`` 整份取舍 ——
    拷一次仓库、还原一次备份、换个盘，mtime 顺序就翻了，整份编辑会被另一边整份覆盖掉，
    条目数还不报警。现在：目标侧记录先留；源侧独有的按 id 补进去；同 id 内容不同时，
    只有记录内**明确写着**的版本/更新时间能裁决，裁不了就两边内容都留（源那条换个 id 并打
    ``_carry`` 标记），冲突写进 ``conflict_kept``。条目数只可能不减。
    """
    src_recs = _doc_records(kind, src_doc)
    dst_recs = _doc_records(kind, dst_doc)
    merged: list = []
    index: dict[str, int] = {}
    for rec in dst_recs:
        k = _rec_key(rec, kind)
        if k in index:          # 目标自己就有重复 id：原样保留，不合并
            merged.append(rec)
            continue
        index[k] = len(merged)
        merged.append(rec)

    added = conflicts = resolved = same = 0
    kept: list[dict] = []
    sig_left: dict[str, int] = {}
    for rec in dst_recs:
        s = _rec_sig(rec)
        sig_left[s] = sig_left.get(s, 0) + 1
    for rec in src_recs:
        k = _rec_key(rec, kind)
        if k not in index:
            # 跨 schema 认同一份内容（id 是迁移补上的那种）：不补、不翻倍
            s = _rec_sig(rec)
            if sig_left.get(s, 0) > 0:
                sig_left[s] -= 1
                same += 1
                continue
            index[k] = len(merged)
            merged.append(rec)
            added += 1
            continue
        cur = merged[index[k]]
        if _canon(cur) == _canon(rec):
            continue
        sa, sb = _rec_stamp(rec), _rec_stamp(cur)
        winner = ""
        if sa and sb and sa[0] == sb[0]:
            if sa[1] > sb[1]:
                winner = "source"
            elif sa[1] < sb[1]:
                winner = "target"
            else:
                winner = "target"   # 同版本同新旧：保守留目标
        if winner == "source":
            merged[index[k]] = rec
            resolved += 1
            kept.append({"id": k, "how": "resolved_by_%s" % sa[2], "took": "source"})
            continue
        if winner == "target":
            resolved += 1
            kept.append({"id": k, "how": "resolved_by_%s" % (sa[2] if sa else sb[2]), "took": "target"})
            continue
        dup = dict(rec) if isinstance(rec, dict) else {"value": rec}
        dup["id"] = "%s#c%s" % (k, migrate_lib.sha256(_canon(rec))[:8])
        if dup["id"] in index:      # 这条冲突上次已经留过了 → 不再长一条（carry 可重复跑）
            resolved += 1
            kept.append({"id": k, "how": "conflict_already_kept", "kept_id": dup["id"]})
            continue
        dup[_CONFLICT_MARK] = {"of": k, "from": frm, "at": _now()}
        index[dup["id"]] = len(merged)
        merged.append(dup)
        conflicts += 1
        kept.append({"id": k, "how": "conflict_kept", "kept_id": dup["id"]})

    doc = dict(dst_doc) if isinstance(dst_doc, dict) else {}
    doc[migrate_lib.KEY[kind]] = merged
    return doc, {"added": added, "conflicts": conflicts, "resolved": resolved,
                 "same_by_content": same,
                 "conflict_kept": [x for x in kept if x["how"] == "conflict_kept"],
                 "resolutions": [x for x in kept if x["how"].startswith("resolved")]}


def carry_data(store: Store, frm: str, to: str) -> dict:
    """把 ``frm`` 版的数据并进 ``to`` 版：按记录 id 逐条并集，冲突两边都留。

    m4（2026-12-07 复审）：不用文件 mtime 判新旧，也不整份覆盖 —— 条目数只许增不许减，
    冲突记进 ``conflict_kept``（有版本/更新时间字段时按字段裁决并记 ``resolved_by_*``）。
    """
    src = store.engine_dir(frm)
    dst = store.engine_dir(to)
    copied, skipped = [], []
    for kind, name in migrate_lib.FILES.items():
        a = src / name
        if not a.is_file():
            skipped.append({"file": name, "why": "source_missing"})
            continue
        b = dst / name
        ca = _count_file(a, kind)
        if ca < 0:
            skipped.append({"file": name, "why": "source_unreadable"})
            continue
        if not b.is_file():
            dst.mkdir(parents=True, exist_ok=True)
            tmp = b.with_name(b.name + ".tmp")
            tmp.write_bytes(a.read_bytes())
            os.replace(tmp, b)
            copied.append({"file": name, "count": ca, "why": "target_missing", "count_before": -1})
            continue
        cb = _count_file(b, kind)
        try:
            if b.read_bytes() == a.read_bytes():
                skipped.append({"file": name, "why": "identical", "count": ca})
                continue
            src_doc = json.loads(a.read_text(encoding="utf-8"))
            dst_doc = json.loads(b.read_text(encoding="utf-8"))
        except Exception as e:
            skipped.append({"file": name, "why": "unreadable",
                            "detail": "%s: %s" % (e.__class__.__name__, str(e)[:120])})
            continue
        merged_doc, stats = _merge_doc(kind, src_doc, dst_doc, frm, to)
        text = migrate_lib.canonical(merged_doc)
        after = migrate_lib.count(kind, merged_doc)
        if after < max(ca, cb):
            skipped.append({"file": name, "why": "would_lose_entries", "source": ca,
                            "target": cb, "merged": after})
            continue
        if text == migrate_lib.canonical(dst_doc):
            skipped.append({"file": name, "why": "identical_after_merge", "count": cb})
            continue
        dst.mkdir(parents=True, exist_ok=True)
        tmp = b.with_name(b.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, b)
        copied.append({"file": name, "count": after, "count_before": cb,
                       "why": "merged_by_id", "added": stats["added"],
                       "conflicts": stats["conflicts"], "resolved": stats["resolved"],
                       "same_by_content": stats.get("same_by_content", 0),
                       "conflict_kept": stats["conflict_kept"],
                       "resolutions": stats["resolutions"]})
    return {"from": frm, "to": to, "copied": copied, "skipped": skipped,
            "conflict_kept": [x for c in copied for x in (c.get("conflict_kept") or [])]}


def _probe_burst(port: int, n: int, gap: float = 0.0, timeout: float = 1.5) -> list:
    """连采 n 次，每次返回 (采样完成时刻, 读数)。"""
    out = []
    for i in range(n):
        r = probe(port, timeout=timeout)
        out.append((time.time(), r))
        if gap and i + 1 < n:
            time.sleep(gap)
    return out


def _switch_summary(samples: list, t_switch: float, want: str) -> dict:
    """把「切换前后连续采样」压成可判的读数（m3，2026-12-07 复审）。

    要证明的关键点不是「切换后还能通」，而是**切换那一瞬间**也被采到了：给
    ``at_switch_gap_ms``（切换前最后一枪到切换后第一枪的间隔）、`serving_ms`
    （切指针 → 新版真正在公开口上报出版本号），以及拒绝/非 200 的条数与毫秒。
    """
    before = [(t, r) for t, r in samples if t < t_switch]
    after = [(t, r) for t, r in samples if t >= t_switch]
    bad = [(t, r) for t, r in after if not r.get("ok")]
    refused = [x for x in bad if int(x[1].get("code") or 0) == 0]
    front502 = [x for x in bad if int(x[1].get("code") or 0) == 502]
    first_good = next((t for t, r in after if r.get("ok") and str(r.get("version")) == str(want)), None)
    first_bad = bad[0][0] if bad else None
    out = {
        "samples": len(samples), "before": len(before), "after": len(after),
        "non200_count": len(bad),
        "non200_ms": int(sum(int(r.get("ms") or 0) for _, r in bad)),
        "refused_count": len(refused),
        "refused_ms": int(sum(int(r.get("ms") or 0) for _, r in refused)),
        "front_502_count": len(front502),
        "front_502_ms": int(sum(int(r.get("ms") or 0) for _, r in front502)),
        "versions": {}, "serving_ms": None, "from_first_stop_ms": None,
        "at_switch_gap_ms": None,
    }
    for _, r in samples:
        v = str(r.get("version") or "?")
        out["versions"][v] = out["versions"].get(v, 0) + 1
    if before and after:
        out["at_switch_gap_ms"] = int((after[0][0] - before[-1][0]) * 1000)
    if first_good is not None:
        out["serving_ms"] = int((first_good - t_switch) * 1000)
    if first_bad is not None and first_good is not None and first_good >= first_bad:
        out["from_first_stop_ms"] = int((first_good - first_bad) * 1000)
    return out


# ------------------------------------------------------------------ 前端
def front_info(port: int, timeout: float = 1.5) -> dict:
    """问端口上的前端「你是谁的」：/ _front 返回 root；老前端没这路就退回健康头判断。"""
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/_front" % int(port), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if int(r.status) == 200:
                doc = json.loads((r.read() or b"{}").decode("utf-8", "replace"))
                if isinstance(doc, dict) and doc.get("front") == 1:
                    return {"front": True, "root": str(doc.get("root") or ""),
                            "active": str(doc.get("active") or ""), "pid": doc.get("pid")}
    except Exception:
        pass
    r = probe(port, timeout=timeout)
    if r.get("ok") and r.get("front"):
        return {"front": True, "root": "", "active": r.get("version") or "", "pid": None}
    return {"front": False, "root": "", "active": ""}


def ensure_front(store: Store, public_port: int = 0, timeout: float = 40.0) -> dict:
    """保证公开端口上有前端在守着；没有就拉起来（独立进程，升级不影响它）。"""
    store.ensure()
    st = store.read_front()
    port = int(public_port or st.get("public_port") or 0 or 18811)
    info = front_info(port)
    if info.get("front"):
        root = str(info.get("root") or "")
        # 端口上已经有一个前端：它的根目录必须是我们这一份，否则切它等于改别人的状态
        if root and os.path.abspath(root) != os.path.abspath(str(store.root)):
            return {"ok": False, "why": "front_other_root", "port": port,
                    "front_root": root, "root": str(store.root)}
        if st.get("public_port") != port:
            st["public_port"] = port
            store.write_front(st)
        return {"ok": True, "started": False, "port": port, "health": probe(port, timeout=1.5)}
    r = probe(port, timeout=1.5)
    if r.get("code") and not r.get("front"):
        return {"ok": False, "why": "port_occupied_by_other", "port": port, "health": r}
    if port_taken(port):
        return {"ok": False, "why": "port_taken", "port": port}

    if not st:
        st = {"schema": 1, "public_port": port, "active": store.read_pointer("current"), "targets": {}}
    st["public_port"] = port
    # 空状态时给 current 版开一个后端口：前端一启动就有东西可答，而不是 502 干等
    if not (st.get("targets") or {}):
        cur = str(st.get("active") or store.read_pointer("current") or "")
        if cur and store.version_dir(cur).is_dir():
            st["targets"] = {cur: {"port": free_port()}}
    store.write_front(st)

    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = open(store.logs / "front.stdout.log", "ab", buffering=0)
    try:
        subprocess.Popen([sys.executable, str(store.front_py), "--root", str(store.root), "--port", str(port)],
                         stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         creationflags=flags, close_fds=True)
    except Exception as e:
        return {"ok": False, "why": "front_spawn_failed", "port": port,
                "detail": "%s: %s" % (e.__class__.__name__, str(e)[:300])}
    finally:
        try:
            out.close()
        except Exception:
            pass

    got = wait_ok(port, timeout=timeout)  # 只等「200 且带 version」，不限定版本
    r2 = probe(port, timeout=1.5)
    if not (r2.get("ok") and r2.get("front")):
        return {"ok": False, "why": "front_not_ready", "port": port, "health": r2, "waited_s": got.get("elapsed_s")}
    return {"ok": True, "started": True, "port": port, "health": r2}


def _front_wait(store: Store, public_port: int, want: str, timeout: float) -> dict:
    return wait_version(int(public_port), want, timeout=timeout)


# ------------------------------------------------------------------ 升级
def upgrade(store: Store, to: str, source: str | Path | None = None, public_port: int = 0,
            health_count: int = 100, timeout: float = 90.0) -> dict:
    """装新版本 → 旁路起后端 → 切指针 → 连打健康 → 成功才留新版，失败立即切回。

    ``health_count`` 默认 100（spec 判定 1 的「连续 100 次」；可用 ``--health-count`` 调小），
    判定阈值仍是 ≥99%。
    """
    store.ensure()
    cur = store.read_pointer("current")
    to = (to or "").strip()
    if not cur:
        return {"ok": False, "verb": "upgrade", "why": "no_current",
                "hint": "先 spine install --source … --version …，再 spine upgrade --to …"}
    if not to:
        return {"ok": False, "verb": "upgrade", "why": "no_target_version"}
    if to == cur:
        return {"ok": False, "verb": "upgrade", "why": "same_version", "version": to}

    to_dir = store.version_dir(to)
    if not to_dir.is_dir():
        src = Path(source).expanduser() if source else store.version_dir(cur)
        inst = install(store, src, to)
        if not inst.get("ok"):
            store.log({"event": "upgrade_failed", "from": cur, "to": to, "stage": "install",
                       "detail": inst})
            return {"ok": False, "verb": "upgrade", "stage": "install", "install": inst}
    else:
        inst = {"ok": True, "existed": True, "version": to}

    carried = carry_data(store, cur, to)
    mig = migrate_lib.apply(store.engine_dir(to))
    if not mig.get("ok"):
        store.log({"event": "upgrade_failed", "from": cur, "to": to, "stage": "migrate", "migration": mig})
        return {"ok": False, "verb": "upgrade", "stage": "migrate", "migration": mig}

    front = ensure_front(store, public_port)
    if not front.get("ok"):
        store.log({"event": "upgrade_failed", "from": cur, "to": to, "stage": "front", "front": front})
        return {"ok": False, "verb": "upgrade", "stage": "front", "front": front}
    port = int(front["port"])

    st = store.read_front()
    targets = dict(st.get("targets") or {})
    cur_port = int((targets.get(cur) or {}).get("port") or 0) or free_port()
    targets[cur] = {"port": cur_port}
    new_port = free_port()
    targets[to] = {"port": new_port}
    store.write_front({**st, "public_port": port, "active": cur, "targets": targets})

    # 旁路起新版：前端按 front.json 把它拉起来
    ready = _front_wait(store, port, cur, timeout=30)  # 先等旧版稳定（它必须一直在应答）
    before = ready.get("health") or probe(port)
    neww = wait_version(new_port, to, timeout=timeout)
    if not neww.get("ok"):
        # 新版没起来：撤掉 target，回到原状，旧版一个字节都不动
        targets.pop(to, None)
        store.write_front({**st, "public_port": port, "active": cur, "targets": targets})
        store.log({"event": "upgrade_failed", "from": cur, "to": to, "stage": "health",
                   "detail": neww, "backend_port": new_port})
        return {"ok": False, "verb": "upgrade", "stage": "backend_health", "to": to,
                "backend": neww, "health_before": before}

    pre = _probe_burst(port, 3, gap=0.05)     # 切换前最后一枪，用来证「切换瞬间也采到了」
    switch_at = _now()
    t_switch = time.time()
    store.write_pointer("current", to)
    store.write_pointer("previous", cur)
    store.write_front({**st, "public_port": port, "active": to, "targets": targets,
                       "switched_at": switch_at})

    # m3：一枪接一枪地跨过切换点，直到新版真的在公开口上报出版本号
    post: list = []
    deadline = time.time() + min(float(timeout), 20.0)
    while time.time() < deadline:
        r = probe(port, timeout=1.5)
        post.append((time.time(), r))
        if r.get("ok") and str(r.get("version")) == to:
            break
        time.sleep(0.02)

    health = measure(port, to, n=health_count)
    need = max(1, int(round(int(health_count) * 0.99)))
    if int(health.get("success") or 0) < need:
        rb = rollback(store, to=cur, public_port=port, reason="upgrade_health_failed", timeout=timeout)
        switch = _switch_summary(pre + post, t_switch, to)
        settle = int((time.time() - t_switch) * 1000)
        rec = store.log({"event": "upgrade_failed", "from": cur, "to": to, "stage": "health_after_switch",
                         "elapsed_ms": switch.get("serving_ms") if switch.get("serving_ms") is not None else settle,
                         "settle_ms": settle, "switch_probe": switch, "health": health,
                         "switch_at": switch_at,
                         "rollback": {"at": _now(), "to": cur, "elapsed_s": rb.get("elapsed_s"),
                                      "ok": rb.get("ok")}})
        return {"ok": False, "verb": "upgrade", "stage": "health_after_switch", "health": health,
                "switch_probe": switch, "rollback": rb, "log": rec}

    # 稳态：只留新版（前端会去关旧版）—— 关旧后端那几秒也要采到，不然「不停服」只是没测到
    store.write_front({**st, "public_port": port, "active": to,
                       "targets": {to: {"port": new_port}}, "switched_at": switch_at})
    tail = _probe_burst(port, 6, gap=0.05)
    switch = _switch_summary(pre + post + tail, t_switch, to)
    settle_ms = int((time.time() - t_switch) * 1000)
    # elapsed_ms 指「切指针 → 新版真正开始服务」，不再把后面的连打时间算进去（m3）
    elapsed_ms = int(switch["serving_ms"]) if switch.get("serving_ms") is not None else settle_ms
    rec = store.log({
        "event": "upgrade", "from": cur, "to": to, "backend_port": new_port, "public_port": port,
        "elapsed_ms": elapsed_ms, "settle_ms": settle_ms, "switch_at": switch_at,
        "switch_probe": switch, "rollback": None,
        "health": {"before": before, "after": health}, "carried": carried,
        "migration": {"schema": mig.get("schema"), "changed": mig.get("changed"),
                      "applied": mig.get("applied")},
        "install": {"existed": bool(inst.get("existed"))},
    })
    return {"ok": True, "verb": "upgrade", "from": cur, "to": to, "root": str(store.root),
            "public_port": port, "backend_port": new_port, "elapsed_ms": elapsed_ms,
            "settle_ms": settle_ms, "switch_probe": switch,
            "health": health, "migration": {"schema": mig.get("schema"), "changed": mig.get("changed")},
            "carried": carried, "switch_at": switch_at, "log": rec,
            "versions": store.version_list()}


# ------------------------------------------------------------------ 回滚
def rollback(store: Store, to: str = "", public_port: int = 0, reason: str = "manual",
             timeout: float = 30.0) -> dict:
    """切回上一版：切指针 + 切流量 + 等它报出版本号，全程计秒。"""
    store.ensure()
    cur = store.read_pointer("current")
    target = (to or store.read_pointer("previous") or "").strip()
    if not cur:
        return {"ok": False, "verb": "rollback", "why": "no_current"}
    if not target:
        return {"ok": False, "verb": "rollback", "why": "no_previous",
                "hint": "没有 previous 指针；用 --to <版本> 指定"}
    if target == cur:
        return {"ok": False, "verb": "rollback", "why": "already_there", "version": target}
    if not store.version_dir(target).is_dir():
        return {"ok": False, "verb": "rollback", "why": "target_version_missing", "version": target,
                "versions": store.version_list()}

    front = ensure_front(store, public_port)
    if not front.get("ok"):
        store.log({"event": "rollback_failed", "from": cur, "to": target, "stage": "front", "front": front})
        return {"ok": False, "verb": "rollback", "stage": "front", "front": front}
    port = int(front["port"])

    carried = carry_data(store, cur, target)

    st = store.read_front()
    targets = dict(st.get("targets") or {})
    cur_port = int((targets.get(cur) or {}).get("port") or 0) or free_port()
    t_port = int((targets.get(target) or {}).get("port") or 0) or free_port()
    targets[cur] = {"port": cur_port}
    targets[target] = {"port": t_port}

    t0 = time.time()
    store.write_front({**st, "public_port": port, "active": target, "targets": targets})
    store.write_pointer("current", target)
    store.write_pointer("previous", cur)
    got = _front_wait(store, port, target, timeout=timeout)
    elapsed = round(time.time() - t0, 2)

    if not got.get("ok"):
        # 回滚自己失败：切回原样，不留半新半旧
        store.write_front({**st, "public_port": port, "active": cur, "targets": {cur: {"port": cur_port}}})
        store.write_pointer("current", cur)
        store.write_pointer("previous", target)
        back = _front_wait(store, port, cur, timeout=timeout)
        rec = store.log({"event": "rollback_failed", "from": cur, "to": target, "elapsed_s": elapsed,
                         "reason": reason, "detail": got, "restored": back.get("ok")})
        return {"ok": False, "verb": "rollback", "to": target, "elapsed_s": elapsed,
                "detail": got, "restored": back, "log": rec}

    store.write_front({**st, "public_port": port, "active": target,
                       "targets": {target: {"port": t_port}}, "rolled_back_at": _now()})
    rec = store.log({"event": "rollback", "from": cur, "to": target, "reason": reason,
                     "elapsed_s": elapsed, "rollback_at": _now(), "health": got.get("health"),
                     "carried": carried})
    return {"ok": True, "verb": "rollback", "from": cur, "to": target, "elapsed_s": elapsed,
            "public_port": port, "health": got.get("health"), "carried": carried,
            "versions": store.version_list(), "log": rec}


# ------------------------------------------------------------------ 状态
def status(store: Store) -> dict:
    cur = store.read_pointer("current")
    prev = store.read_pointer("previous")
    versions = store.version_list()
    st = store.read_front()
    port = int(st.get("public_port") or 0)
    health = probe(port) if port else {"ok": False, "why": "no_front"}
    return {
        "ok": bool(cur),
        "verb": "status",
        "root": str(store.root),
        "current": cur,
        "previous": prev,
        "current_readable": store.pointer("current").is_file(),
        "versions": versions,
        "version_count": len(versions),
        "front": {"port": port, "active": st.get("active"), "targets": st.get("targets") or {},
                  "alive": bool(health.get("ok") and health.get("front"))},
        "health": health,
        "recent": store.log_tail(3),
    }


# ------------------------------------------------------------------ 命令行
_USAGE = """spine 升级 —— 版本目录 + current 指针 + 旁路健康检查 + 一键回滚

用法（都回一行 JSON）：
  spine install  --source <目录> --version <版本> [--root <根>] [--data <目录>] [--force]
                （--force 只用于同版本重装；current 版或后端在听时拒绝，旧目录挪到 versions/.trash/）
  spine upgrade  --to <版本> [--source <目录>] [--root <根>] [--port <公开端口>]
                 [--health-count N] [--timeout 秒]
  spine rollback [--to <版本>] [--root <根>] [--port <公开端口>] [--timeout 秒]
  spine 升级 status  [--root <根>]
  spine 升级 migrate --data-dir <目录> [--target N] [--dry]

例子：
  spine install --source . --version 2026.12.5.2 --root D:\\spine-versions
  spine upgrade --to 2026.12.6.1 --source . --root D:\\spine-versions --port 18811
  spine rollback --root D:\\spine-versions
"""

_VALUE_FLAGS = {"root", "source", "version", "to", "data", "port", "target", "data-dir",
                "health-count", "timeout", "reason"}
_BOOL_FLAGS = {"force", "json", "dry", "help"}


def _parse(rest: list[str]) -> tuple[dict, list[str], str]:
    got: dict = {}
    unknown: list[str] = []
    err = ""
    i = 0
    while i < len(rest):
        a = rest[i]
        if not a.startswith("--"):
            unknown.append(a)
            i += 1
            continue
        name = a[2:]
        if "=" in name:
            name, val = name.split("=", 1)
            got[name] = val
            i += 1
            continue
        if name in _VALUE_FLAGS:
            if i + 1 >= len(rest):
                err = "--%s 缺值" % name
                break
            got[name] = rest[i + 1]
            i += 2
            continue
        if name in _BOOL_FLAGS:
            got[name] = True
            i += 1
            continue
        unknown.append(a)
        i += 1
    return got, unknown, err


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "升级":
        args = args[1:]
    if not args:
        sys.stdout.write(_USAGE)
        return 2
    verb = args[0]
    opts, unknown, err = _parse(args[1:])
    if opts.get("help") or verb in ("help", "--help", "-h"):
        sys.stdout.write(_USAGE)
        return 0
    if err or unknown:
        print(json.dumps({"ok": False, "verb": verb, "why": "bad_args", "unknown": unknown,
                          "detail": err, "usage": _USAGE.splitlines()[2:6]}, ensure_ascii=False))
        return 2

    store = Store(opts.get("root"))
    try:
        if verb == "install":
            if not opts.get("source"):
                print(json.dumps({"ok": False, "verb": verb, "why": "need_source"}, ensure_ascii=False))
                return 2
            out = install(store, opts["source"], opts.get("version", ""), opts.get("data"),
                          force=bool(opts.get("force")))
        elif verb == "upgrade":
            if not opts.get("to"):
                print(json.dumps({"ok": False, "verb": verb, "why": "need_to"}, ensure_ascii=False))
                return 2
            out = upgrade(store, opts["to"], opts.get("source"), int(opts.get("port") or 0),
                          int(opts.get("health-count") or 100), float(opts.get("timeout") or 90))
        elif verb == "rollback":
            out = rollback(store, opts.get("to") or opts.get("target", ""), int(opts.get("port") or 0),
                           reason=str(opts.get("reason") or "manual"),
                           timeout=float(opts.get("timeout") or 30))
        elif verb == "status":
            out = status(store)
        elif verb == "migrate":
            if not opts.get("data-dir"):
                print(json.dumps({"ok": False, "verb": verb, "why": "need_data_dir"}, ensure_ascii=False))
                return 2
            out = migrate_lib.apply(opts["data-dir"], int(opts.get("target") or migrate_lib.SCHEMA_VERSION),
                                    dry=bool(opts.get("dry")))
            out["verb"] = "migrate"
        else:
            print(json.dumps({"ok": False, "verb": verb, "why": "unknown_verb",
                              "verbs": ["install", "upgrade", "rollback", "status", "migrate"]},
                             ensure_ascii=False))
            return 2
    except Exception as e:
        print(json.dumps({"ok": False, "verb": verb, "why": "exception",
                          "detail": "%s: %s" % (e.__class__.__name__, str(e)[:400])}, ensure_ascii=False))
        return 1

    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
