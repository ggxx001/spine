"""升级/回滚/迁移的不变量（不锁公式，只锁这四件事能不能成立）。

1. `current` 指针：一行文本，原子写，可回读；切完没有残留 .tmp
2. rollback：回到上一版，且公开口在 30 秒内又能答出上一版的版本号
3. 迁移：同一份数据跑两遍——首轮必须真改（applied 非空、schema 到 2、字节变了），次轮一条不改、哈希一致
4. 旧版本目录：装三个版本后三个都还在；升级不删旧版本
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import sysconfig
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import _kit as kit  # noqa: E402
from spine import 升级 as up  # noqa: E402
from spine import 迁移 as mig  # noqa: E402

ELEM, ARC = "学习到的元素.json", "弧.json"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def seed(tmp_path: Path) -> Path:
    """造一份 schema 1 的数据（没有 id，正好让迁移有活干）。"""
    d = tmp_path / "seed"
    d.mkdir(parents=True, exist_ok=True)
    (d / ELEM).write_text(json.dumps({"schema": 1, "items": [
        {"template": "登录按钮", "box": [10, 20, 40, 24], "used_count": 3},
        {"template": "搜索框", "box": [8, 60, 200, 30], "used_count": 1},
    ]}, ensure_ascii=False), encoding="utf-8")
    (d / ARC).write_text(json.dumps({"schema": 1, "arcs": [
        {"name": "打开设置", "steps": [{"act": "click"}]},
    ]}, ensure_ascii=False), encoding="utf-8")
    return d


def fresh_root(tmp_path: Path, version: str = "2026.12.5.1") -> tuple[up.Store, dict]:
    store = up.Store(tmp_path / "root")
    r = up.install(store, ROOT, version=version, data_dir=seed(tmp_path))
    assert r["ok"], r
    kit.note_root(store.root)      # C1：收尾按这个根记下的端口扫，别的不碰
    return store, r


@pytest.fixture(autouse=True)
def _clean_after_case():
    """每条用例收尾：先记录还在监听的，再清理，最后按**记录**断言（复审 m5）。

    只清本条用例新登记的根（按端口记录）；8811/8812 与非本测试进程一律不碰。
    """
    mark = kit.mark_case()
    yield
    left = kit.sweep_case(mark)          # 先记录、再清理
    assert not left, "本用例留下未退出的后端/前端：%r" % (left,)


# --------------------------------------------------------------- 指针
def test_current_pointer_is_readable_file(tmp_path):
    store, _ = fresh_root(tmp_path)
    store.write_pointer("current", "2026.12.5.2")

    raw = store.pointer("current").read_bytes()
    assert raw.decode("utf-8").strip() == "2026.12.5.2"
    assert raw.endswith(b"\n"), "指针应当是「一行 + 换行」，好让人直接 cat"
    assert store.read_pointer("current") == "2026.12.5.2"
    assert not list(store.versions.glob("*.tmp")), "原子写不该留下临时文件"


def test_install_does_not_steal_current(tmp_path):
    store, first = fresh_root(tmp_path, "1.0.0")
    assert first["became_current"] is True
    second = up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))
    assert second["ok"]
    assert store.read_pointer("current") == "1.0.0", "后装的版本不许自己抢指针"


# --------------------------------------------------------- 升级 + 回滚
@pytest.mark.slow
def test_upgrade_then_rollback(tmp_path):
    store, _ = fresh_root(tmp_path, "1.0.0")
    port = free_port()
    try:
        u = up.upgrade(store, "2.0.0", source=ROOT, public_port=port, health_count=3, timeout=90)
        assert u["ok"], u
        assert store.read_pointer("current") == "2.0.0"
        assert store.read_pointer("previous") == "1.0.0"
        assert up.probe(port).get("version") == "2.0.0"

        rb = up.rollback(store, public_port=port, reason="test")
        assert rb["ok"], rb
        assert store.read_pointer("current") == "1.0.0"
        assert up.probe(port).get("version") == "1.0.0"
        assert rb["elapsed_s"] < 30, "回滚要在 30 秒内答出上一版"
        assert (store.versions / "2.0.0").is_dir(), "回滚也不删新版本"
    finally:
        # m5：不能 POST 完就走 —— 前端关后端要时间，收尾断言必须等它真关干净
        _shutdown(port, store)


def test_rollback_without_previous_says_why(tmp_path):
    store, _ = fresh_root(tmp_path, "1.0.0")
    r = up.rollback(store, public_port=free_port())
    assert r["ok"] is False
    assert r["why"] in ("no_previous", "no_target")


# --------------------------------------------------------------- 迁移
def test_migration_is_idempotent(tmp_path):
    d = tmp_path / "data"
    mig.copy_data(seed(tmp_path), d)
    first = mig.apply(d)
    second = mig.apply(d)
    assert first["ok"] and second["ok"]
    assert second["applied"] == [] or second["changed"] is False
    for name in (ELEM, ARC):
        a, b = first["files"][name], second["files"][name]
        assert a["count"] == b["count"]
        assert a["sha256"] == b["sha256"], "第二遍不该改动任何字节"
        on_disk = (d / name).read_text(encoding="utf-8")
        assert mig.sha256(on_disk) == b["sha256"], "回执里的哈希必须就是落盘那份"
        assert b["schema"] == mig.SCHEMA_VERSION


def test_migration_keeps_entry_count(tmp_path):
    d = tmp_path / "data"
    mig.copy_data(seed(tmp_path), d)
    r = mig.apply(d)
    assert r["files"][ELEM]["count"] == 2
    assert r["files"][ARC]["count"] == 1
    doc = json.loads((d / ELEM).read_text(encoding="utf-8"))
    assert all(item.get("id") for item in doc["items"]), "v2 应给每条补稳定 id"


# --------------------------------------------------------- 旧版本保留
def test_three_versions_all_kept(tmp_path):
    store, _ = fresh_root(tmp_path, "1.0.0")
    for v in ("2.0.0", "3.0.0"):
        assert up.install(store, ROOT, version=v, data_dir=seed(tmp_path))["ok"]
    assert sorted(store.version_list()) == ["1.0.0", "2.0.0", "3.0.0"]
    st = up.status(store)
    assert st["version_count"] >= 3
    assert st["current"] == "1.0.0"


# ------------------------------------------------------- 入口：两个都得能到
def _console_script() -> Path | None:
    """当前解释器环境里装好的 `spine` 入口（Windows 上是 Scripts\\spine.exe）。"""
    try:
        scripts = Path(sysconfig.get_path("scripts") or "")
    except Exception:
        return None
    for name in ("spine.exe", "spine.cmd", "spine"):
        p = scripts / name
        if p.is_file():
            return p
    return None


def test_console_script_entry_is_cli_main(tmp_path):
    """装好的 console script 在**中立 cwd** 下真跑：入口就是 spine.cli:main。

    复审 m2（2026-12-07）：原来只 grep pyproject 文本 —— 那测的是「声明」，
    不是「装好以后用户敲的那个东西」。这里跑真进程，看返回码与 JSON。
    """
    cs = _console_script()
    if cs is None:
        pytest.skip("当前解释器（%s）里没有 spine 入口，装好之后这条才验得到端到端" % sys.executable)

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["SPINE_PREWARM"] = "0"
    env["SPINE_VISION_PREWARM"] = "0"

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(cs), *args], cwd=str(tmp_path), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=180, env=env)

    p1 = run("--version")
    assert p1.returncode == 0, (p1.returncode, p1.stderr[-400:])
    assert p1.stdout.strip() == kit.version(), "console script 报的版本要等于包内 VERSION"

    p2 = run("--help")
    assert p2.returncode == 0, (p2.returncode, p2.stderr[-400:])
    usage = p2.stdout + p2.stderr
    for verb in ("install", "upgrade", "rollback"):
        assert verb in usage, usage[:400]

    # 真跑一条会打 JSON 回执的升级子命令：空根 → 明确的 no_current（不建目录、不起进程）
    p3 = run("rollback", "--root", str(tmp_path / "no-such-root"), "--port", str(free_port()))
    assert p3.returncode in (1, 2), (p3.returncode, p3.stdout[-300:], p3.stderr[-300:])
    lines = [ln for ln in p3.stdout.splitlines() if ln.strip().startswith("{")]
    assert lines, ("console script 没打 JSON 回执", p3.stdout[-400:], p3.stderr[-400:])
    doc = json.loads(lines[-1])
    assert doc.get("ok") is False and doc.get("why") in ("no_current", "no_such_root"), doc

    from spine import cli

    for verb in ("install", "upgrade", "rollback", "升级"):
        assert verb in cli._UPGRADE_VERBS, verb


@pytest.mark.parametrize("verb", ["install", "upgrade", "rollback", "升级"])
def test_upgrade_verbs_route_through_cli_main(verb, capsys):
    """四个升级动词从 cli.main 进来都要落到升级模块（`--help` 就够证明路由，不碰磁盘）。"""
    from spine import cli

    rc = cli.main([verb, "--help"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "spine 升级" in out and "rollback" in out


def test_rollback_reachable_through_cli_main(tmp_path, capsys):
    """经 cli.main 调 rollback：路由到升级模块，并给一行 JSON（这里故意让它报 no_previous）。"""
    from spine import cli

    store, _ = fresh_root(tmp_path, "1.0.0")
    rc = cli.main(["rollback", "--root", str(store.root), "--port", str(free_port())])
    line = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip().startswith("{")][-1]
    doc = json.loads(line)
    assert doc["ok"] is False
    assert doc["why"] in ("no_previous", "no_target")
    assert rc in (1, 2)


# ------------------------------------------------------- 失败路径（复审 m3）
def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        try:
            s.connect(("127.0.0.1", int(port)))
            return True
        except Exception:
            return False


def _pid_alive(pid: int) -> bool:
    pid = int(pid or 0)
    if pid <= 0:
        return False
    p = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return str(pid) in (p.stdout or "")


def _shutdown(port: int, store: "up.Store | None" = None, timeout: float = 45.0) -> None:
    """POST /shutdown，并等前端真的退出、它拉起的后端也把端口放开。

    复审 m5：收尾断言要看到「前端自己关没关后端」，所以不能在 /shutdown 刚返回时就去
    记录 —— 那会把「还在关」误判成「没关」。这里等干净为止；超时也不杀，留给断言报真相。
    """
    try:
        up.http_call("http://127.0.0.1:%d/shutdown" % port, method="POST", body=b"{}")
    except Exception:
        pass
    ports = {int(port)}
    end = time.time() + timeout
    while time.time() < end:
        if store is not None:
            ports |= kit.known_ports(store.root)
        if not any(_port_open(p) for p in ports if p):
            return
        time.sleep(0.2)


def _break_serve(store: up.Store, version: str) -> None:
    """把某版本的 serve 弄成一起就退——模拟「新版后端根本起不来」。"""
    f = store.version_dir(version) / "spine" / "serve.py"
    assert f.is_file(), f
    f.write_text("raise SystemExit(3)\n", encoding="utf-8")


@pytest.mark.slow
def test_upgrade_bad_backend_keeps_current(tmp_path):
    store, _ = fresh_root(tmp_path, "1.0.0")
    assert up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))["ok"]
    _break_serve(store, "2.0.0")
    port = free_port()
    try:
        r = up.upgrade(store, "2.0.0", source=ROOT, public_port=port, health_count=3, timeout=25)
        assert r["ok"] is False, r
        assert r["stage"] == "backend_health", r
        assert store.read_pointer("current") == "1.0.0", "新版起不来，指针不许动"
        targets = store.read_front().get("targets") or {}
        assert "2.0.0" not in targets, "坏版本不许留在 front.json targets 里"
        assert up.probe(port).get("version") == "1.0.0"
    finally:
        _shutdown(port, store)


@pytest.mark.slow
def test_upgrade_health_zero_after_switch_rolls_back(tmp_path, monkeypatch):
    store, _ = fresh_root(tmp_path, "1.0.0")
    port = free_port()

    def fake_measure(p, want, n=20, gap=0.0):
        return {"ok": True, "want": want, "n": int(n), "success": 0, "rate": 0.0}

    monkeypatch.setattr(up, "measure", fake_measure)
    try:
        r = up.upgrade(store, "2.0.0", source=ROOT, public_port=port, health_count=5, timeout=90)
        assert r["ok"] is False, r
        assert r["stage"] == "health_after_switch", r
        assert r["rollback"]["ok"], r
        assert store.read_pointer("current") == "1.0.0"
        assert up.probe(port).get("version") == "1.0.0"
    finally:
        _shutdown(port, store)


# ------------------------------------------------- 迁移「真改过」（复审 m1）
def _hashes(d: Path) -> dict:
    return {n: mig.sha256((d / n).read_text(encoding="utf-8")) for n in (ELEM, ARC)}


def test_migration_first_run_reports_real_changes(tmp_path):
    d = tmp_path / "data"
    mig.copy_data(seed(tmp_path), d)
    before = _hashes(d)
    first = mig.apply(d)
    assert first["ok"] and first["schema"] == mig.SCHEMA_VERSION == 2
    assert len(first["applied"]) > 0, "首轮得真干活（补 id / 容器归一）"
    after1 = _hashes(d)
    assert after1 != before, "首轮必须留下可观察的字节差异"
    assert after1 == {n: first["files"][n]["sha256"] for n in (ELEM, ARC)}

    second = mig.apply(d)
    assert second["ok"] and second["applied"] == []
    assert _hashes(d) == after1, "第二轮一个字节都不许动"


def test_migration_on_v2_data_is_noop(tmp_path):
    d = tmp_path / "data"
    mig.copy_data(seed(tmp_path), d)
    mig.apply(d)
    before = {n: (d / n).read_bytes() for n in (ELEM, ARC)}
    r = mig.apply(d)
    assert r["ok"] and r["applied"] == [] and r["changed"] is False
    assert {n: (d / n).read_bytes() for n in (ELEM, ARC)} == before


# --------------------------------- 同条目数按记录合并（复审 m4，2026-12-07）
def _write_doc(store: up.Store, ver: str, name: str, key: str, recs: list) -> Path:
    p = store.engine_dir(ver) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": 2, key: recs}, ensure_ascii=False), encoding="utf-8")
    return p


def test_carry_data_unions_by_id_and_keeps_both_on_conflict(tmp_path):
    """条目数相同但内容不同 → 按 id 逐条并集，冲突两边都留，绝不整份覆盖。

    复审 m4（2026-12-07）：原来按文件 mtime 判「谁新」再整份取舍 —— 拷贝/还原会把
    mtime 顺序翻过来，一边的编辑就整份没了，条目数还不报警。
    """
    store, _ = fresh_root(tmp_path, "1.0.0")
    assert up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))["ok"]
    el1_target = {"id": "el-1", "template": "登录按钮", "box": [281, 299, 80, 80], "used_count": 9}
    el2 = {"id": "el-2", "template": "搜索框", "box": [8, 60, 200, 30], "used_count": 1}
    el1_source = {"id": "el-1", "template": "登录按钮", "box": [10, 20, 40, 24], "used_count": 3}
    el3 = {"id": "el-3", "template": "新元素", "box": [0, 0, 10, 10], "used_count": 1}
    dst = _write_doc(store, "2.0.0", ELEM, "items", [el1_target, el2])
    src = _write_doc(store, "1.0.0", ELEM, "items", [el1_source, dict(el2), el3])
    # mtime 故意反过来（源更旧、目标更新）：新规则不许再看 mtime
    old = time.time() - 7200
    os.utime(src, (old, old))
    os.utime(dst, (time.time(), time.time()))

    r = up.carry_data(store, "1.0.0", "2.0.0")
    recs = {c["file"]: c for c in r["copied"]}
    assert ELEM in recs, r
    assert recs[ELEM]["why"] == "merged_by_id", r
    got = {it["id"]: it for it in json.loads(dst.read_text(encoding="utf-8"))["items"]}
    assert "el-3" in got, "源独有的记录必须补进来（不许因为「条目数一样」整份丢掉）"
    assert got["el-1"]["box"] == [281, 299, 80, 80], "目标侧那条不许被源整份盖掉"
    dups = [k for k in got if k.startswith("el-1#c")]
    assert len(dups) == 1, got
    assert got[dups[0]]["box"] == [10, 20, 40, 24], "冲突时两边内容都要留"
    assert got[dups[0]]["_carry"]["of"] == "el-1"
    assert len(got) == 4, "两条并集 + 一条补入 + 一条冲突留存"
    assert any(x.get("how") == "conflict_kept" and x.get("id") == "el-1" for x in r["conflict_kept"]), r
    # 再跑一遍不许继续长条目（carry 可重复执行）
    up.carry_data(store, "1.0.0", "2.0.0")
    assert len(json.loads(dst.read_text(encoding="utf-8"))["items"]) == 4


def test_carry_data_resolves_by_record_version_not_mtime(tmp_path):
    """记录里写了 updated 就按它裁决（并记 resolved_by_updated）；mtime 不参与。"""
    store, _ = fresh_root(tmp_path, "1.0.0")
    assert up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))["ok"]
    target_rec = {"id": "el-1", "template": "登录按钮", "box": [281, 299, 80, 80], "updated": 100}
    source_rec = {"id": "el-1", "template": "登录按钮", "box": [10, 20, 40, 24], "updated": 200}
    dst = _write_doc(store, "2.0.0", ELEM, "items", [target_rec])
    src = _write_doc(store, "1.0.0", ELEM, "items", [source_rec])
    old = time.time() - 7200
    os.utime(src, (old, old))                     # 源文件更旧 …
    os.utime(dst, (time.time(), time.time()))     # … 但记录里 updated 更新

    r = up.carry_data(store, "1.0.0", "2.0.0")
    got = json.loads(dst.read_text(encoding="utf-8"))["items"]
    assert len(got) == 1, got
    assert got[0]["box"] == [10, 20, 40, 24], "记录内 updated 更新的那条要赢（mtime 不参与）"
    recs = {c["file"]: c for c in r["copied"]}
    assert recs[ELEM]["resolved"] == 1 and recs[ELEM]["conflicts"] == 0, r

    # 反过来：目标 updated 更新 → 留目标，条目数不变
    _write_doc(store, "1.0.0", ELEM, "items", [dict(source_rec, updated=50)])
    before = dst.read_bytes()
    up.carry_data(store, "1.0.0", "2.0.0")
    assert dst.read_bytes() == before, "目标那条更新就不许拿旧的盖回去"
    assert len(json.loads(dst.read_text(encoding="utf-8"))["items"]) == 1


def test_carry_data_across_schema_does_not_duplicate(tmp_path):
    """回滚时源是 schema2（迁移补过 id）、目标是 schema1（无 id）：同样 N 条，合并后仍是 N 条。

    2026-12-07 验收判定 2 抓到：只按 id 认，跨 schema 一条都对不上，119 条被并成 238。
    """
    store, _ = fresh_root(tmp_path, "1.0.0")
    assert up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))["ok"]
    plain = [{"template": "登录按钮", "box": [281, 299, 80, 80]},
             {"template": "搜索框", "box": [8, 60, 200, 30]}]
    with_id = [dict(r, id="el-%d" % i) for i, r in enumerate(plain)]
    dst = store.engine_dir("1.0.0") / ELEM
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps({"items": plain}, ensure_ascii=False), encoding="utf-8")
    _write_doc(store, "2.0.0", ELEM, "items", with_id)

    r = up.carry_data(store, "2.0.0", "1.0.0")      # 方向：schema2 → schema1（回滚）
    recs = {c["file"]: c for c in r["copied"]} | {s["file"]: s for s in r["skipped"]}
    assert len(json.loads(dst.read_text(encoding="utf-8"))["items"]) == 2, r
    entry = recs[ELEM]
    assert entry.get("added", 0) == 0, "同内容不许再补一遍：%r" % (entry,)
    assert entry.get("same_by_content", 0) == 2 or entry.get("why") == "identical_after_merge", entry


# --------------------------------------- 关停直测（复审 C1，不经过任何 sweep）
@pytest.mark.slow
def test_close_backends_kills_all_recorded_backends(tmp_path):
    """C1 直测：前端退出时 `close_backends()` 自己把后端杀干净，不靠外部扫尾。

    复现事故现场：targets 里先有 vA、后加 vB，前端把两个都拉起来；紧接着把 vB 从
    targets 删掉并立刻关停 —— tick 来不及跑「移出 targets 就关」，vB 只能靠
    `_seen`/`_procs` 收掉。断言只看返回后的进程/端口，不调用 kit.sweep_*。
    """
    from spine.前端 import Front

    store, _ = fresh_root(tmp_path, "1.0.0")
    assert up.install(store, ROOT, version="2.0.0", data_dir=seed(tmp_path))["ok"]
    pa, pb, pp = free_port(), free_port(), free_port()
    store.write_front({"schema": 1, "public_port": pp, "active": "1.0.0",
                       "targets": {"1.0.0": {"port": pa}, "2.0.0": {"port": pb}}})
    front = Front(store.root, port=pp)
    front.start()
    r: dict = {}
    try:
        end = time.time() + 90
        while time.time() < end:
            front.sup.ensure(store.read_front())
            if (up.probe(pa, 0.6).get("version") == "1.0.0"
                    and up.probe(pb, 0.6).get("version") == "2.0.0"):
                break
            time.sleep(0.3)
        assert up.probe(pa).get("version") == "1.0.0", "vA 没起来"
        assert up.probe(pb).get("version") == "2.0.0", "vB 没起来"
        pid_a, pid_b = kit.pid_on_port(pa), kit.pid_on_port(pb)
        assert pid_a and pid_b, (pid_a, pid_b)

        # 事故现场：vB 从 targets 删掉，立刻关停（不再给它 tick 的机会）
        store.write_front({"schema": 1, "public_port": pp, "active": "1.0.0",
                           "targets": {"1.0.0": {"port": pa}}})
        front.stop()
        r = front.close_backends()
    finally:
        front.stop()

    assert r.get("ok") is True, r
    assert {d["version"] for d in r.get("stopped") or []} == {"1.0.0", "2.0.0"}, r
    for p in (pa, pb):
        assert not _port_open(p), "端口 %d 还活着：%r" % (p, r)
    assert not _pid_alive(pid_a), "vA pid %d 还活着：%r" % (pid_a, r)
    assert not _pid_alive(pid_b), "vB pid %d 还活着：%r" % (pid_b, r)
    print("\n[关停直测] public=%d vA=%d(pid %d→%d) vB=%d(pid %d→%d) ok=%s stopped=%s leftover=%s"
          % (pp, pa, pid_a, kit.pid_on_port(pa), pb, pid_b, kit.pid_on_port(pb),
             r.get("ok"), [d.get("version") for d in r.get("stopped") or []], r.get("leftover")))


# --------------------------- sweep 顺序直测（复审 m3：先记录、再清理）
def test_sweep_roots_records_listening_before_cleanup(tmp_path):
    """m3 直测：还在监听的口必须在**清理前**就进 `left`。

    构造一个独立子进程假装「没退出的后端」，把它的口写进一个临时根的 front.json，
    登记后调 `sweep_roots`。若把 sweep_roots 改回「先 stop_port、再返回列表」，
    left 会是空 —— 本用例立刻红（这正是 C1 能再隐形一次的那种形状）。
    """
    port = free_port()
    root = tmp_path / "fake-root"
    root.mkdir()
    (root / "front.json").write_text(
        json.dumps({"schema": 1, "public_port": port, "active": "", "targets": {}},
                   ensure_ascii=False), encoding="utf-8")
    srv = subprocess.Popen(
        [sys.executable, "-c",
         "import socket,sys\n"
         "s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)\n"
         "s.bind(('127.0.0.1',int(sys.argv[1])));s.listen(8)\n"
         "while True:\n"
         " c,_=s.accept();c.close()\n",
         str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 10
        while time.time() < end and not _port_open(port):
            time.sleep(0.05)
        assert _port_open(port), "夹具口 %d 没在听，用例无效" % port
        kit.note_root(root)                     # 只登记这个临时根
        left = kit.sweep_roots([root])
        assert [x.get("port") for x in left] == [port], \
            "sweep 清理前没记录到还在监听的口（顺序被改回去了？）：%r" % (left,)
        assert not _port_open(port), "sweep 应顺手清掉，端口 %d 还开着" % port
        assert not _pid_alive(srv.pid), "监听子进程 %d 还活着" % srv.pid
    finally:
        if srv.poll() is None:
            srv.kill()
            srv.wait(timeout=10)
